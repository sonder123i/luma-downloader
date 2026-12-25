# 06 · 统一开发命令入口与质量门禁候选设计（dev.ps1）

- 性质：**只做设计，不实现、不修改现有构建系统/工作流**；基线同 `05-TEST-AUDIT.md`（`main` @ `7349831`，2026-12-24）。
- 目标：让每次修改能快速知道跑哪些测试、结果含义一致、退出码可被本地/CI 复用，减少全量回归与遗漏。
- 原则：复用现有脚本与测试命令；不新增第二套测试真相；不联网、不访问真实账号/下载目录；只有显式选择才运行耗时层级；机器可读汇总 + 固定退出码。

## 1. 统一状态模型

现状问题（见 `TEST-003`）：`scripts/check.py:56-57` DPAPI 不可用仅打印 `BLOCKED` 仍 exit 0；`verify_portable.py:1397` 也会记录 `BLOCKED` 但无 FAIL 时返回 0；unittest 的 `skipped` 计在成功退出里；`skipUnless` 缺 `.tools/bin` 时静默跳过核心测试。因此 `dev.ps1` 必须把四类结果分开：

| 状态 | 含义 | 判定来源（复用现有输出） | 默认退出码 | 门禁策略 |
|---|---|---|---|---|
| `PASSED` | 已执行且全部断言通过 | 子进程 exit 0 且无 FAIL/BLOCKED/非预期 skip | 0 | 允许继续 |
| `FAILED` | 已执行且存在失败/错误/断言失败 | 子进程非 0；输出含 `FAIL`/`FAILED`；unittest `failures`/`errors` 非 0；verify_portable `FAILURES` 非空 | 1 | 阻断 |
| `SKIPPED` | 未执行（按筛选/条件跳过） | unittest `skipped=N`；脚本打印 `skipped`/`SKIP`；`--Changed` 无匹配时显式列出的跳过项 | 0（但计入汇总） | 关键项默认视为未满足；需 `-AllowSkipped` 或显式允许清单 |
| `BLOCKED` | 环境/授权/设备缺失，不能得出通过或失败结论 | 运行前检查（JDK/SDK/Inno/引擎/字体缺失）；输出含 `BLOCKED`；缺 `.tools/bin/pan-engine.exe` 的 skipUnless 归类为 `BLOCKED` 而非 `SKIPPED` | 3 | 默认阻断门禁；已知外部项（如真实 123 账号）列入允许清单后不阻断，但报告仍显示 |
| `INVALID` | 命令用法/配置错误 | 参数错误、未知路径映射 | 2 | 阻断 |

补充规则：

- `dev.ps1` 统一约定：**只有 `PASSED` 返回 0**；`FAILED` → 1，`INVALID` → 2，`BLOCKED` → 3。`SKIPPED` 不算失败，但输出 `skipped=N blocked=M`；若某个必需项被跳过/阻塞且不在允许清单，升级为 `BLOCKED`（3）。
- 允许清单只接受明确名称，例如 `verify -AllowBlocked real-123-account`；不接受通配符；CI 中不设置宽泛允许。
- 每个子检查输出统一行（示例）：`[PASSED] check.scan_leaks 0 issues`、`[BLOCKED] check.dpapi Windows user DPAPI unavailable`、`[SKIPPED] test.pan-engine skipped (pan-engine.exe missing)`、`[FAILED] test.queue_regression exit=1 failures=2`。
- 不吞掉子进程 exit code：直接运行现有脚本/`python -m unittest`，保留子进程原始退出码用于日志，再映射到上述统一码；不得把 `BLOCKED`/`SKIPPED` 当 `PASSED` 静默丢弃。

## 2. 命令总览与复用映射

