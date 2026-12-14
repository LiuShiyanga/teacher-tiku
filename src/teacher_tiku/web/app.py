"""Web 出卷界面（feature 003）：Flask 应用工厂 + 路由。

分工：本模块只做**界面层**——表单、路由、文件响应、中文提示。组卷调用
`assembly.paper.build_paper`，渲染调用 `render.docx.render_paper`，抽样范围仍是
`selection` 的 V1 闸门；这里不重写渲染、不复制第二套卷面逻辑。

「已支持范围」只有 `selection.selector` 一处真相：卷型从 `V1_PAPER_TYPES` 派生、
年级从 `V1_GRADES` 派生；放开一档只改 selector，界面跟着变（需求基线 §3 末段）。

学年**没有默认值**：表单给一个按当前日期推导的默认值并显示出来，老师可以改；
提交时必须显式带上，服务端不会静默套用某个年份（`build_paper` 的契约同样如此）。

产物落 `out/papers/`：`<id>.json` 是事实来源，`<id>.docx` / `<id>.pdf` 是可重建缓存。
先渲染成功再落 JSON：渲染失败时不留下「点进去就 400」的幽灵记录。
"""

from __future__ import annotations

import logging
import re
import secrets
import threading
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote, urlsplit

from flask import Flask, abort, jsonify, redirect, render_template, request, send_file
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
from teacher_tiku.models.paper import AnswerArea, Paper, Question as PaperQuestion
from teacher_tiku.models.paper_profile import normalize_academic_year
from teacher_tiku.render.docx import (
    UnsupportedAnswerAreaError,
    _answer_line_count,
    _text_chars,
    area_label,
    degraded_questions,
    render_paper,
)
from teacher_tiku.render.layout import DEFAULT_LAYOUT
from teacher_tiku.selection import selector as selection_scope
from teacher_tiku.selection.selector import ScopeNotSupported, SelectionDataGap
from teacher_tiku.web.pdf import convert_to_pdf, find_soffice

logger = logging.getLogger(__name__)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000

DOCX_MIMETYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
PDF_MIMETYPE = "application/pdf"

# 界面文案（展示层）。**可选的卷型集合**来自 `selection_scope.V1_PAPER_TYPES`，
# 这里只负责把卷型翻译成老师看得懂的中文；selector 增删卷型时界面自动跟上。
_PAPER_TYPE_LABELS = {
    "midterm": "期中",
    "final": "期末",
    "unit": "单元",
    "topic": "专项",
}

# 册次 1/2 与 `selection.selector.check_scope` 的册次闸门一致。
# selector 目前把 (1, 2) 写在闸门里，界面照它列选项，不另立一套判断。
_V1_VOLUMES = (1, 2)

# 试卷编号：时间戳 + 短随机（如 20261214-1030-a1b2）；同时是文件名前缀与 URL 段。
_PAPER_ID_RE = re.compile(r"\d{8}-\d{4}-[0-9a-f]{4}")
_GRADE_VOLUME_RE = re.compile(r"(\d{1,2})-(\d{1,2})")

# 表单提交的同源校验：只接受本机页面的 POST（本机 Web 界面的 CSRF 兜底）。
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

# LibreOffice 首次转换要 30–60 秒：进程内只跑一个，第二个请求不排队、不重复起进程。
_PDF_LOCK = threading.Lock()

# 预览请求最多等转换这么久：快转换（测试替身 / 缓存边角）当场出结果；
# 真实 LibreOffice 首次约 25 秒，超过这个时间就先返回文字版预览页（≤2 秒响应）。
_PREVIEW_WAIT_SECONDS = 0.5

# 每份试卷的 PDF 转换状态（进程内）：running / failed / done；键是 PDF 的绝对路径。
_CONVERSION_GUARD = threading.Lock()
_CONVERSIONS: dict[str, dict] = {}


def exam_choices() -> tuple[tuple[str, str], ...]:
    """卷型选项：集合来自 `selection`，顺序按中文名排（期中在期末前）。"""
    values = sorted(
        selection_scope.V1_PAPER_TYPES,
        key=lambda item: _PAPER_TYPE_LABELS.get(item.value, item.value),
    )
    return tuple(
        (item.value, _PAPER_TYPE_LABELS.get(item.value, item.value)) for item in values
    )


