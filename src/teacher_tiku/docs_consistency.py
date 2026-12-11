"""ADR 字段清单 ↔ pydantic 模型的双向校验（LSYE-3 验收增补）。

ADR 0002 里有一段带标记的 YAML，列出 `Question` / `Material` / `GeneratedBy` 的全部字段。
「文档与代码各写一份」必然会漂移，所以这里把它当成断言：

  - schema 有、ADR 无  -> 新增字段忘了写文档
  - ADR 有、schema 无  -> 文档写了不存在的字段（或代码删了字段）

两边任一不一致都以非零码失败，禁止绕过。
"""

from __future__ import annotations

from pathlib import Path

import yaml

from teacher_tiku.models.question import GeneratedBy, Material, Question
from teacher_tiku.report import Report

BEGIN_MARKER = "# schema-fields:begin"
END_MARKER = "# schema-fields:end"

MODEL_BY_BLOCK = {
    "question": Question,
    "material": Material,
    "generated_by": GeneratedBy,
}


def default_adr_path() -> Path:
    return Path("docs/adr/0002-题库数据模型.md")


def extract_field_block(adr_text: str) -> str:
    start = adr_text.find(BEGIN_MARKER)
    end = adr_text.find(END_MARKER)
    if start < 0 or end < 0 or end <= start:
        raise ValueError(
            f"ADR 里找不到字段清单标记（{BEGIN_MARKER} / {END_MARKER}）；"
            "这两个标记是 check-docs 的解析锚点，删了就没法校验。"
        )
    return adr_text[start + len(BEGIN_MARKER) : end]


def parse_field_block(adr_text: str) -> dict[str, list[str]]:
    payload = yaml.safe_load(extract_field_block(adr_text))
    if not isinstance(payload, dict):
        raise ValueError("字段清单标记之间的内容不是 YAML 映射")
    return {str(key): [str(item) for item in value] for key, value in payload.items()}


def schema_fields() -> dict[str, list[str]]:
    return {name: list(model.model_fields) for name, model in MODEL_BY_BLOCK.items()}


def check_adr(adr_path: Path) -> Report:
    report = Report()
    location = adr_path.as_posix()
    if not adr_path.is_file():
        report.error(location, "ADR 0002 不存在", "docs.adr-missing")
        return report

    try:
        documented = parse_field_block(adr_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        report.error(location, str(exc), "docs.parse")
        return report

    actual = schema_fields()

    for name in actual:
        if name not in documented:
            report.error(
                location,
                f"schema 里有模型 {name}，ADR 字段清单里没有这一节",
                "docs.model-missing",
            )
            continue
        missing_in_adr = [field for field in actual[name] if field not in documented[name]]
        extra_in_adr = [field for field in documented[name] if field not in actual[name]]
        for field in missing_in_adr:
            report.error(
                location,
                f"{name}.{field} 在 schema（src/teacher_tiku/models）里有，ADR 字段清单里没有",
                "docs.field-missing",
            )
        for field in extra_in_adr:
            report.error(
                location,
                f"{name}.{field} 写在 ADR 字段清单里，schema 里没有（字段被删还是文档过时？）",
                "docs.field-extra",
            )

    for name in documented:
        if name not in actual:
            report.error(
                location,
                f"ADR 里列了模型 {name} 的字段，schema 里没有这个模型",
                "docs.model-extra",
            )
    return report
