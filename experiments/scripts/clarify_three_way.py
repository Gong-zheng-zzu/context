# -*- coding: utf-8 -*-
"""在 5.3 补一句：三路检索融合（RRF）与 PCCM 不是同一件事。"""

import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值-多模态-收敛版.docx")
doc = Document(str(DOCX))

NOTE = (
    "需要与后文区分：本节的三路指检索通道（向量、时序、图谱），融合方式是 RRF——"
    "按各通道内名次计算 weight_s/(K+rank)，K=60，不使用权重的分数尺度；"
    "而 5.4 的 PCCM-S 融合的是四层检测的置信度（0.70/0.10/0.15/0.05），"
    "PCCM-C 融合的是因果抽取的三路证据（0.85/0.10/0.05）。"
    "前者作用于“召回哪些片段”，后者作用于“该片段是否敏感/关系是否成立”，"
    "两者的输入与数学形式都不同，不能互相替代，也不存在“PCCM-S 参与三路检索”这回事。"
)

anchor = None
for paragraph in doc.paragraphs:
    text = paragraph.text.strip()
    if text.startswith("融合模式分布显示：300 条查询中 248 条"):
        anchor = paragraph
        break
if anchor is None:
    raise SystemExit("未找到融合模式分布段")

note = doc.add_paragraph(style="Normal (Web)")
note.add_run(NOTE)
anchor._p.addnext(note._p)

doc.save(str(DOCX))

check = Document(str(DOCX))
print("插入成功：", any("K=60" in p.text for p in check.paragraphs))
print("tables", len(check.tables), "figures", len(check.inline_shapes))
