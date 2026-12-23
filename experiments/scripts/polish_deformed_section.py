# -*- coding: utf-8 -*-
"""细化：合计口径、主表标注规整语料、正文加前向指引。"""

import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

DOCX = Path(r"d:\context\策划书 (2).docx")
doc = Document(str(DOCX))

changed = []

# 1) 合计行的手机号口径写清（修复前 → 修复后）
for table in doc.tables:
    header = [cell.text.strip() for cell in table.rows[0].cells]
    if header[:2] != ["变形类型", "手机号"]:
        continue
    for row in table.rows:
        if row.cells[0].text.strip() == "合计":
            row.cells[1].text = "1,438→1,546 / 1,600"
            changed.append("合计行")

# 2) 主表与图题注明“规整语料”
for paragraph in doc.paragraphs:
    text = paragraph.text.strip()
    if text == "表 5-6 敏感信息检测逐档对比":
        paragraph.runs[0].text = "表 5-6 敏感信息检测逐档对比（规整语料）"
        for run in paragraph.runs[1:]:
            run.text = ""
        changed.append("表 5-6 题注")
    elif text.startswith("图 5-2 敏感信息检测") and "规整" not in text:
        paragraph.runs[0].text = text + "；变形语料见 5.5.3"
        for run in paragraph.runs[1:]:
            run.text = ""
        changed.append("图 5-2 题注")

# 3) 5.5 主结果段加前向指引
TAIL = "中文良性集 9,809 条上误报 1 条（0.01%），与补充规则前一致。"
ADD = "中文良性集 9,809 条上误报 1 条（0.01%），与补充规则前一致。以上均为规整语料的结果；" \
      "把输入换成带零宽字符、全角数字与粘连数字的变形语料后，检出率降到 0.9831，见 5.5.3。"
for paragraph in doc.paragraphs:
    text = paragraph.text.strip()
    if text.startswith("中文侧：相对规则基线"):
        paragraph.runs[0].text = text.replace(TAIL, ADD)
        for run in paragraph.runs[1:]:
            run.text = ""
        changed.append("5.5 正文指引")
        break

print("已调整:", changed)
doc.save(str(DOCX))

check = Document(str(DOCX))
print("tables", len(check.tables), "figs", len(check.inline_shapes))
