# 005E 交接　桌面测试夹具消除共享目录和导入副作用

- 编号：005E（桌面测试夹具隔离；只改测试夹具生命周期，未改生产代码）。
- 基线：`git rev-parse HEAD` = `7349831460df991b769a8d0bcbab0643299b51ed`（主线 `7349831`），开工及结束时 `git diff --cached` 均为空；工作树原有大量他人未提交改动，未触碰。
- 实际写集（严格 4 项，均在白名单内）：
  1. `tests/test_parity127_desktop.py`（修改；原 CRLF 保留，无 BOM）
  2. `tests/test_core_update_prefs.py`（修改；原 LF 保留，仅改 2 个桌面桥接测试）
  3. `tests/test_desktop_harness_isolation.py`（NEW；LF、UTF-8）
  4. `docs/plans/engineering-audit/batch-4/handoff-005E.md`（NEW，本文件）
- 临时证据目录：`.tmp/batch-4/005E/snapshot-initial/`（两份原文件字节级快照，仅本次创建）；运行期目录为 `.tmp/batch-4/005E/{contexts,runs}` 下带归属标记的独占子目录，测试退出已自动清理，未触碰 `.tmp/parity127/B1`（其目录 mtime 仍为 2026-12-21）。

## 原始字节 SHA-256（大写）

| 文件 | 改前 | 改后 |
| --- | --- | --- |
| tests/test_parity127_desktop.py | C7A46A69ABFF6B8054F741AB6D2F82C82FE32121D1F01AB4C7C92AF8A01FEB4E | BA68DC426C1510E2ADD2933B51AA7B5AE5ABCE47D3EB95CE990F9EFEAA33CEC8 |
| tests/test_core_update_prefs.py | 1152C857E808A9F5FE846D1E54CB676DD27992AD3C61B4CBACA1E23AFF263921 | 1F57874B935F047FE47D76701E6F90340DDBE8982AFFCF44E63385348C8E0E98 |
| tests/test_desktop_harness_isolation.py | NEW（开工时不存在） | 81307C3688725D5266340CBD50C66F51509681E40FC38B83B31F600F49EDEA87 |
| handoff-005E.md | NEW | 本交接免 |

## 只读关键输入（前后哈希一致，未修改）

- `scripts/probe_core_suites.py`：`93C5B76AAD36E6978BA1675F852C178D53EE6DE8995B37FEF9230A8DB7F9E7F3`
- `link_downloader/core_update.py`：`10C9A34D5006A2B4B8E3BEB70864CD39AF2C615F7B3B775A6900B1D747AF19C1`
- `link_downloader/next_ui/desktop_parity.py`：`41B043807F7831C2C87C2EA4175DF7A0DCDEED82BA6A1E36DE4224E8673FB049`
- `link_downloader/next_ui/app.py`：`77F0E8446ED4DDA034919B4125B3AB0F0F7841CAD9A4B62B5507CE4F461CFF8D`
- `link_downloader/settings.py`：`3D87C7CA50C36608F54DA00E81E152E20387C79A9F4B4EE5DE47A193B4F4EAD8`
- `link_downloader/video_queue.py`：`53400F9F36154F3376F30E0B0571568643B59676E4659AD664D77A5A3D474536`

## 主要符号与行号

- `tests/test_parity127_desktop.py`：路径常量与 `_QSP_REDIRECTS` L27–65（`GROUP_WORK`/`_WORK_ROOT` 指向 `HARNESS_TMP_BASE=.tmp/batch-4/005E`，不指向旧共享目录）；`_remove_owned_dir` L88–103（核对父目录、非符号链接与 token 归属标记才 rmtree）；`_validate_run_name` L130–137；`DesktopIsolation` L140–263（`__enter__` L154、`_restore_state` L234、`__exit__` L250，保存/恢复全量环境、`tempfile.tempdir`、`QStandardPaths.writableLocation` 与 testMode）；`desktop_isolation` L266；`app` L270（仍惰性单例，导入不构造）；`SlowJob._tick` 改用 `_sample_path()`（L307 起）；`make_run` L440–457；`DesktopHarness` L469–562（`__init__` L472、`close` L542，无外层上下文时自建并回收隔离上下文，`popup_available=False`）；`DesktopTestCase` L565–575（`setUp` L566 建立上下文并注册 cleanup）。
- `tests/test_core_update_prefs.py`：`test_desktop_bridge_honors_core_prefs` L115、`test_desktop_bridge_background_check_finishes` L156，改用 `with desktop_isolation():` 包裹原逻辑。
- `tests/test_desktop_harness_isolation.py`：`TestImportIsolation` L65（2 项）、`TestRunDirectorySafety` L151（3 项）、`TestLifecycleRestore` L283（2 项）、`TestHarnessFallbackIsolation` L344（1 项），共 8 项。

