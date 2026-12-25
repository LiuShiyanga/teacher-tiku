"""卷式配比（规则层）的数据结构与自洽校验。

配比是**数据**，不是代码：`data/config/paper-profiles.yaml` 是唯一事实来源
（`docs/卷式规格.md` §3.1 / §5 / §11 的机器可读副本）。组卷引擎只读这里，
代码里没有第二份分值表——换一份配比只改 YAML。

本模块只有纯数据与纯校验（返回可读的问题清单），不做 IO、不碰题库、不碰 Word。
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

from teacher_tiku.models.question_types import QuestionTypeTable

# 学年写法：两个连续学年，半角连字符，如 2025-2026（卷式规格 §2 卷头主标题的第一个字段）。
_ACADEMIC_YEAR_RE = re.compile(r"^(\d{4})-(\d{4})$")

# 命令行里常见的全角/长破折号，统一成半角，省得老师打错就报错。
_DASHES = ("—", "–", "－", "~", "～", "至")


def normalize_academic_year(value: str) -> str:
    """把学年规范成 `2025-2026`；不合法就抛 ValueError（消息可直接给老师看）。"""
    text = str(value).strip()
    for dash in _DASHES:
        text = text.replace(dash, "-")
    match = _ACADEMIC_YEAR_RE.match(text)
    if match is None:
        raise ValueError(
            f"学年要写成「2025-2026」（两个连续学年，半角连字符），收到 {value!r}"
        )
    start, end = int(match.group(1)), int(match.group(2))
    if end != start + 1:
        raise ValueError(f"学年要连续（如 2025-2026），收到 {value!r}")
    return f"{start}-{end}"


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ProfileItem(_StrictModel):
    """一个题型条目：从该题型里取 `count` 道、每道 `score` 分的题。"""

    type_code: str = Field(min_length=1, description="题型编码，如 T4")
    count: int = Field(ge=1, description="题量")
    score: float = Field(gt=0, description="单题分值")

    @field_validator("type_code")
    @classmethod
    def _check_type_code(cls, value: str) -> str:
        if not value.startswith("T") or not value[1:].isdigit():
            raise ValueError(f"题型编码格式非法：{value!r}，应形如 T4")
        return value

    @property
    def subtotal(self) -> float:
        return round(self.count * self.score, 2)


class ProfileBlock(_StrictModel):
    """一个大题（卷式规格 §3.1）：指导语 + 归入本大题的配比项题型。"""

    instruction: str = Field(
        min_length=1,
        description="卷面大题标题的指导语（末尾句号），如「我会看拼音，写词语。」",
    )
    type_codes: list[str] = Field(
        min_length=1,
        description="归入本大题的配比项题型编码；每个配比项恰好归入一个大题",
    )

    @field_validator("instruction")
    @classmethod
    def _check_instruction(cls, value: str) -> str:
        if not value.endswith("。"):
            raise ValueError(f"大题指导语必须以句号结尾：{value!r}")
        if len(value.rstrip("。")) > 20:
            raise ValueError(f"大题指导语不得超过 20 个汉字：{value!r}")
        return value

    @field_validator("type_codes")
    @classmethod
    def _check_type_codes(cls, value: list[str]) -> list[str]:
        for code in value:
            if not code.startswith("T") or not code[1:].isdigit():
                raise ValueError(f"题型编码格式非法：{code!r}，应形如 T4")
        duplicates = sorted({code for code in value if value.count(code) > 1})
        if duplicates:
            raise ValueError(f"同一大题里题型编码重复：{'、'.join(duplicates)}")
        return value


class ProfileSection(_StrictModel):
    """试卷的一个部分（积累与运用 / 阅读 / 表达）。"""

    key: str = Field(min_length=1, description="部分标识，如 accumulate")
    title: str = Field(min_length=1, description="卷面显示的部分名，如「积累与运用」")
    score: float = Field(gt=0, description="该部分总分")
    items: list[ProfileItem] = Field(min_length=1)
    blocks: list[ProfileBlock] = Field(
        default_factory=list,
        description=(
            "本部分的大题列表（卷式规格 §3.1）：每个 block 含指导语文案与归入它的 "
            "type_codes；为空表示该配比不启用大题层（旧自定义配比/测试夹具兼容）"
        ),
    )

    @property
    def subtotal(self) -> float:
        return round(sum(item.subtotal for item in self.items), 2)


class PaperProfile(_StrictModel):
    """一份卷型配比：某一个年级 / 册次 / 卷型的完整构成。"""

    id: str = Field(min_length=1)
    grade: int = Field(ge=1, le=6)
    volume: int = Field(ge=1, le=2)
    exam: str = Field(min_length=1, description="卷型：midterm / final（V1）")
    total_score: float = Field(gt=0)
    time_minutes: int = Field(default=90, gt=0)
    notice: str = Field(
        default="", description="卷头提示，如「由题库组卷，印发前请校对」"
    )
    default_units: list[int] | None = Field(
        default=None,
        description=(
            "不给 --units 时的默认单元范围（如期中 [1, 2, 3, 4]）；"
            "None = 全册（期末）。范围是规则，放数据里，代码只读这里"
        ),
    )
    sections: list[ProfileSection] = Field(min_length=1)

    @field_validator("default_units")
    @classmethod
    def _check_default_units(cls, value: list[int] | None) -> list[int] | None:
        if value is None:
            return None
        if not value:
            raise ValueError(
                "default_units 不能是空列表；不想要默认范围就不要写这个键（= 全册）"
            )
        normalized: list[int] = []
        for item in value:
            unit = int(item)
            if unit < 1:
                raise ValueError(f"默认单元号必须是正整数，收到 {item!r}")
            if unit in normalized:
                raise ValueError(f"默认单元号重复：{unit}（同一单元写了两遍）")
            normalized.append(unit)
        return normalized

    @property
    def section_total(self) -> float:
        return round(sum(section.score for section in self.sections), 2)


class PaperProfileTable(_StrictModel):
    """`data/config/paper-profiles.yaml` 的结构。

    学年**不是**配比数据：这里没有 `academic_year` 字段，也就没有可继承的默认值。
    学年必须由调用方显式给出（`build-paper --academic-year 2025-2026`），
    不给就报错——不猜一个年份，也不生成不带学年的标题。
    字段用 `extra="forbid"`：有人把 `academic_year` 写回 YAML 会直接校验失败，
    而不是被悄悄当成默认学年。
    """

    schema_version: int = 1
    profiles: list[PaperProfile] = Field(default_factory=list)

    def find(self, grade: int, volume: int, exam: str) -> PaperProfile | None:
        for profile in self.profiles:
            if (profile.grade, profile.volume, profile.exam) == (grade, volume, exam):
                return profile
        return None

    def problems(self, question_types: QuestionTypeTable | None = None) -> list[str]:
        """配比自洽性检查；返回可读的中文问题清单，空清单 = 配比可用。

        这些问题**必须**让组卷失败（不许静默改分）：部分分值 ≠ 各题型分值之和、
        部分之和 ≠ 满分，都会让「100 分」这个承诺悄悄不成立。
        """
        issues: list[str] = []
        seen_ids: dict[str, int] = {}
        seen_keys: dict[tuple[int, int, str], str] = {}

        for profile in self.profiles:
            if profile.id in seen_ids:
                issues.append(f"配比 id 重复：{profile.id}")
            seen_ids[profile.id] = 1

            key = (profile.grade, profile.volume, profile.exam)
            if key in seen_keys:
                issues.append(
                    f"{profile.grade} 年级 {profile.volume} 册 {profile.exam}："
                    f"配比重复（{seen_keys[key]} 与 {profile.id}），同一档只能有一份"
                )
            seen_keys[key] = profile.id

            for section in profile.sections:
                if round(section.subtotal, 2) != round(section.score, 2):
                    issues.append(
                        f"{profile.id} / {section.title}：部分分值 {section.score:g} 分，"
                        f"但各题型题量×分值之和是 {section.subtotal:g} 分"
                        "（改配比时两处要一起改）"
                    )

            if round(profile.section_total, 2) != round(profile.total_score, 2):
                issues.append(
                    f"{profile.id}：满分写的是 {profile.total_score:g} 分，"
                    f"但各部分分值合计 {profile.section_total:g} 分"
                )

            slots: dict[tuple[str, float], str] = {}
            for section in profile.sections:
                for item in section.items:
                    slot = (item.type_code, item.score)
                    if slot in slots:
                        issues.append(
                            f"{profile.id}：{item.type_code} 的单题分值 {item.score:g} 分"
                            f"在「{slots[slot]}」与「{section.title}」重复出现，"
                            "两条会抢同一批题"
                        )
                    else:
                        slots[slot] = section.title

                    if question_types is not None:
                        issues.extend(
                            _item_problems(profile, section, item, question_types)
                        )

                issues.extend(_block_problems(profile, section))
        return issues


def _block_problems(profile: PaperProfile, section: ProfileSection) -> list[str]:
    """大题数据自洽性：为空不启用；非空时必须恰好覆盖本部分每个配比项一次。"""
    if not section.blocks:
        return []
    where = f"{profile.id} / {section.title}"
    issues: list[str] = []
    item_codes = [item.type_code for item in section.items]
    duplicates = sorted({code for code in item_codes if item_codes.count(code) > 1})
    if duplicates:
        issues.append(
            f"{where}：同一题型的配比项重复（{'、'.join(duplicates)}），"
            "大题无法按题型归类"
        )
    known = set(item_codes)
    declared: list[str] = []
    for block in section.blocks:
        for code in block.type_codes:
            if code not in known:
                issues.append(
                    f"{where}：大题「{block.instruction}」引用了本部分 items 里"
                    f"没有的题型 {code}"
                )
            declared.append(code)
    repeated = sorted({code for code in declared if declared.count(code) > 1})
    if repeated:
        issues.append(f"{where}：同一配比项被归入多个大题：{'、'.join(repeated)}")
    missing = [code for code in item_codes if code not in declared]
    if missing:
        issues.append(f"{where}：以下配比项没有归入任何大题：{'、'.join(missing)}")
    return issues


def _item_problems(
    profile: PaperProfile,
    section: ProfileSection,
    item: ProfileItem,
    question_types: QuestionTypeTable,
) -> list[str]:
    spec = question_types.get(item.type_code)
    where = f"{profile.id} / {section.title} / {item.type_code}"
    if spec is None:
        return [f"{where}：题型不在 data/config/question-types.yaml 白名单里"]
    issues: list[str] = []
    if not spec.v1_enabled:
        issues.append(f"{where}：该题型 V1 不支持（v1_enabled: false）")
    if not spec.score_in_range(item.score):
        issues.append(
            f"{where}：单题分值 {item.score:g} 分不在题型区间 "
            f"{spec.score_min}–{spec.score_max} 分内"
        )
    return issues
