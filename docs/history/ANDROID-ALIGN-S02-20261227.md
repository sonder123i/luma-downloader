# ANDROID-ALIGN-S02-20261227 · S02 断网、锁屏与流量保护验收记录

- 计划编号：S02（M1 下载可信） · 日期：2026-12-27
- 源码基线：当前未提交工作树（HEAD `45347e6` 加前序未提交成果及 S01 收口修复），S01 全量 SHA-256 备份仍在 `.tmp/android-alignment/backup-baseline/`。未执行 git commit/reset/checkout，未推送、未更新 `dist/`、未改签名。
- 测试执行：所有 JVM 检查经 `run_serial.py` 串行锁运行（单 JVM `-Xmx256m`，外层硬超时，开始前检查 `FreeVirtualMemory >= 1500 MB`）；真机 ADB/熄屏/解锁只由主对话单线程独占执行。
- 设备状态：真机 RMX2176（Android 12），**双卡槽 SIM 状态 `ABSENT,ABSENT`**（`gsm.sim.state` 实测），蜂窝实网切换不具备硬件前提；手机存储剩余 86 GB。全部测试新增记录与新增文件在测后已 100% 清理还原（持久 `.name` 记录数恢复为 23，`Download/Link` 公共目录文件集合与测试前 19 个完全一致，用户明日方舟暂停任务 `.paused=true` 经 `<boolean>` 元素读回确认仍为 `true`）。

## 二、发现与最小修正

- **`TransferService.waitForNetwork` 离线重复写状态**：离线等待期间 `if(!policyNotified || !online)` 条件恒为 true，导致每 750ms 循环都会调用 `status(...)` 写 SharedPreferences（状态文案完全相同）。已改为 `if(!policyNotified)`：进入等待时只写一次状态文案（文案不变），减少长时间断网下的无效持久化写入；`handle.waiting` 唤醒锁状态更新逻辑保持不变。`assembleDebug` 随后串行编译通过。
- 既有测试桩使用说明（诚实记录非生产缺陷）：在编写 60s 回环与 15 分钟离线测试过程中，几次失败均定位在测试夹具自身（如回环源 0.2s 就下完未留部分前缀、信号量抢占调度竞态、`m.setEnabled(false)` 在 `create` 前导致拒绝建任务等），已通过源码栈/字段断言逐一证明修正的是夹具而非弱化生产断言；修正后全部测试真实跑通。

