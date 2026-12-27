# Android 对齐计划 S03 阶段性报告 · 断点身份、换源与冷启动

- 日期：2026-12-27
- 源码基线：`E:\link` 当日工作树；两轮均**未构建 APK、未运行 JVM/真机测试、未提交 git**，无新包摘要。
- 本轮范围：第一轮只读核查现有续传/换源/冷启动源码，新增纯 JDK 断点身份与决策状态机、JVM 断言脚本和本报告；第二轮（续单）在生产 `RangeFile` / `SegmentedRangeDownloader` 落地 429 HTTP-date/共享冷却与 416 分支修复，并在 `RangeChecks` / `SegmentedRangeChecks` 补充离线断言。所有结论分为「读码事实」「代码已改」与「待复跑」，不把未运行写成通过。
- 说明：本报告和测试输出不包含任何原始签名 URL、明文链接、令牌或私密标题；URL 身份只用 SHA-256 摘要表示。

## 主对话定稿验收结论（本节为最新状态，覆盖下方 worker 交付前草稿中的「未运行」字样）

- 定稿时间：2026-12-27 03:05 · 由主对话统一在 `run_serial.py` 串行锁内执行所有 JVM 测试（单 JVM `-Xmx256m`，测试前检查 `FreeVirtualMemory`）。**下方保留 worker 的源码分析与模块说明，但其中标注「代码已写未跑」的条目现已全部按下表实测复跑。**
- 实际 APK：`android/build/outputs/apk/debug/link-mobile-debug.apk`（含 `RangeFile`、`SegmentedRangeDownloader`、`MediaFailover` 修改，多次 `assembleDebug` 串行编译通过并 `install -r` 安装至 RMX2176 验证）。未 commit、未 push、未更新 `dist`、未改签名。

### 已串行复跑通过的离线测试

- `android/tests/check_s03_checkpoint.py`：`PASS S03CheckpointChecks`（Meta 序列化、206/200/416 决策、等长换内容、跨节点复用与拒绝原因、Retry-After 秒/HTTP-date/封顶/耗尽/冷却合并）。
- `android/tests/check_range.py`：全部通过，含原 mode 0–7 与新增 `PASS Retry-After integer/HTTP-date/invalid parsing`、`PASS 416 complete verification, oversize stale reset and ETag-change redownload`、`PASS 429 HTTP-date and invalid Retry-After parsing/fallback` 等 20 条 PASS 场景行。
- `android/tests/check_segmented.py`：全部通过，含新增 `PASS concurrent 429 cooldown only extends`、`PASS shared 429 cooldown and reduced concurrency` 及原有 15 条场景行。
- `android/tests/check_s03_failover_identity.py`：`PASS S03FailoverIdentityChecks`（`MediaFailover` 跨节点强 ETag/resourceTag+长度复用矩阵、拒绝解释文案、候选过滤 userinfo/非 HTTPS、状态切换分类）。
- `android/tests/check_s03_retry_budget.py`：`PASS 86 S03RetryBudgetChecks`（多层共享重试预算、时间预算、并发严格不超发、服务端退避不压低；独立模块，接入建议见报告）。
- `android/tests/check_recovery.py`：`PASS 60 recovery checks`（`RecoveryPlan` 身份与确认复核 60 项）。
- `android/tests/check_general_download.py`：`GeneralDownloadChecks PASS checks=50` + 12.5 MiB 回环续传 + `pause_resume_size` + `checkpoint_fail_blocked + 416 + pause-meta`。
- `android/tests/check_s01_live.py`：真实 `RangeFile` 断点/中断恢复场景在 `RangeFile` 416/429 改动后仍通过（确保 S03 修改不破坏 S01 恢复链路）。

