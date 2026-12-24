"""Feature 005 的测试：Web 改卷——手动删题 + 同知识点换一题。

TDD：本文件先于实现存在（`specs/005-paper-editing/tasks.md` T001–T003）。实现前全红是
预期状态，红的原因必须是「改卷功能还没实现」（路由 404 / 新模块不存在），不是数据问题。

测试只改 `tmp_path` 里的 `data_copy` 与 `out_dir`，不碰仓库 `data/` 与 `out/`。
夹具题库（unit-1 + unit-2 + 单一期中配比）用来精确控制候选池：
- T4 5 道 approved 同知识点 + 1 道 draft + 1 道只考期末 + 1 道不同分值；
- T5 3 道、T7 5 道；T13 6 道带 3 份材料 + 1 道无材料；T14 1 道、T16 1 道（无候选）；
- T8 仅作候选池硬条件单测（期中配比不取 T8）：同型/同分/知识点/范围/卷型/材料形态各留一条对照。
"""

from __future__ import annotations

import copy
import io
import json
import re
from pathlib import Path

import pytest
import yaml
from docx import Document
from pydantic import ValidationError

from teacher_tiku.data.repository import Repository, load_repository
from teacher_tiku.models.paper import (
    Paper,
    PaperMaterial,
    PaperSection,
)
from teacher_tiku.models.paper import Question as PaperQuestion
from teacher_tiku.web import create_app

REPO_ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN_TERMS = (
    "Paper JSON",
    "seed",
    "draft",
    "题库",
    "profile",
    "YAML",
    "approved",
    "rejected",
    "pydantic",
)

FULL_FORM = {
    "grade_volume": "6-1",
    "exam": "midterm",
    "academic_year": "2025-2026",
    "units": "1",
}

STEM_PATTERN = re.compile(r"^\d+\.\s")

MATERIALS = [
    {"id": "m-g6v1u1-001", "title": "材料甲", "body": "甲文正文：这是第一篇阅读材料。"},
    {"id": "m-g6v1u1-002", "title": "材料乙", "body": "乙文正文：这是第二篇阅读材料。"},
    {"id": "m-g6v1u1-003", "title": "材料丙", "body": "丙文正文：这是第三篇阅读材料。"},
    {"id": "m-g6v1u1-004", "title": "材料丁", "body": "丁文正文：这是第四篇阅读材料。"},
]


def _bank_question(
    qid: str,
    type_code: str,
    score: int,
    stem: str,
    *,
    knowledge_points: tuple[str, ...] = ("kp-a",),
    paper_types: tuple[str, ...] = ("midterm",),
    options: list[str] | None = None,
    material_id: str | None = None,
    review_status: str = "approved",
) -> dict:
    unit = int(qid.split("u")[1].split("-")[0])
    return {
        "id": qid,
        "grade": 6,
        "volume": 1,
        "unit": unit,
        "lesson": "草原",
        "paper_types": list(paper_types),
        "type_code": type_code,
        "knowledge_points": list(knowledge_points),
        "stem": stem,
        "options": list(options or []),
        "material_id": material_id,
        "answer": "示例答案",
        "explanation": "示例解析",
        "difficulty": "easy",
        "score": score,
        "source": "own",
        "review_status": review_status,
    }


