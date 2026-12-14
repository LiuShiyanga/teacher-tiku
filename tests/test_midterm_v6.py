"""LSYE-42：T2 拼音在 Word 里高低不齐——改成「同一段落 + 居中制表位」的结构验收。

先写失败测试再实现（constitution 原则 I）：实现前本文件应全红，不删断言、不放宽。

根因：旧版一行拼音拆成每字一个单元格（每字合并 2 列），单元格 `top` 对齐且行高
`atLeast`；带声调的大写/组合字符与带降部的 q/g/y/p 行盒高度不同，Word 会把基线
画在不同高度，WPS 却按同一基线处理。

修法：一行拼音合并成**一个跨整行的单元格 + 一个段落**，每个音节用**居中制表位**
定位到正下方田字格的中心（从列宽算出，含 0.3cm 词距列）。同一段落里的 run 共用
一条基线，Word 与 WPS 都会对齐。

注意制表位语义：Word（以及 LibreOffice 实测）的居中制表位对齐的是**制表符之后**
的文本，所以段落是 `⇥ lǜ ⇥ yīn ⇥ …`（每个音节前一个 tab，n 个音节 = n 个 tab，
末尾不留多余 tab）；若照字面写成 `lǜ ⇥ yīn ⇥ …`，第一个音节会落在单元格左缘、
其余音节错位到前一个格子的中心。

结构断言只读 `.docx` 的 XML；Word/WPS 真机显示与打印验收仍由产品主人人工确认。
"""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from teacher_tiku.assembly.paper import build_paper
from teacher_tiku.assembly.sample import assemble_sample_paper
from teacher_tiku.data.sample import load_sample_paper
from teacher_tiku.models.enums import PaperType
from teacher_tiku.models.paper import Paper
from teacher_tiku.render.docx import render_paper
from teacher_tiku.render.layout import DEFAULT_LAYOUT
from tests.test_helpers import DATA_SRC, REPO_ROOT
from tests.tianzi_helpers import (
    EXPECTED_TIANZI_BORDERS,
    W,
    cell_borders,
    docx_root,
    pinyin_cell,
    pinyin_tab_stops,
    pinyin_tokens,
    row_cells_with_cols,
    tianzi_grid_columns,
    tianzi_tables,
)

WPS = "{http://schemas.microsoft.com/office/word/2010/wordprocessingShape}"
TWIPS_PER_CM = 566.929
HALF_CELL_TWIPS = round(DEFAULT_LAYOUT.tianzi_cell_cm * TWIPS_PER_CM)  # 425
PINYIN_LINE_TWIPS = round(DEFAULT_LAYOUT.pinyin_line_pt * 20)  # 14pt = 280 twips
GAP_TWIPS = round(0.3 * TWIPS_PER_CM)  # 170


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


def _syllables_in(cell) -> list[str]:
    tokens = pinyin_tokens(cell)
    return [token for token in tokens if token is not None]


def _assert_tab_then_syllable_pattern(cell) -> None:
    """段落结构必须是 `tab, 音节, tab, 音节, …`：tab 数与音节数相等且没有尾随 tab。"""
    tokens = pinyin_tokens(cell)
    syllables = [token for token in tokens if token is not None]
    assert syllables, "拼音段落里没有音节文本"
    assert tokens.count(None) == len(syllables), (
        f"tab 数量必须等于音节数：{tokens.count(None)} tabs vs {len(syllables)} 音节"
    )
    assert tokens[0] is None, "第一个音节前必须有 tab，否则它不会被居中制表位定位"
    assert tokens[-1] is not None, "末尾不能有多余 tab"
    assert [token is None for token in tokens] == [
        index % 2 == 0 for index in range(len(tokens))
    ], f"段落必须 tab / 音节 交替出现：{tokens}"


def _expected_tab_positions(table, cell_start_col: int) -> list[float]:
    """按列宽独立重算：每个字格中心相对拼音单元格左缘的 twips。"""
    widths = [
        int(column.get(f"{W}w", "0"))
        for column in table.findall(f"{W}tblGrid/{W}gridCol")
    ]
    offset = sum(widths[:cell_start_col])
    positions: list[float] = []
    for start_col in tianzi_grid_columns(table):
        center = (
            sum(widths[:start_col])
            + (widths[start_col] + widths[start_col + 1]) / 2
            - offset
        )
        positions.append(center)
    return positions


# ---------------------------------------------------------------- 同一段落 + tab