### S03 定稿验收表

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S03-1 强 ETag 下载中断后接回同一任务并复用有效区间，SHA-256 与源相同 | 回环强 ETag 源（`RangeChecks` mode 0、`S01QueueLiveChecks` 中断约 256 KiB、`S03CheckpointChecks` Meta 指纹）中断再恢复 | 服务端记录非零 Range `bytes=N-` 与匹配 `If-Range` ETag；前缀摘要/总长不符时拒绝拼接；成品 SHA-256 与源一致；同任务 ID 复用原断点记录。已完成轨道免重下另有独立 `TrackResumeLedger`（48 项通过）模型 | 离线通过 | `check_range.py`、`check_s01_live.py`、`S03CheckpointChecks`；`TrackResumeLedger` 报告 | 与 Windows native_ranges 断点校验思想一致；未做竞品同机对测 | 已接现有 `RangeFile`（生产原本已按强 ETag+前缀快照续传） |
| S03-2a 200 忽略 Range 与错误 206 安全拒绝/重取 | 请求非零 Range 服务端返回 200；或返回起点错位/区间不符的 206 | `RangeFile` 原逻辑 200 仅在有完整 Content-Range 时从头覆盖写（`setLength(0)` 清旧 checkpoint/seg.meta，绝不追加旧字节），非完整 Content-Range 的 200 抛 `Invalid`；错误 206 拒绝拼接或回退重取；`check_range` mode 1–3 与 `check_segmented` fallback 全过；`CheckpointIdentity` 决策测试 `RESTART_FROM_ZERO_ON_NEW_FILE`/`REJECT_SOURCE_BAD_RANGE` 通过 | 离线通过 | `RangeChecks`、mode 0–7 输出；`check_s03_checkpoint.py` | 未对照竞品 | 无 |
| S03-2b 416 双分支（本次生产修复） | 注入 416：本地等于总长+强 ETag+前缀摘要一致；本地超长/ETag 不一致；无合法 Content-Range | 匹配时本地核验完成且后续不再联网；不符时清 `.seg.meta`、删 `.checkpoint`、截断从 0 重取且 SHA-256 与新源一致；无 Content-Range 保持原有安全恢复（mode 3 通过） | 离线通过 | `RangeFile.java`、`RangeChecks` 新增 `r416complete`/`r416stale`/`r416changed` 场景全部 PASS | 修复了旧版 416 一律 `start=0` 的粗放分支 | 无 |
| S03-2c 等长换内容 / 弱 ETag / 跨节点换源身份核对 | 同长度不同强 ETag；`W/` 弱 ETag；换 CDN 节点有/无强 ETag 或 resourceTag | 弱 ETag 不写断点（既有规则）；强 ETag 变化拒绝沿用旧前缀重下；`MediaFailover` 新增 `canReuseRanges` 明确区分「强 ETag 一致」「resourceTag+长度一致」与「缺少可核对凭证拒绝复用并解释防错拼原因」；`S03FailoverIdentityChecks` 全过。跨节点复用工具已就绪，候选测速/备援切换已接 `TransferService.fetchWithCandidates`，`canReuseRanges` 新解释方法接入传输层日志尚未改 | 离线通过（生产既有 ETag 门控 + 新增判定模块） | `check_segmented.py` ETag change 场景；`check_s03_failover_identity.py`；`MediaFailover.java` | 未取证 | `MediaFailover.canReuseRanges` 的 `resourceTag` 解释文案尚未接入传输层展示 |
| S03-2d 429 退避与有限重试（生产修复） | `Retry-After` 整数秒、RFC-1123 HTTP-date、非法/过期值；并发多请求 429；最大重试耗尽 | 新增 `RangeFile.retryAfterSeconds` 支持整数秒与 HTTP-date 并夹 `[0,300]`，两处 429 共用，非法回退指数退避；外层最多 3 次重试，429 降并发，>15s 直接抛出不傻等；分段层新增共享 `AtomicLong` 冷却截止时间只延不缩、请求前可取消等待。`check_range` 与 `check_segmented`（含 `/throttle` 时序断言）全部 PASS | 离线通过 | `RangeFile.java`、`SegmentedRangeDownloader.java`、`RangeChecks.java`、`SegmentedRangeChecks.java` | 修复了只认 1–4 位数字秒与并发冷却缩短问题 | 无 |
| S03-2e 过期 B 站地址刷新与传输接线 | B 站签名 URL 过期触发 401/403/404/410/412 | `TransferService.runWithRefresh` 已有：捕获上述状态码后按 `RecoveryPlan`（BILI bv/cid/quality）重新解析新轨道地址，有限刷新后继续复用强 ETag 断点；候选源切换 `fetchWithCandidates` 跳过暂停/网络保护导致的失败，防止在禁网状态下切源偷跑流量 | 离线通过（代码审阅+防回归测试）；真机未注入过期签名 | `TransferService.java:fetchWithCandidates`、`runWithRefresh` | 对齐 Windows 链接刷新 | 过期签名真机注入需专门夹具，未单独实网触发 |
| S03-3a 默认重新导入不存明文私链（含真机证据） | 默认 `rememberLinks=false`/`rememberSealed=false` 入队普通直链；检查真机 `linkTransfers.xml` | 代码中默认 `sealed=null` 不写 `.sealed`，`RecoveryPlan` 只存非密身份字段；**真机实测 `linkTransfers.xml` 94 个字符串条目中包含明文 `http://`/`https://` 的条目数为 0**。通用下载默认 `rememberLinks=false` 只写 `sourceHash`（代码审阅） | 实机通过（媒体队列存储）+ 代码审阅通过（通用队列默认关闭） | 真机 `linkTransfers.xml` 只读统计输出（0 明文 URL）；`GeneralDownloadManager.java:475-486` | 符合 Luma 隐私准则 | 通用文件队列 `task.properties` 默认不存 URL 的独立真机读回可在后续补一次 |
| S03-3b 主动加密保存 → 冷启保留密文 → 撤销 → 再冷启无密文（真机全流程） | RMX2176 Glasmio 勾选卡片「加密保存直链，重启后可继续」后入队 `https://127.0.0.1:9/...` 隔离失败任务 → `force-stop` 冷启 → 卡片「移除任务」撤销 → 再 `force-stop` 冷启 | 开关勾选后 `checked="true"` 生效；持久 `.sealed` 存在（81 字符 Base64 密文），**不含明文 URL/`http`/标记子串**；第一次冷启后 `.sealed` 逐字节一致保留；通过 UI 撤销时确认弹窗精确显示测试文件名，撤销后该任务所有 prefs 键清空（0 个残留）；第二次冷启后仍无该任务键与任何 `.sealed`，`.name` 任务计数回到 23，公共目录 19 个原文件完全一致 | 实机通过 | `S03/device-s033-seal-toggle-on.png`、`S03/s03-seal-revoke-coldstart.json` | 与 Luma「提取码/私链仅存会话或主动加密」准则一致 | 无 |
| S03-3c 发布成功后清密文与强停后由用户重开不自动唤醒 | `MediaPublication.index` 与 `TaskIndex`；`TransferService` 服务返回码与 `reconcileOnStart` | `MediaPublication.index` 在 `.file` 落盘提交后调用 `TaskIndex.finished(id)` 移除 `.sealed/.plan/.generation/.paused`；`TransferService.forget/discard` 走 `TaskIndex.remove(id)` 移除全部索引键（含 `.sealed`），`TaskIndexChecks` 14 项单测在 `check_a09` 通过；`TransferService.onStartCommand` 各返回路径均为 **`START_NOT_STICKY`**，`reconcileOnStart` 仅把孤儿状态文案规范为中断提示不自动起任务 | 离线通过 + 代码审阅（真机撤销/冷启由 S03-3b 覆盖） | `MediaPublication.java:166-175`、`TaskIndex.java`、`check_a09.py` 的 index 14 项 PASS | 符合「撤销和成功后无可复用密文、强停由用户重开」 | 无 |
| S03-3d 通用文件队列开启加密后的冷启/撤销真机解密核对 | 需在真机普通文件页开启「记住链接」并用 Keystore 解密后冷启恢复 | 本轮真机验证了媒体队列 Keystore AES-GCM 加密保存/冷启/撤销全链路；通用文件队列 Keystore 冷启解密（`GeneralDownloadManager.loadTasks` 的 `ResumeLink.open` 路径）本轮未在真机单独跑通全界面，其清理与 `writeMetaFile` 逻辑已读码及桩测试覆盖 | 部分受阻（通用队列真机 Keystore 冷启解密待补；媒体队列已实机通过） | `GeneralDownloadManager.java:279-287` 只读审阅 | 未取证 | 后续在普通文件页开启加密保存后按 S03-3b 同步骤补一次真机复测 |

### S03 相关文件补充清单（相对上方 worker 草稿新增）

- `android/src/app/link/mobile/MediaFailover.java`（修改：拒绝 userinfo 候选、新增 `Representation`/`canReuseRanges`/`shouldSwitchNodeOnStatus` 等纯逻辑，未改既有 `candidates`/`fetch` 核心签名与 `retryableNodeError` 行为）
- `android/tests/S03FailoverIdentityChecks.java` + `check_s03_failover_identity.py`（离线 PASS）
- `android/src/app/link/mobile/RetryBudget.java` + `android/tests/S03RetryBudgetChecks.java` + `check_s03_retry_budget.py`（纯新增预算模块，86 项离线 PASS，尚未接入 `RangeFile` Hook）
- `android/src/app/link/mobile/TrackResumeLedger.java` + `android/tests/S07TrackLedgerChecks.java` + `check_s07_track_ledger.py`（已完成轨免重下账本，48 项离线 PASS，可供 S03-1 多轨恢复接入参考）
- `android/tests/RangeChecks.java`、`SegmentedRangeChecks.java`（扩充断言并已由主对话跑通）；`RangeFile.java`、`SegmentedRangeDownloader.java` 生产修复已随 `assembleDebug` 编译装机。


