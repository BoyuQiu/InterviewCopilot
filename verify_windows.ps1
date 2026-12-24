[CmdletBinding()]
param(
    [string]$AppDirectory = (Join-Path $PSScriptRoot 'dist\InterviewCopilotPractice'),
    [switch]$Full,
    [string]$TestProfile
)
$ErrorActionPreference = 'Stop'
$exe = Join-Path (Resolve-Path -LiteralPath $AppDirectory).ProviderPath 'InterviewCopilotPractice.exe'
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { throw '请先解压完整的 Windows 包或运行 build.ps1。' }
$mock = Join-Path $env:TEMP ('copilot-check-' + [guid]::NewGuid().ToString('N'))
$profileRoot = Join-Path $mock 'profile'
$local = Join-Path $profileRoot 'AppData\Local'
if ($TestProfile) {
    if (-not $Full) { throw '模型测试需要 -Full。' }
    $local = (Resolve-Path -LiteralPath $TestProfile).ProviderPath
    if (-not (Test-Path -LiteralPath (Join-Path $local 'InterviewCopilot\models\asr\zh.wav'))) {
        throw '测试目录缺少官方语音样本。'
    }
}
$roam = Join-Path $profileRoot 'AppData\Roaming'
$temp = Join-Path $mock 'Temp'
$work = Join-Path $mock 'empty cwd'
foreach ($path in ($local,$roam,$temp,$work)) { [void][IO.Directory]::CreateDirectory($path) }
$report = Join-Path $local 'InterviewCopilot\diagnostics\last-test.json'
$psi = [Diagnostics.ProcessStartInfo]::new()
$psi.FileName = $exe
$psi.Arguments = '--self-test'
if ($Full) { $psi.Arguments += ' --full' }
if ($TestProfile) { $psi.Arguments += ' --with-models' }
$psi.WorkingDirectory = $work
$psi.UseShellExecute = $false
$psi.CreateNoWindow = $true
$psi.WindowStyle = [Diagnostics.ProcessWindowStyle]::Hidden
$vars = $psi.EnvironmentVariables
$vars.Clear()
foreach ($key in ('SystemRoot','WINDIR','SystemDrive','NUMBER_OF_PROCESSORS','PROCESSOR_ARCHITECTURE',
                   'ProgramData','ProgramFiles','ComSpec','OS','CommonProgramFiles')) {
    $val = [Environment]::GetEnvironmentVariable($key)
    if ($val) { $vars[$key] = $val }
}
$vars['PATH'] = "$env:SystemRoot\System32;$env:SystemRoot"
$vars['USERPROFILE'] = $profileRoot
$vars['LOCALAPPDATA'] = $local
$vars['APPDATA'] = $roam
$vars['HOME'] = $profileRoot
$vars['TEMP'] = $temp
$vars['TMP'] = $temp
$vars['QT_QPA_PLATFORM'] = 'windows'
$started = [DateTime]::UtcNow
$p = [Diagnostics.Process]::Start($psi)
if (-not $p.WaitForExit(180000)) {
    $p.Kill()
    throw '成品自检超时。'
}
if ($Full) {
    if (-not (Test-Path -LiteralPath $report -PathType Leaf) -or
        (Get-Item -LiteralPath $report).LastWriteTimeUtc -lt $started) { throw '没有生成本次自检结果。' }
    $result = Get-Content -LiteralPath $report -Raw -Encoding UTF8 | ConvertFrom-Json
    $result | ConvertTo-Json
    if (-not $result.success -or -not $result.frozen -or -not $result.full -or
        $result.with_models -ne [bool]$TestProfile) { throw '成品核验失败，请检查失败步骤。' }
}
if ($p.ExitCode -ne 0) { throw "成品退出码 $($p.ExitCode)" }
Write-Host '成品启动核验通过。'
