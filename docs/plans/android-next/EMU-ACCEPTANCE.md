# 安卓模拟器自动化验收记录（2026-12-24）

本轮由 AI 通过脚本自动完成点击、UI 树断言、持久化断点读取、服务端 Range 日志比对与成品 SHA-256 核对，无需用户手动操作。未触碰产品源码与正式签名。

## 测试环境与包身份

- 模拟器 A：专用隔离 AVD `LumaIso30`（`E:\AndroidSdk` system-images `android-30;default;x86_64`，WHPX 加速），独立 `ANDROID_AVD_HOME` 位于 `.tmp/android-next/EMU/avd`，无个人账号与数据。
- 模拟器 B：新建 MuMu Android 15（API 35）实例用于分项测试（见下方“环境事故”）。`app.link.mobile.fixture` 测试包使用独立 `networkSecurityConfig` 信任 CN/SAN=`10.0.2.2` 的自签证书（有效期 2026-12-24 至 2026-12-27），仅连宿主 `127.0.0.1:18443`。
- 夹具包（非交付包）：`app.link.mobile.fixture`，Debug 变体，63,957,023 B，SHA-256 `06f67892ed4f9ea1a867201e252c76a0da4e857228cb18635c7b46157d02cdc7`，签名证书 SHA-256 `00fa2574537e72ec3b3704c99cf21a8a99c84c86b6b0c1e25fede6c8ee4483ff`（包含 A15 之后的 `LinkViewModel.kt` 源码快照，版本 `0.11.0-a11`/versionCode 11，minSdk 29 / targetSdk 35）。
- 证据分级：普通隔离模拟器（非注入包）+ 本地回环 HTTPS 夹具；不能替代国内 ARM64 真机、正式包或真实站点/账号证据。

## 已实测通过项（普通隔离模拟器 + 回环 HTTPS）

### Android 11（API 30，`LumaIso30`）

| 原编号 / 场景 | 结果 | 关键实测值 |
| --- | --- | --- |
| A11-009 冷分享与确认入队 | 通过 | 冷启动前 PID 不存在，分享后新 PID 3263；确认前任务数 0、无传输请求；确认后任务数 +1，成品 SHA-256 与夹具一致（服务端确认前有预连接/探测请求日志属现状，但未下载任务） |
| A11-011 重复提交防护 | 通过 | 已完成任务重新提交：任务数不变、文件数不变；传输中连续两次提交：仅 1 个任务 |
| A11-010 热分享替换草稿 | 通过 | 第一条未确认分享后再分享第二条：输入框与识别卡片变为第二条，第一条未自动入队，确认后仅新增第二条任务 |
| A11-015 未加密直链下载 | 通过 | 任务完成、URI 为 `content://media/external/downloads/...` 可读取、成品 SHA-256 一致 |
| A11-016 加密直链暂停续传 | 通过 | 暂停时持久化断点 10,158,080 B（9.69 MiB），暂停期间服务端 0 新请求；点继续首请求 `Range: bytes=10158080-`、`If-Range: "link-07-96"`，偏移精确等于断点；成品 SHA-256 一致、`.sealed` 清除 |
| A11-019 用户强停重开 | 通过 | `am force-stop` 后 PID 消失；重开进程但回环服务 0 新请求；未完成卡片显示“恢复下载”与“已缓存断点 3.0 MB / 96.0 MB”（持久化断点 3,145,728 B） |
| A11-020 强停后手动恢复 | 通过 | 点恢复后首个服务端请求 `Range: bytes=3145728-`（精确等于断点 3,145,728 B）、`If-Range` 匹配；成品 SHA-256 一致、`.sealed` 清除 |
| A11-021 未加密强停重开 | 通过 | 强停重开自动请求 0 次、不显示“恢复下载”按钮、记录仍在；重新导入同一链接后从断点 3,145,728 B 续传且成品 SHA-256 一致 |
| A11-017 系统式进程死亡 | 通过（证据限定） | 专用模拟器 `adb root kill -9`（非 `am force-stop`，不置用户强停标志）杀死传输进程，重开不自动请求、断点 7,340,320 B（记录 7,340,032 B）保留且显示“恢复下载”。注：非 LMK 自然回收，不冒充 6 小时时限证据 |
| A11-018 系统式回收后恢复 | 通过（同上环境） | 点击恢复后首请求偏移 7,340,032 B 精确等于持久化断点，`If-Range` 一致，成品 SHA-256 正确 |
| A11-022 断网 2 分钟内恢复 | 通过 | 关闭 Wi-Fi 与移动数据约 30 秒，设备活动网络为 none，状态显示“等待网络恢复 · 最多 2 分钟”；恢复 Wi-Fi 后自动续传，首请求偏移 3,801,088 B，成品 SHA-256 一致 |
| A11-024 仅 Wi-Fi 不走移动网络 | 通过 | 关 Wi-Fi 后活动网络确认为 `MOBILE`，任务状态“等待 Wi-Fi · 最多 2 分钟”，30 秒内回环服务新请求 0 次；恢复 Wi-Fi 后完成且哈希一致 |
| A11-034 同名不覆盖 | 通过 | 预置同名不同内容文件，下载完成后原文件 SHA-256 不变，新成品以 `A08-batch-one (1).mp4` 保存且哈希与夹具一致 |
| EMU-LOCKSCREEN（替代锁屏证据） | 通过（模拟器替代） | 下载写入 >3 MiB 后按 `KEYCODE_SLEEP` 熄屏，`dumpsys power` 确认为 `mWakefulness=Asleep` 持续 45 秒；成品完整落盘且 SHA-256 与 96 MiB 夹具一致。不替代真机 10–15 分钟熄屏验证 |
| A11-026 分支 b（If-Range 不符返回 200 全量新内容） | 通过 | 暂停断点 21,364,736 B、ETag `"etag-v1"`；服务端更换新内容和新 ETag `"etag-v2"`，恢复时带旧 If-Range，服务端回 200 全量新内容，成品 SHA-256 等于新内容 v2 而非拼接 |
| A11-026 分支 a（If-Range 不符返回 412） | 通过 | 服务端回 412 后任务状态为“来源返回异常（HTTP 412），请刷新链接。”，无完成 URI、无损坏成品 |