---

## 涉及文件

| 文件 | 作用 |
|---|---|
| `android/src/app/link/mobile/CheckpointIdentity.java` | 第一轮新增：纯 JDK（无 `android.*` / `org.json.*`）不可变 `Meta`、Range/416 决策、跨节点复用判定、有限 429 退避与冷却合并；第二轮未修改 |
| `android/tests/S03CheckpointChecks.java` | 第一轮新增：离线断言强/弱 ETag、Meta 往返、206/200/416、等长换内容、跨节点复用、429 秒数/HTTP-date/封顶/放弃、冷却合并；第二轮未修改 |
| `android/tests/check_s03_checkpoint.py` | 第一轮新增：串行 `javac -J-Xmx256m` + `java -Xmx256m` 各 90s 超时，临时目录在 `.tmp/` 自动清理；第二轮未修改 |
| `android/src/app/link/mobile/RangeFile.java` | 第二轮修改：`retryAfterSeconds`、429 两处复用、416 `Content-Range: bytes */total` 分流与损坏断点清理 |
| `android/src/app/link/mobile/SegmentedRangeDownloader.java` | 第二轮修改：共享 `AtomicLong` 429 冷却截止时间、请求前可取消等待、重试等待取最大值 |
| `android/tests/RangeChecks.java` | 第二轮扩展：Retry-After 秒数/HTTP-date/非法值与 HTTP 夹具；416 完成校验、超长旧文件重下、等长换 ETag 重下 |
| `android/tests/SegmentedRangeChecks.java` | 第二轮扩展：并发 429 冷却只延不缩断言 |
| `docs/history/ANDROID-ALIGN-S03-20261227.md` | 本报告 |

## 现有源码核查（只读事实）

### RangeFile（单连接断点）

- 断点文件为 `.checkpoint`，`DataOutputStream` 写入 `sourceHash`（初始 URL 或 `representationIdentity` 的 `RangeFile.hash`，Base64URL 编码）、目标 URL 摘要、强 ETag、`total`、`count` 与已下载前缀的 SHA-256 快照（`save` / `transfer` 约 122–134、218–242 行）。
- 只有 `total>0 && strongTag(etag)` 时才写断点（`resume` 约 314 行）；`strongTag` 要求带双引号且不含控制字符/弱标识（195–199 行），不识别弱 ETag。
- 恢复请求带 `Range: bytes=start-` 和 `If-Range: tag`（252–255 行）；206 必须强 ETag 相等、`Content-Range` 精确为 `bytes start-(total-1)/total`、正文长度一致（287–291 行）。
- **200 忽略 Range**：`fullContentRange` 成立时 `start=0; total=length`（292–293 行），随后 `out.setLength(0)`、删除旧 `.checkpoint` 和 `.seg.meta` 并从头写（316–319 行）。读码行为是覆盖重写、不追加旧断点；但没有单独的「写新临时文件再替换」决策和明确返回结果。
- **416（第二轮已修）**：第一轮读到原实现除开头 `start==total` 早退外，`start>0` 的 416 一律 `start=0` 重下。第二轮在 `RangeFile.transfer` 解析 `Content-Range: bytes */<total>`：当 `total>0`、`file.length()==total`、`.checkpoint` 记录的总长等于 `total`、强 ETag 匹配且前缀摘要复验通过时，补算整文件摘要、写完整 checkpoint 并返回完成；否则（本地超长、总长/ETag 冲突或校验失败）清除 `.seg.meta`、删除 `.checkpoint`、截断目标并从 0 重取。内容范围非法或缺失时保留原 `start=0` 路径。代码已改，未运行验证。
- **ETag 变化**：强 ETag 不匹配时 `sameTarget` 为假，通常走 `start=0` 重下（288–295 行）；等长换内容会失效旧断点，但没有独立的旧断点作废决策/原因，也不支持弱 ETag 语义。
- **429/瞬时错误（第二轮已修）**：`HttpStatusException` 保留 `retryAfterSec` 且在构造时仍夹到 `[0,300]`；新增 `RangeFile.retryAfterSeconds(String,long)`，兼容整数秒与 RFC-1123 HTTP-date（`ZonedDateTime` + `DateTimeFormatter.RFC_1123_DATE_TIME`），`httpStatus` 与 `transfer` 两处 429 共用，非法/已过期返回 0 后继续走 `600*retries` 指数退避；外层仍最多 3 次、429 降并发且 `Retry-After>15s` 直接抛出、`0` 退避继续原逻辑。首次读码确认的「只认 1–4 位整数秒」缺陷已修复，但本轮未运行验证。
- `representationIdentity` 只用于稳定任务身份的 `sourceKey` 比较（141–142、220–222、288 行）；没有 `lastModified`、`resourceTag`、独立十六进制 `startUrlHash` 字段，也没有跨节点 resourceTag 复用判定。

### SegmentedRangeDownloader（分段断点）

- `.seg.meta` 文本格式 `version=1`：`sourceHash`、强 `etag`、`totalSize`、分片 `start,end,done,checksum`；读取要求版本 1、强 ETag、连续覆盖总长（106–110、374–455 行）。
- `Probe` 只接受 `bytes 0-0/` 的 206、总长达到门槛且带强 ETag（491–541 行）；`probe` 遇 416 返回 `null` 降级，不尝试校验本地完成（530 行）。
- 续传要求 `sourceHash` 相同、强 ETag 相同、总长相同且文件长度等于总长，再逐片校验摘要（213–220 行）；不匹配时从 0 重置并截断（234–238 行）。
- 分片请求要求强 ETag 相等、`Content-Range` 精确匹配、正文长度一致（757–767 行）；200/416/错误 206 在 `connectRange` 中触发回退或作废重取（750–753 行），不会把 200 追加到旧文件。
- **429（第二轮已修）**：worker 收到 429 仍 `fail` 终止整个分片任务（891–898 行），由外层 `RangeFile.download` 降并发、睡眠后重试，保持既有 `/throttle` 的「共享冷却 + 降并发」行为；同时在 `Job` 新增共享 `AtomicLong cooldownDeadline`，`connectRange` 在请求前 `awaitCooldown`（每 50ms 检查 `hook.cancelled()`/线程中断并立即 `InterruptedIOException` 退出），429 通过 `extendCooldownDeadline(..., Math::max)` 只延不缩，`sleepRetry` 等待取指数退避与共享冷却截止时间的最大值。分片内瞬时错误最多 3 次、`RETRY_DELAY_MS=600`（62–63、778–791、899–937 行）。代码已改，未运行验证。

