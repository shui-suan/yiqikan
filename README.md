<h1 align="center">一起看 · Yiqikan</h1>

<p align="center"><strong>和朋友远程同步看片。漏听一句台词，自己倒回去，大家接着看。</strong></p>

<p align="center">
  <a href="https://github.com/shui-suan/yiqikan/releases/tag/v0.14.0"><img src="docs/images/v014-platform.svg" width="634" alt="v0.14.0 预览版 · Windows 10/11 x64 · GPL-3.0 · TLS 1.3 直连 · 零脚本插件"></a>
</p>

<p align="center">
  <strong><a href="https://github.com/shui-suan/yiqikan/releases/download/v0.14.0/Yiqikan-v0.14.0-Win64-Online.zip">↓ 下载 Windows x64 便携版</a></strong> ·
  <a href="https://github.com/shui-suan/yiqikan/releases/download/v0.14.0/Yiqikan-v0.14.0-Win64-Online.zip.sha256">SHA-256</a> ·
  <a href="#第一次打开">三步上手</a> ·
  <a href="docs/TEST18_014.md">更新与迁移</a> ·
  <a href="README_EN.md">English</a>
</p>

<p align="center">
  <img src="docs/images/v013-cinema.png" width="100%" alt="像素放映厅三人实拍，星空列车驶过，三个朋友同时比心"><br>
  <sub>像素放映厅 · 三人同时比心。图为 Test18 早期实拍，现版播控已移到观众席两侧。</sub>
</p>

**一起看**是 Windows 上的同步播放器。每个人在自己电脑上放片，房间同步播放进度和操作。赶不上同一场？把吐槽和猜题做成一张**陪看票**，朋友播到那一秒就能看到。

