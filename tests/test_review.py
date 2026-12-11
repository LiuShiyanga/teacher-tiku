"""校对口三条命令的验收（LSYE-3 追加要求 §1 / §3）。"""

from __future__ import annotations

import csv
from pathlib import Path

from teacher_tiku.data.repository import load_repository
from teacher_tiku.review import csv_io
from teacher_tiku.review.service import apply_review, export_drafts, review_stats
from tests.test_helpers import mutate, unit7_file


def _export(data_root: Path, out: Path, **filters):
    repo = load_repository(data_root)
    return export_drafts(repo, out, **filters)


def _set(rows: list[dict[str, str]], question_id: str, **changes: str) -> None:
    for row in rows:
        if row["id"] == question_id:
            row.update(changes)
            return
    raise AssertionError(f"CSV 里没有 {question_id}")


def test_export_only_drafts_and_freezes_columns(tmp_path, data_copy):
    out = tmp_path / "out" / "review-2026-12-11.csv"
    outcome = _export(data_copy, out)
    # LSYE-17 铺量后：第七单元 draft = 既有 2 道 + 本轮 35 道
    assert outcome.count == 37
    assert outcome.snapshot_path.is_file()

    rows = csv_io.read_csv(out)
    ids = [row["id"] for row in rows]
    assert ids == sorted(ids), "导出按 id 排序"
    assert ids[:2] == ["g6v1u7-003", "g6v1u7-013"]
    assert ids[-1] == "g6v1u7-056"
    assert len(set(ids)) == 37

    with out.open("r", encoding="utf-8-sig", newline="") as handle:
        header = next(csv.reader(handle))
    assert tuple(header) == csv_io.CSV_COLUMNS
    assert header[-1] == "审核结果"

    # BOM：Excel 双击打开中文不乱码
    assert out.read_bytes()[:3] == b"\xef\xbb\xbf"


def test_export_include_approved_for_recheck(tmp_path, data_copy):
    out = tmp_path / "review-all.csv"
    outcome = _export(data_copy, out, include_approved=True)
    # 55 = draft 37 + approved 18；rejected 永不进校对清单
    assert outcome.count == 55
    rows = csv_io.read_csv(out)
    assert any(row["id"] == "g6v1u7-014" for row in rows)
    assert all(row["id"] != "g6v1u7-019" for row in rows)


def test_apply_approve_moves_draft_to_approved(tmp_path, data_copy):
    out = tmp_path / "review.csv"
    _export(data_copy, out)
    rows = csv_io.read_csv(out)
    _set(rows, "g6v1u7-013", 审核结果="approve")
    csv_io.write_csv(out, rows)

    repo = load_repository(data_copy)
    outcome = apply_review(repo, out, reviewer="刘老师")
    assert outcome.ok, outcome.render()
    outcomes = {result.question_id: result.outcome for result in outcome.rows}
    assert outcomes["g6v1u7-013"] == "approved"
    assert [result.question_id for result in outcome.rows if result.outcome != "unchanged"] == [
        "g6v1u7-013"
    ]
    assert len(outcome.rows) == 37

    reloaded = load_repository(data_copy)
    question = reloaded.by_id("g6v1u7-013").question
    assert question.review_status.value == "approved"
    assert question.reviewed_by == "刘老师"
    assert question.reviewed_at is not None


def test_apply_reject_requires_and_records_note(tmp_path, data_copy):
    out = tmp_path / "review.csv"
    _export(data_copy, out)
    rows = csv_io.read_csv(out)
    _set(rows, "g6v1u7-003", 审核结果="reject")
    csv_io.write_csv(out, rows)

    outcome = apply_review(load_repository(data_copy), out, reviewer="刘老师")
    assert outcome.ok, outcome.render()
    question = load_repository(data_copy).by_id("g6v1u7-003").question
    assert question.review_status.value == "rejected"
    assert question.review_note