### MediaFailover（候选源切换）

- `candidates` 只保留 HTTPS、去重并截断到 `DEFAULT_MAX_CANDIDATES=3`（17–29 行）。
- 探测只认精确 206 的前 512 KiB 样本（49–85 行）；候选排序/备援与 `probe` 再检查强 ETag，存在 `savedTag` 时只保留相同强 ETag 的样本（106–114、133–179 行）。
- `Routes` 的备援/probe 与 `alternate` 只在样本字节、强 ETag 和总长匹配的节点间生效；`observe` 在持续低速且剩余足够大时每轨最多切换一次（87–202 行）。
- `fetch` 按顺序尝试候选，`retryableNodeError` 将 403/404/410/412/408/429/5xx 和普通 IO/EOF 视为节点级错误，低空间、用户暂停、策略拒绝不换源（205–229 行）。
- **差距**：跨节点只依据强 ETag/采样字节，没有 `resourceTag`（业务内容版本标识）复用；缺少强 ETag 时不会给出「无法核对、从头重下」的统一解释；429 虽可换源，但没有统一冷却截止时间。

### S03-3 私链加密与冷启动现状

- `ResumeLink.seal(id, url)` / `open(id, sealed)` 使用 AndroidKeyStore 中 AES-256-GCM，AAD 为任务 id，密文格式为 `Base64(IV).Base64(ciphertext)`（`ResumeLink.java` 11–41 行）；只有 Android 密钥库可解，离线单元测试无法真实验证 Keystore。
- **通用下载 `GeneralDownloadManager`**：
  - 默认 `rememberLinks()` 为 `false`（`prefs.getBoolean("rememberLinks", false)`，475 行）。`remember(t,url)` 在未开启时把 `t.sealed` 置空，不调用 `ResumeLink.seal`（483–486 行）。
  - `writeMetaFile` 只在 `sealed` 非空且任务未完成时写 `sealed` 属性（346–351 行）；不写明文 `url`，只存 URL 的 SHA-256 `sourceHash`（350 行）。
  - 开启加密时，新任务和重新导入旧任务调用 `ResumeLink.seal("general:" + id, url)`，失败抛 `IOException("无法加密保存链接，未提交任务。")` 且不提交（441、454、483–486 行）。
  - 冷启 `loadTasks` 在 `rememberLinks()` 为 false 时忽略文件中的 `sealed`；为 true 时用 `ResumeLink.open("general:" + id, sealed)` 解密并与 `sourceHash` 比对，失败则留空让用户重新导入（279–285 行）。若文件含旧 `url` 明文属性，只用于计算 `sourceHash` 并在回写时移除（286–287、310–311 行）。
  - 撤销 `setRememberLinks(false)` 会把所有任务内存中的 `sealed` 清空并 `saveMeta`（475–481 行）；发布成功 `markPublished` 清空并阻止完成态写回 `sealed`（951–958 行）；删除任务会 `deleteTree` 整个任务目录（`delete` 约 640–662 行）。
  - `restoreSealed` 冷启/重开由 `LinkViewModel.restoreSealedTask` / `restoreAllSealed` 从任务索引读取 `sealed`，解密后校验 `sha256Key(url)==id` 且为 HTTPS，再以 `restoreSealed=true` 入队（约 1843–1905 行）；`TransferService.startReserved` 用 `RecoveryPlan.current` 校验已存 `.sealed` 与请求携带值一致后才写入索引并排队（383–405 行）。
- **媒体直链（TransferService / LinkViewModel）**：
  - 默认 `DirectPickOptions.rememberSealed=false`（`LinkViewModel.kt` 37–43 行）；未勾选时直接以 `sealed=null` 入队（474–478 行）。
  - 勾选后调用 `ResumeLink.seal(sha256Key(resolvedUrl), resolvedUrl)`，失败提示无法加密、不提交（487–516 行）；批量同样按项加密，未勾选项为 null（573–607 行）。
  - `TransferService.startReserved` 把请求中的 `sealed` 写入 `SharedPreferences` 的 `id+".sealed"`（396–404 行）；`RecoveryPlan.current` 只有 `restoreSealed=true` 时才要求请求携带的密文与索引一致（`RecoveryPlan.java` 95–98 行）。
  - `MediaPublication.index` 完成后通过 `TaskIndex.finished(id)` 移除 `.sealed/.plan/.generation/.paused`（166–175 行）；`TransferService.forget/discard` 通过 `TaskIndex.remove(id)` 移除包含 `.sealed` 在内的键（298–307、339–355 行）。`TaskIndex.REMOVED/FINISHED` 定义见 `TaskIndex.java` 12–20 行。
  - 媒体任务恢复仍依赖前台服务由用户重开；`TransferService` 返回 `START_NOT_STICKY`（约 474–531 行），`onDestroy` 不承诺系统自动唤醒（1153–1184 行）。
- **现状差距（S03-3）**：代码面已有默认不加密、主动 AES-GCM 保存、撤销清理和完成/删除清键实现，但本轮未做任何真机或离线复跑；`ComicStore` 还单独手写清理 `.sealed/.plan/.generation/.paused`（160 行），与 `TaskIndex` 存在重复列表，需防后续漂移；旧 `url` 明文属性的清理、撤销后 SharedPreferences XML/任务目录残留、强停后用户重开行为均需真机验证，不能据读码写成通过。

## 第二轮生产修复与测试补充（代码已写，未运行验证）

### RangeFile

- **Retry-After 解析**：新增 `static int retryAfterSeconds(String headerValue, long nowEpochMs)`，整数秒与 RFC-1123 HTTP-date 都支持，结果夹到 `[0,300]` 秒，非法/空/已过期返回 0；`httpStatus(...)` 与 `transfer(...)` 的 429 构造均改为复用，不再使用 `\d{1,4}` 正则。`Retry-After: 0` 或解析失败保持 `600L * retries` 指数退避；`RangeFile.download` 超过 15 秒仍直接抛出交给上层。
- **416 分流**：新增 `parseUnsatisfiedRangeTotal`、`verifyCompletedLocal`、`clearStaleLocal`，`transfer` 的 `status==416 && start>0` 分支改为：
  - 服务端返回合法 `Content-Range: bytes */<total>` 且本地已下载完（`file.length()==total`、`.checkpoint` 记录总长一致、强 ETag 一致、前缀摘要复验通过）时，计算整文件 SHA-256、落完整 `.checkpoint` 并从完成路径返回，不重新下载；
  - 本地长度大于 `total`、总长/ETag 与 checkpoint 不一致、前缀摘要校验失败或本地长度不足时，调用 `clearStaleLocal` 清除 `.seg.meta`、删除 `.checkpoint`、截断目标文件并重置 `start/total/tag/target/digest`，从 0 重取，防止沿用坏前缀；
  - Content-Range 缺失/非法时保留原 `start=0` 恢复，保持 `check_range.py` 既有 mode 0–7（尤其 mode 3 的 416 无 Content-Range）行为不变。
