# 声明式插件开发指南 · API 1

[使用说明](../market/README.md) · [像素形象制作](AVATAR.md) · [离线工坊](../tools/avatar_studio.html) · [示例和历史版本](../market/packages/) · [校验器](../scripts/yiqikan/yqk/market/schema.py) · [索引工具](../tools/build_market.py)

## 做一个可安装的插件

下面是一份完整的本地休息提醒。保存为 UTF-8 文件 `studio.hourly.yqk.json`，在插件市场选择「离线导入」。开发时可把 `minutes` 改为 1，在实际播放中验证。修改已安装的包时要同时提高版本号，也可先卸载测试版。

```json
{
  "schema": 1,
  "id": "studio.hourly",
  "version": "1.0.0",
  "name": "整点休息",
  "author": "Studio",
  "description": "每累计看一小时，提醒起身休息。",
  "changes": "第一版",
  "api": { "min": 1, "max": 1 },
  "kind": "break",
  "permissions": ["playback.clock", "ui.notice"],
  "defaults": { "minutes": 60 }
}
```

也可复制[休息提醒](../market/templates/break.yqk.json)、[弹幕预设](../market/templates/danmaku.yqk.json)、[斜切进度条](../market/templates/seekbar.yqk.json)、[波浪进度条](../market/templates/wavebar.yqk.json)、[主题配色](../market/templates/theme.yqk.json)、[画面](../market/templates/video.yqk.json)、[音效](../market/templates/audio.yqk.json)、[字幕](../market/templates/subtitle.yqk.json)或[形象](../market/templates/avatar.yqk.json)模板。预设只定义元数据、类型和数字参数。形象包另附一张静态 PNG。宿主不接受 JavaScript、Python、Lua、表达式、外部资源、命令、回调、自定义 HTML 或 CSS。插件无权访问片单、用户身份、视频标题、聊天、播放器文件和网络。旧版 Python 内置插件仍使用原有的可信注册表。

### 字段

| 字段 | 规则 |
| --- | --- |
| `schema` | 必须为整数 1。以下字段全部必填。仅当 `kind` 为 `avatar` 时，还必须提供顶层字段 `png`。 |
| `id` | `author.plugin`，两个片段都以小写字母开头，后续仅小写字母、数字或连字符，分别为 2–24、2–31 个字符。不要使用其他人的命名空间。 |
| `version` | 3 段以点号分隔的 0–9999 整数，无多余前导零。按数字比较，如 1.10.0 高于 1.9.0。 |
| `name`、`author` | 非空纯文本，分别最多 40、48 个字符。相同插件不同版本必须保持作者和类型一致。 |
| `description`、`changes` | 分别最多 240 个字符的非空纯文本。禁止尖括号、换行、不可见控制字符等。 |
| `api` | `min` 和 `max` 均为 1–9999 的整数，包含两端。客户端优先展示最新兼容版本，不兼容时禁用安装。 |
| `kind`、`permissions`、`defaults` | 严格按下表成套填写。权限缺失、重复或额外申请都会被拒绝。 |

| 类型 | 权限 | 可调参数（含范围两端） |
| --- | --- | --- |
| `break` | `playback.clock` 和 `ui.notice` | `minutes` 为 1–180 的整数 |
| `danmaku` | `danmaku.style` | `size` 为 20–80 的整数，`duration` 为 4–20 秒，`area` 和 `opacity` 均为 0.1–1 的比例 |
| `seekbar` | `ui.seekbar` | 必须同时提供「斜切进度条」中的六个有限数字 |
| `wavebar` | `ui.seekbar` | 必须同时提供「波浪进度条」中的七个有限数字 |
| `theme` | `ui.theme` | 仅调整本机界面配色，必须同时提供「主题配色」中的四个有限数字 |
| `video` | `video.color` | `brightness`、`contrast`、`saturation`、`gamma` 均为 −30 至 30 的整数 |
| `audio` | `audio.filter` | `compression` 0–1，`voice` −4–4 dB，`bass` −6–6 dB，`ceiling` −12–0 dBFS |
| `subtitle` | `subtitle.style` | `size` 为 24–72 的整数，`outline` 0–5，`position` 75–100，`background` 0–1 |
| `avatar` | `hall.avatar` | `defaults` 为空对象，`png` 为规范化透明 PNG 的 Base64。可同时启用多套，须在本机确认穿上才用于放映厅。见[形象规范](AVATAR.md)和 [JSON Schema](../market/avatar.schema.json) |

