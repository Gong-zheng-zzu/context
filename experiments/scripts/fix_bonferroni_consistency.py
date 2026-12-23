# -*- coding: utf-8 -*-
"""统一多重比较口径：以表中实际列出的 8 组比较为准。

原稿三处不一致：5.2 写“11 次、未校正”，5.11.2 写“10 次、阈值 0.005、p=0.018”，
而表 5-21 只列 8 组；且 0.018 是 CASIA 修复前的旧值。此处统一为 8 组、阈值 0.00625，
校正后 p 按 ×8 重算。
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

DOCX = Path(r"d:\context\策划书-实验数据修订版-整合版.docx")

doc = Document(str(DOCX))

REPLACE = {
    "统计方法：比例型指标给 Wilson 95% 置信区间":
        "统计方法：比例型指标给 Wilson 95% 置信区间；均值型指标给配对 bootstrap（10,000 次重采样，种子 20260920）；"
        "方法间差异用精确 McNemar 检验，只统计判断不一致的样本对。本章共做 8 次统计比较，已按 Bonferroni 校正"
        "（阈值 0.05/8 = 0.00625），方法与结果见 5.11.2，未能校正覆盖的边界见 5.12。",
    "本章共做 10 次统计比较":
        "本章共做 8 次统计比较。按 Bonferroni 校正，显著性阈值调整为 0.05/8 = 0.00625。"
        "校正后主结论全部成立；最脆弱的一项是“中文相对规则+上下文提升 0.19 pp”，校正后 p = 1.95e-03，"
        "仍小于阈值，但效应量最小，引用时需一并给出区间。",
    "局限三：本章 10 次统计比较":
        "局限三：本章 8 次统计比较已按 Bonferroni 校正（阈值 0.00625），主结论仍显著；效应最小的一项是"
        "“中文相对规则+上下文提升 0.19 pp”，校正后 p = 1.95e-03，虽通过校正但增量有限，引用时需一并给出区间。",
}

changed = 0
for paragraph in doc.paragraphs:
    text = paragraph.text.strip()
    for prefix, new_text in REPLACE.items():
        if text.startswith(prefix):
            paragraph.runs[0].text = new_text
            for run in paragraph.runs[1:]:
                run.text = ""
            changed += 1
            print("改写:", prefix[:20])
            break

# 表 5-21 校正后 p 按 ×8 重算
CORRECTED = {
    "英文 ASDF 优化前后": "2.10e-140",
    "英文 PCCM 优化前后": "1.80e-130",
    "中文 PCCM 优化前后": "2.03e-115",
    "检索 hit@5：融合 vs 纯向量": "1.26e-38",
    "中文 vs 规则基线": "8.24e-25",
    "中文 vs 规则+上下文": "1.95e-03",
    "英文 regex_only 优化前后": "1.000",
    "英文良性 +1 条误报": "1.000",
}

rows_changed = 0
for table in doc.tables:
    header = [cell.text.strip() for cell in table.rows[0].cells]
    if header[:3] != ["比较", "原始 p", "校正后 p"]:
        continue
    for row in table.rows[1:]:
        name = row.cells[0].text.strip()
        if name in CORRECTED:
            row.cells[2].text = CORRECTED[name]
            rows_changed += 1

print("段落:", changed, "表格行:", rows_changed)
doc.save(str(DOCX))

check = Document(str(DOCX))
for paragraph in check.paragraphs:
    text = paragraph.text.strip()
    if text.startswith("局限三") or text.startswith("本章共做 8 次"):
        print("校验:", text[:70])
