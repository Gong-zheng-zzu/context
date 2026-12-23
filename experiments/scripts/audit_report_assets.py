# -*- coding: utf-8 -*-
"""核对文档内嵌图片与最新图表文件是否一致，并检查表/图编号连续性。"""

from __future__ import annotations

import hashlib
import re
import sys
import io
import zipfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

ROOT = Path(r"d:\context\context-keeper-main")
DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值版.docx")
FIG = ROOT / "experiments/results/figures/proposal"

EXPECTED = [
    FIG / "fig_5_1_retrieval.png",
    FIG / "fig_5_2_pii.png",
    FIG / "fig_5_3_deletion.png",
    FIG / "fig_5_4_attack.png",
]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


with zipfile.ZipFile(DOCX) as archive:
    media = {name: sha(archive.read(name)) for name in archive.namelist() if name.startswith("word/media/")}

print("== 图片比对 ==")
for path in EXPECTED:
    digest = sha(path.read_bytes())
    hits = [name for name, value in media.items() if value == digest]
    print("  %-28s %s" % (path.name, ("内嵌 " + ",".join(hits)) if hits else "未找到——文档里不是这张图"))

print("  文档图片总数:", len(media))

doc = Document(str(DOCX))
captions = [p.text.strip() for p in doc.paragraphs if p.text.strip().startswith("表 5-")]
numbers = []
for text in captions:
    match = re.match(r"表 5-(\d+)", text)
    if match:
        numbers.append(int(match.group(1)))
print("== 表编号 ==")
print("  ", numbers, "连续:" , numbers == list(range(1, len(numbers) + 1)))

print("== 图引用 ==")
blob = "\n".join(p.text for p in doc.paragraphs)
for index in range(1, 6):
    print("  图 5-%d 出现 %d 次" % (index, blob.count("图 5-%d" % index)))

print("== 表格列数一致性 ==")
for index, table in enumerate(doc.tables):
    widths = {len(row.cells) for row in table.rows}
    if len(widths) > 1:
        print("  表格", index, "列数不一致:", widths)
print("  完成")
