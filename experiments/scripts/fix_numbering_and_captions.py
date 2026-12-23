# -*- coding: utf-8 -*-
"""修正表编号顺序、为图补题注、插入样本量图，并补跨库一致性局限。"""

from __future__ import annotations

import re
import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt
from docx.text.paragraph import Paragraph

ROOT = Path(r"d:\context\context-keeper-main")
DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值版.docx")
FIG5 = ROOT / "experiments/results/robustness/fig_sample_size_curve.png"

doc = Document(str(DOCX))

# ---------------------------------------------------------------- 1. 表编号重排
captions = [p for p in doc.paragraphs if p.text.strip().startswith("表 5-")]
for index, paragraph in enumerate(captions, start=1):
    text = paragraph.text.strip()
    rest = re.sub(r"^表 5-\d+\s*", "", text)
    paragraph.runs[0].text = "表 5-%d %s" % (index, rest)
    for run in paragraph.runs[1:]:
        run.text = ""
print("表编号重排:", len(captions))

# ---------------------------------------------------------------- 2. 第五章图片题注
CAPTIONS = [
    "图 5-1 三维协同检索与纯向量检索的四项指标对比（n=300 配对查询，k=5）",
    "图 5-2 敏感信息检测：中文检出率、英文检出率与英文误报率（n 分别为 6,677 / 14,177 / 3,482）",
    "图 5-3 三类校验策略对 9 类篡改证据的识破情况",
    "图 5-4 认证层 13 条攻击用例在三种方案下的攻击成功率",
]

in_chapter = False
targets = []
for child in doc.element.body.iterchildren():
    if child.tag.split("}")[-1] != "p":
        continue
    paragraph = Paragraph(child, doc)
    if paragraph.style.name.startswith("Heading 1"):
        in_chapter = paragraph.text.strip().startswith("第五章")
        continue
    if in_chapter and paragraph._p.xpath(".//w:drawing"):
        targets.append(paragraph)

print("第五章图片数:", len(targets))
for paragraph, text in zip(targets, CAPTIONS):
    caption = doc.add_paragraph(text, style="Normal")
    caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for run in caption.runs:
        run.font.size = Pt(9)
    paragraph._p.addnext(caption._p)
print("已补图题注:", min(len(targets), len(CAPTIONS)))

# ---------------------------------------------------------------- 3. 插入样本量图（图 5-5）
anchor = None
for paragraph in doc.paragraphs:
    if paragraph.text.strip().startswith("英文正样本在仅取 10%"):
        anchor = paragraph
        break
if anchor is not None and FIG5.exists():
    picture = doc.add_paragraph()
    picture.alignment = WD_ALIGN_PARAGRAPH.CENTER
    picture.add_run().add_picture(str(FIG5), width=Inches(5.4))
    anchor._p.addnext(picture._p)

    caption = doc.add_paragraph(
        "图 5-5 样本量对检出率估计的影响（10%–100% 子采样，每档 500 次）", style="Normal")
    caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for run in caption.runs:
        run.font.size = Pt(9)
    picture._p.addnext(caption._p)
    print("已插入图 5-5")

# ---------------------------------------------------------------- 4. 局限六
target = None
for paragraph in doc.paragraphs:
    if paragraph.text.strip().startswith("局限五"):
        target = paragraph
        break
if target is not None:
    extra = doc.add_paragraph(style="Normal (Web)")
    extra.add_run(
        "局限六：删除的跨存储一致性按最终一致核验，不承诺同一时点原子归零。"
        "五类存储分别计数、分别校验，证明的是“核验时刻全部为零”，"
        "不证明向量、图谱、BM25 与缓存在同一事务边界内同时归零；"
        "若需要更强的原子语义，须引入跨库事务或两阶段提交，当前实现未做。"
    )
    target._p.addnext(extra._p)
    print("已补局限六")

doc.save(str(DOCX))
print("saved")
