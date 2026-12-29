# 桌面窗口程序（Yiqikan.exe）

一个 WinForms 窗口：上面是 WebView2 加载的本地页面（`desktop/app/`），中间嵌一个 mpv（`--wid`）。页面只管界面，播放、片单和房间都交给后端的本机桥，令牌和本地路径留在窗口程序里。

### 组件管理

标准便携包在两窗的 `window.state.components` 返回 true。组件目录固定为当前安装的 `app/`，由宿主管理，不接收网页提供的路径、地址、命令、校验值或注册表键。网页只在用户明确点击后发起写操作。

|命令|参数与结果|
|---|---|
|`window.components`|空对象。按需校验，返回 items、engine、builtin_active、resolver_source 和 task。请勿轮询。|
|`window.component_install`|id 为 mpv、yt-dlp、deno 或 browser。原文件不匹配或浏览器已关联另一份安装时，须经用户确认再附 replace 为 true。|
|`window.component_cancel`|传当前下载的 id。仅在 cancellable 为 true 时可用。|
|`window.component_remove`|只接受 browser，仅撤销本安装的用户级 Chrome 和 Edge 本机桥登记。|
|`window.component_progress`|两窗共享的进度事件。含 id、phase、received、total、cancellable、error、active、restart_required。结束后重新查一次组件列表。|

组件状态包括 installed、missing、mismatch、unsafe，浏览器还有 other。任务按需依次经过 checking、downloading、verifying、activating，登记时为 registering，取消中为 cancelling，终态为 done、failed、cancelled。错误只返回固定 code 和 message。程序更新和组件安装互斥。下载来源、长度及 SHA-256 固定在 ComponentFiles.cs，校验归档和目标文件后在同一目录原子替换。安装解析器或 Deno 后，宿主通过私有请求刷新当前 mpv，下一次打开链接即可使用。外部播放器的能力保持原样。安装内置播放器不更改播放偏好。

**离线安装**　把所需原始发布文件放在 `Yiqikan.exe` 旁的 `offline/` 目录，然后在首启向导或组件页点击安装或确认修复。mpv 使用 `mpv-x86_64-20261210-git-afd386480c.7z`，解析器使用 `yt-dlp.exe`，Deno 使用 `deno-x86_64-pc-windows-msvc.zip`。不要提前解压。优先复用已安装的匹配程序，离线文件及解包程序仍校验固定长度和 SHA-256。离线文件不合规时保留原安装并停止。换成正确文件或移走错误文件再重试。

下载最多尝试 3 次，共用 5 分钟截止时间。30 秒无进展、临时网络中断和 HTTP 408、429、5xx 可重试。服务端要求等待超过 10 秒时结束本轮。取消、校验失败、拒绝的重定向和本地写入错误不会自动重试。失败提示仅包含固定的相对目录与文件名。

浏览器登记会校验便携包文件并创建固定来源的本机桥。用户仍需在浏览器内加载随包的扩展，见 [扩展指南](../../extension/README.md)。

## 构建

只用 Windows 自带的 .NET Framework 4.x C# 编译器，不需要 Visual Studio。源码限 C# 5 语法。

1. 把 WebView2 SDK 里的三个文件放进 `lib/`（不进仓库，版本和来源见 `packaging/THIRD_PARTY.md`）：
   `Microsoft.Web.WebView2.Core.dll`、`Microsoft.Web.WebView2.WinForms.dll`（net462）、x64 的 `WebView2Loader.dll`。
2. `python build.py [输出文件夹]`，默认输出到 `bin/`。

正式便携包由 `packaging/build_desktop.py` 统一生成，它会自己准备 `lib/`。

## 运行

exe 旁边放 `desktop.json`，或用 `--config 文件` 指定。命令行里其余参数当作要打开的文件或网址。

| 键 | 含义 | 默认 |
|---|---|---|
| `ui` | 页面文件夹 | 必填 |
| `page` | 入口页面 | `index.html` |
| `mpv` | mpv.exe | 必填 |
| `mpv_config` | mpv 的配置文件夹，里面要有 `scripts/yiqikan` | 必填 |
| `data` | 日志、片单等数据 | `%LOCALAPPDATA%\yiqikan` |
| `title` | 窗口标题 | 一起看 |

`--debug` 时还会读 `browser_arguments`（例如打开远程调试端口），只给测试用。日志在 `data/desktop.log`。

