# 测试

从仓库根目录运行，建议使用 Python 3.13+。下表列出常用单项测试。完整分组与报告参数见[分组验收入口](../acceptance/README.md)，例如 `python -B -X utf8 acceptance/verify.py core` 无需桌面安装包。

| 命令 | 内容 |
|---|---|
| `python tests/test_packaging.py` | 核对说明与配套版本，检查缺失与多余的页面资源、市场模块和独立服务端 ZIP。Python 3.13 以上可运行全部检查 |
| `python tests/test_components.py` | 模拟 mpv 检查 yt-dlp 和 Deno 的校验、刷新、权限及失败回退。首次启动及宿主测试见[组件与首次启动](../acceptance/README.md#组件与首次启动) |
| `python tests/test_setup_engines.py` | 离线验证 `Setup.cmd` 使用的播放器选择和组件准备逻辑，见[构建说明](../packaging/BUILD.md) |
| `python tests/test_slow_media.py` | 模拟慢盘查找期间的聊天、切片和退出。加 `--measure` 可单独测量聊天回执 |
| `python tests/test_shortlinks.py`、`python tests/test_loading.py` | 慢短链接解析与房间授权，迟到的媒体标题和打开请求，不误改其他条目 |
| `python tests/test_market_tools.py` | 在临时仓库验证模板生成、真实离线及索引安装、历史比对、拒绝链接和写盘中断 |
| `python tests/test_market.py` | 市场插件生命周期及 `market.activate` 的权限确认、同类切换、重新授权与保存失败回退 |
| `python tests/test_comments.py` | 公开评论解析、分页和体积限制、换片时丢弃旧响应、刷新失败保留、Unicode 异常 |
| `python tests/test_bridge.py` | 桥：单机播放、待播列表、房间里的隐私、插件出错隔离、本机控制口（假 mpv） |
| `python tests/test_quality.py` | 切画质的合并、超时回退、切片隔离、取消和 IPC 清理。另用 `python acceptance/test_player.py Player.test_quality_burst` 在真实 mpv 中验证多轨切换，需要 SyncCheck.mkv |
| `python tests/test_subtitle_room.py` | 播控盖住画面时字幕往里让：半路折返、换片、桥接重开都回到原位，和字幕预设互不覆盖。ASS 与图形字幕按影片画面算，黑边够宽就不动 |
| `python tests/test_integration.py` | 同步：真服务器 + 真伴随程序 + 假 mpv |
| `python -B -X utf8 acceptance/verify.py room` | 房间传输、集成测试（正常与双向各 120 ms 延迟）和严格多人场景 |
| `python tests/test_multi.py [场景名…] [--strict]` | 多人场景：每人一条可设延迟、可断线的链路，覆盖同时快进、同时暂停、延迟抖动、缓冲、切清晰度、断线重连、片尾换片、房主锁定、房间倍速。`--strict` 将「待实现」也计为失败 |
| `python tests/test_netclient.py` | 本地 TCP 连接的握手取消、重连退避、时钟重采样与无效样本 |
| `python tests/test_room_files.py` | 校验文件名、重名副本、隐私别名、目录去重、回收站还原和陈旧索引。配合 `python tests/test_room_actions.py` 验证缺片后重扫与收藏 |
| `python tests/test_start_alignment.py` | 独立 mpv 直接按播放键后的短时对齐、用户自选倍速、暂停和恢复。配合 `YQK_LATENCY=0.18` 和 `0.24` 运行集成测试检查较大的往返延迟 |
| `python tests/test_room_reports.py` | 新旧版成员报告隐私、长时间运行的时钟、标题过滤和同一编号重用。多端补测用 `python tests/test_multi.py --strict silent_link return_privacy` |
| `python tests/test_native_host.py --standby-only` | 检查浏览器转发器的待机模式。Windows 下把参数换成可信 mpv 的完整路径，可在临时目录中加测真实播放 |
| `python tests/test_browser_send.py`、`python tests/test_register_host.py` | 浏览器投送和本机桥登记脚本测试，不修改真实浏览器登记 |
| `python tests/test_browser.py extension [浏览器.exe] [mpv.exe]` | Windows 可选联调，使用无头 Edge、扩展和真实 mpv。会临时登记当前用户的本机桥，测完移除，已有登记时拒绝运行。`YQK_ONLINE=1` 时另测 B 站公开视频 |
| `python tests/test_panel.py [浏览器.exe]` | 临时浏览器配置、回环 HTTP 站、模拟 mpv，检查旧面板聊天、评论跟片和陌生站点。截图可用 `YQK_SHOTS` 指定已存在的目录 |
| `python tests/test_panel_reuse.py [浏览器.exe]` | 同一临时配置先后启动旧面板，交换关闭顺序验证窗口隔离。Windows 的 Edge、Chrome 均已复测 |
| `python tests/test_panel_events.py` | 启动取消、导航替换、窗口状态、日志脱敏与播放区恢复 |
| `python tests/test_danmaku.py`、`python tests/test_dock.py`、`python tests/test_dock_loop.py` | 弹幕处理、面板贴靠 |
| `texlua tests/test_lua.lua` | 在假环境里跑 main.lua。没有 Lua 时：`mpv --no-config --idle=yes --vo=null --ao=null --script=tests/run_lua_in_mpv.lua` |
