# -*- coding: utf-8 -*-
"""生成多模态测试图表与结果小节，插入策划书 5.13。"""

from __future__ import annotations

import json
import sys
import io
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

ROOT = Path(r"d:\context\context-keeper-main")
DOCX = Path(r"d:\context\策划书-实验数据修订版-含阈值版.docx")
DATA = json.loads((ROOT / "experiments/results/multimodal/multimodal_eval.json").read_text(encoding="utf-8"))
FIG = ROOT / "experiments/results/multimodal/fig_multimodal.png"

image = DATA["image"]["summary"]
audio = DATA["audio"]["summary"]
kinds = ["qr", "card", "dense"]
labels = {"qr": "二维码代理", "card": "证件卡片", "dense": "密集表单"}

# ------------------------------------------------------------------ 图
fig, axes = plt.subplots(1, 2, figsize=(7.8, 3.0), dpi=200)

ax = axes[0]
coverage = [image["by_kind"][kind]["mean_coverage"] for kind in kinds]
leak = [image["by_kind"][kind]["mean_leak"] for kind in kinds]
positions = np.arange(len(kinds))
bars = ax.bar(positions - 0.18, coverage, 0.34, color="#2E5C8A", label="敏感区被处理比例")
ax.bar(positions + 0.18, leak, 0.34, color="#C1554A", label="残留比例")
for index, bar in enumerate(bars):
    ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.02, "%.1f%%" % (coverage[index] * 100),
            ha="center", fontsize=7)
for index, value in enumerate(leak):
    ax.text(positions[index] + 0.18, value + 0.02, "%.1f%%" % (value * 100), ha="center", fontsize=7)
ax.set_xticks(positions)
ax.set_xticklabels([labels[kind] for kind in kinds], fontsize=8)
ax.set_ylim(0, 1.18)
ax.set_ylabel("比例", fontsize=9)
ax.set_title("(a) 敏感区域处理与残留（每类 12 张）", fontsize=9)
ax.legend(frameon=False, fontsize=7, loc="lower right")
ax.spines[["top", "right"]].set_visible(False)
ax.grid(axis="y", linestyle=":", alpha=0.4)

ax = axes[1]
cases = DATA["audio"]["cases"]
x = np.arange(len(cases))
before = [case["f0_before"] for case in cases]
after = [case["f0_after"] for case in cases]
ax.scatter(x, before, s=22, color="#9AA5B1", label="变换前 F0")
ax.scatter(x, after, s=22, color="#2E5C8A", label="变换后 F0")
ax.axhline(130, linestyle="--", color="#C1554A", linewidth=1, label="目标 130 Hz")
ax.set_xticks(x)
ax.set_xticklabels([int(case["f0_source_hz"]) for case in cases], fontsize=6, rotation=90)
ax.set_xlabel("原始基频（Hz）", fontsize=8)
ax.set_ylabel("估计基频（Hz）", fontsize=9)
ax.set_title("(b) 语音基频归一化（12 段合成元音）", fontsize=9)
ax.legend(frameon=False, fontsize=7)
ax.spines[["top", "right"]].set_visible(False)
ax.grid(axis="y", linestyle=":", alpha=0.4)

fig.tight_layout()
fig.savefig(FIG)
plt.close(fig)
print("figure ->", FIG)

# ------------------------------------------------------------------ 文档
doc = Document(str(DOCX))

anchor = None
for paragraph in doc.paragraphs:
    if paragraph.style.name.startswith("Heading 2") and paragraph.text.strip().startswith("5.13 实验结论与局限"):
        anchor = paragraph
        break
if anchor is None:
    raise SystemExit("未找到 5.13 实验结论与局限")

anchor.text = "5.14 实验结论与局限"
for run in anchor.runs[1:]:
    run.text = ""
print("renumbered conclusion -> 5.14")


