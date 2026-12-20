# 一起看（Yiqikan）

[**下载 v0.8.0 Windows x64 联网便携版**](https://github.com/shui-suan/yiqikan/releases/download/v0.8.0/Yiqikan-v0.8.0-Win64-Online.zip) · [SHA-256](https://github.com/shui-suan/yiqikan/releases/download/v0.8.0/Yiqikan-v0.8.0-Win64-Online.zip.sha256) · [Test15 更新说明](docs/TEST15_RELEASE.md) · [插件市场](market/README.md) · [开发插件](docs/MARKET.md)

**Windows 10 / 11 x64**　下载发布页中以 `Win64-Online.zip` 结尾的附件，解压后先运行 `Setup.cmd`，准备完成后再运行 `Yiqikan.exe`。自行编译请使用对应版本的源码标签。

基于 **mpv** 的轻量桌面观影与多人同步工具。  
自己用时，它是一个顺手带片单的 mpv；和朋友同看时，各自取流播放、同步暂停与进度，边看边聊，个人片单与房间彻底隔离。

![一起看 Windows 桌面版早期界面](docs/images/desktop.png)

> **预览版提示**：当前处于 Windows 公开预览阶段（Alpha）。单人观影、在线链接与本地文件播放、以及本机双实例同步已跑通；跨电脑真实公网穿透、虚拟组网与多网卡选路仍在持续验证中。

---

## Test15 · 插件市场与播放体验

**从小面板底部的拼图按钮打开市场。** 在「发现」里点插件名，查看作者、版本、变更和所需权限。点「安装」后即在本机启用。下面两款插件随 Test15 提供，离线也可以安装。

| 插件 | 安装后的效果 |
| --- | --- |
| [观影休息提醒](market/packages/yiqikan.break/) | 默认累计观看 45 分钟后提醒你休息。暂停和缓冲不计时，房间里的朋友可以继续看。 |
| [弹幕舒适预设](market/packages/yiqikan.danmaku/) | 搭配内置 B 站弹幕，默认只用画面上方 40%，给字幕留出位置。可调整字号、区域、透明度和滚动时长。 |

市场只接受限定格式的 `.yqk.json`，不运行第三方脚本。仅手动刷新目录时访问 GitHub，目录请求不携带片单、播放记录或本地路径。[安装、撤权与版本回退](market/README.md) · [开发模板与索引生成](docs/MARKET.md)

Test15 还支持按 `Ctrl+F` 查找个人片单与回收站里的影片。锁定后移动鼠标只显示解锁键。移走正在播放的片单条目会停止这次播放，撤销后可自行决定是否重播。[更多变化与旧数据迁移](docs/TEST15_RELEASE.md)

## 版本下载

日常观影和建房只需下载客户端。自建独立服务或开发插件可另取 [Test15 独立服务端](https://github.com/shui-suan/yiqikan/releases/download/v0.8.0/Yiqikan-Server-Test15.zip) 和 [API 1 插件开发包](https://github.com/shui-suan/yiqikan/releases/download/v0.8.0/Yiqikan-Plugin-Kit-API1.zip)。[发布页](https://github.com/shui-suan/yiqikan/releases)提供校验文件和历史版本。

| Windows x64 预览版 | 对应构建 | 这一版可以做什么 |
| --- | --- | --- |
| [v0.8.0](https://github.com/shui-suan/yiqikan/releases/tag/v0.8.0) | [Test15](https://github.com/shui-suan/yiqikan/tree/v0.8.0) | 安装离线插件、搜索片单和回收站、用侧边三角收放窗口、锁定画面隐藏上下栏 |
| [v0.7.0](https://github.com/shui-suan/yiqikan/releases/tag/v0.7.0) | [Test14 Dock3](https://github.com/shui-suan/yiqikan/tree/v0.7.0) | 分离或挂载面板、用双进度条回看、设置房主控权、恢复误删的片单条目 |
| [v0.6.0](https://github.com/shui-suan/yiqikan/releases/tag/v0.6.0) | Test13 | 主动加入同看、把影片拖入房间片单、查看支持站点的公开评论 |
| [v0.5.0](https://github.com/shui-suan/yiqikan/releases/tag/v0.5.0) | Test11 | 在桌面小面板选片、按本机记录续播 |
| [v0.4.0](https://github.com/shui-suan/yiqikan/releases/tag/v0.4.0) | Test09 | 长按临时变速、滚轮调节、锁定画面操作 |

Test10 的续播和拖放功能随 v0.5.0 发布，Test12 的网页封面拖放修复随 v0.6.0 发布。[更早的预览版本](https://github.com/shui-suan/yiqikan/releases)仍可下载。

## 核心特性

- **桌面面板与原生 mpv 播放器**。面板可挂在放映窗左侧或右侧，也能拖到另一块屏幕。Test15 双窗模式下，放映窗侧边的箭头控制面板，面板侧边的箭头控制放映窗。点放映窗的 × 只暂停自己，点面板的 × 才退出程序。
- **个人片单与房间彻底隔离**：不进房间即可独立看片、攒片单；在房间内可随时切到「自己看」单看别的影片，**个人待播列表、本机文件路径与未分享的文件名绝不会自动发给房间**，退房也不会清空个人片单。
- **多种联机方式 + TLS 1.3 加密邀请**：支持**局域网**、**虚拟组网**（EasyTier / Tailscale / ZeroTier 等）、**TCP 端口映射**（FRP / 樱花穿透 / 花生壳等）以及**自建独立房间服务器**；桌面版 `YQK4-` 邀请全程采用 TLS 1.3 PSK 加密。
- **本地影片与在线视频兼顾**：
  - **本地文件**：房间只共享文件名（可选哈希隐藏），双方各自读取本地 `media` 目录中的同名影片，不上传视频数据；
  - **在线链接**：支持 `yt-dlp` 解析常见视频站以及保留完整签名参数的 MP4 / MKV / HLS 直链；收到陌生来源网址时会先弹窗等待确认。
- **模块化桥核心与零入侵扩展**：后端仅依赖 Python 标准库；核心只负责点播、个人片单和播控，同步房间与 B 站弹幕均为可开关插件。另提供 Chrome / Edge 扩展，**不改原网页、不拦截左键与中键**，可一键交由 `mpv` 播放或静默入队。

---

## 快速开始

### 方式一：Windows 桌面便携版（推荐）

运行环境：**Windows 10 / 11（x64）**，需系统已安装 [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/)（Windows 11 默认自带）。

1. 在[版本记录与下载](https://github.com/shui-suan/yiqikan/releases)中选择版本，下载文件名以 `Win64-Online.zip` 结尾的附件，完整解压到可写的新目录。请勿转发使用后的 `data/` 目录。
2. 首次运行时双击 `Setup.cmd`，联网下载并校验 mpv 和 yt-dlp（约 50 MB）。准备完成后双击 `Yiqikan.exe`，可用 `media/SyncCheck.mkv` 测试播放。以后直接运行 `Yiqikan.exe` 即可。离线准备方法见包内《先读我.txt》。
3. 点面板顶部的「房间」选择创建或加入。建房后私发以 `YQK4-` 开头的完整邀请，对方粘贴后即可进房。
4. 把影片拖到房间片单可以先推荐给朋友。选择「一起播放」后，等候中的朋友点「加入同看」即可跟上。建议双方使用同一版本。

普通观众只需客户端。自建独立房间时，请选用同一发布页的 `Yiqikan-Server-*.zip`，客户端和独立服务端一起升级。

#### 播放操作

- 同看时，默认所有同看成员都能暂停和跳转。房主可改为仅房主控制。
- 按住 Shift 拖进度条只改变自己的位置。回看同一部影片时，上方细轨表示房间进度，下方蓝色轨表示个人进度。点「回到房间」可以直接同步，也可以在落后时点「追赶」，领先时点「等房间」。
- 单击画面暂停或继续，双击切换全屏。按住鼠标左键或长按 → 临时加速，长按 ← 临时放慢。短按 ← 或 → 后退或前进 5 秒。
- 在画面左半边滚动鼠标滚轮调亮度，右半边调音量。点喇叭或按 M 切换静音。F 全屏，W 宽屏，P 画中画，L 锁定或解锁。
- 点「收起放映窗」可以隐藏画面并继续播放。片单按已播放和未播放分组，误拖到垃圾桶可在 5 秒内撤销，之后也能从对应的回收站恢复。
- Test15 修订版中，移动鼠标后点画面左侧或右侧中间的锁，或按 L。锁定期间上下栏保持隐藏，鼠标静止后锁也会隐去。
- 将正在播放的条目移入回收站会停播，不自动跳下一部。撤销只恢复条目，原文件不受影响。房间同看时请一并更新客户端和独立服务端。

#### 四种联机方式一览

| 模式 | 适用场景 | 说明 |
| --- | --- | --- |
| **局域网** | 同一个 Wi-Fi / 家庭网络 | 自动识别本机地址，也可手动指定网卡。 |
| **虚拟组网** | EasyTier / Tailscale / ZeroTier 等 | 双方先连上组网软件，房主选择对应的虚拟网卡 IPv4 地址建房。 |
| **端口映射** | FRP / 樱花穿透 / 花生壳等 TCP 转发 | 填写本地监听端口与穿透工具给出的外部地址；支持**先留空外部地址点「先启动本地监听」**，按界面显示的进程与端口建立隧道后再填回地址生成邀请（无需重开房）。 |
| **独立服务器** | 自己有公网 VPS | 运行独立服务端 `yiqikan-room.pyz`（需支持 TLS 1.3 + TLS-PSK 的 Python 3.13+），房主在桌面端填写服务器地址与连接码；房主离开后房间继续保留。 |

更详细的网络与穿透配置步骤见 [桌面版网络说明](packaging/desktop-network-guide.txt) 与 [独立服务端部署说明](packaging/secure-server-guide.txt)。

### 方式二：安装到已有 mpv + 浏览器扩展

如果你已经维护了一套自己的 `mpv` 配置，也可以直接以脚本插件方式使用：

- **mpv 脚本安装、快捷键、斜杠命令与 B 站弹幕**：见 [docs/mpv-plugin.md](docs/mpv-plugin.md)
- **Chrome / Edge 浏览器扩展（Manifest V3）**：见 [extension/README.md](extension/README.md)

---

## 安全与隐私边界

- **各自取流，不中转视频**：本地影片不离开你的硬盘；分享在线视频会把完整网址发送给同房成员，请勿分享带有个人登录态、Cookie 或私密访问凭证的链接。
- **陌生域名默认拦截**：房间成员分享不在信任列表中的网址时，接收方不会自动访问，需手动选择「仅允许本条」或「暂不播放」。
- **加密与服务端边界**：新版 `YQK4-` 邀请强制使用 TLS 1.3，不降级明文；旧版命令行 / 明文邀请仅限可信内网。使用自建独立服务端时，服务端可见同步状态与聊天内容，且同一连接码作用于该服务端实例，请只把连接码与邀请私发给信任的朋友。
- **不改动系统环境**：桌面便携版不会修改系统防火墙、不会代开内网穿透，也不会改动电脑上原有的 `mpv` 配置。

---

## 已知问题与限制

- 在 v0.6.0 和 v0.7.0 中，部分在线视频连续切换清晰度时，播放器可能卡住或退出。
- **跨网真机反馈不足**：当前自动化验收覆盖本机双实例、模拟 TCP 端口映射和独立服务端；真实跨电脑、公网穿透和多网卡选路仍欢迎实测反馈。
- **桌面窗口交互待复测**：画面上的单击、双击、长按和滚轮改由窗口程序识别，还需在真实鼠标下复测；多显示器不同缩放比例（DPI）尚未在真机上完整验证（详见 [desktop/host/README.md](desktop/host/README.md)）。
- **Python 版本要求**：`mpv` 本机桥与插件脚本兼容 **Python 3.8+**；新版加密独立房间服务端依赖 TLS-PSK，需要 **Python 3.13+**。
- **协议兼容性**：采用自研同步协议，**不与 Syncplay 互通**，但可在同一套 `mpv` 中与 Syncplay 共存（检测到 Syncplay 启动时插件自动退让）。

---

## 仓库结构

| 目录 / 文件 | 说明 |
| --- | --- |
| `scripts/yiqikan/` | 后端核心：mpv 入口脚本、本机桥、个人待播队列、同步房间/弹幕插件、独立服务端（纯 Python 标准库） |
| [script-opts/yiqikan.conf](script-opts/yiqikan.conf) | `mpv` 插件配置模板（附完整中文注释） |
| [desktop/host/](desktop/host/README.md) | Windows 桌面窗口宿主（C# WinForms + WebView2 + 内嵌 `mpv`） |
| [desktop/app/](desktop/app/ui/README.md) | 桌面前端正式界面（含主题变量 `theme.css` 与本地离线预览入口 [preview.html](desktop/app/ui/preview.html)） |
| [extension/](extension/README.md) | Chrome / Edge 浏览器扩展（Manifest V3） |
| [market/](market/) | 插件清单、离线模板、[静态索引生成工具](tools/build_market.py) |
| [packaging/](packaging/BUILD.md) | Windows 便携包与独立服务端构建脚本、依赖哈希与[第三方组件清单](packaging/THIRD_PARTY.md) |
| `docs/` | [本机桥协议 v1.4](docs/BRIDGE_PROTOCOL.md)、[房间同步协议](docs/PROTOCOL.md)、[mpv 插件使用指南](docs/mpv-plugin.md) |
| `tests/`、`acceptance/` | 单元/集成测试（[tests/README.md](tests/README.md)）与独立验收套件（[acceptance/README.md](acceptance/README.md)） |

---

## 从源码构建与测试

- **仅构建独立房间服务端**（纯标准库，跨平台，无需 Windows 或外部二进制）：
  ```sh
  python -B packaging/build_desktop.py --server-only
  ```
- **构建 Windows x64 桌面便携包**：需要 Windows 自带 .NET Framework 4.x 编译器及外部运行时依赖（`mpv`、`yt-dlp`、嵌入版 Python、WebView2 SDK），完整步骤与哈希校验见 [packaging/BUILD.md](packaging/BUILD.md)。
- **离线预览前端界面**：直接用浏览器打开 [desktop/app/ui/preview.html](desktop/app/ui/preview.html)，顶部工具栏可切换 7 种演示场景（正式桌面包不含模拟数据）。
- **运行自动化测试**：见 [tests/README.md](tests/README.md) 与 [acceptance/README.md](acceptance/README.md)。

---

## 问题反馈

欢迎通过 Issue 反馈问题与建议。提交 Bug 时请尽量附上：
- 操作系统版本、两端使用的版本与连接方式；
- 复现步骤与界面错误提示。

> **隐私提醒**：截图与日志请务必遮挡 `YQK4-` 邀请码、服务端连接码、私人 IP/域名及含访问签名的视频链接参数，切勿上传运行后的 `data/` 目录或包含登录信息的浏览器配置。

---

## 许可证与第三方组件

- 本项目自有代码采用 [GNU 通用公共许可证第 3 版（GPL-3.0）](LICENSE)。
- 联网便携版随附 CPython 嵌入版和 WebView2 SDK 组件。首次运行准备脚本时，脚本从上游下载并校验 mpv 和 yt-dlp。实际下载地址和校验值见包内的 `setup_media.py`，构建依赖见 [第三方组件清单](packaging/THIRD_PARTY.md)。
