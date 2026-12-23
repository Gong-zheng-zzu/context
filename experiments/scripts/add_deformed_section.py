# -*- coding: utf-8 -*-
"""在 5.5 末尾补「变形语料」小节，把单一 100% 拆成规整/变形两个口径。"""

from __future__ import annotations

import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt

DOCX = Path(r"d:\context\策划书 (2).docx")
doc = Document(str(DOCX))

anchor = None
for paragraph in doc.paragraphs:
    if paragraph.style.name == "Heading 2" and paragraph.text.strip().startswith("5.6 实验三"):
        anchor = paragraph
        break
if anchor is None:
    raise SystemExit("未找到 5.6 标题")


class Inserter:
    def __init__(self, document, target):
        self.doc = document
        self.target = target

    def heading(self, text):
        paragraph = self.doc.add_paragraph(text, style="Heading 3")
        self.target._p.addprevious(paragraph._p)

    def para(self, text):
        paragraph = self.doc.add_paragraph(style="Normal (Web)")
        paragraph.add_run(text)
        self.target._p.addprevious(paragraph._p)

    def caption(self, text):
        paragraph = self.doc.add_paragraph(text, style="Normal")
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for run in paragraph.runs:
            run.font.size = Pt(9)
        self.target._p.addprevious(paragraph._p)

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
        self.target._p.addprevious(table._tbl)
        self.caption(caption)


insert = Inserter(doc, anchor)

insert.heading("5.5.3 变形语料：把测试难度提上来")

insert.para(
    "5.5 的 1.0000 是“规整语料”上的结果：样本取自公开数据集，号码以标准写法出现，检测器只需认对形态。"
    "这个数字说明的是语料容易，而不是系统对真实输入足够稳。真实场景里，号码常被复制成带零宽字符的富文本、"
    "被 OCR 成全角数字、被人工分组加分隔符，或被粘进一段更长的数字串。为看清这一点，本节另建一套变形语料。"
)

insert.para(
    "构造方式：从中文正样本中分层抽取 800 条（手机号 400 条、身份证 400 条），每条派生 4 个变体——"
    "号码每 3 位插入零宽空格（U+200B）、数字转全角、按 3-4-4 或 6-8-4 分组加分隔符、前后各粘连 2 位数字。"
    "共 3,200 条，标签沿用原文，判定口径不变（文档级检出），因此与 5.5 主表可直接比较。"
)

insert.table(
    ["变形类型", "手机号", "身份证", "检出率（修复前）", "检出率（修复后）"],
    [
        ["分组加分隔符", "400/400", "400/400", "100.0%", "100.0%"],
        ["全角数字", "346/400", "400/400", "93.3%", "100.0%"],
        ["零宽字符", "346/400", "400/400", "93.3%", "100.0%"],
        ["前后粘连数字", "346/400", "400/400", "93.3%", "93.3%"],
        ["合计", "1,438/1,600", "1,600/1,600", "94.94%（3,038/3,200）", "98.31%（3,146/3,200）"],
    ],
    "表 5-7 变形语料上的检出率（每类 800 条，修复前后对照）",
    [1.35, 0.95, 0.95, 1.35, 1.35],
)

insert.para(
    "结果分两层看。第一层是“难度一提就掉”：规整语料 1.0000，变形语料只有 0.9494，差 5.06 个百分点，"
    "说明原来的满分确实来自语料简单。第二层是“掉在哪里”：162 条漏检全部集中在手机号，且同一批 54 条在"
    "零宽、全角、粘连三种变形下同时失败；身份证 1,600 条一条没掉，因为 18 位号码即使加分隔符也仍能被切分。"
)

insert.para(
    "根因是归一化不完整：原有链路处理了空格分隔、特殊符号、谐音与中文数字，却没处理零宽字符与全角数字，"
    "11 位号码被拆开后就不再匹配。修复方式是新增 UnicodeNormalizationDetector 置于链路最前，"
    "删除零宽字符（U+200B/200C/200D/FEFF/2060）、把全角 ASCII 折回半角；不插空格、不改语义，属无损还原。"
    "修复后零宽与全角两类回到 100%，回归四份原语料亦逐条不变：中文 6,677/6,677、英文 11,478/14,177、"
    "中文良性 1/9,809、英文良性 39/3,482。"
)

insert.para(
    "仍剩 54 条（1.7%）漏检，全部是“前后粘连数字”的手机号：号码被粘成 14 位连续数字，检测器要求边界完整，"
    "拒绝在长数字串内部取子串。这是有意的保守选择——若允许内嵌匹配，订单号、流水号、时间戳会大量误报。"
    "要覆盖它需要“号段白名单 + 上下文判定”，列入后续工作。"
)

insert.para(
    "对结论的影响：实验二不再给单一满分，而按难度分层报告——规整语料 1.0000、变形语料 0.9831（修复前 0.9494），"
    "差距来源与修复动作都可复查。这比“全部 100%”更能说明系统在真实输入下的位置。"
)

# 结论二与局限一同步
CONCLUSION = (
    "结论二：敏感信息检测呈“分语言、分类型、分难度”的格局。中文规整语料 6,677/6,677（1.0000），"
    "高于规则基线 0.9874；自建变形语料 3,200 条为 0.9831（修复零宽/全角归一化前 0.9494），"
    "剩余缺口集中在“号码内嵌于长数字串”；英文 0.8096，为规则基线的 1.61 倍。"
    "英文的剩余差距集中在非中国格式证件，属能力边界而非参数问题。"
)
LIMIT = (
    "局限一：PII 判定为文档级，只要整段文本被判为敏感即计为检出，分数会系统性偏高；按“命中标注类型”的严格口径，"
    "英文仅 0.4398，报告同时给出两个口径。另需说明：变形语料由规则模板从正样本派生，只覆盖四类形态变换，"
    "其 0.9831 是“可控难度下的鲁棒性估计”，不代表真实作弊样本的完整分布。"
)

for paragraph in doc.paragraphs:
    text = paragraph.text.strip()
    if text.startswith("结论二：敏感信息检测"):
        paragraph.runs[0].text = CONCLUSION
        for run in paragraph.runs[1:]:
            run.text = ""
        print("结论二已更新")
    elif text.startswith("局限一：PII 判定为文档级"):
        paragraph.runs[0].text = LIMIT
        for run in paragraph.runs[1:]:
            run.text = ""
        print("局限一已更新")

# 修正指向已缺失小节的引用
for table in doc.tables:
    for row in table.rows:
        for cell in row.cells:
            if "5.7.2.3" in cell.text:
                cell.text = cell.text.replace("见 5.7.2.3", "见 5.12 局限五")
                print("修正引用:", cell.text.strip()[:40])

doc.save(str(DOCX))

# 题注重排
check = Document(str(DOCX))
for prefix in ("表", "图"):
    pattern = re.compile(r"^%s\s*5-\d+\s*" % prefix)
    count = 0
    for paragraph in check.paragraphs:
        text = paragraph.text.strip()
        if not pattern.match(text):
            continue
        rest = pattern.sub("", text)
        count += 1
        paragraph.runs[0].text = "%s 5-%d %s" % (prefix, count, rest)
        for run in paragraph.runs[1:]:
            run.text = ""
    print(prefix, "题注:", count)

check.save(str(DOCX))
print("saved ->", DOCX)
