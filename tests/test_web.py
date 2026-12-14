"""Feature 003 的测试：Web 出卷界面（M0 选范围 → 生成 → 下载；M1 预览 / 缺题 / 历史）。

TDD：本文件先于实现存在（`specs/003-web-ui/tasks.md` T001–T003）。实现前全红是**预期状态**，
红的原因必须是「界面层还没实现」，不是数据问题；不要删测试或放宽断言。

不碰仓库数据与仓库 `out/`：`data_copy` 复制到临时目录，产物目录也指到 `tmp_path`；
PDF 转换用注入的替身，测试不依赖本机是否装 LibreOffice。
"""

from __future__ import annotations

import ast
import io
import json
import logging
import re
import shutil
import subprocess
import threading
import time
import zipfile
from datetime import date
from pathlib import Path
from urllib.parse import unquote

import pytest
import yaml
from docx import Document

from teacher_tiku.assembly.paper import read_paper_json, write_paper_json
from teacher_tiku.cli.main import build_parser
from teacher_tiku.data.sample import SampleDataError
from teacher_tiku.models.enums import PaperType
from teacher_tiku.models.paper import (
    AnswerArea,
    Paper,
    PaperMaterial,
    PaperSection,
)
from teacher_tiku.models.paper import Question as PaperQuestion
from teacher_tiku.render.docx import UnsupportedAnswerAreaError, render_paper
from teacher_tiku.selection import selector as selection_scope
from teacher_tiku.web import app as web_app
from teacher_tiku.web import create_app
from teacher_tiku.web import pdf as web_pdf

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_SRC = REPO_ROOT / "data"

WEB_ROOT = REPO_ROOT / "src" / "teacher_tiku" / "web"
TEMPLATES = WEB_ROOT / "templates"
STYLESHEET = WEB_ROOT / "static" / "app.css"

# spec.md「文案硬规则」：页面 HTML 里不得出现的内部术语（大小写都算）。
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

SAMPLE_TITLE = "固定样例试卷"
MIDTERM_FORM = {
    "grade_volume": "6-1",
    "exam": "midterm",
    "academic_year": "2025-2026",
    "units": "1,2,3,4",
}


class RecordingConverter:
    """注入的 PDF 转换替身：记下调用次数，可选地真的写一个假 PDF。"""

    def __init__(self, *, succeed: bool = True) -> None:
        self.succeed = succeed
        self.calls: list[tuple[Path, Path]] = []

    def __call__(self, docx_path: Path, pdf_path: Path) -> bool:
        self.calls.append((Path(docx_path), Path(pdf_path)))
        if not self.succeed:
            return False
        Path(pdf_path).write_bytes(b"%PDF-1.4\n% fake preview\n")
        return True


def _app(data_copy: Path, out_dir: Path, converter=None):
    app = create_app(
        data_dir=data_copy,
        out_dir=out_dir,
        pdf_converter=converter or RecordingConverter(succeed=False),
    )
    app.config.update(TESTING=True)
    return app


@pytest.fixture
def out_dir(tmp_path: Path) -> Path:
    return tmp_path / "out"


@pytest.fixture
def app(data_copy: Path, out_dir: Path):
    return _app(data_copy, out_dir)


@pytest.fixture
def client(app):
    return app.test_client()


def _generate_sample(client) -> str:
    response = client.post("/sample-paper")
    assert response.status_code in (302, 303), response.data[:400]
    location = response.headers["Location"]
    match = re.search(r"/paper/([^/]+)$", location)
    assert match, location
    return match.group(1)


def _papers(out_dir: Path) -> list[Path]:
    directory = out_dir / "papers"
    return sorted(directory.glob("*.json")) if directory.is_dir() else []


# --------------------------------------------------------------------------
# US1 / M0：选范围 → 生成 → 下载 Word
# --------------------------------------------------------------------------


def test_home_page_renders_form_with_fixed_labels(client):
    html = client.get("/").get_data(as_text=True)

    assert '<form' in html
    assert 'action="/paper"' in html
    assert "生成试卷" in html
    # 卷型只有 V1 的期中 / 期末；单元卷不提供入口。
    assert 'value="midterm"' in html
    assert 'value="final"' in html
    assert "2025-2026" in html
    # 数据不全时也能点通的样例卷入口。
    assert 'action="/sample-paper"' in html


def test_home_units_default_comes_from_profile_not_code(data_copy: Path, out_dir: Path):
    def html():
        return _app(data_copy, out_dir).test_client().get("/").get_data(as_text=True)

    assert 'value="1,2,3,4"' in html()

    profiles = data_copy / "config" / "paper-profiles.yaml"
    text = profiles.read_text(encoding="utf-8")
    assert text.count("default_units: [1, 2, 3, 4]") >= 2  # 期中档（六上/六下）+ 说明注释
    profiles.write_text(
        text.replace("default_units: [1, 2, 3, 4]", "default_units: [1, 2]"),
        encoding="utf-8",
        newline="\n",
    )

    updated = html()
    assert 'value="1,2"' in updated
    assert 'value="1,2,3,4"' not in updated


def test_scope_fragment_uses_profile_defaults(client):
    midterm = client.get("/scope?grade_volume=6-1&exam=midterm")
    assert midterm.status_code == 200
    assert 'value="1,2,3,4"' in midterm.get_data(as_text=True)

    final = client.get("/scope?grade_volume=6-1&exam=final")
    assert final.status_code == 200
    assert 'value="1,2,3,4"' not in final.get_data(as_text=True)
    assert "全册" in final.get_data(as_text=True)


def test_sample_paper_downloads_utf8_named_docx(client, out_dir: Path, tmp_path: Path):
    paper_id = _generate_sample(client)

    response = client.get(f"/paper/{paper_id}/docx")
    assert response.status_code == 200
    assert "wordprocessingml" in response.headers["Content-Type"]

    disposition = response.headers["Content-Disposition"]
    assert disposition.startswith("attachment")
    match = re.search(r"filename\*=UTF-8''([^;]+)", disposition)
    assert match, disposition
    filename = unquote(match.group(1))
    assert filename.endswith(".docx")
    assert "试卷" in filename

    downloaded = tmp_path / "downloaded.docx"
    downloaded.write_bytes(response.data)
    document = Document(str(downloaded))
    assert len(document.paragraphs) > 0

    stored = _papers(out_dir)
    assert len(stored) == 1
    payload = json.loads(stored[0].read_text(encoding="utf-8"))
    assert payload["title"] == SAMPLE_TITLE


def test_sample_paper_outputs_are_named_after_the_short_id(client, out_dir: Path):
    paper_id = _generate_sample(client)
    assert re.fullmatch(r"\d{8}-\d{4}-[0-9a-f]{4}", paper_id)
    assert (out_dir / "papers" / f"{paper_id}.json").is_file()
    assert (out_dir / "papers" / f"{paper_id}.docx").is_file()


