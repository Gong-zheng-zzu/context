# -*- coding: utf-8 -*-
"""把多模态两条基线写进 5.4.2.3，并重排题注。"""

from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt

DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值-多模态-收敛版.docx")
ALT = Path(r"d:\context\策划书-实验数据修订版-终版.docx")
BASE = json.loads((Path(r"d:\context\context-keeper-main\experiments\results\multimodal\multimodal_baselines.json")).read_text(encoding="utf-8"))
EVAL = json.loads((Path(r"d:\context\context-keeper-main\experiments\results\multimodal\multimodal_eval.json")).read_text(encoding="utf-8"))

doc = Document(str(DOCX))
summary = BASE["summary"]
image = EVAL["image"]["summary"]


def pct(value: float) -> str:
    return "%.1f%%" % (value * 100)


rows = [
    ["B1 不处理", "0.0%", "100.0%", "100.0%", "0.0%", "100.0%"],
    ["B2 固定中心框打码", pct(summary["B2 固定中心框打码"]["coverage"]), pct(summary["B2 固定中心框打码"]["leak"]),
     pct(summary["B2 固定中心框打码"]["residual"]), pct(summary["B2 固定中心框打码"]["false_mask"]),
     pct(summary["B2 固定中心框打码"]["preservation"])],
    ["B3 全图打码", pct(summary["B3 全图打码"]["coverage"]), pct(summary["B3 全图打码"]["leak"]),
     pct(summary["B3 全图打码"]["residual"]), pct(summary["B3 全图打码"]["false_mask"]),
     pct(summary["B3 全图打码"]["preservation"])],
    ["本项目（检测 + 策略）", pct(image["region_recall"]), pct(image["mean_leak"]),
     pct(image["structural_residual"]), pct(image["false_mask_rate"]), pct(image["preservation"])],
]

anchor = None
for paragraph in doc.paragraphs:
    if paragraph.text.strip().startswith("表 5-9 语音隐私变换结果"):
        anchor = paragraph
        break
if anchor is None:
    raise SystemExit("未找到语音结果表题注")

table = doc.add_table(rows=1 + len(rows), cols=6)
table.style = "Table Grid"
table.alignment = WD_TABLE_ALIGNMENT.CENTER
headers = ["方案", "敏感区被处理", "泄漏", "结构残留", "负样本误掩", "非敏感区保持"]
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
        run = cell.paragraphs[0].add_run(value)
        run.font.size = Pt(9)
        if col > 0:
            cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
for row in table.rows:
    row.cells[0].width = Inches(1.85)
    for col in range(1, 6):
        row.cells[col].width = Inches(0.85)

caption = doc.add_paragraph("表 5-10 多模态脱敏的方案对照（图像 n=60）", style="Normal")
caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
for run in caption.runs:
    run.font.size = Pt(9)

note = doc.add_paragraph(style="Normal (Web)")
note.add_run(
    "对照说明：不处理（B1）保住了画面却没有任何脱敏；固定中心框（B2）只能盖住 54.7% 的敏感区域，"
    "因为敏感区域位置不固定，同时对 100% 的负样本造成误伤；全图打码（B3）把泄漏压到 0，"
    "代价是整幅图被摧毁，非敏感区仅剩 39.8% 可用。本项目在同样 60 张图上做到覆盖 95.5%、"
    "负样本零误掩、非敏感区保持 97.5%，是在“遮得住”与“还能用”之间的折中。"
)

anchor._p.addnext(note._p)
anchor._p.addnext(caption._p)
anchor._p.addnext(table._tbl)

target = DOCX
try:
    doc.save(str(target))
except PermissionError:
    target = ALT
    doc.save(str(target))
    print("原文件被占用，另存为:", target.name)

# 重排题注（在最终文件上做）
check = Document(str(target))
for prefix in ("表", "图"):
    pattern = re.compile(r"^%s\s*5-\d+\s*" % prefix)
    count = 0
    for paragraph in check.paragraphs:
        text = paragraph.text.strip()
        if not pattern.match(text):
            continue
        rest = pattern.sub("", text)
        count += 1
        paragraph.runs[0].text = "%s 5-%d %s" % (prefix, count, rest)
        for run in paragraph.runs[1:]:
            run.text = ""
    print(prefix, "题注:", count)

check.save(str(target))

final = Document(str(target))
print("tables", len(final.tables), "figures", len(final.inline_shapes), "->", target.name)
for paragraph in final.paragraphs:
    if "多模态脱敏的方案对照" in paragraph.text:
        print("新表:", paragraph.text.strip())
