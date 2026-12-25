"""校对口三条命令的验收（LSYE-3 追加要求 §1 / §3）。"""

from __future__ import annotations

import csv
from pathlib import Path

from teacher_tiku.data.repository import load_repository
from teacher_tiku.data.writer import write_question_fields
from teacher_tiku.review import csv_io
from teacher_tiku.review.service import apply_review, export_drafts, review_stats
from tests.test_helpers import mutate, unit7_file


def _export(data_root: Path, out: Path, **filters):
    repo = load_repository(data_root)
    return export_drafts(repo, out, **filters)


def _reopen_as_draft(data_root: Path, *question_ids: str) -> None:
    """LSYE-60 后全库已无 draft：在隔离的 data_copy 里按需把题改回 draft，保住待审流转用例。"""
    path = unit7_file(data_root)
    for question_id in question_ids:
        write_question_fields(
            path,
            question_id,
            {"review_status": "draft", "reviewed_by": None, "reviewed_at": None},
        )


def _set(rows: list[dict[str, str]], question_id: str, **changes: str) -> None:
    for row in rows:
        if row["id"] == question_id:
            row.update(changes)
            return
    raise AssertionError(f"CSV 里没有 {question_id}")


def test_export_only_drafts_and_freezes_columns(tmp_path, data_copy):
    out = tmp_path / "out" / "review-2026-12-11.csv"
    _reopen_as_draft(data_copy, "g6v1u7-014", "g6v1u7-013")
    repo = load_repository(data_copy)
    expected_ids = sorted(
        question.id
        for question in repo.questions()
        if question.review_status.value == "draft"
    )
    outcome = _export(data_copy, out)
    # 期望值从仓库算，不写死整库数字：四个单元的 PR 按任何顺序合都不会互相踩红。
    assert outcome.count == len(expected_ids)
    assert outcome.snapshot_path.is_file()

    rows = csv_io.read_csv(out)
    ids = [row["id"] for row in rows]
    assert ids == sorted(ids), "导出按 id 排序"
    assert ids == expected_ids, "只导出 draft，且每道题只出现一次"

    with out.open("r", encoding="utf-8-sig", newline="") as handle:
        header = next(csv.reader(handle))
    assert tuple(header) == csv_io.CSV_COLUMNS
    assert header[-1] == "审核结果"

    # BOM：Excel 双击打开中文不乱码
    assert out.read_bytes()[:3] == b"\xef\xbb\xbf"


def test_export_include_approved_for_recheck(tmp_path, data_copy):
    out = tmp_path / "review-all.csv"
    repo = load_repository(data_copy)
    expected_count = len(
        [
            question
            for question in repo.questions()
            if question.review_status.value in {"draft", "approved"}
        ]
    )
    outcome = _export(data_copy, out, include_approved=True)
    # draft + approved 进校对清单；rejected 永不进
    assert outcome.count == expected_count
    rows = csv_io.read_csv(out)
    assert any(row["id"] == "g6v1u7-014" for row in rows)
    assert all(row["id"] != "g6v1u7-019" for row in rows)


def test_apply_approve_moves_draft_to_approved(tmp_path, data_copy):
    out = tmp_path / "review.csv"
    _reopen_as_draft(data_copy, "g6v1u7-013")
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
    assert len(outcome.rows) == len(rows), "CSV 每行都要有处理结果"

    reloaded = load_repository(data_copy)
    question = reloaded.by_id("g6v1u7-013").question
    assert question.review_status.value == "approved"
    assert question.reviewed_by == "刘老师"
    assert question.reviewed_at is not None


def test_apply_reject_requires_and_records_note(tmp_path, data_copy):
    out = tmp_path / "review.csv"
    _reopen_as_draft(data_copy, "g6v1u7-003")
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
    _reopen_as_draft(data_copy, "g6v1u7-013")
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
    _reopen_as_draft(data_copy, "g6v1u7-013")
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
    _reopen_as_draft(data_copy, "g6v1u7-003", "g6v1u7-013")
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
    _reopen_as_draft(data_copy, "g6v1u7-013")
    _export(data_copy, out)
    rows = csv_io.read_csv(out)
    _set(rows, "g6v1u7-013", 审核结果="好")
    csv_io.write_csv(out, rows)

    outcome = apply_review(load_repository(data_copy), out, reviewer="刘老师")
    assert not outcome.ok
    assert "approve / reject" in outcome.errors[0].detail


def test_dry_run_does_not_write(tmp_path, data_copy):
    out = tmp_path / "review.csv"
    _reopen_as_draft(data_copy, "g6v1u7-013")
    _export(data_copy, out)
    rows = csv_io.read_csv(out)
    _set(rows, "g6v1u7-013", 审核结果="approve")
    csv_io.write_csv(out, rows)
    before = unit7_file(data_copy).read_text(encoding="utf-8")

    outcome = apply_review(load_repository(data_copy), out, reviewer="刘老师", dry_run=True)
    assert outcome.ok
    assert unit7_file(data_copy).read_text(encoding="utf-8") == before


