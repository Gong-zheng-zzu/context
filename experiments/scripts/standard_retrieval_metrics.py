#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""统一口径的检索评测：从逐查询排名重算指标，并给出区间与配对检验。

为什么需要这个脚本
------------------
此前的检索材料里同一个指标存在多个数值（例如 Precision@5 既有 0.0687 又有 0.25），
根因不是算错，而是**口径没有写清**：有人用 hits/5，有人用 hits/实际返回条数。
本脚本只保留一种定义，并在输出里显式打印定义，供评审逐条核对。

指标定义（k 由输入数据实际可用的返回条数决定，本仓库当前为 5）
------------------------------------------------------------
* 相关性：二值。查询集每题只有一个 ``ground_truth_docs``（已由数据核验）。
* ``hit@k``    文档是否出现在前 k 名
* ``MRR@k``    hit 时为 1/rank，否则 0
* ``P@k``      hits / k（分母固定为 k，不随实际返回条数变化）
* ``R@k``      hits / len(ground_truth_docs)（本数据集中等价于 hit@k）
* ``nDCG@k``   二值增益下为 1/log2(rank+1)，rank 为真值文档名次

不变式（脚本会断言，防止把不可能的值写进材料）
----------------------------------------------
当每题只有 1 条真值且 k=5 时，``P@5`` 的数学上限是 1/5 = 0.2。任何大于 0.2 的
``precision_at_5`` 都说明分母不是 k，必须改写或重算。

用法
----
    python experiments/scripts/standard_retrieval_metrics.py \
        --baseline experiments/results/raw/retrieval_20260920_115332.json \
        --treatment experiments/results/raw/retrieval_20260920_115358.json \
        --groundtruth experiments/datasets/retrieval_groundtruth/competition_queries_300_auto.json \
        --out-dir experiments/results/standard_metrics
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from stat_tools import (  # noqa: E402
    DEFAULT_RESAMPLES,
    DEFAULT_SEED,
    mcnemar_exact,
    mean_bootstrap_ci,
    paired_bootstrap_ci,
    wilson_ci,
)

METRIC_KEYS = ("hit", "mrr", "precision", "recall", "ndcg")


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def load_ground_truth(path: Path) -> dict:
    raw = load_json(path)
    queries = raw["queries"] if isinstance(raw, dict) else raw
    return {item["query_id"]: item for item in queries}


def per_query_metrics(ranked_docs: list, ground_truth_docs: list, k: int) -> dict:
    """按上面的定义计算单条查询的五个指标。"""
    gt = set(ground_truth_docs)
    top_k = ranked_docs[:k]

    hits = sum(1 for doc in top_k if doc in gt)
    rank = 0
    for index, doc in enumerate(top_k, start=1):
        if doc in gt:
            rank = index
            break

    return {
        "k": k,
        "hit": 1.0 if hits > 0 else 0.0,
        "mrr": 1.0 / rank if rank else 0.0,
        "precision": hits / k,
        "recall": hits / len(gt) if gt else 0.0,
        "ndcg": 1.0 / math.log2(rank + 1) if rank else 0.0,
        "rank": rank,
        "returned": len(top_k),
    }


def collect(run: dict, ground_truth: dict, k: int) -> dict:
    """把一次运行拆成逐查询指标表，并核对真值与返回是否对齐。"""
    rows = []
    missing = []
    fused_modes = Counter()

    for item in run.get("detailed_results", []):
        query_id = item.get("query_id")
        gt = ground_truth.get(query_id)
        if gt is None:
            missing.append(query_id)
            continue

        metrics = per_query_metrics(
            item.get("retrieved_docs") or [],
            gt.get("ground_truth_docs") or [],
            k,
        )
        metrics["query_id"] = query_id
        metrics["query_type"] = gt.get("query_type") or item.get("query_type") or "unknown"
        rows.append(metrics)
        fused_modes[str(item.get("fusion_mode"))] += 1

    if missing:
        raise SystemExit(f"真值缺失 {len(missing)} 条，例如 {missing[:3]}")

    return {"rows": rows, "fusion_modes": dict(fused_modes)}


