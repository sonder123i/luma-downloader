# 18 任务卡（可直接交给另一个 AI 执行）

- 基线：`main@7349831`（2026-12-24）。行号/路径为审计时证据，执行前请用 `rg` 重新确认（代码可能已前进）。
- 每张卡只列该任务需要的边界；卡片之外改动应拒绝或另行拆卡。禁止修改 `D:\luma`、真实用户数据、现有发布资产与密钥材料。
- “执行模型建议”为最小建议：廉价模型=批量/机械/文档；常规模型=单模块实现+测试；高级模型=跨模块协议/数据结构/高回归风险设计。所有卡片均需独立复核（等级见末尾字段）。

## TASK-001 Android 成品发布-索引对账与待发布记录

### 目标
消除 `MediaStore` 已发布成品但任务索引未写入的崩溃窗口，保证重启/刷新后不重复下载、不产生重复成品。

### 当前证据
`android/src/app/link/mobile/TransferService.java:419-448` 清除 `IS_PENDING` 发布后，`:453-462` 才写 SharedPreferences 且忽略 `commit()` 返回值；`LinkViewModel.kt:1024-1060,1287-1300` 在缺 `$id.file` 时可能仍将任务视为可恢复/不可打开。关联 `REL-001`、`ARCH-009`、`AND-004`。

### 允许修改范围
`android/src/app/link/mobile/TransferService.java`、`TaskIndex.java`、`TaskSnapshot.java`、`android/compose/app/link/mobile/LinkViewModel.kt` 中任务完成/对账相关方法及对应 `android/tests/` 测试。

### 禁止修改范围
Windows 代码；下载协议/解析逻辑；已有下载目录中用户文件；签名、targetSdk、Gradle 配置；不删除/覆盖 MediaStore 中已存在成品；不改 UI 视觉。

### 前置依赖
无代码前置；字段命名与 TASK-002 的任务计划 Schema 对齐。

### 实施建议
发布前持久化最小“待发布记录”（任务 id、名称、大小/摘要、目标 URI/目录、阶段）；清除 `IS_PENDING` 后检查 `commit()` 返回值，失败则保留待发布记录与暂存并标可重试；启动/任务刷新时对带待发布记录但缺 `$id.file` 的任务，先核对 MediaStore 条目再补记完成或提示人工处理，不直接重下。

### 必须保持的现有行为
MediaStore `Download/Link` 输出位置与 `IS_PENDING` 流程；已加密直链的恢复入口；完成时清理 `.sealed` 与临时文件的语义（仅在确认已发布且索引写入成功或已生成待对账记录后清理）；WAV/分轨合并现有输出不变。

### 需要补充的测试
JVM 测试：①`commit()` 返回 false 时保留可对账状态、不删除暂存；②模拟发布后重启，缺 `$id.file` 的待发布记录可对账为完成且不重复下载；③正常路径行为不变；真机/模拟器后续验证（见 TASK-012）。

### 验收命令
`python android/tests/check_parser.py`；`python android/tests/check_a09.py`；新增 JVM 测试（随任务加入 `android/tests/` 或 Gradle test task）；`git diff --check`。

### 通过条件
新增测试全过且现有 Android 离线检查保持通过；代码中 `commit()` 返回值被检查；不存在“清除 IS_PENDING 后无持久记录即直接重下”的路径；报告记录尚未真机验证的边界。

### 回退方式
单任务自身提交可整体 revert；新增持久化键为可选字段且旧记录缺字段时走原兼容分支。

### 执行模型建议
常规模型（状态机与持久化需仔细审阅）。

### 复核要求
需要独立高级复核；合并后需在 Android 真机/模拟器补一次发布中断演练（TASK-012）。

## TASK-002 Android 任务计划持久化与重启恢复

### 目标
让进程被回收后，B 站分集/画质、SAF 文档、带选项直链等未完成任务可恢复或给出明确一步重选提示，而不是全部丢失。

### 当前证据
`TransferService.java:25-27` 的 `pending`/`queue` 仅内存，`:183-187` 只写 `sealed/wifi/pan/name/doc/time`；`LinkViewModel.kt:1128-1148` 只支持 `sealed` 直链恢复。关联 `REL-002`、`XPLAT-004`、`AND-004`、`ARCH-010`。

### 允许修改范围
`TransferService.java`、`LinkViewModel.kt`、`TaskIndex.java`、`ResumeLink.java`、`LinkPlanner.java`（如需任务计划模型）及 Android 测试。

### 禁止修改范围
默认不把原始 URL/令牌/123 会话持久化到明文存储（保持 `sealed` 与 Keystore 边界）；不改 Windows；不新增权限；不改 UI 布局。

### 前置依赖
TASK-001（发布对账状态字段）；共享任务阶段/动作枚举可参考 `docs/plans/engineering-audit/07-CROSS-PLATFORM-ANALYSIS.md`。

