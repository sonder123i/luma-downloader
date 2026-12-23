# Luma Windows 独立评审 · 2026-12-19

**结论：建议作为内部试用版，暂缓公开发布。** 工作台输入、网盘选文件、队列处理任务、历史找文件的分工清晰。最影响可信度的是用户选定的输出与队列实际执行不一致。本轮先处理能稳定复现的问题，再安排需要账号、真实下载或引擎升级的项目。

## 评审口径

- 本地基线取自 `build/luma-share` 自带的 Windows x64 运行时。用独立数据目录走查工作台、网盘、队列、历史和下载选项，覆盖浅色 940×620 和深色 1200×880。截图使用本地模拟元数据，不代表线上内容可用性。Qt 测试使用软件渲染，不代表高刷屏、D3D11 或多屏缩放的表现。
- 上游以 [GitHub 正式发布列表](https://github.com/MoyerZhang-Claude/link-downloader/releases) 标记的 [v2.9.2](https://github.com/MoyerZhang-Claude/link-downloader/releases/tag/v2.9.2) 为准，标签页显示提交 `3347acc`。参考 [v2.9.1](https://github.com/MoyerZhang-Claude/link-downloader/releases/tag/v2.9.1)、[固定版说明](https://github.com/MoyerZhang-Claude/link-downloader/blob/v2.9.2/README.md) 和 [功能手册](https://github.com/MoyerZhang-Claude/link-downloader/blob/v2.9.2/使用文档/功能说明.md)。上游项来自公开资料，没有运行其安装包，也没有对双方速度做排名。
- Luma 的工作台、解析器和队列在本地维护。[引擎清单](../engines.lock.json) 从 v2.8.1 的 Windows 包选取 pan-engine 和 FFmpeg 组件。Luma 自身的版本字段为 0.0.0。本次没有替换引擎或引入上游源码。

## 在哪里最容易失去用户信任

| 优先级 | 独立复现 | 本次调整与限制 |
|---|---|---|
| P0 | 已知时长视频选“时间片段”，旧版无时间输入，队列拒绝空区间 | 输入秒数或时分秒，实时预览区间长度。倒序、越界和空值不能提交。只针对当前点播视频 |
| P0 | 有人工和自动字幕的样例只显示默认选项，队列拿不到轨道 | 仅列解析器返回的可用语言和类型。切换视频后重选，批量操作不能将单条视频的轨道或区间套到其他条目 |
| P0 | “弹幕 ASS”未传区域，后端会按 XML 处理 | 仅对能识别的 B 站视频启用，明确使用全屏区域生成 ASS |
| P0 | 选择“作者 - 标题”和“重名跳过”，视频任务没有对应参数 | 使用已有 Windows 文件名清洗逻辑和重名保护。缺作者或合集名时回退到标题。命名和重名策略仅限视频成品 |
| P1 | 直链限速只改变面板，工作进程沿用原参数 | 连接数和速率传给后续网页直链任务，限速时使用单连接。普通视频和网盘走各自的通道 |
| P1 | 多链接解析会逐条抢走选中状态，其他视频的回包能改动面板 | 保持首条选中，忽略非当前条目的选项更新。替换整批时取消旧预览并释放旧链接上下文 |
| P2 | 历史空页显示链条，和“链接未解析”接近。关闭面板后仅下载字幕仍提示选画质 | 历史使用时钟与独立标题，结果卡明确显示输出类型、语言或片段，移除不相关的画质操作 |

相关实现见 [工作台控制器](../link_downloader/next_ui/controller.py)、[下载选项](../link_downloader/next_ui/qml/InspectorPod.qml)、[结果卡](../link_downloader/next_ui/qml/PosterStage.qml) 和 [历史页](../link_downloader/next_ui/qml/TimeFilmArchive.qml)。验证用例见 [队列集成测试](../tests/test_next_ui_integration.py) 与 [键鼠交互测试](../tests/test_next_ui_motion.py)。

## 借鉴上游的顺序

| 顺序 | 上游依据与本地差距 | 建议的验收条件 |
|---|---|---|
| 1 | [v2.9.1](https://github.com/MoyerZhang-Claude/link-downloader/releases/tag/v2.9.1) 强化重下提示、断点恢复和附件失败处理。Luma 的普通视频共用一个执行通道，另有网页直链通道 | 同一视频、质量、输出和目录重复提交前提示。已完成主文件能独立打开，附件失败可单独重试。中断后核对源身份再续传 |
| 2 | [v2.9.2](https://github.com/MoyerZhang-Claude/link-downloader/releases/tag/v2.9.2) 为合并和转换提供进度与预计时间。Luma 的 [后处理回调](../link_downloader/worker.py) 主要发阶段文字 | 大文件合并时明确展示“正在合并”，有真实处理时间戳才算进度。网络完成、校验完成、文件可打开分开验证，禁止用匀速动画模拟剩余秒数 |
| 3 | [上游视频号流程](https://github.com/MoyerZhang-Claude/link-downloader/blob/v2.9.2/使用文档/功能说明.md) 依赖腾讯元宝登录。Luma 只从公开页读取媒体 | 单独设计可选的授权入口，明确链接发给谁、如何退出和清理。未授权、登录过期或无可下载媒体时保留现有提示。当前版本没有接入元宝 |
| 4 | [v2.9.2](https://github.com/MoyerZhang-Claude/link-downloader/releases/tag/v2.9.2) 增加 B 站动态及专栏图片，修复 X 手机分享的媒体序号。本地已支持 B 站分 P 和合集，但 [X 图集](../link_downloader/x_gallery.py) 不识别带媒体序号的后缀 | 先测单图、混合媒体、第二项动图、失效项和顺序变化。必须保留用户指定的序号，不应静默整帖下载 |
| 5 | 上游修复了带 # 路由的网页重开。Luma 的 [历史记录](../link_downloader/history_bridge.py) 已保留普通页面 fragment，并为特殊网盘分开处理 | 回归同页不同路由、签名直链、带提取码的分享。重开定位到原内容，临时凭据不进入历史，不全局放宽 URL 存储规则 |

## 发布前仍要补齐

1. 清洁 Windows 用户目录安装、从上一版升级、回退、中文长路径和 125%／150% 缩放。核对快捷方式实际入口，随包说明与现行构建保持一致。
2. 以真实账号做网盘登录失效、超大目录、重复提交、暂停重启续传和临时文件清理。换引擎前保留旧包与哈希，先对比协议和中断恢复，再考虑切换。
3. 赋予可追踪版本号，核对签名与完整的第三方分发材料。上游[标注 GPL-3.0](https://github.com/MoyerZhang-Claude/link-downloader/blob/v2.9.2/LICENSE)，本地包现有来源清单和 FFmpeg 许可。逐项核实实际打包版本的声明及对应源码交付方式，当前没有完成发布合规审查。

## 本轮验证

- 共 438 项相关测试通过。384 项覆盖分享链接、网页媒体、字幕、弹幕、界面、队列与交互，含本地 256 MiB 边界测试。另 54 项片段与成品输出测试使用本地引擎和回环样片，独立复测通过。
- 使用新便携包自带解释器启动。窄屏浅色与宽屏深色均实际输入 5 和 22.5 秒，得到 17.5 秒，再将人工字幕切换为自动英文字幕，关闭面板核对结果卡。两组无 QML 警告。
- 版本目录为 `build/luma-review`。已核对修改过的运行文件与包内对应文件。未运行安装向导，安装包尚未签名。
- 便携 ZIP 的 SHA-256 为 `74369541ae5cdda6899839abf950c4ffdf4620c265d73378d4b42bf21eab6f61`，和随包清单一致。
- 安装 EXE 的 SHA-256 为 `001f19d0688f59ddb665a2768a001ddd33912eaaf66af931c106fbc57a6e5f9a`。

## 预览

[旧版选项](../design/next_ui/preview/windows-review/before-day-default.png) · [时间片段](../design/next_ui/preview/windows-review/review-day-clip.png) · [字幕](../design/next_ui/preview/windows-review/review-night-subtitle.png) · [返回结果卡](../design/next_ui/preview/windows-review/review-day-selected.png) · [历史](../design/next_ui/preview/windows-review/review-day-history.png)
