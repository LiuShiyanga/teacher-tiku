"""六下期末卷铺量·第五单元（LSYE-69）的验收测试。

测试先于实现（constitution 原则 I）：本文件在
`data/questions/grade-6-vol-2/unit-5.yaml` 落地之前应当变红，数据写完后转绿。

覆盖口径：
- 常规 35 道（g6v2u5-001…035）+ 2 道 T1 抄写（036、037）+ 2 道 T12 非连续性文本
  （038、039），id 连续；全部 approved、[final]、generated 且可溯源，无审校字段；
- 常规 35 道逐类命中题型配额与难度配比（easy:medium:hard = 9:17:9）；
- 七个课文/板块全覆盖，lesson 与六下教材目录逐字一致；
- T2/T3 拼音与 pypinyin/白名单一致；T7 答案逐字命中 unit 5 固定文本；
- T12 两道题各带一篇材料，材料登记在文件 `materials:` 且全部被引用；
- 不产出 T15；整库 validate 0 error / 0 warning；
- review export（grade 6 / volume 2 / unit 5）导出 39 行已审题（需显式 include_approved=True）；
- 产品主人确认 CSV 无误后已按 LSYE-69 批复回写为 approved，本单元当前无 draft。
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

UNIT5_FILE = REPO_ROOT / "data" / "questions" / "grade-6-vol-2" / "unit-5.yaml"

REGULAR_IDS = [f"g6v2u5-{number:03d}" for number in range(1, 36)]
T1_IDS = ["g6v2u5-036", "g6v2u5-037"]
T12_IDS = ["g6v2u5-038", "g6v2u5-039"]
ALL_IDS = [*REGULAR_IDS, *T1_IDS, *T12_IDS]
T12_MATERIAL_IDS = ["m-g6v2u5-001", "m-g6v2u5-002"]

TYPE_QUOTA = {
    "T2": 8,
    "T3": 2,
    "T4": 8,
    "T5": 5,
    "T6": 3,
    "T7": 3,
    "T8": 3,
    "T9": 1,
    "T10": 1,
    "T11": 1,
}

DIFFICULTY_QUOTA = {Difficulty.EASY: 9, Difficulty.MEDIUM: 17, Difficulty.HARD: 9}

ALL_LESSONS = {
    "文言文二则",
    "真理诞生于一百个问号之后",
    "表里的生物",
    "他们那时候多有趣啊",
    "口语交际·辩论",
    "习作·插上科学的翅膀飞",
    "语文园地五",
}
MINIMUM_LESSON_COUNTS = {
    "文言文二则": 5,
    "真理诞生于一百个问号之后": 5,
    "表里的生物": 5,
    "他们那时候多有趣啊": 3,
    "口语交际·辩论": 1,
    "习作·插上科学的翅膀飞": 1,
    "语文园地五": 2,
}

T1_INSTRUCTION = "正确、工整地抄写句子，力求美观。"


def _unit5_questions(repo) -> list:
    allowed = set(ALL_IDS)
    return [question for question in repo.questions() if question.id in allowed]


def _regular_questions(repo) -> list:
    allowed = set(REGULAR_IDS)
    return [question for question in repo.questions() if question.id in allowed]


def _special_questions(repo, allowed_ids: list[str]) -> list:
    allowed = set(allowed_ids)
    return [question for question in repo.questions() if question.id in allowed]


def _reading_of(word: str) -> str:
    syllables = _pinyin(word.strip(), style=Style.TONE, errors="default")
    return " ".join(item[0] for item in syllables if item and item[0])


class TestG6v2Unit5Expansion:
    def test_unit5_file_exists_and_header_matches(self):
        assert UNIT5_FILE.is_file(), (
            f"缺文件：{UNIT5_FILE.relative_to(REPO_ROOT).as_posix()}"
        )
        payload = yaml.safe_load(UNIT5_FILE.read_text(encoding="utf-8"))
        assert payload["schema_version"] == 1
        assert payload["grade"] == 6
        assert payload["volume"] == 2
        assert payload["unit"] == 5
        assert isinstance(payload["questions"], list)

    def test_all_39_questions_present_with_continuous_ids(self, repo):
        ids = sorted(question.id for question in _unit5_questions(repo))
        assert ids == ALL_IDS, f"id 不连续或有缺题：{ids}"

    def test_every_question_is_final_approved_generated_and_reviewed(self, repo):
        questions = _unit5_questions(repo)
        assert len(questions) == 39, f"第五单元应有 39 道题，实际 {len(questions)} 道"
        for question in questions:
            assert (question.grade, question.volume, question.unit) == (6, 2, 5)
            assert question.paper_types == [PaperType.FINAL], (
                f"{question.id} 不在期中范围，paper_types 应为 [final]"
            )
            assert question.review_status is ReviewStatus.APPROVED
            assert question.source is QuestionSource.GENERATED
            assert question.generated_by is not None, f"{question.id} 缺 generated_by"
            assert question.generated_by.prompt_version == "qbank-v1"
            assert question.generated_by.model.strip(), f"{question.id} 缺模型名"
            assert question.generated_at is not None, f"{question.id} 缺 generated_at"
            assert question.created_at is not None, f"{question.id} 缺 created_at"
            assert question.reviewed_by == "刘老师", f"{question.id} 缺审定人"
            assert question.reviewed_at is not None, f"{question.id} 缺审定时间"

    def test_regular_type_quota_is_hit_exactly(self, repo):
        counts = Counter(question.type_code for question in _regular_questions(repo))
        assert {code: counts.get(code, 0) for code in TYPE_QUOTA} == TYPE_QUOTA
        assert sum(counts.values()) == 35

    def test_regular_difficulty_ratio_matches_the_plan(self, repo):
        counts = Counter(question.difficulty for question in _regular_questions(repo))
        assert dict(counts) == DIFFICULTY_QUOTA

    def test_all_seven_lessons_are_covered_and_match_curriculum(self, repo):
        questions = _regular_questions(repo)
        counts = Counter(question.lesson for question in questions)
        assert set(counts) == ALL_LESSONS, f"课文覆盖不齐：{dict(counts)}"
        for lesson, minimum in MINIMUM_LESSON_COUNTS.items():
            assert counts[lesson] >= minimum, (
                f"《{lesson}》至少 {minimum} 题，实际 {counts[lesson]} 题"
            )
        curriculum = repo.curriculum_of(6, 2)
        assert curriculum is not None
        unit = curriculum.unit(5)
        assert unit is not None
        assert set(counts) <= set(unit.lesson_names()), "lesson 必须与教材目录逐字一致"

    def test_knowledge_points_are_subsets_of_each_lesson_mapping(self, repo):
        for question in _unit5_questions(repo):
            mapped = set(repo.lesson_mapping.of(6, 2, 5, question.lesson))
            assert mapped, f"《{question.lesson}》缺知识点映射"
            assert set(question.knowledge_points), f"{question.id} 没有知识点"
            assert set(question.knowledge_points) <= mapped, (
                f"{question.id} 的知识点 {question.knowledge_points} 不是"
                f"《{question.lesson}》映射 {sorted(mapped)} 的子集"
            )

    def test_pinyin_questions_align_with_blanks_and_pypinyin_or_whitelist(self, repo):
        checked = 0
        for question in _regular_questions(repo):
            if question.type_code not in {"T2", "T3"}:
                continue
            assert question.answer_blanks, f"{question.id} 缺 answer_blanks"
            assert question.pinyin_hints, f"{question.id} 缺 pinyin_hints"
            assert len(question.pinyin_hints) == len(question.answer_blanks), (
                f"{question.id} 的 pinyin_hints 与 answer_blanks 不一一对应"
            )
            if question.type_code == "T2":
                assert len(question.answer_blanks) == 6, f"{question.id} 应考 6 个词语"
            else:
                assert 2 <= len(question.answer_blanks) <= 3, (
                    f"{question.id} 的 T3 应有 2–3 个空"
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
        assert checked > 0

    def test_t7_answers_are_verbatim_substrings_of_unit5_dictation_texts(self, repo):
        t7 = [
            question
            for question in _regular_questions(repo)
            if question.type_code == "T7"
        ]
        assert len(t7) == 3, "第五单元常规题应有 3 道 T7"
        assert {question.lesson for question in t7} == {"文言文二则", "语文园地五"}
        texts = [text for text in repo.dictation.texts if text.unit == 5]
        assert texts, "第五单元没有固定默写文本"
        bodies = [text.body for text in texts]
        for question in t7:
            assert question.answer.strip(), f"{question.id} 缺默写答案"
            assert any(question.answer in body for body in bodies), (
                f"{question.id} 的默写答案不是 unit 5 固定文本库的逐字子串："
                f"{question.answer!r}"
            )

    def test_choice_questions_have_four_distinct_options_and_single_letter_answer(
        self, repo
    ):
        answers = []
        for question in _regular_questions(repo):
            if question.type_code in {"T4", "T5"}:
                assert "（　　）" in question.stem, f"{question.id} 题干缺作答括号"
                assert len(question.options) == 4, f"{question.id} 应有 4 个选项"
                assert all(option.strip() for option in question.options), (
                    f"{question.id} 有空选项"
                )
                assert len(set(question.options)) == 4, f"{question.id} 的选项有重复"
                answer = question.answer.strip()
                assert answer in {"A", "B", "C", "D"}, (
                    f"{question.id} 的答案应为 A–D 中的唯一字母，实际 {question.answer!r}"
                )
                answers.append(answer)
            else:
                assert not question.options, f"{question.id} 不是选择题，不该有 options"
        counts = Counter(answers)
        assert set(counts) == {"A", "B", "C", "D"}, f"选项答案过于集中：{dict(counts)}"
        assert max(counts.values()) - min(counts.values()) <= 1, (
            f"选项答案分布不均：{dict(counts)}"
        )

    def test_multi_blank_answers_join_with_fullwidth_semicolon(self, repo):
        for question in _unit5_questions(repo):
            if not question.answer_blanks:
                continue
            assert question.answer == "；".join(question.answer_blanks), (
                f"{question.id} 的 answer 应为 answer_blanks 用全角「；」连接"
            )

    def test_t1_copy_sentences_are_present_and_complete(self, repo):
        t1 = _special_questions(repo, T1_IDS)
        assert [question.id for question in t1] == T1_IDS
        for question in t1:
            assert question.type_code == "T1"
            assert question.score == 3
            assert question.material_id is None
            assert question.lesson in ALL_LESSONS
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

    def test_t12_questions_and_materials_are_complete(self, repo):
        t12 = _special_questions(repo, T12_IDS)
        assert sorted(question.id for question in t12) == T12_IDS
        for question in t12:
            assert question.type_code == "T12"
            assert question.score == 6
            assert question.lesson in ALL_LESSONS
            assert question.material_id in T12_MATERIAL_IDS
            assert question.material_id in repo.materials
            assert question.answer.strip(), f"{question.id} 缺参考答案"
            assert question.explanation.strip(), f"{question.id} 缺评分要点"
            assert "判断" in question.stem, f"{question.id} 题干应含判断题"
            assert "简答" in question.stem, f"{question.id} 题干应含简答题"
            assert "（1）" in question.stem and "（2）" in question.stem
            assert "（3）" in question.stem
            assert "（1）1 分" in question.explanation
            assert "（2）1 分" in question.explanation
            assert "（3）4 分" in question.explanation

        assert {question.material_id for question in t12} == set(T12_MATERIAL_IDS)

        payload = yaml.safe_load(UNIT5_FILE.read_text(encoding="utf-8"))
        material_ids_in_file = {
            material["id"] for material in payload.get("materials", [])
        }
        assert material_ids_in_file == set(T12_MATERIAL_IDS), "不应有未引用材料"
        used_material_ids = {
            question.material_id
            for question in _unit5_questions(repo)
            if question.material_id is not None
        }
        assert used_material_ids == set(T12_MATERIAL_IDS)

        for material_id in T12_MATERIAL_IDS:
            material = repo.materials[material_id]
            assert (material.title or "").strip(), f"{material_id} 缺标题"
            assert material.body.strip(), f"{material_id} 缺正文"
            assert (material.source_note or "").strip(), f"{material_id} 缺 source_note"

    def test_no_t15_question_in_this_group(self, repo):
        assert [q.id for q in _unit5_questions(repo) if q.type_code == "T15"] == []

    def test_bank_validates_with_zero_errors_and_warnings(self):
        report = validate_repository(load_repository(REPO_ROOT / "data"))
        assert [issue.message for issue in report.errors] == []
        assert [issue.message for issue in report.warnings] == []
        assert [
            issue.message for issue in report.issues if issue.rule == "stem.duplicate"
        ] == []

    def test_review_export_unit5_has_39_approved_rows(self, repo, tmp_path: Path):
        out = tmp_path / "review-unit5.csv"
        outcome = export_drafts(
            repo, out, grade=6, volume=2, unit=5, include_approved=True
        )
        assert outcome.count == 39, f"第五单元应导出 39 行已审题，实际 {outcome.count}"
        rows = csv_io.read_csv(out)
        assert len(rows) == 39
        assert [row["id"] for row in rows] == ALL_IDS
        assert {row["单元"] for row in rows} == {"第5单元"}
        assert (
            export_drafts(
                repo, tmp_path / "drafts.csv", grade=6, volume=2, unit=5
            ).count
            == 0
        )
