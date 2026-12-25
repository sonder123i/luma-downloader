# 005B Windows 核心测试候选实测结果

- 编号：005B（只做候选实测与准入证据，不修改 CI/门禁，不把未验证测试加入 CI）。
- 基线：`main` @ `7349831460df991b769a8d0bcbab0643299b51ed` + 工作树大量既有未提交/未跟踪改动；全程直接读工作树。
- 环境：Windows 11 本机，项目虚拟环境 Python `3.12.16`（`.venv/Scripts/python.exe`），仅标准库实现探针。
- 白名单核对：4 个目标文件开工时均不存在，均为本单 `NEW`；未修改任何既有文件（只读输入 SHA-256 前后一致，见交接）。
- 探针入口：`scripts/probe_core_suites.py`（无参预览 0 子进程；显式 `--run` 才执行静态安全子集；固定 7 模块，不接任意模块/命令/输出路径）。

## 1 静态审查与运行边界

七个模块文件全部存在且已被 Git 跟踪（未被替换）。`tests/__init__.py` 不存在，`tests` 以命名空间包导入；从仓库根执行 `python -m unittest tests.test_...` 时 `tests/` 目录本身不在 `sys.path`（实测 `find_spec("public_network_fixture")` 与 `find_spec("test_clip_download")` 均为 `None`）。