def test_review_stats_counts_three_states(tmp_path, data_copy):
    repo = load_repository(data_copy)
    stats = review_stats(repo)
    # 铺量后同一册有多个单元：按 (年级, 册, 单元) 取要验的那个单元，不假设只有一个单元。
    by_unit = {(stat.grade, stat.volume, stat.unit): stat for stat in stats}
    unit7 = by_unit[(6, 1, 7)]
    # LSYE-60 把第七单元 37 道 draft 全量 approve 后：draft 0 / approved 55 / rejected 1
    assert (unit7.draft, unit7.approved, unit7.rejected, unit7.total) == (0, 55, 1, 56)
    # 每个单元的三个计数都必须与库里该单元的状态分布一致（不写死单元列表本身）
    for key, stat in by_unit.items():
        in_unit = [
            question.review_status.value
            for question in repo.questions()
            if (question.grade, question.volume, question.unit) == key
        ]
        assert stat.draft == in_unit.count("draft")
        assert stat.approved == in_unit.count("approved")
        assert stat.rejected == in_unit.count("rejected")
        assert stat.total == len(in_unit)


def test_duplicate_row_ids_are_rejected(tmp_path, data_copy):
    out = tmp_path / "review.csv"
    _reopen_as_draft(data_copy, "g6v1u7-013")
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
    outcome = _export(data_copy, out, grade=6, volume=1, unit=7, include_approved=True)
    assert outcome.count == 55, "第七单元 55 道已审题（draft 0）"
    rows = csv_io.read_csv(out)
    assert {row["单元"] for row in rows} == {"第7单元"}
    assert _export(data_copy, tmp_path / "drafts.csv", grade=6, volume=1, unit=7).count == 0


def test_export_on_unit_without_drafts_writes_header_only(tmp_path, data_copy):
    """没有 draft 的单元是正常状态：只写表头、照常写快照，不报错。

    第一到第八单元都有铺量题，六下也已有目录；改用永久为空的第 9 单元
    （不在任何册目录里）当「空单元」，避免后续六下铺量把夹具又写红。
    """
    out = tmp_path / "grade6-vol2-unit9.csv"
    outcome = _export(data_copy, out, grade=6, volume=2, unit=9)
    assert outcome.count == 0
    assert csv_io.read_csv(out) == []
    text = out.read_text(encoding="utf-8-sig").strip()
    assert text == ",".join(csv_io.CSV_COLUMNS)
    assert outcome.snapshot_path.is_file()


def test_export_filters_by_grade_and_volume(tmp_path, data_copy):
    repo = load_repository(data_copy)
    expected = len(
        [
            question
            for question in repo.questions()
            if question.review_status.value == "draft"
            and (question.grade, question.volume) == (6, 1)
        ]
    )
    assert _export(data_copy, tmp_path / "g6v1.csv", grade=6, volume=1).count == expected
    expected_volume_2 = len(
        [
            question
            for question in repo.questions()
            if question.review_status.value == "draft"
            and (question.grade, question.volume) == (6, 2)
        ]
    )
    assert (
        _export(data_copy, tmp_path / "g6v2.csv", grade=6, volume=2).count
        == expected_volume_2
    )


# ------------------------------------- 题干内联拼音（显示口径，LSYE-26）


def test_export_inlines_pinyin_hints_at_stem_end(tmp_path, data_copy):
    """T2「看拼音，写词语」的题干末尾必须带出全部拼音，老师才核对得了答案。"""
    out = tmp_path / "unit7.csv"
    _export(data_copy, out, grade=6, volume=1, unit=7, include_approved=True)
    rows = csv_io.read_csv(out)

    question = load_repository(data_copy).by_id("g6v1u7-022").question
    row = next(row for row in rows if row["id"] == question.id)
    suffix = "（拼音：" + "／".join(question.pinyin_hints) + "）"

    assert row["题干"] == question.stem + suffix
    assert row["题干"].endswith(suffix)
    for hint in question.pinyin_hints:
        assert row["题干"].count(hint) == 1


def test_pinyin_suffix_follows_period_without_extra_punctuation(data_copy):
    """题干已以「。」结尾也直接接「（拼音：…）」，不补标点。"""
    question = load_repository(data_copy).by_id("g6v1u7-001").question
    assert csv_io.render_stem_for_review(question) == (
        "看拼音，写词语。"
        "（拼音：qín xián／wēi wēi／shāng shāng／jǐn náng／fǔ zhǎng／miù yǐ）"
    )


def test_export_keeps_stem_without_pinyin_hints_intact(tmp_path, data_copy):
    """无 pinyin_hints 的题型逐字不变（T4 等 14 列口径不动）。"""
    out = tmp_path / "unit7.csv"
    _export(data_copy, out, grade=6, volume=1, unit=7, include_approved=True)
    rows = csv_io.read_csv(out)

    question = load_repository(data_copy).by_id("g6v1u7-032").question
    row = next(row for row in rows if row["id"] == question.id)
    assert question.pinyin_hints == []
    assert row["题干"] == question.stem
    assert "（拼音：" not in row["题干"]


