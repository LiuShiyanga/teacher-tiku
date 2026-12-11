"""命令行层：解析参数、串起数据 → 组卷 → 渲染。"""

from __future__ import annotations

from teacher_tiku.cli.main import build_parser, main

__all__ = ["build_parser", "main"]
