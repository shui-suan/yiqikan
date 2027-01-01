# 一起看验收

## 从源码包复测 Test18

从源码根目录执行，使用 Python 3.13+。第一次参与可先看[贡献指南](../CONTRIBUTING.md)。`core`、`market`、`room` 和 `web` 组无需预先构建桌面包。各组依赖见下表，按需单独运行即可。

~~~powershell
python -B -X utf8 acceptance/verify.py core market room --report dist/service.json
python -B -X utf8 acceptance/verify.py web --report dist/web.json
~~~

运行 `player`、`host`、`dual`、`single`、`upgrade` 或 `online` 前，请按[构建说明](../packaging/BUILD.md)在 `dist/dual` 或 `dist/single` 生成对应的完整本地测试包和校验文件。公开下载的联网 ZIP 缺少播放器组件，无法直接替代完整测试包。只使用自己信任的构建，校验文件用于排除混用或损坏。

这些测试需要 Windows x64、WebView2、可用桌面和 .NET Framework 编译器。窗口测试会打开并关闭独立测试窗口。请避免在同一桌面并行运行两组窗口测试。

~~~powershell
python -B -X utf8 acceptance/verify.py player host dual --dual dist/dual --report dist/desktop.json
python -B -X utf8 acceptance/verify.py single --single dist/single --report dist/single.json
~~~

| 组名 | 范围 |
| --- | --- |
| `core` | 桥、日志和数据隐私、片单与历史、媒体加载、组件刷新、浏览器投送、聊天、弹幕、存储异常及打包输入 |
| `market` | 三版静态索引、插件生命周期、`market.activate` 授权与启用、外观事件、模板及本地 HTTPS 传输。需要 OpenSSL，可使用 Git for Windows 附带版本 |
| `room` | 本机房间传输、正常及双向各 120ms 延迟的集成测试、严格多端场景。播放器为模拟实例 |
| `web` | 浏览器扩展桥和桌面页面。使用 Node.js 24、Edge 和本地 `playwright-core` |
| `player` | 包内 mpv 运行 Lua 测试环境、原生通信、真实播放器与本地桥，含双端 HTTP 断流恢复、多轨切换、回放票根的双端隔离和一分钟提醒 |
| `host` | 窗口、缩放、手势、播控、票根与文件框，以及应用更新、播放器选择、组件校验和本机桥登记 |
| `dual` | 双窗口成品的启动、房间、市场、插件安装和授权、主题与进度条外观切换、列表容量、分享和子进程异常退出 |
| `single` | 单窗口成品的拖放、同看、回收站、独立服务、端口映射及本机 HTTP 播放、失败重试 |
| `upgrade` | 加 `--dual dist/dual --previous 旧包目录`，读取 Test15 或 Test14 Dock4 原始 ZIP 和校验文件，只使用临时生成的旧数据 |
| `online` | 加 `--single dist/single`，访问真实公开视频页、切换画质和预设，加载 B 站与 AcFun 评论 |

`player`、`host` 可指定 `--dual` 或 `--single`。验收入口会从包中提取需要的播放器、宿主和测试片到临时目录。单独运行测试脚本时可以设置 `YQK_MPV`、`YQK_TEST_BIN`、`YQK_CHECK_VIDEO`。临时证书不放入系统证书库。该入口不注册浏览器扩展，不移动真实鼠标，不操作个人数据。

双窗验收覆盖同一配置退出后立即重开和延迟 200 毫秒重开。重开时不传 `--debug`，检查本轮宿主和 mpv 的窗口、日志与视频尺寸。中键验收向测试窗口发送 Windows 中键消息，在 WebView2 中派发键盘事件，检查全屏返回和跨窗口导航。

设 `YQK_PREVIOUS` 指向 v0.9.0（Test16）双窗包目录，`YQK_RELEASES` 指向 Test18 双窗包目录，执行 `python -B -X utf8 acceptance/test_desktop_market_upgrade.py`。脚本用临时副本检查配色、进度条、授权、旧版保护格式 4 存档，以及卸载波浪插件后退回旧版。两个包必须各自带校验文件。

每个组可单独运行。`--verbose` 显示完整测试输出，可能包含测试路径。可选的 `--report` 须指向新文件，包含测试程序、状态、耗时以及所用压缩包的 SHA-256。中断后看 `running`，重新执行对应组时改用另一文件名。`complete` 只表示执行结束。请同时检查退出码与每行 `status`，有失败或跳过都会返回非零。程序数量与单项断言数分开统计。

验收入口在 Windows 上为每个测试程序分配单独的作业对象，程序结束、超时或验收进程中断时会收回该程序启动的子进程。浏览器原生主机测试额外模拟浏览器的独立生命周期，脱离浏览器的播放器仍由外层作业管理。如果系统拒绝分配作业对象，当前验收会停止。每个程序默认最多运行 900 秒，可用 `--timeout 秒数` 调整。超时会单独标为 `timeout` 并使整批验收返回非零。

单独复查 WebView2 启动失败时，在隔离的非输入桌面上按宿主测试方式设置 `YQK_TEST_BIN` 和 `YQK_MPV`，执行 `python -B -X utf8 desktop/host/tests/test_startup_failure.py`。测试在临时副本中放置空加载器，检查两种窗口模式下错误对话框未关闭时播放器已经退出。脚本会拒绝在当前输入桌面上运行。

## 组件与首次启动

