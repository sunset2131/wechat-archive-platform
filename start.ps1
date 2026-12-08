[CmdletBinding(DefaultParameterSetName = 'Start')]
param(
    [Parameter(ParameterSetName = 'Start')]
    [Parameter(ParameterSetName = 'Prepare')]
    [switch]$SkipFrontendBuild,
    [Parameter(Mandatory, ParameterSetName = 'Prepare')]
    [switch]$PrepareOnly,
    [Parameter(Mandatory, ParameterSetName = 'Stop')]
    [switch]$Stop,
    [Parameter(Mandatory, ParameterSetName = 'Restart')]
    [switch]$Restart,
    [Parameter(Mandatory, ParameterSetName = 'Rebuild')]
    [switch]$RebuildFrontend,
    [Parameter(Mandatory, ParameterSetName = 'Status')]
    [switch]$Status
)

$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv311\Scripts\python.exe'
$web = Join-Path $PSScriptRoot 'web'
$dist = Join-Path $web 'dist'
$runtime = Join-Path $PSScriptRoot '.runtime\service'
$stateFile = Join-Path $runtime 'service.json'
$readyFile = Join-Path $runtime 'ready'
$stopFile = Join-Path $runtime 'stop'
$stderrLog = Join-Path $runtime 'stderr.log'
$legacyRuntime = Join-Path $PSScriptRoot '.archive-runtime'

function Invoke-Checked([string]$Program, [string[]]$Arguments, [string]$Failure) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Failure ($LASTEXITCODE)" }
}

function Assert-LocalDirectory([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if ($item -and (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint))) {
        throw "目录必须是本项目中的普通目录：$Path"
    }
}

function Get-ManagedProcesses {
    $managedProcesses = @()
    foreach ($candidateRuntime in @($runtime, $legacyRuntime)) {
        Assert-LocalDirectory $candidateRuntime
        $candidateStateFile = Join-Path $candidateRuntime 'service.json'
        if (-not (Test-Path -LiteralPath $candidateStateFile -PathType Leaf)) { continue }
        try {
            $state = Get-Content -LiteralPath $candidateStateFile -Raw | ConvertFrom-Json
            $process = Get-Process -Id $state.pid -ErrorAction SilentlyContinue
            if ($process -and -not $process.HasExited -and $process.StartTime.ToUniversalTime().Ticks.ToString() -eq $state.started) {
                $managedProcesses += [pscustomobject]@{
                    Process = $process
                    StateFile = $candidateStateFile
                    ReadyFile = Join-Path $candidateRuntime 'ready'
                    StopFile = Join-Path $candidateRuntime 'stop'
                    StderrLog = Join-Path $candidateRuntime 'stderr.log'
                }
            }
        } catch {
            continue
        }
    }
    return $managedProcesses
}

function Stop-ManagedService($ManagedService) {
    $process = $ManagedService.Process
    [IO.File]::WriteAllText($ManagedService.StopFile, '')
    Write-Host "正在停止 Web 和采集 Worker（PID $($process.Id)）…"
    if (-not $process.WaitForExit(45000)) {
        throw "等待服务停止超时。请查看 $($ManagedService.StderrLog)，再用 -Stop 检查。"
    }
    Remove-Item -LiteralPath $ManagedService.StateFile, $ManagedService.ReadyFile, $ManagedService.StopFile -Force -ErrorAction SilentlyContinue
    Write-Host '服务已停止。'
}

function Initialize-Python {
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        Invoke-Checked 'py.exe' @('-3.11', '-m', 'venv', '.venv311') '创建 Python 环境失败'
    }
    & $python -c "from importlib.util import find_spec; import sys; sys.exit(not all(map(find_spec, ('alembic', 'fastapi', 'psycopg', 'uvicorn'))))"
    if ($LASTEXITCODE -ne 0) {
        Invoke-Checked $python @('-m', 'pip', 'install', '-e', '.[server,test]') '安装 Python 依赖失败'
    }
}

function Build-Frontend([string]$OutputDirectory) {
    Assert-LocalDirectory $web
    if (-not (Test-Path -LiteralPath (Join-Path $web 'package.json') -PathType Leaf)) {
        throw '找不到 web\package.json，请完整解压项目文件后再运行。'
    }
    Push-Location -LiteralPath $web
    try {
        if (-not (Test-Path -LiteralPath 'node_modules\.bin\vite.cmd' -PathType Leaf)) {
            Invoke-Checked 'npm.cmd' @('ci', '--include=dev', '--no-audit', '--no-fund') '安装前端依赖失败'
        }
        Invoke-Checked 'npm.cmd' @('run', 'build', '--', '--outDir', $OutputDirectory) '构建前端失败'
        if (-not (Test-Path -LiteralPath (Join-Path $OutputDirectory 'index.html') -PathType Leaf)) {
            throw '构建未生成前端入口 index.html。'
        }
    } finally {
        Pop-Location
    }
}

