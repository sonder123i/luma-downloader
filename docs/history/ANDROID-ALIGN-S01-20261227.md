# ANDROID-ALIGN-S01-20261227 · S01 队列与任务身份验收记录

- 计划编号：S01（M1 下载可信） · 日期：2026-12-27（凌晨串行执行）
- 源码基线：当前未提交工作树（开工时 HEAD `45347e6`），包含前序 Glasmio、国内三站、HLS、B 站 CDN 等未提交改动；开工前已完成 **193 个源码/配置文件 SHA-256 全量备份**于 `.tmp/android-alignment/backup-baseline/`（回滚锚点，未执行任何 git commit/reset/checkout）。
- 实际 APK：`android/build/outputs/apk/debug/link-mobile-debug.apk`（`app.link.mobile`，版本 `0.11.0-a11`，签名 SHA-256 `a9c2bf81f7472858a066aeff1c727d7f2751fa24e4bbb28da14082c616950f6c`，与手机原包证书完全一致，`install -r` 保数据覆盖安装）。未更新 `dist/`、未签名发布、未推送。
- 设备：真机 realme RMX2176（USB 序列号 `RC7TCQL7RG69BU6L`，Android 12），**全部 ADB/UI/安装操作仅由主对话单线程独占执行**。测试只新增隔离 URL 任务，测后已 100% 还原（任务持久化 `.name` 键数从原 23 → 33 → 23；`Download/Link` 文件集合与测试前 19 个快照逐项相等；非测试记录移除数为 0）。

## 一、两条队列基线（状态转移 / 持久字段 / 写入者）

### 1. 媒体队列（`TransferService` + `TransferQueue` + `linkTransfers`）
| 维度 | 现状核对 |
|---|---|
| 状态转移 | 无条目 → `activate` 得 token 置 `QUEUED` → `begin` 校验 `!writer && QUEUED && generation==token` 置 `RUNNING` → `pause` 置 `PAUSED`（`startToken` 不变、`generation` 推进，阻止排队未启动旧请求开始）→ writer 退出 `finish` 释放 `writer`（非 abort 且 PAUSED 保留条目）；成功发布写 `.file` 后清理；`discard/remove` 在无 writer 时移除条目。 |
| 持久字段 | `linkTransfers` XML：`<id>`（状态文案）、`.name`、`.file`（成品 URI）、`.sealed`（加密直链密文，不存明文 URL）、`.plan`、`.generation`（UUID 代次）、`.paused`（用户手停 true/false）、`.receipt`、`.wifi` 等；清理由 `TaskIndex.REMOVED` / `FINISHED` 集中定义。 |
| 写入者 | `TransferService` 主线程（`onStartCommand`、`pause`、`start`）与工作线程 `run`（单任务在 `queue.begin` 成功后成为唯一 writer，`networkSlots` 并发槽最多 2 个网络任务）；`TransferQueue` 所有方法 `synchronized`；`accept/begin/finish` 校验 `startToken` 使暂停后或取消后的迟到回调无法写新任务。 |

### 2. 普通文件队列（`GeneralDownloadManager` + `GeneralTransferService` + `GeneralStore`）
| 维度 | 现状核对 |
|---|---|
| 状态转移 | `ST_QUEUED/queued` → `pump()` 选队（`reserved` 防重提交、`++runToken`、`pool.submit(runTask(t, token))`）→ `running`（网络策略阻断转 `waiting`）→ `paused` / `cancelled`（`cancel` 推进 `runToken` 并断开连接）→ 下载完转 `saving` → 发布后 `completed`；`resume` 对 `t.reserved` 只置 `resumePending`，由 `release(t)` 在旧 writer 收尾完毕后转为唯一一次 `queued`。 |
| 持久字段 | 任务私有目录 `files/general-transfers/<id>/task.properties`（tmp+原子 move 写入 status/url/sealed/sha256/filename 等，写失败向上抛出或记 `lastPersistenceError`）；共享 prefs `linkGeneralPrefs` 存全局开关及 `pub.<id>.uri/.name`；发布账本 `publication.v1` 与 MediaStore `IS_PENDING` 保证不重复发布。 |
| 写入者 | `GeneralDownloadManager` 同步方法/同步块（锁 `this`）；工作线程在锁内先核对 `t.runToken == token` 才更新状态（迟到 worker 直接 return）；`Session` 对象持有单调 `token` 防旧前台服务 `tick` 回调覆盖新会话。 |

## 二、发现并已修复的问题（最小改动，保留 Glasmio 视觉与历史数据）

