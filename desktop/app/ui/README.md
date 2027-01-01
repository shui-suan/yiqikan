# 一起看桌面 UI（`desktop/app/ui/`）

桌面正式页面通过 [client.js](../client.js) 与[本机桥](../../../docs/BRIDGE_PROTOCOL.md)和[窗口宿主](../../host/README.md)通信。旧接口说明保留在[历史文档](../../../docs/README.md)中。

## 文件清单
- `market.js` 和 `market.css` 通过现有插件抽屉管理[声明式插件市场](../../../docs/MARKET.md)。静态预览没有真实桌面桥，安装验收使用 `acceptance/test_desktop_market.py`。
  - 按用途分三页，不按「装没装」分。外观一个位置一组（`SHELVES`），格子就是单选，点一下发一次 `market.toggle`，同组原来那款由服务端停用。没装过的先在组下面摆出说明和权限（`offer`），点了「允许并使用」才写入，只发一次 `market.activate`，旧桥没有 `can_activate` 时走 `market.install`。形象是头像网格，用一次 `thumbnails:true` 的列表画完。功能页上面是主界面给的内置开关，下面是装上的功能插件。搜索是第四种视图，列出全部插件。
  - `pull()` 把一个查询的各页取齐再排，正在用的那款才不会落在后面看不见。几次查询的 `revision` 不一致就整页重取。
  - 重画走 `repaint()`：带 `data-keep` 的格子只要包没变就留着原来的节点，只抄新的状态，所以样张不闪、开关会滑过去、焦点不丢。以后加会动的东西，状态写在 `data-state`、`aria-*` 和 `title` 上，别写进格子里面。
  - 每格都用播放器自己的绘制：主题是 `YqkAppearance.theme(格子, 参数)`，进度条是 `YqkSeekbar.sample(格子, true)`，平时只有一张静图，鼠标指着才动。
  - 音效和字幕没有现成的控件可以借，照参数画：`spectrum()` 是一排示意频段（左低音、中人声、右高音，虚线是 `ceiling`），`caption()` 按画面高度的比例摆字，以 720 行为准，和 mpv 一致。都是静图，不碰正在放的声音。`position` 直接存百分数，别乘 100。同名参数在不同类型里范围不同时写进 `LIMITS`。
  - 外观的列表带 `settings:true`，一次拿齐各款参数，格子不用逐个问详情。`audio`、`subtitle` 两类返回 `BAD_REQUEST` 说明是旧后端，那两组就不摆。
  - `.mk-jump` 是跳转标签，在滚动区外面。`follow()` 按滚动位置点亮，刚点过的那个保持亮着，自己再滚才重新认。窗口矮于 480 像素时收起。
  - 消息浮在底边，不挤动列表。做成了的 2.6 秒后收起，出错的留着。
- `library.js` 和 `library.css` 复用侧栏抽屉。点我的片单旁的放大镜或按 Ctrl+F，按标题、站点、状态和来源检索整个个人片单或回收站。排序只影响检索视图，播放、移除和恢复均使用原条目 ID。真实跨页验收使用 `acceptance/test_desktop_library.py`。
- `theme.css`：轻量化视觉令牌，集中管理 `auto`（未播浅纸、播片柔暗）、`light`（浅色）与 `dark`（雾灰轻暗）三档外观及细滚动条变量，兼容 `controls.css` 与 `network.css`。
  - 主色写成小字用 `--yqk-accent-text`，按钮、描边和图标用 `--yqk-accent`。前者在底色和 `--yqk-accent-soft` 上的对比度都不低于 4.5，任何主题色相都一样，`acceptance/desktop-ui.cjs` 里有检查。
  - 票夹、散场墙和路线图有自己的纸面颜色。`auto` 下播放窗变暗时它们还是亮纸面，主色、小字和危险色跟着纸走。新加这类整屏纸面时，把选择器补进 `theme.css` 和 `appearance.css` 末尾那两条规则。
