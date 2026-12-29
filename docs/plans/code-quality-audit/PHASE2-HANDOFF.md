# 第二阶段交接（短期治理）· 2026-12-29

**第二阶段离线通过（未打包、未提交、未推送）。** 按 [ROADMAP.md](ROADMAP.md) 完成全部短期治理项：W03、W04、W06、W08、T01、A01、T02，叠加第一阶段 W01、W02 仍在当前工作树（相对 HEAD `608647f`）。

## 改动摘要

- **W03（`downloads/manager.py`、`downloads/bridge.py`）**：`create_tasks` 先准备完整候选记录，任一项校验或落盘失败统一回滚 `_tasks/_task_buckets/_headers/_raw_urls`；`_tick()` 遇瞬态落盘失败或线程池 `submit` 失败时回滚状态并释放 `_active`/连接预算，记录 `schedule_error` 透出到 `bridge.errorText`，故障解除后自动恢复调度并清空提示（`StoreTooLarge` 仍进入严格只读 `storage_error`）。
- **W04（`downloads/bridge.py`、`FilesWorkspace.qml`）**：引入单调 `_probe_seq` 与内部不可变 `_preview_snapshot`，关闭/切源/转批量均递增代次，迟到成功或失败回调不得覆盖新预览、忙碌态或重开弹窗；`confirmPreview` 核对 `probeId` 与就绪态，确认瞬间换源或重复确认均被拒绝。
- **W06（`downloads/bridge.py`、`FilesWorkspace.qml`、`next_ui/smart_bridge.py`）**：对齐 `setPriority(int, str)`、`setTaskSpeedLimit(int, str)`、`previewTxtImport(str, str)`、`confirmPreview(..., int, float, int)`、`bookFlag(str, str, bool)`、`epubUpdatePlanText(str, str)` 槽位签名；显式 ID 类型错误拒绝而非回退批量；`createFromBatch` 返回整数创建数，仅全部选中创建成功才切回任务页，部分失败保留未创建草稿。
- **W08（`downloads/bridge.py`）**：`BatchItemModel` 仅向 Qt 角色暴露脱敏地址（清除凭据、查询参数与片段，覆盖有效/重复/无效/TXT 行），原始执行链接仅存于内部会话字典 `_exec_urls`；单链 `previewInfo` 亦不暴露原始 `url`。
- **T01（`tests/test_download_dispatch_quality.py`）**：保留单写者语义，修复原 3 项红灯测试，分别断言在途退出前拒绝 `retry`、忽略迟到失败/完成结果、退出释放槽位后接受 `retry`、且旧尝试迟到进度不覆盖新尝试。
- **A01（`android/src/app/link/mobile/RangeFile.java`、`android/tests/RangeChecks.java`、`run_jvm.py`、`test_run_jvm.py`）**：取消 416 与 200 响应头阶段的提前清空/截断，延迟至收到首个有效正文字节后才截断并删除旧 `.checkpoint`（`finally` 仅在 `started` 后落盘）；新增 5 组回归（416→403、200 空体、200 首读断线、200 首读前取消、416→200 无混拼替换）并纳入 `run_jvm.py` 固定 20 场景契约。
- **T02（`scripts/gate.py`、`tests/test_gate.py`、`windows-test-inventory.json`、`.github/workflows/android-jvm.yml`、`tests/test_android_jvm_workflow.py`）**：Windows `gate.py --suite fast` 新增 4 个核心下载/桥接/分派/安全模块（下限共 +69 项）并同步清单；Android `android-jvm.yml` 补入 `check_general_download`、`check_bili_selection`、`check_batch_and_mux`、`test_build_policy` 并同步静态门禁校验。

## 验证记录（离线 / 合成 HTTP / 离屏模拟）

1. Windows 快速门禁：`scripts/gate.py --suite fast` — 18 个隔离模块、279 项全部通过（0 失败 0 跳过，43.95s）。
2. 清单与门禁契约：`scripts/windows_test_inventory.py --check` 通过；`test_gate` + `test_windows_gates` + `test_android_jvm_workflow` 共 51 项通过（含模拟故障报红验证）。
3. Android JVM：`test_run_jvm.py`（31 项）、`run_jvm.py --suite range`（20 场景含 A01，9.44s）、`check_general_download.py`（101 项+回环续传）、`check_bili_selection.py`（85 项）、`check_batch_and_mux.py`、`test_build_policy.py`（12 项）全部通过。

## 未验证范围与下一阶段入口

- **未验证**：真实站点与公网下载、Android 真机/前台服务完整链路、历史超大队列、全量回归及便携/安装版实机验收。
- **下一阶段建议（下一候选前）**：按 [ROADMAP.md](ROADMAP.md) 推进 W09、A02–A06（安装前跨队列活跃计数、Android 单文件恢复规格/精确大小核验/回执统一/换号代次/未知长度持续空间保护）。建议难度 ★★★★☆，High 高推理档位。
