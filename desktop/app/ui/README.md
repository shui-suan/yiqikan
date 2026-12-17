# 一起看桌面 UI（`desktop/app/ui/` · Test10 轻量化重构）

本目录为桌面版前端正式页面模块，遵循 [BRIDGE_PROTOCOL.md](../../../docs/BRIDGE_PROTOCOL.md) v1.4。

## 文件清单
- `theme.css`：轻量化视觉令牌，集中管理 `auto`（未播浅纸、播片柔暗）、`light`（浅色）与 `dark`（雾灰轻暗）三档外观，兼容 `controls.css` 与 `network.css`。
- `ui.css`：单一空间骨架样式。`#yqk-landing`、`#video-slot` 与 `#yqk-deck` 共处于 `#yqk-stage`，`#yqk-side` 固定在右侧，切视图不销毁聊天栏。
- `icons.js`：本地细描边 SVG 图标与字母圆形头像生成器（零外部依赖）。
- `ui.js`：正式 UI 模块，导出 `window.YqkUI.mount(root, client)`，返回：
  ```js
  { unmount, refresh, closeDrawer, getState, setTheme, openBrowse, openPlayer, openJoinWithInvite, openUrlWithValue }
  ```
- `mock-client.js` & `preview.html`：独立离线演示入口（正式 `desktop/app/index.html` 不引入）。

## Test10 第一阶段组件与接口约定

### 1. 保留的全部稳定 DOM 节点（供 `client.js`、`controls.js` 与宿主使用）
- 布局与观察节点：`#yqk-shell`、`#yqk-header`、`#yqk-toast`、`#yqk-main`、`#yqk-stage`、`#yqk-stage-banner`、`#yqk-landing`、`#video-slot`、`#yqk-deck`、`#yqk-side`、`#yqk-nav`、`#yqk-drawer`、`#yqk-side-body`、`#yqk-chat-input`、`#yqk-messages`、`#yqk-room-members`。
- 播控稳定节点：`#yqk-deck-title`、`#yqk-deck-buf`、`#yqk-deck-right`、`#yqk-seek`、`#yqk-seek-room`、`#yqk-btn-toggle`、`#yqk-btn-back10`、`#yqk-btn-fwd10`、`#yqk-time-cur`、`#yqk-time-dur`、`#yqk-time-room`、`#yqk-btn-rate`、`#yqk-btn-sub`、`#yqk-btn-fs`。
- 第二阶段预留设计：播片切回选片时，直接将**同一个 `#video-slot` 节点**通过 `.yqk-stage.has-mini-video` 定位到右上角 `224×126` 小窗位（`#yqk-landing` 右侧留空 `.yqk-mini-spacer`，控件放左侧 HWND-safe 不重叠），后续拖放分裂浮层标记 `data-video-hole` 供 `client.js` 挖洞。

### 2. 与后端和客户端对齐的接口（遵循 `docs/TEST10_HOST_API.md` & `docs/TEST10_CLIENT_API.md`）
- **观看历史**：
  - `hello` / `state.snapshot` 附带 `snapshot.history: { enabled, items }`；事件 `history.updated` 载荷同 `history.list`。
  - 首页「继续观看」只取第一条 `!done && pos > 0` 的记录；`enabled: false` 整体隐藏；从播放回选片或展开历史时按需请求 `history.list { limit: 50 }`，不按秒重建。
  - `history.resume { id }` 支持陌生域名 `UNTRUSTED_DOMAIN` 确认重试；失败或取消时保留原列表与房间同步状态。
  - `history.remove` / `history.clear` 用返回的 `items` 直接刷新列表并保留原 `enabled` 开关。
- **首帧就绪与纯音频**：
  - `applyPlayback` 保留 `loading`、`ready` 与 `has_video`：`loaded && has_video && ready === false` 时暗场等待（10 秒超时兜底露出，断线立即作废）；纯音频（`has_video === false`）在 `#video-slot` 内展示独立音频状态。

### 3. 单一入口与视图解耦规则
- 切视图（`go-home` / `go-player` / `openBrowse` / `openPlayer`）绝不暂停播放或改写房间进度。
- 未加载影片时隐藏 `#video-slot` 与 `#yqk-deck`：单人时收起右侧栏展示首页（继续观看 + 我的片单）；进房后自动展开右侧社交栏，左主区为房间大厅（房间片单 / 我的片单）。
- 顶栏右侧为唯一房间入口（加入/创建 ↔ 人数/邀请/自己看/退房）；所有表单统一收口至 `#yqk-drawer`；「点我准备」仅位于房间成员区；「回到房间 / 智能追赶」仅位于 `#yqk-stage-banner`。
- `client.js` 全局 `Ctrl+V` 智能识别后，可直接调用 `ui.openJoinWithInvite(text)` 或 `ui.openUrlWithValue(url)` 唤起对应表单。

## 独立预览演示步骤
直接打开 `preview.html`，顶部可切换 9 种状态（含「续播首页」「房间大厅」）以及「自动 / 浅色 / 深色」三档外观。