- `ui.css`：单一空间骨架样式，同时支持一体化窗口（`role="combined"`）与独立播放器/控制面板双窗口（`role="player"` / `role="panel"`），包含精准插入线、底部隐身回收站投放条、偏好设置与独立回收站抽屉。
- `controls.js` & `controls.css`：播控栏浮动工具（一级点击静音 + 悬停音量滑条、个人/房间双倍速分段切换、双向追赶/领先等待、按需双进度条与冷蓝个人态、画质/亮度/弹幕、`Shift+←/→` 个人微调）。
- 直播：`playback.live` 为真时外壳加 `is-live`，播控栏写 `data-live`（`on`、`paused`、`linking`、`over`），样式据此收起时间、快进快退、倍速和两条进度，换成一条亮着的线，高度不变。`renderLive()` 只看本机这一路，不看房间的 `ui.playback.live`，也不要用顶层的 `mode: "live"`（那是桥已连接的意思）。直播之后只要还在加载就停在「正在连接」，新画面出来再决定换不换回点播，因为暂停久了或断流后后端会自己重开。「回到最新」发 `control.live_edge`，不带 `scope`。
- `motion.js`：一次性的界面动效（`enter` 淡入、`swap` 包住重绘后让条目和标签底色从旧位置滑到新位置、`collapse` 收行、`pop` 图标轻弹），跟随系统的“减少动态效果”。浮在视频上的方框和 `#video-slot` 的祖先节点只能淡入，不能位移，否则宿主会按移动中的位置挖洞。样式里写 `animation` 用 `--yqk-curve` / `--yqk-curve-out`，`--yqk-ease*` 自带时长，只能用于 `transition`。
- `appearance.js` 和 `appearance.css`：声明式外观的共用入口，检查数字范围后写入 CSS 变量，并提供主题配色。主题由 `appearance.updated { theme }` 或快照字段 `appearance.theme` 给出，为 `null` 时用默认配色。`theme` 必须同时包含四个数字：`hue`（0–360，强调色）、`vivid`（0–1，鲜艳程度）、`base`（0–360，底色）、`wash`（0–1，底色浓度，0 为默认底色）。明度写在样式里，深浅两套自动换算，任何色相都保证文字可读。两个窗口都会换色，跟随主题的进度条也一起变。事件和快照都带齐 `seekbar`、`wavebar`、`theme` 三项。未启用的传 `null`，使另一扇窗口可以清除旧样式。
- `seekbar.js` 和 `seekbar.css`：进度条悬停时间和画面预览（房间内标明「仅自己 / 全房间」）、跳转残影、卡顿提醒和可替换的外观。外观由事件 `appearance.updated { seekbar }` 或快照字段 `appearance.seekbar` 给出，两种进度条外观都为 `null` 时用默认样式。`seekbar` 必须同时包含六个数字：`hue`、`mine`（0–360，主色和个人条色相）、`tint`（0–1，0 为主题色）、`height`（4–10 像素，展开高度）、`slant`（0–45 度）、`trail`（0–1.5 秒，0 为关闭残影）。缺项或类型不对时整体忽略，超出范围的收到边界。只作用于播控栏的两条进度条，音量、亮度滑条不变。鼠标离进度条 12px 以内时加 `.is-near` 先展开，指到条上时加 `.is-aimed`，用竖线和一段底色标出会跳到哪，各种外观都一样。`YqkSeekbar.paint(el, values)` 也用来画插件详情里的预览，安装前就能看到效果，拖动参数时同步变化，不影响正在播放的窗口。`playback.buffered_until` 只画在自己的进度条上，为 `null` 时不画。
- 悬停和拖动时，先显示目标时间。指针停在同一秒约 100 毫秒后，通过 [`playback.preview`](../../../docs/BRIDGE_PROTOCOL.md) 请求该秒的画面。同时只发一个请求。缩略图加载成功后更新原生视频区域，移开、失焦或切片后立即恢复。所有进度条皮肤共用同一个提示框。
- `wave.js`：波浪进度条，两股丝线绞着起伏，是另一种进度条外观，由 `appearance.updated { wavebar }` 或快照字段 `appearance.wavebar` 给出。`wavebar` 必须同时包含七个数字：`hue`、`mine`（0–360）、`tint`（0–1）、`sway`（0–1，起伏幅度）、`speed`（0.2–2.5，流动速度）、`tangle`（0–1，缭乱程度，多出几股散丝）、`trail`（0–1.5 秒）。和 `seekbar` 同时给出时以 `wavebar` 为准。往回跳，失去的一段变红再收走；往前跳，新增的一段先发亮；卡住缓冲时整条泛红，直到恢复。它是界面里唯一持续运动的装饰：只在看得见并且正在播放（或刚跳转、正在缓冲、鼠标靠近）时画，约 40 帧，暂停稳定后不再逐帧绘制。重复的播放心跳不会重画，缓冲、尺寸或另一条轨道的位置改变时仍会更新。减少动态效果时只画静止的波形。画布铺在进度条原有的 27px 里，不接收鼠标，点击、拖动和键盘仍由滑条处理。`YqkSeekbar.sample(box)` 给插件详情画样张，两种进度条通用：`paint(kind, values)` 换参数，`jump()` 试跳转，离开详情时调用 `destroy()`。
- `sleep.js`：睡前定时的弹层内容和按钮上的短字。`YqkSleep.create({ st, client, got, redraw })` 返回 `{ label, tip, html, tick, act, own, shape, typing, clear }`。时间由后端走，这里不自己计时，也不发暂停和音量命令。初值是快照的 `sleep`，之后听 `sleep.updated`，没有这个字段就不显示入口。每次设置都带 `rev`，收到 `STALE_TIMER` 只换成最新状态并提示，不替用户重发。`shape()` 变了才重画，走秒只改数字。自定分钟数和「慢慢变轻」记在 `localStorage` 的 `yqk.sleep`。
- `marks.js`：书签弹层、进度条上的小旗和票根。`YqkMarks.create({ st, client, track, fmt, icon, notice, showToast, placed, shown })` 返回 `{ watch, open, close, click, quick, near, typing, submit, undo, updated, on, destroy }`。读写都走 `bookmark.*`，只认 `playback.entry` 那一部。每次播放状态更新叫一次 `watch()`，换片才重新读。直播、没有片长、小面板和不认识 `bookmark.list` 的旧后端都不显示入口。开始写备注就停在那一刻，提交时把 `pos` 带上，直接点按钮或按 `B` 则不带，由后端现取。后端没有修改请求，改备注是先加新的再删旧的。收到 `bookmark.updated` 重新读，内容没变不重画。小旗画在 `.yqk-seek-track-box` 里，位置和滑块用同一套换算，不接收点击。`near()` 给 `seekbar.js` 的悬停提示补上附近书签的备注。票根照着后端给的 Markdown 逐行画，复制和保存的也是那段原文，不发到房间。保存走宿主的 `window.save_text { text }`，保存窗口由宿主打开，网页拿不到路径，取消返回 `{ saved: false, cancelled: true }`。窗口开着时不设超时，也不重发。
- `align.js`：片源校准页。`YqkAlign.create({ st, client, notice, showToast })` 由 `controls.js` 放进弹幕、字幕、音轨、校准这组页签。偏移只认后端的 `source_offset`，操作都走 `room.source_offset`。连点的加减合成一次发。`BUSY` 出现在偏移生效之前，所以加减会等一等再发，最多三次，其他错误不重发。`chip()` 是同步状态旁的小标，放映厅里同看时跟着状态移到顶栏。缺片选片在 `ui.js` 的 `pickSubstitute()`，只传会话和条目编号。
- `engine.js`：选播放器。`YqkEngine.create({ st, client, icon, esc, showToast, redraw })`。`can(能力名)` 按快照里的 `player.capabilities` 判断，旧宿主没有这份信息就都算有。偏好设置打开时查一次 `window.players`，选择走 `window.choose_player`，只传列表里的编号，网页拿不到程序路径。`st.companion` 为真表示画面在外部播放器的窗口里：没有放映窗，进度条和书签、校准、定时的弹层都在小面板里，见 `ui.js` 的 `coSeek` 和 `controls.js` 的 `co()`。
- `series.js`：选集页，也用来挑公开片单文件里的影片。点了「选集」才发 `series.resolve`，换链接或关掉后晚到的结果不要。加入房间用的是读目录那一刻的 `room_session`，房间变了就收起按钮。
- `ballot.js`：投票选片。`st.room.ballot` 为空就没有入口。点了只发一次请求，票数等房间状态回来，2.5 秒没动静就恢复按钮。塞片前把 B 站和 YouTube 链接收拾成后端认的标准网址。
- `library.js`：片单搜索。`labels` 和 `lists` 分别按 `queue_labels`、`public_lists` 两项能力打开，旧宿主保持原样。整理时一次最多 200 部，标签每 50 部发一批，片单变了就停下重读。
- `langs.js`：偏好设置里的默认语言。读写都走 `control.track_preferences`，页面不记每部片子的选择。
- `replay.js`：陪看票。到没到点、答案是什么都由后端按进度送来，页面只画 `replay.cue` 和 `replay.updated`，文字一律用 `textContent`。旧的 `rev` 丢掉，倒回去会重新出现。换片前 `hold()` 提醒一次。放映厅里由 `hall.js` 的 `ghost()` 多摆一位半透明的小人，说得完就不出卡片。
- `jump.js`：跳片头和撤销。跳转成功后叫 `seeked(from, to)`，不到 15 秒的不提示。能不能撤、剩几秒都问 `control.seek_state`，页面不自己记位置。
- `episode.js`：下一集。自己看本机影片时，每部片子只用 `control.next_episode` 问一次，有就在播控上露出 `#yqk-btn-next`，点了才带着凭据去放。跟着房间、直播时不问。`STALE_MEDIA` 只重新问，不替人再点。放完的那句提示只在看得见的窗口说，换了片就收。
- `tune.js`：画面、声音早晚、逐帧和循环，还有截图、夜里小声看、加载本机音轨。每一样按 `player.capabilities` 单独决定摆不摆，声音那几块读不到就整块拿掉。复制截图还要看 `st.shotClipboard`，没有就只剩「存成图片」。
- `nitro.js`：默契加速。按下时记住会话、条目和轮次，每 500 毫秒续一次，松手、失焦、换轮次只发一次 `false`，出错不重试。
- `netcheck.js`：连接诊断。弹层开着才每秒问一次，复制的只有后端给的 `text`。
- `updater.js`：应用内更新的弹层，右下角的更新按钮也从这里取进度。只发 `window.update_start`、`window.update_install`、`window.update_cancel`，进度听 `window.update_progress`。失败只说原因，重试由用户点。`st.updates` 里没有 `phase` 是旧宿主，照旧打开发布页。
- `parts.js`：插件市场的「组件」页，`window.state.components` 为真才有。打开时查一次 `window.components`，之后只听 `window.component_progress`，不轮询。要替换已有文件时先在原地问一句，确认了才带 `replace: true`。
- `metro.js` 和 `metro.css`：今晚专线，盖在画面上的地铁线路图，只在房间里有，走 `room.coop` 和 `coop_signal`。`YqkMetro.create({ … })` 返回的几样这样用：`strip(wide)` 是入口（成员下面那一整条，或片单标题旁的小按钮）；`changed()` 在房间、片单或播放有变化时叫一声；`signal(d)` 收别人的荧光笔和提醒；`press(op, id)` 接 `data-act="metro-…"`；`visible` 和 `tonight()` 给散场小票用。
  - 站数、票数、扳到哪边、抽中谁都以后端为准。写操作带当前的 `round`，发一次就等新状态，2.5 秒没动静恢复按钮，`STALE_*` 一律不补发。`result` 早就在手里，道岔没停稳之前不把片名写出来。
  - 只有画面所在的那一页来演和推进（`drives()`），另一页点了入口就用 `localStorage` 的 `yqk.metro.call` 叫它打开。放映窗收着、什么都没在放时才在面板里开。
  - 房主那一页负责换片：`path` 里定了就发一次 `room.select`，等房间的钟换了新的 `rev`、新影片真的就绪，再替房间按一次播放。`room.select` 之后房间总是停着的，太早按会被旧的 `rev` 挡掉。
  - `sketch()` 排草图：先把同一个人加的、同一部剧的影片排成队，每个路口从各队的头上各取一部，所以谁的先后都不打乱。`chart()` 把每站摆到坐标上。两个都是纯函数，网页检查直接拿来跑随机片单。
  - 整张图画在一张画布上，每帧脚本约 0.15 毫秒。键盘和读屏用 `.mt-read` 里看不见的替身按钮，位置跟着镜头走。镜头要给底下的按钮留地方，底栏的高度在按钮换了或窗口变了时才重新量。心跳不能打断正在演的那一段（`acting`）。
