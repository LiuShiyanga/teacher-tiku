"""LSYE-36：期中卷第二版的 6 项验收（A–F）。

先写失败测试再实现（constitution 原则 I）：本文件在实现前应全红，不删断言、不放宽。

- A：T2「看拼音，写词语」的每个空在卷面上有「拼音 + 对应田字格」一一对齐；
- B：题干不得出现本题答案词（`stem.answer_leak`），全库 T2/T3 扫描 0 命中；
- C：T4/T5 题干必须有作答括号 `（　　）`（`stem.missing_bracket`）；
- D：阅读题拆成「一小题一作答区」，配比按加法等价改写；
- E：作文格 ≥450 格（20 列 × 25 行 = 500），整块不被分页切断；
- F：阅读/简答作答区 2–3 行横线。

结构断言只读 `.docx` 的 XML；视觉与打印仍由产品主人人工验收。
"""

from __future__ import annotations

import zipfile
from pathlib import Path

from teacher_tiku.assembly.paper import build_paper
from teacher_tiku.data.repository import load_repository
from teacher_tiku.data.validator import validate_repository
from teacher_tiku.models.enums import PaperType, ReviewStatus
from teacher_tiku.models.paper import (
    AnswerArea,
    Paper,
    PaperSection,
    Question,
)
from teacher_tiku.render.docx import render_paper
from tests.test_helpers import DATA_SRC, mutate
from tests.tianzi_helpers import (
    W,
    cell_borders,
    pinyin_entries,
    row_cells_with_cols,
    tianzi_tables,
)

# 本轮拆分的阅读题：每篇材料 4 道独立小题（原「1 题 = 1 篇」拆开）。
T13_IDS = {
    "g6v1u1": ("g6v1u1-036", "g6v1u1-037", "g6v1u1-038", "g6v1u1-039"),
    "g6v1u2": ("g6v1u2-036", "g6v1u2-038", "g6v1u2-039", "g6v1u2-040"),
}
T14_IDS = ("g6v1u3-036", "g6v1u3-037", "g6v1u3-038", "g6v1u3-039")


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


def _cell_texts(row) -> list[str]:
    return [
        "".join(node.text or "" for node in cell.iter(f"{W}t")).strip()
        for cell in row.findall(f"{W}tc")
    ]


def _t2_blocks(root) -> list:
    """T2 拼音块：LSYE-39 起的单层 3 行表（第 0 行拼音、第 1–2 行田字格）。"""
    return tianzi_tables(root)


def _body_blocks(root) -> list:
    body = root.find(f"{W}body")
    return list(body) if body is not None else []


def _following_table(blocks: list, paragraph) -> object:
    index = blocks.index(paragraph)
    for block in blocks[index + 1 :]:
        if block.tag == f"{W}tbl":
            return block
        if block.tag == f"{W}p" and "".join(
            node.text or "" for node in block.iter(f"{W}t")
        ).strip():
            break
    raise AssertionError("题干之后没有作答区表格")


# ---------------------------------------------------------------- A 拼音田字格


def test_t2_questions_enter_the_paper_with_pinyin_and_blanks(repo):
    paper = _midterm(repo)
    t2 = next(question for question in paper.questions() if question.type_code == "T2")
    bank = repo.by_id(t2.source_id).question
    assert t2.pinyin_hints == bank.pinyin_hints, "组卷时 T2 的拼音提示必须带进 Paper"
    assert t2.answer_blanks == bank.answer_blanks


def test_t2_each_blank_has_pinyin_above_its_own_tianzige(repo, tmp_path: Path):
    paper = _midterm(repo)
    t2 = next(question for question in paper.questions() if question.type_code == "T2")
    root = _root(render_paper(paper, tmp_path / "midterm.docx"))

    blocks = _t2_blocks(root)
    pairs: list[tuple[str, int]] = []
    for table in blocks:
        rows = table.findall(f"{W}tr")
        row1 = {col: cell for cell, col, _span in row_cells_with_cols(rows[1])}
        row2 = {col: cell for cell, col, _span in row_cells_with_cols(rows[2])}
        for text, start_col, span in pinyin_entries(table):
            assert span == 2, f"拼音格应合并两列以对齐 2 列田字格：{text!r}"
            # 正下方 2 × 2 四个小格四边都显式写出，才构成一个完整田字格。
            complete = all(
                all(
                    cell_borders(row_map[start_col + dc])[side]
                    for side in ("top", "left", "bottom", "right")
                )
                for row_map in (row1, row2)
                for dc in (0, 1)
            )
            pairs.append((text, 1 if complete else 0))

    # LSYE-37：一个音节一列、一列一个田字格（逐字对齐），不再是「整词拼音跨几个格」。
    expected = [syllable for hint in t2.pinyin_hints for syllable in hint.split()]
    assert [text for text, _ in pairs] == expected, "每个音节的顺序与内容必须逐字一致"
    assert all(grids == 1 for _, grids in pairs), "每个拼音格正下方必须正好一个田字格"
    assert len(pairs) == sum(len(word) for word in t2.answer_blanks), (
        "每个字一个田字格，格数必须等于答案字数"
    )


