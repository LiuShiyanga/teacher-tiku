"""Feature 001 的测试：固定样例试卷。

TDD：本文件先于实现存在（`specs/001-sample-paper/tasks.md` T001）。
实现任务 T002～T008 完成前，这里的测试全部失败是**预期状态**，不是回归；
先让它们红，再由实现任务转绿——不要删测试或放宽断言。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_NAME = "sample-paper.docx"

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

TITLE = "固定样例试卷"


def build_sample_paper(out: Path) -> Path:
    """跑一次真实 CLI，返回产物路径；CLI 失败直接让测试失败并带出 stderr。"""
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    env["PYTHONUTF8"] = "1"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "teacher_tiku.cli",
            "build-sample-paper",
            "--out",
            str(out),
        ],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
    )
    assert result.returncode == 0, (
        f"CLI 失败（exit {result.returncode}）：{result.stderr.strip()}"
    )
    return out


def read_part(docx: Path, name: str) -> bytes:
    with zipfile.ZipFile(docx) as archive:
        return archive.read(name)


def paragraph_texts(docx: Path) -> list[str]:
    root = ET.fromstring(read_part(docx, "word/document.xml"))
    texts: list[str] = []
    for paragraph in root.iter(f"{W}p"):
        text = "".join(node.text or "" for node in paragraph.iter(f"{W}t"))
        if text.strip():
            texts.append(text.strip())
    return texts


def test_cli_writes_sample_paper(tmp_path: Path) -> None:
    docx = build_sample_paper(tmp_path / OUTPUT_NAME)

    assert docx.is_file(), "CLI 退出成功但没有生成文件"
    assert docx.stat().st_size > 0, "生成的 .docx 是空文件"
    assert zipfile.is_zipfile(docx), "生成的 .docx 不是合法的 OOXML zip"
    with zipfile.ZipFile(docx) as archive:
        assert "word/document.xml" in archive.namelist()


def test_document_structure(tmp_path: Path) -> None:
    texts = paragraph_texts(build_sample_paper(tmp_path / OUTPUT_NAME))
    joined = "\n".join(texts)

    assert TITLE in joined, f"卷头缺「{TITLE}」"
    # LSYE-70：卷头第二行改为卷式规格 §2 的副标题；样例卷没有 time_minutes 时兜底只写满分。
    assert re.search(r"（满分：\d+分）", joined), (
        f"样例卷副标题应兜底为「（满分：N分）」，实测卷头：{texts[:5]}"
    )

    sections = [t for t in texts if re.match(r"^[一二三]、", t)]
    assert len(sections) == 3, f"应有 3 个大题，实测 {len(sections)}：{sections}"

    questions = [t for t in texts if re.match(r"^\d+[.、]", t)]
    assert len(questions) == 9, f"应有 9 个小题，实测 {len(questions)}：{questions}"


def test_tianzige_grid(tmp_path: Path) -> None:
    """LSYE-39：田字格改成单层表格——外框 single、内十字 dashed，且没有嵌套表。"""
    docx = build_sample_paper(tmp_path / OUTPUT_NAME)
    xml = read_part(docx, "word/document.xml")
    root = ET.fromstring(xml)

    from tests.tianzi_helpers import cell_borders, nested_table_count, tianzi_tables

    grids = tianzi_tables(root)
    assert grids, "没有找到田字格单层表格"
    assert nested_table_count(root) == 0, "样例卷的田字格不得使用嵌套表"

    values: set[str] = set()
    for grid in grids:
        assert sum(1 for _ in grid.iter(f"{W}tbl")) == 1, "单张田字格表内不得再嵌表"
        for cell in grid.iter(f"{W}tc"):
            borders = cell_borders(cell)
            values.update(value for value in borders.values() if value)
    assert "single" in values, "田字格外框必须是 single 实线"
    assert "dashed" in values, "田字格内十字必须是 dashed 虚线"
    assert b"tl2br" not in xml and b"tr2bl" not in xml, "田字格不得出现对角线"


def test_four_line_three_grid(tmp_path: Path) -> None:
    root = ET.fromstring(
        read_part(build_sample_paper(tmp_path / OUTPUT_NAME), "word/document.xml")
    )

    grids = []
    for table in root.iter(f"{W}tbl"):
        rows = table.findall(f"{W}tr")
        if len(rows) == 4 and all(len(row.findall(f"{W}tc")) == 1 for row in rows):
            grids.append(table)

    assert grids, "没有找到 4 行 × 1 列的四线三格表格"
    heights = []
    for row in grids[0].findall(f"{W}tr"):
        # w:trHeight 是 w:trPr 的子元素（CT_TrPr），不是 w:tr 的直接子元素。
        height = row.find(f"{W}trPr/{W}trHeight")
        assert height is not None, "四线三格每行都要固定行高"
        heights.append(height.get(f"{W}val"))
    assert len(set(heights)) == 1, f"四线三格三段要等距，实测行高：{heights}"


def test_page_number_fields(tmp_path: Path) -> None:
    docx = build_sample_paper(tmp_path / OUTPUT_NAME)
    with zipfile.ZipFile(docx) as archive:
        footers = [
            name
            for name in archive.namelist()
            if re.match(r"word/footer\d*\.xml$", name)
        ]
        assert footers, "docx 里没有页脚部件"
        footer_xml = b"".join(archive.read(name) for name in footers)

    assert b"PAGE" in footer_xml, "页脚缺 PAGE 域"
    assert b"NUMPAGES" in footer_xml, "页脚缺 NUMPAGES 域"


def test_east_asia_font(tmp_path: Path) -> None:
    root = ET.fromstring(
        read_part(build_sample_paper(tmp_path / OUTPUT_NAME), "word/document.xml")
    )

    font_elements = list(root.iter(f"{W}rFonts"))
    assert font_elements, "没有设置任何字体（w:rFonts）"
    missing = [el.attrib for el in font_elements if f"{W}eastAsia" not in el.attrib]
    assert not missing, f"{len(missing)} 个 w:rFonts 缺 w:eastAsia：{missing[:3]}"


def test_deterministic_output(tmp_path: Path) -> None:
    first = paragraph_texts(build_sample_paper(tmp_path / "run-1" / OUTPUT_NAME))
    second = paragraph_texts(build_sample_paper(tmp_path / "run-2" / OUTPUT_NAME))

    assert first == second, "同一份数据两次生成的文本内容不一致（可能混入了时间戳）"
