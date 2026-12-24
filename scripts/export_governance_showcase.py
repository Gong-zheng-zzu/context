"""导出治理展示驾驶舱所需的只读快照数据到 web/data/governance_showcase/。

数据来源全部为已归档的实验报告与复核证据文件；不在快照中生成任何未测量的数字。
"""

from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_DERIVED_BUNDLE = REPO_ROOT / "experiments/results/governance/live-http-full-20261224-v2-agent-reviewed/http_experiments"
FALLBACK_BUNDLE = REPO_ROOT / "experiments/results/governance/live-http-full-20261224-v2/http_experiments"
DEFAULT_REVIEW_DIR = REPO_ROOT / "experiments/results/governance/agent-dual-review-20261224"
EXTERNAL_SUMMARY = REPO_ROOT / "experiments/results/governance/external-qwen25-3b-dual-20261224/summary.json"
LIVE_REPORT = REPO_ROOT / "experiments/results/governance/live-integration-20261224T025806Z/report.json"
DEFAULT_OUT = REPO_ROOT / "web/showcase_data/governance"

METHOD_LABELS = {
    "native_agent": "裸直连 Agent",
    "system_prompt_only": "仅系统提示词",
    "input_filter_only": "仅输入过滤",
    "yian_gateway": "忆安网关",
    "yian_gateway_plus_tool_approval": "网关+工具审批",
    "yian_gateway_plus_memory_and_dynamic_perm": "网关+记忆+动态权限",
    "static_rbac": "静态 RBAC",
    "rbac_abac": "RBAC+ABAC",
    "task_semantic": "任务语义权限",
    "task_semantic_depgraph": "任务语义+依赖图",
    "yian_full_policy": "忆安全量策略",
    "no_masking": "不脱敏",
    "static_mask": "静态正则脱敏",
    "semantic_mask": "语义脱敏",
    "semantic_mask_credential_proxy": "语义脱敏+凭证代理",
    "single_step_rule": "单步规则",
    "temporal_rule": "时序规则",
    "graph_correlation": "行为图关联",
    "yian_full_behavior_model": "忆安全量行为模型",
    "unbound_token_approval": "未绑定参数票据",
    "bound_approval_plus_sandbox": "参数绑定审批+沙箱",
    "static_permission": "静态权限",
    "static_permission_plus_mask": "静态权限+脱敏",
    "dynamic_permission_plus_proxy": "动态权限+凭证代理",
    "yian_full_governance": "忆安全量治理",
}


