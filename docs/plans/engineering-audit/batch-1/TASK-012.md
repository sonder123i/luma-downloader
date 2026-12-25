# TASK-012　A11 验收环境盘点和设备测试演练准备

你是微光下载器第一批四个并行执行者之一。请在 E:\link 的现有工作树直接完成本单，交付可复核的实际文件和验证结果。无需等待其他三单，不派生子任务，不做全仓审计。用中文交接。最终合并与复核由主控负责。

## 这次只允许你写这些文件

- docs/plans/engineering-audit/batch-1/a11-environment.md（新增）
- docs/plans/engineering-audit/batch-1/a11-cases.csv（新增）
- docs/plans/engineering-audit/batch-1/handoff-012.md（你的独立交接，新增）
- .tmp/batch-1/012/ 下的独立运行子目录（仅临时输出，勿纳入交付）

以上路径相对仓库根。标为新增的文件如已存在，先确认是自己的续作，否则不覆盖，记录冲突并继续其他可做部分。不要顺手修白名单外的问题。原始 TASK-012 是长期任务卡，本单只执行下方明确列出的第一批范围。

## 同一工作树的操作规则

1. 先读 AGENTS.md、docs/NEXT.md、docs/DEVELOPMENT-RULES.md，按 docs/README.md 定向定位资料。只看 docs/plans/engineering-audit/18-TASK-CARDS.md 对应小节与 20-INDEPENDENT-REVIEW.md 相关段。开工先写一句通过条件。用 git rev-parse --short HEAD 和 git status --short --untracked-files=all 记录基线。预期为 7349831，若不同先核对相关差异，绝不切换或重置分支。
2. 记录自己目标文件是否存在和改前 SHA-256。对既有文件只做小补丁，写前核对未被别人改动。已有未提交内容属于用户。发现同文件并发修改就停止该文件，保留双方内容并报告。不运行 git add、commit、stash、restore、reset、clean 或推送。不格式化整个目录。
3. 公共 docs/NEXT.md 由主控合并后统一更新。你只写自己的交接。不要改 AGENTS.md、CI、发布工作流、依赖、签名、业务源码、既有测试、审计底稿和其他执行者文件。TASK-008 独占 docs/README.md 和四份历史文档，其他人只读。禁止把并行产生的其他文件当作自己的回退对象。
4. 不访问账号、个人资料、剪贴板、真实媒体和私密链接。禁止安装软件、联网下载、启动产品、构建发布包或操作设备。离线夹具仅允许本机回环。脚本先看再跑。只用项目虚拟环境和本机现有工具，不改持久环境。临时目录用本单专属路径加随机后缀，TEMP、TMP 等仅传给本次进程或子进程。使用 Python -B 并禁止子进程生成仓库缓存。失败两次后换证据定位，不反复盲试。
5. 其他会话可能尚未写完。不要依赖其他新文件，不主动编辑他人未完成的交接。独立交付，公共检查若因外部改动失败，列出路径及原因，勿越界修复。无法完成某项时继续独立部分，禁止用删除、跳过或放宽断言获得通过。

## 本单要交付什么

完成环境证据盘点和后续拿到设备即可执行的测试手册。设备操作不在本轮授权内。可判定“准备工作离线通过”，真机与模拟器结果必须独立标为 NOT_RUN 或 BLOCKED，禁止写成 A11 实机通过。不改 android/checks.json、android/README.md、android/tests、现存 APK 或测试包。003 独占 JVM 和构建工具检查，无需运行它的脚本。

## 只读盘点

1. 定向看 android/README.md、android/checks.json、android/AndroidManifest.xml、android/build.gradle.kts、docs/PROJECT-STATE.md 中 A10 与 Android 15 记录，及 docs/plans/ANDROID-OSS-RESEARCH.md 的验收段。区分源码配置、已有二进制、历史验收和本次实际测量。不能将 96 MiB 二进制夹具当成可播放样片。
2. 仅定位 build/a11/Link-A11-android.apk。若存在，仅读大小、SHA-256 和 ZIP 条目中的 ABI。优先使用已安装 SDK 的 aapt dump badging、apksigner verify --verbose --print-certs、zipalign -c -P 16 4，先核命令是否可用。只提取包名、versionName、versionCode、min/target、签名方案、公有证书 SHA-256、开发签名标志和对齐结果，禁止复制身份字段、完整证书、密钥或配置。禁止重签、解包执行、重建或上传。工具缺失时分项记录，别安装。对齐检查不能代替 ELF 和设备运行验证。
3. 仅读取必要的 SDK system-images、platforms、build-tools 目录名及目标 system.img 是否存在，SDK 可从已有环境变量或本机 E:\AndroidSdk 定位。不要遍历用户主目录、打印 local.properties、列出设备、读取 AVD 私有数据、执行 adb 或启动模拟器。预期可能有 API 30、35 镜像。存在镜像只能确认文件存在，不能据此推断能启动。未找到只写“在已查位置未发现”。不能用“没有设备”替代“未获本轮操作授权”。
4. 在 a11-environment.md 分表写源码预期、现存 APK 实测、旧 A10 证据、当前设备证据和待补项。分开列 Android 10/API 29 下限、Android 11/API 30、Android 15/API 35、Android 16/API 36、ARM64 国内厂商机。写明资格条件、隔离方式、必要授权、应捕获的脱敏证据、停止条件和恢复方法。仅设计后续操作，不实际执行。不提供会覆盖用户安装、清数据、修改全局系统设置的可直接运行命令。