def test_midterm_shortfall_shows_chinese_gap_list(client, out_dir: Path):
    # LSYE-34 之后全范围期中卷已凑满 100 分；把范围收窄到第一单元来验收缺题页。
    response = client.post("/paper", data={**MIDTERM_FORM, "units": "1"})
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "缺" in html
    for code in ("T13", "T14", "T16"):
        assert code in html
    for name in ("课内阅读", "课外阅读", "习作"):
        assert name in html
    assert "还差" in html
    assert "请联系维护者补题" in html
    assert "返回修改" in html
    # 题型编码是维护者的内部编号：页面上要写明，别让老师以为 T13 是题目的一部分。
    assert "维护者编号 T13" in html
    assert "Traceback" not in html
    assert _papers(out_dir) == []


def test_unit_paper_is_rejected_with_chinese_explanation(client, out_dir: Path):
    response = client.post("/paper", data={**MIDTERM_FORM, "exam": "unit"})
    html = response.get_data(as_text=True)

    assert response.status_code == 400
    assert "单元卷" in html
    assert "还没有开放" in html
    assert "生成试卷" in html  # 回到表单，可以直接改
    assert "Traceback" not in html
    assert _papers(out_dir) == []


@pytest.mark.parametrize("year", ["", "2026", "2026-2027-2028", "今年"])
def test_bad_academic_year_is_explained_in_chinese(client, year):
    response = client.post("/paper", data={**MIDTERM_FORM, "academic_year": year})
    html = response.get_data(as_text=True)

    assert response.status_code == 400
    assert "学年" in html
    assert "2025-2026" in html
    assert "Traceback" not in html


def test_papers_history_lists_newest_first_and_can_redownload(client):
    older = _generate_sample(client)
    time.sleep(0.05)
    newer = _generate_sample(client)

    response = client.get("/papers")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert older in html and newer in html
    assert html.index(newer) < html.index(older)
    assert f"/paper/{newer}/docx" in html

    assert client.get(f"/paper/{older}/docx").status_code == 200


def test_unknown_paper_id_returns_chinese_404(client):
    response = client.get("/paper/nope-0000")
    html = response.get_data(as_text=True)

    assert response.status_code == 404
    assert "找不到" in html
    assert 'href="/"' in html
    assert "Traceback" not in html


# --------------------------------------------------------------------------
# US2 / M1：预览、降级、缓存
# --------------------------------------------------------------------------


def test_preview_embeds_cached_pdf_and_only_converts_once(data_copy: Path, out_dir: Path):
    converter = RecordingConverter(succeed=True)
    client = _app(data_copy, out_dir, converter).test_client()
    paper_id = _generate_sample(client)

    html = client.get(f"/paper/{paper_id}").get_data(as_text=True)
    assert "<iframe" in html
    assert f"/paper/{paper_id}/pdf" in html
    assert "下载 Word 试卷" in html
    assert "近似预览" not in html
    assert len(converter.calls) == 1

    pdf = client.get(f"/paper/{paper_id}/pdf")
    assert pdf.status_code == 200
    assert pdf.headers["Content-Type"].startswith("application/pdf")
    assert pdf.data.startswith(b"%PDF")
    assert (out_dir / "papers" / f"{paper_id}.pdf").is_file()

    client.get(f"/paper/{paper_id}")
    client.get(f"/paper/{paper_id}/pdf")
    assert len(converter.calls) == 1, converter.calls


def test_preview_falls_back_to_marked_html_when_pdf_is_unavailable(client):
    paper_id = _generate_sample(client)

    html = client.get(f"/paper/{paper_id}").get_data(as_text=True)
    assert "近似预览，以 Word 文件为准" in html
    assert "<iframe" not in html
    assert "下载 Word 试卷" in html
    # 降级预览也要看得见卷面结构，但不得泄露答案。
    assert SAMPLE_TITLE in html
    assert "看拼音，写词语" in html
    assert "chūn tiān" in html
    assert "春天" not in html

    pdf = client.get(f"/paper/{paper_id}/pdf")
    assert pdf.status_code == 302
    assert pdf.headers["Location"].endswith(f"/paper/{paper_id}")


def test_htmx_is_vendored_locally_not_from_cdn(client):
    response = client.get("/static/htmx.min.js")
    assert response.status_code == 200
    assert len(response.data) > 1000
    assert b"htmx" in response.data.lower()

    html = client.get("/").get_data(as_text=True)
    assert "/static/htmx.min.js" in html
    assert "unpkg.com" not in html
    assert "cdn." not in html


# --------------------------------------------------------------------------
# 硬规则：文案、术语、路径
# --------------------------------------------------------------------------


def _page_html_variants(client, data_copy: Path, out_dir: Path) -> dict[str, str]:
    paper_id = _generate_sample(client)
    # LSYE-34 之后 1–4 单元的期中卷已经凑得满 100 分，全范围提交只会 303 到预览页；
    # 缺题页改用「只选第一单元」触发，保证 variants 里始终有一份真实的缺题清单页面。
    short_scope = {**MIDTERM_FORM, "units": "1"}
    return {
        "home": client.get("/").get_data(as_text=True),
        "papers": client.get("/papers").get_data(as_text=True),
        "preview": client.get(f"/paper/{paper_id}").get_data(as_text=True),
        "missing": client.post("/paper", data=short_scope).get_data(as_text=True),
        "not-found": client.get("/paper/does-not-exist").get_data(as_text=True),
    }


def test_pages_avoid_internal_terms(client, data_copy: Path, out_dir: Path):
    for page, html in _page_html_variants(client, data_copy, out_dir).items():
        lowered = html.lower()
        for term in FORBIDDEN_TERMS:
            assert term.lower() not in lowered, f"{page} 页面出现了内部术语 {term!r}"


def test_pages_have_no_absolute_local_paths(client, data_copy: Path, out_dir: Path):
    absolute = str(REPO_ROOT)
    for page, html in _page_html_variants(client, data_copy, out_dir).items():
        assert absolute not in html, page
        assert absolute.replace("\\", "/") not in html, page
        assert "C:\\" not in html, page
        assert "C:/" not in html, page


# --------------------------------------------------------------------------
# 视觉层的硬约束（第二轮：纯 CSS、无外链、可访问）
# --------------------------------------------------------------------------


def test_templates_reference_no_external_resources():
    for path in sorted(TEMPLATES.glob("*.html")):
        text = path.read_text(encoding="utf-8")
        # 内联 SVG 的 xmlns 是唯一允许出现的 URL 形态。
        cleaned = text.replace('xmlns="http://www.w3.org/2000/svg"', "")
        assert "http://" not in cleaned, path.name
        assert "https://" not in cleaned, path.name


