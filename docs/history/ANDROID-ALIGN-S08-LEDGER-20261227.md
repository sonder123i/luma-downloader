# ANDROID-ALIGN-S08-LEDGER-20261227 · S08-3 跨进程重启附件回执账本与只补失败附件计划

- 计划：[S08](../plans/android-alignment/S08.md)（S08-3 主文件成功但附件失败显示部分成功，只补失败附件且主文件摘要不变；取消转码无假完成）。
- 源码基线：当前工作树（2026-12-27）。本轮只新建 4 个文件，未修改任何现有源码、测试或 `docs/history/ANDROID-ALIGN-S08-20261227.md`，未引用/修改 `BiliOutputPlan.java`、`BiliSubtitle.java`、`BiliDanmaku.java`。
- 实际包摘要：本轮未构建、未安装、未更新 `dist`；无新增 APK。
- 结论边界：受任务约束未执行 `java`/`javac`，状态为**开发中（代码已写，待主对话串行 JVM 复跑）**；仅做静态语法/定界/import 自查，不代表离线通过或真机通过。

## 验收与范围表

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S08-3 第 1 轮部分成功与跨重启恢复 | 主文件 verified(sha A)；封面/中文/英文字幕/弹幕ASS；封面+中文成功、英文失败(`HTTP_TIMEOUT`)、ASS 转码 `success=true,cancelled=true` | 预期 `summarize=PARTIAL_SUCCESS`；`retryPlan` 只含 `sub:en` 与 `danmaku:ass`（封面/中文不重下）；`toLines/fromLines` 冷启后主文件 sha256 完全一致、附件状态/回执/失败原因保留；ASS 强制 FAILED 原因“转码已取消”。实际：代码与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `android/src/app/link/mobile/AttachmentReceiptLedger.java`；`android/tests/S08AttachLedgerChecks.java` 第 1～2 节；`android/tests/check_s08_attach_ledger.py` | 对齐 S08-3“部分成功、只补失败附件、主文件摘要不变”；未做真机 | 主对话串行运行 `check_s08_attach_ledger.py` |
| S08-3 冷启后补下与完成 | 恢复账本后只补英文字幕与弹幕 ASS 两项成功，`markPublished`，再次检查 `retryPlan` 与主文件 sha | 预期补下期间仍 `PARTIAL_SUCCESS`，两项成功后 `COMPLETED` + 已发布；再重试 `retryPlan` 为空；主文件 sha256 全程不变；再次编码/恢复 published 与完成态一致。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S08AttachLedgerChecks` 第 2 节；`markPublished`/`retryPlan` | 对齐跨进程恢复与主文件成品锁定 | 主对话串行复跑 |
| S08-3 主文件未就绪/摘要锁定 | 无主文件；主文件 verified=false 但附件全成功；verified 主文件重复 set 同 sha/不同 sha；未验证主文件替换 | 预期无 verified 主文件恒 `NOT_READY`（不报部分成功/完成，禁止 `markPublished`）；相同 sha 重复 set 幂等且不降级；已 verified 摘要不同时抛 `IllegalStateException("主文件成品摘要已锁定，拒绝覆盖不同成品")`；未 verified 旧主文件可替换。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S08AttachLedgerChecks` 第 3 节；`setMainFile` | 对齐主文件不被错误替换 | 主对话串行复跑 |
| S08-3 回执校验/同 key 幂等/状态机 | 成功 path 空、非法 sha；同 key 重复成功/登记元数据更新/后续失败回调；主文件就绪+PENDING/FAILED/0 附件 | 预期成功 path 空抛 `IllegalArgumentException`，成功 sha 可空但非空须 64 hex；重复登记不重置 SUCCESS 回执、后续失败不擦除成功；主文件就绪+PENDING `IN_PROGRESS`（batchFinished=true 为 `PARTIAL_SUCCESS`）、存在 FAILED 优先 `PARTIAL_SUCCESS`、仅主文件 0 附件 `COMPLETED`。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S08AttachLedgerChecks` 第 4 节；`Receipt`/`summarize(boolean)` | 对齐附件回执幂等与状态清晰 | 主对话串行复跑 |
| S08-3 取消批次/取消转码/脱敏原因 | `cancelBatch` 后成功+失败+PENDING；`uncancelForRetry`；`recordTranscodeResult(success=true,cancelled=true)`；URL/长堆栈失败原因 | 预期取消后 `summarize=CANCELLED` 且禁止 `markPublished`，成功回执保留；`uncancelForRetry` 复位取消、仅保留成功项并把非成功项复位 PENDING 清原因，进入新一轮补下；取消转码强制 FAILED“转码已取消”；失败原因不保存 URL/查询参数/换行长堆栈并截断为脱敏码。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S08AttachLedgerChecks` 第 5～6 节 | 对齐“取消转码无假完成”与日志脱敏 | 主对话串行复跑 |
| S08-3 序列化容错与字段转义 | 合法账本插入 BOM/空行/注释/乱码/损坏 Base64/缺字段/非法 state/坏 main/版本不符；非法主文件 sha 记录；含制表符/换行 key/label/path | 预期 `version=1` 首行、UTF-8 Base64 URL 无填充字段往返不破坏格式；坏行只跳过不抛 NPE/IAE，有效行继续解析；非法主文件 sha 记录忽略为主文件未验证（NOT_READY），有效附件仍恢复；版本不符仅跳过版本行；null/空输入安全。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S08AttachLedgerChecks` 第 7 节；`toLines/fromLines` | 对齐跨进程冷启动恢复与损坏文件容错 | 主对话串行复跑 |

## 状态机真值表（`summarize()` / `summarize(batchFinished)`）

| 条件 | `summarize()` | `summarize(true)` | 说明 |
|---|---|---|---|
| `cancelled=true` | `CANCELLED` | `CANCELLED` | 最高优先级；即使已有附件成功也不报 COMPLETED，禁止 `markPublished` |
| 主文件缺失或 `verified=false` | `NOT_READY` | `NOT_READY` | 主文件未成功时附件全成功也不报部分成功/完成 |
| 主文件 verified 且存在任一 `FAILED` 附件 | `PARTIAL_SUCCESS` | `PARTIAL_SUCCESS` | 失败优先于仍有 PENDING；主文件保留成功 |
| 主文件 verified、无 FAILED、存在 `PENDING` | `IN_PROGRESS` | `PARTIAL_SUCCESS` | 实时进行中；`batchFinished=true` 将未成功 PENDING 视为未完成部分 |
| 主文件 verified、所有已登记附件 `SUCCESS`（含 0 附件） | `COMPLETED` | `COMPLETED` | 可 `markPublished()`（仅此时允许） |

`markPublished()` 仅在 `summarize()==COMPLETED` 时成功，否则抛 `IllegalStateException`，避免未完成/取消状态假发布。附件状态 `PENDING/SUCCESS/FAILED` 中 `SUCCESS` 为粘滞回执：同 key 重复登记只更新元数据不清回执，重复成功/后续失败回调不擦除已有成功；取消转码 `recordTranscodeResult(..., success=true, cancelled=true)` 例外强制 `FAILED` 并记“转码已取消”。

## 跨重启证据链

1. 第 1 轮：`setMainFile(verified sha=A)` → 登记 cover/sub:zh-CN/sub:en/danmaku:ass → cover+zh 成功、en 失败（`HTTP_TIMEOUT`）、ass 转码取消（`success=true,cancelled=true`）→ `toLines()` 持久化（`version=1`、`cancelled=0`、`published=0`、`main=` 与逐附件 `att=` 行，字符串 Base64 URL 无填充编码）。
2. 冷启：全新 `AttachmentReceiptLedger.fromLines(lines)` 恢复 → 主文件 sha256 完全一致且 verified、封面/中文 SUCCESS 回执保留、英文失败与 ASS 失败原因保留、`summarize()==PARTIAL_SUCCESS`、`retryPlan()==[sub:en, danmaku:ass]`（不含主文件/封面/中文）。
3. 补下：仅对 `retryPlan()` 两项执行成功回执 → `summarize()==COMPLETED` → `markPublished()` → `retryPlan()` 为空、主文件 sha256 始终不变；再次序列化恢复仍为 COMPLETED/published。

## 变更文件清单（全部新建，未修改现有文件）

- `android/src/app/link/mobile/AttachmentReceiptLedger.java`：纯 JDK `MainFile`、`Attachment`、`Receipt`、`State`、`OverallStatus`、账本状态机/主文件锁定/失败脱敏/取消转码守卫/`toLines`/`fromLines`；无 Android/JSON/IO/sleep 依赖。
- `android/tests/S08AttachLedgerChecks.java`：离线 JVM 断言，覆盖跨重启证据链、主文件锁、状态真值表、回执校验/幂等、取消批次与转码、失败原因脱敏、损坏行容错与 Base64 转义字段。
- `android/tests/check_s08_attach_ledger.py`：独立检查脚本（`JAVA_HOME`/`shutil.which`/`D:/jdk21/bin` 回退；`javac -J-Xmx256m`、`java -Xmx256m -ea`；各 `timeout=60`；临时目录位于 `.tmp` 自动清理）。
- `docs/history/ANDROID-ALIGN-S08-LEDGER-20261227.md`：本报告。

未触碰 `BiliOutputPlan.java`、`BiliSubtitle.java`、`BiliDanmaku.java`、`TransferService.java`、`MediaPublication.java`、`LinkViewModel.kt`、`docs/history/ANDROID-ALIGN-S08-20261227.md` 等现有文件。

## 公开 API 签名与规则

入口类 `app.link.mobile.AttachmentReceiptLedger`：

- `MainFile(String workEpisodeKey, String relativePath, String sha256Hex, boolean verified)`：键/路径非空；`sha256Hex` 必须为 64 位小写十六进制
- `Attachment(String attachKey, String kindLabel, String relativePath)`：三项非空
- `Receipt(String attachKey, boolean success, String sha256OrNull, String pathOrNull)`：成功时 `pathOrNull` 必须非空（否则 `IllegalArgumentException`），`sha256OrNull` 非空须为 64 位十六进制（大小写归一为小写，空/空白视作未记摘要仍成功）；另提供 `Receipt.success(attachKey, path, sha)` / `Receipt.failure(attachKey)`，以及 `recordReceipt(attachKey, success, sha, path)` 便捷重载
- `enum State { PENDING, SUCCESS, FAILED }`、`enum OverallStatus { NOT_READY, IN_PROGRESS, PARTIAL_SUCCESS, COMPLETED, CANCELLED }`
- 账本实例：
  - `synchronized setMainFile(MainFile)`：已有 verified 主文件时不同 sha256 抛 `IllegalStateException("主文件成品摘要已锁定，拒绝覆盖不同成品")`，相同 sha256 幂等且不降级
  - `registerAttachment(Attachment)`：按 `attachKey` 唯一登记/更新元数据，保留已有成功回执与状态
  - `recordReceipt(Receipt)` / `recordReceipt(attachKey, success, sha, path)`、`recordFailure(attachKey, reasonCode)`（脱敏/截断原因码）
  - `recordTranscodeResult(Attachment item, boolean success, boolean cancelled, String path, String sha256Hex)`：`cancelled=true` 强制 FAILED“转码已取消”；成功时校验 path/sha；未登记自动登记
  - `cancelBatch()`、`uncancelForRetry()`、`markPublished()`
  - `summarize()` / `summarize(boolean batchFinished)`、`retryPlan()`、`pendingOrFailedKeys()`
  - 只读：`mainFile()`、`isCancelled()`、`isPublished()`、`attachments()`、`attachment(key)`、`state(key)`、`failureReason(key)`、`receiptSha256(key)`、`receiptPath(key)`、`registeredCount()`、`successCount()`、`failedCount()`、`pendingCount()`
  - 持久化：`List<String> toLines()`；`static AttachmentReceiptLedger fromLines(List<String>)`：首行 `version=1`，字符串字段 UTF-8 Base64 URL 无填充编码；对空行/注释/坏版本/缺字段/坏 Base64/非法 state/损坏主文件行容错跳过，不抛未捕获异常

## 测试命令与结果

- 命令（仓库根目录，主对话串行执行）：
  - `.venv/Scripts/python.exe android/tests/check_s08_attach_ledger.py`（或 `python android/tests/check_s08_attach_ledger.py`）
- 脚本只编译 `AttachmentReceiptLedger.java` + `S08AttachLedgerChecks.java`；成功输出 `PASS <n> S08AttachLedgerChecks` 与 `PASS S08 offline attachment receipt ledger checks`。
- 实际结果：**未运行**（任务禁止执行 `java`/`javac`）。已静态自查：仅 `java.*` import；括号/字符串定界平衡；检查脚本 Python AST 语法通过；断言逐条计数。

## 主对话接入建议（只读核对现状，未修改）

- 只读 Grep 结果：`LinkViewModel.kt` 当前没有 `BiliOutputPlan`/附件下载/字幕/弹幕回执相关接入；`MediaPublication.java` 与 `TransferService.java` 也没有附件下载与回执处理（仅有媒体主文件发布、清理与 `BiliOutputPlan`/`BiliSubtitle`/`BiliDanmaku` 独立纯模型类）。结论：**Android 端字幕/弹幕附件下载尚待主对话接入 `TransferService` 输出链路，本账本已备好跨重启模型**，不在本轮修改任何现有输出链路。
- 建议接入位置（后续主对话实施）：
  1. 在 `TransferService` 完成主文件并核验摘要后（`Publication` 确认或主文件保存结果处），用稳定分集键（如 `bv:cid`/`RecoveryPlan` 任务身份）和相对路径构造 `MainFile(..., verified=true)` 调 `setMainFile`；主文件摘要一旦 verified 锁定，后续附件失败/重试绝不能替换主文件。
  2. 在输出计划/下载阶段把封面、字幕语言、弹幕 XML/ASS、MP3 转码项按稳定 `attachKey`（如 `"cover"`、`"sub:zh-CN"`、`"sub:en"`、`"danmaku:xml"`、`"danmaku:ass"`、`"audio:mp3"`）逐一 `registerAttachment`；每条附件下载/发布成功后用实际相对路径与摘要 `recordReceipt(Receipt.success(...))`，失败仅传短原因码（如 `"HTTP_TIMEOUT"`/`"EXPIRED"`）用 `recordFailure`；MP3 转码必须走 `recordTranscodeResult` 并把用户取消映射 `cancelled=true`，即便后台误报 `success=true` 账本仍记失败“转码已取消”。
  3. 将 `toLines()` 保存到本任务私有目录/SharedPreferences 的任务对应字段（如 `files/transfers/<id>/attachments.ledger`，具体名称由主对话决定，纯文本无签名 URL）；冷启动/重试时 `fromLines` 恢复（坏行自动跳过）。UI 用 `summarize()` 显示 `NOT_READY/IN_PROGRESS/PARTIAL_SUCCESS/COMPLETED/CANCELLED`，只有 `COMPLETED` 且主文件 verified 才显示全部完成并调用 `markPublished`；取消批次调 `cancelBatch()`，显示 `CANCELLED`，绝不报 COMPLETED；用户点“只补失败附件”时 `uncancelForRetry()` 后只遍历 `retryPlan()`，不要重新下载主文件或已成功附件。
  4. 真实附件下载可复用 `TransferService`/`RangeFile` 下载与 `MediaPublication` 发布流程；每附件记录成功回执前确认实际落盘字节/摘要（主文件摘要锁定逻辑在本账本；附件 sha 可空但建议计算）。失败原因码由本类截断/剥离 URL 与长堆栈，调用方也不要再额外记录原始签名 URL/异常堆栈。
  5. 与 `BiliOutputPlan` 等模型对接时仅由上层适配：把附件列表映射为 `Attachment`，把结果映射为 `Receipt`/`recordTranscodeResult`；本账本不引用这些类，可独立编译运行，避免与并行 worker 的修改冲突。

## 已知风险与回退

- 风险：未实际运行 `javac`，可能存在编译细节或断言差异；主对话运行 `check_s08_attach_ledger.py` 后确认。
- 风险：`SUCCESS` 回执粘滞（重复成功/后续失败回调不覆盖已有成功），仅 `recordTranscodeResult(..., cancelled=true)` 例外强制 FAILED；若产品要求重新下载替换已成功附件，需后续显式增加 reset/新内容版本方法，本轮不静默覆盖。
- 风险：`fromLines` 对版本不符只跳过版本行并继续解析其余可识别字段（符合容错要求）；若未来格式字段不兼容变化，需提升 `version` 并在上层迁移，不应依赖旧字段裸解析。
- 回退：本轮只新增 4 个文件，删除这 4 个新增文件即可完全回退，不影响现有发布、合并、队列数据与历史报告。
