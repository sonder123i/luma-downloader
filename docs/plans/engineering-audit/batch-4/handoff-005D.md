# 005D 交接　队列回归与真实网盘引擎验收拆分

## 1 编号与基线
- 编号：005D。基线：`main` `7349831460df991b769a8d0bcbab0643299b51ed` + 开工既有工作树（大量既有未提交/未跟踪文件，以工作树为准）。
- 全程未暂存、未提交、未推送、未建分支、未 stash/reset/clean；未运行 `probe_core_suites.py --run`、全套 ci/release/tray 或他人用例。

## 2 实际写集与原始字节 SHA-256
| 文件 | 改前 | 改后 |
| --- | --- | --- |
| `tests/test_queue_regression.py` | `898BEE0B4CD8FC23F13B8D1433ED49AB1C5F69E2E4E26CF4298E64881DFFACC0`（CRLF 678 行） | `FAA95BCCD898ACA11ACC7F4B06804B80D515DA6D98C1EEBF6A0600C38EFDD905`（CRLF 617 行，无 BOM） |
| `tests/pan_engine_recovery_smoke.py` | NEW（开工不存在） | `D05004023FE5A6373FEAFEB27436AE42F00ADA2EEC47BE4A2A1E37B3F4D5631F`（LF，UTF-8） |
| `tests/test_queue_engine_boundary.py` | NEW（开工不存在） | `186B7FB494DA5FEAC7DDA5576F4357D62BB4F07CAEE25EC5B0C0E28D2FC1F87C`（LF，UTF-8） |
| `docs/plans/engineering-audit/batch-4/handoff-005D.md` | NEW（按任务豁免自身哈希） | 本文件 |
- 临时快照与 AST 基线仅存于 `.tmp/batch-4/005D/work-d196ae9efa7a/`（`.gitignore` 忽略），未清空任何共享目录；测试临时目录均已自清理（残留 0）。

## 3 只读关键输入（前后 SHA-256 一致）
- `tests/test_fault_injection.py` `A288977CE750D66A52528D4600B9DFC86B442901CEFD16E6D9B044D53959D0C8`（`:36,85,238` 引用 `FakeDownloadJob`）
- `tests/test_retry_directory.py` `9F0A9A1C66A40B6C3913DAB32202A586FBAA09CA0310D747ABC4433B7601D6F6`（`:35-38` 引用 `FakeDownloadJob`/`FakePanEngine`/`pan_task`）
- `scripts/probe_core_suites.py` `93C5B76AAD36E6978BA1675F852C178D53EE6DE8995B37FEF9230A8DB7F9E7F3`
- `tests/test_probe_core_suites.py` `A37DFDCB2FA5B3335416847ABF6058A62353D01A4114F4607293D704B9A54AFC`
- `docs/plans/engineering-audit/batch-3/005B-results.md` `55B015C8E7432785981A622BE60D5491C027048DECEDF5D2915171983C51BE42`
- `docs/plans/engineering-audit/batch-3/JOINT-REVIEW.md` `99B3104B08634A6DC1A4D8D6D52208069401BDB9851FF31C26E682E139A5DB7C`
- `docs/plans/engineering-audit/batch-4/005D.md` `3D5B0796882E6562010F9332826535BB769EBB21EC743F98BC0CF6503F423039`

## 4 主要符号与行号
- `tests/test_queue_regression.py`：`setUpModule:38`、`_scratch:44`、`FakeDownloadJob:50`、`FakePanEngine:73`、`pan_task:103`、`QueueTestCase:115`（19 个测试方法）。删除 `PAN_BINARY`、`subprocess` 导入、`PanEngineRecoveryTest`；不反向 import 新模块，继续导出全部 Fake 夹具与 `pan_task`。
- `tests/pan_engine_recovery_smoke.py`：`PAN_BINARY:37`、`_scratch:47`、`PanEngineRecoveryTest:53`（`setUp:56`、`_run_engine:65`、`test_two_provider_tasks_survive_engine_restart:81`）、`main:114`。文件名不匹配 `test*.py`。`_REAL_ENGINE_ENABLED` 初始 False，仅 `main` 收到唯一参数 `--run-real-engine` 且二进制存在时置 True 并在 `finally` 复位；`setUp` 在未启用时 `SkipTest`，启用但二进制缺失时抛 `RuntimeError(BLOCKED...)`。
- `tests/test_queue_engine_boundary.py`：`QueueEngineBoundaryTest:101`（9 个测试方法），仅临时目录无害标记文件、mock 与 AST。

## 5 修前证据（静态 AST + 仅加载不执行，未运行旧整模块）
- AST 取证：原文件 `:630` `subprocess.run([str(PAN_BINARY), ...], timeout=20)`，`:619` `@unittest.skipUnless(PAN_BINARY.is_file(), ...)`，`:36,619,631` 引用 `PAN_BINARY`；本机 `.tools/bin/pan-engine.exe` 存在（未读取、未哈希、未执行该二进制）。
- 原字节快照仅加载取证：`loadTestsFromModule` 默认发现 20 项，含 `PanEngineRecoveryTest.test_two_provider_tasks_survive_engine_restart` 且 `__unittest_skip__=False`；结合 005B 结果确认旧模块默认运行会真实派生引擎两次。首次用 `spec_from_file_location` 加载 `.orig` 返回 `None` 退出 1，改用 `compile` 后取证退出 0。

