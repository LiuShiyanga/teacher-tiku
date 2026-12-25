"""LSYE-81：T1 抄写题作答区改为田字格（方格），配置/渲染/解析措辞/预览提示对齐。

TDD：本文件先于实现存在。改动前 T1 在 `question-types.yaml` 里是 `line`，
空白卷渲染为 0.9cm 单行横线，解析写「方格」；以下断言在实现前必须失败（红）。
"""

from __future__ import annotations

import os
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from teacher_tiku.assembly.paper import build_paper
from teacher_tiku.data.repository import load_repository
from teacher_tiku.models.enums import PaperType, ReviewStatus
from teacher_tiku.models.paper import (
    AnswerArea,
    Paper,
    PaperSection,
    Question as PaperQuestion,
)
from teacher_tiku.render.docx import render_paper
from teacher_tiku.web.app import _answer_area_hint
from tests.test_helpers import DATA_SRC, REPO_ROOT
from tests.tianzi_helpers import (
    EXPECTED_TIANZI_BORDERS,
    cell_borders,
    nested_table_count,
    row_cells_with_cols,
)

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
TWIPS_PER_CM = 566.929
CONTENT_WIDTH_CM = 17.0
T1_MAX_PER_ROW = 8

T1_IDS = ["g6v1u5-036", "g6v1u5-037", "g6v2u5-036", "g6v2u5-037"]
T1_ANSWERS = {
    "g6v1u5-036": "夏天是万物迅速生长的季节。",
    "g6v1u5-037": "我打开一看，是一件淡绿色的、透明的新雨衣。",
    "g6v2u5-036": "真理诞生于一百个问号之后。",
    "g6v2u5-037": "我那时以为凡能发出声音的，都是活的生物。",
}
T1_INSTRUCTION = "正确、工整地抄写句子，力求美观。"

# 六上/六下期末卷（seed=42）稳定的题量与题型分布；本单不改配比。
FINAL_EXPECTED = {
    1: {
        "question_count": 23,
        "type_counts": {
            "T1": 1,
            "T2": 1,
            "T4": 5,
            "T6": 1,
            "T7": 3,
            "T8": 1,
            "T12": 1,
            "T13": 4,
            "T14": 4,
            "T15": 1,
            "T16": 1,
        },
    },
    2: {
        "question_count": 25,
        "type_counts": {
            "T1": 1,
            "T2": 1,
            "T4": 7,
            "T6": 1,
            "T7": 4,
            "T8": 1,
            "T12": 1,
            "T13": 4,
            "T14": 4,
            "T16": 1,
        },
    },
}


# ---------------------------------------------------------------- 结构读取工具


def _docx_root(path: Path):
    with zipfile.ZipFile(path) as archive:
        return ET.fromstring(archive.read("word/document.xml"))


def _paragraph_text(element) -> str:
    return "".join(node.text or "" for node in element.iter(f"{W}t")).strip()


def _body_blocks(root) -> list:
    body = root.find(f"{W}body")
    assert body is not None
    return list(body)


def _answer_tables_after(root, number: int) -> list:
    """定位卷面上第 `number` 题题干之后、下一题题干之前的作答区表格。"""
    blocks = _body_blocks(root)
    prefix = f"{number}. "
    for index, block in enumerate(blocks):
        if block.tag != f"{W}p":
            continue
        if not _paragraph_text(block).startswith(prefix):
            continue
        tables = []
        for following in blocks[index + 1 :]:
            if following.tag == f"{W}tbl":
                tables.append(following)
                continue
            if following.tag == f"{W}p":
                if _paragraph_text(following):
                    break
                continue
        return tables
    raise AssertionError(f"卷面里找不到第 {number} 题题干")


def _row_height(row):
    height = row.find(f"{W}trPr/{W}trHeight")
    assert height is not None, "作答区行缺少 w:trHeight"
    return height


def _tables_grid_count(table) -> int:
    rows = table.findall(f"{W}tr")
    assert len(rows) == 2, (
        f"T1 田字格无拼音行，应是 2 行×2 列的田字格表，实测 {len(rows)} 行"
    )
    row0 = rows[0].findall(f"{W}tc")
    row1 = rows[1].findall(f"{W}tc")
    assert len(row0) == len(row1)
    assert len(row0) >= 2 and len(row0) % 2 == 0, (
        f"田字格每字占 2 列，单元格数应为偶数：{len(row0)}"
    )
    return len(row0) // 2


