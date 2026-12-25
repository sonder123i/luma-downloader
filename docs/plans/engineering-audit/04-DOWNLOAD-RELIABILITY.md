# 04 · 下载核心与可靠性审计（AI-02）

## 0. 范围、基线与口径

- 审计对象：Luma Downloader / 微光下载器仓库 `E:/link`，Windows 下载链路与 Android A11 实验性原型下载链路。
- 基线：分支 `main`，HEAD `7349831460df991b769a8d0bcbab0643299b51ed`；审计日期 2026-12-24。
- 工作区状态：既有未提交修改 `docs/NEXT.md`、`docs/README.md` 与未跟踪 `docs/plans/ANDROID-OSS-RESEARCH.md` 均属于其他会话，本轮未读取后修改、未覆盖。
- 方法：只读静态审查 + 复用既有测试源码与历史验收记录（`docs/NEXT.md`、`tests/`、`android/tests/`、`android/README.md`、`docs/KNOWN-ISSUES.md`、`docs/plans/ANDROID-OSS-RESEARCH.md`）。未执行联网、真实账号、真机或破坏性测试，也未重跑耗时回归；仅使用 `.venv/Scripts/python.exe` 校验本轮生成的 JSON/CSV 结构。Python 测试条目为源码中的用例名，不代表本轮重新执行通过。
- 机器可读结果：`docs/plans/engineering-audit/data/reliability-matrix.csv`（35 行全场景）、`.tmp/engineering-audit/parts/findings-AI-02.json`（6 项发现，ID 前缀 `REL-`）。
- 严重度结论：**未发现可确凿定为 P0 的已发生缺陷**。P0 级候选（发布后索引不同步、未知长度截断媒体）在静态审阅中表现为条件风险或平台缺口，按证据降为 P1/P2（见第 4 节）。Android 正式开发前最需要处理的是发布对账与进程死亡恢复两项 P1。

## 1. Windows 完整调用链

