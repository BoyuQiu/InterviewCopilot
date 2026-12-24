[CmdletBinding()]
param(
    [string]$IndexUrl = 'https://pypi.org/simple'
)

$ErrorActionPreference = 'Stop'
$base = Join-Path $env:LOCALAPPDATA 'InterviewCopilot'
$venv = Join-Path $base 'venv'
$python = Join-Path $venv 'Scripts\python.exe'
$requirements = Join-Path $PSScriptRoot 'requirements.txt'
if (-not (Test-Path -LiteralPath $requirements -PathType Leaf)) {
    throw "未找到依赖清单 $requirements"
}

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    # 优先使用已验证的 CPython 3.12，避免触发 Microsoft Store 占位程序。
    $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
    $candidates = @()
    if ($launcher) {
        $candidates += & $launcher.Source -0p 2>$null | ForEach-Object {
            if ($_ -match '([A-Za-z]:\\.*\\python\.exe)\s*$') { $Matches[1] }
        }
    }
    $candidates += Get-Command python.exe -All -ErrorAction SilentlyContinue |
        Where-Object { $_.Source -notmatch '\\Microsoft\\WindowsApps\\python\.exe$' } |
        ForEach-Object { $_.Source }
    $chosen = $null
    foreach ($candidate in ($candidates | Select-Object -Unique)) {
        if (-not $candidate -or -not (Test-Path -LiteralPath $candidate -PathType Leaf)) { continue }
        $version = & $candidate -I -c 'import sys; print(sys.version_info.minor if sys.version_info.major == 3 and sys.maxsize > 2**32 else 0)'
        if ($LASTEXITCODE -eq 0 -and $version -eq '12') {
            $chosen = $candidate
            if ($version -eq '12') { break }
        }
    }
    if (-not $chosen) { throw '需要 64 位 Python 3.12。' }
    Write-Host "正在创建独立环境 $venv"
    & $chosen -I -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw '创建虚拟环境失败。请检查 Python 安装和可用磁盘空间。' }
}

Write-Host "正在检查依赖 $python"
$check = @'
import importlib.metadata as metadata
import pathlib, sys
if sys.prefix == sys.base_prefix or sys.maxsize <= 2**32 or sys.version_info[:2] != (3,12):
    raise SystemExit(2)
lines = pathlib.Path(sys.argv[1]).read_text(encoding='utf-8-sig').splitlines()
for line in lines:
    line = line.strip()
    if not line or line.startswith('#'):
        continue
    name, _, expected = line.partition('==')
    try:
        if not expected or metadata.version(name) != expected:
            raise SystemExit(3)
    except metadata.PackageNotFoundError:
        raise SystemExit(3)
'@
& $python -I -c $check $requirements
if ($LASTEXITCODE -eq 3) {
    Write-Host '正在安装缺少或版本不匹配的依赖…'
    $previousConfig = $env:PIP_CONFIG_FILE
    try {
        $env:PIP_CONFIG_FILE = 'nul'
        & $python -I -m pip --isolated --disable-pip-version-check install --index-url $IndexUrl --only-binary=:all: --requirement $requirements
        if ($LASTEXITCODE -ne 0) { throw '安装依赖失败，请检查网络连接以及 Python 版本后重试。' }
    }
    finally {
        $env:PIP_CONFIG_FILE = $previousConfig
    }
}
elseif ($LASTEXITCODE -ne 0) {
    throw "项目环境不可用，请检查 $venv 中的 64 位 Python 版本。"
}
else {
    Write-Host '依赖版本已匹配，跳过下载。'
}

& $python -I -m pip --disable-pip-version-check check
if ($LASTEXITCODE -ne 0) { throw '依赖一致性检查失败。' }
& $python -I -c 'import PySide6.QtWidgets, qtawesome, pymupdf, docx, numpy, soxr, sherpa_onnx, pyaudiowpatch, psutil, requests, PyInstaller, rapidocr_onnxruntime, cv2, PIL'
if ($LASTEXITCODE -ne 0) { throw '核心依赖导入失败，请查看上方错误。' }
Write-Host '依赖检查完成。模型由 download_models.py 单独管理。'