| 模块（tests. 前缀省略） | 本单静态判定 | 具体证据（import / setUp / 夹具 / 子进程 / 路径与清理） | 隔离前提（解除受阻前需满足） |
| --- | --- | --- | --- |
| `test_fault_injection` | 默认不运行（BLOCKED_STATIC） | `:21` 固定 `.tmp/stage8-faults-20261220` 根；`:39-41` 模块级 QApplication（离屏）；`:75-82` 单测子目录为 `TemporaryDirectory(dir=ROOT)` 并清理自身目录（非共享删除），但 `:253-290` 派生 `python -B __file__ --owner` 子进程实例化真实 `VideoWindow` 并 `proc.kill()`；`:436-446` 本地 `127.0.0.1` HTTP + `LoopbackResolver`（`tests/public_network_fixture.py:21-37` 仅映射 `fixture.public.test` 到回环，不改系统 hosts/DNS）；`:31` 顶层 `from public_network_fixture import LoopbackResolver` 在根目录模块入口下 `ModuleNotFoundError`（标准入口连模块都加载不了）。另 `:464` 打印句柄/对象样本。 | 先统一辅助测试导入为可从仓库根解析的形式（如 `tests.public_network_fixture`，由主控决定，不在本探针里偷偷改 `sys.path` 掩盖）；classic owner 使用每轮唯一非共享根并复核 `VideoWindow` 离屏资源/句柄残留（`:467` 句柄增量阈值受并发负载影响）；隔离环境验证后再评估。 |
| `test_queue_regression` | 默认不运行（BLOCKED_STATIC） | `:36` `PAN_BINARY=.tools/bin/pan-engine.exe`；`:619` `@skipUnless(PAN_BINARY.is_file())` —— 本机 `.tools/bin/pan-engine.exe` 存在（且未跟踪），故不会 skip，`:630-637` 真实启动引擎二进制两次（`-data`/`-download` 指向临时目录，仅发 `listTasks`/`shutdown`）。其余 `:118-156` 使用 `FakeDownloadJob`/`FakePanEngine`、`.tmp` 下唯一临时目录并清理，触及真实引擎主要来自这一个测试类。 | 将 `PanEngineRecoveryTest` 拆到独立引擎 smoke 集，或隔离环境无 `pan-engine.exe` 时才运行核心集（此时该类为 skip，须如实记为部分跳过而非全通过）；若用桩件替换二进制路径需显式隔离重审。 |
| `test_business_audit_regressions` | 静态安全，已实跑两轮 | 顶层 `os.environ.setdefault` 离屏（`:20`）；`StageHoldBatchRecoveryTest`（`:61-63`）与 `ReceiptLedgerDurablePendingTest`（`:253-254`）建离屏 QApplication；`:69` `VideoQueue` 默认 `DownloadJob` 仅建 `QProcess` 对象不启动（`download_job.py:112-120`），`queue.schedule=lambda:None` 且 `:98,132,159...` 均 mock `process.start`；`_Workbench`（`tests/test_next_ui_receipt_ledger.py:94-110`）用 `_StubEngine` + `start_engine=False`；临时目录为默认 `tempfile.TemporaryDirectory`（探针将 `TEMP/TMP` 定向到私有目录），无固定共享删除路径。 | 无额外隔离前提（本探针已给私有 TEMP/APPDATA 与离屏环境）；仍建议串行，避免 CPU 高峰影响事件循环时序。 |
| `test_public_network` | 静态安全，已实跑两轮 | 名字含 network 但纯离线：`:20` `worker.check_url` → `url_guard.check_url`（`url_guard.py:14-16`）→ `public_network.check_syntax`（`public_network.py:61-78` 仅字符串与 `ipaddress` 判断，`localhost` 直接拒绝，无 DNS 查询）；`:23-38` 替换 `web_media.resolve_public_host` 返回固定公网 IP，`:81-91` `validate_url` 只解析不连接；`:41` `SingleVideoDL` 只构建内存 `RequestDirector`（`public_network.py:256-281`），不发请求。无 Qt、子进程、临时文件。 | 无（无网络、无文件、无固定目录）。 |
| `test_output_pipeline` | 静态安全可实测（但结果未达准入） | 模块级 QApplication（`:15`）离屏；`:29` `TemporaryDirectory(dir=Path(".tmp").resolve())` 依赖 cwd（探针固定 cwd 为仓库根，落在仓库 `.tmp` 唯一子目录并清理自身）；`:80,99,191` 调本地 `.tools/bin/ffmpeg.exe` 生成合成 `lavfi` 素材，`:83` 等经 `output_verify.verify` 调 `.tools/bin/ffprobe.exe`（`output_verify.py:106-109`）；`:102-129` 起 `127.0.0.1` 随机端口 HTTP 并派生本地 Python worker 子进程（`:111-116` 仅把 `fixture.public.test` 映射到 `127.0.0.1`），25 秒超时；`:132` `from test_clip_download import ...` 因 `tests/` 不在 `sys.path` 抛 `ModuleNotFoundError`；`:149-158` 若 `C10_RENDER` 非空会 `dialog.show()` 并写固定 `.tmp/c10-confirm.png`（探针已从子环境移除 `C10_RENDER`，实测未生成该文件）。 | 准入前须先修复 `test_clip_download` 导入（统一 `tests.test_clip_download` 或统一受控测试启动路径，不得靠删断言绕过）；明确 CI 的 `ffmpeg.exe`/`ffprobe.exe` 供给（两者未跟踪，且 `ci.yml:30-38` 只 `uv sync --locked`，不跑 `setup.ps1` bootstrap）。 |
| `test_core_update_prefs` | 默认不运行（BLOCKED_STATIC） | 自身网络调用均注入 `fetch_json`/`fetch_bytes`，`:116,156` 两例在方法内导入 `tests.test_parity127_desktop`：该模块 `:24-44` 在 import 时创建固定共享 `.tmp/parity127/B1/work/tests` 并改写子进程 `TEMP/TMP/HOME/USERPROFILE/APPDATA/LOCALAPPDATA/XDG_*`，`:64-70` 写固定 `slow_sample.mp4`，`:245-248` `make_run` 对已存在的固定 `runs/<name>` 直接 `shutil.rmtree`（本单会触发 `core_prefs`、`core_bg`）。多会话并发运行本模块或并行跑 `test_parity127_desktop` 会互删共享固定目录。其余单测用 `TemporaryDirectory`，`smoke_test_dir`（`core_update.py:412-427`）仅 `compile` 源码不起子进程，`UpdaterBridge` 注入假 `launcher`（`:295-299`）。 | 将 `test_parity127_desktop` 的 `GROUP_WORK` 改为按进程/运行唯一目录并隔离清理，去除 import 期全局环境改写（或改为测试内受控设置/恢复），去掉固定路径 `rmtree`；在独立工作树验证。 |
| `test_r2_mirror` | 静态安全，已实跑两轮 | 名字含 R2 但全离线：`:103-157` `FakeTransport` 纯内存 list/head/put（无 delete）；`:590-677` `SigV4Transport` 注入 `http=fake_http`，`:637` 假 HTTP 返回内存响应，不发真实请求；`:211-225,570-588` `mock.patch.dict(os.environ, ..., clear=True)` 不读真实凭据；`tempfile.TemporaryDirectory` 走默认 `TEMP`（已被探针定向私有目录）；依赖 `Cryptodome`（本机 `.venv` 已装 `pycryptodomex 3.24.2`）；`:679-755` 只读 `release.yml` 与 `r2-preflight.yml` 做字符串断言。 | 本机可跑；CI 侧需注意 `pycryptodomex` 须随锁文件就绪，且若其他分支/会话改动 `release.yml` 或 `r2-preflight.yml` 相关文本，断言会随工作树内容变化（属测试耦合，非外网风险）。 |