| 阶段 | 入口函数 | 输入 → 输出 | 状态所有者 | 失败 / 取消 / 重试 / 重启恢复 | 已有测试（源码） |
|---|---|---|---|---|---|
| 用户输入与链接识别 | `link_downloader/next_ui/controller.py:1953` `submitMixedText` / `:1972` `submitWebText` → `_submit_mixed_text` `:1978`；解析 `_parse_real_text` `:1841`；`link_input.py`、`url_guard.py:14` | 粘贴文本 → 解析条目（entryKey、source、canonical、私有地址内存表 `_private_urls`） | `RealStageController` + `ParsedEntriesModel`；临时地址仅内存 | 新提交清空旧 checks、取消预览并 `invalidate`；`_start_entry_inspect` `:2198` 先 `_cancel_checks`；非法/受限 URL 在入口拒绝；旧模板/旧回调以 job/token 代次丢弃 | `tests/test_link_input.py`；`tests/test_parity127_input.py`；`tests/test_next_ui_contracts.py::test_preview_bridge_drops_stale_job_completion` 等 |
| 站点路由与资源解析 | `worker.py:830` `_run` → `inspect` `:1316`、专门 `inspect_parts/collection/space/favorites/youtube_playlist/gallery` 分支；`web_media.run`；`site_media`、`bilibili_collection` 等 | 请求 JSON（stdin）+ 原始 URL → `result`（title/heights/formats/entries/cover） | 每次 `DownloadJob` 子进程；`PreviewBridge` 跟踪请求代次 | 超时/网络/DRM/登录/风控错误经 `download_diagnostic` 映射固定文案；取消关闭 stdin/结束进程，worker 空 stdin 直接退出 | `tests/test_reliability_v2.py`；`tests/test_bilibili_parts.py`；`tests/test_parser_v2.py`；`tests/test_m5_sources.py` |
| 分集/文件选择与下载确认 | `enqueueEntry` `:4219`；`openOutputConfirmation` `:4908`；`_build_output_confirmation` `:4726`；`submitOutputConfirmation` `:4960` | 选中条目 + `_params`（质量/编码/输出/目录/命名模板/重名策略）→ 确认预览、`requests` 列表、一次性 token | `_output_confirm_*` + `ParsedEntriesModel`；历史 ID 绑定 | 确认 token 一次性且校验快照；变化则标 stale 重新确认；校验不可用/质量不匹配拒绝；`reuse_pending=True` 阻止同任务重复入队 | `tests/test_output_confirmation_parity.py::test_open_sanitizes_urls_and_double_submit_only_enqueues_once`；`tests/test_reliability_v2.py::test_restart_and_resume_keep_recipe` |
| 任务入队 | `video_queue.py:773` `enqueue_outputs`、`:823` `enqueue`、`:726` `save`（`QSaveFile`） | 请求列表 → 一条原子快照写入 `video-tasks.json` 与内存 `tasks` | `VideoQueue`（`video-tasks.lock` 保证单写入者） | 全部预检通过后单次提交，失败回滚内存；`reuse_pending` 合并同参数任务；仅允许 `QUEUE_OPERATIONS` 白名单；每次输出确认只有一个快照 | `tests/test_queue_regression.py`；`tests/test_queue_v2.py`；`tests/test_queue_priority.py`；`tests/test_business_audit_regressions.py` |
| 任务执行与调度 | `video_queue.py:1097` `start_next` / `:1130` `_start`；`download_job.py:135` `start` / `:356` `process_finished`；`worker.py:830` `_run` | 任务记录 → 子进程 worker（`-m link_downloader.worker`）与 stdout JSON 事件流 | `VideoQueue.active`（单任务活动槽与 worker 池）、`DownloadJob` 每 attempt 状态 | `_start` 预分配 stage binding 写入 running 记录；取消 `DownloadJob.cancel` 关闭通道并释放 Windows Job；worker 异常以固定错误返回；成功结果发布后才完成；旧 attempt 信号由 active 身份检查丢弃 | `tests/test_queue_regression.py::test_pause_retry_ignores_previous_attempt_and_cancel_discards_checkpoint`；`tests/test_transfer_flow.py`；`tests/test_fault_injection.py` |
| 网络读取 | `worker.py:104` `SingleVideoDL.urlopen` `:235`；`native_ranges.py:329` `open_media` / `:192` `RangeReader`；`media_ranges.py:97` `ordered_blocks`；`http_resume.py:76` `FileState.open`；`public_network.py:34/81`；`pan_engine.py:277` `request` | URL/请求 → 字节流或已校验分块 | 单 worker 进程 + `FileState`/`DashState` 内存校验器；超时与连接上限在 `settings`/队列 | 仅公网地址与无代理受限传输；强 ETag/If-Range/206/Content-Range/长度/identity 严格校验；5xx/瞬时错误有界退避，429/503 Retry-After 以 `ServerBusy` 停止并保留前缀；多次分片失败回退单连接；过期地址最多一次重解析 | `tests/test_media_ranges.py`；`tests/test_http_resume.py`；`tests/test_media_resume.py`；`tests/test_public_network.py`；`tests/test_reliability_v2.py::test_public_channels_expiry_one_renewal` |
| 临时文件写入与断点保存 | worker `_http_file` `:285`、`_download_stream` `:351`；`media_resume.py:29` `Checkpoint`；`dash_resume.py:85` `DashState`；`stage_cleanup.py:59` `create_stage` / `:165` `write_ready` | 网络字节 → `.part`/`.ytdl` 与 `.json` 断点（保存在保存目录任务专属隐藏路径）；stage 目录 + `.owner` | 保存目录隐藏断点文件由任务 ID 指定；stage 目录由 owner token 归属；worker 只写当前 stage | 断点以 fsync+临时文件替换原子写入并记录已写前缀 SHA-256；恢复先校验清单/长度/摘要，不匹配从头下载；暂停/失败/完成清理断点；stage 仅能由匹配 token 且目录解析一致的清理删除，拒绝链接/junction | `tests/test_media_resume.py`；`tests/test_dash_resume.py`；`tests/test_http_resume.py`；`tests/test_review_queue_c2.py`；`tests/test_transfer_recovery_local.py` |
| 资源合并 | yt-dlp `FFmpegMerger` / `FFmpegExtractAudio` / `VideoRemuxer`（`worker.py:1601-1647` 选项与后处理 hook）；`product_check.py:70` `mux` | 视频轨 + 音轨/字幕轨 → 暂存成品 | worker 进程；进度经 `postprocess_progress` 发送 | 仅 `post_hooks` 收集恰好 1 个完成文件才可继续；合并失败异常终止不发布；`output_verify`/`product_check` 检查轨道、时长、分辨率与编码 | `tests/test_bili_merge_audio.py`；`tests/test_audio_extract.py`；`tests/test_review_media_c6.py`；`tests/test_worker_phases.py` |
| 成品校验 | `worker.py:792` `verify_selected_output`（`output_verify.py:105` `verify`）；`product_check.py:27` `inspect`；`output_verify.py:52` `verify_demux`（仅 `web_media.py` 未知长度/图集触发） | 暂存文件 + 请求期望 → 通过或固定错误 | worker 内本地校验；子进程超时有界 | 校验失败 `UserError`，不发布；仅 opt-in `verify_output` 走 `verify_selected_output`，随后 `product_check.inspect` 总是执行；视频通道缺少全量解复用（REL-003） | `tests/test_output_pipeline.py`；`tests/test_review_media_c5.py`；`tests/test_worker_phases.py`；`tests/test_gallery_pacer.py` |
| 成品发布 | `queue_publish.py`（`:128` `build_record`、`:254` `publish_staged`）；`download_job.py:52` `publish_video` / `:78` `publish_output`；`video_queue.py:457` `_publish_hook` | 暂存文件 + 输出规格 → 保存目录最终路径；先持久化 `pendingPublish` + stage `.luma-ready.json` | `VideoQueue` 任务记录 + `pendingPublish`/`pendingCompletion` 内存与磁盘 | 先记录发布意图，再以 Windows 独占 rename/硬链接不覆盖发布，冲突自动编号；记录失败 `PublishDeferred` 保留暂存暂停待重试；拉起后 `recover_publish`/`recover_stage` 仅按文件身份对账；清理仅删带 token 的 stage | `tests/test_review_queue_c1.py`；`tests/test_review_queue_c3.py`；`tests/test_business_audit_regressions.py`；`tests/test_remove_completed.py` |
| 历史记录 | `history_bridge.py:59` `record_parsed` / `:85` `bind` / `:144` `observe` / `:160` `backfill`；`controller.py:1466` 完成任务观测 | 解析/入队事件 + 完成 filePath → `history.sqlite3` 条目与文件绑定 | `HistoryBridge` 独占 `HistoryStore`；失败只提示不阻塞队列 | 解析先记，入队后 `bind`，完成 `observe`；未绑定先存内存 `_pending` 待 bind 刷新；DB 错误 `_fail` toast，重启 `backfill` 补偿；缺失文件只读展示并需用户确认重新定位 | `tests/test_history.py`；`tests/test_integrated_workflow.py::test_history_failure_is_reported_while_queue_continues`；`tests/test_history_relocate_store.py`；`tests/test_fault_injection.py::test_history_full` |
| 文件打开 | `controller.py:5726` `openSaveLocation`；`:7468` `historyOpenFolder`；`:7459` `historyOpenFile`；`QDesktopServices.openUrl` | 任务/历史记录 → 系统文件管理器打开文件或目录 | 由 `history.py` 文件状态（present/missing/unavailable）和路径存在性校验决定 | 仅 present 状态文件或存在目录可打开；失败 toast 提示；`historyReopen` 以净化后重新打开地址重新解析 | `tests/test_integrated_workflow.py::test_history_page_reopens_and_reports_moved_file`；`tests/test_history_copy_path.py`；`tests/test_history_relocate_ui.py` |

