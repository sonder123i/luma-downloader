# 开源工程最佳实践调研（工程组织与开发效率）

> 审计执行者 AI-07 · 原任务第 15 节（第十一阶段） · 调研日期 **2026-12-24**（+08:00）
> 审计基线：`E:\link` · 分支 `main` · HEAD `7349831460df991b769a8d0bcbab0643299b51ed` · v0.1.0 已发布（tag `v0.1.0` → `22bd813`）
> 只读调研；未修改任何业务源码、测试或既有文档。本轮只写本报告与 `.tmp/engineering-audit/parts/findings-AI-07.json`，原始快照与临时数据在 `.tmp/engineering-audit/AI-07/`。

## 1 范围、方法与口径

**目标**：从成熟开源下载/解析项目提炼**工程组织与开发效率**可借鉴做法，为微光 Windows 长期维护与 Android 正式开发提供低成本、可验证的工程建议。Android 选型、竞品功能流程、包体与后台策略直接复用 `docs/plans/ANDROID-OSS-RESEARCH.md`；Link Downloader v2.9.2 的解析/下载机制直接复用 `docs/plans/UPSTREAM-PARITY-AUDIT-2026-12-23.md`；本轮不重复收集相同资料。

**取证方法**（全部 2026-12-24 访问）：

- GitHub REST API：仓库元数据（license、默认分支、pushed_at、归档状态）、递归目录树（`git/trees/<branch>?recursive=1`，13 个仓库均未截断）、少量指定文件的 `contents` 原文；`git ls-remote` 读取默认分支 HEAD 与最新版本标签。
- 官方仓库内文件：`.github/` 工作流与贡献指南、构建脚本、`CONTRIBUTING*`、`docs/`、CI 配置、目录树中的测试与模块路径。
- 第三方项目**未 clone、未安装、未编译、未运行**；不引用 README 宣传语推断性能或稳定性；不复制第三方源码片段。
- 本地证据：`git ls-files`、`rg`/`grep -n`、直接读取当前仓库配置与文档；基线为上述 HEAD。
- 分类口径：`FACT`（文件/API/目录树直接确认）、`RISK`（有明确路径与触发条件）、`HYPOTHESIS`（待验证）、`RECOMMENDATION`（基于事实的改进建议）、`BLOCKED`（无法取证）。机器可读分片 `evidence_type` 只使用 `FACT|RISK|HYPOTHESIS`；改进类发现以事实依据定类，在报告中标为 RECOMMENDATION。

**局限**：

- 第三方仅核对目录树、构建/CI/贡献文档与少量接口源码，未逐行审阅，不评价其代码质量或运行时表现。
- 未统计第三方 Issue/PR 响应时长、合并周期或社区活跃度指标；`pushed_at` 仅为仓库元数据。
- `pendings`：GitHub API 目录树取默认分支 HEAD 快照（各来源均记录 commit/tag）；FFmpeg `tags` 含历史 `v0.6` 命名，本轮不以 `ls-remote --sort` 结果推断其最新发布，按 master HEAD 参考。
- 竞品同机/真机软件验收与性能对测未做（沿用既有 Android 调研的“未取证”结论）。

## 2 结论摘要

**优先结论**：微光的开源门面与 Windows 发布流水线已经处于同类项目上游水平——`LICENSE`、`CONTRIBUTING.md`、`CODE_OF_CONDUCT.md`、`.github/SECURITY.md`、Issue 表单/PR 模板、`CHANGELOG.md`、`release-notes/v0.1.0.md`、`uv.lock`、`engines.lock.json`、随包 `licenses/`、CI 与 `release.yml` 的 **tag=SHA 绑定 + 发布前离线门禁 + `verify_portable.py` + R2 镜像** 均已存在且有源码证据；`THIRD-PARTY-NOTICES.md` 已记录 pan-engine/FFmpeg 上游 commit（`THIRD-PARTY-NOTICES.md:12-13,46`）。本轮不建议再补“开源基础设施清单”，只针对**长期维护与 Android 正式化**做增量。

| 优先级 | 数量 | 编号 | 主题 |
|---|---|---|---|
| P0 | 0 | — | 未发现符合 P0 口径的开源实践缺口 |
| P1 | 3 | OSS-001 / OSS-002 / OSS-003 | 站点适配器契约与注册；Android Gradle 工程基线；统一门禁与测试分层 |
| P2 | 5 | OSS-004 / OSS-005 / OSS-006 / OSS-007 / OSS-008 | 错误目录；上游内核/引擎更新跟踪；Android APK 许可清单；AI 贡献政策与 Android 贡献说明；共享 URL 路由/站点夹具 |
| P3 | 3 | OSS-009 / OSS-010 / OSS-011 | Issue 表单补“站点失效”与平台维度；发布维护轻量校验；Actions 按 SHA 固定 |

**最值得先做的三件事**（详细证据见第 5 节）：

1. **给站点适配器一个显式契约与注册表**（OSS-001）：`link_downloader/worker.py:830` 的 `_run()` 内有 48 处 `if operation` 分支，1732 行文件承载解析/下载/列表全部分派；对照 yt-dlp 的 extractor 契约 + `_extractors.py` 注册 + `test_all_urls.py` 唯一匹配测试，OpenList 的 87 个驱动空白导入注册 + 最小 `Driver` 接口，NewPipeExtractor 的 `services/<site>/{extractors,linkHandler}`。只做“operation → handler 映射 + 路由唯一性测试”，不引入插件框架。
2. **Android 正式开发前补标准 Gradle 工程基线**（OSS-002）：当前无 Gradle Wrapper、无版本目录、依赖硬编码 `android/build.gradle.kts:79-93`、`lint { abortOnError = false }`（`:68-70`）、`dependabot.yml` 未覆盖 Gradle、测试靠 `android/tests/check_a09.py:40-47` 手调 `javac/java`。对照 architecture-samples（wrapper + `gradle/libs.versions.toml` + `shared-test`）、NewPipe CI（wrapper-validation + `assembleContinuous lintContinuous testDebugUnitTest` + 模拟器 API 23/35）、NewPipeExtractor（dependabot 每日 gradle/actions）、Link（33 个 Android JUnit 文件 + `gradlew :app:lintDebug :app:testDebugUnitTest`）。
3. **单一本地门禁脚本 + 测试分层**（OSS-003）：当前 `tests/test_*.py` 共 194 个模块，CI 仅跑 15 个（`.github/workflows/ci.yml:49,85,88,91`），发布跑 16 个（`.github/workflows/release.yml:115-121`），CONTRIBUTING 只列 4 个（`CONTRIBUTING.md:33`），三处名单漂移；无命名套件与定期上游检查。对照 Link 的 `tools/release_check.py`（一份检查、五种 CI job 共用、每周 bundled/stable/nightly 内核实测）、NewPipeExtractor 的 MOCK（PR/推送）与 REAL（每日定时）双模式、BDL 的 `scripts/check.ps1|sh` 单一清单。

**明确不适合微光当前阶段**（详见第 6 节）：引入 yt-dlp 式插件框架或 OpenList 式 87 驱动单体；为 Android 引入 KMP/Chaquopy/Rust 移动 crate；照搬 Seal 的 Issue 自动关闭全家桶或 architecture-samples 的 CLA；把模拟器/真机测试放进 Windows 冻结前必跑门禁；照搬 FFmpeg FATE；复制 AGPL（OpenList）或 GPL 第三方源码。

**阻塞/未验证**：竞品真实性能与稳定性、真实账号/真机场景、Issue 处理效率、第三方内部维护决策均未取证；未运行任何第三方构建或测试（见第 7 节）。

## 3 来源记录

以下 13 个来源均为 GitHub 公开仓库，调研日期均为 **2026-12-24**。许可证标识取自仓库 API/仓库文件，未经法律层面全文核对（既有 Android 调研已说明同一口径）。

### S-01 Link Downloader

