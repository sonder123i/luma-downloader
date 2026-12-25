# 16 技术债清单与去重汇总

- 基线：`main@7349831`（2026-12-24）；原始发现 **108 条**（P0=0、P1=19、P2=66、P3=23）保留在 `data/findings.json`。
- 去重原则：同一根因/同一修复面合并为一个技术债条目（TD），列出主问题与全部关联 finding ID；不删除任何原始发现，不把同一事实拆成多个任务。
- 排序维度：用户影响、数据可靠性、发布风险、开发效率收益、双端维护收益、修改成本、回归风险、前置依赖、证据可信度。
- 分类：**A** Android 正式开发前值得优先完成；**B** 可随 Android 开发同步完成；**C** Windows 下个维护版应完成；**D** 有明确收益但可延后；**E** 当前不建议投入。

## 1. 去重后的技术债总表

| TD | 分类 | 主题 | 主 finding | 关联 finding（含重复） | 最高级别 | 成本 | 回归风险 | 需高级复核 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| TD-01 | A | Android 成品发布-索引一致性与任务持久化/恢复 | REL-001 | ARCH-009、AND-004、REL-002、XPLAT-004、ARCH-010、REL-005 | P1 | L | HIGH | 是 |
| TD-02 | A | Android 标准 Gradle / JVM 测试 / CI / Lint / 许可基线 | OSS-002 | CICD-006、CICD-007、AND-003、AND-008、TEST-007、TEST-006、AND-010、CICD-004、OSS-006 | P1 | M | LOW-MEDIUM | 否（架构/发布口径由 TD-03 定） |
| TD-03 | A | Android 发布配置：签名、targetSdk、升级链 | AND-001 | AND-002、AND-011 | P1 | M | MEDIUM | 是（分发渠道决策） |
| TD-04 | A/C | Android 真机与系统版本验证基线（Android 15/16 FGS、无障碍等） | AND-012 | AND-005、AND-006、AND-007、AND-009 | P1 | L（含设备时间） | MEDIUM | 是 |
| TD-05 | A | 测试门禁覆盖与单一命名套件入口 | TEST-001 | OSS-003、AI-003、TEST-002、TEST-003、TEST-004、TEST-005、TEST-008、TEST-009、TEST-010、CICD-010 | P1 | M | MEDIUM | 否 |
| TD-06 | C | 发布前真实安装验收、版本去硬编码、发布通道保护与回滚 | CICD-001 | CICD-003、CICD-005、CICD-002、CICD-009、TEST-011 | P1 | M | MEDIUM | 否（发布策略确认） |
| TD-07 | A | 双端共享契约/JSON Schema/测试向量最小层 | XPLAT-001 | XPLAT-002、XPLAT-003、XPLAT-005、XPLAT-006、XPLAT-007、XPLAT-008、XPLAT-009、XPLAT-010、OSS-008 | P1 | L（可增量） | LOW-MEDIUM | 是（边界与契约） |
| TD-08 | A | 单一“当前状态”来源与 AI 分层上下文 | AI-001 | AI-002、AI-004、AI-005、AI-006、AI-007、AI-008、AI-009、AI-010 | P1 | M | LOW | 否 |
| TD-09 | D/B | Windows 控制器职责、双轨编排与重复规则渐进收敛 | ARCH-001 | ARCH-002、ARCH-004、ARCH-005、ARCH-006、QUAL-001、QUAL-002、QUAL-003、QUAL-004、QUAL-005、QUAL-006、QUAL-007、QUAL-008 | P1 | L | HIGH | 是 |
| TD-10 | C | Windows 执行层适配器注册表与协议契约 | OSS-001 | ARCH-012、ARCH-003、OSS-004、OSS-005 | P1 | M-L | MEDIUM | 是（接口边界） |
| TD-11 | B | 成品完整性校验与历史写入兜底 | REL-003 | REL-004、REL-006 | P2 | M | MEDIUM | 是（误杀/兼容） |
| TD-12 | B | Android LinkViewModel 可测性与状态边界 | ARCH-007 | ARCH-008、ARCH-011 | P1 | L | MEDIUM | 是 |
| TD-13 | C | 设计令牌单一来源、单色收敛、组件与无障碍缺口 | UI-001 | UI-002、UI-003、UI-004、UI-005、UI-006、UI-007、UI-008、UI-009、UI-010、UI-011 | P1 | M | MEDIUM | 否（视觉方向已由负责人明确） |
| TD-14 | C/D | v0.1.0 性能基线、体积预算与刷新风险验证 | PERF-001 | PERF-002（HYPOTHESIS）、PERF-003 | P2 | M | LOW | 否 |
| TD-15 | D | CI/供应链/许可证与低优先级卫生 | CICD-008 | CICD-011、CICD-012、CICD-013、CICD-014、OSS-007、OSS-009、OSS-010、OSS-011 | P2 | M（累计） | LOW | 否 |