补充：网盘（pan-engine）独立通道由 `pan_engine.py` 维护常驻子进程与 JSON 协议；队列在 `download_queue.py` / `next_ui/controller.py:1410` `_on_engine_event` 接收 `tasks` 快照与 `progress` 事件；工作台分享批量提交由 `receipt_ledger.py` 持久化 pending/unknown 回执（`tests/test_next_ui_receipt_ledger.py`）。pan-engine 为仓库内预编译二进制 `.tools/bin/pan-engine.exe`，Go 源码不在仓库，故引擎内部 Range/ETag/任务恢复实现未取证（见第 5 节）。

## 2. Android 完整调用链

| 阶段 | 入口函数 | 输入 → 输出 | 状态所有者 | 失败 / 取消 / 重试 / 重启恢复 | 已有测试（源码/历史验收） |
|---|---|---|---|---|---|
| 用户输入与链接识别 | `LinkViewModel.kt:259` `onInputChange` / `:285` `pasteAndIdentify` / `:305` `handleIncomingShareText` / `:337` `identify`；`LinkPlanner.java:45` `plan`；`ShareParser.java:94` `parse` | 输入文本（≤16384 字符）→ `LinkPlanner.Result` 条目与计数 | `LinkViewModel` `_uiState`；`SavedStateHandle` 仅保存输入与 parsed 标志 | 识别前 `resetParsedState` 递增 revision、取消 `parseJobs`、清 batch 与选择态；超过 50 条拒绝；每次最多 20 个系统文件；解析失败为 entry error/issue 不创建任务 | `android/tests/CoreChecks.java`（ShareParser/LinkPlanner 分类与 50 条）；`android/tests/BatchChecks.java` |
| 站点路由与资源解析 | `LinkViewModel.kt:606` `inspectBiliVideo`、`:660` `loadBiliStream`、`:568` `downloadDropbox`；`PublicMedia.java:99` `inspect`/`:182` `stream`/`:198` `cloud`；`Pan123.java:87` `list`/`:90` `link` | 链接/条目 → `PublicMedia.Video`（分集/cid）、`Stream`（质量/url/audio）、Dropbox 直链、123 文件列表/临时地址 | `LinkViewModel` 各条目状态 map；123 会话令牌仅内存（`panSession`） | 协程 Job 按 key 取消并以 revision 丢弃旧回复；`PublicMedia` 校验域名、重定向上限、bvid/aid 与分页一致性、H.264/AAC 轨道、响应大小；错误映射中文提示；无自动地址续期 | `android/tests/MediaChecks.java`；`android/tests/PanChecks.java`；`android/tests/CoreChecks.java`；`android/README.md` A03/A10 模拟器记录 |
| 分集/文件选择与下载确认 | `selectBiliPart` `:647`、`openBiliPartPicker` `:720`、`openBiliQualityPicker` `:728`、`inspectDocuments` `:750`、`prepareBatchSummary` `:452`、`confirmBatchQueue` `:507` | 分集索引/画质/系统 URI/批量勾选 → 确认模态（汇总/重复数/不支持数）→ `DirectBatch.Item` 列表 | ViewModel 状态与 `DirectBatch`（内存防重复提交集合）；SAF URI 只在确认后的 Intent extra | 切换分集/画质取消旧流 Job；批量确认先 `commit(added)`，逐个加密封存/入队失败则 `uncommit` 可重试；默认不保存直链/不限制 Wi-Fi | `android/tests/BatchChecks.java`；`android/tests/CoreChecks.java`；`android/README.md` A08 批量去重记录 |
| 任务入队 | `LinkViewModel.kt:1317` `enqueue` / `:1361` `enqueueQuietBlocking` / `:1389` `blockStateBlocking` / `:1411` `alreadySavedBlocking`；`TransferService.java:110` `start`；`TransferQueue.java:38` `activate` | 任务参数（id=SHA-256(identity)、URL/ref/audio/expected/name/sealed/wifi）→ 进程内 `pending` 请求 + 队列条目 | `TransferService.pending`/`queue` 均为静态内存；`SharedPreferences(STORE)` 持久化状态/name/time/file/sealed 等索引键 | 重复 activate 返回 -1；服务 `accept`/`begin` 校验 startToken/generation 阻止暂停后旧请求启动；`startForegroundService` 抛异常 rollbackActivate；但 ViewModel 忽略 `start()` 返回值（REL-005） | `android/tests/QueueChecks.java`；`android/tests/TaskIndexChecks.java`；`android/tests/BatchChecks.java`；`android/README.md` A09 记录 |
| 任务执行 | `TransferService.java:153` `onStartCommand` / `:204` `run` / `:381` `transfer`；单线程 `worker` ExecutorService | 请求 Intent → `run` 取得写入者槽并执行 `transfer` | 服务实例 `owned`/`activeHandles`；`TransferQueue` 单写入者；`prefs` 进度文本；`MediaStore` | 暂停 `pause()` 置 PAUSED 并 abort 当前连接；服务销毁/超时按 `ServiceExit` 决定保留暂停或清除中断项；捕获异常由 `ErrorMapper.classify` 写固定错误；`finally` 释放 writer 与 Activity 关联 | `android/tests/QueueChecks.java`；`android/tests/ServiceExitChecks.java`；`android/tests/CoreChecks.java`（ErrorMapper/TaskSnapshot）；`android/README.md` A09/A10 模拟器记录 |
| 网络读取 | `TransferService.java:310` `openConnection` / `:324` `fetch` / `:277` `waitForNetwork`；`RangeFile.java:144` `transfer`；`Sources.java:24` `trusted` | URL + 可选 Wi-Fi 绑定 → `HttpURLConnection` / 重定向 / 字节流 | `ActiveHandle`（当前连接、取消标志）；`Network` 绑定在请求期间 | 仅 HTTPS 与可信域名（ref 限定 bilivideo）；最多 6 次 HTTPS 重定向且禁止降级/用户信息；仅 Wi-Fi 任务等待 Wi-Fi/非计费 VPN 最多 2 分钟；瞬时错误最多重试 3 次并退避；暂停不重试 | `android/tests/RangeChecks.java`；`android/tests/CoreChecks.java`；`android/README.md` A05/A07/A08 模拟器记录 |
| 临时文件写入与断点保存 | `RangeFile.java:83` `save` / `:101` `download` / `:144` `transfer`；`DocumentCopy.java`；`TransferService.transfer` 的私有目录 `filesDir/transfers/<id>` | 字节流 → `primary`/`audio`/`.checkpoint`（含 source/target/etag/total/count/前缀摘要）；SAF 文档复制流 | 每个任务私有目录；断点由 `RangeFile` 写入并记录 `target`/强 ETag；目录不存明文链接 | `sync` 后经 `.tmp` 原子 `ATOMIC_MOVE` 写入断点；恢复先校验 source 摘要、强 ETag、总长、已写前缀 SHA-256 与 Content-Range；损坏/变化从头请求；取消校验不写断点 | `android/tests/RangeChecks.java`（JVM 回环真实 HTTP 临时文件）；`android/tests/DocumentChecks.java`；`android/README.md` A06/A08 强停记录 |
| 资源合并 | `JoinTracks.java:70` `join`；`TransferService.transfer` `:396-403` | `primary` 视频 + `audio` 音轨 → `joined.mp4` | 任务私有目录；`MediaMuxer` 临时输出；失败 finally 删除目标 | 合并每样本检查停止/中断；要求 video/avc + audio/mp4a-latm；处理 B 帧末尾时间戳、部分 B 帧 edit list；失败删除目标；无进程死亡对账（残留 joined.mp4） | `android/tests/MediaChecks.java`（可选真实三路径 JoinTracks，默认 CI 不传参）；`android/tests/check_mux.py`；`android/README.md` A04/A06 记录 |
| 成品校验 | 无独立成品校验函数；`RangeFile.transfer` 长度/类型校验 + `JoinTracks` 轨道检查 | 暂存媒体 → 质量判断（校验通过才进入发布） | 传输层 / 合并层 | 拒绝 html/json Content-Type 与非法编码；已知 Content-Length 时要求字节完整；单文件直链无容器/时长/可解码校验（REL-004） | `android/tests/RangeChecks.java`；`android/tests/MediaChecks.java`；`android/tests/CoreChecks.java`（错误映射） |
| 成品发布 | `TransferService.java:412-464` `MediaStore.Downloads` insert → 写流 → `IS_PENDING=0` → `prefs` 记录 `$id.file` → 删除私有暂存 | 暂存文件/授权文档 → `Download/Link` MediaStore URI + 索引完成记录 | `ContentResolver` 资源所有权 + `TransferService.prefs` 任务索引 | `IS_PENDING=1` 写入失败/取消时 finally 删除 pending 行；发布前设置 published=true；忽略 `commit()` 返回值且删除临时目录，缺待发布/对账（REL-001）；无同名显式处理（依赖 MediaStore 自动编号） | `android/tests/TaskIndexChecks.java`（键清理）；`android/tests/DocumentChecks.java`；无发布/索引窗口自动化测试 |
| 历史记录（任务列表） | `LinkViewModel.kt:971` `refreshTasks` / `:1005` `buildTaskSnapshot` / `:1097` `indexedIds`；`TaskSnapshot.java:51` `build`；旧 `DownloadManager` 查询 | `transferIndex` 键 + 队列内存状态 + `RangeFile.checkpointProgress` → `TaskSnapshot.Card` 排序分页 | `SharedPreferences("linkTransfers")` 为持久化事实，内存队列覆盖实时态；`SavedStateHandle` 保存筛选/分页 | 轮询 1.2s 重建列表；不知道总大小/进度显示 `—`/不确定进度；文件缺失在再次入队探测时清 `.file` 并提示“原文件已移除”；状态变化仅更新文案不重建按钮 | `android/tests/CoreChecks.java`（TaskSnapshot 各 Phase/can* 动作/进度/文案）；`android/tests/TaskIndexChecks.java`；`android/tests/ServiceExitChecks.java` |
| 文件打开 | `LinkViewModel.kt:1287` `openCompletedTask` / `:1302` `openLegacyTask`；`MainActivity.kt`/UI `OpenUri` 事件 | 完成的 `$id.file` URI → 通过 ViewModel 事件发出 `OpenUri(uri,mime)` | 系统 URI 权限/MediaStore；无本地路径复制 | 无 `.file` 时 toast 提示去 Download/Link 查看；打开失败由 Activity/系统处理（未在仪器测试验证） | `android/tests/CoreChecks.java`（done 卡片 canOpen）；无打开失败测试 |

