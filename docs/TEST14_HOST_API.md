# Test14 窗口宿主接口

> **历史归档 · Test14**　本文保留当时的版本与操作。当前用法请看[文档导航](README.md)和[使用指南](GUIDE.md)。

基线 e5cd381，分支 feature/test14-host。旧字段不变，新字段缺失时按旧行为处理。

## 一、已经可用（本分支）

### 窗口大小只听用户的

- 播放器大小只在用户拖边框松手时记下（WM_EXITSIZEMOVE），存在数据目录的 `window.json`，重开沿用。收起、贴边被挤小、换屏缩放都不会改它。
- 面板高度：用户拖过面板边框以后一直用用户的高度，`window.compact` 里的 `height` 不再生效。没拖过时，`height` 是默认值（仍限 360–700）。
- 无边框面板最下面留了一条约 4 px 的窄边，鼠标放上去就能拖高度。页面想自己画拖动条，按下时调 `window.panel_resize {edge:"bottom"|"top"}`，和 `window.panel_move` 用法一样。
- `window.layout_reset` 清掉记下的大小，恢复默认 1280×800 和页面给的面板高度。
- `window.state` 新增 `role`（单窗口时为 `"combined"`）、`docked`（单窗口时为 `"none"`）、`player_visible`、`panel_height`（逻辑像素）、`panel_height_fixed`（用户拖过为 true）。
- 右键菜单：输入框里只有撤销、重做、剪切、复制、粘贴、全选和表情，选中的文字只有复制，别处不弹菜单。后退、刷新、另存为、打印等浏览器项都去掉了（`--debug` 时多一个「检查」）。页面不用自己做右键菜单；如果页面拦了 `contextmenu`，系统菜单就不会出来。
- `desktop.log` 记录每次窗口尺寸变化和原因，例如 `window 收起: 1280x800 -> 360x416 (面板)`、`window 用户拖动`、`window 换屏缩放 144 dpi`、`window 最大化`、`window 系统`。画面尺寸变化记为 `video <原因>: 旧 -> 新 at x,y`。页面可以在 `window.video` 里带上可选的 `reason` 字符串，日志就写这个原因，不带就写「页面布局」。

### 拖放插入位置

- `window.drop {mode, to?}`：`to` 是零基插入位置，宿主原样转给 `room.add_files {files, to}` 或 `queue.add {items, to}`。播放模式下第一个文件直接播放，其余从 `to` 开始插入。不带 `to` 时加到末尾。现在的后端会忽略 `to`。

单窗口下，正式播放界面点标题栏 × 或按 Alt+F4 会暂停本机并回到选片面板。面板上的 × 和针对整个应用的系统退出请求仍可退出程序。

## 二、双窗口

在 `desktop.json` 里写 `"windows": "dual"` 打开，默认仍是单窗口。下面列的宿主功能都已经实现，并有自动测试覆盖。只有一项还没验证：用真鼠标在两个窗口之间拖片单条目。

**对页面的要求（双窗口时）：**

- 只有面板页发的 `window.compact` 有效，放映窗页发的会被忽略。面板页要按单窗口的同一套规则判断「现在该不该显示画面」，再把结果发出来：`on: true` 隐藏放映窗，`on: false` 露出放映窗。不能因为自己是 panel 就固定发 `on: true`。
- 面板页发的 `window.video` 会被忽略，`window.snapshot` 返回 `NO_VIDEO`。
- `window.gesture`、`window.pointer`、`window.drag`、`window.key` 只推给放映窗页。本机桥的推送和 `window.state` 两边都会收到，其中 `window.state` 的 `role` 按页面分别给出，另外带 `player_visible`。
- 放映窗不在任务栏单独出现，永远叠在面板上面。点放映窗标题栏的最小化，两个窗口一起最小化。放映窗的关闭按钮、Alt+F4 和 `window.close` 只隐藏放映窗并暂停个人播放。宿主发 `window.player_closed` 让面板回到选片状态，保留房间。面板的关闭按钮退出整个程序。

### 结构

