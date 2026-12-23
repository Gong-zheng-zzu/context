"""按实测数据修订 PPT 中的断言，并补一页"实测结果"。

原则：只改与数据不符的表述，不动版式与动画；原文另存备份，修订版输出为新文件。
"""

from __future__ import annotations

import copy
import shutil
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE_TYPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu, Inches, Pt

DESKTOP = Path(r"C:/Users/宫正行/Desktop")
SOURCE = DESKTOP / "忆安智护（最新版）（多动画）(3).pptx"
BACKUP = DESKTOP / "忆安智护（最新版）（多动画）(3)-修订前备份.pptx"
TARGET = DESKTOP / "忆安智护（数据修订版）.pptx"

# (幻灯片序号, 原文片段, 替换文本)
PARAGRAPH_EDITS = [
    (10, "命名空间物理隔离", "作用域逻辑隔离"),
    (10, "局域网内 100% 私有化极轻量运行", "局域网内全组件本地部署、极轻量运行"),
    (13, "对此类长周期攻击漏报率极高",
     "对此类长周期攻击几乎无感：外部基准 InjecAgent 中隐式注入的阻断率仅 0–10%"),
    (13, "Namespace 物理隔离", "作用域逻辑隔离"),
    (13, "Qdrant 命名空间分区存储，检索时网关强制绑定 JWT 凭证，物理底层斩断越权召回死角",
     "Qdrant 单集合并按 elder_id 强制 payload 过滤，检索时绑定 JWT 作用域；按老人做逻辑隔离而非一人一库，避免数百集合带来的运维成本"),
    (14, "DeID 对角线优势指标 ≈1，原说话人特征被全面斩断",
     "声纹在本地链路完成物理剥离；因缺少真实语音基准，本轮不报告 EER 等量化指标"),
    (15, "其余长者的休克预警、用药趋势诊疗跌落度非歧视偏差差达极高合规水平",
     "其余长者的休克预警与用药趋势未见显著偏差；公平性尚无基准，列为后续验证项"),
    (18, "六个维度全面领先，重新定义养老数据安全与长期记忆 AI 基础设施",
     "六维中四项已有公开基准或留出集数据支撑，两项待补（见实验报告附录 A）"),
    (23, "精心清洗清洗、编排和脱敏200份长者电子生理档案、500份体检综合报表、1000条连续医疗用药医嘱以及3000条饱含口语高噪声的跨多会话照护交互数据",
     "清洗、编排并脱敏 100 份长者电子生理档案、9,809 条一线护理记录（含用药医嘱描述）、2,000 条跨多会话照护交互事件"),
    (23, "针对性搜集和伪造3000条覆盖30种高敏类别的隐私泄露敏感字样本、500条字符变形及多语种空格分隔绕过载荷，以及长周期攻击样本",
     "构建 20,854 条敏感信息样本（中文 6,677 + 英文 14,177）、3,200 条对抗变形样本（800×4）、600 条对抗攻击样本（6 类各 100 条）；另接入公开基准 LoCoMo（495 查询）与 InjecAgent（2,108 条）做外部校验"),
    (5, "未来五年护理员岗位缺口：40–59岁占比 83.25%；30岁以下离职倾向近20%",
     "未来五年护理员岗位缺口（人社部 2021 预测）：40–59岁占比 83.25%；30岁以下离职倾向近20%"),
    (24, "将引发养老行业 69% 重度流失 的文书填报，转为床前\"大白话录入\"；系统自动因果纠偏、重组输出标准日志，填补 500 万从业资源缺口",
     "把占护士工作时间 79% 的文书填报（KLAS 2025），转为床前\"大白话录入\"；系统自动纠偏、重组输出标准护理日志，缓解一线人力缺口"),
    (24, "院内局域网闭环确保 100% 本地安全", "院内局域网闭环、数据不出内网"),
    (22, "打印CLC模型公式性能", "打印 PCCM 模型公式性能"),
    # 第二遍：去掉无依据的绝对化与"司法级"表述
    (9, "司法级只读证据链条。", "可复核的只读证据链条。"),
    (13, "五层安检防护网与司法级黑匣子审计", "五层安检防护网与只读审计黑匣子"),
    (13, "ADL 司法级取证黑匣子", "ADL 取证审计黑匣子"),
    (24, "从表层遮蔽到纯数学级粉碎", "从表层遮蔽到参数级粉碎"),
    (24, "采用纯数学级机器遗忘，擦除退院老人特征残影的高维参数，彻底粉碎衍生记忆痕迹，完美打通《个保法》第 28 条合规壁垒。",
     "采用梯度正交的参数级遗忘，擦除退院老人特征残影（遗忘强度待测）；存储侧物理删除并以五类存储计数归零做验证，对齐《个保法》第 28 条要求。"),
    (24, "司法级\"所见即所审\"", "可复核\"所见即所审\""),
    (24, "建立 append-only 写保护审计仓，毫秒级封存 AI 决策时的记忆 Chunks 哈希防篡改链，把医疗穿透式监管责任纠纷化解在技术护城河之内。",
     "建立 append-only 写保护审计仓，逐条封存 AI 决策时的记忆 Chunks 哈希与证据链，为监管追溯提供可验证记录。"),
]