- 仓库：https://github.com/MoyerZhang-Claude/link-downloader
- 参考版本：默认分支 `main` 快照 `7d517bfe8cdf2f321fc946cbd7d3fec5ff2fb0fe`；最新标签 `v2.9.2` = `3347acc56c25b237f0263e81448e91c920afc4c8`（`pushed_at` 2026-12-20）
- 许可证标识：GPL-3.0
- 可借鉴：`app/core/`（16 个核心模块）与 `app/` 站点/UI 分层；`tools/release_check.py` 单入口命名检查（`--list`/子集）；CI 五路 job（Windows / Linux 解析核心 / Go `vet`+`-race` / Android 编译 lint 单测 / 每周 `kernel` 频道矩阵 bundled·stable·nightly）；`tools/ci_ffmpeg.py` 校验测试 FFmpeg SHA-256；`tools/test_consistency.py` 双端一致性；`tools/notices.py` + `notices/manifest.json` 对实际安装包/APK 清点许可；`tools/android_baseline.json` 强制 versionName/versionCode 单调递增；`使用文档/开发说明.md` 覆盖目录、自检、打包、发布、Telegram 凭据、平台说明；`发布说明/x.y.z.md` 每版一份；`app/core/errors.py` 的 `Rule(pattern, hint, head, body, tags)` 表驱动错误解释。
- 不适合本项目：Chaquopy 在 Android 内嵌并同步共用 Python 核心（微光 Android 是 Kotlin/Compose + 纯 Java 内核，不应回头绑 Python 运行时）；内置 Go `pan/` 源码并做三平台 40 分钟 CI（微光当前只消费锁定二进制且 Windows 门禁 15 分钟）；README/目录多用中文名不构成规范参考。
- 实际引入成本：模式借鉴 XS；完整多平台 CI + 源码内 Go 引擎为 L/M。
- 更轻量替代：微光已有 `scripts/check.py`、`scripts/scan_leaks.py`、`scripts/workspace_audit.ps1`、`release.yml`；在其上增加命名套件、许可清单核对与版本基线检查即可，无需引入其工程栈。

### S-02 Seal

- 仓库：https://github.com/JunkFood02/Seal
- 参考版本：默认分支 `main` 快照 `5a4f5fb920e668424b4ffffa321d36f269c2e019`；最新标签 `v2.0.0-alpha.5` = `b7a629e17ec5af3aad20954285300a789c0fb752`（稳定版 v1.13.1 见既有 Android 调研，本轮未复审其 tag 指向；`pushed_at` 2026-11-25）
- 许可证标识：GPL-3.0
- 可借鉴：CONTRIBUTING 明确“不用模板或缺信息会忽略/关闭 Issue”的范围控制；`Issue-Handler.yaml`、`close-stale-issues.yml` 等反馈自动化；`fastlane/` 91 个商店元数据文件；`buildSrc/src/main/kotlin/Version.kt` 集中版本；手工触发的 `android.yml` 把签名 secret 仅放在发布 job。
- 不适合本项目：自动化测试只有 `ExampleUnitTest.kt` / `ExampleInstrumentedTest.kt` 两个示例（目录树核对），不能作为测试标杆；`app/` 236 文件单模块；作者在 CONTRIBUTING 自述“toy project”；PR CI 仅 `./gradlew buildGenericRelease`，无 lint/单测显式步骤；`sign-android-release@nightly` 这类可变引用供应链面更大。
- 实际引入成本：XS（模板与工作流模式，不复制代码）。
- 更轻量替代：微光 Issue 表单已用 GitHub 原生 forms；只需补一个“站点/解析失效”表单，不必引入 Issue-Handler 或赞助流程。

### S-03 YTDLnis

- 仓库：https://github.com/deniscerri/ytdlnis
- 参考版本：默认分支 `main` 快照 `b2087665750f3961915b9e66552c2304b30876d1`；最新标签 `v1.9.1.1` = `2bec7edf34801c4a633223023a229c2ad591776d`（`pushed_at` 2026-12-23）
- 许可证标识：GPL-3.0
- 可借鉴：CONTRIBUTING 内 **AI Contribution Policy** 五条（人工 100% 负责、禁止未本地编译测试的“干提交”、显著 AI 生成需披露、许可合规、精简冗长样板）；`nightly.yml` 仅在 `main` 有新提交时重建单个滚动预发布 `nightly-YYYYMMDD-beta` 并从 git log 生成说明；`android.yml` 按 `github/fdroid/izzy` 三 flavor 矩阵构建；单测同时包含 Kotlin（`LyricsProviderOrderTest` 等 4 个实际用例）与 Python（`app/src/test/python/test_lyrics_core.py`、`test_sectionmerge.py`）；`work/DownloadWorker`、`CancelScheduledDownloadWorker`、`MoveCacheFilesWorker` 等 WorkManager worker 与 `database/`、`util/`、`core/` 分包；多语言 `docs/`。
- 不适合本项目：908 文件的单 `app` 模块未按业务域拆模块；仓库 135 MB（含原生库/资源）；可核对的实际单测只有 6 个 Kotlin + 2 个 Python 文件，对核心解析/下载覆盖有限（仅文件数事实，未测覆盖率）；`tg-bot.yml` 与 Telegram secrets 通知对微光非必需。
- 实际引入成本：XS。
- 更轻量替代：只取“AI 贡献政策”和“nightly-if-moved”两条；其单模块现状不适合作为微光 Android 目录拆分模板。

### S-04 NewPipe

- 仓库：https://github.com/TeamNewPipe/NewPipe
- 参考版本：默认分支 `dev` 快照 `da0f329abcd316aa57122bc96034376ab0a8926f`；最新标签 `v0.29.3` = `8e15d04efea1285839c9e1f9fcd0792d8476770b`（`pushed_at` 2026-12-22）
- 许可证标识：GPL-3.0
- 可借鉴：`.github/workflows/ci.yml` 含 `gradle/actions/wrapper-validation`、`assembleContinuous lintContinuous testDebugUnitTest`、以及 API 23（x86）与 API 35（x86_64）的 `android-emulator-runner` `connectedCheck` 矩阵，失败时上传测试报告 artifact；`shared/` 模块有 `commonTest` 28 个测试 + `app/src/test` 37 + `app/src/androidTest` 11；Issue 模板配套 `linked-issue-check`、`template-label`、`pr-labeler`、`no-response` 工作流；贡献文档强调单 PR 单问题与崩溃报告自动附带诊断。
- 不适合本项目：NewPipe 的 AI 政策为“**严格禁止**生成式工具/AI/LLM/agent”，与微光长期 AI 辅助开发模式直接冲突，不采用；`shared` 已迁 Kotlin Multiplatform 并带 `iosApp/`、`desktopApp/`，与微光当前 Windows Python/QML + Android Kotlin/Compose 双栈边界不匹配；`fastlane/` 3236 个文件的开销不适合当前阶段。
- 实际引入成本：模式借鉴 XS；KMP 迁移为 XL（不推荐）。
- 更轻量替代：共享测试样本微光已有 `tests/fixtures/share-import.json`（`docs/plans/ANDROID-OSS-RESEARCH.md` 第 4 节），继续以“规范 + JSON 夹具/测试向量”共享，而非迁移跨平台代码。

### S-05 NewPipeExtractor

- 仓库：https://github.com/TeamNewPipe/NewPipeExtractor
- 参考版本：默认分支 `dev` 快照 `def45736808393c2fd9bef01377c9fd6749ead47`；最新标签 `v0.27.2` = `e76654f392ba369199e9bbbed4fcd846cfc3b10d`（`pushed_at` 2026-12-22）
- 许可证标识：GPL-3.0
- 可借鉴：解析能力作为独立库发布（JitPack，以及 Maven Central 按 commit 短哈希的 `-SNAPSHOT` 供集成方测试；README 给出 `includeBuild`/本地发布方式）；`extractor/src/main/java/org/schabi/newpipe/extractor/services/<site>/{extractors,linkHandler}` + `exceptions`、`localization`、`downloader` 等分层；`extractor/src/test/resources/mocks/` 下 794 个 mock 资源 + 135 个测试 Java 文件；CI 对 PR/推送默认 `-Ddownloader=MOCK`、每日定时任务切换 `REAL`（`npe_ci.yml`），并运行 `./gradlew check` 与聚合 JavaDoc；`.github/dependabot.yml` 每日检查 gradle 与 github-actions；贡献文档要求先有 issue、一 PR 一问题、声明维护意愿。
- 不适合本项目：仅支持 YouTube / SoundCloud / Bandcamp / PeerTube / media.ccc.de 5 个海外站点，不含国内站点；Java 库与 NewPipe 内容模型强绑定；贡献文档明示因迁移 Kotlin 暂停新功能 PR。Luma 的 `android/src/app/link/mobile/` 纯 Java 内核已是 UI 无关层，无需引入此库。
- 实际引入成本：作为依赖引入 M–L；只借鉴目录/夹具/CI 分层 XS。
- 更轻量替代：微光现有 Java 内核 + 离线 `android/tests/*Checks.java` 已具备同构基础，补“按站点分包 + 共享向量”即可。

### S-06 yt-dlp

