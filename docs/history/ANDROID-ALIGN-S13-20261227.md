# Android 对齐计划 S13 · 高级队列公平调度内核（Aging + 多并发槽）

- 日期：2026-12-27
- 源码基线：`E:\link` 当日工作树；本轮**只新建 4 个文件，未修改 `GeneralDownloadManager.java` 或任何现有文件，未运行 JVM/真机/网络测试、未执行 git 写操作、未构建 APK**。
- 本地状态：开发中（代码已写，待主对话串行 JVM 复跑）。
- 对应任务卡：`docs/plans/android-alignment/S13.md`（S13-1 排队优先级与任务控制、S13-2 限速/定时、S13-3 重启调度与策略持久化）。本模型只覆盖 S13-1/M1 防饥饿的纯调度策略部分；不改变现有任务状态表。

## 新增文件

| 文件 | 作用 |
|---|---|
| `android/src/app/link/mobile/FairQueueScheduler.java` | 纯 JDK 确定性调度内核：aging 有效优先级、全局/单来源并发槽、出队选择、暂停/恢复/取消/完成、FIFO 快照 |
| `android/tests/S13FairQueueChecks.java` | 离线断言：公式边界、时钟回拨、防饥饿对比、单来源上限、FIFO、槽位统计、暂停/恢复保留 boost、重复 id 等 |
| `android/tests/check_s13_fair_queue.py` | 串行 `javac -J-Xmx256m`/`java -Xmx256m`，各 60 秒超时，`.tmp/` 临时目录自动清理 |
| `docs/history/ANDROID-ALIGN-S13-20261227.md` | 本独立报告 |

## 公开 API 签名（`package app.link.mobile`）

```java
public final class FairQueueScheduler {
    public static final int MIN_PRIORITY = 0;
    public static final int MAX_PRIORITY = 10;
    public static final int DEFAULT_MAX_BOOST_STEPS = 10;
    public static final int EFFECTIVE_CAP_LIMIT = 15;
    public static final int DEFAULT_MAX_CONCURRENT = 3;
    public static final int DEFAULT_PER_SOURCE_LIMIT = 2;
    public static final long DEFAULT_AGING_INTERVAL_MS = 1000L;
    public static final int CONCURRENCY_LIMIT_MAX = 32;

    public FairQueueScheduler();
    public FairQueueScheduler(int maxConcurrent, int perSourceLimit, long agingIntervalMs);
    public int maxConcurrent();
    public int perSourceLimit();
    public long agingIntervalMs();

    public enum Status { QUEUED, RUNNING, PAUSED, CANCELLED, DONE }

    public static final class JobView {
        public final String id;
        public final int priority;             // 与 basePriority 同为 clamp 后的基础优先级
        public final int basePriority;
        public final int effectivePriority;
        public final Status status;
        public final long queuedSinceMs;
        public final long startedAtMs;         // 最近一次启动时间，未启动 -1
        public final long doneAtMs;            // DONE/CANCELLED 时间，否则 -1
        public final String sourceKey;
        public final long submittedOrder;
        public final long createdAtMs;
        // 所有字段均有同名访问器
    }

    public static int effectivePriority(int basePriority, long queuedSinceMs,
                                        long nowMs, long agingIntervalMs);
    public static int effectivePriority(int basePriority, long queuedSinceMs,
                                        long nowMs, long agingIntervalMs, int maxBoostSteps);

    public synchronized boolean enqueue(String id, int basePriority, String sourceKey, long nowMs);
    public synchronized JobView pickNext(long nowMs);
    public synchronized List<JobView> pump(long nowMs);
    public synchronized List<JobView> tick(long nowMs);
    public synchronized List<JobView> tick(); // 使用最近注入时间
    public synchronized boolean pause(String id, long nowMs);
    public synchronized boolean resume(String id, long nowMs);
    public synchronized boolean cancel(String id, long nowMs);
    public synchronized boolean complete(String id, long nowMs);
    public synchronized List<JobView> snapshot();
    public synchronized List<JobView> snapshot(long nowMs);
    public synchronized JobView job(String id, long nowMs);
    public synchronized JobView job(String id);
    public synchronized int runningCount();
    public synchronized int runningCount(String sourceKey);
}
```

## 老化公式与规则

- 基础优先级 `basePriority` 在入队/纯函数中 **clamp 到 `[0, 10]`**；`JobView.priority` 与 `basePriority` 均返回 clamp 后值。
- 纯函数（`agingIntervalMs > 0`）：
  ```text
  waited = max(0, nowMs - queuedSinceMs)        // nowMs < queuedSinceMs 按 0，防时钟回拨负 boost
  boost = min(maxBoostSteps, waited / agingIntervalMs) // 整除：恰好满 interval 才 +1
  effectiveCap = min(15, basePriority + maxBoostSteps) // 默认 maxBoostSteps=10
  effectivePriority = min(effectiveCap, basePriority + boost)
  ```
  `agingIntervalMs <= 0` 时关闭老化（返回 base）；`maxBoostSteps <= 0` 同样不提升。
