# ANDROID-ALIGN-S03-BUDGET-20261227 · 防多层重试放大的重试预算器 RetryBudget

- 计划：[S03](../plans/android-alignment/S03.md)（S03-2 429 退避与无无限重试）、[S07](../plans/android-alignment/S07.md)（下载稳定性）。
- 源码基线：当前工作树（2026-12-27）。本轮只新建 4 个文件，未修改任何现有源码、测试、构建或交接文件。
- 实际包摘要：本轮未构建、未安装、未更新 `dist`；无新增 APK。
- 结论边界：受任务约束未执行 `javac`/`java`，状态为**开发中（代码已写，待主对话串行 JVM 复跑）**；测试与脚本仅做静态语法/定界自查，不代表离线通过。

## 验收与范围表

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S03-2/S07 重试预算边界 | `Policy.standard()`、非法参数、自定义 policy；`recordAttempt` 前 N 次成功第 N+1 次拒绝；时间预算 `elapsed >= maxElapsedMs` 提前耗尽 | 预期默认 `maxTotalAttempts=4` 对齐现有“首次+最多 3 次重试”；拒绝不扣减额度并返回中文原因“已达到最大尝试次数 N，停止重试”或“已超出总重试时间预算 X 秒，停止重试”。实际：代码与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `android/src/app/link/mobile/RetryBudget.java`；`android/tests/S03RetryBudgetChecks.java` 第 1、3、4 节；`android/tests/check_s03_retry_budget.py` | 对齐 429 退避/无无限重试目标；未做 Windows/竞品对测 | 主对话串行运行 `check_s03_retry_budget.py` |
| S03-2 退避与 Retry-After | `computeBackoffMs` 600/1200/2400 封顶、最小退避下限、`maxBackoffMs` 上限、`serverRetryAfterMs` 更大时不被压低；`onFailure` 累计 `totalBackoffMs` 与不可重试 `retry=false` | 预期指数退避从 `max(600ms, minBackoffMs)` 起翻倍并封顶 `maxBackoffMs`；返回 `max(指数退避, serverRetryAfterMs)`，正 `Retry-After` 即使高于 `maxBackoffMs` 也至少满足；不可重试返回 `retry=false, delayMs=0` 且不计退避。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S03RetryBudgetChecks` 第 1、2、5 节；`RetryBudget.onFailure/computeBackoffMs` | 对齐 RangeFile 现有 600ms 起步退避与 429 Retry-After | 主对话串行复跑 |
| S03-2 多线程共享预算不超发 | 8 线程经 `CountDownLatch` 同刻争抢同一个 `Budget` 的 4 次额度 | 预期 `synchronized recordAttempt` 下严格 4 次获准、4 次拒绝、`attemptsUsed()==4`、`remainingAttempts()==0`，拒绝原因一致，不超发。实际：并发断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S03RetryBudgetChecks` 第 6 节 | 纯并发账本；未接入生产下载线程 | 主对话串行复跑 |

## 变更文件清单（全部新建，未修改现有文件）

- `android/src/app/link/mobile/RetryBudget.java`：纯 JDK 不可变 `Policy`、可变同步 `Budget` 账本、`Permit`/`FailureDecision` 结果对象与静态 `computeBackoffMs`；无 IO、无 `sleep`、时间全部由参数 `nowMs` 注入。
- `android/tests/S03RetryBudgetChecks.java`：离线 JVM 断言，覆盖默认/非法策略、尝试与时间预算边界、指数退避封顶、Retry-After 优先、不可重试、累计退避与 8 线程并发限额。
- `android/tests/check_s03_retry_budget.py`：独立检查脚本（`JAVA_HOME`/`shutil.which`/`D:/jdk21/bin` 回退；`javac -J-Xmx256m`、`java -Xmx256m -ea`；两个 subprocess 各 `timeout=60`；临时目录位于 `.tmp` 自动清理）。
- `docs/history/ANDROID-ALIGN-S03-BUDGET-20261227.md`：本报告。

未触碰 `TransferService.java`、`RangeFile.java`、`SegmentedRangeDownloader.java`、`MediaFailover.java`、`docs/NEXT.md` 等现有文件。

## 公开 API 签名与规则

入口类 `app.link.mobile.RetryBudget`（嵌套类型通过 `RetryBudget.Policy` / `RetryBudget.Budget` 引用）：

