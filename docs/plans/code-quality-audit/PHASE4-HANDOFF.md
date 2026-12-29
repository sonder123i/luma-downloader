# 第四阶段交接（性能、资源与中优先级治理）· 2026-12-29

**第四阶段离线通过（未打包、未提交、未推送，自动推进至第五阶段）。** 完成全部 8 项中优先级治理项：W05、W07、W10、A07、A08、A09、A10、T03，全量快速门禁与双端离线套件保持全绿。

## 改动摘要

- **W05（`downloads/models.py`、`downloads/persist.py`、`downloads/manager.py`、`downloads/bridge.py`、`tests/test_general_download_bridge.py`）**：
  - 持久化字段新增 `filenameSource`（`manual` / `auto`），`confirmPreview` 区分用户手动确认文件名与批量自动推断文件名；`_execute` 二次探测仅更新 `auto` 名称，重启/重试后仍保留手动文件名与原有同名策略。
- **W07（`downloads/manager.py`、`downloads/bridge.py`、`FilesWorkspace.qml`、`tests/test_general_download_bridge.py`）**：
  - `FilesWorkspace.qml` 批量输入框 `onTextChanged` 立即调用 `invalidateBatchPreview()`，置脏并清空旧预览，阻断未重解析直接提交旧列表。
  - 新增 `DownloadManager.create_tasks_batch()`：单锁批内校验/去重/单次 `atomic_write_json` 落盘，10 条批量从 10 次写盘（累计 55 条记录）降至 **1 次写盘（10 条记录）**；部分失败保留未创建草稿，落盘异常整批回滚。
- **W10（`smartlib/store.py`、`tests/test_smart_s01_s03.py`）**：
  - `SmartLibraryStore.tx()` 将 `COMMIT` 纳入 `try` 块，失败后按 `conn.in_transaction` 回滚；若 `ROLLBACK` 亦失败则安全关闭并隔离异常连接 `_isolate_broken_connection()`；`_open()` 迁移异常同样按 `in_transaction` 防御回滚。
- **A07（`GeneralTransferService.java`、`check_general_manager.py`）**：
  - 新增纯函数分发规则 `GeneralTransferService.resolvePauseTarget(token, owner, lookedUp)`：仅受理与当前会话令牌严格匹配的暂停事件，旧通知（会话 A 被 B 接管后送达）直接忽略且不暂停 B，支持服务重建后凭有效令牌接管。
- **A08（`ComicResourceBudget.java`、`GeneralTransferService.java`、`GeneralDownloadManager.java`、`ComicDownloadJob.java`、`ComicSource.java`、`ComicMangaDex.java`、`ComicController.kt`、`ComicOnlineChecks.java`）**：
  - `GeneralDownloadManager.Session.stopAsync` 与 `GeneralTransferService.onDestroy`/`abort` 改为短锁撤销会话与状态、锁外异步断连与落盘，避免主线程/锁内阻塞。
  - 新增全局有界资源预算 `ComicResourceBudget`（全局最多 4 页下载线程与 4 并发许可、2 异步清理线程），`ComicDownloadJob.cancel()` 移出锁外异步断连，`ComicMangaDex.fetchPageToFile` 使用 64 KiB 流式直写临时文件消除 40 MiB 整块堆缓冲，`ComicController` 拦截重复在途任务提交。
- **A09（`GeneralDownloadManager.java`、`GeneralDownloadController.kt`、`GeneralManagerChecks.java`）**：
  - 统一 `paused`/`failed`/`cancelled` 恢复动作：`requiresOriginalLink()` 覆盖已取消且带有效 `sourceHash` 的缺链任务，`canResumeDirectly()` 明确禁止对缺链或无 `sourceHash` 任务展示无效「继续」按钮，单项与批量 `resumeTargets()` 完全一致。
- **A10（`BiliQualityGuidance.java`、`PublicMedia.java`、`WorkPoster.kt`、`MediaChecks.java`）**：
  - `PublicMedia.Stream` 将不兼容编码轨道（如 AV1-only 4K）分离至 `unsupportedCodecChoices`，不再误标为 `lockedChoices`。
  - `BiliQualityGuidance` 仅展示服务端实报的受限画质，彻底移除 `WorkPoster.kt` 凭空补出的 4K/1080P 锁定档位，区分未登录、本地授权过期、账号/大会员受限、编码不兼容与视频自身上限。