- `core` 中的 `tests/test_components.py` 模拟 mpv，检查解析器和 Deno 的校验、刷新与失败回退。`host` 中的 `desktop/host/tests/test_component_files.py` 离线检查组件安装，单独运行加 `--live` 才会下载三个固定版本的程序。
- `host` 中的 `desktop/host/tests/test_browser_link.py` 在当前用户的临时注册表子键测试本机桥登记和移除。单独加 `--package dist/dual/Yiqikan-Win64-UI-Test18.zip` 可用带校验文件的本地完整包测试握手。浏览器内加载[可选扩展](../extension/README.md)需另测。
- 首次启动对话框单独验收。在 Windows 隔离的非输入桌面上，将 `YQK_TEST_BIN` 指向含 WebView2 DLL 的宿主目录，`YQK_MPV` 指向可信 mpv，再运行 `python -B -X utf8 desktop/host/tests/test_first_player.py`。加 `--live` 会从 GitHub 下载 mpv 和 yt-dlp。

## 双窗性能复测

个人片单可单独运行 `python -B -X utf8 acceptance/measure_queue.py`。要测用户点开搜索到首屏可用的耗时，在隔离桌面按下文设置 `YQK_RELEASES`，运行 `python -B -X utf8 acceptance/measure_queue_drawer.py --size 1000 --runs 9`。它用 25 个分组预热一次，再统计从点击到 30 行和全部分组选项出现在 DOM 的时间，同时计数片单查询响应。换成 `--size 200` 可测较小片单。

在 Windows 上设置 `YQK_RELEASES` 指向双窗口 ZIP 及校验文件所在目录，运行 `python -B -X utf8 acceptance/measure_desktop.py --runs 5 --seconds 8 --out dist/perf.json`。每轮使用全新临时配置，计时从创建客户端进程到面板操作入口挂载，及本地投放事件到播放页收到首帧就绪。两段静置 1.5 秒后分别采样 8 秒。内存为本次测试进程树的私有提交总量，CPU 为相对一个逻辑核的使用率。调试接口和计时探针仅作用于临时副本。

## 单项复测

在仓库根目录用 PowerShell 按需运行。扩展测试使用 Node.js 24 和 Python，无需实际登记扩展。真实播放测试请先设置 `YQK_MPV` 和 `YQK_CHECK_VIDEO`，分别指向完整包中的 `app/mpv.exe` 和 `media/SyncCheck.mkv`。

~~~powershell
node --test --test-reporter=spec acceptance/bridge.test.mjs acceptance/browser-send.test.mjs
python -B acceptance/test_player.py
python -B acceptance/test_room_stall.py
python -B acceptance/test_preview.py
python -B acceptance/test_privacy.py
~~~

默认从本仓库导入后端，可通过 `YQK_SOURCE` 指定其他源码目录。`bridge.test.mjs` 默认调用 PATH 中的 Python，可用 `YQK_PYTHON` 指定解释器，`YQK_EXTENSION` 指定解压后的扩展目录。短链接测试分别模拟直接点播和片单点播，在两次确认之间更换目标域名，并检查取消操作会清除待确认请求。

## 覆盖范围