### 斜切进度条

| 字段 | 范围 | 用途 |
| --- | --- | --- |
| `hue` | 0–360 度 | 主进度条色相 |
| `mine` | 0–360 度 | 个人回看进度条色相 |
| `tint` | 0–1 | 0 跟随主题，1 使用插件色相，中间值混合两者 |
| `height` | 4–10 像素 | 鼠标靠近或拖动时的展开高度 |
| `slant` | 0–45 度 | 两端斜切角度 |
| `trail` | 0–1.5 秒 | 跳转残影时长，0 关闭残影 |

例如[猎人血条](../market/packages/yiqikan.hunter/1.0.0.yqk.json)采用绿金双色，[斜切进度条](../market/packages/yiqikan.slant/1.0.0.yqk.json)跟随主题。播放器绘制图形，插件无法读取时间、跳转或改变房间控权。撤权、停用或卸载后恢复默认。系统启用减少动态效果时跳过残影动画。

### 波浪进度条

参考[荒野血条](../market/packages/yiqikan.wilds/1.0.0.yqk.json)。在 `kind` 中写 `wavebar`，在 `permissions` 中只填 `["ui.seekbar"]`。下表七项均写在 `defaults` 中，比例按小数填写。播放器绘制波形，插件只提供参数。

| 字段 | 范围 | 荒野血条默认值 | 用途 |
| --- | --- | --- | --- |
| `hue` | 0–360 度 | 146 | 主进度色相 |
| `mine` | 0–360 度 | 48 | 个人回看色相 |
| `tint` | 0–1 | 1 | 配色强度，0 跟随主题，1 使用插件色相 |
| `sway` | 0–1 | 0.95 | 起伏幅度，0 为平直线 |
| `speed` | 0.2–2.5 倍 | 1 | 波浪流动速度，视频播放速度保持不变 |
| `tangle` | 0–1 | 0.6 | 缭乱程度，值越高，交织的细线越多 |
| `trail` | 0–1.5 秒 | 1 | 跳转残影时长，0 关闭残影 |

两类进度条都只在本机生效，可以同时安装，一次只能启用一款。切换时保留各自的参数和授权，已启用的主题继续生效。波浪在播放时起伏，暂停后逐渐静止。系统启用减少动态效果时，进度位置仍会更新，波形保持静止。

波浪插件应使用独立标识。已发布的 `seekbar` 插件不能改为 `wavebar`，也不能混入波浪参数。`wavebar` 中加入 `height` 或 `slant` 同样会导致校验失败。

### 主题配色

| 字段 | 范围 | 用途 |
| --- | --- | --- |
| `hue` | 0–360 度 | 主色的色相，用于按钮、选中状态等 |
| `vivid` | 0–1 | 主色的鲜艳程度，0 最淡 |
| `base` | 0–360 度 | 界面底色的色相 |
| `wash` | 0–1 | 底色浓度，0 保留默认底色 |

四项都可填 0，不能省略。界面以百分比显示的数值在清单中用比例表示。例如将 `defaults` 设为 `{"hue": 240, "vivid": 0.8, "base": 0, "wash": 0}`，即可改变主色并保留默认底色。播放器根据当前深浅模式计算明度。主题和进度条各自授权，可同时生效，即使两者都有 `hue` 也要分别保存。

插件市场的「外观」页把主题、进度条和弹幕各排成一组，每组同时只用一款。每一格直接用插件的参数画出来，所以 `defaults` 就是别人看到的第一印象。第三方主题和随包的排在一起。一组超过 7 款时先收起一部分，正在用的和装过的始终露在外面。

### 音效和字幕预设

[音效模板](../market/templates/audio.yqk.json)和[字幕模板](../market/templates/subtitle.yqk.json)各有四个必填数字。两类预设可以同时用，同类只启用一款。它们只改变本机播放，不会把片名、轨道或参数传给房间。需要支持相应类型的播放器，v0.12.0 会跳过这五款新插件。

