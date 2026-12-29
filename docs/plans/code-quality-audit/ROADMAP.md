# 架构、技术债与治理次序

[返回总评](README.md) · [问题与行号](FINDINGS.md) · [覆盖证据](EVIDENCE.md)

## 主要运行路径

箭头表示主要调用或交接方向，省略双向通知、可选来源和部分适配层。虚线表示跨端共享的行为预期，两端未共用一个运行内核。

```mermaid
flowchart TB
  subgraph Windows
    Ext["扩展 popup / 右键"] --> Inbox["本地收件箱与确认"]
    Inbox --> Desk["工作台 QML 和控制器"]
    Desk --> Video["视频队列 VideoQueue"]
    Classic["经典界面 LinkPage"] --> Video
    Video --> Worker["DownloadJob 与 worker"]
    Worker --> Media["站点与媒体传输"]
    Desk --> Pan["PanEngine 进程通信"]
    Desk --> Files["DownloadBridge"]
    Files --> Manager["DownloadManager 与 tasks.json"]
    Manager --> Native["原生引擎 / aria2"]
    Desk --> Comic["ComicBridge"]
    Desk --> Smart["SmartBridge 与 SmartRuntime"]
    Smart --> Library["SQLite 资源库、订阅、规则"]
    Smart --> Manager
    Smart --> Video
    Desk --> Upd["桌面更新桥与安装器"]
  end
  subgraph Android
    Compose["MainActivity 与 Compose"] --> VM["LinkViewModel"]
    VM --> Parse["PublicMedia 与恢复规格"]
    VM --> Svc["TransferService"]
    Svc --> Range["RangeFile 与分段下载"]
    Compose --> Gen["普通文件控制器与管理器"]
    Gen --> File["GeneralFileTransfer"]
    Compose --> Books["ComicController 与漫画任务"]
    Range --> Pub["Publication 与各 Store"]
    File --> Pub
    Books --> Pub
    Pub --> Out["系统下载与发布回执"]
    Compose --> AU["更新管理器与系统安装器"]
  end
  Native -.->|断点与发布约定| File
  Media -.->|分集、轨道与恢复约定| Range
```

入口证据见 `link_downloader/__main__.py:792–811`、`next_ui/app.py:89–149`、`next_ui/controller.py:533–550,915–928`、`smartlib/runtime.py:991–1004,1018–1082,1136–1151`。Android 源集见 `android/build.gradle.kts:147–154`，主页面回调示例见 `MainActivity.kt:530–544`，提交服务见 `LinkViewModel.kt:3408–3423`。图表示组件关系，未宣称每条边都经过实机验证。

## 结构测量

- Windows 生产代码包含 229 个 Python 文件、55 个 QML 文件和 3 个脚本或着色器文件。next_ui 44,038 行，占约 39.6%，smartlib 8,001 行，普通下载目录 4,056 行。前十个大文件合计 26,505 行，占约 23.8%。
- Android 主源集含 102 个 Java 文件、35 个 Kotlin 文件和 1 个 Python 提取入口。Java 39,134 行，Compose 目录 22,627 行。前十个大文件合计 16,829 行，占约 27.2%。主源集包含实验或参考实现，体积不能外推为安装包体积。
- Windows 的 4,732 个函数和方法定义中，69 个超过 100 行，46 个至少含 30 个分支或循环节点。以 AST 统计 if、条件表达式、循环、推导子句、匹配分支和异常处理，含嵌套函数，不计算布尔短路。这是阅读负担指标，不能等同于标准圈复杂度。318 个宽泛捕获中 122 个只执行 pass。关闭清理等允许局部容错，优先整改影响持久化或调度的静默失败。
- Python 静态依赖图在模块顶层有 764 条不同边，计入延迟导入后为 870 条。controller、worker、link_page 分别依赖 66、54、48 个内部节点。web_media 被 28 个节点引用。顶层唯一多节点强连通分量涉及 ui 包重导出与 components、gemini_workspace 对包内 theme 的导入，受解析计数方法影响，不能直接判定启动死循环。额外两对延迟依赖为 download_queue 与 telegram_dialog、preview_worker 与 quality_details。例见 `download_queue.py:393`、`telegram_dialog.py:470,535`、`preview_worker.py:173`、`quality_details.py:14–16`。后续可把 size_text、size_estimates 移到无 UI 的工具模块。
- Android 以过滤常见注释、字符串后的 if、when、catch、while、for、case 关键词作筛查，LinkViewModel 约 472 处，BiliListParser 与 CnMediaParser 各约 359 处，TransferService 约 291 处。词法统计有误差，不与 Python AST 数值直接比较。