| 命令 | 复用现有入口 | 默认执行内容 | 不做什么 | 典型退出码 |
|---|---|---|---|---|
| `dev.ps1 doctor` | `release_meta` 的环境检查思路、`scripts/check.py` 的前置二进制检查、`android/build.py:resolve_environment` 检查规则 | 只读检查：`.venv\Scripts\python.exe` 版本=3.12.16、`uv.lock` 可解析、`.tools/bin` 四引擎与 `.tools/downloads` 归档摘要（可调用 `release_meta` 只读函数）、Inno Setup 6/`ISCC.exe`、.NET Framework `csc.exe`、Git 状态只读；按参数检查 `JAVA_HOME`/`ANDROID_HOME`/Build Tools 36.0.0/Gradle 入口、字体目录 | 不写文件、不安装工具、不修复环境、不运行测试 | 0 全就绪；3 必需工具缺失；2 用法错误 |
| `dev.ps1 check` | `scripts/scan_leaks.py`、`scripts/workspace_audit.ps1`（唯一实现，替换 CI 内联版）、`scripts/check.py`、`python -B -m link_downloader.release_meta` | 泄漏扫描（范围扩至 tests/release-notes 前先按当前范围运行并标注）、文档/根目录卫生、环境自检、源锁摘要与版本预检；`release_meta` 仅在锁/版本/引擎文件改动时或总是运行（轻量，建议总是） | 不跑 unittest、不打包、不联网（`check.py` 仅本机回环） | 0 PASSED；1 FAILED；3 BLOCKED（如 DPAPI 不可用且未允许） |
| `dev.ps1 test` | `python -m unittest tests.<模块>`（显式模块列表；不引入 pytest）；默认核心快速集 | 默认 Windows 核心快速集（建议从 CI 当前 15 个模块 + `test_fault_injection`、`test_queue_regression`、`test_business_audit_regressions`、`test_public_network` 等实测可在时限内完成的集合确定，最终列表以冻结基线为准）；`QT_QPA_PLATFORM=offscreen`、`QT_QPA_FONTDIR=C:\Windows\Fonts`、`NO_PROXY=127.0.0.1,localhost` 由入口注入，`test_tray_coalesce` 始终单独进程 | 默认不跑全量 194 模块、不跑站点长套件、不联网 | 0 全 PASSED；1 FAILED；3 必需依赖缺失 BLOCKED |
| `dev.ps1 test -Changed` | `git diff --name-only`（只读）+ `data/test-map.json` + `python -m unittest` | 计算相对基线（默认 `origin/main` 或 `HEAD`，可用 `-Base <ref>`）的修改/未跟踪文件；映射到直接测试与固定核心冒烟；输出选中的测试模块与原因 | 不提交、不改 git 状态、不对无映射改动假报通过 | 0/1/3 同上；没有匹配测试时明确输出 `SKIPPED (no mapped tests)` 并运行核心冒烟 |
| `dev.ps1 test -Platform windows` | 同 `test`；可选 `-Scope quick|module|full`（不写默认也可用 `-Changed` 组合） | Windows 离线 unittest 集：默认 quick；`-Scope module -Path <file>` 跑该模块直接/间接测试；`-Scope full` 仅候选冻结使用并分进程组执行 | Android 设备、真实账号、不联网 | 0/1/3 |
| `dev.ps1 test -Platform android` | `python android/tests/check_a09.py`、`check_parser.py`、`check_range.py`（`check_a08.py` 已为 a09 子集，默认跳过并标注） | 纯 JVM 离线检查；设置/校验 `JAVA_HOME`；输出 suite/断言计数，解析 JSON 的 `failed`；不启动模拟器 | 不运行 `fixture_https.py` 模拟器人工步骤、不构建 APK、不访问真实网盘 | 0 PASSED；1 FAILED；3 `JAVA_HOME` 缺失/无法运行 javac BLOCKED |
| `dev.ps1 verify` | `scan_leaks.py`、`workspace_audit.ps1`、`release_meta`、`scripts/check.py`、全量 unittest 分进程运行、`build_portable.py`/`build_inno_setup.py`、`verify_portable.py --expect-pan123`、可选 `acceptance_install_check.py` | 候选冻结门禁：静态检查 + 全量离线回归 + 打包 + 便携包独立验证；默认不运行真实安装（需 `-Installer` 显式启用隔离验收）；输出总报告（JSON+控制台） | 不发布、不触发工作流、不访问真实账号；不把历史候选哈希当当前结果 | 0 全部通过（仅允许清单内 BLOCKED）；1 任一 FAILED；3 有未允许 BLOCKED |
| `dev.ps1 build` | `scripts/build_portable.py --include-next-ui --out <dir>`、`scripts/build_inno_setup.py --zip <zip> --out-dir <dir> --output-name Luma-Setup --version <ver> --compression lzma2/max`；可选 `-Platform android` → `python android/build.py` | 固定 `SOURCE_DATE_EPOCH=1767225600`（与工作流一致）；版本从 `pyproject.toml` 读取；输出产物路径与 SHA-256 | 不签名发布、不推送 R2/GitHub、不修改现有 build 目录（默认新目录） | 0 成功；1 构建/验证失败；3 工具链缺失 BLOCKED；2 参数错误 |