> **第一次用**　完整解压后双击 `Yiqikan.exe`。选「下载内置播放器」或「选择已有播放器…」。想试放映厅，用 mpv 打开 `media/SyncCheck.mkv`，按 **H** 入座。
>
> **从 v0.13.0 升级**　旧版「更新」只会打开发行页。这次请[手动下载并迁移一次](docs/TEST18_014.md#升级与兼容)。从 v0.14.0 起，发现新版时可直接在应用里更新。

## v0.14.0 用法速查

| 想做什么 | 从哪里开始 |
| --- | --- |
| 调整进度，避免鼠标一动画面就被挡住 | 双窗口自动收起时，移到放映窗**底边**唤出播控。上边只显示标题栏，两侧只显示锁和收放按钮。按 **W** 可固定上下栏。[播放操作](docs/GUIDE.md#播放操作) |
| 看片时收到更新提醒 | 点小面板右下角的「更新」，选「先下载，稍后再装」。空闲时选「下载并重启」即可一键更新。[更新弹窗](docs/GUIDE.md#应用内更新) |
| 补装解析器或连接浏览器 | 点小面板底部的拼图 →「组件」，按需安装 mpv、yt-dlp、Deno 或登记浏览器连接。[组件说明](docs/GUIDE.md#管理组件) |
| 给今晚排一条路线 | 同一份片单凑齐 3 部，点「今晚怎么排」查看地图，点「出发」开始。[个人与房间玩法](docs/GUIDE.md#放映路线) |

## 用顺手的播放器看片

| 选择 | 播放方式 | 适合你想做的事 |
| --- | --- | --- |
| 内置 mpv 或本机 mpv 0.38+ | 内嵌放映窗 | 看本机视频、在线链接和直播，开像素放映厅、弹幕和视听预设 |
| VLC | 独立窗口 + 一起看小面板 | 同步本机影片，给蓝牙耳机调声音早晚 |
| MPC-HC / MPC-BE | 独立窗口 + 一起看小面板 | 用熟悉的渲染设置看本机影片，切换音轨 |

可以在「偏好设置 → 播放器」换播放器，重启后生效。选本机播放器可跳过 mpv 下载。外部播放器请从一起看打开影片，面板只显示能用的功能。

- **追一整季**　把文件夹拖进窗口，按集数加入个人片单。用 mpv 时，粘贴带标题的分享文案或 BV 号，核对链接后点「选集…」。支持 B 站分 P、番剧、合集和 YouTube 公开播放列表，每次最多选 200 集。
- **找回一句台词**　按 `J` 换音轨或调整声音、字幕时间。旧字幕乱码时点「换编码」，原文件保持不变。点小旗看章节，`PageUp` / `PageDown` 切章。
- **细看一个镜头**　点亮度调比例和旋转，点倍速逐帧进退或设 A–B 循环。跟房时先切「自己看」。画面发绿或黑屏时，在播放器偏好里切到软解试试。

[播放操作与快捷键](docs/GUIDE.md#播放操作) · [浏览器扩展](extension/README.md) · [已有 mpv 配置的脚本用法](docs/mpv-plugin.md)

## 同时看，或者留一张陪看票

| 和朋友约好了 | 时间凑不到一起 |
| --- | --- |
| 按住 **Shift** 拖进度条，只回放自己的画面。看完点「回到房间」追上朋友。 | 按 **B** 插书签，**Shift+B** 标高能。点小旗打开「陪看票」，把吐槽留在对应的镜头。 |
| 两版片头长短不同？选本机替代片源，让朋友停在同一幕，自己拖到那一帧，按 **J → 校准** 打板。 | 用随包的 **安利票根工坊.html** 编排猜题和揭晓时间。朋友打开票，看完还能回传一份观影回执。 |
| 全员按住 **G** 一起 2 倍速，谁松手就恢复。想先去睡，点月亮定时只暂停自己。 | 陪看票不含影片。按进度揭晓只影响界面，文件里的文字和答案是明文。分享前请先检查内容。 |

**今晚怎么排？** 只想选下一部，可以发起房间投票。想连看几部，打开「今晚怎么排」就能看到排好的路线。点「换一条」重排，或点「自己挑」选 3 到 12 部。一个人看时，片尾自动展开地图，遇到岔路点哪部就放哪部。房间里由房主发起和推进，大家投票选路，还可以匿名向盲盒投稿。定好的下一部会排队，当前影片继续播放。

[![放映路线实拍，上排为个人路线、战报与组件页，下排为房间投票和盲盒](docs/images/v014-route.png)](docs/GUIDE.md#放映路线)

[放映路线玩法](docs/GUIDE.md#放映路线) · [陪看票与回执](docs/REPLAY_STUDIO.md) · [和朋友联机](docs/GUIDE.md#联机方式)

## 在像素放映厅坐一排

<p align="center">
  <img src="docs/images/v013-appearance.png" width="42%" alt="画面和进度条">
  <img src="docs/images/v013-wardrobe.png" width="42%" alt="像素衣柜">
</p>

<p align="center"><sub>左侧是画面与进度条，右侧是形象衣柜。</sub></p>

按 **H** 坐进后排，按住 **Q** 指向银幕，往下移到座位就能逗猫。按住朋友的头左右揉，指着朋友按 **5** 传爆米花。一个人看片时，团子也会来陪你。

随包有 **28 款零脚本插件**。在「外观」按组换主题、进度条、弹幕、画面、音效和字幕预设。首次使用时，核对权限后点「允许并使用」即可安装并启用。功能插件点「允许并启用」。在「形象」试穿橘子水豚、小宇航员等 **7 套角色**。想自己画，双击 **像素工坊.html**，从本机图片裁切、调色、试动作，再把导出的 `.yqk.json` 导入市场。

[![像素工坊里用一张本机图片制作角色并预览摸头动作](docs/images/v013-studio.png)](docs/AVATAR.md)

[形象制作规范](docs/AVATAR.md) · [插件市场与离线安装](market/README.md) · [开发自己的插件](docs/MARKET.md)

## 第一次打开

1. **解压并选择播放器。** [下载 Windows 10 / 11 x64 联网便携包](https://github.com/shui-suan/yiqikan/releases/download/v0.14.0/Yiqikan-v0.14.0-Win64-Online.zip)，解压到可写的新目录。双击 `Yiqikan.exe`，选可信的本机程序，或下载内置 mpv。看网页视频请保留安装 yt-dlp 的勾选。需要 WebView2 Runtime，无需另装 Python。
2. **试播同一部片。** 双方先试随包的无声测试片 `media/SyncCheck.mkv`。看本机影片时，各自准备同名、同大小的文件放进 `media`，或在缺片提示里手动选本机视频。
3. **邀请朋友。** 房主点「房间 → 创建房间」，另一端点「加入房间」粘贴邀请。局域网可直接连，跨网可用已连通的虚拟网络、端口映射或独立服务器。新房间功能需要建房端一起升级。

**隐私和连接**　房间连接使用 TLS 1.3。影片在各自设备上播放，本机片单显示文件名，房间默认用代号匹配。共享在线片源时，房间会收到网址。只把邀请发给信任的人，别公开带私人参数的链接或运行后的 `data` 目录。原生 IPv6 实连在本轮 Windows 环境中未完成验证，连接失败时请先用 IPv4。

<details>
<summary>用 PowerShell 下载、校验并解压</summary>

在空文件夹中运行。校验通过后，进入新解压的文件夹运行 `Yiqikan.exe`。

```powershell
& {
    $zip = 'Yiqikan-v0.14.0-Win64-Online.zip'
    $url = "https://github.com/shui-suan/yiqikan/releases/download/v0.14.0/$zip"
    $folder = [IO.Path]::GetFileNameWithoutExtension($zip)
    if ((Test-Path -LiteralPath $zip) -or (Test-Path -LiteralPath $folder)) {
        throw 'Use an empty folder.'
    }
    curl.exe -fL --retry 3 -o $zip $url
    if ($LASTEXITCODE -ne 0) { throw 'Download failed.' }
    $hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256 -ErrorAction Stop).Hash
    if ($hash -ne '8f57f4dfa568e19a8a269a1f7649d1b38bb4702e1b6e3298cb6dd7ee0625176b') {
        throw 'SHA-256 mismatch.'
    }
    Expand-Archive -LiteralPath $zip -DestinationPath . -ErrorAction Stop
}
```

</details>

<details>
<summary>从旧版迁移、离线准备与回退</summary>

- 保留旧目录，关闭新旧客户端后再迁移记录。请按[升级与兼容](docs/TEST18_014.md#升级与兼容)备份和恢复资料，影片和字幕另存。
- 在 `tools` 里运行 **备份个人资料.cmd** 创建备份。备份未加密，可能包含路径和观看记录。**诊断与修复.cmd** 默认只检查，退回 v0.12.0 前用它预检格式 5。音效、字幕、画面插件需要卸载，仅停用不够。
- [首次下载失败或离线准备](packaging/online/first-run.txt) · [个人资料备份](docs/PROFILE_BACKUP.md) · [诊断和降级](docs/DOCTOR.md) · [常见问题](docs/GUIDE.md#常见问题)

</details>

| [v0.14.0 · 全部下载](https://github.com/shui-suan/yiqikan/releases/tag/v0.14.0) | 校验 | 文档 |
| --- | --- | --- |
| [Windows x64 · 联网便携包](https://github.com/shui-suan/yiqikan/releases/download/v0.14.0/Yiqikan-v0.14.0-Win64-Online.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.14.0/Yiqikan-v0.14.0-Win64-Online.zip.sha256) | [使用指南](docs/GUIDE.md) |
| [独立房间服务端](https://github.com/shui-suan/yiqikan/releases/download/v0.14.0/Yiqikan-Server-Test18.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.14.0/Yiqikan-Server-Test18.zip.sha256) | [部署与运维](docs/SERVER_OPERATIONS.md) |
| [插件开发包 · API 1](https://github.com/shui-suan/yiqikan/releases/download/v0.14.0/Yiqikan-Plugin-Kit-API1.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.14.0/Yiqikan-Plugin-Kit-API1.zip.sha256) | [插件规范](docs/MARKET.md) |
| [独立弹幕工坊](https://github.com/shui-suan/yiqikan/releases/download/v0.14.0/Yiqikan-Danmaku-Studio.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.14.0/Yiqikan-Danmaku-Studio.zip.sha256) | [离线导入](market/README.md#弹幕工坊) |

[文档导航](docs/README.md) · [从源码构建](packaging/BUILD.md) · [参与开发](CONTRIBUTING.md) · [分组测试](acceptance/README.md) · [历史版本](https://github.com/shui-suan/yiqikan/releases)

[反馈问题](https://github.com/shui-suan/yiqikan/issues/new/choose)时请附上两端版本、连接方式和复现步骤，先隐去私人信息。安全问题请按[安全指南](SECURITY.md)私下报告。项目代码采用 [GPL-3.0](LICENSE)，随包组件见[第三方许可与来源](packaging/THIRD_PARTY.md)。
