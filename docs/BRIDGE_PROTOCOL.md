# yiqikan 桥协议与插件接口规范 v1（`yqk-bridge/1`）

本文记录本机调用协议。接入前先确认消息由谁处理。

| 入口 | 使用范围 |
| --- | --- |
| `window.*` | [桌面宿主](https://github.com/shui-suan/yiqikan/blob/main/desktop/host/README.md)处理窗口、文件选择与下载。参见[组件管理](https://github.com/shui-suan/yiqikan/blob/main/desktop/host/README.md#组件管理)和[应用内更新与播放器输入](https://github.com/shui-suan/yiqikan/blob/main/desktop/host/README.md#应用内更新与播放器输入)。 |
| `queue.*`、`control.*`、`market.*` | 本机桥按已认证会话的权限分发。`market.*` 只向桌面开放，详见[插件管理](MARKET.md#桥请求)。 |
| `plugin.call` 指定 `plugin_id:"sync"` | `room.*` 是本机同步插件动作名。跨设备传输遵循[房间协议 v1](PROTOCOL.md)。 |
| `browser.*` | 浏览器扩展通过 Native Messaging 和本机转发器通信，详见[浏览器侧栏投送](#浏览器侧栏投送)。 |

## 1. 会话与隐私

- 个人片单和房间片单互相独立。退出房间保留个人片单。明确选择分享后才将条目加入房间。
- 个人片单由 `queue.json` 持久化。跨进程访问使用 `queue.lock`，写临时文件后以 `os.replace` 替换。未登记本机桥时，扩展暂存的条目按 `client_item_id` 幂等迁移。
- 仅打开侧边栏时不启动播放器。浏览器按用户操作读取播放进度，不向本机桥提交网站 Cookie、登录令牌或请求头。网址本身也可能包含私密参数，提交前应先确认。
- 本机播控只接受列出的操作。遇到 `UNTRUSTED_DOMAIN` 时展示最终 `host`，用户同意后才用 `trust_once:true` 和对应的 `trust_host` 重试。目标改变要重新确认。
- 本机路径只供本地查找。遵守[个人文件名](#个人文件名)约定，勿将 `local_title`、`local_path`、本机令牌或含凭据的网址转入房间、分享文件和日志。
- 每条本机桥消息使用 `v:1`。接收方忽略不认识的事件和新增字段，调用前按 `hello` 返回的能力与状态判断支持范围。未知请求仍可能收到错误响应。

## 2. 总体拓扑与传输层

- **浏览器**　扩展与 `native_host.py` 之间使用 4 字节小端长度和 UTF-8 JSON。无活跃播放器时，转发器以 `standby` 模式管理个人片单。`open` 或 `queue.select` 可按需拉起播放器，连接后进入 `live` 模式。扩展不接触本机令牌。
- **桌面**　Windows 宿主与本机桥通过命名管道传输 UTF-8 JSON，每条以换行结束。普通帧含换行最多 65,536 字节。只有已认证桌面的文件操作可放宽到 512 KiB，分别为 `replay.import`、`replay.export`、`queue.public.import` 请求及 `replay.export`、`queue.public.export`、`queue.public.import` 响应。文件内容仍须通过各自格式和大小检查。
- **宿主事件**　`window.pointer` 携带 `active,inside,x,y,top,bottom,left,right`，坐标按播放器客户区归一化。`window.update_start`、`window.update_cancel`、`window.update_install` 只在宿主处理，两窗共享 `window.update_progress`。浏览器扩展与远端房间无权提交这些命令。

### 2.1 本机实例发现与认证

`runtime.json` 位于当前实例的数据目录。不要推测管道名，先读取 `default_instance_id` 对应的记录。下例以占位符替代真实端点和令牌。`started_at` 为 Unix 秒。

```json
{
  "v": 1,
  "default_instance_id": "demo",
  "instances": [
    {
      "v": 1,
      "instance_id": "demo",
      "pid": 12345,
      "mpv_pid": 12340,
      "transport": "pipe",
      "endpoint": "<本机管道>",
      "token": "<本机令牌>",
      "started_at": 1765635600
    }
  ]
}
```

直连客户端第一帧必须是携带 `payload.token` 的 `hello`。认证失败会返回 `UNAUTHORIZED` 并断开。桌面会话身份由首次认证确定。非 Windows 环境的本机桥使用 Unix 套接字。

## 3. 入口与本机桥

### 3.1 统一消息信封

下面是本机测试客户端的请求示例。按行发送，每次连接先完成握手，用唯一的 `id` 匹配响应。订阅时提交完整主题集合。示例只加入个人片单，不立即播放。

```jsonl
{"v":1,"kind":"req","id":"a","type":"hello","origin":"entry:test","payload":{"token":"<本机令牌>"}}
{"v":1,"kind":"req","id":"b","type":"subscribe","origin":"entry:test","payload":{"topics":["queue","playback","plugins","history","toast"]}}
{"v":1,"kind":"req","id":"c","type":"queue.add","origin":"entry:test","payload":{"items":[{"input":"https://www.bilibili.com/video/BV1qW4y1a7fU/","client_item_id":"demo-1","start_pos":12}],"select":false}}
```

响应 `res` 与推送 `evt` 可能交错到达。推送用本连接的 `seq` 排序。下例分别为成功入队、界面提示和陌生域名失败响应。

```jsonl
{"v":1,"kind":"res","id":"c","ok":true,"data":{"ids":["it_1234567890"],"deduped":[],"total":1,"rev":1},"error":null}
{"v":1,"kind":"evt","seq":1,"type":"ui.toast","payload":{"level":"info","text":"已加入片单"}}
{"v":1,"kind":"res","id":"d","ok":false,"data":null,"error":{"code":"UNTRUSTED_DOMAIN","host":"example.org","message":"请确认来源"}}
```

常见错误有 `BAD_REQUEST`、`UNAUTHORIZED`、`UNSUPPORTED_VERSION`、`INVALID_MEDIA`、`UNTRUSTED_DOMAIN`、`FILE_NOT_FOUND`、`LOAD_FAILED`、`LOAD_TIMEOUT`、`PLAYER_UNAVAILABLE` 和 `PLUGIN_NOT_FOUND`。批量请求若返回 `error.index`，它是本次 `items` 内从 0 开始的下标。

### 3.2 媒体项

`queue.add` 中每条输入使用 `input`。个人队列在本机生成字符串 `id`，房间使用独立的整数编号。打开网址应在标准化前提取起播秒数，显式传入非负的 `start_pos`。不要靠短链接或网址中的时间参数保存进度。

以下为一条个人队列记录的示例。桌面展示视图可能省略 `uri` 和 `client_item_id`。本地文件以 `kind:"file"`、`name`、`size` 等字段描述，网页按条目编号操作。

```json
{
  "id": "it_1234567890",
  "kind": "url",
  "uri": "https://www.bilibili.com/video/BV1qW4y1a7fU/",
  "client_item_id": "demo-1",
  "start_pos": 12,
  "target_driver": "auto",
  "added_by": "local",
  "added_at": 1765635600
}
```

### 3.3 核心请求清单

表中 `?` 表示可选字段，构造 JSON 时请去掉问号。Windows 桌面端另见[本机书签与观影票根](#本机书签与观影票根)、[替代片源](#缺片时使用本机替代片源)、[片源校准](#片源校准)、[睡前定时](#睡前定时与本机播放)和[播放功能与兼容](#播放功能与兼容)。

#### A. 握手与订阅

桌面宿主在首次鉴权的 `hello` 和后续桥请求中均标记 `origin: "entry:desktop"`。浏览器转接会话不能靠第二次握手或改写来源取得桌面权限。下文 `window.*` 文件对话框由 Windows 宿主处理，桥和房间不接收这类请求。

| `type` | 范围 | `payload` 要点 | 行为说明 |
|---|---|---|---|
| `hello` | 本机 | `{"token":"<本机令牌>"}` | 直连管道时必填，扩展由转发器处理。返回 `mode`、`mpv_running`、`bridge_version` 和 `snapshot` 等字段。 |
| `ping` | 本机 | `{ "c": 1234.5 }` | 心跳探活，回 `{ "c": 1234.5, "s": <单调时钟> }`。 |
| `subscribe` | 本机 | `{ "topics": ["playback", "queue", "plugins", "toast"] }` | 按需订阅事件流（侧边栏全订阅，后台右键单次请求可不订阅）。 |

#### B. 播放与个人队列（单机独立可用，绝不因退房被清空，也不自动共享给房间）
| `type` | 范围 | `payload` 要点 | 行为说明 |
|---|---|---|---|
| `open` | 本机 | `input`，可选 `title`、`start_pos`、`add_to_queue`、`trust_once`、`trust_host` | 交给当前播放器打开，成功返回 `{status:"loaded",item_id,driver}`。扩展应等对应的成功响应后再暂停网页视频。`driver:"browser"` 不可用。 |
| `queue.library` | 仅限桌面 | `query` 最多 128 字，`kind`（all/file/url）、`status`（all/played/unplayed）、`sort`（manual/newest/oldest/title）、`trash`、`offset`、`limit`、`labels`、`group`、`tag` 均可选 | 只读取本机个人片单或回收站。返回 `rev, total, count, offset, has_more, items`。total 是匹配数，count 是原列表大小。筛选和排序在分页前完成。默认返回 id、kind、title、host、played、time、index，使用原始 ID 操作。分组和标签见[桌面多集与个人片单](#桌面多集与个人片单)。time 为添加或移出时的 Unix 秒数。个人文件只匹配桌面能看到的名称，不搜索目录、隐藏字段、请求参数或调用方令牌。 |
| `queue.list` | 本机 | `{ "offset?": 0, "limit?": 50 }` | 动态分页读取个人待播队列（单页条数上限 **50**，且后端须按实际 UTF-8 序列化字节数动态截断，确保整帧 ≤ **48 KB** 安全线、绝对不超过 64 KB）；返回 `{ "rev", "total", "offset", "limit", "has_more", "items": [...] }`，实际返回 `len(items)` 允许小于 `limit`，客户端以 `offset + len(items)` 继续翻页。 |
| `queue.add` | 本机 | `{ "items": [{ "input", "client_item_id?", "title?", "start_pos?", "driver?" }], "select?": false, "insert_next?": false }` | 静默加入个人待播队列（**不打断当前正在播放的视频，不启 `mpv`**）。**收发双端单批上限均为 50 条**，发送方须按实际 UTF-8 字节数动态分批（单帧 ≤ **48 KB**），后端收到超过 50 条必须拒绝返回 `BAD_REQUEST`。若某条校验失败，本批不写入并在 `error.index` 返回出错条目下标（0-based），**入口必须仅隔离该错误条目，继续迁移同批其余合法条目**。**去重规则统一按 `client_item_id` 幂等去重**（相同 `client_item_id` 跳过插入并返回原 `id`）；**不得仅按 `uri` 覆写合并**，同一视频的不同 `start_pos` 须保留为独立条目。返回 `{ "ids": [...], "deduped": [...], "total", "rev" }`。 |
| `queue.select` | 本机 | `{ "id": "it_001", "trust_once?": false, "trust_host?": "<确认的最终域名>" }` | 切换并加载个人队列中的指定项（若 `mpv` 未运行则按需拉起，同样遵循域名白名单与 `trust_host` 最终域名校验、异步等待 `file-loaded` 及返回 `status: "loaded"` 语义；未收到 `loaded` 视为失败）。 |
| `queue.remove` | 本机 | `{ "id": "it_001" }` | 从个人队列删除指定项（`standby` 与 `live` 态均可操作）。 |
| `queue.move` | 本机 | `{ "id": "it_001", "to": 0 }` | 调整个人队列顺序。 |
| `queue.next` / `queue.prev` | 本机 | `{}` | 切个人队列下一项 / 上一项。 |
| `queue.play_next` | 本机桌面 | `{id,current_id}` | 移到当前条目之后，未播放传 `current_id:null` 移到队首。 |
| `queue.tidy` | 本机桌面 | `{op:"preview"}` 等 | 整份个人片单的整理预览、移入回收站和批次撤销。 |
| `queue.clear` | 本机 | `{}` | 清空个人队列（`standby` 与 `live` 态均可操作）。 |
| `history.list` | 桌面 | `{ "limit?": 20 }` | 本机观看历史，最多 50 条，按最后观看时间排序。返回 `{ "enabled", "items": [{ "id", "title", "kind", "host?", "pos", "dur", "updated", "done" }] }`，不含目录和完整网址。本机文件标题同桌面个人片单。只存在本机数据目录的 `history.json`，不进房间。 |
| `history.resume` | 桌面 | `{ "id": "h_…", "trust_once?", "trust_host?" }` | 从记录位置往前 2 秒接着放（看完的从头放），语义同 `open`，不加进片单，域名确认规则也和 `open` 一样。 |
| `history.remove` / `history.clear` | 桌面 | `{ "id": "h_…" }` / `{}` | 删除一条 / 清空，返回同 `history.list`。删掉正在放的这部后，这次播放不再写回。 |

#### C. 白名单播控（严格禁止裸 mpv 命令）
| `type` | 范围 | `payload` 要点 | 行为说明 |
|---|---|---|---|
| `control.play` / `control.pause` | 本机 | `{}` | 继续 / 暂停播放。 |
| `control.auto_next` | Windows 桌面 | `{"op":"cancel","entry":7}` 或 `{"op":"now","entry":7}` | 留在末帧或立刻接播倒计时中的下一部。传当前播放编号，不能指定下一部。 |
| `control.audio_devices` | Windows 桌面 mpv | `{}` 或 `{"name":"auto"}` | 读取或切换本次播放进程的音频输出。只用返回列表中的 `name`。 |
| `control.subtitle_room` | Windows 桌面 mpv | `{"top":0.06,"bottom":0.13,"smooth":true}` | 顶栏和播控压住画面上下各多少（占画面高度的比例，0–0.6），字幕据此往里让开。收起时传 0 放回原位。只动当前影片，不写偏好，也不改字幕预设记下的位置。 |
| `control.toggle_pause` | 本机 | `{}` | 切换播放/暂停。 |
| `sleep.get` / `sleep.cancel` | Windows 桌面 | `{}` / `{ "rev": 2 }` | 读取或撤销本机定时，返回完整状态。撤销时版本可省略。 |
| `sleep.set` | Windows 桌面 | `{ "mode": "countdown", "seconds": 1800 }` 或 `{ "mode": "episode", "entry": 7 }` | 替换本机定时。支持版本校验，见下文睡前定时。 |
| `control.live_edge` | Windows 桌面 | `{ "entry": 7, "room_session": null, "room_item_id": null }` | 仅在本机重新打开刚确认的直播源。跟房时两项房间标识均必填。 |
| `control.seek` | 本机 | `{ "pos": 179.0, "mode?": "absolute\|relative" }` | 跳转进度（秒，下限钳制为 0）。 |
| `control.rate` | 本机 | `{ "rate": 1.25 }` | 设置倍速（范围 `0.25 ~ 4.0`）。 |
| `control.boost` | 桌面 | `{ "rate": 2 }` 或 `{ "rate": null }` | 长按临时变速。第一次按下时记住原倍速，`null` 恢复，没有在长按时也返回成功，可以重复发。返回 `{ "boost": true }` 或 `{ "boost": false }`。在房间里跟着房间看同一部片时，同步插件会先让本机转为自己看，不带动朋友；追赶进行中则暂停追赶，松开后继续。期间用 `control.rate` 手动选倍速会取消恢复。 |
| `control.volume` | 桌面 | `{ "value": 60 }` | 播放器音量 0–100，正值解除静音。 |
| `control.shield` | 桌面 mpv | `{ "entry": 1, "enabled": true }` | `player.capabilities.shield` 为真时可用。传当前 `playback.entry` 和布尔开关，返回 `{entry, shield}`。重复开关幂等，过期操作返回 `STALE_MEDIA`。 |
| `control.mute` | 桌面 | `{ "muted": true }` | 只接收布尔值。 |
| `control.brightness` | 桌面 | `{ "value": 0 }` | 画面亮度 −100 至 100，0 为原值。 |
| `control.qualities` | 桌面 | `{}` | 返回 `entry`、`bilibili` 和按分辨率短边、帧率、码率降序排列的 `tracks`。每条有数字 ID、选中状态以及可用的分辨率、帧率、码率和编码信息。 |
| `playback.preview` | Windows 桌面 | `{ "entry": 1, "pos": 7 }` | 只传当前 `playback.entry` 和整秒位置。异步返回 `{ "entry": 1, "pos": 7, "image": null }`，成功时 `image` 为 JPEG 数据网址，原图最多 42000 字节。只回复请求方，不作为事件广播。 |
| `comments.list` | 桌面 | `{ "entry": 1, "after": 0, "refresh": false }` | 仅用户点开当前 B 站或 AcFun 影片的评论时联网。使用 `playback.updated.comments.entry`，返回 `items`（最多 12 条，各有作者、正文和可选的 3 条以内公开回复）和原站 `url`。若有 `next`，以它作为下次的 `after` 读取更多，最多 120 条。首批结果在本片内复用 60 秒，可手动刷新。失败返回 `unavailable`，不清空已读内容。换片后旧回复作废。 |
| `control.quality` | 桌面 | `{ "entry": 1, "id": 2 }` | 切换当前片源的视频轨。换片后原选择失效。 |
| `control.sub_visibility` | 可用 | `{ "visible": true }` | 有弹幕时只切弹幕，可附 `overlay: true, entry` 防止延迟操作误关主字幕。 |
| `control.audio_tracks` | Windows 桌面 | `{}` | 返回 `{entry,tracks}`，每条含 `id,selected,language,codec`。 |
| `control.audio_track` | Windows 桌面 | `{"entry":7,"id":2}` | 按整数轨号切换本片音轨。返回同上，以 `selected` 为准。 |
| `control.subtitles` | 仅桌面 | `{}` | 返回 `{entry,visible,can_delay,delay,tracks,encoding,converted}`。支持双字幕时另有 `secondary_id`（整数或 `null`）和 `secondary_blocked`。每条在音轨的四个字段外另含 `secondary,external,can_recode,encoding,converted`，列表排除托管的弹幕轨。 |
| `control.secondary_subtitle` | 桌面 mpv | `{"entry":7,"id":3}` | 从现有字幕轨选副轨，关闭传 `id:null`。返回完整字幕状态。不可与主轨同号，不改变主字幕延迟。弹幕占用时，连关闭请求也会返回 `SUBTITLE_BUSY`，反向加载弹幕同样不会占掉第二字幕。 |
| `control.screenshot` | 桌面 mpv | `{}` | 原视频帧，排除字幕和界面。桥接层始终接收空对象，写入本机数据目录的 `screenshots/`，只返回 `{filename}`。复制选项由宿主处理。无画面、连续请求、写入失败分别返回 `NO_VIDEO`、`BUSY`、`SCREENSHOT_FAILED`。 |
| `control.audio_file` | 仅宿主 | `{entry,path}` | 将亲选的普通本机音轨挂到当前影片并选中，重复加载同一音轨复用原轨。网页用 `window.open_audio {}`，不直传路径。 |
| `control.subtitle` | 仅桌面 | `{"entry":7,"step":0.1}` | 除 `entry` 外每次只传一项，仅 `id` 可同时附带 `encoding` 重读字幕。整数 `id` 选主字幕并显示，布尔值 `visible` 设显隐，`delay` 设绝对延迟，`step` 微调，`reset:true` 归零。返回完整字幕状态。 |
| `control.subtitle_file` | 仅宿主 | `{entry,path,encoding?}` | 仅用于宿主提交用户选定的本地字幕。网页不能直接调用，网页用 `window.open_subtitle {entry}` 或直接拖放字幕。影片变更时拒绝过期请求。 |

音轨和字幕列表各至多 128 条，超限时保留选中音轨、主字幕及第二字幕。用本机 `playback.entry` 和返回的轨号，勿用数组下标。语言和编码可为空，不返回媒体内的自由文本标题、路径或媒体地址。换片、重连或收到 `STALE_MEDIA` 后丢弃旧选择与迟到的应答。切换只影响本机，详见[轨道记忆](#本机轨道记忆与字幕编码)。

桌面 mpv 的 `control.audio_tracks`、`control.subtitles` 和返回同类列表的切轨、挂载及调整命令，可为本机外挂轨道提供 `tracks[].local_title`，如 `EP02.日语.srt` 或 `讲评版.flac`。仅含原件文件名和扩展名，转码或自动发现的字幕也沿用原名。按纯文本显示，缺少字段时回退语言、编码或轨号。为确保长列表仍能传输，名称总预算为 32 KiB，优先保留当前选中轨的名称。

字段遵守[个人文件名](#个人文件名)设置。`desktop_filenames=no`、非桌面身份、外部播放器、内嵌轨、网络轨及不安全名称均不提供。弹幕轨不进入列表。名称仅用于本机轨道选择，不写入轨道记忆、诊断、日志、票根或房间消息，勿缓存到公共标题。

只有 `can_delay:true` 时显示字幕微调。正数延后，负数提前。`step` 的绝对值为 0.001–1 秒，按播放器当前值依次累加。`delay` 和调整结果限 ±30 秒，精度 1 毫秒。副轨弹幕时间不变。`NO_SUBTITLE` 要求先选主字幕，`SUBTITLE_BUSY` 表示轨道占用。仅能用主轨显示弹幕时，主轨已有延迟也会阻止挂载弹幕。遇到 `AUDIO_FAILED` 或 `SUBTITLE_FAILED` 重新读取轨道状态。

**原帧复制**　仅当 `player.capabilities.screenshot` 和 `window.state.screenshot_clipboard` 均为真时，网页可在用户点击后向宿主发送 `control.screenshot {clipboard:true}`。宿主读取本次临时截图并移除文件，将 PNG 和兼容位图写入系统剪贴板，成功返回 `{clipboard:true}`，复制失败报 `CLIPBOARD_FAILED`。加 `save:true` 会保留截图，若文件已保存，返回 `{filename,clipboard}`，其中 `clipboard:false` 表示仅保存成功。复制上限为 96 MiB、3600 万像素且单边不超过 16384 像素。宿主不读剪贴板，不接收任何文件名或路径。系统中其他应用可能读取已复制的图片。

**原生音轨和播放列表选择**　按 `player.capabilities` 的 `secondary_subtitle`、`audio_file`、`screenshot`、`playlist_import` 决定入口。缺失即隐藏。前 3 项只在 mpv 上使用，导入列表也支持外部播放器。下列两个文件框与已有的字幕文件框一样不设网页超时，取消返回 `{cancelled:true}`。

- `window.open_audio {}` 在本机选择一份 MKA、FLAC、AAC、AC3、Opus、WAV、MP3、OGG、M4A、DTS、EAC3 或 WMA。成功返回 `{audio:true}`，重查 `control.audio_tracks`。等待文件框时换片会收到 `STALE_MEDIA`，不要自动重试。
- `window.open_playlist {}` 选择一个本地 M3U 或 M3U8，宿主私下请求 `queue.import_playlist {path}`。返回 `{playlist:true,cancelled:false,added,duplicates,total,rev}`，按原有顺序去重后追加至个人片单，不自动播放。支持 UTF-8（含 BOM），M3U 还支持 GB18030。上限 512 KiB、200 条。只接受列表文件所在目录及其子目录内的普通视频。绝对路径也须在该树内。禁止回退上级、网络路径、设备名、目录联接、嵌套列表和网址。忽略注释与标题，不解析其中的链接。HLS 的 `#EXT-X-` 标记返回 `HLS_PLAYLIST`，非法条目返回 `INVALID_PLAYLIST`，超限返回 `PLAYLIST_TOO_LARGE`，整批不入队。
- 拖放使用 `window.drop` 携带单个原生文件，显式模式为 `audio` 或 `playlist`。无论落点，响应先判断 `audio`、`playlist`，再处理旧版模式回执。播放视频时单独拖入音频按外挂音轨处理，空闲时保留原有音频播放和个人入队。混拖整批拒绝。上述操作都不向房间发消息。

#### D. 插件管理与命名空间透传
| `type` | 范围 | `payload` 要点 | 行为说明 |
|---|---|---|---|
| `market.list` | 桌面 | `{"section":"appearance","category":"subtitle","settings":true}` | 音效用 `category:"audio"`。当前页返回各项的 `settings`，`slots.audio` 和 `slots.subtitle` 分别给出启用项 `{id,kind,name}`，未启用时省略。 |
| `market.activate` | 桌面 | `{id,version,sha256,revision,grants,package?}` | 仅在 `can_activate:true` 时使用，确认权限后一次安装并启用，或重新授权并启用同一已装版本。 |
| `plugin.list` | 本机 | `{}` | 返回已注册插件列表、启用状态、UI 状态快照。 |
| `plugin.toggle` | 本机 | `{ "plugin_id": "sync", "enabled": true }` | 热启用或停用指定插件（关闭后其状态与 OSD 图层自动清理，**绝不清空个人队列**）。 |
| `plugin.call` | 桌面 | `{ "plugin_id": "danmaku", "action": "settings", "args": { "size": 46, "area": 0.75, "opacity": 0.85, "duration": 9 } }` | 支持部分更新。本机保存，正在播放 B 站视频时重载弹幕。 |
| `plugin.call` | 本机 | `{"plugin_id":"sync","action":"room.back","args":{}}` | 显式回到房间当前播放。部分动作还需桌面会话和 `room_session`。 |

**启用插件**　从 `market.list`、`market.detail` 或 `market.inspect` 顶层检查 `can_activate`。以详情或检查结果的 `manifest.id`、`manifest.version`、`sha256` 和 `revision` 为准，展示 `manifest.permissions` 并经用户确认后将该数组作为 `grants`。离线导入还需传同一份原始 `package` 字符串。成功返回 `{revision,id,enabled:true,added}`，`added` 是布尔值。`STALE` 或 `CONFLICT` 时重新读取并确认，禁止自动重发。版本升级仍用 `market.update`。未提供此能力的版本沿用 `market.install` 等接口，详见[确认一次并启用](MARKET.md#确认一次并启用)。

音效（`audio.filter`）和字幕样式（`subtitle.style`）各可启用一款，由本机应用。字幕预设只调整普通文字主字幕，保留 ASS、SSA、图形字幕和弹幕样式。收到 `plugin.event` 的 `plugin_id:"market"`、`name:"changed"` 后重读相应列表。参数和权限见[插件市场](MARKET.md#桥请求)。

---

### 3.4 核心推送事件与队列动态分页结构（Bridge → Client）

快照和变更事件中的个人片单以及 `queue.list` 响应均采用动态分页，**每页最多 50 条**。分页安全预算为 48 KB，桥按 40 KB 的条目预算提前分页，为其他字段预留空间。普通消息整帧上限为 64 KB（65,536 字节）。宿主与本机桥之间的专用文件消息另有转义空间，房间帧上限不变。

```json
{
  "rev": 12,
  "total": 2,
  "offset": 0,
  "limit": 1,
  "has_more": true,
  "items": [{"id":"it_1234567890","kind":"url","title":"第一集"}]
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
| `plugin.event` | `{ "plugin_id": "sync", "name": "room_updated", "data": { ... } }` | 插件向侧边栏主动推送自身状态（如房间成员、聊天记录、弹幕数）。 |
| `ui.toast` | `{ "level": "info\|warn\|error", "text": "中文提示", "action?": { ... } }` | 统一替代原 `self.sys` 面板气泡提示（如解析失败提示切回网页、管理员模式提示、陌生域名确认提示）。 |

悬停预览不接受文件路径、网址或额外解码参数。后端核对当前视频和轨道，从已确认的本机文件、可跳转的 HTTP(S) 直链或已解析的部分视频轨单独读取，不调用主播放器的跳转命令。拒绝不支持的媒体时仅显示时间。桌面端须在换片、换轨、离开和锁定后丢弃迟到的回复。预览不写入历史、片单或房间消息。

播放事件中的 `buffered_until` 与快照的 `playback.buffered_until` 均表示本机 mpv 报告的覆盖当前位置的连续缓存区间终点，单位为秒。仅在该值大于当前位置时绘制本机缓冲条。缺少可靠的区间、无时长、换片、跳转或切换画质时为 `null`，旧版可缺省。此值不保证无卡顿，不随房间状态同步。

---

## 4. 播放端点

`yqk/player_adapter.py` 根据当前引擎提供 `MpvAdapter` 或 `ExternalAdapter`。前者使用 mpv JSON IPC，后者通过 `remote_players.py` 与 VLC、MPC-HC 或 MPC-BE 通信。播放器选择由宿主管理，网页提交操作和已显示的条目编号，不提交命令行、可执行文件路径或控制端口。

- 先读 `hello` 的 `snapshot.player.capabilities`，按能力显示入口。低版本缺字段时不要假定外部播放器支持所有 mpv 功能。详见[播放器选择](#桌面播放器选择和能力)。
- 播放请求用响应的 `id` 关联，收到对应播放器确认后才认为加载成功。换片、切轨或重连时废弃旧 `entry`、预览图和未完成的选择。
- 房间操作交给同步插件，本机校正以播放器事件确认结果。避免把收到的状态变更当成用户主动操作再发回服务器。

## 5. 内置插件

`yqk/plugin.py` 的 `BUILTIN` 是受信任的随包代码清单。注册类继承 `BridgePlugin`。市场插件只提供经过白名单校验的数据，不能注册 Python 类或执行桥接命令。

| 接口 | 职责 |
| --- | --- |
| `on_enable(ctx)`、`on_disable()` | 在启停时申请和释放资源。 |
| `on_event(event_type,data)` | 接收桥内部事件，例如 `media.loaded`、`mpv.event` 和 `tick.1s`。内部事件可能含本机路径，不能原样转发。 |
| `on_intercept_command(cmd_type,payload,origin)` | 在处理播控命令前判断是否由插件接管。 |
| `on_call(action,args)` | 分发 `plugin.call`，验证动作及其参数。 |
| `get_ui_state()`、`owns_playback()` | 返回界面状态和播放接管状态。 |

`PluginContext` 提供 `get_playback_state()`、`get_personal_queue()`、`get_config(key)`、`request_control(action,payload)`、`emit_plugin_event(name,data)` 以及通知与字幕图层操作。异步回调通过 `post` 回到桥的事件队列。插件不应在队列里等待文件下载或用户输入。

## 6. 内置插件标识

| `plugin_id` | 用途 |
| --- | --- |
| `sync` | 房间同步。`room.*` 动作走 `plugin.call`，状态从 `room_updated` 或 `room.state` 获取。 |
| `danmaku` | B 站弹幕加载、样式和设置。主字幕微调不改变副轨弹幕时间。 |
| `hall` | 桌面放映厅。联机互动还需房间支持，详见[放映厅互动](#放映厅互动)。 |
| `panel` | 旧版伴侣面板。与浏览器扩展侧边栏分别配置。 |

## 7. 兼容约定

- 先订阅再处理增量。重连时重新取得快照，不沿用上个连接的事件序号、房间会话或短时凭据。
- `queue.add` 的 `client_item_id` 用于防止重试重复入队。相同链接在不同起播点可以是两条记录。
- 网址最长 2,000 个字符，超限时明确提示，不截断参数。普通消息和本机文件传输分别遵守第 2 节限制。

## 8. 本机数据恢复

`queue.list`、`queue.library` 和 `history.list` 返回结果可以带一个 `warning` 字符串，供个人面板展示。消息不含路径。暂时无法读取或遇到未来格式时，播放器保留原文件，写操作返回 `STORAGE_ERROR`。格式仍为 v1，也接受没有版本号的早期数据。

有损坏记录时，读取尽量显示有效条目。下一次需要改写前，在同一数据目录保存 `queue.broken-*.json` 或 `history.broken-*.json` 原件，备份失败就中止写入。主动清空历史不新建历史备份。已有备份可能包含个人文件名、路径和网址，仅供本机恢复，不要上传。确认恢复或不再需要后可自行删除备份。

### 长列表翻页与一致性

个人片单 `queue.list` 与房间 `room.playlist` 的本机分页可附 `waiting_sample`（前三个未播条目 ID），用于排除当前项后判断是否至少还有两部待看。整表加载时页面本地抽取；分页时可传 `roll:{current,previous}`（当前及上次抽中项的字符串 ID，无则 null，房间请求仍带 `room_session`）。从完整片单中排除已播、当前和上次抽中项，返回普通单条展示页及 `roll:{count,next}`（候选总数和是否已在下一位）。抽取不联网、不改变顺序。播放和重排另走标准受控命令。

个人片单的 `queue.list` 和房间插件的 `room.playlist`、`room.trash_list` 都返回 `items`、`total`、`offset`、`has_more` 和 `rev`。个人回收站 `queue.trash.list` 传入 `paged: true` 可取相同字段，省略则保持旧版的 `items`、`total`。写入回收站的操作也支持该选项。页长受条数和字节数约束，下一次请求的 `offset` 等于已收到的实际条目数。不要将第一页长度作为总数或直接累加 50。

只合并同一份订阅中版本号、总数相同且起始下标连续的页面。若版本不同，从零重读。收到新的首页、退房或重新连接后，丢弃之前尚未返回的后续页。房间版本号只在本机同步插件生命周期内用于比较，同一房间的两位观众不能据此比较谁的数据更新。

## 桌面片单视图

本地连接的首次 `hello` 可在 `payload` 中传入 `"queue_view": "display"`。选择对整条连接有效，后续的 `hello.snapshot.queue`、`queue.list`、`queue.trash.*`、`queue.updated` 和 `state.snapshot.queue` 只发送展示字段。网页条目给出 `host` 和 `title`，省略 `uri` 和 `client_item_id`。桌面端点播、恢复、主动分享均通过条目 ID 请求，原始网址和查询参数留存于本机数据。未指定时保留浏览器扩展需要的既有本地协议。该视图用于减少本机页面能看到的信息，不改变房间内主动分享完整网址的规则。

### 个人文件名

首次握手身份为 `entry:desktop` 的桌面宿主连接默认启用 `desktop_filenames=yes`。旧配置缺少此项时同样启用。片单、搜索、回收站和观看历史的 `title` 显示文件名（含扩展名），不带目录。播放快照和推送仅在有本机显示名时附带 `playback.local_title`。收到新播放状态时应清空旧值，显示使用 `local_title || title`。替代片源不提供本机显示名。

`filename_privacy=hash` 继续控制共享代号。房间按 ID 分享，个人片单的 `name` 仍是代号。散场小票用 `playback.title`，不得用 `local_title`。浏览器、插件、公开片单和战报均不使用本机显示名。单独传入 `queue_view=display` 无法获得桌面身份。要连本机也隐藏，请同时设置 `desktop_filenames=no` 和 `filename_privacy=hash`。

## 双窗口的分享确认

桌面端收到的房间状态带本机 `room_session`。每次收到新的房间快照会换一个值。它只关联本机这次入房，不是凭据，不在房间协议、拖放数据或分享地址中传递。桌面端的入队、聊天、分享、移除、调整顺序和回收站操作带上用户操作时看见的值。不同房间的条目编号可能相同。连接变化时返回 `STALE_ROOM`，清理旧房间的撤销提示，等用户重新确认。

- 片单行使用 `room.share {item_id, room_session, play_now}`。兼容旧字段 `id`。不接受空字符串、空值和冲突的两个 ID。
- 分享当前影片使用 `room.share {entry, room_session, play_now}`。在开启确认框时记住播放快照的 `entry`。建房勾选也先绑定当时显示的影片，连接成功再带新房间标识提交。加载、换片、结束时无法通过核对，返回 `STALE_MEDIA`，保留已创建的房间。桌面端不接受缺少目标的请求。
- 原始链接、解析后的播放地址、本地路径保留在本机桥。明确分享链接时按原有规则发出网址，可能包含访问参数，分享前请检查。文件只发送匹配信息，遵循文件名隐私设置。旧 `share_opened_files` 选项仅在独立 mpv 环境生效。

## 播控目标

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

- `bookmark.add` 可加 `end_pos`，片段满足 `0 ≤ pos < end_pos ≤ 片长`，跨度至少 0.1 秒，舍入至毫秒后也须合法。本机存为可选整数 `end_ms`。陪看票只记录起点，Markdown 票根保留区间。
- `bookmark.jump` 可加布尔值 `loop:true`，只适用于片段。允许个人 A-B 循环时返回 `{entry,pos,end_pos,loop:true}`。跟房或播放器不支持循环时只跳起点，返回 `{entry,pos,loop:false}`，不会为朋友设置循环。
- 单条为 `{id,pos,note,highlight,end_pos?}`。`pos` 为本机秒数，须非负，取整到毫秒前后均须小于片长。`note` 默认空字符串，限单行、80 字符且 UTF-8 不超过 240 字节，界面按纯文本显示。`highlight` 为布尔值，默认 `false`。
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

### 按集续配（可选）

第一次仍须在缺片时通过原生窗口手选替代文件。仅在本次连接内，将当前房间片源与亲选文件的剧集编号关联。例如远端第 13 集对应本机第 1 集，切到同剧第 14 集仍缺片时，可建议本机第 2 集。只读亲选目录这一层（最多 4096 项，4 秒后放弃过慢的查询），遇到多解、链接、硬链接、替换过的文件或无法确定系列时不自动选片。**收到建议不会开始播放。**

1. 以 `room.state.episode_available === true` 为入口。通过 `plugin.call` 调 `sync` 的 `room.episode_candidate`，只传当前 `{room_session, room_item_id}`（两项均为字符串）。响应为 `{pending, candidate}`。无结果时 `candidate:null`，有结果时为 `{token, episode, local_title?}`。数字 `episode` 为本机目标集数，`local_title` 只在允许本机显示文件名时提供纯文件名。
2. 用户确认后调用 `room.match_episode`，原样携带上述两项与 `token`。令牌单次有效、约 5 分钟过期，不接受网页提供路径。按替代片源流程等待状态确认。换片、退出、断线、手选替换或 `STALE_MEDIA` / `STALE_ROOM` 时丢弃旧候选，不自动重试。
3. 协商 `episode_match` 后，分享可识别的本机剧集会向房间额外提供本次连接随机生成的系列分组和集数（`series_id`、`episode`）。同一目录同系列共用分组，服务器按发布者重新编号。这会让同房者知道剧集关联和集数，即使隐藏了文件名。不会传输目录、亲选文件名或续配令牌。旧端缺少分组时仅凭同一分享者明确可辨的公开剧名和集数续配，不猜测摘要或片单顺序。

### 成员状态与心跳共鸣（可选）

桌面桥和房间服务通过握手分别协商 `presence`、`pulse`、`episode_match`。旧服务不发送标志时不发新信令。成员不支持状态报告时保留原 `status`、`ready`、`lag` 显示。三项能力均不改变房间的公共时钟和控制权。

- `room.state.members[]` 可能提供 `activity`。加载为 `loading`，缺片为 `missing`，缓冲为 `buffering`，房间正在放而成员单独暂停为 `paused`，普通跟随为 `ready`（与手动准备按钮无关）。同一部点播片自己回看时为 `rewinding`，附 `lag_s`，整数秒，房间位置减本人位置，正值为落后，范围 ±86400。仅上报粗略差值，个人另看片源不公布片名或位置。状态缺失即清除上次附加值。
- `room.state.pulse === true` 时可用 `plugin.call` 请求 `{"plugin_id":"sync","action":"room.pulse","args":{"room_session":"当前会话","kind":"tap","strength":1}}`。只允许 `tap` / `hold` 及可选整数 1、2、3（默认 1）。拒绝额外键、文本和自报昵称。缺片、回看、等待及追赶时返回 `NOT_FOLLOWING`，旧服返回 `UNSUPPORTED`。响应 `{sent:true}` 仅表示本机已提交，节流则 `{sent:false}`。
- 订阅 `plugin.event`，只处理 `plugin_id:"sync", name:"room.pulse"` 且 `data.room_session` 与当前连接一致的事件。`data` 含 `by, kind, strength, resonance`，点播时附公共 `pos`。同一房间播放修订内两位不同成员相隔不足 2.5 秒触发时，第二次事件带 `resonance:true, peers:[昵称一,昵称二], streak`，配对后重新计数下一对。没有颜色字段时按成员配色。实时事件不重放，不要用它驱动播放。
- 线上的心跳只携带 `t:"pulse", item, kind, strength?`，单帧不超过 256 字节，每人间隔至少 300 毫秒，每房每秒补充 24 次、突发容量 50。服务端可静默丢弃过期、过限或队列拥堵的心跳。

### 共享激光笔、现场配音与等缓冲

桌面端通过 `plugin.call` 调用 `sync`。按 `room.state` 的可选字段逐项显示入口。旧服务器无此能力时，`laser`、`dub` 为假或缺省，`auto_wait` 为空或缺省。不要把失败的配音改发为聊天。

三个命令都必须带当前 `room_session` 与 `room_item_id`（片目 ID 字符串，空房设置开关时为 `null`）。成功返回 `{sent:true}` 仅表示本机提交，`{sent:false}` 表示本机已节流或无需重复收笔。换片或跨房的命令会被拒绝。

| action | 能力 | 其余参数与行为 |
| --- | --- | --- |
| `room.laser` | `laser === true` | `{op:"move",pts:[[x,y],...]}`，1–12 个有限数坐标对，每维在 0–1 内。松手发 `{op:"end"}`。每人每秒补充 20 包，突发 6 包，每房 72 包、突发 32 包。每段已接受的笔迹可额外收笔一次。 |
| `room.dub` | `dub === true` | `{text:"海鸥送来的船票"}`，1–40 个 Unicode 码点，单行纯文本。与散场短评共用链接、标记及私密信息过滤，额外拒绝长数字串等。每人间隔至少 3 秒，每房每秒补充 2 包、突发 3 包。 |
| `room.auto_wait` | `auto_wait` 为对象 | 仅房主。点播时用 `{op:"set",enabled:true}` 开启，传 `false` 关闭。等待中 `{op:"resume"}` 立即继续，保留开关。以服务端回传的 `{enabled,waiting:[昵称,…],remaining_ms}` 与公共时钟为准，页面不自行计时发播放命令。 |

激光和配音只用于跟看同一部影片。订阅 `plugin.event` 的 `plugin_id:"sync"` 及同名事件。`data` 含 `room_session, room_item_id, by` 及上表的动作参数，包含发送者回显。放弃非当前场次、影片、播放修订和滞留事件。激光按本机 `playback.updated.video_rect`（逗号分隔的相对左、上、宽、高，裁切时边距可为负）投影到视频内容区，黑边不发送。约 2 秒淡出，收笔即清。配音仅在透明层用 `textContent` 显示约 3 秒，新句替换旧句，本机显示偏好不发给房间。两者都不落入聊天与回放，不调用播放器指令。

房间端在握手双方都支持 `interactions` 时转发新消息，检查 `item` 和 `rev`。线上单帧上限为激光 1024、配音 512、等待指令 256 字节。旧端继续接收常规播放时钟。自动等待默认关闭，只统计当前点播跟看者的连续缓冲报告，跳过缺片、加载、独自回看及 `/noslow`。约 2.5 秒后统一暂停，最后一位恢复后稳定 0.5 秒再继续。单次最长 15 秒，冷却 12 秒，持续未恢复的同一人不会反复触发。手动播控和换片优先，手动暂停不会被自动恢复。

### 本机观影票夹（仅桌面）

`hello.snapshot.player.capabilities.diary === true` 时可用。以下是直接桥命令。订阅 `history` 主题的 `diary.updated {revision}` 后重读列表。本机索引 `data/diary.json` 默认开启，最多 500 张，索引上限 2 MiB。可选剧照单独保存在 `data/diary-posters/`，最多 500 × 32 KiB。两者均随个人资料备份迁移。勿将自动记录视作云同步或聊天记录。

- `diary.list {month?, query?, limit?, offset?}` 接受 `YYYY-MM`、片名或同行昵称关键词（至多 60 字）、1–100 条（默认 60）、偏移 0–500。没有月份和关键词时显示最近有记录的月份。响应含 `enabled, month, months:[{month,nights}], stats, items, has_more`。统计 `sessions, hours, resonance_count, films, seconds, resonance, nights` 基于完整筛选结果。单页另有字节上限，下一页用实际返回条数递增偏移。
- 摘要含 `id, date, ended_at, title, kind, duration_s, room, peers, marks, poster`。新票的 `date` 按散场地本地时间减 5 小时取日期，00:00–04:59 归前一晚，月历、月度及年度统计沿用该日期。旧票保留原日期。`ended_at` 为实际散场时间戳（秒），跨夜时票面标注次日。个人票的 `room`、`peers` 为空。`marks` 为 `said, relay, stops, resonance, high` 计数。`diary.get {id}` 另含 `film_s, afterglow:[{by,mood,text}], relay:[{by,title}], metro:{rode,missed}, moments:[{pos,kind,peers?}]`。仅保存已揭晓的短评。同频与高能合计最多 60 个，优先保留同频。`resonance` 为记票时已加打板偏移的本机秒数，`high` 为本机高能书签秒数，不收集备注。
- `diary.poster {id}` 只读取本机已有的对应票图，返回 `{id,image}`。`image` 为去除 APP、EXIF、注释后不超过 32 KiB 的 JPEG 的 data URL，缺图或校验失败为空字符串。归档后异步取图，`poster:true` 表示已写入。接到 `diary.updated` 时可刷新已打开的票。没有图片时请保留文字海报。取图限符合条件的本机视频帧（允许显示本机文件名）与受信任的 B 站、YouTube 公开封面，不透传网址或播放凭据，跳过直播、私有片库和替代片源。
- `player.capabilities.diary_revisit` 为真时，先发 `diary.revisit {id,kind,pos}`，参数取自本票的高能或同频记录。只在个人片单和已启用的观看历史中查找同一媒体。匹配返回 `{available:true,source:"queue"|"history",pos}`。用户确认后用原参数加 `confirm:true` 再次匹配，成功返回与 `history.resume` 一致的加载结果，仅本机播放。直播、私有片库、替代片源、旧票无标识、文件被替换或已无法匹配时返回 `{available:false}`。参数中不能指定文件、网址或未收录的时间点。索引内的匹配摘要不随命令、房间或纪念文本返回。
- `diary.export {id}` 返回 `{markdown}`，隐藏本机及私有片库标题，移除署名并遮盖已知昵称和房间名。短评可能包含个人描述，分享前仍需预览。票夹本身可含昵称、房间名和本机纯文件名，不向房间发送。仅允许安全的公开标题，隐藏路径、链接与替代文件名。
- `diary.delete {id}` 返回 `{id,deleted:true}`。记录不存在时为 `NOT_FOUND`。撕票或达到保留上限时一并回收对应剧照，迟到的图片回调不能重建已删除的票。`diary.prefs {enabled}` 只接受布尔值，关闭时丢弃未归档记录，保留既有票根。
- 切换或关闭时检查有效播放时长。片长至少 5 分钟时，看满 180 秒或片长的 20% 即收票。短于 5 分钟须同时满足 30 秒和片长的 25%。未知片长及直播按 180 秒计。自然播完的有效点播、同频或已揭晓的短评可直接收票。接龙与专线路径随符合条件的票保存，单独同步历史路径不会收票。按实际推进的播放时间计时，暂停、缓冲、拖动跳跃和时钟冻结不累计。上一部的短评可在下一部播放时回填，离房清空关联。

### 本机月度与年度回顾

仅限 `entry:desktop`。按 `hello.snapshot.player.capabilities.diary_recap` 显示入口。调用 `diary.recap {period?,value?}`，默认 `period:"month"` 和本机当前月份。月份填 `YYYY-MM`，年份用 `{period:"year",value:"2026"}`，省略年份时取今年。格式或参数有误返回 `BAD_REQUEST`。

- 返回 `{enabled,period,value,stats,labels,top,markdown}`，按票夹留存的本地日期统计，无分页。关闭自动记录后仍可回顾既有票根。无记录时计数为 0、`labels:[]`、`top:null`。
- `stats` 沿用票夹列表的统计，`sessions/seconds/hours` 含独自观看，`shared_sessions/shared_seconds/shared_hours` 只计有同行昵称的票。时长为这些票记录的有效播放时长，不推算每个人在场的秒数。
- `labels` 取最常见的散场时段，按当前时区的结束时间分为早场（6–12 点）、午后场（12–18 点）、晚场（18–22 点）和夜猫子（其余时间）。半数以上场次的票面日期为周六或周日时追加周末档。
- `top` 为 `{id,title,resonance_count}`，同类同名片目的同频次数合计，匿名占位标题逐票计。并列取最近一次，`id` 可查这张票。没有同频时返回 null。只把 `markdown` 用于预览和复制，里面不带 ID、署名、短评、房名或本机和片库文件名，公开片名含已知昵称等也会隐藏。不要分享整个响应。

### 老朋友的下一集

按 `player.capabilities.diary_reunion` 启用。仅本机计算，不新增存档。桌面订阅 `history` 时，进房或有成员加入后，若等候室还没有当前影片且有匹配，收到一次 `diary.reunion` 事件。多人同时进房合并处理。显式查询用同名命令 `diary.reunion {room_session?}`，不接受昵称、目录、链接或片名参数。

- 响应和事件均为 `{room_session,candidate}`。无结果时查询返回 `candidate:null`，不发事件。过期的会话参数返回 `STALE_ROOM`。断线、成员离开、开始播放或票夹更新后丢弃旧提示。两窗只在一处展示，主动查询与事件按会话去重。
- `candidate` 含 `by,date,title,next_title,episode,source,id`。例如可用纯文本提示「上次和小雨看到《星旅 第5集》，接着看第 6 集吗？」。昵称仅作本机线索，无法证明对方身份。只推荐，不自动加片、切片或公开任何本机信息。用户点选时先重新核对会话和候选，按来源 `queue` 或 `history` 定位本机条目，后续播放或分享仍须走原有信任、确认和房间权限流程。
- 只查当前同行者各自最后一张共同票和已有个人片单、启用的最近记录。优先最近有明确下一集的票，同一目标有未看完记录时优先历史进度。要求剧名、季别与相邻集数可以明确对应。裸集号、合集、不同版本冲突、已看完、失效文件和私有片库占位均不提示。只核对候选本机文件或规范的 B 站、YouTube 公开点播页，不枚举目录、不请求网络。
- 关闭票夹停用提示，关闭桌面本机文件名时不匹配本机文件。旧客户端可忽略上述能力。损坏的存档不会因查询而重写。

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

## 片尾连播与音频输出

桌面订阅 `playback`、个人点播自然结束、偏好为 `end:"next"` 且片单中紧接着有下一部时，`playback.updated` 和快照中的 `playback` 会在 `ended:true` 期间短暂包含以下字段。

```json
{"ending_next":{"id":"q-example","title":"第二集","remaining_ms":3875,"total_ms":4000}}
```

- 两个窗口共用后端的 4 秒倒计时。用 `remaining_ms` 校准进度，字段消失就收起，不由页面发到点切片命令。`id` 为下一条个人片单 ID，标题遵守本机文件名设置。命令带的 `entry` 取自当前 `playback.entry`。
- `cancel` 成功返回 `{"cancelled":true}`，停在末帧，保留后续影片的连播偏好。`now` 与正常选播返回相同结果，仍校验片源和域名信任。倒计时已失效或当前影片已换返回 `STALE_MEDIA`，不要自动重试。禁传目标、路径和房间字段。
- 播放、暂停、重播、拖动、停止、换片、进房、改为不连播或下一项被移除、替换时取消。跟房、睡前定时、活动中的个人路线和直播不启动该倒计时。没有桌面订阅者时沿用原有片尾策略。房间和同目录下一集建议各自独立。

`player.capabilities.audio_devices` 为真时可用 `control.audio_devices`。查询和切换成功都返回同样结构。

```json
{"devices":[{"name":"auto","label":"跟随系统","current":true}],"current":"auto"}
```

- `label` 仅作文本展示，`name` 为 `auto` 或会话内不透明标识，不要持久化。仅列出 mpv 当前支持的跟随系统与 WASAPI 输出，当前值不在列表时顶层 `current` 为 `null`。没有系统默认设备写操作。设备拔出或标识过期返回 `AUDIO_DEVICE_GONE`，请重新查询。参数错误返回 `BAD_REQUEST`，外部播放器返回 `PLAYER_UNSUPPORTED`，播放器未确认返回 `PLAYER_UNAVAILABLE`，非桌面调用返回 `FORBIDDEN`。
- `playback.audio_stalled:true` 表示点播有活动音轨且正常播放条件下，播放位置连续约 3 秒没动，音频时钟也未推进。仅提示可能的输出故障，不自动切设备。暂停、缓冲、跳转、换片、片尾和恢复后清除。未提供该字段时按 `false` 处理。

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

## 短链接与播放确认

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
| `subtitles` | 支持 | VLC、MPC-HC 和 MPC-BE 可读、选、隐藏及恢复内置轨 |
| `sub_delay` | 支持 | 仅 VLC，须同时检查当前列表的 `can_delay` |
| `audio_filter`、`video_color`、`subtitle_style`、`danmaku`、`sleep_fade` | 支持 | 一起看不接管这些设置 |

外部播放器复用 `control.subtitles {}` 与 `control.subtitle {entry,id}` 或 `{entry,visible}`。ID 为本次列表中的正整数，切换影片后重新查询。VLC 可使用现有的 `step`、`delay` 或 `reset`。显示以回读结果为准，轨道标签仅取识别出的语言，不转发原生标题或路径。外播不开放第二轨、添加字幕文件或转码。

外部伴侣只加载用户选定的本机普通媒体文件。时间点书签、个人回看、片源校准和睡前暂停沿用既有请求。倒计时返回 `fade_seconds: 0`。外部引擎不执行 mpv 滤镜或载入弹幕，保留已安装的预设，回到 mpv 后重新应用。在线播放、预览及专属控制请求可返回 `PLAYER_UNSUPPORTED`。播放器独立换片时取消原片关联，不把外部程序的新片名或路径发给房间。应从一起看片单切片。

[VLC 控制接口](https://raw.githubusercontent.com/videolan/vlc/3.0.x/share/lua/intf/modules/httprequests.lua)使用随机回环端口和每次启动生成的口令，发送请求前核对监听进程。口令通过 VLC 启动参数传递，不写入应用日志。[MPC-HC](https://github.com/clsid2/mpc-hc/blob/2.8.7/src/mpc-hc/MpcApi.h) 和 [MPC-BE](https://raw.githubusercontent.com/Aleksoid1978/MPC-BE/1.9.3/src/apps/mplayerc/mpcapi.h) 使用各自的 `/slave` 窗口消息，按进程核对所属窗口，不必启用 Web 服务器。MPC 会话复制所选程序和限定的运行库至临时目录，使用单独的 INI。不要假定能沿用个人滤镜、热键或进度。VLC 使用独立配置和视频窗口，MPC 的状态只能反映一起看最近发出的倍速指令。外部播放器的读数精度受版本和封装影响，不保证逐帧同步。另见 [PotPlayer 调研](https://github.com/shui-suan/yiqikan/blob/v0.22.0/docs/POTPLAYER.md)。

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

两个保存请求均返回 `{saved, cancelled}`，成功附 `count`。文件选择、读取和原子写入由[桌面宿主](https://github.com/shui-suan/yiqikan/blob/v0.22.0/desktop/host/README.md)完成。网页不能提交文件路径、导入原文或直接调用宿主内部的 `replay.import` / `replay.export`。

书签页直接发送 `{entry, mode:"create", include_bookmarks:true}`，仅本次明确勾选时附 `include_notes:true`。桥接按当前影片读本机存档，普通书签转成 `note`，高能转成 `highlight`。同一毫秒的书签合并，高能优先，不合并手写事件。保存成功时可另返 `merged`（合并数）、`skipped`（越界数）、`hidden_notes`（隐藏的备注数）与 `damaged:true`（有损坏记录），缺省按零或假处理。摘要不会写入 v1 文件。

订阅 `playback`。仅桌面收到 `replay.updated` 状态和 `replay.cue` 事件，丢弃旧影片或旧版本的消息。

- 状态为 `{entry, rev, loaded}`，载入后另含 `offset`、原事件数 `count`、已记录反应数 `reactions` 和当前可见题目 `quizzes`。可选 `markers` 是去重、递增的票面秒数（最多 200 项）。延迟留言按解锁时刻，猜题只标发题时刻，列表不含文字或答案。刻度以票面时刻加 `offset` 定位，超出影片范围的点不显示。题目含 `{kind: "quiz", id, at, text, options, reveal_at, choice}`，未作答时 `choice` 为 null。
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

便携包根目录的 `安利票根工坊.html` 对应 [tools/replay_studio.html](https://github.com/shui-suan/yiqikan/blob/v0.22.0/tools/replay_studio.html)。可双击打开，选本地视频预览或只用时间轴编排。导出的是上述 v1 明文文件，视频、文件名和播放路径不会附在票根里。工具不依赖本机桥，浏览器可预览的格式取决于浏览器解码能力。参见[制作与回执对照](https://github.com/shui-suan/yiqikan/blob/v0.22.0/docs/REPLAY_STUDIO.md)。

先打开原票，再单独选择回执可对照已解锁的反应。比较模式不将回执追加到原稿。猜题回执沿用 `note` 文字，文件没有可验证的答题人身份。作答对照供朋友交流，不能作为可信成绩。作者编辑页和文件本身能直接看到答案，只有播放预演及播放器按时间揭晓。

## 桌面多集与个人片单

### 新入队的公开链接补片名

桌面端把没有标题的标准 B 站 BV、av 播放页（含分 P）、番剧单集 ep 和整季 ss、YouTube watch 和 Shorts、Twitch 公开频道和回放页 加入个人或房间片单后，先返回入队结果。仅提交者在本机信任规则允许时，后台向对应站点的固定 HTTPS 接口查询公开视频标识，不携带 Cookie、登录信息、本机路径或私有参数。接收别人片单、恢复旧片单、短链或尚未确认的地址不会触发扫描。Twitch 仍需要用户明确信任。请求串行、限速并短时缓存。失败保留站点名，已有片名优先。

个人端通过 `queue.updated` 通知。房间沿用 `pl_title` 消息，服务端确认后广播，桌面收到 `playlist_updated`。两个事件仍含首页快照，可能额外带有 `title_update: {id, title}`。个人 ID 为字符串，房间 ID 为正整数，标题以纯文本展示。仅当版本连续、总数与已加载首页顺序一致时才增量更新后页，否则以新快照为准。片名变化不切片、不改投票，也不应关闭已打开的分享确认框。

房间放映路线在 `choosing` 或 `watching` 时，片尾保留当前影片，等路线选择或开盒。普通房间和路线取消、结束后沿用原连播偏好。独立房间服也须更新才能获得此修复。

按 `player.capabilities` 的 `queue_labels`、`public_lists`、`series` 分别显示分组、公开片单和在线分集入口。缺少能力时隐藏对应入口。前两项也支持外部播放器，在线分集仅限 mpv（`PLAYER_UNSUPPORTED`）。桥要求本机桌面连接，其他入口返回 `FORBIDDEN`。

### 分组和标签

- `queue.labels {ids, rev?, group?, tags?}` 选择 1 至 50 个互异的个人片单 ID，按提交顺序返回 `{rev, items:[{id, group, tags}]}`。省略分组和标签时只读。提供任一字段时整批替换该字段，保留另一个字段。指定的 `rev` 过期或有条目已移出时返回 `STALE_QUEUE`，请刷新后重新选择。
- `group` 最多 32 字，空串清除分组。`tags` 最多 8 个，每个 1 至 16 字，空数组清除标签。使用单行纯文本，不含路径分隔符或尖括号。标签按 Unicode NFKC 和大小写折叠去重，保留首个写法。
- `queue.library` 加 `labels:true` 才会在每项返回 `group, tags` 并让 `query` 搜索它们。可独立传 `group` 和单个 `tag` 按上述规则精确匹配，空组名筛未分组。先筛选再分页，回收站同样适用。恢复条目保留分组和标签。
- `labels:true` 同时返回 `groups` 字符串数组，列出当前范围（片单或回收站）的非空分组名，按 NFKC 和大小写折叠去重。摘要不受行筛选、排序或分页影响，通常首屏即可读全。分组名编码后超过 20 KiB 时，将响应的 `groups_next` 作为下一次请求的 `groups_page`（从 0 起的整数）。缺少 `groups_next` 表示读完。续页保留原来的 `trash` 和 `labels:true`，`rev` 变化就重读首屏。旧桥缺少 `groups` 时，桌面端只收集已读页的分组。
- 分组和标签只存本机。`queue.list`、`queue.trash.list`、`queue.updated`、房间消息和导出文件均不带这两个字段。收到变更事件后按需重查。

### 公开片单文件

| 桌面宿主请求 | 结果 |
| --- | --- |
| `window.save_list {ids?}` | 指定 1 至 200 个互异的个人片单 ID，按给定顺序导出。省略 `ids` 则按片单顺序取全部。保存返回 `{saved:true, cancelled:false, count, skipped}`，取消返回 `{saved:false, cancelled:true}`。 |
| `window.open_list {}` | 一次返回整份预览 `{cancelled:false, token, count, items:[{index, url, title}]}`，取消返回 `{cancelled:true}`。读取文件不联网、不入队、不播放。 |

两个窗口共用一个[系统文件框](https://github.com/shui-suan/yiqikan/blob/v0.22.0/desktop/host/README.md)，等待用户操作时不设固定超时，不自动重试。网页不能传路径、文件原文或直接调用内部的 `queue.public.import`、`queue.public.export`。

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

桌面 mpv 会在本机影片所在目录和其下的 `Subs/`、`Subtitles/` 各检查一层，匹配同名及带语种后缀的文本字幕，如 `EP02.mkv` 与 `Subs/EP02.zh-Hans.srt`。子目录接受 SRT、ASS、SSA、VTT、LRC。忽略链接、重解析点和网络共享，不递归。按已有的字幕列表、轨号和编码接口显示及纠正，不接收网页提供的目录。原件不变，页面和房间均不接收字幕路径。开播时，自动恢复字幕的整次操作共享 1.5 秒超时预算。加载前仍要核对当前片源，避免换片后把字幕挂到另一部片上。

按快照 `player.capabilities.track_preferences` 和 `player.capabilities.subtitle_encoding` 分别判断支持情况。旧桥或能力缺失时隐藏对应设置，保留原来的选轨操作。以下设置只保存在本机，不修改房间协议。

- `control.track_preferences {}` 返回 `{audio,subtitle}`。写入时传一项或两项，如 `{"audio":"jpn","subtitle":"zh-Hans"}`，返回更新后的两项。语言码允许 2–3 个字母和可选的 2–4 字母子标签，统一为小写，`_` 转成 `-`。空串表示跟随播放器。下次加载生效，优先使用该片能匹配的选择，其次首选语种，最后跟随播放器。
- `control.track_preferences {"clear":true}` 清空单片记忆，保留首选语种。清空语种另传 `{"audio":"","subtitle":""}`。`track-preferences.json` 最多记录 100 部的标识摘要、轨道选择、主字幕显隐、延迟与编码偏好。关闭观看记录、直播和临时替代片源不使用单片记忆。不会按历史路径打开字幕，无法自动发现的外挂需再次选择。
- 桌面 mpv 的 v1 条目可选 `audio_delay`（−10 至 10 秒，归零删除，与音轨选择无关）和 `secondary`（`id`、`tag`、`encoding`，关闭副字幕删除）。旧条目仍有效。匹配副字幕须核对轨道摘要，不凭旧轨号恢复，不占用弹幕或已有副轨，不重复主字幕。私有片库和外部播放器不读写这两项。
- `encoding` 为空串表示无识别结果，`converted` 表示在使用临时副本。只有 `can_recode === true` 的本机外挂轨可发送 `control.subtitle {"entry":7,"id":3,"encoding":"Big5"}`，成功后以完整返回值替换列表，轨道 ID 可能变化。保持原有 `window.open_subtitle {entry}`，网页不得直接指定路径。
- 支持 `auto`、`UTF-8`、`UTF-16LE`、`UTF-16BE`、`GB18030`（含 `GBK`）、`Big5`、`Shift-JIS`。仅处理不超过 16 MiB 的本地 SRT、ASS、SSA、VTT 和 LRC。旧编码推断可能有歧义，允许手动纠正。播放器按需读取临时 UTF-8 文件，不改原件、全局编码或托管弹幕。

## 浏览器侧栏投送

仅由已登记的本机 Native Messaging 主机处理，来源为 `entry:browser-ext`。扩展从用户选中的网页提取公开链接，不转发 Cookie、请求头、播放器直链或跟踪参数。手填链接与原有右键个人收藏仍按个人数据对待。详见 [扩展安装及登记](https://github.com/shui-suan/yiqikan/blob/v0.22.0/extension/README.md)。

| 请求 | 参数 | 约束 |
| --- | --- | --- |
| `queue.add` | 沿用原参数并设 `select:false` | 加入个人片单，保持当前播放 |
| `browser.room.add` | `{url,room_session}` | 只接受规范化公开链接。明确选择当前房间才可调用，以 `play:false` 入队，断开或房间已变时拒绝，不跨房重试 |
| `browser.series.resolve` | `{url}` | 用户点击选集后才解析 B 站视频、合集或 YouTube 公开播放列表 |
| `browser.series.page` | `{token,offset}` | 从 0 起，按实返条数翻页，单页最多 50 条并受大小限制 |
| `browser.series.add` | `{token,indices,target,room_session?}` | `indices` 为从 1 起的序号。`target` 为 `personal` 或 `room`，仅后者必须带当前房间会话。不可提交任意分集地址 |
| `browser.series.tabs` | `{urls,room_session}` | 仅用于当前窗口显式勾选后送入当前房间。1–50 个去重的规范公开播放页，重新校验窗口、标签和房间会话。仅提交排队请求，`submitted` 不代表已写入房间。个人投送仍用 `queue.add` |

选集复用桌面多集返回结构与 200 条上限。预览令牌与桌面独立，最多 8 份，10 分钟失效。重连或切换处理端后应重新预览。备份与恢复只提供[本机离线工具](https://github.com/shui-suan/yiqikan/blob/v0.22.0/docs/PROFILE_BACKUP.md)，不向网页或扩展开放文件读写与恢复接口。

## 胆小鬼护盾

播放中按 `X` 或点画面菜单开关。本机将缩放平滑降至最多 65%，将播放器音量降至原来的 40%，保持静音开关不变。只调整本机 mpv，不改系统音量、房间时钟或他人的声音与画面。开启后 `playback.updated` 中 `shield` 为真，缺省按关闭处理。

关闭、换片、退出房间或收起放映窗时恢复原值。用户在保护期间主动调整过某一项时保留该项新值。缩放与音量独立恢复，操作不写入偏好。跟看同一影片且各端和服务端都支持时，`room.state.members[]` 的可选 `shield:true` 表示该成员正在使用护盾。收到成员状态仅用于标记和放映厅形象，绝不能据此调用本机控制。

## 画面色彩预设

`player.capabilities.video_color === true` 时可对本机 mpv 生效。旧桥无此字段时隐藏入口。VLC 和 MPC 保留本机安装记录，切回 mpv 后生效。画面设置和个人片单均不经选片协议上报。

- 查询 `market.list {"section":"appearance","category":"video","settings":true}`。列表项的 `kind` 为 `video`、`activation` 为 `slot`，`slots.video` 为当前生效项的 `{id,kind,name}`，未选中时省略。切换沿用市场安装或启用流程，同组自动互斥。收到市场变更事件后重新查询。
- `video.color` 权限只允许 `brightness`、`contrast`、`saturation` 和 `gamma` 四个整数，各为 −30 至 30。滑条修改时提交完整四项。基础亮度 +4 配合深夜柔光 −10，mpv 收到 −6。普通亮度滑条仍显示和修改基础值。撤权、停用、卸载恢复最新基础值。
- `yiqikan.low-light` 深夜柔光、`yiqikan.vivid` 鲜明动漫、`yiqikan.film` 影院胶片均为 1.0.0。新包仅进 v3 目录。安装后插件存档升级至格式 8，回退旧版前先在新版卸载全部画面插件，仅停用无效。详见[画面参数](MARKET.md#画面色彩预设)。

## 房主短时重连

独立服务器发现支持保房的房主掉线时，其他成员收到的同步插件快照里 `owner_reconnecting` 为真。可提示“房主正在重连”，原席位仍保留。沿用 `is_host` 和 `can_control`，不要替房主提交、重发投票或在网页上自行交棒。字段缺省即按未等待处理。恢复或超时后以新快照为准，重新读取活动轮次和本机 `room_session`。详见[保房协议](PROTOCOL.md#独立服务器短时保房)。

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

```jsonl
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

## 打光选片

桌面端用 `plugin.call` 调同步插件。读初始状态及 `room_updated` 中的 `spotlight`（桌面事件映射为 `room.state`）。缺失或为 `null` 时隐藏。房主点开才开局，旧端仍正常播放，不计票。示例中会话与轮次须换为最新的值。

```json
{"plugin_id":"sync","action":"room.spotlight","args":{"room_session":"0123456789abcdef01234567","op":"start","round":"0123456789abcdef","ids":[12,15,16]}}
```

每次均传 `room_session`。除 `get` 外必带 `round`（16 位小写十六进制，开局、定案、清空时变化）。写请求的 `{submitted:true}` 表示已提交。等服务端状态确认，换房或换轮丢弃旧请求，不自动重发。

| op | 其他参数 | 行为 |
| --- | --- | --- |
| `get` | 无 | 返回当前打光状态，供重开弹层或时钟尚未同步时重查 |
| `start` | 可选 `ids` | 房主指定 2–6 个互异的房间条目正整数 ID，排除正在播的影片。省略时优先从顺播下一部开始，余片不足两部时从片单前面补候选 |
| `pick` | `choice` | 本人照亮第几张，从 1 开始。再次选择会改票 |
| `resolve` | 无 | 房主提前结算，至少有一票 |
| `cancel` | 无 | 房主取消本轮或撤掉待播结果 |
| `cursor` | `x,y` | 画布内归一化坐标 0–1，保留 4 位小数，12 次/秒，750 ms |
| `stroke` | `points:[[x,y],…]` | 每段 2–24 点，10 次/秒，8000 ms |
| `clear` | 无 | 只清本人笔迹，1 次/秒 |
| `pull` | `target` | 本人已选片后邀请在场另一席，2 秒一次，900 ms。对方自行点选才会改票 |

- `phase` 依次为 `idle/open/decided`。开局 10 秒。按 `ids` 查房间片单，桌面 `room.playlist` 的 ID 是字符串，提交候选前转安全整数。`seats:[{seat,name}]` 为本轮席位，`me` 是本人席号或 null，`eligible` 控制交互，`votes` 和 `voters` 分别是每张的票数和席号数组，`picked` 是本人选择或 null。席号从 1 开始，昵称仅按纯文本显示。
- 至少两席且在席成员全选同一张时立即定案。迟到者旁观，离席撤票，原身份回席可重新选。独立服保房期保留房主席。倒计时到点或提前结算时按有效票数加权抽一张。无人投就回到正常播放策略。
- `result:{weights,winner,seed,steps,duration_ms}` 由服务端统一给出。分歧时从 `seed % ids.length` 开始，1800 ms 内走 `steps` 格，最终停在 `winner - 1`。只有一个选项得票时无需动画。用 `remaining_ms` 本地递减，按 `round` 去重。时钟未同步时为 null，不要把服务端单调时钟 `until` 当日期。
- `pending` 是胜出条目 ID。当前片继续播，胜者占下一个位置，保留原片单。若片尾选择自动连播且已到片尾，会等投票和抽签结束再切。选择片尾暂停的房间请依照控权调用 `room.next`。接着回到原顺序，略过已播的胜者。`override` 为真时用 `next_id` 判断下一项，null 表示本轮顺播结束。手动另选、重排、清空会重置顺序，移除候选取消本轮。
- 瞬时信号由 `plugin.event` 下发，`payload.plugin_id:"sync"`、`payload.name:"spotlight_signal"`，`payload.data` 带 `op,room_session,round,seat,color,ttl_ms` 及动作参数。`pull` 另带发起人的 `choice`。颜色索引为 `(seat-1)%8`。收端按会话、轮次、席号过滤，离席或换局清画布。动作参数上限 1280 字节，线上请求上限 1536 字节，事件体上限 768 字节。客户端被限频返回 `{submitted:false}`，拥塞时允许丢弃，不补发。普通写请求每席每秒 3 次，突发 8 次。
- 错误处理覆盖 `STALE_ROOM`、`STALE_SPOTLIGHT`、`NO_SPOTLIGHT`、`SPOTLIGHT_ACTIVE/PHASE/EMPTY/MISSING/SPECTATOR`（均带 `SPOTLIGHT_` 前缀）、`FORBIDDEN`、`BAD_REQUEST`。与 `BALLOT_OPEN`、`SPIRE_ACTIVE`、`COOP_ACTIVE`、`CHAIN_ACTIVE` 互斥。服务端拒绝可能异步到达，应重新读取状态。

## 片单封面

当 `player.capabilities.posters` 为真时按需请求 `queue.poster`。该命令直接走桌面桥，个人使用 `{id}`，房间使用 `{room_session, room_item_id:"12"}`（十进制正整数字符串）。不传路径、链接、标题或其他参数。回包保留原标识并附 `image`，取值为 JPEG data URL 或 null。请先画片名卡片，核对条目和会话仍匹配后再给图片赋 `src`。缺图、超时、限频或旧会话时保留文字卡，不自动重试。

- 只对用户本人提交的受信 B 站或 YouTube 公开链接在成功补名后后台预取。其他公开封面按需请求。固定 HTTPS 源，不跟随重定向，不传账户、Cookie 或私有参数，移除附加元数据。外部播放器也支持公开封面。
- 本地视频由 mpv 独立取帧。房间文件只对本人提交、最近选过、别名唯一且大小相符的影片取图。图片只在本机传给桌面窗口，不随房间广播。禁止网页把路径塞入打开或入队命令。
- 单张 JPEG 最多 42000 字节。进程内缓存本机 24 张 10 分钟，公开 48 张 30 分钟，取图失败短缓存 45 秒。在途同条目合并，入口每秒 4 次、突发 12，建议只请求可见候选。

## 多人放映地图

多人地图仅在房主主动开始时生效。普通片单、旧版 `room.spire` 和单人 `spire.session` 保持独立。定案只把胜出影片排在当前影片之后，没有在播影片时放首位。已经在播的影片不移动，其余条目相对顺序不变。

- 桌面端 `plugin.call` 使用 `plugin_id:"sync"`、`action:"room.coop"`。每次请求的 `args` 都要带当前 `room_session`。写操作还要带当前 `coop.round`（16 位小写十六进制），重连、推进、定案后丢弃旧操作。
- 从同步插件初始快照和 `room_updated`（经桌面 `client.js` 映射为 `room.state`）读取 `coop`，为空就隐藏。收到新状态时完整替换，离房清空。自定义事件 `coop_signal` 走 `plugin.event` 的 `payload.name` 和 `payload.data`。
- `get`、`plan`、`report` 是本地读取。写入返回 `{submitted:true}` 仅表示发出，以服务器广播为准。不要根据已发投票自行开片、计票或抽签。条目 ID 先从网页字符串转为正安全整数，席位号和选项编号从 1 开始。

```json
{"plugin_id":"sync","action":"room.coop","args":{"op":"start","room_session":"0123456789abcdef01234567","round":"0123456789abcdef","layers":[{"kind":"watch","ids":[11]},{"kind":"fork","ids":[12,13,14]},{"kind":"rest","ids":[]},{"kind":"blind","ids":[]},{"kind":"finale","ids":[17]}]}}
```

| op | 附加参数 | 行为 |
|---|---|---|
| get | 无 | 返回本机视角完整状态 |
| plan | ids 或 layers | 按所选 ID 原顺序生成全为 watch 的草案，或校验自定分支，返回 {layers}，不向房间发布 |
| start | layers | 房主从 idle 或 finished 开启。全图 1–12 站，ID 不能重复，必须来自房间片单 |
| pick | choice | 岔路投票，可改票。所有在席参与者投同一项自动定案，分歧或有人没投时等房主 resolve |
| submit | url，可选 title | 盲盒每人一次，沿用匿名投票的标准 B 站或 YouTube 公开页白名单，标题最多 60 字 |
| resolve | 无 | 房主拍板。正片或终幕选本片，盲盒抽一部；岔路至少一票，按实得票权重抽签 |
| complete | 无 | 房主确认完成 watching 或结束 resting，进入下一站，最后一站进入 finished |
| cancel | 无 | 房主清空本局。不回滚已经定案的队列调整 |
| report | 无 | finished 后本机生成 {markdown}，仅显示合规公开标题及所有未选分支，不含昵称、地址、未揭晓投稿 |
| stroke / ping / clear | 见下 | 发短暂互动，不等整页刷新 |

每站含 `kind` 和 `ids`。正片 `watch`、压轴 `finale` 各一个 ID，压轴仅限末站。岔路 `fork` 为 2–4 个选项。匿名 `blind` 可空，预置与投稿合计不超过 12，快照只显池大小，未选投稿不公开；原房间片单里的预置影片本来就可见。中场 `rest` 的 ids 为空，不能放首尾或相邻。进入中场时，若上一站命中当前点播影片且房主支持，沿用 `room.afterglow` 开短评，已开启或同片已评不重复；不强制暂停，不自动揭晓。

### 集体决策

- `phase` 依次使用 idle、choosing、watching、resting、finished。开局后 `level` 从 1 起。播放结束时暂停顺序自动连播，等待路线决定；手动播放保留。取消或结束后恢复原偏好。
- `seats:[{seat,name}]` 是当前参与者，可按名字匹配房间头像。只公开席号，不公开身份令牌。`me` 为自己的席号，旁观者为 null。开局后新成员和旧端不参与，一般退房撤票和未开投稿，原名同身份重连可恢复席位。同一身份直接替换仍在线的连接只保留一份票；房主真正离房或降级则本局清空。
- `eligible` 控制参与权限。`layers` 为公开地图。岔路 `voters[i]` 给出第 i+1 项席号列表，`votes[i]` 为其票数，`picked` 为本人选择或 null。盲盒使用 `submitted` 与 `pool`。
- 定案后 `path` 每站记录 `{level,kind,selected,skipped,result}`，中场 selected 为 null，skipped 是所有未选岔路 ID 数组。当前岔路定案时 `result` 与路径最后一项一致，含 `weights,winner,seed,steps,duration_ms`。服务端从全部票中等概率抽一票，零票项不会胜。仅有一项得票时持续时间为 0，直接高亮 winner。分歧时统一用 1800 ms，从零基 `seed % 选项数` 起每步加一取模，走 steps 步，最终亮起 `winner - 1`。每个 round 只演一次，首次进房、重连或恢复窗口直接显示结果。

### 画笔与提醒

仅限本轮在席成员，阶段为 choosing、watching 或 resting。请求只带上下文和表中参数，不接受自填身份、颜色、文本、脚本。超过本机频率时返回 `{submitted:false}`，网络拥挤和服务端限流时可能丢弃，勿重发。

| op | 参数 | 每席每秒 / 突发 | 全房每秒 / 突发 | 收到后 |
|---|---|---|---|---|
| stroke | points 为 2–24 对 [x,y]，均为 0–1 有限数 | 10 / 3 | 40 / 10 | 8 秒淡出，按地图内容坐标投影 |
| ping | level 和 choice；盲盒、中场、单片填 1 | 1 / 2 | 8 / 8 | 1.5 秒波纹 |
| clear | 无 | 1 / 2 | 8 / 8 | 立即只清发送者 |

`coop_signal` 在原字段上加 `seat,color,ttl_ms,room_session`。席号为 1–50，颜色索引为 (seat−1) mod 8。收端按本机 session、round 再过滤，换局清画布，清掉已离席者的笔迹。服务端不保留笔迹，不为新成员补发。信号参数编码上限 1280 字节，线上整帧最多 1536 字节，事件体最多 768 字节。普通写操作每席每秒 4 次、突发 16 次，与旧放映路线共用。

### 失败与混连

`NO_COOP` 隐藏入口。`STALE_ROOM / STALE_COOP` 重读状态，不能自动补发。`COOP_SPECTATOR / FORBIDDEN` 提示旁观或等房主。`COOP_PHASE / COOP_EMPTY / COOP_FULL / COOP_MISSING` 按当前阶段提示等待、补投、上限或还原影片。`COOP_ACTIVE / SPIRE_ACTIVE / BALLOT_OPEN / CHAIN_ACTIVE / CHAIN_CONFLICT` 先结束冲突活动。`PLAYLIST_FULL / BUSY / BAD_REQUEST` 提示腾位置、稍候或检查参数。异步拒绝沿用房间错误通知。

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

## 排到下一部与批量整理

- `queue.play_next` 只调整原始片单顺序。`current_id` 取实际正在播放的个人条目 ID，跟随房间时传 `null`。返回 `{rev,moved:true,to}`，位置从 0 起算。目标是当前项或已在指定位置时拒绝操作，当前项改变时返回 `STALE_QUEUE`。
- 房间沿用 `plugin.call` 的 `sync` 插件。`room.move` 传 `{room_session,id,after_current}`，`id` 为数字，`after_current` 为当前房间条目 ID 的十进制字符串或空闲时的 `null`。插件校验会话、控制权和当前项，用完整片单计算位置。线上的 `pl_move` 同时携带旧版 `to` 及数字或 `null` 的 `after_current`。新服务端复核锚点并按最新顺序计算插入位置，忽略过时操作。旧服只能按收到的 `to` 移动。普通拖动仍用原来的 `{id,to}`。
- `queue.tidy {op:"preview"}` 返回 `{token,played,duplicates,groups,played_evict,duplicates_evict,clear_evict}`。前两个计数是可移除条目数，`groups` 是重复组数，`*_evict` 是各操作预计挤出的旧回收记录数。`played` 表示实际播过，未必到达片尾。查重沿用 `same_media`，临时片库条目不参与查重。两项都保留当前影片。
- `queue.tidy {op:"apply",mode:"played"|"duplicates",token}` 在写锁内复核预览。成功返回 `{rev,count,undo}`，仅将该批移入个人回收站。`queue.tidy {op:"undo",undo}` 在同一进程内按原槽位整批恢复，返回 `{rev,count}`。凭证不含明文路径或链接。预览过时或回收站批次改变时返回 `STALE_QUEUE`，需重新预览或到回收站逐条恢复。若空间不足以容纳本批，返回 `QUEUE_FULL`，片单不变。

## 播放功能与兼容

桌面端用 `desktop.preferences {}` 查询 `{seek_step,rewind_seen,foley_enabled,foley_volume}`，写入时只传变动字段，与原有 `end` 和 `follow` 分开发送。`seek_step` 只接收整数 3、5、10、15，默认 5。`rewind_seen` 只接收布尔值，默认 `false`。写入后通过本机 `preferences.updated` 通知两个窗口。`foley_enabled` 必须是布尔值（默认 `true`），`foley_volume` 只接收 0–100 的整数（默认 35）。影院拟音由放映页在首次实际交互后合成。同类间隔至少 800 ms，最多两个同时播放。鼓掌、爆米花、震惊、比心、欢呼、收到心跳和同频金光共用本机音量设置。胶囊揭晓复用爆米花音效。影片静音、音量为零或开启护盾时，不播放拟音。以上四项与 `hwdec` 共用 `playback-preferences.json`，纳入离线体检和个人资料备份，不发往房间。

以下为 v0.22.0 Windows 桌面接口。新页面从 `hello.snapshot.player.capabilities` 逐项判断。无字段即隐藏，外部播放器不按引擎名猜功能。硬解配置和音频输出设备可无片调用。其余播放请求带当前 `playback.entry` 整数，换片后丢弃旧响应，`STALE_MEDIA` 时刷新，勿重发旧条目的操作。

| 能力 | 请求和返回 | 可用范围 |
| --- | --- | --- |
| `hwdec` | `control.hwdec {}` 查询，传 `{mode:"auto-safe"}`、`{mode:"d3d11va"}` 或 `{mode:"no"}` 立即应用。返回 `{mode,active}` | mpv。默认安全自动。写入本机 `playback-preferences.json` 并纳入资料备份。画面稳定后重查实际解码，`active:null` 表示未知，`"no"` 表示软解。指定 D3D11VA 后驱动仍可能回退 |
| `audio_devices` | `control.audio_devices {}` 查询，带 `{name}` 切换。返回 `{devices,current}` | mpv 本机输出。详见[片尾连播与音频输出](#片尾连播与音频输出) |
| `audio_delay` | `control.audio_delay {entry}` 查询。二选一加 `step`（±0.05 或 ±0.1）或 `reset:true`，返回 `{entry,delay}` | mpv、VLC。单位秒，正值声音晚，调整范围 ±10 秒。只在本机播放器生效，换片后重查 |
| `loudness` | `control.loudness {entry}` 查询，加 `enabled:true` 或 `enabled:false` 设置夜间响度均衡。返回 `{entry,enabled}` | mpv 本机进程。压低强声并限峰，保持系统音量和音频延迟。与音效预设独立，音轨切换后保留，重开播放器默认关闭。同名外部滤镜冲突时保留原设置并返回 `AUDIO_FILTER_BUSY` |
| `chapters` | `control.chapters {entry}` 返回 `{entry,chapters:[{index,start,title}],current,intro_end}`。最多读取前 160 项，索引从 0 开始，尚未到首章时为 −1 | mpv 点播。时间为秒，标题只用纯文本渲染。仅当前位置落在明确的片头章节且存在下一章时返回正文起点，否则为 null |
| `chapters` | `control.chapter {entry,index}` 或 `{entry,direction:"previous"}` / `"next"`，返回 `{entry,index,start,scope:"personal",undo}` | 个人跳转，在房间会切为个人回看。无相邻章节返回 `NO_CHAPTER`。不把章节名发给朋友 |
| `video_view` | `control.video_view {entry}` 查询。每次加一个参数，`aspect` 取 `original`、`16:9`、`4:3`、`21:9`，`rotation` 取 0、90、180、270。返回 `{entry,aspect,rotation,tuning?}` | mpv。比例和绝对旋转角换片复原，未知自定义比例可能返回 null。无 `tuning` 时沿用旧控件 |
| `video_view` 微调 | 仍用同一请求。每次只传一项，`brightness`、`contrast`、`saturation`、`gamma` 为 −100 至 100 的整数，`panscan` 为 0–1，`zoom` 为 0.5–3 倍，或 `reset:true` | `tuning` 返回六项与 `preset` 布尔值。调色数值是叠加市场预设前的本次运行基值，裁边和缩放换片复原。还原只撤销仍受控的手调项，保留原配置、外部新调整和预设 |
| `video_view` 氛围 | `control.video_view {entry,mood}` 只接受 `original`（原画）、`night`（深夜暖影）、`film`（复古胶片）或 `mono`（黑白默片）。只调四个色彩基值，原画将其设为 0，市场预设的偏移继续生效 | `tuning.mood` 读回上述标识或 `custom`（手动调色）。旧桥缺失此字段时不显示氛围按钮。只影响本机播放器本次运行，不写配置，不改裁边、缩放、旋转或比例 |
| `frame_step` | `control.frame_step {entry,step:1}` 或 `step:-1`，返回 `{entry,step}`，实际位置等播放事件 | mpv 可跳转视频。暂停后步进，限单人或个人回看 |
| `ab_loop` | `control.ab_loop {entry}` 查询，附 `a,b` 从 A 开始循环，附 `clear:true` 取消。返回 `{entry,a,b,available}`，未设置时两点均为 null | mpv。两点为非负秒数，间隔至少 0.1 秒，B 不超过片长。跟随房间时不可设置，回房、追赶和换片时清空 |
| `audio_tracks` | 沿用 `control.audio_tracks {}`、`control.audio_track {entry,id}`，按返回的正整数轨号切换，成功后按 `selected` 刷新 | mpv、MPC-HC、MPC-BE。MPC 不保存单片轨道记忆。 |

**跳片头**　沿用 `control.skip_intro` 和现有房间会话校验、十秒撤销。默认 90 秒优先识别当前 OP、Opening、片头、オープニング等章节，其他自定秒数默认按秒跳。可传布尔 `smart` 覆盖策略。没有可靠章节或不在片头内时回退原逻辑。返回值新增 `chapter`（是否命中）与 `target`（秒）。需明确选全房间且有控权才能带大家一起跳。

**整季导入**　`folder_import` 为真时调用 `window.open_folder {}`，将其加入原生窗口免超时名单。取消返回 `{cancelled:true}`，成功返回 `{cancelled:false,added,duplicates,total,rev}`。仅追加个人片单，按 `queue.updated` 刷新，不开播。只扫描本层，最多 4096 个目录项、200 个有效视频，超限整批取消。网页不能传路径，也不能调用宿主私有的 `queue.import_folder`。拖入一个目录时用 `window.drop {mode:"folder"}`，随消息附带系统提供的单个 File 对象，成功返回同样统计并附 `folder:true`。目录从任意落点只加入个人片单，混合拖入时拒绝整批。

**分享文案**　`share_text` 为真时将分享文案或 BV 号交给 `link.extract {text}`，最多 8192 字符。仅将返回的 `{url,host,short}` 中的 url 送入原有链接确认流程。支持 B 站分 P、b23.tv、YouTube 和 Twitch 等。纯网址、签名直链和邀请码走原流程。提取不联网，短链展开后仍须确认不受信任的最终域。不要自动确认或把整段文案存作片名。

**批量粘贴**　仅桌面 mpv 主链接入口，单条仍用 `link.extract`。

- `link.preview {text}` 在本机提取 1–50 个有效引用，最多 16384 字符，超限报 `LINK_LIMIT` 或 `INVALID_MEDIA`。仅按公开视频 ID 重建 URL，不展开短链。按 URL 去重，不同分 P 分列。返回 `{token,count,items,duplicates,skipped,room_session,can_share}`。条目含 `index`（从 1 起）、`url`、`short`、`trusted` 和可选的 `start_pos` 秒数。起点支持唯一的 `t` 或 `start`，如 `90`、`1m30s`、`#t=3.5`，非直播且不超过七天。重复项取首个有效值，已存在的片单条目不改写。
- `link.add {token,indices,target:"personal"}` 一次追加到个人片单，返回 `added` 等计数。`target:"room"` 必须另传预览时的 `room_session`，校验当前控权并一次提交 `pl_add`，返回 `submitted` 数量。两者均按原顺序入队，不接受网页回传 URL、标题或时间。令牌失效或房间已变报 `STALE_LIST` / `STALE_ROOM`，须重新粘贴。播放时仍走原信任流程。新版服务器选择影片时应用可选起点，旧服可忽略它。

**IPv6**　`window.networks` 和 `room.networks` 保留 `{name,address,kind}`。建房的 `address` 可传裸 IPv6 或带方括号的 IPv6。地址带端口时写成 `[地址]:端口`。局域网自动选择优先 IPv4，不自动用公网 IPv6。链路本地、组播和回环不列入。仅开发环境手动指定 `::1` 进行本机验收。沿用 YQK4 和 TLS-PSK。

**失败处理**　参数无效为 `BAD_REQUEST`，端不支持为 `PLAYER_UNSUPPORTED`，禁止调用为 `FORBIDDEN`，播放器未确认或重连为 `PLAYER_UNAVAILABLE`。直播无时间轴为 `LIVE_STREAM`，不可定位为 `NOT_SEEKABLE`，需先个人回看为 `PERSONAL_ONLY`。目录相关错误包括 `BUSY`、`DIALOG_FAILED`、`INVALID_FOLDER`、`FOLDER_LIMIT`、`NO_VIDEOS`、`TIMEOUT`、`STORAGE_ERROR`。多链接为 `MULTIPLE_LINKS`，无法识别为 `INVALID_MEDIA`。首次 IPv6 连接被操作系统拒绝为 `IPV6_DENIED`，无合适网卡为 `NO_NETWORK`。

## 自建加密中继与故障处理

当桌面端 `room.state.relay_available === true` 时，可用 `plugin.call`（`plugin_id:"sync"`）显式选择自建中继。需要一台双方都能访问的节点，不内置公共节点，不安装虚拟网卡。这个模式始终转发加密的房间流量，不会切成 P2P，也不代传影片。

**节点部署**　使用支持 TLS 1.3 PSK 的 Python 3.13+ 单独运行源码中的 [中继工具](https://github.com/shui-suan/yiqikan/blob/v0.22.0/tools/room_relay.py)。在仅管理员可读、不会打包或同步的工作目录运行以下命令。

```text
python -B tools/room_relay.py --listen 127.0.0.1 --port 19090 --key-file relay.key --max-rooms 32
```

上例仅供本机测试。跨网使用时将脚本放在节点上，按实际位置调整脚本路径，显式绑定可达的服务地址，仅开放所选 TCP 端口。首次启动自动生成密钥文件，重启复用。只把其中 43 位建房码私下提供给获准建房的人。节点仅负责转发，实际房间仍由房主电脑托管。不要在节点上启动同端口的独立房间服务。

| action | args | 约定 |
| --- | --- | --- |
| `room.host` 或 `room.create` | `{mode:"relay",external:"relay.example.com:19090",code,name?,room?}` | code 为建房码。不可同时启用附近发现。等待本机房间快照与中继注册均成功 |
| `room.invitation` | `{}` | 仅在 `has_invitation` 为真且用户主动请求时取 `{invitation}`。只私发给受邀人 |
| `room.join` | `{invitation,name?}` | 传完整的 `YQK4-relay` 行。加入前显示目的节点并让用户确认来源。旧版需升级，绝不降级到明文 |
| `room.leave` | `{}` | 退出释放本机连接和转发任务。房主退出则该房间关闭，旧邀请失效 |

- 订阅 `room.state`。中继房间的 `transport` 为 `relay`，`relay_status` 为 `connecting`（含重连）、`relayed` 或 `failed`，未使用时可为 null 或缺省。按 `connected` 和 `room_session` 判断入房及后续动作是否有效。暂时掉线由客户端重连，不要循环提交建房。旧版直连邀请保持原样。
- 无效节点、建房码格式、邀请格式分别报 `BAD_ENDPOINT`、`BAD_KEY`、`BAD_INVITATION`。注册失败或超时报 `RELAY_FAILED`，提示检查节点可达性、建房码、房主是否在线。浏览器送片接口无权建中继或传入中继邀请。
- 每次建房独立生成 128 位路由标识、256 位访客通道密钥和独立房间密钥。邀请包括节点、路由、访客密钥、房间密钥和编码后的房间名，**不含建房码**。邀请持有者能入房。不要将邀请码、建房码或完整请求体写入日志、历史或诊断。
- 转发连接发送 20 字节路由头后用 TLS 1.3 PSK 认证。房主只将本机回环房间端口接入转发。内层仍为成员与房主之间的房间 TLS 1.3 PSK。节点知道连接地址、路由、外层会话与传输时序和大小，仅凭这些不能读取房间密钥或消息内容。节点可中断转发。此模式不提供匿名性。

**桌面 mpv 播放恢复**　沿用 `ui.toast`，无需网页另发重试。解码启动失败或首帧长时间未出时，当前条目最多尝试一次软件解码，下一部继续使用原偏好。受信任且已确认的在线点播中断后，最多重新解析一次原页面并恢复进度。房间跟随者按房间时钟恢复。主动操作、正常片尾、直播、私有片库、本机替代源和外部播放器不触发这条在线重试。失败后提示用户手动处理。

## 附近房间

用 `plugin.call` 的 `plugin_id:"sync"`，检测桌面 `room.state.lan_discovery === true`，旧版隐藏。附近功能默认关闭。开启前提示同一网络的人会看到房间名、房主昵称、版本、所选 IPv4 地址和端口。

| action | args | 结果 |
| --- | --- | --- |
| room.create 或 room.host | 现有参数加 `discoverable:true` | 仅 `mode:"lan"` 或 `"vpn"` 的内网或组网 IPv4 可用。房主状态 `discoverable:true` 时可取码 |
| room.lan_code | `{room_session}` | 仅本机房主显式请求返回 `{code}`，初次请求才生成。22 个字符、区分大小写、可粘贴、关房失效。不要记录、缓存或自动发聊天 |
| room.discover | `{}` | 未进房时点刷新，约 1.8 秒返回 `{rooms:[{id,room,owner,address,port,version}],expires_in:45}`，最多 48 间，刷新即废弃旧列表。所有名称用纯文本渲染 |
| room.lan_join | `{id,code,name?}` | 选本次列表的字符串 ID，确认后带私下取得的加入码。成功返回普通房间状态，勿再向访客请求 `room.invitation` |

桌面端 `room.state.has_invitation` 只表明本机当前有没有可取的完整邀请。为 `false` 时跳过 `room.invitation`，仍照常获取片单和聊天。旧桥缺少该字段时保留原来的邀请查询方式。

- `mode:"lan"` 自动选择只考虑合适的局域网 IPv4，不会回落到已识别的组网网卡。即使手填组网地址，也应先切换 `mode:"vpn"` 并明确选择该网卡。未开启发现的老建房流程不变。
- 看见房名不代表身份可信。仅被动接收应用组播，选房加码后才建立 TLS 1.3-PSK 连接。加入码是 128 位随机凭证，勿改成纯数字 PIN。原有整行邀请仍有效。
- `BUSY` 等当前刷新完成，`STALE_DISCOVERY` 或握手失败后请重新刷新。遇 `BAD_KEY` 检查粘贴内容，`AUTH_FAILED` 请与房主重新核对。拒绝网页传入目标地址或端口。
- 仅支持能透传 IPv4 组播的局域网或虚拟网。使用 UDP 239.255.89.113:47824、TTL 1。部分 Wi-Fi 隔离、虚拟组网、系统防火墙可能拦截。若列表为空、`NO_NETWORK`、`LAN_UNAVAILABLE` 或仅有 IPv6，保留原「粘贴完整邀请」入口。不要自动改防火墙或降级到明文连接。

## 私有片库

仅在桌面播放器的 `player.capabilities.webdav` 为真时显示。必须用本机原生窗口输入 WebDAV 根目录、账号和密码。桌面网页只收相对当前层的文件名和临时 ID，列表用纯文本渲染，不存入浏览历史、诊断、片单包或聊天。

常用站点由宿主原生窗口维护，无网页读写入口。用户主动保存后，`data/library-sites.json` 最多存 32 组别名、根地址、私网许可和 HTTP 许可。账号只在本次运行中按已连接的别名与地址复用，退出即清除。密码每次连接均需重填，匿名服务可以留空。

| 操作 | 参数 | 返回与行为 |
| --- | --- | --- |
| `window.open_library` | `{}` | 加入原生窗口免超时名单。取消为 `{cancelled:true}`，成功返回根目录第一页。禁止网页传入地址或凭据、直接调用 `library.connect` |
| `library.status` | `{}` | `{connected,busy}`，每次只连接一个片库 |
| `library.browse` | `{folder,offset}` | 根目录 ID 为空串，offset 默认 0。返回 `{folder,parent,snapshot,offset,total,items:[{id,name,folder,size}]}`。条目的 folder 为布尔值，size 是字节数或 null。每页至多 40 项，offset 0 重新枚举，后页复用当前目录。根目录 parent 为 null |
| `library.view` | `{snapshot,query?,sort?,offset?}` | 只在桥内对已读目录筛选和排序，先筛全目录再分页。query 至多 96 字符，按空白分词且全部匹配。sort 为 name 或 reverse（自然名称正序或倒序）、large 或 small（大小排序，未知大小靠后）。目录始终置顶。返回同 browse |
| `library.add` | `{snapshot,ids}` | 当前目录内 1–200 个不同的影片 ID，按传入顺序加入本机临时片单。已加入的返回原片单 ID，位置不变。返回 `{added,ids,rev}`。超出个人片单容量报 QUEUE_FULL，整批不添加。选择「加入并播放」才接着调用 `queue.select` 播放首个返回 ID |
| `library.play` | `{id}` | 只在本机播放，进房后也只进入个人观看。成功返回 `{status:"loaded",item_id:null,driver:"mpv"}` |
| `library.share` | `{id,room_session}` | 明确确认并有控权时发布一个临时的房间影片占位条目，切换房间当前影片。返回 `{submitted:true}` 后等片单与播放状态更新 |
| `library.match` | `{id,room_session,room_item_id}` | 仅对当前缺片生效，room_item_id 用字符串，id 选自己片库里的影片。返回 `{submitted:true}` 后等加载。也可沿用本机替代文件入口 |
| `library.disconnect` | `{}` | 注销连接并撤销本机临时播放地址，正在使用片库时停止本机播放，返回 `{connected:false}` |

没有 snapshot 的旧桥继续提供单个播放与翻页。重新枚举、另一窗口进入不同目录或切换连接后，旧 snapshot 失效，遇到 `DAV_MISSING` 需刷新并重新确认。临时条目在 `queue.list` 与 `queue.updated` 上带 `temporary:true`，遵守本机文件名显示选项。片单文件和回收站存档都不写入这些条目。断开时两个窗口同时清除临时队列、回收项和目录页面，桌面从 `queue` 主题接收 `library.disconnected` 和相关列表更新。一起看仍须从片库明确选择占位分享。

桌面 mpv 播放时，桥在后台只读枚举影片所在目录及其下一级 `Subs` 和 `Subtitles`。每片至多尝试 8 份同名或带语种后缀的 SRT、ASS、SSA、WebVTT，单份不超过 2 MiB。受控连接读取文字，校验格式并生成本机临时 UTF-8 文件，切片、失效或断开后清理。播放器不接收远端地址、账号、密码或远端字幕文件名。字幕缺失或加载失败不阻塞开播。

朋友需要各自有权读取同一部影片，可用片源校准对齐不同版本。房间只传随机占位名和常规同步状态，既不共享账号，也不转发视频。重新进房或重新选中历史占位条目时需要重新匹配。换片、重连、换目录后忽略过期结果。`STALE_ROOM`、`STALE_MEDIA` 先刷新再让用户选择，`FORBIDDEN` 检查控权，`BUSY` 等当前操作结束。

服务需支持 WebDAV 的单层 PROPFIND、UTF-8 目录、单段 Range 读取及 206 响应。AList 请填 WebDAV 服务地址并启用服务端代理。只接受本机明确授权的根目录及其子目录，不跟随跳转。HTTPS 校验证书与主机名。HTTP 和私网要分别勾选，公网 HTTP 拒绝带账号。HTTP 明文传送账号密码。建议使用 HTTPS，仅在可信网络按需开启 HTTP。支持匿名或 Basic。目录上限 4 MiB、1000 项，每次连接最多登记 4096 个条目。

`DAV_ADDRESS` 检查地址及私网许可，`DAV_AUTH` 检查账号和权限，`DAV_HTTP`、`DAV_TLS` 检查协议和证书，`DAV_REDIRECT` 检查代理设置，`DAV_RANGE` 检查分段读取，`DAV_FORMAT` 检查容器，`DAV_LIMIT` 缩小目录，`DAV_NETWORK`、`DAV_SERVER`、`DAV_RESPONSE` 检查服务，`DAV_MISSING` 刷新目录，`DAV_CLOSED` 重新连接。

## 同目录下一集

mpv、VLC、MPC-HC 和 MPC-BE 均走同一接口。仅在 `player.capabilities.next_episode` 为真且个人播放本机视频时调用。可在影片就绪后按 entry 查一次 `control.next_episode {entry}`，不要轮询。返回 `{entry,available:false}` 隐藏入口。可用时另有 `{title,episode,token}`。只展示纯文件名或隐私占位名。确认时会复核外部播放器当前影片，已从原生菜单切片时请重新查询。

点「播放下一集」提交 `control.next_episode {entry,token}`。凭据单次使用，5 分钟内有效，确认时重查文件。拒绝原始路径、网址和手填集数。限定当前目录最多 4096 项，跳过链接、重解析点和网络共享。按同系列递增集号推荐，可跨缺集，不因推荐自动改片单。换片、文件变更、超时或正在跟房时返回 `STALE_MEDIA`，等待用户重新确认。

## 房间防剧透胶囊

内置同步插件的 `room.state.spoiler` 为真时可使用 `room.spoiler`。每次传 `room_session` 和字符串 `room_item_id`。限当前点播影片。

- `op:"send"` 仅跟看时可用。传单行纯文本 `text`（1–120 字）和唯一一个时间条件，`at` 是正数公共秒数，`after` 是从本机进度算起的 1–86400 正整数秒，`end:true` 等到本机播完。返回 `{sent:true}` 仅表示已提交。错误或旧端不支持时禁止重发为聊天。
- `op:"list"` 返回本机 `{items}`，`op:"open",id` 只提前拆开本机指定胶囊，返回该行。同名事件按 `{room_session,room_item_id,id,by,at,ts,opened,text?}` 增量更新，`at:null` 表示片尾。按会话、影片和 id 去重。只有已拆封的行含 `text`，按纯文字显示。
- 进度以当前影片本机实际播放位置换算，排除加载中和跳转中的样本。换片、断线或离房清空，断线期间不补发。能力协商、上限及明文边界见[房间协议](PROTOCOL.md)。

## 桌面电影票 PNG

仅桌面宿主处理 `window.save_ticket` 和 `window.copy_ticket`。参数严格为 `{png}`，值是无前缀 Base64。宿主验证 PNG 签名、1440 × 864 尺寸与 2 MiB 上限，解码并重新编码。保存位置只能由系统对话框选择，网页不传路径。成功分别返回 `saved:true` 或 `clipboard:true`。票面使用本机已有剧照或离线绘制的插画和匿名像素头像，不绘制私人备注或短评。

## 本剧片头和片尾记忆

桌面端 mpv 点播沿用「书签 → 章节」。如果文件已有可用的片头章节，整集都以它为准，冷开场也不应用记忆。直播、无法判定系列的网络地址和未返回 `memory` 的旧宿主均不提供记忆入口。

- `control.chapters {entry}` 保留旧字段。有本机分组时另返 `memory: {intro, outro}`，分别为从开头起算的正片时刻和从片尾倒数的秒数。每项均为 0～600 的整数，0 表示该项关闭，未设置时两项均为 0。
- `control.chapters {entry, memory: {intro, outro}}` 同时更新两项，至少启用一项，两项合计须小于本集片长。传 `memory: null` 清除本剧记忆。读写不移动播放进度。遇到较短集数，若合计达到片长，本集停用提示，保留原设置。
- 本机文件按所在目录和集数前缀区分剧集，无法识别集数的文件共用该目录的独立分组。B 站同一 BV / av 的分 P、ss 系列页、YouTube 带 PL 列表编号的链接按相应标识匹配。忽略其他网址和参数。桌面只收秒数，不能传路径、网址或指定摘要。仅在本机 `series-memory.json` 保存 SHA-256 分组摘要和秒数，最多保留最近更新的 400 组。
- 进入记忆区间后，页面只提示。点击后发 `control.skip_intro {entry, remembered: "intro" | "outro", scope?, room_session?, room_item_id?}`，不能同时传 `seconds` 或 `smart`。后端复核当前影片、内置章节、范围和记忆，失效时不回退到固定秒数。片头跳到正片，片尾跳到结束前约一秒，避免直接越过片尾。若本机另有下一集候选，独立的「下一集」沿用 `control.next_episode`。
- 两种跳转均沿用 `control.undo_seek` 的时限和校验。默认 `personal` 只跳自己，房间内须携带会话和当前条目 ID。仅有控权且跟播时可主动选 `room`，按打板偏移换算一次后发送公共进度。房间不会收到分组摘要或记忆设置。

## 3-2-1 同步开演

桌面端仅在 `room.state.countdown_available === true` 时提供倒数。原有直接播放按钮保持原行为。通过 `plugin.call` 调用 `sync` 的 `room.countdown`，始终带当前 `room_session` 和字符串 `room_item_id`。返回 `{sent:true}` 后等服务端确认。

| 其余参数 | 条件与效果 |
| --- | --- |
| `{op:"start"}` | 有控权、正在跟播且本机就绪的成员可以在点播暂停时发起。片尾、直播、中场休息、自动等缓冲或已有倒数时不可发起。每房最多连续发起 3 次，之后每 2 秒补 1 次。 |
| `{op:"cancel",id}` | 任意有控权成员都能取消当前倒数。只接受本轮 ID，取消不消耗发起次数。 |

`room.state.countdown` 为 `null` 或 `{id,by,total_ms:3000,remaining_ms}`。桥会按房间时钟补偿传输时间，未校时时用收到的剩余毫秒数。页面以单调时钟本地递减，同一轮同一拍只提示一次，归零不自行发播放命令。手动控制播放、换片、更改控制策略、中场休息、发起人离房或转为私看均会中止。其他成员离房只清除本机提示。

房间协议 1 通过 `welcome / hello / room` 协商布尔能力 `countdown`，未协商的客户端不会收到倒数包。独立 `t:"countdown"` 请求带当前 `item`、`rev` 和操作参数，服务端消息带 `item,rev,id,by,until,remaining_ms`，`until` 是服务器单调时间，剩余 0 表示撤下提示。归零时再次校验发起人、控权、当前影片、时钟版本和就绪报告，超时失效。通过后只发送一次标准同步播放，旧版也照常起播。

## 中场休息与看片宾果

从 v0.20.0 起，桌面端检查同步插件的 `room.state.party === true`，房间已连接且有当前影片才展示入口。以下命令走 `plugin.call`，插件为 `sync`。每次带当前 `room_session` 和字符串 `room_item_id`。返回 `{sent:true}` 表示请求已送出，等状态更新再改界面。不要乐观盖章或自动重发切换操作。

| 操作 | 其余参数 | 更新 |
| --- | --- | --- |
| `room.intermission` | `{op:"start", kind, minutes}` | `kind` 选四项中的一项 `water / food / wc / stretch`，`minutes` 为 2、5、10 之一。由服务器检查控权并决定是否同时暂停 |
| `room.intermission` | `{op:"back", id}` | 仅发起人可结束本人休息。到时由服务器结束，页面不得推算后自动播片 |
| `room.bingo` | `{op:"start", theme, cells}` | `theme` 为 `horror / drama / anime / daily` 之一。`cells` 为恰好九个互异的纯文本短句，每格 1–16 字 |
| `room.bingo` | `{op:"mark", id, index}` | 对本人一格盖章或撤回，行优先整数 0–8 |
| `room.bingo` | `{op:"stop", id}` | 仅发起人或房主能结束。重新开局需等旧局清空 |

`room.state.intermission` 为 `null` 或 `{id,by,kind,remaining_ms,total_ms}`。用本机单调时钟在两次状态之间显示倒数。插件事件 `room.bell {room_session,room_item_id,id,by}` 仅在本人返回或到时时通知一次，按会话、影片和休息 ID 校验，并只让播放页按拟音偏好发声。

`room.state.bingo` 为 `null` 或 `{id,by,theme,cells,players:[{name,mask,lines}]}`。`mask` 的低九位从左上到右下表示每人的打卡，`lines` 为横竖斜连线总数。事件和题目只在本场传输，不进聊天或票夹。切片、离房后丢弃旧活动。协商、消息格式与限频详见[房间协议](PROTOCOL.md#中场休息和宾果卡)。
