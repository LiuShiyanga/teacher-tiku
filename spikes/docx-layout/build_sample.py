"""Spike: 用 python-docx 排一份小学语文卷面，验证 7 个技术未知项。

这是可丢弃的验证代码，不是产品代码。产物写到 out/，不进 git。

用法（Windows，PYTHONUTF8=1）：
    python build_sample.py all            # 生成全部样例 .docx 到 out/
    python build_sample.py sample         # 只生成完整样卷
    python build_sample.py measurement    # 只生成测量页（田/米/拼音/横线）
    python build_sample.py crosspage 24   # 跨页场景，24 = 填充行数（把题干推到页尾）
    python build_sample.py fields         # 页码域：删题前后两份
    python build_sample.py capacity       # A4 容量反推页
"""

from __future__ import annotations

import os
import sys

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

# 1 cm = 567 twips（Word 的 dxa 单位）。1 pt = 20 twips。
TWIPS_PER_CM = 567.0
FONT_BODY = "宋体"
FONT_TITLE = "黑体"
FONT_KAITI = "楷体"
FONT_ASCII = "Times New Roman"

TBL_PR_AFTER_BORDERS = (
    "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook", "w:tblCaption", "w:tblDescription",
)
TC_PR_AFTER_BORDERS = (
    "w:shd", "w:noWrap", "w:tcMar", "w:textDirection", "w:tcFitText", "w:vAlign", "w:hideMark",
)
TR_PR_AFTER_CANTSPLIT = ("w:trHeight", "w:tblHeader", "w:tblCellSpacing", "w:jc", "w:hidden")


def twips(cm: float) -> int:
    return int(round(cm * TWIPS_PER_CM))


# --------------------------------------------------------------------------- #
# 低层 OOXML 助手：python-docx 没暴露的属性和顺序都在这里收口
# --------------------------------------------------------------------------- #
def set_run_font(run, *, east_asia=FONT_BODY, ascii_font=FONT_ASCII, size_pt=12,
                 bold=False, underline=False):
    """显式设置 w:rFonts/@w:eastAsia —— 只设 font.name 只影响 ascii/hAnsi。"""
    run.font.name = ascii_font
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), ascii_font)
    rfonts.set(qn("w:hAnsi"), ascii_font)
    rfonts.set(qn("w:eastAsia"), east_asia)
    rfonts.set(qn("w:cs"), ascii_font)
    run.font.size = Pt(size_pt)
    run.bold = bold
    run.underline = underline
    return run


def set_line_rule(paragraph, rule: str, pt: float):
    """lineRule 只取 exact / atLeast；python-docx 只给 exact（传 Length）或倍数。"""
    spacing = paragraph._p.get_or_add_pPr().find(qn("w:spacing"))
    if spacing is None:
        spacing = OxmlElement("w:spacing")
        paragraph._p.get_or_add_pPr().append(spacing)
    spacing.set(qn("w:line"), str(int(round(pt * 20))))
    spacing.set(qn("w:lineRule"), rule)


def add_par(container, text="", *, font=FONT_BODY, size=12, bold=False, align=None,
            before=0, after=0, line=None, line_rule="auto", first_indent=None,
            keep_next=False, underline=False):
    p = container.add_paragraph()
    pf = p.paragraph_format
    pf.space_before = Pt(before)
    pf.space_after = Pt(after)
    if line is not None:
        if line_rule == "auto":
            pf.line_spacing = line
        else:
            set_line_rule(p, line_rule, line)
            if line_rule == "exact":
                # 同时写死 w:line，避免样式里的倍数行距生效
                pass
    if first_indent is not None:
        pf.first_line_indent = Cm(first_indent)
    pf.keep_with_next = keep_next
    if align is not None:
        p.alignment = align
    if text:
        set_run_font(p.add_run(text), east_asia=font, size_pt=size, bold=bold,
                     underline=underline)
    return p