- 音效按顺序处理低频（110 Hz）、人声频段（2.2 kHz）、动态压缩和峰值限制。`compression=0` 跳过压缩，仍保留峰值限制。`ceiling` 限定这组滤镜的信号峰值，播放器音量和系统音量仍会影响实际响度。夜间可从「深夜轻音」开始。其他两款是「人声清晰」和「影院低音」。
- 字幕适用于外挂和内封的普通文字主字幕，支持 SubRip、WebVTT、mov_text、text 和 LRC。`position` 越小，字幕越靠上。`background=0` 使用描边和阴影，非零时使用相应不透明度的黑色底框。可对照「清晰描边」和「大字衬底」两个例子。
- 保留 ASS、SSA、图形字幕及未知格式的原样式。弹幕占用主轨时不套用字幕预设，作为副轨时保留弹幕样式。用户另开独立副字幕时暂停两轨的美化，避免误改第二路字幕。
- 参数只能是有限数字。播放器在本机生成固定格式的滤镜和颜色，拒绝脚本、路径、任意滤镜命令和额外字段。停用或卸载音效只移除本插件的滤镜。字幕设置只对当前影片生效，停用时还原该片之前的样式，保留期间手动改动的选项。后台控制进程重连同一个 mpv 时，使用该进程内暂存的滤镜标识和样式记录恢复，不写入影片或 mpv 配置文件。

### 画面色彩预设

[画面模板](../market/templates/video.yqk.json)提供四个必填偏移量，依次控制亮度、对比度、饱和度和伽马。清单只能提交这四个整数。拒绝滤镜字符串、着色器、额外参数和命令。仅支持 `player.capabilities.video_color === true` 的本机 mpv，在 VLC 和 MPC 伴侣模式下保留已安装的设置，不改变画面。在「插件市场 → 外观 → 画面」切换预设，点「原画」即可恢复。

| 预设 | 亮度 | 对比度 | 饱和度 | 伽马 |
| --- | ---: | ---: | ---: | ---: |
| [深夜柔光](../market/packages/yiqikan.low-light/1.0.0.yqk.json) | −10 | −8 | −6 | +3 |
| [鲜明动漫](../market/packages/yiqikan.vivid/1.0.0.yqk.json) | +1 | +8 | +16 | 0 |
| [影院胶片](../market/packages/yiqikan.film/1.0.0.yqk.json) | −2 | +6 | −10 | +5 |

- 使用 `market.list {"section":"appearance","category":"video","settings":true}` 查询，`slots.video` 表示当前选择。沿用通用安装、设置、授权、停用和切换接口。只在 `index.v3.json` 发布，API 仍为 1。
- mpv 原值加上偏移后限制在 −100 至 100。切换时重新按原值计算，避免多次叠加。亮度滑条和滚轮调整基础值，如基础亮度 +4、深夜柔光 −10，实际为 −6。停用、撤权或卸载后恢复最新基础值。用户通过其他控制端改过的值也会保留。
- 只设置原生视频颜色属性，不写入 mpv 配置，不修改字幕或弹幕轨，不校正屏幕色温。某项写入失败时尝试恢复整组并提示用户。若播放器暂时无响应，未能还原的项目会在下一次加载影片时重试。

### 调整已安装的插件

正在用的外观点标题右边的「调整」，功能插件点开关旁的滑杆图标，可以直接调整参数。点格子右下角的「…」或插件名会从详情顶部打开，方便查看版本和更新记录。休息提醒提供 25、45、60、90 分钟四个常用间隔，也能用滑条选择 1–180 分钟。点「保存设置」后生效，修改间隔会重新计时。列表在开始播放前显示间隔，开始后显示本轮剩余时间。暂停和缓冲期间不扣时间。

### 通用限制

形象包上限 58 KiB，其他包上限 8192 字节。只接受 UTF-8 JSON。重复字段、非有限浮点、超过 12 层嵌套、错误类型或未声明的字段均被拒绝。模板数据不包含 HTML 或 URL 入口，所有显示文字都按文本转义。包中的 `author` 是作者自述。哈希用于一致性检查，不能证明发布者身份。

## 静态仓库工作流

在源码或插件开发包的根目录执行。开发工具只需 Python 3.10 或更新版本的标准库。单包校验不改写文件。

```powershell
python -B tools/build_market.py --validate market/templates/danmaku.yqk.json
python -B tools/build_market.py --validate market/templates/video.yqk.json
python -B tools/build_market.py --validate market/templates/audio.yqk.json
python -B tools/build_market.py --validate market/templates/subtitle.yqk.json
python -B tools/build_market.py --validate market/templates/seekbar.yqk.json
python -B tools/build_market.py --validate market/templates/wavebar.yqk.json
python -B tools/build_market.py --validate market/templates/theme.yqk.json
python -B tools/build_market.py --validate market/templates/avatar.yqk.json
python -B tools/build_market.py --validate market/templates/break.yqk.json
```