def test_t2_pinyin_row_is_one_cell_one_paragraph_with_tab_per_syllable(
    repo, tmp_path: Path
) -> None:
    """一行拼音只有一个合并单元格、一个段落；每个音节都有且只有一个 tab。"""
    _path, root = _render(_midterm(repo), tmp_path, "pinyin-paragraph.docx")
    tables = tianzi_tables(root)
    assert tables, "卷面里找不到 T2 拼音块"

    for table in tables:
        rows = table.findall(f"{W}tr")
        assert len(rows) == 3
        ncols = len(table.findall(f"{W}tblGrid/{W}gridCol"))
        row0 = row_cells_with_cols(rows[0])
        assert len(row0) == 1, f"拼音行应合并成一个跨行单元格，实测 {len(row0)} 个"
        cell, start_col, span = row0[0]
        assert start_col == 0 and span == ncols, (
            f"拼音单元格应跨整行：start_col={start_col}, span={span}, ncols={ncols}"
        )
        assert len(cell.findall(f"{W}p")) == 1, "拼音单元格里必须只有一个段落"

        _assert_tab_then_syllable_pattern(cell)
        syllables = _syllables_in(cell)
        assert len(syllables) == len(tianzi_grid_columns(table)), (
            "音节数必须等于正下方田字格数（逐字对应）"
        )
        # 没有用空格凑对齐：音节里与音节之间都不能夹普通/全角空格。
        for syllable in syllables:
            assert syllable and not any(char.isspace() for char in syllable), (
                f"音节里不得夹空格：{syllable!r}"
            )

    rendered = [s for table in tables for s in _syllables_in(pinyin_cell(table)[0])]
    expected = [
        syllable
        for question in _midterm(repo).questions()
        if question.type_code == "T2"
        for hint in question.pinyin_hints
        for syllable in hint.split()
    ]
    assert rendered == expected, "音节内容与顺序必须与题库 pinyin_hints 逐音节一致"


# ---------------------------------------------------------------- 居中制表位位置


def test_each_pinyin_tab_stop_equals_its_grid_cell_center(repo, tmp_path: Path) -> None:
    """每个制表位都是居中制表位，位置等于对应字格中心（±1 twip），并计入 0.3cm 词距列。"""
    _path, root = _render(_midterm(repo), tmp_path, "pinyin-tabs.docx")
    tables = tianzi_tables(root)
    assert tables, "卷面里找不到 T2 拼音块"

    gaps_seen = False
    for table in tables:
        cell, cell_start_col = pinyin_cell(table)
        stops = pinyin_tab_stops(cell)
        syllables = _syllables_in(cell)
        assert stops, "拼音段落缺少 w:tabs 制表位定义"
        assert len(stops) == len(syllables), (
            f"制表位数 {len(stops)} 必须等于音节数 {len(syllables)}"
        )
        for value, _pos in stops:
            assert value == "center", (
                f"制表位必须是居中制表位（center），实测 {value!r}"
            )

        positions = [pos for _value, pos in stops]
        expected = _expected_tab_positions(table, cell_start_col)
        assert len(positions) == len(expected)
        assert positions == sorted(positions), f"制表位必须从左到右递增：{positions}"
        for index, (position, target) in enumerate(
            zip(positions, expected, strict=True)
        ):
            assert abs(position - target) <= 1, (
                f"第 {index + 1} 个制表位 pos={position} 与字格中心 {target} 相差超过 1 twip"
            )

        widths = [
            int(column.get(f"{W}w", "0"))
            for column in table.findall(f"{W}tblGrid/{W}gridCol")
        ]
        for start_col in tianzi_grid_columns(table):
            if start_col and abs(widths[start_col - 1] - GAP_TWIPS) <= 2:
                gaps_seen = True
    assert gaps_seen, (
        "测试前提：卷面里应有带 0.3cm 词距列的拼音行，用来验证词距列计入中心"
    )


def test_sample_paper_number_column_keeps_pinyin_tabs_aligned(tmp_path: Path) -> None:
    """样例卷 T2 行首有 0.85cm 题号列：拼音单元格相对起点偏移后，制表位仍落在字格中心。"""
    _path, root = _render(_sample_paper(), tmp_path, "sample-tabs.docx")
    tables = tianzi_tables(root)
    assert tables, "样例卷里找不到带拼音的田字格表"

    checked = 0
    for table in tables:
        row0 = row_cells_with_cols(table.findall(f"{W}tr")[0])
        assert len(row0) == 2, "样例卷的拼音行应是「题号列 + 合并的拼音列」两格"
        cell, cell_start_col = pinyin_cell(table)
        assert cell_start_col > 0, "样例卷的拼音单元格应在题号列之后"
        assert len(cell.findall(f"{W}p")) == 1, "拼音单元格里必须只有一个段落"
        _assert_tab_then_syllable_pattern(cell)

        stops = pinyin_tab_stops(cell)
        positions = [pos for _value, pos in stops]
        expected = _expected_tab_positions(table, cell_start_col)
        assert len(positions) == len(expected)
        for index, (position, target) in enumerate(
            zip(positions, expected, strict=True)
        ):
            assert abs(position - target) <= 1, (
                f"样例卷第 {index + 1} 个制表位 pos={position} 与字格中心 {target} 不符"
            )
        checked += 1
    assert checked > 0


# ---------------------------------------------------------------- 不变的结构约束


