# 一起看浏览器扩展

在 Windows 的 Chrome 或 Edge 中打开一起看侧边栏，选择「加入我的片单」或「加入房间片单」。两种操作都保留网页和播放器当前的播放状态，即使房间片单为空，也不会自动开播。

支持 B 站 BV / av 视频、分 P、番剧、数字直播间，YouTube 视频、Shorts、直播和 Twitch 频道、回放。只有点击「选集」才读取公开分集列表。使用浏览器投送功能时，扩展和本机组件需要分别安装。

## 在 Chrome / Edge 中加载与登记

1. 打开 `chrome://extensions/`（Edge 为 `edge://extensions/`），开启右上角**开发者模式**。
2. 点「加载已解压的扩展程序」，选择便携版的 `tools\extension` 或源码中的 [extension](./) 文件夹。默认扩展 ID 为 `pjmkapoakjbehbmjiaifijhhhklkblna`，由 [manifest.json](manifest.json) 内的密钥确定。
3. 按使用的播放器选择以下一种登记方式。登记后点浏览器工具栏中的「一起看」，打开侧边栏。如已打开，请点「重连」。

### 桌面便携版

支持[组件管理](../desktop/host/README.md#组件管理)的桌面宿主可在用户明确同意后登记本机桥。登记仅作用于当前 Windows 用户，仍需按上面的步骤在浏览器中加载扩展。未提供登记入口的版本可以使用下列命令。

在包含 `Yiqikan.exe` 和 `desktop.json` 的便携版根目录打开 PowerShell，运行以下命令。仅在希望关联浏览器时执行。

```powershell
.\app\python\python.exe -I -B -X utf8 .\app\portable_config\scripts\yiqikan\register_host.py --desktop .
```

这会更新当前用户的 Chrome 和 Edge 本机桥登记。扩展使用这份便携版的 Python 和默认 `data` 目录，不会合并其他安装的片单。若有多个版本，只有最后一次登记的目标生效。移动安装目录后需要重新登记。请先启动一起看并加入房间，刷新侧边栏后再投送到房间。

取消当前用户的一起看本机桥登记时，在相同位置运行以下命令。个人资料与浏览器扩展保持原样。

```powershell
.\app\python\python.exe -I -B -X utf8 .\app\portable_config\scripts\yiqikan\register_host.py --remove
```

### 独立 mpv 脚本版

请先按 [mpv 脚本指南](../docs/mpv-plugin.md)完成脚本安装。如果 `install.bat` 已完成登记，可直接打开侧边栏测试。手动登记时，先进入 mpv 安装目录下的 `portable_config\scripts\yiqikan`，再运行下面的命令。它会在 `%LOCALAPPDATA%\yiqikan` 写入启动文件，并在当前用户的 Chrome 和 Edge 注册表中登记 `com.yiqikan.bridge`，无需管理员权限。

```powershell
python register_host.py
```

如需指定其他扩展 ID 可加 `--ext <扩展ID>`，取消登记运行 `python register_host.py --remove`。

## 投送与选集

1. **保存当前视频**。打开公开播放页，核对侧边栏中的视频标识和分 P，点「加入我的片单」。也可在当前页右键选择加入稍后看，或按 `Alt+Shift+Q`。点播视频会优先记下可读取的网页进度，其次使用链接中的起播时间。直播间仅保存公开页面。查看和入队都不会启动播放器。
2. **分享给房间**。先在一起看中加入房间，核对侧边栏显示的房间名，再点「加入房间片单」。房间收到的是用视频编号、直播间号或频道名重建的播放页，网页标题、起播时间和跟踪参数留在本机。成功提示表示已提交，最终结果以房间片单为准。断线、退出或换房后，旧请求不会补发或转存至个人片单。
3. **手动选集**。打开 B 站分 P、番剧、合集、系列，或带有公开 `PL…` 列表编号的 YouTube 播放页或列表页，点「选集」。勾选单集或全选，再选择片单。每次最多预览 200 集，按原列表顺序加入，个人片单会跳过已有项。预览 10 分钟后失效，播放器重启或房间连接改变后请重新选集。需安装本机组件。YouTube 列表还需受支持的随包 `yt-dlp.exe`。
4. **立即播放**。明确点「立即播放」或按 `Alt+Shift+P` 时才会尝试接管播放。播放器确认加载成功后，扩展才会尝试暂停对应的网页视频。若来源不在信任列表中，请先核对域名再确认。

### 粘贴分享文案

在「我的片单」粘贴一个网址、BV 号或带标题的分享文案。核对输入框下的识别结果，再点「入队」或「即播」。粘贴时只在扩展内识别，不联网、不加入房间。每次只处理一条链接。b23.tv 短链只用于个人操作，播放时仍需核对不受信任的目标域名。

| 输入示例 | 识别结果 |
| --- | --- |
| 安利 BV17Ky6zqETA?p=3。 | B 站第 3 P |
| 番剧 bilibili.com/bangumi/play/ep123 | B 站单集 |
| 直播 live.bilibili.com/h5/123 | B 站 123 号直播间 |
| 短片 youtube.com/shorts/abcdefghijk?t=45 | YouTube 单条视频，个人起点为 45 秒 |
| 直播 youtube.com/@sample/live | YouTube 频道直播 |
| 直播 twitch.tv/Sample_Channel | Twitch 频道直播 |
| 回放 twitch.tv/videos/123456?t=2m | Twitch 回放，个人起点为 2 分钟 |

YouTube 的 /live/视频编号 也可能指向回放。扩展按视频编号投送，实际直播状态由播放器判断。Twitch 未加入默认信任列表，首次播放时请核对提示中的域名。

### 隐私与故障排查

扩展不读取浏览器 Cookie、请求头或网页中的播放流地址，不常驻注入脚本。单页投送只使用可识别的平台页面标识。其他网址仍可手动粘贴到个人片单，或在链接上右键收藏。通用网址可能包含完整查询参数，请先核对，不要粘贴私密链接。仅凭网页地址无法判断视频的实际可见性，请只分享有权分享的内容。依赖登录、地区限制或私有权限的内容可能无法解析或播放。

如果连不上，请确认本机组件已登记、扩展 ID 一致、安装目录未移动。使用旧版组件时，请同步更新扩展和播放器。日志位于便携版的 `data\native_host.log` 或独立脚本版的 `%LOCALAPPDATA%\yiqikan\native_host.log`。请勿上传包含私人路径或链接的完整日志。

## 开发与测试

- [background.js](background.js) 管理右键菜单、快捷键、Native Messaging 连接和暂存队列。扩展不向网页常驻注入按钮。用户主动操作后，扩展才通过 `activeTab` 定位网页视频。
- [pages.js](pages.js) 提取公开播放页和列表标识，[protocol.js](protocol.js) 处理本机桥请求和网址中的起播时间。单页个人投送使用 `queue.add` 并关闭 `select`。房间投送使用 `browser.room.add {url,room_session}`，原生宿主校验公开播放页后提交 `room.add` 并关闭 `play`。
- [sidepanel.js](sidepanel.js) 管理手动勾选。`browser.series.resolve` 与 `browser.series.page` 使用独立的临时预览。`browser.series.add` 仅接受预览令牌、序号和目标，房间另需原会话标识。
- 仅在本机组件缺失时，个人单页收藏会暂存在浏览器中。恢复连接后按 `client_item_id` 分批迁移，只清理已成功迁移的条目。每批或每页最多 50 项，按 UTF-8 编码后的大小分批，目标上限为 48 KiB，硬上限为 64 KiB。

在源码根目录运行以下测试，无需登记或启动播放器。真实 Edge 环境的验证步骤见[测试说明](../tests/README.md)。

```powershell
node --test acceptance/bridge.test.mjs acceptance/browser-send.test.mjs
python -B -X utf8 tests/test_browser_send.py
python -B -X utf8 tests/test_native_host.py --standby-only
python -B -X utf8 tests/test_register_host.py
```