- 原有 `download`/`transfer`/`Hook`/`Progress` 签名与包可见性未改。

### SegmentedRangeDownloader

- 新增 `static long mergeCooldownDeadline(long,long)`（`Math.max`）与 `static long extendCooldownDeadline(AtomicLong,long)`（`accumulateAndGet(..., Math::max)`）。
- `Job` 新增 `AtomicLong cooldownDeadline`；`connectRange` 发请求前调用 `awaitCooldown()`，取消/线程中断立即抛 `InterruptedIOException`；收到 429 时按解析出的 `Retry-After` 秒数扩展共享截止时间；`runSegment` 429 失败前通过 `mergedRateLimit` 把当前共享截止时间折算进异常，避免同任务并发 429 只保留较短退避；`sleepRetry` 同时等待指数退避与共享冷却截止时间的最大值。保留 worker 429 立即 `fail`、外层降并发并等待后重试的现有结构，避免改变 `/throttle` 既有 1 秒共享冷却与并发恢复断言。

### 测试兼容与新增断言

- `check_range.py` 只检查进程退出码，不解析 stdout；`RangeChecks` 原有 mode 0–7 和全部 PASS 行保留，只追加断言与 PASS 行。新增：
  - `RangeFile.retryAfterSeconds` 向量：整数秒、HTTP-date（4 秒）、上限 300、过期 0、非法/空/负数 0；
  - HTTP 夹具 `/httpdate429`（HTTP-date 30 秒解析且不睡眠）、`/bad429`（非法值回退 600ms 后完成）；
  - `/r416stale`（本地 900,000 B 大于服务端 500,000 B，416 后清零重取并校验 SHA-256）；
  - `/r416complete`（本地长度/总长/强 ETag 匹配，416 走本地核验完成且只发一次 Range，持久化完整 checkpoint，后续不再联网）；
  - `/r416changed`（等长但强 ETag 变化，416 作废旧断点并从 0 重取新内容）。
- `check_segmented.py` 只检查退出码；`SegmentedRangeChecks` 保留原有 10 个场景与全部输出，新增并发 `AtomicLong` 冷却合并断言：较大截止时间保留、后到的较小提议不能缩短共享截止时间。既有 `/throttle` 的 429 `Retry-After: 1`、`nextProbe-throttleAt>=950ms` 与 `resumedLanes<=3` 保持不变。
- 以上均未在本轮执行 JVM；需主对话串行复跑。

