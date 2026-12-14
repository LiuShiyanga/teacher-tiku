"""第二轮铺量·第二单元（LSYE-22）的验收测试。

测试先于实现（constitution 原则 I）：本文件在 `data/questions/grade-6-vol-1/unit-2.yaml`
落地之前应当变红，数据写完后转绿。

覆盖 issue 里写死的验收口径：
- 35 道题、id 连续、逐类命中题型配额与难度配比；
- 本单元课文（灯光至少 2 题）与口语交际、语文园地全覆盖；
- `paper_types` 只写 [midterm, final]；
- 生成题可溯源（模型 + qbank-v1 + generated_at），不 approve；
- 整库 `validate` 0 错误，且没有重复题干。
"""

from __future__ import annotations

from collections import Counter

from teacher_tiku.data.repository import load_repository
from teacher_tiku.data.validator import validate_repository
from teacher_tiku.models.enums import Difficulty, PaperType, QuestionSource, ReviewStatus
from tests.test_helpers import REPO_ROOT

UNIT2_IDS = [f"g6v1u2-{number:03d}" for number in range(1, 36)]

TYPE_QUOTA = {
    "T2": 8,
    "T3": 2,
    "T4": 7,
    "T5": 5,
    "T6": 4,
    "T7": 3,
    "T8": 3,
    "T9": 1,
    "T10": 1,
    "T11": 1,
}

TEXT_LESSONS = {"七律·长征", "狼牙山五壮士", "开国大典", "灯光"}
ALL_LESSONS = TEXT_LESSONS | {"口语交际·演讲", "语文园地二"}

DIFFICULTY_QUOTA = {Difficulty.EASY: 9, Difficulty.MEDIUM: 17, Difficulty.HARD: 9}


def _unit2_questions(repo) -> list:
    """LSYE-22 铺的 35 道流水线题。

    LSYE-29 又往第二单元追加了 T13 阅读题（g6v1u2-036）与 T16 习作（g6v1u2-037），
    它们不占这 35 道题的配额，单独由 `test_reading_writing_expansion.py` 验收。
    """
    allowed = set(UNIT2_IDS)
    return [
        question for question in repo.questions() if question.id in allowed
    ]


class TestUnit2Expansion:
    def test_all_35_questions_are_in_the_bank_with_continuous_ids(self, repo):
        ids = sorted(question.id for question in _unit2_questions(repo))
        assert ids == UNIT2_IDS, f"id 不连续或有缺题：{ids}"

    def test_every_question_belongs_to_grade6_volume1_unit2(self, repo):
        questions = _unit2_questions(repo)
        assert questions, "第二单元还没有题"
        for question in questions:
            assert (question.grade, question.volume, question.unit) == (6, 1, 2)

    def test_type_quota_is_hit_exactly(self, repo):
        counts = Counter(question.type_code for question in _unit2_questions(repo))
        assert dict(counts) == TYPE_QUOTA

    def test_difficulty_ratio_matches_the_plan(self, repo):
        counts = Counter(question.difficulty for question in _unit2_questions(repo))
        assert dict(counts) == DIFFICULTY_QUOTA

    def test_text_lessons_are_covered_and_dengguang_has_enough(self, repo):
        questions = _unit2_questions(repo)
        assert {question.lesson for question in questions} == ALL_LESSONS
        assert TEXT_LESSONS <= {question.lesson for question in questions}
        assert len([q for q in questions if q.lesson == "灯光"]) >= 2

    def test_new_questions_are_midterm_and_final_approved_with_traceable_prompt_version(self, repo):
        for question in _unit2_questions(repo):
            assert question.paper_types == [PaperType.MIDTERM, PaperType.FINAL], (
                f"{question.id} 只该进期中、期末卷"
            )
            assert question.source is QuestionSource.GENERATED
            assert question.review_status is ReviewStatus.APPROVED, (
                f"{question.id} 已按 LSYE-30 的批复回写为 approved"
            )
            assert question.generated_by is not None, f"{question.id} 缺 generated_by"
            assert question.generated_by.prompt_version == "qbank-v1"
            assert question.generated_by.model.strip(), f"{question.id} 缺模型名"
            assert question.generated_at is not None, f"{question.id} 缺 generated_at"
            assert question.reviewed_by == "刘老师", f"{question.id} 缺审定人"
            assert question.reviewed_at is not None, f"{question.id} 缺审定时间"

    def test_t7_answers_are_verbatim_substrings_of_the_dictation_library(self, repo):
        texts = [text for text in repo.dictation.texts if text.unit == 2]
        assert texts, "第二单元没有固定默写文本"
        bodies = [text.body for text in texts]
        for question in _unit2_questions(repo):
            if question.type_code != "T7":
                continue
            assert any(question.answer in body for body in bodies), (
                f"{question.id} 的默写答案不是固定文本库的逐字子串：{question.answer!r}"
            )

    def test_bank_validates_with_zero_errors(self):
        report = validate_repository(load_repository(REPO_ROOT / "data"))
        assert [issue.message for issue in report.errors] == []

    def test_no_duplicate_stems(self):
        report = validate_repository(load_repository(REPO_ROOT / "data"))
        duplicates = [issue.message for issue in report.issues if issue.rule == "stem.duplicate"]
        assert duplicates == []
