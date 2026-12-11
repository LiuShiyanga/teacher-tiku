"""校对口三条命令的业务实现（ADR 0002 §10）。

`review export` / `review apply` / `review stats`，不做页面编辑器。
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from pathlib import Path

from teacher_tiku.data.checks import check_question
from teacher_tiku.data.repository import LoadedQuestion, Repository
from teacher_tiku.data.validator import context_for
from teacher_tiku.data.writer import write_question_fields
from teacher_tiku.models.enums import ReviewStatus
from teacher_tiku.models.question import Question
from teacher_tiku.review import csv_io
from teacher_tiku.review.csv_io import (
    VERDICT_APPROVE,
    VERDICT_COLUMN,
    VERDICT_REJECT,
    CsvFormatError,
    fingerprint,
)

# ---------------------------------------------------------------- export


@dataclass
class ExportOutcome:
    csv_path: Path
    snapshot_path: Path
    count: int


def export_drafts(
    repo: Repository,
    out: Path,
    *,
    include_approved: bool = False,
    grade: int | None = None,
    volume: int | None = None,
    unit: int | None = None,
) -> ExportOutcome:
    """导出待审题 CSV + 并发快照。

    `grade` / `volume` / `unit` 是范围过滤（第二轮「每单元一份 CSV」要 `unit`）：
    不给就是全库，行为与之前一致。空范围不是错误——只有表头的 CSV 也照样写。
    """
    wanted = {ReviewStatus.DRAFT}
    if include_approved:
        wanted.add(ReviewStatus.APPROVED)
    selected = [
        item.question
        for item in repo.loaded
        if item.question.review_status in wanted
        and (grade is None or item.question.grade == grade)
        and (volume is None or item.question.volume == volume)
        and (unit is None or item.question.unit == unit)
    ]
    selected.sort(key=lambda question: question.id)
    type_names = {spec.code: spec.name for spec in repo.question_types.types}
    knowledge_names = {point.id: point.name for point in repo.knowledge.points}
    rows = [
        csv_io.row_for(question, type_names=type_names, knowledge_names=knowledge_names)
        for question in selected
    ]
    csv_io.write_csv(out, rows)
    snapshot = csv_io.write_snapshot(out, selected)
    return ExportOutcome(csv_path=out, snapshot_path=snapshot, count=len(selected))


# ----------------------------------------------------------------- apply


@dataclass
class RowResult:
    question_id: str
    outcome: str  # approved / rejected / demoted / unchanged / error / conflict
    detail: str = ""


@dataclass
class ApplyOutcome:
    rows: list[RowResult] = field(default_factory=list)
    conflicts: list[RowResult] = field(default_factory=list)
    errors: list[RowResult] = field(default_factory=list)
    dry_run: bool = False

    def add(self, result: RowResult) -> None:
        if result.outcome == "conflict":
            self.conflicts.append(result)
        elif result.outcome == "error":
            self.errors.append(result)
        else:
            self.rows.append(result)

    @property
    def ok(self) -> bool:
        return not self.conflicts and not self.errors

    def counts(self) -> dict[str, int]:
        tally: dict[str, int] = {}
        for result in [*self.rows, *self.conflicts, *self.errors]:
            tally[result.outcome] = tally.get(result.outcome, 0) + 1
        return tally

    def render(self) -> str:
        lines: list[str] = []
        if self.dry_run:
            lines.append("（试运行，未写盘）")
        for result in [*self.rows, *self.conflicts, *self.errors]:
            lines.append(f"- {result.question_id}：{result.outcome}　{result.detail}".rstrip())
        tally = self.counts()
        summary = "、".join(f"{key} {value}" for key, value in sorted(tally.items())) or "无改动"
        lines.append(f"合计：{summary}")
        return "\n".join(lines)


def apply_review(
    repo: Repository,
    csv_path: Path,
    *,
    reviewer: str,
    dry_run: bool = False,
) -> ApplyOutcome:
    outcome = ApplyOutcome(dry_run=dry_run)
    try:
        rows = csv_io.read_csv(csv_path)
        snapshot = csv_io.read_snapshot(csv_path)
    except CsvFormatError as exc:
        outcome.add(RowResult("-", "error", str(exc)))
        return outcome
    except OSError as exc:
        outcome.add(RowResult("-", "error", f"读不了 CSV：{exc}"))
        return outcome

    snapshot_rows: dict[str, dict[str, str]] = snapshot.get("rows", {})
    today = _dt.date.today()
    plans: list[tuple[LoadedQuestion, dict[str, object], RowResult]] = []
    seen_ids: set[str] = set()

    # ---- 第一阶段：全部行先算清楚，一行都不写 ----
    for row in rows:
        question_id = row.get("id", "").strip()
        if not question_id:
            outcome.add(RowResult("-", "error", "有一行没有 id"))
            continue
        if question_id in seen_ids:
            outcome.add(
                RowResult(question_id, "error", "同一个 id 在 CSV 里出现了多次，无法判断以哪行为准")
            )
            continue
        seen_ids.add(question_id)

        item = repo.by_id(question_id)
        if item is None:
            outcome.add(RowResult(question_id, "error", "题库里没有这个 id（可能已删除或改名）"))
            continue

        conflict = _concurrency_conflict(item, snapshot_rows)
        if conflict is not None:
            outcome.add(RowResult(question_id, "conflict", conflict))
            continue

        stem_conflict = _stem_cell_conflict(item.question, row)
        if stem_conflict is not None:
            outcome.add(RowResult(question_id, "conflict", stem_conflict))
            continue

        verdict = row.get(VERDICT_COLUMN, "").strip().lower()
        if verdict not in ("", VERDICT_APPROVE, VERDICT_REJECT):
            outcome.add(
                RowResult(
                    question_id,
                    "error",
                    f"{VERDICT_COLUMN} 只能是 approve / reject / 空，实际为 {row.get(VERDICT_COLUMN)!r}",
                )
            )
            continue

        updates, result = _plan_row(
            item.question,
            row,
            ctx=context_for(repo, item.question),
            location=f"{item.rel}#{item.question.id}",
            verdict=verdict,
            reviewer=reviewer,
            today=today,
        )
        if result.outcome == "error":
            outcome.add(result)
            continue
        if not updates:
            plans.append((item, updates, result))
            continue

        final = Question.model_validate({**item.question.model_dump(), **updates})
        issues = check_question(final, context_for(repo, final), f"{item.rel}#{final.id}")
        fatal = [issue for issue in issues if issue.severity.value == "error"]
        if fatal:
            outcome.add(
                RowResult(
                    question_id,
                    "error",
                    "回写前校验失败：" + "；".join(issue.message for issue in fatal),
                )
            )
            continue
        plans.append((item, updates, result))

    # 有冲突或结构性错误：整体不落盘（ADR 0002 §10.2），老师改完再跑一次。
    if not outcome.ok:
        return outcome

    # ---- 第二阶段：落盘 ----
    for item, updates, result in plans:
        if not updates:
            outcome.add(result)
            continue
        if not dry_run:
            try:
                write_question_fields(item.path, item.question.id, updates)
            except Exception as exc:  # noqa: BLE001 —— 写盘失败必须如实报出（该文件已回滚）
                outcome.add(RowResult(item.question.id, "error", f"回写失败（已回滚）：{exc}"))
                continue
        outcome.add(result)

    return outcome


def _concurrency_conflict(
    item: LoadedQuestion, snapshot_rows: dict[str, dict[str, str]]
) -> str | None:
    snap = snapshot_rows.get(item.question.id)
    if snap is None:
        return "导出快照里没有这个 id（导出后新增的题不能借这份 CSV 改状态）"
    # 与 CSV「题干」列同一口径（显示口径，含内联拼音），否则带拼音的题会全员误报
    rendered = fingerprint(csv_io.render_stem_for_review(item.question))
    if rendered != snap.get("stem_sha256"):
        return "题干在导出后被改过：拒绝覆盖，请重新导出校对清单"
    if fingerprint(item.question.answer) != snap.get("answer_sha256"):
        return "答案在导出后被改过：拒绝覆盖，请重新导出校对清单"
    return None


def _stem_cell_conflict(question: Question, row: dict[str, str]) -> str | None:
    """CSV 的「题干」是只读的显示口径，改了就是改了。

    `apply` 只用同一渲染函数的结果去比，不会去猜「老师是不是把附加的拼音删了」；
    删掉「（拼音：…）」、改写题面都算题干被改动，必须重新导出，不静默接受。
    """
    cell = (row.get("题干") or "").strip()
    if cell == csv_io.render_stem_for_review(question):
        return None
    return (
        "题干列被改过：CSV 里的题干是导出时的显示口径（含附加的「（拼音：…）」），"
        "与题库当前题干不一致；请重新导出校对清单后再填审核结果"
    )


def _plan_row(
    question: Question,
    row: dict[str, str],
    *,
    ctx,
    location: str,
    verdict: str,
    reviewer: str,
    today: _dt.date,
) -> tuple[dict[str, object], RowResult]:
    updates: dict[str, object] = {}
    new_answer = (row.get("答案") or "").strip()
    answer_changed = bool(new_answer) and new_answer != question.answer

    if answer_changed:
        if question.answer_blanks:
            parts = [part.strip() for part in new_answer.split("；") if part.strip()]
            if len(parts) != len(question.answer_blanks):
                return {}, RowResult(
                    question.id,
                    "error",
                    f"答案改了但空的个数不对：本题有 {len(question.answer_blanks)} 空，"
                    f"CSV 里的答案用「；」分出 {len(parts)} 段；未回写",
                )
            updates["answer"] = "；".join(parts)
            updates["answer_blanks"] = parts
        else:
            updates["answer"] = new_answer

    candidate = (
        question if not updates else Question.model_validate({**question.model_dump(), **updates})
    )
    issues = check_question(candidate, ctx, location)
    errors = [issue.message for issue in issues if issue.severity.value == "error"]
    warnings = [issue.message for issue in issues if issue.severity.value == "warning"]

    if errors:
        # 校验没过：**不写答案**（拒绝出库），只退回 draft 并记原因。
        # 老师改的答案留在 CSV 里，改对了再跑一次 apply 即可。
        reason = "review apply 校验未通过：" + "；".join(errors)
        updates = {"review_status": ReviewStatus.DRAFT, "review_note": reason}
        return updates, RowResult(question.id, "demoted", reason + "（答案未回写）")

    if warnings:
        updates["review_status"] = ReviewStatus.DRAFT
        updates["review_note"] = "拼音待校对：" + "；".join(warnings)
        return updates, RowResult(question.id, "demoted", str(updates["review_note"]))

    if verdict == VERDICT_APPROVE:
        updates["review_status"] = ReviewStatus.APPROVED
        updates["reviewed_by"] = reviewer
        updates["reviewed_at"] = today
        updates["review_note"] = None
        return updates, RowResult(question.id, "approved", f"审定人 {reviewer}")

    if verdict == VERDICT_REJECT:
        updates["review_status"] = ReviewStatus.REJECTED
        note = (question.review_note or "").strip() or f"教师驳回（review apply，{reviewer}）"
        updates["review_note"] = note
        return updates, RowResult(question.id, "rejected", note)

    if answer_changed:
        updates["review_status"] = ReviewStatus.DRAFT
        updates["review_note"] = "答案已修订，需重新审定"
        return updates, RowResult(question.id, "demoted", "答案已修订，需重新审定")

    return {}, RowResult(question.id, "unchanged", "无改动")


# ----------------------------------------------------------------- stats


@dataclass
class UnitStat:
    grade: int
    volume: int
    unit: int
    draft: int = 0
    approved: int = 0
    rejected: int = 0

    @property
    def total(self) -> int:
        return self.draft + self.approved + self.rejected


def review_stats(repo: Repository) -> list[UnitStat]:
    buckets: dict[tuple[int, int, int], UnitStat] = {}
    for item in repo.loaded:
        question = item.question
        key = (question.grade, question.volume, question.unit)
        stat = buckets.setdefault(key, UnitStat(*key))
        if question.review_status is ReviewStatus.DRAFT:
            stat.draft += 1
        elif question.review_status is ReviewStatus.APPROVED:
            stat.approved += 1
        else:
            stat.rejected += 1
    return [buckets[key] for key in sorted(buckets)]


def render_stats(stats: list[UnitStat]) -> str:
    header = f"{'年级':<6}{'册':<6}{'单元':<8}{'草稿':>6}{'已审':>6}{'驳回':>6}{'合计':>6}"
    lines = [header, "-" * 44]
    for stat in stats:
        lines.append(
            f"{csv_io.grade_label(stat.grade):<6}{csv_io.volume_label(stat.volume):<6}"
            f"{'第' + str(stat.unit) + '单元':<8}{stat.draft:>6}{stat.approved:>6}{stat.rejected:>6}{stat.total:>6}"
        )
    total_draft = sum(stat.draft for stat in stats)
    total_approved = sum(stat.approved for stat in stats)
    total_rejected = sum(stat.rejected for stat in stats)
    lines.append("-" * 44)
    lines.append(
        f"{'合计':<6}{'':<6}{'':<8}{total_draft:>6}{total_approved:>6}{total_rejected:>6}"
        f"{total_draft + total_approved + total_rejected:>6}"
    )
    return "\n".join(lines)