| 最值得先读的文件 | 规模与具体压力 | 建议的最小切口 |
|---|---|---|
| Windows next_ui/controller.py | 7,906 行，RealStageController 直接定义 351 个方法。enqueueEntry 从 4330 开始，291 行，91 个分支类节点 | 保留 QML 表面接口，抽出提交快照与校验。确认前后比较目标、来源、账号和输出 |
| Windows worker.py | 1,734 行，_run 847 行、161 个分支类节点，已有 27 组分派基线 | 先拆一组站点操作，保留分派表与默认路径的行为对照 |
| Windows link_page.py、next_ui/models.py | 4,152 和 3,035 行。经典入口与新入口都承载选择和展示规则 | 共用无界面的选择、输出和状态映射，保留现有启动方式 |
| Windows next_ui/desktop_parity.py、smart_bridge.py | 1,815 和 1,714 行。桌面生命周期有 40 个宽泛捕获后 pass，资源库桥有 133 个方法 | 按“可忽略的清理”和“用户需要知道的失败”划分，先约束写盘、队列和关闭 |
| Android LinkViewModel.kt | 3,515 行。主页、批量、恢复的任务参数可能走不同入口 | 统一可持久化的规格和提交对象，服务端保留最终验收 |
| Android TransferService.java、GeneralDownloadManager.java | 1,513 与 1,269 行。包含会话、网络、持久化、恢复、发布 | 优先分离会话有效性与文件提交，保留现有任务 ID 和恢复数据 |
| Android BiliListParser.java、CnMediaParser.java | 2,029 与 1,709 行。来源格式多且变化快 | 按站点响应建立小型脱敏样本，先固定语义再提取转换函数 |

## 应保留的设计

| 边界 | 已有可复用实现 | 复用方向 |
|---|---|---|
| 媒体断点与队列 | Windows `media_resume.py:46–73,102–116` 校验前缀，`video_queue.py:224–244,738–783` 保护加载和写盘 | 将验证逻辑与只读降级移植到普通文件，先兼容旧格式 |
| 文件整理 | Windows `smartlib/organizer.py:109–151` 在跨卷复制和删除前核对身份、长度及摘要，`smartlib/store.py:417–428` 拒绝更高版本数据库 | 保护成品优先，保留异常时的回退与重新核对 |
| 扩展投递 | `extension/background.js:46–109` 区分主动点击和弹窗消息，Windows `extension_bridge.py:237–292` 将接受决定与实际链接分开 | 保留显式确认及重复投递保护，增加实际浏览器到文件页的系统验收 |
| Android 传输和发布 | `TransferQueue.java:43–118` 约束任务代次，`GeneralFileTransfer.java:184–218,250–264` 首字节到达才替换，`Publication.java:203–207,369–396` 有发布日志与恢复 | 统一三类 Store 的回执行为，媒体与普通文件共用异常场景 |
| 更新与工程化 | Windows `next_ui/updater_bridge.py:982–1012` 复核文件变化。Android `AndroidUpdateManager.kt:333–355,461–476` 在交给安装器前复核摘要、包身份、版本及可用签名信息 | 保留双重检查与已有安装入口，增加跨队列安装确认和权限返回回归 |
| 构建输入 | `scripts/build_portable.py:445–483` 与 `scripts/verify_portable.py:193–310` 分离构建和验包。Android `engine/prepare.py:155–176,189–206` 有替换回滚和原生库核对 | 继续复用锁定运行库及独立验包，避免为代码治理反复重建第三方组件 |

## AI 辅助开发质量专项

**主要负担是规则重复维护，以及局部测试与最终用户操作之间的距离。** 仓内没有足够证据区分哪些问题由人、AI 或需求变化产生，也没有证据认定有人故意绕过测试。

