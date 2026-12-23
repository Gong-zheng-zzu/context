# -*- coding: utf-8 -*-
"""提取 PPTX 全部文本，按页输出。"""

import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from pptx import Presentation

PATH = Path(r"D:\电脑管家迁移文件\微信聊天记录搬家\xwechat_files\wxid_ucpjc73h1ez322_438e\msg\file\2026-10\火感天眼——基于软硬双重加密与SAC强化学习的火场应急防御与救援系统.pptx")

prs = Presentation(str(PATH))
print("slides:", len(prs.slides), "size:", prs.slide_width, prs.slide_height)

for index, slide in enumerate(prs.slides, start=1):
    texts = []
    for shape in slide.shapes:
        if shape.has_text_frame:
            content = shape.text_frame.text.strip()
            if content:
                texts.append(content.replace("\n", " / "))
        if shape.has_table:
            for row in shape.table.rows:
                texts.append(" | ".join(cell.text.strip() for cell in row.cells))
    print("\n===== Slide %d =====" % index)
    for item in texts:
        print("  ", item[:300])
