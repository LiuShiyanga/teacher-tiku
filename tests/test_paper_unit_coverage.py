"""LSYE-79：组卷单元覆盖约束（先写测试，预期先红后绿）。

规则定义
========

一次组卷的选题范围由显式 `units` 给出；未给时取配比 `default_units`；
期末不写 `default_units` = 全册（该册教材目录里的所有单元）。

在这个范围内，凡是**在该次组卷候选池中存在可用题**的单元——即经过
`selection.select` 范围闸门、grade/volume/paper_type 与 `approved` 状态过滤，
并且题型 / 单题分值可被某个配比项选中（含 `--types` 同分替代题型）的单元——
最终卷面上至少有 1 题来自该单元。单元素范围自动满足。

实现前本文件为红：六下期末默认 seed=42 的卷面缺 unit 7（古诗词诵读）。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml

from teacher_tiku.assembly.paper import (
    InsufficientQuestionsError,
    build_paper,
    write_paper_json,
)
from teacher_tiku.data.repository import load_repository
from teacher_tiku.models.paper_profile import PaperProfileTable
from tests.test_helpers import DATA_SRC

REPO_ROOT = Path(__file__).resolve().parents[1]


# --------------------------------------------------------------------------
# 夹具与小工具
# --------------------------------------------------------------------------


def _profile(grade: int, volume: int, exam: str):
    raw = yaml.safe_load(
        (DATA_SRC / "config" / "paper-profiles.yaml").read_text(encoding="utf-8")
    )
    table = PaperProfileTable.model_validate(raw)
    profile = table.find(grade, volume, exam)
    assert profile is not None, f"缺 {grade} 年级 {volume} 册 {exam} 配比"
    return profile


def _unit_distribution(repo, paper) -> dict[int, int]:
    distribution: dict[int, int] = {}
    for question in paper.questions():
        loaded = repo.by_id(question.source_id)
        assert loaded is not None, f"卷面题 {question.source_id} 不在题库里"
        unit = loaded.question.unit
        distribution[unit] = distribution.get(unit, 0) + 1
    return distribution


def _question(
    *,
    question_id: str,
    grade: int,
    volume: int,
    unit: int,
    lesson: str,
    type_code: str,
    score: int,
    paper_types: list[str],
    material_id: str | None = None,
) -> dict:
    data = {
        "id": question_id,
        "grade": grade,
        "volume": volume,
        "unit": unit,
        "lesson": lesson,
        "paper_types": paper_types,
        "type_code": type_code,
        "knowledge_points": ["ciyu"],
        "stem": f"{type_code} 夹具题 {question_id}",
        "answer": "夹具答案",
        "explanation": "夹具题，仅供单元覆盖测试使用，不是题库数据。",
        "difficulty": "easy",
        "score": score,
        "source": "own",
        "review_status": "approved",
        "reviewed_by": "测试",
        "reviewed_at": "2026-12-25",
        "created_at": "2026-12-25",
    }
    if type_code in {"T4", "T5"}:
        data["options"] = ["夹具选项甲", "夹具选项乙", "夹具选项丙", "夹具选项丁"]
        data["answer"] = "A"
    if material_id is not None:
        data["material_id"] = material_id
    return data


def _write_bank(
    data_root: Path,
    *,
    grade: int,
    volume: int,
    unit: int,
    materials: list[dict],
    questions: list[dict],
) -> None:
    target = (
        data_root / "questions" / f"grade-{grade}-vol-{volume}" / f"unit-{unit}.yaml"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "grade": grade,
        "volume": volume,
        "unit": unit,
        "materials": materials,
        "questions": questions,
    }
    target.write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )


def _lesson_of(grade: int, volume: int, unit: int) -> str:
    repo = load_repository(DATA_SRC)
    curriculum = repo.curriculum_of(grade, volume)
    assert curriculum is not None
    node = curriculum.unit(unit)
    assert node is not None and node.lessons
    return node.lessons[0].name


def _write_unit_supply(
    data_root: Path,
    *,
    grade: int,
    volume: int,
    unit: int,
    exam: str = "final",
) -> None:
    """在临时题库里只给指定单元铺一套刚好够组全卷的 approved 夹具题。

    有材料的阅读题（T13/T14）按整篇材料成组（组大小 = 配比 count），
    其余题型按配比 count 逐题铺；不含任何其他单元，用来验证显式单单元范围。
    """
    profile = _profile(grade, volume, exam)
    lesson = _lesson_of(grade, volume, unit)
    materials: list[dict] = []
    questions: list[dict] = []
    serial = 900
    material_serial = 900
    for section in profile.sections:
        for item in section.items:
            material_id = None
            if item.type_code in {"T12", "T13", "T14", "T15"}:
                material_serial += 1
                material_id = f"m-g{grade}v{volume}u{unit}-{material_serial:03d}"
                materials.append(
                    {
                        "id": material_id,
                        "title": f"夹具材料 {material_id}",
                        "body": "夹具阅读材料正文，仅供组卷测试使用。",
                    }
                )
            for _ in range(item.count):
                serial += 1
                questions.append(
                    _question(
                        question_id=f"g{grade}v{volume}u{unit}-{serial:03d}",
                        grade=grade,
                        volume=volume,
                        unit=unit,
                        lesson=lesson,
                        type_code=item.type_code,
                        score=item.score,
                        paper_types=["midterm", "final"],
                        material_id=material_id,
                    )
                )
    _write_bank(
        data_root,
        grade=grade,
        volume=volume,
        unit=unit,
        materials=materials,
        questions=questions,
    )


def _write_large_material_group(
    data_root: Path,
    *,
    grade: int,
    volume: int,
    unit: int,
    type_code: str,
    score: int,
    size: int,
) -> None:
    """在指定单元写一组同篇材料小题（整篇大小 `size`），用于构造覆盖不可满足的场景。"""
    lesson = _lesson_of(grade, volume, unit)
    material_id = f"m-g{grade}v{volume}u{unit}-901"
    materials = [
        {
            "id": material_id,
            "title": "夹具大篇材料",
            "body": "夹具材料正文，仅供覆盖失败测试使用。",
        }
    ]
    questions = [
        _question(
            question_id=f"g{grade}v{volume}u{unit}-{900 + index:03d}",
            grade=grade,
            volume=volume,
            unit=unit,
            lesson=lesson,
            type_code=type_code,
            score=score,
            paper_types=["midterm", "final"],
            material_id=material_id,
        )
        for index in range(1, size + 1)
    ]
    _write_bank(
        data_root,
        grade=grade,
        volume=volume,
        unit=unit,
        materials=materials,
        questions=questions,
    )


# --------------------------------------------------------------------------
# 六下期末：全册（1–7 单元）覆盖
# --------------------------------------------------------------------------


def test_g6v2_final_default_seed_42_covers_all_units(repo):
    """默认 seed=42 六下期末：25 题 / 100 分 / 36-34-30 / 10 大题 / 覆盖 1–7 单元。"""
    paper = build_paper(
        repo, grade=6, volume=2, exam="final", academic_year="2026-2027"
    )

    assert paper.seed == 42
    assert paper.question_count == 25
    assert round(paper.total_score, 2) == 100
    assert [
        round(sum(q.score for q in section.questions), 2) for section in paper.sections
    ] == [
        36,
        34,
        30,
    ]
    blocks = [block for section in paper.sections for block in section.blocks]
    assert len(blocks) == 10
    assert [question.number for question in paper.questions()] == list(range(1, 26))
    assert all(question.type_code != "T15" for question in paper.questions())

    distribution = _unit_distribution(repo, paper)
    assert set(distribution) == {1, 2, 3, 4, 5, 6, 7}, distribution
    assert distribution.get(7, 0) >= 1, distribution

    # 既有硬约束仍成立：T13/T14 整篇成组、篇内题号升序且连续。
    reading = next(section for section in paper.sections if section.title == "阅读")
    for type_code, expected_count in (("T13", 4), ("T14", 4)):
        questions = [
            question
            for question in reading.questions
            if question.type_code == type_code
        ]
        assert len(questions) == expected_count
        material_ids = {question.material_id for question in questions}
        assert len(material_ids) == 1 and None not in material_ids
        source_ids = [question.source_id for question in questions]
        assert source_ids == sorted(source_ids)
        positions = [reading.questions.index(question) for question in questions]
        assert positions == list(range(positions[0], positions[0] + expected_count))

    # T7 默写 4 题仍在；题量与分值配比不被覆盖约束破坏。
    t7 = [question for question in paper.questions() if question.type_code == "T7"]
    assert len(t7) == 4


def test_g6v2_final_seeds_all_cover_units_1_to_7(repo):
    for seed in (1, 7, 42, 2026, 99):
        paper = build_paper(
            repo,
            grade=6,
            volume=2,
            exam="final",
            seed=seed,
            academic_year="2026-2027",
        )
        assert paper.question_count == 25
        assert round(paper.total_score, 2) == 100
        distribution = _unit_distribution(repo, paper)
        assert set(distribution) == {1, 2, 3, 4, 5, 6, 7}, (seed, distribution)
        assert distribution.get(7, 0) >= 1, (seed, distribution)


# --------------------------------------------------------------------------
# 六上期末：全册（1–8 单元）覆盖
# --------------------------------------------------------------------------


def test_g6v1_final_seeds_cover_units_1_to_8(repo):
    for seed in (42, 1, 7, 99):
        paper = build_paper(
            repo,
            grade=6,
            volume=1,
            exam="final",
            seed=seed,
            academic_year="2026-2027",
        )
        assert paper.question_count == 23, seed
        assert round(paper.total_score, 2) == 100
        distribution = _unit_distribution(repo, paper)
        assert set(distribution) == {1, 2, 3, 4, 5, 6, 7, 8}, (seed, distribution)


# --------------------------------------------------------------------------
# 六下期中：默认范围 1–4 单元覆盖，不越界
# --------------------------------------------------------------------------


def test_g6v2_midterm_default_scope_covers_units_1_to_4(repo):
    for seed in (42, 1, 7):
        paper = build_paper(
            repo,
            grade=6,
            volume=2,
            exam="midterm",
            seed=seed,
            academic_year="2026-2027",
        )
        assert paper.question_count == 26
        assert round(paper.total_score, 2) == 100
        assert paper.unit == "第1–4单元"
        distribution = _unit_distribution(repo, paper)
        assert set(distribution) == {1, 2, 3, 4}, (seed, distribution)


# --------------------------------------------------------------------------
# 显式单单元范围
# --------------------------------------------------------------------------


@pytest.mark.parametrize("volume", [1, 2])
def test_explicit_single_unit_scope_builds_within_that_unit(data_copy, volume):
    """显式 --units 2（六上 / 六下期末配比）：只取第 2 单元且正常出卷。

    真实题库的 T12/T14/T1 等题型分散在不同单元，单单元在真实题库上凑不齐整卷；
    这里在临时题库第 2 单元铺满整套题型，验证「显式单单元范围不越界、覆盖约束
    自动满足」的组卷行为。
    """
    _write_unit_supply(data_copy, grade=6, volume=volume, unit=2, exam="final")
    repo = load_repository(data_copy)
    paper = build_paper(
        repo,
        grade=6,
        volume=volume,
        exam="final",
        units=[2],
        seed=42,
        academic_year="2026-2027",
    )

    expected_count = sum(
        item.count
        for section in _profile(6, volume, "final").sections
        for item in section.items
    )
    assert paper.question_count == expected_count
    assert round(paper.total_score, 2) == 100
    assert paper.unit == "第2单元"
    assert set(_unit_distribution(repo, paper)) == {2}


# --------------------------------------------------------------------------
# 可复现：同 seed 字节一致；不同 seed 选题仍有差异
# --------------------------------------------------------------------------


def test_same_seed_json_is_byte_identical_and_different_seed_changes_selection(
    repo, tmp_path
):
    first = write_paper_json(
        build_paper(
            repo,
            grade=6,
            volume=2,
            exam="final",
            seed=42,
            academic_year="2026-2027",
        ),
        tmp_path / "a" / "paper.json",
    )
    second = write_paper_json(
        build_paper(
            repo,
            grade=6,
            volume=2,
            exam="final",
            seed=42,
            academic_year="2026-2027",
        ),
        tmp_path / "b" / "paper.json",
    )
    assert first.read_bytes() == second.read_bytes()
    assert (
        hashlib.sha256(first.read_bytes()).hexdigest()
        == hashlib.sha256(second.read_bytes()).hexdigest()
    )

    other_paper = build_paper(
        repo,
        grade=6,
        volume=2,
        exam="final",
        seed=7,
        academic_year="2026-2027",
    )
    other = write_paper_json(other_paper, tmp_path / "c" / "paper.json")
    assert other.read_bytes() != first.read_bytes()
    seed_42_paper = build_paper(
        repo,
        grade=6,
        volume=2,
        exam="final",
        seed=42,
        academic_year="2026-2027",
    )
    assert [q.source_id for q in other_paper.questions()] != [
        q.source_id for q in seed_42_paper.questions()
    ], "不同 seed 仍应组出不同的题目/题序"


# --------------------------------------------------------------------------
# 候选池存在可用题的单元才要求覆盖
# --------------------------------------------------------------------------


def test_units_without_usable_candidates_are_not_required(data_copy):
    """某单元在本次候选池里没有可用题时，不要求覆盖（也不报缺题）。"""
    unit7 = data_copy / "questions" / "grade-6-vol-2" / "unit-7.yaml"
    raw = yaml.safe_load(unit7.read_text(encoding="utf-8"))
    for question in raw["questions"]:
        # 古诗词诵读改为只在期中出现（期中默认范围 1–4，不会取到 unit 7），
        # 于是六下期末候选池里 unit 7 没有任何可用题。
        question["paper_types"] = ["midterm"]
    unit7.write_text(
        yaml.safe_dump(raw, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )

    repo = load_repository(data_copy)
    paper = build_paper(
        repo,
        grade=6,
        volume=2,
        exam="final",
        seed=42,
        academic_year="2026-2027",
    )
    distribution = _unit_distribution(repo, paper)
    assert set(distribution) == {1, 2, 3, 4, 5, 6}, distribution
    assert 7 not in distribution


# --------------------------------------------------------------------------
# 不静默减分 / 不静默失败：覆盖约束无法满足时按既有口径报 InsufficientQuestionsError
# --------------------------------------------------------------------------


def test_unreachable_unit_coverage_raises_readable_insufficient_error(data_copy):
    """第 2 单元只有一组 5 题的整篇 T13（配比只要 4 题、不允许拆篇）。

    它在该次候选池里存在 T13/3 分的可用题，但整篇无法选进卷面；组卷必须抛
    `InsufficientQuestionsError` 并说明第 2 单元未覆盖，不能悄悄忽略覆盖约束。
    """
    _write_unit_supply(data_copy, grade=6, volume=2, unit=1, exam="final")
    _write_large_material_group(
        data_copy,
        grade=6,
        volume=2,
        unit=2,
        type_code="T13",
        score=3,
        size=5,
    )
    repo = load_repository(data_copy)

    with pytest.raises(InsufficientQuestionsError) as excinfo:
        build_paper(
            repo,
            grade=6,
            volume=2,
            exam="final",
            units=[1, 2],
            seed=42,
            academic_year="2026-2027",
        )

    report = str(excinfo.value)
    assert "组卷失败" in report
    assert "未覆盖" in report and "第 2 单元" in report, report
    assert "不静默" in report, report
