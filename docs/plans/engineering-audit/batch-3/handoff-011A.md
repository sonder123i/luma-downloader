# 011A 交接　分享解析性能测量工具（TASK-011）

- 编号：batch-3 / 011A（对应 TASK-011）；独立实施，未派生代理。
- 基线：`main@7349831`，`git rev-parse HEAD` 前后均为 `7349831460df991b769a8d0bcbab0643299b51ed`，直接读含大量未提交改动的工作树；未暂存/提交/切分支/还原/清理，未联网或访问真实服务。
- 独占白名单：仅新增下表 4 个文件；临时输出仅在 `.tmp/batch-3/011A/run-011a/`（及单测自管理的 `.tmp/batch-3/011A/ut-*` 临时子目录，用完自删），未清空任何共享目录。

## 独占文件（均 NEW，改前不存在）及 SHA-256

| 路径 | 状态 | 最终 SHA-256 |
| --- | --- | --- |
| `scripts/bench_share_routing.py` | NEW | `992b19236454af8ecfc0a7881d5d0d5947c2159d31fa6f2fa0cffea1043d4aeb` |
| `tests/test_bench_share_routing.py` | NEW | `332aeb2a6c90960dbf8bba3b0d6ac7b575f60b85d62ead89a0c991727e985ed9` |
| `docs/plans/engineering-audit/batch-3/011A-results.md` | NEW | `e87e0449460146de59ae350bc6c5c5617f805f317c879efdeab39ebf4cac11be` |
| `docs/plans/engineering-audit/batch-3/handoff-011A.md` | NEW | 交接自身免哈希 |

## 关键只读输入 SHA-256（前 → 后，全部一致未变）

| 文件 | 开工与收尾相同 SHA-256 |
| --- | --- |
| `tests/test_share_routing_contract.py` | `029eb433c871a8f2df5bda5b594683bb26a94503345968a525512ab57b4bb970` |
| `tests/fixtures/contracts/share-routing-v1.json` | `da8c46374a6261fa81d06681eb219806f58ee07f9f9483d8e11511fc267c548b` |
| `link_downloader/link_input.py` | `419384dc5e3876c2b16d02b61e5b1da936fd11d8fe20ba6696b2d71874cfa0cd` |
| `docs/NEXT.md` | `ac9b4427adcf39faf4f1d37be5a64fcaef7cea5cde1f4b206c10867bb8c7511b` |
| `docs/plans/engineering-audit/batch-3/README.md` / `011A.md` | `e54e15972f38bb59ec7fdb892449a225bdddc713fa144715c405e2bc67342bfa` / `8a378dd50145c0896fc42d7901d1be0648ec85dd417dcb3cbd5cac7a8c96f30a` |

## 核心符号与行号

- 脚本：`BenchError` `scripts/bench_share_routing.py:45`；`validate_params`:82；`load_contract_module`:89；`load_fixture`:107；`check_correctness`:128；`build_workloads`:151；`median`:159；`nearest_rank`（nearest-rank 整数算法）:170；`summarize_samples`:181；`run_benchmark`（可注入 `clock`/`parse_fn`）:200；`build_report`:236；`main`（可注入 `stdout`/`stderr` 等）:297。
- 测试：`tests/test_bench_share_routing.py:25`（FakeClock）、`:47`（SpyParser）；测试类起始于 `:64`（参数/中位数/p95）、`:110`（换行一致性/预热与轮次）、`:170`（正确性门禁）、`:246`（错误夹具/异常/参数反例）、`:328`（schema 与脱敏）。
- 复用既有符号：`link_downloader/link_input.py:131` `parse_with_bt`；`tests/test_share_routing_contract.py:120` `validate_vector`、`:166` `normalize_windows`、`:183` `compare_rows`、`:196` `run_windows_case`。

## 命令与真实退出码、耗时（PowerShell 逐条记录）

| 命令（根目录） | 真实退出码 | 耗时 | 结果/受阻原因 |
| --- | --- | --- | --- |
| `.\.venv\Scripts\python.exe -B -m unittest tests.test_share_routing_contract -v` | 0 | 0.256s（进程） | 4 tests OK（原契约先跑） |
| 同上但仅 `tests.test_bench_share_routing -v`（实现前红测） | 1 | 0.095s（进程） | 预期失败：ModuleNotFoundError，无脚本 |
| `.\.venv\Scripts\python.exe -B -m unittest tests.test_share_routing_contract tests.test_bench_share_routing -v` | 0 | 0.311s（进程） | Ran 20 tests OK（4 契约 + 16 新增，unittest 内 0.178s） |
| `.\.venv\Scripts\python.exe -B scripts/bench_share_routing.py --warmup 5 --rounds 50 --json`（实测 1 / 2） | 0 / 0 | 0.3389s / 0.3110s | stderr 均 0 B，JSON 写 stdout 由调用方重定向存档 |
| 真实子进程负例 `--warmup -1` / `--rounds 0` / `--rounds abc`（均加 `--json`） | 1 / 1 / 1 | 约 0.06–0.09s | stdout 均 0 B；stderr 仅 `field=warmup error=out_of_range` / `field=rounds error=out_of_range` / `field=arguments error=invalid_argument` |
| `.\.venv\Scripts\python.exe -B scripts\scan_leaks.py` | 0 | 0.624s | `scan_leaks: 0 issues`（含 scripts/ 与 docs/ 新文件） |
| `.\scripts\workspace_audit.ps1` | 0 | 6.238s | `121 documents checked, 0 issues`（`.tmp` 有 87 skipped，来自并行任务目录） |
| `git diff --check` | 0 | 0.099s | 无空白错误；仅 8 行既有改动文件的 LF→CRLF 提示 |
| `git status --short --untracked-files=all` | 0 | 0.076s | 共 101 项；本单仅新增白名单 4 路径，无越界写入 |
| 项目 Python 独立静态检查 4 个新增文件（`.tmp/batch-3/011A/run-011a/selfcheck.py`） | 0 | 0.098s | 4 文件 UTF-8 无 BOM、无行尾空白、无冲突标记、无本地用户路径，py AST+compile 通过，相对链接有效，交接 66 行（≤90） |

