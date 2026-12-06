$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv311")) {
    py -3.11 -m venv .venv311
    .\.venv311\Scripts\python.exe -m pip install --upgrade pip
    .\.venv311\Scripts\python.exe -m pip install -e ".[server,test]"
}

if (-not (Test-Path "web\node_modules")) {
    npm.cmd --prefix web install --no-audit --no-fund
}

npm.cmd --prefix web run build

.\.venv311\Scripts\python.exe -m wechat_archive db upgrade
.\.venv311\Scripts\python.exe -m wechat_archive
