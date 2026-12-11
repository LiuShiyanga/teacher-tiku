"""ADR 0002 字段清单与 schema 的双向校验（LSYE-3 验收增补最后一条）。"""

from __future__ import annotations

from pathlib import Path

from teacher_tiku.docs_consistency import (
    check_adr,
    default_adr_path,
    parse_field_block,
    schema_fields,
)


def test_field_block_matches_schema(repo_root: Path):
    report = check_adr(repo_root / "docs" / "adr" / "0002-题库数据模型.md")
    assert report.ok, report.render()


def test_every_model_is_documented(repo_root: Path):
    documented = parse_field_block((repo_root / default_adr_path()).read_text(encoding="utf-8"))
    assert set(documented) == set(schema_fields())


def test_missing_field_in_adr_is_detected(tmp_path, repo_root: Path):
    source = repo_root / "docs" / "adr" / "0002-题库数据模型.md"
    target = tmp_path / "0002.md"
    text = source.read_text(encoding="utf-8")
    text = text.replace("  - explanation\n", "", 1)
    target.write_text(text, encoding="utf-8")

    report = check_adr(target)
    assert not report.ok
    rules = {issue.rule for issue in report.errors}
    assert "docs.field-missing" in rules
    assert any("explanation" in issue.message for issue in report.errors)


def test_extra_field_in_adr_is_detected(tmp_path, repo_root: Path):
    source = repo_root / "docs" / "adr" / "0002-题库数据模型.md"
    target = tmp_path / "0002.md"
    text = source.read_text(encoding="utf-8").replace(
        "  - created_at\n", "  - created_at\n  - not_a_real_field\n", 1
    )
    target.write_text(text, encoding="utf-8")

    report = check_adr(target)
    assert not report.ok
    assert any("not_a_real_field" in issue.message for issue in report.errors)


def test_missing_marker_is_reported(tmp_path, repo_root: Path):
    source = repo_root / "docs" / "adr" / "0002-题库数据模型.md"
    target = tmp_path / "0002.md"
    target.write_text(
        source.read_text(encoding="utf-8").replace("# schema-fields:begin", "（标记被删了）", 1),
        encoding="utf-8",
    )
    report = check_adr(target)
    assert not report.ok
    assert report.errors[0].rule == "docs.parse"
