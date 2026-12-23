# -*- coding: utf-8 -*-
"""在报告中区分 PCCM-S（检测层融合）与 PCCM-C（因果证据融合）。"""

import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值-多模态-收敛版.docx")

doc = Document(str(DOCX))

# 1) 流程描述段落：把“送入 PCCM”改成明确的分域名称
FLOW_OLD = "脱敏后的干净文本随即送入 PCC"
FLOW_NEW = "脱敏后的干净文本随即送入 PCCM-C（因果证据融合）"
flow_hits = 0
for paragraph in doc.paragraphs:
    text = paragraph.text
    if "PCCM 逻辑重组" in text or "送入 PCC" in text:
        updated = text.replace("送入 PCCM 逻辑重组", "送入 PCCM-C（因果证据融合）逻辑重组")
        if updated != text:
            paragraph.runs[0].text = updated
            for run in paragraph.runs[1:]:
                run.text = ""
            flow_hits += 1
print("流程段改写:", flow_hits)

# 2) 在 5.4.1 正文末尾补一段命名说明（插到 5.5 标题之前）
NOTE = (
    "命名说明：PCCM 在本系统中有两处落地，同名不同域，不能相互替代。"
    "PCCM-S（Progressive Confidence Model for Security，internal/security/pccm_model.go）融合四层检测的置信度，"
    "权重 0.70/0.10/0.15/0.05、层激活阈 0.3、每多一层 +0.05、判定阈 0.45；"
    "PCCM-C（PCCM Fusion Engine，internal/engines/causal_reasoning/pccm_fusion.go）融合因果抽取的三路证据"
    "（规则 0.85、PMI 0.10、LLM 0.05），只对有输出的证据源做归一加权，不设协同增强项。"
    "两者共享的只是“归一化加权、只统计有效源”这一形式，各自的权重、层数与校准状态相互独立："
    "PCCM-S 的配置标注为固定未校准（fixed_unvalidated），PCCM-C 为手工设定权重、无校准产物。"
    "本章所有 PCCM 指标均指 PCCM-S；PCCM-C 只出现在系统流程描述中，本章不对其作量化主张。"
)

anchor = None
for paragraph in doc.paragraphs:
    if paragraph.style.name.startswith("Heading 2") and paragraph.text.strip().startswith("5.5 实验三"):
        anchor = paragraph
        break
if anchor is None:
    raise SystemExit("未找到 5.5 实验三")

note = doc.add_paragraph(style="Normal (Web)")
note.add_run(NOTE)
anchor._p.addprevious(note._p)
print("命名说明已插入")

doc.save(str(DOCX))

check = Document(str(DOCX))
counts = sum(1 for p in check.paragraphs if "PCCM-C" in p.text)
print("含 PCCM-C 的段落:", counts)
print("tables", len(check.tables), "figures", len(check.inline_shapes))
