"""YAML 行级回写（ADR 0002 §10.2 第 7 步）。

为什么不是「读出 dict → 整份 dump 回去」：题库文件是人工维护的，里面有注释、
空行、字段顺序。整份 dump 会把注释全冲掉，review 的每一次回写都变成一次噪声 diff。

所以这里只动**目标题目块里指定键的那一行**，然后重新加载校验；校验不通过就用原文
回滚并抛异常——宁可失败，不要写坏题库。
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Iterable

import yaml

from teacher_tiku.models.question import QUESTION_ID_RE

_BLOCK_START = "  - id:"
_FIELD_INDENT = "    "
# 题目块与材料块都是 2 空格缩进的 `- id:`，靠 id 格式区分（题 g… / 材料 m-g…）。
_BLOCK_ID_RE = re.compile(r"^\s*-\s*id:\s*(?P<id>\S+)\s*$")


def _plain(value: Any) -> Any:
    """枚举 → 值；日期保留原对象（PyYAML 会写成不带引号的 `2026-12-11`）。"""
    if isinstance(value, Enum):
        return value.value
    return value


def dump_scalar(value: Any) -> str:
    """把一个标量/短列表序列化成单行 YAML。"""
    value = _plain(value)
    text = yaml.safe_dump(
        value, allow_unicode=True, default_flow_style=True, width=10**9, sort_keys=False
    )
    lines = [line for line in text.splitlines() if line.strip() not in ("...", "")]
    if len(lines) != 1:
        # 值里有换行等无法单行表达的内容：退回 JSON 双引号形式（仍是合法 YAML）
        import json

        return json.dumps(value, ensure_ascii=False)
    return lines[0].strip()


def _block_bounds(lines: list[str], question_id: str) -> tuple[int, int]:
    start = -1
    for index, line in enumerate(lines):
        if not line.startswith(_BLOCK_START):
            continue
        raw = line[len(_BLOCK_START) :].strip()
        candidate = raw.strip("'\"")
        if candidate == question_id:
            start = index
            break
    if start < 0:
        raise KeyError(f"文件里找不到题目 {question_id} 的块")

    end = len(lines)
    for index in range(start + 1, len(lines)):
        line = lines[index]
        if line.startswith(_BLOCK_START):
            end = index
            break
        if line and not line.startswith(" "):
            # 顶层键（questions: / materials: / schema_version: ...）
            end = index
            break
    return start, end


def _field_bounds(lines: list[str], start: int, end: int, key: str) -> tuple[int, int] | None:
    prefix = f"{_FIELD_INDENT}{key}:"
    for index in range(start + 1, end):
        if lines[index].startswith(prefix):
            # 字段值若是块状列表（下面的 `      - x`），一起替换掉
            stop = index + 1
            while stop < end and lines[stop].startswith(f"{_FIELD_INDENT}  - "):
                stop += 1
            return index, stop
    return None


def update_question_fields(path: Path, question_id: str, updates: dict[str, Any]) -> str:
    """只改指定题的指定字段，返回新文本（不落盘，方便调用方先校验）。

    `None` 表示「这个字段该没有了」：有就删掉，没有就不动——不要写 `review_note: null`
    这种噪音，review 的 diff 越小越好。
    """
    original = path.read_text(encoding="utf-8-sig")
    lines = original.split("\n")
    start, end = _block_bounds(lines, question_id)

    for key, value in updates.items():
        bounds = _field_bounds(lines, start, end, key)
        if value is None:
            if bounds is not None:
                field_start, field_stop = bounds
                del lines[field_start:field_stop]
                end -= field_stop - field_start
            continue
        new_line = f"{_FIELD_INDENT}{key}: {dump_scalar(value)}"
        if bounds is None:
            # 字段不存在：插在块内最后一个字段之后（块尾的空行/注释之前）
            insert_at = end
            while insert_at > start + 1 and not lines[insert_at - 1].strip():
                insert_at -= 1
            lines.insert(insert_at, new_line)
            end += 1
        else:
            field_start, field_stop = bounds
            lines[field_start:field_stop] = [new_line]
            end += 1 - (field_stop - field_start)
    return "\n".join(lines)


def write_question_fields(path: Path, question_id: str, updates: dict[str, Any]) -> None:
    """回写并自校验；校验失败回滚并抛 ValueError。"""
    original = path.read_text(encoding="utf-8-sig")
    new_text = update_question_fields(path, question_id, updates)
    path.write_text(new_text, encoding="utf-8", newline="\n")
    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
        for question in payload.get("questions", []):
            if str(question.get("id")) != question_id:
                continue
            for key, expected in updates.items():
                actual = question.get(key)
                if _comparable(actual) != _comparable(expected):
                    raise ValueError(
                        f"回写后自校验失败：{question_id}.{key} 期望 {expected!r}，实际 {actual!r}"
                    )
            break
    except Exception:
        path.write_text(original, encoding="utf-8", newline="\n")
        raise


def _comparable(value: Any) -> Any:
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.isoformat()
    value = _plain(value)
    if isinstance(value, list):
        return [_comparable(item) for item in value]
    return value


# ---- 幂等追加：题库铺量的写入步骤（LSYE-17） ------------------------------


@dataclass
class AppendOutcome:
    """一次追加的结果：`added` 是真正写进去的 id，`skipped` 是已存在而跳过的 id。"""

    added: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)

    def render(self) -> str:
        parts: list[str] = []
        if self.added:
            parts.append(f"新增 {len(self.added)} 题：{'、'.join(self.added)}")
        if self.skipped:
            parts.append(f"跳过已存在 {len(self.skipped)} 题：{'、'.join(self.skipped)}")
        return "；".join(parts) or "没有题目可追加"


def question_ids_in(text: str) -> list[str]:
    """按出现顺序列出文本里的**题目** id（跳过 `m-` 开头的材料块）。"""
    ids: list[str] = []
    for line in text.split("\n"):
        match = _BLOCK_ID_RE.match(line)
        if match:
            candidate = match.group("id").strip("'\"")
            if QUESTION_ID_RE.match(candidate):
                ids.append(candidate)
    return ids


def append_question_blocks(path: Path, blocks: Iterable[str]) -> AppendOutcome:
    """把生成好的 YAML 题目块追加到单元文件末尾；文件里已有的 id 一律跳过。

    幂等是硬要求（LSYE-17）：同一次生成跑两遍，第二遍必须**一个字节都不改**文件
    ——否则导出过的待审 CSV 快照会白白失效。所以「没有新题」时不重写文件。

    写入前先整体重新解析 YAML、核对题目 id 序列；对不上就把原文写回去并抛错
    ——宁可失败，不要写坏题库（与 `write_question_fields` 同一个原则）。
    """
    original = path.read_text(encoding="utf-8-sig")
    known = question_ids_in(original)
    known_set = set(known)
    accepted: list[str] = []
    added: list[str] = []
    skipped: list[str] = []

    for block in blocks:
        text = block.strip("\n")
        if not text.strip():
            raise ValueError("追加的题目块是空的")
        first_line = text.split("\n", 1)[0]
        match = _BLOCK_ID_RE.match(first_line)
        if match is None:
            raise ValueError(f"追加的题目块必须以 `- id:` 开头，实际是：{first_line!r}")
        question_id = match.group("id").strip("'\"")
        if not QUESTION_ID_RE.match(question_id):
            raise ValueError(f"追加的题目块 id 格式非法：{question_id!r}，应形如 g6v1u7-022")
        if question_id in known_set:
            skipped.append(question_id)
            continue
        known_set.add(question_id)
        accepted.append(text)
        added.append(question_id)

    if not accepted:
        return AppendOutcome(added=[], skipped=skipped)

    new_text = original.rstrip("\n") + "\n\n" + "\n\n".join(accepted) + "\n"
    _write_appended(path, original, new_text, expected_ids=[*known, *added])
    return AppendOutcome(added=added, skipped=skipped)


def _write_appended(path: Path, original: str, new_text: str, *, expected_ids: list[str]) -> None:
    path.write_text(new_text, encoding="utf-8", newline="\n")
    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("追加后文件不再是 YAML 映射")
        actual = [str(item.get("id")) for item in payload.get("questions") or []]
        if actual != expected_ids:
            raise ValueError(f"追加后题目 id 序列对不上：期望 {expected_ids}，实际 {actual}")
    except Exception:
        path.write_text(original, encoding="utf-8", newline="\n")
        raise