def test_pinyin_stays_12pt_and_grid_borders_and_row_heights_unchanged(
    repo, tmp_path: Path
) -> None:
    """拼音仍 12pt；田字格四边 border 与 atLeast 行高不变；仍逐字对应。"""
    path, root = _render(_midterm(repo), tmp_path, "pinyin-invariants.docx")
    tables = tianzi_tables(root)
    assert tables, "卷面里找不到 T2 拼音块"

    for table in tables:
        rows = table.findall(f"{W}tr")
        assert len(rows) == 3
        for row_index, row in enumerate(rows):
            height = row.find(f"{W}trPr/{W}trHeight")
            assert height is not None, f"第 {row_index} 行缺 trHeight"
            assert height.get(f"{W}hRule") == "atLeast", (
                f"第 {row_index} 行行高应为 atLeast，实测 {height.get(f'{W}hRule')}"
            )
            expected = PINYIN_LINE_TWIPS if row_index == 0 else HALF_CELL_TWIPS
            assert abs(int(height.get(f"{W}val", "0")) - expected) <= 2
            assert row.find(f"{W}trPr/{W}cantSplit") is not None

        cell, _start = pinyin_cell(table)
        text_runs = [
            run
            for run in cell.iter(f"{W}r")
            if "".join(node.text or "" for node in run.iter(f"{W}t"))
        ]
        assert text_runs, "拼音段落里没有文本 run"
        for run in text_runs:
            size = run.find(f"{W}rPr/{W}sz")
            assert size is not None and size.get(f"{W}val") == "24", (
                "拼音 run 必须仍是 12pt（w:sz w:val=24）"
            )
            fonts = run.find(f"{W}rPr/{W}rFonts")
            assert fonts is not None and fonts.get(f"{W}eastAsia") == "宋体", (
                "拼音 run 仍须显式写 w:eastAsia=宋体"
            )

        row1 = {col: cell for cell, col, _span in row_cells_with_cols(rows[1])}
        row2 = {col: cell for cell, col, _span in row_cells_with_cols(rows[2])}
        for start_col in tianzi_grid_columns(table):
            for dr, row_map in enumerate((row1, row2)):
                for dc in (0, 1):
                    borders = cell_borders(row_map[start_col + dc])
                    assert borders == EXPECTED_TIANZI_BORDERS[(dr, dc)], (
                        f"田字格子格({dr},{dc})边框被改动：{borders}"
                    )

    xml = zipfile.ZipFile(path).read("word/document.xml")
    assert b"tl2br" not in xml and b"tr2bl" not in xml, "田字格不得出现对角线"


def test_seal_line_is_still_the_only_drawing_and_lives_in_header(
    repo, tmp_path: Path
) -> None:
    """密封线仍是全包唯一 `w:drawing` / `wps:txbx`，且在页眉部件里。"""
    path, _root = _render(_midterm(repo), tmp_path, "pinyin-seal.docx")
    with zipfile.ZipFile(path) as archive:
        parts = {
            name: archive.read(name)
            for name in archive.namelist()
            if name.endswith(".xml")
        }

    drawings: list[str] = []
    text_boxes: list[str] = []
    for name, data in sorted(parts.items()):
        xml_root = ET.fromstring(data)
        drawings.extend([name] * sum(1 for _ in xml_root.iter(f"{W}drawing")))
        text_boxes.extend([name] * sum(1 for _ in xml_root.iter(f"{WPS}txbx")))
    assert len(drawings) == 1, f"全包应只有密封线 1 个 drawing，实测 {drawings}"
    assert len(text_boxes) == 1, f"全包应只有密封线 1 个文本框，实测 {text_boxes}"
    assert drawings[0].startswith("word/header"), f"密封线必须挂在页眉：{drawings[0]}"
    assert "密封线内不要答题" in parts[drawings[0]].decode("utf-8")


def test_two_midterm_renders_with_tab_pinyin_have_identical_sha256(
    repo, tmp_path: Path
) -> None:
    """同一份 Paper 两次渲染必须逐字节一致。"""
    paper = _midterm(repo)
    first = render_paper(paper, tmp_path / "midterm-1.docx")
    second = render_paper(paper, tmp_path / "midterm-2.docx")
    assert (
        hashlib.sha256(first.read_bytes()).hexdigest()
        == hashlib.sha256(second.read_bytes()).hexdigest()
    )


def test_spec_records_same_paragraph_center_tab_pinyin_row() -> None:
    """`docs/卷式规格.md` §7.2 必须写明 T2 拼音行「同一段落 + 居中制表位」。"""
    text = (REPO_ROOT / "docs" / "卷式规格.md").read_text(encoding="utf-8")
    pinyin_row = next(
        line for line in text.splitlines() if line.startswith("| 拼音位置 |")
    )
    assert "同一段落" in pinyin_row, f"§7.2 要写明拼音行落在同一段落：{pinyin_row}"
    assert "制表位" in pinyin_row, f"§7.2 要写明用居中制表位定位：{pinyin_row}"
    assert "12pt" in pinyin_row and "逐字" in pinyin_row and "正上方" in pinyin_row
    # 数据源路径没变（守住本测试的读取口径）。
    assert (DATA_SRC / "config" / "paper-profiles.yaml").is_file()
