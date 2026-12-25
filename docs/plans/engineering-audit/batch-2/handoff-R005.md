# handoff-R005　让工作流名单检查识别失效命令

- 任务：R005（TASK-005 局部返工）；基线 HEAD：`7349831`（工作树保留前批与并行改动，未动 Git 暂存/提交/回退）；时间：2026-12-24。
- 结论：**离线通过**（仅 Windows 本地名单检查与帮助说明；不是全量验收、CI 远端或发布批准）。
- 范围：仅改 `scripts/gate.py`、`tests/test_gate.py`，新增本交接；临时证据在 `.tmp/batch-2/R005/r005-XXaxNq/`，不入交付。旧交接、工作流、业务源码、依赖未改。

## 文件与哈希（相对仓库根）

| 路径 | 用途 | 改前 SHA-256 | 改后 SHA-256 |
| --- | --- | --- | --- |
| `scripts/gate.py` | 入口；仅帮助说明补充并发与 offscreen 边界 | `b49b93e2c194bebff15f7a0fe12f3d571afbdbc104fcdc8b1e3ee18c3110732b` | `f60ad0db912637a21ce73a99e4fa9d10b4cfc89b0a428cb1d7a352bb768f60ad` |
| `tests/test_gate.py` | 保守工作流解析、独立基线、正反例与隔离小树验收 | `4c11904f69a71635f6cb2474e4185b70da594dba6e5798008fadbde9c6412ddf` | `0d1276cdfc7953683e9687db85975087ed61f17adcf51157b00a16beae49cc01` |
| `docs/plans/engineering-audit/batch-2/handoff-R005.md` | 本交接 | NEW | 免自哈希 |

改前快照：`.tmp/batch-2/R005/r005-XXaxNq/gate.py.before`、`test_gate.py.before`（字节与上表改前哈希一致）。

## 关键改动与符号

- `scripts/gate.py:20-35` 仅模块 docstring（`--help` 来源，diff +14/-5）：入口只对直属 unittest 子进程设置 `QT_QPA_PLATFORM=offscreen`，测试自行显式选平台（如 `tests.test_next_ui_integration` 的 D3D11 `windows` 子进程）不在控制内；`tests.test_tray_coalesce` 按名称重建 `.tmp/tray-coalesce/work/tests`，本入口进程隔离不能消除目录竞争，同一工作树不得并发跑含 tray 套件，未加锁。**执行逻辑未改**。
- `tests/test_gate.py:107-226`：`_parse_unittest_command`、`_skip_indented_block`、`_parse_run_block`、`parse_workflow_unittest_commands`。只做保守结构/行提取：有效 `run:` 键、纯标量命令或精确 `run: |` 块、缩进块范围与离开即停；忽略注释、名称、引号字符串、其他字段和其他块标量；命令须以 `python|python.exe|$py [-B] -m unittest` 开头且参数全为固定 `tests.*` 模块令牌；显式拒绝续行、引号/折叠/修饰块、包装命令、混入 shell 操作、空列表、异常模块与缺失组，错误含行号与原因。不执行/求值 YAML，无新依赖。
- `tests/test_gate.py:33-78`：独立工作流基线 `_WORKFLOW_CI_GROUPS` / `_WORKFLOW_RELEASE_GROUPS`，直接来自真实 YAML，不取自 gate 常量；测试 `:355` 核对 CI `[4,3,1,7]`=15、Release `[5,3,1,7]`=16，顺序一致、差异仅 `tests.test_installer_ui`，并核对 gate 名单一致。
- 保留原 24 项；新增 13 项共 37 项。新增覆盖 LF/CRLF、注释副本/空行、整组缺失、整行注释/保留 run 键注释、移到 name/注释/其他块、echo/Write-Output、附加伪命令、额外有效组、未知续行、空列表/异常模块、混入 shell/新写法，以及隔离合成小树。夹具根 `TMP_BASE` 改为 `.tmp/batch-2/R005`（`:22`）。

## 反例实测（合成变体，非真实工作流改动）

- 内存中分别变换真实 `ci.yml`/`release.yml`，用改前快照运行“解析+完整名单比对”：10/10 **错误放行**。变换各 5 种：整行注释托盘命令、保留 run 键只注释命令、echo、Write-Output、删除执行行把完整命令留在 name（CI）或注释（Release）。证据：`.tmp/batch-2/R005/r005-XXaxNq/repro2-before.txt`。
- 同一脚本对修后文件：10/10 拒绝且无放行。echo/Write-Output 4 例解析器报 `line 88/119: unrecognized unittest command start`；注释/移位 6 例解析为 3 组，比对报 `group count changed ... expected 4 ... found 3`。证据：`repro2-after.txt`。可复跑：`.venv\Scripts\python.exe -B .tmp\batch-2\R005\r005-XXaxNq\repro2.py tests\test_gate.py .tmp\batch-2\R005\r005-XXaxNq\repro2-rerun.txt`（改前用 `old_tree/tests/test_gate.py` 与 `old_tree/scripts/gate.py` 快照副本）。

## 验收结果（真实测试 / 预览 / 合成验收分开）

