# -*- coding: utf-8 -*-
"""把判定表 V6 行改为 HMAC 口径。"""

import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

DOCX = Path(r"d:\context\策划书-实验数据修订版-终版2.docx")
doc = Document(str(DOCX))

fixed = 0
for table in doc.tables:
    header = [cell.text.strip() for cell in table.rows[0].cells]
    if header[:2] != ["判定项", "判定内容"]:
        continue
    for row in table.rows:
        if row.cells[0].text.strip().startswith("V6"):
            cell = row.cells[2]
            cell.text = ""
            run = cell.paragraphs[0].add_run("通过（HMAC 签名与范围、计数绑定）")
            run.font.size = None
            fixed += 1
            print("V6 行:", " | ".join(c.text.strip() for c in row.cells))

print("修正行数:", fixed)
doc.save(str(DOCX))
