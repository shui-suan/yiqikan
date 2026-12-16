@echo off
chcp 65001 >nul
setlocal
title yiqikan 一起看 - 安装
set "SRC=%~dp0"
for %%i in ("%~dp0..") do set "MPV=%%~fi"
echo ==========================================
echo   yiqikan 一起看 插件安装
echo ==========================================
echo.
if not exist "%MPV%\mpv.exe" (
  echo [错误] 在 %MPV% 里没找到 mpv.exe
  echo        请将包含 install.bat 的项目文件夹放到 mpv.exe 所在的目录下。
  echo.
  pause
  exit /b 1
)

echo [1/5] 复制插件到 portable_config\scripts\yiqikan ...
if not exist "%MPV%\portable_config\scripts" mkdir "%MPV%\portable_config\scripts"
if not exist "%MPV%\portable_config\script-opts" mkdir "%MPV%\portable_config\script-opts"
xcopy /E /I /Y /Q "%SRC%scripts\yiqikan" "%MPV%\portable_config\scripts\yiqikan" >nul
if errorlevel 1 (
  echo [错误] 复制失败。请关掉 mpv 再运行一次。
  pause
  exit /b 1
)
rem modules that moved into yqk\plugins; xcopy does not delete them
del /Q "%MPV%\portable_config\scripts\yiqikan\yqk\core.py" "%MPV%\portable_config\scripts\yiqikan\yqk\core_panel.py" 2>nul
echo       完成

echo [2/5] 配置文件 ...
if exist "%MPV%\portable_config\script-opts\yiqikan.conf" (
  echo       已有 yiqikan.conf，保留你的设置不动
) else (
  copy /Y "%SRC%script-opts\yiqikan.conf" "%MPV%\portable_config\script-opts\yiqikan.conf" >nul
  echo       已创建 portable_config\script-opts\yiqikan.conf
)

echo [3/5] 旧弹幕脚本 ...
if exist "%MPV%\portable_config\scripts\bilibili_danmaku.lua" (
  echo       发现旧的 bilibili_danmaku.lua。插件自带弹幕（支持分P），两个都开会出现两层弹幕。
  choice /C YN /M "      把旧脚本改名停用吗"
  if not errorlevel 2 (
    ren "%MPV%\portable_config\scripts\bilibili_danmaku.lua" bilibili_danmaku.lua.bak
    echo       已改名为 bilibili_danmaku.lua.bak，想恢复就改回原名
  ) else (
    echo       保留旧脚本
  )
) else (
  echo       没有需要处理的旧脚本
)

echo [4/5] 检查 Python ...
where python >nul 2>nul
if errorlevel 1 (
  echo       [警告] 没找到 python。请到 python.org 安装 Python 3.8 以上，安装时勾选 Add Python to PATH
) else (
  for /f "delims=" %%v in ('python --version 2^>^&1') do echo       %%v
)

echo [5/5] 浏览器扩展（可选）...
echo       要在 Chrome / Edge 里右键点播，需要登记一次本机组件（只写当前用户，不需要管理员）。
where python >nul 2>nul
if errorlevel 1 (
  echo       没有 Python，先跳过。装好后再运行一次 install.bat
  goto done
)
choice /C YN /M "      现在登记吗"
if not errorlevel 2 python "%MPV%\portable_config\scripts\yiqikan\register_host.py"

:done
echo.
echo ==========================================
echo   安装完成
echo   插件：%MPV%\portable_config\scripts\yiqikan
echo   配置：%MPV%\portable_config\script-opts\yiqikan.conf
echo   打开 mpv，按回车粘贴网址就能播放，输入 /help 查看命令
echo ==========================================
echo.
choice /C YN /M "现在打开 mpv 试试吗"
if errorlevel 2 goto :eof
rem when run as administrator, start mpv through Explorer so it is not elevated
net session >nul 2>&1
if errorlevel 1 (start "" "%MPV%\mpv.exe") else (explorer.exe "%MPV%\mpv.exe")
