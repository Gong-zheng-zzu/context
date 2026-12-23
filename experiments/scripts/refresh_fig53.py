# -*- coding: utf-8 -*-
"""按四条策略重绘图 5-3 并替换进文档。"""

from __future__ import annotations

import json
import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches

ROOT = Path(r"d:\context\context-keeper-main")
DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值版.docx")
OUT = ROOT / "experiments/results/figures/proposal/fig_5_3_deletion.png"

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

data = json.loads((ROOT / "experiments/results/deletion_proof/deletion_proof_eval.json").read_text(encoding="utf-8"))
policies = data["policies"]
names = list(policies.keys())
rates = [policies[name]["detection_rate"] for name in names]
colors = ["#9AA5B1", "#9AA5B1", "#2E5C8A", "#1F3F63"]

fig, ax = plt.subplots(figsize=(6.0, 3.1), dpi=200)
bars = ax.bar(names, rates, 0.5, color=colors)
for bar, name in zip(bars, names):
    block = policies[name]
    ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.03,
            "%d/9 类\n%.1f%%" % (block["detected"], block["detection_rate"] * 100),
            ha="center", va="bottom", fontsize=8)
ax.set_ylim(0, 1.18)
ax.set_ylabel("篡改证据检出率")
ax.set_title("四类校验策略对 9 类篡改证据的识破情况", fontsize=10, pad=8)
ax.spines[["top", "right"]].set_visible(False)
ax.grid(axis="y", linestyle=":", alpha=0.4)
fig.tight_layout()
fig.savefig(OUT)
plt.close(fig)
print("figure regenerated:", OUT.name)

doc = Document(str(DOCX))

# 找到图 5-3 的题注与其前的图片段落
caption = None
for paragraph in doc.paragraphs:
    if paragraph.text.strip().startswith("图 5-3"):
        caption = paragraph
        break
if caption is None:
    raise SystemExit("未找到图 5-3 题注")

previous = caption._p.getprevious()
if previous is not None and previous.xpath(".//w:drawing"):
    parent = previous.getparent()
    parent.remove(previous)

picture = doc.add_paragraph()
picture.alignment = WD_ALIGN_PARAGRAPH.CENTER
picture.add_run().add_picture(str(OUT), width=Inches(5.4))
caption._p.addprevious(picture._p)
print("image replaced")

caption.runs[0].text = "图 5-3 四类校验策略对 9 类篡改证据的识破情况"
for run in caption.runs[1:]:
    run.text = ""

# 正文措辞
for paragraph in doc.paragraphs:
    text = paragraph.text.strip()
    if text.startswith("第二层检验“删除证据能否被判真”") and "三类校验策略分别判定" in text:
        paragraph.runs[0].text = text.replace("用三类校验策略分别判定", "用四类校验策略逐级判定（V1–V6）")
        for run in paragraph.runs[1:]:
            run.text = ""
        print("text updated")

doc.save(str(DOCX))
print("saved")
