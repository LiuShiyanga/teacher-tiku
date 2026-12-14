"""LSYE-37：T2 拼音田字格第三版的结构验收（逐字对齐 / 12pt / 按版心排布）。

先写失败测试再实现（constitution 原则 I）：本文件在实现前应全红，不删断言、不放宽。

- 逐字对齐：一个空 = 该词的几个字 = 几个 1.5cm 田字格；每个音节只占一个拼音格，
  且在自己的田字格正上方（列宽相同、居中对齐）；
- 拼音字号 12pt（`w:sz w:val="24"`），不再出现 10.5pt；
- 每行格数由版心宽度算出（17.0 ÷ 1.5 = 11 格，词间 0.3cm 空格位），不固定 3 组；
- 相邻表格不合并、题干/拼音/田字格 keepNext；同卷两次渲染 sha256 一致。

结构断言只读 `.docx` 的 XML；视觉与打印仍由产品主人人工验收。
"""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

from teacher_tiku.assembly.paper import build_paper
from teacher_tiku.data.repository import load_repository
from teacher_tiku.models.enums import PaperType
from teacher_tiku.models.paper import AnswerArea, Paper, PaperSection, Question
from teacher_tiku.render.docx import render_paper
from teacher_tiku.render.layout import DEFAULT_LAYOUT
from tests.test_helpers import DATA_SRC

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

# 卷式规格 §7.2：不同词语之间用 1 个空格位（0.3cm）。
WORD_GAP_CM = 0.3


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


def _root(path: Path):
    import xml.etree.ElementTree as ET

    with zipfile.ZipFile(path) as archive:
        return ET.fromstring(archive.read("word/document.xml"))


def _t2_blocks(root) -> list:
    """T2 拼音块：2 行表，第 0 行是拼音、行高 14pt，第 1 行嵌 2×2 田字格。"""
    blocks = []
    for table in root.iter(f"{W}tbl"):
        rows = table.findall(f"{W}tr")
        if len(rows) != 2:
            continue
        if not any(_cell_text(cell) for cell in rows[0].findall(f"{W}tc")):
            continue
        height = rows[0].find(f"{W}trPr/{W}trHeight")
        if height is None or int(height.get(f"{W}val", "0")) > 600:
            continue
        if not _nested_grids(row=rows[1]):
            continue
        blocks.append(table)
    return blocks


def _cell_text(cell) -> str:
    return "".join(node.text or "" for node in cell.iter(f"{W}t")).strip()


def _grids_in_cell(cell) -> list:
    """单元格里的 2×2 田字格（外层表的一列 = 一个字格）。"""
    return [
        nested
        for nested in cell.iter(f"{W}tbl")
        if len(nested.findall(f"{W}tr")) == 2
        and all(len(row.findall(f"{W}tc")) == 2 for row in nested.findall(f"{W}tr"))
    ]


def _nested_grids(row) -> list:
    grids = []
    for cell in row.findall(f"{W}tc"):
        for nested in cell.iter(f"{W}tbl"):
            nested_rows = nested.findall(f"{W}tr")
            if len(nested_rows) == 2 and all(
                len(nested_row.findall(f"{W}tc")) == 2 for nested_row in nested_rows
            ):
                grids.append(nested)
    return grids


def _grid_widths(block) -> list[int]:
    return [
        int(column.get(f"{W}w", "0"))
        for column in block.findall(f"{W}tblGrid/{W}gridCol")
    ]


def _expected_rows(words: list[str]) -> list[list[str]]:
    """独立实现一遍「按版心宽度换行」的规则，用来对照渲染结果。

    版心宽 = 210 − 左 20 − 右 20 mm = 17.0cm；一个字格 1.5cm；词间 0.3cm。
    贪心装满：放不下下一个词就换行（行末只剩不足一个词的宽度）。
    """
    box_cm = DEFAULT_LAYOUT.tianzi_cell_cm * 2
    capacity = DEFAULT_LAYOUT.content_width_cm
    rows: list[list[str]] = []
    current: list[str] = []
    used = 0.0
    for word in words:
        width = len(word) * box_cm
        gap = WORD_GAP_CM if current else 0.0
        if current and used + gap + width > capacity:
            rows.append(current)
            current = []
            used = 0.0
            gap = 0.0
        current.append(word)
        used += gap + width
    if current:
        rows.append(current)
    return rows


def _blocks_of_question(root, number: int) -> list:
    """卷面顺序里「第 number 题」题干后面的所有表格（到下一道题干为止）。"""
    body = root.find(f"{W}body")
    blocks = list(body)
    start = next(
        index
        for index, block in enumerate(blocks)
        if block.tag == f"{W}p"
        and "".join(node.text or "" for node in block.iter(f"{W}t"))
        .strip()
        .startswith(f"{number}. ")
    )
    tables = []
    for block in blocks[start + 1 :]:
        if block.tag == f"{W}tbl":
            tables.append(block)
            continue
        text = "".join(node.text or "" for node in block.iter(f"{W}t")).strip()
        if block.tag == f"{W}p" and text and text.split(".")[0].isdigit():
            break
    return tables


