# 微光下载器 · S01～S08 智能资源管理与自动化开发及验收报告

> **R01 收尾更新（2026-12-25）**：三处局部接线（书架精确选章直推、宿主事件→自动化总线、方案全字段透传）已在本工作树补齐；独立只读联合复核已完成（0 P0 / 14 P1 / 17 P2），全部 P1 已修复并补回归；本报告下方历史「部分接入/未挂线/独立复核未完成」陈述已由 [R01 统一报告](../release-r01/REPORT.md) 取代。R01 本轮重跑 `lintDebug` exit 0、通用下载敏感 URL 不再落盘、SQLite 锁仅覆盖部分读路径（P2-6 遗留）；离线复核与报告真实性以 R01 报告为准。

日期：2026-12-25 · 工作树：`E:\link`（直接基于现有未提交工作树开发，未执行 `git reset --hard`、`git clean`、未提交/推送 Git、未修改 `dist/` 正式包）

配套文档：
- 功能与数据模型规格：[SMART-LIBRARY-SPEC.md](../../specs/SMART-LIBRARY-SPEC.md)
- 数据迁移与兼容性：[MIGRATION.md](MIGRATION.md)
- 性能基线与优化记录：[PERFORMANCE.md](PERFORMANCE.md)
- 共享契约夹具：`tests/fixtures/contracts/smart-library-v1.json`

> **重要状态声明**：本报告中的「离线通过」均来自合成数据、隔离临时目录、本地回环/纯 JVM 与 Windows `QT_QPA_PLATFORM=offscreen` 离屏测试。未访问真实账号、真实公网站点列表下载、真实用户媒体目录；未安装或操作任何 Android 模拟器或真机。部分产品流程为「核心引擎完成 + 界面部分深度接线」，下文逐项标明。

## 1. 阶段总状态表（严格区分证据等级）