def test_corrupted_approved_answer_is_demoted_with_reason(tmp_path, data_copy):
    """验收：故意把一道 approved 题的答案改错 → apply 后退回 draft 并说明原因。"""
    out = tmp_path / "review-all.csv"
    _export(data_copy, out, include_approved=True)
    rows = csv_io.read_csv(out)
    _set(rows, "g6v1u7-014", 答案="巍巍乎若泰山", 审核结果="approve")
    csv_io.write_csv(out, rows)

    outcome = apply_review(load_repository(data_copy), out, reviewer="刘老师")
    assert outcome.ok, outcome.render()

    demoted = [result for result in outcome.rows if result.question_id == "g6v1u7-014"]
    assert demoted and demoted[0].outcome == "demoted"
    assert "固定文本库" in demoted[0].detail or "逐字找不到" in demoted[0].detail

    question = load_repository(data_copy).by_id("g6v1u7-014").question
    assert question.review_status.value == "draft"
    assert question.review_note and "校验未通过" in question.review_note
    # 错误答案不许回写（拒绝出库）
    assert question.answer == "巍巍乎若太山"
    assert "    answer: 巍巍乎若泰山" not in unit7_file(data_copy).read_text(encoding="utf-8")


def test_edited_answer_without_verdict_goes_back_to_review(tmp_path, data_copy):
    out = tmp_path / "review.csv"
    _export(data_copy, out)
    rows = csv_io.read_csv(out)
    _set(rows, "g6v1u7-013", 答案="天籁之音")
    csv_io.write_csv(out, rows)

    outcome = apply_review(load_repository(data_copy), out, reviewer="刘老师")
    assert outcome.ok, outcome.render()
    question = load_repository(data_copy).by_id("g6v1u7-013").question
    assert question.answer == "天籁之音"
    assert question.review_status.value == "draft"
    assert question.review_note and "重新审定" in question.review_note


def test_concurrent_answer_change_blocks_apply(tmp_path, data_copy):
    """导出后题库被改过：apply 必须报冲突，不许静默覆盖。"""
    out = tmp_path / "review.csv"
    _export(data_copy, out)
    rows = csv_io.read_csv(out)
    _set(rows, "g6v1u7-013", 审核结果="approve")
    csv_io.write_csv(out, rows)

    mutate(
        unit7_file(data_copy),
        "    answer: 余音绕梁",
        "    answer: 高山流水",
    )
    outcome = apply_review(load_repository(data_copy), out, reviewer="刘老师")
    assert not outcome.ok
    assert outcome.conflicts
    assert "答案在导出后被改过" in outcome.conflicts[0].detail
    # 冲突时整体不落盘：另一行也不该被批准
    question = load_repository(data_copy).by_id("g6v1u7-013").question
    assert question.review_status.value == "draft"
    assert question.answer == "高山流水"


def test_conflict_blocks_all_rows(tmp_path, data_copy):
    out = tmp_path / "review.csv"
    _export(data_copy, out)
    rows = csv_io.read_csv(out)
    _set(rows, "g6v1u7-003", 审核结果="approve")
    csv_io.write_csv(out, rows)

    mutate(unit7_file(data_copy), "    answer: 余音绕梁", "    answer: 高山流水")
    outcome = apply_review(load_repository(data_copy), out, reviewer="刘老师")
    assert not outcome.ok
    assert load_repository(data_copy).by_id("g6v1u7-003").question.review_status.value == "draft"


def test_apply_without_snapshot_refuses(tmp_path, data_copy):
    out = tmp_path / "review.csv"
    _export(data_copy, out)
    csv_io.snapshot_path_for(out).unlink()

    outcome = apply_review(load_repository(data_copy), out, reviewer="刘老师")
    assert not outcome.ok
    assert "快照" in outcome.errors[0].detail


def test_apply_rejects_changed_header(tmp_path, data_copy):
    out = tmp_path / "review.csv"
    _export(data_copy, out)
    text = out.read_text(encoding="utf-8-sig")
    out.write_text(text.replace("审核结果", "老师意见", 1), encoding="utf-8-sig")

    outcome = apply_review(load_repository(data_copy), out, reviewer="刘老师")
    assert not outcome.ok
    assert "表头" in outcome.errors[0].detail


