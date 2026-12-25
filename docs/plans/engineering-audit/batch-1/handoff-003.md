# batch-1 / TASK-003 交接：Android JVM 离线入口与构建前提检查

- 任务 ID：TASK-003（第一批，仅下方范围）
- 基线 HEAD：`7349831`（开工 `git rev-parse --short HEAD`；未切换或重置分支）
- 时间：2026-12-24 08:29
- 结论：**离线通过**（本单 JVM 入口、自测、真实离线 all 与只读探测均通过；Android 构建前置未满足属探测结论，未构建）
- 通过条件：一条标准库入口按 `parser -> a09 -> range` 跑通三份既有 JVM 校验、缺失条件给出可操作诊断，自测覆盖错误环境/异常输出/回环受阻/环境变量隔离。
- 范围：只新增本单白名单文件；未改业务源码、既有测试、Java 夹具、构建/Gradle/SDK 配置、CI 或文档索引；未运行 Gradle、构建、签名、ADB、模拟器或联网。

## 文件与 SHA-256

| 相对路径 | 用途 | 改前 SHA-256 | 改后 SHA-256 |
| --- | --- | --- | --- |
| `android/tests/run_jvm.py` | JVM 离线入口 + 只读 doctor 探测 | NEW | `41937c9a3b3c62d2f5171d914237e147e75e57decddbf6b499b76eeb560e9d89` |
| `android/tests/test_run_jvm.py` | unittest + mock 自测（22 项） | NEW | `aa5804434512be5b6b2f43aae7a6def8b0e21a549d00ec0abaea2d286611bda8` |
| `docs/plans/engineering-audit/batch-1/handoff-003.md` | 本交接 | NEW | 免自哈希 |
| `.tmp/batch-1/003/` | 本次临时输出基目录（随机后缀子目录运行后已清理） | 临时 | 不纳入交付 |

说明：工作树原有 `docs/NEXT.md`、`docs/README.md` 修改及其他未跟踪文件（含其他会话的 `batch-1/handoff-005.md`、`handoff-008.md`、`a11-cases.csv` 等）均为既有/他人变更，未触碰。

## 关键行为、接口与复核位置

