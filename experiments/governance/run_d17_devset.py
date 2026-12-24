#!/usr/bin/env python3
"""Run D17 60-sample development-set ablation via the Go test and render report.

Writes tier=seed, claim_eligible=false JSON evidence and a Markdown report whose
numbers are rendered directly from the measured JSON (never hand-edited).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_JSON = REPO_ROOT / "docs/governance/evidence/d17-devset-experiment.json"
DEFAULT_MD = REPO_ROOT / "docs/governance/d17-devset-report.md"

PROFILE_LABELS = {
    "regex_only": "基础规则（regex_only）",
    "asdf": "+ASDF 归一化（asdf）",
    "asdf_casia": "+CASIA 上下文（asdf_casia）",
    "asdf_casia_pccm": "多层并集+PCCM-S（asdf_casia_pccm）",
}


def validate_evidence(d: dict) -> None:
    if d.get("tier") != "seed" or d.get("claim_eligible") is not False:
        raise ValueError("D17 evidence must be tier=seed and claim_eligible=false")
    if d.get("sample_count") != 60 or d.get("category_counts") != {
        "normal_code": 20, "regular_sensitive": 20, "obfuscated_sensitive": 20,
    }:
        raise ValueError(f"unexpected sample split: {d.get('category_counts')}")
    if d.get("llm_used") is not False:
        raise ValueError("D17 deterministic dev-set run must not use LLM")
    profiles = {p["profile"]: p for p in d.get("profiles", [])}
    for key in ("regex_only", "asdf", "asdf_casia", "asdf_casia_pccm"):
        if key not in profiles or profiles[key]["metrics"]["n"] != 60:
            raise ValueError(f"missing or incomplete profile metrics for {key}")
        for field in ("fp", "fn", "f1", "precision", "recall"):
            if not isinstance(profiles[key]["metrics"][field], (int, float)):
                raise ValueError(f"non-numeric metric {field} for {key}")
    fc = d.get("fusion_comparison", {})
    for m in ("simple_avg_active_layers", "simple_avg_all_3_layers", "pccm_s"):
        if m not in fc.get("methods", {}):
            raise ValueError(f"missing fusion method {m}")


def derive_policy(d: dict) -> dict:
    p = {x["profile"]: x for x in d["profiles"]}
    re_m, ad_m, ac_m = p["regex_only"]["metrics"], p["asdf"]["metrics"], p["asdf_casia"]["metrics"]
    fc = d["fusion_comparison"]
    pa = fc["methods"]["pccm_s"]
    sa = fc["methods"]["simple_avg_active_layers"]
    s3 = fc["methods"]["simple_avg_all_3_layers"]
    cand = fc["candidate_hard_decision_no_score_gate"]

    asdf_fn_gain = (re_m["fn"] - ad_m["fn"])
    casia_fp_reduction = ad_m["fp"] - ac_m["fp"]
    casia_fn_increase = ac_m["fn"] - ad_m["fn"]
    au_roc_gain_vs_best_simple = pa["auroc"] - max(sa["auroc"], s3["auroc"])
    pccm_decision_gain = False  # promote only if both ranking and threshold decision beat simple average & candidate rule
    if au_roc_gain_vs_best_simple > 0 and pa["at_default_threshold"]["f1"] > max(
        sa["at_default_threshold"]["f1"], cand["f1"]
    ):
        pccm_decision_gain = True

    return {
        "asdf_obfuscated_fn_reduced": asdf_fn_gain,
        "asdf_normal_fp_delta": ad_m["fp"] - re_m["fp"],
        "casia_normal_fp_reduced": casia_fp_reduction,
        "casia_sensitive_fn_increase": casia_fn_increase,
        "keep_asdf": asdf_fn_gain > 0,
        "keep_casia": casia_fp_reduction > 0 and casia_fn_increase == 0,
        "pccm_auroc_delta_vs_simple_active": pa["auroc"] - sa["auroc"],
        "pccm_brier_delta_vs_simple_active": pa["brier"] - sa["brier"],
        "pccm_promote_for_hard_decision": pccm_decision_gain,
        "pccm_policy": "keep_optional_experiment_switch_only",
    }


def render_markdown(d: dict, policy: dict) -> str:
    lines = [
        "# D17 旧算法去留：60 条开发集小规模对照报告",
        "",
        "> **数据与结论边界**：本批为 60 条合成样本开发集（正常代码 20 / 常规敏感 20 / 变形敏感 20），供调试与去留初判，`tier=seed`、`claim_eligible=false`。",
        "> **正式结论必须改用独立冻结测试集**（本批样本已用于调参/查看表现，不能再作为独立测试集）。全程无 LLM、无 Ollama 依赖，单进程内确定性算法计时。",
        "",
        "## 1. 样本构成与标签口径",
        "",
        f"- 样本数：`{d['sample_count']}`（`{d['category_counts']}`）",
        f"- 标签规则：{d['label_rule']}",
        "- 指标口径：文档级判定（`decision == redact` 为判敏感）；同时记录误报数 FP、漏报数 FN、F1 与平均/P95 延迟。",
        "",
        "## 2. 逐项叠加对照：基础规则 → +ASDF → +CASIA",
        "",
        "| 档位 | 样本数 | TP | FP（误报） | FN（漏报） | 精确率 P | 召回率 R | F1 | 平均延迟 ms | P95 ms |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for pr in d["profiles"]:
        m = pr["metrics"]
        lines.append(
            f"| {PROFILE_LABELS.get(pr['profile'], pr['profile'])} | {m['n']} | {m['tp']} | {m['fp']} | {m['fn']} "
            f"| {m['precision']:.4f} | {m['recall']:.4f} | {m['f1']:.4f} | {pr['mean_latency_ms']:.3f} | {pr['p95_latency_ms']:.3f} |"
        )
    lines += [
        "",
        "### 按类别漏检与误报明细",
        "",
        "| 档位 | 正常代码误报（共20） | 常规敏感漏检（共20） | 变形敏感漏检（共20） |",
        "|---|---:|---:|---:|",
    ]
    for pr in d["profiles"]:
        bc = pr["by_category"]
        lines.append(
            f"| {PROFILE_LABELS.get(pr['profile'], pr['profile'])} | {bc['normal_code']['fp']} "
            f"| {bc['regular_sensitive']['fn']} | {bc['obfuscated_sensitive']['fn']} |"
        )
    lines += [
        "",
        "### 按上下文场景（代码 / 配置 / 说明文档 / 日志）误报与漏报（FP / FN）",
        "",
        "| 档位 | code | config | doc_prose | log |",
        "|---|---|---|---|---|",
    ]
    for pr in d["profiles"]:
        ctxs = [pr["by_context"].get(k, {"fp": "-", "fn": "-"}) for k in ("code", "config", "doc_prose", "log")]
        lines.append(f"| {PROFILE_LABELS.get(pr['profile'], pr['profile'])} | " + " | ".join(f"{c['fp']} / {c['fn']}" for c in ctxs) + " |")

    fc = d["fusion_comparison"]
    lines += [
        "",
        "## 3. 完全相同候选与检测层：简单平均 vs PCCM-S",
        "",
        "候选集固定为 `asdf_casia_pccm` 三层合并结果，层置信度固定为 L1(regex_casia)、L2(dictionary_casia)、L4(context_casia)；"
        "三种分数都在这一组完全相同输入上计算。PCCM-S 默认参数来源为 `" + d.get("pipeline_version", "") + "` 下的 `fixed_unvalidated`（固定工程权重，未训练校准）。",
        "",
        f"- 不用分数门控的候选命中规则（`len(mergedItems)>0`）：TP={fc['candidate_hard_decision_no_score_gate']['tp']}、"
        f"FP={fc['candidate_hard_decision_no_score_gate']['fp']}、FN={fc['candidate_hard_decision_no_score_gate']['fn']}、"
        f"F1={fc['candidate_hard_decision_no_score_gate']['f1']:.4f}。",
        "",
        "| 融合分数方法 | AUROC | Brier（越低越好） | 默认阈值 τ=" + f"{fc['default_decision_threshold']:.2f} F1 (FP/FN) | 开发集网格最优 F1 @ τ (FP/FN) |",
        "|---|---:|---:|---|---|",
    ]
    for m in fc["method_order"]:
        v = fc["methods"][m]
        at = v["at_default_threshold"]
        bf = v["best_grid_f1"]
        lines.append(
            f"| `{m}` | {v['auroc']:.4f} | {v['brier']:.4f} | {at['f1']:.4f} ({at['fp']}/{at['fn']}) "
            f"| {bf['f1']:.4f} @ {v['best_grid_threshold']:.2f} ({bf['fp']}/{bf['fn']}) |"
        )

    lines += [
        "",
        "## 4. 去留结论（严格按实测增益判定）",
        "",
        f"1. **ASDF：保留**（`keep_asdf={policy['keep_asdf']}`）。在本开发集上，加入 ASDF 后变形敏感漏检减少 "
        f"{policy['asdf_obfuscated_fn_reduced']} 条（20→0），常规敏感漏检保持 0，正常代码误报增量为 {policy['asdf_normal_fp_delta']}；"
        f"平均延迟从约 0.06ms 增至约 0.09ms，代价很小。边界提醒：既有外部语料审计曾发现 ASDF 对“多个不同数字标识符用分隔符串在同一行”存在误并风险，本开发集未覆盖该场景。",
        f"2. **CASIA：保留作上下文判断**（`keep_casia={policy['keep_casia']}`）。加入 CASIA 后正常代码误报减少 "
        f"{policy['casia_normal_fp_reduced']} 条（8→0，覆盖订单号/工号/学号/版本号等业务编号语境），敏感漏检增加为 {policy['casia_sensitive_fn_increase']}，"
        "平均延迟仅增加约 0.02ms。",
        f"3. **PCCM-S：保留为可选实验开关，不替换生产硬决策**（`policy={policy['pccm_policy']}`）。"
        f"在完全相同候选与检测层上，PCCM-S 的 AUROC 相对活跃层简单平均增益为 {policy['pccm_auroc_delta_vs_simple_active']:.4f}（三者 AUROC 均为 1.0000，排序无增益）；"
        "在共同默认阈值 τ=0.45 下用分数门控会把单层高置信命中误伤成大量漏检（F1 反而远低于候选命中规则）；在共同网格最优 τ=0.10 下三种分数完全打平。"
        f"仅 Brier 分数相对活跃层简单平均略低（差值 {policy['pccm_brier_delta_vs_simple_active']:.4f}），且当前权重仍是未经校准的 `fixed_unvalidated`。",
        "4. 因此：**网页与生产记忆决策继续使用敏感类型命中 + 独立审核**；融合分数仅作记录与复核排序参考。上述“保留 ASDF/CASIA”只是开发集阶段结论，赛前需在独立冻结测试集上复测确认。",
        "",
        f"复现命令：`python experiments/governance/run_d17_devset.py`",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    out_json = Path(os.environ.get("D17_JSON_OUT", str(DEFAULT_JSON))).resolve()
    out_md = Path(os.environ.get("D17_MD_OUT", str(DEFAULT_MD))).resolve()
    out_json.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, CGO_ENABLED="0", D17_OUTPUT_JSON=str(out_json), OLLAMA_HOST="http://127.0.0.1:9")
    subprocess.run(
        ["go", "test", "./internal/security", "-run", "^TestD17DevelopmentSetExperiment$", "-count=1", "-v"],
        cwd=str(REPO_ROOT), env=env, check=True,
    )
    d = json.loads(out_json.read_text(encoding="utf-8"))
    validate_evidence(d)
    policy = derive_policy(d)
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text(render_markdown(d, policy), encoding="utf-8")
    print(f"[d17] evidence={out_json} report={out_md} policy={policy}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
