"""Paper → `.docx` 渲染。

这是仓库里唯一允许接触 OOXML 的地方（AGENTS.md 硬规则 1）：本包直接用
python-docx 与 lxml 组装 `w:*` 元素；其他业务代码只看到 `Paper` 数据。

生成过程是纯函数：同一份 `Paper` + 同一份 `Layout` → 文本内容相同的 `.docx`
（不写时间戳、不联网、不调 LLM，spec FR-005）。
"""

from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from pathlib import Path

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Emu, Pt

from teacher_tiku.models.paper import (
    AnswerArea,
    Paper,
    PaperBlock,
    PaperMaterial,
    PaperSection,
    Question,
)
from teacher_tiku.render import ooxml
from teacher_tiku.render.layout import DEFAULT_LAYOUT, Layout

# 卷头有得分框的卷型：期中/期末默认开（卷式规格 §9 / §11）；单元卷、专项卷、样例卷不开。
_SCORE_BOX_EXAMS = frozenset({"midterm", "final"})

# 有密封线的卷型（卷式规格 §2 块 4 / §9）：期中/期末默认开；单元卷/专项卷/样例卷不排。
_SEAL_LINE_EXAMS = frozenset({"midterm", "final"})

# 有「第 X 部分」层的卷型（卷式规格 §3.1 / §11）：只有期中/期末卷设部分层。
_PART_TITLE_EXAMS = frozenset({"midterm", "final"})

# 卷头「班级：____ 姓名：____ 学号：____」的列宽（暂定）：标签 + 横线交替。
_IDENTITY_WIDTHS_CM = (2.0, 3.2, 2.0, 3.2, 2.0, 3.2)
_IDENTITY_ROW_CM = 0.8

# 田字格、四线三格、答题横线的线宽（eighth pt）：0.75pt，打印后可见且不糊。
_GRID_LINE_EIGHTH_PT = 6

# 单元格四边（`tcBorders`）的显式清单；表格行高改成 `atLeast` 后，边框必须写死在
# 每个格子上，Word 不再依赖继承或补默认边（LSYE-41）。
_CELL_BORDER_SIDES: tuple[str, ...] = ("top", "left", "bottom", "right")

# 表格文字固定行距（卷式规格 §6 表格文字 16pt）：`atLeast` 行高下内容不得超过行高，
# 否则 0.6cm/0.8cm 的表格行会被文字撑高、版式漂移。
_TABLE_TEXT_LINE_PT = 16.0


def _question_space_before_pt(layout: Layout, *, previous_has_area: bool) -> float:
    """题与题之间的题干段前（pt）。

    作答区是表格，OOXML 表格没有段落 `w:spacing w:after`；「作答区段后」实际落在
    **下一题题干的 `w:before`** 上。上一题有作答区时把 `answer_space_after_pt` 叠加到
    `question_space_before_pt`（LSYE-48：8 + 8 = 16pt）；否则只用题干段前 8pt。
    """
    space_before_pt = layout.question_space_before_pt
    if previous_has_area:
        space_before_pt += layout.answer_space_after_pt
    return space_before_pt


def _material_title_space_before_pt(
    layout: Layout, *, previous_has_area: bool
) -> float:
    """阅读材料小标题段前（pt）。

    基础段前为 `material_title_space_before_pt`（8pt，LSYE-48）；材料紧跟**有作答区的
    上一题**时，作答区是表格、没有段落 `w:after`，把 `answer_space_after_pt` 叠加到材料
    小标题段前（8 + 8 = 16pt，LSYE-61，与题与题净间距一致）。大题标题/指导语后的首篇
    材料、上一题无作答区时仍只用基础段前 8pt。
    """
    space_before_pt = layout.material_title_space_before_pt
    if previous_has_area:
        space_before_pt += layout.answer_space_after_pt
    return space_before_pt


# 作答区在提示文案里的名字（`area_label` 用；与 `AnswerArea` 一一对应）。
_AREA_LABELS: dict[AnswerArea, str] = {
    AnswerArea.NONE: "无作答区",
    AnswerArea.LINE: "答题横线",
    AnswerArea.TIANZIGE: "田字格",
    AnswerArea.MIZIGE: "米字格（mizige）",
    AnswerArea.PINYIN_GRID: "四线三格",
    AnswerArea.ESSAY_GRID: "作文格（essay-grid）",
}

# 还没实现的作答区（卷式规格 §7.3 米字格）。作文格已在 feature 004 排好版；
# 这张表只留「明确降级、逐题提示」的兜底，不把未实现的版式伪装成已支持。
_DEGRADED_AREAS: dict[AnswerArea, str] = {}

_SUPPORTED_AREAS = frozenset(
    {
        AnswerArea.NONE,
        AnswerArea.LINE,
        AnswerArea.TIANZIGE,
        AnswerArea.PINYIN_GRID,
        AnswerArea.ESSAY_GRID,
    }
) | frozenset(_DEGRADED_AREAS)


def _pt_to_cm(points: float) -> float:
    """磅 → 厘米（1pt = 2.54/72 cm）。"""
    return points * 2.54 / 72


class UnsupportedAnswerAreaError(NotImplementedError):
    """渲染器还不支持的作答区类型（例如米字格），消息为中文。"""


def area_label(area: AnswerArea) -> str:
    return _AREA_LABELS.get(area, area.value)


def unsupported_questions(paper: Paper) -> list[Question]:
    """卷面里**未排版**的题（本渲染器没有对应作答区实现），顺序即卷面顺序。"""
    return [
        question for question in paper.questions() if question.answer_area not in _SUPPORTED_AREAS
    ]


def degraded_questions(paper: Paper) -> list[tuple[Question, str]]:
    """卷面里按**降级版式**排版的题：明确列出来，不假装已经支持。"""
    return [
        (question, _DEGRADED_AREAS[question.answer_area])
        for question in paper.questions()
        if question.answer_area in _DEGRADED_AREAS
    ]


def format_unsupported(questions: list[Question]) -> str:
    lines = ["以下题目的作答区 V1 还不支持排版，卷面会错位，已中止（不输出半张卷）："]
    for question in questions:
        lines.append(
            f"  第 {question.number} 题（{question.question_type}）：{area_label(question.answer_area)}"
        )
    return "\n".join(lines)


def render_paper(
    paper: Paper,
    out_path: Path | str,
    layout: Layout = DEFAULT_LAYOUT,
) -> Path:
    """把 `Paper` 渲染成可打印的 `.docx`，返回产物路径。

    - 输出目录不存在会自动创建；同名文件直接覆盖（spec Edge Cases）。
    - 任何一个题的作答区没有实现就**先报错再写文件**，并列出全部未排版的题号。
    - 本函数只渲染**学生卷**（不含答案/解析/答案页）；独立答案文件由
      `render_answer_key` 用同一份 `Paper` 另行渲染（feature 006）。
    """
    unsupported = unsupported_questions(paper)
    if unsupported:
        raise UnsupportedAnswerAreaError(format_unsupported(unsupported))

    document = Document()
    _configure_document(document, layout)
    _write_seal_line(document, paper, layout)
    _write_header(document, paper, layout)
    show_part_title = paper.exam in _PART_TITLE_EXAMS
    has_prior_content = False
    for paper_section in paper.sections:
        _write_section(
            document,
            paper_section,
            layout,
            show_part_title=show_part_title,
            force_essay_new_page=has_prior_content,
        )
        has_prior_content = has_prior_content or bool(paper_section.questions)
    _write_footer(document, paper, layout)
    # Word 要求正文以段落收尾；这道空段落也让「最后一题」的表格不顶到分节符。
    # 压到 1pt：表格行高改 atLeast 后最后一行更贴近页底，默认 12pt 空段落会把
    # 末尾多挤出一张只有页眉/页脚的空白页（LSYE-41 实测）。
    _shrink_paragraph(document.add_paragraph())

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    _save_deterministic(document, target)
    return target


