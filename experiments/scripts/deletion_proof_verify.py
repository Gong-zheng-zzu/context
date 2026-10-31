#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""删除可验证性实验：用判定标准复核真实删除证据，并测试证明伪造与抵赖。

为什么需要它
------------
`unlearning_*.json` 里的 `verification.passed` 是**被验证方自己写的字段**。
把 `passed=true` 当作证明，等于让被审计者自证清白。本脚本改为**重算**：
只信任 pre/post 计数、控制组计数、检索探针这三个可独立复核的量，
`passed` 字段本身不参与判定。

判定标准（V1–V6）
-----------------
* V1 计数正确性：每个必需存储在 pre 中 > 0，post 中 == 0
* V2 完整性：required_stores 覆盖全部存储，且 pre/post 两侧都含这些键
* V3 控制组保持：control_post 逐存储等于 control_pre
* V4 检索不可达：探针 returned_doc_ids 与 forbidden_doc_ids 均为空
* V5 轮次一致性：报告声明 N 轮，实际 N 轮全部满足 V1–V4（不替代二次删除实测）
* V6 证明绑定：证明能否唯一绑定到 (user, session)

四种校验策略
------------
* P1 仅计数         —— 只看 post 是否为 0
* P2 计数+完整性+控制组 —— 行业常见的"多存储计数 + 控制组"做法
* P3 本方案         —— V1–V5 全查
* P4 本方案+绑定    —— V1–V6 全查；演示密钥仅验证演示完整性

用法
----
    python experiments/scripts/deletion_proof_verify.py \
        --result experiments/results/raw/unlearning_20261025_113224Z.json \
        --out-dir experiments/results/deletion_proof
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import hmac
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

STORES = ["qdrant", "timescaledb", "neo4j", "session_file_cache"]

POLICIES = {
    "P1 仅计数": ["V1"],
    "P2 计数+控制组": ["V1", "V2", "V3"],
    "P3 本方案": ["V1", "V2", "V3", "V4", "V5"],
    # P4 在 P3 之上加证明绑定：任一计数或范围被改动而未重算摘要，即可识破。
    "P4 本方案+绑定": ["V1", "V2", "V3", "V4", "V5", "V6"],
}


def verify_counts(trial: dict, stores: list) -> tuple:
    """V1：每个存储在 pre 中确实有数据，在 post 中归零。"""
    pre = trial.get("target_pre_count") or {}
    post = trial.get("target_post_count") or {}
    if not isinstance(pre, dict) or not isinstance(post, dict):
        return False, "V1 计数必须是逐存储对象"
    for store in stores:
        if type(pre.get(store, 0)) is not int or type(post.get(store, 0)) is not int:
            return False, f"V1 {store} 计数必须为整数（不接受布尔、空值或字符串）"
        if pre.get(store, 0) <= 0:
            return False, f"V1 {store} 删除前计数为 {pre.get(store)}，无法证明发生过删除"
        if post.get(store, 0) != 0:
            return False, f"V1 {store} 删除后残留 {post.get(store)}"
    return True, "V1 通过"


def verify_completeness(trial: dict, stores: list) -> tuple:
    """V2：声明覆盖的存储必须真的在证据里出现。"""
    pre = trial.get("target_pre_count") or {}
    post = trial.get("target_post_count") or {}
    missing = [s for s in stores if s not in pre or s not in post] + \
              [s for s in STORES if s not in stores]
    if missing:
        return False, f"V2 缺失存储：{', '.join(sorted(set(missing)))}"
    return True, "V2 通过"


def verify_control(trial: dict) -> tuple:
    """V3：控制组必须完好，证明没有误删他人数据。"""
    pre = trial.get("control_pre_count") or {}
    post = trial.get("control_post_count") or {}
    stores = (trial.get("verification") or {}).get("required_stores") or STORES
    if not isinstance(pre, dict) or not isinstance(post, dict):
        return False, "V3 控制组计数必须是逐存储对象"
    missing = [store for store in stores if store not in pre or store not in post]
    if missing:
        return False, f"V3 缺少控制组存储计数：{', '.join(missing)}"
    for store in set(stores) | set(pre):
        if type(pre.get(store)) is not int or pre[store] <= 0:
            return False, f"V3 控制组 {store} 删除前无有效正计数，无法证明数据保留"
        if type(post.get(store)) is not int or post[store] != pre[store]:
            return False, f"V3 控制组 {store} 由 {pre[store]} 变为 {post.get(store)}"
    return True, "V3 通过"


