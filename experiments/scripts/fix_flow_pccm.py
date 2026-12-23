# -*- coding: utf-8 -*-
"""把系统流程中的 PCCM 明确标注为 PCCM-C。"""

import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值-多模态-收敛版.docx")
doc = Document(str(DOCX))

pairs = [
    ("PCCM逻辑重组与生成", "PCCM-C（因果证据融合）逻辑重组与生成"),
    ("送入 PCCM", "送入 PCCM-C（因果证据融合）"),
    ("送入PCCM", "送入 PCCM-C（因果证据融合）"),
]

changed = 0
for paragraph in doc.paragraphs:
    text = paragraph.text
    updated = text
    for old, new in pairs:
        if old in updated:
            updated = updated.replace(old, new)
    if updated != text:
        paragraph.runs[0].text = updated
        for run in paragraph.runs[1:]:
            run.text = ""
        changed += 1
        print("改写:", updated.strip()[:70])

print("改写段落数:", changed)
doc.save(str(DOCX))

check = Document(str(DOCX))
print("PCCM-C 段落:", sum(1 for p in check.paragraphs if "PCCM-C" in p.text))