> 覆盖核对：以上关联 ID 的并集等于 `data/findings.json` 全部 108 条；无未归属发现。

## 2. 各技术债证据与判断

### TD-01（A，P1）Android 成品发布-索引一致性与任务持久化/恢复
- **事实/风险**：`TransferService.java:419-448` 先用 `IS_PENDING=0` 发布 MediaStore 成品，`:453-462` 才写完成状态且忽略 `commit()` 返回值；`:25-27` 的 `pending`/`queue` 仅为静态内存，`:183-187` 仅持久化状态键，非加密任务重开后无法自动恢复。恢复入口还会把无 `.file` 但带 `.sealed` 的任务当作可恢复（`LinkViewModel.kt:1024-1060`），在崩溃窗口下可能重复下载。
- **保护**：`IS_PENDING` 失败时清理 pending 记录；完成时清理 `.sealed`；仅加密直链可跨进程恢复；已有 JVM 检查（`check_a09.py`）。
- **缺口**：无待发布记录/启动对账，未检查 `commit()`，未持久化任务计划（分集/画质/来源身份/目标目录）。
- **成本/风险**：L；改动集中在 `TransferService.java`、`LinkViewModel.kt`、`TaskIndex.java`、`ResumeLink.java`；回归风险 HIGH（发布、恢复、升级路径）。
- **前置**：无代码前置；需先确定“任务计划 Schema”与“可重建 vs 需重授权”边界（与 TD-07 对齐）。**需独立复核**（至少高级模型+真机后续）。

### TD-02（A，P1）Android 标准 Gradle / JVM 测试 / CI / Lint / 许可基线
- **事实**：`android/build.gradle.kts:3-6,68-70,79-93` 插件/依赖全部硬编码版本、无 `gradlew`/`gradle/wrapper`、`lint { abortOnError = false }`；`android/build.py` 依赖环境 Gradle/本机缓存；无 Android CI job；A11 无 `checks.json`（`TEST-006`）；无 Android 第三方许可清单（`OSS-006`）。
- **成本/风险**：M；回归风险 LOW-MEDIUM（仅工程配置，需保证 APK 产物可重现构建）。
- **注意**：不要一揽子引入 detekt、ktlint、Renovate、Compose UI Test 等全部工具；优先 Wrapper + 版本目录 + `lint` 基线 + 把现有 `check_parser.py`/`check_a09.py` 纳入单一 Gradle/CI 入口。

### TD-03（A，P1）Android 发布配置：签名、targetSdk、升级链
- **事实**：`android/build.gradle.kts:12-20` `targetSdk 35`（低于官方文档 2026-08-31 起 Play 要求的 API 36，需按实际分发渠道决策）；`:32-59` Release 复用 `signingConfigs.dev`，密钥缺失回退 debug 配置；`android/build.py:70-78,95-103` 缺密钥自动 `keytool` 生成开发证书、`apksigner verify` 不校验证书指纹。
- **取证限制**：未构建/签名/安装 APK，未上架验证；官方文档访问记录见 `08-ANDROID-READINESS.md` 第 1 节（2026-12-24）。
- **成本/风险**：M；回归风险 MEDIUM（签名链一旦切换需处理旧开发包升级迁移）。**需负责人/高级架构师决定分发渠道（Google Play / 国内商店 / 侧载）。**