### 从模板创建可安装的插件

以下命令在独立目录中创建九种示例插件。导入时要使用支持相应类型的客户端。若同名版本已存在，命令会保留原文件。发布前请改用自己的标识、署名和参数，写明插件用途及更新记录。

```powershell
python -B tools/build_market.py --root my-market --new break --id studio.hourly --name "整点休息" --author "Studio"
python -B tools/build_market.py --root my-market --new danmaku --id studio.upper --name "顶部弹幕" --author "Studio"
python -B tools/build_market.py --root my-market --new seekbar --id studio.mint --name "薄荷进度条" --author "Studio"
python -B tools/build_market.py --root my-market --new wavebar --id studio.wave --name "林间流光" --author "Studio"
python -B tools/build_market.py --root my-market --new theme --id studio.ocean --name "海蓝主题" --author "Studio"
python -B tools/build_market.py --root my-market --new video --id studio.soft --name "轻柔画面" --author "Studio"
python -B tools/build_market.py --root my-market --new audio --id studio.night --name "夜间对白" --author "Studio"
python -B tools/build_market.py --root my-market --new subtitle --id studio.letters --name "高对比字幕" --author "Studio"
python -B tools/build_market.py --root my-market --new avatar --id studio.pilot --name "夜航员" --author "Studio"
python -B tools/build_market.py --root my-market
python -B tools/build_market.py --root my-market --check
```

从播放器的插件市场离线导入 `my-market/packages/studio.hourly/1.0.0.yqk.json`，核对权限再安装。要体验更新和回滚，复制同目录下的文件，改名为 `1.1.0.yqk.json`，修改文件内的 `version`、`changes` 和 `defaults.minutes`，在市场中导入新文件。已自定义的参数保留个人选择，点「恢复默认」可应用新版本的默认值。回滚只保留上一个版本。

### 核对历史和生成索引

已有发布基线时，先将上次审核通过的索引放在包目录以外，生成或检查时加 `--against path/to/previous.json`。工具按规范化的清单检查历史版本，拒绝缺项或内容改写。源目录使用两层结构，不接受链接和 Windows 重解析点。生成时先完整校验，再用同目录临时文件原子替换。建议用 LF 保存 JSON，UTF-8 编码，最多 256 个版本，生成的索引上限 512 KiB。

1. 准备目录 `market/packages/<id>/<version>.yqk.json`，目录名和文件名要与清单相符。保留老版本便于检查改动，禁止原地改写已经发布的版本。不要在包目录放脚本、链接文件或说明文档。
2. 运行下面的生成和测试命令。另建独立仓库时，可给生成命令加 `--root 路径`，其下也要有 `packages/`。只对受审源树运行工具。
3. 审核生成差异，包括作者归属、所有版本、权限与更新说明。审核后才可按仓库权限流程发布。生成工具只在本机写入文件，不调用 Git，也不会上传。
4. 新客户端手动刷新时固定读取 `https://raw.githubusercontent.com/shui-suan/yiqikan/main/market/index.v3.json`。仅当服务返回 404 时回退读取 `index.v2.json`。由维护者把该文件发布到仓库 main 后，在线刷新才会拿到新内容。私有部署需在可信宿主源码的 `catalog.py` 中调整固定来源并重新构建，不允许插件传入下载地址。

完整目录 `index.v3.json` 沿用 schema 1 和 API 1，历史对照优先使用上次发布的完整目录。形象、音效、字幕和画面预设只进入 v3。`index.v2.json` 保留两类进度条、主题、弹幕和提醒，避免图片大小超出旧版限制。v0.9.0 读取混合目录时会先核对元数据、摘要和标识冲突，再跳过未知的 `wavebar`，继续展示支持的插件。给原有的 `seekbar` 多加字段会使 v0.9.0 拒绝整个目录。构建工具、离线导入和安装仍严格拒绝不支持的类型。

若仓库中有休息提醒或弹幕预设，生成器会把这两类另存为兼容目录 `index.json`。请勿手工把新类型加入兼容目录，v0.8.0 遇到未知类型会拒绝整份索引。

```powershell
python -B tools/build_market.py
python -B tools/build_market.py --check
```

