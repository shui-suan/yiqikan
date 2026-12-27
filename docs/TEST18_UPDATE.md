# 一起看 v0.10.1（Test18）预览版 · 有新版时才显示更新按钮

> **历史归档 · Test18**　本文保留当时的版本与操作。当前用法请看[文档导航](README.md)和[使用指南](GUIDE.md)。

**[下载 Windows x64 客户端](https://github.com/shui-suan/yiqikan/releases/download/v0.10.1/Yiqikan-v0.10.1-Win64-Online.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.10.1/Yiqikan-v0.10.1-Win64-Online.zip.sha256)** · [与 v0.10.0 比较](https://github.com/shui-suan/yiqikan/compare/v0.10.0...v0.10.1)

**首次使用请先运行 `Setup.cmd`，再打开 `Yiqikan.exe`。** 客户端适用于 Windows 10 / 11 x64，需安装 Microsoft Edge WebView2 Runtime。请将整个联网便携包解压到可写的新目录。首次准备会下载并校验 mpv 和 yt-dlp，完成后可直接启动。升级用户请先看下方的迁移说明。

<details>
<summary>用 PowerShell 下载、校验并解压 v0.10.1</summary>

在空文件夹打开 PowerShell，复制运行下面整段命令。校验成功后，进入新生成的 `Yiqikan-v0.10.1-Win64-Online` 文件夹运行 `Setup.cmd`。

```powershell
& {
    $zip = 'Yiqikan-v0.10.1-Win64-Online.zip'
    $url = "https://github.com/shui-suan/yiqikan/releases/download/v0.10.1/$zip"
    $folder = [IO.Path]::GetFileNameWithoutExtension($zip)
    if ((Test-Path -LiteralPath $zip) -or (Test-Path -LiteralPath $folder)) {
        throw 'Use an empty folder.'
    }
    curl.exe -fL --retry 3 -o $zip $url
    if ($LASTEXITCODE -ne 0) { throw 'Download failed.' }
    $hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256 -ErrorAction Stop).Hash
    if ($hash -ne 'dc400779ece9cc58192003039f55804fc160d646c73089651bae9c0b0316ce3a') {
        throw 'SHA-256 mismatch.'
    }
    Expand-Archive -LiteralPath $zip -DestinationPath . -ErrorAction Stop
}
```

如果目标电脑无法联网，在联网电脑上使用同一个 ZIP 完成准备。仅将验证过的 `app/mpv.exe` 和 `app/yt-dlp.exe` 复制到目标电脑新目录的 `app` 下，再运行 `Setup.cmd` 复核。

</details>

## 什么时候能看到更新按钮

**从 v0.10.0 或更早的公开版升级，请先手动下载本版。** 安装 v0.10.1 后，只有出现版本更高、带 Windows 客户端压缩包的公开发布时，小面板右下角才会出现「更新」。面板较窄时只显示下载图标，悬停可查看目标版本。

点击按钮会在默认浏览器里打开对应的 GitHub 发布页。播放器不会自动下载或覆盖程序，影片可继续播放。

<details>
<summary>查看按钮位置（有新版时的界面示例）</summary>

![小面板底部插件按钮旁的橙色更新按钮](images/test18-update.png)

</details>

- **检查时间**　启动约 12 秒后，程序从 GitHub 获取最近 10 条公开发布记录，包括预览版。持续运行期间每 6 小时检查一次。网络请求失败时按钮隐藏，约 30 分钟后重试。
- **偏好与隐私**　在「偏好设置 → 自动检查更新」可查看本机版本或关闭检查。检查默认开启，GitHub 可见请求 IP 和程序标识。版本比较在本机完成，请求不含本机版本、片单、文件路径、昵称或房间信息。
- **插件更新**　插件市场仍由你手动刷新。中键卡片、波浪进度条和双窗口用法见 [v0.10.0 说明](https://github.com/shui-suan/yiqikan/releases/tag/v0.10.0)。

## 其他下载

| 附件 | 用途 |
| --- | --- |
| [弹幕工坊](https://github.com/shui-suan/yiqikan/releases/download/v0.10.1/Yiqikan-Danmaku-Studio.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.10.1/Yiqikan-Danmaku-Studio.zip.sha256) | 用 Edge 或 Chrome 打开 `弹幕工坊.html`，调整、预览并导出预设。另附「双行弹幕」「客厅大字」两个文件，v0.8.0 也可离线导入。需开启内置 B 站弹幕。 |
| [插件开发包](https://github.com/shui-suan/yiqikan/releases/download/v0.10.1/Yiqikan-Plugin-Kit-API1.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.10.1/Yiqikan-Plugin-Kit-API1.zip.sha256) | 五类插件模板（含波浪进度条）、示例清单、校验和索引生成工具。 |
| [独立服务端](https://github.com/shui-suan/yiqikan/releases/download/v0.10.1/Yiqikan-Server-Test18.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.10.1/Yiqikan-Server-Test18.zip.sha256) | 自建独立服务，需支持 TLS-PSK 的 Python 3.13 或更高版本。一般建房只需客户端。 |

## 从旧版迁移

1. 退出两版客户端，保留原目录作为备份。首次打开新版前，将旧 `data` 中已有的 `queue.json`、`history.json`、`plugins.json`、`window.json`、`plugins/` 和 `market/installed.json` 按原层级复制到新版空白的 `data` 下。不要覆盖新记录或复制旧的 `app` 和 `runtime.json`。个人媒体文件请留在原位置。
2. 只迁移上述文件时，深浅模式、中键卡片顺序等本地界面偏好需重新选择。同看建议客户端和独立服务器配套更新。
3. **退回 v0.9.0 优先使用旧备份。** 如需带回新版插件存档，请先在新版卸载所有波浪进度条插件。退回 v0.8.0 还需卸载全部主题和其他进度条。仅停用仍会保留新版存档格式，旧客户端会暂停市场插件。卸载会清除对应设置。
4. 给朋友分享原始 ZIP 或下载链接。运行后的 `data` 含私人片单、观看记录等个人信息，请勿转发。

中键使用程序模拟输入验收。实体鼠标、跨显示器混合缩放和长时间公网同看仍需更多实测。

[使用指南](https://github.com/shui-suan/yiqikan/blob/v0.10.1/docs/GUIDE.md) · [插件管理](https://github.com/shui-suan/yiqikan/blob/v0.10.1/market/README.md) · [开发指南](https://github.com/shui-suan/yiqikan/blob/v0.10.1/docs/MARKET.md) · [问题反馈](https://github.com/shui-suan/yiqikan/issues/new/choose)
