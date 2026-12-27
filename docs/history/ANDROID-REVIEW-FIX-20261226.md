# 未提交代码联合审查与分阶段根因修复 · 2026-12-26

对照上游 Link Downloader 2.9.7（提交 `19d30db`）完成四模块只读联合审查（确认 4 个 P0、14 个 P1 及多项 P2 与「重复造轮子」问题），随后分 5 阶段落地根因修复与离线回归。**本轮未 git commit、未推送、未改 `dist`、正式签名或 `lint-baseline.xml`；未向手机安装新 APK。**

## 落地修复摘要

| 阶段 | 根因修复 |
| --- | --- |
| 1. P0 与取消语义 | `JoinTracks`：`trackDurationUs` 改用独立临时 `MediaExtractor` 扫描，绝不再把合并 reader 游标推到 EOF（修无 `KEY_DURATION` 容器报 `Empty track`）；`commonBase` 忽略负 AAC priming 取非负最小值，且保留音频首包负 PTS 原值交 `MediaMuxer` 生成 skip edit list（不再 `max(0,...)` 把 priming 播成空白帧）；去掉 dummy EOS 样本。`GeneralDownloadManager`：暂停不再递增 `runToken`（避免 `hooks.cancelled()` 误判 true 跳过断点保存），`Session.stop` 补齐连接断开与 worker 唤醒；`GeneralFileTransfer` 优先识别 `paused()` 保存断点、加回 HTTP 416 归零自愈、流内策略中断检查 `pausePersistenceFailed`、周期检查实时剩余磁盘空间。`TransferService.start` 遇到残留 journal 先走 `Publication.recover` 分流，不再一票否决导致一键重试死结。`BiliMultiSelect` 放行 `CancellationException`，`LinkViewModel` 取消/代次变化统一走恢复未提交勾选分支。`RangeFile` 仅把非 `SocketTimeoutException` 的 `InterruptedIOException` 当用户暂停；`SegmentedRangeDownloader` 分段超时走普通重试、探测超时不取消降级单连接（429/503 仍保留分段断点）。`ServiceExit.orphanStatus` 改为精确前缀白名单，不再吞掉「下载或合并未完成…」失败原因。 |
| 2. 流量保护重构 | `NetGuard` 对齐上游：`sessionAllowed` 与 `userExempt` 改为**纯内存**（SharedPreferences 只存 mode），`Handler.postDelayed` 回免费网络满 60s 精确清理、离开免费网络取消计时；`blocksTask` 绝不豁免任务自身 `wifiOnly`；支持视频 64 hex 与通用 20 hex 任务 id；增加 `blocksOnline` 区分断网与策略拦截；`WeakReference` 持有 Application Context 消除 Lint `StaticFieldLeak`。新增 `NetHold` 记录流量保护挂起任务：视频队列接入 net-held 暂停（释放 worker 与 CPU 锁，无 15 分钟超时，连回免费网络由 `NetGuard` listener 自动恢复；手动暂停绝不自动恢复）；通用队列 `waiting` 任务按任务 id 检查豁免，手动点继续才授予 `exemptIfBlocked`。`TransferService` 改为 `networkSlots`(2) 与 `local`(2) 分离：合并/发布前先释放网络名额再拿本地位（对齐上游 `VideoSlots.switchTo`）；`ActiveHandle` 改多连接集合跟踪（分段下载全部 socket 可断）；非 `wifiOnly` 任务也绑定 `waitForNetwork` 返回的 `Network`；链接过期重解析走 `PublicMedia` 支持传入 `Network` 与取消检查的重载。`AboutSheet` 订阅 NetGuard listener 实时刷新状态。 |
| 3. 通用前台服务与存储预算 | `GeneralTransferService` 改为**先 `startForeground` 成功再接管 session 派发任务**（修原先先异步 `tick` 开 worker 后 `startForeground` 被拒的时序），`abort`/`onDestroy` 清理锁与同步停止会话；补 `WifiLock`（仅传输/保存时持有）、`retryForeground` 区分立即重试与 30s 冷却轮询重试（Controller 轮询兜底 + 页面 `ON_RESUME` 触发）。两个前台服务 API 34+ 改用 `specialUse` 类型（Manifest 声明 `FOREGROUND_SERVICE_SPECIAL_USE` 权限与 `PROPERTY_SPECIAL_USE_FGS_SUBTYPE`），规避 Android 15 `dataSync` 6h 超时。删除自造的内存账本 `SpaceBudget`（随落盘不扣减预留导致双重计算），替换为 `DiskSpace` 实时剩余量检查（文件系统可用空间已扣除已写字节，无跨实例释放竞态），下载流和合并/导出全程按剩余字节检查目标卷，补齐 `GeneralStore.clean` 时间戳 `.tmp` 残留清理、`restoreIndex` 核对 MediaStore 行存在且非 pending、接入 `Content-Disposition` 文件名和 `publicDestination` 的 DNS 解析公网 IP 校验。 |
| 4. 发布与 LAN | `ComicStore.inspect` 行不存在返回 `null`（修违反 `Store` 契约导致 `recover` 永久卡 `CHECK`）；`MediaPublication.inspect` 与 `ONLY_PENDING` 对齐支持 rollback 后 owner=NULL；`ComicPublishBridge` 失败保留本地校验源供重建；`recover` 保持保守策略（读失败/远端缺失仍 CHECK，绝不误删成品）。`_lan_direct_files` 改为严格白名单：只要 `info`/`fmt` 有任何非空 `http_headers`（含 `Referer`/`Origin`/`User-Agent`）或 cookies 一律不导出裸 URL，并加 `public_network.check_syntax` 校验；直链大小未知时回退估算大小。`_default_resolve_url` 改用 `Popen` + `windows_job.attach_process`（`KILL_ON_JOB_CLOSE` 杀 worker 及 deno/ffmpeg 孙进程）与 POSIX `killpg`，支持 `cancel_event`；`LanSyncServer.stop()` 设置 `_stop_event` 取消解析；`LanSyncClient.resolve_url` 超时对齐 70s。Android `LanSync` 拒绝 `2130706433`/`127.1`/十六进制等非规范 IP 字面量并校验公网地址，`Client.request` 在 `finally` 中关闭流与断开连接并支持 `cancelActive()`；`LanSyncViewModel` 用 `resolveGeneration` + `cancelActive` 防迟到回调覆盖断开状态。LAN「加入本机下载」直接进 `GeneralDownloadController.submitDirectLink` → `GeneralDownloadManager.create`（支持无扩展名直链、公网 IP/DNS 校验、416 自愈），不再误走 `ShareParser` 后缀猜测或 B 站 CDN 无内网校验通道。 |

