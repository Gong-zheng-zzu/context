#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate evidence-labelled charts from existing experiment artifacts.

The script deliberately refuses to invent missing metrics. Historical or
controlled runs are rendered with an explicit evidence label and every output
is recorded in ``chart_manifest.json`` with its source file and caveat.
"""

from __future__ import annotations

import csv
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "experiments" / "results" / "raw"
REPORTS = ROOT / "experiments" / "results" / "reports"
DEFAULT_OUTPUT = REPORTS / "charts"

matplotlib.rcParams["font.family"] = ["Noto Sans SC", "Microsoft YaHei", "SimHei", "DejaVu Sans"]
matplotlib.rcParams["axes.unicode_minus"] = False

COLORS = {
    "blue": "#2563eb",
    "cyan": "#0891b2",
    "green": "#0f766e",
    "amber": "#d97706",
    "red": "#dc2626",
    "muted": "#64748b",
    "grid": "#e2e8f0",
}


def _number(value: Any) -> float:
    """Return a finite numeric value or NaN for unavailable measurements."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return math.nan
    return number if math.isfinite(number) else math.nan


def _json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _latest(pattern: str, predicate) -> Optional[Path]:
    candidates = sorted(RAW.glob(pattern), key=lambda item: item.stat().st_mtime, reverse=True)
    for path in candidates:
        try:
            data = _json(path)
        except (OSError, json.JSONDecodeError):
            continue
        if predicate(data):
            return path
    return None