- bridge.test.mjs 加载扩展实际后台代码，模拟 Chrome 接口和本机宿主，通过 queue_adapter.py 调用真实 Python 片单。覆盖待机、重试、分批迁移、翻页、陌生域名确认和网页暂停时机。切换播放器的响应由测试提供。
- test_player.py 启动独立、无窗口、静音的 mpv 实例。测试使用临时目录、合成音频、本机回环服务器和真实桥控制通道。覆盖单机点播、静默入队、退房、主动分享、直接打开文件、加载中切片和客户端断开。不读取个人配置，不向外部房间发送内容。
- `browser-send.test.mjs` 检查个人与房间片单投送、选集和换房后的取消行为。
- `browser-panel.cjs` 在临时 Edge 配置里挂载扩展副本，使用本地页面与模拟桥应答检查系统配色、手动切换、标签收集和断线引导。副本不带正式 ID 与本机通信权限。设置 `YQK_PANEL_QA` 可保留截图。设置 `YQK_PANEL_BROWSER=chrome` 可改用 Chrome 的临时配置和测试管道加载同一副本。
- `test_privacy.py` 按[个人文件名约定](../docs/BRIDGE_PROTOCOL.md#个人文件名)验证桌面与浏览器同时订阅时个人片名仅在桌面显示，核对搜索、回收站与显式隐藏设置，并模拟 mpv 拒绝加载，检查返回入口的错误内容。只操作合成记录，无需注册浏览器宿主。

真实浏览器扩展安装、Native Messaging 宿主注册、浏览器退出后的进程生命周期，以及视频网站本身的解析能力仍需另行联调。

## 单独复现边界情况

~~~powershell
node --test --test-name-pattern="后端规范化|错误下标|片单已满|清空本机片单" acceptance/bridge.test.mjs
python -B acceptance/test_player.py Player.test_direct_mpv_open_is_private
python -B acceptance/test_player.py Player.test_other_media_cannot_confirm_pending_open
python -B acceptance/test_player.py Player.test_queue_request_limit
~~~

[本机桥](../docs/BRIDGE_PROTOCOL.md)的 `queue.add` 单批最多 50 条。测试核对 50 条可入队、51 条整批拒绝并返回 BAD_REQUEST。内容错误应返回从零开始的下标，扩展只隔离错误条目。另测缺少下标时的逐条重试，以及片单已满后腾出空间并重连的情况。

清空测试单独检查扩展的操作范围。用户看到本机片单后，测试模拟一条新写入、尚未显示的浏览器暂存记录。清空本机片单应保留该记录。

## 桌面界面

在仓库根目录运行。按[构建说明](../packaging/BUILD.md)打包后，`test_desktop_room.py --zip` 和 `test_desktop_url.py` 默认从 `dist/` 读取完整包与同名的 `.sha256` 文件。若按分组生成了包，先用下面的命令指定单窗口产物目录。链接测试也可指向双窗口包，表单在面板操作，视频与播控在放映窗核验。两者使用解压后的窗口程序、播放器和测试视频，无需另外准备 `desktop/host/bin` 或外部测试视频。仍需 Windows、WebView2 Runtime 和仓库内的测试代码。

~~~powershell
$env:YQK_RELEASES = (Resolve-Path "dist/single").Path
node --test --test-reporter=spec acceptance/desktop-ui.cjs
python -B -X utf8 acceptance/test_desktop.py
python -B -X utf8 acceptance/test_desktop_browse.py
python -B -X utf8 acceptance/test_desktop_browse.py --zip
python -B -X utf8 acceptance/test_desktop_controls.py
python -B -X utf8 acceptance/test_surface_input.py
python -B -X utf8 acceptance/test_desktop_room.py
python -B -X utf8 acceptance/test_desktop_room.py --zip
python -B -X utf8 acceptance/test_desktop_room.py --zip --direct
python -B -X utf8 tests/test_history.py
python -B -X utf8 tests/test_dav_queue.py
python -B -X utf8 tests/test_dav_subtitles.py
python -B -X utf8 tests/test_personal_trash.py
python -B -X utf8 tests/test_queue_tidy.py
python -B -X utf8 tests/test_room_next.py
python -B -X utf8 tests/test_catchup.py
python -B -X utf8 acceptance/test_desktop_room.py --zip --direct --catchup
python -B -X utf8 acceptance/test_desktop_room.py --direct --hold
python -B -X utf8 acceptance/test_desktop_room.py --zip --direct --hold --catchup
python -B -X utf8 acceptance/test_room_transport.py
python -B -X utf8 acceptance/test_desktop_room.py --zip --map --direct
python -B -X utf8 acceptance/test_desktop_room.py --zip --map --deferred --direct
python -B -X utf8 acceptance/test_desktop_room.py --zip --vpn --direct
python -B -X utf8 acceptance/test_desktop_room.py --zip --server --wrong-key
~~~

- 浏览器回归测试使用 Edge 和本地 `playwright-core`。检查正式入口和独立预览，覆盖直播等十种场景、观看历史、选片小窗、聊天、个人片单隔离、输入焦点、持续拖动进度条、窗口变窄和授权框清理。模拟预览不能证明真实联机已通过。
- 从源码启动的 `test_desktop.py` 和不带 `--zip` 的 `test_desktop_room.py` 另需已构建的 `desktop/host/bin`、mpv 和 `packaging/deps/SyncCheck.mkv`。可以从便携包的 `media/` 复制这段无声测试片。测试借用 `desktop/host/tests/rig.py`，用临时副本启动正式页面。单窗口测试会短暂显示测试窗口及文件选择框，仅操作其所属进程。测试读取画面区域、真实播放推送和片单状态，验证本机文件名可见且无目录、静默入队、取消、全屏、暂停、跳转及关闭同步后的单机播放。
- `test_desktop_browse.py` 使用临时生成的 90 秒影片。检查实际窗口宽度、置顶、右上角位置、贴左边回位、一级静音、片尾默认保持和按设置自动收回、首页续播、清除记录和粘贴分流。通过测试窗口的调试接口向 WebView2 投放链接和本地文件，不移动桌面鼠标。加 `--zip` 后改用解压版。
- `test_surface_input.py` 只对测试进程的视频窗口投递 Win32 鼠标消息，验证左右分区、长按复原、双击全屏和统一锁定。不移动系统鼠标。硬件命中与焦点路由另用 `desktop/host/tests/test_window.py --input` 验证。
- `test_desktop_controls.py` 会生成第二条无声视频轨，验证暂停时切换清晰度、倍速、亮度、静音、音量、弹幕设置及画中画。闲置测试把测试窗口暂移至屏幕外，以宿主指针消息模拟唤醒，避免干扰正在使用的键鼠。
- 100%、125%、150% 通过 WebView2 测试启动参数模拟。三档均检查真实播放画面与网页占位区域的对齐，完整操作流程在 100% 下执行。跨屏拖动、真实多机同看和系统鼠标拖文件仍须独立实测。
- 双窗口验收使用本机局域网或虚拟局域网地址和随机端口临时建房，只把邀请转给第二个测试窗口，不读写剪贴板。默认从源码启动，加 `--zip` 则核对包的 SHA-256 并分别解压两份桌面程序。加 `--direct` 验证直接一起播放，默认验证先加入房间片单再选片。加 `--hold` 检查房间播放中长按 → 只让本机临时 2× 并离开房间进度，朋友保持 1×，松开后恢复原倍速，再回到房间进度。两种方式都检查聊天、暂停、跳转、个人播放、回到房间和散场。
- `test_room_transport.py` 验证地址与邀请格式、密钥文件复用、旧邀请限制、TLS 1.3 协商、错误密钥、明文拒绝，以及重连时的连接重置。需要支持 TLS-PSK 的 Python 3.13+。
- `--map` 在本机回环地址临时开启不同端口的 TCP 转发，检查邀请只含指定外部入口和转发内容中没有测试聊天明文。`--vpn` 测选卡流程，使用第一块可用网卡，不代替真实虚拟网络测试。
- `--server` 从服务端压缩包解压 zipapp，在临时目录启动独立服务。可加 `--wrong-key` 先尝试错误连接码，再检查表单保留、原地重新加入和创建者退房后服务继续运行。均不需要真实穿透配置或云端访问。
- 加上 `--map --deferred` 后，先让应用监听，在未开始转发时连接两次本地端口并断开，再开启转发。随后验证重新打开邀请面板、填写和更换外部地址、朋友通过新入口加入、退房释放端口。另测 `--guest04` 时，需在同目录准备旧版 Test04 桌面包和校验文件。

## 桌面网址验收

使用本地构建的完整包和真实桌面窗口。解压到中文临时目录，测试时关闭声音，临时配置和日志随目录清理。带 `--bili` 或 `--online` 的命令会请求公开网站，其余测试只需本机服务。

~~~powershell
python -B -X utf8 tests/test_room_actions.py
python -B -X utf8 tests/test_seek_burst.py
python -B -X utf8 tests/test_multi.py --strict
python -B -X utf8 tests/test_comments.py
python -B -X utf8 tests/test_quality.py
$env:YQK_RELEASES = (Resolve-Path "dist/dual").Path
python -B -X utf8 acceptance/test_desktop_dual.py
$env:YQK_RELEASES = (Resolve-Path "dist/single").Path
python -B -X utf8 acceptance/test_desktop_room.py --zip --actions --catchup --hold
python -B -X utf8 acceptance/test_desktop_room.py --zip --server --actions --catchup --hold
python -B -X utf8 acceptance/test_desktop_drop.py
python -B -X utf8 acceptance/test_desktop_comments.py --online
python -B -X utf8 acceptance/test_desktop_url.py --formats
python -B -X utf8 acceptance/test_desktop_url.py --room --retry
python -B -X utf8 acceptance/test_desktop_url.py --room --late
python -B -X utf8 acceptance/test_desktop_url.py --bili --quality
python -B -X utf8 acceptance/test_desktop_url.py --bili --quality --cycles
python -B -X utf8 acceptance/test_desktop_url.py --bili --room
~~~

- 单窗口和双窗口都运行 `python -B acceptance/test_desktop_drop.py`。加 `--parts` 可只测入队与房间分 P。在 WebView2 里模拟浏览器同时交付预览流、封面、主页和带分 P 的链接，验证个人与房间片单的分 P 编号和提示，核对实际片单内容，验证图片提示、链接拖放以及立即播放时的域名确认。无需使用系统鼠标。
- `--actions` 检查房间投放、拖到房间回收站后两端同步删除与撤销、等待加入、聊天草稿、交叉快进、已播放标记、房主锁定与解锁，以及房间副轨和个人进度独立操作。`--catchup` 同时验证切到「自己看」后立刻跳转不会改动房间进度。
- `test_desktop_dual.py` 在两份临时解压的客户端中启用双窗口，检查面板点播、放映窗显隐、左右挂载、分离、等候、主动加入和退房。用放映窗侧边的三角按钮收放侧栏时，核对两个页面收到的状态和系统窗口可见性，检查播放与聊天草稿是否保留，以及关闭放映窗能否找回隐藏的面板。它使用同目录的服务器包在本机建房，投放事件通过 WebView2 调试接口发送。
- `--cycles` 在同一影片反复切换清晰度，核对每次切换后继续播放且画面位置和尺寸保持不变。
- 正常用例只连接本机临时 HTTP 视频服务，普通 MKV、无扩展名 URL 和带重复参数及特殊编码的测试网址都要通过。服务端按原始请求目标比对签名样例。加 `--formats` 时用包中 mpv 生成临时 MP4、TS 和 m3u8，检查实际分片读取及画面。
- `--room` 检查先加入后分享，`--late` 改为先分享后加入。拒绝后回房、授权前不请求、确认后取流、换同域新片再次确认均需通过。`--retry` 还会模拟 403 后恢复。
- `--bili` 使用项目中已有的公开 B 站测试网址。该命令依赖网站网络条件，叠加 `--room` 时确认两端均完成独立解析。

## Test18 缓冲和同步复测

指定 `YQK_MPV` 为完整包中的 `app/mpv.exe`。脚本使用本机回环地址、临时目录、无声合成画面和无窗口 mpv。无需进入真实房间。

- `python -B tests/test_preview.py` 检查预览的参数限制、过期请求、来源筛选、缓存上限、缓冲时中止和失败降级。Windows 下 `python -B acceptance/test_preview.py` 使用随包的 mpv 与 SyncCheck.mkv，比较本地与回环 HTTP 取帧、检查两人房间走时和读取进程退出。纳入 `core` 和 `player` 组。
- `python -B acceptance/test_desktop_preview.py` 指定 `YQK_RELEASES` 为双窗口包目录，在临时解压的播放器中验证悬停、全屏、暂停、换片，以及原生画面对预览框的让位与恢复。纳入 `dual` 组。
- `python -B acceptance/test_room_stall.py` 让两个真实播放器进入临时房间，只阻塞成员的旧 HTTP 区间。可选 `--mode natural`、`--mode pause` 或 `--mode seek`。检查恢复后的实际推进、暂停、在途状态、公共操作次数和两端偏差。已纳入 `player` 测试组。对比其他版本可以指定 `YQK_SOURCE` 为对应源码根目录或包内 `app/portable_config`，通过 `YQK_STALL_CACHE` 选用 `32MiB` 或 `64MiB`。
- `python -B acceptance/measure_cache.py` 逐次使用 32 和 64 MiB 的预读上限，测量 66.36 Mbps 测试流停止送出数据 6.5 秒时的缓冲停顿。按需生成视频数据，内存和 CPU 负载会高于普通单元测试，单独运行。结果见 [Test18 缓冲与同步记录](../docs/TEST18_SYNC.md)。

## 像素工坊与便携诊断

在 `web` 组运行 `avatar-studio.cjs`，用浏览器内绘制的本地测试图检查裁切、调色、参考层、撤销及试播。脚本将真实下载的插件送给 Python 市场校验器，覆盖 24、32、48、64、96 像素的四行和十二行图。可用 `YQK_AVATAR_STUDIO_SHOT` 指定单独执行时的截图路径。

`core` 组的 `tests/test_doctor.py` 覆盖预检、拒绝降级、备份与恢复等边界。`single` 组的 `test_portable_doctor.py` 只解压已校验的测试包，用包内解释器对临时存档操作。验证内置 mpv 的 IPC、受管文件清单、安装两套形象和三类预设、拒绝过期确认、降至格式 5 后保留形象、原样恢复和资源变更告警。此项需要 Windows、WebView2 Runtime 与未修改的离线便携包。

## 放映厅联机验收

像素形象的 `core` 和 `market` 用例覆盖图片校验、存档、市场权限及按需取图。`web` 包含 `avatar-market.cjs` 和 `wardrobe.cjs`，验收离线工坊、试穿、捏人、导出、穿着和撤权。`hall-figures.cjs` 用现画的 57–110 格测试形象，检查它们和自带形象同排时的高矮、小图、合影，各种系统缩放下的轮盘，以及暖光开关和浮尘。`hall-scene.cjs` 检查布景：六种窗口大小和缩放下，收好的幕布一个点也不压银幕，合上以后不露缝；另外用九百多种尺寸、开合组合直接调布景函数，看左右是不是对称、座椅和名牌装不装得下、台灯盆栽是不是只在放得下时才摆。`dual` 的 `test_desktop_wardrobe.py` 在两个临时桌面客户端和新服务器上检查换装、收图、卸载与关闭插件后播放及聊天的连续性。请使用同次构建的客户端和服务端包。

`dual` 包含 `acceptance/test_desktop_hall.py`，在双窗口成品里检查银幕和座位能否合成到同一扇窗口，验证取色、右键轮盘、换座位和最小化。激光笔按视频位置检测笔尖亮点，检查按住不动和松手淡出，避免混入角色动作的粒子。右键和移动只发给测试窗口，不动真实鼠标。`web` 组里的放映厅测试用假宿主接起正式页面和透明层，不需要桌面。随后按住 `Q` 移到座位上，检查红点出现、停在头上换成手、按住左键揉和松开全收。

`dual` 中的 `acceptance/test_hall_peers.py` 使用同一批构建的双窗客户端和独立服。在两个临时解压的目录里打开自带的 SyncCheck，先进入等候席再回房。从真实 WebView2 网页调用放映厅接口，逐一检查四个页面的角色、五连传、事件去重、播放进度、光点的显示和收回、独看隔离。回房后跳到片尾前 2.5 秒，检查两边各收到一张五连传小票，重播时两张一起收起。进度以并行读取两个测试进程的 mpv 播放位置为准，避免两端界面心跳错开造成误判。该项会打开桌面窗口。单独执行时将 `YQK_RELEASES` 指向包含两个 zip 和校验文件的目录。动画、快捷键和画面效果另测。另外检查逗朋友的动作只在对方的舞台演一次。

`core` 包含 `tests/test_room_hall.py`，覆盖限速、隐私、混合版本、同名房间重连和定向动作。`player` 包含 `acceptance/test_hall_playback.py`，用两个隐藏的 mpv、实际本机桥、加密房间和实时生成的测试片验证坐标收发、暂停画面、独看和回房。可单独增加网络延迟，单位是毫秒，双向各加入给定值及 0～25% 随机抖动。输出时间从发起本机调用算到对端本机桥收到事件，不包含动画绘制。

~~~powershell
$env:YQK_MPV = (Resolve-Path "..\yiqikan-deps\mpv.exe").Path
python -B acceptance/test_hall_playback.py --delay-ms 120
python -B acceptance/test_hall_upgrade.py --previous dist/v0.11.0/dual --candidate dist/dual
~~~

最后一项针对本地自行构建的两套 Test18 完整包，目录内均须有客户端、独立服务器及相应 .sha256。脚本在临时目录依次启动旧、新加密服务端，分别接入一个旧版和两个新版包中的网络客户端，核对片单、跳转、聊天和动作能否按能力协商工作。

## 散场盲评与接龙验收

运行 `python -B tests/test_social.py` 检查席位、非法输入、隐私、轮次、容量和旧端降级。设置 `YQK_MPV` 指向验收版 mpv 后，运行 `python -B acceptance/test_social.py`，以两个无窗口的 mpv 和三条本机模拟视频核对揭晓、接片顺序、导出和自然片尾的自动连播。`single` 组的 `test_server_package.py` 还会检验独立服务器包、仅支持盲评的成员、旧端与迟到者实际收到的消息。

## 直播同看验收

`python -B acceptance/test_market_playback.py` 用两个真实播放器和三个本机桌面连接，验证直播同看中安装与切换外观、浏览形象缩略图、撤销衣柜权限、拒绝过期编辑和处理损坏离线包。检查这些操作不会改变房间进度，或把个人片单与未选择分享的形象传给朋友。已纳入 `player` 组。此测试不创建可见窗口。

`core` 运行 `tests/test_live.py`。`player` 运行 `acceptance/test_room_live.py`，用附带的 mpv 在临时目录生成带时间戳的测试图样，不访问外部直播站点。两个无窗口播放器通过 TLS 邀请进入同一房间，各自从本机 HTTP 服务器读取动态 HLS 清单。测试用分片时间戳比较画面，播放器协议不会交换这些时间戳。

~~~powershell
$env:YQK_MPV = (Resolve-Path "..\yiqikan-deps\mpv.exe").Path
python -B acceptance/test_room_live.py
python -B acceptance/test_room_live.py --window 3
python -B acceptance/test_room_live.py --segment-seconds 4 --media-delay-ms 80
python -B acceptance/test_room_live.py --delay-ms 120
python -B acceptance/test_room_live.py --lost-segment --delay-ms 120
python -B acceptance/test_room_live.py --mode variants
python -B acceptance/test_live_platforms.py
python -B acceptance/test_room_live.py --previous ../yiqikan-v0120 --mode old-client
python -B acceptance/test_room_live.py --previous ../yiqikan-v0120 --mode old-host
python -B acceptance/test_room_live.py --previous ../yiqikan-v0120 --mode old-server
~~~

`dual` 中的 `acceptance/test_desktop_live.py` 使用两个双窗客户端同看本机滚动 HLS，检查时间、进度条和倍速收起，画面位置不变，按 `End` 只重连自己，房间暂停再继续后两边自动接上，重连途中播控不闪回点播样子，换回影片立即恢复。设置 `YQK_SHOTS` 可保存截图。

`dual` 中的 `acceptance/test_desktop_sleep.py` 用两个双窗客户端同看一部片，验收睡前定时的按钮和弹层：放映窗设定、小面板同步显示和取消、旧版本号被拒绝、播完本集模式，以及到点只暂停自己，朋友和房间继续播放。声音渐弱、断线重连和切集由 `acceptance/test_sleep_timer.py` 验收。设置 `YQK_SHOTS` 可保存截图。

`acceptance/test_desktop_ergonomics.py` 在 `dual` 中验证房间两端排片、私看偏移、提示确认和再次入房。在 `single` 中传 `--single`，验证批量整理和撤销原序、步长切换、按键及播控按钮的真实落点。默认使用随包样片。可用 `YQK_WAVE_CLIP` 指向至少 40 秒的本机 MKV，用 `YQK_SHOTS` 留图。网页用例 `organize.cjs` 另测过期确认、禁用状态、提示范围和收起。

`dual` 的 `acceptance/test_desktop_moments.py` 启动两个双窗桌面客户端。它通过文件选择框打开本机陪看票，在主进度条上核对书签、同频和陪看票刻度，测两端独立走时。出房后检查月历、票根墙、单票的剧照和高能重温落点。默认使用测试包的短片，也可用 `YQK_WAVE_CLIP` 指向长度超过 35 秒的本机 MKV 测试片。设置 `YQK_SHOTS` 可保存窗口图。网页用例 `footprints.cjs` 与 `diary-moments.cjs` 覆盖偏移、私看、键盘、迟到回包和坏图回退。

`dual` 中的 `acceptance/test_desktop_marks.py` 用两个双窗客户端同看一部片，验收书签、音轨和字幕时间：按钮和 `B` 键插眼，写备注时停在那一刻，另一窗口的改动即时出现，跳转只动自己，票根不含备注、片名、房间和昵称，再换一部双音轨影片，在真 mpv 上核对音轨号和字幕偏移，全程朋友那边不变。复制只写进页面里的假剪贴板。加 `--dialog` 会真的打开两次系统保存窗口，一次取消，一次存下并核对内容，只发窗口消息，不动鼠标和键盘，`verify.py` 默认不带这个参数。

`dual` 中的 `acceptance/test_desktop_align.py` 用两个双窗客户端验收片源校准：一方差 5 秒时打板，直接问两边的 mpv 差了几秒，再微调和归零，房主全程不受影响。加 `--dialog` 会打开真的文件窗口，朋友选一个多 5 秒片头的版本，打板后比较两边的截图。它只向测试进程发窗口消息，不动鼠标和键盘，但窗口看得见，所以不在默认回归里。

`dual` 中的 `acceptance/test_desktop_replay.py` 用两个双窗客户端走通陪看票、默契加速、撤销跳转和连接诊断：从文件窗口打开票，等小人说话、猜题揭晓，存下回执并核对内容，再查两边 mpv 的倍速和进度。它会打开系统文件窗口，只向测试进程发窗口消息。`YQK_TEST_OPEN` 供不弹窗口的测试宿主指定票文件。

`dual` 中的 `acceptance/test_desktop_series.py` 用一个双窗客户端导入公开片单、分组贴标签、导出核对内容，装上画面预设后直接读 mpv 的四项颜色，再给 Big5 字幕换编码。它会打开系统文件窗口。默认不联网，加 `--online <公开链接>` 从真网站读一次目录，不加入片单。

`dual` 中的 `acceptance/test_desktop_links.py` 在两个双窗客户端模拟链接框和全局粘贴，验证多条文案去重、跨域拒绝、按勾选入队、保留起点与当前播放。只在临时测试副本拦截公网元数据与短链解析，测试不读写系统剪贴板。

`dual` 中的 `acceptance/test_desktop_tools.py` 用一个双窗客户端走一遍本机播放工具：解码方式、章节和跳片头、画面比例和旋转、声音早晚、逐帧和循环、整季导入、从分享文字里取链接。每一步从按钮或按键走，再直接读 mpv 的属性。章节样片由自带测试片现场加一张章节表得来。它会打开一次系统的选文件夹窗口，只向测试进程发窗口消息。加 `--only sound,season` 只走其中几步，`YQK_TEST_FOLDER` 供不弹窗口的测试宿主指定文件夹。

`dual` 中的 `acceptance/test_desktop_ballot.py` 用两个双窗客户端从小面板匿名塞片、投票、否决和开牌，确认胜出的进了房间片单，当前影片没有被打断。全程不联网。

`dual` 中的 `acceptance/test_desktop_metro.py` 用两个双窗客户端坐一趟今晚专线：房主先摆给自己看再发车，成员站上站台、画荧光笔、右键提醒，票数不一致时扳道岔，中场写短评，到终点看票根。确认换片只由房主那边发、没演完的抽签不提前说出结果，四个窗口看到的是同一站。单人片单照顺序放、没有岔路，由 `test_desktop_tools.py --only season` 收尾时检查。全程不联网。

`dual` 中的 `acceptance/test_desktop_local.py` 用一个双窗客户端走一遍本机看片小工具：上下两条字幕、夜里小声看、本机音轨、原画截图、同一文件夹的下一集、播放列表。文件用真的拖放数据送进页面，不弹系统窗口，每一步再直接读 mpv 的属性。截图只验存成图片，不碰剪贴板。

`--window` 指定 3 到 12 个分片，`--segment-seconds` 选择 1 到 6 秒的关键帧间隔，`--media-delay-ms` 给每个播放清单和分片请求增加固定延迟。`--delay-ms` 只影响房间控制连接，在两个方向分别加延迟和随机抖动。`--lost-segment` 让一名观众的同一个分片一直不响应。该观众必须在旧请求还没返回时恢复到新分片，期间还能聊天，其他观众继续播放。`--previous` 需要本机可信的 v0.12.0 **源码根目录**，脚本会直接导入其中的代码。省略 `--mode` 则依次运行新版、新服接旧成员、新服接旧房主和旧服接新版两端四种组合。旧房主用例在开播 12.5 秒后让新成员加入一个无后缀的直播地址，验证不会带着旧版的进度去等未来的分片。

覆盖晚进房、激光笔、摸头、爆米花接力、聊天和切回点播。新版场景另测本机管道的回到最新、过期操作、暂停恢复、断线重连、只阻塞一人的分片、私人直播隔离及同分片数的回放。用第 410 秒的旧断点打开直播，再检查普通 HLS 回放能从第 24 秒开始。暂停后读取历史，确认下次从保存位置前两秒续播。局域网合成流的两端偏差和距直播源的延迟是两个不同指标。这里没有测公网 CDN、真实站点登录、声音或桌面按钮。

### 片尾

`dual` 中的 `acceptance/test_desktop_ending.py` 用真播放器走片尾：自动连播前数四秒，留在这部就停住，空格从头放，不管它就接着放下一部；最后一部只给重播和选新片；播完收起先数三秒。声音设备只看列表，不切换。

### 成员状态、心跳和票夹

`node --test acceptance/together.cjs` 用预览端看三样东西：朋友卡住多久才提、好了怎么收，新旧字段说法一致；心跳短按和蓄力分档、差不多同时按才算同频、光不进画面中间，没坐进放映厅时借透明层画、用完还回去；票夹的月历、票根、搜索、撕票和外来文字只当文字放。规则由房间服务器和播放端验收，这里只看页面。

### 字幕给播控让位

`dual` 中的 `acceptance/test_desktop_subtitle_room.py` 用一个双窗客户端看播控和顶栏出来时上下两条字幕是否整条露着。两条字幕各用一种样片里没有的颜色，直接数窗口里看得见的像素，不靠播放器自己报的位置。接着在小窗、放映厅和换字幕预设时各验一遍，收起后要一格不差回到原位。位置怎么算、换片和桥接重开由 `tests/test_subtitle_room.py` 验收。

### 散场短评和观影接龙

`dual` 中的 `acceptance/test_desktop_social.py` 用两个双窗客户端走一遍：房主换上市场里的形象，片子放完后两人各写一句再一起翻开，然后轮流打牌接龙，最后坐进今晚专线。确认没翻开前别人看不到内容，导出不带昵称和地址，接龙只排队不换片，两边看到的颜色和形象一样。复制按钮不点，导出内容直接向桥接要，不动系统剪贴板。

### 打光、附近房间和私有片库

`web` 包括 `desktop-ui.cjs` 的打光用例和 `remote-ui.cjs` 的发现、片库用例。后者使用模拟桥检查能力缺失、取消、切换房间和过期请求。

`dual` 中的 `test_desktop_spot.py` 启动两套真实客户端，检查海报只在本机取帧、光绘、拉人确认、分票抽签、全票合束、片尾预约和插播后恢复原顺序。可按需设置 `YQK_SHOTS` 输出图片。

单独运行 `python -B -X utf8 acceptance/test_desktop_remote.py` 时必须使用隔离桌面，并按双窗验收设置 `YQK_RELEASES` 和 `YQK_CHECK_VIDEO`。测试在临时副本中将发现限制在回环，驱动真实的片库连接窗口和测试 WebDAV 服务，核对分页、个人播放、占位分享、缺片匹配、同步与断开。无需真实账号或 NAS。

## 自选播放器回归

常规 `core` 覆盖适配器状态，`host` 覆盖本机路径、原生确认、版本检测和安装器，`dual` 覆盖移出内置 mpv 后的真实播放与失效回退。外部播放器须另行准备，测试只启动显式指定的可信程序。请在测试机用绝对路径设置以下变量，执行时会打开外部视频窗口。

~~~powershell
$env:YQK_MPV = (Resolve-Path "..\yiqikan-deps\mpv.exe").Path
$env:YQK_RELEASES = (Resolve-Path "dist/dual").Path
$env:YQK_TEST_VLC = "C:\Program Files\VideoLAN\VLC\vlc.exe"
# 如需测试 MPC-HC、MPC-BE，分别设置 YQK_TEST_MPC_HC、YQK_TEST_MPC_BE。
python -B tests/test_remote_players.py
python -B acceptance/test_engine_room.py
python -B acceptance/test_desktop_engine.py --player "$env:YQK_TEST_VLC"
python -B desktop/host/tests/test_engine_session.py --player "$env:YQK_TEST_VLC"
~~~

外部播放器的检查也会打开偏好设置，核对「正在用」，再从小面板插书签、拖进度。有人在用电脑时，给 VLC 加 `--quiet`：只在临时解压的副本里关掉画面和声音，程序和控制协议仍是真的。

`test_engine_room.py` 在本机生成测试片，逐个让外部播放器加入 mpv 房主的房间，检查播放、暂停、跳转、私人校准、书签和睡前暂停。附加 `--previous <v0.12.0 源码目录>` 可用旧房主和旧服务端复测。时间差采样来自播放器进度接口，不能据此判断公网延迟或逐帧误差。最后两条分别通过实际 WebView2 页面和独立宿主入口验证，改用其他引擎时给 `--player` 指定相应主程序。

## 幽灵票根复测

`core` 包含 `test_replay_format.py`、`test_replay.py` 和 `test_replay_session.py`。`player` 中的 `test_replay_playback.py` 在临时目录生成测试片，运行真实 mpv、本地桥、两个桌面会话和浏览器会话，再用两个独立 mpv 检查同房隐私。`host` 中的 `desktop/host/tests/test_replay_files.py` 使用真文件框，单跑时加 `--dual` 还可测双窗互斥。

另测外部伴侣时，把 `YQK_MPV` 设为可信 mpv 的绝对路径以生成测试片，按需设置 `YQK_TEST_VLC`、`YQK_TEST_MPC_HC`、`YQK_TEST_MPC_BE` 指向相应受信任的程序，再运行 `python -B -X utf8 acceptance/test_replay_playback.py --external`。只测试有路径的引擎。验证时会打开独立窗口并执行暂停拖动，不使用用户的媒体和存档。用例会检查揭晓前的两端消息、未完成回执、跨窗作答、偏移、重放、长消息与换片。

## 同步增强与宿主过渡

- `python -B acceptance/test_sync_jitter.py` 使用固定种子与模拟解码器重放抖动、连续缓冲和权限变更。`python -B acceptance/test_nitro.py` 与 `python -B acceptance/test_seek_undo.py` 用本机房间和两个真实 mpv，沿用上面的播放器测试环境。
- `python -B desktop/host/tests/test_window.py --transition` 专测遮挡、恢复显示和截帧时序。会创建真实窗口，请在隔离测试桌面运行。
- `python -B tools/clean_test_dirs.py` 默认只列临时目录，等同 `--dry-run`。确认后可用 `--delete NAME` 指定单个目录名。只接受至少 48 小时未改动、带本仓验收标记且内容全在白名单内的 `yqk-check-xxxxxxxx` 目录。不能传路径。老目录、链接、含未知文件的目录均不自动清理。

## 离线票根工坊与放映路线

- `web` 包含 `acceptance/replay-studio.cjs`。用无头 Edge 打开本地工坊，导出下载文件并交给后端 `replay_format.py` 和 `Replay`。覆盖时间锁定、延后揭晓、回执配对、恶意文本、大小和重叠题数限制。单独运行可设置 `YQK_STUDIO_SAMPLE_DIR` 留下合成样票。
- `core` 覆盖本机路线草案、桌面权限、房间投票与盲盒、满员与旧版混连、失效请求、战报脱敏。`player` 的 `acceptance/test_spire.py` 在两个真实 mpv 实例中跑完三层，核对桌面事件、队列位置、匿名性、双端报告和本机隔离。视频来自本机模拟服务，投稿仅作为片单数据，不打开外部链接。
