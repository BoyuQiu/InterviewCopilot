[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$python = Join-Path $env:LOCALAPPDATA 'InterviewCopilot\venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { throw 'Run setup.ps1 first.' }
$priorPlatform = $env:QT_QPA_PLATFORM
$priorKey = $env:INTERVIEW_API_KEY
Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    $env:QT_QPA_PLATFORM = 'windows'
    $env:INTERVIEW_API_KEY = $null
    & $python -B -X utf8 -m unittest discover -s tests -v
    if ($LASTEXITCODE -ne 0) { throw 'Unit tests failed.' }
    & $python -B -X utf8 .\main.py --self-test
    if ($LASTEXITCODE -ne 0) { throw 'Desktop smoke test failed.' }
    Write-Host 'Unit tests and desktop smoke test passed.'
} finally {
    $env:QT_QPA_PLATFORM = $priorPlatform
    $env:INTERVIEW_API_KEY = $priorKey
    Pop-Location
}
