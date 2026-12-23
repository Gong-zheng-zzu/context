# -*- coding: utf-8 -*-
"""汇总 LoCoMo 多段对话结果：合并 Hit@5、Wilson 区间、配对 McNemar 检验、分类型对比。"""

import io
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

DIR = Path("experiments/results/raw/locomo")


def wilson(success, total, z=1.96):
    if total == 0:
        return 0.0, 0.0
    p = success / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def mcnemar_exact(b, c):
    """双侧精确 McNemar：b/c 为两种方法结果不一致的配对数量。"""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)
    return min(1.0, 2 * tail)


def main():
    files = sorted(DIR.glob("conv*.json"))
    if not files:
        print("没有找到 locomo 结果文件")
        return

    system_hits = bm25_hits = total = 0
    b = c = 0
    per_cat = defaultdict(lambda: {"n": 0, "system": 0, "bm25": 0})

    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        sys_flags = data["system_hits"]
        bm_flags = data["bm25_hits"]
        cats = data["categories"]
        total += len(sys_flags)
        system_hits += sum(sys_flags)
        bm25_hits += sum(bm_flags)
        for s, m, cat in zip(sys_flags, bm_flags, cats):
            if s and not m:
                b += 1
            elif m and not s:
                c += 1
            bucket = per_cat[str(cat)]
            bucket["n"] += 1
            bucket["system"] += s
            bucket["bm25"] += m

    s_low, s_high = wilson(system_hits, total)
    b_low, b_high = wilson(bm25_hits, total)
    p_value = mcnemar_exact(b, c)

    print("LoCoMo 汇总（%d 段对话，%d 条查询）" % (len(files), total))
    print("  系统（三维 + RRF） Hit@5 = %.4f (%d/%d)  Wilson95%%=[%.4f, %.4f]" % (
        system_hits / total, system_hits, total, s_low, s_high))
    print("  BM25 基线          Hit@5 = %.4f (%d/%d)  Wilson95%%=[%.4f, %.4f]" % (
        bm25_hits / total, bm25_hits, total, b_low, b_high))
    print("  绝对提升 %.4f（%.2f 个百分点）" % ((system_hits - bm25_hits) / total,
                                              (system_hits - bm25_hits) / total * 100))
    print("  配对 McNemar：系统独中 %d，BM25 独中 %d，双侧 p = %.4f" % (b, c, p_value))
    print("\n分类型:")
    print("  %-6s %5s %10s %10s" % ("cat", "n", "系统", "BM25"))
    for cat in sorted(per_cat, key=lambda x: int(x) if x.isdigit() else 99):
        row = per_cat[cat]
        print("  %-6s %5d %10.4f %10.4f" % (cat, row["n"], row["system"] / row["n"], row["bm25"] / row["n"]))

    out = Path("experiments/results/locomo_summary.json")
    out.write_text(json.dumps({
        "dataset": "LoCoMo (ACL 2024), 3 conversations",
        "queries": total,
        "system": {"hit@5": system_hits / total, "hits": system_hits, "ci": [s_low, s_high]},
        "bm25": {"hit@5": bm25_hits / total, "hits": bm25_hits, "ci": [b_low, b_high]},
        "delta_pp": (system_hits - bm25_hits) / total * 100,
        "mcnemar": {"system_only": b, "bm25_only": c, "p_value": p_value},
        "per_category": {k: {"n": v["n"], "system": v["system"] / v["n"], "bm25": v["bm25"] / v["n"]}
                         for k, v in per_cat.items()},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n写入 %s" % out)


if __name__ == "__main__":
    main()
