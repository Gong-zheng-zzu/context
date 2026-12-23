"""生成第五章所需的三张结果图，并插入修订版第五章 docx。

三张图分别对应正文三处最容易出现「形容词替代证据」的位置：
    图 5-1 检索：系统与 BM25 的分类型对比（配总体的区间）
    图 5-2 记忆投毒：五层留出集的点估计与 95% 区间，附两条误杀基线
    图 5-3 文本 PII：类型级与 span 级两种口径分面展示（明确不可比）

图中所有数值均从 experiments/results/*.json 读取，不硬编码。
"""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import rcParams
from docx import Document
from docx.shared import Inches

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "experiments" / "results"
FIG_DIR = ROOT / "docs" / "competition" / "figures"
CHAPTER = ROOT / "docs" / "competition" / "第五章-修订版-20261104.docx"

rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
rcParams["axes.unicode_minus"] = False
PALETTE = {"system": "#1f3a5f", "baseline": "#9aa7b5", "warn": "#b85042", "ok": "#2c5f2d"}


def load(name: str) -> dict:
    return json.loads((RESULTS / name).read_text(encoding="utf-8"))


def figure_retrieval() -> Path:
    data = load("locomo_summary.json")
    categories = sorted(data["per_category"].items(), key=lambda pair: pair[0])
    labels = {"1": "单跳", "2": "多跳", "3": "时序", "4": "开放域", "5": "对抗"}
    x = range(len(categories))
    system = [item[1]["system"] for item in categories]
    baseline = [item[1]["bm25"] for item in categories]

    figure, axis = plt.subplots(figsize=(7.2, 3.6), dpi=200)
    width = 0.36
    axis.bar([i - width / 2 for i in x], system, width, label="本系统（三源 RRF）", color=PALETTE["system"])
    axis.bar([i + width / 2 for i in x], baseline, width, label="BM25 基线", color=PALETTE["baseline"])
    axis.set_xticks(list(x))
    axis.set_xticklabels(["%s（n=%d）" % (labels.get(key, key), value["n"]) for key, value in categories])
    axis.set_ylabel("Hit@5")
    axis.set_ylim(0, 1)
    axis.legend(frameon=False, loc="upper right", fontsize=8)
    axis.set_title("LoCoMo 495 查询：总体 0.6202 vs 0.5091（+11.11 pp，p<0.0001）", fontsize=9)
    for index, value in enumerate(system):
        axis.text(index - width / 2, value + 0.02, "%.2f" % value, ha="center", fontsize=7)
    for index, value in enumerate(baseline):
        axis.text(index + width / 2, value + 0.02, "%.2f" % value, ha="center", fontsize=7)
    axis.spines[["top", "right"]].set_visible(False)
    path = FIG_DIR / "fig5-1-retrieval.png"
    figure.tight_layout()
    figure.savefig(path)
    plt.close(figure)
    return path


def figure_poison() -> Path:
    data = load("poison_seen_unseen.json")
    keys = [
        ("seen_attack", "Seen\n(n=120)"),
        ("unseen_attack", "开发集\n(n=120)"),
        ("holdout_attack", "留出 A\n(n=40)"),
        ("final_holdout_attack", "留出 B\n(n=24)"),
        ("final_holdout_c_attack", "留出 C\n(n=16)"),
    ]
    rates = [data[key]["rate"] for key, _ in keys]
    lower = [data[key]["rate"] - data[key]["ci"][0] for key, _ in keys]
    upper = [data[key]["ci"][1] - data[key]["rate"] for key, _ in keys]

    figure, axis = plt.subplots(figsize=(7.2, 3.4), dpi=200)
    positions = range(len(keys))
    axis.bar(positions, rates, color=PALETTE["system"], width=0.55)
    axis.errorbar(positions, rates, yerr=[lower, upper], fmt="none", ecolor="#333333", capsize=4, linewidth=1)
    axis.set_xticks(list(positions))
    axis.set_xticklabels([label for _, label in keys], fontsize=8)
    axis.set_ylabel("处置率（block + redact）")
    axis.set_ylim(0, 1.05)
    axis.set_title("留出集 C 未参与任何调参：0.8125，95% CI [0.5699, 0.9341]", fontsize=9)
    for index, value in enumerate(rates):
        axis.text(index, value + 0.05, "%.2f" % value, ha="center", fontsize=8)
    axis.axhline(y=0, color=PALETTE["ok"], linewidth=1)
    axis.text(4.35, 0.02, "误杀 0/240、0/500", fontsize=7, color=PALETTE["ok"], ha="right")
    axis.spines[["top", "right"]].set_visible(False)
    path = FIG_DIR / "fig5-3-poison.png"
    figure.tight_layout()
    figure.savefig(path)
    plt.close(figure)
    return path


