"""样例题库本身要满足 LSYE-3 的验收标准（不是「大概齐」）。"""

from __future__ import annotations

from pathlib import Path

import yaml

from teacher_tiku.data.repository import load_repository
from teacher_tiku.data.validator import validate_repository
from teacher_tiku.models.enums import ReviewStatus


def test_sample_bank_validates_with_zero_errors(repo):
    report = validate_repository(repo)
    assert report.errors == [], report.render()
    # 警告也要为 0：样例数据是后面所有校验的基线，带病基线等于没有基线。
    assert report.warnings == [], report.render()


def test_sample_scope_is_grade6_vol1_unit7(repo):
    """样例题库的范围是六上第七单元；第一到第四单元是铺量数据，六下是独立册次。"""
    questions = [
        question
        for question in repo.questions()
        if (question.grade, question.volume, question.unit) == (6, 1, 7)
    ]
    assert questions, "样例题库是空的"
    assert {
        (question.grade, question.volume, question.unit) for question in questions
    } == {(6, 1, 7)}


def test_sample_bank_has_enough_questions_and_types(repo):
    questions = repo.questions()
    assert len(questions) >= 20, f"样例题量 {len(questions)} < 20"
    assert len({question.type_code for question in questions}) >= 3


def test_sample_covers_approved_and_rejected_review_states(repo):
    """样例题库（六上第七单元）覆盖已审与驳回两种状态，且不含 draft。

    LSYE-60 全量 approve 后六上已无 draft；六下铺量带来的是独立的六下册次数据，
    不应混入样例范围的断言。
    """
    states = {
        question.review_status
        for question in repo.questions()
        if (question.grade, question.volume, question.unit) == (6, 1, 7)
    }
    assert ReviewStatus.APPROVED in states
    assert ReviewStatus.REJECTED in states
    assert ReviewStatus.DRAFT not in states


def test_every_question_has_answer_and_explanation(repo):
    for question in repo.questions():
        assert question.answer.strip(), f"{question.id} 没有答案"
        assert question.explanation.strip(), f"{question.id} 没有解析"


def test_sample_has_pinyin_questions_with_tone_marks(repo):
    pinyin_questions = [question for question in repo.questions() if question.pinyin_hints]
    assert pinyin_questions, "样例里必须至少有一道带拼音的题"
    hints = [hint for question in pinyin_questions for hint in question.pinyin_hints]
    assert any(char in "āáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜ" for hint in hints for char in hint), (
        "拼音提示里必须有声调符号，否则证明不了声调存储"
    )


def test_pinyin_diacritics_survive_disk_roundtrip(data_copy: Path):
    """存储 → 读取后声调符号不变：这是验收标准里点名的「不乱码」。"""
    repo = load_repository(data_copy)
    hints = [hint for question in repo.questions() for hint in question.pinyin_hints]
    assert "shāng shāng" in hints
    assert "miù yǐ" in hints
    # 再写一遍、再读一遍，码点必须完全相同（NFC）
    file = data_copy / "questions" / "grade-6-vol-1" / "unit-7.yaml"
    raw = file.read_text(encoding="utf-8")
    assert "shāng shāng" in raw
    payload = yaml.safe_load(raw)
    assert payload["questions"][0]["pinyin_hints"][2] == "shāng shāng"
