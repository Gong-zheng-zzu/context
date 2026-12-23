# -*- coding: utf-8 -*-
"""统一攻击用例的术语，并把 5.11.3 更新为三项优化、五存储口径。"""

from __future__ import annotations

import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

from docx import Document

DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值版.docx")
doc = Document(str(DOCX))

SIMPLE = {
    "表 5-8 三种校验策略对变造证据的检出率": "表 5-8 三种校验策略对篡改证据的检出率",
    "5.12.3 变造样本的同义重造": "5.12.3 攻击用例的同义重造",
}

for paragraph in doc.paragraphs:
    text = paragraph.text.strip()
    if text in SIMPLE:
        paragraph.runs[0].text = SIMPLE[text]
        for run in paragraph.runs[1:]:
            run.text = ""
        print("renamed:", text[:20])

PARA = {
    "第二，两项优化各自解决一个独立缺口": (
        "第二，三项优化各自对应一个独立缺口。轮次声明解决“轮次被裁剪”：声明写在运行前，"
        "删掉一轮不会同步改声明，因此 V5 能把“三轮裁成两轮”判为不通过，单轮截断由 1/2 变 2/2，"
        "69 个变体合计由 58 提升到 59。证明绑定解决“计数被改动”：摘要覆盖范围与各项计数，"
        "任一字段改动都会导致重算不匹配，V1–V5 察觉不到的细微改动（例如把 30 改成 29）也能被发现，"
        "9 类篡改用例在 V1–V6 下达到 9/9。存储完整性解决“第五个存储未纳入”："
        "BM25 索引此前不在声明与核验范围内，纳入后 V2 由“部分通过（4 项）”转为“通过（5 项）”。"
    ),
    "评审最容易追问的三件事是": (
        "评审最容易追问的三件事是：样本量够不够、多重比较是否夸大显著、攻击用例是不是挑出来的。"
        "本节对这三项分别给出检验结果，全部可复跑（种子 20261026）。"
    ),
    "为排除“专门挑了容易识破的样本”": (
        "为排除“专门挑了容易识破的样本”，对 9 类攻击手法各按同义参数重新生成多个变体"
        "（换存储、换轮次、换残留幅度、换探针文档、换覆盖子集、换重放目标），共 69 份，用同一套校验逻辑复核。"
    ),
    "把 9 类合并统计": (
        "把 9 类合并统计：仅计数策略检出 16/69（23.2%）、计数+控制组 28/69（40.6%）、本方案 59/69（85.5%）。"
        "需要说明，这里的分母是用例变体数，仍属覆盖性测试而非抽样估计，因此只用于说明排序与稳定性，不作为概率解释。"
    ),
    "结论三：删除在事实层可复核": (
        "结论三：删除在事实层可复核（五个存储计数全部归零、控制组保持、探针为空、三轮幂等），"
        "在证明层亦已闭环——V2 覆盖全部五个存储，V6 绑定校验通过。"
        "V1–V5 对 9 类篡改用例检出 7/9，叠加 V6 后为 9/9；"
        "9/9 的前提是伪造者未重算摘要，自洽的整体伪造仍不可自证。"
    ),
}

for paragraph in doc.paragraphs:
    text = paragraph.text.strip()
    for prefix, new_text in PARA.items():
        if text.startswith(prefix):
            paragraph.runs[0].text = new_text
            for run in paragraph.runs[1:]:
                run.text = ""
            print("rewritten:", prefix[:18])

doc.save(str(DOCX))
print("saved")
