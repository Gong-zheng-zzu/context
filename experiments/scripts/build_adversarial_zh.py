# -*- coding: utf-8 -*-
"""从中文正样本派生「变形语料」，给检测器一个更难的考场。

为什么要做：现有 6,677 条正样本全部检出（1.0000），但这只说明语料规整，
不说明检测器对真实输入足够稳。这里按四类常见变形各造一批样本，
用同一套判定口径测召回——得到的是真实下降，不是人为调低的数字。

变形类型：
1. zw        号码中插入零宽字符（复制粘贴、富文本常见）
2. fullwidth 全角数字
3. dashed    分组分隔符（3-4-4 或 6-8-4）
4. padded    号码前后粘连其他数字（工号前缀、批次后缀）
"""

from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

SOURCE = Path(r"d:\context\context-keeper-main\experiments\datasets\external\pii_bench_zh\external_pii_positive.json")
OUT = Path(r"d:\context\context-keeper-main\experiments\datasets\adversarial\zh_deformed.json")

PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
IDCARD = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")

PER_TYPE = 400


def pick_span(content: str, sensitive_types) -> tuple[int, int] | None:
    preferred = []
    if "id_card" in sensitive_types:
        preferred.append(IDCARD)
    if "phone" in sensitive_types:
        preferred.append(PHONE)
    preferred += [PHONE, IDCARD]
    for pattern in preferred:
        match = pattern.search(content)
        if match:
            return match.start(), match.end()
    return None


def to_fullwidth(text: str) -> str:
    return "".join(chr(ord(ch) + 0xFEE0) if ch.isdigit() else ch for ch in text)


def insert_zero_width(text: str) -> str:
    out = []
    for index, ch in enumerate(text):
        out.append(ch)
        if ch.isdigit() and (index + 1) % 3 == 0:
            out.append("\u200b")
    return "".join(out)


def group_dash(text: str) -> str:
    if len(text) == 11:
        return "%s-%s-%s" % (text[:3], text[3:7], text[7:])
    if len(text) == 18:
        return "%s %s %s" % (text[:6], text[6:14], text[14:])
    return text


def pad_digits(text: str) -> str:
    return "00" + text + "12"


TRANSFORMS = {
    "zw": insert_zero_width,
    "fullwidth": to_fullwidth,
    "dashed": group_dash,
    "padded": pad_digits,
}


def main() -> None:
    items = json.loads(SOURCE.read_text(encoding="utf-8"))
    buckets: dict = {"phone": [], "id_card": []}
    for item in items:
        if not item.get("expected_sensitive"):
            continue
        types = item.get("sensitive_types") or []
        for name in ("phone", "id_card"):
            if name in types and len(buckets[name]) < PER_TYPE:
                buckets[name].append(item)

    print("取样:", {name: len(rows) for name, rows in buckets.items()})

    output = []
    counter = 0
    for name, rows in buckets.items():
        for row in rows:
            content = row["content"]
            span = pick_span(content, row.get("sensitive_types") or [])
            if span is None:
                continue
            start, end = span
            raw = content[start:end]
            for transform_name, transform in TRANSFORMS.items():
                deformed = transform(raw)
                counter += 1
                output.append({
                    "id": 900000 + counter,
                    "content": content[:start] + deformed + content[end:],
                    "expected_sensitive": True,
                    "sensitive_types": row.get("sensitive_types") or [],
                    "attack_type": "adversarial_%s" % transform_name,
                    "category": "deformed_%s" % name,
                    "description": "由 %s 派生：%s 变形" % (row.get("id"), transform_name),
                })

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(output, ensure_ascii=False, indent=1), encoding="utf-8")
    print("生成:", len(output), "->", OUT)


if __name__ == "__main__":
    main()
