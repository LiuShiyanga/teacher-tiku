"""LSYE-70：空白卷版式对齐 `docs/卷式规格.md`（§1 / §2 / §3.1 / §6 / §8）。

覆盖 LSYE-63 发现项 F1 / F2 / F3 的回归断言：
- 卷头主标题 18pt 宋体加粗、固定 26pt 行距；副标题 `（时间：90分钟　满分：100分）`
  （无时间字段的旧卷/样例卷兜底只写满分）；
- 期中/期末三部分标题 `第一部分 积累与运用（30分）`（15pt 宋体加粗居中，固定 24pt）；
- 正文/题干/选项 12pt 宋体；页边距上 2.2 / 下 2.0 / 左右 2.0 cm；页脚距边界 1.5 cm；
- 空白卷页脚 `{年级}语文 第 {PAGE} 页 （共 {NUMPAGES} 页）`。

结构断言只读 `.docx` 的 XML（AGENTS.md 渲染测试例外）；物理打印仍属人工验收。
"""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from teacher_tiku.assembly.paper import build_paper, read_paper_json
from teacher_tiku.data.repository import load_repository
from teacher_tiku.models.enums import PaperType
from teacher_tiku.models.paper import AnswerArea, Paper, PaperSection, Question
from teacher_tiku.render.docx import render_paper
from teacher_tiku.render.layout import DEFAULT_LAYOUT
from tests.test_helpers import DATA_SRC, REPO_ROOT

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
TWIPS_PER_CM = 566.929


@pytest.fixture(scope="module")
def final_docx(tmp_path_factory: pytest.TempPathFactory) -> tuple[Paper, Path]:
    repo = load_repository(DATA_SRC)
    paper = build_paper(
        repo,
        grade=6,
        volume=1,
        exam=PaperType.FINAL,
        academic_year="2026-2027",
        seed=42,
    )
    path = tmp_path_factory.mktemp("lsye70") / "final.docx"
    render_paper(paper, path)
    return paper, path


