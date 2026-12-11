"""数据根目录定位与 YAML 读取。

数据布局见 ADR 0002 §8。路径解析顺序（打包成 exe 后也成立）：

  1. 命令行 `--data-dir`
  2. 环境变量 `TEACHER_TIKU_DATA_DIR`
  3. 从当前工作目录向上找到含 `data/curriculum/` 的目录（开发时在仓库里跑）
"""

from __future__ import annotations

import os
from pathlib import Path

import yaml

DATA_DIR_ENV = "TEACHER_TIKU_DATA_DIR"


class DataRootNotFound(RuntimeError):
    pass


def resolve_data_root(explicit: str | Path | None = None) -> Path:
    if explicit is not None:
        candidate = Path(explicit).expanduser().resolve()
        if not (candidate / "curriculum").is_dir():
            raise DataRootNotFound(
                f"--data-dir 指向的目录不是题库数据根：{candidate}（应含 curriculum/ 子目录）"
            )
        return candidate

    env_value = os.environ.get(DATA_DIR_ENV)
    if env_value:
        candidate = Path(env_value).expanduser().resolve()
        if (candidate / "curriculum").is_dir():
            return candidate

    here = Path.cwd().resolve()
    for parent in [here, *here.parents]:
        candidate = parent / "data"
        if (candidate / "curriculum").is_dir():
            return candidate
    raise DataRootNotFound(
        "找不到题库数据目录。请在仓库根目录运行，或设置 TEACHER_TIKU_DATA_DIR / --data-dir。"
    )


def load_yaml(path: Path) -> object:
    # utf-8-sig：容忍 Windows 编辑器加的 BOM；AGENTS.md 要求无 BOM，但读取侧不该为此炸掉。
    text = path.read_text(encoding="utf-8-sig")
    return yaml.safe_load(text)
