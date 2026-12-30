$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$dockerCommand = Get-Command docker -ErrorAction SilentlyContinue
$docker = if ($dockerCommand) { $dockerCommand.Source } else { $null }

function Test-Http([string]$uri) {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $uri -TimeoutSec 5
        [PSCustomObject]@{ uri = $uri; status = $response.StatusCode; body = $response.Content }
    } catch {
        [PSCustomObject]@{ uri = $uri; status = 'unreachable'; body = $_.Exception.Message }
    }
}

function Invoke-Docker([string[]]$arguments) {
    try {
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
    $process.WaitForExit()
    return $output.Trim()
    } catch { return '' }
}

Write-Host '依赖容器'
if ($docker) {
    $services = Invoke-Docker @('compose','--env-file',(Join-Path $projectRoot '.env.local'),'ps','--all','--format','table {{.Service}} {{.State}}')
    if ($services) { Write-Host $services } else { Write-Host 'Compose services unavailable' }
} else { Write-Host 'Docker CLI 未找到' }

Write-Host '服务探活'
Test-Http 'http://127.0.0.1:8000/health' | Format-List
Test-Http 'http://127.0.0.1:8000/ready' | Format-List
Test-Http 'http://127.0.0.1:3000/' | Format-List

Write-Host '可选本地模型'
$ollama = Test-Http 'http://127.0.0.1:11434/api/tags'
if ($ollama.status -eq 200) { Write-Host 'Ollama 可用' } else { Write-Host 'Ollama 未运行，云端模型配置仍可使用' }

Write-Host '监听端口'
Get-NetTCPConnection -State Listen -LocalPort 5433,19531,8000,3000,11434 -ErrorAction SilentlyContinue |
    Select-Object LocalAddress,LocalPort,OwningProcess | Format-Table -AutoSize
