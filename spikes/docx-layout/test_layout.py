"""结构层面的自动断言：不打开 Word，也能证明生成的 .docx 里该有的 OOXML 属性都在。

运行（标准库 unittest，spike 不引 pytest）：
    python test_layout.py

任何一条不过 → 退出码非 0。断言对象是 build_sample.py 生成到 out/ 的样例。
"""

from __future__ import annotations

import re
import sys
import unittest
import zipfile
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

import build_sample as b

OUT = Path(__file__).resolve().parent / "out"
OUT.mkdir(exist_ok=True)


def ensure(name, builder):
    path = OUT / name
    if not path.exists():
        builder(path)
    return path


def load(name, builder):
    return Document(ensure(name, builder))


def body_tables(doc):
    return [table._tbl for table in doc.tables]


def tbl_borders(tbl):
    borders = tbl.tblPr.find(qn("w:tblBorders"))
    assert borders is not None, "缺少 w:tblBorders"
    return {
        child.tag.split("}")[1]: {key.split("}")[1]: value
                                  for key, value in child.attrib.items()}
        for child in borders
    }


def cell_diagonals(cell):
    tc_borders = cell._tc.get_or_add_tcPr().find(qn("w:tcBorders"))
    if tc_borders is None:
        return {}
    return {child.tag.split("}")[1]: child.get(qn("w:val"))
            for child in tc_borders if child.tag.split("}")[1] in ("tl2br", "tr2bl")}


def row_props(row):
    tr_pr = row._tr.trPr
    assert tr_pr is not None, "缺少 w:trPr"
    cant = tr_pr.find(qn("w:cantSplit")) is not None
    height = tr_pr.find(qn("w:trHeight"))
    return {
        "cant_split": cant,
        "height": int(height.get(qn("w:val"))) if height is not None else None,
        "rule": height.get(qn("w:hRule")) if height is not None else None,
    }


class TestZipAndPackage(unittest.TestCase):
    def test_docx_is_readable_zip(self):
        for name in ("sample-paper.docx", "measurement.docx", "capacity.docx"):
            path = ensure(name, {
                "sample-paper.docx": b.build_sample,
                "measurement.docx": b.build_measurement,
                "capacity.docx": b.build_capacity,
            }[name])
            with zipfile.ZipFile(path) as zf:
                names = set(zf.namelist())
                self.assertIn("[Content_Types].xml", names, name)
                self.assertIn("word/document.xml", names, name)
                xml = zf.read("word/document.xml").decode("utf-8")
                self.assertIn("<w:document", xml, name)
                # 中文必须是 UTF-8 正常文本，不是转义实体或替换符
                self.assertTrue(re.search(r"[\u4e00-\u9fff]", xml), f"{name}: 没有中文")
                self.assertNotIn("\ufffd", xml, f"{name}: 出现替换符")


class TestEastAsiaFont(unittest.TestCase):
    def test_every_cjk_run_sets_east_asia(self):
        """只设 font.name 只影响 ascii/hAnsi；每个带中文的 run 必须有 w:eastAsia。"""
        for name, builder in (("sample-paper.docx", b.build_sample),
                              ("measurement.docx", b.build_measurement)):
            doc = load(name, builder)
            checked = 0
            for paragraph in doc.paragraphs:
                for run in paragraph.runs:
                    text = run.text or ""
                    if not any("\u4e00" <= ch <= "\u9fff" or ch in "，。、；：？！（）“”"
                               for ch in text):
                        continue
                    fonts = run._element.find(qn("w:rPr")).find(qn("w:rFonts"))
                    self.assertIsNotNone(fonts, f"{name}: run 缺 w:rFonts: {text[:10]}")
                    self.assertTrue(fonts.get(qn("w:eastAsia")),
                                    f"{name}: run 缺 w:eastAsia: {text[:10]}")
                    checked += 1
            self.assertGreater(checked, 10, f"{name}: 中文 run 数量异常")

    def test_title_uses_heiti_and_body_songti(self):
        doc = load("sample-paper.docx", b.build_sample)
        title = doc.paragraphs[0]
        fonts = title.runs[0]._element.find(qn("w:rPr")).find(qn("w:rFonts"))
        self.assertEqual(fonts.get(qn("w:eastAsia")), "黑体")
        body = next(p for p in doc.paragraphs if "班级" in (p.text or ""))
        fonts = body.runs[0]._element.find(qn("w:rPr")).find(qn("w:rFonts"))
        self.assertEqual(fonts.get(qn("w:eastAsia")), "宋体")

    def test_pinyin_uses_kaiti(self):
        doc = load("sample-paper.docx", b.build_sample)
        pinyin_line = next(p for p in doc.paragraphs if "lǜ shù" in (p.text or ""))
        fonts = pinyin_line.runs[0]._element.find(qn("w:rPr")).find(qn("w:rFonts"))
        self.assertEqual(fonts.get(qn("w:eastAsia")), "楷体")


