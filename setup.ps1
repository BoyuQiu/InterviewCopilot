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
            break
        }
    }
    if (-not $chosen) { throw '需要 64 位 Python 3.12。' }
    $python = $chosen
}
& $python -I -B (Join-Path $PSScriptRoot 'scripts\prepare.py') --index-url $IndexUrl
if ($LASTEXITCODE -ne 0) { throw '安装或依赖检查失败，请检查上方错误。' }