## 2 子进程隔离与判定规则摘要

- 命令：`sys.executable -B -c <内嵌 TestResult 运行器> <固定模块名>`，每模块单进程，`shell=False`，`cwd` 固定为脚本所在仓库根（从非仓库 cwd 调用也不受影响）。
- 子环境（仅副本，不改父进程 `os.environ`）：`QT_QPA_PLATFORM=offscreen`、`PYTHONIOENCODING=utf-8`、`PYTHONUTF8=1`、`PYTHONNOUSERSITE=1`、`PYTHONDONTWRITEBYTECODE=1`；`TEMP/TMP/TMPDIR` 及 HOME/AppData/XDG 目录指向 `.tmp/batch-3/005B/probe-run-<随机>/profile-<模块>/...` 下本模块私有目录；运行后只删除本次新建的 `probe-run-*` 目录（两轮后实测 `.tmp/batch-3/005B` 下无残留 `probe-run-*`，既有 `.tmp/parity127` mtime 保持 2026-12-22 未变）。移除 `C10_RENDER`、`PYTHONPATH` 及 R2/签名密钥变量。
- 结构化结果：子进程自定义 `unittest.TestResult` 输出单行 JSON（带专用前缀），父进程只解析计数，不回显原始 stdout/stderr、异常文本或个人路径。区分 `testsRun`、失败、错误、跳过、预期失败、意外成功和超时。
- 准入严格性：`rc=0` 但 `testsRun=0`、`NO_SUMMARY`、`INVALID_SUMMARY` 一律不算 PASS（归未完整执行类）；`skipped>0` 记 `PARTIAL_SKIP`（未完整通过，不伪装全绿）；非 0 退出码即使附带通过摘要也判 `EXIT_NONZERO`。超时记 `TIMEOUT`，继续跑剩余模块。退出码：0 全通过（或预览/帮助本身正常），1 有失败/超时/启动错误/异常退出，2 参数错误（0 子进程），3 仅有受阻或未完整执行；1 优先于 3。

## 3 实测记录（本机工作树两轮实跑，非模拟）

运行方式：PowerShell 从 `E:\link` 根目录执行 `.venv/Scripts/python.exe -B scripts/probe_core_suites.py --run`（单模块超时上限 120s），运行前后未并发跑其他测试负载。

