# ANDROID-ALIGN-S12-20261227 · S12 国内作品批量与增量补下账本 / 可编辑方案模型

- 计划：[S12](../plans/android-alignment/S12.md)（国内作品批量与增量补下；S12-2 混排、固定一项失败只补该项、再次导入只列新增和缺失）。
- 源码基线：当前工作树（2026-12-27）。本轮只新建 4 个文件，未修改任何现有源码、测试、构建或交接文件。
- 实际包摘要：本轮未构建、未安装、未更新 `dist`；无新增 APK。
- 结论边界：受任务约束未执行 `javac`/`java`，状态为**开发中（代码已写，待主对话串行 JVM 复跑）**；仅做静态语法/定界/import 自查，不代表离线通过。

## 验收与范围表

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S12-2 首次导入与稳定指纹 | 5 个作品（图集/视频混合）空账本；图集/视频 URL 换签名 query 但 path 不变；改 path 或图序；空内容/负参数 | 预期首次 5 项全部 `newWorks` 且 `toDownload` 保持远端顺序；指纹只取 `URI.getRawPath()`，query 签名变化不误判，path/顺序变化改变指纹；空内容或 `available=false` 不入下载。实际：代码与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `android/src/app/link/mobile/CnIncrementalPlan.java`；`android/tests/S12IncrementalChecks.java` 第 1～2 节；`android/tests/check_s12_increment.py` | 对齐 DouyinKit 按作品聚合、只补缺失内容原则；未做竞品对测 | 主对话串行运行 `check_s12_increment.py` |
| S12-2 二次导入新增/图集加图/不可用 | 账本已有 5 作品；第二次插入 w6、既有 w2 新增 2 图（旧图换签名 query）、既有未变作品跳过、新增 `available=false` 作品 | 预期新增 w6 `NEW`、w2 `UPDATE` 且 `missingImageIndices=[3,4]`、`changedOnlyMissingImages` 只列新增 2 图索引与 URL；未变作品跳过；不可用作品单独中文原因且绝不进入 `toDownload`/可提交勾选。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S12IncrementalChecks` 第 3 节；`Ledger.diff`、`PlanItem.missingImageUrls`、`IncrementalPlan.changedOnlyMissingImages` | 对齐 S12-2“再次导入只列新增和缺失” | 主对话串行复跑 |
| S12-2 图集缺页/失败重试与视频签名 | 图集账本记录 4/6 张；失败集合中视频/图集；视频仅换 query、视频换 path；同数量图集换图；重复 workId | 预期缺页与失败项进入 `failedOrIncomplete` 并生成 `RETRY`，图集只补缺失索引；视频换 query 跳过，换 path 整作品重下并标原因；同数量换图整作品重下避免漏图；重复 workId 先到先得。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S12IncrementalChecks` 第 4 节 | 对齐 S12-2“固定一项失败只补该项”及防误判 | 主对话串行复跑 |
| S12 账本持久化 | 多记录 + 失败集合 + 中文/空格路径；插入垃圾行、坏 Base64、缺列、旧格式、null | 预期 `toLines()` / `fromLines()` 往返数据、顺序完全一致；损坏行安全跳过且有效行仍加载；非法/旧格式不抛未捕获异常。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S12IncrementalChecks` 第 5 节；`Ledger.toLines/fromLines` | 纯内存文本表格（URL 安全 Base64 无填充字段），不含真实签名 URL | 主对话串行复跑 |
| S12 可编辑方案与 revision 票据 | `fromPlan` 默认勾选；`toggleWork` 编辑；目标目录空/勾选空；`excludeFailed` 更新失败集合并切 `FAILED_ONLY`；票据连点与换 revision；编码往返与坏行 | 预期每次编辑递增 `revision`，旧 `submitTicket()` 提交被 `consumeSubmit` 拒绝，同票据第二次 false；目标目录空或有效勾选为空 `canSubmit=false`；`FAILED_ONLY` 只提交已勾选失败项并保持顺序；编码以 `v1` 开头，字段转义安全，老/坏格式返回空方案不崩溃。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S12IncrementalChecks` 第 6～7 节；`SavedPlan` | 对齐 Luma 交互准则：旧确认失效、可编辑、失败只补失败项 | 主对话串行复跑 |

## 变更文件清单（全部新建，未修改现有文件）

