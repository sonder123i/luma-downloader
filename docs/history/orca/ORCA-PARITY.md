# Link 第二轮分工与 Orca 启动单

2026-12-12 · 配合 docs/Link-Parity-Plan.md 使用 · Windows x64

## 直接给 Orca 的指令

你负责 Link 的界面组件、交互细节和验收工作。先读本文、docs/ORCA-NEXT.md、link_downloader/media_presentation.py 和 docs/Link-Parity-Plan.md 第 4 节。沿用 ORCA-PLAN.md 第 0 节的工作习惯，本轮按本文排期，不重跑旧首轮。直接连续完成 O00 至 O04，按小步测试，不逐项等我确认。只交付独立组件和离屏演示，不接管真实页面。缺字段先用占位，在 docs/ORCA-REQUESTS.md 留下需求后继续独立项。做完更新 docs/ORCA-NEXT.md，列出增改文件、测试结果、截图和下一步。不要自行开始第二批共享文件改动。

## 责任边界

| 阶段 | 我负责的核心节点 | Orca 负责的交付 | 合并条件 |
|---|---|---|---|
| 0 对标 | 确认基准版本、同条件样例、最终判定 | O00 记录入口、截图、操作数和差距 | 已取证与未知分开 |
| 1 媒体展示 | C01 展示契约，C02 解析字段与安全异步缩略图，C03 真实页面、队列及旧数据兼容 | O01–O04 三种展示组件、状态、主题、离屏测试 | 同一视频跨页一致，迟到结果不串图，旧记录可读 |
| 2 选择与输出 | 格式选择、大小计算、分集身份、音视频合并与成品校验 | 选集筛选、范围勾选、图集预览、输出设置与命名预览 | 缺画质需明确反馈，只下载所选项 |
| 3 下载与恢复 | 会话、加密、调度、续传一致性、网盘引擎、BT 与 Telegram | 账号状态、文件树、进度、批量操作、异常指引和历史交互 | 中断重开、失败重试、同名保护各项通过 |
| 4 Windows 发布 | 性能瓶颈、迁移、打包、升级回滚和最终放行 | 无障碍、主题、缩放、帮助、回归样例与证据 | 同构建实测，未验证能力逐项披露 |
| 5 Android | 平台架构、后台任务、存储授权、凭据与真机集成 | 移动界面、分享入口、交互测试和跨端对照 | 单视频与单网盘真机闭环后扩站 |

后续批次由核心负责人先给出接口和改动文件范围，Orca 自主完成范围内的所有细节和常规测试。我负责审查、合入、跨模块故障和最终对测。

## 首批 O00–O04

**O00 基准记录**　维护 docs/ORCA-PARITY.md。先补 B01、B04、E01、F01，再按总方案逐行盘点。区分真实截图、模拟图和用户反馈。不得把旧解析失败图当作成功态；未取得竞品证据可继续开发。只读检查现有入口，不在测试中触发真实账号、剪贴板或下载。

**O01 结果卡片**　新增 link_downloader/ui/media_card.py。单条大卡与批量紧凑行共用 MediaCard。展示横竖图、标题、来源、作者、时长、发布时间、质量、大小、状态和主操作。中文长标题可查看全文，所有外部文字按纯文本显示。加载、无图、损坏均有占位，预览失败不得禁用可下载条目。禁止拉伸裁切主体。尺寸跟随容器，浅深主题沿用 ui/theme.py。

**O02 队列与历史**　同一组件支持 queue、history 两种紧凑模式。队列显示进度与状态，未知进度不能显示为 0%；历史缺文件时保留标题并提供重新定位。重用已有图标、焦点和键盘交互。只发动作信号，禁止直接打开文件、删除、重试或修改队列。

**O03 状态和性能**　重复绑定时清除上一条图和临时状态。迟到图、同名异行、重新解析、清空、无图回退、零进度、已完成、失败重试逐项测试。用本地生成的测试色块验证画幅和错图。演示 100/500 条数据时只渲染可视范围及少量缓冲，记录耗时与峰值内存，不为所有行同时解码大图。

**O04 交接**　离屏演示覆盖单条、混合批量、封面失败、登录过期、队列、历史。940×620 和 1200×880 各测浅深两套主题，检查主操作可达、长标题、键盘操作。给出截图索引和失败项，更新交接。模拟图片不作为真实网络验收。仅提交本批增改文件与必要截图，保留现有用户修改，不打包整份工程。

## 已冻结的第一版接口

核心方提供 link_downloader/media_presentation.py，Orca 只读。组件导入路径为 link_downloader.ui.media_card.MediaCard，无需修改 ui/__init__.py。

- MediaCard(mode="detail", parent=None) 继承 QWidget。mode 取 detail、compact、queue、history。
- bind(item: MediaPresentation) 刷新。相同 row_id 和 revision 的进度刷新保留已显示图片，新标识清图。所有时间为毫秒，进度为 0 到 1。缺少质量时隐藏，未知大小显示“大小未知”，estimated 为真时标“约”。
- set_cover(row_id: str, revision: int, image: QImage) -> bool 在主线程执行。未绑定或 accepts_cover 不匹配返回 False。匹配则更新并返回 True，空图显示占位。clear() 解绑，旧回调无效。
- action_requested = Signal(str, int, str)，依次为 row_id、revision、action。允许 preview、enqueue、retry、login、pause、resume、open、locate、relink。组件只根据状态和模式展示适用动作。登录过期由控制器调用 set_login_required(True) 指定，切换标识重置。控制器合入时复核任务和动作有效性。
- 单条卡只展示已经选定的画质，真实画质选择器由核心方复用原页接入。状态说明由 status_text 提供，不解析中文错误字符串。不传原始请求、凭据、签名链接或本地私密路径。

## 首批写入范围和测试

Orca 只写 link_downloader/ui/media_card.py、同目录 media_card_*.py、tests/test_orca_media_*.py、scripts/orca_media_demo.py、docs/ORCA-PARITY.md、docs/ORCA-REQUESTS.md、docs/ORCA-NEXT.md 和 .tmp/orca-media/。不改共享页、入口、主题全局规则、存储、引擎、会话、依赖、已有测试及 docs/NEXT.md。确需改动时给出具体调用示例，由核心方合并。后续阶段的分工表不扩大本轮写入范围。

在项目根目录用 PowerShell 执行，演示脚本由 Orca 新增。

~~~powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p 'test_orca_media_*.py'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p 'test_media_presentation.py'
.\.venv\Scripts\python.exe -m scripts.orca_media_demo
~~~

交接记录包含通过、失败、跳过、未测数量，截图路径，关键变更，需核心方处理的接口和回退范围。界面测试通过后由核心方接入，再以真实 B 站成功样例、YouTube 和竖屏样例复测。不得以离屏截图代替真实下载或竞品同条件对测。