说明：`build` 的 Android 分支仅是设计延伸；用户要求的 8 个基础命令保持原名不变。

## 3. 各命令详细设计

### 3.1 `dev.ps1 doctor`

1. 读取 `.python-version`、`.venv\pyvenv.cfg`/`python.exe`，核对 CPython 3.12.16（复用 `release_meta.verify_runtime` 逻辑而非重复实现，必要时以 `-c import link_downloader.release_meta` 调用只读函数）。
2. 核对 `.tools/bin/{ffmpeg,ffprobe,deno,pan-engine}.exe` 与 `.tools/downloads` 两个归档；摘要不符/缺件按 BLOCKED（不是 FAILED，环境未就绪）。
3. Windows 发布工具：查找 Inno Setup 6 `ISCC.exe`（与 `build_inno_setup.find_iscc` 相同的候选路径）与 `.NET Framework` `csc.exe`；缺者为 BLOCKED（仅影响 build/verify -Installer，不影响 test 时可在汇总中区分“阻塞哪一层”）。
4. Android 工具：仅当 `-Platform android` 或 `-IncludeAndroid` 时检查 `JAVA_HOME`（构建要求 JDK 21，离线检查 README 另写 JDK 17；doctor 打印实际版本并提示用途）、`ANDROID_HOME`/`local.properties`、Build Tools 36.0.0、Gradle 9.4.1 入口（`android/build.py` 同顺序），以及 `android/gradlew.bat` 是否存在（当前不存在 → 提示依赖本机缓存）；缺失 → BLOCKED。
5. 只读检查 git 是否有未提交修改/未跟踪文件并打印，不阻断 doctor（提示 verify 基线可能含脏文件）。
6. 输出每项 `[OK]/[BLOCKED]/[WARN]`；否则退出 0，任一必需项缺失退出 3。doctor 不联网下载。

### 3.2 `dev.ps1 check`

| 顺序 | 步骤 | 复用命令 | 状态映射 |
|---|---|---|---|
| 1 | 泄漏扫描 | `.venv\Scripts\python.exe scripts\scan_leaks.py` | 非 0 → FAILED（脚本当前输出 `LEAK[...]` 不含内容） |
| 2 | 文档/根卫生 | `powershell -NoProfile -ExecutionPolicy Bypass -File scripts\workspace_audit.ps1` | 非 0 → FAILED；建议 CI 改为同一脚本，消除当前内联差异（`CICD-010`） |
| 3 | 环境自检 | `.venv\Scripts\python.exe scripts\check.py` | 非 0 → FAILED；exit 0 但输出含 `BLOCKED Windows user DPAPI` → 记 BLOCKED（DPAPI 在无交互会话下可失败）；是否阻断由 `-AllowBlocked dpapi` 控制，默认返回 3 提醒而非假绿 |
| 4 | 版本/锁预检 | `.venv\Scripts\python.exe -B -m link_downloader.release_meta` | 非 0 → FAILED（输出 JSON `errors`）；新增的锁文件更新需同步 `INPUTS` 摘要（`CICD-002`） |

`check` 默认不调用 `fit`/`fetch_engines.py`；缺引擎由第 3 步/doctor 提示 BLOCKED。所有步骤独立执行完再汇总（不因第一个 FAILED 跳过后续轻量检查），最终按最严重状态退出（FAILED > BLOCKED > PASSED；SKIPPED 仅附带）。

### 3.3 `dev.ps1 test`（含 `-Changed`、`-Platform`）

**环境注入（仅子进程）**：`QT_QPA_PLATFORM=offscreen`、`QT_QPA_FONTDIR=C:\Windows\Fonts`、`PYTHONNOUSERSITE=1`、`NO_PROXY=127.0.0.1,localhost`、`PYTHONDONTWRITEBYTECODE=1`；不修改用户全局环境变量。

**运行方式**：每次 `python -B -m unittest tests.mod1 tests.mod2 ...`（或分进程组以隔离 `QApplication`/挂起模块）。解析 unittest 汇总（`Ran N tests`、`failures=`、`errors=`、`skipped=`）与退出码：
- `failures+errors>0` 或退出非 0 → FAILED；
- `skipped>0` → 单列 SKIPPED 模块名（需 `-Verbose` 或 `-ReportJson` 提供机器可读明细）；若该模块在核心必需集且出现 skipUnless 原因属于缺 `pan-engine.exe`/ffmpeg 等，升级为 BLOCKED；
- 若子进程在超时内未完成（`timeout` 可配置），记为 FAILED（超时）或 BLOCKED（环境挂起，按策略默认 FAILED 以免伪绿）。

