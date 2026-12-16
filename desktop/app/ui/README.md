# 一起看桌面 UI（`desktop/app/ui/`）接入与演示说明

本目录为桌面版前端正式页面模块，遵循 [BRIDGE_PROTOCOL.md](../../../docs/BRIDGE_PROTOCOL.md) v1.4。

## 文件清单
- `theme.css`：全部颜色、字号、圆角、间距、布局尺寸令牌（后续风格化只需改此文件）。
- `ui.css`：普通窗口布局与组件样式：
  - 私人观看/缺片/断线提示条固定在 `#video-slot` 上方；
  - 播控条固定在 `#video-slot` 下方；
  - 建房、加入、邀请、分享确认、粘贴链接、陌生域名确认、退房确认均在右侧侧栏内嵌抽屉展开。
- `controls.js`、`controls.css` 处理播放菜单、滚轮和沉浸模式。全屏、宽屏和置顶小窗保持视频区域不变。宿主按 `window.video.holes` 传入的矩形裁出控件区域，闲置 2.5 秒后收起。输入、拖动和选择期间保持可见。
- `icons.js`：本地内联 SVG 矢量图标与头像生成器（零外部依赖）。
- `ui.js`：正式 UI 模块，导出 `window.YqkUI.mount(root, client)`，**不含任何模拟数据、虚构封面、上次进度或房主标记**。
- `mock-client.js` & `preview.html`：独立预览入口（仅用于离线演示，正式 `desktop/app/index.html` 不引入）。

## 正式接入方式（供 `desktop/app/index.html` 与 `client.js`）
1. 依次加载 `theme.css`、`ui.css`、`icons.js`、`../network.css`、`../network.js`、`controls.css`、`controls.js`、`ui.js`。路径以本目录为基准。
2. 挂载界面：
   ```js
   const ui = window.YqkUI.mount(document.getElementById("app"), client);
   ```
3. 画面槽位 `#video-slot`：
   - `#video-slot` 在 `mount()` 时创建并**保持 DOM 节点稳定不销毁重建**，可直接安全挂载 `ResizeObserver`。
   - 切回首页时其父容器 `#yqk-main` 设为 `hidden`，`#video-slot` 尺寸归零，宿主据此隐藏 `mpv` 画面。
4. `ui.js` 使用的 `client.request(type, payload)` 清单：
   - **桥协议 v1.4**：`hello`、`open`（含 `trust_once / trust_host`）、`queue.list`、`queue.add`、`queue.select`（含 `trust_once / trust_host`）、`queue.remove`、`queue.clear`、`control.toggle_pause`、`control.seek`、`control.rate`、`control.sub_visibility`、`plugin.toggle`
   - **桌面播控扩展** 使用 `control.volume`、`control.mute`、`control.brightness`、`control.qualities`、`control.quality` 和弹幕插件的 `settings` 操作。
   - **窗口宿主操作**：`window.open_files`（`{ mode: "play" | "queue" }`，路径留在宿主）、`window.fullscreen`、`window.pip`、`window.wide`、`window.copy_text`、`window.networks`（网卡名、IPv4 地址和分类）
   - **同步插件操作（`plugin.call`，`plugin_id: "sync"`）**：`room.create`、`room.join`、`room.leave`、`room.ready`、`room.chat`、`room.share`、`room.private`（切到自己看，须后台确认 `following: false`）、`room.catchup`、`room.cancel_catchup`、`room.back`、`room.select`、`room.remove`、`room.osd_chat`、`room.rescan`
5. `ui.js` 订阅的 `client.onEvent({ type, payload })` 事件：
   - `state.snapshot`、`playback.updated`、`queue.updated`、`ui.toast`、`connection.state`、`window.fullscreen_changed`
   - `plugin.event`（`plugin_id: "sync"`：`room.state`、`room.members`、`room.playlist`、`room.chat`、`room.missing_file`、`room.disconnected`）

## Test05 建房

首页、侧栏和预览页共用 `YqkNetwork`。提交 `room.create` 时附加下表参数。各模式都传 `name` 和 `room`。从 `room.join` 进入时只传昵称和完整的 `invite`。

| mode | 额外参数 |
|---|---|
| lan | address 可留空自动选择 |
| vpn | address 为本机虚拟网卡 IPv4 |
| map | address 为本机转发目标，local_port 为监听端口，external 可留空，隧道建立后从邀请面板填写 |
| server | external 为独立服务端地址及端口，code 为实例连接码 |

端口映射房主的 `invitation` 响应包含 `mapping.local`、`mapping.process`、`mapping.pid`。邀请为空时可以先启动穿透工具。使用 `room.set_external` 提交外部地址，返回的 `invitation` 用于复制。更新地址不改变连接码。

连接完成前保留输入表单，失败时允许修改重试。不要将连接码或邀请写进日志、广播和预览数据。

## Test06 房间网址确认

正式桌面页收到 `room.state.untrusted` 后，在画面上方显示完整域名。仅允许本条时通过 `room.trust` 提交本机弹出的条目编号、域名和一次性确认值。暂不播放会切换到自己看。房间换片后旧确认无效。加载失败时显示重试按钮。

## 独立预览演示步骤
1. 双击打开 `preview.html`（直接本地 `file://` 打开即可）。
2. 顶部预览条可一键切换 7 种验收场景：空状态首页 → 个人观影 → 房间同看 → 房间内自己看 → 陌生域名确认 → 缺片提示 → 断线状态。
3. 可直接体验：点「自己看 / 房间同看」切换、在房间内点我的片单触发「只有你在看」横幅、点「分享到房间」测试取消/仅入房间片单/一起播放、点「退房」验证个人片单保留、在聊天框输入空格验证不会误触发视频暂停。
