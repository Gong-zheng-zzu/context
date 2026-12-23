# -*- coding: utf-8 -*-
"""把 V5 轮次声明修复的结果写回策划书：更新表 5-15、5.11.3 正文与 5.12 局限。"""

from __future__ import annotations

import json
import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt

ROOT = Path(r"d:\context\context-keeper-main")
DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值版.docx")
PERM = json.loads((ROOT / "experiments/results/deletion_proof/permutation_check.json").read_text(encoding="utf-8"))

doc = Document(str(DOCX))

# ---------------------------------------------------------------- 替换表 5-15
caption = None
for paragraph in doc.paragraphs:
    if paragraph.text.strip().startswith("表 5-15"):
        caption = paragraph
        break
if caption is None:
    raise SystemExit("未找到表 5-15 的题注")

old_table_element = caption._p.getprevious()
if old_table_element is None or not old_table_element.tag.endswith("}tbl"):
    raise SystemExit("表 5-15 题注前不是表格")

headers = ["变造手法", "变体数", "仅计数", "计数+控制组", "本方案", "本方案+轮次声明"]
rows = [[row["group"], str(row["variants"]),
         row["detected"]["P1 仅计数"], row["detected"]["P2 计数+控制组"],
         row["detected"]["P3 本方案"], row["detected_with_declaration"]] for row in PERM["groups"]]

table = doc.add_table(rows=1 + len(rows), cols=len(headers))
table.style = "Table Grid"
table.alignment = WD_TABLE_ALIGNMENT.CENTER
for col, header in enumerate(headers):
    cell = table.cell(0, col)
    cell.text = ""
    run = cell.paragraphs[0].add_run(header)
    run.bold = True
    run.font.size = Pt(9)
    cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
for row_index, values in enumerate(rows, start=1):
    for col, value in enumerate(values):
        cell = table.cell(row_index, col)
        cell.text = ""
        run = cell.paragraphs[0].add_run(str(value))
        run.font.size = Pt(9)
        if col > 0:
            cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
for row in table.rows:
    for col, width in enumerate([1.9, 0.7, 0.85, 1.05, 0.85, 1.25]):
        row.cells[col].width = Inches(width)

caption._p.addprevious(table._tbl)
old_table_element.getparent().remove(old_table_element)
print("table 5-15 replaced")

# ---------------------------------------------------------------- 正文
REPLACEMENTS = [
    (
        "结果：9 类中有 8 类的结论与原始样本完全一致",
        "结果：9 类中有 8 类的结论与原始样本完全一致（例如“探针仍有返回”9/9 检出、“全链改写”5/5 均未检出），"
        "说明结论不依赖具体样本。唯一不稳定的是“单轮冒充幂等”：原始 9 份中它被检出，重造后仅 1/2 检出——"
        "原因是 V5 只要求轮次不少于 2，把三轮裁成两轮仍能通过。"
        "针对这一缺陷已实施修复：证据产生方写入 expected_trials 声明，校验方的 V5 要求实际轮次与声明一致、且编号连续。"
        "按新格式重放同一批变体，“单轮冒充幂等”由 1/2 提升到 2/2，合计由 58/69 提升到 59/69；"
        "单元测试见 experiments/scripts/test_deletion_v5.py（4 条用例全部通过）。"
        "需要说明：10-25 的原始证据没有该字段，因此表中的“本方案”列按旧证据统计，“本方案+轮次声明”列表示修复生效后的结果。",
    ),
    (
        "把 9 类合并统计：仅计数策略检出",
        "把 9 类合并统计：仅计数策略检出 16/69（23.2%）、计数+控制组 28/69（40.6%）、"
        "本方案 58/69（84.1%），加入轮次声明后为 59/69（85.5%）。"
        "需要说明，这里的分母是“变造变体数”，仍属覆盖性测试而非抽样估计，"
        "因此只用于说明排序与稳定性，不作为概率解释。",
    ),
]

for paragraph in doc.paragraphs:
    text = paragraph.text.strip()
    for prefix, new_text in REPLACEMENTS:
        if text.startswith(prefix):
            paragraph.runs[0].text = new_text
            for run in paragraph.runs[1:]:
                run.text = ""
            print("updated:", prefix[:18])

# ---------------------------------------------------------------- 5.12 新增局限
target = None
for paragraph in doc.paragraphs:
    if paragraph.text.strip().startswith("局限四："):
        target = paragraph
        break
if target is not None:
    new_para = doc.add_paragraph(style="Normal (Web)")
    new_para.add_run(
        "局限五：删除证据的轮次截断在旧格式下不可判。本次已让产生方声明 expected_trials，"
        "但既有证据缺该字段，因此“三轮裁成两轮”只能在新产生的证据上识别，历史证据仍需外部锚点。"
    )
    target._p.addnext(new_para._p)
    print("limitation appended")

try:
    doc.save(str(DOCX))
    print("saved ->", DOCX)
except PermissionError:
    alt = DOCX.with_name(DOCX.stem + "-V5版.docx")
    doc.save(str(alt))
    print("原文件被占用，已另存 ->", alt)
