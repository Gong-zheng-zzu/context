# -*- coding: utf-8 -*-
"""检查现存文档是否为最新整合版。"""

import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

for path in [Path(r"d:\context\策划书 (2).docx"), Path(r"d:\context\策划书.docx")]:
    doc = Document(str(path))
    blob = "\n".join(p.text for p in doc.paragraphs)
    caps = [p.text.strip()[:34] for p in doc.paragraphs if p.text.strip().startswith("表 5-")]
    print("==", path.name, "表题注", len(caps), "表对象", len(doc.tables), "图", len(doc.inline_shapes))
    print("  末三张:", caps[-3:])
    for key in ["四种校验策略", "8 次统计比较", "局限五（已缓解）", "5.7.1", "5.5.2", "本章按", "变形语料"]:
        print("   %-12s %d" % (key, blob.count(key)))
