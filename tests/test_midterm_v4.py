"""LSYE-39：田字格在 Word 里画不全（下边框丢失）的结构验收。

先写失败测试再实现（constitution 原则 I）：本文件在实现前应全红，不删断言、不放宽。

根因是旧版田字格用「外层表 + 每格嵌套一张 2×2 子表」拼出来，并给格子行设了
`w:trHeight w:hRule="exact"`；Word 会裁剪行内容/边框，LibreOffice 会补默认边，
所以 PDF 看不出来。本轮改成**单层表格**：一行词组 = 3 行 ×（2 × 字数 + 词间空列）列，
拼音行两列合并，格子行 2 行 × 2 列组成田字格；格子行行高 `atLeast`；每个格线单元格
`tcBorders` 四边显式写出（外框 single、内十字 dashed）。

结构断言只读 `.docx` 的 XML；Word 里的最终显示仍由产品主人人工验收。
"""

from __future__ import annotations

import zipfile
from pathlib import Path

from teacher_tiku.assembly.paper import build_paper
from teacher_tiku.assembly.sample import assemble_sample_paper
from teacher_tiku.data.sample import load_sample_paper
from teacher_tiku.models.enums import PaperType
from teacher_tiku.models.paper import Paper
from teacher_tiku.render.docx import render_paper
from teacher_tiku.render.layout import DEFAULT_LAYOUT
from tests.tianzi_helpers import (
    EXPECTED_TIANZI_BORDERS,
    W,
    cell_borders,
    docx_root,
    nested_table_count,
    pinyin_entries,
    row_cells_with_cols,
    tianzi_tables,
)

TWIPS_PER_CM = 566.929
HALF_CELL_TWIPS = round(DEFAULT_LAYOUT.tianzi_cell_cm * TWIPS_PER_CM)  # 0.75cm = 425
FULL_CELL_TWIPS = round(DEFAULT_LAYOUT.tianzi_cell_cm * 2 * TWIPS_PER_CM)  # 1.5cm = 850
GAP_TWIPS = round(0.3 * TWIPS_PER_CM)  # 词间空列 0.3cm = 170


def _midterm(repo) -> Paper:
    return build_paper(
        repo,
        grade=6,
        volume=1,
        exam=PaperType.MIDTERM,
        units=[1, 2, 3, 4],
        academic_year="2025-2026",
        seed=42,
    )


def _sample_paper() -> Paper:
    return assemble_sample_paper(load_sample_paper())


def _render(paper: Paper, tmp_path: Path, name: str):
    path = render_paper(paper, tmp_path / name)
    return path, docx_root(path)


# ---------------------------------------------------------------- 没有嵌套表


def test_midterm_document_has_no_nested_tables(repo, tmp_path: Path) -> None:
    """文档里不能再有「表里套表」：`w:tbl` 内部不再出现 `w:tbl`。"""
    _path, root = _render(_midterm(repo), tmp_path, "midterm-v4.docx")
    assert nested_table_count(root) == 0, "田字格必须改成单层表格，文档里不得有嵌套表"


def test_sample_document_has_no_nested_tables(tmp_path: Path) -> None:
    """样例卷的田字格同样不能嵌套表（防止另一条渲染路径回归旧结构）。"""
    _path, root = _render(_sample_paper(), tmp_path, "sample-v4.docx")
    assert nested_table_count(root) == 0, "样例卷里仍存在嵌套表"


# ---------------------------------------------------------------- 行高


def test_tianzi_table_rows_use_at_least_height_not_exact(repo, tmp_path: Path) -> None:
    """田字格相关行不得用 `hRule="exact"`，用 `atLeast`，且每行 `cantSplit`。"""
    _path, root = _render(_midterm(repo), tmp_path, "heights.docx")
    tables = tianzi_tables(root)
    assert tables, "卷面里找不到田字格单层表格"

    for table in tables:
        rows = table.findall(f"{W}tr")
        assert len(rows) == 3, "一张拼音田字格应是 3 行（拼音 + 2 行格子）"
        for row_index, row in enumerate(rows):
            height = row.find(f"{W}trPr/{W}trHeight")
            assert height is not None, f"第 {row_index} 行缺 trHeight"
            rule = height.get(f"{W}hRule")
            assert rule != "exact", f"田字格第 {row_index} 行仍在用 hRule=exact"
            assert rule == "atLeast", f"田字格第 {row_index} 行行高应为 atLeast，实测 {rule}"
            assert row.find(f"{W}trPr/{W}cantSplit") is not None, (
                f"田字格第 {row_index} 行缺 cantSplit"
            )
            expected = (280 if row_index == 0 else HALF_CELL_TWIPS)
            assert abs(int(height.get(f"{W}val", "0")) - expected) <= 2, (
                f"第 {row_index} 行行高 {height.get(f'{W}val')} 与预期 {expected} twips 不符"
            )


# ---------------------------------------------------------------- 四边显式边框


