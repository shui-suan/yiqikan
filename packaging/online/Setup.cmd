@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist "app\python\python.exe" goto missing
if not exist "setup_media.py" goto missing
if "%~1"=="" goto choose
"app\python\python.exe" -I -B -X utf8 "setup_media.py" %*
goto result
:choose
"app\python\python.exe" -I -B -X utf8 "setup_media.py" --choose
:result
set "result=%errorlevel%"
goto done
:missing
echo Missing setup files. Please extract the entire ZIP before running Setup.cmd.
set "result=1"
:done
popd
if /i not "%~1"=="--no-pause" pause
exit /b %result%