## 3. 35 个故障场景矩阵摘要

完整逐项处理、证据、风险与建议见 `docs/plans/engineering-audit/data/reliability-matrix.csv`（UTF-8，11 列，35 行）。下表给出双端状态与关键结论；状态严格为：已有实现并有测试证明 / 已有实现但证据不足 / 部分实现 / 未发现实现 / 当前平台不适用 / 未取证。

| # | 场景 | Windows | Android | 关键证据/结论 |
|---|---|---|---|---|
| 1 | 链接解析后立即取消 | 已有实现并有测试证明 | 已有实现但证据不足 | DownloadJob 关通道/进程取消 + worker 空 stdin 退出；Android ViewModel 取消 Job 但缺测试 |
| 2 | 解析期间重复提交 | 已有实现并有测试证明 | 已有实现但证据不足 | PreviewBridge 失效/代次丢弃旧结果；Android revision+Job.cancel 代码存在无测试 |
| 3 | 旧回调晚于新请求到达 | 已有实现并有测试证明 | 已有实现并有测试证明 | 队列 attempt 身份、PreviewBridge、pan token；Android TransferQueue 双 token |
| 4 | 用户快速连续点击下载 | 已有实现并有测试证明 | 部分实现 | 确认 token/reuse_pending/DirectBatch 防重复；Android 忽略 start() 返回值误报（REL-005） |
| 5 | 入队后程序崩溃 | 已有实现并有测试证明 | 部分实现 | 重启 paused+stage/publish 对账；Android 队列计划仅内存（REL-002） |
| 6 | 排队期间修改下载选项 | 已有实现并有测试证明 | 已有实现但证据不足 | 选项随任务记录冻结，仅优先级/限速可改；Android 无测试 |
| 7 | 正在下载时暂停 | 部分实现 | 已有实现并有测试证明 | Windows 仅 queued/web/已获断点视频可暂停；Android 暂停即时断连并保留断点 |
| 8 | 暂停后立即恢复 | 已有实现并有测试证明 | 已有实现并有测试证明 | 旧写入者/旧 attempt 竞态保护；测试覆盖 |
| 9 | 下载过程中断网 | 已有实现并有测试证明 | 已有实现并有测试证明 | 有界重试+断点/等待网络；离线与模拟器记录，真实弱网未测 |
| 10 | 网络恢复后地址发生变化 | 已有实现并有测试证明 | 已有实现并有测试证明 | 源指纹/强 ETag/摘要校验，不匹配从头下载；RangeChecks 7 模式 |
| 11 | Wi-Fi 切换到移动网络 | 当前平台不适用 | 已有实现但证据不足 | Android 仅 Wi-Fi 绑定/2 分钟等待；仅模拟器 Wi-Fi 开关，无真机蜂窝切换 |
| 12 | 服务器忽略 Range | 已有实现并有测试证明 | 已有实现但证据不足 | Windows 严格 206/回退单连接/从头；Android 200 无 Content-Range 重置分支缺显式用例 |
| 13 | 错误 Content-Range | 已有实现并有测试证明 | 已有实现并有测试证明 | 精确区间/长度校验，不符回退完整请求 |
| 14 | ETag 发生变化 | 已有实现并有测试证明 | 已有实现并有测试证明 | 强 ETag、If-Range；RangeChecks mode 1/4/5/6/7 |
| 15 | 资源长度发生变化 | 已有实现并有测试证明 | 已有实现但证据不足 | 长度/清单校验；Android 缺显式总长变化用例 |
| 16 | 下载地址过期 | 已有实现并有测试证明 | 未发现实现 | Windows 一次自动重解析+身份核对；Android 仅报错提示手动重导 |
| 17 | 下载过程中磁盘空间不足 | 部分实现 | 已有实现并有测试证明 | 入队/启动/发布前空间检查与 ENOSPC 分类；Windows 并发/合并预留缺口；真实满盘未测 |
| 18 | 临时文件损坏 | 已有实现并有测试证明 | 已有实现并有测试证明 | 前缀 SHA-256/清单/断点原子写入；RangeChecks 损坏/追加/校验取消 |
| 19 | 下载目录权限失效 | 部分实现 | 已有实现但证据不足 | 写探测/错误映射/pending 清理；真实 ACL 撤销与 SAF 权限回收缺仪器/真机证据 |
| 20 | 多任务同名文件 | 已有实现并有测试证明 | 已有实现但证据不足 | Windows 编号不覆盖+身份对账；Android 依赖 MediaStore 自动重命名未验 |
| 21 | 分轨下载只有一条轨道成功 | 已有实现并有测试证明 | 部分实现 | 合并失败/缺轨拒绝发布；Android 失败清理分支无自动化测试 |
| 22 | 音视频合并过程中异常退出 | 已有实现并有测试证明 | 部分实现 | Windows 进程隔离+stage 保留对账；Android 残留 joined/断点无启动对账 |
| 23 | 成品保存成功但数据库写失败 | 已有实现并有测试证明 | 部分实现 | Windows pendingPublish/ready/commit 重试；Android 发布后才写索引且忽略 commit（REL-001） |
| 24 | 数据库显示完成但文件不存在 | 已有实现并有测试证明 | 已有实现但证据不足 | Windows 文件状态展示/重定位；Android alreadySavedBlocking 探测并清 `.file`，无测试 |
| 25 | 成品发布时用户取消 | 已有实现并有测试证明 | 已有实现但证据不足 | 发布前取消丢弃暂存/删除 pending；Android 发布窗口竞态无仪器测试 |
| 26 | 应用被系统回收 | 已有实现并有测试证明 | 部分实现 | Windows 崩溃重启恢复；Android 仅索引+加密直链可恢复（REL-002） |
| 27 | Android 前台服务超时 | 当前平台不适用 | 已有实现但证据不足 | `onTimeout`+`ServiceExit` 规则有 JVM 测试；Android 15+ 真机未取证 |
| 28 | 网盘账号失效 | 部分实现 | 已有实现并有测试证明 | 错误映射/Pan123 401/403/429 测试；真实账号失效未测 |
| 29 | 网盘请求已经被服务端接收但响应丢失 | 部分实现 | 当前平台不适用 | 分享批量提交 receipt ledger 强测试；单任务 resume 仍可能重复转存；Android 无服务端提交 |
| 30 | 网盘重试产生重复任务 | 已有实现并有测试证明 | 已有实现并有测试证明 | reuse_pending/回执 unknown/DirectBatch/TransferQueue 防重；Android 提示误报单独记 REL-005 |
| 31 | 用户移除记录后已有文件是否受影响 | 已有实现并有测试证明 | 已有实现但证据不足 | Windows 保留成品/历史、仅清理有身份断点；Android 代码语义一致但缺自动化/模拟器检查 |
| 32 | 临时文件清理范围是否受任务所有权约束 | 已有实现并有测试证明 | 部分实现 | Windows owner token/链接拒绝/父目录校验 12 项测试；Android 路径按 id 拼接且无链接/伪造测试 |
| 33 | 下载成功但真实媒体不完整 | 部分实现 | 部分实现 | Windows 视频通道仅 ffprobe（REL-003）；Android 单文件无容器校验（REL-004） |
| 34 | 未知文件大小是否被错误显示为 0 | 已有实现并有测试证明 | 已有实现并有测试证明 | 双端均显示 `—`/不确定进度而非 0；Android Compose 视图无 UI 级断言 |
| 35 | 错误分集或错误画质是否可能被提交 | 已有实现并有测试证明 | 部分实现 | Windows 入队与发布前规格校验；Android 校验分集/轨道并回退可用画质，缺选择器竞态仪器测试 |