def _assert_tianzi_table(table, *, expected_boxes: int) -> int:
    """按既有田字格口径（tests/tianzi_helpers.py）断言单层表结构，返回格数。"""
    assert sum(1 for _ in table.iter(f"{W}tbl")) == 1, "田字格表内不得再嵌表"
    assert table.find(f".//{W}tl2br") is None, "田字格不得出现 tl2br 对角线"
    assert table.find(f".//{W}tr2bl") is None, "田字格不得出现 tr2bl 对角线"

    layout = table.find(f"{W}tblPr/{W}tblLayout")
    assert layout is not None and layout.get(f"{W}type") == "fixed", (
        "田字格表必须固定布局"
    )

    rows = table.findall(f"{W}tr")
    grids = _tables_grid_count(table)
    assert grids == expected_boxes

    grid_cols = table.findall(f"{W}tblGrid/{W}gridCol")
    assert len(grid_cols) == grids * 2, (
        f"田字格列数应为 2×格数={grids * 2}，实测 {len(grid_cols)}"
    )
    width_twips = sum(int(col.get(f"{W}w", "0")) for col in grid_cols)
    assert width_twips <= CONTENT_WIDTH_CM * TWIPS_PER_CM + 2, (
        f"田字格总宽 {width_twips} twips 超出 17.0cm 版心"
    )
    for col in grid_cols:
        assert abs(int(col.get(f"{W}w", "0")) - 425) <= 2, (
            "每半格应为 0.75cm（425 twips）"
        )

    for row in rows:
        height = _row_height(row)
        assert height.get(f"{W}hRule") == "atLeast", "田字格行高用 atLeast"
        assert abs(int(height.get(f"{W}val", "0")) - 425) <= 2, (
            "田字格半格行高应为 0.75cm（425 twips）"
        )
        assert row.find(f"{W}trPr/{W}cantSplit") is not None, "田字格每行要 cantSplit"

    cells_by_row = []
    for row in rows:
        cells = {}
        for cell, start_col, span in row_cells_with_cols(row):
            assert span == 1, f"T1 田字格不得有跨列：col={start_col} span={span}"
            cells[start_col] = cell
        cells_by_row.append(cells)

    for grid_index in range(grids):
        base_col = grid_index * 2
        for row_in_block in (0, 1):
            for col_in_block in (0, 1):
                cell = cells_by_row[row_in_block][base_col + col_in_block]
                actual = cell_borders(cell)
                expected = EXPECTED_TIANZI_BORDERS[(row_in_block, col_in_block)]
                for side, value in expected.items():
                    assert actual[side] == value, (
                        f"第 {grid_index + 1} 格子格 ({row_in_block},{col_in_block}) "
                        f"{side} 应为 {value}，实测 {actual[side]}"
                    )
    return grids


def _assert_line_table(table) -> None:
    rows = table.findall(f"{W}tr")
    assert 1 <= len(rows) <= 3, "答题横线应为 1–3 行"
    for row in rows:
        cells = row.findall(f"{W}tc")
        assert len(cells) == 1, "答题横线应为单列表格"
        height = _row_height(row)
        assert height.get(f"{W}hRule") == "atLeast"
        assert abs(int(height.get(f"{W}val", "0")) - 510) <= 2, (
            "答题横线单行应为 0.9cm（510 twips）"
        )
        assert row.find(f"{W}trPr/{W}cantSplit") is not None
        borders = cell_borders(cells[0])
        assert borders["bottom"] == "single"
        for side in ("top", "left", "right"):
            assert borders[side] == "none", f"答题横线 {side} 应为 none"


def _expected_boxes(answer: str) -> int:
    """T1 格数：答案去掉空白后逐字符计数，汉字与标点各占一格。"""
    return len([char for char in answer if not char.isspace()])


def _stack_t1_tables(root, question: PaperQuestion):
    """在按题渲染的测试卷里取某道 T1 的作答区表格（逐行换行会有多张）。"""
    tables = _answer_tables_after(root, question.number)
    assert tables, f"第 {question.number} 题 T1 后面找不到田字格表"
    return tables


# ---------------------------------------------------------------- fixtures


@pytest.fixture(scope="module")
def module_repo():
    return load_repository(DATA_SRC)