- 调度器内累计规则：
  - 入队/恢复后 `queuedSinceMs=nowMs`，`savedBoost` 保留历史已固化 boost；
  - `RUNNING`/`PAUSED`/`CANCELLED`/`DONE` 停止新增等待老化，最终 `effective = min(effectiveCap, base + savedBoost)`；
  - 进入 `RUNNING` 或从 `QUEUED` 进入 `PAUSED` 时把当前 `waitBoost` 固化进 `savedBoost`；
  - `resume`：`PAUSED → QUEUED`，保留 `savedBoost`，将 `queuedSinceMs` 重置为 `nowMs`；之后 `totalBoost = min(maxBoostSteps, savedBoost + 新一轮等待 boost)`，`effective = min(effectiveCap, base + totalBoost)`（不白等，也不超过封顶）；
  - `pause(RUNNING)` 释放占用的槽位并标 `PAUSED`；`cancel` 对 `QUEUED/PAUSED/RUNNING` 标 `CANCELLED` 并释放 RUNNING 槽位；`complete` 只接受 RUNNING → DONE；
  - `snapshot()` 使用最近一次注入的 `nowMs`（所有带时间入参的变更/pump/pick 更新；`snapshot(nowMs)` 可显式指定时间），按 `effectivePriority` 降序、同分 `submittedOrder` 升序（FIFO）返回不可变视图；包含未移除的 DONE/CANCELLED 记录。

## 防饥饿与多来源公平论证

1. **单来源上限**：`perSourceLimit` 独立于全局 `maxConcurrent`；`pump`/`pickNext` 在选择时实时统计各 `sourceKey` 的 RUNNING 数（不维护易漂移的独立计数器），某来源达到上限后跳过其候选，把空槽让给其它来源，防一个慢站/网盘占满全部槽位。
2. **老化防饥饿**：默认 `maxBoostSteps=10`、全局有效上限 15。低优先级 `base=1` 最高可升到 `min(15,1+10)=11`；持续新进入的 `base=10` 任务有效值保持 10。等待满 9 个 interval 时 `1+9=10` 即与新高优先级同分，凭借更早的 `submittedOrder` FIFO 胜出（即使等到第 10 个 interval 也至少 `11>10`）。因此只要全局槽位在有限时间内释放，低优先级任务等待最多约 9～10 个 aging interval 即会被选中，不会被持续高优先级流无限饿死。
3. **高优先级仍有意义**：`base=10` 的封顶为 `min(15,10+10)=15`，高于低优先级上限 11；高优先级仍更快获得调度并在长时间竞争下保持优势，只是不能无限插队。
4. **确定性**：`pump` 每次只从当前 QUEUED 且来源槽未满的候选中选 `effectivePriority` 最高者；同分按 `submittedOrder` 最小（FIFO）；启动后立即更新 RUNNING 计数再选下一个，直到全局槽满或无候选。输入时间完全由 `nowMs` 注入，无系统时钟/随机/sleep，可离线复现。

## 与 S13 验收编号对齐的测试状态

| 编号 | 范围 | 本轮状态/证据 |
|---|---|---|
| S13-1 离线调度内核 | aging 公式、时钟回拨、防饥饿循环模拟、全局/单来源并发槽、FIFO、暂停/恢复/取消/完成、重复 id | 开发中（代码已写，待主对话串行 JVM 复跑）——`FairQueueScheduler.java`、`S13FairQueueChecks.java`、`check_s13_fair_queue.py` |
| S13-1 真机/接入 | 100 行清单重复/无效预览计数、排队调优先级不破坏在途区间 | 未开始（待主对话接入与真机复测） |
| S13-2 限速与定时 | 稳定源 60 秒限速与定时延迟 | 未开始（本轮未涉及限速/定时实现） |
| S13-3 重启调度与策略 | 重启去重、Wi-Fi 策略持久化、摘要发布一次 | 未开始（本轮纯内存模型不持久化） |

## 测试与命令

`S13FairQueueChecks` 覆盖：纯函数 `interval-1ms` 不 +1、恰好 interval +1、2 个 interval、封顶 `base+10`/15、时钟回拨、关闭 aging、优先级 clamp；无 aging 时持续新 high 任务令 p1 排队 30 步不运行、有 aging 时 p1 在有限步（约 18 步/9 秒模拟时钟）内变 RUNNING 且 `startedAtMs`/有效优先级正确；`perSourceLimit=1` 时同来源不并发 2 个而补入其它来源；同分 FIFO 快照与出队；`pause` 释放槽位、`resume` 保留已固化 boost 并重起计时、暂停期间不新增老化、新等待满 interval 才再加且总 boost 封顶；`cancel` RUNNING 释放槽位、终态操作返回 false；未知 id / 空 id / 重复 id 安全返回；默认源 `"default"`、优先级 clamp、JobView 初始/运行/完成时间字段；构造参数 1..32 校验与默认值 3/2/1000。

