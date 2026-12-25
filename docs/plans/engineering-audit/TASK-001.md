# TASK-001　Android 成品对账

[第二批复核](batch-2/JOINT-REVIEW.md)后的两项修订均通过。已对照 [005 交接](batch-2/handoff-FIX-R005.md) 与 [012 交接](batch-2/handoff-FIX-R012.md) 校验三文件前后哈希，原 37 个门禁测试名保留，现 41 项通过。真实 CI/Release 内存变体含正常对照共 18 次（LF、CRLF），env.run、两类 here-string、块注释、未闭合块、裸变量均按预期处理。手册自检 8/8，40 行 CSV 仅 036 的前提与阻塞说明变更，框架组件路径为 DEX + app_process。未见写集冲突或新增越界改动，未验证远端或设备。

## 状态与动作

每任务一个私有日志，写临时文件、同步后原子替换。任务索引先同步保存，日志只存版本、任务 ID、随机发布标识、成品名、目标 URI、字节数和摘要。目录固定 Download/Link。禁止写源链接、请求和授权信息。

| 重启时证据 | 允许动作 |
|---|---|
| 无日志且无成品索引 | 旧任务保留原恢复方式 |
| 已登记意图，尚无 URI | 查询本次随机标识。无匹配才解除阻塞。命中只等待 pending 过期或人工核查，绝不凭名称认领或删除 |
| 已绑定 URI，写入未确认 | 仅对本包、指定目录、标识匹配且仍 pending 的确切 URI 清理未完成写入。不可访问则保留 |
| 已存长度与摘要 | 重启验证目标内容。仍 pending 才发布，已可见则直接补索引。证据不足或更新结果不明则保留日志 |
| 完成索引写失败 | 即使进程内看得到 .file，也以日志为准，保留暂存，重试强制实际写入 |
| 索引写成功 | 清理密文和私有暂存，最后删日志。中断重做不创建成品 |
| 旧成品索引或读取失权 | 保留 URI，禁止隐式重下。手动忘记仅移除任务记录 |

故障注入针对进程中断。设备 MediaStore 的权限、重命名与断电持久性需另验。

## 实现与复验

- [Publication.java](../../../android/src/app/link/mobile/Publication.java) 管理 transfers/任务ID/publication.v1。独立于 SharedPreferences，长度为负表示写入未确认，URI 为空表示尚未绑定。写入时流式计算 SHA-256，恢复时按实际内容校验。日志损坏保留现场。
- [MediaPublication.java](../../../android/src/app/link/mobile/MediaPublication.java) 限定 Downloads URI、归属包、目录、pending 标识与文件描述符大小。索引 .receipt 在每次提交时更换，防止失败后同进程重试变成无改动。第一次提交完成记录，第二次清理密文，两次均检查返回值。移除任务同步移除该字段。
- [TransferService.java](../../../android/src/app/link/mobile/TransferService.java) 按 ID 排斥并发对账、提交与移除，沿用队列写入权。[LinkViewModel.kt](../../../android/compose/app/link/mobile/LinkViewModel.kt) 在启动刷新、单项及批量恢复、重复提交时检查。已有索引但无法打开时保留记录，用户确认忘记记录后才可重下。待核对卡片不提供恢复、移除或打开操作。轮询遇到核对失败会等待 60 秒再试，避免每次刷新都重读大文件。
- 旧版没有日志且索引也丢失的成品无法可靠关联，不扫描同名文件追认。无 URI 且命中随机标识时可能需等待系统清理未发布条目。已记录摘要但目标消失时保持待核对，暂不提供强制解除操作。降级到旧版前需先处理未完成日志，旧版无法识别它们。

### 离线复跑

在仓库根使用项目虚拟环境、JDK 21 和本地 Android SDK 37。Gradle 9.4.1 使用本地缓存。沙箱无法加载 Gradle 原生库，经授权在沙箱外执行离线编译。未安装或发布。

    .\.venv\Scripts\python.exe -B -m unittest tests.test_gate
    .\.venv\Scripts\python.exe -B android/tests/check_publication.py
    .\.venv\Scripts\python.exe -B android/tests/check_parser.py
    .\.venv\Scripts\python.exe -B android/tests/check_a09.py
    gradle -p android --offline --no-daemon compileDebugJavaWithJavac

[故障测试](../../../android/tests/PublicationChecks.java) 使用真实临时日志和模拟存储。17 场景各重读日志两次，另查损坏日志、卡片动作和索引键移除。覆盖插入前后、绑定日志写失败、写入中断、空流、发布前后、权限和归属异常、同长度错内容、目标缺失、提交失败后重启与进程内重试、清理前后。解析 10 行夹具和 6 路由通过，A09 六组 237 项通过。Debug Kotlin 和 Java 编译通过，有弃用 API 警告。

### 仍需设备证据

按 [A11 矩阵](batch-1/a11-cases.csv) 的 031～033 在单独测试构建执行。记录发布前后强停、提交失败与二次启动的可见条目数、真实 URI、字节摘要、任务状态、暂存及密文保留情况。另核对 Android 10 与新系统的 pending 可见性、同名重命名、条件更新和删除、权限与空描述符、暂停恢复。当前未制作注入 APK，未操作设备。模拟存储无法验证系统供应商行为或真实崩溃持久性。
