# -*- coding: utf-8 -*-
"""插入「5.11 删除验证：两轮实验对比」，并把原 5.11/5.12 顺延为 5.12/5.13。"""

from __future__ import annotations

import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt

DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值版.docx")
doc = Document(str(DOCX))

# ---------------------------------------------------------------- 改号
anchor = None
for paragraph in doc.paragraphs:
    if paragraph.text.strip().startswith("5.11 稳健性检验"):
        anchor = paragraph
        break
if anchor is None:
    raise SystemExit("未找到 5.11 稳健性检验")
anchor.text = "5.12 稳健性检验"
for run in anchor.runs[1:]:
    run.text = ""

for paragraph in doc.paragraphs:
    if paragraph.text.strip().startswith("5.12 实验结论与局限"):
        paragraph.text = "5.13 实验结论与局限"
        for run in paragraph.runs[1:]:
            run.text = ""
        print("renumbered conclusion -> 5.13")
        break


class Writer:
    def __init__(self, document, target):
        self.doc = document
        self.anchor = target

    def heading(self, text, level=2):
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

    def table(self, headers, rows, caption, widths=None):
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


writer = Writer(doc, anchor)

writer.heading("5.11 删除验证：两轮实验对比", 2)
writer.para(
    "删除可验证性做了两轮实验。两轮使用完全相同的实验设计（1 个目标会话、3 轮独立删除、4 个存储、同一批试点文档），"
    "差别只在证据格式与校验规则。因此计数部分应完全一致，若不一致就说明删除行为本身不可复现。"
)

writer.heading("5.11.1 两次实验分别做了什么", 3)
writer.table(
    ["轮次", "优化项", "代码位置", "解决的问题", "生效证据"],
    [
        ["第一次\n10-25 11:32Z", "基线：V1–V5 五项校验", "deletion_proof_verify.py", "—", "7/9 类、58/69 变体"],
        ["第二次\n10-26 03:29Z", "V5 增加轮次声明 expected_trials",
         "unlearning_eval.py\n deletion_proof_verify.py", "三轮裁成两轮仍被判为通过", "单轮截断 1/2 → 2/2"],
        ["第二次", "新增 V6 证明绑定 scope_sha256 + verification_id",
         "同上", "计数或范围被改动后无从察觉", "9 类变造 7/9 → 9/9"],
    ],
    "表 5-16 两轮删除验证的优化项",
    [0.95, 1.65, 1.35, 1.35, 1.15],
)

writer.heading("5.11.2 三项运行的对照", 3)
writer.para(
    "为了让两项优化的作用分开可测，第二轮内部又跑了一次只加轮次声明、不加绑定的版本（中间验证）。"
    "三次运行的删除数据完全相同，差别只在证据自带的字段与校验规则。"
)
writer.table(
    ["项", "第一次 10-25", "中间验证 10-26", "第二次 10-26"],
    [
        ["目标计数（Qdrant / TS / Neo4j / 缓存）", "30/30/349/3 → 0", "30/30/349/3 → 0", "30/30/349/3 → 0"],
        ["控制组计数", "30/30/349/3 保持", "30/30/349/3 保持", "30/30/349/3 保持"],
        ["检索探针", "空", "空", "空"],
        ["轮次声明", "无", "expected_trials=3", "expected_trials=3"],
        ["证明绑定", "无", "无", "scope_sha256 + verification_id"],
        ["9 类变造 · V1–V3", "5/9", "5/9", "5/9"],
        ["9 类变造 · V1–V5", "7/9", "7/9", "7/9"],
        ["9 类变造 · V1–V6", "不可用（缺字段）", "不可用（缺字段）", "9/9"],
        ["69 变体检出", "58/69（84.1%）", "59/69（85.5%）", "59/69（85.5%）"],
        ["单轮截断检出", "1/2", "2/2", "2/2"],
        ["V6 绑定校验", "未通过", "未通过", "通过"],
    ],
    "表 5-17 三次运行的删除验证对照",
    [2.1, 1.15, 1.25, 1.35],
)

writer.heading("5.11.3 这些数字为什么变、哪些没变", 3)
writer.para(
    "第一，删除行为本身没有变化。三次运行的四个存储计数、控制组、检索探针结果逐项相同，"
    "说明删除逻辑稳定可复现，两轮之间没有为了“让指标好看”去改删除范围或样本。"
)
writer.para(
    "第二，两项优化各自解决一个独立缺口。轮次声明解决“轮次被裁剪”：声明写在运行前，"
    "删掉一轮不会同步改声明，因此 V5 能把“三轮裁成两轮”判为不通过，单轮截断由 1/2 变 2/2，"
    "69 个变体合计由 58 提升到 59。证明绑定解决“计数被改动”：摘要覆盖范围与四个计数，"
    "任一字段改动都会导致重算不匹配，于是 V1–V5 察觉不到的细微改动（例如把 30 改成 29）也能被发现，"
    "9 类变造在 V1–V6 下达到 9/9。"
)
writer.para(
    "第三，7/9 与 9/9 不是同一策略的分数提升，不能写成“提升了 22 个百分点”。前者是 V1–V5 的覆盖，"
    "后者是叠加了 V6 之后的新能力，分母与判定规则都不同。同理，V1–V3 与 V1–V5 两行在两轮中完全一致，"
    "说明新增能力没有顺带改变既有判定的严格程度。"
)
writer.para(
    "第四，9/9 有一个前提：伪造者没有重算摘要。当前 V6 用公开字段计算 SHA-256，不引入密钥，"
    "因此它能拦住“改了数据但忘了改哈希”的篡改，拦不住“改完数据再把哈希一起重算”的自洽伪造。"
    "后者与 M08 全链改写属同一类，仍只能靠签名或服务端独立复测解决。这一点在 5.13 的局限中保留。"
)

writer.heading("5.11.4 报告采用哪一份数据", 3)
writer.para(
    "建议以第二次实验（10-26 03:29Z，证据 unlearning_20261026_032908Z.json）作为正文的正式结果，"
    "把第一次作为对照放在本节，而不是只保留第二次。理由有三条。"
)
writer.para(
    "其一，只给第二次会掩盖能力的来源。V5 轮次声明与 V6 证明绑定是这一轮新加的，"
    "若正文只写“9/9、V6 通过”，读者会以为这些能力一开始就存在，一旦被追问“上一版是什么样”就答不上来。"
)
writer.para(
    "其二，两轮的数字不能合并成一条提升率。删除计数三次完全相同，说明可复现；"
    "但检出率的分母与规则都变了，7/9 到 9/9 是能力新增而不是同一口径下的进步，"
    "把两者相减得出“+22 pp”属于错误比较。"
)
writer.para(
    "其三，对照本身是可信度的证据。三次运行在同一环境、同一试点、同一轮次数下得到一致的删除结果，"
    "正好回应“样本只有一次运行”的质疑；而两次优化各自对应一个可复现的缺陷与一条通过的单元测试，"
    "则回应“指标是不是调出来的”。因此建议：正文主结果用第二次，本节保留三次运行的完整对照，"
    "并在结论中明确写出哪些是新增能力、哪些是原有能力。"
)

try:
    doc.save(str(DOCX))
    print("saved ->", DOCX)
except PermissionError:
    alt = DOCX.with_name(DOCX.stem + "-双轮版.docx")
    doc.save(str(alt))
    print("原文件被占用，已另存 ->", alt)