```bash
# 在仓库根目录，使用项目虚拟环境，串行执行
python android/tests/check_s13_fair_queue.py
```

脚本仅编译 `FairQueueScheduler.java` 与 `S13FairQueueChecks.java`；优先 `JAVA_HOME`，其次 `shutil.which`，回退 `D:/jdk21/bin`；`javac -J-Xmx256m`/`java -Xmx256m` 各 60 秒超时；临时目录位于 `<repo>/.tmp/` 并自动清理；成功输出 `PASS S13 fair queue aging and per-source slot checks`，测试末尾打印 `PASS <n> S13FairQueueChecks`。

本轮未执行该脚本，状态：开发中（代码已写，待主对话串行 JVM 复跑）。

## 现有 `GeneralDownloadManager.pump` 对照与最小接线建议（只读核对）

现有实现（`android/src/app/link/mobile/GeneralDownloadManager.java`）：

- `Task` 约 36–66 行：`priority` 默认 1，状态字符串 `ST_QUEUED/ST_RUNNING/ST_PAUSED/ST_CANCELLED/ST_DONE`，`reserved` 表示已占用调度/发布许可；`setPriority`（约 666–669 行）把优先级 clamp 到 `0..2`；`maxConcurrent` 默认 3（约 84 行），`setMaxConcurrent` 夹到 `1..6`（约 547 行）。
- `pump()`（约 688–723 行）：统计 `reserved` 的 `running`/`active`；达到 `maxConcurrent`（或 publisher 的 `maxConcurrent+1`）直接 return；收集 `ST_QUEUED && !reserved` 后按 `priority` 降序、同分 `createdAt` 升序排序（709–712 行），再按顺序 `t.reserved=true; t.status=ST_RUNNING; saveMeta(t); pool.submit(...)`。没有 aging，也没有来源级同时运行计数。

最小引入建议（不改任务持久化状态表）：

1. **保留现有状态机**：`ST_QUEUED` 视为 `QUEUED`、`ST_RUNNING`+`reserved` 视为 `RUNNING`、`ST_PAUSED` 视为 `PAUSED`、`ST_CANCELLED`/`ST_DONE` 视为终态；不新增持久化状态字段，不改变现有 `runToken`/`reserved` 单写者与发布槽 `active` 逻辑。
2. **Aging 计算替换排序键**：在 709–712 行排序比较器处，不再只比 `b.priority` 与 `a.priority`，改为比较 `fairEffectivePriority(task.priority, queuedSinceMs(task), nowMs)`（可复制本模型纯公式，或引入常量 `MAX_BOOST_STEPS=10`、`EFFECTIVE_CAP_LIMIT=15`、`agingIntervalMs` 配置；现有 `Task.priority` 可保持 0..2 clamp，也可逐步放宽到 0..10）。`queuedSinceMs` 可用内存 `Map<String,Long>` 在进入 `ST_QUEUED`/恢复排队时记录；暂停时把已获得 boost 固化到同 map 的 `savedBoost`，恢复时重置排队起点并保留 boost，不改 `task.properties` 持久化字段（进程重启后从 0 boost 开始，符合本纯内存模型边界）。
3. **最小 perSourceLimit**：在 `pump()` 扫描 `reserved` 任务时同时统计每个来源当前运行数（来源 key 可复用 `GeneralFilePlan`/`URL host` 或新增 `Transient sourceKey`，缺省 `"default"`）；候选选择循环中跳过 `runningBySource >= perSourceLimit` 的 queued task，选一个后 `runningBySource++` 再继续填下一个空槽，直到 `running>=maxConcurrent`/`active>=maxConcurrent+1` 或无候选；这样无需改 `Task` 状态表即可防单站占满槽位。
4. **暂停/取消/恢复**：现有 `pause`/`cancel`/`complete` 已分别设置 `ST_PAUSED`/`ST_CANCELLED`/`ST_DONE` 并减少 `reserved`/running 计数；只需在这些转换处同步更新内存 `queuedSinceMs`/`savedBoost`（暂停/恢复固化或保留 boost），`pump()` 选队时只考虑 `ST_QUEUED && !reserved`，不会影响在途区间/已启动任务。恢复时若 `ST_PAUSED → ST_QUEUED` 重置排队起点，保持“不白等但暂停不老化”。
5. **配置与可验证性**：新增可调的 `agingIntervalMs`、`perSourceLimit`（默认 2）与现有 `maxConcurrent`（默认 3）作为 `GeneralDownloadManager` 的内部/设置项；后续离线测试可直接用本模型验证公式与公平性，再在真机 60 秒限速/定时（S13-2）与重启（S13-3）场景补证据。本轮未修改 `GeneralDownloadManager.java` 或其他现有文件。
