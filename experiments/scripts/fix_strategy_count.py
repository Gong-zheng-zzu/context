# -*- coding: utf-8 -*-
"""四策略表的题注与正文同步（P4 已在表中，正文仍写三种策略均未检出）。"""

import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

DOCX = Path(r"d:\context\策划书-实验数据修订版-整合版.docx")
doc = Document(str(DOCX))

NEW_BODY = (
    "本方案把“9 类中识破的类数”从仅计数策略的 2 类（2/9）提升到 P3 的 7 类（7/9），"
    "两个关键增益分别来自检索探针（识别“计数归零但仍可检索”）与逐轮校验（识别“只保留一轮却声称幂等”）。"
    "两类整体伪造——全链改写（M08）与跨会话重放（M09）——在 P1–P3 下均未被识破，"
    "自洽的伪造无法由证据自身证明；引入 V6 的 HMAC 签名后，伪造者无法为新内容生成有效签名，两类均转为检出，"
    "四类策略对 9 类篡改的检出由 7/9 提升到 9/9。该结论的边界是密钥本身：持钥者仍可伪造，详见 5.7.2.3。"
)

changed = []
for paragraph in doc.paragraphs:
    text = paragraph.text.strip()
    if text == "表 5-14 三种校验策略对篡改证据的检出率":
        paragraph.runs[0].text = "表 5-14 四种校验策略对篡改证据的检出率"
        for run in paragraph.runs[1:]:
            run.text = ""
        changed.append("表 5-14 题注")
    elif text.startswith("本方案把“9 类中识破的类数”"):
        paragraph.runs[0].text = NEW_BODY
        for run in paragraph.runs[1:]:
            run.text = ""
        changed.append("正文段")

for table in doc.tables:
    header = [cell.text.strip() for cell in table.rows[0].cells]
    if header[:2] != ["校验策略", "覆盖判定项"]:
        continue
    for row in table.rows:
        if row.cells[0].text.strip().startswith("P4"):
            cell = row.cells[4]
            cell.text = ""
            run = cell.paragraphs[0].add_run("无（持钥者伪造除外，见 5.7.2.3）")
            run.font.size = None
            changed.append("P4 漏检列")

print("已修改:", changed)
doc.save(str(DOCX))
