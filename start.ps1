param(
    [switch]$PrepareOnly
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv311")) {
    py -3.11 -m venv .venv311
    & .\.venv311\Scripts\python.exe -m pip install --upgrade pip
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & .\.venv311\Scripts\python.exe -m pip install -e ".[server,test]"
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

if (-not (Test-Path "web\node_modules")) {
    & npm.cmd --prefix web install --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

& npm.cmd --prefix web run build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

& .\.venv311\Scripts\python.exe -m wechat_archive db upgrade
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

if (-not $PrepareOnly) {
    & .\.venv311\Scripts\python.exe -m wechat_archive
    exit $LASTEXITCODE
}