原始记录与截图（合成数据）保存在 `.tmp/android-next/EMU/`（`emu30-results.json`、`emu-extra-results.json`、`mumu35-results.json`、`shots/`、`shots35/`）。

### Android 15（MuMu 新建隔离实例，API 35 x86_64）分项通过

- A11-003：全新安装成功，`versionCode=11`、`versionName=0.11.0-a11`；两次冷启动均进入主界面（`am start -W` TotalTime 约 710–930 ms），宽屏（逻辑宽度 ≥840dp）自动进入左右双栏工作台。通知权限系统弹窗按预期出现。
- A11-009、A11-010、A11-015、A11-016、A11-019、A11-020、A11-021、A11-034（干净同名样本对比）在该环境分项复跑通过。注：测试包卸载重装后 MuMu 共享 `/sdcard` 中的历史测试文件不会自动清理，0011 在第二次统计时因目录中已有前几轮同名文件而出现多份副本，非单次操作产生重复任务（服务端请求日志确认重复提交期间无新请求）。

## 新发现的真实缺陷（建议阻断发布，交 P0 返工）

### D-PUB-01：MediaStore `_data` 同名冲突导致发布死锁且不可恢复

- 触发条件：`Download/Link` 目标文件路径在 MediaStore `files._data` 中已存在记录（例如外部工具遗留的孤儿记录、电脑端改库后残留、其它场景导致的同名 `_data` 记录）。
- 最小复现：在 API 30 或 API 35 模拟器的 MediaStore 中留下指向 `/storage/emulated/0/Download/Link/A07-synthetic.mp4` 的记录，下载同名文件到收尾发布阶段。
- 实际结果：日志显示 `MediaProvider: Moving .../.pending-...-link-<uuid>.mp4 to .../A07-synthetic.mp4` 后抛 `android.database.sqlite.SQLiteConstraintException: UNIQUE constraint failed: files._data (code 2067 SQLITE_CONSTRAINT_UNIQUE)`。此时文件字节已 100% 下载完成（本地 `primary` 与落盘文件 SHA-256 均与样本一致），但任务状态显示“下载或合并未完成”，`publication.v1` 保留原 `content://.../id` 而该行已消失/回滚；重开应用后任务永久显示“成品待核对，已保留记录…”，卡片所有操作按钮均不可用（`TaskSnapshot.checking` 返回全部 false），无法通过应用恢复或消除。
- 代码位置：`android/src/app/link/mobile/MediaPublication.java:106`（`publish`）、`:77`（`inspect`）、`android/src/app/link/mobile/Publication.java:128`（`finish`）及 `:147`（`recover`）、`android/src/app/link/mobile/TaskSnapshot.java:36`（`checking` 卡片无任何恢复动作）。
- 建议修复方向（需单独设计最小方案，不在本轮擅改持久化协议）：发布前预检目标 `DISPLAY_NAME`/`_data` 冲突或捕获 `SQLiteConstraintException` 时改走系统安全文件名/不覆盖策略；`recover` 对“已 `is_pending=0` 改名完成且字节摘要匹配”的情况按文件归属补写索引，或允许用户显式认领/移除卡死记录（不能静默删文件）。

### 其他环境观察

- 非仅 Wi-Fi 直连 URL 分享在确认前，服务端日志会出现探测连接（例如 A11-009 确认前记录了 3–4 条请求行）；任务未入队、无下载进度，但建议后续核对确认前预连接范围是否符合“确认才发起下载”的预期。

## 环境事故与未验证范围（必须如实知悉）

1. **误删用户两台 MuMu 实例**：本轮在 MuMu 新建了索引 3 的专用测试实例，执行 `mumu-cli delete -v 3` 删除自建实例时发生索引重排误伤，导致用户原有的 **1 号实例（Android 12，`MuMuPlayer-12.0-2`，约 2026-12-24 17:15 创建）和 2 号实例（Android 15，`MuMuPlayer-15.0-1`，约 17:36 创建）被删除**（回收站无残留）。用户原有的 **0 号实例（`MuMuPlayer-15.0-0`，10 月 7 日创建）未受影响**。共享文件夹中个人文件未删除，测试产生的 `A07/A08` 样本已移入 `.tmp/android-next/EMU/test-artifacts-moved-from-mumu` 备份。此后已停止对 MuMu 的全部写/删/安装操作。
2. **隔离环境已收尾**：专用 AVD `LumaIso30` 已通过 `emu kill` 关闭，回环 HTTPS 服务已停止；未修改用户全局环境变量、未操作 0 号 MuMu 或任何真机。
3. **仍未验证**：国内 ARM64 真机（A11-001/005/030 等）、Android 15 自然 6 小时 FGS 超时（028）、>60 分钟双轨长样片合并（036/037）、真机长时锁屏、真实 B 站公开多 P 成品（012 真站点）与真实 123 账号、正式签名 Release 包及 006–008 升级、未授权远端 CI。
