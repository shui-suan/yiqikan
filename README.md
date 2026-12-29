<h1 align="center">一起看 · Yiqikan</h1>

<p align="center"><strong>和朋友同步看片。漏听一句，自己倒回去。下一部，轮到你出牌。</strong></p>

<p align="center">
  <a href="https://github.com/shui-suan/yiqikan/releases/tag/v0.16.1"><img src="docs/images/v0161-platform.svg" width="634" alt="v0.16.1 预览版 · Windows 10/11 x64 · GPL-3.0 · TLS 1.3 · 零脚本插件"></a>
</p>

<p align="center">
  <strong><a href="https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-v0.16.1-Win64-Online.zip">↓ 下载 Windows x64 便携版</a></strong> ·
  <a href="https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-v0.16.1-Win64-Online.zip.sha256">SHA-256</a> ·
  <a href="#第一次打开">三步上手</a> ·
  <a href="docs/TEST18_0161.md">更新与迁移</a> ·
  <a href="README_EN.md">English</a>
</p>

<p align="center">
  <img src="docs/images/v015-spotlight.png" width="100%" alt="两位朋友分别照向《雾海来信》和《银河夜车》，右侧海报上画了一颗蓝色的心"><br>
  <sub>打光选片 · 照住海报就投一票，按住拖动可画出心形。图中的海报取自本机测试影片。</sub>
</p>

**一起看**是 Windows 上的同步播放器。每个人在自己电脑上播放影片，房间同步进度和操作。按住 **Shift** 拖进度条就能独自回放，朋友照常看。看完那一段，点「回到房间」追上大家。

