#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用真实评测产物重画答辩图，替代此前无数据血缘的合成图。

数据来源（全部可由脚本复现）
----------------------------
* 检索：``experiments/results/standard_metrics/retrieval_standard_metrics.json``
  由 ``standard_retrieval_metrics.py`` 从两次真实 API 运行 + 真值文件重算。
* 安全：``experiments/results/pii_benchmark/{pii_bench_zh,ai4privacy_en}.json``
  由 ``pii_detection_benchmark.py`` 在 Go 导出的逐样本判定上计算。

两条绘图原则
------------
1. **不画相对提升百分比**。低基线上的相对提升天然巨大，视觉上会放大差异；
   改为画绝对值 + 95% 区间，差异幅度交给读者判断。
2. **区间必须画出来**。没有区间的柱状图会被默认为精确值，这是评审最常抓的点。
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "experiments" / "results"
OUTPUT = RESULTS / "figures"

BG = "#05070C"
PANEL = "#0A0D12"
GRID = "#263044"
TEXT = "#F5F7FA"
MUTED = "#AAB4C3"
BASELINE = "#708090"
OURS = "#00D8FF"
OURS_ALT = "#00E6A8"
ORANGE = "#FF9F40"

plt.style.use("dark_background")
plt.rcParams.update(
    {
        "font.sans-serif": ["Microsoft YaHei", "SimHei", "DejaVu Sans"],
        "axes.unicode_minus": False,
        "text.color": TEXT,
        "axes.labelcolor": TEXT,
        "axes.edgecolor": GRID,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "axes.facecolor": PANEL,
        "figure.facecolor": BG,
        "font.size": 11,
    }
)


def load(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def asymmetric_error(block: dict) -> tuple:
    """兼容两种区间字段：bootstrap 结果用 ci_low/ci_high，比例用 wilson。"""
    if "ci_low" in block:
        mean, low, high = block["mean"], block["ci_low"], block["ci_high"]
    else:
        mean = block["rate"]
        low, high = block["wilson"]
    return max(0.0, mean - low), max(0.0, high - mean)


def style_axis(ax) -> None:
    ax.grid(axis="y", color=GRID, alpha=0.45, linewidth=0.8)
    ax.set_axisbelow(True)
    for spine in ax.spines.values():
        spine.set_color(GRID)


def figure_retrieval() -> Path:
    data = load(RESULTS / "standard_metrics" / "retrieval_standard_metrics.json")
    base = data["baseline"]["metrics"]
    treat = data["treatment"]["metrics"]
    deltas = data["comparison"]["deltas"]
    k = data["definition"]["k"]
    n = data["comparison"]["n_paired"]
    p_value = data["comparison"]["mcnemar_hit"]["two_sided_exact_p"]

    keys = ["hit", "mrr", "ndcg"]
    labels = [f"hit@{k}", f"MRR@{k}", f"nDCG@{k}"]
    x = np.arange(len(keys))
    width = 0.34

    fig, ax = plt.subplots(figsize=(10, 5.2))
    base_values = [base[key]["mean"] for key in keys]
    treat_values = [treat[key]["mean"] for key in keys]
    base_err = np.array([asymmetric_error(base[key]) for key in keys]).T
    treat_err = np.array([asymmetric_error(treat[key]) for key in keys]).T

    bars_base = ax.bar(
        x - width / 2, base_values, width, yerr=base_err, capsize=4,
        color=BASELINE, edgecolor="none", label="仅向量检索", error_kw={"ecolor": MUTED, "lw": 1},
    )
    bars_treat = ax.bar(
        x + width / 2, treat_values, width, yerr=treat_err, capsize=4,
        color=OURS, edgecolor="none", label="三路 RRF", error_kw={"ecolor": TEXT, "lw": 1},
    )

    for bars, values in ((bars_base, base_values), (bars_treat, treat_values)):
        for bar, value in zip(bars, values):
            ax.text(
                bar.get_x() + bar.get_width() / 2, value + 0.035, f"{value:.3f}",
                ha="center", va="bottom", fontsize=10, color=TEXT,
            )

    for index, key in enumerate(keys):
        delta = deltas[key]
        ax.text(
            index, -0.135, f"Δ {delta['delta']:+.3f}\n[{delta['ci_low']:+.3f}, {delta['ci_high']:+.3f}]",
            ha="center", va="top", fontsize=9, color=OURS_ALT,
        )

    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=12)
    ax.set_ylim(0, 1.0)
    ax.set_ylabel("指标值（0–1）")
    ax.set_title(f"实验一 · 多路检索质量对比（{n} 条配对查询，k={k}）", fontsize=15, pad=14, loc="center")
    style_axis(ax)
    ax.legend(frameon=False, loc="upper left", fontsize=10)

    fig.text(
        0.5, 0.015,
        f"区间为 95% bootstrap 百分位区间；命中率配对精确 McNemar 双侧 p = {p_value:.2e}\n"
        "数据：retrieval_20260920_115332.json / 115358.json，语料与真值 sha256 已记录于运行产物",
        ha="center", fontsize=8.5, color=MUTED,
    )
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    path = OUTPUT / "figure_real_1_retrieval.png"
    fig.savefig(path, dpi=200, facecolor=BG)
    fig.savefig(path.with_suffix(".svg"), facecolor=BG)
    plt.close(fig)
    return path


