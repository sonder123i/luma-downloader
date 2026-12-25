# 003B 交接 · Android 离线 JVM 持续集成

- 编号：003B；任务单 [003B](003B.md)；基线 `main@7349831460df991b769a8d0bcbab0643299b51ed`（收尾复核 HEAD 不变），直接读未提交工作树；全程未暂存/提交/切分支/还原/清理，未联网或触发远端 Actions。
- 独占新增文件（开工前三者均不存在）：
  - `.github/workflows/android-jvm.yml`：NEW → SHA-256 `9E19766826475699F3DCAB28A1E6EA7DC14B1608FA6D52C4AA2202E70914F2BC`（62 行 LF）
  - `tests/test_android_jvm_workflow.py`：NEW → SHA-256 `B4AA407ABBEC044F87C33D0870BF04F7C0C2D2E9B1A5ABBF6C134754E79BE575`（522 行 LF，仅标准库）
  - 本交接 `handoff-003B.md`：NEW（自身哈希免除）；临时输出仅在 `.tmp/batch-3/003B/agent/`（日志、哈希快照、探针脚本）。
- 关键只读输入 SHA-256（Get-FileHash 原始字节，开工前→收尾后完全一致，14/14 变化 0）：
  - `.github/workflows/ci.yml`：`02CCAA99DCCB1D3AE9B7F62918466245A28B5A8B24ADDBD7F46EB9D54E592687` → 同前（未改）
  - `.github/workflows/release.yml`：`974891C484FA92A866F53BF122AA41BBA1F67DD2BD16FC60BB22FAA249733398` → 同前（未改）
  - `android/tests/run_jvm.py`：`006078CCEBB5EEA12CCDF39B1285914A4EAB0745EB6A5BEBEF76E6159B7AF19B` → 同前
  - `android/tests/test_run_jvm.py`：`0791CBAC03149D9539321526FE0C564D5938CC49551B96FFB9ADBBC0518ACAD0` → 同前
  - `android/tests/check_share_routing_contract.py`：`9D849C769C146F8BD253F9B61D354BB122F6290AB0A13EBAF1B87EF99E45E714` → 同前
  - `android/tests/check_publication.py`：`61598E185D114F9C83FC7E8FB4486A335EB4D47E7DAE31EA63A6D0983E27F122` → 同前
  - `android/tests/check_recovery.py`：`454F744E98DEA7EE4DECF4879EC783E52CB53017E4AB857EE1A8DFD396101B7D` → 同前
  - `android/tests/check_parser.py`：`F3D0F71B89C32D9CEC286DF64B86CB16F1BA3570D2C46EFF983DF64B0BCE99DB` → 同前
  - `android/tests/check_a09.py`：`5099B15D233795F87EBB879C923DC039684BEBA77615CA4528733254633FDD7B` → 同前
  - `android/tests/check_range.py`：`334A1DA5D909493E85B357A4B3CA4138C58C709E3D6E9E6DA6E7B6B4BD6BF2EF` → 同前
  - `tests/fixtures/contracts/share-routing-v1.json`：`DA8C46374A6261FA81D06681EB219806F58EE07F9F9483D8E11511FC267C548B` → 同前
  - `tests/fixtures/share-import.json`：`95402545C35F94A5DC6666CC8F1425914D3EAE1E9D57BF0EC0CC72E7748EAF2E` → 同前
  - [003B.md](003B.md)：`5F3596BFAD5FCE9B76F672BA4AEC1E39E938C6CF0271A47BF7C2D9DE8EF21286` → 同前；[README.md](README.md)：`E54E15972F38BB59EC7FDB892449A225BDDDC713FA144715C405E2BC67342BFA` → 同前
- 核心设计与行号（[工作流](../../../../.github/workflows/android-jvm.yml)）：
  - `name` L1、`on`（push/pull_request branches [main] + workflow_dispatch，全量 paths 不过滤）L3-8、`permissions: contents: read` L10-11、单 job `jvm` L14、`windows-latest` L15、`timeout-minutes: 20` L16、UTF-8 env L17-21。
  - `checkout@v4` + `persist-credentials: false` L23-27、`setup-python@v5` `"3.12"` L29-32、`setup-java@v4` `temurin` `"21"` L34-38；动作版本来源：仓库 `ci.yml` 已用官方 `actions/checkout@v4`、`actions/setup-python@v5` 主版本标签惯例；`actions/setup-java@v4` 为 GitHub 官方 `actions` 组织当前稳定 v4 主版本（支持 temurin）。
  - 独立 run step（均 `shell: pwsh`、步骤顶层单行直接 `run`、工作目录默认仓库根、不拼命令）：准备 `.tmp` L40-42，随后五条检查 L46、L50、L54、L58、L62；不跑 Gradle/签名/Lint/设备/APK，不接 `.venv` 或硬编码路径。
  - 单测符号：`WorkflowError(code)` L31、`parse_workflow` L213、`validate_workflow` L264、`build_mutations` L370、`AndroidJvmWorkflowTest` L461、正例 LF/CRLF L470、反例精确码断言 L488。
