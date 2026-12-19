# Test14 窗口宿主接口

基线 e5cd381，分支 feature/test14-host。旧字段不变，新字段缺失时按旧行为处理。

## 一、已经可用（本分支）

### 窗口大小只听用户的

- 播放器大小只在用户拖边框松手时记下（WM_EXITSIZEMOVE），存在数据目录的 `window.json`，重开沿用。收起、贴边被挤小、换屏缩放都不会改它。
- 面板高度：用户拖过面板边框以后一直用用户的高度，`window.compact` 里的 `height` 不再生效。没拖过时，`height` 是默认值（仍限 360–700）。
- 无边框面板最下面留了一条约 4 px 的窄边，鼠标放上去就能拖高度。页面想自己画拖动条，按下时调 `window.panel_resize {edge:"bottom"|"top"}`，和 `window.panel_move` 用法一样。
- `window.layout_reset` 清掉记下的大小，恢复默认 1280×800 和页面给的面板高度。
- `window.state` 新增 `role`（单窗口时为 `"combined"`）、`docked`（单窗口时为 `"none"`）、`player_visible`、`panel_height`（逻辑像素）、`panel_height_fixed`（用户拖过为 true）。
- `desktop.log` 记录每次窗口尺寸变化和原因，例如 `window 收起: 1280x800 -> 360x416 (面板)`、`window 用户拖动`、`window 换屏缩放 144 dpi`、`window 最大化`、`window 系统`。画面尺寸变化记为 `video <原因>: 旧 -> 新 at x,y`。页面可以在 `window.video` 里带上可选的 `reason` 字符串，日志就写这个原因，不带就写「页面布局」。

### 拖放插入位置

- `window.drop {mode, to?}`：`to` 是零基插入位置，宿主原样转给 `room.add_files {files, to}` 或 `queue.add {items, to}`。播放模式下第一个文件直接播放，其余从 `to` 开始插入。不带 `to` 时加到末尾。现在的后端会忽略 `to`。

## 二、双窗口

第 1 步已经可用，在 `desktop.json` 里写 `"windows": "dual"` 打开，默认仍是单窗口。已经做到：两个窗口共用一条本机桥连接，左右挂载，空闲时只显示面板，拖动任一窗口另一个都跟着走，最大化时给面板让出一边，最小化两窗一起，面板最小化期间开播不会被抢回来。第 2 步（拖动分离和挂载的落点预览、跨屏、记住布局、自定义拖动类型挖空画面）还没做。

**对页面的要求（双窗口时）：**

- 只有面板页发的 `window.compact` 有效，放映窗页发的会被忽略。面板页要按单窗口的同一套规则判断「现在该不该显示画面」，再把结果发出来：`on: true` 隐藏放映窗，`on: false` 露出放映窗。不能因为自己是 panel 就固定发 `on: true`。
- 面板页发的 `window.video` 会被忽略，`window.snapshot` 返回 `NO_VIDEO`。
- `window.gesture`、`window.pointer`、`window.drag`、`window.key` 只推给放映窗页。本机桥的推送和 `window.state` 两边都会收到，其中 `window.state` 的 `role` 按页面分别给出，另外带 `player_visible`。
- 放映窗不在任务栏单独出现，永远叠在面板上面。点放映窗标题栏的最小化，两个窗口一起最小化。点关闭，或从任何一边发 `window.close`，都会退出程序。

### 结构

- 一个宿主进程，两个顶层窗口：放映窗（player）和面板窗（panel）。两边加载同一个页面，地址带 `?role=player` 或 `?role=panel`。`window.state.role` 也会给出同样的值。单窗口时为 `combined`，即现在的布局，过渡期间页面三种都要兼容。
- 宿主只连一次 bridge。两个窗口发的请求都转给它，回复只发给发请求的窗口，事件广播给两个窗口。两边看到的状态完全相同，页面不需要在窗口之间互相传消息。
- 面板窗：片单、成员、聊天、设置、回收站、评论。放映窗：画面、控制条、通知槽，不放侧栏。

### 挂载与分离

- `window.state.docked`：`"right"`、`"left"` 或 `"none"`（分离）。挂载时面板贴在放映窗外侧，高度等于放映窗，跟着一起移动、最小化、还原。分离后各自记位置。
- 拖面板标题区照旧调 `window.panel_move`。拖出 12 px 就分离；拖动中靠近放映窗左右边缘 24 px 以内，宿主显示半透明的落点预览，松手即挂载。不做屏幕边缘自动唤出。
- `window.panel_dock {side:"right"|"left"|"none"}` 给菜单用，直接挂载或分离。
- 空闲时只显示面板窗。开播时显示放映窗：挂载状态贴着面板出现，分离状态回到上次位置。收起只是隐藏放映窗，面板不动，不会出现「先收后放」。
- `window.compact {on}` 在双窗口里就是隐藏或显示放映窗，`height` 被忽略。
- 最大化放映窗时，挂载的面板占屏幕一侧，放映窗用剩下的宽度。全屏时隐藏面板，退出后恢复。
- 任务栏和 Alt+Tab 只显示一个「一起看」。`window.close` 从哪边调都会退出整个程序。`window.minimize` 在挂载时两窗一起最小化。

### 跨窗口拖动片单条目

- 页面在 dragstart 时写入自定义类型 `application/x-yiqikan-item`，值是 JSON：`{"scope":"room"|"queue"|"history","id":...}`。只放 id，不放路径或标题。
- 同一窗口内，以及面板窗到放映窗之间，都走普通的 HTML5 拖放。两个窗口都是本进程里的 WebView2，Chromium 会把自定义类型一起带过去（宿主第 2 步实测确认，不行就改由宿主中转，页面写法不变）。宿主看到这个类型拖到画面上时，会像拖文件一样把画面挖空（`window.drag {active:true}`），网页就能收到 drop。
- 落点由页面的 `ui.resolveDropTarget` 判断，再调对应的请求（`room.share`、`room.collect {id,to}`、`queue.move` 等）。宿主不需要转发条目，所以没有 `window.drag_item`。

### 宿主分两步交付

1. 已完成：两个窗口共用一条 bridge 连接，左右挂载（`window.panel_dock`），空闲时只显示面板。
2. 待做：拖动分离和挂载、落点预览、跨屏和缩放、记住布局、接受自定义拖动类型。