| 阶段 | 实际实现 | 自动化测试 | 实际验证 | 剩余风险 | 放行建议 |
| --- | --- | --- | --- | --- | --- |
| **S01 统一资源库** | 独立 `link_downloader/smartlib`（SQLite v4 `smart_library.sqlite3`），四层模型 Work/Resource/Artifact/Attachment、13 种文件状态、只读旧历史迁移、触发器派生计数与 FTS5 trigram；Windows QML 封面墙/紧凑列表/聚合/详情侧栏/标签收藏；Android 本地索引 + Compose 资源页 | Python 43 项核心/矩阵测通过；JVM `SmartLibraryChecks` 87 断言通过；Windows 离屏 UI 2 项测试通过（0 QML warnings，9 张截图） | **离线通过**（合成数据）；**构建通过**（Android 隔离 Debug APK、lintDebug 退出码 0） | 10 万+ 真实用户文件首次导入速度未实测；Android 真机 MediaStore 授权失效路径未在设备上运行 | 离线功能可进入下一版本候选验证；不直接当正式版放行 |
| **S02 智能去重与补下** | 7 层匹配（稳定 ID→章节→用户确认→SHA-256→元数据→标题 hint），9 种候选状态、批量模式与撤销、补页安全回退、队列持久 `queue_claims` 跨重启去重；智能补下子页 | 去重/选择保持/画质升级/跨重启 claim 等用例全部通过（含同名不同源、跨账号隔离） | **离线通过**（合成候选+真实队列库结构） | 自动把补下任务送入 `VideoQueue` 已接线（`precheckEnqueueSelected`），但泛化到非 B 站/非标准链接的专用下载器未逐一真实跑通 | 离线通过；真实业务链补验后再放行 |
| **S03 命名与自动整理** | 有限字段模板引擎（含补零、日期、回退），字段值目录分隔符剥离、Windows 保留名、可执行后缀剥离、路径链符号链接拒绝；预览与执行共用 `plan_relative`；整理日志落盘、跨卷 SHA-256 校验、安全撤销 | 模板安全/预览=执行/越界拒绝/外部修改拒绝撤销等测试通过 | **离线通过**（隔离目录合成文件） | 跨物理磁盘真实移动只在同盘模拟分支测试，未在两个真实盘符间实测大文件复制中断 | 离线通过；跨卷实测前建议保守标注 |
| **S04 统一订阅中心** | `SubscriptionCenter`（`subscriptions_v2`）：能力声明、三种首次策略、分页不完整/空响应保护、稳定键差集、预算/Wi-Fi/时段/磁盘门槛、epoch 与暂停迟到回调防自动下载 | 基线失败不建、乱序/改名不新增、空响应保留 seen、暂停后迟到结果 0 入队等测试通过 | **离线通过**（状态机+假入队器） | Windows QML 订阅「添加并检查」接入了旧 `DownloadJob` 拉列表；自动下载回调 `_dispatch_subscription_item` 依赖 `video_enqueue_fn` 挂载，离线测试未跑真实站点订阅自动下载全链 | **部分通过（离线）**；需真实账号/列表验收后才可开启默认放行 |
| **S05 漫画书架与追更** | `BookshelfManager`：书架卡片与筛选、章节状态（按 groupId/chapterId 隔离）、缺失/勾选/范围补下计划、阅读进度回执隔离、EPUB 合卷覆盖清单、新卷追加与重新合卷（verify_epub 后安全替换） | 章节隔离、番外不合并、目录部分刷新不丢章、EPUB 原卷保留与未确认拒绝替换测试通过 | **离线通过**（合成图 + 真实 M01 `write_epub`/`verify_epub` 与 `DownloadHistory`） | **部分接入**：书架「补缺失章节」按钮在 `ComicBridge` 未提供 `selectChaptersByKeys` 时返回引导文字让用户去漫画页操作，未直接调起在线漫画下载任务；定时漫画追更依赖订阅中心关联配置 | 书架与 EPUB 引擎离线通过；一键追更执行链需补最后一段业务接线 |
| **S06 下载方案预设** | 8 个真实能力对齐内置方案、自定义 CRUD/复制/默认、五级优先级解析、能力检查与降级保护、脱敏导入导出与差异预览 | 全部通过（含不静默改变画质、密钥/saveDir 不导出） | **离线通过**；Windows 方案页 QML 可用；Android Compose 展示 8 方案摘要 | 自定义方案在订阅/手动下载各入口的参数端到端应用（尤其 attachments/优先级字段透传到具体 worker）只做部分映射 | 预设管理离线通过；端到端参数透传需补验 |
| **S07 自动化规则** | 白名单触发/条件/动作、自然语言「当/如果/那么」摘要、合成样本 dry-run（无副作用）、持久 `processed_events` 去重、因果链/深度防循环、预算与重试上限、全局急停 | 默认关闭、试运行 0 副作用、同事件跨实例重启不重复、自循环与互相触发深度拦截、预算封顶、禁止动作拒绝等测试全部通过 | **离线通过** | 宿主真实事件总线（队列 task_failed / download_succeeded 信号 → `AutomationEngine.dispatch`）尚未在 `VideoQueue` 里全面挂线，目前只接入了内部 `subscription.updated` 事件泵 | 规则引擎离线通过；真实宿主事件源接入需补验 |
| **S08 双端集成** | Windows 顶栏「资源库」路由 `library` + 7 子页（保留旧 `history` 路由与 Ctrl+1..4 不变）；Android `MainTab.SMART_LIBRARY` + `SmartLibraryScreen` + 本地回执/MediaStore 汇聚；共享夹具对拍 | Windows 离屏 2 项测试通过（0 QML warnings）；`test_library_v1`/`test_next_ui_*`/`test_subscriptions` 等相关回归通过；Android JVM 87 断言通过；`assembleDebug` BUILD SUCCESSFUL；`lintDebug` exit 0 | **离线通过 / 模拟构建通过** | **未在模拟器或真机运行**；Android Compose 大字体/旋转/SAF 实测未做；独立复核子任务因系统内存耗尽中断未完成，本轮改由主控自查 | 按规则暂缓正式版发行（建议 C） |

## 2. S01～S08 验收矩阵（A–Z）

