# 005B 交接（最终版，实测记录）

- 编号：005B Windows 核心测试候选实测。编号/范围均来自 batch-3 `005B.md`，未改公共入口、未改 NEXT/CI/gate/任何既有文件，未暂存、提交、切分支、联网或推送。
- 基线：分支 `main`，`git rev-parse HEAD` = `7349831460df991b769a8d0bcbab0643299b51ed`（前/中/后一致），外加开工前即有的大量未提交改动与未跟踪文件（含并行会话工作）。开工快照存于本单私有目录 `.tmp/batch-3/005B/hashes/`。
- 白名单开工核对：4 个目标文件开工均不存在，全部 `NEW`，无他人同名文件覆盖。临时输出仅在 `.tmp/batch-3/005B/hashes/`（探针运行时自建自删 `probe-run-*` 目录，单测自建自删 `ut space *` 目录），未清理任何共享目录。

## 独占文件及 NEW → SHA-256

- `scripts/probe_core_suites.py`（NEW）→ `6677EF938AC33AE72744CBD3910502554525766891B18E0F84B107E7A2821861`
- `tests/test_probe_core_suites.py`（NEW）→ `DE8F5054E9B3A8CAB814F453FAE20F6A0D897F8C81EE3650CD02BB1A19E877CC`
- `docs/plans/engineering-audit/batch-3/005B-results.md`（NEW）→ `55B015C8E7432785981A622BE60D5491C027048DECEDF5D2915171983C51BE42`
- `docs/plans/engineering-audit/batch-3/handoff-005B.md`（NEW）→ 自身免（按任务约定不自列自身哈希）。

## 关键只读输入 SHA-256（前 = 后，19/19 未变；结束复核）

- 开工记录 `Get-FileHash -Algorithm SHA256` 原始字节指纹，两轮实测与检查后重算，19 项全部 `changed_inputs_count=0`（含 `AGENTS.md`、`docs/NEXT.md`、`docs/DEVELOPMENT-RULES.md`、`docs/README.md`、`README.md`、batch-3 `README.md`/`005B.md`）。
- `scripts/gate.py`：前 `F60AD0DB912637A21CE73A99E4FA9D10B4CFC89B0A428CB1D7A352BB768F60AD` / 后同；`tests/test_gate.py`：前 `FA83E39CEB076A9965EF02253129D32FD80E986F4E6B9B7C3E2593E9A921D9C4` / 后同。
- `.github/workflows/ci.yml`：前 `02CCAA99DCCB1D3AE9B7F62918466245A28B5A8B24ADDBD7F46EB9D54E592687` / 后同；`release.yml`：前 `974891C484FA92A866F53BF122AA41BBA1F67DD2BD16FC60BB22FAA249733398` / 后同。
- `18-TASK-CARDS.md`：`4702FA17EFB12914DC74EDD8810A6FE182E72C5B9FDCF663CE520F7FAE9C10DF`（前后同）；7 个候选测试文件哈希前后亦全部一致（清单在 `hashes/before.txt`，逐值未变）。

## 核心符号与行号

- `scripts/probe_core_suites.py`：`CandidateSpec` `:93`、`CANDIDATES`（固定 7 项）`:101`、`parse_args` `:231`、`build_command`（`sys.executable -B -c ...`）`:242`、`child_environment` `:246`、`parse_summary` `:284`、`classify_outcome` `:317`、`run_one_module`（单进程/超时/只清自身目录）`:399`、`execute_plan`（预览不建目录不派生）`:478`、`overall_exit_code`（1 优先于 3）`:590`、`format_results` `:601`、`main` `:632`。
- `tests/test_probe_core_suites.py`：20 个测试方法，分 `StaticWhitelistTests` / `FakeRunnerExecutionTests` / `RealSubprocessIntegrationTests` 三类；白名单独立字面量基线 `EXPECTED_MODULES` / `EXPECTED_STATIC_SAFE` 在文件头部（不派生自被测常量）。

## 命令、真实退出码与耗时（均在 E:\link 用 `.venv\Scripts\python.exe`）

