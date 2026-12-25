"""LSYE-49：题干与本题作答区之间空隙稍收紧（题干固定行距 24pt → 20pt）。

产品主人 2026-12-15 反馈：每题的题干与作答区之间空隙稍微小一点。
`Layout` 新增 `question_line_pt = 20.0`，题干段落显式设**固定行距** 20pt
（`w:line="400" w:lineRule="exact"`），不再继承 `Normal` 的 1.5 倍行距
（`w:line="360" w:lineRule="auto"`，12pt 字实际行盒约 23.4pt）：行盒收紧约
3.4pt（≈1.2mm），肉眼能感觉到但不拥挤。

只改题干段落：选项、阅读材料、卷头、大题标题、材料小标题等都保持原参数；
`Normal` 样式本身保持 1.5 倍行距不动。先写失败测试再实现（constitution 原则 I）；
不删断言、不放宽。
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
NEW_QUESTION_LINE_TWIPS = "400"  # 20pt 固定行距
OLD_INHERITED_LINE_TWIPS = "360"  # Normal 样式的 1.5 倍行距
QUESTION_BEFORE_TWIPS = 160  # 题干段前 8pt（LSYE-48）
AFTER_AREA_BEFORE_TWIPS = 320  # 上一题作答区 → 下一题题干净 16pt（LSYE-48）
OPTION_LINE_TWIPS = "440"  # 选项固定 22pt（§6，不动）
MATERIAL_LINE_TWIPS = "440"  # 阅读材料固定 22pt（§6，不动）
STEM_PATTERN = re.compile(r"^\d+\.\s")

READING_TITLE = "狼牙山五壮士（节选）"
READING_BODY = "五位壮士屹立在狼牙山顶峰，眺望着群众和部队主力远去的方向。"
LONG_STEM = (
    "阅读短文，回答问题：五位壮士在完成任务后毅然跳下悬崖，请结合短文中"
    "描写他们动作与神态的语句，写出你从中体会到的精神品质，并简要说明理由。"
)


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
        notice="本卷由题库自动组卷，印发前请老师校对。",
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
        document = ET.fromstring(archive.read("word/document.xml"))
        styles = ET.fromstring(archive.read("word/styles.xml"))
    return path, document, styles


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


def _normal_spacing(styles) -> dict[str, str]:
    for style in styles.iter(f"{W}style"):
        if style.get(f"{W}styleId") == "Normal":
            spacing = style.find(f"{W}pPr/{W}spacing")
            assert spacing is not None, "Normal 样式应有 w:spacing（1.5 倍行距）"
            return {key.split("}")[-1]: value for key, value in spacing.attrib.items()}
    raise AssertionError("styles.xml 里找不到 Normal 样式")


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


def test_layout_question_line_pt_is_20pt() -> None:
    assert DEFAULT_LAYOUT.question_line_pt == 20.0, (
        "题干固定行距应为 20pt（LSYE-49 由继承 1.5 倍 ≈ 23.4pt 收紧到固定 20pt）"
    )


# ---------------------------------------------------------------- 题干固定行距


def test_question_stems_get_exact_20pt_line_spacing(tmp_path: Path) -> None:
    """题干段落显式固定行距 20pt（line=400 / exact），不再靠 Normal 的 360/auto。"""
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
                    _question(3, LONG_STEM),
                ],
            )
        ]
    )
    _path, document, styles = _render(paper, tmp_path, "stem-line.docx")

    stems = _stem_paragraphs(document)
    assert len(stems) == 3, (
        f"应识别到 3 道题干，实测 {len(stems)} 道：{[t for t, _ in stems]}"
    )
    for text, paragraph in stems:
        spacing = _spacing(paragraph)
        assert spacing.get("line") == NEW_QUESTION_LINE_TWIPS, (
            f"题干应设固定行距 20pt（line=400 twips），实测 {text[:20]!r}：{spacing}"
        )
        assert spacing.get("lineRule") == "exact", (
            f"题干行距必须是固定值 exact（不是倍数），实测 {text[:20]!r}：{spacing}"
        )
        assert spacing.get("line") != OLD_INHERITED_LINE_TWIPS, (
            f"题干不应再继承 Normal 的 1.5 倍行距（line=360）：{spacing}"
        )
        assert spacing.get("lineRule") != "auto", (
            f"题干行距不应是 auto 倍数行距：{spacing}"
        )

    # 既有题间距（LSYE-48）保持不变：第 1 题段前 8pt，第 2 题（第 1 题无作答区）8pt，
    # 第 3 题（第 2 题有作答区）16pt。
    stem_spacings = {text: _spacing(paragraph) for text, paragraph in stems}
    first = next(
        attrs for text, attrs in stem_spacings.items() if text.startswith("1. ")
    )
    second = next(
        attrs for text, attrs in stem_spacings.items() if text.startswith("2. ")
    )
    third = next(
        attrs for text, attrs in stem_spacings.items() if text.startswith("3. ")
    )
    assert first.get("before") == str(QUESTION_BEFORE_TWIPS), first
    assert second.get("before") == str(QUESTION_BEFORE_TWIPS), second
    assert third.get("before") == str(AFTER_AREA_BEFORE_TWIPS), third

    # Normal 样式保持 1.5 倍行距不动（只改题干段落，不全局改行距）。
    normal = _normal_spacing(styles)
    assert normal.get("line") == OLD_INHERITED_LINE_TWIPS, normal
    assert normal.get("lineRule") == "auto", normal


def test_only_stem_paragraphs_are_tightened(tmp_path: Path) -> None:
    """选项、材料、卷头、大题标题等不受影响，仍按各自原参数。"""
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
                        options=["A. 甲", "B. 乙"],
                    ),
                    _question(2, "阅读短文，回答问题。", material_id="m-test-001"),
                ],
                materials=[
                    PaperMaterial(
                        id="m-test-001",
                        title=READING_TITLE,
                        body=READING_BODY,
                    )
                ],
            )
        ]
    )
    _path, document, _styles = _render(paper, tmp_path, "others-untouched.docx")

    option = _paragraph_by_text(document, "A. 甲")
    option_spacing = _spacing(option)
    assert option_spacing.get("line") == OPTION_LINE_TWIPS, option_spacing
    assert option_spacing.get("lineRule") == "exact", option_spacing

    material_title = _paragraph_by_text(document, READING_TITLE)
    material_title_spacing = _spacing(material_title)
    assert material_title_spacing.get("line") == MATERIAL_LINE_TWIPS, (
        material_title_spacing
    )
    assert material_title_spacing.get("lineRule") == "exact", material_title_spacing

    material_body = _paragraph_by_text(document, READING_BODY)
    material_body_spacing = _spacing(material_body)
    assert material_body_spacing.get("line") == MATERIAL_LINE_TWIPS, (
        material_body_spacing
    )
    assert material_body_spacing.get("lineRule") == "exact", material_body_spacing

    heading = _paragraph_by_text(document, "第一部分 积累与运用（6分）")
    heading_spacing = _spacing(heading)
    # LSYE-70：部分标题按卷式规格 §6 为固定行距 24pt（480 twips），不是题干的 20pt。
    assert heading_spacing.get("line") == "480", heading_spacing
    assert heading_spacing.get("lineRule") == "exact", heading_spacing
    assert heading_spacing.get("line") != NEW_QUESTION_LINE_TWIPS, heading_spacing

    title = _paragraph_by_text(document, "2025-2026学年第一学期六年级语文期中试卷")
    title_spacing = _spacing(title)
    # LSYE-70：主标题按卷式规格 §6 固定行距 26pt（520 twips），不是题干的 20pt。
    assert title_spacing.get("line") == "520", title_spacing
    assert title_spacing.get("lineRule") == "exact", title_spacing
    assert title_spacing.get("line") != NEW_QUESTION_LINE_TWIPS, title_spacing

    notice = _paragraph_by_text(document, "本卷由题库自动组卷，印发前请老师校对。")
    notice_spacing = _spacing(notice)
    assert "line" not in notice_spacing, f"卷首语不应被改行距：{notice_spacing}"


def test_midterm_all_26_stems_use_exact_20pt_line_spacing(repo, tmp_path: Path) -> None:
    """真实期中卷：全部 26 道题干固定行距 20pt，且不再出现 360/auto。"""
    _path, document, styles = _render(
        _midterm(repo), tmp_path, "midterm-stem-line.docx"
    )
    stems = _stem_paragraphs(document)

    assert len(stems) == 26, f"期中卷应有 26 道小题题干，实测 {len(stems)} 道"
    bad = {
        text: _spacing(paragraph)
        for text, paragraph in stems
        if _spacing(paragraph).get("line") != NEW_QUESTION_LINE_TWIPS
        or _spacing(paragraph).get("lineRule") != "exact"
    }
    assert not bad, f"以下题干未使用固定 20pt 行距：{bad}"

    inherited = {
        text: _spacing(paragraph)
        for text, paragraph in stems
        if _spacing(paragraph).get("line") == OLD_INHERITED_LINE_TWIPS
        or _spacing(paragraph).get("lineRule") == "auto"
    }
    assert not inherited, f"以下题干仍在继承 1.5 倍行距：{inherited}"

    befores = {text: _spacing(paragraph).get("before") for text, paragraph in stems}
    unexpected = {
        text: before
        for text, before in befores.items()
        if before not in {str(QUESTION_BEFORE_TWIPS), str(AFTER_AREA_BEFORE_TWIPS)}
    }
    assert not unexpected, f"题干段前出现非 LSYE-48 值：{unexpected}"

    normal = _normal_spacing(styles)
    assert normal.get("line") == OLD_INHERITED_LINE_TWIPS, (
        f"Normal 样式应保持 1.5 倍行距不动：{normal}"
    )
    assert normal.get("lineRule") == "auto", normal


# ---------------------------------------------------------------- 文档口径


def test_spec_section6_records_question_line_spacing_change() -> None:
    """`docs/卷式规格.md` §6「题干 / 正文」行距改为固定 20pt 并注明 LSYE-49。"""
    text = (REPO_ROOT / "docs" / "卷式规格.md").read_text(encoding="utf-8")

    stem_row = next(
        line for line in text.splitlines() if line.startswith("| 题干 / 正文 |")
    )
    assert "固定 20pt" in stem_row, f"§6 题干行距应改为固定 20pt：{stem_row}"
    assert "LSYE-49" in stem_row, f"§6 题干行要注明 LSYE-49：{stem_row}"
    assert "2026-12-15" in stem_row, (
        f"§6 题干行要注明 2026-12-15 产品主人要求：{stem_row}"
    )
    assert "1.5 倍" in stem_row and "23.4pt" in stem_row, (
        f"§6 题干行要写明原实现为继承 1.5 倍 ≈ 23.4pt：{stem_row}"
    )
    assert "固定 24pt" not in stem_row, f"§6 题干行距不能再写成固定 24pt：{stem_row}"

    # 既有的 LSYE-48 口径（题干段前 8pt、由 3pt 改来）必须保留。
    assert "8pt / 0" in stem_row, f"§6 题干段前应保持 8pt：{stem_row}"
    assert "3pt" in stem_row and "LSYE-48" in stem_row, (
        f"§6 题干行要保留 LSYE-48 段前由 3pt 改 8pt 的记录：{stem_row}"
    )
