# 测试

不需要安装，开发时用。除了注明的，Windows 和 Linux 都能跑。可从[分组验收入口](../acceptance/README.md)运行带结果报告的测试。

| 命令 | 内容 |
|---|---|
| `python tests/test_packaging.py` | 核对说明与配套版本，检查缺失与多余的页面资源、市场模块和独立服务端 ZIP。Python 3.13 以上可运行全部检查 |
| `python tests/test_room_files.py`、`python tests/test_slow_media.py` | 本地同名文件匹配、目录去重、查找超时、切片和退出。加 `--measure` 可单独测量慢盘期间聊天回执 |
| `python tests/test_shortlinks.py`、`python tests/test_loading.py` | 慢短链接解析与房间授权，迟到的媒体标题和打开请求，不误改其他条目 |
| `python tests/test_market_tools.py` | 在临时仓库验证模板生成、真实离线及索引安装、历史比对、拒绝链接和写盘中断 |
| `python tests/test_comments.py` | 公开评论解析、分页和体积限制、换片时丢弃旧响应、刷新失败保留、Unicode 异常 |
| `python tests/test_bridge.py` | 桥：单机播放、待播列表、房间里的隐私、插件出错隔离、本机控制口（假 mpv） |
| `python tests/test_quality.py` | 切画质的合并、超时回退、切片隔离、取消和 IPC 清理。另用 `python acceptance/test_player.py Player.test_quality_burst` 在真实 mpv 中验证多轨切换，需要 SyncCheck.mkv |
| `python tests/test_integration.py` | 同步：真服务器 + 真伴随程序 + 假 mpv |
| `YQK_LATENCY=0.12 python tests/test_integration.py` | 同上，每个方向加 120 ms 延迟和抖动 |
| `python tests/test_multi.py [场景名…] [--strict]` | 多人场景：每人一条可设延迟、可断线的链路，覆盖同时快进、同时暂停、延迟抖动、缓冲、切清晰度、断线重连、片尾换片、房主锁定、房间倍速。Test14 新规则没实现时记「待实现」，`--strict` 时算失败 |
| `python tests/test_netclient.py` | 本地 TCP 连接的握手取消、重连退避、时钟重采样与无效样本 |
| `python tests/test_room_files.py` | 校验文件名、重名副本、隐私别名、精确匹配、回收站还原和陈旧索引。配合 `test_room_actions.py` 验证缺片后重扫与收藏 |
| `python tests/test_start_alignment.py` | 独立 mpv 直接按播放键后的短时对齐、用户自选倍速、暂停和恢复。配合 `YQK_LATENCY=0.18` 和 `0.24` 运行集成测试检查较大的往返延迟 |
| `python tests/test_room_reports.py` | 新旧版成员报告隐私、长时间运行的时钟、标题过滤和同一编号重用。多端补测用 `python tests/test_multi.py --strict silent_link return_privacy` |
| `python tests/test_native_host.py [mpv.exe]` | 浏览器转发器；第二部分启动真 mpv（无窗口、无声音，用临时文件夹） |
| `python tests/test_browser.py 扩展文件夹 [浏览器.exe]` | 只在 Windows：真 Edge（无界面）+ 扩展 + 真 mpv。会临时登记本机组件，测完删掉；已经登记过就不运行。`YQK_ONLINE=1` 时再放一个真实 B站 视频。正式版 Chrome 不允许用命令行装扩展，跑不了 |
| `python tests/test_panel.py [浏览器.exe]` | 临时浏览器配置、回环 HTTP 站、模拟 mpv，检查旧面板聊天、评论跟片和陌生站点。截图可用 `YQK_SHOTS` 指定已存在的目录 |
| `python tests/test_panel_reuse.py [浏览器.exe]` | 同一临时配置先后启动旧面板，交换关闭顺序验证窗口隔离。Windows 的 Edge、Chrome 均已复测 |
| `python tests/test_panel_events.py` | 启动取消、导航替换、窗口状态、日志脱敏与播放区恢复 |
| `python tests/test_danmaku.py`、`test_dock.py`、`test_dock_loop.py` | 弹幕处理、面板贴靠 |
| `texlua tests/test_lua.lua` | 在假环境里跑 main.lua。没有 Lua 时：`mpv --no-config --idle=yes --vo=null --ao=null --script=tests/run_lua_in_mpv.lua` |
