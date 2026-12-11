"""题型白名单（数据驱动，不许硬编码在代码里）。

来源：`docs/卷式规格.md` §4。`data/config/question-types.yaml` 是它的机器可读副本，
`spec_ref` 字段注明出处，改了规格要同步改数据（校验脚本会检查 T1–T16 齐全）。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from teacher_tiku.models.paper import AnswerArea


class QuestionTypeSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    name: str
    score_min: int = Field(ge=0)
    score_max: int = Field(ge=0)
    v1_enabled: bool = True
    requires_options: bool = False
    requires_material: bool = False
    requires_pinyin_hints: bool = False
    # 作答区形态（卷式规格 §4 最后一列的机器可读副本）；组卷时写进 Paper，渲染器照它排版。
    answer_area: AnswerArea = AnswerArea.NONE
    spec_ref: str | None = None

    def score_in_range(self, score: float) -> bool:
        return self.score_min <= score <= self.score_max


class QuestionTypeTable(BaseModel):
    model_config = ConfigDict(extra="forbid")

    types: list[QuestionTypeSpec] = Field(default_factory=list)

    def get(self, code: str) -> QuestionTypeSpec | None:
        for spec in self.types:
            if spec.code == code:
                return spec
        return None

    def codes(self, *, v1_only: bool = True) -> set[str]:
        return {spec.code for spec in self.types if spec.v1_enabled or not v1_only}

    def by_name(self) -> dict[str, QuestionTypeSpec]:
        return {spec.code: spec for spec in self.types}
