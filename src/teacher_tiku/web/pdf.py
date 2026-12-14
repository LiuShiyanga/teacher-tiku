"""`.docx` → `.pdf` 预览转换（M1）。

只用于「生成后在页面上先看一眼」：版式由本机 LibreOffice 转出，属**近似**预览，
打印精度仍以 Word/WPS 打开与实物打印验收为准（constitution 原则 II）。

探测不到 LibreOffice、超时或转换失败都返回 `False`，由界面降级为 HTML 近似预览，
不把老师拦在错误页上，也不假装已经生成 PDF。
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

logger = logging.getLogger(__name__)

CONVERT_TIMEOUT_SECONDS = 180

# LibreOffice 会在 profile 下生成很深的内部路径（user/uno_packages/cache/registry/...），
# Windows 上 profile 目录过长会撞 MAX_PATH 260 让 soffice 直接崩溃（0xC0000409）。
# 把 profile 的绝对路径控制在 90 字符以内，给内部路径留足余量。
PROFILE_PATH_BUDGET = 90

# 临时目录前缀尽量短：省下来的字符都留给 profile 内部路径。
_TEMP_DIR_PREFIX = "tt-"

# Windows 上 LibreOffice 的常见安装位置（PATH 里没有时兜底）。
_LINUX_CANDIDATES = ("/usr/bin/soffice", "/usr/local/bin/soffice", "/opt/libreoffice/program/soffice")


def find_soffice() -> str | None:
    """找本机的 LibreOffice 可执行文件；找不到返回 None。

    Windows 优先 `soffice.com`：它是控制台包装，会等转换结束再返回；
    `soffice.exe` 在部分版本上会立刻返回，`subprocess` 等不到产物。
    """
    for name in ("soffice.com", "soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            return found
    for candidate in _windows_candidates() + list(_LINUX_CANDIDATES):
        path = Path(candidate)
        if path.is_file():
            return str(path)
    return None


def _windows_candidates() -> list[str]:
    candidates: list[str] = []
    roots = [
        os.environ.get("LOCALAPPDATA"),
        os.environ.get("ProgramFiles"),
        os.environ.get("ProgramFiles(x86)"),
        os.environ.get("PROGRAMW6432"),
    ]
    for root in roots:
        if not root:
            continue
        base = Path(root)
        if base.name.lower() == "programs" or "libreoffice" in str(base).lower():
            candidates.extend(str(path) for path in _soffice_under(base))
        programs = base / "Programs"
        if programs.is_dir():
            candidates.extend(str(path) for path in _soffice_under(programs))
        direct = base / "LibreOffice"
        if direct.is_dir():
            candidates.extend(str(path) for path in _soffice_under(direct))
    return candidates


def _soffice_under(base: Path):
    if not base.is_dir():
        return
    for directory in sorted(base.glob("LibreOffice*")):
        for name in ("soffice.com", "soffice.exe"):
            path = directory / "program" / name
            if path.is_file():
                yield path


def convert_to_pdf(docx_path: str | Path, pdf_path: str | Path) -> bool:
    """把 `docx_path` 转成 `pdf_path`；成功返回 True，失败/缺工具返回 False。

    用一次性的 `-env:UserInstallation` 用户目录，避免和老师自己开着的 LibreOffice
    抢同一个配置目录；转换在短路径的系统/用户临时目录里进行（不落仓库根目录），
    成功后才把 PDF 落进 `out/papers/`。

    临时目录清理**尽力而为**：Windows 上 `soffice` 退出后 profile 里仍可能有句柄
    （WinError 145），清理失败不得改变转换结果，也不得把异常抛给界面层。
    """
    executable = find_soffice()
    if executable is None:
        return False

    source = Path(docx_path)
    target = Path(pdf_path)
    if not source.is_file():
        return False

    workdir: Path | None = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        workdir = _make_workdir(target)
        profile = workdir / "profile"
        if not _prepare_writable_dir(profile):
            return False
        command = [
            executable,
            "--headless",
            "--norestore",
            f"-env:UserInstallation={profile.as_uri()}",
            "--convert-to",
            "pdf",
            "--outdir",
            str(workdir),
            str(source),
        ]
        try:
            completed = subprocess.run(
                command,
                cwd=str(workdir),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=CONVERT_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return False

        produced = workdir / f"{source.stem}.pdf"
        if completed.returncode != 0 or not produced.is_file():
            found = sorted(workdir.glob("*.pdf"))
            if not found:
                return False
            produced = found[0]
        try:
            shutil.move(str(produced), str(target))
        except OSError:
            return False
        return True
    except OSError:
        return False
    finally:
        if workdir is not None:
            _cleanup_workdir(workdir)


def _temp_parent_candidates() -> list[Path]:
    """系统/用户临时目录候选，按绝对路径长度从短到长去重排列。"""
    candidates: list[Path] = []
    seen: set[str] = set()

    def add(raw: str | None) -> None:
        if not raw:
            return
        key = os.path.normcase(os.path.abspath(str(raw)))
        if key in seen:
            return
        seen.add(key)
        candidates.append(Path(raw))

    add(tempfile.gettempdir())
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        add(str(Path(local_app_data) / "Temp"))
        add(local_app_data)
    candidates.sort(key=lambda path: len(str(path)))
    return candidates


def _create_temp_workdir(parent: Path) -> Path:
    parent.mkdir(parents=True, exist_ok=True)
    # Windows 上不可写目录会让 tempfile.mkdtemp 把 PermissionError 当成名字冲突，
    # 重试 1 万次才失败；先用一次 os.mkdir 探一下，不可写就立刻换下一个候选。
    probe = parent / f".tt-probe-{uuid.uuid4().hex[:8]}"
    os.mkdir(probe)
    try:
        os.rmdir(probe)
    except OSError:
        pass
    return Path(tempfile.mkdtemp(prefix=_TEMP_DIR_PREFIX, dir=str(parent)))


def _make_workdir(target: Path) -> Path:
    """临时目录按「路径越短越好」挑，优先系统/用户临时目录，不要在仓库根拉屎。

    Windows 上 LibreOffice 的 profile 内部路径很深，profile 目录过长会直接崩；
    所以选路径最短且可写的候选，并保证 profile 绝对路径留够余量。只有系统/用户
    临时目录都建不了时，才退回产物目录旁的 `out/.tmp/`；全都失败才让转换降级。
    """
    out_root = target.parent.parent if target.parent.name == "papers" else target.parent
    last_error: OSError | None = None
    shortest_long: Path | None = None
    for parent in _temp_parent_candidates():
        try:
            workdir = _create_temp_workdir(parent)
        except OSError as exc:
            last_error = exc
            continue
        if len(str(workdir / "profile")) < PROFILE_PATH_BUDGET:
            return workdir
        # 候选已按路径长度排序：第一个可写目录就是系统临时目录里最短的。
        if shortest_long is None:
            shortest_long = workdir
        else:
            _cleanup_workdir(workdir)
    if shortest_long is not None:
        return shortest_long

    try:
        return _create_temp_workdir(out_root / ".tmp")
    except OSError as exc:
        last_error = exc
    raise OSError("无法创建 PDF 临时目录") from last_error


def _prepare_writable_dir(path: Path) -> bool:
    """转换前确保独立 profile 目录存在且可写；建不了就老老实实降级。"""
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write-check"
        probe.write_text("", encoding="utf-8")
        probe.unlink()
    except OSError:
        return False
    return True


def _cleanup_workdir(path: Path) -> None:
    """尽力清理临时目录；任何清理异常都在这里吞掉，绝不改变转换结果。"""
    try:
        shutil.rmtree(path, ignore_errors=True)
    except Exception:
        logger.debug("清理 PDF 临时目录失败：%s", path, exc_info=True)