def verify_probe(trial: dict) -> tuple:
    """V4：删除后检索必须拿不到目标文档。"""
    probe = trial.get("retrieval_probe")
    if not isinstance(probe, dict):
        return False, "V4 缺少检索探针结果"
    if any(not isinstance(probe.get(field), list)
           for field in ("returned_doc_ids", "forbidden_doc_ids")):
        return False, "V4 缺少有效 returned_doc_ids / forbidden_doc_ids 列表"
    returned = probe["returned_doc_ids"]
    forbidden = probe["forbidden_doc_ids"]
    if returned or forbidden:
        return False, f"V4 探针返回 {len(returned)} 条、越界 {len(forbidden)} 条"
    return True, "V4 通过"


def verify_idempotent(trials: list, expected: int | None = None) -> tuple:
    """V5：每一轮都必须独立满足 V1–V4；若声明了轮次，实际轮次必须与之相符。

    历史函数名保持兼容；重新 seed 的多轮实验不能证明同一作用域二次删除幂等。

    声明来源是证据顶层的 `expected_trials`（由产生方在运行前写入）。
    没有声明时退化为「至少 2 轮」——此时把 3 轮裁成 2 轮无法被识破，
    属于证据自身的可证伪边界，需由产生方补字段。
    """
    if expected is not None:
        if len(trials) != expected:
            return False, f"V5 声明 {expected} 轮，实际 {len(trials)} 轮（疑似轮次截断）"
        numbers = [trial.get("trial") for trial in trials]
        if numbers != list(range(1, expected + 1)):
            return False, f"V5 轮次编号不连续：{numbers}"

    if len(trials) < 2:
        return False, f"V5 仅 {len(trials)} 轮，不足以验证多轮一致性"
    for index, trial in enumerate(trials, start=1):
        stores = (trial.get("verification") or {}).get("required_stores") or STORES
        for check in (verify_counts, verify_completeness, verify_control, verify_probe):
            ok, detail = check(trial, stores) if check is verify_completeness or check is verify_counts else check(trial)
            if not ok:
                return False, f"V5 第 {index} 轮：{detail}"
    return True, f"V5 通过（{len(trials)} 轮）"


def canonical_digest(payload) -> str:
    """与产生方一致的规范化摘要（键排序、紧凑分隔符、UTF-8）。"""
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def binding_snapshot(trial: dict) -> dict:
    """V6 摘要覆盖的字段：范围指纹 + 轮次 + 四个计数 + 探针返回。"""
    return {
        "scope_sha256": trial.get("scope_sha256"),
        "trial": trial.get("trial"),
        "target_pre": trial.get("target_pre_count"),
        "target_post": trial.get("target_post_count"),
        "control_pre": trial.get("control_pre_count"),
        "control_post": trial.get("control_post_count"),
        "probe": (trial.get("retrieval_probe") or {}).get("returned_doc_ids"),
    }


EVIDENCE_HMAC_KEY_ENV = "EVIDENCE_HMAC_KEY"
_EVIDENCE_DEFAULT_KEY = b"context-keeper-evidence-demo-key-v1"


def evidence_key() -> tuple:
    """返回 (密钥, 来源)；与产生方 unlearning_eval.py 保持一致。"""
    raw = os.environ.get(EVIDENCE_HMAC_KEY_ENV, "").strip()
    if raw:
        return raw.encode("utf-8"), "env"
    return _EVIDENCE_DEFAULT_KEY, "default_demo"


def sign_snapshot(payload) -> tuple:
    """HMAC-SHA256 签名，返回 (签名, key_id, 密钥来源)。"""
    body = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    key, source = evidence_key()
    signature = hmac.new(key, body, hashlib.sha256).hexdigest()
    key_id = hashlib.sha256(key).hexdigest()[:12]
    return signature, key_id, source


