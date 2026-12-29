# 一起看本机资料备份与恢复

升级、换电脑或重装前，先关闭所有一起看窗口、关联播放器和浏览器侧边栏。操作结束前不要重开。备份和回滚包都是**未加密的私密 ZIP 文件**，可能包含完整本机路径、带签名参数的播放网址、私有片库的站点别名和根地址、观看记录、昵称、票夹剧照、短评和书签备注。请存到自己控制的加密磁盘，勿公开分享、上传工单或提交到仓库。

## 便携版

双击 `tools\备份个人资料.cmd` 即可备份。默认使用本安装目录的 `data`，不读取其他安装目录。若在 `desktop.json` 中改过数据目录，请改用命令行，在子命令后加 `--data-dir` 指定实际目录。

本节命令都在便携包根目录（含 `Yiqikan.exe`）的 PowerShell 中执行。以下命令与双击备份脚本效果相同。

```powershell
.\app\python\python.exe -I -B .\tools\backup_profile.py backup
```

成功时 `ok` 为 `true`，`archive` 指向 `data\backups\yiqikan-profile-日期-时间-随机值.zip`。也可直接指定一个**尚不存在**的输出文件。重装前请把备份保存在安装目录之外。

```powershell
.\app\python\python.exe -I -B .\tools\backup_profile.py backup "$HOME\一起看备份.zip"
```

在目标安装目录先预览同一份备份。如果用的是默认备份，请把以下两条命令中的 `$HOME\一起看备份.zip` 换成实际 ZIP 路径。预览不创建目录、锁文件或回滚包，不运行播放器，不读取媒体文件。

```powershell
.\app\python\python.exe -I -B .\tools\backup_profile.py preview "$HOME\一起看备份.zip"
```

核对 `data_dir` 和 `actions`。其中 `create` 表示新建，`replace` 表示整份替换，`unchanged` 表示跳过，`remove` 仅在回滚时表示移除上次新建的文件。片单、书签和历史按文件替换，**不会逐条合并**。普通备份中未列出的文件保持原样。

确认后执行恢复。缺少完整的 `--confirm` 参数时拒绝写入。可追加 `--sha256` 和预览返回的 64 个十六进制字符组成的摘要，防止预览后选错或换掉备份。

```powershell
.\app\python\python.exe -I -B .\tools\backup_profile.py restore "$HOME\一起看备份.zip" --confirm
```

如有改动，工具会先在目标 `data\backups` 写入并校验 `yiqikan-rollback-*.zip`。输出中的 `rollback` 是完整路径，没有改动时为 `null`。要撤销恢复，先用 `preview` 核对该回滚包，再对同一回滚包执行 `restore --confirm`。如果上次写入的文件已有变化，回滚会中止以保护后续修改。每次写入使用同目录临时文件逐份替换，异常时尝试撤销已完成的写入。断电或进程被强行终止仍可能留下部分更新，请保留备份和回滚包，先检查恢复结果。

## 源码版与自定义目录

源码版在项目根目录用 `python -I -B tools/backup_profile.py`，子命令相同。默认使用 `YQK_RUNTIME_DIR` 指定的目录。未设置时，Windows 使用 `%LOCALAPPDATA%\yiqikan`，其他系统使用 `$XDG_STATE_HOME/yiqikan` 或 `~/.local/state/yiqikan`。下面的命令只预览恢复到当前目录下的 `data` 会有哪些变化。

```powershell
python -I -B tools/backup_profile.py preview "$HOME\一起看备份.zip" --data-dir ".\data"
```

## 范围与校验

