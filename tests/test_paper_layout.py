"""Feature 004 的测试：阅读材料进卷面、作文格、卷头得分框。

TDD：本文件先于实现存在（`specs/004-paper-layout/tasks.md` T001 / T002）。
实现前全红是**预期状态**：`PaperSection` 没有 `materials`、渲染器不印材料/作文格/得分框。
先让它们红，再由实现转绿——不要删测试或放宽断言。

结构断言只读 `.docx` 的 XML（AGENTS.md 渲染测试例外）；视觉与打印仍由产品主人人工验收。
"""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

import pytest
from pydantic import ValidationError

from teacher_tiku.assembly.paper import build_paper
from teacher_tiku.data.repository import load_repository
from teacher_tiku.models.enums import PaperType
from teacher_tiku.models.paper import (
    AnswerArea,
    Paper,
    PaperMaterial,
    PaperSection,
    Question,
)
from teacher_tiku.render.docx import render_paper
from tests.test_helpers import mutate

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

READING_BODY = (
    "五位壮士屹立在狼牙山顶峰，眺望着群众和部队主力远去的方向。他们回头望望还在向上爬的敌人，"
    "脸上露出了胜利的喜悦。"
)
SECOND_BODY = (
    "这次，我看到了草原。那里的天比别处的更可爱，空气是那么清鲜，天空是那么明朗，"
    "使我总想高歌一曲，表示我满心的愉快。"
)

# LSYE-29 追加的 4 道阅读/习作题；LSYE-34 会把它们从 draft 回写成 approved。
READING_ESSAY_IDS = ("g6v1u1-036", "g6v1u2-036", "g6v1u2-037", "g6v1u3-036")


def _question(
    number: int,
    *,
    stem: str,
    answer: str = "参考答案",
    question_type: str = "课内阅读",
    answer_area: AnswerArea = AnswerArea.LINE,
    score: float = 12,
    material_id: str | None = None,
) -> Question:
    return Question(
        number=number,
        stem=stem,
        answer=answer,
        question_type=question_type,
        answer_area=answer_area,
        score=score,
        material_id=material_id,
    )


def _material(material_id: str, title: str, body: str) -> PaperMaterial:
    return PaperMaterial(id=material_id, title=title, body=body)


def _paper(sections: list[PaperSection], *, exam: str = "midterm") -> Paper:
    return Paper(
        title="2025-2026学年第一学期六年级语文期中试卷",
        grade="六年级上册",
        unit="第1–4单元",
        notice="",
        total_score=round(
            sum(question.score for section in sections for question in section.questions), 2
        ),
        exam=exam,
        academic_year="2025-2026",
        sections=sections,
    )


def _reading_paper() -> Paper:
    return _paper(
        [
            PaperSection(
                number="二",
                title="阅读",
                materials=[
                    _material("m-g6v1u2-001", "狼牙山五壮士（节选）", READING_BODY),
                ],
                questions=[
                    _question(6, stem="阅读《狼牙山五壮士》，完成（1）—（4）。", material_id="m-g6v1u2-001"),
                    _question(7, stem="再读节选，完成（1）—（4）。", material_id="m-g6v1u2-001"),
                ],
            )
        ]
    )


def _essay_paper() -> Paper:
    return _paper(
        [
            PaperSection(
                number="三",
                title="表达",
                questions=[
                    _question(
                        17,
                        stem="请以《多彩的活动》为题，写一篇不少于450字的习作。",
                        question_type="习作",
                        answer_area=AnswerArea.ESSAY_GRID,
                        score=30,
                    )
                ],
            )
        ]
    )


def _docx_root(path: Path):
    import xml.etree.ElementTree as ET

    with zipfile.ZipFile(path) as archive:
        return ET.fromstring(archive.read("word/document.xml"))


def _paragraph_texts(root) -> list[str]:
    texts: list[str] = []
    for paragraph in root.iter(f"{W}p"):
        text = "".join(node.text or "" for node in paragraph.iter(f"{W}t"))
        if text.strip():
            texts.append(text.strip())
    return texts


def _paragraph_by_text(root, text: str):
    for paragraph in root.iter(f"{W}p"):
        joined = "".join(node.text or "" for node in paragraph.iter(f"{W}t")).strip()
        if joined == text:
            return paragraph
    raise AssertionError(f"卷面里找不到段落：{text!r}")