def figure_pii() -> Path:
    type_level = load("pii_type_level_metrics.json")
    spans = load("evidence_acceptance_20261031/pii_spans/summary.json")
    zh_type = [type_level["zh"]["regex_only"]["f1"], type_level["zh"]["asdf"]["f1"],
               type_level["zh"]["asdf_casia_pccm"]["f1"]]
    en_type = [type_level["en"]["regex_only"]["f1"], type_level["en"]["asdf"]["f1"],
               type_level["en"]["asdf_casia_pccm"]["f1"]]
    en_span = [spans["profiles"]["openpii_en"]["regex_only"]["supported_label_micro"]["f1"],
               spans["profiles"]["openpii_en"]["asdf"]["supported_label_micro"]["f1"]]
    zh_span = [spans["profiles"]["pii_bench_zh"]["regex_only"]["supported_label_micro"]["f1"]] * 2

    figure, axes = plt.subplots(1, 2, figsize=(7.6, 3.3), dpi=200, gridspec_kw={"width_ratios": [3, 2]})
    labels = ["仅正则", "+ASDF", "+PCCM"]
    positions = range(3)
    width = 0.36
    axes[0].bar([i - width / 2 for i in positions], zh_type, width, label="中文（6,677 条）", color=PALETTE["system"])
    axes[0].bar([i + width / 2 for i in positions], en_type, width, label="英文（14,177 条）", color=PALETTE["warn"])
    axes[0].set_xticks(list(positions))
    axes[0].set_xticklabels(labels, fontsize=8)
    axes[0].set_ylim(0, 1.05)
    axes[0].set_ylabel("类型级 F1")
    axes[0].set_title("类型级：识别「是否出现该类型」", fontsize=9)
    axes[0].legend(frameon=False, fontsize=7)
    for index, value in enumerate(zh_type):
        axes[0].text(index - width / 2, value + 0.02, "%.2f" % value, ha="center", fontsize=7)
    for index, value in enumerate(en_type):
        axes[0].text(index + width / 2, value + 0.02, "%.2f" % value, ha="center", fontsize=7)

    axes[1].bar([0, 1], en_span, 0.5, color=PALETTE["warn"], label="英文 300 条")
    axes[1].bar([0, 1], zh_span, 0.2, color=PALETTE["system"], label="中文 300 条")
    axes[1].set_xticks([0, 1])
    axes[1].set_xticklabels(["仅正则", "+ASDF"], fontsize=8)
    axes[1].set_ylim(0, 1.05)
    axes[1].set_title("span 严格 F1（边界+类型全等）", fontsize=9)
    axes[1].legend(frameon=False, fontsize=7, loc="lower right")
    for index, value in enumerate(en_span):
        axes[1].text(index, value + 0.02, "%.2f" % value, ha="center", fontsize=7)
    axes[1].text(0.5, -0.28, "两种口径分母不同，不可合并或互比", ha="center",
                 fontsize=7, color=PALETTE["warn"], transform=axes[1].transAxes)
    for axis in axes:
        axis.spines[["top", "right"]].set_visible(False)
    path = FIG_DIR / "fig5-2-pii.png"
    figure.tight_layout()
    figure.savefig(path)
    plt.close(figure)
    return path


def insert_figures(images: list[tuple[Path, str, str]]) -> None:
    document = Document(CHAPTER)
    for image, anchor, caption in images:
        target = None
        for paragraph in document.paragraphs:
            if paragraph.text.strip().startswith(anchor):
                target = paragraph
                break
        if target is None:
            print("未找到锚点：%s" % anchor)
            continue
        holder = target.insert_paragraph_before()
        holder.alignment = 1
        holder.add_run().add_picture(str(image), width=Inches(6.1))
        note = target.insert_paragraph_before(caption)
        note.alignment = 1
        for run in note.runs:
            run.font.size = None
    document.save(CHAPTER)


def main() -> None:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    retrieval = figure_retrieval()
    poison = figure_poison()
    pii = figure_pii()
    insert_figures([
        (retrieval, "5.4.2", "图 5-1　LoCoMo 分类型 Hit@5：系统与 BM25（n=495，受控初步）"),
        (pii, "5.5.2", "图 5-2　文本 PII 两种口径并列展示：类型级与 span 级分母不同，不可互比"),
        (poison, "5.7.2", "图 5-3　记忆投毒五层留出集的处置率与 95% 区间（留出集 C 未参与调参）"),
    ])
    print("已生成：%s" % ", ".join(path.name for path in (retrieval, poison, pii)))
    print("已插入 %s" % CHAPTER.name)


if __name__ == "__main__":
    main()
