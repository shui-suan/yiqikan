# 一起看 · 弹幕工坊

想直接使用预设，在一起看的插件市场选择「离线导入」，打开 [双行弹幕](双行弹幕.yqk.json) 或 [客厅大字](客厅大字.yqk.json)。两款预设只申请调整本机弹幕样式的权限。使用步骤见[使用说明](使用说明.txt)。

想自己制作，在 Edge 或 Chrome 中直接打开[弹幕工坊.html](弹幕工坊.html)。插画、示意弹幕和导出逻辑都在这个文件中，不依赖本地服务器。工坊不读取视频、个人片单或聊天记录，也不访问网络。播放器开启内置 B 站弹幕后，会在播放对应视频时向 B 站请求弹幕。

## 文件兼容性

- 播放器只导入符合[声明式插件规范](../../docs/MARKET.md)的 `.yqk.json`。网页中的脚本只用于浏览器本地预览和导出，导出的文件只包含清单与样式数值。
- 两个随附预设沿用本地版 `local-lab.duo` 和 `local-lab.sofa` 的 1.0.0 版清单。若已经安装，无需重复导入。请勿直接修改已分发的同一版本。
- 工坊导出的自制预设使用独立标识。相同名称和参数会重复生成相同标识，修改任意一项即可另存一款。若需要调整已安装预设，可直接在市场详情里改参数。

## 测试和打包

在仓库根目录运行以下命令。打包与插件轻测只需 Python 3.10 或更新版本的标准库。

~~~powershell
python -B -X utf8 tools/danmaku-studio/tests/check_presets.py
python -B -X utf8 packaging/build_danmaku_studio.py --out dist
~~~

打包脚本会解压到临时目录，使用当前源码的市场接口和独立测试存档验证安装、重读、互斥、撤权、卸载以及 ASS 实际排版。通过后生成 `Yiqikan-Danmaku-Studio.zip` 和 `.zip.sha256`。压缩包只带两个预设、网页、使用说明和[项目许可证](../../LICENSE)。

如已安装 Node.js、Microsoft Edge 且本地可加载 `playwright-core`，可以加做浏览器验收。

~~~powershell
python -B -X utf8 packaging/build_danmaku_studio.py --out dist --check-ui
~~~

该步骤在无头浏览器内打开解压后的网页，拦截网络请求，覆盖深浅模式、窄屏、滚动预览、非法名称和数值边界，并验证导出物能导入、轨道数与预览一致。两类测试都不启动播放器。