### 实施建议
定义可持久化的“用户确认计划”（来源类型、作品/分集 id、画质/选项、目标目录、是否需要重授权），与临时地址/令牌分离；启动时对 unfinished 任务分类：可重建→置暂停/待继续并提示重新解析/授权；不可重建→明确显示原因与重选入口；保持加密直链原恢复路径。

### 必须保持的现有行为
不持久化敏感原链接/令牌；同一任务不自动重复下载；已暂停/完成/旧版记录展示兼容；SAF 权限失效时有明确提示。

### 需要补充的测试
JVM 测试：未加密 B 站/SAF/带选项任务重启后的分类与提示；`sealed` 直链恢复回归；重复启动/多次恢复幂等；未知字段向后兼容。

### 验收命令
`python android/tests/check_parser.py`；`python android/tests/check_a09.py`；新增 JVM 测试；`git diff --check`。

### 通过条件
重启后不存在“参数丢失且无提示”的未完成任务；敏感信息不落盘（用 grep/测试检查 SharedPreferences 写入集合）；现有检查通过。

### 回退方式
新增持久化字段独立前缀并受版本号保护；revert 后旧记录按原有“仅 sealed 可恢复”处理。

### 执行模型建议
高级模型（隐私/恢复语义与跨文件改动）。

### 复核要求
必须高级复核；最终恢复行为需真机/模拟器验证（TASK-012）。

## TASK-003 Android 标准 Gradle / JVM 测试 / CI / Lint 基线

### 目标
让 Android 工程可以在干净机器复现构建与测试，并进入统一 CI 门禁。

### 当前证据
`android/build.gradle.kts:3-6,68-70,79-93` 无 Wrapper、硬编码版本、`abortOnError=false`；`android/build.py` 依赖环境变量/系统 Gradle；无 Android CI job；`android/checks.json` 停在 A10；无 Android 许可清单。关联 `OSS-002`、`CICD-006/007`、`AND-003/008`、`TEST-006/007`、`AND-010`、`OSS-006`、`CICD-004`。

### 允许修改范围
`android/build.gradle.kts`、`android/settings.gradle.kts`、新增 `android/gradle/wrapper/*`、`gradlew*`、`android/gradle/libs.versions.toml`、`android/build.py`、`android/tests/` 聚合入口、`.github/workflows/`（新增 Android job）、`android/README.md` 与 `THIRD-PARTY-NOTICES.md` 的 Android 部分、`.github/dependabot.yml`。

### 禁止修改范围
业务 Kotlin/Java 功能逻辑（除为测试可运行所需的最小构建配置）；不改发布签名与 targetSdk（由 TASK-004 决定）；不改 Windows 工作流行为；不一次性引入 detekt/ktlint/Renovate 等未评估工具。

### 前置依赖
无（与 TASK-004 的 targetSdk 决策解耦；如同时改 `build.gradle.kts` 需协调）。

### 实施建议
提交固定版本 Gradle Wrapper 与校验和；用版本目录集中依赖；把 `check_parser.py`/`check_a09.py` 的纯 Java 断言迁为 Gradle JVM 测试或单一 Gradle task，保持旧脚本暂可运行；`lint` 先设基线（`baseline` 文件）并阻断新增；在 CI 增加 Android job（只读权限、无密钥）；生成 A11 的 `checks.json` 与 Android 第三方许可清单（可由脚本生成）；Dependabot 加 `gradle` 生态。

### 必须保持的现有行为
现有 APK 构建输出路径/文件名与 `android/build.py` 对外命令兼容（或提供迁移提示）；当前所有离线断言语义不变；A11 `versionCode/versionName` 不改。

### 需要补充的测试
Gradle Wrapper 在干净环境构建通过；JVM 测试数量与旧脚本断言数对应；lint 基线在无新增问题时不失败；CI job 本地等价命令可复跑。

### 验收命令
`python android/tests/check_parser.py`；`python android/tests/check_a09.py`；`python android/build.py`（如需构建，确认环境变量）；新增 Gradle/CI 命令随任务记录；`.\\.venv\\Scripts\\python.exe scripts\\scan_leaks.py`。

### 通过条件
干净环境按 README 一条命令通过构建与 JVM 检查；CI 出现 Android job 且通过；`lint` 不再对既有问题全量忽略、对新增问题失败；无硬编码敏感信息。

### 回退方式
按提交拆分（Wrapper/版本目录、测试迁移、CI、lint 基线分别提交），可单独 revert；旧 `build.py` 在迁移期保留。

### 执行模型建议
常规模型。

### 复核要求
需要独立复核；不涉及真实签名密钥。

## TASK-004 Android 发布签名、targetSdk 与升级链

### 目标
使 Android 正式分发具备明确、可验证的发布身份和系统兼容基线，避免调试签名误发与 Play 政策阻断。