**`-Changed` 映射算法（设计）**：

1. 只读 git：`git status --porcelain` 与 `git diff --name-only <Base>...HEAD`（默认 Base 取 `origin/main`，不存在则 `HEAD~1` 并提示）；含未跟踪未忽略文件。
2. 对每个改动路径：
   - 是 `link_downloader/...` → 查 `data/test-map.json` 的 `module/main_files` 命中项，取其 `direct_tests`（及可选 `indirect_tests` 中与名称匹配的测试）；无命中则取该模块文件名对应的 `tests.test_<stem>`（若存在）；仍无则输出 `GAP: no mapped tests for <file>`，加入保守核心集。
   - 是 `scripts/*` → 查 `test-map.json` 的脚本条目；`android/**` → 自动切换附加 Android 离线检查（如 `JAVA_HOME` 可用）或标 BLOCKED；`tests/**` → 直接运行对应测试模块；文档/`.github/*.md` 等 → 仅运行 `check` 类中的相关检查（不跑业务测试）。
   - 公共基础模块（`video_queue.py`、`download_job.py`、`worker.py`、`controller.py`、`history_bridge.py`、`pan_engine.py`、`public_network.py`）变更时，固定加入其全部直接测试 + 核心冒烟集，避免只跑窄测试。
3. 若一次增量测试失败，保留输出退出 1；无匹配且无核心冒烟可跑时输出 SKIPPED 并退出 0，但打印未覆盖文件清单（CI 模式可禁止无条件成功）。

**默认核心快速集（建议初始候选，最终需实测耗时后冻结）**：沿用当前 CI 的 15 个模块（`ci.yml:48,85,88,91`），再加入经实测可放进 15 分钟 CI 的 `test_fault_injection`、`test_queue_regression`、`test_business_audit_regressions`、`test_public_network`、`test_output_pipeline`、`test_core_update_prefs`；单独进程运行 `test_tray_coalesce`。`docs` 相关改动不跑业务测试。

**`-Platform windows`**：等同默认；可选 `-Scope module -Module <name>` 运行 `test-map.json` 中该模块的 direct/indirect 测试（实际命令仍为 `python -m unittest tests.<直接测试>`）；`-Scope full` 标记为冻结专用，要求显式并提供超时/分进程。

**`-Platform android`**：

1. 检查 `$env:JAVA_HOME\bin\javac.exe`/`java.exe`；缺失 → BLOCKED(3)（不尝试安装 JDK）。
2. 运行 `python android\tests\check_parser.py`、`python android\tests\check_range.py`、`python android\tests\check_a09.py`；解析 `check_a09.py` 输出 JSON 的 `failed`/`suites`；任一非 0/`failed>0` → FAILED。
3. `check_a08.py` 不再作为默认独立运行（其 5 组套件已被 `check_a09.py` 的 `batch/queue/index/exit/document` 覆盖），仅在显式 `-LegacyA08` 时运行并标注重复。
4. `android/tests/fixture_https.py`、模拟器 app_process 的 `PanChecks`/`MediaChecks`、`android/build.py` 不在此命令内自动执行（设备层，见 L3）；可用 `dev.ps1 doctor -Platform android` 提示前置条件。

### 3.4 `dev.ps1 verify`

面向候选冻结，按阶段执行并记录 `ReportJson`：

1. `check` 全部（PASSED/BLOCKED 记录）。
2. 运行 `release_meta`（若 `check` 已含则不重复，或 `-SkipCheck` 允许复用同输入结果；文档规定同源码/依赖/环境可复用）。
3. Windows 全量离线 unittest：按 `tests/test_*.py` 列表分组成多进程（建议按主题：core、site、ui-next、parity127；每组独立进程避免 QApplication 冲突），每个模块单独记录状态；**已知环境前置**：若 `tests/parity127_fixtures/certs` 缺失，计划先提示执行 `make_assets.py` 或将 parity127 组标 BLOCKED，不静默算通过；缺 `.tools/bin` 引擎 → BLOCKED。
4. 使用 `build_portable.py --include-next-ui --out <隔离目录>` 构建（若已有同输入构建产物可 `-ZipPath` 复用并校验输入哈希），`build_inno_setup.py` 构建，`verify_portable.py --zip ... --work ... --expect-pan123`；从 `verify_portable` 报告读取 `blocked`；`FAILURES` 非空 → FAILED；仅 `BLOCKED` 含真实 123 账号且在允许清单内 → 整体 PASSED（但报告保留 BLOCKED）。
5. `-Installer` 时在隔离目录运行 `acceptance_install_check.py`（需临时安装目录，不触碰现有安装/用户数据；版本应从 `pyproject.toml` 统一读取，见 `CICD-003`），失败 → FAILED。
6. 汇总：全部 PASSED/允许的 BLOCKED → exit 0；有 FAILED → 1；只有未允许 BLOCKED → 3。`verify` 不发布 Release、不签名真实私钥、不联网（引擎已缓存时）。

