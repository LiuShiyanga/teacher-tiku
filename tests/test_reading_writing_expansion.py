"""LSYE-29 的验收标准：期中卷的阅读（T13×2 篇 + T14×1 篇）与习作（T16×1 道）。

口径说明（对应 issue §一「先想清楚再写」）：

- **一篇阅读 = 1 个 `Material` + 1 个 `Question`**，四道小题的题干与答案写在同一个
  Question 的 `stem` / `answer` 里（`（1）`…`（4）`）。没有拆成 4 个独立 Question：
  `data/config/question-types.yaml` 与 ADR 0002 §4 把 T13/T14 的**单题**分值区间
  定为 8–12 / 12–18，3/4 分的小题会被 `validate` 判成 `score.range`；而本 issue
  明确要求不改文档正文，不能先把卷式规格 §4 改掉。组卷引擎又只按「题型 + 分值」取题、
  不认识 `material_id` 分组，拆开后会从两篇材料里随机抽 4 道小题。因此保留
  「1 题 = 1 篇」的粒度，配比仍是 T13 2×12 + T14 1×16 = 40 分。
- **T16 只入库题干 + 评分要点**，`answer` 里没有范文；作文格排版留 feature 003。

测试先于实现（constitution 原则 I）：本文件先红，`data/questions/grade-6-vol-1/`
的 unit-1/2/3 落盘后转绿。

LSYE-34（2026-12-14）产品主人批复这四道题后，断言按新状态钉成 approved +
`reviewed_by` / `reviewed_at`；「组卷仍缺题」那条随之改成「组卷 100 分齐了」。
"""

from __future__ import annotations

import unicodedata

import pytest

from teacher_tiku.assembly.paper import build_paper
from teacher_tiku.data.repository import load_repository
from teacher_tiku.data.validator import validate_repository
from teacher_tiku.models.enums import PaperType, QuestionSource, ReviewStatus
from teacher_tiku.review import csv_io
from teacher_tiku.review.service import export_drafts
from teacher_tiku.selection.selector import select
from tests.test_helpers import REPO_ROOT

# 新增的四道题：编号接在既有 35 题之后，不改动任何既有题。
T13_CAOYUAN = "g6v1u1-036"
T13_LANGYASHAN = "g6v1u2-036"
T16_ESSAY = "g6v1u2-037"
T14_MAO = "g6v1u3-036"

T13_SCORE = 12
T14_SCORE = 16
T16_SCORE = 30

READING_KNOWLEDGE_POINTS = {"read-extract", "read-infer", "word-meaning"}


def _question(repo, question_id: str):
    item = repo.by_id(question_id)
    assert item is not None, f"题库里缺 {question_id}"
    return item.question


def _assert_generated_approved(question) -> None:
    assert question.paper_types == [PaperType.MIDTERM, PaperType.FINAL], (
        f"{question.id} 的 paper_types 应为 [midterm, final]"
    )
    assert question.source is QuestionSource.GENERATED
    assert question.review_status is ReviewStatus.APPROVED
    assert question.generated_by is not None, f"{question.id} 缺 generated_by"
    assert question.generated_by.prompt_version == "qbank-v1"
    assert question.generated_by.model.strip(), f"{question.id} 缺模型名"
    assert question.generated_at is not None, f"{question.id} 缺 generated_at"
    assert question.reviewed_by == "刘老师", f"{question.id} 缺审定人"
    assert question.reviewed_at is not None, f"{question.id} 缺审定时间"


@pytest.mark.parametrize(
    ("material_id", "title", "source_keyword", "min_chars", "max_chars"),
    [
        ("m-g6v1u1-001", "草原", "统编版六年级上册第一单元", 1, 400),
        ("m-g6v1u2-001", "狼牙山五壮士", "统编版六年级上册第二单元", 1, 400),
        ("m-g6v1u3-001", "猫", "公有领域", 400, 600),
    ],
)
def test_materials_are_registered_with_source_notes(
    repo, material_id, title, source_keyword, min_chars, max_chars
):
    material = repo.materials.get(material_id)
    assert material is not None, f"materials 里缺 {material_id}"
    assert title in (material.title or "")
    assert source_keyword in (material.source_note or ""), (
        f"{material_id} 的 source_note 必须写清出处/版权依据，实际：{material.source_note!r}"
    )
    assert min_chars <= len(material.body) <= max_chars, (
        f"{material_id} 正文 {len(material.body)} 字，超出 {min_chars}–{max_chars} 字口径"
    )
    assert unicodedata.is_normalized("NFC", material.body), f"{material_id} 正文不是 NFC"


@pytest.mark.parametrize(
    ("question_id", "lesson"),
    [(T13_CAOYUAN, "草原"), (T13_LANGYASHAN, "狼牙山五壮士")],
)
def test_t13_is_one_passage_question_with_four_sub_questions(repo, question_id, lesson):
    question = _question(repo, question_id)
    assert question.type_code == "T13"
    assert question.lesson == lesson
    assert question.score == T13_SCORE
    assert question.material_id in repo.materials
    _assert_generated_approved(question)
    for marker in ("（1）", "（2）", "（3）", "（4）"):
        assert marker in question.stem, f"{question_id} 的题干缺小题 {marker}"
        assert marker in question.answer, f"{question_id} 的答案缺小题 {marker}"
    assert "各3分" in question.explanation, (
        f"{question_id} 的解析要写明四道小题各 3 分（共 12 分）"
    )
    assert {"read-extract", "read-infer"} <= set(question.knowledge_points)
    assert set(question.knowledge_points) <= READING_KNOWLEDGE_POINTS


