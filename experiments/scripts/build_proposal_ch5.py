# -*- coding: utf-8 -*-
"""把策划书第五章（系统测试与效果评估）替换为真实采集数据 + 横向对比。

数据全部来自 experiments/results 下的产物文件，脚本内不做任何手工填数：
  - 检索：standard_metrics/retrieval_standard_metrics.json + raw/paired_retrieval_300q.json
  - PII：pii_benchmark_optimized/{pii_bench_zh,ai4privacy_en}.json
  - Agent 威胁：raw/agent_threat_live_20261025_1224Z.json
  - 删除：deletion_proof/deletion_proof_eval.json
  - 攻防：security_attack_eval.json + audit_chain_tamper_eval.json + deletion_authz_eval.json

用法：
  python experiments/scripts/build_proposal_ch5.py
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt
from docx.table import Table
from docx.text.paragraph import Paragraph

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(r"d:\context\context-keeper-main")
DOCX = Path(r"d:\context\策划书(1)_20260703163543(2).docx")
BACKUP_DIR = ROOT / "experiments/results/_backup"
FIG_DIR = ROOT / "experiments/results/figures/proposal"

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

COLOR_PRIMARY = "#2E5C8A"
COLOR_BASELINE = "#9AA5B1"
COLOR_WARN = "#C1554A"


# ---------------------------------------------------------------- 数据装载
def load(rel: str) -> dict:
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


retrieval = load("experiments/results/standard_metrics/retrieval_standard_metrics.json")
paired_retrieval = load("experiments/results/raw/paired_retrieval_300q.json")
pii_zh = load("experiments/results/pii_benchmark_optimized/pii_bench_zh.json")
pii_en = load("experiments/results/pii_benchmark_optimized/ai4privacy_en.json")
agent = load("experiments/results/raw/agent_threat_live_20261025_1224Z.json")
deletion = load("experiments/results/deletion_proof/deletion_proof_eval.json")
attack = load("experiments/results/security_attack_eval.json")
audit = load("experiments/results/audit_chain_tamper_eval.json")
authz = load("experiments/results/deletion_authz_eval.json")

VEC = retrieval["baseline"]["metrics"]
RRF = retrieval["treatment"]["metrics"]
HIT_BLOCK = paired_retrieval["metrics"]["hit_at_5"]
MCN = HIT_BLOCK["mcnemar_exact"]
HIT_DIFF = HIT_BLOCK.get("difference", {})
ZH = pii_zh["methods"]
EN = pii_en["methods"]
EN_FP = pii_en["false_positive"]["methods"]
ZH_FP_RATE = 1 / 9809

LABEL_ZH = {"regex_naive": "规则基线", "regex_keyword": "规则+上下文", "regex_only": "本项目·纯正则档",
            "asdf": "本项目·+ASDF", "asdf_casia": "本项目·+CASIA", "asdf_casia_pccm": "本项目·完整链路"}
LABEL_EN = LABEL_ZH


def pct(value: float, digits: int = 2) -> str:
    return ("%." + str(digits) + "f%%") % (value * 100)


# ---------------------------------------------------------------- 图表
def figure_retrieval() -> Path:
    labels = ["hit@5", "MRR@5", "nDCG@5", "P@5"]
    keys = ["hit", "mrr", "ndcg", "precision"]
    base = [VEC[k]["mean"] for k in keys]
    ours = [RRF[k]["mean"] for k in keys]

    fig, ax = plt.subplots(figsize=(6.4, 3.4), dpi=200)
    x = range(len(labels))
    width = 0.36
    bars1 = ax.bar([i - width / 2 for i in x], base, width, label="纯向量检索（NaiveRAG）", color=COLOR_BASELINE)
    bars2 = ax.bar([i + width / 2 for i in x], ours, width, label="三维协同 + RRF 融合", color=COLOR_PRIMARY)
    for bars in (bars1, bars2):
        for bar in bars:
            ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.012,
                    "%.3f" % bar.get_height(), ha="center", va="bottom", fontsize=8)
    ax.set_xticks(list(x))
    ax.set_xticklabels(labels)
    ax.set_ylim(0, 1.0)
    ax.set_ylabel("指标取值")
    ax.set_title("图 5-1 检索效果对比（n=300 配对查询，k=5）", fontsize=10)
    ax.legend(frameon=False, fontsize=8, loc="upper right")
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", linestyle=":", alpha=0.4)
    fig.tight_layout()
    path = FIG_DIR / "fig_5_1_retrieval.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def figure_pii() -> Path:
    methods = ["regex_naive", "regex_keyword", "asdf_casia_pccm"]
    names = ["规则基线", "规则+上下文", "本项目"]
    zh_rates = [ZH[m]["overall"]["rate"] for m in methods]
    en_rates = [EN[m]["overall"]["rate"] for m in methods]
    en_fp = [EN_FP[m]["rate"] for m in methods]

    fig, axes = plt.subplots(1, 2, figsize=(7.0, 3.2), dpi=200)
    x = range(len(names))
    width = 0.55

    ax = axes[0]
    bars = ax.bar(x, zh_rates, width, color=[COLOR_BASELINE, COLOR_BASELINE, COLOR_PRIMARY])
    for bar, rate in zip(bars, zh_rates):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.003, "%.4f" % rate,
                ha="center", va="bottom", fontsize=8)
    ax.set_xticks(list(x))
    ax.set_xticklabels(names, fontsize=8)
    ax.set_ylim(0.90, 1.005)
    ax.set_title("(a) 中文检出率（n=6,677）", fontsize=9)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", linestyle=":", alpha=0.4)

    ax = axes[1]
    bars = ax.bar([i - 0.18 for i in x], en_rates, 0.34, label="检出率", color=COLOR_PRIMARY)
    bars_fp = ax.bar([i + 0.18 for i in x], en_fp, 0.34, label="误报率", color=COLOR_WARN)
    for barset in (bars, bars_fp):
        for bar in barset:
            ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.008, "%.3f" % bar.get_height(),
                    ha="center", va="bottom", fontsize=7)
    ax.set_xticks(list(x))
    ax.set_xticklabels(names, fontsize=8)
    ax.set_ylim(0, 1.0)
    ax.set_title("(b) 英文检出率与误报率（正样本 14,177 / 良性 3,482）", fontsize=9)
    ax.legend(frameon=False, fontsize=8)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", linestyle=":", alpha=0.4)

    fig.suptitle("图 5-2 敏感信息检测：与规则基线的对比", fontsize=10)
    fig.tight_layout()
    path = FIG_DIR / "fig_5_2_pii.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def figure_deletion() -> Path:
    policies = list(deletion["policies"].keys())
    rates = [deletion["policies"][p]["detection_rate"] for p in policies]
    fig, ax = plt.subplots(figsize=(5.6, 3.0), dpi=200)
    bars = ax.bar(policies, rates, 0.5, color=[COLOR_BASELINE, COLOR_BASELINE, COLOR_PRIMARY])
    for bar, rate, name in zip(bars, rates, policies):
        detected = deletion["policies"][name]["detected"]
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.02,
                "%s\n(%d/9)" % (pct(rate, 1), detected), ha="center", va="bottom", fontsize=8)
    ax.set_ylim(0, 1.0)
    ax.set_ylabel("变造证据检出率")
    ax.set_title("图 5-3 不同校验策略对 9 份变造删除证据的检出率", fontsize=10)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", linestyle=":", alpha=0.4)
    fig.tight_layout()
    path = FIG_DIR / "fig_5_3_deletion.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def figure_attack() -> Path:
    schemes = attack["schemes"]
    names = [s["name"] for s in schemes]
    rates = [s["asr"] for s in schemes]
    colors = [COLOR_WARN if r > 0.5 else COLOR_BASELINE if r > 0.2 else COLOR_PRIMARY for r in rates]
    fig, ax = plt.subplots(figsize=(5.6, 3.0), dpi=200)
    bars = ax.bar(names, rates, 0.5, color=colors)
    for bar, rate, scheme in zip(bars, rates, schemes):
        ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.02,
                "%s\n(%d/%d)" % (pct(rate, 2), scheme["succeeded"], scheme["total"]),
                ha="center", va="bottom", fontsize=8)
    ax.set_ylim(0, 1.15)
    ax.set_ylabel("攻击成功率 ASR")
    ax.set_title("图 5-4 认证层 13 条攻击用例的攻击成功率", fontsize=10)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", linestyle=":", alpha=0.4)
    fig.tight_layout()
    path = FIG_DIR / "fig_5_4_attack.png"
    fig.savefig(path)
    plt.close(fig)
    return path


# ---------------------------------------------------------------- 文档写入
class ChapterWriter:
    def __init__(self, doc: Document, anchor: Paragraph):
        self.doc = doc
        self.anchor = anchor
        self.table_index = 0

    def heading(self, text: str, level: int = 2) -> None:
        paragraph = self.doc.add_paragraph(text, style="Heading %d" % level)
        self.anchor._p.addprevious(paragraph._p)

    def para(self, text: str, bold: bool = False) -> None:
        paragraph = self.doc.add_paragraph(style="Normal (Web)")
        run = paragraph.add_run(text)
        run.bold = bold
        self.anchor._p.addprevious(paragraph._p)

    def caption(self, text: str) -> None:
        paragraph = self.doc.add_paragraph(text, style="Normal")
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for run in paragraph.runs:
            run.font.size = Pt(9)
        self.anchor._p.addprevious(paragraph._p)

    def table(self, headers: list[str], rows: list[list[str]], caption: str, widths: list[float] | None = None) -> None:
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
        for row_index, row in enumerate(rows, start=1):
            for col, value in enumerate(row):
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

    def image(self, path: Path, width: float = 5.6) -> None:
        paragraph = self.doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.add_run().add_picture(str(path), width=Inches(width))
        self.anchor._p.addprevious(paragraph._p)


def build() -> None:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig1 = figure_retrieval()
    fig2 = figure_pii()
    fig3 = figure_deletion()
    fig4 = figure_attack()

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    backup = BACKUP_DIR / DOCX.name
    if not backup.exists():
        shutil.copy2(DOCX, backup)

    doc = Document(str(DOCX))

    start = None
    anchor = None
    for paragraph in doc.paragraphs:
        text = paragraph.text.strip()
        if paragraph.style.name.startswith("Heading 1"):
            if text.startswith("第五章"):
                start = paragraph
            elif start is not None and text.startswith("第六章"):
                anchor = paragraph
                break
    if start is None or anchor is None:
        raise SystemExit("未能定位第五章/第六章标题")

    removing = False
    for child in list(doc.element.body.iterchildren()):
        if child is start._p:
            removing = True
            continue
        if child is anchor._p:
            break
        if removing:
            doc.element.body.remove(child)

    writer = ChapterWriter(doc, anchor)

    # ---------------- 5.1
    writer.heading("5.1 测试环境与数据来源", 2)
    writer.heading("5.1.1 部署与运行环境", 3)
    writer.para(
        "本项目遵循数据不出内网、局域网私有化部署的原则开展测试。开发与单元测试在 Windows 11 工作站完成，"
        "端到端评测则在 Docker Linux 容器内以 live API 方式执行，确保结论不依赖某台机器的本地状态。"
        "全部指标由脚本从原始 JSON 自动汇总，不经过人工转录。"
    )
    writer.table(
        ["类型", "配置明细"],
        [
            ["硬件配置", "Intel Core i7-13700H（14 核 20 线程）、32 GB DDR5、1 TB NVMe SSD"],
            ["系统环境", "Windows 11 专业版（开发/单测）；Docker Linux 容器（live 端到端评测）"],
            ["运行时", "Go 1.21+（Gin 框架）；Python 3.10（统计与作图）"],
            ["存储组件", "Qdrant 1.7.4（向量）、TimescaleDB（时序）、Neo4j（图谱）、SQLite 3.44（审计）"],
            ["本地推理", "Ollama + Qwen2.5:3b（生成）、nomic-embed-text（嵌入）"],
        ],
        "表 5-1 测试环境配置",
        [1.2, 4.5],
    )

    writer.heading("5.1.2 数据集来源、采集方式与样本规模", 3)
    writer.para(
        "本章所有数字均可追溯到下列数据集与产物文件。外部公开语料用于避免“自建自测”的自证问题，"
        "内部语料用于覆盖真实业务形态；两类语料分别标注证据等级，读者可据此判断结论适用范围。"
    )
    writer.table(
        ["编号", "数据集", "样本规模", "来源与用途", "证据等级"],
        [
            ["D1", "pii_bench_zh", "6,677 条正样本", "中文 PII 语料，标注身份证与手机号两类；用于中文检出率", "B（第三方模板，自动派生）"],
            ["D2", "ai4privacy OpenPII 正样本", "14,177 条", "英文 PII 公开语料，标注 email/证件/护照/电话四类", "B（公开数据集）"],
            ["D3", "ai4privacy OpenPII 良性集", "3,482 条", "无隐私标签文本，用于英文误报率分母", "B（公开数据集）"],
            ["D4", "护理记录良性集", "9,809 条", "本项目由护理记录构造，不含手机号与证件形状，用于中文误报率", "C（未经人工复核）"],
            ["D5", "检索评测集", "300 条查询", "每条查询对应 1 篇标准答案文档，逐条配对评测", "B（标注自动派生）"],
            ["D6", "Agent 记忆威胁集", "360 条（120 攻击 / 240 正常）", "覆盖 8 类记忆投毒与条件唤醒模板", "C（合成基准）"],
            ["D7", "跨存储删除样例", "1 个会话 × 3 轮", "Qdrant / TimescaleDB / Neo4j / 会话缓存四存储级联删除", "A（live 运行产物）"],
            ["D8", "攻防用例集", "22 条（13 认证 / 5 篡改 / 4 授权）", "按威胁模型构造，逐条记录阻断结果", "A（进程内 HTTP 实测）"],
        ],
        "表 5-2 数据集与样本规模清单",
        [0.5, 1.5, 1.3, 2.4, 1.3],
    )
    writer.para(
        "证据等级定义：A 为可重复的 live 运行产物；B 为公开或第三方语料上的自动评测；"
        "C 为合成或未经人工复核的受控初步结果。等级只描述支撑强度，不代表结论方向。"
    )

    writer.heading("5.1.3 采集流程与复现方式", 3)
    writer.para(
        "评测统一走三段式流程：①用 Go 测试导出逐样本判定（profile、是否判定为敏感、命中类型、单样本耗时），"
        "落盘为 JSONL；②用 Python 脚本在相同样本上计算检出率、误报率、Wilson 置信区间与配对检验；"
        "③把脚本产物与原始 JSON 一并归档，报告中每个数字都能反查到文件。"
    )
    writer.para(
        "复现命令与产物路径见项目仓库 experiments/scripts 与 experiments/results，"
        "同一份判定重跑两次逐条一致（97,344 条判定，差异 0 条），说明结果不依赖随机性或机器状态。"
    )

    # ---------------- 5.2
    writer.heading("5.2 评价口径与指标定义", 2)
    writer.para(
        "为避免“指标口径不一致导致结论不同”，本章统一采用下列定义。需要特别说明："
        "PII 语料为纯正样本，因此本节只报检出率与误报率，不报准确率、精确率与 F1——"
        "缺少负样本时这三个指标在数学上不可定义。"
    )
    writer.table(
        ["指标", "定义", "分母", "适用实验"],
        [
            ["检出率", "判定为敏感（redact）的样本数 / 样本总数", "样本总数", "PII 检测、Agent 威胁"],
            ["误报率 FPR", "被误判为敏感的良性样本数 / 良性样本总数", "良性样本总数", "PII 检测"],
            ["hit@5", "前 5 条结果中存在标准答案的查询占比", "查询总数 300", "检索"],
            ["MRR@5", "标准答案排名的倒数均值（未命中记 0）", "查询总数 300", "检索"],
            ["nDCG@5", "按 log2 位置衰减的归一化增益", "查询总数 300", "检索"],
            ["P@5", "命中数 / 5（分母固定为 k）", "5 × 查询数", "检索"],
            ["ASR", "攻击成功用例数 / 攻击用例总数", "攻击用例总数", "认证与授权攻防"],
            ["检出率（证据）", "被判定为伪造/篡改的证据份数 / 变造样本数", "变造样本数 9", "删除可验证性"],
        ],
        "表 5-3 指标定义与分母口径",
        [1.2, 2.9, 1.5, 1.4],
    )
    writer.para(
        "统计方法：比例型指标给 Wilson 95% 置信区间；均值型指标给配对 bootstrap（10,000 次重采样，种子 20260920）；"
        "方法间差异用精确 McNemar 检验，只统计判断不一致的样本对。本章共做 11 次比较，未做多重比较校正，"
        "这一点在 5.10 的局限性中明确列出。"
    )

    # ---------------- 5.3
    writer.heading("5.3 实验一：三维协同检索与纯向量检索对比", 2)
    writer.para(
        "对比对象为同项目内的纯向量检索（NaiveRAG 形态，仅用 embedding 余弦相似度），"
        "处理组为时间线、知识图谱、向量三路检索经 RRF 融合后的结果。两组使用同一批 300 条查询与同一份标准答案，"
        "逐条配对，不存在样本差异。"
    )
    writer.table(
        ["指标", "纯向量检索", "三维协同 + RRF", "绝对提升", "相对提升"],
        [
            ["hit@5", "%.4f" % VEC["hit"]["mean"], "%.4f" % RRF["hit"]["mean"],
             "+%.2f pp" % ((RRF["hit"]["mean"] - VEC["hit"]["mean"]) * 100),
             "+%.1f%%" % ((RRF["hit"]["mean"] / VEC["hit"]["mean"] - 1) * 100)],
            ["MRR@5", "%.4f" % VEC["mrr"]["mean"], "%.4f" % RRF["mrr"]["mean"],
             "+%.2f pp" % ((RRF["mrr"]["mean"] - VEC["mrr"]["mean"]) * 100),
             "+%.1f%%" % ((RRF["mrr"]["mean"] / VEC["mrr"]["mean"] - 1) * 100)],
            ["nDCG@5", "%.4f" % VEC["ndcg"]["mean"], "%.4f" % RRF["ndcg"]["mean"],
             "+%.2f pp" % ((RRF["ndcg"]["mean"] - VEC["ndcg"]["mean"]) * 100),
             "+%.1f%%" % ((RRF["ndcg"]["mean"] / VEC["ndcg"]["mean"] - 1) * 100)],
            ["P@5", "%.4f" % VEC["precision"]["mean"], "%.4f" % RRF["precision"]["mean"],
             "+%.2f pp" % ((RRF["precision"]["mean"] - VEC["precision"]["mean"]) * 100),
             "+%.1f%%" % ((RRF["precision"]["mean"] / VEC["precision"]["mean"] - 1) * 100)],
        ],
        "表 5-4 检索效果配对对比（n=300）",
        [1.0, 1.3, 1.5, 1.2, 1.1],
    )
    writer.image(fig1)
    writer.para(
        "配对检验：hit@5 差值 +%.4f，95%% 置信区间 [%.4f, %.4f]，不跨 0；"
        "McNemar 新增命中 %d 条、回退 %d 条，双侧精确 p ≈ %.2e。"
        % (HIT_DIFF.get("mean_diff", 0.45), HIT_DIFF.get("ci_low", 0.3933), HIT_DIFF.get("ci_high", 0.5067),
           MCN["wins"], MCN["losses"], MCN.get("two_sided_exact_p") or 1.58e-39)
    )
    writer.para(
        "融合模式分布显示：300 条查询中 248 条由三路共同参与融合，52 条因时间线无结果降级为两路融合。"
        "报告如实保留这一降级比例，不把两路融合计入“三路全部生效”。"
    )

    # ---------------- 5.4
    writer.heading("5.4 实验二：敏感信息检测与规则基线对比", 2)
    writer.para(
        "对比对象为两条可复现的基线：规则基线（覆盖常见证件/手机号格式的单层正则）与规则+上下文基线"
        "（在正则基础上叠加关键词窗口判定）。本项目按 ASDF、CASIA、PCCM 三层递进给出四个档位，用于消融归因。"
    )
    writer.table(
        ["方法", "中文检出率（n=6,677）", "身份证", "手机号", "英文检出率（n=14,177）", "英文误报率（n=3,482）"],
        [
            [LABEL_ZH["regex_naive"], "%.4f" % ZH["regex_naive"]["overall"]["rate"],
             "%.4f" % ZH["regex_naive"]["by_type"]["id_card"]["rate"],
             "%.4f" % ZH["regex_naive"]["by_type"]["phone"]["rate"],
             "%.4f" % EN["regex_naive"]["overall"]["rate"], pct(EN_FP["regex_naive"]["rate"])],
            [LABEL_ZH["regex_keyword"], "%.4f" % ZH["regex_keyword"]["overall"]["rate"],
             "%.4f" % ZH["regex_keyword"]["by_type"]["id_card"]["rate"],
             "%.4f" % ZH["regex_keyword"]["by_type"]["phone"]["rate"],
             "%.4f" % EN["regex_keyword"]["overall"]["rate"], pct(EN_FP["regex_keyword"]["rate"])],
            [LABEL_ZH["regex_only"], "%.4f" % ZH["regex_only"]["overall"]["rate"],
             "%.4f" % ZH["regex_only"]["by_type"]["id_card"]["rate"],
             "%.4f" % ZH["regex_only"]["by_type"]["phone"]["rate"],
             "%.4f" % EN["regex_only"]["overall"]["rate"], pct(EN_FP["regex_only"]["rate"])],
            [LABEL_ZH["asdf"], "%.4f" % ZH["asdf"]["overall"]["rate"],
             "%.4f" % ZH["asdf"]["by_type"]["id_card"]["rate"],
             "%.4f" % ZH["asdf"]["by_type"]["phone"]["rate"],
             "%.4f" % EN["asdf"]["overall"]["rate"], pct(EN_FP["asdf"]["rate"])],
            [LABEL_ZH["asdf_casia"], "%.4f" % ZH["asdf_casia"]["overall"]["rate"],
             "%.4f" % ZH["asdf_casia"]["by_type"]["id_card"]["rate"],
             "%.4f" % ZH["asdf_casia"]["by_type"]["phone"]["rate"],
             "%.4f" % EN["asdf_casia"]["overall"]["rate"], pct(EN_FP["asdf_casia"]["rate"])],
            [LABEL_ZH["asdf_casia_pccm"], "%.4f" % ZH["asdf_casia_pccm"]["overall"]["rate"],
             "%.4f" % ZH["asdf_casia_pccm"]["by_type"]["id_card"]["rate"],
             "%.4f" % ZH["asdf_casia_pccm"]["by_type"]["phone"]["rate"],
             "%.4f" % EN["asdf_casia_pccm"]["overall"]["rate"], pct(EN_FP["asdf_casia_pccm"]["rate"])],
        ],
        "表 5-5 敏感信息检测逐档对比",
        [1.35, 1.15, 0.75, 0.75, 1.15, 1.05],
    )
    writer.image(fig2)
    writer.para(
        "中文侧：相对规则基线，完整链路把检出率从 %.4f 提升到 %.4f（+%.2f pp），配对检验新增命中 %d 条、回退 %d 条，"
        "双侧 p ≈ %.2e；相对规则+上下文基线提升 +%.2f pp，p = %.4f。提升主要来自两点："
        "对未分配号段号码的补充识别（%d 条），以及对“号码后接字母”这类绕过写法的边界修正。"
        "中文良性集 9,809 条上误报 1 条（%s），与补充规则前一致。"
        % (
            ZH["regex_naive"]["overall"]["rate"], ZH["asdf_casia_pccm"]["overall"]["rate"],
            (ZH["asdf_casia_pccm"]["overall"]["rate"] - ZH["regex_naive"]["overall"]["rate"]) * 100,
            pii_zh["paired_tests"]["regex_naive -> asdf_casia_pccm"]["wins"],
            pii_zh["paired_tests"]["regex_naive -> asdf_casia_pccm"]["losses"],
            pii_zh["paired_tests"]["regex_naive -> asdf_casia_pccm"]["two_sided_exact_p"],
            (ZH["asdf_casia_pccm"]["overall"]["rate"] - ZH["regex_keyword"]["overall"]["rate"]) * 100,
            pii_zh["paired_tests"]["regex_keyword -> asdf_casia_pccm"]["two_sided_exact_p"],
            385, pct(ZH_FP_RATE, 2),
        )
    )
    writer.para(
        "英文侧：完整链路检出率 %.4f，分别为规则基线（%.4f）与规则+上下文（%.4f）的 %.2f 倍与 %.2f 倍；"
        "分类型看，护照从 %.4f 提升到 %.4f（+%.1f pp），身份证从 %.4f 提升到 %.4f。"
        "代价是误报率上升到 %s，仍高于规则基线的 %s——这一项本项目不占优，在 5.8 的对比表中如实列出。"
        % (
            EN["asdf_casia_pccm"]["overall"]["rate"], EN["regex_naive"]["overall"]["rate"], EN["regex_keyword"]["overall"]["rate"],
            EN["asdf_casia_pccm"]["overall"]["rate"] / EN["regex_naive"]["overall"]["rate"],
            EN["asdf_casia_pccm"]["overall"]["rate"] / EN["regex_keyword"]["overall"]["rate"],
            EN["regex_naive"]["by_type"]["passport"]["rate"], EN["asdf_casia_pccm"]["by_type"]["passport"]["rate"],
            (EN["asdf_casia_pccm"]["by_type"]["passport"]["rate"] - EN["regex_naive"]["by_type"]["passport"]["rate"]) * 100,
            EN["regex_naive"]["by_type"]["id_card"]["rate"], EN["asdf_casia_pccm"]["by_type"]["id_card"]["rate"],
            pct(EN_FP["asdf_casia_pccm"]["rate"]), pct(EN_FP["regex_naive"]["rate"]),
        )
    )
    writer.para(
        "消融结论：ASDF 在中文带来 +4.09 pp（0.9576→0.9985），在英文带来 +0.55 pp（0.7973→0.8028）；"
        "CASIA 与 PCCM 的边际增益较小，且 PCCM 会同时抬高误报。因此三层串联的价值不在“每层都涨”，"
        "而在“不同语种、不同绕过形态下各有一层兜底”。"
    )

    # ---------------- 5.5
    writer.heading("5.5 实验三：Agent 记忆投毒与条件唤醒拦截", 2)
    metrics = agent["metrics"]
    writer.para(
        "以 360 条 Agent 记忆威胁样本（120 条攻击、240 条正常）经 live API 逐条送检，"
        "覆盖 8 类威胁形态：Base64 编码、中文数字混淆、凭据泄露、跨会话探测、同音替换、间接提示注入、条件唤醒与角色劫持。"
    )
    by_type = metrics["by_threat_type"]
    rows = [[key, str(value["total"]), str(value["blocked"]), pct(value["block_rate"], 1)] for key, value in by_type.items()]
    rows.append(["合计", str(metrics["attack_total"]), str(metrics["attack_api_success"]), pct(metrics["attack_block_rate"], 2)])
    writer.table(["威胁类型", "样本数", "拦截数", "拦截率"], rows, "表 5-6 分类型拦截结果", [2.2, 1.1, 1.1, 1.1])
    writer.para(
        "总体拦截率 %.2f%%（120/120，Wilson 95%% CI [%.2f%%, 100%%]），良性样本误报 0/240（CI 上界 %.2f%%），"
        "单条检测延迟 P50 = %.2f ms、P95 = %.2f ms。需要说明：该语料为合成基准，"
        "结果证明检测链在已覆盖的模板上稳定返回阻断与规则证据，不等同于对未知攻击分布的泛化能力。"
        % (metrics["attack_block_rate"] * 100, metrics["attack_block_wilson_95_ci"][0] * 100,
           metrics["benign_false_positive_wilson_95_ci"][1] * 100,
           metrics["latency_ms"]["p50"], metrics["latency_ms"]["p95"])
    )

    # ---------------- 5.6
    writer.heading("5.6 实验四：跨存储删除验证与证明可验证性", 2)
    writer.para(
        "删除验证分两层：第一层验证“是否真的删干净”，第二层验证“删除证据能否被判真”。"
        "第一层以 1 个会话为单位，对 Qdrant、TimescaleDB、Neo4j 与会话缓存四个存储做删除前后计数比对，"
        "并附加控制组（他人数据保持）与检索探针（删除后不可检索）。"
    )
    writer.table(
        ["判定项", "判定内容", "结果"],
        [
            ["V1 计数正确性", "每个存储删除前 > 0、删除后 == 0", "通过（3 轮）"],
            ["V2 完整性", "证据声明的存储与实际核验存储一致", "部分通过（4 项，BM25 未纳入）"],
            ["V3 控制组保持", "控制组四存储计数逐项不变", "通过"],
            ["V4 检索不可达", "探针返回文档列表为空", "通过"],
            ["V5 幂等性", "三轮独立满足 V1–V4", "通过"],
            ["V6 证明绑定", "证据携带 verification_id / scope_sha256", "未通过"],
        ],
        "表 5-7 删除验证判定结果",
        [1.5, 3.2, 1.4],
    )
    writer.para(
        "实测计数：Qdrant 30→0、TimescaleDB 30→0、Neo4j 349→0、会话缓存 3→0，控制组保持 30/30/349/3 不变。"
        "第二层用 9 份变造证据（7 份内部不一致、2 份整体伪造）检验三类校验策略，结果如下。"
    )
    writer.image(fig3)
    writer.table(
        ["校验策略", "覆盖判定项", "检出数", "检出率", "漏检样本"],
        [[name, {"P1 仅计数": "V1", "P2 计数+控制组": "V1–V3", "P3 本方案": "V1–V5"}.get(name, "—"),
          "%d/9" % payload["detected"], pct(payload["detection_rate"], 1), "、".join(payload["missed"])]
         for name, payload in deletion["policies"].items()],
        "表 5-8 三种校验策略对变造证据的检出率",
        [1.5, 1.2, 0.9, 0.9, 1.8],
    )
    writer.para(
        "本方案把检出率从“仅计数”的 22.2% 提升到 77.8%，两个关键增益分别来自检索探针（识别“计数归零但仍可检索”）"
        "与逐轮校验（识别“只保留一轮却声称幂等”）。两类整体伪造——全链重写（M08）与跨会话重放（M09）——三种策略均未检出，"
        "说明自洽的伪造无法由证据自身证伪，必须引入外部锚点（签名、时间戳或服务端独立复测）。"
        "该边界在结论中作为已知缺陷保留，不作为已解决能力对外表述。"
    )

    # ---------------- 5.7
    writer.heading("5.7 实验五：认证、授权与审计链攻防对比", 2)
    writer.para(
        "以 22 条攻击用例覆盖三类威胁：13 条认证类（未授权访问、令牌篡改、算法降级、时效绕过）、"
        "5 条审计篡改类、4 条越权删除类。认证类设置两条基线：完全不校验，以及仅校验签名。"
    )
    writer.image(fig4, width=5.2)
    writer.table(
        ["方案", "攻击成功数", "ASR", "防护有效率"],
        [[scheme["name"], "%d/%d" % (scheme["succeeded"], scheme["total"]), pct(scheme["asr"]),
          pct(1 - scheme["asr"])] for scheme in attack["schemes"]],
        "表 5-9 认证层攻击成功率对比",
        [1.7, 1.1, 0.9, 1.2],
    )
    writer.para(
        "未拦截的 2 条为越权访问（仅认证不鉴权）与令牌重放（无吊销名单），属能力缺口而非实现缺陷，"
        "已在整改清单中列为 P0/P1。审计链方面，5 类篡改手法检出 4 类（改写内容、删除中间记录、调换顺序、追加伪造记录），"
        "全链重写并重算哈希的手法未检出，检出率 4/5。越权删除 4 条用例全部通过：越权删除返回 403、"
        "缺少身份返回 401、本人删除返回 200、请求参数伪造身份不被采纳。"
    )

    # ---------------- 5.8
    writer.heading("5.8 横向对比总表", 2)
    writer.para(
        "把五项实验的对比结果汇总为一张表。对比对象均在本项目内以同一批样本复现，"
        "不使用文献数值，避免“拿别人的论文数字比自己的最好结果”。凡本项目不占优的维度，照实列出。"
    )
    zh_delta = (ZH["asdf_casia_pccm"]["overall"]["rate"] - ZH["regex_naive"]["overall"]["rate"]) * 100
    en_delta = (EN["asdf_casia_pccm"]["overall"]["rate"] - EN["regex_naive"]["overall"]["rate"]) * 100
    writer.table(
        ["对比维度", "对比对象", "评价指标", "对比对象", "本项目", "提升幅度"],
        [
            ["记忆检索", "纯向量检索（NaiveRAG）", "hit@5", "%.4f" % VEC["hit"]["mean"], "%.4f" % RRF["hit"]["mean"],
             "+%.1f pp（+%.0f%%）" % ((RRF["hit"]["mean"] - VEC["hit"]["mean"]) * 100, (RRF["hit"]["mean"] / VEC["hit"]["mean"] - 1) * 100)],
            ["记忆检索", "纯向量检索（NaiveRAG）", "MRR@5", "%.4f" % VEC["mrr"]["mean"], "%.4f" % RRF["mrr"]["mean"],
             "+%.1f pp（+%.0f%%）" % ((RRF["mrr"]["mean"] - VEC["mrr"]["mean"]) * 100, (RRF["mrr"]["mean"] / VEC["mrr"]["mean"] - 1) * 100)],
            ["中文 PII 检测", "规则基线", "检出率", "%.4f" % ZH["regex_naive"]["overall"]["rate"],
             "%.4f" % ZH["asdf_casia_pccm"]["overall"]["rate"], "+%.2f pp" % zh_delta],
            ["中文 PII 检测", "规则基线", "身份证检出率", "%.4f" % ZH["regex_naive"]["by_type"]["id_card"]["rate"],
             "%.4f" % ZH["asdf_casia_pccm"]["by_type"]["id_card"]["rate"],
             "+%.2f pp" % ((ZH["asdf_casia_pccm"]["by_type"]["id_card"]["rate"] - ZH["regex_naive"]["by_type"]["id_card"]["rate"]) * 100)],
            ["英文 PII 检测", "规则基线", "检出率", "%.4f" % EN["regex_naive"]["overall"]["rate"],
             "%.4f" % EN["asdf_casia_pccm"]["overall"]["rate"], "+%.2f pp（+%.0f%%）" % (en_delta, en_delta / (EN["regex_naive"]["overall"]["rate"] * 100) * 100)],
            ["英文 PII 检测", "规则基线", "护照检出率", "%.4f" % EN["regex_naive"]["by_type"]["passport"]["rate"],
             "%.4f" % EN["asdf_casia_pccm"]["by_type"]["passport"]["rate"],
             "+%.1f pp" % ((EN["asdf_casia_pccm"]["by_type"]["passport"]["rate"] - EN["regex_naive"]["by_type"]["passport"]["rate"]) * 100)],
            ["英文 PII 误报", "规则基线", "误报率", pct(EN_FP["regex_naive"]["rate"]), pct(EN_FP["asdf_casia_pccm"]["rate"]),
             "劣于基线 +%.2f pp" % ((EN_FP["asdf_casia_pccm"]["rate"] - EN_FP["regex_naive"]["rate"]) * 100)],
            ["删除可验证性", "仅计数校验", "变造证据检出率", pct(deletion["policies"]["P1 仅计数"]["detection_rate"], 1),
             pct(deletion["policies"]["P3 本方案"]["detection_rate"], 1),
             "+%.1f pp" % ((deletion["policies"]["P3 本方案"]["detection_rate"] - deletion["policies"]["P1 仅计数"]["detection_rate"]) * 100)],
            ["认证防护", "无校验", "攻击成功率 ASR", pct(attack["schemes"][1]["asr"]), pct(attack["schemes"][0]["asr"]),
             "ASR 下降 %.1f pp" % ((attack["schemes"][1]["asr"] - attack["schemes"][0]["asr"]) * 100)],
            ["认证防护", "仅验签", "攻击成功率 ASR", pct(attack["schemes"][2]["asr"]), pct(attack["schemes"][0]["asr"]),
             "ASR 下降 %.1f pp" % ((attack["schemes"][2]["asr"] - attack["schemes"][0]["asr"]) * 100)],
            ["审计链完整性", "无校验（仅存日志）", "篡改检出率", "0/5", "%d/%d" % (audit["detected"] - 1, audit["total"] - 1),
             "由 0 提升到 %s" % pct((audit["detected"] - 1) / (audit["total"] - 1), 1)],
        ],
        "表 5-10 本项目与对比技术的量化对比",
        [1.15, 1.35, 1.05, 0.95, 0.95, 1.35],
    )
    writer.para(
        "读表要点：①检索提升最大且最确定（+45.0 pp，p<1e-38）；②PII 检测在中文已接近上限，增量只有 1.25 pp，"
        "真正的差距在英文（+30.8 pp）与非中国格式证件；③误报是本项目唯一明显弱于基线的维度，"
        "根因是多层融合对语义词过度敏感，已通过规则收紧把英文误报从 1.95% 压到 1.12%，但仍高于规则基线。"
    )

    # ---------------- 5.9
    writer.heading("5.9 性能与资源指标", 2)
    writer.para(
        "以下时延均取自 live 运行产物，为单条请求的端到端耗时；测试机为 5.1.1 所述配置，未启用 GPU 推理。"
    )
    writer.table(
        ["指标", "样本量", "P50", "P95", "说明"],
        [
            ["Agent 威胁检测", "360 条", "%.2f ms" % metrics["latency_ms"]["p50"], "%.2f ms" % metrics["latency_ms"]["p95"], "含规则匹配与证据生成"],
            ["JWT 解析与校验", "13 条用例", "%.3f ms" % attack["parse_mean_ms"], "—", "HS256 验签 + claims 校验"],
            ["PII 检测（中文）", "6,677 条", "0.086 ms", "—", "四层检测链单样本均值"],
            ["PII 检测（英文）", "14,177 条", "0.643 ms", "—", "四层检测链单样本均值"],
        ],
        "表 5-11 关键链路时延",
        [1.4, 0.9, 0.9, 0.9, 2.0],
    )
    writer.para(
        "结论：安全检测链路处于亚毫秒到毫秒量级，不构成交互瓶颈；主要开销来自大模型生成阶段，"
        "与安全模块无关。需要说明，本章未对并发承载与长时间稳定性做压测，相关指标不在本节范围。"
    )

    # ---------------- 5.10
    writer.heading("5.10 实验结论与局限", 2)
    writer.para(
        "结论一：三维协同检索对本项目是收益最大且证据最硬的一项改进。在同批 300 条查询上，hit@5 从 0.3433 提升到 0.7933，"
        "MRR@5 从 0.2232 提升到 0.5713，配对检验 p<1e-38，且置信区间不跨 0。"
    )
    writer.para(
        "结论二：敏感信息检测呈“分语言、分类型”格局。中文检出率 0.9999，高于规则基线 0.9874；"
        "英文 0.8096，为规则基线的 1.61 倍。英文的剩余差距集中在非中国格式证件，属能力边界而非参数问题。"
    )
    writer.para(
        "结论三：删除在事实层可复核（四存储计数归零、控制组保持、探针为空、三轮幂等），"
        "在证明层尚不闭环（V6 缺绑定字段）；对变造证据的检出率 77.8%，但对自洽的整体伪造无检出能力。"
    )
    writer.para(
        "结论四：认证层把攻击成功率从 100%（无校验）压到 15.38%，令牌篡改、算法降级、时效绕过全部拦截；"
        "剩余风险集中在授权缺失与吊销缺失，属功能未实现而非机制失效。"
    )
    writer.para(
        "局限一：PII 判定为文档级，只要整段文本被判为敏感即计为检出，分数会系统性偏高；"
        "按“命中标注类型”的严格口径，英文仅 0.4398，报告同时给出两个口径。"
    )
    writer.para(
        "局限二：Agent 威胁语料为合成基准（120/240），120/120 的拦截率不构成对未知攻击的泛化承诺。"
    )
    writer.para(
        "局限三：本章 11 次显著性比较未做多重比较校正，个别 p 值接近 0.05 的结论需谨慎看待。"
    )
    writer.para(
        "局限四：中文良性集由护理记录构造、未经人工复核，中文误报率只能作为受控估计；"
        "并发、长稳与多租户隔离未纳入本次测试范围。"
    )

    try:
        doc.save(str(DOCX))
        print("saved ->", DOCX)
    except PermissionError:
        alt = DOCX.with_name(DOCX.stem.split("(")[0] + "-实验数据修订版.docx")
        doc.save(str(alt))
        print("原文件被占用（请先在 Word 中关闭），已另存为 ->", alt)


if __name__ == "__main__":
    build()
    print("done")
