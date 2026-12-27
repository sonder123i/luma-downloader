# ANDROID-ALIGN-S17-20261227 · S17 订阅触发去重、冷却与失败退避规则模型

- 计划：[S17](../plans/android-alignment/S17.md)（S17-2 首次基线、增项去重、手动/订阅同时命中每项最多一单、重启不重复；S17-3 自动化默认关闭/预算/仅 Wi-Fi/权限/紧急停用）。
- 源码基线：当前工作树（2026-12-27）。本轮只新建 4 个文件，未修改任何现有代码或既有报告。
- 实际包摘要：本轮未构建、未安装、未更新 `dist`；无新增 APK。
- 结论边界：受任务约束未执行 `java`/`javac`，纯内存规则模型与断言状态为**开发中（代码已写，待主对话串行 JVM 复跑）**；仅实现离线规则逻辑，不改/不接智能资源库、订阅调度或自动入队链路。

## 验收表（README 七列格式）

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S17-2 首次检查基线水位与纯 dry-run 预览 | `onlyNewAfterMs` 基线；规则禁用；连续两次仅 `evaluate` 不 `commitRun`；基线旧作/不可用/重复候选分类 | 预期 `enabled=false` 返回全 0 且 `triggered=false`；发布时间 ≤ 基线旧作始终计 `skippedBaselineOrOldCount` 且不写入 `seenIds`；`evaluate` 连续两次结果完全相同、`seenCount=0`、`lastTriggeredAtMs=-1`、无冷却，不污染账本。实际：代码与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `android/src/app/link/mobile/SubscriptionTriggerRules.java`；`android/tests/S17SubscriptionChecks.java` 第 1～3 节；`android/tests/check_s17_subscription.py` | 对齐 S17-2 首次基线语义；未接后台定期检查/自动入队 | 主对话串行运行 `check_s17_subscription.py` |
| S17-2 订阅候选分类与上限/排序确定性 | 10 候选：2 unavailable + 3 基线旧作 + 3 有效新作 + 2 同批重复 stableId；`maxItemsPerRun=2`；乱序输入 | 预期 `skippedUnavailableCount=2`、`skippedBaselineOrOldCount=3`、`skippedDuplicateCount=2`（含同批重复），`maxItemsPerRun=2` 时 `accepted=[new-c,new-a]`、`skippedOverLimitCount=1`；有效新作按 publishTime 升序、同时间按 stableId 字典序，两次乱序输入结果相同。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S17SubscriptionChecks` 第 3、5 节；`Engine.evaluate` | 对齐每项去重与确定性排序；未接实际来源解析 | 主对话串行复跑 |
| S17-2 两阶段提交、冷却与部分失败补下 | 首次 3 项 `commitRun` 成功 2/失败 1（attemptedCount=3）；冷却期内/边界 evaluate；冷却后再评估；全部已见后评估 | 预期 `evaluate` 只读不改账本；`commitRun` 仅把 succeeded 加入 `seenIds`、更新 `lastTriggeredAtMs`，failed 保持未 seen；冷却 `now-last < cooldownMs` 内 `inCooldown=true`、`triggered=false`、所有计数 0 且不消费候选；冷却后成功项走 duplicate，仅失败项再次进入 accepted；边界相等即可触发；全部已见后 `triggered=false` 且全计 duplicate；`attemptedCount=0` 提交也可建立冷却。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S17SubscriptionChecks` 第 4 节；`commitRun/isInCooldown/cooldownUntilMs` | 对齐“手动与订阅同时命中去重、失败补下、不重复轰炸”；未接持久化账本/重启恢复 | 主对话串行复跑；跨进程持久化待接入 |
| S17-3 连续失败退避与暂停提示 | 连续 `recordSourceFailure` 1～6 次；`recordSourceSuccess`；再次 5 次后 `resetFailures` / `manualReenable` | 预期连续失败 4 次不暂停、达 `FAILURE_PAUSE_THRESHOLD=5` 时 `shouldPauseRule=true`，超过仍 true；成功回执清零失败计数并解除暂停；reset/manual 人工恢复清零。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S17SubscriptionChecks` 第 6 节；`recordSourceFailure/recordSourceSuccess/shouldPauseRule/resetFailures/manualReenable` | 对齐坏源/授权失败不无限刷请求提示；未接 UI 暂停/人工恢复开关 | 主对话串行复跑 |
| S17-1 智能资源库隔离导入/筛选/SAF/移除记录 | 六类回执重启计数、隐藏勾选、SAF 重定位、移除记录不删成品 | 预期由主对话接入 `SmartLibraryIndex`/`SmartLibraryAndroidBridge`/`SmartLibraryScreen` 后真机与索引测试验证。实际：未开始（本纯规则模块不涉及该链路） | 未开始（待主对话接线与真机验证） | 待主对话接入后记录 | 未取证竞品 | 主对话按 S17 卡实现并真机复测 |
| S17-3 自动执行/每日预算/仅 Wi-Fi/权限撤销/紧急停用/重启不重复 | 后台调度真实触发，自动入队、预算、网络策略、权限撤销、紧急停用与跨重启去重 | 预期关闭自动化后零自动入队、私密来源不日志。实际：未开始（本模块只提供规则判定与内存账本，不启动后台任务、不自动入队、不实现跨进程持久化与网络/权限策略） | 未开始（待主对话接线与真机验证） | 待主对话接入 `SmartLibraryIndex`/后台调度后记录 | 未取证竞品 | 主对话后续接线后真机复测 |

## API 契约（两阶段读写分离）

入口类 `app.link.mobile.SubscriptionTriggerRules`（嵌套 `Rule`/`Item`/`Decision`/`Engine`）：

- `Rule(String ruleId, String sourceKey, boolean enabled, int maxItemsPerRun, long cooldownMs, long onlyNewAfterMs)`
  - `ruleId`/`sourceKey` 非空；`maxItemsPerRun >= 1`；`cooldownMs >= 0`；`onlyNewAfterMs` 为基线水位（`publishTimeMs > onlyNewAfterMs` 才视为新作）。
- `Item(String stableId, long publishTimeMs, String title, boolean available)`：`stableId` 非空，`title` 为空时存 `""`，仅内部匹配不进入任何拒绝输出。
- `Decision(List<String> acceptedStableIds, int skippedDuplicateCount, int skippedBaselineOrOldCount, int skippedUnavailableCount, int skippedOverLimitCount, boolean triggered, boolean inCooldown)`；`acceptedCount()`。
- `Engine`（所有方法 `synchronized`，时间完全由参数 `nowMs` 传入，不读系统时钟）：
  - `Decision evaluate(Rule rule, List<Item> candidates, long nowMs)`：**严格只读**，不修改任何账本状态。规则禁用 → 全 0/accepted 空/`triggered=false`/`inCooldown=false`。首次从未触发无冷却；冷却内（`nowMs - lastTriggeredAtMs < cooldownMs`）→ 全 0/accepted 空/`triggered=false`/`inCooldown=true`，不消费新条目。过滤优先级：`!available` → 历史 `seenIds` 重复 → 同批重复 `stableId` → `publishTimeMs <= onlyNewAfterMs` 基线旧作 → 有效新作；基线旧作**不加入 `seenIds`**，以后仍稳定计 `skippedBaselineOrOldCount`；有效新作按 `publishTimeMs` 升序、同时间 `stableId` 字典序排序，取前 `maxItemsPerRun`，其余计 `skippedOverLimitCount`；`triggered = !accepted.isEmpty()`。
  - `void commitRun(Rule rule, long nowMs, List<String> succeededIds, List<String> failedIds, int attemptedCount)`：真实执行后提交。`attemptedCount >= 0`；`succeededIds` 与 `failedIds` 不能重叠；更新 `lastTriggeredAtMs=nowMs` 与 `hasTriggeredBefore=true`，仅把 `succeededIds` 加入 `seenIds`；`failedIds` 不加入从而下次 `evaluate` 可补下。`attemptedCount=0` 也可提交以建立冷却（用于“本轮触发但 0 命中”的检查节奏）。
  - `boolean isInCooldown(Rule rule, long nowMs)`：仅启用规则且已触发且 `nowMs - lastTriggeredAtMs < cooldownMs` 为 true。
  - `long cooldownUntilMs(Rule rule, long nowMs)`：从未触发返回 `nowMs`，否则返回 `max(nowMs, lastTriggeredAtMs + cooldownMs)`（溢出饱和 `Long.MAX_VALUE`）。
  - `int recordSourceFailure(String ruleId)`（递增连续失败计数）、`void recordSourceSuccess(String ruleId)`（清零）、`boolean shouldPauseRule(String ruleId)`（连续失败 `>= 5` → true）、`void resetFailures(String ruleId)` / `void manualReenable(String ruleId)`（人工恢复清零）。
  - 只读查询：`consecutiveFailures(ruleId)`、`seenCount(ruleId)`、`isSeen(ruleId, stableId)`、`lastTriggeredAtMs(ruleId)`（从未触发 `-1`）。

## 变更文件清单（全部新建，未修改现有文件）

- `android/src/app/link/mobile/SubscriptionTriggerRules.java`：纯 JDK 订阅规则、两阶段评估/提交、冷却与失败退避模型。
- `android/tests/S17SubscriptionChecks.java`：离线 JVM 断言，覆盖禁用/dry-run、10 候选分类与上限、确定性排序、部分成功补下/冷却边界、全已见无触发、0 命中冷却提交、连续失败熔断与人工恢复、参数校验。
- `android/tests/check_s17_subscription.py`：独立检查脚本（`JAVA_HOME`/`shutil.which`/`D:/jdk21/bin` 回退；`javac -J-Xmx256m`、`java -Xmx256m -ea`；各 `timeout=60`；临时目录位于 `.tmp` 自动清理）。
- `docs/history/ANDROID-ALIGN-S17-20261227.md`：本报告。

未触碰 `SmartLibraryIndex.java`、`SmartLibraryAndroidBridge`、`SmartLibraryScreen`、`docs/NEXT.md` 等现有文件。

## 测试命令与结果

- 命令（仓库根目录，主对话串行执行）：
  - `.venv/Scripts/python.exe android/tests/check_s17_subscription.py`（或 `python android/tests/check_s17_subscription.py`）
- 脚本只编译 `SubscriptionTriggerRules.java` + `S17SubscriptionChecks.java`；成功输出 `PASS <n> S17SubscriptionChecks` 与 `PASS S17 offline subscription trigger rules checks`。
- 实际结果：**未运行**（任务禁止执行 `java`/`javac`）。已静态自查：仅 `java.*` import；括号/字符串定界平衡；检查脚本 Python AST 语法通过；断言逐条计数。

## 未接线部分与后续建议

- 本模块**不**执行后台定时检查、不自动入队、不读取真实作者/合集来源、不持久化 `seenIds`/冷却/失败计数到磁盘；跨进程重启不重复需后续把 `seenIds`/`lastTriggeredAtMs`/`consecutiveFailures` 写进任务/智能资源库存储并在启动时恢复（当前 `Engine` 为纯内存实例）。
- 自动执行默认关闭由上层控制：`Rule.enabled` 只是规则自身开关，主对话接入 `SmartLibraryIndex`/`SmartLibraryAndroidBridge`/`SmartLibraryScreen` 时还需总自动化开关、每日预算、仅 Wi-Fi、权限撤销与紧急停用；关闭自动化时不得调用 `commitRun`/入队。
- 订阅与手动同时命中同一 stableId 时，上层应先用共享去重账本检查；本模块保证单规则同一 stableId 提交成功后不再进入 accepted，失败项可补下；来源标题/URL 不进入本模型日志/输出。
- 连续失败 5 次仅通过 `shouldPauseRule` 提示暂停，是否真正停用自动调度由上层结合人工 `manualReenable`/`resetFailures` 决策；建议 UI 同时展示失败计数与人工恢复入口。

## 已知风险与回退

- 风险：未实际运行 `javac`，可能存在编译细节或断言差异；主对话运行 `check_s17_subscription.py` 后确认。
- 风险：`evaluate` 为只读预览，调用方必须只在真正执行后调用 `commitRun`，否则冷却/去重不生效或可能重复下载；建议上层封装成固定两步并在 `commitRun` 前完成入队结果收集。
- 风险：基线旧作不加入 `seenIds`，每次评估都会按时间重新计入 `skippedBaselineOrOldCount`（按需求固定此稳定语义）；若未来 `onlyNewAfterMs` 动态前移，旧作处理语义由上层统一更新规则基线。
- 回退：本轮只新增 4 个文件，删除这 4 个新增文件即可完全回退，不影响现有资源库、订阅或队列数据。
