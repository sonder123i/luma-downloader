# 00 执行摘要 · Luma Downloader 工程质量审计与 AI 工程效率优化调查

- **审计基线**：`E:\link`，`main` @ `7349831460df991b769a8d0bcbab0643299b51ed`（v0.1.0 tag → `22bd813`），审计日期 2026-12-24（+08:00）
- **范围**：Windows 工作台（`link_downloader/`）、经典 UI、测试（`tests/`）、Android A11（`android/`）、构建/运维脚本（`scripts/`）、5 个 GitHub Actions 工作流、文档（`docs/`、`design/`、根 README 等）
- **排除**：`.git`、`.venv`、`.tools`、`.tmp`、`build`、`dist`、`archives`、缓存、引擎二进制、第三方生成代码、大型锁文件全文、用户数据与真实下载目录
- **方法**：只读静态审计 + 仓库现有测试/验收文档取证；AI-04 只读复跑 Android JVM 离线检查 `check_parser.py`、`check_a09.py`（通过）；AI-04 核对 Android 官方文档、AI-07 通过 GitHub API 调研 13 个高星开源项目（均 2026-12-24 访问）。**未修改业务源码/测试/现有文档/配置/安装目录/注册表，未触发任何工作流或发布，未启动应用/模拟器/真机，未使用真实账号/媒体/网盘，未运行耗时性能测试。**
- **既有未提交改动**（其他会话工作，原样保留）：`docs/NEXT.md`、`docs/README.md`、未跟踪 `docs/plans/ANDROID-OSS-RESEARCH.md`
- **分工**：AI-01（第 5/6 节）→ AI-02（第 7 节）→ AI-03（第 8/12 节）→ AI-04（第 9/10 节）→ AI-05（第 11 节）→ AI-06（第 13/14 节）→ AI-07（第 15 节）；主控负责基线、汇总去重、自检、交接（第 16–22 节）

## 一、工程规模（FACT）

| 范围 | 关键数据 |
| --- | --- |
| 仓库已跟踪文件 | 754 个（约 17.4 MB，含图片/夹具） |
| Windows 自有应用源码 | 210 文件：Python 165 个（59,836 行）+ QML 43 个（12,894 行）等；文本 82,169 行 / 代码 72,804 行 |
| Windows 测试 | 213 个 Python 文件，其中 **194 个 `test_*.py`**、静态 2,741 个 `test_` 定义；文本 91,260 行；测试:业务代码 ≈ 1.07:1 |
| Android A11 | 23 个 Java/Kotlin 源文件（16 Java + 7 Kotlin，6,064 行/5,616 代码行）+ 11 XML + 构建脚本；15 个测试/检查文件 |
| 脚本 | 42 个（26 py、7 ps1、4 cs、3 cmd、1 iss、1 json），13,275 行 |
| 文档 | 80 个 Markdown（`docs/` 58 个），8,413 行，约 1.07 MiB |
| 最大单文件 | `link_downloader/next_ui/controller.py` 7,704 行 / 378 函数定义（`RealStageController` 359 方法）；`worker.py` 1,732 行，`_run()` 单函数约 845 行 / 48 处 `if operation` 分支；Android `LinkViewModel.kt` 1,438 行 / 约 90 方法 |

## 二、发现统计（FACT / RISK / HYPOTHESIS 已区分）

以 `data/findings.json` 为准（机器可读合并 7 份执行者分片）：

