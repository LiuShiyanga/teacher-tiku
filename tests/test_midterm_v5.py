"""LSYE-41：全文档行高改用 atLeast、带边框表格每格四边显式 `tcBorders` 的结构验收。

先写失败测试再实现（constitution 原则 I）：本文件在实现前应全红，不删断言、不放宽。

LSYE-39 修掉了田字格的 `w:trHeight w:hRule="exact"`（Word 会裁剪行内容与边框，
LibreOffice 会补默认边所以 PDF 看不出来），但作文格、得分框、班级/姓名/学号行、
答题横线、四线三格仍在用 `exact`。本文件把整份文档的行高与边框结构一并锁住：

- 全文档任何表格行都不得再出现 `hRule="exact"`，统一 `atLeast` 且 twips 保持原值；
- 每张有可见边框的表格，每个单元格都必须显式写出 `tcBorders` 的 top/left/bottom/right；
- 全边框表格（作文格、得分框）最后一行 bottom、最后一列 right 必须是实线；
- 两条渲染路径（期中卷 + 样例卷）都覆盖；同一份卷两次渲染 sha256 一致。

结构断言只读 `.docx` 的 XML；Word 真机显示、页数与打印验收仍由产品主人人工确认。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from teacher_tiku.assembly.paper import build_paper
from teacher_tiku.assembly.sample import assemble_sample_paper
from teacher_tiku.data.sample import load_sample_paper
from teacher_tiku.models.enums import PaperType
from teacher_tiku.models.paper import Paper
from teacher_tiku.render.docx import render_paper
from teacher_tiku.render.layout import DEFAULT_LAYOUT
from tests.tianzi_helpers import W, cell_borders, docx_root

SIDES = ("top", "left", "bottom", "right")
GRID_SIDES = ("top", "left", "bottom", "right", "insideH", "insideV")
TWIPS_PER_CM = 566.929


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


def _tables(root) -> list:
    return list(root.iter(f"{W}tbl"))


def _cells(table) -> list:
    return [cell for row in table.findall(f"{W}tr") for cell in row.findall(f"{W}tc")]


def _row_height(row):
    return row.find(f"{W}trPr/{W}trHeight")


def _visible_borders(table) -> bool:
    """表格是否真的画了线：表格级或任一单元格级有非 none 的边框。"""
    table_borders = table.find(f"{W}tblPr/{W}tblBorders")
    if table_borders is not None:
        for side in GRID_SIDES:
            element = table_borders.find(f"{W}{side}")
            if element is not None and element.get(f"{W}val") not in (None, "none", "nil"):
                return True
    for cell in _cells(table):
        borders = cell.find(f"{W}tcPr/{W}tcBorders")
        if borders is None:
            continue
        for side in SIDES:
            element = borders.find(f"{W}{side}")
            if element is not None and element.get(f"{W}val") not in (None, "none", "nil"):
                return True
    return False


def _border_element(cell, side):
    return cell.find(f"{W}tcPr/{W}tcBorders/{W}{side}")


def _assert_explicit_four_sided_tc_borders(table, label: str) -> None:
    cells = _cells(table)
    assert cells, f"{label} 没有任何单元格"
    for cell_index, cell in enumerate(cells):
        borders = cell.find(f"{W}tcPr/{W}tcBorders")
        assert borders is not None, f"{label} 第 {cell_index} 个单元格缺 tcBorders"
        for side in SIDES:
            element = borders.find(f"{W}{side}")
            assert element is not None, f"{label} 第 {cell_index} 个单元格缺 {side} 边框"
            assert element.get(f"{W}val") is not None, (
                f"{label} 第 {cell_index} 个单元格 {side} 边框没有 val"
            )


def _table_text(table) -> str:
    return "".join(node.text or "" for node in table.iter(f"{W}t"))


def _render(paper: Paper, tmp_path: Path, name: str):
    path = render_paper(paper, tmp_path / name)
    return path, docx_root(path)


# ---------------------------------------------------------------- 全文档行高


def test_no_table_row_uses_exact_height_anywhere(repo, tmp_path: Path) -> None:
    """全文档 `trHeight exact` 计数为 0；所有表格行都是 `atLeast` 且值不为 0。"""
    for label, paper, name in (
        ("期中卷", _midterm(repo), "midterm-v5.docx"),
        ("样例卷", _sample_paper(), "sample-v5.docx"),
    ):
        _path, root = _render(paper, tmp_path, name)
        rows = list(root.iter(f"{W}tr"))
        assert rows, f"{label} 里没有任何表格行"

        exact_rows = [
            row
            for row in rows
            if (height := _row_height(row)) is not None
            and height.get(f"{W}hRule") == "exact"
        ]
        assert exact_rows == [], f"{label} 仍有 {len(exact_rows)} 行 trHeight hRule=exact"

        bad_rows = []
        for row_index, row in enumerate(rows):
            height = _row_height(row)
            if height is None:
                bad_rows.append((row_index, "缺 trHeight"))
                continue
            rule = height.get(f"{W}hRule")
            if rule != "atLeast":
                bad_rows.append((row_index, f"hRule={rule}"))
            if int(height.get(f"{W}val", "0")) <= 0:
                bad_rows.append((row_index, f"val={height.get(f'{W}val')}"))
            if row.find(f"{W}trPr/{W}cantSplit") is None:
                bad_rows.append((row_index, "缺 cantSplit"))
        assert bad_rows == [], f"{label} 表格行高不合要求：{bad_rows[:8]}"

        assert sum(
            1
            for height in root.iter(f"{W}trHeight")
            if height.get(f"{W}hRule") == "exact"
        ) == 0, f"{label} 文档里仍存在 trHeight exact"


# ---------------------------------------------------------------- 每格四边显式


def test_every_cell_of_bordered_tables_has_explicit_tc_borders(
    repo, tmp_path: Path
) -> None:
    """有可见边框的表格，每个单元格都显式写出 tcBorders 的 top/left/bottom/right。"""
    for label, paper, name in (
        ("期中卷", _midterm(repo), "midterm-borders.docx"),
        ("样例卷", _sample_paper(), "sample-borders.docx"),
    ):
        _path, root = _render(paper, tmp_path, name)
        bordered = [table for table in _tables(root) if _visible_borders(table)]
        assert bordered, f"{label} 里找不到带边框的表格"
        for table_index, table in enumerate(bordered):
            _assert_explicit_four_sided_tc_borders(
                table, f"{label} 带边框表格[{table_index}]"
            )


# ---------------------------------------------------------------- 作文格


def test_essay_grid_uses_at_least_and_explicit_full_borders(
    repo, tmp_path: Path
) -> None:
    """作文格 23×20=460 格、行高 atLeast 454 twips、每格四边 single 0.5pt。"""
    _path, root = _render(_midterm(repo), tmp_path, "essay-v5.docx")
    grids = [
        table
        for table in _tables(root)
        if len(table.findall(f"{W}tr")) == DEFAULT_LAYOUT.essay_rows
        and all(
            len(row.findall(f"{W}tc")) == DEFAULT_LAYOUT.essay_columns
            for row in table.findall(f"{W}tr")
        )
    ]
    assert len(grids) == 1, f"应只有一张 23×20 作文格，实测 {len(grids)} 张"
    grid = grids[0]
    rows = grid.findall(f"{W}tr")
    expected_twips = round(DEFAULT_LAYOUT.essay_cell_cm * TWIPS_PER_CM)
    assert len(rows) * DEFAULT_LAYOUT.essay_columns == 460

    cells = _cells(grid)
    assert len(cells) == 460
    for row_index, row in enumerate(rows):
        height = _row_height(row)
        assert height is not None, f"作文格第 {row_index} 行缺 trHeight"
        assert height.get(f"{W}hRule") == "atLeast", (
            f"作文格第 {row_index} 行行高不是 atLeast：{height.get(f'{W}hRule')}"
        )
        assert abs(int(height.get(f"{W}val", "0")) - expected_twips) <= 2
        assert row.find(f"{W}trPr/{W}cantSplit") is not None
        for cell in row.findall(f"{W}tc"):
            borders = cell_borders(cell)
            for side in SIDES:
                element = _border_element(cell, side)
                assert borders[side] == "single", (
                    f"作文格第 {row_index} 行 {side} 边框应为 single，实测 {borders[side]}"
                )
                assert element is not None and element.get(f"{W}sz") == "4", (
                    f"作文格第 {row_index} 行 {side} 边框应为 0.5pt（sz=4）"
                )

    last_row = rows[-1]
    for cell in last_row.findall(f"{W}tc"):
        assert _border_element(cell, "bottom").get(f"{W}val") == "single", (
            "作文格最后一行 bottom 必须是显式 single"
        )
    assert _border_element(last_row.findall(f"{W}tc")[-1], "right").get(f"{W}val") == "single", (
        "作文格最后一列 right 必须是显式 single"
    )


# ---------------------------------------------------------------- 得分框 / 卷头下划线


def test_score_box_uses_at_least_and_explicit_cell_borders(repo, tmp_path: Path) -> None:
    """得分框 3 行 atLeast 340 twips，15 个格子四边显式 single 0.5pt。"""
    _path, root = _render(_midterm(repo), tmp_path, "score-box-v5.docx")
    box = next(
        table for table in _tables(root) if "阅卷人" in _table_text(table)
    )
    rows = box.findall(f"{W}tr")
    assert len(rows) == 3
    expected_twips = round(DEFAULT_LAYOUT.score_box_row_cm * TWIPS_PER_CM)
    for row_index, row in enumerate(rows):
        height = _row_height(row)
        assert height is not None, f"得分框第 {row_index} 行缺 trHeight"
        assert height.get(f"{W}hRule") == "atLeast"
        assert abs(int(height.get(f"{W}val", "0")) - expected_twips) <= 2
        assert row.find(f"{W}trPr/{W}cantSplit") is not None

    cells = _cells(box)
    assert len(cells) == 15
    for cell in cells:
        borders = cell_borders(cell)
        for side in SIDES:
            element = _border_element(cell, side)
            assert borders[side] == "single", f"得分框 {side} 应为 single，实测 {borders[side]}"
            assert element is not None and element.get(f"{W}sz") == "4"
    last_row_cells = rows[-1].findall(f"{W}tc")
    assert _border_element(last_row_cells[-1], "bottom").get(f"{W}val") == "single"
    assert _border_element(last_row_cells[-1], "right").get(f"{W}val") == "single"


def test_identity_row_uses_at_least_and_explicit_cell_borders(
    repo, tmp_path: Path
) -> None:
    """班级/姓名/学号行 atLeast 454 twips；每格四边显式，空白格 bottom 为 single。"""
    _path, root = _render(_midterm(repo), tmp_path, "identity-v5.docx")
    identity = next(
        table
        for table in _tables(root)
        if len(table.findall(f"{W}tr")) == 1
        and _table_text(table).startswith("班级：")
        and "姓名：" in _table_text(table)
    )
    rows = identity.findall(f"{W}tr")
    row = rows[0]
    height = _row_height(row)
    assert height is not None
    assert height.get(f"{W}hRule") == "atLeast"
    assert abs(int(height.get(f"{W}val", "0")) - 454) <= 2
    assert row.find(f"{W}trPr/{W}cantSplit") is not None

    cells = row.findall(f"{W}tc")
    assert len(cells) == 6
    for cell in cells:
        borders = cell_borders(cell)
        assert all(borders[side] is not None for side in SIDES), (
            f"卷头下划线行有单元格没显式写四边：{borders}"
        )
    # 标签格不画线；横线格只在最后一行的 bottom 画实线（最后一列 right 保持 none）。
    for index in (0, 2, 4):
        assert all(cell_borders(cells[index])[side] == "none" for side in SIDES)
    for index in (1, 3, 5):
        assert cell_borders(cells[index])["bottom"] == "single"
        assert cell_borders(cells[index])["right"] == "none"
    assert _border_element(cells[-1], "bottom").get(f"{W}val") == "single"


# ---------------------------------------------------------------- 作答横线 / 四线三格


def test_answer_lines_use_at_least_and_explicit_bottom_borders(
    repo, tmp_path: Path
) -> None:
    """作答横线每行 atLeast 510 twips；每格四边显式，仅 bottom 为 single。"""
    _path, root = _render(_midterm(repo), tmp_path, "answer-lines-v5.docx")
    line_tables = [
        table
        for table in _tables(root)
        if all(len(row.findall(f"{W}tc")) == 1 for row in table.findall(f"{W}tr"))
        and not _table_text(table).strip()
        and len(table.findall(f"{W}tr")) in (1, 2, 3)
    ]
    assert line_tables, "卷面里找不到作答横线表格"
    for table in line_tables:
        rows = table.findall(f"{W}tr")
        assert 1 <= len(rows) <= 3
        for row_index, row in enumerate(rows):
            height = _row_height(row)
            assert height is not None
            assert height.get(f"{W}hRule") == "atLeast", (
                f"答题横线第 {row_index} 行仍用 {height.get(f'{W}hRule')}"
            )
            assert abs(int(height.get(f"{W}val", "0")) - 510) <= 2
            assert row.find(f"{W}trPr/{W}cantSplit") is not None
            cell = row.findall(f"{W}tc")[0]
            borders = cell_borders(cell)
            assert borders["bottom"] == "single"
            assert borders["top"] == "none"
            assert borders["left"] == "none"
            assert borders["right"] == "none"
        last_cell = rows[-1].findall(f"{W}tc")[0]
        assert _border_element(last_cell, "bottom").get(f"{W}val") == "single"
        assert _border_element(last_cell, "right").get(f"{W}val") == "none"


def test_pinyin_grid_uses_at_least_and_explicit_cell_borders(tmp_path: Path) -> None:
    """四线三格 4 行 atLeast、等距；每格四边显式，4 条横线由单元格边框给出。"""
    _path, root = _render(_sample_paper(), tmp_path, "pinyin-grid-v5.docx")
    grids = [
        table
        for table in _tables(root)
        if len(table.findall(f"{W}tr")) == 4
        and all(len(row.findall(f"{W}tc")) == 1 for row in table.findall(f"{W}tr"))
    ]
    assert grids, "样例卷里找不到四线三格表格"
    for grid in grids:
        rows = grid.findall(f"{W}tr")
        heights = []
        for row_index, row in enumerate(rows):
            height = _row_height(row)
            assert height is not None
            assert height.get(f"{W}hRule") == "atLeast"
            assert row.find(f"{W}trPr/{W}cantSplit") is not None
            heights.append(height.get(f"{W}val"))
        assert len(set(heights)) == 1, f"四线三格四行要等距，实测 {heights}"

        cells = [row.findall(f"{W}tc")[0] for row in rows]
        for cell_index, cell in enumerate(cells):
            borders = cell_borders(cell)
            assert all(borders[side] is not None for side in SIDES)
            assert borders["left"] == "none"
            assert borders["right"] == "none"
            if cell_index == 0:
                assert borders["top"] == "single"
            else:
                assert borders["top"] == "none"
            expected_bottom = "none" if cell_index == len(cells) - 1 else "single"
            assert borders["bottom"] == expected_bottom, (
                f"四线三格第 {cell_index} 行 bottom 应为 {expected_bottom}，实测 {borders['bottom']}"
            )
        assert _border_element(cells[-1], "bottom").get(f"{W}val") == "none"
        assert _border_element(cells[-1], "right").get(f"{W}val") == "none"


# ---------------------------------------------------------------- 确定性


def test_midterm_two_renders_have_identical_sha256(repo, tmp_path: Path) -> None:
    """同一份 Paper 两次渲染必须逐字节一致。"""
    paper = _midterm(repo)
    first = render_paper(paper, tmp_path / "midterm-1.docx")
    second = render_paper(paper, tmp_path / "midterm-2.docx")
    assert (
        hashlib.sha256(first.read_bytes()).hexdigest()
        == hashlib.sha256(second.read_bytes()).hexdigest()
    )
