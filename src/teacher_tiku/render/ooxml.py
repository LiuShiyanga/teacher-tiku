"""OOXML 小工具：python-docx 没暴露的属性集中在这里改。

python-docx 只管得到常见属性；页码域、表格边框、固定行高、`w:eastAsia` 字体、
`cantSplit` 这些只能直接写 `w:*` 元素。集中在本模块，避免散落在渲染代码里（ADR 0001 §8.1 R1）。

只允许 `teacher_tiku.render` 依赖本模块（AGENTS.md 硬规则 1）。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from docx.enum.table import WD_ROW_HEIGHT_RULE
from docx.oxml import OxmlElement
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
        borders.append(
            _border(
                side,
                val=_side_style(side, drawn_sides, dashed_sides),
                size_eighth_pt=size_eighth_pt,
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
    color: str = "000000",
) -> None:
    """设置单个单元格的边框（只画 `drawn` 里的边，其余显式 none）。"""
    drawn_sides = set(drawn)
    dashed_sides = set(dashed)
    tc_pr = cell._tc.get_or_add_tcPr()  # type: ignore[attr-defined]
    old = tc_pr.find(qn("w:tcBorders"))
    if old is not None:
        tc_pr.remove(old)
    borders = OxmlElement("w:tcBorders")
    for side in BORDER_SIDES:
        borders.append(
            _border(
                side,
                val=_side_style(side, drawn_sides, dashed_sides),
                size_eighth_pt=size_eighth_pt,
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
    """固定行高（`w:trHeight` EXACTLY）；`cantSplit` 保证一行不被跨页切开。"""
    if cant_split:
        set_row_cant_split(row)
    row.height = Cm(height_cm)  # type: ignore[attr-defined]
    row.height_rule = WD_ROW_HEIGHT_RULE.EXACTLY  # type: ignore[attr-defined]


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
