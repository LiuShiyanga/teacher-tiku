"""LSYE-61：阅读材料过渡间距（上一题作答区 → 下一阅读材料小标题）的结构验收。

产品主人 2026-12-24 反馈：下一阅读材料（节选）标题与上一题作答区之间间距太小。
材料小标题基础段前 8pt / 段后 2pt（LSYE-48）不变；当上一题有作答区时，作答区段后
（表格无段落 `w:after`）叠加到材料小标题段前，净间距 8 + 8 = 16pt（320 twips），
与题与题之间的净间距一致。大题标题/指导语后的首篇材料、上一题无作答区时仍为 8pt；
材料正文段前/段后保持 0 / 0、材料正文后第一题仍为普通题干段前 8pt，不把作答区段后
带过整段材料（LSYE-48）。
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from teacher_tiku.assembly.paper import build_paper
from teacher_tiku.models.enums import PaperType
from teacher_tiku.models.paper import (
    AnswerArea,
    Paper,
    PaperMaterial,
    PaperSection,
    Question,
)
from teacher_tiku.render.docx import render_paper
from tests.test_helpers import REPO_ROOT

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
BASE_MATERIAL_TITLE_BEFORE_TWIPS = "160"  # 材料小标题基础段前 8pt
AFTER_AREA_MATERIAL_TITLE_BEFORE_TWIPS = "320"  # 8pt 材料标题 + 8pt 作答区段后 = 16pt
MATERIAL_TITLE_AFTER_TWIPS = "40"  # 材料小标题段后 2pt（不动）
QUESTION_BEFORE_TWIPS = "160"  # 普通题干段前 8pt
AFTER_AREA_BEFORE_TWIPS = "320"  # 上一题作答区 → 下一题题干 16pt（LSYE-48）

BODY_GRASSLAND = "这次，我看到了草原。那里的天比别处的更可爱，空气是那么清鲜。"
BODY_LANGSHAN = "五位壮士屹立在狼牙山顶峰，眺望着群众和部队主力远去的方向。"


def _question(
    number: int,
    stem: str,
    *,
    answer_area: AnswerArea = AnswerArea.LINE,
    material_id: str | None = None,
) -> Question:
    return Question(
        number=number,
        stem=stem,
        answer="参考答案",
        question_type="课内阅读",
        answer_area=answer_area,
        score=3,
        material_id=material_id,
    )


def _paper(sections: list[PaperSection]) -> Paper:
    return Paper(
        title="2025-2026学年第一学期六年级语文期中试卷",
        grade="六年级上册",
        unit="第1–4单元",
        notice="",
        total_score=round(
            sum(
                question.score for section in sections for question in section.questions
            ),
            2,
        ),
        exam="midterm",
        academic_year="2025-2026",
        sections=sections,
    )


def _render(paper: Paper, tmp_path: Path, name: str):
    path = render_paper(paper, tmp_path / name)
    with zipfile.ZipFile(path) as archive:
        root = ET.fromstring(archive.read("word/document.xml"))
    return path, root


def _paragraph_text(paragraph) -> str:
    return "".join(node.text or "" for node in paragraph.iter(f"{W}t")).strip()


def _paragraph_by_text(root, text: str):
    for paragraph in root.iter(f"{W}p"):
        if _paragraph_text(paragraph) == text:
            return paragraph
    raise AssertionError(f"卷面里找不到段落：{text!r}")


def _spacing(paragraph) -> dict[str, str]:
    spacing = paragraph.find(f"{W}pPr/{W}spacing")
    if spacing is None:
        return {}
    return {key.split("}")[-1]: value for key, value in spacing.attrib.items()}


def _midterm(repo) -> Paper:
    return build_paper(
        repo,
        grade=6,
        volume=1,
        exam=PaperType.MIDTERM,
        units=[1, 2, 3, 4],
        academic_year="2025-2026",
        seed=42,
    )


def test_material_title_after_answer_area_gets_16pt_and_first_question_keeps_8pt(
    tmp_path: Path,
) -> None:
    """上一题有作答区 → 下一材料标题 16pt；首篇材料与材料后第一题仍为 8pt。"""
    paper = _paper(
        [
            PaperSection(
                number="二",
                title="阅读",
                instruction="阅读短文，回答问题。",
                materials=[
                    PaperMaterial(
                        id="m-test-001",
                        title="草原（节选）",
                        body=BODY_GRASSLAND,
                    ),
                    PaperMaterial(
                        id="m-test-002",
                        title="狼牙山五壮士（节选）",
                        body=BODY_LANGSHAN,
                    ),
                ],
                questions=[
                    _question(14, "草原第一题。", material_id="m-test-001"),
                    _question(15, "草原第二题。", material_id="m-test-001"),
                    _question(16, "狼牙山第一题。", material_id="m-test-002"),
                ],
            )
        ]
    )
    _path, root = _render(paper, tmp_path, "material-transition.docx")

    first_title = _paragraph_by_text(root, "草原（节选）")
    second_title = _paragraph_by_text(root, "狼牙山五壮士（节选）")
    first_body = _paragraph_by_text(root, BODY_GRASSLAND)
    second_body = _paragraph_by_text(root, BODY_LANGSHAN)
    q14 = _paragraph_by_text(root, "14. 草原第一题。")
    q15 = _paragraph_by_text(root, "15. 草原第二题。")
    q16 = _paragraph_by_text(root, "16. 狼牙山第一题。")

    assert _spacing(first_title).get("before") == BASE_MATERIAL_TITLE_BEFORE_TWIPS, (
        "大题标题/指导语后的首篇材料标题段前应为 8pt（160 twips），"
        f"实测 {_spacing(first_title)}"
    )
    assert _spacing(second_title).get("before") == (
        AFTER_AREA_MATERIAL_TITLE_BEFORE_TWIPS
    ), (
        "上一题有作答区（LINE）→ 下一材料标题段前应为 16pt（320 twips = 8 + 8），"
        f"实测 {_spacing(second_title)}"
    )
    for title in (first_title, second_title):
        assert _spacing(title).get("after") == MATERIAL_TITLE_AFTER_TWIPS, (
            f"材料小标题段后应保持 2pt（40 twips），实测 {_spacing(title)}"
        )

    for body in (first_body, second_body):
        assert _spacing(body).get("before") in {None, "0"}, (
            f"材料正文段前应保持 0，实测 {_spacing(body)}"
        )
        assert _spacing(body).get("after") in {None, "0"}, (
            f"材料正文段后应保持 0，实测 {_spacing(body)}"
        )

    assert _spacing(q14).get("before") == QUESTION_BEFORE_TWIPS, (
        f"材料正文后第一题题干段前应保持 8pt（160 twips），实测 {_spacing(q14)}"
    )
    assert _spacing(q15).get("before") == AFTER_AREA_BEFORE_TWIPS, (
        "LSYE-48 题与题净间距不变：上一题作答区 → 下一题题干应为 16pt（320 twips），"
        f"实测 {_spacing(q15)}"
    )
    assert _spacing(q16).get("before") == QUESTION_BEFORE_TWIPS, (
        "材料正文后第一题应恢复为普通题干段前 8pt（160 twips），"
        f"不把作答区段后带过整段材料，实测 {_spacing(q16)}"
    )


def test_material_title_after_question_without_answer_area_stays_8pt(
    tmp_path: Path,
) -> None:
    """上一题无作答区时，下一材料标题仍为 8pt（160 twips），不叠加作答区段后。"""
    paper = _paper(
        [
            PaperSection(
                number="二",
                title="阅读",
                materials=[
                    PaperMaterial(
                        id="m-test-001",
                        title="草原（节选）",
                        body=BODY_GRASSLAND,
                    ),
                    PaperMaterial(
                        id="m-test-002",
                        title="狼牙山五壮士（节选）",
                        body=BODY_LANGSHAN,
                    ),
                ],
                questions=[
                    _question(
                        14,
                        "选择题后接阅读材料。",
                        answer_area=AnswerArea.NONE,
                        material_id="m-test-001",
                    ),
                    _question(15, "狼牙山第一题。", material_id="m-test-002"),
                ],
            )
        ]
    )
    _path, root = _render(paper, tmp_path, "material-after-no-area.docx")

    second_title = _paragraph_by_text(root, "狼牙山五壮士（节选）")
    q15 = _paragraph_by_text(root, "15. 狼牙山第一题。")

    assert _spacing(second_title).get("before") == BASE_MATERIAL_TITLE_BEFORE_TWIPS, (
        "上一题无作答区（NONE）→ 下一材料标题段前应保持 8pt（160 twips），"
        f"实测 {_spacing(second_title)}"
    )
    assert _spacing(q15).get("before") == QUESTION_BEFORE_TWIPS, (
        f"材料正文后第一题题干段前应保持 8pt（160 twips），实测 {_spacing(q15)}"
    )


def test_real_midterm_material_titles_get_16pt_after_previous_answer_area(
    repo, tmp_path: Path
) -> None:
    """真实期中卷：大题标题后的首篇材料 8pt；同一大题内紧跟作答区的材料 16pt。

    LSYE-75 后阅读部分分成两个大题：T13（草原、狼牙山）与 T14（猫）。T13 大题标题后的
    首篇材料 8pt，同一大题内第二篇材料紧跟作答区 16pt；T14 大题标题后的首篇材料按
    卷式规格 §6 恢复基础 8pt（不再跨过大题标题继承上一题的作答区段后）。
    """
    paper = _midterm(repo)
    reading_section = next(section for section in paper.sections if section.materials)
    materials = {material.id: material for material in reading_section.materials}
    _path, root = _render(paper, tmp_path, "midterm-material-transition.docx")

    block_by_number = {
        number: index
        for index, block in enumerate(reading_section.blocks)
        for number in block.question_numbers
    }
    printed: set[str] = set()
    previous_has_area = False
    current_block: int | None = None
    title_transitions: list[tuple[str, str]] = []
    first_question_numbers: list[int] = []
    for question in reading_section.questions:
        block_index = block_by_number.get(question.number)
        if block_index != current_block:
            current_block = block_index
            previous_has_area = False
        if question.material_id and question.material_id not in printed:
            material = materials[question.material_id]
            assert material.title is not None
            expected_title_before = (
                AFTER_AREA_MATERIAL_TITLE_BEFORE_TWIPS
                if previous_has_area
                else BASE_MATERIAL_TITLE_BEFORE_TWIPS
            )
            title = _paragraph_by_text(root, material.title)
            assert _spacing(title).get("before") == expected_title_before, (
                f"材料「{material.title}」段前应为 {expected_title_before} twips，"
                f"实测 {_spacing(title)}"
            )
            title_transitions.append((material.title, expected_title_before))
            printed.add(question.material_id)

            stem = _paragraph_by_text(root, f"{question.number}. {question.stem}")
            assert _spacing(stem).get("before") == QUESTION_BEFORE_TWIPS, (
                f"材料后第一题（第 {question.number} 题）题干段前应保持 8pt"
                f"（160 twips），实测 {_spacing(stem)}"
            )
            first_question_numbers.append(question.number)
            previous_has_area = False
        previous_has_area = question.answer_area is not AnswerArea.NONE

    assert title_transitions == [
        ("草原（节选）", BASE_MATERIAL_TITLE_BEFORE_TWIPS),
        ("狼牙山五壮士（节选）", AFTER_AREA_MATERIAL_TITLE_BEFORE_TWIPS),
        ("猫（节选）", BASE_MATERIAL_TITLE_BEFORE_TWIPS),
    ], f"真实期中卷阅读材料标题段前不符合预期：{title_transitions}"
    assert len(first_question_numbers) == 3, (
        f"真实期中卷应有三篇材料各带第一道小题，实测 {first_question_numbers}"
    )


def test_spec_section6_records_lsye61_material_transition() -> None:
    """`docs/卷式规格.md` §6 要记录 2026-12-24 反馈与 LSYE-61 结论，并保留原有口径。"""
    text = (REPO_ROOT / "docs" / "卷式规格.md").read_text(encoding="utf-8")

    material_row = next(
        line for line in text.splitlines() if line.startswith("| 材料小标题")
    )
    assert "8pt / 2pt" in material_row, (
        f"§6 材料小标题基础段前/段后仍应写明 8pt / 2pt：{material_row}"
    )
    assert "4pt" in material_row and "LSYE-48" in material_row, (
        f"§6 材料小标题行要保留 LSYE-48 由 4pt 改 8pt 的记录：{material_row}"
    )
    assert "LSYE-61" in material_row, (
        f"§6 材料小标题行要注明 LSYE-61 的过渡间距结论：{material_row}"
    )
    assert "2026-12-24" in material_row, (
        f"§6 材料小标题行要记录 2026-12-24 产品主人反馈：{material_row}"
    )
    assert "16pt" in material_row, (
        f"§6 材料小标题行要写明紧跟作答区时净间距 16pt：{material_row}"
    )

    note_lines = [
        line
        for line in text.splitlines()
        if "LSYE-61" in line and not line.startswith("| 材料小标题")
    ]
    assert note_lines, "§6 题间距说明要补充 LSYE-61（2026-12-24）结论"
    assert any(
        "2026-12-24" in line and "16pt" in line and "8pt / 2pt" in line
        for line in note_lines
    ), f"§6 题间距说明需包含日期、净间距 16pt 与基础 8pt / 2pt：{note_lines}"