- `kit.js` 和 `covers.js` 为今晚专线和打光选片共用。按房间会话和条目 ID 经 `queue.poster` 取图，仅接收本机桥返回的 JPEG 数据。等图或无图时按片名排版，换房后丢弃旧缓存和迟到的回复。
- `ending.js` 和 `ending.css`：放完以后右下角的小卡，由有画面的那个窗口摆。自动连播的几秒由播放端数（`playback.ending_next`），页面只显示和发 `control.auto_next`，不自己切片。播完收起的三秒由界面数，两个窗口用 `localStorage` 的 `yqk.ending.keep` 对齐「留在这部」。同文件夹的下一集、房间里能玩的几样也在卡上，别处不再另弹提示。
- 大画面收起时由 `ui.js` 的 `cinema.fade` 垫一块幕布，取一张影片现在的样子慢慢淡回去。
- `social.js` 和 `social.css`：散场短评（`room.afterglow`）和观影接龙（`room.chain`）。房间推来的只有人数和轮到谁，写了什么、接了哪些在界面开着时用 `get` 另取，换轮、换房后迟到的回复不用。`glowStrip()`、`chainStrip()`、`doneStrip()` 是成员下面的入口，`press(op, id)` 接 `data-act="social-…"`。专线和打光一开它就让位。
- `presence.js` 和 `presence.css`：朋友那边怎么了。`read(成员, 是不是网上的片子)` 把一个人现在的样子翻成几个字，成员列表、顶栏、椅背名牌都用它，说法才一致。新字段 `activity`、`lag_s` 有就用，没有照旧看 `status`。画面左上角那一条只在朋友卡住 1.5 秒以上时出来，坐在放映厅里不出。
- `pulse.js` 和 `pulse.css`：心跳（`room.pulse`，按键 E）。`stage` 只管画，平时在透明层 `hall.html` 里，没坐进放映厅时由 `hall.lend` 临时把透明层叫起来，4 秒没人用就还回去。光贴着画面的边跑，不进中间。一次同频算不算数、第几次以房间服务器为准。
- `diary.js` 和 `diary.css`：票夹（`diary.*`）。列表里只有票面，短评、接龙、专线点开一张才去要，海报一张张要。从哪个窗口点开就在哪个窗口看，窄于 620 像素换成小面板的排法。有剧照的票，票根和集数的颜色从剧照里取，只取色相和浓淡，明度由样式定，白字总看得清。播放端没有 `diary` 能力时没有入口。
- 大画面里的小人统一用 `hall.figure(人)` 取图：自己做的、市场里的形象由形象柜（`hall-closet.js`）取来，没到或取不到就用自带的。`kit.js` 的 `bounds`、`fit`、`bust` 负责量身高、定倍数和露脸，不要直接按格子大小画。
- 形象画多大只有一处说了算：`hall-sprites.js` 的 `figure`（量身高）、`fine`（站着 57 格以上算细形象）和 `snap`。48 格一档的一律整数倍。细形象站成 45 格那么高，差不到一成就取整数倍，差多了照准的来。这时先按整数倍放大一份，再整张缩下去（`source`、`stamp`，舞台里是 `blit`），每个点才一样大，接缝也不露。`acceptance/hall-figures.cjs` 看着这条规矩。
- `spot.js`、`spot-light.js` 和 `spot.css` 负责打光选片。聚光灯用 WebGL2 绘制，设备不支持时切换到 Canvas 2D。光绘和邀请走临时信号，只有本人接受邀请才改变自己的选择。两个窗口都按服务器的结果和剩余时间揭晓，片尾由负责放映的一页推进。
- `nearby.js` 控制局域网和组网的发现选项、临时加入码及扫描结果。`vault.js` 管理私有片库浏览、播放、占位分享、匹配和断开。两者共用 `remote.css`。连接凭据只在宿主原生对话框输入。
- 每秒一次的进度更新只走 `controls.js` 的 `tick()`，跟着进度变的字要放在那里，`update()` 不会每秒都跑。
- 音轨和字幕时间在 `controls.js` 的弹层里。打开弹幕、字幕、音轨这组菜单时才查 `control.audio_tracks`，不到两条不显示。字幕时间只在 `can_delay` 为真时出现，每按一下按顺序发一次 `step`，以后端返回的 `delay` 为准。第二条字幕（「放上方」）走 `control.secondary_subtitle`，后端回的是整份状态，直接拿来重画；弹幕占着时说明原因，不替用户停弹幕。
- `keys.js`：快捷键和手势速查，只有一张表和小图，不监听按键。`YqkKeys.html({ seats, single, seekStep })`（`seekStep` 为 3、5、10 或 15 秒，默认 5 秒） 给出内容，放映窗里由 `controls.js` 的弹层显示（`tools.show("keys")`，摆在画面正中并挖孔），面板里是抽屉 `keys`。改了快捷键要同时改这张表。
- 下拉框在 `ui.css` 末尾统一：面板里用可定制的 `appearance: base-select`，列表跟着主题走。放映窗里列表会被原生画面盖住，保留系统自带的。列表展开时按键归它，`ui.js` 不再处理。
- `explode.js`、`explode-fx.js` 和 `explode.css`：中键拆解。`YqkExplode.mount({ shell, slot, st, client, motion, icon, avatar, snapshot, screens, go, changed })` 返回 `{ active, toggle(x, y, edit), abort(), destroy() }`。拆开时照原层级抄一份副本，拆成散件悬在四周，中间排出 `screens()` 给的卡片。怎么拆由 `explode-fx.js` 里的特效决定，现有爆炸、斩击、碎屏、黑洞、扫描、翻牌六种。有 `cut` 的特效按多边形切，每块只抄露得出来的部分，其余按控件拆成至多约 60 件。`part`、`twin`、`card`、`marks` 分别给出散件、背面或线框、卡片和光效的关键帧，第一帧必须是原样，收场时全部倒放，全程不超过 1.2 秒。力量感靠节奏：先收一下，命中时停一拍，再一下子冲出去，卡片落地要砸。不要整片的闪光，忽然一亮很突兀。`hits` 写命中的时刻、力度和方向，由 `quake` 合成整个场景的震动。`bits` 是火花和碎屑，位置只由时间算出，画在一张画布上，倒放时会自己飞回去。启动 2.5 秒后 `warm` 在角落几个像素里把各种光效先画一遍，免得头一次拆开时显卡现编绘制程序而卡顿。加一种特效只要在 `EFFECTS` 里添一项。选择存在 `localStorage["yqk.boom.fx"]`，`random` 每次换一种。卡片落定后会取消入场动画，字平放在整像素上，卡片及其父级不能再带 3D、缩放或循环动画，否则字会糊。漂浮和视差只给散件和卡片背后的底板。真正的界面不位移，只设 `inert`。视频先取一张静帧，副本画好一帧后才用 `client.setVideoCover(true)` 盖住原生窗口，收场后再露出来。选同一扇窗口的界面时，先切好底下的真界面，再从卡片的位置开洞放大到整窗。`side` 不为 `undefined` 表示界面在另一扇窗口，卡片朝那边飞出，当前窗口拼回原样。放映窗通过 `window.go { to }` 请宿主叫出面板，宿主把 `window.go` 事件转给面板页，由 `ui.go(id)` 切过去。画面上的中键由宿主以 `window.gesture { kind: "middle" }` 传来。锁定、画中画、拖放、断线和收起窗口时不拆或立即收场。减少动态效果时没有散件，卡片直接出现。用户自选的卡片和顺序存在 `localStorage["yqk.boom"]`，格式为 `{ order, on }`，由各窗口共用。`screens()` 给出全部能放的卡片：`extra` 表示默认不显示，`when` 是现在不能用的原因。拆开后点「自定义」，或从「偏好设置 → 中键切换界面」进入，可以加减、拖动排序或用 `Shift+←/→` 移动，至少保留一张。
- `hall.js`、`hall-stage.js`、`hall-cast.js`、`hall.css` 和上一级的 `hall.html`：放映厅，分成「想」和「画」两半。
  - `hall.js` 是放映页里的脑子：`YqkHall.mount({ shell, stage, slot, deck, st, client, call, snapshot, playing, loading, flipping, showToast, gesture, openMenu })` 决定谁坐哪、灯和幕布、鼠标键盘，返回 `{ event, key, update, menu, bind, act, setView, hide, view, choice, destroy }`。坐后排只是给 `#video-slot` 设外边距，影片仍由 mpv 画，不碰播放和同步。选择和形象存在 `localStorage["yqk.hall"]`，两扇窗口共用。
  - `hall-stage.js` 是舞台：`YqkStage.mount(box, { report })` 只听 `tell({ t, … })` 里的消息来画，自己不拿任何状态。正式版里它跑在 `hall.html`，由宿主贴在画面上面，和放映页用 `BroadcastChannel("yqk.hall")` 说话，谁先打开都行（`who` / `hello`），网页重开后会补发当前状态。没有透明层时画在本页最上面，两边是同一份代码。
  - 手都单独飘着，不连胳膊，图在 `hall-pixel.js` 的 `HANDS`，颜色取自 `YqkCast.paint`，画的时候用 `relight` 跟着银幕光变。按住 `Q`：银幕上发 `point`；坐后排时光点到了座位上，`hall.js` 的 `lure()` 改发 `lure`，舞台里的 `hunt()` 让小人来扑，停在头上就画一只悬着的手。逗朋友时每 1.6 秒向房间发一次动作 `tease`，对方舞台自己画红点。
  - `hall-cast.js` 是演员：八种形象、动作和道具都用画布现画，没有图片素材。加一个动作，在 `ACTS` 里写 `run(t, p, c)`，按时间改姿势 `p`，返回表情。要能从背后看清，手和道具得露在头外面，或者转过身来。`pose(id, look, px, near)` 画一张小图。
  - 像素画风是默认画风，分在四个文件里。`hall-doll.js` 按配方画出整张行走图，`hall-sprites.js` 解码 PNG 并画各处的小图，`hall-pixel.js` 画墙、幕布、沙发、小人和粒子，`hall-closet.js` 是衣柜和捏人。所有东西先落在画格上，一格等于整数个屏幕像素，不旋转，也不用半透明（只有细形象的边、浮尘和幕布落在墙上的影子例外），明暗按银幕的颜色逐点算。动作的换格顺序写在 `hall-pixel.js` 的 `PLAY` 里，市场预览直接用它。像素工坊是单个离线网页，里面有一份相同的 `POSES`，要改就两边一起改，`acceptance/avatar-market.cjs` 会逐帧比对。形象图的规格见 [AVATAR.md](../../../docs/AVATAR.md)。
  - 布景（墙、幕布、木框、台口、地毯、座椅、台灯、盆栽）用细一档的格子，由 `YqkPixel.grain(P)` 定，一格 Q 个屏幕像素，和高清小人身上的点差不多大；窗口小到 P 为 1、2 时两种一样大。`backdrop().layout(w, h, pic, span, z)` 和 `seat(w, me, z)` 里的长度都是布景的格，`z` 是一个画格合几格，凡是要跟小人、灯带对齐的尺寸写成「画格数 × z」。墙纸、地毯、台灯、盆栽和帘头各自只画一小张，铺开或贴上去，窗口缩放时重搭一次约 4 到 10 毫秒。幕布收拢时只画几道大褶，拉开后每道散成三道；先定每个点是第几档红，再按当行的光查表上色。收好的幕布、木框和帘头都不许压到银幕上，合上时必须盖满，`acceptance/hall-scene.cjs` 看着。
  - 暖光是像素画风的可选氛围，菜单里一个开关，存在本机 `yqk.hall` 的 `warm`，默认开，随 `scene` 消息告诉舞台。三样东西：台口下的灯带往地毯上散光（`backdrop` 的 `strip`，和影片的光一起算，不另起画布），`lightAtX` 给人和椅背掺一点暖边、影片越暗掺得越多，`drawDust` 在人后面飘 18 粒浮尘。都不画到画面上。减少动态时没有浮尘，贴近看和经典画风没有暖光。
  - 坐后排时，银幕、座位和地面灯带分开排列。两侧按钮牌避开人脸，座位排满时可能暂时盖住两端的名牌。银幕下沿到灯带之间留 `YqkPixel.FOOT`（48 格），坐着的人头顶不进画面。站起来做动作、伸手、飘字这类一会儿就过去的，最多碰到画面底边的 4%：`sill()` 是那条线，粒子飘到那里就隐去，加新动作也要守住（`desktop-ui.cjs` 会数画布上最高画到了哪一行）。播控栏出来和收起，银幕和人都不动。
  - 话不进画面。`say()` 把气泡挂在两边墙上，`shout()` 把「默契」「接力」挂在同一个高度。墙不到 150 像素宽，或者那面墙上已经有话，就用 `note()` 写在他自己椅背的名牌上，长了走字。
  - 和播控栏的约定：坐后排时外壳有 `hall-room` 类，`--hall-u` 是一格画占几个页面像素。要露出来的按钮牌和灯带写上 `data-hall-hole`，`hall.js` 给它们编号，舞台像卷帘一样开合。灯带的高度写在 `hall.js` 的 `STRIP`，和 `controls.css` 的 `--strip` 保持一致。单条 13 px，双条 24 px，收起只露 3 px。荒野波浪始终给座位留足展开需要的 27 px，悬停无需重排。指着进度条时在外壳上派发 `yqk-aim`，`detail` 是 0 到 1 的位置，离开时是 `null`，小人据此转头。
  - 按住朋友的头是 `hall.js` 里的 `rub`。手的位置只画在自己这边，朋友收到的是每 0.9 秒一次的普通 `pat`，没有新的消息。松手靠宿主的 `up` 手势。
  - `client.hall` 说明能不能盖在画面上：正式客户端是 `"layer"`，预览页打开「放映厅」时是 `"page"`，没有就不开。舞台不收鼠标，画面上的鼠标由宿主报告（`window.gesture`、`window.track`）。
  - 平静时每秒只画二十多帧，暂停 20 秒后停下。窗口被挡住或最小化时，宿主会让透明层休息。画面的颜色约 0.4 秒取一次（`window.light`）。减少动态效果时没有走动、飞行和纸屑，只换姿势。不要整片的闪光。
