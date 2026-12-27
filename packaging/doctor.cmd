@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
if not exist "%~dp0..\app\python\python.exe" goto missing
if not exist "%~dp0doctor.py" goto missing
"%~dp0..\app\python\python.exe" -I -B -X utf8 "%~dp0doctor.py" interactive
set "result=%errorlevel%"
if not "%result%"=="0" pause
exit /b %result%
:missing
echo Yiqikan diagnostics unavailable. Please extract the complete package again.
pause
exit /b 1
