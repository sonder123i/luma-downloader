# 005C 交接：输出流水线的根目录导入与临时文件隔离

- 编号：005C。本交接免自身哈希。
- 基线：`git rev-parse HEAD` = `7349831460df991b769a8d0bcbab0643299b51ed` + 开工既有工作树（大量他人未提交/未跟踪改动，未暂存、未提交、未推送、未建分支、未 reset/clean/stash）。开工 `test_output_pipeline.py` SHA-256 与任务书一致，两个 NEW 文件开工均不存在。
- 实际写集：`tests/test_output_pipeline.py`、`tests/test_output_pipeline_isolation.py`（NEW）、本文件（NEW）。临时产物仅在 `.tmp/batch-4/005C/session-20261224104144-26908/`（原始快照与私有 TEMP，测试后 TEMP 0 残留）。未改 `probe_core_suites.py`、测试名单、`NEXT.md`、产品代码或其他人的文件。
- 原始字节 SHA-256（改前 → 改后）：
  - `tests/test_output_pipeline.py`：`972444C6F626713141AE2D68FB78504F4FB12B8B8AC18D96B25724DBA9C251AC` → `349F641C3685FECCE989734BD1025C80714A32C5868B07893592FB2C6E1326C5`（CRLF 217 行、无 BOM，改前改后一致；仅 3 行差异，未整文件格式化）。
  - `tests/test_output_pipeline_isolation.py`：NEW → `605EBCAEE449C94827668267F468C8DF98D25167149F6937F72EDFCD62A90153`（LF、UTF-8 无 BOM）。
- 只读关键输入（前后 SHA-256 一致，未修改）：`link_downloader/output_plan.py` `95BC2B567F213C76BACE186889D5C6C90BEF488C5453AA57589B058E222E7AD6`；`link_downloader/output_verify.py` `962CDA862644FAF7E165CADFEAC06A551D6D469C710334A49C0BADE98873C2C8`；`tests/test_clip_download.py` `2F38626B8E23D565E26047E4A0760EBFCC699F6DD9F7E7109F54C0326166634E`；`scripts/probe_core_suites.py` `93C5B76AAD36E6978BA1675F852C178D53EE6DE8995B37FEF9230A8DB7F9E7F3`；`tests/test_probe_core_suites.py` `A37DFDCB2FA5B3335416847ABF6058A62353D01A4114F4607293D704B9A54AFC`（后两者与第三批 JOINT-REVIEW 指纹一致）。

## 主要符号、行号与原测试核对

- `tests/test_output_pipeline.py:29` `Pipeline.setUp`：`TemporaryDirectory(dir=Path(".tmp").resolve())` 改为默认 `tempfile.TemporaryDirectory()`，落在私有 `TEMP/TMP`（本单会话私有目录或系统 TEMP）下随机唯一目录，沿用 `addCleanup(tmp.cleanup)`，不依赖已有 `.tmp`。
- `tests/test_output_pipeline.py:132` `Pipeline.test_four_output_confirmation`：顶层 `from test_clip_download import ...` 改为 `from tests.test_clip_download import _FakePan, _SignalHistory, _SignalJob, add_ready_entry`；`tests/__init__.py` 不存在，按仓库既有命名空间包解析，未把 `tests/` 加入 `sys.path`，未用 `ImportError` 兜底掩盖二次导入错误。确认与四类输出业务断言（`:147-148,160-161`）原样保留，未 mock 确认流程。
- `tests/test_output_pipeline.py:158`：`C10_RENDER` 可选截图保留离屏 `dialog.show()`/`grab()`，输出改到本实例独立目录 `self.root / "c10-confirm.png"`，不再写固定 `.tmp/c10-confirm.png`；`C10_RENDER` 未设置时不执行截图分支。
- `tests/test_output_pipeline.py:93-129` 本地 worker 检查：回环 `127.0.0.1` 端口 `0` 随机分配；`QTimer` 25s 单次超时退出事件循环；仅在子进程 `-c` 脚本内将 `fixture.public.test` 映射到 `127.0.0.1`；`server_close`/`server.shutdown`/`q.shutdown` 均挂 `addCleanup`。未发现需改的端口/越权问题，按任务书未改这段（残余风险见下）。
- `tests/test_output_pipeline_isolation.py`：`run_isolated_child`（`:13`，子进程剥离 `PYTHONPATH`/`C10_RENDER`、`QT_QPA_PLATFORM=offscreen`、私有 `TEMP/TMP`、60s 超时、`timeout` 由 subprocess 自身清理直接子进程）；`OutputPipelineIsolationTest`（`:34`）：`test_root_module_import_ignores_top_level_fake_and_adds_no_screenshot`（`:43`，独立子进程核验根目录模块定位、`tests/` 不在 `sys.path`、同名顶层假模块 `sys.path` 优先时也不被加载、无渲染变量时无新增截图及固定旧截图 mtime 不变）；`test_two_instances_use_distinct_workdirs_and_confirmation_paths`（`:90`，两个实例 `root` 与确认图路径不同、跑完确认用例各 4 任务、无新增 PNG、清理后目录不存在）。测试不运行 `test_clip_download` 的任何 TestCase，不触发其 `setUpModule` 离线补丁或真实引擎。
- 原测试方法名与数量不变（7 个）：`test_restart_skip_and_retry`、`test_rollback`、`test_publish_conflict`、`test_real_streams`、`test_local_worker_end_to_end`、`test_four_output_confirmation`、`test_sidecars_with_video_reopen_history`。