### 当前证据
`android/build.gradle.kts:12-20` `targetSdk 35`；官方 Play 目标 API 页（2026-12-24 访问，见 `08-ANDROID-READINESS.md` 第 1 节）要求新应用/更新自 2026-08-31 起 target API 36；`build.gradle.kts:32-59` Release 使用 `signingConfigs.dev` 并在缺密钥时回退；`android/build.py:70-78,95-103` 自动生成开发 keystore、`apksigner verify` 不校验证书指纹。关联 `AND-001`、`AND-002`、`AND-011`。

### 允许修改范围
`android/build.gradle.kts`、`android/build.py`、签名/构建相关文档与模板（不写真实口令/密钥）、Android 发布校验脚本与测试。

### 禁止修改范围
不得提交真实 keystore、口令或私钥；不得改动现有用户数据/已安装应用；不得在未决定分发渠道前擅自上调 targetSdk 或切正式签名。

### 前置依赖
**负责人/高级架构师先决策**：分发渠道（Google Play / 国内商店 / 侧载）与正式签名保管方式。可先做“缺失密钥即失败、证书指纹校验、dev/release 分离”的代码准备。

### 实施建议
发布构建从环境变量或仓库外受保护 properties 读取 keystore，缺失即失败，移除 release 的 debug 回退与自动生成；构建后输出并核对证书 SHA-256 指纹；dev 构建与 release 明确隔离；若上 Play，评估 targetSdk 36 与 Android 15/16 行为变更并配回归清单；输出旧开发签名包迁移说明。

### 必须保持的现有行为
开发构建仍可由维护者本地完成（不要求正式密钥）；现有 `applicationId`/版本号在未迁移前不变；不改变下载/存储逻辑。

### 需要补充的测试
无正式密钥时 release 任务失败且不产出 debug 签名包；错误指纹被校验拒绝；开发构建回归；targetSdk 调整后的清单/权限检查（如决策为 36）。

### 验收命令
`python android/build.py`（开发构建仍通过）；新增 release 校验脚本/测试；`git grep -nE 'storePassword|keyPassword' -- android` 人工检查无真实口令；`bash`/`grep` 检查构建产物用 `apksigner verify --print-certs`（由维护者环境执行）。

### 通过条件
仓库内无真实签名材料；release 缺失密钥明确失败；正式签名指纹校验可重复；分发渠道与 targetSdk 结论有文档记录与负责人批准。

### 回退方式
构建配置改动按提交可 revert；正式签名切换本身不可逆，必须先保留旧开发签名包与升级迁移方案，不在未批准前执行。

### 执行模型建议
高级模型（发布安全与兼容决策）+ 负责人拍板。

### 复核要求
必须高级复核；发布前需真机安装升级演练。

## TASK-005 统一测试套件入口与 CI 核心集扩充

### 目标
让开发者/AI 用一条命令知道该跑什么测试，并让核心可靠性测试真正进入 CI。

### 当前证据
`tests/` 194 个 `test_*.py`，`ci.yml:48-91` 仅 15 个、`release.yml:106-122` 仅 16 个、`CONTRIBUTING.md:30-34` 仅 4 个；`scripts/check.py:42` 将 `BLOCKED` 仍退出 0；固定 `.tmp` 路径污染（`TEST-004`）；无覆盖率（`TEST-005`）。关联 `TEST-001`、`OSS-003`、`AI-003`、`TEST-002/003/004/005/008/009/010`、`CICD-010`。

### 允许修改范围
新增 `scripts/gate.py`（或按 `06-QUALITY-GATES-PROPOSAL.md` 实现 `dev.ps1` 中 test/check 子集，二选一并统一）；`.github/workflows/ci.yml`、`release.yml` 的测试步骤；`CONTRIBUTING.md` 门禁命令；`data`/`docs/TEST-MAP.md`（若采纳）；相关测试夹具隔离修复。

### 禁止修改范围
不得弱化/删除现有断言或跳过测试来让门禁变绿；不改业务源码；不改变 release 发布目标绑定逻辑；不新增依赖除非必要且说明理由。

### 前置依赖
无；可分批：先套件入口 + 把现成通过的模块加入 CI，再处理 `BLOCKED` 语义与污染。

### 实施建议
以数据表定义 `fast`（改动直接相关）/`module`/`frozen` 套件；CI/Release/CONTRIBUTING 引用同一列表；优先加入 `test_fault_injection`、`test_queue_regression`、`test_business_audit_regressions`、`test_public_network`、`test_output_pipeline`、`test_core_update_prefs`、`test_r2_mirror` 等（先在本地/一次 CI 验证耗时与稳定性）；明确退出码：0=PASS，非 0=FAIL，BLOCKED/SKIPPED 不得伪装通过；CI 内联 workspace audit 改为调用脚本或保持单源。

### 必须保持的现有行为
现有门禁仍能阻止泄漏/根目录卫生/`uv sync --locked` 失效；不删除旧测试；`tests.test_tray_coalesce` 独立进程约束继续遵守；不改变产品代码。

