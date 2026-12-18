# 一起看桌面 UI（`desktop/app/ui/` · Test10 轻量化重构）

本目录为桌面版前端正式页面模块，遵循 [BRIDGE_PROTOCOL.md](../../../docs/BRIDGE_PROTOCOL.md) v1.4。

## 文件清单
- `theme.css`：轻量化视觉令牌，集中管理 `auto`（未播浅纸、播片柔暗）、`light`（浅色）与 `dark`（雾灰轻暗）三档外观，兼容 `controls.css` 与 `network.css`。
- `ui.css`：单一空间骨架样式。`#yqk-landing`、`#video-slot` 与 `#yqk-deck` 共处于 `#yqk-stage`，`#yqk-side` 固定在右侧，切视图不销毁聊天栏。
- `icons.js`：本地细描边 SVG 图标与字母圆形头像生成器（零外部依赖）。
- `ui.js`：正式 UI 模块，导出 `window.YqkUI.mount(root, client)`，返回：
  ```js
  { unmount, refresh, closeDrawer, getState, setTheme, setDropState, resolveDropMode, openBrowse, openPlayer, openJoinWithInvite, openUrlWithValue }
  ```
- `mock-client.js` & `preview.html`：独立离线演示入口（正式 `desktop/app/index.html` 不引入）。

## Test10 组件与接口约定（第一、二阶段）

### 1. 保留的全部稳定 DOM 节点（供 `client.js`、`controls.js` 与宿主使用）
- 布局与观察节点：`#yqk-shell`、`#yqk-header`、`#yqk-toast`、`#yqk-main`、`#yqk-stage`、`#yqk-stage-banner`、`#yqk-landing`、`#video-slot`、`#yqk-drop-zone`（标记 `data-video-hole`）、`#yqk-deck`、`#yqk-side`、`#yqk-nav`、`#yqk-drawer`、`#yqk-side-body`、`#yqk-chat-input`、`#yqk-messages`、`#yqk-room-members`。
- 播控稳定节点：`#yqk-deck-title`、`#yqk-deck-buf`、`#yqk-deck-right`、`#yqk-seek`、`#yqk-seek-room`、`#yqk-btn-toggle`、`#yqk-btn-back10`、`#yqk-btn-fwd10`、`#yqk-time-cur`、`#yqk-time-dur`、`#yqk-time-room`、`#yqk-btn-rate`、`#yqk-btn-sub`、`#yqk-btn-fs`。
- **迷你小窗与截帧过渡（第二阶段）**：
  - 播片切回选片时，直接将**同一个 `#video-slot` 节点**通过 `.yqk-stage.has-mini-video` 定位到右上角 `224×126` 迷你位，小窗正下方紧贴 `.yqk-mini-dock-ctrl`（`-5 / ▶ / +5`，HWND-safe 不重叠）；
  - 切换大画面 ↔ 小窗时优先委托 `client.beginVideoTransition({ fromRect, toView, applyLayout })`；若未提供则自动按四步执行：80ms 超时调 `window.snapshot` 盖住起点 → `await client.coverVideo?.(true)` → 切换布局并用 `.yqk-flip-ghost`（标记 `data-video-hole`）做 220ms 缩放位移 → `await client.coverVideo?.(false)` 收到回执后再淡出撤图（并派发 `yqk-transition-start` / `yqk-transition-end`），超时/失败或开启「减少动态效果」自动降级，换片/断线/卸载立即释放内存图。
- **动态分裂拖放区（第二阶段）**：
  - `client.js` 接管原生文件拖放时，调用 `ui.setDropState({ active, side, scope })` 显示/高亮分裂落点区（大屏/大厅为底部浮岛，小窗态精确贴合右上角小窗），调用 `ui.resolveDropMode(e.clientX, e.clientY)` 取得 `"play"` 或 `"queue"`；
  - `ui.js` 监听 `window.drag` `{ active }` 事件：`active: true` 时自动以 80ms 超时取 `window.snapshot` 垫在 `.yqk-drag-backdrop`（位于 `#yqk-drop-zone` 之下且不拦截拖放事件），`active: false` / 断线 / 换片立即释放，确保挖空期间画面不发黑。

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