- 仓库：https://github.com/yt-dlp/yt-dlp
- 参考版本：默认分支 `master` 快照 `525b8ebc637f3b8c85172755d6a606bd741b4080`；最新标签 `2026.12.12` = `86991dfea6bcfd83eb25c29579026f60460aed13`（`pushed_at` 2026-12-22）
- 许可证标识：API 标识 Unlicense；仓库另有 `THIRD_PARTY_LICENSES.txt` 及多许可依赖（Luma `THIRD-PARTY-NOTICES.md` 已记录组合许可）
- 可借鉴：extractor 契约（类名 `*IE`、`_VALID_URL`/`suitable`、在 `yt_dlp/extractor/_extractors.py` 注册、`common.py` 基类）与 `CONTRIBUTING.md` 强制“每个 extractor 至少一个测试，不可达也需带原因 `skip`”；`test/test_all_urls.py:16-25` 对样例 URL 断言“恰好命中唯一 extractor”；`devscripts/make_lazy_extractors.py` 生成惰性 extractor 降低导入开销；`yt_dlp/plugins.py` 以 `yt_dlp_plugins` 命名空间从配置目录/zip 加载插件并提供 `YTDLP_NO_PLUGINS` 开关（源码注释明示插件 API 不保证向后兼容）；`.github/workflows/core.yml` 以路径过滤跳过与改动无关的 extractor、仅在网络相关文件变更时加 `--flaky`、矩阵覆盖 Ubuntu+Windows 与 Python 3.11–3.15/PyPy；Actions 按 commit SHA 固定并附版本注释；`bundle/requirements` 带 `--require-hashes`；`devscripts/` 提供 `update-version.py`、`make_changelog.py`、`make_supportedsites.py` 等生成脚本。
- 不适合本项目：972 个 extractor 文件/977 个 extractor 目录文件的 Python 单栈规模；插件框架当前对微光是额外维护面（API 自不稳定、需文档与兼容测试）；lazy extractor 生成器绑定其模块布局，微光 `worker.py` 分派规模远小，收益有限。
- 实际引入成本：接口约定+唯一匹配测试 XS；引入插件框架 M+（当前不建议）。
- 更轻量替代：`dict` 映射或装饰器注册表（OSS-001）即可覆盖收益，无需动态导入/zip 插件。

### S-07 BDL

- 仓库：https://github.com/Yuelioi/bdl
- 参考版本：默认分支 `main` 快照 `140014f54d4839d4fab825114b492ffe8ae975a7`（= 标签 `v1.2.3`；`pushed_at` 2026-12-20）
- 许可证标识：MIT
- 可借鉴：Rust workspace 分层——`crates/bdl-core`（66 文件：领域/解析/规划/下载/存储/诊断）、`crates/bdl-tauri`（队列编排/命令/系统集成）、`crates/bdl-cli`、`crates/bdl-mobile-{execution,media,storage,credentials}`、前端在 `apps/desktop`；`scripts/check.sh`（以及 `check.ps1`）一份检查清单涵盖 fmt、clippy `-D warnings`、workspace tests、Windows 子进程策略 grep 校验、前端 build/lint/style/test、`git diff --check`；`CONTEXT.md` 领域术语表 + `AGENTS.md`；`docs/{ARCHITECTURE,DEVELOPMENT,RELEASE_CHECKLIST,UI_DESIGN,DIAGNOSTICS}.md` 与 `docs/releases/vX.Y.Z.md`；`crates/bdl-core/src/error-catalog.json` 稳定错误码 + 追踪 ID + 前端按完整码再按点分段回退 + 仅对登记码开放恢复动作（`docs/DEVELOPMENT.md` 第 142 行起）；版本脚本多端一致；文档明确“功能测试/截图通过不等于视觉验收”。
- 不适合本项目：Tauri + Vue + Rust 技术栈与微光完全不同；59 份 docs、47 个测试相关文件对当前团队规模偏重；4 个 `bdl-mobile-*` crate 是 Rust 移动方案，不适用于微光 Kotlin + Java 内核。
- 实际引入成本：模式借鉴 XS；整套工程脚手架 L（无必要）。
- 更轻量替代：只取三件事——`CONTEXT.md` 式术语表、单一 check 清单、错误目录/测试向量。

### S-08 Download Navi

- 仓库：https://github.com/TachibanaGeneralLaboratories/download-navi
- 参考版本：默认分支 `master` 快照 `10c7f9e5b306f66b122782e4878446d0ff2ac9b9`；最新标签 `1.6.2` = `5cee501d5cc940407283dc862683cad61a42b242`（`pushed_at` **2025-05-24**）
- 许可证标识：GPL-3.0
- 可借鉴：单模块内清晰包分层 `core/{model,system,storage,utils,exception,urlnormalizer,sorting,filter}` 与 `ui/*` 隔离；4 个单测聚焦 URL 归一化、摘要、模型、工具；`MAINTAINERS`、`NEWS.md`、`PRIVACY.md`、PR 模板。
- 不适合本项目：`pushed_at` 停在 2025-05-24、单一维护者、仅 4 个单测、1 个 Android workflow——按开源维护视角是巴士系数与自动化不足的反例，不作为流程标杆。
- 实际引入成本：XS。
- 更轻量替代：微光 `tests/` 已远超其测试规模，无需引入。

### S-09 LibreTorrent

- 仓库：https://github.com/proninyaroslav/libretorrent
- 参考版本：默认分支 `master` 快照 `0dffe565ba94fff38e0eea4a326d01d38678d8fd`；最新标签 `4.1.1` = `ae96f20b9852d2140fd704a3f2451ed7679e35a0`（`pushed_at` 2026-12-22）
- 许可证标识：GPL-3.0（仓库 `LICENSE.md`）
- 可借鉴：`core/model/{data,session,filetree}` 领域拆分；9 个 JVM 单测（含 `FakeIPFilter` 测试替身）；`.gitlab-ci.yml` 明确 `lintDebug` → `assembleDebug` → `debugTests` 三段并产出 lint 报告；`.gitlab/merge_request_templates/Default.md`；`key.properties.example` 签名配置示例；项目近期活跃。
- 不适合本项目：GitLab 托管；单模块 Java + UI 体积大；CONTRIBUTING 与 Download Navi 文本逐字相同（模板复用痕迹，不能当作独立实践佐证）；无版本目录/依赖自动更新。
- 实际引入成本：XS。
- 更轻量替代：取“Android CI 至少跑 lintDebug + debugTests”最小三段即可。

### S-10 Round Sync

- 仓库：https://github.com/newhinton/Round-Sync
- 参考版本：默认分支 `master` 快照 `bda00f8d0162acb30a343982c54e3426d2824c15`；最新标签 `v2.5.6` = `b0d1edbd67217fa6bdc10f0323b4739ff5beec4b`（`pushed_at` 2025-11-16）
- 许可证标识：GPL-3.0（`LICENSE` 与 `LICENSE_rcloneExplorer-1.7.4` 并存）
- 可借鉴：独立 `safdav` Android 库模块（自带 `lint-baseline.xml`、`proguard-rules.pro`），与 `app/` 分模块编译；`.github/workflows/dependencies.yml` 仅在 `build.gradle` 变更时触发，构建后用 IzzyOnDroid `scanapk.php` 检查是否混入非 FOSS 库；`lint.yml` 独立运行 `./gradlew lint -x :rclone:buildAll`；`crowdin.yml` + translations workflow；CONTRIBUTING 的 feature request 先问“要解决什么问题”而不是方案；`scripts/checkProfanity.py`、`generateFilelist.sh`；`app/.../workmanager/` 仅承载特定后台任务（目录存在；未核对是否用于长时下载）。
- 不适合本项目：rclone Go 二进制集成模型；近一年未推送（2025-11-16）；测试仅 2 个示例文件；引入 Crowdin/scanapk 全套对微光当前维护者是额外外部依赖。
- 实际引入成本：XS（模式）；完整 FOSS 扫描流程 S。
- 更轻量替代：Android 许可清单可在打包脚本/测试中直接对照 Gradle 依赖解析结果，无需外部 `scanapk`。

### S-11 OpenList

- 仓库：https://github.com/OpenListTeam/OpenList
- 参考版本：默认分支 `main` 快照 `8694677b03d89985cdff144daa0e92b0f14eaabf`；最新标签 `v4.2.10` = `7c26f1012c2951441233dce4ef309753fc76165d`（`pushed_at` 2026-12-23）
- 许可证标识：AGPL-3.0
- 可借鉴：`drivers/all.go` 以 87 个空白导入在编译期注册存储驱动；`internal/driver/driver.go` 最小接口 `Driver = Meta + Reader`，写能力拆为 `Mkdir/Move/Rename/Copy/Remove/Put` 等可选接口，并在接口注释写明 `ctx.Done()` 取消与上传流约定；`internal/errs` 集中错误；`renovate.json` 使用 `config:best-practices` 并明确禁用 Docker 基础镜像自动升级；`pr_title_check.yml` 校验 `feat(scope):` 等前缀并提示破坏性变更 `!`；`AGENTS.md`；中英双语 issue 模板；11 个 workflows（含 `changelog.yml`、`beta_release.yml`）。
- 不适合本项目：**AGPL-3.0**——只借鉴接口分层与自动化模式，不复制任何源码（与微光 GPL-3.0-or-later 的混合合规需单独评估）；87 驱动单体仓库与 Go 服务端形态不适合桌面/移动下载器。
- 实际引入成本：思想借鉴 XS；代码复用不建议。
- 更轻量替代：注册表 + 可选接口在微光适配器层 20–40 行即可自写。

