# 在现有 mpv 中安装一起看

[桌面便携版](../README.md) · [浏览器扩展](../extension/README.md) · [脚本配置](../script-opts/yiqikan.conf) · [安全与隐私](../SECURITY.md)

本页介绍怎样把脚本安装到已有的 Windows mpv 环境。按回车可以粘贴视频网址或文件路径，配合浏览器扩展还能把网页视频送到 mpv 播放或放进个人待播列表。同步房间、B 站弹幕和旧版面板可以分别开关。

> **下载了 `Win64-Online.zip`？** 请按[桌面版首次运行步骤](../README.md#第一次打开)先运行 `Setup.cmd`，再启动 `Yiqikan.exe`。该版本无需执行下面的 `install.bat`。桌面建房与 `YQK4-` 邀请见[桌面使用指南](GUIDE.md)。

脚本默认将个人待播列表和房间片单分开。进房后用 `/share` 主动分享正在看的影片，或用 `/add` 直接加入房间片单。退房不会清空个人列表。一起看和 Syncplay 的协议不互通。

## 需要什么

- Windows 10 / 11
- mpv 0.38 或更新
- **Python 3.8 或更新**，安装时勾选 **Add Python to PATH**。只用标准库，不用 `pip install` 任何东西
- 在线播放需要 mpv 能找到 `yt-dlp.exe`。YouTube 可能还需要 `deno.exe`，参见[在线播放](#在线播放)。

## 安装

1. 把本仓库整个文件夹放到 `mpv.exe` 所在目录下，文件夹可命名为 `yiqikan_plugin`。以下安装路径均相对于该 mpv 目录。
2. 先关闭 mpv，用普通用户身份双击 `install.bat`。安装程序会执行以下操作。
   - 把 `scripts\yiqikan` 复制到 `portable_config\scripts\yiqikan`；
   - 第一次安装时，把配置模板复制到 `portable_config\script-opts\yiqikan.conf`（已有就不覆盖；新增的配置项不写也有默认值）；
   - 如果有旧的 `bilibili_danmaku.lua`，问你要不要改名停用（插件自带的弹幕支持分P，旧脚本不支持；两个都开会出现两层弹幕）。
   - 检查 Python 并提示在线播放组件是否在 mpv 目录。安装脚本不下载这些组件。最后询问是否登记当前用户的 Chrome / Edge 本机桥。
3. 打开 mpv，按回车，输入 `/help` 复核安装。在线播放可用后再粘贴视频网址。

如需卸载，先在已登记的脚本目录运行 `python register_host.py --remove` 取消浏览器登记（未登记可跳过）。关闭 mpv，备份个人配置，再移除 `portable_config\scripts\yiqikan` 文件夹。面板的登录数据另存于 `portable_config\yiqikan-browser`，请勿公开分享。

## 浏览器扩展（Chrome / Edge）

完整步骤与取消登记方法见[扩展说明](../extension/README.md)。

1. 浏览器打开 `chrome://extensions`（Edge 是 `edge://extensions`），打开「开发者模式」，点「加载已解压的扩展程序」，选扩展文件夹。
2. 登记本机组件：运行 `install.bat` 时选「登记」，或者在 `portable_config\scripts\yiqikan` 里运行 `python register_host.py`。
   扩展 ID 和默认的不一样时，写 `python register_host.py --ext 扩展ID`。

- 打开侧边栏只是看列表，不会启动 mpv；点播放才启动。
- mpv 真正加载成功后，网页里的视频才会暂停；加载失败时网页照常放。
- 关掉浏览器，mpv 继续放。
- 第一次播放不在 `trusted_domains` 里的网站，会先问你。

## 旧版面板

默认不启动。按 **Alt+p** 打开或隐藏；想每次自动打开，把 `panel` 加进配置里的 `plugins`。
面板管理房间内容。浏览器扩展则有自己的侧边栏，可管理个人待播列表。

- 在面板里可以加入或自己开房间、聊天、管理房间片单、去 B站 / YouTube 选片、看评论。
- 位置 `panel_dock`：`right`（mpv 右边，默认）、`left`（左边）、`inside`（盖在 mpv 里面）；也可以输入 `/panel left` 当场换。
- 浏览窗口里的视频默认静音暂停，工具条上可以切换成「网页有声」。

## 快捷键（mpv 画面里）

| 按键 | 作用 |
|---|---|
| Enter | 打开输入框：粘贴网址就播放，`/` 开头是命令，在房间里直接打字是聊天 |
| Alt+p | 打开 / 隐藏旧版面板 |
| Alt+j | 加入 / 离开房间 |
| Alt+r | 切换"准备好" |
| Alt+u | 房间成员状态 |
| Alt+l | 我的待播列表；在房间里是房间片单 |
| v | 显示 / 隐藏弹幕（mpv 自带的字幕开关） |

按键可以在配置里改（`key_chat`、`key_panel` 等），也可以在 `input.conf` 里绑定，例如 `F1 script-binding yiqikan/key-ready`。

## 命令（聊天框里输入）

| 命令 | 作用 |
|---|---|
| `/help` | 显示全部命令 |
| `/open 网址或文件` | 马上播放（在房间里也只有你自己看） |
| `/my`、`/my 3`、`/my add 网址`、`/my del 3`、`/my next`、`/my clear` | 我的待播列表（在房间里也能用） |
| `/share`、`/share 3` | 把正在放的 / 待播列表第 3 个分享到房间 |
| `/back` | 自己看完了，回到房间正在放的视频 |
| `/plugin`、`/plugin danmaku off` | 查看 / 开关插件（会记住） |
| `/connect [地址:端口]` / `/disconnect` | 连接 / 断开 |
| `/room 房间名` | 换房间 |
| `/ready` | 切换准备状态 |
| `/users`、`/pl` | 成员状态、列表 |
| `/add 网址或文件`、`/addplay 网址或文件` | 加入列表 / 加入并立即播放（在房间里是房间片单，否则是我的待播列表，下同） |
| `/sel 序号`、`/del 序号`、`/next`、`/prev`、`/clear` | 列表操作 |
| `/seek 1:23:45`、`/seek +30`、`/pause` | 跳转、暂停 / 继续 |
| `/trust` | 允许当前不在信任列表里的网站（这次运行有效） |
| `/rescan` | 重新扫描媒体文件夹 |
| `/noslow` | 切换"我卡的时候别人不用为我放慢" |
| `/name 新名字` | 改名（会自动重连） |
| `/panel`、`/panel left`、`/panel right`、`/panel inside` | 显示 / 隐藏面板，或换位置 |
| `/server start [端口] [密码]`、`/server stop`、`/server` | 本机服务器 |

Syncplay 的旧写法 `/qa`、`/qas`、`/qs`、`/qd`、`/ql`、`/r`、`/rd` 也能用。想发以 `/` 开头的聊天，写成 `//`。

## 播放和准备好

- 换片后大家停在开头，处于"未准备"。按播放 = 把自己设为准备好。
- 默认规则（`unpause_action = if_others_ready`，和 Syncplay 一样）：其他人都准备好就开始；否则提示还在等谁，**再按一次播放**直接开始。
- 暂停会把自己设为未准备。还在加载视频的人算没准备好；根本没有这个文件的人不用等。

## 本地文件

- 手动安装脚本的默认配置会分享**文件名**、大小和时长等信息。房间片单不包含本机完整路径。
- 每个人在自己的 `media_dirs`（会找子文件夹）和最近打开过文件的文件夹里按文件名找。找不到会提示，放好后输入 `/rescan`。
- 如要隐藏文件名，请在各端统一设置 `filename_privacy = hash`。浏览器侧边栏也会显示隐私别名。桌面便携版默认使用 `hash` 对外分享，同时在本机显示可解析的纯文件名。`desktop_filenames = no` 只改变桌面本机显示。
- 在房间里把文件拖进 mpv，**默认只有你自己看**，别人看不到文件名；想一起看就输入 `/share`。
  喜欢以前那样拖进来就一起放：`share_opened_files = yes`（只分享打开的那一个，一起拖进来的其他文件不会分享）。

## 弹幕

- B站视频（`/video/BV…`、`?p=` 分P、`/bangumi/play/ep…` 番剧）加载后自动下载弹幕，缓存在 `portable_config\yiqikan-cache\danmaku`。
- 弹幕按轨道排好，不会互相重叠；太密时多余的会丢掉。大小、速度、范围、透明度见配置里的 `danmaku_*`。
- 按 `v` 或面板上的「弹幕」按钮开关。
- 房间聊天会作为弹幕飘过画面上方（`chat_danmaku = no` 可关）。

## 在线播放

- 独立 mpv 由内置的 `ytdl_hook` 调用外部解析器。请从 [yt-dlp 发布页](https://github.com/yt-dlp/yt-dlp/releases)获取对应平台的可执行文件，核对校验值后，把 `yt-dlp.exe` 放在 `mpv.exe` 旁或使用已有的受信任配置。
- YouTube 解析需要 JavaScript 运行时时，Windows x64 可从 [Deno 发布页](https://github.com/denoland/deno/releases)获取 `deno-x86_64-pc-windows-msvc.zip`，核验后将 `deno.exe` 放在 `yt-dlp.exe` 旁。更新组件后重开 mpv。桌面便携版使用随包配置，其[组件管理](../desktop/host/README.md#组件管理)与此脚本分开。
- 需要代理时，在配置里写 `proxy = http://127.0.0.1:端口`，会同时用于 yt-dlp、旧版面板和弹幕下载。

## 开服务器

此处的 `/server start` 与 `yiqikan_server.py` 使用旧版明文连接，只适合可信内网。请勿将这个端口直接暴露到公网。跨网同看建议改用[桌面版](../README.md)与[配套的加密独立服务端](../packaging/secure-server-guide.txt)。桌面版的新邀请 `YQK4-` 与旧版明文服务不互通。

在可信内网里，输入 `/server start`，或从旧版面板的「服务器 → 开服务器」启动。端口已被占用时，请留意实际显示的监听端口。用 `/server` 查看状态，`/server stop` 停止服务。

## 安全上的说明

- 浏览器里确认「允许这个网站」只管那一次、那一个网站。b23.tv 短链接先看它跳到哪里再决定要不要问你，看不出来也会问。
- 房间里任何人都能往列表里加网址，mpv 会去打开它，所以只有 `trusted_domains` 里的网站会被自动打开。
  同看本地文件时只交换匹配信息，不上传视频。接收端在自己的媒体目录等本机位置查找。
- 面板里的网站（B站、YouTube 等）只能做两件事：把视频加入列表、切换面板页面。聊天、控制播放、开服务器这些只有插件自己的房间页能做；网站的脚本也拿不到和插件通信的接口。
- 面板浏览器开着一个只监听本机（127.0.0.1）的调试端口，插件靠它控制面板。本机的其他程序理论上也能连上它，所以面板浏览器用的是单独的配置目录，和你平时的 Edge 分开。

## 和 Syncplay 共存

插件检测到 mpv 是被 Syncplay 启动的，就完全不启动（包括面板）。用 Syncplay 时照旧打开 Syncplay；用新插件时直接打开 mpv。

## 出问题时

- 插件日志：`portable_config\scripts\yiqikan\yiqikan.log`（面板相关的问题也记在这里）。
- 网站只有文字、没有样式时，请查找失败原因（如 `net::ERR_...`）。反馈时只发脱敏后的错误片段，先移除网址参数、个人路径和邀请。请勿上传原始日志。
- 面板不见了：先按 Alt+p 两次（隐藏再显示）。面板现在是独立窗口，任务栏上有它的 Edge 图标；被最小化或被藏起来时插件会自动把它放回 mpv 旁边，mpv 最小化时它跟着隐藏。
- 不要用管理员身份运行 mpv（包括从"以管理员身份运行"的 install.bat 里启动）：那样资源管理器的文件拖不进 mpv，窗口之间的配合也会出怪问题。插件检测到时会提示。
- 面板打不开：确认装了 Edge 或 Chrome；或在配置里写 `panel_browser = 浏览器 exe 的完整路径`。
- 画面提示"找不到 Python"：安装 Python 并勾选 Add to PATH，或写 `python = python.exe 的完整路径`。
- 浏览器扩展连不上：日志在 `%LOCALAPPDATA%\yiqikan\native_host.log`。重新登记：`python register_host.py`，取消登记加 `--remove`。
- 临时关掉插件：配置里 `enabled = no`，或启动 mpv 时加 `--script-opts=yiqikan-enabled=no`。

## 文件说明

```
yiqikan_plugin\
  install.bat                     安装到 mpv
  README.md                       项目首页
  docs\mpv-plugin.md              本说明
  docs\PROTOCOL.md                房间协议
  script-opts\yiqikan.conf        配置模板
  scripts\yiqikan\
    main.lua                      mpv 入口：IPC、拉起伴随程序、按键、聊天和聊天弹幕
    yiqikan_companion.py          伴随程序（由 main.lua 启动）
    yiqikan_server.py             旧版明文服务（仅可信内网）
    panel\                        面板页面和注入到网站的脚本
    native_host.py                浏览器扩展的转发器（由浏览器启动）
    register_host.py              在 Chrome / Edge 登记转发器
    yqk\                          桥的核心、服务器、弹幕；yqk\plugins\ 是插件
  tests\                          测试（不用安装）
```
