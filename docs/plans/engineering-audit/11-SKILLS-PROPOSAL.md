# Codex Skills 候选设计（11 · Skills Proposal）

- 执行者：AI-05（原任务第 11 节）
- 审计基线：`E:\link` @ `main` / `7349831`，2026-12-24
- **性质：仅设计文档。本轮未安装、未创建、未修改任何全局（`~/.codex` 等）或项目/机器人 Skills、脚本、配置。**
- 现状参考（只读）：机器人主目录 `<BOT_HOME>\skills\` 已有 6 个 Luma 专属 Skill（`luma-architecture-review`、`luma-product-manager`、`luma-real-user-test`、`luma-regression-guard`、`luma-release-gate`、`luma-ui-review`）与 3 个通用 Skill（`systematic-debugging`、`test-driven-development`、`verification-before-completion`）；仓库内无 `skills/` 目录。候选设计与现有 Skill 有明显重叠，落地前应先决定“改造现有 / 重命名 / 合并”，避免两套规则漂移（见第 3 节）。
- 配套上下文方案：`10-CONTEXT-ENGINEERING.md`（本提案假定其中的 `AGENTS.md` 与 `docs/QUALITY-GATES.md`、`docs/PROJECT-MAP.md`、`docs/TEST-MAP.md` 已按方案落地或同步策划）。

## 0. 通用契约（所有 Skill 共享）

为了让技能可审计、可重复、可被低成本模型执行，8 个候选都必须遵守：

1. **触发可判定**：`description` 写明“何时用/何时不用”，正文首段给 1 行“通过条件”；不确定时先读不写。
2. **读取预算**：先上表列出的文件；历史/大规格按关键词 `rg` 命中后只读 ±30 行；不整读 `docs/history/`、`docs/LINK-HANDOFF.md`、`docs/PROJECT-STATE.md`、`design/next_ui/*`、`docs/specs/MEGA-SPEC.md`、整份锁文件、`.tmp/`/`build/`。读前先读根 `AGENTS.md` 与 `docs/NEXT.md`（例外：纯文档/纯查询类可按需跳过）。
3. **确定性脚本优先**：只用仓库现有、可离线复现的脚本（路径必须真实存在，见各 Skill）；命令失败不能改写输出蒙混，必须原样记录退出码与尾部日志摘要。
4. **状态词**：只用 `DEVELOPMENT-RULES.md:43` 的 `未开始 / 开发中 / 离线通过 / 实机通过 / 受阻`；证据不足标 `未取证`；离线夹具结果不得写作实机/真机/真实账号通过。
5. **证据格式**：每条结论附 `路径:行号` 或 `命令 + exit code + 通过/失败/跳过数 + 隔离目录 + 未验证项`；交接文件遵守 `docs/NEXT.md` ≤15 行 / ≤2 KiB。
6. **写入与授权**：任何 Skill 都不得自授权 `git push/commit/tag/reset/clean`、发布、上传 R2、真实账号/下载、删除用户数据、改签名材料或系统配置；需要时停下请负责人/主控授权。改入口文档（`AGENTS.md`、`docs/NEXT.md`、`docs/README.md`、`README.md` 等）按 `docs/PROJECT-MAP.md` 的归属规则。
7. **失败升级**：同一假设失败 2 次停止猜测，保留最小复现 + 已知/未知（`DEVELOPMENT-RULES.md:16`）；环境阻塞标 `BLOCKED` 并写恢复条件；跨模块/安全/发布风险交高级模型复核。
8. **输出机读可选**：需要被编排器消费时，末尾附固定 JSON 块（见各 Skill `输出`）。

通用脚本速查（均为仓库现有路径）：

| 用途 | 现有脚本 |
|---|---|
| 泄漏/敏感扫描 | `scripts/scan_leaks.py` |
| 文档链接/根目录卫生 | `scripts/workspace_audit.ps1`（只扫根 `*.md` 与 `docs/**/*.md`，`:28-33`） |
| 环境与引擎离线自检 | `scripts/check.py` |
| 队列离线回归 | `scripts/check_queue.py`、`scripts/check_http_queue.py` |
| 启动路径/便携包检查 | `scripts/check_launch.py`、`scripts/verify_portable.py`（参数 `--zip`、`--expect-pan123` 等） |
| 构建 | `scripts/build_portable.py --include-next-ui`、`scripts/build_inno_setup.py`、`scripts/build_modern_ui.py`、`scripts/build_channels.ps1`、`scripts/build_setup.ps1` |
| 更新清单/R2（发布授权后） | `link_downloader/release_meta.py`、`scripts/make_update_manifest.py`、`scripts/publish_r2_mirror.py`、`scripts/r2_smoke_test.py` |
| 安装验收（CI/临时机） | `scripts/acceptance_install_check.py` |
| 样例回归 | `scripts/check_parser_samples.py`（需本地私有 JSON，真实链接，默认不跑） |
| UI 离屏演示/截图 | `scripts/orca_media_demo.py`、`scripts/orca_gallery_demo.py`、`scripts/orca_output_demo.py`、`scripts/orca_picker_demo.py` |
| 测试夹具前置 | `tests/parity127_fixtures/make_assets.py`（生成被忽略的 `*.pem`） |
| Android 构建/离线检查 | `android/build.py`、`android/tests/check_parser.py`、`check_range.py`、`check_a08.py`、`check_a09.py`、`check_mux.py`、`fixture_https.py` |
| 工作区归档/清理（需人工核对） | `scripts/workspace_archive.ps1`、`scripts/workspace_clean.ps1`（先预览） |

---

## 1. `luma-development`（日常实现：小改/修 bug/单模块功能）

| 项目 | 内容 |
|---|---|
| 适用场景 | 在 `link_downloader/`、`scripts/` 等做边界明确的小功能、缺陷修复、测试补充；不用于发布、Android 专项、纯评审 |
| 触发条件 | 用户/主控给出一个可验证问题或工作包；已知道目标模块或能通过 `docs/PROJECT-MAP.md` 路由；不需要跨端/发布授权 |
| 需要读取 | `AGENTS.md`、`docs/NEXT.md`、`docs/QUALITY-GATES.md`、`link_downloader/AGENTS.md`、`docs/TEST-MAP.md` 命中模块段；改动文件 ±30 行；相关测试源码；必要时 `docs/architecture/ARCHITECTURE.md` 对应契约段 |
| 不需要读 | 整份 `docs/history/`、`docs/LINK-HANDOFF.md`、`docs/PROJECT-STATE.md`、`docs/specs/MEGA-SPEC.md`、`design/next_ui/*`、锁文件全文、`.tmp/` 旧日志、无关模块 |
| 工作步骤 | 1) 写一句通过条件与不做什么；2) 先读/复现失败（最小用例）；3) 按 `docs/PROJECT-MAP.md` 定位唯一写范围；4) 最小修改（不改弱测试/不无关重构）；5) 按 `TEST-MAP.md` 跑对应测试 → 再补直接受影响的集成路径；6) 文档改动用 `workspace_audit.ps1`，代码改动按需 `scan_leaks.py`；7) 更新交接摘要（由主控落 `docs/NEXT.md`） |
| 确定性脚本 | `scripts/check.py`（环境异常时先跑）；`.venv\Scripts\python.exe -m unittest <TEST-MAP 指定模块>`；`scripts/check_queue.py`（队列相关）；`scripts/workspace_audit.ps1`（改文档时）；`scripts/scan_leaks.py` |
| 输入 | 任务描述 + 通过条件；目标路径/模块（或错误日志/测试名）；可选已有 worker/Item 链接 |
| 输出 | 改动文件清单、根因/设计一句话、执行命令与 exit code/通过数、未验证项、下一步；可附 JSON `{status, changed_files, tests_run[{cmd, exit, passed, failed, skipped}], blocked[], next}` |
| 验收标准 | 通过条件可复现验证；相关测试 0 fail/0 error（跳过需说明）；未弱化断言；无新增敏感信息；证据路径/行号可定位；未触碰白名单外文件 |
| 失败处理 | 测试失败先定位第一处偏差，不批量改断言；2 次无进展按 `DEVELOPMENT-RULES.md:16` 保存最小复现与阻塞；缺环境/账号标 `BLOCKED`；需改共享协议则只交接口差异，不擅自改共享入口 |
| 是否允许写入 | 允许，但仅限任务指定模块/测试及 `.tmp/` 隔离输出；不得写共享入口文档（除非任务明确且无并行会话）、不得改商业模式/发布产物 |
| 需高级模型复核 | 默认否；触发条件：跨模块协议、持久化/恢复、队列/引擎接线、安全边界（SSRF/凭据/日志脱敏）、涉及发布/版本/依赖升级 → 是 |

## 2. `luma-code-review`（只读评审：PR/合并前/接口改动）

| 项目 | 内容 |
|---|---|
| 适用场景 | 审查一个改动的正确性、边界、安全、回归证据；发布前/合并前联合审查；回答“这个改动能不能合” |
| 触发条件 | 有明确 diff/提交范围/工作包；用户或主控请求评审；不用于直接改业务代码 |
| 需要读取 | `AGENTS.md`、`docs/NEXT.md`、`docs/DEVELOPMENT-RULES.md`（§3 测试与证据、§6 产品准则）、`docs/architecture/ARCHITECTURE.md`（第 3–5 契约段）、`git diff`/`gh pr diff` 涉及文件及调用方/测试；`docs/KNOWN-ISSUES.md` 相关条目 |
| 不需要读 | 整仓源码、全量历史、构建产物目录、`.tmp/` 旧报告、与改动无关的 `WINDOWS-*` 阶段报告、未改动的锁文件 |
| 工作步骤 | 1) 确定变更范围与基线提交；2) 列改动清单与影响面（入口→状态→队列→持久化→文件）；3) 逐项找反例（晚回/取消/重试/重启/并发/边界/隐私）；4) 查已有测试是否覆盖、是否弱化；5) 静态门禁：`workspace_audit.ps1`（文档/根）、`scan_leaks.py`；必要时自己跑少量定向测试（只读运行为主）；6) 输出按严重度排序的发现与遗漏测试，区分已确认/推测 |
| 确定性脚本 | `scripts/scan_leaks.py`、`scripts/workspace_audit.ps1`；可选 `scripts/check.py`、定向 `unittest`（不跑全量，除非发布冻结） |
| 输入 | `base..head` 或工作区 diff；任务验收条件/相关 Item；可选已有测试证据 |
| 输出 | 结论（可合/需改/阻塞）+ findings 列表（严重度、证据 `路径:行号`、触发条件、建议、缺失测试）+ 未验证项；本仓库审计格式可直接用 `.tmp/engineering-audit/AUDIT-BRIEF.md` 的字段子集 |
| 验收标准 | 每条发现可定位、有证据类型（FACT/RISK/HYPOTHESIS）；不把文件长/函数长本身当严重问题（`AUDIT-BRIEF.md` 规则）；区分已运行与未运行；给出可执行的缺失测试清单 |
| 失败处理 | 证据不足标 `HYPOTHESIS` 并说明缺什么；无法运行测试时写明原因与已做静态检查；不因“看起来没问题”给通过结论 |
| 是否允许写入 | **只读，不允许改业务代码/测试**；只可输出评审报告/评审意见（需主控授权才在 PR 评论） |
| 需高级模型复核 | 评审本身建议高级模型或主控执行/复核；低成本模型可做首轮机械检查（泄漏/链接/格式/测试是否被改弱），P0/P1 与安全/发布结论必须高级复核 |

## 3. `luma-android`（Android A11+ 开发与离线验证）

| 项目 | 内容 |
|---|---|
| 适用场景 | `android/` 下的 Kotlin/Compose/Java 内核修改、构建、离线检查、实验性伴生端文档/证据整理；Android 与 Windows 独立演进 |
| 触发条件 | 任务明确属于 Android；输入路径在 `android/**`、`build/a*`；不改 Windows 桌面 |
| 需要读取 | `AGENTS.md`、`docs/NEXT.md`、`android/AGENTS.md`、`android/README.md:1-5,57-72`（当前 A11 与构建）、`android/build.gradle.kts`（版本/依赖，按需查行）、改动的 Java/Kotlin 文件及同层测试检查源码（`android/tests/*Checks.java`、`check_*.py`）；涉及共享规则时读 `docs/plans/ANDROID-OSS-RESEARCH.md` 对应段 |
| 不需要读 | `link_downloader/next_ui/**`、`design/next_ui/**`、Windows 安装器/发布文档、`docs/WINDOWS-*`、历史 A03–A10 全部记录（除非查兼容性）、Windows `.venv` 测试集 |
| 工作步骤 | 1) 记录本轮基线（`git rev-parse HEAD`、`android/build.gradle.kts` 版本）；2) 明确不涉及 Windows；3) 先跑对应离线检查（按 `android/AGENTS.md` 映射）作为基线；4) 最小修改；5) 重跑相关 Java 检查 + 对应 `check_*.py`；6) 如需 APK 构建，确认 `ANDROID_HOME`/`JAVA_HOME` 已显式配置（`android/README.md:58-62`）而不是写死本机路径；7) 写清未验（真机/真实账号/真实网络/FGS 真超时）与证据路径 |
| 确定性脚本 | `android/tests/check_parser.py`、`check_range.py`、`check_a08.py`、`check_a09.py`、`check_mux.py`、`fixture_https.py`（`build`/`serve`/`list`）；需要 APK 时 `android/build.py` |
| 输入 | Android 任务说明 + 验收标准；设备/模拟器可用性（不可用则离线范围）；可选已有 `build/a*/checks.json` 证据 |
| 输出 | 变更文件、运行的检查与结果（通过/失败数）、APK 或未构建说明、未验证项（真机/账号/Android 15 超时/覆盖升级）、下一批建议 |
| 验收标准 | 离线检查 exit 0；模拟器结果与真机未验证明确分开；不把模拟器/离线当真实设备证据；不改 Windows 产物；无签名密钥/测试证书入库；版本号与 `README` 一致（当前 `0.11.0-a11`/`VersionCode 11`） |
| 失败处理 | 缺 SDK/JDK（`ANDROID_HOME`、`JAVA_HOME`）标 `BLOCKED` 并写恢复条件，不编造构建成功；Gradle 不可用按 `android/README.md:62` 查找入口；模拟器失败保留日志摘要与命令 |
| 是否允许写入 | 允许改 `android/src/**`、`android/compose/**`、`android/tests/**`、必要的 `android/README.md` 当前段；不提交 `*.keystore`/`*.jks`/构建产物；不改 Windows 文件 |
| 需高级模型复核 | 是：Keystore/加密、MediaStore/SAF、FGS/后台策略、网络安全/重定向边界、跨版本升级迁移、版本发布决策；纯文案/测试夹具补充可免 |

## 4. `luma-site-adapter`（站点解析/下载适配专项）

| 项目 | 内容 |
|---|---|
| 适用场景 | 新增或修复站点解析、短链展开、图集/分集/播放列表/字幕/封面等适配器，以及配套离线夹具与测试 |
| 触发条件 | 任务涉及具体站点模块（`link_downloader/bilibili*.py`、`youtube_playlist.py`、`douyin_gallery.py`、`kuaishou_gallery.py`、`x_gallery.py`、`instagram_gallery.py`、`xiaohongshu_gallery.py`、`domestic_short_links.py`、`web_media.py` 等）或相关测试；不用于真实账号登录自动化/真实下载 |
| 需要读取 | `AGENTS.md`、`docs/NEXT.md`、`link_downloader/AGENTS.md`、目标站点模块与对应 `tests/test_*`（按 `docs/TEST-MAP.md`）；`link_downloader/public_network.py`、`web_media.py` 的安全守卫段；`docs/DEVELOPMENT-RULES.md` §3 离屏/离线/隐私；`docs/KNOWN-ISSUES.md` 该站点未验边界 |
| 不需要读 | 整个 `next_ui/qml`、无关站点模块、历史全部站点交接、用户真实样本、真实 Cookie/链接、全量测试套件 |
| 工作步骤 | 1) 固定离线样本（脱敏响应/合成媒体，不写真实链接）；2) 先写/复现失败测试（模拟响应、不联网）；3) 最小修改解析/路由，保持统一返回契约（站点、规范作品页、合集/分P、画质/权限、恢复动作；见 `ROADMAP.md:68-78`）；4) 校验短链只允许官方主机与目标，SSRF/重定向守卫不得放宽（`CONTRIBUTING.md:43`）；5) 跑该站点测试 + 相邻路由/下载测试；6) 静态扫描敏感信息；7) 记录真实站点未验或 `BLOCKED` |
| 确定性脚本 | 对应 `tests.test_*`；`scripts/check_queue.py`/`check_http_queue.py`（涉及入队/断点）；`scripts/scan_leaks.py`；`scripts/check_parser_samples.py`（仅当用户提供本地私有 JSON 且明确授权时才跑；否则不跑） |
| 输入 | 站点名 + 故障现象/新能力 + 脱敏响应样例（或可公开的页面结构说明）；验收清单（分集、画质、错误分类、隐私字段） |
| 输出 | 改动模块与契约差异、离线测试结果、安全影响结论（是否触碰 `public_network.py`/重定向白名单）、未验证的真实站点/账号项 |
| 验收标准 | 离线夹具覆盖正常/过期/403/410/限流/错误结构/分页/晚回；不输出/不保存 Cookie、签名 URL、提取码到日志与历史；SSRF 守卫未弱化；真实站点未测如实标 `未取证` 或 `BLOCKED` |
| 失败处理 | 真实站点不可达/需账号：停止并标 `BLOCKED`，不以抓包/真实请求硬补；测试夹具缺失先补夹具；安全守卫相关失败立即升级高级复核，不放行 |
| 是否允许写入 | 允许改目标站点模块、相关测试、脱敏夹具；不得改用户数据/真实下载目录、不得把真实样本加入仓库 |
| 需高级模型复核 | 是：涉及 `public_network.py`/`web_media.py`/重定向/登录态/凭据/下载文件校验；普通选择器/文案/夹具补充可低成本完成 |

## 5. `luma-regression`（缺陷回归与失败定位）

| 项目 | 内容 |
|---|---|
| 适用场景 | 已复现缺陷补回归测试、测试失败首因定位、区分真实回退/测试替身过期/环境问题 |
| 触发条件 | 有明确失败样本或缺陷报告；需要新增/修复测试；不用于无复现的大范围重构 |
| 需要读取 | `AGENTS.md`、`docs/NEXT.md`、`tests/AGENTS.md`、`docs/TEST-MAP.md` 命中段；失败测试与相关实现模块；若失败疑似环境读 `docs/KNOWN-ISSUES.md:14-22`（DPAPI/代理/字体）；TDD/系统化调试步骤引用现有通用 Skill 名称（不复制全文） |
| 不需要读 | 无关测试文件、全量日志、历史审计报告、真实账号数据、`.tmp/` 大日志（只 grep 关键错误） |
| 工作步骤 | 1) 固定快照/工作目录/环境/样本；2) 保留旧行为失败证据（负例须用隔离旧版或受控错误，不改坏共享源码）；3) 按首个偏差聚类大量失败，映射到具体用例名；4) 选最低成本层级补测试（纯逻辑/Qt 信号/真实 QML 操作/执行链文件校验）；5) 只增不弱化断言；6) 修实现（如任务包含）后重跑旧失败 + 相邻测试；7) 输出回归结论与仍存失败 |
| 确定性脚本 | `.venv\Scripts\python.exe -m unittest <命中测试>`；必要前置 `tests/parity127_fixtures/make_assets.py`；`scripts/check_queue.py`（队列）；`scripts/check.py`（环境）；环境变量按 `tests/AGENTS.md` |
| 输入 | 复现步骤/失败测试名/日志错误串；期望行为；相关代码范围 |
| 输出 | 首因（含 `路径:行号`）、新增/修改测试文件、失败→通过对照（命令+计数）、回归范围、未解释失败清单 |
| 验收标准 | 旧实现能失败、修复后通过；测试隔离（offscreen/临时目录/`NO_PROXY`）；无 flaky 休眠；没有改弱既有断言；通过数与退出码真实 |
| 失败处理 | 两次假设失败即回到最小复现（`DEVELOPMENT-RULES.md:16`）；环境缺依赖（Qt/字体/证书）先明确并给恢复条件；不能把“跳过”写成通过 |
| 是否允许写入 | 允许写 `tests/**`；若任务同时授权修实现，可改对应实现文件（不顺手重构）；不改入口文档/CI 配置除非明确要求 |
| 需高级模型复核 | 默认否；涉及测试契约变更、跨模块状态机、删除/改变既有断言语义、CI 门禁修改时需复核 |

## 6. `luma-ui-review`（工作台 UI/交互评审与离屏验收）

| 项目 | 内容 |
|---|---|
| 适用场景 | 微光 QML 工作台/经典界面的交互、布局、可访问性、明暗主题、缩放、状态反馈评审与前后对照；产出可操作修正建议 |
| 触发条件 | 改动涉及 `link_downloader/next_ui/qml/**`、`controller.py` 的界面契约、`ui/**`、主题；或用户指定按 `LUMA-EXPERIENCE` 评审；不用于直接大改设计系统 |
| 需要读取 | `AGENTS.md`、`docs/NEXT.md`、`docs/DEVELOPMENT-RULES.md` §6（`:47-59`，必须）、`docs/plans/LUMA-EXPERIENCE.md` 对应条目、`link_downloader/next_ui/qml/` 改动文件与对应模型、相关 `tests/test_next_ui_*`；必要时 `design/next_ui/DESIGN_SYSTEM.md` 对应节（不整读 437 行） |
| 不需要读 | 整份 `docs/plans/LUMA-DESKTOP-PARITY.md`（按编号查行）、`design/next_ui/bridge_contract.md` 全文、`design/next_ui/research/*`、`docs/PROJECT-STATE.md`、`docs/LINK-HANDOFF.md`、历史截图目录 |
| 工作步骤 | 1) 选一个完整用户任务，固定样本/窗口/渲染方式/主题/缩放；2) 按 `LUMA-EXPERIENCE` 检查可发现性、选集反馈、键盘焦点、输入法/快捷键、长标题/空态/失败/晚回、150% 与窄窗；3) 用现有离屏演示/测试脚本产生前后截图或跑对应 `unittest`（`QT_QPA_PLATFORM=offscreen`，字体加载见 `DEVELOPMENT-RULES.md:28`）；4) 对照 QML 警告与 `warnings=0`；5) 输出问题（用户可观察差异、复现步骤、证据图/行号）与修正建议，区分模拟/离屏/真实桌面；6) 仅在授权时按建议最小修正并重验 |
| 确定性脚本 | `scripts/orca_media_demo.py`、`orca_gallery_demo.py`、`orca_output_demo.py`、`orca_picker_demo.py`；`tests.test_next_ui_contracts`、`test_next_ui_motion`、`test_next_ui_integration`（`CONTRIBUTING.md:33`）；`tests.test_ui_shell`（如存在/CI 未列，按 TEST-MAP） |
| 输入 | 改动范围/界面截图或场景清单、目标窗口尺寸与缩放、主题；验收条目（来自 `LUMA-EXPERIENCE.md` 编号） |
| 输出 | 评审结论 + 按优先级问题表（现象/期望/证据/建议/是否影响网络与数据）+ 已运行命令与离屏警告统计 + 未覆盖硬件/桌面环境 |
| 验收标准 | 至少覆盖 940/1200 宽度、明暗主题、正常/空/失败/长文本/键盘焦点；所有结论标明 offscreen 或真实桌面；不把离线原型当 QML/实机验收（`DEVELOPMENT-RULES.md:59`）；修正建议不违反 `LUMA-EXPERIENCE.md` 与记忆中的品牌/视觉克制偏好（不改动原 Luma 品牌图标，不加多色炫彩） |
| 失败处理 | 离屏字体缺失/窗口不可用：先按规则加载本机中文字体，仍失败则标 `BLOCKED`（环境）并保留命令；不能用文字描述冒充截图证据或声称“视觉通过” |
| 是否允许写入 | 评审默认只读、只输出报告/截图到 `.tmp/`；仅当任务明确要求修复时允许最小改 QML/`ui/**` 与对应测试；不得改设计系统/品牌资产除非负责人批准 |
| 需高级模型复核 | 是：视觉方向、设计系统/组件契约、跨页面交互流程、可访问性标准；低成本模型可跑离屏脚本并做清单核对，但最终视觉/产品结论需高级/负责人确认 |

## 7. `luma-release`（发布预检与候选包证据汇总）

| 项目 | 内容 |
|---|---|
| 适用场景 | 候选包构建前的冻结预检、离线验证结果汇总、发布说明/交接核对；**不执行**推送、发布、上传 R2 或改远端 |
| 触发条件 | 主控/负责人要求在冻结输入后核对发布门禁；有候选版本号/构建输入（`pyproject.toml`、`uv.lock`、`engines.lock.json`）；非每次修改都触发（`DEVELOPMENT-RULES.md:27`） |
| 需要读取 | `AGENTS.md`、`docs/NEXT.md`、`docs/QUALITY-GATES.md`、`docs/DEVELOPMENT-RULES.md` §4（`:33-39`）与 §5、`README.md:56-75`（构建与安装参数）、`release-notes/<ver>.md`、`docs/KNOWN-ISSUES.md` 顶部时效说明；改动对应的 `docs/history/` 验收记录；`.github/workflows/release.yml` 仅按需 |
| 不需要读 | 全仓源码、全量历史包哈希（只核当前版本）、`design/`、`docs/specs/`、每个测试文件、远端 release 页面（未授权不联网） |
| 工作步骤 | 1) 记录基线：分支/HEAD/tag、`pyproject.toml` 版本、`uv.lock`/`engines.lock.json` 摘要、候选包 SHA-256；2) 确认冻结输入与构建参数（`SOURCE_DATE_EPOCH=1767225600`、`--include-next-ui`、`verify_portable.py --expect-pan123`）；3) 跑 L0/L1 门禁（`scan_leaks.py`、`workspace_audit.ps1`、`check.py`）；4) 若已构建：跑 `verify_portable.py`，核 BLOCKED/跳过项与真实 AppData 未变；5) 汇总每项状态（通过/失败/未验/受阻/不适用）与证据路径，不合并去重不当；6) 未获授权绝不执行 `git push`、`gh release`、`publish_r2_mirror.py`、`make_update_manifest` 上传/真实联网 |
| 确定性脚本 | `scripts/scan_leaks.py`、`scripts/workspace_audit.ps1`、`scripts/check.py`、`scripts/verify_portable.py --zip <zip> --expect-pan123`、`scripts/build_portable.py --include-next-ui`（仅在获准构建时）、`scripts/build_inno_setup.py`、`link_downloader/release_meta.py`（只读预检）；联网/R2/发布脚本默认禁用（`scripts/publish_r2_mirror.py`、`scripts/r2_smoke_test.py`、`scripts/make_update_manifest.py`） |
| 输入 | 目标版本号、候选构建输入/包路径（或“仅预检不构建”）、已知未验项、授权的操作范围（是否仅离线） |
| 输出 | 发布门禁表（项/命令/结果/证据/是否阻断）、版本与产物指纹、未验证/受阻清单、是否可进入下一阶段建议；不改写 `docs/NEXT.md` 除非主控授权 |
| 验收标准 | 每条结论有命令/输出/哈希/版本；离线不冒充实机、不冒签名；未授权操作 0 次；不把历史包哈希当当前；如果有未解决 P0/发布阻断则明确“不放行”（`DEVELOPMENT-RULES.md:44-45`） |
| 失败处理 | 门禁失败保存日志摘要与退出码，不重试掩盖；缺干净机/真实账号/签名材料标 `BLOCKED` 或未验；构建输入变化则标记受影响范围并重新验证（不能沿用旧结果） |
| 是否允许写入 | 允许写构建输出到 `build/`、隔离临时目录、报告；**不允许**改源码（除非另授权任务）、不允许发布/上传/打 tag/改远端/改用户安装目录 |
| 需高级模型复核 | **必须**：高级模型 + 负责人授权才能进入发布或上传；低成本可做表格式核对与命令执行，但放行结论必须高级 |

## 8. `luma-upstream`（上游对标与开源调研）

| 项目 | 内容 |
|---|---|
| 适用场景 | 对照上游 `MoyerZhang-Claude/link-downloader` 或同类开源项目的公开能力/协议/许可，输出差距矩阵、调研结论与可执行下一步；更新既有对标文档 |
| 触发条件 | 需要新对标版本/新功能调研/许可核对；已有 `docs/plans/UPSTREAM-PARITY-AUDIT-2026-12-23.md`、`docs/plans/ANDROID-OSS-RESEARCH.md`、`docs/PARITY-MATRIX.md` 时优先增量更新；不用于每次修复或内部实现 |
| 需要读取 | `AGENTS.md`、`docs/NEXT.md`、`docs/plans/UPSTREAM-PARITY-AUDIT-2026-12-23.md` 与 `docs/plans/ANDROID-OSS-RESEARCH.md` 的结论/证据段（按标题定位，不整读大段历史）、`docs/PARITY-MATRIX.md` 相关项、`ROADMAP.md` 对标基准段；`THIRD-PARTY-NOTICES.md` 若涉及许可/引入 |
| 不需要读 | 业务源码全文（只在需要验证“当前本地是否具备”时按 `TEST-MAP`/模块名局部读）、`docs/history/` 旧审计全文、用户数据、私有链接、未公开材料 |
| 工作步骤 | 1) 明确调研问题、上游版本/提交锚点和验收问题；2) 只查公开官方页面/仓库/发布说明（注明访问日期）；3) 每个结论区分“作者声明/发行记录/issue 反馈/实测”；4) 对照本地现状用本地源码/测试举证，不凭文档断言；5) 输出“做法—取舍—风险—许可—建议验收场景”，不直接复制未核清许可的代码；6) 更新已有对标文档并把历史版本保留为旧基准（如 `ANDROID-OSS-RESEARCH.md:7,13` 的做法） |
| 确定性脚本 | 无必须脚本；可用 `scripts/scan_leaks.py` 检查新增文档无敏感信息、`scripts/workspace_audit.ps1` 检查链接；不联网抓取脚本默认不建（调研以人工/公开检索为准） |
| 输入 | 对标对象仓库/版本/关注问题；需要更新的现有文档路径；时间与许可约束 |
| 输出 | 调研报告/增量矩阵（每条含来源链接与访问日期、本地现状证据、差距、建议验收方式、许可结论）；未验证项（未安装竞品/未实机对测）明示 |
| 验收标准 | 外部来源真实可访问且注日期；不把公开 README 声明当实测；不把未取证的竞品能力写成本事实；区分可借鉴行为与可复制代码（GPL/AGPL 等许可风险单独标注）；不修改产品代码 |
| 失败处理 | 无法联网或来源不可访问：标 `BLOCKED`，写明已尝试来源和日期，不凭记忆补结论；来源冲突时保留两种说法与版本 |
| 是否允许写入 | 只允许写 `docs/plans/` 调研/审计文档与 `docs/PARITY-MATRIX.md`（按既有格式）等指定文档；不改业务代码/测试/Skills/配置，不安装外部项目 |
| 需高级模型复核 | 是：竞品结论用于路线/产品优先级、许可与引入第三方决策时必须高级模型/负责人复核；低成本可用于来源整理、表格校对、链接与日期检查 |

---

## 2. 合并、降级为脚本、不单独建立的评估

| 候选 | 建议形态 | 理由 | 与现有 bot-home Skill 的关系 |
|---|---|---|---|
| `luma-development` | **保留为独立 Skill（核心）** | 最高频；触发明确；写入与验证流程与其他不同 | 现有无同名；与通用 TDD/verification 互补 |
| `luma-code-review` | **保留**，可吸收 `luma-architecture-review` 的跨模块检查清单 | 只读评审与实现是不同权限模型；但两者可合成一个评审 Skill，避免“代码审查/架构审查”两套输出格式 | 与 `luma-architecture-review` 重叠，建议以 `luma-code-review` 为主并保留其跨模块追踪段（或把后者降为 references 文件） |
| `luma-android` | **保留为独立 Skill（或至少独立 references 文件）** | 技术栈/工具链/证据边界（真机 vs 模拟器、JDK/SDK）完全不同，放进通用 development 会污染必读 | 现有无对应；可引用 `luma-real-user-test` 的“未验边界”原则 |
| `luma-site-adapter` | **保留但可折叠**：推荐作为 `luma-development` 下的 `references/site-adapter.md` + 安全清单，只有站点任务明确命中时才加载；若团队认为站点改动占比高可独立 | 工作步骤与 development 高度重合，差异主要是安全边界与离线夹具清单；独立 Skill 会增加触发竞争 | 现有无；与 `luma-regression` 的夹具部分互补 |
| `luma-regression` | **保留为轻量 Skill，或并入 development 的“测试先行”段** | 场景高频且与“修 bug 补回归”强绑定；但内容与 TDD/`luma-regression-guard` 高度重合。建议**保留触发（失败/回归/测试）**，正文只写 Luma 特有前置与证据要求，通用调试步骤引用 `systematic-debugging`/`test-driven-development` | 与 `luma-regression-guard` 实质同一，应二选一/改名对齐，禁止并行维护 |
| `luma-ui-review` | **保留** | 有专门准则（`LUMA-EXPERIENCE.md`）、离屏脚本与截图证据标准；产品/视觉复核边界清晰 | 与现有 `luma-ui-review`、`luma-real-user-test` 部分重叠：建议 `luma-ui-review` 负责静态/离屏评审，`luma-real-user-test` 保留“从真实入口验到成品”的实机口径；两者互相引用不复制 |
| `luma-release` | **保留为“只读预检/汇总”Skill，禁止自带发布动作** | 发布风险最高，必须强制授权门槛；与日常开发隔离价值大 | 与 `luma-release-gate` 实质同一，应整合；把“只判不发布”写死在触发与权限里 |
| `luma-upstream` | **不建议单独 Skill；降级为“文档模板 + 检查清单”** | 低频（按版本/阶段触发），无稳定确定性脚本，核心是来源纪律与写作格式；做成 Skill 占用触发面却很少命中。可放 `docs/plans/UPSTREAM-AUDIT-TEMPLATE.md` 或作为 `luma-product-manager` 的参考文件 | 现有 `luma-product-manager` 已覆盖版本范围/对标；`luma-upstream` 作为其参考材料更合理 |

**推荐落地最小集（供主控决策，不在本轮执行）**：先只维护 5 个 Skill —— `luma-development`、`luma-code-review`、`luma-android`、`luma-ui-review`、`luma-release`；把 `luma-regression-guard` 合并进 `luma-development`/保留薄别名，`luma-site-adapter` 作为 `luma-development` 的 reference，`luma-upstream` 改为文档模板/归入 `luma-product-manager`。这样既覆盖原任务 8 个候选，又避免 8+6=14 个重叠 Skill 同时存在。

### 2.1 哪些只适合脚本（不建 Skill）

| 工作 | 建议脚本/现有工具 | 说明 |
|---|---|---|
| 文档清单/行数/链接/根卫生/状态一致性 | 现有 `scripts/workspace_audit.ps1` + 拟议 `doc_inventory.py`/`doc_state_check.py`（见 10 号文档） | 纯机械规则，不需要模型判断；Skill 只调用它们并解释结果 |
| 泄漏/敏感信息扫描 | 现有 `scripts/scan_leaks.py` | 已是门禁 |
| 测试映射生成 | 拟议 `scripts/test_map.py` | 输出静态映射，模型只负责读命中段 |
| 打包清单↔源码树比对 | 拟议（`ROADMAP.md:127`） | 集合比对 exit 1，不需要 Skill |
| 版本元数据只读预检 | 现有 `link_downloader/release_meta.py` | 由 `luma-release` 调用，不另建 Skill |
| 便携包验证 | 现有 `scripts/verify_portable.py` | 门禁命令；Skill 负责编排/解释 BLOCKED |
| 离屏截图演示 | 现有 `scripts/orca_*_demo.py` | 由 `luma-ui-review` 调用 |

### 2.2 哪些不需要建立（明确不做）

- `luma-docs` / `luma-memory`：文档维护已有 `AGENTS.md` + 脚本门禁，单独 Skill 会和根规则争优先级。
- `luma-test-runner`：只是命令包装，`QUALITY-GATES.md` + `TEST-MAP.md` 已足够；可附一个可选 `run_tests` 脚本而非 Skill。
- `luma-installer`/`luma-r2`：属于发布子域，已包含在 `luma-release` 的“需授权、默认不执行”边界内，单列会增加误触发风险。
- `luma-debug`：与 `luma-regression` 及通用 `systematic-debugging` 重复，不另建。

## 3. 与现有机器人主目录 Skills 的对齐清单（只读观察，未修改）

| 现有（`<BOT_HOME>\skills\`） | 候选对应 | 建议 |
|---|---|---|
| `luma-architecture-review/SKILL.md` | `luma-code-review` | 合并；保留其“从一个可见动作追踪到磁盘结果”的跨模块追踪步骤作为 references/核心清单 |
| `luma-regression-guard/SKILL.md` | `luma-regression` | 直接重命名/复用；或保留原名并在 `luma-development` 引用 |
| `luma-ui-review/SKILL.md` | `luma-ui-review` | 同名，直接作为基线；补 `QUALITY-GATES`/脚本路径 |
| `luma-release-gate/SKILL.md` | `luma-release` | 合并；“不执行发布”与 `DEVELOPMENT-RULES` 授权边界一致 |
| `luma-real-user-test/SKILL.md` | 不属于 8 个候选但应保留 | 作为 `luma-ui-review`/`luma-release` 的实机验证入口引用，不复制 |
| `luma-product-manager/SKILL.md` | 无候选（保留） | `luma-upstream` 调研模板可归入其参考 |
| `systematic-debugging`、`test-driven-development`、`verification-before-completion` | 通用 | 被 `luma-development`/`luma-regression`/`luma-code-review` 引用，不重写 |

注意：这些 Skill 当前只在机器人主目录可读（本轮只读确认名前 12 行/metadata），不在仓库，其他 Codex/协作成员默认拿不到；落地时需决定是否在仓库 `skills/`（或公司内部分发）提供只读副本，并避免“两处同名不同版”。本轮不安装不复制。

## 4. 验收与安全清单（若未来实施）

- 每个 Skill 的 frontmatter 有 `name` 与 `description`（含触发/不触发条件）；正文不超过约 120 行，引用长清单而不内嵌。
- Skill 中引用的每个脚本路径在仓库真实存在（本文列出的路径已于 2026-12-24 核对存在；新增脚本须先落地再被引用）。
- 权限测试：`luma-release` 在无授权输入下不执行任何发布/联网命令；`luma-code-review` 不改文件；`luma-android` 不改 Windows；`luma-upstream` 不复制未核许可代码。
- 一致性测试：Skill 中门禁命令与 `docs/QUALITY-GATES.md`、CI 相同；状态词与 `DEVELOPMENT-RULES.md:43` 相同。
- 灰度：先在一个只读任务（评审/文档）和一个实现任务试用，收集失败样本后再推广；不在未评审前替换现有 bot-home Skills。