- `floats.js`：画面两侧的锁和三角。原生画面盖在网页上面，挖洞只能有锯齿的硬边，所以网页把按钮画成两张透明 PNG（平时、悬停），由宿主贴成半透明子窗口。`YqkFloats.face(el, dpr)` 给出位置和样子，`images(name)` 给出图片。元素用 `data-float="lock|ear"`、`data-side`、`data-icon`、`data-label` 标明，不再写 `data-video-hole`。点击由宿主以 `window.float` 事件传回，网页再触发对应元素。画法里的尺寸和颜色要跟 `controls.css` 保持一致。面板那只三角（`#yqk-dock-ear`）与它同为 16×64，按宿主给的 `seam`（两张网页正中的高度差）对齐，开着功能页也显示。
- `icons.js`：本地细描边 SVG 图标与字母圆形头像生成器（零外部依赖）。
- `ui.js`：正式 UI 模块，导出 `window.YqkUI.mount(root, client)`，返回：
  ```js
  { unmount, refresh, isSwitching, hall, closeDrawer, getState, setTheme, setDropState, resolveDropMode, resolveDropTarget, openBrowse, openPlayer, go, openJoinWithInvite, dropUrl, folderImported, listFailed, voiceLoaded, askFolder, openUrlWithValue }
  ```
