# 011A 分享解析 Python 微基准结果（TASK-011）

- 任务：011A（TASK-011）Windows 分享解析性能测量工具；仅测 `link_downloader.link_input.parse_with_bt`。
- 基线：`main@7349831`（`7349831460df991b769a8d0bcbab0643299b51ed`）加工作树既有未提交改动，直接读工作树。
- 环境：开发机 Windows、AMD64、CPython 3.12.16（项目 `.venv`），单进程单线程，未改电源或系统设置，未联网、未访问剪贴板/个人历史/真实分享链接。
- **边界声明**：本结果仅为开发机 Python 解析器微基准（模拟合成输入、非生产流量），**不能**据此推算 UI 帧率、QML 卡顿、Android（Java/Kotlin）解析或下载性能，**不能**用作 CI 阈值或发布放行阈值。

## 测量方法

- 输入：固定本地合成夹具 `tests/fixtures/contracts/share-routing-v1.json`（`version=1`，15 个用例），SHA-256 `da8c46374a6261fa81d06681eb219806f58ee07f9f9483d8e11511fc267c548b`。CLI 不接受外部夹具路径，防止把第三方输入当作本地夹具。
- 复用：契约 `validate_vector` 校验结构，`run_windows_case`（内部用 `normalize_windows` 与 `compare_rows`）做正确性门禁。
- 前置正确性门禁：计时前对全部 15 例分别跑 LF（`\n`）与 CRLF（`\r\n`）共 30 次；`run_windows_case` 返回 `None` 才通过（逐项比较行数、顺序、行号及全部字段）；任一失败或异常立即退出 1，stdout 为空，stderr 只输出经白名单正则过滤的 `case/index/field/error` 安全字段，绝不生成性能报告。
- 计时区间：`time.perf_counter_ns`。文件读取、JSON 解析、导入（含预加载 `torrent_input` 子模块）、样本换行拼接、归一化、正确性校验、日志与 JSON 序列化/写出全部在计时区间外。
- 轮次与统计：预先构造 LF 与 CRLF 两组字符串工作负载；每次预热轮与采样轮各对 LF 全量（15 次 `parse_with_bt`）与 CRLF 全量（15 次）各计时一次，分开统计。默认 `--warmup 5 --rounds 50`（参数范围：warmup 0–100，rounds 1–1000）。报告单位 `ns`，`valid_samples=50` 为每种换行的有效每轮耗时样本数，`calls_per_round=15` 为每轮每种换行的解析调用数。
- 分位数：`median` 对排序样本取中位（偶数个取两中值均值）；`p95` 明确采用 **nearest-rank**，整数精确计算 `rank=max(1, ceil(95*n/100))`（`p95_method="nearest-rank"`），报告键为 `min/median/p95/max`。
- 脱敏：JSON 与文本摘要不含原始输入、URL、提取码、绝对路径、用户名、机器名或环境变量；只输出解释器版本、实现、`platform.system()`、`platform.machine()`（架构）等非个人字段。导入本模块不会执行压测（仅 `__main__` 调 `main`）。

## 测试与反例验证

- 修前失败验证：仅存在测试文件、尚未实现脚本时运行 `tests.test_bench_share_routing`，真实退出码 `1`（`ModuleNotFoundError`，0.095s）；原契约先行运行 4/4 通过（rc=0，0.256s）。
- 修后联合测试：`tests.test_share_routing_contract`（4 项）+ `tests.test_bench_share_routing`（16 项）共 20 项全部 OK（rc=0，unittest 内 0.178s，进程墙钟 0.311s）。中途曾因本单测试假时钟漏配刻度失败 1 项（rc=1，0.307s），修正测试脚本时间戳后全过，未改弱断言。
- 变异敏感性：临时将 `nearest_rank` 变异为 `max` 后运行对应测试，测试如期失败（failures=1），证明 p95 断言能区分 nearest-rank 与最大值。