## 修前证据（真实测试与隔离子进程核验）

- 修前单例 `tests.test_output_pipeline.Pipeline.test_four_output_confirmation`：`rc=1`，墙钟 `0.517s`，`Ran 1 test in 0.009s`，`FAILED (errors=1)`；错误 `ModuleNotFoundError: No module named 'test_clip_download'`（`test_output_pipeline.py:132`）。
- 隔离 Python 子进程（去除 `PYTHONPATH` 及 `sys.path` 中 `tests` 路径，cwd 仓库根）：`find_spec('test_clip_download')` 为 `None`；`find_spec('tests.test_clip_download').origin` 为 `E:\link\tests\test_clip_download.py`。
- 本机工具验证：`.tools/bin/ffmpeg.exe`、`.tools/bin/ffprobe.exe` 均存在且 `-version` 退出码 0，版本 `N-127709-g5993347a1b-20261019`（仅捕获到管道首行时 PowerShell `$LASTEXITCODE` 显示 -1，完整读取后复验为 0）。未下载工具、未触账号/真实引擎/个人目录。

## 修后逐项预期与实测（全部真实离线测试，离屏，非模拟 UI）

环境：`QT_QPA_PLATFORM=offscreen`、`PYTHONUTF8=1`、`PYTHONDONTWRITEBYTECODE=1`，移除 `C10_RENDER` 与 `PYTHONPATH`，私有 `TEMP/TMP` 指向 `.tmp/batch-4/005C/session-20261224104144-26908/tmp`。

| 项目 | 预期 | 实测 |
| --- | --- | --- |
| 原确认单例 | rc=0，1/1 通过，四类输出断言保留 | rc=0，墙钟 1.325s，testsRun=1（test 0.682s），失败 0、错误 0、跳过 0、意外成功 0 |
| 新增隔离单例（假模块） | rc=0，假模块不加载 | rc=0，墙钟 0.795s，testsRun=1（test 0.713s），失败/错误/跳过/意外成功均 0 |
| 隔离模块第 1 轮 | rc=0，2/2 通过 | rc=0，墙钟 1.520s，testsRun=2（test 1.448s），失败/错误/跳过/意外成功均 0 |
| 隔离模块第 2 轮 | rc=0，2/2 通过 | rc=0，墙钟 1.657s，testsRun=2（test 1.581s），失败/错误/跳过/意外成功均 0 |
| 原模块第 1 轮 | rc=0，7/7 通过，回环可跑 | rc=0，墙钟 3.137s，testsRun=7（test 2.696s），失败/错误/跳过/意外成功均 0 |
| 原模块第 2 轮 | rc=0，7/7 通过，回环可跑 | rc=0，墙钟 2.488s，testsRun=7（test 2.155s），失败/错误/跳过/意外成功均 0 |

- 本轮未遇到回环受阻，全部用例含本地回环与 FFmpeg 合成样本真实执行。跑后私有 TEMP 残留 0 项、`isolation-*` 残留目录 0 个、`.tmp/c10-confirm.png` 未生成。