def test_all_bank_t2_questions_render_every_blank(repo, tmp_path: Path):
    """六上 1–4 单元 32 道 T2 一起排：每个空都能找到拼音 + 对应田字格（A 的验收口径）。"""
    t2s = [
        question
        for question in repo.questions()
        if (question.grade, question.volume) == (6, 1)
        and question.type_code == "T2"
        and question.unit in (1, 2, 3, 4)
        and question.review_status is ReviewStatus.APPROVED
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
        sections=[PaperSection(number="一", title="看拼音，写词语", questions=questions)],
    )
    root = _root(render_paper(paper, tmp_path / "t2.docx"))

    blocks = _t2_blocks(root)
    pinyin = [
        text
        for table in blocks
        for text, _start_col, _span in pinyin_entries(table)
    ]
    expected = [
        syllable
        for question in t2s
        for hint in question.pinyin_hints
        for syllable in hint.split()
    ]
    assert pinyin == expected
    assert sum(len(pinyin_entries(table)) for table in blocks) == sum(
        len(word) for question in t2s for word in question.answer_blanks
    )


# ---------------------------------------------------------------- B 题干泄答案


def test_units_1_to_4_have_no_answer_words_in_t2_t3_stems(repo):
    hits = []
    for question in repo.questions():
        if question.unit > 4 or question.type_code not in {"T2", "T3"}:
            continue
        for word in question.answer_blanks:
            if len(word) >= 2 and word in question.stem:
                hits.append((question.id, word))
    assert hits == [], f"题干里出现了答案词：{hits}"


def test_validate_flags_answer_leak_for_generated_question(data_copy: Path):
    unit1 = data_copy / "questions" / "grade-6-vol-1" / "unit-1.yaml"
    mutate(unit1, "review_status: approved", "review_status: draft")
    mutate(
        unit1,
        "看拼音，写词语。（共 6 个，词语出自《草原》）",
        "看拼音，写词语。（共 6 个，注意「绿毯」的写法）",
    )
    report = validate_repository(load_repository(data_copy))
    rules = {issue.rule for issue in report.errors}
    assert "stem.answer_leak" in rules, [issue.message for issue in report.errors]


# ---------------------------------------------------------------- C 作答括号


def test_all_t4_t5_stems_have_answer_brackets(repo):
    missing = [
        question.id
        for question in repo.questions()
        if question.type_code in {"T4", "T5"} and "（　　）" not in question.stem
    ]
    assert missing == [], f"这些选择/读音题的题干缺「（　　）」：{missing}"


def test_validate_flags_missing_bracket(data_copy: Path):
    unit4 = data_copy / "questions" / "grade-6-vol-1" / "unit-4.yaml"
    mutate(
        unit4,
        "这句话主要表现了老汉的什么特点？（　　）",
        "这句话主要表现了老汉的什么特点？",
    )
    report = validate_repository(load_repository(data_copy))
    rules = {issue.rule for issue in report.errors}
    assert "stem.missing_bracket" in rules, [issue.message for issue in report.errors]


# ---------------------------------------------------------------- D 阅读拆分


def test_reading_questions_are_split_into_four_independent_questions(repo):
    for unit_prefix, ids in T13_IDS.items():
        questions = [repo.by_id(question_id).question for question_id in ids]
        assert {question.material_id for question in questions} == {
            f"m-{unit_prefix}-001"
        }, f"{ids} 必须共用同一篇材料"
        for question in questions:
            assert question.type_code == "T13"
            assert question.score == 3, f"{question.id} 每道小题 3 分"
            assert question.review_status is ReviewStatus.APPROVED
            # 拆开后每题自己一个题干：不再带（1）（2）…前缀，也不能一个 Question 装四问。
            assert "（1）" not in question.stem and "（2）" not in question.stem
            assert question.answer and question.explanation

    t14 = [repo.by_id(question_id).question for question_id in T14_IDS]
    assert {question.material_id for question in t14} == {"m-g6v1u3-001"}
    for question in t14:
        assert question.type_code == "T14"
        assert question.score == 4, f"{question.id} 每道小题 4 分"
        assert question.review_status is ReviewStatus.APPROVED
        assert "（1）" not in question.stem