# ---------------------------------------------------------------- 独立答案文件（feature 006）

_ANSWER_KEY_TITLE = "参考答案与解析"


def render_answer_key(
    paper: Paper,
    out_path: Path | str,
    layout: Layout = DEFAULT_LAYOUT,
) -> Path:
    """把同一份 `Paper` 渲染成独立的「参考答案与解析」`.docx`，返回产物路径。

    纯函数：只由 `Paper` + `Layout` 决定，不读题库、不写时间戳，两次渲染逐字节一致。
    答案文件只用段落：不排密封线、得分框、身份栏、作文格/作答区、表格与浮动对象；
    版式复用 `Layout` 既有参数，不新增打印尺寸。
    """
    document = Document()
    _configure_document(document, layout)
    _write_answer_key_body(document, paper, layout)
    _write_answer_footer(document, layout)
    _shrink_paragraph(document.add_paragraph())

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    _save_deterministic(document, target)
    return target


def _write_answer_key_body(document: object, paper: Paper, layout: Layout) -> None:
    """标题「参考答案与解析」+ 各大题小标题 + 按当前卷面题号逐题输出答案与解析。"""
    title = document.add_paragraph()  # type: ignore[attr-defined]
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_before = Pt(0)
    title.paragraph_format.space_after = Pt(layout.section_space_after_pt)
    title.paragraph_format.keep_with_next = True
    ooxml.add_run(
        title,
        _ANSWER_KEY_TITLE,
        east_asia=layout.font_title,
        latin=layout.font_title_latin,
        size_pt=layout.title_size_pt,
        bold=True,
    )

    for paper_section in paper.sections:
        heading = document.add_paragraph()  # type: ignore[attr-defined]
        heading.paragraph_format.space_before = Pt(layout.section_space_before_pt)
        heading.paragraph_format.space_after = Pt(layout.section_space_after_pt)
        heading.paragraph_format.keep_with_next = True
        ooxml.add_run(
            heading,
            f"{paper_section.number}、{paper_section.title}",
            east_asia=layout.font_title,
            latin=layout.font_title_latin,
            size_pt=layout.section_size_pt,
            bold=True,
        )
        for question in paper_section.questions:
            _write_answer_entry(document, question, layout)


def _write_answer_entry(document: object, question: Question, layout: Layout) -> None:
    """一道小题的答案行与可选解析行；解析为空只输出答案行，不丢题。"""
    explanation = question.explanation.strip()
    answer = document.add_paragraph()  # type: ignore[attr-defined]
    answer.paragraph_format.space_before = Pt(layout.question_space_before_pt)
    answer.paragraph_format.line_spacing = Pt(layout.question_line_pt)
    if explanation:
        answer.paragraph_format.keep_with_next = True
    ooxml.add_run(
        answer,
        f"第 {question.number} 题　答案：{question.answer}",
        east_asia=layout.font_body,
        latin=layout.font_body_latin,
        size_pt=layout.question_size_pt,
    )
    if not explanation:
        return
    detail = document.add_paragraph()  # type: ignore[attr-defined]
    detail.paragraph_format.space_before = Pt(0)
    detail.paragraph_format.line_spacing = Pt(layout.question_line_pt)
    ooxml.add_run(
        detail,
        f"解析：{explanation}",
        east_asia=layout.font_body,
        latin=layout.font_body_latin,
        size_pt=layout.question_size_pt,
    )


def _write_answer_footer(document: object, layout: Layout) -> None:
    """答案文件页脚居中「答案 第 X 页」（PAGE 域，不写 NUMPAGES）。"""
    page_section = document.sections[0]  # type: ignore[attr-defined]
    footer = page_section.footer
    footer.is_linked_to_previous = False
    paragraph = footer.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_before = Pt(0)
    paragraph.paragraph_format.space_after = Pt(0)

    font = {
        "east_asia": layout.font_pinyin,
        "latin": layout.font_pinyin_latin,
        "size_pt": layout.footer_size_pt,
    }
    ooxml.add_run(paragraph, "答案 第 ", **font)
    ooxml.add_field(paragraph, "PAGE", **font)
    ooxml.add_run(paragraph, " 页", **font)


# 固定 zip 条目时间戳：同一份 `Paper` 两次渲染要逐字节一致（spec 硬约束）。
_ZIP_FIXED_DATE_TIME = (1980, 1, 1, 0, 0, 0)


def _save_deterministic(document: object, target: Path) -> None:
    """把 `.docx` 写成字节可复现的 zip：每个条目的时间戳固定为 1980-01-01。

    python-docx 的 `save()` 用当前时间做 zip 条目时间戳，同一份 `Paper` 两次渲染
    sha256 会不同。正文/样式 XML 本身不含时间戳，重写 zip 头即可，不解压也不改内容。
    """
    buffer = io.BytesIO()
    document.save(buffer)  # type: ignore[attr-defined]
    buffer.seek(0)
    with (
        zipfile.ZipFile(buffer) as source,
        zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as flat,
    ):
        for info in source.infolist():
            entry = zipfile.ZipInfo(info.filename, date_time=_ZIP_FIXED_DATE_TIME)
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o600 << 16
            flat.writestr(entry, source.read(info.filename))


def _configure_document(document: object, layout: Layout) -> None:
    """纸张 A4、页边距、默认行距、页面起始页码。"""
    page_section = document.sections[0]  # type: ignore[attr-defined]
    page_section.page_width = Cm(layout.page_width_cm)
    page_section.page_height = Cm(layout.page_height_cm)
    page_section.top_margin = Cm(layout.margin_top_cm)
    page_section.bottom_margin = Cm(layout.margin_bottom_cm)
    page_section.left_margin = Cm(layout.margin_left_cm)
    page_section.right_margin = Cm(layout.margin_right_cm)
    page_section.header_distance = Cm(1.5)
    page_section.footer_distance = Cm(layout.footer_distance_cm)

    normal = document.styles["Normal"]  # type: ignore[attr-defined]
    ooxml.set_style_font(
        normal,
        east_asia=layout.font_body,
        latin=layout.font_body_latin,
        size_pt=layout.question_size_pt,
    )
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.line_spacing = 1.5

    # 页码从 1 开始（Word 默认也是 1，显式写出来防止被样式/模板带偏）。
    page_numbering = OxmlElement("w:pgNumType")
    page_numbering.set(qn("w:start"), "1")
    page_section._sectPr.insert_element_before(
        page_numbering,
        "w:cols",
        "w:formProt",
        "w:vAlign",
        "w:noEndnote",
        "w:titlePg",
        "w:textDirection",
        "w:bidi",
        "w:rtlGutter",
        "w:docGrid",
        "w:printerSettings",
        "w:sectPrChange",
    )


