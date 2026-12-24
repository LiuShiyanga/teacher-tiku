"""LSYE-51 的验收标准：第五/六/八单元课文→知识点映射 + 第六单元《古诗三首》默写文本。

本单是期末卷铺量的知识库底座，只补映射与固定默写文本，不写题。
测试先于实现（constitution 原则 I）：数据落地前，本文件因第 5/6/8 单元没有映射、
第六单元《古诗三首》没有固定默写文本而红；补完数据后转绿。
"""

from __future__ import annotations

import string
import unicodedata

from teacher_tiku.data.repository import load_repository
from teacher_tiku.data.validator import validate_repository
from tests.test_helpers import REPO_ROOT

# 逐字照录 data/curriculum/grade-6-vol-1.yaml 第 5、6、8 单元的 lessons[].name。
UNIT_LESSONS = {
    5: ("夏天里的成长", "盼", "习作例文"),
    6: ("古诗三首", "只有一个地球", "青山不老", "三黑和土地", "语文园地六"),
    8: (
        "少年闰土",
        "好的故事",
        "我的伯父鲁迅先生",
        "有的人——纪念鲁迅有感",
        "语文园地八",
    ),
}

# 统编版六年级上册《古诗三首》原文（全角标点，逐字照课文）。
UNIT6_POEMS = {
    "浪淘沙（其一）": "九曲黄河万里沙，浪淘风簸自天涯。如今直上银河去，同到牵牛织女家。",
    "江南春": "千里莺啼绿映红，水村山郭酒旗风。南朝四百八十寺，多少楼台烟雨中。",
    "书湖阴先生壁": "茅檐长扫净无苔，花木成畦手自栽。一水护田将绿绕，两山排闼送青来。",
}
UNIT6_DICTATION_IDS = ("d-6-1-6-01", "d-6-1-6-02", "d-6-1-6-03")


def _mapping_entries(repo, unit: int, lesson: str):
    return [
        entry
        for entry in repo.lesson_mapping.mappings
        if (entry.grade, entry.volume, entry.unit, entry.lesson) == (6, 1, unit, lesson)
    ]


def test_curriculum_lessons_for_units_5_6_8_match_the_hardcoded_lists(repo):
    curriculum = repo.curriculum_of(6, 1)
    assert curriculum is not None, "缺 grade-6-vol-1 教材目录"
    for unit, expected in UNIT_LESSONS.items():
        found = curriculum.unit(unit)
        assert found is not None, f"教材目录缺第 {unit} 单元"
        assert found.lesson_names() == list(expected)


def test_lesson_mapping_covers_all_13_lessons_of_units_5_6_8(repo):
    checked = 0
    for unit, lessons in UNIT_LESSONS.items():
        for lesson in lessons:
            entries = _mapping_entries(repo, unit, lesson)
            assert len(entries) == 1, (
                f"第 {unit} 单元《{lesson}》应恰好有 1 条映射，实际 {len(entries)} 条"
            )
            assert entries[0].knowledge_points, (
                f"第 {unit} 单元《{lesson}》的映射知识点为空"
            )
            checked += 1
    assert checked == 13


def test_unit_5_6_8_mapping_knowledge_points_are_all_defined(repo):
    defined = repo.knowledge.ids()
    for unit, lessons in UNIT_LESSONS.items():
        for lesson in lessons:
            entry = _mapping_entries(repo, unit, lesson)[0]
            unknown = sorted(set(entry.knowledge_points) - defined)
            assert unknown == [], (
                f"第 {unit} 单元《{lesson}》映射到未定义的知识点：{unknown}"
            )


def test_mapping_follows_the_lesson_kind_conventions(repo):
    """古诗文默写只挂 wenyan-recite 且只挂古诗文；文言翻译/文意只挂文言文；
    习作例文这类习作板块要挂 writing-narrative。"""
    for unit, lessons in UNIT_LESSONS.items():
        for lesson in lessons:
            points = set(_mapping_entries(repo, unit, lesson)[0].knowledge_points)
            assert "sentence-translate" not in points, (
                f"第 {unit} 单元《{lesson}》不是文言文，不应挂 sentence-translate"
            )
            assert "wenyan-meaning" not in points, (
                f"第 {unit} 单元《{lesson}》不是文言文，不应挂 wenyan-meaning"
            )
            if lesson == "古诗三首":
                assert "wenyan-recite" in points, (
                    "第 6 单元《古诗三首》必须挂 wenyan-recite"
                )
            else:
                assert "wenyan-recite" not in points, (
                    f"第 {unit} 单元《{lesson}》没有固定默写文本，不应挂 wenyan-recite"
                )
    workbook_points = set(_mapping_entries(repo, 5, "习作例文")[0].knowledge_points)
    assert "writing-narrative" in workbook_points, "习作例文应挂 writing-narrative"


def test_unit6_gushi_has_three_dictation_texts(repo):
    texts = [text for text in repo.dictation.texts if text.id in UNIT6_DICTATION_IDS]
    assert [text.id for text in texts] == list(UNIT6_DICTATION_IDS), (
        f"第 6 单元《古诗三首》固定默写文本 id 应为 {UNIT6_DICTATION_IDS}，"
        f"实际 {[text.id for text in texts]}"
    )
    assert [text.title for text in texts] == list(UNIT6_POEMS), (
        "id 顺序应对应《浪淘沙（其一）》《江南春》《书湖阴先生壁》"
    )
    for text in texts:
        assert (text.grade, text.volume, text.unit) == (6, 1, 6)
        note = text.source_note or ""
        assert "统编版六年级上册《古诗三首》" in note, (
            f"{text.id} 的 source_note 要写明出处"
        )
        assert "用字" in note and "标点" in note
        assert text.body.strip(), f"{text.id} 的 body 为空"
        assert text.body == UNIT6_POEMS[text.title], (
            f"{text.id}《{text.title}》的 body 与课文原文不逐字一致"
        )
        assert unicodedata.is_normalized("NFC", text.body)
        assert not any(char in string.punctuation for char in text.body), (
            f"{text.id} 的 body 含半角标点：{text.body!r}"
        )
        assert not any(char.isascii() for char in text.body), (
            f"{text.id} 的 body 含半角字符：{text.body!r}"
        )


def test_new_foundation_data_adds_no_validation_errors_or_warnings():
    report = validate_repository(load_repository(REPO_ROOT / "data"))
    assert [issue.message for issue in report.errors] == []
    assert [issue.message for issue in report.warnings] == []