### 需要补充的测试
故意失败的套件返回非 0；BLOCKED 场景返回独立状态；`-Changed` 映射到相关模块；CI 单次核心集耗时记录（如实测，不编造）。

### 验收命令
`.\\.venv\\Scripts\\python.exe scripts\\scan_leaks.py`；`powershell -ExecutionPolicy Bypass -File scripts\\workspace_audit.ps1`；`.\\.venv\\Scripts\\python.exe scripts\\gate.py --suite fast`（新增后）；`$env:QT_QPA_PLATFORM='offscreen'; .\\.venv\\Scripts\\python.exe -m unittest ...`（现有单模块）。

### 通过条件
本地与 CI 跑同一固定核心集；新增核心模块在 CI 通过；门禁状态区分清晰；CONTRIBUTING 与实际命令一致。

### 回退方式
套件表与工作流步骤按提交可回退；先保留旧步骤直到新入口稳定。

### 执行模型建议
常规模型（工作流/门禁配置与脚本）。

### 复核要求
需独立复核（确认没有通过删测试/弱化断言过关）。

## TASK-006 Release 强制真实安装验收与版本/渠道收口

### 目标
让正式 Release 只有在同一候选的真实安装/卸载验收通过后才发布，并消除版本硬编码与误发渠道风险。

### 当前证据
`release.yml:106-266` 未安装真实 `Luma-Setup.exe`；`acceptance-install.yml:3-4` 仅手动且 `github.ref == refs/heads/main`；`acceptance_install_check.py` 与工作流硬编码 `0.1.0`（`CICD-003`）；`release.yml:7` 手动 `channel` 默认 `stable`（`CICD-005`）；`release_meta.py:17` 固定 `uv.lock` 摘要与 Dependabot 更新冲突（`CICD-002`）；无自动回滚（`CICD-009`）。关联 `CICD-001/002/003/005/009`、`TEST-011`。

### 允许修改范围
`.github/workflows/release.yml`、`.github/workflows/acceptance-install.yml`、`scripts/acceptance_install_check.py`、`scripts/luma_installer.iss` 中版本占位参数（如必要）、`release_meta.py` 提示逻辑、发布文档（`docs/R2-MIRROR.md`/`docs/WINDOWS-RELEASE-CHECKLIST.md` 仅必要说明）。

### 禁止修改范围
不改安装器产品逻辑（除版本参数传递）；不改已有线上 Release/资产；不触发真实正式发布或推送 tag 作为测试；不删除 `release_meta` 的固定摘要门禁（可改进流程但不得弱化）。

### 前置依赖
无；需要一次**测试通道/预发布 tag**在获授权后演练（不是正式 tag）。

### 实施建议
在 `gh release create` 前增加构建后真实安装/卸载验收步骤（隔离目录/临时数据，复用 `acceptance_install_check.py` 核心检查，禁止触碰用户数据/真实安装目录），失败即终止；版本从 tag/`pyproject.toml` 读取传参，去除脚本与工作流中的 `0.1.0` 字面量；`workflow_dispatch` 的 `channel` 改为由 tag 推导或要求显式确认，预发布 tag 不得走 stable；为 Dependabot/锁文件更新提供 `release_meta` 摘要刷新说明或 CI 预检；记录发布失败回滚步骤（保留上一稳定 tag/资产）。

### 必须保持的现有行为
tag checkout、`HEAD == tag^{commit}`、远端 tag SHA 校验、版本一致性、`--source-sha`/`--target` 绑定、签名清单与 R2 可失败回退语义；不改变资产文件名与校验清单。

### 需要补充的测试
`tests.test_inno_setup`、`tests.test_installer_ui`、`tests.test_update_manifest`、`tests.test_updater_bridge` 更新/保持通过；针对 channel 推导与版本参数化的单测；一次获授权的测试 tag 演练记录（不合并任何正式发布）。

### 验收命令
`$env:QT_QPA_PLATFORM='offscreen'; .\\.venv\\Scripts\\python.exe -B -m unittest tests.test_setup_uninstall tests.test_inno_setup tests.test_installer_ui tests.test_update_manifest tests.test_updater_bridge`；`.\\.venv\\Scripts\\python.exe -B -m link_downloader.release_meta`；`git diff --check`。

### 通过条件
workflow 静态检查通过；Release job 在 `gh release create` 前必跑真实安装/验收且失败关闭；无硬编码候选版本；手动/预发布 tag 不会误发 stable；演练记录（预发布通道）全绿且已清理临时 Release/tag。

### 回退方式
工作流改动可 revert；演练 Release/tag 可删除；保留旧发布路径直到新步骤演练通过。

### 执行模型建议
常规模型（工作流与验收脚本）；发布演练需负责人授权。

### 复核要求
需要独立复核；发布相关变更需在隔离 runner 验证，不得仅本地静态检查。

## TASK-007 双端共享契约与测试向量最小层