> **v0.16.1**　[片尾小卡](docs/GUIDE.md#放完以后)给你 4 秒决定是否连播，自动收起前也会等 3 秒。按 Esc 就能留下最后一幕。进度卡住时，按 J 到「声音」切换 mpv 输出设备。
>
> **第一次用**　完整解压，双击 `Yiqikan.exe`，选「下载内置播放器」或「选择已有播放器…」。打开随包的 `media/SyncCheck.mkv` 就能试播。
>
> **已经在用**　v0.14.0 至 v0.16.0 收到更新提示后，点「下载并重启」。v0.13.0 及更早版本请先[手动迁移一次](docs/TEST18_014.md#升级与兼容)。

## 今晚看什么

**一人挑一部，开「观影接龙」。** 房主在成员列表下方发起接龙，片单里还没放的影片就成了一手牌。轮到你时，点一张接在上一位选的影片后面。现在这部照常播，没出的牌留在片单原来的位置。

**看完再聊，写「散场短评」。** 想说点什么，就选个心情，留一句话。大家交齐或房主翻牌后，一起看彼此写了什么。点「复制成散场纪念」，只带走心情和短评。

<p align="center">
  <a href="docs/GUIDE.md#观影接龙"><img src="docs/images/v016-relay.png" width="49%" alt="两人各出了一张牌，小宇航员在等你选片"></a>
  <a href="docs/GUIDE.md#散场短评"><img src="docs/images/v016-afterglow.png" width="49%" alt="散场时一起翻牌，一个人刚看懂伏笔，另一个人还在笑猫跳上去的那一幕"></a>
</p>

**临时选一部，开「打光选片」。** 除了正在放的这部，房间片单里再放至少两部。房主点成员列表下方的「打光选片」，暂停时立即选，播放中则预约到片尾。大家有 10 秒照向喜欢的海报。点朋友的小人可以邀请对方一起看，接受才改票。全员照向同一张，光束合在一起，下一部就定了。有分歧时按票数抽签，1.8 秒揭晓。

比如看完第 1 集，大家想先看第 4 集。开着连播就会按 **1 → 4 → 2 → 3 → 5** 放，片单顺序不变，第 4 集也不会重播。

**想连看一晚，开「今晚专线」。** 房间片单里有 2 部没看过的影片，房主就能先排线，选好是否加盲盒站和中场小憩，再点「发车」。片尾地图自动展开，点站台投票，按住画线，右键提醒朋友。个人片单照原顺序播放。

[![今晚专线实拍，朋友的小猫已经站上《雾海来信》的站台，另一条线通往《灯塔以南》](docs/images/v015-metro.png)](docs/GUIDE.md#今晚专线)

在 mpv 放映厅穿上自己画的形象，打光选片和今晚专线也会带上它。放映厅关闭或使用外部播放器时，大画面只显示内置形象。

打光和专线都能显示 B 站、YouTube 公开封面。mpv 可以在本机取一帧作海报，画面不会传给朋友。取不到图时按片名排成字卡。

[打光选片](docs/GUIDE.md#打光选片) · [今晚专线玩法](docs/GUIDE.md#今晚专线) · [联机方式](docs/GUIDE.md#联机方式) · [本版完整说明](docs/TEST18_0161.md)

## 用顺手的播放器看片

| 选择 | 播放方式 | 适合你想做的事 |
| --- | --- | --- |
| 内置 mpv 或本机 mpv 0.38+ | 内嵌放映窗 | 看本机影片、在线链接、直播和私有片库，开双字幕、像素放映厅或视听预设 |
| VLC | 独立窗口 + 一起看小面板 | 同步本机影片、切换内置字幕，分别调节声音和字幕早晚 |
| MPC-HC / MPC-BE | 独立窗口 + 一起看小面板 | 在小面板切换本机影片的音轨和内置字幕。播放器使用独立配置，个人滤镜和快捷键可能不同。 |

在「偏好设置 → 播放器」切换，重启后生效。选用本机播放器可以跳过 mpv 下载。用外部播放器时，请从一起看打开影片，快捷键在小面板上用。

- **只打开了一集**　四款播放器都能在个人看片时按 `N` 播放同文件夹识别出的下一集。要追一整季，拖入文件夹或本机 `.m3u` / `.m3u8` 清单。
- **批量选集**　用 mpv 时，粘贴分享文案或 BV 号，核对链接后点「选集…」。支持 B 站分 P、番剧、合集和 YouTube 公开播放列表，一次最多 200 集。
- **细看镜头**　用 mpv 按 `S` 复制原帧，`Shift+S` 保存 PNG，画面不带字幕、弹幕和控件。点倍速可以逐帧进退或设 A–B 循环，跟房时先切「自己看」。

<p align="center">
  <img src="docs/images/v015-subtitles.png" width="49%" alt="mpv 同时显示上方日文和下方中文字幕">
  <img src="docs/images/v015-audio.png" width="49%" alt="声音菜单显示本机国语配音、导演讲解两个原文件名，夜里小声看已开启">
</p>

**mpv 画面与声音**　点亮度按钮可以裁黑边、缩放画面，也能微调对比度、饱和度和伽马。重开同一部影片，会自动恢复上次的声音延迟和双字幕选择。

**按 `J`**，在「字幕」里给第二条字幕选「放上方」。弹幕也占用副轨，先停用弹幕再切双字幕。旧字幕乱码可点「换编码」，原件保持不变。「声音」里能加载外挂音轨，按本机文件名区分配音和讲解。打开「夜里小声看」可以压低突然响起的爆炸声。

[播放操作与快捷键](docs/GUIDE.md#播放操作) · [浏览器扩展](extension/README.md) · [已有 mpv 配置的脚本用法](docs/mpv-plugin.md)

## 找到房间，连上自己的片库

**从群聊凑片单**　用 mpv 时，把最多 50 条公开视频链接或 BV 号一起粘进来，勾选后批量加入个人或房间片单。预览会合并重复链接，保留分 P 和有效的起播时间。用 Chrome 或 Edge 扩展也能一次勾选当前窗口的多个标签页。

<p align="center">
  <img src="docs/images/v016-links.png" width="36%" alt="从四条分享链接中选出两条，预览中标明了分 P、播放起点和短链">
  <img src="docs/images/v016-library.png" width="36%" alt="在私有片库按关键词筛选海边观测系列，再按名称排序和批量入队">
</p>

**附近房间**默认关闭。局域网或虚拟组网建房时，房主可勾选「允许在附近找到这间房」。同网的人能看到房名、昵称、版本、IPv4 地址和端口。朋友在「加入房间」点「查找附近房间」，选中后输入房主私发的 22 位加入码。网络拦截组播时，仍可粘贴完整邀请。

**WebDAV / AList**　用 mpv 时，在「添加影片」里打开「私有片库」，用本机窗口登录，建议使用 HTTPS。可以收藏站点，账号和密码不会随收藏保存。目录支持筛选、排序和跨页勾选。播放时能自动查找同目录及 `Subs`、`Subtitles` 下的同名字幕。分享后房间只收到影片占位和同步状态。朋友用自己有权访问的片库或本机文件匹配，账号和路径留在本机。AList 需启用服务端代理，片库需支持分段读取。

[附近房间与私有片库](docs/GUIDE.md#附近房间与私有片库)

## 一起看，或者留一张陪看票

- **在同一场**　两版片头长短不同，先各自停在同一个镜头，按 `J` 进入「校准」打板。全员按住 `G` 一起 2 倍速，谁松手就恢复。想先去睡，点月亮定时只暂停自己。
- **时间凑不到一起**　按 `B` 插书签，`Shift+B` 标高能。点小旗选「导出陪看票」，把标记发给朋友，备注默认不带。用 **安利票根工坊.html** 整体平移时间、加入猜题，再把朋友发回的回执和自己的反应做成观影纪念。票里不含影片，文字和答案以明文保存，分享前请检查。
- **在像素放映厅坐一排**　用 mpv 按 `H` 入座，按住 `Q` 指向银幕，移到座位就能逗猫。按住朋友的头左右揉，指着朋友按 `5` 传爆米花。一个人看片时，团子也会来陪你。

在小面板底部点拼图，按需安装播放器、解析器或浏览器连接。随包有 **28 款零脚本插件**，含 **7 套形象** 和画面、声音、字幕等预设。核对权限后点「允许并使用」。双击 **像素工坊.html** 还能用本机图片画角色，按一帧、一个动作或整套形象调色，再导出 `.yqk.json` 到市场。

[陪看票与回执](docs/REPLAY_STUDIO.md) · [形象制作](docs/AVATAR.md) · [插件市场](market/README.md) · [管理组件](docs/GUIDE.md#管理组件) · [开发插件](docs/MARKET.md)

## 第一次打开

1. **解压并选择播放器。** [下载 Windows 10 / 11 x64 联网便携包](https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-v0.16.1-Win64-Online.zip)，解压到可写的新目录。双击 `Yiqikan.exe`，选可信的本机程序，或下载内置 mpv。看网页视频请保留安装 yt-dlp 的勾选。需要 WebView2 Runtime，无需另装 Python。
2. **试播同一部片。** 双方先试随包的无声测试片 `media/SyncCheck.mkv`。看本机影片时，各自准备同名、同大小的文件放进 `media`，或在缺片提示里手动选本机视频。
3. **邀请朋友。** 房主点「房间 → 创建房间」，另一端点「加入房间」粘贴邀请。局域网可直接连，跨网可用已连通的虚拟网络、端口映射或独立服务器。新房间功能需要建房端一起升级。

**隐私和连接**　房间连接使用 TLS 1.3。影片在各自设备上播放，本机片单显示文件名，房间默认用代号匹配。共享在线片源时，房间会收到网址。只把邀请发给信任的人，别公开带私人参数的链接或运行后的 `data` 目录。原生 IPv6 实连在本轮 Windows 环境中未完成验证，连接失败时请先用 IPv4。

<details>
<summary>用 PowerShell 下载、校验并解压</summary>

在空文件夹中运行。校验通过后，进入新解压的文件夹运行 `Yiqikan.exe`。

```powershell
& {
    $zip = 'Yiqikan-v0.16.1-Win64-Online.zip'
    $url = "https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/$zip"
    $folder = [IO.Path]::GetFileNameWithoutExtension($zip)
    if ((Test-Path -LiteralPath $zip) -or (Test-Path -LiteralPath $folder)) {
        throw 'Use an empty folder.'
    }
    curl.exe -fL --retry 3 -o $zip $url
    if ($LASTEXITCODE -ne 0) { throw 'Download failed.' }
    $hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256 -ErrorAction Stop).Hash
    if ($hash -ne '30c909114246ea1823e34963c8d2d26ac3e6f25f4332981b6930f0498feaf43a') {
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

| [v0.16.1 · 全部下载](https://github.com/shui-suan/yiqikan/releases/tag/v0.16.1) | 校验 | 文档 |
| --- | --- | --- |
| [Windows x64 · 联网便携包](https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-v0.16.1-Win64-Online.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-v0.16.1-Win64-Online.zip.sha256) | [使用指南](docs/GUIDE.md) |
| [独立房间服务端](https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-Server-Test18.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-Server-Test18.zip.sha256) | [部署与运维](docs/SERVER_OPERATIONS.md) |
| [插件开发包 · API 1](https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-Plugin-Kit-API1.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-Plugin-Kit-API1.zip.sha256) | [插件规范](docs/MARKET.md) |
| [独立弹幕工坊](https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-Danmaku-Studio.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.16.1/Yiqikan-Danmaku-Studio.zip.sha256) | [离线导入](market/README.md#弹幕工坊) |

[文档导航](docs/README.md) · [从源码构建](packaging/BUILD.md) · [参与开发](CONTRIBUTING.md) · [分组测试](acceptance/README.md) · [上一版说明](docs/TEST18_015.md) · [历史版本](https://github.com/shui-suan/yiqikan/releases)

[反馈问题](https://github.com/shui-suan/yiqikan/issues/new/choose)时请附上两端版本、连接方式和复现步骤，先隐去私人信息。安全问题请按[安全指南](SECURITY.md)私下报告。项目代码采用 [GPL-3.0](LICENSE)，随包组件见[第三方许可与来源](packaging/THIRD_PARTY.md)。