| 模块（tests. 前缀省略） | 第 1 轮结果（运行/失败/错误/跳过/意外成功/预期失败） | 第 1 轮耗时 / 子进程 rc | 第 2 轮结果（同顺序） | 第 2 轮耗时 / 子进程 rc | 状态汇总 |
| --- | --- | --- | --- | --- | --- |
| `test_fault_injection` | 未运行（静态受阻） | 0.000s / -（spawned=0） | 未运行（静态受阻） | 0.000s / -（spawned=0） | BLOCKED_STATIC ×2 |
| `test_queue_regression` | 未运行（静态受阻） | 0.000s / -（spawned=0） | 未运行（静态受阻） | 0.000s / -（spawned=0） | BLOCKED_STATIC ×2 |
| `test_business_audit_regressions` | 11 / 0 / 0 / 0 / 0 / 0 | 2.182s / 0 | 11 / 0 / 0 / 0 / 0 / 0 | 1.761s / 0 | PASS ×2 |
| `test_public_network` | 3 / 0 / 0 / 0 / 0 / 0 | 0.591s / 0 | 3 / 0 / 0 / 0 / 0 / 0 | 0.444s / 0 | PASS ×2 |
| `test_output_pipeline` | 7 / 0 / 1 / 0 / 0 / 0 | 2.791s / 1 | 7 / 0 / 1 / 0 / 0 / 0 | 2.058s / 1 | FAIL ×2（6 通过 1 错误） |
| `test_core_update_prefs` | 未运行（静态受阻） | 0.000s / -（spawned=0） | 未运行（静态受阻） | 0.000s / -（spawned=0） | BLOCKED_STATIC ×2 |
| `test_r2_mirror` | 27 / 0 / 0 / 0 / 0 / 0 | 0.712s / 0 | 27 / 0 / 0 / 0 / 0 / 0 | 0.385s / 0 | PASS ×2 |

- 第 1 轮：PowerShell `$LASTEXITCODE=1`，墙钟耗时 `6.405s`（探针内部总耗时 `6.284s`）；汇总 `PASS=3, FAIL=1, BLOCKED_STATIC=3`。
- 第 2 轮：PowerShell `$LASTEXITCODE=1`，墙钟耗时 `4.762s`（探针内部总耗时 `4.657s`）；汇总 `PASS=3, FAIL=1, BLOCKED_STATIC=3`。
- 失败项核实：`test_output_pipeline` 两轮均 7 项中 6 过 1 错；用单测入口单独复核 `Pipeline.test_four_output_confirmation`（临时 `TEMP/TMP`、offscreen），真实退出码 `1`、耗时极短（测试本身 `0.004s`），错误为 `ModuleNotFoundError: No module named 'test_clip_download'`（`test_output_pipeline.py:132`），与静态分析一致。该测试在导入行即失败，未进入界面交互。
- 无参默认预览命令：PowerShell `$LASTEXITCODE=0`，墙钟耗时 `0.123s`，输出明确标注 `0 subprocesses` 与 `PREVIEW`，未出现模块 `: PASS` 字样。
- 不能由两轮推算稳定率：本表只报告本工作树、本机当前负载下两次观察结果，不计算“稳定率”“通过率趋势”，也不代表干净环境可复现。

## 4 环境依赖、潜在并发冲突与排序建议

| 模块 | 关键环境/文件依赖 | 潜在并发冲突 | 排序与调度建议 |
| --- | --- | --- | --- |
| `test_public_network` | 已安装 `yt_dlp` 及项目包；无 `.tools` 二进制依赖 | 无固定文件、无监听端口 | 建议最先跑（快、纯进程内断言，约 0.44–0.59s） |
| `test_r2_mirror` | `pycryptodomex`；`scripts/publish_r2_mirror.py`；`release.yml` 与 `r2-preflight.yml` 当前文本 | 若并行会话修改上述两个工作流文件，结果随内容变化；无私有固定目录冲突 | 排在纯单元之后；接线后避免与改动发布/R2 工作流的其他门禁在同一工作树并行 |
| `test_business_audit_regressions` | PySide6 离屏平台；CPU 事件循环时序；无外部二进制 | 与其他重 Qt 套件并发时 CPU 抢占可能影响 Qt 事件时序；与共享固定目录无冲突 | 串行执行，单独进程（约 1.8–2.2s）；不要与 GUI/tray 套件并发压测 |
| `test_output_pipeline`（未达准入） | cwd 必须是仓库根（`.tmp` 相对 cwd 解析）；本地 `.tools/bin/ffmpeg.exe`、`ffprobe.exe`（未跟踪）；回环 127.0.0.1 随机端口；本地 Python worker 子进程 | `.tmp` 根下使用系统随机临时名（本身不冲突），但 `C10_RENDER` 若外部开启会写固定 `.tmp/c10-confirm.png`；25s 等待受机器负载影响 | 先修导入与工具供给再谈准入；若未来进入核心集，置于末尾单独进程并保留环境清理 |
| 三个静态受阻模块 | 见第 1 节各自隔离前提（真实 `pan-engine.exe`、固定 `parity127` 删除目录、固定 `.tmp` 根与真实 `VideoWindow`） | 高：`core_update_prefs` 固定路径 `rmtree` 互删；`fault_injection` 进程强杀与句柄阈值受并发影响 | 当前不进入核心集、不与其他测试并行；完成隔离改造后重走本流程 |

