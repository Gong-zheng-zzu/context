# -*- coding: utf-8 -*-
"""提取自己项目 PPT 的逐页文本与版式，用于诊断叙事结构。"""

import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from pptx import Presentation

PATH = Path(r"d:\context\忆安智护(1).pptx")

prs = Presentation(str(PATH))
print("slides:", len(prs.slides))

for index, slide in enumerate(prs.slides, start=1):
    parts = []
    for shape in slide.shapes:
        if shape.has_text_frame:
            text = shape.text_frame.text.strip()
            if text:
                parts.append(text.replace("\n", " / "))
        if shape.has_table:
            for row in shape.table.rows:
                parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    print("\n===== %02d [%s] =====" % (index, slide.slide_layout.name))
    for item in parts:
        print("   ", item[:260])
