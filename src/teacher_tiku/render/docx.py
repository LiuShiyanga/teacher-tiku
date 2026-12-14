"""Paper → `.docx` 渲染。

这是仓库里唯一允许接触 OOXML 的地方（AGENTS.md 硬规则 1）：本包直接用
python-docx 与 lxml 组装 `w:*` 元素；其他业务代码只看到 `Paper` 数据。

生成过程是纯函数：同一份 `Paper` + 同一份 `Layout` → 文本内容相同的 `.docx`
（不写时间戳、不联网、不调 LLM，spec FR-005）。
"""

from __future__ import annotations

import io
import unicodedata
import zipfile
from pathlib import Path

from docx import Document
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

from teacher_tiku.models.paper import (
    AnswerArea,
    Paper,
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

# 卷头「班级：____ 姓名：____ 学号：____」的列宽（暂定）：标签 + 横线交替。
_IDENTITY_WIDTHS_CM = (2.0, 3.2, 2.0, 3.2, 2.0, 3.2)
_IDENTITY_ROW_CM = 0.8

# 田字格、四线三格、答题横线的线宽（eighth pt）：0.75pt，打印后可见且不糊。
_GRID_LINE_EIGHTH_PT = 6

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
    - 答案解析版不在本 feature 范围内；同一份 `Paper` 后续可复用本入口。
    """
    unsupported = unsupported_questions(paper)
    if unsupported:
        raise UnsupportedAnswerAreaError(format_unsupported(unsupported))

    document = Document()
    _configure_document(document, layout)
    _write_seal_line(document, paper, layout)
    _write_header(document, paper, layout)
    for paper_section in paper.sections:
        _write_section(document, paper_section, layout)
    _write_footer(document, layout)
    # Word 要求正文以段落收尾；这道空段落也让「最后一题」的表格不顶到分节符。
    document.add_paragraph()

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    _save_deterministic(document, target)
    return target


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


def _write_header(document: object, paper: Paper, layout: Layout) -> None:
    """卷头：标题居中、年级册次与单元、班级姓名学号、样例提示。"""
    title = document.add_paragraph()  # type: ignore[attr-defined]
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_after = Pt(2)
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
    subtitle.paragraph_format.space_after = Pt(6)
    ooxml.add_run(
        subtitle,
        f"{paper.grade}　{paper.unit}",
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
        ooxml.set_row_exact_height(row, layout.score_box_row_cm, cant_split=True)
        for column_index, text in enumerate(texts):
            cell = row.cells[column_index]
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            paragraph = cell.paragraphs[0]
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.paragraph_format.space_before = Pt(0)
            paragraph.paragraph_format.space_after = Pt(0)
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
    ooxml.set_row_exact_height(row, _IDENTITY_ROW_CM, cant_split=True)

    for index, label in enumerate(("班级：", "姓名：", "学号：")):
        label_cell = row.cells[index * 2]
        label_cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.BOTTOM
        ooxml.add_run(
            label_cell.paragraphs[0],
            label,
            east_asia=layout.font_body,
            latin=layout.font_body_latin,
            size_pt=layout.instruction_size_pt,
        )
        blank_cell = row.cells[index * 2 + 1]
        blank_cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.BOTTOM
        ooxml.set_cell_borders(
            blank_cell, drawn=("bottom",), size_eighth_pt=_GRID_LINE_EIGHTH_PT
        )


def _write_section(
    document: object, paper_section: PaperSection, layout: Layout
) -> None:
    """一个大题：序号 + 名称（加粗、固定段前段后）+ 指导语。"""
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

    if _is_compact(paper_section, layout):
        _write_compact_questions(document, paper_section.questions, layout)
        return

    materials_by_id = {material.id: material for material in paper_section.materials}
    printed_materials: set[str] = set()
    previous_has_area = False
    for question in paper_section.questions:
        material_id = question.material_id
        if material_id and material_id not in printed_materials:
            material = materials_by_id.get(material_id)
            if material is None:  # pragma: no cover - PaperSection 模型已拦住悬空 id
                raise ValueError(
                    f"第 {question.number} 题引用的材料 {material_id} 不在本部分 materials 里。"
                )
            _write_material(document, material, layout)
            printed_materials.add(material_id)
        _write_question(
            document,
            question,
            layout,
            space_before_pt=(
                layout.answer_space_after_pt
                if previous_has_area
                else layout.question_space_before_pt
            ),
        )
        previous_has_area = question.answer_area is not AnswerArea.NONE


def _write_material(document: object, material: PaperMaterial, layout: Layout) -> None:
    """阅读材料：标题加粗、正文首行缩进 2 字符（卷式规格 §6）。

    材料正文与它的第一道小题**不得跨页分离**：这里每个材料段落都 `keepNext`，
    下一段就是小题题干（题干本身也 `keepNext` 到作答区），形成一条不能被分页切开的链。
    中文标点/生僻字靠 `w:rFonts/@w:eastAsia` 指定宋体，不用文本框、不改字符。
    """
    if material.title:
        title = document.add_paragraph()  # type: ignore[attr-defined]
        title.paragraph_format.space_before = Pt(layout.material_title_space_before_pt)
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


def _is_compact(paper_section: PaperSection, layout: Layout) -> bool:
    """田字格 / 四线三格这类小作答区，一行放多题，避免「一行只放一题、整页空白」。

    带 `pinyin_hints` 的 T2 不并排：它要按「拼音 + 田字格」占满一行（一行最多 8 格），
    塞进 1/3 版心会顶出格子（LSYE-36）。
    """
    return (
        layout.compact_columns > 1
        and len(paper_section.questions) > 1
        and all(q.answer_area in _COMPACT_AREAS for q in paper_section.questions)
        and not any(q.type_code == "T2" and q.pinyin_hints for q in paper_section.questions)
    )


def _write_compact_questions(
    document: object, questions: list[Question], layout: Layout
) -> None:
    """把同一大题的多个小题并排放进一张无边框表格：每格一题（题干 + 作答区）。"""
    columns = min(layout.compact_columns, len(questions))
    rows = -(-len(questions) // columns)
    cell_width_cm = layout.content_width_cm / columns

    table = document.add_table(rows=rows, cols=columns)  # type: ignore[attr-defined]
    ooxml.set_fixed_table_layout(table, [cell_width_cm] * columns)
    ooxml.set_table_zero_margins(table)
    ooxml.set_table_borders(table, drawn=())
    for table_row in table.rows:
        ooxml.set_row_cant_split(table_row)

    for index, question in enumerate(questions):
        cell = table.cell(index // columns, index % columns)
        syllables = _pinyin_syllables(question.stem)
        if question.answer_area is AnswerArea.TIANZIGE and len(
            syllables
        ) == _text_length(question.answer):
            # 拼音逐音节对准田字格（owner 2026-12-11：拼音要在田字格正上方）。
            _write_pinyin_over_tianzige(cell, question, syllables, layout)
            continue
        paragraph = cell.paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.space_before = Pt(0)
        paragraph.paragraph_format.space_after = Pt(0)
        ooxml.add_run(
            paragraph,
            f"{question.number}. {question.stem}",
            east_asia=layout.font_body,
            latin=layout.font_body_latin,
            size_pt=layout.question_size_pt,
        )
        _write_answer_area(
            cell,
            question,
            layout,
            width_cm=cell_width_cm - 0.2,
            center=True,
        )


def _pinyin_syllables(stem: str) -> list[str]:
    """题干按空白拆成音节；「看拼音写词语」的题干就是一串音节（如 `chūn tiān`）。"""
    return stem.split()


def _write_pinyin_over_tianzige(
    cell: object, question: Question, syllables: list[str], layout: Layout
) -> None:
    """题号 + 音节行 + 田字格行。

    音节与田字格用同一组列宽，保证每个音节正好落在对应田字格的正上方
    （owner 2026-12-11 修正：之前音节行左对齐、田字格居中，看起来错位）。
    """
    box_cm = layout.tianzi_cell_cm * 2
    number_cm = 0.85
    widths = [number_cm, *[box_cm] * len(syllables)]

    _clear_cell_paragraphs(cell)
    block = cell.add_table(rows=2, cols=len(syllables) + 1)
    ooxml.set_fixed_table_layout(block, widths)
    ooxml.set_table_zero_margins(block)
    ooxml.set_table_borders(block, drawn=())
    block.alignment = WD_TABLE_ALIGNMENT.CENTER

    number_paragraph = block.cell(0, 0).paragraphs[0]
    number_paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    number_paragraph.paragraph_format.space_before = Pt(0)
    number_paragraph.paragraph_format.space_after = Pt(0)
    number_paragraph.paragraph_format.line_spacing = Pt(layout.pinyin_line_pt)
    ooxml.add_run(
        number_paragraph,
        f"{question.number}.",
        east_asia=layout.font_body,
        latin=layout.font_body_latin,
        size_pt=layout.question_size_pt,
    )

    for column, syllable in enumerate(syllables, start=1):
        paragraph = block.cell(0, column).paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.space_before = Pt(0)
        paragraph.paragraph_format.space_after = Pt(0)
        # 固定行高：把拼音字底压到田字格上框，同时给声调符号留出空间。
        paragraph.paragraph_format.line_spacing = Pt(layout.pinyin_line_pt)
        ooxml.set_cell_no_wrap(block.cell(0, column))
        ooxml.add_run(
            paragraph,
            syllable,
            east_asia=layout.font_body,
            latin=layout.font_body_latin,
            size_pt=layout.pinyin_size_pt,
        )

    ooxml.set_row_exact_height(
        block.rows[0], _pt_to_cm(layout.pinyin_line_pt), cant_split=True
    )
    ooxml.set_row_exact_height(block.rows[1], box_cm, cant_split=True)
    for column in range(1, len(syllables) + 1):
        _add_grid_in_cell(block.cell(1, column), layout)
    _shrink_paragraph(cell.paragraphs[-1])


def _write_question(
    document: object, question: Question, layout: Layout, *, space_before_pt: float
) -> None:
    """一道小题：题号 + 题干，选项逐条成行，紧跟作答区；题干与作答区不分页（keepNext）。"""
    paragraph = document.add_paragraph()  # type: ignore[attr-defined]
    paragraph.paragraph_format.space_before = Pt(space_before_pt)
    paragraph.paragraph_format.keep_with_next = True
    ooxml.add_run(
        paragraph,
        f"{question.number}. {question.stem}",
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

    每一行是一张两行表：第 0 行放拼音（一个音节一列、居中、12pt），第 1 行放**同一个
    字**的田字格；两行的列宽都是 1.5cm，所以拼音天然落在自己那个格的正上方。词与词之间
    插一个 0.3cm 的空列（卷式规格 §7.2）。

    相邻两张表之间只夹一个 1pt 高的占位段落——Word/WPS/LibreOffice 会把紧挨着的两张表
    合并、改写后一张的列宽，这个段落是防合并的最小代价，不用空行撑版面。
    """
    rows = _pinyin_row_groups(question, layout)
    for index, row in enumerate(rows):
        _write_pinyin_grid_row(document, row, layout)
        if index != len(rows) - 1:
            spacer = document.add_paragraph()  # type: ignore[attr-defined]
            _shrink_paragraph(spacer)
            # 同一题的多行不许被分页切开：占位段落也 keepNext 到下一行的拼音行。
            spacer.paragraph_format.keep_with_next = True


def _write_pinyin_grid_row(
    document: object, row_groups: list[list[tuple[str, str]]], layout: Layout
) -> None:
    """写一行「拼音 + 田字格」：拼音列与词间空格列 + 每字一列（列宽 1.5cm）。"""
    box_cm = layout.tianzi_cell_cm * 2
    widths: list[float] = []
    for index, group in enumerate(row_groups):
        if index:
            widths.append(_PINYIN_WORD_SPACER_CM)
        widths.extend([box_cm] * len(group))

    block = document.add_table(rows=2, cols=len(widths))  # type: ignore[attr-defined]
    ooxml.set_fixed_table_layout(block, widths)
    ooxml.set_table_zero_margins(block)
    ooxml.set_table_borders(block, drawn=())
    block.alignment = WD_TABLE_ALIGNMENT.LEFT
    ooxml.set_row_exact_height(
        block.rows[0], _pt_to_cm(layout.pinyin_line_pt), cant_split=True
    )
    ooxml.set_row_exact_height(block.rows[1], box_cm, cant_split=True)

    column = 0
    for index, group in enumerate(row_groups):
        if index:
            _empty_cell(block.cell(0, column))
            _empty_cell(block.cell(1, column))
            column += 1
        for syllable, _char in group:
            paragraph = block.cell(0, column).paragraphs[0]
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.paragraph_format.space_before = Pt(0)
            paragraph.paragraph_format.space_after = Pt(0)
            # 固定行高：把拼音字底压到田字格上框，同时给声调符号留出空间。
            paragraph.paragraph_format.line_spacing = Pt(layout.pinyin_line_pt)
            ooxml.set_cell_no_wrap(block.cell(0, column))
            ooxml.add_run(
                paragraph,
                syllable,
                east_asia=layout.font_pinyin,
                latin=layout.font_pinyin_latin,
                size_pt=layout.pinyin_size_pt,
            )
            _add_grid_in_cell(block.cell(1, column), layout)
            column += 1

    # 拼音行不许和下方田字格分页（题干也 keepNext 到拼音行）。
    for cell in block.rows[0].cells:
        cell.paragraphs[0].paragraph_format.keep_with_next = True


def _empty_cell(cell: object) -> None:
    """词间 0.3cm 的空列：只放一个压到 1pt 的占位段落。"""
    _shrink_paragraph(cell.paragraphs[0])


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
        # 田字格数量 = 答案字数：卷面按答案长度留格（“看拼音写词语”的常规版式）。
        _add_tianzige(container, _text_length(question.answer), layout, center=center)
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


def _text_length(text: str) -> int:
    """统计答案里的字（忽略空白与标点），用来决定留几个田字格。

    「琴弦；巍巍」里的分号是分隔符，不是要写的字，不能给它留格。
    """
    counted = [
        char
        for char in text
        if not char.isspace() and not unicodedata.category(char).startswith("P")
    ]
    return max(1, len(counted))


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
    行高 0.9cm 固定（`w:trHeight w:hRule="exact"`），行间不叠加间距。
    """
    width = layout.content_width_cm if width_cm is None else width_cm
    line_table = container.add_table(rows=count, cols=1)  # type: ignore[attr-defined]
    ooxml.set_fixed_table_layout(line_table, [width])
    ooxml.set_table_borders(line_table, drawn=())
    for row in line_table.rows:
        ooxml.set_row_exact_height(row, layout.answer_line_cm, cant_split=True)
        ooxml.set_cell_borders(
            row.cells[0], drawn=("bottom",), size_eighth_pt=_GRID_LINE_EIGHTH_PT
        )
    # 作答区整块跟着题干走：除最后一行外，每行的段落都 keepNext 到下一行，
    # 避免「题干在上一页、作答横线在下一页」被分页切开（§8 分页规则 2）。
    for row in line_table.rows[:-1]:
        for cell in row.cells:
            cell.paragraphs[0].paragraph_format.keep_with_next = True


def _add_tianzige(
    container: object, boxes: int, layout: Layout, *, center: bool = False
) -> None:
    """田字格：外框实线 + 居中十字虚线（2×2 表格 + insideH/insideV），不得有对角线。

    多个字时用一层无边框表格横排田字格；一行最多 `tianzi_max_per_row` 个（卷式规格 §7.2），
    超出就换行——否则一整排会顶出版心（6 个词 12 个字 = 18cm > 17cm 版心）。
    """
    grid_cm = layout.tianzi_cell_cm * 2
    per_row = max(1, layout.tianzi_max_per_row)
    remaining = boxes
    while remaining > 0:
        count = min(per_row, remaining)
        remaining -= count
        outer = container.add_table(rows=1, cols=count)  # type: ignore[attr-defined]
        ooxml.set_fixed_table_layout(outer, [grid_cm] * count)
        ooxml.set_table_zero_margins(outer)
        ooxml.set_table_borders(outer, drawn=())
        if center:
            outer.alignment = WD_TABLE_ALIGNMENT.CENTER
        ooxml.set_row_exact_height(outer.rows[0], grid_cm, cant_split=True)

        for outer_cell in outer.rows[0].cells:
            _add_grid_in_cell(outer_cell, layout)


def _add_grid_in_cell(cell: object, layout: Layout) -> None:
    """在一个单元格里放一个 2×2 田字格：外框实线、中间十字虚线、无对角线。"""
    _clear_cell_paragraphs(cell)
    grid = cell.add_table(rows=2, cols=2)  # type: ignore[attr-defined]
    ooxml.set_fixed_table_layout(grid, [layout.tianzi_cell_cm, layout.tianzi_cell_cm])
    ooxml.set_table_zero_margins(grid)
    # 外框实线、中间十字虚线（owner 2026-12-11 要求）。
    ooxml.set_table_borders(
        grid,
        dashed=("insideH", "insideV"),
        size_eighth_pt=_GRID_LINE_EIGHTH_PT,
    )
    for grid_row in grid.rows:
        ooxml.set_row_exact_height(grid_row, layout.tianzi_cell_cm, cant_split=True)
    # Word 要求单元格最后是一个段落；缩到最小，避免把 1.5cm 的格撑高。
    _shrink_paragraph(cell.paragraphs[-1])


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
    for grid_row in grid.rows:
        ooxml.set_row_exact_height(grid_row, layout.pinyin_row_cm, cant_split=True)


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
        ooxml.set_row_exact_height(row, layout.essay_cell_cm, cant_split=True)
        if index == last_index:
            continue
        for cell in row.cells:
            cell.paragraphs[0].paragraph_format.keep_with_next = True


def _clear_cell_paragraphs(cell: object) -> None:
    """删掉单元格里已有的空段落（嵌套表格前不需要它）。"""
    for paragraph in list(cell.paragraphs):  # type: ignore[attr-defined]
        if paragraph.text:
            continue
        element = paragraph._p
        element.getparent().remove(element)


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


def _write_footer(document: object, layout: Layout) -> None:
    """页脚居中「第 X 页 共 Y 页」，X/Y 用 PAGE / NUMPAGES 域，重排后自动更新。"""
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
    ooxml.add_run(paragraph, "第 ", **font)
    ooxml.add_field(paragraph, "PAGE", **font)
    ooxml.add_run(paragraph, " 页 共 ", **font)
    ooxml.add_field(paragraph, "NUMPAGES", **font)
    ooxml.add_run(paragraph, " 页", **font)
