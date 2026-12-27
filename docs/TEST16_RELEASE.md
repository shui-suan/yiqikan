# 一起看 v0.9.0（Test16）预览版 · 四款主题、双轨进度条与弹幕工坊

> **历史归档 · Test16**　本文保留当时的版本与操作。当前用法请看[文档导航](README.md)和[使用指南](GUIDE.md)。

**[下载 Windows x64 客户端](https://github.com/shui-suan/yiqikan/releases/download/v0.9.0/Yiqikan-v0.9.0-Win64-Online.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.9.0/Yiqikan-v0.9.0-Win64-Online.zip.sha256)** · [与 v0.8.0 比较](https://github.com/shui-suan/yiqikan/compare/v0.8.0...v0.9.0)

**首次启动请先运行 `Setup.cmd`。** 在 Windows 10 / 11 x64 上，把联网便携包完整解压到一个可写的新目录。脚本会从上游下载并校验 mpv 和 yt-dlp，完成后双击 `Yiqikan.exe`。以后可直接运行。需安装 Microsoft Edge WebView2 Runtime。

<details>
<summary>用 PowerShell 下载、校验并解压</summary>

在空文件夹中运行。校验通过才会解压。若要升级，请先看下方迁移说明。

```powershell
$zip = 'Yiqikan-v0.9.0-Win64-Online.zip'
curl.exe -fL --retry 3 -O https://github.com/shui-suan/yiqikan/releases/download/v0.9.0/Yiqikan-v0.9.0-Win64-Online.zip
if ($LASTEXITCODE -ne 0) { throw '下载失败' }
if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256 -ErrorAction Stop).Hash -ne '8f45b8b9d2b438f64221e3db8168ebdb1c30abfd4f303e0e378490b8a3173297') { throw '校验失败' }
Expand-Archive -LiteralPath $zip -DestinationPath . -ErrorAction Stop
```

打开解压出来的 `Yiqikan-v0.9.0-Win64-Online` 文件夹，双击 `Setup.cmd`。若网络不便，可在联网的电脑上用同一份 ZIP 准备好两个组件，再按[离线准备说明](https://github.com/shui-suan/yiqikan/blob/v0.9.0/packaging/online/first-run.txt)复制并校验。

</details>

## 四款主题，两款进度条

点小面板底部的拼图图标，在「发现」里选「主题」或「进度条」。安装前可以预览，在进度条详情里点「试跳转」不影响正在播放的影片。

- **夜航、抹茶、樱粉、墨白**支持深色和浅色。小面板与播放器一起换色，主色、鲜艳程度、底色和底色浓度都能调。
- **猎人血条**在悬停时展开。跳转时短暂保留经过的区间，个人回看时用绿金双色区分房间和自己的进度。**斜切进度条**跟随主题色。
- 一款主题可以搭配一款进度条，停用其中一款会保留另一款。加上观影休息提醒、弹幕舒适预设，随包共 **8 款插件**。市场只接受声明式参数，不运行第三方脚本。

![进度条与面板预览，片名和聊天仅作界面示例](images/test16-seekbar.png)

<details>
<summary>查看四款主题的深浅色预览</summary>

![夜航、抹茶、樱粉和墨白的深浅色界面示例](images/test16-themes.png)

</details>

## 播放与同看

- 进度条悬停显示目标时间，并标明跳转只影响自己还是整个房间。能取得连续缓冲范围时会显示缓冲段，默认样式也支持。
- 侧栏收起后仍可查看落后时长和追赶预估。切换清晰度会显示进度提示，鼠标经过音量按钮不会顶掉已经打开的菜单。
- 小面板沿用播放器的暖橙配色。片单排序和撤销时可看到条目移动，开关菜单、切换标签、播放暂停和聊天反馈也有了过渡动画。支持跟随系统减少动态效果。

## 其他下载

| 附件 | 用途 |
| --- | --- |
| [弹幕工坊](https://github.com/shui-suan/yiqikan/releases/download/v0.9.0/Yiqikan-Danmaku-Studio.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.9.0/Yiqikan-Danmaku-Studio.zip.sha256) | 用 Edge 或 Chrome 打开 `弹幕工坊.html`，调整、预览并导出预设。另附「双行弹幕」「客厅大字」两个文件，v0.8.0 也可离线导入。需开启内置 B 站弹幕。 |
| [插件开发包](https://github.com/shui-suan/yiqikan/releases/download/v0.9.0/Yiqikan-Plugin-Kit-API1.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.9.0/Yiqikan-Plugin-Kit-API1.zip.sha256) | 四类插件模板、示例清单、校验和索引生成工具。 |
| [独立服务端](https://github.com/shui-suan/yiqikan/releases/download/v0.9.0/Yiqikan-Server-Test16.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.9.0/Yiqikan-Server-Test16.zip.sha256) | 自建独立服务，需支持 TLS-PSK 的 Python 3.13 或更高版本。一般建房只需客户端。 |

## 从旧版迁移

1. 退出新旧客户端，保留旧目录作备份。在新客户端首次运行前，将旧版 `data` 中已有的 `queue.json`、`history.json`、`plugins.json`、`window.json`、`plugins/` 和 `market/installed.json` 按原层级复制到新版空白的 `data` 下。不要覆盖新记录，也不要复制旧版 `app` 或 `runtime.json`。
2. 安装外观插件后，较早版本会暂停读取不认识的插件存档。退回 v0.8.0 时可沿用旧备份。如需带回新版插件存档，应先在新版卸载所有主题和进度条，仅停用仍会保留新版格式。
3. 分享给朋友时只发原始 ZIP 或下载链接。运行过的 `data` 目录可能包含私人片单、观看记录及昵称。

公开预览版的跨公网长时间同步、真实多显示器混合缩放仍需更多实测。在线画质和加载情况受站点、片源权限和网络影响。

[使用指南](https://github.com/shui-suan/yiqikan/blob/v0.9.0/docs/GUIDE.md) · [插件管理](https://github.com/shui-suan/yiqikan/blob/v0.9.0/market/README.md) · [开发指南](https://github.com/shui-suan/yiqikan/blob/v0.9.0/docs/MARKET.md) · [问题反馈](https://github.com/shui-suan/yiqikan/issues/new/choose)
