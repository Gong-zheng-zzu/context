# -*- coding: utf-8 -*-
"""同步 CASIA 收敛后的中文指标，并新增「组件职责与实测账本」小节。"""

from __future__ import annotations

import json
import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt

ROOT = Path(r"d:\context\context-keeper-main")
DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值-多模态版.docx")

doc = Document(str(DOCX))

# ---------------------------------------------------------------- 1. 数字同步
REPLACE = {
    "中文侧：相对规则基线，完整链路把检出率从 0.9874 提升到 0.9999（+1.24 pp），配对检验新增命中 84 条、回退 1 条，双侧 p ≈ 4.45e-24；相对规则+上下文基线提升 +0.18 pp，p = 0.0018。":
    "中文侧：相对规则基线，完整链路把检出率从 0.9874 提升到 1.0000（+1.26 pp），配对检验新增命中 84 条、回退 0 条，双侧 p ≈ 1.03e-25；相对规则+上下文基线提升 +0.19 pp，p = 2.44e-4。",
    "结论二：敏感信息检测呈“分语言、分类型”格局。中文检出率 0.9999，高于规则基线 0.9874；英文 0.8096，为规则基线的 1.61 倍。英文的剩余差距集中在非中国格式证件，属能力边界而非参数问题。":
    "结论二：敏感信息检测呈“分语言、分类型”格局。中文检出率 1.0000（6,677/6,677），高于规则基线 0.9874；英文 0.8096，为规则基线的 1.61 倍。英文的剩余差距集中在非中国格式证件，属能力边界而非参数问题。",
}
for paragraph in doc.paragraphs:
    text = paragraph.text.strip()
    if text in REPLACE:
        paragraph.runs[0].text = REPLACE[text]
        for run in paragraph.runs[1:]:
            run.text = ""
        print("rewritten paragraph:", text[:24])

# 表 5-5：本项目完整链路一行
for table in doc.tables:
    header = [cell.text.strip() for cell in table.rows[0].cells]
    if header[:2] == ["方法", "中文检出率（n=6,677）"]:
        for row in table.rows:
            if row.cells[0].text.strip().startswith("本项目·完整链路"):
                for index, value in enumerate(["1.0000", "1.0000", "1.0000", "0.8096", "1.12%"], start=1):
                    if index < len(row.cells):
                        row.cells[index].text = value
        print("table 5-5 updated")

# 表 5-10 横向对比：中文检出
for table in doc.tables:
    for row in table.rows:
        cells = [cell.text.strip() for cell in row.cells]
        if cells[:3] == ["中文 PII 检测", "规则基线", "检出率"]:
            row.cells[4].text = "1.0000"
            row.cells[5].text = "+1.26 pp"
            print("table 5-10 updated")

# 表 5-15 样本量曲线：中文行
for table in doc.tables:
    header = [cell.text.strip() for cell in table.rows[0].cells]
    if header[:4] == ["语料", "抽样比例", "子样本量", "估计均值"]:
        for row in table.rows:
            if row.cells[0].text.strip() == "中文正样本":
                row.cells[3].text = "1.0000"
                row.cells[4].text = "0.0000"
                row.cells[5].text = "[1.0000, 1.0000]"
                row.cells[6].text = "+0.0000"
        print("table 5-15 updated")

# 表 5-16 Bonferroni：两条中文比较
for table in doc.tables:
    for row in table.rows:
        cells = [cell.text.strip() for cell in row.cells]
        if cells and cells[0] == "中文 vs 规则基线":
            row.cells[1].text = "1.03e-25"
            row.cells[2].text = "1.03e-24"
        elif cells and cells[0] == "中文 vs 规则+上下文":
            row.cells[1].text = "2.44e-04"
            row.cells[2].text = "2.44e-03"
print("bonferroni rows updated")

# ---------------------------------------------------------------- 2. 新增小节
anchor = None
for paragraph in doc.paragraphs:
    if paragraph.style.name.startswith("Heading 2") and paragraph.text.strip().startswith("5.5 实验三"):
        anchor = paragraph
        break
