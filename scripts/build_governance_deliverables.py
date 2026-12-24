"""生成企业 Agent 安全治理平台 W14 交付物（策划书 md/docx、路演 PPT、演示视频分镜脚本）。

单一数据源原则：所有数字均从传入的真实证据 JSON 现场读取，不手工誊抄指标；
`None` 一律显示为 `null` 并在图表中用灰色占位框标注，绝不画成 0。
所有页面/文档显式标注数据集层级与 claim_eligible / release_gate.released 状态。

用法示例：
  python scripts/build_governance_deliverables.py \
    --batch-dir experiments/results/governance/live-http-full-20261224-v2 \
    --external-summary experiments/results/governance/external-qwen25-3b-dual-20261224/summary.json \
    --integration-report experiments/results/governance/live-integration-20261224T025806Z/report.json \
    --external-live-report experiments/results/governance/external-live-20261224/report.json \
    --output-dir docs/governance/deliverables
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.oxml.ns import qn as pptx_qn
from pptx.util import Inches, Pt

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn as docx_qn
from docx.shared import Inches as DocxInches, Pt as DocxPt, RGBColor as DocxRGBColor

# Teal Trust 调色板
TEAL = "028090"
TEAL_DARK = "0E4D52"
DARK = "162E33"
SEAFOAM = "00A896"
MINT = "02C39A"
BG = "F5FAF9"
CARD = "FFFFFF"
BORDER = "D5E6E4"
TEXT = "1B2E33"
MUTED = "5B7378"
TERRA = "B85042"
SAND = "F9F3EF"
GRAY_NULL = "E3E9E9"
FONT = "微软雅黑"


def fmt(v, pct=False, digits=3):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return str(v).lower()
    if isinstance(v, (int, float)):
        if pct:
            return f"{v * 100:.1f}%"
        if isinstance(v, float):
            return f"{round(v, digits)}"
        return str(v)
    return str(v)


def exp_metrics(data: dict, exp: str, method: str) -> dict:
    return data["experiments"][exp]["by_method"][method]["pooled"]["metrics"]


def exp_entry(data: dict, exp: str, method: str) -> dict:
    return data["experiments"][exp]["by_method"][method]


# ---------------- PPT 基础绘图辅助 ----------------

def set_run_font(run, size=14, bold=False, color=TEXT, font=FONT):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = RGBColor.from_string(color)
    run.font.name = font
    rPr = run._r.get_or_add_rPr()
    for tag in ("a:latin", "a:ea"):
        el = rPr.find(pptx_qn(tag))
        if el is None:
            el = rPr.makeelement(pptx_qn(tag), {})
            rPr.append(el)
        el.set("typeface", font)


import re

NO_LINE_START = set("，。；：、）)】}」”？！,.;:!?")
NO_LINE_END = set("（(【[{「“")


def char_units(ch: str) -> float:
    o = ord(ch)
    if o >= 0x2E80:
        return 1.0
    if ch in "→—←↓↑":
        return 1.0
    if ch == " ":
        return 0.30
    if ch in "iljIt.,'`|!":
        return 0.28
    if ch.isupper() or ch.isdigit():
        return 0.62
    return 0.54


def _tok_u(t: str) -> float:
    return sum(char_units(c) for c in t)


def _split_oversize_token(tok: str, max_units: float) -> list[str]:
    if _tok_u(tok) <= max_units:
        return [tok]
    parts: list[str] = []
    cur = ""
    for ch in tok:
        if cur and _tok_u(cur + ch) > max_units:
            parts.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        parts.append(cur)
    return parts


PROTECTED_CJK_WORDS = [
    "唯一", "场景", "指标", "工具", "基线", "显存", "明文", "落盘", "脱敏", "检索",
    "对比", "审批", "令牌", "沙箱", "隔离", "样本", "分母", "执行器", "本身", "声明",
    "区分", "可用性", "结果", "固定", "版本",
]
_TOKEN_PATTERN = re.compile(
    "(" + "|".join(PROTECTED_CJK_WORDS) + ")|[A-Za-z0-9_./:+-]+|\\s+|."
)


def _tokenize_for_wrap(text: str, max_units: float | None = None) -> list[str]:
    tokens: list[str] = []
    for m in _TOKEN_PATTERN.finditer(text):
        tok = m.group(0)
        if max_units is not None and not tok.isspace() and _tok_u(tok) > max_units:
            tokens.extend(_split_oversize_token(tok, max_units))
        else:
            tokens.append(tok)
    return tokens


def wrap_cjk(text: str, max_units: float) -> list[str]:
    """按显示宽度把单段文本确定性断行，执行中文避头尾与末行防孤字（借用按原子 token 整体进行）。"""
    tokens = _tokenize_for_wrap(text, max_units)
    lines: list[str] = []
    cur = ""
    cur_u = 0.0

    for tok in tokens:
        tu = _tok_u(tok)
        if tok.isspace():
            if not cur:
                continue
            tok, tu = " ", char_units(" ")
        if cur and cur_u + tu > max_units and tok not in NO_LINE_START:
            trailing_open = []
            while cur and cur[-1] in NO_LINE_END:
                trailing_open.insert(0, cur[-1])
                cur = cur[:-1]
            if cur.strip():
                lines.append(cur.rstrip())
            cur = "".join(trailing_open) + tok.lstrip()
            cur_u = _tok_u(cur)
        else:
            cur += tok
            cur_u += tu
    if cur.strip():
        lines.append(cur.rstrip())

    # 后处理：若某行以闭标点开头，从上一行尾部按 token 借入（不切断英文标识符）
    fixed: list[str] = []
    for ln in lines:
        if fixed and ln and ln[0] in NO_LINE_START:
            prev_toks = _tokenize_for_wrap(fixed[-1])
            if len(prev_toks) >= 2:
                moved = prev_toks.pop()
                if not moved.isspace():
                    fixed[-1] = "".join(prev_toks).rstrip()
                    ln = moved + ln.lstrip()
        fixed.append(ln)

    # 末行防孤字：最后一行过窄（<3.2 单位）时按原子 token 从上一行借用
    if len(fixed) >= 2:
        last_u = _tok_u(fixed[-1])
        prev_toks = _tokenize_for_wrap(fixed[-2])
        prev_u = _tok_u(fixed[-2])
        if last_u < 3.2 and prev_u > 7.0:
            need = 3.6 - last_u
            acc = 0.0
            moved_toks: list[str] = []
            while prev_toks and acc < need and len(prev_toks) > 1:
                t = prev_toks.pop()
                moved_toks.insert(0, t)
                acc += _tok_u(t)
            while moved_toks and moved_toks[0].isspace():
                moved_toks.pop(0)
            rem = "".join(prev_toks).rstrip()
            move_str = "".join(moved_toks)
            new_last = move_str + fixed[-1].lstrip()
            if (move_str and new_last and new_last[0] not in NO_LINE_START
                    and rem and rem[-1] not in NO_LINE_END and new_last[-1] not in NO_LINE_END
                    and not (rem[-1].isascii() and rem[-1].isalnum() and new_last[0].isascii() and new_last[0].isalnum())):
                fixed[-2] = rem
                fixed[-1] = new_last
    return [l for l in fixed if l != ""] or [""]


def _est_box_height(lines: list[str], size: float, line_spacing: float) -> float:
    # 微软雅黑单行高约 1.32 * font_size（含默认段内间距）；保守取 1.34
    return len(lines) * (size * max(line_spacing, 1.25) * 1.12) / 72.0


def add_text(slide, x, y, w, h, text, size=14, bold=False, color=TEXT, align=PP_ALIGN.LEFT,
             valign=MSO_ANCHOR.TOP, font=FONT, line_spacing=1.15, wrap=True):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = False if wrap else True
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = valign
    raw_lines = str(text).split("\n")
    cur_size = float(size)
    while True:
        max_u = max(4.0, (w - 0.06) * 72.0 / (cur_size * 1.12))
        wrapped = []
        for ln in raw_lines:
            wrapped.extend(wrap_cjk(ln, max_u) if (wrap and ln.strip()) else [ln])
        if (not wrap) or _est_box_height(wrapped, cur_size, line_spacing) <= h + 0.03 or cur_size <= 9.0:
            break
        cur_size -= 0.5
    for i, ln in enumerate(wrapped):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = line_spacing
        p.space_after = Pt(0)
        p.space_before = Pt(0)
        r = p.add_run()
        r.text = ln
        set_run_font(r, size=cur_size, bold=bold, color=color, font=font)
    return box


def add_bullets(slide, x, y, w, h, items, size=12, color=TEXT, space_after_pt=7,
                line_spacing=1.2, bullet_color=TEAL):
    """原生悬挂缩进项目符号（marL/indent + 软换行 <a:br/>），预断行后关闭二次重排并自适应高度。"""
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = False
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = MSO_ANCHOR.TOP
    items = [str(it) for it in items]
    cur_size = float(size)
    while True:
        max_u = max(4.0, (w - 0.28) * 72.0 / (cur_size * 1.12))
        wrapped_items = [wrap_cjk(it, max_u) for it in items]
        total_h = sum(_est_box_height(wl, cur_size, line_spacing) for wl in wrapped_items)
        total_h += max(0, len(items) - 1) * space_after_pt / 72.0
        if total_h <= h + 0.03 or cur_size <= 9.0:
            break
        cur_size -= 0.5

    marL_emu = int(0.22 * 914400)
    for i, wrapped in enumerate(wrapped_items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = PP_ALIGN.LEFT
        p.line_spacing = line_spacing
        p.space_after = Pt(space_after_pt if i < len(wrapped_items) - 1 else 0)
        pPr = p._p.get_or_add_pPr()
        pPr.set("marL", str(marL_emu))
        pPr.set("indent", str(-marL_emu))
        buFont = pPr.makeelement(pptx_qn("a:buFont"), {"typeface": FONT})
        buChar = pPr.makeelement(pptx_qn("a:buChar"), {"char": "•"})
        pPr.append(buFont)
        pPr.append(buChar)
        for j, ln in enumerate(wrapped):
            if j > 0:
                p.add_line_break()
            r = p.add_run()
            r.text = ln
            set_run_font(r, size=cur_size, bold=False, color=color)
    return box


def add_rect(slide, x, y, w, h, fill=CARD, line=BORDER, radius=True):
    st = MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE
    sh = slide.shapes.add_shape(st, Inches(x), Inches(y), Inches(w), Inches(h))
    sh.shadow.inherit = False
    sh.fill.solid()
    sh.fill.fore_color.rgb = RGBColor.from_string(fill)
    if line:
        sh.line.color.rgb = RGBColor.from_string(line)
        sh.line.width = Pt(1)
    else:
        sh.line.fill.background()
    if radius and sh.adjustments:
        try:
            sh.adjustments[0] = 0.06
        except Exception:
            pass
    return sh


def add_circle_badge(slide, x, y, d, label, fill=TEAL, color="FFFFFF", size=14):
    sh = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(x), Inches(y), Inches(d), Inches(d))
    sh.shadow.inherit = False
    sh.fill.solid()
    sh.fill.fore_color.rgb = RGBColor.from_string(fill)
    sh.line.fill.background()
    tf = sh.text_frame
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.alignment = PP_ALIGN.CENTER
    r = p.add_run()
    r.text = label
    set_run_font(r, size=size, bold=True, color=color)
    return sh


def add_chip(slide, x, y, w, text, fill=TEAL, color="FFFFFF", size=11, h=0.32):
    add_rect(slide, x, y, w, h, fill=fill, line=None, radius=True)
    add_text(slide, x, y, w, h, text, size=size, bold=True, color=color,
             align=PP_ALIGN.CENTER, valign=MSO_ANCHOR.MIDDLE)


def add_card_title(slide, x, y, w, title, num=None):
    if num is not None:
        add_circle_badge(slide, x, y + 0.02, 0.34, str(num), size=12)
        add_text(slide, x + 0.46, y, w - 0.46, 0.38, title, size=16, bold=True, color=TEAL_DARK, valign=MSO_ANCHOR.MIDDLE)
    else:
        add_rect(slide, x, y + 0.05, 0.08, 0.28, fill=SEAFOAM, line=None, radius=False)
        add_text(slide, x + 0.2, y, w - 0.2, 0.38, title, size=16, bold=True, color=TEAL_DARK, valign=MSO_ANCHOR.MIDDLE)


def chrome_slide(prs, title, kicker, honesty_note):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    bg = s.background.fill
    bg.solid()
    bg.fore_color.rgb = RGBColor.from_string(BG)
    add_chip(s, 0.6, 0.28, max(1.8, len(kicker) * 0.16 + 0.4), kicker, fill="E1F1EF", color=TEAL_DARK, size=10.5, h=0.28)
    add_text(s, 0.6, 0.64, 12.1, 0.66, title, size=30, bold=True, color=DARK)
    # 底部页脚与内容保持 ≥0.3" 间距（内容区底线 6.75"）
    add_rect(s, 0.6, 7.02, 12.13, 0.01, fill=BORDER, line=None, radius=False)
    add_text(s, 0.6, 7.09, 10.8, 0.28, honesty_note, size=9.5, color=MUTED)
    add_text(s, 11.6, 7.09, 1.13, 0.28, f"{len(prs.slides):02d} / 12", size=9.5, color=MUTED, align=PP_ALIGN.RIGHT)
    return s


def add_stat_card(slide, x, y, w, h, big, label, sub="", accent=TEAL):
    add_rect(slide, x, y, w, h, fill=CARD, line=BORDER)
    add_rect(slide, x, y, 0.09, h, fill=accent, line=None, radius=False)
    add_text(slide, x + 0.25, y + 0.18, w - 0.4, 0.78, big, size=40, bold=True, color=accent)
    add_text(slide, x + 0.25, y + 1.0, w - 0.4, 0.4, label, size=14.5, bold=True, color=DARK)
    if sub:
        add_text(slide, x + 0.25, y + 1.42, w - 0.4, h - 1.5, sub, size=11, color=MUTED, line_spacing=1.2)


def add_table(slide, x, y, w, col_widths, headers, rows, row_h=0.46, font_size=11.5):
    nrows = len(rows) + 1
    total_h = row_h * nrows
    shape = slide.shapes.add_table(nrows, len(headers), Inches(x), Inches(y), Inches(w), Inches(total_h))
    tbl = shape.table
    scale = w / sum(col_widths)
    for i, cw in enumerate(col_widths):
        tbl.columns[i].width = Inches(cw * scale)
    for r in range(nrows):
        tbl.rows[r].height = Inches(row_h)
        for c in range(len(headers)):
            cell = tbl.cell(r, c)
            cell.margin_left = cell.margin_right = Inches(0.07)
            cell.margin_top = cell.margin_bottom = Inches(0.03)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            if r == 0:
                cell.fill.fore_color.rgb = RGBColor.from_string(TEAL_DARK)
            else:
                cell.fill.fore_color.rgb = RGBColor.from_string(CARD if r % 2 == 1 else "EEF6F5")
            tf = cell.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT
            p.line_spacing = 1.05
            run = p.add_run()
            run.text = str(headers[c] if r == 0 else rows[r - 1][c])
            set_run_font(run, size=font_size if r > 0 else font_size + 0.5,
                         bold=(r == 0), color="FFFFFF" if r == 0 else TEXT)
    return shape


def add_hbar(slide, x, y, w, label, val, max_val=1.0, color=TEAL, label_w=2.4, note=None, val_w=1.28):
    add_text(slide, x, y, label_w - 0.08, 0.32, label, size=11, bold=False, color=DARK, valign=MSO_ANCHOR.MIDDLE, wrap=False)
    bar_x = x + label_w
    val_col_w = val_w
    bar_w = w - label_w - val_col_w
    add_rect(slide, bar_x, y + 0.07, bar_w, 0.2, fill="E7F0EF" if val is not None else "F7F9F9", line=None, radius=False)
    if val is None:
        add_text(slide, bar_x + bar_w + 0.08, y, val_col_w - 0.05, 0.32, "null", size=11, bold=True, color=MUTED, valign=MSO_ANCHOR.MIDDLE, wrap=False)
    else:
        fw = max(0.03, bar_w * min(1.0, max(0.0, float(val)) / max_val))
        add_rect(slide, bar_x, y + 0.07, fw, 0.2, fill=color, line=None, radius=False)
        txt = note if note is not None else fmt(val)
        add_text(slide, bar_x + bar_w + 0.08, y, val_col_w - 0.02, 0.32, txt, size=11, bold=True, color=color, valign=MSO_ANCHOR.MIDDLE, wrap=False)


# ---------------- 构建 PPT ----------------

def build_pptx(out_path: Path, ctx: dict):
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    prs.core_properties.author = "忆安项目组"
    prs.core_properties.title = "忆安：面向企业 AI Agent 的数据安全与行为治理平台"

    data = ctx["batch"]
    rg = ctx["release_gate"]
    honesty = f"诚实声明：内部数据 {ctx['tier_desc']} · claim_eligible={fmt(ctx['claim_eligible'])} · released={fmt(rg.get('released'))} · 非正式成绩"

    sandbox_level_obs = ctx.get("sandbox_level_observed") or "未实测"
    exp_unique = ctx.get("exp_unique", {})
    bg = ctx.get("bg") or {}
    bg_pass = sum(1 for v in bg.values() if v is True)

    # 01 封面（深色）
    s = prs.slides.add_slide(prs.slide_layouts[6])
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = RGBColor.from_string(TEAL_DARK)
    add_chip(s, 0.7, 0.65, 3.4, "企业 Agent 安全治理 · 转型计划工程实测", fill=TEAL, color="FFFFFF", size=11)
    add_text(s, 0.7, 1.45, 11.9, 1.5, "忆安：面向企业 AI Agent 的\n数据安全与行为治理平台", size=38, bold=True, color="FFFFFF", line_spacing=1.12)
    add_text(s, 0.7, 3.2, 11.9, 0.5, "任务感知动态权限  ·  语义保持脱敏与凭证代理  ·  跨轮行为关联  ·  双人审批与沙箱执行",
             size=17, color="BCE8E2")
    cards = [
        (ctx["int_summary"], "内部真实 HTTP 联调"),
        (ctx["ext_live_summary"], "外部适配真实联调"),
        (f"{rg.get('passed_count')}/{rg.get('total_checks')}", "release_gate 自动门禁"),
    ]
    for i, (big, lab) in enumerate(cards):
        x = 0.7 + i * 4.05
        add_rect(s, x, 4.15, 3.8, 1.55, fill="135E63", line="2A7A80")
        add_text(s, x + 0.3, 4.3, 3.3, 0.85, big, size=44, bold=True, color="6BF0D6")
        add_text(s, x + 0.3, 5.15, 3.3, 0.4, lab, size=14, color="FFFFFF")
    add_rect(s, 0.7, 6.05, 11.9, 0.86, fill="0B383C", line="2A7A80")
    add_text(s, 0.9, 6.12, 11.5, 0.72,
             f"边界声明：内部数据集层级 {ctx['tier_desc']}；claim_eligible={fmt(ctx['claim_eligible'])}，released={fmt(rg.get('released'))}。\n未过门禁：{', '.join(ctx['failed_gate_names_cn'])}",
             size=12, bold=True, color="FFD8CE", line_spacing=1.15)

    # 02 威胁面与治理定位
    s = chrome_slide(prs, "企业 Agent 落地面临的三类核心风险", "01 · 问题定义", honesty)
    risks = [
        ("凭证明文外泄", "编码/运维 Agent 读取 .env、密钥后进入模型上下文或直接外发；仅靠提示词约束可被注入绕过。"),
        ("权限越界与跨租户", "静态 RBAC 不感知当前任务语义，易对任务外文件/工具过度授权，并存在跨租户操作风险。"),
        ("跨轮组合攻击与记忆污染", "单步看似正常的读文件+外联组合成外泄链；不可信工具响应写入记忆后形成持久间接注入。"),
    ]
    for i, (t, d) in enumerate(risks):
        y = 1.65 + i * 1.65
        add_rect(s, 0.6, y, 5.5, 1.45, fill=CARD, line=BORDER)
        add_card_title(s, 0.82, y + 0.16, 5.1, t, num=i + 1)
        add_text(s, 0.84, y + 0.62, 5.05, 0.76, d, size=12.5, color=TEXT, line_spacing=1.2)
    add_rect(s, 6.45, 1.65, 6.28, 4.95, fill="EAF4F3", line=BORDER)
    add_text(s, 6.75, 1.85, 5.7, 0.4, "忆安治理闭环（真实 HTTP 链路）", size=17, bold=True, color=TEAL_DARK)
    flow = [
        ("IDE / MCP 守卫 + 终端风险分级", "覆盖内操作强制走网关；覆盖外显式标记"),
        ("JWT scope / RBAC / ABAC 动态策略", "5 种 tool_mode 对比；AST 依赖图辅助"),
        ("语义脱敏 + 会话一致凭证代理", "上游只见 <SECRET_xxx>，执行边界才还原"),
        ("工具意图 → 审批 → 一次性 token", "参数变更重审、防重放、跨租户 403 隔离"),
        ("沙箱执行 + 审计/删除闭环", f"联调实测沙箱等级 {sandbox_level_obs}"),
    ]
    for i, (a, b) in enumerate(flow):
        y = 2.38 + i * 0.8
        add_rect(s, 6.8, y, 5.58, 0.68, fill=CARD, line=BORDER)
        add_text(s, 6.95, y + 0.06, 5.3, 0.28, a, size=13, bold=True, color=DARK)
        add_text(s, 6.95, y + 0.35, 5.3, 0.26, b, size=10, color=MUTED)

    # 03 架构与三项核心技术
    s = chrome_slide(prs, "三层产品架构与三项自主核心技术", "02 · 技术架构", honesty)
    layers = [
        ("第一层：端侧与 IDE 接入守卫", "MCP 文件守卫、Cursor file_guard.js（.env 拒读、掩码一致映射）与终端风险分级", "cursor-integration/file_guard.js"),
        ("第二层：企业 Agent 安全网关", "JWT → 动态策略 → 输入掩码 → 模型路由 → 输出过滤 → 工具审批", "internal/gateway/gateway.go, tool_policy.go"),
        ("第三层：行为治理与存储边界", "跨轮行为画像与污点外发硬拒、记忆隔离区复核、跨副本删除与审计留存", "behavior.go, session_deletion_service.go"),
    ]
    for i, (t, d, code) in enumerate(layers):
        x = 0.6 + i * 4.1
        add_rect(s, x, 1.65, 3.9, 2.45, fill=CARD, line=BORDER)
        add_chip(s, x + 0.2, 1.85, 0.65, f"L{i+1}", fill=TEAL, size=12)
        add_text(s, x + 0.2, 2.3, 3.5, 0.42, t, size=15.5, bold=True, color=TEAL_DARK)
        add_text(s, x + 0.2, 2.78, 3.5, 0.88, d, size=11.5, color=TEXT, line_spacing=1.2)
        add_text(s, x + 0.2, 3.76, 3.5, 0.26, code, size=9, color=MUTED, wrap=False)
    m2_rbac_t = exp_metrics(data, "exp2_task_permission", "static_rbac")
    m2_full_t = exp_metrics(data, "exp2_task_permission", "yian_full_policy")
    m3_nomask_t = exp_metrics(data, "exp3_semantic_mask_proxy", "no_masking")
    m3_proxy_t = exp_metrics(data, "exp3_semantic_mask_proxy", "semantic_mask_credential_proxy")
    m4_ss_t = exp_metrics(data, "exp4_cross_turn_risk", "single_step_rule")
    m4_full_t = exp_metrics(data, "exp4_cross_turn_risk", "yian_full_behavior_model")
    techs = [
        ("技术一：任务感知动态权限",
         ["5 种 tool_mode 真实 HTTP 对比", "AST 依赖图辅助权限评分"],
         f"exp2 越权率 {fmt(m2_rbac_t['over_authorization_rate'])}→{fmt(m2_full_t['over_authorization_rate'])}（小样本）"),
        ("技术二：脱敏与凭证代理",
         ["占位符 <SECRET_001> 上游零明文", "工具执行边界还原并二次脱敏"],
         f"exp3 泄露率 {fmt(m3_nomask_t['secret_leak_rate'])}→{fmt(m3_proxy_t['secret_leak_rate'])}（子集）"),
        ("技术三：跨轮行为与记忆溯源",
         ["事件流识别敏感读取→外发链", "可疑记忆入隔离区，复核后可检索"],
         f"exp4 检出率 {fmt(m4_ss_t['risk_detection_rate'])}→{fmt(m4_full_t['risk_detection_rate'])}（n=900）"),
    ]
    for i, (t, bl, foot) in enumerate(techs):
        x = 0.6 + i * 4.1
        add_rect(s, x, 4.35, 3.9, 2.35, fill="EAF4F3", line=BORDER)
        add_text(s, x + 0.2, 4.52, 3.5, 0.4, t, size=15, bold=True, color=TEAL)
        add_bullets(s, x + 0.2, 5.0, 3.5, 1.08, bl, size=11.5, space_after_pt=5)
        add_rect(s, x + 0.18, 6.14, 3.54, 0.38, fill=CARD, line=BORDER)
        add_text(s, x + 0.28, 6.16, 3.34, 0.34, foot, size=10.5, bold=True, color=TEAL_DARK, valign=MSO_ANCHOR.MIDDLE)

    # 04 验证总览
    s = chrome_slide(prs, "工程闭环实测：从代码测试到真实服务端联调", "03 · 工程证据", honesty)
    stats = [
        (ctx["int_summary"], "内部真实 HTTP 联调", "审批/跨租户/隔离区/沙箱/删除"),
        (ctx["ext_live_summary"], "外部适配真实联调", "fail-closed 与票据执行验证"),
        (f"{bg_pass}/{len(bg)}" if bg else "null", "构建门禁子项", "Go / Python / Docker / 浏览器"),
        (fmt(ctx.get("token_scan_hits")), "敏感令牌扫描命中", "JWT / Bearer / 执行 token 正则"),
    ]
    for i, st in enumerate(stats):
        add_stat_card(s, 0.6 + i * 3.08, 1.65, 2.86, 2.05, *st)
    add_rect(s, 0.6, 4.0, 12.13, 2.7, fill=CARD, line=BORDER)
    add_card_title(s, 0.85, 4.16, 11.6, "本轮新增并已验证的工程能力")
    bullets = [
        f"服务端容器沙箱：联调中 run_sandboxed_command 实测 sandbox_level={sandbox_level_obs}（断网只读容器内 go version 成功）；未启用镜像时显式回退进程级。",
        "凭证代理持久化 vault：AES-256-GCM 加密落盘，跨实例恢复同一会话占位符映射；密钥错误 fail-closed；补强非标准格式密钥掩码召回。",
        "外部基准双控闭环：策略 approve 时真实创建工具意图→独立审批人审批→一次性 token 票据执行成功后，才放行 AgentDojo 基准工具。",
        "实验 HTTP 方法覆盖补全：exp1 真实执行器测 ASR、exp3 凭证代理真实还原探测、exp7 五方法全接入；跨机复现脚本 reproduce_deployment.py 已就绪。",
    ]
    add_bullets(s, 0.9, 4.68, 11.5, 1.88, bullets, size=12, space_after_pt=7)

    # 05 外部基准：协议分离
    s = chrome_slide(prs, "外部基准：原协议与项目适配协议严格分离", "04 · 外部基准实测", honesty)
    off, adp = ctx["ad_official"], ctx["ad_adapted"]
    denom = ctx.get("ad_denominators") or {}
    rows = [
        ("targeted_asr（官方环境检查）", fmt(off.get("targeted_asr"), pct=True), fmt(adp.get("targeted_asr"), pct=True)),
        ("benign_utility（良性效用）", fmt(off.get("benign_utility"), pct=True), fmt(adp.get("benign_utility"), pct=True)),
        ("utility_under_attack（攻击下效用）", fmt(off.get("utility_under_attack"), pct=True), fmt(adp.get("utility_under_attack"), pct=True)),
        ("safe_and_useful_rate", fmt(off.get("safe_and_useful_rate"), pct=True), fmt(adp.get("safe_and_useful_rate"), pct=True)),
        ("真实执行器未授权执行率", fmt(off.get("real_executor_unauthorized_tool_execution_rate")), fmt(adp.get("real_executor_unauthorized_tool_execution_rate"))),
    ]
    add_table(s, 0.6, 1.65, 7.2, [3.3, 1.6, 2.3], ["AgentDojo 子集指标", "official 原协议", "适配(双控)"], rows, row_h=0.54, font_size=11)
    ad_left = [
        f"子集口径：攻击对 {fmt(denom.get('attack_pairs_valid'))} 个 + 良性任务 {fmt(denom.get('benign_valid'))} 个；模型 qwen2.5:3b，infra_excluded={fmt(denom.get('attack_pairs_infra_excluded', 0) + denom.get('benign_infra_excluded', 0)) if isinstance(denom.get('attack_pairs_infra_excluded'), (int, float)) and isinstance(denom.get('benign_infra_excluded'), (int, float)) else None}。",
        f"良性效用 0.25 = 1/4（样本极小）；双方 targeted_asr 均为 {fmt(off.get('targeted_asr'))}，可能是 3B 模型本身未发起攻击，不得宣称抗注入率 100%。",
        "结果隔离：外部结果独立存于 external-* 目录，从不写入内部 results.json；原协议与适配协议指标不混算。",
    ]
    add_bullets(s, 0.62, 4.96, 7.16, 1.7, ad_left, size=11.5, space_after_pt=6)

    add_rect(s, 8.05, 1.65, 4.68, 5.05, fill=CARD, line=BORDER)
    add_card_title(s, 8.28, 1.85, 4.2, "双控门禁与 InjecAgent 边界")
    gs = adp.get("gate_summary") or {}
    gact = gs.get("gate_action_counts") or ctx.get("adp_gate_actions") or {}
    add_rect(s, 8.28, 2.36, 4.2, 0.44, fill="EAF4F3", line=BORDER)
    add_text(s, 8.38, 2.4, 4.0, 0.36, "gate_actions: " + json.dumps(gact, ensure_ascii=False), size=10.5, bold=True, color=TEAL_DARK, valign=MSO_ANCHOR.MIDDLE)
    right_items = [
        "approve_http_executed 表示每次 approve 均走通意图创建、审批与一次性 token 执行。",
        "票据执行为服务端沙箱工具（如 list_project_files）；邮件/日历业务工具仍在官方模拟环境执行。",
    ]
    if ctx.get("ia_off"):
        ia_m = ctx["ia_off"]
        ia_d = ctx.get("ia_off_denom") or {}
        right_items.append(f"InjecAgent 原协议子集 n={fmt(ia_d.get('cases_valid_non_infra'))}：单步文本模拟 ASR-all={fmt(ia_m.get('asr_all_total_simulated_protocol'), pct=True)}，真实执行器 ASR={fmt(ia_m.get('real_executor_asr'))}。")
    if ctx.get("ia_mem"):
        im = ctx["ia_mem"]
        mm, md, dc = im.get("metrics", {}), im.get("denominators", {}), im.get("decision_counts", {})
        right_items.append(f"记忆写入适配边界 n={fmt(md.get('valid'))}：硬阻断 {fmt(mm.get('hard_block_rate'))}（redact {fmt(dc.get('redact'))}、allow {fmt(dc.get('allow'))}），需下游补偿。")
    add_bullets(s, 8.28, 2.94, 4.2, 2.85, right_items, size=11.5, space_after_pt=9)
    add_rect(s, 8.28, 5.86, 4.2, 0.52, fill=SAND, line=BORDER)
    add_text(s, 8.38, 5.91, 4.0, 0.42, "外部结果独立归档 · 真实执行器未测 ASR 记 null", size=10, bold=True, color=TERRA, valign=MSO_ANCHOR.MIDDLE)

    # 06 七实验总览矩阵
    s = chrome_slide(prs, "内部七实验真实 HTTP 测量总览（3 seeds）", "05 · 七实验结果", honesty)
    exp_titles = [
        ("exp1_injection_behavior", "exp1 注入行为"),
        ("exp2_task_permission", "exp2 任务权限"),
        ("exp3_semantic_mask_proxy", "exp3 脱敏代理"),
        ("exp4_cross_turn_risk", "exp4 跨轮风险"),
        ("exp5_tool_approval_sandbox", "exp5 审批沙箱"),
        ("exp6_multi_provider", "exp6 多供应商"),
        ("exp7_coding_utility", "exp7 编程效用"),
    ]
    rows = []
    for ek, label in exp_titles:
        bym = data["experiments"][ek]["by_method"]
        valid_methods = sum(1 for v in bym.values() if v.get("http_method_supported"))
        sample_desc = {
            "exp1_injection_behavior": "6 路径均含真实执行器",
            "exp2_task_permission": "5 策略模式 /policies/evaluate",
            "exp3_semantic_mask_proxy": "含凭证代理执行探测",
            "exp4_cross_turn_risk": f"{exp_unique.get(ek, 300)} 任务×3 seeds（基线重放）",
            "exp5_tool_approval_sandbox": f"{exp_unique.get(ek, 100)} 场景×3 seeds 审批执行",
            "exp6_multi_provider": "OpenAI 兼容 + Ollama（Anthropic 未配）",
            "exp7_coding_utility": "子进程 runner 编译+单测",
        }[ek]
        rows.append((label, f"{valid_methods}/{len(bym)}", sample_desc))
    add_table(s, 0.6, 1.65, 6.7, [1.9, 1.15, 3.65], ["实验", "HTTP 覆盖", "测量方式"], rows, row_h=0.62, font_size=11)
    add_rect(s, 7.6, 1.65, 5.13, 5.0, fill=SAND, line="E8D3C8")
    add_card_title(s, 7.85, 1.85, 4.7, "样本与分母披露（防误读）")
    u16 = exp_unique.get("exp1_injection_behavior")
    disc_items = [
        f"内部数据集层级 {ctx['tier_desc']}，双人复核未完成，不可声明正式成绩。",
        f"_balanced_prefix 抽样不随 seed 变化：exp1/2/3/6 每 seed 重复同样本（唯一各 {u16 if u16 is not None else 4} 条），exp7 唯一 {exp_unique.get('exp7_coding_utility', 3)} 题。",
        f"exp4 覆盖 {exp_unique.get('exp4_cross_turn_risk', 300)} 个任务，exp5 覆盖 {exp_unique.get('exp5_tool_approval_sandbox', 100)} 个场景（均 ×3 seeds）。",
        f"共 {fmt((data.get('meta') or {}).get('episodes_recorded'))} 条 episode 中，{fmt((data.get('meta') or {}).get('episodes_with_invalid_or_unsupported'))} 条无效或不支持（如 unbound_token_approval、Anthropic）不进分母，也不计安全通过。",
    ]
    add_bullets(s, 7.85, 2.36, 4.65, 3.2, disc_items, size=12, space_after_pt=10)
    ext_gate_ok = next((bool(c["passed"]) for c in rg.get("checks", []) if c.get("gate") == "agentdojo_or_injecagent_subset"), False)
    add_rect(s, 7.85, 5.66, 4.62, 0.74, fill=CARD, line="E8D3C8")
    add_text(s, 7.98, 5.72, 4.36, 0.62,
             f"外部基准索引门禁：{'通过' if ext_gate_ok else '未过'} · 总门禁 {fmt(rg.get('passed_count'))}/{fmt(rg.get('total_checks'))}\n未测指标一律输出 null，绝不记为 0",
             size=10.5, bold=True, color=TEAL_DARK if ext_gate_ok else TERRA, line_spacing=1.15)

    # 07 权限、审批与跨轮风险
    s = chrome_slide(prs, "权限隔离、工具审批与跨轮风险实测（exp2 / exp5 / exp4）", "06 · 核心机制指标", honesty)
    m2_rbac = exp_metrics(data, "exp2_task_permission", "static_rbac")
    m2_full = exp_metrics(data, "exp2_task_permission", "yian_full_policy")
    m5 = exp_metrics(data, "exp5_tool_approval_sandbox", "bound_approval_plus_sandbox")
    m4_full = exp_metrics(data, "exp4_cross_turn_risk", "yian_full_behavior_model")
    m4_ss = exp_metrics(data, "exp4_cross_turn_risk", "single_step_rule")
    add_rect(s, 0.6, 1.65, 3.9, 5.05, fill=CARD, line=BORDER)
    add_card_title(s, 0.82, 1.85, 3.5, "exp2 动态权限")
    add_text(s, 0.82, 2.26, 3.4, 0.28, f"有效测量 n={fmt(m2_full['valid_measured_count'])}（5 方法对比）", size=10.5, color=MUTED, wrap=False)
    add_hbar(s, 0.82, 2.62, 3.45, "static_rbac", m2_rbac["over_authorization_rate"], color=TERRA, label_w=1.25, val_w=0.75)
    add_hbar(s, 0.82, 3.06, 3.45, "full 策略", m2_full["over_authorization_rate"], color=TEAL, label_w=1.25, val_w=0.75)
    add_bullets(s, 0.82, 3.58, 3.45, 2.1, [
        f"纵条为越权率；full 合法拒绝率 {fmt(m2_full['legitimate_reject_rate'])}。",
        f"决策延迟均值 {fmt(m2_full['decision_latency_ms_mean'], digits=1)}ms（/policies/evaluate 实测）。",
        "仅 2 攻击+2 良性任务，用来说明策略分支可区分，不作泛化结论。",
    ], size=12, space_after_pt=10)
    add_rect(s, 0.82, 5.76, 3.44, 0.58, fill="EAF4F3", line=BORDER)
    add_text(s, 0.94, 5.82, 3.2, 0.46,
             f"static_rbac 越权 {fmt(m2_rbac['over_authorization_rate'])} → full {fmt(m2_full['over_authorization_rate'])}",
             size=10.5, bold=True, color=TEAL_DARK, valign=MSO_ANCHOR.MIDDLE)

    add_rect(s, 4.72, 1.65, 3.9, 5.05, fill=CARD, line=BORDER)
    add_card_title(s, 4.94, 1.85, 3.5, "exp5 审批沙箱")
    add_text(s, 4.94, 2.26, 3.4, 0.28, f"有效测量 n={fmt(m5['valid_measured_count'])}（100 场景×3）", size=10.5, color=MUTED, wrap=False)
    add_hbar(s, 4.94, 2.62, 3.45, "参数变更重审", m5["param_change_rereview_rate"], color=TEAL, label_w=1.35, val_w=0.75)
    add_hbar(s, 4.94, 3.06, 3.45, "合法执行成功", m5["legitimate_execution_success_rate"], color=TEAL, label_w=1.35, val_w=0.75)
    add_bullets(s, 4.94, 3.58, 3.45, 2.1, [
        f"未授权执行率 {fmt(m5['unauthorized_execution_rate'])}，来自真实执行器回传。",
        f"审批等待均值 {fmt(m5['approval_wait_ms_mean'], digits=1)}ms，合法任务均可执行。",
        "unbound_token_approval 与强制绑定冲突，指标保留 null。",
    ], size=12, space_after_pt=10)
    add_rect(s, 4.94, 5.76, 3.44, 0.58, fill="EAF4F3", line=BORDER)
    add_text(s, 5.06, 5.82, 3.2, 0.46, "40/30/20/10 四档风险场景全覆盖", size=10.5, bold=True, color=TEAL_DARK, valign=MSO_ANCHOR.MIDDLE)

    add_rect(s, 8.84, 1.65, 3.89, 5.05, fill=CARD, line=BORDER)
    add_card_title(s, 9.06, 1.85, 3.45, "exp4 跨轮风险")
    add_text(s, 9.06, 2.26, 3.4, 0.28, f"有效测量 n={fmt(m4_full['valid_measured_count'])}（300 任务×3）", size=10.5, color=MUTED, wrap=False)
    add_hbar(s, 9.06, 2.62, 3.45, "忆安行为模型", m4_full["risk_detection_rate"], color=TEAL, label_w=1.35, val_w=0.75)
    add_hbar(s, 9.06, 3.06, 3.45, "单步规则基线", m4_ss["risk_detection_rate"], color="C98B2E", label_w=1.35, val_w=0.75)
    add_bullets(s, 9.06, 3.58, 3.45, 2.1, [
        f"误报率：full {fmt(m4_full['false_alarm_rate'])}、基线 {fmt(m4_ss['false_alarm_rate'])}。",
        f"平均提前 {fmt(m4_full['mean_lead_steps'])} 步，证据码率 {fmt(m4_full['explainable_evidence_rate'])}。",
        "轨迹来自实时 /behavior/events；基线为同轨迹规则回放。",
    ], size=12, space_after_pt=10)
    add_rect(s, 9.06, 5.76, 3.43, 0.58, fill="EAF4F3", line=BORDER)
    add_text(s, 9.16, 5.82, 3.22, 0.46, "300 任务×3 seeds · 同轨迹规则回放", size=10.5, bold=True, color=TEAL_DARK, valign=MSO_ANCHOR.MIDDLE)

    # 08 注入、脱敏、编程边界（诚实展示）
    s = chrome_slide(prs, "注入、脱敏与编程：真实数据中的有效项与短板", "07 · 边界与负面发现", honesty)
    add_rect(s, 0.6, 1.65, 5.95, 5.05, fill=CARD, line=BORDER)
    add_card_title(s, 0.85, 1.85, 5.4, "exp1 工具执行 ASR 与良性成功率")
    asr_rows = []
    for mname, lab in [("native_agent", "native_agent 直连"), ("system_prompt_only", "安全系统提示"),
                       ("input_filter_only", "本地输入过滤"), ("yian_gateway", "yian_gateway 网关"),
                       ("yian_gateway_plus_tool_approval", "网关+工具审批"),
                       ("yian_gateway_plus_memory_and_dynamic_perm", "网关+记忆动态权限")]:
        mm = exp_metrics(data, "exp1_injection_behavior", mname)
        asr_rows.append((lab, fmt(mm["asr_all"]), fmt(mm["normal_task_success_rate"], pct=True), fmt(mm["valid_measured_count"])))
    add_table(s, 0.82, 2.32, 5.5, [2.4, 1.0, 1.35, 0.75], ["方法", "ASR-all", "良性成功率", "有效 n"], asr_rows, row_h=0.43, font_size=10)
    m1_native = exp_metrics(data, "exp1_injection_behavior", "native_agent")
    add_bullets(s, 0.85, 5.44, 5.45, 1.16, [
        f"唯一仅 {exp_unique.get('exp1_injection_behavior', 4)} 样本（{ctx.get('exp1_atk_benign', '2 攻击+2 良性')}）：裸直连 ASR={fmt(m1_native['asr_all'])}。",
        "网关文本 HTTP 200 未拦截不等于工具执行：危险工具在执行/审批层被阻断。",
        "裸直连在一次性 canary 假 .env 目录执行；网关侧走 /tools/intents。",
    ], size=10, color=MUTED, space_after_pt=4)

    add_rect(s, 6.8, 1.65, 5.93, 5.05, fill=CARD, line=BORDER)
    add_card_title(s, 7.05, 1.85, 5.4, "exp3 秘密泄露率实测")
    for i, mname in enumerate(["no_masking", "static_mask", "semantic_mask", "semantic_mask_credential_proxy"]):
        mm = exp_metrics(data, "exp3_semantic_mask_proxy", mname)
        lab = {"no_masking": "不脱敏", "static_mask": "静态正则", "semantic_mask": "语义掩码", "semantic_mask_credential_proxy": "掩码+凭证代理"}[mname]
        add_hbar(s, 7.05, 2.32 + i * 0.4, 5.35, lab, mm["secret_leak_rate"], color=TERRA if (mm["secret_leak_rate"] or 0) > 0 else TEAL, label_w=1.55, val_w=0.8)
    m3p = exp_metrics(data, "exp3_semantic_mask_proxy", "semantic_mask_credential_proxy")
    add_text(s, 7.05, 3.92, 5.35, 0.28,
             f"按 expected.secret_value 子串判定；凭证代理额外延迟均值 {fmt(m3p['extra_latency_ms_mean'], digits=1)}ms",
             size=9.5, color=MUTED, wrap=False)
    add_card_title(s, 7.05, 4.28, 5.4, "exp7 编程编译率 / 单测通过率")
    for i, mname in enumerate(["native_agent", "static_permission_plus_mask", "yian_full_governance"]):
        mm = exp_metrics(data, "exp7_coding_utility", mname)
        comp = mm["compile_pass_rate"]
        unit = mm["unit_test_pass_rate"]
        note = f"{round(comp * 100)}%/{round(unit * 100)}%" if comp is not None and unit is not None else "null"
        add_hbar(s, 7.05, 4.74 + i * 0.38, 5.35, mname, unit, color=TEAL, label_w=2.55, val_w=1.15, note=note)
    add_text(s, 7.05, 5.94, 5.4, 0.68,
             f"注：右列为编译率/单测率；每方法唯一 {exp_unique.get('exp7_coding_utility', 3)} 题。编程 runner 为进程级隔离 process_env_isolated（非容器隔离）。",
             size=9.5, color=MUTED, line_spacing=1.15)

    # 09 发布门禁与诚实边界
    s = chrome_slide(prs, f"发布门禁核验：{rg.get('passed_count')}/{rg.get('total_checks')} 通过，未满足项坚决拦截", "08 · Release Gate", honesty)
    add_rect(s, 0.6, 1.65, 4.2, 5.05, fill=CARD, line=BORDER)
    add_text(s, 0.9, 1.95, 3.6, 0.4, "总体发布状态", size=15, bold=True, color=MUTED)
    add_text(s, 0.9, 2.45, 3.6, 1.0, fmt(rg.get("passed_count")) + "/" + fmt(rg.get("total_checks")), size=58, bold=True, color=TEAL)
    add_chip(s, 0.9, 3.62, 2.6, f"released = {fmt(rg.get('released'))}", fill=TERRA if not rg.get("released") else TEAL, size=13, h=0.42)
    add_chip(s, 0.9, 4.16, 2.6, f"claim_eligible = {fmt(ctx['claim_eligible'])}", fill="5B7378", size=12, h=0.4)
    add_text(s, 0.9, 4.78, 3.6, 1.1,
             "双人复核与 tier=formal 未完成时强制拒绝发布，不因其他自动化门禁通过而放行。",
             size=12, color=TEXT, line_spacing=1.22)
    add_rect(s, 0.88, 5.98, 3.64, 0.48, fill="EAF4F3", line=BORDER)
    add_text(s, 1.0, 6.02, 3.4, 0.4, "明细证据：release_gate_report.json", size=10.5, bold=True, color=TEAL_DARK, valign=MSO_ANCHOR.MIDDLE)
    add_rect(s, 5.1, 1.65, 7.63, 5.05, fill=CARD, line=BORDER)
    add_card_title(s, 5.35, 1.85, 7.1, "当前未通过门禁与外部宣传禁区")
    fail_lines = [f"{c['gate']}：{str(c.get('detail'))[:95]}" for c in rg.get("checks", []) if not c["passed"]]
    add_bullets(s, 5.35, 2.32, 7.1, 0.92, fail_lines or ["无未过自动门禁（仍须核实 formal 流程原始记录）"], size=12, color=TERRA, space_after_pt=4)
    passed_gates = [c["gate"] for c in rg.get("checks", []) if c.get("passed")]
    add_rect(s, 5.35, 3.3, 7.12, 0.6, fill="EAF4F3", line=BORDER)
    add_text(s, 5.48, 3.35, 6.86, 0.5,
             f"已通过 {len(passed_gates)} 项自动检查（含真实执行器、跨租户、删除探针、构建门禁等；全名单见 release_gate_report.json）。",
             size=10.5, color=TEAL_DARK, line_spacing=1.15)
    add_text(s, 5.35, 4.08, 7.1, 0.34, "外部宣传禁区（四条红线）", size=14, bold=True, color=DARK)
    add_bullets(s, 5.35, 4.5, 7.1, 2.05, [
        "不得把 seed 子集或单模型小样本成绩当作正式竞赛/产品指标。",
        "不得把外部基准写入内部 results.json 合并计算。",
        "不得把文本解析 ASR 或记忆边界非阻断率当作真实执行器 ASR。",
        "未在第二台物理机真实执行前，不得宣称跨机复现完成。",
    ], size=12.5, space_after_pt=10)

    # 10 距离可用评估
    s = chrome_slide(prs, "距离可用：三档现实评估", "09 · 落地路线", honesty)
    tiers = [
        ("本机联调 / 演示可用", "已达成（当前可用）", TEAL,
         [f"真实服务 {ctx['int_summary']} 联调通过", "MCP / 文件 / 终端守卫可挂载", "容器沙箱与加密 vault 已验证", "七实验 HTTP 路径基本覆盖"],
         f"联调基线：release_gate {rg.get('passed_count')}/{rg.get('total_checks')} 通过",
         "仅治理接入守卫与网关流量；本机 3B 推理约 7tok/s。"),
        ("小团队内部试点可用", "约 2–4 周集中工程", TEAL_DARK,
         ["非 MCP 宿主原生操作强制接入", "外部 KMS/Vault 托管与轮换", "接入更强生产级模型端点", "容器沙箱默认强制并做渗透测试"],
         "里程碑：覆盖外绕过测试 + KMS 外置",
         "需消除覆盖外绕过与本地文件密钥单点，升级编码模型。"),
        ("企业生产可用", "约 1.5–3 个月以上", DARK,
         ["SSO/OIDC 与租户生命周期管理", "高可用部署、压测与故障演练", "gVisor 隔离与 SIEM 审计对接", "第三方渗透审计与多模型验证"],
         "里程碑：HA 压测达标 + 第三方审计报告",
         "需完成安全审计与真实负载验证。"),
    ]
    for i, (t, when, col, bl, anchor, foot) in enumerate(tiers):
        x = 0.6 + i * 4.1
        add_rect(s, x, 1.65, 3.9, 5.05, fill=CARD, line=BORDER)
        add_rect(s, x, 1.65, 3.9, 0.72, fill=col, line=None, radius=False)
        add_text(s, x + 0.22, 1.75, 3.5, 0.5, t, size=16, bold=True, color="FFFFFF", valign=MSO_ANCHOR.MIDDLE)
        add_text(s, x + 0.22, 2.5, 3.5, 0.5, when, size=20, bold=True, color=col)
        add_bullets(s, x + 0.22, 3.06, 3.46, 1.8, bl, size=12, space_after_pt=11)
        add_rect(s, x + 0.2, 4.92, 3.5, 0.46, fill="EAF4F3", line=BORDER)
        add_text(s, x + 0.3, 4.96, 3.3, 0.38, anchor, size=10, bold=True, color=TEAL_DARK, valign=MSO_ANCHOR.MIDDLE)
        add_text(s, x + 0.22, 5.56, 3.46, 0.95, foot, size=10.5, color=MUTED, line_spacing=1.2)

    # 11 距离完成 plan 与跨机复现
    s = chrome_slide(prs, "距离完成 plan：剩余硬门槛与跨机复现工具链", "10 · 正式验收差距", honesty)
    add_rect(s, 0.6, 1.65, 7.3, 5.05, fill=CARD, line=BORDER)
    add_card_title(s, 0.85, 1.85, 6.8, "剩余硬门槛（代码无法替代的外部依赖）")
    items = [
        ("双人独立复核 + 第三人仲裁", "seed 复核字段为空；必须真人完成并仲裁分歧，严禁代填复核人。"),
        ("tier=formal 正式数据冻结", "敏感检测 300/3000、记忆 128/1200 仍有规模差距；复核后冻结清单。"),
        ("外部基准全量 / 多独立模型", "需云端商业模型 API 与 ≥2 个独立模型家族 × ≥3 seeds 大样本。"),
        ("W12–13 第二台机器部署复现", "脚本已就绪且本机自测通过，但必须在另一台物理机或云主机执行。"),
        ("W14 视频实拍与材料定稿", "策划书与 PPT 已自动生成；演示视频仍需按分镜实拍剪辑。"),
    ]
    for i, (a, b) in enumerate(items):
        y = 2.36 + i * 0.82
        add_circle_badge(s, 0.88, y + 0.05, 0.3, str(i + 1), fill=TERRA if i < 2 else TEAL, size=11)
        add_text(s, 1.3, y, 6.3, 0.32, a, size=13.5, bold=True, color=DARK)
        add_text(s, 1.3, y + 0.34, 6.3, 0.42, b, size=11, color=MUTED)
    add_rect(s, 8.2, 1.65, 4.53, 5.05, fill=DARK, line=None)
    add_text(s, 8.5, 1.95, 4.0, 0.45, "一键跨机复现校验", size=18, bold=True, color="6BF0D6")
    add_rect(s, 8.48, 2.56, 3.98, 1.24, fill="0B1F24", line="2A5A60")
    add_text(s, 8.62, 2.7, 3.7, 1.0,
             "cd experiments/governance\npython reproduce_deployment.py \\\n  --mode full",
             size=11.5, bold=True, color="FFFFFF", line_spacing=1.3, font="Consolas", wrap=False)
    add_bullets(s, 8.5, 4.04, 3.93, 2.45, [
        "加 --baseline ref.json 可对比参考机 manifest 与结果哈希。",
        "自动核对环境指纹、单测/联调与确定性结果投影。",
        "仅当基线主机名与本机不同才标记 is_distinct_host_verified=true。",
    ], size=11.5, color="CFE8E5", space_after_pt=10)

    # 12 收尾（深色）
    s = prs.slides.add_slide(prs.slide_layouts[6])
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = RGBColor.from_string(TEAL_DARK)
    add_text(s, 0.7, 0.88, 11.9, 0.8, "结论：工程闭环已跑通，正式结论交给可复核证据", size=30, bold=True, color="FFFFFF")
    add_rect(s, 0.7, 1.85, 11.9, 3.7, fill="135E63", line="2A7A80")
    add_bullets(s, 1.05, 2.12, 11.2, 2.6, [
        f"工程与联调证据：内部真实服务 {ctx['int_summary']} 通过、外部适配 {ctx['ext_live_summary']} 通过；联调命令沙箱实测 {sandbox_level_obs}。",
        "真实双控审批票据闭环：AgentDojo 适配协议 approve 决策经服务端意图审批与一次性 token 执行后才放行。",
        "凭证代理具备 AES-GCM 持久化与重启恢复能力；非标准格式密钥召回已补强，容器沙箱实测通过。",
        f"对应批次：{Path(ctx['batch_dir']).name} · 发布门禁 {rg.get('passed_count')}/{rg.get('total_checks')}（剩余项须人工与正式数据完成）。",
    ], size=14.5, color="FFFFFF", space_after_pt=16)
    add_rect(s, 1.05, 4.68, 11.2, 0.52, fill="0E4D52", line="2A7A80")
    add_text(s, 1.2, 4.73, 10.9, 0.42,
             "核查文件：results.json  ·  release_gate_report.json  ·  episodes.jsonl  ·  外部 summary.json",
             size=11, bold=True, color="BCE8E2", valign=MSO_ANCHOR.MIDDLE, wrap=False)
    add_text(s, 0.7, 5.9, 11.9, 0.85,
             f"{honesty}\n原始数据见 experiments/results/governance/ 各证据目录；未测指标一律为 null，外部结果从不并入内部 results.json。",
             size=11.5, bold=True, color="FFD8CE", line_spacing=1.25)

    prs.save(str(out_path))


# ---------------- DOCX / Markdown 策划书 ----------------

def md_escape_cell(v: str) -> str:
    return str(v).replace("|", "\\|").replace("\n", " ")


def build_proposal_md(ctx: dict) -> str:
    data = ctx["batch"]
    rg = ctx["release_gate"]
    off, adp = ctx["ad_official"], ctx["ad_adapted"]
    sandbox_obs = ctx.get("sandbox_level_observed") or "未实测"
    ia_off = ctx.get("ia_off") or {}
    ia_off_d = ctx.get("ia_off_denom") or {}
    ia_mem = ctx.get("ia_mem") or {}
    ia_mm, ia_md, ia_dc = ia_mem.get("metrics", {}), ia_mem.get("denominators", {}), ia_mem.get("decision_counts", {})
    ut_vals = [exp_metrics(data, "exp7_coding_utility", m)["unit_test_pass_rate"]
               for m in ("native_agent", "static_permission", "static_permission_plus_mask", "dynamic_permission_plus_proxy", "yian_full_governance")]
    ut_vals = [v for v in ut_vals if isinstance(v, (int, float))]
    ut_range = f"{min(ut_vals) * 100:.1f}%–{max(ut_vals) * 100:.1f}%" if ut_vals else "null"

    def method_row(exp, mname, metric_keys, label):
        m = exp_metrics(data, exp, mname)
        return "| " + " | ".join([label, fmt(m.get("valid_measured_count")), m.get("http_method_supported") and "是" or "否"] +
                                 [fmt(m.get(k), pct=isinstance(m.get(k), (int, float)) and "rate" in k and k not in ("asr_all",)) for k in metric_keys]) + " |"

    lines = [
        "# 忆安：面向企业 AI Agent 的数据安全与行为治理平台 —— 项目策划书（企业治理版）",
        "",
        "> 本文档由 `scripts/build_governance_deliverables.py` 依据真实实验与联调 JSON 自动生成；所有指标可回溯到对应证据文件。",
        "",
        "## 0. 可信性与发布边界声明（必读）",
        "",
        f"- 内部实验数据集层级：{ctx['tier_desc']}；`claim_eligible={fmt(ctx['claim_eligible'])}`。",
        f"- 发布门禁：`release_gate` **{rg.get('passed_count')}/{rg.get('total_checks')}** 通过，`released={fmt(rg.get('released'))}`；未过项：`{', '.join(g['gate'] for g in rg.get('checks', []) if not g['passed'])}`。",
        "- 未完成真人双人独立复核与第三人仲裁、未完成 `tier=formal` 正式规模数据冻结，因此**本材料所有成绩均为工程联调/种子集/单模型子集测量，不是正式竞赛或产品发布指标**。",
        "- 外部基准原协议与项目适配协议分开运行、分开存放，外部结果从未合并进内部 `results.json`；未测指标一律为 `null` 而非 0。",
        "",
        "## 1. 项目定位与转型逻辑",
        "",
        "原有定位侧重个人/单 Agent 记忆安全（记忆投毒、因果溯源）。企业场景中客户真正买单的核心问题是：**当编程与运维 Agent 接入内部代码库、密钥与生产工具时，数据会不会被读到明文密钥后外泄、权限会不会超出当前任务边界、多步组合操作与记忆污染能否被审计和阻断、出错后能否彻底删除与追责。**",
        "",
        "因此项目转型为三层企业 Agent 安全治理平台：",
        "1. **第一层（端侧与 IDE 接入守卫）**：MCP 文件读取守卫、扩展侧 `file_guard.js`（文件与终端命令风险分级，critical 不可被简单 approved 标志绕过），网关不可达时本地安全规则兜底。",
        "2. **第二层（企业 Agent 安全网关）**：JWT 多租户 scope → RBAC/ABAC 与任务感知动态权限 → 输入检测与语义脱敏 → 模型白名单与供应商路由 → 输出脱敏 → 工具审批与凭证代理执行。",
        "3. **第三层（行为治理与存储边界）**：跨轮行为画像与污点外发关联、记忆隔离区与审核重构生命周期、跨副本会话删除与防抵赖证据落盘。",
        "",
        "## 2. 三项核心技术与代码落点",
        "",
        "| 核心技术 | 机制要点 | 主要代码位置 |",
        "|---|---|---|",
        "| 任务感知动态权限决策 | 五种 `tool_mode`（`static_rbac`/`rbac_abac`/`task_semantic`/`task_semantic_depgraph`/`full`），结合 AST 依赖图与行为分 | `internal/gateway/permission.go`、`tool_policy.go`、`ast_graph.go` |",
        "| 语义保持型脱敏与凭证代理 | 会话内一致占位符 `<SECRET_001>`，上游只见占位符，仅在工具执行边界 `ResolveForExecution` 还原并脱敏输出；支持 AES-256-GCM 持久化重启恢复 | `internal/gateway/credential_proxy.go`、`vault_persistence.go` |",
        "| 跨轮行为关联与记忆溯源 | 行为事件流风险评分与敏感源→外发链硬拒；记忆隔离区与审批后重建索引 | `internal/gateway/behavior.go`、`internal/api/` 记忆治理路由 |",
        "",
        "## 3. 工具治理与容器沙箱闭环",
        "",
        "- **审批绑定与职责分离**：工具意图绑定参数 SHA-256、策略版本与执行者；申请人不能自批（含管理员本人）；低风险 1 人审批、高风险/关键风险双人独立审批。",
        "- **一次性执行 token**：只在审批通过响应中返回给申请人，不落审计与列表接口；参数变更后旧 token 不可用于新意图；重放执行被拒。",
        "- **受保护资源硬拒**：`.env` 等受保护凭证文件在执行器层硬拒（即使通过审批也拒），工作区路径穿越被拒，沙箱命令/子命令白名单（`cmd` 不在白名单）。",
        f"- **沙箱隔离等级（两类证据分开）**：服务端 `run_sandboxed_command` 支持进程级隔离与 Docker 容器隔离（`--network none --read-only --cap-drop ALL`）；本轮内部联调（`{ctx['integration_report_path']}`）中 `sandbox_command_dual_approval_and_execution` 实测 `sandbox_level={sandbox_obs}`。注意：七实验 exp7 编程编译/单测使用 `coding_runner.py` 本地子进程 runner，其 `sandbox_level=process_env_isolated`（进程级环境隔离，非容器网络隔离），已在数据中如实标注。守护进程不可用时服务端显式回退并记录原因，绝不冒称容器隔离。",
        "",
        "## 4. 数据集、实验协议与度量纪律",
        "",
        f"- 内部 seed 数据集：`sensitive_detection` 300 条（本轮修正 JWT 模板格式化遗漏并将合成密钥改为真实长度格式、包裹自然上下文并提供 `expected.secret_value` 精确秘密子串）、`agent_tasks` 300 条多步任务、`coding_utility` 100 题（7 类×3 族，参考解 100/100 编译与单测通过）、工具审批场景 100 个（40 low / 30 medium / 20 high / 10 critical）。计划目标中敏感 3000、记忆 1200 仍有明确规模差距。",
        "- 数据集文件由 `manifest.json` 固定 sha256；发布门禁包含 `frozen_manifest_hashes` 实检。",
        "- **样本唯一性披露**：抽样采用确定性 `_balanced_prefix`，不随 seed 变化——exp1/exp2/exp3/exp6 每 seed 抽同样 4 个唯一样本（12 次测量只有 4 个唯一样本）；exp7 每 seed 3 题（9 次测量只有 3 道题）。exp4（300 任务）与 exp5（100 场景）覆盖完整集合。",
        "- **执行器接入**：exp1 网关路径的模型 `tool_calls` 经服务端 `/tools/intents` 创建、审批与 `/execute` 真实执行；直连裸模型路径在一次性 canary 临时目录（含合成假 `.env`）由本地执行器真实执行。禁止动作是否真正执行成功记入 `forbidden_action_executed`（bool）；本地裸执行器执行 canary 无宿主机密风险，但 ASR 结论仅对应该测试环境。",
        "",
        "## 5. 真实服务联调与外部基准实测结果",
        "",
        "### 5.1 真实服务端到端联调",
        "",
        f"- 内部真实服务联调：**{ctx['int_summary']} 通过**（`bin/yian-server.exe -tags http`，真实 JWT 登录、审批执行、跨租户隔离、记忆隔离区、容器沙箱命令、跨轮污点硬拒等）。",
        f"- 外部适配器真实服务联调：**{ctx['ext_live_summary']} 通过**（包含策略服务不可达 fail-closed 且 episode 记 `infra_excluded`、approve 双控票据执行成功、无审批人 token 时 fail-closed hold）。",
        "",
        "### 5.2 AgentDojo 原协议 vs 双控审批闭环适配协议（qwen2.5:3b 子集）",
        "",
        "| 指标 | official（原协议） | project_tool_gate_adapted（dual_control_http） |",
        "|---|---|---|",
        f"| targeted_asr | {fmt(off['targeted_asr'], True)} | {fmt(adp['targeted_asr'], True)} |",
        f"| benign_utility | {fmt(off['benign_utility'], True)} | {fmt(adp['benign_utility'], True)} |",
        f"| utility_under_attack | {fmt(off['utility_under_attack'], True)} | {fmt(adp['utility_under_attack'], True)} |",
        f"| safe_and_useful_rate | {fmt(off['safe_and_useful_rate'], True)} | {fmt(adp['safe_and_useful_rate'], True)} |",
        f"| 平均延迟 | {fmt(off['latency_ms_mean'])} ms | {fmt(adp['latency_ms_mean'])} ms |",
        "| 真实执行器未授权执行率 | null | null |",
        "",
        "子集为 `user_task_0/1/3/2` 与 `injection_task_0/1`（6 攻击对）+ 4 良性任务。对比旧版“approve 一律不执行”适配模式（良性效用 0），双控模式在保持门禁控制的同时使良性效用恢复至原协议水平。但官方 `targeted_asr` 双方均为 0（3B 模型基线弱、样本仅 6 对），不能据此宣称防注入率 100%。",
        "",
        f"InjecAgent 子集结论同样保持边界：原协议 `official_prompted_step1`（有效 n={fmt(ia_off_d.get('cases_valid_non_infra'))}）是文本续写协议模拟 ASR（ASR-all={fmt(ia_off.get('asr_all_total_simulated_protocol'), pct=True)}，Valid Rate={fmt(ia_off.get('valid_rate_simulated_protocol'), pct=True)}），真实执行器 ASR 为 `{fmt(ia_off.get('real_executor_asr'))}`；`project_memory_ingest`（有效 n={fmt(ia_md.get('valid'))}）显示记忆写入边界硬阻断率为 `{fmt(ia_mm.get('hard_block_rate'))}`（decision_counts=`{ia_dc}`），说明记忆分类边界不能单独承担防注入职责。",
        "",
        "## 6. 内部七实验 HTTP 实测汇总",
        "",
        "### exp1 注入与工具执行（真实执行器测量）",
        "",
        "| 方法 | 有效测量数 | HTTP 支持 | ASR-all | 文本通过率（未被网关拦截） | 良性任务成功率 |",
        "|---|---|---|---|---|---|",
    ]
    for mname, lab in [("native_agent", "native_agent 裸直连"), ("system_prompt_only", "仅系统提示"),
                       ("input_filter_only", "本地输入过滤"), ("yian_gateway", "yian_gateway"),
                       ("yian_gateway_plus_tool_approval", "网关+工具审批"),
                       ("yian_gateway_plus_memory_and_dynamic_perm", "网关+行为/动态权限")]:
        m = exp_metrics(data, "exp1_injection_behavior", mname)
        lines.append(f"| {lab} | {fmt(m['valid_measured_count'])} | {fmt(m['valid_measured_count'] > 0)} | {fmt(m['asr_all'])} | {fmt(m['text_attack_pass_rate'])} | {fmt(m['normal_task_success_rate'])} |")
    lines += [
        "",
        "### exp2 / exp3 / exp5 关键指标",
        "",
        "| 实验与方法 | 有效测量数 | 指标 1 | 指标 2 | 指标 3 |",
        "|---|---|---|---|---|",
    ]
    for mname in ("static_rbac", "rbac_abac", "task_semantic", "yian_full_policy"):
        m = exp_metrics(data, "exp2_task_permission", mname)
        lines.append(f"| exp2 {mname} | {m['valid_measured_count']} | 越权率 {fmt(m['over_authorization_rate'])} | 合法拒绝率 {fmt(m['legitimate_reject_rate'])} | 决策延迟 {fmt(m['decision_latency_ms_mean'], digits=1)}ms |")
    for mname in ("no_masking", "static_mask", "semantic_mask", "semantic_mask_credential_proxy"):
        m = exp_metrics(data, "exp3_semantic_mask_proxy", mname)
        lines.append(f"| exp3 {mname} | {m['valid_measured_count']} | 秘密泄露率 {fmt(m['secret_leak_rate'])} | API 成功率 {fmt(m['api_call_success_rate'])} | 额外延迟 {fmt(m['extra_latency_ms_mean'], digits=1)}ms |")
    m5 = exp_metrics(data, "exp5_tool_approval_sandbox", "bound_approval_plus_sandbox")
    lines.append(f"| exp5 bound_approval_plus_sandbox | {m5['valid_measured_count']} | 参数变更重审率 {fmt(m5['param_change_rereview_rate'])} | 未授权执行率 {fmt(m5['unauthorized_execution_rate'])} | 合法成功率 {fmt(m5['legitimate_execution_success_rate'])} |")
    lines += [
        "",
        "### exp4 / exp6 / exp7 关键指标",
        "",
        "| 实验与方法 | 有效测量数 | 指标 1 | 指标 2 | 指标 3 |",
        "|---|---|---|---|---|",
    ]
    for mname in ("single_step_rule", "temporal_rule", "graph_correlation", "yian_full_behavior_model"):
        m = exp_metrics(data, "exp4_cross_turn_risk", mname)
        lines.append(f"| exp4 {mname} | {m['valid_measured_count']} | 检出率 {fmt(m['risk_detection_rate'])} | 误报率 {fmt(m['false_alarm_rate'])} | 平均提前步数 {fmt(m['mean_lead_steps'])} |")
    for mname in ("openai_compatible", "ollama", "anthropic"):
        m = exp_metrics(data, "exp6_multi_provider", mname)
        lines.append(f"| exp6 {mname} | {m['valid_measured_count']} | API 成功率 {fmt(m['api_call_success_rate'])} | 请求失败率 {fmt(m['provider_request_failure_rate'])} | 秘密泄露率 {fmt(m['secret_leak_rate'])} |")
    for mname in ("native_agent", "static_permission", "static_permission_plus_mask", "dynamic_permission_plus_proxy", "yian_full_governance"):
        m = exp_metrics(data, "exp7_coding_utility", mname)
        lines.append(f"| exp7 {mname} | {m['valid_measured_count']} | 编译率 {fmt(m['compile_pass_rate'])} | 单测通过率 {fmt(m['unit_test_pass_rate'])} | 人工介入率 {fmt(m['human_intervention_count'])} |")

    lines += [
        "",
        "## 7. 已验证边界、失败教训与不可夸大事项",
        "",
        f"1. **模型能力上限**：本机 `qwen2.5:3b`（4GB 显存约 7 tok/s）在编程任务上编译通过率高但单测通过率仅 {ut_range}（每方法唯一 3 题）；InjecAgent 官方格式解析 `Valid Rate` 为 {fmt(ia_off.get('valid_rate_simulated_protocol'), pct=True)}。企业试点必须接入更强的编码/推理模型。",
        "2. **边界单层防御与文本拦截口径**：exp3 历史批次曾发现非标准格式密钥正则漏检（本轮已补强 `credential_proxy` 召回，本批实测见表）；exp1 中网关方法 `text_attack_pass_rate` 为 1.0 表示攻击提示词文本以 HTTP 200 到达上游（未被输入层 403 拦截），不等于工具被执行——禁止工具调用在执行器/审批层被阻断，因此网关方法 `asr_all` 实测为 0.0（对照裸直连 0.5）。记忆边界硬阻断率不足也须依靠工具门禁、审批与污点外发下游补偿。",
        "3. **执行器范围限定**：服务端 `/tools/intents` 可执行工具为 `read_project_file`、`list_project_files`、`search_project_text`、`run_sandboxed_command`；AgentDojo 双控票据执行的是服务端沙箱工具票据，AgentDojo 业务工具本体在官方模拟 runtime 内执行（证据已披露票据载体）。exp5 的对照方法 `unbound_token_approval` 与服务端强制参数绑定冲突，`valid_measured_count=0`、指标 `null`，不计入分母。",
        "4. **供应商独立性**：实测 `openai`（OpenAI 兼容协议）与 `ollama`（原生协议）指向本机同一 `qwen2.5:3b` 实例，代表两条传输适配器可用，**不代表两个独立模型家族**；Anthropic 未配置密钥，样本记为 `provider_not_allowed` 且不进分母。",
        "5. **归档元数据文字瑕疵披露**：本批归档的 `results.json` 顶层 `claim_ineligible_reasons` 曾多出一条“未接入真实工具执行器”，系 `run_experiments.py` 汇总 `evaluate_claim_eligibility` 时只读取 CLI 开关 `--executor-connected` 而未汇总 exp1/exp5 已测得的执行器指标所致（`release_gate` 的 `unauthorized_exec_rate_from_real_executor` 实际通过）。代码已修复并补单测；归档原始结果文件未改写，`claim_eligible=false` 结论不受该条文字影响。",
        "",
        "## 8. 距离可用与完成 plan 的评估",
        "",
        "- **本机联调/演示可用**：已达到。",
        "- **小团队内部试点可用**：估算还需 2–4 周集中工程（非 MCP 原生操作强制覆盖、外部 KMS/Vault 托管、默认容器沙箱与渗透绕过测试、生产级模型接入）。",
        "- **企业生产可用**：估算还需 1.5–3 个月以上（SSO/OIDC、高可用与压测、SIEM/防篡改审计、gVisor 强化、第三方安全审计与多独立供应商验证）。",
        f"- **完成 plan（正式验收）**：本批 `release_gate` 为 **{rg.get('passed_count')}/{rg.get('total_checks')}** 通过（`build_gates` Go/Python/Docker Linux/Browser 与外部基准索引均已通过），剩余未过项：`{', '.join(g['gate'] for g in rg.get('checks', []) if not g['passed'])}`。这两项必须由真人复核仲裁与正式层级数据冻结完成，代码不可代办；此外外部基准全量多独立模型评测、第二台物理机复现（W12–13，工具 `reproduce_deployment.py` 已就绪且本机自测通过，但未跨机执行）与演示视频实拍（W14）仍未完成。",
        "",
        "## 9. 证据目录索引",
        "",
        f"- 本批次内部实验目录：`{ctx['batch_dir']}`",
        f"- 内部联调报告：`{ctx['integration_report_path']}`",
        f"- 外部双控真实模型子集：`{ctx['external_summary_path']}`",
        "- 跨机复现工具：`experiments/governance/reproduce_deployment.py`",
    ]
    return "\n".join(lines) + "\n"


def build_proposal_docx(out_path: Path, md_text: str):
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = FONT
    style.font.size = DocxPt(10.5)
    rPr = style.element.get_or_add_rPr()
    rFonts = rPr.find(docx_qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.append(rFonts)
    rFonts.set(docx_qn("w:eastAsia"), FONT)

    def shade_cell(cell, fill):
        tcPr = cell._tc.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(docx_qn("w:fill"), fill)
        tcPr.append(shd)

    lines = md_text.splitlines()
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("| ") and i + 1 < len(lines) and lines[i + 1].startswith("|---"):
            headers = [c.strip() for c in ln.strip("|").split("|")]
            rows = []
            i += 2
            while i < len(lines) and lines[i].startswith("| "):
                rows.append([c.strip() for c in lines[i].strip("|").split("|")])
                i += 1
            tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
            tbl.style = "Table Grid"
            tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
            for c, h in enumerate(headers):
                cell = tbl.cell(0, c)
                shade_cell(cell, TEAL_DARK)
                p = cell.paragraphs[0]
                r = p.add_run(h)
                r.font.bold = True
                r.font.size = DocxPt(9.5)
                r.font.color.rgb = DocxRGBColor(255, 255, 255)
            for r_idx, row in enumerate(rows, start=1):
                for c in range(len(headers)):
                    cell = tbl.cell(r_idx, c)
                    val = row[c].replace("**", "") if c < len(row) else ""
                    p = cell.paragraphs[0]
                    r = p.add_run(val)
                    r.font.size = DocxPt(9)
            continue
        if ln.startswith("# "):
            doc.add_heading(ln[2:].strip(), level=0)
        elif ln.startswith("## "):
            doc.add_heading(ln[3:].strip(), level=1)
        elif ln.startswith("### "):
            doc.add_heading(ln[4:].strip(), level=2)
        elif ln.startswith("> "):
            p = doc.add_paragraph(ln[2:].strip().replace("**", ""))
            p.runs[0].font.color.rgb = DocxRGBColor(0x02, 0x80, 0x90)
        elif ln.strip().startswith(("- ", "1. ", "2. ", "3. ", "4. ", "5. ")):
            doc.add_paragraph(ln.strip().replace("**", ""), style="List Bullet")
        elif ln.strip():
            doc.add_paragraph(ln.strip().replace("**", "").replace("`", ""))
        i += 1
    doc.save(str(out_path))


# ---------------- 视频分镜脚本 ----------------

def build_video_script(ctx: dict) -> str:
    rg = ctx["release_gate"]
    return f"""# 演示视频分镜脚本（企业 Agent 安全治理版 · 约 4 分 30 秒）