| 分组 | 覆盖方式与对应测试 | 结果 |
| --- | --- | --- |
| A 统一资源身份 | `IdentityTests`：临时 URL 参数归一、同名不同源/不同账号独立、漫画分组/语言隔离 | 离线通过 |
| B 资源入库与历史兼容 | `StoreAndMigrationTests`、`import_general_tasks`、`import_comic_records`（真实漫画回执记录） | 离线通过 |
| C 数据迁移与中断恢复 | 旧 `history.sqlite3` v2 只读迁移中断续传/幂等（`fail_after` 注入）；新库 `user_version=1` → `4` 跨版本升级保留数据与 FTS 删除无异常 | 离线通过 |
| D 搜索、排序与分类 | `ResourceQuery` 组合筛选/FTS5 搜索/体积排序；5 万条合成库性能基准（见 PERFORMANCE.md） | 离线通过 / 性能实验通过 |
| E 收藏、标签与作品聚合 | `test_favorite_tags_search_group...` 验证移出记录后磁盘文件仍在；`group_by` 无 N+1 | 离线通过 |
| F 文件缺失及权限异常 | 同大小改写（`content_changed`）、删除（`missing`）、改名移动（`moved`）、不存在盘符根（`volume_offline`）、EACCES（`permission_denied`）、content:// 撤销探针（`uri_revoked`） | 离线通过（URI 未上真机） |
| G 稳定身份去重 | 同名不同源、同标题临时 URL 不同参数、不同账号私有资源隔离（`MatrixCases`） | 离线通过 |
| H 分集与章节补下 | `check_collection`/`plan_backfill`（仅未下载、仅缺失损坏、保留选择、全部重下、撤销） | 离线通过 |
| I 图片、字幕与附件补齐 | `missing_attachments` 识别与 `missing_attachments` 模式入队；`ingest_video_task` 将字幕/封面归为 attachment 挂到主资源 | 离线通过 |
| J 文件名模板 | `smart-library-v1.json` 夹具 Python 与 Java 双端对拍一致；非法模板 6 例全部拒绝 | 离线通过 |
| K 目录路径安全 | `..`、绝对路径、盘符、字段值带 `/` 与 `\`、Windows 设备名 `CON`、双扩展名与 `.exe` 剥离、符号链接目录链拒绝 | 离线通过 |
| L 批量整理及撤销 | 预览不动盘、未确认拒绝执行、目标为目录时冲突保留源文件并写 `partial_failed` 日志、撤销遇外部修改/原位置新文件拒绝覆盖 | 离线通过（跨物理盘未实测） |
| M 订阅首次基线 | `future_only` 首次失败不建基线/成功只建基线；`import_choose` 20 条只进 pending 不自动下载；`include_existing` 按批预算 | 离线通过 |
| N 增量更新及分页 | 倒序与标题改名 0 新增；单次空响应 `empty_suspect` 保留 seen；`pageComplete=False` 不推进 | 离线通过 |
| O 自动下载预算 | 每轮/每日上限、4G 非 Wi-Fi 拒绝、低磁盘拒绝、全局暂停停发；用户暂停后迟到回调 0 入队（含 epoch 过期拦截） | 离线通过 |
| P 漫画书架与追更 | 书架卡片统计、番外 `groupId` 隔离、阅读器未回执不伪造进度；EPUB 追加新卷只含未覆盖章节 | 离线通过（一键在线下载部分接入） |
| Q 下载方案及覆盖规则 | 8 内置 + 自定义 CRUD + 五级优先级解析；不静默改画质与 `allowFallback` 分支 | 离线通过 |
| R 自动化条件与动作 | 条件逐条 trace 与未知条件保守拒绝、禁止 Shell/删文件等动作在 `validate_rule` 拒绝、自然语言解释 | 离线通过 |
| S 自动化循环及并发去重 | 事件 ID 跨重启持久去重、自循环与 A↔B 链深度拦截、日预算与急停立即生效 | 离线通过 |
| T Windows UI | `test_smart_windows_ui`（1280×880 9 张截图含空/正常/异常与 960×680 紧凑尺寸），QML warnings == []；跨线程回调投递回归通过 | 离线通过（模拟离屏） |
| U Android JVM 与界面 | JVM 87 断言（共享契约+本地索引+落盘重启去重）；`assembleDebug` 通过、`lintDebug` 0 新问题（未改 baseline） | JVM 离线通过；界面**未上设备验证** |
| V 大数据量性能 | 100/1k/10k/50k 四档合成压测（详见 PERFORMANCE.md；优化后 50k 首页 9.9ms、排序 12ms、异常筛选 73ms） | 性能实验通过 |
| W 凭据与隐私保护 | `scrub_mapping`/`redact_text`/`safe_display_url`；数据库原始二进制搜索确认 `SENTINEL` token 不落盘；`scan_leaks.py` 0 issues | 离线通过 |
| X 原有下载业务回归 | 相关回归：`test_history`/`test_library_v1`/`test_subscriptions`/`test_queue_*`/`test_comic_*`/`test_general_download_*`/`test_next_ui_*` 等（注：大规模联跑中既有 `test_subscriptions` 小窗口坐标问题已通过生产 `SubscriptionPanel` 滚动对齐修复） | 相关范围离线通过 |
| Y 功能关闭与数据兼容 | `test_disable_smart_features_legacy_history_still_usable`：关闭新运行时后旧 `HistoryStore` 正常读写；未改 `history.sqlite3` schema | 离线通过 |
| Z 最终联合复核 | **未完成第三方独立复核**：独立复核子代理在运行中因本机内存/分页配额耗尽导致宿主进程退出而中断；随后改为按用户批准的主控自查 | **受阻/部分完成（主控自查已做）** |

## 3. 主控自查发现并修复的问题（独立复核子任务中断后的补充）

1. **后台线程回调永不返回主线程（真实 bug，已修）**：`SmartBridge._run_worker` 原先在非 Qt Python 线程里调用 `QTimer.singleShot(0, cb)`。实测确认回调列表为空（无线程事件循环）。改为 Qt `Signal(str, object)` + `QueuedConnection` 绑定持久槽 `_dispatch_worker_result`，新增专门单测 `SmartBridgeAsyncDeliveryTest` 验证跨线程回调成功且工作确实在非主线程执行。
2. **共享 SQLite 连接跨线程游标/事务交叉风险（已修）**：`SmartLibraryStore` 增加 `threading.RLock`，`tx()`、`query()`、`get_resource()`、`get_artifacts()` 在锁内执行，避免后台整理/入库与主线程刷新并发 `BEGIN IMMEDIATE` 冲突。（R01 复核补充：仅部分读方法加锁，`facets/group_by/events_since/find_resource` 等仍直接使用连接，列为 P2-6 遗留，见 R01 报告。）
3. **批量整理目标目录包含判断逻辑绕弯（已修）**：`execute_organize` 统一为解析后的目标路径必须 `is_relative_to(base_dir.resolve())`（严格在预览确认目录内），拒绝越界与符号链接逃逸。
4. **性能压测触发器 O(N²) 与 SQL 名称绑定（压测中发现并已修，见 PERFORMANCE.md）**：`UPDATE works` 裸列名绑定到内层子查询导致全表更新；`ok_count` 索引选择错导致全扫 `ok` 文件。已全部改为显式表别名与强制 `CROSS JOIN` 顺序，并经一致性断言与 10k/50k 基准验证。
5. **FTS5 外部内容表删除报 `SQL logic error`（已修）**：升级为 v4 时将 `resources_fts` 改为独立 FTS5 虚表，删除直接 `DELETE WHERE rowid=...`；同时重写 `_open` 迁移顺序为「先 ALTER 补列，再建触发器」，修复 v1 库迁移时序。
6. **Windows 小窗口（940×620）订阅面板展开后按钮在屏幕外（已修生产代码）**：`SubscriptionPanel` 展开或新增订阅后在短暂 225ms 窗口内对齐 `Flickable` 滚动位置使输入框/首行暂停按钮落在可视区内（改善了小屏笔记本可用性），修复后 `test_subscriptions` 联跑 5 次连续通过。

## 4. 任务书 18 问回答

1. **六大业务是否真正进入统一资源管理体系**：入库适配器与完成事件观察覆盖视频、音频、图集/图片、网盘、漫画（CBZ/EPUB/回执）与通用文件；旧库以只读方式导入。Windows 统一库可展示和筛选六大类；Android 汇聚漫画、通用文件、非加密传输完成项与 MediaStore 目录。图集目录按图片成品入库。
2. **旧下载记录是否保持可用**：是。`history.sqlite3` 表结构与行完全不改（只读 `mode=ro` 导入），旧界面「历史」完整保留。
3. **文件丢失、移动及权限失效是否正确区分**：是，有 13 种 `file_state`，`volume_offline`/`permission_denied`/`dir_inaccessible`/`uri_revoked` 绝不当作 `missing`。Android 真机 URI 状态尚未设备实测。
4. **是否能够可靠识别已下载资源**：对具有稳定来源 ID 的资源可靠；无稳定 ID 的普通 URL 退化到规范化 URL 哈希（去 token/sign/expires），标题只作提示不作判据。
5. **是否能够补下缺失分集、漫画章节与图集页面**：缺失分集补下计划与入队（走 `VideoQueue`）离线通过；漫画书架补缺失计划完整但「书架一键直推 ComicBridge」部分接入；漫画页补齐在身份不可靠时自动切整话重下并提示。
6. **文件命名预览与实际输出是否一致**：是，`plan_relative`/`plan_output` 单函数共用，且有专门测试断言预览目标 == 实际落盘路径。
7. **批量整理是否具有安全确认与恢复机制**：是，强制 `confirmed=True`、先落盘日志再执行、逐条持久化进度、跨卷复制校验 SHA-256、撤销不覆盖外部新文件。跨物理盘大文件实测未做。
8. **现有订阅是否能够可靠检测新增内容**：旧订阅机制保持原样；新 `SubscriptionCenter` 离线状态机对增量、乱序、改名、空响应、分页中断均验证通过；真实站点分页变化未在线实测。
9. **自动下载是否会重复入队或产生无限任务**：离线测试证明队列 `queue_claims` 去重、订阅 epoch 防迟到、规则事件持久去重与因果链深度上限有效；但 Windows 真实宿主全链（手动+订阅+规则同时开跑真实站点）未实测。
10. **漫画书架与自动追更是否完成**：书架、章节管理、阅读回执隔离与 EPUB 合卷管理完成并离线通过；自动追更的在线定时拉取依赖新订阅中心与漫画下载器的最终一键接线（当前部分接入）。
11. **下载方案能否跨业务复用**：8 内置覆盖全部主要业务类型；方案引擎离线通过，参数向各专用 worker 的全字段端到端透传仍需补验。
12. **自动化规则能否解释、预览、暂停和追踪**：能，中文摘要、合成样本 dry-run、命中/未命中原因、预计目录、停止方式、`rule_runs` 记录与全局急停均离线通过。宿主全事件源挂线尚未全部完成。
13. **Windows 和 Android 的核心行为是否一致**：资源身份、URL 归一、命名模板、条件判定由 `smart-library-v1.json` 在 Python 与 JVM 双向对拍一致；队列去重、订阅基线保护、事件去重在 JVM `SmartLibraryIndex` 中同语义实现。
14. **大规模资源库性能是否满足实际使用**：查询侧满足（5 万条下首页 <10ms、异常筛选 ~73ms、合集去重 ~76ms）；单事务逐行全触发器同步灌入吞吐一般（50k 约 47s），大批量历史导入走分批事务可缓解。
15. **是否存在数据损坏、错误覆盖、隐私泄漏风险**：离线测试与泄漏扫描未发现凭据泄漏或删除用户文件路径；保留了撤销安全保护。R01 复核限定：`smart_library.sqlite3`/导出未发现凭据落盘；通用下载曾将原始签名 URL 写入私有任务存储，R01 已改为仅内存保存、重启要求重贴（见 R01 报告）；端到端部分链路未真实联跑，不能宣称零风险。
16. **是否破坏了原有下载、漫画和通用文件功能**：按影响面执行的旧业务回归（约 170+ 项不同用例，含历史库、订阅、队列、漫画契约与本地跨平台、通用下载各层、工作台 UI 契约与 motion）均通过，未改 `history.sqlite3` 表结构与旧队列核心代码。
17. **哪些项目仍然缺少真实业务与设备证据**：真实站点订阅增量与自动下载、真实账号/私有权限范围、跨物理磁盘批量移动与撤销、Android 模拟器/真机 Compose UI/SAF 授权失效/MediaStore 权限、Windows 真实桌面高分屏与 IME 交互、独立第三方联合复核。
18. **是否具备下一版本冻结和发行条件**：**尚不具备直接正式发行条件**。核心模型、存储与规则引擎已离线扎实通过，但书架一键追更/宿主自动化事件挂线/方案端到端透传还有局部收尾，且缺少独立复核闭环与设备/真实业务证据。

## 5. 放行结论

**结论：C. 暂缓，仍缺必要验收证据（不作为正式版发布；保留当前工作树成果供后续补验收尾）。**

不是因数据安全底线翻车（未发现文件误删、凭据落盘、静默覆盖或自动化无限循环缺陷），而是按规则「不用后端代码完成代替产品完整闭环、不用离线模拟代替真实站点与设备证据」。

## 6. 需要用户参与的最少外部事项（若后续推进补验）

1. 授权一台隔离 Android 测试设备或指定可用模拟器序列号，用于安装 `build/smart-library/android/Link-smartlib-isolated-Debug.apk`（包名 `app.link.mobile.smartlib`，SHA-256 见第 7 节；不覆盖正式版）并验证资源库 UI、SAF 重新定位与 MediaStore 读取。
2. 若允许真实业务抽测：指定一个公开 B 站作者或合集（非私密账号内容），允许做 1–2 轮「只建立基线 + 小配额核对」的真实列表读取测试，不开启无人值守自动下载。
3. 若后续要正式打包发布：需在内存充裕环境（建议先增大系统分页文件或关闭高占用软件，保持 `FreeVirtualMemory ≥ 12 GB`）按新红线单任务串行复跑完整 `lintDebug` 和全量冻结回归，并完成一次独立联合复核。

## 7. 本地产物与哈希（均在 `build/`，`dist/` 未触碰）

- Android 隔离测试包：`build/smart-library/android/Link-smartlib-isolated-Debug.apk`
  - SHA-256：`087da3be6d10d80b08d9e80361522ff32e3aa4a70fe6b66fc1a4bcfbfc50d0f0`（R01 复核只读实测；`aapt dump badging` 包名 `app.link.mobile.smartlib`）。
  - `applicationId` = `app.link.mobile.smartlib`（经 `aapt2 dump badging` 核实，非正式包名）
  - `lintDebug`：最新源码一次通过（exit 0，`Lint found no new issues`，`lint-baseline.xml` 未修改）；随后源码未再变更 Android 部分，仅 Python 侧修复线程投递与存储锁。
  - 本轮曾用 2GB 堆参数并发构建导致宿主卡死（已写入开发规则 3.1 红线）；最终 APK 与 lint 通过记录为修复 Lint 后的两次单任务构建结果（其中最后一次 APK 生成后又做了纯 Python 修改，Android 源码无改动，APK 对应最新 Android 源码）。
- Windows 离屏截图：`build/smart-library/windows-ui/`（01–09 共 9 张 PNG，模拟/离线渲染，非真实用户库）。
- `dist/` 三个已发布产物 SHA-256 实测未变：
  - `LumaDownloader-0.1.0-win64-portable.zip`：`eee96a85…02312d`
  - `Luma-Setup.exe`：`9d143501…0fd6`
  - `Link-0.11.0-a11-release.apk`：`4165bb16…8358`
- `scripts/scan_leaks.py`：`0 issues`；`scripts/workspace_audit.ps1`：通过后结果见最新 `docs/NEXT.md`。

## 8. 事故与准则记录

本轮收尾阶段曾因主控同时运行 5 万条触发器压测（内部触发器缺陷放大写入）、多个 2GB Gradle JVM 及子代理/测试进程并发，耗尽系统分页提交配额导致整机卡死与用户重启受阻。事后已按用户要求将「本机负载与资源红线」写入 `AGENTS.md` 和 `docs/DEVELOPMENT-RULES.md` 第 3.1 节，并在本机重启恢复后严格按用户选定的「单任务串行、限内存、不拉子代理、主控自查」方式完成收尾，未再运行 Gradle 或大规模压测。
