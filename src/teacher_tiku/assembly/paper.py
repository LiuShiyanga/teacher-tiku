"""组卷引擎：规则（`data/config/paper-profiles.yaml`）→ 结构化试卷 `Paper`。

本模块是**纯逻辑层**：不碰 Word、不碰 OOXML（AGENTS.md 硬规则 1），只消费
`Repository`（题库索引 + 卷式配比）并产出 `Paper`；`Paper` 之后交给 `render/`。

设计口径（LSYE-4）：

- 配比是数据：代码里没有第二份分值表，换配比只改 YAML。
- 选题只从 `approved` 取，复用 `selection.select`（不另写扫描，不绕 approved 闸门）。
- 约束显式校验、失败即抛异常：同题不重复、每部分至少 1 题、部分分值 = 题分之和、
  三部分合计 = 满分；题量不足时给「部分 / 题型 / 缺几题」的可读清单，
  **不静默减分、不换低分题凑数**。
- 带材料阅读题（T12–T15）按**整篇材料成组抽取**（LSYE-71）：同一配比项的小题
  来自同一篇课文、篇内按原小题序连续输出；凑不成整篇时同样走缺题清单报错，
  不跨篇拼「2+2」半篇组合（无 `material_id` 的单题按单题处理，如 T12/T15）。
- `seed` 可复现：同 seed 两次输出逐字节一致；不给 seed 用固定默认值，并把实际 seed 写进输出。
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from teacher_tiku.assembly.numbering import chinese_number
from teacher_tiku.data.repository import Repository
from teacher_tiku.models.enums import PaperType
from teacher_tiku.models.paper import Paper, PaperBlock, PaperMaterial, PaperSection
from teacher_tiku.models.paper import Question as PaperQuestion
from teacher_tiku.models.paper_profile import (
    PaperProfile,
    ProfileItem,
    ProfileSection,
    normalize_academic_year,
)
from teacher_tiku.models.question import Question
from teacher_tiku.selection.export_guard import assert_exportable
from teacher_tiku.selection.selector import ScopeNotSupported, check_scope, select

# 不给 `--seed` 时的固定默认值：结果仍然可复现，且把实际 seed 写进输出。
DEFAULT_SEED = 42

_SCOPE_HINT = "V1 仅支持六年级上/下册的期中、期末卷（T1–T16）。"
_EXAM_LABELS = {"midterm": "期中", "final": "期末"}
_UNIT_BLANK = "全册"


class PaperAssemblyError(RuntimeError):
    """组卷失败；消息本身就是给老师看的中文说明，不吞、不降级。"""


class PaperProfileError(PaperAssemblyError):
    """卷式配比缺失或自相矛盾（数据问题，不是题库题量问题）。"""


class PaperConstraintError(PaperAssemblyError):
    """组卷结果违反约束（重复题、部分分值或总分不等于配比声明）。"""


@dataclass(frozen=True)
class QuestionGap:
    """缺题清单里的一条：哪个部分 / 哪个题型 / 缺几题。"""

    section_title: str
    type_code: str
    type_name: str
    needed: int
    available: int
    required_score: float
    note: str = ""

    @property
    def missing(self) -> int:
        return max(0, self.needed - self.available)

    def render(self) -> str:
        detail = f"需要 {self.needed} 题，可用 {self.available} 题，要求每题 {self.required_score:g} 分"
        if self.note:
            detail = f"{detail}；{self.note}"
        return (
            f"  - {self.section_title} / {self.type_code} {self.type_name}："
            f"缺 {self.missing} 题（{detail}）"
        )


class InsufficientQuestionsError(PaperAssemblyError):
    """题量不足：一次列全所有缺题条目，一条也不瞒。"""

    def __init__(self, gaps: list[QuestionGap], scope: str = "") -> None:
        self.gaps = list(gaps)
        self.scope = scope
        super().__init__(self.render())

    def render(self) -> str:
        headline = "组卷失败：题库 approved 题不足"
        if self.scope:
            headline += f"（范围：{self.scope}）"
        lines = [
            f"{headline}，按规则不静默减分、也不换低分题凑数。",
            f"缺题清单（共 {len(self.gaps)} 条，部分 / 题型）：",
        ]
        lines.extend(gap.render() for gap in self.gaps)
        lines.append(
            "补齐方式：按 ADR 0002 §12 铺题；或调整 data/config/paper-profiles.yaml 的配比"
            "（改数据不改代码）。"
        )
        return "\n".join(lines)

    def __str__(self) -> str:
        return self.render()


def build_paper(
    repo: Repository,
    *,
    grade: int,
    volume: int,
    exam: PaperType | str,
    units: list[int] | int | None = None,
    seed: int | None = None,
    type_codes: set[str] | None = None,
    academic_year: str | None = None,
) -> Paper:
    """按配比从 approved 题库组一份 `Paper`；任何约束不满足都抛异常，不返回半成品。

    `academic_year` 必填：学年是命令行参数（`build-paper --academic-year 2025-2026`），
    配比数据里没有默认值——不给就报错，不猜一个年份，也不生成不带学年的标题。

    `units` 不给时取配比上的 `default_units`（期中 1–4 单元；期末没写 = 全册），
    范围规则只在 `data/config/paper-profiles.yaml` 里，代码里没有第二份单元数组。
    显式给了 `units` 就以调用方为准，不叠加默认值。
    """
    paper_type = _resolve_exam(exam)
    actual_seed = DEFAULT_SEED if seed is None else int(seed)
    requested_units = _normalize_units(units)
    if type_codes is not None:
        _check_type_filter(repo, type_codes)
    year = _resolve_academic_year(academic_year)

    # V1 范围闸门先于配比查找：超出范围要报「V1 仅支持……」并退出 2，
    # 不能被「缺配比」这类数据错误抢先（入口契约见需求基线 §2）。
    try:
        check_scope(repo, grade=grade, volume=volume, paper_type=paper_type)
    except ScopeNotSupported as exc:
        raise ScopeNotSupported(f"{_SCOPE_HINT}{exc}") from exc

    profile = _profile_for(repo, grade=grade, volume=volume, paper_type=paper_type)
    _check_profile_config(repo, profile)
    unit_list = requested_units or list(profile.default_units or ())

    pools = _collect_pools(
        repo, grade=grade, volume=volume, paper_type=paper_type, units=unit_list
    )

    rng = random.Random(actual_seed)
    used: set[str] = set()
    gaps: list[QuestionGap] = []
    picked_by_section: list[list[Question]] = []
    # 题目 id → 配比项 type_code：`--types` 允许同分值替代题型时，大题仍按原配比项归类。
    item_type_by_question_id: dict[str, str] = {}

    for section in profile.sections:
        picked_section: list[Question] = []
        for item in section.items:
            allowed = _allowed_type_codes(repo, item, type_codes)
            pool = [
                question
                for code in allowed
                for question in pools.get(code, ())
                if question.score == item.score and question.id not in used
            ]
            pool.sort(key=lambda question: question.id)
            picked, available = _pick_whole_material_groups(pool, item.count, rng)
            if picked is None:
                note = _gap_note(allowed, item, type_codes)
                if len(pool) >= item.count:
                    note = _append_note(
                        note,
                        f"池中 {len(pool)} 题按材料分组后无法整篇凑足 {item.count} 题"
                        f"（整篇最多取 {available} 题），不跨篇拼半篇",
                    )
                gaps.append(
                    QuestionGap(
                        section_title=section.title,
                        type_code=item.type_code,
                        type_name=_type_name(repo, item.type_code),
                        needed=item.count,
                        available=available,
                        required_score=item.score,
                        note=note,
                    )
                )
                continue
            used.update(question.id for question in picked)
            for question in picked:
                item_type_by_question_id[question.id] = item.type_code
            picked_section.extend(picked)
        # 同一篇材料的小题必须连续排（D：一题一作答区后，材料正文只印一次，
        # 若小题被随机打散，正文会插到别篇小题中间）。选题阶段已按整篇材料成组，
        # 这里再稳定排一次，兜住跨配比项引用同一材料的情况。
        picked_by_section.append(_group_by_material(picked_section))

    if gaps:
        raise InsufficientQuestionsError(gaps, scope=_unit_label(unit_list))

    # ADR 0002 §5 硬规则 2：正式产物前再断言一次（selection 已只给 approved，这里兜底）。
    assert_exportable([question for picked in picked_by_section for question in picked])

    sections: list[PaperSection] = []
    number = 0
    block_counter = 0
    for index, (profile_section, picked) in enumerate(
        zip(profile.sections, picked_by_section, strict=True), start=1
    ):
        paper_questions: list[PaperQuestion] = []
        materials: list[PaperMaterial] = []
        seen_materials: set[str] = set()
        item_type_by_number: dict[int, str] = {}
        for bank_question in picked:
            number += 1
            spec = repo.question_types.get(bank_question.type_code)
            assert spec is not None  # _check_profile_config 已确保题型存在
            item_type_by_number[number] = item_type_by_question_id.get(
                bank_question.id, bank_question.type_code
            )
            paper_questions.append(
                PaperQuestion(
                    number=number,
                    stem=bank_question.stem,
                    answer=bank_question.answer,
                    explanation=bank_question.explanation,
                    question_type=spec.name,
                    answer_area=spec.answer_area,
                    score=float(bank_question.score),
                    type_code=bank_question.type_code,
                    options=bank_question.options_for_display(),
                    source_id=bank_question.id,
                    material_id=bank_question.material_id,
                    answer_blanks=list(bank_question.answer_blanks),
                    pinyin_hints=list(bank_question.pinyin_hints),
                )
            )
            if bank_question.material_id and bank_question.material_id not in seen_materials:
                materials.append(_paper_material(repo, bank_question))
                seen_materials.add(bank_question.material_id)
        blocks, block_counter = _build_section_blocks(
            profile_section,
            item_type_by_number=item_type_by_number,
            paper_questions=paper_questions,
            start_index=block_counter,
        )
        sections.append(
            PaperSection(
                number=chinese_number(index),
                title=profile_section.title,
                instruction="",
                materials=materials,
                blocks=blocks,
                questions=paper_questions,
            )
        )

    paper = Paper(
        title=paper_title(year, grade, volume, paper_type),
        grade=_grade_label(grade, volume),
        unit=_unit_label(unit_list),
        notice=profile.notice,
        total_score=profile.total_score,
        seed=actual_seed,
        exam=paper_type.value,
        academic_year=year,
        time_minutes=profile.time_minutes,
        sections=sections,
    )
    _check_result(paper, profile)
    return paper


# ---- 内部：范围、配比、选题 ------------------------------------------------


def _pick_whole_material_groups(
    pool: list[Question], count: int, rng: random.Random
) -> tuple[list[Question] | None, int]:
    """按「整篇材料」成组抽题，返回 `(选中题目或 None, 最多能整篇取到的题数)`。

    - 有 `material_id` 的题按材料成组（组内按题号升序 = 原小题序）；
      没有 `material_id` 的题各自成组，单题材料（T12/T15）照常抽取。
    - 只用整组凑 `count`：能恰好凑出就返回（组的先后由 `rng` 决定，可复现）；
      不会把一篇材料拆开跨篇拼半篇。
    - 凑不出时返回 `(None, 可整篇取到的最大题数)`，由调用方按既有
      `QuestionGap` 清单报错并非零退出（不静默减分、不换低分题）。
    """
    if count <= 0:
        return [], 0
    groups = _material_groups(pool)
    if len(pool) < count:
        return None, len(pool)

    rng.shuffle(groups)
    # 0/1 子集和：按打乱后的组顺序做 DP，既能判「能否整篇恰好凑 count 题」，
    # 又让同 seed 两次组卷结果逐字节一致。
    parent: dict[int, tuple[int, int]] = {}
    reachable = {0}
    for index, group in enumerate(groups):
        size = len(group)
        if size > count:
            continue
        for total in sorted(reachable, reverse=True):
            new_total = total + size
            if new_total <= count and new_total not in reachable:
                reachable.add(new_total)
                parent[new_total] = (total, index)

    if count not in reachable:
        return None, max(reachable)

    chosen: list[int] = []
    total = count
    while total > 0:
        previous, index = parent[total]
        chosen.append(index)
        total = previous
    chosen.reverse()
    picked = [question for index in chosen for question in groups[index]]
    return picked, count


def _material_groups(pool: list[Question]) -> list[list[Question]]:
    """题池按 `material_id` 分组，组内按题号升序；无材料题各自成一组。"""
    grouped: dict[str, list[Question]] = {}
    for question in pool:
        key = question.material_id or f"__single__:{question.id}"
        grouped.setdefault(key, []).append(question)
    return [
        sorted(items, key=lambda question: question.id)
        for items in grouped.values()
    ]


def _append_note(base: str, extra: str) -> str:
    return f"{base}；{extra}" if base else extra


def _build_section_blocks(
    profile_section: ProfileSection,
    *,
    item_type_by_number: dict[int, str],
    paper_questions: list[PaperQuestion],
    start_index: int,
) -> tuple[list[PaperBlock], int]:
    """按配比 `blocks` 生成组卷结果的大题结构：中文序号连续、分值按小题求和。

    配比没有 `blocks`（旧自定义配比/测试夹具）时返回空列表，沿用原来的两层结构；
    有 `blocks` 时每个大题的小题号顺序与卷面题序一致，由 `PaperSection` 校验兜底。
    """
    if not profile_section.blocks:
        return [], start_index
    counter = start_index
    blocks: list[PaperBlock] = []
    for profile_block in profile_section.blocks:
        numbers = [
            question.number
            for question in paper_questions
            if item_type_by_number.get(question.number) in profile_block.type_codes
        ]
        if not numbers:
            continue
        counter += 1
        score_by_number = {q.number: q.score for q in paper_questions}
        blocks.append(
            PaperBlock(
                number=chinese_number(counter),
                instruction=profile_block.instruction,
                score=round(sum(score_by_number[n] for n in numbers), 2),
                question_numbers=numbers,
            )
        )
    return blocks, counter


def _group_by_material(questions: list[Question]) -> list[Question]:
    """同一 `material_id` 的小题按首次出现顺序聚成连续的块，篇内按题号升序。

    只重排、不增删：随机种子仍决定「抽到哪些题」；但一篇阅读的几道小题必须按
    1→4 的原有顺序印（否则学生会先看到第 4 问）。没有 `material_id` 的题保持原位。
    """
    rank: dict[str, int] = {}
    for question in questions:
        if question.material_id and question.material_id not in rank:
            rank[question.material_id] = len(rank)
    last = len(rank)
    return sorted(
        questions,
        key=lambda question: (
            rank.get(question.material_id or "", last),
            question.id if question.material_id else "",
        ),
    )


def _paper_material(repo: Repository, bank_question: Question) -> PaperMaterial:
    """从题库取材料正文填进 `Paper`；同一材料在卷面上只留一份。

    题目的 `material_id` 由 `data/repository.py` 校验过非悬空；这里再兜一次：
    真到组卷才发现缺材料，宁可停下也不输出一张「只有题干、没有原文」的卷。
    """
    material_id = bank_question.material_id
    assert material_id is not None  # 调用方只在 material_id 非空时调用
    material = repo.materials.get(material_id)
    if material is None:
        raise PaperAssemblyError(
            f"题目 {bank_question.id} 引用的材料 {material_id} 不在题库里"
            "（先修 data/questions 的 materials，不要出没有原文的阅读题）。"
        )
    return PaperMaterial(id=material.id, title=material.title, body=material.body)


def _resolve_exam(value: PaperType | str) -> PaperType:
    if isinstance(value, PaperType):
        return value
    text = str(value).strip().lower()
    if text == PaperType.MIDTERM.value:
        return PaperType.MIDTERM
    if text == PaperType.FINAL.value:
        return PaperType.FINAL
    raise ScopeNotSupported(
        f"{_SCOPE_HINT}无法识别的卷型 {value!r}：只接受 midterm（期中）/ final（期末）。"
    )


def _normalize_units(units: list[int] | int | None) -> list[int]:
    if units is None:
        return []
    values = [units] if isinstance(units, int) else list(units)
    normalized: list[int] = []
    for value in values:
        try:
            unit = int(value)
        except (TypeError, ValueError) as exc:
            raise PaperAssemblyError(f"单元号必须是整数，收到 {value!r}。") from exc
        if unit < 1:
            raise PaperAssemblyError(f"单元号必须是正整数，收到 {value!r}。")
        if unit not in normalized:
            normalized.append(unit)
    return normalized


def _check_type_filter(repo: Repository, type_codes: set[str]) -> None:
    known = {spec.code for spec in repo.question_types.types}
    unknown = sorted(code for code in type_codes if code not in known)
    if unknown:
        raise PaperAssemblyError(
            f"未知题型：{'、'.join(unknown)}。题型白名单见 data/config/question-types.yaml"
            "（V1 为 T1–T16）。"
        )


def _collect_pools(
    repo: Repository,
    *,
    grade: int,
    volume: int,
    paper_type: PaperType,
    units: list[int],
) -> dict[str, list[Question]]:
    """按范围取 approved 题，按题型归堆；范围闸门复用 `selection`。"""
    pools: dict[str, dict[str, Question]] = {}
    for unit in units or [None]:
        try:
            result = select(
                repo, grade=grade, volume=volume, paper_type=paper_type, unit=unit
            )
        except ScopeNotSupported as exc:
            raise ScopeNotSupported(f"{_SCOPE_HINT}{exc}") from exc
        for question in result.questions:
            pools.setdefault(question.type_code, {})[question.id] = question
    return {
        code: sorted(questions.values(), key=lambda question: question.id)
        for code, questions in pools.items()
    }


def _profile_for(
    repo: Repository, *, grade: int, volume: int, paper_type: PaperType
) -> PaperProfile:
    profile = repo.paper_profiles.find(grade, volume, paper_type.value)
    if profile is None:
        label = _EXAM_LABELS.get(paper_type.value, paper_type.value)
        raise PaperProfileError(
            f"还没有 {_grade_label(grade, volume)}的{label}卷配比："
            f"data/config/paper-profiles.yaml 里缺 (grade={grade}, volume={volume}, "
            f"exam={paper_type.value}) 这一档。补配比是数据改动，不要套用别的年级/册次。"
        )
    return profile


def _check_profile_config(repo: Repository, profile: PaperProfile) -> None:
    problems = repo.paper_profiles.problems(repo.question_types)
    if problems:
        raise PaperProfileError(
            f"卷式配比自相矛盾（当前档 {profile.id}），拒绝组卷（不静默改分）：\n"
            + "\n".join(f"  - {problem}" for problem in problems)
        )


def _allowed_type_codes(
    repo: Repository, item: ProfileItem, type_codes: set[str] | None
) -> list[str]:
    """`--types` 只影响「用哪些题型」：原题型被排除时，用同分值的允许题型顶替。"""
    if type_codes is None or item.type_code in type_codes:
        return [item.type_code]
    substitutes = sorted(
        code
        for code in type_codes
        if (spec := repo.question_types.get(code)) is not None
        and spec.v1_enabled
        and spec.score_in_range(item.score)
    )
    return substitutes


def _gap_note(
    allowed: list[str], item: ProfileItem, type_codes: set[str] | None
) -> str:
    if type_codes is not None and item.type_code not in type_codes:
        if not allowed:
            return "--types 排除了该题型，且没有同分值的可替代题型"
        return f"--types 允许的替代题型：{'、'.join(allowed)}"
    return ""


def _type_name(repo: Repository, type_code: str) -> str:
    spec = repo.question_types.get(type_code)
    return spec.name if spec is not None else type_code


# ---- 内部：卷头文案与结果校验 ---------------------------------------------


def paper_title(
    academic_year: str, grade: int, volume: int, exam: PaperType | str
) -> str:
    """卷头主标题：`{学年}学年第一/二学期{年级}语文{卷型}试卷`（卷式规格 §2）。

    学年是必填参数（命令行 `build-paper --academic-year 2025-2026`），没有默认值。
    学期由册次派生：上册 = 第一学期，下册 = 第二学期。

    暂定：§2 里的学年/学期之外的元素（得分框、密封线、卷首语）仍留 feature 003。
    """
    year = normalize_academic_year(academic_year)
    paper_type = _resolve_exam(exam)
    semester = "第一学期" if volume == 1 else "第二学期"
    exam_label = _EXAM_LABELS.get(paper_type.value, paper_type.value)
    return f"{year}学年{semester}{chinese_number(grade)}年级语文{exam_label}试卷"


def _resolve_academic_year(explicit: str | None) -> str:
    """学年没有默认值：必须显式给出；不给或不合法就报错，不猜一个学年出来。"""
    text = "" if explicit is None else str(explicit).strip()
    if not text:
        raise PaperAssemblyError(
            "未指定学年：请用 --academic-year 指定学年，如 2025-2026。"
        )
    try:
        return normalize_academic_year(text)
    except ValueError as exc:
        raise PaperAssemblyError(f"--academic-year 不合法：{exc}") from exc


def _grade_label(grade: int, volume: int) -> str:
    return f"{chinese_number(grade)}年级{'上' if volume == 1 else '下'}册"


def _unit_label(units: list[int]) -> str:
    """范围文案：连续单元压成区间（`第1–4单元`），不连续用顿号（`第1、3–4单元`）。"""
    if not units:
        return _UNIT_BLANK
    ordered = sorted(units)
    runs: list[str] = []
    start = previous = ordered[0]
    for unit in ordered[1:]:
        if unit == previous + 1:
            previous = unit
            continue
        runs.append(_run_label(start, previous))
        start = previous = unit
    runs.append(_run_label(start, previous))
    return "第" + "、".join(runs) + "单元"


def _run_label(start: int, end: int) -> str:
    return str(start) if start == end else f"{start}–{end}"


def _check_result(paper: Paper, profile: PaperProfile) -> None:
    """组卷结果的显式约束校验：重复题、每部分至少 1 题、分值合计。"""
    if len(paper.sections) != len(profile.sections):
        raise PaperConstraintError(
            f"组卷结果有 {len(paper.sections)} 个部分，配比声明 {len(profile.sections)} 个。"
        )

    source_ids = [question.source_id for question in paper.questions()]
    duplicates = sorted({item for item in source_ids if source_ids.count(item) > 1})
    if duplicates:
        raise PaperConstraintError(
            f"组卷结果里同一道题出现了多次：{'、'.join(str(item) for item in duplicates)}。"
            "不允许重复题。"
        )

    for section, expected in zip(paper.sections, profile.sections, strict=True):
        if not section.questions:
            raise PaperConstraintError(
                f"部分「{section.title}」一道题都没有，配比未满足。"
            )
        subtotal = round(sum(question.score for question in section.questions), 2)
        if subtotal != round(expected.score, 2):
            raise PaperConstraintError(
                f"部分「{section.title}」题分合计 {subtotal:g} 分，"
                f"配比要求 {expected.score:g} 分（不静默改分）。"
            )

    total = round(sum(question.score for question in paper.questions()), 2)
    if total != round(profile.total_score, 2):
        raise PaperConstraintError(
            f"全卷题分合计 {total:g} 分，配比满分 {profile.total_score:g} 分。"
            "各部分分值合计必须等于满分。"
        )


# ---- Paper JSON 读写（产物序列化，不是题库 IO） ----------------------------


class PaperFileError(ValueError):
    """试卷 JSON 读写失败；消息是给老师看的中文。"""


def write_paper_json(paper: Paper, path: str | Path) -> Path:
    """写 `Paper` JSON；同样的 `Paper` 永远写出同样的字节（无时间戳、无随机）。"""
    target = Path(path)
    payload = paper.model_dump(mode="json")
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
    except OSError as exc:
        raise PaperFileError(f"写不了试卷 JSON：{target}（{exc}）") from exc
    return target


def read_paper_json(path: str | Path) -> Paper:
    """读 `Paper` JSON（`build-paper` 的产物），字段不合法就报错，不猜。"""
    source = Path(path)
    if not source.is_file():
        raise PaperFileError(
            f"找不到试卷 JSON：{source}（先跑 teacher-tiku build-paper）"
        )
    try:
        raw = json.loads(source.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise PaperFileError(f"读不了试卷 JSON：{source}（{exc}）") from exc
    except json.JSONDecodeError as exc:
        raise PaperFileError(f"试卷 JSON 不是合法 JSON：{source}（{exc}）") from exc
    if not isinstance(raw, dict):
        raise PaperFileError(f"试卷 JSON 的顶层必须是对象：{source}")
    try:
        return Paper.model_validate(raw)
    except ValidationError as exc:
        details = "；".join(
            f"{'.'.join(str(part) for part in error['loc']) or '(根)'}：{error['msg']}"
            for error in exc.errors()
        )
        raise PaperFileError(f"试卷 JSON 字段不合法：{source}\n  {details}") from exc