| 检查 | 命令（仓库根） | 预期 | 实际 / 退出码 / 耗时 | 状态 |
| --- | --- | --- | --- | --- |
| 门禁自测（真实测试 runner + 模拟子进程用例 + 合成小树真实子进程） | `.\.venv\Scripts\python.exe -B -m unittest tests.test_gate -v` | 37 项通过、退出 0 | 37 tests OK（报告 1.497s），exit 0，1700ms | PASS |
| CI 预览（静态预览，零子进程） | `.\.venv\Scripts\python.exe -B scripts\gate.py --suite ci --dry-run` | 4 组 15 模块，退出 0 | 4 组 15 模块，0 subprocesses，exit 0，140ms | PASS |
| Release 预览（静态预览，零子进程） | `.\.venv\Scripts\python.exe -B scripts\gate.py --suite release --dry-run` | 4 组 16 模块含 installer_ui，退出 0 | 4 组 16 模块，0 subprocesses，exit 0，141ms | PASS |
| 非法套件（真实进程） | `.\.venv\Scripts\python.exe -B scripts\gate.py --suite invalid` | 用法错误、退出 2 | unknown suite + usage，exit 2，136ms | PASS |

- 隔离合成小树（`tests/test_gate.py:1286` `IsolatedTreeTests`，可用 `... -B -m unittest tests.test_gate.IsolatedTreeTests -v` 复跑）：在带空格临时目录复制 `gate.py`，按解析出的名单生成 16 个无业务依赖占位模块（导入写标记文件）。ci/release 成功均 4 组（15/16 模块，exit 0，执行标记齐全）；core-ui 第二组故意失败时外层 exit 1 且 tray/parity 标 `NOT_RUN`、无其执行标记；缺 `tests/test_next_ui_motion.py` 时外层 exit 3、stdout 空、标记目录为空（无测试启动）。**合成验收，仅证明进程调度与退出码，不证明业务测试通过**。
- 未运行：真实 `--suite ci` / `--suite release` 整套、`--suite tray`（本轮 gate 执行逻辑未改，故不单独跑）、GitHub Actions、安装/构建/发布、网络/账号/设备。未验证：真实 CI runner 条件、D3D11 显式 windows 测试、并行工作树外行为；无阻塞。

## 支持的语法边界与后续复核

- 仅支持当前形式：步骤下 `run:` 单行纯标量 `python -m unittest <模块...>`（可 `python.exe`/`-B`），或精确 `run: |` 块内 `& $py -m unittest <模块...>` 行；可含 LF/CRLF、空白行、块内独立注释行、命令后 shell 注释。只接受 `tests\.[a-z0-9_]+` 固定模块令牌。
- 不识别或不计数：`- run:` 同行列表写法、`run: >`/`|-` 等其他块样式、带引号 run 标量、空 run 值、反斜杠/反引号续行、`uv`/echo/Write-Output/`&&`/`;` 包装或混入、空模块列表、异常模块；命令只出现在 name/注释/其他字段/其他块标量中不算组，导致名单缺失或比对失败。不判断 Actions 的条件、矩阵、shell 与表达式求值。
- CI 后续接入前需复核：真实工作流若改为调用 `gate.py --suite ci/release`，应同步把“工作流模块名单”测试改为断言调用入口且不再重复名单（保留独立基线与少项/错组反例）；确认真实 Windows runner 下环境/字体与托盘串行约束，以及退出码契约。

## 收尾检查与回退（先写草稿后逐条实测）

| 检查 | 预期 | 实际 / 退出码 / 耗时 | 状态 |
| --- | --- | --- | --- |
| `.\.venv\Scripts\python.exe -B scripts\scan_leaks.py` | 0 issues、退出 0 | `scan_leaks: 0 issues`，exit 0，732ms | PASS（静态） |
| `.\scripts\workspace_audit.ps1` | 检查完成、退出 0 | `105 documents checked, 0 issues`，exit 0，5798ms | PASS（静态） |
| `git diff --check` | 无输出、退出 0 | 无 diff 空白错误（stderr 仅既有文档 LF/CRLF 提醒），exit 0，128ms | PASS（静态） |
| `git status --short --untracked-files=all` | 仅白名单新增与既有/并行改动 | exit 0，110ms；本单 3 新增可见；其余为既有文档及并行会话新增（含 `handoff-TASK-007A.md`、`check_share_routing_contract.py` 等），未改未依赖 | PASS（静态） |
| 本单文件 UTF-8/尾空白/语法/链接/脱敏（虚拟环境独立核对） | 通过 | 3 文件 UTF-8 无 BOM、0 尾空白、两 `.py` 编译通过；交接 58 行、无本地用户路径/失效链接；`gate.py` AST 仅 docstring 变化；原 24 测试方法名均保留；exit 0，162ms | PASS（静态） |

- 回退办法（未执行）：仅用改前快照恢复 `scripts/gate.py` 与 `tests/test_gate.py`，删除本交接与 `.tmp/batch-2/R005/r005-XXaxNq/`；不触碰其他任务文件、不执行 Git 回退。临时目录可留作复核，清理只删本单随机子目录。
- 重点复核风险：1) 解析器是有意保守的文本结构提取而非完整 YAML/Actions 解释器，合法但新的 YAML 写法会被拒绝/导致比对失败，需与工作流同步维护；2) 合成小树只验证进程隔离与退出码，真实托盘/业务套件与 CI runner 仍未在本轮重跑。
