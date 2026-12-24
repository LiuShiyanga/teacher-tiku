"""同知识点换一题的候选筛选与选择（feature 005）。

只做选题：从 approved 题目里找出满足硬条件的候选，并确定性选一道；不改试卷结构、
不碰 Word。候选来源复用 `selection.selector.select`（V1 范围闸门 + approved 闸门），
不直接读 YAML，也不复制 `build_paper` 的组卷逻辑。

硬条件（`specs/005-paper-editing/spec.md` US2）：
同范围（年级/册次/卷内单元/卷型）、同 `type_code`、同 `score`、与当前题共享至少
1 个 `knowledge_points`、approved、排除卷内已用 `source_id` 与原题、材料形态一致。
"""

from __future__ import annotations

import re

from teacher_tiku.data.repository import Repository
from teacher_tiku.models.enums import PaperType, ReviewStatus
from teacher_tiku.models.paper import Paper, PaperSection
from teacher_tiku.models.paper import Question as PaperQuestion
from teacher_tiku.models.question import Question as BankQuestion
from teacher_tiku.selection.export_guard import assert_exportable
from teacher_tiku.selection.selector import ScopeNotSupported, SelectionDataGap, select

_UNIT_RANGE_RE = re.compile(r"(\d+)\s*[–\-~—]\s*(\d+)")
_UNIT_SPLIT_RE = re.compile(r"[、,，]")
_DIGITS_RE = re.compile(r"\d+")


class ReplacementUnavailable(RuntimeError):
    """没有可替换的题目；消息本身就是给老师看的中文说明。"""


def locate_question(paper: Paper, number: int) -> tuple[PaperSection, PaperQuestion]:
    """按全卷连续题号定位小题；找不到抛中文原因。"""
    for section in paper.sections:
        for question in section.questions:
            if question.number == number:
                return section, question
    raise ReplacementUnavailable(
        f"这份卷子里没有第 {number} 题，可能题号已经变了；请回到预览页重新确认。"
    )


def replacement_candidates(
    repo: Repository, *, paper: Paper, question_number: int
) -> list[BankQuestion]:
    """返回满足硬条件的候选（按题目 id 升序，确定）。"""
    _, current = locate_question(paper, question_number)
    current_bank = _current_bank_question(repo, paper, current)
    paper_type = _paper_type(paper)
    scope_units = _scope_units(paper)
    unit_choices: list[int | None] = list(scope_units) if scope_units else [None]
    used_ids = {
        question.source_id for question in paper.questions() if question.source_id
    }
    current_kps = set(current_bank.knowledge_points)
    wants_material = current.material_id is not None

    candidates_by_id: dict[str, BankQuestion] = {}
    for unit in unit_choices:
        try:
            result = select(
                repo,
                grade=current_bank.grade,
                volume=current_bank.volume,
                paper_type=paper_type,
                unit=unit,
                type_codes={current.type_code},
            )
        except (ScopeNotSupported, SelectionDataGap) as exc:
            raise ReplacementUnavailable(
                "这道题所在的范围暂时无法换题；可以删除本题，或重新生成一份试卷。"
            ) from exc
        for candidate in result.questions:
            if candidate.id in used_ids:
                continue
            if candidate.id == current_bank.id:
                continue
            if candidate.review_status is not ReviewStatus.APPROVED:
                continue
            if candidate.type_code != current.type_code:
                continue
            if float(candidate.score) != float(current.score):
                continue
            if not (set(candidate.knowledge_points) & current_kps):
                continue
            has_material = candidate.material_id is not None
            if has_material != wants_material:
                continue
            if has_material and candidate.material_id not in repo.materials:
                continue
            candidates_by_id[candidate.id] = candidate

    candidates = [
        candidates_by_id[question_id] for question_id in sorted(candidates_by_id)
    ]
    # ADR 0002 §5 硬规则 2：换上的题同样必须经过导出断言兜底。
    assert_exportable(candidates)
    return candidates


def choose_replacement(
    repo: Repository, *, paper: Paper, question_number: int
) -> BankQuestion:
    """从候选里确定性选一道：按 id 排序取第一个大于当前题的，没有则回到第一个。"""
    _, current = locate_question(paper, question_number)
    candidates = replacement_candidates(
        repo, paper=paper, question_number=question_number
    )
    if not candidates:
        raise ReplacementUnavailable(
            "没有可替换的题目：现有范围内没有同时满足「同一知识点、同一题型、同一分值、"
            "未在卷中使用」的其他题目，原卷保持不变。可以删除本题，或调整范围后重新生成试卷。"
        )
    current_source_id = current.source_id or ""
    chosen = candidates[0]
    for candidate in candidates:
        if candidate.id > current_source_id:
            chosen = candidate
            break
    assert_exportable([chosen])
    return chosen


def _current_bank_question(
    repo: Repository, paper: Paper, current: PaperQuestion
) -> BankQuestion:
    source_id = current.source_id
    if not source_id:
        raise ReplacementUnavailable(
            "这道题来自示例试卷，暂时不能换题；可以删除本题，或重新生成一份试卷。"
        )
    loaded = repo.by_id(source_id)
    if loaded is None:
        raise ReplacementUnavailable(
            "这道题在现有题目里找不到对应记录，暂时不能换题；"
            "可以删除本题，或重新生成一份试卷。"
        )
    return loaded.question


def _paper_type(paper: Paper) -> PaperType:
    text = (paper.exam or "").strip().lower()
    if text == PaperType.MIDTERM.value:
        return PaperType.MIDTERM
    if text == PaperType.FINAL.value:
        return PaperType.FINAL
    raise ReplacementUnavailable(
        "这份试卷的卷型信息不完整，暂时不能换题；可以删除本题，或重新生成一份试卷。"
    )


def _scope_units(paper: Paper) -> list[int] | None:
    """解析 `Paper.unit` 的单元范围（`第1–4单元` / `第1、3–4单元`）；`全册` 返回 None。"""
    label = (paper.unit or "").strip()
    if not label or label == "全册":
        return None
    units: list[int] = []
    for part in _UNIT_SPLIT_RE.split(label):
        range_match = _UNIT_RANGE_RE.search(part)
        if range_match is not None:
            start = int(range_match.group(1))
            end = int(range_match.group(2))
            if start <= end:
                for unit in range(start, end + 1):
                    if unit not in units:
                        units.append(unit)
                continue
        for token in _DIGITS_RE.findall(part):
            unit = int(token)
            if unit not in units:
                units.append(unit)
    return units or None