def _write_seal_line(document: object, paper: Paper, layout: Layout) -> None:
    """密封线（卷式规格 §2 块 4 / §7，LSYE-38）：锚定页面的竖排文本框，每页 1 条。

    - 全仓**唯一**允许的浮动对象：无边框、无填充、`vert270` 竖排，贴在页面最左侧 0.8cm
      的密封带里；`_SEAL_LINE_EXAMS` 之外（单元卷/专项卷/样例卷）连页眉都不建。
    - 挂在**页眉**段落上：页眉每页重复，所以每页都有且只有 1 条；文本框锚定到页面、
      不参与正文流动，所以左页边距仍是 2.0cm、版心仍是 17.0cm（不挤窄正文）。
    - 文字写死「学校/班级/姓名/学号 + 密封线内不要答题」，不掺题库数据（硬规则 2）。
    """
    if not (layout.show_seal_line and paper.exam in _SEAL_LINE_EXAMS):
        return

    page_section = document.sections[0]  # type: ignore[attr-defined]
    header = page_section.header
    header.is_linked_to_previous = False
    paragraph = header.paragraphs[0]
    # 页眉在距页顶 1.5cm 处、正文从 2.0cm 起：只剩 0.5cm 余量，正常 12pt 行会把正文顶下去。
    # 压到 1pt 固定行高后，页眉只占约 0.04cm，正文版式与「无密封线」版本逐项一致。
    _shrink_paragraph(paragraph)

    ooxml.add_page_anchored_text_box(
        paragraph,
        segments=_seal_line_segments(layout),
        left_cm=0.0,
        top_cm=layout.margin_top_cm,
        width_cm=layout.seal_line_band_cm,
        height_cm=layout.seal_line_height_cm,
        line_pt=layout.seal_line_size_pt,
        east_asia=layout.font_pinyin,
        latin=layout.font_pinyin_latin,
        size_pt=layout.seal_line_size_pt,
        name="密封线",
    )


def _seal_line_segments(layout: Layout) -> list[tuple[str, bool]]:
    """密封线的文字段 `(文本, 是否下划线)`：学校/班级/姓名/学号 + 密封线内不要答题。

    标签后跟 4 个全角空格的下划线 ≈ 1.5cm 填字线（10.5pt 全角字约 0.37cm），对应
    卷式规格 §2 块 4 的「各配 1.5cm 直线」；提示语逐字连排，竖排时自带字距。
    """
    blank = "　" * layout.seal_line_blank_chars
    segments: list[tuple[str, bool]] = []
    for label in layout.seal_line_labels:
        segments.append((f"{label}：", False))
        segments.append((blank, True))
        segments.append(("　　", False))
    segments.append((layout.seal_line_notice, False))
    return segments


def _subtitle_text(paper: Paper) -> str:
    """卷头副标题（卷式规格 §2）：`（时间：90分钟　满分：100分）`。

    旧 Paper JSON 与样例卷没有 `time_minutes`：不猜时间，兜底只写满分。
    """
    full_score = f"{paper.total_score:g}分"
    if paper.time_minutes is None:
        return f"（满分：{full_score}）"
    return f"（时间：{paper.time_minutes}分钟　满分：{full_score}）"


def _write_header(document: object, paper: Paper, layout: Layout) -> None:
    """卷头：标题、副标题（时间/满分）、得分框、班级姓名学号、样例提示。"""
    title = document.add_paragraph()  # type: ignore[attr-defined]
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_before = Pt(0)
    title.paragraph_format.space_after = Pt(layout.title_space_after_pt)
    title.paragraph_format.line_spacing = Pt(layout.title_line_pt)
    ooxml.add_run(
        title,
        paper.title,
        east_asia=layout.font_title,
        latin=layout.font_title_latin,
        size_pt=layout.title_size_pt,
        bold=True,
    )

    subtitle = document.add_paragraph()  # type: ignore[attr-defined]
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle.paragraph_format.space_before = Pt(0)
    subtitle.paragraph_format.space_after = Pt(layout.subtitle_space_after_pt)
    subtitle.paragraph_format.line_spacing = Pt(layout.subtitle_line_pt)
    ooxml.add_run(
        subtitle,
        _subtitle_text(paper),
        east_asia=layout.font_body,
        latin=layout.font_body_latin,
        size_pt=layout.subtitle_size_pt,
    )

    if layout.show_score_box and paper.exam in _SCORE_BOX_EXAMS:
        _write_score_box(document, paper, layout)
        # 得分框与「班级/姓名/学号」都是表格：Word 会把相邻的两张表合并成一张，
        # 中间必须留一个空段落把它们分开。
        spacer = document.add_paragraph()  # type: ignore[attr-defined]
        spacer.paragraph_format.space_before = Pt(0)
        spacer.paragraph_format.space_after = Pt(0)
        spacer.paragraph_format.line_spacing = Pt(8)

    _write_identity_row(document, layout)

    if paper.notice:
        notice = document.add_paragraph()  # type: ignore[attr-defined]
        notice.alignment = WD_ALIGN_PARAGRAPH.CENTER
        notice.paragraph_format.space_before = Pt(2)
        notice.paragraph_format.space_after = Pt(4)
        ooxml.add_run(
            notice,
            paper.notice,
            east_asia=layout.font_pinyin,
            latin=layout.font_pinyin_latin,
            size_pt=layout.notice_size_pt,
            color="808080",
        )


def _write_score_box(document: object, paper: Paper, layout: Layout) -> None:
    """卷头得分框：题号 / 得分 / 阅卷人 三行表格，靠右（feature 004，§2 / §9）。

    期中、期末默认开（`_SCORE_BOX_EXAMS`）；单元卷/专项卷/样例卷不排。
    """
    section_numbers = [section.number for section in paper.sections]
    empty_cells = [""] * len(section_numbers)
    rows_text = [
        ["题号", *section_numbers, "总分"],
        ["得分", *empty_cells, ""],
        ["阅卷人", *empty_cells, ""],
    ]
    widths = [
        layout.score_box_label_cm,
        *([layout.score_box_column_cm] * len(section_numbers)),
        layout.score_box_label_cm,
    ]

    table = document.add_table(rows=len(rows_text), cols=len(rows_text[0]))  # type: ignore[attr-defined]
    ooxml.set_fixed_table_layout(table, widths)
    ooxml.set_table_zero_margins(table)
    ooxml.set_table_borders(table, size_eighth_pt=layout.score_box_line_eighth_pt)
    table.alignment = WD_TABLE_ALIGNMENT.RIGHT

    for row_index, texts in enumerate(rows_text):
        row = table.rows[row_index]
        ooxml.set_row_at_least_height(row, layout.score_box_row_cm, cant_split=True)
        for column_index, text in enumerate(texts):
            cell = row.cells[column_index]
            # 每个格子四边显式写出：最后一行 bottom / 最后一列 right 在 Word 里也不丢。
            ooxml.set_cell_borders(
                cell,
                drawn=_CELL_BORDER_SIDES,
                size_eighth_pt=layout.score_box_line_eighth_pt,
            )
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            paragraph = cell.paragraphs[0]
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.paragraph_format.space_before = Pt(0)
            paragraph.paragraph_format.space_after = Pt(0)
            paragraph.paragraph_format.line_spacing = Pt(_TABLE_TEXT_LINE_PT)
            if not text:
                continue
            ooxml.add_run(
                paragraph,
                text,
                east_asia=layout.font_pinyin,
                latin=layout.font_pinyin_latin,
                size_pt=layout.instruction_size_pt,
                bold=row_index == 0,
            )


def _write_identity_row(document: object, layout: Layout) -> None:
    """班级 / 姓名 / 学号：单行表格 + 单元格下边框，保证横线连续（ADR 0001 §8.1 R6）。"""
    identity = document.add_table(rows=1, cols=len(_IDENTITY_WIDTHS_CM))  # type: ignore[attr-defined]
    ooxml.set_fixed_table_layout(identity, _IDENTITY_WIDTHS_CM)
    ooxml.set_table_borders(identity, drawn=())
    row = identity.rows[0]
    ooxml.set_row_at_least_height(row, _IDENTITY_ROW_CM, cant_split=True)

    for index, label in enumerate(("班级：", "姓名：", "学号：")):
        label_cell = row.cells[index * 2]
        label_cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.BOTTOM
        ooxml.set_cell_borders(label_cell, drawn=())
        label_paragraph = label_cell.paragraphs[0]
        label_paragraph.paragraph_format.line_spacing = Pt(_TABLE_TEXT_LINE_PT)
        ooxml.add_run(
            label_paragraph,
            label,
            east_asia=layout.font_body,
            latin=layout.font_body_latin,
            size_pt=layout.instruction_size_pt,
        )
        blank_cell = row.cells[index * 2 + 1]
        blank_cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.BOTTOM
        _shrink_paragraph(blank_cell.paragraphs[0])
        ooxml.set_cell_borders(
            blank_cell, drawn=("bottom",), size_eighth_pt=_GRID_LINE_EIGHTH_PT
        )


