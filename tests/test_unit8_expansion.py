"""LSYE-54 的验收标准：期末卷铺量·第八单元（35 道常规题 + 2 道 T15 整本书阅读）。

测试先于实现（constitution 原则 I）：本文件在
`data/questions/grade-6-vol-1/unit-8.yaml` 落地之前应当变红，数据写完后转绿。

覆盖 issue 里写死的验收口径：
- 35 道常规题（g6v1u8-001 … g6v1u8-035）、id 连续，题型配额与难度配比逐类命中；
- 五个板块（少年闰土 / 好的故事 / 我的伯父鲁迅先生 / 有的人 / 语文园地八）全覆盖；
- 常规题只进期末卷（paper_types == [final]），可溯源；
- T2/T3 拼音与 pypinyin 一致（多音字走白名单）、选择题四选项唯一正确、多空用全角「；」；
- T15 整本书阅读 2 道（g6v1u8-036 / g6v1u8-037），各挂本文件 materials 里的材料；
- 整库 validate 0 error / 0 warning，review export --unit 8 导出 37 行已审题。

LSYE-60 按产品主人批复把第 5/6/7/8 单元 148 道待审题全量 approve 后，本文件
改钉这 37 道题为 approved、带 `reviewed_by` / `reviewed_at`，导出需显式
`include_approved=True`。
"""

from __future__ import annotations

from collections import Counter
import unicodedata

import yaml
from pypinyin import Style
from pypinyin import pinyin as _pinyin

from teacher_tiku.data.repository import load_repository
from teacher_tiku.data.validator import normalize_stem, validate_repository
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

UNIT8_PATH = REPO_ROOT / "data" / "questions" / "grade-6-vol-1" / "unit-8.yaml"
REGULAR_IDS = [f"g6v1u8-{number:03d}" for number in range(1, 36)]
T15_IDS = ["g6v1u8-036", "g6v1u8-037"]
ALL_IDS = [*REGULAR_IDS, *T15_IDS]

TYPE_QUOTA = {
    "T2": 8,
    "T3": 2,
    "T4": 9,
    "T5": 5,
    "T6": 4,
    "T8": 4,
    "T9": 1,
    "T10": 1,
    "T11": 1,
}

DIFFICULTY_QUOTA = {Difficulty.EASY: 9, Difficulty.MEDIUM: 17, Difficulty.HARD: 9}

LESSON_MINIMUMS = {
    "少年闰土": 4,
    "好的故事": 3,
    "我的伯父鲁迅先生": 3,
    "有的人——纪念鲁迅有感": 2,
    "语文园地八": 1,
}

MATERIAL_IDS = ["m-g6v1u8-001", "m-g6v1u8-002"]


def _reading_of(word: str) -> str:
    syllables = _pinyin(word.strip(), style=Style.TONE, errors="default")
    return " ".join(item[0] for item in syllables if item and item[0])


def _unit8_questions(repo) -> list:
    allowed = set(ALL_IDS)
    return [question for question in repo.questions() if question.id in allowed]


def _regular_questions(repo) -> list:
    allowed = set(REGULAR_IDS)
    return [question for question in repo.questions() if question.id in allowed]


def _t15_questions(repo) -> list:
    allowed = set(T15_IDS)
    return [question for question in repo.questions() if question.id in allowed]


