"""把 Markdown 计划导出为 docx。

只支持计划文档用到的子集：标题（#/##/###）、表格、有序/无序列表、引用块、段落。
不引入额外依赖，保持与项目其余 docx 生成脚本一致的风格。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SOURCE = ROOT / "docs" / "competition" / "实验计划-20261104.md"
DEFAULT_TARGET = ROOT / "docs" / "competition" / "实验计划-20261104.docx"

# 允许通过命令行覆盖输入输出，便于把同一套排版复用到其他 Markdown 章节。
SOURCE = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_SOURCE
TARGET = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_TARGET

ACCENT = RGBColor(0x1F, 0x3A, 0x5F)


def split_row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def is_divider(line: str) -> bool:
    return bool(re.fullmatch(r"\|[\s:\-|]+\|", line.strip()))


def style_document(document: Document) -> None:
    normal = document.styles["Normal"]
    normal.font.name = "微软雅黑"
    normal.font.size = Pt(10.5)
    normal.paragraph_format.line_spacing = 1.35
    normal.paragraph_format.space_after = Pt(4)
    for name, size in (("Heading 1", 18), ("Heading 2", 14), ("Heading 3", 12)):
        style = document.styles[name]
        style.font.name = "微软雅黑"
        style.font.size = Pt(size)
        style.font.color.rgb = ACCENT
        style.font.bold = True


def add_table(document: Document, rows: list[list[str]]) -> None:
    header, body = rows[0], rows[1:]
    table = document.add_table(rows=1, cols=len(header))
    table.style = "Light Grid Accent 1"
    table.autofit = True
    for index, text in enumerate(header):
        cell = table.rows[0].cells[index]
        cell.text = ""
        run = cell.paragraphs[0].add_run(text)
        run.bold = True
        run.font.size = Pt(9)
    for row in body:
        cells = table.add_row().cells
        for index, text in enumerate(row[: len(header)]):
            cells[index].text = ""
            run = cells[index].paragraphs[0].add_run(text)
            run.font.size = Pt(9)
    document.add_paragraph()


def convert() -> None:
    lines = SOURCE.read_text(encoding="utf-8").splitlines()
    document = Document()
    style_document(document)

    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()

        if not stripped:
            index += 1
            continue

        if stripped.startswith("|"):
            block = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                if not is_divider(lines[index]):
                    block.append(split_row(lines[index]))
                index += 1
            if block:
                add_table(document, block)
            continue

        if stripped.startswith("### "):
            document.add_heading(stripped[4:], level=3)
        elif stripped.startswith("## "):
            document.add_heading(stripped[3:], level=2)
        elif stripped.startswith("# "):
            title = document.add_heading(stripped[2:], level=1)
            title.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif stripped.startswith("> "):
            paragraph = document.add_paragraph(stripped[2:])
            paragraph.paragraph_format.left_indent = Pt(18)
            for run in paragraph.runs:
                run.italic = True
                run.font.color.rgb = RGBColor(0x55, 0x55, 0x55)
        elif re.match(r"^[-*] ", stripped):
            document.add_paragraph(stripped[2:], style="List Bullet")
        elif re.match(r"^\d+\. ", stripped):
            document.add_paragraph(re.sub(r"^\d+\. ", "", stripped), style="List Number")
        else:
            document.add_paragraph(stripped)
        index += 1

    document.save(TARGET)
    print("已写入 %s" % TARGET)


if __name__ == "__main__":
    convert()