@pytest.fixture(scope="module")
def final_papers(module_repo, tmp_path_factory: pytest.TempPathFactory):
    """真实组卷 + 真实渲染六上/六下期末卷（seed=42），只读 data/。"""
    rendered = {}
    for volume in (1, 2):
        paper = build_paper(
            module_repo,
            grade=6,
            volume=volume,
            exam=PaperType.FINAL,
            academic_year="2026-2027",
            seed=42,
        )
        out_dir = tmp_path_factory.mktemp(f"lsye81-final-{volume}")
        path = out_dir / f"final-{volume}.docx"
        result = render_paper(paper, path)
        rendered[volume] = (paper, path, _docx_root(result))
    return rendered


# ---------------------------------------------------------------- 1. 配置


def test_t1_question_type_config_uses_tianzige(module_repo) -> None:
    spec = module_repo.question_types.get("T1")
    assert spec is not None
    assert spec.answer_area is AnswerArea.TIANZIGE
    # 本单只改 T1 的作答区，分值区间/名称/白名单开关不变。
    assert spec.name == "抄写句子"
    assert spec.score_min == 2
    assert spec.score_max == 3
    assert spec.v1_enabled is True

    # 其它题型的作答区不受影响。
    assert module_repo.question_types.get("T2").answer_area is AnswerArea.TIANZIGE
    assert module_repo.question_types.get("T3").answer_area is AnswerArea.TIANZIGE
    for code in ("T7", "T8", "T13"):
        assert module_repo.question_types.get(code).answer_area is AnswerArea.LINE
    assert module_repo.question_types.get("T16").answer_area is AnswerArea.ESSAY_GRID


# ---------------------------------------------------------------- 2. 真实组卷


def test_final_papers_keep_quota_and_t1_is_tianzige(final_papers) -> None:
    for volume, (paper, _path, _root) in final_papers.items():
        expected = FINAL_EXPECTED[volume]
        assert paper.total_score == pytest.approx(100)
        questions = paper.questions()
        assert len(questions) == expected["question_count"], (
            f"六{'上' if volume == 1 else '下'}期末题量应保持 {expected['question_count']}"
        )
        actual_counts: dict[str, int] = {}
        for question in questions:
            actual_counts[question.type_code] = (
                actual_counts.get(question.type_code, 0) + 1
            )
        assert actual_counts == expected["type_counts"], (
            f"六{'上' if volume == 1 else '下'}期末题型配比变化：{actual_counts}"
        )

        t1 = [question for question in questions if question.type_code == "T1"]
        assert len(t1) == 1, "期末配比固定 1 道 T1"
        assert t1[0].answer_area is AnswerArea.TIANZIGE
        assert t1[0].source_id in T1_IDS


# ---------------------------------------------------------------- 3. 空白卷渲染结构


