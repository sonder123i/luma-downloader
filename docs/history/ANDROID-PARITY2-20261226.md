# Android 对标补齐（第二批）· 2026-12-26

对照上游 Link Downloader 2.9.7（提交 `19d30db`）继续做核心模块审查与落地。本轮先并行做纯代码对照（子代理只读代码、不跑构建），按真实数据损坏/丢失风险落地可离线回归验证的修复，再构建并装机验证。**未提交、未推送，未动 `dist`、正式签名和基线配置。**

## 本轮修复与补齐

| 模块 | 问题与落地 |
| --- | --- |
| `BiliMultiSelect` | 单集解析 `SocketTimeoutException`（属于 `InterruptedIOException`）原先被当成用户取消，中止整个批次并丢掉剩余勾选集。现在只有线程中断标志或真实取消才中止批次；超时只跳过该集并继续后续集。 |
| `Publication` + `GeneralStore` / `ComicStore` / `MediaPublication` | 抽出公共 `Publication.matchesRow`：pending 行核对目录和随机 UUID marker（允许属主为包名或 rollback 后的 NULL），非 pending 行必须属主等于本应用且名称属于该任务的候选名。三者统一收紧 `cancelPending` / `publish` 的 `ONLY_PENDING` SQL 条件（owner、marker、目录）和 `markerExists` / `nameTaken` 的 `RELATIVE_PATH` / `IS_PENDING` 范围。`recover` 在 `uri` 尚未落盘遇到孤儿 marker 时调用 `discardMarkers` 主动清理（原先永久卡在 `CHECK`）。`RenameConflict` 时先确认原 pending 行仍存在再重试 `finish` 换下一个候选名，不再直接整文件重拷（避免 GB 级重复写入）。`clean()` 补删 `.seg.meta`、`.checkpoint.tmp`、`.gen-meta` 等 sidecar（`MediaPublication.clean` 原先漏删 `.seg.meta` 导致 `folder.delete()` 静默失败、残留目录无人清理）。 |
| 断点跨签名/跨源续传 | `RangeFile.Hook` 新增可选 `representationIdentity()`（默认空串，普通直链和通用下载行为完全不变）。B 站任务在 `TransferService` 按 `bili-track:<plan>:video/audio` 传入固定轨身份，使换签名 URL 或切换候选 CDN 时仍复用断点，且必须满足强 ETag 匹配、长度/Content-Range 匹配和本地前缀摘要校验，不满足仍从头请求。 |
| 链接过期自动重解析 | `TransferService` 对带 `RecoveryPlan.Kind.BILI` 的任务遇到 401/403/404/410/412 且候选源全部耗尽时，按原 `bv`/`cid`/`quality` 调 `PublicMedia` 重新获取一次新直链再重试；`MediaFailover` 把 412 纳入候选源切换。 |
| 旧 worker 复活竞态 | 回归测试在 `pause→立即 resume` 下复现了旧 worker 看到 `paused=false` 后重发 HTTP 请求、与新 worker 并发写同一文件的问题。`GeneralDownloadManager` 引入每任务单调递增 `runToken`，`pause`/`cancel`/每次派发都会使旧 token 失效，旧 worker 的 `paused()`/`cancelled()`/`catch` 状态覆盖全部据此拦截。 |
| 前台服务与通知 | `GeneralTransferService` 正常完成和 `onDestroy` 时补 `stopForeground(STOP_FOREGROUND_REMOVE)`（原先结束后前台通知 id=35 残留）。`TransferService` 前台启动被拒回滚时把 SharedPreferences 的「排队中」改回「已暂停」/中断提示；启动后首次接触时通过 `ServiceExit.orphanStatus` 把进程强杀遗留的「排队中/正在下载/正在合并」归一化为「已中断，点击继续下载」。 |
| 通用管理器拒绝恢复与空间 | `GeneralDownloadManager` 前台服务启动被拒不再把任务永久打成 `paused`，保留 `queued` 并设 30 秒冷却，`retryForeground()`（进入文件页时自动调用）可立即重试。新增 `Hooks.checkSpace` 在通用文件开始写盘前按 `StatFs` 可用块检查暂存卷空间，并在发布导出前检查目标 Download 卷空间（预留 5% 或至少 16 MB）。 |
| 合并完整性 `JoinTracks` | 复制结束和轨道扫描后检查 `MediaExtractor.getTrackCount()>0`，防止系统 extractor 服务中途死亡被当成正常 EOF 静默截断长片；音视频共用一个起始时间基准（消除负 AAC priming 与音画偏移）；去掉伪造的 0 字节 `BUFFER_FLAG_END_OF_STREAM` 样本（原先会多出一条假视频样本），保留原有尾部时长校验。 |
| 失败重试入口 | 任务页顶部在有可重试的失败/中断 B 站任务时显示「重试失败 N 项」（跳过用户手动暂停和需要重选文件的 doc/pan 任务）；`resumeAllTasks` 也覆盖非手动暂停的失败 B 站任务。 |

