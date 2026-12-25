# handoff-005　Windows 本地测试套件入口

- 任务：TASK-005（第一批明确范围：本地统一 unittest 入口）；基线 HEAD：`7349831`（未切换/重置分支）。
- 时间：2026-12-24；结论：**离线通过**（实现、自测、真实 tray 冒烟与检查完成；不是全量验收或发布批准）。
- 范围：仅新增 `scripts/gate.py`、`tests/test_gate.py` 与本交接；不改工作流、CONTRIBUTING、业务源码、依赖、CI 或其他任务文件。

## 文件与哈希（相对仓库根）

| 路径 | 用途 | 改前 SHA-256 | 改后 SHA-256 |
| --- | --- | --- | --- |
| `scripts/gate.py` | 固定套件入口、预览、独立子进程运行、分层退出码 | NEW | `b49b93e2c194bebff15f7a0fe12f3d571afbdbc104fcdc8b1e3ee18c3110732b` |
| `tests/test_gate.py` | 工作流映射、CLI、dry-run、失败/中断/环境隔离自测 | NEW | `4c11904f69a71635f6cb2474e4185b70da594dba6e5798008fadbde9c6412ddf` |
| `docs/plans/engineering-audit/batch-1/handoff-005.md` | 本交接 | NEW | 免自哈希 |

- 临时输出仅用 `.tmp/batch-1/005/` 随机子目录，测试已清理（当前空目录，不入交付）。
- 本单仅新增上表三个白名单文件。基线已有 `docs/NEXT.md`、`docs/README.md` 改动；检查期间另有其他会话的 `ROADMAP.md`、`docs/LINK-HANDOFF.md`、`docs/MASTER-PLAN.md`、`docs/PROJECT-STATE.md`、`android/tests/run_jvm.py`、`handoff-008.md` 等变更，均非本单修改，未编辑、未依赖。

## 关键行为、接口与取舍

- 唯一有序固定清单 `GROUP_SPECS`（`scripts/gate.py:81`）：`installer` / `core-ui` / `tray` / `parity`；共享模块复用，Release 增量用 `release_extra` 明确插在 `tests.test_inno_setup` 后（`tests.test_installer_ui`）。`build_plan`（`:201`）只从该清单生成。
- 固定 CLI `parse_args`（`:150`）：支持 `--help`、`--list`、`--suite {ci,release,tray} [--dry-run]`；无参数、未知/重复/组合错误及自由路径/透传参数均返回 2 并打印用法。`--suite release` 只调用 unittest，不含构建/发布逻辑。
- 退出码：0 成功或预览；1 测试/执行失败、启动异常或中断；2 参数错误；3 确认缺少运行前提（`missing_prerequisites` `:224` 检查组内 `tests/test_*.py` 存在）。
- 子进程（`run_suite` `:295`）：每组独立 `subprocess.run([sys.executable, "-B", "-m", "unittest", *modules], cwd=ROOT, env=副本, shell=False, check=False)`；`child_environment`（`:236`）强制 `QT_QPA_PLATFORM=offscreen`、`PYTHONDONTWRITEBYTECODE=1`，保留已有 `QT_QPA_FONTDIR`，缺省 `C:\Windows\Fonts`；父环境不被修改。
- 输出与失败：逐组显示组名、命令、耗时、`RESULT ... PASS/FAIL (exit_code=N)` 与原始子进程退出码；失败即停，剩余组标 `NOT_RUN`；`KeyboardInterrupt` 单独标 `INTERRUPTED` 并返回 1。继承子进程原始 unittest 输出与跳过汇总，不聚合单例统计，并注明仅报告进程级结果。dry-run（`print_dry_run` `:262`）显示按进程拆分的完整模块清单、零子进程，不标 PASS。
- 映射测试（`tests/test_gate.py:37`、`:57`、`:133`）：只按文本行提取真实 `ci.yml`/`release.yml` 的 `-m unittest` 命令，无 YAML 依赖；比对实际组数与顺序、子进程边界。CI 4 组 `[4,3,1,7]` 共 15 模块；Release 4 组 `[5,3,1,7]` 共 16 模块，差异仅 `tests.test_installer_ui`。含少一项与错组的合成反例（不改真实工作流）。
- 依赖边界：不依赖其他三单；不导入、探测或启动 Android 入口；未改 `docs/NEXT.md` / `docs/README.md` / `CONTRIBUTING.md` / CI；不能据本单推断全量测试、真实账号、发布或 CI 远端已通过。

