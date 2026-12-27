# 通用下载修复记录 · 2026-12-27

依据 [R2 静态审查](CODE-REVIEW-R2-20261227.md)，本组修改 GeneralDownloadManager、GeneralFileTransfer、GeneralFilePlan、GeneralDownloadChecks、GeneralTransferLiveChecks 五个 Java 文件。

| 编号 | 处理与边界 | 离线验证 |
|---|---|---|
| R2-09 | 已修复。取消时无占用立即删除 primary 和断点，已占用由 release 在重新排队前统一清理，复位进度。取消后恢复或补链时再次检查，防止进程中断或清理失败后复用旧偏移。保留发布账本、已发布索引与已校验待导出文件。暂停和移除规则不变。 | 下载回环覆盖暂停后清理、空任务清理、受保护文件与重下无 Range。S01 覆盖真实调度器排队取消，管理器套件覆盖发布保护。 |
| R2-10 | 已修复。新增可中断哈希重载，每 64 KiB 检查中断和任务状态，原签名不受影响。仅在已读到 EOF 且校验中断时在断点尾部增加待验标志，保存下载流摘要。旧断点继续按原规则读取。恢复时重新计算摘要并核对预期值，失败使待验标志失效。暂停保留文件，取消由 R2-09 收尾。已进入保存状态的发布恢复仍受保护。 | 回环在 12 MiB 文件校验第三次检查触发暂停或取消，核对文件完整性、断点、零联网续验和错误摘要。另测线程中断与旧签名兼容。 |
| R2-11 | 已修复。实际任务记录由 GeneralDownloadManager 读写 task.properties，GeneralStore 只负责发布，无需改动。持久化 filenameFromUrl，缺失默认 false，补链显式命名优先。 | Properties 序列化往返覆盖同名自动与显式来源、缺字段旧记录。 |
| R2-12 | 已修复通用下载部分。按完整码点限制 UTF-8 总长 180 字节，沿用短扩展名识别规则，预留扩展名及碰撞后缀空间。 | 覆盖 90 个汉字、emoji 跨界、扩展名和第 31 次碰撞后缀。漫画模块不在本组范围。 |

## 最终串行复跑

在仓库根目录依次执行，每条完成后再运行下一条。

```powershell
E:\link\.venv\Scripts\python.exe -B E:\link\.tmp\android-alignment\run_serial_wait.py --label fb4821_general_manager --timeout 120 -- E:\link\.venv\Scripts\python.exe -B android/tests/check_general_manager.py
E:\link\.venv\Scripts\python.exe -B E:\link\.tmp\android-alignment\run_serial_wait.py --label fb4821_general_download --timeout 120 -- E:\link\.venv\Scripts\python.exe -B android/tests/check_general_download.py
E:\link\.venv\Scripts\python.exe -B E:\link\.tmp\android-alignment\run_serial_wait.py --label fb4821_s01_general --timeout 120 -- E:\link\.venv\Scripts\python.exe -B android/tests/check_s01_general.py
```

- general_manager 通过，rc=0，3.3 秒。输出为 `PASS manager: rapid resume, publication, local retry, index, restart, corrupt row, network policy, ownership`。
- general_download 通过，rc=0，19.3 秒。输出含 `GeneralDownloadChecks PASS checks=70`、`GeneralRangeLiveChecks PASS cancel+full`、`GeneralRangeLiveChecks resume PASS size=12582912`、`GeneralTransferLiveChecks PASS pause_resume_size=3997696 conns=1 checkpoint_fail_blocked + 416 + pause-meta`、`check_general_download: OK`。
- s01_general 通过，rc=0，3.6 秒。输出为 `PASS 51 S01GeneralChecks (10 rounds queued-B cancel 0 B streams + double-resume A all completed)`。

管理器与 S01 的测试类不在可写范围。新增暂停后清理、发布保护和命名往返断言直接测试生产辅助方法，未新增管理器端到端组合用例。未运行 Gradle、Lint、真机测试或工作区审计，留主对话统一验证。
