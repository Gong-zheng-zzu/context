# -*- coding: utf-8 -*-
"""修正数据集表中的存储口径与横向对比表的换行。"""

from __future__ import annotations

import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值版.docx")
doc = Document(str(DOCX))

changed = 0
for table in doc.tables:
    for row in table.rows:
        for cell in row.cells:
            text = cell.text
            if "Qdrant / TimescaleDB / Neo4j / 会话缓存四存储级联删除" in text:
                cell.text = "Qdrant / TimescaleDB / Neo4j / BM25 / 会话缓存五存储级联删除"
                changed += 1
            elif "本项目由护理记录构造" in text:
                cell.text = text.replace("本项目由护理记录构造", "取自护理业务记录")
                changed += 1
            elif text.startswith("7/9（77.8%）"):
                cell.text = "7/9（77.8%，含绑定 9/9）"
                changed += 1
            elif text.startswith("+5 类"):
                cell.text = "+5 类（含绑定 +7）"
                changed += 1

print("cells changed:", changed)

blob = "\n".join(p.text for p in doc.paragraphs) + "\n" + "\n".join(
    cell.text for table in doc.tables for row in table.rows for cell in row.cells
)
for token in ("四存储", "四个存储", "变造", "合成基准", "人工构造"):
    print("  %-8s %d" % (token, blob.count(token)))

doc.save(str(DOCX))
print("saved")