下面的验证需要完整源码。用 Python 3.13 或更新版本运行第一条命令即可检查索引和六组市场测试，包含九种模板安装、权限变更和失败回滚。真实播放器测试还需准备 mpv 与测试视频。独立开发包不含这些验收程序。

```powershell
python -B acceptance/verify.py market
python -B tests/test_danmaku.py
$env:YQK_WATCH_TEST = "1"
python -B acceptance/test_player.py
```

构建桌面包会先执行 `--check`，再将完整索引复制到 `yqk/market/index.v3.json`。索引内联清单而不分发可执行文件，最多 256 个版本和 512 KiB。按插件 ID 和数字版本升序排列。每项为 `{"manifest": {...}, "sha256": "..."}`，摘要针对 Python 中 `json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")`。请用生成器消除不同语言数值格式差异。

客户端仅在手动刷新时读取 GitHub 原始索引。缺版本、修改已发布内容、校验不通过、超时或下载截断都会保留上次有效的缓存。随包索引可领先于线上版本。已安装包的完整清单另存于本机，删除缓存或离线不影响已装插件。离线重导入也会比对当前和留存的上一版。同一标识的相同版本必须通过清单摘要比对，修改包内容请递增版本号。

### 目录的向前兼容

同一条 v3 目录可混合多个类型。新版目录读取器先检查所有条目的公共字段、尺寸、摘要、重复版本和作者、类型一致性，再跳过未知类型。已知类型若要求更高的最小 API 且使用无法识别的参数或权限，只跳过该版本。仍能识别的高版本会显示不兼容，默认选取最高的兼容版本。全都无法识别、当前 API 参数非法或公共检查失败时，保留上次目录。离线导入、构建和安装仍需通过完整校验。

新类型应沿用现有清单外层字段和大小限制。需要新增顶层字段、改变已有类型约束或增加包体上限时，发布前仍须用旧客户端检验。尤其 v0.12.0 不支持跳过已知类型的新参数，不能直接在共享目录加入这类版本。

## 运行时和权限

运行期间如果系统占用权限存档，客户端会暂停市场插件并在约三秒后重试。遇到新版存档会保留原文件并提示升级播放器。这两种情况都不提供修复按钮。只有确认是数据损坏时，才可选择「备份并修复」。备份与存档同目录，文件名为 `installed.<随机串>.bak`。单条记录损坏不会停掉其余可验证的插件。

本机 `market/installed.json` 的格式由已安装的插件决定，与插件 API 和索引格式相互独立。停用不会改变存档格式，卸载后会按剩余插件自动降级。若符合多行，取最大格式号。

| 已安装的类型 | 存档格式 |
| --- | --- |
| 无插件，或只有休息提醒、弹幕预设 | 1 |
| 装有斜切进度条，未装主题或波浪进度条 | 2 |
| 装有主题，未装波浪进度条 | 3 |
| 装有任意波浪进度条，包括已停用的波浪插件 | 4 |
| 装有任意形象插件，包括已停用的形象 | 5 |
| 安装总量超过 32 项，含已停用项 | 6 |
| 安装了音效或字幕预设，含已停用项 | 7 |
| 安装了画面色彩预设，含已停用项 | 8 |

功能和外观合计最多 32 项，形象另有 32 个名额。存档仍须小于 1 MiB，含图片、设置和上一个版本。较大的形象可能提前达到字节上限，安装失败时保留原存档。退回只支持格式 7 的版本前先备份，再在新版中卸载所有画面色彩预设。退回 v0.12.0 前，还需卸载全部音效和字幕预设，并将安装总数减至 32 项以内。

旧客户端遇到超出自身支持范围的格式会保留原件并暂停市场插件。需要共用同一份存档时，请先备份。退回 v0.11.0 前，在新版中先卸载所有形象插件。退回 v0.9.0 前，再卸载所有波浪插件。退回只支持斜切进度条的内部版还需卸载所有主题。退回 v0.8.0 还需卸载全部斜切进度条插件。也可使用升级前的独立备份。