- 红灯基线（先写测试、实现文件尚不存在）：`python -B -m unittest tests.test_probe_core_suites -v` → `$LASTEXITCODE=1`，墙钟 `0.23s`，目标失败为 `FileNotFoundError: scripts/probe_core_suites.py`（非语法错或跳过）。
- 补实现后首跑：同一命令 → `$LASTEXITCODE=1`，墙钟 `3.077s`，20 项中 19 过 1 失（仅 `test_missing_module_file_not_spawned...` 测试夹具里 mock 未设返回值致 rc 为 MagicMock；只补 mock 的 `CompletedProcess` 返回值，未改任何被测断言或断言强度）。随后全绿。
- 正式单测：`.\.venv\Scripts\python.exe -B -m unittest tests.test_probe_core_suites -v` → `$LASTEXITCODE=0`，墙钟 `3.033s`，unittest 报告 `Ran 20 tests ... OK`（2.812s，20 项全 ok）。
- 默认预览：`.\.venv\Scripts\python.exe -B scripts/probe_core_suites.py` → `$LASTEXITCODE=0`，墙钟 `0.123s`，7 模块 `PREVIEW`、`0 subprocesses`、无 `: PASS` 标识。
- 实测第 1 轮：`.\.venv\Scripts\python.exe -B scripts/probe_core_suites.py --run` → `$LASTEXITCODE=1`，墙钟 `6.405s`（内部 `6.284s`），`PASS=3, FAIL=1, BLOCKED_STATIC=3`：`business_audit_regressions` 11/0/0（2.182s）、`public_network` 3/0/0（0.591s）通过，`r2_mirror` 27/0/0（0.712s）通过；`output_pipeline` 7 项 6 过 1 错（rc=1，2.791s）；3 个受阻模块 spawned=0。
- 实测第 2 轮：同一 `--run` 命令 → `$LASTEXITCODE=1`，墙钟 `4.762s`（内部 `4.657s`），计数/状态与第 1 轮完全一致：`business_audit_regressions` 11/0/0（1.761s）、`public_network` 3/0/0（0.444s）、`r2_mirror` 27/0/0（0.385s）、`output_pipeline` 7 项 6 过 1 错（rc=1，2.058s）。两轮不推算稳定率。
- 错误定位复核（脱敏、临时 TEMP/TMP）：`python -B -m unittest tests.test_output_pipeline.Pipeline.test_four_output_confirmation` → `$LASTEXITCODE=1`，stderr 末段 `ModuleNotFoundError: No module named 'test_clip_download'`、`Ran 1 test ... FAILED (errors=1)`。
- 最终检查（先写本草稿再按指定顺序执行；第 5 项为交稿前复跑值）：
  1. `python -B scripts\scan_leaks.py`：`$LASTEXITCODE=0`，耗时 `0.590s`，输出 `scan_leaks: 0 issues`（交稿前对最终稿复跑亦 exit 0）。
  2. `.\scripts\workspace_audit.ps1`：`$LASTEXITCODE=0`（`$?` 为 True），耗时 `5.246s`，`125 documents checked, 0 issues`。
  3. `git diff --check`：`$LASTEXITCODE=0`，耗时 `0.112s`，空白错误 0 条；stderr 有 8 条并行会话既有修改文件的 LF→CRLF warning（`LinkViewModel.kt`、`MainActivity.kt`、`TaskIndex.java`、`TaskSnapshot.java`、`TransferService.java`、`docs/LINK-HANDOFF.md`、`docs/NEXT.md`、`docs/PROJECT-STATE.md`），非本单文件，未代修。
  4. `git status --short --untracked-files=all`：`$LASTEXITCODE=0`，耗时 `0.121s`，由 95 行增至 108 行：本单新增 4 个 `??`（即白名单 4 文件），并行会话新增 9 个 `??`（003B 的 `android-jvm.yml`/`test_android_jvm_workflow.py`/`handoff-003B.md`；010A 的 `audit_worker_dispatch.py`/`test_worker_dispatch_baseline.py`/`worker-dispatch-v1.json`/`handoff-010A.md`；011A 的 `011A-results.md`/`handoff-011A.md`），基线 95 行原样保留（Compare-Object 无 `<=` 差异）。
  5. 自建 Python 校验（4 个新文件的 UTF-8 严格解码/无 BOM/纯 LF 无 CR/行尾空白/冲突标记/相对链接存在/`ast.parse` 语法、handoff ≤90 行、19 项只读输入哈希前后一致、最终文件清单恰为白名单 4 项）：`$LASTEXITCODE=0`，`custom_check_errors=0`，耗时约 `0.1s`（首轮脚本自身读 PowerShell UTF-8 BOM `before.txt` 时报 `\ufeff` 路径 FileNotFoundError，已将脚本改 `utf-8-sig`；被检 4 文件首轮即无格式问题）。