## 5 本机通过与 CI 未验的区分及最小接线建议

- 本机隔离环境通过（两次观察）：`test_public_network`（3 项）、`test_r2_mirror`（27 项）、`test_business_audit_regressions`（11 项），共 41 个用例/轮。只说明本工作树下本机离线可过，不等于 CI 已通过。
- CI 未验（本单禁止触发远端工作流）：未在 GitHub Actions `windows-latest` 干净检出运行过任何新增候选。差异风险包括：
  1. 本工作树存在大量未提交/未跟踪文件；干净检出只含已提交文件（7 个候选与 `publish_r2_mirror.py` 已跟踪，但主控接线时仍须确认依赖工作流与测试夹具全部纳入版本控制）。
  2. `.tools/bin/pan-engine.exe`、`ffmpeg.exe`、`ffprobe.exe` 均未跟踪；`ci.yml` 当前不执行 `setup.ps1` bootstrap，所以依赖 ffmpeg/ffprobe 的 `test_output_pipeline` 在现有 CI 步骤下预期还会因缺工具失败（本单未在 CI 实测，标为推断风险而非实测结论）。
  3. `test_r2_mirror` 含对工作流文件文本的断言，PR 若同步修改相关发布/R2 配置需同步审视断言是否仍成立（不得删断言过关）。
- 给主控的最小接线建议（本单未改任何现有入口）：
  1. 第一批候选只考虑 `test_public_network`、`test_r2_mirror`、`test_business_audit_regressions` 三个模块；先在独立分支/测试工作流中试跑一次真实 CI 记录耗时与结果，再决定并入 `ci.yml` 与 `release.yml`（两者同步或明确差异）。
  2. 不要直接把这三个模块混入现有 4 组单进程长链 `unittest` 调用后就假定等价：本探针按“每模块独立进程”隔离，而 `gate.py`/现有工作流按“组内单进程多模块”运行；Qt 全局状态（如 `QStandardPaths` 测试模式、信号/定时器残留）在合并进程内可能产生顺序耦合。最小稳妥方式是在现有测试步骤后追加一个独立的“核心候选回归”步骤（三个模块可同组运行前先本地/CI 验证同组无串扰，否则每模块一条命令），保留既有步骤直到新步骤在 CI 稳定。
  3. 若并入 `scripts/gate.py`（TASK-005 范畴，由主控决定），建议新增独立套件名而非改动现有 `ci`/`release` 列表语义；注意 `gate.py` 当前退出码 3 表示“前置文件缺失”，与本探针“仅有受阻/未完整执行”语义不同，接线时保持 `gate.py` 既有契约，不照搬混淆。
  4. `test_output_pipeline` 在修复 `test_clip_download` 导入（由测试维护方把导入改为 `tests.test_clip_download` 或统一门禁导入约定）并明确 CI ffmpeg/ffprobe 供给后再重测；三个静态受阻模块按第 1 节隔离前提改造前不要接入门禁。
