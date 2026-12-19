# 构建 Test14

使用合并后的源码目录，或从同一版本导出的源码压缩包。脚本直接读取源码，构建期间不访问 Git 历史或网络。便携包需要预先准备二进制输入。

## 目录

- `scripts/yiqikan/` 存放插件入口、`yiqikan_secure_server.py` 和 `yqk/`。若后端在其他位置，用 `--scripts` 指到含 `main.lua` 的目录。
- `desktop/app/` 存放正式页面。`desktop/host/` 需要 `build.py` 和 `src/`，不需要预编译目录或已安装的播放器。
- `packaging/` 存放本目录全部文件。运行时源码清单见 [backend-files.txt](backend-files.txt)。若新增脚本，需要同步更新清单。
- 仓库根目录存在 `LICENSE` 时会自动随包附带。桌面和服务端的版本号独立。

## 只构建房间服务端

Python 3.13+，只用标准库。此模式不需要 Windows、外部依赖或 C# 编译器。

~~~sh
python -B packaging/build_desktop.py --server-only
~~~

## Windows x64 便携包及服务端

需要 Python 3.13+、Windows 自带的 .NET Framework 4.x x64 C# 编译器和下面六个依赖。使用独立目录存放它们，不要提交二进制文件。示例使用仓库旁的 `yiqikan-deps`。

| 文件名 | 准备方法 |
|---|---|
| `mpv.exe` | 使用已核对来源的 Windows x64 构建。当前锁定 Test14 使用的版本，支持 libx264 和 lavfi testsrc。 |
| `yt-dlp.exe` | Windows x64 独立程序。 |
| `python.zip` | 下载 Python 3.15.1 的 amd64 嵌入版 ZIP，保留压缩格式，改为该文件名。 |
| `Microsoft.Web.WebView2.Core.dll`、`Microsoft.Web.WebView2.WinForms.dll` | 来自同一 WebView2 SDK 的 .NET Framework 目标。 |
| `WebView2Loader.dll` | 同一 SDK 的 x64 原生加载器。 |

版本和上游链接见 [组件清单](THIRD_PARTY.md)。[runtime.sha256](runtime.sha256) 锁定六个构建输入。当前没有提供完整的公共依赖镜像，尤其是 mpv 构建来源仍需确认。哈希不匹配时请先查明原因。若替换构建，需一并复核版权材料、来源、哈希和功能测试。

~~~powershell
python -B packaging/build_desktop.py --deps ..\yiqikan-deps
Get-FileHash .\dist\*.zip -Algorithm SHA256
~~~

测试独立面板和放映窗时，加 `--dual --out dist/dual`。构建器会在便携包的 `desktop.json` 中设置 `"windows": "dual"`。两个版本的文件名相同，使用不同输出目录可同时保留单窗口版和双窗口版。

生成的两份 ZIP 和各自的 `.sha256` 默认在 `dist/`，可用 `--out` 指定单独目录。重复运行会替换同名产物。构建会重新编译 C#、生成无声测试片、写入不含个人信息的默认配置。ZIP 时间戳、编译产物和测试片允许变化。请使用本轮生成的校验文件。

## 发布前检查

1. 核对项目许可证、第三方组件和对应源码提供方式。请勿将运行过的目录重新压缩。
2. 分别解压两份全新桌面包，跑通「打开测试片 → 建房 → 加入 → 分享 → 暂停和跳转 → 退房」。
3. 在接收端测试一条可信的公开直链，先拒绝再回房授权。确认来源提示、重试及片单隔离。
4. 独立服务端在单独的空目录中测试。首次运行生成的密钥不得随包上传。