def test_single_local_stylesheet_is_used_by_every_page(client, data_copy: Path, out_dir: Path):
    for path in sorted(TEMPLATES.glob("*.html")):
        assert "<style" not in path.read_text(encoding="utf-8"), path.name

    lines = STYLESHEET.read_text(encoding="utf-8").splitlines()
    assert 0 < len(lines) <= 700, len(lines)

    response = client.get("/static/app.css")
    assert response.status_code == 200
    assert "text/css" in response.headers["Content-Type"]
    css = response.get_data(as_text=True)
    for token in (
        "--paper:",
        "--ink:",
        "--graphite:",
        "--rule:",
        "--vermilion:",
        "--font-display:",
        ":focus-visible",
        "prefers-reduced-motion",
        "prefers-color-scheme: dark",
    ):
        assert token in css, token

    for page, html in _page_html_variants(client, data_copy, out_dir).items():
        assert html.count("/static/app.css") == 1, page


def test_templates_do_not_use_middle_dot_meta_strings():
    """视觉方向明确否掉「A · B · C」中点串：元信息用逗号句或分行定义列表。"""
    for path in sorted(TEMPLATES.glob("*.html")):
        assert " · " not in path.read_text(encoding="utf-8"), path.name


def test_forms_pair_every_label_with_a_control(client, data_copy: Path, out_dir: Path):
    for page, html in _page_html_variants(client, data_copy, out_dir).items():
        for tag in re.findall(r"<label\b[^>]*>", html):
            assert "for=" in tag, f"{page}：{tag}"


def test_notices_are_announced_to_assistive_tech(client, data_copy: Path, out_dir: Path):
    pages = _page_html_variants(client, data_copy, out_dir)
    assert 'role="status"' in pages["missing"]
    assert 'aria-live="polite"' in pages["missing"]
    assert 'role="status"' in pages["preview"]
    assert 'aria-live="polite"' in pages["preview"]

    form_error = client.post("/paper", data={**MIDTERM_FORM, "exam": "unit"})
    error_html = form_error.get_data(as_text=True)
    assert 'role="status"' in error_html
    assert 'aria-live="polite"' in error_html


# --------------------------------------------------------------------------
# 入口与工厂
# --------------------------------------------------------------------------


def test_cli_web_subcommand_defaults_to_localhost():
    args = build_parser().parse_args(["web"])
    assert args.command == "web"
    assert args.host == "127.0.0.1"
    assert args.port == 8000
    args = build_parser().parse_args(["web", "--host", "0.0.0.0", "--port", "8765"])
    assert (args.host, args.port) == ("0.0.0.0", 8765)


def test_create_app_registers_expected_routes(data_copy: Path, out_dir: Path):
    app = _app(data_copy, out_dir)
    rules = {rule.rule for rule in app.url_map.iter_rules()}
    assert {
        "/",
        "/scope",
        "/paper",
        "/sample-paper",
        "/paper/<paper_id>",
        "/paper/<paper_id>/docx",
        "/paper/<paper_id>/pdf",
        "/papers",
    } <= rules


# --------------------------------------------------------------------------
# 主路径与等价性（LSYE-32 整改）：真实表单 → 组卷 → 预览 → 下载
# --------------------------------------------------------------------------

# 夹具卷：三部分合计 100 分，题型都落在渲染器已支持的作答区里。
FULL_FORM = {
    "grade_volume": "6-1",
    "exam": "midterm",
    "academic_year": "2026-2027",
    "units": "1",
}


def _fixture_question(
    qid: str, type_code: str, score: int, stem: str, *, options: list[str] | None = None
) -> dict:
    return {
        "id": qid,
        "grade": 6,
        "volume": 1,
        "unit": 1,
        "lesson": "草原",
        "paper_types": ["midterm"],
        "type_code": type_code,
        "knowledge_points": ["pinyin-tone"],
        "stem": stem,
        "options": list(options or []),
        "answer": "示例答案",
        "explanation": "示例解析",
        "difficulty": "easy",
        "score": score,
        "source": "own",
        "review_status": "approved",
    }


