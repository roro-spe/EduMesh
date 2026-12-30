$ErrorActionPreference = 'Stop'

$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$archiveRoot = Join-Path $projectRoot '.local-run'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
$runRoot = Join-Path $archiveRoot "local-run-$stamp"
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
$npm = (Get-Command npm.cmd -ErrorAction Stop).Source
$docker = Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\resources\bin\docker.exe'

if (-not (Test-Path -LiteralPath (Join-Path $projectRoot '.env.local'))) { throw '缺少 .env.local，请先按 README 配置本地环境。' }
if (-not (Test-Path -LiteralPath $python)) { throw "缺少 Python 虚拟环境：$python" }
if (-not (Test-Path -LiteralPath $docker)) { throw '未找到 Docker Desktop CLI。请先启动 Docker Desktop。' }
New-Item -ItemType Directory -Path $runRoot -ErrorAction Stop | Out-Null

function Invoke-Docker([string[]]$arguments) {
    $info = [Diagnostics.ProcessStartInfo]::new()
    $info.FileName = $docker
    $info.UseShellExecute = $false
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    foreach ($argument in $arguments) { [void]$info.ArgumentList.Add($argument) }
    $process = [Diagnostics.Process]::new()
    $process.StartInfo = $info
    [void]$process.Start()
    $output = $process.StandardOutput.ReadToEnd()
    $errorOutput = $process.StandardError.ReadToEnd()
    $process.WaitForExit()
    if ($process.ExitCode -ne 0) { throw "Docker CLI 失败：$errorOutput" }
    return $output.Trim()
}

function Get-ListeningOwner([int]$port) {
    return Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty OwningProcess
}

foreach ($port in 5433, 19531) {
    if (-not (Get-ListeningOwner $port)) { throw "依赖端口 $port 未监听。脚本不会创建或拉取数据库容器，请按 README 启动已有容器。" }
}
foreach ($service in 'postgres', 'milvus') {
    $state = Invoke-Docker @('compose','--env-file',(Join-Path $projectRoot '.env.local'),'ps','--status','running','--services')
    if ($state -notmatch "(?m)^$service$") { throw "Compose 服务 $service 未处于 running 状态。" }
}

function Assert-ExistingEduMeshPort([int]$port, [string]$kind) {
    $owner = Get-ListeningOwner $port
    if (-not $owner) { return }
    $row = Get-CimInstance Win32_Process -Filter "ProcessId=$owner"
    $command = [string]$row.CommandLine
    $valid = if ($kind -eq 'backend') { $command -match 'uvicorn\s+backend\.main:app' -and $command -match [regex]::Escape($projectRoot) } else { $command -match 'vite' -and $command -match [regex]::Escape($projectRoot) }
    if (-not $valid) { throw "端口 $port 已被非 EduMesh 项目进程占用（PID $owner），脚本不会接管。" }
}

$started = @()
foreach ($spec in @(
    @{ Name = 'backend'; File = $python; Args = '-m backend.main'; Log = 'backend'; Working = $projectRoot; Extra = @('-m','uvicorn','backend.main:app','--host','127.0.0.1','--port','8000') },
    @{ Name = 'frontend'; File = $npm; Args = '--prefix frontend run dev'; Log = 'frontend'; Working = $projectRoot; Extra = @('--prefix','frontend','run','dev','--','--host','127.0.0.1','--strictPort') }
)) {
    $port = if ($spec.Name -eq 'backend') { 8000 } else { 3000 }
    Assert-ExistingEduMeshPort $port $spec.Name
    if (Get-ListeningOwner $port) { Write-Host "$($spec.Name) 已在 $port 监听，复用现有进程。"; continue }
    $out = Join-Path $runRoot "$($spec.Log).out.log"
    $err = Join-Path $runRoot "$($spec.Log).err.log"
    $process = Start-Process -FilePath $spec.File -ArgumentList $spec.Extra -WorkingDirectory $spec.Working -RedirectStandardOutput $out -RedirectStandardError $err -WindowStyle Hidden -PassThru
    $started += [ordered]@{ name = $spec.Name; pid = $process.Id; path = $spec.File; started_at = (Get-Date).ToUniversalTime().ToString('o'); port = $port; stdout = $out; stderr = $err }
}

$started | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $runRoot 'processes.json') -Encoding UTF8
Write-Host "运行记录：$runRoot"
Write-Host '请运行 scripts/check-dev.ps1 检查服务就绪。'
