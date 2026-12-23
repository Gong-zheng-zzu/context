# -*- coding: utf-8 -*-
"""把 2026-10-26 03:18Z 的 live 重跑结果写回策划书。"""

from __future__ import annotations

import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值版.docx")

PARAGRAPH_ONE = (
    "结果：9 类中有 8 类的结论与原始样本完全一致（例如“探针仍有返回”9/9 检出、“全链改写”5/5 均未检出），"
    "说明结论不依赖具体样本。唯一不稳定的是“单轮冒充幂等”：原始 9 份中它被检出，重造后仅 1/2 检出——"
    "原因是 V5 只要求轮次不少于 2，把三轮裁成两轮仍能通过。针对该缺陷已实施修复：证据产生方写入 expected_trials 声明，"
    "校验方的 V5 要求实际轮次与声明一致、且编号连续；单元测试见 experiments/scripts/test_deletion_v5.py（4 条用例全部通过）。"
    "2026-10-26 03:18Z 按修复后的代码重跑了一次 3 轮 live 删除：新证据带 expected_trials=3，"
    "四存储计数仍为 30/30/349/3 → 0，控制组保持 30/30/349/3 不变，检索探针返回空；"
    "“单轮冒充幂等”因此由 1/2 变为 2/2，合计 59/69（85.5%）。表中两列按同一份新证据统计，结果一致。"
)

PARAGRAPH_TWO = (
    "把 9 类合并统计：仅计数策略检出 16/69（23.2%）、计数+控制组 28/69（40.6%）、本方案 59/69（85.5%）。"
    "需要说明，这里的分母是“变造变体数”，仍属覆盖性测试而非抽样估计，因此只用于说明排序与稳定性，不作为概率解释。"
)

LIMITATION = (
    "局限五：删除证据的轮次截断已可通过 expected_trials 声明识别，2026-10-26 重跑的证据已带该字段；"
    "但声明由产生方写入，若伪造者同时改写声明与实际轮次，仍退化为整体伪造，需外部锚点，"
    "与全链改写（M08）属同一类不可自证情形。"
)

doc = Document(str(DOCX))

# 1) 5.6 表 5-7 的 V5 行
updated_v5 = False
for table in doc.tables:
    for row in table.rows:
        first = row.cells[0].text.strip()
        if first.startswith("V5") and "幂等" in first:
            row.cells[2].text = ""
            run = row.cells[2].paragraphs[0].add_run("通过（3 轮 + 轮次声明）")
            run.font.size = row.cells[0].paragraphs[0].runs[0].font.size if row.cells[0].paragraphs[0].runs else None
            updated_v5 = True
print("V5 row updated:", updated_v5)

# 2) 5.11.3 两段
for paragraph in doc.paragraphs:
    text = paragraph.text.strip()
    if text.startswith("结果：9 类中有 8 类的结论与原始样本完全一致"):
        paragraph.runs[0].text = PARAGRAPH_ONE
        for run in paragraph.runs[1:]:
            run.text = ""
        print("paragraph 1 updated")
    elif text.startswith("把 9 类合并统计"):
        paragraph.runs[0].text = PARAGRAPH_TWO
        for run in paragraph.runs[1:]:
            run.text = ""
        print("paragraph 2 updated")
    elif text.startswith("局限五"):
        paragraph.runs[0].text = LIMITATION
        for run in paragraph.runs[1:]:
            run.text = ""
        print("limitation updated")

try:
    doc.save(str(DOCX))
    print("saved ->", DOCX)
except PermissionError:
    alt = DOCX.with_name(DOCX.stem + "-live版.docx")
    doc.save(str(alt))
    print("原文件被占用，已另存 ->", alt)
