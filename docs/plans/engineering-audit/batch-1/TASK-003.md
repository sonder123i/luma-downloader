# TASK-003　Android JVM 离线入口与构建前提检查

你是微光下载器第一批四个并行执行者之一。请在 E:\link 的现有工作树直接完成本单，交付可复核的实际文件和验证结果。无需等待其他三单，不派生子任务，不做全仓审计。用中文交接。最终合并与复核由主控负责。

## 这次只允许你写这些文件

- android/tests/run_jvm.py（新增）
- android/tests/test_run_jvm.py（新增）
- docs/plans/engineering-audit/batch-1/handoff-003.md（你的独立交接，新增）
- .tmp/batch-1/003/ 下的独立运行子目录（仅临时输出，勿纳入交付）

以上路径相对仓库根。标为新增的文件如已存在，先确认是自己的续作，否则不覆盖，记录冲突并继续其他可做部分。不要顺手修白名单外的问题。原始 TASK-003 是长期任务卡，本单只执行下方明确列出的第一批范围。

## 同一工作树的操作规则

1. 先读 AGENTS.md、docs/NEXT.md、docs/DEVELOPMENT-RULES.md，按 docs/README.md 定向定位资料。只看 docs/plans/engineering-audit/18-TASK-CARDS.md 对应小节与 20-INDEPENDENT-REVIEW.md 相关段。开工先写一句通过条件。用 git rev-parse --short HEAD 和 git status --short --untracked-files=all 记录基线。预期为 7349831，若不同先核对相关差异，绝不切换或重置分支。
2. 记录自己目标文件是否存在和改前 SHA-256。对既有文件只做小补丁，写前核对未被别人改动。已有未提交内容属于用户。发现同文件并发修改就停止该文件，保留双方内容并报告。不运行 git add、commit、stash、restore、reset、clean 或推送。不格式化整个目录。
3. 公共 docs/NEXT.md 由主控合并后统一更新。你只写自己的交接。不要改 AGENTS.md、CI、发布工作流、依赖、签名、业务源码、既有测试、审计底稿和其他执行者文件。TASK-008 独占 docs/README.md 和四份历史文档，其他人只读。禁止把并行产生的其他文件当作自己的回退对象。
4. 不访问账号、个人资料、剪贴板、真实媒体和私密链接。禁止安装软件、联网下载、启动产品、构建发布包或操作设备。离线夹具仅允许本机回环。脚本先看再跑。只用项目虚拟环境和本机现有工具，不改持久环境。临时目录用本单专属路径加随机后缀，TEMP、TMP 等仅传给本次进程或子进程。使用 Python -B 并禁止子进程生成仓库缓存。失败两次后换证据定位，不反复盲试。
5. 其他会话可能尚未写完。不要依赖其他新文件，不主动编辑他人未完成的交接。独立交付，公共检查若因外部改动失败，列出路径及原因，勿越界修复。无法完成某项时继续独立部分，禁止用删除、跳过或放宽断言获得通过。

## 本单要交付什么

使现有三份 JVM 校验脚本能够通过一个入口按固定顺序执行，缺少工具时告诉开发者缺什么。把 Android 构建条件和 JVM 测试条件分开。交付实际可用的脚本、自测和交接中的后续 Gradle 接入建议。005 的 Windows 套件不属于你。012 独占设备、模拟器、APK 证据与场景矩阵。别修改 android/README.md、checks.json、build.py、Gradle 文件或任何 Wrapper，不运行 Gradle、构建、签名、ADB、模拟器或下载依赖。

## 实施细节

