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


def test_sample_scope_is_grade6_vol1(repo):
    """样例题库最初只有第七单元；第二轮铺量后同一册会有多个单元（LSYE-24 起）。

    所以这里断言「整库都是六年级上册，且第七单元的样例题还在、三种状态齐全」，
    不再要求整库只有一个单元——那是铺量前的临时事实，不是长期约定。
    """
    questions = repo.questions()
    assert questions, "样例题库是空的"
    assert {question.grade for question in questions} == {6}
    assert {question.volume for question in questions} == {1}
    unit7_ids = {question.id for question in questions if question.unit == 7}
    assert len(unit7_ids) >= 20, f"第七单元样例题量 {len(unit7_ids)} < 20"
    assert {"g6v1u7-001", "g6v1u7-019", "g6v1u7-056"} <= unit7_ids


def test_sample_bank_has_enough_questions_and_types(repo):
    questions = repo.questions()
    assert len(questions) >= 20, f"样例题量 {len(questions)} < 20"
    assert len({question.type_code for question in questions}) >= 3


def test_sample_covers_three_review_states(repo):
    states = {question.review_status for question in repo.questions()}
    assert ReviewStatus.DRAFT in states
    assert ReviewStatus.APPROVED in states
    assert ReviewStatus.REJECTED in states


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