1. **Glasmio 底栏与 ViewModel 导航断开（真机分享暴露）**：`GlasmioPreviewApp` 用本地 `activeTab` 状态，外部分享 `ACTION_SEND` 或 `viewModel.navigate(TASKS)` 改 `uiState.tab` 后界面不跳页（实测分享后仍停队列页）。
   - 修复：`UiEvent` 增加 `NavigateTo(MainTab)`，`LinkViewModel.navigate` 发出事件，`GlasmioPreviewApp` 在已有 `events.collect` 中消费映射到 `PreviewTab`/`SubPage`；`MainActivity` 的穷尽 `when` 补对应分支。视觉零改动。
2. **逐项结果说明缺失**：`ShareParser` 按契约合并重复 URL（共享 10 行夹具锁定不改），导致用户在界面上看不到重复行的说明；确认弹窗只有汇总数字。
   - 修复：`LinkPlanner.Result` 新增只增字段 `outcomes` 与 `outcomesText`（按原输入顺序逐项说明「有效直链 / 与前面重复已合并不重复入队 / 格式无效或未识别已忽略」，原 `items`、`validCount`、`summaryText` 完全不变，`CoreChecks`/`CnMediaChecks`/`check_parser` 原断言全过）。`DirectBatch.Plan` 新增 `itemNotes`/`itemNotesText`，`BatchConfirmModal.Confirm` 携带并由 `DialogsAndSheets` 批量弹窗展示「逐项说明」。
3. **Glasmio 队列卡无法单独管理失败/完成项**：`QueueTaskCard` 只画暂停/继续/打开圆钮，`TaskSnapshot` 已有的 `canDiscard/canResetCheck/canForget` 没接 UI，用户只能点会影响多行的全局「移除空闲任务」。
   - 修复：卡片内补克制的次要 `TextButton`「移除任务 / 移除记录 / 重置核对」（仅在模型对应 flag 为 true 时显示），走原有 `requestDiscard/confirmDiscard`、`requestForget/confirmForget`（只删索引保留文件）、`requestResetCheck` 安全接口。

