"""selection：范围闸门、只读 approved、预览不导出（LSYE-3 验收增补）。"""

from __future__ import annotations

import pytest

from teacher_tiku.data.repository import load_repository
from teacher_tiku.data.writer import write_question_fields
from teacher_tiku.models.enums import PaperType
from teacher_tiku.selection.export_guard import DraftInExportError, assert_exportable
from teacher_tiku.selection.selector import (
    ScopeNotSupported,
    SelectionDataGap,
    select,
)
from tests.test_helpers import unit7_file


def _reopen_as_draft(data_root, *question_ids):
    """LSYE-60 全量 approve 后库里已无 draft：在 data_copy 里按需改回 draft 保住用例。"""
    path = unit7_file(data_root)
    for question_id in question_ids:
        write_question_fields(
            path,
            question_id,
            {"review_status": "draft", "reviewed_by": None, "reviewed_at": None},
        )


def test_default_selection_only_returns_approved(repo):
    result = select(repo, grade=6, volume=1, paper_type="final", unit=7)
    assert result.questions
    for question in result.questions:
        assert question.review_status.value == "approved", f"{question.id} 不是 approved"
    ids = {question.id for question in result.questions}
    # LSYE-60 后 003/013 已 approve，应纳入默认取题；019 仍是 rejected，不得进入
    assert "g6v1u7-003" in ids
    assert "g6v1u7-013" in ids
    assert "g6v1u7-019" not in ids  # rejected


def test_drafts_in_scope_are_reported_even_when_excluded(data_copy):
    _reopen_as_draft(data_copy, "g6v1u7-003", "g6v1u7-013")
    repo = load_repository(data_copy)
    result = select(repo, grade=6, volume=1, paper_type="final", unit=7)
    in_scope_drafts = {
        question.id
        for question in repo.questions()
        if question.review_status.value == "draft"
        and (question.grade, question.volume, question.unit) == (6, 1, 7)
        and PaperType.FINAL in question.paper_types
    }
    assert {question.id for question in result.drafts_in_scope} == in_scope_drafts
    assert {question.id for question in result.drafts_in_scope} == {
        "g6v1u7-003",
        "g6v1u7-013",
    }
    assert result.preview_notice() is None


def test_include_drafts_is_preview_only(data_copy):
    _reopen_as_draft(data_copy, "g6v1u7-003")
    repo = load_repository(data_copy)
    result = select(repo, grade=6, volume=1, paper_type="final", unit=7, include_drafts=True)
    ids = {question.id for question in result.questions}
    assert "g6v1u7-003" in ids
    assert result.preview_notice() is not None
    assert "预览" in (result.preview_notice() or "")
    with pytest.raises(DraftInExportError) as excinfo:
        assert_exportable(result.questions)
    assert "g6v1u7-003" in str(excinfo.value)


def test_approved_selection_passes_export_guard(repo):
    result = select(repo, grade=6, volume=1, paper_type="midterm", unit=7)
    assert_exportable(result.questions)  # 不抛即通过


def test_type_filter_selects_one_type(repo):
    result = select(repo, grade=6, volume=1, paper_type="final", unit=7, type_codes={"T7"})
    assert result.questions
    assert {question.type_code for question in result.questions} == {"T7"}
    # LSYE-60 后第七单元新增的 4 道 T7 也已 approve，与既有 4 道合计 8 道
    assert len(result.questions) == 8


@pytest.mark.parametrize("grade", [1, 2, 3, 4, 5])
def test_grades_outside_v1_are_rejected(repo, grade):
    with pytest.raises(ScopeNotSupported) as excinfo:
        select(repo, grade=grade, volume=1, paper_type="final", unit=7)
    assert "V1 未支持" in str(excinfo.value)


@pytest.mark.parametrize("paper_type", [PaperType.UNIT, PaperType.TOPIC])
def test_unit_and_topic_papers_are_rejected(repo, paper_type):
    with pytest.raises(ScopeNotSupported) as excinfo:
        select(repo, grade=6, volume=1, paper_type=paper_type, unit=7)
    assert "V1 未支持" in str(excinfo.value)


def test_out_of_scope_request_does_not_fall_back_to_grade6(repo):
    with pytest.raises(ScopeNotSupported):
        select(repo, grade=5, volume=1, paper_type="final")
    # 确认没有「静默回退」：异常必须抛出来，而不是返回六年级的题
    assert select(repo, grade=6, volume=1, paper_type="final", unit=7).questions


def test_missing_curriculum_is_a_data_gap_not_a_scope_error(data_copy):
    """LSYE-64 后六下目录已入仓：在隔离 data_copy 里删掉它，仍必须是数据缺口而不是范围错误。"""
    (data_copy / "curriculum" / "grade-6-vol-2.yaml").unlink(missing_ok=True)
    repo = load_repository(data_copy)
    with pytest.raises(SelectionDataGap) as excinfo:
        select(repo, grade=6, volume=2, paper_type="final")
    assert "教材目录" in str(excinfo.value)


def test_unknown_paper_type_is_rejected(repo):
    with pytest.raises(ScopeNotSupported):
        select(repo, grade=6, volume=1, paper_type="期中考试")


def test_volume_out_of_range_is_rejected(repo):
    with pytest.raises(ScopeNotSupported):
        select(repo, grade=6, volume=3, paper_type="final")