1. **重复实现。** 按同语言连续 12 个有效行比较，去除空行、常见注释、from/import，忽略首尾空白，窗口文本超过 240 字符。Windows douyin_gallery 与 x_gallery 有 95 对匹配窗口，起点 588 与 671，下载、进度和临时文件处理相似。instagram_gallery 与 x_gallery 有 93 对，起点 826 与 682。窗口重叠，不能加总成重复行数。先统一下载和临时文件保护，保留各站点地址、类型和命名规则差异。
2. **双入口漂移。** Android `MainActivity.kt:534` 与 `ui/glasmio/GlasmioPreviewApp.kt:973` 起的回调装配有 92 对匹配窗口。共享回调对象比复制大段参数更易验证，但两个 UI 可以保留各自布局。Windows 同样应保留经典界面和 QML 外观，将确认与重试规则放到共用层。
3. **独立模型与实际行为脱节。** T03 的 9 个类有独立验证，但未查到外部生产调用。另见 `PublicMedia.java:544,719–755` 与 `android/tests/MediaChecks.java:121–124,201–202`，测试 combine 无法覆盖现行优先返回 DASH 的实际决策。区分参考模型、已接线能力和端到端证据，逐个决定保留位置。
4. **补丁累积。** 旧的“取消后立即再试”和新的“写入结束后才接受再试”各有测试。普通文件已解决首读前截断，媒体仍有同类问题。把失败案例写成跨入口的共享场景表，要求所有相关实现给出结果或列明不适用原因。
5. **维护成本。** 新增普通任务字段至少需核对 QML、桥接、管理器、持久化字段与引擎请求。Android 新增媒体规格通常还涉及解析器、ViewModel、恢复计划、服务与验证器。真实团队可从单一故障的测试入手接管，跨端大改前应先能追踪一次任务从确认到重启的完整路径。无法仅凭代码行数精确估算交接时长。

## 建议执行顺序

| 阶段 | 动作 | 可判定的退出条件 | 回归风险 |
|---|---|---|---|
| 立即 | W01、W02 先固化失败对照。复核候选版与在用版的对应文件哈希 | 无预期摘要时损坏断点不能被宣告完成。超限或不可读库不会被空状态覆盖 | 旧断点迁移、高 I/O 成本，禁止自动删旧件 |
| 短期 | W03、W04、W06、W08、A01、T01、T02。建立快速门禁 | 故障解除后仍可调度，错误提交为 0，实际 Qt 调用无签名错误，失败回退不丢旧断点，三项红灯按新旧时序重新覆盖 | 批量选择语义、延迟回调和旧状态竞争 |
| 下一候选前 | W09、A02–A06。补安装与 Android 适配器证据，复核剩余高风险项 | 单文件规格可恢复、错误文件被拒、回执不重复、切换授权不新增旧提交、未知长度能在安全余量前停止 | 需真实系统存储、设备生命周期、安装及授权场景 |
| 中期 | W05、W07、W10、A07–A10、T03。按故障密度做一次一个模块的拆分 | 批次提交只产生约定次数的持久化，隔离提交失败，实际入口遵守统一重试、内存和取消预算 | 模板兼容、请求时序、主线程响应与设备差异 |
| 长期 | D01、D02，持续测量新增功能需要修改的模块数、缺陷重开率、修复时长和关键场景通过率 | 每次改动有可追踪的调用方和独立回归。连续候选版比较趋势，再决定是否继续拆分 | 避免无行为基线的大规模搬迁 |

## 跨端统一验收样例

| 情境 | Windows | Android | 共同验收条件 |
|---|---|---|---|
| 断点等长损坏 | 普通文件实测失败，媒体有前缀验证 | RangeFile 有前缀验证，非全部引擎均已实测 | 不拼接无法验证的旧内容 |
| 416 后拒绝或空响应 | 普通文件原有小样通过 | 普通文件小样通过，媒体复现丢断点 | 不混拼，替代内容到达前保留旧件 |
| 旧结果乱序或身份变化 | 选集重排通过，普通探测有缺口 | 授权更新窗口、旧通知待系统测试 | 旧动作不改变新目标 |
| 完成后中断 | 视频队列有恢复机制，未模拟全部崩溃点 | 状态机测试通过，具体 Store 有差异 | 同一任务恰好发布一次，用户移走文件后不擅自重建 |
| 应用更新 | 已测本地校验和模拟启动，真实聚合计数待补 | 已读安装前复核，权限返回及真机更新未测 | 版本和身份匹配，活动任务可恢复，失败不会破坏当前版本 |

建议保留项目原有 Q1–Q6 验收次序，先补确有缺口的场景。完整回归、独立验包与设备测试留在候选版本冻结时执行。本次没有修改项目计划、手动放行或启动发布。
