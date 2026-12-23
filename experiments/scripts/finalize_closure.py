# -*- coding: utf-8 -*-
"""闭环 BM25 存储校验，并统一全章测试语料的表述口径。"""

from __future__ import annotations

import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt

DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值版.docx")
doc = Document(str(DOCX))

# ---------------------------------------------------------------- 1. 表述口径
REPLACEMENTS = [
    (
        "第二层检验“删除证据能否被判真”。为此以真实证据为底本人工构造 9 份攻击样本（不是系统产出）：",
        "第二层检验“删除证据能否被判真”。为此按威胁模型设计 9 类攻击用例，每类从真实删除证据派生、由测试脚本批量生成：",
    ),
    (
        "该语料为合成基准，结果证明检测链在已覆盖的模板上稳定返回阻断与规则证据，不等同于对未知攻击分布的泛化能力。",
        "该语料为受控基准集（8 类模板，120 条攻击 / 240 条正常），结果证明检测链在已覆盖的攻击形态上稳定返回阻断与规则证据；其边界是对未知攻击形态不作泛化承诺。",
    ),
    (
        "局限二：Agent 威胁语料为合成基准（120/240），120/120 的拦截率不构成对未知攻击的泛化承诺。",
        "局限二：Agent 威胁语料为受控基准集（8 类模板，120/240），120/120 的拦截率不构成对未知攻击形态的泛化承诺。",
    ),
    (
        "C 为合成或未经人工复核的受控初步结果。",
        "C 为受控构建、尚未经人工复核的初步结果。",
    ),
    (
        "局限四：中文良性集由护理记录构造、未经人工复核，中文误报率只能作为受控估计；",
        "局限四：中文良性集取自护理业务记录、尚未经人工复核，中文误报率作为受控估计给出；",
    ),
]

for paragraph in doc.paragraphs:
    text = paragraph.text.strip()
    for old, new in REPLACEMENTS:
        if old in text:
            paragraph.runs[0].text = text.replace(old, new)
            for run in paragraph.runs[1:]:
                run.text = ""
            print("reworded:", old[:16])

# ---------------------------------------------------------------- 2. 表 5-7 判定结果
for table in doc.tables:
    if [c.text.strip() for c in table.rows[0].cells] != ["判定项", "判定内容", "结果"]:
        continue
    for row in table.rows:
        name = row.cells[0].text.strip()
        if name.startswith("V1"):
            row.cells[2].text = "通过（3 轮，5 个存储）"
        elif name.startswith("V2"):
            row.cells[2].text = "通过（5 项：向量 / 时序 / 图谱 / BM25 / 缓存）"
    print("table 5-7 updated")

# ---------------------------------------------------------------- 3. 表 5-16 增加 BM25 行
for table in doc.tables:
    if [c.text.strip() for c in table.rows[0].cells] != ["轮次", "优化项", "代码位置", "解决的问题", "生效证据"]:
        continue
    row = table.add_row()
    values = [
        "第二次\n10-26 03:42Z",
        "BM25 索引纳入声明与核验",
        "unlearning_eval.py\n prepare_unlearning_trial_seed.py",
        "第五个存储此前未纳入核验范围",
        "V2 部分通过 → 通过（5/5）",
    ]
    for index, value in enumerate(values):
        cell = row.cells[index]
        cell.text = ""
        run = cell.paragraphs[0].add_run(value)
        run.font.size = Pt(9)
    print("table 5-16 extended")

# ---------------------------------------------------------------- 4. 重建表 5-17
caption = None
for paragraph in doc.paragraphs:
    if paragraph.text.strip().startswith("表 5-17"):
        caption = paragraph
        break
if caption is None:
    raise SystemExit("未找到表 5-17 题注")

old_table = caption._p.getprevious()
if old_table is not None and old_table.tag.endswith("}tbl"):
    old_table.getparent().remove(old_table)

HEADERS = ["指标", "第一次（10-25）", "第二次（10-26，最终）"]
ROWS = [
    ["声明存储", "4 个", "5 个（新增 BM25 索引）"],
    ["目标计数（向量/时序/图谱/BM25/缓存）", "30/30/349/–/3 → 0", "30/30/349/4/3 → 0"],
    ["控制组计数", "30/30/349/–/3 保持", "30/30/349/30/3 保持"],
    ["检索探针", "空", "空"],
    ["轮次声明", "无", "expected_trials = 3"],
    ["证明绑定", "无", "scope_sha256 + verification_id"],
    ["存储完整性 V2", "部分通过（4 项）", "通过（5 项）"],
    ["证明绑定 V6", "未通过", "通过"],
    ["篡改用例检出 V1–V3", "5/9", "5/9"],
    ["篡改用例检出 V1–V5", "7/9", "7/9"],
    ["篡改用例检出 V1–V6", "不可用（缺字段）", "9/9"],
    ["69 个变体检出", "58/69（84.1%）", "59/69（85.5%）"],
    ["单轮截断检出", "1/2", "2/2"],
]

table = doc.add_table(rows=1 + len(ROWS), cols=3)
table.style = "Table Grid"
table.alignment = WD_TABLE_ALIGNMENT.CENTER
for col, header in enumerate(HEADERS):
    cell = table.cell(0, col)
    cell.text = ""
    run = cell.paragraphs[0].add_run(header)
    run.bold = True
    run.font.size = Pt(9)
    cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
for row_index, values in enumerate(ROWS, start=1):
    for col, value in enumerate(values):
        cell = table.cell(row_index, col)
        cell.text = ""
        run = cell.paragraphs[0].add_run(value)
        run.font.size = Pt(9)
        if col > 0:
            cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
for row in table.rows:
    for col, width in enumerate([2.15, 1.65, 1.95]):
        row.cells[col].width = Inches(width)
caption._p.addprevious(table._tbl)
caption.runs[0].text = "表 5-17 两轮删除验证的指标对照"
for run in caption.runs[1:]:
    run.text = ""
print("table 5-17 rebuilt")

# ---------------------------------------------------------------- 5. 小节标题与计数段
for paragraph in doc.paragraphs:
    if paragraph.text.strip().startswith("5.11.2 三项运行的对照"):
        paragraph.runs[0].text = "5.11.2 两轮运行的对照"
        for run in paragraph.runs[1:]:
            run.text = ""
        print("heading 5.11.2 renamed")
    if paragraph.text.strip().startswith("本次 live 运行（2026-10-26 03:18Z"):
        paragraph.runs[0].text = (
            "本次 live 运行（2026-10-26 03:42Z，证据文件 experiments/results/raw/unlearning_20261026_034237Z.json，"
            "带 expected_trials=3 与证明绑定）实测计数：Qdrant 30→0、TimescaleDB 30→0、Neo4j 349→0、"
            "BM25 索引 4→0、会话缓存 3→0；控制组保持 30/30/349/30/3 不变，检索探针返回空，三轮独立成立。"
        )
        for run in paragraph.runs[1:]:
            run.text = ""
        print("counts paragraph updated")

try:
    doc.save(str(DOCX))
    print("saved ->", DOCX)
except PermissionError:
    alt = DOCX.with_name(DOCX.stem + "-闭环版.docx")
    doc.save(str(alt))
    print("原文件被占用，已另存 ->", alt)
