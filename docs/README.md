# 一起看文档

[项目首页](../README.md) · [English](../README_EN.md) · [下载预览版](https://github.com/shui-suan/yiqikan/releases/tag/v0.23.0) · [安全反馈](../SECURITY.md)

本版亮点见 [v0.23.0 暖光放映厅与四位新朋友](TEST18_023.md)。[更新日志](../CHANGELOG.md) · 历史版本见 [v0.22.0 开演倒数、随手抽一部与深夜场票夹](TEST18_022.md)、[v0.21.0 四位像素新朋友、两套主题与票夹配色](TEST18_021.md)、[v0.20.0 片头片尾记忆、中场休息与看片宾果](TEST18_020.md)、[v0.19.0 胆小鬼护盾、防剧透胶囊与电影票 PNG](TEST18_019.md)、[v0.18.0 激光笔、现场配音与高能重温](TEST18_018.md)、[v0.17.0 心跳同频、观影票夹和自建中继](TEST18_017.md)、[v0.16.2 字幕与放映厅避让](TEST18_0162.md)、[v0.16.1 片尾过渡与声音设备](TEST18_0161.md)、[v0.16.0 观影接龙、散场短评与片库](TEST18_016.md)、[v0.15.0 打光选片与今晚专线](TEST18_015.md)。第一次用请从[桌面版使用指南](GUIDE.md)开始。已安装 v0.13.0 的用户请先看 [v0.14.0 更新与迁移](TEST18_014.md)。这里的接口说明跟随源码更新。要核对已安装的版本，请在仓库选择对应的版本标签。

## 播放和联机

| 想做什么 | 从这里开始 |
| --- | --- |
| 选播放器、导入整季、调音画、邀请朋友 | [桌面版使用指南](GUIDE.md) · [PotPlayer 支持边界](POTPLAYER.md) |
| 从画面底边唤出播控、排片和投票 | [播放操作](GUIDE.md#播放操作) · [打光选片](GUIDE.md#打光选片) · [今晚专线](GUIDE.md#今晚专线) · [附近房间与私有片库](GUIDE.md#附近房间与私有片库) |
| 补装组件、更新桌面端 | [管理组件](GUIDE.md#管理组件) · [应用内更新](GUIDE.md#应用内更新) |
| 让浏览器把视频发到片单 | [Chrome / Edge 扩展与本机桥](../extension/README.md) |
| 给自己已有的 mpv 装 Lua 插件 | [独立 mpv 插件](mpv-plugin.md) |
| 诊断组件、检查存档格式、迁移电脑 | [诊断与修复](DOCTOR.md) · [备份和还原个人资料](PROFILE_BACKUP.md) |
| 自建独立房间服务 | [部署步骤](../packaging/secure-server-guide.txt) · [服务运行与维护](SERVER_OPERATIONS.md) |

## 制作和分享

- [陪看票工坊](REPLAY_STUDIO.md)介绍如何打点、出题和查看回执。
- [插件市场开发指南](MARKET.md)和[模板](../market/templates/)介绍各类声明式插件、权限与校验。
- [像素形象规范](AVATAR.md)说明动作、帧和调色板如何对应。

## 开发与排查

- [参与贡献](../CONTRIBUTING.md) · [单项测试](../tests/README.md) · [分组验收](../acceptance/README.md) · [构建与打包](../packaging/BUILD.md)
- [本机桥协议](BRIDGE_PROTOCOL.md)用于控制本机播放、查询片单和管理插件。窗口消息、原生文件框、应用更新和[组件管理](../desktop/host/README.md#组件管理)由[桌面宿主](../desktop/host/README.md)处理。
- [房间协议](PROTOCOL.md)说明客户端与服务端之间的同步、能力协商和版本兼容。

## 历史版本与验证记录

旧版说明、接口草案和测试结果按原地址保留。排查旧版本时可按下表回看。

**Test18**　[v0.13.0 放映路线、选集与自选播放器](TEST18_NEXT.md) · [v0.12.0 像素放映厅与形象工坊](TEST18_HALL.md) · [v0.11.0 分 P 与进度条预览](TEST18_PARTS.md) · [v0.10.1 更新提示](TEST18_UPDATE.md) · [v0.10.0 中键与双窗口](TEST18_RELEASE.md) · [缓冲与同步实测](TEST18_SYNC.md) · [性能与回归记录](TEST18_CORE.md)

**Test16**　[v0.9.0 主题与弹幕工坊](TEST16_RELEASE.md)

**Test15**　[插件市场与双窗口](TEST15_RELEASE.md) · [验证记录](TEST15_REPORT.md) · [开发记录](TEST15_PROGRESS.md)

**Test14**　[协作接口](TEST14_API.md) · [宿主接口](TEST14_HOST_API.md)

**Test10**　[客户端约定](TEST10_CLIENT_API.md) · [宿主约定](TEST10_HOST_API.md)