class TestUnit8Expansion:
    def test_unit8_yaml_exists_with_expected_header(self):
        assert UNIT8_PATH.is_file(), f"缺题库文件：{UNIT8_PATH.relative_to(REPO_ROOT)}"
        payload = yaml.safe_load(UNIT8_PATH.read_text(encoding="utf-8"))
        assert payload["schema_version"] == 1
        assert payload["grade"] == 6
        assert payload["volume"] == 1
        assert payload["unit"] == 8

    def test_regular_35_questions_are_present_with_continuous_ids(self, repo):
        ids = sorted(question.id for question in _regular_questions(repo))
        assert ids == REGULAR_IDS, f"常规题 id 不连续或有缺题：{ids}"

    def test_every_question_belongs_to_grade6_volume1_unit8(self, repo):
        questions = _unit8_questions(repo)
        assert len(questions) == 37, f"第八单元应有 37 道题，实际 {len(questions)} 道"
        for question in questions:
            assert (question.grade, question.volume, question.unit) == (6, 1, 8)
            assert question.lesson in LESSON_MINIMUMS, (
                f"{question.id} 的课文不在第八单元目录里"
            )

    def test_regular_questions_are_final_approved_with_provenance(self, repo):
        questions = _regular_questions(repo)
        assert len(questions) == 35
        for question in questions:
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
        assert counts.get("T7", 0) == 0, "第八单元没有固定默写文本，T7 应为 0"
        assert sum(counts.values()) == 35

    def test_difficulty_ratio_matches_the_plan(self, repo):
        counts = Counter(question.difficulty for question in _regular_questions(repo))
        assert dict(counts) == DIFFICULTY_QUOTA

    def test_five_lessons_are_all_covered_with_minimum_counts(self, repo):
        counts = Counter(question.lesson for question in _regular_questions(repo))
        assert set(counts) == set(LESSON_MINIMUMS), f"课文覆盖不齐：{dict(counts)}"
        for lesson, minimum in LESSON_MINIMUMS.items():
            assert counts[lesson] >= minimum, (
                f"《{lesson}》题量 {counts[lesson]} 少于至少 {minimum} 道"
            )

    def test_regular_knowledge_points_are_subsets_of_the_lesson_mapping(self, repo):
        for question in _regular_questions(repo):
            attached = set(repo.lesson_mapping.of(6, 1, 8, question.lesson))
            assert attached, f"第八单元《{question.lesson}》缺少知识点映射"
            unknown = sorted(set(question.knowledge_points) - attached)
            assert unknown == [], (
                f"{question.id}（{question.lesson}）的知识点不在课文映射里：{unknown}"
            )

    def test_t2_t3_pinyin_hints_blanks_and_pypinyin_are_consistent(self, repo):
        for question in _regular_questions(repo):
            if question.type_code not in {"T2", "T3"}:
                continue
            assert question.answer_blanks, f"{question.id} 缺 answer_blanks"
            assert question.pinyin_hints, f"{question.id} 缺 pinyin_hints"
            assert len(question.pinyin_hints) == len(question.answer_blanks), (
                f"{question.id} 的 pinyin_hints 与 answer_blanks 条数不一致"
            )
            if question.type_code == "T2":
                assert len(question.answer_blanks) == 6, f"{question.id} 应考 6 个词语"
            else:
                assert 2 <= len(question.answer_blanks) <= 3, (
                    f"{question.id} 的 T3 应有 2–3 个空"
                )
            assert question.answer == "；".join(question.answer_blanks), (
                f"{question.id} 的 answer 应用全角「；」连接 answer_blanks"
            )
            for hint, word in zip(
                question.pinyin_hints, question.answer_blanks, strict=True
            ):
                actual = _reading_of(word)
                assert normalize_pinyin(actual) == normalize_pinyin(hint) or (
                    repo.pinyin_whitelist.allows(word, hint)
                ), f"{question.id}「{word}」标注 {hint!r}，pypinyin 读 {actual!r}"
                assert unicodedata.is_normalized("NFC", hint)

    def test_choice_questions_have_four_unique_options_and_a_valid_answer(self, repo):
        for question in _regular_questions(repo):
            if question.type_code not in {"T4", "T5"}:
                assert question.options == [], f"{question.id} 不是选择题却带了 options"
                continue
            assert len(question.options) == 4, f"{question.id} 应有 4 个选项"
            assert len({option.strip() for option in question.options}) == 4, (
                f"{question.id} 的选项有重复"
            )
            assert "（　　）" in question.stem, f"{question.id} 题干缺作答括号"
            assert question.answer.strip().upper() in {"A", "B", "C", "D"}, (
                f"{question.id} 的答案应是选项字母"
            )

    def test_choice_answer_letters_are_distributed_evenly(self, repo):
        counts = Counter(
            question.answer.strip().upper()
            for question in _regular_questions(repo)
            if question.type_code in {"T4", "T5"}
        )
        assert set(counts) == {"A", "B", "C", "D"}, (
            f"答案字母没有覆盖 A–D：{dict(counts)}"
        )
        assert min(counts.values()) >= 3, f"正确答案分布过于集中：{dict(counts)}"
        assert max(counts.values()) - min(counts.values()) <= 1, (
            f"正确答案分布不够均匀：{dict(counts)}"
        )

    def test_multi_blank_answers_use_full_width_semicolon(self, repo):
        for question in _unit8_questions(repo):
            if question.answer_blanks:
                assert question.answer == "；".join(question.answer_blanks), (
                    f"{question.id} 的 answer 与 answer_blanks 不一致"
                )

    def test_t15_questions_and_materials_are_wired(self, repo):
        payload = yaml.safe_load(UNIT8_PATH.read_text(encoding="utf-8"))
        materials = payload.get("materials") or []
        assert [material["id"] for material in materials] == MATERIAL_IDS

        questions = _t15_questions(repo)
        assert sorted(question.id for question in questions) == T15_IDS
        referenced = [question.material_id for question in questions]
        assert sorted(referenced) == MATERIAL_IDS, (
            "两道 T15 应各自引用一份材料，且无未引用材料"
        )
        assert len(set(referenced)) == 2

        for question in questions:
            assert question.type_code == "T15"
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
            assert question.generated_at is not None
            assert question.material_id in repo.materials
            material = repo.materials[question.material_id]
            assert material.body.strip(), f"{question.id} 的材料正文为空"
            assert (material.source_note or "").strip(), (
                f"{question.id} 的材料缺 source_note"
            )
            assert unicodedata.is_normalized("NFC", material.body)
            assert question.answer.strip() and question.explanation.strip()
            attached = set(repo.lesson_mapping.of(6, 1, 8, question.lesson))
            assert set(question.knowledge_points) <= attached, (
                f"{question.id} 的知识点不在《{question.lesson}》映射里"
            )
            for marker in ("（1）", "（2）", "（3）"):
                assert marker in question.stem, f"{question.id} 题干缺小问 {marker}"
            assert "（4）" not in question.stem, f"{question.id} 只应有 3 个小问"

    def test_bank_validates_with_zero_errors_and_warnings(self):
        report = validate_repository(load_repository(REPO_ROOT / "data"))
        assert [issue.message for issue in report.errors] == []
        assert [issue.message for issue in report.warnings] == []

    def test_no_duplicate_stems_in_unit8(self, repo):
        report = validate_repository(repo)
        duplicates = [
            issue for issue in report.issues if issue.rule == "stem.duplicate"
        ]
        assert duplicates == []
        stems = [normalize_stem(question.stem) for question in _unit8_questions(repo)]
        assert len(stems) == len(set(stems))

    def test_review_export_for_unit8_has_37_approved_rows(self, repo, tmp_path):
        # LSYE-60 之后第八单元已无 draft，导出要显式带上 approved 才能回到 37 行；
        # 这条测的是「列冻结 + BOM/CRLF」，不是「还剩多少待审」。
        out = tmp_path / "review-unit8.csv"
        outcome = export_drafts(
            repo, out, grade=6, volume=1, unit=8, include_approved=True
        )
        assert outcome.count == 37, (
            f"第八单元已审 CSV 应为 37 行，实际 {outcome.count} 行"
        )
        rows = csv_io.read_csv(out)
        assert len(rows) == 37
        assert [row["id"] for row in rows] == sorted(ALL_IDS)
        assert {row["单元"] for row in rows} == {"第8单元"}
        assert (
            export_drafts(repo, tmp_path / "drafts.csv", grade=6, volume=1, unit=8).count
            == 0
        )
