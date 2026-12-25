"""六下第 1–4 单元审核回写（LSYE-76）的验收测试。

产品主人已审阅并通过 LSYE-67 / LSYE-68 的待审 CSV；本单按 ADR 0002 §10
的校对口口径，把六下第 1–4 单元共 158 道 draft 回写为 approved。

覆盖口径：
- unit 1–4 全部 158 题 `approved`，`reviewed_by == "刘老师"`，
  `reviewed_at == 2026-12-25`（与 unit 5–7 已审题口径一致）；
- 题目数量（40 / 40 / 39 / 39）与各单元题型数量保持不变；
- 保留生成溯源字段（`source` / `generated_by` / `generated_at` / `created_at`）；
- 整库 validate 0 error / 0 warning，无重复题干；
- 六下 unit 5–7 仍为 approved，不被误改。
"""

from __future__ import annotations

from collections import Counter
from datetime import date

import yaml

from teacher_tiku.data.repository import load_repository
from teacher_tiku.data.validator import validate_repository
from teacher_tiku.models.enums import QuestionSource, ReviewStatus
from tests.test_helpers import REPO_ROOT

REVIEWER = "刘老师"
REVIEWED_AT = date(2026, 12, 25)
G6V2_DIR = REPO_ROOT / "data" / "questions" / "grade-6-vol-2"

UNIT_IDS = {
    1: [f"g6v2u1-{number:03d}" for number in range(1, 41)],
    2: [f"g6v2u2-{number:03d}" for number in range(1, 41)],
    3: [f"g6v2u3-{number:03d}" for number in range(1, 40)],
    4: [f"g6v2u4-{number:03d}" for number in range(1, 40)],
}
UNIT_COUNTS = {1: 40, 2: 40, 3: 39, 4: 39}
EXPECTED_APPROVED_TOTAL = 158

TYPE_QUOTA = {
    1: {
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
        "T13": 4,
        "T16": 1,
    },
    2: {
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
        "T13": 4,
        "T16": 1,
    },
    3: {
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
        "T14": 4,
    },
    4: {
        "T2": 8,
        "T3": 2,
        "T4": 9,
        "T5": 6,
        "T6": 4,
        "T7": 4,
        "T8": 3,
        "T9": 1,
        "T10": 1,
        "T11": 1,
    },
}

UNIT5_TO_7_COUNTS = {5: 39, 6: 35, 7: 10}


def _unit_questions(repo, unit: int) -> list:
    return [
        question
        for question in repo.questions()
        if (question.grade, question.volume, question.unit) == (6, 2, unit)
    ]


class TestG6V2ApproveUnits1To4:
    def test_units1_to_4_have_158_approved_questions_with_reviewer_and_date(self, repo):
        questions = [
            question
            for unit in sorted(UNIT_IDS)
            for question in _unit_questions(repo, unit)
        ]
        assert len(questions) == EXPECTED_APPROVED_TOTAL, (
            f"六下第 1–4 单元应有 {EXPECTED_APPROVED_TOTAL} 道题，实际 {len(questions)} 道"
        )
        for unit, expected_count in UNIT_COUNTS.items():
            unit_questions = _unit_questions(repo, unit)
            assert len(unit_questions) == expected_count, (
                f"第 {unit} 单元应有 {expected_count} 道题，实际 {len(unit_questions)} 道"
            )
            assert (
                sorted(question.id for question in unit_questions) == UNIT_IDS[unit]
            ), f"第 {unit} 单元 id 不连续或有缺题"
        for question in questions:
            assert question.review_status is ReviewStatus.APPROVED, (
                f"{question.id} 应回写为 approved"
            )
            assert question.reviewed_by == REVIEWER, f"{question.id} 缺审定人"
            assert question.reviewed_at == REVIEWED_AT, (
                f"{question.id} 的审定日期应为 {REVIEWED_AT}，"
                f"实际 {question.reviewed_at}"
            )

    def test_provenance_fields_are_preserved(self, repo):
        for unit in sorted(UNIT_IDS):
            for question in _unit_questions(repo, unit):
                assert question.source is QuestionSource.GENERATED, (
                    f"{question.id} 的 source 应保持 generated"
                )
                assert question.generated_by is not None, (
                    f"{question.id} 缺 generated_by"
                )
                assert question.generated_by.prompt_version == "qbank-v1", (
                    f"{question.id} 的 prompt_version 被改动"
                )
                assert question.generated_by.model.strip(), f"{question.id} 缺模型名"
                assert question.generated_at is not None, (
                    f"{question.id} 缺 generated_at"
                )
                assert question.created_at is not None, f"{question.id} 缺 created_at"

    def test_question_counts_and_type_quotas_match_yaml(self):
        for unit, expected_count in UNIT_COUNTS.items():
            path = G6V2_DIR / f"unit-{unit}.yaml"
            payload = yaml.safe_load(path.read_text(encoding="utf-8"))
            questions = payload["questions"]
            assert len(questions) == expected_count, (
                f"unit-{unit}.yaml 应有 {expected_count} 道题，实际 {len(questions)} 道"
            )
            counts = Counter(question["type_code"] for question in questions)
            assert {
                code: counts.get(code, 0) for code in TYPE_QUOTA[unit]
            } == TYPE_QUOTA[unit], f"unit-{unit}.yaml 题型数量被改动"

    def test_bank_validates_with_zero_errors_and_warnings(self):
        repo = load_repository(REPO_ROOT / "data")
        report = validate_repository(repo)
        assert [issue.message for issue in report.errors] == []
        assert [issue.message for issue in report.warnings] == []
        duplicates = [
            issue.message for issue in report.issues if issue.rule == "stem.duplicate"
        ]
        assert duplicates == []

    def test_units5_to_7_stay_approved(self, repo):
        questions = [
            question
            for unit in sorted(UNIT5_TO_7_COUNTS)
            for question in _unit_questions(repo, unit)
        ]
        assert len(questions) == 84, (
            f"六下第 5–7 单元应有 84 道已审题，实际 {len(questions)} 道"
        )
        for unit, expected_count in UNIT5_TO_7_COUNTS.items():
            unit_questions = _unit_questions(repo, unit)
            assert len(unit_questions) == expected_count, (
                f"unit-{unit} 应有 {expected_count} 道题，实际 {len(unit_questions)} 道"
            )
        for question in questions:
            assert question.review_status is ReviewStatus.APPROVED, (
                f"{question.id} 应保持 approved"
            )
            assert question.reviewed_by == REVIEWER, f"{question.id} 审定人被误改"
            assert question.reviewed_at == REVIEWED_AT, f"{question.id} 审定日期被误改"

    def test_repository_totals_are_unchanged(self, repo):
        assert len(repo.questions()) == 562
        assert len(repo.materials) == 14
        assert len({question.type_code for question in repo.questions()}) == 16