TABLE_EDITS = [
    (7, "产生多达 40% 共现长尾偏差，诱发越权诊断",
     "实测 Hit@5 0.62（三源融合）对 0.51（词法基线），差距正来自此类共现干扰"),
    (18, "极低 · 唯一私有可信库强因果证据链约束",
     "未测 · 本轮无幻觉率基准，仅以因果证据链约束生成"),
]

RESULT_ROWS = [
    ("长期记忆检索", "Hit@5 0.6020 对 0.5091（+9.29 pp，p<0.0001）", "LoCoMo 495 查询"),
    ("敏感信息识别", "类型级 F1 0.8693（中文）/ 0.3382（英文）", "6,677 + 14,177 条"),
    ("记忆投毒拦截", "留出集 13/16 = 0.8125；误杀 0/240、0/500", "未参与调参的留出集"),
    ("越权与重放", "20 条用例 0 失败（403 / 401）", "13 中间件 + 7 路由级"),
    ("读路径性能", "峰值 63.55 QPS，P95 460 ms，错误率 0%", "30 并发，单机容器"),
    ("跨存储删除", "五处存储计数归零，控制组保留，探针为空", "Qdrant / Timescale / Neo4j / BM25 / 缓存"),
]


def replace_in_paragraph(paragraph, old: str, new: str) -> bool:
    """在段落内替换文本，尽量保留首个 run 的格式。"""
    full = "".join(run.text for run in paragraph.runs)
    if old not in full:
        return False
    replaced = full.replace(old, new)
    if not paragraph.runs:
        return False
    paragraph.runs[0].text = replaced
    for run in paragraph.runs[1:]:
        run.text = ""
    return True


def iter_shapes(shapes):
    """递归遍历组合形状，动画页里的文本框大多嵌在组内。"""
    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            yield from iter_shapes(shape.shapes)
        else:
            yield shape


def apply_edits(presentation) -> tuple[int, list[str]]:
    hits = 0
    missed = []
    for slide_no, old, new in PARAGRAPH_EDITS:
        slide = presentation.slides[slide_no - 1]
        done = False
        for shape in iter_shapes(slide.shapes):
            if not shape.has_text_frame:
                continue
            for paragraph in shape.text_frame.paragraphs:
                if replace_in_paragraph(paragraph, old, new):
                    done = True
                    hits += 1
                    break
            if done:
                break
        if not done:
            missed.append("P%d 未命中：%s" % (slide_no, old[:28]))

    for slide_no, old, new in TABLE_EDITS:
        slide = presentation.slides[slide_no - 1]
        done = False
        for shape in iter_shapes(slide.shapes):
            if not (getattr(shape, "has_table", False) and shape.has_table):
                continue
            for row in shape.table.rows:
                for cell in row.cells:
                    if old in cell.text:
                        for paragraph in cell.text_frame.paragraphs:
                            if replace_in_paragraph(paragraph, old, new):
                                done = True
                                break
                        if done:
                            break
                if done:
                    break
            if done:
                break
        if done:
            hits += 1
        else:
            missed.append("P%d 表格未命中：%s" % (slide_no, old[:20]))
    return hits, missed


