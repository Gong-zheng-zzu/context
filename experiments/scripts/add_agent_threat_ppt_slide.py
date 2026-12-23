#!/usr/bin/env python3
"""Append the reproducible Agent Threat live result slide to a PPT copy."""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT = Path(r"D:\context\忆安智护(1).pptx")
DEFAULT_OUTPUT = Path(r"D:\context\忆安智护(1)-Agent威胁live补充版.pptx")
DEFAULT_CHART = ROOT / "experiments/results/reports/charts/agent_threat_live_dashboard.png"


def append_slide(input_path: Path, output_path: Path, chart_path: Path) -> None:
    if input_path.resolve() == output_path.resolve():
        raise ValueError("refusing to overwrite the source presentation")
    if not chart_path.exists():
        raise FileNotFoundError(chart_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(input_path, output_path)
    # PPT sources exported from Windows are often read-only; the versioned copy
    # must be writable before python-pptx repacks its ZIP package.
    output_path.chmod(0o666)
    presentation = Presentation(str(output_path))
    blank = presentation.slide_layouts[6]
    slide = presentation.slides.add_slide(blank)
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = RGBColor(8, 17, 31)
    slide.shapes.add_picture(str(chart_path), 0, 0, width=presentation.slide_width, height=presentation.slide_height)

    # Place the new evidence slide immediately after the existing experiment section.
    slide_id = presentation.slides._sldIdLst[-1]
    presentation.slides._sldIdLst.remove(slide_id)
    insert_at = min(17, len(presentation.slides._sldIdLst))
    presentation.slides._sldIdLst.insert(insert_at, slide_id)
    presentation.save(str(output_path))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--chart", type=Path, default=DEFAULT_CHART)
    args = parser.parse_args()
    append_slide(args.input, args.output, args.chart)
    print(args.output)


if __name__ == "__main__":
    main()