### 目标
用语言无关的契约与测试向量降低 Windows/Android 规则漂移，为后续共享评估提供可靠基线，不迁移技术栈。

### 当前证据
唯一共享夹具 `tests/fixtures/share-import.json`（10 行）；两端 URL 规范化/命名/冲突/去重/错误码/状态文案/脱敏/私网校验/网盘协议各自实现或缺失。关联 `XPLAT-001/002/003/005/006/007/008/009/010`、`OSS-008`、`TEST-010`。

### 允许修改范围
新增共享契约目录（例如 `contracts/` 或 `docs/contracts/` 与 `tests/fixtures/contracts/`）、Windows/Android 各自的**轻量映射与测试适配**（读取同一向量校验现有函数输出），相关文档与测试；不改变现有模块对外行为（除修正与既有文档/规则不一致处并单独说明）。

### 禁止修改范围
不共享/复制大段业务实现；不改下载协议/UI 行为；不引入 Chaquopy/Go Android/yt-dlp Android 等运行方案；不改第三方项目代码；不重写现有解析器。

### 前置依赖
无代码前置；字段设计参考 `07-CROSS-PLATFORM-ANALYSIS.md` 与 TASK-001/002 的任务状态字段。

### 实施建议
先选 3–5 项高价值、低争议契约：分享/URL 归一化与来源识别、文件名清理/冲突/去重规则、任务阶段/动作枚举、错误码与重试分类、日志脱敏规则；写 JSON Schema/枚举 + 两端共用测试向量；为当前实现补适配测试，发现差异先记录并标 `BLOCKED`/建议，不静默改行为；视频/分集/输出计划 Schema 作为第二批。

### 必须保持的现有行为
Windows/Android 现有用户可见行为不因契约测试而改变（除非修复明确 bug 且独立提交）；既有 `share-import.json` 读取兼容；敏感信息向量只用合成脱敏数据。

### 需要补充的测试
两端各自读取同一向量并验证输出；新增能力/字段的向量覆盖；Windows 测试与 Android JVM 检查同时通过。

### 验收命令
`$env:QT_QPA_PLATFORM='offscreen'; .\\.venv\\Scripts\\python.exe -m unittest tests.test_queue_regression tests.test_next_ui_contracts`（现有）；`python android/tests/check_parser.py`；`python android/tests/check_a09.py`；新增契约测试命令随任务文档记录。

### 通过条件
至少 5 类契约有版本化 Schema/枚举与真实跨端测试读取；`data`/文档写明未覆盖能力；未引入新的重复实现或第三方依赖。

### 回退方式
新增契约目录与适配测试独立提交，可单独 revert；不改现有数据格式时无迁移风险。

### 执行模型建议
高级模型（契约边界与字段命名）；样本/向量补充可交廉价模型。

### 复核要求
需要高级复核（尤其任务状态、隐私与错误码契约）。

## TASK-008 状态文档单一来源与 AI 上下文收口

### 目标
让新会话/AI 在最短上下文内确定“现在是什么状态、该跑什么测试、历史在哪里”，消除多源冲突与误读历史。

### 当前证据
`AI-001`（NEXT/README 为 0.1.0，PROJECT-STATE/MASTER-PLAN/ROADMAP/LINK-HANDOFF 仍 0.0.0/preview）；`AI-002`（入口扇出 38 链接）；`AI-004/005/006/007/008/009/010`。已有 `10-CONTEXT-ENGINEERING.md` 与 `11-SKILLS-PROPOSAL.md` 方案。

### 允许修改范围
`AGENTS.md`（仅在获得授权时）、`docs/NEXT.md`、`docs/README.md`、`docs/PROJECT-STATE.md`、`docs/MASTER-PLAN.md`、`docs/LINK-HANDOFF.md`、`ROADMAP.md`、`docs/plans/engineering-audit/09/10/11` 衍生落地文档、新增局部 `AGENTS.md`（`link_downloader/`、`tests/`、`android/`）与 `docs/TEST-MAP.md`（可由脚本生成）；机器人主目录 Skills **不在仓库范围**，本轮只给合并方案不直接改。

### 禁止修改范围
不能删除历史内容/交接证据；不能改写已发布事实（版本、哈希、release-notes）；不能动其他会话未提交的现有 `docs/NEXT.md` 修改（先与其合并）；不修改业务源码与测试断言；不在仓库外安装/修改全局 Skills。

### 前置依赖
无；建议在 TASK-005 的 TEST-MAP 输出接口确定后一起落。

### 实施建议
1) 明确 `docs/NEXT.md` 为唯一“当前状态”，发布事实以 `pyproject.toml`+tag+release-notes 为准；给过期文档加“历史快照（截至 2026-12-20，勿作当前状态）”横幅或迁 `docs/history/`，保留原链接。2) 根 `AGENTS.md` 增文档优先级与读取预算（先 NEXT→TEST-MAP→模块 AGENTS）。3) 局部 `AGENTS.md` 各 ≤40–60 行：职责、入口、测试、禁止事项、常用命令。4) 机器生成 `docs/TEST-MAP.md` 与文档清单；不手工维护易漂移表格。5) 按 `11-SKILLS-PROPOSAL.md` 合并清单记录决策，不新建 8 套并行 Skill。6) 交接模板要求可复核证据（提交 SHA/命令输出/URL），减少只指向 `.tmp/` 的引用。