class TestTianZiGe(unittest.TestCase):
    """田字格 = 2 行 × 2 列 + 表格级外框 1pt + insideH/V 0.5pt。"""

    def setUp(self):
        self.doc = load("measurement.docx", b.build_measurement)
        self.table = self.doc.tables[0]

    def test_table_is_fixed_geometry(self):
        tbl = self.table._tbl
        layout = tbl.tblPr.find(qn("w:tblLayout"))
        self.assertEqual(layout.get(qn("w:type")), "fixed")
        grid = [int(g.get(qn("w:w"))) for g in tbl.tblGrid.findall(qn("w:gridCol"))]
        self.assertEqual(grid, [425, 425], "两列各 0.75cm = 425 twips")
        tbl_w = tbl.tblPr.find(qn("w:tblW"))
        self.assertEqual(int(tbl_w.get(qn("w:w"))), 850)
        self.assertEqual(tbl_w.get(qn("w:type")), "dxa")

    def test_borders_draw_outer_box_and_cross(self):
        borders = tbl_borders(self.table._tbl)
        for edge in ("top", "left", "bottom", "right"):
            self.assertEqual(borders[edge]["val"], "single")
            self.assertEqual(borders[edge]["sz"], "8", f"{edge} 外框 1pt")
        for edge in ("insideH", "insideV"):
            self.assertEqual(borders[edge]["val"], "single")
            self.assertEqual(borders[edge]["sz"], "4", f"{edge} 十字 0.5pt")

    def test_rows_cannot_split_and_exact_height(self):
        for row in self.table.rows:
            props = row_props(row)
            self.assertTrue(props["cant_split"], "每行都要 w:cantSplit")
            self.assertEqual(props["height"], 425, "行高 0.75cm = 425 twips")
            self.assertEqual(props["rule"], "exact")

    def test_no_diagonal_on_tianzige(self):
        for row in self.table.rows:
            for cell in row.cells:
                self.assertEqual(cell_diagonals(cell), {}, "田字格不能有对角线")


class TestMiZiGe(unittest.TestCase):
    """米字格 = 田字格 + 两条整格对角线；每个格子只许有一条半对角线，且在中心接上。"""

    def setUp(self):
        self.doc = load("measurement.docx", b.build_measurement)
        self.table = self.doc.tables[1]

    def test_each_cell_has_exactly_one_half_diagonal(self):
        expected = {
            (0, 0): {"tl2br": "single"},
            (0, 1): {"tr2bl": "single"},
            (1, 0): {"tr2bl": "single"},
            (1, 1): {"tl2br": "single"},
        }
        for key, want in expected.items():
            cell = self.table.cell(*key)
            self.assertEqual(cell_diagonals(cell), want,
                             f"格子 {key} 的对角线不对：{cell_diagonals(cell)}")

    def test_cross_still_present(self):
        borders = tbl_borders(self.table._tbl)
        self.assertEqual(borders["insideH"]["val"], "single")
        self.assertEqual(borders["insideV"]["val"], "single")


class TestPinyinGrid(unittest.TestCase):
    """四线三格：4 条横线 = top + bottom + 2 条 insideH；左右不封口。"""

    def setUp(self):
        self.doc = load("measurement.docx", b.build_measurement)

    def test_four_lines_no_side_borders(self):
        grid = next(t for t in self.doc.tables
                    if len(t.rows) == 3 and len(t.columns) == 1
                    and t._tbl.tblPr.find(qn("w:tblBorders")) is not None
                    and int(t._tbl.tblPr.find(qn("w:tblW")).get(qn("w:w"))) == int(12 * b.TWIPS_PER_CM))
        borders = tbl_borders(grid._tbl)
        self.assertEqual(borders["top"]["val"], "single")
        self.assertEqual(borders["bottom"]["val"], "single")
        self.assertEqual(borders["insideH"]["val"], "single")
        self.assertEqual(borders["left"]["val"], "nil")
        self.assertEqual(borders["right"]["val"], "nil")


    def test_row_height_adjustable(self):
        heights = sorted({
            row_props(row)["height"]
            for table in self.doc.tables
            for row in table.rows
        })
        self.assertIn(170, heights, "0.30cm 行高 = 170 twips")
        self.assertIn(227, heights, "0.40cm 行高 = 227 twips")

    def test_pinyin_line_has_keep_next_and_center_tabs(self):
        doc = load("sample-paper.docx", b.build_sample)
        line = next(p for p in doc.paragraphs if "lǜ shù" in (p.text or ""))
        p_pr = line._p.pPr
        self.assertIsNotNone(p_pr.find(qn("w:keepNext")), "拼音行要 keepNext，避免与格子分页")
        tabs = p_pr.find(qn("w:tabs")).findall(qn("w:tab"))
        self.assertEqual(len(tabs), 8, "8 个格子 = 8 个居中制表位")
        for tab in tabs:
            self.assertEqual(tab.get(qn("w:val")), "center")


