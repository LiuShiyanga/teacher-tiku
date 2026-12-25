"""Feature 006 的测试：学生卷与「参考答案与解析」独立答案文件。

TDD：本文件先于实现存在（`specs/006-answer-key/tasks.md` T001–T003）。
实现前全红是**预期状态**：`Paper.Question` 没有 `explanation`、`render_answer_key` 不存在、
Web 没有 `/answer-docx` 路由与「下载参考答案」入口、CLI 没有 `--answer-key-out`。
不要删测试或放宽既有断言。

结构断言只读 `.docx` 的 XML（AGENTS.md 渲染测试例外）；视觉与物理打印仍由产品主人验收。
"""

from __future__ import annotations

import hashlib
import html
import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from urllib.parse import unquote

import pytest

from teacher_tiku.assembly.editing import delete_question, replace_question
from teacher_tiku.assembly.paper import (
    build_paper,
    read_paper_json,
    write_paper_json,
)
from teacher_tiku.assembly.sample import assemble_sample_paper
from teacher_tiku.cli.main import build_parser, main as cli_main
from teacher_tiku.data.sample import load_sample_paper
from teacher_tiku.models.enums import PaperType
from teacher_tiku.models.paper import (
    SCHEMA_VERSION,
    AnswerArea,
    Paper,
    PaperMaterial,
    PaperSection,
)
from teacher_tiku.models.paper import Question as PaperQuestion
from teacher_tiku.render import docx as render_docx
from teacher_tiku.web import create_app
from tests.test_helpers import REPO_ROOT

render_paper = render_docx.render_paper


def render_answer_key(paper, out_path, layout=None):
    """先红阶段不让测试模块在 import 时挂掉：缺函数时按「功能未实现」失败。"""
    function = getattr(render_docx, "render_answer_key", None)
    assert function is not None, (
        "render_answer_key 尚未实现（独立答案文件渲染入口缺失）"
    )
    if layout is None:
        return function(paper, out_path)
    return function(paper, out_path, layout)


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
WPS = "{http://schemas.microsoft.com/office/word/2010/wordprocessingShape}"

ANSWER_TITLE = "参考答案与解析"
MIDTERM_FORM = {
    "grade_volume": "6-1",
    "exam": "midterm",
    "academic_year": "2026-2027",
    "units": "1,2,3,4",
    "seed": "42",
}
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


# ---------------------------------------------------------------- 通用小工具


@pytest.fixture
def out_dir(tmp_path: Path) -> Path:
    return tmp_path / "out"


def _midterm_paper(repo) -> Paper:
    return build_paper(
        repo,
        grade=6,
        volume=1,
        exam=PaperType.MIDTERM,
        units=[1, 2, 3, 4],
        academic_year="2025-2026",
        seed=42,
    )