def test_apply_rejects_unknown_verdict(tmp_path, data_copy):
    out = tmp_path / "review.csv"
    _export(data_copy, out)
    rows = csv_io.read_csv(out)
    _set(rows, "g6v1u7-013", 审核结果="好")
    csv_io.write_csv(out, rows)

    outcome = apply_review(load_repository(data_copy), out, reviewer="刘老师")
    assert not outcome.ok
    assert "approve / reject" in outcome.errors[0].detail


def test_dry_run_does_not_write(tmp_path, data_copy):
    out = tmp_path / "review.csv"
    _export(data_copy, out)
    rows = csv_io.read_csv(out)
    _set(rows, "g6v1u7-013", 审核结果="approve")
    csv_io.write_csv(out, rows)
    before = unit7_file(data_copy).read_text(encoding="utf-8")

    outcome = apply_review(load_repository(data_copy), out, reviewer="刘老师", dry_run=True)
    assert outcome.ok
    assert unit7_file(data_copy).read_text(encoding="utf-8") == before


def test_review_stats_counts_three_states(tmp_path, data_copy):
    stats = review_stats(load_repository(data_copy))
    assert len(stats) == 1
    stat = stats[0]
    assert (stat.grade, stat.volume, stat.unit) == (6, 1, 7)
    # LSYE-17 的验收数字：第七单元 draft 37 / approved 18 / rejected 1
    assert (stat.draft, stat.approved, stat.rejected, stat.total) == (37, 18, 1, 56)


def test_duplicate_row_ids_are_rejected(tmp_path, data_copy):
    out = tmp_path / "review.csv"
    _export(data_copy, out)
    rows = csv_io.read_csv(out)
    _set(rows, "g6v1u7-013", 审核结果="approve")
    rows.append(dict(rows[-1]))  # 同一 id 两行
    csv_io.write_csv(out, rows)

    outcome = apply_review(load_repository(data_copy), out, reviewer="刘老师")
    assert not outcome.ok
    assert "多次" in outcome.errors[0].detail
    assert load_repository(data_copy).by_id("g6v1u7-013").question.review_status.value == "draft"


# ------------------------------------------------- 按单元导出（第二轮「每单元一份 CSV」）


def test_export_filters_by_unit(tmp_path, data_copy):
    out = tmp_path / "unit7.csv"
    outcome = _export(data_copy, out, unit=7)
    assert outcome.count == 37
    rows = csv_io.read_csv(out)
    assert {row["单元"] for row in rows} == {"第7单元"}


def test_export_on_unit_without_drafts_writes_header_only(tmp_path, data_copy):
    """没有 draft 的单元是正常状态：只写表头、照常写快照，不报错。"""
    out = tmp_path / "unit1.csv"
    outcome = _export(data_copy, out, unit=1)
    assert outcome.count == 0
    assert csv_io.read_csv(out) == []
    text = out.read_text(encoding="utf-8-sig").strip()
    assert text == ",".join(csv_io.CSV_COLUMNS)
    assert outcome.snapshot_path.is_file()


def test_export_filters_by_grade_and_volume(tmp_path, data_copy):
    assert _export(data_copy, tmp_path / "g6v1.csv", grade=6, volume=1).count == 37
    assert _export(data_copy, tmp_path / "g6v2.csv", grade=6, volume=2).count == 0


def test_cli_export_empty_unit_prints_notice_and_exits_zero(tmp_path, data_copy, capsys):
    from teacher_tiku.cli.main import main

    out = tmp_path / "unit1.csv"
    code = main(["--data-dir", str(data_copy), "review", "export", "--unit", "1", "--out", str(out)])
    assert code == 0
    captured = capsys.readouterr()
    assert "第 1 单元没有待审题" in captured.out
    assert csv_io.read_csv(out) == []
