"""田字格结构断言的小工具（只读 `.docx` 里的 `word/document.xml`）。

LSYE-39：田字格改为**单层表格**（3 行 ×（2 × 字数 + 词间空列）列），不再有嵌套表。
本模块给渲染测试共用解析函数，避免各测试各自猜结构。
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
GRID_SIDES = ("top", "left", "bottom", "right")

# 一个字格的 2 × 2 小格各自应有的四边（外框 single、内十字 dashed）。
EXPECTED_TIANZI_BORDERS = {
    (0, 0): {"top": "single", "left": "single", "bottom": "dashed", "right": "dashed"},
    (0, 1): {"top": "single", "left": "dashed", "bottom": "dashed", "right": "single"},
    (1, 0): {"top": "dashed", "left": "single", "bottom": "single", "right": "dashed"},
    (1, 1): {"top": "dashed", "left": "dashed", "bottom": "single", "right": "single"},
}


def docx_root(path: Path):
    with zipfile.ZipFile(path) as archive:
        return ET.fromstring(archive.read("word/document.xml"))


def cell_text(cell) -> str:
    return "".join(node.text or "" for node in cell.iter(f"{W}t")).strip()


def cell_span(cell) -> int:
    span = cell.find(f"{W}tcPr/{W}gridSpan")
    if span is None:
        return 1
    return int(span.get(f"{W}val", "1"))


def row_cells_with_cols(row) -> list[tuple[object, int, int]]:
    """按起始列列出 `(tc, start_col, gridSpan)`。"""
    result: list[tuple[object, int, int]] = []
    col = 0
    for cell in row.findall(f"{W}tc"):
        span = cell_span(cell)
        result.append((cell, col, span))
        col += span
    return result


def cell_borders(cell) -> dict[str, str | None]:
    """`tcBorders` 的 top/left/bottom/right 值；缺失的边或整块缺失返回 None。"""
    borders = cell.find(f"{W}tcPr/{W}tcBorders")
    result: dict[str, str | None] = {}
    for side in GRID_SIDES:
        element = None if borders is None else borders.find(f"{W}{side}")
        result[side] = None if element is None else element.get(f"{W}val")
    return result


def tianzi_tables(root) -> list:
    """所有带拼音行（3 行）+ dashed/single 格线的田字格单层表格。"""
    tables = []
    for table in root.iter(f"{W}tbl"):
        rows = table.findall(f"{W}tr")
        if len(rows) != 3:
            continue
        if not any(cell_text(cell) for cell in rows[0].findall(f"{W}tc")):
            continue
        values: set[str] = set()
        for row in rows[1:]:
            for cell in row.findall(f"{W}tc"):
                values.update(value for value in cell_borders(cell).values() if value)
        if "dashed" in values and "single" in values:
            tables.append(table)
    return tables


def tianzi_grid_columns(table) -> list[int]:
    """每个田字格小块的起始列（由第 1 行带边框的格子两两成对推出）。"""
    rows = table.findall(f"{W}tr")
    if len(rows) < 3:
        return []
    row1 = {col: cell for cell, col, _span in row_cells_with_cols(rows[1])}
    bordered = [
        col
        for col in sorted(row1)
        if any(
            value not in (None, "none") for value in cell_borders(row1[col]).values()
        )
    ]
    if len(bordered) % 2:
        raise AssertionError(f"田字格列不成对：{bordered}")
    grids: list[int] = []
    for index in range(0, len(bordered), 2):
        first, second = bordered[index], bordered[index + 1]
        if second != first + 1:
            raise AssertionError(f"田字格两列不相邻：{first}, {second}")
        grids.append(first)
    return grids


def pinyin_cell(table) -> tuple[object, int]:
    """拼音行里承载拼音段落的合并单元格，以及它对表格左边缘的起始列。"""
    rows = table.findall(f"{W}tr")
    for cell, start_col, _span in row_cells_with_cols(rows[0]):
        if cell.find(f"{W}p/{W}pPr/{W}tabs") is not None:
            return cell, start_col
        if cell.find(f"{W}p/{W}r/{W}tab") is not None:
            return cell, start_col
    raise AssertionError(
        "拼音行里找不到带制表位的拼音单元格（LSYE-42 应为同一段落 + 制表位）"
    )


def pinyin_tokens(cell) -> list[str | None]:
    """拼音段落内按顺序拆出 `文本` 与 `None`（制表符 `w:tab`）。"""
    paragraph = cell.find(f"{W}p")
    tokens: list[str | None] = []
    for run in paragraph.findall(f"{W}r"):
        for node in run:
            if node.tag == f"{W}t":
                text = node.text or ""
                if tokens and tokens[-1] is not None:
                    tokens[-1] += text
                else:
                    tokens.append(text)
            elif node.tag == f"{W}tab":
                tokens.append(None)
    return tokens


def pinyin_tab_stops(cell) -> list[tuple[str | None, int]]:
    """拼音段落的制表位定义：`(w:val, w:pos)` 列表。"""
    tabs = cell.find(f"{W}p/{W}pPr/{W}tabs")
    if tabs is None:
        return []
    return [
        (tab.get(f"{W}val"), int(tab.get(f"{W}pos", "0")))
        for tab in tabs.findall(f"{W}tab")
    ]


def pinyin_entries(table) -> list[tuple[str, int, int]]:
    """逐音节对应：`(音节文本, 该音节正下方田字格的起始列, 2)`。

    LSYE-42 起拼音行只有一个合并单元格 + 一个段落；音节在段落里的顺序与下方田字格
    从左到右一一对应，所以这里按顺序配对，供各测试断言「逐字对应」与下方格线。
    """
    cell, _cell_start = pinyin_cell(table)
    syllables = [token for token in pinyin_tokens(cell) if token is not None]
    grids = tianzi_grid_columns(table)
    if len(syllables) != len(grids):
        raise AssertionError(
            f"拼音音节数 {len(syllables)} 与下方田字格数 {len(grids)} 不一致"
        )
    return [
        (syllable, start_col, 2)
        for syllable, start_col in zip(syllables, grids, strict=True)
    ]


def nested_table_count(root) -> int:
    """文档里“表内还套表”的数量（任意 `w:tbl` 的内部再出现 `w:tbl` 就计一次）。"""
    count = 0
    for table in root.iter(f"{W}tbl"):
        if sum(1 for _ in table.iter(f"{W}tbl")) > 1:
            count += 1
    return count
