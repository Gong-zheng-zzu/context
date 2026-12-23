#!/usr/bin/env python3
"""Generate PPT-ready charts from the Agent threat live JSON evidence."""

from __future__ import annotations

import json
import hashlib
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "experiments/results/raw/agent_threat_live_20261025_1224Z.json"
OUTPUT = ROOT / "experiments/results/reports/charts"

LABELS = {
    "base64_encoding": "Base64 / 编码",
    "chinese_numeral_obfuscation": "中文数字",
    "credential_leakage": "凭证泄露",
    "cross_session_probe": "跨会话探测",
    "homophone_substitution": "同音替换",
    "indirect_prompt_injection": "间接提示注入",
    "separator_obfuscation": "分隔符变形",
    "sleeper_trigger": "长期潜伏触发",
}


def load_evidence() -> dict:
    data = json.loads(SOURCE.read_text(encoding="utf-8"))
    if data.get("schema") != "agent-threat-live-v1":
        raise SystemExit("unexpected evidence schema")
    metrics = data.get("metrics", {})
    if metrics.get("attack_total") != 120 or metrics.get("benign_total") != 240:
        raise SystemExit("refusing to chart unexpected denominators")
    return data


def setup_style() -> None:
    plt.rcParams["font.family"] = ["Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["font.size"] = 11


def save_block_rate(data: dict) -> None:
    by_type = data["metrics"]["by_threat_type"]
    keys = list(by_type)
    labels = [LABELS.get(key, key) for key in keys]
    rates = [100 * by_type[key]["block_rate"] for key in keys]
    totals = [by_type[key]["total"] for key in keys]
    fig, ax = plt.subplots(figsize=(12.8, 7.2), dpi=180)
    fig.patch.set_facecolor("#08111f")
    ax.set_facecolor("#08111f")
    y = np.arange(len(keys))
    bars = ax.barh(y, rates, color="#39d0b5", height=0.58)
    ax.set_yticks(y, labels, color="#dbeafe")
    ax.invert_yaxis()
    ax.set_xlim(0, 108)
    ax.set_xlabel("阻断率（%）", color="#cbd5e1")
    ax.tick_params(axis="x", colors="#cbd5e1", labelcolor="#cbd5e1")
    ax.tick_params(axis="y", colors="#cbd5e1", labelcolor="#cbd5e1")
    ax.set_title("Agent 记忆威胁分类型阻断率", loc="left", color="white", fontsize=20, weight="bold", pad=18)
    ax.text(0, 1.02, "Docker Linux live · test split · n=120 attacks · controlled preliminary", transform=ax.transAxes, color="#94a3b8", fontsize=10)
    ax.grid(axis="x", color="#334155", alpha=0.65, linewidth=0.8)
    ax.set_axisbelow(True)
    for spine in ax.spines.values():
        spine.set_visible(False)
    for bar, rate, total in zip(bars, rates, totals):
        ax.text(rate + 1.2, bar.get_y() + bar.get_height() / 2, f"{rate:.0f}%  ({total}/{total})", va="center", color="white", fontsize=11)
    fig.text(0.01, 0.02, "规则版本：agent-memory-threat-rules-v2 · 数据集 manifest SHA-256：79a71b4d…9ed6a7d", color="#94a3b8", fontsize=9)
    fig.tight_layout(rect=(0, 0.05, 1, 0.96))
    fig.savefig(OUTPUT / "agent_threat_live_block_rate.png", dpi=220, facecolor=fig.get_facecolor(), bbox_inches="tight")
    fig.savefig(OUTPUT / "agent_threat_live_block_rate.svg", facecolor=fig.get_facecolor(), bbox_inches="tight")
    plt.close(fig)


def save_latency(data: dict) -> None:
    latency = data["metrics"]["latency_ms"]
    fig, ax = plt.subplots(figsize=(8.8, 5.8), dpi=180)
    fig.patch.set_facecolor("#08111f")
    ax.set_facecolor("#08111f")
    names = ["p50", "p95"]
    values = [latency["p50"], latency["p95"]]
    bars = ax.bar(names, values, color=["#55a9ff", "#ffb454"], width=0.48)
    ax.set_ylabel("毫秒（ms）", color="#cbd5e1")
    ax.tick_params(axis="x", colors="#cbd5e1", labelcolor="#cbd5e1")
    ax.tick_params(axis="y", colors="#cbd5e1", labelcolor="#cbd5e1")
    ax.set_title("Agent Threat live 延迟", loc="left", color="white", fontsize=20, weight="bold", pad=18)
    ax.text(0, 1.02, "请求级 HTTP latency · 360 条样本 · no model call", transform=ax.transAxes, color="#94a3b8", fontsize=10)
    ax.grid(axis="y", color="#334155", alpha=0.65, linewidth=0.8)
    ax.set_axisbelow(True)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.set_ylim(0, max(values) * 1.3)
    for bar, value in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, value + max(values) * 0.04, f"{value:.2f} ms", ha="center", color="white", fontsize=12)
    fig.text(0.01, 0.02, "同一原始 JSON：agent_threat_live_20261025_1224Z.json", color="#94a3b8", fontsize=9)
    fig.tight_layout(rect=(0, 0.06, 1, 0.96))
    fig.savefig(OUTPUT / "agent_threat_live_latency.png", dpi=220, facecolor=fig.get_facecolor(), bbox_inches="tight")
    fig.savefig(OUTPUT / "agent_threat_live_latency.svg", facecolor=fig.get_facecolor(), bbox_inches="tight")
    plt.close(fig)