- CLI（`run_jvm.py:875`）：`--list` 列出 `parser`、`a09`、`range`；`--doctor` 只读探测；`--suite parser|a09|range|all` 按 `parser -> a09 -> range`（range 回环场景固定最后）；`--dry-run` 仅配合 `--suite` 打印计划。无参数/非法参数/`--dry-run` 无 suite 返回 2；`--list` 与 `--dry-run` 不探测 JDK、不拉起进程。
- JDK 选择（`probe_java_home:188`、`probe_path_jdk:204`、`build_selection:222`、`probe_environment:281`）：先核验 `JAVA_HOME` 的 bin/java 与 bin/javac（同目录、版本字符串与主版本一致），再核验 PATH 中成对 java/javac（解析目录相同，拒绝混用）；工具版本检查超时 10s。优先选已核验的 JDK 21；`JAVA_HOME` 为 17 而 PATH 为 21 时明确报告差异，子进程通过 `JAVA_HOME` 环境副本改用 PATH 的 21。只有 JDK 11–20 时纯 JVM 夹具仍可执行，但单独标注不满足 Android 构建建议 JDK 21；JDK <11 或不成对视为无可用 JDK（退出 3、BLOCKED）。
- 执行（`run_suites:760`）：每项 `[sys.executable, "-B", 原子脚本]`，固定 `cwd=<repo>`、`shell=False`、环境副本（`JAVA_HOME`/`TEMP`/`TMP`/`TMPDIR`/`PYTHONIOENCODING=utf-8`/`PYTHONUTF8=1`/`PYTHONDONTWRITEBYTECODE=1`）与 `.tmp/batch-1/003/run-<随机>` 临时目录，结束后删除；不改原脚本/断言/Java 夹具，不重试。路径含空格可用；失败详情按仓库/临时目录/主目录/env 路径脱敏（`_redact_paths`）。逐项输出状态与耗时（`print_results:832`）。
- 摘要校验（`analyze_parser_output:573`、`analyze_range_output:597`、`analyze_a09_output:632`）：parser 必须唯一摘要为 10 行/6 路由；range 必须 14 条 PASS；a09 解析 JSON，核对六组名称顺序 `core,batch,queue,index,exit,document`、逐组断言数 `51/33/104/14/16/19`、总数 237、`passed=6` 且 `failed=0` 与状态一致。空输出、缺摘要、非法 JSON、参考不一致、状态矛盾一律提示“异常”并 FAIL，不写死 PASS。`check_a09.py` 已包含旧 A08 的 batch/queue/index/exit/document 五组与 core，未重复运行 `check_a08.py`；`check_mux.py`/`fixture_https.py` 未纳入。
- 退出码（`exit_code_for:848`）：全 PASS 0；任一 FAIL 1（与 BLOCKED 混合也优先 1）；无 FAIL 但有 BLOCKED/环境受阻 3；参数错误 2。BLOCKED 仅限 range 中已确认的 127.0.0.1 回环权限拒绝（`classify_loopback_blocked:627`：`java.net.Bind/Socket/ConnectException` 或 `Failed to bind` 且含 Permission denied/Operation not permitted/Access is denied）；普通断言失败、连接拒绝、编译失败、超时均按 FAIL，不自动归为环境。
- `--doctor`（`format_doctor:441`，解析 `read_build_declarations:309`、`probe_wrapper:334`、`probe_gradle:340`、`probe_sdk:360`、`probe_lint:395`）：分栏输出 JVM 可用性、构建配置声明（AGP 9.1.0、Kotlin Compose 2.3.10、compileSdk 37、minSdk 29、targetSdk 35、versionCode 11 / 0.11.0-a11、Java 目标 11、Gradle 9.4.1、Build Tools 36.0.0、Lint `abortOnError=false` 无 baseline）、本机探测（Wrapper 4 文件缺失、build.py Gradle 查找顺序、SDK 声明来源/平台/Build Tools、Lint 未运行、设备未探测）与后续前置工作。仅做只读探测并声明不能据此声称构建通过。
- 额外提示：`android/build.py` 直接读取 `JAVA_HOME`（不走本入口的子进程选择）；本机 `JAVA_HOME` 仍为 JDK 17，若要构建需在调用环境指向 JDK 21，不做全局 `setx`。

## 验收记录

| 命令 | 预期 | 实际 | 退出码 | 耗时 | 结果 |
| --- | --- | --- | --- | --- | --- |
| `.venv\Scripts\python.exe -B -m unittest discover -s android/tests -p test_run_jvm.py -v` | 22 项全通过 | 22/22 OK（模拟失败与环境缺失均用替身；内部 0.10s） | 0 | 0.24s（外层） | PASS |
| `.venv\Scripts\python.exe -B android/tests/run_jvm.py --list` | 列出 parser/a09/range | 三行按 parser、a09、range 输出 | 0 | 0.10s | PASS |
| `.venv\Scripts\python.exe -B android/tests/run_jvm.py --doctor` | 分栏只读探测 | 选择 PATH 的 JDK 21.0.12.1（JAVA_HOME 17 已报告差异）；Wrapper 缺 4/4；SDK 未配置；Lint 未运行/不阻断 | 0 | 0.49s | PASS |
| `.venv\Scripts\python.exe -B android/tests/run_jvm.py --suite all --dry-run` | 只显示计划、不拉起进程 | 计划 1 parser → 2 a09 → 3 range，未探测 JDK | 0 | 0.10s | PASS |
| `.venv\Scripts\python.exe -B android/tests/run_jvm.py --suite all` | 三份真实离线校验通过 | 真实执行：parser PASS 0.83s（10 行/6 路由）；a09 PASS 5.12s（6 组/237 项）；range PASS 4.30s（14 场景）；总 10.25s；JDK 21.0.12.1 来源 PATH | 0 | 10.25s（外层 10.9s） | PASS |
| `.venv\Scripts\python.exe -B scripts/scan_leaks.py` | 无脱敏问题 | `scan_leaks: 0 issues` | 0 | 0.50s | PASS |
| `scripts/workspace_audit.ps1` | 无新增审计错误 | `95 documents checked, 0 issues`（build/dist/.tmp 等目录计数正常） | 0 | ~0.2s（外层） | PASS |
| `git diff --check` | 无空白错误 | 无输出 | 0 | - | 静态 PASS |
| `git status --short --untracked-files=all` | 仅白名单新增 | 本单仅新增 3 个白名单文件；工作树另有既有/其他会话改动（如 `ROADMAP.md`、`docs/NEXT.md`、`docs/README.md`、`scripts/gate.py`、`tests/test_gate.py` 等），未触碰 | 0 | - | 静态核对 |
| 新增文件 UTF-8/行尾空白/链接/语法检查 | 无问题 | `STATIC_OK: 3 files utf-8, no BOM/trailing whitespace, syntax ok, links ok`；`.tmp/batch-1/003` 无残留子目录 | 0 | - | 静态 PASS |

