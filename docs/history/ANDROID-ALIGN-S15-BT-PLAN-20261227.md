# Android 对齐 S15 · BT 离线模型 · 2026-12-27


> **主对话复跑定稿确认（2026-12-27 08:50）**：本批 GPT-6.3 Astra（medium）worker 严格只新增各自白名单 4 个新文件（非 git 文件审计确认零越界、HEAD 保持 45347e6 不变）。主对话通过 `run_serial.py` 串行锁执行 `python -B android/tests/check_bt_task_plan.py` 实测全部一次通过：`PASS 168 BtTaskPlanChecks`。下方草稿表内凡「开发中/待主对话串行复跑」状态均已由本次复跑取代为**离线通过**；真机、原生引擎/运行时与生产 UI 接线未做的边界保持原报告如实声明，scan_leaks 复扫为 0 issues。


源码基线为 E:\link 分派时的工作树，保留既有未提交状态。仅新增本报告、模型和两份测试文件。未运行构建，无新 APK，未改生产入口、签名及 dist。

## 模型约定

- 磁链只取第一个有效 v1 BTIH。显示名按 Unicode 码点清洗。tracker 按 URI 去重，非法、重复、超限均计入忽略数。保守拒绝 IPv6 字面量和缩写 IPv4。地址可能含私有参数，仅供内存使用，禁止记录地址列表。离线校验不解析 DNS，连接时还须校验实际目标地址。
- 文件索引从 0 开始。目标目录使用相对或以单个 / 开头的目录路径。拒绝反斜杠，任一危险路径（包括未选项）使整个计划失败。允许空选草稿，无法启动下载。所选目标忽略大小写去重，扩展名前追加序号，目录被已有文件占用时拒绝。未选项无目标，保留逻辑偏移。
- 校验整块 SHA-1。剩余空间按未验分片与所选区间的交集计算，不含引擎缓存和跨文件边界额外开销。台账含版本、BTIH、块数、低位优先位图和 CRC32，损坏时清空复用集。CRC 仅查意外损坏，底层文件变化后必须重新验块。
- Session 单线程使用。元数据默认按启动后 120 秒计时，等待网络和暂停期间也计时。下载期间允许上传并统计字节，完成即停。close 返回不可变历史，不含 tracker。模型不负责真实持久化、网络或文件读写。

## 验收交接

代码与断言已写，待主对话串行复跑。以下均为预期行为，尚无运行结果。

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S15-1 导入、选择与校验 | 等价 hex 和 base32，三项选两项，重名和已知 SHA-1 样本 | 预期身份一致、仅选中项有目标、坏块失败。实际未跑 | 开发中 | android/tests/BtTaskPlanChecks.java 中 magnets、paths、pieces | 未取证 | 未做真实种子解码、同源导入、真机发布与最终摘要，接引擎后用自有样本核对 |
| S15-2 路径、超时、复用和空间 | 危险段、迟到元数据、损坏及越界位图、共享分片、差一字节空间 | 预期拒绝危险输入、超时可取消、只扣已验交集，空间失败保留台账。实际未跑 | 开发中 | android/src/app/link/mobile/BtTaskPlan.java 与 android/tests/BtTaskPlanChecks.java | 未取证 | 未做真实中断、断点落盘和满盘保护，需真机对比已有文件摘要 |
| S15-3 传输策略和历史 | 模拟网络变化、手停、取消、完成及关闭 | 预期手停优先，非 Wi-Fi 受限时零传输，完成停传，历史稳定。实际未跑 | 开发中 | android/tests/BtTaskPlanChecks.java 中 sessions | 未取证 | 未做真机锁屏、连接及上传观测、前台服务释放、历史界面，需受控节点复测 |

原生引擎未选型、未集成。许可证、ABI、包体、内存、耗电及上传合规仍待评估。Windows BT、Link 和 LibreTorrent 同条件对测均未做。

## 复测与回退

主对话先检查 FreeVirtualMemory 和残留进程，在仓库根目录使用项目虚拟环境及现有 run_serial.py 串行锁，锁内命令为 `python android/tests/check_bt_task_plan.py`。外层硬超时 120 秒，脚本依次编译及运行，分别限时 60 秒、20 秒，堆上限各 256 MiB。核对退出码和 `PASS <passed> BtTaskPlanChecks`。

回退仅删除以下四个新增文件。

- android/src/app/link/mobile/BtTaskPlan.java
- android/tests/BtTaskPlanChecks.java
- android/tests/check_bt_task_plan.py
- docs/history/ANDROID-ALIGN-S15-BT-PLAN-20261227.md
