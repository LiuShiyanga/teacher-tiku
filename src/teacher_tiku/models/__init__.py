"""纯数据结构（pydantic）：教材目录、知识点、题目、试卷结构。

本包不做 IO、不依赖 Word；读取与校验见 `teacher_tiku.data`。
"""

from __future__ import annotations

from teacher_tiku.models.paper import (
    SCHEMA_VERSION,
    AnswerArea,
    Paper,
    PaperSection,
    Question,
    SamplePaper,
    SampleSection,
)

__all__ = [
    "SCHEMA_VERSION",
    "AnswerArea",
    "Paper",
    "PaperSection",
    "Question",
    "SamplePaper",
    "SampleSection",
]
