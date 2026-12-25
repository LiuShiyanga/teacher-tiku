"""六下题库铺量·第 3–4 单元（LSYE-68）：第四单元验收测试。

测试先于实现（constitution 原则 I）：本文件在
`data/questions/grade-6-vol-2/unit-4.yaml` 落地之前应当变红，数据写完后转绿。

覆盖 issue 写死的验收口径：
- 文件头 `schema_version: 1, grade: 6, volume: 2, unit: 4`；
- 常规 35 道（`g6v2u4-001` … `g6v2u4-035`）：T7 常规配额为 0（特殊题另计），
  题型配额与难度 9:17:9 精确命中，目录内 6 个课文/板块全覆盖，
  `paper_types: [midterm, final]`，全部 `approved`（LSYE-76 审核回写，
  审定人刘老师、审定日期 2026-12-25）；
- 本组特殊题型：第 4 单元 T7 默写 4 道候选（`g6v2u4-036` … `g6v2u4-039`），
  逐字命中 `dictation-texts.yaml` 中 unit 4 的《马诗》《石灰吟》《竹石》
  与语文园地四「日积月累」；
- 本组不写 T13 / T15 / T16（T12 归 LSYE-69）；T14 课外阅读落在第三单元；
- T2/T3 拼音与 `pypinyin`（多音字走白名单）一致；选择题四项互异；
- 整库 `validate` 0 error / 0 warning；`review export --unit 4` 默认 0 行，
  `include_approved=True` 导出 39 行已审题。
"""

from __future__ import annotations

from collections import Counter
from datetime import date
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

UNIT4_FILE = REPO_ROOT / "data" / "questions" / "grade-6-vol-2" / "unit-4.yaml"
REGULAR_IDS = [f"g6v2u4-{number:03d}" for number in range(1, 36)]
T7_IDS = [f"g6v2u4-{number:03d}" for number in range(36, 40)]
ALL_IDS = [*REGULAR_IDS, *T7_IDS]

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

ALL_LESSONS = {
    "古诗三首",
    "十六年前的回忆",
    "为人民服务",
    "董存瑞舍身炸暗堡",
    "综合性学习·奋斗的历程",
    "语文园地四",
}
MINIMUM_LESSON_COUNTS = {
    "古诗三首": 3,
    "十六年前的回忆": 3,
    "为人民服务": 3,
    "董存瑞舍身炸暗堡": 3,
    "综合性学习·奋斗的历程": 1,
    "语文园地四": 1,
}
FORBIDDEN_TYPES = {"T12", "T13", "T15", "T16"}
EXPECTED_T7_TITLES = {"马诗", "石灰吟", "竹石", "语文园地四·日积月累"}


def _reading_of(word: str) -> str:
    syllables = _pinyin(word.strip(), style=Style.TONE, errors="default")
    return " ".join(item[0] for item in syllables if item and item[0])


def _unit4_questions(repo) -> list:
    allowed = set(ALL_IDS)
    return [question for question in repo.questions() if question.id in allowed]


def _regular_questions(repo) -> list:
    allowed = set(REGULAR_IDS)
    return [question for question in repo.questions() if question.id in allowed]


def _t7_questions(repo) -> list:
    allowed = set(T7_IDS)
    return [question for question in repo.questions() if question.id in allowed]