- `mock-client.js` & `preview.html`：独立离线演示入口（正式 `desktop/app/index.html` 不引入）。

## 放映窗的上下栏和功能页

- 面板页同样收到放映窗的 `wide`、`fullscreen`、`pip`，但不加 `.cinema`，排版始终不变。
- 双窗口的放映窗默认自动收起上下栏：画面铺满窗口，停 2.5 秒后上下栏和侧边按钮一起收走。收着的时候，鼠标靠近下沿才露出整排播控，碰到上沿只露标题栏，靠到两边只露锁和拉耳，在画面中间动什么都不出来。位置由宿主的 `window.pointer` 给出，没有四边标记的旧宿主照旧整排唤醒。按 `W` 或点图钉改为固定，选择记在 `window.json` 的 `bars`（`auto` / `fixed`）。单窗口的宽屏行为不变。
- 收放动画由宿主裁切窗口完成。`client.js` 给上下栏的洞标上 `edge: "top" | "bottom"`，收起时页面先加 `.tucking` 并保留 190 毫秒，再换成 `.idle` 或 `.locked`。上下栏本身不要写位移动画。
- 插件、设置、回收站等功能页只在面板里打开。放映窗请求时通过 `window.go` 转给面板，不再自己开一份侧栏。全屏或需要携带内容时，才在画面右侧用浮动卡片显示。