| 反例 | 预期 | 实际 |
| --- | --- | --- |
| 篡改 `expected[0].line` | rc=1，stdout 空，不启动压测，stderr 仅含安全字段 | rc=1，stdout 0 B，`spy` 压测调用 0 次，stderr 含 `field=line error=mismatch` |
| CRLF 单用例失败或 `run_case` 返回非 None（含 `0`） | 判失败抛 `BenchError`，LF 先于 CRLF | 符合；LF/CRLF 调用顺序已断言 |
| `run_case` 抛含私密 URL 的异常或返回伪造含 URL 的错误串 | 不泄露 URL/异常文本 | stderr 仅安全 `case/field/error`，URL 子串均不存在 |
| 压测函数在预热第 1 次或测量第 20 次抛异常 | rc=1，无部分报告，无 Traceback 与私密串 | 两种位置均 rc=1、stdout 空、无 `private.example`/`Token123`/`Traceback` |
| 坏 JSON、`version=2`、夹具文件不存在 | rc=1，stdout 空，不回显原始内容 | 全部 rc=1；分别报 `field=fixture` / `field=version`（`unsupported_version`）/ `field=fixture`（`read_failed`） |
| 参数越界或类型错误（warmup `-1`/`101`/`True`/浮点/字符串；rounds `0`/负数/`1001`/布尔等） | 函数与 CLI 均拒绝 | `validate_params` 与 CLI 均退出 1；CLI 不回显非法原始值（如 `abc-secret-value`） |
| 真实子进程 `--warmup -1` / `--rounds 0` / `--rounds abc` | rc=1，stdout 0 B | 三者均 rc=1、stdout 0 B；stderr 分别为 `field=warmup error=out_of_range`、`field=rounds error=out_of_range`、`field=arguments error=invalid_argument` |

## 两次真实实测与相对差异

命令（从根目录运行，stdout 由调用方重定向到本单临时目录）：

`.\.venv\Scripts\python.exe -B scripts/bench_share_routing.py --warmup 5 --rounds 50 --json`

| 项目 | 第 1 次（run1） | 第 2 次（run2） | 相对差异 (run2-run1)/run1 |
| --- | --- | --- | --- |
| 退出码 / stderr 字节数 | 0 / 0 B | 0 / 0 B | — |
| 进程墙钟耗时 | 0.3389 s | 0.3110 s | -8.23% |
| LF min / max（ns） | 968900 / 1593400 | 983200 / 1629700 | +1.48% / +2.28% |
| LF median / p95（ns） | 1003650 / 1254200 | 1023100 / 1314200 | +1.94% / +4.78% |
| CRLF min / max（ns） | 983200 / 1554700 | 995000 / 1655300 | +1.20% / +6.47% |
| CRLF median / p95（ns） | 1011900 / 1314100 | 1029850 / 1198000 | +1.77% / -8.83% |

- 两次报告共同元数据：`schema_version=1`、`python_version=3.12.16`、`python_implementation=CPython`、`platform_system=Windows`、`platform_architecture=AMD64`、`fixture_sha256=da8c46374a6261fa81d06681eb219806f58ee07f9f9483d8e11511fc267c548b`、`case_count=15`、`calls_per_round=15`、`valid_samples=50`、`unit="ns"`、`p95_method="nearest-rank"`。JSON 字段名：`min/median/p95/max` 位于 `line_endings.lf` 与 `line_endings.crlf` 下，单位均为 ns（每轮 15 个样本总耗时）。
- 并行任务噪声：本机同时有其他并行会话与后台进程（Orca、msedgewebview2、magpie 等）运行；实测前总 CPU 占用快照 8.8%，实测后 14.7%。中位数两次偏差约 +1.77%～+1.94%，但尾部 `p95`/`max` 出现 -8.83%～+6.47% 波动，符合共享开发机并行调度的预期，再次说明本数据只作解析器相对基线参考，不设固定毫秒阈值、不作 CI 门禁。
- 原始存档（仅本机临时核对用，不入库）：`.tmp/batch-3/011A/run-011a/run1.json`、`run2.json`。

## 依赖与工作树说明

- `tests/test_share_routing_contract.py` 与 `tests/fixtures/contracts/share-routing-v1.json` 当前在 git 中为**未跟踪文件**（前批 TASK-007A 新增），本单脚本通过仓库内绝对定位的固定路径加载契约文件并在导入前把仓库根加入 `sys.path`。因此本结果属于当前未提交工作树证据，不能直接代表干净检出可复跑；主控接线前需确认这两个文件及 `tests/test_bench_share_routing.py` 一并纳入版本控制。