def _read_parts(source: Path | bytes) -> dict[str, bytes]:
    if isinstance(source, Path):
        with zipfile.ZipFile(source) as archive:
            return {name: archive.read(name) for name in archive.namelist()}
    with zipfile.ZipFile(io.BytesIO(source)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _root_from_parts(parts: dict[str, bytes]) -> ET.Element:
    return ET.fromstring(parts["word/document.xml"])


def _root(source: Path | bytes) -> ET.Element:
    return _root_from_parts(_read_parts(source))


def _block_text(block: ET.Element) -> str:
    return "".join(node.text or "" for node in block.iter(f"{W}t")).strip()


def _paragraph_texts(root: ET.Element) -> list[str]:
    texts = []
    for paragraph in root.iter(f"{W}p"):
        text = _block_text(paragraph)
        if text:
            texts.append(text)
    return texts


def _body_paragraph_texts(root: ET.Element) -> list[str]:
    body = root.find(f"{W}body")
    assert body is not None
    texts = []
    for child in body:
        if child.tag == f"{W}p":
            text = _block_text(child)
            if text:
                texts.append(text)
    return texts


def _paragraph_by_text(root: ET.Element, text: str) -> ET.Element:
    for paragraph in root.iter(f"{W}p"):
        if _block_text(paragraph) == text:
            return paragraph
    raise AssertionError(f"文档里找不到段落：{text!r}")


def _expected_answer_texts(paper: Paper) -> list[str]:
    lines = [ANSWER_TITLE]
    for section in paper.sections:
        lines.append(f"{section.number}、{section.title}")
        for question in section.questions:
            lines.append(f"第 {question.number} 题　答案：{question.answer}")
            if question.explanation.strip():
                lines.append(f"解析：{question.explanation}")
    return lines


def _expected_answer_texts_from_payload(payload: dict) -> list[str]:
    lines = [ANSWER_TITLE]
    for section in payload["sections"]:
        lines.append(f"{section['number']}、{section['title']}")
        for question in section["questions"]:
            lines.append(f"第 {question['number']} 题　答案：{question['answer']}")
            if question["explanation"].strip():
                lines.append(f"解析：{question['explanation']}")
    return lines


def _website_client(data_copy: Path, out_dir: Path):
    app = create_app(data_dir=data_copy, out_dir=out_dir)
    app.config.update(TESTING=True)
    return app.test_client()


def _generate_midterm(client) -> str:
    response = client.post("/paper", data=MIDTERM_FORM)
    assert response.status_code in (302, 303), response.data[:500]
    return response.headers["Location"].rsplit("/", 1)[-1]


def _stored_payload(out_dir: Path, paper_id: str) -> dict:
    path = out_dir / "papers" / f"{paper_id}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _download_bytes(client, url: str) -> bytes:
    response = client.get(url)
    data = response.data
    response.close()
    assert response.status_code == 200
    return data


def _write_preview_json(
    out_dir: Path, paper: Paper, paper_id: str = "20261224-1200-abcd"
) -> str:
    directory = out_dir / "papers"
    directory.mkdir(parents=True, exist_ok=True)
    write_paper_json(paper, directory / f"{paper_id}.json")
    return paper_id


def _response_html(response) -> str:
    return html.unescape(response.get_data(as_text=True))


def _flat_payload_questions(payload: dict) -> list[dict]:
    return [
        question for section in payload["sections"] for question in section["questions"]
    ]


def _pinyin_pair_regions(html_text: str) -> list[str]:
    return re.findall(
        r'<div class="sheet-pinyin-pairs">.*?</div>', html_text, re.DOTALL
    )


def _paper_question_from_bank(repo, bank, number: int) -> PaperQuestion:
    spec = repo.question_types.get(bank.type_code)
    assert spec is not None
    return PaperQuestion(
        number=number,
        stem=bank.stem,
        answer=bank.answer,
        explanation=bank.explanation,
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


def _paper_from_bank(repo, bank_questions, *, title: str = "题型覆盖卷") -> Paper:
    materials: list[PaperMaterial] = []
    seen: set[str] = set()
    questions: list[PaperQuestion] = []
    for number, bank in enumerate(bank_questions, start=1):
        questions.append(_paper_question_from_bank(repo, bank, number))
        if bank.material_id and bank.material_id not in seen:
            material = repo.materials[bank.material_id]
            materials.append(
                PaperMaterial(id=material.id, title=material.title, body=material.body)
            )
            seen.add(bank.material_id)
    section = PaperSection(
        number="一",
        title="题型覆盖",
        materials=materials,
        questions=questions,
    )
    return Paper(
        title=title,
        grade="六年级上册",
        unit="第1–4单元",
        notice="",
        total_score=round(sum(question.score for question in questions), 2),
        seed=42,
        exam="midterm",
        academic_year="2025-2026",
        sections=[section],
    )


def _preview_types_paper() -> Paper:
    questions = [
        PaperQuestion(
            number=1,
            stem="看拼音，写词语。",
            answer="绿毯；渲染",
            explanation="看拼音写词语解析。",
            question_type="看拼音写词语",
            answer_area=AnswerArea.TIANZIGE,
            score=6,
            type_code="T2",
            answer_blanks=["绿毯", "渲染"],
            pinyin_hints=["lǜ tǎn", "xuàn rǎn"],
        ),
        PaperQuestion(
            number=2,
            stem="读拼音写语段。",
            answer="幽雅；花蕾",
            explanation="读拼音写语段解析。",
            question_type="读拼音写语段",
            answer_area=AnswerArea.TIANZIGE,
            score=6,
            type_code="T3",
            answer_blanks=["幽雅", "花蕾"],
            pinyin_hints=["yōu yǎ", "huā lěi"],
        ),
        PaperQuestion(
            number=3,
            stem="下列词语中，读音全部正确的一项是（　　）。",
            answer="B",
            explanation="选择题解析。",
            question_type="单项选择题",
            answer_area=AnswerArea.NONE,
            score=2,
            type_code="T4",
            options=["A.甲选项", "B.乙选项", "C.丙选项", "D.丁选项"],
        ),
        PaperQuestion(
            number=4,
            stem="请选出加点字的正确读音。",
            answer="A",
            explanation="无括号选择题解析。",
            question_type="选择正确读音",
            answer_area=AnswerArea.NONE,
            score=2,
            type_code="T5",
            options=["A.正确读音", "B.错误读音"],
        ),
        PaperQuestion(
            number=5,
            stem="选词填空：拘束　约束。我们一点也不觉得（　　）。",
            answer="拘束",
            explanation="选词填空解析。",
            question_type="词语/句子辨析（选词填空）",
            answer_area=AnswerArea.LINE,
            score=2,
            type_code="T6",
        ),
        PaperQuestion(
            number=6,
            stem="根据课文填空：移舟泊烟渚，　　　　。",
            answer="日暮客愁新",
            explanation="默写解析。",
            question_type="古诗文/名言默写",
            answer_area=AnswerArea.LINE,
            score=2,
            type_code="T7",
        ),
        PaperQuestion(
            number=7,
            stem="把下面的句子改为转述句。",
            answer="我被那淡淡的甜香吸引了。",
            explanation="句子练习解析。",
            question_type="句子练习",
            answer_area=AnswerArea.LINE,
            score=3,
            type_code="T8",
        ),
        PaperQuestion(
            number=8,
            stem="下面的句子有一处语病，请修改。",
            answer="修改后的句子更通顺。",
            explanation="修改病句解析。",
            question_type="修改病句",
            answer_area=AnswerArea.LINE,
            score=2,
            type_code="T9",
        ),
        PaperQuestion(
            number=9,
            stem="下面这段话中有两个错别字，请改正后依次写在括号里（　　）。",
            answer="驰；渲",
            explanation="字词纠错解析。",
            question_type="标点/字词纠错",
            answer_area=AnswerArea.LINE,
            score=2,
            type_code="T10",
            answer_blanks=["驰", "渲"],
        ),
        PaperQuestion(
            number=10,
            stem="请你用几句话劝他参加活动。",
            answer="小林，别放弃，我们一起坚持观察。",
            explanation="情境表达解析。",
            question_type="口语交际 / 情境表达",
            answer_area=AnswerArea.LINE,
            score=3,
            type_code="T11",
        ),
        PaperQuestion(
            number=11,
            stem="阅读材料一，完成练习。",
            answer="√；因为原文写出了时间。",
            explanation="非连续性文本解析。",
            question_type="非连续性文本阅读",
            answer_area=AnswerArea.LINE,
            score=6,
            type_code="T12",
            material_id="m-preview-001",
        ),
        PaperQuestion(
            number=12,
            stem="阅读材料一，回答问题。",
            answer="阅读小题答案甲。",
            explanation="课内阅读解析。",
            question_type="课内阅读",
            answer_area=AnswerArea.LINE,
            score=3,
            type_code="T13",
            material_id="m-preview-001",
        ),
        PaperQuestion(
            number=13,
            stem="阅读材料二，回答问题。",
            answer="阅读小题答案乙。",
            explanation="课外阅读解析。",
            question_type="课外阅读",
            answer_area=AnswerArea.LINE,
            score=4,
            type_code="T14",
            material_id="m-preview-002",
        ),
        PaperQuestion(
            number=14,
            stem="阅读材料二，说说你明白了什么。",
            answer="整本书阅读答案丙。",
            explanation="整本书阅读解析。",
            question_type="整本书阅读",
            answer_area=AnswerArea.LINE,
            score=6,
            type_code="T15",
            material_id="m-preview-002",
        ),
        PaperQuestion(
            number=15,
            stem="题目：记一次难忘的活动。要求：写清活动过程。",
            answer="参考思路：按活动前—活动中—活动后写。",
            explanation="习作解析。",
            question_type="习作",
            answer_area=AnswerArea.ESSAY_GRID,
            score=30,
            type_code="T16",
        ),
    ]
    section = PaperSection(
        number="一",
        title="预览题型",
        materials=[
            PaperMaterial(
                id="m-preview-001", title="材料一", body="材料一正文：时间是早上八点。"
            ),
            PaperMaterial(
                id="m-preview-002", title="材料二", body="材料二正文：读书要有计划。"
            ),
        ],
        questions=questions,
    )
    return Paper(
        title="预览题型测试卷",
        grade="六年级上册",
        unit="第1–4单元",
        notice="",
        total_score=round(sum(question.score for question in questions), 2),
        exam="",
        academic_year="",
        sections=[section],
    )


def _constructed_paper() -> Paper:
    questions = [
        PaperQuestion(
            number=1,
            stem="阅读材料一，完成练习。",
            answer="√；因为原文明确写出了时间。",
            explanation="判断题要在原文中找对应句子，再核对正误。",
            question_type="非连续性文本阅读",
            answer_area=AnswerArea.LINE,
            score=6,
            type_code="T12",
            material_id="m-test-001",
        ),
        PaperQuestion(
            number=2,
            stem="结合材料二，说说你明白了什么。",
            answer="示例：读书要有计划，并坚持每天阅读。",
            explanation="开放题答案合理即可，需结合材料谈做法。",
            question_type="整本书阅读",
            answer_area=AnswerArea.LINE,
            score=6,
            type_code="T15",
            material_id="m-test-002",
        ),
    ]
    section = PaperSection(
        number="二",
        title="阅读",
        materials=[
            PaperMaterial(
                id="m-test-001", title="材料一", body="材料一正文：时间是早上八点。"
            ),
            PaperMaterial(
                id="m-test-002", title="材料二", body="材料二正文：读书要有计划。"
            ),
        ],
        questions=questions,
    )
    return Paper(
        title="2025-2026学年第一学期六年级语文专项卷",
        grade="六年级上册",
        unit="第1–4单元",
        notice="",
        total_score=12,
        exam="midterm",
        academic_year="2025-2026",
        sections=[section],
    )


# ---------------------------------------------------------------- US2 数据流


def test_build_paper_carries_explanations_from_bank(repo):
    paper = _midterm_paper(repo)

    assert SCHEMA_VERSION == 1
    assert paper.schema_version == 1
    for question in paper.questions():
        assert question.source_id
        bank = repo.by_id(question.source_id).question
        assert question.answer == bank.answer
        assert question.explanation == bank.explanation
        assert question.explanation.strip(), f"第 {question.number} 题缺解析"


def test_replace_question_carries_explanation(repo):
    paper = _midterm_paper(repo)
    before = {question.source_id: question for question in paper.questions()}

    replaced = replace_question(repo, paper, 1)
    new_question = replaced.questions()[0]
    bank = repo.by_id(new_question.source_id).question
    assert new_question.explanation == bank.explanation
    assert new_question.explanation.strip()

    deleted = delete_question(replaced, 2)
    kept = {question.source_id: question for question in deleted.questions()}
    for source_id, question in kept.items():
        if source_id in before:
            assert question.explanation == before[source_id].explanation
    assert new_question.source_id in kept


def test_old_paper_json_without_explanation_still_loads(tmp_path: Path):
    payload = {
        "schema_version": 1,
        "title": "旧版试卷",
        "grade": "六年级上册",
        "unit": "第1单元",
        "notice": "",
        "total_score": 6,
        "sections": [
            {
                "number": "一",
                "title": "积累与运用",
                "instruction": "",
                "materials": [],
                "questions": [
                    {
                        "number": 1,
                        "stem": "看拼音写词语。",
                        "answer": "旧版答案",
                        "question_type": "看拼音写词语",
                        "answer_area": "none",
                        "score": 6,
                    }
                ],
            }
        ],
    }
    source = tmp_path / "old-paper.json"
    source.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    paper = read_paper_json(source)
    assert paper.schema_version == 1
    assert [question.explanation for question in paper.questions()] == [""]

    docx = render_answer_key(paper, tmp_path / "old-answer.docx")
    texts = _body_paragraph_texts(_root(docx))
    assert texts == [ANSWER_TITLE, "一、积累与运用", "第 1 题　答案：旧版答案"]


def test_sample_paper_without_explanations_loads_and_renders_answer_file_lines_only(
    tmp_path: Path,
):
    sample = load_sample_paper()
    paper = assemble_sample_paper(sample)

    assert all(question.explanation == "" for question in paper.questions())

    docx = render_answer_key(paper, tmp_path / "sample-answer.docx")
    texts = _body_paragraph_texts(_root(docx))

    assert texts == _expected_answer_texts(paper)
    assert not any(text.startswith("解析：") for text in texts)
    assert sum(1 for text in texts if text.startswith("第 ")) == paper.question_count


# ---------------------------------------------------------------- US1 两个独立产物


def test_student_paper_contains_no_answers_or_answer_key_title(repo, tmp_path: Path):
    paper = _midterm_paper(repo)
    docx = render_paper(paper, tmp_path / "student.docx")
    parts = _read_parts(docx)
    root = _root_from_parts(parts)

    assert len(list(root.iter(f"{W}sectPr"))) == 1, (
        "学生卷只能有一个分节，不得有答案分节"
    )
    texts = _body_paragraph_texts(root)
    joined = "\n".join(texts)
    assert paper.title in texts
    assert ANSWER_TITLE not in joined
    assert not any(text.startswith("第 ") and "答案：" in text for text in texts)
    assert "解析：" not in joined

    for question in paper.questions():
        assert f"第 {question.number} 题　答案：{question.answer}" not in joined
        if question.explanation.strip():
            assert question.explanation not in joined, (
                f"第 {question.number} 题解析混进了学生卷"
            )


def test_answer_file_has_title_entries_order_and_no_student_only_elements(
    repo, tmp_path: Path
):
    paper = _midterm_paper(repo)
    student_docx = render_paper(paper, tmp_path / "student.docx")
    answer_docx = render_answer_key(paper, tmp_path / "answer.docx")
    parts = _read_parts(answer_docx)
    root = _root_from_parts(parts)
    student_root = _root(student_docx)

    texts = _body_paragraph_texts(root)
    assert texts == _expected_answer_texts(paper)
    assert texts[0] == ANSWER_TITLE

    assert not list(root.iter(f"{W}tbl")), (
        "答案文件不得出现表格（得分框/身份栏/作文格/作答区）"
    )
    assert not list(root.iter(f"{W}drawing"))
    assert not list(root.iter(f"{WPS}txbx"))
    assert not any(name.startswith("word/header") for name in parts)
    assert len(list(root.iter(f"{W}sectPr"))) == 1

    # 标题与解析段落样式复用 Layout 既有参数。
    title_paragraph = _paragraph_by_text(root, ANSWER_TITLE)
    title_jc = title_paragraph.find(f"{W}pPr/{W}jc")
    assert title_jc is not None and title_jc.get(f"{W}val") == "center"
    title_run = title_paragraph.find(f"{W}r")
    assert title_run is not None
    assert title_run.find(f"{W}rPr/{W}b") is not None
    title_font = title_run.find(f"{W}rPr/{W}rFonts")
    assert title_font is not None and title_font.get(f"{W}eastAsia") == "宋体", (
        "答案文件标题复用 Layout.font_title，按卷式规格 §6 为宋体（LSYE-70）"
    )
    answer_paragraph = _paragraph_by_text(
        root, f"第 1 题　答案：{paper.questions()[0].answer}"
    )
    answer_run = answer_paragraph.find(f"{W}r")
    assert answer_run is not None
    answer_font = answer_run.find(f"{W}rPr/{W}rFonts")
    assert answer_font is not None and answer_font.get(f"{W}eastAsia") == "宋体", (
        "答案文件正文复用 Layout.font_body，按卷式规格 §6 为宋体（LSYE-70）"
    )
    answer_size = answer_run.find(f"{W}rPr/{W}sz")
    assert answer_size is not None and answer_size.get(f"{W}val") == "24"
    answer_spacing = answer_paragraph.find(f"{W}pPr/{W}spacing")
    assert answer_spacing is not None
    assert answer_spacing.get(f"{W}line") == "400"
    assert answer_spacing.get(f"{W}lineRule") == "exact"

    joined = "\n".join(texts)
    for student_only in (
        "密封线内不要答题",
        "班级：",
        "姓名：",
        "学号：",
        "得分",
        "阅卷人",
    ):
        assert student_only not in joined, f"答案文件不应出现 {student_only!r}"

    footer_parts = [
        data for name, data in parts.items() if name.startswith("word/footer")
    ]
    assert len(footer_parts) == 1
    footer_root = ET.fromstring(footer_parts[0])
    footer_text = "".join(node.text or "" for node in footer_root.iter(f"{W}t"))
    footer_fields = "".join(
        node.text or "" for node in footer_root.iter(f"{W}instrText")
    )
    assert "答案" in footer_text and "第" in footer_text and "页" in footer_text
    assert "PAGE" in footer_fields
    assert "NUMPAGES" not in footer_fields

    answer_sectpr = root.find(f"{W}body/{W}sectPr")
    student_sectpr = student_root.find(f"{W}body/{W}sectPr")
    assert answer_sectpr is not None and student_sectpr is not None
    assert (
        answer_sectpr.find(f"{W}pgSz").attrib == student_sectpr.find(f"{W}pgSz").attrib
    )
    assert (
        answer_sectpr.find(f"{W}pgMar").attrib
        == student_sectpr.find(f"{W}pgMar").attrib
    )
    answer_page_numbering = answer_sectpr.find(f"{W}pgNumType")
    assert answer_page_numbering is not None
    assert answer_page_numbering.get(f"{W}start") == "1"


def test_answer_file_covers_all_approved_question_types(repo, tmp_path: Path):
    type_codes = (
        "T2",
        "T3",
        "T4",
        "T5",
        "T7",
        "T8",
        "T9",
        "T10",
        "T11",
        "T13",
        "T14",
        "T16",
    )
    approved = [
        question
        for question in repo.questions()
        if question.review_status.value == "approved"
    ]
    selected = []
    for code in type_codes:
        candidates = [question for question in approved if question.type_code == code]
        assert candidates, f"approved 题库里没有 {code} 题"
        selected.append(candidates[0])

    t2 = next(question for question in selected if question.type_code == "T2")
    t3 = next(question for question in selected if question.type_code == "T3")
    assert len(t2.answer_blanks) >= 2, "T2 应覆盖多空题"
    assert len(t3.answer_blanks) >= 2, "T3 应覆盖多空题"
    for question in selected:
        for blank in question.answer_blanks:
            assert blank in question.answer

    paper = _paper_from_bank(repo, selected)
    docx = render_answer_key(paper, tmp_path / "types-answer.docx")
    texts = _body_paragraph_texts(_root(docx))

    assert texts == _expected_answer_texts(paper)
    for question in paper.questions():
        assert f"第 {question.number} 题　答案：{question.answer}" in texts
        assert f"解析：{question.explanation}" in texts


def test_answer_file_renders_constructed_t12_and_t15(tmp_path: Path):
    paper = _constructed_paper()
    docx = render_answer_key(paper, tmp_path / "constructed-answer.docx")
    texts = _body_paragraph_texts(_root(docx))

    assert texts == _expected_answer_texts(paper)
    assert "第 1 题　答案：√；因为原文明确写出了时间。" in texts
    assert "解析：判断题要在原文中找对应句子，再核对正误。" in texts
    assert "第 2 题　答案：示例：读书要有计划，并坚持每天阅读。" in texts
    assert "解析：开放题答案合理即可，需结合材料谈做法。" in texts


def test_answer_file_omits_empty_explanation_without_dropping_question(tmp_path: Path):
    section = PaperSection(
        number="一",
        title="积累与运用",
        questions=[
            PaperQuestion(
                number=1,
                stem="有解析的题。",
                answer="答案甲",
                explanation="这是解析甲。",
                question_type="句子练习",
                answer_area=AnswerArea.LINE,
                score=2,
                type_code="T8",
            ),
            PaperQuestion(
                number=2,
                stem="没有解析的题。",
                answer="答案乙",
                explanation="",
                question_type="句子练习",
                answer_area=AnswerArea.LINE,
                score=2,
                type_code="T8",
            ),
        ],
    )
    paper = Paper(
        title="解析为空测试卷",
        grade="六年级上册",
        unit="第1单元",
        total_score=4,
        exam="midterm",
        academic_year="2025-2026",
        sections=[section],
    )
    docx = render_answer_key(paper, tmp_path / "empty-explanation-answer.docx")
    texts = _body_paragraph_texts(_root(docx))

    assert texts == [
        ANSWER_TITLE,
        "一、积累与运用",
        "第 1 题　答案：答案甲",
        "解析：这是解析甲。",
        "第 2 题　答案：答案乙",
    ]
    assert not any(text == "解析：" for text in texts)


def test_answer_file_is_deterministic(repo, tmp_path: Path):
    paper = _midterm_paper(repo)
    first = render_answer_key(paper, tmp_path / "first-answer.docx")
    second = render_answer_key(paper, tmp_path / "second-answer.docx")
    assert (
        hashlib.sha256(first.read_bytes()).hexdigest()
        == hashlib.sha256(second.read_bytes()).hexdigest()
    )


# ---------------------------------------------------------------- US1 预览页显示答案


def test_preview_shows_answers_at_corresponding_positions(
    data_copy: Path, out_dir: Path
):
    client = _website_client(data_copy, out_dir)
    paper = _preview_types_paper()
    paper_id = _write_preview_json(out_dir, paper)

    response = client.get(f"/paper/{paper_id}")
    assert response.status_code == 200
    html_text = _response_html(response)

    assert "当前预览含答案；下载的空白试卷不含答案" in html_text
    assert 'class="preview-answer"' in html_text
    assert 'class="answer-tag"' in html_text
    assert 'class="option option-correct"' in html_text
    assert 'class="pinyin-pair"' in html_text

    # 选择题 T4：题干保留原空白括号，不再填入答案字母；正确选项仍高亮。
    assert "3. 下列词语中，读音全部正确的一项是（　　）。" in html_text
    assert "（ B ）" not in html_text
    assert "（ A ）" not in html_text
    assert (
        'class="option option-correct">B.乙选项'
        '<span class="option-answer">（正确答案）</span>'
    ) in html_text
    assert 'class="option option-correct">A.甲选项' not in html_text
    # 题下答案块保持不变。
    assert (
        '<p class="preview-answer"><span class="answer-tag">答案</span>'
        '<span class="answer-text">B</span></p>'
    ) in html_text
    # T5 题干没有空括号：保持原题干，但答案块与正确选项仍清楚标出。
    assert "4. 请选出加点字的正确读音。" in html_text
    assert (
        'class="option option-correct">A.正确读音'
        '<span class="option-answer">（正确答案）</span>'
    ) in html_text
    assert 'class="option option-correct">B.错误读音' not in html_text
    assert (
        '<p class="preview-answer"><span class="answer-tag">答案</span>'
        '<span class="answer-text">A</span></p>'
    ) in html_text

    # T2/T3：拼音提示与多空答案按顺序一一对应；拼音答案旁不再有「答案」标签。
    pinyin_regions = _pinyin_pair_regions(html_text)
    assert len(pinyin_regions) == 2
    for region in pinyin_regions:
        assert '<span class="answer-tag">答案</span>' not in region
        assert 'class="answer-tag"' not in region
        assert "拼音提示与答案：" in region
    first_pinyin, second_pinyin = pinyin_regions
    assert (
        first_pinyin.index("lǜ tǎn")
        < first_pinyin.index("绿毯")
        < first_pinyin.index("xuàn rǎn")
        < first_pinyin.index("渲染")
    )
    assert (
        second_pinyin.index("yōu yǎ")
        < second_pinyin.index("幽雅")
        < second_pinyin.index("huā lěi")
        < second_pinyin.index("花蕾")
    )
    # 其它题型的「答案」标签块保持原样（T6 一例）。
    assert (
        '<p class="preview-answer"><span class="answer-tag">答案</span>'
        '<span class="answer-text">拘束</span></p>'
    ) in html_text

    # T6/T7/T8/T9/T10/T11/T12/T13/T14/T15/T16：答案块按卷面顺序出现，不遗漏不重复。
    with_answer_blocks = [
        ("拘束", "T6"),
        ("日暮客愁新", "T7"),
        ("我被那淡淡的甜香吸引了。", "T8"),
        ("修改后的句子更通顺。", "T9"),
        ("驰；渲", "T10"),
        ("小林，别放弃，我们一起坚持观察。", "T11"),
        ("√；因为原文写出了时间。", "T12"),
        ("阅读小题答案甲。", "T13"),
        ("阅读小题答案乙。", "T14"),
        ("整本书阅读答案丙。", "T15"),
        ("参考思路：按活动前—活动中—活动后写。", "T16"),
    ]
    positions = []
    for answer, type_code in with_answer_blocks:
        marker = f'<span class="answer-text">{answer}</span>'
        assert marker in html_text, f"{type_code} 答案未显示在答案块：{answer}"
        positions.append(html_text.index(marker))
    assert positions == sorted(positions), "答案块必须按卷面题号顺序出现"

    # 安全与「GET 预览不生成 docx」约束。
    lowered = html_text.lower()
    for term in FORBIDDEN_TERMS:
        assert term.lower() not in lowered
    assert "http://" not in html_text and "https://" not in html_text
    assert "<iframe" not in html_text
    assert "/pdf" not in html_text
    assert 'http-equiv="refresh"' not in html_text
    assert "cdn." not in lowered and "unpkg.com" not in lowered
    assert str(REPO_ROOT) not in html_text
    assert "C:\\" not in html_text
    assert list((out_dir / "papers").glob("*.docx")) == []

    css = client.get("/static/app.css").get_data(as_text=True)
    for token in (
        ".preview-answer",
        ".answer-tag",
        ".option-correct",
        ".notice-answer",
    ):
        assert token in css


def test_preview_real_midterm_and_sample_show_answers_and_notice(
    data_copy: Path, out_dir: Path
):
    client = _website_client(data_copy, out_dir)
    paper_id = _generate_midterm(client)
    payload = _stored_payload(out_dir, paper_id)
    html_text = _response_html(client.get(f"/paper/{paper_id}"))
    assert "当前预览含答案；下载的空白试卷不含答案" in html_text

    blank_paren = re.compile(r"（[\s\u3000]*）")
    pinyin_regions = _pinyin_pair_regions(html_text)
    for region in pinyin_regions:
        assert '<span class="answer-tag">答案</span>' not in region
        assert 'class="answer-tag"' not in region
    for question in _flat_payload_questions(payload):
        answer = str(question["answer"]).strip()
        options = list(question["options"])
        if options and re.fullmatch(r"[A-Ha-h]", answer):
            letter = answer.upper()
            # 题干保留原空白括号，不填入答案字母。
            assert f"{question['number']}. {question['stem']}" in html_text
            if blank_paren.search(question["stem"]):
                filled_stem = blank_paren.sub(
                    f"（ {letter} ）", question["stem"], count=1
                )
                assert f"{question['number']}. {filled_stem}" not in html_text
            correct = next(
                (
                    option
                    for option in options
                    if option.strip()
                    .upper()
                    .startswith((f"{letter}.", f"{letter}、", f"{letter} "))
                ),
                None,
            )
            assert correct is not None
            assert (
                f'{correct}<span class="option-answer">（正确答案）</span>' in html_text
            )
        elif question["pinyin_hints"]:
            blanks = list(question["answer_blanks"]) or [
                word.strip() for word in answer.split("；") if word.strip()
            ]
            pairs = list(zip(question["pinyin_hints"], blanks, strict=False))
            assert any(
                all(
                    hint in region and blank_answer in region
                    for hint, blank_answer in pairs
                )
                for region in pinyin_regions
            )
            for hint, blank_answer in pairs:
                assert hint in html_text
                assert blank_answer in html_text
        else:
            assert answer in html_text

    sample_response = client.post("/sample-paper")
    assert sample_response.status_code in (302, 303)
    sample_id = sample_response.headers["Location"].rsplit("/", 1)[-1]
    sample_html = _response_html(client.get(f"/paper/{sample_id}"))
    assert "春天" in sample_html
    assert "当前预览含答案；下载的空白试卷不含答案" in sample_html
    for term in FORBIDDEN_TERMS:
        assert term.lower() not in sample_html.lower()


def test_preview_answers_sync_after_delete_and_replace_htmx(
    data_copy: Path, out_dir: Path
):
    client = _website_client(data_copy, out_dir)
    paper_id = _generate_midterm(client)
    before = _stored_payload(out_dir, paper_id)
    before_preview = _response_html(client.get(f"/paper/{paper_id}"))
    first = _flat_payload_questions(before)[0]
    assert first["answer_blanks"][0] in before_preview

    victim = next(
        question
        for question in _flat_payload_questions(before)
        if question["number"] == 25
    )
    deleted = client.post(
        f"/paper/{paper_id}/question/25/delete",
        headers={"HX-Request": "true"},
    )
    assert deleted.status_code == 200
    fragment = _response_html(deleted)
    assert 'id="preview-content"' in fragment
    assert "<!doctype" not in fragment.lower()
    after_delete = _stored_payload(out_dir, paper_id)
    new_25 = next(
        question
        for question in _flat_payload_questions(after_delete)
        if question["number"] == 25
    )
    assert f"25. {new_25['stem']}" in fragment
    assert new_25["answer"] in fragment
    assert victim["stem"] not in fragment
    assert "data-download-both" in fragment
    assert f'data-answer-url="/paper/{paper_id}/answer-docx"' in fragment

    old_first = _flat_payload_questions(after_delete)[0]
    replaced = client.post(
        f"/paper/{paper_id}/question/1/replace",
        headers={"HX-Request": "true"},
    )
    assert replaced.status_code == 200
    fragment_after_replace = _response_html(replaced)
    after_replace = _stored_payload(out_dir, paper_id)
    new_first = _flat_payload_questions(after_replace)[0]
    assert new_first["source_id"] != old_first["source_id"]
    old_answer = (
        old_first["answer_blanks"][0]
        if old_first["answer_blanks"]
        else old_first["answer"]
    )
    new_answer = (
        new_first["answer_blanks"][0]
        if new_first["answer_blanks"]
        else new_first["answer"]
    )
    assert f"1. {new_first['stem']}" in fragment_after_replace
    assert new_answer in fragment_after_replace
    if old_answer != new_answer:
        assert old_answer not in fragment_after_replace

    full_preview = _response_html(client.get(f"/paper/{paper_id}"))
    assert new_answer in full_preview
    assert "当前预览含答案；下载的空白试卷不含答案" in full_preview


def test_preview_htmx_replace_keeps_blank_paren_and_drops_pinyin_answer_tag(
    data_copy: Path, out_dir: Path
):
    client = _website_client(data_copy, out_dir)
    paper_id = _generate_midterm(client)
    blank_paren = re.compile(r"（[\s\u3000]*）")
    payload = _stored_payload(out_dir, paper_id)
    choice = next(
        question
        for question in _flat_payload_questions(payload)
        if question["options"]
        and blank_paren.search(question["stem"])
        and re.fullmatch(r"[A-Ha-h]", str(question["answer"]).strip())
    )

    replaced_choice = client.post(
        f"/paper/{paper_id}/question/{choice['number']}/replace",
        headers={"HX-Request": "true"},
    )
    assert replaced_choice.status_code == 200
    choice_fragment = _response_html(replaced_choice)
    after_choice = _stored_payload(out_dir, paper_id)
    new_choice = next(
        question
        for question in _flat_payload_questions(after_choice)
        if question["number"] == choice["number"]
    )
    assert f"{new_choice['number']}. {new_choice['stem']}" in choice_fragment
    choice_letter = str(new_choice["answer"]).strip().upper()
    if blank_paren.search(new_choice["stem"]):
        filled_stem = blank_paren.sub(
            f"（ {choice_letter} ）", new_choice["stem"], count=1
        )
        assert f"{new_choice['number']}. {filled_stem}" not in choice_fragment
    correct_option = next(
        option
        for option in new_choice["options"]
        if option.strip()
        .upper()
        .startswith((f"{choice_letter}.", f"{choice_letter}、", f"{choice_letter} "))
    )
    assert (
        f'{correct_option}<span class="option-answer">（正确答案）</span>'
        in choice_fragment
    )
    assert (
        '<p class="preview-answer"><span class="answer-tag">答案</span>'
        f'<span class="answer-text">{choice_letter}</span></p>'
    ) in choice_fragment

    pinyin_question = next(
        question
        for question in _flat_payload_questions(after_choice)
        if question["pinyin_hints"]
    )
    replaced_pinyin = client.post(
        f"/paper/{paper_id}/question/{pinyin_question['number']}/replace",
        headers={"HX-Request": "true"},
    )
    assert replaced_pinyin.status_code == 200
    pinyin_fragment = _response_html(replaced_pinyin)
    after_pinyin = _stored_payload(out_dir, paper_id)
    new_pinyin = next(
        question
        for question in _flat_payload_questions(after_pinyin)
        if question["number"] == pinyin_question["number"]
    )
    assert new_pinyin["pinyin_hints"]
    regions = _pinyin_pair_regions(pinyin_fragment)
    assert regions
    for region in regions:
        assert '<span class="answer-tag">答案</span>' not in region
        assert 'class="answer-tag"' not in region
        assert "拼音提示与答案：" in region
    blanks = list(new_pinyin["answer_blanks"]) or [
        word.strip() for word in str(new_pinyin["answer"]).split("；") if word.strip()
    ]
    pairs = list(zip(new_pinyin["pinyin_hints"], blanks, strict=False))
    assert any(
        all(hint in region and blank_answer in region for hint, blank_answer in pairs)
        for region in regions
    )
    for hint, blank_answer in pairs:
        assert hint in pinyin_fragment
        assert blank_answer in pinyin_fragment


# ---------------------------------------------------------------- US3 Web 入口


def test_web_blank_download_has_no_answers_and_one_click_entries(
    data_copy: Path, out_dir: Path
):
    client = _website_client(data_copy, out_dir)
    paper_id = _generate_midterm(client)
    payload = _stored_payload(out_dir, paper_id)
    first = _flat_payload_questions(payload)[0]

    preview = _response_html(client.get(f"/paper/{paper_id}"))
    assert "下载 Word 试卷" in preview
    assert "当前预览含答案；下载的空白试卷不含答案" in preview
    assert first["answer_blanks"][0] in preview
    assert "单独下载空白试卷" in preview
    assert "单独下载参考答案" in preview
    assert "data-download-both" in preview
    assert f'data-blank-url="/paper/{paper_id}/docx"' in preview
    assert f'data-answer-url="/paper/{paper_id}/answer-docx"' in preview
    assert f'href="/paper/{paper_id}/docx"' in preview
    assert f'href="/paper/{paper_id}/answer-docx"' in preview
    assert "/static/download-both.js" in preview
    assert "<iframe" not in preview
    assert f"/paper/{paper_id}/pdf" not in preview

    script = client.get("/static/download-both.js")
    assert script.status_code == 200
    js = script.get_data(as_text=True)
    assert "data-download-both" in js
    assert "data-blank-url" in js
    assert "data-answer-url" in js
    assert "createElement" in js
    assert ".click()" in js
    assert "http://" not in js and "https://" not in js

    history = _response_html(client.get("/papers"))
    assert f'data-blank-url="/paper/{paper_id}/docx"' in history
    assert f'data-answer-url="/paper/{paper_id}/answer-docx"' in history
    assert "单独下载空白试卷" in history
    assert "单独下载参考答案" in history
    assert f'href="/paper/{paper_id}/answer-docx"' in history
    assert "/static/download-both.js" in history

    for page in (
        preview,
        history,
        client.get("/").get_data(as_text=True),
    ):
        assert str(REPO_ROOT) not in page
        assert "C:\\" not in page

    student = _download_bytes(client, f"/paper/{paper_id}/docx")
    student_root = _root(student)
    student_texts = _body_paragraph_texts(student_root)
    joined = "\n".join(student_texts)
    assert ANSWER_TITLE not in joined
    assert "解析：" not in joined
    assert not any("答案：" in text for text in student_texts)
    assert first["explanation"] not in joined

    sample = client.post("/sample-paper")
    assert sample.status_code in (302, 303)
    sample_id = sample.headers["Location"].rsplit("/", 1)[-1]
    sample_preview = _response_html(client.get(f"/paper/{sample_id}"))
    for term in FORBIDDEN_TERMS:
        assert term.lower() not in sample_preview.lower()
    assert "春天" in sample_preview
    assert "当前预览含答案；下载的空白试卷不含答案" in sample_preview


def test_web_answer_download_matches_paper_json_and_filename(
    data_copy: Path, out_dir: Path
):
    client = _website_client(data_copy, out_dir)
    paper_id = _generate_midterm(client)
    payload = _stored_payload(out_dir, paper_id)
    papers_dir = out_dir / "papers"
    assert (papers_dir / f"{paper_id}.docx").is_file()
    assert (papers_dir / f"{paper_id}-answer.docx").is_file()

    blank_response = client.get(f"/paper/{paper_id}/docx")
    assert blank_response.status_code == 200
    blank_disposition = blank_response.headers["Content-Disposition"]
    blank_match = re.search(r"filename\*=UTF-8''([^;]+)", blank_disposition)
    assert blank_match, blank_disposition
    assert unquote(blank_match.group(1)) == f"{payload['title']}-空白试卷.docx"
    assert f"paper-{paper_id}.docx" in blank_disposition
    blank_response.close()

    response = client.get(f"/paper/{paper_id}/answer-docx")
    assert response.status_code == 200
    assert "wordprocessingml" in response.headers["Content-Type"]
    disposition = response.headers["Content-Disposition"]
    assert disposition.startswith("attachment")
    match = re.search(r"filename\*=UTF-8''([^;]+)", disposition)
    assert match, disposition
    filename = unquote(match.group(1))
    assert filename == f"{payload['title']}-参考答案与解析.docx"
    assert "参考答案" in filename
    assert f"paper-{paper_id}-answer.docx" in disposition

    texts = _body_paragraph_texts(_root(response.data))
    assert texts == _expected_answer_texts_from_payload(payload)
    assert texts[0] == ANSWER_TITLE
    assert response.data != (papers_dir / f"{paper_id}.docx").read_bytes()
    response.close()

    missing = client.get("/paper/does-not-exist/answer-docx")
    assert missing.status_code == 404
    assert "找不到这份试卷" in missing.get_data(as_text=True)


def test_web_edits_refresh_both_files_without_cross_cache(
    data_copy: Path, out_dir: Path
):
    client = _website_client(data_copy, out_dir)
    paper_id = _generate_midterm(client)
    papers_dir = out_dir / "papers"
    original_student = _download_bytes(client, f"/paper/{paper_id}/docx")
    original_answer = _download_bytes(client, f"/paper/{paper_id}/answer-docx")

    deleted = client.post(f"/paper/{paper_id}/question/2/delete")
    assert deleted.status_code == 303
    assert not (papers_dir / f"{paper_id}.docx").exists()
    assert not (papers_dir / f"{paper_id}-answer.docx").exists()
    after_delete = _stored_payload(out_dir, paper_id)
    assert len(_flat_payload_questions(after_delete)) == 25
    assert [q["number"] for q in _flat_payload_questions(after_delete)] == list(
        range(1, 26)
    )

    student_after_delete = _download_bytes(client, f"/paper/{paper_id}/docx")
    answer_after_delete = _download_bytes(client, f"/paper/{paper_id}/answer-docx")
    assert student_after_delete != original_student
    assert answer_after_delete != original_answer
    assert student_after_delete != answer_after_delete
    student_texts = _body_paragraph_texts(_root(student_after_delete))
    assert ANSWER_TITLE not in "\n".join(student_texts)
    assert not any("答案：" in text for text in student_texts)
    assert _body_paragraph_texts(_root(answer_after_delete)) == (
        _expected_answer_texts_from_payload(after_delete)
    )

    replaced = client.post(f"/paper/{paper_id}/question/1/replace")
    assert replaced.status_code == 303
    assert not (papers_dir / f"{paper_id}.docx").exists()
    assert not (papers_dir / f"{paper_id}-answer.docx").exists()
    after_replace = _stored_payload(out_dir, paper_id)
    new_question = _flat_payload_questions(after_replace)[0]
    old_question = _flat_payload_questions(after_delete)[0]
    assert new_question["source_id"] != old_question["source_id"]
    assert new_question["explanation"].strip()

    student_after_replace = _download_bytes(client, f"/paper/{paper_id}/docx")
    answer_after_replace = _download_bytes(client, f"/paper/{paper_id}/answer-docx")
    assert student_after_replace != answer_after_replace
    assert answer_after_replace != answer_after_delete
    student_texts = _body_paragraph_texts(_root(student_after_replace))
    student_joined = "\n".join(student_texts)
    assert ANSWER_TITLE not in student_joined
    assert f"第 1 题　答案：{new_question['answer']}" not in student_joined
    assert new_question["explanation"] not in student_joined
    answer_texts = _body_paragraph_texts(_root(answer_after_replace))
    assert answer_texts == _expected_answer_texts_from_payload(after_replace)
    assert f"第 1 题　答案：{new_question['answer']}" in answer_texts
    assert f"解析：{new_question['explanation']}" in answer_texts
    assert old_question["answer"] not in "\n".join(answer_texts)


# ---------------------------------------------------------------- US3 CLI 入口


def test_cli_render_paper_default_student_only_and_answer_key_out_both(
    tmp_path: Path, capsys
):
    parser = build_parser()
    with pytest.raises(SystemExit) as exc_info:
        parser.parse_args(["render-paper", "--help"])
    assert exc_info.value.code == 0
    help_text = capsys.readouterr().out
    assert "--answer-key-out" in help_text

    paper = _constructed_paper()
    source = write_paper_json(paper, tmp_path / "paper.json")

    student_path = tmp_path / "student.docx"
    assert (
        cli_main(["render-paper", "--in", str(source), "--out", str(student_path)]) == 0
    )
    student_texts = _body_paragraph_texts(_root(student_path))
    assert ANSWER_TITLE not in "\n".join(student_texts)
    assert not any("答案：" in text for text in student_texts)
    assert not any("解析：" in text for text in student_texts)
    assert list(tmp_path.glob("*.docx")) == [student_path]

    answer_path = tmp_path / "answer.docx"
    assert (
        cli_main(
            [
                "render-paper",
                "--in",
                str(source),
                "--out",
                str(student_path),
                "--answer-key-out",
                str(answer_path),
            ]
        )
        == 0
    )
    assert answer_path.is_file()
    student_texts = _body_paragraph_texts(_root(student_path))
    assert ANSWER_TITLE not in "\n".join(student_texts)
    answer_texts = _body_paragraph_texts(_root(answer_path))
    assert answer_texts == _expected_answer_texts(paper)