### 必须保持的现有行为
现有文档链接不失效（workspace_audit 0 问题）；历史记录可追溯；不强制增加大量文档；不破坏 `docs/README.md` 导航。

### 需要补充的测试
`workspace_audit.ps1` 0 问题；状态一致性脚本（可选）：检查“当前版本/发布状态”与 `pyproject.toml`/`brand.py`/`docs/NEXT.md` 一致并扫描未标历史的旧 `0.0.0` 当前断言。

### 验收命令
`powershell -ExecutionPolicy Bypass -File scripts\\workspace_audit.ps1`；`.\\.venv\\Scripts\\python.exe scripts\\scan_leaks.py`；`git diff --check`。

### 通过条件
新会话只读 `AGENTS.md`→`docs/NEXT.md`→`docs/TEST-MAP.md`→相关模块 `AGENTS.md` 即可定位状态与测试；旧文档不再被入口当作当前；workspace_audit 仍 0 issues；文档总数不因重复内容显著膨胀。

### 回退方式
文档改动独立提交可 revert；旧文档原文保留在历史或 git 历史中；不触碰业务运行路径。

### 执行模型建议
廉价模型（盘点/加横幅/模板）+ 常规模型复核链接与措辞。

### 复核要求
需要人工/高级快速复核：确认无历史被误删、无“当前状态”二义性。

## TASK-009 设计令牌单一来源与单色收敛

### 目标
消除设计令牌多源漂移，按负责人已确认的“克制、干净、单一色调”方向收敛核心控件多色渐变与硬编码；不改品牌图标、不重做 UI。

### 当前证据
`UI-001`（StageTokens.qml、tokens.py 旧蓝调 THEME_TOKENS、DESIGN_SYSTEM.md、Android LinkTheme.kt 四套来源）；`UI-002`（`SpectrumEdge.qml` 五色、`CommandDock.qml` 四色 aurora、`TransferRow.qml` 三色进度条、`PosterStage.qml` EnergyRim 等，`UI-002` 为 P2）；`UI-003`（QML 141 处十六进制色/102 处字号字面量；Android 213 处字面 dp/sp）；`UI-004/005`（重复 Label/Action、业务规则入 QML）；`UI-007`（队列岛键盘可达性）。详见 `13-DESIGN-SYSTEM-AUDIT.md`。

### 允许修改范围
`link_downloader/next_ui/qml/`（含 `StageTokens.qml` 与相关组件）、`link_downloader/next_ui/tokens.py`、`design/next_ui/DESIGN_SYSTEM.md`、Android `ui/theme/` 与相关 Compose 颜色定义、QML/UI 离屏测试。

### 禁止修改范围
**禁止改动 Luma 品牌图标/徽章**（`link_downloader/assets/luma-*.svg`/`luma.ico`、`android/res/drawable/ic_luma_mark.xml`）；不改布局结构与功能交互；不引入彩虹/多色渐变新风格；不改业务逻辑/下载行为；Android 不迁移到新 UI 框架。

### 前置依赖
负责人视觉方向已明确；无代码前置；建议先冻结令牌再逐控件替换（可分两个提交：令牌源收敛、视觉收敛）。

### 实施建议
以 `StageTokens.qml` 当前中性色为唯一真源，标注/移除未消费的 `THEME_TOKENS` 蓝调值（先确认无引用）；文档改为引用令牌表而非复制色值；把 `SpectrumEdge`/`CommandDock`/进度条/Aurora/EnergyRim 收敛为单色/低饱和层级与必要状态反馈；替换高价值重复硬编码；补队列岛键盘焦点与可访问名称；Android 先明确单色策略再改令牌，不动图标；不新增多套主题工具。

### 必须保持的现有行为
深浅/高对比三档主题与可读性（对比度）；QML 0 警告；功能/动效节奏不缺失状态反馈；Android 深浅主题可用；品牌图标/徽章零改动（可用哈希核对）。

### 需要补充的测试
现有 QML 离屏测试与 `test_next_ui_contracts`/`test_next_ui_integration` 保持通过；静态扫描断言核心组件无多色渐变常量（或引入受控白名单）；品牌图标文件哈希未变化；关键页面离屏截图人工对照（非自动视觉回归即可）。

### 验收命令
`$env:QT_QPA_PLATFORM='offscreen'; $env:QT_QPA_FONTDIR='C:\\Windows\\Fonts'; .\\.venv\\Scripts\\python.exe -m unittest tests.test_next_ui_contracts tests.test_next_ui_motion tests.test_next_ui_integration`；`powershell -ExecutionPolicy Bypass -File scripts\\workspace_audit.ps1`；`git diff --check`。

