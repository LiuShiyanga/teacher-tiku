"""LSYE-48：题与题之间的垂直间距调大（9pt → 约 16pt）的结构验收。

产品主人 2026-12-15 反馈：下一题题干与上一题作答区之间间隙太小。
`Layout` 里 `question_space_before_pt` 3.0 → 8.0、`answer_space_after_pt` 6.0 → 8.0；
上一题有作答区时，下一题题干段前把两者叠加为 16pt（320 twips）。

作答区是表格，OOXML 的表格没有段落 `w:spacing w:after`，所以「作答区段后」实际落在
**下一题题干的 `w:spacing w:before`** 上：有作答区时为 320 twips（8 + 8pt），
无作答区（选择题/材料后第一题）时为 160 twips（8pt）。材料小标题段前同步由 4pt 调为
8pt（LSYE-48 伴随调整，给新材料前留呼吸感）。

先写失败测试再实现（constitution 原则 I）；不删断言、不放宽。
"""

from __future__ import annotations

import re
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
from teacher_tiku.render.layout import DEFAULT_LAYOUT
from tests.test_helpers import REPO_ROOT

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
TWIPS_PER_PT = 20
NEW_QUESTION_BEFORE_TWIPS = 160  # 新：题干段前 8pt
NEW_AFTER_AREA_BEFORE_TWIPS = 320  # 新：上一题作答区后 8 + 8 = 16pt
NEW_MATERIAL_TITLE_BEFORE_TWIPS = 160  # 新：材料小标题段前 8pt
OLD_QUESTION_BEFORE_TWIPS = 60  # 旧的 question_space_before_pt = 3pt
OLD_AFTER_AREA_BEFORE_TWIPS = 120  # 旧的 answer_space_after_pt = 6pt
OLD_MATERIAL_TITLE_BEFORE_TWIPS = 80  # 旧的 material_title_space_before_pt = 4pt

READING_BODY = "五位壮士屹立在狼牙山顶峰，眺望着群众和部队主力远去的方向。"
STEM_PATTERN = re.compile(r"^\d+\.\s")