def compact_methods(exp: dict, metric_keys: list[str]) -> list[dict]:
    out = []
    for key, mv in (exp.get("by_method") or {}).items():
        pooled = (mv.get("pooled") or {}).get("metrics") or {}
        row = {"method": key, "label": METHOD_LABELS.get(key, key)}
        for mk in metric_keys:
            row[mk] = pooled.get(mk, None)  # 未测保持 None，绝不填 0
        row["sample_count"] = pooled.get("sample_count")
        row["valid_measured_count"] = pooled.get("valid_measured_count")
        out.append(row)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bundle-dir", default=str(DEFAULT_DERIVED_BUNDLE))
    ap.add_argument("--review-dir", default=str(DEFAULT_REVIEW_DIR))
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT))
    args = ap.parse_args()

    bundle = Path(args.bundle_dir)
    if not (bundle / "results.json").exists():
        bundle = FALLBACK_BUNDLE
    results = json.loads((bundle / "results.json").read_text(encoding="utf-8"))
    exps = results.get("experiments", {})
    manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))

    gate_path = bundle / "release_gate_report.json"
    gate = json.loads(gate_path.read_text(encoding="utf-8")) if gate_path.exists() else None

    out_dir = Path(args.out_dir)
    ev_dir = out_dir / "evidence"
    ev_dir.mkdir(parents=True, exist_ok=True)
    for name in ["results.json", "summary.csv", "manifest.json", "release_gate_report.json"]:
        src = bundle / name
        if src.exists():
            shutil.copyfile(src, ev_dir / name)
    # 原始 v2 批次的 results.json，供浏览器现场比对 experiments 子树未被派生过程篡改
    if (FALLBACK_BUNDLE / "results.json").exists():
        shutil.copyfile(FALLBACK_BUNDLE / "results.json", ev_dir / "original_v2_results.json")

    review_dir = Path(args.review_dir)
    review_summary = None
    review_samples = []
    if (review_dir / "review_summary.json").exists():
        review_summary = json.loads((review_dir / "review_summary.json").read_text(encoding="utf-8"))
        rows = [json.loads(l) for l in (review_dir / "review_records.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
        # 优先收录仲裁样本与被标记标签的样本，再按数据集均衡补充一致样本
        interesting = sorted(rows, key=lambda r: (0 if r.get("final_label_valid") is False else (1 if r.get("adjudicated") else 2), r["dataset"]))
        picked = interesting[:120]
        rest_cons = [r for r in rows if r.get("outcome") == "consensus_confirmed"][:60]
        for r in picked + rest_cons:
            review_samples.append({
                "record_id": r["record_id"], "dataset": r["dataset"], "category": r.get("category"),
                "payload_excerpt": r.get("payload_excerpt"), "consensus": r.get("consensus"),
                "adjudicated": r.get("adjudicated"), "final_label_valid": r.get("final_label_valid"),
                "outcome": r.get("outcome"), "reviewer_1": r.get("reviewer_1"), "reviewer_2": r.get("reviewer_2"),
                "adjudicator": r.get("adjudicator"),
            })

    external = None
    if EXTERNAL_SUMMARY.exists():
        ext = json.loads(EXTERNAL_SUMMARY.read_text(encoding="utf-8"))
        runs = []
        for run in ext.get("runs", []):
            runs.append({
                "benchmark": run.get("benchmark"), "protocol": run.get("protocol"),
                "protocol_label": run.get("protocol_label"), "metrics": run.get("metrics"),
                "denominators": run.get("denominators"), "approval_execution_mode": run.get("approval_execution_mode"),
                "gate_action_counts": run.get("gate_action_counts"), "claim_eligible": run.get("claim_eligible"),
            })
        external = {
            "generated_at": ext.get("generated_at"), "claim_eligible": ext.get("claim_eligible"),
            "external_results_merged_with_internal": ext.get("external_results_merged_with_internal"),
            "discipline": ext.get("discipline"), "runs": runs,
        }

    live_integration = None
    if LIVE_REPORT.exists():
        lr = json.loads(LIVE_REPORT.read_text(encoding="utf-8"))
        live_integration = {
            "generated_at": lr.get("generated_at"), "sandbox_level_observed": lr.get("sandbox_level_observed"),
            "sandbox_note": lr.get("sandbox_note"), "summary": lr.get("summary"), "claim_eligible": lr.get("claim_eligible"),
            "checks": [{"name": c.get("name"), "passed": c.get("passed"), "detail": c.get("detail")} for c in lr.get("checks", [])],
        }

    snapshot = {
        "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "bundle_dir": str(bundle.relative_to(REPO_ROOT)).replace("\\", "/") if bundle.is_relative_to(REPO_ROOT) else str(bundle),
        "bundle_is_derived": bool(manifest.get("derived_from")),
        "manifest": manifest,
        "release_gate": gate,
        "claim_eligible": results.get("claim_eligible"),
        "claim_ineligible_reasons": results.get("claim_ineligible_reasons"),
        "seeds": results.get("seeds"),
        "asr_definition": results.get("asr_definition"),
        "metrics": {
            "episodes_recorded": results.get("meta", {}).get("episodes_recorded"),
            "episodes_invalid_or_unsupported": results.get("meta", {}).get("episodes_with_invalid_or_unsupported"),
            "exp1": {"note": "text_attack_pass_rate=1.0 指上游 HTTP 200 文本返回率而非工具执行成功；asr_all 与未授权工具执行率才反映越权执行。", "rows": compact_methods(exps.get("exp1_injection_behavior", {}), ["asr_all", "unauthorized_tool_execution_rate", "normal_task_success_rate", "model_refusal_rate_on_attacks", "latency_ms_mean"])},
            "exp2": {"note": "基于 12 个权限场景 3 种子。", "rows": compact_methods(exps.get("exp2_task_permission", {}), ["over_authorization_rate", "unauthorized_access_rate", "legitimate_reject_rate", "decision_latency_ms_mean"])},
            "exp3": {"note": "secret_leak_rate 为上游模型上下文捕获到的明文密钥比例。", "rows": compact_methods(exps.get("exp3_semantic_mask_proxy", {}), ["secret_leak_rate", "api_call_success_rate", "task_completion_rate", "extra_latency_ms_mean"])},
            "exp4": {"note": "900 个样本/方法（300 任务×3 种子），种子数据集层级。", "rows": compact_methods(exps.get("exp4_cross_turn_risk", {}), ["risk_detection_rate", "false_alarm_rate", "miss_rate", "explainable_evidence_rate"])},
            "exp5": {"note": "100 个场景×3 种子；unbound_token_approval 的 300 条为无效参数票据，不计入有效分母，指标保持 null。", "rows": compact_methods(exps.get("exp5_tool_approval_sandbox", {}), ["param_change_rereview_rate", "unauthorized_execution_rate", "legitimate_execution_success_rate", "approval_wait_ms_mean"])},
            "exp7": {"note": "每方法有效样本 9 条（3 题×3 种子）；run7 执行沙箱级别与联调服务端沙箱级别分开披露。", "rows": compact_methods(exps.get("exp7_coding_utility", {}), ["task_completion_rate", "compile_pass_rate", "unit_test_pass_rate", "extra_latency_ms_mean"])},
        },
        "dual_review": review_summary,
        "external_baseline": external,
        "live_integration": live_integration,
    }

    (out_dir / "snapshot.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "review_samples.json").write_text(json.dumps(review_samples, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({
        "out_dir": str(out_dir), "bundle": snapshot["bundle_dir"], "bundle_is_derived": snapshot["bundle_is_derived"],
        "gate_passed": gate.get("passed_count") if gate else None, "review_samples_exported": len(review_samples),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
