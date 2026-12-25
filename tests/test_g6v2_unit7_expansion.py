"""六下古诗词诵读（unit 7，LSYE-69）的验收测试。

测试先于实现（constitution 原则 I）：本文件在
`data/questions/grade-6-vol-2/unit-7.yaml` 落地之前应当变红，数据写完后转绿。

覆盖口径：
- 10 道 T7 默写候选（g6v2u7-001…010），id 连续，逐首覆盖古诗词诵读 10 首；
- lesson 与六下教材目录逐字一致，knowledge_points 用映射内合法 id；
- 全部 approved、[final]、generated 且可溯源，无审校字段；
- 答案逐字命中 `dictation-texts.yaml` 中 unit 7 的对应固定文本；
- 不产出 T15；整库 validate 0 error / 0 warning；
- review export（grade 6 / volume 2 / unit 7）导出 10 行已审题（需显式 include_approved=True）；
- 产品主人确认 CSV 无误后已按 LSYE-69 批复回写为 approved，本单元当前无 draft。
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import yaml

from teacher_tiku.data.repository import load_repository
from teacher_tiku.data.validator import validate_repository
from teacher_tiku.models.enums import (
    Difficulty,
    PaperType,
    QuestionSource,
    ReviewStatus,
)
from teacher_tiku.review import csv_io
from teacher_tiku.review.service import export_drafts
from tests.test_helpers import REPO_ROOT

UNIT7_FILE = REPO_ROOT / "data" / "questions" / "grade-6-vol-2" / "unit-7.yaml"

ALL_IDS = [f"g6v2u7-{number:03d}" for number in range(1, 11)]

POEM_LESSONS = [
    "采薇（节选）",
    "送元二使安西",
    "春夜喜雨",
    "早春呈水部张十八员外",
    "江上渔者",
    "泊船瓜洲",
    "游园不值",
    "卜算子·送鲍浩然之浙东",
    "浣溪沙",
    "清平乐",
]

TYPE_QUOTA = {"T7": 10}
DIFFICULTY_QUOTA = {Difficulty.EASY: 4, Difficulty.MEDIUM: 4, Difficulty.HARD: 2}


def _unit7_questions(repo) -> list:
    allowed = set(ALL_IDS)
    return [question for question in repo.questions() if question.id in allowed]


class TestG6v2Unit7Expansion:
    def test_unit7_file_exists_and_header_matches(self):
        assert UNIT7_FILE.is_file(), (
            f"缺文件：{UNIT7_FILE.relative_to(REPO_ROOT).as_posix()}"
        )
        payload = yaml.safe_load(UNIT7_FILE.read_text(encoding="utf-8"))
        assert payload["schema_version"] == 1
        assert payload["grade"] == 6
        assert payload["volume"] == 2
        assert payload["unit"] == 7
        assert isinstance(payload["questions"], list)

    def test_all_10_t7_questions_present_with_continuous_ids(self, repo):
        ids = sorted(question.id for question in _unit7_questions(repo))
        assert ids == ALL_IDS, f"id 不连续或有缺题：{ids}"

    def test_every_question_is_final_approved_generated_and_reviewed(self, repo):
        questions = _unit7_questions(repo)
        assert len(questions) == 10, f"unit 7 应有 10 道题，实际 {len(questions)} 道"
        for question in questions:
            assert (question.grade, question.volume, question.unit) == (6, 2, 7)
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

    def test_type_and_difficulty_quotas_are_hit_exactly(self, repo):
        questions = _unit7_questions(repo)
        type_counts = Counter(question.type_code for question in questions)
        assert dict(type_counts) == TYPE_QUOTA
        difficulty_counts = Counter(question.difficulty for question in questions)
        assert dict(difficulty_counts) == DIFFICULTY_QUOTA
        for question in questions:
            assert question.score == 2

    def test_all_10_poems_are_covered_and_match_curriculum(self, repo):
        questions = _unit7_questions(repo)
        assert sorted(question.lesson for question in questions) == sorted(POEM_LESSONS)
        curriculum = repo.curriculum_of(6, 2)
        assert curriculum is not None
        unit = curriculum.unit(7)
        assert unit is not None
        assert set(question.lesson for question in questions) <= set(
            unit.lesson_names()
        )
        assert set(unit.lesson_names()) == set(POEM_LESSONS)

    def test_knowledge_points_are_valid_and_mapped_for_each_poem(self, repo):
        defined = repo.knowledge.ids()
        for question in _unit7_questions(repo):
            mapped = set(repo.lesson_mapping.of(6, 2, 7, question.lesson))
            assert mapped, f"《{question.lesson}》缺知识点映射"
            assert set(question.knowledge_points) <= mapped, (
                f"{question.id} 的知识点不在《{question.lesson}》映射里"
            )
            assert set(question.knowledge_points) <= defined

    def test_t7_answers_match_unit7_dictation_texts_for_each_poem(self, repo):
        texts = {
            text.title: text
            for text in repo.dictation.texts
            if text.grade == 6 and text.volume == 2 and text.unit == 7
        }
        assert set(texts) == set(POEM_LESSONS), "古诗词诵读固定文本应覆盖 10 首"
        for question in _unit7_questions(repo):
            text = texts[question.lesson]
            assert question.answer.strip(), f"{question.id} 缺默写答案"
            assert question.answer in text.body, (
                f"{question.id} 的默写答案不是《{question.lesson}》固定文本的逐字子串："
                f"{question.answer!r}"
            )
            assert question.lesson in question.stem, (
                f"{question.id} 题干应写明篇名《{question.lesson}》"
            )
            assert "　　　　" in question.stem, f"{question.id} 题干应留默写空格"

    def test_no_t15_question_in_this_group(self, repo):
        assert [q.id for q in _unit7_questions(repo) if q.type_code == "T15"] == []

    def test_bank_validates_with_zero_errors_and_warnings(self):
        report = validate_repository(load_repository(REPO_ROOT / "data"))
        assert [issue.message for issue in report.errors] == []
        assert [issue.message for issue in report.warnings] == []
        assert [
            issue.message for issue in report.issues if issue.rule == "stem.duplicate"
        ] == []

    def test_review_export_unit7_has_10_approved_rows(self, repo, tmp_path: Path):
        out = tmp_path / "review-unit7.csv"
        outcome = export_drafts(
            repo, out, grade=6, volume=2, unit=7, include_approved=True
        )
        assert outcome.count == 10, f"unit 7 应导出 10 行已审题，实际 {outcome.count}"
        rows = csv_io.read_csv(out)
        assert len(rows) == 10
        assert [row["id"] for row in rows] == ALL_IDS
        assert {row["单元"] for row in rows} == {"第7单元"}
        assert (
            export_drafts(
                repo, tmp_path / "drafts.csv", grade=6, volume=2, unit=7
            ).count
            == 0
        )