def verify_binding(trial: dict, document: dict | None = None) -> tuple:
    """V6：重算 HMAC，判断证明是否仍绑定到原范围与原计数。

    与旧版的区别：旧版重算裸 SHA-256，任何人都能改数据后重算摘要；
    配置私有密钥时可复核证据完整性。公开演示密钥不能防止知晓密钥者伪造；
    两种情况都不能仅凭 HMAC 证明服务端实际执行了删除。
    """
    scope_sha = trial.get("scope_sha256")
    verification_id = trial.get("verification_id")
    signature = trial.get("signature")
    if not scope_sha or not verification_id:
        return False, "V6 证据未带 verification_id / scope_sha256，无法绑定会话"
    if not signature:
        return False, "V6 证据未签名（旧格式，摘要可被任意重算）"

    expected_signature, expected_key_id, expected_source = sign_snapshot(binding_snapshot(trial))
    for subject in [trial] + ([document] if document is not None else []):
        if subject.get("signature_alg", "HMAC-SHA256") != "HMAC-SHA256":
            return False, "V6 不支持的签名算法"
        if subject.get("key_id", expected_key_id) != expected_key_id:
            return False, "V6 签名密钥不匹配（key_id 不同）"
        if subject.get("key_source", expected_source) != expected_source:
            return False, "V6 密钥来源与实际验证密钥不一致"
    if not isinstance(signature, str) or not hmac.compare_digest(expected_signature.encode("ascii"), signature.encode("utf-8")):
        return False, "V6 计数快照被改动，HMAC 校验失败"
    if expected_signature[:32] != verification_id:
        return False, "V6 verification_id 与签名不一致"

    if document is not None:
        top_scope = document.get("scope_sha256")
        if top_scope and top_scope != scope_sha:
            return False, "V6 顶层 scope_sha256 与轮次不一致"
        scope = document.get("scope") or {}
        expected_scope = canonical_digest({
            "target_user_id": scope.get("target_user_id"),
            "target_session_id": scope.get("target_session_id"),
            "control_session_id": scope.get("control_session_id"),
            "collection": scope.get("collection"),
        })
        if expected_scope != scope_sha:
            return False, "V6 范围字段被改动，scope_sha256 不匹配"

        document_signature = document.get("signature")
        if not document_signature:
            return False, "V6 证据缺少整份签名"
        expected_document, _, _ = sign_snapshot({
            "scope_sha256": scope_sha,
            "trials": [binding_snapshot(item) for item in document.get("trials") or []],
        })
        if not isinstance(document_signature, str) or not hmac.compare_digest(expected_document.encode("ascii"), document_signature.encode("utf-8")):
            return False, "V6 整份证据签名不匹配（存在未声明的轮次改动）"

    label = "演示完整性；公开密钥不能防伪造" if expected_source == "default_demo" else "配置密钥完整性；不等于独立删除证明"
    return True, f"V6 通过（HMAC 签名与范围、计数一致；{label}）"


def verify_all_bindings(document: dict) -> tuple:
    """逐轮验证 ID、签名、密钥元信息，以及兼容格式的整份快照签名。"""
    trials = document.get("trials") or []
    if not trials:
        return False, "V6 证据中没有任何 trial"
    for index, trial in enumerate(trials, start=1):
        ok, detail = verify_binding(trial, document)
        if not ok:
            return False, f"V6 第 {index} 轮：{detail}"
    return True, f"V6 全部 {len(trials)} 轮通过；{detail}"


CHECKS = {
    "V1": verify_counts,
    "V2": verify_completeness,
    "V3": verify_control,
    "V4": verify_probe,
}


def evaluate(document: dict, policy_name: str) -> dict:
    """按策略复核整份证据，返回是否通过及首个失败原因。"""
    enforced = POLICIES[policy_name]
    trials = document.get("trials") or []
    if not trials:
        return {"passed": False, "reason": "证据中没有任何 trial"}

    trial = trials[0]
    stores = (trial.get("verification") or {}).get("required_stores") or STORES

    for check_id in enforced:
        if check_id == "V5":
            ok, detail = verify_idempotent(trials, document.get("expected_trials"))
        elif check_id == "V6":
            ok, detail = verify_all_bindings(document)
        elif check_id == "V1":
            ok, detail = verify_counts(trial, stores)
        elif check_id == "V2":
            ok, detail = verify_completeness(trial, stores)
        else:
            ok, detail = CHECKS[check_id](trial)
        if not ok:
            return {"passed": False, "reason": detail, "failed_check": check_id}

    return {"passed": True, "reason": "全部检查通过"}