def set_table_borders(table, edges):
    """edges: {edge: (val, sz) | None}；edge ∈ top/left/bottom/right/insideH/insideV。

    val='single', sz 是 1/8 pt（sz=4 → 0.5pt，sz=8 → 1pt）。
    """
    tbl_pr = table._tbl.tblPr
    old = tbl_pr.find(qn("w:tblBorders"))
    if old is not None:
        tbl_pr.remove(old)
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        spec = edges.get(edge)
        if spec is None:
            el.set(qn("w:val"), "nil")
        else:
            val, sz = spec
            el.set(qn("w:val"), val)
            el.set(qn("w:sz"), str(sz))
            el.set(qn("w:space"), "0")
            el.set(qn("w:color"), "000000")
        borders.append(el)
    tbl_pr.insert_element_before(borders, *TBL_PR_AFTER_BORDERS)


def set_cell_borders(cell, edges):
    """edges 里可含四条边 + tl2br / tr2bl 两条对角线。"""
    tc_pr = cell._tc.get_or_add_tcPr()
    old = tc_pr.find(qn("w:tcBorders"))
    if old is not None:
        tc_pr.remove(old)
    borders = OxmlElement("w:tcBorders")
    for edge in ("top", "left", "bottom", "right", "tl2br", "tr2bl"):
        if edge not in edges:
            continue
        el = OxmlElement(f"w:{edge}")
        spec = edges[edge]
        if spec is None:
            el.set(qn("w:val"), "nil")
        else:
            val, sz = spec
            el.set(qn("w:val"), val)
            el.set(qn("w:sz"), str(sz))
            el.set(qn("w:space"), "0")
            el.set(qn("w:color"), "000000")
        borders.append(el)
    tc_pr.insert_element_before(borders, *TC_PR_AFTER_BORDERS)


def set_table_zero_margins(table):
    tbl_pr = table._tbl.tblPr
    old = tbl_pr.find(qn("w:tblCellMar"))
    if old is not None:
        tbl_pr.remove(old)
    mar = OxmlElement("w:tblCellMar")
    for side in ("top", "left", "bottom", "right"):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:w"), "0")
        el.set(qn("w:type"), "dxa")
        mar.append(el)
    tbl_pr.insert_element_before(mar, "w:tblLook", "w:tblCaption", "w:tblDescription")


def set_fixed_layout(table, widths_cm):
    """固定列宽：tblLayout=fixed + tblW + gridCol + 每个 tcW，四件套齐全才不会漂。"""
    table.autofit = False
    tbl_pr = table._tbl.tblPr
    tbl_w = tbl_pr.find(qn("w:tblW"))
    if tbl_w is None:
        tbl_w = OxmlElement("w:tblW")
        tbl_pr.insert_element_before(tbl_w, "w:jc", "w:tblCellSpacing", "w:tblInd",
                                     "w:tblBorders", "w:shd", "w:tblLayout", "w:tblCellMar",
                                     "w:tblLook")
    tbl_w.set(qn("w:w"), str(sum(twips(w) for w in widths_cm)))
    tbl_w.set(qn("w:type"), "dxa")
    grid_cols = table._tbl.tblGrid.findall(qn("w:gridCol"))
    for grid_col, width in zip(grid_cols, widths_cm):
        grid_col.set(qn("w:w"), str(twips(width)))
    for row in table.rows:
        for cell, width in zip(row.cells, widths_cm):
            cell.width = Cm(width)


def set_row(row, height_cm=None, *, rule="exact", cant_split=True, keep_next=False):
    if height_cm is not None:
        row.height = Cm(height_cm)
        row.height_rule = (WD_ROW_HEIGHT_RULE.EXACTLY if rule == "exact"
                           else WD_ROW_HEIGHT_RULE.AT_LEAST)
    if cant_split:
        tr_pr = row._tr.get_or_add_trPr()
        if tr_pr.find(qn("w:cantSplit")) is None:
            el = OxmlElement("w:cantSplit")
            tr_pr.insert_element_before(el, *TR_PR_AFTER_CANTSPLIT)
    if keep_next:
        for cell in row.cells:
            for p in cell.paragraphs:
                p.paragraph_format.keep_with_next = True


