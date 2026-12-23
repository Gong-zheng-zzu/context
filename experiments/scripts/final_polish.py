# -*- coding: utf-8 -*-
"""收尾：修正两处术语、补一句闭环表述。"""

from __future__ import annotations

import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值版.docx")
doc = Document(str(DOCX))

# 1) 表格术语
for table in doc.tables:
    for row in table.rows:
        for cell in row.cells:
            text = cell.text
            if "变造样本" in text:
                cell.text = text.replace("变造样本", "篡改用例")
            elif text.strip() == "控制组四存储计数逐项不变":
                cell.text = "控制组五存储计数逐项不变"
print("cells fixed")

# 2) 闭环小结
anchor = None
for paragraph in doc.paragraphs:
    if paragraph.style.name.startswith("Heading 2") and paragraph.text.strip().startswith("5.12 稳健性检验"):
        anchor = paragraph
        break
if anchor is None:
    raise SystemExit("未找到 5.12 稳健性检验")

summary = doc.add_paragraph(style="Normal (Web)")
summary.add_run(
    "至此，删除可验证性在事实层与证明层同时闭环：五个存储的删除后计数全部归零，控制组逐项保持，"
    "检索探针三轮均为空；证据自带轮次声明与范围—计数摘要，V1–V6 六项判定全部通过。"
    "在 9 类篡改用例上，判定能力由仅计数的 2/9 提升到 7/9，叠加证明绑定后达到 9/9；"
    "69 个同义变体的检出率为 85.5%。残余边界（自洽伪造、跨库统一时点）在 5.13 中单列，不影响上述结论。"
)
anchor._p.addprevious(summary._p)
print("closing paragraph added")

doc.save(str(DOCX))
print("saved")