- `public record Policy(int maxTotalAttempts, long maxElapsedMs, long minBackoffMs, long maxBackoffMs)`
  - 校验：`maxTotalAttempts >= 1`、`maxElapsedMs > 0`、`minBackoffMs >= 0`、`maxBackoffMs >= minBackoffMs`，否则 `IllegalArgumentException`
  - `Policy.of(...)`；默认 `Policy.standard()` = `(4, 30_000L, 500L, 2_400L)`，注释说明与 `RangeFile.download` / `SegmentedRangeDownloader.runSegment` 的 `++retries > 3`（首次+最多 3 次重试）及 600ms 起步对齐
- `public record Permit(boolean allowed, String reason)`
- `public record FailureDecision(boolean retry, long delayMs, String reason)`
- `public static final class Budget`
  - `Budget(Policy policy)`（null 策略抛 `IllegalArgumentException`）
  - `synchronized Permit recordAttempt(long nowMs)`：第一次获准调用记录 `startedAtMs=nowMs`；已用次数达到 `maxTotalAttempts` 拒绝；其后 `nowMs - startedAtMs >= maxElapsedMs` 拒绝；拒绝不扣减额度并返回 `allowed=false` 与中文原因；允许时 `attemptsUsed++`
  - `synchronized FailureDecision onFailure(long nowMs, long serverRetryAfterMs, boolean retryableNodeError)`：记录失败次数/时间；不可重试返回 `retry=false, delayMs=0`；可重试按当前失败次数计算退避，将建议等待累计到 `totalBackoffMs`，返回 `retry=true` 与等待毫秒
  - 只读：`policy()`、`attemptsUsed()`、`remainingAttempts()`、`totalBackoffMs()`、`failureCount()`、`startedAtMs()`、`lastFailureAtMs()`
- `public static long computeBackoffMs(int failureIndex, long serverRetryAfterMs, long minBackoffMs, long maxBackoffMs)`
  - 规则：有效指数基数为 `base = max(600, minBackoffMs)`（超过 `maxBackoffMs` 时先压到上限），第 n 次失败（`failureIndex` 从 1 起，小于 1 按 1）指数部分 `min(maxBackoffMs, base * 2^(n-1))`；最终 `max(指数部分, max(0, serverRetryAfterMs))`，因此 `serverRetryAfterMs > 0` 时至少满足它，即使高于 `maxBackoffMs` 也不向下封顶；`maxBackoffMs` 只封顶指数部分。示例 `min=500,max=2400` → `600/1200/2400/2400`；`min=1000,max=5000` → `1000/2000/4000/5000`；`server=5000,max=2400` → `5000`。

## 测试命令与结果

- 命令（仓库根目录，主对话串行执行，不与重型 Gradle/其他 JVM 测试并发）：
  - `.venv/Scripts/python.exe android/tests/check_s03_retry_budget.py`（或 `python android/tests/check_s03_retry_budget.py`）
- 脚本只编译 `RetryBudget.java` + `S03RetryBudgetChecks.java`；成功输出 `PASS <n> S03RetryBudgetChecks` 与 `PASS S03 offline retry budget checks`。
- 实际结果：**未运行**（任务禁止执行 `java`/`javac` 及调用 Java 的脚本）。已静态自查：仅 `java.*` import；括号/字符串定界平衡；检查脚本 Python AST 语法通过；断言计数在每次 `check`/异常断言中自增。

## 现有重试层级调研与接入建议（只读，未修改生产代码）

当前代码存在的重试层级（只读核对）：

- `RangeFile.download(File, String, Open, Progress, Hook)`（约 166～219 行）外层维护 `int retries=0`：`HttpStatusException` 与 `SocketTimeoutException`/普通 `IOException` 均以 `++retries > 3` 限制（首次+最多 3 次重试），等待 `600L * retries`；429 会缩小并发 `lanes`，`retryAfterSec > 15` 直接抛出，否则用 `retryAfterSec*1000` 等待；不可恢复 `Invalid`/低空间直接抛出。
- `SegmentedRangeDownloader.Job.runSegment`（约 879～992 行）每个分片内部另有 `int retries=0` 与 `MAX_SEGMENT_RETRIES=3`，可重试 `HttpStatusException`、`SocketTimeoutException` 和普通 `IOException` 各自 `++retries > 3` 后 `fail`，`sleepRetry(retries)` 按 `RETRY_DELAY_MS=600L * attempt` 等待；429 直接让整个任务按外层 Retry-After 重试。
- `MediaFailover` 还会按候选节点顺序切换/探测（`retryableNodeError` 决定是否尝试下一节点），但没有与上述循环共享额度；因此外层 4 次 × 分片内层 4 次 × 节点候选数会层层放大。
- `RangeFile.Hook` 已贯穿 `RangeFile.download` → `SegmentedRangeDownloader.download` → `MediaFailover.sample/rank`，并有 `beforeRetry()`（注释明确“Never replenishes the attempt budget”）、`cancelled()`、`openAlternate()`、`initialProbe()`、`track/untrack` 等回调；`TransferService` 的 Hook 实现已负责网络策略等待与取消检查。