- `android/src/app/link/mobile/CnIncrementalPlan.java`：纯 JDK `WorkItem`、稳定指纹、`Ledger` 增量账本与文本序列化、`IncrementalPlan` 分类/差异图片、`SavedPlan` 可编辑方案与 revision 票据；无 IO、无 Android/JSON 依赖。
- `android/tests/S12IncrementalChecks.java`：离线 JVM 断言，覆盖首次 5 项全 `NEW`、二次导入新增/加图只补缺失 2 图/未变跳过/不可用隔离、图集缺页 `RETRY`、失败集合、视频换 query 不误判与换 path 整作品重下、账本往返与坏行、SavedPlan 编辑/票据/空目标/空勾选/`FAILED_ONLY`/编码往返。
- `android/tests/check_s12_increment.py`：独立检查脚本（`JAVA_HOME`/`shutil.which`/`D:/jdk21/bin` 回退；`javac -J-Xmx256m`、`java -Xmx256m -ea`；各 `timeout=60`；临时目录位于 `.tmp` 自动清理）。
- `docs/history/ANDROID-ALIGN-S12-20261227.md`：本报告。

未触碰 `CnMediaDownloader.java`、`CnMediaModels.java`、`LinkViewModel.kt`、`docs/NEXT.md` 等现有文件。

## 公开 API 签名与规则

入口类 `app.link.mobile.CnIncrementalPlan`（嵌套类型通过 `CnIncrementalPlan.X` 引用）：

- `WorkItem(String workId, String title, String authorId, long publishTimeMs, List<String> images, String videoUrl, boolean available)`
  - `workId` 必填；`publishTimeMs >= 0`（未知 0）；`images` 保序不可变副本；`videoUrl` 空串表示非视频；空内容允许构造但 `hasPayload()==false`，在 diff 中列为不可用并给出原因
  - 方法：`hasImages()`、`hasVideo()`、`hasPayload()`、`fingerprint()`、`unavailableReason()`
- 静态指纹：`fingerprint(WorkItem)`、`pathIdentity(String url)`（`java.net.URI.getRawPath()`，剥离签名 query 与 fragment；非法 URL 回退到手工去 `?`/`#`）
- `ActionType { NEW, UPDATE, RETRY }`
- `PlanItem(WorkItem work, ActionType type, String reason, List<Integer> missingImageIndices, boolean fullRedownload)`
  - 方法 `missingImageUrls()`（按索引取作品图片 URL）；索引越界构造即拒绝
- `MissingImages(WorkItem work, List<Integer> indices, List<String> urls)`
- `UnavailableWork(WorkItem work, String reason)`
- `IncrementalPlan(List<WorkItem> newWorks, List<WorkItem> changedWorks, List<WorkItem> failedOrIncomplete, List<WorkItem> unchanged, List<UnavailableWork> unavailable, List<PlanItem> toDownload, List<MissingImages> changedOnlyMissingImages)`
  - 计数：`newCount()`、`changedCount()`、`failedOrIncompleteCount()`、`failedCount()`、`unchangedCount()`、`unavailableCount()`、`toDownloadCount()`、`totalRemoteCount()`
  - `toDownload` 严格保持远端作品顺序（仅 NEW/UPDATE/RETRY），`unavailable` 永不计入
- `Ledger`（纯内存 Map + 失败集合）：
  - `Record(String workShaOrFingerprint, String fileRelativePath, long completedAtMs, int imageCount)`
  - `put(workId, Record)` / `put(workId, fingerprint, fileRelativePath, completedAtMs, imageCount)`（新成功会清除该 workId 失败标记）；`record(workId)`、`records()`、`recordCount()`、`markFailed(workId)`、`clearFailed(workId)`、`isFailed(workId)`、`failedWorkIds()`、`failedCount()`
  - `toLines()` / `fromLines(List<String>)`：首行 `v1\tCN_LEDGER`；R/F 行文本字段 Base64 URL 无填充编码，损坏行安全跳过
  - `diff(List<WorkItem> remoteWorks)` / `diff(remoteWorks, boolean includeUnchanged)`：
    - 顺序：不可用（`!available || !hasPayload`）→ 无记录（失败集合中为 `RETRY`，否则 `NEW`）→ 指纹变化（`UPDATE`；图集图片数增加时只列 `[recordedImageCount, total)` 缺失索引，不增加时整作品重下；纯视频 path 变化整作品重下）→ 失败集合或图集 `expectedImageCount > recordedImageCount`（`RETRY`，只补缺失尾部）→ `unchanged`（默认跳过，`includeUnchanged=true` 以 `RETRY` 显式重下）
    - 重复 `workId` 首次出现为准
