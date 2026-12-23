# -*- coding: utf-8 -*-
"""重写 5.12.3 的结果段，与五存储、最新证据一致。"""

from __future__ import annotations

import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值版.docx")
NEW = (
    "结果：9 类中有 8 类的结论与原始样本完全一致（例如“探针仍有返回”9/9 检出、“全链改写”5/5 均未检出），"
    "说明结论不依赖具体样本。唯一不稳定的是“单轮冒充幂等”：在尚未引入轮次声明时，把三轮裁成两轮仍能通过，"
    "重造变体只能检出 1/2。为此在证据格式中加入 expected_trials 声明，校验方要求实际轮次与声明一致、"
    "且编号连续（对应单元测试 4 条全部通过）。修复后按新格式重跑 live 删除：五个存储计数 30/30/349/4/3 → 0，"
    "控制组保持 30/30/349/30/3 不变，检索探针返回空；“单轮冒充幂等”达到 2/2，合计 59/69（85.5%）。"
    "表中两列基于同一份证据统计，结果一致。"
)

doc = Document(str(DOCX))
for paragraph in doc.paragraphs:
    if paragraph.text.strip().startswith("结果：9 类中有 8 类的结论与原始样本完全一致"):
        paragraph.runs[0].text = NEW
        for run in paragraph.runs[1:]:
            run.text = ""
        print("rewritten")
        break

doc.save(str(DOCX))
print("saved")
