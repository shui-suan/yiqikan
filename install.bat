@echo off
chcp 65001 >nul
setlocal EnableExtensions DisableDelayedExpansion
title yiqikan 一起看 - 安装
set "SRC=%~dp0"
for %%i in ("%~dp0..") do set "MPV=%%~fi"
echo ==========================================
echo   yiqikan 一起看 独立 mpv 插件安装
echo   若使用桌面联网包，请改用该包根目录的 Setup.cmd。
echo ==========================================
echo.
if not exist "%MPV%\mpv.exe" (
  echo [错误] 在 "%MPV%" 里没找到 mpv.exe
  echo        请将包含 install.bat 的项目文件夹放到 mpv.exe 所在的目录下。
  echo.
  pause
  exit /b 1
)

echo [1/5] 复制插件到 portable_config\scripts\yiqikan ...
if not exist "%MPV%\portable_config\scripts" mkdir "%MPV%\portable_config\scripts"
if not exist "%MPV%\portable_config\script-opts" mkdir "%MPV%\portable_config\script-opts"
if not exist "%MPV%\portable_config\scripts\" goto config_error
if not exist "%MPV%\portable_config\script-opts\" goto config_error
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
  if errorlevel 1 goto config_error
  echo       已创建 portable_config\script-opts\yiqikan.conf
)

echo [3/5] 旧弹幕脚本 ...
if exist "%MPV%\portable_config\scripts\bilibili_danmaku.lua" (
  echo       发现旧的 bilibili_danmaku.lua。插件自带弹幕（支持分P），两个都开会出现两层弹幕。
  choice /C YN /M "      把旧脚本改名停用吗"
  if errorlevel 2 (
    echo       保留旧脚本
  ) else if errorlevel 1 (
    ren "%MPV%\portable_config\scripts\bilibili_danmaku.lua" bilibili_danmaku.lua.bak
    if errorlevel 1 (
      echo       改名失败，请检查是否已有同名备份。旧脚本可能仍会启动。
    ) else (
      echo       已改名为 bilibili_danmaku.lua.bak，想恢复就改回原名
    )
  )
) else (
  echo       没有需要处理的旧脚本
)

echo [4/5] 检查 Python 和在线播放组件 ...
if not exist "%MPV%\yt-dlp.exe" echo       mpv 目录没有 yt-dlp.exe。播放网页链接需要 mpv 能找到它。
if not exist "%MPV%\deno.exe" echo       如需看 YouTube，请确认 yt-dlp 能找到 deno.exe。
where python >nul 2>nul
if errorlevel 1 goto no_python
python -I -B -c "import sys;sys.exit(sys.version_info[:2] < (3,8))" >nul 2>nul
if errorlevel 1 goto no_python
python --version

echo [5/5] 浏览器扩展（可选）...
echo       登记会将当前用户的 Chrome 和 Edge 本机桥指向这份 mpv，替换先前的登记。
echo       在浏览器中加载 extension 文件夹仍需你手动确认。只看本机视频可跳过。
choice /C YN /M "      现在登记吗"
if errorlevel 2 goto done
if not errorlevel 1 goto done
python -I -B -X utf8 "%MPV%\portable_config\scripts\yiqikan\register_host.py"
if errorlevel 1 (
  echo [错误] 插件已复制，浏览器登记未完成。请参考 extension\README.md 重试。
  pause
  exit /b 1
)

:done
echo.
echo ==========================================
echo   安装完成
echo   插件："%MPV%\portable_config\scripts\yiqikan"
echo   配置："%MPV%\portable_config\script-opts\yiqikan.conf"
echo   打开 mpv，按回车粘贴网址就能播放，输入 /help 查看命令
echo ==========================================
echo.
choice /C YN /M "现在打开 mpv 试试吗"
if errorlevel 2 exit /b 0
if not errorlevel 1 exit /b 0
rem when run as administrator, start mpv through Explorer so it is not elevated
net session >nul 2>&1
if errorlevel 1 (start "" "%MPV%\mpv.exe") else (explorer.exe "%MPV%\mpv.exe")
exit /b 0

:no_python
echo [提示] 脚本已复制。未检测到可用的 Python 3.8 以上版本，本次跳过浏览器登记。
echo        请安装 Python 并加入 PATH，或在 yiqikan.conf 中设置 python 后再打开 mpv。
pause
exit /b 1

:config_error
echo [错误] 配置目录不可写或缺少配置模板。请检查目录权限与下载内容。
pause
exit /b 1
