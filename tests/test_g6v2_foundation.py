"""LSYE-64 验收：六下教材目录/知识点映射 + 三份六下样卷校准 g6v2 配比。

红→绿：本文件先于六下数据存在；失败原因应是「六下目录/映射/配比尚未写入」，
不是导入或语法错误。
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from teacher_tiku.assembly.paper import InsufficientQuestionsError, build_paper
from teacher_tiku.data.repository import load_repository
from teacher_tiku.data.validator import validate_repository
from teacher_tiku.models.curriculum import Curriculum
from teacher_tiku.models.paper_profile import PaperProfileTable
from teacher_tiku.selection.selector import select

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_SRC = REPO_ROOT / "data"

# 统编版六年级下册（2024 年审定教材目录，含第四单元改版后的《董存瑞舍身炸暗堡》）。
# 板块名沿用 data/curriculum/grade-6-vol-1.yaml 文件头约定：口语交际/习作/综合性学习
# 用「·」连接；古诗词诵读单列为 unit 7，10 首篇目各自作为 lesson。
EXPECTED_UNITS: dict[int, tuple[str, list[tuple[str, str]]]] = {
    1: (
        "第一单元",
        [
            ("北京的春节", "课文"),
            ("腊八粥", "课文"),
            ("古诗三首", "课文"),
            ("藏戏", "课文"),
            ("口语交际·即兴发言", "口语交际"),
            ("习作·家乡的风俗", "习作"),
            ("语文园地一", "语文园地"),
        ],
    ),
    2: (
        "第二单元",
        [
            ("鲁滨逊漂流记（节选）", "课文"),
            ("骑鹅旅行记（节选）", "课文"),
            ("汤姆·索亚历险记（节选）", "课文"),
            ("口语交际·同读一本书", "口语交际"),
            ("习作·写作品梗概", "习作"),
            ("语文园地二", "语文园地"),
            ("快乐读书吧·漫步世界名著花园", "语文园地"),
        ],
    ),
    3: (
        "第三单元",
        [
            ("匆匆", "课文"),
            ("那个星期天", "课文"),
            ("别了，语文课", "习作"),
            ("阳光的两种用法", "习作"),
            ("习作·让真情自然流露", "习作"),
        ],
    ),
    4: (
        "第四单元",
        [
            ("古诗三首", "课文"),
            ("十六年前的回忆", "课文"),
            ("为人民服务", "课文"),
            ("董存瑞舍身炸暗堡", "课文"),
            ("综合性学习·奋斗的历程", "语文园地"),
            ("语文园地四", "语文园地"),
        ],
    ),
    5: (
        "第五单元",
        [
            ("文言文二则", "课文"),
            ("真理诞生于一百个问号之后", "课文"),
            ("表里的生物", "课文"),
            ("他们那时候多有趣啊", "课文"),
            ("口语交际·辩论", "口语交际"),
            ("习作·插上科学的翅膀飞", "习作"),
            ("语文园地五", "语文园地"),
        ],
    ),
    6: (
        "第六单元",
        [
            ("综合性学习·难忘小学生活", "语文园地"),
            ("回忆往事", "语文园地"),
            ("依依惜别", "语文园地"),
        ],
    ),
    7: (
        "古诗词诵读",
        [
            ("采薇（节选）", "课文"),
            ("送元二使安西", "课文"),
            ("春夜喜雨", "课文"),
            ("早春呈水部张十八员外", "课文"),
            ("江上渔者", "课文"),
            ("泊船瓜洲", "课文"),
            ("游园不值", "课文"),
            ("卜算子·送鲍浩然之浙东", "课文"),
            ("浣溪沙", "课文"),
            ("清平乐", "课文"),
        ],
    ),
}

FINAL_EXPECTED_ITEMS: dict[str, dict[tuple[str, int], int]] = {
    "accumulate": {
        ("T1", 3): 1,
        ("T2", 6): 1,
        ("T4", 2): 7,
        ("T7", 2): 4,
        ("T6", 2): 1,
        ("T8", 3): 1,
    },
    "reading": {
        ("T12", 6): 1,
        ("T13", 3): 4,
        ("T14", 4): 4,
    },
    "expression": {
        ("T16", 30): 1,
    },
}

MIDTERM_EXPECTED_ITEMS: dict[str, dict[tuple[str, int], int]] = {
    "accumulate": {
        ("T2", 6): 1,
        ("T4", 2): 6,
        ("T7", 2): 4,
        ("T5", 2): 2,
    },
    "reading": {
        ("T13", 3): 8,
        ("T14", 4): 4,
    },
    "expression": {
        ("T16", 30): 1,
    },
}


def _slots(profile, section_key: str) -> dict[tuple[str, int], int]:
    section = next(item for item in profile.sections if item.key == section_key)
    return {(item.type_code, int(item.score)): item.count for item in section.items}


def _write_fixture_question(
    data_root: Path,
    *,
    unit: int,
    lesson: str,
    question_id: str,
    type_code: str,
    knowledge_point: str,
    stem: str,
) -> None:
    payload = {
        "schema_version": 1,
        "grade": 6,
        "volume": 2,
        "unit": unit,
        "questions": [
            {
                "id": question_id,
                "grade": 6,
                "volume": 2,
                "unit": unit,
                "lesson": lesson,
                "paper_types": ["final"],
                "type_code": type_code,
                "knowledge_points": [knowledge_point],
                "stem": stem,
                "options": ["甲", "乙", "丙", "丁"] if type_code == "T4" else [],
                "answer": "A" if type_code == "T4" else "测试答案",
                "explanation": "全册范围夹具题，仅供 LSYE-64 测试使用。",
                "difficulty": "easy",
                "score": 2,
                "source": "own",
                "review_status": "approved",
                "reviewed_by": "测试",
                "reviewed_at": "2026-12-24",
                "created_at": "2026-12-24",
            }
        ],
    }
    target = data_root / "questions" / "grade-6-vol-2" / f"unit-{unit}.yaml"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )


# ---------------------------------------------------------------- 六下目录


def test_grade_6_vol_2_curriculum_exists_and_matches_textbook_toc():
    path = DATA_SRC / "curriculum" / "grade-6-vol-2.yaml"
    assert path.is_file(), "缺 data/curriculum/grade-6-vol-2.yaml"
    curriculum = Curriculum.model_validate(
        yaml.safe_load(path.read_text(encoding="utf-8"))
    )

    assert curriculum.grade == 6
    assert curriculum.volume == 2
    assert curriculum.textbook == "统编版"
    assert [unit.unit for unit in curriculum.units] == list(range(1, 8))

    for number, (title, expected_lessons) in EXPECTED_UNITS.items():
        unit = curriculum.unit(number)
        assert unit is not None, f"缺第 {number} 单元"
        assert unit.title == title
        found = [(lesson.name, lesson.kind.value) for lesson in unit.lessons]
        assert found == expected_lessons, f"第 {number} 单元课文/板块与教材目录不一致"

    poetry = curriculum.unit(7)
    assert poetry is not None
    assert poetry.title == "古诗词诵读"
    assert len(poetry.lessons) == 10, "古诗词诵读应为 10 首"


# ---------------------------------------------------------------- 课文映射


def test_six_down_lesson_mapping_covers_every_lesson_with_valid_points():
    repo = load_repository(DATA_SRC)
    curriculum = repo.curriculum_of(6, 2)
    assert curriculum is not None, "缺六下教材目录"

    defined = repo.knowledge.ids()
    expected_keys = {
        (6, 2, unit.unit, lesson.name)
        for unit in curriculum.units
        for lesson in unit.lessons
    }
    mapped_keys: set[tuple[int, int, int, str]] = set()
    for entry in repo.lesson_mapping.mappings:
        if (entry.grade, entry.volume) != (6, 2):
            continue
        mapped_keys.add((entry.grade, entry.volume, entry.unit, entry.lesson))
        assert curriculum.has_lesson(entry.unit, entry.lesson), (
            f"六下映射 {entry.lesson!r} 不在第 {entry.unit} 单元目录里"
        )
        for point_id in entry.knowledge_points:
            assert point_id in defined, (
                f"{entry.lesson} 映射到未定义知识点 {point_id!r}"
            )

    missing = sorted(expected_keys - mapped_keys)
    assert missing == [], f"六下课文/板块缺知识点映射：{missing}"
    assert mapped_keys <= expected_keys, "六下映射引用了目录中不存在的课文"


# ---------------------------------------------------------------- 配比校准


def test_g6v2_profiles_are_legal_and_final_matches_sample_calibration():
    repo = load_repository(DATA_SRC)
    table: PaperProfileTable = repo.paper_profiles
    assert table.problems(repo.question_types) == []

    for exam in ("midterm", "final"):
        profile = table.find(6, 2, exam)
        assert profile is not None
        assert profile.total_score == 100
        assert round(sum(section.score for section in profile.sections), 2) == 100

        for section in profile.sections:
            assert section.items
            assert round(
                sum(item.count * item.score for item in section.items), 2
            ) == round(section.score, 2)
            for item in section.items:
                spec = repo.question_types.get(item.type_code)
                assert spec is not None and spec.v1_enabled
                assert spec.score_in_range(item.score), (
                    f"{profile.id} 的 {item.type_code} 单题分值 {item.score} 不在题型区间"
                )

    midterm = table.find(6, 2, "midterm")
    assert midterm is not None
    assert midterm.default_units == [1, 2, 3, 4]
    assert {section.key: section.score for section in midterm.sections} == {
        "accumulate": 30,
        "reading": 40,
        "expression": 30,
    }
    for key, expected in MIDTERM_EXPECTED_ITEMS.items():
        assert _slots(midterm, key) == expected

    final = table.find(6, 2, "final")
    assert final is not None
    assert final.default_units is None, "期末不写 default_units = 全册"
    assert final.time_minutes == 90
    assert {section.key: section.score for section in final.sections} == {
        "accumulate": 36,
        "reading": 34,
        "expression": 30,
    }
    for key, expected in FINAL_EXPECTED_ITEMS.items():
        assert _slots(final, key) == expected
    # 三份六下样卷均没有整本书阅读板块（0/3），校准后期末不再排 T15。
    final_types = {
        item.type_code for section in final.sections for item in section.items
    }
    assert "T15" not in final_types


# ------------------------------------------------------------ 期末全册范围


def test_final_full_volume_scope_uses_all_six_down_units(data_copy):
    for path in (data_copy / "questions" / "grade-6-vol-2").glob("*.yaml"):
        path.unlink()

    repo_before = load_repository(data_copy)
    profile = repo_before.paper_profiles.find(6, 2, "final")
    assert profile is not None and profile.default_units is None
    assert select(repo_before, grade=6, volume=2, paper_type="final").questions == []

    with pytest.raises(InsufficientQuestionsError) as excinfo:
        build_paper(
            repo_before,
            grade=6,
            volume=2,
            exam="final",
            seed=1,
            academic_year="2025-2026",
        )
    assert "范围：全册" in str(excinfo.value)

    _write_fixture_question(
        data_copy,
        unit=1,
        lesson="北京的春节",
        question_id="g6v2u1-901",
        type_code="T4",
        knowledge_point="pinyin-tone",
        stem="下列词语中加点字的读音全部正确的一项是（　　）。",
    )
    _write_fixture_question(
        data_copy,
        unit=7,
        lesson="采薇（节选）",
        question_id="g6v2u7-901",
        type_code="T7",
        knowledge_point="wenyan-recite",
        stem="默写《采薇（节选）》中的句子。",
    )
    repo = load_repository(data_copy)

    full = select(repo, grade=6, volume=2, paper_type="final")
    full_ids = {question.id for question in full.questions}
    assert full_ids == {"g6v2u1-901", "g6v2u7-901"}, "期末全册应覆盖 1–6 单元 + unit 7"

    only_unit_1 = select(repo, grade=6, volume=2, paper_type="final", unit=1)
    assert {question.id for question in only_unit_1.questions} == {"g6v2u1-901"}


# ---------------------------------------------------------------- 整库校验


def test_repository_validates_clean_after_six_down_foundation():
    report = validate_repository(load_repository(DATA_SRC))
    assert report.errors == [], report.render()
    assert report.warnings == [], report.render()