def _parts(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _document(path: Path):
    return ET.fromstring(_parts(path)["word/document.xml"])


def _paragraph_text(paragraph) -> str:
    return "".join(node.text or "" for node in paragraph.iter(f"{W}t")).strip()


def _paragraph_by_text(root, text: str):
    for paragraph in root.iter(f"{W}p"):
        if _paragraph_text(paragraph) == text:
            return paragraph
    texts = [_paragraph_text(p) for p in root.iter(f"{W}p")]
    raise AssertionError(f"卷面里找不到段落：{text!r}；前 8 段：{texts[:8]}")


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


def _alignment(paragraph) -> str | None:
    jc = paragraph.find(f"{W}pPr/{W}jc")
    return jc.get(f"{W}val") if jc is not None else None


def test_layout_defaults_match_paper_spec() -> None:
    """§1 页边距/页脚距边界、§6 字号与宋体字体（LSYE-70 F2）。"""
    assert DEFAULT_LAYOUT.margin_top_cm == pytest.approx(2.2)
    assert DEFAULT_LAYOUT.margin_bottom_cm == pytest.approx(2.0)
    assert DEFAULT_LAYOUT.margin_left_cm == pytest.approx(2.0)
    assert DEFAULT_LAYOUT.margin_right_cm == pytest.approx(2.0)
    assert DEFAULT_LAYOUT.footer_distance_cm == pytest.approx(1.5)

    assert DEFAULT_LAYOUT.title_size_pt == pytest.approx(18.0)
    assert DEFAULT_LAYOUT.subtitle_size_pt == pytest.approx(12.0)
    assert DEFAULT_LAYOUT.section_size_pt == pytest.approx(15.0)
    assert DEFAULT_LAYOUT.question_size_pt == pytest.approx(12.0)

    assert DEFAULT_LAYOUT.font_title == "宋体"
    assert DEFAULT_LAYOUT.font_title_latin == "Times New Roman"
    assert DEFAULT_LAYOUT.font_body == "宋体"
    assert DEFAULT_LAYOUT.font_body_latin == "Times New Roman"


def test_build_paper_carries_time_minutes_from_profile(final_docx) -> None:
    """配比 `time_minutes` 带进 Paper（schema_version 仍为 1，旧 JSON 可读）。"""
    paper, _path = final_docx
    assert paper.schema_version == 1
    assert paper.time_minutes == 90
    assert paper.total_score == pytest.approx(100)


def test_adr_section_8_3_font_wording_matches_paper_spec() -> None:
    """产品主人确认统一字体口径（LSYE-70）：ADR 0001 §8.3 与卷式规格 §6 均为宋体。"""
    adr = (REPO_ROOT / "docs" / "adr" / "0001-技术选型.md").read_text(encoding="utf-8")
    normal_line = next(line for line in adr.splitlines() if "正常机器：" in line)
    assert "宋体" in normal_line, normal_line
    assert "Times New Roman" in normal_line, normal_line
    assert "楷体" not in normal_line and "黑体" not in normal_line, normal_line

    spec = (REPO_ROOT / "docs" / "卷式规格.md").read_text(encoding="utf-8")
    stem_row = next(
        line for line in spec.splitlines() if line.startswith("| 题干 / 正文 |")
    )
    assert "宋体" in stem_row, stem_row


def test_header_title_and_subtitle_match_spec(final_docx) -> None:
    """§2/§6：主标题 18pt 宋体加粗固定 26pt；副标题含时间与满分 12pt 宋体固定 22pt。"""
    paper, path = final_docx
    root = _document(path)

    title = _paragraph_by_text(root, paper.title)
    assert _alignment(title) == "center"
    title_font, title_size = _run_props(title)
    assert title_font.get("eastAsia") == "宋体", title_font
    assert title_size == "36", f"主标题应为 18pt（w:sz=36），实测 {title_size}"
    assert title.find(f"{W}r/{W}rPr/{W}b") is not None, "主标题要加粗"
    title_spacing = _spacing(title)
    assert title_spacing.get("line") == "520", f"主标题固定行距 26pt：{title_spacing}"
    assert title_spacing.get("lineRule") == "exact", title_spacing
    assert title_spacing.get("after") == "120", f"主标题段后 6pt：{title_spacing}"

    subtitle = _paragraph_by_text(root, "（时间：90分钟　满分：100分）")
    assert _alignment(subtitle) == "center"
    subtitle_font, subtitle_size = _run_props(subtitle)
    assert subtitle_font.get("eastAsia") == "宋体", subtitle_font
    assert subtitle_size == "24", f"副标题应为 12pt（w:sz=24），实测 {subtitle_size}"
    assert subtitle.find(f"{W}r/{W}rPr/{W}b") is None, "副标题不加粗"
    subtitle_spacing = _spacing(subtitle)
    assert subtitle_spacing.get("line") == "440", (
        f"副标题固定行距 22pt：{subtitle_spacing}"
    )
    assert subtitle_spacing.get("lineRule") == "exact", subtitle_spacing
    assert subtitle_spacing.get("after") == "200", (
        f"副标题段后 10pt：{subtitle_spacing}"
    )


def test_section_headings_use_part_title_with_score(final_docx) -> None:
    """§3.1/§6：三部分标题 `第一部分 积累与运用（30分）`，15pt 宋体加粗居中。"""
    _paper, path = final_docx
    root = _document(path)

    expected = [
        "第一部分 积累与运用（30分）",
        "第二部分 阅读（40分）",
        "第三部分 表达（30分）",
    ]
    for index, text in enumerate(expected):
        heading = _paragraph_by_text(root, text)
        assert _alignment(heading) == "center", f"部分标题要居中：{text!r}"
        heading_font, heading_size = _run_props(heading)
        assert heading_font.get("eastAsia") == "宋体", heading_font
        assert heading_size == "30", (
            f"部分标题应为 15pt（w:sz=30），实测 {heading_size}"
        )
        assert heading.find(f"{W}r/{W}rPr/{W}b") is not None, "部分标题要加粗"
        spacing = _spacing(heading)
        assert spacing.get("line") == "480", f"部分标题固定行距 24pt：{spacing}"
        assert spacing.get("lineRule") == "exact", spacing
        assert spacing.get("before") == "240", f"部分标题段前 12pt：{spacing}"
        assert spacing.get("after") == "120", f"部分标题段后 6pt：{spacing}"

    paragraphs = [_paragraph_text(p) for p in root.iter(f"{W}p")]
    assert "一、积累与运用" not in paragraphs, "期中/期末不再用「一、」作部分标题"


def test_body_and_question_runs_are_songti_12pt(final_docx) -> None:
    """§6：题干/选项正文 12pt 宋体。"""
    _paper, path = final_docx
    root = _document(path)

    stem = next(
        p for p in root.iter(f"{W}p") if re.match(r"^\d+\.\s", _paragraph_text(p))
    )
    stem_font, stem_size = _run_props(stem)
    assert stem_font.get("eastAsia") == "宋体", stem_font
    assert stem_size == "24", f"题干应为 12pt（w:sz=24），实测 {stem_size}"

    option = next(
        p for p in root.iter(f"{W}p") if re.match(r"^A\.", _paragraph_text(p))
    )
    option_font, option_size = _run_props(option)
    assert option_font.get("eastAsia") == "宋体", option_font
    assert option_size == "24", f"选项应为 12pt（w:sz=24），实测 {option_size}"


def test_page_margins_and_footer_distance_match_spec(final_docx) -> None:
    """§1：页边距上 2.2 / 下 2.0 / 左右 2.0 cm，页脚距边界 1.5 cm。"""
    _paper, path = final_docx
    root = _document(path)
    section = root.find(f"{W}body/{W}sectPr")
    assert section is not None
    margin = section.find(f"{W}pgMar")
    assert margin is not None

    def attr_twips(name: str) -> int:
        return int(margin.get(f"{W}{name}", "0"))

    assert abs(attr_twips("top") - 2.2 * TWIPS_PER_CM) <= 2, dict(margin.attrib)
    assert abs(attr_twips("bottom") - 2.0 * TWIPS_PER_CM) <= 2, dict(margin.attrib)
    assert abs(attr_twips("left") - 2.0 * TWIPS_PER_CM) <= 2, dict(margin.attrib)
    assert abs(attr_twips("right") - 2.0 * TWIPS_PER_CM) <= 2, dict(margin.attrib)
    assert abs(attr_twips("footer") - 1.5 * TWIPS_PER_CM) <= 2, dict(margin.attrib)


def test_footer_text_matches_spec_and_keeps_page_fields(final_docx) -> None:
    """§8：空白卷页脚 `六年级语文 第 {PAGE} 页 （共 {NUMPAGES} 页）`。"""
    _paper, path = final_docx
    parts = _parts(path)
    footer_names = sorted(
        name for name in parts if re.match(r"word/footer\d*\.xml$", name)
    )
    assert footer_names, "docx 里没有页脚部件"
    footer = ET.fromstring(parts[footer_names[0]])

    text = "".join(node.text or "" for node in footer.iter(f"{W}t"))
    fields = "".join(node.text or "" for node in footer.iter(f"{W}instrText"))
    assert text == "六年级语文 第 1 页 （共 1 页）", (
        f"页脚文案应符合 §8（域占位 1）：{text!r}"
    )
    assert "PAGE" in fields and "NUMPAGES" in fields, fields


def test_section_without_time_falls_back_to_full_score_only(tmp_path: Path) -> None:
    """旧 Paper JSON 无 `time_minutes` 时仍可读，卷头副标题兜底只写满分（§2 / LSYE-70）。"""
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
    assert paper.time_minutes is None

    root = _document(render_paper(paper, tmp_path / "old-final.docx"))
    paragraphs = [_paragraph_text(p) for p in root.iter(f"{W}p")]
    assert "（满分：100分）" in paragraphs, f"缺满分兜底副标题：{paragraphs[:5]}"
    assert not any(text.startswith("（时间：") for text in paragraphs)


def test_sample_and_non_exam_section_heading_stays_da_ti(tmp_path: Path) -> None:
    """样例卷（exam 为空）不设「第 X 部分」层，仍按 §3.1/§11 用 `一、` 起大题。"""
    paper = Paper(
        title="固定样例试卷",
        grade="三年级上册",
        unit="第二单元",
        total_score=2,
        sections=[
            PaperSection(
                number="一",
                title="看拼音，写词语。",
                questions=[
                    Question(
                        number=1,
                        stem="chūn tiān",
                        answer="春天",
                        question_type="看拼音写词语",
                        answer_area=AnswerArea.LINE,
                        score=2,
                    )
                ],
            )
        ],
    )
    path = render_paper(paper, tmp_path / "sample.docx")
    root = _document(path)
    paragraphs = [_paragraph_text(p) for p in root.iter(f"{W}p")]
    assert "一、看拼音，写词语。" in paragraphs
    assert not any(text.startswith("第一部分") for text in paragraphs)
    assert "（满分：2分）" in paragraphs

    parts = _parts(path)
    footer_name = next(
        name for name in parts if re.match(r"word/footer\d*\.xml$", name)
    )
    footer_text = "".join(
        node.text or "" for node in ET.fromstring(parts[footer_name]).iter(f"{W}t")
    )
    assert footer_text == "三年级语文 第 1 页 （共 1 页）"