## 每个反例的预期及实际（均为临时树/假执行函数/自写合成测试，不跑候选造失败）

- 预览零子进程（`test_preview_zero_subprocess...`）：预期 rc=0、`subprocess.run`/`mkdtemp` 调用 0 次、无 PASS 标签 → 实际一致通过。
- 未知/越界参数（17 组含任意模块、`--module`、`--out`、`ci`/`release`/`tray` 等）：预期全部 rc=2、stdout 空、`subprocess.run` 0 次 → 实际 17 组全 rc=2；真实子进程 `--unknown` 与 `--run extra` 亦实测 rc=2。
- 路径含空格（临时目录名自带空格，覆盖 `cwd`、root、profile/tmp）：预期 `cwd=root`、`shell=False`、`-B` 正常传参且 PASS → 实际假执行与真实子进程两类用例均通过。
- 失败后继续：预期首模块 FAIL、后两模块仍执行且 PASS、总退出 1 → 实际调用 3 次、状态 `[FAIL, PASS, PASS]`、退出 1（另有真实合成子进程 `[FAIL, PASS]` 通过）。
- 超时：预期首模块 TIMEOUT、不读其残留输出、后模块继续、总退出 1 → 实际假执行与真实子进程（hang 睡 30s、限时 2s）均 `["TIMEOUT", "PASS"]`、退出 1、墙钟 <20s。
- 缺模块：预期缺文件模块 `MISSING_MODULE` 不派生（spawned=False）、其余继续、无失败项时总退出 3 → 实际符合；空临时仓库树跑真实 CLI `--run` 也实测退出 3（4 项 MISSING_MODULE + 3 项 BLOCKED_STATIC）。
- 缺依赖/import 错误：预期子进程摘要 `errors=1, rc=1` 判 `FAIL` 退出 1；另派生 `OSError` 判 `LAUNCH_ERROR` 继续后续且不泄露路径 → 实际两者均通过，文本不含测试植入的假用户名路径。
- 跳过：预期部分跳过/全跳过均 `PARTIAL_SKIP` 而非 PASS，仅受阻/跳过无失败时总退出 3；意外成功 `unexpectedSuccesses>0` 判 `FAIL` → 实际符合。
- 空套件：预期 `testsRun=0` 且 rc=0 判 `EMPTY_SUITE`（非 PASS）退出 3 → 实际符合。
- 无摘要：预期 rc=0 只打印人类 `Ran 20 tests ... OK` 无 JSON 判 `NO_SUMMARY`（非 PASS）退出 3；marker 后坏 JSON 判 `INVALID_SUMMARY` → 实际符合。
- 异常退出：预期 rc=137 / -1073741819 / rc=2 即使附通过摘要也判 `EXIT_NONZERO` 退出 1 → 实际 3 组全符合。
- 摘要不合法：9 种负例（`v=0`、`v=True`、布尔/字符串/浮点/负数计数、缺字段、数组 JSON）→ 预期全 `INVALID_SUMMARY` 退出 3，实际全符合。
- 混合状态码与受阻不派生：预期无类 1 但有类 3 时退出 3、混入类 1 后优先退出 1、固定 7 模块假执行只调用 4 个静态安全模块 → 实际全部符合。