def clear_cell(cell, line_pt=1):
    p = cell.paragraphs[0]
    pf = p.paragraph_format
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.line_spacing = Pt(line_pt)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    return p


def add_field_runs(paragraph, instr: str, placeholder: str = "1", *, size=9):
    """PAGE / NUMPAGES 域：begin(dirty) + instrText + separate + 缓存值 + end。"""
    for kind, text in (("begin", None), ("instr", instr), ("separate", None),
                       ("text", placeholder), ("end", None)):
        run = paragraph.add_run()
        if kind == "instr":
            el = OxmlElement("w:instrText")
            el.set(qn("xml:space"), "preserve")
            el.text = text
        elif kind == "text":
            el = OxmlElement("w:t")
            el.text = placeholder
        else:
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), kind)
            if kind == "begin":
                el.set(qn("w:dirty"), "true")
        run._r.append(el)
        set_run_font(run, east_asia=FONT_BODY, size_pt=size)


def add_update_fields(doc):
    """打开文档即更新域，避免 NUMPAGES 显示缓存旧值。"""
    settings = doc.settings.element
    if settings.find(qn("w:updateFields")) is None:
        el = OxmlElement("w:updateFields")
        el.set(qn("w:val"), "true")
        settings.append(el)


def page_setup(doc):
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(2.0)
    section.left_margin = Cm(2.0)
    section.right_margin = Cm(2.0)
    section.header_distance = Cm(1.2)
    section.footer_distance = Cm(1.2)
    normal = doc.styles["Normal"]
    normal.font.name = FONT_ASCII
    normal.font.size = Pt(12)
    rpr = normal.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), FONT_ASCII)
    rfonts.set(qn("w:hAnsi"), FONT_ASCII)
    rfonts.set(qn("w:eastAsia"), FONT_BODY)
    return section


def add_footer_page_numbers(section, *, size=9):
    footer = section.footer
    footer.is_linked_to_previous = False
    p = footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    set_run_font(p.add_run("第 "), east_asia=FONT_BODY, size_pt=size)
    add_field_runs(p, " PAGE ", size=size)
    set_run_font(p.add_run(" 页  共 "), east_asia=FONT_BODY, size_pt=size)
    add_field_runs(p, " NUMPAGES ", size=size)
    set_run_font(p.add_run(" 页"), east_asia=FONT_BODY, size_pt=size)
    return footer


# --------------------------------------------------------------------------- #
# 格子
#   - 一个田字格 = 2 行 × 2 列；外框由表格级边框画（1pt），十字由 insideH/insideV 画（0.5pt）
#   - 米字格额外给 4 个格子各注入一条半对角线，两条整格对角线在中心接上
#   - 拼音单独一行（居中制表位对齐到每个格子的中心），不塞进表格：
#     塞进 0.3cm 的行里声调会被行高裁掉（见测量页 F）
# --------------------------------------------------------------------------- #
GRID_CM = 1.5
PINYIN_ROW_CM = 0.62


def _add_pinyin_line(doc, words, size_cm, pinyin_size):
    """拼音行用居中制表位对准下方每个格子的中心。"""
    from docx.enum.text import WD_TAB_ALIGNMENT

    p = add_par(doc, "", before=0, after=1)
    set_line_rule(p, "atLeast", pinyin_size + 3)
    p.paragraph_format.keep_with_next = True
    for i in range(len(words)):
        p.paragraph_format.tab_stops.add_tab_stop(
            Cm(i * size_cm + size_cm / 2), WD_TAB_ALIGNMENT.CENTER)
    set_run_font(p.add_run("\t".join(words)), east_asia=FONT_KAITI, size_pt=pinyin_size)
    return p