运行依赖：Windows 10/11 x64、.NET Framework 4.6.2 以上（系统自带）、WebView2 Runtime（Windows 11 自带）。

## 在本机选择播放器

默认使用便携包的 mpv。也可以选择本机安装的 mpv，或用 VLC、MPC-HC、MPC-BE 在外部窗口播放。要在一起看窗口内播放并使用完整同看功能，请选 mpv。mpv.net 和 [PotPlayer](../../docs/POTPLAYER.md) 暂不支持。

需要改选时，请双击便携包里的 **选择播放器.cmd**，也可以在便携包目录运行 `Yiqikan.exe --choose-player`。这个入口只打开系统选择框，保存后退出。再次启动时，宿主会检查已保存的程序。检查失败时，如果包内有 mpv，宿主会在本次运行中改用它。

联网版的 Setup.cmd 可以列出常见安装目录和 PATH 中的候选。桌面端的“选择播放器.cmd”可用系统文件框手动查找。设置页可通过 `window.players` 查询候选和已保存项，本轮尚未接入页面。列出候选不会启动任何程序。Windows 确认框会显示完整路径，请只确认自己信任的程序。文件名和 Windows 可执行文件头不能证明发布者身份。

确认本机 mpv 后，宿主先检查版本，再用临时命名管道读取 `mpv-version`，要求 0.38 或更高版本。检查禁用用户配置和自动加载的脚本，不打开媒体。其他播放器只检查文件。取消、检测失败或保存失败时保留原设置。成功后请退出并重新打开一起看。

选择保存在 `data/player.json`，与联网便携包的安装脚本共用。文件只含 `engine` 和 `path`，采用 UTF-8 编码，最大 8 KiB。请勿公开这个文件。路径必须指向本机磁盘上的普通 Windows 程序，不接受共享路径、设备路径、重解析点、硬链接或备用数据流。改回内置 mpv 会清除这份选择。联网便携包尚未准备内置 mpv 时，请先运行 `Setup.cmd` 并选内置 mpv。

## 页面和窗口怎么说话

页面用 `chrome.webview.postMessage({id, type, payload})` 发请求，收到 `{id, ok, data, error}`；推送是 `{event: true, type, payload}`。`window.*` 由窗口处理，其余已放行的请求转给本机桥（协议见 `docs/BRIDGE_PROTOCOL.md`）。网页不能发送裸 mpv 命令，也不能直接读写本机文件。页面只能来自 `https://ui.yiqikan.example/`（映射到 `ui` 文件夹），不能跳去外部网站、开新窗口、下载文件或申请权限。

