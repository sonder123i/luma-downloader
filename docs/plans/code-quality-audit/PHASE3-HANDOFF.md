# 第三阶段交接（剩余高优先级治理）· 2026-12-29

**第三阶段离线通过（未打包、未提交、未推送，自动推进至第四阶段）。** 完成全部 6 项高优先级治理项：W09、A02、A03、A04、A05、A06，未破坏第一、二阶段保护机制，工作树保持完整。

## 改动摘要

- **W09（`next_ui/controller.py`、`next_ui/updater_bridge.py`、`downloads/bridge.py`、`next_ui/comic_bridge.py`、`next_ui/desktop_parity.py`、`tests/test_updater_bridge.py`）**：
  - `RealStageController.active_background_task_count()` 聚合视频队列（实时快照/持久化/活动 worker 去重）、网盘队列、普通文件队列（`DownloadBridge.active_task_count()`）、漫画队列（`ComicBridge.active_task_count()`）、工具箱与智能库后台任务；任一来源计数异常或文件存储异常返回 `-1`，不再静默返回 `0`。
  - `UpdaterBridge` 引入确认快照 `_confirm_snapshot`，用户确认后至后台校验完成之间若新增任务或计数转未知，立即阻断启动并要求重新确认；安装器启动失败保持任务、断点及退出状态完好。
  - `ComicBridge` 补齐安全 `shutdown()` 并在 `controller.shutdown()` 中暂停在途漫画任务而不丢断点。
- **A02（`PublicMedia.java`、`TransferService.java`、`LinkViewModel.kt`、`MediaChecks.java`、`check_media_selection.py`）**：
  - 新增 `PublicMedia.streamForRecovery` 与 `pgcStreamForRecovery`，按原任务 `RecoveryPlan.separateAudio` 精确优先查询单文件（`fnval=0/1`）或 DASH，严格校验 `bv`/`cid`/画质/音视频结构，原规格消失时明确报错，绝不自动拼接不同规格。
  - `PublicMedia.fetchWbiKeys` 与 `stream` 区分 `SocketTimeoutException`（超时可按总预算 `STREAM_FALLBACK_BUDGET_MS` 回退）与用户取消（`cancelled`/非超时 `InterruptedIOException` 立即中止）。
- **A03（`SingleFileIntegrity.java`、`BiliMultiSelect.java`、`TransferService.java`、`LinkViewModel.kt`、`MediaChecks.java`）**：
  - 新增独立 Extra `mediaExactSize`（不触碰网盘 `expected` 语义，绝不将 DASH `estimatedBytes` 视作精确大小），由单文件 `durl.size` 传入。
  - `SingleFileIntegrity.verifyStagedMedia` + `verifyMp4Container` 在发布前校对精确字节数、HTML/类型伪装与 ISO BMFF 顶层盒结构（`ftyp` + `moov` + `mdat`/`moof` 且无截断尾盒），合法未知大小（`mediaExactSize=-1`）不误伤。
- **A04（`PublicationStoreSupport.java`、`MediaPublication.java`、`GeneralStore.java`、`ComicStore.java`、`GeneralDownloadManager.java`、`ComicPublishBridge.java`、`PublicationAdapterChecks.java`、`check_publication.py`）**：
  - `GeneralStore` 与 `ComicStore` 正式实现 `Publication.Store.indexedUri()`/`indexedName()`、`reconcile()`、`receiptStatus()` 与非覆写幂等 `index()`，且 `nameTaken()` 在提供方空游标时 fail-closed；`ComicStore.clean()` 不再清理归属不明文件。
  - `GeneralDownloadManager` 与 `ComicPublishBridge` 明确区分 `PRESENT`、`MISSING_AFTER_PUBLISH`（已发布后被用户移走/删除，不重建）与 `UNAVAILABLE`（提供方暂时不可用，保留核对）。
  - 新增真实适配器测试 `PublicationAdapterChecks.java`，直接实例化 `MediaPublication`、`GeneralStore`、`ComicStore` 跑通 81 项崩溃窗口/删档/停机/异属/幂等断言。
- **A05（`SiteAuth.java`、`AccountVault.java`、`LinkViewModel.kt`、`AccountChecks.java`）**：
  - `SiteAuth` 维护按站点单调递增的授权代次 `epoch(Site)`，`AccountVault.save/clear` 立即递增代次并清除 B 站 WBI 缓存。
  - `LinkViewModel` 在单条解析、流加载、批量确认、列表/单卡/CN 入队及分派中全程校验 `authEpoch`；换号立即令旧确认失效、阻断旧解析回写、停止提交剩余未接收项并保留已接收项与勾选，不泄露凭据或私密链接。
- **A06（`GeneralFileTransfer.java`、`RangeFile.java`、`GeneralDownloadChecks.java`、`check_general_download.py`）**：
  - 未知长度流（无 `Content-Length`/`Content-Range`）按窗口（默认 4 MiB）持续预留并核对磁盘余量，低于 16 MiB 安全余量主动停止并同步保存断点与 `.gen-meta`，不误伤已知长度流，避免高频磁盘探测。

## 验证记录（离线 / 合成响应 / 模拟磁盘与存储）

1. Windows W09：`tests.test_updater_bridge` + `tests.test_core_update_prefs` — 42 项通过（含真实 `RealStageController` + `DownloadBridge` + `ComicBridge` 接线与模拟安装器）。
2. Windows 快速门禁：`scripts/gate.py --suite fast` — 18 模块 279 项全部通过（42.15s）。
3. Android A02/A03：`check_media_selection.py`（121 项，含单文件/DASH/消失/错分集/超时取消/预算/截断 MP4/HTML/错类型/未知大小）+ `check_bili_pgc_plan.py`（22 项）通过。
4. Android A04：`check_publication.py` — 17 项状态机场景 + 81 项真实三适配器（`MediaPublication`/`GeneralStore`/`ComicStore`）检查通过。
5. Android A05：`check_accounts.py` — 93 项通过（含分站代次隔离与批量中途换号停止剩余提交）。
6. Android A06：`check_general_download.py`（110 项 + 12 MiB 回环续传/暂停/416）+ `run_jvm.py --suite range`（20 场景）通过。
7. 工程自检：`scripts/workspace_audit.ps1` — 343 份文档，0 问题，E 盘可用 59.52 GiB。

## 未验证范围

- Android Kotlin 全量 Gradle `:compileDebugKotlin`（计划在第四/五阶段后统一串行编译一次，节省本机资源）、真实 APK 打包、真实 MediaStore / 真机账号切换 / 真实站点与公网下载、Windows 实装静默更新重启。