def test_blank_final_paper_t1_renders_tianzige_instead_of_lines(final_papers) -> None:
    for volume, (paper, path, root) in final_papers.items():
        label = "六上" if volume == 1 else "六下"
        assert nested_table_count(root) == 0, f"{label}期末卷不得出现嵌套表"
        xml = zipfile.ZipFile(path).read("word/document.xml")
        assert b"tl2br" not in xml and b"tr2bl" not in xml, "田字格不得有对角线"

        questions = paper.questions()
        t1 = next(question for question in questions if question.type_code == "T1")
        assert t1.answer_area is AnswerArea.TIANZIGE

        # T1 题干完整保留。
        paragraphs = [_paragraph_text(block) for block in root.iter(f"{W}p")]
        assert f"{t1.number}. {t1.stem}" in paragraphs, f"{label} T1 题干不完整"

        # T1 作答区：单层田字格，汉字与标点各占一格，按行换行不溢出、不截断。
        tables = _stack_t1_tables(root, t1)
        expected = _expected_boxes(t1.answer)
        per_table = [
            _assert_tianzi_table(table, expected_boxes=_tables_grid_count(table))
            for table in tables
        ]
        assert sum(per_table) == expected, (
            f"{label} T1 格数应为 {expected}，实测 {per_table}"
        )
        assert all(0 < count <= T1_MAX_PER_ROW for count in per_table), (
            f"{label} T1 每行格数不得超过 {T1_MAX_PER_ROW}：{per_table}"
        )
        assert per_table == [
            min(T1_MAX_PER_ROW, expected - offset)
            for offset in range(0, expected, T1_MAX_PER_ROW)
        ], f"{label} T1 应按行自动换行、不截断：{per_table}"
        assert len(tables) == -(-expected // T1_MAX_PER_ROW)

        # T1 不再渲染 0.9cm 单行作答横线（1 列、510 twips）。
        for table in tables:
            rows = table.findall(f"{W}tr")
            assert len(rows) == 2, f"{label} T1 的作答区不应是单行横线表"

        # 其它题型（T7 / T13）的答题横线保持不变。
        for code in ("T7", "T13"):
            line_question = next(
                question for question in questions if question.type_code == code
            )
            line_tables = _answer_tables_after(root, line_question.number)
            assert line_tables, f"{label} {code} 找不到答题横线"
            for table in line_tables:
                _assert_line_table(table)

        # 空白卷不泄漏解析/答案内容（T1 的待抄句本身属于题干）。
        document_text = "".join(node.text or "" for node in root.iter(f"{W}t"))
        for question in questions:
            if question.explanation:
                assert question.explanation not in document_text, (
                    f"{label} 空白卷泄漏了第 {question.number} 题解析"
                )


# ---------------------------------------------------------------- 4. 四道 T1 逐一数格


def test_all_four_t1_questions_have_one_grid_per_char_including_punctuation(
    module_repo, tmp_path: Path
) -> None:
    spec = module_repo.question_types.get("T1")
    assert spec is not None
    loaded = [module_repo.by_id(question_id) for question_id in T1_IDS]
    assert all(item is not None for item in loaded)
    repo_questions = [item.question for item in loaded]
    assert sorted(question.id for question in repo_questions) == sorted(T1_IDS)

    # 每道 T1 单独一个大题渲染，避免并排/紧凑路径干扰，走与真实卷相同的 `_write_question`。
    paper_questions = []
    for index, question in enumerate(repo_questions, start=1):
        paper_questions.append(
            PaperQuestion(
                number=index,
                stem=question.stem,
                answer=question.answer,
                explanation=question.explanation,
                question_type=spec.name,
                answer_area=spec.answer_area,
                score=question.score,
                type_code="T1",
                source_id=question.id,
            )
        )
    sections = [
        PaperSection(
            number=number,
            title="抄写句子",
            questions=[question],
        )
        for number, question in zip("一二三四", paper_questions, strict=True)
    ]
    paper = Paper(
        title="T1 抄写题格数校验",
        grade="六年级",
        unit="第五单元",
        total_score=sum(question.score for question in paper_questions),
        sections=sections,
    )
    root = _docx_root(render_paper(paper, tmp_path / "t1-grids.docx"))

    expected_counts = {}
    for question in paper_questions:
        source_id = question.source_id
        assert source_id in T1_ANSWERS
        assert question.answer == T1_ANSWERS[source_id], f"{source_id} 答案被改动"
        expected = _expected_boxes(question.answer)
        expected_counts[source_id] = expected

        tables = _stack_t1_tables(root, question)
        counts = [
            _assert_tianzi_table(table, expected_boxes=_tables_grid_count(table))
            for table in tables
        ]
        assert sum(counts) == expected, (
            f"{source_id} 应有 {expected} 格（含标点、不含空白），实测 {counts}"
        )
        assert all(count <= T1_MAX_PER_ROW for count in counts)
        assert counts == [
            min(T1_MAX_PER_ROW, expected - offset)
            for offset in range(0, expected, T1_MAX_PER_ROW)
        ], f"{source_id} 换行格数不符：{counts}"

        # 预览提示与 Word 实际格数同一口径。
        preview_question = PaperQuestion(
            number=1,
            stem=question.stem,
            answer=question.answer,
            question_type=spec.name,
            answer_area=AnswerArea.TIANZIGE,
            score=question.score,
            type_code="T1",
        )
        assert _answer_area_hint(preview_question) == f"田字格 ×{sum(counts)}"

    # 例：g6v1u5-036「夏天是万物迅速生长的季节。」汉字 12 + 句号 1 = 13 格。
    assert expected_counts["g6v1u5-036"] == 13
    assert expected_counts["g6v2u5-036"] == 13
    # 含顿号/逗号的两句：标点也各占一格（旧口径会少算）。
    assert expected_counts["g6v1u5-037"] == 21
    assert expected_counts["g6v2u5-037"] == 20


# ---------------------------------------------------------------- 5. 解析措辞


def test_t1_explanations_use_grid_wording_and_keep_other_fields(module_repo) -> None:
    t1 = [module_repo.by_id(question_id).question for question_id in T1_IDS]
    assert len(t1) == 4
    for question in t1:
        assert question.type_code == "T1"
        assert question.answer == T1_ANSWERS[question.id], f"{question.id} 答案被改动"
        assert T1_INSTRUCTION in question.stem
        assert question.answer in question.stem
        assert question.score == 3
        assert question.paper_types == [PaperType.FINAL]
        assert question.review_status is ReviewStatus.APPROVED
        assert question.reviewed_by == "刘老师"
        assert question.reviewed_at is not None
        assert question.knowledge_points

        assert "横线上" not in question.explanation, (
            f"{question.id} 解析仍写「横线上」，与田字格作答区不一致"
        )
        assert "方格" in question.explanation or "田字格" in question.explanation, (
            f"{question.id} 解析应统一为方格/田字格口径"
        )
        assert "。" in question.explanation

    # 原写「横线上」的两道改为「方格/田字格」并注明每字/标点占一格。
    for question_id in ("g6v1u5-036", "g6v2u5-036"):
        question = module_repo.by_id(question_id).question
        assert "占一格" in question.explanation, f"{question_id} 解析应说明标点占一格"


# ---------------------------------------------------------------- 6. 预览提示口径


@pytest.mark.parametrize(
    ("answer", "expected_boxes"),
    [
        ("夏天是万物迅速生长的季节。", 13),
        ("我打开一看，是一件淡绿色的、透明的新雨衣。", 21),
        ("真理诞生于一百个问号之后。", 13),
        ("我那时以为凡能发出声音的，都是活的生物。", 20),
    ],
)
def test_preview_hint_for_t1_counts_punctuation(
    answer: str, expected_boxes: int
) -> None:
    question = PaperQuestion(
        number=1,
        stem=f"{T1_INSTRUCTION}{answer}",
        answer=answer,
        question_type="抄写句子",
        answer_area=AnswerArea.TIANZIGE,
        score=3,
        type_code="T1",
    )
    assert _answer_area_hint(question) == f"田字格 ×{expected_boxes}"


def test_preview_hint_for_t2_t3_keeps_existing_counting_semantics() -> None:
    t2 = PaperQuestion(
        number=1,
        stem="读拼音，写词语。",
        answer="绿毯；草原",
        question_type="看拼音写词语",
        answer_area=AnswerArea.TIANZIGE,
        score=6,
        type_code="T2",
        answer_blanks=["绿毯", "草原"],
        pinyin_hints=["lǜ tǎn", "cǎo yuán"],
    )
    assert _answer_area_hint(t2) == "田字格 ×4", "T2 仍忽略分隔分号"

    t3 = PaperQuestion(
        number=2,
        stem="读拼音，写语段。",
        answer="琴弦；巍巍",
        question_type="读拼音写语段",
        answer_area=AnswerArea.TIANZIGE,
        score=6,
        type_code="T3",
    )
    assert _answer_area_hint(t3) == "田字格 ×4", "T3 仍忽略标点、只算字数"


# ---------------------------------------------------------------- 7. 真实 CLI 渲染


def test_cli_build_and_render_paper_exits_zero_without_degradation(
    tmp_path: Path,
) -> None:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    env["PYTHONUTF8"] = "1"
    paper_json = tmp_path / "final.json"
    paper_docx = tmp_path / "final.docx"

    build = subprocess.run(
        [
            sys.executable,
            "-m",
            "teacher_tiku.cli",
            "build-paper",
            "--grade",
            "6",
            "--volume",
            "1",
            "--exam",
            "final",
            "--academic-year",
            "2026-2027",
            "--seed",
            "42",
            "--out",
            str(paper_json),
        ],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    assert build.returncode == 0, (
        f"build-paper 失败（exit {build.returncode}）：{build.stderr.strip()}"
    )

    render = subprocess.run(
        [
            sys.executable,
            "-m",
            "teacher_tiku.cli",
            "render-paper",
            "--in",
            str(paper_json),
            "--out",
            str(paper_docx),
        ],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    assert render.returncode == 0, (
        f"render-paper 失败（exit {render.returncode}）：{render.stderr.strip()}"
    )
    combined = f"{render.stdout}\n{render.stderr}"
    for phrase in ("未支持", "不支持", "未实现", "降级"):
        assert phrase not in combined, f"渲染输出出现降级/未支持提示：{combined}"
    assert paper_docx.is_file() and paper_docx.stat().st_size > 0
