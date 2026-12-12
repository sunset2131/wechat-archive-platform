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
$previousProject = Join-Path (Split-Path -Parent $PSScriptRoot) 'wechat-cli'
$previousRuntime = Join-Path $previousProject '.runtime\service'
$previousLegacyRuntime = Join-Path $previousProject '.archive-runtime'

function Invoke-Checked([string]$Program, [string[]]$Arguments, [string]$Failure) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Failure ($LASTEXITCODE)" }
}

function Invoke-PythonScript([string]$Script, [string[]]$ScriptArguments, [switch]$NoSite) {
    $encodedScript = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($Script))
    $bootstrap = 'import base64,sys;exec(base64.b64decode(sys.argv[1]))'
    $locationPushed = $false
    if (-not [string]::IsNullOrWhiteSpace($env:TEMP) -and (Test-Path -LiteralPath $env:TEMP -PathType Container)) {
        try {
            Push-Location -LiteralPath $env:TEMP -ErrorAction Stop
            $locationPushed = $true
        } catch {
            $locationPushed = $false
        }
    }
    if (-not $locationPushed -and -not [string]::IsNullOrWhiteSpace($env:SystemRoot) -and (Test-Path -LiteralPath $env:SystemRoot -PathType Container)) {
        try {
            Push-Location -LiteralPath $env:SystemRoot -ErrorAction Stop
            $locationPushed = $true
        } catch {
            $locationPushed = $false
        }
    }
    if (-not $locationPushed) {
        throw '找不到可用于 Python 环境探测的临时目录或 Windows 目录。'
    }
    try {
        $arguments = @()
        if ($NoSite) { $arguments += '-S' }
        $arguments += @('-c', $bootstrap, $encodedScript) + $ScriptArguments
        $output = @(& $python @arguments)
        $exitCode = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    [pscustomobject]@{ Output = $output; ExitCode = $exitCode }
}

function Assert-LocalDirectory([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if ($item -and (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint))) {
        throw "目录必须是本项目中的普通目录：$Path"
    }
}

function Get-ManagedProcesses {
    $managedProcesses = @()
    $seenRuntimePaths = @()
    $seenProcessIds = @()
    $candidates = @(
        [pscustomobject]@{ Runtime = $runtime; Label = '当前目录' },
        [pscustomobject]@{ Runtime = $legacyRuntime; Label = '旧版运行目录' },
        [pscustomobject]@{ Runtime = $previousRuntime; Label = '原项目目录' },
        [pscustomobject]@{ Runtime = $previousLegacyRuntime; Label = '原项目旧版运行目录' }
    )
    foreach ($candidate in $candidates) {
        $candidateRuntime = [IO.Path]::GetFullPath($candidate.Runtime)
        if ($seenRuntimePaths -contains $candidateRuntime) { continue }
        $seenRuntimePaths += $candidateRuntime
        try {
            Assert-LocalDirectory $candidateRuntime
            $candidateStateFile = Join-Path $candidateRuntime 'service.json'
            if (-not (Test-Path -LiteralPath $candidateStateFile -PathType Leaf)) { continue }
            $state = Get-Content -LiteralPath $candidateStateFile -Raw | ConvertFrom-Json
            $process = Get-Process -Id $state.pid -ErrorAction SilentlyContinue
            if ($process -and -not $process.HasExited -and $process.StartTime.ToUniversalTime().Ticks.ToString() -eq $state.started) {
                if ($seenProcessIds -contains $process.Id) { continue }
                $seenProcessIds += $process.Id
                $controlRuntime = $candidateRuntime
                if ($state.managed_dir) {
                    $storedRuntime = [IO.Path]::GetFullPath([string]$state.managed_dir)
                    if ([IO.Path]::IsPathRooted($storedRuntime)) { $controlRuntime = $storedRuntime }
                } else {
                    try {
                        $processInfo = Get-CimInstance Win32_Process -Filter "ProcessId = $($process.Id)" -ErrorAction Stop
                        $commandLine = [string]$processInfo.CommandLine
                        # 旧状态需从命令行恢复控制目录，保留路径中的空格，排除后续的 --web-only 等参数。
                        $managedDirMatch = [regex]::Match($commandLine, '(?:^|\s)--managed-dir\s+("[^"]+"|[^"]+?)(?=\s+--|\s*$)')
                        if ($managedDirMatch.Success -and $commandLine -match '(?:^|\s)-m\s+(?:wechat_mobile_office_archive|wechat_archive)(?:\s|$)') {
                            $processRuntime = $managedDirMatch.Groups[1].Value.Trim().Trim('"')
                            if ([IO.Path]::IsPathRooted($processRuntime)) { $controlRuntime = [IO.Path]::GetFullPath($processRuntime) }
                        }
                    } catch {
                        Write-Warning "无法读取 PID $($process.Id) 的原控制目录，将使用状态文件所在目录。"
                    }
                }
                $controlRuntimeExists = Test-Path -LiteralPath $controlRuntime -PathType Container
                $managedProcesses += [pscustomobject]@{
                    Process = $process
                    Started = [string]$state.started
                    StateFile = $candidateStateFile
                    ReadyFile = Join-Path $controlRuntime 'ready'
                    StopFile = Join-Path $controlRuntime 'stop'
                    StderrLog = Join-Path $controlRuntime 'stderr.log'
                    ControlRuntimeExists = $controlRuntimeExists
                    Label = $candidate.Label
                }
            }
        } catch {
            Write-Warning "无法读取托管服务状态 $candidateRuntime：$($_.Exception.Message)"
            continue
        }
    }
    return $managedProcesses
}

