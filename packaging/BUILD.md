# 构建 Test18

使用合并后的源码目录，或从同一版本导出的源码压缩包。脚本直接读取源码，构建期间不访问 Git 历史或网络。便携包需要预先准备二进制输入。

## 目录

- `scripts/yiqikan/` 存放插件入口、`yiqikan_secure_server.py` 和 `yqk/`。若后端在其他位置，用 `--scripts` 指到含 `main.lua` 的目录。
- `desktop/app/` 存放正式页面。`desktop/host/` 需要 `build.py` 和 `src/`，不需要预编译目录或已安装的播放器。
- `packaging/` 存放本目录全部文件。运行时源码清单见 [backend-files.txt](backend-files.txt)。若新增脚本，需要同步更新清单。
- 仓库根目录存在 `LICENSE` 时会自动随包附带。当前桌面和服务端共用 `VERSION`。构建时会检查说明的版本、服务端文件名、正式页面的脚本和样式清单，并用随包解释器核对 28 款插件都有兼容版本。

## 单独构建插件开发包

在仓库根目录运行 `python -B packaging/build_market_kit.py --out dist`。只需 Python 3.10 及以上版本。产物为 `Yiqikan-Plugin-Kit-API1.zip` 和校验文件。解压后参阅 `docs/MARKET.md` 与 `market/README.md`。构建时在临时目录单独验证九种模板生成、单包检查、重建和历史对照，测试文件不会装入开发包。

## 只构建房间服务端

Python 3.13+，只用标准库。此模式不需要 Windows、外部依赖或 C# 编译器。

~~~sh
python -B packaging/build_desktop.py --server-only
~~~

## Windows x64 便携包及服务端

需要 Python 3.13+、Windows 自带的 .NET Framework 4.x x64 C# 编译器和下面六个依赖。使用独立目录存放它们，不要提交二进制文件。示例使用仓库旁的 `yiqikan-deps`。