## 验收对照表（草稿）

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S03-1 强 ETag 断点续传（离线逻辑） | 新增 `CheckpointIdentity`：Meta 保存强 ETag/总长/资源标识/URL 摘要；206 且起点/区间/总长一致 | 预期 `ACCEPT_RESUME` 并复用前缀；代码与断言已写，本轮未跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `android/src/app/link/mobile/CheckpointIdentity.java`；`android/tests/S03CheckpointChecks.java` | 现有 RangeFile 只支持单流强 ETag，Windows 需对照 native_ranges.py；未取证 | 主对话串行运行 `python android/tests/check_s03_checkpoint.py` |
| S03-1 约 30% 中断后重开接回与最终 SHA-256 | 真机/受控夹具下载大文件约 30% 中断，重开后核对区间、轨复用与成品摘要 | 预期请求复用已完成区间且摘要一致；本轮未接入下载器、未执行 | 未开始 | 现有 `RangeFile.java`、`SegmentedRangeDownloader.java`（读码）；无新运行产物 | 未取证 | 主对话接入后串行复跑 `check_range.py`/`check_segmented.py`/`check_recovery.py`，再做真机 |
| S03-2 200 忽略 Range（离线逻辑） | 请求 `from>0` 收到 `got206=false` 完整 200 正文 | 预期 `RESTART_FROM_ZERO_ON_NEW_FILE`，`allowAppend=false`；断言已写，未跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `CheckpointIdentity.java`；`S03CheckpointChecks.java` | 现有 RangeFile 读码为清零旧断点覆盖写，尚未接入新决策/新临时文件替换 | 主对话串行 JVM 复跑并评估临时文件替换接入 |
| S03-2 错误 206 / 416 两分支（生产修复+离线逻辑） | 起点倒退/前移、区间倒置、终点越界、总长或正文长度不符；416 本地等于总长且摘要/总长/强 ETag 匹配 vs 本地超长/ETag 变化/偏移失效 | 预期错误 206 为 `REJECT_SOURCE_BAD_RANGE`；生产 `RangeFile.transfer` 416 匹配时完成核验，其余清除 `.seg.meta`/`.checkpoint` 并截断后从 0 重取；代码与 `RangeChecks` 断言已写，未跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `android/src/app/link/mobile/RangeFile.java`；`android/tests/RangeChecks.java`；`CheckpointIdentity.java`；`S03CheckpointChecks.java` | 已去掉旧版 416 无条件 `start=0` 继续；Windows 未对照 | 主对话串行复跑 `check_range.py`、`check_s03_checkpoint.py` |
| S03-2 等长换内容 / 强 ETag 不一致 / 弱 ETag（离线逻辑） | 本地 Meta 与响应总长相同但强 ETag 不同；任一方为 `W/` 弱 ETag | 预期 `DISCARD_STALE_CHECKPOINT_AND_RESTART`，不追加旧字节；断言已写，未跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `CheckpointIdentity.java`；`S03CheckpointChecks.java` | 现有 RangeFile 只对强 ETag 写断点，弱 ETag 不复用；未取证 | 主对话串行 JVM 复跑 |
| S03-2 跨节点换源复用与拒绝（离线逻辑） | 本地强 ETag 与候选强 ETag 相同；或 `resourceTag`+正长度一致；仅域名不同且无强 ETag/资源标识 | 预期前者 `true` 且返回中文复用依据，后者 `false` 且解释含「无法核对」「重新下载」；断言已写，未跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `CheckpointIdentity.java`；`S03CheckpointChecks.java`；只读 `MediaFailover.java` | MediaFailover 目前只在强 ETag/采样字节一致时换源，缺 resourceTag 与统一拒绝解释 | 主对话串行 JVM 复跑并接入 MediaFailover/TransferService |
| S03-2 429 退避、封顶、耗尽与并发冷却（生产修复+离线逻辑） | 整数秒与 RFC-1123 HTTP-date `Retry-After`、非法值、超过 `capDelayMs`、`attemptSoFar>=maxAttempts`、并发合并截止时间 | 预期 `RangeFile.retryAfterSeconds` 按 [0,300] 解析、两处 429 共用且非法回退指数；`SegmentedRangeDownloader` 共享 `AtomicLong` 冷却只延不缩、请求前等待可取消；断言已写，未跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `RangeFile.java`；`SegmentedRangeDownloader.java`；`RangeChecks.java`；`SegmentedRangeChecks.java`；`CheckpointIdentity.java`；`S03CheckpointChecks.java` | 已修旧版只认 1–4 位整数秒与无跨分片共享截止时间；`check_segmented.py` 旧阈值保持 | 主对话串行复跑 `check_range.py`、`check_segmented.py`、`check_s01_live.py` |
| S03-2 接入下载器及真机注入 | 接入 S03-1/2 决策后注入 200 忽略 Range、错误 206、416、等长换内容、429、过期地址，核对无错拼/无无限重试 | 预期安全重取或明确提示；本轮未接入、未执行 | 未开始 | 现有 `TransferService.java`（过期 B 站地址刷新约 892 行起）、`BiliRouteCheck.java`；无新运行产物 | 原生 Windows 已有断点恢复，本轮未做同条件对照 | 先离线串行复跑，再真机回环/公网注入 |
| S03-3 离线：默认重新导入不写明文私链 | `GeneralDownloadManager` 默认 `rememberLinks=false`；检查 `task.properties` 只有 `sourceHash`、无明文 `url`/`sealed`；旧 `url` 回写移除 | 读码符合；运行时未复跑。注意通用下载与媒体传输索引是两套存储 | 开发中（代码已写，待主对话串行 JVM 复跑） | `GeneralDownloadManager.java` 346–351、475–486；`LinkViewModel.kt` 37–43、474–478；`TransferService.java` 383–405 | 未对照 Windows；无新离线/真机证据 | 主对话串行跑相关 JVM/夹具并检查任务文件 |
| S03-3 离线：主动加密保存与撤销清理 | 主动勾选 `rememberSealed`/开启 `rememberLinks`；检查 AES-GCM `.sealed` 写入、失败不提交、关闭开关清空密文、完成/丢弃清 `.sealed` | 读码符合设计；Keystore 仅真机可验；`ComicStore` 存在手动清理列表重复 | 开发中（代码已写，待主对话串行 JVM 复跑） | `ResumeLink.java` 11–41；`GeneralDownloadManager.java` 483–486、951–958；`TaskIndex.java` 12–20；`MediaPublication.java` 166–175；`TransferService.java` 298–307、339–355 | 未对照 Windows/竞品 | 真机验证 Keystore 与清理残留 |
| S03-3 真机：默认重新导入、主动加密保存、撤销后再冷启 | RMX2176 等真机，分别执行默认重新导入、开启主动加密、撤销后冷启 | 预期默认无明文私链、主动保存需本机解密、撤销后不能恢复；本轮未操作设备 | 未开始 | 无新真机证据 | 未取证 | 等主对话授权/安排真机复测 |
| S03-3 真机：撤销和成功后无可复用密文、强停后用户重开 | 强停/杀进程后由用户点击重开；核对任务目录与 SharedPreferences 无残留 `.sealed` 或明文私链，不要求系统自动唤醒 | 预期无可复用密文且 `START_NOT_STICKY` 不自动恢复；本轮未操作设备 | 未开始 | `TransferService.java` 474–531、1153–1184；`TaskIndex.java`；无新真机证据 | 未取证 | 真机复测并脱敏取证 |

## 命令与结果

两轮均按铁律未执行任何 Java/JVM、Gradle 或设备命令，也未执行 git 写操作；因此生产修复与新增断言均无「离线通过」或「实机通过」记录。待主对话串行复跑：

```bash
# 在仓库根目录，使用项目虚拟环境，全部串行执行
python android/tests/check_range.py
python android/tests/check_segmented.py
python android/tests/check_s01_live.py
python android/tests/check_s03_checkpoint.py
```

- `check_range.py` 编译 `RangeFile.java`、`SegmentedRangeDownloader.java`、`RangeChecks.java`，`RangeChecks` 入口保持 `app.link.mobile.RangeChecks`，仍按 mode 0–7 与既有 PASS 行输出，追加新 PASS 行。
- `check_segmented.py` 编译 `RangeFile.java`、`SegmentedRangeDownloader.java`、`MediaFailover.java`、`SegmentedRangeChecks.java`，入口保持 `app.link.mobile.SegmentedRangeChecks`，原有场景与 `/throttle` 时序断言不变，追加并发冷却 PASS 行。
- `check_s01_live.py` 使用真实 `RangeFile.download`，新增方法未改动 `download`/`transfer`/`Hook`/`Progress` 签名与包可见性；仍需复跑确认外部调用兼容。
- `check_s03_checkpoint.py` 仅编译第一轮独立文件，预期成功输出 `PASS S03 checkpoint identity, range decisions and 429 backoff`。

## 接入建议（供主对话实施）

