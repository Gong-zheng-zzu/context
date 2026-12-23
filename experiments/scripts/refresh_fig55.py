# -*- coding: utf-8 -*-
"""重绘图 5-5（去掉图内标题、千分位），并替换文档中的图。"""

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
OUT = ROOT / "experiments/results/robustness/fig_sample_size_curve.png"

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

curve = json.loads((ROOT / "experiments/results/robustness/sample_size_curve.json").read_text(encoding="utf-8"))

fig, axes = plt.subplots(1, 2, figsize=(7.6, 3.0), dpi=200)
for ax, key in zip(axes, ["中文正样本", "英文正样本"]):
    payload = curve[key]
    xs = [row["fraction"] * 100 for row in payload["curve"]]
    ys = [row["mean"] for row in payload["curve"]]
    lo = [row["p2_5"] for row in payload["curve"]]
    hi = [row["p97_5"] for row in payload["curve"]]
    ax.plot(xs, ys, marker="o", color="#2E5C8A", label="子样本估计")
    ax.fill_between(xs, lo, hi, alpha=0.18, color="#2E5C8A", label="95% 抽样区间")
    ax.axhline(payload["full_rate"], linestyle="--", color="#C1554A", linewidth=1, label="全样本值")
    ax.set_xlabel("抽样比例（%）", fontsize=9)
    ax.set_ylabel("检出率", fontsize=9)
    ax.set_title("%s（n=%s）" % (key, format(payload["full_n"], ",")), fontsize=9)
    ax.tick_params(labelsize=8)
    ax.legend(frameon=False, fontsize=7)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(linestyle=":", alpha=0.4)

fig.tight_layout()
fig.savefig(OUT)
plt.close(fig)
print("figure regenerated")

doc = Document(str(DOCX))
caption = None
for paragraph in doc.paragraphs:
    if paragraph.text.strip().startswith("图 5-5"):
        caption = paragraph
        break
if caption is None:
    raise SystemExit("未找到图 5-5 题注")

previous = caption._p.getprevious()
if previous is not None and previous.xpath(".//w:drawing"):
    previous.getparent().remove(previous)

picture = doc.add_paragraph()
picture.alignment = WD_ALIGN_PARAGRAPH.CENTER
picture.add_run().add_picture(str(OUT), width=Inches(5.4))
caption._p.addprevious(picture._p)
print("image replaced")

doc.save(str(DOCX))
print("saved")