### 通过条件
仅一处令牌源被界面与文档引用；核心控件无多色渐变/彩虹光效；新增硬编码不再进入（或在审计中可见）；测试/警告/QML 契约通过；图标哈希不变。

### 回退方式
按控件小提交，可逐个 revert；令牌值保留旧值映射注释以便回退；不涉及数据结构迁移。

### 执行模型建议
常规模型（UI 样式与测试）+ 负责人目视确认。

### 复核要求
需要负责人目视确认最终观感；无需高级架构复核。

## TASK-010 Worker 静态适配器注册表（operation 显式映射）

### 目标
把 `worker._run` 的隐式字符串分派变为可枚举、可测试的静态映射，降低站点维护与双端扩展成本；不改变协议与行为。

### 当前证据
`link_downloader/worker.py:830-1230` `_run()` 约 845 行、48 处 `if operation`；新增站点/操作需跨 7+ 模块修改（`ARCH-012`）；错误诊断分散（`OSS-004`）。关联 `OSS-001`、`ARCH-012`、`QUAL-003`、`ARCH-003`。

### 允许修改范围
`link_downloader/worker.py`、新增适配器注册表模块（如 `link_downloader/operations.py` 或类似）、相关单测与 `docs/architecture/ARCHITECTURE.md` 的当前入口说明；如需拆出处理器小函数可在 worker/新模块内迁移。

### 禁止修改范围
不改请求/响应 JSON 字段与语义；不改各站点解析/下载实现；不引入动态插件/反射加载；不改 pan-engine 二进制；不改 UI/控制器契约；不顺手做大规模控制器重构（另卡）。

### 前置依赖
TD-05 的测试套件入口可用后更安全；无硬代码前置；先补齐/确认 `worker._run` 现有调用方测试。

### 实施建议
建静态 `OPERATIONS: dict[str, Handler]`（或装饰器注册）显式列出 48 个 operation 与处理函数；原 `if/elif` 分支原样迁入处理器，默认分支行为不变；补“路由唯一/未知 operation 报错一致”测试；可在注册项附站点/输入输出说明但不改协议；分包拆分 `_run` 为薄分派 + 现有处理器。

### 必须保持的现有行为
所有 operation 的输入输出、错误文案/退出码、顺序、事件流与副作用不变；未知 operation 行为不变；子进程入口与命令行参数不变；已有 `tests.test_fault_injection`/队列下载/第三方解析测试保持通过。

### 需要补充的测试
注册表与旧分支集合一致性（每个 operation id 唯一映射）；每个 operation 用现有最小冒烟/单测验证；未知 operation 行为测试；AST/静态检查确保无遗漏未登记分支（迁移期可对比 `git show HEAD:link_downloader/worker.py` 分支清单）。

### 验收命令
`$env:QT_QPA_PLATFORM='offscreen'; .\\.venv\\Scripts\\python.exe -B -m unittest tests.test_queue_regression tests.test_fault_injection tests.test_next_ui_contracts`（按实际可用模块调整）；`powershell -ExecutionPolicy Bypass -File scripts\\workspace_audit.ps1`；`git diff --check`。

### 通过条件
`_run` 不再包含长 `if operation` 链而只做查表分派；48 个原分支均有显式登记且测试覆盖一致；请求/响应回归测试通过；无新增动态加载。

### 回退方式
注册表迁移与旧实现可分提交；若回归可一次性 revert 到原分支实现；不改数据格式无数据迁移。

### 执行模型建议
常规模型（机械迁移）+ 高级模型设计注册表边界与复核。

### 复核要求
需要高级复核（协议不变性与注册表边界）；需要现有回归测试全过。

## TASK-011 最小性能基线脚本（Windows/Android/共享入口）

### 目标
把“无当前性能基线”变为可重复运行的轻量基准，输出 JSON 供版本比较；不跑长耗时/联网测试。

### 当前证据
`PERF-001`（v0.1.0 无当前实测；仅历史 R19/A09/A10/离屏模型数据）；`PERF-002`（Android `LinkViewModel.kt:232` 1.2s 刷新，HYPOTHESIS）；`PERF-003`（无包体预算）；`14-PERFORMANCE-BASELINE.md` 已给出 28 项指标矩阵与测量口径。

### 允许修改范围
新增 `scripts/perf_baseline.py`（或等价脚本）与 `tests/` 中对应轻量校验；`.github/workflows/` 可选手动 workflow（非强制/非阻断）；`docs/plans/engineering-audit/14-PERFORMANCE-BASELINE.md` 或 `docs/` 简短使用说明；Android JVM 基准脚本放 `android/tests/`。

### 禁止修改范围
不改产品逻辑/默认行为；不引入重型基准框架/依赖；不把目标值写成实测；不在测试内启动真实账号下载/真实网络；不改变发布包。