def test_export_does_not_repeat_pinyin_already_in_stem(tmp_path, data_copy):
    """T3 的语段本来就把拼音写在括号里：不重复追加，题干逐字不变。"""
    out = tmp_path / "unit7.csv"
    _export(data_copy, out, grade=6, volume=1, unit=7, include_approved=True)
    rows = csv_io.read_csv(out)

    question = load_repository(data_copy).by_id("g6v1u7-030").question
    row = next(row for row in rows if row["id"] == question.id)
    assert question.pinyin_hints, "测试前提：030 是带拼音提示的 T3"
    assert row["题干"] == question.stem
    assert "（拼音：" not in row["题干"]


def test_apply_untouched_export_is_all_unchanged(tmp_path, data_copy):
    """导出 → 一个单元格都不改 → 直接 apply：全部 unchanged，不报冲突。

    这是本 issue 的回归护城河：CSV 存显示口径、题库存原始 stem，
    apply 若拿 CSV 题干去比原始 stem，这里会整批判「题干被并发改过」。
    """
    out = tmp_path / "unit7.csv"
    outcome_export = _export(data_copy, out, grade=6, volume=1, unit=7, include_approved=True)
    outcome = apply_review(load_repository(data_copy), out, reviewer="刘老师")

    assert outcome_export.count == 55
    assert outcome.ok, outcome.render()
    assert not outcome.conflicts and not outcome.errors
    assert outcome.counts() == {"unchanged": outcome_export.count}
    assert all(result.outcome == "unchanged" for result in outcome.rows)


def test_apply_verdict_change_on_pinyin_row_succeeds(tmp_path, data_copy):
    """只改「审核结果」列：带拼音的 T2 行照常生效，不被显示口径误判成改动。"""
    out = tmp_path / "unit7.csv"
    _reopen_as_draft(data_copy, "g6v1u7-022")
    _export(data_copy, out, grade=6, volume=1, unit=7)
    rows = csv_io.read_csv(out)
    _set(rows, "g6v1u7-022", 审核结果="approve")
    csv_io.write_csv(out, rows)

    outcome = apply_review(load_repository(data_copy), out, reviewer="刘老师")
    assert outcome.ok, outcome.render()
    outcomes = {result.question_id: result.outcome for result in outcome.rows}
    assert outcomes["g6v1u7-022"] == "approved"
    question = load_repository(data_copy).by_id("g6v1u7-022").question
    assert question.review_status.value == "approved"
    assert question.reviewed_by == "刘老师"


def test_apply_answer_change_on_row_without_pinyin_still_works(tmp_path, data_copy):
    """改「答案」列：既有语义不变（无拼音的行不会被新口径牵连）。"""
    out = tmp_path / "unit7.csv"
    _reopen_as_draft(data_copy, "g6v1u7-032")
    _export(data_copy, out, grade=6, volume=1, unit=7)
    rows = csv_io.read_csv(out)
    _set(rows, "g6v1u7-032", 答案="B")
    csv_io.write_csv(out, rows)

    outcome = apply_review(load_repository(data_copy), out, reviewer="刘老师")
    assert outcome.ok, outcome.render()
    question = load_repository(data_copy).by_id("g6v1u7-032").question
    assert question.answer == "B"
    assert question.review_status.value == "draft"
    assert question.review_note and "重新审定" in question.review_note


def test_apply_detects_removed_pinyin_suffix_as_stem_edit(tmp_path, data_copy):
    """老师把附加的「（拼音：…）」删掉再交回：判题干被改动并指出行 id，且整体不落盘。"""
    out = tmp_path / "unit7.csv"
    _reopen_as_draft(data_copy, "g6v1u7-022", "g6v1u7-013")
    _export(data_copy, out, grade=6, volume=1, unit=7)
    rows = csv_io.read_csv(out)
    edited = next(row for row in rows if row["id"] == "g6v1u7-022")
    edited["题干"] = edited["题干"].split("（拼音：")[0]
    _set(rows, "g6v1u7-013", 审核结果="approve")
    csv_io.write_csv(out, rows)

    outcome = apply_review(load_repository(data_copy), out, reviewer="刘老师")
    assert not outcome.ok
    assert [conflict.question_id for conflict in outcome.conflicts] == ["g6v1u7-022"]
    assert "题干" in outcome.conflicts[0].detail
    # 有冲突整体不落盘：同一批的 approve 也不生效
    reloaded = load_repository(data_copy)
    assert reloaded.by_id("g6v1u7-022").question.review_status.value == "draft"
    assert reloaded.by_id("g6v1u7-013").question.review_status.value == "draft"


def test_cli_export_empty_unit_prints_notice_and_exits_zero(tmp_path, data_copy, capsys):
    """空单元用永久为空的第 9 单元验证提示，不依赖六下铺量进度。"""
    from teacher_tiku.cli.main import main

    out = tmp_path / "grade6-vol2-unit9.csv"
    code = main(
        [
            "--data-dir",
            str(data_copy),
            "review",
            "export",
            "--grade",
            "6",
            "--volume",
            "2",
            "--unit",
            "9",
            "--out",
            str(out),
        ]
    )
    assert code == 0
    captured = capsys.readouterr()
    assert "第 9 单元没有待审题" in captured.out
    assert csv_io.read_csv(out) == []