## 4. 发现明细

### REL-001 · P1 · Android 成品已发布到 MediaStore 后缺少待发布记录与启动对账，且忽略索引 commit 结果

- 类别/证据：`RISK`（源码事实 + 触发条件），置信度 HIGH，状态 `verified`（代码路径已核，运行注入未执行）。
- 位置：`android/src/app/link/mobile/TransferService.java:444-464`（`transfer`）；`android/compose/app/link/mobile/LinkViewModel.kt:1005-1061`（`buildTaskSnapshot`）、`:1287-1300`（`openCompletedTask`）；`android/src/app/link/mobile/TaskIndex.java:11-30`。
- 事实：`resolver.update(dest, IS_PENDING=0)` 成功后置 `published=true`；随后 `prefs.edit()...commit()` 的布尔返回值被丢弃，未持久化待发布记录，接着无条件删除 `primary/audio/output` 与任务目录。重开或刷新只凭 `transferIndex` 中的 `$id.file` 判定完成。
- 触发：发布成功（IS_PENDING 已清）到 `$id.file` 落盘之间进程被杀/系统回收，或磁盘满/存储故障使 `commit()` 返回 false。
- 影响：`Download/Link` 已有成品，但任务索引缺失完成 URI：任务卡不显示完成、无法直接打开，重复导入可能再次下载同名/重复文件；暂存与断点已被清理，缺少恢复或对账依据。
- 已有保护：`IS_PENDING` 失败时 finally 删除 pending 行；`TaskIndex.finished` 清理 `.sealed`；`android/README.md` 已列为待补测缺口。
- 已有测试：`android/tests/TaskIndexChecks.java`（仅索引键）、`ServiceExitChecks.java`（退出决策）；无发布/索引窗口测试；仓库没有 `androidTest` 仪器测试。
- 缺失测试：commit 失败（返回 false）必须保留暂存并标可重试；发布后、索引前杀进程再重开必须对账已发布文件而不重复下载。
- 建议：在清除 `IS_PENDING` 前写最小待发布记录（任务 id、显示名、目标目录/URI），发布后检查 `commit()` 返回值；commit 失败保留暂存与记录；启动/刷新时针对“有待发布记录但缺 `$id.file`”任务查询 MediaStore 对账，只认明确属于本任务的发布结果，不覆盖用户文件。成本 M，回归风险 MEDIUM，需高级复核（发布状态机与 Android 共享存储契约）。

