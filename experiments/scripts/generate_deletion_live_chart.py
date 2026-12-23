#!/usr/bin/env python3
"""Render the live cross-store deletion verification from its raw evidence."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "experiments/results/raw/unlearning_20261025_113224Z.json"
OUTPUT = ROOT / "experiments/results/reports/charts/cross_store_deletion_live_verified.png"
STORES = ("Qdrant", "TimescaleDB", "Neo4j", "会话缓存")
STORE_KEYS = ("qdrant", "timescaledb", "neo4j", "session_file_cache")


def main() -> None:
    data = json.loads(SOURCE.read_text(encoding="utf-8"))
    trials = data.get("trials", [])
    if not trials or not data.get("passed"):
        raise SystemExit("refusing to chart a deletion run without passed trials")

    target_before = np.array([
        np.mean([trial["target_pre_count"][key] for trial in trials]) for key in STORE_KEYS
    ])
    target_after = np.array([
        np.mean([trial["target_post_count"][key] for trial in trials]) for key in STORE_KEYS
    ])
    control_before = np.array([
        np.mean([trial["control_pre_count"][key] for trial in trials]) for key in STORE_KEYS
    ])
    control_after = np.array([
        np.mean([trial["control_post_count"][key] for trial in trials]) for key in STORE_KEYS
    ])

    passed_trials = sum(trial.get("status") == "passed" for trial in trials)
    empty_probes = sum(trial.get("retrieval_probe", {}).get("passed") is True for trial in trials)
    retained_controls = sum(
        trial.get("control_pre_count") == trial.get("control_post_count") for trial in trials
    )

    plt.rcParams["font.family"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, axes = plt.subplots(1, 2, figsize=(13, 6), sharey=True)
    fig.patch.set_facecolor("#f8fafc")
    x = np.arange(len(STORES))
    width = 0.34
    colors = {"before": "#2563eb", "after": "#0f766e"}

    panels = (
        (axes[0], target_before, target_after, "目标作用域", "删除验证后应归零"),
        (axes[1], control_before, control_after, "控制作用域", "删除目标不应影响控制数据"),
    )
    ymax = max(float(max(target_before)), float(max(control_before))) * 1.18
    for ax, before, after, title, subtitle in panels:
        bars_before = ax.bar(x - width / 2, before, width, color=colors["before"], label="删除前")
        bars_after = ax.bar(x + width / 2, after, width, color=colors["after"], label="删除后")
        ax.set_title(title, fontsize=15, fontweight="bold", pad=12)
        ax.text(0.5, 1.01, subtitle, transform=ax.transAxes, ha="center", va="bottom", fontsize=9, color="#64748b")
        ax.set_xticks(x, STORES, fontsize=10)
        ax.set_ylim(0, ymax)
        ax.grid(axis="y", color="#dbe4ee", linewidth=0.8)
        ax.set_axisbelow(True)
        ax.spines[["top", "right"]].set_visible(False)
        for bars in (bars_before, bars_after):
            for bar in bars:
                value = bar.get_height()
                ax.text(
                    bar.get_x() + bar.get_width() / 2,
                    value + max(ymax * 0.012, 1),
                    f"{value:.0f}",
                    ha="center",
                    va="bottom",
                    fontsize=10,
                    color="#0f172a",
                )

    axes[0].set_ylabel("平均记录数（3 轮 live 实验）", fontsize=11)
    axes[0].legend(frameon=False, loc="upper right", ncol=2)
    fig.suptitle("隔离用户 / 会话跨存储删除验证", fontsize=20, fontweight="bold", y=0.98)
    fig.text(
        0.5,
        0.075,
        f"验证状态：删除轮次 {passed_trials}/{len(trials)} 通过  ·  检索探针为空 {empty_probes}/{len(trials)}  ·  控制数据保留 {retained_controls}/{len(trials)}  ·  幂等删除包含在通过条件内",
        ha="center",
        fontsize=10,
        color="#334155",
    )
    fig.text(
        0.5,
        0.035,
        "证据等级：受控初步结果；不代表模型参数遗忘。数据源：unlearning_20261025_113224Z.json",
        ha="center",
        fontsize=9,
        color="#64748b",
    )
    fig.tight_layout(rect=(0.03, 0.12, 0.98, 0.92))
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUTPUT, dpi=200, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)
    print(OUTPUT)


if __name__ == "__main__":
    main()