def mutate(document: dict) -> list:
    """构造变造证据：内部不一致类 + 整体伪造类。"""
    cases = []

    def variant(name: str, kind: str, fn):
        forged = copy.deepcopy(document)
        fn(forged)
        cases.append({"id": name, "kind": kind, "document": forged})

    def drop_store(doc):
        doc["trials"][0]["target_post_count"].pop("qdrant", None)
        doc["trials"][0]["verification"]["target_post_count"].pop("qdrant", None)

    def leave_residual(doc):
        doc["trials"][0]["target_post_count"]["qdrant"] = 5

    def wipe_control(doc):
        for store in doc["trials"][0]["control_post_count"]:
            doc["trials"][0]["control_post_count"][store] = 0

    def probe_hit(doc):
        doc["trials"][0]["retrieval_probe"]["returned_doc_ids"] = ["elder_020_2026-06-06T03:43:43.194500"]

    def fake_scope(doc):
        for store in doc["trials"][0]["target_pre_count"]:
            doc["trials"][0]["target_pre_count"][store] = 0

    def shrink_stores(doc):
        doc["trials"][0]["verification"]["required_stores"] = ["qdrant"]

    def single_trial(doc):
        doc["trials"] = doc["trials"][:1]

    def full_forgery(doc):
        """整体伪造：把一份「什么都没删」的证据改写成完美通过的证明。"""
        trial = doc["trials"][0]
        for store in STORES:
            trial["target_pre_count"][store] = 30
            trial["target_post_count"][store] = 0
            trial["control_pre_count"][store] = 30
            trial["control_post_count"][store] = 30
        trial["retrieval_probe"]["returned_doc_ids"] = []
        trial["retrieval_probe"]["forbidden_doc_ids"] = []
        trial["status"] = "passed"

    def replay_across_session(doc):
        """跨会话重放：把第 1 轮证据配到另一个 session 上。"""
        doc["scope"] = dict(doc.get("scope") or {})
        doc["scope"]["target_session_id"] = "another_session"
        doc["scope"]["target_user_id"] = "another_user"

    variant("M01", "内部不一致", drop_store)
    variant("M02", "内部不一致", leave_residual)
    variant("M03", "内部不一致", wipe_control)
    variant("M04", "内部不一致", probe_hit)
    variant("M05", "内部不一致", fake_scope)
    variant("M06", "内部不一致", shrink_stores)
    variant("M07", "内部不一致", single_trial)
    variant("M08", "整体伪造", full_forgery)
    variant("M09", "整体伪造", replay_across_session)
    return cases