def add_grid_block(doc, words=(), *, kind="tian", size_cm=GRID_CM,
                   pinyin_size=11, pinyin_row=True):
    count = max(1, len(words))
    half = size_cm / 2
    widths = [half] * (2 * count)
    if pinyin_row and words:
        _add_pinyin_line(doc, words, size_cm, pinyin_size)

    table = doc.add_table(rows=2, cols=2 * count)
    set_fixed_layout(table, widths)
    set_table_zero_margins(table)
    set_table_borders(table, {
        "top": ("single", 8), "left": ("single", 8),
        "bottom": ("single", 8), "right": ("single", 8),
        "insideH": ("single", 4), "insideV": ("single", 4),
    })

    for i in range(count):
        c1, c2 = 2 * i, 2 * i + 1
        for r in (0, 1):
            for c in (c1, c2):
                clear_cell(table.cell(r, c))
                if kind == "mi":
                    # 主对角线 \ = TL.tl2br + BR.tl2br
                    # 副对角线 / = TR.tr2bl + BL.tr2bl
                    diagonals = {
                        (0, c1): {"tl2br": ("single", 4)},
                        (0, c2): {"tr2bl": ("single", 4)},
                        (1, c1): {"tr2bl": ("single", 4)},
                        (1, c2): {"tl2br": ("single", 4)},
                    }
                    set_cell_borders(table.cell(r, c), diagonals[(r, c)])

    set_row(table.rows[0], half, cant_split=True, keep_next=True)
    set_row(table.rows[1], half, cant_split=True)
    return table


def add_pinyin_grid(doc, *, width_cm=12.0, row_cm=0.35, rows=1):
    """四线三格：N 行 × 3 格，只画 4 条横线（左右不封口，用表格级边框避免相邻 nil 吃掉线）。"""
    table = doc.add_table(rows=3 * rows, cols=1)
    set_fixed_layout(table, [width_cm])
    set_table_zero_margins(table)
    set_table_borders(table, {
        "top": ("single", 4), "bottom": ("single", 4),
        "insideH": ("single", 4),
    })
    for row in table.rows:
        clear_cell(row.cells[0])
        set_row(row, row_cm, cant_split=True)
    return table


def add_pinyin_grid_with_text(doc, text, *, width_cm=12.0, row_cm=0.30):
    """对照用：把拼音塞进中间那一格（行高精确 0.30cm），看声调是否被裁。"""
    table = doc.add_table(rows=3, cols=1)
    set_fixed_layout(table, [width_cm])
    set_table_zero_margins(table)
    set_table_borders(table, {
        "top": ("single", 4), "bottom": ("single", 4),
        "insideH": ("single", 4),
    })
    for idx, row in enumerate(table.rows):
        clear_cell(row.cells[0])
        set_row(row, row_cm, cant_split=True)
    p = table.cell(1, 0).paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    set_line_rule(p, "atLeast", 15)
    set_run_font(p.add_run(text), east_asia=FONT_KAITI, size_pt=10.5)
    return table


