"""Web 出卷界面（feature 003）：Flask 应用工厂 + 路由。

分工：本模块只做**界面层**——表单、路由、文件响应、中文提示。组卷调用
`assembly.paper.build_paper`，渲染调用 `render.docx.render_paper`，抽样范围仍是
`selection` 的 V1 闸门；这里不重写渲染、不复制第二套卷面逻辑。

产物落 `out/papers/`：`<id>.json` 是事实来源，`<id>.docx` / `<id>.pdf` 是可重建缓存。
"""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from flask import Flask, abort, redirect, render_template, request, send_file
from werkzeug.exceptions import HTTPException

from teacher_tiku.assembly.numbering import chinese_number
from teacher_tiku.assembly.paper import (
    InsufficientQuestionsError,
    PaperAssemblyError,
    PaperFileError,
    build_paper,
    read_paper_json,
    write_paper_json,
)
from teacher_tiku.assembly.sample import assemble_sample_paper
from teacher_tiku.data.repository import Repository, load_repository
from teacher_tiku.data.sample import SampleDataError, load_sample_paper
from teacher_tiku.models.paper import Paper
from teacher_tiku.models.paper_profile import normalize_academic_year
from teacher_tiku.render.docx import (
    UnsupportedAnswerAreaError,
    degraded_questions,
    render_paper,
)
from teacher_tiku.selection.selector import ScopeNotSupported, SelectionDataGap
from teacher_tiku.web.pdf import convert_to_pdf

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
DEFAULT_ACADEMIC_YEAR = "2025-2026"

DOCX_MIMETYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
PDF_MIMETYPE = "application/pdf"

EXAM_CHOICES: tuple[tuple[str, str], ...] = (("midterm", "期中"), ("final", "期末"))
GRADE_VOLUME_CHOICES: tuple[tuple[str, str], ...] = (
    ("6-1", "六年级上"),
    ("6-2", "六年级下"),
)
_EXAM_LABELS = dict(EXAM_CHOICES)
_EXAM_VALUES = frozenset(_EXAM_LABELS)
_GRADE_VOLUME_VALUES = frozenset(value for value, _ in GRADE_VOLUME_CHOICES)

# 试卷编号：时间戳 + 短随机（如 20261214-1030-a1b2）；同时是文件名前缀与 URL 段。
_PAPER_ID_RE = re.compile(r"\d{8}-\d{4}-[0-9a-f]{4}")


@dataclass(frozen=True)
class _Form:
    grade_volume: str
    exam: str
    academic_year: str
    units: str