def _unit_one_questions() -> list[dict]:
    questions: list[dict] = []
    for index in range(1, 6):
        questions.append(
            _bank_question(
                f"g6v1u1-{index:03d}",
                "T4",
                2,
                f"第 {index} 道单选题。",
                knowledge_points=("kp-a",),
                options=["甲", "乙", "丙", "丁"],
            )
        )
    questions += [
        _bank_question(
            "g6v1u1-006",
            "T4",
            2,
            "草稿单选题。",
            knowledge_points=("kp-a",),
            options=["甲", "乙", "丙", "丁"],
            review_status="draft",
        ),
        _bank_question(
            "g6v1u1-007",
            "T4",
            2,
            "只考期末的单选题。",
            knowledge_points=("kp-a",),
            paper_types=("final",),
            options=["甲", "乙", "丙", "丁"],
        ),
        _bank_question(
            "g6v1u1-008",
            "T4",
            1,
            "分值为 1 的单选题。",
            knowledge_points=("kp-a",),
            options=["甲", "乙", "丙", "丁"],
        ),
    ]
    for index in range(11, 14):
        questions.append(
            _bank_question(
                f"g6v1u1-{index:03d}",
                "T5",
                2,
                f"第 {index} 道读音题。",
                knowledge_points=("kp-b",),
                options=["甲", "乙", "丙", "丁"],
            )
        )
    for index in range(21, 26):
        questions.append(
            _bank_question(
                f"g6v1u1-{index:03d}",
                "T7",
                2,
                f"第 {index} 道默写题。",
                knowledge_points=("kp-c",),
            )
        )
    questions += [
        _bank_question(
            "g6v1u1-031",
            "T13",
            3,
            "阅读小题 031。",
            knowledge_points=("kp-read", "kp-a"),
            material_id="m-g6v1u1-001",
        ),
        _bank_question(
            "g6v1u1-032",
            "T13",
            3,
            "阅读小题 032。",
            knowledge_points=("kp-read", "kp-a"),
            material_id="m-g6v1u1-001",
        ),
        _bank_question(
            "g6v1u1-033",
            "T13",
            3,
            "阅读小题 033。",
            knowledge_points=("kp-read", "kp-b"),
            material_id="m-g6v1u1-002",
        ),
        _bank_question(
            "g6v1u1-034",
            "T13",
            3,
            "阅读小题 034。",
            knowledge_points=("kp-read", "kp-b"),
            material_id="m-g6v1u1-002",
        ),
        _bank_question(
            "g6v1u1-035",
            "T13",
            3,
            "阅读小题 035。",
            knowledge_points=("kp-read", "kp-c"),
            material_id="m-g6v1u1-003",
        ),
        _bank_question(
            "g6v1u1-036",
            "T13",
            3,
            "阅读小题 036。",
            knowledge_points=("kp-read", "kp-c"),
            material_id="m-g6v1u1-003",
        ),
        _bank_question(
            "g6v1u1-037",
            "T13",
            3,
            "无材料的阅读小题。",
            knowledge_points=("kp-read",),
            material_id=None,
        ),
        _bank_question(
            "g6v1u1-041",
            "T14",
            4,
            "课外阅读小题。",
            knowledge_points=("kp-read2",),
            material_id="m-g6v1u1-004",
        ),
        _bank_question(
            "g6v1u1-051",
            "T16",
            30,
            "习作：写一件小事。",
            knowledge_points=("kp-write",),
        ),
        # T8 仅用于候选池硬条件单测（期中配比不取 T8）。
        _bank_question(
            "g6v1u1-061", "T8", 3, "T8 当前题。", knowledge_points=("kp-solo",)
        ),
        _bank_question(
            "g6v1u1-062", "T8", 3, "T8 知识点不同。", knowledge_points=("kp-other",)
        ),
        _bank_question(
            "g6v1u1-063", "T8", 2, "T8 分值不同。", knowledge_points=("kp-solo",)
        ),
        _bank_question(
            "g6v1u1-064",
            "T8",
            3,
            "T8 只考期末。",
            knowledge_points=("kp-solo",),
            paper_types=("final",),
        ),
        _bank_question(
            "g6v1u1-065",
            "T8",
            3,
            "T8 草稿。",
            knowledge_points=("kp-solo",),
            review_status="draft",
        ),
        _bank_question(
            "g6v1u1-066", "T8", 3, "T8 合法候选。", knowledge_points=("kp-solo",)
        ),
    ]
    return questions


