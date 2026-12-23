# -*- coding: utf-8 -*-
"""同步最新一次（HMAC 版）live 运行的证据路径与计数。"""

import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

DOCX = Path(r"d:\context\策划书-实验数据修订版-终版2.docx")
doc = Document(str(DOCX))

NEW_RUN = (
    "本次 live 运行（2026-10-26 13:08Z，证据文件 experiments/results/raw/unlearning_20261026_130825Z.json，"
    "带 expected_trials=3 与 HMAC-SHA256 签名）实测计数：Qdrant 30→0、TimescaleDB 30→0、Neo4j 349→0、"
    "BM25 索引 30→0、会话缓存 3→0；控制组保持 30/30/349/30/3 不变，检索探针返回空，三轮独立成立。"
    "该份证据的 key_source 为 default_demo（演示密钥），生产部署应改为环境变量注入。"
)

changed = 0
for paragraph in doc.paragraphs:
    text = paragraph.text.strip()
    if text.startswith("本次 live 运行") and "034237Z" in text:
        paragraph.runs[0].text = NEW_RUN
        for run in paragraph.runs[1:]:
            run.text = ""
        changed += 1
    elif "证据自带轮次声明与范围—计数摘要" in text:
        paragraph.runs[0].text = text.replace("范围—计数摘要", "范围—计数签名")
        for run in paragraph.runs[1:]:
            run.text = ""
        changed += 1

doc.save(str(DOCX))
print("更新段落:", changed)

check = Document(str(DOCX))
for paragraph in check.paragraphs:
    if paragraph.text.strip().startswith("本次 live 运行"):
        print(paragraph.text.strip()[:120])
