# handoff-FIX-R005　修正工作流命令位置误判

- 任务：FIX-R005（R005 局部返工）；基线 HEAD：`7349831460df991b769a8d0bcbab0643299b51ed`（`7349831`）；时间：2026-12-24。
- 结论：**离线通过**（仅本地工作流解析与回归测试；不改变 `gate.py` 执行逻辑、真实工作流、模块名单、业务或依赖）。
- 写入范围：`tests/test_gate.py`（改）、`docs/plans/engineering-audit/batch-2/handoff-FIX-R005.md`（新增）；临时文件仅 `.tmp/batch-2/FIX-R005/`，不入交付。未改 `scripts/gate.py`、YAML、其他测试或依赖。

## 文件与哈希（原始字节）

| 路径 | 改前 SHA-256 | 改后 SHA-256 |
| --- | --- | --- |
| `tests/test_gate.py` | `0d1276cdfc7953683e9687db85975087ed61f17adcf51157b00a16beae49cc01` | `fa83e39ceb076a9965ef02253129d32fd80e986f4e6b9b7c3e2593e9a921d9c4` |
| `docs/plans/engineering-audit/batch-2/handoff-FIX-R005.md` | NEW | 免自哈希 |

- 改前快照：`.tmp/batch-2/FIX-R005/baseline/test_gate.py.before`；`scripts/gate.py`（`f60ad0db...60ad`）、`ci.yml`（`02ccaa99...687`）、`release.yml`（`974891c4...398`）核对未变。
- `tests/test_gate.py` 当前为未跟踪文件，`git diff` / `git diff --check` 不包含它；改前改后以快照 SHA-256 与独立检查为准。

## 关键改动与行号

- `tests/test_gate.py:86-90`：`_UNITTEST_COMMAND` 保留 `python`/`python.exe` 及 `& $py`，变量形式必须有调用运算符 `&`；裸 `$py` 拒绝。
- `tests/test_gate.py:148-219`：`_scan_powershell_line` 按引号状态跳过普通字符串，识别并跳过 PowerShell 块注释 `<# ... #>` 与多行 here-string `@'...'@`/`@\"...\"@`，不误伤现有 `@(...)`、普通字符串与独立注释。
- `tests/test_gate.py:221-294`：`_parse_run_block` 在 `run: |` 块内忽略字符串/注释中的伪命令；未闭合 here-string 或块注释按起始行拒绝；离开块重置状态。
- `tests/test_gate.py:296-487`：新增 `_handle_step_property`、`_parse_step_block`、`_parse_steps_block`、`_parse_job_block`、`_parse_jobs_block`；仅把 `jobs` 下 `steps` 列表步骤的直接属性缩进上的 `run` 当作命令，跳过 `env`、`with`、其他块标量及其子级伪 `run`，离开步骤/块重置状态，不靠固定行号、文件名或托盘模块名判断。
- `tests/test_gate.py:489-518`：`parse_workflow_unittest_commands` 改为结构化入口，保留原有注释/引号/续行/非法模块等拒绝规则与文档说明。
- `tests/test_gate.py:1198-1307`：新增 4 个测试方法（原 37 项保留，共 41 项），每例用真实工作流内存副本仅替换唯一托盘行并断言替换次数 1，逐例单独调用解析与名单比对，覆盖 LF/CRLF。

## 逐例修前/修后实测（合成内存变体，未改真实 YAML；LF/CRLF 结果一致）

CI 第 88 行、Release 第 119 行为唯一托盘命令所在行；修前/修后由 `.tmp/batch-2/FIX-R005/verify_cases.py` 实测：

| 用例 | 修前实际 | 修后实际 |
| --- | --- | --- |
| CI 托盘行换成 `run: echo noop` + `env.run` | 解析 4 组，比对错误放行 | 解析 3 组，比对报缺组（expected 4, found 3） |
| CI 保留真实命令并追加同 `env.run`（正例） | 解析 5 组，比对失败 | 解析 4 组，比对通过（仅 15 模块） |
| Release 单引号 here-string 包裹托盘命令 | 解析 4 组，错误放行 | 解析 3 组，比对报缺组 |
| Release 双引号 here-string 包裹托盘命令 | 解析 4 组，错误放行 | 解析 3 组，比对报缺组 |
| Release 块注释 `<# ... #>` 包裹托盘命令 | 解析 4 组，错误放行 | 解析 3 组，比对报缺组 |
| Release 未闭合单引号 here-string | 解析 4 组，错误放行 | 拒绝：第 119 行 unterminated PowerShell here-string |
| Release 未闭合双引号 here-string | 解析 4 组，错误放行 | 拒绝：第 119 行 unterminated PowerShell here-string |
| Release 未闭合块注释 | 解析 4 组，错误放行 | 拒绝：第 119 行 unterminated PowerShell block comment |
| Release 删除 `& ` 后裸 `$py -m unittest` | 解析 4 组，错误放行 | 拒绝：第 119 行 unrecognized unittest command start |