def create_app(
    *,
    data_dir: str | Path | None = None,
    out_dir: str | Path | None = None,
    pdf_converter=None,
) -> Flask:
    """建 Web 应用。

    :param data_dir: 题库数据根目录；不给则按 CLI 的规则从当前目录向上找 `data/`。
    :param out_dir: 产物目录；不给则用当前目录下的 `out/`。测试传临时目录。
    :param pdf_converter: `(docx, pdf) -> bool` 的转换函数；测试可注入替身，
        不依赖本机是否装 LibreOffice。
    """
    app = Flask(__name__)
    repo = load_repository(data_dir)
    out_root = Path(out_dir) if out_dir is not None else Path.cwd() / "out"
    converter = pdf_converter or convert_to_pdf

    # ---- GET /：出卷表单，范围默认值来自配比数据 -----------------------
    @app.get("/")
    def index():
        form = _initial_form(repo, request.args)
        return render_template(
            "index.html",
            form=form,
            exams=EXAM_CHOICES,
            volumes=GRADE_VOLUME_CHOICES,
            error=None,
            units=form.units,
        )

    # ---- GET /scope：改卷型/册次时，HTMX 只刷新「范围」默认值 ---------
    @app.get("/scope")
    def scope_fragment():
        grade_volume = request.args.get("grade_volume", "6-1")
        exam = request.args.get("exam", "midterm")
        grade, volume = _split_grade_volume(grade_volume)
        if exam not in _EXAM_VALUES:
            exam = "midterm"
        units = _default_units(repo, grade, volume, exam)
        return render_template("_units_field.html", units=units)

    # ---- POST /paper：组卷 → 预览；缺题 → 中文缺题页 -------------------
    @app.post("/paper")
    def create_paper():
        raw = request.form
        form = _Form(
            grade_volume=(raw.get("grade_volume") or "").strip() or "6-1",
            exam=(raw.get("exam") or "").strip(),
            academic_year=(raw.get("academic_year") or "").strip(),
            units=(raw.get("units") or "").strip(),
        )
        grade, volume = _split_grade_volume(form.grade_volume)
        if grade is None:
            return _form_error("请选择年级和册次（目前支持六年级上册、下册）。", form)

        if form.exam not in _EXAM_VALUES:
            if form.exam in {"unit", "topic", "单元", "专项"}:
                return _form_error(
                    "单元卷、专项练习卷还没有开放，目前只支持期中卷和期末卷。", form
                )
            return _form_error("请选择卷型：期中卷或期末卷。", form)

        try:
            year = normalize_academic_year(form.academic_year)
        except ValueError:
            return _form_error(
                "学年要写成「2025-2026」（两个连续学年，半角连字符），例如 2025-2026。",
                form,
            )

        try:
            units = _parse_units(form.units)
        except ValueError:
            return _form_error(
                "范围只填单元号，用逗号分隔（例如 1,2,3,4）；不填表示全册。", form
            )

        scope_label = _scope_label(grade, volume, form.exam, units)
        try:
            paper = build_paper(
                repo,
                grade=grade,
                volume=volume,
                exam=form.exam,
                units=units,
                academic_year=year,
            )
        except InsufficientQuestionsError as exc:
            return (
                render_template(
                    "missing.html",
                    scope_label=scope_label,
                    gaps=[
                        {
                            "section_title": gap.section_title,
                            "type_code": gap.type_code,
                            "type_name": gap.type_name,
                            "needed": gap.needed,
                            "available": gap.available,
                            "missing": gap.missing,
                            "required_score": gap.required_score,
                        }
                        for gap in exc.gaps
                    ],
                    back_url=_back_to_form_url(form),
                ),
                200,
            )
        except ScopeNotSupported:
            return _form_error(
                "目前只支持六年级上册、下册的期中卷和期末卷。", form
            )
        except SelectionDataGap:
            return _form_error(
                "这个年级册次的教材目录还没有准备好，暂时出不了卷；可以先选六年级上册。",
                form,
            )
        except PaperAssemblyError:
            return _form_error(
                "这份卷子的配比还不完整，暂时生成不了；请联系维护者检查配比后重试。",
                form,
            )

        paper_id, error = _save_new_paper(out_root, paper)
        if error is not None:
            return _form_error(error, form)
        return redirect(f"/paper/{paper_id}", code=303)

    # ---- POST /sample-paper：固定样例卷，数据不全时也能点通 -----------
    @app.post("/sample-paper")
    def create_sample_paper():
        try:
            paper = assemble_sample_paper(load_sample_paper())
        except SampleDataError:
            return _page_error(
                "示例卷的数据读不出来，暂时看不了；这不影响用真实数据出卷。", 400
            )
        paper_id, error = _save_new_paper(out_root, paper)
        if error is not None:
            return _page_error(error, 400)
        return redirect(f"/paper/{paper_id}", code=303)

    # ---- GET /paper/<id>：预览（有 PDF 嵌 PDF，没有就近似 HTML） ------
    @app.get("/paper/<paper_id>")
    def preview_paper(paper_id: str):
        paper = _load_paper(out_root, paper_id)
        try:
            docx_path = _ensure_docx(out_root, paper_id, paper)
        except UnsupportedAnswerAreaError:
            return _page_error(
                "这份卷子里有题目的作答区还没有排版支持，暂时没有可预览的卷面。", 400
            )
        pdf_path = _papers_dir(out_root) / f"{paper_id}.pdf"
        if not pdf_path.is_file():
            converter(docx_path, pdf_path)  # 失败就降级，不挡下载
        degraded = [
            {
                "number": question.number,
                "question_type": question.question_type,
                "note": note,
            }
            for question, note in degraded_questions(paper)
        ]
        return render_template(
            "preview.html",
            paper=paper,
            paper_id=paper_id,
            pdf_ready=pdf_path.is_file(),
            degraded=degraded,
            exam_label=_exam_label(paper),
            academic_year=paper.academic_year or "—",
            created_at=_created_at_label(out_root, paper_id),
        )

    # ---- GET /paper/<id>/docx：下载（中文文件名不乱码） ----------------
    @app.get("/paper/<paper_id>/docx")
    def download_docx(paper_id: str):
        paper = _load_paper(out_root, paper_id)
        try:
            docx_path = _ensure_docx(out_root, paper_id, paper)
        except UnsupportedAnswerAreaError:
            return _page_error(
                "这份卷子里有题目的作答区还没有排版支持，暂时下载不了 Word 文件。", 400
            )
        ascii_name = f"paper-{paper_id}.docx"
        response = send_file(
            docx_path,
            mimetype=DOCX_MIMETYPE,
            as_attachment=True,
            download_name=ascii_name,
        )
        chinese_name = quote(f"{paper.title}.docx", safe="")
        response.headers["Content-Disposition"] = (
            f'attachment; filename="{ascii_name}"; '
            f"filename*=UTF-8''{chinese_name}"
        )
        return response

    # ---- GET /paper/<id>/pdf：返回缓存 PDF，不重复转换 -----------------
    @app.get("/paper/<paper_id>/pdf")
    def preview_pdf(paper_id: str):
        paper = _load_paper(out_root, paper_id)
        pdf_path = _papers_dir(out_root) / f"{paper_id}.pdf"
        if not pdf_path.is_file():
            try:
                docx_path = _ensure_docx(out_root, paper_id, paper)
            except UnsupportedAnswerAreaError:
                return _page_error(
                    "这份卷子里有题目的作答区还没有排版支持，暂时生成不了 PDF 预览。", 400
                )
            if not converter(docx_path, pdf_path):
                return redirect(f"/paper/{paper_id}")
        response = send_file(pdf_path, mimetype=PDF_MIMETYPE)
        response.headers["Content-Disposition"] = "inline"
        return response

    # ---- GET /papers：历史试卷，新的在前，可重新下载 -------------------
    @app.get("/papers")
    def list_papers():
        return render_template("papers.html", entries=_history(out_root))

    # ---- 中文错误页 -----------------------------------------------------
    @app.errorhandler(HTTPException)
    def handle_http_error(error: HTTPException):
        message = error.description if isinstance(error.description, str) else ""
        if not _has_chinese(message):
            message = {
                404: "找不到这个页面，可能是链接打错了。",
                405: "这个操作不支持，请回到首页重新开始。",
                500: "页面出错了，请回到首页重试。",
            }.get(error.code or 500, "页面打不开，请回到首页重试。")
        title = "找不到这份试卷" if error.code == 404 and "试卷" in message else "页面打不开"
        if error.code == 404 and "试卷" not in message:
            title = "找不到这个页面"
        return render_template("error.html", title=title, message=message), error.code

    @app.errorhandler(Exception)
    def handle_unexpected_error(error: Exception):
        # 兜底：界面层不允许把英文堆栈甩给老师。
        app.logger.exception("Web 界面未预期错误")
        return (
            render_template(
                "error.html",
                title="页面出错了",
                message="刚才的操作没有完成，请回到首页重新试一次；如果一直失败，请把这个问题告诉维护者。",
            ),
            500,
        )

    return app