## 修前证据（受控方式，未直接运行旧危险目录清理）

1. 真实子进程导入旧模块（`QT_QPA_PLATFORM=offscreen`，未调用 `make_run`）：进程退出后观察到改写 12 个环境变量（`APPDATA/HOME/LOCALAPPDATA/NO_PROXY/QML_DISABLE_DISK_CACHE/QT_DISABLE_SHADER_CACHE/QT_QUICK_CONTROLS_STYLE/TEMP/TMP/USERPROFILE/XDG_CACHE_HOME/XDG_CONFIG_HOME`），`sys.path` 被插入，`QStandardPaths.isTestModeEnabled()` 被改为 True；本次导入未新建 QApplication。子进程退出即销毁，未污染会话。
2. AST 与内存受控红测：静态提取原顶层副作用调用含 `GROUP_WORK.mkdir`、6 个子目录创建循环、`os.environ.update`、`QStandardPaths.setTestModeEnabled(True)` 及固定 `SAMPLE.write_bytes`；仅在 `.tmp/batch-4/005E/red-*` 自建沙箱中执行旧 `make_run` 函数体（`GROUP_WORK` 指向沙箱），两次同名调用返回同一路径且第二次删除了第一次写入的哨兵文件，证明互删。沙箱已自清。
3. 静态确认探针阻塞点：`scripts/probe_core_suites.py:159–167` 将 `core_update_prefs` 标为 `static_safe=False`，原因正是上述导入期环境/目录副作用与固定路径 `rmtree`。

## 逐项修后预期与实测

1. 预期（导入零副作用，保留辅助名）：子进程实测前后环境、`sys.path`、testMode、既有 QApplication 不变，`.tmp/batch-4/005E` 与旧 `B1` 目录均零新增；`GROUP_WORK/_WORK_ROOT/SAMPLE/make_run/DesktopHarness/app/FakeHotkey` 均可导入。实测通过（真实子进程测试）。
2. 预期（独占生命周期与防逃逸）：两个互不通信子进程以同名 `shared_name` 同时存活，run 路径不同、各自哨兵正确；先退出的进程只清理自己带 token 标记的目录，另一进程及其哨兵不受影响，第二进程随后退出码 0。同进程连续同名也产生不同目录。`..`、绝对路径、斜杠/反斜杠、盘符、`C:foo`、空串、尾点空格等 18 个反例均抛 `ValueError`，未删除任何既有路径。实测通过（真实多进程测试）。
3. 预期（Qt/SettingsStore/Harness 前隔离并异常恢复）：`DesktopIsolation` 全量快照恢复环境（含原先不存在的变量）、`tempfile.tempdir`、`QStandardPaths.writableLocation` 身份与 testMode；注入 `RuntimeError` 后断言全部恢复、独占上下文目录被清理；无外层上下文直接构造 `DesktopHarness` 时离屏、`FakeHotkey`、`FakeTray` 生效并在 `close()` 后恢复环境。实测通过（真实 Qt 离屏测试，托盘/热键/代理/网络为假件或 `127.0.0.1:9` 死代理）。
4. 预期（从 `core_update_prefs` 单独导入与执行）：独立子进程仅导入 `tests.test_core_update_prefs` 并运行其全部 6 项，导入前后及运行后环境、testMode 均无变化，6/6 通过。原模块 34+6 个测试方法名与 AST 断言（303+52 个）逐项核对全部保留。实测通过（真实子进程测试）。
5. 预期（按序执行并保留桌面大套静态对照）：见下节命令结果。桌面大套中 4 处 QML `QTest.mouseClick`（现 L666、676、1261、1272）及真实交互用例仅做静态对照，未在本单执行。

## 可复跑命令与实测结果

统一前置：`QT_QPA_PLATFORM='offscreen'`、`PYTHONUTF8='1'`、`PYTHONDONTWRITEBYTECODE='1'`，解释器 `.\.venv\Scripts\python.exe -B`。

