"""期末卷铺量·第六单元（LSYE-53）的验收测试。

测试先于实现（constitution 原则 I）：本文件在 `data/questions/grade-6-vol-1/unit-6.yaml`
落地之前应当变红，数据写完后转绿。

覆盖 issue 里写死的验收口径：
- 35 道常规题（`g6v1u6-001` … `g6v1u6-035`）+ 2 道 T12 非连续性文本（036、037）；
- 常规 35 道逐类命中题型配额与难度配比，覆盖第 6 单元五个板块；
- 常规题只进期末卷（`paper_types: [final]`），可溯源；
- T2/T3 拼音与 `pypinyin`/白名单一致；T7 答案逐字命中第六单元《古诗三首》固定文本；
- T12 两道题各带一篇材料，材料被引用且无未引用材料，题干含判断/简答子问题；
- 整库 `validate` 0 error、0 warning；`review export --unit 6` 导出 37 行已审题。

LSYE-60 按产品主人批复把第 5/6/7/8 单元 148 道待审题全量 approve 后，本文件
改钉这 37 道题为 approved、带 `reviewed_by` / `reviewed_at`，导出需显式
`include_approved=True`。
"""

from __future__ import annotations

from collections import Counter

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

UNIT6_FILE = REPO_ROOT / "data" / "questions" / "grade-6-vol-1" / "unit-6.yaml"

REGULAR_IDS = [f"g6v1u6-{number:03d}" for number in range(1, 36)]
T12_IDS = ["g6v1u6-036", "g6v1u6-037"]
ALL_IDS = [*REGULAR_IDS, *T12_IDS]
T12_MATERIAL_IDS = ["m-g6v1u6-001", "m-g6v1u6-002"]

TYPE_QUOTA = {
    "T2": 8,
    "T3": 2,
    "T4": 8,
    "T5": 5,
    "T6": 4,
    "T7": 3,
    "T8": 3,
    "T9": 1,
    "T10": 1,
}

ALL_LESSONS = {"古诗三首", "只有一个地球", "青山不老", "三黑和土地", "语文园地六"}
MINIMUM_LESSON_COUNTS = {
    "古诗三首": 3,
    "只有一个地球": 3,
    "青山不老": 2,
    "三黑和土地": 2,
    "语文园地六": 1,
}

DIFFICULTY_QUOTA = {Difficulty.EASY: 9, Difficulty.MEDIUM: 17, Difficulty.HARD: 9}


def _unit6_questions(repo) -> list:
    allowed = set(ALL_IDS)
    return [
        item.question
        for item in repo.loaded
        if (item.question.grade, item.question.volume, item.question.unit) == (6, 1, 6)
        and item.question.id in allowed
    ]


def _regular_questions(repo) -> list:
    allowed = set(REGULAR_IDS)
    return [question for question in _unit6_questions(repo) if question.id in allowed]


def _t12_questions(repo) -> list:
    allowed = set(T12_IDS)
    return [question for question in _unit6_questions(repo) if question.id in allowed]


def _reading_of(word: str) -> str:
    syllables = _pinyin(word.strip(), style=Style.TONE, errors="default")
    return " ".join(item[0] for item in syllables if item and item[0])


