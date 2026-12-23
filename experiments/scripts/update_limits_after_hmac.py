# -*- coding: utf-8 -*-
"""HMAC 与并发压测落地后，更新局限四、局限五及相关表述。"""

from __future__ import annotations

import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

DOCX = Path(r"d:\context\策划书-实验数据修订版-终版.docx")
ALT = Path(r"d:\context\策划书-实验数据修订版-终版2.docx")

doc = Document(str(DOCX))

REPLACE_PREFIX = {
    "第四，9/9 有一个前提":
        "第四，9/9 的前提已由带密钥的签名覆盖。V6 早期版本用公开字段计算 SHA-256，只能拦住“改了数据但忘了改哈希”，"
        "拦不住“改完再把哈希一起重算”；改为 HMAC-SHA256 之后，签名需要密钥，M08 全链改写与 M09 跨会话重放均被判为不通过，"
        "9/9 因此包含这两类。残余风险不在算法而在密钥：持钥者仍可伪造，密钥泄露即失效。",
    "结论三：删除在事实层可复核":
        "结论三：删除在事实层可复核（五个存储计数全部归零、控制组保持、探针为空、三轮幂等），在证明层亦已闭环——"
        "V2 覆盖全部五个存储，V6 采用 HMAC 签名完成范围与计数绑定。V1–V5 对 9 类篡改用例检出 7/9，叠加 V6 后为 9/9；"
        "该结果依赖密钥保管，持钥者仍可伪造，属密钥管理边界而非判定逻辑缺陷。",
    "局限四：中文良性集取自护理业务记录":
        "局限四：中文良性集取自护理业务记录、尚未经人工复核，中文误报率作为受控估计给出。并发方面已补短时压测："
        "20 客户端持续 30 秒、579 次请求零错误，但时延 p95 由单请求的 220 ms 升至 1.87 s，说明图像处理为 CPU 密集型且未做并发限流；"
        "小时级长稳与多租户隔离仍未纳入，本节不作承诺。",
    "局限五：轮次截断与计数篡改":
        "局限五（已缓解）：轮次截断与计数篡改此前只能靠公开哈希识别，伪造者可重算摘要。现改为 HMAC-SHA256 签名，"
        "密钥不与证据同存，M08 全链改写与 M09 跨会话重放由漏检转为检出，9 类篡改达到 9/9。残余风险落在密钥管理："
        "持钥者可伪造，密钥泄露即失效；生产环境应由 KMS 托管并按租户分钥，本节实验使用代码内置演示密钥，"
        "证据中以 key_source=default_demo 如实标注。",
}

changed = []
for paragraph in doc.paragraphs:
    text = paragraph.text.strip()
    for prefix, new_text in REPLACE_PREFIX.items():
        if text.startswith(prefix):
            paragraph.runs[0].text = new_text
            for run in paragraph.runs[1:]:
                run.text = ""
            changed.append(prefix[:12])
            break

print("段落替换:", changed)

# 表格里的 V6 描述
cell_changes = 0
for table in doc.tables:
    for row in table.rows:
        for cell in row.cells:
            text = cell.text.strip()
            if text.startswith("V6") and "通过" in text:
                cell.text = ""
                run = cell.paragraphs[0].add_run("通过（HMAC 签名与范围、计数绑定）")
                run.font.size = None
                cell_changes += 1
print("单元格替换:", cell_changes)

# 扫描仍声称"公开哈希/不引入密钥"的表述
stale = [p.text.strip()[:60] for p in doc.paragraphs if "不引入密钥" in p.text or "公开字段计算 SHA-256" in p.text]
print("残留旧表述:", len(stale), stale[:2])

target = DOCX
try:
    doc.save(str(target))
except PermissionError:
    target = ALT
    doc.save(str(target))
    print("原文件被占用，另存:", target.name)

check = Document(str(target))
for paragraph in check.paragraphs:
    if paragraph.text.strip().startswith("局限五"):
        print("新的局限五:", paragraph.text.strip()[:80])
print("tables", len(check.tables), "figures", len(check.inline_shapes), "->", target.name)