def _t2_question(repo) -> Question:
    return next(
        question
        for question in _midterm(repo).questions()
        if question.type_code == "T2"
    )


# ---------------------------------------------------------------- 逐字对齐


def test_each_pinyin_cell_holds_one_syllable_and_one_grid_below(
    repo, tmp_path: Path
) -> None:
    """每个拼音格只有一个音节，正下方就是它自己那个字的田字格。"""
    paper = _midterm(repo)
    t2 = _t2_question(repo)
    root = _root(render_paper(paper, tmp_path / "midterm.docx"))

    blocks = _t2_blocks(root)
    assert blocks, "卷面里找不到 T2 拼音块"

    pairs: list[tuple[str, int]] = []
    for block in blocks:
        rows = block.findall(f"{W}tr")
        pinyin_cells = rows[0].findall(f"{W}tc")
        grid_cells = rows[1].findall(f"{W}tc")
        assert len(pinyin_cells) == len(grid_cells), "拼音行与田字格行的列数必须一致"
        for column, pinyin_cell in enumerate(pinyin_cells):
            text = _cell_text(pinyin_cell)
            if not text:
                continue  # 词间 0.3cm 空格位
            assert text.split() == [text], f"拼音格里应是单个音节，实测 {text!r}"
            # 逐列核对：这个音节所在的那一列，恰好嵌一个 2×2 田字格。
            own = _grids_in_cell(grid_cells[column])
            assert len(own) == 1, f"音节 {text!r} 正下方应有且只有一个田字格"
            pairs.append((text, len(own)))

    expected = [syllable for hint in t2.pinyin_hints for syllable in hint.split()]
    assert [text for text, _ in pairs] == expected, (
        "音节顺序必须与题库拼音提示逐音节一致"
    )
    assert sum(grids for _, grids in pairs) == sum(
        len(word) for word in t2.answer_blanks
    ), "音节数（= 拼音格数）必须等于田字格数，也等于答案字数"


def test_all_units_1_to_4_t2_questions_render_per_syllable(
    repo, tmp_path: Path
) -> None:
    """1–4 单元 32 道 T2 一起排：每个音节一格、每个字一田字格。"""
    t2s = [
        question
        for question in repo.questions()
        if question.type_code == "T2" and question.unit in (1, 2, 3, 4)
    ]
    assert len(t2s) == 32, f"1–4 单元应有 32 道 T2，实测 {len(t2s)}"
    questions = [
        Question(
            number=index,
            stem=question.stem,
            answer=question.answer,
            question_type="看拼音写词语",
            answer_area=AnswerArea.TIANZIGE,
            score=float(question.score),
            source_id=question.id,
            type_code="T2",
            pinyin_hints=question.pinyin_hints,
            answer_blanks=question.answer_blanks,
        )
        for index, question in enumerate(t2s, start=1)
    ]
    paper = Paper(
        title="T2 拼音排版验收",
        grade="六年级上册",
        unit="第1–4单元",
        total_score=sum(question.score for question in questions),
        sections=[
            PaperSection(number="一", title="看拼音，写词语", questions=questions)
        ],
    )
    root = _root(render_paper(paper, tmp_path / "t2.docx"))

    rendered = [
        _cell_text(cell)
        for block in _t2_blocks(root)
        for cell in block.findall(f"{W}tr")[0].findall(f"{W}tc")
        if _cell_text(cell)
    ]
    expected = [
        syllable
        for question in t2s
        for hint in question.pinyin_hints
        for syllable in hint.split()
    ]
    assert rendered == expected
    assert sum(
        len(_nested_grids(row=block.findall(f"{W}tr")[1])) for block in _t2_blocks(root)
    ) == sum(len(word) for question in t2s for word in question.answer_blanks)


# ---------------------------------------------------------------- 字号


def test_t2_pinyin_runs_are_twelve_point(repo, tmp_path: Path) -> None:
    """T2 拼音格里每个 run 的字号都是 12pt（`w:sz w:val="24"`），不再有 10.5pt。"""
    paper = _midterm(repo)
    root = _root(render_paper(paper, tmp_path / "pinyin-size.docx"))

    sizes = set()
    for block in _t2_blocks(root):
        for cell in block.findall(f"{W}tr")[0].findall(f"{W}tc"):
            if not _cell_text(cell):
                continue
            for run in cell.iter(f"{W}r"):
                size = run.find(f"{W}rPr/{W}sz")
                assert size is not None, f"拼音 run 没有显式字号：{_cell_text(cell)!r}"
                sizes.add(size.get(f"{W}val"))

    assert sizes == {"24"}, f"T2 拼音字号应统一 12pt（w:val=24），实测 {sorted(sizes)}"
    assert DEFAULT_LAYOUT.pinyin_size_pt == 12.0