def grade_volume_choices() -> tuple[tuple[str, str], ...]:
    """年级册次选项：年级来自 `selection.V1_GRADES`，册次按 §2 的 V1 口径。"""
    return tuple(
        (
            f"{grade}-{volume}",
            f"{chinese_number(grade)}年级{'上' if volume == 1 else '下'}册",
        )
        for grade in sorted(selection_scope.V1_GRADES)
        for volume in _V1_VOLUMES
    )


def current_academic_year(today: date | None = None) -> str:
    """按当前日期推导学年（9 月开学）：2026-12 → 2026-2027，2027-03 → 2026-2027。

    这只是**表单默认值**，会显示在页面上、可以改；请求里必须显式带回，服务端不猜。
    """
    day = today or date.today()
    start = day.year if day.month >= 9 else day.year - 1
    return f"{start}-{start + 1}"



@dataclass(frozen=True)
class _Form:
    grade_volume: str
    exam: str
    academic_year: str
    units: str
    seed: str = ""


def create_app(
    *,
    data_dir: str | Path | None = None,
    out_dir: str | Path | None = None,
    pdf_converter=None,
    today: date | None = None,
) -> Flask:
    """建 Web 应用。

    :param data_dir: 题库数据根目录；不给则按 CLI 的规则从当前目录向上找 `data/`。
    :param out_dir: 产物目录；不给则用当前目录下的 `out/`。测试传临时目录。
    :param pdf_converter: `(docx, pdf) -> bool` 的转换函数；测试可注入替身，
        不依赖本机是否装 LibreOffice。
    :param today: 推导学年默认值用的「今天」；测试注入固定日期，生产用系统日期。
    """
    app = Flask(__name__)
    repo = load_repository(data_dir)
    out_root = Path(out_dir) if out_dir is not None else Path.cwd() / "out"
    converter = pdf_converter or convert_to_pdf
    today = today or date.today()

    # ---- 本机界面的同源校验：POST 必须是本机页面发来的 -----------------
    @app.before_request
    def _reject_cross_origin_post():
        if request.method in {"GET", "HEAD", "OPTIONS"}:
            return None
        origin = request.headers.get("Origin")
        if not origin:
            return None
        if _same_origin(origin, request.host):
            return None
        return _page_error(
            "表单来源不对（不是本机页面），这次提交没有执行；请回到首页重新操作。",
            403,
        )

    # ---- GET /：出卷表单，范围默认值来自配比数据 -----------------------
    @app.get("/")
    def index():
        form = _initial_form(repo, request.args, today)
        return render_template(
            "index.html",
            form=form,
            exams=exam_choices(),
            volumes=grade_volume_choices(),
            error=None,
            units=form.units,
        )

    # ---- GET /scope：改卷型/册次时，HTMX 只刷新「范围」默认值 ---------
    @app.get("/scope")
    def scope_fragment():
        choices = grade_volume_choices()
        default_volume = choices[0][0] if choices else ""
        grade_volume = request.args.get("grade_volume", default_volume)
        exams = exam_choices()
        default_exam = exams[0][0] if exams else ""
        exam = request.args.get("exam", default_exam)
        grade, volume = _split_grade_volume(grade_volume)
        if exam not in {value for value, _ in exams}:
            exam = default_exam
        units = _default_units(repo, grade, volume, exam)
        return render_template("_units_field.html", units=units)

    # ---- POST /paper：组卷 → 预览；缺题 → 中文缺题页 -------------------
    @app.post("/paper")
    def create_paper():
        raw = request.form
        volumes = grade_volume_choices()
        exams = exam_choices()
        form = _Form(
            grade_volume=(raw.get("grade_volume") or "").strip()
            or (volumes[0][0] if volumes else ""),
            exam=(raw.get("exam") or "").strip(),
            academic_year=(raw.get("academic_year") or "").strip(),
            units=(raw.get("units") or "").strip(),
            seed=_seed_text(request),
        )
        grade, volume = _split_grade_volume(form.grade_volume)
        if grade is None:
            return _form_error("请选择年级和册次（目前支持六年级上册、下册）。", form)

        if form.exam not in {value for value, _ in exams}:
            if form.exam in {"unit", "topic", "单元", "专项"}:
                return _form_error(
                    "单元卷、专项练习卷还没有开放，目前只支持期中卷和期末卷。", form
                )
            return _form_error("请选择卷型：期中卷或期末卷。", form)

        if not form.academic_year:
            return _form_error(
                "请填写学年：写成「2025-2026」这样（两个连续学年，半角连字符），"
                "例如 2026-2027。系统不会替你猜一个年份。",
                form,
            )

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

        seed, seed_error = _parse_seed(form.seed)
        if seed_error is not None:
            return _form_error(seed_error, form)

        scope_label = _scope_label(grade, volume, form.exam, units)
        try:
            paper = build_paper(
                repo,
                grade=grade,
                volume=volume,
                exam=form.exam,
                units=units,
                seed=seed,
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
        seed, seed_error = _parse_seed(_seed_text(request))
        if seed_error is not None:
            return _page_error(seed_error, 400)
        try:
            paper = assemble_sample_paper(load_sample_paper())
        except SampleDataError:
            return _page_error(
                "示例卷的数据读不出来，暂时看不了；这不影响用真实数据出卷。", 400
            )
        # 示例卷内容是固定样例（顺序固定），但每次提交仍记录本次 seed；
        # 显式给 seed 时原样保留，方便「再来一份同款」时追溯。
        paper = paper.model_copy(update={"seed": seed})
        paper_id, error = _save_new_paper(out_root, paper)
        if error is not None:
            return _page_error(error, 400)
        return redirect(f"/paper/{paper_id}", code=303)

    # ---- GET /paper/<id>：预览（有 PDF 嵌 PDF；没准备好先给文字版 + 进度） ----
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
        converting = False
        conversion_failed = False
        if not pdf_path.is_file():
            key = _conversion_key(pdf_path)
            previous = _conversion_entry(key)
            previously_failed = previous is not None and previous["state"] == "failed"
            if previous is None or previous["state"] != "running":
                started = _start_conversion(converter, docx_path, pdf_path)
                if started is not None:
                    # 快转换当场收尾；真实 LibreOffice（约 25 秒）不等满，
                    # 先返回「正在转换 + 文字版题目清单」的页面。
                    started["done"].wait(timeout=_PREVIEW_WAIT_SECONDS)
            if not pdf_path.is_file():
                current = _conversion_entry(key)
                if previously_failed:
                    # 上一次已经失败：直接给简化预览，不把老师卡在 loading 页。
                    conversion_failed = True
                elif current is not None and current["state"] == "running":
                    converting = True
                elif current is None:
                    # 另一个 PDF 正在转换（进程内锁被占）：提示正在转换。
                    converting = True
                else:
                    conversion_failed = True
        pdf_ready = pdf_path.is_file()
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
            pdf_ready=pdf_ready,
            converting=converting,
            conversion_failed=conversion_failed,
            no_tool=(not pdf_ready) and find_soffice() is None,
            preview_sections=[] if pdf_ready else _preview_sections(paper),
            stages=(
                []
                if pdf_ready
                else _preview_stages(
                    paper, converting=converting, conversion_failed=conversion_failed
                )
            ),
            degraded=degraded,
            exam_label=_exam_label(paper),
            academic_year=paper.academic_year or "—",
            created_at=_created_at_label(out_root, paper_id),
            # 示例卷是固定样例：旧版页面硬规则要求示例预览不出现内部术语 seed；
            # 真实组卷才展示本次 seed，方便老师「再来一套同款」时复现。
            seed_display=paper.seed if paper.exam and paper.seed is not None else None,
        )

    # ---- GET /paper/<id>/status：轮询当前阶段（PDF 是否就绪） -------------
    @app.get("/paper/<paper_id>/status")
    def preview_status(paper_id: str):
        _load_paper(out_root, paper_id)
        pdf_path = _papers_dir(out_root) / f"{paper_id}.pdf"
        ready = pdf_path.is_file()
        entry = _conversion_entry(_conversion_key(pdf_path))
        if ready:
            state = "ready"
        elif entry is not None and entry["state"] == "running":
            state = "converting"
        elif entry is not None and entry["state"] == "failed":
            state = "failed"
        else:
            state = "idle"
        if ready:
            stage_label = "完成"
        elif state == "converting":
            stage_label = "转换 PDF 预览（约 25 秒）"
        else:
            stage_label = "转换 PDF 预览"
        return jsonify(
            {
                "paper_id": paper_id,
                "status": state,
                "pdf_ready": ready,
                "converting": state == "converting",
                "stage": 5 if ready else 4,
                "stage_label": stage_label,
                "pdf_url": f"/paper/{paper_id}/pdf" if ready else None,
                "preview_url": f"/paper/{paper_id}",
            }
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
            if _convert_once(converter, docx_path, pdf_path) is not True:
                # 失败或已有转换在跑：回预览页，那里会给出「近似预览」或「正在转换」的提示。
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
    """拆「年级-册次」；不在这里判 V1 范围，交给 `selection.check_scope` 一处闸门。"""
    match = _GRADE_VOLUME_RE.fullmatch((value or "").strip())
    if match is None:
        return None, None
    return int(match.group(1)), int(match.group(2))


def _same_origin(origin: str, request_host: str) -> bool:
    """`Origin` 的主机是不是本机页面：本机界面的 POST 只该来自这里。"""
    parts = urlsplit(origin)
    if parts.scheme not in {"http", "https"}:
        return False
    origin_host = (parts.hostname or "").lower()
    if not origin_host:
        return False
    allowed = set(_LOOPBACK_HOSTS)
    host = (urlsplit(f"//{request_host}").hostname or "").lower() if request_host else ""
    if host:
        allowed.add(host)
    return origin_host in allowed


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


def _seed_text(request) -> str:
    """显式 seed 可放在表单字段或查询参数里；都没给时返回空串（后面用随机 seed）。"""
    value = request.form.get("seed")
    if value is None or not value.strip():
        value = request.args.get("seed")
    return (value or "").strip()


def _parse_seed(text: str) -> tuple[int | None, str | None]:
    """解析 seed：空 → 随机 32 位；显式给出 → 必须整数（用于逐字节复现）。"""
    cleaned = (text or "").strip()
    if not cleaned:
        return secrets.randbits(32), None
    try:
        return int(cleaned, 10), None
    except ValueError:
        return None, "随机种子要填整数（例如 42）；不填则每次随机生成一套。"


def _initial_form(repo: Repository, params, today: date | None = None) -> _Form:
    volumes = grade_volume_choices()
    exams = exam_choices()
    default_volume = volumes[0][0] if volumes else ""
    default_exam = exams[0][0] if exams else ""

    grade_volume = (params.get("grade_volume") or default_volume).strip()
    if grade_volume not in {value for value, _ in volumes}:
        grade_volume = default_volume
    exam = (params.get("exam") or default_exam).strip()
    if exam not in {value for value, _ in exams}:
        exam = default_exam
    # 学年：给一个按当前日期推导的默认值并显示出来，老师可以改；
    # 它不是「配比里的默认学年」，提交时表单会显式带回。
    academic_year = (params.get("academic_year") or current_academic_year(today)).strip()
    units = params.get("units")
    if units is None:
        grade, volume = _split_grade_volume(grade_volume)
        units = _default_units(repo, grade, volume, exam)
    return _Form(
        grade_volume=grade_volume,
        exam=exam,
        academic_year=academic_year,
        units=(units or "").strip(),
        seed=(params.get("seed") or "").strip(),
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
        f"{chinese_number(grade)}年级{'上' if volume == 1 else '下'}册，"
        f"{_PAPER_TYPE_LABELS.get(exam, exam)}卷"
    )
    if units:
        return f"{label}，第 {'、'.join(str(unit) for unit in units)} 单元"
    return f"{label}，全册"


def _back_to_form_url(form: _Form) -> str:
    seed_part = f"&seed={quote(form.seed)}" if form.seed else ""
    return (
        f"/?grade_volume={quote(form.grade_volume)}"
        f"&exam={quote(form.exam)}"
        f"&academic_year={quote(form.academic_year)}"
        f"&units={quote(form.units)}{seed_part}"
    )


def _form_error(message: str, form: _Form, status: int = 400):
    return (
        render_template(
            "index.html",
            form=form,
            exams=exam_choices(),
            volumes=grade_volume_choices(),
            error=message,
            units=form.units,
        ),
        status,
    )


def _page_error(message: str, status: int):
    title = "操作没有完成" if status < 500 else "页面出错了"
    return render_template("error.html", title=title, message=message), status


def _convert_once(converter, docx_path: Path, pdf_path: Path) -> bool | None:
    """跑一次 PDF 转换：`True` 成功、`False` 失败、`None` = 已有转换在跑。

    转换失败不等于出错：界面降级为简化预览。converter 抛出的**任何异常**
    （包括 soffice 退出后清理 profile 目录时的 WinError 145）都必须在这里
    吃掉并当成 `False`，绝不能冒到 Flask 把预览页打成 500。转换失败时顺手
    清掉目标位置可能留下的半成品 PDF，避免预览页误以为已有可用 PDF。

    两个请求同时进来时不该各起一个 `soffice`（一次 30–60 秒、还抢同一个输出
    文件），所以用进程内的非阻塞锁挡住。
    """
    if not _PDF_LOCK.acquire(blocking=False):
        return None
    try:
        try:
            succeeded = bool(converter(docx_path, pdf_path))
        except Exception:
            logger.exception("PDF 转换抛出异常，降级为简化预览")
            succeeded = False
        if not succeeded:
            _discard_pdf(pdf_path)
            logger.warning("PDF 预览转换失败：%s", _conversion_failure_reason())
        return succeeded
    finally:
        _PDF_LOCK.release()


# ---- 预览转换的状态机与文字版预览模型 ----------------------------------


def _conversion_key(pdf_path: Path) -> str:
    try:
        return str(pdf_path.resolve())
    except OSError:  # pragma: no cover - 极端路径解析失败仍能按原样当键
        return str(pdf_path)


def _conversion_entry(pdf_path_key: str) -> dict | None:
    with _CONVERSION_GUARD:
        return _CONVERSIONS.get(pdf_path_key)


def _start_conversion(converter, docx_path: Path, pdf_path: Path) -> dict | None:
    """幂等地启动一次后台转换：同一份试卷已有转换在跑就复用；锁被占返回 None。"""
    key = _conversion_key(pdf_path)
    with _CONVERSION_GUARD:
        entry = _CONVERSIONS.get(key)
        if entry is not None and entry["state"] == "running":
            return entry
        if not _PDF_LOCK.acquire(blocking=False):
            return None
        entry = {
            "state": "running",
            "error": None,
            "done": threading.Event(),
            "thread": None,
        }
        _CONVERSIONS[key] = entry
    thread = threading.Thread(
        target=_run_conversion,
        args=(converter, docx_path, pdf_path, entry),
        name=f"pdf-preview-{pdf_path.stem}",
        daemon=True,
    )
    entry["thread"] = thread
    try:
        thread.start()
    except Exception as exc:  # pragma: no cover - 线程起不来时别把锁泄漏
        with _CONVERSION_GUARD:
            entry["state"] = "failed"
            entry["error"] = f"{type(exc).__name__}: {exc}"
        entry["done"].set()
        _PDF_LOCK.release()
        logger.exception("启动 PDF 预览转换线程失败")
    return entry


def _run_conversion(converter, docx_path: Path, pdf_path: Path, entry: dict) -> None:
    """后台跑一次转换并把失败原因写进日志；无论成败最后都释放 `_PDF_LOCK`。"""
    error: str | None = None
    succeeded = False
    try:
        try:
            succeeded = bool(converter(docx_path, pdf_path))
        except Exception as exc:
            logger.exception("PDF 预览转换抛出异常：%s", exc)
            error = f"{type(exc).__name__}: {exc}"
            succeeded = False
        if succeeded and not Path(pdf_path).is_file():
            error = "转换器返回成功但没有生成 PDF 文件"
            succeeded = False
        if not succeeded:
            _discard_pdf(pdf_path)
            error = error or _conversion_failure_reason()
            logger.warning("PDF 预览转换失败：%s", error)
    except Exception as exc:  # pragma: no cover - 兜底，状态机必须落定
        logger.exception("记录 PDF 预览转换结果失败")
        error = error or f"{type(exc).__name__}: {exc}"
        succeeded = False
        _discard_pdf(pdf_path)
    finally:
        with _CONVERSION_GUARD:
            entry["state"] = "done" if succeeded else "failed"
            entry["error"] = None if succeeded else error
        entry["done"].set()
        _PDF_LOCK.release()


def _conversion_failure_reason() -> str:
    """失败原因只有两种口径：真的没有工具，或有工具但转换失败。"""
    if find_soffice() is None:
        return "这台电脑上没有可用的 PDF 转换工具"
    return "有 PDF 转换工具，但转换没有产出 PDF"


def _preview_sections(paper: Paper) -> list[dict]:
    """文字版预览的渲染模型：按卷面顺序插入材料与小题，不泄露答案。"""
    sections: list[dict] = []
    for section in paper.sections:
        materials = {material.id: material for material in section.materials}
        printed: set[str] = set()
        blocks: list[dict] = []
        for question in section.questions:
            material_id = question.material_id
            if material_id and material_id not in printed:
                material = materials.get(material_id)
                if material is not None:
                    blocks.append(
                        {
                            "kind": "material",
                            "title": material.title or "",
                            "body": material.body,
                        }
                    )
                    printed.add(material_id)
            blocks.append({"kind": "question", **_preview_question(question)})
        sections.append(
            {
                "number": section.number,
                "title": section.title,
                "instruction": section.instruction,
                "blocks": blocks,
            }
        )
    return sections


def _preview_question(question: PaperQuestion) -> dict:
    return {
        "number": question.number,
        "stem": question.stem,
        "score_text": f"{question.score:g}",
        "options": list(question.options),
        "pinyin_hints": list(question.pinyin_hints),
        "answer_area_hint": _answer_area_hint(question),
    }


def _answer_area_hint(question: PaperQuestion) -> str:
    """作答区形态的文字提示；数量复用 `render/` 的同一份计数口径。"""
    area = question.answer_area
    if area is AnswerArea.NONE:
        return ""
    if area is AnswerArea.LINE:
        return f"作答横线 ×{_answer_line_count(question)}"
    if area is AnswerArea.TIANZIGE:
        return f"田字格 ×{len(_text_chars(question.answer))}"
    if area is AnswerArea.PINYIN_GRID:
        return "四线三格 ×1"
    if area is AnswerArea.ESSAY_GRID:
        cells = DEFAULT_LAYOUT.essay_columns * DEFAULT_LAYOUT.essay_rows
        return f"作文格 ×{cells} 格"
    return area_label(area)


def _preview_stages(
    paper: Paper, *, converting: bool, conversion_failed: bool
) -> list[dict]:
    """一次生成拆成五个阶段；预览页据此显示「现在进行到哪一步」。"""
    labels = [
        "选择题（已随机抽取）",
        f"组卷（{paper.question_count} 小题 / {paper.total_score:g} 分）",
        "生成 Word",
        "转换 PDF 预览（约 25 秒）",
        "完成",
    ]
    numbers = ["①", "②", "③", "④", "⑤"]
    stages: list[dict] = []
    for index, (number, label) in enumerate(zip(numbers, labels, strict=True), start=1):
        if index <= 3:
            state = "done"
        elif index == 4:
            if conversion_failed:
                state = "failed"
                label = "转换 PDF 预览（未成功，已用简化预览代替）"
            elif converting:
                state = "current"
            else:
                state = "done"
        else:
            state = "pending" if converting else "done"
        stages.append({"no": number, "label": label, "state": state})
    return stages


def _discard_pdf(path: Path) -> None:
    """删掉转换失败可能留下的半成品 PDF；删不掉也不影响降级。"""
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass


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
    """先渲染 `.docx`，成功后再落 JSON；失败不留任何残留文件。

    `out/papers/<id>.json` 是历史页的事实来源：如果先写 JSON 再渲染，
    渲染失败（例如作答区没实现）就会在历史里留下一条点进去就 400 的幽灵记录。
    所以顺序反过来：渲染成功才算这份卷生成成功；失败时连 `.docx` 半成品一起删掉。
    """
    paper_id = _allocate_paper_id(out_root)
    directory = _papers_dir(out_root)
    json_path = directory / f"{paper_id}.json"
    docx_path = directory / f"{paper_id}.docx"
    try:
        render_paper(paper, docx_path)
        write_paper_json(paper, json_path)
    except UnsupportedAnswerAreaError:
        _discard_outputs(json_path, docx_path)
        return None, (
            "这份卷子里有题目的作答区还没有排版支持，为避免卷面错位，没有生成 Word 文件。"
        )
    except PaperFileError:
        _discard_outputs(json_path, docx_path)
        return None, "试卷文件没能保存，请检查 out/ 目录是否可写后重试。"
    except OSError:
        _discard_outputs(json_path, docx_path)
        return None, "试卷文件没能保存，请检查 out/ 目录是否可写后重试。"
    return paper_id, None


def _discard_outputs(*paths: Path) -> None:
    """删掉渲染/落盘失败留下的半成品；删不掉也不掩盖原始错误。"""
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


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
