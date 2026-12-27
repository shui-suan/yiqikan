@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
"%~dp0..\app\python\python.exe" -I -B -X utf8 "%~dp0backup_profile.py" backup
set "result=%errorlevel%"
pause
exit /b %result%
