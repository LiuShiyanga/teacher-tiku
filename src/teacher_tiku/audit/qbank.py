"""题库只读审计引擎（spec 007 / LSYE-66）。

只通过 `load_repository` 读取数据，复用既有 `validate` / `checks` / `normalize_stem` /
`DictationTexts` / `PinyinWhitelist` 规则；本模块不写任何文件、不改审核字段。
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from itertools import combinations

from pypinyin import Style
from pypinyin import pinyin as _pinyin

from teacher_tiku.data.checks import check_question
from teacher_tiku.data.repository import Repository
from teacher_tiku.data.validator import context_for, normalize_stem
from teacher_tiku.models.enums import ReviewStatus, Severity
from teacher_tiku.models.knowledge import nfc, normalize_pinyin
from teacher_tiku.models.question import Question

SCHEMA_VERSION = 1
LETTERS = "ABCD"
ALLOWED_PAPER_TYPES = {"midterm", "final"}
STATUS_ORDER = ("draft", "approved", "rejected")
CHOICE_BRACKET = "（　　）"

_POSITION_DEPENDENT_RE = re.compile(
    r"以上都|以上均|以上说法|以上答案|以上各项|A\s*和\s*B|[A-H]\s*[、和与]\s*[A-H]|[①②③④⑤⑥⑦⑧]"
)
_MALFORMED_BRACKET_RE = re.compile(r"[（(][\s\u3000]*[）)]")
_DIGIT_MARKER_RE = re.compile(r"（(\d+)）")
_SUBQ_SCORE_RES = (
    re.compile(r"（(\d+)）\s*(\d+(?:\.\d+)?)\s*分"),
    re.compile(r"第（(\d+)）题\s*(\d+(?:\.\d+)?)\s*分"),
)
_POSITIVE_REF_RES = (
    re.compile(r"(?<!不)(?:应选|所以选|故选|选择|选)\s*([A-H])"),
    re.compile(
        r"([A-H])\s*项\s*(?:正确|是正确(?:答案)?|符合(?:题意|要求|文意|原文)?|概括准确|最恰当)"
    ),
    re.compile(r"答案(?:应|应该)?(?:是|为|选)\s*([A-H])"),
)
_NEGATIVE_REF_RE = re.compile(
    r"(?:不是|并非|排除|不选|不能选)\s*(?:选项\s*)?([A-H])(?:\s*项)?"
)
_QUOTE_REF_RE = re.compile(r"(?:选项\s*)?([A-H])\s*(?:项)?\s*[「“\"]([^」”\"]+)[」”\"]")
_GENERIC_LETTER_RE = re.compile(r"(?<![A-Za-z])([A-H])(?![A-Za-z])")
_OPTION_REF_RES = (
    re.compile(r"([A-H])\s*项"),
    re.compile(r"选项\s*([A-H])"),
    re.compile(r"([A-H])\s*[、,，和与]\s*[A-H]"),
)
_HALF_WIDTH_PUNCT = set(",.;:!?()[]{}\"'")
_TONE_CHARS = set("āáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜńňǹḿ")
_VALID_SYLLABLE_RE = re.compile(r"^[a-züāáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜńňǹḿ]+$")
_UNIT_LOC_RE = re.compile(
    r"questions/grade-(?P<g>[1-6])-vol-(?P<v>[12])/unit-(?P<u>\d+)\.yaml"
)


@dataclass(frozen=True)
class AuditFinding:
    unit: int | None
    question_id: str | None
    type_code: str | None
    rule: str
    problem: str
    evidence: str
    suggestion: str

    def to_dict(self) -> dict[str, object]:
        return {
            "unit": self.unit,
            "question_id": self.question_id,
            "type_code": self.type_code,
            "rule": self.rule,
            "problem": self.problem,
            "evidence": self.evidence,
            "suggestion": self.suggestion,
        }

    def sort_key(self) -> tuple[int, str, str, str]:
        return (self.unit or 0, self.question_id or "", self.rule, self.evidence)


@dataclass
class UnitSummary:
    unit: int
    total: int
    status_counts: dict[str, int]
    type_counts: dict[str, int]
    choice_letter_counts: dict[str, int]
    choice_total: int
    letter_flags: list[str]
    hard_count: int
    suggestion_count: int

    def to_dict(self) -> dict[str, object]:
        return {
            "unit": self.unit,
            "total": self.total,
            "status_counts": self.status_counts,
            "type_counts": self.type_counts,
            "choice_letter_counts": self.choice_letter_counts,
            "choice_total": self.choice_total,
            "letter_flags": self.letter_flags,
            "hard_count": self.hard_count,
            "suggestion_count": self.suggestion_count,
        }


@dataclass
class AuditReport:
    grade: int
    volume: int
    units: list[int]
    status_filter: str
    statuses: list[str]
    near_threshold: float
    total: int
    status_counts: dict[str, int]
    type_counts: dict[str, int]
    unit_summaries: list[UnitSummary]
    range_choice_letter_counts: dict[str, int]
    range_letter_flags: list[str]
    hard_errors: list[AuditFinding]
    suggestions: list[AuditFinding]
    checked: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": SCHEMA_VERSION,
            "grade": self.grade,
            "volume": self.volume,
            "units": self.units,
            "status_filter": self.status_filter,
            "statuses": self.statuses,
            "near_duplicate_threshold": self.near_threshold,
            "total": self.total,
            "status_counts": self.status_counts,
            "type_counts": self.type_counts,
            "unit_summaries": [summary.to_dict() for summary in self.unit_summaries],
            "range_choice_letter_counts": self.range_choice_letter_counts,
            "range_letter_flags": self.range_letter_flags,
            "hard_errors": [finding.to_dict() for finding in self.hard_errors],
            "suggestions": [finding.to_dict() for finding in self.suggestions],
            "checked": self.checked,
        }


def _clip(text: str, limit: int = 80) -> str:
    single = text.replace("\n", "\\n")
    return single if len(single) <= limit else single[:limit] + "…"


def _normalize_statuses(statuses: tuple[str, ...] | list[str]) -> list[str]:
    values: set[str] = set()
    for item in statuses:
        value = item.value if isinstance(item, ReviewStatus) else str(item)
        if value not in STATUS_ORDER:
            raise ValueError(f"未知审核状态 {value!r}；可选：{', '.join(STATUS_ORDER)}")
        values.add(value)
    if not values:
        raise ValueError("状态筛选不能为空")
    return [status for status in STATUS_ORDER if status in values]


def _canonical_counts(
    counter: Counter[str], order: tuple[str, ...] | None = None
) -> dict[str, int]:
    if order is None:
        keys = sorted(key for key, value in counter.items() if value > 0)
    else:
        keys = [key for key in order if counter.get(key, 0) > 0]
    return {key: counter[key] for key in keys}


def _unit_from_location(location: str, grade: int, volume: int) -> int | None:
    match = _UNIT_LOC_RE.search(location.replace("\\", "/"))
    if not match:
        return None
    if int(match.group("g")) != grade or int(match.group("v")) != volume:
        return None
    return int(match.group("u"))


def _question_id_from_location(location: str) -> str | None:
    if "#" not in location:
        return None
    candidate = location.rsplit("#", 1)[-1].strip()
    return candidate or None


def _norm_compact(text: str) -> str:
    return "".join(nfc(text).split())


def _is_cjk(char: str) -> bool:
    return bool(char) and "\u4e00" <= char <= "\u9fff"


def _has_tone(syllable: str) -> bool:
    return any(char in _TONE_CHARS for char in syllable)


def _has_heteronym(word: str) -> bool:
    for char in word:
        if not _is_cjk(char):
            continue
        readings = _pinyin(char, style=Style.TONE, heteronym=True, errors="ignore")
        if readings and len(readings[0]) > 1:
            return True
    return False


def _reading_of(word: str) -> str:
    syllables = _pinyin(word.strip(), style=Style.TONE, errors="default")
    return " ".join(item[0] for item in syllables if item and item[0])


def _distribution_flags(counts: dict[str, int], total: int) -> list[str]:
    if total <= 0:
        return []
    flags: list[str] = []
    missing = [letter for letter in LETTERS if counts.get(letter, 0) == 0]
    if missing:
        flags.append("缺字母：" + "、".join(missing))
    values = [counts.get(letter, 0) for letter in LETTERS]
    diff = max(values) - min(values)
    if diff > 1:
        flags.append(f"最大最小差 {diff} > 1")
    highest = max(values)
    if total >= 4 and highest / total >= 0.5:
        most = [letter for letter in LETTERS if counts.get(letter, 0) == highest]
        flags.append(f"明显集中：{most[0]} 占 {highest}/{total}")
    return flags


def _format_letter_counts(counts: dict[str, int], total: int) -> str:
    parts = " ".join(f"{letter}:{counts.get(letter, 0)}" for letter in LETTERS)
    return f"{parts}（{total} 道）"


def _format_type_counts(type_counts: dict[str, int]) -> str:
    if not type_counts:
        return "—"
    return "、".join(f"{code}×{count}" for code, count in type_counts.items())


def _format_status_counts(status_counts: dict[str, int]) -> str:
    if not status_counts:
        return "—"
    return "、".join(f"{status}×{count}" for status, count in status_counts.items())


def _markers(text: str) -> list[int]:
    return [int(match) for match in _DIGIT_MARKER_RE.findall(text)]


def _subquestion_scores(explanation: str) -> dict[int, float]:
    scores: dict[int, float] = {}
    for pattern in _SUBQ_SCORE_RES:
        for match in pattern.finditer(explanation):
            index = int(match.group(1))
            value = float(match.group(2))
            scores.setdefault(index, value)
    return scores


def _pinyin_pairs(questions: list[Question]) -> list[tuple[Question, str, str]]:
    pairs: list[tuple[Question, str, str]] = []
    for question in questions:
        if question.pinyin_hints and question.answer_blanks:
            if len(question.pinyin_hints) == len(question.answer_blanks):
                pairs.extend(
                    (question, hint, word)
                    for hint, word in zip(
                        question.pinyin_hints, question.answer_blanks, strict=True
                    )
                )
    return pairs


def audit_repository(
    repo: Repository,
    *,
    grade: int,
    volume: int,
    units: list[int] | None = None,
    statuses: tuple[str, ...] | list[str] = ("draft",),
    near_threshold: float = 0.80,
) -> AuditReport:
    """对指定范围做只读审计；不修改 `repo` 与任何文件。"""
    if not 0 < near_threshold <= 1:
        raise ValueError("近似重复阈值应在 (0, 1] 之间（默认 0.80）")
    status_list = _normalize_statuses(statuses)

    all_in_volume = [
        item
        for item in repo.loaded
        if item.question.grade == grade and item.question.volume == volume
    ]
    if units is not None:
        report_units = sorted({int(unit) for unit in units})
    else:
        report_units = sorted({item.question.unit for item in all_in_volume})
    unit_set = set(report_units)
    scoped_all = [
        item.question for item in all_in_volume if item.question.unit in unit_set
    ]
    audited = sorted(
        (
            question
            for question in scoped_all
            if question.review_status.value in status_list
        ),
        key=lambda question: question.id,
    )
    units_with_audited = {question.unit for question in audited}
    rel_by_id = {item.question.id: item.rel for item in all_in_volume}

    hard: list[AuditFinding] = []
    suggestions: list[AuditFinding] = []
    validate_errors = 0

    def add_hard(
        question: Question | None,
        *,
        rule: str,
        problem: str,
        evidence: str,
        suggestion: str,
        unit: int | None = None,
    ) -> None:
        hard.append(
            AuditFinding(
                unit=unit
                if unit is not None
                else (question.unit if question else None),
                question_id=question.id if question else None,
                type_code=question.type_code if question else None,
                rule=rule,
                problem=problem,
                evidence=evidence,
                suggestion=suggestion,
            )
        )

    def add_suggestion(
        question: Question | None,
        *,
        rule: str,
        problem: str,
        evidence: str,
        suggestion: str,
        unit: int | None = None,
        type_code: str | None = None,
    ) -> None:
        suggestions.append(
            AuditFinding(
                unit=unit
                if unit is not None
                else (question.unit if question else None),
                question_id=question.id if question else None,
                type_code=(
                    type_code
                    if type_code is not None
                    else (question.type_code if question else None)
                ),
                rule=rule,
                problem=problem,
                evidence=evidence,
                suggestion=suggestion,
            )
        )

    # 范围内容器加载期错误（只取 ERROR；WARNING 由审计规则自行判断）
    for issue in repo.load_errors:
        if issue.severity is not Severity.ERROR:
            continue
        unit = _unit_from_location(issue.location, grade, volume)
        if unit is None or unit not in unit_set:
            continue
        hard.append(
            AuditFinding(
                unit=unit,
                question_id=_question_id_from_location(issue.location),
                type_code=None,
                rule=issue.rule,
                problem=issue.message,
                evidence=issue.location,
                suggestion="修正该单元 YAML 后重新运行审计/校验",
            )
        )

    # 逐题检查
    for question in audited:
        location = f"{rel_by_id.get(question.id, '')}#{question.id}"
        for issue in check_question(question, context_for(repo, question), location):
            if issue.rule == "pinyin.mismatch":
                continue  # 由审计拼音规则统一分级
            if issue.severity is Severity.ERROR:
                validate_errors += 1
                add_hard(
                    question,
                    rule=issue.rule,
                    problem=issue.message,
                    evidence=issue.location,
                    suggestion="按 validate 规则修正该题后重新审计",
                )
            else:
                add_suggestion(
                    question,
                    rule=issue.rule,
                    problem=issue.message,
                    evidence=issue.location,
                    suggestion="人工核对（validate 警告级）",
                )

        _check_choice(question, add_hard, add_suggestion)
        _check_structure(question, add_hard, add_suggestion)
        _check_pinyin(question, repo, add_hard, add_suggestion)
        _check_metadata(question, add_hard)
        _check_text_fields(question, add_hard)

    # 范围内单元文件：文本清洁 + 孤儿材料
    files_checked = 0
    if units_with_audited:
        files_checked = _check_unit_files(
            repo, grade, volume, units_with_audited, add_hard
        )
        _check_orphan_materials(repo, grade, volume, units_with_audited, add_hard)

    # 答案字母分布
    range_counts = {letter: 0 for letter in LETTERS}
    unit_summaries: list[UnitSummary] = []
    for unit in report_units:
        unit_questions = [question for question in audited if question.unit == unit]
        choices = [q for q in unit_questions if q.type_code in {"T4", "T5"}]
        counts = {letter: 0 for letter in LETTERS}
        for question in choices:
            answer = question.answer.strip().upper()
            if answer in counts:
                counts[answer] += 1
                range_counts[answer] += 1
        flags = _distribution_flags(counts, len(choices))
        if flags:
            add_suggestion(
                None,
                unit=unit,
                type_code="T4/T5",
                rule="choice.answer-distribution",
                problem="答案字母分布需关注：" + "；".join(flags),
                evidence=f"T4/T5 共 {len(choices)} 道："
                + _format_letter_counts(counts, len(choices)),
                suggestion="仅报告，不改数据；如需要可在审校时调整选项顺序",
            )
        unit_summaries.append(
            UnitSummary(
                unit=unit,
                total=len(unit_questions),
                status_counts=_canonical_counts(
                    Counter(
                        question.review_status.value for question in unit_questions
                    ),
                    STATUS_ORDER,
                ),
                type_counts=_canonical_counts(
                    Counter(question.type_code for question in unit_questions)
                ),
                choice_letter_counts=counts,
                choice_total=len(choices),
                letter_flags=flags,
                hard_count=sum(1 for finding in hard if finding.unit == unit),
                suggestion_count=0,
            )
        )

    total_choices = sum(summary.choice_total for summary in unit_summaries)
    range_flags = _distribution_flags(range_counts, total_choices)
    if range_flags:
        add_suggestion(
            None,
            unit=None,
            type_code="T4/T5",
            rule="choice.answer-distribution",
            problem="范围合计答案字母分布需关注：" + "；".join(range_flags),
            evidence=(
                f"范围 T4/T5 共 {total_choices} 道："
                + _format_letter_counts(range_counts, total_choices)
            ),
            suggestion="仅报告，不改数据；逐单元见总览表",
        )

    # 重复 / 近似重复
    _check_duplicates(audited, near_threshold, add_hard, add_suggestion)

    # 稳定排序
    hard.sort(key=lambda finding: finding.sort_key())
    suggestions.sort(key=lambda finding: finding.sort_key())

    # 回填每单元建议数（排序后计数）
    for summary in unit_summaries:
        summary.suggestion_count = sum(
            1 for finding in suggestions if finding.unit == summary.unit
        )

    type_counter = Counter(question.type_code for question in audited)
    status_counter = Counter(question.review_status.value for question in audited)
    checked = _checked_lines(
        repo,
        audited,
        hard,
        suggestions,
        files_checked,
        validate_errors,
        near_threshold,
    )
    status_filter = ",".join(status_list)
    return AuditReport(
        grade=grade,
        volume=volume,
        units=report_units,
        status_filter=status_filter,
        statuses=status_list,
        near_threshold=near_threshold,
        total=len(audited),
        status_counts=_canonical_counts(status_counter, STATUS_ORDER),
        type_counts=_canonical_counts(type_counter),
        unit_summaries=unit_summaries,
        range_choice_letter_counts=range_counts,
        range_letter_flags=range_flags,
        hard_errors=hard,
        suggestions=suggestions,
        checked=checked,
    )


# ------------------------------------------------------------------ 选择 / 解析


def _extract_snippet(text: str, start: int, end: int, radius: int = 12) -> str:
    left = max(0, start - radius)
    right = min(len(text), end + radius)
    prefix = "…" if left > 0 else ""
    suffix = "…" if right < len(text) else ""
    return prefix + text[left:right] + suffix


def _check_choice(question: Question, add_hard, add_suggestion) -> None:
    if question.type_code not in {"T4", "T5"}:
        return
    options = [option.strip() for option in question.options]
    if len(options) != 4:
        evidence = f"options 共 {len(options)} 个：{question.options!r}"
        if question.review_status.value == "draft":
            add_hard(
                question,
                rule="choice.options-count",
                problem=f"draft 选择题应有 4 个选项，实际 {len(options)} 个",
                evidence=evidence,
                suggestion="补齐/调整选项为 4 个互不相同的选项，并同步答案字母",
            )
        else:
            add_suggestion(
                question,
                rule="choice.options-count-legacy",
                problem=f"已审/legacy 选择题选项数为 {len(options)}（非 4 项）",
                evidence=evidence,
                suggestion="核对是否为有意保留的 2/3 选项题；新生成题按 4 选项",
            )

    exact_count = question.stem.count(CHOICE_BRACKET)
    if exact_count > 1:
        add_hard(
            question,
            rule="choice.bracket-count",
            problem=f"题干含 {exact_count} 个作答括号「{CHOICE_BRACKET}」（应恰有 1 个）",
            evidence=f"stem={question.stem!r}",
            suggestion="只保留一个题干末尾的（　　）",
        )
    elif exact_count == 1:
        rest = question.stem.replace(CHOICE_BRACKET, "")
        malformed = _MALFORMED_BRACKET_RE.search(rest)
        if malformed:
            add_hard(
                question,
                rule="choice.bracket-format",
                problem=f"题干出现异常括号 {malformed.group()!r}（作答括号应为全角「{CHOICE_BRACKET}」）",
                evidence=f"stem={question.stem!r}",
                suggestion="统一为全角（　　），删除多余括号",
            )

    for field_name, text in [
        ("stem", question.stem),
        *[
            (f"options[{index}]", option)
            for index, option in enumerate(question.options)
        ],
    ]:
        match = _POSITION_DEPENDENT_RE.search(text)
        if match:
            add_hard(
                question,
                rule="choice.position-dependent",
                problem=f"{field_name} 出现依赖选项顺序的表述 {match.group()!r}",
                evidence=f"{field_name}={_clip(text)}",
                suggestion="改写为不依赖字母/位置的内容，或把选项写成具体文字",
            )

    explanation = question.explanation or ""
    if explanation and options:
        answer = question.answer.strip().rstrip("。.").upper()
        valid_answer = answer in LETTERS and LETTERS.index(answer) < len(options)
        for pattern in _POSITIVE_REF_RES:
            for match in pattern.finditer(explanation):
                letter = match.group(1).upper()
                if not valid_answer or letter == answer:
                    continue
                add_hard(
                    question,
                    rule="explanation.answer-conflict",
                    problem=f"解析正向引用选项 {letter}，与答案 {question.answer!r} 不一致",
                    evidence=(
                        f"answer={question.answer!r}；解析原文："
                        f"{_extract_snippet(explanation, match.start(), match.end())}"
                    ),
                    suggestion=f"核对选项重排后解析应引用的字母（当前答案是 {question.answer!r}）",
                )
        for match in _NEGATIVE_REF_RE.finditer(explanation):
            letter = match.group(1).upper()
            if not valid_answer or letter != answer:
                continue
            add_hard(
                question,
                rule="explanation.answer-conflict",
                problem=f"解析否定/排除了答案 {question.answer!r} 所指的选项 {letter}",
                evidence=(
                    f"answer={question.answer!r}；解析原文："
                    f"{_extract_snippet(explanation, match.start(), match.end())}"
                ),
                suggestion="核对解析的否定对象与答案是否搬错位置",
            )
        for match in _QUOTE_REF_RE.finditer(explanation):
            letter = match.group(1).upper()
            quote = match.group(2).strip()
            index = LETTERS.index(letter)
            if index >= len(options) or not quote:
                continue
            quoted = _norm_compact(quote)
            if not quoted:
                continue
            if quoted in _norm_compact(options[index]):
                continue
            owners = [
                LETTERS[position]
                for position, option in enumerate(options)
                if quoted in _norm_compact(option)
            ]
            snippet = _extract_snippet(explanation, match.start(), match.end())
            if owners:
                add_hard(
                    question,
                    rule="explanation.option-quote-mismatch",
                    problem=(
                        f"解析引用 {letter} 项「{quote}」，但该文本当前在 {'、'.join(owners)} 项"
                    ),
                    evidence=(
                        f"旧引用 {letter} 项 → 当前 {'、'.join(owners)} 项；"
                        f"解析原文：{snippet}"
                    ),
                    suggestion="按当前选项顺序同步解析中的字母引用",
                )
            else:
                add_suggestion(
                    question,
                    rule="explanation.option-quote-unverified",
                    problem=f"解析引用 {letter} 项「{quote}」未在任一选项中找到原文",
                    evidence=f"解析原文：{snippet}",
                    suggestion="人工核对是否为概括表述或过期引文",
                )
        referenced: set[str] = set()
        for pattern in _OPTION_REF_RES:
            for match in pattern.finditer(explanation):
                referenced.update(match.group(1).upper())
        for letter in sorted(referenced):
            if LETTERS.index(letter) >= len(options):
                add_hard(
                    question,
                    rule="explanation.letter-out-of-range",
                    problem=f"解析引用了不存在的选项 {letter}（本题只有 {len(options)} 个选项）",
                    evidence=f"options 共 {len(options)} 个；解析引用字母={''.join(sorted(referenced))}",
                    suggestion="核对选项重排后的字母引用",
                )


# ------------------------------------------------------------------ 结构 / 材料


def _check_structure(question: Question, add_hard, add_suggestion) -> None:
    if question.type_code == "T1":
        answer = question.answer.strip()
        if answer and answer not in question.stem:
            add_hard(
                question,
                rule="structure.t1-answer",
                problem="T1 题干未逐字包含待抄句 answer",
                evidence=f"answer={question.answer!r}；stem={_clip(question.stem)}",
                suggestion="让题干中的待抄句与 answer 逐字一致（含全角标点）",
            )

    if question.type_code in {"T12", "T15"}:
        stem_indices = _markers(question.stem)
        answer_indices = _markers(question.answer)
        scores = _subquestion_scores(question.explanation)
        if not stem_indices:
            add_hard(
                question,
                rule="structure.subquestion-count",
                problem="T12/T15 题干无法识别（1）（2）小问编号",
                evidence=f"stem={_clip(question.stem)}",
                suggestion="按「（1）…（2）…」标注小问",
            )
        else:
            expected = list(range(1, len(stem_indices) + 1))
            if stem_indices != expected:
                add_hard(
                    question,
                    rule="structure.subquestion-count",
                    problem=f"题干小问编号不连续：{stem_indices}",
                    evidence=f"stem 小问编号={stem_indices}；期望={expected}",
                    suggestion="把小问编号改为从（1）开始连续递增",
                )
            if answer_indices and answer_indices != stem_indices:
                add_hard(
                    question,
                    rule="structure.subquestion-count",
                    problem=f"题干小问数 {len(stem_indices)} 与答案小问编号 {answer_indices} 不一致",
                    evidence=f"stem 小问={stem_indices}；answer 小问={answer_indices}",
                    suggestion="补齐答案中每个小问的作答",
                )
            if not scores:
                add_suggestion(
                    question,
                    rule="structure.subquestion-unparsed",
                    problem="解析未见「（1）X 分 / 第（1）题 X 分」形式的小问分值，无法自动核对分值合计",
                    evidence=f"score={question.score}；explanation={_clip(question.explanation)}",
                    suggestion="人工核对小问分值与 score 是否一致",
                )
            else:
                scored_indices = sorted(scores)
                if scored_indices != stem_indices:
                    add_hard(
                        question,
                        rule="structure.subquestion-count",
                        problem=f"解析分值标注的小问 {scored_indices} 与题干小问 {stem_indices} 不一致",
                        evidence=f"stem 小问={stem_indices}；解析小问分值={scores}",
                        suggestion="让解析覆盖每个小问并标注分值",
                    )
                total = sum(scores.values())
                if abs(total - question.score) > 1e-9:
                    parts = " + ".join(
                        f"（{index}）{scores[index]:g}" for index in sorted(scores)
                    )
                    add_hard(
                        question,
                        rule="structure.t12-score-sum",
                        problem=f"T12/T15 解析小问分值合计 {total:g} ≠ score {question.score}",
                        evidence=f"{parts} = {total:g}；score={question.score}",
                        suggestion="调整解析小问分值或题目 score，使合计相等",
                    )


def _check_orphan_materials(
    repo: Repository, grade: int, volume: int, units: set[int], add_hard
) -> None:
    for path, bank in repo.bank_files:
        if (bank.grade, bank.volume) != (grade, volume) or bank.unit not in units:
            continue
        used = {
            question.material_id for question in bank.questions if question.material_id
        }
        for material in bank.materials:
            if material.id in used:
                continue
            add_hard(
                None,
                unit=bank.unit,
                rule="material.orphan",
                problem="材料没有任何题目引用（孤儿材料）",
                evidence=(
                    f"{material.id}（{material.title or '无标题'}）@{repo.rel(path)}"
                ),
                suggestion="让题目引用该材料或删除它；只报告不改数据",
            )


# ------------------------------------------------------------------ 拼音


def _check_pinyin(
    question: Question, repo: Repository, add_hard, add_suggestion
) -> None:
    if question.type_code in {"T2", "T3"} and not question.answer_blanks:
        add_hard(
            question,
            rule="pinyin.blanks-missing",
            problem=f"{question.type_code} 缺 answer_blanks",
            evidence=f"answer={question.answer!r}；pinyin_hints={question.pinyin_hints!r}",
            suggestion="补 answer_blanks 并与 answer（全角；连接）及 pinyin_hints 一一对应",
        )

    if question.type_code == "T3":
        for index, hint in enumerate(question.pinyin_hints, 1):
            if hint and hint not in question.stem:
                add_hard(
                    question,
                    rule="pinyin.t3-hint-not-in-stem",
                    problem=f"T3 第 {index} 个拼音提示未出现在题干中",
                    evidence=f"hint={hint!r}；stem={_clip(question.stem)}",
                    suggestion="把该拼音提示按顺序嵌入题干括号位置",
                )

    if not question.pinyin_hints or not question.answer_blanks:
        return
    if len(question.pinyin_hints) != len(question.answer_blanks):
        # 数量不一致已由 validate 的 pinyin.hints-count 报硬错误，这里不重复
        return

    whitelist = repo.pinyin_whitelist
    for index, (hint, word) in enumerate(
        zip(question.pinyin_hints, question.answer_blanks, strict=True), 1
    ):
        syllables = hint.split()
        chars = [char for char in word if _is_cjk(char)]
        if not syllables:
            add_hard(
                question,
                rule="pinyin.invalid-syllable",
                problem=f"第 {index} 空「{word}」的拼音提示为空",
                evidence=f"hint={hint!r}",
                suggestion="补写该空拼音",
            )
            continue
        if len(chars) != len(syllables):
            add_hard(
                question,
                rule="pinyin.char-count",
                problem=(
                    f"第 {index} 空「{word}」汉字数 {len(chars)} 与音节数 {len(syllables)} 不一致"
                ),
                evidence=f"word={word!r}；hint={hint!r}（音节 {syllables}）",
                suggestion="核对答案词与拼音提示是否一一对应",
            )
        if not any(_has_tone(syllable) for syllable in syllables):
            add_hard(
                question,
                rule="pinyin.missing-tone",
                problem=f"第 {index} 空「{word}」的拼音提示完全缺少声调",
                evidence=f"word={word!r}；hint={hint!r}",
                suggestion="补全声调；若为轻声，同一词中至少应有音节带调",
            )
        for syllable in syllables:
            if not _VALID_SYLLABLE_RE.match(syllable):
                add_hard(
                    question,
                    rule="pinyin.invalid-syllable",
                    problem=f"第 {index} 空「{word}」的拼音含异常音节 {syllable!r}",
                    evidence=f"word={word!r}；hint={hint!r}",
                    suggestion="使用带声调的规范汉语拼音音节",
                )
        actual = _reading_of(word)
        if normalize_pinyin(actual) == normalize_pinyin(hint):
            continue
        if whitelist.allows(word, hint):
            continue
        if _has_heteronym(word):
            add_suggestion(
                question,
                rule="pinyin.mismatch-ambiguous",
                problem=(
                    f"第 {index} 空「{word}」提示为 {hint!r}，pypinyin 默认读 {actual!r}，"
                    "未在白名单"
                ),
                evidence=f"word={word!r}；hint={hint!r}；pypinyin={actual!r}",
                suggestion="若为语境多音字请登记 data/knowledge/pinyin-whitelist.yaml；否则改拼音",
            )
        else:
            add_hard(
                question,
                rule="pinyin.mismatch",
                problem=(
                    f"第 {index} 空「{word}」提示为 {hint!r}，与 pypinyin 读音 {actual!r} 不一致"
                ),
                evidence=f"word={word!r}；hint={hint!r}；pypinyin={actual!r}",
                suggestion="按正确读音修改 hint，或确认为规范异读时登记白名单",
            )


# ------------------------------------------------------------------ 元数据 / 文本


def _check_metadata(question: Question, add_hard) -> None:
    bad_types = [
        paper_type.value
        for paper_type in question.paper_types
        if paper_type.value not in ALLOWED_PAPER_TYPES
    ]
    if not question.paper_types or bad_types:
        add_hard(
            question,
            rule="metadata.paper-types",
            problem=f"paper_types 含 V1 非法卷型：{'、'.join(bad_types) or '空'}",
            evidence=f"paper_types={[pt.value for pt in question.paper_types]!r}",
            suggestion="V1 只允许 midterm / final",
        )
    if (
        question.review_status.value == "draft"
        and question.source.value == "generated"
        and question.created_at is None
    ):
        add_hard(
            question,
            rule="metadata.draft-created-at",
            problem="draft 生成题缺 created_at",
            evidence=(
                f"source={question.source.value}；review_status={question.review_status.value}；"
                f"generated_by={question.generated_by is not None}；"
                f"generated_at={question.generated_at is not None}；created_at=None"
            ),
            suggestion="补 created_at 日期（与 generated_at/created_at 口径一致）",
        )


def _field_text_issues(question: Question) -> dict[str, list[str]]:
    hits: dict[str, list[str]] = {}
    fields: list[tuple[str, list[str]]] = [
        ("stem", [question.stem]),
        ("answer", [question.answer]),
        ("explanation", [question.explanation]),
        ("lesson", [question.lesson]),
        ("options", question.options),
        ("answer_blanks", question.answer_blanks),
        ("pinyin_hints", question.pinyin_hints),
    ]
    for field_name, values in fields:
        for index, value in enumerate(values):
            if not isinstance(value, str):
                continue
            label = field_name if len(values) == 1 else f"{field_name}[{index}]"
            for char in value:
                if char in "\n\r":
                    continue
                if char == "\t":
                    hits.setdefault("text.whitespace", []).append(
                        f"{label} 含 Tab：{_clip(value)}"
                    )
                    break
                if unicodedata.category(char) in {"Cc", "Cf"}:
                    hits.setdefault("text.control-char", []).append(
                        f"{label} 含控制/格式字符 U+{ord(char):04X}：{_clip(value)}"
                    )
                    break
            if value != value.strip() or "  " in value or "\t" in value:
                hits.setdefault("text.whitespace", []).append(f"{label}={value!r}")
            for position, char in enumerate(value):
                if char not in _HALF_WIDTH_PUNCT:
                    continue
                previous = value[position - 1] if position > 0 else ""
                following = value[position + 1] if position + 1 < len(value) else ""
                if _is_cjk(previous) or _is_cjk(following):
                    hits.setdefault("text.halfwidth-punctuation", []).append(
                        f"{label} 中文紧邻半角标点 {char!r}："
                        f"{_clip(value[max(0, position - 8) : position + 9])}"
                    )
                    break
    return hits


def _check_text_fields(question: Question, add_hard) -> None:
    hits = _field_text_issues(question)
    problems = {
        "text.control-char": "字段含控制/格式字符（如零宽字符）",
        "text.whitespace": "字段含异常空白（首尾空白/连续半角空格/Tab）",
        "text.halfwidth-punctuation": "中文字段紧邻半角标点",
    }
    suggestions = {
        "text.control-char": "删除不可见控制/格式字符，统一 UTF-8 文本",
        "text.whitespace": "去除首尾空白，合并连续半角空格，避免 Tab",
        "text.halfwidth-punctuation": "改为全角中文标点",
    }
    for rule in ("text.control-char", "text.whitespace", "text.halfwidth-punctuation"):
        evidences = hits.get(rule)
        if not evidences:
            continue
        add_hard(
            question,
            rule=rule,
            problem=problems[rule],
            evidence="；".join(evidences[:3]),
            suggestion=suggestions[rule],
        )


def _check_unit_files(
    repo: Repository, grade: int, volume: int, units: set[int], add_hard
) -> int:
    checked = 0
    for path, bank in repo.bank_files:
        if (bank.grade, bank.volume) != (grade, volume) or bank.unit not in units:
            continue
        checked += 1
        rel = repo.rel(path)
        raw = path.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf"):
            add_hard(
                None,
                unit=bank.unit,
                rule="text.bom",
                problem="单元 YAML 文件带 UTF-8 BOM",
                evidence=f"{rel} 文件头字节 EF BB BF",
                suggestion="以 UTF-8 无 BOM 重新保存",
            )
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            add_hard(
                None,
                unit=bank.unit,
                rule="text.decode",
                problem="单元 YAML 文件不是合法 UTF-8",
                evidence=f"{rel}：{exc}",
                suggestion="以 UTF-8 无 BOM 重新保存",
            )
            continue
        tab_lines: list[str] = []
        trailing_lines: list[str] = []
        control_hits: list[str] = []
        for line_number, line in enumerate(text.splitlines(), 1):
            if "\t" in line:
                tab_lines.append(f"第 {line_number} 行")
            if line.endswith((" ", "\t")):
                trailing_lines.append(f"第 {line_number} 行")
            for char in line:
                if char in "\t":
                    continue
                if unicodedata.category(char) in {"Cc", "Cf"} and char not in "\n\r":
                    control_hits.append(f"第 {line_number} 行 U+{ord(char):04X}")
        if tab_lines or trailing_lines:
            parts: list[str] = []
            if tab_lines:
                parts.append("Tab：" + "、".join(tab_lines[:5]))
            if trailing_lines:
                parts.append("行尾空白：" + "、".join(trailing_lines[:5]))
            add_hard(
                None,
                unit=bank.unit,
                rule="text.whitespace",
                problem="单元 YAML 文件含 Tab 或行尾空白",
                evidence=f"{rel}：" + "；".join(parts),
                suggestion="删除 Tab 与行尾空白",
            )
        if control_hits:
            add_hard(
                None,
                unit=bank.unit,
                rule="text.control-char",
                problem="单元 YAML 文件含控制/格式字符",
                evidence=f"{rel}：" + "、".join(control_hits[:5]),
                suggestion="删除不可见控制/格式字符",
            )
    return checked


# ------------------------------------------------------------------ 重复


def _check_duplicates(
    audited: list[Question], near_threshold: float, add_hard, add_suggestion
) -> None:
    ordered = sorted(audited, key=lambda question: question.id)
    normalized = {question.id: normalize_stem(question.stem) for question in ordered}
    grouped: dict[str, list[Question]] = {}
    for question in ordered:
        key = normalized[question.id]
        if key:
            grouped.setdefault(key, []).append(question)
    for items in grouped.values():
        if len(items) < 2:
            continue
        for first, second in combinations(items, 2):
            same_answer = first.answer.strip() == second.answer.strip()
            evidence = (
                f"{first.id} ↔ {second.id}；题干 NFC 去空白/标点 casefold 后相同；"
                f"答案 {first.answer!r} / {second.answer!r}"
            )
            if same_answer:
                add_hard(
                    first,
                    rule="duplicate.exact",
                    problem=f"题干与答案完全相同：{first.id} 与 {second.id}",
                    evidence=evidence,
                    suggestion="保留一题或区分题干/答案，避免重复题",
                )
            else:
                add_suggestion(
                    first,
                    rule="duplicate.stem",
                    problem=f"题干完全相同但答案不同：{first.id} 与 {second.id}",
                    evidence=evidence,
                    suggestion="核对是否为模板句或并列考点；仅报告",
                )

    for first, second in combinations(ordered, 2):
        key_first = normalized[first.id]
        key_second = normalized[second.id]
        if not key_first or not key_second or key_first == key_second:
            continue
        ratio = SequenceMatcher(None, key_first, key_second).ratio()
        if ratio + 1e-12 < near_threshold:
            continue
        add_suggestion(
            first,
            rule="duplicate.near",
            problem=(
                f"题干近似重复：{first.id} 与 {second.id}"
                f"（相似度 {ratio:.3f} ≥ 阈值 {near_threshold:.2f}）"
            ),
            evidence=(
                f"{first.id} ↔ {second.id}；相似度 {ratio:.3f} ≥ {near_threshold:.2f}"
            ),
            suggestion="人工核对是否模板句/并列考点；仅报告，不改数据",
        )

    combos: dict[tuple[str, tuple[str, ...]], list[Question]] = {}
    for question in ordered:
        if not question.options:
            continue
        key = (question.answer.strip(), tuple(question.options))
        combos.setdefault(key, []).append(question)
    for items in combos.values():
        if len(items) < 2:
            continue
        for first, second in combinations(items, 2):
            add_hard(
                first,
                rule="duplicate.answer-options",
                problem=f"答案与选项组合完全相同：{first.id} 与 {second.id}",
                evidence=(
                    f"{first.id} ↔ {second.id}；answer={first.answer!r}；"
                    f"options={first.options!r}"
                ),
                suggestion="保留一题或调整选项/答案，避免重复题",
            )


# ------------------------------------------------------------------ 检查项摘要


def _checked_lines(
    repo: Repository,
    audited: list[Question],
    hard: list[AuditFinding],
    suggestions: list[AuditFinding],
    files_checked: int,
    validate_errors: int,
    near_threshold: float,
) -> list[str]:
    if not audited:
        return ["无匹配题目：未发现需要修正或核对的问题。"]

    def count_hard(prefixes: tuple[str, ...] = (), rules: tuple[str, ...] = ()) -> int:
        return sum(
            1
            for finding in hard
            if finding.rule in rules
            or any(finding.rule.startswith(prefix) for prefix in prefixes)
        )

    choices = [q for q in audited if q.type_code in {"T4", "T5"}]
    t1 = [q for q in audited if q.type_code == "T1"]
    t7 = [q for q in audited if q.type_code == "T7"]
    t12_15 = [q for q in audited if q.type_code in {"T12", "T15"}]
    t2_3 = [q for q in audited if q.type_code in {"T2", "T3"}]
    pairs = _pinyin_pairs(audited)
    whitelist_pass = 0
    neutral_syllable = 0
    for question, hint, word in pairs:
        syllables = hint.split()
        if any(not _has_tone(syllable) for syllable in syllables) and any(
            _has_tone(syllable) for syllable in syllables
        ):
            neutral_syllable += 1
        if _norm_compact(hint) and normalize_pinyin(
            _reading_of(word)
        ) != normalize_pinyin(hint):
            if repo.pinyin_whitelist.allows(word, hint):
                whitelist_pass += 1
    choice_rules = (
        "stem.missing_bracket",
        "stem.answer_leak",
        "choice.options-count",
    )
    structure_rules = (
        "blanks.mismatch",
        "dictation.mismatch",
        "material.missing",
        "material.dangling",
        "material.orphan",
        "pinyin.hints-count",
        "pinyin.hints-missing",
        "pinyin.blanks-missing",
        "pinyin.t3-hint-not-in-stem",
    )
    dup_suggestions = sum(
        1 for finding in suggestions if finding.rule.startswith("duplicate.")
    )
    dist_suggestions = sum(
        1 for finding in suggestions if finding.rule == "choice.answer-distribution"
    )
    return [
        f"复用 validate 规则：审计范围内校验错误 {validate_errors} 条。",
        (
            f"选择题（T4/T5）：审计 {len(choices)} 道；答案字母/选项互异/解析字母引用/"
            f"作答括号/位置依赖表述检查完成（硬错误 {count_hard(('choice.', 'explanation.'), choice_rules)} 条）。"
        ),
        (
            f"答案字母分布：逐单元与范围合计见总览表；分布异常只报告不改数据"
            f"（建议 {dist_suggestions} 条）。"
        ),
        (
            f"结构与答案对应：T1 {len(t1)} 道、T7 {len(t7)} 道、T12/T15 {len(t12_15)} 道、"
            f"T2/T3 {len(t2_3)} 道；T1/T3/T12/T15 专项核对与 T7/T2/T3 复用 validate（硬错误 "
            f"{count_hard(('structure.',), structure_rules)} 条）。"
        ),
        (
            f"拼音与用字：核对 {len(pairs)} 对拼音提示（白名单放行 {whitelist_pass} 对、"
            f"轻声 {neutral_syllable} 对）；音节数/声调/读音检查完成（硬错误 "
            f"{count_hard(('pinyin.',))} 条）。"
        ),
        (
            f"重复/近似重复：完全重复（NFC + 去空白/标点 + casefold）与近似重复"
            f"（SequenceMatcher 阈值 {near_threshold:.2f}）及相同答案+选项组合检查完成"
            f"（硬错误 {count_hard(('duplicate.',))} 条，建议 {dup_suggestions} 条）。"
        ),
        (
            "元数据与范围：review_status 分布见总览表；draft 生成信息、paper_types 专项检查，"
            f"score/lesson/knowledge_point 复用 validate（硬错误 {count_hard(('metadata.',), ('score.range', 'scope.lesson', 'scope.unit', 'knowledge.undefined', 'knowledge.not-attached', 'source.generated-by-missing', 'source.generated-at-missing'))} 条）。"
        ),
        (
            f"文本清洁：核对 {files_checked} 个单元 YAML 文件的 BOM/控制字符/异常空白，"
            f"以及题目字段的中文紧邻半角标点（硬错误 {count_hard(('text.',))} 条）。"
        ),
    ]


# ------------------------------------------------------------------ 渲染


def render_json(report: AuditReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n"


def _volume_label(volume: int) -> str:
    return "上册" if volume == 1 else "下册"


def _status_label(statuses: list[str]) -> str:
    if statuses == ["draft"]:
        return "仅 draft"
    if statuses == ["draft", "approved"]:
        return "draft + approved"
    if statuses == ["draft", "approved", "rejected"]:
        return "全部状态（draft/approved/rejected）"
    return "、".join(statuses)


def _finding_line(finding: AuditFinding) -> str:
    unit = f"第 {finding.unit} 单元" if finding.unit is not None else "范围合计"
    qid = finding.question_id or "—"
    type_code = finding.type_code or "—"
    return (
        f"- **{unit} · {qid}（{type_code}）** `{finding.rule}`：{finding.problem}；"
        f"证据：{finding.evidence}；建议：{finding.suggestion}"
    )


def render_markdown(report: AuditReport) -> str:
    lines: list[str] = []
    scope_units = (
        "、".join(str(unit) for unit in report.units) if report.units else "无"
    )
    lines.append(
        f"# 题库只读审计报告（{report.grade} 年级{_volume_label(report.volume)} · 单元 {scope_units}）"
    )
    lines.append("")
    lines.append(
        f"- 范围：{report.grade} 年级{_volume_label(report.volume)}；单元：{scope_units}；"
        f"状态：{_status_label(report.statuses)}（{report.status_filter}）"
    )
    lines.append(f"- 近似重复阈值：{report.near_threshold:.2f}")
    lines.append("- 只读保证：本工具未修改、新增或删除 `data/` 下任何文件。")
    lines.append(
        f"- 合计：审计 {report.total} 题；必须修正 {len(report.hard_errors)} 条；"
        f"建议核对 {len(report.suggestions)} 条。"
    )
    lines.append("")
    lines.append("## 总览")
    lines.append("")
    lines.append(
        "| 单元 | 审计题数 | 状态分布 | 题型分布 | T4+T5 答案字母分布 | 必须修正 | 建议核对 |"
    )
    lines.append("|---|---:|---|---|---|---:|---:|")
    for summary in report.unit_summaries:
        letters = (
            _format_letter_counts(summary.choice_letter_counts, summary.choice_total)
            if summary.choice_total
            else "—"
        )
        flags = "；".join(summary.letter_flags)
        if flags:
            letters += f"（{flags}）"
        lines.append(
            f"| 第 {summary.unit} 单元 | {summary.total} | "
            f"{_format_status_counts(summary.status_counts)} | "
            f"{_format_type_counts(summary.type_counts)} | {letters} | "
            f"{summary.hard_count} | {summary.suggestion_count} |"
        )
    total_choices = sum(summary.choice_total for summary in report.unit_summaries)
    range_letters = (
        _format_letter_counts(report.range_choice_letter_counts, total_choices)
        if total_choices
        else "—"
    )
    if report.range_letter_flags:
        range_letters += f"（{'；'.join(report.range_letter_flags)}）"
    lines.append(
        f"| **合计** | **{report.total}** | "
        f"**{_format_status_counts(report.status_counts)}** | "
        f"**{_format_type_counts(report.type_counts)}** | {range_letters} | "
        f"**{len(report.hard_errors)}** | **{len(report.suggestions)}** |"
    )
    lines.append("")
    lines.append("## 必须修正")
    lines.append("")
    if report.hard_errors:
        lines.extend(_finding_line(finding) for finding in report.hard_errors)
    else:
        lines.append("未发现必须修正的问题。")
    lines.append("")
    lines.append("## 建议核对")
    lines.append("")
    if report.suggestions:
        lines.extend(_finding_line(finding) for finding in report.suggestions)
    else:
        lines.append("未发现需要核对的建议项。")
    lines.append("")
    lines.append("## 已确认无问题项")
    lines.append("")
    lines.extend(f"- {line}" for line in report.checked)
    lines.append("")
    return "\n".join(lines)
