"""导出前置断言（ADR 0002 §5 硬规则 2）。

`selection` 默认不返回 draft，但 `include_drafts=True` 的预览集合必须交给这里断言一次：
正式导出（.docx）前有 draft 就报错，不许静默降级成「少几道题」的卷子。

LSYE-5 的渲染入口必须调用 `assert_exportable`；本 issue 只提供执行点与测试。
"""

from __future__ import annotations

from teacher_tiku.models.enums import ReviewStatus
from teacher_tiku.models.question import Question


class DraftInExportError(RuntimeError):
    def __init__(self, offenders: list[Question]) -> None:
        self.offenders = offenders
        ids = "、".join(question.id for question in offenders)
        super().__init__(
            f"导出中止：选中集合里有 {len(offenders)} 道未审定题（{ids}）。"
            "draft 只能预览，不能进发给学生的卷子；请先 teacher-tiku review apply 审定。"
        )


def assert_exportable(questions: list[Question]) -> None:
    offenders = [
        question for question in questions if question.review_status is not ReviewStatus.APPROVED
    ]
    if offenders:
        raise DraftInExportError(offenders)
