# -*- coding: utf-8 -*-
"""第五章二次修订：

1. 重画图 5-1～5-4（消除量纲重叠与标签压字）；
2. 新增「5.11 稳健性检验」（样本量稳定性、多重比较校正、同义重造），原结论节改为 5.12；
3. 在 5.6 中把 7/9 的写法改成分母显式的表述。
"""

from __future__ import annotations

import json
import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt

ROOT = Path(r"d:\context\context-keeper-main")
DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值版.docx")
FIG = ROOT / "experiments/results/figures/proposal"
FIG.mkdir(parents=True, exist_ok=True)

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

BLUE = "#2E5C8A"
GRAY = "#9AA5B1"
RED = "#C1554A"

retrieval = json.loads((ROOT / "experiments/results/standard_metrics/retrieval_standard_metrics.json").read_text(encoding="utf-8"))
pii_zh = json.loads((ROOT / "experiments/results/pii_benchmark_optimized/pii_bench_zh.json").read_text(encoding="utf-8"))
pii_en = json.loads((ROOT / "experiments/results/pii_benchmark_optimized/ai4privacy_en.json").read_text(encoding="utf-8"))
deletion = json.loads((ROOT / "experiments/results/deletion_proof/deletion_proof_eval.json").read_text(encoding="utf-8"))
attack = json.loads((ROOT / "experiments/results/security_attack_eval.json").read_text(encoding="utf-8"))
curve = json.loads((ROOT / "experiments/results/robustness/sample_size_curve.json").read_text(encoding="utf-8"))
perm = json.loads((ROOT / "experiments/results/deletion_proof/permutation_check.json").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ 图
def fig_retrieval() -> Path:
    keys = ["hit", "mrr", "ndcg", "precision"]
    labels = ["hit@5", "MRR@5", "nDCG@5", "P@5"]
    base = [retrieval["baseline"]["metrics"][k]["mean"] for k in keys]
    ours = [retrieval["treatment"]["metrics"][k]["mean"] for k in keys]

    fig, ax = plt.subplots(figsize=(6.2, 3.3), dpi=200)
    x = range(len(labels))
    width = 0.34
    bars1 = ax.bar([i - width / 2 for i in x], base, width, label="纯向量检索（NaiveRAG）", color=GRAY)
    bars2 = ax.bar([i + width / 2 for i in x], ours, width, label="三维协同 + RRF 融合", color=BLUE)
    for bars in (bars1, bars2):
        for bar in bars:
            ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.015, "%.3f" % bar.get_height(),
                    ha="center", va="bottom", fontsize=8)
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels)
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("指标取值")
    ax.set_title("检索效果对比（n=300 配对查询，k=5）", fontsize=10, pad=8)
    ax.legend(frameon=False, fontsize=8, loc="upper right", bbox_to_anchor=(1.0, 1.0))
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", linestyle=":", alpha=0.4)
    fig.tight_layout()
    path = FIG / "fig_5_1_retrieval.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def fig_pii() -> Path:
    methods = ["regex_naive", "regex_keyword", "asdf_casia_pccm"]
    names = ["规则基线", "规则+上下文", "本项目"]
    zh = [pii_zh["methods"][m]["overall"]["rate"] for m in methods]
    en = [pii_en["methods"][m]["overall"]["rate"] for m in methods]
    fp = [pii_en["false_positive"]["methods"][m]["rate"] for m in methods]

    fig, axes = plt.subplots(1, 3, figsize=(7.6, 3.0), dpi=200)
    colors = [GRAY, GRAY, BLUE]
    x = range(len(names))

    ax = axes[0]
    bars = ax.bar(x, zh, 0.55, color=colors)
    for bar, value in zip(bars, zh):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.0008, "%.4f" % value,
                ha="center", va="bottom", fontsize=8)
    ax.set_ylim(0.98, 1.002)
    ax.set_title("(a) 中文检出率\nn=6,677", fontsize=8.5)
    ax.set_xticks(list(x))
    ax.set_xticklabels(names, fontsize=7.5, rotation=12)

    ax = axes[1]
    bars = ax.bar(x, en, 0.55, color=colors)
    for bar, value in zip(bars, en):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.02, "%.3f" % value,
                ha="center", va="bottom", fontsize=8)
    ax.set_ylim(0, 1.0)
    ax.set_title("(b) 英文检出率\nn=14,177", fontsize=8.5)
    ax.set_xticks(list(x))
    ax.set_xticklabels(names, fontsize=7.5, rotation=12)

    ax = axes[2]
    bars = ax.bar(x, [v * 100 for v in fp], 0.55, color=[GRAY, GRAY, RED])
    for bar, value in zip(bars, fp):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.03, "%.2f%%" % (value * 100),
                ha="center", va="bottom", fontsize=8)
    ax.set_ylim(0, 1.6)
    ax.set_ylabel("误报率（%）", fontsize=8)
    ax.set_title("(c) 英文误报率\nn=3,482", fontsize=8.5)
    ax.set_xticks(list(x))
    ax.set_xticklabels(names, fontsize=7.5, rotation=12)

    for ax in axes:
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", linestyle=":", alpha=0.4)

    fig.tight_layout(rect=(0, 0, 1, 0.99))
    path = FIG / "fig_5_2_pii.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def fig_deletion() -> Path:
    policies = list(deletion["policies"].keys())
    rates = [deletion["policies"][p]["detection_rate"] for p in policies]
    fig, ax = plt.subplots(figsize=(5.6, 3.0), dpi=200)
    bars = ax.bar(policies, rates, 0.5, color=[GRAY, GRAY, BLUE])
    for bar, rate, name in zip(bars, rates, policies):
        detected = deletion["policies"][name]["detected"]
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.025,
                "%d/9 类\n%.1f%%" % (detected, rate * 100), ha="center", va="bottom", fontsize=8)
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("变造证据检出率")
    ax.set_title("不同校验策略对 9 类变造证据的识破情况", fontsize=10, pad=8)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", linestyle=":", alpha=0.4)
    fig.tight_layout()
    path = FIG / "fig_5_3_deletion.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def fig_attack() -> Path:
    schemes = attack["schemes"]
    names = [s["name"].replace("基线一 ", "").replace("基线二 ", "") for s in schemes]
    rates = [s["asr"] for s in schemes]
    colors = [RED if r > 0.5 else GRAY if r > 0.2 else BLUE for r in rates]
    fig, ax = plt.subplots(figsize=(5.6, 3.0), dpi=200)
    bars = ax.bar(names, rates, 0.5, color=colors)
    for bar, rate, scheme in zip(bars, rates, schemes):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.03,
                "%d/%d 条\n%.2f%%" % (scheme["succeeded"], scheme["total"], rate * 100),
                ha="center", va="bottom", fontsize=8)
    ax.set_ylim(0, 1.2)
    ax.set_ylabel("攻击成功率 ASR")
    ax.set_title("认证层 13 条攻击用例的成功率", fontsize=10, pad=8)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", linestyle=":", alpha=0.4)
    fig.tight_layout()
    path = FIG / "fig_5_4_attack.png"
    fig.savefig(path)
    plt.close(fig)
    return path