| 优先级 | 数量 | 说明 |
| --- | ---: | --- |
| P0 | **0** | 未发现可证明的数据丢失、成品损坏、错误覆盖、凭据泄露、错误下载或主流程不可用证据 |
| P1 | **19** | 其中若干为同一根因的重复报告：Android 发布-索引崩溃窗口 3 条（ARCH-009/REL-001/AND-004）、Android 任务仅内存 3 条（REL-002/AND-004/XPLAT-004）、测试门禁覆盖漂移 2 条（TEST-001/OSS-003）；按根因合并为 15 项技术债（见 `16-TECHNICAL-DEBT.md`） |
| P2 | **66** | 工程可维护性、测试/CI 缺口、文档漂移、UI 规范、性能基线缺失等 |
| P3 | **23** | 低优先级清理、可选优化、长期建议 |
| 证据类别 | FACT 74 / RISK 32 / HYPOTHESIS 2 | 2 条 HYPOTHESIS：XPLAT-008（跨端候选路径 2/3/4 未实测）、PERF-002（Android 1.2s 刷新可能重叠/过度重组） |
| 平台 | shared 44 / windows 34 / android 30 | 置信度 HIGH 88 / MEDIUM 19 / LOW 1 |

## 三、最值得关注的发现（按影响排序）

1. **Android 成品发布先于任务索引写入，且忽略 `commit()` 返回值（P1，RISK）** — `TransferService.transfer` 先清除 MediaStore `IS_PENDING` 发布成品（`android/src/app/link/mobile/TransferService.java:419-448`），之后才写 SharedPreferences 完成状态且不检查返回值（同文件 `:453-462`）；无待发布记录/启动对账。进程在两步间死亡会造成“成品已存在但任务仍可恢复”，再次恢复会产生重复文件（`ARCH-009` / `REL-001` / `AND-004`）。**Android 正式开发前必须修。**
2. **Android 队列/请求仅驻留进程内存（P1，FACT）** — `TransferService.pending`/`queue` 为静态内存（`TransferService.java:25-27`），索引只保存脱敏/状态键（`:183-187`）；进程被回收后仅“加密保存的直链”可通过 `ResumeLink` 恢复，B 站/123/SAF/带选项任务全部无法自动恢复（`REL-002` / `XPLAT-004` / `AND-004`）。
3. **测试资产与自动门禁严重脱节（P1，RISK）** — 194 个测试模块中 CI 仅跑 15 个、Release 仅跑 16 个（`.github/workflows/ci.yml:48-91`、`release.yml:106-122`）；故障注入、队列回归、业务审计回归、公网守卫、R2 镜像单测等不在门禁内（`TEST-001` / `OSS-003`）；本地 `CONTRIBUTING.md` 仅列 4 个模块，无统一套件入口。
4. **Release 发布不依赖真实安装器验收（P1，RISK）** — `release.yml` 不做 `Luma-Setup.exe` 真实安装/卸载；完整验收在仅手动触发的 `acceptance-install.yml`，且脚本/工作流硬编码 `0.1.0`（`CICD-001` / `CICD-003`）；手动 dispatch 的 channel 默认 `stable`，存在预发布 tag 按稳定通道发布的风险（`CICD-005`）。
5. **Android 发布配置未就绪（P1）** — `targetSdk 35` 低于 Google Play 自 2026-08-31 起要求的 API 36（`AND-001`，官方文档核对）；Release 仍用开发签名且缺密钥时回退 debug/自动生成（`AND-002`）；无已提交 Gradle Wrapper、无版本目录、`lint abortOnError=false`、无 Android CI job（`OSS-002` / `CICD-006` / `CICD-007`）。
6. **Android A11 无真机/新系统证据（P1，BLOCKED）** — 现有行为证据只到 Android 11 x86_64 模拟器（A01–A10）和纯 JVM 检查；A11 无对应 `checks.json`、无验收哈希；Android 15 `dataSync` 前台服务 6h/24h 超时与锁屏长下载未验（`AND-012` / `AND-005`）。
7. **Windows 控制器与 Android ViewModel 双端职责过宽（P1，FACT）** — `RealStageController` 7,704 行/359 方法/76 Property/138 Slot/54 Signal、268 个私有属性，被 `accounts.py`/`site_window.py`/`pan_recovery_bridge.py`/`desktop_parity.py` 直接读写私有状态（`ARCH-001`）；`LinkViewModel.kt` 1,438 行/约 90 方法，混合解析/面板/批量/文档/网盘/任务列表并直连 SharedPreferences/DownloadManager/静态服务（`ARCH-007`）。
8. **“当前状态”文档多源冲突（P1，FACT）** — `docs/NEXT.md`/README/发布说明已是 v0.1.0，而 `docs/PROJECT-STATE.md`、`docs/MASTER-PLAN.md`、`ROADMAP.md`、`docs/LINK-HANDOFF.md` 仍以 0.0.0/preview 为“当前”；AI 需额外交叉核对，存在据旧状态错误规划的风险（`AI-001`）。
9. **站点适配器缺显式契约（P1，FACT）** — 48 个 operation 分支集中在 `worker._run`（`link_downloader/worker.py:830`），站点模块靠命名约定接入，无注册表与路由唯一性测试（`OSS-001`）；新增能力需跨 7+ 模块修改（`ARCH-012`）。
10. **设计令牌漂移与负责人已否定的多色效果仍在（P1/P2）** — `StageTokens.qml`、`next_ui/tokens.py`（旧蓝调未消费）、`design/next_ui/DESIGN_SYSTEM.md`、Android `LinkTheme.kt` 四套来源不一致（`UI-001`，P1）；`SpectrumEdge.qml` 五色发光、`CommandDock.qml` 四色 aurora、进度条三色渐变仍被核心控件加载（`UI-002`，P2）。
11. **双端共享几乎为零（P1，FACT）** — 唯一共享夹具是 `tests/fixtures/share-import.json`（10 行分享输入）；缺能力清单、视频/分集/输出/任务/错误码 Schema 与测试向量（`XPLAT-001` / `XPLAT-002`）；不建议先迁移技术栈，应先做规范+JSON Schema+测试向量（路径 1）。
12. **无 v0.1.0 当前性能基线（P2，FACT）** — 冷启动/首帧/内存/长稳/Android 重组/电量/共享链路耗时均无当前实测；现有 R19/A09/A10 数字为历史或模拟器数据（`PERF-001`）。

