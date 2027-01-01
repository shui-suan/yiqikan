<h1 align="center">一起看 · Yiqikan</h1>

<p align="center">
  <strong>隔着几百公里，也像坐在同一张沙发上看片。</strong><br>
  各放各的片源，进度自动对齐。漏听一句，按住 <strong>Shift</strong> 拖回去看，朋友接着放。<br>
  免费开源，不用注册账号。
</p>

<p align="center">
  <a href="https://github.com/shui-suan/yiqikan/releases/tag/v0.23.0"><img src="docs/images/v023-platform.svg" width="634" alt="v0.23.0 预览版 · Windows 10/11 x64 · GPL-3.0 · TLS 1.3 · 零脚本插件"></a>
</p>

<p align="center">
  <strong><a href="https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-v0.23.0-Win64-Online.zip">↓ 下载 Windows x64 便携版</a></strong> ·
  <a href="https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-v0.23.0-Win64-Online.zip.sha256">SHA-256</a> ·
  <a href="#第一次打开">三步上手</a> ·
  <a href="docs/GUIDE.md">使用指南</a> ·
  <a href="README_EN.md">English</a>
</p>

<p align="center">
  <img src="docs/images/v0161-hero-cinema.png" width="100%" alt="两个小人并排坐在像素放映厅的银幕前，阿蓝倒回去 12 秒重看，小橘那边照常播放，底部显示房间与个人两条进度条"><br>
  <sub>阿蓝没看清，自己倒回去 12 秒，小橘那边照常放。上轨是房间进度，下轨是自己的；点「追赶」慢慢追上，点「回到房间」直接跳回去。</sub>
</p>