# --------------------------------------------------------------------------- #
# 卷头与试卷内容
# --------------------------------------------------------------------------- #
def add_paper_header(doc, *, title, subtitle, info_line=True, score_table=True):
    add_par(doc, title, font=FONT_TITLE, size=22, bold=True,
            align=WD_ALIGN_PARAGRAPH.CENTER, before=0, after=6, line=1.0)
    add_par(doc, subtitle, font=FONT_BODY, size=10.5, align=WD_ALIGN_PARAGRAPH.CENTER,
            before=0, after=10, line=1.0)
    if info_line:
        add_par(doc, "班级：____________    姓名：____________    学号：____________",
                font=FONT_BODY, size=12, before=0, after=6, line=1.0)
    if score_table:
        widths = [2.0, 1.6, 1.6, 1.6, 1.6, 1.8]
        table = doc.add_table(rows=2, cols=len(widths))
        set_fixed_layout(table, widths)
        set_table_borders(table, {e: ("single", 8) for e in
                                  ("top", "left", "bottom", "right", "insideH", "insideV")})
        set_table_zero_margins(table)
        labels = ["题号", "一", "二", "三", "四", "总分"]
        for c, label in enumerate(labels):
            cell = table.cell(0, c)
            clear_cell(cell, line_pt=15)
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            set_run_font(cell.paragraphs[0].add_run(label), east_asia=FONT_BODY,
                         size_pt=11, bold=True)
        for c in range(len(labels)):
            cell = table.cell(1, c)
            clear_cell(cell, line_pt=15)
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            if c == 0:
                set_run_font(cell.paragraphs[0].add_run("得分"), east_asia=FONT_BODY,
                             size_pt=11, bold=True)
            else:
                set_run_font(cell.paragraphs[0].add_run(""), east_asia=FONT_BODY, size_pt=11)
        set_row(table.rows[0], 0.8, cant_split=True, keep_next=True)
        set_row(table.rows[1], 1.1, cant_split=True)
        spacer = doc.add_paragraph()
        spacer.paragraph_format.space_before = Pt(0)
        spacer.paragraph_format.space_after = Pt(0)
        spacer.paragraph_format.line_spacing = Pt(2)


def add_question_heading(doc, text, *, score, before=6, after=4):
    p = add_par(doc, "", before=before, after=after, line=1.2, keep_next=True)
    set_run_font(p.add_run(text), east_asia=FONT_TITLE, size_pt=12, bold=True)
    set_run_font(p.add_run(f"（{score}分）"), east_asia=FONT_BODY, size_pt=11)
    return p


def add_answer_line(doc, *, width_cm=17.0, height_cm=0.9, count=1, between=False):
    """答题横线（方案 B：段落底边框）。

    注意：连续多段底边框会被 Word/LO 合并成一组（只在组尾画一条线），
    所以 count>1 时要额外加 w:between 才能每段各得一条线（方案 B2）。
    """
    last = None
    for _ in range(count):
        p = add_par(doc, "", before=0, after=0)
        p.paragraph_format.line_spacing = Cm(height_cm)
        p_pr = p._p.get_or_add_pPr()
        pbdr = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        bottom.set(qn("w:val"), "single")
        bottom.set(qn("w:sz"), "6")
        bottom.set(qn("w:space"), "1")
        bottom.set(qn("w:color"), "000000")
        pbdr.append(bottom)
        if between:
            between_el = OxmlElement("w:between")
            for attr, value in (("w:val", "single"), ("w:sz", "6"),
                                ("w:space", "1"), ("w:color", "000000")):
                between_el.set(qn(attr), value)
            pbdr.append(between_el)
        p_pr.insert_element_before(pbdr, "w:shd", "w:tabs", "w:suppressAutoHyphens",
                                   "w:kinsoku", "w:wordWrap", "w:overflowPunct",
                                   "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN",
                                   "w:bidi", "w:adjustRightInd", "w:snapToGrid",
                                   "w:spacing", "w:ind", "w:contextualSpacing",
                                   "w:mirrorIndents", "w:suppressOverlap", "w:jc",
                                   "w:textDirection", "w:textAlignment",
                                   "w:textboxTightWrap", "w:outlineLvl", "w:divId",
                                   "w:cnfStyle", "w:rPr", "w:sectPr", "w:pPrChange")
        last = p
    return last


def add_answer_table(doc, *, width_cm=17.0, height_cm=0.9, count=2):
    """答题横线（方案 B3：单列表格，每行一条底边）。表格行不会像段落边框那样合并。"""
    table = doc.add_table(rows=count, cols=1)
    set_fixed_layout(table, [width_cm])
    set_table_zero_margins(table)
    set_table_borders(table, {"bottom": ("single", 6), "insideH": ("single", 6)})
    for row in table.rows:
        clear_cell(row.cells[0])
        set_row(row, height_cm, cant_split=True)
    return table


