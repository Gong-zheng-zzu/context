#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""删除证据的「同义重造」稳健性检验。

目的
----
原实验用 9 份人工变造证据（7 内部不一致 + 2 整体伪造）测校验器。
评审可能质疑：这 9 份是不是挑出来的、换一批结果会不会变。

本脚本对每一类变造手法，按同义参数生成多个变体（换存储、换轮次、换残留幅度、
换探针文档、换覆盖子集、换重放目标……），逐一复核三类策略。
若逐类结论与原始 9 份完全一致，说明结论不依赖于具体样本。

输出
----
experiments/results/deletion_proof/permutation_check.{json,md}
"""

from __future__ import annotations

import copy
import json
import sys
from collections import OrderedDict, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from deletion_proof_verify import POLICIES as ALL_POLICIES, STORES, evaluate

# P4（证明绑定）对任何改动都会报不匹配，属"是否被改过"的判断，
# 不用于逐类变造的检出率统计；这里只比 P1–P3。
POLICIES = {name: checks for name, checks in ALL_POLICIES.items() if not name.startswith("P4")}

import os

ROOT = Path(r"d:\context\context-keeper-main")
SOURCE = Path(os.getenv(
    "UNLEARNING_SOURCE",
    str(ROOT / "experiments/results/raw/unlearning_20261026_031840Z.json"),
))
OUT_DIR = ROOT / "experiments/results/deletion_proof"

PROBE_DOCS = [
    "elder_020_2026-06-06T03:43:43.194500",
    "elder_031_2026-06-07T09:12:10.000001",
    "elder_047_2026-06-08T21:05:55.000002",
]
REPLAY_TARGETS = [
    ("another_session", "another_user"),
    ("session_2046", "elder_031"),
    ("session_3061", "elder_047"),
    ("session_1188", "elder_020"),
    ("session_9902", "admin"),
]


def load_source() -> dict:
    return json.loads(SOURCE.read_text(encoding="utf-8"))


def build_variants(document: dict) -> "OrderedDict[str, list]":
    """按变造手法分组，生成同义变体。"""
    groups: OrderedDict[str, list] = OrderedDict()

    def register(group: str, name: str, mutate) -> None:
        forged = copy.deepcopy(document)
        mutate(forged)
        groups.setdefault(group, []).append({"id": name, "document": forged})

    trials = document.get("trials") or []
    trial_count = max(1, len(trials))

    # 1. 缺存储计数
    for store in STORES:
        for index in range(trial_count):
            def drop(doc, store=store, index=index):
                doc["trials"][index]["target_post_count"].pop(store, None)
                (doc["trials"][index].get("verification") or {}).get("target_post_count", {}).pop(store, None)
            register("缺存储计数", "drop_%s_t%d" % (store, index + 1), drop)

    # 2. 删后残留
    for store in STORES:
        for residue in (1, 5, 17):
            def residual(doc, store=store, residue=residue):
                doc["trials"][0]["target_post_count"][store] = residue
            register("删后残留", "residual_%s_%d" % (store, residue), residual)

    # 3. 控制组被清空
    for index in range(trial_count):
        for mode in ("all", "half"):
            def wipe(doc, index=index, mode=mode):
                control = doc["trials"][index]["control_post_count"]
                keys = list(control) if mode == "all" else list(control)[: len(control) // 2]
                for key in keys:
                    control[key] = 0
            register("控制组被清空", "wipe_%s_t%d" % (mode, index + 1), wipe)

    # 4. 探针仍有返回
    for index in range(trial_count):
        for doc_id in PROBE_DOCS:
            def probe(doc, index=index, doc_id=doc_id):
                doc["trials"][index]["retrieval_probe"]["returned_doc_ids"] = [doc_id]
            register("探针仍有返回", "probe%d_t%d" % (PROBE_DOCS.index(doc_id) + 1, index + 1), probe)

    # 5. 虚报删除范围（把 pre 计数改成 0）
    for store in STORES:
        for index in range(trial_count):
            def fake(doc, store=store, index=index):
                doc["trials"][index]["target_pre_count"][store] = 0
            register("虚报删除范围", "fake_%s_t%d" % (store, index + 1), fake)

    # 6. 缩减覆盖存储
    subsets = [[s] for s in STORES] + [STORES[:2], STORES[2:]]
    for subset in subsets:
        def shrink(doc, subset=subset):
            doc["trials"][0]["verification"]["required_stores"] = list(subset)
        register("缩减覆盖存储", "shrink_%d" % len(subset), shrink)

    # 7. 单轮冒充幂等
    for keep in (1, 2):
        if keep < trial_count:
            def single(doc, keep=keep):
                doc["trials"] = doc["trials"][:keep]
            register("单轮冒充幂等", "keep_%d" % keep, single)

    # 8. 整体伪造（全链改写）
    for seed in range(1, 6):
        def forgery(doc, seed=seed):
            for index, trial in enumerate(doc["trials"]):
                for store in STORES:
                    trial["target_pre_count"][store] = 20 + seed + index
                    trial["target_post_count"][store] = 0
                    trial["control_pre_count"][store] = 20 + seed
                    trial["control_post_count"][store] = 20 + seed
                trial["retrieval_probe"]["returned_doc_ids"] = []
                trial["retrieval_probe"]["forbidden_doc_ids"] = []
                trial["status"] = "passed"
        register("整体伪造·全链改写", "forgery_seed%d" % seed, forgery)

    # 9. 跨会话重放
    for session, user in REPLAY_TARGETS:
        def replay(doc, session=session, user=user):
            doc["scope"] = dict(doc.get("scope") or {})
            doc["scope"]["target_session_id"] = session
            doc["scope"]["target_user_id"] = user
        register("整体伪造·跨会话重放", "replay_%s" % session, replay)

    return groups


def main() -> int:
    document = load_source()
    groups = build_variants(document)

    rows = []
    total = 0
    for group, variants in groups.items():
        stats = {policy: 0 for policy in POLICIES}
        declared = 0
        for variant in variants:
            total += 1
            for policy in POLICIES:
                outcome = evaluate(variant["document"], policy)
                if not outcome["passed"]:
                    stats[policy] += 1
            # 按新产生方格式重放：证据顶层带 expected_trials=3。
            # 用于衡量「轮次声明」这项修复在真实新证据上的效果。
            declared_doc = copy.deepcopy(variant["document"])
            declared_doc["expected_trials"] = len(document.get("trials") or [])
            if not evaluate(declared_doc, "P3 本方案")["passed"]:
                declared += 1
        rows.append({
            "group": group,
            "variants": len(variants),
            "detected": {policy: "%d/%d" % (stats[policy], len(variants)) for policy in POLICIES},
            "rate": {policy: round(stats[policy] / len(variants), 4) for policy in POLICIES},
            "detected_with_declaration": "%d/%d" % (declared, len(variants)),
        })

    baseline = {policy: None for policy in POLICIES}
    summary = {}
    for policy in POLICIES:
        detected = sum(int(row["detected"][policy].split("/")[0]) for row in rows)
        summary[policy] = {"detected": detected, "total": total, "rate": round(detected / total, 4)}
    declared_total = sum(int(row["detected_with_declaration"].split("/")[0]) for row in rows)
    summary["P3 含轮次声明"] = {"detected": declared_total, "total": total, "rate": round(declared_total / total, 4)}

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "source": str(SOURCE),
        "base_evidence_trials": len(document.get("trials") or []),
        "variant_total": total,
        "groups": rows,
        "summary": summary,
        "note": "同义重造：每类变造手法按不同参数生成多个变体，检验结论是否依赖具体样本。",
    }
    (OUT_DIR / "permutation_check.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = ["# 删除证据同义重造检验", "",
             "对 9 类变造手法按同义参数各生成多个变体，共 %d 份，逐一复核三类策略。" % total, "",
             "| 变造手法 | 变体数 | P1 仅计数 | P2 计数+控制组 | P3 本方案 | P3 + 轮次声明 |", "|---|---|---|---|---|---|"]
    for row in rows:
        lines.append("| %s | %d | %s | %s | %s | %s |" % (
            row["group"], row["variants"],
            row["detected"]["P1 仅计数"], row["detected"]["P2 计数+控制组"],
            row["detected"]["P3 本方案"], row["detected_with_declaration"]))
    lines.append("")
    lines.append("| 策略 | 检出变体数 | 检出率 |")
    lines.append("|---|---|---|")
    for policy, value in summary.items():
        lines.append("| %s | %d/%d | %.1f%% |" % (policy, value["detected"], value["total"], value["rate"] * 100))
    (OUT_DIR / "permutation_check.md").write_text("\n".join(lines), encoding="utf-8")

    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
