"""Feature 003 的测试：Web 出卷界面（M0 选范围 → 生成 → 下载；M1 预览 / 缺题 / 历史）。

TDD：本文件先于实现存在（`specs/003-web-ui/tasks.md` T001–T003）。实现前全红是**预期状态**，
红的原因必须是「界面层还没实现」，不是数据问题；不要删测试或放宽断言。

不碰仓库数据与仓库 `out/`：`data_copy` 复制到临时目录，产物目录也指到 `tmp_path`；
PDF 转换用注入的替身，测试不依赖本机是否装 LibreOffice。
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from urllib.parse import unquote

import pytest
from docx import Document

from teacher_tiku.cli.main import build_parser
from teacher_tiku.web import create_app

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


def test_midterm_with_real_data_shows_chinese_gap_list(client, out_dir: Path):
    response = client.post("/paper", data=MIDTERM_FORM)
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
    return {
        "home": client.get("/").get_data(as_text=True),
        "papers": client.get("/papers").get_data(as_text=True),
        "preview": client.get(f"/paper/{paper_id}").get_data(as_text=True),
        "missing": client.post("/paper", data=MIDTERM_FORM).get_data(as_text=True),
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
        "/paper",
        "/sample-paper",
        "/paper/<paper_id>",
        "/paper/<paper_id>/docx",
        "/paper/<paper_id>/pdf",
        "/papers",
    } <= rules