### S-12 FFmpeg

- 仓库：https://github.com/FFmpeg/FFmpeg
- 参考版本：默认分支 `master` 快照 `a7e72d612fffb27ba8de15ec2f3bf143c7dd3bc8`（`pushed_at` 2026-12-23）；未引用 `git ls-remote` 的旧式 `v0.x` 标签作为最新版本
- 许可证标识：LGPL-2.1+/GPL-2.0+ 混合；GitHub API 返回 `NOASSERTION`，仓库含 `COPYING.GPLv3`、`LICENSE.md`（本轮未逐条核对全部许可证；微光随包 FFmpeg 的 GPL 参数与许可全文已记录于 `THIRD-PARTY-NOTICES.md:12`）
- 可借鉴：`MAINTAINERS` 按子系统登记负责人与状态码 `[X]` 废弃/`[0]` 无维护/`[1]` 低带宽/`[2]` 正常维护，并可链到子系统提交 profile（本次核对结构与前 35 行）；`tests/fate/` 129 文件 + `tests/checkasm/` 168 文件 + `tests/` 共 7026 文件的分层测试目录；`libavcodec/libavformat/libavfilter/libavutil...` 库边界与 `fftools/`（57 文件）CLI 分离；`Changelog`、`RELEASE`、`doc/`（114 文件）。
- 不适合本项目：C 构建系统、FATE 样本回归与 7000+ 测试文件远超微光需求；微光仅通过第三方归档消费其二进制，不维护其源码。
- 实际引入成本：无直接引入；治理参考 XS。
- 更轻量替代：微光只需一页“模块负责人/测试映射”表即可获得等价收益。

### S-13 Android 官方架构示例（architecture-samples）

- 仓库：https://github.com/android/architecture-samples
- 参考版本：默认分支 `main` 快照 `ee66e1526b84c026615df032c705842b7d2a521f`；无版本标签（`git ls-remote --tags` 为空；`pushed_at` 2026-12-19）
- 许可证标识：Apache-2.0
- 可借鉴：`gradle/libs.versions.toml` 版本目录集中全部依赖与版本；`shared-test/` 独立测试夹具模块（`FakeTaskRepository`、`FakeTaskDao`、`FakeNetworkDataSource`、`DatabaseTestModule`、`RepositoryTestModule`、`MainCoroutineRule`、`CustomTestRunner`）被 `src/test` 7 个单测与 `src/androidTest` 7 个界面测试共用；`.github/workflows/build_test.yaml` 先复制 `.github/ci-gradle.properties` 再跑 API 29 模拟器 `connectedCheck`，失败/总是上传报告；`spotless/` 版权头模板；`renovate.json` 按 Kotlin 相关依赖分组每日检查；`CODEOWNERS`；CONTRIBUTING 的 CLA 说明。
- 不适合本项目：单 TODO 示例规模小（119 文件）；CLA 对微光属重型治理，不作要求；模拟器 CI 成本对当前 Android 原型尚早；其 Hilt/ViewModel 分层与微光现有纯 Java 内核不同，不必照搬框架。
- 实际引入成本：版本目录/测试夹具/CI 模式 XS–S；Hilt/CLA 不推荐引入。
- 更轻量替代：微光可直接把 `tests/fixtures/*.json` 作为双端共享夹具，Android 侧 JUnit 测试引用同一 JSON，无需新建独立模块。

## 4 主题对照矩阵

状态口径：**已有**（现有实现+可定位证据）/ **部分**（有基础但缺口明确）/ **未发现**（本轮未找到）/ **不适用** / **未取证**。

| 主题 | 代表来源与做法 | 微光现状（证据） | 建议 |
|---|---|---|---|
| 项目目录组织 | S-01 `app/core` + `android` + `pan` + `tools` + `使用文档`；S-07 `crates/*` + `apps/desktop` + `docs/releases`；S-13 `gradle/libs.versions.toml` | 部分：`link_downloader/` 219 文件、`tests/` 225 项、`docs/` 58 文件、`android/` 66 文件、`scripts/` 38 项；目录职责见 `docs/architecture/ARCHITECTURE.md:22-35`；Android 单模块、无版本目录 | OSS-002；结构与依赖分析交 AI-01 |
| 核心模块拆分 | S-07 core/tauri/cli/mobile 分层；S-09 `core/model/{data,session,filetree}`；S-11 `internal/driver`；S-12 `libav*` 与 `fftools` 分离 | 部分：`docs/history/OSS-AUDIT-2026-12-23.md:65-69` 已记录 `controller.py` 7704 行/378 函数与 `worker._run` 单函数过大；当前 `worker.py` 1732 行、48 处 `if operation` | OSS-001（适配器边界）；控制器拆分交 AI-01/02，不重复 |
| 下载引擎隔离 | S-01 Go `pan/` 源码 + Python 核心；S-09 libtorrent 封装在 `core/model/session`；S-10 `safdav` 独立模块 | 已有：`pan-engine` 为独立进程 JSON IPC（`docs/architecture/ARCHITECTURE.md:40`）；Android 纯 Java 内核 UI 无关（`android/README.md` A09 段）；Windows 有 `stage_cleanup`/`queue_publish` 边界（既有审查） | 保持；不为“模块多”而改架构 |
| 站点适配器设计 | S-06 `*IE` 契约 + `_extractors.py` 注册 + `test_all_urls.py` 唯一匹配；S-05 `services/<site>/{extractors,linkHandler}`；S-11 最小接口 + 可选能力接口 | 部分：`worker.py:830` `_run` 集中分派 48 个 operation；站点模块为平铺文件（`docs/architecture/ARCHITECTURE.md:30`）；未见显式注册表/契约测试 | **OSS-001** |
| 插件扩展方式 | S-06 `yt_dlp_plugins`（API 自述不保证兼容、有禁用开关）；S-10 外置 rclone 二进制；S-11 编译期空白导入注册 | 未发现插件机制；站点规则随发版或 `core_update.py` 内核更新；`link_downloader/core_update.py` 已存在（离线单测见既有对标报告） | 当前**不引入插件框架**，只做 OSS-001 注册表；内核热更新沿用现有 |
| 错误处理 | S-01 `app/core/errors.py` Rule 表 + `explain.py`；S-07 `error-catalog.json` + traceId + 前缀回退；S-08 `core/exception` | 部分：`link_downloader/failure_help.py:8-36` 规则元组；`worker.py:618-710` 字符串匹配诊断；`android/.../ErrorMapper.java:9` 独立实现 | **OSS-004** |
| 自动化测试 | S-05 794 mock + `MOCK|REAL` 双模式；S-04 模拟器 API 23/35；S-13 `shared-test` 夹具模块；S-01 `release_check.py` 单一门禁 | 部分：`tests/test_*.py` 194 模块；CI 15 模块、发布 16 模块、CONTRIBUTING 4 模块（`ci.yml:49,85,88,91`、`release.yml:115-121`、`CONTRIBUTING.md:33`）；Android 无 Gradle 单测/CI | **OSS-002 + OSS-003 + OSS-008** |
| 发布自动化 | S-01 打包校验 + 每版发布说明 + R2 镜像；S-07 `verify-release-tag.mjs`/`RELEASE_CHECKLIST`；S-03 nightly-if-moved；S-06 `workflow_call` 发布工作流 | 已有且较强：`release.yml:34-80` 校验 tag=SHA 与版本一致；`:88-98` 要求 `release-notes/<tag>.md`；`:106-122` 发布前跑离线门禁；`:124-137` 构建并 `verify_portable.py`；`release.yml:296` `--target SOURCE_SHA` | 保持；补 OSS-010 轻量校验 |
| 版本维护 | S-01 `tools/android_baseline.json` 单调性检查；S-07 `version.mjs/.ps1/.sh`；S-03 `PackageVersionTest`；S-13 版本目录 | 部分：版本集中在 `pyproject.toml:3`、`link_downloader/brand.py`、`release_meta.py`（`release.yml:71-80` 校验）；Android `versionCode=11`/`versionName=0.11.0-a11` 位于 `android/build.gradle.kts:18-19` 手改；无基线检查 | OSS-002 / OSS-010 |
| 上游依赖更新 | S-01 每周 `kernel` 三频道矩阵；S-05 dependabot 每日 + REAL 每日 CI；S-06 SHA 固定 actions + hash 锁定测试依赖 + 生成脚本；S-11 renovate；S-13 renovate 分组 | 部分：`.github/dependabot.yml:3-16` 仅 github-actions + uv 每周；无 `schedule` 上游检查（`ci.yml:3-7` 仅 push/PR）；`pyproject.toml:9` 锁 `yt-dlp==2026.11.23`，上游最新标签 `2026.12.12`；`engines.lock.json:3-5` 锁 Link `v2.8.1`，上游最新 `v2.9.2` | **OSS-005**；供应链固定 OSS-011 |
| Android 后台任务 | 官方规则已由 `docs/plans/ANDROID-OSS-RESEARCH.md` 第 4 节取证（dataSync FGS 6h/24h 超时、UIDT、长时 WorkManager 配额）；S-03 `DownloadWorker`（WorkManager）；S-10 `workmanager/` 目录（仅模式存在） | 部分：A11 使用 `TransferService` dataSync 前台服务 + 超时处理（`android/README.md` A07/A09）；未见长下载迁 WorkManager | 维持既有调研结论：长下载留在 FGS/UIDT 评估线，**不**整体迁 WorkManager；无新增发现 |
| 开源贡献流程 | S-03 AI 贡献政策；S-04/S-05 issue-first、单 PR 单问题、AI 禁止（不采纳）；S-10 小 PR/聚焦 PR；S-07/S-11 `AGENTS.md`；S-13 CLA | 部分：`CONTRIBUTING.md:3-52` 有环境/门禁/红线/欢迎方向；PR 模板含验证清单与回滚/截图；`CODE_OF_CONDUCT.md`、`.github/SECURITY.md` 已有；**无 AI 贡献政策、无 Android 贡献章节** | **OSS-007** |
| 维护文档 | S-07 `CONTEXT.md` + `DEVELOPMENT` + `ARCHITECTURE` + `RELEASE_CHECKLIST` + `releases/`；S-01 开发说明 + 发布说明；S-04 `doc/gradle.md`；S-02 fastlane 元数据 | 部分：`docs/README.md` 索引 + 57 份 md + `CHANGELOG.md` + `release-notes/`；`docs/architecture/ARCHITECTURE.md:3-7` 同一文件混放 v0.1.0 当前入口与 CN6.5 历史约定；无模块级术语表 | 文档治理交 AI-05；OSS-007 只补贡献者必需的 AI 政策与 Android 章节；可选 `CONTEXT.md` 式术语表 |
| 用户反馈处理 | S-06 5 类 Issue form（含 `1_broken_site.yml`）+ label-handler/sanitize-comment；S-04 linked-issue-check/template-label/no-response；S-02 Issue-Handler/close-stale；S-11 双语模板；S-10 问题优先提问 | 部分：`.github/ISSUE_TEMPLATE/` 有 `bug_report.yml`（version/area/repro/logs）、`feature_request.yml`（problem 优先，已符合 S-10）、`config.yml` 关闭空白 issue 并给 SECURITY/Discussions 链接；无平台字段与“站点失效”专用表单 | **OSS-009** |
| 第三方许可/合规 | S-01 `notices/manifest.json` + `tools/notices.py` 对实际包核对；S-10 `scanapk` 仅在依赖变更时跑；S-06 `generate_third_party_licenses.py`；微光自身 `build_portable.py:840-859` + `verify_portable.py:464-468` | 部分：Windows 便携包已生成 `licenses/` 并记录来源；`THIRD-PARTY-NOTICES.md:47` 明示 Android 依赖未列入，“若未来单独公开分发 APK，须单独生成其依赖与许可清单” | **OSS-006** |

