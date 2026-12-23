# -*- coding: utf-8 -*-
"""修正迁移后残留的位置性措辞。"""

import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值-多模态-收敛版.docx")
doc = Document(str(DOCX))

REPLACE = {
    "前十二节只覆盖文本。":
        "5.4 与 5.4.1 只覆盖文本。",
    "多模态（图像、语音）此前只有实现、没有评测，本节补齐。":
        "图像与语音此前只有实现、没有评测，本节补齐。",
}

changed = 0
for paragraph in doc.paragraphs:
    text = paragraph.text
    updated = text
    for old, new in REPLACE.items():
        if old in updated:
            updated = updated.replace(old, new)
    if updated != text:
        paragraph.runs[0].text = updated
        for run in paragraph.runs[1:]:
            run.text = ""
        changed += 1
        print("改写:", updated.strip()[:60])

# 扫描残留的旧节号引用
stale = []
for paragraph in doc.paragraphs:
    text = paragraph.text.strip()
    if text.startswith("5.4.2") or text.startswith("5.13 实验结论"):
        continue
    for match in re.finditer(r"5\.1[34](\.\d)?", text):
        stale.append((match.group(0), text[:70]))
print("残留旧节号引用:", len(stale))
for item in stale[:5]:
    print("  ", item)

doc.save(str(DOCX))
print("改写段落:", changed)