def test_pinyin_size_in_doc_matches_layout() -> None:
    """`docs/卷式规格.md` §6 的拼音字号必须与 `Layout.pinyin_size_pt` 一致。"""
    text = (DATA_SRC.parent / "docs" / "卷式规格.md").read_text(encoding="utf-8")
    row = next(line for line in text.splitlines() if line.startswith("| 拼音 |"))
    assert "12pt（小四）" in row, f"§6 拼音字号没同步到 12pt：{row}"
    assert DEFAULT_LAYOUT.pinyin_size_pt == 12.0


# ---------------------------------------------------------------- 按版心排布


def test_t2_rows_are_packed_by_content_width_not_three_words(
    repo, tmp_path: Path
) -> None:
    """每行格数由版心宽度算出（11 格 / 5 个两字词），不写死 3 组。"""
    capacity_twips = round(DEFAULT_LAYOUT.content_width_cm * 566.929)
    box_twips = round(DEFAULT_LAYOUT.tianzi_cell_cm * 2 * 566.929)

    paper = _midterm(repo)
    t2 = _t2_question(repo)
    root = _root(render_paper(paper, tmp_path / "packing.docx"))

    # 本卷 Q1 的 6 个空按 17.0cm 版心贪心装满，而不是固定「3 组/行」。
    expected_rows = _expected_rows(list(t2.answer_blanks))
    expected_shapes = [[len(word) for word in row] for row in expected_rows]

    blocks = _blocks_of_question(root, t2.number)
    assert blocks, "第 1 题（T2）后面没有拼音/田字格表格"
    actual_shapes: list[list[int]] = []
    for block in blocks:
        widths = _grid_widths(block)
        assert sum(widths) <= capacity_twips + 2, (
            f"拼音行总宽 {sum(widths)} twips 超出 17cm 版心（{capacity_twips}）"
        )
        pinyin_cells = block.findall(f"{W}tr")[0].findall(f"{W}tc")
        row_shape: list[int] = []
        current = 0
        for width in widths:
            if abs(width - box_twips) <= 2:  # 1.5cm 字格
                current += 1
            elif current:  # 0.3cm 词间空格位：一个词结束
                row_shape.append(current)
                current = 0
        if current:
            row_shape.append(current)
        assert len(row_shape) <= len(pinyin_cells)
        actual_shapes.append(row_shape)

    assert actual_shapes == expected_shapes, (
        f"拼音行分组与版心算法不一致：渲染 {actual_shapes}，算法 {expected_shapes}"
    )
    assert max(len(row) for row in actual_shapes) > 3, "一行只放 3 组的旧版式没有修掉"


# ---------------------------------------------------------------- 分页与合并


def test_adjacent_tables_are_not_merged_and_keep_next(repo, tmp_path: Path) -> None:
    """相邻表格之间必须夹一个占位段落；题干与拼音行 keepNext。"""
    paper = _midterm(repo)
    root = _root(render_paper(paper, tmp_path / "merge.docx"))
    body = root.find(f"{W}body")
    blocks = list(body)

    for index, block in enumerate(blocks[:-1]):
        assert not (block.tag == f"{W}tbl" and blocks[index + 1].tag == f"{W}tbl"), (
            "相邻两张表会被 Word/WPS/LibreOffice 合并，中间必须夹一个段落"
        )

    stem = next(
        paragraph
        for paragraph in root.iter(f"{W}p")
        if "".join(node.text or "" for node in paragraph.iter(f"{W}t")).startswith(
            "1. 看拼音"
        )
    )
    assert stem.find(f"{W}pPr/{W}keepNext") is not None, "T2 题干要 keepNext 到拼音行"

    for block in _t2_blocks(root):
        for cell in block.findall(f"{W}tr")[0].findall(f"{W}tc"):
            if _cell_text(cell):
                assert cell.find(f"{W}p/{W}pPr/{W}keepNext") is not None, (
                    "拼音行要 keepNext 到下方田字格"
                )


def test_two_midterm_renders_have_identical_sha256(repo, tmp_path: Path) -> None:
    """同一份 `Paper` 两次渲染必须逐字节一致。"""
    paper = _midterm(repo)
    first = render_paper(paper, tmp_path / "midterm-1.docx")
    second = render_paper(paper, tmp_path / "midterm-2.docx")
    assert (
        hashlib.sha256(first.read_bytes()).hexdigest()
        == hashlib.sha256(second.read_bytes()).hexdigest()
    )


def test_load_repository_smoke() -> None:
    """守住本文件的数据来源：题库仍能加载（避免上面用例靠失效 fixture 假绿）。"""
    assert len(load_repository(DATA_SRC).questions()) > 0
