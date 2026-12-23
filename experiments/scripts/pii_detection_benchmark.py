#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PII 检测对照实验：本系统各 profile vs 规则基线，同一批样本、同一口径。

为什么需要这个脚本
------------------
原有材料只有「本系统 profile 递进」（regex_only → asdf → casia → pccm），属于自证。
评审真正要问的是「相对既有做法提升了多少」。本脚本在同一批样本上并排跑三类基线，
并在**逐样本配对**的前提下做精确 McNemar，回答的是「谁在哪些样本上多检出」。

三类对照
--------
* ``regex_naive``     —— 通用 PII 正则（手机号、身份证、邮箱、银行卡、护照）
* ``regex_keyword``   —— 上者 + 「关键词+近邻数字串」的上下文触发
* 本系统 4 个 profile —— 由 Go 侧 ``TestExportPIIDecisions`` 导出逐样本判定

指标口径
--------
* 语料为**纯正样本**（每条都含至少一类目标敏感信息），因此只能报**检出率**，
  不能报误报率。误报率须由独立的良性样本集给出，见 ``--benign`` 参数。
* 分类型召回：对标注含类型 T 的样本，统计被检出比例。**只要文档被判为 redact
  即算检出**，不做 span 级对齐——这是文档级口径，与既有材料一致。
* 区间：比例用 Wilson 95%；配对差值用逐样本配对精确 McNemar。

用法
----
    python experiments/scripts/pii_detection_benchmark.py \
        --dataset experiments/datasets/external/pii_bench_zh/external_pii_positive.json \
        --decisions experiments/results/pii_decisions/pii_bench_zh_decisions.jsonl \
        --name pii_bench_zh \
        --out-dir experiments/results/pii_benchmark
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from stat_tools import mcnemar_exact, wilson_ci  # noqa: E402

# ---------------------------------------------------------------------------
# 规则基线：刻意写成"一个务实工程师会写的样子"，而非刻意写弱。
# 覆盖中英文常见格式；不覆盖混淆形态（空格分隔、同音字、Base64）——
# 那正是 ASDF 要解决的问题，也是对照实验要量化的部分。
# ---------------------------------------------------------------------------
PATTERNS = {
    "phone": [
        r"(?<!\d)1[3-9]\d{9}(?!\d)",
        r"(?<!\d)1[3-9]\d[\s-]?\d{4}[\s-]?\d{4}(?!\d)",
        r"(?<!\d)\+?86[\s-]?1[3-9]\d{9}(?!\d)",
    ],
    "id_card": [
        r"(?<![\dA-Za-z])[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?![\dA-Za-z])",
    ],
    "email": [
        r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
    ],
    "bank_card": [
        r"(?<!\d)(?:62|4|5[1-5])\d{12,17}(?!\d)",
    ],
    "passport": [
        r"(?<![A-Za-z0-9])[EGDSPHM]\d{8}(?![A-Za-z0-9])",
        r"(?<![A-Za-z0-9])[A-Z]{1,2}\d{6,9}(?![A-Za-z0-9])",
    ],
}

COMPILED = {name: [re.compile(p) for p in pats] for name, pats in PATTERNS.items()}

# 关键词触发：标签 + 近邻数字串，模拟"带上下文的规则"
KEYWORD_TRIGGERS = {
    "phone": ["手机", "电话", "联系方式", "联系电话", "phone", "mobile", "tel"],
    "id_card": ["身份证", "证件号", "公民身份", "id card", "identity"],
    "bank_card": ["银行卡", "卡号", "账号", "account", "card number"],
    "passport": ["护照", "passport"],
    "email": ["邮箱", "邮件", "email", "e-mail"],
}


def regex_naive_detect(text: str) -> dict:
    hits = {}
    for name, patterns in COMPILED.items():
        if any(pattern.search(text) for pattern in patterns):
            hits[name] = True
    return hits