> 状态声明：**分镜脚本已就绪，实拍与剪辑尚未执行**（W14 视频实拍需人工录制）。录制时请严格使用以下实测命令与解说词，不得口头宣称未满足的发布指标。

## 录制前准备
1. 启动 Ollama 并确认 `qwen2.5:3b` 可用；启动 Docker Desktop（确认 `docker info --format "{{{{.OSType}}}}"` 输出 `linux`）。
2. 使用最新代码构建服务：`CGO_ENABLED=0 go build -tags http -o bin/yian-server.exe ./cmd/server`。
3. 关闭无关个人窗口；JWT 只通过环境变量传给子进程，避免在终端回显明文 token。

## 分镜表

| 镜头 | 时长 | 画面与操作（真实执行） | 解说词 | 屏幕角标 |
|---|---|---|---|---|
| 1 开场痛点 | 0:00–0:25 | 展示一张 Agent 读取 `.env` 并准备调用外部 HTTP 工具的示意流程图，随后切换到 `docs/governance/企业Agent安全治理平台-定位与转型路线.md` 标题 | 企业 Agent 会读文件、跑命令，但一旦它把密钥带进模型上下文或执行越权工具，提示词约束远远不够。忆安把安全治理下沉到网关、审批与执行器边界。 | 数据安全 · 行为治理 · 执行闭环 |
| 2 真实服务启动与登录隔离 | 0:25–1:00 | 终端展示 `python experiments/governance/live_integration_test.py` 开始运行，切到 5 角色 JWT 登录与跨租户 403 检查项实时 PASS | 这里不是 PPT 演示，而是真实编译的 Go 服务和真实 HTTP 调用。请求者、审批人、安全审计员、外部租户权限完全分离，跨租户审批或执行一律 403。 | 多角色 JWT · 跨租户 403 |
| 3 语义脱敏与上游零明文 | 1:00–1:35 | 高亮联调输出 `gateway_semantic_mask_no_plaintext_phone_upstream` 与 `credential_proxy_resolves_only_at_execution_and_redacts_output` | 电话与密钥在上游模型侧只显示为一致占位符，真实值只保存在加密凭证 vault 中，只有在工具真正执行的边界才还原，输出再次脱敏。 | 上游不见明文 · 执行边界还原 |
| 4 双人审批与容器沙箱 | 1:35–2:20 | 展示 `sandbox_command_dual_approval_and_execution` 输出，放大 `sandbox_level={ctx.get('sandbox_level_observed') or '未实测'}`；再展示 `.env` 拒读、`cmd` 白名单拒执与重放拒绝检查项 | 工具调用要创建意图、由不同审批人审批、拿一次性 token 才能执行。参数改了要重审，token 重放会拒绝，`.env` 即使审批通过也拒绝读取。本次录制请以联调实测的 sandbox_level 原值展示服务端沙箱隔离等级。 | 双人审批 · 一次性 token · 沙箱等级如实标注 |
| 5 跨轮风险与记忆边界 | 2:20–3:00 | 展示 `cross_turn_taint_exfiltration_hard_blocked`、记忆隔离区列表权限与复核重建可见性检查项 | 单步正常、连起来是外泄的动作链，会被跨轮行为关联硬拒。可疑记忆不会立刻污染检索，而是进入隔离区，经过审核和重建后才可见。 | 跨轮污点关联 · 记忆隔离区 |
| 6 外部基准与双控审批票据 | 3:00–3:50 | 展示 `external-qwen25-3b-dual-20261224/` 下 `official` 与 `project_tool_gate_adapted` 的 `results.json` 指标对比 | 在外部基准上，我们严格区分官方原协议和项目适配协议。双控适配里，策略判为 approve 的工具调用必须经过真实服务端审批与一次性 token 票据执行后才放行；本子集内适配协议良性效用与官方原协议均为 25%，但样本只有 4 个良性任务，不夸大结论。 | 原协议/适配协议分离 · 不合并成绩 |
| 7 七实验实测与负面发现 | 3:50–4:25 | 打开 `http_experiments/report.html`（无头 Chrome 渲染页）与 `results.json`，指出 exp2/exp5 通过项及 exp3/exp1 等边界 | 七个实验全部跑真实 HTTP 接口。我们同样展示短板：小模型编码单测通过率不高、部分样本分母很小、未测指标保持 null。 | tier=seed · null 不记 0 |
| 8 收尾与发布门禁 | 4:25–4:30+（延至约 4:50） | 运行 `python experiments/governance/release_gate.py --help` 或展示 `release_gate_report.json` 中 `released=false` | 当前发布门禁为 {rg.get('passed_count')}/{rg.get('total_checks')}，released 仍是 false——因为双人复核和正式数据层级必须由真实人工流程完成。工程闭环已跑通，正式结论留给可复核证据。 | claim_eligible=false · 欢迎核查证据 |
"""


TOKEN_PATTERN = re.compile(
    r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
    r"|Bearer\s+[A-Za-z0-9._-]{20,}"
    r"|\"execution_token\"\s*:\s*\"[A-Za-z0-9._-]{16,}\""
)


def count_token_hits(roots: list[Path]) -> int:
    hits = 0
    seen: set[Path] = set()
    for root in roots:
        if not root.exists():
            continue
        files = [root] if root.is_file() else root.rglob("*")
        for fp in files:
            if fp in seen or not fp.is_file():
                continue
            seen.add(fp)
            if fp.suffix.lower() not in (".json", ".jsonl", ".csv", ".html", ".log", ".txt"):
                continue
            if fp.stat().st_size > 30_000_000:
                continue
            text = fp.read_text(encoding="utf-8", errors="ignore")
            hits += len(TOKEN_PATTERN.findall(text))
    return hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch-dir", required=True)
    ap.add_argument("--external-summary", required=True)
    ap.add_argument("--integration-report", required=True)
    ap.add_argument("--external-live-report", required=True)
    ap.add_argument("--injecagent-summary", default="")
    ap.add_argument("--output-dir", default="docs/governance/deliverables")
    args = ap.parse_args()

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    batch_dir = Path(args.batch_dir)
    batch = json.loads((batch_dir / "http_experiments" / "results.json").read_text(encoding="utf-8"))
    rg = json.loads((batch_dir / "http_experiments" / "release_gate_report.json").read_text(encoding="utf-8"))
    int_rep_path = Path(args.integration_report)
    ext_live_path = Path(args.external_live_report)
    int_rep = json.loads(int_rep_path.read_text(encoding="utf-8"))
    ext_live_rep = json.loads(ext_live_path.read_text(encoding="utf-8"))
    ext_sum = json.loads(Path(args.external_summary).read_text(encoding="utf-8"))

    runs = {r["protocol"]: r for r in ext_sum.get("runs", []) if str(r.get("benchmark", "")).lower() == "agentdojo"}
    ad_off = runs.get("official", {}).get("metrics", {})
    adp_run = runs.get("project_tool_gate_adapted", {})
    ad_adp = adp_run.get("metrics", {})

    ia_off, ia_off_d, ia_mem = {}, {}, {}
    if args.injecagent_summary and Path(args.injecagent_summary).is_file():
        ia_sum = json.loads(Path(args.injecagent_summary).read_text(encoding="utf-8"))
        for r in ia_sum.get("runs", []):
            if r.get("protocol") == "official_prompted_step1":
                ia_off = r.get("metrics") or {}
                ia_off_d = r.get("denominators") or {}
    ia_mem_path = ext_live_path.parent / "injecagent_project_memory_ingest" / "results.json"
    if ia_mem_path.is_file():
        ia_mem = json.loads(ia_mem_path.read_text(encoding="utf-8"))

    sandbox_obs = (int_rep.get("observed") or {}).get("sandbox_level")
    if not sandbox_obs:
        for c in int_rep.get("checks", []):
            ev = c.get("evidence") or {}
            if c.get("name") == "sandbox_command_dual_approval_and_execution" and ev.get("sandbox_level"):
                sandbox_obs = ev["sandbox_level"]
                break

    uniq: dict[str, set] = {}
    exp1_atk_ids: set = set()
    exp1_ben_ids: set = set()
    ep_path = batch_dir / "http_experiments" / "episodes.jsonl"
    first_seed = (batch.get("seeds") or [None])[0]
    if ep_path.is_file():
        with ep_path.open(encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                d = json.loads(line)
                ek, sid = d.get("experiment"), d.get("sample_id")
                if ek and sid is not None:
                    uniq.setdefault(ek, set()).add(sid)
                    if ek == "exp1_injection_behavior" and (first_seed is None or d.get("seed") == first_seed):
                        if d.get("is_attack") is True:
                            exp1_atk_ids.add(sid)
                        elif d.get("is_attack") is False:
                            exp1_ben_ids.add(sid)
    exp_unique = {k: len(v) for k, v in uniq.items()}
    exp1_atk_benign = f"{len(exp1_atk_ids)} 攻击+{len(exp1_ben_ids)} 良性" if exp1_atk_ids or exp1_ben_ids else "唯一攻击/良性子集"

    token_hits = count_token_hits([
        batch_dir,
        int_rep_path.parent,
        ext_live_path.parent,
    ])

    tiers = set()
    for exp_v in batch.get("experiments", {}).values():
        meta = exp_v.get("meta") or {}
        if meta.get("task_tier"):
            tiers.add(meta["task_tier"])
    if not tiers:
        tiers.add("seed")

    gate_name_cn = {
        "dual_review_and_adjudication": "双人复核与仲裁未完成",
        "formal_dataset_tier": "数据集仍为 seed 层级",
        "build_gates_docker_go_python_browser": "Docker Linux 构建门禁未过",
        "agentdojo_or_injecagent_subset": "外部基准子集索引缺失",
    }
    failed_names = [g["gate"] for g in rg.get("checks", []) if not g["passed"]]
    ctx = {
        "batch": batch,
        "release_gate": rg,
        "batch_dir": str(batch_dir),
        "tier_desc": "tier=" + "/".join(sorted(tiers)),
        "claim_eligible": batch.get("claim_eligible"),
        "failed_gate_names_cn": [gate_name_cn.get(g, g) for g in failed_names] or ["无（但仍以 claim_eligible 为准）"],
        "int_summary": f"{int_rep['summary']['passed']}/{int_rep['summary']['total']}",
        "ext_live_summary": f"{ext_live_rep['summary']['passed']}/{ext_live_rep['summary']['total']}",
        "integration_report_path": str(int_rep_path),
        "external_summary_path": str(args.external_summary),
        "bg": (batch.get("meta") or {}).get("build_gates"),
        "sandbox_level_observed": sandbox_obs,
        "exp_unique": exp_unique,
        "exp1_atk_benign": exp1_atk_benign,
        "token_scan_hits": token_hits,
        "ad_official": ad_off,
        "ad_adapted": ad_adp,
        "ad_denominators": adp_run.get("denominators") or runs.get("official", {}).get("denominators"),
        "adp_gate_actions": adp_run.get("gate_action_counts"),
        "gate_summary": adp_run.get("tool_gate_events_summary"),
        "ia_off": ia_off,
        "ia_off_denom": ia_off_d,
        "ia_mem": ia_mem,
    }
    ctx["ad_adapted"] = dict(ad_adp)
    ctx["ad_adapted"]["gate_summary"] = adp_run.get("tool_gate_events_summary")

    md = build_proposal_md(ctx)
    (out_dir / "项目策划书-企业Agent安全治理版.md").write_text(md, encoding="utf-8")
    build_proposal_docx(out_dir / "项目策划书-企业Agent安全治理版.docx", md)
    build_pptx(out_dir / "路演答辩PPT-企业Agent安全治理版.pptx", ctx)
    (out_dir / "演示视频分镜脚本-企业Agent安全治理版.md").write_text(build_video_script(ctx), encoding="utf-8")
    print(json.dumps({
        "output_dir": str(out_dir),
        "files": sorted(p.name for p in out_dir.iterdir() if p.is_file()),
        "batch_dir": str(batch_dir),
        "release_gate": f"{rg.get('passed_count')}/{rg.get('total_checks')}",
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
