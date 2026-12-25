"""LSYE-29 的验收标准：期中卷的阅读（T13×2 篇 + T14×1 篇）与习作（T16×1 道）。

LSYE-36 调整口径（产品主人 2026-12-14 反馈第 3 条）：**一道小题一个 Question**。
一篇材料下原先把四问写进一个 Question 的 `stem`/`answer`，卷面上四条小题连着排，
学生没有地方写。现在每问独立成题（同一 `material_id`），各自带题干/答案/解析与
自己的作答区；T13 每问 3 分（每篇 12 分）、T14 每问 4 分（每篇 16 分），阅读仍 40 分。
渲染层**不**按「（1）（2）」切题干——拆分发生在题库数据里（单一事实来源）。

T16 只入库题干 + 评分要点，`answer` 里没有范文。

测试先于实现（constitution 原则 I）：本文件先红，数据与组卷落盘后转绿。

LSYE-34（2026-12-14）产品主人批复这四道题后，断言按新状态钉成 approved +
`reviewed_by` / `reviewed_at`；LSYE-36 再把阅读题拆成 4+4+4 道独立小题。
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

# 拆分后的 12 道阅读小题：两篇课内 × 4 问 + 一篇课外 × 4 问。
T13_IDS = (
    "g6v1u1-036",
    "g6v1u1-037",
    "g6v1u1-038",
    "g6v1u1-039",
    "g6v1u2-036",
    "g6v1u2-038",
    "g6v1u2-039",
    "g6v1u2-040",
)
T14_IDS = ("g6v1u3-036", "g6v1u3-037", "g6v1u3-038", "g6v1u3-039")
T16_ESSAY = "g6v1u2-037"

T13_SCORE = 3
T14_SCORE = 4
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


READING_STEMS = {
    "g6v1u1-036": "作者初到草原时看到了哪些景物？请至少写出三种。",
    "g6v1u1-037": "用一句话概括节选的主要内容。",
    "g6v1u1-038": "「一碧千里，而并不茫茫」中的「茫茫」是什么意思？这句话写出了草原怎样的特点？",
    "g6v1u1-039": "结尾写「连骏马和大牛都有时候静立不动，好像回味着草原的无限乐趣」，这样写表达了作者怎样的心情？",
    "g6v1u2-036": "五位壮士完成任务后，脸上为什么「露出了胜利的喜悦」？",
    "g6v1u2-038": "用简洁的语言概括节选的主要内容。",
    "g6v1u2-039": "「屹立」一词在文中是什么意思？它表现了五位壮士怎样的形象？",
    "g6v1u2-040": "结尾说「这声音惊天动地，气壮山河」，表达了作者怎样的情感？",
    "g6v1u3-036": "第一自然段写了猫的哪些性格特点？请各举一个例子说明。",
    "g6v1u3-037": "用简洁的语言概括第二自然段的主要内容。",
    "g6v1u3-038": "「小梅花」在文中指什么？作者为什么把它叫作「小梅花」？",
    "g6v1u3-039": "「它若是不高兴啊……连半个小梅花也不肯印在稿纸上」这句话，你体会到作者对猫怎样的感情？",
}


def test_reading_stems_drop_the_repeated_material_prefix(repo):
    """LSYE-46：材料正文和标题已经在卷面上印过一次，12 道小题不再重复「阅读《…》节选，」。"""
    assert set(READING_STEMS) == {*T13_IDS, *T14_IDS}
    for question_id, expected_stem in READING_STEMS.items():
        question = _question(repo, question_id)
        assert question.stem == expected_stem, question_id
        assert not question.stem.startswith("阅读《"), question_id
        assert "节选，完成练习" not in question.stem, question_id
        assert "（1）" not in question.stem, question_id
        # 只改题干：其余字段与 approved 状态保持不动。
        _assert_generated_approved(question)
        assert question.material_id in repo.materials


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


def test_t13_is_split_into_four_questions_per_passage(repo):
    for question_id in T13_IDS:
        question = _question(repo, question_id)
        assert question.type_code == "T13"
        assert question.score == T13_SCORE, f"{question_id} 每道小题 {T13_SCORE} 分"
        assert question.material_id in repo.materials
        _assert_generated_approved(question)
        # 拆开后每一道都是独立小题：题干里不再有（1）（2）…，否则渲染层又要猜着切。
        for marker in ("（1）", "（2）", "（3）", "（4）"):
            assert marker not in question.stem, f"{question_id} 的题干还带着 {marker}"
            assert marker not in question.answer, f"{question_id} 的答案还带着 {marker}"
        assert question.answer.strip(), f"{question_id} 缺答案"
        assert question.explanation.strip(), f"{question_id} 缺解析"
        assert {"read-extract", "read-infer"} <= set(question.knowledge_points)
        assert set(question.knowledge_points) <= READING_KNOWLEDGE_POINTS

    by_material = {material: 0 for material in ("m-g6v1u1-001", "m-g6v1u2-001")}
    for question_id in T13_IDS:
        by_material[_question(repo, question_id).material_id] += 1
    assert set(by_material.values()) == {4}, f"每篇课内阅读应 4 道小题：{by_material}"


def test_t14_is_split_into_four_questions_with_public_domain_material(repo):
    for question_id in T14_IDS:
        question = _question(repo, question_id)
        assert question.type_code == "T14"
        assert question.score == T14_SCORE, f"{question_id} 每道小题 {T14_SCORE} 分"
        assert question.material_id == "m-g6v1u3-001"
        _assert_generated_approved(question)
        for marker in ("（1）", "（2）", "（3）", "（4）"):
            assert marker not in question.stem
        assert question.answer.strip() and question.explanation.strip()
        assert {"read-extract", "read-infer"} <= set(question.knowledge_points)
        assert set(question.knowledge_points) <= READING_KNOWLEDGE_POINTS

    material = repo.materials["m-g6v1u3-001"]
    note = material.source_note or ""
    assert "老舍" in note, "source_note 要写作者"
    assert "1966" in note and "公有领域" in note, "source_note 要写版权状态判断依据"
    assert "https://zh.wikisource.org" in note, "source_note 要写来源 URL"
    assert 400 <= len(material.body) <= 600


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


def test_reading_profile_is_additively_equivalent(repo):
    """阅读拆成 3/4 分小题后，配比按「题量 × 单题分」仍等于 40 分。"""
    profile = repo.paper_profiles.find(6, 1, "midterm")
    assert profile is not None
    reading = next(section for section in profile.sections if section.key == "reading")
    slots = {(item.type_code, item.score): item.count for item in reading.items}
    assert slots == {("T13", 3.0): 8, ("T14", 4.0): 4}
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
    """期中卷 100 分齐了：阅读 8 道课内小题 + 4 道课外小题、表达 T16 都不缺题。"""
    paper = build_paper(
        repo,
        grade=6,
        volume=1,
        exam="midterm",
        units=[1, 2, 3, 4],
        academic_year="2025-2026",
        seed=42,
    )
    assert paper.total_score == 100
    by_title = {section.title: section for section in paper.sections}
    assert set(by_title) == {"积累与运用", "阅读", "表达"}

    reading = by_title["阅读"]
    assert len(reading.questions) == 12, "阅读应为 8 道课内 + 4 道课外小题"
    assert {question.source_id for question in reading.questions} == {
        *T13_IDS,
        *T14_IDS,
    }
    assert sum(question.score for question in reading.questions) == 40

    expression = by_title["表达"]
    assert [question.source_id for question in expression.questions] == [T16_ESSAY]
    assert sum(question.score for question in expression.questions) == T16_SCORE


def test_new_data_adds_no_validation_errors_or_warnings():
    report = validate_repository(load_repository(REPO_ROOT / "data"))
    assert [issue.message for issue in report.errors] == []
    assert [issue.message for issue in report.warnings] == []


def test_review_export_carries_the_new_reading_and_essay_rows(repo, tmp_path):
    rows: list[dict[str, str]] = []
    for unit in (1, 2, 3):
        out = tmp_path / f"review-unit{unit}.csv"
        outcome = export_drafts(
            repo, out, grade=6, volume=1, unit=unit, include_approved=True
        )
        assert outcome.count > 0, f"第 {unit} 单元没有导出任何题"
        rows.extend(csv_io.read_csv(out))

    by_id = {row["id"]: row for row in rows}
    for question_id in (*T13_IDS, *T14_IDS, T16_ESSAY):
        assert question_id in by_id, f"待审 CSV 里缺新增题 {question_id}"
    assert "课内阅读" in by_id["g6v1u1-036"]["题型"]
    assert "课外阅读" in by_id["g6v1u3-036"]["题型"]
    assert "习作" in by_id[T16_ESSAY]["题型"]
