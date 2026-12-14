"""第二轮铺量·第三单元的验收标准（LSYE-23）。

issue 把验收写成了一组可数的条件：35 道题、逐类命中题型配额（含 **T7 = 0**）、
难度 9:17:9、三篇课文全覆盖且《故宫博物院》至少 3 题、`paper_types` 为
`[midterm, final]`、生成溯源字段齐全、整库校验 0 错误、同课文同题型无重复题干。

测试先于实现（constitution 原则 I）：本文件先红，`data/questions/grade-6-vol-1/unit-3.yaml
落地后转绿。第三单元是说明文单元，没有古诗文固定文本，所以 T7 必须是 0——这条
也落成断言，免得后来有人为了凑配额凭空写诗句。
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from teacher_tiku.data.repository import load_repository
from teacher_tiku.data.validator import validate_repository
from teacher_tiku.models.enums import Difficulty, PaperType, QuestionSource, ReviewStatus
from tests.test_helpers import REPO_ROOT

UNIT3_IDS = [f"g6v1u3-{number:03d}" for number in range(1, 36)]

# issue 的最终配额：T7 出 0 道，3 道额度转到 T4 +2、T5 +1。
TYPE_QUOTA = {
    "T2": 8,
    "T3": 2,
    "T4": 9,
    "T5": 6,
    "T6": 4,
    "T7": 0,
    "T8": 3,
    "T9": 1,
    "T10": 1,
    "T11": 1,
}

DIFFICULTY_QUOTA = {Difficulty.EASY: 9, Difficulty.MEDIUM: 17, Difficulty.HARD: 9}

# 三篇课文全覆盖；语文园地三也属于本单元范围，可以有题但不在「全覆盖」的口径里。
LESSONS = {"竹节人", "宇宙生命之谜", "故宫博物院"}
ALLOWED_LESSONS = LESSONS | {"语文园地三"}

PALACE_MIN_QUESTIONS = 3


def unit3_file(data_root: Path) -> Path:
    return data_root / "questions" / "grade-6-vol-1" / "unit-3.yaml"


def _unit3_questions(repo) -> list:
    library = {question.id: question for question in repo.questions()}
    return [library[question_id] for question_id in UNIT3_IDS if question_id in library]


class TestUnit3Expansion:
    def test_the_unit_file_exists(self):
        assert unit3_file(REPO_ROOT / "data").is_file(), (
            "缺 data/questions/grade-6-vol-1/unit-3.yaml：第三单元的题要落在新文件里"
        )

    def test_all_35_questions_are_in_the_bank(self, repo):
        ids = {question.id for question in repo.questions()}
        missing = [question_id for question_id in UNIT3_IDS if question_id not in ids]
        assert missing == [], f"缺题：{missing}"

    def test_type_quota_is_hit_exactly_and_t7_is_zero(self, repo):
        counts = Counter(question.type_code for question in _unit3_questions(repo))
        # Counter 不带 0 计数的键，显式补齐后再比，T7 = 0 才是被断言过的。
        assert {code: counts.get(code, 0) for code in TYPE_QUOTA} == TYPE_QUOTA
        assert "T7" not in counts, "第三单元没有古诗文固定文本，不该有默写题"

    def test_difficulty_ratio_matches_the_plan(self, repo):
        counts = Counter(question.difficulty for question in _unit3_questions(repo))
        assert dict(counts) == DIFFICULTY_QUOTA

    def test_all_three_lessons_are_covered_and_the_palace_has_enough(self, repo):
        questions = _unit3_questions(repo)
        lessons = {question.lesson for question in questions}
        assert lessons == ALLOWED_LESSONS
        assert LESSONS <= lessons, f"三篇课文必须全覆盖，现有：{sorted(lessons)}"
        palace = [question for question in questions if question.lesson == "故宫博物院"]
        assert len(palace) >= PALACE_MIN_QUESTIONS, (
            f"《故宫博物院》至少 {PALACE_MIN_QUESTIONS} 题，实际 {len(palace)} 题"
        )

    def test_new_questions_are_midterm_and_final_approved_with_traceable_prompt_version(self, repo):
        for question in _unit3_questions(repo):
            assert question.paper_types == [PaperType.MIDTERM, PaperType.FINAL], (
                f"{question.id} 的 paper_types 应为 [midterm, final]"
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

    def test_prompt_template_for_the_declared_version_exists(self):
        for question in _unit3_questions(load_repository(REPO_ROOT / "data")):
            version = question.generated_by.prompt_version
            assert (REPO_ROOT / "prompts" / f"{version}.md").is_file(), (
                f"generated_by.prompt_version={version} 在 prompts/ 下找不到对应模板"
            )

    def test_review_stats_reports_39_approved_for_unit_3(self, repo):
        """LSYE-30 把 LSYE-23 的 35 道题钉成 approved；LSYE-34 approve 了 LSYE-29 的 T14；
        LSYE-36 又把这篇课外阅读拆成 4 道独立小题（036–039），共 39 道。"""
        from teacher_tiku.review.service import review_stats

        stat = next(
            (item for item in review_stats(repo) if (item.grade, item.volume, item.unit) == (6, 1, 3)),
            None,
        )
        assert stat is not None, "review stats 里没有第三单元"
        assert (stat.draft, stat.approved, stat.rejected, stat.total) == (0, 39, 0, 39)

    def test_bank_validates_with_zero_errors(self):
        report = validate_repository(load_repository(REPO_ROOT / "data"))
        assert [issue.message for issue in report.errors] == []

    def test_unit3_has_no_duplicate_stems(self):
        report = validate_repository(load_repository(REPO_ROOT / "data"))
        duplicates = [
            issue.message
            for issue in report.issues
            if issue.rule == "stem.duplicate" and "unit-3.yaml" in issue.location
        ]
        assert duplicates == [], f"第三单元有重复题干：{duplicates}"