- `SavedPlan`：
  - `Mode { ALL_SELECTED, FAILED_ONLY }`
  - 工厂：`fromPlan(IncrementalPlan plan, String planId, long createdAtMs, String targetDirectory)`（默认勾选 `toDownload` 顺序、带入 `failedOrIncomplete`、`ALL_SELECTED`）；`create(planId, createdAtMs, targetDirectory, mode, selectedWorkIds, excludedWorkIds, failedWorkIds)`；`empty()`；`decode(String)` / `fromLines(List<String>)`
  - 字段/只读：`createdAtMs()`、`planId()`、`targetDirectory()`、`mode()`、`revision()`、`selectedWorkIds()`、`excludedWorkIds()`、`failedWorkIds()`
  - 编辑（递增 `revision` 并作废旧票据）：`toggleWork(workId)`（已在勾选则移入排除，否则从排除移出并追加勾选）、`excludeFailed(Collection<String> failedIds)`（替换失败集合且切到 `FAILED_ONLY`）、`setMode(mode)`、`setTargetDirectory(dir)`
  - 提交：`canSubmit()`（目标目录非空且至少 1 个有效勾选：未排除，`FAILED_ONLY` 时还在失败集合中）；`submittableWorkIds()`（`FAILED_ONLY` 只返回已勾选失败项且保序）；`submitTicket()`（不可提交返回 null，否则 `v1:<revision>:<planId 编码>`）；`consumeSubmit(ticket)`（校验当前 revision 且 `canSubmit()`，同票据只成功一次）
  - 持久化：`toLines()` / `encode()`（首行 `v1\tCN_SAVED_PLAN`，含创建时间、planId、目标目录、mode、revision、S/X/F 列表，字符串字段 Base64 URL 安全转义）；`decode`/`fromLines` 对老格式、坏 Base64、缺字段、非法 mode 返回空方案或跳过坏行，不抛未捕获异常

## 测试命令与结果

- 命令（仓库根目录，主对话串行执行）：
  - `.venv/Scripts/python.exe android/tests/check_s12_increment.py`（或 `python android/tests/check_s12_increment.py`）
- 脚本只编译 `CnIncrementalPlan.java` + `S12IncrementalChecks.java`；成功输出 `PASS <n> S12IncrementalChecks` 与 `PASS S12 offline incremental ledger and saved-plan checks`。
- 实际结果：**未运行**（任务禁止执行 `java`/`javac`）。已静态自查：仅 `java.*` import；括号/字符串定界平衡；检查脚本 Python AST 语法通过；所有断言逐条计入计数。

## 与现有国内三站下载器的接线建议（只读核对，未修改）

现有入口（只读）：

- `CnMediaModels`：`PostRef{site, postId, canonicalUrl, ...}`、`Post{ref, title, author, type, items, notice}`、`MediaItem{stableId, ordinal, kind, candidates, ...}`、`DownloadPlan{postRef, title, type, entries, selectedCount, hiddenSelectedCount}`、`DownloadEntry{taskId, site, postId, mediaId, selection, ordinal, kind, filename, candidates...}`、`taskIdentity(...)`、`sha256Hex(...)`。
- `CnMediaDownloader.downloadAll(DownloadPlan plan, File stageDir, Transport transport, Refresher refresher, Progress progress, BooleanSupplier cancelled)` 按 `plan.entries` 顺序下载，已存在有效目标文件会 `SKIPPED`，失败返回 `BatchSummary`（`ItemStatus.SUCCESS/FAILED/SKIPPED`、`failedEntries()`、`summaryText()`）；`downloadOne(...)` 负责候选切换、403/过期刷新与临时文件/断点校验。
- `LinkViewModel.kt`：`inspectCnMedia(...)` 负责解析单作品预览并默认按类型选择条目；`enqueueCnMedia(...)` 调用 `CnMediaParser.plan(post, selectedIds, 0)` 生成 `DownloadPlan` 后入队。

建议接线步骤：