def add_underline_blank(doc, *, spaces=20, size=12, count=1, fullwidth=False):
    """答题横线（方案 A：空格下划线）—— 对照用，跨行时尾空格常丢失。"""
    fill = ("\u3000" if fullwidth else " ") * spaces
    for _ in range(count):
        p = add_par(doc, "", before=0, after=0, line=1.3)
        set_run_font(p.add_run(fill), east_asia=FONT_BODY, size_pt=size,
                     underline=True)
    return p


def build_sample(path):
    doc = Document()
    section = page_setup(doc)
    add_update_fields(doc)
    add_footer_page_numbers(section)

    add_paper_header(doc, title="一年级语文上册 第一单元测试卷",
                     subtitle="（时间：60 分钟    满分：100 分）")

    add_question_heading(doc, "一、看拼音，写词语", score=8)
    add_grid_block(doc, ["lǜ shù", "nǚ ér", "ěr mù", "rì yuè",
                         "shuǐ huǒ", "shàng xià", "rén kǒu", "shǒu zú"])

    add_question_heading(doc, "二、比一比，再组词", score=12, before=10)
    pairs = [("日", "目"), ("木", "禾"), ("人", "入")]
    for left, right in pairs:
        p = add_par(doc, f"{left}（＿＿＿＿）        {right}（＿＿＿＿）",
                    before=0, after=0, line=1.6)
        set_run_font(p.runs[0], east_asia=FONT_KAITI, size_pt=12)

    add_question_heading(doc, "三、选字填空", score=10, before=10)
    p = add_par(doc, "1. 早上，我背着书包去（    ）学。（去 / 上）",
                before=0, after=0, line=1.6)
    set_run_font(p.runs[0], east_asia=FONT_BODY, size_pt=12)
    p = add_par(doc, "2. 小鸟在天上（    ）来（    ）去。（飞 / 跑）",
                before=0, after=0, line=1.6)
    set_run_font(p.runs[0], east_asia=FONT_BODY, size_pt=12)

    add_question_heading(doc, "四、按课文内容填空", score=10, before=10)
    add_answer_table(doc, height_cm=0.9, count=3)

    add_question_heading(doc, "五、看图写话", score=15, before=10)
    add_answer_table(doc, height_cm=0.95, count=4)

    add_question_heading(doc, "六、读一读，做一做", score=10, before=10)
    add_par(doc, "太阳出来了，小草绿了，花儿开了。小朋友们在草地上唱歌、跳舞。",
            before=0, after=4, line=1.5, first_indent=0.74)
    p = add_par(doc, "1. 短文共有（    ）句话。", before=0, after=0, line=1.5)
    set_run_font(p.runs[0], east_asia=FONT_BODY, size_pt=12)
    p = add_par(doc, "2. 小朋友们在草地上做什么？", before=0, after=0, line=1.5)
    set_run_font(p.runs[0], east_asia=FONT_BODY, size_pt=12)
    add_answer_table(doc, height_cm=0.9, count=2)

    add_question_heading(doc, "七、读一读，写出音节", score=8, before=10)
    add_par(doc, "太阳出来了，小草绿了。", before=0, after=2, line=1.4)
    add_pinyin_grid(doc, width_cm=12.0, row_cm=0.4)

    doc.save(path)
    return path