function Stop-ManagedService($ManagedService) {
    $process = $ManagedService.Process

    function Stop-ManagedProcessTree {
        $process.Refresh()
        if ($process.HasExited) { return }
        $actualStarted = $process.StartTime.ToUniversalTime().Ticks.ToString()
        if ($actualStarted -ne $ManagedService.Started) {
            throw "PID $($process.Id) 已被其他进程复用，拒绝结束不匹配的进程。"
        }
        try {
            Invoke-Checked 'taskkill.exe' @('/PID', $process.Id.ToString(), '/T', '/F') '结束托管服务进程树失败'
        } catch {
            $process.Refresh()
            if (-not $process.HasExited -and $process.StartTime.ToUniversalTime().Ticks.ToString() -eq $ManagedService.Started) { throw }
        }
        $process.Refresh()
        if (-not $process.WaitForExit(10000)) {
            throw "服务 PID $($process.Id) 结束进程树后仍在运行。请查看 $($ManagedService.StderrLog)，并检查服务进程。"
        }
    }

    $stopSignalSent = $false
    if ($ManagedService.ControlRuntimeExists -and (Test-Path -LiteralPath (Split-Path -Parent $ManagedService.StopFile) -PathType Container)) {
        try {
            [IO.File]::WriteAllText($ManagedService.StopFile, '')
            $stopSignalSent = $true
        } catch {
            Write-Warning "无法写入 PID $($process.Id) 的停止信号，将结束该服务进程树：$($_.Exception.Message)"
        }
    }

    if ($stopSignalSent) {
        Write-Host "正在停止 $($ManagedService.Label) Web 和采集 Worker（PID $($process.Id)）…"
        if (-not $process.WaitForExit(45000)) {
            Write-Warning "服务 PID $($process.Id) 未在 45 秒内响应停止信号，正在强制结束其进程树。"
            Stop-ManagedProcessTree
        }
    } else {
        Write-Host "无法通过原控制目录发送停止信号，正在结束服务进程树（PID $($process.Id)）…"
        Stop-ManagedProcessTree
    }
    Remove-Item -LiteralPath $ManagedService.StateFile, $ManagedService.ReadyFile, $ManagedService.StopFile -Force -ErrorAction SilentlyContinue
    Write-Host '服务已停止。'
}

function Stop-ManagedServices($ManagedServices) {
    $failures = @()
    foreach ($managedService in $ManagedServices) {
        try {
            Stop-ManagedService $managedService
        } catch {
            $failures += "PID $($managedService.Process.Id)：$($_.Exception.Message)"
        }
    }
    if ($failures.Count -gt 0) {
        throw "以下托管服务未能停止：$($failures -join '；')"
    }
}

