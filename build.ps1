[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$root = Join-Path $env:LOCALAPPDATA 'InterviewCopilot'
$python = Join-Path $root 'venv\Scripts\python.exe'
$site = Join-Path $root 'venv\Lib\site-packages'
$dist = Join-Path $PSScriptRoot 'dist'
$name = 'InterviewCopilotPractice'
$out = Join-Path $dist $name
if ((Test-Path -LiteralPath $dist) -and (Get-Item -LiteralPath $dist -Force).LinkType) {
    throw '拒绝向链接目录构建。'
}
if (Test-Path -LiteralPath $out) { throw '已有构建目录，请先移走旧成品，或在新解压目录内构建。' }
& (Join-Path $PSScriptRoot 'setup.ps1')
$stage = Join-Path $root ('public-build\' + [guid]::NewGuid().ToString('N'))
$icon = Join-Path $PSScriptRoot 'assets\app.ico'
$options = @(
    '--onedir','--windowed','--noupx','--name',$name,'--icon',$icon,
    '--distpath',$dist,'--workpath',(Join-Path $stage 'work'),'--specpath',(Join-Path $stage 'spec'),
    '--paths',$PSScriptRoot,'--collect-all','sherpa_onnx','--copy-metadata','sherpa-onnx-core',
    '--collect-all','soxr','--collect-all','pyaudiowpatch',
    '--collect-all','rapidocr_onnxruntime','--copy-metadata','rapidocr-onnxruntime',
    '--collect-data','qtawesome','--copy-metadata','QtPy',
    '--hidden-import','qtpy.QtCore','--hidden-import','qtpy.QtGui','--hidden-import','qtpy.QtWidgets',
    '--hidden-import','download_paraformer','--hidden-import','download_asr',
    '--collect-all','pymupdf','--copy-metadata','pymupdf_layout',
    '--collect-data','docx','--add-data',($icon + ':assets')
)
$soxrLibs = Join-Path $site 'soxr.libs'
if (Test-Path -LiteralPath $soxrLibs -PathType Container) {
    $options += @('--add-binary',((Join-Path $soxrLibs '*.dll') + ':soxr.libs'))
}
$options += Join-Path $PSScriptRoot 'main.py'
$previousCache = $env:PYINSTALLER_CONFIG_DIR
$previousQt = $env:QT_API
Push-Location -LiteralPath $PSScriptRoot
try {
    $env:PYINSTALLER_CONFIG_DIR = Join-Path $stage 'cache'
    $env:QT_API = 'pyside6'
    & $python -I -m PyInstaller @options
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath (Join-Path $out "$name.exe") -PathType Leaf)) {
        throw '构建未完成，请查阅本次 PowerShell 输出。'
    }
} finally {
    $env:PYINSTALLER_CONFIG_DIR = $previousCache
    $env:QT_API = $previousQt
    Pop-Location
}
Write-Host "完成 $out"
Write-Host '请保留整个程序目录。运行 main.py --self-test 或使用成品自检核验启动。'