### REL-002 · P1 · Android 待执行请求与队列仅驻留进程内存，进程被回收后未完成任务无法自动恢复

- 类别/证据：`FACT`，置信度 HIGH，状态 `verified`（静态代码与 README 记录）。
- 位置：`android/src/app/link/mobile/TransferService.java:25-27, 61-74, 162-202, 443-462`；`android/compose/app/link/mobile/LinkViewModel.kt:1113-1148, 1209-1227, 1317-1359`；`android/src/app/link/mobile/TaskSnapshot.java:51-104`；`android/src/app/link/mobile/ResumeLink.java:26-41`。
- 事实：`TransferService.queue` 与 `pending` 为静态内存容器；`resumeTask`/`resumeAllTasks` 依赖 `pending[id]` 重建请求；仅显式勾选加密直链可经 `ResumeLink.open` 重建同一 URL；B 站分集/画质计划、123 临时地址、SAF 授权与下载选项均未持久化。
- 影响：进程被回收或强停后，所有未完成的任务索引虽然保留为中断态，但除加密直链外均需重新导入/重新选择；断点因缺少同身份计划无法自动复用，长任务进度可能被浪费。Android 正式开发的恢复承诺与当前实现不符。
- 已有保护：任务索引保留状态/名称/时间/`.file`/`.sealed`；加密直链 Keystore AES-GCM 按任务 id 绑定；RangeFile 断点文件保留在私有目录；A06/A08 模拟器验收证明加密直链强停恢复有效。
- 已有测试：`android/tests/TaskIndexChecks.java`、`QueueChecks.java`、`ServiceExitChecks.java` 仅覆盖纯模型与键清理；`android/README.md` 明确未保存链接需重新导入，未覆盖 B 站/123/SAF 进程死亡恢复。
- 缺失测试：进程强杀（含后台回收）后重开对各类任务的恢复/提示仪器测试；持久化计划重开后 B 站分集/画质重建、123 重新取链、SAF 重新授权路径。
- 建议：持久化用户确认的最小任务计划（来源、公开作品/分集标识、画质/输出选项、目标目录、阶段状态）；继续不落临时地址与令牌，重开后重新解析/授权；启动对账将可重建任务置为待继续/暂停，不可重建任务明确提示。成本 L，回归风险 MEDIUM，需高级复核（Android 持久化与安全边界）。

