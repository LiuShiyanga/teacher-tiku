"""纯数据结构（pydantic）：教材目录、知识点、题型白名单、题目与材料、试卷结构。

本包无 IO、无 Word 依赖（ADR 0001 §6）。
"""

from __future__ import annotations

from teacher_tiku.models.bank import QuestionBankFile
from teacher_tiku.models.curriculum import Curriculum, Lesson, Unit, stage_of
from teacher_tiku.models.enums import (
    Difficulty,
    KnowledgeCategory,
    LessonKind,
    PaperType,
    QuestionSource,
    ReviewStatus,
    Severity,
)
from teacher_tiku.models.knowledge import (
    KnowledgePoint,
    KnowledgePoints,
    LessonKnowledge,
    LessonMapping,
)
# 两套模型各有 Question：题库的题（`models.question`）与试卷结构里的题（`models.paper`）。
# 包级 `Question` 指向题库那套（业务代码都走它）；试卷结构的题显式导成 `PaperQuestion`，
# 渲染层按需从 `teacher_tiku.models.paper` 直接导入。
from teacher_tiku.models.paper import Question as PaperQuestion
from teacher_tiku.models.paper import (
    SCHEMA_VERSION,
    AnswerArea,
    Paper,
    PaperMaterial,
    PaperSection,
    SamplePaper,
    SampleSection,
)
from teacher_tiku.models.question import GeneratedBy, Material, Question
from teacher_tiku.models.question_types import QuestionTypeSpec, QuestionTypeTable

__all__ = [
    "Curriculum",
    "Difficulty",
    "GeneratedBy",
    "KnowledgeCategory",
    "KnowledgePoint",
    "KnowledgePoints",
    "Lesson",
    "LessonKind",
    "LessonKnowledge",
    "LessonMapping",
    "Material",
    "Paper",
    "PaperMaterial",
    "PaperQuestion",
    "PaperSection",
    "PaperType",
    "Question",
    "QuestionBankFile",
    "QuestionSource",
    "QuestionTypeSpec",
    "QuestionTypeTable",
    "ReviewStatus",
    "SCHEMA_VERSION",
    "SamplePaper",
    "SampleSection",
    "Severity",
    "Unit",
    "AnswerArea",
    "stage_of",
]
