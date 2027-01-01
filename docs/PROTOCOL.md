# yiqikan 协议 v1

本文描述房间服务器与各端之间的消息。窗口与本机插件的动作名见[本机桥协议](BRIDGE_PROTOCOL.md)。

TCP 连接上每行一个 UTF-8 JSON 对象，以 `t` 区分消息。服务端读取单行上限为 64 KiB。客户端可接收最高 1 MiB 的房间快照。房间片单最多 1,000 条，序列化预算 896 KiB，以先到的上限为准。
房间播放时间基准是**服务器的单调时钟**（秒）。客户端用 ping/pong 估算本机和服务器的时钟差。

## 握手

使用桌面版 `YQK4-` 邀请时，客户端先建立 TLS 1.3 连接，再交换 v1 消息。下例中的密码认证字段只适用于旧版握手，新邀请无需发送这些字段。连接方式和兼容范围见[桌面窗口增量](#桌面窗口增量兼容-v1)。旧版明文服务仅适合可信内网。部署桌面版配套服务请看[独立服务器指南](https://github.com/shui-suan/yiqikan/blob/v0.23.0/packaging/secure-server-guide.txt)。

```
S→C  {"t":"welcome","v":1,"server":"yiqikan-server/0.23.0","nonce":"<hex>","auth":true,"motd":""}
C→S  {"t":"hello","v":1,"client":"yiqikan/0.23.0","name":"A","room":"r1","sid":"<每次运行随机>","auth":"<HMAC-SHA256(密码, nonce) 十六进制>"}
S→C  {"t":"joined","name":"A","room":"r1"}        名字重复时服务器会改名（A_2）
S→C  {"t":"room", ...快照，见下...}
失败  {"t":"error","code":"bad_password"|"version"|"room_full"|"too_many_rooms","text":"..."} 然后断开
```

同名、同 `sid` 的客户端可以静默替换旧连接。已协商保房的席位还需验证下述凭据。

### 独立服务器短时保房

- 独立服务端在 TLS 1.3 握手后的 `welcome` 声明 `owner_grace:18`（秒）。客户端仅在加密连接已通过验证且有非空 `sid` 时，在 `hello.resume_key` 提交本次连接生成的 32 字节随机凭据，编码为 64 位小写十六进制。只有自动重连复用，手动退出即丢弃。每个成员都可以协商，只有当前房主享有保房期。不要将凭据写入日志、邀请、磁盘或网页消息。
- 服务端从检测到房主意外断开时开始计时。暂留原席位、权限、活动轮次和公共时钟，撤销默契加速并清空失效的播放报告。成员帧和房间快照暂带 `owner_reconnecting:true`。其余人按原有权限继续活动，不因缺席自动少算一名投票人。原客户端须使用同房、同名、同 `sid` 及相同凭据恢复。仅同名者另分配昵称。已绑定的 `sid` 如凭据不符，返回 `seat_reserved`，不能靠省略字段接管。
- 已协商的客户端主动退房先发 `{"t":"leave"}`。服务端收到后立即按原规则移交。主动换房、宽限到期也立即移交并清掉上任的私密活动。网络已断导致退房消息无法送达时等待超时。进程停止后不保留房间。旧客户端、旧服务器和内嵌建房仍走原流程。

客户端在握手后连续 12 秒未读到完整消息时重连。首次等待 1 秒，失败则依次等待 2、4、8、15 秒，之后保持 15 秒。只有拿到 `room` 快照才重置退避。主动退房会取消握手和等待。重连后重新采样时钟，清除未确认的选片请求，核对当前条目的编号、链接或文件名和大小，防止服务端重启后复用编号。原本在自己看的人仍在自己看。

### 可选能力与旧版兼容

服务器在 `welcome` 里以布尔值声明支持的扩展，客户端在 `hello` 里仅回传双方支持的字段。未协商的操作不发送。下例只展示能力字段，实际握手还需上文的鉴权和身份字段。

```json
{"live":true,"hall":true,"art":true,"nitro":true,"ballot":true,"spire":true,"afterglow":true,"chain":true,"coop":true,"spotlight":true,"spoiler":true,"party":true}
```

| 能力 | 使用规则 |
| --- | --- |
| `live` | [直播](#直播同看协议-1-可选)仅同步来源，忽略点播时间轴上的追赶。 |
| `hall`、`art` | 区分[放映厅动作与自制形象](#放映厅协议-1-可选)。 |
| `nitro` | [默契加速](BRIDGE_PROTOCOL.md#默契加速)要求至少两人且全员支持。请求带 `held`、`item` 和 `round`，使用服务端广播的加速状态。 |
| `ballot`、`spire` | [投票选片](BRIDGE_PROTOCOL.md#房间投票选片)与[放映路线](BRIDGE_PROTOCOL.md#放映路线)按成员生成状态，不能将一个人的快照复用于其他人。 |
| `coop` | [多人放映地图](BRIDGE_PROTOCOL.md#多人放映地图)单独协商，旧端不收到地图消息，也不参与投票。 |
| `spotlight` | [打光选片](BRIDGE_PROTOCOL.md#打光选片)采用独立握手，服务器维护下一部影片的临时选择，不改片单行序。 |
| `countdown` | [同步开演倒数](#同步开演倒数)仅向协商过该能力的席位发送。 |
| `party` | [中场休息和宾果卡](#中场休息和宾果卡)仅在本场活动期间同步，要求有效的 `sid`。 |
| `spoiler` | [防剧透胶囊](#防剧透胶囊)要求有效的 `sid`，只发给已协商的连接。 |
| `afterglow`、`chain` | [散场盲评与观影接龙](#散场盲评和观影接龙协议-1-可选)只向协商了对应能力的客户端下发。 |

`ballot`、`spire`、`coop`、`spotlight`、`afterglow` 和 `chain` 还要求有效的 `sid`。同一房间同一时刻只能运行投票选片、放映路线、多人地图、打光、接龙中的一项。旧版仍接收常规片单与播放状态。入口取决于客户端版本。

打光使用 `t:"spotlight"`，请求带 `round,op` 和对应动作参数。服务端按参与者分别发送 `spotlight` 状态。若首次快照只有 `spotlight:true`，等待独立状态帧。临时光标、光绘、清除和邀请走 `t:"spotlight_signal"` 的 `signal`，限频丢弃，不存档。服务端只发送选项条目 ID，客户端通过[本机封面接口](BRIDGE_PROTOCOL.md#片单封面)单独取图。

多人地图使用 `t:"coop"`。客户端提交 `op`、`round` 和对应参数，服务端按接收者单独下发 `coop` 状态。首次进房时若房间快照仅含 `coop:true`，须等紧随其后的独立状态帧。绘画、提醒、清除改用服务端下发的 `t:"coop_signal"` 和 `signal` 对象，短暂展示，不写入快照。限流或发送队列拥挤时允许丢弃，客户端不重发。

## 对时

```
C→S  {"t":"ping","c":<客户端时钟>}
S→C  {"t":"pong","c":<原样返回>,"s":<服务器时钟>}
```

offset = s − (c + rtt/2)，取最近 12 次里往返时间最短的一次。

## 播放状态

```
C→S  {"t":"ctl","op":"pause"|"play"|"seek","pos":123.4}
C→S  {"t":"ctl","op":"seek","item":3,"rev":7,"delta":5,"duration":180,"pos":128.4}
C→S  {"t":"ctl","op":"rate","rate":1.5,"item":3,"rev":7,"pos":123.4}
C→S  {"t":"policy","mode":"free|host"}
S→C  {"t":"state","rev":7,"paused":false,"pos":123.4,"rate":1.5,"at":<服务器时钟>,"by":"A","cause":"pause|play|seek|rate|load|snapshot","ref":null}
S→C  {"t":"sync", ...同上..., "lags":{"A":0.0,"B":0.3}}       每秒一次
```

- 播放中的期望位置 = pos + (现在的服务器时间 − at) × rate。旧服务器缺少 rate 时取 1。
- 每个生效的 `ctl` 让 `rev` 加一。客户端发出 `ctl` 后，在收到更新的 `rev` 之前忽略旧的 `sync`。
- `ctl` 可附上 `item` 和 `rev`。服务器丢弃来自旧影片的操作。播放或暂停时若版本已变化，服务器保留最新房间位置。相对跳转提供 `delta` 秒，按可选的 `duration` 截断。绝对跳转与旧服务器仍使用 `pos`。
- 服务器在首个相对跳转后的 150 毫秒内合并不同成员的同向等量请求，按每位成员连续按键中最长的次数推进。此后按成员看到的版本计算，保留两秒记录供延迟到达的请求对齐。反向跳转、绝对定位、切片或其他公共播控会重新计数。
- 房间按服务器时钟及 `rate` 推进，成员报告只计算偏差。本机操作见[播控目标](BRIDGE_PROTOCOL.md#播控目标)。缓冲和更换清晰度只影响当前设备。

### 直播同看（协议 1 可选）

支持直播的服务端在 `welcome` 声明 `live: true`，新版客户端收到后在 `hello` 回传同一能力。没有这个字段时仍按 v1 握手。直播沿用原来的共享网址、站点信任确认、房主权限和放映厅会话。

```jsonl
{"t":"report","item":3,"rev":7,"live":true,"pos":null,"live_offset":5,"ended":false}
{"t":"state","rev":8,"cause":"live","live":true,"paused":false,"pos":0,"rate":1,"at":34.72}
{"t":"sync","rev":8,"cause":"sync","live":true,"paused":false,"pos":0,"rate":1,"at":35.72,"lags":{}}
```

上面的消息只展示相关字段。房间直接识别 B 站公开直播间、Twitch 频道、YouTube 频道的直播页。单条 YouTube 视频即使使用 `/live/ID` 也可能是回放。播放器根据解析结果、实际媒体格式和缓存窗口确认，无须向站点另发探测请求。只有房主或自由控制模式下亲自选片的成员可通过 `report.live` 确认直播，且要求当前 URL、当前版本、已加载并正在同看。已离开同看、等候、缺片、切换中或来自旧连接的报告均不能更改模式。确认后服务端递增一次 `rev` 并发出 `cause: "live"`。切换条目重新判断，不把直播状态写进片单。本机短暂加速消化积压不发送调速命令，公共直播倍速始终为 1。

直播时每个解码器的时间原点可能不同。新客户端忽略公共位置，按各自的直播窗口起播。只共享播放和暂停，拒绝公共跳转和调速，后者返回 `live_control`。服务端不计算时间偏差，不依据断流或片尾报告自动切集。切回点播后恢复原来的房间倍速和对时。聊天、角色动作、激光笔正常沿用当前房间和版本校验。

`live_offset` 是可选的开播窗口相对起点，只接受大于 0.5 且不超过 120 的秒数。它给不认识直播标志的旧客户端提供首次打开提示，不能携带绝对时间戳或其他观众的位置。后续仅向旧客户端回送它自己最近报告的播放时钟，加载和阻塞时跳过无效校正。旧服务端下，新版客户端可自行识别直播。混用时旧版仍可能在长暂停、换台或断流后落后，建议两端和独立服务器一起升级。不同 CDN、分片长度、解码和网络条件仍会影响实际画面偏差。

## 成员报告（客户端每秒一次）

```
C→S  {"t":"report","rev":7,"pos":123.4,"paused":false,"buffering":false,"synced":true,
      "item":3,"loading":null,"file":{"name":"a.mkv","size":123,"dur":1420.5},"noslow":false,"at":<服务器时钟估计>}
C→S  {"t":"ready","ready":true}
S→C  {"t":"members","members":[{"name":"B","ready":true,"item":3,"loading":null,"file":{"name":"a.mkv","size":123,"dur":1420.5},"paused":true,"buffering":false,"synced":true,"noslow":false}],
      "event":{"kind":"join|leave|ready","name":"B","ready":true}|null}
```

只有当前影片、当前版本、3.5 秒内且正在播放的有效报告参与偏差统计。服务器不会用成员位置校正时钟。

桌面客户端通过 `welcome`、`hello` 与房间快照协商 `presence` 和 `shield`。两项均支持，且跟看同一影片时，客户端可在 `report` 带 `shield:true`。服务端仅接受当前条目、当前修订号和有效时限内的布尔真值。成员列表和快照只向支持的接收方附加 `members[].shield:true`，缺省表示关闭。个人回看、缺片、换片、报告过期时清除该标记。房间只传状态，不传缩放、音量或操作指令。

缓冲修正沿用原有消息格式。客户端把采样时刻换算到服务器时钟并写入 `at`。服务端将网络传输时间计入报告年龄，超过 3.5 秒的旧报告也不能触发片尾。没有可用时钟估计的客户端沿用收包时间。切换影片或过期会清理旧播放状态，保留等候、个人观看状态和片尾偏好。

桌面端在 mpv 因缓存等待，或跳转后超过 400 毫秒仍未收到 `playback-restart` 时，上报 `buffering=true`、`synced=false`。此时不统计进度偏差，房间暂停和主动跳转仍生效。恢复后只在本机校准，未确认的用户操作、个人回看和失效的房间时钟不触发自动跳转。

客户端仅在已加载本次同看的影片时上报文件信息与进度。回房等待换片、缺片、等待授权、等候、个人回看和追赶期间，`item`、`file`、`pos` 均为 `null`。文件名取共享片单中的名称（含隐私别名），网页只取公开域名。服务端也从共享片单重建显示名，忽略旧客户端上报的文件名。双端都禁止把路径和播放网址当作补充标题。显式分享网页仍会把播放所需的链接加入房间片单。应同时升级播放器和独立服务端，旧播放器仍可能将上一部影片的地址发送到服务端。

成员报告可带 `view`、`ended`、`auto_next`、`repeat`。真实片尾会立即报告。服务器核对影片、版本和片长后只处理一次，按房主偏好停留末帧或连播。房主在大厅或个人回看时，同看成员也能确认片尾。独立服务端在房主退房后把权限交给最早仍在线的成员，本地建房者关闭服务器仍会结束房间。

## 共享播放列表

条目：

```
{"id":3,"kind":"url","uri":"https://www.bilibili.com/video/BV.../?p=2","title":"...","by":"A"}
{"id":4,"kind":"file","name":"a.mkv","size":123,"dur":1420.5,"by":"B"}
```

`file` 条目只有文件名，不含路径和分隔符。`url` 只允许 http/https。

服务器和本机分别检查文件名。双方都有 `size` 时，同名不同字节数视为两个版本。播放、收藏、回看和还原都按同一规则匹配。只有旧条目缺少大小时才退回名称匹配。大小不符会显示缺片，放入正确版本后可点重新扫描。启用文件名隐私时照旧使用别名，本机最近选过的文件仅用作内存中的查找提示。同名且大小相同的不同内容仍无法区分。

```
C→S  {"t":"pl_add","items":[...],"select":true,"select_index":0}
C→S  {"t":"pl_select","id":3}
C→S  {"t":"pl_remove","id":3}
C→S  {"t":"pl_move","id":3,"to":0}
C→S  {"t":"pl_next","from":3,"loop":false}      只有 from 等于当前项时才生效（多人同时播完只切一次）
C→S  {"t":"pl_prev","from":3,"loop":false}
C→S  {"t":"pl_clear"}
C→S  {"t":"trash","op":"restore|purge|clear","id":3}
S→C  {"t":"trash","items":[{"id":3,"label":"...","kind":"url"}]}
C→S  {"t":"pl_title","id":3,"title":"..."}      只在条目还没有标题时生效
S→C  {"t":"playlist","items":[...],"current":3,"plrev":12,"by":"A","cause":"add|select|remove|move|next|prev|clear|title|played"}
```

换当前项时，服务器把状态重置为"暂停在 0 秒"、所有人设为未准备，**先**发 `playlist` **再**发 `state`（cause=load）。

## 桌面窗口增量（兼容 v1）

- 加入房间后可以在面板等候。房间已有当前影片时，`room_updated.waiting` 表示尚未选择跟播。选择「加入同看」调用 `room.back`，之后按原流程验证来源。已跟播的成员继续同步。房间切换或加载影片时，`loading` 供窗口判断是否需要保持播放尺寸。
- 明确拖到房间片单时，桌面端调用 `room.add`（网址）或 `room.add_files`（本地文件，最多 20 个）。`pl_add` 使用 `queue_only:true` 和 `select:false`，空片单也不自动开播。本地路径只交给本机插件。房间首次播放条目时更新 `played:true`，只表示这间房放过该条目，个人看完与否仍以本机观看历史为准。
- 房间条目的网址由各端单独加载。一般直链的参数值、排序、重复字段及已有百分号编码原样保留。支持的 B站和 YouTube 视频页继续归一化。
- 个人回看同一影片时，桌面端可用同步插件的 `room.catchup` 提交当前房间条目 `id`。用 `room.cancel_catchup` 恢复原倍速并继续自己看，或用 `room.back` 直接同步。本机 `room_updated.catchup` 包含 `active`、`suspended`、`gap`（落后秒数）、`rate`、`eta`（预计追上所需秒数）、`paused`（房间暂停）和 `limited`（可能来不及在片尾前追上），不可用时为 `null`。
- 追赶只在本机执行，沿用自己看的房间上报规则。以房间时钟为准，接近目标时每 100 毫秒采样，误差不超过 0.3 秒后恢复 1× 并回房。换片、断线、房间时钟超过 5 秒未更新或个人进度领先超过容差时退出追赶。服务端无需升级。
- 遇到陌生来源时，本机插件 `room_updated` 的 `untrusted` 提供 `id`、`host`、`label` 和本次 `confirmation`。桌面端通过 `room.trust` 回传 `id`、`host` 和 `confirmation`。仅在当前房间的同一待确认条目及网址仍匹配时加载一次。不会将该域名加入会话白名单。不同成员各自决定。拒绝走 `room.private`，重试走 `room.back`，加载失败时 `failed.id` 对应当前条目。

- 纯排队的 `pl_add` 可带 `queue_only=true`，与 `select=false` 一起使用时，空房间也不自动选第一项。不带该字段沿用旧行为。
- `report` 和 `members` 可包含 `missing`，表示缺少的房间条目编号。个人播放不会报告文件或位置。
- 桌面创建者关闭服务器前可发送 `bye` 通知，收到后停止重连。普通掉线保留重连逻辑。
- Test03 邀请由地址和端口、随机口令、经过网址编码的房间名组成，以空格分隔。接收方兼容 Test02 的两段邀请。旧邀请仍为明文传输，只供可信内网使用。
- 桌面版新邀请的格式为 `YQK4-<mode> <host:port> <code> <room>`，四段由空格分隔。模式为 `lan`、`vpn`、`map` 或 `server`。域名转 IDNA，IPv6 地址用方括号包围。连接码为 32 个随机字节，房间名为 UTF-8，均使用无填充的 Base64URL。邀请只通过本机请求读取，不放入状态广播、聊天或日志。
- `room.create` 允许 在 `mode=map` 时省略 `external`，本机先启动 TCP 监听并加入本地房间。此时单独请求 `invitation` 返回空邀请与 `mapping` 中的本地监听地址、进程名和 PID。外部入口确定后，由创建者在本机调用 `room.set_external`，参数为 `{external}`，生成或更新邀请。无效地址不会覆盖原邀请。变更地址不会重开监听或轮换密钥。监听信息不在房间事件中传播。
- 新邀请连接先完成 TLS 1.3 PSK 握手（固定身份 `yiqikan-room-4`，密钥为连接码解码值），完成验证后才交换 v1 的 JSON 行。新连接不发送旧式密码或 HMAC，认证失败不尝试明文。端口映射需透明转发 TCP，创建者回连本地监听地址，其他人通过邀请中的外部入口连接。
- 本机模式每次开房生成新密钥。独立服务端在相同连接码文件下重启会沿用原密钥，认证范围是整个进程中的房间。服务端可读取房间内消息。隔离不同用户组时须分别配置端口及密钥文件。
- 本机 `plugin.call` 的目标为 `sync`，`room.create` 和 `room.join` 通过异步结果等候进房。其余动作见 `yqk/plugins/room_api.py`。窗口、打包和双实例测试分别在仓库的 `desktop/`、`packaging/` 和 `acceptance/`。

## 同步开演倒数

v0.23.0 沿用协议 1。服务端在 `welcome` 声明 `countdown:true`。客户端在 `hello` 携带同名布尔值和有效 `sid`，以服务端确认的能力为准。旧版成员仍接收标准播放同步。

- 在已就绪并暂停的点播房间中，正在跟播且有控制权的成员可发 `{"t":"countdown","op":"start","item":3,"rev":7}`。服务器核对影片、时钟版本与最近的就绪报告。直播、片尾、中场休息或自动等缓冲时不能开始。
- 服务端发送 `t:"countdown"`，附 `item,rev,id,by,until,remaining_ms`。客户端按服务端单调时钟显示剩余时间，未校时时从收到的毫秒数递减。收到剩余 0 即撤下提示。
- 有控制权的成员可发 `op:"cancel"`，附本轮 `id` 和原 `item,rev`。切换影片、手动播控、发起人离开或转为私看也会中止。三秒到点由服务器再次核验状态，通过后走标准播放流程。客户端不自行起播。

## 中场休息和宾果卡

从 v0.20.0 起，桌面端与服务器通过 `welcome`、`hello` 和 `room` 三次确认 `party:true`。要求有效 `sid` 和当前影片。以下请求里的 `item` 是房间当前片号（整数），`rev` 为本次选片后的有效播放修订号。每条请求最多 2048 字节，拒绝额外字段。连接旧服务器时不发活动请求，旧客户端仍收到常规播放控制。

```
C→S  {"t":"intermission","item":3,"rev":7,"op":"start","kind":"water","minutes":2}
S→C  {"t":"party","item":3,"intermission":{"id":"b0259af830c48d2a","by":"A","kind":"water","total_ms":120000,"remaining_ms":120000},"bingo":null,"bell":null}
C→S  {"t":"intermission","item":3,"rev":8,"op":"back","id":"b0259af830c48d2a"}
S→C  {"t":"party","item":3,"intermission":null,"bingo":null,"bell":"b0259af830c48d2a"}
C→S  {"t":"bingo","item":3,"rev":8,"op":"start","theme":"daily","cells":["迟到","吃饭","等车","下雨","打伞","看猫","散步","追车","拍照"]}
S→C  {"t":"party","item":3,"intermission":null,"bingo":{"id":"91356bdc458b30fe","by":"A","theme":"daily","cells":["迟到","吃饭","等车","下雨","打伞","看猫","散步","追车","拍照"],"players":[{"name":"A","mask":0,"lines":0}]},"bell":null}
C→S  {"t":"bingo","item":3,"rev":8,"op":"mark","id":"91356bdc458b30fe","index":4}
C→S  {"t":"bingo","item":3,"rev":8,"op":"stop","id":"91356bdc458b30fe"}
```

- 服务器为每次活动生成 16 位小写十六进制 `id`，从连接确定 `by`。每房最多一个休息和一局宾果，两者可共存。活动变化时仅向已协商的成员发送 `party` 全量状态。中途进入时，活动帧紧随基本房间快照和成员更新。活动结束对应字段为 `null`。活动只在内存中保存，换片或发起人退出时清除。
- 中场 `kind` 限 `water / food / wc / stretch`，`minutes` 限整数 2、5、10。有控权时沿用房间暂停操作，取消自动等缓冲的续播。无控权时只发状态。本地按剩余毫秒倒数，服务器以单调时钟判定超时。本人 `back` 或到期时仅发一次 `bell`，值为刚结束的休息 ID。未见过对应休息时不响铃。返回后由有控权的人决定何时继续。主动播放、换片和离房取消时不响铃。
- 宾果 `theme` 限 `horror / drama / anime / daily`。`cells` 必须为 9 条不同的 1–16 字单行纯文本，沿用防剧透胶囊的链接、隐私和标记过滤。所有新端成员可开局。`mark` 的 `index` 是按行排列的 0–8 整数，只切换自己的格子。`stop` 仅限发起人或房主。服务端下发 `bingo:{id,by,theme,cells,players:[{name,mask,lines}]}`，位图最低位对应左上角，`lines` 为当前横竖斜完整连线数，范围 0–8。
- 两种发起操作共享令牌桶，每人每秒补 0.3 次（突发 2），全房每秒补 0.5 次（突发 3）。盖章每人每秒 4 次（突发 7），盖章全房广播每秒 16 次（突发 12）。多人集中打卡时，先记录每位成员的盖章，再合并广播最新进度。返回和结束必须匹配当前活动的 ID，不消耗发起额度。

## 防剧透胶囊

仅限当前点播影片。`welcome`、`hello`、房间快照均声明 `spoiler:true` 后才能发。旧服不发请求，旧客户端收不到胶囊。新服拒绝通过普通聊天发送以 `/spoiler` 开头的命令，即使语法有误也不会将其广播。

```
C→S  {"t":"spoiler","item":3,"rev":7,"at":83,"text":"猜猜谁来了"}
S→C  {"t":"spoiler","item":3,"id":"da02c34012bc9803","by":"A","at":83,"text":"猜猜谁来了"}
```

- 服务端校验当前条目，`rev` 必须介于本次选片和当前修订号之间。正文为 1–120 字单行纯文本，拒绝网址、路径、标记和疑似敏感信息。请求每行最多 1,024 字节。每人每秒 1 条、突发 3 条，全房每秒 3 条、突发 6 条。
- `at` 为正数公共秒数或 `null`（本片播完）。相对秒数由发送端先换算成公共时刻。服务端只保留到期条件，按公共进度限制每片最多 30 条待拆胶囊，不加入房间快照，不给晚入房或重连者补发。
- 服务端给协商过的在线连接发送包含正文的独立消息。客户端只在本机内存中保留至多 30 条，先向桌面显示密封状态。本片实播位置扣除打板偏移达到目标，或散场胶囊等到本机片尾后，才把正文交给桌面。私看同一部片仍按自己的进度判断。提前拆封不向房间发送消息。换片、断线或离房均清空。
- 这个功能防止意外剧透。服务端和已协商的客户端程序能读到正文，这套按进度揭晓的机制不提供端到端保密，请勿发送秘密。胶囊不写入普通聊天记录。

## 散场盲评和观影接龙（协议 1 可选）

`welcome` 分别声明 `afterglow:true` 和 `chain:true`。客户端仅回传双方都支持的字段并提供非空 `sid`。未协商的一端继续收原有播放、片单和聊天消息。两项能力独立，不能从其一推断另一项。

1. 初始 `room` 的同名字段为个人可见的状态。若合并后的快照超过单帧容量，字段值可为 `true`，紧随其后发送完整状态帧。在收到并校验状态前禁用对应操作。后续更新用 `{"t":"chain","chain":{…}}` 或 `{"t":"afterglow","afterglow":{…}}`。
2. 写请求使用 `{"t":"afterglow","op":"submit","round":"0123456789abcdef","text":"好看","mood":"love"}` 这样的平铺字段。房间、席位和权限来自当前连接。桌面桥校验并移除本机 `room_session`，在本机处理 `get` 和 `export`。[桌面桥协议](BRIDGE_PROTOCOL.md#散场盲评与观影接龙)列出各操作、阶段和字段。
3. 房主手动开启或服务器确认点播片尾后开评。只向开场席位揭晓短评，其他人只收人数与阶段。服务端可见短评原文。接龙仅允许轮到的成员选取已有条目，若顺序变化发送普通 `playlist`，不改变 `current` 或公共播放时钟。房主离开清空两项活动，房间服务不写盘。

## 放映厅（协议 1 可选）

### 自制形象和按需取图

支持[像素形象](AVATAR.md)的服务端在 `welcome`、`room` 中声明 `art: true`。只有一并协商了 `hall` 和 `art` 的连接可以穿戴自制图或按需取图。`hello` 可先声明 `art: true` 并将 `hall` 设为当前开关值，以后用 `{"t":"hall_sub","enabled":true}` 恢复互动。关闭时发送 `enabled:false`，服务端撤下该成员的穿着并停发动作。

1. 上传者发 `t:look`，其中 `look` 为 `{"kind":"own","hue":0,"art":"…"}`，同层字段 `png` 是 40 KiB 以内规范化 PNG 的标准 Base64。`art` 是 PNG 字节的 SHA-256 摘要前 32 位小写十六进制字符。服务端校验图像及摘要，仅在本房间内存中保留当前穿着的图。
2. 成员表只携带 `look`。同房接收者按需要发 `{"t":"art_get","art":"…"}`。服务端只在有人正在穿这张图时返回 `{"t":"art","art":"…","png":"…"}`，已撤下时 `png` 为 `null`。接收者重验图片、摘要和当前成员，忽略过期响应。
3. 切回基础形象、发 `look:null` 或离房即释放当前穿着。无需安装对方的插件。动作消息、心跳和聊天都不包含图像、路径、作者、配方或插件清单。缺少 `art` 时客户端保留本机形象并兼容原有互动。

### 播放与动作

服务器在 `welcome` 中声明 `hall: true`，支持的客户端才在 `hello` 中回应 `hall: true`。新服务器在 `room` 快照里带有 `hall: true`。旧服务器无此字段时，客户端不发送动作。未声明支持的连接不会收到动作广播。两边都保留原有片单、聊天和播控流程。

```jsonl
{"t":"look","look":{"kind":"cat","hue":28}}
{"t":"act","a":"laugh","at":103.3}
{"t":"act","a":"popcorn","to":"乙","at":104.1}
{"t":"act","a":"point","pts":[[0.52,0.31],[0.54,0.38]],"on":true,"item":3,"rev":9,"at":105.2}
{"t":"act","a":"point","on":false,"item":3,"rev":9,"at":105.3}
```

- `state`、`sync` 和房间快照可带 `ended`。只有服务器确认自然结束并停在末帧时才为 `true`。重播、跳转或换片即清除。手动在最后一帧暂停不会触发。旧版省略此字段时仍以本机播放器为准。
- 形象 `look` 只通过成员表更新。传 `null` 恢复默认。形象标识和动作名均为 1～16 个小写英文字母（保留字 `constructor` 除外），色相是 0～360 的有限数字。未知动作由接收端忽略，禁止当作脚本、路径或资源地址解析。
- 服务端用当前连接确定 `from`，重建消息并带上服务端单调时钟 `at`。可选的 `to` 必须是本房当前成员。房间内支持互动的成员都能看见动作，含发送者。丢弃其他字段，不写聊天、片单或快照。
- 定向动作 `popcorn` 可接力。收到后 6 秒内传给另一名支持互动的成员时，服务器附上 `relay`（2～99）。自己吃、扔给自己和重复发送都不增加接力数。接力只在内存里计算，换片清零，离开或换连接后不继承座位的接力。客户端传来的计数无效。
- 激光笔只传视频内容区域的归一化坐标，左上角为 [0,0]，右下角为 [1,1]。每批 1～12 点，按四位小数传输。松手后 `on:false` 丢弃全部坐标。接收时只在同一房间影片 `item` 和同一播放版本 `rev` 下绘制。切片、快进、等待、缓冲和个人观看期间不展示旧轨迹。
- 动作 `tease` 必须带 `to`，表示正在用红点逗这位成员，发送端约每 1.6 秒一次。不传坐标，接收端在他身边自己画约两秒，不记进散场小票。旧版当作未知动作忽略。
- 每个成员普通动作每秒 2 次，最多连发 3 次。激光笔每秒 16 批，最多连发 4 批，抬笔可独立送出一次。全房每秒最多补充 24 次动作和 60 批坐标的发送额度。网络拥塞时优先保留播控，丢弃积压的互动。已校时的动作超过 2.5 秒、指针超过 1.2 秒会在对应收发环节过期。断线后不补发。
- 复测见 [放映厅联机验收](https://github.com/shui-suan/yiqikan/blob/v0.23.0/acceptance/README.md#放映厅联机验收)。

## 其他

```
C→S  {"t":"chat","text":"..."}            → S→C {"t":"chat","from":"A","text":"..."}
C→S  {"t":"join","room":"r2"}             换房间，服务器回 joined + room 快照
S→C  {"t":"room","room":"r1","members":[...],"items":[...],"current":3,"plrev":12,"state":{...state...}}
```

服务器限制：每个连接每秒 30 条消息（可突发 60 条）；60 秒没有消息就断开；每个房间 50 人；每台服务器 200 个房间；每个播放列表 1000 项；聊天 500 字。

## mpv 脚本 ↔ 伴随程序

- 伴随程序 → main.lua：`script-message-to yiqikan <chat|panel|state> <json>`
- main.lua → 伴随程序：`script-message yiqikan-in <json>`，内容是 `{"cmd":"chat","text":...}` 或 `{"cmd":"key","name":"ready|status|playlist|connect"}`

## 旧版面板（`panel` 插件 ↔ 面板浏览器）

浏览器扩展不走这里，它使用[本机桥协议](BRIDGE_PROTOCOL.md)。没进房间时，面板的 `add` 加进个人待播列表。

伴随程序启动 Edge / Chrome（`--app` 窗口、独立配置目录、`--remote-debugging-port=0`），通过 DevTools 协议：

- `Runtime.addBinding`（名字每次随机，只在名为 `yiqikan` 的隔离 world 里存在）
- `Page.addScriptToEvaluateOnNewDocument`：`panel/inject.js` 注入隔离 world；另有一小段主 world 脚本把 `window.open` 改成在当前窗口打开
- 网站的 JS 看不到隔离 world 里的任何东西

页面 → 伴随程序（`{"cmd": ...}`）：

| 来源 | 允许的命令 |
|---|---|
| 本地面板页（`file://…/panel/index.html`，主 world 用 `postMessage({__yqk:1,msg})` 交给隔离 world 转发） | 全部：`hello chat add select remove move next prev clear toggle_pause seek ready connect disconnect server_start server_stop danmaku_toggle open` |
| 其他网站（只能由注入的工具条发出） | `add`（只能是 http/https 网址）、`open`（只能是 room / bilibili / youtube / comments）、`toolbar_hello`、`browse_hide` |

伴随程序 → 页面：面板页用 `Runtime.evaluate` 调 `window.__yqkRecv(obj)`，`obj.type` 为 `state`（完整状态）、`chatlog`、`chat`、`toast`；
网站上的工具条在隔离 world 里调 `__yqkToolbar({type:"mini", connected, room, count, title, toast?})`。

## 附近房间发现

这是桌面宿主可选能力。房主显式选择局域网或虚拟组网 IPv4 网卡后，每 0.7 秒向 239.255.89.113 的 UDP 47824 端口发送 TTL 1 的组播。JSON 仅允许 `t:"yiqikan.nearby.1"`、`address`、`port`、`room`、`owner`、`version`。最大 768 字节，来源 IPv4 必须匹配。接收方限时被动收听，最多保留 48 个候选项。广播可被仿冒，选房前不要主动连接。

只有房主主动取码后才启用身份 `yiqikan-nearby-1` 对应的独立 TLS 1.3 PSK。加入码是 16 个随机字节的无填充 Base64URL 表示，需私下交给朋友，关房失效。握手成功后仍使用 v1 房间消息。完整邀请与附近加入码彼此独立。没有发现能力的客户端仍可使用完整邀请。参见[附近房间接口](BRIDGE_PROTOCOL.md#附近房间)。