def figure_pii() -> Path:
    zh = load(RESULTS / "pii_benchmark" / "pii_bench_zh.json")
    en = load(RESULTS / "pii_benchmark" / "ai4privacy_en.json")

    order = ["regex_naive", "regex_keyword", "regex_only", "asdf", "asdf_casia", "asdf_casia_pccm"]
    display = {
        "regex_naive": "规则基线",
        "regex_keyword": "规则+上下文",
        "regex_only": "本系统 正则",
        "asdf": "本系统 +ASDF",
        "asdf_casia": "本系统 +CASIA",
        "asdf_casia_pccm": "本系统 +PCCM",
    }

    fig, axes = plt.subplots(1, 2, figsize=(13.5, 5.4), sharex=False)
    for ax, dataset, title in (
        (axes[0], zh, f"中文语料（n={zh['dataset']['samples']}）"),
        (axes[1], en, f"英文语料（n={en['dataset']['samples']}）"),
    ):
        methods = [m for m in order if m in dataset["methods"]]
        values, errors, colors = [], [], []
        for method in methods:
            block = dataset["methods"][method]["overall"]
            values.append(block["rate"])
            errors.append(asymmetric_error(block))
            colors.append(BASELINE if method in ("regex_naive", "regex_keyword") else OURS)
        positions = np.arange(len(methods))
        err = np.array(errors).T

        bars = ax.barh(positions, values, xerr=err, capsize=3, color=colors,
                       error_kw={"ecolor": TEXT, "lw": 0.9})
        for bar, value in zip(bars, values):
            ax.text(value + 0.012, bar.get_y() + bar.get_height() / 2, f"{value:.3f}",
                    va="center", fontsize=9.5, color=TEXT)

        ax.set_yticks(positions)
        ax.set_yticklabels([display[m] for m in methods], fontsize=10)
        ax.set_xlim(0, 1.08)
        ax.set_xlabel("检出率（纯正样本，仅召回口径）")
        ax.set_title(title, fontsize=12, pad=10)
        ax.invert_yaxis()
        ax.grid(axis="x", color=GRID, alpha=0.45, linewidth=0.8)
        ax.set_axisbelow(True)
        for spine in ax.spines.values():
            spine.set_color(GRID)

    fig.suptitle("实验二 · PII 检测对照（同批样本、同一文档级口径）", fontsize=15, y=0.985)
    fig.text(
        0.5, 0.015,
        "误差棒为 Wilson 95% 区间。语料为纯正样本，只能说明召回，不能说明误报；\n"
        "误报率须由独立良性样本集给出，本项目尚未建立该集，故此处不作比较。",
        ha="center", fontsize=8.5, color=MUTED,
    )
    fig.tight_layout(rect=(0, 0.06, 1, 0.95))
    path = OUTPUT / "figure_real_2_pii_compare.png"
    fig.savefig(path, dpi=200, facecolor=BG)
    fig.savefig(path.with_suffix(".svg"), facecolor=BG)
    plt.close(fig)
    return path


def figure_tradeoff() -> Path:
    """召回—误报权衡图：只用有良性样本集的语料（当前为英文）。"""
    en = load(RESULTS / "pii_benchmark" / "ai4privacy_en.json")
    benign = en["false_positive"]
    display = {
        "regex_naive": "规则基线",
        "regex_keyword": "规则+上下文",
        "regex_only": "本系统 正则",
        "asdf": "本系统 +ASDF",
        "asdf_casia": "本系统 +CASIA",
        "asdf_casia_pccm": "本系统 +PCCM",
    }

    # 完全重合的点只画一次，避免标签互相压字（+ASDF 与 +CASIA 在该语料上同分）。
    points: dict = {}
    for method, values in en["methods"].items():
        if method not in benign["methods"]:
            continue
        recall = values["overall"]["rate"]
        fpr = benign["methods"][method]["rate"]
        points.setdefault((round(fpr, 6), round(recall, 6)), []).append(method)

    fig, ax = plt.subplots(figsize=(9.4, 5.8))
    for (fpr, recall), methods in sorted(points.items()):
        is_baseline = all(m in ("regex_naive", "regex_keyword") for m in methods)
        color = BASELINE if is_baseline else OURS
        marker = "s" if is_baseline else "o"
        ax.scatter(fpr, recall, s=150, color=color, marker=marker,
                   edgecolor=TEXT, linewidth=0.9, zorder=3)
        label = " / ".join(display[m] for m in methods)
        offset, align = ((12, -12), "left")
        if fpr > 0.015:
            offset, align = ((-12, 6), "right")
        ax.annotate(
            f"{label}\n({fpr:.2%}, {recall:.3f})",
            (fpr, recall), textcoords="offset points", xytext=offset,
            ha=align, fontsize=9.5, color=TEXT if not is_baseline else MUTED,
        )

    ax.set_xlabel("误报率（3,482 条无隐私标签文本）")
    ax.set_ylabel("检出率（14,177 条纯正样本）")
    ax.set_xlim(-0.0006, 0.023)
    ax.set_ylim(0.45, 0.85)
    ax.set_title("实验三 · 召回—误报权衡（英文公开语料，同一批方法）", fontsize=13, pad=12)
    style_axis(ax)
    fig.text(
        0.5, 0.015,
        "越靠左上越好。中文语料尚无独立良性集，故未纳入本图；补齐后可扩展为两语料对照。",
        ha="center", fontsize=8.5, color=MUTED,
    )
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    path = OUTPUT / "figure_real_3_tradeoff.png"
    fig.savefig(path, dpi=200, facecolor=BG)
    fig.savefig(path.with_suffix(".svg"), facecolor=BG)
    plt.close(fig)
    return path


def main() -> int:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for path in (figure_retrieval(), figure_pii(), figure_tradeoff()):
        print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
