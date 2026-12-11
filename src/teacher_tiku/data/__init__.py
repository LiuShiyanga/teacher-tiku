"""数据层：YAML 读取、校验，后续导入 SQLite 索引。

题库数据是唯一事实来源（AGENTS.md 硬规则 2）；本包不做 Word。
"""

from __future__ import annotations

from teacher_tiku.data.sample import (
    DEFAULT_SAMPLE_PATH,
    SampleDataError,
    load_sample_paper,
)

__all__ = ["DEFAULT_SAMPLE_PATH", "SampleDataError", "load_sample_paper"]