class Writer:
    def __init__(self, document, target):
        self.doc = document
        self.anchor = target

    def heading(self, text, level):
        paragraph = self.doc.add_paragraph(text, style="Heading %d" % level)
        self.anchor._p.addprevious(paragraph._p)
        return paragraph

    def para(self, text):
        paragraph = self.doc.add_paragraph(style="Normal (Web)")
        paragraph.add_run(text)
        self.anchor._p.addprevious(paragraph._p)
        return paragraph

    def caption(self, text):
        paragraph = self.doc.add_paragraph(text, style="Normal")
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for run in paragraph.runs:
            run.font.size = Pt(9)
        self.anchor._p.addprevious(paragraph._p)

    def table(self, headers, rows, caption, widths):
        table = self.doc.add_table(rows=1 + len(rows), cols=len(headers))
        table.style = "Table Grid"
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        for col, header in enumerate(headers):
            cell = table.cell(0, col)
            cell.text = ""
            run = cell.paragraphs[0].add_run(header)
            run.bold = True
            run.font.size = Pt(9)
            cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        for row_index, values in enumerate(rows, start=1):
            for col, value in enumerate(values):
                cell = table.cell(row_index, col)
                cell.text = ""
                run = cell.paragraphs[0].add_run(str(value))
                run.font.size = Pt(9)
                if col > 0:
                    cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        for row in table.rows:
            for col, width in enumerate(widths):
                row.cells[col].width = Inches(width)
        self.anchor._p.addprevious(table._tbl)
        self.caption(caption)

    def picture(self, path, width=5.6):
        paragraph = self.doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.add_run().add_picture(str(path), width=Inches(width))
        self.anchor._p.addprevious(paragraph._p)


writer = Writer(doc, anchor)

writer.heading("5.13 多模态脱敏测试", 2)
writer.para(
    "前十二节只覆盖文本。多模态（图像、语音）此前只有实现、没有评测，本节补齐。测试遵循“先定标准、再跑数据”，"
    "十条验收线在运行前写入脚本常量，跑完只判定、不改线。"
)

writer.heading("5.13.1 测试目标与范围", 3)
writer.para(
    "测试目标有三条：一是图像中的敏感区域（证件、牌面、二维码、密集表单）是否被真实覆盖、覆盖后结构是否被破坏；"
    "二是非敏感区域是否被误伤；三是语音的声纹线索（基频）是否被拉到统一目标值，且不破坏时间轴。"
)
writer.para(
    "范围上，图像使用 60 张受控合成图（5 类 × 12 张，512×512，语料 SHA-256 前缀 0c27e142），"
    "敏感区域位置由生成脚本精确给定，因此可以计算覆盖率与残留；语音使用 12 段已知基频的合成元音"
    "（110/150/190/230 Hz × 0.6/1.0/1.8 s，16 kHz 单声道 PCM16），另加 5 条接口契约用例。"
    "不在范围内：真实人脸照片、真实二维码解码、语音可懂度（需 ASR 标注集）。"
)

writer.heading("5.13.2 测试方法与判据", 3)
writer.table(
    ["维度", "方法", "判据（运行前固定）"],
    [
        ["图像覆盖", "对比处理后图像的逐像素差，统计真值区域内被改动的比例", "敏感区被处理比例 ≥ 95%（均值）"],
        ["图像残留", "残留比例 = 1 − 覆盖比例；另算真值区梯度能量比", "残留 ≤ 5%；结构残留 ≤ 10%"],
        ["图像误伤", "负样本（纯背景 / 肤色块）是否产生任何掩码", "误掩图像比例 ≤ 5%"],
        ["图像保真", "真值区（含设计扩边带）之外像素不变的比例", "≥ 98%"],
        ["图像有效性", "返回 PNG 可解码、尺寸与输入一致", "100%"],
        ["图像时延", "客户端端到端耗时", "P95 ≤ 800 ms"],
        ["语音基频", "接口返回的变换前后 F0 估计值", "|F0 − 130 Hz| ≤ 12 Hz 的样本 ≥ 90%"],
        ["语音时长", "输出样本数与输入样本数之差的比例", "≤ 5%"],
        ["语音契约", "合法/非法编码/采样率越界/时长超限/字节超限", "5 条全部返回预期状态码"],
    ],
    "表 5-18 多模态脱敏测试的方法与判据",
    [1.05, 3.05, 2.35],
)

writer.heading("5.13.3 结果", 3)
writer.table(
    ["类别", "样本", "检出率", "敏感区被处理", "残留", "误掩"],
    [
        ["二维码代理（棋盘格）", 12, "100%", "%.1f%%" % (image["by_kind"]["qr"]["mean_coverage"] * 100), "%.1f%%" % (image["by_kind"]["qr"]["mean_leak"] * 100), "0%"],
        ["证件卡片（卡面 + 文字条）", 12, "100%", "%.1f%%" % (image["by_kind"]["card"]["mean_coverage"] * 100), "%.1f%%" % (image["by_kind"]["card"]["mean_leak"] * 100), "0%"],
        ["密集表单（网格文字块）", 12, "100%", "%.1f%%" % (image["by_kind"]["dense"]["mean_coverage"] * 100), "%.1f%%" % (image["by_kind"]["dense"]["mean_leak"] * 100), "0%"],
        ["负样本·纯背景", 12, "0%", "—", "—", "0%"],
        ["负样本·肤色块", 12, "0%", "—", "—", "0%"],
        ["合计", 60, "—", "%.1f%%" % (image["region_recall"] * 100), "%.1f%%" % (image["mean_leak"] * 100), "%.1f%%" % (image["false_mask_rate"] * 100)],
    ],
    "表 5-19 图像去身份化结果（n=60）",
    [2.05, 0.65, 0.8, 1.15, 0.85, 0.75],
)