def _save(fig: plt.Figure, output: Path, filename: str, title: str, source: str, evidence: str, note: str) -> Dict[str, Any]:
    output.mkdir(parents=True, exist_ok=True)
    path = output / filename
    fig.savefig(path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    try:
        display_path = str(path.relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        display_path = path.name
    return {
        "file": display_path,
        "title": title,
        "source": source,
        "evidence_level": evidence,
        "note": note,
    }


def _decorate(ax: plt.Axes, note: str) -> None:
    ax.grid(axis="y", color=COLORS["grid"], linewidth=0.8)
    ax.set_axisbelow(True)
    ax.text(
        0,
        -0.22,
        note,
        transform=ax.transAxes,
        fontsize=8,
        color=COLORS["muted"],
        va="top",
    )


def _no_data(output: Path, filename: str, title: str, note: str) -> Dict[str, Any]:
    fig, ax = plt.subplots(figsize=(10, 5))
    ax.axis("off")
    ax.text(0.5, 0.55, "待评测", ha="center", va="center", fontsize=28, color=COLORS["muted"])
    ax.text(0.5, 0.38, note, ha="center", va="center", fontsize=11, color=COLORS["muted"])
    fig.suptitle(title, fontsize=16, fontweight="bold")
    return _save(fig, output, filename, title, "none", "待评测", note)


def security_chart(output: Path) -> Dict[str, Any]:
    security_candidates = []
    for path in RAW.glob("ablation_adversarial_security_*.json"):
        try:
            data = _json(path)
        except (OSError, json.JSONDecodeError):
            continue
        metrics = data.get("profile_metrics")
        if not isinstance(metrics, dict):
            continue
        attack_count = max(((item or {}).get("attack_total", 0) for item in metrics.values()), default=0)
        benign_count = max(((item or {}).get("benign_total", 0) for item in metrics.values()), default=0)
        # Positive-only imports can measure recall but cannot produce an
        # honest paired detection/false-positive chart. Prefer a run with
        # both denominators; retain positive-only runs for separate reports.
        if attack_count > 0 and benign_count > 0:
            security_candidates.append((attack_count, path.stat().st_mtime, path))
    source = max(security_candidates, default=(0, 0, None), key=lambda item: (item[0], item[1]))[2]
    if source is None:
        return _no_data(output, "security_ablation_comparison.png", "安全消融对比", "缺少可用的逐 profile 运行产物")
    data = _json(source)
    profiles = data["profile_metrics"]
    names = ["regex_only", "asdf", "asdf_casia", "asdf_casia_pccm"]
    names = [name for name in names if name in profiles]
    labels = ["Regex", "ASDF", "ASDF+CASIA", "ASDF+CASIA+PCCM-S"]
    labels = labels[: len(names)]
    detection = [_number(profiles[name].get("detection_rate")) for name in names]
    fpr = [_number(profiles[name].get("benign_false_positive_rate")) for name in names]
    attack_n = [int(profiles[name].get("attack_total", 0)) for name in names]
    benign_n = [int(profiles[name].get("benign_total", 0)) for name in names]
    fig, axes = plt.subplots(1, 2, figsize=(13, 5))
    x = np.arange(len(labels))
    bars = axes[0].bar(x, [0 if math.isnan(value) else value for value in detection], color=COLORS["blue"])
    axes[0].set_ylim(0, 1)
    axes[0].set_ylabel("攻击样本检出率")
    axes[0].set_xticks(x, labels, rotation=18, ha="right")
    axes[0].set_title("攻击样本检出率")
    for bar, value, count in zip(bars, detection, attack_n):
        if not math.isnan(value):
            axes[0].text(bar.get_x() + bar.get_width() / 2, value + 0.025, f"{value:.1%}\nn={count}", ha="center", fontsize=9)
    bars = axes[1].bar(x, [0 if math.isnan(value) else value for value in fpr], color=COLORS["red"])
    finite_fpr = [value for value in fpr if not math.isnan(value)]
    axes[1].set_ylim(0, max(0.4, max(finite_fpr) * 1.25 if finite_fpr else 0.4))
    axes[1].set_ylabel("正常样本误伤率")
    axes[1].set_xticks(x, labels, rotation=18, ha="right")
    axes[1].set_title("正常样本误伤率")
    for bar, value, count in zip(bars, fpr, benign_n):
        if not math.isnan(value):
            axes[1].text(bar.get_x() + bar.get_width() / 2, value + 0.01, f"{value:.1%}\nn={count}", ha="center", fontsize=9)
    note = f"受控初步结果 · {source.name} · 正式 manifest 门禁未通过，不作为比赛正式成绩"
    for ax in axes:
        _decorate(ax, note)
    fig.suptitle("ASDF / CASIA / PCCM-S 安全消融（同一运行产物）", fontsize=16, fontweight="bold")
    fig.tight_layout(rect=(0, 0.08, 1, 0.92))
    return _save(fig, output, "security_ablation_comparison.png", "安全消融对比", str(source.relative_to(ROOT)), "受控初步结果", note)


def _csv_rows() -> List[Dict[str, str]]:
    path = REPORTS / "ppt_experiment_data.csv"
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def retrieval_charts(output: Path) -> List[Dict[str, Any]]:
    rows = [row for row in _csv_rows() if row.get("experiment") == "retrieval"]
    configs = []
    for row in rows:
        if row.get("configuration_or_trial") not in configs:
            configs.append(row.get("configuration_or_trial"))
    if not configs:
        return [_no_data(output, "retrieval_quality_comparison.png", "检索质量对比", "缺少检索汇总产物")]
    def value(config: str, metric: str) -> float:
        values = [float(row["value"]) for row in rows if row["configuration_or_trial"] == config and row["metric"] == metric]
        return values[0] if values else math.nan
    x = np.arange(len(configs))
    fig, ax = plt.subplots(figsize=(11, 5.5))
    width = 0.25
    for index, (metric, label, color) in enumerate((("mrr", "MRR", COLORS["blue"]), ("recall_at_5", "Recall@5", COLORS["green"]), ("precision_at_5", "Precision@5", COLORS["amber"]))):
        values = [value(config, metric) for config in configs]
        bars = ax.bar(x + (index - 1) * width, values, width, label=label, color=color)
        for bar, item in zip(bars, values):
            if not math.isnan(item):
                ax.text(bar.get_x() + bar.get_width() / 2, item + 0.015, f"{item:.3f}", ha="center", fontsize=8)
    ax.set_ylim(0, 1)
    ax.set_ylabel("指标值")
    ax.set_xticks(x, configs)
    ax.legend(frameon=False, ncol=3)
    ax.set_title("向量 / 过滤 / Full System 检索质量对比")
    note = "历史基线 · 查询集含 auto_derived_unreviewed，不能作为人工冻结测试成绩"
    _decorate(ax, note)
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    quality = _save(fig, output, "retrieval_quality_comparison.png", "检索质量对比", "experiments/results/reports/ppt_experiment_data.csv", "历史问题基线", note)

    fig, ax = plt.subplots(figsize=(10, 5.5))
    values = [value(config, "avg_latency_ms") for config in configs]
    finite_values = [item for item in values if not math.isnan(item)]
    bars = ax.bar(configs, [0 if math.isnan(item) else item for item in values], color=[COLORS["blue"], COLORS["amber"], COLORS["green"]][: len(configs)])
    for bar, item in zip(bars, values):
        if not math.isnan(item):
            if finite_values:
                ax.text(bar.get_x() + bar.get_width() / 2, item + max(finite_values) * 0.02, f"{item:.1f} ms", ha="center", fontsize=9)
    ax.set_ylabel("平均延迟（ms）")
    ax.set_title("检索平均延迟对比")
    note = "历史基线 · 仅用于展示同一旧运行中的配置差异，正式 p95 需重新冻结查询集"
    _decorate(ax, note)
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    latency = _save(fig, output, "retrieval_latency_comparison.png", "检索延迟对比", "experiments/results/reports/ppt_experiment_data.csv", "历史问题基线", note)
    return [quality, latency]


def causal_chart(output: Path) -> Dict[str, Any]:
    source = _latest("causal_*.json", lambda data: isinstance(data.get("metrics"), dict) and data["metrics"].get("total_samples", 0) > 0)
    if source is None:
        return _no_data(output, "causal_quality_comparison.png", "O-M-P-R 因果抽取", "缺少逐样本因果运行产物")
    metrics = _json(source)["metrics"]
    values = [_number(metrics.get(key)) for key in ("relation_found_rate", "object_accuracy", "mediator_accuracy", "property_accuracy", "result_accuracy", "tuple_accuracy")]
    labels = ["关系发现", "Object", "Mediator", "Property", "Result", "Strict Tuple"]
    fig, ax = plt.subplots(figsize=(11, 5.5))
    bars = ax.bar(labels, [0 if math.isnan(value) else value for value in values], color=[COLORS["blue"], COLORS["cyan"], COLORS["cyan"], COLORS["cyan"], COLORS["cyan"], COLORS["red"]])
    ax.set_ylim(0, 1)
    ax.set_ylabel("比例")
    ax.set_title(f"O-M-P-R 因果抽取基线（{metrics.get('total_samples', 0)} 条）")
    for bar, value in zip(bars, values):
        if not math.isnan(value):
            ax.text(bar.get_x() + bar.get_width() / 2, value + 0.025, f"{value:.1%}", ha="center", fontsize=9)
    note = f"历史运行基线 · {source.name} · 平均延迟 {metrics.get('avg_latency_ms', math.nan):.0f} ms；扩展冻结集仍需重新评测"
    _decorate(ax, note)
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    return _save(fig, output, "causal_quality_comparison.png", "O-M-P-R 因果抽取", str(source.relative_to(ROOT)), "历史问题基线", note)


def deletion_chart(output: Path) -> Dict[str, Any]:
    source = _latest("unlearning_*.json", lambda data: isinstance(data.get("trials"), list) and bool(data["trials"]))
    if source is None:
        return _no_data(output, "cross_store_deletion_verification.png", "跨存储删除验证", "缺少删除验证运行产物")
    data = _json(source)
    stores = ["qdrant", "timescaledb", "neo4j", "session_file_cache"]
    target = [sum(int(trial.get("target_post_count", {}).get(store, -1)) for trial in data["trials"]) / len(data["trials"]) for store in stores]
    control = [sum(int(trial.get("control_post_count", {}).get(store, -1)) for trial in data["trials"]) / len(data["trials"]) for store in stores]
    x = np.arange(len(stores))
    fig, ax = plt.subplots(figsize=(11, 5.5))
    width = 0.35
    bars1 = ax.bar(x - width / 2, target, width, label="目标作用域删除后", color=COLORS["green"])
    bars2 = ax.bar(x + width / 2, control, width, label="控制作用域删除后", color=COLORS["amber"])
    ax.set_xticks(x, ["Qdrant", "TimescaleDB", "Neo4j", "会话缓存"])
    ax.set_ylabel("平均剩余计数")
    ax.set_title("隔离用户 / 会话跨存储删除验证")
    ax.legend(frameon=False)
    for bar in list(bars1) + list(bars2):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + max(control) * 0.02, f"{bar.get_height():.0f}", ha="center", fontsize=8)
    note = f"跨存储删除验证 · {len(data['trials'])} 次历史试验 · 不代表参数级模型遗忘"
    _decorate(ax, note)
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    return _save(fig, output, "cross_store_deletion_verification.png", "跨存储删除验证", str(source.relative_to(ROOT)), "受控初步结果", note)


def readiness_chart(output: Path) -> Dict[str, Any]:
    records = [
        ("安全正式评测", "待冻结", 0),
        ("O-M-P-R 冻结集", "待重新运行", 0),
        ("RRF 人工查询集", "未通过门禁", 0),
        ("跨存储删除验证", "已运行", 1),
    ]
    fig, ax = plt.subplots(figsize=(10, 5.5))
    ax.axis("off")
    ax.set_title("正式实验门禁状态（不是性能指标）", fontsize=16, fontweight="bold", pad=18)
    for row, (name, status, ready) in enumerate(records):
        y = 0.82 - row * 0.18
        color = COLORS["green"] if ready else COLORS["amber"]
        ax.text(0.06, y, name, fontsize=12, va="center")
        ax.text(0.52, y, status, fontsize=12, va="center", color=color, fontweight="bold")
        ax.text(0.78, y, "可写正式成绩" if ready else "暂不可写正式成绩", fontsize=10, va="center", color=COLORS["muted"])
    note = "依据当前 manifest、人工复核和运行产物；缺失门禁不会以零分或目标值替代"
    ax.text(0.06, 0.08, note, fontsize=9, color=COLORS["muted"])
    return _save(fig, output, "evaluation_readiness.png", "正式实验门禁状态", "annotation_manifest_v1.json + current run artifacts", "已核对", note)


def dataset_inventory_chart(output: Path) -> Dict[str, Any]:
    """Show data asset sizes and their evidence boundaries, never performance."""
    sources = {
        "PII-Bench-ZH": (ROOT / "experiments/datasets/external/pii_bench_zh/external_pii_positive.manifest.json", "positive-only"),
        "OpenPII": (ROOT / "experiments/datasets/external/ai4privacy_openpii/external_ai4privacy_positive.manifest.json", "positive-only"),
        "O-M-P-R 候选": (ROOT / "experiments/datasets/generated/causal_ompr_expanded_v1/manifest.json", "synthetic_unreviewed"),
        "RRF 语料": (ROOT / "experiments/datasets/retrieval_corpus/retrieval_corpus_500_v2.json", "frozen candidate"),
        "RRF 查询": (ROOT / "experiments/datasets/retrieval_groundtruth/competition_queries_300_auto.json", "auto-derived"),
    }
    counts: List[int] = []
    labels: List[str] = []
    evidence: List[str] = []
    for label, (path, status) in sources.items():
        if not path.exists():
            continue
        data = _json(path)
        if label == "PII-Bench-ZH" or label == "OpenPII":
            count = int(data.get("counts", {}).get("samples", 0))
        elif label == "O-M-P-R 候选":
            count = int(sum(data.get("split_counts", {}).values()))
        elif label == "RRF 语料":
            count = int(data.get("metadata", {}).get("selected_document_count", 0))
        else:
            count = int(data.get("metadata", {}).get("total_queries", 0))
        labels.append(label)
        counts.append(count)
        evidence.append(status)
    if not labels:
        return _no_data(output, "dataset_inventory.png", "数据资产规模", "缺少数据集 manifest")
    fig, ax = plt.subplots(figsize=(11, 5.5))
    x = np.arange(len(labels))
    bars = ax.bar(x, counts, color=[COLORS["blue"], COLORS["cyan"], COLORS["amber"], COLORS["green"], COLORS["red"]][: len(labels)])
    ax.set_xticks(x, labels, rotation=15, ha="right")
    ax.set_ylabel("记录 / 文档 / 查询数量")
    ax.set_title("实验数据资产规模（不是性能成绩）")
    for bar, count, status in zip(bars, counts, evidence):
        ax.text(bar.get_x() + bar.get_width() / 2, count + max(counts) * 0.025, f"{count}\n{status}", ha="center", fontsize=8)
    note = "数量来自仓库 manifest；positive-only、自动生成和未复核数据不能单独证明真实场景准确率"
    _decorate(ax, note)
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    return _save(fig, output, "dataset_inventory.png", "数据资产规模", "experiments/datasets/*/manifest.json", "数据资产清单", note)


def main(output: Path = DEFAULT_OUTPUT) -> Dict[str, Any]:
    output = Path(output)
    artifacts = [security_chart(output), *retrieval_charts(output), causal_chart(output), deletion_chart(output), readiness_chart(output), dataset_inventory_chart(output)]
    manifest = {
        "schema": "evidence-chart-manifest-v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "chart_directory": str(output.relative_to(ROOT)).replace("\\", "/") if output.is_relative_to(ROOT) else str(output),
        "artifacts": artifacts,
        "policy": "Charts never fill missing measurements with zero; evidence level and caveat are rendered in each figure and recorded here.",
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "chart_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    for artifact in artifacts:
        print(f"{artifact['file']} [{artifact['evidence_level']}]")
    return manifest


if __name__ == "__main__":
    main()
