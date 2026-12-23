"""把《第五章-修订版》并回策划书主文件，另存新版本。

做法：定位正文中"第五章"标题与"第六章"标题之间的全部内容，整体删除，
再按 Markdown 顺序重建段落、表格与插图。原文件不动，输出为新文件名。
"""

from __future__ import annotations

import re
from pathlib import Path

from docx import Document
from docx.shared import Inches, Pt

SOURCE_DOC = Path(r"d:/context/策划书 (2)-实验融合验收版-20261031.docx")
CHAPTER_MD = Path(r"d:/context/context-keeper-main/docs/competition/第五章-修订版-20261104.md")
FIG_DIR = Path(r"d:/context/context-keeper-main/docs/competition/figures")
TARGET_DOC = Path(r"d:/context/策划书 (2)-实验融合验收版-20261104.docx")

FIGURE_MAP = {
    "5.4.2": (FIG_DIR / "fig5-1-retrieval.png", "图 5-1　LoCoMo 分类型 Hit@5：系统与 BM25（n=495，受控初步）"),
    "5.5.2": (FIG_DIR / "fig5-2-pii.png", "图 5-2　文本 PII 两种口径并列展示：类型级与 span 级分母不同，不可互比"),
    "5.7.2": (FIG_DIR / "fig5-3-poison.png", "图 5-3　记忆投毒五层留出集的处置率与 95% 区间（留出集 C 未参与调参）"),
}


def body_elements(document):
    return list(document.element.body.iterchildren())


def paragraph_index(document, prefix: str, style: str | None = None) -> int:
    for index, paragraph in enumerate(document.paragraphs):
        text = paragraph.text.strip()
        if text.startswith(prefix) and (style is None or paragraph.style.name == style):
            return index
    raise SystemExit("未找到标题：%s" % prefix)


def remove_chapter(document, start_paragraph_index: int, end_paragraph_index: int) -> None:
    start_paragraph = document.paragraphs[start_paragraph_index]
    end_paragraph = document.paragraphs[end_paragraph_index]
    body = document.element.body
    started = False
    for child in list(body.iterchildren()):
        if child is start_paragraph._element:
            started = True
            # 原标题一并删除：新章节自带标题，否则会出现两个"第五章"
            body.remove(child)
            continue
        if child is end_paragraph._element:
            break
        if started:
            body.remove(child)


def split_row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def is_divider(line: str) -> bool:
    return bool(re.fullmatch(r"\|[\s:\-|]+\|", line.strip()))


def add_moved_paragraph(document, anchor, text: str, style: str = "Normal"):
    try:
        paragraph = document.add_paragraph(text, style=style)
    except KeyError:
        paragraph = document.add_paragraph(text)
    anchor.addprevious(paragraph._element)
    return paragraph


def convert(document, anchor) -> int:
    lines = CHAPTER_MD.read_text(encoding="utf-8").splitlines()
    tables = 0
    figure_anchor = None
    index = 0
    while index < len(lines):
        raw = lines[index]
        stripped = raw.strip()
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
                header, rows = block[0], block[1:]
                table = document.add_table(rows=1, cols=len(header))
                try:
                    table.style = "Table Grid"
                except KeyError:
                    pass
                for cell_index, text in enumerate(header):
                    cell = table.rows[0].cells[cell_index]
                    cell.text = ""
                    run = cell.paragraphs[0].add_run(text)
                    run.bold = True
                    run.font.size = Pt(9)
                for row in rows:
                    cells = table.add_row().cells
                    for cell_index, text in enumerate(row[: len(header)]):
                        cells[cell_index].text = ""
                        run = cells[cell_index].paragraphs[0].add_run(text)
                        run.font.size = Pt(9)
                anchor.addprevious(table._element)
                tables += 1
            continue

        if stripped.startswith("### "):
            add_moved_paragraph(document, anchor, stripped[4:], "Heading 3")
        elif stripped.startswith("## "):
            heading_text = stripped[3:]
            add_moved_paragraph(document, anchor, heading_text, "Heading 2")
            key = heading_text.split(" ")[0]
            if key in FIGURE_MAP:
                figure_anchor = figure_anchor or {}
        elif stripped.startswith("# "):
            # 并入主文件时去掉"（修订版）"后缀，标题与全书体例一致
            add_moved_paragraph(document, anchor, stripped[2:].replace("（修订版）", ""), "Heading 1")
        elif stripped.startswith("> "):
            paragraph = add_moved_paragraph(document, anchor, stripped[2:])
            for run in paragraph.runs:
                run.italic = True
                run.font.size = Pt(9)
        elif re.match(r"^[-*] ", stripped):
            add_moved_paragraph(document, anchor, stripped[2:], "List Bullet")
        else:
            add_moved_paragraph(document, anchor, stripped)
        index += 1
    return tables


def insert_figures(document, anchor) -> int:
    """按小节顺序在指定标题前插入插图。"""
    inserted = 0
    targets = {
        "5.5.2": FIGURE_MAP["5.5.2"],
        "5.4.2": FIGURE_MAP["5.4.2"],
        "5.7.2": FIGURE_MAP["5.7.2"],
    }
    for paragraph in list(document.paragraphs):
        for key, (image, caption) in list(targets.items()):
            if paragraph.text.strip().startswith(key) and paragraph.style.name.startswith("Heading"):
                holder = document.add_paragraph()
                holder.alignment = 1
                holder.add_run().add_picture(str(image), width=Inches(6.0))
                paragraph._element.addprevious(holder._element)
                note = document.add_paragraph(caption)
                note.alignment = 1
                for run in note.runs:
                    run.font.size = Pt(9)
                paragraph._element.addprevious(note._element)
                inserted += 1
                targets.pop(key)
                break
    return inserted


def main() -> None:
    document = Document(str(SOURCE_DOC))
    start = paragraph_index(document, "第五章", "Heading 1")
    end = paragraph_index(document, "第六章", "Heading 1")
    print("替换范围：第 %d 段 → 第 %d 段" % (start, end))
    remove_chapter(document, start, end)

    anchor_paragraph = None
    for paragraph in document.paragraphs:
        if paragraph.text.strip().startswith("第六章"):
            anchor_paragraph = paragraph
            break
    if anchor_paragraph is None:
        raise SystemExit("第六章锚点丢失")
    anchor = anchor_paragraph._element

    tables = convert(document, anchor)
    figures = insert_figures(document, anchor)
    document.save(str(TARGET_DOC))
    print("已写入 %s" % TARGET_DOC)
    print("表格 %d 张，插图 %d 张" % (tables, figures))


if __name__ == "__main__":
    main()