## 播控、回看与房间权限

- **按需双进度条与控权清晰化**：单人或同看保持清爽单轨；房间内回看/偏离同影片时自动展开「房间进度」副轨（主轨切换冷蓝个人态），播控栏右侧清晰区分「房间同看 / 仅房主可控 / 仅个人进度」，支持按住 `Shift` 拖主轨或按 `Shift+←/→` 仅调个人进度。
- **一级静音与个人/房间双倍速**：点击喇叭图标直接切换静音，悬停平滑展开音量滑条（含 `#adjust-volume`）；倍速弹窗在房间内提供「个人倍速 / 房间倍速」分段切换，房间倍速受 `can_control` 权限与 `2×` 上限约束。
- **9 态成员与房主控权**：完整映射 `waiting`、`ready`、`watching`、`buffering`（支持点「等一下」触发 `room.pause_wait`）、`loading`、`catching_up`、`away`、`missing`、`idle`；房主带皇冠标记并可一键切换 `room.control_mode`（`free` / `host`）；领先房间时支持 `room.wait_sync` 暂停等待房间追上。
- 顶栏的「房间」打开加入和创建共用的面板。切换时共用昵称，各自保留邀请和建房草稿。关闭面板后清除草稿。
- 放映窗的 × 暂停个人播放并回到面板。「收起放映窗」允许后台继续播放。面板的 × 退出程序。
- **全局直观拖动与独立回收站**：
  - 列表条目支持同表拖动排序（`queue.move` / `room.move`，按移动后零基下标）、跨栏悬停 350ms 自动切换片单分享或收藏（`room.share` / `room.collect`）。拖入本片单的垃圾桶或底部回收条可移出，5 秒内可直接撤销。
  - 外部拖放通过 `ui.resolveDropTarget(x, y)` 统一支持投放浮岛和列表缝隙精准插入；
  - 个人回收站（`trash.*`）与房间回收站（`room.trash_*`）独立管理，条目不展示本机路径，支持按钮恢复或直接拖回片单，清空前需二次确认，房间回收站永久删除/清空仅限房主。
