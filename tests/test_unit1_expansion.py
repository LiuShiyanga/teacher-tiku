"""第一单元铺量的验收护栏（LSYE-21）。

第二轮铺量按单元推进：本文件把 issue 里写死的验收标准落成测试，改数据不达标就红。

1. **配额与覆盖**：35 道题（`g6v1u1-001` … `g6v1u1-035`）逐类命中题型配额，
   5 篇课文全覆盖（《花之歌》至少 2 题），难度 easy:medium:hard = 9:17:9。
2. **范围与溯源**：`paper_types` 一律 `[midterm, final]`（第一单元既在期中也在期末范围），
   全部 `source: generated` / `prompt_version: qbank-v1`。复查状态先由 LSYE-21 钉成
   `review_status: draft`；LSYE-30 按产品主人 2026-12-12 的全量批复回写后，本文件改钉
   `review_status: approved` + `reviewed_by: 刘老师` + `reviewed_at`。
3. **确定性规则**：T7 答案逐字命中固定文本库；T2/T3 的拼音与 `pypinyin` 反查一致
   （多音字走白名单，见 `data/knowledge/pinyin-whitelist.yaml`）。
4. **整库与导出口**：`validate` 0 错误、无重复题干；`review export --unit 1` 导出
   35 行 × 15 列冻结表头（UTF-8 BOM + CRLF）。LSYE-29 追加的 T13（`g6v1u1-036`）
   不入这 35 行，导出口单独测「默认 1 行 draft / `include_approved` 后 36 行」。

测试先于实现（constitution 原则 I）：本文件先红，`data/questions/grade-6-vol-1/unit-1.yaml`
落地后转绿。
"""

from __future__ import annotations

import csv
from collections import Counter

from teacher_tiku.data.validator import validate_repository
from teacher_tiku.models.enums import (
    Difficulty,
    PaperType,
    QuestionSource,
    ReviewStatus,
)
from teacher_tiku.review import csv_io
from teacher_tiku.review.service import export_drafts

UNIT1_IDS = [f"g6v1u1-{number:03d}" for number in range(1, 36)]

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

LESSONS = {"草原", "丁香结", "古诗词三首", "花之歌", "语文园地一"}

DIFFICULTY_QUOTA = {Difficulty.EASY: 9, Difficulty.MEDIUM: 17, Difficulty.HARD: 9}


def _unit1(repo):
    """LSYE-21 铺的 35 道流水线题。

    LSYE-29 又往第一单元追加了 T13 阅读题（g6v1u1-036），它不占这 35 道题的配额，
    单独由 `test_reading_writing_expansion.py` 验收；这里按 id 过滤，保持原有口径。
    """
    allowed = set(UNIT1_IDS)
    return [
        item.question
        for item in repo.loaded
        if (item.question.grade, item.question.volume, item.question.unit) == (6, 1, 1)
        and item.question.id in allowed
    ]