- 本机桥的 `market.*` 操作只接受桌面入口。UI 不把导入文件的磁盘路径发给桥，只传校验过大小的文本。摘要和版本从详情页核对后再次在安装端检查。离线安装不会自动刷新 GitHub。
- 只有受信任的宿主处理器能接触播放器。运行时只投影已校验的类型和参数。休息提醒由已有的一秒心跳驱动，按单调时钟采样。跳转、持续卡顿和长时间休眠不会被当作观看。提醒不会驱动播放控制或发送房间消息。
- 弹幕预设覆盖内置弹幕生成 ASS 时的四个样式参数。内置插件停用时预设休眠，不代用户开启任何联网功能。启用预设时在预设中编辑，停用或卸载后恢复内置原值。预设不提供弹幕内容或解析器。
- 形象可同时启用多套，穿着一套。其余同类仅启用一个实例，两类进度条互斥。更新保留自定义参数和授权，回退只保留一步。低版本只有在已有回退副本时可直接恢复。其他版本可以先记下设置再卸载，从版本列表选择或单独导入。卸载会删除该插件本机设置。
- 缓存与安装状态独立。索引读取、刷新和写盘放在串行播放队列外处理。存档通过跨进程锁、修订号、临时文件与原子替换保护。损坏记录不激活，恢复原件保存在本机。刷新失败或摘要不匹配不会替换上次有效索引。
- 新增能力需修改受信任的客户端及处理器，审查数据去向并补齐权限撤销、异常和兼容性测试。切勿把任意脚本入口加入清单。

## 桥请求

### 浏览分区和当前生效项

`market.list` 的 `section` 默认为 `all`，兼容原有混合列表。服务端先按分区、类型、状态、关键词过滤，再合并主题卡并分页。每条摘要和详情的 `section`、`activation`、`slot` 由播放器根据类型推导，插件不能自行声明。

| 分区 | 类型 | 激活方式 | 互斥项 |
| --- | --- | --- | --- |
| `features` 功能 | `break` | `feature` 开关 | `break` |
| `appearance` 外观 | `danmaku`、`theme` | `slot` 单选 | 分别是 `danmaku`、`theme` |
| `appearance` 外观 | `audio`、`subtitle`、`video` | `slot` 单选 | 分别是 `audio`、`subtitle`、`video` |
| `appearance` 外观 | `seekbar`、`wavebar` | `slot` 单选 | 共用 `seekbar` |
| `avatars` 形象 | `avatar` | `collection` 多选 | `null` |

例如 `{"section":"appearance","category":"seekbar","filter":"installed"}` 列出已安装的两类进度条。启用另一条时，服务端在同一次写入中停用原进度条，保留其参数与授权。形象可以同时启用，实际穿着仍由放映厅选择。

每次列表回复都带有以下全局数据，和搜索词、筛选、合并主题、偏移量无关。只统计市场插件，不含内置模块。

- `sections` 以分区名为键，分别给出 `total`、`installed`、`enabled`、`updates`。按独立插件 ID 计数。顶层 `total` 仍是筛选和合并后的卡片数。
- `slots` 以互斥项为键，每项返回当前启用的 `id`、`kind`、`name`，空位省略。旧的 `active` 仍按类型返回名称。
- `capacity.plugins` 与 `capacity.avatars` 分别返回 `used` 和 `limit`，停用仍占名额。默认摘要和总览不含形象图片。

### 列表内预览参数

请求 `market.list` 时可传 `{"section":"appearance","category":"audio","settings":true}`。当前页每张卡片的 `settings` 是该插件已保存的参数（含自定义值），未安装时为展示版本的默认参数。主题分组时该字段对应卡片的主条目。此开关只接受布尔值，默认关闭，形象图仍需单独请求 `thumbnails`。旧客户端缺少该字段时，可按需回退到 `market.detail`。编辑、授权、更新和回退应始终使用详情页对应版本的摘要和修订号。

### 形象网格缩略图

`market.list` 传 `{"section":"avatars","thumbnails":true}` 时，当前页每个形象条目额外带 `thumbnail`，值为静态 PNG 的纯 Base64 文本。可拼接 `data:image/png;base64,`，使用等比例、像素化显示。普通条目无此字段，未请求时不会生成缩略图。旧后端可能没有该字段。只在打开详情或试动作时才需要整张图。

默认取第 1 行中间的正面静止格。空白时回退到有可见像素的格子。长边最多 48 像素，极长的文字占用较大时缩到最多 40 像素，每页仍为 12 项，不提高 64 KiB 的通信限制。图片由已校验的本机包或目录生成，不读取外部路径、不联网、不发送给房间。已安装条目显示当前版本，更新和回退后会随版本切换。

### 确认一次并启用

桌面端读取 `market.detail` 或用 `market.inspect` 预览离线包，然后展示插件、作者、版本、用途和全部所需权限。如果 `active_other` 有值，同时说明启用会停用哪一款。用户取消时不发写请求。

