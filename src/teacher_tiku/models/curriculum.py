"""教材目录：学段由年级派生，不作为字段存储（ADR 0002 §2）。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from teacher_tiku.models.enums import LessonKind


class Lesson(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    kind: LessonKind = LessonKind.TEXT


class Unit(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unit: int = Field(ge=1, le=99)
    title: str
    lessons: list[Lesson] = Field(default_factory=list)

    def lesson_names(self) -> list[str]:
        return [lesson.name for lesson in self.lessons]


class Curriculum(BaseModel):
    """一册教材的目录。文件名约定 `grade-{grade}-vol-{volume}.yaml`。"""

    model_config = ConfigDict(extra="forbid")

    grade: int = Field(ge=1, le=6)
    volume: int = Field(ge=1, le=2)
    textbook: str = "统编版"
    units: list[Unit] = Field(default_factory=list)

    def unit(self, number: int) -> Unit | None:
        for unit in self.units:
            if unit.unit == number:
                return unit
        return None

    def has_lesson(self, unit: int, lesson: str) -> bool:
        found = self.unit(unit)
        return bool(found and lesson in found.lesson_names())


def stage_of(grade: int) -> str:
    """学段由年级派生：低 1–2 / 中 3–4 / 高 5–6。"""
    if grade <= 2:
        return "low"
    if grade <= 4:
        return "mid"
    return "high"
