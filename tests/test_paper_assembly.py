"""Feature 002 的测试：组卷引擎（规则 → 结构化试卷）与闭环渲染入口。

TDD：本文件先于实现存在（`specs/002-paper-assembly/tasks.md` T001 / T002）。
实现任务 T003～T009 完成前全红是**预期状态**，不是回归；先让它们红，再由实现转绿——
不要删测试或放宽断言。

夹具题库：不新增仓库里的题库数据文件（LSYE-4 硬约束），测试在临时目录里按需造题；
题量与分值按 `data/config/paper-profiles.yaml` 的配比铺，够三部分即可。
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from teacher_tiku.data.repository import load_repository
from teacher_tiku.data.validator import validate_repository
from teacher_tiku.models.paper_profile import PaperProfileTable

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_SRC = REPO_ROOT / "data"

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

# 夹具供给：type_code -> (单题分值, 题数)。数量比任一 profile 的需求多，留出打乱/替换空间。
SUPPLY: dict[str, tuple[int, int]] = {
    "T1": (3, 3),
    "T2": (6, 6),
    "T4": (2, 10),
    "T5": (2, 4),
    "T6": (2, 3),
    "T7": (2, 6),
    "T8": (3, 3),
    "T12": (6, 3),
    "T13": (3, 8),
    "T14": (4, 4),
    "T15": (6, 3),
    "T16": (30, 2),
}


def _profile_table(data_root: Path) -> PaperProfileTable:
    return PaperProfileTable.model_validate(
        yaml.safe_load(
            (data_root / "config" / "paper-profiles.yaml").read_text("utf-8")
        )
    )


def _question(
    question_id: str,
    type_code: str,
    score: int,
    unit: int,
    *,
    review_status: str = "approved",
) -> dict:
    data = {
        "id": question_id,
        "grade": 6,
        "volume": 1,
        "unit": unit,
        "lesson": "文言文二则",
        "paper_types": ["midterm", "final"],
        "type_code": type_code,
        "knowledge_points": ["ciyu"],
        "stem": f"{type_code} 夹具题 {question_id}",
        "answer": "夹具答案",
        "explanation": "夹具题，仅供组卷测试使用，不是题库数据。",
        "difficulty": "easy",
        "score": score,
        "source": "own",
        "review_status": review_status,
        "created_at": "2026-12-11",
    }
    if type_code in {"T4", "T5"}:
        data["options"] = ["夹具选项甲", "夹具选项乙", "夹具选项丙", "夹具选项丁"]
        data["answer"] = "A"
    if review_status == "approved":
        data["reviewed_by"] = "测试"
        data["reviewed_at"] = "2026-12-11"
    return data


def _write_bank(path: Path, unit: int, questions: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "grade": 6,
        "volume": 1,
        "unit": unit,
        "questions": questions,
    }
    path.write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )


def write_fixture_bank(
    data_root: Path,
    *,
    supply: dict[str, tuple[int, int]] | None = None,
    extra_unit6: bool = True,
    spread_units: tuple[int, ...] = (1, 2, 3, 4),
) -> Path:
    """把临时 data 目录的题库换成夹具题库（题量按供给表铺）。

    第七单元保留整套供给（`--units 7` 的用例要用）；`spread_units` 里的每个单元
    再各写一份**不含 T1** 的同款供给，让「期中默认取 1–4 单元」有足够题可组。
    T1（抄写句子）只放在第七单元：期末配比要 1 道 T1，于是「期末能选中第七单元」
    是确定性的，不靠 random seed 抽中。
    """
    for path in (data_root / "questions").rglob("*.yaml"):
        path.unlink()

    supply = SUPPLY if supply is None else supply
    unit7: list[dict] = []
    index = 0
    for type_code, (score, count) in supply.items():
        for _ in range(count):
            index += 1
            unit7.append(_question(f"g6v1u7-{index:03d}", type_code, score, 7))
    _write_bank(data_root / "questions" / "grade-6-vol-1" / "unit-7.yaml", 7, unit7)

    for unit in spread_units:
        spread: list[dict] = []
        index = 0
        for type_code, (score, count) in supply.items():
            if type_code == "T1":
                continue
            for _ in range(count):
                index += 1
                spread.append(
                    _question(f"g6v1u{unit}-{index:03d}", type_code, score, unit)
                )
        _write_bank(
            data_root / "questions" / "grade-6-vol-1" / f"unit-{unit}.yaml", unit, spread
        )

    if extra_unit6:
        # 第六单元放两道 T4：用来证明 --units 真的限制了取题范围。
        unit6 = [_question(f"g6v1u6-{i:03d}", "T4", 2, 6) for i in (1, 2)]
        _write_bank(data_root / "questions" / "grade-6-vol-1" / "unit-6.yaml", 6, unit6)
    return data_root


def run_cli(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "teacher_tiku.cli", *args],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )


def build_json(data_root: Path, out: Path, *extra: str) -> dict:
    # 学年没有默认值：正常组卷必须显式给一个；`*extra` 放在后面可覆盖它。
    result = run_cli(
        "--data-dir",
        str(data_root),
        "build-paper",
        "--grade",
        "6",
        "--volume",
        "1",
        "--exam",
        "midterm",
        "--out",
        str(out),
        "--academic-year",
        "2025-2026",
        *extra,
    )
    assert result.returncode == 0, (
        f"build-paper 失败（exit {result.returncode}）：{result.stderr}"
    )
    return json.loads(out.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------
# US1：规则 → Paper JSON
# --------------------------------------------------------------------------


def test_paper_profiles_config_is_complete_and_consistent():
    repo = load_repository(DATA_SRC)
    table = repo.paper_profiles

    for volume in (1, 2):
        for exam in ("midterm", "final"):
            profile = table.find(6, volume, exam)
            assert profile is not None, f"缺 {volume} 册 {exam} 的卷式配比"
            assert profile.total_score == 100
            for section in profile.sections:
                assert section.items
                assert round(
                    sum(item.count * item.score for item in section.items), 2
                ) == round(section.score, 2), (
                    f"{profile.id} / {section.title} 部分分值与题型分值之和不符"
                )
            assert round(sum(section.score for section in profile.sections), 2) == 100

    assert repo.paper_profiles.problems(repo.question_types) == []


def test_build_paper_from_fixture_produces_three_sections_at_100(data_copy):
    write_fixture_bank(data_copy)
    repo = load_repository(data_copy)

    from teacher_tiku.assembly.paper import build_paper

    for exam in ("midterm", "final"):
        paper = build_paper(
            repo, grade=6, volume=1, exam=exam, seed=7, academic_year="2025-2026"
        )

        assert [section.title for section in paper.sections] == [
            "积累与运用",
            "阅读",
            "表达",
        ]
        assert paper.total_score == 100
        assert paper.exam == exam
        assert paper.seed == 7

        numbers = [
            question.number
            for section in paper.sections
            for question in section.questions
        ]
        assert numbers == list(range(1, len(numbers) + 1)), "题号必须全卷连续"

        source_ids = [
            question.source_id
            for section in paper.sections
            for question in section.questions
        ]
        assert len(source_ids) == len(set(source_ids)), "同一道题不得出现两次"
        assert all(question.source_id for question in paper.sections[0].questions[:1])

        total = round(
            sum(
                question.score
                for section in paper.sections
                for question in section.questions
            ),
            2,
        )
        assert total == 100

        # 每部分的分值 = 配比里该部分的分值
        profile = _profile_table(data_copy).find(6, 1, exam)
        assert profile is not None
        for got, expected in zip(paper.sections, profile.sections, strict=True):
            assert got.title == expected.title
            assert round(sum(question.score for question in got.questions), 2) == round(
                expected.score, 2
            )


def test_build_paper_is_config_driven(data_copy):
    """换一份配比不能改代码：只改 YAML，组出来的卷面跟着变。"""
    write_fixture_bank(data_copy)
    profile_path = data_copy / "config" / "paper-profiles.yaml"

    raw = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
    target = next(item for item in raw["profiles"] if item["id"] == "g6v1-midterm")
    accumulate = target["sections"][0]
    accumulate["items"] = [{"type_code": "T2", "count": 5, "score": 6}]
    accumulate["blocks"] = [
        {"instruction": "我会看拼音，写词语。", "type_codes": ["T2"]}
    ]
    accumulate["score"] = 30
    profile_path.write_text(
        yaml.safe_dump(raw, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )

    repo = load_repository(data_copy)
    from teacher_tiku.assembly.paper import build_paper

    paper = build_paper(
        repo, grade=6, volume=1, exam="midterm", seed=1, academic_year="2025-2026"
    )
    first = paper.sections[0]
    assert len(first.questions) == 5
    assert {question.question_type for question in first.questions} == {"看拼音写词语"}
    assert sum(question.score for question in first.questions) == 30
    assert paper.total_score == 100


def test_insufficient_questions_reports_section_type_and_count(data_copy):
    # 期中默认范围 1–4：只把供给铺在第一单元，缺题数才是确定值（3 道 T4）。
    write_fixture_bank(
        data_copy,
        supply={**SUPPLY, "T16": (30, 0), "T4": (2, 3)},
        extra_unit6=False,
        spread_units=(1,),
    )
    repo = load_repository(data_copy)

    from teacher_tiku.assembly.paper import InsufficientQuestionsError, build_paper

    with pytest.raises(InsufficientQuestionsError) as excinfo:
        build_paper(
            repo, grade=6, volume=1, exam="midterm", seed=1, academic_year="2025-2026"
        )

    report = str(excinfo.value)
    assert "积累与运用" in report and "T4" in report
    assert "缺 3 题" in report, report
    assert "表达" in report and "T16" in report
    assert "缺 1 题" in report, report
    assert "范围：第1–4单元" in report, "缺题清单要写清是按哪个范围找的题"


def test_real_repository_midterm_is_complete(repo):
    """现库能凑满 100 分，三部分一条缺题清单都不该有。

    LSYE-30 把 1–4 单元 140 道 approve，LSYE-29 追加的阅读（T13×2 / T14）与习作（T16）
    再由 LSYE-34 approve；此后「积累与运用」「阅读」「表达」都不再缺题。
    """
    from teacher_tiku.assembly.paper import build_paper

    paper = build_paper(
        repo, grade=6, volume=1, exam="midterm", seed=42, academic_year="2025-2026"
    )

    assert paper.total_score == 100
    assert [section.title for section in paper.sections] == ["积累与运用", "阅读", "表达"]
    assert [
        (len(section.questions), sum(question.score for question in section.questions))
        for section in paper.sections
    ] == [(13, 30), (12, 40), (1, 30)]


def test_same_seed_writes_byte_identical_json(data_copy, tmp_path):
    write_fixture_bank(data_copy)
    first = tmp_path / "a" / "paper.json"
    second = tmp_path / "b" / "paper.json"
    build_json(data_copy, first, "--seed", "42")
    build_json(data_copy, second, "--seed", "42")

    assert first.read_bytes() == second.read_bytes()
    assert (
        hashlib.sha256(first.read_bytes()).hexdigest()
        == hashlib.sha256(second.read_bytes()).hexdigest()
    )

    payload = json.loads(first.read_text(encoding="utf-8"))
    assert payload["seed"] == 42
    assert payload["total_score"] == 100


def test_default_seed_is_recorded_when_flag_omitted(data_copy, tmp_path):
    write_fixture_bank(data_copy)
    first = tmp_path / "a.json"
    second = tmp_path / "b.json"
    build_json(data_copy, first)
    build_json(data_copy, second)

    payload = json.loads(first.read_text(encoding="utf-8"))
    assert isinstance(payload["seed"], int), "不给 --seed 时也要把实际 seed 写进输出"
    assert first.read_bytes() == second.read_bytes()


def test_seed_changes_question_order(data_copy):
    write_fixture_bank(data_copy)
    repo = load_repository(data_copy)
    from teacher_tiku.assembly.paper import build_paper

    orders = set()
    for seed in (1, 2, 3, 4, 5):
        paper = build_paper(
            repo, grade=6, volume=1, exam="midterm", seed=seed, academic_year="2025-2026"
        )
        orders.add(
            tuple(
                question.source_id
                for section in paper.sections
                for question in section.questions
            )
        )
    assert len(orders) > 1, "不同 seed 应该组出不同题序（否则 seed 没起作用）"


def test_units_limit_scope(data_copy):
    write_fixture_bank(data_copy)
    repo = load_repository(data_copy)
    from teacher_tiku.assembly.paper import InsufficientQuestionsError, build_paper

    paper = build_paper(
        repo,
        grade=6,
        volume=1,
        exam="midterm",
        units=[7],
        seed=3,
        academic_year="2025-2026",
    )
    for section in paper.sections:
        for question in section.questions:
            loaded = repo.by_id(question.source_id)
            assert loaded is not None
            assert loaded.question.unit == 7

    # 只给第六单元（2 道 T4）显然不够，必须报缺题而不是跨范围补题
    with pytest.raises(InsufficientQuestionsError):
        build_paper(
            repo,
            grade=6,
            volume=1,
            exam="midterm",
            units=[6],
            seed=3,
            academic_year="2025-2026",
        )


def test_draft_questions_never_enter_paper(data_copy):
    write_fixture_bank(data_copy)
    draft_id = "g6v1u7-900"
    unit7 = data_copy / "questions" / "grade-6-vol-1" / "unit-7.yaml"
    payload = yaml.safe_load(unit7.read_text(encoding="utf-8"))
    payload["questions"].append(_question(draft_id, "T4", 2, 7, review_status="draft"))
    unit7.write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )

    repo = load_repository(data_copy)
    from teacher_tiku.assembly.paper import build_paper

    paper = build_paper(
        repo, grade=6, volume=1, exam="midterm", seed=1, academic_year="2025-2026"
    )
    source_ids = {
        question.source_id
        for section in paper.sections
        for question in section.questions
    }
    assert draft_id not in source_ids
    assert all(
        repo.by_id(source_id).question.review_status.value == "approved"
        for source_id in source_ids
    )


# --------------------------------------------------------------------------
# US2：闭环入口（CLI + 渲染）
# --------------------------------------------------------------------------


def test_out_of_scope_grade_exits_2_with_readable_message(data_copy):
    write_fixture_bank(data_copy)
    out = data_copy.parent / "paper.json"
    result = run_cli(
        "--data-dir",
        str(data_copy),
        "build-paper",
        "--grade",
        "5",
        "--volume",
        "1",
        "--exam",
        "midterm",
        "--academic-year",
        "2025-2026",
        "--out",
        str(out),
    )
    assert result.returncode == 2, result.stderr
    assert "V1 仅支持六年级上/下册的期中、期末卷" in result.stderr
    assert not out.exists(), "超范围时不得生成试卷"


def test_render_paper_from_json_writes_docx(data_copy, tmp_path):
    write_fixture_bank(data_copy)
    paper_json = tmp_path / "paper.json"
    build_json(data_copy, paper_json)

    docx = tmp_path / "out" / "paper.docx"
    result = run_cli("render-paper", "--in", str(paper_json), "--out", str(docx))
    assert result.returncode == 0, result.stderr
    assert docx.is_file() and zipfile.is_zipfile(docx)

    with zipfile.ZipFile(docx) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    for expected in ("积累与运用", "阅读", "表达"):
        assert expected in xml
    assert "1. " in xml
    # 选择题的四个选项必须印在卷面上，否则「单项选择题」没得选
    assert "A.夹具选项甲" in xml and "D.夹具选项丁" in xml


def test_render_paper_refuses_unsupported_answer_area_and_lists_questions(
    data_copy, tmp_path
):
    write_fixture_bank(data_copy)
    paper_json = tmp_path / "paper.json"
    payload = build_json(data_copy, paper_json)
    target = payload["sections"][1]["questions"][0]
    target["answer_area"] = "mizige"
    number = target["number"]
    paper_json.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    docx = tmp_path / "out" / "paper.docx"
    result = run_cli("render-paper", "--in", str(paper_json), "--out", str(docx))
    assert result.returncode == 1
    assert f"第 {number} 题" in result.stderr
    assert "米字格" in result.stderr or "mizige" in result.stderr
    assert not docx.exists(), "有未支持的作答区时不得静默输出半张卷"


def test_render_paper_supports_essay_grid_without_degrading(data_copy, tmp_path):
    """feature 004 起作文格已排版（卷式规格 §7.5）：不再降级成答题横线、不报提示。"""
    write_fixture_bank(data_copy)
    paper_json = tmp_path / "paper.json"
    build_json(data_copy, paper_json)

    docx = tmp_path / "out" / "paper.docx"
    result = run_cli("render-paper", "--in", str(paper_json), "--out", str(docx))
    assert result.returncode == 0, result.stderr
    assert "作文格" not in result.stdout, result.stdout

    with zipfile.ZipFile(docx) as archive:
        root = ET.fromstring(archive.read("word/document.xml"))
    grids = [
        table
        for table in root.iter(f"{W}tbl")
        if len(table.findall(f"{W}tr")) == 23
        and all(len(row.findall(f"{W}tc")) == 20 for row in table.findall(f"{W}tr"))
    ]
    assert len(grids) == 1, "作文格应为 23 行 × 20 列"
    assert all(
        row.find(f"{W}trPr/{W}cantSplit") is not None
        for row in grids[0].findall(f"{W}tr")
    ), "作文格每行都要 cantSplit，整块不得被分页切断"


def test_paper_json_roundtrip(data_copy, tmp_path):
    write_fixture_bank(data_copy)
    repo = load_repository(data_copy)
    from teacher_tiku.assembly.paper import (
        build_paper,
        read_paper_json,
        write_paper_json,
    )

    paper = build_paper(
        repo, grade=6, volume=1, exam="midterm", seed=11, academic_year="2025-2026"
    )
    target = write_paper_json(paper, tmp_path / "paper.json")
    loaded = read_paper_json(target)
    assert loaded == paper


def test_validate_flags_broken_profile(data_copy):
    profile_path = data_copy / "config" / "paper-profiles.yaml"
    raw = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
    target = next(item for item in raw["profiles"] if item["id"] == "g6v1-midterm")
    target["total_score"] = 90  # 与各部分分值之和不符
    profile_path.write_text(
        yaml.safe_dump(raw, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )

    report = validate_repository(load_repository(data_copy))
    assert not report.ok
    assert "paper-profile.invalid" in {issue.rule for issue in report.errors}


# --------------------------------------------------------------------------
# 卷头：学年参数化（产品主人 2026-12-11 定：学年没有默认值，必须命令行指定）
# --------------------------------------------------------------------------


def test_paper_profiles_config_has_no_default_academic_year():
    """学年不再是配比数据：data/config 里没有可继承的默认值。"""
    raw = yaml.safe_load(
        (DATA_SRC / "config" / "paper-profiles.yaml").read_text(encoding="utf-8")
    )
    assert "academic_year" not in raw, "配比数据里不得留学年默认值"

    table = _profile_table(DATA_SRC)
    assert not hasattr(table, "academic_year"), "模型里不得再有 academic_year 默认值"

    # 把旧的默认值塞回配比数据必须被拒绝，不能悄悄当默认学年用。
    with pytest.raises(ValidationError):
        PaperProfileTable.model_validate({**raw, "academic_year": "2025-2026"})


def test_paper_title_uses_academic_year_and_semester():
    from teacher_tiku.assembly.paper import paper_title

    assert (
        paper_title("2025-2026", 6, 1, "midterm")
        == "2025-2026学年第一学期六年级语文期中试卷"
    )
    assert (
        paper_title("2025-2026", 6, 2, "final")
        == "2025-2026学年第二学期六年级语文期末试卷"
    )
    # 全角破折号 / 长破折号也认：老师在命令行里打错连字符不该报错
    assert (
        paper_title("2025—2026", 6, 1, "midterm")
        == "2025-2026学年第一学期六年级语文期中试卷"
    )


def test_missing_academic_year_is_rejected_with_readable_message(data_copy, tmp_path):
    write_fixture_bank(data_copy)
    out = tmp_path / "paper.json"
    result = run_cli(
        "--data-dir",
        str(data_copy),
        "build-paper",
        "--grade",
        "6",
        "--volume",
        "1",
        "--exam",
        "midterm",
        "--out",
        str(out),
    )

    assert result.returncode == 1, result.stderr
    assert "请用 --academic-year 指定学年，如 2025-2026" in result.stderr
    assert not out.exists(), "缺学年时必须报错，不得悄悄生成一份卷子"


def test_build_paper_api_requires_explicit_academic_year(data_copy):
    write_fixture_bank(data_copy)
    repo = load_repository(data_copy)

    from teacher_tiku.assembly.paper import PaperAssemblyError, build_paper

    for year in (None, "", "   "):
        with pytest.raises(PaperAssemblyError) as excinfo:
            build_paper(
                repo, grade=6, volume=1, exam="midterm", seed=1, academic_year=year
            )
        assert "请用 --academic-year 指定学年，如 2025-2026" in str(excinfo.value)


def test_academic_year_cli_override(data_copy, tmp_path):
    write_fixture_bank(data_copy)
    payload = build_json(
        data_copy, tmp_path / "paper.json", "--academic-year", "2030-2031"
    )

    assert payload["academic_year"] == "2030-2031"
    assert payload["title"] == "2030-2031学年第一学期六年级语文期中试卷"


def test_invalid_academic_year_is_rejected_with_readable_message(data_copy, tmp_path):
    write_fixture_bank(data_copy)
    out = tmp_path / "paper.json"
    result = run_cli(
        "--data-dir",
        str(data_copy),
        "build-paper",
        "--grade",
        "6",
        "--volume",
        "1",
        "--exam",
        "midterm",
        "--academic-year",
        "2025",
        "--out",
        str(out),
    )

    assert result.returncode == 1, result.stderr
    assert "学年" in result.stderr
    assert not out.exists()


# --------------------------------------------------------------------------
# LSYE-28：期中默认范围收敛到 1–4 单元 + 第七单元 paper_types 收敛为 [final]
# --------------------------------------------------------------------------


def _selected_units(repo, paper) -> set[int]:
    units: set[int] = set()
    for section in paper.sections:
        for question in section.questions:
            loaded = repo.by_id(question.source_id)
            assert loaded is not None
            units.add(loaded.question.unit)
    return units


def test_midterm_defaults_to_units_1_to_4(data_copy):
    """期中不给 --units 时按配比的 default_units 取 1–4 单元，不碰第七单元。

    第七单元在夹具里同样有整套 approved 供给：它没被选中只能是因为范围闸门，
    不是因为没题。
    """
    write_fixture_bank(data_copy)
    repo = load_repository(data_copy)

    from teacher_tiku.assembly.paper import build_paper

    for seed in (1, 7, 42):
        paper = build_paper(
            repo,
            grade=6,
            volume=1,
            exam="midterm",
            seed=seed,
            academic_year="2025-2026",
        )
        units = _selected_units(repo, paper)
        assert units <= {1, 2, 3, 4}, f"期中选中了范围外的单元：{sorted(units)}"
        assert 7 not in units
        assert paper.unit == "第1–4单元"


def test_final_default_still_covers_the_whole_volume(data_copy):
    """期末不给 --units 时仍是全册；T1 只在第七单元，期末必须能选中它。"""
    write_fixture_bank(data_copy)
    repo = load_repository(data_copy)

    from teacher_tiku.assembly.paper import build_paper

    paper = build_paper(
        repo, grade=6, volume=1, exam="final", seed=9, academic_year="2025-2026"
    )
    assert paper.unit == "全册"

    unit7 = [
        question
        for section in paper.sections
        for question in section.questions
        if repo.by_id(question.source_id).question.unit == 7
    ]
    assert unit7, "期末卷必须能选到第七单元的题（T1 只有第七单元有）"
    t1 = [
        question
        for section in paper.sections
        for question in section.questions
        if repo.by_id(question.source_id).question.type_code == "T1"
    ]
    assert t1, "期末配比要 1 道 T1，T1 只在第七单元，必须能选中"
    assert all(
        repo.by_id(question.source_id).question.unit == 7 for question in t1
    )


def test_explicit_units_override_profile_default(data_copy):
    """显式 --units 以用户给的为准，不叠加配比的 default_units。"""
    write_fixture_bank(data_copy)
    repo = load_repository(data_copy)

    from teacher_tiku.assembly.paper import build_paper

    paper = build_paper(
        repo,
        grade=6,
        volume=1,
        exam="midterm",
        units=[1, 2],
        seed=2,
        academic_year="2025-2026",
    )
    assert _selected_units(repo, paper) <= {1, 2}
    assert paper.unit == "第1–2单元"


def test_default_units_is_config_driven(data_copy):
    """默认单元范围是配比数据，不是代码常量：只改 YAML 就改范围。"""
    write_fixture_bank(data_copy)
    profile_path = data_copy / "config" / "paper-profiles.yaml"
    raw = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
    target = next(item for item in raw["profiles"] if item["id"] == "g6v1-midterm")
    target["default_units"] = [2]
    profile_path.write_text(
        yaml.safe_dump(raw, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )

    repo = load_repository(data_copy)
    from teacher_tiku.assembly.paper import build_paper

    paper = build_paper(
        repo, grade=6, volume=1, exam="midterm", seed=4, academic_year="2025-2026"
    )
    assert _selected_units(repo, paper) == {2}
    assert paper.unit == "第2单元"


def test_default_units_declared_in_profiles():
    """六上/六下的期中配比声明 1–4 单元；期末不写（= 全册）。"""
    table = _profile_table(DATA_SRC)
    for volume in (1, 2):
        midterm = table.find(6, volume, "midterm")
        assert midterm is not None
        assert midterm.default_units == [1, 2, 3, 4], f"{volume} 册期中默认范围不对"
        final = table.find(6, volume, "final")
        assert final is not None
        assert final.default_units is None, "期末不写 default_units，保持全册"


def test_unit_7_questions_are_final_only():
    """第七单元不在期中范围：21 道既有题的 paper_types 必须是 [final]。"""
    raw = yaml.safe_load(
        (DATA_SRC / "questions" / "grade-6-vol-1" / "unit-7.yaml").read_text(
            encoding="utf-8"
        )
    )
    questions = raw["questions"]
    legacy_ids = {f"g6v1u7-{index:03d}" for index in range(1, 22)}
    assert legacy_ids <= {question["id"] for question in questions}

    for question in questions:
        assert question["paper_types"] == ["final"], (
            f"{question['id']} 的 paper_types 应为 [final]，实际 {question['paper_types']}"
        )

    # 只改卷型元数据：18 道人工审过的题必须保持 approved；
    # LSYE-60 又把 003/013 两道 draft 按批复 approve，故既有 21 题中 approved 20、rejected 1。
    legacy = [question for question in questions if question["id"] in legacy_ids]
    assert sum(1 for question in legacy if question["review_status"] == "approved") == 20
    assert [q["id"] for q in legacy if q["review_status"] == "rejected"] == ["g6v1u7-019"]


def test_midterm_cli_prints_default_scope(data_copy, tmp_path):
    write_fixture_bank(data_copy)
    out = tmp_path / "m.json"
    result = run_cli(
        "--data-dir",
        str(data_copy),
        "build-paper",
        "--grade",
        "6",
        "--volume",
        "1",
        "--exam",
        "midterm",
        "--academic-year",
        "2025-2026",
        "--out",
        str(out),
    )
    assert result.returncode == 0, result.stderr
    assert "第1–4单元" in result.stdout, result.stdout


# --------------------------------------------------------------------------
# LSYE-71：阅读题按同篇材料整组抽取（不跨篇拼半篇）
# --------------------------------------------------------------------------

T13_IDS_BY_MATERIAL = {
    "m-g6v1u1-001": ["g6v1u1-036", "g6v1u1-037", "g6v1u1-038", "g6v1u1-039"],
    "m-g6v1u2-001": ["g6v1u2-036", "g6v1u2-038", "g6v1u2-039", "g6v1u2-040"],
}


def _reading_section(paper):
    return next(section for section in paper.sections if section.title == "阅读")


def test_final_t13_subquestions_come_from_one_material(repo):
    """期末 T13 count=4：4 道小题必须来自同一篇课文，按原小题序连续输出。"""
    from teacher_tiku.assembly.paper import build_paper

    for seed in (1, 7, 42, 99):
        paper = build_paper(
            repo,
            grade=6,
            volume=1,
            exam="final",
            seed=seed,
            academic_year="2026-2027",
        )
        assert paper.total_score == 100
        assert len(paper.questions()) == 23

        reading = _reading_section(paper)
        t13 = [question for question in reading.questions if question.type_code == "T13"]
        assert len(t13) == 4, f"seed {seed}：T13 应有 4 题"
        assert round(sum(question.score for question in t13), 2) == 12

        material_ids = {question.material_id for question in t13}
        assert len(material_ids) == 1 and None not in material_ids, (
            f"seed {seed}：T13 4 题跨篇了：{sorted(str(item) for item in material_ids)}"
        )
        material_id = next(iter(material_ids))
        assert material_id in T13_IDS_BY_MATERIAL

        # 篇内按原小题序（题号升序）输出，且在阅读部分连续成块。
        assert [question.source_id for question in t13] == T13_IDS_BY_MATERIAL[material_id]
        positions = [reading.questions.index(question) for question in t13]
        assert positions == list(range(positions[0], positions[0] + 4))

        # 解析引用的小题号与卷面题序一致：草原四题解析写明第（1）—第（4）题。
        if material_id == "m-g6v1u1-001":
            for index, question in enumerate(t13, start=1):
                assert f"第（{index}）题" in question.explanation, (
                    f"seed {seed}：{question.source_id} 的解析小题号与卷面题序不一致"
                )


def test_midterm_t13_is_still_two_complete_materials(repo):
    """期中 T13 count=8：2 篇课内阅读各 4 题，两篇都完整，不因成组抽取缺题。"""
    from teacher_tiku.assembly.paper import build_paper

    paper = build_paper(
        repo,
        grade=6,
        volume=1,
        exam="midterm",
        seed=42,
        academic_year="2026-2027",
    )
    assert paper.total_score == 100

    reading = _reading_section(paper)
    t13 = [question for question in reading.questions if question.type_code == "T13"]
    assert len(t13) == 8
    assert round(sum(question.score for question in t13), 2) == 24

    grouped: dict[str, list] = {}
    for question in t13:
        grouped.setdefault(question.material_id, []).append(question)
    assert set(grouped) == set(T13_IDS_BY_MATERIAL)
    for material_id, questions in grouped.items():
        assert len(questions) == 4, f"{material_id} 应刚好 4 题"
        assert [question.source_id for question in questions] == T13_IDS_BY_MATERIAL[
            material_id
        ]
        positions = [reading.questions.index(question) for question in questions]
        assert positions == list(range(positions[0], positions[0] + 4))


def test_final_other_reading_types_keep_whole_materials_in_order(repo):
    """T14/T15 整篇成组、T12 等单题材料正常抽取；同材料连续且篇内题号升序。"""
    from teacher_tiku.assembly.paper import build_paper

    paper = build_paper(
        repo,
        grade=6,
        volume=1,
        exam="final",
        seed=42,
        academic_year="2026-2027",
    )
    reading = _reading_section(paper)
    by_type: dict[str, list] = {}
    for question in reading.questions:
        by_type.setdefault(question.type_code, []).append(question)

    assert len(by_type["T12"]) == 1
    assert by_type["T12"][0].material_id is not None

    t14 = by_type["T14"]
    assert len(t14) == 4
    assert {question.material_id for question in t14} == {"m-g6v1u3-001"}
    assert [question.source_id for question in t14] == [
        "g6v1u3-036",
        "g6v1u3-037",
        "g6v1u3-038",
        "g6v1u3-039",
    ]

    assert len(by_type["T15"]) == 1
    assert by_type["T15"][0].material_id is not None

    for material in reading.materials:
        owners = [
            question
            for question in reading.questions
            if question.material_id == material.id
        ]
        assert owners, f"材料 {material.id} 进了卷面却没有任何小题"
        ids = [question.source_id for question in owners]
        assert ids == sorted(ids), f"{material.id} 篇内小题顺序被打乱：{ids}"
        positions = [reading.questions.index(question) for question in owners]
        assert positions == list(range(positions[0], positions[0] + len(owners)))


def test_final_same_seed_writes_byte_identical_json_with_grouped_t13(repo, tmp_path):
    from teacher_tiku.assembly.paper import build_paper, write_paper_json

    papers = [
        write_paper_json(
            build_paper(
                repo,
                grade=6,
                volume=1,
                exam="final",
                seed=42,
                academic_year="2026-2027",
            ),
            tmp_path / name / "final.json",
        )
        for name in ("a", "b")
    ]
    assert papers[0].read_bytes() == papers[1].read_bytes()


def test_final_t13_cannot_form_whole_material_reports_gap_without_half_paper(
    data_copy, tmp_path
):
    """两篇各剩 3 题（共 6 ≥ 4）但无法整篇凑 4 题：报缺题清单，不跨篇拼 2+2。"""
    for filename, question_id in (
        ("unit-1.yaml", "g6v1u1-036"),
        ("unit-2.yaml", "g6v1u2-036"),
    ):
        path = data_copy / "questions" / "grade-6-vol-1" / filename
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        target = next(item for item in raw["questions"] if item["id"] == question_id)
        target["review_status"] = "rejected"
        path.write_text(
            yaml.safe_dump(raw, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
            newline="\n",
        )

    out = tmp_path / "final.json"
    result = run_cli(
        "--data-dir",
        str(data_copy),
        "build-paper",
        "--grade",
        "6",
        "--volume",
        "1",
        "--exam",
        "final",
        "--academic-year",
        "2026-2027",
        "--out",
        str(out),
    )
    assert result.returncode == 1, result.stderr
    assert "组卷失败：题库 approved 题不足" in result.stderr
    assert "T13" in result.stderr
    assert "缺 1 题" in result.stderr, result.stderr
    assert "整篇" in result.stderr, result.stderr
    assert not out.exists(), "无法整篇成组时不得产出半成品试卷 JSON"

