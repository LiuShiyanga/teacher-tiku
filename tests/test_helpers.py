"""测试用的小工具（fixture 在 conftest.py 里；这里只放纯函数）。"""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_SRC = REPO_ROOT / "data"


def mutate(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text, f"测试前提不成立：{path.name} 里找不到 {old!r}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")


def unit7_file(data_root: Path) -> Path:
    return data_root / "questions" / "grade-6-vol-1" / "unit-7.yaml"
