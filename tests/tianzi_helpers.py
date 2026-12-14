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


def pinyin_entries(table) -> list[tuple[str, int, int]]:
    """拼音行里的非空单元格：`(音节文本, 起始列, gridSpan)`（词间空列不计）。"""
    rows = table.findall(f"{W}tr")
    entries: list[tuple[str, int, int]] = []
    for cell, start_col, span in row_cells_with_cols(rows[0]):
        text = cell_text(cell)
        if text:
            entries.append((text, start_col, span))
    return entries


def nested_table_count(root) -> int:
    """文档里“表内还套表”的数量（任意 `w:tbl` 的内部再出现 `w:tbl` 就计一次）。"""
    count = 0
    for table in root.iter(f"{W}tbl"):
        if sum(1 for _ in table.iter(f"{W}tbl")) > 1:
            count += 1
    return count