- 新增测试修前先红：4 个新测试在 LF/CRLF 下共 18 个子用例失败（均为显式断言失败或未抛预期异常，未用任意异常代替通过）；修后全部通过。
- 保守拒绝的语法：裸变量 `$py ...`（无 `&`）；未闭合 `@'`/`@"` here-string 与 `<#` 块注释（含起始行号）；沿用原规则拒绝带引号 `run` 值、非精确 `run: |` 块标量、续行、空/异常模块、echo/Write-Output/混合 shell 包装。支持现有 `@(...)`、普通字符串与独立注释；不执行或求值 YAML/shell。

## 验收与复跑

| 检查 | 命令（仓库根） | 预期 | 实际 / 退出码 / 耗时 | 状态 |
| --- | --- | --- | --- | --- |
| 门禁回归（真实测试 + 合成反例 + 隔离小树） | `.\.venv\Scripts\python.exe -B -m unittest tests.test_gate -v` | 41 项通过，退出 0 | 41 tests OK（报告 1.448s），exit 0，约 1637ms | PASS |
| CI 预览（零子进程） | `.\.venv\Scripts\python.exe -B scripts\gate.py --suite ci --dry-run` | 4 组 15 模块，退出 0 | 4 组 15 模块，0 subprocesses，exit 0，约 125ms | PASS |
| Release 预览（零子进程） | `.\.venv\Scripts\python.exe -B scripts\gate.py --suite release --dry-run` | 4 组 16 模块，退出 0 | 4 组 16 模块，0 subprocesses，exit 0，约 122ms | PASS |
| 非法套件 | `.\.venv\Scripts\python.exe -B scripts\gate.py --suite invalid` | 用法错误，退出 2 | unknown suite + usage，exit 2，约 123ms | PASS |

- 复核脚本：`.\.venv\Scripts\python.exe -B .tmp\batch-2\FIX-R005\verify_cases.py`（改前/改后快照对 9 例 × LF/CRLF 输出解析与比对结果）。
- 未运行：真实整套 `--suite ci` / `--suite release` / `--suite tray`、GitHub Actions、安装/构建/发布、联网或真实账号；未验证 Actions 条件、矩阵或任意 PowerShell 控制流。无阻塞。

## 收尾检查与回退（先写草稿后实测）

| 检查 | 预期 | 实际 / 退出码 / 耗时 | 状态 |
| --- | --- | --- | --- |
| `.\.venv\Scripts\python.exe -B scripts\scan_leaks.py` | 0 issues、退出 0 | `scan_leaks: 0 issues`，exit 0，547ms | PASS（静态） |
| `.\scripts\workspace_audit.ps1` | 检查完成、退出 0 | `112 documents checked, 0 issues`，exit 0，4985ms | PASS（静态） |
| `git diff --check` | 无输出、退出 0 | 退出 0，111ms；仅既有文档的 LF/CRLF 提醒，无空白错误；未含未跟踪测试文件 | PASS（静态） |
| `git status --short --untracked-files=all` | 仅记录白名单/既有改动 | exit 0，97ms；本单新增交接可见，测试文件为既有未跟踪；并行会话新增 `handoff-FIX-R012.md` 等仅记录未代改 | PASS（静态） |
| 本单文件 UTF-8、尾空白、冲突标记、脱敏与快照（虚拟环境独立脚本） | 通过 | 2 文件 UTF-8 无 BOM、0 尾空白、0 冲突标记、无个人路径/凭据；测试 41 方法且原 37 项全保留；交接 68 行；7 个只读文件哈希未变；exit 0，161ms | PASS（静态） |

- 回退办法（未执行）：仅用 `.tmp/batch-2/FIX-R005/baseline/test_gate.py.before` 恢复 `tests/test_gate.py`，删除本新增交接与 `.tmp/batch-2/FIX-R005/`；不触碰其他任务文件、不改 Git 暂存/提交/工作树回退。
- 风险：解析器仍是保守 YAML/文本结构提取，不完整解释 YAML、Actions 或 shell；合法但超出当前支持范围的新工作流写法会被拒绝或导致缺组，需随真实工作流同步维护。并行会话新增文件（如 `handoff-FIX-R012.md`）仅记录，不代改。