| 请求 | 参数 | 作用 |
|---|---|---|
| `window.state` | | 全屏、最大化、最小化，播放器和本机桥是否在线；`role`（现在是 `combined`）、`docked`、`panel_height`、`panel_height_fixed`；`aspect` 是影片显示出来的宽高比，还不知道时为 0 |
| `window.update_auto` | `{enabled: boolean}` | 将自动检查偏好保存到 `window.json`，关闭时取消进行中的检查并移除提示。 |
| `window.open_update` | `{version}` | 只接受当前通知中已核实的标签。宿主拼接本项目固定的 GitHub 发布页地址，交由系统浏览器打开。 |
| `window.update_start` | `{version, install?}` | 下载已通知版本。默认备份完成后等待确认。仅当用户明确要求“更新并重启”时传 `install: true`，校验和备份成功后自动交接。 |
| `window.update_install` | `{version}` | 只在同版本 `ready` 时可用。确认更新并正常退出。 |
| `window.update_cancel` | `{}` | 取消下载、准备或等待确认。进入安装后不可取消。 |
| `window.players` | `{}` | 返回已保存的引擎 `saved`、当前引擎 `active`、内置 mpv 是否可用 `bundled`、是否正在用内置 mpv `builtin_active`、是否回退 `fallback` 和 `candidates`。候选只含 `{id, engine, label, source, supported, selected}`，标识仅当次启动有效。 |
| `window.choose_player` | `{choice}` | 只接受 `bundled`、`browse` 或候选标识。等待系统选择和确认，返回 `{saved, cancelled, restart_required, engine?}`。页面不能传路径或命令行参数。 |
| `window.video` | `{x, y, width, height, dpr, visible, holes?, cover?, drop_blocked?, reason?}` | 画面放到这个 CSS 像素矩形里；`holes` 是要从画面上挖掉、露出网页的圆角矩形。`cover: true` 整块挖空（mpv 照常播放，先在原处挖空再挪）；明确写 `cover: false` 时等 mpv 在新位置画好、露出来上屏后才返回，过渡收尾用。不带 `cover` 的普通摆放马上返回。画面尺寸变化写进 `desktop.log`，原因取 `reason` |
| `window.snapshot` | `{max_width?: 960}` | 截播放器窗口当前的样子，返回 `{url: "data:image/jpeg;base64,…", width, height}`，只在内存里。整块挖空期间给挖空那一刻的画面；没画面或整张一个颜色时返回 `NO_VIDEO` |
| `window.hall` | `{on, dpr?}` | 在整个窗口最上面贴一张透明网页（`hall.html`），或揭下来。返回 `{layer, fresh}`：`layer` 为假表示系统贴不了，页面改画在自己那一页；`fresh` 表示网页是新开的。`dpr` 跟着页面走。揭下 60 秒没人再用就关掉。它不收鼠标键盘，也不能给宿主发消息 |
| `window.light` | | 画面现在的颜色，缩成 12×5 格，返回 `{rgb: [180 个 0–255 的数]}`，从左上开始一行一行排，每格红绿蓝。没画面、画面被整块挖空或窗口被挡住时返回 `null`。图不落盘也不外传 |
| `window.track` | `{on, cursor?}` | 开始或停止报告画面上的鼠标，返回当前位置 `{x, y}`（按窗口客户区折算的 0~1，可能在外面）。`cursor: false` 时画面上不显示箭头 |
| `window.wide` | `{on}` | 切换宽屏，最大化时默认进入宽屏 |
| `window.pip` | `{on}` | 进入或还原置顶小窗，继续使用同一播放器 |
| `window.fullscreen` | `{on}` | 进出全屏 |
| `window.open_files` | `{mode: "play" 或 "queue"}` | 弹出选文件对话框；返回 `{opened, added}` 或 `{cancelled: true}` |
| `window.open_library` | `{}` | 打开原生 WebDAV 连接窗口，返回根目录第一页或 `{cancelled:true}`。站点、地址、凭据仅由本机窗口处理，不提供网页读写接口。 |
| `window.open_audio` | `{}` | 需要 `audio_file` 能力和已就绪的影片。选择一份本地配音并切换到这条音轨，返回 `{audio:true}`。选取期间换片或重新连接，须重新选择。 |
| `window.open_playlist` | `{}` | 需要 `playlist_import` 能力。选一份本地 M3U 或 M3U8，按原顺序追加到我的片单，返回 `{playlist:true,cancelled:false,added,duplicates,total,rev}`。不自动开播。 |
| `control.screenshot` | `{}` 或 `{clipboard:true,save?:bool}` | 需要 `screenshot` 能力。默认保存视频帧，返回 `{filename}`，不含目录。另有 `window.state.screenshot_clipboard === true` 时可复制原 PNG 和位图。只复制返回 `{clipboard:true}`，失败报 `CLIPBOARD_FAILED`。加 `save:true` 同时保留文件，返回 `{filename,clipboard}`，复制失败时为 `false`。网页不能指定文件名、路径或剪贴板内容。 |
| `control.loudness` | `{entry,enabled?:bool}` | 需要 `loudness` 能力。由本机 mpv 单独切换夜间均衡，返回 `{entry,enabled}`。不接受自定义滤镜。 |
| `window.open_substitute` | `{room_session, room_item_id}`，两项都用字符串 | 为房间当前缺失影片选择一部本机视频。宿主把所选路径直接交给本机同步插件，网页不能传路径或直接调用 `room.substitute` / `substitute`。确认返回 `{substitute: true}`，等待播放状态就绪。取消返回 `{cancelled: true}` |
| `window.save_text` | `{text}`，来自 `bookmark.export` 的 `markdown` | 用系统保存框另存 UTF-8 票根，默认文件名 `Yiqikan.md`，上限 64 KiB。只允许本机普通 `.md` 文档，替换已有文档前需确认。只返回 `{saved, cancelled}` |
| `window.open_replay` | `{entry, offset?}` | 选择一份 `.yqk-replay.json` 票根。`offset` 按秒计，范围为 ±600。成功时返回 `{entry, rev, loaded, offset, count, quizzes, reactions, cancelled: false}`，取消只返回 `{cancelled: true}`。 |
| `window.save_replay` | `{entry, mode: "create", events?, include_bookmarks?, include_notes?}` 或 `{entry, mode: "receipt", rev}` | 另存分享票根或自己的回执，默认文件名 `Yiqikan.yqk-replay.json`。成功返回 `{saved: true, cancelled: false, count}`，取消返回 `{saved: false, cancelled: true}`。 |
| `window.open_list` | `{}` | 从系统文件框打开一份 `.yqk-list.json`，仅返回预览 `{cancelled: false, token, count, items: [{index, title, url}]}`。取消返回 `{cancelled: true}`。 |
| `window.save_list` | `{ids?: string[]}` | 将个人片单中选定的公开视频另存为 UTF-8 文档，默认文件名 `Yiqikan.yqk-list.json`。成功返回 `{saved: true, cancelled: false, count, skipped}`，取消返回 `{saved: false, cancelled: true}`。 |
| `window.drop` | `{mode, to?, entry?, room_session?}`，附带拖进来的 File 对象 | 宿主从系统附件取路径。`to` 是片单里的零基插入位置。单个目录用 `mode:"folder"`，返回 `{folder:true,cancelled:false,added,duplicates,total,rev}`。其他落点的单目录也只追加个人片单。混拖多个目录或目录和文件时整批拒绝。 |
| `window.compact` | `{on, height?}` | 收成面板或展开播放器。`height` 只是面板默认高度，用户拖过面板边框后不再生效 |
| `window.panel_move` / `window.panel_resize` | `{edge?: "bottom" 或 "top"}` | 按住页面上的标题区或拖动条时调用，交给系统移动窗口或拖边框 |
| `window.layout_reset` | | 忘掉记下的播放器大小和面板高度 |
| `window.networks` | | 建房时可选的本机网络 |

