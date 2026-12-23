# -*- coding: utf-8 -*-
"""把 bm25_index 纳入删除校验的存储清单。"""

from __future__ import annotations

import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

OLD = 'REQUIRED_STORES = ("qdrant", "timescaledb", "neo4j", "session_file_cache")'
NEW = 'REQUIRED_STORES = ("qdrant", "timescaledb", "neo4j", "bm25_index", "session_file_cache")'

ROOT = Path(r"d:\context\context-keeper-main")
for name in ("unlearning_eval.py", "prepare_unlearning_trial_seed.py"):
    path = ROOT / "experiments/scripts" / name
    text = path.read_text(encoding="utf-8")
    if OLD not in text:
        print("skip (pattern absent):", name)
        continue
    path.write_text(text.replace(OLD, NEW), encoding="utf-8")
    print("patched:", name)