function Publish-Frontend([string]$PreparedDist, [string]$PreviousDist) {
    Assert-LocalDirectory $web
    Assert-LocalDirectory $dist
    Assert-LocalDirectory $PreparedDist
    $hadDist = Test-Path -LiteralPath $dist -PathType Container
    if ($hadDist) { [IO.Directory]::Move($dist, $PreviousDist) }
    try {
        [IO.Directory]::Move($PreparedDist, $dist)
    } catch {
        if ($hadDist) { [IO.Directory]::Move($PreviousDist, $dist) }
        throw
    }
}

function Start-ManagedService {
    Remove-Item -LiteralPath $readyFile, $stopFile -Force -ErrorAction SilentlyContinue
    $serviceId = & $python -m wechat_mobile_office_archive --launch-managed $runtime
    if ($LASTEXITCODE -ne 0 -or $serviceId -notmatch '^\d+$') { throw '无法创建后台服务进程。' }
    $process = Get-Process -Id ([int]$serviceId) -ErrorAction SilentlyContinue
    if (-not $process) { throw "后台服务退出。请查看：$stderrLog" }
    try {
        @{ pid = $process.Id; started = $process.StartTime.ToUniversalTime().Ticks.ToString() } |
            ConvertTo-Json -Compress | Set-Content -LiteralPath $stateFile -Encoding UTF8

        $deadline = [datetime]::UtcNow.AddSeconds(45)
        while (-not $process.HasExited -and [datetime]::UtcNow -lt $deadline) {
            if (Test-Path -LiteralPath $readyFile -PathType Leaf) {
                Write-Host "服务已在后台运行（PID $($process.Id)）。日志：$stderrLog"
                return
            }
            Start-Sleep -Milliseconds 200
        }
        throw "后台启动失败或等待就绪超时。请检查监听端口及日志：$stderrLog"
    } catch {
        if (-not $process.HasExited) {
            [IO.File]::WriteAllText($stopFile, '')
        }
        throw
    }
}

Push-Location -LiteralPath $PSScriptRoot
try {
    Assert-LocalDirectory $runtime
    [void][IO.Directory]::CreateDirectory($runtime)
    try {
        $lock = [IO.File]::Open((Join-Path $runtime 'control.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
    } catch [IO.IOException] {
        throw '另一个启动脚本正在操作，请稍后重试。'
    }

    $managedProcesses = @(Get-ManagedProcesses)
    if ($Status) {
        if ($managedProcesses.Count -eq 0) { Write-Host '后台服务未运行。'; return }
        foreach ($managedService in $managedProcesses) {
            if (Test-Path -LiteralPath $managedService.StopFile) { $state = '正在停止' }
            elseif (Test-Path -LiteralPath $managedService.ReadyFile) { $state = '运行中' }
            else { $state = '正在启动' }
            Write-Host "后台服务$state（PID $($managedService.Process.Id)）。日志：$($managedService.StderrLog)"
        }
        return
    }
    if ($Stop) {
        if ($managedProcesses.Count -eq 0) {
            Write-Host '本目录没有由启动脚本管理的服务。旧版前台实例请在原窗口按 Ctrl+C 停止。'
            return
        }
        foreach ($managedService in $managedProcesses) { Stop-ManagedService $managedService }
        return
    }
    if ($managedProcesses.Count -gt 0 -and -not ($Restart -or $RebuildFrontend)) {
        if ($PrepareOnly) { throw '请先停止后台服务，再执行准备操作。' }
        $processIds = ($managedProcesses | ForEach-Object { $_.Process.Id }) -join ', '
        Write-Host "已存在后台服务（PID $processIds）。可用 -Status 查看状态或用 -Restart 重启。"
        return
    }

    $build = $RebuildFrontend -or (-not $SkipFrontendBuild -and -not $Restart)
    if (-not $build -and -not $PrepareOnly -and -not (Test-Path -LiteralPath (Join-Path $dist 'index.html') -PathType Leaf)) {
        throw '找不到 web\dist\index.html，请先正常启动构建，或使用 -RebuildFrontend。'
    }
    Initialize-Python
    if ($build) {
        $buildId = [guid]::NewGuid().ToString('N')
        $preparedDist = Join-Path $runtime "frontend-next-$buildId"
        $previousDist = Join-Path $runtime "frontend-old-$buildId"
        Build-Frontend $preparedDist
    }

    foreach ($managedService in $managedProcesses) { Stop-ManagedService $managedService }
    Invoke-Checked $python @('-m', 'wechat_mobile_office_archive', 'db', 'upgrade') '数据库升级失败'
    if ($build) {
        Publish-Frontend $preparedDist $previousDist
        $published = $true
    }
    if (-not $PrepareOnly) { Start-ManagedService }
} finally {
    try {
        foreach ($path in @($preparedDist; if ($published) { $previousDist })) {
            if ($path -and (Test-Path -LiteralPath $path)) {
                Assert-LocalDirectory $path
                $resolved = (Resolve-Path -LiteralPath $path).Path
                if ((Split-Path -Parent $resolved) -eq (Resolve-Path -LiteralPath $runtime).Path) {
                    Remove-Item -LiteralPath $resolved -Recurse -Force
                }
            }
        }
    } finally {
        if ($lock) { $lock.Dispose() }
        Pop-Location
    }
}