当列表或详情顶层的 `can_activate` 为 `true` 且用户已明确同意全部权限时，发送一次 `market.activate`。以下是从用户刚刚确认的详情 `info` 组装载荷的例子。`sourceText` 仅用于离线导入，须沿用预览时的原始 JSON 文本。

```js
function activationFor(info, sourceText) {
  const { id, version, permissions } = info.manifest
  const payload = { id, version, sha256: info.sha256, revision: info.revision, grants: permissions }
  if (sourceText !== undefined) payload.package = sourceText
  return payload
}
```

- 首次安装与同槽替换在一次写入中完成，返回 `{"id":"studio.hourly","enabled":true,"added":true,"revision":1}`。重新授权并启用当前版本时 `added` 为 `false`，保留原参数和回退副本。启用形象只加入衣柜，穿上共享仍须单独确认。启用弹幕预设不会代开内置弹幕。
- `revision` 必须是确认时读到的整数，`sha256` 是规范化清单的摘要。权限不完整、多报或重复会返回 `INVALID_PACKAGE`。收到 `STALE` 或 `CONFLICT` 时请重新读取和核对，不能自动重试。不同版本须单独走更新或回退。校验或写入失败时不提交任何修改。
- 旧桥没有 `can_activate` 时，首次安装沿用 `market.install`，已授权的插件用 `market.toggle`。单独保存权限的 `market.permissions` 和 `market.configure` 继续保留原语义，补授权后需主动启用。

### 操作

`revision` 由读取结果返回。界面写操作应携带该值，发生 `STALE` 时先重新读取，禁止自动重放。

音效、字幕和画面色彩属于「外观」分区，分别从 `slots.audio`、`slots.subtitle` 和 `slots.video` 获取当前启用项。三者由本机宿主直接应用，变更时按现有 `plugin.event` 的 `market / changed` 通知重新拉取对应列表，不会把滤镜、轨道或设置加入房间状态。旧进度条和主题仍使用原有三项外观事件。

`hello.snapshot.appearance` 和 `state.snapshot.appearance` 都包含 `seekbar`、`wavebar` 和 `theme`。任一进度条或主题变化时，订阅 `plugins` 的本机窗口收到 `appearance.updated`，载荷同样包含三项的完整状态。未启用的项为 `null`。两种进度条最多一项有值。例如只停用进度条时，仍要带上当前主题的四个数字。

```json
{"seekbar": null, "wavebar": null, "theme": {"hue": 240, "vivid": 0.8, "base": 0, "wash": 0}}
```

全部停用时返回 `{"seekbar": null, "wavebar": null, "theme": null}`。详情页预览可使用 `market.detail.settings`，无需写盘或广播事件。

| 请求 | 载荷和效果 |
| --- | --- |
| `market.list` | 可选 `section`、`thumbnails`、`settings`、`query`、`category`、`filter`、`offset`、`group_themes`。搜索最多 128 字符，按 NFKC 和大小写折叠后用空白分词。默认按标识、作者、名称、简介匹配。分类为 all、break、danmaku、seekbar、wavebar、theme、audio、subtitle、video 或 avatar。`category=seekbar` 返回两类进度条，`category=wavebar` 只返回波浪进度条。筛选为 all、installed、enabled、disabled 或 updates。每页 12 项。 |
| `market.detail` | `id` 和可选 `version`，返回清单、兼容性、摘要、各版本号、授权、上次版本号。`settings` 为所选版本的预期生效值，`installed_settings`、`previous_settings` 分别为当前及可回退版本保存的生效值，无对应版本时为 `null`。 |
| `market.avatars` | 不传参数。只列已授权且启用的形象。`items` 按图像摘要去重，各项含 `id`、`name`、`author`、`art`。 |
| `market.avatar` | 通过 `id` 读取当前可用形象的 `png`、`name` 和 `art`。停用、撤权或卸载后不可再读取。两项也返回 `revision` 和 `issue`。 |
| `market.inspect` | `package` 为离线 JSON 文本，返回预览，未确认不会安装。 |
| `market.activate` | 必填 `id`、`version`、`sha256`、`revision` 和 `grants`，离线导入附 `package`。确认后安装或重新启用当前版本。 |
| `market.install` | `id`、`version`、`sha256`、`grants`，离线时另附 `package`。明确同意全部所需权限后生效。 |
| `market.toggle` | `id` 与布尔值 `enabled`。 |
| `market.settings` | `id` 和完整 `settings`。回到默认值时取消该字段的自定义覆盖。 |
| `market.permissions` | `id` 与权限名数组 `grants`。撤权即停用。 |
| `market.configure` | 同时提交 `id`、详情的整数 `revision`、完整 `settings` 和 `grants`。一项无效则全部撤销，过期版本返回 `STALE`，请重新读取后由用户核对。 |
| `market.clock` | 仅供桌面市场读取当前提醒的 `id`、`elapsed`（实际观看秒数）、`period`（间隔秒数）与 `counting`。没有启用的提醒时返回 `{}`。与列表、详情内的 `clock` 一致。 |
| `market.reset_clock` | 通过 `id` 和 `revision` 校验当前启用的提醒。重新计时只清零当前进程的时间，不改设置，不操作播放器或房间。 |
| `market.update` | `id`、`version`、`sha256`，更新离线包时附 `package`。不能借升级扩权。 |
| `market.rollback`、`market.uninstall` | `id`。仅回退会保留当前权限和启用状态。 |
| `market.refresh` | 无参数。只按用户操作发起请求。 |
| `market.repair` | `confirm: true`。保留备份并尽可能恢复有效记录。 |