function Initialize-Python {
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        Invoke-Checked 'py.exe' @('-3.11', '-m', 'venv', '.venv311') '创建 Python 环境失败'
    }
    $pythonSitePackages = Join-Path (Split-Path -Parent (Split-Path -Parent $python)) 'Lib\site-packages'
    if (-not (Test-Path -LiteralPath $pythonSitePackages -PathType Container)) {
        throw "找不到虚拟环境的 site-packages 目录：$pythonSitePackages"
    }
    $projectRootPath = [IO.Path]::GetFullPath($PSScriptRoot).TrimEnd([IO.Path]::DirectorySeparatorChar)
    $previousProjectPath = [IO.Path]::GetFullPath($previousProject).TrimEnd([IO.Path]::DirectorySeparatorChar)
    $previousProjectPrefix = $previousProjectPath + [IO.Path]::DirectorySeparatorChar
    $previousProjectCanBeCleaned = $previousProjectPath -ne $projectRootPath -and
        -not $projectRootPath.StartsWith($previousProjectPrefix, [StringComparison]::OrdinalIgnoreCase)
    $pythonProbe = @'
import json
import base64
import sys
import sysconfig
from importlib import metadata
from importlib.util import find_spec
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

site_packages = sysconfig.get_path('purelib')
distributions = list(metadata.distributions(path=[site_packages]))
stale_cli = any(
    item.metadata.get('Name', '').lower() == 'wechat-cli'
    for item in distributions
)
if stale_cli:
    print('legacy-cli-installed')

required_packages = (
    'alembic',
    'fastapi',
    'psycopg',
    'uvicorn',
    'wechat_cli',
    'wechat_mobile_office_archive',
)
project_root = Path(sys.argv[2]).resolve()
package_specs = {name: find_spec(name) for name in required_packages}
packages_available = all(package_specs.values())
for name in ('wechat_cli', 'wechat_mobile_office_archive'):
    spec = package_specs[name]
    if spec is None or spec.origin is None:
        continue
    origin = Path(spec.origin).resolve()
    if not origin.is_relative_to(project_root):
        source_root = origin.parent.parent
        encoded_root = base64.b64encode(str(source_root).encode('utf-8')).decode('ascii')
        print(f'stale-source-b64={encoded_root}')

archive_distribution = next(
    (
        item
        for item in distributions
        if item.metadata.get('Name', '').lower()
        == 'wechat-mobile-office-archive'
    ),
    None,
)
direct_url = (
    archive_distribution.read_text('direct_url.json')
    if archive_distribution
    else None
)
source = (
    Path(url2pathname(urlsplit(json.loads(direct_url)['url']).path)).resolve()
    if direct_url
    else None
)
scripts_dir = Path(sysconfig.get_path('scripts'))
launchers_exist = all(
    (scripts_dir / name).is_file()
    for name in (
        'wechat-cli.exe',
        'wechat-mobile-office-archive.exe',
        'mobile-office-cli.exe',
    )
)
sys.exit(
    not (
        packages_available
        and not stale_cli
        and source == project_root
        and all(
            package_specs[name] is not None
            and package_specs[name].origin is not None
            and Path(package_specs[name].origin).resolve().is_relative_to(project_root)
            for name in ('wechat_cli', 'wechat_mobile_office_archive')
        )
        and launchers_exist
    )
)
'@
    $repairBrokenSitePaths = @'
import locale
import os
import sys
from pathlib import Path

site_packages = Path(sys.argv[2]).resolve()
legacy_roots = {Path(value).resolve() for value in sys.argv[3:]}
legacy_roots = {
    root
    for root in legacy_roots
    if root != site_packages and root not in site_packages.parents
}
encodings = {'utf-8', 'utf-8-sig', locale.getpreferredencoding(False)}
if os.name == 'nt':
    encodings.add('mbcs')
removed_path_entries = 0
removed_egg_links = 0

def points_to_legacy_root(raw_line):
    for encoding in encodings:
        try:
            value = raw_line.decode(encoding, errors='surrogateescape').strip()
        except LookupError:
            continue
        if not value or value.startswith('#') or value.startswith(('import ', 'import\t')):
            continue
        try:
            path = Path(value.strip('"'))
            if not path.is_absolute():
                path = site_packages / path
            path = path.resolve()
        except (OSError, ValueError):
            continue
        if any(path == root or root in path.parents for root in legacy_roots):
            return True
    return False