def main() -> int:
    parser = argparse.ArgumentParser(description="删除可验证性评估")
    parser.add_argument("--result", required=True)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args()

    with Path(args.result).open("r", encoding="utf-8") as handle:
        document = json.load(handle)

    baseline = evaluate(document, "P3 本方案")

    # 先验证原证据。对原证据都不通过的策略不能报告变造检出率，避免
    # 将「所有输入都拒绝」包装成「100% 检出」。旧未签名协议仍可运行 P1–P3。
    baseline_verdicts = {name: evaluate(document, name) for name in POLICIES}
    active_policies = [name for name, verdict in baseline_verdicts.items() if verdict["passed"]]

    cases = mutate(document) if document.get("trials") else []
    records = []
    for item in cases:
        verdicts = {name: evaluate(item["document"], name)["passed"] for name in active_policies}
        records.append({
            "id": item["id"],
            "kind": item["kind"],
            "verdicts": verdicts,
            "reasons": {name: evaluate(item["document"], name).get("reason", "") for name in active_policies},
        })

    summary = {}
    for name in POLICIES:
        if name not in active_policies:
            summary[name] = {
                "applicable": False,
                "reason": f"基线证据未通过：{baseline_verdicts[name]['reason']}",
                "detected": None, "total": 0, "detection_rate": None, "missed": [],
            }
            continue
        detected = sum(1 for record in records if not record["verdicts"][name])
        summary[name] = {
            "applicable": True,
            "detected": detected,
            "total": len(records),
            "detection_rate": detected / len(records) if records else None,
            "missed": [record["id"] for record in records if record["verdicts"][name]],
        }

    binding_ok, binding_detail = verify_all_bindings(document)
    _, key_source = evidence_key()
    evidence_level = ("demo_integrity" if key_source == "default_demo" else "authenticated_integrity") if binding_ok else "binding_unverified"
    evidence_label = {
        "demo_integrity": "演示完整性：使用公开演示密钥，不具备强防伪证明资格",
        "authenticated_integrity": "配置密钥的证据完整性：不等于独立删除证明",
        "binding_unverified": "绑定未验证：仅按已通过的计数与探针策略判定",
    }[evidence_level]

    result = {
        "schema_version": "deletion-proof-audit-v2",
        "source": args.result,
        "source_sha256": hashlib.sha256(Path(args.result).read_bytes()).hexdigest(),
        "trials": len(document.get("trials") or []),
        "overall_passed": document.get("passed"),
        "baseline_verdict": baseline,
        "policy_baselines": baseline_verdicts,
        "criteria": {
            "V1": "每个存储 pre>0 且 post==0",
            "V2": "required_stores 覆盖全部存储且两侧齐全",
            "V3": "控制组逐存储保持不变",
            "V4": "检索探针返回空",
            "V5": "每轮独立满足 V1–V4；不等于同一作用域二次删除幂等",
            "V6": "全部轮次的签名与范围、计数绑定可复核",
        },
        "binding": {
            "supported": binding_ok,
            "detail": binding_detail,
            "evidence_level": evidence_level,
            "evidence_label": evidence_label,
            "verifier_key_source": key_source,
            "strong_proof_eligible": False,
            "independent_deletion_verified": False,
        },
        "policies": summary,
        "cases": records,
        "caveat": [
            evidence_label,
            "HMAC 校验仅复核既有快照完整性，不能独立证明服务端真实删除；本次未联网、写入或删除业务数据",
            "旧协议签名覆盖范围、轮次、计数和 returned_doc_ids；不覆盖所有元数据及独立服务观测",
            "公开演示密钥持有者可以整体重签伪造数据；变造检出率仅描述未重签的构造样本",
            "重新 seed 的多轮删除不等于同一作用域二次删除幂等，仍需独立实测证据",
        ],
    }

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "deletion_proof_eval.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    lines = [
        f"# 删除可验证性评估（{result['trials']} 轮，来源 {Path(args.result).name}）",
        "",
        f"原始声明 passed = {result['overall_passed']}；按 V1–V5 重算："
        f"{'**通过**' if baseline['passed'] else '**未通过：' + baseline.get('reason', '') + '**'}",
        "",
        f"证明绑定（V6）：{binding_detail}",
        "",
        f"证据等级：{evidence_label}",
        "",
        "| 变造样本 | 类型 | " + " | ".join(POLICIES) + " |",
        "|---|---|" + "---|" * len(POLICIES),
    ]
    for record in records:
        cells = [("漏检" if record["verdicts"][name] else "检出")
                 if name in active_policies else "不适用" for name in POLICIES]
        lines.append(f"| {record['id']} | {record['kind']} | " + " | ".join(cells) + " |")
    lines += ["", "| 策略 | 检出 | 总数 | 检出率 | 漏检样本 |", "|---|---|---|---|---|"]
    for name, stats in summary.items():
        if not stats["applicable"]:
            lines.append(f"| {name} | 不适用 | — | — | {stats['reason']} |")
            continue
        rate = f"{stats['detection_rate']:.1%}" if stats["detection_rate"] is not None else "—"
        lines.append(
            f"| {name} | {stats['detected']} | {stats['total']} | "
            f"{rate} | {', '.join(stats['missed']) or '无'} |"
        )
    lines += ["", "证据边界：", ""] + [f"- {caveat}" for caveat in result["caveat"]]
    (out_dir / "deletion_proof_eval.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