建议接入方式（保持默认行为不变）：

1. **用可选 Hook 方法传同一份预算**：给 `RangeFile.Hook` 增加向后兼容的 `default RetryBudget.Budget retryBudget() { return null; }`（或 `default RetryBudget.Budget retryBudget(String rangeKey)` 供分片键使用），默认返回 `null` 时现有 `++retries>3` + `600*retries` 逻辑原样保留；只有 `TransferService` 等调用方显式提供预算实例时才启用新逻辑，不影响 `RangeFile.NONE`、`BiliRouteCheck` 等其他 Hook 实现。
2. **单个逻辑区间共享一份 Budget**：对单文件/单轨直链，在 `TransferService` 或 `RangeFile.download` 入口创建一份 `Budget(Policy.standard())`（用户可选更长策略），通过 Hook 传入并在外层重试、`SegmentedRangeDownloader.download` 回退到 `transfer` 的单轨重试、以及 `MediaFailover` 节点切换中都引用同一实例。对分片下载，每个 `Segment`（区间）各自持有一份预算并随任务保存/恢复（如 `Job` 内按 part index 建 Map；`runSegment` 与针对该 part 的候选切换共享它），避免健康分片互相消耗额度；外层整文件回退时另以当前剩余区间建立/恢复预算。注意不要把“整个多分片文件”粗暴共用一个 4 次额度，否则正常分片的一次抖动会误伤其他分片。
3. **替换点**：所有发起请求/切换节点前调用 `Permit p = budget.recordAttempt(nowMs)`；`p.allowed()==false` 时直接抛出携带 `p.reason()` 的 `IOException`/`HttpStatusException`（保留断点，不假成功）。失败分支用 `FailureDecision d = budget.onFailure(nowMs, retryAfterSec * 1000L, retryable)`：`d.retry()==false` 直接失败（`Invalid`、低空间、不可重试状态/协议错误），否则按 `d.delayMs()` 进入现有可取消等待循环（`sleepRetry`/`beforeRetry` 仍每 50ms 检查 `cancelled()/stop`，不在预算器内 sleep）。`nowMs` 使用单调时钟：Android 用 `SystemClock.elapsedRealtime()`，纯 JVM 可用 `System.nanoTime()/1_000_000L`，不要用会被校时的墙钟。
4. **429 与 Retry-After**：`HttpStatusException.retryAfterSec` 换算毫秒传给 `onFailure`；若保留现有“大于 15s 直接抛出”的产品策略，可在调用 `onFailure` 前保持该判断；若希望统一预算，则让 `FailureDecision.delayMs` 返回服务器值，下一次 `recordAttempt` 会因总时间预算耗尽（如默认 30s）拒绝，不会无限重试。分片内 429 仍先 `mergedRateLimit` 合并冷却并让外层仅观察一次，再计入共享预算，避免每个 lane 各自加一次。
5. **观测与默认保护**：任务错误文案可携带 `Permit.reason()`；日志/状态可记录 `attemptsUsed()` 与 `totalBackoffMs()`（不含 URL/凭据）。在未注入 `Budget` 前，生产行为完全保持现状；注入后 `standard()` 将单区间限制为最多 4 次尝试、30 秒墙钟预算及 600/1200/2400ms 退避，服务器合法 Retry-After 可突破 2400ms 上限但仍受下一次 `recordAttempt` 的墙钟预算约束。

## 已知风险与回退

- 风险：未实际运行 `javac`，可能存在编译细节或断言差异；主对话运行 `check_s03_retry_budget.py` 后确认。
- 风险：退避规则采用“600ms 基数 + `minBackoffMs` 作为下限（`base=max(600,minBackoffMs)`）”以对齐任务示例 `500ms → 600/1200/2400` 与现有 600ms 固定退避；若后续产品希望 `minBackoffMs` 直接作为首次等待（如 500/1000/2000），只需调整 `computeBackoffMs` 一行并同步测试/报告。
- 风险：`onFailure` 将本次建议等待立即计入 `totalBackoffMs`（即使调用方之后因取消未真正 sleep），它是预算账本的“已安排退避累计”；若需要区分“建议/实际等待”，接线时可在调用方另记实际等待，不改本类语义。
- 回退：本轮只新增 4 个文件，删除这 4 个新增文件即可完全回退，不影响现有重试、断点或下载数据。
