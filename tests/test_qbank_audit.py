"""007 题库只读审计（LSYE-66）：先于实现存在的验收测试。

测试只读真实 `data/`；需要对抗数据的用例一律在 `data_copy` 副本上改，
不触碰仓库内任何题库事实数据。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from teacher_tiku.cli.main import build_parser
from teacher_tiku.cli.main import main as cli_main
from teacher_tiku.data.repository import load_repository
from tests.test_helpers import DATA_SRC

ALL_STATUSES = ("draft", "approved", "rejected")


# ------------------------------------------------------------------ helpers


def _audit_repository(*args, **kwargs):
    from teacher_tiku.audit import audit_repository

    return audit_repository(*args, **kwargs)


def _render_markdown(report) -> str:
    from teacher_tiku.audit import render_markdown

    return render_markdown(report)


def _render_json(report) -> str:
    from teacher_tiku.audit import render_json

    return render_json(report)


def _unit_file(data_root: Path, unit: int) -> Path:
    return data_root / "questions" / "grade-6-vol-1" / f"unit-{unit}.yaml"


def _mutate_question(path: Path, question_id: str, old: str, new: str) -> None:
    """只在指定题目块内做一次字符串替换，避免改到其它题。"""
    text = path.read_text(encoding="utf-8")
    marker = f"  - id: {question_id}\n"
    start = text.index(marker)
    next_marker = text.find("\n  - id: ", start + len(marker))
    end = next_marker if next_marker != -1 else len(text)
    block = text[start:end]
    assert old in block, f"题目 {question_id} 里找不到 {old!r}"
    path.write_text(
        text[:start] + block.replace(old, new, 1) + text[end:],
        encoding="utf-8",
        newline="\n",
    )


def _data_snapshot(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _rules(findings) -> set[str]:
    return {finding.rule for finding in findings}


def _rules_starting(findings, prefix: str) -> list:
    return [finding for finding in findings if finding.rule.startswith(prefix)]


# ------------------------------------------------------- US1：入口 / 范围 / 只读


def test_cli_audit_parser_and_options():
    parser = build_parser()
    args = parser.parse_args(
        [
            "audit",
            "--grade",
            "6",
            "--volume",
            "1",
            "--unit",
            "5,6,7,8",
            "--all",
            "--format",
            "json",
            "--near-threshold",
            "0.9",
            "--out",
            "out/a.json",
        ]
    )
    assert args.command == "audit"
    assert args.grade == 6
    assert args.volume == 1
    assert args.unit == "5,6,7,8"
    assert args.all is True
    assert args.include_approved is False
    assert args.format == "json"
    assert args.near_threshold == 0.9
    assert args.out == "out/a.json"

    with pytest.raises(SystemExit):
        parser.parse_args(
            ["audit", "--grade", "6", "--volume", "1", "--all", "--include-approved"]
        )


def test_cli_audit_default_draft_include_approved_all_and_empty_scope(
    data_copy, capsys
):
    base = ["--data-dir", str(data_copy), "audit", "--grade", "6", "--volume", "1"]

    assert cli_main([*base, "--unit", "5,6,7,8", "--format", "json"]) == 0
    default_payload = json.loads(capsys.readouterr().out)
    assert default_payload["total"] == 0
    assert default_payload["status_filter"] == "draft"
    assert default_payload["hard_errors"] == []
    assert default_payload["suggestions"] == []

    assert (
        cli_main([*base, "--unit", "5,6,7,8", "--include-approved", "--format", "json"])
        == 0
    )
    approved_payload = json.loads(capsys.readouterr().out)
    assert approved_payload["total"] == 166
    assert approved_payload["status_filter"] == "draft,approved"

    assert cli_main([*base, "--unit", "5,6,7,8", "--all", "--format", "json"]) == 0
    all_payload = json.loads(capsys.readouterr().out)
    assert all_payload["total"] == 167
    assert all_payload["status_filter"] == "draft,approved,rejected"
    assert all_payload["status_counts"] == {"approved": 166, "rejected": 1}

    # 空范围用永久为空的第 9 册（V1 只有六上/六下两册，不存在第 9 册题库），
    # 避免后续六下铺量把「尚未铺量所以为空」的旧假设写红。
    assert (
        cli_main(
            [
                "--data-dir",
                str(data_copy),
                "audit",
                "--grade",
                "6",
                "--volume",
                "9",
                "--format",
                "json",
            ]
        )
        == 0
    )
    empty_payload = json.loads(capsys.readouterr().out)
    assert empty_payload["total"] == 0
    assert empty_payload["units"] == []
    assert empty_payload["hard_errors"] == []
    assert empty_payload["suggestions"] == []


def test_audit_repository_scope_filtering(repo):
    unit5 = _audit_repository(repo, grade=6, volume=1, units=[5], statuses=ALL_STATUSES)
    assert unit5.total == 37
    assert [summary.unit for summary in unit5.unit_summaries] == [5]

    units_5_6 = _audit_repository(
        repo, grade=6, volume=1, units=[5, 6], statuses=ALL_STATUSES
    )
    assert units_5_6.total == 74
    assert [summary.unit for summary in units_5_6.unit_summaries] == [5, 6]

    unit7 = _audit_repository(repo, grade=6, volume=1, units=[7], statuses=ALL_STATUSES)
    assert unit7.total == 56
    assert unit7.status_counts == {"approved": 55, "rejected": 1}

    # 未给 --unit 时覆盖该册全部已有单元
    whole_volume = _audit_repository(repo, grade=6, volume=1, statuses=ALL_STATUSES)
    assert [summary.unit for summary in whole_volume.unit_summaries] == list(
        range(1, 9)
    )
    assert whole_volume.total == sum(
        summary.total for summary in whole_volume.unit_summaries
    )


def test_cli_audit_out_writes_only_target_and_keeps_data_readonly(
    data_copy, tmp_path, capsys
):
    before = _data_snapshot(data_copy)
    out_dir = tmp_path / "audit-out"
    out_path = out_dir / "report.md"

    code = cli_main(
        [
            "--data-dir",
            str(data_copy),
            "audit",
            "--grade",
            "6",
            "--volume",
            "1",
            "--unit",
            "5,6,7,8",
            "--all",
            "--out",
            str(out_path),
        ]
    )

    captured = capsys.readouterr()
    assert code == 0
    assert "已生成审计报告" in captured.out
    assert str(out_path) in captured.out
    assert out_path.is_file()
    text = out_path.read_text(encoding="utf-8")
    assert "## 总览" in text
    assert "## 必须修正" in text
    assert "## 建议核对" in text
    assert "## 已确认无问题项" in text
    assert sorted(p.name for p in out_dir.iterdir()) == ["report.md"]
    assert _data_snapshot(data_copy) == before


def test_audit_repository_is_read_only_on_data_copy(data_copy):
    before = _data_snapshot(data_copy)
    repo = load_repository(data_copy)
    report = _audit_repository(
        repo,
        grade=6,
        volume=1,
        units=[5, 6, 7, 8],
        statuses=ALL_STATUSES,
    )
    _render_markdown(report)
    _render_json(report)
    assert _data_snapshot(data_copy) == before


# ------------------------------------------------------- US2：确定性检查项


def test_choice_explanation_positive_reference_conflicts_with_answer(data_copy):
    path = _unit_file(data_copy, 5)
    _mutate_question(
        path,
        "g6v1u5-011",
        "D 项只看到天气热，没有抓住「生长」这个中心。",
        "因此应选 A。",
    )
    report = _audit_repository(
        load_repository(data_copy), grade=6, volume=1, units=[5], statuses=ALL_STATUSES
    )
    hard = [f for f in report.hard_errors if f.question_id == "g6v1u5-011"]
    assert "explanation.answer-conflict" in _rules(hard)
    conflict = next(f for f in hard if f.rule == "explanation.answer-conflict")
    assert "应选 A" in conflict.evidence
    assert "C" in conflict.evidence


def test_choice_explanation_stale_option_quote_points_to_old_and_new_letter(data_copy):
    path = _unit_file(data_copy, 5)
    _mutate_question(
        path,
        "g6v1u5-011",
        "D 项只看到天气热，没有抓住「生长」这个中心。",
        "D 项「总结全文，抒发作者对夏天的喜爱」理解错误。",
    )
    report = _audit_repository(
        load_repository(data_copy), grade=6, volume=1, units=[5], statuses=ALL_STATUSES
    )
    hard = report.hard_errors
    assert "explanation.option-quote-mismatch" in _rules(hard)
    finding = next(f for f in hard if f.rule == "explanation.option-quote-mismatch")
    assert "D" in finding.evidence and "A" in finding.evidence


def test_choice_draft_options_count_bracket_and_position_dependent_errors(data_copy):
    path = _unit_file(data_copy, 5)

    # 1) draft 只有 2 个选项
    _mutate_question(
        path, "g6v1u5-011", "    review_status: approved", "    review_status: draft"
    )
    _mutate_question(path, "g6v1u5-011", "    answer: C\n", "    answer: A\n")
    _mutate_question(
        path,
        "g6v1u5-011",
        "      - 总领全文，点明夏天万物生长迅速的特点\n      - 只交代了夏天的天气十分炎热\n",
        "",
    )
    # 2) 多个作答括号
    _mutate_question(
        path,
        "g6v1u5-011",
        "这句话在全文中的作用是（　　）。",
        "这句话在全文中的作用是（　　）（　　）。",
    )
    # 3) 位置依赖表述
    _mutate_question(
        path, "g6v1u5-012", "      - 生长变化非常迅速", "      - A 和 B 都对"
    )

    report = _audit_repository(
        load_repository(data_copy), grade=6, volume=1, units=[5], statuses=ALL_STATUSES
    )
    hard = report.hard_errors
    assert "choice.options-count" in _rules(hard)
    assert "choice.bracket-count" in _rules(hard)
    assert "choice.position-dependent" in _rules(hard)


def test_choice_answer_distribution_imbalance_is_reported_as_suggestion_only(data_copy):
    path = _unit_file(data_copy, 5)
    # 第 5 单元原本 A4 B3 C3 D3；把两道 A 改成 B → A2 B5 C3 D3，最大最小差 3
    _mutate_question(path, "g6v1u5-019", "    answer: A\n", "    answer: B\n")
    _mutate_question(path, "g6v1u5-023", "    answer: A\n", "    answer: B\n")
    report = _audit_repository(
        load_repository(data_copy), grade=6, volume=1, units=[5], statuses=ALL_STATUSES
    )
    unit5 = next(summary for summary in report.unit_summaries if summary.unit == 5)
    assert "最大最小差 3 > 1" in " ".join(unit5.letter_flags)
    distribution = [
        f for f in report.suggestions if f.rule == "choice.answer-distribution"
    ]
    assert distribution
    unit_level = next(f for f in distribution if f.unit == 5)
    assert "A" in unit_level.evidence and "B" in unit_level.evidence
    # 只报告，不改数据：没有任何 hidden 写盘行为由只读测试覆盖；这里确认不是硬错误
    assert "choice.answer-distribution" not in _rules(report.hard_errors)


def test_structure_t1_t2_t7_t12_t15_hard_errors(data_copy):
    unit5 = _unit_file(data_copy, 5)
    unit6 = _unit_file(data_copy, 6)
    unit8 = _unit_file(data_copy, 8)

    # T1 答案与题干待抄句不逐字一致
    _mutate_question(
        unit5,
        "g6v1u5-036",
        "    answer: 夏天是万物迅速生长的季节。",
        "    answer: 夏天是万物生长的季节。",
    )
    # T2 answer_blanks 与 answer 不一致（复用 validate blanks.mismatch）
    _mutate_question(
        unit5,
        "g6v1u5-002",
        "    answer: 苔藓；菜畦；苞蕾；丰满；稻秧；瀑布",
        "    answer: 苔藓；菜畦；苞蕾；丰满；稻秧；瀑步",
    )
    # T2 缺 answer_blanks
    _mutate_question(
        unit5,
        "g6v1u5-001",
        "    answer_blanks: [迅速, 生物, 跳跃, 棚架, 瓜藤, 草坪]\n",
        "",
    )
    # T7 默写不命中固定文本（复用 validate dictation.mismatch）
    _mutate_question(
        unit6,
        "g6v1u6-028",
        "    answer: 浪淘风簸自天涯",
        "    answer: 浪淘风簸自天涯错",
    )
    # T12 小问分值合计 1+1+3=5 != score 6
    _mutate_question(unit6, "g6v1u6-036", "（3）4 分：", "（3）3 分：")
    # T15 题干小问数（2）与答案解析（3）不一致
    _mutate_question(
        unit8,
        "g6v1u8-036",
        "（3）结合片段，说说阿廖沙为什么觉得「只要外祖母在身边，再暗的屋子也会亮起来」。",
        "",
    )

    report = _audit_repository(
        load_repository(data_copy),
        grade=6,
        volume=1,
        units=[5, 6, 8],
        statuses=ALL_STATUSES,
    )
    hard_rules = _rules(report.hard_errors)
    assert "structure.t1-answer" in hard_rules
    assert "blanks.mismatch" in hard_rules
    assert "pinyin.blanks-missing" in hard_rules
    assert "dictation.mismatch" in hard_rules
    assert "structure.t12-score-sum" in hard_rules
    assert "structure.subquestion-count" in hard_rules


def test_material_orphan_and_dangling_are_hard_errors(data_copy):
    unit6 = _unit_file(data_copy, 6)

    # 让 m-g6v1u6-002 无题引用（孤儿材料）
    _mutate_question(
        unit6,
        "g6v1u6-037",
        "    material_id: m-g6v1u6-002",
        "    material_id: m-g6v1u6-001",
    )
    report = _audit_repository(
        load_repository(data_copy), grade=6, volume=1, units=[6], statuses=ALL_STATUSES
    )
    assert "material.orphan" in _rules(report.hard_errors)
    orphan = next(f for f in report.hard_errors if f.rule == "material.orphan")
    assert "m-g6v1u6-002" in orphan.evidence

    # 悬空 material_id（loader ERROR 复用）
    _mutate_question(
        unit6,
        "g6v1u6-037",
        "    material_id: m-g6v1u6-001",
        "    material_id: m-g6v1u6-999",
    )
    report2 = _audit_repository(
        load_repository(data_copy), grade=6, volume=1, units=[6], statuses=ALL_STATUSES
    )
    assert "material.dangling" in _rules(report2.hard_errors)


def test_pinyin_whitelist_and_neutral_tone_are_not_false_positives(repo):
    # 第 3 单元：疙瘩 gē da / 抽屉 chōu ti（白名单 + 轻声）
    unit3 = _audit_repository(repo, grade=6, volume=1, units=[3], statuses=ALL_STATUSES)
    assert _rules_starting(unit3.hard_errors + unit3.suggestions, "pinyin.") == []

    # 第 7 单元：汤汤 shāng shāng（白名单多音字）
    unit7 = _audit_repository(repo, grade=6, volume=1, units=[7], statuses=ALL_STATUSES)
    assert _rules_starting(unit7.hard_errors + unit7.suggestions, "pinyin.") == []


def test_pinyin_char_count_and_missing_tone_hard_errors(data_copy):
    unit6 = _unit_file(data_copy, 6)
    # 音节数 3 ≠ 汉字数 2
    _mutate_question(
        unit6, "g6v1u6-008", "pinyin_hints: [hàn tiān,", "pinyin_hints: [hàn tiān tiān,"
    )
    report = _audit_repository(
        load_repository(data_copy), grade=6, volume=1, units=[6], statuses=ALL_STATUSES
    )
    hard = [f for f in report.hard_errors if f.question_id == "g6v1u6-008"]
    assert "pinyin.char-count" in _rules(hard)

    # 全无声调（整条提示无调 = 声调缺失，不是轻声）
    _mutate_question(
        unit6, "g6v1u6-008", "pinyin_hints: [hàn tiān tiān,", "pinyin_hints: [han tian,"
    )
    report2 = _audit_repository(
        load_repository(data_copy), grade=6, volume=1, units=[6], statuses=ALL_STATUSES
    )
    hard2 = [f for f in report2.hard_errors if f.question_id == "g6v1u6-008"]
    assert "pinyin.missing-tone" in _rules(hard2)
    finding = next(f for f in hard2 if f.rule == "pinyin.missing-tone")
    assert "han tian" in finding.evidence


def test_metadata_created_at_paper_types_and_validate_rules_reused(data_copy):
    unit5 = _unit_file(data_copy, 5)

    # draft 生成题缺 created_at
    _mutate_question(
        unit5, "g6v1u5-011", "    review_status: approved", "    review_status: draft"
    )
    _mutate_question(unit5, "g6v1u5-011", "    created_at: 2026-12-24\n", "")
    # paper_types 非 V1 合法卷型（topic 在枚举里，但 V1 只支持 midterm/final）
    _mutate_question(
        unit5, "g6v1u5-012", "    paper_types: [final]", "    paper_types: [topic]"
    )
    # 分值区间与知识点合法性复用 validate
    _mutate_question(unit5, "g6v1u5-011", "    score: 2\n", "    score: 99\n")
    _mutate_question(
        unit5,
        "g6v1u5-012",
        "    knowledge_points: [word-meaning, read-infer]",
        "    knowledge_points: [no-such-point]",
    )

    report = _audit_repository(
        load_repository(data_copy), grade=6, volume=1, units=[5], statuses=ALL_STATUSES
    )
    hard_rules = _rules(report.hard_errors)
    assert "metadata.draft-created-at" in hard_rules
    assert "metadata.paper-types" in hard_rules
    assert "score.range" in hard_rules
    assert "knowledge.undefined" in hard_rules


def test_duplicates_exact_vs_suggestion_and_same_answer_options(data_copy):
    unit5 = _unit_file(data_copy, 5)
    stem_011 = (
        "    stem: 「夏天是万物迅速生长的季节。」这句话在全文中的作用是（　　）。\n"
    )
    stem_012 = "    stem: 「昨天是苞蕾，今天是鲜花，明天就变成了小果实。」这句话主要写出了植物（　　）。\n"

    # 同题干同答案 → 硬错误
    _mutate_question(unit5, "g6v1u5-012", stem_012, stem_011)
    _mutate_question(unit5, "g6v1u5-012", "    answer: D\n", "    answer: C\n")
    report = _audit_repository(
        load_repository(data_copy), grade=6, volume=1, units=[5], statuses=ALL_STATUSES
    )
    exact = [f for f in report.hard_errors if f.rule == "duplicate.exact"]
    assert exact
    assert "g6v1u5-011" in exact[0].evidence and "g6v1u5-012" in exact[0].evidence

    # 同题干异答案 → 建议核对（保留相同题干，只把答案改回 D）
    _mutate_question(unit5, "g6v1u5-012", "    answer: C\n", "    answer: D\n")
    report2 = _audit_repository(
        load_repository(data_copy), grade=6, volume=1, units=[5], statuses=ALL_STATUSES
    )
    assert "duplicate.exact" not in _rules(report2.hard_errors)
    stem_dup = [f for f in report2.suggestions if f.rule == "duplicate.stem"]
    assert any(
        "g6v1u5-012" in f.evidence and "g6v1u5-011" in f.evidence for f in stem_dup
    )

    # 相同答案 + 选项组合 → 硬错误（题干保持不同）
    old_options = (
        "    options:\n"
        "      - 一年四季的不同景色\n"
        "      - 花和果实形状的区别\n"
        "      - 需要人们天天浇水\n"
        "      - 生长变化非常迅速\n"
        "    answer: D\n"
    )
    new_options = (
        "    options:\n"
        "      - 总结全文，抒发作者对夏天的喜爱\n"
        "      - 承上启下，引出下文的农谚\n"
        "      - 总领全文，点明夏天万物生长迅速的特点\n"
        "      - 只交代了夏天的天气十分炎热\n"
        "    answer: C\n"
    )
    _mutate_question(unit5, "g6v1u5-012", old_options, new_options)
    report3 = _audit_repository(
        load_repository(data_copy), grade=6, volume=1, units=[5], statuses=ALL_STATUSES
    )
    combo = [f for f in report3.hard_errors if f.rule == "duplicate.answer-options"]
    assert combo
    assert "g6v1u5-011" in combo[0].evidence and "g6v1u5-012" in combo[0].evidence


def test_near_duplicates_threshold_and_stable_ordering(repo):
    low = _audit_repository(
        repo,
        grade=6,
        volume=1,
        units=[5, 6, 7, 8],
        statuses=ALL_STATUSES,
        near_threshold=0.80,
    )
    high = _audit_repository(
        repo,
        grade=6,
        volume=1,
        units=[5, 6, 7, 8],
        statuses=ALL_STATUSES,
        near_threshold=0.95,
    )
    low_rows = [f for f in low.suggestions if f.rule == "duplicate.near"]
    high_rows = [f for f in high.suggestions if f.rule == "duplicate.near"]
    assert low_rows
    assert len(high_rows) < len(low_rows)
    assert all("≥ 0.80" in row.evidence for row in low_rows)

    # 排序稳定且重复运行逐字节一致
    for rows in (low.hard_errors, low.suggestions):
        keys = [
            (row.unit or 0, row.question_id or "", row.rule, row.evidence)
            for row in rows
        ]
        assert keys == sorted(keys)
    again = _audit_repository(
        repo,
        grade=6,
        volume=1,
        units=[5, 6, 7, 8],
        statuses=ALL_STATUSES,
        near_threshold=0.80,
    )
    assert _render_json(low) == _render_json(again)
    assert _render_markdown(low) == _render_markdown(again)


def test_text_cleanliness_bom_whitespace_control_and_halfwidth_punctuation(data_copy):
    unit5 = _unit_file(data_copy, 5)

    # BOM
    raw = unit5.read_bytes()
    unit5.write_bytes(b"\xef\xbb\xbf" + raw)

    # 中文紧邻半角标点、连续半角空格、零宽字符（Cf）
    _mutate_question(
        unit5,
        "g6v1u5-011",
        "这句话是《夏天里的成长》的第一句，也是全文的中心句",
        "这句话是《夏天里的成长》的第一句,也是全文\u200b的中心句",
    )
    _mutate_question(
        unit5,
        "g6v1u5-011",
        "这句话在全文中的作用是（　　）。",
        "这句话在全文中的作用是  （　　）。",
    )

    report = _audit_repository(
        load_repository(data_copy), grade=6, volume=1, units=[5], statuses=ALL_STATUSES
    )
    hard_rules = _rules(report.hard_errors)
    assert "text.bom" in hard_rules
    assert "text.halfwidth-punctuation" in hard_rules
    assert "text.whitespace" in hard_rules
    assert "text.control-char" in hard_rules


# ------------------------------------------------------- US3：报告契约与真实审计


def test_real_clean_scope_has_no_hard_errors_and_report_contract(repo):
    report = _audit_repository(
        repo,
        grade=6,
        volume=1,
        units=[5, 6, 7, 8],
        statuses=ALL_STATUSES,
    )
    assert report.total == 167
    assert report.hard_errors == []
    assert report.total == sum(summary.total for summary in report.unit_summaries)
    assert [summary.unit for summary in report.unit_summaries] == [5, 6, 7, 8]
    assert sum(report.range_choice_letter_counts.values()) == sum(
        summary.choice_total for summary in report.unit_summaries
    )
    # 缺失/差值/明显集中只报告不改数据：5–8 各单元分布均衡（差值 ≤ 1）
    for summary in report.unit_summaries:
        assert "最大最小差" not in " ".join(summary.letter_flags)

    payload = json.loads(_render_json(report))
    expected_keys = {
        "schema_version",
        "grade",
        "volume",
        "units",
        "status_filter",
        "near_duplicate_threshold",
        "total",
        "status_counts",
        "type_counts",
        "unit_summaries",
        "range_choice_letter_counts",
        "range_letter_flags",
        "hard_errors",
        "suggestions",
        "checked",
    }
    assert expected_keys <= set(payload)
    assert payload["total"] == 167
    assert payload["hard_errors"] == []
    assert payload["status_filter"] == "draft,approved,rejected"
    assert payload["near_duplicate_threshold"] == 0.8
    assert payload["checked"]

    markdown = _render_markdown(report)
    for heading in (
        "## 总览",
        "## 必须修正",
        "## 建议核对",
        "## 已确认无问题项",
    ):
        assert heading in markdown
    assert "未发现必须修正的问题" in markdown
    assert "第 5 单元" in markdown and "第 6 单元" in markdown
    assert "167" in markdown


def test_empty_report_markdown_and_json(repo):
    report = _audit_repository(
        repo,
        grade=6,
        volume=1,
        units=[99],
        statuses=("draft",),
    )
    assert report.total == 0
    assert report.hard_errors == []
    assert report.suggestions == []
    markdown = _render_markdown(report)
    assert "未发现必须修正的问题" in markdown
    assert "未发现需要核对的建议项" in markdown
    payload = json.loads(_render_json(report))
    assert payload["total"] == 0
    assert payload["hard_errors"] == []
    assert payload["suggestions"] == []


def test_audit_report_help_text_and_readme_command_doc_sync():
    parser = build_parser()
    help_text = parser.format_help()
    assert "audit" in help_text
    assert "只读" in help_text or "质检" in help_text
    readme = (DATA_SRC.parent / "README.md").read_text(encoding="utf-8")
    assert "teacher-tiku audit" in readme