默认情况下，`market.list` 仍逐个返回插件。传入 `"group_themes": true` 后，内置配色也能通过「内置主题」「配色」检索。查询先筛选，再合并内置主题，最后分页。`total` 按列表行计数，`installed` 和 `updates` 仍按插件计数。合并行默认代表已启用的匹配项，`presets` 数组中每项均含独立的插件摘要和当前 `settings`。操作选中的配色时应使用该项的标识、版本和摘要。

桌面收到 `plugin.event` 且 `plugin_id=market`、`name=changed` 时，可按 `data.reason` 区分更新。值为 `catalog` 只刷新列表，不丢弃已打开的详情或离线预览。值为 `state` 时比较 `revision` 和 `issue`。如果其他窗口在编辑期间保存了设置或撤销了权限，先保留草稿并要求重新读取。安装与保存仍以服务端的包摘要和存档版本校验为准。

## 本地查询和复测

每次查询都重新读取有大小限制的安装记录。只有内容逐字节相同、读取版本相同，而且上一次完整校验成功时，才复用校验结果。每个调用方仍拿到独立的对象。替换文件、损坏、撤权、删除或读取失败后不能继续使用旧权限。启动、修改和修复都会重新校验。市场闲置 45 秒后释放查询缓存。

用 `python -B tools/bench_market.py` 测量列表、形象首帧、衣柜、搜索和详情。需要对比时给同一脚本加 `--source <本机可信版本的源码根目录>`，该版本须支持形象分区和独立容量。脚本会导入所选版本的 Python 模块。

工具在临时目录中使用内置素材生成四套测试存档，分别为空、内置形象、两类容量都用满、满载且每项保留旧版本。重复使用相同图片时，衣柜仍按图像内容去重。冷启动指标为清空内存缓存后 5 次查询的中位数，常规查询默认各采样 80 次，给出中位数、P95 和回复字节数。耗时包含读文件和生成桌面消息，不含界面绘制、外网和窗口进程启动。不会操作实际片单或插件目录。

## 桌面验收

准备带双窗的便携包并将 `YQK_RELEASES` 指向 ZIP 所在目录，再运行 `python -B acceptance/test_desktop_market.py`。该脚本解压到临时目录，走真实 WebView2、桥、存档和 mpv。可设置 `YQK_SHOTS` 为已有目录保存验证截图。测试不会使用个人数据或操作桌面鼠标。

- `python -B acceptance/test_desktop_market_ux.py` 检查 360×360 面板、键盘操作和慢响应。只在测试页延迟刷新和详情响应，本地安装与跨窗撤权走真实接口。
- `python -B acceptance/test_desktop_seekbar.py` 在双窗口播放测试片时，经本机桥安装、切换和卸载主题及进度条，检查两类外观独立生效、快照、事件、实际样式、画面高度和播放连续性。
- `python -B acceptance/test_desktop_catalog.py` 在临时解压副本中把索引端点和信任证书指向本机 HTTPS 测试站。需要 OpenSSL，可使用 Git for Windows 随附的版本。它验证传输期间仍能播放、安装和编辑，随后检验新包、更新、回退及 503 后缓存。不会修改系统证书或软件压缩包。
