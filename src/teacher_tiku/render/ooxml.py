"""OOXML 小工具：python-docx 没暴露的属性集中在这里改。

python-docx 只管得到常见属性；页码域、表格边框、固定行高、`w:eastAsia` 字体、
`cantSplit` 这些只能直接写 `w:*` 元素。集中在本模块，避免散落在渲染代码里（ADR 0001 §8.1 R1）。

只允许 `teacher_tiku.render` 依赖本模块（AGENTS.md 硬规则 1）。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from xml.sax.saxutils import escape

from docx.enum.table import WD_ROW_HEIGHT_RULE
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

BORDER_SIDES: tuple[str, ...] = ("top", "left", "bottom", "right", "insideH", "insideV")

# OOXML 对子元素顺序有要求（schema sequence），插错位置 Word 可能提示修复。
# 注意：`insert_element_before` 接受 "w:xxx" 前缀写法，不接受已展开的 {uri}xxx。
_TBL_BORDERS_SUCCESSORS = (
    "w:shd",
    "w:tblLayout",
    "w:tblCellMar",
    "w:tblLook",
    "w:tblCaption",
    "w:tblDescription",
    "w:tblPrChange",
)

_TC_BORDERS_SUCCESSORS = (
    "w:shd",
    "w:noWrap",
    "w:tcMar",
    "w:textDirection",
    "w:tcFitText",
    "w:vAlign",
    "w:hideMark",
    "w:headers",
    "w:cellIns",
    "w:cellDel",
    "w:cellMerge",
    "w:tcPrChange",
)

_TR_HEIGHT_SUCCESSORS = (
    "w:trHeight",
    "w:tblHeader",
    "w:tblCellSpacing",
    "w:jc",
    "w:hidden",
    "w:ins",
    "w:del",
    "w:trPrChange",
)


def _border(side: str, *, val: str, size_eighth_pt: int, color: str) -> object:
    """一个 `w:<side>` 边框元素；不可见的边显式写 `w:val="none"`，避免继承样式。"""
    element = OxmlElement(f"w:{side}")
    element.set(qn("w:val"), val)
    element.set(qn("w:sz"), str(size_eighth_pt))
    element.set(qn("w:space"), "0")
    element.set(qn("w:color"), color)
    return element


def _side_style(side: str, drawn: set[str], dashed: set[str]) -> str:
    if side not in drawn:
        return "none"
    return "dashed" if side in dashed else "single"


def set_table_borders(
    table: object,
    drawn: Iterable[str] = BORDER_SIDES,
    *,
    dashed: Iterable[str] = (),
    size_eighth_pt: int = 6,
    dashed_size_eighth_pt: int | None = None,
    color: str = "000000",
) -> None:
    """设置表格外框与内线；`drawn` 里没有的边显式关掉，`dashed` 里的边画虚线。

    田字格就是「外框实线 + 中间十字虚线」：`drawn=BORDER_SIDES, dashed=("insideH", "insideV")`。
    """
    drawn_sides = set(drawn)
    dashed_sides = set(dashed)
    tbl_pr = table._tbl.tblPr  # type: ignore[attr-defined]
    old = tbl_pr.find(qn("w:tblBorders"))
    if old is not None:
        tbl_pr.remove(old)
    borders = OxmlElement("w:tblBorders")
    for side in BORDER_SIDES:
        dashed_side = side in dashed_sides
        borders.append(
            _border(
                side,
                val=_side_style(side, drawn_sides, dashed_sides),
                size_eighth_pt=(
                    dashed_size_eighth_pt
                    if dashed_side and dashed_size_eighth_pt is not None
                    else size_eighth_pt
                ),
                color=color,
            )
        )
    tbl_pr.insert_element_before(borders, *_TBL_BORDERS_SUCCESSORS)


def set_cell_borders(
    cell: object,
    drawn: Iterable[str] = BORDER_SIDES,
    *,
    dashed: Iterable[str] = (),
    size_eighth_pt: int = 6,
    dashed_size_eighth_pt: int | None = None,
    color: str = "000000",
) -> None:
    """设置单个单元格的边框（只画 `drawn` 里的边，其余显式 none）。

    田字格改用单层表格后，每个 2×2 小格都靠 `tcBorders` 明确写出四边
    （top/left/bottom/right），Word 不再需要「继承默认边」；`dashed` 里的边
    可单独指定线宽（外框 0.75pt、内十字 0.5pt）。
    """
    drawn_sides = set(drawn)
    dashed_sides = set(dashed)
    tc_pr = cell._tc.get_or_add_tcPr()  # type: ignore[attr-defined]
    old = tc_pr.find(qn("w:tcBorders"))
    if old is not None:
        tc_pr.remove(old)
    borders = OxmlElement("w:tcBorders")
    for side in BORDER_SIDES:
        dashed_side = side in dashed_sides
        borders.append(
            _border(
                side,
                val=_side_style(side, drawn_sides, dashed_sides),
                size_eighth_pt=(
                    dashed_size_eighth_pt
                    if dashed_side and dashed_size_eighth_pt is not None
                    else size_eighth_pt
                ),
                color=color,
            )
        )
    tc_pr.insert_element_before(borders, *_TC_BORDERS_SUCCESSORS)


_TC_NO_WRAP_SUCCESSORS = (
    "w:tcMar",
    "w:textDirection",
    "w:tcFitText",
    "w:vAlign",
    "w:hideMark",
    "w:headers",
    "w:cellIns",
    "w:cellDel",
    "w:cellMerge",
    "w:tcPrChange",
)


def set_cell_no_wrap(cell: object) -> None:
    """禁止单元格内折行（`w:noWrap`）。

    拼音音节（如 `qióng`）在 1.5cm 田字格宽度里只差一点点就会折成两行，
    再被固定行高裁掉尾字母。拼音格不折行，宁可溢出到词间 0.3cm 空格列。
    """
    tc_pr = cell._tc.get_or_add_tcPr()  # type: ignore[attr-defined]
    if tc_pr.find(qn("w:noWrap")) is None:
        tc_pr.insert_element_before(OxmlElement("w:noWrap"), *_TC_NO_WRAP_SUCCESSORS)


def set_table_zero_margins(table: object) -> None:
    """表格内边距清零：田字格/拼音格靠边框定位，默认 0.19cm 内边距会把格子挤窄。"""
    tbl_pr = table._tbl.tblPr  # type: ignore[attr-defined]
    old = tbl_pr.find(qn("w:tblCellMar"))
    if old is not None:
        tbl_pr.remove(old)
    margins = OxmlElement("w:tblCellMar")
    for side in ("top", "left", "bottom", "right"):
        margin = OxmlElement(f"w:{side}")
        margin.set(qn("w:w"), "0")
        margin.set(qn("w:type"), "dxa")
        margins.append(margin)
    tbl_pr.insert_element_before(
        margins, "w:tblLook", "w:tblCaption", "w:tblDescription", "w:tblPrChange"
    )


_TWIPS_PER_CM = 566.929

_TBL_WIDTH_SUCCESSORS = (
    "w:jc",
    "w:tblCellSpacing",
    "w:tblInd",
    "w:tblBorders",
    "w:shd",
    "w:tblLayout",
    "w:tblCellMar",
    "w:tblLook",
    "w:tblCaption",
    "w:tblDescription",
    "w:tblPrChange",
)


def set_table_width_cm(table: object, width_cm: float) -> None:
    """表格总宽（`w:tblW`）：与 `w:gridCol` 保持一致，Word 固定布局下不会按页面重排。"""
    tbl_pr = table._tbl.tblPr  # type: ignore[attr-defined]
    old = tbl_pr.find(qn("w:tblW"))
    if old is not None:
        tbl_pr.remove(old)
    tbl_width = OxmlElement("w:tblW")
    tbl_width.set(qn("w:w"), str(int(round(width_cm * _TWIPS_PER_CM))))
    tbl_width.set(qn("w:type"), "dxa")
    tbl_pr.insert_element_before(tbl_width, *_TBL_WIDTH_SUCCESSORS)


def set_fixed_table_layout(table: object, widths_cm: Sequence[float]) -> None:
    """固定列宽（`w:tblLayout` + `w:tblW` + `w:gridCol` + `w:tcW`），打印时不被 Word 重排。"""
    table.autofit = False  # type: ignore[attr-defined]
    set_table_width_cm(table, sum(widths_cm))
    columns = table.columns  # type: ignore[attr-defined]
    for column, width in zip(columns, widths_cm, strict=True):
        column.width = Cm(width)
    for row in table.rows:  # type: ignore[attr-defined]
        for cell, width in zip(row.cells, widths_cm, strict=True):
            cell.width = Cm(width)


def set_row_cant_split(row: object) -> None:
    """禁止这一行跨页切开（`w:cantSplit`）；行高仍由内容决定。"""
    tr_pr = row._tr.get_or_add_trPr()  # type: ignore[attr-defined]
    if tr_pr.find(qn("w:cantSplit")) is None:
        tr_pr.insert_element_before(OxmlElement("w:cantSplit"), *_TR_HEIGHT_SUCCESSORS)


def set_row_exact_height(
    row: object, height_cm: float, *, cant_split: bool = True
) -> None:
    """固定行高（`w:trHeight` EXACTLY）；`cantSplit` 保证一行不被跨页切开。

    卷面表格自 LSYE-41 起一律用 `set_row_at_least_height`：Word 会按 `exact` 裁剪
    行内容与边框。本函数仅为通用工具保留，卷面渲染不得调用。
    """
    if cant_split:
        set_row_cant_split(row)
    row.height = Cm(height_cm)  # type: ignore[attr-defined]
    row.height_rule = WD_ROW_HEIGHT_RULE.EXACTLY  # type: ignore[attr-defined]


def set_row_at_least_height(
    row: object, height_cm: float, *, cant_split: bool = True
) -> None:
    """最小行高（`w:trHeight` AT_LEAST）：内容/边框不会被 Word 按精确值裁掉（LSYE-39）。

    田字格与拼音行用它：0.75cm 半格、14pt 拼音行的内容本来就低于或等于该值，
    行高仍是目标尺寸；但 Word 不再像 `exact` 那样把行内边框/字形裁掉。
    """
    if cant_split:
        set_row_cant_split(row)
    row.height = Cm(height_cm)  # type: ignore[attr-defined]
    row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST  # type: ignore[attr-defined]


def set_run_font(
    run: object,
    *,
    east_asia: str,
    latin: str,
    size_pt: float | None = None,
    bold: bool | None = None,
    color: str | None = None,
) -> None:
    """设置 run 的中文/西文字体。

    Word 只认 `w:rFonts/@w:eastAsia` 才会用指定中文字体，只设 `ascii`/`hAnsi`
    会回退成宋体（ADR 0001 §3）。
    """
    run.font.name = latin  # type: ignore[attr-defined]  # 同时写 ascii 与 hAnsi
    run_pr = run._r.get_or_add_rPr()  # type: ignore[attr-defined]
    r_fonts = run_pr.find(qn("w:rFonts"))
    if r_fonts is None:  # pragma: no cover - font.name 一定已建好 rFonts
        r_fonts = OxmlElement("w:rFonts")
        run_pr.insert(0, r_fonts)
    r_fonts.set(qn("w:ascii"), latin)
    r_fonts.set(qn("w:hAnsi"), latin)
    r_fonts.set(qn("w:eastAsia"), east_asia)
    r_fonts.set(qn("w:cs"), latin)
    if size_pt is not None:
        run.font.size = Pt(size_pt)  # type: ignore[attr-defined]
    if bold is not None:
        run.font.bold = bold  # type: ignore[attr-defined]
    if color is not None:
        run.font.color.rgb = RGBColor.from_string(color)  # type: ignore[attr-defined]


def add_run(
    paragraph: object,
    text: str,
    *,
    east_asia: str,
    latin: str,
    size_pt: float | None = None,
    bold: bool | None = None,
    color: str | None = None,
) -> object:
    """加一段带中文字体的文本 run。"""
    run = paragraph.add_run(text)  # type: ignore[attr-defined]
    set_run_font(
        run, east_asia=east_asia, latin=latin, size_pt=size_pt, bold=bold, color=color
    )
    return run


def add_tab(paragraph: object) -> object:
    """在段落里插入一个制表符 run（`w:r/w:tab`），用于同一段落内按制表位对齐。"""
    run = paragraph.add_run()  # type: ignore[attr-defined]
    run._r.append(OxmlElement("w:tab"))  # type: ignore[attr-defined]
    return run


def add_field(
    paragraph: object,
    instruction: str,
    *,
    placeholder: str = "1",
    east_asia: str,
    latin: str,
    size_pt: float | None = None,
) -> object:
    """插入一个域（例如 `PAGE` / `NUMPAGES`），占位文本在 Word 打开时自动更新。"""
    run = paragraph.add_run()  # type: ignore[attr-defined]
    run_element = run._r  # type: ignore[attr-defined]

    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    run_element.append(begin)

    instruction_element = OxmlElement("w:instrText")
    instruction_element.set(qn("xml:space"), "preserve")
    instruction_element.text = f" {instruction} "
    run_element.append(instruction_element)

    separator = OxmlElement("w:fldChar")
    separator.set(qn("w:fldCharType"), "separate")
    run_element.append(separator)

    text = OxmlElement("w:t")
    text.text = placeholder
    run_element.append(text)

    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run_element.append(end)

    set_run_font(run, east_asia=east_asia, latin=latin, size_pt=size_pt)
    return run


def set_style_font(
    style: object,
    *,
    east_asia: str,
    latin: str,
    size_pt: float | None = None,
) -> None:
    """设置段落样式的中文字体（样式层同样需要 `w:eastAsia`，否则 Word 回退）。"""
    style.font.name = latin  # type: ignore[attr-defined]
    if size_pt is not None:
        style.font.size = Pt(size_pt)  # type: ignore[attr-defined]
    run_pr = style.element.get_or_add_rPr()  # type: ignore[attr-defined]
    r_fonts = run_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        run_pr.insert(0, r_fonts)
    r_fonts.set(qn("w:ascii"), latin)
    r_fonts.set(qn("w:hAnsi"), latin)
    r_fonts.set(qn("w:eastAsia"), east_asia)
    r_fonts.set(qn("w:cs"), latin)


# ---------------------------------------------------------------------------
# 密封线：全仓唯一允许的浮动对象（卷式规格 §2 块 4 / §7，LSYE-38 定稿）。
#
# python-docx 没有文本框 API，而 WordprocessingML 的文本框必须走 DrawingML
# （`w:drawing` → `wp:anchor` → `a:graphic` → `wps:wsp` → `wps:txbx`）。所以这一段是全仓
# 唯一拼 `w:drawing` 的地方：其它模块只能通过 `add_page_anchored_text_box()` 用它，
# `tests/test_seal_line.py` 会扫描源码与渲染产物，出现第二处即失败。
# ---------------------------------------------------------------------------

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
_A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
_WPS_NS = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"

# 1cm = 360000 EMU（DrawingML 的坐标单位）。
_EMU_PER_CM = 360000


def _text_box_run_xml(
    text: str,
    *,
    east_asia: str,
    latin: str,
    size_pt: float,
    underline: bool,
) -> str:
    """文本框里的一段 run（固定字号/字体；`underline` 用来画 1.5cm 填字线）。"""
    half_points = int(round(size_pt * 2))
    decoration = '<w:u w:val="single"/>' if underline else ""
    return (
        "<w:r><w:rPr>"
        f'<w:rFonts w:ascii="{latin}" w:hAnsi="{latin}" w:eastAsia="{east_asia}"'
        f' w:cs="{latin}"/>'
        f'<w:sz w:val="{half_points}"/><w:szCs w:val="{half_points}"/>'
        f"{decoration}"
        "</w:rPr>"
        f'<w:t xml:space="preserve">{escape(text)}</w:t>'
        "</w:r>"
    )


def add_page_anchored_text_box(
    paragraph: object,
    *,
    segments: Sequence[tuple[str, bool]],
    left_cm: float,
    top_cm: float,
    width_cm: float,
    height_cm: float,
    line_pt: float,
    east_asia: str,
    latin: str,
    size_pt: float,
    name: str,
    doc_pr_id: int = 1,
    vertical: bool = True,
) -> object:
    """在 `paragraph` 里插一个**锚定到页面**的文本框（无边框、无填充、竖排）。

    这是卷式规格 §7 的**唯一例外**：除密封线外，卷面不得出现任何文本框/形状/浮动对象。
    取 `paragraph` 而不是 `document`，是因为密封线要挂在页眉段落上才能每页重复。

    - `left_cm` / `top_cm`：相对**页面**左上角的偏移，与正文流动无关（不挤窄版心）；
    - `width_cm` / `height_cm`：密封带 0.8cm 宽、与版心同高；
    - `vertical=True`：`vert270`（文字旋转 90°、自下而上），这是中文试卷密封线的读法；
    - 文本框内文字由 `segments` 给定（`(文本, 是否下划线)`），必须写死，不得掺题库数据。
    """
    extent_x = int(round(width_cm * _EMU_PER_CM))
    extent_y = int(round(height_cm * _EMU_PER_CM))
    offset_x = int(round(left_cm * _EMU_PER_CM))
    offset_y = int(round(top_cm * _EMU_PER_CM))
    line_twips = int(round(line_pt * 20))
    runs = "".join(
        _text_box_run_xml(
            text,
            east_asia=east_asia,
            latin=latin,
            size_pt=size_pt,
            underline=underline,
        )
        for text, underline in segments
    )
    text_direction = ' vert="vert270"' if vertical else ""
    xml = (
        f'<w:drawing xmlns:w="{_W_NS}" xmlns:wp="{_WP_NS}" xmlns:a="{_A_NS}"'
        f' xmlns:wps="{_WPS_NS}">'
        '<wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0"'
        ' relativeHeight="1" behindDoc="1" locked="0" layoutInCell="1"'
        ' allowOverlap="0">'
        '<wp:simplePos x="0" y="0"/>'
        '<wp:positionH relativeFrom="page">'
        f"<wp:posOffset>{offset_x}</wp:posOffset></wp:positionH>"
        '<wp:positionV relativeFrom="page">'
        f"<wp:posOffset>{offset_y}</wp:posOffset></wp:positionV>"
        f'<wp:extent cx="{extent_x}" cy="{extent_y}"/>'
        '<wp:effectExtent l="0" t="0" r="0" b="0"/>'
        "<wp:wrapNone/>"
        f'<wp:docPr id="{doc_pr_id}" name="{escape(name)}"/>'
        "<wp:cNvGraphicFramePr/>"
        "<a:graphic>"
        '<a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
        "<wps:wsp>"
        '<wps:cNvSpPr txBox="1"/>'
        "<wps:spPr>"
        f'<a:xfrm><a:off x="0" y="0"/><a:ext cx="{extent_x}" cy="{extent_y}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
        "<a:noFill/>"
        "<a:ln><a:noFill/></a:ln>"
        "</wps:spPr>"
        "<wps:txbx><w:txbxContent>"
        "<w:p><w:pPr>"
        f'<w:spacing w:before="0" w:after="0" w:line="{line_twips}" w:lineRule="exact"/>'
        '<w:jc w:val="left"/>'
        "</w:pPr>"
        f"{runs}"
        "</w:p>"
        "</w:txbxContent></wps:txbx>"
        '<wps:bodyPr rot="0" wrap="none" lIns="0" tIns="0" rIns="0" bIns="0"'
        f' anchor="ctr" anchorCtr="0"{text_direction}><a:noAutofit/></wps:bodyPr>'
        "</wps:wsp>"
        "</a:graphicData>"
        "</a:graphic>"
        "</wp:anchor>"
        "</w:drawing>"
    )
    run = paragraph.add_run()  # type: ignore[attr-defined]
    run._r.append(parse_xml(xml))  # type: ignore[attr-defined]
    return run
