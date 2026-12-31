@echo off
setlocal
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install-workbench.ps1" %*
set "INSTALL_STATUS=%ERRORLEVEL%"
if "%~1"=="" pause
exit /b %INSTALL_STATUS%
