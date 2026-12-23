# -*- coding: utf-8 -*-
"""整合并重排第五章：方法前置、五个实验相邻、汇总与检验收尾。

新顺序：
5.1 环境 → 5.2 口径 → 5.3 阈值配置（原 5.10，属方法，前置）
5.4 实验一 检索 → 5.5 实验二 检测与脱敏（含多模态）→ 5.6 实验三 Agent
5.7 实验四 删除验证（5.7.1 判定 / 5.7.2 两轮对比，原 5.11 并入）
5.8 实验五 认证 → 5.9 横向对比 → 5.10 性能 → 5.11 稳健性 → 5.12 结论
"""

from __future__ import annotations

import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document
from docx.shared import Pt
from docx.text.paragraph import Paragraph

SRC = Path(r"d:\context\策划书-实验数据修订版-终版2.docx")
OUT = Path(r"d:\context\策划书-实验数据修订版-整合版.docx")
ALT = Path(r"d:\context\策划书-实验数据修订版-整合版2.docx")

doc = Document(str(SRC))
body = doc.element.body

BASE_MAP = {
    "5.3": "5.4",
    "5.4": "5.5",
    "5.5": "5.6",
    "5.6": "5.7",
    "5.7": "5.8",
    "5.8": "5.9",
    "5.9": "5.10",
    "5.10": "5.3",
    "5.11": "5.7.2",
    "5.12": "5.11",
    "5.13": "5.12",
}


def remap(token: str) -> str:
    if token in BASE_MAP:
        return BASE_MAP[token]
    for old, new in (("5.4.2.", "5.5.2."), ("5.11.", "5.7.2."), ("5.12.", "5.11."), ("5.4.", "5.5.")):
        if token.startswith(old):
            return new + token[len(old):]
    return token


TOKEN = re.compile(r"(?<![\d.])5\.\d+(?:\.\d+)*")


def rewrite(text: str) -> str:
    return TOKEN.sub(lambda match: remap(match.group(0)), text)


def para(element) -> Paragraph | None:
    if element.tag.split("}")[-1] != "p":
        return None
    return Paragraph(element, doc)


def heading_level(element) -> int:
    paragraph = para(element)
    if paragraph is None or not paragraph.style.name.startswith("Heading"):
        return 0
    try:
        return int(paragraph.style.name.split()[-1])
    except ValueError:
        return 0


# ---------------------------------------------------------------- 1. 切块
children = list(body.iterchildren())
start = end = None
for index, element in enumerate(children):
    paragraph = para(element)
    if paragraph is None:
        continue
    text = paragraph.text.strip()
    if heading_level(element) == 2 and text.startswith("5.1 "):
        start = index
    if heading_level(element) == 1 and text.startswith("第六章"):
        end = index
        break
if start is None or end is None:
    raise SystemExit("章边界定位失败")

blocks = []
current = None
for element in children[start:end]:
    if heading_level(element) == 2:
        current = {"title": para(element).text.strip(), "elements": [element]}
        blocks.append(current)
    elif current is not None:
        current["elements"].append(element)

print("切出块数:", len(blocks))
for block in blocks:
    print("  ", block["title"][:46])

by_title = {block["title"]: block for block in blocks}
order = [
    "5.1 ", "5.2 ", "5.10 ", "5.3 ", "5.4 ", "5.5 ", "5.6 ", "5.11 ",
    "5.7 ", "5.8 ", "5.9 ", "5.12 ", "5.13 ",
]
sequence = []
for prefix in order:
    matched = [title for title in by_title if title.startswith(prefix)]
    if not matched:
        raise SystemExit("未找到块: " + prefix)
    sequence.append(by_title[matched[0]])

if len(sequence) != len(blocks):
    raise SystemExit("顺序列表未覆盖全部块")

# ---------------------------------------------------------------- 2. 重排
anchor = children[end]
for block in sequence:
    for element in block["elements"]:
        anchor.addprevious(element)

# ---------------------------------------------------------------- 3. 标题改号
for paragraph in doc.paragraphs:
    if not paragraph.style.name.startswith("Heading"):
        continue
    text = paragraph.text.strip()
    if not text.startswith("5."):
        continue
    new_text = rewrite(text)
    if new_text != text:
        paragraph.runs[0].text = new_text
        for run in paragraph.runs[1:]:
            run.text = ""

# 原 5.11 降为子节：H2 → H3，其 H3 → H4
for paragraph in doc.paragraphs:
    text = paragraph.text.strip()
    if text.startswith("5.7.2 删除验证"):
        paragraph.style = doc.styles["Heading 3"]
    elif re.match(r"^5\.7\.2\.\d+ ", text):
        paragraph.style = doc.styles["Heading 4"]

# 插入 5.7.1 标题
target = None
for paragraph in doc.paragraphs:
    if paragraph.style.name == "Heading 2" and paragraph.text.strip().startswith("5.7 实验四"):
        target = paragraph
        break
if target is None:
    raise SystemExit("未找到 5.7 标题")

sub = doc.add_paragraph("5.7.1 六项判定与篡改检出", style="Heading 3")
target._p.addnext(sub._p)

# ---------------------------------------------------------------- 4. 正文交叉引用
for paragraph in doc.paragraphs:
    if paragraph.style.name.startswith("Heading"):
        continue
    text = paragraph.text
    new_text = rewrite(text)
    if new_text != text:
        paragraph.runs[0].text = new_text
        for run in paragraph.runs[1:]:
            run.text = ""

for table in doc.tables:
    for row in table.rows:
        for cell in row.cells:
            for paragraph in cell.paragraphs:
                text = paragraph.text
                new_text = rewrite(text)
                if new_text != text:
                    paragraph.runs[0].text = new_text
                    for run in paragraph.runs[1:]:
                        run.text = ""

# ---------------------------------------------------------------- 5. 题注重排
for prefix in ("表", "图"):
    pattern = re.compile(r"^%s\s*5-\d+\s*" % prefix)
    count = 0
    for paragraph in doc.paragraphs:
        text = paragraph.text.strip()
        if not pattern.match(text):
            continue
        rest = pattern.sub("", text)
        count += 1
        paragraph.runs[0].text = "%s 5-%d %s" % (prefix, count, rest)
        for run in paragraph.runs[1:]:
            run.text = ""
    print(prefix, "题注:", count)

target_path = OUT
try:
    doc.save(str(target_path))
except PermissionError:
    target_path = ALT
    doc.save(str(target_path))
    print("目标被占用，另存:", target_path.name)

# ---------------------------------------------------------------- 6. 校验
final = Document(str(target_path))
print("\n--- 结构 ---")
for paragraph in final.paragraphs:
    text = paragraph.text.strip()
    if paragraph.style.name.startswith("Heading") and text.startswith("5."):
        print("  " * (int(paragraph.style.name.split()[-1]) - 1) + text[:52])
print("tables", len(final.tables), "figures", len(final.inline_shapes), "->", target_path.name)