def _body_blocks(root) -> list:
    body = root.find(f"{W}body")
    return list(body) if body is not None else []


def _tables_with_shape(root, *, rows: int, cols: int) -> list:
    hits = []
    for table in root.iter(f"{W}tbl"):
        table_rows = table.findall(f"{W}tr")
        if len(table_rows) != rows:
            continue
        if all(len(row.findall(f"{W}tc")) == cols for row in table_rows):
            hits.append(table)
    return hits


# ---------------------------------------------------------------- US1 材料


def test_render_emits_material_body_once(tmp_path: Path) -> None:
    """同一材料下两道小题：正文只出现一次，且排在第一道小题之前。"""
    docx = render_paper(_reading_paper(), tmp_path / "reading.docx")
    root = _docx_root(docx)
    texts = _paragraph_texts(root)

    assert sum(text.count(READING_BODY) for text in texts) == 1, (
        f"材料正文应只出现一次，实测：{[t for t in texts if READING_BODY in t]}"
    )

    blocks = _body_blocks(root)
    material_index = next(
        index
        for index, block in enumerate(blocks)
        if block.tag == f"{W}p"
        and "".join(node.text or "" for node in block.iter(f"{W}t")).strip() == READING_BODY
    )
    first_question_index = next(
        index
        for index, block in enumerate(blocks)
        if block.tag == f"{W}p" and "6. 阅读《狼牙山五壮士》" in "".join(
            node.text or "" for node in block.iter(f"{W}t")
        )
    )
    assert material_index < first_question_index, "材料正文必须排在第一道小题之前"


def test_material_paragraphs_follow_spec_and_keep_with_question(tmp_path: Path) -> None:
    """§6 阅读材料正文：宋体 12pt、两端对齐、首行缩进 2 字符、固定 22pt；与第一题不分离。"""
    docx = render_paper(_reading_paper(), tmp_path / "reading.docx")
    root = _docx_root(docx)

    title = _paragraph_by_text(root, "狼牙山五壮士（节选）")
    title_run = title.find(f"{W}r")
    assert title_run is not None
    assert title_run.find(f"{W}rPr/{W}b") is not None, "材料标题要加粗"

    body = _paragraph_by_text(root, READING_BODY)
    p_pr = body.find(f"{W}pPr")
    assert p_pr is not None

    keep_next = p_pr.find(f"{W}keepNext")
    assert keep_next is not None, "材料正文要 keepNext，不能和第一道小题分页"

    indent = p_pr.find(f"{W}ind")
    assert indent is not None
    # 2 字符 = 2 × 12pt = 24pt = 480 twips
    assert abs(int(indent.get(f"{W}firstLine", "0")) - 480) <= 2, (
        f"材料正文首行缩进应为 2 字符（480 twips），实测 {indent.get(f'{W}firstLine')}"
    )

    spacing = p_pr.find(f"{W}spacing")
    assert spacing is not None
    assert spacing.get(f"{W}line") == "440", "§6 材料正文行距固定 22pt（440 twips）"
    assert spacing.get(f"{W}lineRule") == "exact", "行距必须是固定值，不是倍数"

    justification = p_pr.find(f"{W}jc")
    assert justification is not None
    assert justification.get(f"{W}val") == "both", "材料正文两端对齐（§6）"

    body_run = body.find(f"{W}r")
    assert body_run is not None
    fonts = body_run.find(f"{W}rPr/{W}rFonts")
    assert fonts is not None
    assert fonts.get(f"{W}eastAsia") == "宋体", "材料正文中文用宋体（§6），且必须写 eastAsia"
    size = body_run.find(f"{W}rPr/{W}sz")
    assert size is not None
    assert size.get(f"{W}val") == "24", "材料正文 12pt（w:sz=24）"


def test_material_without_title_still_renders_body(tmp_path: Path) -> None:
    paper = _paper(
        [
            PaperSection(
                number="二",
                title="阅读",
                materials=[_material("m-no-title", "", SECOND_BODY)],
                questions=[_question(6, stem="阅读短文，完成练习。", material_id="m-no-title")],
            )
        ]
    )
    root = _docx_root(render_paper(paper, tmp_path / "no-title.docx"))
    assert SECOND_BODY in "\n".join(_paragraph_texts(root))


def test_section_rejects_dangling_material_id() -> None:
    with pytest.raises(ValidationError):
        PaperSection(
            number="二",
            title="阅读",
            materials=[],
            questions=[_question(6, stem="6. 阅读短文。", material_id="m-not-there")],
        )