## 四、面向用户问题的直接回答

- **Windows 是否稳定、是否需要先重构？** v0.1.0 已发布，本轮未发现 P0。短期优先修发布门禁（真实安装验收、测试套件扩张、版本去硬编码），而不是重写 `RealStageController`/`worker._run`；控制器拆分应作为 0.1.x 的渐进工作，先补行为锁定测试。
- **Android 正式开发前最该做什么？** ① 修发布-索引一致性；② 设计可持久化任务计划/重启恢复；③ 标准 Gradle 基线（Wrapper、版本目录、Lint、JVM 测试、CI）；④ 明确签名、targetSdk 36（若上 Play）与升级链；⑤ 建立真机基线（ARM64、Android 10 下限、Android 15/16、国内厂商）；⑥ 先落共享契约/测试向量。
- **双端如何减少重复劳动？** 先共享规范、JSON Schema 和测试向量（A/B/C 类能力）；DPAPI/Keystore、MediaStore/SAF、QML/Compose、前台服务等保留原生（E 类）；共享 Python 解析器、Go pan-engine 上 Android、yt-dlp Android 封装、跨平台核心库均为**待测选项**，目前无数据支持立即投入。
- **AI 成本为何高、如何降？** 主因是测试门禁知识散落、状态文档冲突、无局部上下文/测试地图、入口扇出 38 个链接且混入长历史文档。建议：`docs/NEXT.md` 单一当前状态源 + 过期横幅；机器生成 `TEST-MAP`/能力清单；增加 `link_downloader/AGENTS.md`、`tests/AGENTS.md`、`android/AGENTS.md`；把确定性门禁收敛为单一任务套件入口（`dev.ps1` 为候选设计，本轮未实现）；Skill 候选与机器人主目录现有 6 个 Luma Skills 有重叠，应先合并而非两套并行。
- **工具链该不该上？** 不因知名度引入。优先补“单一测试套件入口 + 核心测试进 CI + Android Wrapper/Lint/JVM 测试 + Release 安装验收”；`coverage.py` 可后置（当前无基线，先加覆盖率统计会有大量历史告警）；Renovate/多个 lint/格式化工具暂不叠加；Dependabot 现有 `uv` 更新与 `release_meta` 固定摘要存在流程冲突，需配套处理（`CICD-002`）。
- **开源实践可借鉴什么？** 站点适配器契约、薄适配层+显式分派、发布自动化前置验证、Gradle 版本目录/CI、贡献与发布文档。详见 `15-OPEN-SOURCE-PRACTICES.md`（13 个来源，访问日期 2026-12-24）。