def _section_heading_text(paper_section: PaperSection, *, show_part_title: bool) -> str:
    """部分标题（卷式规格 §3.1）：期中/期末 `第一部分 积累与运用（30分）`。

    单元/专项/样例卷不设「第 X 部分」层，仍按 `{number}、{title}` 起大题。
    """
    if not show_part_title:
        return f"{paper_section.number}、{paper_section.title}"
    score = round(sum(question.score for question in paper_section.questions), 2)
    return f"第{paper_section.number}部分 {paper_section.title}（{score:g}分）"


def _write_section(
    document: object,
    paper_section: PaperSection,
    layout: Layout,
    *,
    show_part_title: bool = False,
    force_essay_new_page: bool = False,
) -> None:
    """部分标题（加粗、固定段前段后与固定 24pt 行距）+ 可选指导语 + 大题/小题。"""
    essay_section_start = (
        force_essay_new_page
        and bool(paper_section.blocks)
        and _block_has_essay(
            paper_section, paper_section.blocks[0]
        )
    )
    heading = document.add_paragraph()  # type: ignore[attr-defined]
    if show_part_title:
        heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    heading.paragraph_format.space_before = Pt(layout.section_space_before_pt)
    heading.paragraph_format.space_after = Pt(layout.section_space_after_pt)
    heading.paragraph_format.line_spacing = Pt(layout.section_line_pt)
    # 习作大题整块强制起新页时，部分标题不 keepNext 到下一页（避免把部分标题也拖过去后
    # 超出 A4 版心，导致作文格与题干再次分页；分页结果由 test_seal_line 的 LO 实测覆盖）。
    heading.paragraph_format.keep_with_next = not essay_section_start
    ooxml.add_run(
        heading,
        _section_heading_text(paper_section, show_part_title=show_part_title),
        east_asia=layout.font_title,
        latin=layout.font_title_latin,
        size_pt=layout.section_size_pt,
        bold=True,
    )

    if paper_section.instruction:
        instruction = document.add_paragraph()  # type: ignore[attr-defined]
        instruction.paragraph_format.space_after = Pt(layout.section_space_after_pt)
        instruction.paragraph_format.keep_with_next = True
        ooxml.add_run(
            instruction,
            paper_section.instruction,
            east_asia=layout.font_body,
            latin=layout.font_body_latin,
            size_pt=layout.instruction_size_pt,
        )

    if paper_section.blocks:
        _write_blocks(
            document,
            paper_section,
            layout,
            force_essay_new_page=force_essay_new_page,
        )
        return

    if _is_compact_questions(paper_section.questions, layout):
        _write_compact_questions(document, paper_section.questions, layout)
        return

    _write_section_questions(
        document,
        paper_section,
        paper_section.questions,
        layout,
        printed_materials=set(),
    )


def _block_has_essay(paper_section: PaperSection, block: PaperBlock) -> bool:
    """该大题是否含作文格题（卷式规格 §7.5：作文格必须整块起新页、题干与格同页）。"""
    numbers = set(block.question_numbers)
    return any(
        question.number in numbers
        and question.answer_area is AnswerArea.ESSAY_GRID
        for question in paper_section.questions
    )


def _write_blocks(
    document: object,
    paper_section: PaperSection,
    layout: Layout,
    *,
    force_essay_new_page: bool = False,
) -> None:
    """三层编号（卷式规格 §3.1）：部分标题之后逐大题输出 `一、指导语（N分）` + 小题。

    材料在同部分跨大题只印一次；每个大题开始前重置「上一题有作答区」状态，
    保证大题标题后第一题的题干段前恢复为普通 8pt（大题标题段后 3pt 由标题自身承担）。
    含作文格的大题在已有前置内容时强制起新页：习作大题标题 + 题干 + 题目留白 + 23×20
    作文格（§7.5）必须同页；不强制起新页时会被分页拆成「题干在前一页、格子在后一页」。
    """
    questions_by_number = {
        question.number: question for question in paper_section.questions
    }
    printed_materials: set[str] = set()
    for block in paper_section.blocks:
        block_questions = [questions_by_number[n] for n in block.question_numbers]
        _write_block_heading(
            document,
            block,
            layout,
            page_break_before=force_essay_new_page
            and _block_has_essay(paper_section, block),
        )
        if _is_compact_questions(block_questions, layout):
            _write_compact_questions(document, block_questions, layout)
            continue
        show_score = len({question.score for question in block_questions}) > 1
        _write_section_questions(
            document,
            paper_section,
            block_questions,
            layout,
            printed_materials=printed_materials,
            show_score=show_score,
        )


def _write_block_heading(
    document: object,
    block: PaperBlock,
    layout: Layout,
    *,
    page_break_before: bool = False,
) -> None:
    """大题标题（卷式规格 §3.1 / §6）：宋体 14pt 加粗左对齐，固定 24pt，段前 6pt 段后 3pt。"""
    heading = document.add_paragraph()  # type: ignore[attr-defined]
    heading.paragraph_format.space_before = Pt(layout.block_space_before_pt)
    heading.paragraph_format.space_after = Pt(layout.block_space_after_pt)
    heading.paragraph_format.line_spacing = Pt(layout.block_line_pt)
    heading.paragraph_format.keep_with_next = True
    if page_break_before:
        heading.paragraph_format.page_break_before = True
    ooxml.add_run(
        heading,
        f"{block.number}、{block.instruction}（{block.score:g}分）",
        east_asia=layout.font_title,
        latin=layout.font_title_latin,
        size_pt=layout.block_size_pt,
        bold=True,
    )


def _write_section_questions(
    document: object,
    paper_section: PaperSection,
    questions: list[Question],
    layout: Layout,
    *,
    printed_materials: set[str],
    show_score: bool = False,
) -> None:
    """按卷面顺序写一组小题：材料按首次引用打印一次，保持题与题/材料间距口径。"""
    materials_by_id = {material.id: material for material in paper_section.materials}
    previous_has_area = False
    for question in questions:
        material_id = question.material_id
        if material_id and material_id not in printed_materials:
            material = materials_by_id.get(material_id)
            if material is None:  # pragma: no cover - PaperSection 模型已拦住悬空 id
                raise ValueError(
                    f"第 {question.number} 题引用的材料 {material_id} 不在本部分 materials 里。"
                )
            _write_material(
                document,
                material,
                layout,
                previous_has_area=previous_has_area,
            )
            printed_materials.add(material_id)
            # 新材料开启新的一段：材料小标题段前在上一题有作答区时叠加作答区段后
            # （LSYE-61）；正文后第一题恢复为普通题干段前，不把上一题作答区段后带过
            # 整段材料（LSYE-48）。
            previous_has_area = False
        _write_question(
            document,
            question,
            layout,
            space_before_pt=_question_space_before_pt(
                layout, previous_has_area=previous_has_area
            ),
            show_score=show_score,
        )
        previous_has_area = question.answer_area is not AnswerArea.NONE


