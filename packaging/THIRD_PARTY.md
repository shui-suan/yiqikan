# 一起看 Test18 第三方组件清单

下表列出 Windows x64 桌面构建的实际输入。六个外部输入的 SHA-256 记录在 [runtime.sha256](runtime.sha256)。构建完成后，Python 已解压，输入压缩包的校验值不适用于单个 Python 文件。独立房间服务端只含 Python 项目源码，不附解释器。

| 组件 | 本次版本和用途 | 分发材料 |
|---|---|---|
| [mpv](https://github.com/mpv-player/mpv/tree/afd386480c) | v0.42.0-269-gafd386480，播放与生成无声测试片。采用 [shinchiro 的 20261210 x86_64 构建](https://github.com/shinchiro/mpv-winbuild-cmake/releases/tag/20261210)，见[构建记录](https://github.com/shinchiro/mpv-winbuild-cmake/actions/runs/48435676886) | mpv-Copyright.txt、GPLv2.txt、LGPLv2.1.txt。具体许可取决于构建选项，见 [mpv 版权说明](https://github.com/mpv-player/mpv/blob/afd386480c/Copyright)。 |
| [FFmpeg](https://github.com/FFmpeg/FFmpeg/tree/a08586ab6)、[libplacebo](https://code.videolan.org/renderer/libplacebo) | mpv 自报 FFmpeg N-129782-ga08586ab6、libplacebo v7.414.0（v7.387.0-254-gbd81996-dirty）。此 mpv 支持 libx264 编码。 | 这些标识用于定位构建来源，未列出 mpv 的全部编译依赖。 |
| [yt-dlp](https://github.com/yt-dlp/yt-dlp/releases/tag/2026.10.21) | 2026.10.21，Windows x64 独立程序，解析网站视频 | yt-dlp-COPYING.txt、yt-dlp-notices.txt、GPLv3.txt。项目源码使用 Unlicense，[上游发布说明](https://github.com/yt-dlp/yt-dlp#licensing)列出的 PyInstaller 合并程序使用 GPLv3+。 |
| [CPython Windows 嵌入版](https://www.python.org/ftp/python/3.15.1/python-3.15.1-embed-amd64.zip) | 3.15.1，运行本机桥和插件 | 许可及附带组件说明见 app/python/LICENSE.txt，另见 [Python 许可](https://docs.python.org/3/license.html)。 |
| [Microsoft.Web.WebView2](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.4402.50) | SDK 1.0.4402.50，Core、WinForms 和 x64 Loader 三个 DLL | WebView2-LICENSE.txt、WebView2-NOTICE.txt。电脑需另有 [WebView2 Runtime](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)。 |

源码目录中的许可材料位于 `packaging/notices/`，便携包中位于 `licenses/`。测试片由 FFmpeg 的 testsrc 生成。SDK、工具及其依赖的许可各自保留，项目自有代码的许可另见仓库根目录。

## 可选组件 Deno

部分 YouTube 视频需要 yt-dlp 调用 [Deno 2.9.10](https://github.com/denoland/deno/releases/tag/v2.9.10) 运行 JavaScript。桌面包只附上游 [MIT 许可](https://github.com/denoland/deno/blob/v2.9.10/LICENSE.md)及版权声明（`deno-LICENSE.txt`），不附带 Deno 程序。首次启动和 `Setup.cmd` 均不会下载 Deno。

如需离线安装，从官方发布页下载 [Windows x64 压缩包](https://github.com/denoland/deno/releases/download/v2.9.10/deno-x86_64-pc-windows-msvc.zip)，将 ZIP 复制到目标电脑的空目录。在该目录打开 PowerShell，执行下面的命令。两项 SHA-256 分别取自官方的 [ZIP 校验文件](https://github.com/denoland/deno/releases/download/v2.9.10/deno-x86_64-pc-windows-msvc.zip.sha256sum)和 [deno.exe 校验文件](https://github.com/denoland/deno/releases/download/v2.9.10/deno-x86_64-pc-windows-msvc.sha256sum)。

~~~powershell
& {
    $ErrorActionPreference = 'Stop'
    $zip = '.\deno-x86_64-pc-windows-msvc.zip'
    $zipHash = 'a450f28de01bcad49005eb4a1963883e871c19a0a1f642292882e5d079f3482d'
    $exeHash = '428008ea031e5de664a50d321e1f628bde45d6d40d333e861868b1af412340b2'
    if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $zipHash) { throw 'ZIP 校验失败' }
    Expand-Archive $zip -DestinationPath .\deno
    if ((Get-FileHash .\deno\deno.exe -Algorithm SHA256).Hash -ne $exeHash) { throw 'deno.exe 校验失败' }
    '两项校验通过'
}
~~~

任一摘要不符时请停止安装，勿运行或覆盖原文件。两项都通过后，退出一起看，将 `deno\deno.exe` 复制到便携目录的 `app\deno.exe`。重新启动一起看，使用 mpv 和 yt-dlp 打开链接。

## 维护者发布检查

本表记录了已核对的版本和文本。公开分发二进制前，应核对所用构建的全部依赖、补丁、编译脚本和对应源码提供方式。特别是 libplacebo 的版本包含 dirty 标记，当前信息不足以确定其修改内容。应向实际构建来源取得记录，或选用能够提供完整材料的构建。不要将单个上游提交链接视为整个二进制的对应源码。

分发时请按实际版本复核 [GPLv2 第 3 条](https://choosealicense.com/licenses/gpl-2.0/) 和 [GPLv3 第 6 条](https://choosealicense.com/licenses/gpl-3.0/) 等适用条款。上面的项目链接用于查找来源，不代表已完成对全部分发条件的核验。