for path_file in site_packages.glob('*.pth'):
    if path_file.name.lower() == 'distutils-precedence.pth':
        continue
    try:
        lines = path_file.read_bytes().splitlines(keepends=True)
    except OSError:
        continue
    kept = [line for line in lines if not points_to_legacy_root(line)]
    if kept != lines:
        removed_path_entries += len(lines) - len(kept)
        if kept:
            path_file.write_bytes(b''.join(kept))
        else:
            path_file.unlink()

for egg_link in site_packages.glob('*.egg-link'):
    try:
        target = next((line for line in egg_link.read_bytes().splitlines() if line.strip()), b'')
    except OSError:
        continue
    if target and points_to_legacy_root(target):
        egg_link.unlink()
        removed_egg_links += 1
if removed_path_entries:
    print(f'removed-path-entries={removed_path_entries}')
if removed_egg_links:
    print(f'removed-egg-links={removed_egg_links}')
'@
    $probeResult = Invoke-PythonScript $pythonProbe @($PSScriptRoot)
    $probeOutput = @($probeResult.Output)
    $probeExitCode = $probeResult.ExitCode
    if ($probeExitCode -ne 0) {
        if ($previousProjectCanBeCleaned) {
            $repairResult = Invoke-PythonScript $repairBrokenSitePaths @($pythonSitePackages, $previousProject) -NoSite
            if ($repairResult.ExitCode -eq 0) {
                if ($repairResult.Output.Count -gt 0) {
                    Write-Host "修复 Python 启动路径：$($repairResult.Output -join '，')"
                }
                $probeResult = Invoke-PythonScript $pythonProbe @($PSScriptRoot)
                $probeOutput = @($probeResult.Output)
                $probeExitCode = $probeResult.ExitCode
            } else {
                Write-Warning "清理旧 Python 启动路径失败（退出码 $($repairResult.ExitCode)），将继续验证环境。"
            }
        }
    }
    if ($probeExitCode -ne 0) {
        if ($probeOutput -contains 'legacy-cli-installed') {
            Invoke-Checked $python @('-m', 'pip', 'uninstall', '-y', 'wechat-cli') '卸载旧版 wechat-cli 安装失败'
        }
        $staleSources = @(
            $probeOutput |
                Where-Object { $_ -like 'stale-source-b64=*' } |
                ForEach-Object {
                    $encodedRoot = $_.Substring('stale-source-b64='.Length)
                    try {
                        $decodedRoot = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($encodedRoot))
                        if (-not [string]::IsNullOrWhiteSpace($decodedRoot)) { $decodedRoot }
                    } catch {
                        $shownMarker = if ($encodedRoot.Length -gt 48) { $encodedRoot.Substring(0, 48) + '…' } else { $encodedRoot }
                        Write-Warning "忽略无法解析的 Python 旧路径标记 '$shownMarker'：$($_.Exception.Message)"
                    }
                }
        )
        if ($staleSources.Count -gt 0) {
            $cleanupLegacyPaths = @'
import re
import locale
import os
import sys
from pathlib import Path

site_packages = Path(sys.argv[2]).resolve()
stale_roots = set()
for value in sys.argv[3:]:
    root = Path(value).resolve()
    if root == site_packages or root in site_packages.parents:
        continue
    stale_roots.add(root)

locale_encoding = locale.getpreferredencoding(False)
encodings = {'utf-8', 'utf-8-sig', locale_encoding}
if os.name == 'nt':
    encodings.add('mbcs')
removed_path_entries = 0
removed_egg_links = 0
removed_editable_files = 0

def is_stale_path(value):
    if isinstance(value, bytes):
        candidates = set()
        for encoding in encodings:
            try:
                candidates.add(value.decode(encoding, errors='surrogateescape'))
            except LookupError:
                continue
    else:
        candidates = {value}
    for candidate in candidates:
        candidate = candidate.strip()
        if not candidate or candidate.startswith('#') or candidate.startswith(('import ', 'import\t')):
            continue
        try:
            path = Path(candidate.strip('"'))
            if not path.is_absolute():
                path = site_packages / path
            path = path.resolve()
        except (OSError, ValueError):
            continue
        if any(path == root or root in path.parents for root in stale_roots):
            return True
    return False

for path_file in site_packages.glob('*.pth'):
    if path_file.name.lower() == 'distutils-precedence.pth':
        continue
    try:
        lines = path_file.read_bytes().splitlines(keepends=True)
    except OSError:
        continue
    kept = [
        line
        for line in lines
        if not is_stale_path(line)
    ]
    if kept != lines:
        removed_path_entries += len(lines) - len(kept)
        if kept:
            path_file.write_bytes(b''.join(kept))
        else:
            path_file.unlink()

for egg_link in site_packages.glob('*.egg-link'):
    try:
        target = next((line for line in egg_link.read_bytes().splitlines() if line.strip()), b'')
    except OSError:
        continue
    if target and is_stale_path(target):
        egg_link.unlink()
        removed_egg_links += 1

def contains_stale_root(path):
    try:
        raw = path.read_bytes()
    except OSError:
        return False
    text = ''
    for encoding in encodings:
        try:
            text += raw.decode(encoding, errors='surrogateescape').casefold()
        except LookupError:
            continue
    for root in stale_roots:
        root_text = str(root).rstrip('\\/')
        forward_root = root_text.replace('\\', '/')
        escaped_root = repr(root_text)[1:-1]
        escaped_forward_root = repr(forward_root)[1:-1]
        variants = (
            root_text + '\\',
            root_text + '/',
            root_text + "'",
            root_text + '"',
            forward_root + '/',
            forward_root + "'",
            forward_root + '"',
            repr(root_text + '\\')[1:-1],
            repr(root_text + '/')[1:-1],
            escaped_root + "'",
            escaped_root + '"',
            escaped_forward_root + "'",
            escaped_forward_root + '"',
        )
        if any(variant.casefold() in text for variant in variants):
            return True
    return False

for editable_pth in site_packages.glob('__editable__*.pth'):
    try:
        imports = re.findall(r'import\s+([A-Za-z_][A-Za-z0-9_]*)', editable_pth.read_text(encoding='utf-8', errors='replace'))
    except OSError:
        continue
    finder_modules = [site_packages / f'{name}.py' for name in imports]
    if any(finder.is_file() and contains_stale_root(finder) for finder in finder_modules):
        editable_pth.unlink()
        removed_editable_files += 1
        for finder in finder_modules:
            if finder.is_file() and contains_stale_root(finder):
                finder.unlink()
                removed_editable_files += 1
if removed_path_entries:
    print(f'removed-path-entries={removed_path_entries}')
if removed_egg_links:
    print(f'removed-egg-links={removed_egg_links}')
if removed_editable_files:
    print(f'removed-editable-files={removed_editable_files}')
'@
            $cleanupArguments = @($pythonSitePackages) + $staleSources
            $cleanupResult = Invoke-PythonScript $cleanupLegacyPaths $cleanupArguments -NoSite
            if ($cleanupResult.ExitCode -ne 0) {
                throw "清理旧 Python 源码路径失败 ($($cleanupResult.ExitCode))"
            }
            if ($cleanupResult.Output.Count -gt 0) {
                Write-Host "清理旧 Python 源码路径：$($cleanupResult.Output -join '，')"
            }
        }
        Invoke-Checked $python @('-m', 'pip', 'install', '-e', '.[server,test]') '安装 Python 依赖失败'

        $probeResult = Invoke-PythonScript $pythonProbe @($PSScriptRoot)
        $probeOutput = @($probeResult.Output)
        if ($probeResult.ExitCode -ne 0) {
            throw "Python 环境安装后验证失败：$($probeOutput -join ' ')"
        }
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
        @{ pid = $process.Id; started = $process.StartTime.ToUniversalTime().Ticks.ToString(); managed_dir = $runtime } |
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
            Write-Host "$($managedService.Label)后台服务$state（PID $($managedService.Process.Id)）。日志：$($managedService.StderrLog)"
        }
        return
    }
    if ($Stop) {
        if ($managedProcesses.Count -eq 0) {
            Write-Host '未发现由启动脚本管理的后台服务。旧版前台实例请在原窗口按 Ctrl+C 停止。'
            return
        }
        Stop-ManagedServices $managedProcesses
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

    Stop-ManagedServices $managedProcesses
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
