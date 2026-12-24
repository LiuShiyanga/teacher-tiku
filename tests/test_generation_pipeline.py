"""铺量流水线的两道护栏（LSYE-17）：

1. **幂等追加**：重复执行生成流程不得把同一道题插两遍（按 id 存在即跳过）。
2. **验收数据**：第七单元这一轮铺的 35 道题必须逐类命中配额、覆盖 5 篇课文、
   带得回提示词版本——这些是 issue 里写死的验收标准，落成测试才不是靠肉眼。

测试先于实现（constitution 原则 I）：本文件与 `test_validation.py` 里的
`stem.duplicate` 用例先红，`data/writer.py` / `data/validator.py` 跟上后转绿。
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from teacher_tiku.data.repository import load_repository
from teacher_tiku.data.validator import validate_repository
from teacher_tiku.data.writer import AppendOutcome, append_question_blocks
from teacher_tiku.models.enums import Difficulty, PaperType, QuestionSource, ReviewStatus
from tests.test_helpers import REPO_ROOT, unit7_file

UNIT7_IDS = [f"g6v1u7-{number:03d}" for number in range(22, 57)]

TYPE_QUOTA = {
    "T2": 8,
    "T3": 2,
    "T4": 6,
    "T5": 5,
    "T6": 4,
    "T7": 4,
    "T8": 3,
    "T9": 1,
    "T10": 1,
    "T11": 1,
}

LESSONS = {"文言文二则", "月光曲", "京剧趣谈", "口语交际·聊聊书法", "语文园地七"}

DIFFICULTY_QUOTA = {Difficulty.EASY: 9, Difficulty.MEDIUM: 17, Difficulty.HARD: 9}


def _synthetic_block(question_id: str) -> str:
    return f"""  - id: {question_id}
    grade: 6
    volume: 1
    unit: 7
    lesson: 京剧趣谈
    paper_types: [final]
    type_code: T6
    knowledge_points: [word-meaning]
    stem: 选词填空：京剧的念白讲究（　　），每个字都让人听得清清楚楚。
    answer: 字正腔圆
    explanation: 考查词语在语境中的搭配：念白清楚、腔调圆润。
    difficulty: medium
    score: 2
    source: generated
    review_status: draft
    generated_by:
      model: deepseek-flash
      prompt_version: qbank-v1
    generated_at: 2026-12-11T15:30:00
    created_at: 2026-12-11"""


def _all_question_ids(data_root: Path) -> list[str]:
    return [question.id for question in load_repository(data_root).questions()]


class TestAppendIsIdempotent:
    def test_second_run_adds_nothing_and_leaves_the_file_byte_identical(self, data_copy):
        path = unit7_file(data_copy)
        blocks = [_synthetic_block("g6v1u7-090"), _synthetic_block("g6v1u7-091")]

        first = append_question_blocks(path, blocks)
        assert isinstance(first, AppendOutcome)
        assert first.added == ["g6v1u7-090", "g6v1u7-091"]
        assert first.skipped == []
        after_first = path.read_bytes()

        second = append_question_blocks(path, blocks)
        assert second.added == []
        assert second.skipped == ["g6v1u7-090", "g6v1u7-091"]
        assert path.read_bytes() == after_first, "第二次追加不该改动文件（幂等）"

        ids = _all_question_ids(data_copy)
        assert ids.count("g6v1u7-090") == 1
        assert ids.count("g6v1u7-091") == 1
        assert len(ids) == len(set(ids))

    def test_existing_id_is_skipped_without_touching_the_rest(self, data_copy):
        path = unit7_file(data_copy)
        before = path.read_bytes()

        outcome = append_question_blocks(path, [_synthetic_block("g6v1u7-001")])

        assert outcome.added == []
        assert outcome.skipped == ["g6v1u7-001"]
        assert path.read_bytes() == before

    def test_append_keeps_existing_content_verbatim(self, data_copy):
        path = unit7_file(data_copy)
        original = path.read_text(encoding="utf-8")

        append_question_blocks(path, [_synthetic_block("g6v1u7-092")])

        appended = path.read_text(encoding="utf-8")
        assert appended.startswith(original.rstrip("\n"))
        assert appended.index("g6v1u7-092") > appended.index("g6v1u7-021")

    def test_block_without_an_id_is_rejected(self, data_copy):
        path = unit7_file(data_copy)
        before = path.read_bytes()

        with pytest.raises(ValueError, match="id"):
            append_question_blocks(path, ["    stem: 没有 id 的块"])

        assert path.read_bytes() == before


class TestUnit7Expansion:
    """LSYE-17 的验收标准：35 题、配额命中、5 篇课文全覆盖、难度配比。"""

    def test_all_35_new_questions_are_in_the_bank(self, repo):
        ids = {question.id for question in repo.questions()}
        missing = [question_id for question_id in UNIT7_IDS if question_id not in ids]
        assert missing == [], f"缺题：{missing}"

    def test_type_quota_is_hit_exactly(self, repo):
        counts = Counter(
            question.type_code for question in repo.questions() if question.id in UNIT7_IDS
        )
        assert dict(counts) == TYPE_QUOTA

    def test_choice_answer_letters_are_spread_out(self, repo):
        """答案字母要分散：A/B/C/D 都出现，且任一字母不超过 4 道（11 道按 3/3/3/2）。"""
        answers = [
            question.answer.strip()
            for question in repo.questions()
            if (question.grade, question.volume, question.unit) == (6, 1, 7)
            and question.type_code in {"T4", "T5"}
            and question.review_status is ReviewStatus.DRAFT
        ]
        counts = Counter(answers)
        assert len(answers) == 11, f"第七单元待审选择题应有 11 道，实际 {len(answers)} 道"
        assert set(counts) == {"A", "B", "C", "D"}, f"答案字母分布不均：{dict(counts)}"
        assert max(counts.values()) <= 4, f"同一选项字母过多：{dict(counts)}"
        assert max(counts.values()) - min(counts.values()) <= 1, (
            f"答案字母最大最小差应 ≤ 1：{dict(counts)}"
        )

    def test_approved_choice_answer_letters_are_spread_evenly(self, repo):
        """已审选择题答案字母要均匀：8 道按 A2/B2/C2/D2（LSYE-58）。"""
        answers = [
            question.answer.strip()
            for question in repo.questions()
            if (question.grade, question.volume, question.unit) == (6, 1, 7)
            and question.options
            and question.answer.strip() in {"A", "B", "C", "D"}
            and question.review_status is ReviewStatus.APPROVED
        ]
        counts = Counter(answers)
        distribution = {letter: counts.get(letter, 0) for letter in "ABCD"}
        assert len(answers) == 8, f"第七单元已审选择题应有 8 道，实际 {len(answers)} 道"
        assert distribution == {"A": 2, "B": 2, "C": 2, "D": 2}, (
            f"答案字母应各 2 道：{distribution}"
        )

    def test_all_five_lessons_are_covered_and_wenyan_has_enough(self, repo):
        questions = [question for question in repo.questions() if question.id in UNIT7_IDS]
        assert {question.lesson for question in questions} == LESSONS
        assert len([q for q in questions if q.lesson == "文言文二则"]) >= 8

    def test_difficulty_ratio_matches_the_plan(self, repo):
        counts = Counter(
            question.difficulty for question in repo.questions() if question.id in UNIT7_IDS
        )
        assert dict(counts) == DIFFICULTY_QUOTA

    def test_new_questions_are_final_drafts_with_traceable_prompt_version(self, repo):
        questions = [question for question in repo.questions() if question.id in UNIT7_IDS]
        for question in questions:
            assert question.paper_types == [PaperType.FINAL], f"{question.id} 只该进期末卷"
            assert question.source is QuestionSource.GENERATED
            assert question.review_status is ReviewStatus.DRAFT
            assert question.generated_by is not None, f"{question.id} 缺 generated_by"
            assert question.generated_by.prompt_version == "qbank-v1"
            assert question.generated_by.model.strip(), f"{question.id} 缺模型名"
            assert question.generated_at is not None, f"{question.id} 缺 generated_at"
            assert question.reviewed_by is None, f"{question.id} 是生成题，不该有审定人"

    def test_prompt_template_for_the_declared_version_exists(self, repo):
        versions = {
            question.generated_by.prompt_version
            for question in repo.questions()
            if question.generated_by is not None
        }
        assert versions
        for version in versions:
            assert (REPO_ROOT / "prompts" / f"{version}.md").is_file(), (
                f"generated_by.prompt_version={version} 在 prompts/ 下找不到对应模板"
            )

    def test_bank_validates_with_zero_errors(self):
        report = validate_repository(load_repository(REPO_ROOT / "data"))
        assert [issue.message for issue in report.errors] == []

    def test_unit7_has_no_duplicate_stems(self):
        report = validate_repository(load_repository(REPO_ROOT / "data"))
        assert [issue.message for issue in report.issues if issue.rule == "stem.duplicate"] == []
