"""试卷数据结构。

本模块只有纯数据（pydantic），没有 IO、没有 Word：数据从 YAML 来（`teacher_tiku.data`），
组卷在 `teacher_tiku.assembly`，排版在 `teacher_tiku.render`。
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

# 试卷结构版本；渲染器只认结构，不认业务规则（ADR 0001 §6 规则 3）。
SCHEMA_VERSION = 1


class AnswerArea(StrEnum):
    """作答区（格线）类型。

    田字格 / 米字格 / 四线三格的术语以 AGENTS.md 与 ADR 0001 §3.1 为准。
    """

    NONE = "none"
    LINE = "line"  # 答题横线：单行表格下边框（ADR 0001 §8.1 R6：空格下划线在 Word/WPS 会断）
    TIANZIGE = "tianzige"  # 田字格：2×2 表格 + insideH/insideV，无对角线
    MIZIGE = (
        "mizige"  # 米字格：田字格 + 两条整格对角线（本 feature 不渲染，结构留待后续）
    )
    PINYIN_GRID = "pinyin-grid"  # 四线三格：4 行等高、3 段等距


class _StrictModel(BaseModel):
    """所有数据模型共用的配置：未知字段直接报错，字符串去首尾空白。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Question(_StrictModel):
    """一道小题。字段名用英文，值可以是中文。"""

    number: int = Field(ge=1, description="题号，卷面顺序号")
    stem: str = Field(min_length=1, description="题干（卷面显示的内容）")
    answer: str = Field(min_length=1, description="答案，只有答案版会渲染")
    question_type: str = Field(min_length=1, description="题型，例如「看拼音写词语」")
    answer_area: AnswerArea = AnswerArea.NONE
    score: float = Field(ge=0, description="本题分值")


class SampleSection(_StrictModel):
    """样例数据里的一个大题（不带「一、二、三」序号，序号在组卷时生成）。"""

    title: str = Field(min_length=1)
    instruction: str = ""
    questions: list[Question] = Field(min_length=1)


class SamplePaper(_StrictModel):
    """`data/samples/sample-paper.yaml` 的结构：固定样例试卷。"""

    schema_version: int = SCHEMA_VERSION
    title: str = Field(min_length=1)
    grade: str = Field(min_length=1, description="年级册次，例如「三年级上册」")
    unit: str = Field(min_length=1, description="单元，例如「第二单元」")
    notice: str = Field(default="", description="卷头提示，例如「样例，非真题」")
    sections: list[SampleSection] = Field(min_length=1)

    @property
    def total_score(self) -> float:
        return round(
            sum(
                question.score
                for section in self.sections
                for question in section.questions
            ),
            2,
        )


class PaperSection(_StrictModel):
    """可渲染的大题：序号已生成（「一」/「二」/「三」）。"""

    number: str = Field(min_length=1)
    title: str = Field(min_length=1)
    instruction: str = ""
    questions: list[Question] = Field(min_length=1)


class Paper(_StrictModel):
    """可渲染的试卷结构；`Paper` 与答案解析版共用同一份数据（ADR 0001 §6 规则 1）。"""

    schema_version: int = SCHEMA_VERSION
    title: str
    grade: str
    unit: str
    notice: str = ""
    total_score: float = Field(ge=0)
    sections: list[PaperSection] = Field(min_length=1)

    @property
    def question_count(self) -> int:
        return sum(len(section.questions) for section in self.sections)