def _write_material(
    document: object,
    material: PaperMaterial,
    layout: Layout,
    *,
    previous_has_area: bool = False,
) -> None:
    """阅读材料：标题加粗、正文首行缩进 2 字符（卷式规格 §6）。

    材料正文与它的第一道小题**不得跨页分离**：这里每个材料段落都 `keepNext`，
    下一段就是小题题干（题干本身也 `keepNext` 到作答区），形成一条不能被分页切开的链。
    中文标点/生僻字靠 `w:rFonts/@w:eastAsia` 指定宋体，不用文本框、不改字符。
    材料小标题段前在上一题有作答区时叠加作答区段后（LSYE-61）。
    """
    if material.title:
        title = document.add_paragraph()  # type: ignore[attr-defined]
        title.paragraph_format.space_before = Pt(
            _material_title_space_before_pt(layout, previous_has_area=previous_has_area)
        )
        title.paragraph_format.space_after = Pt(layout.material_title_space_after_pt)
        title.paragraph_format.line_spacing = Pt(layout.material_line_pt)
        title.paragraph_format.keep_with_next = True
        ooxml.add_run(
            title,
            material.title,
            east_asia=layout.font_pinyin,
            latin=layout.font_pinyin_latin,
            size_pt=layout.material_title_size_pt,
            bold=True,
        )

    for line in material.body.splitlines():
        text = line.strip()
        if not text:
            continue
        paragraph = document.add_paragraph()  # type: ignore[attr-defined]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        paragraph.paragraph_format.space_before = Pt(0)
        paragraph.paragraph_format.space_after = Pt(0)
        paragraph.paragraph_format.line_spacing = Pt(layout.material_line_pt)
        paragraph.paragraph_format.first_line_indent = Pt(
            layout.material_body_size_pt * 2
        )
        paragraph.paragraph_format.keep_with_next = True
        ooxml.add_run(
            paragraph,
            text,
            east_asia=layout.font_pinyin,
            latin=layout.font_pinyin_latin,
            size_pt=layout.material_body_size_pt,
        )


# 作答区小的题型：一行可以并排放多题（配合 Layout.compact_columns）。
_COMPACT_AREAS = frozenset({AnswerArea.TIANZIGE, AnswerArea.PINYIN_GRID})


def _is_compact_questions(questions: list[Question], layout: Layout) -> bool:
    """田字格 / 四线三格这类小作答区，一行放多题，避免「一行只放一题、整页空白」。

    带 `pinyin_hints` 的 T2 不并排：它要按「拼音 + 田字格」占满一行（一行最多 8 格），
    塞进 1/3 版心会顶出格子（LSYE-36）。
    """
    return (
        layout.compact_columns > 1
        and len(questions) > 1
        and all(q.answer_area in _COMPACT_AREAS for q in questions)
        and not any(q.type_code == "T2" and q.pinyin_hints for q in questions)
    )


def _write_compact_questions(
    document: object, questions: list[Question], layout: Layout
) -> None:
    """小作答区题逐题排（LSYE-39 去掉「外层表包内层表」的嵌套结构）。

    旧版把多道题塞进一张无边框外层表的单元格里，单元格内再放拼音/田字格子表，
    形成嵌套表；Word 对嵌套表 + `exact` 行高会丢边框。现在直接按文档流逐题排：
    田字格题仍带「题号 + 逐字拼音 + 田字格」单层表，四线三格题走普通
    `_write_question`（4 行 × 1 列的表直接在文档流里，不再嵌套）。
    """
    previous_has_area = False
    for question in questions:
        if question.answer_area is AnswerArea.TIANZIGE:
            _write_tianzi_question(document, question, layout)
        else:
            _write_question(
                document,
                question,
                layout,
                space_before_pt=_question_space_before_pt(
                    layout, previous_has_area=previous_has_area
                ),
            )
        previous_has_area = question.answer_area is not AnswerArea.NONE


def _write_tianzi_question(
    document: object, question: Question, layout: Layout
) -> None:
    """题干是拼音、答案是汉字的田字格题（样例卷路径）：单层 3 行表，题号在最左列。"""
    syllables = _pinyin_syllables(question.stem)
    chars = _text_chars(question.answer)
    if syllables and len(syllables) == len(chars):
        groups = [
            [(syllable, char) for syllable, char in zip(syllables, chars, strict=True)]
        ]
        _write_tianzi_table(
            document, layout, groups, with_pinyin=True, number=f"{question.number}."
        )
        return
    _write_question(
        document,
        question,
        layout,
        space_before_pt=layout.question_space_before_pt,
    )


def _pinyin_syllables(stem: str) -> list[str]:
    """题干按空白拆成音节；「看拼音写词语」的题干就是一串音节（如 `chūn tiān`）。"""
    return stem.split()


def _write_question(
    document: object,
    question: Question,
    layout: Layout,
    *,
    space_before_pt: float,
    show_score: bool = False,
) -> None:
    """一道小题：题号 + 题干，选项逐条成行，紧跟作答区；题干与作答区不分页（keepNext）。

    题干固定行距 20pt（LSYE-49）：不再继承 Normal 的 1.5 倍行距，收紧题干与本题作答区
    之间的空隙；只改题干段落，选项/材料/卷头/大题标题保持各自原参数。
    同一大题内每题分值不同时（卷式规格 §3.2 第二种写法），在题干末尾标本题分。
    """
    paragraph = document.add_paragraph()  # type: ignore[attr-defined]
    paragraph.paragraph_format.space_before = Pt(space_before_pt)
    paragraph.paragraph_format.line_spacing = Pt(layout.question_line_pt)
    paragraph.paragraph_format.keep_with_next = True
    stem_text = f"{question.number}. {question.stem}"
    if show_score:
        stem_text = f"{stem_text}（{question.score:g}分）"
    ooxml.add_run(
        paragraph,
        stem_text,
        east_asia=layout.font_body,
        latin=layout.font_body_latin,
        size_pt=layout.question_size_pt,
    )
    if question.type_code == "T2" and question.pinyin_hints:
        # 「看拼音，写词语」：每个空上方印该空的拼音、下方对应田字格（卷式规格 §4 T2 / §7.2）。
        _write_pinyin_words(document, question, layout)
        return
    for option in question.options:
        _write_option(document, option, layout)
    _write_answer_area(document, question, layout, width_cm=layout.content_width_cm)


# 词与词之间的空格列宽（卷式规格 §7.2「不同词语之间用 1 个空格位」，0.3cm）。
_PINYIN_WORD_SPACER_CM = 0.3


def _pinyin_char_groups(question: Question) -> list[list[tuple[str, str]]]:
    """把一个空拆成逐字的 `(音节, 汉字)`：`lǜ tǎn` + `绿毯` → `[(lǜ, 绿), (tǎn, 毯)]`。

    LSYE-37：拼音必须写在自己那个字的田字格正上方，所以整词拼音串要按词内字符拆开，
    一个音节 = 一个拼音格 = 一个田字格。数据层（`pinyin.hints-count` / `pinyin.mismatch`）
    已保证音节数与字数一致；万一不一致，宁可让该格拼音留空，也不能把整串拼音塞进一格。
    """
    words = list(question.answer_blanks) or [
        word for word in question.answer.split("；") if word.strip()
    ]
    groups: list[list[tuple[str, str]]] = []
    for hint, word in zip(question.pinyin_hints, words, strict=False):
        syllables = hint.split()
        chars = list(word)
        if len(syllables) != len(chars):
            syllables = (syllables + [""] * len(chars))[: len(chars)]
        groups.append(list(zip(syllables, chars, strict=True)))
    return groups


