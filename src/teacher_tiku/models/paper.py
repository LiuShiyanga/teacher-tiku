"""试卷数据结构。

本模块只有纯数据（pydantic），没有 IO、没有 Word：数据从 YAML 来（`teacher_tiku.data`），
组卷在 `teacher_tiku.assembly`，排版在 `teacher_tiku.render`。
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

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
    ESSAY_GRID = "essay-grid"  # 作文格（卷式规格 §7.5）：render/ 排 20 列 × 19 行


class _StrictModel(BaseModel):
    """所有数据模型共用的配置：未知字段直接报错，字符串去首尾空白。"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Question(_StrictModel):
    """一道小题。字段名用英文，值可以是中文。"""

    number: int = Field(ge=1, description="题号，卷面顺序号")
    stem: str = Field(min_length=1, description="题干（卷面显示的内容）")
    answer: str = Field(min_length=1, description="答案，只有答案版会渲染")
    explanation: str = Field(
        default="",
        description=(
            "解析（独立答案文件渲染，feature 006 起由组卷/换题从题库带出）；"
            "旧 Paper JSON 没有该字段时为空串，答案文件只显示答案、不丢题"
        ),
    )
    question_type: str = Field(min_length=1, description="题型，例如「看拼音写词语」")
    answer_area: AnswerArea = AnswerArea.NONE
    score: float = Field(ge=0, description="本题分值")
    type_code: str = Field(
        default="",
        description="题型编码（T1–T16，组卷产出才有）；渲染器按编码决定作答区行数与拼音块",
    )
    options: list[str] = Field(
        default_factory=list,
        description="选择题选项，已带 A./B. 前缀；非选择题为空（卷式规格 §6 选项列）",
    )
    source_id: str | None = Field(
        default=None,
        description="题库题目 id（组卷产出才有；样例卷没有）。用于溯源与查重，不参与排版",
    )
    material_id: str | None = Field(
        default=None,
        description=(
            "阅读材料的 id（T12–T15 才有）：指向同一部分 `PaperSection.materials` 里的一条。"
            "材料正文只存在材料对象里，小题只带 id，避免同一段正文重复、两份口径。"
        ),
    )
    answer_blanks: list[str] = Field(
        default_factory=list,
        description=(
            "T2/T3 的填空词，来自题库 `answer_blanks`；渲染器按每个词的字数留田字格"
            "（卷式规格 §4 T2）。非填空题为空。"
        ),
    )
    pinyin_hints: list[str] = Field(
        default_factory=list,
        description=(
            "T2/T3 每个空上方的拼音，来自题库 `pinyin_hints`，与 `answer_blanks` 一一对应。"
            "渲染时逐音节印在对应田字格正上方（卷式规格 §7.2 拼音位置）。"
        ),
    )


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


class PaperMaterial(_StrictModel):
    """卷面上的阅读材料（T12–T15）：正文只在本对象里存一份。

    与题库的 `teacher_tiku.models.question.Material` 同构，但只保留排版需要的字段：
    材料正文进卷面（feature 004），题库侧的出处/版权说明（`source_note`）不上卷面。
    """

    id: str = Field(min_length=1, description="材料 id，与题库一致，如 m-g6v1u2-001")
    title: str | None = Field(default=None, description="材料标题（可空），卷面上加粗")
    body: str = Field(min_length=1, description="材料正文（原样进卷面）")


class PaperSection(_StrictModel):
    """可渲染的大题：序号已生成（「一」/「二」/「三」）。"""

    number: str = Field(min_length=1)
    title: str = Field(min_length=1)
    instruction: str = ""
    materials: list[PaperMaterial] = Field(
        default_factory=list,
        description=(
            "本部分的阅读材料，按首次引用顺序排列；正文只存一份。"
            "同一材料下多道小题时，渲染器只输出一次，排在该材料第一道小题之前。"
        ),
    )
    questions: list[Question] = Field(min_length=1)

    @model_validator(mode="after")
    def _check_materials(self) -> PaperSection:
        """材料 id 不重复；小题引用的材料必须在本部分里（悬空即报错，不静默丢）。"""
        ids = [material.id for material in self.materials]
        duplicates = sorted({item for item in ids if ids.count(item) > 1})
        if duplicates:
            raise ValueError(f"同一部分里材料 id 重复：{'、'.join(duplicates)}")
        known = set(ids)
        dangling = sorted(
            {
                question.material_id
                for question in self.questions
                if question.material_id and question.material_id not in known
            }
        )
        if dangling:
            raise ValueError(
                f"小题引用的材料不在本部分 materials 里：{'、'.join(dangling)}"
            )
        return self


class Paper(_StrictModel):
    """可渲染的试卷结构；`Paper` 与答案解析版共用同一份数据（ADR 0001 §6 规则 1）。"""

    schema_version: int = SCHEMA_VERSION
    title: str
    grade: str
    unit: str
    notice: str = ""
    total_score: float = Field(ge=0)
    seed: int | None = Field(
        default=None, description="组卷用的随机种子；给了种子就能逐字节复现同一份卷"
    )
    exam: str = Field(default="", description="卷型（midterm / final）；样例卷为空")
    academic_year: str = Field(
        default="", description="卷头主标题的学年，如 2025-2026；样例卷为空"
    )
    time_minutes: int | None = Field(
        default=None,
        ge=1,
        description=(
            "考试时间（分钟），由组卷从配比 `time_minutes` 带出；旧 Paper JSON 与样例卷"
            "没有该字段时为 None，卷头副标题兜底只写满分（LSYE-70）"
        ),
    )
    sections: list[PaperSection] = Field(min_length=1)

    @property
    def question_count(self) -> int:
        return sum(len(section.questions) for section in self.sections)

    def questions(self) -> list[Question]:
        return [question for section in self.sections for question in section.questions]
