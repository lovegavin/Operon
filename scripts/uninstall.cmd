@echo off
setlocal DisableDelayedExpansion
set "OPERONSI_ROOT="
set "OPERONSI_DATA="
set "OPERONSI_SECRETS="
"%~dp0python\python.exe" -I -B -X utf8 -m operonsi.root_removal %*
set "result=%errorlevel%"
if "%~1"=="" pause
exit /b %result%