def build_measurement(path):
    """一张测量页：田/米/四线格、声调行距、两种答题横线。"""
    doc = Document()
    section = page_setup(doc)
    add_footer_page_numbers(section)

    add_par(doc, "python-docx 卷面测量页（A4 / 页边距 2cm / 100%）", font=FONT_TITLE,
            size=12, bold=True, before=0, after=8)

    def label(text):
        add_par(doc, text, font=FONT_BODY, size=9, before=4, after=2, line=1.0)

    label("A 田字格 1.5cm（外框 + 居中十字）")
    add_grid_block(doc, words=[], kind="tian", size_cm=1.5, pinyin_row=False)

    label("B 米字格 1.5cm（外框 + 居中十字 + 两条整格对角线）")
    add_grid_block(doc, words=[], kind="mi", size_cm=1.5, pinyin_row=False)

    label("C1 拼音四线三格（行高 0.30cm，总高 0.90cm，宽 12cm）")
    add_pinyin_grid(doc, width_cm=12.0, row_cm=0.30)
    label("C2 拼音四线三格（行高 0.40cm，总高 1.20cm，宽 12cm）")
    add_pinyin_grid(doc, width_cm=12.0, row_cm=0.40)

    label("D1 声调字形：精确行距 10.5pt（检查 ǜ / ǚ 的调号是否被裁）")
    p = add_par(doc, "", before=0, after=0)
    set_line_rule(p, "exact", 10.5)
    set_run_font(p.add_run("绿 lǜ  女 nǚ  雨 yǔ  云 yún"), east_asia=FONT_KAITI, size_pt=10.5)

    label("D2 声调字形：最小行距 14pt")
    p = add_par(doc, "", before=0, after=0)
    set_line_rule(p, "atLeast", 14)
    set_run_font(p.add_run("绿 lǜ  女 nǚ  雨 yǔ  云 yún"), east_asia=FONT_KAITI, size_pt=10.5)

    label("E1a 答题横线方案 A：半角空格下划线（20 个空格 × 2 行，行距 1.6）")
    add_underline_blank(doc, spaces=20, count=2)
    label("E1b 答题横线方案 A'：全角空格下划线（20 个 U+3000 × 2 行）")
    add_underline_blank(doc, spaces=20, count=2, fullwidth=True)
    label("E2 答题横线方案 B：段落底边框 × 2（连续同设置段落会被合并，只画组尾一条）")
    add_answer_line(doc, height_cm=0.9, count=2)
    label("E3 答题横线方案 B2：段落底边框 × 2 + w:between（每段一条）")
    add_answer_line(doc, height_cm=0.9, count=2, between=True)
    label("E4 答题横线方案 B3：单列表格 × 2 行，每行一条底边")
    add_answer_table(doc, height_cm=0.9, count=2)

    label("F 四线格内塞拼音（行高 0.30cm 精确，10.5pt 楷体）——验证声调是否被格线裁掉")
    add_pinyin_grid_with_text(doc, "lǜ shù   nǚ ér", row_cm=0.30)

    doc.save(path)
    return path


def build_crosspage(path, filler_lines, *, guarded):
    """把「题干 + 田字格」推到页尾：足够多的填充行后接一个大题干和一个格子块。

    guarded=False：只设 cantSplit，不设 keepNext —— 表格会在两行之间被切开。
    guarded=True ：题干 keepNext + 上半行 keepNext + 两行 cantSplit。
    """
    doc = Document()
    section = page_setup(doc)
    add_footer_page_numbers(section)
    add_paper_header(doc, title="跨页场景构造页", subtitle="（题干在页尾 + 增加一行触发换页）",
                     score_table=False)
    for _ in range(filler_lines):
        add_par(doc, "本页用于把下面的题干推到页尾，观察田字格是否被分页切开。",
                before=0, after=0, line=1.4)
    stem = add_par(doc, "七、看拼音，写词语。（8分）", font=FONT_TITLE,
                   size=12, bold=True, before=6, after=6, line=1.2,
                   keep_next=guarded)
    if not guarded:
        stem.paragraph_format.keep_with_next = False
    add_grid_block(doc, ["lǜ shù", "nǚ ér", "ěr mù", "rì yuè"],
                   pinyin_size=11)
    if not guarded:
        # 去掉 keepNext：只保留 cantSplit，复现「外框合格但上半格被切到上一页」
        for row in doc.tables[-1].rows[:2]:
            for cell in row.cells:
                for p in cell.paragraphs:
                    p.paragraph_format.keep_with_next = False
        stem.paragraph_format.keep_with_next = False
    doc.save(path)
    return path