# ---- 表单与范围 ---------------------------------------------------------


def _split_grade_volume(value: str) -> tuple[int | None, int | None]:
    if value not in _GRADE_VOLUME_VALUES:
        return None, None
    grade_text, volume_text = value.split("-", 1)
    return int(grade_text), int(volume_text)


def _parse_units(text: str) -> list[int] | None:
    cleaned = (text or "").replace("，", ",").strip()
    if not cleaned:
        return None
    units: list[int] = []
    for part in cleaned.split(","):
        chunk = part.strip()
        if not chunk:
            continue
        try:
            unit = int(chunk)
        except ValueError as exc:
            raise ValueError(chunk) from exc
        if unit < 1:
            raise ValueError(chunk)
        if unit not in units:
            units.append(unit)
    return units or None


def _initial_form(repo: Repository, params) -> _Form:
    grade_volume = (params.get("grade_volume") or "6-1").strip()
    if grade_volume not in _GRADE_VOLUME_VALUES:
        grade_volume = "6-1"
    exam = (params.get("exam") or "midterm").strip()
    if exam not in _EXAM_VALUES:
        exam = "midterm"
    academic_year = (params.get("academic_year") or DEFAULT_ACADEMIC_YEAR).strip()
    units = params.get("units")
    if units is None:
        grade, volume = _split_grade_volume(grade_volume)
        units = _default_units(repo, grade, volume, exam)
    return _Form(
        grade_volume=grade_volume,
        exam=exam,
        academic_year=academic_year or DEFAULT_ACADEMIC_YEAR,
        units=(units or "").strip(),
    )


def _default_units(repo: Repository, grade, volume, exam: str) -> str:
    """范围默认值只从配比数据来：改 `default_units` 页面就跟着变。"""
    if grade is None or volume is None:
        return ""
    profile = repo.paper_profiles.find(grade, volume, exam)
    if profile is None or not profile.default_units:
        return ""
    return ",".join(str(unit) for unit in profile.default_units)


