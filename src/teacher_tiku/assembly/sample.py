"""固定样例试卷的组卷：`SamplePaper` → `Paper`，顺序固定（不筛选、不打乱）。

同一份 `SamplePaper` 永远得到同一份 `Paper`，这是「两次生成文本一致」的前提（spec FR-005）。
"""

from __future__ import annotations

from teacher_tiku.assembly.numbering import chinese_number
from teacher_tiku.models.paper import Paper, PaperSection, SamplePaper


def assemble_sample_paper(sample: SamplePaper) -> Paper:
    """把样例数据组装成可渲染的 `Paper`，大题与小题都保持数据里的顺序。"""
    sections: list[PaperSection] = []
    for index, sample_section in enumerate(sample.sections, start=1):
        sections.append(
            PaperSection(
                number=chinese_number(index),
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