- 一个宿主进程，两个顶层窗口：放映窗（player）和面板窗（panel）。两边加载同一个页面，地址带 `?role=player` 或 `?role=panel`。`window.state.role` 也会给出同样的值。单窗口时为 `combined`，即现在的布局，过渡期间页面三种都要兼容。
- 宿主只连一次 bridge。两个窗口发的请求都转给它，回复只发给发请求的窗口，事件广播给两个窗口。两边看到的状态完全相同，页面不需要在窗口之间互相传消息。
- 面板窗：片单、成员、聊天、设置、回收站、评论。放映窗：画面、控制条、通知槽，不放侧栏。

### 挂载与分离

- `window.state.docked`：`"right"`、`"left"` 或 `"none"`（分离）。挂载时面板贴在放映窗看得见的边上，高度等于放映窗。拖放映窗时面板跟着走，两个窗口一起最小化和还原。
- 拖面板标题区照旧调 `window.panel_move`。拖出 12 px 就分离，放映窗不动；没拖够就松手，面板弹回原位。拖动中靠近放映窗左右边缘 24 px 以内（上下有重叠），宿主显示半透明的落点预览，松手即挂上。放映窗最大化时面板拖不开。不做屏幕边缘自动唤出。
- 程序挪动面板时（例如换屏缩放），挂载状态下面板会自动贴回放映窗。
- `window.panel_dock {side:"right"|"left"|"none"}` 给菜单用，直接挂载或分离。
- `window.panel_visible {on?}` 收起或展开面板窗，给放映窗的「收起 / 展开侧边栏」用（Test15 入口位于画面侧边），不带 `on` 就是切换。返回 `window.state`，两边页面的 `window.state` 都带 `panel_visible`（单窗口时恒为 true）。面板收起时放映窗临时自己占任务栏和 Alt+Tab，最大化会占满整个屏幕，`window.minimize` 只最小化放映窗。放映窗没露出来时不能收起面板；放映窗要隐藏时（关闭按钮、`window.compact`、片尾自动收起）宿主先把面板放回来，两个窗口不会同时看不见。面板收起状态不存盘，重开时面板照常显示。
- 空闲时只显示面板窗。开播时显示放映窗：挂载状态贴着面板出现，分离状态回到上次位置。收起只是隐藏放映窗，面板不动，不会出现「先收后放」。
- `window.compact {on}` 在双窗口里就是隐藏或显示放映窗，`height` 被忽略。
- 最大化放映窗时，挂载的面板占屏幕一侧，放映窗用剩下的宽度。全屏时放映窗盖住所在的屏幕，面板如果在别的屏幕上，照常显示。
- 任务栏和 Alt+Tab 只显示一个「一起看」。面板发 `window.close` 退出整个程序，发 `window.compact` 隐藏放映窗时保留原播放状态。`window.minimize` 让两个窗口一起最小化。
- 挂在哪边、面板位置、分离时放映窗的位置都存进 `window.json`，重开时沿用。位置已经不在任何屏幕上时回到默认位置。

### 跨窗口拖动片单条目

- 页面在 dragstart 时写入自定义类型 `application/x-yiqikan-item`，值是 JSON：`{"scope":"room"|"queue"|"history","id":...}`。只放 id，不放路径或标题。
- 同一窗口内，以及面板窗到放映窗之间，都走普通的 HTML5 拖放。两个窗口都是本进程里的 WebView2，Chromium 会把自定义类型放在「Chromium Web Custom MIME Data Format」里一起带过去。宿主看到这个格式拖到画面上时，会像拖文件一样把画面挖空（`window.drag {active:true}`），网页就能收到 drop。
- 落点由页面的 `ui.resolveDropTarget` 判断，再调对应的请求（`room.share`、`room.collect {id,to}`、`queue.move` 等）。宿主不需要转发条目，所以没有 `window.drag_item`。

### 进度

1. 已完成：两个窗口共用一条 bridge 连接，左右挂载（`window.panel_dock`），空闲时只显示面板。
2. 已完成：拖动分离和挂回、落点预览、换屏缩放后自动贴回、记住布局，画面接受自定义拖动类型。
3. 待验证：用真鼠标从面板窗拖片单条目到放映窗画面上。