### 3.5 `dev.ps1 build`

1. 读取 `pyproject.toml` 版本（不写死），固定 `SOURCE_DATE_EPOCH=1767225600`。
2. 复用 `.venv\Scripts\python.exe scripts\build_portable.py --include-next-ui --out <out>`；找生成的 `LumaDownloader-*-win64-portable.zip`；缺 ZIP → FAILED。
3. 复用 `.venv\Scripts\python.exe scripts\build_inno_setup.py --zip <zip> --out-dir <out> --output-name Luma-Setup --version <ver> --compression lzma2/max`；缺 ISCC/csc → BLOCKED(3)（或按 `-Strict` 记 FAILED）。
4. 可选 `-Verify` 调用 `verify_portable.py --zip <zip> --work <out>\verify --expect-pan123`；默认按需。输出产物路径/大小/SHA-256 与退出码。
5. 不覆盖现有 `dist/`；默认输出到新隔离目录；不改 `README`/`build` 既有内容。

## 4. 与现有脚本的衔接要点/待实施清单

| 事项 | 现状 | 设计处理 |
|---|---|---|
| `check.py` BLOCKED 退出 0 | `scripts/check.py:56-57` | dev.ps1 解析输出标记 `BLOCKED`，提供 `-AllowBlocked dpapi`；后续可给脚本加机器可读 summary（需另立任务） |
| `verify_portable.py` BLOCKED 退出 0 | `verify_portable.py:1397,1425-1430` | dev.ps1 解析报告 JSON `blocked`/`failures`；只允许清单内的 `real 123 account flows`；其他 blocked 升为 3 |
| unittest skip 静默 | 43 处 skip，核心队列/网盘用例缺引擎时跳过 | 解析 `skipped=`；核心必需模块的 skip 由映射原因升级 BLOCKED；CI 要求关键模块 `skipped=0` |
| Android 重复检查 | `check_a08.py` 与 `check_a09.py` 重复 5 组 | 默认只跑 a09+parser+range，a08 仅 `-LegacyA08`（`TEST-007`） |
| workspace audit 两套实现 | `ci.yml:46` 内联 vs `scripts/workspace_audit.ps1` | 统一调用脚本；CI 改为调用同一脚本（`CICD-010`） |
| 版本来源分散 | `acceptance_install_check.py:228-230`、`--version 0.1.0`、`installer_strings.json` | 由 dev.ps1 从 `pyproject.toml` 读取并传入；后续版本统一（`CICD-003`） |
| 无耗时基线 | 仅历史 39.3s / Stage 11 6 分钟中止记录 | 先以 `-ReportJson` 记录每次 dev.ps1 运行的每模块耗时（本地留档），再冻结核心快速集 |
| CI 接入（后续，不在本轮改） | CI 当前 15 模块；Release 16 模块 | CI 可调用 `dev.ps1 check` + `dev.ps1 test -Platform windows`（或等价命令）；Release 调用 `dev.ps1 verify` 的核心子集 |

## 5. 非目标与风险

- 不新增全局 hooks、不自动安装 JDK/SDK/Inno、不自动修复环境、不删除 build/.tmp、不自动发布。
- 不引入 pytest/ruff 等未授权依赖；本设计仅包装现有工具与脚本。
- 状态解析依赖现有脚本的输出文本（`BLOCKED`、unittest 汇总），属于过渡方案；后续各脚本可增加结构化输出再简化，避免文本解析脆弱。
- `-Changed` 映射依赖 `data/test-map.json` 的维护；映射缺项时保守运行核心集并明确标 GAP，不允许静默跳过。
- 所有命令在落地时须补自动化自测（至少：退出码映射、BLOCKED 解析、-Changed 选中列表、Android 缺 JDK 场景），但本轮不实现、不修改任何现有文件。