def clone_title_style(source_slide):
    for shape in source_slide.shapes:
        if shape.has_text_frame and "测试体系" in shape.text_frame.text:
            run = shape.text_frame.paragraphs[0].runs[0]
            return {
                "left": shape.left, "top": shape.top,
                "width": shape.width, "height": shape.height,
                "size": run.font.size, "bold": run.font.bold,
                "color": run.font.color.rgb if run.font.color and run.font.color.type is not None else None,
                "name": run.font.name,
            }
    return None


def add_result_slide(presentation) -> None:
    source = presentation.slides[22]          # 第 23 页：测试体系
    style = clone_title_style(source)
    layout = source.slide_layout
    slide = presentation.slides.add_slide(layout)

    # 清空版式自带的占位符，避免叠字
    for placeholder in list(slide.placeholders):
        placeholder.element.getparent().remove(placeholder.element)

    title_box = slide.shapes.add_textbox(
        style["left"] if style else Inches(0.7),
        style["top"] if style else Inches(0.4),
        style["width"] if style else Inches(11.9),
        style["height"] if style else Inches(0.9),
    )
    frame = title_box.text_frame
    frame.text = "实测结果：六个可复核数字"
    run = frame.paragraphs[0].runs[0]
    run.font.size = style["size"] if style and style["size"] else Pt(30)
    run.font.bold = True
    if style and style["color"] is not None:
        run.font.color.rgb = style["color"]
    if style and style["name"]:
        run.font.name = style["name"]

    rows, cols = len(RESULT_ROWS) + 1, 3
    left, top = Inches(0.75), Inches(1.55)
    table_shape = slide.shapes.add_table(rows, cols, left, top, Inches(11.6), Inches(4.1))
    table = table_shape.table
    headers = ["指标", "实测值（含分母与检验）", "数据来源"]
    for index, text in enumerate(headers):
        cell = table.cell(0, index)
        cell.text = text
        for paragraph in cell.text_frame.paragraphs:
            for run in paragraph.runs:
                run.font.size = Pt(14)
                run.font.bold = True
                run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
        cell.fill.solid()
        cell.fill.fore_color.rgb = RGBColor(0x1F, 0x3A, 0x5F)

    for row_index, (metric, value, source_text) in enumerate(RESULT_ROWS, 1):
        for col_index, text in enumerate((metric, value, source_text)):
            cell = table.cell(row_index, col_index)
            cell.text = text
            for paragraph in cell.text_frame.paragraphs:
                for run in paragraph.runs:
                    run.font.size = Pt(12.5)
                    run.font.color.rgb = RGBColor(0x22, 0x22, 0x22)
            cell.fill.solid()
            cell.fill.fore_color.rgb = (RGBColor(0xF2, 0xF5, 0xF8) if row_index % 2
                                        else RGBColor(0xFF, 0xFF, 0xFF))

    note = slide.shapes.add_textbox(Inches(0.75), Inches(5.95), Inches(11.6), Inches(0.7))
    note_frame = note.text_frame
    note_frame.word_wrap = True
    note_frame.text = ("口径：检索为 Hit@5（金标出现在前 5 条）；投毒为 block+redact；性能为读路径单机容器。"
                       "全部数字可在《指标单一来源表-20261104》按编号定位，未过门禁的项已标注为受控初步。")
    for paragraph in note_frame.paragraphs:
        paragraph.alignment = PP_ALIGN.LEFT
        for run in paragraph.runs:
            run.font.size = Pt(10.5)
            run.font.color.rgb = RGBColor(0x66, 0x66, 0x66)


def move_last_slide_after(presentation, position: int) -> None:
    """把新加的页从末尾移到指定位置（1 基），紧跟"测试体系"之后。"""
    slide_ids = presentation.slides._sldIdLst
    elements = list(slide_ids)
    moved = elements[-1]
    slide_ids.remove(moved)
    slide_ids.insert(position, moved)


def main() -> None:
    if not BACKUP.exists():
        shutil.copy2(SOURCE, BACKUP)
        print("已备份：%s" % BACKUP.name)
    presentation = Presentation(str(SOURCE))
    hits, missed = apply_edits(presentation)
    add_result_slide(presentation)
    move_last_slide_after(presentation, 23)
    presentation.save(str(TARGET))
    print("替换命中 %d 处" % hits)
    for item in missed:
        print("  " + item)
    print("修订版：%s" % TARGET.name)


if __name__ == "__main__":
    main()