> **先说清楚两件事**
>
> 一起看同步播放进度、聊天与操作，**不传影片文件**。每个人都要有这部片，或者都打得开同一个链接。
>
> 一起看**不提供公共中继**。异地同看可以用 Tailscale、ZeroTier 组网，也可以自行配置端口映射、搭建加密中继或独立房间服务器。[怎么选联机方式](docs/GUIDE.md#联机方式)

## 和朋友隔空看片，最烦的几件事

| 平时 | 在一起看里 |
| --- | --- |
| 漏听一句，不好意思叫大家停下来 | 按住 **Shift** 拖进度条，只倒自己的；看完点「回到房间」或「追赶」 |
| 「三、二、一，点播放！」还是差两秒 | 进同一间房，点播时自动同步播放、暂停和跳转 |
| 共享屏幕，画面又糊又卡 | 各放各的本机影片或原站链接，免去共享屏幕的二次压缩 |
| 两边的版本片头长短不一样 | 停在同一个镜头「打板」，补上固定的片头差（中途有删剪可重打） |
| 一个要双语字幕，一个怕吵到家里人 | mpv 下字幕、音轨、音量、画面和「夜里小声看」各调各的，互不打扰 |
| 挑下一部，在聊天框扯了半小时 | 拿手电照海报 10 秒投票、轮流出牌接龙，或排成一条地铁线 |
| 想安利，朋友却没空一起看 | 导出陪看票（勾上「带备注」），朋友改天自己看，你的吐槽准点冒出来 |

<a id="找到房间连上自己的片库"></a>

## 一个晚上，大概是这样

**开场**　房主建好房间，把邀请发给朋友，粘贴进来就在同一场了；等候时点「加入同看」。在 IPv4 局域网或虚拟组网里，房主也可选开「附近房间」，让同网朋友选中房间再输私发的 22 位加入码。mpv 一起放片默认坐后排，按 `H` 切换后排与贴近看。

<p align="center">
  <img src="docs/images/v023-warm-cinema.png" width="100%" alt="暖光放映厅里，团子挥着双棒，枫糖比心，绒球抱着爆米花，蜜熊从指缝里偷看"><br>
  <sub>团子挥双棒，枫糖比心，绒球吃爆米花，蜜熊捂着眼睛偷看。去市场「形象」里搜<strong>暖光四小只</strong>，坐进像素放映厅后，点沙发就能开关「暖光」。</sub>
</p>

**一起倒数**　点播暂停时，已就绪、正在跟播且有控制权的成员可以点「3-2-1 开演」。也可以照常点播放直接开场。旧客户端看不到倒数，归零时仍能跟播。

**看的时候**　用 mpv 跟看同一部片时，在普通窗口或全屏下按住 `Q` 用激光笔圈出画面细节。笔迹跟着画面对齐，朋友的屏幕比例不同也能指准，松手即清。放映厅里还能摸头、逗猫、指着朋友按 `5` 传爆米花。大家一起按住 `G` 就是 2 倍速，任一人松手恢复。

**下一幕有点吓人？**　按 `X` 缩小自己的 mpv 画面、压低音量。朋友那边照常播放，只看到你的小人捂起眼睛。再按一次就能回来。

**给角色接一句台词**　在聊天框发 `/dub 这船是我叫的`，即兴配音字幕（最多 40 字）会在画面上停留约 3 秒，原字幕照常显示。每个人都能单独关掉配音。

<p align="center">
  <picture><source media="(prefers-reduced-motion: reduce)" srcset="docs/images/v0161-rewind-still.png"><img src="docs/images/v0161-rewind-demo.webp" width="100%" alt="左边朋友继续往后放，右边的你按住 Shift 把进度拖回去重看一句，再点回到房间跟上"></picture><br>
  <sub>漏了一句，按住 Shift 拖回去重看。朋友照常放，点「回到房间」直接跳回，或点「追赶」逐步跟上。</sub>
</p>

<a id="今晚看什么"></a>

**放完以后**　点播停在最后一幕，播控柔和亮起，角落浮出一张小卡。自己看时，选了「播下一部」且片单有下一部才会倒数 4 秒，选「自动收起」则提前 3 秒提醒，按 `Esc` 安静留在末帧；跟房时按房间规则接播，也能顺手和朋友聊聊刚才那部、一起挑下一部：

<table>
  <tr>
    <td width="50%" valign="top"><a href="docs/GUIDE.md#打光选片"><img src="docs/images/v015-spotlight.png" width="100%" alt="两位朋友各拿手电照着一张海报，右边那张上画了一颗心"></a><br><strong><a href="docs/GUIDE.md#打光选片">打光选片</a></strong>　房主从当前片之外的 2–6 部候选发起，10 秒照海报投票；点朋友可发邀请，对方点「跟过去」才改票。全员合束即定，分票 1.8 秒加权抽签，不打乱原片单顺序。</td>
    <td width="50%" valign="top"><a href="docs/GUIDE.md#今晚专线"><img src="docs/images/v015-metro.png" width="100%" alt="片单排成一张地铁线路图，朋友的小猫已经站上站台"></a><br><strong><a href="docs/GUIDE.md#今晚专线">今晚专线</a></strong>　想连看一晚，把片单排成地铁线，可加盲盒站和中场小憩，每放完一部投票选下一站。</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><a href="docs/GUIDE.md#观影接龙"><img src="docs/images/v0161-relay.png" width="100%" alt="小橘接了一部《灯塔以南》，现在轮到你打一张"></a><br><strong><a href="docs/GUIDE.md#观影接龙">观影接龙</a></strong>　没看的片子变成一手牌，轮到谁就打一张接在后面，没出的留在原位。</td>
    <td width="50%" valign="top"><a href="docs/GUIDE.md#散场短评"><img src="docs/images/v0161-afterglow.png" width="100%" alt="两张短评一起翻开，一个人感动，一个人惊喜"></a><br><strong><a href="docs/GUIDE.md#散场短评">散场短评</a></strong>　每人写一句先扣着，交齐或房主翻牌后一起看，还能复制成不带昵称的散场纪念。</td>
  </tr>
</table>

<sub>打光与专线支持 B 站、YouTube 公开封面和本机视频帧（画面不传给朋友）。在 mpv 放映厅穿上的自制或市场像素形象，也会一起走进打光和专线；关闭放映厅或用外部播放器时显示内置形象。</sub>

**你也看到了？**　两个人在 2.5 秒内先后按下 `E`，银幕边缘就亮起一圈金光。进度条上的「足迹」标出同频金点、书签、高能和陪看票节点。点一下，或按 `Ctrl + ← / →` 跳到前后足迹，只回看自己的进度。

**猜到凶手了？**　点聊天框旁的小锁，把猜想封进胶囊。朋友看到那一幕或播完才揭晓，提前拆封也只拆自己那份。服务器和接收端程序能读到正文，别用它传秘密。

**朋友卡住了？**　成员状态能看出谁在缓冲、缺片或回看。点播房主可开启「有人缓冲时等一下」（默认关）。跟播成员连续缓冲约 2.5 秒，大家就一起暂停，缓好自动继续。每次最多等 15 秒，房主随时可以继续放。

**去倒杯水？**　发起 [2、5 或 10 分钟的中场休息](docs/GUIDE.md#中场休息和看片宾果)，有控制权就会一起暂停。铃声响后，等大家坐好再点继续。也可以开一张看片宾果卡，看看谁先把电影里的老套路连成一条线。

<p align="center">
  <img src="docs/images/v017-pulse.png" width="77%" alt="小橘和阿蓝同时按下 E，暮色灯塔的银幕边缘亮起同频金光">
  <img src="docs/images/v017-diary.png" width="21%" alt="月历里的七个观影夜和选中那天的双人电影票">
</p>

**上次咱俩看到哪儿了？**　[观影票夹](docs/GUIDE.md#心跳与观影票夹)用本机影片剧照或可用的公开封面做票面，可以翻月历、看年度回顾。点票上的同频或高能时刻，如果个人片单或已开启的观看记录能匹配原片，确认后就能跳回那一秒。直播、私有片库和临时替代片源不取图、不回跳。票夹和封面保存在本机，随个人资料一起备份。可关闭自动收票。熟悉的昵称重回空房时，如果有明确的下一集，只有你会看到续看建议。打开单张电影票还能复制或保存带剧照和高能时刻的 PNG 纪念图，票面省去昵称、短评和私人备注。

<a id="用顺手的播放器看片"></a>

## 平时一个人追剧，也一样顺手

不必等约齐人才能打开它。一个人看片时，它也是一套顺手的本机与在线播放器：

| 用什么放 | 窗口形式 | 能做什么 |
| --- | --- | --- |
| **mpv**（首次打开按需下载，或用本机支持 JSON IPC 的 0.38+） | 内嵌放映窗 | 全部功能：本机影片、在线链接、直播、私有片库、双字幕、放映厅与视听预设 |
| **VLC** | 独立窗口 + 小面板 | 同步本机影片，切换内置字幕，分别调节声音与字幕早晚 |
| **MPC-HC / MPC-BE** | 独立窗口 + 小面板 | 同步本机影片，切换音轨与内置字幕（沿用独立配置） |

- **下集不想再听片头曲？**　没有片头章节时，在 mpv 的「章节」里记下正片从哪秒开始、片尾有多长。下集点提示就能跳过，同看时默认只跳自己。
- **顺手接片**　整季文件夹或本机 `.m3u` / `.m3u8` 清单拖进来就排好（在线 HLS 请粘网址）；个人看本机影片时按 `N` 放同目录下一集（VLC / MPC 在小面板按）。用 mpv 可从群聊一次粘 2–50 条公开链接或 BV 号勾选入队，也可从 B 站、YouTube 合集一次选集最多 200 集；装上[浏览器扩展](extension/README.md)并登记本机桥后，还能批量收当前窗口多个标签页。
- **随手抽一部**　个人或房间片单里，除当前影片外还有至少两部未播影片时，点骰子抽一部。「再抽一次」会避开上一部。抽取不改顺序，房间里有控制权才能播放或排片。
- **整理片单**　「排到下一部」能把想看的片子移到当前影片之后，有控制权也能整理房间顺序。个人片单可「查重整理」或「清理已播完」（按已播标记，可能含没看完的片子）。确认数量后移入回收站，保留当前影片，点「撤销」即可恢复。
- **快进快退**　在「偏好设置 → 播放」选 3、5、10 或 15 秒（默认 5 秒），`← / →`、播控按钮和快捷键卡一起更新。按住 `Shift` 再按方向键只调自己的进度。
- **私有片库**　mpv 可在本机窗口连上 **WebDAV / AList**（建议 HTTPS，AList 需启用服务端代理并支持分段读取），可收藏站点且不保存账号密码，自动查找同目录及 `Subs` / `Subtitles` 下的同名字幕。
- **看片小细节**　mpv 支持上下两条字幕（与弹幕互斥）、乱码换编码、按文件名区分外挂配音、夜里小声看、画面调色裁边、不带播放器叠加字幕和弹幕的原帧截图（`S` 复制、`Shift+S` 存 PNG）与睡前定时，都在[播放功能](docs/GUIDE.md#播放功能)里。开启观看记录后，mpv 可按片记住声音延迟和第二字幕（直播、临时替代片源与私有片库除外）；播放时钟疑似卡滞时，顶部会引导你到「声音」切换 mpv 输出设备，不动 Windows 默认设置。

<p align="center">
  <img src="docs/images/v0161-subtitles.png" width="49%" alt="画面上方是日文字幕，下方是中文字幕">
  <img src="docs/images/v0161-audio.png" width="49%" alt="声音菜单里按本机文件名选外挂配音，并打开了夜里小声看">
</p>

[播放操作与快捷键](docs/GUIDE.md#播放操作) · [附近房间与私有片库](docs/GUIDE.md#附近房间与私有片库) · [浏览器扩展](extension/README.md) · [已有 mpv 配置的脚本用法](docs/mpv-plugin.md)

<a id="一起看或者留一张陪看票"></a>

## 时间凑不到一起，就留一张陪看票

用 mpv 按 `[` 和 `]` 圈出一段喜欢的戏，从倍速菜单存为片段书签。进度条上的细线会标出这段，导出陪看票时只取起点。

看片时按 `B` 插书签、按 `Shift+B` 标高能，点小旗导出陪看票（`.yqk-replay.json`）。备注默认不带，想让朋友看到你的吐槽请在导出时勾上「带备注」。朋友改天放同一部片、打开这张票，你的话就会准点冒出来；换片前记得存回执。

用随包的**安利票根工坊.html**还能整体平移时间、加上按时揭晓的猜题，把朋友发回的回执和原票拼成一张双方对照纪念。[陪看票怎么做](docs/REPLAY_STUDIO.md)

## 换个样子

点小面板底部的拼图，管理播放器、解析器与浏览器连接。市场里有 **38 款零脚本插件**，包括 15 位像素形象、7 套主题，以及画面、声音、字幕和弹幕等预设。全部使用声明式 JSON，安装前可查看权限。

想自己画角色，双击随包的**像素工坊.html**，可用本机图片转像素底图并按单帧、动作行或整套形象换色调色；定制弹幕排版请下载下方的独立**弹幕工坊**。[形象制作](docs/AVATAR.md) · [插件市场](market/README.md) · [管理组件](docs/GUIDE.md#管理组件) · [开发插件](docs/MARKET.md)

## 第一次打开

1. **解压，选播放器**　[下载 Windows 10 / 11 x64 联网便携包](https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-v0.23.0-Win64-Online.zip)，完整解压到可写的新文件夹。双击 `Yiqikan.exe`，按提示下载内置 mpv，或选用你信任的本机播放器。看网页视频请保留勾选 yt-dlp（部分 YouTube 视频另需在「组件」补装 Deno）。需要 WebView2 Runtime，无需另装 Python。

   > 当前预览版的 `Yiqikan.exe` 未做代码签名。如遇 SmartScreen「Windows 已保护你的电脑」，先确认来自本项目发布页并核对 ZIP 的 SHA-256。来源可信且校验一致时，才可点「更多信息 → 仍要运行」。若报毒或系统策略禁止，请勿运行。

2. **试播**　打开随包的 `media/SyncCheck.mkv`，有画面就行，它本来就没有声音。
3. **建房，发邀请**　房主点「房间 → 创建房间」，朋友在「加入房间」里粘贴邀请；进房若显示等候，房主点「一起播放」，朋友点「加入同看」。看本机影片时，两边各放同名同大小的文件到 `media`，或在缺片提示里手动选本机视频。新房间玩法需要建房端与成员一起升级。

第一次跟房间同步播放时，顶栏会提示怎样单独回看。点「知道了」或实际回看一次就不再提示，偏好设置里可以「重看私看提示」。

**隐私和已知限制**

- 附近房间默认关闭。开启后，同网用户能看到房名、房主昵称、版本、IPv4 地址及端口。
- 新桌面邀请 `YQK4-` 使用 **TLS 1.3**。使用独立服务器时，服务端可读共享片单、聊天与同步状态。
- 影片在各自电脑上播放，桌面便携版默认用别名和文件大小匹配，不把本机原文件名发给房间；共享在线链接会向房间发送完整网址，勿分享带私人参数的链接。
- WebDAV 请求发往你所选的片库服务器，账号、密码、路径和影片不发给房间（房间只收到占位条目与同步状态）。
- 陪看票的文字和答案均为明文，分享前请自行核对；邀请只发给信任的人，运行后的 `data` 文件夹勿公开。
- 联机回归使用同一台 Windows 电脑上的多个客户端。测试环境的原生 IPv6 受限，跨机 IPv6、跨设备 Wi-Fi 发现和实体 NAS 尚未验证。影院拟音已检查合成与音量控制，中场摇铃未用扬声器外放试听。
- 按集续配会向房间提供临时剧集分组和集数，亲选文件的路径不会发给房间。自建中继节点能看到连接地址和流量大小等信息。

<details>
<summary>v0.23.0 最近更新与老版本升级</summary>

- **v0.23.0**　天鹅绒幕布拉开，四位新朋友坐进暖光放映厅。打光选片时，两个人照在同一点，名字也能分开看清。[本版完整说明](docs/TEST18_023.md) · [上一版 v0.22.0](docs/TEST18_022.md) · [v0.21.0](docs/TEST18_021.md) · [v0.20.0](docs/TEST18_020.md) · [v0.19.0](docs/TEST18_019.md) · [v0.18.0](docs/TEST18_018.md) · [v0.17.0](docs/TEST18_017.md) · [v0.16.2](docs/TEST18_0162.md) · [v0.16.1](docs/TEST18_0161.md) · [v0.16.0](docs/TEST18_016.md) · [v0.15.0](docs/TEST18_015.md)
- **v0.14.0 至 v0.22.0**　客户端收到更新提示后点「下载并重启」即可应用内升级；独立房间服务器需单独更新。
- **v0.13.0 及更早版本**　请先[手动迁移一次](docs/TEST18_014.md#升级与兼容)。

</details>

<details>
<summary>用 PowerShell 下载、校验 SHA-256 并解压</summary>

在空文件夹中运行。校验通过后，进入解压出的文件夹运行 `Yiqikan.exe`。

```powershell
& {
    $zip = 'Yiqikan-v0.23.0-Win64-Online.zip'
    $url = "https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/$zip"
    $folder = [IO.Path]::GetFileNameWithoutExtension($zip)
    if ((Test-Path -LiteralPath $zip) -or (Test-Path -LiteralPath $folder)) {
        throw 'Use an empty folder.'
    }
    curl.exe -fL --retry 3 -o $zip $url
    if ($LASTEXITCODE -ne 0) { throw 'Download failed.' }
    $hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256 -ErrorAction Stop).Hash
    if ($hash -ne '024c0a7bb38274cebf7f287983988da3e195bbb6ac7850d7ee02f74e7df13f51') {
        throw 'SHA-256 mismatch.'
    }
    Expand-Archive -LiteralPath $zip -DestinationPath . -ErrorAction Stop
}
```

</details>

<details>
<summary>迁移资料、离线准备与回退工具</summary>

- 保留旧目录，关闭新旧客户端后再按[升级与兼容](docs/TEST18_014.md#升级与兼容)迁移记录，影片和字幕另存。
- 运行 `tools` 目录下的 **备份个人资料.cmd** 可创建备份（未加密，含路径、观看记录与片库站点，请私下保管）。**诊断与修复.cmd** 默认只检查、不替换客户端；回退到 v0.12.0 前请先备份并预检格式 5，卸载全部音频、字幕、画面预设（即使已停用），剩余插件不超过 32 个。
- [首次下载失败或离线准备](packaging/online/first-run.txt) · [个人资料备份](docs/PROFILE_BACKUP.md) · [诊断和降级](docs/DOCTOR.md) · [常见问题](docs/GUIDE.md#常见问题)

</details>

| [v0.23.0 · 全部下载](https://github.com/shui-suan/yiqikan/releases/tag/v0.23.0) | 校验 | 文档 |
| --- | --- | --- |
| [Windows x64 · 联网便携包](https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-v0.23.0-Win64-Online.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-v0.23.0-Win64-Online.zip.sha256) | [使用指南](docs/GUIDE.md) |
| [独立房间服务端](https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-Server-Test18.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-Server-Test18.zip.sha256) | [部署与运维](docs/SERVER_OPERATIONS.md) |
| [插件开发包 · API 1](https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-Plugin-Kit-API1.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-Plugin-Kit-API1.zip.sha256) | [插件规范](docs/MARKET.md) |
| [独立弹幕工坊](https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-Danmaku-Studio.zip) | [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.23.0/Yiqikan-Danmaku-Studio.zip.sha256) | [离线导入](market/README.md#弹幕工坊) |

[文档导航](docs/README.md) · [联机方式](docs/GUIDE.md#联机方式) · [从源码构建](packaging/BUILD.md) · [参与开发](CONTRIBUTING.md) · [分组测试](acceptance/README.md) · [历史版本](https://github.com/shui-suan/yiqikan/releases)

[反馈问题](https://github.com/shui-suan/yiqikan/issues/new/choose)时请附上两端版本、连接方式与复现步骤，先隐去私人信息。安全问题请按[安全指南](SECURITY.md)私下报告。项目代码采用 [GPL-3.0](LICENSE)，随包组件见[第三方许可与来源](packaging/THIRD_PARTY.md)。