## 验证（全部串行 + 外层超时）

- 离线套件全部通过：`check_batch_and_mux`、`check_range`（新增 `SocketTimeoutException` 外层重试与 probe 超时降级用例）、`check_segmented`、`check_general_download`（新增 HTTP 416 归零自愈与 2MB 后暂停 `.gen-meta` 精确断点用例）、`check_general_manager`（NetGuard 桩对齐真实 `blocks(wifiOnly, id)`/`exemptIfBlocked` API，接入真实 `DiskSpace`）、`check_publication`（17 场景）、`check_recovery`（60 项）、`check_bili_selection`、`check_media_selection`（46 项）、`check_net_and_budget`（33 项：NetPolicy/DiskSpace/NetHold/CrashLog）、新增 `check_net_guard.py`（编译运行**真实 `NetGuard.java`**，覆盖磁盘豁免不恢复、60s Handler 定时过期、wifiOnly 不被豁免绕过、20 位通用 id 豁免、hex 校验）、`check_lan_sync.py`（98 项，新增 4 组非规范 IP 拒绝）、`run_jvm.py --suite a09`（257 断言）、`test_run_jvm.py`（31 项）、`python -m unittest tests.test_lan_sync`（13 项，新增超时杀进程与服务停止取消用例）。
- Gradle（JDK 21、`--no-daemon`、`-Xmx1024m`、`kotlin.compiler.execution.strategy=in-process`，未改 `gradle.properties`/`lint-baseline.xml`）：`assembleDebug lintDebug` BUILD SUCCESSFUL，Lint **1 hint / 13 基线 / 0 错误 / 0 警告**。Debug APK SHA-256：`e699d1cd3f8dda1b86156e0152230d188a41142cd50d35d0abb26c9c983f01cb`。
- `workspace_audit.ps1`：190 documents checked, 0 issues。收工核对无残留 Java/Gradle/Python 守护进程。
- 真机（realme X7 5G，SDK 31）组件级混流验证：未安装新 APK，用 `javac + d8` 编译独立 `JoinTracks` 验证 DEX 经 `app_process` 在真机直接调用 `JoinTracks.join`，历史授权样片 `.tmp/a01/flower.mp4 + .tmp/a03/audio.m4a` 合并成功，桌面 `check_mux.py` 解码逐帧 streamhash **完全一致**（成品 SHA-256 `a476a13ba56077cbe8d766b87b556219288254d4c3c95c462615a0485b73febd`，测试后手机 `/data/local/tmp/luma-muxcheck` 已删除）。另测 B 站 DASH 样片与合成 AAC（首包 `-1024` priming）：两轨包数、视频轨 streamhash 一致，音频包逐包 PTS 对齐（AAC 尾部 padding 长度差异与 HEAD 原版在相同输入下输出逐字节哈希一致，属 `MediaMuxer` 固有行为，非本次引入）。