- **偏好设置与播完行为**：新增设置抽屉（`drawer-settings`），支持配置播完行为（`stay` / `compact` / `next`，仅 `compact` 在片尾 1.2s 自动收起）、房间开播跟随（`ready` / `always` / `manual`）、独立面板吸附侧（`window.panel_dock`）与界面外观。

## 桌面窗口

- 未播放时使用宽 360 逻辑像素的无标题栏面板。空片单高 416，按内容调整到 360～700。底部 `#yqk-quick` 提供打开文件、链接、存片单、外观和插件入口。
- 小面板与播放器共用 `theme.css` 里的一套颜色，不再单独配色。
- `client.setWindowMode(on, height, delay)` 通过 `window.compact` 调整同一原生窗口。用当前窗口右上角定位，在 Windows 工作区内展开。最小化期间延后到还原时再改尺寸。拖动标题区使用 `window.panel_move`，图钉使用 `window.panel_pin`，置顶仅对面板生效。
- 通过 `playback.updated.ended` 区分片尾和暂停。片尾延迟 1.2 秒收回面板并保留末帧。切片、回拖和重新播放取消倒计时。手动点「选片」只改变视图和窗口尺寸。

## 组件与接口约定

### 1. 保留的全部稳定 DOM 节点（供 `client.js`、`controls.js` 与宿主使用）
- 布局与观察节点：`#yqk-shell`、`#yqk-header`、`#yqk-toast`、`#yqk-main`、`#yqk-stage`、`#yqk-stage-banner`、`#yqk-landing`、`#video-slot`、`#yqk-drop-zone`（标记 `data-video-hole`）、`#yqk-deck`、`#yqk-side`、`#yqk-nav`、`#yqk-drawer`、`#yqk-side-body`、`#yqk-chat-input`、`#yqk-messages`、`#yqk-room-members`。
- 播控稳定节点：`#yqk-deck-title`、`#yqk-deck-buf`、`#yqk-deck-right`、`#yqk-seek`、`#yqk-seek-room`、`#yqk-btn-toggle`、`#yqk-btn-back10`、`#yqk-btn-fwd10`、`#yqk-time-cur`、`#yqk-time-dur`、`#yqk-time-room`、`#yqk-btn-rate`、`#yqk-btn-sub`、`#yqk-btn-fs`。
- **迷你小窗与截帧过渡（第二阶段）**：
  - 播片切回选片时，直接将**同一个 `#video-slot` 节点**通过 `.yqk-stage.has-mini-video` 定位到右上角 `176×99` 迷你位，小窗正下方紧贴 `.yqk-mini-dock-ctrl`（`-5 / ▶ / +5`，HWND-safe 不重叠）；
  - 切换时向宿主请求 `window.snapshot`，超出 80ms 或启用减少动态效果就直接切换。页面通过 `client.setVideoCover(true)` 将原生窗口一次定位到终点并遮盖，只在页面内缩放静帧。220ms 后请求解除遮盖，收到回执或额外等待 350ms 后撤销静帧。换片、断线和卸载时中止过渡。