## 反例预期与实际（详见 011A-results.md 完整表）

- 参数边界：函数层 `validate_params` 与 `run_benchmark` 对 warmup `-1`/`101`/`True`/浮点/字符串、rounds `0`/负/`1001`/布尔均抛 `BenchError`（field=warmup/rounds），实际全部命中。
- 换行一致与正确性：真实 15 例 LF+CRLF 共 30 次 `run_windows_case` 全返回 None；仅 CRLF 失败或非 None（含 `0`）均判失败；篡改 `expected[0].line` 走 `main` 实际 rc=1、stdout 空、压测 spy 0 次调用、stderr 含 `field=line` 不含 URL。
- 异常与脱敏：正确性 `run_case` 抛含私密 URL 异常、返回伪造含 URL 串、压测 `parse_fn` 在预热第 1 次/采样第 20 次抛含 token 异常——全部 rc=1（函数层抛 `BenchError`），stdout 无报告，stderr 无 URL、token、`Traceback`。坏 JSON、`version=2`、缺失文件均 rc=1 且 stdout 空。
- 变异抽查：将 `nearest_rank` 临时替换为 `max`，p95 测试如期失败（failures=1）。

## 实测与模拟的区别、未验项、阻塞与恢复

- 模拟（逻辑单测）：用 FakeClock/SpyParser 验证预热不占时钟、每轮每换行调用次数、LF/CRLF 字符串一一对应、奇偶中位数、n=1/2/20/100 的 nearest-rank p95、schema 与脱敏；不使用真实毫秒阈值。
- 实测（开发机真实子进程）：2 次真实解析 50 轮均通过。LF median `1003650`→`1023100` ns（+1.94%），CRLF median `1011900`→`1029850` ns（+1.77%）；CRLF p95 相对差 -8.83%。并行进程（Orca、msedgewebview2、magpie 等）噪声明显，仅为开发机微基准，不能推算 UI 帧率、Android 性能或设 CI/放行阈值。
- 未验项：未在干净检出（未跟踪依赖未入库）复跑；未测大批量长文本/其它提取码分支；未做 Android/UI/下载性能或功耗验证；未接入 CI 或公共入口。
- 越界/未跟踪依赖（不代修）：`tests/test_share_routing_contract.py` 与 `tests/fixtures/contracts/share-routing-v1.json` 当前未被 git 跟踪（前批 TASK-007A 产物）。本单直接依赖它们，脚本按仓库内固定路径加载契约模块，未把外部任意文件当夹具。
- 阻塞与恢复条件：本机离线验收无阻塞。若在干净检出复跑失败，恢复条件为主控先将上述两个未跟踪依赖与本单文件一并纳入版本控制；若并行批次改写契约夹具或 `link_input.py` 导致哈希变化，先重跑契约确认正确性再重测性能。

## 对主控的接线建议与仅回退本人变更的方法（不执行）

- 接线建议：主控核对 4 个文件哈希与上述只读输入哈希后，先确认 TASK-007A 两个未跟踪依赖已纳入版本控制；需要离线复核时从根目录运行联合 unittest 命令及 `--json` 基准命令即可。无需改公共入口，脚本默认离线、低负载、单线程；任何报告数值均不得配置为 CI 硬阈值。
- 并行全局差异：HEAD 保持 `7349831...`；关键只读输入哈希前后全一致。相对开工 `git status`，并行会话新增了 `.github/workflows/android-jvm.yml`、`scripts/audit_worker_dispatch.py`、`tests/fixtures/worker-dispatch-v1.json`、`tests/test_android_jvm_workflow.py`、`tests/test_probe_core_suites.py`（003B/010A/005B 相关）及 `docs/plans/engineering-audit/` 下若干文档，与本单 4 个文件零重叠；未代修任何他人问题。
- 仅回退本单变更（方法说明，未执行）：仅删除本单新增的上述 4 个文件，并仅删除本单临时子目录 `.tmp/batch-3/011A/run-011a/`；不执行 `git checkout`/`git clean`/`git reset`，不触碰任何既有脏项或他人文件。