## JDK 选择与构建环境差距

- 实际选择：`JAVA_HOME` = JDK 17.0.16（bin/java 与 bin/javac 同目录且版本一致）；`PATH` = JDK 21.0.12.1（java/javac 同目录且版本一致）。子进程选择 PATH 的 JDK 21，并明确报告 `JAVA_HOME` 与 PATH 差异。
- 构建环境差距（只读探测，未执行）：Gradle Wrapper 4 个文件全部缺失且无 `distributionSha256Sum`；`ANDROID_HOME`/`ANDROID_SDK_ROOT` 为空且无 `android/local.properties`，SDK 平台/Build Tools 未在 build.py 查找路径上声明（未核对本机是否另有未声明 SDK）；Lint `abortOnError=false`、无 baseline；`JAVA_HOME` 仍为 17，而 `android/build.py` 要求 JDK 21；本机 `~/.gradle/wrapper` 缓存存在 gradle-9.4.1（仅按 build.py 顺序探测到存在，未执行）。无 Android CI job（本单不生成）。
- 未验证/禁止推断：未运行 Gradle、未编译 APK、未签名、未执行 ADB/模拟器/真机，未验证 A11 场景矩阵、设备行为、真实回环沙箱拒绝（BLOCKED 分支仅替身自测）；未改 TASK-005 Windows 套件或 TASK-012 设备/APK 证据，不能推断它们通过。`check_mux.py`、`fixture_https.py` 不在本单范围。

## 后续建议（不生成 CI/配置/文件）

1. CI 可直接调用（需已装 Python 虚拟环境与成对 JDK）：`python -B android/tests/run_jvm.py --doctor`（报告）与 `python -B android/tests/run_jvm.py --suite all`（门禁）；CI job 仅 `contents: read`、无密钥；并补 `check_a09.py` JSON/参考数变化时的人工复核。
2. Gradle 接入：先提交并固定 Gradle 9.4.1 Wrapper（含 `gradle-wrapper.properties` 的 `distributionSha256Sum`），用版本目录集中依赖；再增加单一 Gradle task（可先 Exec 调用本入口，最终将 `CoreChecks` 等六组纯 Java 断言迁为 Gradle JVM 测试仍保留旧脚本）；同步把 `lint { baseline = file(...) ; abortOnError = true }` 建立基线并阻断新增。构建调用前显式以 JDK 21 作为 `JAVA_HOME`（不依赖 PATH 回退，不改全局环境）。
3. 主控复核优先看两个风险：① BLOCKED 判定只匹配已确认的回环权限拒绝文本，若真实沙箱报错文案不同会落为 FAIL（不会误报 BLOCKED），请确认真实环境措辞；② 参考计数/摘要格式已写为常量（237 及六组分项、parser 10/6、range 14），夹具或脚本摘要变更会触发异常 FAIL，需要同步更新常量并复核。
4. 未验证项的恢复条件：配置 `ANDROID_HOME`/`local.properties`（或声明 SDK）、补齐 Wrapper 与 JDK 21 `JAVA_HOME` 后才能执行 Gradle/构建验证；本单未做且不得把 doctor 探测当构建通过。

## 只撤回本单改动的方法（不执行回退）

删除本单新增的 `android/tests/run_jvm.py`、`android/tests/test_run_jvm.py`、`docs/plans/engineering-audit/batch-1/handoff-003.md`；清理 `.tmp/batch-1/003/` 下本单残留（当前为空基目录）。不触碰其他会话文件，不运行 git 回退命令。
