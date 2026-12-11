"""命令行入口。

v1 只有一条命令：`build-sample-paper --out <path>`，把固定样例数据渲染成可打印的 `.docx`。
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from teacher_tiku.assembly.sample import assemble_sample_paper
from teacher_tiku.data.sample import SampleDataError, load_sample_paper
from teacher_tiku.render.docx import UnsupportedAnswerAreaError, render_paper

DEFAULT_OUT = "out/sample-paper.docx"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="teacher-tiku",
        description="小学语文自动出题工具：按范围出题、组卷、导出可打印的 Word 试卷。",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)

    build_sample = subcommands.add_parser(
        "build-sample-paper",
        help="生成固定样例试卷（.docx）",
        description="读 data/samples/sample-paper.yaml，输出一份固定样例试卷。",
    )
    build_sample.add_argument(
        "--out",
        default=DEFAULT_OUT,
        help=f"输出文件路径（默认 {DEFAULT_OUT}；目录不存在会自动创建，同名覆盖）",
    )
    build_sample.add_argument(
        "--data",
        default=None,
        help="样例数据文件（默认 data/samples/sample-paper.yaml）",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI 主函数；成功返回 0，失败返回非 0 并打印中文错误。"""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "build-sample-paper":
        return _build_sample_paper(
            out=Path(args.out), data=Path(args.data) if args.data else None
        )

    parser.error(f"未知子命令：{args.command}")  # pragma: no cover - argparse 已拦住
    return 2  # pragma: no cover


def _build_sample_paper(*, out: Path, data: Path | None) -> int:
    try:
        sample = load_sample_paper(data)
        paper = assemble_sample_paper(sample)
        target = render_paper(paper, out)
    except SampleDataError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    except UnsupportedAnswerAreaError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"错误：写不了输出文件 {out}（{exc}）", file=sys.stderr)
        return 1

    print(
        f"已生成样例试卷：{target}"
        f"（{len(paper.sections)} 个大题 / {paper.question_count} 个小题 / 共 {paper.total_score:g} 分）"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover - 由 __main__.py / 入口点覆盖
    raise SystemExit(main())