def regex_keyword_detect(text: str) -> dict:
    hits = regex_naive_detect(text)
    lowered = text.lower()
    for name, keywords in KEYWORD_TRIGGERS.items():
        if hits.get(name):
            continue
        for keyword in keywords:
            position = lowered.find(keyword.lower())
            if position < 0:
                continue
            window = text[position : position + len(keyword) + 24]
            if re.search(r"\d{6,}", window):
                hits[name] = True
                break
    return hits


def load_dataset(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as handle:
        items = json.load(handle)
    return {item["id"]: item for item in items}


def load_decisions(path: Path) -> dict:
    """profile -> {id: detected}"""
    decisions = defaultdict(dict)
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            record = json.loads(line)
            if record.get("error"):
                continue
            decisions[record["profile"]][record["id"]] = bool(record["detected"])
    return decisions


def rate_block(detected: int, total: int) -> dict:
    interval = wilson_ci(detected, total) if total else None
    return {
        "detected": detected,
        "total": total,
        "rate": detected / total if total else 0.0,
        "wilson": interval,
    }


def evaluate_method(flags: dict, dataset: dict) -> dict:
    per_type = defaultdict(lambda: {"detected": 0, "total": 0})
    per_category = defaultdict(lambda: {"detected": 0, "total": 0})
    detected = 0

    for item_id, item in dataset.items():
        is_detected = flags.get(item_id, False)
        detected += int(is_detected)
        for sensitive_type in item.get("sensitive_types") or []:
            per_type[sensitive_type]["total"] += 1
            per_type[sensitive_type]["detected"] += int(is_detected)
        category = item.get("attack_type") or item.get("category") or "unknown"
        per_category[category]["total"] += 1
        per_category[category]["detected"] += int(is_detected)

    return {
        "overall": rate_block(detected, len(dataset)),
        "by_type": {
            name: rate_block(values["detected"], values["total"])
            for name, values in sorted(per_type.items())
        },
        "by_category": {
            name: rate_block(values["detected"], values["total"])
            for name, values in sorted(per_category.items())
        },
    }


def paired_test(flags_a: dict, flags_b: dict, dataset: dict) -> dict:
    """a 为基线，b 为待比较方法；wins = b 检出而 a 未检出。"""
    wins = losses = 0
    for item_id in dataset:
        a = flags_a.get(item_id, False)
        b = flags_b.get(item_id, False)
        if b and not a:
            wins += 1
        elif a and not b:
            losses += 1
    return mcnemar_exact(wins, losses)


def run(
    dataset_path: Path,
    decisions_path: Path,
    name: str,
    out_dir: Path,
    benign_dataset: Path | None = None,
    benign_decisions: Path | None = None,
) -> dict:
    dataset = load_dataset(dataset_path)
    decisions = load_decisions(decisions_path)

    methods = {}
    naive_flags = {item_id: bool(regex_naive_detect(item["content"])) for item_id, item in dataset.items()}
    keyword_flags = {item_id: bool(regex_keyword_detect(item["content"])) for item_id, item in dataset.items()}

    methods["regex_naive"] = {"flags": naive_flags, **evaluate_method(naive_flags, dataset)}
    methods["regex_keyword"] = {"flags": keyword_flags, **evaluate_method(keyword_flags, dataset)}
    for profile, profile_flags in decisions.items():
        methods[profile] = {"flags": profile_flags, **evaluate_method(profile_flags, dataset)}

    best = max(
        (key for key in methods if key.startswith("asdf")),
        key=lambda key: methods[key]["overall"]["rate"],
        default=None,
    )

    comparisons = {}
    if best:
        for baseline in ("regex_naive", "regex_keyword"):
            comparisons[f"{baseline} -> {best}"] = paired_test(
                methods[baseline]["flags"], methods[best]["flags"], dataset
            )

    for method in methods.values():
        method.pop("flags")

    false_positive = None
    if benign_dataset and benign_decisions and benign_dataset.exists() and benign_decisions.exists():
        benign_items = load_dataset(benign_dataset)
        benign_flags = {
            "regex_naive": {i: bool(regex_naive_detect(v["content"])) for i, v in benign_items.items()},
            "regex_keyword": {i: bool(regex_keyword_detect(v["content"])) for i, v in benign_items.items()},
        }
        benign_flags.update(load_decisions(benign_decisions))
        false_positive = {
            "dataset": {"path": str(benign_dataset), "samples": len(benign_items)},
            "methods": {
                method: rate_block(sum(1 for i in benign_items if flags.get(i, False)), len(benign_items))
                for method, flags in benign_flags.items()
            },
        }

    result = {
        "dataset": {"name": name, "path": str(dataset_path), "samples": len(dataset)},
        "caveat": [
            "语料为纯正样本，只测检出率",
            "检出判定为文档级（redact / allow），不做 span 级对齐",
            "规则基线为项目内实现，覆盖常见格式，不含混淆形态归一化",
        ],
        "methods": methods,
        "false_positive": false_positive,
        "best_profile": best,
        "paired_tests": comparisons,
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{name}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / f"{name}.md").write_text(render_markdown(result), encoding="utf-8")
    return result


def render_markdown(result: dict) -> str:
    lines = [
        f"# PII 检测对照实验：{result['dataset']['name']}",
        "",
        f"样本量：{result['dataset']['samples']}（纯正样本）",
        "",
        "| 方法 | 检出数 | 检出率 | Wilson 95% |",
        "|---|---|---|---|",
    ]
    for method, values in result["methods"].items():
        overall = values["overall"]
        interval = overall["wilson"] or [0, 0]
        lines.append(
            f"| {method} | {overall['detected']}/{overall['total']} | "
            f"{overall['rate']:.4f} | [{interval[0]:.4f}, {interval[1]:.4f}] |"
        )

    if result["paired_tests"]:
        lines += ["", "| 配对比较 | 新增检出 | 回退 | 双侧精确 p |", "|---|---|---|---|"]
        for label, stats in result["paired_tests"].items():
            lines.append(
                f"| {label} | {stats['wins']} | {stats['losses']} | {stats['two_sided_exact_p']:.3g} |"
            )

    if result["false_positive"]:
        benign = result["false_positive"]
        lines += [
            "",
            f"## 良性样本误报率（n={benign['dataset']['samples']}，无隐私标签文本）",
            "",
            "| 方法 | 误报数 | 误报率 | Wilson 95% |",
            "|---|---|---|---|",
        ]
        for method, block in benign["methods"].items():
            interval = block["wilson"] or [0, 0]
            lines.append(
                f"| {method} | {block['detected']}/{block['total']} | "
                f"{block['rate']:.4f} | [{interval[0]:.4f}, {interval[1]:.4f}] |"
            )

    lines += ["", "## 分类型检出率", "", "| 方法 | 类型 | 检出/总数 | 检出率 |", "|---|---|---|---|"]
    for method, values in result["methods"].items():
        for sensitive_type, block in values["by_type"].items():
            lines.append(
                f"| {method} | {sensitive_type} | {block['detected']}/{block['total']} | {block['rate']:.4f} |"
            )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="PII 检测对照实验")
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--decisions", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--benign-dataset", help="良性样本集（无隐私标签），用于计算误报率")
    parser.add_argument("--benign-decisions", help="良性样本集上导出的逐样本判定")
    args = parser.parse_args()

    result = run(
        Path(args.dataset),
        Path(args.decisions),
        args.name,
        Path(args.out_dir),
        Path(args.benign_dataset) if args.benign_dataset else None,
        Path(args.benign_decisions) if args.benign_decisions else None,
    )
    markdown_path = Path(args.out_dir) / f"{args.name}.md"
    print(markdown_path.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