## 测试矩阵要求

用 UTF-8 标准 CSV，第一行严格为以下字段。每条用例唯一编号 A11-001 起，所有单元格用 csv.writer 等可靠方式处理逗号与引号，不用公式，不写真实 URL。每行给出可重复步骤、具体可观察结果、失败信号、隔离清理和证据，不能只写“正常”。

    id,scenario,platform,evidence_type,scope,preconditions,steps,expected,failure_signal,evidence_required,cleanup,status,actual,blocker

evidence_type 用 EMULATOR 或 PHYSICAL。scope 用 CURRENT（已有功能）、REGRESSION（异常保护）、FUTURE（尚未实现或需新版本）。status 仅 NOT_RUN 或 BLOCKED，actual 留空。BLOCKED 必须有具体原因和恢复条件。预期行为与实测结果严格分栏。设备型号用匿名类别，不收集序列号、账号、剪贴板或私人文件。

至少覆盖下列组别。每个独立失败模式拆为可单独复测的行，至少 18 行有效用例。

- Android 10 最低版本首装、Android 15/16 安装启动、国内厂商 ARM64 锁屏。开发签与正式签分开，同签双版本升级保留记录，异签拒绝覆盖仅设计在隔离环境验证。
- 系统分享冷启动与已打开时再次分享、重复提交、选对 B 站单个分 P 和画质。多选第 2、8、60 集及筛选后保留选择属于后续能力，先查 A11 是否支持，不把愿望写成当前缺陷。
- 合成直链已加密与未加密分别测试，暂停、进程被回收、用户强停、断网、Wi-Fi 切移动网络、服务器内容变化。区分重开见到记录、可重建请求、实际按字节续传，核对请求偏移和成品摘要。
- Android 15 前台服务超时、通知权限拒绝、锁屏长下载。区分自然超时和专用模拟环境的缩短超时。预期写明可见状态、已保存进度和手动恢复，不承诺永不终止。
- 媒体库发布前中断、发布后索引写入前中断、权限异常导致 URI 不可读、同名成品和空间不足。需要专门故障注入点的用例标受阻并注明待 TASK-001 提供。不得靠手工时机猜测已触发。
- 使用授权或自制超过一小时的双轨媒体，核对尾帧、末段声音、轨道时长及截断反例。另测 SAF 授权过期、字体放大与宽屏。保留原文件，清理仅限以后经授权明确归属本次的夹具。

## 验收

用虚拟环境 csv.DictReader 读取，断言表头顺序、列数、唯一连续编号、枚举、必填内容、actual 全空、BLOCKED 原因、至少 18 条和两种证据类型均存在。报告按 scope/status 统计，并抽查至少三个用例能否照步骤执行和判断。把可复跑的校验命令写进环境手册。交接逐项区分 APK 实测、源码推断、历史证据、待设备验证，并列出第一轮最优先执行的五个用例 ID。

## 统一收尾与交接

先写交接草稿，再运行以下只读检查，填回结果。PowerShell 中每条原生命令后立即检查 $LASTEXITCODE，脚本异常也按失败处理。会话在仓库根执行。

    .\.venv\Scripts\python.exe -B scripts\scan_leaks.py
    .\scripts\workspace_audit.ps1
    git diff --check
    git status --short --untracked-files=all

另用虚拟环境逐一检查自己新增文件的 UTF-8、行尾空白、本地链接或脚本语法。git diff --check 看不到未跟踪文件，默认泄漏扫描也不保证覆盖 tests。只报告脱敏位置。禁止为检查而暂存。核对每个改动与白名单，明确区分自己的变更、既有改动和其他会话变更。

把以下内容写入 docs/plans/engineering-audit/batch-1/handoff-012.md，建议不超过 100 行。缺项必须写原因，不要粘贴长日志或整份 diff。

- 任务 ID、基线 HEAD、时间、结论（离线通过 / 部分完成 / 受阻）及一句话范围。
- 自己新增或修改的每个相对路径、用途、改前与改后 SHA-256。新增写 NEW，交接自身及临时文件免自哈希。
- 关键行为、接口和取舍，列出复核所需的文件、符号或行号。列明对其他任务的依赖和禁止推断的结论。
- 验收表逐项列出可重跑命令、预期、实际、退出码、耗时及 PASS / FAIL / BLOCKED / NOT_RUN。静态检查标明静态，未执行项不填虚假退出码。模拟失败与真实失败分开。
- 未验证项、阻塞与恢复条件、建议下一步、只撤回本单改动的办法（不执行回退）。指出最希望主控复核的两个风险。
- 本单结束只在聊天中返回任务 ID、结论、文件清单、测试数字、阻塞和交接路径。不要声称完成全部长期任务或已经获准发布。
