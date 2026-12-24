"""命令行入口（ADR 0001 §0：v1 交互 = 命令行 + 配置文件）。

退出码约定（写进 README，脚本要能判断）：
  0  成功（警告不算失败）
  1  校验/数据错误（含题量不足、试卷 JSON 不合法、作答区未实现）
  2  超出 V1 范围（selection 的 grade / 卷型闸门）
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import sys
from pathlib import Path

from teacher_tiku import __version__
from teacher_tiku.assembly.paper import (
    PaperAssemblyError,
    build_paper,
    read_paper_json,
    write_paper_json,
)
from teacher_tiku.assembly.sample import assemble_sample_paper
from teacher_tiku.audit import audit_repository, render_json, render_markdown
from teacher_tiku.data.repository import load_repository
from teacher_tiku.data.sample import SampleDataError, load_sample_paper
from teacher_tiku.data.validator import validate_repository
from teacher_tiku.docs_consistency import check_adr, default_adr_path
from teacher_tiku.models.enums import PaperType
from teacher_tiku.render.docx import (
    UnsupportedAnswerAreaError,
    degraded_questions,
    format_unsupported,
    render_answer_key,
    render_paper,
    unsupported_questions,
)
from teacher_tiku.review import service as review_service
from teacher_tiku.selection.export_guard import assert_exportable
from teacher_tiku.selection.selector import (
    ScopeNotSupported,
    SelectionDataGap,
    select,
)

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_OUT_OF_SCOPE = 2

DEFAULT_SAMPLE_OUT = "out/sample-paper.docx"
DEFAULT_PAPER_JSON_OUT = "out/paper.json"
DEFAULT_PAPER_DOCX_OUT = "out/paper.docx"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="teacher-tiku",
        description="小学语文自动出题工具：题库校验、校对口、按范围取题、固定样例试卷导出。",
    )
    parser.add_argument("--version", action="version", version=f"teacher-tiku {__version__}")
    parser.add_argument(
        "--data-dir",
        default=None,
        help="题库数据根目录（默认从当前目录向上找含 curriculum/ 的 data/）",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    build_sample = subparsers.add_parser(
        "build-sample-paper",
        help="生成固定样例试卷（.docx）",
        description="读 data/samples/sample-paper.yaml，输出一份固定样例试卷。",
    )
    build_sample.add_argument(
        "--out",
        default=DEFAULT_SAMPLE_OUT,
        help=f"输出文件路径（默认 {DEFAULT_SAMPLE_OUT}；目录不存在会自动创建，同名覆盖）",
    )
    build_sample.add_argument(
        "--data",
        default=None,
        help="样例数据文件（默认 data/samples/sample-paper.yaml）",
    )

    validate = subparsers.add_parser("validate", help="校验整库：字段、题型、知识点、答案、默写")
    validate.add_argument("--quiet", action="store_true", help="只输出统计行")

    check_docs = subparsers.add_parser(
        "check-docs", help="校验 ADR 0002 字段清单与 schema 是否一一对应"
    )
    check_docs.add_argument(
        "--adr", default=None, help="ADR 文件路径（默认 docs/adr/0002-题库数据模型.md）"
    )

    review = subparsers.add_parser("review", help="校对口：导出待审题、回写审核结果、统计")
    review_sub = review.add_subparsers(dest="review_command", required=True)

    export = review_sub.add_parser("export", help="导出 draft 题清单 CSV（同时写并发快照）")
    export.add_argument("--out", required=True, help="输出 CSV 路径，如 out/review-2026-12-11.csv")
    export.add_argument(
        "--include-approved",
        action="store_true",
        help="连同已审定的题一起导出（复核用：改了答案会被退回 draft 重审）",
    )
    export.add_argument(
        "--unit",
        type=int,
        default=None,
        help="只导出这个单元的题（逐单元校对用）；不给则全库",
    )
    export.add_argument("--grade", type=int, default=None, help="只导出这个年级的题")
    export.add_argument("--volume", type=int, default=None, help="1 上册 / 2 下册")

    apply_cmd = review_sub.add_parser("apply", help="按 CSV 回写审核结果与修订后的答案")
    apply_cmd.add_argument("csv", help="review export 生成的 CSV 路径")
    apply_cmd.add_argument("--reviewer", default="老师", help="审校人（写入 reviewed_by）")
    apply_cmd.add_argument("--dry-run", action="store_true", help="只看会改什么，不写盘")

    review_sub.add_parser("stats", help="各单元 draft / approved / rejected 计数")

    select_cmd = subparsers.add_parser("select", help="按范围取题（V1：六年级上/下 × 期中/期末）")
    select_cmd.add_argument("--grade", type=int, required=True)
    select_cmd.add_argument("--volume", type=int, required=True, help="1 上册 / 2 下册")
    select_cmd.add_argument(
        "--paper-type",
        required=True,
        choices=["midterm", "final", "unit", "topic"],
        help="卷型；V1 只有 midterm / final",
    )
    select_cmd.add_argument("--unit", type=int, default=None, help="单元号；不给则全册")
    select_cmd.add_argument(
        "--type",
        dest="type_codes",
        default=None,
        help="题型编码，逗号分隔，如 T2,T7",
    )
    select_cmd.add_argument("--include-drafts", action="store_true", help="预览用：带上 draft 题")
    select_cmd.add_argument("--json", action="store_true", help="输出 JSON")

    build_paper_cmd = subparsers.add_parser(
        "build-paper",
        help="按卷式配比组卷，输出 Paper JSON（V1：六年级上/下 × 期中/期末）",
        description=(
            "读 data/config/paper-profiles.yaml 的配比，只从 approved 题里选题，"
            "输出一份 100 分的 Paper JSON；题量不足时列出缺题清单并非零退出。"
            "学年没有默认值，必须用 --academic-year 指定，不给则报错退出。"
        ),
    )
    build_paper_cmd.add_argument("--grade", type=int, required=True)
    build_paper_cmd.add_argument("--volume", type=int, required=True, help="1 上册 / 2 下册")
    build_paper_cmd.add_argument(
        "--exam", required=True, choices=["midterm", "final"], help="期中 / 期末"
    )
    build_paper_cmd.add_argument(
        "--out",
        default=DEFAULT_PAPER_JSON_OUT,
        help=f"输出 JSON 路径（默认 {DEFAULT_PAPER_JSON_OUT}；目录不存在会自动创建，同名覆盖）",
    )
    build_paper_cmd.add_argument(
        "--units",
        default=None,
        help=(
            "单元号，逗号分隔（如 1,2,3,4）；不给 = 按配比的 default_units"
            "（期中 1–4 单元，期末全册）"
        ),
    )
    build_paper_cmd.add_argument(
        "--seed",
        type=int,
        default=None,
        help="随机种子；不给则用固定默认值（实际 seed 会写进输出 JSON）",
    )
    build_paper_cmd.add_argument(
        "--types", dest="type_codes", default=None, help="只要这些题型，逗号分隔，如 T4,T7"
    )
    build_paper_cmd.add_argument(
        "--academic-year",
        default=None,
        help=(
            "必填（无默认值）：卷头主标题的学年，如 2025-2026"
            "（上册=第一学期、下册=第二学期）；不给则报错并非零退出"
        ),
    )

    render_paper_cmd = subparsers.add_parser(
        "render-paper",
        help="把 build-paper 产出的 Paper JSON 渲染成 .docx",
        description=(
            "读 out/paper.json 渲染 .docx；遇到尚未支持的作答区会先列全题号再失败，"
            "不输出半张卷。"
        ),
    )
    render_paper_cmd.add_argument("--in", dest="source", required=True, help="Paper JSON 路径")
    render_paper_cmd.add_argument(
        "--out", default=DEFAULT_PAPER_DOCX_OUT, help=f"输出 .docx 路径（默认 {DEFAULT_PAPER_DOCX_OUT}）"
    )
    render_paper_cmd.add_argument(
        "--answer-key-out",
        default=None,
        help=(
            "同时另写一份独立的「参考答案与解析」.docx 到这个路径"
            "（默认不生成；--out 仍只输出不含答案的学生卷）"
        ),
    )

    web_cmd = subparsers.add_parser(
        "web",
        help="启动浏览器界面（选范围 → 生成 → 预览 → 下载 Word）",
        description=(
            "启动本地 Web 界面：浏览器里选年级、卷型、学年、范围，生成后可预览并下载 Word。"
            "默认只绑本机 127.0.0.1:8000；服务器形态用 --host 0.0.0.0（部署不在本 feature 范围）。"
        ),
    )
    web_cmd.add_argument(
        "--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1，只给本机用）"
    )
    web_cmd.add_argument("--port", type=int, default=8000, help="端口（默认 8000）")
    web_cmd.add_argument(
        "--out",
        default=None,
        help="产物目录（默认当前目录下的 out/；试卷存到 out/papers/）",
    )

    audit_cmd = subparsers.add_parser(
        "audit",
        help="只读质检：按范围审计题库（不改 data/）",
        description=(
            "只读质检：读取指定年级/册次/单元范围内题目，输出 Markdown 或 JSON 审计报告。"
            "默认审计 draft；不修改、新增或删除 data/ 下任何文件，也不 approve/reject。"
        ),
    )
    audit_cmd.add_argument("--grade", type=int, required=True, help="年级（如 6）")
    audit_cmd.add_argument("--volume", type=int, required=True, help="1 上册 / 2 下册")
    audit_cmd.add_argument(
        "--unit",
        default=None,
        help="单元号，逗号分隔（如 5,6,7,8）；不给则审计该册全部已有单元",
    )
    audit_scope = audit_cmd.add_mutually_exclusive_group()
    audit_scope.add_argument(
        "--include-approved",
        action="store_true",
        help="连同 approved 一起审计（默认只审计 draft）",
    )
    audit_scope.add_argument(
        "--all",
        action="store_true",
        help="审计全部状态（draft/approved/rejected）",
    )
    audit_cmd.add_argument(
        "--format",
        choices=["markdown", "json"],
        default="markdown",
        help="报告格式（默认 markdown；json 便于测试/下游）",
    )
    audit_cmd.add_argument(
        "--out",
        default=None,
        help="报告输出路径（默认写 stdout；给了 --out 则只写该路径并打印摘要行）",
    )
    audit_cmd.add_argument(
        "--near-threshold",
        type=float,
        default=0.80,
        help="近似重复相似度阈值 (0, 1]，默认 0.80",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    # 样例卷只读 data/samples/ 一份固定数据，不依赖题库目录，先于 load_repository 分派。
    if args.command == "build-sample-paper":
        return _build_sample_paper(
            out=Path(args.out), data=Path(args.data) if args.data else None
        )

    # 渲染只需要一份 Paper JSON，不需要题库数据根目录。
    if args.command == "render-paper":
        answer_key_out = Path(args.answer_key_out) if args.answer_key_out else None
        return _render_paper_file(
            source=Path(args.source),
            out=Path(args.out),
            answer_key_out=answer_key_out,
        )

    # Web 界面自己建应用（延迟导入 flask：不用界面的人不必加载它）。
    if args.command == "web":
        return _cmd_web(args)

    try:
        repo = load_repository(args.data_dir)
    except Exception as exc:  # noqa: BLE001 —— 数据目录问题要给人话，不要 traceback
        print(f"加载题库失败：{exc}", file=sys.stderr)
        return EXIT_ERROR

    if args.command == "validate":
        return _cmd_validate(repo, quiet=args.quiet)
    if args.command == "check-docs":
        return _cmd_check_docs(args.adr)
    if args.command == "review":
        return _cmd_review(repo, args)
    if args.command == "select":
        return _cmd_select(repo, args)
    if args.command == "build-paper":
        return _cmd_build_paper(repo, args)
    if args.command == "audit":
        return _cmd_audit(repo, args)
    parser.error(f"未知命令 {args.command}")
    return EXIT_ERROR


def _build_sample_paper(*, out: Path, data: Path | None) -> int:
    try:
        sample = load_sample_paper(data)
        paper = assemble_sample_paper(sample)
        target = render_paper(paper, out)
    except SampleDataError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return EXIT_ERROR
    except UnsupportedAnswerAreaError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return EXIT_ERROR
    except OSError as exc:
        print(f"错误：写不了输出文件 {out}（{exc}）", file=sys.stderr)
        return EXIT_ERROR

    print(
        f"已生成样例试卷：{target}"
        f"（{len(paper.sections)} 个大题 / {paper.question_count} 个小题 / 共 {paper.total_score:g} 分）"
    )
    return EXIT_OK


def exposure_warning(host: str | None) -> str | None:
    """非回环监听地址的告警：v1 界面没有鉴权，绑到局域网就是谁都能用。

    默认 `127.0.0.1` 只给本机；`--host 0.0.0.0` 是留给后期部署的，v1 不承诺，
    所以至少要在这里说清楚风险，别让老师以为它还是「只有自己能打开」。
    """
    text = (host or "").strip().lower()
    if not text or text == "localhost":
        return None
    try:
        if ipaddress.ip_address(text).is_loopback:
            return None
    except ValueError:
        pass
    return (
        f"监听地址 {host} 不是本机回环地址：出卷界面会暴露到局域网，"
        "v1 没有账号与鉴权，同网段的人都能打开并生成试卷。"
        "只给自己用请用默认的 127.0.0.1。"
    )


def _cmd_web(args) -> int:
    """起 Web 界面（feature 003）。默认只绑本机，按 Ctrl+C 退出。"""
    try:
        from teacher_tiku.web import create_app
    except ImportError:
        print(
            "启动界面需要 Flask：请先运行 uv sync（或 pip install flask）后再试。",
            file=sys.stderr,
        )
        return EXIT_ERROR

    warning = exposure_warning(args.host)
    if warning:
        print(f"警告：{warning}", file=sys.stderr)

    out_dir = Path(args.out) if args.out else None
    app = create_app(data_dir=args.data_dir, out_dir=out_dir)
    print(f"小学语文出卷工具已启动：http://{args.host}:{args.port}/（按 Ctrl+C 退出）")
    print("试卷保存到 out/papers/；浏览器里选范围 → 生成 → 预览 → 下载 Word。")
    try:
        app.run(host=args.host, port=args.port, debug=False)
    except KeyboardInterrupt:
        print("已退出。")
    return EXIT_OK


def _cmd_validate(repo, *, quiet: bool) -> int:
    report = validate_repository(repo)
    if report.issues and not quiet:
        print(report.render())
    elif quiet:
        print(f"{len(report.errors)} 个错误，{len(report.warnings)} 个警告。")
    if report.ok:
        type_count = len({question.type_code for question in repo.questions()})
        print(
            f"OK：{len(repo.questions())} 道题、{type_count} 种题型、"
            f"{len(repo.materials)} 份阅读材料，{len(report.warnings)} 个警告。"
        )
        return EXIT_OK
    return EXIT_ERROR


def _cmd_check_docs(adr: str | None) -> int:
    path = Path(adr) if adr else default_adr_path()
    report = check_adr(path)
    if report.issues:
        print(report.render())
    if report.ok:
        print("OK：ADR 0002 字段清单与 schema 一一对应。")
        return EXIT_OK
    return EXIT_ERROR


def _export_scope_label(args) -> str:
    """review export 的范围提示；全库导出时返回空串（不打印范围行）。"""
    parts: list[str] = []
    if args.grade is not None:
        parts.append(f"{args.grade} 年级")
    if args.volume is not None:
        parts.append("上册" if args.volume == 1 else "下册")
    if args.unit is not None:
        parts.append(f"第 {args.unit} 单元")
    return " · ".join(parts)


def _cmd_review(repo, args) -> int:
    if args.review_command == "export":
        out = Path(args.out)
        outcome = review_service.export_drafts(
            repo,
            out,
            include_approved=args.include_approved,
            grade=args.grade,
            volume=args.volume,
            unit=args.unit,
        )
        scope = _export_scope_label(args)
        if scope:
            print(f"范围：{scope}")
        print(f"已导出 {outcome.count} 道 draft 题 → {outcome.csv_path}")
        print(f"并发快照 → {outcome.snapshot_path}（apply 时用于检测改动，别删）")
        if outcome.count == 0:
            if args.unit is not None:
                print(f"第 {args.unit} 单元没有待审题")
            print("提示：导出的 CSV 只有表头（空单元是正常状态）。")
        return EXIT_OK

    if args.review_command == "apply":
        outcome = review_service.apply_review(
            repo, Path(args.csv), reviewer=args.reviewer, dry_run=args.dry_run
        )
        print(outcome.render())
        if not outcome.ok:
            print("未全部应用：上面标 conflict/error 的行没有写盘。", file=sys.stderr)
            return EXIT_ERROR
        return EXIT_OK

    if args.review_command == "stats":
        stats = review_service.review_stats(repo)
        if not stats:
            print("题库里还没有题目。")
            return EXIT_OK
        print(review_service.render_stats(stats))
        return EXIT_OK

    return EXIT_ERROR


def _cmd_select(repo, args) -> int:
    type_codes = None
    if args.type_codes:
        type_codes = {item.strip().upper() for item in args.type_codes.split(",") if item.strip()}

    try:
        result = select(
            repo,
            grade=args.grade,
            volume=args.volume,
            paper_type=PaperType(args.paper_type),
            unit=args.unit,
            type_codes=type_codes,
            include_drafts=args.include_drafts,
        )
    except ScopeNotSupported as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_OUT_OF_SCOPE
    except SelectionDataGap as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_ERROR

    notice = result.preview_notice()
    if args.json:
        payload = {
            "grade": result.grade,
            "volume": result.volume,
            "paper_type": result.paper_type.value,
            "unit": result.unit,
            "type_codes": sorted(result.type_codes),
            "include_drafts": result.include_drafts,
            "preview_notice": notice,
            "count": len(result.questions),
            "questions": [
                {
                    "id": question.id,
                    "type_code": question.type_code,
                    "score": question.score,
                    "review_status": question.review_status.value,
                    "lesson": question.lesson,
                    "stem": question.stem,
                    "answer": question.answer,
                }
                for question in result.questions
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return EXIT_OK

    scope = (
        f"{result.grade} 年级{'上' if result.volume == 1 else '下'}册"
        f" · {result.paper_type.value}"
        f" · {'第 ' + str(result.unit) + ' 单元' if result.unit else '全册'}"
        f" · 题型 {','.join(sorted(result.type_codes)) if result.type_codes else '不限'}"
    )
    print(f"范围：{scope}")
    if notice:
        print(f"注意：{notice}")
    print(f"命中 {len(result.questions)} 题")
    for question in result.questions:
        mark = (
            ""
            if question.review_status.value == "approved"
            else f"[{question.review_status.value}]"
        )
        stem = question.stem.replace("\n", " ")
        if len(stem) > 34:
            stem = stem[:34] + "…"
        print(f"  {question.id}  {question.type_code:<3} {question.score:>2}分  {mark}{stem}")
    return EXIT_OK


def _export_preview_guard(result) -> None:
    """给组卷/导出入口留的示例：导出前必须过这道断言。"""
    assert_exportable(result.questions)


def _parse_units(text: str | None) -> list[int] | None:
    if not text or not text.strip():
        return None
    units: list[int] = []
    for part in text.replace("，", ",").split(","):
        chunk = part.strip()
        if not chunk:
            continue
        try:
            units.append(int(chunk))
        except ValueError as exc:
            raise ValueError(
                f"--units 只接受逗号分隔的单元号（如 1,2,3），收到 {chunk!r}"
            ) from exc
    return units or None


def _parse_type_codes(text: str | None) -> set[str] | None:
    if not text or not text.strip():
        return None
    codes = {item.strip().upper() for item in text.replace("，", ",").split(",") if item.strip()}
    return codes or None


def _cmd_build_paper(repo, args) -> int:
    try:
        units = _parse_units(args.units)
        type_codes = _parse_type_codes(args.type_codes)
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return EXIT_ERROR

    try:
        paper = build_paper(
            repo,
            grade=args.grade,
            volume=args.volume,
            exam=args.exam,
            units=units,
            seed=args.seed,
            type_codes=type_codes,
            academic_year=args.academic_year,
        )
        target = write_paper_json(paper, Path(args.out))
    except ScopeNotSupported as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_OUT_OF_SCOPE
    except SelectionDataGap as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_ERROR
    except PaperAssemblyError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_ERROR

    print(
        f"已生成试卷：{target}"
        f"（{len(paper.sections)} 个部分 / {paper.question_count} 个小题 / 共 {paper.total_score:g} 分）"
    )
    print(f"标题：{paper.title}　范围：{paper.unit}　卷型：{paper.exam}　seed：{paper.seed}")
    print(f"学年：{paper.academic_year}")
    for section in paper.sections:
        subtotal = sum(question.score for question in section.questions)
        print(
            f"  {section.number}、{section.title}：{len(section.questions)} 题 / {subtotal:g} 分"
        )
    print(f"下一步渲染：teacher-tiku render-paper --in {target} --out out/paper.docx")
    return EXIT_OK


def _cmd_audit(repo, args) -> int:
    """只读质检入口（feature 007）：只打印或写用户显式指定的 --out，不触碰 data/。"""
    try:
        units = _parse_units(args.unit)
        if args.unit is not None and args.unit.strip() and units is None:
            raise ValueError("--unit 不能为空列表")
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return EXIT_ERROR

    if args.all:
        statuses: tuple[str, ...] = ("draft", "approved", "rejected")
    elif args.include_approved:
        statuses = ("draft", "approved")
    else:
        statuses = ("draft",)

    try:
        report = audit_repository(
            repo,
            grade=args.grade,
            volume=args.volume,
            units=units,
            statuses=statuses,
            near_threshold=args.near_threshold,
        )
    except ValueError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return EXIT_ERROR

    content = render_json(report) if args.format == "json" else render_markdown(report)
    if args.out:
        out_path = Path(args.out)
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(content, encoding="utf-8", newline="\n")
        except OSError as exc:
            print(f"错误：写不了审计报告 {out_path}（{exc}）", file=sys.stderr)
            return EXIT_ERROR
        print(
            f"已生成审计报告：{out_path}"
            f"（{report.total} 题，必须修正 {len(report.hard_errors)}，"
            f"建议核对 {len(report.suggestions)}）"
        )
    else:
        sys.stdout.write(content)
    return EXIT_OK


def _render_paper_file(
    *, source: Path, out: Path, answer_key_out: Path | None = None
) -> int:
    try:
        paper = read_paper_json(source)
    except Exception as exc:  # noqa: BLE001 —— PaperFileError 是 ValueError 子类，统一给人话
        print(f"错误：{exc}", file=sys.stderr)
        return EXIT_ERROR

    unsupported = unsupported_questions(paper)
    if unsupported:
        print(format_unsupported(unsupported), file=sys.stderr)
        return EXIT_ERROR

    try:
        target = render_paper(paper, out)
    except UnsupportedAnswerAreaError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_ERROR
    except OSError as exc:
        print(f"错误：写不了输出文件 {out}（{exc}）", file=sys.stderr)
        return EXIT_ERROR

    print(
        f"已生成试卷：{target}"
        f"（{len(paper.sections)} 个部分 / {paper.question_count} 个小题 / 共 {paper.total_score:g} 分）"
    )
    if answer_key_out is not None:
        try:
            answer_target = render_answer_key(paper, answer_key_out)
        except OSError as exc:
            print(f"错误：写不了答案文件 {answer_key_out}（{exc}）", file=sys.stderr)
            return EXIT_ERROR
        print(f"已生成参考答案与解析：{answer_target}")
    for question, note in degraded_questions(paper):
        print(f"提示：第 {question.number} 题（{question.question_type}）{note}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
