# -*- coding: utf-8 -*-
"""优化前后对比：检出率、误报率、变化幅度与配对显著性。

输入是同一批样本在两个版本下的逐样本判定（`TestExportPIIDecisions` 产物），
因此可以做逐样本配对检验，而不是只比较两个点估计。

用法：
  python experiments/scripts/compare_optimization.py \
      --before <dir> --after <dir> --out experiments/results/optimization_compare

目录内需包含：
  pii_bench_zh_decisions.jsonl
  ai4privacy_en_decisions.jsonl
  ai4privacy_en_benign_decisions.jsonl
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from stat_tools import mcnemar_exact, wilson_ci

PROFILES = ["regex_only", "asdf", "asdf_casia", "asdf_casia_pccm"]

CORPORA = [
    ("zh_positive", "pii_bench_zh_decisions.jsonl", "中文正样本", 6677),
    ("en_positive", "ai4privacy_en_decisions.jsonl", "英文正样本", 14177),
    ("en_benign", "ai4privacy_en_benign_decisions.jsonl", "英文良性样本", 3482),
]


def load(path: Path) -> dict:
    """返回 profile -> {id: detected}。"""
    table: dict = defaultdict(dict)
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            record = json.loads(line)
            if record.get("error"):
                continue
            table[record["profile"]][record["id"]] = bool(record["detected"])
    return table


def summarise(before: dict, after: dict) -> dict:
    result = {}
    for profile in PROFILES:
        if profile not in before or profile not in after:
            continue
        ids = sorted(set(before[profile]) & set(after[profile]))
        n = len(ids)
        wins = sum(1 for i in ids if after[profile][i] and not before[profile][i])
        losses = sum(1 for i in ids if before[profile][i] and not after[profile][i])
        before_hits = sum(1 for i in ids if before[profile][i])
        after_hits = sum(1 for i in ids if after[profile][i])
        before_rate = before_hits / n
        after_rate = after_hits / n
        delta = after_rate - before_rate
        before_ci = wilson_ci(before_hits, n)
        after_ci = wilson_ci(after_hits, n)
        test = mcnemar_exact(wins, losses)
        result[profile] = {
            "n": n,
            "before": {"hits": before_hits, "rate": before_rate, "wilson": before_ci},
            "after": {"hits": after_hits, "rate": after_rate, "wilson": after_ci},
            "delta_pp": delta * 100,
            "relative_pct": (delta / before_rate * 100) if before_rate else None,
            "mcnemar": {"gains": wins, "losses": losses, "p": test.get("two_sided_exact_p")},
        }
    return result


def render(payload: dict) -> str:
    lines = ["# 优化前后对比（逐样本配对）", ""]
    for key, entry in payload.items():
        lines += [f"## {entry['label']}（n={entry['samples']}）", ""]
        lines.append("| profile | 优化前 | 优化后 | Δ pp | 相对变化 | 新增/回退 | 配对 p |")
        lines.append("|---|---|---|---|---|---|---|")
        for profile, stats in entry["profiles"].items():
            before = stats["before"]
            after = stats["after"]
            relative = "—" if stats["relative_pct"] is None else f"{stats['relative_pct']:+.2f}%"
            p = stats["mcnemar"]["p"]
            p_text = "—" if p is None else f"{p:.3g}"
            lines.append(
                f"| {profile} | {before['hits']}/{stats['n']} = {before['rate']:.4f} "
                f"| {after['hits']}/{stats['n']} = {after['rate']:.4f} "
                f"| {stats['delta_pp']:+.2f} | {relative} "
                f"| +{stats['mcnemar']['gains']} / -{stats['mcnemar']['losses']} | {p_text} |"
            )
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--before", required=True)
    parser.add_argument("--after", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    before_dir = Path(args.before)
    after_dir = Path(args.after)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    payload = {}
    for key, filename, label, samples in CORPORA:
        before_path = before_dir / filename
        after_path = after_dir / filename
        if not before_path.exists() or not after_path.exists():
            print(f"skip {key}: missing file")
            continue
        payload[key] = {
            "label": label,
            "samples": samples,
            "profiles": summarise(load(before_path), load(after_path)),
        }

    (out_dir / "optimization_compare.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    markdown = render(payload)
    (out_dir / "optimization_compare.md").write_text(markdown, encoding="utf-8")
    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
