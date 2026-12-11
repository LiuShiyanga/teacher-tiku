"""题库数据模型的枚举（英文标识符，值为数据文件里出现的字样）。

字段命名约定见 `AGENTS.md`：字段名英文，值可以是中文。枚举值刻意保持 ASCII，
因为它们在 YAML 里逐行出现，ASCII 更便于 diff 与检索。
"""

from __future__ import annotations

from enum import StrEnum


class PaperType(StrEnum):
    """卷型（LSYE-8 需求基线 §2 问题 5）。

    V1 只有期中 / 期末可被 `selection` 真正取题（六年级上/下 × 期中/期末）；
    `unit` / `topic` 先定义好，避免以后加卷型要迁移数据。
    """

    UNIT = "unit"
    MIDTERM = "midterm"
    FINAL = "final"
    TOPIC = "topic"


class QuestionSource(StrEnum):
    """题源（LSYE-7 决策 C：混合）。"""

    OWN = "own"
    ADAPTED = "adapted"
    GENERATED = "generated"


class ReviewStatus(StrEnum):
    """审定状态机，见 ADR 0002 §5。"""

    DRAFT = "draft"
    APPROVED = "approved"
    REJECTED = "rejected"


class Difficulty(StrEnum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class LessonKind(StrEnum):
    TEXT = "课文"
    GARDEN = "语文园地"
    ORAL = "口语交际"
    WRITING = "习作"


class KnowledgeCategory(StrEnum):
    """ADR 0002 §3 知识点七大类的 ASCII 标识。"""

    ZIYIN = "ziyin"
    ZIXING = "zixing"
    CIYU = "ciyu"
    JUZI = "juzi"
    GUSHIWEN = "gushiwen"
    YUEDU = "yuedu"
    XIZUO = "xizuo"


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"