## 实测与模拟的区别

- 真实候选实测：仅第 3、4、5、7 项静态安全候选在 Round 1/2 由探针真实派生子进程执行（每模块独立 Python 进程，真实 unittest TestResult），数字来自两轮实跑。
- 模拟/夹具验证：探针自身的失败、超时、跳过、空套件、坏摘要、混合状态码等反例由注入假 runner 或本测试自写的 4 个合成模块（在 `.tmp/batch-3/005B` 独立临时树）产生，与被测七个候选行为无关；未执行任何 `gate.py` 的 ci/release/tray 或任何候选测试来制造失败（唯一例外是上文单独诊断 `output_pipeline` 那 1 个已知导入失败用例，属于复核真实失败原因，退出码如实为 1）。
- 本机通过 ≠ CI 通过：两轮均在本机含未提交/未跟踪依赖的工作树执行；CI 干净检出、runner 工具链与工作流远端结果本轮完全未验。

## 未验项、剩余风险与阻塞恢复条件

- 未验：GitHub Actions 干净检出运行；`test_output_pipeline` 修导入后在干净 CI 的表现；三个静态受阻模块解除受阻后的运行；多会话并发压测稳定性；真实账号、真实 R2/外网、真实 pan 账号或安装目录均未触碰也未验证。
- 静态受阻恢复条件：`test_queue_regression` 需把 `PanEngineRecoveryTest`（本机因存在未跟踪 `.tools/bin/pan-engine.exe` 而不 skip，会起真实引擎）拆出核心集或隔离禁用真实引擎；`test_core_update_prefs` 需消除 `test_parity127_desktop` 的固定 `runs/<name>` `shutil.rmtree` 与 import 期全局环境改写；`test_fault_injection` 需修复 `public_network_fixture` 顶层导入在根入口不可解析，并隔离 classic owner 固定根与真实 `VideoWindow` 子进程强杀/句柄计数风险。
- `test_output_pipeline` 恢复条件：由测试维护方修复 `test_clip_download` 导入路径（本单未改该测试），并明确 `ffmpeg.exe`/`ffprobe.exe` 供给（当前未跟踪且 `ci.yml` 只 `uv sync` 不跑 `setup.ps1`）。

## 对主控的最小接线建议与回退方法

- 接线建议：仅先把本机两轮通过的 `test_public_network`、`test_r2_mirror`、`test_business_audit_regressions` 作为候选（每轮 41 项），先由主控在独立分支/一次受控 CI 验证干净环境再决定是否加入 `ci.yml`/`release.yml`。优先用独立步骤（或并入 `gate.py` 时新增独立套件而不改现有组语义），保留旧步骤直至新步骤 CI 通过；注意探针按每模块单进程而现有 gate 组内多模块同进程，合并进程前须先验证无 Qt 全局状态串扰。切勿直接照抄本探针退出码语义到 `gate.py`（两者 3 含义不同）。
- 并行全局问题定位（不代修）：开工已有 `docs/NEXT.md`、`docs/README.md` 等 11 个 `M` 文件及大量未跟踪 Android/审计文件属并行工作；最终检查若出现非本单文件告警，按文件路径在下方检查记录中列明归属而不修改。
- 仅回退本人变更的方法（本单绝不执行）：只删除本单 4 个全新文件——`Remove-Item -LiteralPath E:\link\scripts\probe_core_suites.py, E:\link\tests\test_probe_core_suites.py, E:\link\docs\plans\engineering-audit\batch-3\005B-results.md, E:\link\docs\plans\engineering-audit\batch-3\handoff-005B.md`；如需清理本单私有临时记录，仅删 `E:\link\.tmp\batch-3\005B\hashes`（逐路径 `-LiteralPath`，勿对 `.tmp/batch-3` 父目录或共享 `.tmp` 做递归清空，严禁 `git clean -fd` 或 `git checkout --`）。因 4 个文件均为 NEW 且未改任何既有文件，删除后工作树即回到本单开工状态。
