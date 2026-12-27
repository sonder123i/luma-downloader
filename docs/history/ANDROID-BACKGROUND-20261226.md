# Android 后台下载与调度 · 2026-12-26

对照 [Link Downloader 2.9.7 安卓源码](https://github.com/MoyerZhang-Claude/link-downloader/tree/19d30dbc3a587307ce386943c52ef2f2011ba0fd/android/app/src) 继续补齐后台能力。复用现有 `GeneralDownloadManager`、`TransferService`、`TransferQueue` 和发布/校验模块，未引入上游运行环境或第三方代码。本轮改动均未提交、未推送，未动 `dist`、正式签名与密钥。

## 实现范围

| 能力 | 落地内容 |
| --- | --- |
| 通用文件前台服务 | 新增 `GeneralTransferService`（`dataSync`，`START_NOT_STICKY`）。通知显示下载/保存/排队/等网络数量，提供「全部暂停」动作并回到文件页；队列清空、超时、异常或服务销毁时释放服务与唤醒锁。Activity 退出不再停止下载。 |
| CPU 唤醒锁 | 新增 `TransferWakeLock`，仅持有有限时长 `PARTIAL_WAKE_LOCK` 并续期；网络丢失后保留 120 秒重连窗口，首次离线提交不加锁，长时间断网和退出时释放。 |
| 通用队列调度 | 多个 Activity 共用同一管理器；`maxConcurrent` 个网络任务之外允许 1 项保存积压，保存不占网络名额但限制总量；动态增减并发立即生效；排队/等待任务可设优先级但不抢占运行中任务。 |
| 断网与生命周期 | 通用文件断网进入「等待网络」，15 分钟内网络恢复自动重排；手动暂停不被恢复；服务会话带 token，过期回调不能清除新会话或暂停新任务。保存阶段拒绝取消/移除，保存完成后再释放名额。 |
| 视频队列 | `TransferService` 使用 2 个网络工作线程，合并与发布通过 `local` 信号量逐项执行；等待网络期间暂停 CPU 锁；`onTimeout` 和前台启动被拒时记录可恢复提示。 |
| 重复回调保护 | `TransferQueue.dropUnstarted` 只清理没有 writer 的条目，`finish` 要求持有 writer；拒绝重复或迟到回调误删同一 token 的新写入者。 |
| 界面与文档 | 通用文件页为排队/等待任务显示「优先下载/取消优先」，设置行支持横向滚动并新增 32K/128K 限速档；`android/README.md` 增加后台与锁屏下载说明。 |

## 离线与构建验证

均按开发规则串行执行，设置外层硬超时：

- `android/tests/check_general_manager.py`：PASS（快速暂停继续、发布互斥、保存失败本地重试、索引、重启、损坏记录、网络策略、多拥有者、通知暂停、动态并发与优先级）。
- `android/tests/check_general_download.py`：OK（49 项契约与 HTTP 回环，含断流恢复、暂停写盘失败、错误摘要、重定向复用 ETag 等）。
- `android/tests/check_media_selection.py`：PASS 46 项。
- `android/tests/run_jvm.py --suite a09`：PASS（6 组，246 项断言，含队列 113 项）。
- `android/tests/test_run_jvm.py`：31 项通过。
- `assembleDebug lintDebug`：BUILD SUCCESSFUL，Lint 1 条提示、13 条既有基线过滤。
- 最终 Debug APK SHA-256：`39b89eeb3eb085dcc205f1714d2b7293020017ee8004c1ad9aa0e1fdf8e31c79`。

## realme X7 5G 真机复测

Android 12（API 31），保留数据覆盖安装，手机 `base.apk` 与本机 APK SHA-256 一致。

- 通用文件：并发设为 1、限速 512 KiB/s 时提交两项，按顺序完成。随后以 128 KiB/s 提交两项：首项运行、次项排队；点击次项「优先下载」后 `priority=2` 且不抢占运行中任务。
- 通知栏暂停：下拉通知显示「下载 1 · 保存 0 · 排队 1 · 等网络 0」，点击「全部暂停」后两项均为 `paused`，部分文件保留，`GeneralTransferService` 停止、`Luma:files` 释放、通知移除。
- 恢复与优先级：重新打开应用勾选两项并「批量继续」，`priority=2` 的任务先运行，另一项保持 `queued`；运行中将限速调到 512 KiB/s 后熄屏。
- 熄屏完成：两项分别在 10:17:58、10:18:39 完成；`/sdcard/Download/LumaFiles` 下 8 份样本 SHA-256 均为 `f6d419a6d8743ab26700801b4908d26d97e8b986e14f95de31b32de2b0e79554`；服务停止，`Luma:files` 于 10:18:36 释放。
- 重启恢复：`am force-stop` 后重新打开，9 项通用文件任务和 3 项视频任务记录仍在；Wi-Fi、移动数据开启；下载设置还原为并发 3、限速不限、仅 Wi-Fi 关闭。
- 视频任务：公开 `BV1GJ411x7h7` 360P P1 在熄屏状态下下载，`TransferService` 前台运行并持有 `Luma:media`；成品 `14,728,739` 字节，`ffprobe` 为 h264 640x360 + aac、时长 212.31 秒，`ffmpeg` 全片解码通过；服务和唤醒锁均退出。

## 尚未实测

- 真机断网后在后台自动重连：切换 Wi-Fi 会同时断开无线 ADB，本轮未再次切断手机网络；离线调度、120 秒重连窗口与网络回调逻辑仅由 JVM 替身/回环验证，未取得真机断网恢复证据。
- Android 15/16 前台服务 6 小时时限、`onTimeout` 真机触发、数小时待机、保存写盘期间系统杀进程、计费热点和两项视频并发 + 保存积压的真机表现。
- 真实外站桌面联动、在线漫画源、正式签名与升级流程沿用[核心复核记录](ANDROID-CORE-20261226.md)与[真机巡检记录](REALME-20261226.md)，本轮未重测。