class TestUnit1Expansion:
    """LSYE-21 的验收标准：35 题、配额命中、5 篇课文全覆盖、难度配比。"""

    def test_all_35_questions_are_in_the_bank(self, repo):
        ids = {question.id for question in _unit1(repo)}
        assert ids == set(UNIT1_IDS), f"缺题：{sorted(set(UNIT1_IDS) - ids)}；多题：{sorted(ids - set(UNIT1_IDS))}"

    def test_type_quota_is_hit_exactly(self, repo):
        counts = Counter(question.type_code for question in _unit1(repo))
        assert dict(counts) == TYPE_QUOTA

    def test_all_five_lessons_are_covered_and_flower_song_has_enough(self, repo):
        questions = _unit1(repo)
        assert {question.lesson for question in questions} == LESSONS
        assert len([q for q in questions if q.lesson == "花之歌"]) >= 2

    def test_difficulty_ratio_matches_the_plan(self, repo):
        counts = Counter(question.difficulty for question in _unit1(repo))
        assert dict(counts) == DIFFICULTY_QUOTA

    def test_new_questions_cover_both_midterm_and_final_and_are_approved(self, repo):
        questions = _unit1(repo)
        assert questions, "第一单元还没有题"
        for question in questions:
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

    def test_t7_answers_hit_the_autumn_dictation_texts(self, repo):
        """T7 只出第一单元有固定文本的三首诗词，答案逐字命中 body。"""
        t7 = [question for question in _unit1(repo) if question.type_code == "T7"]
        assert len(t7) == 3
        titles = set()
        for question in t7:
            hit, elsewhere = repo.dictation.match(
                question.answer,
                grade=question.grade,
                volume=question.volume,
                unit=question.unit,
            )
            assert hit is not None, (
                f"{question.id} 的答案 {question.answer!r} 在固定文本库里逐字找不到"
                f"（只在 {elsewhere.title if elsewhere else '无'}）"
            )
            assert question.lesson == "古诗词三首"
            titles.add(hit.title)
        assert titles == {"宿建德江", "六月二十七日望湖楼醉书", "西江月·夜行黄沙道中"}

    def test_pinyin_hints_match_pypinyin_except_whitelisted_polyphones(self, repo):
        """T2/T3 的每个音节都是 pypinyin 反查结果；反查不符的必须已登记白名单。"""
        checked = 0
        for question in _unit1(repo):
            if not question.pinyin_hints:
                continue
            assert len(question.pinyin_hints) == len(question.answer_blanks), (
                f"{question.id} 的 pinyin_hints 与 answer_blanks 不一一对应"
            )
            checked += len(question.pinyin_hints)
        assert checked > 0
        report = validate_repository(repo)
        mismatches = [
            issue
            for issue in report.issues
            if issue.rule == "pinyin.mismatch" and "#g6v1u1-" in issue.location
        ]
        assert [issue.message for issue in mismatches] == []

    def test_bank_validates_with_zero_errors(self, repo):
        report = validate_repository(repo)
        assert [issue.message for issue in report.errors] == []

    def test_unit1_has_no_duplicate_stems(self, repo):
        report = validate_repository(repo)
        assert [issue.message for issue in report.issues if issue.rule == "stem.duplicate"] == []

    def test_unit1_csv_export_is_39_rows_of_frozen_columns(self, repo, tmp_path):
        # LSYE-30 把 35 道铺量题钉成 approved，LSYE-34 又 approve 了 LSYE-29 的 T13；
        # LSYE-36 把这篇阅读拆成 4 道独立小题（036–039），默认导出仍没有待审行，
        # 显式 include_approved 才是 39 行。
        # 这条测的是「列冻结 + BOM/CRLF」，不是「还剩多少待审」。
        out = tmp_path / "out" / "review-2026-12-11-unit1.csv"
        outcome = export_drafts(
            repo, out, grade=6, volume=1, unit=1, include_approved=True
        )
        assert outcome.count == 39

        assert (
            export_drafts(repo, tmp_path / "out" / "drafts.csv", grade=6, volume=1, unit=1)
            .count
            == 0
        )

        with out.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
        assert len(rows) == 40, "39 行数据 + 1 行表头"
        assert tuple(rows[0]) == csv_io.CSV_COLUMNS
        assert len(rows[0]) == 15
        assert {row[0] for row in rows[1:]} == {
            *UNIT1_IDS,
            "g6v1u1-036",
            "g6v1u1-037",
            "g6v1u1-038",
            "g6v1u1-039",
        }

        # UTF-8 BOM + CRLF：Excel 双击打开中文不乱码，行尾是 Windows 习惯
        raw = out.read_bytes()
        assert raw[:3] == b"\xef\xbb\xbf"
        assert b"\r\n" in raw
        assert b"\n" not in raw.replace(b"\r\n", b""), "行长应全部是 CRLF"
