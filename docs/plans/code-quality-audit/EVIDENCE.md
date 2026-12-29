# 审查覆盖与离线证据

[结论](README.md) · [问题编号](FINDINGS.md) · [逐文件清单](inventory.csv)

## 输入、覆盖与限制

2026-12-29，Windows 工作树 HEAD `608647f4bea772e25e08408887573b1d8b699cb4`。读取工作树实际字节，包含 14 个已跟踪 Android 改动文件、未跟踪的 ComicDetailStateChecks.kt、已修改的 workspace_audit.ps1 和适用的工作区约定。Windows 版本字段来自 `pyproject.toml:1–6` 的 0.2.1，Android 取 `android/build.gradle.kts:132–135` 的 beta.3、版本码 14。版本字段相同不证明源码与发布包相同。Git 读取全局 ignore 配置时收到权限警告，清单以仓内已跟踪及 Git 可见未忽略文件为准。

主控盘点后，三路只读抽查 Windows 下载、Android 传输与发布、Android 控制器与解析。主控独立复核关键源码和反例，检查跨模块边界、资源库、扩展与工程流程，串行执行离线实验。只向本目录写报告和清单。运行时使用自动回收的隔离夹具，未改仓库源码、测试、配置、交接和历史证据。

| 范围 | 文件 | 物理行 | 非空行 | ≥1,000 行文件 | 重点抽查文件 |
|---|---:|---:|---:|---:|---:|
| Windows，含两种 UI | 287 | 111,177 | 101,168 | 21 | 36 |
| Android，Java、Kotlin 和提取入口 | 138 | 61,843 | 57,967 | 13 | 51 |
| 浏览器扩展 | 5 | 318 | 296 | 0 | 1 |
| 桌面及跨端测试 | 274 | 110,111 | 97,279 | 31 | 11 |
| Android 测试和运行脚本 | 187 | 34,671 | 31,919 | 3 | 14 |
| 通用工程脚本、配置和 CI | 76 | 19,129 | 17,304 | 6 | 9 |
| Android 构建、原生库维护及配置 | 27 | 5,888 | 5,804 | 1 | 2 |
| 原型、研究与 HTML 演示 | 36 | 14,970 | 13,701 | 4 | 0 |
| 合计 | 1,030 | 358,107 | 325,438 | 79 | 124 |

- 生产目录合计 430 文件、173,338 行，含主源集中未查到调用的类。重点抽查 88/430，约 20.5%。总清单重点抽查 124/1,030，约 12.0%。这些文件包括关键函数、调用点、声明、配置或测试断言的定向检查，不代表整文件逐行读完。以文件数统计，运行时分支覆盖率未知。
- 清单覆盖仓内 Python、Java、Kotlin、QML、JS、C#、Gradle、着色器源码、安装器与命令脚本、HTML、工作流及选定配置。非空行含注释。排除构建目录、外部源码、二进制、自动生成物、资源图标、锁文件正文、验收样本、用户数据和大部分非执行文档。第三方只检查集成与校验边界。Markdown 以状态、规则、验收和关键规格为主。
- CSV 使用 SHA-256 标识输入，sample 为 targeted 或 inventory。保守登记主样本，其他零散检索不计入重点抽查。所有 661 个 Python 文件均通过静态 AST 解析，未批量导入。Java/Kotlin 未全量编译，QML 未逐页渲染。
- Python 函数数含方法、内部函数、异步函数。py_test_defs 按 test_ 前缀计，不能作为执行次数。py_broad_except 统计裸捕获、Exception 和 BaseException，py_broad_pass 只计单独 pass。py_internal_imports 为含函数内导入的不同仓内节点，py_direct_imports 仅模块体直接导入。解析相对导入时同时计入可解析的包和子模块，未推断动态导入。

## 实际运行

Windows 使用项目 Python 3.12.16、Qt 离屏，定向单组外层超时 112 秒。各组独立进程串行。Android 使用本机 JDK 21，javac 堆 512 MiB，java 堆 256 MiB，独立临时 classes 目录。单次编译上限 45 秒，单次执行不超过 29 秒。未启动 Gradle、守护进程、模拟器或联网验证。预检 E 盘可用约 59.43 GiB，计划增量 0.20 GiB，可用虚拟内存约 15.2 GiB。没有并行启动 JVM。

