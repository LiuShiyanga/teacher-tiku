"""LSYE-38：密封线（文本框唯一例外）+ 三项版式口径的结构验收。

先写失败测试再实现（constitution 原则 I）：实现前本文件应全红，不删断言、不放宽。

- **密封线形态**：锚定到页面、无边框/无填充、`vert270` 竖排的文本框，放在页面最左侧
  0.8cm 密封带里；挂在页眉段落上，所以每一页都有且只有 1 条。
- **唯一例外**：整包 `.docx` 里除密封线那 1 处外不得出现 `w:drawing` / `wps:txbx`；
  源码里构造 `w:drawing` 的也只有 `render/ooxml.py` 里那一个密封线小工具。
- **不挤窄正文**：开/关密封线渲染出的页面尺寸、页边距、每张表的列宽总和必须完全一致
  （版心宽 twips 不变）。
- **不掺题库数据**：文本框里只允许出现写死的提示语（学校/班级/姓名/学号/密封线内不要答题）。
- **确定性**：同一份 `Paper` 两次渲染 sha256 一致。
- **文档口径**：`docs/卷式规格.md` §2/§5/§7 与 `specs/004-paper-layout/plan.md` 记录本轮
  三项定稿（密封线例外 / T13 暂定 2–12 / 作文格 460 格 20×23）。

视觉与实物打印仍由产品主人按 ADR 0001 §8.3 在 Word/WPS 里验收：本文件不做打印断言。
"""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import zipfile
from dataclasses import replace
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from teacher_tiku.assembly.paper import build_paper
from teacher_tiku.models.enums import PaperType
from teacher_tiku.models.paper import Paper
from teacher_tiku.render.docx import render_paper
from teacher_tiku.render.layout import DEFAULT_LAYOUT
from tests.test_helpers import REPO_ROOT

SRC = REPO_ROOT / "src"

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
WPS = "{http://schemas.microsoft.com/office/word/2010/wordprocessingShape}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"

# 卷式规格 §1 / §2：A4 宽 21cm、左页边距 2.0cm、密封带 0.8cm；1cm = 566.929 twips。
TWIPS_PER_CM = 566.929
EMU_PER_CM = 360000

SEAL_NOTICE = "密封线内不要答题"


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


