# -*- coding: utf-8 -*-
"""按 ASR 从高到低重绘图 5-4 并替换。"""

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
OUT = ROOT / "experiments/results/figures/proposal/fig_5_4_attack.png"

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

data = json.loads((ROOT / "experiments/results/security_attack_eval.json").read_text(encoding="utf-8"))
schemes = sorted(data["schemes"], key=lambda item: item["asr"], reverse=True)
names = [item["name"].replace("基线一 ", "").replace("基线二 ", "") for item in schemes]
rates = [item["asr"] for item in schemes]
colors = []
for name in names:
    if "无校验" in name:
        colors.append("#C1554A")
    elif "仅验签" in name:
        colors.append("#9AA5B1")
    else:
        colors.append("#2E5C8A")

fig, ax = plt.subplots(figsize=(6.0, 3.1), dpi=200)
bars = ax.bar(names, rates, 0.5, color=colors)
for bar, scheme in zip(bars, schemes):
    ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.03,
            "%d/%d 条\n%.2f%%" % (scheme["succeeded"], scheme["total"], scheme["asr"] * 100),
            ha="center", va="bottom", fontsize=8)
ax.set_ylim(0, 1.2)
ax.set_ylabel("攻击成功率 ASR")
ax.set_title("认证层 13 条攻击用例在三种方案下的成功率", fontsize=10, pad=8)
ax.spines[["top", "right"]].set_visible(False)
ax.grid(axis="y", linestyle=":", alpha=0.4)
fig.tight_layout()
fig.savefig(OUT)
plt.close(fig)
print("figure regenerated")

doc = Document(str(DOCX))
caption = None
for paragraph in doc.paragraphs:
    if paragraph.text.strip().startswith("图 5-4"):
        caption = paragraph
        break
if caption is None:
    raise SystemExit("未找到图 5-4 题注")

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
