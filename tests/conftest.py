import shutil
from pathlib import Path

import pytest

from teacher_tiku.data.repository import load_repository
from tests.test_helpers import DATA_SRC


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return DATA_SRC.parent


@pytest.fixture
def repo():
    return load_repository(DATA_SRC)


@pytest.fixture
def data_copy(tmp_path: Path) -> Path:
    """把 data/ 整棵复制到临时目录，供破坏性测试改动。"""
    target = tmp_path / "data"
    shutil.copytree(DATA_SRC, target)
    return target
