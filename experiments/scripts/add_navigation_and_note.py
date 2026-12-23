# -*- coding: utf-8 -*-
"""补两处衔接：第五章阅读导引、第三章 PCCM 术语说明。"""

import io
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document
from docx.shared import Pt

DOCX = Path(r"d:\context\策划书-实验数据修订版-整合版.docx")
doc = Document(str(DOCX))

ROADMAP = (
    "本章按“先方法、后结果、再检验”组织：5.1–5.2 说明测试环境与评价口径，5.3 集中列出全章共用的阈值与配置；"
    "5.4–5.8 依次给出五个实验（检索、敏感信息检测与脱敏、Agent 记忆投毒、跨存储删除验证、认证授权），"
    "每个实验都先写“测什么、怎么判”，再写结果与边界；5.9–5.10 做横向对比与性能汇总；"
    "5.11 用样本量、多重校正与同义重造检验结论稳健性；5.12 归纳结论并单列尚未闭合的边界。"
)

NOTE = (
    "术语说明：本节所述 PCCM 指因果证据侧的融合模型（下称 PCCM-C），用于因果链路的置信度汇总；"
    "第五章检测层另有 PCCM-S，融合的是四层敏感信息检测的置信度。两者同名不同域，权重、作用对象与校准状态互不相同，"
    "详见 5.5.1 的岗位说明，阅读时不宜相互套用。"
)

# 1) 章首导引
chapter = None
for paragraph in doc.paragraphs:
    if paragraph.style.name == "Heading 1" and paragraph.text.strip().startswith("第五章"):
        chapter = paragraph
        break
if chapter is None:
    raise SystemExit("未找到第五章标题")

lead = doc.add_paragraph(style="Normal (Web)")
lead.add_run(ROADMAP)
chapter._p.addnext(lead._p)

# 2) 3.4 术语说明
anchor = None
for paragraph in doc.paragraphs:
    if paragraph.text.strip().startswith("在此基础上，系统基于PCCM因果推理机制"):
        anchor = paragraph
        break
if anchor is None:
    raise SystemExit("未找到 3.4 的 PCCM 段")

note = doc.add_paragraph(style="Normal (Web)")
run = note.add_run(NOTE)
run.font.size = Pt(10.5)
anchor._p.addnext(note._p)

doc.save(str(DOCX))
print("导引与术语说明已插入")

check = Document(str(DOCX))
for paragraph in check.paragraphs:
    text = paragraph.text.strip()
    if text.startswith("本章按“先方法"):
        print("导引:", text[:60])
    if text.startswith("术语说明：本节所述 PCCM"):
        print("说明:", text[:60])
