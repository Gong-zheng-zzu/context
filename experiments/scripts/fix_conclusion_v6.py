# -*- coding: utf-8 -*-
"""把结论三、局限三、局限五同步到第二次实验（含 V6 绑定与 Bonferroni）。"""

from __future__ import annotations

import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值版.docx")

REPLACEMENTS = {
    "结论三": (
        "结论三：删除在事实层可复核（四存储计数归零、控制组保持、探针为空、三轮幂等），在证明层亦已闭环——"
        "第二次实验的 V6 绑定校验通过。V1–V5 对 9 类变造证据检出 7/9，叠加 V6 后为 9/9；"
        "9/9 的前提是伪造者未重算摘要，自洽的整体伪造仍不可自证。"
    ),
    "局限三": (
        "局限三：本章 10 次统计比较已按 Bonferroni 校正（阈值 0.005），主结论仍显著；"
        "但“中文相对规则+上下文提升 0.18 pp”校正后 p=0.018，接近边界，引用时需一并给出区间。"
    ),
    "局限五": (
        "局限五：轮次截断与计数篡改均可由声明和摘要识别，但两者都基于公开字段计算，"
        "若伪造者连同声明与摘要一起重写，即退化为自洽伪造（M08），仍不可自证，"
        "需签名或服务端独立复测等外部锚点。"
    ),
}

doc = Document(str(DOCX))
for paragraph in doc.paragraphs:
    text = paragraph.text.strip()
    for prefix, new_text in REPLACEMENTS.items():
        if text.startswith(prefix):
            paragraph.runs[0].text = new_text
            for run in paragraph.runs[1:]:
                run.text = ""
            print("updated", prefix)

doc.save(str(DOCX))
print("saved")