| 数据 | 备份范围 |
|---|---|
| 个人片单 | `queue.json`，含分组、标签、当前条目和回收站。原有回收站过期规则仍生效 |
| 观看历史和书签 | `history.json`、`bookmarks.json`，含进度、备注和高能标记 |
| 观影票夹 | `diary.json` 及票根明确引用的 `diary-posters/*.jpg`。含同看昵称、短评和剧照，不包含原片 |
| WebDAV 常用站点 | `library-sites.json`，只含别名、根地址、允许私网和允许明文 HTTP 两项选择。登录账号和密码不迁移 |
| 市场 | `market/installed.json`，含本机已安装的声明式插件、形象、授权、开关、覆盖设置和旧版本记录 |
| 内置插件和昵称 | `plugins.json`、`plugins/sync/profile.json`、`plugins/danmaku/settings.json` |
| 本剧片头与片尾 | `series-memory.json`，仅含最多 400 组本机系列摘要及片头、片尾秒数。换机后若本机视频目录变化，需要重新设置。 |
| 窗口、解码与轨道 | `window.json`、`playback-preferences.json`、`track-preferences.json`，含布局、更新检查偏好、硬件解码模式、快进和后退步长、私看提示已读标记、影院拟音开关与音量、语言和单片轨道记忆（含副字幕选择、音频延迟）。换电脑后请按新设备的解码能力复核模式。 |
| 播放器选择 | 从 `player.json` 只读取引擎名称写入清单。无配置时记作 `bundled`。恢复保留目标机当前选择，不导入或执行程序路径。需要切换时请在目标机运行“选择播放器.cmd”重新确认 |

不打包登录文件、Cookie、WebView 浏览数据、运行令牌、日志、缓存、市场索引、配置脚本、程序、视频或字幕文件。片单和历史保留原地址，换机后若路径或网址失效，需要重新定位媒体。仅存于浏览器内的偏好不会随本机资料迁移。

工具只接受自身生成的第 1 版存储型 ZIP。请勿解压再压缩。总文件上限 24 MiB，片单和历史各 16 MiB，书签与票夹索引各 2 MiB，市场设置 1 MiB，常用站点 128 KiB，其他可恢复设置每份 64 KiB。拒绝额外条目、重复条目、路径穿越、压缩或加密条目、链接、目录重解析点、超限数据、不兼容版本、未知设置字段及校验失败的记录。校验包含每份 JSON 的结构、ZIP 的 CRC 和清单中的 SHA-256。摘要只能发现损坏或变化，无法证明来源。**仅恢复自己保管的可信备份。**

运行登记仍有实例、其他进程持有写锁、源文件或待替换文件损坏时，命令会停止并返回非零退出码。请核对目录、退出所有实例、检查剩余磁盘空间，保留原文件后再处理。不要直接删除正在使用的锁或运行登记。

## 迁移票夹与剧照

最多 500 张剧照，单张上限 32 KiB，合计最多 15.625 MiB，仍受整个 ZIP 的 24 MiB 限制。只接受与票夹索引匹配的 JPEG，拒绝附带 APP、EXIF 或注释的图片。备份跳过未关联文件。缺图仍可保留票根，损坏或超限的图片会令备份停止。请用新版工具处理带剧照的备份。

预览时可核对 `files` 中 `diary.json` 项的 `posters`、`poster_bytes` 与顶层 `poster_actions` 统计，无图时省略。恢复不会删除备份未列出的旧剧照。请先确认无需回滚，再用[离线体检](DOCTOR.md#清理未关联剧照)核对和清理。删除票根不会改写已生成的备份包。

## 迁移 WebDAV 常用站点

用新版工具预览和恢复。旧备份中没有 `library-sites.json` 时，目标机现有站点保持原样。有此项时会整份恢复，保存了空列表的备份也会替换原列表。可通过 `files` 中的 `items` 核对数量。输出不列出别名或地址。旧版工具可能拒绝包含新文件的备份，退回旧版请使用升级前保存的备份。

站点最多 32 个。每项只能含 `alias`、`url` 和布尔值 `allow_private`、`allow_http`。别名不区分大小写，长度上限为 32，根地址上限为 2048，均按 UTF-16 代码单元计算。请填 HTTPS 目录地址。HTTP 需要单独允许。地址不得含用户信息、查询参数、片段或歧义路径。不要在别名或目录名中填写密钥。遇到重复字段、重名、额外登录字段或无效地址，工具会停止整次操作，保留原件。

备份、预览和恢复均不连接片库。恢复后请在桌面窗口核对地址和两项许可，尤其是新网络中的私网地址和明文 HTTP，再按需重新输入登录信息。若体检报告站点文件异常，请退出所有实例，先把原件另存到私密位置，再从可信备份恢复到空目录核对。