| 推送 | 内容 |
|---|---|
| `window.state` | 同上，有变化就推 |
| `window.pointer` | `{active,inside,x,y,top,bottom,left,right}`，仅给放映窗。坐标按整个播放器客户区归一化，左上角为原点。停 2.5 秒后保留坐标，活动与四边标志清零。移出或被遮挡时坐标为 `null`。 |
| `window.update_progress` | 两窗共享的更新状态，与 `window.state.updates` 一致。 |
| `window.gesture` | `{kind, x, y, shift, ctrl, step?}`，画面上的鼠标动作。`kind` 为 `down`（左键一按下就报，后面照样认下面几种）、`up`（左键松开或失去捕获，拖动之后也报，排在 `tap` 和 `hold_end` 前面）、`right_down` / `right_up`（右键按下、松开或失去捕获）、`middle`（中键）、`tap`（单击）、`double`（双击）、`hold_start` / `hold_end`（按住 350 毫秒起算，松开或失去捕获时结束）、`wheel`（每格一次，`step` 为 ±1）。`x`、`y` 是按画面宽高折算的 0~1 位置。窗口只报告动作，做什么由页面决定，所以锁定、左右半边区分都在页面里 |
| `window.track` | `{x, y}`，`window.track` 打开时或按着右键时鼠标动到了哪里，只推给放映窗页，每秒最多一百多次 |
| `window.key` | `{key: "chat"}`，播放器有焦点时按了回车；键盘焦点始终归页面 |
| `window.drag` | `{active}`，有东西拖到画面上时为 `true`：画面整块挖空，之后的拖放落到页面上，页面照常处理 HTML5 拖放并用 `window.drop` 交文件。文件和网页链接都算。松手后留 0.4 秒等网页处理完拖放，拖出窗口或收到 `window.drop` 时马上恢复画面并推 `false`。快速松手时也按画面左侧播放、右侧入队处理。锁定或打开抽屉时，页面发送 `drop_blocked: true` 禁用原生拖放 |

画面上的鼠标：mpv 的子窗口会被禁用，系统把鼠标交给承载画面的控件，由窗口程序识别手势后推给页面，mpv 自己不再响应鼠标。光标停 2.5 秒自动隐藏，一动就出来。

最小示例在 `demo/`：`host-client.js` 包装成 `client.request(type, payload)` 和 `client.onEvent(fn)`，`demo.js` 演示画面跟随占位元素。

## 常用私有片库

在「临时连接 / 新建站点」中填别名和 WebDAV 目录地址，选好网络许可后点「保存」。选择已有站点可更新，点两次「删除站点」只清除本机收藏。只有点击「连接片库」才会联网。地址或别名里请勿填写个人账号、密码或分享令牌。私网访问和明文 HTTP 分别授权，修改地址会清空账号、密码和两项许可。

