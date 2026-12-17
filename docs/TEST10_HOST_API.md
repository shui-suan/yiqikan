# Test10 底层接口约定（Claude 负责实现）

页面通过现有的 `client.request(type, payload)` 和 `client.onEvent` 使用下面这些能力。页面永远拿不到本机路径和令牌，这条不变。

## 一、观看历史（后端本机桥）

只存在本机数据目录的 `history.json`，不进房间、不发给任何人。最多 50 条，按最后观看时间排序。

记录规则：
- 影片放到 10 秒以后才记，太短的片段（总长 < 60 秒）不记。
- 播放中每 15 秒、暂停、换片、关闭时更新一次位置。
- 看过 95%，或剩下的不到 60 秒且不到总长的 10%，算看完：`done: true`，「继续看」不再显示它，下次打开从头开始。没看完的从记录位置往前 2 秒接着放。
- 播放中清除了当前这部的记录（或清空全部），这次播放不会再把它写回来；换下一部片才重新开始记。
- 房间里同看也记，记的是本机实际播放的位置。
- 配置项 `watch_history=no` 可整体关闭，关闭后不记也不显示。

| 请求 | 参数 | 返回 |
|---|---|---|
| `history.list` | `{ "limit?": 20 }` | `{ "enabled": true, "items": [条目…] }` |
| `history.resume` | `{ "id": "h_…", "trust_once?", "trust_host?" }` | 同 `open`：从记录的位置开始播放，不加进片单。在房间里等同于「自己看」打开。陌生网站和 `open` 一样先返回 `UNTRUSTED_DOMAIN` + `host`，确认后带 `trust_once` / `trust_host` 重发 |
| `history.remove` | `{ "id": "h_…" }` | `{ "items": [...] }` |
| `history.clear` | `{}` | `{ "items": [] }` |

条目：
```json
{ "id": "h_3f2a…", "title": "星际穿越", "kind": "file 或 url", "host": "bilibili.com（仅网页）",
  "pos": 1938.2, "dur": 10140.0, "updated": 1765982400, "done": false }
```
- `title` 遵守 `filename_privacy`：隐藏文件名模式下给的是和片单一样的代号。网页标题里带网址或路径时改用网站名。
- `host` 去掉了开头的 `www.`；本地文件没有这个字段。条目里没有路径和完整网址。
- 不存在的 `id` 返回 `BAD_REQUEST`；关闭观看历史后 `history.resume` 也返回 `BAD_REQUEST`。
- 推送 `history.updated`：内容同 `history.list`，只在新增、看完、删除、清空时推，播放中的位置变化不推（避免每 15 秒刷新首页）。需要实时进度看 `playback.updated`。
- `hello` 的 `snapshot` 里加 `history`（同 `history.list` 前 20 条），首页启动不用再单独请求。

## 二、首帧就绪（后端本机桥）

`playback.updated` 新增两个字段：
- `ready`：开始换片（mpv `start-file`）时变 `false`，mpv 发出 `playback-restart`（第一帧已出）后变 `true`。纯音频文件加载完就是 `true`。之后拖进度不会再变回 `false`，拖动中的等待看 `buffering`。没有在放东西时是 `false`。
- `has_video`：当前文件有没有画面。加载完以前按有画面算（`true`），确认是纯音频后变 `false`。

开播过渡：页面先放自己的暗场 / 加载状态，等 `ready: true` 再露出画面。超过 10 秒还没就绪，页面直接露出并显示缓冲中。

## 三、画面遮盖和截帧（桌面窗口程序）

`window.video` 新增可选参数 `cover`：
- `cover: true`：画面窗口照常摆到给定位置，mpv 继续播放、继续渲染，但整块挖空不显示，露出底下的网页。
- `cover: false`（默认）：露出画面。这个请求会等 mpv 在新位置画好以后才返回，页面收到返回再撤掉截图，就不会闪黑。

新增 `window.snapshot`：
- 参数 `{ "max_width?": 960 }`，返回 `{ "url": "data:image/jpeg;base64,…", "width": 960, "height": 540 }`。
- 只截播放器自己的画面，不截屏幕上叠在它上面的其他窗口；截图只在内存里，不落盘。
- 没有画面时返回错误 `NO_VIDEO`。目标耗时 30–60 毫秒，页面超过 80 毫秒没拿到就直接改用淡入淡出。

大画面 ↔ 右上角小窗的推荐顺序：
1. `window.snapshot` 拿到截图，页面把截图盖在当前画面位置。
2. `window.video { 终点位置, cover: true }`。
3. 页面把截图从起点动画到终点。
4. `window.video { 终点位置, cover: false }`，返回后撤掉截图。

## 四、拖到画面上（桌面窗口程序）

画面是独立窗口，网页本来收不到拖到画面上的文件。约定：
- 文件拖进画面区域时，窗口程序自动把画面挖空，让网页收到正常的 HTML5 拖放事件，并推送 `window.drag { "active": true }`。
- 页面照常显示「立即播放 | 加入片单」分区，松手后走现有的 `window.drop { mode }`（附带 File 对象，路径由窗口程序自己取）。
- 拖出窗口或松手后，窗口程序恢复画面，推送 `window.drag { "active": false }`。
- 页面可以在 `active: true` 时用 `window.snapshot` 的截图垫在分区下面，看起来画面没消失。

## 五、需要页面配合的地方

- 没加载影片时 `window.video { visible: false }`（现在已经这样做）。
- 过渡期间不要连续高频发 `window.video`，一次过渡最多三次：开始挖空、终点挖空、终点露出。
- 浮在画面上的播控、胶囊、拖放分区继续用现有的 `holes` 挖洞。