## 追加修复（第二轮复查收尾）

- **修复上一轮新引入的连接集合误清**：原先 `hook.track(null)` 被分段下载用作整体结束信号，却被当成「清空所有连接」处理，导致单个分片重定向/结束或 probe 结束时误删其他并发 socket 的跟踪。现在改为精确 `untrack(connection)`：每个连接结束只移除自己（`SegmentedRangeDownloader.Job.unregister`、重定向和 `RangeFile` finally 均改为 `untrack(c)`），多连接集合在 NetGuard 断流与用户暂停时始终准确覆盖全部活跃 socket。附 `RangeChecks` 多连接跟踪断言。
- **候选源切换不再绕过流量保护**：`fetchWithCandidates` 中若任务因 NetGuard 拦截、用户暂停或服务关闭断流，不再把断流当作「CDN 节点故障」继续切换第 2、3 个备份 URL 消耗受限流量，而是直接中断转入 `waitForNetwork`/net-held。
- **`RangeFile` 强 ETag 判定统一**：`strongTag` 与续传 `resume` 共用同一严格规则（拒绝内嵌引号、空格与控制字符），消除两套正则/函数不一致。
- **重定向内网字面量防御**：`TransferService` 非 B 站合作 CDN 的重定向目标若为内网/回环/保留 IPv4 字面量直接拒绝；`LinkViewModel.failedResumableCount` 排除「从未开始过的默认等待状态」与流量保护/网络等待行，「重试失败 N 项」计数更准确。



- 新 APK 尚未覆盖安装到手机；视频 `net-held` 自动恢复（真机切移动数据）、`specialUse` 长时间后台、Android 15 真机 API 35 行为未实测（当前真机为 Android 12）。
- 新前台服务 `specialUse` 的 `PROPERTY_SPECIAL_USE_FGS_SUBTYPE` 上架 Play 合规性需按发布渠道政策确认（本地分发不受影响）。
- 上游应用内 APK 更新（`AppUpdate`）仍未做；HLS 原型仍未接入 `TransferService`；`rememberSealed` 默认仍关闭。
