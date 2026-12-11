"""渲染层：`Paper` → `.docx`。

唯一允许 `import docx` / `lxml`、唯一允许构造 OOXML 的包（AGENTS.md 硬规则 1）。
"""

from __future__ import annotations

from teacher_tiku.render.docx import UnsupportedAnswerAreaError, render_paper
from teacher_tiku.render.layout import DEFAULT_LAYOUT, Layout

__all__ = ["DEFAULT_LAYOUT", "Layout", "UnsupportedAnswerAreaError", "render_paper"]