## 5 发现与建议

> 说明：以下均为工程改进建议（RECOMMENDATION），不构成业务缺陷；`require_senior_review` 与成本/回归风险见对应 JSON 分片。每条至少一个真实来源（第 3 节 S-编号，访问日期 2026-12-24）。

### OSS-001 站点适配器缺少显式契约与注册表（P1 · FACT + RECOMMENDATION · HIGH · M · 回归 MEDIUM）

- **现状证据**：`link_downloader/worker.py:830` `_run(request)` 以 operation 字符串分派；全文件 1732 行，`_run` 内出现 48 处 `if operation`（`grep -c 'if operation' link_downloader/worker.py`=48；首个分支 `:833`，`inspect_*` 分支 `:842-1178`）。站点模块平铺在 `link_downloader/`（`docs/architecture/ARCHITECTURE.md:30`），新增站点/操作依赖约定而非显式注册与契约测试；`docs/history/OSS-AUDIT-2026-12-23.md:67-69` 已记录同一根因。
- **参考来源**：S-06 yt-dlp（`yt_dlp/extractor/_extractors.py` 注册、`CONTRIBUTING.md` 每 extractor 一测试、`test/test_all_urls.py:16-25` 唯一匹配断言）；S-11 OpenList（`drivers/all.go` 87 个空白导入 + `internal/driver/driver.go:10-42` 的 `Driver=Meta+Reader` 与可选能力接口）；S-05 NewPipeExtractor（`services/<site>/{extractors,linkHandler,exceptions}`）。
- **建议**：在 `link_downloader/` 增加一个轻量适配器层：每个 URL 站点对应一个模块，暴露统一字段/函数（匹配规则、`inspect`、`download`、错误映射）并在单一映射表（`dict` 或装饰器）登记；先把现有 48 个分支按 operation 原样搬入登记项，保持外部请求/响应 JSON 不变；新增“路由唯一性”测试（同一 URL 只命中一个适配器；未命中落入未知/通用通道）。不做动态插件加载、不做 zip 插件。
- **验收**：新增一个 operation 只需“登记表 1 行 + 处理函数 1 个”；路由测试枚举全部登记项并断言示例 URL 唯一命中；现有 `tests.test_upstream_parity_*`、`tests.test_next_ui_*` 离线回归不变通过（待执行）。

### OSS-002 Android 正式开发前缺标准 Gradle 工程基线（P1 · FACT + RECOMMENDATION · HIGH · S · 回归 MEDIUM）

- **现状证据**：`git ls-files` 无 `gradlew`/`gradlew.bat`/`gradle/wrapper`；`android/build.gradle.kts:3-6` 插件版本、`:79-92` 十余项依赖全部硬编码字符串；`:68-69` `lint { abortOnError = false }`；单模块靠 `:22-30` 覆盖 `sourceSets`；`android/build.py:12-37` 从环境变量/`local.properties` 找 SDK、JDK，`find_gradle()` 回退搜索系统 Gradle；Android 检查靠 `android/tests/check_a09.py:40-47` 调用 `javac.exe`/`java.exe`；`.github/dependabot.yml:1-16` 未登记 gradle 生态；全部 workflows 中无 Android 字符串（`grep -rn android .github/workflows` 为空）。
- **参考来源**：S-13 architecture-samples（wrapper、`gradle/libs.versions.toml`、`shared-test`、renovate 分组）；S-04 NewPipe（`wrapper-validation`、JVM `assembleContinuous lintContinuous testDebugUnitTest`、模拟器矩阵）；S-05 NewPipeExtractor（`.github/dependabot.yml` 每日 gradle/actions）；S-09 LibreTorrent（`lintDebug`/`assembleDebug`/`debugTests`）；S-01 Link（Android `app/src/test` 33 个 JUnit 文件、开发者文档要求 `gradlew :app:lintDebug :app:testDebugUnitTest`）。
- **建议**：Android 公开测试版前完成四件事：① 提交 Gradle Wrapper 并固定发行版校验和；② 引入 `gradle/libs.versions.toml`（或等价常量集中）；③ 把现有 `android/tests/*Checks.java` 迁为 JVM 单元测试（或保留 main 型检查但由单个 Gradle task 调用），`lint` 改 `abortOnError=true` 或先建 baseline 再禁止新增告警；④ `dependabot.yml` 增加 `gradle` 生态（或 Renovate）。`android/build.py` 保留为薄包装即可，不新增其他构建工具。
- **验收**：干净环境仅设 `JAVA_HOME`/`ANDROID_HOME` 后，一条 `gradlew` 命令完成 `assembleDebug lintDebug testDebugUnitTest`；CI 新增同一命令的 Android job 至少覆盖编译+JVM 单测（模拟器/真机不在必跑门禁）；`dependabot.yml` 含 gradle 条目；下载/恢复语义与现有 A11 离线证据不变。

