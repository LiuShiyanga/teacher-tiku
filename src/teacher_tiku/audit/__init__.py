"""题库只读质检（feature 007 / LSYE-66）。

公共入口：
- `audit_repository(repo, ...)`：对已加载的 `Repository` 做只读审计
- `render_markdown(report)` / `render_json(report)`：输出稳定报告
"""

from __future__ import annotations

from teacher_tiku.audit.qbank import (
    AuditFinding,
    AuditReport,
    UnitSummary,
    audit_repository,
    render_json,
    render_markdown,
)

__all__ = [
    "AuditFinding",
    "AuditReport",
    "UnitSummary",
    "audit_repository",
    "render_json",
    "render_markdown",
]