- 先失败后正例（TDD）：未建工作流先跑 unittest，4 tests 全失败且均为目标原因 `AssertionError: workflow not found ... android-jvm.yml`，退出码 1；补工作流后暴露本人解析器 `seen_top` 重复键误报，仅修本人解析器（未改弱断言），复跑 4/4 OK。
- 本机顺序复跑（从 `E:\link` 根、`.venv` Python 3.12.16、`-B` 逐项串行、range 未并发；每条后立即记录退出码）：
  1. `.\.venv\Scripts\python.exe -B -m unittest tests.test_android_jvm_workflow -v` → 真实 exit 0，0.09s，4 tests OK（覆盖 27 变体×LF/CRLF=54 反例断言 + 正例）。
  2. `.\.venv\Scripts\python.exe -B android/tests/test_run_jvm.py` → exit 0，0.26s，30 tests OK（mock 模拟为主，不启动真实 JVM）。
  3. `.\.venv\Scripts\python.exe -B android/tests/run_jvm.py --suite all` → exit 0，11.43s（脚本汇总 10.95s）：parser PASS（10 行/6 路由）、a09 PASS（6 组摘要/参考 237 断言）、range PASS（14 场景），3 PASS / 0 FAIL / 0 BLOCKED；`all` 仅这三项。
  4. `.\.venv\Scripts\python.exe -B android/tests/check_share_routing_contract.py` → exit 0，3.65s，`cases=15 newline_runs=30 java_cases=30 negative_runs=3 validation_negatives=7 jdk_major=21`。
  5. `.\.venv\Scripts\python.exe -B android/tests/check_publication.py` → exit 0，1.44s，`PASS 17 publication scenarios + invalid journal, card, receipt`。
  6. `.\.venv\Scripts\python.exe -B android/tests/check_recovery.py` → exit 0，1.00s，`PASS 60 recovery checks`。
  - 环境细节：本机 shell `JAVA_HOME` 为 JDK 17，但 PATH 为 Temurin `21.0.12.1`；`run_jvm.py` 选中 PATH JDK 21 并把子进程 `JAVA_HOME` 改为 21，发布/恢复脚本直接用 PATH 的 `javac`（21）。本机回环 14 场景实测通过，无权限受阻，无恢复命令需执行。
- 反例预期与实际（单测对真实工作树做内存变体，LF 与 CRLF 各跑一遍；每次均同时断言 `WorkflowError` 类型与精确 `.code`，不是任意异常即算过；27×2=54/54 预期码与实际码完全一致）：
  - 注释类（注释真 `run` 行并另加含 recovery 命令的诱饵注释、纯追加诱饵注释配合漏 run）：预期 `missing_command` / 实际 `missing_command`（注释不被当成执行命令，也不因文本含 PASS/命令名而放行）。
  - `env.run`（步骤 `env` 下与 job `env` 下各 1）：预期 `env_run` / 实际 `env_run`；伪造 `echo`：预期 `fake_command` / 实际 `fake_command`。
  - 漏 recovery 整步删除：预期 `missing_command` / 实际 `missing_command`；重复整步：预期 `duplicate_command` / 实际 `duplicate_command`；同步内重复 `run` 键：预期 `duplicate_key` / 实际 `duplicate_key`。
  - `continue-on-error`（step/job 级各 1）：预期 `continue_on_error` / 实际 `continue_on_error`；权限写入（`contents: write`、多 `actions: write`、`write-all`）：预期 `permissions` / 实际 `permissions`。
  - 伪造成功（`; exit 0`、`if ($LASTEXITCODE -eq 3) { exit 0 }` 把 BLOCKED 3 映射为 0、`| Out-Null` 管道）：预期 `exit_masking` / 实际 `exit_masking`；`run: |` 多行块：预期 `run_multiline` / 实际 `run_multiline`；`if: false`：预期 `step_condition` / 实际 `step_condition`。
  - 其余各 1 均预期==实际：交换顺序 `command_order`、JDK 版本/发行版 `jdk`×2、 `pull_request_target` `triggers`、self-hosted `runner`、删超时 `timeout`、保留凭据 `checkout`、upload-artifact `action`、Tab 缩进 `indent`；另 3 个畸形输入均抛 `WorkflowError`。
