# -*- coding: utf-8 -*-
"""在策划书第五章末尾补一节「关键阈值与配置」，并把原结论节改为 5.11。"""

import sys
import io

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt

PATH = r"d:\context\策划书-实验数据修订版.docx"

ROWS = [
    ["CASIA 上下文窗口", "64 字节（约 21 个汉字）", "AnalyzeContext", "关键词必须落在号码前后 64 字节内才算上下文证据"],
    ["CASIA 权重函数", "1/(1+e^(−Σw))", "AnalyzeContext", "无关键词时 Σw=0 → 0.5；单个 +1.0 正向词 → 0.73；单个 −1.2 负向词 → 0.23"],
    ["CASIA 正向词权重", "0.6～1.0（身份证 1.0、证件号 0.9、实名 0.6…）", "id_card / phone 词表", "提升真实身份语境下的置信度"],
    ["CASIA 负向词权重", "−1.2（订单号、快递单号、编号、工号、学号、验证码、QQ…）", "同上", "单个负向词即可把 base=1.0 压到 0.23，低于保留线 0.3"],
    ["CASIA 保底比例", "0.7 × 基础置信度", "applyCASIA（确证层）", "上下文无净负向证据时最多衰减 30%，正则命中因此几乎不会被过滤"],
    ["条目保留线", "0.3", "applyCASIA", "低于 0.3 才丢弃；实测中文丢弃 1 条 / 10,925 条，英文 0 条 / 25,887 条"],
    ["推断层保留线", "0.30（可由 PII_INFERRED_MIN_CONFIDENCE 调整）", "applyCASIA（推断层）", "提到 0.40 可把英文误报从 1.98% 压到 0.89%，但损失 193 条文档级命中"],
    ["PCCM 层权重", "正则 0.70 / 词典 0.10 / 上下文 0.15 / LLM 0.05", "ProgressiveConfidenceModel", "只对置信度 > 0 的层做加权归一，权重不必和为 1"],
    ["PCCM 层激活阈", "0.3", "同上", "该层置信度 > 0.3 才计入层数 n，低于 0.3 的层不参与协同增强"],
    ["PCCM 协同增强", "0.05 / 每多一层", "同上", "n=2 → ×1.05，n=3 → ×1.10，最终截断到 [0,1]"],
    ["宽松手机号置信度", "0.88（邻近有语境词）/ 0.80（无语境词）", "detectLoosePhone", "决定经 CASIA 衰减后是否仍在 0.3 之上"],
    ["手机号语境窗", "前后各 24 字节", "loosePhoneConfidence", "判定 0.88 还是 0.80"],
    ["数字边界规则", "候选前后字符均不得为 0–9", "digitBoundary", "防止从 13 位以上数字串中截取 11 位误判为手机号"],
]

doc = Document(PATH)

anchor = None
for paragraph in doc.paragraphs:
    if paragraph.text.strip().startswith("5.10 实验结论与局限"):
        anchor = paragraph
        break
if anchor is None:
    raise SystemExit("未找到 5.10 实验结论与局限")

anchor.text = "5.11 实验结论与局限"
for run in anchor.runs[1:]:
    run.text = ""

heading = doc.add_paragraph("5.10 关键阈值与配置", style="Heading 2")
anchor._p.addprevious(heading._p)

intro = doc.add_paragraph(style="Normal (Web)")
intro.add_run(
    "5.3–5.9 的每一项结论都由下列阈值决定，因此单独列出，取值与代码常量一一对应，便于复核与复现。"
    "表中“基础置信度”指正则或词典层给出的原始置信度，CASIA 只在其上做上下文加权。"
)
anchor._p.addprevious(intro._p)

table = doc.add_table(rows=1 + len(ROWS), cols=4)
table.style = "Table Grid"
table.alignment = WD_TABLE_ALIGNMENT.CENTER
for col, header in enumerate(["参数", "取值", "生效位置", "对指标的影响"]):
    cell = table.cell(0, col)
    cell.text = ""
    run = cell.paragraphs[0].add_run(header)
    run.bold = True
    run.font.size = Pt(9)
    cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
for row_index, values in enumerate(ROWS, start=1):
    for col, value in enumerate(values):
        cell = table.cell(row_index, col)
        cell.text = ""
        run = cell.paragraphs[0].add_run(value)
        run.font.size = Pt(9)
for row in table.rows:
    for col, width in enumerate([1.15, 1.85, 1.15, 1.6]):
        row.cells[col].width = Inches(width)
anchor._p.addprevious(table._tbl)

caption = doc.add_paragraph("表 5-12 关键阈值与配置取值", style="Normal")
caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
for run in caption.runs:
    run.font.size = Pt(9)
anchor._p.addprevious(caption._p)

body = doc.add_paragraph(style="Normal (Web)")
body.add_run(
    "阈值链路可从一个实例看清：中文唯一漏检样本「让他打14705614653」中，号码基础置信度约 0.95，"
    "窗口内的乱码串「IQQN0O」包含大写「QQ」，命中 phone 类负向词（权重 −1.2），"
    "sigmoid(−1.2)=0.23，调整后 0.95×0.23≈0.22 < 0.3，因此被判为非敏感。"
    "这说明保底机制只在“没有净负向证据”时生效，一旦命中负向词即不再保底——"
    "也暴露了子串匹配的弱点：QQ 出现在无关字符串里同样会触发负向权重。"
)
anchor._p.addprevious(body._p)

try:
    doc.save(PATH)
    print("inserted 5.10, renumbered old 5.10 -> 5.11")
except PermissionError:
    alt = PATH.replace(".docx", "-含阈值版.docx")
    doc.save(alt)
    print("原文件被占用，已另存 ->", alt)