- **动态分裂拖放区（第二阶段）**：
  - `client.js` 接管原生文件拖放时，调用 `ui.setDropState({ active, side, scope })` 在窗口底部显示固定分区。高亮和松手使用同一个 `ui.resolveDropTarget(x, y)`，返回 `play`、`queue`、`room` 或 `none`。拖入个人或房间片单可指定插入位置，垃圾桶不接收外部文件。
  - `ui.js` 监听 `window.drag` `{ active }` 事件：`active: true` 时自动以 80ms 超时取 `window.snapshot` 垫在 `.yqk-drag-backdrop`（位于 `#yqk-drop-zone` 之下且不拦截拖放事件），`active: false` / 断线 / 换片立即释放，确保挖空期间画面不发黑。

### 2. 本机桥与界面事件
- **观看历史**：
  - `hello` / `state.snapshot` 附带 `snapshot.history: { enabled, items }`；事件 `history.updated` 载荷同 `history.list`。
  - 首页「继续观看」只取第一条 `!done && pos > 0` 的记录。`enabled: false` 整体隐藏。从播放回选片或展开历史时按需请求 `history.list { limit: 50 }`。展开后的关键词只在本机匹配显示标题和站点，不搜索目录、完整 URL 或内部编号，也不把输入发给桥。
  - `history.resume { id }` 支持陌生域名 `UNTRUSTED_DOMAIN` 确认重试；失败或取消时保留原列表与房间同步状态。
  - `history.remove` / `history.clear` 用返回的 `items` 直接刷新列表并保留原 `enabled` 开关。
- **首帧就绪与纯音频**：
  - `applyPlayback` 保留 `loading`、`ready` 与 `has_video`：`loaded && has_video && ready === false` 时暗场等待（10 秒超时兜底露出，断线立即作废）；纯音频（`has_video === false`）在 `#video-slot` 内展示独立音频状态。

### 3. 单一入口与视图解耦规则
- 切视图（`go-home` / `go-player` / `openBrowse` / `openPlayer`）绝不暂停播放或改写房间进度。
- 未加载影片时只显示面板。双窗口模式可点面板侧边箭头或自己的成员行展开空放映窗，显示拖片引导，隐藏 `#yqk-deck`。分离时隐藏侧边箭头。
- 顶栏的「房间」打开加入和创建表单。进房后保留退房入口，成员区提供「点我准备」。独立放映窗和收起侧栏的播放页将回房和追赶操作放在 `#yqk-deck-right`，回看同片时房间进度和个人进度共用高度固定的播控区域。
- 两个片单分别读取各自的 `played`。当前条目保留在上方，已播放组可独立折叠。拖动使用 `data-orig-idx` 换算原片单位置，不用显示序号。
- `client.js` 全局 `Ctrl+V` 智能识别后，可直接调用 `ui.openJoinWithInvite(text)` 或 `ui.openUrlWithValue(url)` 唤起对应表单。

## 像素放映厅

`hall.js` 维护放映厅、座位和动作。`hall-closet.js` 管理试穿、捏人配方与确认穿着。`hall-doll.js` 以本机参数绘制整套动作，`hall-sprites.js` 从[三列图格](../../../docs/AVATAR.md)中选择朝向及动作。绘制器始终按格子裁切，图像按底边中心对齐。触及远处座位的互动用独立手势提示，避免拉长角色手臂。开启减少动态效果时仍可识别动作。

市场形象只提供静态图，不提供 DOM、脚本或 CSS。不要在组件中下载外部图片、发送完整衣柜或把试穿状态写入成员表。切换会话或撤权后丢弃旧异步结果。调试请运行 `node --test acceptance/wardrobe.cjs` 和 `node --test acceptance/avatar-market.cjs`。

## 独立预览演示步骤
打开 `preview.html#home-resume` 可预览窄窗续播。打开 `preview.html` 默认展示房间同看，顶部可切换 10 种状态（含「续播首页」「房间大厅」「房间看直播」）以及「自动 / 浅色 / 深色」三档外观。
