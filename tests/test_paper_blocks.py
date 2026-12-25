"""LSYE-75：§3.1 独立大题/指导语层（部分 → 大题 → 小题 三层编号）。

覆盖：
- 四份配比的 `blocks` 数据（每个配比项对应一个大题、指导语符合 §3.1 约束）；
- `build_paper` 产出大题结构（中文序号、指导语、分值、所属小题号），题量/题号/满分不变；
- 空白卷按 §3.1/§6 渲染大题标题：宋体 14pt 加粗左对齐、固定行距 24pt、段前 6pt 段后 3pt；
- 答案文件仍保持 `{section.number}、{title}` 与逐题答案/解析，不掺入卷面大题标题；
- 旧 Paper JSON（无 blocks）保持可读并走原渲染路径；
- 改卷（删题/换题）保留并同步大题结构。

结构断言只读 `.docx` 的 XML（AGENTS.md 渲染测试例外）；物理打印仍属人工验收。
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest
from pydantic import ValidationError

from teacher_tiku.assembly.editing import delete_question, replace_question
from teacher_tiku.assembly.paper import build_paper, read_paper_json
from teacher_tiku.data.repository import load_repository
from teacher_tiku.models.enums import PaperType
from teacher_tiku.models.paper import AnswerArea, Paper, PaperSection, Question
from teacher_tiku.models.paper_profile import PaperProfileTable
from teacher_tiku.render.docx import render_answer_key, render_paper
from tests.test_helpers import DATA_SRC

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

EXPECTED_FINAL_BLOCKS: list[tuple[str, str, float, list[int]]] = [
    ("一", "我会正确、工整地抄写句子。", 3, [1]),
    ("二", "我会看拼音，写词语。", 6, [2]),
    ("三", "我会认真读题，选择正确的答案。", 10, [3, 4, 5, 6, 7]),
    ("四", "我会根据积累，填写古诗文名句。", 6, [8, 9, 10]),
    ("五", "我会根据语境，选择合适的词语。", 2, [11]),
    ("六", "我会按要求完成句子练习。", 3, [12]),
    ("七", "我会阅读材料，完成下面各题。", 6, [13]),
    ("八", "我会阅读课文片段，回答问题。", 12, [14, 15, 16, 17]),
    ("九", "我会阅读短文，回答问题。", 16, [18, 19, 20, 21]),
    ("十", "我会根据整本书的内容，回答问题。", 6, [22]),
    ("十一", "我会根据要求，完成习作。", 30, [23]),
]


@pytest.fixture(scope="module")
def final_paper() -> Paper:
    repo = load_repository(DATA_SRC)
    return build_paper(
        repo,
        grade=6,
        volume=1,
        exam=PaperType.FINAL,
        academic_year="2026-2027",
        seed=42,
    )


def _parts(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _document_root(path: Path):
    return ET.fromstring(_parts(path)["word/document.xml"])


def _paragraph_text(paragraph) -> str:
    return "".join(node.text or "" for node in paragraph.iter(f"{W}t")).strip()


def _paragraph_texts(root) -> list[str]:
    return [
        text
        for paragraph in root.iter(f"{W}p")
        if (text := _paragraph_text(paragraph))
    ]


def _paragraph_by_text(root, text: str):
    for paragraph in root.iter(f"{W}p"):
        if _paragraph_text(paragraph) == text:
            return paragraph
    texts = _paragraph_texts(root)
    raise AssertionError(f"卷面里找不到段落：{text!r}；前 20 段：{texts[:20]}")


def _spacing(paragraph) -> dict[str, str]:
    spacing = paragraph.find(f"{W}pPr/{W}spacing")
    if spacing is None:
        return {}
    return {key.split("}")[-1]: value for key, value in spacing.attrib.items()}


def _run_props(paragraph) -> tuple[dict[str, str], str | None]:
    run = paragraph.find(f"{W}r")
    assert run is not None, f"段落没有 run：{_paragraph_text(paragraph)!r}"
    r_pr = run.find(f"{W}rPr")
    assert r_pr is not None, f"run 没有 rPr：{_paragraph_text(paragraph)!r}"
    fonts = r_pr.find(f"{W}rFonts")
    assert fonts is not None, f"run 没有 rFonts：{_paragraph_text(paragraph)!r}"
    font_attrs = {key.split("}")[-1]: value for key, value in fonts.attrib.items()}
    size = r_pr.find(f"{W}sz")
    size_val = size.get(f"{W}val") if size is not None else None
    return font_attrs, size_val


def test_real_profiles_declare_blocks_covering_every_item() -> None:
    """四份配比都声明了大题数据，且恰好覆盖每个配比项一次。"""
    repo = load_repository(DATA_SRC)
    for volume in (1, 2):
        for exam in ("midterm", "final"):
            profile = repo.paper_profiles.find(6, volume, exam)
            assert profile is not None, f"缺 {volume} 册 {exam} 配比"
            for section in profile.sections:
                assert section.blocks, f"{profile.id} / {section.title} 缺 blocks"
                declared = [
                    code for block in section.blocks for code in block.type_codes
                ]
                item_codes = [item.type_code for item in section.items]
                assert sorted(declared) == sorted(item_codes), (
                    f"{profile.id} / {section.title} 的 blocks 与 items 不一致："
                    f"{declared} vs {item_codes}"
                )
                assert len(declared) == len(set(declared)), (
                    f"{profile.id} / {section.title} 有题型被 repeat 进多个大题"
                )
                for block in section.blocks:
                    assert block.instruction.endswith("。"), block.instruction
                    assert len(block.instruction.rstrip("。")) <= 20, block.instruction


def test_build_final_paper_has_big_question_blocks(final_paper: Paper) -> None:
    """期末卷组卷结果出现大题结构，题量/题号/满分保持 100 分不变。"""
    paper = final_paper
    assert paper.schema_version == 1
    assert paper.question_count == 23
    assert paper.total_score == pytest.approx(100)

    got = [
        (block.number, block.instruction, block.score, block.question_numbers)
        for section in paper.sections
        for block in section.blocks
    ]
    assert got == EXPECTED_FINAL_BLOCKS

    numbers = [question.number for question in paper.questions()]
    assert numbers == list(range(1, 24)), "题号仍全卷连续 1..23"

    covered = [
        number
        for section in paper.sections
        for block in section.blocks
        for number in block.question_numbers
    ]
    assert sorted(covered) == numbers, "每道小题必须且只能归属一个大题"


def test_build_midterm_also_has_blocks_without_changing_totals() -> None:
    repo = load_repository(DATA_SRC)
    paper = build_paper(
        repo,
        grade=6,
        volume=1,
        exam=PaperType.MIDTERM,
        units=[1, 2, 3, 4],
        academic_year="2026-2027",
        seed=42,
    )
    blocks = [
        (block.number, block.instruction, block.score)
        for section in paper.sections
        for block in section.blocks
    ]
    assert [number for number, _instruction, _score in blocks] == [
        "一",
        "二",
        "三",
        "四",
        "五",
        "六",
        "七",
    ]
    assert [score for _number, _instruction, score in blocks] == [
        6,
        12,
        8,
        4,
        24,
        16,
        30,
    ]
    assert paper.question_count == 26
    assert paper.total_score == pytest.approx(100)
    assert sum(block.score for section in paper.sections for block in section.blocks) == (
        pytest.approx(100)
    )


def test_old_paper_json_without_blocks_still_loads_and_renders_legacy(
    tmp_path: Path,
) -> None:
    """旧 Paper JSON 没有 blocks：可读、blocks 为空，仍走原渲染路径。"""
    payload = {
        "schema_version": 1,
        "title": "2025-2026学年第一学期六年级语文期末试卷",
        "grade": "六年级上册",
        "unit": "全册",
        "notice": "",
        "total_score": 100,
        "exam": "final",
        "academic_year": "2025-2026",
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
                        "answer": "答案",
                        "question_type": "看拼音写词语",
                        "answer_area": "none",
                        "score": 100,
                    }
                ],
            }
        ],
    }
    source = tmp_path / "old-final.json"
    source.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    paper = read_paper_json(source)
    assert paper.sections[0].blocks == []

    root = _document_root(render_paper(paper, tmp_path / "old-final.docx"))
    texts = _paragraph_texts(root)
    assert "第一部分 积累与运用（100分）" in texts
    assert "一、积累与运用" not in texts
    assert "1. 看拼音写词语。" in texts


def test_section_blocks_are_validated(tmp_path: Path) -> None:
    """大题结构自洽校验：号要对应小题、分值要等于小题之和、不漏题。"""
    paper_models = __import__("teacher_tiku.models.paper", fromlist=["PaperBlock"])
    paper_block = getattr(paper_models, "PaperBlock", None)
    assert paper_block is not None, "PaperBlock 尚未实现"

    questions = [
        Question(
            number=1,
            stem="第 1 题。",
            answer="答案",
            question_type="单项选择题",
            answer_area=AnswerArea.NONE,
            score=2,
        ),
        Question(
            number=2,
            stem="第 2 题。",
            answer="答案",
            question_type="单项选择题",
            answer_area=AnswerArea.NONE,
            score=2,
        ),
    ]
    block = paper_block(
        number="一",
        instruction="我会认真读题，选择正确的答案。",
        score=4,
        question_numbers=[1, 2],
    )
    valid = PaperSection(number="一", title="积累与运用", blocks=[block], questions=questions)
    assert [q.number for q in valid.questions] == [1, 2]

    with pytest.raises(ValidationError):
        PaperSection(
            number="一",
            title="积累与运用",
            blocks=[
                paper_block(
                    number="一",
                    instruction="我会认真读题，选择正确的答案。",
                    score=5,
                    question_numbers=[1, 2],
                )
            ],
            questions=questions,
        )
    with pytest.raises(ValidationError):
        PaperSection(
            number="一",
            title="积累与运用",
            blocks=[
                paper_block(
                    number="一",
                    instruction="我会认真读题，选择正确的答案。",
                    score=2,
                    question_numbers=[1],
                )
            ],
            questions=questions,
        )
    with pytest.raises(ValidationError):
        PaperSection(
            number="一",
            title="积累与运用",
            blocks=[
                paper_block(
                    number="一",
                    instruction="指导语缺句号",
                    score=4,
                    question_numbers=[1, 2],
                )
            ],
            questions=questions,
        )


def test_profile_problems_flag_incomplete_or_bad_blocks() -> None:
    """配比里的大题数据不完整/越界要报可读问题，不静默放行。"""
    raw = {
        "schema_version": 1,
        "profiles": [
            {
                "id": "test-final",
                "grade": 6,
                "volume": 1,
                "exam": "final",
                "total_score": 2,
                "sections": [
                    {
                        "key": "accumulate",
                        "title": "积累与运用",
                        "score": 2,
                        "items": [{"type_code": "T4", "count": 1, "score": 2}],
                        "blocks": [
                            {
                                "instruction": "我会认真读题，选择正确的答案。",
                                "type_codes": ["T8"],
                            }
                        ],
                    }
                ],
            }
        ],
    }
    table = PaperProfileTable.model_validate(raw)
    problems = table.problems()
    assert any("T8" in problem or "T4" in problem for problem in problems), problems


def test_render_final_paper_big_question_headings_match_spec(
    final_paper: Paper, tmp_path: Path
) -> None:
    """空白卷出现 §3.1 大题标题与 §6 排版参数；三个部分标题保持不变。"""
    path = render_paper(final_paper, tmp_path / "final.docx")
    root = _document_root(path)
    texts = _paragraph_texts(root)

    for expected in (
        "第一部分 积累与运用（30分）",
        "第二部分 阅读（40分）",
        "第三部分 表达（30分）",
    ):
        assert expected in texts, f"缺部分标题：{expected!r}"
    assert "一、积累与运用" not in texts, "部分标题不得回退成「一、积累与运用」"

    for number, instruction, score, _numbers in EXPECTED_FINAL_BLOCKS:
        heading_text = f"{number}、{instruction}（{score:g}分）"
        heading = _paragraph_by_text(root, heading_text)
        fonts, size = _run_props(heading)
        assert fonts.get("eastAsia") == "宋体", (heading_text, fonts)
        assert size == "28", f"大题标题应为 14pt（w:sz=28）：{heading_text}，实测 {size}"
        assert heading.find(f"{W}r/{W}rPr/{W}b") is not None, f"要加粗：{heading_text}"
        jc = heading.find(f"{W}pPr/{W}jc")
        assert jc is None or jc.get(f"{W}val") == "left", f"大题标题左对齐：{heading_text}"
        spacing = _spacing(heading)
        assert spacing.get("line") == "480", f"固定行距 24pt：{heading_text} {spacing}"
        assert spacing.get("lineRule") == "exact", spacing
        assert spacing.get("before") == "120", f"段前 6pt：{heading_text} {spacing}"
        assert spacing.get("after") == "60", f"段后 3pt：{heading_text} {spacing}"
        assert heading.find(f"{W}pPr/{W}keepNext") is not None, (
            f"大题标题要 keepNext：{heading_text}"
        )

    assert (
        texts.index("第一部分 积累与运用（30分）")
        < texts.index("一、我会正确、工整地抄写句子。（3分）")
        < texts.index("1. " + final_paper.sections[0].questions[0].stem)
        < texts.index("二、我会看拼音，写词语。（6分）")
    )
    assert texts.index("十一、我会根据要求，完成习作。（30分）") < texts.index(
        "23. " + final_paper.sections[-1].questions[0].stem
    )
    essay_heading = _paragraph_by_text(root, "十一、我会根据要求，完成习作。（30分）")
    assert essay_heading.find(f"{W}pPr/{W}pageBreakBefore") is not None, (
        "习作大题整块起新页（§7.5 作文格与题干同页），避免作文格被挤到下一页"
    )


def test_answer_file_keeps_section_headings_without_big_question_titles(
    final_paper: Paper, tmp_path: Path
) -> None:
    """答案文件仍按 `{section.number}、{title}` 分节，逐题答案/解析不改口径。"""
    path = render_answer_key(final_paper, tmp_path / "final-answer.docx")
    root = _document_root(path)
    body = root.find(f"{W}body")
    assert body is not None
    body_texts = [
        text
        for child in body
        if child.tag == f"{W}p" and (text := _paragraph_text(child))
    ]
    assert body_texts[:4] == [
        "参考答案与解析",
        "一、积累与运用",
        "第 1 题　答案：" + final_paper.sections[0].questions[0].answer,
        "解析：" + final_paper.sections[0].questions[0].explanation,
    ]
    for heading in ("二、阅读", "三、表达"):
        assert heading in body_texts
    for _number, instruction, _score, _numbers in EXPECTED_FINAL_BLOCKS:
        assert not any(instruction in text for text in body_texts), (
            f"答案文件不应出现卷面大题标题：{instruction}"
        )
    assert sum(1 for text in body_texts if text.startswith("第 ")) == 23
    assert sum(1 for text in body_texts if text.startswith("解析：")) == 23
    assert len([text for text in body_texts if re.match(r"^[一二三]、", text)]) == 3


def test_editing_keeps_blocks_consistent(final_paper: Paper) -> None:
    """删题/换题后大题结构仍自洽：题号重排、分值重算、空大题移除后连续编号。"""
    repo = load_repository(DATA_SRC)

    replaced = replace_question(repo, final_paper, 3)
    assert replaced.total_score == pytest.approx(100)
    replaced_blocks = [
        (block.number, block.instruction, block.score, block.question_numbers)
        for section in replaced.sections
        for block in section.blocks
    ]
    assert replaced_blocks == EXPECTED_FINAL_BLOCKS

    deleted = delete_question(final_paper, 4)
    assert deleted.question_count == 22
    assert deleted.total_score == pytest.approx(98)
    third = deleted.sections[0].blocks[2]
    assert third.number == "三"
    assert third.instruction == "我会认真读题，选择正确的答案。"
    assert third.score == pytest.approx(8)
    assert third.question_numbers == [3, 4, 5, 6]
    covered = [
        number
        for section in deleted.sections
        for block in section.blocks
        for number in block.question_numbers
    ]
    numbers = [question.number for question in deleted.questions()]
    assert numbers == list(range(1, 23))
    assert sorted(covered) == numbers

    first_deleted = delete_question(final_paper, 1)
    assert first_deleted.question_count == 22
    assert first_deleted.total_score == pytest.approx(97)
    numbers_after = [question.number for question in first_deleted.questions()]
    assert numbers_after == list(range(1, 23))
    blocks_after = [
        block for section in first_deleted.sections for block in section.blocks
    ]
    assert len(blocks_after) == 10
    assert [block.number for block in blocks_after] == [
        "一",
        "二",
        "三",
        "四",
        "五",
        "六",
        "七",
        "八",
        "九",
        "十",
    ]
    assert blocks_after[0].instruction == "我会看拼音，写词语。"
    assert blocks_after[0].score == pytest.approx(6)
    assert sorted(
        number for block in blocks_after for number in block.question_numbers
    ) == numbers_after
