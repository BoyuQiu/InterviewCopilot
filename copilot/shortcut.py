"""创建当前用户的桌面快捷方式（仅 Windows，不需要第三方 COM 库）。"""
from __future__ import annotations

import base64
import os
from pathlib import Path
import subprocess
import sys

IS_WINDOWS = sys.platform == "win32"
SHORTCUT_NAME = "Interview Copilot.lnk"

_PS_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$desktop = [Environment]::GetFolderPath('Desktop')
if (-not $desktop) { throw 'desktop folder not found' }
$path = Join-Path $desktop $env:IC_SHORTCUT_NAME
$shell = New-Object -ComObject WScript.Shell
$link = $shell.CreateShortcut($path)
$link.TargetPath = $env:IC_SHORTCUT_TARGET
$link.WorkingDirectory = $env:IC_SHORTCUT_WORKDIR
$link.Description = 'Interview Copilot - interview practice assistant'
if ($env:IC_SHORTCUT_ICON) { $link.IconLocation = $env:IC_SHORTCUT_ICON + ',0' }
$link.Save()
Write-Output $path
"""


def _paths():
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        root = exe.parent
    else:
        root = Path(__file__).resolve().parent.parent
        # 与 start.bat 使用相同的顺序，避免从源码创建的入口退回旧版。
        candidates = (root / "dist" / name / (name + ".exe")
                      for name in ("InterviewCopilotPractice",))
        exe = next((path for path in candidates if path.is_file()), None)
    return exe, root


def create_desktop_shortcut():
    """在桌面创建/覆盖 Interview Copilot.lnk，返回快捷方式路径字符串。"""
    if not IS_WINDOWS:
        raise RuntimeError("仅支持 Windows 桌面快捷方式")
    exe, root = _paths()
    if exe is not None and exe.is_file():
        target, workdir = exe, exe.parent
    else:
        launcher = root / "start.bat"
        if not launcher.is_file():
            raise FileNotFoundError("未找到已构建的成品或 start.bat，请先运行 build.ps1")
        target, workdir = launcher, root
    icon = exe if exe and exe.is_file() else root / "assets" / "app.ico"
    env = os.environ.copy()
    env["IC_SHORTCUT_TARGET"] = str(target)
    env["IC_SHORTCUT_WORKDIR"] = str(workdir)
    env["IC_SHORTCUT_ICON"] = str(icon) if icon.is_file() else ""
    env["IC_SHORTCUT_NAME"] = SHORTCUT_NAME
    encoded = base64.b64encode(_PS_SCRIPT.encode("utf-16le")).decode("ascii")
    options = {"env": env, "capture_output": True, "timeout": 20}
    if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
        options["creationflags"] = subprocess.CREATE_NO_WINDOW
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-EncodedCommand", encoded], **options)
    stdout = result.stdout.decode("utf-8", "replace").strip()
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace").strip() or stdout or "PowerShell 执行失败"
        raise RuntimeError(detail[:300])
    lines = [line.strip() for line in stdout.splitlines() if line.strip()]
    path = Path(lines[-1]) if lines else None
    if path is None or not path.is_file():
        raise RuntimeError("快捷方式创建后未找到文件")
    return str(path)