## 三、逐验收项记录（分支拆分，部分完成不整行勾选）

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S01-1a 离线分享与粘贴解析、中文换行、逐项说明 | 2 条不同 HTTPS `.mp4` + 1 重复 + 纯中文无效行 + 非法端口 `:0` 链接，CRLF 混排与全角逗号 | 5 条逐项 outcome：恰好 2 有效、1 重复合并说明、2 无效忽略说明；空/纯文本不生成可下载项 | 离线通过 | `android/tests/S01IdentityChecks.java`、`check_s01_identity.py`（`PASS 22 S01-1 identity/confirm checks`） | 未取证 | 无 |
| S01-1b 离线双击确认与修改输入旧确认失效 | `DirectBatch.Confirmation` 票据代次与引用消费；模拟 IO 迟到 `present` 与二次 `consume` | 第一次 `consume` true、双击第二次 false；改输入 `invalidate` 后旧 ticket `present`/`consume` 均 false；已入队链接重导入被 `queued` 索引判重复 0 新增；失败项 `uncommit` 只补失败 | 离线通过 | 同上；`check_a09.py`（含 CoreChecks/BatchChecks 原断言）全绿 | 未取证 | 无 |
| S01-1c 真机系统分享、逐项说明弹窗与确认入队 | RMX2176 Glasmio；`adb am start -a ACTION_SEND` 投递 2 个指向手机 `127.0.0.1:9` 关闭端口的唯一 HTTPS URL + 1 重复 + 1 中文无效行；全选 → 核对下载 → 加入队列 | 自动切回首页显示 2 张有效直链卡；弹窗显示 `将新增 2 个文件` 及逐项说明「第1项将新增入队 / 第2项将新增入队 / 第3项不可下载已跳过」；确认后自动跳队列且恰好新增 2 行任务（连接拒绝失败，`已完成 17` 不变、0 成品文件） | 实机通过 | `S01/device-05-share-nav-fixed.png`、`device-06-batch-modal-notes.png`、`device-07-after-enqueue-two.png` | 与 Windows 批量摘要规则同向，交互按手机卡片确认 | 测试卡已通过新加的「移除任务」按钮精确删除 |
| S01-1d 真机修改输入/新输入使旧弹窗失效 | 真机打开 2 直链 `核对下载` 弹窗后再投递新链接分享输入 | 旧弹窗被关闭，新链接出现在首页草稿，旧草稿的 `g1/g2` 与 `h1/h2` 均未入队 | 实机通过 | 设备 UIAutomator 记录（队列仅原 2 个测试行，弹窗关闭 True） | 未取证 | 纯键盘逐字编辑输入框在中文输入法和 ADB 下不稳定，采用与新输入等价触发的 `identify→resetParsedState→confirmation.invalidate` 路径实测，底层票据单测覆盖逐字 `onInputChange` |
| S01-1e 粘贴入口（非分享） | 离线 `LinkPlanner.plan` 同一路径 + 真机分享等价路径 | 粘贴 `identify` 与 `handleIncomingShareText` 最终同走 `LinkPlanner.plan` + 同一 `batch`/`confirmation` 票据逻辑 | 离线通过 | `LinkViewModel.kt:404-410`、`LinkViewModel.kt` `handleIncomingShareText` | 未取证 | 系统剪贴板写入受 Android 12 shell 限制未直接注入剪贴板，真机用文本输入等价路径 |
| S01-2a 媒体队列离线：A 下 B 排、取消 B、连点两次继续 A ×10 轮 | 127.0.0.1 真实回环 HTTP 服务 + 真实 `TransferQueue` + 真实 `RangeFile.download`（3 MiB 慢源分块、强 ETag） | 10 轮全部：B 取消后 `accept/begin` 拒绝，**B HTTP 请求总数=0**；A 双点恢复并发争抢只 1 个 token 成功，旧 `startToken` 失效；同时并发 writer 最大=1；恢复发出非零 `bytes=N-` Range，最终 SHA-256 与源一致 | 离线通过 | `android/tests/S01QueueLiveChecks.java`、`check_s01_live.py` | 与 Link 单写入者保护一致；未做竞品同机对测 | 无 |
| S01-2b 普通文件队列离线：同上 10 轮 | 真实 `GeneralDownloadManager`（`maxConcurrent=1`、桩 Android Context/连接）驱动 10 轮 A 流 + B 排队取消 + 暂停中双点 `resume` | B 网络 body 打开数累计 **0**；A 每轮只完成一次发布进入 `completed`（双 `resume` 只置 `resumePending` 不并发新 writer）；`runToken` 阻挡迟到回调（50 项断言通过） | 离线通过 | `android/tests/S01GeneralChecks.java`、`check_s01_general.py`（`PASS 50`） | 未取证 | 无 |
| S01-3a 离线 10 项固定第 3 项失败与重启仅补第 3 项至 10 份 | 回环源 10 个独立内容文件，第 3 项首轮 HTTP 403；记录磁盘 `Properties` 模拟持久任务索引与 `TaskIndex.finished` | 首轮恰好 9 项发布一次（无重名覆盖 move），第 3 项无 `.file`；新建 `TransferQueue` 重载持久表模拟进程重启 → 选中重试集合恰为 `[3]`，其余 9 项请求增量=0；第 3 项重试成功后 `published` 目录恰好 10 个文件、10 个预期文件名、10 份 SHA-256 全匹配 | 离线通过 | `S01QueueLiveChecks.java`；任务表 `.tmp/android-alignment/S01/s01-live-task-table.txt` | 与 Windows 回执去重思想一致；未做竞品同机对测 | 无 |
| S01-3b 真机 10 项排队与首轮 9 项各发一次、第 3 项固定失败 | RMX2176 Glasmio；分享 10 条（k=3 指向手机 `127.0.0.1:9` 不可达，其余 9 条为 B 站官方 CDN 封面加不同 query 唯一 ID）；全选 → 核对下载（10 项） → 加入队列 | 弹窗显示 `将新增 10 个文件` 与 10 行逐项说明；首轮完成 `已完成` 由 17 变为 **26**；`Download/Link` 恰好新增 9 个不同文件名 `.jpg`（自动候选名 `(1)`~`(8)` 防覆盖），每项回执 `.file` 均存在；第 3 项失败无 `.file` | 实机通过 | `S01/device-s013-modal-10.png`、`device-s013-after-pass1.png`、`before_files.json`、`created_files.json` | 未取证 | 无 |
| S01-3c 真机冷启动（杀进程重启）不重复下已完成项、仅重试第 3 项复用原 ID | 上述首轮后 `am force-stop app.link.mobile` 冷启动，再重导入第 3 项 URL 触发单独重试 | 冷启后 `已完成 26` 保持；9 个新文件的 **size 与 mtime 全部未变**、目录新增文件集不变（9 项零重写零新副本）；用户原暂停任务 `.paused=true` 保留。重导入第 3 项走单独「下载到 Download / Link」后持久 `.name` 任务总数维持 33 不变（复用原任务 ID，无第 11 张卡），9 项 `.file` 回执全部未变、文件 0 新增 | 实机通过 | `S01/device-s013-after-cold-restart.png` 与脚本读取 `linkTransfers.xml` 统计输出 | 与「成品不重复下载」准则一致 | 无 |
| S01-3d 真机第 3 项重试成功后最终恰好 10 份 | 需第 3 项 URL 首次失败后第二次在真机可成功下载 | 受手机 `usesCleartextTraffic=false` 及无受信自签本地 TLS 端点限制，真机第 3 项固定地址 `127.0.0.1:9` 在重试时按预期再次连接拒绝（9 项成品未受影响）；第 10 份落盘闭环已在 S01-3a 离线回环完整验证。ColorOS 对安装独立 `androidTest` 包弹出拼图滑块「安全验证」，已主动取消不绕过 | 受阻（仅「重试后第 10 份落盘」真机分支；其余真机子项均实机通过） | 真机受阻截图参考清理记录；离线 10 份证据见 S01-3a | 未取证 | 如需真机闭环：提供装有可信任测试 CA 证书的网络安全测试设备，或在设备上开启受信任的本地测试服务端后复跑 |

