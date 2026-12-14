"""确定性的题目内容校验（ADR 0002 §9）。

这个模块既被 `teacher-tiku validate` 用，也被 `review apply` 在回写答案后单题重跑。
所以它的输入是「一道题 + 外部上下文」，输出是 Issue 列表，不抛异常、不写文件。

规则编号与 ADR 0002 §9 的表一致：
  1 schema（由 pydantic 在加载时负责）
  2 题型白名单      -> `type.whitelist`
  3 教材引用完整    -> `scope.*`
  4 答案非空        -> `answer.empty`
  5 选择题自洽      -> `choice.*`
  6 拼音一致（警告）-> `pinyin.mismatch`
  7 古诗文/默写     -> `dictation.mismatch`
  8 分值/知识点     -> `score.range` / `knowledge.*`
  9 分空一致        -> `blanks.mismatch`
 10 状态相关字段    -> `review.*` / `source.*`
 11 题干不泄露答案  -> `stem.answer_leak`（LSYE-36）
 12 选择题作答括号  -> `stem.missing_bracket`（LSYE-36）
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from pypinyin import Style
from pypinyin import pinyin as _pinyin

from teacher_tiku.models.curriculum import Curriculum
from teacher_tiku.models.enums import QuestionSource, ReviewStatus, Severity
from teacher_tiku.models.knowledge import (
    DictationTexts,
    KnowledgePoints,
    LessonMapping,
    normalize_pinyin,
)
from teacher_tiku.models.question import Question
from teacher_tiku.models.question_types import QuestionTypeTable
from teacher_tiku.report import Issue

_OPTION_LETTERS = "ABCDEFGH"

# 题干里引用课文/书名的《……》不属于泄题：标题是定位材料必需的，且不能为了不「提及」
# 而把《草原》《伯牙鼓琴》这种篇名从题干里删掉。泄题判定只看书名号之外的正文。
_TITLE_SPAN_RE = re.compile(r"《[^》]*》")


@dataclass(frozen=True)
class CheckContext:
    curriculum: Curriculum | None
    knowledge: KnowledgePoints
    lesson_mapping: LessonMapping
    question_types: QuestionTypeTable
    dictation: DictationTexts
    pinyin_whitelist: object | None = None  # PinyinWhitelist，允许 None（不启用拼音检查）

    def type_spec(self, code: str):
        return self.question_types.get(code)

    def reading_of(self, word: str) -> str:
        """pypinyin 默认读音，空格分隔、带声调。"""
        syllables = _pinyin(word.strip(), style=Style.TONE, errors="default")
        return " ".join(item[0] for item in syllables if item and item[0])


def check_question(question: Question, ctx: CheckContext, location: str) -> list[Issue]:
    issues: list[Issue] = []
    spec = ctx.type_spec(question.type_code)

    # ---- 2 题型白名单 ----
    if spec is None:
        issues.append(
            Issue(
                Severity.ERROR,
                location,
                f"题型 {question.type_code!r} 不在白名单里",
                "type.whitelist",
            )
        )
    elif not spec.v1_enabled:
        issues.append(
            Issue(
                Severity.ERROR,
                location,
                f"题型 {question.type_code}（{spec.name}）V1 不支持：{spec.spec_ref or '见卷式规格 §4'}",
                "type.whitelist",
            )
        )

    # ---- 3 教材引用完整 ----
    curriculum = ctx.curriculum
    if curriculum is None:
        issues.append(
            Issue(
                Severity.ERROR,
                location,
                f"没有 {question.grade} 年级{'上' if question.volume == 1 else '下'}册的教材目录"
                f"（data/curriculum/grade-{question.grade}-vol-{question.volume}.yaml）",
                "scope.curriculum-missing",
            )
        )
    else:
        unit = curriculum.unit(question.unit)
        if unit is None:
            issues.append(
                Issue(
                    Severity.ERROR,
                    location,
                    f"第 {question.unit} 单元不在教材目录里",
                    "scope.unit",
                )
            )
        elif question.lesson not in unit.lesson_names():
            issues.append(
                Issue(
                    Severity.ERROR,
                    location,
                    f"课文 {question.lesson!r} 不在第 {question.unit} 单元的目录里"
                    f"（现有：{('、'.join(unit.lesson_names()))}）",
                    "scope.lesson",
                )
            )

    # ---- 4 答案非空 ----
    if not question.answer.strip():
        issues.append(Issue(Severity.ERROR, location, "答案为空：answer 不能为空", "answer.empty"))

    # ---- 11 题干泄露答案（LSYE-36；只查填空类 T2/T3）----
    leaked = [
        word
        for word in question.answer_blanks
        if question.type_code in {"T2", "T3"}
        and len(word) >= 2
        and word in _TITLE_SPAN_RE.sub("", question.stem)
    ]
    if leaked:
        issues.append(
            Issue(
                Severity.ERROR,
                location,
                f"题干里出现了本题答案词：{'、'.join(leaked)}"
                "（学生读到题就等于读到答案；改题干或换答案词）",
                "stem.answer_leak",
            )
        )

    # ---- 12 选择题/读音题的作答括号（LSYE-36）----
    if question.type_code in {"T4", "T5"} and "（　　）" not in question.stem:
        issues.append(
            Issue(
                Severity.ERROR,
                location,
                "题干末尾缺作答括号「（　　）」（卷式规格 §4 T4/T5：行内括号是学生落笔的位置）",
                "stem.missing_bracket",
            )
        )

    # ---- 7 古诗文 / 默写逐字命中 ----
    if question.type_code == "T7" and question.answer.strip():
        hit, elsewhere = ctx.dictation.match(
            question.answer,
            grade=question.grade,
            volume=question.volume,
            unit=question.unit,
        )
        if hit is None:
            if elsewhere is not None:
                message = (
                    f"默写答案 {question.answer!r} 只在《{elsewhere.title}》"
                    f"（{elsewhere.grade} 年级第 {elsewhere.unit} 单元）里出现，与本题范围不符"
                )
            else:
                message = (
                    f"默写答案 {question.answer!r} 在固定文本库（data/knowledge/dictation-texts.yaml）"
                    "里逐字找不到，请核对是否漏字或全角标点不一致"
                )
            issues.append(Issue(Severity.ERROR, location, message, "dictation.mismatch"))

    # ---- 5 选择题自洽 / 选项要求 ----
    choice_types = (
        {spec.code for spec in ctx.question_types.types if spec.requires_options} if spec else set()
    )
    if spec is not None and spec.requires_options and not question.options:
        issues.append(
            Issue(
                Severity.ERROR,
                location,
                f"题型 {spec.code} 必须给 options，本题为空",
                "choice.options-missing",
            )
        )
    if question.options:
        issues.extend(_check_choice(question, location))
    elif (
        spec is None
        and question.answer.strip().upper() in _OPTION_LETTERS
        and len(question.answer.strip()) == 1
    ):
        issues.append(
            Issue(
                Severity.ERROR,
                location,
                "答案看起来是选项字母，但本题没有 options",
                "choice.options-missing",
            )
        )
    if spec is not None and spec.requires_options and question.type_code not in choice_types:
        # requires_options 为真但题型集合里没登记，属于数据表自身不一致
        issues.append(
            Issue(
                Severity.ERROR,
                location,
                f"题型表要求 options 但题型集合里未登记 {spec.code}",
                "type.table",
            )
        )

    # ---- 9 分空一致 ----
    if question.answer_blanks:
        expected = "；".join(question.answer_blanks)
        if question.answer.strip() != expected:
            issues.append(
                Issue(
                    Severity.ERROR,
                    location,
                    f"answer 与 answer_blanks 不一致：应为 {'；'.join(question.answer_blanks)!r}，"
                    f"实际为 {question.answer!r}",
                    "blanks.mismatch",
                )
            )

    # ---- 6 拼音一致（警告级）----
    if spec is not None and spec.requires_pinyin_hints and not question.pinyin_hints:
        issues.append(
            Issue(
                Severity.ERROR,
                location,
                f"题型 {spec.code} 必须给 pinyin_hints（拼音提示）",
                "pinyin.hints-missing",
            )
        )
    if question.pinyin_hints:
        issues.extend(_check_pinyin(question, ctx, location))

    # ---- 8 分值区间 ----
    if spec is not None and not spec.score_in_range(question.score):
        issues.append(
            Issue(
                Severity.ERROR,
                location,
                f"分值 {question.score} 不在 {spec.code}（{spec.name}）的区间 "
                f"{spec.score_min}–{spec.score_max} 内",
                "score.range",
            )
        )
    elif spec is None and question.score <= 0:
        issues.append(Issue(Severity.ERROR, location, "分值必须大于 0", "score.range"))

    # ---- 8 知识点：已定义 + 已挂到课文 ----
    defined = ctx.knowledge.ids()
    attached = set(
        ctx.lesson_mapping.of(question.grade, question.volume, question.unit, question.lesson)
    )
    for point_id in question.knowledge_points:
        if point_id not in defined:
            issues.append(
                Issue(
                    Severity.ERROR,
                    location,
                    f"知识点 {point_id!r} 未在 data/knowledge/knowledge-points.yaml 定义（悬空引用）",
                    "knowledge.undefined",
                )
            )
        elif point_id not in attached:
            issues.append(
                Issue(
                    Severity.ERROR,
                    location,
                    f"知识点 {point_id!r}（{ctx.knowledge.name_of(point_id)}）没有挂到课文 "
                    f"{question.lesson!r}（data/knowledge/lesson-mapping.yaml）",
                    "knowledge.not-attached",
                )
            )

    # ---- 10 来源与状态字段 ----
    issues.extend(_check_provenance(question, location))

    # ---- 材料 ----
    if spec is not None and spec.requires_material and not question.material_id:
        issues.append(
            Issue(
                Severity.ERROR,
                location,
                f"题型 {spec.code}（{spec.name}）必须挂 material_id，本题为空",
                "material.missing",
            )
        )

    return issues


def _check_choice(question: Question, location: str) -> list[Issue]:
    issues: list[Issue] = []
    options = [option.strip() for option in question.options]
    if any(not option for option in options):
        issues.append(Issue(Severity.ERROR, location, "选项里有空项", "choice.empty-option"))
    if len(options) < 2:
        issues.append(
            Issue(
                Severity.ERROR,
                location,
                f"选择题至少要 2 个选项，实际 {len(options)} 个",
                "choice.too-few",
            )
        )
    duplicates = {option for option in options if options.count(option) > 1}
    if duplicates:
        issues.append(
            Issue(
                Severity.ERROR,
                location,
                f"选项重复：{('、'.join(sorted(duplicates)))}（两两不同才算选择题）",
                "choice.duplicate",
            )
        )
    answer = question.answer.strip().rstrip("。.")
    letter = answer.upper()
    if len(letter) != 1 or letter not in _OPTION_LETTERS:
        issues.append(
            Issue(
                Severity.ERROR,
                location,
                f"选择题答案必须是选项字母（A–{_OPTION_LETTERS[len(options) - 1]}），实际为 "
                f"{question.answer!r}",
                "choice.answer-not-letter",
            )
        )
    elif _OPTION_LETTERS.index(letter) >= len(options):
        issues.append(
            Issue(
                Severity.ERROR,
                location,
                f"选择题答案 {answer!r} 指向不存在的选项（本题只有 {len(options)} 个选项）",
                "choice.answer-out-of-range",
            )
        )
    return issues


def _check_pinyin(question: Question, ctx: CheckContext, location: str) -> list[Issue]:
    issues: list[Issue] = []
    if question.answer_blanks and len(question.pinyin_hints) != len(question.answer_blanks):
        issues.append(
            Issue(
                Severity.ERROR,
                location,
                f"pinyin_hints 有 {len(question.pinyin_hints)} 条，answer_blanks 有 "
                f"{len(question.answer_blanks)} 条，必须一一对应",
                "pinyin.hints-count",
            )
        )
        return issues

    whitelist = ctx.pinyin_whitelist
    words = question.answer_blanks
    for hint, word in zip(question.pinyin_hints, words, strict=False):
        actual = ctx.reading_of(word)
        if normalize_pinyin(actual) == normalize_pinyin(hint):
            continue
        if (
            whitelist is not None
            and getattr(whitelist, "allows", None)
            and whitelist.allows(word, hint)
        ):
            continue
        issues.append(
            Issue(
                Severity.WARNING,
                location,
                f"拼音与 pypinyin 读音不一致：「{word}」标注为 {hint!r}，pypinyin 默认读 "
                f"{actual!r}；若标注正确请登记到 data/knowledge/pinyin-whitelist.yaml（多音字），"
                "否则进了待校对",
                "pinyin.mismatch",
            )
        )
    return issues


def _check_provenance(question: Question, location: str) -> list[Issue]:
    issues: list[Issue] = []
    if question.source is QuestionSource.GENERATED:
        if question.generated_by is None:
            issues.append(
                Issue(
                    Severity.ERROR,
                    location,
                    "生成题缺 generated_by（模型名 + 提示词版本）",
                    "source.generated-by-missing",
                )
            )
        if question.generated_at is None:
            issues.append(
                Issue(
                    Severity.ERROR, location, "生成题缺 generated_at", "source.generated-at-missing"
                )
            )
        if question.review_status is ReviewStatus.APPROVED and (
            not question.reviewed_by or question.reviewed_at is None
        ):
            issues.append(
                Issue(
                    Severity.ERROR,
                    location,
                    "生成题要 approved 必须写 reviewed_by 与 reviewed_at（没审过不许进正式卷）",
                    "review.unreviewed-approved",
                )
            )
    elif question.generated_by is not None or question.generated_at is not None:
        issues.append(
            Issue(
                Severity.ERROR,
                location,
                f"source={question.source.value} 的题不该有 generated_by / generated_at（来源会失真）",
                "source.generated-fields-spurious",
            )
        )

    if question.review_status is ReviewStatus.REJECTED and not (question.review_note or "").strip():
        issues.append(
            Issue(
                Severity.ERROR,
                location,
                "rejected 的题必须写 review_note，说明为什么驳回",
                "review.rejected-without-note",
            )
        )
    return issues