## 验收表（实际结果）

| 检查 | 命令 | 预期 | 实际 / 退出码 / 耗时 | 状态 |
| --- | --- | --- | --- | --- |
| 自测 | `.venv\Scripts\python.exe -B -m unittest tests.test_gate -v` | 全部通过、退出 0 | 24 tests OK，exit 0，0.148s（报告值） | PASS |
| 套件表 | `.venv\Scripts\python.exe -B scripts\gate.py --list` | 列出三套件与用途、退出 0 | ci/release/tray 与组数模块数，exit 0，182ms | PASS |
| CI 预览 | `.venv\Scripts\python.exe -B scripts\gate.py --suite ci --dry-run` | 4 进程/15 模块、零子进程、退出 0 | 4 组 15 模块，DRY-RUN，exit 0，142ms | PASS（仅预览） |
| Release 预览 | `.venv\Scripts\python.exe -B scripts\gate.py --suite release --dry-run` | 4 进程/16 模块含 installer_ui、零子进程 | 4 组 16 模块，exit 0，132ms | PASS（仅预览） |
| 非法套件 | `.venv\Scripts\python.exe -B scripts\gate.py --suite invalid` | 用法、退出 2 | 报 unknown suite + usage，exit 2，129ms | PASS |
| 真实托盘冒烟 | `.venv\Scripts\python.exe -B scripts\gate.py --suite tray` | 单进程运行并传回结果 | exit 0，组耗时 3.09s，原 unittest 25 tests OK 2.703s | PASS（本地离屏真实执行） |
| 静态：新增文件格式/语法 | 虚拟环境 Python 解码 UTF-8、查行尾空白/本地链接、`compile()` | UTF-8、无尾空白、无坏链接、语法通过 | 3 文件均无 BOM UTF-8、尾空白 0；两个 `.py` 语法通过；交接本地链接 0；exit 0 | PASS（静态） |
| 静态：泄漏扫描 | `.venv\Scripts\python.exe -B scripts\scan_leaks.py` | 0 issues、退出 0 | `scan_leaks: 0 issues`，exit 0，555ms | PASS（静态） |
| 静态：工作区审计 | `.\scripts\workspace_audit.ps1` | 无根目录/链接问题、退出 0 | 94 documents checked, 0 issues，exit 0，5076ms | PASS（静态） |
| 静态：diff 空白 | `git diff --check` | 退出 0 | 无输出，exit 0，110ms；未跟踪文件另由上行静态检查覆盖 | PASS（静态） |
| 静态：状态核对 | `git status --short --untracked-files=all` | 仅白名单新增与既有/他单变更 | 本单仅见 3 个白名单新增；其余为既有或并发的文档/Android 变更；exit 0 | PASS（静态） |

- 模拟/限制范围：`tests.test_gate` 用 mock 子进程校验通过、第二组失败阻断后续、启动 OSError、中断、Release 仅 unittest、托盘隔离、父环境不变与固定 cwd；真实子进程仅用于 CLI 参数/非根目录 dry-run 与临时夹具缺文件（返回 3）；真实测试执行仅 tray 单组。**未整跑 `--suite ci` / `--suite release`**。
- 未验证项：完整 CI/Release 套件真实执行、GitHub Actions 远端环境、真实账号/网络/安装发布与分发；无阻塞。若其他会话改动工作流导致映射变化，测试会按组名报错，需主控合并时复核。

## 后续接入 CI 与撤回

- 本单不改工作流。后续接入时（另行授权）把各 job 的 unittest 步骤改为调用 `gate.py --suite ci` / `--suite release`（托盘保留独立 `--suite tray` 或进程边界），届时把当前“逐行提取工作流命令”改为“断言工作流调用 gate 的套件入口且不再重复模块清单”，同时保留固定分组的期望基线/合成少项与错组反例，防止名单缩减或错组；本单测试与实现无需预改。
- 只撤回本单：仅删除上述三个新增文件（及空 `.tmp/batch-1/005`），不要动 `docs/NEXT.md`、`docs/README.md` 和其他会话文件；未执行回退。

## 请主控重点复核的风险

1. 工作流解析按行匹配 `python|$py -m unittest` 结构；若未来改成多行/数组写法会显式失败，需确认这种严格失败及接入 gate.py 后的替换方案符合预期。
2. 退出码语义：缺测试文件归 3、启动异常/中断/测试失败归 1，以及 `QT_QPA_FONTDIR` 保留/缺省策略；请确认与外部调用者和 Windows CI 预期一致。
