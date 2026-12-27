# Test14 协作接口

> **历史归档 · Test14**　本文保留当时的版本与操作。当前用法请看[文档导航](README.md)和[使用指南](GUIDE.md)。

基线 e5cd381。窗口宿主和平台解析在 feature/test14-host，桌面 UI 在 feature/test14-ui，同步、片单、桥接与客户端在 integration/test14。新字段缺失时沿用旧行为。

## 页面与插件

- room.state 增加 control_mode（free、host）、is_host、can_control、owner、playback.rate、trash_count。成员 status 支持 waiting、ready、watching、buffering、loading、catching_up、away、missing、idle。
- 通过 sync 的 plugin.call 调 room.control_mode {mode:"host"|"free"}，仅房主可切换。锁定后依然可以推荐、个人回看、聊天。房主离开时顺延给最早仍在线的成员。
- control.seek {pos,mode:"absolute"|"relative",scope:"room"|"personal"}。省略 scope 时同看且有权限走公共，其他走个人。个人拖动、Shift 拖动、长按均只控制本机。control.rate {rate,scope:"personal"|"room"} 默认个人，房间倍速 0.25–2，个人倍速 0.25–4。control.pause、control.play、control.toggle_pause 沿用原接口。
- room.catchup {id}、room.wait_sync {id}、room.cancel_catchup、room.back、room.pause_wait。catchup 有 direction:"behind"|"ahead"、gap（正秒数）、active、waiting、rate、eta、paused、suspended、limited。等待时本机暂停，不暂停全房。公共倍速达到追赶上限时可立即同步。
- 偏好通过 client.request("window.preferences",{end:"stay"|"compact"|"next",follow:"ready"|"always"|"manual"}) 保存到本地并下发，默认 stay、ready。界面读取 localStorage 的 yqk.end 和 yqk.follow，切换时请求保存。只有 compact 在真实片尾收起；中间 loading、断线、切片不缩窗。双窗口角色优先按宿主契约，兼容 combined。

## 片单

- 个人片单的 `queue.list`、快照、`queue.updated` 和个人回收站条目提供布尔字段 `played`。播放器已就绪并且实际开始个人播放时，将这一条 ID 标为已播。暂停载入、缓冲和房间接管不计入。关闭观看历史时不新增标记。已播状态随片单条目一起移入或移出回收站。
- 房间片单独立使用服务端的 `played`。仅选片未开播时仍为未播放。显示分组时优先展示当前项，拖动排序仍须根据原始片单顺序计算插入下标。不要按片名或观看历史的 `done` 猜测播放状态。

- ui.resolveDropTarget(x,y) 返回 {mode:"play"|"queue"|"room",index?}，没有落到明确房间目标时走个人。client 转换为 to（零基），window.drop {mode,to?} 由宿主把 to 原样传给 queue.add 或 room.add_files。room.add、room.share、room.collect {id,to?} 均支持插入。room.move {id,to} 和 queue.move {id,to} 按移动完成后的零基下标。
- 个人 trash.list、trash.restore、trash.purge、trash.clear 由 client 映射到 queue.trash.*，刷新触发 trash.updated。房间走 room.trash_list、room.trash_restore、room.trash_purge、room.trash_clear，事件 room.trash。list 支持 offset、limit，响应 {items,total}。删除和恢复用原条目 id（移除也返回 trash_id），批量清空有二次确认。房间恢复以服务器广播为准。页面用文本展示 label 或 title，不取本地路径。
- 个人删除保留 30 天。房间删除保留至房间销毁或上限淘汰。只有房主可永久删除或清空房间回收站。恢复不换片，永久删除仅删除片单记录。
- 拖动个人条目到房间片单调用 room.share {id,play_now:false,to?}，只加入不切片。拖动房间条目到个人片单用 room.collect {id,to?}。房间内只有实际开始播放才标记 played。
- 窗口按宿主提供的 role（combined、player、panel）分工。面板使用 window.panel_move 和 window.panel_dock {side:"right"|"left"|"none"}。房间连播听房主的 end 偏好，其他人的 compact 设置只控制自己的窗口。