## 6 逐项修后预期与实测
- 迁移保真（模拟/AST）：`_run_engine` 与 `test_two_provider_tasks_survive_engine_restart` 的 AST dump（不含行列属性）SHA-256 与改前完全一致（`1d452fa3...` / `ee9e04ae...`）：两个提供方、fixture、20s 超时、重启断言、`.tmp` 清理语义不变；`setUp` 仅外加显式开关与二进制存在门控。
- AST 测试名并集：改前 20 = 改后 `test_queue_regression` 19 + `pan_engine_recovery_smoke` 1，交集 0、缺失 0、新增混入 0（另新增边界测试 9 项独立计数）。逐条移出项（仅 1 条）：
  - `PanEngineRecoveryTest.test_two_provider_tasks_survive_engine_restart` → `tests.pan_engine_recovery_smoke.PanEngineRecoveryTest.test_two_provider_tasks_survive_engine_restart`。
  - 原单项路径 `python -B -m unittest tests.test_queue_regression.PanEngineRecoveryTest.test_two_provider_tasks_survive_engine_restart` 已失效；新路径只能经 `python -B tests/pan_engine_recovery_smoke.py --run-real-engine` 运行。
- 边界覆盖（模拟/静态）：引擎“存在（无害标记文件）/缺失”、无开关只打印说明（rc=0、0 派生）、缺二进制显式开关返回 rc=2 且 stderr 含 `BLOCKED`（非 PASS）、直接 `loadTestsFromModule`/`loadTestsFromName`/新模块实例加载 + 环境变量误设均跳过且不派生、默认发现模式 `test*.py` 不匹配 smoke 文件、假引擎错误/暂停/重启/清理用例及 Fake 传输行为仍在、伪造 `TextTestRunner` 验证显式分支成功返 0/失败返 1 且不执行测试体。全程未打开、哈希、复制或执行真实引擎。

## 7 可复跑命令与实测退出码（本机离线/模拟）
环境：`QT_QPA_PLATFORM=offscreen`、`PYTHONUTF8=1`、`PYTHONDONTWRITEBYTECODE=1`，均保存 `$LASTEXITCODE`。
- `python -B -m unittest tests.test_queue_engine_boundary -v`：第 1 轮 rc=0，运行 9 / 失败 0 / 错误 0 / 跳过 0 / 意外成功 0（测试 0.035s，墙钟 0.397s）；第 2 轮 rc=0，9/0/0/0/0（测试 0.037s，墙钟 0.382s）。
- `python -B -m unittest tests.test_queue_regression -v`（确认默认发现无引擎后实跑两轮）：第 1 轮 rc=0，19/0/0/0/0（测试 0.656s，墙钟 0.980s）；第 2 轮 rc=0，19/0/0/0/0（测试 0.653s，墙钟 0.977s）。无预期失败。
- `python -B tests/pan_engine_recovery_smoke.py`（无参）：rc=0，墙钟 0.071s，只打印说明，派生 0。
- 带 `RUN_REAL_ENGINE=1` 执行 `python -B -m unittest tests.pan_engine_recovery_smoke -v`：rc=0，`Ran 1 test`、`OK (skipped=1)`，派生 0（未运行真实验收）。
- 只读检查（交接草稿写入后执行，均保存 `$LASTEXITCODE`）：
  - `python -B scripts/scan_leaks.py`：rc=0，耗时 0.651s，输出 `scan_leaks: 0 issues`。
  - `./scripts/workspace_audit.ps1`：rc=0，耗时 7.957s，输出 `134 documents checked, 0 issues`（仅只读统计，未清理目录）。
  - `git diff --check`：rc=0（仅既有 Git LF→CRLF 提示，无空白错误）。
  - `git status --short --untracked-files=all`：rc=0，共 144 行（开工既有大量并行改动；`docs/NEXT.md` 的 `M` 为开工既有状态，本单未写）。本单命中仅：`M tests/test_queue_regression.py` 及三个未跟踪新文件（smoke、boundary、本交接）。

## 8 未验、阻塞与剩余风险
- 未验（真实测试）：`--run-real-engine` 真实引擎验收本任务明确禁止运行，状态为未验，绝不计作 PASS；由负责人/主控在授权隔离环境显式执行。
- 探针静态阻塞（未代修、未开门禁）：`scripts/probe_core_suites.py:114-123` 仍将 `queue_regression` 标 `static_safe=False` 并引用旧行号 36,619-642；`tests/test_probe_core_suites.py:41` 断言 `test_queue_regression: False`。两文件不在白名单且已有测试锁定，需主控复核静态阻塞并另行重跑探针。
- 剩余风险：直接以 unittest 加载 smoke 模块只会得到 1 个跳过（设计如此，防误执行）；`setUp` 门控为新增保护代码（原类无此分支，其余方法体逐字节 AST 等价）。

## 9 主控需要做的接线与回退说明
- 主控接线：核对本交接哈希与方法名后，更新 `probe_core_suites.py` 对 `queue_regression` 的静态说明/`static_safe` 及 `test_probe_core_suites.py:41` 预期，再按主控流程复跑探针；本单未将任何测试加入 CI 或修改公共文档/NEXT。
- 只描述回退本人差异（未执行）：用 `.tmp/batch-4/005D/work-d196ae9efa7a/test_queue_regression.py.orig` 覆盖恢复 `tests/test_queue_regression.py`，并删除本单新建的 `tests/pan_engine_recovery_smoke.py`、`tests/test_queue_engine_boundary.py` 与本交接文件；不涉及其他 AI 文件。