### OSS-003 本地门禁与 CI 测试分层分散，缺单一入口（P1 · FACT + RECOMMENDATION · HIGH · S · 回归 MEDIUM）

- **现状证据**：`tests/test_*.py` 共 194 个模块（`ls tests/test_*.py | wc -l`=194）；`.github/workflows/ci.yml` 仅一个 `offline-windows` job（`:13-15`，触发仅 `push`/`pull_request` 到 `main`，`:3-7`），执行 15 个测试模块（`:49,85,88,91`）；`.github/workflows/release.yml:115-121` 执行 16 个模块（多 `test_installer_ui`）；`CONTRIBUTING.md:30-34` 只列 4 个核心模块，三处名单不同步；`scripts/check.py:1` 是环境/引擎自检而非测试套件入口；无定时上游/联网检查 workflow，也无 Android job。
- **参考来源**：S-01 Link（`tools/release_check.py` 一份检查清单 + `--list`/子集，`使用文档/开发说明.md:83-103`；`.github/workflows/ci.yml` Windows/Linux/Go/Android/每周 kernel 五路复用；每周 `kernel` 以 stable/nightly 频道安装 yt-dlp 跑内核与离线测试）；S-05 NewPipeExtractor（`.github/workflows/ci.yml` PR/推送默认 `MOCK`、每日 `schedule` 切 `REAL`）；S-07 BDL（`scripts/check.sh`/`check.ps1` 单一清单）；S-06 yt-dlp（`core.yml` 与 `quick-test` 分层、路径过滤、网络相关改动才加 `--flaky`）。
- **建议**：新增/扩展一个仓库内确定性入口（例如 `scripts/gate.py` 或按 AI-03 的 `dev.ps1` 方案，二选一，避免重复工具），以“套件名 → 模块/脚本列表”数据表驱动，支持 `--list` 与按套件运行；CONTRIBUTING、CI、release 全部调用同一入口的套件名。分层：① `fast`（每次改动的直接模块/契约测试）；② `module`（模块完成）；③ `frozen`（候选冻结/发布，现有 15–16 套件 + 安装器/verify_portable）；④ `upstream`（每周或手动、非阻断：新 yt-dlp/引擎候选 + 公开无账号用例，只报告不发布；具体由 OSS-005 落地）。不要求 PR 跑全量 194 个模块。
- **验收**：入口 `--list` 输出套件与模块计数；`CONTRIBUTING` 命令与 CI/release 调用名称一致（可 grep 校验）；CI/release 任一失败均非零退出；预留的 `upstream` 套件名与 OSS-005 workflow 对接。

### OSS-004 错误诊断规则分散，缺统一可测试错误目录（P2 · FACT + RECOMMENDATION · HIGH · S · 回归 MEDIUM）

- **现状证据**：`link_downloader/failure_help.py:8-36` 用元组表定义 `_RULES`（6 条）与 `_VIDEO_RULES`（17 条）及分类/建议；`link_downloader/worker.py:618-631` `_platform_diagnostic()` 与 `:632-710` `download_diagnostic()` 再做一套英文/中文关键字与固定文案匹配；`android/src/app/link/mobile/ErrorMapper.java:9` 有第三套 `classify(...)`；测试 `tests/test_failure_help.py` 仅覆盖 Python 侧规则（文件存在，本轮未运行）。三处对“登录/限流/空间不足/资源失效”等类别各自维护。
- **参考来源**：S-01 Link（`app/core/errors.py:11-113` 单一 `RULES` + `Rule(pattern,hint,head,body,tags)`，`app/explain.py` 组织“出了什么事+怎么办”）；S-07 BDL（`crates/bdl-core/src/error-catalog.json` 稳定错误码由 Rust 与 TypeScript 共用、完整码→点分段回退、仅登记码启用恢复动作、traceId 关联诊断，见 `docs/DEVELOPMENT.md` 第 142 行起）；S-08 Download Navi（`core/exception` 包）。
- **建议**：先定一份**共享规范 + 测试向量**（`tests/fixtures/errors.json`：输入片段 → 期望类别/错误码/是否可自动重试/是否需人工处理），不急于跨语言生成代码；Python 侧让 `failure_help` 与 `worker.download_diagnostic` 共用同一规则表或明确分层（底层诊断码 → 静态文案表）；Android `ErrorMapper` 与 Python 测试共同读取同一向量文件并断言一致。保持“仅返回固定文案、不回显原始响应/URL 签名”的既有隐私边界。
- **验收**：同一组向量在 Python 与 Android 检查中分类一致；新增/修改一条规则只改规则表条目 + 向量；现有脱敏与静态文案测试通过（待执行）。

### OSS-005 上游内核/引擎更新完全手工，缺定期上游检查（P2 · FACT + RISK · HIGH · S · 回归 LOW）

- **现状证据**：`pyproject.toml:8-12` 锁定 `yt-dlp==2026.11.23`、`yt-dlp-ejs==0.8.0`；2026-12-24 查询上游最新标签为 `2026.12.12`（S-06）；`engines.lock.json:3-5` 锁定 `LinkDownloader-2.8.1-windows.zip`，S-01 最新标签为 `v2.9.2`；`THIRD-PARTY-NOTICES.md:12-13,46` 记录二进制取自第三方归档且上游未附完整构建 CI；`.github/dependabot.yml:3-16` 只覆盖 `github-actions` 与 `uv`（uv 可提 PR，但没有“新 yt-dlp 候选是否破坏现有测试”的定时验证）；全部 workflows 无 `schedule` 触发；`link_downloader/core_update.py` 提供 wheel 热更新链路（存在性已核对，本轮未审其覆盖率/接线）。
- **参考来源**：S-01 Link（`.github/workflows/ci.yml` 每周 `kernel` job：分别安装 bundled/stable/nightly yt-dlp 后跑“内核接口 核心离线测试”，并配 `tools/ci_ffmpeg.py` SHA 校验、`tools/ffmpeg.json` 打包锁定、`docs/ENGINE-UPGRADE.md` 式升级记录）；S-05 NewPipeExtractor（dependabot 每日 gradle/actions + 每日 REAL CI）；S-03 YTDLnis（nightly 仅 main 变化时构建）；S-11 OpenList（`renovate.json` `config:best-practices`）；S-06 yt-dlp（`devscripts/update-version.py`、`make_changelog.py`、`make_supportedsites.py` 与 hash 锁定测试依赖）。
- **建议**：新增一个 `workflow_dispatch` + 周 `schedule` 的上游检查（只读/只测，不发布）：① 读取当前 pin 与上游最新稳定/预发布 tag（yt-dlp、yt-dlp-ejs、Link 归档、Deno、FFmpeg-Builds 独立版本），输出差异摘要到 Job Summary/artifact；② 在隔离 venv 安装候选 yt-dlp，跑现有 `kernel`/离线核心子集（不触真实账号），失败只标注不阻断；③ 在 `docs/ENGINE-UPGRADE.md` 固定升级检查单（SHA-256、协议兼容、离线回归、回退包），生产 pin 仍由人工合并。可另在 `THIRD-PARTY-NOTICES.md` 记录对 FFmpeg 上游独立发行的跟进条件，避免长期只跟 Link 归档。
- **验收**：workflow 可手动与周定时运行；摘要包含“当前 pin vs 上游最新”；候选测试结论可复查；不产生 release/不 commits；现有 CI 阻断逻辑不变。

### OSS-006 Android APK 第三方许可清单与自动核对缺口（P2 · FACT + RISK · HIGH · S · 回归 LOW）

- **现状证据**：`THIRD-PARTY-NOTICES.md:47` 明示 `android/` 的 Gradle/Kotlin/AndroidX/Compose 传递依赖未列入，“若未来单独公开分发 APK，须单独生成其依赖与许可清单”；Windows 侧已有 `scripts/build_portable.py:840-859` 生成 `licenses/`、`scripts/verify_portable.py:464-468` 至少核对 `licenses/LICENSE`；但无“实际 APK 内容 ↔ 许可清单”一致性检查，也无第三方库非 FOSS 检测。
- **参考来源**：S-01 Link（`notices/{common,windows,android}.txt` + `notices/manifest.json` + `tools/notices.py`，按实际 PyInstaller TOC、APK 内 `requirements-common.imy`、`go version -m` 清点并对文本摘要校验，见 `使用文档/开发说明.md`“随包许可怎么更新”）；S-10 Round Sync（`dependencies.yml` 仅在 `build.gradle` 变更时构建 APK 并用 `scanapk.php` 检查非 FOSS 库）；S-06 yt-dlp（`devscripts/generate_third_party_licenses.py` + `THIRD_PARTY_LICENSES.txt`）。
- **建议**：Android 对外分发前，在现有 Android 构建/检查脚本里增加许可清单生成：从 Gradle 解析的运行时依赖生成 `android/third_party_notices`（组件、版本、许可证、来源 URL、许可全文集合），随 APK 打入应用内“开源许可”页或 `assets/licenses/`；`verify_*` 校验“清单摘要 == 当前依赖解析结果”，依赖变化未更新清单即失败。无需引入外部扫描服务或 Crowdin。
- **验收**：当前依赖生成清单通过校验；故意新增依赖不更新清单时检查失败（离线单测）；发布 APK 内含全部清单与许可文本；`THIRD-PARTY-NOTICES.md:47` 的待办被替换为实际说明。

