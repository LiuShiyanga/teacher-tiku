"""校对口 CSV 的列定义与读写（ADR 0002 §10.1）。

**列是冻结契约**：老师的 CSV 里已经填了 approve/reject，改列名等于让他们重填。
所以这里用常量固定列顺序，`review apply` 会逐列比对表头，多一列少一列都报错。

编码：UTF-8 with BOM、CRLF 行尾——Excel 直接双击打开不乱码。其余数据文件保持
UTF-8 无 BOM（AGENTS.md）。
"""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from teacher_tiku.models.knowledge import nfc
from teacher_tiku.models.question import Question

CSV_COLUMNS: tuple[str, ...] = (
    "id",
    "年级",
    "册",
    "单元",
    "课文",
    "题型",
    "知识点",
    "题干",
    "选项",
    "答案",
    "解析",
    "来源",
    "生成模型/提示词版本",
    "生成时间",
    "审核结果",
)

VERDICT_COLUMN = "审核结果"
VERDICT_APPROVE = "approve"
VERDICT_REJECT = "reject"

_CN_NUMERALS = {1: "一", 2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "七", 8: "八"}
_SOURCE_LABELS = {"own": "自编", "adapted": "改编", "generated": "生成"}


def grade_label(grade: int) -> str:
    return f"{_CN_NUMERALS.get(grade, grade)}年级"


def volume_label(volume: int) -> str:
    return "上册" if volume == 1 else "下册"


def fingerprint(text: str) -> str:
    """题干/答案的并发检测指纹。NFC 后取 SHA-256，避免等价码点被误判成改动。"""
    return hashlib.sha256(nfc(text).encode("utf-8")).hexdigest()


def row_for(
    question: Question, *, type_names: dict[str, str], knowledge_names: dict[str, str]
) -> dict[str, str]:
    generated = ""
    if question.generated_by is not None:
        generated = f"{question.generated_by.model} / {question.generated_by.prompt_version}"
    else:
        generated = ""
    generated_at = question.generated_at.isoformat(sep=" ") if question.generated_at else ""
    options = " | ".join(question.options_for_display())
    knowledge = "、".join(knowledge_names.get(point, point) for point in question.knowledge_points)
    type_name = type_names.get(question.type_code, question.type_code)
    return {
        "id": question.id,
        "年级": grade_label(question.grade),
        "册": volume_label(question.volume),
        "单元": f"第{question.unit}单元",
        "课文": question.lesson,
        "题型": f"{type_name}（{question.type_code}）",
        "知识点": knowledge,
        "题干": question.stem,
        "选项": options,
        "答案": question.answer,
        "解析": question.explanation,
        "来源": _SOURCE_LABELS.get(question.source.value, question.source.value),
        "生成模型/提示词版本": generated,
        "生成时间": generated_at,
        VERDICT_COLUMN: "",
    }


def write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=list(CSV_COLUMNS), lineterminator="\r\n", quoting=csv.QUOTE_MINIMAL
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in CSV_COLUMNS})


class CsvFormatError(ValueError):
    pass


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise CsvFormatError("CSV 没有表头，无法识别列")
        header = tuple(name.strip() for name in reader.fieldnames)
        if header != CSV_COLUMNS:
            missing = [column for column in CSV_COLUMNS if column not in header]
            extra = [column for column in header if column not in CSV_COLUMNS]
            detail = []
            if missing:
                detail.append(f"缺列：{'、'.join(missing)}")
            if extra:
                detail.append(f"多列：{'、'.join(extra)}")
            if not detail:
                detail.append("列顺序与校对口约定不一致")
            raise CsvFormatError(
                "CSV 表头不符合 freeze 的列定义（" + "；".join(detail) + "）。"
                "请重新用 teacher-tiku review export 导出后再填。"
            )
        rows: list[dict[str, str]] = []
        for raw in reader:
            if not any((value or "").strip() for value in raw.values() if isinstance(value, str)):
                continue
            rows.append(
                {key.strip(): (value or "") for key, value in raw.items() if key is not None}
            )
        return rows


# ---- 快照：并发保护的另一半 ------------------------------------------------

SNAPSHOT_SUFFIX = ".snapshot.json"


def snapshot_path_for(csv_path: Path) -> Path:
    return Path(str(csv_path) + SNAPSHOT_SUFFIX)


def write_snapshot(csv_path: Path, questions: list[Question]) -> Path:
    path = snapshot_path_for(csv_path)
    payload: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": datetime.now().replace(microsecond=0).isoformat(),
        "rows": {
            question.id: {
                "stem_sha256": fingerprint(question.stem),
                "answer_sha256": fingerprint(question.answer),
                "review_status": question.review_status.value,
            }
            for question in questions
        },
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def read_snapshot(csv_path: Path) -> dict[str, Any]:
    path = snapshot_path_for(csv_path)
    if not path.is_file():
        raise CsvFormatError(
            f"找不到导出快照 {path.name}：无法检测「导出后题目被改过」的情况。"
            "请重新导出校对清单（review export），不要手工拼 CSV。"
        )
    return json.loads(path.read_text(encoding="utf-8"))
