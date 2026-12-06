@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" -PrepareOnly
if errorlevel 1 exit /b %ERRORLEVEL%

"%~dp0.venv311\Scripts\python.exe" -m wechat_archive
exit /b %ERRORLEVEL%