def summarise(rows: list, seed: int, resamples: int) -> dict:
    """点估计 + 95% bootstrap 区间；比例型指标额外给 Wilson 区间。"""
    out = {}
    for key in METRIC_KEYS:
        values = [row[key] for row in rows]
        stats = mean_bootstrap_ci(values, resamples=resamples, seed=seed)
        entry = {
            "mean": stats["point"],
            "ci_low": stats["ci_low"],
            "ci_high": stats["ci_high"],
            "n": stats["sample_size"],
        }
        if key in ("hit", "precision", "recall"):
            hits = sum(1 for value in values if value > 0)
            entry["wilson"] = wilson_ci(hits, len(values))
        out[key] = entry
    return out


def compare(base_rows: list, treat_rows: list, seed: int, resamples: int) -> dict:
    """配对差值 + 精确 McNemar。逐查询一一配对，任一缺失即报错。"""
    base = {row["query_id"]: row for row in base_rows}
    treat = {row["query_id"]: row for row in treat_rows}
    shared = sorted(set(base) & set(treat))
    if len(shared) != len(base_rows) or len(shared) != len(treat_rows):
        raise SystemExit(
            f"配对不完整：baseline={len(base_rows)} treatment={len(treat_rows)} 交集={len(shared)}"
        )

    deltas = {}
    for key in METRIC_KEYS:
        differences = [treat[qid][key] - base[qid][key] for qid in shared]
        stats = paired_bootstrap_ci(differences, resamples=resamples, seed=seed)
        deltas[key] = {
            "delta": stats["mean_diff"],
            "ci_low": stats["ci_low"],
            "ci_high": stats["ci_high"],
            "crosses_zero": stats["crosses_zero"],
        }

    wins = sum(1 for qid in shared if treat[qid]["hit"] > base[qid]["hit"])
    losses = sum(1 for qid in shared if treat[qid]["hit"] < base[qid]["hit"])
    mcnemar = mcnemar_exact(wins, losses)

    return {"n_paired": len(shared), "deltas": deltas, "mcnemar_hit": mcnemar}


def by_query_type(rows: list) -> dict:
    buckets = defaultdict(list)
    for row in rows:
        buckets[row["query_type"]].append(row)
    return {
        qtype: {
            "n": len(items),
            "hit": sum(item["hit"] for item in items) / len(items),
            "mrr": sum(item["mrr"] for item in items) / len(items),
            "ndcg": sum(item["ndcg"] for item in items) / len(items),
        }
        for qtype, items in sorted(buckets.items())
    }