本机 `data/library-sites.json` 是按顺序排列的数组，最多 32 项，共 128 KiB。每项只有 `alias`、`url`、`allow_private`、`allow_http` 四个字段。站点地址可能带有私有目录，请勿分享此文件。收藏不进个人资料导出，网页不能读写。写入时检查其他实例的修改，原子替换。文件损坏时保留原件，仍可临时连接。

登录成功后，本次运行内选回相同别名和地址只需再填密码。退出程序后要重新填写账号和密码。免登录站点两栏都可留空。连接边界见[私有片库协议](../../docs/BRIDGE_PROTOCOL.md#私有片库)。

## 公开片单

个人片单中选定 1 至 200 个不重复的条目 ID，或省略 `ids` 请求整份片单。只导出本机桥验证通过的公开播放页网址和标题。`skipped` 是跳过的条目数，包括本地文件、敏感链接和重复视频。提交空 ID 列表会报错，不会改为导出全部。结果须为 1 至 200 项、最多 64 KiB 的 UTF-8 JSON。请在分享前核对文件内容。

打开片单只生成预览，不入队、不播放。界面用纯文本呈现标题，用户确认后以 `queue.public.add {token, indices}` 把预览中选中的条目加入个人片单。序号从 1 开始，按预览顺序加入。`STALE_LIST` 表示连接或预览已失效，须重新选择。`INVALID_LIST` 表示文件不合规范或没有可导出项。

片单和回放票根共用原生文件框及写入保护。网页不得指定路径或直接调用 `queue.public.import`、`queue.public.export`。两个窗口只允许同时打开一个文件框，在用户完成操作前不设置固定超时、不自动重试。

## 本机回放票根

使用当前影片的整数 `entry`。创建票根时，传入自编 `events` 或明确选择 `include_bookmarks: true`，也可同时使用。默认不附加书签备注，只有包含书签时才能开启 `include_notes`。导出回执要传入当前轨道的 `rev`，只保存截至当前进度已解锁的原轨事件和本人的反应。票根是明文 JSON，直接查看文件可以读到答案。播放时由本机桥按时间逐步揭晓，网页收不到整份文件或未到时间的答案。

宿主只接受用户在系统对话框里选择的本机普通文件，拒绝网络盘、链接和设备路径。文件限 64 KiB 以内的 UTF-8 文本，含 1 至 200 个事件。宿主直接将原文交给本机桥校验，导出时由桥生成原文，宿主确认覆盖后在同一目录原子替换。页面不能传入文件路径或原文，也不能直接调用 `replay.import`、`replay.export` 或其别名。取消操作不会创建文件或替换已有票根。

两个窗口共用一个文件框。等待用户操作时应暂停页面请求超时，不要自动重试。`BUSY` 表示另一个文件框尚未关闭。`STALE_MEDIA` 或 `STALE_REPLAY` 表示当前影片、连接或票根版本已变，请刷新状态后让用户重新选择。`INVALID_REPLAY` 表示文件编码、大小或内容不符合规范。

### 本地配音与播放列表

两个窗口的系统选框共用一把锁，取消都返回 `{cancelled:true}`。网页不能直接调用 `control.audio_file` 和 `queue.import_playlist`，也不能用插件别名传入路径。文件路径只取自系统选框或拖放附件，拒绝网络共享、设备路径、符号链接和目录联接。

拖入时可用 `window.drop` 的 `audio` 或 `playlist` 模式，返回值与选框成功时相同。即使落在房间片单，播放列表也只加入我的片单，配音只在本机生效。请单独拖一份文件，混拖整批拒绝。正在播放影片时，拖入 MKA、FLAC、AAC、AC3、Opus、WAV、MP3、OGG、M4A、DTS、EAC3 或 WMA 会切换到这条音轨。没有影片时，普通播放区和个人片单仍可直接播放音频或加入待播。要单独播放音频也可以使用 `window.open_files`。

## 窗口大小

播放器大小和面板高度只在用户拖边框松手时记下，存在数据目录的 `window.json`。收起、展开、贴边被挤小、换屏缩放都不改它。无边框面板最下面 4 px 可以拖高度。每次窗口尺寸变化都会在 `desktop.log` 里写一行原因（收起、展开、用户拖动、最大化、换屏缩放、系统……），排查「窗口自己变大小」时先看这里。双窗便携包在 `desktop.json` 中设置 `"windows": "dual"`，面板和放映窗独立。外部播放器模式仅显示伴侣面板。打包选项见[构建说明](../../packaging/BUILD.md)。

## 进程

mpv 和后端伴随程序放在同一个作业对象里，窗口程序退出或被强制结束时它们一起结束。mpv 意外退出会自动重开，两分钟内最多三次。

## 测试

运行 `python -B desktop/host/tests/test_library_sites.py` 离线检查收藏存储。加 `--screens <输出目录>` 在隔离的非输入桌面检查原生选站、保存、更新、删除和登录隔离，并生成使用示例站点的窗口截图。

编译宿主后，在仓库根目录运行 `python -B acceptance/test_desktop_media_drop.py --dual` 测试双窗口，去掉 `--dual` 测试单窗口。测试使用临时配置、静音音轨和真实 mpv，验证系统选框、拖放附件、截图、换片失效及路径保护。依赖路径可用 `YQK_MPV`、`YQK_CHECK_VIDEO`、`YQK_TEST_BIN` 指定。

在仓库根目录运行 `python -B desktop/host/tests/test_player_choice.py`。测试在临时目录模拟确认、取消和不响应的程序，检查候选发现、参数过滤、保存和超时清理，不会弹出窗口。可用 `YQK_MPV` 指定可信 mpv 的完整路径，默认只使用 `packaging/deps/mpv.exe`，缺少时跳过真机通信检查。

构建时从 `yqk/common.py` 提取 `APP_VERSION` 写入 `desktop.json` 的 `app_version`。`window.state` 携带 `updates: { current, enabled, available }`，无版本信息时为 `null`。正常启动约 12 秒后检查 GitHub 最近的 10 条发布记录，含公开预览版。两个窗口共用一次请求，运行期间每 6 小时检查一次，网络失败时隐藏通知，30 分钟后再试。只比较带有可下载 Windows x64 包的三段式数字标签。无更新时 `available` 为 `null`。调试启动默认不自动联网。

选片和保存都要等待用户在系统窗口中确认。不要给这两个请求设固定的页面超时，也不要自动重试。选片开始时保存当前的 `room_session` 和 `String(current.id)`。确认时若已换片或重连，丢弃旧选择，重新读取房间状态。替代片源仅供当前成员临时跟播。`window.drop` 的 `room` 模式会加入公共片单，不能用于选择替代片源。

在仓库根目录运行 `python -B desktop/host/tests/test_local_files.py`，使用临时目录、回环房间和两个真实 mpv 验证缺片替代及票根保存。加 `--dual` 可从小面板选片，再从放映窗保存票根。测试会短暂打开系统文件框，只向本次测试进程的窗口发送消息。可单独运行 `python -B desktop/host/tests/test_window.py --dispatch` 检查参数和写入保护。

在仓库根目录运行 `python -B desktop/host/tests/test_public_lists.py`，使用隔离存档与系统文件框验证公开片单的筛选、预览、勾选、取消、重复确认和 200 项往返。加 `--dual` 还会检查跨窗互斥和确认。

在仓库根目录运行 `python -B desktop/host/tests/test_replay_files.py`，用临时数据和真实播放器检查导入、创建、回执、取消、剧透保护及文件上限。加 `--dual` 可验证双窗互斥。测试会打开系统文件框，请在空闲桌面上运行。

在宿主目录运行 `python tests/test_window.py --updates` 可离线检查版本及附件筛选。加 `--live` 会用 v0.9.0 作为对照查询 GitHub 并验证通知链接，不打开浏览器。

### 应用内更新与播放器输入

- `updates` 增加 `phase`、`version`、`received`、`total`、`cancellable`、`error`。三个更新请求立即返回状态。进度使用字节，`total=0` 时展示等待。依次经过 `idle → downloading → preparing → ready → installing`，自动交接省略 `ready`。取消经过 `cancelling → cancelled`，失败进入 `failed`。只把用户已确认的版本发回宿主，禁止传 URL、文件、摘要或启动参数。自动检查不会触发下载。
- `UPDATE_BUSY` 表示另一个窗口已开始更新，`UPDATE_STATE` 表示操作已过期，`NOT_FOUND` 表示通知已变化。失败状态的 `error` 可为 `UPDATE_NETWORK`、`UPDATE_TIMEOUT`、`UPDATE_INTEGRITY`、`UPDATE_STORAGE` 或 `UPDATE_FAILED`。存储错误请检查目录权限、可用空间和本机受管文件是否改过。校验未通过时不要绕开校验或自动安装其他来源。
- 宿主只下载本项目对应版本的 Win64 联网包与同名 `.sha256`，核对 GitHub 附件记录和文件摘要。独立更新器复核压缩包、版本、路径与受管清单，检查原件并备份至 `backups/YQK-update-*/Program-before/`。未通过检查时保留当前进程。确认后等原进程退出，逐文件原子替换，失败按逆序还原。安装结果见同级 `update.log`。不替换 `data/`、`media/`、播放器、解析器或未受管文件。程序重启后正常写入自己的运行状态。断电或强制结束更新器时应先核对备份再恢复。
- `python tests/test_update_download.py` 测试下载信任边界，加 `--live` 实际下载公开样包并中途取消一次。`python tests/test_update_worker.py` 在临时目录模拟正常更新、路径异常、文件锁冲突和启动失败。两项离线测试均已纳入宿主验收。
- 播放器启动时优先核验 `app/yt-dlp.exe`，其次检查用户选择的本机 mpv 旁的同名程序。两处都要求普通本机文件和与发行锁定版本一致的 SHA-256。缺少匹配组件时，支持直接播放的视频和 HLS 仍可打开，依赖解析器的网页会提示运行 `Setup.cmd` 后重开。
- 底部感应带取 96 逻辑像素和窗高 25% 中的较小值。顶部、左右各取 56 逻辑像素和对应边长 20% 中的较小值。四角可同时命中相邻两边。播控栏使用 `active && bottom`，有侧边控件时独立处理 `left/right`。

`python tests/test_window.py` 用真 mpv 和真窗口跑自动检查（画面对齐、缩放、全屏、最小化、拒绝越权请求、进程清理等），会短暂弹出测试窗口。加 `--input` 再用真实鼠标键盘操作一遍（包括从另一个小窗口拖文件到画面上），它会等电脑空闲 20 秒才开始。

环境变量：`YQK_MPV` 指定 mpv.exe（默认依次找 `packaging/deps/mpv.exe` 和 PATH），`YQK_SRC` 指定后端源码（默认本仓库）。

已知问题：画面手势改为窗口程序识别后，还要用 `--input` 在真实鼠标下复测双击全屏、长按、滚轮和全屏唤出控制条。高分屏只用 WebView2 的强制缩放模拟过 125%–200%，没在真实多显示器上测。

### Test15 双窗口布局

双窗口版默认面板尺寸为 360 × 680 逻辑像素，单窗口空闲页仍可从 360 × 416 起步。双窗口的用户高度优先于默认高度。点击设置中的「恢复默认尺寸」会清掉已记住的尺寸，普通窗口即时恢复，最大化、全屏和画中画不会被强制退出。

放映窗和面板挂在一起时，按可见边框作为一组放进工作区。分离时先用上次保存的放映窗位置选择显示器，再按该显示器的 DPI 计算尺寸。显示器已移走时回到当前显示器。拖动过程中收到 DPI 改变通知不会覆盖手动记下的尺寸。

展开和收起有约 0.25 秒的过渡（`src/Drawer.cs`）：挂载时放映窗从面板后面滑出、滑回，分离或最大化时原地淡入淡出。滑动的是系统合成的实时缩略图，真窗口这时隐身（`DWMWA_CLOAK`）不动，所以网页和 mpv 不重新排版，影片照常播放。中途再点会从当前位置接着走。系统关闭动画效果时直接显示和隐藏。不要改用 `SetWindowRgn` 裁剪，那样系统会画出老式标题栏和白边。

运行 `python -B desktop/host/tests/test_window.py --placement` 可单独检查多屏与缩放计算。用 `--dual` 检查真实的两扇 WinForms 窗口。这些检查不会修改系统显示设置，也不会移动系统鼠标。

### Test15 本机布局文件

单窗口和双窗口共用 `data/window.json`。拖动结束时只写本实例更改的字段，宽高和坐标各自成对保存。文件读取上限为 64 KiB，无法识别的版本和过大文件保持原状。损坏的 JSON 在首次成功覆盖时备份为 `window.broken-*.json`。保存失败时当前布局仍可用，界面会提醒下次启动可能恢复旧尺寸。运行 `python desktop/host/tests/test_window.py --layout-data` 可在临时目录验证上述行为。
