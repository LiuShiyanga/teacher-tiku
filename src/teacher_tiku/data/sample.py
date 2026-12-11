"""样例数据读取：YAML → `SamplePaper`。

错误信息面向老师/开发者，中文、指出文件与字段（spec FR-002 / Edge Cases）。
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from teacher_tiku.models.paper import SamplePaper

# 仓库根目录：src/teacher_tiku/data/sample.py → parents[3]。
REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SAMPLE_PATH = REPO_ROOT / "data" / "samples" / "sample-paper.yaml"

# pydantic 的错误类型 → 中文提示；未列出的类型直接带出原始信息。
_ERROR_TEXT: dict[str, str] = {
    "missing": "缺少必填字段",
    "string_too_short": "内容不能为空",
    "string_type": "应为文本",
    "int_type": "应为整数",
    "int_parsing": "应为整数",
    "float_type": "应为数字",
    "float_parsing": "应为数字",
    "greater_than_equal": "不能小于允许的最小值",
    "less_than_equal": "不能大于允许的最大值",
    "enum": "取值不在允许范围内",
    "extra_forbidden": "不允许的字段（请检查是否拼错）",
    "list_type": "应为列表",
    "model_type": "应为键值对结构",
}


class SampleDataError(ValueError):
    """样例数据缺失或字段不合法；消息已经是中文，可直接给老师看。"""


def load_sample_paper(path: Path | str | None = None) -> SamplePaper:
    """读取并校验样例试卷数据。

    :param path: 数据文件路径；不传时用 `data/samples/sample-paper.yaml`。
    :raises SampleDataError: 文件不存在、YAML 解析失败或字段校验失败。
    """
    source = Path(path) if path is not None else DEFAULT_SAMPLE_PATH

    if not source.is_file():
        raise SampleDataError(f"找不到样例数据文件：{source}")

    try:
        text = source.read_text(encoding="utf-8")
    except OSError as exc:  # 文件在但读不了（权限、损坏）
        raise SampleDataError(f"读不了样例数据文件：{source}（{exc}）") from exc

    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise SampleDataError(f"样例数据 YAML 格式错误：{source}\n{exc}") from exc

    if raw is None:
        raise SampleDataError(f"样例数据文件是空的：{source}")
    if not isinstance(raw, dict):
        raise SampleDataError(f"样例数据格式错误：{source} 的顶层必须是键值对（映射）")

    try:
        return SamplePaper.model_validate(raw)
    except ValidationError as exc:
        raise SampleDataError(
            f"样例数据字段校验失败：{source}\n" + "\n".join(_describe_errors(exc))
        ) from exc


def _describe_errors(exc: ValidationError) -> Iterator[str]:
    for item in exc.errors():
        location = _format_location(item["loc"])
        hint = _ERROR_TEXT.get(item["type"], item["msg"])
        if item["type"] == "missing":
            yield f"  - 字段 {location}：{hint}"
        else:
            yield f"  - 字段 {location}：{hint}（当前值：{item.get('input')!r}）"


def _format_location(loc: tuple[Any, ...]) -> str:
    """把 pydantic 的 loc（('sections', 0, 'title')）写成 sections[0].title。"""
    parts: list[str] = []
    for item in loc:
        if isinstance(item, int):
            parts.append(f"[{item}]")
        else:
            parts.append(f".{item}" if parts else str(item))
    return "".join(parts)