## 四、变更文件清单（S01 范围；不含并行 worker 独立新增模块）

- 生产源码/前端：
  - `android/src/app/link/mobile/LinkPlanner.java`（新增 `outcomes` 与 `outcomesText`，兼容原构造与计数）
  - `android/src/app/link/mobile/DirectBatch.java`（新增 `Plan.itemNotes` 与 `itemNotesText`，原 4 参构造保留）
  - `android/compose/app/link/mobile/LinkViewModel.kt`（`BatchConfirmModal.Confirm.itemNotes`、`UiEvent.NavigateTo`、`navigate` 发导航事件；`prepareBatchSummary` 传 `itemNotesText(12)`）
  - `android/compose/app/link/mobile/ui/components/DialogsAndSheets.kt`（批量确认弹窗显示逐项说明）
  - `android/compose/app/link/mobile/ui/glasmio/GlasmioPreviewApp.kt`（消费 `UiEvent.NavigateTo`；`QueueTaskCard` 补 `canDiscard`/`canForget`/`canResetCheck` 次要按钮；`MainActivity` 同步补 `when` 分支）
- 新增测试：
  - `android/tests/S01IdentityChecks.java` + `check_s01_identity.py`（22 项）
  - `android/tests/S01QueueLiveChecks.java` + `check_s01_live.py`（媒体队列 10 轮 + S01-3 重启 10 份）
  - `android/tests/S01GeneralChecks.java` + `check_s01_general.py`（真实 `GeneralDownloadManager` 50 项）
- 防回归已串行跑通：`check_a08.py`（5 套件）、`check_a09.py`（6 套件 257 项）、`check_parser.py`（共享 10 行契约）、`check_general_manager.py`、`check_general_download.py`（50 项 + 回环续传/416/断点写失败反例）。

## 五、构建与 Lint 现状（如实记录）

- `assembleDebug` 多次串行通过（最近一次 33s，`-Xmx1024m`、Kotlin in-process、`--no-daemon`，全部经 `run_serial.py` 单任务锁与 `FreeVirtualMemory >= 6 GB` 门控运行）。
- `lintDebug` 未通过：报告 16 个 error 中有 **14 个为前序未提交 Glasmio/minSdk 升级与依赖版本检查引入的既有项**（`GradleDependency`/`NewerVersionAvailable`/`UseTomlInstead`、HomeCommandDock `ConfigurationScreenWidthHeight`、ComicScreen `UnusedBoxWithConstraintsScope`/`FrequentlyChangingValue`、`DataExtractionRules`、三处 `ObsoleteSdkInt`、`VectorPath`、WorkPoster `UseKtx`），另有 2 个是本批临时仪器测试自定义 `X509TrustManager` 触发（该测试代码已删除，仪器方案已撤）。**未通过更新 `lint-baseline.xml` 或关闭 lint 规则掩盖这 14 项**，留给界面/构建专项统一处理；`assembleDebug` 不受影响。

## 六、已知风险、回退与下次首个动作

- 已知风险：同 URL 多个 query 参数构造的 9 个任务原始展示名相同（发布文件名由 `Publication` 自动候选重命名 `(1)`~`(8)` 保证不覆盖），批量弹窗 `itemNotes` 里文件主体长哈希显示前 32 字符，后续可给同名不同 query 任务在批量核对时附短序号便于肉眼区分。
- 回退方法：用 `.tmp/android-alignment/backup-baseline/<相对路径>` 覆盖还原 S01 修改的既有文件（`LinkPlanner`、`DirectBatch`、`LinkViewModel`、`DialogsAndSheets`、`GlasmioPreviewApp`、`MainActivity`），删除本批新增测试文件即可；无需也不应执行 git reset。用户数据未受影响，回滚不需要清理任何任务数据。
- 下一卡首个动作（S02）：核对 S01 交接，检查 `TransferService`、`GeneralTransferService`、`TransferWakeLock`、`ServiceExit` 及 `NetGuard` 在断网 60s（连续 8 次采样无写入、恢复非零 Range）、手停隔离与普通文件离线 15 分钟转暂停逻辑上的离线可测缺口并先写最小复现。