### REL-003 · P2 · Windows 视频通道成品校验仅覆盖容器元数据，完整解复用校验 verify_demux 未接入

- 类别/证据：`RISK`（调用点事实 + 未复现触发条件），置信度 MEDIUM，状态 `partial`。
- 位置：`link_downloader/worker.py:792-800, 1666-1674`；`link_downloader/product_check.py:27-67`；`link_downloader/output_verify.py:52-149`；`link_downloader/web_media.py:1065-1080, 1292-1301`。
- 事实：`verify_selected_output` 仅调用 `output_verify.verify`（ffprobe 读取格式/流元数据、时长、分辨率、帧率、音轨时长差），随后 `product_check.inspect` 再做 ffprobe；`verify_demux`（ffmpeg 全量 `-xerror` 解复用到 null）只被 `web_media` 路径在无法确认字节数等场景调用，视频/音频/裁剪 worker 路径没有调用。
- 触发：渐进式媒体源不提供可校验 Content-Length 或提前正常关闭连接，yt-dlp 视为完成；容器头与元数据完整但尾部截断的文件可能通过 ffprobe 元数据检查。
- 影响：截断/尾部损坏成品可能被判完成并发布；`web_media` 同类风险已有全量解复用兜底，视频通道缺少同等强度保护。
- 已有保护/测试：`tests/test_review_media_c5.py` 覆盖 `verify_demux` 成功/失败/超时与 web_media 接入；`tests/test_review_media_c6.py` 覆盖坏 MP3；`tests/test_worker_phases.py` 覆盖校验失败转 `UserError`（mock）；`tests/test_parity127_b7_order_download.py` 仅正常完整样本。
- 缺失测试：完整 moov 头 + 截断尾部 MP4 经 worker 下载通道必须拒绝发布；未知 Content-Length 服务端提前关闭夹具；大文件解复用超时/取消不误杀正常短片。
- 建议：在 worker 发布前接入有界 `verify_demux`（或至少在长度未知/与预期不一致时触发），`MediaCheckFailed` 转固定 `UserError` 并保留暂存/清理，`MediaCheckUnavailable` 明确降级诊断；补截断样本回归。成本 S，回归风险 MEDIUM。

### REL-004 · P2 · Android 单文件直链发布前无容器/时长/末帧校验，未知长度截断响应可能被保存

- 类别/证据：`RISK`，置信度 MEDIUM，状态 `partial`。
- 位置：`android/src/app/link/mobile/RangeFile.java:201-246`；`android/src/app/link/mobile/TransferService.java:381-448`；`android/src/app/link/mobile/JoinTracks.java:70-135`。
- 事实：`RangeFile` 只拒绝 html/json Content-Type 与非 identity 编码，已知 Content-Length 时校验 `count==total`，`total=-1` 时仅要求 `count>0`；`TransferService.transfer` 单文件直链在复制到 MediaStore 前没有媒体容器/时长/可解码校验；`JoinTracks` 只在合并时读取 AVC/AAC 样本并要求两条轨道存在，未比较预期时长或末帧完整性。
- 触发：服务器返回截断媒体且未给出 Content-Length（或给出的长度与截断体一致），扩展名/类型为受支持媒体；单文件任务完成即发布。
- 影响：不完整媒体以“已完成”保存到 `Download/Link`，用户打开才发现损坏；Android 缺少 Windows ffprobe/解码级校验兜底。
- 已有保护/测试：断点与强 ETag/长度/区间校验在 `android/tests/RangeChecks.java` 有 JVM 回环测试；`MediaChecks.java` 覆盖 Video/Stream 选择与可选真实 JoinTracks 轨道检查；`DocumentChecks.java` 覆盖复制长度与取消。
- 缺失测试：截断尾部且无 Content-Length 的 MP4 经传输/发布路径必须失败且无 MediaStore 成品；双轨末帧/时长缺失样本；Content-Type 伪装 video/mp4 的无效容器拒绝。
- 建议：发布前补有界本地媒体校验（MediaExtractor/解复用核对时长、轨道与末帧可读）；未知总长响应先做完整可读性检查或保守失败；补截断样本仪器/离线测试。成本 M，回归风险 MEDIUM，依赖 REL-003 的方案一致性。

### REL-005 · P3 · Android 快速重复点击时忽略 TransferService.start 返回值并提示已入队