def test_build_paper_fills_materials_from_bank(data_copy: Path) -> None:
    """组卷从题库取材料正文：同一份数据只填一份，题目只带 material_id。"""
    _approve_reading_and_essay(data_copy)
    repo = load_repository(data_copy)

    paper = build_paper(
        repo,
        grade=6,
        volume=1,
        exam=PaperType.MIDTERM,
        units=[1, 2, 3, 4],
        academic_year="2025-2026",
    )
    reading = next(section for section in paper.sections if section.title == "阅读")

    assert {question.material_id for question in reading.questions} == {
        "m-g6v1u1-001",
        "m-g6v1u2-001",
        "m-g6v1u3-001",
    }
    assert {material.id for material in reading.materials} == {
        question.material_id for question in reading.questions
    }
    for material in reading.materials:
        source = repo.materials[material.id]
        assert material.body == source.body, f"{material.id} 的正文字节级一致"
        assert material.title == source.title

    # 作文题没有材料。
    expression = next(section for section in paper.sections if section.title == "表达")
    assert expression.materials == []
    assert all(question.material_id is None for question in expression.questions)


def test_paper_json_roundtrip_keeps_materials(data_copy: Path, tmp_path: Path) -> None:
    from teacher_tiku.assembly.paper import read_paper_json, write_paper_json

    _approve_reading_and_essay(data_copy)
    paper = build_paper(
        load_repository(data_copy),
        grade=6,
        volume=1,
        exam=PaperType.MIDTERM,
        units=[1, 2, 3, 4],
        academic_year="2025-2026",
    )
    target = write_paper_json(paper, tmp_path / "paper.json")
    assert read_paper_json(target) == paper


# ---------------------------------------------------------------- US2 作文格


def test_essay_grid_is_20_by_23_with_cant_split(tmp_path: Path) -> None:
    docx = render_paper(_essay_paper(), tmp_path / "essay.docx")
    root = _docx_root(docx)

    grids = _tables_with_shape(root, rows=23, cols=20)
    assert len(grids) == 1, f"应有一张 23 行 × 20 列的作文格，实测 {len(grids)} 张"
    grid = grids[0]

    for row_index, row in enumerate(grid.findall(f"{W}tr")):
        assert row.find(f"{W}trPr/{W}cantSplit") is not None, f"第 {row_index + 1} 行缺 cantSplit"
        height = row.find(f"{W}trPr/{W}trHeight")
        assert height is not None, "作文格每行都要有最小行高"
        assert height.get(f"{W}hRule") == "atLeast", "作文格行高用 atLeast，防 Word 裁边"
        assert abs(int(height.get(f"{W}val", "0")) - 454) <= 2, "§7.5 单格 0.8cm = 454 twips"
        for cell in row.findall(f"{W}tc"):
            width = cell.find(f"{W}tcPr/{W}tcW")
            assert width is not None
            assert abs(int(width.get(f"{W}w", "0")) - 454) <= 2, "§7.5 单格宽 0.8cm"

    borders = grid.find(f"{W}tblPr/{W}tblBorders")
    assert borders is not None, "作文格要画全边框"
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        element = borders.find(f"{W}{side}")
        assert element is not None, f"作文格缺 {side} 边框"
        assert element.get(f"{W}val") == "single", f"{side} 应为实线"
        assert element.get(f"{W}sz") == "4", f"{side} 应为 0.5pt（w:sz=4）"

    assert b"tl2br" not in zipfile.ZipFile(docx).read("word/document.xml"), (
        "作文格是单格，格内不得有对角线/十字"
    )


def test_essay_grid_never_splits_across_pages(tmp_path: Path) -> None:
    """整块不被分页切断：除最后一行外，每行单元格段落都 keepNext，形成一条锁链。"""
    root = _docx_root(render_paper(_essay_paper(), tmp_path / "essay.docx"))
    grid = _tables_with_shape(root, rows=23, cols=20)[0]
    rows = grid.findall(f"{W}tr")

    for row in rows[:-1]:
        for cell in row.findall(f"{W}tc"):
            for paragraph in cell.findall(f"{W}p"):
                assert paragraph.find(f"{W}pPr/{W}keepNext") is not None, (
                    "作文格行与行之间要 keepNext，否则整块会被翻页切开"
                )
    assert all(row.find(f"{W}trPr/{W}cantSplit") is not None for row in rows)