- `.\.venv\Scripts\python.exe -B -m unittest tests.test_desktop_harness_isolation -v`
  - 首次运行：exit 1，运行 8、失败 1、错误 0、跳过 0、意外成功 0，wall 4.73s（单测 4.555s）。原因：异常恢复测试在上下文内新增未列入固定键清单的变量未被清除；据此将上下文改为全量环境快照恢复（未改测试断言来掩盖产品/夹具缺陷，恢复能力反而增强）。
  - 修后复跑：exit 0，运行 8、失败 0、错误 0、跳过 0、意外成功 0，wall 4.53s（单测 4.362s）。
- `.\.venv\Scripts\python.exe -B -m unittest tests.test_core_update_prefs.TestCoreUpdateRemote.test_desktop_bridge_honors_core_prefs tests.test_core_update_prefs.TestCoreUpdateRemote.test_desktop_bridge_background_check_finishes -v`
  - exit 0，运行 2、失败 0、错误 0、跳过 0、意外成功 0，wall 2.15s（单测 1.956s）。
- `.\.venv\Scripts\python.exe -B -m unittest tests.test_core_update_prefs -v`
  - exit 0，运行 6、失败 0、错误 0、跳过 0、意外成功 0，wall 2.27s（单测 2.044s）。
- 只读检查（真实退出码）：`.\.venv\Scripts\python.exe -B scripts\scan_leaks.py` exit 0（`scan_leaks: 0 issues`）；`.\scripts\workspace_audit.ps1` exit 0（136 documents checked, 0 issues）；`git diff --check` exit 0（仅他人文件 LF/CRLF warning）；`git status --short --untracked-files=all` exit 0，`git ls-files -u` 为空、`git diff --cached` 为空。3 个 Python 文件另独立核对 UTF-8 解码、AST 语法、行尾空白、冲突标记与用户目录字符串，均为 0 问题；`handoff-005E.md` 修改后 72 行，无行尾空白与冲突标记。并行工作树中的其他改动（如 `docs/NEXT.md` 原有 M 状态）仅记录未代修。

## 未验、阻塞与剩余风险

- 未运行：`tests.test_parity127_desktop` 全模块 34 项（任务单明确不跑整个桌面套件；其中 QML 鼠标点击、窗口显示/隐藏、重启恢复、单实例信号桥接仅静态核对其仍使用 `make_run`/`DesktopHarness`/`DesktopTestCase`，均已被新生命周期覆盖）；`test_tray_coalesce`、`test_parity127_input` 等其他共享/旧目录套件；全量 CI/release、`probe_core_suites.py --run`；真实热键、真实系统托盘、真实网络/引擎、真实安装器。
- 未改探针脚本（属主控写集）：`scripts/probe_core_suites.py` 的 `core_update_prefs` 仍为 `static_safe=False`，故探针 `--run` 目前仍会跳过它并返回 BLOCKED_STATIC。
- 剩余风险：嵌套 `DesktopIsolation` 时外层环境快照在内层退出后恢复、由外层最终还原，行为正确但不建议跨用例长驻；`app()` 创建的进程级 QApplication 按 Qt 惯例复用至进程结束（与既有其他桌面套件一致），上下文退出不会销毁他人共享的 QApplication；`SAMPLE` 变量在首次生成样本前为未创建路径，外部若直接读取 `SAMPLE.read_bytes()` 而不经 `SlowJob` 需先触发样本生成（仓库内搜索仅 `SlowJob` 内部使用样本文件）。

## 主控接线建议与回退说明

- 主控接线：复核本单证据后，由主控将 `scripts/probe_core_suites.py` 中 `core_update_prefs` 候选改为 `static_safe=True` 并更新 `static_note`（说明已改为导入零副作用、进程/上下文独占目录与归属标记清理），再按主控节奏复跑探针；候选仍不接入 CI。若主控复跑桌面大套，请单进程模块入口运行，不要与其他固定目录 parity127 套件并行混跑。
- 回退本人差异（仅说明，未执行）：用 `.tmp/batch-4/005E/snapshot-initial/` 中两份快照字节级覆盖回 `tests/test_parity127_desktop.py` 与 `tests/test_core_update_prefs.py`（或核对改前 SHA-256 后反向应用本单 diff）；删除本单新增的 `tests/test_desktop_harness_isolation.py` 与本交接文件；如需清理临时快照，仅删除 `.tmp/batch-4/005E/snapshot-initial` 中本人创建的文件。全程不使用 `git reset`/`git checkout --`/`git clean` 等影响他人改动的命令。
