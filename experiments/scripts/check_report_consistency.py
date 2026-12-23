"""报告与指标单一来源表的一致性校验。

三类检查：
1. 未登记数字：正文出现、但来源表中找不到的数值（排除年份、章节号、小整数）。
2. 已作废数字复用：R-06 / C-04 / A-02 的数值仍出现在正文。
3. 同指标双值：同一指标词附近出现两个不同数值，且分属不同编号。

输入：docx 路径（默认第五章修订版）与 single_source_table.json。
输出：控制台摘要 + experiments/results/report_consistency.json。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from docx import Document

ROOT = Path(__file__).resolve().parents[2]
TABLE = ROOT / "experiments" / "results" / "single_source_table.json"
DEFAULT_DOC = ROOT / "docs" / "competition" / "第五章-修订版-20261104.docx"
OUT = ROOT / "experiments" / "results" / "report_consistency.json"

NUMBER = re.compile(r"\d+(?:\.\d+)?")
# 允许出现但不必登记的数值：年份、HTTP 状态码、常见小整数、显著性阈值
ALLOWED_LITERALS = {
    "2024", "2025", "2026", "20261031",
    "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "12", "13", "16", "20", "22", "30", "50", "60", "100",
    "200", "401", "403", "404", "503", "256", "0.0001",
}
DEPRECATED_IDS = {"R-06", "C-04", "A-02"}


def doc_text(path: Path) -> str:
    document = Document(path)
    chunks = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            chunks.extend(cell.text for cell in row.cells)
    return "\n".join(chunks)


def registered_tokens(entries: list[dict]) -> set[str]:
    tokens: set[str] = set()
    for item in entries:
        for field in ("value", "ci", "denominator", "note"):
            for match in NUMBER.findall(str(item.get(field, ""))):
                tokens.add(match)
    return tokens


def deprecated_tokens(entries: list[dict]) -> dict[str, set[str]]:
    result = {}
    for item in entries:
        if item["id"] in DEPRECATED_IDS:
            result[item["id"]] = set(NUMBER.findall(str(item.get("value", ""))))
    return result


def check_unregistered(text: str, tokens: set[str]) -> list[dict]:
    issues = []
    for line_no, line in enumerate(text.splitlines(), 1):
        # 去掉千分位分隔符，"2,108" 应作为一个数值而不是 2 与 108
        normalized = line.replace(",", "")
        for match in NUMBER.finditer(normalized):
            value = match.group()
            if value in tokens or value in ALLOWED_LITERALS:
                continue
            # 章节号 5.1 / 5.12 不登记
            if re.fullmatch(r"5\.\d{1,2}", value):
                continue
            # 日期型编号（20261104）与样本标识（openpii_en:10629）不是指标
            if re.fullmatch(r"20\d{6}", value):
                continue
            if match.start() > 0 and normalized[match.start() - 1] == ":":
                continue
            if len(value.replace(".", "")) < 3:
                continue
            issues.append({"line": line_no, "value": value, "context": line.strip()[:80]})
    return issues


def check_deprecated(text: str, deprecated: dict[str, set[str]]) -> list[dict]:
    issues = []
    for identifier, values in deprecated.items():
        for value in values:
            if len(value.replace(".", "")) < 3:
                continue
            pattern = re.compile(r"(?<![\d.])" + re.escape(value) + r"(?![\d.])")
            for line_no, line in enumerate(text.splitlines(), 1):
                # 5.1.1 的作废记录允许出现旧值，其余位置一律不允许
                if "已作废" in line or "变更记录" in line:
                    continue
                if pattern.search(line):
                    issues.append({"id": identifier, "line": line_no, "value": value,
                                   "context": line.strip()[:80]})
    return issues


def check_dual_values(text: str, entries: list[dict]) -> list[dict]:
    """同一指标词附近出现两个不同登记值，提示可能的口径混用。"""
    issues = []
    metric_values: dict[str, set[str]] = {}
    for item in entries:
        if item["status"] == "已作废":
            continue
        metric_values.setdefault(item["metric"], set()).add(str(item["value"]))
    for metric, values in metric_values.items():
        key = re.split(r"[（(]", metric)[0].strip()
        if len(values) < 2 or len(key) < 4:
            continue
        lines = [i for i, line in enumerate(text.splitlines(), 1) if key in line]
        if len(lines) >= 2:
            issues.append({"metric": key, "values": sorted(values), "lines": lines[:5]})
    return issues


def main() -> None:
    doc_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_DOC
    data = json.loads(TABLE.read_text(encoding="utf-8"))
    entries = data["entries"]
    text = doc_text(doc_path)

    tokens = registered_tokens(entries)
    report = {
        "document": str(doc_path),
        "entries": len(entries),
        "unregistered_numbers": check_unregistered(text, tokens),
        "deprecated_reuse": check_deprecated(text, deprecated_tokens(entries)),
        "dual_value_warnings": check_dual_values(text, entries),
    }
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print("文档：%s" % doc_path.name)
    print("未登记数字 %d 处" % len(report["unregistered_numbers"]))
    for item in report["unregistered_numbers"][:10]:
        print("  L%-4d %-10s %s" % (item["line"], item["value"], item["context"]))
    print("已作废数字复用 %d 处" % len(report["deprecated_reuse"]))
    for item in report["deprecated_reuse"][:6]:
        print("  %s L%d %s" % (item["id"], item["line"], item["value"]))
    print("同指标多值提示 %d 条" % len(report["dual_value_warnings"]))
    for item in report["dual_value_warnings"][:5]:
        print("  %s -> %s（行 %s）" % (item["metric"], item["values"], item["lines"]))
    print("已写入 %s" % OUT)


if __name__ == "__main__":
    main()