class TestAnswerLines(unittest.TestCase):
    def test_paragraph_border_variants_exist(self):
        doc = load("measurement.docx", b.build_measurement)
        with_bottom = 0
        with_between = 0
        for p in doc.paragraphs:
            pbdr = p._p.pPr.find(qn("w:pBdr")) if p._p.pPr is not None else None
            if pbdr is None:
                continue
            if pbdr.find(qn("w:bottom")) is not None:
                with_bottom += 1
            if pbdr.find(qn("w:between")) is not None:
                with_between += 1
        self.assertGreaterEqual(with_bottom, 4, "E2 + E3 共 4 段底边框")
        self.assertEqual(with_between, 2, "E3 的两段应带 w:between")

    def test_table_answer_lines_are_per_row(self):
        doc = load("sample-paper.docx", b.build_sample)
        candidates = [
            t for t in doc.tables
            if len(t.columns) == 1 and int(t._tbl.tblPr.find(qn("w:tblW")).get(qn("w:w")))
            == int(17 * b.TWIPS_PER_CM)
        ]
        self.assertTrue(candidates, "样例里应有 17cm 宽的答题表格")
        for table in candidates:
            borders = tbl_borders(table._tbl)
            self.assertEqual(borders["insideH"]["val"], "single")
            self.assertEqual(borders["bottom"]["val"], "single")
            for row in table.rows:
                self.assertTrue(row_props(row)["cant_split"])


class TestPageFields(unittest.TestCase):
    def test_footer_has_page_and_numpages_fields(self):
        doc = load("sample-paper.docx", b.build_sample)
        footer = doc.sections[0].footer
        instr = []
        for p in footer.paragraphs:
            for run in p.runs:
                for node in run._r.iter():
                    if node.tag == qn("w:instrText"):
                        instr.append((node.text or "").strip())
        self.assertIn("PAGE", instr)
        self.assertIn("NUMPAGES", instr)

    def test_update_fields_on_open(self):
        doc = load("sample-paper.docx", b.build_sample)
        settings = doc.settings.element
        update = settings.find(qn("w:updateFields"))
        self.assertIsNotNone(update, "settings.xml 缺 w:updateFields")
        self.assertEqual(update.get(qn("w:val")), "true")

    def test_field_has_dirty_flag(self):
        doc = load("sample-paper.docx", b.build_sample)
        footer = doc.sections[0].footer
        begins = [fld for p in footer.paragraphs for run in p.runs
                  for fld in run._r.iter(qn("w:fldChar"))
                  if fld.get(qn("w:fldCharType")) == "begin"]
        self.assertGreaterEqual(len(begins), 2)
        self.assertTrue(all(fld.get(qn("w:dirty")) == "true" for fld in begins))


class TestHeaderTable(unittest.TestCase):
    def test_score_table_borders_and_widths(self):
        doc = load("sample-paper.docx", b.build_sample)
        table = doc.tables[0]
        borders = tbl_borders(table._tbl)
        for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
            self.assertEqual(borders[edge]["val"], "single", edge)
        grid = [int(g.get(qn("w:w"))) for g in table._tbl.tblGrid.findall(qn("w:gridCol"))]
        self.assertEqual(grid, [b.twips(w) for w in (2.0, 1.6, 1.6, 1.6, 1.6, 1.8)])
        for row in table.rows:
            self.assertTrue(row_props(row)["cant_split"])


class TestCrossPageGuard(unittest.TestCase):
    def test_naive_version_has_no_keep_next(self):
        doc = Document(ensure("crosspage-naive.docx",
                              lambda p: b.build_crosspage(p, 24, guarded=False)))
        table = doc.tables[-1]
        for row in table.rows:
            for cell in row.cells:
                for p in cell.paragraphs:
                    self.assertFalse(p.paragraph_format.keep_with_next,
                                     "naive 版不能有 keepNext，否则复现不出被切开")
        stem = next(p for p in doc.paragraphs if "看拼音" in (p.text or ""))
        self.assertFalse(stem.paragraph_format.keep_with_next)

    def test_guarded_version_has_keep_next_and_cant_split(self):
        doc = Document(ensure("crosspage-guarded.docx",
                              lambda p: b.build_crosspage(p, 24, guarded=True)))
        table = doc.tables[-1]
        first_row = table.rows[0]
        self.assertTrue(row_props(first_row)["cant_split"])
        self.assertTrue(row_props(table.rows[1])["cant_split"])
        for cell in first_row.cells:
            for p in cell.paragraphs:
                self.assertTrue(p.paragraph_format.keep_with_next,
                                "上半行必须 keepNext，才能和下半行同页")
        stem = next(p for p in doc.paragraphs if "看拼音" in (p.text or ""))
        self.assertTrue(stem.paragraph_format.keep_with_next)


if __name__ == "__main__":
    unittest.main(verbosity=2)