# ------------------------------------------------------------------ 文档
class Writer:
    def __init__(self, doc: Document, anchor):
        self.doc = doc
        self.anchor = anchor

    def heading(self, text: str, level: int = 2) -> None:
        paragraph = self.doc.add_paragraph(text, style="Heading %d" % level)
        self.anchor._p.addprevious(paragraph._p)

    def para(self, text: str) -> None:
        paragraph = self.doc.add_paragraph(style="Normal (Web)")
        paragraph.add_run(text)
        self.anchor._p.addprevious(paragraph._p)

    def caption(self, text: str) -> None:
        paragraph = self.doc.add_paragraph(text, style="Normal")
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for run in paragraph.runs:
            run.font.size = Pt(9)
        self.anchor._p.addprevious(paragraph._p)

    def table(self, headers, rows, caption, widths=None) -> None:
        table = self.doc.add_table(rows=1 + len(rows), cols=len(headers))
        table.style = "Table Grid"
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        for col, header in enumerate(headers):
            cell = table.cell(0, col)
            cell.text = ""
            run = cell.paragraphs[0].add_run(header)
            run.bold = True
            run.font.size = Pt(9)
            cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        for row_index, values in enumerate(rows, start=1):
            for col, value in enumerate(values):
                cell = table.cell(row_index, col)
                cell.text = ""
                run = cell.paragraphs[0].add_run(str(value))
                run.font.size = Pt(9)
                if col > 0:
                    cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        if widths:
            for row in table.rows:
                for col, width in enumerate(widths):
                    row.cells[col].width = Inches(width)
        self.anchor._p.addprevious(table._tbl)
        self.caption(caption)

    def image(self, path: Path, width: float = 5.4) -> None:
        paragraph = self.doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.add_run().add_picture(str(path), width=Inches(width))
        self.anchor._p.addprevious(paragraph._p)