1. `RangeFile.transfer`（约 218–363 行）：把 `.checkpoint` 读写迁移/兼容到 `CheckpointIdentity.Meta`；读取旧二进制文件时继续兼容并补 `resourceTag/startUrlHash`（`lastModified` 从响应头记录）。在 289–297 行响应分支调用 `validatePartialResponse`/`validateRangeNotSatisfiable`；200 一律走 `RESTART_FROM_ZERO_ON_NEW_FILE`（写新临时文件后替换，禁止追加）；416 按 `localBytes`、断点总长、服务端总长和强/弱 ETag 分流；等长强 ETag 变化作废旧断点并清 `.checkpoint`/`.seg.meta`。
2. `RangeFile.download`（约 140–193 行）429/瞬时错误分支（153–166 行）：替换临时 `retryAfterSec`/`600*retries` 为 `BackoffPolicy.onRateLimited`，按 `attemptSoFar` 耗尽后抛错提示稍后再试；在多 lane/多请求共用的冷却点使用 `mergeCooldownDeadline`。注意 `HttpStatusException` 目前只保留整数秒，需扩展为传递原始 `Retry-After` 或解析后的延迟，以支持 HTTP-date。
3. `RangeFile.transfer` 的 206 保存与 `save(...)`（314–341、122–134 行）：写 Meta 时补 `lastModified`、`resourceTag`（例如 `Hook.representationIdentity` 与业务 plan generation 摘要）、`startUrlHash = CheckpointIdentity.sha256Hex(source)`；`savedTag` 仍只返回强 ETag，避免旧调用方拿到弱标识。
4. `SegmentedRangeDownloader`：`.seg.meta`（374–455 行）补身份字段；`probe` 416 分支（530 行）、`connectRange` 响应校验（750–767 行）与 `runSegment` 429（891–898 行）接入同一决策和全局冷却；`Job` 可持有 `AtomicLong cooldownDeadline` 用 `mergeCooldownDeadline` 更新所有 worker 的 `sleepRetry` 截止时间。
5. `MediaFailover`（87–202 行）与 `TransferService.fetch/fetchWithCandidates`（744–890 行）：把已有 `savedTag`/样本 ETag 比较扩展为 `canReuseCheckpointAcrossNode`；换源前读取本地 Meta 的 `resourceTag`（从 `RecoveryPlan.identity`/plan generation 派生摘要）；拒绝复用或新节点结果不匹配时调用 `reuseReasonOrExplain` 写入脱敏状态提示，避免把不同内容拼到旧分片。
6. 接入后必须保留 `RangeFile.strongTag` 与旧 `.checkpoint`/`.seg.meta` 兼容；新增测试只在离线通过并补真机证据后再勾选 S03-1/2/3。

## 已知风险与回退

- 新 `CheckpointIdentity` 是保守策略：206 且 `requestedFrom>0` 时缺少强 ETag 或任一方为弱 ETag 会要求作废旧断点重下，可能牺牲少部分无强 ETag 源的可续传性；这是防错拼的预期取舍。
- `BackoffPolicy` 的 `capDelayMs` 只封顶指数退避；若服务端 `Retry-After` 大于 cap，会按服务端要求等待更久，不提前重试。上层如需限制单次等待，可把该结果作为显式错误/提示上抛，而不是缩短到 cap 以下。
- `Meta.fromLine` 对 `v=1` 且 `total` 合法但缺可选字段的旧/精简行宽容降级为 null/`-1`；未知版本、重复字段、非法 Base64、非法 `startUrlHash` 和带裸 CR/LF 的行返回 null，不抛未捕获异常。旧二进制断点格式不经过该解析器。
- 416 完成分支复验 `.checkpoint` 中已校验前缀的摘要并补算整文件摘要落盘；若本地文件在前缀之后被外部篡改且到达 416，由于旧 `.checkpoint` 不保存整文件摘要，无法从旧记录证明尾部，需要靠强 ETag/长度条件；因此保留「前缀摘要 + 总长 + 强 ETag」条件，避免破坏既有 checkpoint 格式。
- 回退方法：第二轮修改集中在 `RangeFile.retryAfterSeconds`/`parseUnsatisfiedRangeTotal`/`verifyCompletedLocal`/`clearStaleLocal`、`RangeFile.transfer` 的 416/429 分支、`SegmentedRangeDownloader` 的静态冷却合并与 `Job` 冷却等待；如需回退，反向恢复这些方法/分支并删除 `RangeChecks`/`SegmentedRangeChecks` 新增断言即可，不影响第一轮 4 个独立文件。未执行 git 回滚，现有启动路径与旧断点格式保留。

## 下次首个动作

主对话按串行约束优先运行 `python android/tests/check_range.py`、`python android/tests/check_segmented.py`、`python android/tests/check_s01_live.py` 复验第二轮生产修复与外部调用兼容，再运行 `python android/tests/check_s03_checkpoint.py`；如失败按报错定位到对应方法/新增断言；真机 S03-3 仍需另行安排设备证据。

## 换源内容身份一致性（本批新增）

本批只修改/新增 `MediaFailover.java`、`S03FailoverIdentityChecks.java`、`check_s03_failover_identity.py` 并追加本小节；未改 `TransferService.java`、`SegmentedRangeChecks.java`、`CheckpointIdentity.java` 或其他文件。纯 JDK 约束保持，`MediaFailover` 仍只依赖 `java.*` 和同包 `RangeFile`/`SegmentedRangeDownloader` 既有能力；既有 `candidates`、`sample`、`rank`、`Routes`、`fetch`、`retryableNodeError` 的方法签名与语义未变。本地测试状态：开发中（代码已写，待主对话串行 JVM 复跑）；本批未执行 JVM、未构建 APK、未执行 git 写操作。

### 新增 API（均在 `app.link.mobile.MediaFailover` 包内可见）

```java
static final class Representation {
    final String etag;          // 去首尾空白后的原始校验值（弱 ETag 保留原样）
    final String strongEtag;    // 仅当原始值通过 RangeFile.strongTag 时为非空
    final String resourceTag;   // 去首尾空白后的业务内容标识，空白归一为 null
    final long contentLength;   // -1 表示未知；小于 -1 抛 IllegalArgumentException
    Representation(String strongEtagInput, String resourceTag, long contentLength);
    boolean hasStrongEtag();
    boolean hasWeakEtag();
    boolean hasResourceTag();
}

static final class ReuseDecision {
    final boolean reuse;
    final String reason;
}

static ReuseDecision canReuseRanges(Representation local, Representation candidate);

// 便捷布尔重载（6 个基础参数）
static boolean canReuseRanges(String localStrongEtag, String localResourceTag, long localContentLength,
                              String candidateStrongEtag, String candidateResourceTag, long candidateContentLength);

static boolean shouldSwitchNodeOnStatus(int httpStatus, boolean timedOut);
static boolean shouldSwitchNodeOnStatus(IOException failure);
```

`MediaFailover.candidates(primary, backups, maxCandidates)` 签名/返回顺序/上限语义不变，内部改用 `URI` 严格过滤：拒绝非 HTTPS（scheme 大小写不敏感）、缺失 host、非法 URI 以及 `getRawUserInfo() != null` 的带 userinfo 候选（如 `https://user:pass@host/...`）；去重保序和 `DEFAULT_MAX_CANDIDATES` 截断保持原样。

### 区间复用条件矩阵