def _scope_label(grade: int, volume: int, exam: str, units: list[int] | None) -> str:
    label = (
        f"{chinese_number(grade)}年级{'上' if volume == 1 else '下'}册"
        f" · {_EXAM_LABELS.get(exam, exam)}卷"
    )
    if units:
        return f"{label} · 第{'、'.join(str(unit) for unit in units)}单元"
    return f"{label} · 全册"


def _back_to_form_url(form: _Form) -> str:
    return (
        f"/?grade_volume={quote(form.grade_volume)}"
        f"&exam={quote(form.exam)}"
        f"&academic_year={quote(form.academic_year)}"
        f"&units={quote(form.units)}"
    )


def _form_error(message: str, form: _Form, status: int = 400):
    return (
        render_template(
            "index.html",
            form=form,
            exams=EXAM_CHOICES,
            volumes=GRADE_VOLUME_CHOICES,
            error=message,
            units=form.units,
        ),
        status,
    )


def _page_error(message: str, status: int):
    title = "操作没有完成" if status < 500 else "页面出错了"
    return render_template("error.html", title=title, message=message), status


# ---- 产物读写 -----------------------------------------------------------


def _papers_dir(out_root: Path) -> Path:
    return out_root / "papers"


def _allocate_paper_id(out_root: Path) -> str:
    directory = _papers_dir(out_root)
    directory.mkdir(parents=True, exist_ok=True)
    for _ in range(50):
        candidate = f"{datetime.now():%Y%m%d-%H%M}-{secrets.token_hex(2)}"
        if not (directory / f"{candidate}.json").exists():
            return candidate
    raise RuntimeError("无法生成不重复的试卷编号")


def _save_new_paper(out_root: Path, paper: Paper) -> tuple[str | None, str | None]:
    """存 JSON + 渲染 `.docx`；返回 `(id, 中文错误)`，成功时 `error` 为 None。"""
    paper_id = _allocate_paper_id(out_root)
    directory = _papers_dir(out_root)
    try:
        write_paper_json(paper, directory / f"{paper_id}.json")
        render_paper(paper, directory / f"{paper_id}.docx")
    except UnsupportedAnswerAreaError:
        return None, (
            "这份卷子里有题目的作答区还没有排版支持，为避免卷面错位，没有生成 Word 文件。"
        )
    except PaperFileError:
        return None, "试卷文件没能保存，请检查 out/ 目录是否可写后重试。"
    except OSError:
        return None, "试卷文件没能保存，请检查 out/ 目录是否可写后重试。"
    return paper_id, None


def _load_paper(out_root: Path, paper_id: str) -> Paper:
    if _PAPER_ID_RE.fullmatch(paper_id or "") is None:
        abort(404, description="找不到这份试卷，可能是链接不完整。")
    path = _papers_dir(out_root) / f"{paper_id}.json"
    if not path.is_file():
        abort(404, description="找不到这份试卷，可能已经被删掉或还没有生成。")
    try:
        return read_paper_json(path)
    except PaperFileError:
        abort(404, description="这份试卷的文件读不出来，请重新生成一份。")


def _ensure_docx(out_root: Path, paper_id: str, paper: Paper) -> Path:
    path = _papers_dir(out_root) / f"{paper_id}.docx"
    if not path.is_file():
        render_paper(paper, path)
    return path


def _exam_label(paper: Paper) -> str:
    return {"midterm": "期中卷", "final": "期末卷"}.get(paper.exam, "示例卷")


def _created_at_label(out_root: Path, paper_id: str) -> str:
    path = _papers_dir(out_root) / f"{paper_id}.json"
    try:
        stamp = path.stat().st_mtime
    except OSError:
        return "—"
    return datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M")


def _history(out_root: Path) -> list[dict]:
    directory = _papers_dir(out_root)
    if not directory.is_dir():
        return []
    entries: list[tuple[int, str, dict]] = []
    for path in directory.glob("*.json"):
        try:
            paper = read_paper_json(path)
        except PaperFileError:
            continue
        stat = path.stat()
        entries.append(
            (
                stat.st_mtime_ns,
                path.stem,
                {
                    "id": path.stem,
                    "title": paper.title,
                    "count": paper.question_count,
                    "score": paper.total_score,
                    "created_at": datetime.fromtimestamp(stat.st_mtime).strftime(
                        "%Y-%m-%d %H:%M"
                    ),
                },
            )
        )
    entries.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [entry[2] for entry in entries]


def _has_chinese(text: str) -> bool:
    return any("\u4e00" <= char <= "\u9fff" for char in text)