### TD-04（A/C，P1）Android 真机与系统版本验证基线
- **事实/阻塞**：现有行为证据为 Android 11 x86_64 模拟器（A01–A10）和纯 JVM 检查；A11 无独立验收与哈希（`AND-012`）；Android 15 `dataSync` FGS 6h/24h 限制与 `onTimeout` 未真机验证（`AND-005`）；SavedStateHandle 原始输入与 123 会话保留行为不一致（`AND-006`）；无障碍/大字体/840dp 双栏未验（`AND-007`/`AND-009`）。
- **成本/风险**：L（主要成本是设备与环境）；回归风险 MEDIUM；**当前 BLOCKED（无真机/Android 15/16/国内 ROM）**，不把离线证据当真机结论。

### TD-05（A，P1）测试门禁覆盖与单一命名套件入口
- **事实**：`tests/` 194 个 `test_*.py`，CI 15 个、Release 16 个（`TEST-001`/`OSS-003`）；`CONTRIBUTING.md` 只列 4 个；`scripts/check.py` 把 DPAPI `BLOCKED` 仍返回 0（`TEST-003`）；多个测试写固定 `.tmp` 路径（`TEST-004`）；无覆盖率统计（`TEST-005`）；7 个业务/界面模块无测试引用（`TEST-002`）；共享夹具仅 `share-import.json`（`TEST-010`）；截图无基线（`TEST-008`）；遗留 `WindowsSetupTest.cs`（`TEST-009`）；CI 内联 audit 与脚本分叉（`CICD-010`）。
- **建议**：先设计并实现单一套件入口（`scripts/gate.py` 或 `dev.ps1` 二选一），以“套件名→模块/脚本列表”数据表驱动，CI/Release/CONTRIBUTING 共用；优先将故障注入、队列回归、业务审计回归、公网守卫、R2 镜像单测加入 PR/push 核心集（控制在 15 分钟内）；`BLOCKED/SKIPPED` 与 `PASSED` 分离。成本 M，风险 MEDIUM（门禁变严可能暴露既有失败，需按模块分批启用）。

### TD-06（C，P1）发布前真实安装验收与发布安全
- **事实**：`release.yml` 仅 16 个单测 + 打包 + `verify_portable`，真实安装/卸载在仅手动的 `acceptance-install.yml`（`CICD-001`）；`acceptance_install_check.py`/工作流硬编码 `0.1.0`（`CICD-003`）；手动 dispatch `channel` 默认 `stable`（`CICD-005`）；`release_meta` 固定 `uv.lock` 摘要与 Dependabot 更新脱节（`CICD-002`）；发布后无回滚流程（`CICD-009`）；无跨版本升级/回退自动化（`TEST-011`）。
- **建议**：在 `gh release create` 前强制对同一候选做真实安装/卸载检查（复用 `acceptance_install_check.py` 核心子集，隔离目录/数据），失败关闭；版本/渠道从 tag 推导，去除脚本硬编码；不明确 channel 时拒绝非稳定 tag 的稳定发布。
- **成本/风险**：M；风险 MEDIUM（发布链路改动需一次候选 tag 演练，不直接改线上产物）。

### TD-07（A，P1）双端共享契约/JSON Schema/测试向量最小层
- **事实**：两端能力面高度不对称、唯一共享夹具 10 行（`XPLAT-001`/`XPLAT-002`）；命名/冲突/去重、错误码/重试、状态文案、脱敏日志、私网/重定向安全规则、网盘协议均各自实现或缺失（`XPLAT-003`/`005`/`006`/`007`/`009`/`010`、`OSS-008`）；候选路径 3/4（Go 引擎上 Android、yt-dlp Android 封装）无实测（`XPLAT-008`，HYPOTHESIS）。
- **建议**：先落语言无关契约：能力清单、视频/分集/格式约束、输出计划/模式枚举、任务阶段与动作、错误码枚举、文件名/去重规则；两端用同一组 JSON 测试向量；不共享业务实现、不迁移栈。成本 L（按能力拆分可增量 S/M），风险 LOW-MEDIUM。

