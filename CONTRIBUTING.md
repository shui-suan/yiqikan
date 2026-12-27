# 参与一起看

[项目首页](README.md) · [English quick start](README_EN.md) · [文档导航](docs/README.md) · [使用指南](docs/GUIDE.md) · [安全问题](SECURITY.md)

第一次参与，可以复现一个问题、补充一段安装说明，或和朋友用两台电脑试一次同步播放。做这些事都不用先编译桌面版。

## 提供可复现的反馈

先在 [Issues](https://github.com/shui-suan/yiqikan/issues) 搜索相似现象。已有记录时，可以补充不同环境下的结果。也可以[报告新问题或提出建议](https://github.com/shui-suan/yiqikan/issues/new/choose)。

- 写清系统和软件版本、操作步骤、预期结果和实际现象。能用随包的 `media/SyncCheck.mkv` 复现时，请直接注明。
- 同看问题请写出连接方式、两端版本、谁执行了操作和另一端看到了什么。使用独立服务端时也请注明服务端版本。
- 涉及隐私泄露或未经授权的访问时，请按[安全指南](SECURITY.md)私下报告。普通反馈中的截图和日志也要遮住整行邀请、连接码、私人地址、本机路径、聊天内容和网址里的凭证。

例如，下面这段描述能帮助其他人在相同条件下复测。请用你自己观察到的结果替换示例。

> 两台电脑都是 Windows 11 x64，客户端均为 v0.13.0，使用内置 mpv，通过局域网同看测试片。房主在第 20 秒暂停，预期两端都暂停。房主画面停下，朋友一端继续播放。重复 3 次，出现 1 次。

## 从源码开始

以下示例使用 Git 和 Python 3.13 或更高版本。准备提交拉取请求（PR）时，可先 Fork 项目，将第一行换成自己仓库的地址。分支名按实际改动选择。

```sh
git clone https://github.com/shui-suan/yiqikan.git
cd yiqikan
git switch -c fix/queue-history
python -B -X utf8 acceptance/test_privacy.py
```

最后一条命令仅使用 Python 标准库和临时数据，检查待机、播放、加载失败、搜索与回收站、桌面本机显示和浏览器订阅之间的隐私边界。输出 `OK` 即通过。无需安装 mpv 或登记浏览器扩展。

## 代码从哪里看

| 想改什么 | 代码入口 |
| --- | --- |
| 窗口、原生文件框、应用更新、组件安装 | [C# 宿主](desktop/host/README.md)接收 `window.*`。下载、校验和备份在宿主侧完成。 |
| 桌面交互 | [界面](desktop/app/ui/)通过 [client.js](desktop/app/client.js) 调用宿主或本机桥。`desktop/app/ui/preview.html` 提供模拟场景。 |
| 多播放器、音画工具与字幕 | [播放器适配](scripts/yiqikan/yqk/player_adapter.py)、[播放工具](scripts/yiqikan/yqk/playback_tools.py)、[字幕](scripts/yiqikan/yqk/subtitles.py)、[轨道记忆](scripts/yiqikan/yqk/track_preferences.py)。先检查 `player.capabilities`。 |
| 片单、分享与直播 | [个人片单](scripts/yiqikan/yqk/queue_store.py)、[选集](scripts/yiqikan/yqk/series.py)、[公开片单](scripts/yiqikan/yqk/public_list.py)、[直播](scripts/yiqikan/yqk/live.py)。 |
| 房间与异步陪看 | [同步插件](scripts/yiqikan/yqk/plugins/sync.py)、[服务端](scripts/yiqikan/yqk/server.py)、[投票](scripts/yiqikan/yqk/ballot.py)、[路线](scripts/yiqikan/yqk/spire_map.py)、[盲评与接龙](scripts/yiqikan/yqk/social.py)、[陪看票](scripts/yiqikan/yqk/replay_format.py)。 |
| 其他入口 | [独立 mpv 脚本](scripts/yiqikan/main.lua)启动[伴随程序](scripts/yiqikan/yiqikan_companion.py)。[浏览器扩展](extension/)经[本机转发器](scripts/yiqikan/native_host.py)连接。[加密独立服务](scripts/yiqikan/yiqikan_secure_server.py)可单独部署。 |
| 插件与离线工坊 | 从[九类模板](market/templates/)和[市场校验器](scripts/yiqikan/yqk/market/schema.py)开始。参见[像素工坊](tools/avatar_studio.html)和[安利票根工坊](tools/replay_studio.html)。 |
| 诊断与迁移 | [只读诊断及降级](docs/DOCTOR.md)、[资料备份及还原](docs/PROFILE_BACKUP.md)。 |

## 提交前的离线检查

[Windows CI](.github/workflows/ci.yml) 在拉取请求、推送到 main 或手动触发时运行。准备好 Git、Python 3.13 至 3.15 和 Node.js 24 后，可以在本地 PowerShell 里执行相同的检查。检查只使用标准库、仓库文件和本机回环通信，无需播放器、浏览器配置、npm 安装或在线片源。

```powershell
python -B -X utf8 tools/check_repo.py
python -B -X utf8 tests/test_check_repo.py
node --test acceptance/bridge.test.mjs acceptance/browser-send.test.mjs
python -B -X utf8 tests/test_native_host.py --standby-only
python -B -X utf8 packaging/build_market_kit.py --out "$env:TEMP/yiqikan-plugin-kit"
python -B -X utf8 acceptance/verify.py core market
```

[仓库检查](tools/check_repo.py)默认检查 Git 跟踪文件中的站内链接、章节锚点和常见敏感内容。新增文件尚未暂存时可加 `--include-untracked`。报错只给文件、位置和类别。外部链接的可用性、截图内容和误入提交历史的敏感信息仍需人工复核。

## 按改动选择检查

以下命令均从仓库根目录运行。

| 改动范围 | 先读什么 | 可以先做的检查 |
| --- | --- | --- |
| 播放、片单与本机控制 | [本机桥协议](docs/BRIDGE_PROTOCOL.md) | `python -B -X utf8 tests/test_bridge.py` |
| 外部播放器和播放工具 | [播放功能与兼容](docs/BRIDGE_PROTOCOL.md#播放功能与兼容) | `python -B -X utf8 tests/test_player_adapter.py` 与 `python -B -X utf8 tests/test_playback_tools.py` |
| 选集与本机导入 | [个人片单](docs/BRIDGE_PROTOCOL.md#桌面多集与个人片单) | `python -B -X utf8 tests/test_series_queue.py` 与 `python -B -X utf8 tests/test_local_inputs.py` |
| 宿主更新与组件 | [宿主说明](desktop/host/README.md) | 在 Windows 运行 `python -B -X utf8 desktop/host/tests/test_update_worker.py` 和 `python -B -X utf8 desktop/host/tests/test_component_files.py` |
| 房间同步与重连 | [房间协议](docs/PROTOCOL.md) | `python -B -X utf8 tests/test_integration.py` |
| 房间状态与隐私 | [同步插件](scripts/yiqikan/yqk/plugins/sync.py) | `python -B -X utf8 tests/test_room_reports.py` |
| 路线、陪看票和社交活动 | [放映路线](docs/BRIDGE_PROTOCOL.md#放映路线) | `python -B -X utf8 tests/test_spire_map.py`、`python -B -X utf8 tests/test_replay_format.py`、`python -B -X utf8 tests/test_social.py` |
| 市场插件与索引 | [插件开发指南](docs/MARKET.md) | `python -B -X utf8 tools/build_market.py --check` |
| 桌面布局与样式 | [桌面界面说明](desktop/app/ui/README.md) | 在本地预览中切换演示场景 |
| 扩展与片单交互 | [浏览器扩展](extension/README.md) | 用 Node.js 24 运行 `node --test acceptance/bridge.test.mjs acceptance/browser-send.test.mjs` |
| 打包脚本与随包说明 | [构建指南](packaging/BUILD.md) | `python -B -X utf8 tests/test_packaging.py` |
| 文档与下载链接 | [版本发布页](https://github.com/shui-suan/yiqikan/releases) | 对照附件名与界面文字，预览 Markdown，核对相对链接和中英文步骤 |

涉及组件安装、写注册表、升级、还原或存档迁移的检查，请在隔离目录或测试账户运行。确认取消、联网失败和回滚不会影响日用程序与资料。

房间集成测试使用本机服务端和模拟播放器。页面预览使用模拟数据。真实播放、跨机同步和双窗口操作需要单独验证。

- 新增随包后端脚本时，请核对 [backend-files.txt](packaging/backend-files.txt)。
- 更新已发布的市场插件时，保留旧版本，增加新版本并按[开发指南](docs/MARKET.md)重新生成索引。`--check` 只校验，不写文件。
- 文档内容变更时，请更新[文档导航](docs/README.md)，保留历史发布页引用的原文件及路径。避免给独立开发包增加包内不存在的相对链接。
- 扩大检查范围时，可查阅[单项测试](tests/README.md)和[分组验收](acceptance/README.md)。例如，`python -B -X utf8 acceptance/verify.py core` 可以检查后端核心功能，无需桌面安装包。

## 提交拉取请求

1. 尽量让一个 PR 解决一个具体问题。修复缺陷时，能补上一个稳定复现旧问题的测试最有帮助。命令、界面或协议有变化时，请同步更新对应说明。
2. 用 `git diff --check` 和 `git status --short` 核对文件。排除本机配置、日志、个人片单、密钥、媒体、依赖和构建产物。
3. 将提交推送到自己的 Fork，向 `shui-suan/yiqikan` 的 `main` 发起 PR。说明改动原因、验证方法、结果和未测场景。有关联 Issue 时附上链接，界面改动可附脱敏截图。
