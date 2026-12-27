# PotPlayer 外部播放可行性

**一起看目前不支持 PotPlayer。** 安装器和桌面端都不会列出、下载或控制它。需要在线片源或内嵌放映厅时，请使用[内置或本机安装的 mpv](../desktop/host/README.md#在本机选择播放器)。

## 已知的控制方式

[PotPlayer-Resume](https://github.com/sid1552/PotPlayer-Resume) 通过启动参数指定起播位置，再用 Windows 消息轮询进度。[PotSubOverlay](https://github.com/QiuYeDx/PotSubOverlay) 还介绍了读取时长、查询播放状态、暂停和跳转的做法。这些是第三方实现。我们在 [Kakao 产品页](https://potplayer.tv/?lang=zh_CN) 未找到这组外部控制消息的版本约定或兼容性承诺，本次也未对具体版本做实机验证。

微软将 [WM_USER](https://learn.microsoft.com/en-us/windows/win32/winmsg/wm-user) 定义为窗口类私有消息。双方必须约定相同语义，消息编号本身不能保证升级后仍然可用。[SendMessage](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-sendmessagew) 还受进程完整性级别限制，普通权限的客户端可能无法控制以管理员身份运行的播放器。

## 使用和分发

[Kakao 最终用户许可协议第 2 至 4 条](https://potplayer.tv/publicRelation) 允许用户免费安装并在本机观看媒体，同时限制复制、再分发、修改和逆向工程。用它提供商业服务需要事先获得 Kakao 许可。协议未明确说明第三方通过上述窗口消息控制播放的授权范围。若推进适配，应先通过[官网联系方式](https://potplayer.tv/)核实用途和支持的接口。由用户自行安装，项目不打包播放器或其组件。引用社区实例也不代表取得其代码的再分发许可。

## 后续验证条件

- 只控制用户明确选择且由本次会话启动的实例。已有窗口接收了新文件、进程归属不清或窗口重建时，停止控制，避免误操作用户原来的播放。
- 在拟支持的各版本上核验播放、暂停、跳转后的实际位置、换片和退出。发送消息时[指定超时时间](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-sendmessagetimeoutw)。超时或权限不足时报告不可用，不提升权限，不向其他窗口广播。
- 本机路径和窗口标题留在本机。外部播放验证通过后，仍需单独测试多端同步误差、断线恢复和缺片处理，才能声明支持同看。