### TD-08（A，P1）单一当前状态源与 AI 上下文
- **事实**：`NEXT.md`/README 为 v0.1.0 已发布，但 `PROJECT-STATE.md`、`MASTER-PLAN.md`、`ROADMAP.md`、`LINK-HANDOFF.md` 仍以 0.0.0/preview 为当前（`AI-001`）；规则要求多处手工同步、无自动一致性校验（`AI-004`/`AI-010`）；根 `AGENTS.md` 扇出 38 个链接（`AI-002`）；194 测试模块无 TEST-MAP（`AI-003`）；多会话共享主工作区且入口文件归属不清（`AI-005`）；交接证据依赖被忽略的 `.tmp/`/`build/`（`AI-006`）；`NEXT.md` 长行绕过 15 行约束（`AI-007`）；缺 `link_downloader/`/`tests/`/`android/` 局部上下文（`AI-008`）；现有机器人 Skills 与候选 8 个重叠（`AI-009`）。
- **建议**：明确 `docs/NEXT.md` 为唯一当前状态源（发布事实以 `pyproject.toml`+tag+release-notes 为准）；给历史/过期文档加“时效截至日期/历史快照”横幅或迁入 `docs/history/`；机器生成 TEST-MAP/文档清单；按 `10-CONTEXT-ENGINEERING.md` 只保留少量局部 `AGENTS.md`；合并现有 Skills 与候选集合，不两套并行。成本 M，风险 LOW。

### TD-09（D/B，P1）Windows 控制器职责与重复规则渐进收敛
- **事实**：`RealStageController` 7,704 行/359 方法/76 Property/138 Slot/54 Signal/268 私有属性，被 4 个外部模块直接读写私有状态（`ARCH-001`）；下载任务状态在 `VideoQueue.tasks`、`_video_tasks_live`、`_pan_tasks_raw`、`DownloadQueueModel`、经典 `DownloadQueue.rows` 多份镜像（`ARCH-002`）；经典 UI 与新工作台双轨编排（`ARCH-004`）；核心类直接依赖 PySide6（`ARCH-005`）；键盘/模态双层状态（`ARCH-006`）；图集适配器重复代码（`QUAL-001`）、隐私 URL 规则 3 处重复（`QUAL-002`）、宽泛异常/静默降级（`QUAL-004`）、枚举/默认值重复（`QUAL-008`）等。
- **建议**：**不整体重写**。先补 characterization tests 锁定 QML 契约与 enqueue/confirmation 行为，再按报告列出的纯逻辑边界（输出确认规划、入队参数校验、状态/文案映射）小步抽出，QML 属性/槽保留薄适配；重复规则统一为单函数。成本 L，风险 HIGH，需高级复核。

### TD-10（C，P1）Windows 执行层适配器注册表与协议契约
- **事实**：`worker._run` 单函数 845 行、48 处 `if operation` 分派（`OSS-001`/`QUAL-003`）；新增站点/操作需改 7+ 模块（`ARCH-012`）；pan-engine JSON-lines 35 个方法名散落 12+ 模块、无 schema/单请求超时/消息校验（`ARCH-003`）；错误诊断规则分散（`OSS-004`）；上游内核/引擎更新手工（`OSS-005`）。
- **建议**：先建立**静态显式映射表**（operation/站点→处理函数），原样迁移分支、保持请求/响应 JSON 不变，补路由唯一性测试；不引入动态插件加载；op 协议补 schema 与单请求超时。成本 M-L，风险 MEDIUM。

### TD-11（B，P2）成品完整性校验与历史写入兜底
- **事实**：Windows 视频通道仅容器元数据校验，完整解复用校验 `verify_demux` 未接入（`REL-003`，`worker.py:792`）；Android 单文件直链发布前无容器/时长/末帧校验，未知长度截断响应可能被保存（`REL-004`，`RangeFile.java:201`）；Windows 历史库写入失败仅提示不重试（`REL-006`）。均为 RISK/需按真实样本验证误杀率，非已发生缺陷。