| 旧节点身份 | 候选节点身份 | 判定 | 原因文案 |
|---|---|---|---|
| 强 ETag `E1` | 强 ETag `E1` 且长度兼容（任一未知或双方相等） | `reuse=true` | `强 ETag 一致，复用已校验区间` |
| 强 ETag `E1` | 强 ETag `E1` 但双方长度已知且不等 | `reuse=false` | `新旧节点缺少一致的强 ETag 或内容标识，无法证明字节同源，已放弃旧区间从头下载以防错拼` |
| 强 ETag `E1` | 强 ETag `E2`（`E1 != E2`，即使 resourceTag/长度相同） | `reuse=false` | `强 ETag 不一致，内容版本已变，重新下载` |
| 弱 ETag / 无强 ETag | 弱 ETag 且字符串不相等（任一方弱值与对方不等） | `reuse=false` | 无法证明字节同源，放弃旧区间从头下载以防错拼 |
| 无强 ETag 或弱 ETag | 双方 `resourceTag` 非空相等且 `contentLength > 0` 且相等 | `reuse=true` | `内容版本标识与长度一致` |
| 弱/无强 ETag + resourceTag | resourceTag 为空/不等、长度未知/不等/非正 | `reuse=false` | 无法证明字节同源，放弃旧区间从头下载以防错拼 |
| 仅 host/CDN 不同，无强 ETag/无有效标识 | 任意 | `reuse=false` | `新旧节点缺少一致的强 ETag 或内容标识，无法证明字节同源，已放弃旧区间从头下载以防错拼` |

- 强 ETag 判定复用 `RangeFile.strongTag`：必须带双引号且非 `W/` 弱标识；弱 ETag 永不当作强凭证。
- 双方强 ETag 相等但长度冲突、双方弱 ETag 不相等、resourceTag 无法证明或任何一方为空时都保守拒绝，不拼接旧字节。
- 返回结果对象不包含 URL、ETag 明文或 resourceTag 值到日志；`reason` 仅输出固定中文解释，避免临时签名链接外泄。

### 节点切换判定矩阵

| 条件 | `shouldSwitchNodeOnStatus` | 说明 |
|---|---|---|
| `401/403/410/412` | `true` | 过期/失效签名 URL、节点级拒绝或条件失效，可切下一候选 |
| `408/429` | `true` | 超时或限流，可切下一候选；上层仍受候选上限与退避约束 |
| `500–599` | `true` | 节点/服务端瞬时错误 |
| `timedOut=true` | `true` | 网络超时/连接重置由调用方归类后触发 |
| `404` | `false` | 单文件直链通常全局不存在，不盲目换源；B 站等签名 URL 场景由 `TransferService` 明确区分过期/节点问题 |
| `400`、其他 4xx、`200/304`、`<=0` 且未超时 | `false` | 策略/请求问题，不切换 |

- 保留既有 `retryableNodeError(IOException)` 原样：仍把 403/404/410/412/408/429/5xx、SocketTimeout 与普通 IO/EOF 视为节点级可重试，不把 401 新增进旧方法；新的 `shouldSwitchNodeOnStatus(int,boolean)` 与 `shouldSwitchNodeOnStatus(IOException)` 提供场景化判断：`LowSpaceException`、用户 pause/`InterruptedIOException`、策略 `Invalid` 均返回 false，HttpStatus 走状态表。
- 候选列表仍由 `DEFAULT_MAX_CANDIDATES=3` 有界；`MediaFailover.fetch` 每个候选最多尝试一次，不会无限循环。

### 测试与脚本

- `android/tests/S03FailoverIdentityChecks.java`：覆盖 Representation 强弱 ETag 归一、强 ETag 同/异与长度兼容/冲突、强 ETag 不一致否决 resourceTag、弱 ETag 不单独证明、弱值不等拒绝、resourceTag+长度复用、无凭证拒绝原因含「无法证明」「防错拼」「从头下载」、6 参数布尔重载、候选过滤 HTTP/userinfo/非法 URL、去重保序、上限及 0 夹到 1、`shouldSwitchNodeOnStatus` 对 401/403/408/410/412/429/5xx/超时 true 与 400/404/304/200 false、IOException 重载对超时/连接失败/EOF true 与 LowSpace/pause/Invalid/404 false，以及旧 `retryableNodeError` 的 404=true/401=false 语义保持。
- `android/tests/check_s03_failover_identity.py`：风格同 `check_s03_checkpoint.py`，优先 `JAVA_HOME`/`shutil.which`/回退 `D:/jdk21/bin`，`javac -J-Xmx256m` 与 `java -Xmx256m` 各 60 秒超时，临时目录位于 `.tmp/` 并自动清理；编译源文件为 `RangeFile.java`、`SegmentedRangeDownloader.java`、`MediaFailover.java`、`S03FailoverIdentityChecks.java`；成功输出 `PASS S03 failover identity, range reuse and candidate safety`。
- 既有 `check_segmented.py` 兼容确认：`SegmentedRangeChecks.java` 对 `MediaFailover.Sample/Routes/rank/candidates/fetch/retryableNodeError` 的调用与断言均保持可用；`candidates` 新过滤只额外拒绝非法/userinfo URL，原测试候选均为合法 HTTPS 普通 URL，输出顺序与上限不变。`check_cn_media_prod.py` 仍可编译 `MediaFailover.java`（未新增外部依赖）。

### TransferService 接线建议

1. 旧节点切换/重新解析 URL 前构造 `local` 表示身份：`strongEtag` 取 `RangeFile.savedTag(file)`（或当前 checkpoint/Meta 的强 ETag），`resourceTag` 取 `RecoveryPlan.identity()` / 解析 plan generation / 轨道稳定标识的摘要（不要存明文签名 URL），`contentLength` 取当前断点总长或已知 probe 总长。
2. 候选节点探测或新解析结果返回后构造 `candidate`：`strongEtag` 取探测响应强 ETag，`resourceTag` 取新解析结果的业务稳定标识，`contentLength` 取已知总长。调用 `MediaFailover.canReuseRanges(local, candidate)`：
   - `decision.reuse == true`：继续复用现有 `.checkpoint`/`.seg.meta`，按原 Range/If-Range 校验恢复；
   - `decision.reuse == false`：先清理旧 `.checkpoint`/`.seg.meta` 与待写前缀（或交由 `RangeFile` 的 reset 分支处理），把 `decision.reason` 写入脱敏状态提示，再从 0 下载新节点内容，绝不把旧字节拼到新节点响应上。
3. 在 `TransferService.fetchWithCandidates`/`MediaFailover.fetch` 的节点失败路径，按场景用 `shouldSwitchNodeOnStatus(status, timedOut)` 判断是否切换下一候选；401/403 过期签名 URL 不再卡死单节点，404 直链缺失去重报/提示而不盲目循环；本地 `LowSpaceException`、用户暂停/取消、策略 `Invalid` 一律停止换源。每个候选仍受 `DEFAULT_MAX_CANDIDATES=3` 上限约束，不新增无限重试。

建议主对话串行复跑：

```bash
python android/tests/check_s03_failover_identity.py
python android/tests/check_segmented.py
```

本批测试状态保持 `开发中（代码已写，待主对话串行 JVM 复跑）`。