| 文件名 | 准备方法 |
|---|---|
| `mpv.exe` | 下载 [shinchiro Windows x64 20261210](https://github.com/shinchiro/mpv-winbuild-cmake/releases/download/20261210/mpv-x86_64-20261210-git-afd386480c.7z)，核对下方压缩包摘要后，只取根目录的 mpv.exe。 |
| `yt-dlp.exe` | Windows x64 独立程序。 |
| `python.zip` | 下载 Python 3.15.1 的 amd64 嵌入版 ZIP，保留压缩格式，改为该文件名。 |
| `Microsoft.Web.WebView2.Core.dll`、`Microsoft.Web.WebView2.WinForms.dll` | 来自同一 WebView2 SDK 的 .NET Framework 目标。 |
| `WebView2Loader.dll` | 同一 SDK 的 x64 原生加载器。 |

版本和上游链接见 [组件清单](THIRD_PARTY.md)。[runtime.sha256](runtime.sha256) 锁定六个构建输入。上游 mpv 的 7z 压缩包 SHA-256 为 `f91b579ecbbf620c7dcd4de100e5a79589fb5ea224e9d2e95c78c792d5eea63a`。哈希不匹配时请先查明原因。若替换构建，需一并复核版权材料、来源、哈希和功能测试。

~~~powershell
python -B packaging/build_desktop.py --deps ..\yiqikan-deps
Get-FileHash .\dist\*.zip -Algorithm SHA256
~~~

为[分组验收](../acceptance/README.md)准备独立目录时，按需选择下面的命令。

~~~powershell
python -B packaging/build_desktop.py --deps ..\yiqikan-deps --out dist/single
python -B packaging/build_desktop.py --deps ..\yiqikan-deps --dual --out dist/dual
~~~

`--dual` 启用独立面板和放映窗。构建器会在便携包的 `desktop.json` 中设置 `"windows": "dual"`。两个版本的文件名相同，使用不同输出目录可同时保留单窗口版和双窗口版。

根目录包含离线像素工坊和安利票根工坊。`tools/managed.json` 记录打包暂存区程序与资源的相对路径和 SHA-256，排除清单自身、媒体、用户数据和备份。联网版在移除两个可下载组件之前生成清单，以便安装后检查。此清单用于发现缺件或文件变化，不能证明发布者身份。参阅[诊断与修复](../docs/DOCTOR.md)。

Test18 使用[播放版本平铺选项](https://mpv.io/manual/master/#options-flatten-editions)暴露多个清晰度，并配置 [libcurl](https://mpv.io/manual/master/#options-curl-enabled) 的连接超时、传输重试和按范围读取。这些配置只写入新便携包。早期 mpv 可能不支持这些选项，请避免只替换 exe 或直接覆盖旧配置。保留原版，解压到独立目录，退出旧客户端后复制所需的本机数据。测试时使用全新的临时目录。

生成的两份 ZIP 和各自的 `.sha256` 默认在 `dist/`，可用 `--out` 指定单独目录。重复运行会替换同名产物。构建会重新编译 C#、生成无声测试片、写入不含个人信息的默认配置。ZIP 时间戳、编译产物和测试片允许变化。请使用本轮生成的校验文件。

## 联网便携版

准备和上面相同的输入。以下命令生成四份附件和对应的 SHA-256 文件。`--online` 的标签只用于命名，本次为 v0.16.0。复现已发布版本请使用对应标签的源码。请使用新的输出目录，以免混入本地完整包。

~~~powershell
python -B tools/build_market.py --check
python -B packaging/build_desktop.py --deps ..\yiqikan-deps --dual --online v0.16.0 --out dist/public
python -B packaging/build_market_kit.py --out dist/public
python -B packaging/build_danmaku_studio.py --out dist/public
~~~

`--online` 只更改桌面压缩包的打包方式，构建时仍然离线。编译时使用本机校验过的 mpv 生成测试片，归档时排除 `mpv.exe` 和 `yt-dlp.exe`。安装脚本、脚本所用的哈希及离线准备方法见 [online](online/)。两个固定版本必须与 `runtime.sha256` 一致。

将联网包解压到全新可写目录，确认已安装 WebView2 Runtime。

- **v0.16.0 联网包**可直接双击 `Yiqikan.exe`。缺少播放器时，点「下载内置播放器」安装 mpv，可取消勾选 yt-dlp。点「选择已有播放器…」会跳过下载。mpv 播放本机文件和直链无需解析器。启动 mpv 时，宿主先校验 `app/yt-dlp.exe`，找不到匹配版本时再检查所选本机 mpv 旁的同名文件。
- **已发布的 v0.13.0 联网包**先运行 `Setup.cmd`。当前源码也保留此脚本。首次按回车选内置 mpv，按编号选本机程序，或按 P 粘贴完整路径。选择本机播放器可跳过 mpv 下载。脚本在所有模式下都会准备 `app/yt-dlp.exe`，先校验已有文件，再下载缺项，哈希不符会停止并保留原件。

[宿主组件管理](../desktop/host/README.md#组件管理)支持可选的 Deno。两种桌面包都只附 `licenses/deno-LICENSE.txt`，无需准备 Deno 二进制文件。离线安装步骤和官方校验文件见[组件清单](THIRD_PARTY.md#可选组件-deno)。升级 Deno 时同步核对清单、许可、[宿主的 ZIP 与程序摘要](../desktop/host/src/ComponentFiles.cs)及[本机桥的程序摘要](../scripts/yiqikan/yqk/components.py)。

浏览器投送按需启用，须在浏览器加载 `tools/extension/` 并登记本机桥，详见[扩展指南](../extension/README.md)。

本机播放器支持 `mpv.exe`、`vlc.exe`、`mpc-hc.exe`、`mpc-hc64.exe`、`mpc-be.exe` 与 `mpc-be64.exe`。内嵌播放和在线片源需要 mpv。自选 mpv 需为 0.38 或更高版本。确认信任后会运行所选 mpv，`Setup.cmd` 检查版本和命令行选项，桌面宿主检查版本和 JSON IPC 通信。其他程序在独立窗口播放本机文件，同看时各方需有匹配的本机文件，进度可能略有偏差。请选本机普通文件，网络路径、链接与重解析点不可用。选项保存在 `data/player.json`，包含 `engine` 和本机绝对路径 `path`，请勿转发运行后的目录。

### Setup.cmd 离线验收

从校验过的构建输入复制 `yt-dlp.exe` 到解压目录的 `app`。退出客户端，在解压目录运行以下命令，检查每步退出码为 0。

~~~powershell
# 将示例路径换成已核实来源的本地程序。此命令会运行所指定的 mpv。
.\Setup.cmd --no-pause --trust-player "C:\Program Files\mpv\mpv.exe"
# 沿用已保存的选项，首次没有设置时默认准备内置 mpv。
.\Setup.cmd --no-pause
# 先将固定版本的 mpv.exe 复制到 app，再改用内置 mpv。
.\Setup.cmd --no-pause --bundled
~~~

前两步无需 `app/mpv.exe`。切回内置版时，脚本仅在所有组件校验通过后移除已识别的播放器设置。检查 `data` 中的片单和历史没有变化。使用本机 mpv 启动客户端时，确认仍通过 `--config-dir` 加载本包的 `app/portable_config`，且 `--script-opts-append=yiqikan-desktop=yes` 保留原有脚本参数。用测试片验证播放和同看，检查本机 mpv 自己的配置未变。

在源码根目录运行 `python -B -m unittest discover -s tests -p test_setup_engines.py` 可离线测试。若将环境变量 `YIQIKAN_TEST_MPV` 设为固定版本 `mpv.exe` 的绝对路径，还会在哈希校验通过后实际运行兼容性检测。

## 发布前检查

1. 核对项目许可证、第三方组件和对应源码提供方式。请勿将运行过的目录重新压缩。
2. 分别解压两份全新桌面包，跑通「打开测试片 → 建房 → 加入 → 分享 → 暂停和跳转 → 退房」。
3. 在接收端测试一条可信的公开直链，先拒绝再回房授权。确认来源提示、重试及片单隔离。
4. 独立服务端在单独的空目录中测试。首次运行生成的密钥不得随包上传。
5. 复核[市场索引](../docs/MARKET.md)及历史版本。源码进入 `main` 后，将 GitHub 上的 `market/index.v3.json` 与随包索引逐字节比对，再用干净的客户端手动刷新、安装和回退。同时确认 `market/index.v2.json` 可被 v0.11.0 读取，`market/index.json` 仍可被 v0.8.0 读取。若 GitHub 尚无新索引，客户端仍可使用随包目录。
