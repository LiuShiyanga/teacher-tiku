"""LSYE-52 的验收标准：六年级上册第五单元铺量（35 道常规题 + 2 道 T1 抄写句子）。

第五单元是习作单元，只有《夏天里的成长》《盼》《习作例文》三个板块，没有古诗文固定
文本，所以 T7（古诗文默写）为 0；期末卷缺的 T1（抄写句子）在本单补 2 道候选。

测试先于实现（constitution 原则 I）：本文件在
`data/questions/grade-6-vol-1/unit-5.yaml` 落地之前应当变红，数据写完后转绿。

LSYE-60 按产品主人批复把第 5/6/7/8 单元 148 道待审题全量 approve 后，本文件
改钉这 37 道题为 approved、带 `reviewed_by` / `reviewed_at`，导出需显式
`include_approved=True`。
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import yaml
from pypinyin import Style
from pypinyin import pinyin as _pinyin

from teacher_tiku.data.repository import load_repository
from teacher_tiku.data.validator import validate_repository
from teacher_tiku.models.enums import (
    Difficulty,
    PaperType,
    QuestionSource,
    ReviewStatus,
)
from teacher_tiku.models.knowledge import normalize_pinyin
from teacher_tiku.review import csv_io
from teacher_tiku.review.service import export_drafts
from tests.test_helpers import REPO_ROOT

UNIT5_IDS = [f"g6v1u5-{number:03d}" for number in range(1, 36)]
T1_IDS = ["g6v1u5-036", "g6v1u5-037"]
UNIT5_FILE = REPO_ROOT / "data" / "questions" / "grade-6-vol-1" / "unit-5.yaml"

TYPE_QUOTA = {
    "T2": 8,
    "T3": 2,
    "T4": 8,
    "T5": 5,
    "T6": 4,
    "T7": 0,
    "T8": 4,
    "T9": 1,
    "T10": 1,
    "T11": 2,
}

DIFFICULTY_QUOTA = {Difficulty.EASY: 9, Difficulty.MEDIUM: 17, Difficulty.HARD: 9}

LESSONS = {"夏天里的成长", "盼", "习作例文"}
MIN_PER_LESSON = {"夏天里的成长": 3, "盼": 3, "习作例文": 2}

T1_INSTRUCTION = "正确、工整地抄写句子，力求美观。"


def _unit5_questions(repo) -> list:
    """LSYE-52 铺的 35 道常规题（g6v1u5-001…035）。"""
    allowed = set(UNIT5_IDS)
    return [question for question in repo.questions() if question.id in allowed]


def _unit5_t1_questions(repo) -> list:
    return [
        question
        for question in repo.questions()
        if (question.grade, question.volume) == (6, 1)
        and question.type_code == "T1"
        and question.unit == 5
    ]


def _reading(word: str) -> str:
    syllables = _pinyin(word.strip(), style=Style.TONE, errors="default")
    return " ".join(item[0] for item in syllables if item and item[0])


class TestUnit5Expansion:
    def test_unit5_file_exists_and_header_matches(self):
        assert UNIT5_FILE.is_file(), (
            f"缺文件：{UNIT5_FILE.relative_to(REPO_ROOT).as_posix()}"
        )
        payload = yaml.safe_load(UNIT5_FILE.read_text(encoding="utf-8"))
        assert payload["schema_version"] == 1
        assert payload["grade"] == 6
        assert payload["volume"] == 1
        assert payload["unit"] == 5
        assert isinstance(payload["questions"], list)

    def test_all_35_regular_questions_are_present_with_continuous_ids(self, repo):
        ids = sorted(question.id for question in _unit5_questions(repo))
        assert ids == UNIT5_IDS, f"id 不连续或有缺题：{ids}"

    def test_every_regular_question_belongs_to_grade6_volume1_unit5(self, repo):
        questions = _unit5_questions(repo)
        assert len(questions) == 35, (
            f"第五单元常规题应有 35 道，实际 {len(questions)} 道"
        )
        for question in questions:
            assert (question.grade, question.volume, question.unit) == (6, 1, 5)

    def test_type_quota_is_hit_exactly_and_t7_is_zero(self, repo):
        counts = Counter(question.type_code for question in _unit5_questions(repo))
        assert {code: counts.get(code, 0) for code in TYPE_QUOTA} == TYPE_QUOTA
        assert counts.get("T7", 0) == 0
        assert [q.id for q in _unit5_questions(repo) if q.type_code == "T7"] == []

    def test_difficulty_ratio_matches_the_plan(self, repo):
        counts = Counter(question.difficulty for question in _unit5_questions(repo))
        assert dict(counts) == DIFFICULTY_QUOTA

    def test_three_lessons_are_covered_with_minimum_counts(self, repo):
        questions = _unit5_questions(repo)
        lessons = {question.lesson for question in questions}
        assert lessons == LESSONS
        curriculum = repo.curriculum_of(6, 1)
        assert curriculum is not None
        unit = curriculum.unit(5)
        assert unit is not None
        assert lessons <= set(unit.lesson_names()), "lesson 必须与教材目录逐字一致"
        counts = Counter(question.lesson for question in questions)
        for lesson, minimum in MIN_PER_LESSON.items():
            assert counts[lesson] >= minimum, (
                f"《{lesson}》至少 {minimum} 题，实际 {counts[lesson]} 题"
            )

    def test_regular_questions_are_final_approved_and_traceable(self, repo):
        for question in _unit5_questions(repo):
            assert question.paper_types == [PaperType.FINAL], (
                f"{question.id} 不在期中范围，paper_types 应为 [final]"
            )
            assert question.review_status is ReviewStatus.APPROVED, (
                f"{question.id} 已按 LSYE-60 的批复回写为 approved"
            )
            assert question.source is QuestionSource.GENERATED
            assert question.generated_by is not None, f"{question.id} 缺 generated_by"
            assert question.generated_by.prompt_version == "qbank-v1"
            assert question.generated_by.model.strip(), f"{question.id} 缺模型名"
            assert question.generated_at is not None, f"{question.id} 缺 generated_at"
            assert question.created_at is not None, f"{question.id} 缺 created_at"
            assert question.reviewed_by == "刘老师", f"{question.id} 缺审定人"
            assert question.reviewed_at is not None, f"{question.id} 缺审定时间"

    def test_knowledge_points_are_subsets_of_each_lesson_mapping(self, repo):
        questions = _unit5_questions(repo) + _unit5_t1_questions(repo)
        assert questions, "第五单元还没有题"
        for question in questions:
            mapped = set(repo.lesson_mapping.of(6, 1, 5, question.lesson))
            assert mapped, f"《{question.lesson}》缺知识点映射"
            assert set(question.knowledge_points) <= mapped, (
                f"{question.id} 的知识点 {question.knowledge_points} 不是"
                f"《{question.lesson}》映射 {sorted(mapped)} 的子集"
            )

    def test_pinyin_questions_align_with_blanks_and_pypinyin(self, repo):
        checked = 0
        for question in _unit5_questions(repo):
            if question.type_code not in {"T2", "T3"}:
                continue
            assert question.answer_blanks, f"{question.id} 缺 answer_blanks"
            assert len(question.pinyin_hints) == len(question.answer_blanks), (
                f"{question.id} 的 pinyin_hints 与 answer_blanks 不一一对应"
            )
            for hint, word in zip(
                question.pinyin_hints, question.answer_blanks, strict=True
            ):
                actual = _reading(word)
                matches = normalize_pinyin(actual) == normalize_pinyin(hint)
                whitelisted = repo.pinyin_whitelist.allows(word, hint)
                assert matches or whitelisted, (
                    f"{question.id} 的「{word}」标注为 {hint!r}，"
                    f"pypinyin 默认读 {actual!r}，且未登记白名单"
                )
                checked += 1
        assert checked > 0

    def test_choice_questions_have_four_distinct_options_and_single_letter_answer(
        self, repo
    ):
        choice_questions = [
            question
            for question in _unit5_questions(repo)
            if question.type_code in {"T4", "T5"}
        ]
        assert choice_questions, "第五单元没有选择题"
        for question in choice_questions:
            assert len(question.options) == 4, (
                f"{question.id} 应有 4 个选项，实际 {len(question.options)} 个"
            )
            assert all(option.strip() for option in question.options)
            assert len(set(question.options)) == 4, f"{question.id} 的选项有重复"
            answer = question.answer.strip()
            assert answer in "ABCD" and len(answer) == 1, (
                f"{question.id} 的答案应为唯一选项字母，实际 {question.answer!r}"
            )
            assert "（　　）" in question.stem, f"{question.id} 题干缺作答括号"

    def test_choice_answer_letters_are_spread_out(self, repo):
        """答案字母要分散：A/B/C/D 都出现，且任一字母不超过 4 道（13 道按 4/3/3/3）。"""
        answers = [
            question.answer.strip()
            for question in _unit5_questions(repo)
            if question.type_code in {"T4", "T5"}
        ]
        counts = Counter(answers)
        assert set(counts) == {"A", "B", "C", "D"}, f"答案字母分布不均：{dict(counts)}"
        assert max(counts.values()) <= 4, f"同一选项字母过多：{dict(counts)}"
        assert sum(counts.values()) == 13

    def test_multi_blank_answers_join_with_fullwidth_semicolon(self, repo):
        for question in _unit5_questions(repo):
            if not question.answer_blanks:
                continue
            assert question.answer == "；".join(question.answer_blanks), (
                f"{question.id} 的 answer 应为 answer_blanks 用全角「；」连接"
            )

    def test_t1_copy_sentences_are_present_and_complete(self, repo):
        t1 = _unit5_t1_questions(repo)
        assert [question.id for question in t1] == T1_IDS
        for question in t1:
            assert question.type_code == "T1"
            assert question.score == 3
            assert question.paper_types == [PaperType.FINAL]
            assert question.review_status is ReviewStatus.APPROVED, (
                f"{question.id} 已按 LSYE-60 的批复回写为 approved"
            )
            assert question.material_id is None
            assert question.source is QuestionSource.GENERATED
            assert question.generated_by is not None
            assert question.generated_by.prompt_version == "qbank-v1"
            assert question.generated_by.model.strip()
            assert question.generated_at is not None
            assert question.created_at is not None
            assert question.reviewed_by == "刘老师", f"{question.id} 缺审定人"
            assert question.reviewed_at is not None, f"{question.id} 缺审定时间"
            assert T1_INSTRUCTION in question.stem, (
                f"{question.id} 题干缺抄写要求「{T1_INSTRUCTION}」"
            )
            assert question.answer.strip(), f"{question.id} 的 answer 不能为空"
            assert question.answer in question.stem, (
                f"{question.id} 的待抄句应与 answer 逐字一致"
            )
            assert question.answer.endswith("。"), (
                f"{question.id} 的 answer 应为完整句子"
            )
            assert 2 <= question.explanation.count("。") <= 4, (
                f"{question.id} 的 explanation 应为 2–4 句"
            )

    def test_bank_validates_with_zero_errors_and_warnings(self):
        report = validate_repository(load_repository(REPO_ROOT / "data"))
        assert [issue.message for issue in report.errors] == []
        assert [issue.message for issue in report.warnings] == []

    def test_unit5_has_no_duplicate_stems(self):
        report = validate_repository(load_repository(REPO_ROOT / "data"))
        duplicates = [
            issue.message for issue in report.issues if issue.rule == "stem.duplicate"
        ]
        assert duplicates == []

    def test_review_export_unit5_has_37_approved_rows(self, tmp_path: Path):
        # LSYE-60 之后第五单元已无 draft，导出要显式带上 approved 才能回到 37 行；
        # 这条测的是「列冻结 + BOM/CRLF」，不是「还剩多少待审」。
        repo = load_repository(REPO_ROOT / "data")
        out = tmp_path / "review-unit5.csv"
        outcome = export_drafts(
            repo, out, grade=6, volume=1, unit=5, include_approved=True
        )
        assert outcome.count == 37, f"第五单元应导出 37 行已审题，实际 {outcome.count}"
        rows = csv_io.read_csv(out)
        assert len(rows) == 37
        assert sorted(row["id"] for row in rows) == UNIT5_IDS + T1_IDS
        assert {row["单元"] for row in rows} == {"第5单元"}
        assert (
            export_drafts(repo, tmp_path / "drafts.csv", grade=6, volume=1, unit=5).count
            == 0
        )
