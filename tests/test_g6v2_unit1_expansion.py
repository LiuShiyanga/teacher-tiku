"""六下第 1 单元铺量（LSYE-67）的验收测试。

测试先于实现（constitution 原则 I）：本文件在
`data/questions/grade-6-vol-2/unit-1.yaml` 落地之前应当变红，数据写完后转绿。

覆盖 issue 里写死的口径：
- 常规 35 道（g6v2u1-001…035）逐类命中题型配额与难度配比 9:17:9；
- 课文覆盖：第一单元目录内 7 个课文/板块全部有题，lesson 与教材目录逐字一致；
- `paper_types` 一律 `[midterm, final]`，全部 `approved` / `generated` 且可溯源，
  审定人刘老师、审定日期 2026-12-25（LSYE-76 审核回写）；
- T13 课内阅读 1 篇 × 4 小题（g6v2u1-036..039，每题 3 分，共享 material_id）；
- T16 习作 1 道（g6v2u1-040，30 分，answer 存评分要点与参考思路，不编范文）；
- T7 默写 3 道，答案逐字命中第一单元固定文本库；
- 不产出 T15（LSYE-64 校准后六下期末不排整本书阅读）；
- 整库 validate 0 error / 0 warning；`review export --unit 1` 默认 0 行，
  `include_approved=True` 导出 40 行已审题。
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

UNIT1_IDS = [f"g6v2u1-{number:03d}" for number in range(1, 36)]
T13_IDS = [f"g6v2u1-{number:03d}" for number in range(36, 40)]
T16_ID = "g6v2u1-040"
ALL_IDS = [*UNIT1_IDS, *T13_IDS, T16_ID]
UNIT1_FILE = REPO_ROOT / "data" / "questions" / "grade-6-vol-2" / "unit-1.yaml"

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

DIFFICULTY_QUOTA = {Difficulty.EASY: 9, Difficulty.MEDIUM: 17, Difficulty.HARD: 9}

LESSONS = {
    "北京的春节",
    "腊八粥",
    "古诗三首",
    "藏戏",
    "口语交际·即兴发言",
    "习作·家乡的风俗",
    "语文园地一",
}
REGULAR_LESSONS = LESSONS - {"习作·家乡的风俗"}

T13_MATERIAL_ID = "m-g6v2u1-001"
T13_STEMS = {
    "g6v2u1-036": "除夕这天，北京人要做哪些事？请根据节选内容写出至少三件。",
    "g6v2u1-037": "用简洁的语言概括节选的主要内容。",
    "g6v2u1-038": "「正月初一的光景与除夕截然不同」中的「光景」是什么意思？正月初一与除夕「截然不同」表现在哪里？",
    "g6v2u1-039": "「在外边做事的人，除非万不得已，必定赶回家来，吃团圆饭，祭祖。」从这句话中你体会到人们怎样的情感？",
}
T16_LESSON = "习作·家乡的风俗"
T7_TITLES = {"寒食", "十五夜望月", "长歌行"}
EXPECTED_EXPORT_ROWS = 40


def _regular(repo) -> list:
    allowed = set(UNIT1_IDS)
    return [q for q in repo.questions() if q.id in allowed]


def _all_unit1(repo) -> list:
    allowed = set(ALL_IDS)
    return [q for q in repo.questions() if q.id in allowed]


def _reading(word: str) -> str:
    syllables = _pinyin(word.strip(), style=Style.TONE, errors="default")
    return " ".join(item[0] for item in syllables if item and item[0])


def _assert_approved_generated(question) -> None:
    assert question.paper_types == [PaperType.MIDTERM, PaperType.FINAL], (
        f"{question.id} 的 paper_types 应为 [midterm, final]"
    )
    assert question.source is QuestionSource.GENERATED
    assert question.review_status is ReviewStatus.APPROVED, (
        f"{question.id} 应已回写为 approved"
    )
    assert question.generated_by is not None, f"{question.id} 缺 generated_by"
    assert question.generated_by.prompt_version == "qbank-v1"
    assert question.generated_by.model.strip(), f"{question.id} 缺模型名"
    assert question.generated_at is not None, f"{question.id} 缺 generated_at"
    assert question.created_at is not None, f"{question.id} 缺 created_at"
    assert question.reviewed_by == "刘老师", f"{question.id} 缺审定人"
    assert question.reviewed_at == date(2026, 12, 25), (
        f"{question.id} 的审定日期应为 2026-12-25"
    )


class TestG6V2Unit1Expansion:
    def test_unit1_file_exists_and_header_matches(self):
        assert UNIT1_FILE.is_file(), (
            f"缺文件：{UNIT1_FILE.relative_to(REPO_ROOT).as_posix()}"
        )
        payload = yaml.safe_load(UNIT1_FILE.read_text(encoding="utf-8"))
        assert payload["schema_version"] == 1
        assert payload["grade"] == 6
        assert payload["volume"] == 2
        assert payload["unit"] == 1
        assert isinstance(payload["questions"], list)
        materials = payload.get("materials") or []
        assert [material["id"] for material in materials] == [T13_MATERIAL_ID]

    def test_all_35_regular_questions_are_present_with_continuous_ids(self, repo):
        ids = sorted(q.id for q in _regular(repo))
        assert ids == UNIT1_IDS, f"id 不连续或有缺题：{ids}"

    def test_every_regular_question_belongs_to_grade6_volume2_unit1(self, repo):
        questions = _regular(repo)
        assert len(questions) == 35
        for question in questions:
            assert (question.grade, question.volume, question.unit) == (6, 2, 1)

    def test_type_quota_is_hit_exactly(self, repo):
        counts = Counter(q.type_code for q in _regular(repo))
        assert dict(counts) == TYPE_QUOTA

    def test_difficulty_ratio_matches_the_plan(self, repo):
        counts = Counter(q.difficulty for q in _regular(repo))
        assert dict(counts) == DIFFICULTY_QUOTA

    def test_all_lessons_are_covered_and_lesson_names_match_curriculum(self, repo):
        curriculum = repo.curriculum_of(6, 2)
        assert curriculum is not None
        unit = curriculum.unit(1)
        assert unit is not None
        lesson_names = set(unit.lesson_names())
        assert lesson_names == LESSONS, "六下第一单元目录与测试预期不一致"

        questions = _all_unit1(repo)
        assert {q.lesson for q in questions} == LESSONS, "第一单元课文/板块未全覆盖"
        assert {q.lesson for q in _regular(repo)} == REGULAR_LESSONS, (
            "常规 35 题应覆盖除习作外的全部课文/板块"
        )
        for question in questions:
            assert question.lesson in lesson_names, (
                f"{question.id} 的 lesson {question.lesson!r} 与教材目录不一致"
            )

    def test_regular_and_special_questions_are_approved_generated(self, repo):
        questions = _all_unit1(repo)
        assert len(questions) == 40
        for question in questions:
            _assert_approved_generated(question)

    def test_knowledge_points_are_subsets_of_each_lesson_mapping(self, repo):
        questions = _all_unit1(repo)
        assert questions, "第一单元还没有题"
        for question in questions:
            mapped = set(repo.lesson_mapping.of(6, 2, 1, question.lesson))
            assert mapped, f"《{question.lesson}》缺知识点映射"
            assert set(question.knowledge_points) <= mapped, (
                f"{question.id} 的知识点 {question.knowledge_points} 不是"
                f"《{question.lesson}》映射 {sorted(mapped)} 的子集"
            )

    def test_pinyin_questions_align_with_blanks_and_pypinyin(self, repo):
        checked = 0
        for question in _regular(repo):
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

    def test_choice_questions_have_four_distinct_options_and_bracket(self, repo):
        choice_questions = [q for q in _regular(repo) if q.type_code in {"T4", "T5"}]
        assert len(choice_questions) == 12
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
        answers = [
            q.answer.strip() for q in _regular(repo) if q.type_code in {"T4", "T5"}
        ]
        counts = Counter(answers)
        assert set(counts) == {"A", "B", "C", "D"}, f"答案字母分布不均：{dict(counts)}"
        assert max(counts.values()) <= 3, f"同一选项字母过多：{dict(counts)}"
        assert sum(counts.values()) == 12

    def test_multi_blank_answers_join_with_fullwidth_semicolon(self, repo):
        for question in _regular(repo):
            if not question.answer_blanks:
                continue
            assert question.answer == "；".join(question.answer_blanks), (
                f"{question.id} 的 answer 应为 answer_blanks 用全角「；」连接"
            )

    def test_t7_answers_hit_unit1_dictation_texts(self, repo):
        t7 = [q for q in _regular(repo) if q.type_code == "T7"]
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
            assert question.lesson in {"古诗三首", "语文园地一"}
            titles.add(hit.title)
        assert titles == T7_TITLES

    def test_t13_is_one_passage_split_into_four_questions(self, repo):
        by_id = {q.id: q for q in _all_unit1(repo)}
        assert sorted(q.id for q in _all_unit1(repo) if q.type_code == "T13") == T13_IDS
        material = repo.materials.get(T13_MATERIAL_ID)
        assert material is not None, f"materials 里缺 {T13_MATERIAL_ID}"
        assert "北京的春节" in (material.title or "")
        note = material.source_note or ""
        assert "统编版六年级下册第一单元" in note and "逐字照录" in note
        assert "北京的春节" in note
        assert 150 <= len(material.body) <= 600, (
            f"{T13_MATERIAL_ID} 正文 {len(material.body)} 字，超出 150–600 字口径"
        )

        for question_id in T13_IDS:
            question = by_id[question_id]
            assert question.type_code == "T13"
            assert question.score == 3, f"{question_id} 每道小题 3 分"
            assert question.material_id == T13_MATERIAL_ID
            assert question.lesson == "北京的春节"
            assert question.stem == T13_STEMS[question_id], question_id
            for marker in ("（1）", "（2）", "（3）", "（4）"):
                assert marker not in question.stem and marker not in question.answer
            assert question.answer.strip(), f"{question_id} 缺答案"
            assert question.explanation.strip(), f"{question_id} 缺解析"
            _assert_approved_generated(question)

        covered = set().union(
            *(set(by_id[question_id].knowledge_points) for question_id in T13_IDS)
        )
        assert {"read-extract", "read-infer", "word-meaning"} <= covered, (
            "T13 四道小题应覆盖提取、概括、词句理解、推断"
        )

    def test_t16_is_an_essay_prompt_with_scoring_points_not_a_sample_essay(self, repo):
        by_id = {q.id: q for q in _all_unit1(repo)}
        question = by_id[T16_ID]
        assert question.type_code == "T16"
        assert question.score == 30
        assert question.lesson == T16_LESSON
        assert question.material_id is None
        _assert_approved_generated(question)
        assert "题目" in question.stem
        assert "不少于450字" in question.stem
        for keyword in ("评分要点", "内容", "结构", "语言", "书写"):
            assert keyword in question.answer, f"评分要点缺「{keyword}」"
        assert len(question.answer) <= 800, (
            "习作答案只存评分要点与参考思路，不存整篇范文"
        )
        assert "范文" not in question.answer
        assert question.knowledge_points == ["writing-narrative"]

    def test_no_t15_is_produced(self, repo):
        types = {q.type_code for q in _all_unit1(repo)}
        assert "T15" not in types, "LSYE-64 校准后六下期末不排 T15，本组不产出 T15"
        assert types <= {
            "T1",
            "T2",
            "T3",
            "T4",
            "T5",
            "T6",
            "T7",
            "T8",
            "T9",
            "T10",
            "T11",
            "T13",
            "T16",
        }

    def test_bank_validates_with_zero_errors_and_warnings(self):
        repo = load_repository(REPO_ROOT / "data")
        report = validate_repository(repo)
        assert [issue.message for issue in report.errors] == []
        assert [issue.message for issue in report.warnings] == []

    def test_unit1_has_no_duplicate_stems(self):
        report = validate_repository(load_repository(REPO_ROOT / "data"))
        duplicates = [
            issue.message for issue in report.issues if issue.rule == "stem.duplicate"
        ]
        assert duplicates == []

    def test_review_export_unit1_has_0_draft_and_40_approved_rows(self, tmp_path: Path):
        repo = load_repository(REPO_ROOT / "data")
        draft_out = tmp_path / "review-unit1-drafts.csv"
        drafts = export_drafts(
            repo, draft_out, grade=6, volume=2, unit=1, include_approved=False
        )
        assert drafts.count == 0, f"第一单元应无待审题，实际 {drafts.count} 行"
        assert csv_io.read_csv(draft_out) == []

        out = tmp_path / "review-unit1.csv"
        outcome = export_drafts(
            repo, out, grade=6, volume=2, unit=1, include_approved=True
        )
        assert outcome.count == EXPECTED_EXPORT_ROWS, (
            f"第一单元应有 {EXPECTED_EXPORT_ROWS} 行已审题，实际 {outcome.count}"
        )
        rows = csv_io.read_csv(out)
        assert len(rows) == EXPECTED_EXPORT_ROWS
        assert sorted(row["id"] for row in rows) == ALL_IDS
        assert {row["单元"] for row in rows} == {"第1单元"}