### OSS-007 外部贡献入口缺 AI 贡献政策与 Android 贡献说明（P2 · FACT + RECOMMENDATION · HIGH · XS · 回归 LOW）

- **现状证据**：`CONTRIBUTING.md:10-16` 只列 Windows 桌面开发环境与启动；`:18-38` 本地门禁；`:40-45` 安全/工程红线；`:47-52` 欢迎方向；全文无 AI 辅助贡献规则，也无 Android 构建/测试指引（Android 细节仅在 `android/README.md` 且混有 A10/A09 历史段落）；`.github/pull_request_template.md` 已有验证勾选与回滚/截图。项目本身高度依赖 AI 协作（`AGENTS.md`、`docs/DEVELOPMENT-RULES.md:5-21`）。
- **参考来源**：S-03 YTDLnis（CONTRIBUTING.MD “AI Contribution Policy”五条：100% 人工负责、禁止未本地编译测试的提交、显著 AI 生成需披露、许可合规、删减冗余，违规 PR 可被关闭）；S-04/S-05 NewPipe 系列（AI 严格禁止——反例，说明公开项目需要明确声明立场）；S-07 BDL（`CONTEXT.md` 术语表 + `AGENTS.md`）；S-11 OpenList（`AGENTS.md`、双模板）；S-10 Round Sync（小而聚焦的 PR、先问题后方案）；S-05 NewPipeExtractor（一 PR 一问题、声明维护意愿）。
- **建议**：在 `CONTRIBUTING.md` 增加两小节（控制在 15 行内）：① **AI 辅助贡献**——提交者对每一行负责、提交前在本地跑指定门禁、显著 AI 生成在 PR 说明中披露、不得引入第三方受版权/许可限制代码、不夹带密钥/真实账号数据、保持精简；② **Android（实验性）**——指向 `android/README.md`，写清 JDK/SDK、构建与测试命令（与 OSS-002 落地后的 wrapper 命令一致），并注明不参与 Windows 安装包。PR 模板加一条“AI 辅助生成部分已由提交者审阅并本地验证（是/否/不适用）”。
- **验收**：`CONTRIBUTING.md` 含上述两节且无相互矛盾命令；PR 模板新增一项；Android 新贡献者仅按文档可从全新克隆完成一次构建与离线检查。

### OSS-008 站点样本与 URL 路由唯一性缺共享规范（P2 · FACT + RECOMMENDATION · HIGH · S · 回归 LOW）

- **现状证据**：`tests/fixtures/` 仅 `share-import.json` 与 `worker-720p.mp4` 两项；`docs/plans/ANDROID-OSS-RESEARCH.md:46` 说明 Windows 与 Android 先共用 `tests/fixtures/share-import.json`，但它是分享解析夹具，未覆盖“URL → 适配器/操作”路由矩阵；路由相关测试分散在 `tests/test_domestic_short_links.py`、`tests/test_link_input.py`、`tests/test_identity_part_contract.py` 等模块中（文件名存在）；本轮未发现按适配器注册表枚举的“同一 URL 只命中一个适配器、每个适配器至少一个样本”的测试（状态：未发现）。
- **参考来源**：S-06 yt-dlp（`CONTRIBUTING.md` 强制每 extractor 至少一测试/带原因 skip；`test/test_all_urls.py:16-25` 对 URL 断言精确匹配列表）；S-05 NewPipeExtractor（794 个 mock 资源目录 + `MOCK|REAL` 下载器切换 + 135 个测试 Java 文件）；S-01 Link（`tools/offline/` 按 `sites.py`/`tasks.py`/`updates.py`/`boundaries.py` 等领域拆分离线测试并共用 `testkit.py`）。
- **建议**：新增 `tests/fixtures/url-routing.json`（脱敏样本：URL/分享文本 → 期望 adapter 名称/operation、以及不应命中的负例与越权/非法链接），格式与现有 `share-import.json` 风格一致；在 OSS-001 注册表基础上加一个参数化测试，枚举注册项断言：每个适配器 ≥1 正例、每条正例唯一命中、负例不被任何适配器通过；Android 的 `android/tests/check_parser.py` 读取同一文件做共享向量校验。只使用合成/脱敏链接，禁止真实私密链接与提取码。
- **验收**：注册表新增适配器但未补样本时测试失败；重复匹配（两个适配器争同一 URL）测试失败；Windows 与 Android 离线检查读取同一 fixture 并给出可定位到条目的失败信息。

### OSS-009 Issue 入口缺“站点/解析失效”专用表单与平台维度（P3 · FACT + RECOMMENDATION · HIGH · XS · 回归 LOW）

- **现状证据**：`.github/ISSUE_TEMPLATE/` 仅 `bug_report.yml`（字段 `version`/`area`/`repro`/`logs`，见 `:9,16,30,41`）、`feature_request.yml`（`problem`/`proposal`/`alternatives`/`area`/`extra`，见 `:9,17,24,29,44`）、`config.yml`（禁用空白 issue，指向 Releases/Security/CONTRIBUTING/docs/Discussions）；`bug_report.yml` 无平台（Windows/Android/插件）与“真实账号/真机/离线复现”字段，也无“站点解析失败”专用分类（`area` 下拉含“链接解析/选集”但无站点与失效阶段）。
- **参考来源**：S-06 yt-dlp（`.github/ISSUE_TEMPLATE/1_broken_site.yml` 等 5 类表单 + `label-handler`/`issue-lockdown`/`sanitize-comment` 工作流）；S-04 NewPipe（`linked-issue-check`、`template-label`、`no-response`、崩溃报告系统）；S-02 Seal（`Issue-Handler`、`close-stale-issues`、模板缺失即关闭政策）；S-11 OpenList（中英双语 issue 模板、`issue_comment.yml`、PR 标题检查）；S-10 Round Sync（feature request 先问“想解决什么问题”再问方案）。
- **建议**：新增 `.github/ISSUE_TEMPLATE/site_issue.yml`：站点/来源（B 站、小红书、抖音、快手、YouTube、网盘、直链、其他）、环节（解析失败/选集错误/下载失败/成品异常）、脱敏链接形态（BV 号或去参数 URL）、错误提示原文（提醒删 Cookie/Token/提取码/签名参数）、是否真实账号或真机、平台与版本（Windows/Android）。`bug_report.yml` 增加 `platform` 下拉与“是否真实账号/真机环境”字段。暂不加入自动关闭/机器人评论，避免维护负担；如后续 issue 量上升再考虑标签自动化。
- **验收**：新表单通过 GitHub issue form 语法校验并出现在 `config.yml` 引导中；模板字段不含任何 Cookie/Token/提取码的填写要求；版本获取路径与 README/设置页一致。

### OSS-010 发布维护可补的轻量一致性校验（P3 · FACT + RECOMMENDATION · HIGH · S · 回归 LOW）

