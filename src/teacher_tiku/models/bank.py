"""一个单元题库文件的磁盘格式（ADR 0002 §8）。

文件头重复 `grade / volume / unit` 不是冗余：它让「把题目粘到错文件」这种
最常见的编辑事故在加载时就被发现（见 `data.loader` 的一致性检查）。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from teacher_tiku.models.question import Material, Question


class QuestionBankFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int = 1
    grade: int = Field(ge=1, le=6)
    volume: int = Field(ge=1, le=2)
    unit: int = Field(ge=1, le=99)
    materials: list[Material] = Field(default_factory=list)
    questions: list[Question] = Field(default_factory=list)

    def material_ids(self) -> set[str]:
        return {material.id for material in self.materials}

    def material(self, material_id: str) -> Material | None:
        for material in self.materials:
            if material.id == material_id:
                return material
        return None
