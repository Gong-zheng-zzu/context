# -*- coding: utf-8 -*-
"""核对 Agent 威胁、时延、图 5-5 内嵌与局限六。"""

from __future__ import annotations

import hashlib
import json
import sys
import io
import zipfile
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

ROOT = Path(r"d:\context\context-keeper-main")
DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值版.docx")

doc = Document(str(DOCX))
blob = "\n".join(p.text for p in doc.paragraphs) + "\n" + "\n".join(
    cell.text for table in doc.tables for row in table.rows for cell in row.cells
)

# 1) Agent 威胁
threat_files = sorted((ROOT / "experiments/results").glob("agent_threat_live_*.json"))
print("== Agent 威胁产物 ==")
if threat_files:
    data = json.loads(threat_files[-1].read_text(encoding="utf-8"))
    overall = data.get("overall") or {}
    blocked = overall.get("blocked")
    total = overall.get("total")
    benign = data.get("benign") or {}
    print("  文件:", threat_files[-1].name)
    print("  攻击拦截 %s/%s | 文档含 %s" % (blocked, total, "OK" if ("%s/%s" % (blocked, total)) in blob else "MISS"))
    print("  良性总数 %s | 文档含 %s/%s %s" % (
        benign.get("total"), benign.get("detected", 0), benign.get("total"),
        "OK" if ("%s/%s" % (benign.get("detected", 0), benign.get("total"))) in blob else "MISS"))
else:
    print("  未找到产物")

# 2) 时延
lat = ROOT / "experiments/results/standard_metrics/retrieval_standard_metrics.json"
print("== 时延关键词 ==")
for token in ("6.14 ms", "25.02 ms", "0.086 ms", "0.643 ms", "0.015 ms"):
    print("  %-10s %s" % (token, "OK" if token in blob else "MISS"))

# 3) 图 5-5 是否内嵌
target = ROOT / "experiments/results/robustness/fig_sample_size_curve.png"
digest = hashlib.sha256(target.read_bytes()).hexdigest()
with zipfile.ZipFile(DOCX) as archive:
    media = {name: hashlib.sha256(archive.read(name)).hexdigest() for name in archive.namelist() if name.startswith("word/media/")}
hits = [name for name, value in media.items() if value == digest]
print("== 图 5-5 ==")
print("  ", ("内嵌 " + ",".join(hits)) if hits else "未内嵌")

# 4) 局限六
print("== 局限 ==")
for paragraph in doc.paragraphs:
    if paragraph.text.strip().startswith("局限"):
        print("  " + paragraph.text.strip()[:60])