- **现状证据**：`release.yml:71-80` 校验 tag 与 `pyproject.toml`/`brand.py` 版本一致；`:88-98` 要求 `release-notes/<tag>.md` 存在；`:106-122` 发布前跑离线门禁；`:296` 发布使用 `--target SOURCE_SHA`；`CHANGELOG.md` 采用 Keep a Changelog 并有 `[0.1.0]` 段（本轮未核对与 `release-notes/v0.1.0.md` 内容一致性）；Android 版本 `android/build.gradle.kts:18-19` 为 `versionCode=11`/`versionName="0.11.0-a11"`，与桌面版本体系独立且无单调性基线检查；`acceptance-install.yml`、`r2-preflight.yml`、`r2-smoke.yml` 均为 `workflow_dispatch` 手动触发；无 test/nightly 滚动预发布 workflow（`release.yml:16-19` 支持 `channel` 输入）。
- **参考来源**：S-03 YTDLnis（`nightly.yml`：仅 `main` 有移动才重建，删除旧 nightly，仅保留单个 `nightly-YYYYMMDD-beta`，从 `git log` 生成说明）；S-01 Link（`tools/android_baseline.json` + `tools/release_check.py` 校验 Android `versionName`/`versionCode` 不得回退且与正式标签基线一致；开发说明发布流程 4 步）；S-07 BDL（`scripts/version.mjs/.ps1/.sh` 多端一致 + `verify-release-tag.mjs` + `docs/RELEASE_CHECKLIST.md` + 每版 `docs/releases/`）；S-06 yt-dlp（`devscripts/make_changelog.py`、`changelog_override.json` schema）。
- **建议**：① 在现有发布预检脚本中增加“`CHANGELOG.md` 存在对应 `## [x.y.z]` 段且与 `release-notes/vX.Y.Z.md` 同时存在”的检查（纯文本/正则，不新增工具）；② Android 进入公开测试版后，引入一个入仓的版本基线 JSON，并在门禁中校验 `versionCode` 严格递增、`versionName` 与基线一致后才允许更新（参考 S-01 做法，自行实现）；③ 如负责人需要测试通道，再评估 YTDLnis 式“按需移动重建的单个滚动预发布”，不作为 v0.1.x 必做。
- **验收**：当前仓库检查通过；删除 `CHANGELOG` 对应版本段或 `release-notes` 文件时检查失败；Android 基线检查在模拟 versionCode 回退时失败；不改变现有发布产物名字与已发布 tag。

### OSS-011 GitHub Actions 使用可变 tag 引用（P3 · RISK + RECOMMENDATION · MEDIUM · XS · 回归 LOW）

- **现状证据**：`.github/workflows/ci.yml:23` `actions/checkout@v4`、`:26` `actions/setup-python@v5`；`.github/workflows/release.yml:34` `actions/checkout@v4`、`:84` `actions/setup-python@v5`；`release.yml:21` 工作流级 `permissions: contents: write`；`.github/dependabot.yml:3-8` 每周更新 github-actions。GitHub 上 tag 可被上游移动，发布工作流持有写权限，构成供应链面（RISK，未发现已被利用迹象）。
- **参考来源**：S-06 yt-dlp（`.github/workflows/core.yml` 以 `actions/checkout@3d3c42e5...  # v7.0.1`、`actions/setup-python@6d4fd22b...  # v7.1.0` 按 commit SHA 固定；另有 `zizmor.yml`）；S-11 OpenList（`pr_title_check.yml` 中 `actions/github-script@3a2844b7... # v9`）。
- **建议**：把 CI/release 中所有 `uses:` 改成 40 位 commit SHA 并在行尾保留 `# vN` 注释（dependabot 会继续按新 SHA 提 PR）；同时可把 `release.yml` 的 `contents: write` 收窄到发布 job（若拆 job 成本高，可先只做 SHA 固定）。不引入额外安全扫描工具。
- **验收**：`grep -nE 'uses: .+@v[0-9]' .github/workflows/*.yml` 无结果；所有 `uses:` 为 40 位 SHA 带版本注释；`dependabot.yml` 校验仍有效。

## 6 不适合微光当前阶段的“开源标准动作”

| 做法 | 来源示例 | 不采用原因 | 替代 |
|---|---|---|---|
| 引入 yt-dlp 式动态插件系统（配置目录/zip 加载、独立插件 API） | S-06 `yt_dlp/plugins.py` | 插件 API 自述不保证向后兼容；微光当前发布节奏可承受适配器随版本更新；增加加载/兼容/安全测试面 | OSS-001 静态注册表 + OSS-005 候选内核定时验证 |
| 按 OpenList 拆 80+ 驱动或按 crates 拆多语言工作区 | S-11、S-07 | 规模与团队不匹配；微光当前 1 个引擎 + 双端 UI，拆分收益低于维护成本 | 按业务域抽适配器接口；控制器拆分交 AI-01 |
| Android 改 KMP/Chaquopy/Rust mobile 共享核心 | S-04 `shared/`、S-01 Chaquopy、S-07 `bdl-mobile-*` | 既有 Android 调研已建议保留 Kotlin/Compose + Java 内核；迁移为 XL 成本且破坏 A11 验证基线 | 共享 JSON 规范/测试向量（OSS-008），不共享运行时 |
| 照搬 Seal/NewPipe 的 Issue 自动关闭与标签机器人全家桶 | S-02、S-04 | 维护者精力有限；误关真实反馈成本高；需额外 token/权限 | 先补专用 Issue 表单（OSS-009），出现量再评估单一 label 工作流 |
| 引入 CLA/CODEOWNERS/必备静态分析门槛 | S-13 CLA、spotless | 微光为个人主导 + AI 协作，CLA 阻碍外部小贡献；全量格式化会产生历史告警 | CONTRIBUTING 的 PR 模板勾选与 OSS-007 AI 政策 |
| 每次 PR 跑全量 194 个测试模块或模拟器/真机 | S-04 模拟器矩阵、S-01 多平台 40 分钟 CI | 成本高、与 `docs/DEVELOPMENT-RULES.md:26-27`“全量只在冻结时”冲突；真机/账号不能进 PR 门禁 | OSS-003 四层套件：fast/module/frozen/upstream |
| 照搬 FFmpeg FATE/checkasm 测试体系或自建引擎构建 | S-12 | 微光是 FFmpeg/pan-engine 消费者；自建构建为 L/XL 且需维护交叉工具链 | 继续锁定 SHA-256 + 文档化来源；OS-005 定时跟踪上游 |
| 引入 Crowdin、scanapk、Sponsor 等外部套件 | S-10、S-02 | 需要外部账号/服务授权，超出当前维护能力 | Gradle 依赖解析 + 本地清单校验（OSS-006） |
| 复制 AGPL/GPL 第三方源码片段 | S-11 等 | 许可证兼容与归属风险；原始任务亦禁止复制第三方源码 | 只记录模式与本报告描述，由微光自行实现 |

## 7 未取证、BLOCKED 与限制

| 项 | 状态 | 说明 |
|---|---|---|
| 竞品真实性能/稳定性/耗电对比 | 未取证 | 本轮只读目录与文档，未安装/运行任何第三方应用；不引用 README 性能宣传 |
| 竞品真实账号、真机、锁屏、安装升级 | BLOCKED | 与既有 Android 调研同一边界；无设备/账号与授权 |
| Issue/PR 响应时长、关闭率、维护者决策记录 | 未取证 | 本轮未拉取 issues/PR 时间线，避免超 GitHub API 限额与上下文成本；`pushed_at` 仅作活跃度线索 |
| NewPipe/NewPipeExtractor 实际 CI 是否全绿 | 未取证 | 只读取 workflow 定义，未查询 Actions 运行历史 |
| FFmpeg 最新发布号与完整许可逐文件核对 | 部分/BLOCKED | `git ls-remote` 标签排序不适用于其发布命名；未逐文件核对 LGPL/GPL 文本；仅核对 master 树结构与 `MAINTAINERS` 前段 |
| 第三方项目许可证全文与二进制/子模块 | 未核对 | 仅按 API/仓库 LICENSE 标识记录；实际集成前需按锁定版本核对原文 |
| yt-dlp-ejs、Deno、FFmpeg-Builds 的上游最新版本 | 未取证 | 本轮只核对 yt-dlp 与 Link 最新标签；OSS-005 建议落地时再定期查询，不在此虚构版本号 |
| 微光 Android 最新 APK 对外可安装性/签名 | 不在本节 | 见既有 Android 调研与 AI-04 章节；本轮未重新构建 APK |
| GitHub 仓库内容随时间变化 | 限制 | 所有外部引用均记录 2026-12-24 快照 commit/tag；后续复查需按对应 tag 或 commit |

## 8 本轮只读声明与交接提示

- 本轮未修改 `E:\link` 任何业务源码、测试、既有文档、构建产物、Git 历史/分支/标签/远端；仅新增本报告与 `parts/findings-AI-07.json`，临时快照在 `.tmp/engineering-audit/AI-07/`（`meta.txt`、`refs.txt`、`trees/*.json`、`raw/*`）。
- 与其它章节边界：OCI/测试/CI 方案的执行细节由 AI-03 统一落入 `06-QUALITY-GATES-PROPOSAL.md`，本报告 OSS-003 只给出“来自开源项目的模式与验收口径”，合并时去重；架构拆分由 AI-01/02 牵头，OSS-001 只约束适配器层；文档体系由 AI-05 统筹，OSS-007 只补贡献者入口必需内容。
- 标记 `requires_senior_review: true`：OSS-001（`worker.py` 分派拆分边界与回归范围）、OSS-002（Android 工程基线启用时机与 `android/build.py` 退场方式）、OSS-003（门禁入口命名与 AI-03 方案合并）、OSS-006（Android APK 许可清单分发形式）。
