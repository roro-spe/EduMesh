$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$archiveRoot = Join-Path $projectRoot '.local-run'
if (-not (Test-Path -LiteralPath $archiveRoot)) { Write-Host '没有找到本次启动记录。'; exit 0 }
$run = Get-ChildItem -LiteralPath $archiveRoot -Directory -Filter 'local-run-*' | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $run) { Write-Host '没有找到本次启动记录。'; exit 0 }
$record = Join-Path $run.FullName 'processes.json'
if (-not (Test-Path -LiteralPath $record)) { Write-Host "没有进程记录：$record"; exit 0 }

$entries = @(Get-Content -LiteralPath $record -Raw | ConvertFrom-Json)
foreach ($entry in $entries) {
    $process = Get-Process -Id ([int]$entry.pid) -ErrorAction SilentlyContinue
    if (-not $process) { Write-Host "$($entry.name) 已退出"; continue }
    $command = (Get-CimInstance Win32_Process -Filter "ProcessId=$($entry.pid)").CommandLine
    if (($entry.name -eq 'backend' -and $process.Path -ne $entry.path) -or ($entry.name -eq 'frontend' -and $command -notmatch 'npm|vite|node')) {
        Write-Warning "跳过身份不匹配的进程 $($entry.pid)"
        continue
    }
    Stop-Process -Id $process.Id -Force
    Write-Host "已停止本次记录的 $($entry.name) ($($entry.pid))"
}
Write-Host "日志和记录保留在：$($run.FullName)"
