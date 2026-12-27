# yiqikan 桥协议与插件接口规范 v1（`yqk-bridge/1`）

Test15 增加仅桌面本机可用的 [market.* 请求和变更事件](MARKET.md#桥请求)。原有 `plugin.list`、`plugin.call` 和 `plugin.toggle` 继续管理受信任的内置插件。市场包不能调用这些接口。

> 状态：**v1.4（已锁定）**，桌面版、本机桥和浏览器扩展均以本版为准。  
> 适用范围：极简重构后的「无头桥核心 ↔ 外部入口（浏览器扩展/侧边栏/CLI）↔ 播放端点（`mpv` 等）↔ 功能插件（同步房间、弹幕、票根等）」。  
> 与现有 [PROTOCOL.md](PROTOCOL.md) 的关系：本文为**全新自研的本机桥接与插件协议**；原有房间联机协议继续归属 **1 号插件（`plugin:sync`）** 独立使用与演进，互不绑死。

---

## 1. 设计原则与红线

1. **单机优先，个人与房间彻底隔离**：未启用任何插件、未连接同步服务器时，核心必须独立完成「打开媒体、播放控制、个人待播队列、本地文件播放」。**个人片单（`local`）与房间片单（`room`）完全独立：退出房间绝不清空个人片单；个人待播队列中的条目绝不自动共享到房间，仅在用户显式分享时进入房间。**
2. **纯标准库，零外部依赖**：桥核心与本机转发器均只使用 Python 3.8+ 标准库。
3. **单一队列真相源与安全文件锁**：安装桥后，个人待播队列只落盘于本机唯一文件（`queue.json`），避免浏览器与本机各存一份打架；所有对 `queue.json` 的跨进程读写统一加独立锁文件 `queue.lock`（Windows 使用标准库 `msvcrt.locking`，POSIX 使用 `fcntl.flock`），写入临时文件后 `os.replace` 原子替换 `queue.json`。未安装桥时浏览器扩展才暂存本地，装桥后按条目 `client_item_id` 幂等迁移。
4. **进程解耦、按需拉起与零入侵网页**：无头桥与 `mpv` 以独立分离进程（Detached）运行，**关闭浏览器不得连带关闭 `mpv` 或断开房间**；**仅打开侧边栏查看/管理片单时，严禁自动启动 `mpv`**，仅在显式发起播放（`open` / `queue.select`）时才按需拉起 `mpv`；浏览器扩展默认 **100% 保留网页原有左键/中键行为，不篡改网页 DOM**，仅在用户显式触发时通过 `activeTab` 读取当前进度。
5. **严格安全与公开合规边界**：
   - 严禁透传裸 `mpv` 命令或执行任意系统命令，一切播控走白名单指令。
   - **保留现有域名白名单（`trusted_domains`）**：无论来自本地入口还是远端房间，陌生域名首次播放必须经用户显式确认（返回 `UNTRUSTED_DOMAIN` + `host`，确认后携带 `trust_once: true` 与可选 `trust_host` 重试；若短链接跳转后最终域名与授权域名不符，须重新询问）。
   - 绝不采集、传递或持久化任何网站的登录 Cookie / 鉴权头；网址仅传规范化后的 `http/https` 原网页链接（绝不跨网络传过期流直链）。
   - **本地路径边界**：`local_path` 允许保存在本机核心内存与仅当前用户可读的本机私有队列文件 `queue.json` 中（确保重启后可续播本地文件）；但**任何对外输出（跨网络、同步房间、可分享票根、浏览器扩展侧边栏展示）均必须统一剥离 `local_path`**，仅保留经 `privacy_name` 处理后的 `name`、`size`、`dur`。
   - 所有跨边界文本须经 `clean_text` 过滤控制字符与双向覆写字符；**网址长度上限 2000 字符（超过必须明确拒绝返回 `INVALID_MEDIA`，严禁静默截断破坏链接）**；**单条消息硬上限 64 KB（65,536 字节），发送方须在发出前完成最终 UTF-8 字节校验，队列收发按实际 UTF-8 字节数动态分批（单帧安全预算 ≤ 48 KB = 49,152 字节），超限单条直接拒绝并保留提示，不得静默丢弃**。
6. **向前兼容**：所有消息携带版本号 `v: 1`；接收方遇到**不认识的消息类型或字段必须静默忽略**，不得断开连接或崩溃。

---

## 2. 总体拓扑与传输层

```text
[Chrome/Edge 扩展 & 侧边栏]        [CLI / 自动化测试 / 未来外部入口]
            │ (Native Messaging: 4B 小端长度 + JSON)      │
            ▼                                              │
  [薄转发器 native_host.py]                                │
    ├─ 桥未启动 + 仅 queue.add ──► 锁 queue.lock 原子写 queue.json 后退出（不启 mpv）
    ├─ 桥未启动 + 侧边栏/查改片单 ► 待机态 standby：直读/改 queue.json（绝不启 mpv）
    ├─ 桥未启动 + open/select  ──► Detached 启动无头桥与 mpv，确认加载后再响应
    └─ 桥已启动                ──► 直连本机命名管道并双向转发（live 态）
            │                                              │
            └────────────────────┬─────────────────────────┘
                                 ▼  (本地 NDJSON：Windows Named Pipe / Unix Socket + Token)
               ══════════【无头桥核心 Bridge Core】══════════
                 · 单线程 asyncio.Queue 串行调度（保留 Companion.queue 模型）
                 · 个人队列管理 / 媒体状态 / 播控防回环（origin）
                 · 插件总线（同步房间 / 弹幕 / 票根...，异常隔离）
               ═════════════════════╤═══════════════════════
                                    │ (Driver 白名单契约)
                                    ▼
                 [播放端点 Driver]  首期：mpv（JSON IPC + 薄 main.lua）
                                    预留：browser（标签页 <video>，供会员/版权片）
```

### 2.1 本机实例发现、三级启动策略与安全鉴权

桥核心启动时，在仅当前用户可读的运行态目录写入 `runtime.json`（Windows 默认 `%LOCALAPPDATA%\yiqikan\runtime.json`，测试可通过环境变量 `YQK_RUNTIME_DIR` 覆盖）：

```json
{
  "v": 1,
  "instance_id": "yqk-8f3a1c",
  "pid": 12345,
  "mpv_pid": 12340,
  "transport": "pipe",
  "endpoint": "\\\\.\\pipe\\yiqikan-bridge-12340",
  "token": "<32字节随机十六进制>",
  "started_at": 1765635600
}
```

- **传输层定稿**：**Windows 统一使用 Named Pipe（`\\.\pipe\yiqikan-bridge-<pid>`）+ 随机 `token`，暂不增加 TCP**；Linux/macOS 使用权限 `0600` 的 Unix Domain Socket + `token`。
- **`native_host.py` 三级按需启动规则**：
  1. **短命令静默入队**：扩展使用 `sendNativeMessage` 发单条 `queue.add`。若桥已运行则转发给桥；若桥未运行，直接锁 `queue.lock` 原子写入 `queue.json` 并返回 `res` 后退出，**不拉起桥和 `mpv`**。
  2. **侧边栏待机托管（`mode: "standby"`）**：用户仅打开侧边栏查看或整理片单时，若本机无活跃桥/`mpv`，`native_host.py` **不启动 `mpv`**，直接以 `standby` 模式响应 `hello / queue.list / queue.add / queue.remove / queue.clear`，直接读写受锁保护的 `queue.json`（快照中 `mpv_running: false`）。
  3. **显式开播唤醒（`mode: "live"`）**：仅当收到 `open` 或 `queue.select` 且本机无活跃桥时，`native_host.py` 才以 **Detached 独立进程**启动无头桥与 `mpv`，连上命名管道转为 `live` 态。若 `mpv` 本身已通过双击本地文件启动，则直接进入 `live` 态。
- **多 `mpv` 实例共存**：每个 `mpv` 各自绑定独立的桥实例；`runtime.json` 记录活跃实例列表与 `default_instance_id`（最近聚焦或最新启动者），互不关闭对方进程。
- **消息帧格式**：
  - 浏览器扩展 ↔ `native_host.py`：Chrome/Edge 原生消息规范（4 字节小端无符号整数长度 + UTF-8 JSON）。
  - `native_host.py` / 测试客户端 ↔ 桥核心：每行一个 UTF-8 JSON（NDJSON，`\n` 结尾，**单行严格 ≤ 64 KB**）。

---

## 3. 协议一：入口 ↔ 无头桥（Client Wire Protocol）

### 3.1 统一消息信封

每条消息均包含基础字段，按角色分为 **请求（`req`）**、**响应（`res`）**、**推送事件（`evt`）**：

```json
// 客户端 → 桥（请求）
{
  "v": 1,
  "kind": "req",
  "id": "r-101",
  "type": "queue.add",
  "origin": "entry:browser-ext",
  "payload": { ... }
}

// 桥 → 客户端（响应）
{
  "v": 1,
  "kind": "res",
  "id": "r-101",
  "ok": true,
  "data": { ... },
  "error": null
}

// 桥 → 客户端（主动推送事件）
{
  "v": 1,
  "kind": "evt",
  "seq": 42,
  "type": "state.updated",
  "payload": { ... }
}
```

失败响应统一格式：
```json
{
  "v": 1,
  "kind": "res",
  "id": "r-101",
  "ok": false,
  "data": null,
  "error": { "code": "UNTRUSTED_DOMAIN", "message": "网址不在信任列表中，需确认后再播放" }
}
```
> 扩展字段约定：`UNTRUSTED_DOMAIN` 附带 `host`；批量 `queue.add` 某条校验失败时附带 **`index`（0-based 整数，指向出错条目在本次 `items` 数组中的下标）**。

标准错误码：`BAD_REQUEST`、`UNAUTHORIZED`、`UNSUPPORTED_VERSION`、`INVALID_MEDIA`、`MESSAGE_TOO_LARGE`、`UNTRUSTED_DOMAIN`（附带 `host` 字段供 UI 提示确认）、`FILE_NOT_FOUND`、`LOAD_FAILED`、`LOAD_TIMEOUT`、`PLAYER_UNAVAILABLE`、`PLUGIN_NOT_FOUND`、`REJECTED_BY_PLUGIN`、`INTERNAL_ERROR`。

---

### 3.2 统一媒体项结构（`MediaItem`）

承接并扩展 `common.validate_item`，同时兼顾单机本机绝对路径与对外脱敏：

```json
// 在线视频
{
  "id": "it_001",
  "client_item_id": "offline_m3a1b_9f2c",
  "kind": "url",
  "uri": "https://www.bilibili.com/video/BV17Ky6zqETA/?p=2",
  "title": "视频标题",
  "dur": 600.0,
  "start_pos": 179.0,
  "target_driver": "auto",
  "source_hint": "bilibili",
  "added_by": "local",
  "added_at": 1765635600
}

// 本地文件
{
  "id": "it_002",
  "kind": "file",
  "name": "movie.mkv",
  "local_path": "D:\\Videos\\movie.mkv",
  "size": 4294967296,
  "dur": 7200.0,
  "start_pos": 0.0,
  "target_driver": "mpv",
  "added_by": "local",
  "added_at": 1765635610
}
```

**强制脱敏与时间参数规则**：
1. `local_path` 仅允许保存在本机核心内存与仅当前用户可读的本机私有 `queue.json` 中（保障重启后续播本地文件）；对外发往同步插件、网络、分享文件或浏览器扩展展示时**必须统一剥离 `local_path`**，仅保留经 `privacy_name` 处理后的 `name`、`size`、`dur`（点播时由本机核心按 `id` 查回本地路径）。
2. **播放进度必须通过 `start_pos`（秒，浮点 ≥ 0）独立传递**：现有 `media.py:normalize_url()` 会剥离 B站 / YouTube 网址中的时间参数（如 `?t=`、`&t=`），因此入口必须在规范化 URL **之前**独立提取当前播放秒数（优先读网页 `<video>.currentTime`，其次解析链接原带时间参数）并填入 `start_pos`；核心调用播放器时通过 `mpv` 的 `start` 选项精准续播，不依赖 URL 携带时间。

---

### 3.3 第一版核心请求清单（Client → Bridge）

> 标注 `【第一批】` 的接口为 Phase 1 首批联调必实现最小集合（覆盖 `OPEN / QUEUE / STATE` 闭环）；其余接口在协议 v1 中同步定稿，留给后续迭代无痛启用。

Windows 桌面端另见[本机书签与观影票根](#本机书签与观影票根)、[替代片源](#缺片时使用本机替代片源)、[片源校准](#片源校准)和[睡前定时](#睡前定时与本机播放)。

#### A. 握手与订阅

桌面宿主在首次鉴权的 `hello` 和后续桥请求中均标记 `origin: "entry:desktop"`。浏览器转接会话不能靠第二次握手或改写来源取得桌面权限。下文 `window.*` 文件对话框由 Windows 宿主处理，桥和房间不接收这类请求。

| `type` | 阶段 | `payload` 要点 | 行为说明 |
|---|---|---|---|
| `hello` | 【第一批】 | `{ "token?", "client": "yiqikan-ext/0.1.0", "capabilities": ["sidepanel"] }` | 校验本地 Token（扩展经 Native Messaging 连接时无需自带 `token`，由 `native_host.py` 读取 `runtime.json` 代为注入；直连管道客户端须自带 `token`）。**若本机未运行 `mpv`，不得自动拉起 `mpv`**，返回 `{ "mode": "standby\|live", "mpv_running": bool, "instance_id?", "bridge_version", "snapshot" }`（其中 `snapshot.queue` 为分页首页）。 |
| `ping` | 【第一批】 | `{ "c": 1234.5 }` | 心跳探活，回 `{ "c": 1234.5, "s": <单调时钟> }`。 |
| `subscribe` | 【第一批】 | `{ "topics": ["playback", "queue", "plugins", "toast"] }` | 按需订阅事件流（侧边栏全订阅，后台右键单次请求可不订阅）。 |

#### B. 播放与个人队列（单机独立可用，绝不因退房被清空，也不自动共享给房间）
| `type` | 阶段 | `payload` 要点 | 行为说明 |
|---|---|---|---|
| `open` | 【第一批】 | `{ "input": "<url或本地路径>", "title?", "start_pos?": 0.0, "driver?": "auto\|mpv\|browser", "add_to_queue?": true, "trust_once?": false, "trust_host?": "<确认的最终域名>" }` | 校验域名白名单（陌生域名且 `trust_once` 非真，或短链接展开后最终域名与 `trust_host` 不一致时，直接返回 `UNTRUSTED_DOMAIN` + `host`，不启 `mpv`）。校验通过后按需拉起桥与 `mpv` 加载，**必须等待本次请求所对应的具体媒体触发 `mpv` `file-loaded` 确认加载成功后才返回 `{ "ok": true, "data": { "status": "loaded", "item_id", "driver": "mpv" } }`**（后端须使用异步挂起 Future 并绑定具体播放请求，被新切片顶替时旧请求必须失败不得误确认，且**严禁在串行 `_dispatch` 中同步阻塞 `Companion.queue`**）；若加载失败或超时（建议 25 秒），返回 `LOAD_FAILED` / `LOAD_TIMEOUT`，**入口据此决定是否暂停原网页视频**。 |
| `queue.library` | 仅限桌面 | `query` 最多 128 字，`kind`（all/file/url）、`status`（all/played/unplayed）、`sort`（manual/newest/oldest/title）、`trash`、`offset`、`limit`、`labels`、`group`、`tag` 均可选 | 只读取本机个人片单或回收站。返回 `rev, total, count, offset, has_more, items`。total 是匹配数，count 是原列表大小。筛选和排序在分页前完成。默认返回 id、kind、title、host、played、time、index，使用原始 ID 操作。分组和标签见[桌面多集与个人片单](#桌面多集与个人片单)。time 为添加或移出时的 Unix 秒数。个人文件只匹配桌面能看到的名称，不搜索目录、隐藏字段、请求参数或调用方令牌。 |
| `queue.list` | 【第一批】 | `{ "offset?": 0, "limit?": 50 }` | 动态分页读取个人待播队列（单页条数上限 **50**，且后端须按实际 UTF-8 序列化字节数动态截断，确保整帧 ≤ **48 KB** 安全线、绝对不超过 64 KB）；返回 `{ "rev", "total", "offset", "limit", "has_more", "items": [...] }`，实际返回 `len(items)` 允许小于 `limit`，客户端以 `offset + len(items)` 继续翻页。 |
| `queue.add` | 【第一批】 | `{ "items": [{ "input", "client_item_id?", "title?", "start_pos?", "driver?" }], "select?": false, "insert_next?": false }` | 静默加入个人待播队列（**不打断当前正在播放的视频，不启 `mpv`**）。**收发双端单批上限均为 50 条**，发送方须按实际 UTF-8 字节数动态分批（单帧 ≤ **48 KB**），后端收到超过 50 条必须拒绝返回 `BAD_REQUEST`。若某条校验失败，本批不写入并在 `error.index` 返回出错条目下标（0-based），**入口必须仅隔离该错误条目，继续迁移同批其余合法条目**。**去重规则统一按 `client_item_id` 幂等去重**（相同 `client_item_id` 跳过插入并返回原 `id`）；**不得仅按 `uri` 覆写合并**，同一视频的不同 `start_pos` 须保留为独立条目。返回 `{ "ids": [...], "deduped": [...], "total", "rev" }`。 |
| `queue.select` | 【第一批】 | `{ "id": "it_001", "trust_once?": false, "trust_host?": "<确认的最终域名>" }` | 切换并加载个人队列中的指定项（若 `mpv` 未运行则按需拉起，同样遵循域名白名单与 `trust_host` 最终域名校验、异步等待 `file-loaded` 及返回 `status: "loaded"` 语义；未收到 `loaded` 视为失败）。 |
| `queue.remove` | 【第一批】 | `{ "id": "it_001" }` | 从个人队列删除指定项（`standby` 与 `live` 态均可操作）。 |
| `queue.move` | 后续 | `{ "id": "it_001", "to": 0 }` | 调整个人队列顺序。 |
| `queue.next` / `queue.prev` | 后续 | `{}` | 切个人队列下一项 / 上一项。 |
| `queue.clear` | 【第一批】 | `{}` | 清空个人队列（`standby` 与 `live` 态均可操作）。 |
| `media.pick_local` | 后续 | `{ "play?": false }` | 由本机桥弹出系统文件选择框（绕过浏览器沙箱限制），将用户选中的本地文件加入队列或立即播放。 |
| `history.list` | 桌面 | `{ "limit?": 20 }` | 本机观看历史，最多 50 条，按最后观看时间排序。返回 `{ "enabled", "items": [{ "id", "title", "kind", "host?", "pos", "dur", "updated", "done" }] }`，不含目录和完整网址。本机文件标题同桌面个人片单。只存在本机数据目录的 `history.json`，不进房间。 |
| `history.resume` | 桌面 | `{ "id": "h_…", "trust_once?", "trust_host?" }` | 从记录位置往前 2 秒接着放（看完的从头放），语义同 `open`，不加进片单，域名确认规则也和 `open` 一样。 |
| `history.remove` / `history.clear` | 桌面 | `{ "id": "h_…" }` / `{}` | 删除一条 / 清空，返回同 `history.list`。删掉正在放的这部后，这次播放不再写回。 |

#### C. 白名单播控（严格禁止裸 mpv 命令）
| `type` | 阶段 | `payload` 要点 | 行为说明 |
|---|---|---|---|
| `control.play` / `control.pause` | 【第一批】 | `{}` | 继续 / 暂停播放。 |
| `control.toggle_pause` | 【第一批】 | `{}` | 切换播放/暂停。 |
| `sleep.get` / `sleep.cancel` | Windows 桌面 | `{}` / `{ "rev": 2 }` | 读取或撤销本机定时，返回完整状态。撤销时版本可省略。 |
| `sleep.set` | Windows 桌面 | `{ "mode": "countdown", "seconds": 1800 }` 或 `{ "mode": "episode", "entry": 7 }` | 替换本机定时。支持版本校验，见下文睡前定时。 |
| `control.live_edge` | Windows 桌面 | `{ "entry": 7, "room_session": null, "room_item_id": null }` | 仅在本机重新打开刚确认的直播源。跟房时两项房间标识均必填。 |
| `control.seek` | 【第一批】 | `{ "pos": 179.0, "mode?": "absolute\|relative" }` | 跳转进度（秒，下限钳制为 0）。 |
| `control.rate` | 后续 | `{ "rate": 1.25 }` | 设置倍速（范围 `0.25 ~ 4.0`）。 |
| `control.boost` | 桌面 | `{ "rate": 2 }` 或 `{ "rate": null }` | 长按临时变速。第一次按下时记住原倍速，`null` 恢复，没有在长按时也返回成功，可以重复发。返回 `{ "boost": true }` 或 `{ "boost": false }`。在房间里跟着房间看同一部片时，同步插件会先让本机转为自己看，不带动朋友；追赶进行中则暂停追赶，松开后继续。期间用 `control.rate` 手动选倍速会取消恢复。 |
| `control.volume` | 桌面 | `{ "value": 60 }` | 播放器音量 0–100，正值解除静音。 |
| `control.mute` | 桌面 | `{ "muted": true }` | 只接收布尔值。 |
| `control.brightness` | 桌面 | `{ "value": 0 }` | 画面亮度 −100 至 100，0 为原值。 |
| `control.qualities` | 桌面 | `{}` | 返回 `entry`、`bilibili` 和按分辨率短边、帧率、码率降序排列的 `tracks`。每条有数字 ID、选中状态以及可用的分辨率、帧率、码率和编码信息。 |
| `playback.preview` | Windows 桌面 | `{ "entry": 1, "pos": 7 }` | 只传当前 `playback.entry` 和整秒位置。异步返回 `{ "entry": 1, "pos": 7, "image": null }`，成功时 `image` 为 JPEG 数据网址，原图最多 42000 字节。只回复请求方，不作为事件广播。 |
| `comments.list` | 桌面 | `{ "entry": 1, "after": 0, "refresh": false }` | 仅用户点开当前 B 站或 AcFun 影片的评论时联网。使用 `playback.updated.comments.entry`，返回 `items`（最多 12 条，各有作者、正文和可选的 3 条以内公开回复）和原站 `url`。若有 `next`，以它作为下次的 `after` 读取更多，最多 120 条。首批结果在本片内复用 60 秒，可手动刷新。失败返回 `unavailable`，不清空已读内容。换片后旧回复作废。 |
| `control.quality` | 桌面 | `{ "entry": 1, "id": 2 }` | 切换当前片源的视频轨。换片后原选择失效。 |
| `control.sub_visibility` | 可用 | `{ "visible": true }` | 有弹幕时只切弹幕，可附 `overlay: true, entry` 防止延迟操作误关主字幕。 |
| `control.audio_tracks` | Windows 桌面 | `{}` | 返回 `{entry,tracks}`，每条含 `id,selected,language,codec`。 |
| `control.audio_track` | Windows 桌面 | `{"entry":7,"id":2}` | 按整数轨号切换本片音轨。返回同上，以 `selected` 为准。 |
| `control.subtitles` | 仅桌面 | `{}` | 返回 `{entry,visible,can_delay,delay,tracks,encoding,converted}`。每条在音轨的四个字段外另含 `secondary,external,can_recode,encoding,converted`，列表排除托管的弹幕轨。 |
| `control.subtitle` | 仅桌面 | `{"entry":7,"step":0.1}` | 除 `entry` 外每次只传一项，仅 `id` 可同时附带 `encoding` 重读字幕。整数 `id` 选主字幕并显示，布尔值 `visible` 设显隐，`delay` 设绝对延迟，`step` 微调，`reset:true` 归零。返回完整字幕状态。 |
| `control.subtitle_file` | 仅宿主 | `{entry,path,encoding?}` | 仅用于宿主提交用户选定的本地字幕。网页不能直接调用，网页用 `window.open_subtitle {entry}` 或直接拖放字幕。影片变更时拒绝过期请求。 |

音轨和字幕列表各至多 128 条，音轨超限仍保留选中项。用本机 `playback.entry` 和返回的轨号，勿用数组下标。语言和编码可为空，不返回轨道标题、路径或媒体地址。换片、重连或收到 `STALE_MEDIA` 后丢弃旧选择与迟到的应答。切换只对本片生效，不改房间或音效预设。

只有 `can_delay:true` 时显示字幕微调。正数延后，负数提前。`step` 的绝对值为 0.001–1 秒，按播放器当前值依次累加。`delay` 和调整结果限 ±30 秒，精度 1 毫秒。副轨弹幕时间不变。`NO_SUBTITLE` 要求先选主字幕，`SUBTITLE_BUSY` 表示轨道占用。仅能用主轨显示弹幕时，主轨已有延迟也会阻止挂载弹幕。遇到 `AUDIO_FAILED` 或 `SUBTITLE_FAILED` 重新读取轨道状态。

#### D. 插件管理与命名空间透传
| `type` | 阶段 | `payload` 要点 | 行为说明 |
|---|---|---|---|
| `market.list` | 桌面 | `{"section":"appearance","category":"subtitle","settings":true}` | 音效用 `category:"audio"`。当前页返回各项的 `settings`，`slots.audio` 和 `slots.subtitle` 分别给出启用项 `{id,kind,name}`，未启用时省略。 |
| `plugin.list` | 【第一批】 | `{}` | 返回已注册插件列表、启用状态、UI 状态快照。 |
| `plugin.toggle` | 【第一批】 | `{ "plugin_id": "sync", "enabled": true }` | 热启用或停用指定插件（关闭后其状态与 OSD 图层自动清理，**绝不清空个人队列**）。 |
| `plugin.call` | 桌面 | `{ "plugin_id": "danmaku", "action": "settings", "args": { "size": 46, "area": 0.75, "opacity": 0.85, "duration": 9 } }` | 支持部分更新。本机保存，正在播放 B 站视频时重载弹幕。 |
| `plugin.call` | 后续 | `{ "plugin_id": "sync", "action": "share_item\|connect\|...", "args": { ... } }` | 向指定插件转发专属操作（如同步插件显式分享某一条个人片单 `share_item`，或连房/聊天/开服）。 |

音效（`audio.filter`）和字幕样式（`subtitle.style`）各可启用一款，由本机应用。字幕预设只调整普通文字主字幕，保留 ASS、SSA、图形字幕和弹幕样式。收到 `plugin.event` 的 `plugin_id:"market"`、`name:"changed"` 后重读相应列表。参数和权限见[插件市场](MARKET.md#桥请求)。

---

### 3.4 核心推送事件与队列动态分页结构（Bridge → Client）

快照和变更事件中的个人片单以及 `queue.list` 响应均采用动态分页，**每页最多 50 条**。分页安全预算为 48 KB，桥按 40 KB 的条目预算提前分页，为其他字段预留空间。普通消息整帧上限为 64 KB（65,536 字节）。宿主与本机桥之间的专用文件消息另有转义空间，房间帧上限不变。

```json
{
  "rev": 12,
  "total": 200,
  "offset": 0,
  "limit": 50,
  "has_more": true,
  "items": [ ...在 <=50 条且整帧 <=48KB 内的实际条目... ]
}
```

| `type` | `payload` 要点 | 触发时机 |
|---|---|---|
| `state.snapshot` | `{ "mode": "standby\|live", "mpv_running": bool, "playback", "queue": <动态分页首页>, "current_id", "driver", "plugins", "history", "appearance", "sleep" }` | 握手完成、由 `standby` 切换至 `live` 或断线重连时下发。旧版快照可缺少 `appearance`。 |
| `appearance.updated` | `{"seekbar":null,"wavebar":null,"theme":null}` | 本机 `plugins` 订阅者按这三项完整替换快照中的 `appearance`，`null` 表示对应项未启用。音效和字幕预设不在此事件内。 |
| `sleep.updated` | 同 `sleep.get` | 本机 `playback` 订阅者收到定时状态和剩余整秒变化。 |
| `bookmark.updated` | `{"entry":7}` | 仅向订阅 `playback` 的桌面会话推送。增删成功后，仍在播放同一条目的窗口重读 `bookmark.list`。 |
| `playback.updated` | `{ "entry", "paused", "live", "pos", "dur", "rate", "buffering", "buffered_until", "title", "item_id", "origin", "ts", "ready", "has_video", ... }` | 播放、暂停、跳转、加载或每秒心跳时推送。`ready` 表示本次换片后第一帧已出（纯音频加载完即为真，拖动进度不复位）。`has_video` 表示当前文件有画面。 |
| `history.updated` | 同 `history.list` | 观看历史新增、看完、删除、清空时推送；只换位置不推。控制会话订阅主题 `history`。 |
| `queue.updated` | `{ "rev", "total", "offset": 0, "limit": 50, "has_more", "items": [...], "current_id" }` | 个人队列任意增删改切项时推送首页（按 UTF-8 ≤ 48 KB 动态截断）；侧边栏以 `offset = items.length` 调用 `queue.list` 按需拉取后续页。 |
| `plugin.event` | `{ "plugin_id": "sync", "name": "members_updated", "data": { ... } }` | 插件向侧边栏主动推送自身状态（如房间成员、聊天记录、弹幕数）。 |
| `ui.toast` | `{ "level": "info\|warn\|error", "text": "中文提示", "action?": { ... } }` | 统一替代原 `self.sys` 面板气泡提示（如解析失败提示切回网页、管理员模式提示、陌生域名确认提示）。 |

悬停预览不接受文件路径、网址或额外解码参数。后端核对当前视频和轨道，从已确认的本机文件、可跳转的 HTTP(S) 直链或已解析的部分视频轨单独读取，不调用主播放器的跳转命令。拒绝不支持的媒体时仅显示时间。桌面端须在换片、换轨、离开和锁定后丢弃迟到的回复。预览不写入历史、片单或房间消息。

播放事件中的 `buffered_until` 与快照的 `playback.buffered_until` 均表示本机 mpv 报告的覆盖当前位置的连续缓存区间终点，单位为秒。仅在该值大于当前位置时绘制本机缓冲条。缺少可靠的区间、无时长、换片、跳转或切换画质时为 `null`，旧版可缺省。此值不保证无卡顿，不随房间状态同步。

---

## 4. 协议二：无头桥 ↔ 播放端点（Player Driver Contract）

桥核心**不直接写死 `mpv` 命令细节**，通过统一的 `PlayerDriver` 抽象对话：

- **第一版实现**：`MpvDriver`（复用 `mpvipc.py` + `main.lua`，通过 JSON IPC 与 `script-message-to` 通信）。
- **协议预留**：`BrowserTabDriver`（后续可将浏览器扩展当前标签页的 `<video>` 注册为第二个端点，用于 B站大会员 / 版权加密页，与 `mpv` 共用同一份混合片单）。

### 4.1 端点必须实现的白名单原语

| 方向 | 接口 / 事件 | 语义与防回环要求 |
|---|---|---|
| Core → Driver | `open(target, start_pos=0, paused=False)` | 加载 URL 或本地路径；内部登记 `_issued` 防止被误判为用户主动换片。 |
| Core → Driver | `set_pause(paused)` / `seek(pos)` / `set_rate(rate)` | 下发前在驱动层登记预期状态与过期窗口（延续原 `expect_pause` / `own_seek` / `expect_speed` 机制），收到回声时**标记 `origin="bridge"` 或吞掉**，严禁当成用户操作二次广播。 |
| Core → Driver | `get_position() -> float \| None` | 查询精确当前秒数。 |
| Core → Driver | `add_overlay_track(layer_id, ass_path, title)` / `clear_overlay(layer_id)` | 给弹幕/字幕插件挂载与卸载 ASS 轨道（基于现有 `sub-add`）。 |
| Core → Driver | `osd_message(kind, payload)` | 通过 `main.lua` 在画面渲染聊天、系统通知、文字框（未来预留归一化坐标 `0.0~1.0` 的图层槽位）。 |
| Driver → Core | `on_player_event(event)` | 上报 `file_loaded`、`paused_changed`、`seek_started`、`playback_restart`、`eof`、`load_error`、`user_input`，**必须显式附带 `origin: "user" \| "bridge"`**。 |

### 4.2 防回环规则（硬性约定）

1. 用户在 `mpv` 窗口内按空格/拖进度条/拖入本地文件，Driver 无法匹配到近期主动下发记录时，标记 **`origin = "user"`**。
2. 核心或任意插件下发 `seek / pause / open` 引发的播放器状态变化，Driver 标记 **`origin = "bridge"`**（或透传触发方的 `origin = "plugin:<id>"`）。
3. 同步插件只响应 `origin == "user"` 或 `origin.startswith("entry:")` 的动作，**绝不响应自己下发（`plugin:sync`）引起的回调**。

---

## 5. 协议三：无头桥 ↔ 功能插件（Plugin Bus Contract）

所有插件均运行在桥核心的**同一个 `asyncio` 事件循环与 `Companion.queue` 串行队列中**（第一版采用同进程标准 Python 模块，零 IPC 负担，无并发竞态）。

### 5.1 插件最小接口定义（Python 3.8 兼容）

```python
class BridgePlugin:
    plugin_id: str          # 全局唯一，如 "sync"、"danmaku"、"ticket"
    name: str               # 中文展示名，如 "同步房间"、"B站弹幕"
    version: str            # "1.0.0"

    async def on_enable(self, ctx: PluginContext) -> None: ...
    async def on_disable(self) -> None: ...

    # 1) 只读事件订阅（按串行队列顺序触发）
    async def on_event(self, event_type: str, data: dict) -> None: ...

    # 2) 可选：播控与队列拦截仲裁（返回 True 表示已由插件接管并消费，阻止默认单机行为）
    async def on_intercept_command(self, cmd_type: str, payload: dict, origin: str) -> bool:
        return False

    # 3) 可选：处理来自入口的 plugin.call(plugin_id, action, args)
    async def on_call(self, action: str, args: dict) -> dict:
        return {}

    # 4) 可选：向侧边栏声明状态快照（用于 state.snapshot）
    def get_ui_state(self) -> dict:
        return {}
```

### 5.2 核心向插件提供的受控上下文（`PluginContext`）

插件**不能直接接触 `mpv` 底层 IPC 对象**，只能通过 `ctx` 提供的 4 类安全能力交互：

1. **读状态**：`ctx.get_playback_state()`、`ctx.get_personal_queue()`（只读）、`ctx.get_config(section)`。
2. **申请播控**：`ctx.request_control(action, payload)`（自动打上 `origin = f"plugin:{plugin_id}"`，经核心统一白名单校验与域名信任检查）。**插件严禁直接清空或覆写用户的个人待播队列**；房间共享片单由 `plugin:sync` 自行维护并通过 `get_ui_state()` / `emit_plugin_event()` 独立展示。
3. **往界面/画面输出**：`ctx.emit_plugin_event(name, data)`（推给侧边栏）、`ctx.toast(level, text)`、`ctx.osd(kind, payload)`、`ctx.set_overlay_track(layer_id, path, title)`。
4. **私有持久化存储**：`ctx.data_dir`（仅限该插件子目录，不碰用户主配置 `yiqikan.conf` 或浏览器配置目录）。

### 5.3 插件隔离与优先级仲裁

- **异常隔离**：核心调用插件的每一个回调均包裹 `try / except`，插件抛异常时只记录日志并向用户发一条中文 `ui.toast(warn)`，**绝不中断核心队列，也绝不影响本地看片**。
- **个人与房间双轨隔离**：
  - **核心个人队列（`queue`）**：永久归属单机核心，无论进房、切房、退房还是关闭 `plugin:sync`，个人队列始终保留，且不会因为进房或打开新片而自动把待播列表共享出去。
  - **房间播放与控制接管**：仅当 `plugin:sync` 已启用且用户已加入房间时，用户对「当前房间正在同步播放的视频」发起的 `control.*`（暂停/播放/跳秒）由 `plugin:sync` 通过 `on_intercept_command` 拦截转为房间 `ctl`；用户显式点击「分享到房间」才调用 `plugin.call("sync", "share_item", ...)` 推入房间片单；退房或停用 `plugin:sync` 时立刻无缝切回纯单机模式。

---

## 6. 首期两插件对接映射（验证契约完备性）

| 插件 | 复用旧代码 | 监听的核心事件 | 使用的核心能力 |
|---|---|---|---|
| **1 号：`plugin:sync`**（同步房间） | `server.py`、`netclient.py`、`common.py`、旧 `core.py` 同步状态机 | `playback.*`（仅 `origin="user"`）、`media.eof`、`tick.1s`、`lua.chat` | 独立维护 `room_queue`、`on_intercept_command`（仅接管房间播放控制，不碰个人队列）、`ctx.request_control`、`ctx.osd`、`ctx.emit_plugin_event` |
| **2 号：`plugin:danmaku`**（弹幕） | `danmaku.py`、旧 `core_panel.py` 弹幕逻辑 | `media.loaded` | 异步下载并生成 ASS → `ctx.set_overlay_track("danmaku", path, "B站弹幕")`；禁用时 `clear_overlay("danmaku")` |

> 后续扩展（票根 `.md`、开场打板、跨源评论时间戳、杀戮尖塔片单）均直接实现 `BridgePlugin` 挂载，**无需修改主干协议 v1**。

---

## 7. 已定稿的架构决策记录（ADR）

| 决策项 | 定稿结论 | 原因 |
|---|---|---|
| 本机通信 | **Windows 仅用 Named Pipe + 随机 Token**（Linux/macOS 用 Unix Socket `0600`），暂不增加 TCP | 与现有 `mpvipc.py` 机制一致，无端口冲突、无防火墙弹窗、减少暴露面 |
| 域名信任 | **保留现有 `trusted_domains` 白名单**，陌生域名首次播放必须确认（`UNTRUSTED_DOMAIN` → `trust_once: true` + `trust_host` 绑定最终域名） | 与原有安全红线一致，避免任意网页链接或短链接跳转后绕过确认直通 `mpv` / `yt-dlp` |
| 队列文件锁 | **使用独立锁文件 `queue.lock`**（Windows `msvcrt.locking`），写临时文件后 `os.replace` 原子替换 `queue.json` | 纯标准库零依赖，且避免 Windows 上直接锁目标文件导致 `os.replace` 失败 |
| 侧边栏唤醒策略 | **打开侧边栏只进入 `standby` 托管态，不自动启动 `mpv`**；仅 `open` / `queue.select` 按需拉起 | 避免用户只想看或整理稍后看片单时弹出播放器窗口 |
| 协议防超限与超长网址 | 发送前须做最终 UTF-8 字节硬校验（≤ 64 KB）；队列收发按实际 UTF-8 字节动态分批（预算 48 KB，≤ 50 条）；超过 2000 字符的网址与超限单条统一明确拒绝（严禁静默截断破坏链接，离线迁移保留失败条目并提示） | 防止长 URL 被静默截断失效，彻底杜绝任何路径发出超 64 KB 报文 |
| 队列去重与路径持久化 | 统一按 `client_item_id` 幂等去重（不按 `uri` 覆写不同时间点）；`local_path` 允许存入本机私有 `queue.json`，对外输出统一脱敏 | 保障同视频不同时间点不互相覆盖、重启后续播本地文件且不泄露路径 |
| 接管暂停与加载确认 | `open` 与 `queue.select` 均须异步等待 `mpv` 确认 `file-loaded` 并返回 `status: "loaded"`（严禁阻塞 `Companion.queue`）；未收到 `loaded` 视为失败且绝不暂停网页 | 防止加载失败误暂停原网页，同时防止等待加载卡死事件循环 |

## 8. 本机数据恢复（Test15）

`queue.list`、`queue.library` 和 `history.list` 返回结果可以带一个 `warning` 字符串，供个人面板展示。消息不含路径。暂时无法读取或遇到未来格式时，播放器保留原文件，写操作返回 `STORAGE_ERROR`。格式仍为 v1，也接受没有版本号的早期数据。

有损坏记录时，读取尽量显示有效条目。下一次需要改写前，在同一数据目录保存 `queue.broken-*.json` 或 `history.broken-*.json` 原件，备份失败就中止写入。主动清空历史不新建历史备份。已有备份可能包含个人文件名、路径和网址，仅供本机恢复，不要上传。确认恢复或不再需要后可自行删除备份。

### 长列表翻页与一致性

个人片单的 `queue.list` 和房间插件的 `room.playlist`、`room.trash_list` 都返回 `items`、`total`、`offset`、`has_more` 和 `rev`。个人回收站 `queue.trash.list` 传入 `paged: true` 可取相同字段，省略则保持旧版的 `items`、`total`。写入回收站的操作也支持该选项。页长受条数和字节数约束，下一次请求的 `offset` 等于已收到的实际条目数。不要将第一页长度作为总数或直接累加 50。

只合并同一份订阅中版本号、总数相同且起始下标连续的页面。若版本不同，从零重读。收到新的首页、退房或重新连接后，丢弃之前尚未返回的后续页。房间版本号只在本机同步插件生命周期内用于比较，同一房间的两位观众不能据此比较谁的数据更新。

## Test15 的桌面片单视图

本地连接的首次 `hello` 可在 `payload` 中传入 `"queue_view": "display"`。选择对整条连接有效，后续的 `hello.snapshot.queue`、`queue.list`、`queue.trash.*`、`queue.updated` 和 `state.snapshot.queue` 只发送展示字段。网页条目给出 `host` 和 `title`，省略 `uri` 和 `client_item_id`。桌面端点播、恢复、主动分享均通过条目 ID 请求，原始网址和查询参数留存于本机数据。未指定时保留浏览器扩展需要的既有本地协议。该视图用于减少本机页面能看到的信息，不改变房间内主动分享完整网址的规则。

### 个人文件名

首次握手身份为 `entry:desktop` 的桌面宿主连接默认启用 `desktop_filenames=yes`。旧配置缺少此项时同样启用。片单、搜索、回收站和观看历史的 `title` 显示文件名（含扩展名），不带目录。播放快照和推送仅在有本机显示名时附带 `playback.local_title`。收到新播放状态时应清空旧值，显示使用 `local_title || title`。替代片源不提供本机显示名。

`filename_privacy=hash` 继续控制共享代号。房间按 ID 分享，个人片单的 `name` 仍是代号。散场小票用 `playback.title`，不得用 `local_title`。浏览器、插件、公开片单和战报均不使用本机显示名。单独传入 `queue_view=display` 无法获得桌面身份。要连本机也隐藏，请同时设置 `desktop_filenames=no` 和 `filename_privacy=hash`。

## Test15 双窗口的分享确认

桌面端收到的房间状态带本机 `room_session`。每次收到新的房间快照会换一个值。它只关联本机这次入房，不是凭据，不在房间协议、拖放数据或分享地址中传递。桌面端的入队、聊天、分享、移除、调整顺序和回收站操作带上用户操作时看见的值。不同房间的条目编号可能相同。连接变化时返回 `STALE_ROOM`，清理旧房间的撤销提示，等用户重新确认。

- 片单行使用 `room.share {item_id, room_session, play_now}`。兼容旧字段 `id`。不接受空字符串、空值和冲突的两个 ID。
- 分享当前影片使用 `room.share {entry, room_session, play_now}`。在开启确认框时记住播放快照的 `entry`。建房勾选也先绑定当时显示的影片，连接成功再带新房间标识提交。加载、换片、结束时无法通过核对，返回 `STALE_MEDIA`，保留已创建的房间。桌面端不接受缺少目标的请求。
- 原始链接、解析后的播放地址、本地路径保留在本机桥。明确分享链接时按原有规则发出网址，可能包含访问参数，分享前请检查。文件只发送匹配信息，遵循文件名隐私设置。旧 `share_opened_files` 选项仅在独立 mpv 环境生效。

## Test15 的播控目标

`control.seek`、`control.toggle_pause`、`control.play`、`control.pause`、`control.rate` 和开始临时倍速的 `control.boost` 可附 `entry`（mpv 编号）、`room_session` 和 `room_item_id`（字符串）。不在房间时后两项为 null。两扇桌面窗口均带上当前目标，操作送达时目标已变化会返回 `STALE_MEDIA` 或 `STALE_ROOM`。旧客户端省略这些字段仍可使用。松开临时倍速无须匹配目标，以免卡在加速状态。

### 直播与回到最新

直播识别覆盖 B 站直播间、YouTube 频道直播页与 Twitch 频道。YouTube 单条视频的 `/live/ID` 也可能是回放，先读本次解析结果。HLS 根据实际媒体与滑动窗口判断，不能仅靠 `.m3u8` 后缀判定。遇到已知的登录要求、地区限制、未开播或拒绝访问，`LOAD_FAILED` 走已有提示字段，界面不解析站点日志。

播放中监测本机画面相对于自身起播时刻的持续落后。有足够缓存时，仅本机短暂以 1.04 或 1.08 倍追赶，接近起播延迟后恢复 1 倍。严重持续落后可触发限次重开，与断流恢复共享 30 秒冷却。不下发房间调速，不比较两端的本机时间戳。

- 直播不恢复旧记录里的进度。对 HLS、DASH、TS、FLV 和可能直出流的无后缀链接，先让播放器识别内容。若是有限时长的回放，再对原条目应用有效的个人断点。换片、断点超过时长或识别为直播时不跳转。共享房间使用房间状态，个人断点不会发送给其他成员。
- 本机 `playback.updated.live` 和快照 `playback.live` 表示实际播放的内容。房间插件的 `ui.playback.live` 和 `room_updated.playback.live` 只描述房间。个人看直播时房间可以播放普通影片，反过来也成立。顶层 `mode: "live"` 只表示桥已连接。旧版没有直播字段时按原来的点播交互处理。
- 本机直播的 `dur` 和 `buffered_until` 为 `null`。`pos` 只代表本机播放窗口中的读数，不能用来计算公共进度、百分比或落后时间。隐藏进度条、预览、追赶和倍速。播放、暂停、音量、字幕、聊天和放映厅继续可用。对直播调用 `control.seek`、`control.rate`、发起 `control.boost` 或 `playback.preview` 会得到 `LIVE_STREAM`。
- Windows 桌面调用 `control.live_edge`。传当前本机 `entry`，跟房播放还必须传本机 `room_session` 和字符串形式的 `room_item_id`。不接受网址、路径、`scope` 或其他字段。后端再次核对 mpv 当前条目和已确认的源。操作仅重开当前设备，房主控制模式下普通成员也可操作，无须取得公共播控权。换片、重连、非直播或房间暂停时分别返回 `STALE_MEDIA`、`STALE_ROOM`、`NOT_LIVE`、`LIVE_PAUSED`。房间回复 `handled_by: "sync"` 表示已接受，实际起播须看新 `entry` 的 `ready`。个人播放在载入后回复 `status: "loaded"`。
- 直播暂停达到 3 秒后继续播放会尝试重开。已起播的直播连续缓冲达到 3 秒，恢复后可自动回到最新。如果旧分片始终没有返回，播放器会在这 3 秒后检查本机缓存，只在读取器缺数据、没有可用前向缓存、缓存终点和字节数连续 3 秒不变时尝试重开。两种自动恢复共享 30 秒冷却，主动暂停、换片、换轨或房间失联时不强制重开。手动操作不受冷却限制。具体画面取决于平台提供的分片。

## 本机书签与观影票根

`bookmark.*` 仅供 Windows 桌面端操作当前已就绪、时长已知的点播。每次都传本机 `playback.entry`（整数），不传片单编号、房间参数、路径或网址。换片、重连或收到 `STALE_MEDIA` 时丢弃旧结果，不自动重发。旧桥不支持 `bookmark.list` 时隐藏入口。

| 请求 | `payload` 示例 | 成功时的 `data` |
| --- | --- | --- |
| `bookmark.list` | `{"entry":7}` | `{entry,items,limit,warning?}`，按时间升序，`limit` 为单片上限。 |
| `bookmark.add` | `{"entry":7,"pos":83.125,"note":"伏笔","highlight":true}` | `{entry,item}`。后三项可省，省略 `pos` 时采样本机当前进度。 |
| `bookmark.remove` | `{"entry":7,"id":"b_…"}` | 删除指定书签，返回更新后的列表。 |
| `bookmark.jump` | `{"entry":7,"id":"b_…"}` | `{entry,pos}`，仅跳到本片已存的时间点。 |
| `bookmark.export` | `{"entry":7,"include_notes":false}` | `{entry,filename,markdown}`，建议文件名固定为 `Yiqikan.md`。 |

- 单条为 `{id,pos,note,highlight}`。`pos` 为本机秒数，须非负，取整到毫秒前后均须小于片长。`note` 默认空字符串，限单行、80 字符且 UTF-8 不超过 240 字节，界面按纯文本显示。`highlight` 为布尔值，默认 `false`。
- 本机 `bookmarks.json` 按媒体标识摘要区分影片，明文保存备注。关闭或清空观看历史不影响书签。每片最多 80 条，整库最多 2000 条，超限返回 `BOOKMARK_FULL`。没有 `bookmark.edit`。桌面端修改备注或高能标记时先新增、再删除原记录，需要空位。两步间失败可能保留两条，应刷新列表。
- 跟房时只有跳转会转为个人回看，房主也不会带动其他人。播放器明确拒绝跳转时仍跟房，跳转已发出但确认超时时留在个人模式。书签、备注和跳转目标不发给房间。
- 直播返回 `LIVE_STREAM`，时长未知返回 `PLAYER_UNAVAILABLE`，不支持跳转返回 `NOT_SEEKABLE`。`BOOKMARK_NOT_FOUND` 时重读列表，`STORAGE_BUSY` 时稍后重试。展示 `warning` 中的损坏提示，导出遇到损坏记录会返回 `STORAGE_ERROR`。

### 预览与保存

票根默认只列筛选后的片名、书签或高能序号和 `HH:MM:SS.mmm`。隐藏本地文件名、使用替代片源或标题不安全时，片名用「本机影片」。只有用户主动勾选后才以布尔值 `include_notes:true` 重新导出。桥会转义 HTML 和 Markdown 特殊字符，整条隐藏疑似包含路径、网址、凭据或邀请码的备注。过滤无法识别所有个人信息，分享前应让用户预览。导出本身不写文件、不复制、不发消息。

桌面页面将返回的 `markdown` 原样传给宿主 `window.save_text` 的 `text`。仅可另带 `name:"Yiqikan.md"`。首行须为 `# 一起看 · 观影票根`，保存为 UTF-8 无 BOM，最多 65,536 字节。用户在系统框选择本机普通 `.md` 文件并确认覆盖，页面不能传入或取回路径。成功返回 `{"saved":true,"cancelled":false}`，取消或拒绝覆盖返回 `{"saved":false,"cancelled":true}`。`INVALID_TEXT` 时重新导出，`INVALID_PATH` 时重选目标，`SAVE_FAILED` 时检查目录和文件占用。

## 缺片时使用本机替代片源

Windows 桌面端从 `sync` 的状态快照或 `room_updated` 读取房间信息。只在已连接、`current.kind` 为 `file`、`missing.id` 等于 `current.id` 且 `loading` 为假时提供选片。`room.rescan` 仍用于查找原版。

1. 点击时记下 `room_session`（24 位小写十六进制）和 `room_item_id`（`String(current.id)`，1–19 位无前导零的正整数）。页面只向宿主 `window.open_substitute` 传这两项。选片和保存共用原生文件框，双窗重复打开会收到 `BUSY`。等待用户选择时不设页面超时，不重复提交。
2. 宿主将这两个标识和所选单个文件的 `path` 交给 `plugin.call` 的 `sync / room.substitute`。页面直接调用 `room.substitute` 或 `substitute` 会被拒绝。`window.drop` 和 `window.open_files` 不提供替代模式。桥拒绝网址、相对路径、网络共享、网络映射盘、符号链接及重解析点，异步检查文件前后都复核当前缺片。
3. 取消只返回 `{"cancelled":true}`。`{"substitute":true}` 仅表示已受理，不能覆盖房间状态。等房间 `substitute` 为真、`loading` 为假且本机 `playback.ready` 为真再校准。`INVALID_MEDIA`、`LOAD_FAILED` 或 `LOAD_TIMEOUT` 时提示检查文件或磁盘。遇 `STALE_ROOM`、`STALE_MEDIA` 时刷新上下文，丢弃旧选择。

临时关联只留在本机内存，换片、另开影片、离房或重连时解除并将偏移归零。替代文件不加入片单、搜索目录或自动观看历史，不能用「分享当前播放」发到房间。主动添加的书签按替代文件单独保存。房间仍使用原条目和公共时间，不接收替代文件的名称、路径、大小、时长或校准值。

### 片源校准

同看或个人回看房间当前点播时，桌面端可调用 `plugin.call`。无需公共播控权。使用当前会话、房间条目和本机 `entry`，示例为打板对齐。

```json
{"plugin_id":"sync","action":"room.source_offset","args":{"room_session":"0123456789abcdef01234567","room_item_id":"8","entry":17,"calibrate":true}}
```

三个标识外只传以下一项。偏移和步进均为数字秒，输入和结果限 ±600 秒，精度 1 毫秒。成功返回房间状态并恢复同看，无需另发公共跳转或回房请求。

| 参数 | 行为 |
| --- | --- |
| `offset:5` | 设为 +5 秒。房间第 8 秒对应本机第 13 秒。 |
| `step:-0.1` | 在当前偏移上减 100 毫秒，步进绝对值最小 0.001 秒。 |
| `reset:true` | 归零，保留当前替代文件。 |
| `calibrate:true` | 以本机当前进度减去房间当前进度。可先让房间暂停在易辨认的画面，本机单独回看到同一帧，稳定后提交。只校正常量时间差。 |

房间状态的 `source_offset` 为本机偏移秒数，`playback.room_pos` 为公共进度，`playback.pos` 已换算为本机目标，不要再加偏移。本机 `playback.updated.pos` 是实际进度。`control.seek` 的绝对位置仍用本机秒数，相对跳转只传增量，公共播控仍受房间权限限制。目标早于本机片头时等待，替代版先结束不会触发全房切集，房主使用替代版时可能需要手动切集。

旧桥缺少 `substitute` 或 `source_offset` 时隐藏对应入口。直播、不可跳转、时长未知分别返回 `LIVE_STREAM`、`NOT_SEEKABLE`、`PLAYER_UNAVAILABLE`。遇 `BUSY` 等待同步或缓冲结束，打板需重新确认画面。遇 `STALE_ROOM` 或 `STALE_MEDIA` 不自动重发。已发跳转但确认超时时留在个人模式。

## 睡前定时与本机播放

Windows 桌面通过 `hello.snapshot.sleep` 或 `state.snapshot.sleep` 读取初值，订阅 `playback` 接收 `sleep.updated`。缺少字段时隐藏入口。命令结果和事件均为完整状态。示例为剩余 12 秒、已开始渐弱的 30 分钟倒计时。

```json
{"rev":3,"active":true,"mode":"countdown","entry":null,"seconds":1800,"remaining_seconds":12,"fade_seconds":15,"fading":true}
```

- `sleep.get` 传 `{}`。设置或撤销可带最近的整数 `rev`。新设、替换、取消、结束或本集重新绑定会变更版本，倒计时走秒不变更。应同时处理同一版本的剩余秒数和渐弱状态变化。收到 `STALE_TIMER` 时重新读取并提示，避免覆盖另一窗口的新设置。重新连接后以新快照为准。
- `sleep.set` 传 `{"mode":"countdown","seconds":1800,"fade_seconds":15,"rev":2}`。时长为 1–86400 整秒，渐弱为 0–60 整秒且不能超过总时长，省略时取 15 秒与总时长中较短者，设 0 关闭渐弱。剩余时间向上取整。暂停、缓冲、切集和直播期间仍计时。末段仅降低本机 mpv 的增益，取消、替换或定时结束后恢复。用户调节的音量和静音状态保留。不支持增益时照常到点暂停。
- `sleep.set` 也可传 `{"mode":"episode","entry":7,"rev":2}`。`entry` 必须取本机 `playback.entry`，不使用片单或房间编号。仅限已就绪、有正时长且未结束的点播。设置后手动换片或移除会取消，切画质触发的原片恢复可保留。跟房时若朋友先切到下一集，本机可留下看完旧集。
- `sleep.cancel` 传 `{"rev":3}` 或 `{}`。未启用时重复取消无副作用。未启用时 `mode` 为 `null`，只有本集模式返回非空 `entry`。非倒计时状态的 `seconds` 和 `fade_seconds` 为 0，`remaining_seconds` 为 `null`。
- `STALE_MEDIA` 表示影片切换、未就绪或已结束，`NO_EPISODE` 表示直播或未知时长，可引导使用倒计时。参数错误、额外的房间参数等返回 `BAD_REQUEST`，非本机桌面调用返回 `FORBIDDEN`。无效请求保留原设置。
- 同一播放实例的两个窗口共用一项定时，不占用音效预设槽位，不落盘、不随房间广播。到点后跟房者转为自己看并暂停，本机不触发连播。其他成员按房间原策略继续。恢复时可继续个人播放或手动回到房间。界面无需另发暂停或设置音量的命令。

## 在线切轨与重复打开

- `control.quality` 仍传本机 `entry` 和轨道 `id`。`queued: true` 表示请求已排队，实际选择以播放器后续状态为准。快速连续请求合并到最后选择，换片后丢弃旧请求。检测到持续卡住时会尝试恢复，必要时仅本机重开已确认的片源，可能产生新 `entry`。
- 同一地址、起点、授权和播放目标的重复在途打开可共享结果。个人点播部分 B 站分 P 或剧集可以在短时切回时复用一次已校验的媒体轨道，仅留在本次 mpv 进程内存。房间、直播和需要额外认证信息的结果不复用。失败时回到常规解析。前端不需要缓存临时地址。

## Test15 的短链接与播放确认

- 仅在主动点播、分享或加入房间片单时查询 b23.tv 指向的地址。本机最多同时保留 4 个不同地址的查询。同一原始地址最多 32 个请求共用正在进行的查询和原始截止时间，各自复核权限。查询到 8 秒后返回 `LOAD_TIMEOUT`。超过上限返回 `BUSY`。解析不阻塞聊天和其他命令，解析成功也要经过原有域名确认。
- 解析返回后重新核对房间连接、原始条目以及切片权限。过期时返回 `STALE_ROOM`、`STALE_MEDIA` 或 `FORBIDDEN`。新播放操作打断旧操作时仍返回 `LOAD_FAILED`，附 `interrupted: true`，界面不应再提示重试旧网址。
- 成功移除个人片单中正在加载的选中项时，中断其 `queue.select`，返回 `LOAD_FAILED` 和 `interrupted: true`。移除正在播放的选中项时停止该次播放，不自动连播。清空片单同理。只按片单身份匹配，其他条目和独立的房间播放不受影响。撤销只恢复条目，不自动开播。
- 移除房间当前条目时，房间将当前项置空并暂停。同看端收到服务端确认后停止对应的播放或加载，保留成员和聊天。个人另行打开的影片即使来源相同也不受影响。恢复条目不会自动开播。

### 房间本地文件查找

- 房间根据裸文件名或文件名摘要和文件大小匹配本机文件。查找期间 `room.state.loading` 为真，`report` 不携带上一部影片的信息或位置。聊天、退出房间、切到自己看仍可用。
- 同一播放器只允许一项文件查找占用磁盘。重复 `room.rescan` 等待相同结果。`room.collect` 最多同时等待 4 项。每项 12 秒后超时。系统调用仍未返回时继续保留该工作线程的名额，直到磁盘实际响应。
- 换片或转为个人观看会使尚未执行的播放失效。主动收藏与当前播放选择无关，放入个人片单前仍要核对同一房间、条目、名称和大小。离开或重连后，旧结果均作废。

## 放映厅互动

桌面内置插件 `hall` 负责开关及本地图片校验。`plugin.call` 的 `action` 为 `import` 时传 `args: {png}`，不传文件名。返回清理后的 `{art,png,width,height,rows}`。图片规则见[形象制作指南](AVATAR.md)。`market.avatars`、`market.avatar` 查询本机已授权的衣柜，不会把图片发给房间。

房间状态的 `playback.ended` 表示本机正在跟看的影片已由服务器确认结束。它和顶层的 `ended`（离房原因）含义不同。个人回看、尚未加入同看或尚未载入相同影片时，该标志不会触发房间散场小票。切回自己的影片时不自动向房间发送鼓掌。

通过 `plugin.call` 调用 `sync`。从 `room_updated` 或初始化快照取得 `hall`、`room_session` 和 `members[].look`。旧服务器的 `hall` 为 false。每次调用都要传当前 `room_session`。它只供本机窗口校验，不会发给其他人。

| 操作 | 参数示例（省略 room_session） | 结果 |
| --- | --- | --- |
| `room.art_put` | `{"art":"…","png":"…"}` | 会话须支持 `art`。仅校验并暂存到本机，返回 `{art}`。 |
| `room.art_get` | `{"art":"…"}` | 只对当前成员穿着的图有效。相同请求合并，返回经过校验的图及尺寸。 |
| `room.look` | `{"look":{"kind":"own","hue":0,"art":"…"}}` | 确认穿上后引用刚暂存的形象。此时才向同一房间提供 PNG。 |
| `room.look` | `{"look":{"kind":"cat","hue":28}}` 或 `{"look":null}` | 回传规范化形象，成员表随后更新 |
| `room.act` | `{"a":"laugh"}` 或 `{"a":"popcorn","to":"乙"}` | `sent` 表示是否已经交给本机连接 |
| `room.act` | `{"a":"point","on":true,"room_item_id":3,"room_revision":9,"pts":[[0.3,0.8]]}` | 可带上落笔时的 `room_item_id` 和 `room_revision`（`playback.rev`），换片、跳转后旧点失效。松手发 `{"a":"point","on":false}` |

本机收到 `plugin.event`，名称为 `room.act`，`data` 含当前接收方的 `room_session`、`from`、`a` 及可选的 `to` 或 `on` 和 `pts`。收到旧会话的事件应直接丢弃。坐标事件也附带 `room_item_id` 和 `room_revision`，只用于当前画面。切换到个人观看或更换房间时清空笔迹，重新按键才能分享。爆米花接力时，事件里的 `relay` 为服务器确认的次数，自己的回声也可用来更新次数。对已经在本机播放的动作，按 `from` 忽略自己的回声。动作不进入聊天记录，指针静止需低频刷新，若连续约一秒无数据，界面应自行收起指针。

过期会话返回 `STALE_ROOM`，不支持互动的服务端返回 `NO_HALL`，不支持图片时返回 `NO_ART`，无效动作或目标返回 `BAD_REQUEST`。触发限速或当前不能指画面时返回 `{"sent":false}`。线上的字段范围见 [房间协议](PROTOCOL.md#放映厅协议-1-可选)。

## 桌面播放器选择和能力

本节只适用于支持播放器选择的桌面宿主。页面先读取 `hello.snapshot.player`，之后用 `state.snapshot.player` 更新。旧版没有这个对象时保持原有 mpv 行为，隐藏选择入口。房间协议和客户端上行消息保持不变。

| 请求 | 参数 | 结果 |
| --- | --- | --- |
| `window.players` | `{}` | `active` 是当前引擎，`builtin_active` 表示当前运行内置版，`fallback` 表示本次已回退。`bundled` 表示内置程序可用。`saved` 返回已识别的保存项，无有效选项时为 `bundled`。`candidates` 是候选数组。 |
| `window.choose_player` | 只传 `choice` 字符串 | 用 `bundled` 切回内置版，`browse` 调用系统文件选择器，或传本次列表内不透明的 `id`。返回 `saved`、`cancelled`、`restart_required` 三个布尔量，已保存时带 `engine`。只在下次启动应用，新设置不改变当前会话。 |

每条候选包含 `id`、`engine`、`label`、`source`（`saved`、`common`、`path`）、`supported`、`selected`。ID 仅在当前进程有效，刷新后可能消失。发现过程不运行候选。mpv.net 仅供识别，`supported=false`。路径只在宿主的原生确认框和本机设置中出现。不要向页面发出、接受或记录程序路径、执行参数、控制端口或口令。浏览时取消无需报错。互斥文件框返回 `BUSY`，非法参数返回 `BAD_REQUEST`，程序不可用返回 `INVALID_PLAYER` 或 `PLAYER_UNAVAILABLE`，保存失败返回 `STORAGE_ERROR`。选择后刷新列表，按原有快照显示当前能力。

`player.engine` 取值为 `mpv`、`vlc`、`mpc-hc` 或 `mpc-be`。快照及 `open` 成功结果的 `driver` 返回实际引擎。`mpv_running` 保留用于旧版判断本机播放服务是否在线。请求参数 `driver` 不能选程序。新页面按 `player.capabilities` 逐项显示功能。

| 能力字段 | 内置或自选 mpv | VLC、MPC-HC、MPC-BE |
| --- | --- | --- |
| `room`、`seek`、`rate`、`volume`、`source_offset`、`bookmarks`、`sleep_timer` | 支持 | 支持本机文件 |
| `embedded_video`、`hall`、`brightness`、`preview_frames` | 支持 | 仅面板和外部窗口 |
| `online_video`、`live`、`quality` | 支持 | 不支持 |
| `folder_import` | 支持 | 支持 |
| `audio_tracks` | 支持 | 仅 MPC-HC、MPC-BE，按整数 ID 选轨，换片重查 |
| `audio_delay` | 支持 | 仅 VLC |
| `hwdec`、`chapters`、`video_view`、`frame_step`、`ab_loop`、`share_text` | 支持 | 不支持 |
| `audio_filter`、`video_color`、`subtitle_style`、`subtitles`、`sub_delay`、`danmaku`、`sleep_fade` | 支持 | 一起看不接管这些设置 |

外部伴侣只加载用户选定的本机普通媒体文件。时间点书签、个人回看、片源校准和睡前暂停沿用既有请求。倒计时返回 `fade_seconds: 0`。外部引擎不执行 mpv 滤镜或载入弹幕，保留已安装的预设，回到 mpv 后重新应用。在线播放、预览及专属控制请求可返回 `PLAYER_UNSUPPORTED`。播放器独立换片时取消原片关联，不把外部程序的新片名或路径发给房间。应从一起看片单切片。

[VLC 控制接口](https://raw.githubusercontent.com/videolan/vlc/3.0.x/share/lua/intf/modules/httprequests.lua)使用随机回环端口和每次启动生成的口令，发送请求前核对监听进程。口令通过 VLC 启动参数传递，不写入应用日志。[MPC-HC](https://github.com/clsid2/mpc-hc/blob/2.8.7/src/mpc-hc/MpcApi.h) 和 [MPC-BE](https://raw.githubusercontent.com/Aleksoid1978/MPC-BE/1.9.3/src/apps/mplayerc/mpcapi.h) 使用各自的 `/slave` 窗口消息，按进程核对所属窗口，不必启用 Web 服务器。MPC 会话复制所选程序和限定的运行库至临时目录，使用单独的 INI。不要假定能沿用个人滤镜、热键或进度。VLC 使用独立配置和视频窗口，MPC 的状态只能反映一起看最近发出的倍速指令。外部播放器的读数精度受版本和封装影响，不保证逐帧同步。另见 [PotPlayer 调研](https://github.com/shui-suan/yiqikan/blob/v0.13.0/docs/POTPLAYER.md)。

## 幽灵回放票根

仅当 `player.capabilities.replay` 为真且当前为已就绪、有片长的点播时显示入口。mpv 和外部伴侣均按本机播放器确认的进度触发，同一实例双窗共用一条轨道，不向房间广播。切片、转直播或卸载会清空轨道、作答和反应。需保留时先导出回执。

每个请求都传当前影片的整数 `entry`。导入、调整偏移和卸载会更新整数 `rev`，后续操作使用最新值。票根偏移 `offset` 为 ±600 秒内的数，默认 0。**本机时间 = 票根时间 + offset**，调整它不改变播放进度或房间校准值。

| 请求 | 参数（省略 entry） | 结果 |
| --- | --- | --- |
| `window.open_replay` | `{offset?}` | 系统文件框导入，返回当前状态及 `cancelled: false`。取消仅返回 `{cancelled: true}`。无效文件不替换现有轨道。 |
| `window.save_replay` | `{mode: "create", events?, include_bookmarks?, include_notes?}` | 自编事件和当前影片书签可合用。两开关默认关闭，仅含书签时可选附带备注。可疑备注整条省略，保留时间点及「书签」或「高能」标签。 |
| `window.save_replay` | `{mode: "receipt", rev}` | 保存当前进度已解锁的原事件与已记录反应，含已揭晓题目的作答。无可导出事件时报错。 |
| `replay.get` | `{}` | 查询当前状态。 |
| `replay.offset` / `replay.unload` | `{rev, offset}` / `{rev}` | 调整偏移或卸载，返回新状态。 |
| `replay.answer` | `{rev, id, choice}` | 返回 `{entry, rev, item: {id, choice}}`。同题同选项可重复提交，不能改选。容量已满仍可作答，`item` 额外带 `recorded: false` 时该选择不会写入回执。 |
| `replay.react` | `{rev, text, highlight?}` | 在当前票根时间记录吐槽或高能，返回 `{entry, rev, item}`，`item` 为新增事件。原轨与反应合计不得超限。 |

两个保存请求均返回 `{saved, cancelled}`，成功附 `count`。文件选择、读取和原子写入由[桌面宿主](https://github.com/shui-suan/yiqikan/blob/v0.13.0/desktop/host/README.md)完成。网页不能提交文件路径、导入原文或直接调用宿主内部的 `replay.import` / `replay.export`。

订阅 `playback`。仅桌面收到 `replay.updated` 状态和 `replay.cue` 事件，丢弃旧影片或旧版本的消息。

- 状态为 `{entry, rev, loaded}`，载入后另含 `offset`、原事件数 `count`、已记录反应数 `reactions` 和当前可见题目 `quizzes`。题目含 `{kind: "quiz", id, at, text, options, reveal_at, choice}`，未作答时 `choice` 为 null。
- 事件为 `{entry, rev, cue}`。普通事件随带整数 `id`，延迟吐槽到解锁时才下发。猜题只在 `kind: "reveal"` 时附 `answer`。跳转后只补落点附近的事件及仍开放的题目，倒回再经过可重新触发。展示文字请用纯文本，`pause_prompt` 仅提示，不自动暂停。
- `STALE_MEDIA` 或 `STALE_REPLAY` 时重新取状态，不自动重发。直播返回 `LIVE_STREAM`，票根格式、容量或作答无效返回 `INVALID_REPLAY`。

### 文件格式 v1

`.yqk-replay.json` 是明文 UTF-8 JSON，直接阅读文件可看到答案。原文和规范化结果均不超过 64 KiB，含 1 至 200 个事件。不接受重复键、未知字段、脚本、链接或路径。

```json
{"format":"yiqikan.replay","version":1,"events":[{"kind":"quiz","at":30,"text":"谁先到？","options":["小猫","小狗"],"answer":1,"reveal_at":42},{"kind":"note","at":34,"text":"猜中了！","unlock_at":42}]}
```

- 每项必填 `kind`、`at` 和单行纯文本 `text`（1 至 120 字）。时间用 0 至 604800 秒，按毫秒取整，按 `at` 稳定排序后从 1 分配 `id`。
- `highlight`、`pause_prompt` 无附加字段。`note` 可加晚于 `at` 的 `unlock_at`。
- `quiz` 还须提供 2 至 6 个各 1 至 60 字的单行选项 `options`、整数 `answer` 和晚于 `at` 的 `reveal_at`。答案和作答均用零基选项序号。同一时刻最多 4 道题处于 `[at, reveal_at)`。

### 离线安利票根工坊

便携包根目录的 `安利票根工坊.html` 对应 [tools/replay_studio.html](https://github.com/shui-suan/yiqikan/blob/v0.13.0/tools/replay_studio.html)。可双击打开，选本地视频预览或只用时间轴编排。导出的是上述 v1 明文文件，视频、文件名和播放路径不会附在票根里。工具不依赖本机桥，浏览器可预览的格式取决于浏览器解码能力。参见[制作与回执对照](https://github.com/shui-suan/yiqikan/blob/v0.13.0/docs/REPLAY_STUDIO.md)。

先打开原票，再单独选择回执可对照已解锁的反应。比较模式不将回执追加到原稿。猜题回执沿用 `note` 文字，文件没有可验证的答题人身份。作答对照供朋友交流，不能作为可信成绩。作者编辑页和文件本身能直接看到答案，只有播放预演及播放器按时间揭晓。

## 桌面多集与个人片单

按 `player.capabilities` 的 `queue_labels`、`public_lists`、`series` 分别显示分组、公开片单和在线分集入口。缺少能力时隐藏对应入口。前两项也支持外部播放器，在线分集仅限 mpv（`PLAYER_UNSUPPORTED`）。桥要求本机桌面连接，其他入口返回 `FORBIDDEN`。

### 分组和标签

- `queue.labels {ids, rev?, group?, tags?}` 选择 1 至 50 个互异的个人片单 ID，按提交顺序返回 `{rev, items:[{id, group, tags}]}`。省略分组和标签时只读。提供任一字段时整批替换该字段，保留另一个字段。指定的 `rev` 过期或有条目已移出时返回 `STALE_QUEUE`，请刷新后重新选择。
- `group` 最多 32 字，空串清除分组。`tags` 最多 8 个，每个 1 至 16 字，空数组清除标签。使用单行纯文本，不含路径分隔符或尖括号。标签按 Unicode NFKC 和大小写折叠去重，保留首个写法。
- `queue.library` 加 `labels:true` 才会在每项返回 `group, tags` 并让 `query` 搜索它们。可独立传 `group` 和单个 `tag` 按上述规则精确匹配，空组名筛未分组。先筛选再分页，回收站同样适用。恢复条目保留分组和标签。
- 分组和标签只存本机。`queue.list`、`queue.trash.list`、`queue.updated`、房间消息和导出文件均不带这两个字段。收到变更事件后按需重查。

### 公开片单文件

| 桌面宿主请求 | 结果 |
| --- | --- |
| `window.save_list {ids?}` | 指定 1 至 200 个互异的个人片单 ID，按给定顺序导出。省略 `ids` 则按片单顺序取全部。保存返回 `{saved:true, cancelled:false, count, skipped}`，取消返回 `{saved:false, cancelled:true}`。 |
| `window.open_list {}` | 一次返回整份预览 `{cancelled:false, token, count, items:[{index, url, title}]}`，取消返回 `{cancelled:true}`。读取文件不联网、不入队、不播放。 |

两个窗口共用一个[系统文件框](https://github.com/shui-suan/yiqikan/blob/v0.13.0/desktop/host/README.md)，等待用户操作时不设固定超时，不自动重试。网页不能传路径、文件原文或直接调用内部的 `queue.public.import`、`queue.public.export`。

`.yqk-list.json` 使用 UTF-8，原文和规范化结果均不超过 64 KiB。含 1 至 200 条，每条仅有网址与 1 至 200 字单行纯文本标题。示例文件如下。

```json
{"format":"yiqikan.list","version":1,"items":[{"url":"https://www.bilibili.com/video/BV17Ky6zqETA/?p=3","title":"第 3 集"}]}
```

只接受 B 站 BV/av 播放页（可带 `?p=N`）、番剧 ep/ss、数字直播间及 YouTube 单视频页，统一为 HTTPS。导入遇到额外参数、私密链接、不安全标题、重复键或未知字段时整份拒绝。导出跳过本地文件、不合规链接与规范化后的重复项，`skipped` 为跳过数。敏感标题改用通用站名。超限、无可导出项或文件格式错误返回 `INVALID_LIST`，不截断片单。

### 在线分集预览

`series.resolve {url}` 按用户请求读取 B 站多 P、番剧、合集、系列或 YouTube 公开播放列表。仅按站点和标识符解析，不回传请求头、凭据或播放流地址。每次最多 200 集、2 MiB 元数据，超时 12 秒。同一标识符共用进行中的解析，最多并行 2 个解析，最多缓存 8 份结果各 60 秒。

- 首次返回 `{token, count, offset, has_more, room_session, items:[{index, url, title, duration}]}`。`count` 是总集数，`duration` 为秒数或 `null`。`room_session` 固定为开始解析时的房间会话，未入房则为 `null`。
- 后续用 `series.page {token, offset}`，`offset` 从 0 开始，最多等于 `count`。每页最多 50 条，条目预算 40 KiB。`has_more` 为真时下一页取 `offset + items.length`。
- `SERIES_URL` 表示入口不支持，`SERIES_TOOL` 表示随包工具缺失或不匹配，`SERIES_LIMIT` 表示超限。`SERIES_BUSY`、`BUSY`、`SERIES_TIMEOUT` 或 `SERIES_UNAVAILABLE` 时可稍后重试，失败不会写片单。

### 勾选后入队

两窗共用最多 8 份内存预览，文件和在线分集共计。每份生成后有效 600 秒，超量淘汰最早的一份。重启桥、过期或混用两类令牌返回 `STALE_LIST`，需重新预览。`indices` 必须是非空、互异的整数数组，使用全表从 1 开始的 `index`，按预览顺序加入。不能提交原始条目或网址。参数错误返回 `BAD_REQUEST`。

| 请求 | 目标 |
| --- | --- |
| `queue.public.add {token, indices, group?, tags?}` | 文件预览只能加入个人片单。 |
| `series.add {token, indices, target:"personal", group?, tags?}` | 在线分集加入个人片单。 |
| `series.add {token, indices, target:"room", room_session}` | 明确选择房间时传预览中的非空会话。换房或重连后返回 `STALE_ROOM`，发送失败返回 `NOT_IN_ROOM`。请在当前房间重新预览，禁止自动转发。 |

个人入队一次写入，按规范化网址与已有项和同批条目去重，分组和标签仅用于新增项。返回 `{ids, deduped, added, total, rev}`，`ids` 逐项对应预览顺序，`deduped` 为复用的 ID 列表，`added` 为新增数。个人片单超过 1000 项时整批返回 `BAD_REQUEST`。锁忙或读写失败返回 `STORAGE_BUSY` 或 `STORAGE_ERROR`。

房间仅发送一条 `pl_add`（`queue_only:true`、`select:false`），包含所选公开播放页及安全标题，帧空间不足时缩短或省略标题。链接仍超限返回 `SERIES_LIMIT`。返回的 `{submitted}` 仅表示提交数，实际去重结果以 `playlist_updated` 为准。房间超过 1000 项或总长度超限时服务端返回 `playlist_full`，整批不加入。以上操作都不自动切片或播放。

## 同步诊断、默契加速与跳转撤回

以下两条 `room.*` 动作使用 `plugin.call {plugin_id:"sync",action:"room.…",args:{…}}`。`control.*` 直接通过桌面桥调用。新增能力均为可选，房间协议仍为 v1。旧页面可忽略新增字段。

### 本机诊断

`player.capabilities.room_diagnostics === true` 时可请求 `room.diagnostics`。`args` 只接受可选的 `room_session` 和布尔值 `export`。省略会话可以查离线或重连状态，带旧会话返回 `STALE_ROOM`。仅限桌面本机，不发房间消息，也不触发 `room_updated`。

| 返回字段 | 含义 |
| --- | --- |
| `v`、`status` | 格式 1。`offline`、`connecting`、`reconnecting` 或 `connected`。 |
| `samples`、`rtt_ms`、`jitter_ms` | 当前连接最近最多 12 个样本，往返时间、相邻往返时间差绝对值的平均数。少于 2 个样本不显示抖动。 |
| `clock_offset_ms`、`clock_age_ms` | 服务端单调时钟减本机单调时钟、距离上次接受房间时钟的时间。时钟差不能用作影片进度差。四个毫秒字段无法测量时为 `null`，0 是有效值。 |
| `buffering`、`stalls`、`reconnects` | 本机跟随房间时的缓冲状态、缓冲次数与重连次数。计数跨本次房间重连保留，离房清零。 |
| `corrections` | 自动纠偏总次数，等于 `seek_corrections` 与 `rate_corrections` 之和。 |
| `advice_code`、`advice` | `offline / waiting / stale / buffering / sampling / jitter / latency / normal` 及中文建议。 |
| `text` | 仅在显式 `export:true` 时返回。按固定字段生成的纯文本，不含地址、端口、身份、邀请码、文件信息或日志。只应由用户明确选择复制。 |

### 默契加速

`room_updated` 与房间状态中的 `nitro` 为 `null` 或 `{round,count,needed,base,active,available}`。至少两人，服务器和全员均需支持此能力，有当前点播条目。`count` 为已按住的人数，`needed` 是房间总人数，`base` 是原倍速。没有能力或直播时隐藏。仅当本机跟随播放且 `available` 为真时允许开始。

- `room.nitro` 必传 `{room_session,item,round,held}`。按下时保存会话、整数 `Number(room.current.id)` 和 `nitro.round`。`held` 为布尔值。返回 `{submitted:true}` 只表示已提交，实际加速看 `active`。
- 按住发送 `true`，每 500 ms 续一次。松手、失焦、控件关闭或失去可用性时停止续发，按原三元组发一次 `false`。会话、条目或轮次过期立即停止，禁止替用户自动发起下一轮。`STALE_ROOM / STALE_NITRO / NO_NITRO / BUSY / BAD_REQUEST` 均不自动重试。
- 全员确认且同步播放时分四步升至 2 倍，保持原有基础倍速与控制权。任一方松开、退出、缓冲或投票过期时恢复。服务端租期 1.8 秒。客户端收不到房间时钟时另有本地恢复保护。普通长按加速 `control.boost` 仍独立。
- 房间握手通过可选 `nitro:true` 协商。混用旧版时禁用本轮投票，照常播放、暂停与跳转。

### 跳过片头和撤回

`player.capabilities.seek_undo === true` 时可使用下表。`entry` 必须是当前影片的整数标识。客户端应丢弃切片之前的请求结果。

| 请求 | 返回及约束 |
| --- | --- |
| `control.skip_intro {entry,seconds?,smart?,scope?,room_session?,room_item_id?}` | 默认跳 90 秒。省略秒数或传 90 时默认开启 `smart`，在 mpv 的片头章节内优先跳到下一章，否则前进指定的 1 至 600 秒。传 `smart:false` 固定按秒跳。`scope` 默认为 `personal`，明确选择 `room` 时需有控制权限且正在同看。有房间时两种范围均须校验会话和当前条目的字符串 ID。返回 `{entry,scope,undo,chapter,target}`，`chapter` 表示命中章节，`target` 表示跳到的秒数。拒绝直播、未知时长或跳到片尾及以后的请求。 |
| `control.seek_state {entry}` | 返回 `{entry,undo}`。桌面 `control.seek` 或 `bookmark.jump` 成功后也可查，原请求响应结构保持不变。 |
| `control.undo_seek {entry,undo_id}` | 只使用本机签发的一次性凭据，不能传目标位置。返回 `{entry,scope}`。个人撤回保持个人回看。公共请求仍待房间确认，最终位置以房间更新为准。 |

`undo` 为空或 `{undo_id,remaining_ms,scope,pending}`。仅保留最近一次，最多 10 秒。`pending:true` 表示尚未取得公共跳转确认，可短暂等待后重查状态，提前撤回返回 `BUSY`。过期、被取代或已使用返回 `STALE_SEEK`，影片变化返回 `STALE_MEDIA`。切片、会话或校准变化后不可沿用旧凭据。

新服务器快照带 `seek_undo:true`。服务端仅为发起者临时保留其上次公共跳转前的位置，收到 `undo_seek` 时重新检查条目、权限、版本和期限。期间有人改变公共时间线就拒绝，不能用撤回覆盖朋友的新操作。旧服务器仍可正常跳转及个人撤回，公共撤回不可用。私人回看位置、校准偏移和本地凭据不参与公共撤回。

## 本机轨道记忆与字幕编码

按快照 `player.capabilities.track_preferences` 和 `player.capabilities.subtitle_encoding` 分别判断支持情况。旧桥或能力缺失时隐藏对应设置，保留原来的选轨操作。以下设置只保存在本机，不修改房间协议。

- `control.track_preferences {}` 返回 `{audio,subtitle}`。写入时传一项或两项，如 `{"audio":"jpn","subtitle":"zh-Hans"}`，返回更新后的两项。语言码允许 2–3 个字母和可选的 2–4 字母子标签，统一为小写，`_` 转成 `-`。空串表示跟随播放器。下次加载生效，优先使用该片能匹配的选择，其次首选语种，最后跟随播放器。
- `control.track_preferences {"clear":true}` 清空单片记忆，保留首选语种。清空语种另传 `{"audio":"","subtitle":""}`。`track-preferences.json` 最多记录 100 部的标识摘要、轨道选择、主字幕显隐、延迟与编码偏好。关闭观看记录、直播和临时替代片源不使用单片记忆。不会按历史路径打开字幕，无法自动发现的外挂需再次选择。
- `encoding` 为空串表示无识别结果，`converted` 表示在使用临时副本。只有 `can_recode === true` 的本机外挂轨可发送 `control.subtitle {"entry":7,"id":3,"encoding":"Big5"}`，成功后以完整返回值替换列表，轨道 ID 可能变化。保持原有 `window.open_subtitle {entry}`，网页不得直接指定路径。
- 支持 `auto`、`UTF-8`、`UTF-16LE`、`UTF-16BE`、`GB18030`（含 `GBK`）、`Big5`、`Shift-JIS`。仅处理不超过 16 MiB 的本地 SRT、ASS、SSA、VTT 和 LRC。旧编码推断可能有歧义，允许手动纠正。播放器按需读取临时 UTF-8 文件，不改原件、全局编码或托管弹幕。

## 浏览器侧栏投送

仅由已登记的本机 Native Messaging 主机处理，来源为 `entry:browser-ext`。扩展从用户选中的网页提取公开链接，不转发 Cookie、请求头、播放器直链或跟踪参数。手填链接与原有右键个人收藏仍按个人数据对待。详见 [扩展安装及登记](https://github.com/shui-suan/yiqikan/blob/v0.13.0/extension/README.md)。

| 请求 | 参数 | 约束 |
| --- | --- | --- |
| `queue.add` | 沿用原参数并设 `select:false` | 加入个人片单，保持当前播放 |
| `browser.room.add` | `{url,room_session}` | 只接受规范化公开链接。明确选择当前房间才可调用，以 `play:false` 入队，断开或房间已变时拒绝，不跨房重试 |
| `browser.series.resolve` | `{url}` | 用户点击选集后才解析 B 站视频、合集或 YouTube 公开播放列表 |
| `browser.series.page` | `{token,offset}` | 从 0 起，按实返条数翻页，单页最多 50 条并受大小限制 |
| `browser.series.add` | `{token,indices,target,room_session?}` | `indices` 为从 1 起的序号。`target` 为 `personal` 或 `room`，仅后者必须带当前房间会话。不可提交任意分集地址 |

选集复用桌面多集返回结构与 200 条上限。预览令牌与桌面独立，最多 8 份，10 分钟失效。重连或切换处理端后应重新预览。备份与恢复只提供[本机离线工具](https://github.com/shui-suan/yiqikan/blob/v0.13.0/docs/PROFILE_BACKUP.md)，不向网页或扩展开放文件读写与恢复接口。

## 画面色彩预设

`player.capabilities.video_color === true` 时可对本机 mpv 生效。旧桥无此字段时隐藏入口。VLC 和 MPC 保留本机安装记录，切回 mpv 后生效。画面设置和个人片单均不经选片协议上报。

- 查询 `market.list {"section":"appearance","category":"video","settings":true}`。列表项的 `kind` 为 `video`、`activation` 为 `slot`，`slots.video` 为当前生效项的 `{id,kind,name}`，未选中时省略。切换沿用市场安装或启用流程，同组自动互斥。收到市场变更事件后重新查询。
- `video.color` 权限只允许 `brightness`、`contrast`、`saturation` 和 `gamma` 四个整数，各为 −30 至 30。滑条修改时提交完整四项。基础亮度 +4 配合深夜柔光 −10，mpv 收到 −6。普通亮度滑条仍显示和修改基础值。撤权、停用、卸载恢复最新基础值。
- `yiqikan.low-light` 深夜柔光、`yiqikan.vivid` 鲜明动漫、`yiqikan.film` 影院胶片均为 1.0.0。新包仅进 v3 目录。安装后插件存档升级至格式 8，回退旧版前先在新版卸载全部画面插件，仅停用无效。详见[画面参数](MARKET.md#画面色彩预设)。

## 房间投票选片

本机桌面通过 `plugin.call` 调用同步插件，房间房主和成员均可读取自己那份快照。初始状态和 `room_updated` 的 `ballot` 缺失或为 `null` 时隐藏整个入口。新服务器在 `welcome` 提供 `ballot:true`，支持的客户端通过 `hello.ballot:true` 和非空 `sid` 加入。未协商的客户端照常使用原有同步和房间片单，收不到候选或投票消息。

```json
{"plugin_id":"sync","action":"room.ballot","args":{"op":"get","room_session":"0123456789abcdef01234567"}}
```

`get` 直接返回本机最新的对象。每次写操作都要携带当时的 `room_session`、`round` 和 `op`。`round` 是服务端给出的 16 位小写十六进制令牌。开始、取消、开牌均会轮换令牌，切房或重连会更新本机会话。写请求返回 `{"submitted":true}` 仅表示已发出，请等待 `room_updated`。不根据本地点击先加票，也不对过期请求自动重试。

| `op` | 额外字段 | 规则 |
| --- | --- | --- |
| `get` | 无，不传 `round` | 获取当前状态 |
| `start` | 无 | 房主从空闲或已开牌状态开始下一轮。固定参与席位，迟到者旁观 |
| `submit` | `url`，可选 `title`、`anonymous` | 每席一部，最多 12 部，`anonymous` 默认 `true`，显式传 `false` 即时署名 |
| `pick` | `id` | 投一票，可改投。重复选择同一项不累加 |
| `ban` | `id` | 每席每轮一次，否决后清掉该候选已有的票，其他人可改投 |
| `reveal` | 无 | 房主开牌，显示所有投稿者。未否决的正票最高者胜出，同票按投稿先后 |
| `cancel` | 无 | 房主清空本轮，不撤回已排入片单的影片 |

候选仅接受公开点播页。B 站支持 `https://www.bilibili.com/video/BV1qW4y1a7fU/`、av 视频、番剧 ep/ss。分 P 在视频斜杠后加 `?p=3`，第 1 P 省略参数。YouTube 只接受 `https://www.youtube.com/watch?v=` 后接 11 位视频 ID。不接受直播、短链、路径、签名直链或额外参数。可省略标题，手填限 60 字，避免网址、邀请码、隐私和特殊标点。必须由用户明确选择并确认投稿，不从个人片单自动提交。

```json
{"phase":"open","round":"0123456789abcdef","eligible":true,"submitted":null,"picked":1,"banned":null,"winner":null,"items":[{"id":1,"url":"https://www.bilibili.com/video/BV1qW4y1a7fU/?p=3","title":"","by":null,"votes":1,"banned":false}]}
```

- `phase` 取 `idle`、`open`、`revealed`。成员操作要同时满足 `phase === "open"` 和 `eligible`。房主席位通过房间的房主字段识别。`submitted`、`picked`、`banned` 分别是本人投稿、当前选择、已否决的候选 ID，`winner` 为胜者 ID。均为从 1 开始的整数或 `null`，与房间片单 ID 无关。`items[].banned` 为布尔值。
- 候选名称、链接和票数在投票期间公开，`by:null` 表示暂时不显示投稿人。服务器知道投稿者。显示文本使用 `textContent`。投票期间重连沿用同名、同客户端会话的席位。房主离开时终止该轮，不提前揭晓。席位限制不能证明现实身份。
- 空票或全部被否决时不改片单。胜者排在当前影片之后，无当前影片则排首位，已存在则移动，正在播放则保持。不会切换当前片、开播或跳转。片单放不下时本轮保持开放。以常规 `playlist_updated` 为准。
- 桥接拒绝可能返回 `NO_BALLOT`、`STALE_ROOM`、`STALE_BALLOT`、`FORBIDDEN`、`BAD_REQUEST`、`BALLOT_OPEN`、`BALLOT_SPECTATOR`、`BALLOT_FULL`、`BALLOT_DUPLICATE`、`BALLOT_UNAVAILABLE` 或 `BALLOT_BAN_USED`。服务器还会再次校验，并用原有房间错误通道提示操作过快或片单已满。发生并发变化时重新读取状态。

## 散场盲评与观影接龙

两项能力各自协商。桌面以 `plugin.call` 调用 `sync`，初始状态和 `room_updated` 中分别读 `afterglow` 和 `chain`。对应字段缺失或为空就隐藏该入口。浏览器扩展不能读取完整记录或写入活动。离房、重连、换会话时清空缓存。

```json
{"plugin_id":"sync","action":"room.afterglow","args":{"op":"get","room_session":"0123456789abcdef01234567"}}
{"plugin_id":"sync","action":"room.afterglow","args":{"op":"submit","room_session":"0123456789abcdef01234567","round":"0123456789abcdef","text":"镜头转回车站的时候我才懂","mood":"moved"}}
{"plugin_id":"sync","action":"room.chain","args":{"op":"pick","room_session":"0123456789abcdef01234567","round":"fedcba9876543210","id":17}}
```

- 两个只读操作都只传 `op` 和本机 `room_session`。`get` 返回该成员可见的完整状态。`export` 在本机生成 `{markdown}`，不保存文件、不发聊天、不上传。两种记录相互独立，仅在当前房间保留最近一轮。
- 写操作都要传 `op`、本机 `room_session`、对应活动的最新 `round`（16 位小写十六进制字符串）和下表列出的附加字段。不传昵称、路径、网址、顺序或控制指令。收到 `{submitted:true}` 只表示请求已送入本机网络队列，等摘要或房间错误再更新界面。不得自动重发旧操作。
- `room_updated` 省略短评、接片记录和候选 ID。摘要变化后按需调用 `get`，不要只比较 `round`，因为同轮提交会改变人数。更新期间若会话或回合切换，丢弃迟到的响应。条目均用正整数房间 ID。
- `STALE_ROOM` 或 `STALE_SOCIAL` 要求重新取状态。`NO_AFTERGLOW`、`NO_CHAIN` 表示能力不可用。`FORBIDDEN` 表示无权管理，`BAD_REQUEST` 表示格式或内容不合要求。服务端仍会核对房主、席位、片单和限频，可能异步拒绝已发送的操作。

### room.afterglow

| op | 附加字段 | 限制和结果 |
| --- | --- | --- |
| start | item | 房主指定当前点播条目。正在征集时不能覆盖。 |
| submit | text, mood | 仅限本轮参与者，每人一条。全员提交自动揭晓。 |
| reveal | 无 | 房主可提前揭晓，未提交者不生成卡片。 |
| cancel | 无 | 房主清空本轮内容。 |
| export | 无 | 仅揭晓后的开局席位可导出散场纪念。 |

`get` 返回 `{phase,round,item,eligible,submitted,count,total,cards}`。阶段依次为 `idle`、`open`、`revealed`。空闲时 `item` 为 null。`eligible` 表示本轮有席位，`submitted` 表示本人已交。仅在 `open && eligible && !submitted` 时允许交卡。揭晓前及非参与者的 `cards` 始终为空数组。揭晓后按开场席位顺序显示 `{by,text,mood}`，不要用 HTML 插值。

短评为无首尾空白的 1 至 80 个 Unicode 码点，不接受换行、链接、HTML、路径及常见私密凭据。心情枚举为 `love` 喜欢、`laugh` 笑了、`moved` 感动、`wow` 惊喜、`think` 回味、`calm` 平静。服务器在内存中处理原文，其他参与者在揭晓前收不到原文。导出省略昵称、房间和片源，保留转义后的短评，请在分享前核对自己写入的内容。

支持盲评的房主在场时，服务端确认自然片尾即可自动开局。直播、过期片尾、同次选片已开局或仍在征集时不会自动再开。不阻塞连播，下一部已开始时仍按盲评的 `item` 标明上一部。开局时固定支持该能力的成员席位，迟到和旧版成员不计入人数。成员中途离开可由房主提前揭晓。房主离开会清空活动。

### room.chain

| op | 附加字段 | 限制和结果 |
| --- | --- | --- |
| start | 无 | 房主从已有待选房间条目开局，第一棒是房主。直播中不能发起。 |
| pick | id | 当前接片人选择一部。仅调整队列，不切片、不自动播放。 |
| skip | 无 | 房主跳过当前一棒。 |
| finish | 无 | 房主结束并保留记录，达到 50 棒也会自动结束。 |
| cancel | 无 | 房主清空活动记录，已排好的片单不回滚。 |
| export | 无 | 在 finished 阶段导出今晚的接龙清单。 |

`get` 返回 `{phase,round,eligible,next,count,path,choices}`。阶段为 `idle`、`active`、`finished`。`eligible` 表示当前轮到自己，`next` 是当前接片人的昵称，`count` 是已接部数。`path` 依次记录 `{id,by}`。`choices` 是开局时固定的候选中尚未选过的 ID，展示时与最新房间片单取交集并去掉当前影片。没有可选条目时提示房主结束。

成员按开场顺序轮换，自动略过离线席位。每次换棒都会更换 `round`。接片按顺序放到当前影片和已接影片之后。导出只保留安全公开片名，其余显示「影片已隐藏」。接龙与投票选片、放映路线互斥，盲评可并行。

`AFTERGLOW_PHASE`、`AFTERGLOW_SEAT` 分别表示盲评阶段或席位不符。`CHAIN_TURN`、`CHAIN_CHOICE`、`CHAIN_PHASE`、`CHAIN_EMPTY` 分别表示未轮到本人、候选失效、阶段错误或没有待选片。`CHAIN_CONFLICT` 表示有投票或路线正在进行，反向冲突为 `CHAIN_ACTIVE`。

## 放映路线

放映路线从个人或房间片单挑出 3 至 5 层，逐层选片。路线的推进和播放器的控制分开。`resolve` 决定看哪一部，`complete` 表示用户已确认看完。播放、暂停、拖动进度和自然播完都不代替这两步。

### 入口与回包

- 单人在桌面直接调用 `spire.session`，先传 `{"op":"get"}` 获取本机状态。写操作成功直接返回完整状态，另一扇窗订阅 `playback`，从 `spire.updated` 直接读取完整状态。单人采用个人片单的字符串 ID。要播放选中项，用户确认后另调 `queue.select` 并传 `{id}`。
- 房间使用 `plugin.call` 的 `sync` 插件，始终带当前 `room_session`。`get` 返回自己看到的完整状态。写操作返回 `{"submitted":true}` 仅表示已发送，等 `room_updated.spire` 确认。房间片单用正整数 ID，勿混用个人片单 ID。
- 进入房间时，服务端在 `welcome` 声明 `spire:true`，客户端在 `hello` 中声明相同能力并提交非空 `sid`。仅已协商的成员能接收路线状态。无此能力或缺少 `spire` 时不展示联机入口，旧端仍可正常使用原有片单和同步。
- 每次写入传当前状态的 `round`，它是 16 位小写十六进制字符串。推进到下一阶段后要用新值。请勿缓存投票或在重连后自动重发。`get`、`plan` 和 `report` 不传 `round`。

```json
{"plugin_id":"sync","action":"room.spire","args":{"op":"get","room_session":"0123456789abcdef01234567"}}
```

```json
{"plugin_id":"sync","action":"room.spire","args":{"op":"start","room_session":"0123456789abcdef01234567","round":"0123456789abcdef","layers":[{"kind":"watch","ids":[11]},{"kind":"fork","ids":[21,22]},{"kind":"blind","ids":[]}]}}
```

### 操作

| `op` | 额外字段 | 行为 |
| --- | --- | --- |
| `get` | 无 | 读取当前状态，包括空闲阶段的 `round` |
| `plan` | `ids` | 从 3 至 12 个不重复的片单 ID 生成 `{layers}` 草案，仅在本机计算。确认后另发 `start` |
| `start` | `layers` | 从 `idle` 或 `finished` 开始。每层含 `kind` 和 `ids`，全图 ID 不可重复。开始后进入 `choosing` |
| `pick` | `choice` | 岔路投左传 1，投右传 2。同一席位一票，可改选。无票时不能确定，同票走左边 |
| `submit` | `url`、可选 `title` | 仅房间盲盒层使用。与[房间投票选片](#房间投票选片)相同的规范公开点播页和短标题。每人每层一部，含预置项共限 12 部。需明确确认投稿 |
| `resolve` | 无 | 确定影片，进入 `watching`。盲盒从非空候选池随机抽一部，未中投稿不公开。房间内当选影片排在当前影片之后，无当前影片就排首位。选中正在播放的影片则保持原位 |
| `complete` | 无 | 给本层记一次收藏，进入下一层 `choosing`。最后一层完成后进入 `finished` |
| `report` | 无 | 仅在 `finished` 返回 `{markdown}`，含走过的路线、岔路未选的一侧和收藏统计。复制与分享由用户决定 |
| `cancel` | 无 | 清空本局状态，不撤销已选入房间片单的影片 |

`watch` 放一个 ID，`fork` 放两个，`blind` 放 1 至 12 个。房间盲盒可以从空数组起步，等成员投稿。房间只有房主能开始、确定、完成或取消。房间的放映路线和独立投票选片不能同时进行。`ballot.phase` 为 `open` 时开始路线返回 `BALLOT_OPEN`，`spire.phase` 为 `choosing` 或 `watching` 时启动投票返回 `SPIRE_ACTIVE`。先结束或取消其中一项。

开局固定参与席位，迟到者旁观。重连时要保留原 `sid` 与昵称。换房主会取消本局。服务器处理投稿时会知道来源，其他成员的路线状态看不到投稿者。已有房间片单本来就对全房公开，隐藏盲盒预置 ID 无法隐藏原片单。

### 状态

```json
{"phase":"choosing","round":"0123456789abcdef","level":2,"eligible":true,"layers":[{"kind":"watch","ids":[11]},{"kind":"fork","ids":[21,22]},{"kind":"blind","ids":[]}],"votes":[1,0],"picked":1,"submitted":false,"pool":0,"path":[{"level":1,"kind":"watch","selected":11,"skipped":null,"reward":"star"}],"relics":{"star":1,"compass":0,"moon":0}}
```

- `level` 从 1 开始，空闲为 0。`eligible` 表示本人有参与资格，`votes` 依次为左右票数，`picked` 为自己的 1、2 或 `null`。`submitted` 为本人本层是否投稿，`pool` 为当前盲盒的预置项数加投稿数。抽签前才进行去重，同一候选由多个人提交仍只计一次抽签机会。所有盲盒在 `layers` 中的 `ids` 均返回空数组。不要把回包用作重开时的原始草案。
- `path` 每层确定后追加一项。`selected` 是入选片单 ID，`skipped` 只在岔路记录另一个 ID。`reward` 在观看中为 `null`，确认完成后普通、岔路、盲盒分别获得 `star` 星章、`compass` 罗盘、`moon` 月石。`relics` 为总计。收藏仅作纪念，不授予播放器控权。
- 战报仅使用通过白名单的公开短片名。本地文件、标记 `local_no_export` 的条目、无法匹配及不合规的标题显示「影片已隐藏」。战报无链接、路径、原始 ID 和投稿人。使用纯文本展示，分享前由用户核对内容。
- 碰到 `STALE_ROOM` 或 `STALE_SPIRE` 请重新读取状态并让用户确认。`SPIRE_ACTIVE` 表示已有未完成的路线。`SPIRE_PHASE` 表示阶段不符，`SPIRE_SPECTATOR` 表示本轮旁观，`SPIRE_EMPTY` 表示还缺票或盲盒候选，`SPIRE_FULL` 表示达到投稿限制。`NO_SPIRE` 时隐藏联机入口。`SPIRE_MISSING` 表示影片不再可用。`PLAYLIST_FULL` 时先腾出空间，再由房主确认。服务器会再次校验权限与状态。

## 播放功能与兼容

以下为v0.13.0 Windows 桌面接口。新页面从 `hello.snapshot.player.capabilities` 逐项判断。无字段即隐藏，外部播放器不按引擎名猜功能。只有硬解配置可无片调用。其余播放请求带当前 `playback.entry` 整数，换片后丢弃旧响应，`STALE_MEDIA` 时刷新，勿重发旧条目的操作。

| 能力 | 请求和返回 | 可用范围 |
| --- | --- | --- |
| `hwdec` | `control.hwdec {}` 查询，传 `{mode:"auto-safe"}`、`{mode:"d3d11va"}` 或 `{mode:"no"}` 立即应用。返回 `{mode,active}` | mpv。默认安全自动。写入本机 `playback-preferences.json` 并纳入资料备份。画面稳定后重查实际解码，`active:null` 表示未知，`"no"` 表示软解。指定 D3D11VA 后驱动仍可能回退 |
| `audio_delay` | `control.audio_delay {entry}` 查询。二选一加 `step`（±0.05 或 ±0.1）或 `reset:true`，返回 `{entry,delay}` | mpv、VLC。单位秒，正值声音晚，调整范围 ±10 秒。只在本机播放器生效，换片后重查 |
| `chapters` | `control.chapters {entry}` 返回 `{entry,chapters:[{index,start,title}],current,intro_end}`。最多读取前 160 项，索引从 0 开始，尚未到首章时为 −1 | mpv 点播。时间为秒，标题只用纯文本渲染。仅当前位置落在明确的片头章节且存在下一章时返回正文起点，否则为 null |
| `chapters` | `control.chapter {entry,index}` 或 `{entry,direction:"previous"}` / `"next"`，返回 `{entry,index,start,scope:"personal",undo}` | 个人跳转，在房间会切为个人回看。无相邻章节返回 `NO_CHAPTER`。不把章节名发给朋友 |
| `video_view` | `control.video_view {entry}` 查询。每次加一个参数，`aspect` 取 `original`、`16:9`、`4:3`、`21:9`，`rotation` 取 0、90、180、270。返回 `{entry,aspect,rotation}` | mpv。旋转为绝对角度，转一次传当前值加 90 再对 360 取余。换片复原，未知自定义比例可能返回 null |
| `frame_step` | `control.frame_step {entry,step:1}` 或 `step:-1`，返回 `{entry,step}`，实际位置等播放事件 | mpv 可跳转视频。暂停后步进，限单人或个人回看 |
| `ab_loop` | `control.ab_loop {entry}` 查询，附 `a,b` 从 A 开始循环，附 `clear:true` 取消。返回 `{entry,a,b,available}`，未设置时两点均为 null | mpv。两点为非负秒数，间隔至少 0.1 秒，B 不超过片长。跟随房间时不可设置，回房、追赶和换片时清空 |
| `audio_tracks` | 沿用 `control.audio_tracks {}`、`control.audio_track {entry,id}`，按返回的正整数轨号切换，成功后按 `selected` 刷新 | mpv、MPC-HC、MPC-BE。MPC 不保存单片轨道记忆。外部播放器的字幕选择和微调仍用其原生菜单 |

**跳片头**　沿用 `control.skip_intro` 和现有房间会话校验、十秒撤销。默认 90 秒优先识别当前 OP、Opening、片头、オープニング等章节，其他自定秒数默认按秒跳。可传布尔 `smart` 覆盖策略。没有可靠章节或不在片头内时回退原逻辑。返回值新增 `chapter`（是否命中）与 `target`（秒）。需明确选全房间且有控权才能带大家一起跳。

**整季导入**　`folder_import` 为真时调用 `window.open_folder {}`，将其加入原生窗口免超时名单。取消返回 `{cancelled:true}`，成功返回 `{cancelled:false,added,duplicates,total,rev}`。仅追加个人片单，按 `queue.updated` 刷新，不开播。只扫描本层，最多 4096 个目录项、200 个有效视频，超限整批取消。网页不能传路径，也不能调用宿主私有的 `queue.import_folder`。拖入一个目录时用 `window.drop {mode:"folder"}`，随消息附带系统提供的单个 File 对象，成功返回同样统计并附 `folder:true`。目录从任意落点只加入个人片单，混合拖入时拒绝整批。

**分享文案**　`share_text` 为真时将分享文案或 BV 号交给 `link.extract {text}`，最多 8192 字符。仅将返回的 `{url,host,short}` 中的 url 送入原有链接确认流程。支持 B 站分 P、b23.tv、YouTube 和 Twitch 等。纯网址、签名直链和邀请码走原流程。提取不联网，短链展开后仍须确认不受信任的最终域。不要自动确认或把整段文案存作片名。

**IPv6**　`window.networks` 和 `room.networks` 保留 `{name,address,kind}`。建房的 `address` 可传裸 IPv6 或带方括号的 IPv6。地址带端口时写成 `[地址]:端口`。局域网自动选择优先 IPv4，不自动用公网 IPv6。链路本地、组播和回环不列入。仅开发环境手动指定 `::1` 进行本机验收。沿用 YQK4 和 TLS-PSK。

**失败处理**　参数无效为 `BAD_REQUEST`，端不支持为 `PLAYER_UNSUPPORTED`，禁止调用为 `FORBIDDEN`，播放器未确认或重连为 `PLAYER_UNAVAILABLE`。直播无时间轴为 `LIVE_STREAM`，不可定位为 `NOT_SEEKABLE`，需先个人回看为 `PERSONAL_ONLY`。目录相关错误包括 `BUSY`、`DIALOG_FAILED`、`INVALID_FOLDER`、`FOLDER_LIMIT`、`NO_VIDEOS`、`TIMEOUT`、`STORAGE_ERROR`。多链接为 `MULTIPLE_LINKS`，无法识别为 `INVALID_MEDIA`。首次 IPv6 连接被操作系统拒绝为 `IPV6_DENIED`，无合适网卡为 `NO_NETWORK`。