def _install_editing_bank(data_copy: Path) -> None:
    """把临时题库换成可控的夹具（只动 data_copy，不碰仓库 data/）。"""
    questions_dir = data_copy / "questions"
    for path in questions_dir.rglob("*.yaml"):
        path.unlink()
    unit_one = {
        "schema_version": 1,
        "grade": 6,
        "volume": 1,
        "unit": 1,
        "materials": MATERIALS,
        "questions": _unit_one_questions(),
    }
    target = questions_dir / "grade-6-vol-1" / "unit-1.yaml"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        yaml.safe_dump(unit_one, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )
    unit_two = {
        "schema_version": 1,
        "grade": 6,
        "volume": 1,
        "unit": 2,
        "materials": [],
        "questions": [
            _bank_question(
                "g6v1u2-061", "T8", 3, "T8 第二单元。", knowledge_points=("kp-solo",)
            )
        ],
    }
    (questions_dir / "grade-6-vol-1" / "unit-2.yaml").write_text(
        yaml.safe_dump(unit_two, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )
    profile = {
        "schema_version": 1,
        "profiles": [
            {
                "id": "editing-g6v1-midterm",
                "grade": 6,
                "volume": 1,
                "exam": "midterm",
                "total_score": 62,
                "time_minutes": 90,
                "notice": "夹具卷，仅供测试。",
                "default_units": [1],
                "sections": [
                    {
                        "key": "accumulate",
                        "title": "积累与运用",
                        "score": 16,
                        "items": [
                            {"type_code": "T4", "count": 2, "score": 2},
                            {"type_code": "T5", "count": 2, "score": 2},
                            {"type_code": "T7", "count": 4, "score": 2},
                        ],
                    },
                    {
                        "key": "reading",
                        "title": "阅读",
                        "score": 16,
                        "items": [
                            {"type_code": "T13", "count": 4, "score": 3},
                            {"type_code": "T14", "count": 1, "score": 4},
                        ],
                    },
                    {
                        "key": "expression",
                        "title": "表达",
                        "score": 30,
                        "items": [{"type_code": "T16", "count": 1, "score": 30}],
                    },
                ],
            }
        ],
    }
    (data_copy / "config" / "paper-profiles.yaml").write_text(
        yaml.safe_dump(profile, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )


@pytest.fixture
def out_dir(tmp_path: Path) -> Path:
    return tmp_path / "out"


@pytest.fixture
def editing_data(data_copy: Path) -> Path:
    _install_editing_bank(data_copy)
    return data_copy


@pytest.fixture
def app(editing_data: Path, out_dir: Path):
    app = create_app(data_dir=editing_data, out_dir=out_dir)
    app.config.update(TESTING=True)
    return app


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def editing_repo(editing_data: Path) -> Repository:
    return load_repository(editing_data)


# --------------------------------------------------------------------------
# 辅助
# --------------------------------------------------------------------------


def _editing():
    from teacher_tiku.assembly import editing

    return editing


def _replacement():
    from teacher_tiku.selection import replacement

    return replacement


def _generate_paper(client, *, seed: str = "20261224") -> str:
    response = client.post("/paper", data={**FULL_FORM, "seed": seed})
    assert response.status_code in (302, 303), response.data[:800]
    location = response.headers["Location"]
    match = re.search(r"/paper/([^/]+)$", location)
    assert match, location
    return match.group(1)


def _json_path(out_dir: Path, paper_id: str) -> Path:
    return out_dir / "papers" / f"{paper_id}.json"


def _docx_path(out_dir: Path, paper_id: str) -> Path:
    return out_dir / "papers" / f"{paper_id}.docx"


def _payload(out_dir: Path, paper_id: str) -> dict:
    return json.loads(_json_path(out_dir, paper_id).read_text(encoding="utf-8"))


def _json_bytes(out_dir: Path, paper_id: str) -> bytes:
    return _json_path(out_dir, paper_id).read_bytes()


def _flat_questions(payload: dict) -> list[dict]:
    return [
        question for section in payload["sections"] for question in section["questions"]
    ]


def _paper_question(repo: Repository, bank_id: str, number: int) -> PaperQuestion:
    bank = repo.by_id(bank_id).question
    spec = repo.question_types.get(bank.type_code)
    assert spec is not None
    return PaperQuestion(
        number=number,
        stem=bank.stem,
        answer=bank.answer,
        question_type=spec.name,
        answer_area=spec.answer_area,
        score=float(bank.score),
        type_code=bank.type_code,
        options=bank.options_for_display(),
        source_id=bank.id,
        material_id=bank.material_id,
        answer_blanks=list(bank.answer_blanks),
        pinyin_hints=list(bank.pinyin_hints),
    )


def _crafted_paper(
    repo: Repository,
    source_ids: list[str],
    *,
    unit: str = "第1单元",
    exam: str = "midterm",
    title: str = "夹具测试试卷",
) -> Paper:
    section_materials: list[PaperMaterial] = []
    seen: set[str] = set()
    questions: list[PaperQuestion] = []
    for index, source_id in enumerate(source_ids, start=1):
        question = _paper_question(repo, source_id, index)
        questions.append(question)
        if question.material_id and question.material_id not in seen:
            material = repo.materials[question.material_id]
            section_materials.append(
                PaperMaterial(id=material.id, title=material.title, body=material.body)
            )
            seen.add(question.material_id)
    section = PaperSection(
        number="一",
        title="阅读",
        materials=section_materials,
        questions=questions,
    )
    return Paper(
        title=title,
        grade="六年级上册",
        unit=unit,
        notice="夹具卷",
        total_score=round(sum(q.score for q in questions), 2),
        seed=42,
        exam=exam,
        academic_year="2025-2026",
        sections=[section],
    )


def _docx_stems(data: bytes) -> list[str]:
    document = Document(io.BytesIO(data))
    return [
        paragraph.text.strip()
        for paragraph in document.paragraphs
        if STEM_PATTERN.match(paragraph.text.strip())
    ]


# --------------------------------------------------------------------------
# US1：删题
# --------------------------------------------------------------------------


def test_preview_offers_delete_and_replace_actions(client):
    paper_id = _generate_paper(client)

    html = client.get(f"/paper/{paper_id}").get_data(as_text=True)

    assert "删除本题" in html
    assert "换一题" in html
    assert f'action="/paper/{paper_id}/question/1/delete"' in html
    assert f'action="/paper/{paper_id}/question/1/replace"' in html


def test_delete_question_renumbers_and_updates_totals(client, out_dir: Path):
    paper_id = _generate_paper(client)
    before = _payload(out_dir, paper_id)
    assert len(_flat_questions(before)) == 14
    assert before["total_score"] == 62
    sorted_before = [q["source_id"] for q in _flat_questions(before)]
    removed = before["sections"][0]["questions"][1]

    response = client.post(f"/paper/{paper_id}/question/2/delete")

    assert response.status_code == 303
    assert response.headers["Location"].startswith(f"/paper/{paper_id}")
    after = _payload(out_dir, paper_id)
    questions = _flat_questions(after)
    assert len(questions) == 13
    assert [q["number"] for q in questions] == list(range(1, 14))
    assert after["total_score"] == 60
    assert [section["number"] for section in after["sections"]] == ["一", "二", "三"]
    assert len(after["sections"][0]["questions"]) == 7
    assert [q["source_id"] for q in questions] == [
        source_id for source_id in sorted_before if source_id != removed["source_id"]
    ]

    preview = client.get(f"/paper/{paper_id}").get_data(as_text=True)
    assert "13 题" in preview
    assert "60 分" in preview
    history = client.get("/papers").get_data(as_text=True)
    assert "13 题" in history
    assert "60 分" in history


def test_delete_question_removes_only_unreferenced_materials(editing_repo: Repository):
    editing = _editing()
    repo = editing_repo

    two_materials = _crafted_paper(repo, ["g6v1u1-031", "g6v1u1-033"])
    updated = editing.delete_question(two_materials, 1)
    assert [m.id for m in updated.sections[0].materials] == ["m-g6v1u1-002"]
    assert updated.sections[0].questions[0].source_id == "g6v1u1-033"
    assert updated.sections[0].questions[0].number == 1
    assert updated.total_score == 3

    shared_material = _crafted_paper(repo, ["g6v1u1-031", "g6v1u1-032"])
    kept = editing.delete_question(shared_material, 1)
    assert [m.id for m in kept.sections[0].materials] == ["m-g6v1u1-001"]
    assert kept.sections[0].questions[0].material_id == "m-g6v1u1-001"


def test_delete_last_question_in_section_is_refused(client, out_dir: Path):
    paper_id = _generate_paper(client)
    payload = _payload(out_dir, paper_id)
    section = next(s for s in payload["sections"] if len(s["questions"]) == 1)
    last_number = section["questions"][0]["number"]
    before_json = _json_bytes(out_dir, paper_id)
    before_docx = _docx_path(out_dir, paper_id).read_bytes()

    response = client.post(f"/paper/{paper_id}/question/{last_number}/delete")
    html = response.get_data(as_text=True)

    assert response.status_code == 400
    assert "最后一道题" in html
    assert "不能删除" in html
    assert "Traceback" not in html
    assert _json_bytes(out_dir, paper_id) == before_json
    assert _docx_path(out_dir, paper_id).read_bytes() == before_docx


def test_delete_unknown_question_number_is_chinese_error(client, out_dir: Path):
    paper_id = _generate_paper(client)
    before = _json_bytes(out_dir, paper_id)

    response = client.post(f"/paper/{paper_id}/question/999/delete")
    html = response.get_data(as_text=True)

    assert response.status_code == 400
    assert "没有第 999 题" in html
    assert "Traceback" not in html
    assert _json_bytes(out_dir, paper_id) == before

    replace = client.post(f"/paper/{paper_id}/question/999/replace")
    replace_html = replace.get_data(as_text=True)
    assert replace.status_code == 400
    assert "没有第 999 题" in replace_html
    assert _json_bytes(out_dir, paper_id) == before


# --------------------------------------------------------------------------
# US2：同知识点换一题
# --------------------------------------------------------------------------


def test_replacement_candidates_enforce_hard_conditions(editing_repo: Repository):
    repo = editing_repo
    replacement = _replacement()

    paper = _crafted_paper(repo, ["g6v1u1-061"])
    candidates = replacement.replacement_candidates(
        repo, paper=paper, question_number=1
    )
    assert [question.id for question in candidates] == ["g6v1u1-066"]

    source = repo.by_id("g6v1u1-061").question
    assert source.knowledge_points == ["kp-solo"]
    assert "g6v1u1-061" not in {q.id for q in candidates}  # 原题本身排除
    assert "g6v1u1-062" not in {q.id for q in candidates}  # 知识点不重合
    assert "g6v1u1-063" not in {q.id for q in candidates}  # 分值不同
    assert "g6v1u1-064" not in {q.id for q in candidates}  # 只考期末
    assert "g6v1u1-065" not in {q.id for q in candidates}  # 草稿不算
    assert "g6v1u2-061" not in {q.id for q in candidates}  # 不在本卷单元范围

    reading_paper = _crafted_paper(repo, ["g6v1u1-031"])
    reading_candidates = replacement.replacement_candidates(
        repo, paper=reading_paper, question_number=1
    )
    reading_ids = {question.id for question in reading_candidates}
    assert "g6v1u1-037" not in reading_ids  # 无材料题不能替带材料题
    assert "g6v1u1-031" not in reading_ids
    assert reading_ids == {
        "g6v1u1-032",
        "g6v1u1-033",
        "g6v1u1-034",
        "g6v1u1-035",
        "g6v1u1-036",
    }
    assert all(question.material_id for question in reading_candidates)


def test_replace_question_swaps_in_place_and_keeps_invariants(
    client, out_dir: Path, editing_repo: Repository
):
    paper_id = _generate_paper(client)
    before = _payload(out_dir, paper_id)
    target = _flat_questions(before)[0]
    assert target["type_code"] == "T4"
    old_source = target["source_id"]
    old_bank = editing_repo.by_id(old_source).question
    old_stem = target["stem"]
    used_before = {q["source_id"] for q in _flat_questions(before)}

    response = client.post(f"/paper/{paper_id}/question/1/replace")

    assert response.status_code == 303
    after = _payload(out_dir, paper_id)
    questions = _flat_questions(after)
    assert len(questions) == 14
    assert after["total_score"] == before["total_score"] == 62
    replaced = questions[0]
    assert replaced["number"] == 1
    assert replaced["type_code"] == "T4"
    assert replaced["score"] == 2
    assert replaced["source_id"] != old_source
    assert len({q["source_id"] for q in questions}) == len(questions)
    new_bank = editing_repo.by_id(replaced["source_id"]).question
    assert new_bank.review_status.value == "approved"
    assert new_bank.type_code == old_bank.type_code
    assert new_bank.score == old_bank.score
    assert set(new_bank.knowledge_points) & set(old_bank.knowledge_points)
    assert new_bank.grade == 6 and new_bank.volume == 1 and new_bank.unit == 1
    assert old_source in used_before
    assert "g6v1u1-006" not in {q["source_id"] for q in questions}
    assert replaced["stem"] != old_stem
    preview = client.get(f"/paper/{paper_id}").get_data(as_text=True)
    assert replaced["stem"] in preview
    assert old_stem not in preview


def test_replace_candidates_rotate_deterministically(editing_repo: Repository):
    editing = _editing()
    repo = editing_repo
    paper = _crafted_paper(repo, ["g6v1u1-001"])

    first = editing.replace_question(repo, paper, 1)
    assert first.sections[0].questions[0].source_id == "g6v1u1-002"
    second = editing.replace_question(repo, first, 1)
    assert second.sections[0].questions[0].source_id == "g6v1u1-003"


def test_replace_question_with_no_candidates_is_refused_with_chinese_reason(
    client, out_dir: Path
):
    paper_id = _generate_paper(client)
    payload = _payload(out_dir, paper_id)
    target = next(q for q in _flat_questions(payload) if q["type_code"] == "T16")
    before_json = _json_bytes(out_dir, paper_id)
    before_docx = _docx_path(out_dir, paper_id).read_bytes()

    response = client.post(f"/paper/{paper_id}/question/{target['number']}/replace")
    html = response.get_data(as_text=True)

    assert response.status_code == 400
    assert "没有可替换" in html
    assert "知识点" in html
    assert "题型" in html
    assert "分值" in html
    assert "原卷" in html
    assert "Traceback" not in html
    assert _json_bytes(out_dir, paper_id) == before_json
    assert _docx_path(out_dir, paper_id).read_bytes() == before_docx


def test_replace_reading_question_maintains_section_materials(
    editing_repo: Repository,
):
    editing = _editing()
    repo = editing_repo
    paper = _crafted_paper(repo, ["g6v1u1-036"])
    assert [m.id for m in paper.sections[0].materials] == ["m-g6v1u1-003"]

    updated = editing.replace_question(repo, paper, 1)

    section = updated.sections[0]
    question = section.questions[0]
    assert question.number == 1
    assert question.source_id == "g6v1u1-031"
    assert question.material_id == "m-g6v1u1-001"
    assert question.score == 3
    assert updated.total_score == 3
    assert [m.id for m in section.materials] == ["m-g6v1u1-001"]
    material = section.materials[0]
    assert material.title == "材料甲"
    assert material.body == "甲文正文：这是第一篇阅读材料。"
    assert "m-g6v1u1-003" not in {m.id for m in section.materials}
    known = {m.id for m in section.materials}
    assert all(
        q.material_id is None or q.material_id in known for q in section.questions
    )

    with pytest.raises(ValidationError):
        PaperSection(
            number="一",
            title="阅读",
            materials=[],
            questions=[question],
        )


def test_replace_reading_question_with_missing_candidate_material_is_refused(
    data_copy: Path,
):
    replacement = _replacement()
    editing = _editing()
    _install_editing_bank(data_copy)
    # 去掉 materials 定义：题目还引用材料，加载会记录数据错误，但题仍可查；
    # 这种候选题在换题时必须被拒绝（不能生成悬空引用）。
    unit_one_path = data_copy / "questions" / "grade-6-vol-1" / "unit-1.yaml"
    payload = yaml.safe_load(unit_one_path.read_text(encoding="utf-8"))
    payload["materials"] = []
    unit_one_path.write_text(
        yaml.safe_dump(payload, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )
    repo = load_repository(data_copy)
    question = _paper_question(repo, "g6v1u1-031", 1)
    paper = Paper(
        title="夹具测试试卷",
        grade="六年级上册",
        unit="第1单元",
        notice="夹具卷",
        total_score=question.score,
        seed=42,
        exam="midterm",
        academic_year="2025-2026",
        sections=[
            PaperSection(
                number="一",
                title="阅读",
                materials=[
                    PaperMaterial(
                        id="m-g6v1u1-001",
                        title="材料甲",
                        body="甲文正文：这是第一篇阅读材料。",
                    )
                ],
                questions=[question],
            )
        ],
    )
    before = copy.deepcopy(paper.model_dump())

    with pytest.raises(replacement.ReplacementUnavailable) as excinfo:
        editing.replace_question(repo, paper, 1)
    assert "没有可替换" in str(excinfo.value)
    assert paper.model_dump() == before


# --------------------------------------------------------------------------
# US3：持久化、缓存与一致性
# --------------------------------------------------------------------------


def test_delete_and_replace_routes_persist_json_and_rewrite_docx(
    client, out_dir: Path, editing_repo: Repository
):
    paper_id = _generate_paper(client)
    original_docx = _docx_path(out_dir, paper_id).read_bytes()

    deleted = client.post(f"/paper/{paper_id}/question/2/delete")
    assert deleted.status_code == 303
    assert not _docx_path(out_dir, paper_id).exists()
    after_delete = _payload(out_dir, paper_id)
    assert len(_flat_questions(after_delete)) == 13

    download = client.get(f"/paper/{paper_id}/docx")
    assert download.status_code == 200
    expected_stems = [
        f"{q['number']}. {q['stem']}" for q in _flat_questions(after_delete)
    ]
    assert _docx_stems(download.data) == expected_stems
    assert download.data != original_docx
    download.close()

    replaced = client.post(f"/paper/{paper_id}/question/1/replace")
    assert replaced.status_code == 303
    assert not _docx_path(out_dir, paper_id).exists()
    after_replace = _payload(out_dir, paper_id)
    replaced_q = _flat_questions(after_replace)[0]
    assert replaced_q["number"] == 1
    assert after_replace["total_score"] == 60
    preview = client.get(f"/paper/{paper_id}").get_data(as_text=True)
    assert f"{replaced_q['number']}. {replaced_q['stem']}" in preview

    redownload = client.get(f"/paper/{paper_id}/docx")
    assert redownload.status_code == 200
    expected_after_replace = [
        f"{q['number']}. {q['stem']}" for q in _flat_questions(after_replace)
    ]
    assert _docx_stems(redownload.data) == expected_after_replace
    redownload.close()


def test_edit_does_not_change_seed_replay(client, out_dir: Path):
    response = client.post("/paper", data={**FULL_FORM, "seed": "12345"})
    assert response.status_code in (302, 303)
    paper_id = response.headers["Location"].rsplit("/", 1)[-1]
    original_bytes = _json_bytes(out_dir, paper_id)

    edit = client.post(f"/paper/{paper_id}/question/2/delete")
    assert edit.status_code == 303
    edited = _payload(out_dir, paper_id)
    assert edited["seed"] == 12345
    assert edited["total_score"] == 60
    assert _json_bytes(out_dir, paper_id) != original_bytes

    replay = client.post("/paper", data={**FULL_FORM, "seed": "12345"})
    assert replay.status_code in (302, 303)
    replay_id = replay.headers["Location"].rsplit("/", 1)[-1]
    assert replay_id != paper_id
    assert _json_bytes(out_dir, replay_id) == original_bytes


def test_edit_routes_reject_cross_origin_and_bad_id_in_chinese(client, out_dir: Path):
    paper_id = _generate_paper(client)
    before = _json_bytes(out_dir, paper_id)

    cross_delete = client.post(
        f"/paper/{paper_id}/question/2/delete",
        headers={"Origin": "http://192.168.1.9:8000"},
    )
    assert cross_delete.status_code == 403
    assert "来源" in cross_delete.get_data(as_text=True)
    assert _json_bytes(out_dir, paper_id) == before

    cross_replace = client.post(
        f"/paper/{paper_id}/question/1/replace",
        headers={"Origin": "http://192.168.1.9:8000"},
    )
    assert cross_replace.status_code == 403
    assert "来源" in cross_replace.get_data(as_text=True)
    assert _json_bytes(out_dir, paper_id) == before

    bad_id = client.post("/paper/not-a-paper-id/question/1/delete")
    assert bad_id.status_code == 404
    assert "找不到" in bad_id.get_data(as_text=True)
    assert "Traceback" not in bad_id.get_data(as_text=True)

    bad_number = client.post(f"/paper/{paper_id}/question/abc/delete")
    assert bad_number.status_code == 404
    assert "Traceback" not in bad_number.get_data(as_text=True)


def test_edited_pages_keep_forbidden_terms_and_paths_out(client, out_dir: Path):
    response = client.post("/sample-paper")
    assert response.status_code in (302, 303)
    paper_id = response.headers["Location"].rsplit("/", 1)[-1]
    payload = _payload(out_dir, paper_id)
    section = next(s for s in payload["sections"] if len(s["questions"]) > 1)
    target_number = section["questions"][0]["number"]

    edited = client.post(f"/paper/{paper_id}/question/{target_number}/delete")
    assert edited.status_code == 303
    edited_html = client.get(f"/paper/{paper_id}").get_data(as_text=True)
    failed = client.post(f"/paper/{paper_id}/question/1/replace")
    failed_html = failed.get_data(as_text=True)

    assert failed.status_code == 400
    assert "示例试卷" in failed_html
    assert "Traceback" not in failed_html
    absolute = str(REPO_ROOT)
    for html in (edited_html, failed_html):
        lowered = html.lower()
        for term in FORBIDDEN_TERMS:
            assert term.lower() not in lowered, f"页面出现了内部术语 {term!r}"
        assert absolute not in html
        assert absolute.replace("\\", "/") not in html
        assert "C:\\" not in html
        assert "C:/" not in html


# --------------------------------------------------------------------------
# LSYE-50 交互优化：改卷走 HTMX 局部刷新，不整页重载、不跳回顶部
# --------------------------------------------------------------------------


def _assert_fragment_only(html: str) -> None:
    assert 'id="preview-content"' in html
    assert "<!doctype" not in html.lower()
    assert "<html" not in html.lower()
    assert "</html>" not in html.lower()
    assert '<header class="masthead"' not in html
    assert "/static/htmx.min.js" not in html


def test_edit_forms_use_htmx_partial_swap_and_preserve_scroll(client):
    paper_id = _generate_paper(client)
    html = client.get(f"/paper/{paper_id}").get_data(as_text=True)

    assert 'id="preview-content"' in html
    assert f'hx-post="/paper/{paper_id}/question/1/delete"' in html
    assert f'hx-post="/paper/{paper_id}/question/1/replace"' in html
    assert 'hx-target="#preview-content"' in html
    assert 'hx-swap="outerHTML show:none"' in html
    # 兜底：没启用脚本时仍是普通表单 POST。
    assert f'action="/paper/{paper_id}/question/1/delete"' in html
    # 局部刷新前后保存/恢复滚动位置，避免跳回顶部。
    assert "htmx:beforeSwap" in html
    assert "htmx:afterSwap" in html
    assert "window.scrollTo" in html


def test_htmx_delete_returns_fragment_without_full_page_flash(client, out_dir: Path):
    paper_id = _generate_paper(client)
    response = client.post(
        f"/paper/{paper_id}/question/2/delete",
        headers={"HX-Request": "true"},
    )
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Location" not in response.headers
    _assert_fragment_only(html)
    assert "已删除原第 2 题" in html
    assert "13 题" in html
    assert "60 分" in html
    assert "删除本题" in html and "换一题" in html
    payload = _payload(out_dir, paper_id)
    assert len(_flat_questions(payload)) == 13
    assert payload["total_score"] == 60


def test_htmx_replace_returns_fragment_with_new_question(client, out_dir: Path):
    paper_id = _generate_paper(client)
    before = _payload(out_dir, paper_id)
    old_stem = _flat_questions(before)[0]["stem"]

    response = client.post(
        f"/paper/{paper_id}/question/1/replace",
        headers={"HX-Request": "true"},
    )
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Location" not in response.headers
    _assert_fragment_only(html)
    after = _payload(out_dir, paper_id)
    new_question = _flat_questions(after)[0]
    assert new_question["source_id"] != _flat_questions(before)[0]["source_id"]
    assert new_question["stem"] != old_stem
    assert new_question["stem"] in html
    assert old_stem not in html
    assert "已为第 1 题换上同知识点的新题" in html


def test_htmx_edit_failure_returns_fragment_and_keeps_paper_unchanged(
    client, out_dir: Path
):
    paper_id = _generate_paper(client)
    payload = _payload(out_dir, paper_id)
    target = next(q for q in _flat_questions(payload) if q["type_code"] == "T16")
    before_json = _json_bytes(out_dir, paper_id)
    before_docx = _docx_path(out_dir, paper_id).read_bytes()

    response = client.post(
        f"/paper/{paper_id}/question/{target['number']}/replace",
        headers={"HX-Request": "true"},
    )
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    _assert_fragment_only(html)
    assert "没有可替换" in html
    assert "原卷" in html
    assert "删除本题" in html and "换一题" in html
    assert _flat_questions(payload)[-1]["stem"] in html
    assert _json_bytes(out_dir, paper_id) == before_json
    assert _docx_path(out_dir, paper_id).read_bytes() == before_docx

    section = next(s for s in payload["sections"] if len(s["questions"]) == 1)
    last_number = section["questions"][0]["number"]
    last_response = client.post(
        f"/paper/{paper_id}/question/{last_number}/delete",
        headers={"HX-Request": "true"},
    )
    last_html = last_response.get_data(as_text=True)
    assert last_response.status_code == 200
    _assert_fragment_only(last_html)
    assert "最后一道题" in last_html
    assert _json_bytes(out_dir, paper_id) == before_json


def test_non_htmx_edit_keeps_redirect_fallback(client):
    paper_id = _generate_paper(client)
    response = client.post(f"/paper/{paper_id}/question/2/delete")

    assert response.status_code == 303
    assert response.headers["Location"].startswith(f"/paper/{paper_id}")


# --------------------------------------------------------------------------
# LSYE-50 交互优化（二）：底部提示框自动淡出 + 样式升级
# --------------------------------------------------------------------------


def test_preview_without_edit_message_has_no_toast(client):
    paper_id = _generate_paper(client)
    html = client.get(f"/paper/{paper_id}").get_data(as_text=True)

    assert 'class="edit-toast"' not in html


def test_success_toast_has_auto_dismiss_and_polished_card(client, out_dir: Path):
    paper_id = _generate_paper(client)
    response = client.post(
        f"/paper/{paper_id}/question/2/delete",
        headers={"HX-Request": "true"},
    )
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert 'class="edit-toast"' in html
    assert 'data-dismiss-ms="3200"' in html
    assert 'class="toast-card is-success"' in html
    assert '<span class="toast-icon"' in html
    assert "已删除原第 2 题" in html


def test_error_toast_stays_longer_and_uses_error_style(client, out_dir: Path):
    paper_id = _generate_paper(client)
    payload = _payload(out_dir, paper_id)
    target = next(q for q in _flat_questions(payload) if q["type_code"] == "T16")

    response = client.post(
        f"/paper/{paper_id}/question/{target['number']}/replace",
        headers={"HX-Request": "true"},
    )
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert 'class="edit-toast"' in html
    assert 'data-dismiss-ms="5200"' in html
    assert 'class="toast-card is-error"' in html
    assert '<span class="toast-icon"' in html
    assert "没有可替换" in html


def test_preview_scripts_and_css_dismiss_toast_with_slow_fade(client):
    paper_id = _generate_paper(client)
    html = client.get(f"/paper/{paper_id}").get_data(as_text=True)

    assert "is-leaving" in html
    assert "data-dismiss-ms" in html
    assert "setTimeout" in html

    css = client.get("/static/app.css").get_data(as_text=True)
    for token in (
        ".edit-toast",
        ".toast-card",
        ".toast-icon",
        "is-leaving",
        "@keyframes toast-in",
        "@keyframes toast-out",
        "prefers-reduced-motion",
    ):
        assert token in css, token


def test_toast_success_uses_green_and_error_uses_red(client):
    css = client.get("/static/app.css").get_data(as_text=True)

    assert "--success:" in css
    assert (
        ".edit-toast .toast-card.is-success { border-left-color: var(--success); }"
        in css
    )
    assert (
        ".edit-toast .toast-card.is-success .toast-icon { color: var(--success); }"
        in css
    )
    assert ".edit-toast .toast-card.is-error {" in css
    assert "border-left-color: var(--vermilion);" in css
    assert (
        ".edit-toast .toast-card.is-error .toast-icon { color: var(--vermilion); }"
        in css
    )
    dark_theme = css.split("@media (prefers-color-scheme: dark)", 1)[1]
    assert "--success:" in dark_theme