def _question(
    number: int,
    stem: str,
    *,
    answer_area: AnswerArea = AnswerArea.LINE,
    options: list[str] | None = None,
    material_id: str | None = None,
) -> Question:
    return Question(
        number=number,
        stem=stem,
        answer="参考答案",
        question_type="课内阅读",
        answer_area=answer_area,
        score=3,
        options=options or [],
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


def _stem_paragraphs(root) -> list[tuple[str, object]]:
    stems: list[tuple[str, object]] = []
    body = root.find(f"{W}body")
    assert body is not None
    for block in body:
        if block.tag != f"{W}p":
            continue
        text = _paragraph_text(block)
        if STEM_PATTERN.match(text):
            stems.append((text, block))
    return stems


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


# ---------------------------------------------------------------- 常量


def test_layout_spacing_constants_are_bumped_to_8pt() -> None:
    assert DEFAULT_LAYOUT.question_space_before_pt == 8.0, (
        "题干段前应由 3pt 调大为 8pt（LSYE-48）"
    )
    assert DEFAULT_LAYOUT.answer_space_after_pt == 8.0, (
        "作答区段后应由 6pt 调大为 8pt（LSYE-48）"
    )
    assert (
        DEFAULT_LAYOUT.question_space_before_pt + DEFAULT_LAYOUT.answer_space_after_pt
        == 16.0
    ), "上一题作答区 → 下一题题干的净间距应为 16pt（8 + 8）"


# ---------------------------------------------------------------- 题与题之间


def test_question_stems_get_8pt_and_16pt_after_answer_area(tmp_path: Path) -> None:
    """选择题后接作答题：题干段前 8pt；作答题后接下一题：题干段前 16pt（8 + 8）。"""
    paper = _paper(
        [
            PaperSection(
                number="一",
                title="积累与运用",
                questions=[
                    _question(
                        1,
                        "下列词语中，加点字的读音全部正确的一项是（　　）。",
                        answer_area=AnswerArea.NONE,
                        options=["A. 甲", "B. 乙", "C. 丙", "D. 丁"],
                    ),
                    _question(2, "阅读短文，回答问题。"),
                    _question(3, "用简洁的语言概括主要内容。"),
                ],
            )
        ]
    )
    _path, root = _render(paper, tmp_path, "spacing.docx")

    first = _paragraph_by_text(
        root, "1. 下列词语中，加点字的读音全部正确的一项是（　　）。"
    )
    second = _paragraph_by_text(root, "2. 阅读短文，回答问题。")
    third = _paragraph_by_text(root, "3. 用简洁的语言概括主要内容。")

    assert _spacing(first).get("before") == str(NEW_QUESTION_BEFORE_TWIPS), (
        f"第 1 题（大题标题后）题干段前应为 8pt（{NEW_QUESTION_BEFORE_TWIPS} twips），"
        f"实测 {_spacing(first)}"
    )
    assert _spacing(second).get("before") == str(NEW_QUESTION_BEFORE_TWIPS), (
        f"选择题（无作答区）后题干段前应为 8pt（{NEW_QUESTION_BEFORE_TWIPS} twips），"
        f"实测 {_spacing(second)}"
    )
    assert _spacing(third).get("before") == str(NEW_AFTER_AREA_BEFORE_TWIPS), (
        f"上一题作答区 → 下一题题干应为 16pt（{NEW_AFTER_AREA_BEFORE_TWIPS} twips），"
        f"实测 {_spacing(third)}"
    )
    for stem in (first, second, third):
        before = _spacing(stem).get("before")
        assert before not in {
            str(OLD_QUESTION_BEFORE_TWIPS),
            str(OLD_AFTER_AREA_BEFORE_TWIPS),
        }, f"题干段前仍在使用旧值（60/120 twips）：{_spacing(stem)}"


def test_midterm_question_stems_use_new_spacing_values(repo, tmp_path: Path) -> None:
    """真实期中卷：全部 26 道题干的段前只出现 160 / 320 twips，不再出现旧值 60 / 120。

    LSYE-75 后每个配比项是一个独立大题（带大题标题）：跨大题时，新大题标题之后的第 1 题
    恢复为普通题干段前 8pt（160 twips）；只有同一大题内上一题有作答区时下一题才 16pt
    （320 twips），如 T7 的第 8 → 第 9 题。
    """
    _path, root = _render(_midterm(repo), tmp_path, "midterm-spacing.docx")
    stems = _stem_paragraphs(root)

    assert len(stems) == 26, f"期中卷应有 26 道小题题干，实测 {len(stems)} 道"
    befores = {text: _spacing(paragraph).get("before") for text, paragraph in stems}
    unexpected = {
        text: before
        for text, before in befores.items()
        if before
        not in {
            str(NEW_QUESTION_BEFORE_TWIPS),
            str(NEW_AFTER_AREA_BEFORE_TWIPS),
        }
    }
    assert not unexpected, f"题干段前出现非新值：{unexpected}"

    # Q1（T2 田字格）与 Q2（T4 选择）分属两个大题：各自在大题标题后都是 8pt。
    q1 = next(text for text in befores if text.startswith("1. "))
    q2 = next(text for text in befores if text.startswith("2. "))
    q3 = next(text for text in befores if text.startswith("3. "))
    q8 = next(text for text in befores if text.startswith("8. "))
    q9 = next(text for text in befores if text.startswith("9. "))
    assert befores[q1] == str(NEW_QUESTION_BEFORE_TWIPS), (
        f"第 1 题题干段前：{befores[q1]}"
    )
    assert befores[q2] == str(NEW_QUESTION_BEFORE_TWIPS), (
        f"第 2 题在大题「二、…」标题之后（与第 1 题分属不同大题），"
        f"题干段前应为 8pt：{befores[q2]}"
    )
    assert befores[q3] == str(NEW_QUESTION_BEFORE_TWIPS), (
        f"第 2 题是选择题（无作答区），第 3 题题干段前应为 8pt：{befores[q3]}"
    )
    assert befores[q8] == str(NEW_QUESTION_BEFORE_TWIPS), (
        f"第 8 题在大题「三、…」标题之后，题干段前应为 8pt：{befores[q8]}"
    )
    assert befores[q9] == str(NEW_AFTER_AREA_BEFORE_TWIPS), (
        f"同一大题内第 8 题有横线作答区 → 第 9 题题干应为 16pt：{befores[q9]}"
    )


# ---------------------------------------------------------------- 阅读材料前后


def test_material_title_gets_8pt_before_and_first_question_keeps_8pt(
    tmp_path: Path,
) -> None:
    """材料正文后第一题恢复为普通题干段前 8pt（LSYE-48）。

    本夹具里材料紧跟默认 `AnswerArea.LINE` 的第 1 题之后：按 LSYE-61（2026-12-24
    产品主人反馈）材料小标题段前在上一题有作答区时应叠加作答区段后 8pt，即
    8 + 8 = 16pt（320 twips）。原断言 160 twips 是旧口径（材料标题只取基础 8pt），
    这里按新口径同步；首篇材料（前面无题）仍为 8pt，由
    `tests/test_reading_material_spacing.py` 覆盖。
    """
    paper = _paper(
        [
            PaperSection(
                number="二",
                title="阅读",
                materials=[
                    PaperMaterial(
                        id="m-test-001",
                        title="狼牙山五壮士（节选）",
                        body=READING_BODY,
                    )
                ],
                questions=[
                    _question(1, "阅读第一题。"),
                    _question(2, "阅读第二题。", material_id="m-test-001"),
                ],
            )
        ]
    )
    _path, root = _render(paper, tmp_path, "material-spacing.docx")

    title = _paragraph_by_text(root, "狼牙山五壮士（节选）")
    body = _paragraph_by_text(root, READING_BODY)
    first = _paragraph_by_text(root, "1. 阅读第一题。")
    second = _paragraph_by_text(root, "2. 阅读第二题。")

    assert _spacing(title).get("before") == str(NEW_AFTER_AREA_BEFORE_TWIPS), (
        "上一题有作答区（LINE）→ 材料标题段前应为 16pt（320 twips = 8pt 材料标题"
        f"+ 8pt 作答区段后，LSYE-61），实测 {_spacing(title)}"
    )
    assert _spacing(title).get("before") not in {
        str(OLD_MATERIAL_TITLE_BEFORE_TWIPS)
    }, "材料标题段前仍是旧的 4pt（80 twips）"
    assert _spacing(body).get("before") in {None, "0"}, "材料正文段前仍为 0"
    assert _spacing(body).get("after") in {None, "0"}, "材料正文段后仍为 0"
    assert _spacing(first).get("before") == str(NEW_QUESTION_BEFORE_TWIPS), (
        f"大题后第 1 题题干段前应为 8pt（160 twips），实测 {_spacing(first)}"
    )
    assert _spacing(second).get("before") == str(NEW_QUESTION_BEFORE_TWIPS), (
        f"材料正文后第一题应恢复为普通题干段前 8pt（160 twips），实测 {_spacing(second)}"
    )
    assert _spacing(second).get("before") != str(NEW_AFTER_AREA_BEFORE_TWIPS), (
        "材料把上一题作答区隔开了，材料后第一题不应再叠加 16pt"
    )


# ---------------------------------------------------------------- 文档口径


def test_spec_section6_records_spacing_change_with_old_and_new_values() -> None:
    """`docs/卷式规格.md` §6 要写明段前/段后改前改后，并注明是 2026-12-15 产品主人要求。"""
    text = (REPO_ROOT / "docs" / "卷式规格.md").read_text(encoding="utf-8")

    stem_row = next(
        line for line in text.splitlines() if line.startswith("| 题干 / 正文 |")
    )
    assert "8pt / 0" in stem_row, f"§6 题干段前应更新为 8pt：{stem_row}"
    assert "3pt" in stem_row and "LSYE-48" in stem_row, (
        f"§6 题干行要写明由 3pt 改 8pt（LSYE-48）：{stem_row}"
    )

    answer_row = next(
        line for line in text.splitlines() if line.startswith("| 作答区（题后间距） |")
    )
    assert "8pt" in answer_row and "6pt" in answer_row, (
        f"§6 作答区行要写明由 6pt 改 8pt：{answer_row}"
    )
    assert "16pt" in answer_row and "2026-12-15" in answer_row, (
        f"§6 作答区行要写明净间距 16pt 与产品主人 2026-12-15 要求：{answer_row}"
    )

    material_row = next(
        line for line in text.splitlines() if line.startswith("| 材料小标题")
    )
    assert "8pt / 2pt" in material_row and "4pt" in material_row, (
        f"§6 材料小标题段前要写明由 4pt 改 8pt：{material_row}"
    )
    assert "LSYE-48" in material_row, f"§6 材料小标题行要注明 LSYE-48：{material_row}"
