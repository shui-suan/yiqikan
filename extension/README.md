# yiqikan 浏览器扩展（第一批 MVP）

适用于 **Chrome / Edge（Manifest V3）**，实现 [BRIDGE_PROTOCOL.md](../docs/BRIDGE_PROTOCOL.md) 第一批 `OPEN / QUEUE / STATE` 闭环。

## 原则与边界
- **零常驻网页脚本**：不向 B站 / YouTube 注入任何按钮，**100% 保留网页原左键、中键行为**。
- **开侧边栏不自动启 `mpv`**：打开侧边栏只进入 `standby` 待机态查看/管理本机个人片单，仅点击播放（`open` / `queue.select`）时才按需唤醒 `mpv`。
- **精准单目标暂停与加载确认**：仅在用户显式触发时通过 `activeTab` 定位单个主 `<video>` 并缓存弱引用，**必须等 `mpv` 确认 `file-loaded`（返回 `status: "loaded"`）后才暂停该唯一视频**，失败则保留原网页播放。
- **独立进度与白名单安全**：在 URL 被后端 `media.py` 规范化前独立提取 `start_pos`；保留 `trusted_domains` 白名单，陌生域名首次播放弹出确认条，确认后带 `trust_once: true` 重试。
- **单机队列动态分页与幂等迁移**：收发两端均按**实际 UTF-8 字节数（≤ 48 KB 安全预算，硬上限 64 KB，单批/单页 ≤ 50 条）**动态分批/分页；未装桥时先暂存浏览器，装桥后单飞按 `client_item_id` 幂等迁移，且只清除已成功迁移的 ID，不丢迁移期间新增项。

## 文件说明
- `manifest.json`：Manifest V3 清单（右键菜单、侧边栏、快捷键、Native Messaging）。
- `protocol.js`：协议 v1 请求信封封装与 URL 时间参数解析（`extractStartPosFromUrl`）。
- `background.js`：Native Messaging 通道管理、右键与快捷键响应、离线队列自动回迁。
- `sidepanel.html / sidepanel.css / sidepanel.js`：「放映厅」深色侧边栏，负责 `OPEN / QUEUE / STATE` 展示与控制。

## 在 Chrome / Edge 中加载与登记
1. 打开 `chrome://extensions/`（Edge 为 `edge://extensions/`），开启右上角**开发者模式**。
2. 点击**加载已解压的扩展程序**，选择本 `extension` 目录（`manifest.json` 已内置固定 `key`，扩展 ID 固定为 `pjmkapoakjbehbmjiaifijhhhklkblna`）。
3. 在 `scripts\yiqikan` 目录下运行登记脚本（自动写入 `%LOCALAPPDATA%\yiqikan` 并在 Chrome / Edge 的当前用户注册表登记 `com.yiqikan.bridge`，无需管理员权限）：

```powershell
python register_host.py
```

如需指定其他扩展 ID 可加 `--ext <扩展ID>`，取消登记运行 `python register_host.py --remove`。