- 类别/证据：`FACT`，置信度 HIGH，状态 `verified`。
- 位置：`android/compose/app/link/mobile/LinkViewModel.kt:1317-1359`（`enqueue`，`:1352` 忽略返回值）；`android/src/app/link/mobile/TransferService.java:109-124`；`android/src/app/link/mobile/TransferQueue.java:37-49`。
- 事实：`enqueue` 在协程中通过 `blockStateBlocking` 后调用 `TransferService.start(app, req)` 但不检查返回值，随即 toast“已加入后台下载队列”并跳转任务页。`start` 在 `activate` 返回 -1（已排队/运行或暂停任务旧写入者未退出）时返回 false；`onStartCommand` 的 `accept` 返回 null（请求投递前已移除/重启）时也会丢弃且无反馈。
- 影响：不会产生重复任务或双写入者（队列模型保证），但用户看到错误的成功提示；快速双击/旧写入者未退出时无法得知操作被拒。
- 已有保护/测试：`android/tests/QueueChecks.java` 覆盖重复 activate 被拒、恢复竞争与失效 token；`BatchChecks.java` 覆盖批量重复确认不去重新增。
- 缺失测试：ViewModel 层同一文件快速双击只入队一次且第二次提示非成功；暂停旧写入者未退出时点击继续给出等待提示。
- 建议：检查 `start()` 返回值并按队列实际状态提示“已在队列/正在暂停请稍后”；可对提交中按钮禁用或按任务 id 合并提交。成本 XS，回归风险 LOW。

### REL-006 · P3 · Windows 历史库写入失败仅提示不重试，依赖下次启动回填

- 类别/证据：`RISK`，置信度 HIGH，状态 `partial`。
- 位置：`link_downloader/history_bridge.py:85-99, 110-142, 160-166`；`link_downloader/next_ui/controller.py:812-818, 1481-1484`。
- 事实：`HistoryBridge._complete` 捕获 `HistoryStorageError` 后仅 `_fail` 返回 None，不放入 `_pending` 重试（只有 `unbound` 结果会进入）；`bind` 失败同样不排队重试；`_on_history_failed` 仅更新错误与 toast，需下次启动 `backfill` 才重试。
- 触发：任务完成/绑定时历史 SQLite 临时不可写（满盘、占用、权限短暂异常），且当前会话不重启。
- 影响：队列与成品完好但历史记录暂缺绑定或完成条目，历史页无法定位成品直到重启；错误被提示但不自动恢复。
- 已有保护/测试：`tests/test_integrated_workflow.py::test_history_failure_is_reported_while_queue_continues`、`tests/test_fault_injection.py::test_history_full`、`tests/test_integrated_workflow.py::test_restart_backfills_bound_completions_once`。
- 缺失测试：会话内存储恢复后无需重启自动补齐（且不重复/不错误绑定）；bind 失败后完成记录同会话补偿。
- 建议：为历史写入/绑定失败增加有界会话内重试（与 `_pending` 合并，保持幂等与去重），保留启动 backfill 兜底。成本 S，回归风险 LOW。

### 非缺陷/已确认限制（不单列问题）

- Windows 普通视频在首个 `dashReady` 断点前不支持暂停（`video_queue.py:1483-1488`），属于明确的“仅可验证续传任务可暂停”产品约束，UI 有提示与测试（`test_dash_pause_is_enabled_only_after_a_checkpoint`）。
- Windows 移除已完成任务保留成品与历史、移除未完成任务清理已保存断点，符合负责人 2026-12-23 明确要求；`tests/test_transfer_recovery_local.py`、`test_remove_completed.py`、`test_completed_history.py` 证明。
- Android 画质不可用时回退到可用质量/最高兼容轨道（`PublicMedia.java:137`，`MediaChecks.java` 固定该行为），任务名与提交使用实际 `stream.quality`；需要确保 UI 明示实际质量而非用户请求值，作为 Android 选配 UI 的验证项，不单独定为缺陷。

## 5. 未取证、阻塞与限制

- `BLOCKED`：pan-engine（`.tools/bin/pan-engine.exe`）为预编译二进制，仓库无 Go 源码；网盘任务内部的字节续传/ETag/长度/服务端幂等/账号失效后的任务恢复无法静态核验，Windows 网盘侧仅能证明 Python 协议层和队列/错误映射（`pan_engine.py`、`download_queue.py`、`next_ui/controller.py`、`receipt_ledger.py`、`pan_recovery.py`）有实现与测试。矩阵中相关行为标为“部分实现”或“未取证”（引擎内部）。
- 真实网络/账号/设备未执行：真实 B 站/YouTube/抖音/小红书/Instagram/KUAISHOU/X/网盘账号、真实 CDN 地址过期与镜像切换、真实磁盘满/ACL 撤销、Android 真机 Wi-Fi↔蜂窝切换与锁屏后台下载、Android 15+ 前台服务超时、真实 MediaStore 同名重命名与 SAF 授权回收均未在本轮验证；Android README 明确这些边界（A06/A08 仅 Android 11 模拟器记录，A09/A10 仅合成样本）。
- 本轮未运行耗时回归或测试套件，避免与主控报告冲突；`docs/NEXT.md` 记录的 72/72 与 `verify_portable.py` 39.3s 离线验收是既有历史记录，只作为“已有测试记录”引用，不代表本轮复测。
- 平台/测试边界：仓库仅 `android/tests/*.java` JVM 离线检查和 `android/build/` 历史产物；没有 `androidTest` 仪器测试目录，Compose UI、MediaStore、Keystore、前台服务超时与厂商行为均缺自动化实机证据。
- 本报告写入的文件仅限：`docs/plans/engineering-audit/04-DOWNLOAD-RELIABILITY.md`、`docs/plans/engineering-audit/data/reliability-matrix.csv`、`.tmp/engineering-audit/parts/findings-AI-02.json`，临时生成脚本在 `.tmp/engineering-audit/AI-02/`。未修改任何业务源码、测试、现有文档或 git 状态。
