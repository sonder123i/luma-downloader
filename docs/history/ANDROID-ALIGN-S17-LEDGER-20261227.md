# S17 回执台账 · 2026-12-27 工作区源码 · 未构建 APK


> **主对话复跑定稿确认（2026-12-27 08:54）**：该 GPT-6.3 Astra（medium）worker 只新增白名单 4 个文件。主对话经 `run_serial.py` 串行锁运行 `python -B android/tests/check_library_receipt.py` 一次通过：`PASS 231 LibraryReceiptChecks`、`PASS check_library_receipt`。下方草稿表内凡「开发中/待复跑」离线状态均已由本次复跑取代为**离线通过**；订阅联调、真机权限撤销/每日预算与实际自动入队接线未做的边界保持原声明。


基线为 [S17 验收清单](../plans/android-alignment/S17.md) 和当前工作区的 [SubscriptionTriggerRules](../../android/src/app/link/mobile/SubscriptionTriggerRules.java)。订阅规则负责两阶段预览与提交、去重、冷却及失败退避。[LibraryReceiptLedger](../../android/src/app/link/mobile/LibraryReceiptLedger.java) 负责隔离台账、勾选、模拟成品集合与自动化开关。两者尚未联调，台账没有生产队列或文件删除接口。

本次只编写代码和用例，未编译、未运行，暂无运行日志或包摘要。待主对话用项目虚拟环境在串行锁下运行 [android/tests/check_library_receipt.py](../../android/tests/check_library_receipt.py)，核对断言数和脚本结束标记。下表方法名均指向 [android/tests/LibraryReceiptChecks.java](../../android/tests/LibraryReceiptChecks.java) 的用例源码。

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S17-1a 隔离导入 | 两桶同键，六态导入后重复更新、删桶 | 预期只更新本桶，计数不膨胀，待测 | 开发中 | validation、roundTrip | 未取证 | 主对话串行复跑 |
| S17-1b 重启 | 特殊字符、失效标记和勾选随快照恢复 | 预期计数、字段和选择一致，待测 | 开发中 | roundTrip | 未取证 | 主对话串行复跑 |
| S17-1c 损坏快照 | 改数字、删行、重算校验后写入非法字段 | 预期整份拒绝，待测 | 开发中 | corruption | 未取证 | 主对话串行复跑 |
| S17-1d 筛选 | 组合名称、键和状态，再清筛选 | 预期隐藏数正确且勾选保留，待测 | 开发中 | roundTrip | 未取证 | 主对话串行复跑 |
| S17-1e SAF 重定位 | 模拟失效，按文件名与字节数匹配零、一、多项 | 预期仅唯一匹配更新定位，待测 | 开发中 | relocationAndRemoval | 未取证 | 串行复跑后另测真实 SAF |
| S17-1f 移除记录 | 移除独占和共享记录再恢复 | 预期模拟成品集合完全相等，待测 | 开发中 | relocationAndRemoval | 未取证 | 串行复跑后另核真机成品 |
| S17-2 订阅协同 | 建基线后新增两项，手动与订阅同时命中再重启 | 预期每项最多一单，未联测 | 开发中 | 暂无联测证据 | 未取证 | 接入订阅与实际队列后复测 |
| S17-3a 自动化护栏 | 默认、开启、关闭、急停、重启、复位再开启 | 预期关闭时预览为空，急停需复位再开启，待测 | 开发中 | automation | 未取证 | 串行复跑，真机另核关闭后零自动入队 |
| S17-3b 隐私 | 检查台账与候选摘要 | 预期无源标记、键及名称，待测 | 开发中 | automation | 未取证 | 串行复跑，另核生产日志 |
| S17-3c 真机策略 | 核对方案参数、每日预算、仅 Wi-Fi、权限撤销与急停 | 预期实际执行遵循策略，未测 | 开发中 | 暂无实机证据 | 未取证 | 生产接线后真机逐项复测 |

快照采用 v1 文本、Base64 字段与整份 CRC32，按插入顺序写出。校验用于发现意外损坏。快照含私密数据，不可记录到日志。成品标记独立保留，重定位不会推断旧位置已删除。自动化预览只返回允许预览的候选集合，不执行入队。
