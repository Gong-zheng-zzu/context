"""扫描 PPT 中需要修订的断言，输出精确位置（幻灯片/形状/段落）。"""

import sys
from pathlib import Path

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

PPTX = Path(r"C:/Users/宫正行/Desktop/忆安智护（最新版）（多动画）(3).pptx")
KEYS = ["40%", "69%", "100%", "DeID", "对角线", "幻觉", "全面领先", "500万", "200份",
        "500份", "3000条", "500条", "100轮", "冬眠", "物理隔离", "极低", "极高"]


def walk(shapes, slide_no, path):
    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            walk(shape.shapes, slide_no, path + [shape.shape_id])
            continue
        if getattr(shape, "has_table", False) and shape.has_table:
            for row_index, row in enumerate(shape.table.rows):
                for cell_index, cell in enumerate(row.cells):
                    text = cell.text.strip()
                    for key in KEYS:
                        if key in text:
                            print("P%02d | %s | table r%dc%d [%s] %s"
                                  % (slide_no, ">".join(map(str, path)) or "-", row_index,
                                     cell_index, key, text[:100]))
        if shape.has_text_frame:
            for para_index, paragraph in enumerate(shape.text_frame.paragraphs):
                text = "".join(run.text for run in paragraph.runs).strip()
                if not text:
                    continue
                for key in KEYS:
                    if key in text:
                        print("P%02d | %s | p%d [%s] %s"
                              % (slide_no, ">".join(map(str, path)) or "-", para_index, key, text[:110]))
                        break


def main() -> None:
    presentation = Presentation(str(PPTX))
    print("slides", len(presentation.slides))
    for index, slide in enumerate(presentation.slides, 1):
        walk(slide.shapes, index, [])


if __name__ == "__main__":
    main()
