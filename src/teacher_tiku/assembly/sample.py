"""固定样例试卷的组卷：`SamplePaper` → `Paper`，顺序固定（不筛选、不打乱）。

同一份 `SamplePaper` 永远得到同一份 `Paper`，这是「两次生成文本一致」的前提（spec FR-005）。
"""

from __future__ import annotations

from teacher_tiku.models.paper import Paper, PaperSection, SamplePaper

# 大题序号：中文数字，最多支持到二十（样例卷只有 3 个大题）。
_CN_DIGITS = "零一二三四五六七八九"


def _chinese_number(value: int) -> str:
    """1 → 一，10 → 十，12 → 十二，20 → 二十。"""
    if value < 0:
        raise ValueError(f"大题序号不能是负数：{value}")
    if value < 10:
        return _CN_DIGITS[value]
    if value == 10:
        return "十"
    if value < 20:
        return "十" + _CN_DIGITS[value % 10]
    tens, ones = divmod(value, 10)
    if ones == 0:
        return _CN_DIGITS[tens] + "十"
    return _CN_DIGITS[tens] + "十" + _CN_DIGITS[ones]


def assemble_sample_paper(sample: SamplePaper) -> Paper:
    """把样例数据组装成可渲染的 `Paper`，大题与小题都保持数据里的顺序。"""
    sections: list[PaperSection] = []
    for index, sample_section in enumerate(sample.sections, start=1):
        sections.append(
            PaperSection(
                number=_chinese_number(index),
                title=sample_section.title,
                instruction=sample_section.instruction,
                questions=list(sample_section.questions),
            )
        )
    return Paper(
        schema_version=sample.schema_version,
        title=sample.title,
        grade=sample.grade,
        unit=sample.unit,
        notice=sample.notice,
        total_score=sample.total_score,
        sections=sections,
    )