def test_essay_prompt_is_kept_with_grid(tmp_path: Path) -> None:
    """题干、题目留白两行、作文格首行必须同页：靠 keepNext 锁在一起。"""
    root = _docx_root(render_paper(_essay_paper(), tmp_path / "essay.docx"))

    prompt = _paragraph_by_text(root, "17. 请以《多彩的活动》为题，写一篇不少于450字的习作。")
    assert prompt.find(f"{W}pPr/{W}keepNext") is not None, "题干要 keepNext 连到题目留白/作文格"

    blocks = _body_blocks(root)
    prompt_index = blocks.index(prompt)
    grid_index = blocks.index(_tables_with_shape(root, rows=23, cols=20)[0])
    blanks = [
        block
        for block in blocks[prompt_index + 1 : grid_index]
        if block.tag == f"{W}p"
    ]
    assert len(blanks) == 2, "§7.5 作文格上方留 2 行写题目"
    for blank in blanks:
        assert blank.find(f"{W}pPr/{W}keepNext") is not None, "题目留白行也要 keepNext"
        spacing = blank.find(f"{W}pPr/{W}spacing")
        assert spacing is not None
        assert spacing.get(f"{W}line") == "480", "留 2 行 = 48pt，每行 24pt（480 twips）"


# ---------------------------------------------------------------- US3 得分框


def test_score_box_lists_sections(tmp_path: Path) -> None:
    paper = _paper(
        [
            PaperSection(
                number="一",
                title="积累与运用",
                questions=[_question(1, stem="看拼音，写词语。", answer_area=AnswerArea.TIANZIGE)],
            ),
            PaperSection(
                number="二",
                title="阅读",
                questions=[_question(2, stem="阅读短文。")],
            ),
            PaperSection(
                number="三",
                title="表达",
                questions=[_question(3, stem="写习作。", question_type="习作")],
            ),
        ]
    )
    root = _docx_root(render_paper(paper, tmp_path / "score-box.docx"))

    box = next(
        table
        for table in _tables_with_shape(root, rows=3, cols=5)
        if "阅卷人" in "".join(node.text or "" for node in table.iter(f"{W}t"))
    )
    text = "".join(node.text or "" for node in box.iter(f"{W}t"))
    for expected in ("题号", "得分", "阅卷人", "一", "二", "三", "总分"):
        assert expected in text, f"得分框缺「{expected}」：{text}"


def test_sample_paper_has_no_score_box(tmp_path: Path) -> None:
    """样例卷（exam 为空）不是期中/期末，不排得分框。"""
    paper = _paper(
        [PaperSection(number="一", title="积累与运用", questions=[_question(1, stem="题目。")])],
        exam="",
    )
    root = _docx_root(render_paper(paper, tmp_path / "plain.docx"))
    assert not _tables_with_shape(root, rows=3, cols=2), "样例卷不该有得分框"


# ---------------------------------------------------------------- 确定性


def test_two_renders_have_identical_sha256(tmp_path: Path) -> None:
    """同一份 `Paper` 两次渲染必须逐字节一致（spec 硬约束）。"""
    paper = _reading_paper()
    first = render_paper(paper, tmp_path / "run-1.docx")
    second = render_paper(paper, tmp_path / "run-2.docx")

    digests = {
        path: hashlib.sha256(path.read_bytes()).hexdigest() for path in (first, second)
    }
    assert digests[first] == digests[second], f"两次渲染字节不同：{digests}"


# ---------------------------------------------------------------- helpers


def _approve_reading_and_essay(data_root: Path) -> None:
    """临时 data 副本里把 4 道阅读/习作题放行；仓库里的 data/ 不动。

    LSYE-34 合并后这些题在 `main` 上本来就是 approved，这里只在还是 draft 时改写。
    """
    for unit_file in sorted((data_root / "questions" / "grade-6-vol-1").glob("unit-*.yaml")):
        text = unit_file.read_text(encoding="utf-8")
        for question_id in READING_ESSAY_IDS:
            marker = f"  - id: {question_id}"
            if marker not in text:
                continue
            start = text.index(marker)
            end = text.find("  - id: ", start + 1)
            block = text[start:end] if end > 0 else text[start:]
            if "review_status: draft" in block:
                mutate(
                    unit_file,
                    block,
                    block.replace("review_status: draft", "review_status: approved", 1),
                )