1. **作者作品列表 → `WorkItem`**：在解析层（`CnMediaParser` 作者页/合集结果或新批量适配器）把每个作品映射为 `WorkItem`：`workId` 使用平台稳定 `site.key + ":" + postRef.postId`（避免跨站 postId 冲突），`title` 取 `post.title`，`authorId` 取作者稳定 ID，`publishTimeMs` 无则 0，`images` 取 `post.items` 中 `MediaKind.IMAGE` 按 `ordinal` 排序后的候选 URL 列表，`videoUrl` 取视频主候选，`available` 结合 `post.items`/`notice`/解析失败状态；注意 `WorkItem.images`/`videoUrl` 可保留原始签名 URL 供下载，而账本只持久化去 query 指纹与相对路径，不把签名参数写入账本或日志。
2. **增量判定**：每次进入作者页/再次导入时用 `Ledger.fromLines(savedLines)` 恢复账本，调用 `ledger.diff(remoteWorks)`；只把 `toDownload` 中 NEW/UPDATE/RETRY 交给批量下载流程，`unavailable` 在 UI 单列中文原因；`PlanItem.missingImageIndices`/`missingImageUrls` 直接对应图集只补新增/缺失图，传给 `CnMediaParser.plan(post, selectedSubset, 0)` 时只选这些图片的 `MediaItem.selection()`（而不是整作品全部图）；视频 path 变化 `fullRedownload=true` 时选完整视频条目。`diff(remote, includeUnchanged=true)` 仅用于用户显式要求全量重下。
3. **下载结果回写账本**：用 `CnMediaDownloader.downloadAll(...)` 按作品分批（或按已选作品生成多个 `DownloadPlan`）执行，按其 `ItemResult` 汇总每个 `workId`：所有应有媒体均 `SUCCESS/SKIPPED` 时 `ledger.put(workId, work.fingerprint(), relativePath, nowMs, downloadedImageCount)`；任一失败时 `ledger.markFailed(workId)`，图集部分成功可用当前已落盘图片数 `put` 记录为不完整，下次 diff 会走 `RETRY` 并只补缺失索引。下载器已有的 `findExisting`/`SKIPPED` 与 `Refresher` 失效重解析继续复用；`BatchSummary.failedEntries()` 可映射回 `postId/workId` 更新失败集合。
4. **可编辑方案与确认卡**：批量预览时 `SavedPlan.fromPlan(plan, planId, nowMs, targetDir)`，UI 勾选变化调用 `toggleWork(workId)`；用户取消勾选进入 `excludedWorkIds`，提交前 `canSubmit()` 校验目标目录与有效勾选；确认按钮只消费 `submitTicket()` 返回的票据（`consumeSubmit` 防双击），任何编辑/切换模式使 `revision` 变化，旧票据自动失效。一次批次完成后用 `excludeFailed(failedWorkIds)` 切到 `FAILED_ONLY`，确认卡只勾选/提交失败项补下；方案持久化用 `encode()`/`decode()`，坏行容错返回空方案或跳过，不让旧方案静默覆盖新编辑。
5. **未知状态/安全约束**：不把完整签名 URL 或敏感查询参数写入账本/方案文本/日志；缺失/不可用作品不进入 `toDownload`；未接真实作者页解析前本模型只做离线可核对账本与方案，不宣称 S12 真机/作者页验收通过。

## 已知风险与回退

- 风险：未实际运行 `javac`，可能存在编译细节或断言差异；主对话运行 `check_s12_increment.py` 后确认。
- 风险：账本 `Record` 仅记录 `imageCount` 与整体指纹；图集数量增加时按“旧已下为前缀、新增在尾部”只补尾部索引，若远端在旧前缀中替换图片且同时增加数量，单靠 count 无法识别被替换的旧图。若需要精确到单图复用，后续可扩展 Record 保存每图 path 指纹列表（本轮保持任务规定的 4 字段 Record）；同数量换图已保守整作品重下。
- 风险：指纹按任务要求只取 URL 的 raw path，不区分域名/来源；若同一作者列表混入不同来源但 path 恰好相同的作品，会被视为同一内容。接线时 `workId` 含 `site.key` 可降低跨站冲突，必要时可在上层 path 规范化中加入站点前缀后传入账本指纹（需同步策略与测试）。
- 回退：本轮只新增 4 个文件，删除这 4 个新增文件即可完全回退，不影响现有国内三站解析/下载代码与历史数据。
