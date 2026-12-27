# 一起看 v0.11.0（Test18）预览版 · B 站分 P、进度条预览与房间同步

> **历史归档 · Test18**　本文保留当时的版本与操作。当前用法请看[文档导航](README.md)和[使用指南](GUIDE.md)。

**[下载 Windows x64 客户端](https://github.com/shui-suan/yiqikan/releases/download/v0.11.0/Yiqikan-v0.11.0-Win64-Online.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.11.0/Yiqikan-v0.11.0-Win64-Online.zip.sha256)** · [与 v0.10.1 比较](https://github.com/shui-suan/yiqikan/compare/v0.10.1...v0.11.0)

**首次使用请先运行 `Setup.cmd`，再打开 `Yiqikan.exe`。** 客户端适用于 Windows 10 / 11 x64，需安装 Microsoft Edge WebView2 Runtime。请将整个联网便携包解压到可写的新目录。首次准备会下载并校验 mpv 和 yt-dlp，完成后可直接启动。升级用户请先看下方的迁移说明。

<details>
<summary>用 PowerShell 下载、校验并解压 v0.11.0</summary>

在空文件夹打开 PowerShell，复制运行下面整段命令。校验成功后，进入新生成的 `Yiqikan-v0.11.0-Win64-Online` 文件夹运行 `Setup.cmd`。

```powershell
& {
    $zip = 'Yiqikan-v0.11.0-Win64-Online.zip'
    $url = "https://github.com/shui-suan/yiqikan/releases/download/v0.11.0/$zip"
    $folder = [IO.Path]::GetFileNameWithoutExtension($zip)
    if ((Test-Path -LiteralPath $zip) -or (Test-Path -LiteralPath $folder)) {
        throw 'Use an empty folder.'
    }
    curl.exe -fL --retry 3 -o $zip $url
    if ($LASTEXITCODE -ne 0) { throw 'Download failed.' }
    $hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256 -ErrorAction Stop).Hash
    if ($hash -ne '820810b3df7fb64038cdb7e75ed37cd2077ba917e6566e60b7add814f1a2baa7') {
        throw 'SHA-256 mismatch.'
    }
    Expand-Archive -LiteralPath $zip -DestinationPath . -ErrorAction Stop
}
```

如果目标电脑无法联网，在联网电脑上使用同一个 ZIP 完成准备。仅将验证过的 `app/mpv.exe` 和 `app/yt-dlp.exe` 复制到目标电脑新目录的 `app` 下，再运行 `Setup.cmd` 复核。

</details>

## 拖入 B 站分 P

把分集标题拖到「我的片单」或「房间片单」。如果浏览器同时交付了预览短片、视频主页和同一视频的 P3 链接，片单会保存 P3。明确拖入 P2 时，其他分集或推荐视频的链接不会覆盖它。不同分 P 分别保存观看记录。

- 只有封面或临时预览地址时，播放器会提示重新拖动标题，不把它加入片单。
- 只有视频主页时，默认打开第 1 P。也可以点击「链接」，粘贴 BV 或 av 视频网址，手动填入目标分 P 编号。请按原站分集编号填写。
- 在房间里粘贴链接后，点「加入房间片单」即可分享，不会自动开播。按回车只在本机播放。

## 播放与同看

- 指向进度条稍停就能预览目标画面。拖动时松手才跳转，在房间内会标明「仅自己」或「全房间」。预览帧只保存在本机内存中，切片时清除。
- 在线预览会额外读取视频数据。主播放进入缓冲时优先让影片加载。无法取帧时保留时间提示。
- 改善缓存不足时的跳转、暂停和恢复同步。画面恢复后会及时通知房间，避免其他成员仍看到“缓冲中”。服务端按报告的采样时刻计算延迟，忽略过时的播放位置。建议同看成员和独立服务器一起升级。
- 中键切换界面可选爆炸、斩击、碎屏、黑洞、扫描、翻牌或随机切换。卡片停稳后文字保持清晰，去掉了整屏闪光。

## 什么时候能看到更新按钮

从 v0.10.1 开始，小面板右下角会在检查到可下载的新版时显示「更新」。点击后在默认浏览器里查看 GitHub 发布页。v0.10.0 和更早的版本需要手动下载。自动检查可在偏好设置关闭，只读取公开发布信息，不上传片单、观看记录或房间信息。

## 其他下载

| 附件 | 用途 |
| --- | --- |
| [弹幕工坊](https://github.com/shui-suan/yiqikan/releases/download/v0.11.0/Yiqikan-Danmaku-Studio.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.11.0/Yiqikan-Danmaku-Studio.zip.sha256) | 用 Edge 或 Chrome 打开 `弹幕工坊.html`，调整、预览并导出预设。另附「双行弹幕」「客厅大字」两个文件，v0.8.0 也可离线导入。需开启内置 B 站弹幕。 |
| [插件开发包](https://github.com/shui-suan/yiqikan/releases/download/v0.11.0/Yiqikan-Plugin-Kit-API1.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.11.0/Yiqikan-Plugin-Kit-API1.zip.sha256) | 五类插件模板（含波浪进度条）、示例清单、校验和索引生成工具。 |
| [独立服务端](https://github.com/shui-suan/yiqikan/releases/download/v0.11.0/Yiqikan-Server-Test18.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.11.0/Yiqikan-Server-Test18.zip.sha256) | 自建独立服务，需支持 TLS-PSK 的 Python 3.13 或更高版本。一般建房只需客户端。 |

## 从旧版迁移

1. 退出两版客户端，保留原目录作为备份。首次打开新版前，将旧 `data` 中已有的 `queue.json`、`history.json`、`plugins.json`、`window.json`、`plugins/` 和 `market/installed.json` 按原层级复制到新版空白的 `data` 下。不要覆盖新记录或复制旧的 `app` 和 `runtime.json`。个人媒体文件请留在原位置。
2. 只迁移上述文件时，深浅模式、中键卡片顺序等本地界面偏好需重新选择。同看建议客户端和独立服务器配套更新。
3. **退回 v0.9.0 优先使用旧备份。** 如需带回新版插件存档，请先在新版卸载所有波浪进度条插件。退回 v0.8.0 还需卸载全部主题和其他进度条。仅停用仍会保留新版存档格式，旧客户端会暂停市场插件。卸载会清除对应设置。
4. 给朋友分享原始 ZIP 或下载链接。运行后的 `data` 含私人片单、观看记录等个人信息，请勿转发。

中键使用程序模拟输入验收。实体鼠标、跨显示器混合缩放和长时间公网同看仍需更多实测。

[使用指南](https://github.com/shui-suan/yiqikan/blob/v0.11.0/docs/GUIDE.md) · [插件管理](https://github.com/shui-suan/yiqikan/blob/v0.11.0/market/README.md) · [开发指南](https://github.com/shui-suan/yiqikan/blob/v0.11.0/docs/MARKET.md) · [问题反馈](https://github.com/shui-suan/yiqikan/issues/new/choose)