## 三、逐验收项记录

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S02-1a 断网 60 秒：稳定后连续 8 次采样零写入，恢复后原 ID 非零 Range 接回 | 127.0.0.1 回环 HTTP 慢源 + 真实 `RangeFile.download` 与真实 `TransferQueue`（3 MiB 强 ETag `"s02-strong-etag-v1"` 文件，首 128 KiB 门控确保停在中途再断网）；离线期间服务端拒绝响应且客户端开连接前 `online` 闸门阻断（模拟接口断开，不走蜂窝），`beforeRetry` 模仿 `TransferService.waitForNetwork` 阻塞至网络恢复 | **真实墙钟断网 60 秒**；5 秒断流稳定后连续 **8 次采样（间隔 6 秒）部分文件长度与 `lastModified` 全部零变化**；60s 后恢复网络，`beforeRetry` 唤醒在原任务 `idA` 上重试，`beforeRetry` 后计数未白白烧尽，服务端收到**非零 `Range: bytes=N-`** 请求；成品 SHA-256 与源逐字节一致 | 离线通过（真实回环真实时钟） | `android/tests/S02OfflineRangeChecks.java`、`check_s02_offline60.py`；输出 `PASS S02OfflineRangeChecks :: S02-1 offline_seconds=60 samples=8 zero_write_confirmed=true ... non_zero_range_resume=true total_wall_s=61` | 与 Download Navi 断网等待策略同向（不在断网时盲目消耗重试预算） | 真机断网 60 秒未单独跑（用隔离回环同语义夹具验证；Wi-Fi 断网可用 USB ADB 飞行模式方案在后续候选冻结窗口补） |
| S02-1b 手停任务在断网及网络恢复后保持暂停 | 同一 60 秒断网测试中，B 任务有部分进度后在断网起点被**用户手动暂停**（`NetHold.markUserPaused`、`queue.pause`、断开其连接） | 断网期间 8 次采样 B 文件大小零变化；**B 在手停后至网络恢复后累计 HTTP 请求增量 = 0**；`NetHold.releasable` 不包含 B；`NetPolicy.shouldAutoRelease` 对 `userPaused=true` 返回 false | 离线通过 | 同 S02-1a 测试输出 `user_paused_B_requests_after_pause=0`；真机用户原有暂停任务 `明日方舟` 经整轮测试与 `force-stop` 后 `.paused=true` 始终不变 | 符合「仅被网络保护暂停的任务才自动恢复」准则 | 无 |
| S02-1c 普通文件连续离线跨 15 分钟按设计转暂停 | 真实 `GeneralDownloadManager.Session.tick(now)` 调用（控制 `NetworkCapabilities.online=false` 与 `task.waitingSince` 字段、`m.setEnabled(false)` 禁测试外 `pump` 干扰） | 离线至 `15 分钟 - 1ms` 仍为 `waiting`；恰好达 `15 分钟` 转 `paused` 并写入超时说明文案（含「超时」）；后续离线 tick 与网络恢复 tick 均**不自动恢复**（需用户显式继续）。另验证网络保护 `netHeld` 时间不计入离线宽限预算（解除 netHeld 时 `waitingSince` 重置为当前 `now`） | 离线通过 | `android/tests/S02GeneralPolicyChecks.java`、`check_s02_general_policy.py`（`PASS 20 S02GeneralPolicyChecks`） | 15 分钟设计值 `WAIT_LIMIT_MS = 15*60_000L` 与代码一致 | 无 |
| S02-2a 锁屏（熄屏）期间持续传输并完成、完成后服务/唤醒锁/常驻状态释放（媒体直链） | RMX2176 真机，Glasmio 确认入队一条 B 站公开封面 HTTPS 图片（带唯一 query 隔离任务 ID，SHA-256(url) 对应回执）后立即 `input keyevent 26` 熄屏；全程不点亮屏幕，每 2s 只读 `dumpsys power`/`dumpsys activity services`/`run-as` prefs 采样；完成后继续熄屏观察 6 秒 | 首次与后续采样 `mWakefulness` 均为 **`Asleep`**；下载在熄屏中完成（`.file` 回执存在：`content://media/external/downloads/263`，公共目录新文件 `392,276` 字节精确）；完成后 +6s **活跃 `ServiceRecord` = 0**；`dumpsys power` 的 `Wake Locks: size=0`（全机持有中的唤醒锁为 0，应用唤醒锁 100% 释放），无重复任务。测后已用 UI 移除记录与文件完全还原手机 | 实机通过（锁屏完成与资源释放） | `.tmp/android-alignment/S02/s02_lockscreen_clean_result.json`（含逐采样 JSON 与汇总）、`S02/device-lockscreen-after-awake.png` | 服务完成后自停、唤醒锁释放符合 Android 前台服务规范 | 本次传输约数秒内完成，未达 30 分钟时长门槛，见 S02-2c |
| S02-2b 唤醒锁租约策略离线验证 | `GeneralManagerChecks` 中对 `TransferWakeLock` 的真实类断言（包含在 `check_general_manager.py` 内） | 已验证：非引用计数、超时租约上限（不无限持锁）、半租约续约、任务结束释放、离线提交不唤醒设备（`update(false, true)` 不 acquire）、长时断网超时后释放 CPU 锁、恢复后短租约重连、服务退出释放锁 | 离线通过 | `android/tests/GeneralManagerChecks.java:94-116`、`check_general_manager.py` 输出 PASS | 符合 Download Navi 锁策略 | 无 |
| S02-2c 两类任务各锁屏持续传输至少 30 分钟（时长门槛）及公共文件前后对照摘要 | 需可控低速且 ≥30 分钟不断流的 HTTPS 下载源 | **未测满 30 分钟**：手机 Wi-Fi 访问 B 站 CDN 速度过快（数秒内完成）；此前测试的 `durl` 直连因未带分集 Referer 返回 HTTP 403（该失败约在 <4.9s 内结束，其间服务也已归零退出——侧面再次证明失败释放；该 403 测试记录已精确删除并恢复 `.name=23`）。当前手机无受信本地 TLS 端点提供可控 30 分钟限速源，故 30 分钟连续传输时长与普通文件锁屏 30 分钟均**不虚报通过**。 | 受阻（锁屏完成/服务/唤醒锁释放子项已实机通过；30 分钟持续传输时长未取证） | 403 测试失败释放记录见本报告过程说明；`s02_lockscreen_clean_result.json` | 未取证 | 复测条件：提供带受信测试 CA 的 HTTPS 限速服务端（速率约 200–500 KB/s、稳定 35 分钟）或允许向用户安装受信测试证书后，对媒体与普通文件各跑 ≥30 分钟锁屏并做开始/中间/结束字节与 SHA-256 采样 |
| S02-3a 仅 Wi-Fi 下切蜂窝：新建、自动重试、手动继续、冷启（真机） | 真机实测 SIM 状态 | `getprop gsm.sim.state` 返回 `ABSENT,ABSENT`，双卡槽均无 SIM 卡，`mDataRegState` 为 `POWER_OFF/OUT_OF_SERVICE`，无法切到真实蜂窝传输 | 受阻（无 SIM 卡） | 设备 `getprop` / `dumpsys telephony.registry` 只读输出 | 未取证 | 有 SIM 卡设备上按卡面四分支各测一次，并确认策略生效后蜂窝媒体请求为 0 |
| S02-3b 流量保护与仅 Wi-Fi 策略逻辑矩阵（离线替代验证） | `NetPolicy`、`NetHold`、`NetGuard` 真类单测 + `GeneralDownloadManager` 策略测试 | `NetPolicy.metered` 覆盖 NOT_METERED、临时不计费、计费热点、VPN over Wi-Fi/蜂窝等 8 种场景；`wifi` 严格模式在计费网络下即使 `sessionAllowed=true` 也阻断；`wifiOnly` 拒绝计费热点；`NetHold` 用户暂停与网络保护暂停互斥，`releasable` 只释放非手停项；`GeneralDownloadManager` 的 `wifi` 任务策略测试（`GeneralManagerChecks`）通过 | 离线通过 | `check_net_and_budget.py`（36 项）、`check_net_guard.py`、`check_general_manager.py`、`S02GeneralPolicyChecks`（20 项） | 与 NetGuard 上游流量保护语义一致（模块注释标明对齐上游） | 实网蜂窝行为仍需有 SIM 真机补证 |

