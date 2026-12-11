"""教材目录、知识点、默写文本库、拼音白名单、题型表的模型容器。"""

from __future__ import annotations

import unicodedata

from pydantic import BaseModel, ConfigDict, Field

from teacher_tiku.models.enums import KnowledgeCategory


def nfc(text: str) -> str:
    """NFC 归一化。拼音声调与中文标点都可能有两个等价码点，比较前统一。"""
    return unicodedata.normalize("NFC", text)


class KnowledgePoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    category: KnowledgeCategory
    description: str | None = None


class KnowledgePoints(BaseModel):
    model_config = ConfigDict(extra="forbid")

    points: list[KnowledgePoint] = Field(default_factory=list)

    def ids(self) -> set[str]:
        return {point.id for point in self.points}

    def get(self, point_id: str) -> KnowledgePoint | None:
        for point in self.points:
            if point.id == point_id:
                return point
        return None

    def name_of(self, point_id: str) -> str:
        point = self.get(point_id)
        return point.name if point else point_id


class LessonKnowledge(BaseModel):
    """一条「某册某单元某课文 ↔ 知识点」的映射。"""

    model_config = ConfigDict(extra="forbid")

    grade: int = Field(ge=1, le=6)
    volume: int = Field(ge=1, le=2)
    unit: int = Field(ge=1, le=99)
    lesson: str
    knowledge_points: list[str] = Field(min_length=1)


class LessonMapping(BaseModel):
    """课文 → 知识点。

    键刻意带 grade / volume / unit：同一册《古诗三首》在第一单元和第六单元各有一篇，
    只用课文名做键会撞车。规则含义：一道题的 `knowledge_points` 必须是本题
    （grade, volume, unit, lesson）对应列表的子集——否则就是悬空引用。
    """

    model_config = ConfigDict(extra="forbid")

    mappings: list[LessonKnowledge] = Field(default_factory=list)

    def of(self, grade: int, volume: int, unit: int, lesson: str) -> list[str]:
        for entry in self.mappings:
            if (
                entry.grade == grade
                and entry.volume == volume
                and entry.unit == unit
                and entry.lesson == lesson
            ):
                return list(entry.knowledge_points)
        return []


class DictationText(BaseModel):
    """古诗文固定文本：T7 默写答案的逐字比对基准（ADR 0002 §9 #7）。"""

    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    grade: int = Field(ge=1, le=6)
    volume: int = Field(ge=1, le=2)
    unit: int = Field(ge=1, le=99)
    source_note: str | None = None
    body: str


class DictationTexts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    texts: list[DictationText] = Field(default_factory=list)

    def match(
        self,
        answer: str,
        *,
        grade: int,
        volume: int,
        unit: int,
    ) -> tuple[DictationText | None, DictationText | None]:
        """返回（命中且同单元, 命中但不同单元）。"""
        needle = nfc(answer.strip())
        if not needle:
            return None, None
        elsewhere: DictationText | None = None
        for text in self.texts:
            if needle not in nfc(text.body):
                continue
            if text.grade == grade and text.volume == volume and text.unit == unit:
                return text, elsewhere
            if elsewhere is None:
                elsewhere = text
        return None, elsewhere


class PinyinWhitelist(BaseModel):
    """多音字白名单：词 → 允许读音（空格分隔、带声调）。"""

    model_config = ConfigDict(extra="forbid")

    whitelist: dict[str, list[str]] = Field(default_factory=dict)

    def allows(self, word: str, reading: str) -> bool:
        allowed = self.whitelist.get(word)
        if not allowed:
            return False
        target = normalize_pinyin(reading)
        return any(normalize_pinyin(item) == target for item in allowed)


def normalize_pinyin(reading: str) -> str:
    """拼音比较口径：NFC、小写、去掉音节之间的空白。

    只统一「书写形式」，**不做**声调剥离——声调错了就是错了。
    """
    return "".join(nfc(reading).lower().split())