| 运行内容 | 结果 | 能说明什么 |
|---|---|---|
| tests.test_download_dispatch_quality.DispatchTests | 6 项中 3 过、3 失败 | 取消与立即重试约定冲突，详见下表 |
| test_download_checkpoint_quality 4 项、test_general_download_bridge 2 项、test_extension_bridge 4 项 | 10/10 | 正常续传、空响应、原子短写、会话参数、选择和扩展收件边界 |
| test_updater_bridge 6 项、test_smart_s04_s07 整模块 | 17/17 | 校验后复查、镜像回退、订阅、书架、方案和自动化逻辑 |
| test_queue_repaste、test_episode_refresh 整模块 | 16/16 | 旧队列重开、临时链接、附件匹配与重排后的选集交互 |
| **以上 Python 合计** | **49 项，46 通过、3 失败** | 按风险抽样，不能计算全库通过率 |
| RecoveryChecks | PASS，111 checks | 实际恢复规则，未接 Android 生命周期 |
| PublicationChecks | PASS，输出报告 17 个场景及额外恢复分支 | 发布状态机和模拟 Store，不能代替系统存储适配器 |
| GeneralDownloadChecks | PASS，101 checks | 普通文件校验与回退。未执行脚本中的回环大文件、设备或公网部分 |
| scripts/windows_test_inventory.py --check | 通过 | 当前登记与已保存清单一致 |
| scripts/audit_worker_dispatch.py --check | 通过 | 27 个分派组、35 个唯一操作，与基线一致，未识别项及重复项均为 0 |
| scripts/workspace_audit.ps1 | 340 份文档，0 个问题 | 收尾 E 盘可用约 59.52 GiB。目录统计跳过 build 6 项、.tmp 525 项，跳过项未核实，不影响上述源码清单统计 |

JVM 运行的是从工作树编译的 3 个测试类和对应生产依赖，参照 `android/tests/check_recovery.py`、`check_publication.py` 和 `check_general_download.py:32–52`，未将整套脚本记为通过。编译器给出过时 API 及未检查操作提示，未定位到具体依赖升级项。

### T01 失败明细

| DispatchTests 中的用例 | 失败断言位置 | 预期与实际 |
|---|---|---|
| test_cancel_retry_during_probe_ignores_old_failure | 178 | queued / cancelled |
| test_cancel_protects_stage_and_retry_from_old_result | 191 | queued / cancelled |
| test_cancelled_attempt_cannot_complete_or_fail_new_retry | 253 | queued / cancelled |

三个旧用例都把再次提交安排在旧尝试退出之前。按 `docs/plans/LUMA-MILESTONES.md:73` 和 `tests/test_general_download_bridge.py:86–93` 的保护方向，保留当前拒绝行为更稳妥。新用例只覆盖 fresh=True，普通重试分支仍需显式验证。第三例未越过状态断言，因此不能宣布其后进度断言通过。

### 定向子集选择器

以下均为 tests 包内类和 test_ 方法，整类或整模块运行的部分见上表。后续可按相同选择复核。

- test_download_checkpoint_quality.Checkpoints 选 resume_exact_range、invalid_or_empty_response_keeps_partial、short_write_then_full_retains_snapshot、private_checkpoint_contains_no_raw_query。
- test_general_download_bridge.BridgeLogicTests 选 bridge_batch_and_selection_flow、fresh_retry_does_not_replace_exiting_writer。
- test_extension_bridge.Extension 选 exact_origin、no_credentials_or_control_and_redacted_logs、pending_conflicts_cancel_and_late_click、closed_by_default_and_storage_failure。
- test_updater_bridge.TestUpdaterBridge 选 install_rechecks_active_tasks_after_background_verification、install_rejects_file_change_before_queued_launch、manifest_fallback_on_network_error_and_fail_closed_on_tamper、unreachable_fallback_preserves_primary_resume_on_retry、empty_fallback_keeps_previous_bytes_and_validators、fallback_restarts_then_resumes_only_its_own_bytes。

## 额外故障实验

以下为临时合成实验，单独计证据，未混入 49 项测试。所有队列读写限定在临时目录，涉及联网、安装或真实下载的对象用替身。文件名与字节串均为虚构样本。