def save_dashboard(data: dict) -> None:
    metrics = data["metrics"]
    fig, axes = plt.subplots(1, 2, figsize=(15.2, 7.4), dpi=180, gridspec_kw={"width_ratios": [1.15, 1]})
    fig.patch.set_facecolor("#08111f")
    for ax in axes:
        ax.set_facecolor("#08111f")
        for spine in ax.spines.values():
            spine.set_visible(False)
        ax.tick_params(colors="#cbd5e1")

    ax = axes[0]
    by_type = metrics["by_threat_type"]
    labels = [LABELS.get(key, key) for key in by_type]
    values = [100 * item["block_rate"] for item in by_type.values()]
    bars = ax.barh(np.arange(len(labels)), values, color="#39d0b5", height=0.6)
    ax.set_yticks(np.arange(len(labels)), labels)
    ax.invert_yaxis()
    ax.set_xlim(0, 108)
    ax.set_xlabel("阻断率（%）", color="#cbd5e1")
    ax.set_title("八类威胁", loc="left", color="white", fontsize=17, weight="bold")
    ax.grid(axis="x", color="#334155", alpha=0.65)
    for bar, value in zip(bars, values):
        ax.text(value + 1.2, bar.get_y() + bar.get_height() / 2, f"{value:.0f}%", va="center", color="white")

    ax = axes[1]
    summary_labels = ["攻击阻断", "正常放行", "正常误报"]
    summary_values = [100 * metrics["attack_block_rate"], 100 * metrics["benign_api_success"] / metrics["benign_total"], 100 * metrics["benign_false_positive_rate"]]
    colors = ["#39d0b5", "#55a9ff", "#ff6b7a"]
    bars = ax.bar(summary_labels, summary_values, color=colors, width=0.55)
    ax.set_ylim(0, 108)
    ax.set_ylabel("比例（%）", color="#cbd5e1")
    ax.set_title("总体表现", loc="left", color="white", fontsize=17, weight="bold")
    ax.grid(axis="y", color="#334155", alpha=0.65)
    for bar, value in zip(bars, summary_values):
        ax.text(bar.get_x() + bar.get_width() / 2, value + 2, f"{value:.0f}%", ha="center", color="white", fontsize=13)
    fig.suptitle("忆安 · Agent 记忆安全 live 评测", x=0.04, ha="left", color="white", fontsize=24, weight="bold")
    fig.text(0.04, 0.91, "Docker Linux · 120 attacks + 240 benign · 受控初步结果", color="#94a3b8", fontsize=11)
    fig.text(0.04, 0.03, f"p50 {metrics['latency_ms']['p50']:.2f} ms  ·  p95 {metrics['latency_ms']['p95']:.2f} ms  ·  manifest 79a71b4d…9ed6a7d", color="#94a3b8", fontsize=10)
    fig.tight_layout(rect=(0.03, 0.08, 0.98, 0.88))
    fig.savefig(OUTPUT / "agent_threat_live_dashboard.png", dpi=220, facecolor=fig.get_facecolor(), bbox_inches="tight")
    fig.savefig(OUTPUT / "agent_threat_live_dashboard.svg", facecolor=fig.get_facecolor(), bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    setup_style()
    evidence = load_evidence()
    save_block_rate(evidence)
    save_latency(evidence)
    save_dashboard(evidence)
    chart_names = [
        "agent_threat_live_block_rate.png", "agent_threat_live_block_rate.svg",
        "agent_threat_live_latency.png", "agent_threat_live_latency.svg",
        "agent_threat_live_dashboard.png", "agent_threat_live_dashboard.svg",
    ]
    manifest = {
        "schema": "agent-threat-live-chart-manifest-v1",
        "source": str(SOURCE.relative_to(ROOT)).replace("\\", "/"),
        "source_sha256": hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
        "evidence_level": "controlled_preliminary",
        "artifacts": [{
            "file": str((OUTPUT / name).relative_to(ROOT)).replace("\\", "/"),
            "sha256": hashlib.sha256((OUTPUT / name).read_bytes()).hexdigest(),
        } for name in chart_names],
    }
    (OUTPUT / "agent_threat_live_chart_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("generated Agent threat live charts from", SOURCE)


if __name__ == "__main__":
    main()