def build_fields(path, *, pages):
    """页码域验证：3 页版 vs 删掉一道题后的 2 页版。"""
    doc = Document()
    section = page_setup(doc)
    add_update_fields(doc)
    add_footer_page_numbers(section)
    add_paper_header(doc, title="页码域验证页", subtitle="（删题重排后看页脚）",
                     score_table=False)
    blocks = pages
    for i in range(blocks):
        add_question_heading(doc, f"{i + 1}、第 {i + 1} 题（每题独占一页）", score=5)
        add_par(doc, "答题区：" , before=0, after=0, line=1.5)
        add_answer_table(doc, height_cm=0.9, count=8)
        if i != blocks - 1:
            doc.add_page_break()
    doc.save(path)
    return path


def build_capacity(path):
    """一页一年级规格，用来反推 A4 能放多少题、多少行答题区。"""
    doc = Document()
    section = page_setup(doc)
    add_footer_page_numbers(section)
    add_paper_header(doc, title="一年级语文上册 单元练习",
                     subtitle="（时间：40 分钟    满分：100 分）")

    add_question_heading(doc, "一、看拼音，写词语", score=16)
    add_grid_block(doc, ["lǜ shù", "nǚ ér", "ěr mù", "rì yuè"])

    add_question_heading(doc, "二、比一比，再组词", score=12, before=8)
    add_answer_table(doc, height_cm=0.9, count=3)

    add_question_heading(doc, "三、选字填空", score=12, before=8)
    add_answer_table(doc, height_cm=0.9, count=3)

    add_question_heading(doc, "四、按课文内容填空", score=12, before=8)
    add_answer_table(doc, height_cm=0.9, count=3)

    add_question_heading(doc, "五、读一读，做一做", score=12, before=8)
    add_answer_table(doc, height_cm=0.9, count=3)

    doc.save(path)
    return path


def main(argv):
    out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
    os.makedirs(out_dir, exist_ok=True)
    cmd = argv[1] if len(argv) > 1 else "all"
    if cmd == "sample":
        print(build_sample(os.path.join(out_dir, "sample-paper.docx")))
    elif cmd == "measurement":
        print(build_measurement(os.path.join(out_dir, "measurement.docx")))
    elif cmd == "crosspage":
        lines = int(argv[2]) if len(argv) > 2 else 24
        print(build_crosspage(os.path.join(out_dir, "crosspage-naive.docx"), lines,
                              guarded=False))
        print(build_crosspage(os.path.join(out_dir, "crosspage-guarded.docx"), lines,
                              guarded=True))
    elif cmd == "fields":
        print(build_fields(os.path.join(out_dir, "fields-before.docx"), pages=3))
        print(build_fields(os.path.join(out_dir, "fields-after.docx"), pages=2))
    elif cmd == "capacity":
        print(build_capacity(os.path.join(out_dir, "capacity.docx")))
    elif cmd == "all":
        for name, fn in (
            ("sample-paper.docx", build_sample),
            ("measurement.docx", build_measurement),
            ("capacity.docx", build_capacity),
        ):
            print(fn(os.path.join(out_dir, name)))
        print(build_fields(os.path.join(out_dir, "fields-before.docx"), pages=3))
        print(build_fields(os.path.join(out_dir, "fields-after.docx"), pages=2))
        # 跨页场景的填充行数在调参时确定，见 README
        print(build_crosspage(os.path.join(out_dir, "crosspage-naive.docx"), 24,
                              guarded=False))
        print(build_crosspage(os.path.join(out_dir, "crosspage-guarded.docx"), 24,
                              guarded=True))
    else:
        raise SystemExit(f"unknown command: {cmd}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
