# 一起看 · Yiqikan

**和朋友同步看片，错过一句台词也能自己回放。**

一起看是基于 mpv 的 Windows 桌面播放器。每个人在自己的电脑上播放同一部影片，大家可以同步暂停和跳转、共享片单、边看边聊。按住 `Shift` 拖动进度条只影响自己，点「回到房间」就能跟上朋友。

[**下载 Windows x64 便携版 · v0.12.0**](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-v0.12.0-Win64-Online.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-v0.12.0-Win64-Online.zip.sha256) · [更新与迁移](docs/TEST18_HALL.md) · [使用指南](docs/GUIDE.md) · [参与开发](CONTRIBUTING.md) · [English](README_EN.md)

> [!IMPORTANT]
> **首次使用请先运行 `Setup.cmd`，再打开 `Yiqikan.exe`。** v0.12.0 公开预览版提供联网便携包。若提示找不到 `mpv.exe`，请在解压后的目录运行 `Setup.cmd`，等它显示「准备完成」。[离线准备与下载失败处理](packaging/online/first-run.txt)

[第一次打开](#第一次打开) · [和朋友同看](#和朋友试一次同步) · [插件设置](#插件市场) · [常见问题](docs/GUIDE.md#常见问题) · [升级与备份](docs/TEST18_HALL.md#从旧版迁移)

## 第一次打开

适用于 Windows 10 / 11 x64，需要 [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/)。客户端自带 Python，普通建房和加入房间都无需另装服务端。

1. **下载客户端。** 在[发布页](https://github.com/shui-suan/yiqikan/releases/tag/v0.12.0)选择 `Yiqikan-v0.12.0-Win64-Online.zip`，完整解压到可写的新文件夹。保留旧目录以便回退。GitHub 的 `Source code` 压缩包供开发者使用。
2. **准备播放组件。** 双击 `Setup.cmd` 下载并校验 mpv 和 yt-dlp。完成后双击 `Yiqikan.exe`。以后可直接打开程序。
3. **试播。** 启动后先看到片单小面板。点「打开文件」选择随包的 `media/SyncCheck.mkv`，放映窗会自动展开。看到彩条和变化的数字就说明画面正常，测试片本身无声。独自看片无需建房。

<details>
<summary>用 PowerShell 下载、校验并解压 v0.12.0</summary>

在空文件夹里打开 PowerShell，整段复制运行。脚本核对发布包的 SHA-256，校验通过才会解压。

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

打开新生成的 `Yiqikan-v0.12.0-Win64-Online` 文件夹，按上面的第 2、3 步操作。

</details>

## v0.12.0 像素放映厅

![放映厅实拍，双行字幕和预览画面分开显示](docs/images/test18-pixel-hall.png)

**一个人按 `H`，会有猫来陪你看。** 和朋友同看时，大家自动坐进后排。按住朋友的头左右揉，指向朋友按 `5` 传爆米花，按住 `Q` 指给大家看。按 `1` 到 `8` 做动作，试试看能不能一起笑出「默契」。

进度条贴在观众席下面，鼠标靠近时小人会跟着转头。唤出播控不会把座位推到字幕上。再按 `H` 贴近银幕，或在「插件市场 → 内置」关闭放映厅。

[查看操作、隐私和升级说明](docs/TEST18_HALL.md) · [制作自己的形象](docs/AVATAR.md) · [上版的 B 站分 P 和链接操作](docs/TEST18_PARTS.md)

## 更新提醒

从 v0.10.0 或更早的公开版升级，请先手动下载本版。以后有可下载的新版时，小面板右下角才会出现[「更新」按钮](docs/images/test18-update.png)。点击可打开对应的 GitHub 发布页，自己选择何时升级。

默认会在后台检查 GitHub 公开版本，包括预览版。可在「偏好设置 → 自动检查更新」关闭。[检查频率与隐私说明](docs/TEST18_HALL.md#什么时候能看到更新按钮)

## 中键切换与双窗口

**按鼠标中键，直接切到常用界面。** 点卡片或按对应数字键切到片单、房间、插件市场等页面，影片继续播放。按 `Esc` 返回。点「自定义」选择常用卡片，拖动调整顺序。

<p align="center">
  <a href="docs/images/test18-cards.png"><img src="docs/images/test18-cards.png" width="760" alt="中键切换界面，八张卡片下方有自定义入口。片名和播放进度为预览示例。"></a>
</p>

**想让画面少一点遮挡？** 双窗口放映时，静置约 2.5 秒会自动隐藏上下栏。按 `W` 或点图钉可以固定，再按一次恢复自动收起。两扇窗接缝处的箭头已对齐，打开插件市场仍能收起放映窗。

## 和朋友试一次同步

两台电脑先连到同一局域网，各自用相同版本试播随包测试片。

| 谁来操作 | 在桌面端做什么 |
| --- | --- |
| 房主 | 打开「房间 → 创建房间 → 局域网」，填好昵称和房间名。把以 `YQK4-` 开头的**整行邀请**私发给朋友。 |
| 朋友 | 打开「房间 → 加入房间」，输入昵称并粘贴邀请。进房后可以先聊天。 |
| 房主 | 在测试片上选「分享到房间 → 一起播放」。若只想推荐影片，选「加入房间片单」即可。 |
| 朋友 | 点「加入同看」。请房主暂停一次，确认两边画面都停下。 |

换成自己的电影时，双方要在各自的 `media/` 里准备**文件名和字节数都相同**的副本。房间不会传输视频文件。看在线视频时，每个人都要能访问片源，**完整网址会发给同房成员**。请优先使用公开页面，别分享带有私人凭证的链接。

不在同一个网络？[选择虚拟组网、TCP 端口映射或独立服务器](docs/GUIDE.md#联机方式)。邀请只发给信任的人，独立服务器的连接码适用于整个实例。[了解隐私边界和邀请撤销方式](SECURITY.md)

## 片单、回看与双窗口

- **个人片单**　拖入文件或粘贴网址，按 `Ctrl+F` 查找影片和回收站记录。自己的待播列表不会自动加入房间。移除条目会保留原视频文件。
- **自己回看**　同看时可以切到「自己看」。回看同一部影片时，上方进度条显示房间进度，下方显示自己的进度。悬停可看目标时间和操作范围。落后时点「追赶」逐步跟上，领先时可以「等房间」。
- **双窗口**　小面板管片单和聊天，放映窗管画面。点接缝处的三角按钮可收放另一扇窗。收起放映窗会继续播放，点放映窗的 × 会暂停自己，点小面板的 × 会退出程序。
- **看片快捷键**　按 `L` 锁定或解锁控制栏，`J` 选择字幕，`P` 切换画中画。按住 `→` 临时加速，松开恢复。忘了就按 `?`，弹出速查卡。[更多快捷键与鼠标手势](docs/GUIDE.md#播放操作)
- **已有 mpv 配置**　可以单独[安装 mpv 脚本](docs/mpv-plugin.md)，再配合 [Chrome / Edge 扩展](extension/README.md)把网页视频交给 mpv 播放或加入片单。

## 插件市场

点小面板底部的拼图按钮打开。v0.12.0 公开版随包提供 **14 款离线可装的插件**，其中有 5 套形象。在「发现」中按分类找插件，点名称查看说明和权限。想预览波浪和残影，可以打开「荒野血条」，点「试跳转」。

![荒野血条，当前播放到 21 秒，鼠标指向 35 秒](docs/images/test18-wave.png)

**设置在哪？** 公开版点「已安装」，再点插件旁的「设置」。修改后点「保存设置」或按 `Ctrl+S`。本地开发版的入口见[下方对照](#本地开发版)。

- **像素形象**　选「形象」分类预览并安装，沙发按钮可以打开衣柜。试穿只在本机，确认穿上并开启房间放映厅后才会向同房成员提供当前形象。
- **主题和进度条**　夜航、抹茶、樱粉、墨白四款配色，任选一款搭配荒野血条、猎人血条或斜切进度条。更换主题时小面板和放映窗一起换色。
- **观影休息提醒**　默认累计观看 45 分钟后在本机提醒，不会暂停房间播放。暂停和缓冲期间不计时。可在详情页调整间隔或点「重新计时」。
- **弹幕舒适预设**　默认把 B 站弹幕放在画面上方 40%，给字幕留出空间。看不到弹幕时，在插件详情里点「开启内置弹幕」。

四款主题可配合深浅模式使用。下方为 v0.9.0 配色预览，片名与房间内容仅作示例。

<p align="center">
  <a href="docs/TEST18_HALL.md"><img src="docs/images/test16-themes.png" width="720" alt="夜航、抹茶、樱粉、墨白和外观插件预览"></a>
</p>

市场插件使用限定格式的 `.yqk.json`，不执行第三方脚本。[管理权限与回退版本](market/README.md) · [用模板制作插件](docs/MARKET.md)

## 本地开发版

以下操作适用于从当前源码构建的桌面端。上方下载链接仍指向 v0.12.0 公开版。[开发版说明](docs/TEST18_NEXT.md) · [从源码构建](packaging/BUILD.md)

- **选集与整理**　在「链接」中粘贴 B 站视频、番剧、合集或 YouTube 公开播放列表，点「选集…」才会读取目录。一次最多勾选 200 集，加到自己的片单或明确选「加入房间」，都不会自动开播。按 `Ctrl+F` 点「整理」可批量分组、贴标签，也可导出公开片单。
- **画面、音效和字幕**　用 mpv 播放时，在「插件市场 → 外观」分别挑选预设。点当前样式旁的「调整」修改参数，功能插件用开关旁的滑杆。外挂字幕会自动识别编码，仍有乱码时按 `J`，在「字幕」里点「换编码」，原文件保持不变。
- **影院外观**　「银幕金线」用金色标房间进度、湖蓝色标个人回看。「后排轻语」把弹幕收在画面上方，给字幕留出空间。
- **陪看票**　点时间旁的小旗，选「陪看票」，打开朋友的 `.yqk-replay.json`，跟着进度看留言、答题。换片前点「存回执…」。也可用[安利票根工坊](docs/REPLAY_STUDIO.md)制作和预演。
- **新形象与像素工坊**　开发版市场的 7 套形象包括橘子水豚和小宇航员。到「形象」页试穿，在「功能」页开关放映厅。双击便携包中的 `像素工坊.html`，点「图片转像素」制作底图，再逐帧画动作。[创作指南](docs/AVATAR.md)
- **诊断和备份**　运行 [`tools\诊断与修复.cmd`](docs/DOCTOR.md) 离线检查。升级或退回旧版前，退出播放器和浏览器侧边栏，再运行 [`tools\备份个人资料.cmd`](docs/PROFILE_BACKUP.md)。备份未加密，请勿分享。

[放映路线](docs/BRIDGE_PROTOCOL.md#放映路线)、[散场盲评和观影接龙](docs/BRIDGE_PROTOCOL.md#散场盲评与观影接龙)的后端已就绪，桌面界面待接入。

## 下载与开发

| 你想做什么 | 从这里开始 |
| --- | --- |
| 更新客户端或查找旧版 | [v0.12.0 发布页](https://github.com/shui-suan/yiqikan/releases/tag/v0.12.0) · [历史版本](https://github.com/shui-suan/yiqikan/releases) · [升级与备份](docs/TEST18_HALL.md) |
| 自建房间服务器 | [Test18 服务端](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-Server-Test18.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-Server-Test18.zip.sha256) · [部署指南](packaging/secure-server-guide.txt) · [房间协议](docs/PROTOCOL.md) |
| 调整弹幕样式 | [独立弹幕工坊](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-Danmaku-Studio.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-Danmaku-Studio.zip.sha256) · 另附「双行弹幕」「客厅大字」两款离线预设，v0.8.0 也能用 |
| 制作市场插件 | [API 1 开发包](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-Plugin-Kit-API1.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.12.0/Yiqikan-Plugin-Kit-API1.zip.sha256) · [示例](market/packages/) · [模板](market/templates/) |
| 了解代码和构建方式 | [代码导览](CONTRIBUTING.md#代码从哪里看) · [桌面界面](desktop/app/ui/README.md) · [窗口宿主](desktop/host/README.md) · [本机桥协议](docs/BRIDGE_PROTOCOL.md) · [从源码构建](packaging/BUILD.md) |
| 验证一次改动 | [贡献指南](CONTRIBUTING.md) · [单项测试](tests/README.md) · [分组验收](acceptance/README.md) · [本版说明](docs/TEST18_HALL.md) |

## 反馈与参与

欢迎反馈**跨网长时间同步、多屏混合缩放、跨窗口拖放**的实测情况。即使不写代码，也可以用测试片帮忙验证。

[报告问题或提出建议](https://github.com/shui-suan/yiqikan/issues/new/choose)时请注明两端的版本、连接方式和复现步骤。截图和日志请先脱敏。涉及未授权访问或隐私泄露时请按[安全指南](SECURITY.md)私下反馈。

项目自有代码采用 [GNU GPL v3.0](LICENSE)。mpv、yt-dlp、Python 和 WebView2 等组件的来源与许可见[第三方组件清单](packaging/THIRD_PARTY.md)。