class TestUnit6Expansion:
    def test_unit6_file_exists_with_the_expected_header(self):
        assert UNIT6_FILE.is_file(), f"缺第六单元题库文件：{UNIT6_FILE}"
        payload = yaml.safe_load(UNIT6_FILE.read_text(encoding="utf-8"))
        assert payload["schema_version"] == 1
        assert payload["grade"] == 6
        assert payload["volume"] == 1
        assert payload["unit"] == 6

    def test_all_35_regular_questions_are_present_with_continuous_ids(self, repo):
        ids = sorted(question.id for question in _regular_questions(repo))
        assert ids == REGULAR_IDS, f"常规题 id 不连续或有缺题：{ids}"

    def test_regular_questions_are_final_approved_generated_and_traceable(self, repo):
        questions = _regular_questions(repo)
        assert questions, "第六单元还没有常规题"
        for question in questions:
            assert (question.grade, question.volume, question.unit) == (6, 1, 6)
            assert question.paper_types == [PaperType.FINAL], (
                f"{question.id} 只该进期末卷"
            )
            assert question.source is QuestionSource.GENERATED
            assert question.review_status is ReviewStatus.APPROVED, (
                f"{question.id} 已按 LSYE-60 的批复回写为 approved"
            )
            assert question.generated_by is not None, f"{question.id} 缺 generated_by"
            assert question.generated_by.prompt_version == "qbank-v1"
            assert question.generated_by.model.strip(), f"{question.id} 缺模型名"
            assert question.generated_at is not None, f"{question.id} 缺 generated_at"
            assert question.created_at is not None, f"{question.id} 缺 created_at"
            assert question.reviewed_by == "刘老师", f"{question.id} 缺审定人"
            assert question.reviewed_at is not None, f"{question.id} 缺审定时间"

    def test_type_quota_is_hit_exactly(self, repo):
        counts = Counter(question.type_code for question in _regular_questions(repo))
        assert dict(counts) == TYPE_QUOTA

    def test_difficulty_ratio_matches_the_plan(self, repo):
        counts = Counter(question.difficulty for question in _regular_questions(repo))
        assert dict(counts) == DIFFICULTY_QUOTA

    def test_all_five_lessons_are_covered_with_minimum_counts(self, repo):
        questions = _regular_questions(repo)
        counts = Counter(question.lesson for question in questions)
        assert set(counts) == ALL_LESSONS
        for lesson, minimum in MINIMUM_LESSON_COUNTS.items():
            assert counts[lesson] >= minimum, (
                f"《{lesson}》只有 {counts[lesson]} 题，少于 {minimum}"
            )

    def test_regular_knowledge_points_are_subsets_of_the_lesson_mapping(self, repo):
        for question in _regular_questions(repo):
            assert question.lesson in ALL_LESSONS, f"{question.id} 的课文不在第六单元"
            mapped = set(repo.lesson_mapping.of(6, 1, 6, question.lesson))
            assert mapped, f"{question.lesson} 没有知识点映射"
            assert set(question.knowledge_points), f"{question.id} 没有知识点"
            assert set(question.knowledge_points) <= mapped, (
                f"{question.id} 的知识点不在《{question.lesson}》映射里："
                f"{sorted(set(question.knowledge_points) - mapped)}"
            )

    def test_pinyin_hints_match_blanks_and_pypinyin_or_whitelist(self, repo):
        checked = 0
        for question in _regular_questions(repo):
            if question.type_code not in {"T2", "T3"}:
                continue
            assert question.pinyin_hints, f"{question.id} 缺 pinyin_hints"
            assert len(question.pinyin_hints) == len(question.answer_blanks), (
                f"{question.id} 的 pinyin_hints 与 answer_blanks 不一一对应"
            )
            for hint, word in zip(
                question.pinyin_hints, question.answer_blanks, strict=True
            ):
                actual = _reading_of(word)
                if normalize_pinyin(actual) == normalize_pinyin(hint):
                    checked += 1
                    continue
                assert repo.pinyin_whitelist.allows(word, hint), (
                    f"{question.id}「{word}」标注为 {hint!r}，pypinyin 默认读 {actual!r}，"
                    "且未登记白名单"
                )
                checked += 1
        assert checked > 0

    def test_t7_answers_are_verbatim_substrings_of_unit6_dictation_texts(self, repo):
        texts = [text for text in repo.dictation.texts if text.unit == 6]
        assert texts, "第六单元没有固定默写文本"
        bodies = [text.body for text in texts]
        for question in _regular_questions(repo):
            if question.type_code != "T7":
                continue
            assert question.lesson == "古诗三首", (
                f"{question.id} 的默写题应出自《古诗三首》"
            )
            assert question.answer.strip(), f"{question.id} 缺默写答案"
            assert any(question.answer in body for body in bodies), (
                f"{question.id} 的默写答案不是固定文本库的逐字子串：{question.answer!r}"
            )

    def test_choice_questions_have_four_unique_options_and_unique_answer(self, repo):
        answers = []
        for question in _unit6_questions(repo):
            if question.type_code in {"T4", "T5"}:
                assert "（　　）" in question.stem, f"{question.id} 题干缺作答括号"
                assert len(question.options) == 4, f"{question.id} 应有 4 个选项"
                assert all(option.strip() for option in question.options), (
                    f"{question.id} 有空选项"
                )
                assert len(set(question.options)) == 4, f"{question.id} 的选项有重复"
                assert question.answer.strip() in {"A", "B", "C", "D"}, (
                    f"{question.id} 的答案应是 A–D 中的唯一一个字母"
                )
                answers.append(question.answer.strip())
            else:
                assert not question.options, f"{question.id} 不是选择题，不该有 options"
        counts = Counter(answers)
        assert set(counts) == {"A", "B", "C", "D"}, f"选项答案过于集中：{dict(counts)}"
        assert max(counts.values()) - min(counts.values()) <= 1, (
            f"选项答案分布不均：{dict(counts)}"
        )

    def test_t12_questions_and_materials_are_complete(self, repo, tmp_path):
        t12 = _t12_questions(repo)
        assert sorted(question.id for question in t12) == T12_IDS
        all_t12 = [
            question
            for question in _unit6_questions(repo)
            if question.type_code == "T12"
        ]
        assert sorted(question.id for question in all_t12) == T12_IDS

        for question in t12:
            assert question.type_code == "T12"
            assert question.score == 6
            assert question.paper_types == [PaperType.FINAL]
            assert question.review_status is ReviewStatus.APPROVED, (
                f"{question.id} 已按 LSYE-60 的批复回写为 approved"
            )
            assert question.reviewed_by == "刘老师", f"{question.id} 缺审定人"
            assert question.reviewed_at is not None, f"{question.id} 缺审定时间"
            assert question.source is QuestionSource.GENERATED
            assert question.generated_by is not None
            assert question.generated_by.prompt_version == "qbank-v1"
            assert question.generated_by.model.strip()
            assert question.generated_at is not None
            assert question.created_at is not None
            assert question.material_id in T12_MATERIAL_IDS
            assert question.material_id in repo.materials
            assert question.lesson in ALL_LESSONS
            mapped = set(repo.lesson_mapping.of(6, 1, 6, question.lesson))
            assert set(question.knowledge_points) <= mapped, (
                f"{question.id} 的知识点不在《{question.lesson}》映射里"
            )
            assert question.answer.strip(), f"{question.id} 缺参考答案"
            assert question.explanation.strip(), f"{question.id} 缺评分要点"
            assert "判断" in question.stem, f"{question.id} 题干应含判断题"
            assert "简答" in question.stem, f"{question.id} 题干应含简答题"
            assert "（1）" in question.stem and "（2）" in question.stem

        assert {question.material_id for question in t12} == set(T12_MATERIAL_IDS)

        payload = yaml.safe_load(UNIT6_FILE.read_text(encoding="utf-8"))
        material_ids_in_file = {
            material["id"] for material in payload.get("materials", [])
        }
        assert material_ids_in_file == set(T12_MATERIAL_IDS), "不应有未引用材料"
        used_material_ids = {
            question.material_id
            for question in _unit6_questions(repo)
            if question.material_id is not None
        }
        assert used_material_ids == set(T12_MATERIAL_IDS)

        for material_id in T12_MATERIAL_IDS:
            material = repo.materials[material_id]
            assert (material.title or "").strip(), f"{material_id} 缺标题"
            assert material.body.strip(), f"{material_id} 缺正文"
            assert (material.source_note or "").strip(), f"{material_id} 缺 source_note"

    def test_bank_validates_with_zero_errors_and_warnings(self):
        report = validate_repository(load_repository(REPO_ROOT / "data"))
        assert [issue.message for issue in report.errors] == []
        assert [issue.message for issue in report.warnings] == []
        assert [
            issue.message for issue in report.issues if issue.rule == "stem.duplicate"
        ] == []

    def test_review_export_unit6_has_37_approved_rows(self, repo, tmp_path):
        # LSYE-60 之后第六单元已无 draft，导出要显式带上 approved 才能回到 37 行；
        # 这条测的是「列冻结 + BOM/CRLF」，不是「还剩多少待审」。
        out = tmp_path / "review-unit6.csv"
        outcome = export_drafts(
            repo, out, grade=6, volume=1, unit=6, include_approved=True
        )
        assert outcome.count == 37
        rows = csv_io.read_csv(out)
        assert len(rows) == 37
        assert [row["id"] for row in rows] == ALL_IDS
        assert {row["单元"] for row in rows} == {"第6单元"}
        assert (
            export_drafts(repo, tmp_path / "drafts.csv", grade=6, volume=1, unit=6).count
            == 0
        )