1. 定向查看 android/tests/check_parser.py、check_a09.py、check_range.py 及相关 Java 夹具的输出与退出路径。再看 android/build.py 的环境解析、android/build.gradle.kts、settings.gradle.kts、gradle.properties 内必要的版本设置。不要打印整份本地配置。确认 check_a09 已包含哪些旧套件，避免重复运行 check_a08。check_mux.py、fixture_https.py 不属于本单。
2. 用标准库实现命令。--list 列出 parser、a09、range，--doctor 做只读环境检查，--suite parser|a09|range|all 执行，--dry-run 与 --suite 配合只显示执行计划。无参数只显示用法并非零退出。--list 和预览必须在没有 JDK 时仍可用。all 按 parser → a09 → range，回环场景最后运行。无需调用 005 的脚本。
3. 环境检查只看必要工具。先核验 JAVA_HOME 指向的 java.exe、javac.exe 与主版本，再核对 PATH 中可用的同一 JDK。项目构建建议 JDK 21。若 JAVA_HOME 仍为 17 而 PATH 已有 21，应明确报告两者差异并优先给子进程用已核验的 21。不得硬编码个人安装目录，不能混用两个 JDK 的 java 和 javac。若只有其他 JDK，明确区分 JVM 夹具实际可否执行和 Android 构建要求。不要全局 setx。工具版本检查带超时，以脱敏标签取代用户路径。
4. --doctor 分栏打印 JVM 可用性、Android 构建配置声明和本机已发现条件。只读核对 Gradle 查找顺序、Wrapper 文件是否齐全、SDK 平台与 Build Tools 的本地可用性、Lint 现状。缺少 SDK、Wrapper、模拟器不能阻止纯 JVM 检查。结论限于探测，不能声称构建通过。列出后续固定 Wrapper、校验分发摘要、CI 最少权限和 Lint 基线的前置工作，不生成 CI 文件或配置。
5. 每项用 sys.executable -B 独立执行原脚本，固定 cwd、无 shell、环境副本和任务专用临时目录。不要修改原断言、Java 源或测试夹具。保留真实错误类别和退出码。检查 check_a09 的 JSON，核对六组名称及失败数，当前参考为 237 项。parser 参考为 10 行与 6 个路由用例，range 参考 14 个场景。以实际输出为准，摘要缺失、空执行或结构矛盾必须提示异常，不得写死 PASS。临时目录或路径含空格时仍应可用。
6. --suite 输出逐项结果和耗时。外层 0 全部成功，1 测试或运行失败，2 参数错误，3 只有环境受阻。混合失败优先返回 1。已确认的沙箱回环拒绝单列 BLOCKED，普通网络断言、编译失败、未确认的超时不能自动归为环境问题。缺条件也继续可执行项。避免重复编译与无休止重试。
7. 新自测只用 unittest 和 mock。覆盖错误 JAVA_HOME 与可用 PATH、java/javac 不配套、无 SDK 仍可跑 JVM、无 JDK、子进程非零、回环受阻、畸形 JSON、部分失败与受阻同时存在、预览不拉起进程、环境变量不泄漏。所有破坏性或缺环境情形用替身模拟。

## 验收顺序

    .\.venv\Scripts\python.exe -B -m unittest discover -s android/tests -p test_run_jvm.py -v
    .\.venv\Scripts\python.exe -B android/tests/run_jvm.py --list
    .\.venv\Scripts\python.exe -B android/tests/run_jvm.py --doctor
    .\.venv\Scripts\python.exe -B android/tests/run_jvm.py --suite all --dry-run
    .\.venv\Scripts\python.exe -B android/tests/run_jvm.py --suite all

真实 all 只执行一次，若仅回环受阻按环境规则处理，只复验该单项。交接列 JDK 实际选择、三个脚本各自结果与实测用时、构建环境差距、后续 CI 可直接调用的命令。未编译 APK、未运行 Gradle、未验设备要明确列出。

## 统一收尾与交接

先写交接草稿，再运行以下只读检查，填回结果。PowerShell 中每条原生命令后立即检查 $LASTEXITCODE，脚本异常也按失败处理。会话在仓库根执行。

    .\.venv\Scripts\python.exe -B scripts\scan_leaks.py
    .\scripts\workspace_audit.ps1
    git diff --check
    git status --short --untracked-files=all

另用虚拟环境逐一检查自己新增文件的 UTF-8、行尾空白、本地链接或脚本语法。git diff --check 看不到未跟踪文件，默认泄漏扫描也不保证覆盖 tests。只报告脱敏位置。禁止为检查而暂存。核对每个改动与白名单，明确区分自己的变更、既有改动和其他会话变更。

把以下内容写入 docs/plans/engineering-audit/batch-1/handoff-003.md，建议不超过 100 行。缺项必须写原因，不要粘贴长日志或整份 diff。

- 任务 ID、基线 HEAD、时间、结论（离线通过 / 部分完成 / 受阻）及一句话范围。
- 自己新增或修改的每个相对路径、用途、改前与改后 SHA-256。新增写 NEW，交接自身及临时文件免自哈希。
- 关键行为、接口和取舍，列出复核所需的文件、符号或行号。列明对其他任务的依赖和禁止推断的结论。
- 验收表逐项列出可重跑命令、预期、实际、退出码、耗时及 PASS / FAIL / BLOCKED / NOT_RUN。静态检查标明静态，未执行项不填虚假退出码。模拟失败与真实失败分开。
- 未验证项、阻塞与恢复条件、建议下一步、只撤回本单改动的办法（不执行回退）。指出最希望主控复核的两个风险。
- 本单结束只在聊天中返回任务 ID、结论、文件清单、测试数字、阻塞和交接路径。不要声称完成全部长期任务或已经获准发布。