## 五、交付物索引

| 文件 | 内容 |
| --- | --- |
| `01-PROJECT-MAP.md` / `data/project-inventory.json` / `data/code-metrics.csv` | 项目地图、规模、目录/模块/入口/依赖 |
| `02-ARCHITECTURE-AUDIT.md` / `data/module-dependencies.json` / `data/refactor-candidates.csv` | Windows/Android 架构、依赖、拆分候选 |
| `03-CODE-QUALITY.md` | 重复、复杂度、异常、常量、死代码候选 |
| `04-DOWNLOAD-RELIABILITY.md` / `data/reliability-matrix.csv` | 双端下载链路、35 故障场景矩阵 |
| `05-TEST-AUDIT.md` / `data/test-map.json` / `data/test-gaps.csv` | 测试盘点、模块-测试映射、缺口 |
| `06-QUALITY-GATES-PROPOSAL.md` | `dev.ps1` 统一门禁候选设计（未实现） |
| `07-CROSS-PLATFORM-ANALYSIS.md` / `data/shared-capabilities.csv` | 28 项能力分类、6 条候选路径比较 |
| `08-ANDROID-READINESS.md` / `data/android-readiness.csv` | Android A11 准备度与官方要求核对 |
| `09-AI-WORKFLOW-AUDIT.md` / `10-CONTEXT-ENGINEERING.md` / `11-SKILLS-PROPOSAL.md` / `data/document-inventory.csv` | AI 工作流、上下文分层、8 个 Skill 候选 |
| `12-TOOLCHAIN-CICD.md` / `data/tool-evaluation.csv` | CI/CD 与 18 项工具评估 |
| `13-DESIGN-SYSTEM-AUDIT.md` | 设计令牌、组件、无障碍与 UI 缺口 |
| `14-PERFORMANCE-BASELINE.md` / `data/performance-matrix.csv` | 28 项指标现状与基线方法 |
| `15-OPEN-SOURCE-PRACTICES.md` | 13 个开源项目/官方来源记录与建议 |
| `16-TECHNICAL-DEBT.md` / `17-IMPROVEMENT-ROADMAP.md` / `18-TASK-CARDS.md` | 去重技术债、A–E 路线、任务卡 |
| `19-SENIOR-REVIEW-HANDOFF.md` | 给高级架构师的最短复核交接 |
| `data/findings.json` | 合并后的 108 条机器可读发现（含 audit 元数据） |

## 六、未验证与阻塞（同样重要）

- 未运行任何耗时/联网/真实账号/真机/模拟器/整包回归测试；未复核 GitHub Actions 远端运行日志（AI-03 仅静态读配置文件）；未做覆盖率统计；未做真实跨版本在线升级验证。
- 无真机、无 Android 15/16 环境、无国内厂商 ROM、无真实锁屏/后台超时/电量数据；A11 APK 无对应 `checks.json`。
- `pan-engine` 无源码，内部续传/幂等/错误映射只按二进制/接口推断，未取证。
- 外部来源：AI-04 已核对 Android 官方文档（链接与日期在 `08-ANDROID-READINESS.md` 第 1 节）；AI-07 仅核对公开仓库目录/配置/发布元数据，未克隆或运行第三方项目，竞品性能/Issue 响应效率未取证。
- 自检：本报告目录经 `workspace_audit.ps1`、`scan_leaks.py`、JSON/CSV 解析、finding ID 交叉引用与 P1 关键行号复核；业务源码与既有未提交改动未修改（`git status` 可核对）。