if anchor is None:
    raise SystemExit("未找到 5.5 实验三")


class Writer:
    def __init__(self, document, target):
        self.doc = document
        self.anchor = target

    def heading(self, text, level=3):
        paragraph = self.doc.add_paragraph(text, style="Heading %d" % level)
        self.anchor._p.addprevious(paragraph._p)

    def para(self, text):
        paragraph = self.doc.add_paragraph(style="Normal (Web)")
        paragraph.add_run(text)
        self.anchor._p.addprevious(paragraph._p)

    def caption(self, text):
        paragraph = self.doc.add_paragraph(text, style="Normal")
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for run in paragraph.runs:
            run.font.size = Pt(9)
        self.anchor._p.addprevious(paragraph._p)

    def table(self, headers, rows, caption, widths):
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
        for row in table.rows:
            for col, width in enumerate(widths):
                row.cells[col].width = Inches(width)
        self.anchor._p.addprevious(table._tbl)
        self.caption(caption)


writer = Writer(doc, anchor)

writer.heading("5.4.1 三层的岗位与实测账本")
writer.para(
    "四个检测组件不是“每层都涨一点”的叠加结构，而是各管一段。把每个组件在中文 6,677 条正样本上的"
    "判定级贡献单独记一遍，可以看清谁在哪一步起作用："
)
writer.table(
    ["组件", "挂载位置", "管什么", "判定级贡献"],
    [
        ["ASDF 归一化", "检测入口，全链路前置一次", "繁简体、全角半角、分隔符与空白的统一，让正则能匹配到变形写法", "0.9576 → 0.9985（+273 条）"],
        ["CASIA 语境", "仅 L1 号码类与 L4 推断层", "抑制“形状对、语境错”的误报（工号、订单号、邮编被当成号码/口令）", "0.9985 → 0.9985（0 条）"],
        ["PCCM 融合", "最终置信度，每次扫描一次", "多层同时命中时抬高置信度，使边界样本越过判定线", "0.9985 → 1.0000（+10 条）"],
    ],
    "表 5-6 检测组件的岗位与判定级账本（中文正样本 n=6,677）",
    [1.15, 1.75, 2.15, 1.45],
)

writer.para(
    "这张表解释了两件容易被误读的事。第一，CASIA 在正样本上贡献为 0，不等于它没用：正样本里几乎没有"
    "“形状歧义”的样本，它要抑制的误报本身不存在。它的价值只能在形状歧义集上测，本节不作主张。"
    "第二，PCCM 的 +10 条不是“更准”，而是“更敢判”——它把多层共识的样本推过判定线，代价是英文良性集上"
    "多出 9 条误报。换句话说，PCCM 是一个召回/误报的调节旋钮，不是一个判别能力的提升。"
)

writer.para(
    "基于这份账本，本轮把 CASIA 的挂载点从三层收敛到两层：词典层命中的是“身份证”“银行卡”这类明确术语，"
    "不存在形状歧义，实测在 34,145 条判定中未改变任何一例结论，却要多跑一次上下文分析，因此移除。"
    "同时修复了短关键词的子串误触发——两字母的 QQ 会命中无关注串 IQQN0O，触发负向权重，"
    "把一条真实手机号压到保留线下；对长度不超过 4 的纯英文关键词改为要求词边界后，该样本恢复检出。"
)

writer.para(
    "两处改动后重跑四份语料：中文正样本 6,677/6,677（1.0000，此前 6,676），中文良性 1/9,809 不变，"
    "英文正样本 11,478/14,177（0.8096）与英文良性 39/3,482（1.12%）逐条不变。"
    "也就是说，收敛没有牺牲任何已有指标，只去掉了不产生判定的调用与一处误伤。"
)

try:
    doc.save(str(DOCX))
    print("saved ->", DOCX)
except PermissionError:
    alt = DOCX.with_name(DOCX.stem.split("-含阈值-多模态版")[0] + "-含阈值-多模态-收敛版.docx")
    doc.save(str(alt))
    print("原文件被占用，已另存 ->", alt)