## 可复跑命令（从 E:\link 执行）

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'; $env:PYTHONUTF8 = '1'; $env:PYTHONDONTWRITEBYTECODE = '1'
Remove-Item Env:C10_RENDER, Env:PYTHONPATH -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe -B -m unittest tests.test_output_pipeline.Pipeline.test_four_output_confirmation -v  # rc=0
.\.venv\Scripts\python.exe -B -m unittest tests.test_output_pipeline_isolation -v                                 # rc=0, 2 项
.\.venv\Scripts\python.exe -B -m unittest tests.test_output_pipeline -v                                             # rc=0, 7 项
.\.venv\Scripts\python.exe -B scripts\scan_leaks.py                                                                 # 见下方只读检查
.\scripts\workspace_audit.ps1                                                                                        # 见下方只读检查
git diff --check; git status --short --untracked-files=all
```

## 只读检查与脱敏核验

- `python -B scripts/scan_leaks.py`：退出码 0，输出 `scan_leaks: 0 issues`。
- `./scripts/workspace_audit.ps1`：退出码 0（脚本内部 python 退出码 0），`134 documents checked, 0 issues`。
- `git diff --check`：退出码 0（仅输出他人既有改动文件的 LF→CRLF 提示 warning，无空白错误）。
- `git status --short --untracked-files=all`：全工作树 144 条（并行会话持续变动）；与本单相关仅 ` M tests/test_output_pipeline.py`、`?? tests/test_output_pipeline_isolation.py` 及本交接（`.tmp/` 被忽略，快照与核验脚本在其中）。`scripts/probe_core_suites.py` 与 `tests/test_probe_core_suites.py` 仍为开工前已有的未跟踪状态，哈希未变。
- 本单 3 个文件独立核验：UTF-8 解码通过、无 BOM、无行尾空白、无冲突标记、无个人用户目录路径、Python `ast.parse` 通过；本交接行数 ≤90。

## 未验、阻塞、剩余风险与主控接线

- 未运行/未验：按任务书禁止，未运行 `probe_core_suites.py --run`、全套 `ci`/`release`/`tray` 或其他人用例；未在 GitHub Actions `windows-latest` 干净检出实测；未宣称已接入 CI。探针整体结果待主控统一重跑。
- 剩余风险：`test_local_worker_end_to_end` 25s 超时到点后事件循环退出即断言，失败清理依赖 `q.shutdown()` 的 `cancel()`/`closeWriteChannel` 与 Job Object（`download_job.py`）回收，极端子进程僵死时可能依赖 Qt 进程析构收尾；沙箱禁止 `connect` 的环境（如第三批 range 沙箱限制）可能使回环用例失败，主控需在允许回环的环境复跑。两个实例并发测试在同一进程内共享全局 `QApplication` 与 `APP.setFont`（仅 `C10_RENDER` 分支），串行运行无冲突。
- CI 进入前必须提供的条件（本单未接线、未改工作流）：
  1. 供给未跟踪的 `.tools/bin/ffmpeg.exe` 与 `.tools/bin/ffprobe.exe`（本机版本 `N-127709-g5993347a1b-20261019`）；现有 `ci.yml` 只做 `uv sync --locked` 不执行 `setup.ps1` bootstrap（005B 静态结论），直接接入会因缺工具失败。
  2. 确保辅助模块 `tests/test_clip_download.py` 已纳入版本控制并在干净检出中存在（`git ls-files -- tests/test_clip_download.py` 已确认被 Git 跟踪）；`tests` 目录无 `__init__.py`，须从仓库根以 `python -m unittest tests.test_output_pipeline` 模块方式运行（仓库根在 `sys.path`），不能直接把 `tests/` 塞进 `PYTHONPATH`。
  3. 运行环境需 PySide6 离屏插件可用、`QT_QPA_PLATFORM=offscreen`、UTF-8、允许 `127.0.0.1` 随机端口监听与本地 Python 子进程、Windows 字体（仅 `C10_RENDER` 渲染时需要 `C:\Windows\Fonts\msyh.ttc`）；建议单模块独立进程串行执行、默认不开启 `C10_RENDER`。
  4. 主控统一重跑探针后，按实测更新 `scripts/probe_core_suites.py` 中关于 `test_output_pipeline` 导入错误与固定截图路径的受阻/风险说明（本单未改该脚本与探针单测）。

## 回退本人差异（仅说明，未执行）

1. 将 `.tmp/batch-4/005C/session-20261224104144-26908/test_output_pipeline.py.orig` 复制回 `tests/test_output_pipeline.py`（恢复 SHA-256 `972444C6...`），或仅反向还原本文件第 29、132、158 行三处改动。
2. 仅删除本单新增的 `tests/test_output_pipeline_isolation.py` 与本交接文件；不清空任何共享目录、不触碰工作树其他改动。
