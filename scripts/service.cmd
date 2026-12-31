@echo off
setlocal DisableDelayedExpansion
set "OPERONSI_ROOT=%~dp0workspace"
set "OPERONSI_DATA="
set "OPERONSI_SECRETS="
"%~dp0python\python.exe" -I -B -X utf8 -m operonsi.host_service %*
exit /b %errorlevel%