### 前置依赖
无；需负责人/维护者确定测量环境与“只记录趋势、不设硬门槛”或预算阈值。

### 实施建议
先实现 5–8 个稳定、低噪声指标：Windows 离屏/隔离数据目录冷启动与首帧、空闲内存、1,000 条队列模型加载/更新、安装包/便携包字节数；Android JVM 纯逻辑（解析 10 行夹具、任务快照映射、计划生成）与 APK 字节数；共享链接识别/取消响应（合成输入）。输出 `{commit, env, metrics{name: value/unit}, note}` JSON；Android 1.2s 刷新重叠用日志/单测计数器验证，不凭感觉下结论；历史数字保留为历史来源，不混入当前 JSON。

### 必须保持的现有行为
应用功能与默认配置不变；现有测试不被拖慢；基准失败不阻断正常 CI（除非维护者明确设为 nightly/发布观测）。

### 需要补充的测试
基准脚本在固定合成数据上重复两次结果量级稳定；JSON schema 可解析；不同 `--label` 输出可比较格式；Android 快照刷新重叠单测（若实现）。

### 验收命令
`.\\.venv\\Scripts\\python.exe scripts\\perf_baseline.py --out .tmp/perf-baseline.json`（新增后）；`python android/tests/check_parser.py`；`git diff --check`。

### 通过条件
一次运行产出版本化 JSON 基线；报告明确区分“实测/历史/待测”；Android PERF-002 得到实测或明确未复现结论；无硬编码编造数字。

### 回退方式
新增脚本/文档独立提交，可整体 revert；不触碰产品与发布流程。

### 执行模型建议
常规模型（脚本与基准口径）；测量环境由维护者确认。

### 复核要求
需高级/维护者复核指标是否稳定、是否误当发布硬门槛。

## TASK-012 Android 真机与系统版本基线（设备依赖）

### 目标
用真实设备补齐 A11 的发布判断证据，验证 Android 15 前台服务超时、锁屏长下载、升级与核心流程，不把离线/模拟器证据当产品验证。

### 当前证据
`AND-012`（全部证据为 JVM 与 Android 11 模拟器 A01–A10；A11 无 `checks.json`）；`AND-005`（Android 15 `dataSync` 6h/24h、`onTimeout` 未真机验证）；`AND-006/007/009`（SavedStateHandle/无障碍/大字体/折叠屏未验）；`docs/plans/ANDROID-OSS-RESEARCH.md` 第 5 节已列真机/故障矩阵建议。

### 允许修改范围
`android/checks.json`（按版本新建/追加 A11 记录，不覆盖 A10 历史）、`android/README.md` 验收记录、`android/tests/` 中真机辅助脚本/记录模板、缺陷单（不直接修业务代码；发现问题另开任务卡）。

### 禁止修改范围
不得伪造真机结果或把模拟器结果写入“真机已验证”；不改业务源码/签名/构建；不访问未授权账号或下载无权保存内容；不覆盖用户设备已有安装。

### 前置依赖
TASK-003（可安装候选与 checks 模板）与 TASK-004（如发布签名切换需先演练）；需要 ARM64 真机（含一台国内厂商）、Android 10 最低版本设备、Android 15/16 环境或模拟器。

### 实施建议
按 `ANDROID-OSS-RESEARCH.md` 第 5 节：同一台 ARM64 真机 + 授权/合成样本，记录版本、网络、确认次数、实际字节、成品数、可播放时长；覆盖 B 站多 P 选集、分享→确认→锁屏下载、杀进程/断网/切网后续传、成品完整性、同签名两版升级保留数据与历史、Android 15 FGS 超时/恢复、大字体/读屏/折叠屏；每项写实际结果、未验证项、APK 哈希与证书指纹。只使用合成/授权内容，禁止贴真实账号信息。

### 必须保持的现有行为
不修改产品代码；保留 A08–A10 历史记录可追溯；测试数据隔离并清理，不影响用户设备数据。

### 需要补充的测试
形成 A11 版本化 `checks.json` 与截图/日志（脱敏），至少包含 B 站多 P、断网/杀进程续传、Android 15 FGS 超时、升级保留四项。

### 验收命令
设备侧安装/操作记录（非自动命令）；`git diff --check`；`powershell -ExecutionPolicy Bypass -File scripts\\workspace_audit.ps1`。

### 通过条件
每个结论有设备型号/Android 版本/APK 哈希/结果/未验证项；“真机已验证/未验证/失败”明确区分；无真实账号/隐私泄露；能据此做发布与否的决策。

### 回退方式
仅增审计记录/模板；发现缺陷另行修复任务，不直接回退产品行为。

### 执行模型建议
高级模型或人工测试执行；廉价模型仅整理脱敏记录。

### 复核要求
必须人工/高级复核；真机条件是硬性前置，无设备则保持 `BLOCKED`，不得以离线结果替代。