- **T03（`RetryBudget.java`、`RangeFile.java`、`SegmentedRangeDownloader.java`、`GeneralDownloadChecks.java` 及相关 JVM 脚本）**：
  - 将 `RetryBudget` 正式接入 `RangeFile.download()`（统一 503/429/SocketTimeout/IOException 尝试上限与退避）与 `SegmentedRangeDownloader.sleepRetry()`，并实测真实 `RangeFile.download()` 注入 503、429（含 `Retry-After`）与超时的尝试数及退避。
  - 其余 8 个策略类逐一核查结果（均未盲目删除）：

| 策略类 | 行数 | 生产调用现状 | 真实生产替代实现 | 处置结论 |
|---|---:|---|---|---|
| `RetryBudget` | 178 | **已正式接入** `RangeFile` & `SegmentedRangeDownloader` | 取代原分散重试循环 | **生产启用**，已补真实入口 503/429/超时测试 |
| `BiliAuthSessionGuard` | 309 | 仅测试 | `SiteAuth.epoch` + `AccountVault` + `LinkViewModel`（A05） | 保留作 S06 参考规范模型，不计作 `LinkViewModel` 覆盖 |
| `BiliSelectionSession` | 250 | 仅测试 | `BiliMultiSelect`（85 项实测）+ `LinkViewModel` | 保留作 S05 参考规范模型 |
| `BiliEnqueueVerifier` | 366 | 仅测试 | `BiliMultiSelect.Submission` + `LinkViewModel` | 保留作 S05 参考规范模型 |
| `BiliTrackPlan` | 1,309 | 仅测试 | `PublicMedia` + `RecoveryPlan` + `SingleFileIntegrity`（A02/A03） | 保留作 S06 参考规范模型 |
| `PanShareSessionGuard` | 488 | 仅测试 | `Pan123` + `LinkViewModel` | 保留作 S14 参考规范模型 |
| `ComicSelection` | 119 | 测试/规格复用（4 套件） | `ComicController` 选章状态 | 保留作跨套件选章参考契约 |
| `FairQueueScheduler` | 359 | 仅测试 | `GeneralDownloadManager.pump()` 优先级调度 | 保留作 S13 参考模型，真实调度由 `GeneralManagerChecks` 验证 |
| `CheckpointIdentity` | 563 | 仅测试 | `RangeFile` + `GeneralFileTransfer` + `RecoveryPlan` | 保留作 S03 参考模型，真实断点身份由 `RangeChecks`/`GeneralDownloadChecks`/`RecoveryChecks` 验证 |

## 验证记录（离线 / 合成响应 / 故障注入）

1. Windows W05/W07/W10：`tests.test_general_download_bridge` + `tests.test_smart_s01_s03` — 38 项全绿（含手动名重启保留、10 项单次写盘、SQLite COMMIT/ROLLBACK 授权拒绝故障注入）。
2. Windows 快速门禁：`scripts/gate.py --suite fast` — 18 模块 281 项通过（35.31s）。
3. Android A07/A08/A09：`check_general_manager.py`（含真实 `GeneralTransferService.resolvePauseTarget` 7 项断言 + `stopAsync` + 取消态重启补链/禁继续）+ `check_comic_online.py`（132 项含全局并发上限 ≤ 4 与慢断连异步取消 < 150 ms）通过。
4. Android A10：`check_media_selection.py` — 129 项通过（覆盖仅 480P、AV1-only 4K、未登录、过期授权、已登录受限、正常 4K）。
5. Android A06/T03：`check_general_download.py`（113 项含真实 `RangeFile.download()` 503/429/超时预算验证 + 回环）+ `run_jvm.py --suite all`（`parser` + `a09` 269 项 + `range` 20 场景，17.38s）全绿。
6. 工程自检：`scripts/workspace_audit.ps1` — 344 份文档，0 问题，E 盘可用 59.52 GiB。
