# -*- coding: utf-8 -*-
"""在 5.6 策略表补一行 P4，并把横向对比总表的删除行改为类数口径。"""

from __future__ import annotations

import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt

DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值版.docx")
doc = Document(str(DOCX))

# 1) 5.6 策略表补 P4 行
for table in doc.tables:
    header = [cell.text.strip() for cell in table.rows[0].cells]
    if header[:3] == ["策略", "校验内容", "9 份变造证据检出"] or (header and header[0] == "策略"):
        names = [row.cells[0].text.strip() for row in table.rows]
        if any(name.startswith("P3") for name in names) and not any(name.startswith("P4") for name in names):
            row = table.add_row()
            values = ["P4 本方案+绑定", "V1–V6", "9/9", "100.0%", "无（自洽伪造另行说明）"]
            for index, value in enumerate(values):
                cell = row.cells[index]
                cell.text = ""
                run = cell.paragraphs[0].add_run(value)
                run.font.size = Pt(9)
                if index >= 2:
                    cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
            print("P4 row appended to strategy table")
            break

# 2) 横向对比总表：删除行改为类数口径
for table in doc.tables:
    for row in table.rows:
        cells = [cell.text.strip() for cell in row.cells]
        if cells and cells[0] == "删除可验证性" and len(cells) == 6:
            row.cells[3].text = "2/9（22.2%）"
            row.cells[4].text = "7/9（77.8%）\n含绑定 9/9"
            row.cells[5].text = "+5 类\n（含绑定 +7）"
            for index in (3, 4, 5):
                row.cells[index].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
            print("summary row updated:", cells[0])
            break

doc.save(str(DOCX))
print("saved")
