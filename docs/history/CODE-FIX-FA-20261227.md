# FA 发布事务与网络切换修复 · 2026-12-27

依据 [R1 审查](CODE-REVIEW-R1-20261227.md)。通过条件为截短行可安全重置、丢弃失败保留清理凭据、重定向使用本次校验的网络。

| 编号 | 处理与证据 |
| --- | --- |
| R1-10 | 已修复。Publication.resetForRetry 在删除前后用 identity，保留日志 UUID、路径、归属、pending 条件和删除后缺行检查。正常发布仍查长度及摘要。PublicationChecks.resetTruncatedPending 模拟截短后核对失败，验证拒删异主及已发布行，重置成功后私有原件不变。离线 PASS。 |
| R1-11 | 已修复。MediaPublication.cancelForDiscard 委托 Publication，空 URI 复用恢复与重置的 marker 查询、删除、复查，沿用 UUID 前缀、目录、归属及 pending 限定。已有 URI 时核对身份，只删 pending 行并复查。服务层收到失败就保留日志和私有文件，供重试。PublicationChecks.discardWithoutUri 模拟插入后中断、删除无效、重试、其他 token 隔离及已发布行保护。离线 PASS。 |
| R1-06 | 已按最小方案修复。保留对同一个 Network 查询 caps，策略放行后默认网络有变就重新取样。每次重定向独立调用 waitForNetwork，同一局部变量用于 DNS 校验与连接。仅静态复核，未覆盖瞬时切走又切回、系统回调延迟或真机切网。 |
| R1-15 | 本轮不改。SharedPreferences.commit 返回 false 仍可能更新内存，且 index 有两次提交。仅凭内存 .file 与 journal URI 相同就清原件，可能在回执未持久化时丢失恢复依据。后续需验证持久提交、冲突回执和外部移走成品的恢复路径，当前仍可能卡在核对。 |
| R1-14 | 按范围不改。离线批量排队仍可能耗尽线程。建议按网络与本地许可分别调度，用有界执行器统一新任务及自动恢复入口。 |

## 复跑与待验

以下命令在 R1-10 和 R1-11 后各执行一次，均退出 0。脚本编译并运行 PublicationChecks，新场景由 main 直接调用，原脚本摘要中的 17 为既有场景计数。

```powershell
E:\link\.venv\Scripts\python.exe -B E:\link\.tmp\android-alignment\run_serial_wait.py --label fa-pub --timeout 120 -- E:\link\.venv\Scripts\python.exe -B android/tests/check_publication.py
```

TransferService.java 交付时行段为 333–341（丢弃失败返回）、679–687（默认网络复查）、762–765（移除共享数组）、804–810（重定向局部网络）、813–818（移除共享写入）。已复查变量作用域、异常签名、括号和分号。离线脚本不编译 MediaPublication 或 TransferService，待主对话执行 assembleDebug、lintDebug 并验证真实 MediaStore 及切网行为。
