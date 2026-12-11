"""出题（selection）：按范围取题，只读 approved（ADR 0002 §5、§7）。

V1 范围（需求基线 §2）：六年级上/下册 × 期中/期末。
范围外**直接报错**，不回退参数——静默回退会让老师拿到不是自己要的卷子。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from teacher_tiku.data.repository import Repository
from teacher_tiku.models.enums import PaperType, ReviewStatus
from teacher_tiku.models.question import Question

V1_GRADES = frozenset({6})
V1_PAPER_TYPES = frozenset({PaperType.MIDTERM, PaperType.FINAL})

_PAPER_TYPE_LABELS = {
    PaperType.UNIT: "单元卷",
    PaperType.MIDTERM: "期中卷",
    PaperType.FINAL: "期末卷",
    PaperType.TOPIC: "专项练习卷",
}


class ScopeNotSupported(RuntimeError):
    """请求超出 V1 范围。CLI 必须非零退出，不许回退到六年级参数。"""


class SelectionDataGap(RuntimeError):
    """范围合法但数据没铺到（教材目录 / 题目缺）。"""


@dataclass
class SelectionResult:
    grade: int
    volume: int
    paper_type: PaperType
    unit: int | None = None
    type_codes: set[str] = field(default_factory=set)
    questions: list[Question] = field(default_factory=list)
    drafts_in_scope: list[Question] = field(default_factory=list)
    include_drafts: bool = False

    @property
    def has_drafts(self) -> bool:
        return bool(self.drafts_in_scope) or any(
            question.review_status is not ReviewStatus.APPROVED for question in self.questions
        )

    def preview_notice(self) -> str | None:
        if not self.include_drafts:
            return None
        return (
            f"预览模式：范围命中 {len(self.drafts_in_scope)} 道未审定（draft）题，"
            "这些题只能看，不能进正式卷。"
        )


def select(
    repo: Repository,
    *,
    grade: int,
    volume: int,
    paper_type: PaperType | str,
    unit: int | None = None,
    type_codes: set[str] | None = None,
    include_drafts: bool = False,
) -> SelectionResult:
    resolved_type = check_scope(
        repo, grade=grade, volume=volume, paper_type=paper_type, unit=unit
    )

    # ---- 2. 目录与数据 ----
    curriculum = repo.curriculum_of(grade, volume)
    if curriculum is None:  # check_scope 已拦，这里留一层兜底
        raise SelectionDataGap(
            f"还没有 {grade} 年级{'上' if volume == 1 else '下'}册的教材目录"
            f"（data/curriculum/grade-{grade}-vol-{volume}.yaml）。题库铺量见 ADR 0002 §12。"
        )

    # ---- 3. 取题：默认只读 approved ----
    approved = _query(repo, grade, volume, unit, type_codes, ReviewStatus.APPROVED, resolved_type)
    drafts = _query(repo, grade, volume, unit, type_codes, ReviewStatus.DRAFT, resolved_type)

    questions = [item.question for item in approved]
    if include_drafts:
        questions.extend(item.question for item in drafts)

    result = SelectionResult(
        grade=grade,
        volume=volume,
        paper_type=resolved_type,
        unit=unit,
        type_codes=set(type_codes or ()),
        questions=questions,
        drafts_in_scope=[item.question for item in drafts],
        include_drafts=include_drafts,
    )
    result.questions.sort(key=lambda question: (question.unit, question.id))
    return result


def check_scope(
    repo: Repository,
    *,
    grade: int,
    volume: int,
    paper_type: PaperType | str,
    unit: int | None = None,
) -> PaperType:
    """只查 V1 范围与目录/单元是否存在，不取题；返回解析后的卷型。

    组卷入口要在读配比之前先过这道闸门：超范围必须报「V1 仅支持……」并返回 2，
    不能被「缺配比」这类数据错误抢先（LSYE-4 的入口契约）。
    """
    resolved_type = _resolve_paper_type(paper_type)

    # ---- 1. V1 范围闸门：超范围直接报错，不回退 ----
    if grade not in V1_GRADES:
        raise ScopeNotSupported(
            f"V1 未支持：{grade} 年级。当前只支持六年级上册/下册（期中卷、期末卷）。"
        )
    if resolved_type not in V1_PAPER_TYPES:
        raise ScopeNotSupported(
            f"V1 未支持：{_PAPER_TYPE_LABELS.get(resolved_type, resolved_type.value)}。"
            "当前只支持期中卷、期末卷；单元卷与专项卷等卷式样本补齐后再开放。"
        )
    if volume not in (1, 2):
        raise ScopeNotSupported(f"V1 未支持：第 {volume} 册。册次只有 1（上册）/ 2（下册）。")

    curriculum = repo.curriculum_of(grade, volume)
    if curriculum is None:
        raise SelectionDataGap(
            f"还没有 {grade} 年级{'上' if volume == 1 else '下'}册的教材目录"
            f"（data/curriculum/grade-{grade}-vol-{volume}.yaml）。题库铺量见 ADR 0002 §12。"
        )
    if unit is not None and curriculum.unit(unit) is None:
        raise SelectionDataGap(
            f"第 {unit} 单元不在 {grade} 年级{'上' if volume == 1 else '下'}册目录里"
            f"（现有单元：{'、'.join(str(item.unit) for item in curriculum.units)}）"
        )
    return resolved_type


def _query(
    repo: Repository,
    grade: int,
    volume: int,
    unit: int | None,
    type_codes: set[str] | None,
    review_status: ReviewStatus,
    paper_type: PaperType,
) -> list:
    hits = repo.query(
        grade=grade,
        volume=volume,
        unit=unit,
        type_codes=type_codes,
        review_status=review_status,
    )
    return [item for item in hits if paper_type in item.question.paper_types]


def _resolve_paper_type(value: PaperType | str) -> PaperType:
    if isinstance(value, PaperType):
        return value
    text = str(value).strip().lower()
    aliases = {
        "midterm": PaperType.MIDTERM,
        "final": PaperType.FINAL,
        "unit": PaperType.UNIT,
        "topic": PaperType.TOPIC,
        "期中": PaperType.MIDTERM,
        "期末": PaperType.FINAL,
        "单元": PaperType.UNIT,
        "专项": PaperType.TOPIC,
    }
    if text in aliases:
        return aliases[text]
    raise ScopeNotSupported(
        f"无法识别的卷型 {value!r}：只接受 midterm / final / unit / topic（或期中/期末/单元/专项）。"
    )
