"""六下《匆匆》《为人民服务》知识点映射补挂 wenyan-recite（LSYE-77）。

验收口径：
- 第三单元《匆匆》、第四单元《为人民服务》的课文映射包含 `wenyan-recite`；
- 两课原有 7 个知识点一个不少（只追加，不替换/删除）；
- 两课的固定默写文本条目仍存在（补挂映射的前提未被误删）；
- 整库 validate 无 error / warning。
"""

from __future__ import annotations

import pytest

from teacher_tiku.data.repository import load_repository
from teacher_tiku.data.validator import validate_repository
from tests.test_helpers import DATA_SRC

RECITE_LESSONS = [
    pytest.param(3, "匆匆", "d-6-2-3-01", id="unit3-congcong"),
    pytest.param(4, "为人民服务", "d-6-2-4-04", id="unit4-wei-ren-min-fu-wu"),
]

ORIGINAL_KNOWLEDGE_POINTS = [
    "pinyin-tone",
    "char-write",
    "word-meaning",
    "idiom-usage",
    "sentence-imitate",
    "read-extract",
    "read-infer",
]


@pytest.mark.parametrize(("unit", "lesson", "dictation_id"), RECITE_LESSONS)
def test_recite_lesson_mapping_includes_wenyan_recite(
    repo, unit, lesson, dictation_id
):
    """红：补挂前两课映射缺 wenyan-recite，本测试失败。"""
    mapped = repo.lesson_mapping.of(6, 2, unit, lesson)
    assert "wenyan-recite" in mapped, (
        f"六下第 {unit} 单元《{lesson}》的课文映射应包含 wenyan-recite，"
        f"当前为 {mapped}"
    )


@pytest.mark.parametrize(("unit", "lesson", "dictation_id"), RECITE_LESSONS)
def test_recite_lesson_mapping_keeps_all_original_knowledge_points(
    repo, unit, lesson, dictation_id
):
    mapped = repo.lesson_mapping.of(6, 2, unit, lesson)
    missing = [
        point for point in ORIGINAL_KNOWLEDGE_POINTS if point not in mapped
    ]
    assert missing == [], (
        f"六下第 {unit} 单元《{lesson}》原有知识点被替换/删除：缺少 {missing}"
    )
    assert len(mapped) == len(set(mapped)), (
        f"六下第 {unit} 单元《{lesson}》映射出现重复知识点：{mapped}"
    )


@pytest.mark.parametrize(("unit", "lesson", "dictation_id"), RECITE_LESSONS)
def test_recite_dictation_texts_remain_available(repo, unit, lesson, dictation_id):
    matches = [
        text
        for text in repo.dictation.texts
        if text.grade == 6
        and text.volume == 2
        and text.unit == unit
        and text.id == dictation_id
    ]
    assert len(matches) == 1, (
        f"六下第 {unit} 单元《{lesson}》的固定默写文本 {dictation_id} 应仍存在且唯一"
    )
    text = matches[0]
    assert text.title == lesson, (
        f"固定默写文本 {dictation_id} 的 title 应为 {lesson!r}，当前为 {text.title!r}"
    )
    assert text.body.strip(), f"固定默写文本 {dictation_id} 的正文为空"


def test_g6v2_recite_mapping_validates_with_zero_errors_or_warnings():
    report = validate_repository(load_repository(DATA_SRC))
    assert [issue.message for issue in report.errors] == []
    assert [issue.message for issue in report.warnings] == []
