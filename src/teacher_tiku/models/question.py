"""题目与阅读材料模型（ADR 0002 §3 / §6）。

这里只做**结构与类型**约束；内容类规则（答案非空、选项自洽、默写逐字命中……）
放在 `teacher_tiku.data.checks`，因为它们既要在 `validate` 里跑，也要在
`review apply` 时单独重跑，并且要产出可读的错误列表而不是抛异常。
"""

from __future__ import annotations

import datetime as _dt
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

from teacher_tiku.models.enums import (
    Difficulty,
    PaperType,
    QuestionSource,
    ReviewStatus,
)

QUESTION_ID_RE = re.compile(r"^g[1-6]v[12]u\d{1,2}-\d{3}$")
MATERIAL_ID_RE = re.compile(r"^m-g[1-6]v[12]u\d{1,2}-\d{3}$")


class GeneratedBy(BaseModel):
    """生成题必须能追到「哪个模型 + 哪版提示词」（ADR 0002 §3）。"""

    model_config = ConfigDict(extra="forbid")

    model: str
    prompt_version: str


class Material(BaseModel):
    """T12–T15 的阅读材料。材料不重复印在每道小题上，所以与题目分开存。"""

    model_config = ConfigDict(extra="forbid")

    id: str
    title: str | None = None
    body: str
    source_note: str | None = None

    @field_validator("id")
    @classmethod
    def _check_id(cls, value: str) -> str:
        if not MATERIAL_ID_RE.match(value):
            raise ValueError(f"材料 id 格式非法：{value!r}，应形如 m-g6v1u7-001")
        return value


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    grade: int = Field(ge=1, le=6)
    volume: int = Field(ge=1, le=2)
    unit: int = Field(ge=1, le=99)
    lesson: str
    paper_types: list[PaperType] = Field(min_length=1)
    type_code: str
    knowledge_points: list[str] = Field(min_length=1)
    stem: str
    options: list[str] = Field(default_factory=list)
    material_id: str | None = None
    answer: str
    answer_blanks: list[str] = Field(default_factory=list)
    pinyin_hints: list[str] = Field(default_factory=list)
    explanation: str
    difficulty: Difficulty
    score: int = Field(ge=0)
    source: QuestionSource
    review_status: ReviewStatus
    reviewed_by: str | None = None
    reviewed_at: _dt.date | None = None
    review_note: str | None = None
    generated_by: GeneratedBy | None = None
    generated_at: _dt.datetime | None = None
    created_at: _dt.date | None = None

    @field_validator("id")
    @classmethod
    def _check_id(cls, value: str) -> str:
        if not QUESTION_ID_RE.match(value):
            raise ValueError(f"题目 id 格式非法：{value!r}，应形如 g6v1u7-001")
        return value

    @field_validator("type_code")
    @classmethod
    def _check_type_code(cls, value: str) -> str:
        if not value.startswith("T") or not value[1:].isdigit():
            raise ValueError(f"题型编码格式非法：{value!r}，应形如 T4")
        return value

    # --- 供测试与导出复用的便捷视图 -------------------------------------

    def options_for_display(self) -> list[str]:
        """选项带 A./B. 前缀，供 CSV 与渲染层使用（库里的 options 不带前缀）。"""
        letters = "ABCDEFGH"
        return [f"{letters[i]}.{text}" for i, text in enumerate(self.options)]

    def is_choice(self) -> bool:
        return bool(self.options)
