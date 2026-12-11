"""selection：范围闸门、只读 approved、预览不导出（LSYE-3 验收增补）。"""

from __future__ import annotations

import pytest

from teacher_tiku.models.enums import PaperType
from teacher_tiku.selection.export_guard import DraftInExportError, assert_exportable
from teacher_tiku.selection.selector import (
    ScopeNotSupported,
    SelectionDataGap,
    select,
)


def test_default_selection_only_returns_approved(repo):
    result = select(repo, grade=6, volume=1, paper_type="final", unit=7)
    assert result.questions
    for question in result.questions:
        assert question.review_status.value == "approved", f"{question.id} 不是 approved"
    ids = {question.id for question in result.questions}
    assert "g6v1u7-003" not in ids  # draft
    assert "g6v1u7-013" not in ids  # draft
    assert "g6v1u7-019" not in ids  # rejected


def test_drafts_in_scope_are_reported_even_when_excluded(repo):
    result = select(repo, grade=6, volume=1, paper_type="final", unit=7)
    in_scope_drafts = {
        question.id
        for question in repo.questions()
        if question.review_status.value == "draft"
        and (question.grade, question.volume, question.unit) == (6, 1, 7)
        and PaperType.FINAL in question.paper_types
    }
    assert {question.id for question in result.drafts_in_scope} == in_scope_drafts
    assert result.preview_notice() is None


def test_include_drafts_is_preview_only(repo):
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
    assert len(result.questions) == 4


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


def test_missing_curriculum_is_a_data_gap_not_a_scope_error(repo):
    with pytest.raises(SelectionDataGap):
        select(repo, grade=6, volume=2, paper_type="final")


def test_unknown_paper_type_is_rejected(repo):
    with pytest.raises(ScopeNotSupported):
        select(repo, grade=6, volume=1, paper_type="期中考试")


def test_volume_out_of_range_is_rejected(repo):
    with pytest.raises(ScopeNotSupported):
        select(repo, grade=6, volume=3, paper_type="final")