def test_profile_reading_is_additively_equivalent():
    from teacher_tiku.models.paper_profile import PaperProfileTable
    import yaml

    table = PaperProfileTable.model_validate(
        yaml.safe_load(
            (DATA_SRC / "config" / "paper-profiles.yaml").read_text(encoding="utf-8")
        )
    )
    for volume in (1, 2):
        midterm = table.find(6, volume, "midterm")
        assert midterm is not None
        reading = next(section for section in midterm.sections if section.key == "reading")
        slots = {(item.type_code, item.score): item.count for item in reading.items}
        assert slots == {("T13", 3.0): 8, ("T14", 4.0): 4}
        assert reading.subtotal == 40

    # 六上保持 40 分阅读（12+16+6+6）；六下期末按 LSYE-64 三份六下样卷校准：
    # 三份均无整本书阅读 T15（0/3），阅读总额 32–37 均值 34，去掉 T15 后正好 34。
    final_readings: dict[int, tuple[dict[tuple[str, float], int], float]] = {}
    for volume in (1, 2):
        final = table.find(6, volume, "final")
        assert final is not None
        reading = next(section for section in final.sections if section.key == "reading")
        final_readings[volume] = (
            {(item.type_code, item.score): item.count for item in reading.items},
            reading.subtotal,
        )
    assert final_readings[1] == (
        {
            ("T12", 6.0): 1,
            ("T13", 3.0): 4,
            ("T14", 4.0): 4,
            ("T15", 6.0): 1,
        },
        40,
    )
    assert final_readings[2] == (
        {
            ("T12", 6.0): 1,
            ("T13", 3.0): 4,
            ("T14", 4.0): 4,
        },
        34,
    )


def test_midterm_reading_has_eight_subquestions_and_three_materials(repo, tmp_path: Path):
    paper = _midterm(repo)
    reading = next(section for section in paper.sections if section.title == "阅读")
    assert len(reading.questions) == 12, "阅读应为 8 道课内 + 4 道课外"
    assert sum(question.score for question in reading.questions) == 40
    assert len(reading.materials) == 3
    for material in reading.materials:
        owners = [
            question
            for question in reading.questions
            if question.material_id == material.id
        ]
        assert len(owners) == 4, f"{material.id} 应有 4 道独立小题，实测 {len(owners)}"
        # 同一材料的小题必须连续排在一起，否则材料正文会插在别篇的小题中间。
        positions = [reading.questions.index(question) for question in owners]
        assert positions == list(range(positions[0], positions[0] + 4))

    root = _root(render_paper(paper, tmp_path / "reading.docx"))
    texts = [
        "".join(node.text or "" for node in paragraph.iter(f"{W}t"))
        for paragraph in root.iter(f"{W}p")
    ]
    for material in reading.materials:
        # 材料正文按自然段逐段印出（LSYE-72：《猫（节选）》含 3 个自然段）：
        # 每个自然段必须原样出现一次，不能合并、不能漏段或重复。
        paragraphs = material.body.splitlines()
        assert paragraphs, f"{material.id} 材料正文为空"
        for paragraph in paragraphs:
            assert sum(text.count(paragraph) for text in texts) == 1, (
                f"材料 {material.id} 的自然段应原样出现一次：{paragraph[:20]}"
            )

    # 每道阅读小题自己的作答区：2–3 行横线（F）。
    blocks = _body_blocks(root)
    for question in reading.questions:
        paragraph = next(
            block
            for block in blocks
            if block.tag == f"{W}p"
            and "".join(node.text or "" for node in block.iter(f"{W}t")).strip().startswith(
                f"{question.number}. "
            )
        )
        area = _following_table(blocks, paragraph)
        rows = area.findall(f"{W}tr")
        assert 2 <= len(rows) <= 3, f"第 {question.number} 题作答区应 2–3 行，实测 {len(rows)}"
        for row in rows:
            height = row.find(f"{W}trPr/{W}trHeight")
            assert height is not None and height.get(f"{W}hRule") == "atLeast"
            assert abs(int(height.get(f"{W}val", "0")) - 510) <= 2


# ---------------------------------------------------------------- E 作文格


def test_essay_grid_has_at_least_450_cells(repo, tmp_path: Path):
    paper = _midterm(repo)
    essay = next(question for question in paper.questions() if question.type_code == "T16")
    assert essay.answer_area is AnswerArea.ESSAY_GRID

    root = _root(render_paper(paper, tmp_path / "essay.docx"))
    grids = [
        table
        for table in root.iter(f"{W}tbl")
        if len(table.findall(f"{W}tr")) >= 20
        and all(len(row.findall(f"{W}tc")) == 20 for row in table.findall(f"{W}tr"))
    ]
    assert len(grids) == 1, "全卷应只有一张作文格"
    grid = grids[0]
    rows = grid.findall(f"{W}tr")
    assert len(rows) * 20 >= 450, f"作文格只有 {len(rows) * 20} 格，写不下 450 字"
    assert all(row.find(f"{W}trPr/{W}cantSplit") is not None for row in rows)
    # 与题干同页：题干 keepNext。
    prompt = next(
        paragraph
        for paragraph in root.iter(f"{W}p")
        if "".join(node.text or "" for node in paragraph.iter(f"{W}t")).strip().startswith(
            f"{essay.number}. "
        )
    )
    assert prompt.find(f"{W}pPr/{W}keepNext") is not None


# ---------------------------------------------------------------- 汇总


def test_full_bank_validates_with_zero_issues():
    report = validate_repository(load_repository(DATA_SRC))
    assert [issue.message for issue in report.errors] == []
    assert [issue.message for issue in report.warnings] == []
