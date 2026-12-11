"""校验结果的数据结构（校验脚本、review 命令共用）。

刻意不用异常：一次校验要把**所有**问题都列出来，而不是遇到第一个就退出。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from teacher_tiku.models.enums import Severity


@dataclass(frozen=True)
class Issue:
    severity: Severity
    location: str
    message: str
    rule: str

    def render(self) -> str:
        tag = "错误" if self.severity is Severity.ERROR else "警告"
        return f"[{tag}] {self.location}：{self.message}（规则 {self.rule}）"


@dataclass
class Report:
    issues: list[Issue] = field(default_factory=list)

    def add(self, issue: Issue) -> None:
        self.issues.append(issue)

    def error(self, location: str, message: str, rule: str) -> None:
        self.add(Issue(Severity.ERROR, location, message, rule))

    def warn(self, location: str, message: str, rule: str) -> None:
        self.add(Issue(Severity.WARNING, location, message, rule))

    def extend(self, issues: list[Issue]) -> None:
        self.issues.extend(issues)

    @property
    def errors(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.severity is Severity.ERROR]

    @property
    def warnings(self) -> list[Issue]:
        return [issue for issue in self.issues if issue.severity is Severity.WARNING]

    @property
    def ok(self) -> bool:
        return not self.errors

    def render(self) -> str:
        lines = [issue.render() for issue in self.issues]
        lines.append(f"共 {len(self.errors)} 个错误，{len(self.warnings)} 个警告。")
        return "\n".join(lines)
