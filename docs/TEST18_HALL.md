# 一起看 v0.12.0（Test18）预览版 · 像素放映厅与形象工坊

> **历史归档 · Test18**　本文保留当时的版本与操作。当前用法请看[文档导航](README.md)和[使用指南](GUIDE.md)。

**[下载 Windows x64 客户端](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-v0.12.0-Win64-Online.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-v0.12.0-Win64-Online.zip.sha256)** · [与 v0.11.0 比较](https://github.com/shui-suan/yiqikan/compare/v0.11.0...v0.12.0)

**首次使用请先运行 `Setup.cmd`，再打开 `Yiqikan.exe`。** 客户端适用于 Windows 10 / 11 x64，需安装 Microsoft Edge WebView2 Runtime。请将整个联网便携包解压到可写的新目录。首次准备会下载并校验 mpv 和 yt-dlp，完成后可直接启动。升级用户请先看下方的迁移说明。

<details>
<summary>用 PowerShell 下载、校验并解压 v0.12.0</summary>

在空文件夹打开 PowerShell，复制运行下面整段命令。校验成功后，进入新生成的 `Yiqikan-v0.12.0-Win64-Online` 文件夹运行 `Setup.cmd`。

```powershell
& {
    $zip = 'Yiqikan-v0.12.0-Win64-Online.zip'
    $url = "https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/$zip"
    $folder = [IO.Path]::GetFileNameWithoutExtension($zip)
    if ((Test-Path -LiteralPath $zip) -or (Test-Path -LiteralPath $folder)) {
        throw 'Use an empty folder.'
    }
    curl.exe -fL --retry 3 -o $zip $url
    if ($LASTEXITCODE -ne 0) { throw 'Download failed.' }
    $hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256 -ErrorAction Stop).Hash
    if ($hash -ne '3e4ca99ee9e6ba5949b20158b94d98aae94920acad2afa68aa8997e790f8fbf8') {
        throw 'SHA-256 mismatch.'
    }
    Expand-Archive -LiteralPath $zip -DestinationPath . -ErrorAction Stop
}
```

如果目标电脑无法联网，在联网电脑上使用同一个 ZIP 完成准备。仅将验证过的 `app/mpv.exe` 和 `app/yt-dlp.exe` 复制到目标电脑新目录的 `app` 下，再运行 `Setup.cmd` 复核。

</details>

## 坐下来一起看

![两位像素观众坐在银幕下方，悬停时可看影片缩略图，双行字幕完整可见](images/test18-pixel-hall.png)

在房间里一起放片，大家会坐进同一排。独自看片时按 `H`，陪看小猫「团子」也会入座。想看大画面再按 `H` 贴近银幕，或到「插件市场 → 内置 → 放映厅」关闭互动。

| 想做什么 | 怎么做 |
| --- | --- |
| 和朋友打招呼 | 按 `1` 到 `8`，或按住右键或 `R` 选动作。试试同时大笑触发「默契」。 |
| 摸头、传爆米花 | 按住朋友的头左右揉。鼠标指向朋友按 `5`，收到时按 `5` 回传。 |
| 指给大家看 | 按住 `Q` 移动鼠标。只在共同观看时发送画面内的相对位置，松开后淡出。 |
| 留张合影 | 影片结束后在后排等散场小票出现，按 `C` 复制票面图片。 |

**给字幕留位置。** 后排进度条贴着窗口底部，两侧放控制按钮。悬停可预览片源支持的画面，小人也会转头看。唤出或收起播控不会把观众顶到字幕上。聊天挂在两侧墙上，位置不足时在椅背名牌上滚动。

## 换一套像素形象

在沙发菜单打开「我的衣柜」，可以现场捏一个、导入透明 PNG，或到插件市场「形象」挑选。市场共 14 款插件，新增夜班站长、山樱来信、极光夜班、焦糖星屿和雨夜苏打。开发包内的像素工坊可离线打开，导出单个 `.yqk.json` 即可导入。

**分享范围**　试穿只在本机。确认穿上并开启房间放映厅后，同房成员能收到当前形象。只使用愿意给房间成员看的图片。换回基础形象或关闭放映厅可以停止展示。

**同看前请一起升级。** v0.11.0 和本版都标作 Test18。旧版仍可同步点播和聊天，形象和动作需要双方客户端及建房端或独立服务器支持 v0.12.0。

## 什么时候能看到更新按钮

从 v0.10.1 开始，小面板右下角会在检查到可下载的新版时显示「更新」。点击后在默认浏览器里查看 GitHub 发布页。v0.10.0 和更早的版本需要手动下载。自动检查可在偏好设置关闭，只读取公开发布信息，不上传片单、观看记录或房间信息。

## 其他下载

| 附件 | 用途 |
| --- | --- |
| [弹幕工坊](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-Danmaku-Studio.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-Danmaku-Studio.zip.sha256) | 用 Edge 或 Chrome 打开 `弹幕工坊.html`，调整、预览并导出预设。另附「双行弹幕」「客厅大字」两个文件，v0.8.0 也可离线导入。需开启内置 B 站弹幕。 |
| [插件开发包](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-Plugin-Kit-API1.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-Plugin-Kit-API1.zip.sha256) | 六类插件模板、离线像素工坊 `tools/avatar_studio.html`、示例、校验和索引生成工具。 |
| [独立服务端](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-Server-Test18.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-Server-Test18.zip.sha256) | 自建独立服务，需支持 TLS-PSK 的 Python 3.13 或更高版本。一般建房只需客户端。 |

## 从旧版迁移

1. 退出两版客户端，保留原目录作为备份。首次打开新版前，将旧 `data` 中已有的 `queue.json`、`history.json`、`plugins.json`、`window.json`、`plugins/` 和 `market/installed.json` 按原层级复制到新版空白的 `data` 下。不要覆盖新记录或复制旧的 `app` 和 `runtime.json`。个人媒体文件请留在原位置。
2. 只迁移上述文件时，深浅模式、中键卡片顺序等本地界面偏好需重新选择。同看建议客户端和独立服务器配套更新。
3. **回退时优先使用旧目录和升级前的备份。** 要带回同一份插件存档，请在新版卸载所有形象插件，再交给 v0.11.0 使用。仅停用仍保留格式 5。更早版本限制见[插件市场说明](https://github.com/shui-suan/yiqikan/blob/v0.12.0/market/README.md)。
4. 只分享原始 ZIP 或下载链接。运行后的 `data` 含个人信息，分享散场小票前也请留意片名与昵称。

### 本版边界

- 座位会占用一部分显示空间。八人坐满时，两侧控制牌可能暂时盖住最边上的名牌。动作和摸头有时会碰到银幕底部约 4%，位置特别低的字幕仍可能受影响。
- 本版主要面向点播。直播没有共同的进度起点，多人同看可能错位。公网、高延迟和多屏混合缩放还需要更多实测。

[使用指南](https://github.com/shui-suan/yiqikan/blob/v0.12.0/docs/GUIDE.md) · [制作自己的形象](https://github.com/shui-suan/yiqikan/blob/v0.12.0/docs/AVATAR.md) · [开发指南](https://github.com/shui-suan/yiqikan/blob/v0.12.0/docs/MARKET.md) · [问题反馈](https://github.com/shui-suan/yiqikan/issues/new/choose)