- 实测与模拟的区别：
  - 实测：上述 6 条在本机真实 JDK 21 编译运行与真实 `127.0.0.1` 回环通过（静态单测本身不启动 JVM）；脚本输出计数来自各脚本汇总与 `run_jvm.py` 校验，不以数量单独充当证明（单测逐条核对反例精确错误码）。
  - 模拟/静态：工作流触发、权限、动作解析、退出码传播条件仅做静态与内存变体验证；`test_run_jvm.py` 为 mock 单测。额外本地探针显示 Windows PowerShell 5.1 下 `powershell.exe -Command ". script.ps1"` 会把内部 `python` exit 3 变成外层 0，而直接内联 `python` 或 `cmd /c` 分别返回非零/原码 3；CI 采用 GitHub `windows-latest` 的 `pwsh`（PS7，仓库 `ci.yml` 同款单行 `run: python ...` 惯例），未在本机 PS7 或真实 GHA 验证，远端行为仍列未验项。
- 干净检出缺口（`git ls-files` 核对，当前工作树通过 ≠ 干净检出通过；未自行暂存）：
  - 必须纳入版本控制的未跟踪输入：`android/tests/` 下 `run_jvm.py`、`test_run_jvm.py`、`check_share_routing_contract.py`、`check_publication.py`、`check_recovery.py`、`PublicationChecks.java`、`RecoveryChecks.java`；`android/src/app/link/mobile/` 下 `Publication.java`、`RecoveryPlan.java`；`tests/fixtures/contracts/share-routing-v1.json`。
  - 已跟踪但有未提交修改、本单实测依赖其当前内容的输入：`android/src/app/link/mobile/TaskIndex.java`、`TaskSnapshot.java`（另有 `TransferService.java` 与未跟踪 `MediaPublication.java` 属主控在制改动，不被这 5 条检查直接引用，一并提示主控）。
- 未验项：远端 GitHub Actions 未触发/未运行（无授权）；干净 clone/干净检出未测（上述输入未跟踪）；`pwsh` PS7 与 `setup-java@v4` 真实下载 JDK 未验；`all` 之外 Android 套件、Gradle Wrapper、APK 构建/签名、Lint、模拟器/真机、真实媒体与外网、SHA 固定（非 commit SHA 固定而是主版本标签）均未覆盖或验证。
- 阻塞与恢复条件：本单无未解决阻塞、本地回环未受阻。若主控干净环境遇回环权限拒绝，`run_jvm.py` 会返回 exit 3（BLOCKED），CI 会直接判步骤失败而非通过；恢复条件为在允许 127.0.0.1 bind/connect 的 runner 环境复跑，或主控决定把 BLOCKED 作显式门禁处理，禁止在 CI 里吞 3。
- 对主控接线建议：
  1. 先纳入上方全部未跟踪脚本/源码/夹具与 `TaskIndex.java`、`TaskSnapshot.java` 相关改动，确认 `git ls-files` 覆盖后再推分支触发 PR 检查。
  2. 工作流已独立命名 `Android JVM (Offline)`，不依赖 `ci.yml` 的 Python 依赖安装（这些检查纯标准库+JDK，无需 `uv sync`）；若后续其他 workflow 合并，保留本文件独立触发即可，全量 `paths` 无遗漏风险。
  3. 若主控要求把 action 钉到完整 commit SHA 以进一步防供应链篡改，可在集成时统一替换 `checkout@v4`/`setup-python@v5`/`setup-java@v4` 并同步更新单测 `ALLOWED_USES` 与解析断言。
- 并行与全局情况：只新增白名单 3 文件及 `.tmp/batch-3/003B/agent/` 自用临时文件；14 个只读输入哈希零漂移；`git status` 中 `005B`/`010A`/`011A` 等他单文件由并行会话产生，未代修未触碰。
- 最终门禁检查（草稿后执行，脱敏摘要）：
  - `scripts/scan_leaks.py`：exit 0，`0 issues`；`scripts/workspace_audit.ps1`：exit 0，`122 documents checked, 0 issues`（`build`/`.tmp` 的 skipped 计数为既有及并行产物，未清理）；`git diff --check`：exit 0（仅他人已改文件的 LF→CRLF 警告，无 whitespace error）；收尾 `git status` 本单新增恰为 3 个白名单路径。
  - 新增文件自检（UTF-8 严格解码、LF、行尾空白 0、冲突标记 0、相对链接存在、Python AST 语法、工作流窄语法复核、交接 ≤90 行）：全部通过，exit 0，problems=[]，相对链接核对 4/4，本交接 59 行（≤90），工作流 62 行、测试 522 行。
- 仅回退本人变更的方法（未执行）：仅删除本单新增的 `.github/workflows/android-jvm.yml`、`tests/test_android_jvm_workflow.py`、`docs/plans/engineering-audit/batch-3/handoff-003B.md` 三个文件；如需清理本单日志可仅删 `.tmp/batch-3/003B/agent/` 子目录。切勿删除共享 `.tmp` 或其他目录。
