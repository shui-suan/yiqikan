# 一起看 v0.10.0（Test18）预览版 · 中键切换界面、波浪进度条与双窗口改进

> **历史归档 · Test18**　本文保留当时的版本与操作。当前用法请看[文档导航](README.md)和[使用指南](GUIDE.md)。

**[下载 Windows x64 客户端](https://github.com/shui-suan/yiqikan/releases/download/v0.10.0/Yiqikan-v0.10.0-Win64-Online.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.10.0/Yiqikan-v0.10.0-Win64-Online.zip.sha256)** · [与 v0.9.0 比较](https://github.com/shui-suan/yiqikan/compare/v0.9.0...v0.10.0)

**首次使用请先运行 `Setup.cmd`，再打开 `Yiqikan.exe`。** 客户端适用于 Windows 10 / 11 x64，需安装 Microsoft Edge WebView2 Runtime。请将整个联网便携包解压到可写的新目录。首次准备会下载并校验 mpv 和 yt-dlp，完成后可直接启动。升级用户请先看下方的迁移说明。

<details>
<summary>用 PowerShell 下载、校验并解压 v0.10.0</summary>

在空文件夹打开 PowerShell，复制运行下面整段命令。校验成功后，进入新生成的 `Yiqikan-v0.10.0-Win64-Online` 文件夹运行 `Setup.cmd`。

```powershell
& {
    $zip = 'Yiqikan-v0.10.0-Win64-Online.zip'
    $url = "https://github.com/shui-suan/yiqikan/releases/download/v0.10.0/$zip"
    $folder = [IO.Path]::GetFileNameWithoutExtension($zip)
    if ((Test-Path -LiteralPath $zip) -or (Test-Path -LiteralPath $folder)) {
        throw 'Use an empty folder.'
    }
    curl.exe -fL --retry 3 -o $zip $url
    if ($LASTEXITCODE -ne 0) { throw 'Download failed.' }
    $hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256 -ErrorAction Stop).Hash
    if ($hash -ne 'b9941a39260db32e68bce70ca6d92e70f235c7d91f9255b8d5a963dd2642ea13') {
        throw 'SHA-256 mismatch.'
    }
    Expand-Archive -LiteralPath $zip -DestinationPath . -ErrorAction Stop
}
```

如果目标电脑无法联网，在联网电脑上使用同一个 ZIP 完成准备。仅将验证过的 `app/mpv.exe` 和 `app/yt-dlp.exe` 复制到目标电脑新目录的 `app` 下，再运行 `Setup.cmd` 复核。

</details>

## 中键切换界面

在放映窗或面板按下鼠标中键，点一张卡片，或者按卡片上的数字键，就能去片单、房间、插件市场等页面。影片继续播放。再按中键、按 `Esc` 或点空白处可返回。锁定画面时先按 `L` 解锁。

点「自定义」或打开「偏好设置 → 中键切换界面」，选择常用页面并拖动排序。切换前若插件修改尚未保存，可以保存并离开、放弃修改或继续编辑。

![中键切换卡片，片名与播放记录为界面预览示例](images/test18-cards.png)

## 波浪进度条与插件设置

- **荒野血条**　进入「插件市场 → 发现 → 进度条」点「荒野血条」，先点「试跳转」看看效果。安装后，鼠标靠近会带动波浪，悬停标出目标时间。回看同一部影片时，金色下轨显示自己的进度。
- **插件设置**　已安装的插件旁新增「设置」。四款配色集中在「内置主题」卡片里。可同时启用一款主题和一款进度条，切换样式会保留各自参数。随包有 9 款可离线安装的插件。
- **休息提醒**　可快速选择 25、45、60 或 90 分钟，也能自定间隔。只计算实际观看时间，在本机提醒，不会中断房间播放。

![进度条悬停效果，当前 21 秒，指向 35 秒](images/test18-wave.png)

## 双窗口与同看

- 双窗口放映时，静置约 2.5 秒后上下栏自动收起。按 `W` 或点图钉可以固定，再按一次恢复自动收起。画面锁定后移动鼠标只显示解锁按钮。
- 两窗展开和收起有了过渡，挂靠时面板让出空间，收起后回到原位。手动移动过面板则保留新位置。
- 修复小面板标题栏遮住「正在播放」、两个箭头错位、打开插件市场后内容偏移和收放按钮消失的问题。
- 同看时把鼠标停在进度条上，按住或松开 `Shift` 即可查看跳转范围。想只回看自己的进度，请先按住 `Shift` 再拖动。

## 其他下载

| 附件 | 用途 |
| --- | --- |
| [弹幕工坊](https://github.com/shui-suan/yiqikan/releases/download/v0.10.0/Yiqikan-Danmaku-Studio.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.10.0/Yiqikan-Danmaku-Studio.zip.sha256) | 用 Edge 或 Chrome 打开 `弹幕工坊.html`，调整、预览并导出预设。另附「双行弹幕」「客厅大字」两个文件，v0.8.0 也可离线导入。需开启内置 B 站弹幕。 |
| [插件开发包](https://github.com/shui-suan/yiqikan/releases/download/v0.10.0/Yiqikan-Plugin-Kit-API1.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.10.0/Yiqikan-Plugin-Kit-API1.zip.sha256) | 五类插件模板（含波浪进度条）、示例清单、校验和索引生成工具。 |
| [独立服务端](https://github.com/shui-suan/yiqikan/releases/download/v0.10.0/Yiqikan-Server-Test18.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.10.0/Yiqikan-Server-Test18.zip.sha256) | 自建独立服务，需支持 TLS-PSK 的 Python 3.13 或更高版本。一般建房只需客户端。 |

## 从旧版迁移

1. 退出两版客户端，保留原目录作为备份。首次打开新版前，将旧 `data` 中已有的 `queue.json`、`history.json`、`plugins.json`、`window.json`、`plugins/` 和 `market/installed.json` 按原层级复制到新版空白的 `data` 下。不要覆盖新记录或复制旧的 `app` 和 `runtime.json`。个人媒体文件请留在原位置。
2. 只迁移上述文件时，深浅模式、中键卡片顺序等本地界面偏好需重新选择。同看建议客户端和独立服务器配套更新。
3. **退回 v0.9.0 优先使用旧备份。** 如需带回新版插件存档，请先在新版卸载所有波浪进度条插件。退回 v0.8.0 还需卸载全部主题和其他进度条。仅停用仍会保留新版存档格式，旧客户端会暂停市场插件。卸载会清除对应设置。
4. 给朋友分享原始 ZIP 或下载链接。运行后的 `data` 含私人片单、观看记录等个人信息，请勿转发。

中键使用程序模拟输入验收。实体鼠标、跨显示器混合缩放和长时间公网同看仍需更多实测。

[使用指南](https://github.com/shui-suan/yiqikan/blob/v0.10.0/docs/GUIDE.md) · [插件管理](https://github.com/shui-suan/yiqikan/blob/v0.10.0/market/README.md) · [开发指南](https://github.com/shui-suan/yiqikan/blob/v0.10.0/docs/MARKET.md) · [问题反馈](https://github.com/shui-suan/yiqikan/issues/new/choose)
