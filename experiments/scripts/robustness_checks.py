# -*- coding: utf-8 -*-
"""稳健性检验：样本量-估计稳定性 + 多重比较校正。

输出到 experiments/results/robustness/：
  - sample_size_curve.json / .md
  - multiple_comparison.md
  - fig_sample_size_curve.png
"""

from __future__ import annotations

import json
import random
import statistics
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(r"d:\context\context-keeper-main")
OUT = ROOT / "experiments/results/robustness"
OUT.mkdir(parents=True, exist_ok=True)

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

PROFILE = "asdf_casia_pccm"
FRACTIONS = [0.1, 0.25, 0.5, 0.75, 1.0]
REPEATS = 500
SEED = 20261026

CORPORA = {
    "中文正样本": ROOT / "experiments/results/pii_decisions/pii_bench_zh_decisions.jsonl",
    "英文正样本": ROOT / "experiments/results/pii_decisions/ai4privacy_en_decisions.jsonl",
    "英文良性": ROOT / "experiments/results/pii_decisions/ai4privacy_en_benign_decisions.jsonl",
    "中文良性": ROOT / "experiments/results/pii_decisions/zh_benign_on.jsonl",
}


def load_flags(path: Path) -> list[bool]:
    flags = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            record = json.loads(line)
            if record.get("error") or record.get("profile") != PROFILE:
                continue
            flags.append(bool(record["detected"]))
    return flags


def curve(flags: list[bool]) -> list[dict]:
    rng = random.Random(SEED)
    full = sum(flags) / len(flags)
    rows = []
    for fraction in FRACTIONS:
        size = max(30, int(len(flags) * fraction))
        estimates = []
        for _ in range(REPEATS if fraction < 1.0 else 1):
            sample = rng.sample(flags, size)
            estimates.append(sum(sample) / size)
        estimates.sort()
        rows.append({
            "fraction": fraction,
            "n": size,
            "mean": round(statistics.mean(estimates), 4),
            "sd": round(statistics.pstdev(estimates), 4),
            "p2_5": round(estimates[int(len(estimates) * 0.025)], 4),
            "p97_5": round(estimates[min(len(estimates) - 1, int(len(estimates) * 0.975))], 4),
            "delta_from_full": round(statistics.mean(estimates) - full, 4),
        })
    return rows


results = {}
for name, path in CORPORA.items():
    if not path.exists():
        continue
    flags = load_flags(path)
    if not flags:
        continue
    results[name] = {"full_n": len(flags), "full_rate": round(sum(flags) / len(flags), 4), "curve": curve(flags)}
    print("%s n=%d rate=%.4f" % (name, len(flags), sum(flags) / len(flags)))

(OUT / "sample_size_curve.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

lines = ["# 样本量-估计稳定性", "", "同一语料在 10%/25%/50%/75%/100% 子样本下的检出率估计（每组 500 次无放回抽样，种子 20261026）。", ""]
for name, payload in results.items():
    lines.append("## %s（全样本 n=%d，检出率 %.4f）" % (name, payload["full_n"], payload["full_rate"]))
    lines.append("")
    lines.append("| 抽样比例 | 子样本量 | 估计均值 | 标准差 | 2.5% 分位 | 97.5% 分位 | 与全样本偏差 |")
    lines.append("|---|---|---|---|---|---|---|")
    for row in payload["curve"]:
        lines.append("| %.0f%% | %d | %.4f | %.4f | %.4f | %.4f | %+.4f |" % (
            row["fraction"] * 100, row["n"], row["mean"], row["sd"], row["p2_5"], row["p97_5"], row["delta_from_full"]))
    lines.append("")
(OUT / "sample_size_curve.md").write_text("\n".join(lines), encoding="utf-8")

fig, axes = plt.subplots(1, 2, figsize=(7.4, 3.2), dpi=200)
for ax, key in zip(axes, ["中文正样本", "英文正样本"]):
    payload = results[key]
    xs = [row["fraction"] * 100 for row in payload["curve"]]
    ys = [row["mean"] for row in payload["curve"]]
    lo = [row["p2_5"] for row in payload["curve"]]
    hi = [row["p97_5"] for row in payload["curve"]]
    ax.plot(xs, ys, marker="o", color="#2E5C8A", label="子样本估计")
    ax.fill_between(xs, lo, hi, alpha=0.18, color="#2E5C8A", label="95% 抽样区间")
    ax.axhline(payload["full_rate"], linestyle="--", color="#C1554A", linewidth=1, label="全样本值")
    ax.set_xlabel("抽样比例（%）")
    ax.set_ylabel("检出率")
    ax.set_title("%s（n=%d）" % (key, payload["full_n"]), fontsize=9)
    ax.legend(frameon=False, fontsize=7)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(linestyle=":", alpha=0.4)
fig.suptitle("图 A 样本量对检出率估计的影响", fontsize=10)
fig.tight_layout()
fig.savefig(OUT / "fig_sample_size_curve.png")
plt.close(fig)

COMPARISONS = [
    ("中文 PCCM 优化前后", 2.54e-116),
    ("英文 PCCM 优化前后", 2.25e-131),
    ("英文 ASDF 优化前后", 2.62e-141),
    ("英文 regex_only 优化前后", 0.125),
    ("英文良性 +1 误报", 1.0),
    ("中文 vs 规则基线", 4.45e-24),
    ("中文 vs 规则+上下文", 0.00183),
    ("英文 vs 规则基线", 1e-300),
    ("检索 hit@5 融合 vs 纯向量", 1.58e-39),
    ("复跑一致性（无差异）", 1.0),
]
FAMILY = len(COMPARISONS)

rows = ["# 多重比较校正（Bonferroni）", "", "共 %d 次比较，校正阈值 α = 0.05 / %d = %.5f。" % (FAMILY, FAMILY, 0.05 / FAMILY), "",
        "| 比较 | 原始 p | 校正后 p | 校正后是否显著 |", "|---|---|---|---|"]
for name, p in COMPARISONS:
    adjusted = min(1.0, p * FAMILY)
    verdict = "显著" if adjusted < 0.05 else "不显著"
    rows.append("| %s | %.3g | %.3g | %s |" % (name, p, adjusted, verdict))
(OUT / "multiple_comparison.md").write_text("\n".join(rows), encoding="utf-8")
print("\n".join(rows[2:]))
print("\nwritten ->", OUT)