def test_every_tianzi_cell_has_explicit_four_borders_and_single_outer_frame(
    repo, tmp_path: Path
) -> None:
    """每个小格 `tcBorders` 的 top/bottom/left/right 齐全；外框 single、内十字 dashed。"""
    path, root = _render(_midterm(repo), tmp_path, "borders.docx")
    tables = tianzi_tables(root)
    assert tables, "卷面里找不到田字格单层表格"

    checked = 0
    for table in tables:
        rows = table.findall(f"{W}tr")
        assert len(rows) == 3
        row1 = {col: cell for cell, col, _span in row_cells_with_cols(rows[1])}
        row2 = {col: cell for cell, col, _span in row_cells_with_cols(rows[2])}
        row_maps = (row1, row2)

        for text, start_col, span in pinyin_entries(table):
            assert text.split() == [text], f"拼音格里应是单个音节：{text!r}"
            assert span == 2, f"拼音格应合并两列（gridSpan=2）以对齐 2 列田字格：{text!r}"
            for dr, row_map in enumerate(row_maps):
                for dc in (0, 1):
                    cell = row_map[start_col + dc]
                    borders = cell_borders(cell)
                    expected = EXPECTED_TIANZI_BORDERS[(dr, dc)]
                    assert borders == expected, (
                        f"田字格「{text}」子格({dr},{dc})边框不符：\n"
                        f"  实际 {borders}\n  预期 {expected}"
                    )
                    # 每个格线单元格四边都必须显式出现，不能为 None。
                    assert all(borders[side] for side in ("top", "left", "bottom", "right"))
                    checked += 1

    assert checked > 0, "没有检查到任何田字格小格"
    # 最后一行/最后一列也必须画 bottom/right（旧 bug 就是这里在 Word 里丢失）。
    for table in tables:
        rows = table.findall(f"{W}tr")
        last_row_cells = rows[2].findall(f"{W}tc")
        char_cells = [
            cell
            for cell in last_row_cells
            if cell_borders(cell)["bottom"] == "single"
        ]
        assert char_cells, "田字格最后一行没有任何 single 下边框"
        for text, start_col, _span in pinyin_entries(table):
            row2 = {col: cell for cell, col, _span in row_cells_with_cols(rows[2])}
            assert cell_borders(row2[start_col])["bottom"] == "single", (
                f"「{text}」所在字格最后一行的下边框不是 single"
            )
            assert cell_borders(row2[start_col + 1])["right"] == "single", (
                f"「{text}」所在字格的右边框不是 single"
            )

    xml = zipfile.ZipFile(path).read("word/document.xml")
    assert b"tl2br" not in xml and b"tr2bl" not in xml, "田字格不得出现对角线"


# ---------------------------------------------------------------- 单层表格几何


def test_tianzi_table_is_single_layer_three_rows_by_two_columns_per_char(
    repo, tmp_path: Path
) -> None:
    """一行词组 = 1 张表 = 3 行 ×（2 × 字数 + 词间空列）列；列宽符合规格。"""
    _path, root = _render(_midterm(repo), tmp_path, "geometry.docx")
    tables = tianzi_tables(root)
    assert tables, "卷面里找不到田字格单层表格"

    capacity_twips = round(DEFAULT_LAYOUT.content_width_cm * TWIPS_PER_CM)
    for table in tables:
        rows = table.findall(f"{W}tr")
        assert len(rows) == 3
        ncols = len(table.findall(f"{W}tblGrid/{W}gridCol"))
        widths = [
            int(column.get(f"{W}w", "0"))
            for column in table.findall(f"{W}tblGrid/{W}gridCol")
        ]
        assert sum(widths) <= capacity_twips + 2, (
            f"田字格表总宽 {sum(widths)} twips 超出 17cm 版心（{capacity_twips}）"
        )
        # 格子两行不再合并单元格，一行就是 ncols 个小格。
        assert len(rows[1].findall(f"{W}tc")) == ncols
        assert len(rows[2].findall(f"{W}tc")) == ncols

        entries = pinyin_entries(table)
        assert entries, "田字格表缺少拼音行"
        covered: set[int] = set()
        for _text, start_col, span in entries:
            assert span == 2, "每个字 = 2 列（半格 0.75cm × 2）"
            assert abs(widths[start_col] - HALF_CELL_TWIPS) <= 2
            assert abs(widths[start_col + 1] - HALF_CELL_TWIPS) <= 2
            covered.update((start_col, start_col + 1))
        for column, width in enumerate(widths):
            if column in covered:
                continue
            assert abs(width - GAP_TWIPS) <= 2, (
                f"词间空列宽应为 0.3cm（{GAP_TWIPS} twips），实测 {width}"
            )
        assert FULL_CELL_TWIPS == 2 * HALF_CELL_TWIPS


def test_midterm_t2_pinyin_order_survives_single_layer_rewrite(
    repo, tmp_path: Path
) -> None:
    """改成单层表后，逐字拼音仍与题库 `pinyin_hints` 逐音节一致，且总数 = 田字格数。"""
    paper = _midterm(repo)
    t2 = next(question for question in paper.questions() if question.type_code == "T2")
    _path, root = _render(paper, tmp_path, "pinyin-order.docx")
    rendered = [
        text for table in tianzi_tables(root) for text, _col, _span in pinyin_entries(table)
    ]
    expected = [syllable for hint in t2.pinyin_hints for syllable in hint.split()]
    assert rendered == expected
    assert len(rendered) == sum(len(word) for word in t2.answer_blanks)
