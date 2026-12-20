# 一起看浏览器扩展

在 Windows 上把 Chrome 或 Edge 中的视频送到 mpv 播放，或先加入个人待播列表。扩展使用 Manifest V3，通过[本机桥](../docs/BRIDGE_PROTOCOL.md)和播放器通信。

请先按 [mpv 脚本指南](../docs/mpv-plugin.md)完成脚本安装。只使用[桌面便携版](../README.md)时，无需加载扩展或登记本机组件。

## 在 Chrome / Edge 中加载与登记

1. 打开 `chrome://extensions/`（Edge 为 `edge://extensions/`），开启右上角**开发者模式**。
2. 点「加载已解压的扩展程序」，选择源码中的 [extension](./) 文件夹。默认扩展 ID 为 `pjmkapoakjbehbmjiaifijhhhklkblna`，由 [manifest.json](manifest.json) 内的密钥确定。
3. 如果 `install.bat` 已完成登记，可直接打开侧边栏测试。手动登记时，先进入 mpv 安装目录下的 `portable_config\scripts\yiqikan`，再运行下面的命令。它会在 `%LOCALAPPDATA%\yiqikan` 写入启动文件，并在当前用户的 Chrome 和 Edge 注册表中登记 `com.yiqikan.bridge`，无需管理员权限。

```powershell
python register_host.py
```

如需指定其他扩展 ID 可加 `--ext <扩展ID>`，取消登记运行 `python register_host.py --remove`。

## 确认连接

1. 打开扩展侧边栏，查看个人片单。仅查看列表时，播放器会保持待机。
2. 在有视频的公开页面上用右键菜单加入待播列表，确认侧边栏出现新条目。浏览器仍可继续播放。
3. 选择播放。扩展收到 mpv 加载成功的确认后才会尝试暂停对应的网页视频。若来源不在信任列表中，先核对域名再确认。

如果连不上，请确认已安装脚本、浏览器中显示的扩展 ID 与登记时一致。登记脚本会记录本机组件的位置，移动 mpv 文件夹后请在新位置重新登记。排查时可以检查 `%LOCALAPPDATA%\yiqikan\native_host.log`，请勿上传包含私人路径或链接的完整日志。

## 开发与测试

- [background.js](background.js) 管理右键菜单、快捷键、Native Messaging 连接和暂存队列。扩展不向网页常驻注入按钮。用户主动操作后，扩展才通过 `activeTab` 定位网页视频。
- [protocol.js](protocol.js) 处理本机桥请求和网址中的起播时间。陌生域名需要单次确认。
- [sidepanel.js](sidepanel.js) 管理侧边栏交互。未连接本机桥时，待播项先保存在浏览器中。恢复连接后按 `client_item_id` 分批迁移，只清理已成功迁移的条目。每批或每页最多 50 项，按 UTF-8 编码后的大小分批，目标上限为 48 KiB，硬上限为 64 KiB。

用 Node.js 24 在源码根目录运行 `node --test acceptance/bridge.test.mjs`，检查排队、站点确认、加载结果和暂存迁移。真实 Edge 环境的验证步骤见[测试说明](../tests/README.md)。
