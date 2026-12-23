# -*- coding: utf-8 -*-
"""把多模态脱敏测试（原 5.13）并入实验二，改为 5.4.2。

理由：CASIA 在报告中宣称覆盖文本、图像与语音，但图像/语音的验证长期挂在
章节末尾，读者读到实验二时看不到这部分证据。本次整体迁移，并顺延后续编号。

正文无“表 5-x / 图 5-x”形式的交叉引用（已核验为 0 处），因此只需重排题注。
"""

from __future__ import annotations

import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document
from docx.text.paragraph import Paragraph

DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值-多模态-收敛版.docx")
doc = Document(str(DOCX))
body = doc.element.body


def paragraph_text(element) -> str:
    if element.tag.split("}")[-1] != "p":
        return ""
    return Paragraph(element, doc).text.strip()


# ---------------------------------------------------------------- 1. 定位区块
children = list(body.iterchildren())
start_index = end_index = target_index = None
for index, element in enumerate(children):
    text = paragraph_text(element)
    if text.startswith("5.13 多模态脱敏测试"):
        start_index = index
    elif text.startswith("5.14 实验结论与局限"):
        end_index = index
    elif text.startswith("5.5 实验三"):
        target_index = index

if None in (start_index, end_index, target_index):
    raise SystemExit("定位失败: %s %s %s" % (start_index, end_index, target_index))

block = children[start_index:end_index]
target = children[target_index]
print("待迁移元素:", len(block))

# ---------------------------------------------------------------- 2. 迁移
for element in block:
    target.addprevious(element)

# ---------------------------------------------------------------- 3. 章节改号
SUB = {
    "5.13.1": "5.4.2.1",
    "5.13.2": "5.4.2.2",
    "5.13.3": "5.4.2.3",
    "5.13.4": "5.4.2.4",
    "5.13.5": "5.4.2.5",
}
changed = []
for paragraph in doc.paragraphs:
    text = paragraph.text.strip()
    if not paragraph.style.name.startswith("Heading"):
        continue
    new_text = None
    new_style = None
    if text.startswith("5.13 多模态脱敏测试"):
        new_text = "5.4.2 多模态脱敏：图像与语音"
        new_style = "Heading 3"
    elif text.startswith("5.14 实验结论与局限"):
        new_text = "5.13 实验结论与局限"
        new_style = "Heading 2"
    elif text.startswith("5.4 实验二：敏感信息检测与规则基线对比"):
        new_text = "5.4 实验二：敏感信息检测与脱敏对比"
    else:
        for old, new in SUB.items():
            if text.startswith(old):
                new_text = new + text[len(old):]
                new_style = "Heading 4"
                break
    if new_text:
        paragraph.runs[0].text = new_text
        for run in paragraph.runs[1:]:
            run.text = ""
        if new_style:
            paragraph.style = doc.styles[new_style]
        changed.append(new_text)

print("改号:", len(changed))
for item in changed:
    print("  ", item)

# ---------------------------------------------------------------- 4. 题注重排
def renumber(prefix: str) -> int:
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
    return count


tables = renumber("表")
figures = renumber("图")
print("表题注:", tables, "图题注:", figures)

doc.save(str(DOCX))

# ---------------------------------------------------------------- 5. 校验
check = Document(str(DOCX))
print("--- 章节顺序 ---")
for paragraph in check.paragraphs:
    if paragraph.style.name.startswith("Heading") and paragraph.text.strip().startswith("5."):
        print("  ", paragraph.style.name[-1], paragraph.text.strip())
print("tables", len(check.tables), "figures", len(check.inline_shapes))