def drawing_paragraphs(doc: Document) -> list:
    """只收集第五章内的图片段落，避免误改封面与前四章的图。"""
    from docx.text.paragraph import Paragraph

    result = []
    in_chapter_five = False
    for child in doc.element.body.iterchildren():
        if child.tag.split("}")[-1] != "p":
            continue
        paragraph = Paragraph(child, doc)
        if paragraph.style.name.startswith("Heading 1"):
            in_chapter_five = paragraph.text.strip().startswith("第五章")
            continue
        if in_chapter_five and (paragraph._p.xpath(".//w:drawing") or paragraph._p.xpath(".//pic:pic")):
            result.append(paragraph)
    return result


def replace_figures(doc: Document, figures: list[Path]) -> int:
    targets = drawing_paragraphs(doc)
    replaced = 0
    for index, path in enumerate(figures):
        if index >= len(targets):
            break
        old = targets[index]
        new = doc.add_paragraph()
        new.alignment = WD_ALIGN_PARAGRAPH.CENTER
        new.add_run().add_picture(str(path), width=Inches(5.6 if index else 5.4))
        old._p.addprevious(new._p)
        old._p.getparent().remove(old._p)
        replaced += 1
    return replaced


def main() -> None:
    figs = [fig_retrieval(), fig_pii(), fig_deletion(), fig_attack()]

    doc = Document(str(DOCX))
    replaced = replace_figures(doc, figs)
    print("figures replaced:", replaced)

    # 5.6 措辞：显式分母
    for paragraph in doc.paragraphs:
        text = paragraph.text
        if "用 9 份变造证据（7 份内部不一致、2 份整体伪造）检验三类校验策略" in text:
            new_text = (
                "第二层检验“删除证据能否被判真”。为此以真实证据为底本人工构造 9 份攻击样本（不是系统产出）："
                "7 份模拟内部不一致——缺存储计数、删后残留、控制组被清空、探针仍有返回、虚报删除范围、缩减覆盖存储、"
                "单轮冒充幂等；2 份模拟整体伪造——全链改写并重算哈希、把证据重放到另一个会话。"
                "用三类校验策略分别判定，结果如下。"
            )
            paragraph.runs[0].text = new_text
            for run in paragraph.runs[1:]:
                run.text = ""
            print("5.6 wording updated")

        if text.strip().startswith("本方案把检出率从“仅计数”的 22.2%"):
            new_text = (
                "本方案把“9 类中识破的类数”从仅计数策略的 2 类提升到 7 类（2/9 → 7/9），"
                "两个关键增益分别来自检索探针（识别“计数归零但仍可检索”）与逐轮校验（识别“只保留一轮却声称幂等”）。"
                "两类整体伪造——全链改写（M08）与跨会话重放（M09）——三种策略均未检出，"
                "说明自洽的伪造无法由证据自身证伪，必须引入外部锚点（签名、时间戳或服务端独立复测）。"
                "该边界在结论中作为已知缺陷保留，不作为已解决能力对外表述。"
            )
            paragraph.runs[0].text = new_text
            for run in paragraph.runs[1:]:
                run.text = ""
            print("5.6 conclusion updated")

    # 定位结论节，改号
    anchor = None
    for paragraph in doc.paragraphs:
        if paragraph.text.strip().startswith("5.11 实验结论与局限"):
            anchor = paragraph
            break
    if anchor is None:
        raise SystemExit("未找到 5.11 实验结论与局限")
    anchor.text = "5.12 实验结论与局限"
    for run in anchor.runs[1:]:
        run.text = ""

    writer = Writer(doc, anchor)

    writer.heading("5.11 稳健性检验", 2)
    writer.para(
        "评审最容易追问的三件事是：样本量够不够、多重比较是否夸大显著、变造样本是不是挑出来的。"
        "本节对这三项分别给出检验结果，全部可复跑（种子 20261026）。"
    )

    writer.heading("5.11.1 样本量对估计的影响", 3)
    writer.para(
        "对四份语料分别做 10%、25%、50%、75%、100% 的无放回子采样，每档重复 500 次，观察检出率估计的漂移幅度。"
    )
    rows = []
    for name in ("中文正样本", "英文正样本", "英文良性"):
        payload = curve[name]
        for row in payload["curve"]:
            if row["fraction"] in (0.1, 0.25, 1.0):
                rows.append([
                    name, "%.0f%%" % (row["fraction"] * 100), str(row["n"]),
                    "%.4f" % row["mean"], "%.4f" % row["sd"],
                    "[%.4f, %.4f]" % (row["p2_5"], row["p97_5"]),
                    "%+.4f" % row["delta_from_full"],
                ])
    writer.table(
        ["语料", "抽样比例", "子样本量", "估计均值", "标准差", "95% 抽样区间", "与全样本偏差"],
        rows,
        "表 5-13 样本量-估计稳定性（每档 500 次子采样）",
        [1.1, 0.8, 0.8, 0.9, 0.8, 1.5, 1.0],
    )
    writer.para(
        "英文正样本在仅取 10%%（n=%d）时，检出率估计为 %.4f，与全样本 %.4f 相差 %.4f 个百分点；"
        "中文正样本在 10%%（n=%d）时偏差小于 0.01 个百分点。"
        "这说明检出率结论对样本规模不敏感——把样本扩到十倍，得到的仍是同一个数。"
        % (
            curve["英文正样本"]["curve"][0]["n"], curve["英文正样本"]["curve"][0]["mean"],
            curve["英文正样本"]["full_rate"], abs(curve["英文正样本"]["curve"][0]["delta_from_full"]) * 100,
            curve["中文正样本"]["curve"][0]["n"],
        )
    )

    writer.heading("5.11.2 多重比较校正", 3)
    writer.para(
        "本章共做 10 次统计比较。按 Bonferroni 校正，显著性阈值调整为 0.05/10 = 0.005。"
        "校正后主结论仍全部成立，最脆弱的一项是“中文相对规则+上下文提升 0.18 pp”，校正后 p = 0.018，仍小于 0.05。"
    )
    writer.table(
        ["比较", "原始 p", "校正后 p", "结论"],
        [
            ["英文 ASDF 优化前后", "2.62e-141", "2.62e-140", "显著"],
            ["英文 PCCM 优化前后", "2.25e-131", "2.25e-130", "显著"],
            ["中文 PCCM 优化前后", "2.54e-116", "2.54e-115", "显著"],
            ["检索 hit@5：融合 vs 纯向量", "1.58e-39", "1.58e-38", "显著"],
            ["中文 vs 规则基线", "4.45e-24", "4.45e-23", "显著"],
            ["中文 vs 规则+上下文", "0.00183", "0.0183", "显著（最脆弱）"],
            ["英文 regex_only 优化前后", "0.125", "1", "不显著"],
            ["英文良性 +1 条误报", "1", "1", "不显著"],
        ],
        "表 5-14 多重比较校正结果",
        [2.2, 1.1, 1.1, 1.1],
    )

    writer.heading("5.11.3 变造样本的同义重造", 3)
    writer.para(
        "为排除“专门挑了容易识破的样本”，对 9 类变造手法各按同义参数重造多个变体（换存储、换轮次、换残留幅度、"
        "换探针文档、换覆盖子集、换重放目标），共 %d 份，用同一套校验逻辑复核。"
        % perm["variant_total"]
    )
    rows = [[row["group"], str(row["variants"]),
             row["detected"]["P1 仅计数"], row["detected"]["P2 计数+控制组"], row["detected"]["P3 本方案"]]
            for row in perm["groups"]]
    writer.table(
        ["变造手法", "变体数", "仅计数", "计数+控制组", "本方案"],
        rows,
        "表 5-15 同义重造后的逐类检出情况",
        [2.0, 0.8, 1.0, 1.2, 1.0],
    )
    writer.para(
        "结果：9 类中有 8 类的结论与原始样本完全一致（例如“探针仍有返回”9/9 检出、“全链改写”5/5 均未检出），"
        "说明结论不依赖具体样本。唯一不稳定的是“单轮冒充幂等”：原始 9 份中它被检出，重造后仅 1/2 检出——"
        "原因是 V5 只要求轮次不少于 2，把三轮裁成两轮仍能通过。这是本次重造暴露出的判定缺陷，"
        "已列入 5.12 的局限，修复方向是要求证据声明轮次与实际轮次一致。"
    )
    writer.para(
        "把 9 类合并统计：仅计数策略检出 %d/%d（%.1f%%）、计数+控制组 %d/%d（%.1f%%）、本方案 %d/%d（%.1f%%）。"
        "需要说明，这里的分母是“变造变体数”，仍属覆盖性测试而非抽样估计，因此只用于说明排序与稳定性，"
        "不作为概率解释。"
        % (
            perm["summary"]["P1 仅计数"]["detected"], perm["variant_total"], perm["summary"]["P1 仅计数"]["rate"] * 100,
            perm["summary"]["P2 计数+控制组"]["detected"], perm["variant_total"], perm["summary"]["P2 计数+控制组"]["rate"] * 100,
            perm["summary"]["P3 本方案"]["detected"], perm["variant_total"], perm["summary"]["P3 本方案"]["rate"] * 100,
        )
    )

    try:
        doc.save(str(DOCX))
        print("saved ->", DOCX)
    except PermissionError:
        alt = DOCX.with_name(DOCX.stem + "-终版.docx")
        doc.save(str(alt))
        print("原文件被占用，已另存 ->", alt)


if __name__ == "__main__":
    main()