## 四、变更文件与已跑测试

- 生产代码改动（1 处小修）：`android/src/app/link/mobile/TransferService.java` 的 `waitForNetwork` 中离线状态只在首次进入时写一次 `status`（`if(!policyNotified)`），无接口与状态机变化。
- 新增测试：
  - `android/tests/S02OfflineRangeChecks.java` + `check_s02_offline60.py`（真实 60s 断网回环，120s 单测预算内约 61–63s 完成）
  - `android/tests/S02GeneralPolicyChecks.java` + `check_s02_general_policy.py`（15 分钟离线转暂停、netHeld 时钟重置与策略隔离，20 项断言）
- 已串行复跑通过：`check_net_guard.py`、`check_net_and_budget.py`（36 项）、`check_general_download.py`、`check_general_manager.py`。

## 五、已知风险、回退与下一卡首个动作

- 已知风险：`TransferService` 在纯离线 `waitForNetwork` 等待期间保留 `networkSlots` 并发槽（设计注释说明纯策略 hold 会退出释放 writer，而纯无网 `!online` 在原地等 750ms 循环）。多任务同时无网等待时可能暂时占用网络并发槽，回网后正常释放；当前保持既有调度行为不冒进改并发核心，建议在后续网络专项压测中观察多任务离线排队行为。
- 回退方法：还原 `.tmp/android-alignment/backup-baseline/android/src/app/link/mobile/TransferService.java`（或只把 `waitForNetwork` 中 `if(!policyNotified)` 还原为原条件）即可，删除本批两个新测试 `.java`/`.py`；无用户数据副作用。
- 下一卡（S03）首个动作：核对 S03-3 私链加密存储现状（`ResumeLink` 使用 AndroidKeyStore AES-GCM，`TaskIndex.FINISHED` 完成后清除 `.sealed`，`discard/remove` 走 `TaskIndex.remove` 清密文），结合已通过的 `CheckpointIdentity`、`RangeFile` 416/429 修复与 `MediaFailover` 换源身份保护补跨模块接线核查并写 S03 汇总报告。