def format_table(result: dict) -> str:
    lines = [
        "| 指标 | 基线 | RRF | 配对差值 95% CI | 跨 0 |",
        "|---|---|---|---|---|",
    ]
    labels = {
        "hit": "hit@k",
        "mrr": "MRR@k",
        "precision": "P@k",
        "recall": "R@k",
        "ndcg": "nDCG@k",
    }
    for key in METRIC_KEYS:
        base = result["baseline"]["metrics"][key]
        treat = result["treatment"]["metrics"][key]
        delta = result["comparison"]["deltas"][key]
        crosses = "是" if delta["ci_low"] <= 0 <= delta["ci_high"] else "否"
        lines.append(
            f"| {labels[key]} | {base['mean']:.4f} [{base['ci_low']:.4f}, {base['ci_high']:.4f}] "
            f"| **{treat['mean']:.4f}** [{treat['ci_low']:.4f}, {treat['ci_high']:.4f}] "
            f"| {delta['delta']:+.4f} [{delta['ci_low']:+.4f}, {delta['ci_high']:+.4f}] | {crosses} |"
        )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="统一口径的检索评测")
    parser.add_argument("--baseline", required=True, help="基线运行结果 JSON")
    parser.add_argument("--treatment", required=True, help="待评测运行结果 JSON")
    parser.add_argument("--groundtruth", required=True, help="查询集真值 JSON")
    parser.add_argument("--out-dir", required=True, help="输出目录")
    parser.add_argument("--resamples", type=int, default=DEFAULT_RESAMPLES)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args()

    base_run = load_json(Path(args.baseline))
    treat_run = load_json(Path(args.treatment))
    ground_truth = load_ground_truth(Path(args.groundtruth))

    # k 取两次运行里最小的实际返回条数：返回不齐时以最保守的口径为准。
    k_base = min((len(item.get("retrieved_docs") or []) for item in base_run["detailed_results"]), default=0)
    k_treat = min((len(item.get("retrieved_docs") or []) for item in treat_run["detailed_results"]), default=0)
    k = min(k_base, k_treat)
    if k <= 0:
        raise SystemExit("运行结果里没有可用的排名列表（retrieved_docs 为空）")

    base = collect(base_run, ground_truth, k)
    treat = collect(treat_run, ground_truth, k)

    result = {
        "definition": {
            "k": k,
            "relevance": "binary",
            "ground_truth_per_query": "single doc (verified from dataset)",
            "precision_denominator": "k (fixed)",
            "recall_denominator": "len(ground_truth_docs)",
            "not_available": [
                "Recall@100 / nDCG@10：当前运行只返回前 5 条，无法计算 k>5 的指标，"
                "需要在评测接口上放大 top_k 后重跑",
            ],
            "statistics": {
                "resamples": args.resamples,
                "seed": args.seed,
                "confidence": 0.95,
            },
        },
        "inputs": {
            "baseline": str(args.baseline),
            "treatment": str(args.treatment),
            "groundtruth": str(args.groundtruth),
            "baseline_queries": len(base["rows"]),
            "treatment_queries": len(treat["rows"]),
            "baseline_fusion_modes": base["fusion_modes"],
            "treatment_fusion_modes": treat["fusion_modes"],
        },
        "baseline": {
            "metrics": summarise(base["rows"], args.seed, args.resamples),
            "by_query_type": by_query_type(base["rows"]),
        },
        "treatment": {
            "metrics": summarise(treat["rows"], args.seed, args.resamples),
            "by_query_type": by_query_type(treat["rows"]),
        },
        "comparison": compare(base["rows"], treat["rows"], args.seed, args.resamples),
    }

    # 不变式：单真值 + k 固定分母时，P@k 不可能超过 1/k。
    for name in ("baseline", "treatment"):
        precision = result[name]["metrics"]["precision"]["mean"]
        if precision > 1.0 / k + 1e-9:
            raise SystemExit(
                f"{name} 的 P@{k}={precision:.4f} 超过 1/k={1.0 / k:.4f}，分母口径不一致"
            )

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    metrics_path = out_dir / "retrieval_standard_metrics.json"
    metrics_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    table = format_table(result)
    markdown = "\n".join(
        [
            f"# 检索评测（k={k}，二值相关性，{len(base['rows'])} 条配对查询）",
            "",
            table,
            "",
            f"命中率精确 McNemar：wins={result['comparison']['mcnemar_hit'].get('wins')}，"
            f"losses={result['comparison']['mcnemar_hit'].get('losses')}，"
            f"双侧精确 p={result['comparison']['mcnemar_hit'].get('two_sided_exact_p')}",
            "",
            "区间为 95% bootstrap 百分位区间（配对差值同法），比例为 Wilson 区间。",
        ]
    )
    (out_dir / "retrieval_standard_metrics.md").write_text(markdown, encoding="utf-8")

    csv_lines = ["metric,baseline,rrf,delta,ci_low,ci_high"]
    for key in METRIC_KEYS:
        csv_lines.append(
            ",".join(
                [
                    key,
                    f"{result['baseline']['metrics'][key]['mean']:.6f}",
                    f"{result['treatment']['metrics'][key]['mean']:.6f}",
                    f"{result['comparison']['deltas'][key]['delta']:.6f}",
                    f"{result['comparison']['deltas'][key]['ci_low']:.6f}",
                    f"{result['comparison']['deltas'][key]['ci_high']:.6f}",
                ]
            )
        )
    (out_dir / "retrieval_standard_metrics.csv").write_text("\n".join(csv_lines) + "\n", encoding="utf-8")

    print(markdown)
    print()
    print(f"输出：{metrics_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
