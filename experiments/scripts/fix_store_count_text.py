# -*- coding: utf-8 -*-
"""统一「五存储」表述。"""

from __future__ import annotations

import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值版.docx")
doc = Document(str(DOCX))

PARA = {
    "删除验证分两层：第一层验证“是否真的删干净”": (
        "删除验证分两层：第一层验证“是否真的删干净”，第二层验证“删除证据能否被判真”。"
        "第一层以 1 个会话为单位，对 Qdrant、TimescaleDB、Neo4j、BM25 索引与会话缓存五个存储做删除前后计数比对，"
        "并附加控制组（他人数据保持）与检索探针（删除后不可检索）。"
    ),
    "删除可验证性做了两轮实验": (
        "删除可验证性做了两轮实验。两轮使用相同的实验设计（1 个目标会话、3 轮独立删除、同一批试点文档），"
        "第二轮把核验范围从 4 个存储扩展到 5 个（补入 BM25 索引），并新增轮次声明与证明绑定。"
        "因此已声明部分的计数应逐项一致，若不一致就说明删除行为本身不可复现。"
    ),
    "第一，删除行为本身没有变化": (
        "第一，删除行为本身没有变化。两轮运行中，已纳入核验的存储计数、控制组、检索探针结果逐项相同——"
        "向量 30→0、时序 30→0、图谱 349→0、缓存 3→0，第二轮补入的 BM25 索引同样 4→0；"
        "说明删除逻辑稳定可复现，两轮之间没有为了“让指标好看”去改删除范围或样本。"
    ),
}

for paragraph in doc.paragraphs:
    text = paragraph.text.strip()
    for prefix, new_text in PARA.items():
        if text.startswith(prefix):
            paragraph.runs[0].text = new_text
            for run in paragraph.runs[1:]:
                run.text = ""
            print("updated:", prefix[:16])

doc.save(str(DOCX))
print("saved")