def _pinyin_row_groups(
    question: Question, layout: Layout
) -> list[list[list[tuple[str, str]]]]:
    """按**版心宽度**把每一行能放下的词排出来；返回 `[[词(逐字), 词(逐字)], …]`。

    换行规则（LSYE-37，写死在这里避免版式漂移）：

    - 一个字 = 一个 1.5cm 田字格；一行最多 `⌊版心宽 ÷ 1.5cm⌋ = ⌊17.0 ÷ 1.5⌋ = 11` 格
      （11 × 1.5 = 16.5 ≤ 17.0；12 × 1.5 = 18.0 已经超版心）。
    - 词内不折行；词与词之间留 0.3cm 空格位（卷式规格 §7.2）。贪心装满：放不下下一个
      词就换行，所以非末行的行尾最多只剩「不够再放一个词」的宽度，不会出现大段空白。
    - 一个词本身比版心还宽（现有题库没有）时按整格切段续排，保证表格不超出版心。
    """
    box_cm = layout.tianzi_cell_cm * 2
    capacity_cm = layout.content_width_cm
    max_boxes = max(1, int(capacity_cm // box_cm))

    rows: list[list[list[tuple[str, str]]]] = []
    current: list[list[tuple[str, str]]] = []
    used_cm = 0.0
    pending = list(_pinyin_char_groups(question))
    while pending:
        group = pending.pop(0)
        if len(group) > max_boxes:
            pending.insert(0, group[max_boxes:])
            group = group[:max_boxes]
        width_cm = box_cm * len(group)
        gap_cm = _PINYIN_WORD_SPACER_CM if current else 0.0
        if current and used_cm + gap_cm + width_cm > capacity_cm:
            rows.append(current)
            current = []
            used_cm = 0.0
            gap_cm = 0.0
        current.append(group)
        used_cm += gap_cm + width_cm
    if current:
        rows.append(current)
    return rows


def _write_pinyin_words(document: object, question: Question, layout: Layout) -> None:
    """「看拼音，写词语」：逐字「拼音 + 田字格」，按版心宽度自动排布（LSYE-37）。

    每一行是一张**单层 3 行表**（LSYE-39 改，替代旧的「2 行表 + 每格嵌套 2×2 子表」）：
    列是每字 2 列（0.75cm × 2，拼成一个 1.5cm 田字格）+ 词间 0.3cm 空列；
    第 0 行每字合并 2 列放一个音节（12pt、居中），第 1–2 行 × 2 列组成该字的田字格。
    相邻两张表之间仍夹一个 1pt 占位段落，防 Word/WPS/LibreOffice 合并相邻表。
    """
    rows = _pinyin_row_groups(question, layout)
    for index, row in enumerate(rows):
        _write_tianzi_table(document, layout, row, with_pinyin=True)
        if index != len(rows) - 1:
            spacer = document.add_paragraph()  # type: ignore[attr-defined]
            _shrink_paragraph(spacer)
            # 同一题的多行不许被分页切开：占位段落也 keepNext 到下一行的拼音行。
            spacer.paragraph_format.keep_with_next = True


# 田字格内十字虚线的线宽（eighth pt）：0.5pt = 4（卷式规格 §7.2）；外框 0.75pt = 6。
_TIANZI_DASHED_EIGHTH_PT = 4


def _tianzi_cell_style(row_in_block: int, col_in_block: int) -> tuple[str, ...]:
    """一个字格内 2×2 小格的四边样式：外圈 single（实线）、内十字 dashed（虚线）。

    - `row_in_block` / `col_in_block` 取 0/1（字格的上/下半行、左/右半列）。
    - 每小格四边都显式写进 `tcBorders`，Word 不再依赖「继承默认边」；
      外框（top=第 0 行、bottom=第 1 行、left=第 0 列、right=第 1 列）一律 single。
    """
    return tuple(
        "dashed"
        if (
            (side == "top" and row_in_block == 1)
            or (side == "bottom" and row_in_block == 0)
            or (side == "left" and col_in_block == 1)
            or (side == "right" and col_in_block == 0)
        )
        else "single"
        for side in ("top", "left", "bottom", "right")
    )


def _write_tianzi_table(
    container: object,
    layout: Layout,
    groups: list[list[tuple[str, str]]],
    *,
    with_pinyin: bool,
    number: str | None = None,
    center: bool = False,
) -> None:
    """单层田字格表（LSYE-39）：不再用「每格一张嵌套子表」。

    - 一行 `groups`（每个词是 `[(音节, 汉字), …]`）→ 1 张表；
    - 列数 = 2 × 总字数 + 词间空列（每列 0.3cm）+ 可选题号列（0.85cm）；
    - 有拼音（`with_pinyin=True`）时 3 行：第 0 行拼音、第 1–2 行田字格；
      拼音行（LSYE-42）是**一个跨整行的单元格 + 一个段落**，音节按字格中心的居中制表位
      定位（同一段落的 run 共用一条基线，Word/WPS 都对齐）；有题号列时题号独占一格、
      拼音从题号列之后开始合并；
    - 无拼音时 2 行，直接是田字格；
    - 所有行用 `w:trHeight w:hRule="atLeast"`（不用 `exact`，Word 不再裁剪行内容/边框）；
    - 每个小格都显式写 `tcBorders` 四边：外框 `single`、内十字 `dashed`。
    """
    half_cm = layout.tianzi_cell_cm
    widths: list[float] = []
    boxes: list[tuple[int, str]] = []  # (起始列, 音节)
    column = 0
    if number is not None:
        widths.append(0.85)
        column += 1
    for group_index, group in enumerate(groups):
        if group_index:
            widths.append(_PINYIN_WORD_SPACER_CM)
            column += 1
        for syllable, _char in group:
            widths.extend([half_cm, half_cm])
            boxes.append((column, syllable))
            column += 2
    ncols = column
    if ncols == 0:
        return
    row_count = 3 if with_pinyin else 2
    grid_top = 1 if with_pinyin else 0

    table = container.add_table(rows=row_count, cols=ncols)  # type: ignore[attr-defined]
    ooxml.set_fixed_table_layout(table, widths)
    ooxml.set_table_zero_margins(table)
    ooxml.set_table_borders(table, drawn=())
    table.alignment = WD_TABLE_ALIGNMENT.CENTER if center else WD_TABLE_ALIGNMENT.LEFT

    if with_pinyin:
        ooxml.set_row_at_least_height(
            table.rows[0], _pt_to_cm(layout.pinyin_line_pt), cant_split=True
        )
    for row_index in range(grid_top, row_count):
        ooxml.set_row_at_least_height(table.rows[row_index], half_cm, cant_split=True)

    # 先把所有格子显式设成无边框 + 压扁占位段落（后面格线单元再覆盖四边）。
    for table_row in table.rows:
        for cell in table_row.cells:
            _shrink_paragraph(cell.paragraphs[0])
            ooxml.set_cell_borders(cell, drawn=())

    # 题号列（样例卷把题号排在拼音行最左列，与原版式一致）。
    if number is not None:
        number_paragraph = table.cell(0, 0).paragraphs[0]
        number_paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        number_paragraph.paragraph_format.space_before = Pt(0)
        number_paragraph.paragraph_format.space_after = Pt(0)
        number_paragraph.paragraph_format.line_spacing = Pt(layout.pinyin_line_pt)
        ooxml.add_run(
            number_paragraph,
            number,
            east_asia=layout.font_body,
            latin=layout.font_body_latin,
            size_pt=layout.question_size_pt,
        )

    # 拼音行（LSYE-42）：整个拼音行合并成一个跨整行的单元格 + 一个段落，
    # 每个音节用居中制表位定位到正下方田字格中心——同一段落里的 run 共用一条基线，
    # Word 与 WPS 都会对齐（旧版每字一个单元格，Word 会因行盒高度不同把基线画错位）。
    if with_pinyin:
        pinyin_start_col = 1 if number is not None else 0
        # 列宽换成与 `tblGrid` 完全一致的 twips，再按累计列宽算每个字格中心；
        # 累计时自然把 0.3cm 词距列、题号列都算进去，再减去拼音单元格的左偏移。
        column_twips = [Cm(width).twips for width in widths]
        pinyin_offset_twips = sum(column_twips[:pinyin_start_col])
        tab_positions = [
            int(
                round(
                    sum(column_twips[:start_col])
                    - pinyin_offset_twips
                    + (column_twips[start_col] + column_twips[start_col + 1]) / 2
                )
            )
            for start_col, _syllable in boxes
        ]

        merged = table.cell(0, pinyin_start_col).merge(table.cell(0, ncols - 1))
        merged.width = Cm(sum(widths[pinyin_start_col:]))
        for extra in list(merged.paragraphs)[1:]:
            element = extra._p
            element.getparent().remove(element)
        paragraph = merged.paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
        paragraph.paragraph_format.space_before = Pt(0)
        paragraph.paragraph_format.space_after = Pt(0)
        # 固定行距 14pt：把拼音字底压到田字格上框，同时给声调符号留出空间。
        paragraph.paragraph_format.line_spacing = Pt(layout.pinyin_line_pt)
        ooxml.set_cell_no_wrap(merged)
        ooxml.set_cell_borders(merged, drawn=())
        for position in tab_positions:
            paragraph.paragraph_format.tab_stops.add_tab_stop(
                Emu(position * 635), WD_TAB_ALIGNMENT.CENTER
            )
        # 制表位对齐的是 tab 之后的文本：每个音节前放一个 tab（n 个音节 = n 个 tab，
        # 末尾不留尾随 tab），音节之间不夹任何空格。
        for _start_col, syllable in boxes:
            ooxml.add_tab(paragraph)
            ooxml.add_run(
                paragraph,
                syllable,
                east_asia=layout.font_pinyin,
                latin=layout.font_pinyin_latin,
                size_pt=layout.pinyin_size_pt,
            )

    # 田字格：每字 2 行 × 2 列小格，逐格显式写四边（外框 single、内十字 dashed）。
    for start_col, _syllable in boxes:
        for row_in_block in (0, 1):
            for col_in_block in (0, 1):
                cell = table.cell(
                    grid_top + row_in_block, start_col + col_in_block
                )
                styles = _tianzi_cell_style(row_in_block, col_in_block)
                sides = ("top", "left", "bottom", "right")
                dashed = tuple(
                    side for side, style in zip(sides, styles, strict=True)
                    if style == "dashed"
                )
                ooxml.set_cell_borders(
                    cell,
                    drawn=sides,
                    dashed=dashed,
                    size_eighth_pt=_GRID_LINE_EIGHTH_PT,
                    dashed_size_eighth_pt=_TIANZI_DASHED_EIGHTH_PT,
                )

    # 除最后一行格子外，每行单元格段落都 keepNext，整块田字格不跨页拆开。
    for row_index in range(row_count - 1):
        for cell in table.rows[row_index].cells:
            for paragraph in cell.paragraphs:
                paragraph.paragraph_format.keep_with_next = True


def _write_option(document: object, option: str, layout: Layout) -> None:
    """选项：左缩进 2 字符、悬挂 1.5 字符（卷式规格 §6 选项行）。

    暂定：悬挂量按字号折算，等 feature 003 的选项版式校准。
    """
    paragraph = document.add_paragraph()  # type: ignore[attr-defined]
    paragraph.paragraph_format.left_indent = Pt(layout.question_size_pt * 2)
    paragraph.paragraph_format.first_line_indent = Pt(layout.question_size_pt * -1.5)
    paragraph.paragraph_format.line_spacing = Pt(22)
    ooxml.add_run(
        paragraph,
        option,
        east_asia=layout.font_body,
        latin=layout.font_body_latin,
        size_pt=layout.question_size_pt,
    )


def _write_answer_area(
    container: object,
    question: Question,
    layout: Layout,
    *,
    width_cm: float,
    center: bool = False,
) -> None:
    """按 `answer_area` 画作答区；`container` 可以是文档，也可以是表格单元格。"""
    area = question.answer_area
    if area is AnswerArea.NONE:
        return
    if area is AnswerArea.LINE:
        _add_answer_lines(
            container,
            layout,
            count=_answer_line_count(question),
            width_cm=width_cm,
        )
        return
    if area is AnswerArea.TIANZIGE:
        # 田字格数量：T1 抄写题按含标点格数；其余题型沿用答案字数口径。
        boxes = tianzi_box_count(question.answer, type_code=question.type_code)
        _add_tianzige(container, boxes, layout, center=center)
        return
    if area is AnswerArea.PINYIN_GRID:
        _add_pinyin_grid(
            container,
            layout,
            width_cm=min(layout.pinyin_width_cm, width_cm),
            center=center,
        )
        return
    if area is AnswerArea.ESSAY_GRID:
        _add_essay_grid(container, layout)
        return
    raise UnsupportedAnswerAreaError(
        f"第 {question.number} 题的作答区「{area_label(area)}」还没实现：本 feature 只渲染"
        "答题横线、田字格、四线三格；米字格留待后续。"
    )


def _text_chars(text: str) -> list[str]:
    """答案里的字（忽略空白与标点），用来决定留几个田字格。

    「琴弦；巍巍」里的分号是分隔符，不是要写的字，不能给它留格。
    """
    return [
        char
        for char in text
        if not char.isspace() and not unicodedata.category(char).startswith("P")
    ]


def _text_length(text: str) -> int:
    """统计答案里的字数，用来决定留几个田字格。"""
    return max(1, len(_text_chars(text)))


def tianzi_box_count(answer: str, *, type_code: str = "") -> int:
    """田字格作答区的格数：T1 抄写题汉字与标点各占 1 格，其余题型沿用旧口径。

    T1 的答案是一整句要抄写的句子，标点也要写在格子里，所以按去空白后的逐字符
    计数；T2/T3 等既有题型仍按 `_text_length`（忽略空白与标点）计格，不改变语义。
    """
    if type_code == "T1":
        return max(1, sum(1 for char in answer if not char.isspace()))
    return _text_length(answer)


def _answer_line_count(question: Question) -> int:
    """答题横线行数：⌈答案字数 ÷ 36⌉，1–3 行，简答题最少 2 行（卷式规格 §7.1 / §4）。

    §7.1「整行作答区行数 = ⌈预估答案字数 ÷ 36⌉（12pt 宋体、17cm 版心约 40 字/行，
    取 36 留余量），最少 2 行」。LSYE-36 前渲染器固定只画 1 行，学生没地方写；
    这里按答案长度给足 2–3 行（阅读/简答类下限 2 行，短默写仍可 1 行）。
    """
    text = "".join(char for char in question.answer if not char.isspace())
    lines = max(1, min(3, -(-len(text) // 36)))
    if question.type_code in _SHORT_ANSWER_TYPES:
        lines = max(2, lines)
    return min(3, lines)


# 卷式规格 §4 要求「括号、横线 2–3 行」的简答类题型。
_SHORT_ANSWER_TYPES = frozenset({"T11", "T12", "T13", "T14", "T15"})


def _add_answer_lines(
    container: object, layout: Layout, *, count: int = 1, width_cm: float | None = None
) -> None:
    """答题横线：一张单列表格，逐行一个 `w:tr`，每行只画下边框（ADR 0001 §8.2）。

    「不用下划线空格串」的原因见 §7.1；多行时相邻行的下边框就是连续横线，
    行高 0.9cm 最小行高（`w:trHeight w:hRule="atLeast"`，LSYE-41），行间不叠加间距。
    """
    width = layout.content_width_cm if width_cm is None else width_cm
    line_table = container.add_table(rows=count, cols=1)  # type: ignore[attr-defined]
    ooxml.set_fixed_table_layout(line_table, [width])
    ooxml.set_table_borders(line_table, drawn=())
    for row in line_table.rows:
        ooxml.set_row_at_least_height(row, layout.answer_line_cm, cant_split=True)
        cell = row.cells[0]
        _shrink_paragraph(cell.paragraphs[0])
        ooxml.set_cell_borders(
            cell, drawn=("bottom",), size_eighth_pt=_GRID_LINE_EIGHTH_PT
        )
    # 作答区整块跟着题干走：除最后一行外，每行的段落都 keepNext 到下一行，
    # 避免「题干在上一页、作答横线在下一页」被分页切开（§8 分页规则 2）。
    for row in line_table.rows[:-1]:
        for cell in row.cells:
            cell.paragraphs[0].paragraph_format.keep_with_next = True


def _add_tianzige(
    container: object, boxes: int, layout: Layout, *, center: bool = False
) -> None:
    """田字格：单层表格，每字 2 行 × 2 列小格；外框 single、内十字 dashed，无对角线。

    多个字时按单行单层表横排，一行最多 `tianzi_max_per_row` 个（且不超过版心能放下的格数），
    超出就换行——否则一整排会顶出版心（卷式规格 §7.2）。LSYE-39 起不再嵌套子表。
    """
    grid_cm = layout.tianzi_cell_cm * 2
    max_by_width = max(1, int(layout.content_width_cm // grid_cm))
    per_row = max(1, min(layout.tianzi_max_per_row, max_by_width))
    remaining = boxes
    while remaining > 0:
        count = min(per_row, remaining)
        remaining -= count
        groups = [[("", "") for _ in range(count)]]
        _write_tianzi_table(
            container, layout, groups, with_pinyin=False, center=center
        )


def _add_pinyin_grid(
    container: object,
    layout: Layout,
    *,
    width_cm: float,
    center: bool = False,
) -> None:
    """四线三格：4 行等高、3 段等距的拼音格（ADR 0001 §8.2 的 0.40cm 规格）。"""
    grid = container.add_table(rows=4, cols=1)  # type: ignore[attr-defined]
    ooxml.set_fixed_table_layout(grid, [width_cm])
    ooxml.set_table_zero_margins(grid)
    if center:
        grid.alignment = WD_TABLE_ALIGNMENT.CENTER
    # 只画上边框与 3 条内线：4 条横线、3 段等距；不画左右与下边框。
    ooxml.set_table_borders(
        grid, drawn=("top", "insideH"), size_eighth_pt=_GRID_LINE_EIGHTH_PT
    )
    grid_rows = list(grid.rows)
    for row_index, grid_row in enumerate(grid_rows):
        ooxml.set_row_at_least_height(grid_row, layout.pinyin_row_cm, cant_split=True)
        cell = grid_row.cells[0]
        _shrink_paragraph(cell.paragraphs[0])
        # 单元格级也显式写四边：第 0 行 top、前三行 bottom 为实线，其余 none。
        drawn = tuple(
            side
            for side, visible in (
                ("top", row_index == 0),
                ("bottom", row_index < len(grid_rows) - 1),
            )
            if visible
        )
        ooxml.set_cell_borders(
            cell, drawn=drawn, size_eighth_pt=_GRID_LINE_EIGHTH_PT
        )


def _add_essay_grid(container: object, layout: Layout) -> None:
    """作文格（卷式规格 §7.5）：20 列 × 19 行，0.8cm 单格，0.5pt 全边框，格内无十字。

    整块不被分页切断：每行 `cantSplit`，且除最后一行外每个单元格段落都 `keepNext`，
    让 Word/WPS 把整块（连同题干与题目留白）推到下一页，而不是从中间切开。
    格上方留 2 行（48pt）写题目（§7.5「习作标题行」）。
    """
    for _ in range(layout.essay_title_lines):
        blank = container.add_paragraph()  # type: ignore[attr-defined]
        blank.paragraph_format.space_before = Pt(0)
        blank.paragraph_format.space_after = Pt(0)
        blank.paragraph_format.line_spacing = Pt(layout.essay_title_line_pt)
        blank.paragraph_format.keep_with_next = True

    grid = container.add_table(  # type: ignore[attr-defined]
        rows=layout.essay_rows, cols=layout.essay_columns
    )
    ooxml.set_fixed_table_layout(grid, [layout.essay_cell_cm] * layout.essay_columns)
    ooxml.set_table_zero_margins(grid)
    # 全边框、格内无十字：每个 0.8cm 单元格就是一个格子，不需要田字格那种内部分线。
    ooxml.set_table_borders(
        grid, drawn=ooxml.BORDER_SIDES, size_eighth_pt=layout.essay_line_eighth_pt
    )
    grid.alignment = WD_TABLE_ALIGNMENT.CENTER

    last_index = len(grid.rows) - 1
    for index, row in enumerate(grid.rows):
        ooxml.set_row_at_least_height(row, layout.essay_cell_cm, cant_split=True)
        for cell in row.cells:
            _shrink_paragraph(cell.paragraphs[0])
            ooxml.set_cell_borders(
                cell,
                drawn=_CELL_BORDER_SIDES,
                size_eighth_pt=layout.essay_line_eighth_pt,
            )
            if index != last_index:
                cell.paragraphs[0].paragraph_format.keep_with_next = True


def _shrink_paragraph(paragraph: object) -> None:
    """把占位段落压到约 1 磅高（固定行高下基本不占空间）。"""
    paragraph.paragraph_format.space_before = Pt(0)  # type: ignore[attr-defined]
    paragraph.paragraph_format.space_after = Pt(0)  # type: ignore[attr-defined]
    paragraph.paragraph_format.line_spacing = Pt(1)  # type: ignore[attr-defined]
    p_pr = paragraph._p.get_or_add_pPr()  # type: ignore[attr-defined]
    r_pr = p_pr.find(qn("w:rPr"))
    if r_pr is None:
        r_pr = OxmlElement("w:rPr")
        p_pr.insert_element_before(r_pr, "w:sectPr", "w:pPrChange")
    for tag in ("w:sz", "w:szCs"):
        element = OxmlElement(tag)
        element.set(qn("w:val"), "2")
        r_pr.append(element)


def _footer_grade(grade: str) -> str:
    """从 Paper.grade（如「六年级上册」）取页脚用的「{年级}」；取不到就原样使用。"""
    text = grade.strip()
    match = re.match(r"^(.+?年级)", text)
    return match.group(1) if match else text


def _write_footer(document: object, paper: Paper, layout: Layout) -> None:
    """页脚居中「{年级}语文 第 X 页 （共 Y 页）」（卷式规格 §8），页码用域自动更新。"""
    page_section = document.sections[0]  # type: ignore[attr-defined]
    footer = page_section.footer
    footer.is_linked_to_previous = False
    paragraph = footer.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_before = Pt(0)
    paragraph.paragraph_format.space_after = Pt(0)

    font = {
        "east_asia": layout.font_pinyin,
        "latin": layout.font_pinyin_latin,
        "size_pt": layout.footer_size_pt,
    }
    ooxml.add_run(paragraph, f"{_footer_grade(paper.grade)}语文 第 ", **font)
    ooxml.add_field(paragraph, "PAGE", **font)
    ooxml.add_run(paragraph, " 页 （共 ", **font)
    ooxml.add_field(paragraph, "NUMPAGES", **font)
    ooxml.add_run(paragraph, " 页）", **font)
