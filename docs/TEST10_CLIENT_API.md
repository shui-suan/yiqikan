# Test10 桌面接入约定

> **历史归档 · Test10**　本文保留当时的版本与操作。当前用法请看[文档导航](README.md)和[使用指南](GUIDE.md)。

配合窗口分支的 `docs/TEST10_HOST_API.md` 使用。页面通过 `client.request` 发请求，通过 `client.onEvent` 收取 `{ type, payload }`。以下为联调目标，完成情况以分支实测为准。

## 观看历史

- 窗口订阅独立的 `history` 主题，`control.py` 将 `history.updated` 映射到该主题。前端读 `hello.snapshot.history`、`state.snapshot.history` 和 `history.updated` 的 `payload`。三者均为 `{enabled, items}`。缺失或禁用时隐藏历史及续播区，不影响个人片单。
- 首页按最近观看顺序选第一条未看完且有进度的记录。进入完整历史页、从播放回列表时按需请求 `history.list {limit:50}`，不按秒重建列表。常规进度推送不改变视图、选择、草稿或焦点。
- `history.resume {id}` 沿用 `open` 的成功及错误语义。若收到 `UNTRUSTED_DOMAIN`，显示返回的域名，得到用户确认后以同一 ID 附加 `trust_once:true, trust_host` 重试。取消、找不到文件或加载失败时保留列表，不因此离开房间同步。成功续播只改变本机进度。
- `history.remove {id}` 和 `history.clear {}` 返回的 `items` 替换列表，缺少 `enabled` 时保留原开关。播放中清除记录不能让同一播放会话的下一次定时保存立刻把记录加回来。
- 建议按已播比例达到 95% 或剩余不足 `min(60 秒, 总长 × 10%)` 判断完播。90 秒短片看到 35 秒仍应可以续播。历史不向房间广播，不携带路径、原始网址、签名参数或凭据。

## 窗口与页面

- 页面保留同一个 `#video-slot` 节点。小窗切换只改变布局，不触发重新开片、暂停、追赶或回房。新浮层可标记 `data-video-hole`。改变位置或可见性后从根节点发 `yqk-layout`。只有 `client.js` 向宿主发送 `window.video`。
- `ui.js` 的 `applyPlayback` 保留 `loading`、`ready`、`has_video`。缺少新字段时按原版的 `loaded` 显示，不额外等待。无片时隐藏画面。已加载且 `ready === false` 时由客户端暂时遮盖，纯音频单独展示状态。换片、断线或退出时作废上一轮等待和截图。普通 seek 不重新播放进场动画。
- `window.snapshot` 只取播放画面，超时或失败就淡入淡出。画面移动完成并收到解除遮盖的回执后移除过渡图。截图只保留在内存，不进入日志和历史。
- 桌面端拖放与非输入区粘贴由 `client.js` 统一接收。聊天、文本框和可编辑区域保留原生粘贴。文件经现有 `window.drop` 的附加对象传递，`mode` 仅取 `play` 或 `queue`。加入个人片单不切换画面，不自动分享。房间推荐须明确选中房间目标。
