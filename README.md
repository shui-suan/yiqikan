# 一起看 · Yiqikan

**和朋友同步看片，错过一句台词也能自己回放。**

一起看是基于 mpv 的 Windows 桌面播放器。每个人在自己的电脑上播放同一部影片，大家可以同步暂停和跳转、共享片单、边看边聊。按住 `Shift` 拖动进度条只影响自己，点「回到房间」就能跟上朋友。

[**下载 Windows x64 便携版 · v0.8.0**](https://github.com/shui-suan/yiqikan/releases/download/v0.8.0/Yiqikan-v0.8.0-Win64-Online.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.8.0/Yiqikan-v0.8.0-Win64-Online.zip.sha256) · [更新与迁移](docs/TEST15_RELEASE.md) · [使用指南](docs/GUIDE.md) · [参与开发](CONTRIBUTING.md) · [English](README_EN.md)

> **公开预览版（Alpha）**　支持 Windows 10 / 11 x64，需安装 [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/)。客户端已包含 Python。本机建房和加入房间都无需另装服务端。

## 第一次打开

1. 下载文件名以 `Win64-Online.zip` 结尾的便携包，完整解压到一个有写入权限的新文件夹。GitHub 的 `Source code` 压缩包供开发者使用。
2. 双击 `Setup.cmd`，等它下载并校验 mpv 和 yt-dlp。完成后运行 `Yiqikan.exe`。下次直接打开程序即可。[离线准备与下载失败处理](packaging/online/first-run.txt)
3. 在小面板打开 `media/SyncCheck.mkv`。看到彩条和变化的数字就可以试着建房了。这段测试片没有声音。

<details>
<summary>查看测试片画面（早期单窗口截图，当前版默认使用双窗口）</summary>

![无声测试片中的彩条和数字，右侧显示个人片单](docs/images/desktop.png)

</details>

## 和朋友试一次同步

两台电脑先连到同一局域网，各自用相同版本试播随包测试片。

| 谁来操作 | 在桌面端做什么 |
| --- | --- |
| 房主 | 打开「房间 → 创建房间 → 局域网」，填好昵称和房间名。把以 `YQK4-` 开头的**整行邀请**私发给朋友。 |
| 朋友 | 打开「房间 → 加入房间」，输入昵称并粘贴邀请。进房后可以先聊天。 |
| 房主 | 在测试片上选「分享到房间 → 一起播放」。若只想推荐影片，选「加入房间片单」即可。 |
| 朋友 | 点「加入同看」。请房主暂停一次，确认两边画面都停下。 |

换成自己的电影时，双方要在各自的 `media/` 里准备**文件名和字节数都相同**的副本。房间不会传输视频文件。看在线视频时，每个人都要能访问片源，**完整网址会发给同房成员**。请优先使用公开页面，别分享带有私人凭证的链接。

不在同一个网络？[选择虚拟组网、TCP 端口映射或独立服务器](docs/GUIDE.md#联机方式)。邀请只发给信任的人，独立服务器的连接码适用于整个实例。[了解隐私边界和邀请撤销方式](SECURITY.md)

## 片单、回看与双窗口

- **个人片单**　拖入文件或粘贴网址，按 `Ctrl+F` 查找影片和回收站记录。自己的待播列表不会自动加入房间。移除条目会保留原视频文件。
- **自己回看**　同看时可以切到「自己看」。上方细轨显示房间进度，下方蓝轨显示自己的进度。落后时点「追赶」逐步跟上，领先时可以「等房间」。
- **双窗口**　把片单和聊天面板挂在放映窗左边、右边，或拖到另一块屏幕。按 `J` 选择字幕，按 `P` 切换画中画。[快捷键与常见问题](docs/GUIDE.md)
- **已有 mpv 配置**　可以单独[安装 mpv 脚本](docs/mpv-plugin.md)，再配合 [Chrome / Edge 扩展](extension/README.md)把网页视频交给 mpv 播放或加入片单。

## 插件市场

点小面板底部的拼图按钮，在「发现」里查看权限并安装。随包的**观影休息提醒**只统计实际播放时间，**弹幕舒适预设**默认把 B 站弹幕放在画面上方 40%，给字幕留出空间。

<p align="center">
  <img src="docs/images/test15-market-discover.png" width="29%" alt="发现页列出两款随包插件及各自权限">
  <img src="docs/images/test15-market-reminder.png" width="29%" alt="休息提醒的计时间隔与权限设置">
  <img src="docs/images/test15-market-preset.png" width="29%" alt="弹幕舒适预设的显示区域和样式设置">
</p>

市场插件使用限定格式的 `.yqk.json`，不执行第三方脚本。随包插件可以离线安装。[管理权限与回退版本](market/README.md) · [用模板制作插件](docs/MARKET.md)

## 下载与开发

| 你想做什么 | 从这里开始 |
| --- | --- |
| 更新客户端或查找旧版 | [v0.8.0 发布页](https://github.com/shui-suan/yiqikan/releases/tag/v0.8.0) · [历史版本](https://github.com/shui-suan/yiqikan/releases) · [升级与备份](docs/TEST15_RELEASE.md#下载和升级) |
| 自建房间服务器 | [Test15 服务端](https://github.com/shui-suan/yiqikan/releases/download/v0.8.0/Yiqikan-Server-Test15.zip) · [部署指南](packaging/secure-server-guide.txt) · [房间协议](docs/PROTOCOL.md) |
| 制作市场插件 | [API 1 开发包](https://github.com/shui-suan/yiqikan/releases/download/v0.8.0/Yiqikan-Plugin-Kit-API1.zip) · [示例](market/packages/) · [模板](market/templates/) |
| 了解代码和构建方式 | [代码导览](CONTRIBUTING.md#代码从哪里看) · [桌面界面](desktop/app/ui/README.md) · [窗口宿主](desktop/host/README.md) · [本机桥协议](docs/BRIDGE_PROTOCOL.md) · [从源码构建](packaging/BUILD.md) |
| 验证一次改动 | [贡献指南](CONTRIBUTING.md) · [单项测试](tests/README.md) · [分组验收](acceptance/README.md) · [v0.8.0 测试记录](docs/TEST15_REPORT.md) |

## 反馈与参与

v0.8.0 已在同一台电脑上用两个客户端验证同看流程。欢迎反馈**跨网长时间同步、多屏混合缩放、跨窗口拖放**的实测情况。即使不写代码，也可以用测试片帮忙验证。

[报告问题或提出建议](https://github.com/shui-suan/yiqikan/issues/new/choose)时请注明两端的版本、连接方式和复现步骤。截图和日志请先脱敏。涉及未授权访问或隐私泄露时请按[安全指南](SECURITY.md)私下反馈。

项目自有代码采用 [GNU GPL v3.0](LICENSE)。mpv、yt-dlp、Python 和 WebView2 等组件的来源与许可见[第三方组件清单](packaging/THIRD_PARTY.md)。