### TD-12（B，P1）Android LinkViewModel 可测性与状态边界
- **事实**：`LinkViewModel.kt` 1,438 行/约 90 方法，耦合 SharedPreferences/DownloadManager/静态服务，Kotlin 无 JVM 测试（`ARCH-007`/`ARCH-011`）；1.2s 定时全量快照刷新与静态状态（`ARCH-008`，性能风险见 PERF-002）。建议先建 JVM test source set 与可注入边界，再抽纯逻辑（批量规划、分集/画质状态迁移、快照映射、去重决策、错误映射）；ViewModel 保留调度与 Android 适配。成本 L，风险 MEDIUM，需高级复核。

### TD-13（C，P1）设计令牌单一来源、单色收敛、组件与无障碍
- **事实**：`StageTokens.qml`、`tokens.py` 的 `THEME_TOKENS`（旧蓝调未消费）、`design/next_ui/DESIGN_SYSTEM.md`、Android `LinkTheme.kt` 四套令牌漂移（`UI-001`）；`SpectrumEdge.qml` 五色、`CommandDock.qml` 四色 aurora、进度条三色渐变等违背负责人单一色调偏好（`UI-002`，P2）；QML 141 处十六进制颜色/102 处字号字面量、Android 213 处字面 dp/sp（`UI-003`）；组件重复/业务规则入 QML（`UI-004`/`005`）；无截图基线/Android UI 测试（`UI-006`）；队列岛键盘可达性（`UI-007`）；字号与大字体（`UI-008`）；Android 840dp 与主题策略（`UI-009`/`010`）；状态规格不一致（`UI-011`）。**不得改动 Luma 品牌图标/徽章，不重做 UI。** 成本 M，风险 MEDIUM。

### TD-14（C/D，P2）性能基线、体积预算与刷新风险验证
- **事实**：v0.1.0 无当前性能基线（`PERF-001`）；Android 1.2s 刷新可能重叠/过度重组（`PERF-002`，HYPOTHESIS，需实测）；无包体预算/门禁（`PERF-003`）。建议先写最小基准脚本输出 JSON 基线（Windows：冷启动/首帧/空闲内存/1,000 行队列；Android：JVM/设备冷启动、内存、APK 体积；共享：链接识别/解析/取消响应），历史数字不作为当前基线。

### TD-15（D，P2/P3）CI/供应链/许可证与低优先级卫生
- `scan_leaks.py` 不扫 `tests/` 与 git 历史（`CICD-008`）；CI 无缓存/浮动 Python 3.12 小版本/actions 可变 tag 引用与 `contents: write`（`CICD-011`/`012`/`OSS-011`）；许可证清单人工维护且 Android 无清单（`CICD-013`）；安装器可复现性未验证（`CICD-014`）；贡献文档缺 AI 辅助贡献政策与 Android 说明（`OSS-007`）；Issue 模板缺站点失效维度（`OSS-009`）；CHANGELOG/Android 版本文档一致性（`OSS-010`）。
- 处理原则：随 TD-02/TD-05/TD-06 顺带修，不单独立项抢占 Android 前置资源。

## 3. 当前不建议投入（E 类）

1. **全面重写 `RealStageController`、`worker._run` 或引入跨平台新栈（Flutter/KMP/Rust）**：无实测收益数据，回归风险高；先做 TD-07/TD-05/TD-10 的契约与小步抽离。
2. **在 Android 正式开发前清偿全部 Windows 历史技术债**：Android 仅依赖 TD-01/02/03/04/07/08；控制器重构（TD-09）应并行后置。
3. **一次性叠加大量工程工具**（Ruff + Pyright/mypy + pytest + coverage + import-linter + detekt + ktlint + Renovate + pre-commit）：当前无基线会产生大量历史告警、增加维护面；按 `12-TOOLCHAIN-CICD.md` 的 7 问评估逐项引入。
4. **建立动态插件框架/完整设计系统重做**：站点适配先用静态注册表；UI 先收敛令牌与单色，不动品牌图标与版式。
5. **把“页面/文件长”当作立即重构理由，或把所有 P3（BOM、未使用导入、脚本注释）列为首发门槛**：仅在触碰相关文件时顺带清理。