def _parts(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _xml_parts(parts: dict[str, bytes]) -> dict[str, bytes]:
    return {name: data for name, data in parts.items() if name.endswith(".xml")}


def _header_names(parts: dict[str, bytes]) -> list[str]:
    return sorted(name for name in parts if name.startswith("word/header"))


def _drawings(parts: dict[str, bytes]) -> list[tuple[str, object]]:
    """整包里的每一个 `w:drawing`（正文、页眉、页脚都算），带所在部件名。"""
    found: list[tuple[str, object]] = []
    for name, data in sorted(_xml_parts(parts).items()):
        for drawing in ET.fromstring(data).iter(f"{W}drawing"):
            found.append((name, drawing))
    return found


def _text_boxes(parts: dict[str, bytes]) -> list[tuple[str, object]]:
    """整包里的每一个 `wps:txbx`（文本框）。"""
    found: list[tuple[str, object]] = []
    for name, data in sorted(_xml_parts(parts).items()):
        for box in ET.fromstring(data).iter(f"{WPS}txbx"):
            found.append((name, box))
    return found


def _seal_text(drawing: object) -> str:
    return "".join(node.text or "" for node in drawing.iter(f"{W}t"))


def _geometry(parts: dict[str, bytes]) -> tuple:
    """页面尺寸 + 页边距 + 所有表格的列宽总和：用来证明密封线没有挤窄正文。"""
    root = ET.fromstring(parts["word/document.xml"])
    body = root.find(f"{W}body")
    assert body is not None
    section = body.find(f"{W}sectPr")
    assert section is not None
    page = section.find(f"{W}pgSz")
    margin = section.find(f"{W}pgMar")
    assert page is not None and margin is not None
    grids = [
        sum(int(column.get(f"{W}w", "0")) for column in grid.findall(f"{W}gridCol"))
        for grid in body.iter(f"{W}tblGrid")
    ]
    return (
        dict(page.attrib),
        dict(margin.attrib),
        grids,
        len(list(body)),
    )


# ---------------------------------------------------------------- 每页都有


def test_midterm_renders_one_seal_box_used_by_every_page(repo, tmp_path: Path) -> None:
    """期中卷每页都有 1 条密封线：唯一的页眉里只有 1 个页面锚定文本框，正文里 0 个。

    结构上能证明的是「整篇只有 default 页眉、该页眉里只有 1 个锚定页面的文本框」，
    Word/WPS/LibreOffice 会把页眉内容画到每一页。逐页数量由
    `test_every_rendered_page_carries_the_seal_line` 用转出的 PDF 实际数（本机跑）。
    """
    parts = _parts(render_paper(_midterm(repo), tmp_path / "midterm.docx"))

    headers = _header_names(parts)
    assert len(headers) == 1, (
        f"密封线要挂在唯一的页眉上才能每页重复，实测页眉 {headers}"
    )

    boxes = _text_boxes(parts)
    assert [name for name, _ in boxes] == [headers[0]], (
        f"整包只允许 1 个密封线文本框（在页眉里），实测 {[name for name, _ in boxes]}"
    )

    document = ET.fromstring(parts["word/document.xml"])
    section = document.find(f"{W}body/{W}sectPr")
    assert section is not None
    references = section.findall(f"{W}headerReference")
    assert [reference.get(f"{W}type") for reference in references] == ["default"], (
        "整篇只设 default 页眉（不设首页/偶数页不同），否则会有页面漏掉密封线"
    )
    assert section.find(f"{W}titlePg") is None, "首页不同会漏掉第 1 页的密封线"
    assert not list(document.iter(f"{W}drawing")), "正文里不得出现任何浮动对象"


def _pdftotext() -> str | None:
    return shutil.which("pdftotext")


def _soffice() -> str | None:
    for name in ("soffice", "soffice.com", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _pdf_pages(pdf: Path, *options: str) -> list[str]:
    """用 pdftotext 抽出逐页文本（`\\f` 分页）；显式 `-enc UTF-8`，避免 Windows 控制台代码页。"""
    completed = subprocess.run(
        [_pdftotext() or "pdftotext", "-enc", "UTF-8", *options, str(pdf), "-"],
        capture_output=True,
        check=True,
    )
    text = completed.stdout.decode("utf-8", "replace")
    return [page for page in text.split("\f") if page.strip()]


def _seal_pdf(repo, tmp_path: Path) -> Path:
    """渲染期中卷并转成 PDF；没有 LibreOffice / 转换失败就跳过（CI 不装 LO）。

    转换直接在本测试自己的临时目录里做（profile 也在里面），不依赖 `web/pdf.py` 的
    预览转换：那条路径是给界面用的近似预览，且缺 LO 时在 Linux 上会抛 TypeError。
    """
    soffice, pdftotext = _soffice(), _pdftotext()
    if soffice is None or pdftotext is None:
        pytest.skip(
            "没有 LibreOffice / pdftotext：逐页检查只在有桌面工具的机器上验证（CI 不装）"
        )

    docx = render_paper(_midterm(repo), tmp_path / "midterm.docx")
    pdf = tmp_path / "midterm.pdf"
    command = [
        soffice,
        "--headless",
        "--norestore",
        f"-env:UserInstallation={(tmp_path / 'lo-profile').resolve().as_uri()}",
        "--convert-to",
        "pdf",
        "--outdir",
        str(tmp_path),
        str(docx.resolve()),
    ]
    try:
        completed = subprocess.run(
            command,
            cwd=str(tmp_path),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=180,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        pytest.skip("LibreOffice 起不来：逐页检查只在能转 PDF 的机器上验证")
    if completed.returncode != 0 or not pdf.is_file():
        pytest.skip("LibreOffice 转换失败：逐页检查只在能转 PDF 的机器上验证")
    return pdf


def test_every_rendered_page_carries_the_seal_line(repo, tmp_path: Path) -> None:
    """逐页数：PDF 页数 == 密封线出现次数，且每页正好 1 次。

    「每页 1 个」只能靠真实分页验证：docx 里 1 个页眉锚定文本框，分页由 Word/LO 决定。
    本机有 LibreOffice + pdftotext 时跑；CI（ubuntu runner 不装 LO）自动跳过，不假绿。
    """
    pdf = _seal_pdf(repo, tmp_path)

    pages = _pdf_pages(pdf, "-layout")
    assert len(pages) > 1, "期中卷至少两页，逐页检查才有意义"

    counts = [
        len(re.findall(re.escape(SEAL_NOTICE), re.sub(r"\s+", "", page)))
        for page in pages
    ]
    assert counts == [1] * len(pages), (
        f"每页都要有且只有 1 条密封线：共 {len(pages)} 页，逐页实测 {counts}"
    )


def test_seal_line_is_the_leftmost_text_on_every_page(repo, tmp_path: Path) -> None:
    """PDF 逐页：密封线那一行都从页面最左一列开始（0.8cm 密封带），不在正文中间。

    `-layout` 保留物理位置：密封线在页面最左侧，所以它所在那一行从第 0 列起排；
    若改用随文段落，它会排在版心里（左 2cm，约 5–6 个全角列之后）。
    """
    pdf = _seal_pdf(repo, tmp_path)

    for index, page in enumerate(_pdf_pages(pdf, "-layout"), start=1):
        rows = [line for line in page.splitlines() if SEAL_NOTICE in line]
        assert len(rows) == 1, f"第 {index} 页应恰好有 1 行密封线，实测 {len(rows)} 行"
        start_column = len(rows[0]) - len(rows[0].lstrip())
        assert start_column == 0, (
            f"第 {index} 页的密封线没有贴页面最左侧（起始列 {start_column}）：{rows[0][:40]!r}"
        )


# ---------------------------------------------------------------- 唯一例外


def test_no_drawing_object_outside_the_seal_line(repo, tmp_path: Path) -> None:
    """全仓扫描：只允许密封线这一处出现 `w:drawing` / `wps:txbx`。"""
    paper = _midterm(repo)
    parts = _parts(render_paper(paper, tmp_path / "midterm.docx"))
    assert len(_drawings(parts)) == 1, "期中卷整包只允许 1 个浮动对象（密封线）"
    assert len(_text_boxes(parts)) == 1

    # 不开密封线的卷（单元卷）连页眉都不建：整包 0 个浮动对象。
    unit_parts = _parts(
        render_paper(paper.model_copy(update={"exam": "unit"}), tmp_path / "unit.docx")
    )
    assert _drawings(unit_parts) == []
    assert _text_boxes(unit_parts) == []
    assert _header_names(unit_parts) == []

    # 源码扫描：构造 `w:drawing` 的只许是 ooxml.py 的密封线小工具，调用方只许是 docx.py。
    sources = sorted((SRC / "teacher_tiku").rglob("*.py"))
    drawing_sources = {
        path.relative_to(SRC).as_posix()
        for path in sources
        if "w:drawing" in path.read_text(encoding="utf-8")
    }
    assert drawing_sources == {"teacher_tiku/render/ooxml.py"}, (
        f"只有密封线小工具允许拼 w:drawing，实测 {sorted(drawing_sources)}"
    )
    callers = {
        path.name
        for path in sources
        if "add_page_anchored_text_box" in path.read_text(encoding="utf-8")
    }
    assert callers == {"ooxml.py", "docx.py"}


def test_seal_box_is_borderless_transparent_vertical_and_page_anchored(
    repo, tmp_path: Path
) -> None:
    """文本框形态：锚定页面、无边框、无填充、`vert270` 竖排、落在最左 0.8cm 密封带。"""
    parts = _parts(render_paper(_midterm(repo), tmp_path / "midterm.docx"))
    _name, drawing = _drawings(parts)[0]

    anchor = drawing.find(f"{WP}anchor")
    assert anchor is not None, (
        "密封线必须是锚定对象（wp:anchor），不是随文对象（wp:inline）"
    )
    assert anchor.get("behindDoc") == "1", "密封线要在文字下方，不能盖住正文"
    for tag in ("positionH", "positionV"):
        position = anchor.find(f"{WP}{tag}")
        assert position is not None
        assert position.get("relativeFrom") == "page", (
            "必须锚定到页面，否则会随正文漂移"
        )
    left_emu = int(anchor.find(f"{WP}positionH/{WP}posOffset").text or "0")
    assert left_emu == 0, f"密封线要贴页面左边，实测 posOffset={left_emu}EMU"
    extent = anchor.find(f"{WP}extent")
    assert extent is not None
    width_cm = int(extent.get("cx", "0")) / EMU_PER_CM
    assert abs(width_cm - DEFAULT_LAYOUT.seal_line_band_cm) < 0.01, (
        f"密封带宽度应为 {DEFAULT_LAYOUT.seal_line_band_cm}cm，实测 {width_cm:.2f}cm"
    )

    box = drawing.find(f".//{WPS}txbx")
    assert box is not None
    body_pr = drawing.find(f".//{WPS}bodyPr")
    assert body_pr is not None
    assert body_pr.get("vert") == "vert270", "文字必须竖排（旋转 90°，自下而上）"

    shape_properties = drawing.find(f".//{WPS}spPr")
    assert shape_properties is not None
    assert shape_properties.find(f"{A}noFill") is not None, "文本框必须无填充"
    outline = shape_properties.find(f"{A}ln")
    assert outline is not None and outline.find(f"{A}noFill") is not None, (
        "文本框必须无边框"
    )
    assert shape_properties.find(f".//{A}solidFill") is None, (
        "不得出现任何实色填充/描边"
    )


def test_seal_text_is_written_prompt_not_bank_data(repo, tmp_path: Path) -> None:
    """文本框里只有写死的提示语：学校/班级/姓名/学号 + 密封线内不要答题，不掺题库数据。"""
    paper = _midterm(repo)
    parts = _parts(render_paper(paper, tmp_path / "midterm.docx"))
    _name, drawing = _drawings(parts)[0]
    text = _seal_text(drawing)

    for label in ("学校", "班级", "姓名", "学号", SEAL_NOTICE):
        assert label in text, f"密封线缺少「{label}」：{text!r}"

    allowed = set("学校班级姓名学号密封线内不要答题：　\u3000")
    unexpected = sorted(set(text) - allowed)
    assert not unexpected, f"密封线文本框里出现固定提示语以外的字符：{unexpected}"

    for question in paper.questions():
        assert question.stem not in text, f"第 {question.number} 题题干混进了密封线"
        if len(question.answer) >= 2:
            assert question.answer not in text, (
                f"第 {question.number} 题答案混进了密封线"
            )


# ---------------------------------------------------------------- 不挤窄正文


def test_seal_line_does_not_change_body_geometry(repo, tmp_path: Path) -> None:
    """开/关密封线的页面尺寸、页边距、每张表列宽总和、正文块数必须逐一相同。"""
    paper = _midterm(repo)
    with_seal = _parts(render_paper(paper, tmp_path / "with.docx"))
    without_seal = _parts(
        render_paper(
            paper,
            tmp_path / "without.docx",
            replace(DEFAULT_LAYOUT, show_seal_line=False),
        )
    )

    assert _header_names(with_seal), "开密封线时必须有页眉"
    assert _header_names(without_seal) == [], "关密封线时不该凭空建页眉"
    assert _geometry(with_seal) == _geometry(without_seal), (
        "密封线不得改变页面尺寸、页边距、表格列宽或正文块数"
    )

    _page, margin, grids, _blocks = _geometry(with_seal)
    left = int(margin[f"{W}left"])
    right = int(margin[f"{W}right"])
    assert left == round(DEFAULT_LAYOUT.margin_left_cm * TWIPS_PER_CM)
    assert right == round(DEFAULT_LAYOUT.margin_right_cm * TWIPS_PER_CM)
    content_twips = round(DEFAULT_LAYOUT.content_width_cm * TWIPS_PER_CM)
    assert content_twips == round((21.0 - 2.0 - 2.0) * TWIPS_PER_CM) == 9638
    assert DEFAULT_LAYOUT.seal_line_band_cm < DEFAULT_LAYOUT.margin_left_cm, (
        "密封带必须落在左页边距里，才不会挤窄版心"
    )
    assert grids, "卷面里应有表格（田字格/答题横线/作文格）"


# ---------------------------------------------------------------- 确定性


def test_two_renders_with_seal_line_have_identical_sha256(repo, tmp_path: Path) -> None:
    """同一份 `Paper` 两次渲染（都带密封线）必须逐字节一致。"""
    paper = _midterm(repo)
    first = render_paper(paper, tmp_path / "midterm-1.docx")
    second = render_paper(paper, tmp_path / "midterm-2.docx")
    assert (
        hashlib.sha256(first.read_bytes()).hexdigest()
        == hashlib.sha256(second.read_bytes()).hexdigest()
    )


# ---------------------------------------------------------------- 文档口径


def test_spec_records_the_three_finalized_decisions() -> None:
    """`docs/卷式规格.md` §2/§5/§7 必须写下本轮三项定稿，旧口径同步改掉。"""
    text = (REPO_ROOT / "docs" / "卷式规格.md").read_text(encoding="utf-8")

    # 一、密封线：文本框唯一例外（§2 实现方式 + §7 例外条款）
    assert "文本框唯一例外" in text, "§7 必须写明「文本框唯一例外」"
    assert "锚定到页面" in text and "vert270" in text, (
        "§2 要写清实现方式：锚定页面的竖排文本框"
    )
    assert SEAL_NOTICE in text.replace(" ", ""), "§2 要保留密封线原文提示语"

    # 二、T13 单项分值区间暂定 2–12，并注明等哪件事
    assert "暂定 2–12" in text, "§5 要写明 T13 暂定 2–12"
    assert "收回 2–4" in text, "§5 要写明等第七单元阅读题按篇拆成小题后收回 2–4"

    # 三、作文格 460 格（20 列 × 23 行）
    assert "23 行" in text and "460 格" in text, "§7.5 要写死 23 行 / 460 格"
    assert "19 行/页" not in text, "§7.5 的 19 行旧口径必须改掉"

    # LSYE-37 交接口径：§7.2 的拼音字号与排布旧口径
    pinyin_row = next(
        line for line in text.splitlines() if line.startswith("| 拼音位置 |")
    )
    assert "12pt" in pinyin_row, f"§7.2 拼音字号应写成 12pt：{pinyin_row}"
    assert "10.5pt" not in pinyin_row, f"§7.2 还留着 10.5pt 旧口径：{pinyin_row}"
    assert "逐字" in pinyin_row and "正上方" in pinyin_row
    max_row = next(
        line for line in text.splitlines() if line.startswith("| 一行最多 |")
    )
    assert "自动排布" in max_row, f"§7.2 应改为按版心宽度自动排布：{max_row}"
    assert "8 格" not in max_row, f"§7.2 的「一行最多 8 格」旧口径还在：{max_row}"
    assert "14pt" in text, "拼音行固定行高 14pt 必须保留（不得为了放大拼音改行高）"


def test_plan_records_the_three_finalized_decisions() -> None:
    """`specs/004-paper-layout/plan.md` 记录本轮定稿口径（不新建 ADR）。"""
    plan = (REPO_ROOT / "specs" / "004-paper-layout" / "plan.md").read_text(
        encoding="utf-8"
    )
    for needle in ("文本框唯一例外", "暂定 2–12", "收回 2–4", "460 格", "23 行"):
        assert needle in plan, f"plan.md 缺少本轮定稿口径：{needle}"


def test_layout_seal_defaults_match_the_spec() -> None:
    """`Layout` 的密封线参数与 §2/§6 一致：0.8cm 密封带、10.5pt 宋体、写死提示语。"""
    assert DEFAULT_LAYOUT.show_seal_line is True
    assert DEFAULT_LAYOUT.seal_line_band_cm == 0.8
    assert DEFAULT_LAYOUT.seal_line_size_pt == 10.5
    assert DEFAULT_LAYOUT.seal_line_notice == SEAL_NOTICE
    assert DEFAULT_LAYOUT.seal_line_labels == ("学校", "班级", "姓名", "学号")
