"""`.docx` → `.pdf` 预览转换（M1）。

只用于「生成后在页面上先看一眼」：版式由本机 LibreOffice 转出，属**近似**预览，
打印精度仍以 Word/WPS 打开与实物打印验收为准（constitution 原则 II）。

探测不到 LibreOffice、超时或转换失败都返回 `False`，由界面降级为 HTML 近似预览，
不把老师拦在错误页上，也不假装已经生成 PDF。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

CONVERT_TIMEOUT_SECONDS = 180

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
    for candidate in _windows_candidates() + _LINUX_CANDIDATES:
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
    抢同一个配置目录；转换在临时目录里进行，成功后才把 PDF 落进 `out/papers/`。
    """
    executable = find_soffice()
    if executable is None:
        return False

    source = Path(docx_path)
    target = Path(pdf_path)
    if not source.is_file():
        return False

    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="teacher-tiku-pdf-") as raw:
        workdir = Path(raw)
        command = [
            executable,
            "--headless",
            "--norestore",
            f"-env:UserInstallation={(workdir / 'profile').as_uri()}",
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
