# -*- coding: utf-8 -*-
"""在数据集清单中补 D9：中文变形语料。"""

import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document
from docx.shared import Pt

DOCX = Path(r"d:\context\策划书 (2).docx")
doc = Document(str(DOCX))

target = None
for table in doc.tables:
    header = [cell.text.strip() for cell in table.rows[0].cells]
    if header[:2] == ["编号", "数据集"]:
        target = table
        break
if target is None:
    raise SystemExit("未找到数据集表")

if any(row.cells[0].text.strip() == "D9" for row in target.rows):
    print("D9 已存在")
else:
    row = target.add_row()
    values = [
        "D9",
        "中文变形语料（自建）",
        "3,200 条（4 类变形 × 800）",
        "由 D1 分层派生：零宽字符、全角数字、分组分隔符、前后粘连数字；用于难度分层评测",
        "C（受控派生，模板生成）",
    ]
    for index, value in enumerate(values):
        cell = row.cells[index]
        cell.text = ""
        run = cell.paragraphs[0].add_run(value)
        run.font.size = Pt(9)
    print("已补 D9")

doc.save(str(DOCX))
print("saved")
