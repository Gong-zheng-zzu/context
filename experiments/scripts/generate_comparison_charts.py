#!/usr/bin/env python3
"""Generate evidence-friendly comparison charts for the controlled experiments.

⚠️ DEPRECATED（2026-10-25）：本脚本读取的 `security_2k_comparison.json`、
   `causal_comparison.json`、`unlearning_100_cases.json` 均只含 10 条 raw_results
   却声明 2,000 / 400 / 100 个样本，产出的图不可作为证据，已从仓库删除。
   请改用 `render_real_evidence_figures.py`（数据源为真实评测产物）。
   保留本文件仅为记录历史，请勿重新生成并用于答辩材料。
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import seaborn as sns


ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = ROOT / "experiments" / "results"
OUTPUT_DIR = RESULTS_DIR / "figures"

BG = "#05070C"
PANEL = "#0A0D12"
GRID = "#263044"
TEXT = "#F5F7FA"
MUTED = "#AAB4C3"
BASELINE = "#708090"
MID = "#4DA6FF"
OURS = "#00D8FF"
GOOD = "#00E6A8"
ORANGE = "#FF9F40"
PURPLE = "#9D6BFF"

plt.style.use("dark_background")
sns.set_context("notebook", font_scale=1.05)
plt.rcParams.update(
    {
        "font.sans-serif": ["Microsoft YaHei", "SimHei", "Arial Unicode MS", "DejaVu Sans"],
        "axes.unicode_minus": False,
        "text.color": TEXT,
        "axes.labelcolor": TEXT,
        "axes.titlecolor": TEXT,
        "xtick.color": TEXT,
        "ytick.color": TEXT,
        "axes.facecolor": PANEL,
        "figure.facecolor": BG,
    }
)


def load_json(name: str) -> dict:
    with (RESULTS_DIR / name).open("r", encoding="utf-8") as handle:
        return json.load(handle)


def load_experiment_data() -> dict:
    files = {
        "retrieval": "retrieval_comparison_report.json",
        "security": "security_2k_comparison.json",
        "causal": "causal_comparison.json",
        "unlearning": "unlearning_100_cases.json",
    }
    return {key: load_json(filename) for key, filename in files.items() if (RESULTS_DIR / filename).exists()}


def style_axes(ax) -> None:
    ax.set_facecolor(PANEL)
    ax.grid(axis="y", color=GRID, alpha=0.45, linewidth=0.8)
    ax.set_axisbelow(True)
    for spine in ax.spines.values():
        spine.set_color(GRID)


def add_value_labels(ax, bars, formatter, offset=0.015, color=TEXT) -> None:
    for bar in bars:
        value = bar.get_height()
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            value + offset,
            formatter(value),
            ha="center",
            va="bottom",
            fontsize=9,
            color=color,
            fontweight="bold",
        )


def create_figure_1_retrieval(data: dict):
    retrieval = data["retrieval"]
    baseline = retrieval["methods"]["baseline_vector"]
    ours = retrieval["methods"]["ours_rrf"]
    n = retrieval["dataset"]["total_queries"]

    fig, axes = plt.subplots(1, 2, figsize=(15, 6), facecolor=BG)
    fig.suptitle(f"实验1：多路检索质量对比（{n} 条查询）", fontsize=17, fontweight="bold", y=0.98)

    metrics = ["MRR", "Hit@5", "Recall@5", "Precision@5"]
    base_values = [baseline["mrr_mean"], baseline["hit_at_5"], baseline["recall_at_5"], baseline["precision_at_5"]]
    ours_values = [ours["mrr_mean"], ours["hit_at_5"], ours["recall_at_5"], ours["precision_at_5"]]
    x = np.arange(len(metrics))
    width = 0.36

    ax = axes[0]
    style_axes(ax)
    bars_base = ax.bar(x - width / 2, base_values, width, color=BASELINE, label="仅向量检索")
    bars_ours = ax.bar(x + width / 2, ours_values, width, color=OURS, label="向量 + BM25 + 图谱 RRF")
    ax.set_xticks(x, metrics)
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("指标值（0–1）")
    ax.set_title("(a) 检索质量指标")
    ax.legend(frameon=False, fontsize=9, loc="upper left")
    add_value_labels(ax, bars_base, lambda v: f"{v:.3f}")
    add_value_labels(ax, bars_ours, lambda v: f"{v:.3f}")

    relative = [(ours_value - base_value) / base_value * 100 for base_value, ours_value in zip(base_values, ours_values)]
    ax = axes[1]
    style_axes(ax)
    bars = ax.bar(metrics, relative, color=[OURS, GOOD, MID, ORANGE], width=0.58)
    ax.axhline(0, color=TEXT, linewidth=0.8, alpha=0.5)
    ax.set_ylabel("相对基线变化（%）")
    ax.set_title("(b) 相对变化（不代表绝对准确率）")
    ax.tick_params(axis="x", rotation=15)
    add_value_labels(ax, bars, lambda v: f"+{v:.1f}%", offset=max(relative) * 0.015)
    ax.text(0.01, -0.18, "同一查询集、同一 top-k；基线较低时相对增幅会被放大", transform=ax.transAxes, fontsize=8.5, color=MUTED)
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    return fig


def create_figure_2_security(data: dict):
    security = data["security"]
    methods = security["methods"]
    n = security["sample_count"]
    labels = ["仅正则", "ASDF", "ASDF + CASIA + PCCM"]
    keys = ["regex_only", "asdf", "asdf_casia_pccm"]
    colors = [BASELINE, MID, OURS]

    fig, axes = plt.subplots(1, 2, figsize=(15, 6), facecolor=BG)
    fig.suptitle(f"实验2：分层安全检测对比（{n} 个样本）", fontsize=17, fontweight="bold", y=0.98)

    x = np.arange(len(labels))
    width = 0.36
    ax = axes[0]
    style_axes(ax)
    detection = [methods[key]["detection_rate"] for key in keys]
    fpr = [methods[key]["false_positive_rate"] for key in keys]
    bars_detection = ax.bar(x - width / 2, detection, width, color=colors, alpha=0.95, label="样本级检测率")
    bars_fpr = ax.bar(x + width / 2, fpr, width, color=colors, alpha=0.38, label="误报率")
    ax.set_xticks(x, labels)
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("比例（0–1）")
    ax.set_title("(a) 检测率与误报率")
    ax.legend(frameon=False, fontsize=9, loc="center left", bbox_to_anchor=(0.01, 0.72), ncol=1)
    add_value_labels(ax, bars_detection, lambda v: f"{v:.1%}")
    add_value_labels(ax, bars_fpr, lambda v: f"{v:.1%}", offset=0.015)
    ax.text(0.01, -0.18, "检测率字段按源报告定义；误报率需以正常样本为分母解释", transform=ax.transAxes, fontsize=8.5, color=MUTED)

    ax = axes[1]
    style_axes(ax)
    f1 = [methods[key]["avg_f1"] for key in keys]
    latency = [methods[key]["avg_latency_ms"] for key in keys]
    bars_f1 = ax.bar(x - width / 2, f1, width, color=ORANGE, label="F1")
    ax2 = ax.twinx()
    bars_latency = ax2.bar(x + width / 2, latency, width, color=PURPLE, alpha=0.8, label="平均延迟")
    ax.set_xticks(x, labels)
    ax.set_ylim(0, 1.05)
    ax2.set_ylim(0, max(latency) * 1.32)
    ax.set_ylabel("F1（0–1）", color=ORANGE)
    ax2.set_ylabel("平均延迟（ms）", color=PURPLE)
    ax.set_title("(b) F1 与平均延迟")
    ax.tick_params(axis="y", labelcolor=ORANGE)
    ax2.tick_params(axis="y", labelcolor=PURPLE)
    ax.legend([bars_f1, bars_latency], ["F1", "平均延迟"], frameon=False, fontsize=9, loc="upper left")
    add_value_labels(ax, bars_f1, lambda v: f"{v:.3f}", color=ORANGE)
    for bar, value in zip(bars_latency, latency):
        ax2.text(bar.get_x() + bar.get_width() / 2, value + max(latency) * 0.025, f"{value:.2f} ms", ha="center", va="bottom", fontsize=8.5, color=PURPLE)
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    return fig


def create_figure_3_causal(data: dict):
    causal = data["causal"]
    methods = causal["methods"]
    n = causal["sample_count"]
    labels = ["仅规则", "LLM 直出", "PCCM-C 融合"]
    keys = ["rule_only", "llm_direct", "pccm_fusion"]
    colors = [BASELINE, MID, OURS]

    fig, axes = plt.subplots(1, 2, figsize=(15, 6), facecolor=BG)
    fig.suptitle(f"实验3：PCCM-C 因果抽取对比（{n} 条样本）", fontsize=17, fontweight="bold", y=0.98)

    x = np.arange(len(labels))
    width = 0.36
    ax = axes[0]
    style_axes(ax)
    tuple_accuracy = [methods[key]["tuple_accuracy"] for key in keys]
    relation_f1 = [methods[key]["f1"] for key in keys]
    bars_tuple = ax.bar(x - width / 2, tuple_accuracy, width, color=colors, label="Tuple 准确率")
    bars_f1 = ax.bar(x + width / 2, relation_f1, width, color=colors, alpha=0.42, label="关系 F1")
    ax.set_xticks(x, labels)
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("指标值（0–1）")
    ax.set_title("(a) 源报告质量指标")
    ax.legend(frameon=False, fontsize=9, loc="upper left")
    add_value_labels(ax, bars_tuple, lambda v: f"{v:.1%}")
    add_value_labels(ax, bars_f1, lambda v: f"{v:.3f}")
    ax.text(0.01, -0.18, "Tuple 准确率不等同于正式评测中的严格 Tuple F1", transform=ax.transAxes, fontsize=8.5, color=MUTED)

    ax = axes[1]
    style_axes(ax)
    latency = [methods[key]["avg_latency_ms"] for key in keys]
    bars = ax.bar(labels, latency, color=colors, width=0.58)
    ax.set_ylabel("平均延迟（ms）")
    ax.set_title("(b) 平均延迟（线性坐标）")
    ax.set_ylim(0, max(latency) * 1.32)
    ax.tick_params(axis="x", rotation=12)
    for bar, value in zip(bars, latency):
        text = f"{value:.2f} ms" if value < 1 else f"{value:.0f} ms"
        ax.text(bar.get_x() + bar.get_width() / 2, value + max(latency) * 0.025, text, ha="center", va="bottom", fontsize=9, fontweight="bold")
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    return fig


def create_figure_4_deletion(data: dict):
    deletion = data["unlearning"]
    methods = deletion["methods"]
    n = deletion["case_count"]
    labels = ["单引擎删除", "跨存储删除验证"]
    keys = ["single_engine", "cross_storage"]
    colors = [BASELINE, OURS]

    fig, axes = plt.subplots(1, 2, figsize=(15, 6), facecolor=BG)
    fig.suptitle(f"实验4：隔离用户/会话跨存储删除验证（{n} 个受控案例）", fontsize=17, fontweight="bold", y=0.98)

    ax = axes[0]
    style_axes(ax)
    orphans = [methods[key]["avg_orphans_per_case"] for key in keys]
    bars = ax.bar(labels, orphans, color=colors, width=0.55)
    ax.set_ylabel("平均残留记录（条/案例）")
    ax.set_title("(a) 删除后残留")
    ax.set_ylim(0, max(orphans) * 1.32)
    ax.tick_params(axis="x", rotation=10)
    add_value_labels(ax, bars, lambda v: f"{v:.2f}")
    reduction = (orphans[0] - orphans[1]) / orphans[0] * 100
    ax.text(0.5, 0.88, f"残留平均减少 {reduction:.1f}%", transform=ax.transAxes, ha="center", color=GOOD, fontweight="bold")

    ax = axes[1]
    style_axes(ax)
    verification = [methods[key]["verification_pass_rate"] for key in keys]
    delete_success = [methods[key]["delete_success_rate"] for key in keys]
    x = np.arange(len(labels))
    width = 0.36
    bars_v = ax.bar(x - width / 2, verification, width, color=colors, label="验证通过率")
    bars_d = ax.bar(x + width / 2, delete_success, width, color=colors, alpha=0.42, label="删除成功率")
    ax.set_xticks(x, labels)
    ax.set_ylim(0, 1.08)
    ax.set_ylabel("比例（0–1）")
    ax.set_title("(b) 删除与验证结果")
    ax.legend(frameon=False, fontsize=9, loc="lower right")
    add_value_labels(ax, bars_v, lambda v: f"{v:.1%}")
    add_value_labels(ax, bars_d, lambda v: f"{v:.1%}")
    ax.text(0.01, -0.18, "检查范围：Qdrant、Neo4j、BM25、TimescaleDB；另记录平均延迟", transform=ax.transAxes, fontsize=8.5, color=MUTED)
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    return fig


def create_figure_5_summary(data: dict):
    retrieval = data["retrieval"]
    security = data["security"]
    causal = data["causal"]
    deletion = data["unlearning"]
    cards = [
        (
            "检索质量",
            f"MRR  {retrieval['methods']['baseline_vector']['mrr_mean']:.3f} → {retrieval['methods']['ours_rrf']['mrr_mean']:.3f}",
            f"相对提升 +{retrieval['improvement']['relative_improvement_pct']:.1f}%",
            f"{retrieval['dataset']['total_queries']} 条查询 · Recall@5 {retrieval['methods']['ours_rrf']['recall_at_5']:.3f}",
            OURS,
        ),
        (
            "安全检测",
            f"检测率  {security['methods']['regex_only']['detection_rate']:.1%} → {security['methods']['asdf_casia_pccm']['detection_rate']:.1%}",
            f"绝对变化 +{(security['methods']['asdf_casia_pccm']['detection_rate'] - security['methods']['regex_only']['detection_rate']) * 100:.1f} 个百分点",
            f"{security['sample_count']} 个样本 · F1 {security['methods']['asdf_casia_pccm']['avg_f1']:.3f}",
            GOOD,
        ),
        (
            "因果抽取",
            f"Tuple 准确率  {causal['methods']['rule_only']['tuple_accuracy']:.1%} → {causal['methods']['pccm_fusion']['tuple_accuracy']:.1%}",
            f"绝对变化 +{(causal['methods']['pccm_fusion']['tuple_accuracy'] - causal['methods']['rule_only']['tuple_accuracy']) * 100:.1f} 个百分点",
            f"{causal['sample_count']} 条样本 · 平均延迟 {causal['methods']['pccm_fusion']['avg_latency_ms']:.0f} ms",
            ORANGE,
        ),
        (
            "删除验证",
            f"平均残留  {deletion['methods']['single_engine']['avg_orphans_per_case']:.2f} → {deletion['methods']['cross_storage']['avg_orphans_per_case']:.2f}",
            f"残留平均减少 {(1 - deletion['methods']['cross_storage']['avg_orphans_per_case'] / deletion['methods']['single_engine']['avg_orphans_per_case']) * 100:.1f}%",
            f"{deletion['case_count']} 个案例 · 验证通过率 {deletion['methods']['cross_storage']['verification_pass_rate']:.1%}",
            PURPLE,
        ),
    ]

    fig, axes = plt.subplots(2, 2, figsize=(14, 8), facecolor=BG)
    fig.suptitle("四项实验指标摘要（各卡指标不可跨卡直接比较）", fontsize=18, fontweight="bold", y=0.97)
    for ax, (title, headline, delta, detail, color) in zip(axes.flat, cards):
        ax.set_facecolor(PANEL)
        ax.set_xticks([])
        ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_color(color)
            spine.set_linewidth(1.4)
        ax.text(0.06, 0.80, title, transform=ax.transAxes, fontsize=15, fontweight="bold", color=color)
        ax.text(0.06, 0.56, headline, transform=ax.transAxes, fontsize=13, color=TEXT)
        ax.text(0.06, 0.34, delta, transform=ax.transAxes, fontsize=12, fontweight="bold", color=GOOD)
        ax.text(0.06, 0.13, detail, transform=ax.transAxes, fontsize=9.5, color=MUTED)
    fig.tight_layout(rect=(0, 0, 1, 0.92))
    return fig


def save_figure(fig, name: str) -> None:
    fig.savefig(OUTPUT_DIR / f"{name}.png", dpi=300, bbox_inches="tight", facecolor=BG)
    fig.savefig(OUTPUT_DIR / f"{name}.svg", bbox_inches="tight", facecolor=BG)
    plt.close(fig)


def main() -> None:
    data = load_experiment_data()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    if "retrieval" in data:
        save_figure(create_figure_1_retrieval(data), "figure_1_retrieval")
    if "security" in data:
        save_figure(create_figure_2_security(data), "figure_2_security")
    if "causal" in data:
        save_figure(create_figure_3_causal(data), "figure_3_causal")
    if "unlearning" in data:
        save_figure(create_figure_4_deletion(data), "figure_4_unlearning")
    if len(data) == 4:
        save_figure(create_figure_5_summary(data), "figure_5_summary")
    print(f"Generated {len(list(OUTPUT_DIR.glob('figure_*.png')))} PNG figures in {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
