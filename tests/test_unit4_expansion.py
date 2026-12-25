"""LSYE-24 的验收标准：六年级上册第四单元 35 道生成题。

第四单元是小说单元，教材里没有古诗文固定文本，所以 T7 出 0 道：原本的 3 道额度转给
T4（+2）、T5（+1）。本文件把 issue 写死的配额、难度配比、课文覆盖、卷型、拼音反查
逐类钉成断言，免得靠肉眼核对。

测试先于实现（constitution 原则 I）：本文件先在 `unit-4.yaml` 不存在时红，
题目落盘后转绿。
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from teacher_tiku.data.repository import load_repository
from teacher_tiku.data.validator import validate_repository
from teacher_tiku.models.enums import Difficulty, PaperType, QuestionSource, ReviewStatus
from teacher_tiku.review import csv_io
from teacher_tiku.review.service import export_drafts
from tests.test_helpers import REPO_ROOT

UNIT4_IDS = [f"g6v1u4-{number:03d}" for number in range(1, 36)]
UNIT4_FILE = REPO_ROOT / "data" / "questions" / "grade-6-vol-1" / "unit-4.yaml"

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

LESSONS = {"桥", "穷人", "在柏林", "口语交际·请你支持我", "语文园地四"}

DIFFICULTY_QUOTA = {Difficulty.EASY: 9, Difficulty.MEDIUM: 17, Difficulty.HARD: 9}


def _unit4_questions(repo) -> list:
    ids = set(UNIT4_IDS)
    return [question for question in repo.questions() if question.id in ids]


def _unit4_file_text() -> str:
    assert UNIT4_FILE.is_file(), f"缺文件：{UNIT4_FILE.relative_to(REPO_ROOT).as_posix()}"
    return UNIT4_FILE.read_text(encoding="utf-8")


class TestUnit4Expansion:
    """LSYE-24 的验收数字：35 题、配额命中、三篇课文全覆盖、难度配比。"""

    def test_all_35_questions_are_in_the_bank(self, repo):
        ids = {question.id for question in repo.questions()}
        missing = [question_id for question_id in UNIT4_IDS if question_id not in ids]
        assert missing == [], f"缺题：{missing}"

    def test_type_quota_is_hit_exactly(self, repo):
        counts = Counter(question.type_code for question in _unit4_questions(repo))
        # T7 的配额是 0：Counter 不会为没出现的题型补键，这里显式补 0 再比。
        assert {code: counts.get(code, 0) for code in TYPE_QUOTA} == TYPE_QUOTA

    def test_dialogue_rehearsal_t7_is_zero(self, repo):
        """本单元没有古诗文固定文本：宁可 T7 为 0，也不许写课文里没有的诗句。"""
        assert [q.id for q in _unit4_questions(repo) if q.type_code == "T7"] == []

    def test_three_texts_are_covered_and_zai_bolin_has_enough(self, repo):
        questions = _unit4_questions(repo)
        assert {question.lesson for question in questions} == LESSONS
        assert len([q for q in questions if q.lesson == "在柏林"]) >= 3

    def test_difficulty_ratio_matches_the_plan(self, repo):
        counts = Counter(question.difficulty for question in _unit4_questions(repo))
        assert dict(counts) == DIFFICULTY_QUOTA

    def test_questions_are_midterm_and_final_approved_with_traceable_prompt_version(self, repo):
        questions = _unit4_questions(repo)
        assert len(questions) == len(UNIT4_IDS)
        for question in questions:
            assert set(question.paper_types) == {PaperType.MIDTERM, PaperType.FINAL}, (
                f"{question.id} 的卷型应为期中 + 期末（1–4 单元同在两个范围里）"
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

    def test_bank_validates_with_zero_errors(self):
        report = validate_repository(load_repository(REPO_ROOT / "data"))
        assert [issue.message for issue in report.errors] == []

    def test_unit4_has_no_duplicate_stems(self):
        report = validate_repository(load_repository(REPO_ROOT / "data"))
        duplicates = [
            issue.message
            for issue in report.issues
            if issue.rule == "stem.duplicate" and "u4-" in issue.location
        ]
        assert duplicates == []

    def test_unit4_pinyin_matches_pypinyin_or_the_whitelist(self):
        """拼音只警告不报错，所以单独断言：本单元的 T2/T3 一个警告都不许有。"""
        report = validate_repository(load_repository(REPO_ROOT / "data"))
        mismatches = [
            issue.message
            for issue in report.issues
            if issue.rule == "pinyin.mismatch" and "u4-" in issue.location
        ]
        assert mismatches == []

    def test_questions_live_in_the_unit4_file_and_no_other_unit_is_touched(self):
        text = _unit4_file_text()
        for question_id in UNIT4_IDS:
            assert f"id: {question_id}" in text, f"{question_id} 不在 unit-4.yaml 里"
        assert "unit: 4" in text
        assert "g6v1u7-" not in text, "第四单元的文件里不该有第七单元的题"

    def test_export_unit4_csv_is_35_rows_with_frozen_columns(self, tmp_path: Path):
        # LSYE-30 之后第四单元已无 draft，导出要显式带上 approved 才能回到 35 行；
        # 这条测的是「列冻结 + BOM/CRLF」，不是「还剩多少待审」。
        out = tmp_path / "out" / "review-unit4.csv"
        outcome = export_drafts(
            load_repository(REPO_ROOT / "data"),
            out,
            grade=6,
            volume=1,
            unit=4,
            include_approved=True,
        )
        assert outcome.count == len(UNIT4_IDS)

        rows = csv_io.read_csv(out)
        assert [row["id"] for row in rows] == sorted(row["id"] for row in rows)
        assert {row["单元"] for row in rows} == {"第4单元"}

        raw = out.read_bytes()
        assert raw[:3] == b"\xef\xbb\xbf", "CSV 要带 UTF-8 BOM（Excel 双击不乱码）"
        assert b"\r\n" in raw, "CSV 行尾要用 CRLF"
        header = raw.decode("utf-8-sig").split("\r\n")[0]
        assert tuple(header.split(",")) == csv_io.CSV_COLUMNS
        assert len(csv_io.CSV_COLUMNS) == 15
