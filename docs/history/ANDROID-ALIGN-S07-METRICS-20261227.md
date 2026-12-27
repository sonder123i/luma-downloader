# ANDROID-ALIGN-S07-METRICS-20261227 · S07 下载/探测/重取/空间/合并指标与轨道核验

- 计划：[S07](../plans/android-alignment/S07.md)（S07-1 探测流量/有效字节/重取字节/峰值空间/合并耗时；S07-3 逐轨时长与首中尾解码摘要）。
- 源码基线：当前工作树（2026-12-27）。本轮只新建 4 个文件，未修改任何现有源码、测试或 `docs/history/ANDROID-ALIGN-S07-20261227.md`。
- 实际包摘要：本轮未构建、未安装、未更新 `dist`；无新增 APK。
- 结论边界：受任务约束未执行 `java`/`javac`/`ffmpeg`/`ffprobe`，状态为**开发中（代码已写，待主对话串行 JVM 复跑）**；仅做静态语法/定界/import 自查，不代表离线通过或真机通过。

## 验收与范围表

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S07-1 指标采集与摘要 | 按 `video`/`audio`/`probe` 标签记录 probe/effective/redownload 字节、请求数、429/其他 4xx/5xx、峰值空间；测试 429=2、403/404=2、500/503=2 与 2xx/3xx 不计 | 预期计数准确、负字节抛 `IllegalArgumentException`、峰值空间只增不减且负数忽略；`snapshotAt(nowMs).summaryLine()` 含请求/探测/有效/重取/429/峰值/耗时字段，MB 保留 1 位；`wasteRatio()=redownload/(effective+redownload+probe)`，分母 0 返回 0.0。实际：代码与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `android/src/app/link/mobile/S07TransferStats.java`；`android/tests/S07StatsChecks.java` 第 1～3 节；`android/tests/check_s07_stats.py` | 对齐 S07-1“记录探测流量、有效字节、重取字节、峰值空间与合并耗时” | 主对话串行运行 `check_s07_stats.py` |
| S07-1 阶段耗时 | `begin`/`addEffectiveBytes` 起表；未开始合并耗时返回 -1；注入假时间戳 1000→13000/14000→26000；重复 `mark*` | 预期未开始阶段为 -1 并在摘要显示“未发生”；进行中阶段按 `snapshotAt(nowMs)` 计算当前已耗；重复标记不覆盖首次时间戳；结束后耗时固定为 `finished-started`（下载 12.0s、合并 12.0s）。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S07StatsChecks` 第 2～3 节；`Meter`/`Snapshot` | 时间全部由参数注入，不读墙钟、不 sleep | 主对话串行复跑 |
| S07-3 逐轨时长/负起始 PTS/首中尾帧/全解码 | 2 轨参考 vs 实际：完全匹配、时长差 999ms/1001ms、缺轨、多轨、首/中/尾帧哈希分别不符、`decodeClean=false`、起始 PTS 偏移 80ms/100ms/-133ms | 预期 999ms 通过、1001ms 拒绝且 failure 指明轨道与差值；缺轨/多轨拒绝；首/中/尾哪一段不符明确指出；解码错误拒绝；负起始 PTS 偏移 ≤100ms 视作编辑列表偏移仅产生 warning，>100ms 仍列 warning（含“超过 ±100ms”）而不静默掩盖。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S07StatsChecks` 第 4～6 节；`S07TransferStats.verifyTracks` | 对齐 S07-3“逐轨时长误差 ≤1 秒、首中尾有预期音画、尾标都在、全片解码零错误”纯逻辑核对 | 主对话串行复跑；真实媒体由主对话 ffprobe/ffmpeg 采集后喂入 |
| S07 报告 Markdown 行 | `exact.toMarkdownRow()` / 失败行 / 仅告警行 / 自定义元数据行 | 预期符合 README 交接表七列格式：首尾管道 + 6 个内部分隔（共 8 个 `|` 字符，拆出 7 列）；通过写“离线通过”、失败写“离线未通过”，失败/告警进入差异列；不把 `|`/换行带入单元格破坏列数。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S07StatsChecks` 第 7 节；`VerifyReport.toMarkdownRow` | 可直接粘贴 README 交接表；结果来自实际采集后才可改状态 | 主对话串行复跑并填入实际证据 |

## 变更文件清单（全部新建，未修改现有文件）

- `android/src/app/link/mobile/S07TransferStats.java`：纯 JDK `S07TransferStats`（按标签管理 `Meter`）、同步 `Meter`、不可变 `Snapshot`（`wasteRatio()`/`summaryLine()`）、`TrackExpect`、`TrackActual`、`VerifyReport`（`toMarkdownRow()`）与静态 `verifyTracks(...)`；无 Android/JSON/IO/sleep 依赖。
- `android/tests/S07StatsChecks.java`：离线 JVM 断言，覆盖指标/429/4xx/5xx、耗时边界与幂等、峰值空间、wasteRatio、verifyTracks 全部拒绝/告警分支与七列 Markdown 行。
- `android/tests/check_s07_stats.py`：独立检查脚本（`JAVA_HOME`/`shutil.which`/`D:/jdk21/bin` 回退；`javac -J-Xmx256m`、`java -Xmx256m -ea`；各 `timeout=60`；临时目录位于 `.tmp` 自动清理）。
- `docs/history/ANDROID-ALIGN-S07-METRICS-20261227.md`：本报告。

未触碰 `docs/history/ANDROID-ALIGN-S07-20261227.md`、`JoinTracks.java`、`TransferService.java`、`RangeFile.java`、`SegmentedRangeDownloader.java`、`MediaFailover.java`、`docs/NEXT.md` 等现有文件。

## 公开 API 签名与规则

入口类 `app.link.mobile.S07TransferStats`（嵌套类型通过 `S07TransferStats.X` 引用）：

- 分组管理：`new S07TransferStats()`；`meter(String trackLabel)`（同标签复用同一 Meter，保序）、`meterOrNull(trackLabel)`、`trackLabels()`、`snapshotAllAt(long nowMs)`
- `Meter(String trackLabel)`：
  - 字节/请求/状态：`addProbeBytes(long)`、`addEffectiveBytes(long bytes, long nowMs)`、`addRedownloadBytes(long)`、`addRequest()`、`recordHttpStatus(int code)`（429 单独计；其余 4xx 计其他 4xx；5xx 计 5xx；2xx/3xx 不计）；负字节抛 `IllegalArgumentException`
  - 时间线：`begin(nowMs)`、`markDownloadFinished(nowMs)`、`markMuxStart(nowMs)`、`markMuxEnd(nowMs)`（重复调用幂等，保留首次时间戳；`markMuxEnd` 在未 start 时同步补 start）；峰值空间 `recordSpaceUsage(long usedBytes)`（只增不减、负数忽略）
  - 只读/查询：`probeBytes()`、`effectiveBytes()`、`redownloadBytes()`、`httpRequests()`、`status429Count()`、`status4xxOtherCount()`、`status5xxCount()`、`peakSpaceBytes()`、`startedAtMs()`、`downloadFinishedAtMs()`、`muxStartedAtMs()`、`muxFinishedAtMs()`、`downloadElapsedMs(long nowMs)`、`muxElapsedMs(long nowMs)`、`snapshotAt(long nowMs)`
  - 耗时规则：未开始阶段返回 `-1`（摘要显示“未发生”）；已开始未结束时使用传入 `nowMs - startedAt`；已结束固定为 `finishedAt - startedAt`；负值夹为 0
- `Snapshot(trackLabel, probeBytes, effectiveBytes, redownloadBytes, httpRequests, status429Count, status4xxOtherCount, status5xxCount, startedAtMs, downloadFinishedAtMs, muxStartedAtMs, muxFinishedAtMs, peakSpaceBytes, downloadElapsedMs, muxElapsedMs)` 不可变 record：
  - `wasteRatio()`：`redownload / (effective + redownload + probe)`，分母为 0 返回 `0.0`
  - `summaryLine()`：`请求 N 次 | 探测 X MB | 有效 Y MB | 重取 Z MB | 429=W 次 | 峰值空间 P MB | 下载耗时 D s | 合并耗时 M s`（MB 取 1 位小数，未发生显示“未发生”）
- `TrackExpect(trackId, expectedDurationMs, expectedStartPtsMs, referenceFirstFrameMd5, referenceMiddleFrameMd5, referenceLastFrameMd5)`：`expectedStartPtsMs` 可负（负起始 PTS 夹具）；参考哈希必填
- `TrackActual(trackId, actualDurationMs, actualStartPtsMs, actualFirstFrameMd5, actualMiddleFrameMd5, actualLastFrameMd5, decodeClean)`：实际哈希缺失/空串按不匹配处理
- `verifyTracks(List<TrackExpect> expected, List<TrackActual> actual, long toleranceMs)`（默认起始 PTS 容差 `DEFAULT_START_PTS_TOLERANCE_MS = 100L`）及带 `startPtsToleranceMs` 的四参重载 → `VerifyReport`
  - 轨道集合按 `trackId` 一一对应：缺轨/多轨/重复/期望为空均记 failure
  - 每轨 `|actualDurationMs - expectedDurationMs| <= toleranceMs`（S07 传 1000；超限 failure 写明轨道、差值与容差）
  - 起始 PTS 差值 `actual - expected` 非 0 时：绝对值 ≤100ms 在 warning 中说明属编辑列表归一化偏移；>100ms 在 warning 中明确“超过 ±100ms 需人工核对”，不静默忽略且不直接作为 failure
  - 首帧/中帧/尾帧哈希逐一大小写不敏感比较，任一不符记 failure 并指出“首帧/中帧/尾帧”及 trackId；`decodeClean=false` 记 failure
- `VerifyReport(boolean pass, List<String> failures, List<String> warnings, int expectedTrackCount, int actualTrackCount, long toleranceMs, long startPtsToleranceMs)`：
  - `pass()` 仅在 `failures` 为空时为 true（warning 不影响 pass）
  - `toMarkdownRow()` / `toMarkdownRow(scenario, sample, evidencePath, retest)`：生成 README 七列表格行（首尾管道 + 6 个内部分隔 = 8 个 `|`），状态列为 `离线通过`/`离线未通过`，差异列合并 failures 与 warnings，单元格内 `|`/换行会转义或替换以保持列数

## 测试命令与结果

- 命令（仓库根目录，主对话串行执行）：
  - `.venv/Scripts/python.exe android/tests/check_s07_stats.py`（或 `python android/tests/check_s07_stats.py`）
- 脚本只编译 `S07TransferStats.java` + `S07StatsChecks.java`；成功输出 `PASS <n> S07StatsChecks` 与 `PASS S07 offline transfer stats and track verification checks`。
- 实际结果：**未运行**（任务禁止执行 `java`/`javac` 及调用 Java 的脚本）。已静态自查：仅 `java.*` import；括号/字符串定界平衡；检查脚本 Python AST 语法通过；断言逐条计数。

## 与主对话现有下载/合并/FFmpeg 采集流程的接线建议

1. **下载/探测期间喂 `Meter`**：在 `TransferService` / `RangeFile` / `SegmentedRangeDownloader` / `MediaFailover` 的同一任务上下文中创建 `S07TransferStats book = new S07TransferStats()`，按轨道取 `book.meter("video")`、`book.meter("audio")` 或单流 `book.meter("primary")`，探测/节点测速单独用 `book.meter("probe")`；任务开始时 `begin(SystemClock.elapsedRealtime())`；每次实际发起 HTTP 请求（含探测、重试、候选切换）调用 `addRequest()`，拿到响应用 `recordHttpStatus(code)`；仅探测/测速读取但未写入目标文件的字节记 `addProbeBytes`；首次有效写入目标/暂存文件的字节记 `addEffectiveBytes(bytes, nowMs)`；因重试、换节点、断点失效重新读取的字节记 `addRedownloadBytes`；周期采样临时文件+既有成品占用调 `recordSpaceUsage(bytes)`（可复用 `DiskSpace`/文件长度统计逻辑，无需修改本类）。下载结束时 `markDownloadFinished(nowMs)`。
2. **合并阶段计时**：在 `TransferService` 调用 `JoinTracks.join(...)` 前对目标轨/主 Meter 调 `markMuxStart(nowMs)`，`join` 成功/失败收尾都调用 `markMuxEnd(nowMs)`；任务完成或失败时用 `snapshotAt(nowMs)` 取快照，把 `summaryLine()` 写入本任务本地诊断/验收记录（不要写完整签名 URL 或凭据），用 `wasteRatio()` 评估换源/重取损耗。注意 `JoinTracks` 现有 `durationsMatch` 与 `alignVideoEdit` 已负责防缺尾与编辑列表修正，本模块只负责指标与报告，不替代它们。
3. **FFprobe/FFmpeg 全片解码后喂 `verifyTracks`**：
   - 从参考源（`long_fixture` 的 `reference_video.mp4`/`reference_audio.m4a` 或原始双轨参考）用 ffprobe 取每轨 `format/stream duration`、`start_time`（负起始 PTS 夹具按实际负值填入 `expectedStartPtsMs`），用 ffmpeg 抽取首帧/中点帧/尾帧 `framemd5`（或同等帧哈希）分别填入 `TrackExpect` 的 `referenceFirst/Middle/LastFrameMd5`。
   - 对 `JoinTracks` 合并后的成品同样用 ffprobe 取逐轨 `actualDurationMs`/`actualStartPtsMs`，抽同一时间点的首/中/尾帧哈希，再执行 `ffmpeg -v error -xerror -i output -f null -`（全片解码零错误）得到 `decodeClean` 并填入 `TrackActual`。
   - 调用 `S07TransferStats.verifyTracks(expectedTracks, actualTracks, 1000L)`（默认起始 PTS 归一化容差 ±100ms），把 `VerifyReport.pass()/failures()/warnings()` 写入验收记录；将 `toMarkdownRow()` 或带自定义证据/复测参数的 `toMarkdownRow(...)` 直接贴入 S07 交接表。截断反例（少 4 秒等）会因时长差/尾帧哈希/解码失败被拒绝，不得宣称成功。
4. **安全/边界**：所有指标均为数值/摘要，不采集或输出签名参数、Cookie、令牌或完整私密 URL；峰值空间采样值来自调用方外部，本类不做文件 IO；报告最终状态须等主对话真正运行 `check_s07_stats.py` 并采集真实媒体数据后再更新，不以本离线模型冒充实机或公网证据。

## 已知风险与回退

- 风险：未实际运行 `javac`，可能存在编译细节或断言差异；主对话运行 `check_s07_stats.py` 后确认。
- 风险：起始 PTS 超过 ±100ms 按任务要求记为 warning 而不直接使 `pass=false`，需主对话在验收记录中明确审阅该 warning，避免把大偏移误当成通过而忽略；若产品希望超阈值升级为 failure，可在调用侧检查 `warnings()` 或后续调整策略。
- 风险：`summaryLine()` 的 MB 以 1024×1024 换算；若需与外部十进制 MB 口径对齐，请以本类 `wasteRatio()`/原始字节字段为准，避免只看格式化显示。
- 回退：本轮只新增 4 个文件，删除这 4 个新增文件即可完全回退，不影响现有下载/合并代码与历史报告。
