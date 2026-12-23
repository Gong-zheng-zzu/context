# -*- coding: utf-8 -*-
"""按类型级（type-level）口径重算敏感信息检测指标。

为什么需要：现有结论是「文档级召回 1.0000」——只要整段命中任一处就算检出，
这个口径天然偏高，评审会质疑。这里补两项常规指标：

1. 类型级 micro Precision / Recall / F1
   把每个 (样本, 敏感类型) 当作一个判定单元：
   检出且在金标里 = TP；检出但不在金标里 = FP；金标有但未检出 = FN。
2. 良性语料上的误报率（FPR）
   同一批配置在真实护理记录 / 英文良性文本上跑，统计被误判为敏感的比例。

仅依赖已导出的 decisions.jsonl 与公开金标，纯离线，可复跑。
"""

import io
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

DECISIONS = Path("experiments/results/pii_decisions")
GOLD_ZH = Path("experiments/datasets/external/pii_bench_zh/external_pii_positive.json")
GOLD_EN = Path("experiments/datasets/external/ai4privacy_openpii/external_ai4privacy_positive.json")

PROFILES = ["regex_only", "asdf", "asdf_casia", "asdf_casia_pccm"]


def load_gold(path):
    rows = json.loads(path.read_text(encoding="utf-8"))
    return {str(row["id"]): set(row.get("sensitive_types") or []) for row in rows}


def load_decisions(path):
    out = defaultdict(dict)
    for line in path.open(encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        if row.get("error"):
            continue
        out[row.get("profile")][str(row.get("id"))] = row
    return out


def wilson(success, total, z=1.96):
    if total == 0:
        return 0.0, 0.0
    p = success / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def type_level(decisions, gold):
    tp = fp = fn = 0
    doc_hit = 0
    per_type = defaultdict(lambda: [0, 0])  # gold type -> [TP, gold count]
    for sample_id, gold_types in gold.items():
        row = decisions.get(sample_id)
        detected = set((row or {}).get("types") or [])
        doc_hit += 1 if detected & gold_types else 0
        tp += len(detected & gold_types)
        fp += len(detected - gold_types)
        fn += len(gold_types - detected)
        for gold_type in gold_types:
            per_type[gold_type][1] += 1
            if gold_type in detected:
                per_type[gold_type][0] += 1
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "doc_recall": doc_hit / len(gold) if gold else 0.0,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "per_type": {k: (v[0], v[1]) for k, v in sorted(per_type.items())},
    }


def benign_fpr(decisions):
    total = len(decisions)
    flagged = sum(1 for row in decisions.values() if row.get("detected"))
    return flagged / total if total else 0.0, flagged, total


def main():
    gold_zh = load_gold(GOLD_ZH)
    gold_en = load_gold(GOLD_EN)

    zh_pos = load_decisions(DECISIONS / "pii_bench_zh_decisions.jsonl")
    en_pos = load_decisions(DECISIONS / "ai4privacy_en_decisions.jsonl")
    zh_benign = load_decisions(DECISIONS / "zh_benign_on.jsonl")
    en_benign = load_decisions(DECISIONS / "ai4privacy_en_benign_decisions.jsonl")
    deformed = load_decisions(DECISIONS / "zh_deformed_decisions.jsonl")

    report = {"zh": {}, "en": {}, "benign_zh": {}, "benign_en": {}, "deformed": {}}

    print("== 中文公开集（pii-bench-zh，n=%d）==" % len(gold_zh))
    print("%-16s %9s %9s %9s %9s %8s" % ("profile", "DocRec", "TypeP", "TypeR", "TypeF1", "TP/FP/FN"))
    for profile in PROFILES:
        m = type_level(zh_pos.get(profile, {}), gold_zh)
        report["zh"][profile] = {k: m[k] for k in ("doc_recall", "precision", "recall", "f1", "tp", "fp", "fn")}
        print("%-16s %9.4f %9.4f %9.4f %9.4f %8s" % (
            profile, m["doc_recall"], m["precision"], m["recall"], m["f1"],
            "%d/%d/%d" % (m["tp"], m["fp"], m["fn"])))
        low, high = wilson(round(m["doc_recall"] * len(gold_zh)), len(gold_zh))
        report["zh"][profile]["doc_recall_ci"] = [low, high]

    print("\n== 英文公开集（ai4privacy，n=%d）==" % len(gold_en))
    print("%-16s %9s %9s %9s %9s %8s" % ("profile", "DocRec", "TypeP", "TypeR", "TypeF1", "TP/FP/FN"))
    for profile in PROFILES:
        m = type_level(en_pos.get(profile, {}), gold_en)
        report["en"][profile] = {k: m[k] for k in ("doc_recall", "precision", "recall", "f1", "tp", "fp", "fn")}
        print("%-16s %9.4f %9.4f %9.4f %9.4f %8s" % (
            profile, m["doc_recall"], m["precision"], m["recall"], m["f1"],
            "%d/%d/%d" % (m["tp"], m["fp"], m["fn"])))

    print("\n== 良性语料误报率（越低越好）==")
    print("%-16s %14s %14s" % ("profile", "中文护理记录", "英文良性"))
    for profile in PROFILES:
        zh_rate, zh_hit, zh_total = benign_fpr(zh_benign.get(profile, {}))
        en_rate, en_hit, en_total = benign_fpr(en_benign.get(profile, {}))
        report["benign_zh"][profile] = {"fpr": zh_rate, "flagged": zh_hit, "total": zh_total}
        report["benign_en"][profile] = {"fpr": en_rate, "flagged": en_hit, "total": en_total}
        print("%-16s %7.4f(%d/%d) %7.4f(%d/%d)" % (profile, zh_rate, zh_hit, zh_total, en_rate, en_hit, en_total))

    if "asdf_casia_pccm" in deformed:
        rows = deformed["asdf_casia_pccm"]
        hit = sum(1 for row in rows.values() if row.get("detected"))
        low, high = wilson(hit, len(rows))
        print("\n== 变形语料（零宽/全角/分组/粘连，n=%d）==" % len(rows))
        print("  文档级召回 %.4f (%d/%d) Wilson95%%=[%.4f, %.4f]" % (hit / len(rows), hit, len(rows), low, high))
        report["deformed"]["full"] = {"doc_recall": hit / len(rows), "ci": [low, high], "n": len(rows)}

    out = Path("experiments/results/pii_type_level_metrics.json")
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n结果已写入 %s" % out)


if __name__ == "__main__":
    main()
