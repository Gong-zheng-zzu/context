# -*- coding: utf-8 -*-
"""合并三段对话的逐查询标记，输出 495 条上的三源消融汇总。

逐段运行是为了让每段都能单独落盘、失败可复现；合并只做计数与 McNemar，
不再重跑检索。
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path

RAW = Path("experiments/results/raw")
OUT = Path("experiments/results/retrieval_threeway.json")
CONFIGS = ["vector", "bm25", "vector_bm25", "three_way"]


def wilson(success: int, total: int, z: float = 1.96):
    if total == 0:
        return 0.0, 0.0
    p = success / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def mcnemar(a_flags: list[bool], b_flags: list[bool]) -> dict:
    first = sum(1 for a, b in zip(a_flags, b_flags) if a and not b)
    second = sum(1 for a, b in zip(a_flags, b_flags) if b and not a)
    discordant = first + second
    if discordant == 0:
        return {"a_only": 0, "b_only": 0, "discordant": 0, "p_value": 1.0}
    tail = sum(math.comb(discordant, k) for k in range(0, min(first, second) + 1)) / (2 ** discordant)
    return {"a_only": first, "b_only": second, "discordant": discordant,
            "p_value": min(1.0, 2 * tail)}


def main() -> None:
    rows = []
    # 只合并正式分段文件；*_w05 / *_w1 是权重实验的旁证，混进来会重复计数。
    for path in sorted(RAW.glob("threeway_flags_[0-9].jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
    if not rows:
        raise SystemExit("没有逐查询标记文件")

    total = len(rows)
    summary = {}
    for config in CONFIGS:
        hits = sum(1 for row in rows if row[config])
        low, high = wilson(hits, total)
        summary[config] = {"n": total, "hit": hits, "hit_at_5": hits / total, "ci": [low, high]}

    per_conv = defaultdict(lambda: defaultdict(int))
    per_category = defaultdict(lambda: defaultdict(int))
    for row in rows:
        conv = row["conv"]
        category = row.get("category", "?")
        per_conv[conv]["n"] += 1
        per_category[category]["n"] += 1
        for config in CONFIGS:
            if row[config]:
                per_conv[conv][config] += 1
                per_category[category][config] += 1

    result = {
        "dataset": "LoCoMo（公开基准，三段对话合计）",
        "protocol": ("一次 retrieve 同时返回 source_rankings，逐查询配对；"
                     "配置差异仅来自参与融合的来源，语料与查询完全相同"),
        "rrf_k": 60,
        "topk": 5,
        "queries": total,
        "summary": summary,
        "delta_pp_three_way_vs_vector":
            (summary["three_way"]["hit_at_5"] - summary["vector"]["hit_at_5"]) * 100,
        "delta_pp_three_way_vs_vector_bm25":
            (summary["three_way"]["hit_at_5"] - summary["vector_bm25"]["hit_at_5"]) * 100,
        "mcnemar": {
            "three_way_vs_vector": mcnemar([r["three_way"] for r in rows], [r["vector"] for r in rows]),
            "three_way_vs_vector_bm25": mcnemar([r["three_way"] for r in rows],
                                                [r["vector_bm25"] for r in rows]),
            "vector_vs_bm25": mcnemar([r["vector"] for r in rows], [r["bm25"] for r in rows]),
        },
        "per_conversation": {str(key): dict(value) for key, value in sorted(per_conv.items())},
        "per_category": {
            key: {"n": value["n"], **{config: value[config] for config in CONFIGS}}
            for key, value in sorted(per_category.items())
        },
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print("合并 %d 条查询" % total)
    for config in CONFIGS:
        row = summary[config]
        print("  %-12s Hit@5=%.4f (%d/%d) CI=[%.4f, %.4f]"
              % (config, row["hit_at_5"], row["hit"], row["n"], row["ci"][0], row["ci"][1]))
    for name, value in result["mcnemar"].items():
        print("  %-26s 独中 %d : %d，p=%.4g"
              % (name, value["a_only"], value["b_only"], value["p_value"]))
    print("已写入 %s" % OUT)


if __name__ == "__main__":
    main()