def test_t14_uses_a_public_domain_external_essay(repo):
    question = _question(repo, T14_MAO)
    assert question.type_code == "T14"
    assert question.score == T14_SCORE
    assert question.material_id == "m-g6v1u3-001"
    _assert_generated_approved(question)

    material = repo.materials[question.material_id]
    note = material.source_note or ""
    assert "老舍" in note, "source_note 要写作者"
    assert "1966" in note and "公有领域" in note, "source_note 要写版权状态判断依据"
    assert "https://zh.wikisource.org" in note, "source_note 要写来源 URL"
    assert 400 <= len(material.body) <= 600

    for marker in ("（1）", "（2）", "（3）", "（4）"):
        assert marker in question.stem
        assert marker in question.answer
    assert "各4分" in question.explanation, "解析要写明四道小题各 4 分（共 16 分）"
    assert {"read-extract", "read-infer"} <= set(question.knowledge_points)
    assert set(question.knowledge_points) <= READING_KNOWLEDGE_POINTS


def test_t16_is_an_essay_prompt_with_scoring_points_not_a_sample_essay(repo):
    question = _question(repo, T16_ESSAY)
    assert question.type_code == "T16"
    assert question.score == T16_SCORE
    assert question.lesson == "习作·多彩的活动"
    assert question.material_id is None
    _assert_generated_approved(question)
    assert "题目" in question.stem
    assert "不少于450字" in question.stem
    for keyword in ("评分要点", "内容", "结构", "语言", "书写"):
        assert keyword in question.answer, f"评分要点缺「{keyword}」"
    assert len(question.answer) <= 800, "习作答案只存评分要点与参考思路，不存整篇范文"
    assert "范文" not in question.answer
    assert question.knowledge_points == ["writing-narrative"]


def test_reading_profile_keeps_passage_level_scores(repo):
    """配比不改成 3/4 分的小题：T13 2 篇×12 分 + T14 1 篇×16 分 = 40 分。"""
    profile = repo.paper_profiles.find(6, 1, "midterm")
    assert profile is not None
    reading = next(section for section in profile.sections if section.key == "reading")
    slots = {(item.type_code, item.score): item.count for item in reading.items}
    assert slots == {("T13", 12.0): 2, ("T14", 16.0): 1}
    assert reading.subtotal == 40
    assert profile.section_total == 100


@pytest.mark.parametrize(
    ("unit", "type_code", "score"),
    [
        (1, "T13", T13_SCORE),
        (2, "T13", T13_SCORE),
        (2, "T16", T16_SCORE),
        (3, "T14", T14_SCORE),
    ],
)
def test_selection_sees_the_new_questions_in_midterm_scope(repo, unit, type_code, score):
    result = select(repo, grade=6, volume=1, paper_type="midterm", unit=unit)
    hits = [question for question in result.questions if question.type_code == type_code]
    assert [question for question in hits if question.score == score], (
        f"第 {unit} 单元找不到分值 {score} 的 {type_code} 题"
    )


def test_build_paper_is_complete_after_approval(repo):
    """四道题 approve 后期中卷 100 分齐了：阅读 T13×2 + T14、表达 T16 都不再缺题。"""
    paper = build_paper(
        repo,
        grade=6,
        volume=1,
        exam="midterm",
        units=[1, 2, 3, 4],
        academic_year="2025-2026",
    )
    assert paper.total_score == 100
    by_title = {section.title: section for section in paper.sections}
    assert set(by_title) == {"积累与运用", "阅读", "表达"}

    reading = by_title["阅读"]
    assert [question.source_id for question in reading.questions] == [
        T13_CAOYUAN,
        T13_LANGYASHAN,
        T14_MAO,
    ]
    assert sum(question.score for question in reading.questions) == 40

    expression = by_title["表达"]
    assert [question.source_id for question in expression.questions] == [T16_ESSAY]
    assert sum(question.score for question in expression.questions) == T16_SCORE


def test_new_data_adds_no_validation_errors_or_warnings():
    report = validate_repository(load_repository(REPO_ROOT / "data"))
    assert [issue.message for issue in report.errors] == []
    assert [issue.message for issue in report.warnings] == []


def test_review_export_carries_the_new_reading_and_essay_rows(repo, tmp_path):
    # LSYE-34 之后这四道题已是 approved，默认导出不再有待审行，用 include_approved 取全量。
    rows: list[dict[str, str]] = []
    for unit in (1, 2, 3):
        out = tmp_path / f"review-unit{unit}.csv"
        outcome = export_drafts(repo, out, unit=unit, include_approved=True)
        assert outcome.count > 0, f"第 {unit} 单元没有导出任何题"
        rows.extend(csv_io.read_csv(out))

    by_id = {row["id"]: row for row in rows}
    for question_id in (T13_CAOYUAN, T13_LANGYASHAN, T14_MAO, T16_ESSAY):
        assert question_id in by_id, f"待审 CSV 里缺新增题 {question_id}"
    assert "课内阅读" in by_id[T13_CAOYUAN]["题型"]
    assert "课外阅读" in by_id[T14_MAO]["题型"]
    assert "习作" in by_id[T16_ESSAY]["题型"]
