# -*- coding: utf-8 -*-
"""核对报告中的关键数字与产物是否一致。"""

from __future__ import annotations

import json
import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

ROOT = Path(r"d:\context\context-keeper-main")
DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值版.docx")

doc = Document(str(DOCX))
paragraphs = [p.text for p in doc.paragraphs]
cells = [cell.text for table in doc.tables for row in table.rows for cell in row.cells]
BLOB = "\n".join(paragraphs + cells)


def has(token: str) -> str:
    return "OK " if token in BLOB else "MISS"


# ---------------- 检索 ----------------
ret = json.loads((ROOT / "experiments/results/standard_metrics/retrieval_standard_metrics.json").read_text(encoding="utf-8"))
base = ret["baseline"]["metrics"]
treat = ret["treatment"]["metrics"]
print("== 检索 ==")
for key, label in (("hit", "hit@5"), ("mrr", "MRR@5"), ("ndcg", "nDCG@5"), ("precision", "P@5")):
    b = base[key]["mean"]
    t = treat[key]["mean"]
    print("  %-7s 产物 %.4f / %.4f | 文档 %s %.4f  %s %.4f" % (
        label, b, t, has("%.4f" % b), b, has("%.4f" % t), t))

# ---------------- PII ----------------
print("== PII ==")
zh = json.loads((ROOT / "experiments/results/pii_benchmark_optimized/pii_bench_zh.json").read_text(encoding="utf-8"))
en = json.loads((ROOT / "experiments/results/pii_benchmark_optimized/ai4privacy_en.json").read_text(encoding="utf-8"))
checks = [
    ("zh 本系统", zh["methods"]["asdf_casia_pccm"]["overall"]["rate"], "0.9999"),
    ("zh 规则基线", zh["methods"]["regex_naive"]["overall"]["rate"], "0.9874"),
    ("en 本系统", en["methods"]["asdf_casia_pccm"]["overall"]["rate"], "0.8096"),
    ("en 规则基线", en["methods"]["regex_naive"]["overall"]["rate"], "0.5016"),
    ("en 误报", en["false_positive"]["methods"]["asdf_casia_pccm"]["rate"], "1.12"),
    ("en 误报基线", en["false_positive"]["methods"]["regex_naive"]["rate"], "0.43"),
]
for label, value, token in checks:
    print("  %-12s %.4f | 期望 %s %s" % (label, value, token, has(token)))

# ---------------- 删除 ----------------
print("== 删除 ==")
deletion = json.loads((ROOT / "experiments/results/deletion_proof/deletion_proof_eval.json").read_text(encoding="utf-8"))
for name, block in deletion["policies"].items():
    if "detected" in block:
        print("  %-12s %d/%d | %s" % (name, block["detected"], block["total"],
                                       has("%d/%d" % (block["detected"], block["total"]))))
perm = json.loads((ROOT / "experiments/results/deletion_proof/permutation_check.json").read_text(encoding="utf-8"))
print("  69 变体 %.1f%% | %s" % (perm["summary"]["P3 本方案"]["rate"] * 100,
                                 has("%.1f%%" % (perm["summary"]["P3 本方案"]["rate"] * 100))))

# ---------------- 认证 ----------------
print("== 认证 ==")
attack = json.loads((ROOT / "experiments/results/security_attack_eval.json").read_text(encoding="utf-8"))
for scheme in attack["schemes"]:
    print("  %-14s ASR %.2f%% | %s" % (scheme["name"], scheme["asr"] * 100, has("%.2f%%" % (scheme["asr"] * 100))))

# ---------------- 稳健性 ----------------
print("== 稳健性 ==")
curve = json.loads((ROOT / "experiments/results/robustness/sample_size_curve.json").read_text(encoding="utf-8"))
row = curve["英文正样本"]["curve"][0]
print("  10%% 子样本 %.4f | %s" % (row["mean"], has("%.4f" % row["mean"])))

# ---------------- 结构 ----------------
print("== 结构 ==")
print("  tables=%d inline_images=%d" % (len(doc.tables), len(doc.inline_shapes)))
headings = [p.text.strip() for p in doc.paragraphs if p.style.name in ("Heading 1", "Heading 2")]
print("  5.x 主节数:", sum(1 for h in headings if h.startswith("5.")))
