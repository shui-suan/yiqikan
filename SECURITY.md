# 安全与隐私

[English reporting instructions](#reporting-a-security-issue) · [桌面使用指南](docs/GUIDE.md) · [独立服务器部署](packaging/secure-server-guide.txt)

## 私下报告安全问题

如果你发现未授权入房、个人片单意外外发、插件越权等问题，**请勿在公开 Issue、PR 或评论里发布漏洞细节、复现步骤或原始日志。**

1. 打开[仓库安全页](https://github.com/shui-suan/yiqikan/security)。如果看到 **Report a vulnerability**，请用它提交私密报告。
2. 如果没有该按钮，可[新建一个空白 Issue](https://github.com/shui-suan/yiqikan/issues/new) **只询问私下联系方式**。标题可写「请求安全反馈渠道」，正文只写「我有一个安全问题希望私下反馈，请告知联系渠道。」等确认渠道后再私下发送详情。

私下报告时，请注明受影响的版本、操作系统、连接方式、触发条件、预期和实际行为，以及可能影响哪些人或数据。尽量用测试房间和示例文件说明问题。

**发送前检查截图和日志。** 遮住整行 `YQK4-` 邀请、连接码、私人地址、本机路径、聊天内容和网址中的访问凭证。请勿上传 `yiqikan-room.key`、`runtime.json`、使用过的 `data/` 目录或浏览器用户配置。

## 邀请发错了怎么办？

- **本机建房**　请房主退房，重新建房后私发新邀请。只改端口映射的外部地址会沿用原连接码。
- **独立服务器**　请通知管理员。邀请中的连接码可以用于同一服务实例上的其他房间。管理员应停止服务，用 `--key-file` 指向一个尚不存在的新文件，重启后重新邀请。使用新连接码后，原邀请无法再连接该实例。直接重启并沿用原密钥文件不会撤销邀请。详见[独立服务器指南](packaging/secure-server-guide.txt)。

## 同看时谁能看到什么？

| 场景 | 可见范围与建议 |
| --- | --- |
| 分享网络视频 | 同房成员能看到完整播放网址，包括其中的签名参数。优先分享公开页面。 |
| 分享本地文件 | 视频由各端分别读取。桌面版默认在本机显示文件名，房间使用隐私别名和文件大小等信息匹配。截图前请检查片名。手动安装的 mpv 脚本[配置模板](script-opts/yiqikan.conf)默认使用真实文件名，想隐藏时请各端统一设置 `filename_privacy = hash`。详见[个人文件名](docs/BRIDGE_PROTOCOL.md#个人文件名)。 |
| 桌面版新邀请 | `YQK4-` 连接使用 TLS 1.3 保护传输。独立服务器可读取同步状态、共享片单和聊天内容。请选择可信的服务器，不同小组使用不同实例、端口和连接码文件。 |
| 旧版连接 | Test02、Test03 邀请和旧版明文命令行服务仅适合可信内网。建议[同时更新客户端和独立服务端](https://github.com/shui-suan/yiqikan/releases)，再生成新邀请。 |
| 桌面更新提醒 | 支持更新提醒的版本默认访问 GitHub 公开发布列表。GitHub 可见请求 IP 和程序标识。请求不含本机版本、片名、路径、昵称或房间信息。可在「偏好设置 → 自动检查更新」关闭。 |
| 下载组件 | 当前源码的[桌面宿主](desktop/host/README.md#组件管理)按需从 GitHub 下载指定版本的 mpv、yt-dlp 或 Deno 并校验 SHA-256。只选择信任的本机播放器，确认后会运行所选 mpv 检查兼容性。 |
| 浏览器投送 | [浏览器扩展](extension/README.md)可选。加载扩展和登记本机桥是两个步骤。登记作用于当前 Windows 用户的 Chrome 和 Edge，重新登记会改变投送目标。 |
| 市场插件 | [市场包](docs/MARKET.md)使用限定的声明式配置。手动刷新时会连接 GitHub。安装前查看作者和权限，不需要时可在插件详情撤销权限或卸载。 |

## Reporting a security issue

Use **Report a vulnerability** on the [Security page](https://github.com/shui-suan/yiqikan/security) if available. Otherwise, [open a blank issue](https://github.com/shui-suan/yiqikan/issues/new) asking only for a private contact. Keep details and reproduction steps private.

In the private report, include affected versions, operating system, connection mode, expected behavior and potential impact. Remove invitations, server keys, personal paths, chat messages and signed URLs. Never upload your `data/` directory or browser profile.

If an invitation leaks, leave and recreate a locally hosted room. For a standalone server, ask the operator to restart with a fresh key file and issue new invitations. The old key applies to every room on that server instance.
