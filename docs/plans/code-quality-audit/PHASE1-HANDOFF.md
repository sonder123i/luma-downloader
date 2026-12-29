# 第一阶段交接 · 2026-12-29

**第一阶段离线通过（未打包、未提交、未推送、暂未进入第二阶段）。** 本阶段聚焦 Windows 普通文件下载两个 P0（[W01 与 W02](FINDINGS.md)），已完成第一版修复、独立复核、边界补强及扩展离线回归，保留工作树中全部既有修改与用户数据。

## 改动清单（相对 HEAD `608647f`）

```powershell
git diff -- link_downloader/downloads/bridge.py link_downloader/downloads/manager.py link_downloader/downloads/native_engine.py link_downloader/downloads/persist.py tests/test_download_checkpoint_quality.py tests/test_general_download_bridge.py
```

- **W01（`native_engine.py`、`manager.py`）**：
  - 增加 v3 单流与分段前缀 SHA-256，仅对已落盘字节提交摘要，恢复前与发布前双重核验；旧 v1/v2 无摘要断点通过 Range 请求远端校验，通过后升级为 v3，遇服务器忽略 Range（200）、缺摘要、非法版本或超长分段 `.part` 保留暂存并要求全新重下。
  - 独立复核补强：修正 `_read_range_response` 先验 HTTP 状态码（401/403/404/429/503/416 不再被无 ETag 误判为 `resource_changed`）；区分旧断点校验的远端早断（`connect_failed` 可重试）、超时（`timeout`）、本地读盘失败（`plan_missing`）与限速期暂停/取消；200 替换已验证断点时先验首块未超总长再截断；`_migrate_source` 兼容 v2/v3。
- **W02（`persist.py`、`manager.py`、`bridge.py`）**：
  - `load_task_store` 严格校验 32 MiB 读写同限、非正规文件、重复/缺失任务、异常字段类型（含布尔冒充整数、负数、无效设置值与 `NaN`/`Infinity`），同时兼容旧版精简字段与旧 `checksum_mismatch` 任务。
  - 独立复核补强：覆盖初始化目录不可写、运行中任务字段增长跨越 32 MiB（探测、分段规划、完成落盘）、设置保存、调度 `_tick()`、控制变更（暂停/继续/重试/取消/移除/限速/计划）与 `shutdown()` 保存失败——一律回滚内存状态、保留原 `tasks.json` 字节与成品/暂存、进入 `storage_error` 停用调度且不崩溃启动或退出。
  - `bridge.py` 在初始和运行期触发 `storage_error` 时发射 `statusChanged`，禁用文件下载开关与探测/批量/确认入口，并在 `FilesWorkspace.qml` 顶栏显示原因。

## 已验证范围（均为本机离线 / 合成 HTTP / 离屏模拟）

1. 第一组（44 项通过）：`tests.test_download_checkpoint_quality`（31 项，含新增 9 项 W01/W02 边界测试）、`tests.test_download_file_safety.FileSafetyTests`（12 项）、`ExternalPublicationTests`（1 项）。
2. 第二组（27 项通过）：`tests.test_general_download_core`（15 项）、`tests.test_general_download_bridge`（10 项，含新增运行期越界与真实 `FilesWorkspace.qml` 离屏禁用/提示验证）、`tests.test_download_dispatch_quality.ShutdownRecoveryTests`（2 项）。
3. 直接受影响补充（7 项通过）：`tests.test_general_download_manager`（7 项）。
4. `git diff --check` 通过；已知审计项 T01 的 `DispatchTests` 三项取消重试冲突属于修复前既有问题，未弱化或删除测试。

## 未验证范围与下一阶段入口

- **未验证**：真实站点与公网大文件下载、历史超大真实队列、真实断电/强杀、全量离线回归及便携/安装版实机验收；不得宣称全量通过或直接放行。
- **下一步建议**（待用户确认后进入第二阶段）：按 [ROADMAP.md](ROADMAP.md) 推进短期治理项（W03、W04、W06、W08、A01、T01、T02）。建议难度 ★★★★☆，High 高推理档位。

```powershell
$env:QT_QPA_PLATFORM='offscreen'
$env:PYTHONUTF8='1'
.venv/Scripts/python.exe -B -c "import subprocess,sys;sys.exit(subprocess.run([sys.executable,'-B','-m','unittest','tests.test_download_checkpoint_quality','tests.test_download_file_safety.FileSafetyTests','tests.test_download_file_safety.ExternalPublicationTests'],timeout=110).returncode)"
.venv/Scripts/python.exe -B -c "import subprocess,sys;sys.exit(subprocess.run([sys.executable,'-B','-m','unittest','tests.test_general_download_core','tests.test_general_download_bridge','tests.test_download_dispatch_quality.ShutdownRecoveryTests','tests.test_general_download_manager'],timeout=240).returncode)"
```
