# -*- coding: utf-8 -*-
"""把中文结果段更新到 CASIA 收敛后的口径。"""

import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值-多模态-收敛版.docx")

NEW = (
    "中文侧：相对规则基线，完整链路把检出率从 0.9874 提升到 1.0000（+1.26 pp），"
    "配对检验新增命中 84 条、回退 0 条，双侧 p ≈ 1.03e-25；相对规则+上下文基线提升 +0.19 pp，"
    "p = 2.44e-4。提升主要来自两点：对未分配号段号码的补充识别（385 条），"
    "以及对“号码后接字母”这类绕过写法的边界修正。中文良性集 9,809 条上误报 1 条（0.01%），"
    "与补充规则前一致。"
)

doc = Document(str(DOCX))
hit = False
for paragraph in doc.paragraphs:
    if paragraph.text.strip().startswith("中文侧：相对规则基线"):
        paragraph.runs[0].text = NEW
        for run in paragraph.runs[1:]:
            run.text = ""
        hit = True
print("rewritten:", hit)

doc.save(str(DOCX))

check = Document(str(DOCX))
left = [p.text.strip()[:80] for p in check.paragraphs if "0.9999" in p.text]
tables = sum(1 for t in check.tables for r in t.rows for c in r.cells if "0.9999" in c.text)
print("残留段落:", len(left), "残留单元格:", tables)
print("tables", len(check.tables), "figures", len(check.inline_shapes))
