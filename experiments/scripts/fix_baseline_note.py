# -*- coding: utf-8 -*-
"""补充基线表的同口径说明。"""

import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

DOCX = Path(r"d:\context\策划书-实验数据修订版-终版.docx")
doc = Document(str(DOCX))

OLD_TAIL = "是在“遮得住”与“还能用”之间的折中。"
NEW_TAIL = (
    "是在“遮得住”与“还能用”之间的折中。表中“非敏感区保持”一行按真值区之外计算，"
    "与两条基线同口径；若扣除掩码的设计扩边带，本项目为 98.7%。"
)

changed = 0
for paragraph in doc.paragraphs:
    text = paragraph.text
    if OLD_TAIL in text and "对照说明" in text:
        paragraph.runs[0].text = text.replace(OLD_TAIL, NEW_TAIL)
        for run in paragraph.runs[1:]:
            run.text = ""
        changed += 1

doc.save(str(DOCX))
print("补充说明段落:", changed)