def _install_full_bank(data_copy: Path, *, surplus: int = 0) -> None:
    """把临时题库换成「题量刚好够」的夹具：让 `POST /paper` 真能一路走到下载。

    只改 `tmp_path` 里的 `data_copy`，仓库里的 `data/` 一律不动。
    """
    questions: list[dict] = []
    for index in range(1, 11):
        questions.append(
            _fixture_question(
                f"g6v1u1-{index:03d}",
                "T4",
                2,
                f"第 {index} 道单项选择题。",
                options=["甲", "乙", "丙", "丁"],
            )
        )
    for index in range(11, 16):
        questions.append(
            _fixture_question(f"g6v1u1-{index:03d}", "T7", 2, f"第 {index} 道默写题。")
        )
    for index in range(16, 21):
        questions.append(
            _fixture_question(f"g6v1u1-{index:03d}", "T6", 2, f"第 {index} 道选词填空题。")
        )
    for index in range(21, 31):
        questions.append(
            _fixture_question(f"g6v1u1-{index:03d}", "T8", 3, f"第 {index} 道句子练习。")
        )
    questions.append(_fixture_question("g6v1u1-031", "T16", 30, "习作：写一件小事。"))
    # 题池多留一些同分同型题，才能让随机 seed 真正改变抽到的题目组合。
    next_id = 32
    for index in range(1, surplus + 1):
        questions.append(
            _fixture_question(
                f"g6v1u1-{next_id:03d}",
                "T4",
                2,
                f"备用第 {index} 道单项选择题。",
                options=["甲", "乙", "丙", "丁"],
            )
        )
        next_id += 1
        questions.append(
            _fixture_question(
                f"g6v1u1-{next_id:03d}",
                "T7",
                2,
                f"备用第 {index} 道默写题。",
            )
        )
        next_id += 1

    bank = {"schema_version": 1, "grade": 6, "volume": 1, "unit": 1, "questions": questions}
    target = data_copy / "questions" / "grade-6-vol-1" / "unit-1.yaml"
    target.write_text(
        yaml.safe_dump(bank, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )

    profile = {
        "schema_version": 1,
        "profiles": [
            {
                "id": "fixture-g6v1-midterm",
                "grade": 6,
                "volume": 1,
                "exam": "midterm",
                "total_score": 100,
                "time_minutes": 90,
                "notice": "夹具卷，仅供测试。",
                "default_units": [1],
                "sections": [
                    {
                        "key": "accumulate",
                        "title": "积累与运用",
                        "score": 40,
                        "items": [
                            {"type_code": "T4", "count": 10, "score": 2},
                            {"type_code": "T7", "count": 5, "score": 2},
                            {"type_code": "T6", "count": 5, "score": 2},
                        ],
                    },
                    {
                        "key": "reading",
                        "title": "阅读",
                        "score": 30,
                        "items": [{"type_code": "T8", "count": 10, "score": 3}],
                    },
                    {
                        "key": "expression",
                        "title": "表达",
                        "score": 30,
                        "items": [{"type_code": "T16", "count": 1, "score": 30}],
                    },
                ],
            }
        ],
    }
    (data_copy / "config" / "paper-profiles.yaml").write_text(
        yaml.safe_dump(profile, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )


@pytest.fixture
def full_client(data_copy: Path, out_dir: Path):
    _install_full_bank(data_copy)
    return _app(data_copy, out_dir).test_client()


def _generated_id(client, form=None, path="/paper") -> str:
    response = client.post(path, data=form or FULL_FORM)
    assert response.status_code in (302, 303), response.data[:600]
    return response.headers["Location"].rsplit("/", 1)[-1]


def test_real_form_submission_reaches_preview_and_download(full_client, out_dir: Path):
    paper_id = _generated_id(full_client)

    stored = out_dir / "papers" / f"{paper_id}.json"
    assert stored.is_file()
    payload = json.loads(stored.read_text(encoding="utf-8"))
    assert payload["academic_year"] == "2026-2027"
    assert "2026-2027学年" in payload["title"]
    assert payload["exam"] == "midterm"

    preview = full_client.get(f"/paper/{paper_id}")
    assert preview.status_code == 200
    assert "2026-2027学年" in preview.get_data(as_text=True)

    download = full_client.get(f"/paper/{paper_id}/docx")
    assert download.status_code == 200
    assert "wordprocessingml" in download.headers["Content-Type"]
    document = Document(io.BytesIO(download.data))
    assert document.paragraphs


def test_downloaded_docx_equals_direct_render_of_the_same_paper(
    full_client, out_dir: Path, tmp_path: Path
):
    """等价测试：`GET /paper/<id>/docx` 必须是 `render_paper` 对同一份 Paper 的产物。

    逐部件比较（含 `word/document.xml`），不是「看起来差不多」。
    """
    paper_id = _generated_id(full_client)
    paper = read_paper_json(out_dir / "papers" / f"{paper_id}.json")
    direct = render_paper(paper, tmp_path / "direct.docx")

    downloaded = full_client.get(f"/paper/{paper_id}/docx").data
    with (
        zipfile.ZipFile(direct) as expected,
        zipfile.ZipFile(io.BytesIO(downloaded)) as actual,
    ):
        assert sorted(expected.namelist()) == sorted(actual.namelist())
        for name in sorted(expected.namelist()):
            assert expected.read(name) == actual.read(name), name


# --------------------------------------------------------------------------
# 学年：不预填死年份，按当前日期推导、显示、可改，请求必须显式带上
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("today", "expected"),
    [
        (date(2026, 12, 14), "2026-2027"),  # 秋季学期 → 当年开始
        (date(2027, 3, 1), "2026-2027"),  # 春季学期 → 上一年开始
        (date(2027, 9, 1), "2027-2028"),
    ],
)
def test_home_academic_year_default_derives_from_today(
    data_copy: Path, out_dir: Path, today: date, expected: str
):
    app = create_app(
        data_dir=data_copy,
        out_dir=out_dir,
        pdf_converter=RecordingConverter(succeed=False),
        today=today,
    )
    html = app.test_client().get("/").get_data(as_text=True)
    assert f'value="{expected}"' in html
    assert "默认是当前学年" in html


def test_missing_academic_year_is_required_not_silently_filled(client, out_dir: Path):
    data = {**MIDTERM_FORM}
    data.pop("academic_year")
    response = client.post("/paper", data=data)
    html = response.get_data(as_text=True)

    assert response.status_code == 400
    assert "学年" in html
    assert "2025-2026" in html  # 仍然给出写法示例，而不是自己填一个
    assert "Traceback" not in html
    assert _papers(out_dir) == []


# --------------------------------------------------------------------------
# 已支持范围：只有 selection 一处真相
# --------------------------------------------------------------------------


def test_exam_choices_are_derived_from_selection_scope(
    data_copy: Path, out_dir: Path, monkeypatch
):
    monkeypatch.setattr(selection_scope, "V1_PAPER_TYPES", frozenset({PaperType.MIDTERM}))
    html = _app(data_copy, out_dir).test_client().get("/").get_data(as_text=True)

    assert 'value="midterm"' in html
    assert 'value="final"' not in html


def test_grade_volume_choices_are_derived_from_selection_scope(
    data_copy: Path, out_dir: Path, monkeypatch
):
    monkeypatch.setattr(selection_scope, "V1_GRADES", frozenset({5, 6}))
    html = _app(data_copy, out_dir).test_client().get("/").get_data(as_text=True)

    assert "五年级上" in html
    assert "六年级下" in html


# --------------------------------------------------------------------------
# 错误分支：每种失败都要有中文页面、不落盘
# --------------------------------------------------------------------------


def test_grade_outside_v1_is_rejected_in_chinese(client, out_dir: Path):
    response = client.post("/paper", data={**MIDTERM_FORM, "grade_volume": "5-1"})
    html = response.get_data(as_text=True)

    assert response.status_code == 400
    assert "只支持六年级" in html
    assert "生成试卷" in html  # 回到表单可以改
    assert "Traceback" not in html
    assert _papers(out_dir) == []


def test_six_down_without_curriculum_shows_data_gap(client, out_dir: Path):
    response = client.post("/paper", data={**MIDTERM_FORM, "grade_volume": "6-2"})
    html = response.get_data(as_text=True)

    assert response.status_code == 400
    assert "教材目录" in html
    assert "Traceback" not in html
    assert _papers(out_dir) == []


def test_broken_profile_is_reported_in_chinese_without_output(data_copy: Path, out_dir: Path):
    profiles = data_copy / "config" / "paper-profiles.yaml"
    text = profiles.read_text(encoding="utf-8")
    # 六上期中：T4 题量 6 → 5，部分分值就不再等于 30，配比自相矛盾。
    text = text.replace(
        "{type_code: T4, count: 6, score: 2}", "{type_code: T4, count: 5, score: 2}", 1
    )
    profiles.write_text(text, encoding="utf-8", newline="\n")

    response = _app(data_copy, out_dir).test_client().post("/paper", data=MIDTERM_FORM)
    html = response.get_data(as_text=True)

    assert response.status_code == 400
    assert "配比" in html
    assert "Traceback" not in html
    assert _papers(out_dir) == []


def test_sample_data_error_is_explained_in_chinese(client, out_dir: Path, monkeypatch):
    def boom(*args, **kwargs):
        raise SampleDataError("样例数据坏了")

    monkeypatch.setattr(web_app, "load_sample_paper", boom)
    response = client.post("/sample-paper")
    html = response.get_data(as_text=True)

    assert response.status_code == 400
    assert "示例卷" in html
    assert "Traceback" not in html
    assert _papers(out_dir) == []


# --------------------------------------------------------------------------
# 产物落盘：渲染失败不许留「点进去就 400」的幽灵记录
# --------------------------------------------------------------------------


def test_render_failure_leaves_no_json_and_no_history_entry(
    client, out_dir: Path, monkeypatch
):
    def boom(paper, path, *args, **kwargs):
        raise UnsupportedAnswerAreaError("这份卷子里有题目的作答区还没有排版支持排版")

    monkeypatch.setattr(web_app, "render_paper", boom)
    response = client.post("/sample-paper")
    html = response.get_data(as_text=True)

    assert response.status_code == 400
    assert "作答区" in html
    assert _papers(out_dir) == []
    papers_dir = out_dir / "papers"
    assert not (papers_dir.is_dir() and any(papers_dir.glob("*.docx")))

    history = client.get("/papers").get_data(as_text=True)
    assert SAMPLE_TITLE not in history


# --------------------------------------------------------------------------
# 硬规则：web/ 是界面层，不得碰 Word / OOXML
# --------------------------------------------------------------------------


def test_web_layer_does_not_import_docx_or_lxml(repo_root: Path):
    web_dir = repo_root / "src" / "teacher_tiku" / "web"
    forbidden = {"docx", "lxml"}
    offenders: list[str] = []
    for path in web_dir.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            else:
                continue
            for module in modules:
                if module.split(".")[0] in forbidden:
                    offenders.append(f"{path.name} → {module}")
    assert offenders == [], offenders


def test_vendored_htmx_documents_version_source_and_license():
    readme = REPO_ROOT / "src" / "teacher_tiku" / "web" / "static" / "README.md"
    text = readme.read_text(encoding="utf-8")

    assert "htmx" in text.lower()
    assert "1.9.12" in text
    assert "https://" in text
    assert "BSD-2" in text


# --------------------------------------------------------------------------
# 本机形态：同源校验与非回环地址告警
# --------------------------------------------------------------------------


def test_cross_origin_form_post_is_rejected(client, out_dir: Path):
    response = client.post("/sample-paper", headers={"Origin": "http://192.168.1.9:8000"})
    html = response.get_data(as_text=True)

    assert response.status_code == 403
    assert "来源" in html
    assert _papers(out_dir) == []


def test_same_origin_form_post_is_allowed(client):
    response = client.post("/sample-paper", headers={"Origin": "http://localhost"})

    assert response.status_code in (302, 303)


def test_non_loopback_host_warns_about_exposure():
    from teacher_tiku.cli.main import exposure_warning

    assert exposure_warning("127.0.0.1") is None
    assert exposure_warning("localhost") is None
    assert exposure_warning("::1") is None

    warning = exposure_warning("0.0.0.0")
    assert warning is not None
    assert "局域网" in warning
    assert "鉴权" in warning


def test_busy_conversion_shows_hint_instead_of_starting_a_second_one(
    data_copy: Path, out_dir: Path
):
    """soffice 转换要几十秒：已经有转换在跑时，第二次预览不排队、不重复起进程。"""
    converter = RecordingConverter(succeed=True)
    client = _app(data_copy, out_dir, converter).test_client()
    paper_id = _generate_sample(client)

    assert web_app._PDF_LOCK.acquire(blocking=False)
    try:
        html = client.get(f"/paper/{paper_id}").get_data(as_text=True)
        pdf = client.get(f"/paper/{paper_id}/pdf")
    finally:
        web_app._PDF_LOCK.release()

    assert "正在转换" in html
    assert "下载 Word 试卷" in html
    assert converter.calls == []
    assert pdf.status_code == 302


# --------------------------------------------------------------------------
# LSYE-43：PDF 转换异常（含 cleanup 阶段）不得把预览页打成 500
# --------------------------------------------------------------------------


class RaisingConverter:
    """模拟转换器抛异常：Windows 上 soffice 退出后清理 profile 时报 WinError 145。"""

    def __init__(self, *, write_pdf_before_raising: bool = False) -> None:
        self.write_pdf_before_raising = write_pdf_before_raising
        self.calls: list[tuple[Path, Path]] = []

    def __call__(self, docx_path: Path, pdf_path: Path) -> bool:
        self.calls.append((Path(docx_path), Path(pdf_path)))
        if self.write_pdf_before_raising:
            Path(pdf_path).write_bytes(b"%PDF-1.4\n% partial\n")
        raise OSError(145, "目录不是空的")


def test_preview_stays_200_and_degrades_when_converter_raises(data_copy, out_dir):
    converter = RaisingConverter()
    client = _app(data_copy, out_dir, converter).test_client()
    paper_id = _generate_sample(client)

    response = client.get(f"/paper/{paper_id}")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "近似预览，以 Word 文件为准" in html
    assert "<iframe" not in html
    assert "下载 Word 试卷" in html
    assert "Traceback" not in html
    assert len(converter.calls) == 1

    # 异常之后锁必须已经释放，下一次请求还能再次尝试转换。
    again = client.get(f"/paper/{paper_id}")
    assert again.status_code == 200
    assert len(converter.calls) == 2

    pdf = client.get(f"/paper/{paper_id}/pdf")
    assert pdf.status_code == 302
    assert pdf.headers["Location"].endswith(f"/paper/{paper_id}")


def test_preview_degrades_even_when_converter_raises_after_writing_pdf(
    data_copy, out_dir
):
    converter = RaisingConverter(write_pdf_before_raising=True)
    client = _app(data_copy, out_dir, converter).test_client()
    paper_id = _generate_sample(client)

    response = client.get(f"/paper/{paper_id}")
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "近似预览，以 Word 文件为准" in html
    assert "<iframe" not in html
    assert not (out_dir / "papers" / f"{paper_id}.pdf").exists()


def test_convert_to_pdf_cleanup_failure_does_not_change_result(
    monkeypatch, tmp_path: Path
):
    source = tmp_path / "paper.docx"
    source.write_bytes(b"docx")
    target = tmp_path / "out" / "papers" / "paper.pdf"

    created: list[Path] = []
    real_mkdtemp = web_pdf.tempfile.mkdtemp

    def recording_mkdtemp(*args, **kwargs):
        path = Path(real_mkdtemp(*args, **kwargs))
        created.append(path)
        return str(path)

    monkeypatch.setattr(web_pdf.tempfile, "mkdtemp", recording_mkdtemp)
    monkeypatch.setattr(web_pdf, "find_soffice", lambda: "soffice")

    def fake_run(command, **kwargs):
        outdir = Path(command[command.index("--outdir") + 1])
        profile_arg = next(
            part for part in command if part.startswith("-env:UserInstallation=")
        )
        assert profile_arg.endswith("/profile")
        profile = outdir / "profile"
        assert profile.is_dir(), "转换前 profile 目录必须先建好"
        probe = profile / "write-check.txt"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        (outdir / "paper.pdf").write_bytes(b"%PDF-1.4\n% fake\n")
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(web_pdf.subprocess, "run", fake_run)

    real_rmtree = shutil.rmtree

    def failing_rmtree(path, *args, **kwargs):
        raise OSError(145, "目录不是空的")

    monkeypatch.setattr(web_pdf.shutil, "rmtree", failing_rmtree)
    try:
        assert web_pdf.convert_to_pdf(source, target) is True
    finally:
        monkeypatch.undo()
        for path in created:
            real_rmtree(path, ignore_errors=True)

    assert target.read_bytes().startswith(b"%PDF")
    assert created, "没有创建临时工作目录"
    for path in created:
        resolved = path.resolve()
        assert not resolved.is_relative_to(REPO_ROOT.resolve())
        assert len(str(resolved)) < 90
        assert len(str((resolved / "profile").resolve())) < 90
        # LSYE-44：临时目录必须落在短的系统/用户临时目录，不再优先用 out/.tmp。
        assert path.parent != tmp_path / "out" / ".tmp"
        assert not (tmp_path / "out" / ".tmp").exists()


# --------------------------------------------------------------------------
# LSYE-44：临时 profile 必须在短路径下，长路径会让 LibreOffice 在 Windows 崩溃
# --------------------------------------------------------------------------


def test_make_workdir_returns_short_system_temp_path_outside_repo(tmp_path: Path):
    target = tmp_path / "out" / "papers" / "paper.pdf"

    workdir = web_pdf._make_workdir(target)
    try:
        resolved = workdir.resolve()
        assert not resolved.is_relative_to(REPO_ROOT.resolve())
        assert resolved != REPO_ROOT.resolve()
        assert len(str(resolved)) < 90
        assert len(str((resolved / "profile").resolve())) < 90
        assert resolved.parent != (tmp_path / "out" / ".tmp").resolve()
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def test_make_workdir_falls_back_to_out_tmp_only_when_system_temp_unwritable(
    monkeypatch, tmp_path: Path
):
    target = tmp_path / "out" / "papers" / "paper.pdf"
    fallback = tmp_path / "out" / ".tmp"
    real_mkdtemp = web_pdf.tempfile.mkdtemp
    calls: list[Path] = []

    def fake_mkdtemp(*args, **kwargs):
        directory = Path(kwargs["dir"])
        calls.append(directory)
        if directory != fallback:
            raise OSError(13, "系统临时目录不可写")
        return real_mkdtemp(*args, **kwargs)

    monkeypatch.setattr(web_pdf.tempfile, "mkdtemp", fake_mkdtemp)

    workdir = web_pdf._make_workdir(target)
    try:
        assert workdir.parent == fallback
        assert any(directory != fallback for directory in calls)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def test_convert_to_pdf_real_libreoffice_smoke(tmp_path: Path):
    """本机有 LibreOffice 时做一次真实转换；CI 没有 LO 就跳过（不假绿）。"""
    if web_pdf.find_soffice() is None:
        pytest.skip("本机没有 LibreOffice：真实转换冒烟只在装了 LO 的机器上跑（CI 不装）")

    source = tmp_path / "smoke.docx"
    document = Document()
    document.add_paragraph("春眠不觉晓，处处闻啼鸟。")
    document.save(source)

    target = tmp_path / "smoke.pdf"
    assert web_pdf.convert_to_pdf(source, target) is True
    assert target.is_file()
    assert target.stat().st_size > 0
    assert target.read_bytes().startswith(b"%PDF")


def test_find_soffice_returns_none_when_no_candidate_exists(monkeypatch):
    """缺 LibreOffice 时必须老老实实返回 None，不能在 Linux 上抛 TypeError。"""
    monkeypatch.setattr(web_pdf.shutil, "which", lambda name: None)
    monkeypatch.setattr(web_pdf, "_windows_candidates", lambda: [])
    monkeypatch.setattr(web_pdf, "_LINUX_CANDIDATES", ("/nonexistent/soffice",))

    assert web_pdf.find_soffice() is None


# --------------------------------------------------------------------------
# LSYE-43：Web 每次生成默认随机 seed；显式 seed 可复现
# --------------------------------------------------------------------------


@pytest.fixture
def random_client(data_copy: Path, out_dir: Path):
    _install_full_bank(data_copy, surplus=5)
    return _app(data_copy, out_dir).test_client()


def _payload(out_dir: Path, paper_id: str) -> dict:
    return json.loads(
        (out_dir / "papers" / f"{paper_id}.json").read_text(encoding="utf-8")
    )


def _question_ids(payload: dict) -> set[str]:
    return {
        question["source_id"]
        for section in payload["sections"]
        for question in section["questions"]
    }


def test_two_web_generations_without_seed_use_different_seeds_and_questions(
    random_client, out_dir: Path
):
    first_id = _generated_id(random_client)
    second_id = _generated_id(random_client)
    first = _payload(out_dir, first_id)
    second = _payload(out_dir, second_id)

    assert isinstance(first["seed"], int)
    assert isinstance(second["seed"], int)
    assert first["seed"] != second["seed"]
    assert _question_ids(first) != _question_ids(second)


def test_same_explicit_seed_reproduces_identical_paper_json(
    random_client, out_dir: Path
):
    form = {**FULL_FORM, "seed": "20261214"}
    first_id = _generated_id(random_client, form)
    second_id = _generated_id(random_client, form)

    first_bytes = (out_dir / "papers" / f"{first_id}.json").read_bytes()
    second_bytes = (out_dir / "papers" / f"{second_id}.json").read_bytes()
    assert first_bytes == second_bytes
    assert _payload(out_dir, first_id)["seed"] == 20261214


def test_explicit_seed_via_query_parameter_is_honored(random_client, out_dir: Path):
    response = random_client.post("/paper?seed=4321", data=FULL_FORM)
    assert response.status_code in (302, 303), response.data[:400]
    paper_id = response.headers["Location"].rsplit("/", 1)[-1]

    assert _payload(out_dir, paper_id)["seed"] == 4321


def test_preview_shows_seed_of_generated_paper(random_client, out_dir: Path):
    paper_id = _generated_id(random_client, {**FULL_FORM, "seed": "123456"})

    html = random_client.get(f"/paper/{paper_id}").get_data(as_text=True)
    assert "本题组 seed：123456" in html


def test_invalid_seed_is_explained_in_chinese(random_client, out_dir: Path):
    response = random_client.post("/paper", data={**FULL_FORM, "seed": "abc"})
    html = response.get_data(as_text=True)

    assert response.status_code == 400
    assert "随机种子" in html
    assert "整数" in html
    assert "Traceback" not in html
    assert _papers(out_dir) == []


def test_sample_paper_also_records_a_random_seed_each_time(client, out_dir: Path):
    first_id = _generate_sample(client)
    second_id = _generate_sample(client)
    first = _payload(out_dir, first_id)
    second = _payload(out_dir, second_id)

    assert isinstance(first["seed"], int)
    assert isinstance(second["seed"], int)
    assert first["seed"] != second["seed"]


# --------------------------------------------------------------------------
# LSYE-45：等待要有反馈、简化预览补齐内容、PDF 就绪后自动替换
# --------------------------------------------------------------------------


class BlockingConverter:
    """慢转换替身：卡在 Event 上，直到测试放行才产出（或失败）。"""

    def __init__(self, *, succeed: bool = True) -> None:
        self.succeed = succeed
        self.release = threading.Event()
        self.calls: list[tuple[Path, Path]] = []

    def __call__(self, docx_path: Path, pdf_path: Path) -> bool:
        self.calls.append((Path(docx_path), Path(pdf_path)))
        self.release.wait(timeout=10)
        if not self.succeed:
            return False
        Path(pdf_path).write_bytes(b"%PDF-1.4\n% fake preview\n")
        return True


def _wait_for_conversion_state(
    client, paper_id: str, expected: set[str], timeout: float = 5.0
) -> dict:
    deadline = time.monotonic() + timeout
    payload: dict | None = None
    while time.monotonic() < deadline:
        response = client.get(f"/paper/{paper_id}/status")
        assert response.status_code == 200
        payload = response.get_json()
        assert payload is not None
        if payload["status"] in expected:
            return payload
        time.sleep(0.05)
    pytest.fail(f"等待状态 {sorted(expected)} 超时，最后状态：{payload}")


def _preview_fixture_paper(out_dir: Path) -> str:
    """一份带材料 / T2 拼音 / 三种作答区的夹具卷，用来验收简化预览的内容。"""
    paper_id = "20261215-1200-abcd"
    paper = Paper(
        title="2026-2027学年第一学期六年级语文期中试卷",
        grade="六年级上册",
        unit="第1–4单元",
        notice="测试用卷",
        total_score=37,
        seed=123,
        exam="midterm",
        academic_year="2026-2027",
        sections=[
            PaperSection(
                number="一",
                title="看拼音，写词语",
                questions=[
                    PaperQuestion(
                        number=1,
                        stem="读拼音，写词语。",
                        answer="绿毯",
                        question_type="看拼音写词语",
                        answer_area=AnswerArea.TIANZIGE,
                        score=3,
                        type_code="T2",
                        answer_blanks=["绿毯"],
                        pinyin_hints=["lǜ tǎn"],
                    )
                ],
            ),
            PaperSection(
                number="二",
                title="阅读",
                materials=[
                    PaperMaterial(
                        id="m-g6v1u1-001",
                        title="草原",
                        body="这次，我看到了草原。那里的天比别处的更可爱。",
                    )
                ],
                questions=[
                    PaperQuestion(
                        number=2,
                        stem="读短文，回答问题：作者看到了什么？",
                        answer="示例答案",
                        question_type="课内阅读",
                        answer_area=AnswerArea.LINE,
                        score=4,
                        type_code="T13",
                        material_id="m-g6v1u1-001",
                    )
                ],
            ),
            PaperSection(
                number="三",
                title="习作",
                questions=[
                    PaperQuestion(
                        number=3,
                        stem="习作：写一件小事。",
                        answer="示例答案",
                        question_type="习作",
                        answer_area=AnswerArea.ESSAY_GRID,
                        score=30,
                        type_code="T16",
                    )
                ],
            ),
        ],
    )
    write_paper_json(paper, out_dir / "papers" / f"{paper_id}.json")
    return paper_id


def test_home_form_has_generating_loading_hook(client):
    html = client.get("/").get_data(as_text=True)

    assert "正在生成试卷，请稍候…" in html
    assert 'id="generate-progress"' in html
    assert 'data-loading-text="正在生成试卷，请稍候…"' in html
    assert "disabled" in html


def test_preview_returns_loading_page_quickly_while_pdf_converts(
    data_copy: Path, out_dir: Path
):
    converter = BlockingConverter(succeed=True)
    client = _app(data_copy, out_dir, converter).test_client()
    paper_id = _generate_sample(client)

    try:
        started = time.monotonic()
        response = client.get(f"/paper/{paper_id}")
        elapsed = time.monotonic() - started
        html = response.get_data(as_text=True)

        assert response.status_code == 200
        assert elapsed < 2.0, elapsed
        assert "正在转换" in html
        assert 'http-equiv="refresh"' not in html
        assert "location.reload" not in html
        assert f'data-status-url="/paper/{paper_id}/status"' in html
        assert SAMPLE_TITLE in html
        assert "看拼音，写词语" in html
        assert "田字格 ×2" in html
        assert "作答横线 ×" in html
        assert "转换 PDF 预览" in html
        assert "<iframe" not in html
        assert len(converter.calls) == 1

        status = client.get(f"/paper/{paper_id}/status").get_json()
        assert status["status"] == "converting"
        assert status["pdf_ready"] is False
        assert "转换 PDF 预览" in status["stage_label"]

        converter.release.set()
        ready = _wait_for_conversion_state(client, paper_id, {"ready"})
        assert ready["pdf_ready"] is True
        assert ready["status"] == "ready"

        after = client.get(f"/paper/{paper_id}")
        after_html = after.get_data(as_text=True)
        assert after.status_code == 200
        assert "<iframe" in after_html
        assert f"/paper/{paper_id}/pdf" in after_html
        assert "正在转换" not in after_html
        assert len(converter.calls) == 1
    finally:
        converter.release.set()


def test_preview_shows_fallback_on_next_request_after_slow_conversion_fails(
    data_copy: Path, out_dir: Path, monkeypatch
):
    monkeypatch.setattr(web_app, "find_soffice", lambda: "soffice")
    converter = BlockingConverter(succeed=False)
    client = _app(data_copy, out_dir, converter).test_client()
    paper_id = _generate_sample(client)

    try:
        first = client.get(f"/paper/{paper_id}")
    finally:
        converter.release.set()

    first_html = first.get_data(as_text=True)
    assert first.status_code == 200
    assert "正在转换" in first_html
    assert "近似预览" not in first_html
    assert SAMPLE_TITLE in first_html

    failed = _wait_for_conversion_state(client, paper_id, {"failed"})
    assert failed["pdf_ready"] is False

    second = client.get(f"/paper/{paper_id}")
    html = second.get_data(as_text=True)
    assert second.status_code == 200
    assert "正在转换" not in html
    assert "近似预览，以 Word 文件为准" in html
    assert "PDF 预览转换失败，已用简化预览代替" in html


def test_fallback_preview_shows_materials_pinyin_answer_areas_and_disclaimer(
    data_copy: Path, out_dir: Path, monkeypatch
):
    monkeypatch.setattr(web_app, "find_soffice", lambda: "soffice")
    paper_id = _preview_fixture_paper(out_dir)
    client = _app(
        data_copy, out_dir, RecordingConverter(succeed=False)
    ).test_client()

    response = client.get(f"/paper/{paper_id}")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "简化预览，不含格线/分页；请以下载的 Word 为准" in html
    assert "PDF 预览转换失败，已用简化预览代替" in html
    assert "没有可用的 PDF 转换工具" not in html
    assert "这次，我看到了草原" in html
    assert "草原" in html
    assert "拼音提示" in html
    assert "lǜ tǎn" in html
    assert "田字格 ×2" in html
    assert "作答横线 ×2" in html
    assert "作文格 ×460 格" in html
    assert "绿毯" not in html
    assert "示例答案" not in html


def test_fallback_says_no_tool_only_when_soffice_is_missing(
    data_copy: Path, out_dir: Path, monkeypatch
):
    monkeypatch.setattr(web_app, "find_soffice", lambda: None)
    client = _app(
        data_copy, out_dir, RecordingConverter(succeed=False)
    ).test_client()
    paper_id = _generate_sample(client)

    html = client.get(f"/paper/{paper_id}").get_data(as_text=True)

    assert "没有可用的 PDF 转换工具" in html
    assert "PDF 预览转换失败，已用简化预览代替" not in html
    assert "简化预览，不含格线/分页；请以下载的 Word 为准" in html


def test_pdf_conversion_failure_reason_is_logged(
    data_copy: Path, out_dir: Path, monkeypatch, caplog
):
    monkeypatch.setattr(web_app, "find_soffice", lambda: "soffice")
    converter = RecordingConverter(succeed=False)
    client = _app(data_copy, out_dir, converter).test_client()
    paper_id = _generate_sample(client)

    with caplog.at_level(logging.WARNING, logger=web_app.logger.name):
        html = client.get(f"/paper/{paper_id}").get_data(as_text=True)

    assert "PDF 预览转换失败" in html
    assert any(
        "PDF 预览转换失败" in record.message for record in caplog.records
    ), [record.message for record in caplog.records]


# --------------------------------------------------------------------------
# LSYE-46：预览页局部轮询（去掉 meta refresh 整页闪动）
# --------------------------------------------------------------------------


def test_preview_loading_page_polls_status_in_place_without_meta_refresh(
    data_copy: Path, out_dir: Path
):
    converter = BlockingConverter(succeed=True)
    client = _app(data_copy, out_dir, converter).test_client()
    paper_id = _generate_sample(client)

    try:
        html = client.get(f"/paper/{paper_id}").get_data(as_text=True)
    finally:
        converter.release.set()

    assert 'http-equiv="refresh"' not in html
    assert "http-equiv" not in html
    assert f'data-status-url="/paper/{paper_id}/status"' in html
    assert f'data-pdf-url="/paper/{paper_id}/pdf"' in html
    assert "fetch(" in html
    assert "location.reload" not in html
    assert 'createElement("iframe")' in html
    # 只更新进度块：文字版题目清单仍在 loading 页上，等 PDF 就绪再换成 iframe。
    assert SAMPLE_TITLE in html
    assert "看拼音，写词语" in html
    assert "<iframe" not in html


def test_preview_loading_progress_block_has_fixed_height(data_copy: Path, out_dir: Path):
    converter = BlockingConverter(succeed=True)
    client = _app(data_copy, out_dir, converter).test_client()
    paper_id = _generate_sample(client)

    try:
        html = client.get(f"/paper/{paper_id}").get_data(as_text=True)
    finally:
        converter.release.set()

    assert html.count('class="progress-stage ') == 5
    css = STYLESHEET.read_text(encoding="utf-8")
    match = re.search(r"\.progress-stages\s*\{([^}]*)\}", css)
    assert match is not None, "缺少 .progress-stages 样式"
    assert re.search(r"\b(min-)?height\s*:", match.group(1)), (
        "进度块要有固定高度，避免轮询更新时下方文字清单跳动"
    )


def test_preview_polling_stops_and_shows_degraded_state_after_conversion_failure(
    data_copy: Path, out_dir: Path, monkeypatch
):
    monkeypatch.setattr(web_app, "find_soffice", lambda: "soffice")
    converter = BlockingConverter(succeed=False)
    client = _app(data_copy, out_dir, converter).test_client()
    paper_id = _generate_sample(client)

    try:
        loading = client.get(f"/paper/{paper_id}").get_data(as_text=True)
    finally:
        converter.release.set()

    assert 'http-equiv="refresh"' not in loading
    assert "location.reload" not in loading
    script = loading.split("<script>", 1)[1].split("</script>", 1)[0]
    failed_branch = re.search(
        r'if \(data\.status === "failed"\)\s*\{([^}]*)\}', script
    )
    assert failed_branch is not None, "轮询脚本要单独处理转换失败"
    assert "showDegraded" in failed_branch.group(1)
    assert "scheduleNext" not in failed_branch.group(1), "失败后不能再排下一次轮询"
    assert "showProgress" not in failed_branch.group(1), "失败后不能继续转圈"

    failed = _wait_for_conversion_state(client, paper_id, {"failed"})
    assert failed["pdf_ready"] is False

    degraded = client.get(f"/paper/{paper_id}").get_data(as_text=True)
    assert "近似预览，以 Word 文件为准" in degraded
    assert "PDF 预览转换失败，已用简化预览代替" in degraded
    assert "data-status-url" not in degraded
    assert "fetch(" not in degraded
    assert 'http-equiv="refresh"' not in degraded


def test_preview_polling_retries_silently_with_backoff_on_status_errors():
    template = (TEMPLATES / "preview.html").read_text(encoding="utf-8")
    assert "alert(" not in template

    catch_match = re.search(
        r"\.catch\(function\s*\(\)\s*\{([^}]*)\}", template, re.DOTALL
    )
    assert catch_match is not None, "轮询要有失败重试分支"
    catch_body = catch_match.group(1)
    assert "scheduleNext" in catch_body, "请求失败要静默安排下一次重试"
    assert "delay * 2" in catch_body and "MAX_DELAY" in catch_body, (
        "请求失败要退避重试，不能立即死循环"
    )