## 离线回归与构建

- `check_publication.py`（17 场景 + 新增行属主匹配、孤儿 marker 清理、冲突改名不重插测试）通过。
- `check_batch_and_mux.py`（含新增单集 `SocketTimeoutException` 不中止批次用例）通过。
- `check_recovery.py`（60 项）、`check_general_download.py`（49+回环）、`check_general_manager.py`、`check_media_selection.py`（46 项）、`check_segmented.py`（12 场景）、`check_bili_selection.py` 通过。
- `check_range.py`：原 14 项场景 + 新增「跨签名 URL 用固定身份从 `bytes=458710-` 续传」用例全部通过。
- `run_jvm.py --suite a09`：PASS（6 组 254 项断言，其中 `exit` 由 16 增至 24，覆盖孤儿状态规则）；`test_run_jvm.py` 31 项通过。
- `assembleDebug lintDebug`：BUILD SUCCESSFUL，Lint 1 条提示、13 条基线。最终 APK SHA-256：`2c5c801d59723c413e76ee65f04e168de4df957293384429d192213aa445b899`。

## realme X7 5G 真机复测

- 上述 480P 合并在中间包（含 `JoinTracks` 修改、不含最后 `ServiceExit` 纯函数小改）上真机完成：成品 26,309,419 B，`ffprobe` 为 h264 852x480 + aac、时长 212.31s（与音轨一致），`ffmpeg -xerror` 全片解码通过；暂存目录（含 `.seg.meta`）彻底删除；服务和 `Luma:media` 退出。其中一次中间构建期间改动的离线结果已保留，最后一次代码改动仅把孤儿判定提取为 `ServiceExit.orphanStatus` 纯函数并在 A09 覆盖。
- 最终 APK（`2c5c801d...`）已保留数据覆盖安装，手机 `base.apk` 与本机哈希一致。重启后 4 项视频任务均显示「已完成」，Wi-Fi、移动数据开启，通用下载设置保持并发 3、限速不限、仅 Wi-Fi 关闭，无前台服务或唤醒锁残留。

## 对照上游仍未补齐的差距（下一轮候选）

1. **流量保护 `NetGuard`**：上游区分 `NOT_METERED`/`TEMPORARILY_NOT_METERED` 与计费热点、检查 VPN 底层传输类型，支持 `ask/continue/wifi` 三档和会话内「本次允许流量」，只恢复被流量保护暂停的任务。本地目前只有逐任务/通用队列 `wifiOnly`，且 `wifiAllowed` 只看 `TRANSPORT_WIFI`（计费热点会误判为免费 Wi-Fi）。
2. **非 B 站直链的一键重试**：未勾选「本机加密直链」的直链任务在进程退出后仍无法一键重试（需重导入链接）；SAF 文档任务在 `pending` 丢失后需重新授权。上游对直链默认持久化可恢复凭据/任务快照。本地 `rememberSealed` 默认 false 是隐私取舍，需产品确认是否默认开启加密直链记忆。
3. **通用文件持久化恢复与杀进程核对**：通用任务重启后仍进 `paused` 需手动点继续（和上游视频队列一致）；未自动在应用冷启动时扫非「文件」页的恢复入口。上游在冷启动恢复所有任务卡片供「全部继续」。
4. **并发空间预留计数**：跨任务（视频 2 并发 + 通用队列并发）同时下载时的 `StatFs` 预检仍是各查各的，缺少进程级 `reservedBytes` 预留（在合并峰值时可能超额占用）；`TransferService` 导出空间检查用的是暂存卷而非 MediaStore 目标卷。
5. **`Publication.create` 写入失败即时清理**：当前依赖后续 `recover` 清理失败写入留下的 pending 行；若 `inspect` 返回 null（行已消失）但 `uri` 已写入 journal，恢复路径按设计走重建/核对，不会立即删除不可读的行（防止误删）。上游 `publishPending` 在 catch 里立即 best-effort 删除本次新建 URI。
6. **应用内更新（`AppUpdate`）与崩溃日志（`CrashLog`）**：上游有前台服务下载 APK + SHA-256 校验 + FileProvider 安装、以及脱敏 crash.log 本地落盘；本地均无（正式签名/升级链路仍待验证）。
7. **真机未实测**：过期链接真机触发自动重解析（离线测过 `RangeFile` 跨签名续传和 JVM 队列逻辑，未构造真机 2 小时过期）、真机强杀后处于运行态任务的 `reconcileOnStart`（实机测试任务在强杀前已秒完发布；离线 24 项 `ServiceExit` 断言已覆盖）。