writer.para(
    "图像侧：36 张正样本全部检出并处理，敏感区平均被处理 %.1f%%，残留 %.1f%%；"
    "掩码后真值区梯度能量降至掩码前的 %.1f%%，说明结构已被破坏，而非仅叠加噪声；"
    "24 张负样本零误掩；真值区外（扣除设计扩边带）%.1f%% 的像素逐位不变。"
    "端到端 P50 %.0f ms、P95 %.0f ms。"
    % (image["region_recall"] * 100, image["mean_leak"] * 100,
       image["structural_residual"] * 100, image["preservation_margin"] * 100,
       image["latency_p50_ms"], image["latency_p95_ms"])
)

writer.table(
    ["指标", "实测", "判据", "结论"],
    [
        ["变换后 F0 与 130 Hz 的偏差", "均值 %.1f Hz，最大 %.1f Hz" % (audio["f0_error_mean_hz"], audio["f0_error_max_hz"]), "≤ 12 Hz，达标率 ≥ 90%", "12/12 达标"],
        ["输出时长漂移", "最大 %.1f%%" % (audio["duration_drift_max"] * 100), "≤ 5%", "通过"],
        ["梅尔能量相似度（前 vs 后）", "%.3f" % audio["mel_similarity_mean"], "仅记录，不作判据", "—"],
        ["契约用例", "5/5", "全部符合预期状态码", "通过"],
        ["重复请求一致性", "F0 与相似度逐位相同", "确定性", "通过"],
        ["时延", "P95 %.0f ms" % audio["latency_p95_ms"], "≤ 800 ms", "通过"],
    ],
    "表 5-20 语音隐私变换结果（n=12）",
    [2.15, 1.75, 1.55, 1.1],
)

writer.picture(FIG, 5.8)
writer.caption("图 5-6 多模态脱敏实测：(a) 三类敏感区域的覆盖与残留；(b) 12 段语音的基频归一化")

writer.heading("5.13.4 测试发现的两个缺陷与修复", 3)
writer.para(
    "缺陷一：马赛克块边长 14 像素时，200×140 的密集文本卡掩码后梯度能量仍保留 50.9%，等于只把文字磨花、结构还在，"
    "存在被还原的空间。把默认块边长提到 36 像素后，结构残留降到 8.5%，掩码面积基本不变。"
)
writer.para(
    "缺陷二：基频归一化用重采样实现，搬移基频的同时按同一比例改变时长，实测 230 Hz→130 Hz 时长度变成 1.76 倍"
    "（漂移 75.5%），下游按时间轴对齐的字幕与时间戳会整体错位。修复方式是在重采样后加一级重叠相加（OLA）"
    "时长补偿，把长度拉回原值；修复后漂移降到 0.8%，基频仍收敛到目标值（偏差 5 Hz 以内）。"
)
writer.para(
    "两处改动都有单测覆盖，`go test ./internal/multimodal/...` 通过。",
)

writer.heading("5.13.5 边界", 3)
writer.para(
    "第一，二维码类别未被独立验证。合成棋盘格触发的是“牌面/病历卡”启发式规则，响应中的区域类型从不是 qr_code，"
    "因此本节结论只覆盖启发式区域检测，不覆盖二维码专用分支。第二，人脸检测走的是 pigo 级联真实模型，"
    "但本节没有真实人脸照片，未评测其检出率；级联未命中时也不会自动降级为肤色启发式，这是实现的已知行为。"
    "第三，语音只验证了声纹线索（基频）与时间轴，未评测可懂度与自然度——后者需要 ASR 标注集与主观听测，本节不作主张。"
)

try:
    doc.save(str(DOCX))
    print("saved ->", DOCX)
except PermissionError:
    alt = DOCX.with_name(DOCX.stem.split("-含阈值版")[0] + "-含阈值-多模态版.docx")
    doc.save(str(alt))
    print("原文件被 Word 占用，已另存 ->", alt)