| 编号 | 最小复验步骤 | 观察值与反证 |
|---|---|---|
| W01 | 用 Checkpoints.setUp 生成 6 字节任务和 3 字节暂存。v2 组先模拟 403 让原生引擎写出 v2，再等长替换前缀。给出 ETag 不变、范围 3–5/6 的模拟 206 | v1、v2 都发布 XYZdef。v2 加正确期望摘要则 checksum_mismatch，未发布 |
| W02 | 禁用调度，新建 1 项、关闭，尾部补合法 JSON 空白至 32 MiB + 1。独立解析确认仍含 1 项，再用 DownloadManager 重开 | 内存 0 项、原路径文件 0 项、无 .corrupt。未测试真实历史库 |
| W03 | 仅 1 槽，排 2 项，替换执行器提交函数；仅首次 _tick 保存抛 OSError，恢复后再调一次。另用桥接创建时注入一次写失败 | 第一路占槽且无提交。第二路 UI 确认 0 项，内存 1 项，下一轮提交 1 次 |
| W04、W05 | 捕获探测函数并按 B 先 A 后执行，拦截最终创建参数。另用模拟 ResourceInfo 返回 server.zip，捕获引擎请求 | 提交 A。第二例覆盖手动名。检查的是实际桥接和管理器，非网络与文件发布 |
| W06 | QQmlEngine 与 QQmlExpression 使用工作树桥类的元对象。给非数字任务 ID 和另一个勾选项。用选择器、管理器或书架替身拦截副作用。书架仅初始化 QObject 和必要依赖 | 置顶错误指向勾选项。TXT 参数不足。批量创建列表不能转换为 int。收藏与预览缺末位参数，后端调用 0 次 |
| W07、W08 | 10 条不同合成 URL，截获 atomic_write_json 的任务数。另取带非敏感测试参数的批量预览模型角色 | 依次写 1 到 10 条，总计 55。展示字段仍含查询串。未测真实耗时或截图 |
| W10 | 用单表内存 SQLite 连接执行真实 tx，上下文内插入 1 行并仅对 COMMIT 注入拒绝。解除拒绝后再次开事务 | 首次失败后 in_transaction 为真。第二次报 cannot start a transaction within a transaction，最后显式回滚并关闭 |
| A01 | 编译实际 RangeFile 与 SegmentedRangeDownloader，临时 Java 夹具调用 RangeFile.save 和 transfer，使用带正确前缀摘要的 3/6 字节断点和内存 HttpURLConnection | 416 声明总长 2 后接 403，调用 2 次，剩余 0 字节、无元数据。200 声明 6、正文空同样丢失。直接 403 保留 3 字节及元数据。3/3 完成对照发出 0 次请求 |

## 门禁和测试可信度

- Windows 直接登记 251 个 test_ 模块，CI 31，release 16，二者并集 32，均不直接包含的 219 个。统计针对脚本定义的直接 unittest 成员，不排除嵌套调用或另有人工流程。清单校验成功与关键用例实际执行是两个独立条件。W01、W03 和 T01 相关模块均在 219 个之内。
- Android `android/tests/run_jvm.py:35–45` 中 all 的固定子套件为 parser、a09、range。工作流另跑分享路由、发布和恢复。Gradle 还提供 offlineJvm，不能用其中任一入口代表全部 187 个文件。未核对远端 CI 最近一次状态。
- `android/tests/RangeChecks.java:234–246` 的越界重下断言了请求顺序，247–258 的完整断点案例只要求请求数 ≤1。J `RangeFile.java:310` 会提前返回，经实验为 0 次请求，因此该例不证明真实 416 响应处理。366 行又要求 start 与 total 同时等于服务端总长，与前置早返冲突。应区分本地完整命中与服务端 416。
- 对主源集和测试 Java/Kotlin 做类名词边界检索，以下 9 个类在生产目录各仅命中定义文件，同时存在独立测试。不能据此排除反射、生成代码或外部调用，不能直接判为可删除，也没有证据表明这些类进入了 R8 后的 APK。

| 生产类 | 行数 | 关联测试 |
|---|---:|---|
| BiliTrackPlan | 1,309 | S06TrackChecks |
| BiliAuthSessionGuard | 309 | S06AuthGuardChecks |
| BiliSelectionSession | 250 | S05SelectionChecks |
| BiliEnqueueVerifier | 366 | S05EnqueueChecks |
| PanShareSessionGuard | 488 | S14PanSessionChecks |
| ComicSelection | 119 | ComicLocalChecks、ComicReviewChecks |
| RetryBudget | 178 | S03RetryBudgetChecks |
| FairQueueScheduler | 359 | S13FairQueueChecks |
| CheckpointIdentity | 563 | S03CheckpointChecks |

**未验证范围** 包括整库离线回归、所有 UI 路径、完整 Gradle 与 Lint、APK 和安装包、签名实装、实际账号与登录状态、公网、真机、后台杀进程、真实 MediaStore、跨卷故障、断电、设备负载、持续性能和三方服务可用性。没有真实设备证据的判断均不能当作实机通过。