class TestUnit4Expansion:
    def test_unit4_file_exists_and_header_matches(self):
        assert UNIT4_FILE.is_file(), (
            f"缺文件：{UNIT4_FILE.relative_to(REPO_ROOT).as_posix()}"
        )
        payload = yaml.safe_load(UNIT4_FILE.read_text(encoding="utf-8"))
        assert payload["schema_version"] == 1
        assert payload["grade"] == 6
        assert payload["volume"] == 2
        assert payload["unit"] == 4
        assert isinstance(payload["questions"], list)

    def test_regular_35_questions_are_present_with_continuous_ids(self, repo):
        ids = sorted(question.id for question in _regular_questions(repo))
        assert ids == REGULAR_IDS, f"常规题 id 不连续或有缺题：{ids}"

    def test_every_question_belongs_to_grade6_volume2_unit4(self, repo):
        questions = _unit4_questions(repo)
        assert len(questions) == len(ALL_IDS), (
            f"第四单元应有 {len(ALL_IDS)} 道题，实际 {len(questions)} 道"
        )
        for question in questions:
            assert (question.grade, question.volume, question.unit) == (6, 2, 4)

    def test_regular_type_quota_is_hit_exactly_and_regular_t7_is_zero(self, repo):
        counts = Counter(question.type_code for question in _regular_questions(repo))
        assert {code: counts.get(code, 0) for code in TYPE_QUOTA} == TYPE_QUOTA
        assert counts.get("T7", 0) == 0
        assert sum(counts.values()) == 35

    def test_regular_difficulty_ratio_matches_the_plan(self, repo):
        counts = Counter(question.difficulty for question in _regular_questions(repo))
        assert dict(counts) == DIFFICULTY_QUOTA

    def test_all_lessons_are_covered_and_lessons_match_curriculum(self, repo):
        questions = _regular_questions(repo)
        curriculum = repo.curriculum_of(6, 2)
        assert curriculum is not None, "缺六下教材目录"
        unit = curriculum.unit(4)
        assert unit is not None, "六下目录缺第四单元"
        lesson_names = set(unit.lesson_names())
        found = {question.lesson for question in questions}
        assert found == ALL_LESSONS, f"第四单元课文/板块覆盖不齐：{sorted(found)}"
        assert found <= lesson_names, "lesson 必须与教材目录逐字一致"
        counts = Counter(question.lesson for question in questions)
        for lesson, minimum in MINIMUM_LESSON_COUNTS.items():
            assert counts[lesson] >= minimum, (
                f"《{lesson}》至少 {minimum} 题，实际 {counts[lesson]} 题"
            )

    def test_new_questions_are_midterm_final_approved_and_traceable(self, repo):
        questions = _unit4_questions(repo)
        assert questions, "第四单元还没有题"
        for question in questions:
            assert question.paper_types == [PaperType.MIDTERM, PaperType.FINAL], (
                f"{question.id} 的 paper_types 应为 [midterm, final]"
            )
            assert question.source is QuestionSource.GENERATED
            assert question.review_status is ReviewStatus.APPROVED, (
                f"{question.id} 应已回写为 approved"
            )
            assert question.reviewed_by == "刘老师", f"{question.id} 缺审定人"
            assert question.reviewed_at == date(2026, 12, 25), (
                f"{question.id} 的审定日期应为 2026-12-25"
            )
            assert question.generated_by is not None, f"{question.id} 缺 generated_by"
            assert question.generated_by.prompt_version == "qbank-v1"
            assert question.generated_by.model.strip(), f"{question.id} 缺模型名"
            assert question.generated_at is not None, f"{question.id} 缺 generated_at"
            assert question.created_at is not None, f"{question.id} 缺 created_at"
            assert (
                REPO_ROOT / "prompts" / f"{question.generated_by.prompt_version}.md"
            ).is_file()

    def test_knowledge_points_are_subsets_of_each_lesson_mapping(self, repo):
        questions = _unit4_questions(repo)
        assert questions, "第四单元还没有题"
        for question in questions:
            mapped = set(repo.lesson_mapping.of(6, 2, 4, question.lesson))
            assert mapped, f"《{question.lesson}》缺知识点映射"
            assert set(question.knowledge_points) <= mapped, (
                f"{question.id} 的知识点 {question.knowledge_points} 不是"
                f"《{question.lesson}》映射 {sorted(mapped)} 的子集"
            )

    def test_pinyin_questions_align_with_blanks_and_pypinyin(self, repo):
        checked = 0
        for question in _regular_questions(repo):
            if question.type_code not in {"T2", "T3"}:
                continue
            assert question.answer_blanks, f"{question.id} 缺 answer_blanks"
            assert len(question.pinyin_hints) == len(question.answer_blanks), (
                f"{question.id} 的 pinyin_hints 与 answer_blanks 不一一对应"
            )
            for hint, word in zip(
                question.pinyin_hints, question.answer_blanks, strict=True
            ):
                actual = _reading_of(word)
                matches = normalize_pinyin(actual) == normalize_pinyin(hint)
                whitelisted = repo.pinyin_whitelist.allows(word, hint)
                assert matches or whitelisted, (
                    f"{question.id} 的「{word}」标注为 {hint!r}，"
                    f"pypinyin 默认读 {actual!r}，且未登记白名单"
                )
                checked += 1
            if question.type_code == "T3":
                for hint in question.pinyin_hints:
                    assert hint in question.stem, (
                        f"{question.id} 的 T3 拼音提示 {hint!r} 未嵌入题干"
                    )
        assert checked > 0

    def test_choice_questions_have_four_distinct_options_and_single_letter_answer(
        self, repo
    ):
        choice_questions = [
            question
            for question in _regular_questions(repo)
            if question.type_code in {"T4", "T5"}
        ]
        assert choice_questions, "第四单元没有选择题"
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
            assert question.stem.count("（　　）") == 1, (
                f"{question.id} 题干应恰有一个作答括号「（　　）」"
            )

    def test_choice_answer_letters_are_spread_out(self, repo):
        answers = [
            question.answer.strip()
            for question in _regular_questions(repo)
            if question.type_code in {"T4", "T5"}
        ]
        counts = Counter(answers)
        assert set(counts) == {"A", "B", "C", "D"}, f"答案字母分布不均：{dict(counts)}"
        assert max(counts.values()) - min(counts.values()) <= 1
        assert sum(counts.values()) == 15

    def test_multi_blank_answers_join_with_fullwidth_semicolon(self, repo):
        for question in _unit4_questions(repo):
            if not question.answer_blanks:
                continue
            assert question.answer == "；".join(question.answer_blanks), (
                f"{question.id} 的 answer 应为 answer_blanks 用全角「；」连接"
            )

    def test_t7_candidates_hit_unit4_dictation_texts_and_cover_required_texts(
        self, repo
    ):
        texts = [
            text
            for text in repo.dictation.texts
            if (text.grade, text.volume, text.unit) == (6, 2, 4)
        ]
        assert texts, "第四单元没有固定默写文本"
        questions = _t7_questions(repo)
        assert sorted(question.id for question in questions) == T7_IDS
        assert len(questions) >= 3
        hit_titles = set()
        for question in questions:
            assert question.type_code == "T7"
            assert question.score == 2
            assert question.paper_types == [PaperType.MIDTERM, PaperType.FINAL]
            assert question.review_status is ReviewStatus.APPROVED
            assert question.source is QuestionSource.GENERATED
            assert question.generated_by is not None
            assert question.generated_by.prompt_version == "qbank-v1"
            assert question.generated_by.model.strip()
            assert question.generated_at is not None
            assert question.created_at is not None
            assert question.reviewed_by == "刘老师", f"{question.id} 缺审定人"
            assert question.reviewed_at == date(2026, 12, 25), (
                f"{question.id} 的审定日期应为 2026-12-25"
            )
            matched = [text for text in texts if question.answer in text.body]
            assert matched, (
                f"{question.id} 的默写答案不是第四单元固定文本的逐字子串："
                f"{question.answer!r}"
            )
            hit_titles.update(text.title for text in matched)
        assert EXPECTED_T7_TITLES <= hit_titles, (
            f"第四单元 T7 候选应覆盖 {sorted(EXPECTED_T7_TITLES)}，"
            f"实际命中 {sorted(hit_titles)}"
        )

    def test_forbidden_types_are_not_generated(self, repo):
        types = {question.type_code for question in _unit4_questions(repo)}
        assert types & FORBIDDEN_TYPES == set(), (
            f"第四单元不应出现 {sorted(types & FORBIDDEN_TYPES)}"
        )
        assert "T14" not in types, "T14 课外阅读落在第三单元，第四单元不重复产出"

    def test_bank_validates_with_zero_errors_and_warnings(self):
        report = validate_repository(load_repository(REPO_ROOT / "data"))
        assert [issue.message for issue in report.errors] == []
        assert [issue.message for issue in report.warnings] == []

    def test_unit4_has_no_duplicate_stems(self):
        report = validate_repository(load_repository(REPO_ROOT / "data"))
        duplicates = [
            issue.message for issue in report.issues if issue.rule == "stem.duplicate"
        ]
        assert duplicates == []

    def test_review_export_unit4_has_0_draft_and_39_approved_rows(self, tmp_path: Path):
        repo = load_repository(REPO_ROOT / "data")
        draft_out = tmp_path / "review-unit4-drafts.csv"
        drafts = export_drafts(repo, draft_out, grade=6, volume=2, unit=4)
        assert drafts.count == 0, f"第四单元应无待审题，实际 {drafts.count} 行"
        assert csv_io.read_csv(draft_out) == []

        out = tmp_path / "review-unit4.csv"
        outcome = export_drafts(
            repo, out, grade=6, volume=2, unit=4, include_approved=True
        )
        assert outcome.count == len(ALL_IDS), (
            f"第四单元应导出 {len(ALL_IDS)} 行已审题，实际 {outcome.count} 行"
        )
        rows = csv_io.read_csv(out)
        assert len(rows) == len(ALL_IDS)
        assert sorted(row["id"] for row in rows) == ALL_IDS
        assert {row["单元"] for row in rows} == {"第4单元"}
        raw = out.read_bytes()
        assert raw[:3] == b"\xef\xbb\xbf", "CSV 要带 UTF-8 BOM（Excel 双击不乱码）"
        assert b"\r\n" in raw, "CSV 行尾要用 CRLF"
        header = raw.decode("utf-8-sig").split("\r\n")[0]
        assert tuple(header.split(",")) == csv_io.CSV_COLUMNS
