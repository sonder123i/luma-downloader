# ANDROID-ALIGN-S05-ENQUEUE-20261227 · B 站入队前确认复核与回执身份核对器

- 计划：[S05](../plans/android-alignment/S05.md)（S05-3 保存回执与所选 ID 一一对应）、[S06](../plans/android-alignment/S06.md)（S06-1/S06-2 逐集画质/轨道确认与防旧确认）。
- 源码基线：当前工作树（2026-12-27）。本轮只新建 4 个文件，未修改任何现有源码、测试或 `docs/history/ANDROID-ALIGN-S05-20261227.md`。
- 实际包摘要：本轮未构建、未安装、未更新 `dist`；无新增 APK。
- 结论边界：受任务约束未执行 `java`/`javac`，状态为**开发中（代码已写，待主对话串行 JVM 复跑）**；仅做静态语法/定界/import 自查，不代表离线通过或真机通过。

## 验收与范围表

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S05-3 非连续 3 集确认快照 | cid 101(P1)、205(P3)、309(P8)，同 bvid `BV1TEST`，质量 80 / h264 / 30280；默认匿名与自定义登录标签；空/重复 stableKey | 预期快照保序不可变、拒绝空列表与重复 `stableKey`；`selectionSummary` 为 `["BV1TEST:101","BV1TEST:205","BV1TEST:309"]`；`snapshotToken` 为 32 位 SHA-256 hex 前缀，同顺序同规格一致、轨道或顺序变化即变；`confirmTicket` 为每快照 UUID。实际：代码与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `android/src/app/link/mobile/BiliEnqueueVerifier.java`；`android/tests/S05EnqueueChecks.java` 第 1 节；`android/tests/check_s05_enqueue.py` | 对齐 S05-3 保存回执与所选 ID 一一对应基础；未做真机 | 主对话串行运行 `check_s05_enqueue.py` |
| S06-1/S06-2 入队逐项复核 | 完全一致 3 项；少 205、多 999、错下 102(P2)；205 画质 80→64；309 编码 h264→av1；101 音轨 30280→30232；page 3→2；来源 token 过期；单条多项错误 | 预期完全一致通过并按序返回确认项；每种不一致均 `ok=false` 且 errors 指明 `bvid:cid`、字段、确认值/实际值；同一项多项错误不短路全部列出；未选/错集 cid 以“不在已选列表”捕获；单条失败不进入 `acceptedItemsInOrder`。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S05EnqueueChecks` 第 2 节；`verifyEnqueues` | 对齐 S06“实际轨道必须与最终确认相符”；未取证竞品 | 主对话串行复跑并接 `LinkViewModel` 入队前核对 |
| S05-3/S06 登录与授权边界 | authTag 从 anonymous 改 login-B/登录-A 改 login-B；`snapshotStillAuthorized=false`；匹配登录标签 | 预期登录标签不一致或授权失效整体失败，errors 中文说明前后标签/失效原因，`acceptedItemsInOrder` 为空；标签匹配且授权仍有效时正常通过。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S05EnqueueChecks` 第 2 节；`Snapshot`/`verifyEnqueues` | 对齐切账号/注销旧确认失效 | 主对话串行复跑；真实账号权限另测 |
| S06-2 子集重试与重复入队/空列表 | `allowSubsetRetry=false/true` 下传入 1 集、2 集、含未选 999、规格错误、空列表；toEnqueue 重复 205 | 预期默认 false 要求集合与数量完全一致，少选集报 missing key；true 时非空子集（1 或 2 项）且规格/token 一致通过，混入未选 ID 或规格变化仍拒绝；空列表始终失败；重复 stableKey 报错且全部问题列出。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S05EnqueueChecks` 第 2～3 节 | 对齐“固定一项失败只补该项”与防重复提交 | 主对话串行复跑 |
| 单次消费票据守卫 | 错误 ticket、正确 ticket 首次/二次、null 输入、同内容新快照新 ticket | 预期错误 ticket false 且不标记；正确 ticket 首次 true 并记录 `snapshotToken`，同票据/同 token 第二次 false；同内容新快照 `snapshotToken` 相同但 ticket 不同，已消费 token 不再接受。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S05EnqueueChecks` 第 4 节；`ConsumptionGuard` | 对齐防双击/迟到回调 | 主对话串行复跑 |
| S05-3 保存回执身份核对 | 恰好 3 集回执；漏 205；多 999；重复 205；205 列入 `allowedSkippedKeys` 且回执省略；允许跳过后仍漏 309；已允许跳过的 205 仍出现回执 | 预期多重集完全一致才通过；漏集进入 `missing`、未选集进入 `unexpected`、重复集进入 `duplicated`；允许跳过的已选集不报 missing，但若回执出现则按 unexpected 报错。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S05EnqueueChecks` 第 5 节；`verifyReceiptsAgainstSelection` | 对齐 S05-3“非连续选 3 集，保存回执与所选 ID 一一对应” | 主对话串行复跑并接发布回执 |

## 校验规则矩阵

| 检查项 | 触发条件 | 结果/错误文案要点 |
|---|---|---|
| 来源确认 token | `EnqueuedItem.sourceSnapshotToken != Snapshot.snapshotToken` | 该条失败：`bvid:cid` + `sourceSnapshotToken` 不一致，说明确认后选集/参数/轨道修改或快照过期 |
| 登录会话 | `currentAuthTag != createdAuthTag`（空白归一为 `anonymous`） | 整体失败：登录会话已变化（确认创建于 X，当前为 Y），`acceptedItemsInOrder` 清空 |
| 授权状态 | `snapshotStillAuthorized=false` | 整体失败：当前登录或授权状态已失效，确认快照不再可用 |
| 空列表 | `toEnqueue` 为空或 null | 失败：入队列表为空，禁止提交（即使允许子集重试也失败） |
| 重复入队 | `toEnqueue` 内同一 `stableKey` 出现多次 | 失败：入队列表重复包含分集 `bvid:cid` |
| 未选/错集 | `stableKey` 不在 Snapshot 中（含同 bvid 不同 cid） | 失败：`bvid:cid` 不在已选确认列表中（可能多选、错下其它分集） |
| page 映射 | `page` 与确认项不同 | 失败：`bvid:cid` 页码 page 不一致：确认 N，实际 M |
| 画质 | `qualityId` 不同 | 失败：`bvid:cid` 画质 qualityId 不一致：确认 80，实际 64 |
| 编码 | `videoCodec` 不同 | 失败：`bvid:cid` 编码 videoCodec 不一致：确认 h264，实际 av1 |
| 音轨/模式 | `audioIdOrMode` 不同 | 失败：`bvid:cid` 音轨 audioIdOrMode 不一致：确认 30280，实际 30232 |
| 默认完整集合 | `allowSubsetRetry=false` 时数量不同或缺少确认键 | 失败：入队数量与确认选集数量不一致 + 逐个 `确认选集缺少待入队分集 bvid:cid（少选）` |
| 子集重试 | `allowSubsetRetry=true` 且提交非空子集 | 允许，但每项必须 token 一致、不在未选集、page/画质/编码/音轨严格一致、无重复；仍不允许空列表或多余键 |
| 回执漏集 | 所选且未允许跳过的键无回执 | `ReceiptCheck.ok=false`，`missing` 列出所选顺序缺集 |
| 回执多集 | 回执出现未选键 | `ok=false`，`unexpected` 列出；若同时重复也进 `duplicated` |
| 回执重复 | 同一回执稳定键出现 >1 次 | `ok=false`，`duplicated` 列出（按首现顺序） |
| 允许跳过 | 已选键位于 `allowedSkippedKeys` | 从期望集合扣除，不报 missing；若回执仍出现该键则视为 unexpected |

## 变更文件清单（全部新建，未修改现有文件）

- `android/src/app/link/mobile/BiliEnqueueVerifier.java`：纯 JDK `ConfirmedItem`、`EnqueuedItem`、`Snapshot`、`VerifyResult`、`ConsumptionGuard`、`ReceiptCheck`、静态 `verifyEnqueues`（含默认/子集重试重载）与 `verifyReceiptsAgainstSelection`；无 Android/JSON/IO/sleep 依赖。
- `android/tests/S05EnqueueChecks.java`：离线 JVM 断言，覆盖非连续 3 集确认/乱序 token、各类轨道/page/token/授权错误、不短路多错误、子集重试、单次票据守卫、回执漏/多/重/允许跳过。
- `android/tests/check_s05_enqueue.py`：独立检查脚本（`JAVA_HOME`/`shutil.which`/`D:/jdk21/bin` 回退；`javac -J-Xmx256m`、`java -Xmx256m -ea`；各 `timeout=60`；临时目录位于 `.tmp` 自动清理）。
- `docs/history/ANDROID-ALIGN-S05-ENQUEUE-20261227.md`：本报告。

未触碰 `docs/history/ANDROID-ALIGN-S05-20261227.md`、`LinkViewModel.kt`、`TransferService.java`、`BiliMultiSelect.java`、`BiliTrackPlan.java`、`docs/NEXT.md` 等现有文件。

## 公开 API 签名与规则

入口类 `app.link.mobile.BiliEnqueueVerifier`（嵌套类型通过 `BiliEnqueueVerifier.X` 引用）：

- `ConfirmedItem(String bvid, long cid, int page, String qualityId, String videoCodec, String audioIdOrMode, String planToken)`；校验 bvid/qualityId/videoCodec/audioIdOrMode/planToken 非空、`cid > 0`、`page > 0`；`stableKey()` → `"bvid:cid"`
- `EnqueuedItem(String bvid, long cid, int page, String qualityId, String videoCodec, String audioIdOrMode, String sourceSnapshotToken)`；同样非空/正数校验；`stableKey()`
- `Snapshot(List<ConfirmedItem> items)` / `Snapshot(List<ConfirmedItem> items, String createdAuthTag)`：
  - 空列表/空项/重复 `stableKey` 抛 `IllegalArgumentException`；按输入顺序保存不可变副本
  - `items()`、`snapshotToken()`（32 位 SHA-256 十六进制前缀，输入按序拼接 `stableKey+qualityId+videoCodec+audioIdOrMode+'\n'`，顺序敏感因分集顺序影响下载顺序）、`createdAuthTag()`（空/空白默认 `"anonymous"`）、`confirmTicket()`（UUID 字符串）、`selectionSummary()`（有序稳定键）
- `verifyEnqueues(Snapshot snapshot, List<EnqueuedItem> toEnqueue, String currentAuthTag, boolean snapshotStillAuthorized)`（默认 `allowSubsetRetry=false`）及带 `boolean allowSubsetRetry` 的五参重载 → `VerifyResult(boolean ok, List<String> errors, List<ConfirmedItem> acceptedItemsInOrder)`
  - 不短路收集全部错误；`ok` 仅 errors 为空时为 true
  - `acceptedItemsInOrder` 为通过逐项检查的确认项（按入队顺序）；任何登录/授权整体失败时为空列表
- `ConsumptionGuard`：`synchronized consumeOnce(Snapshot snapshot, String presentedTicket)`（ticket 匹配且该 `snapshotToken` 未消费才返回 true 并记录；双击/迟到/错票/null 返回 false）、`isConsumed(snapshotToken)`、`consumedCount()`
- `verifyReceiptsAgainstSelection(Snapshot snapshot, List<String> receiptStableKeys, Set<String> allowedSkippedKeys)` → `ReceiptCheck(boolean ok, List<String> missing, List<String> unexpected, List<String> duplicated)`
  - 期望多重集 = `snapshot.selectionSummary()` 扣除 `allowedSkippedKeys`；回执多重集差异分别输出 missing/unexpected/duplicated，三者全空才 `ok=true`

## 测试命令与结果

- 命令（仓库根目录，主对话串行执行）：
  - `.venv/Scripts/python.exe android/tests/check_s05_enqueue.py`（或 `python android/tests/check_s05_enqueue.py`）
- 脚本只编译 `BiliEnqueueVerifier.java` + `S05EnqueueChecks.java`；成功输出 `PASS <n> S05EnqueueChecks` 与 `PASS S05 offline pre-enqueue confirmation and receipt checks`。
- 实际结果：**未运行**（任务禁止执行 `java`/`javac`）。已静态自查：仅 `java.*` import；括号/字符串定界平衡；检查脚本 Python AST 语法通过；断言逐条计数。

## 主对话接线建议（只读核对 `LinkViewModel` 入队与续传入口，未修改）

现有入口（只读）：

- `LinkViewModel.confirmBiliMultiEnqueue(line)`（约 1120～1139 行）当前基于 `cur.checkedPartCids`、`video.parts` 生成 `labels` 与 `BiliMultiConfirmDialog(rowKey, labels, qualityLabel, targetQuality, wifiOnly, selectedCids)`；此时还未解析 stream URL。
- `confirmBiliMultiDialog(confirm)`（约 1141～1154 行）对比当前 `multiTargetQuality`、`wifiOnly`、`selectedCids` 与弹窗快照后调用 `executeBiliMultiEnqueue(...)`。
- `executeBiliMultiEnqueue(line, preferredQuality, snapshotCids)`（约 1161～1200+ 行）通过 `BiliMultiSelect.planBatch` 逐集调用 `PublicMedia.stream(video, part, q)` 解析出 `stream.quality`、`stream.url`、`stream.audio`、音视频 alternates 后入队 `TransferService`。
- `resumeTask(id)` / `resumeBlocking(id)`（约 1755～1839 行）：对 BILI 任务重新 `PublicMedia.inspect` 定位分集、`PublicMedia.stream` 重取，校验 `plan.accepts(stream.quality, stream.audio != null)` 后以原任务 id 重新 `TransferService.start`。

建议接线：

1. **打开确认时冻结 `Snapshot`**：在 `confirmBiliMultiEnqueue` 的确认弹窗旁保存 `BiliEnqueueVerifier.Snapshot`（可扩展 `BiliMultiConfirmDialog` 携带 snapshotToken/confirmTicket 或存于 `biliStates[line]` 关联的待确认快照）。按 `BiliMultiSelect.orderedSelectedCids(cur.checkedPartCids, allCids)` 顺序为每集构造 `ConfirmedItem`：`bvid = video.bv`（同时只用稳定 BV，不用标题）、`cid = part.cid`、`page = part.number`（1-based）、`qualityId = String.valueOf(targetQuality)`、`videoCodec` 取当前确认/计划编码（如 `"h264"`/`"hevc"`/`"av1"`）、`audioIdOrMode` 取确认音轨 ID 或模式标识、`planToken` 用本次弹窗/planBatch 的确认令牌；`createdAuthTag` 传当前登录会话标签（未登录明确传 `"anonymous"`）。
2. **弹窗确认时复核并单次消费**：`confirmBiliMultiDialog(true)` 中除现有 UI 字段对比外，把 dialog 当前勾选集构造 `EnqueuedItem`（`sourceSnapshotToken = snapshot.snapshotToken()`），调用 `verifyEnqueues(snapshot, items, currentAuthTag, snapshotStillAuthorized, false)`；`ok=false` 时 toast 显示 `errors` 并终止，不进入 `executeBiliMultiEnqueue`。通过后在真正启动 `executeBiliMultiEnqueue` / 提交前调用 `ConsumptionGuard.consumeOnce(snapshot, snapshot.confirmTicket())`，首次 true 才继续，双击/迟到第二次 false 直接忽略。`snapshotStillAuthorized` 可由当前登录会话标签等于确认时标签并仍具备所选清晰度权限得出；用户切换账号/注销时更新 authTag 使旧快照 `verifyEnqueues` 失败。
3. **解析完成后二次核对实际轨道**：`executeBiliMultiEnqueue` 里 `PublicMedia.stream` 返回的实际 `stream.quality`、编码、`stream.audio`（或纯音轨模式）可能因后台降档/换编码/换音轨与确认时不同；为每集构造实际 `EnqueuedItem`（`qualityId=String.valueOf(stream.quality)`、`videoCodec` 由实际选轨/响应映射、`audioIdOrMode = stream.audio != null ? 对应 audioId/模式 : 明确纯视频标识`、`sourceSnapshotToken=snapshot.snapshotToken()`）再次调用 `verifyEnqueues`（完整集合默认 false；若仅重试上次失败分集则传 `allowSubsetRetry=true`）；任一失败/页面不符/降档时禁止 `TransferService.start`，提示重新确认，禁止后台静默改档或错下其它 cid。
4. **`resumeTask` 续传前核对**：BILI 分支重解析 `plan.locate` 与 `stream` 后，用保存的确认快照构造对应 `EnqueuedItem`（重新确认后的 bvid/cid/page/quality/codec/audio + `sourceSnapshotToken`）调用 `verifyEnqueues(snapshot, subset, currentAuthTag, snapshotStillAuthorized, allowSubsetRetry)`；若 `plan.accepts` 只能证明宽泛音轨/画质却无法证明与原确认一致，应把实际轨道喂给本复核器，失败则要求重新确认而不是强行续传；恢复任务本身不因 re-open dialog 重复消费旧 ticket，若原 ticket 已消费但快照未变化，恢复入口只做身份/规格核对，不把旧 ticket 当新提交双击。
5. **保存回执核对**：批量任务全部完成后，从实际发布/入库结果收集每个分集的稳定键（`bvid:cid`），把明确被用户跳过或允许不下载的分集放入 `allowedSkippedKeys`，调用 `verifyReceiptsAgainstSelection(snapshot, receiptStableKeys, allowedSkippedKeys)`；`ok=false` 时把 `missing/unexpected/duplicated` 列为保存不完整/身份不符，不显示全部成功。非连续选集（如 101/205/309）能保证回执与所选 ID 一一对应且不重不漏不错。
6. **边界**：`Snapshot` 顺序敏感（与下载/保存顺序一致），不要用无序 Set 生成确认项；日志/提示只使用 `bvid:cid`、数字与中文原因，不写完整签名 URL、Cookie 或令牌。接入前默认旧流程行为不变；仅主对话在 `LinkViewModel` 接线后启用复核。

## 已知风险与回退

- 风险：未实际运行 `javac`，可能存在编译细节或断言差异；主对话运行 `check_s05_enqueue.py` 后确认。
- 风险：`acceptedItemsInOrder` 按 `toEnqueue` 顺序返回通过逐项检查的确认项；若未来要求严格按 Snapshot 顺序入队，调用侧应优先使用 Snapshot 顺序构造 `toEnqueue`（本卡测试均按确认顺序），或在复核通过后按 `snapshot.items()` 重排。
- 风险：`videoCodec`/`audioIdOrMode` 需由主对话在解析 `PublicMedia.Stream` 时明确映射实际轨道（公开 `Stream` 当前主要暴露 `quality`/`audio` URL 等字段，编码/音轨 ID 需上层从 playurl 轨道信息补齐）；本复核器只做严格值比较，不猜测缺失编码。
- 回退：本轮只新增 4 个文件，删除这 4 个新增文件即可完全回退，不影响现有入队、续传或历史报告。
