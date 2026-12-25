# 19 高级架构师复核交接

> 审计入口（约 4,000 字内）。完整证据见 `00-EXECUTIVE-SUMMARY.md`、各专题报告与 `data/findings.json`（108 条：P0=0、P1=19、P2=66、P3=23）。

## 1. 基线与覆盖
`E:\link` `main@7349831460df991b769a8d0bcbab0643299b51ed`（2026-12-24；`v0.1.0` tag → `22bd813`）。覆盖 `link_downloader/`（210 文件，82,169 行）、`tests/`（194 个 `test_*.py`、2,741 个测试定义）、`android/` A11（23 个 Java/Kotlin，6,064 行）、`scripts/`、5 个工作流、80 个 Markdown。只读审查；仅 AI-04 复跑 Android JVM 检查（`check_parser.py`、`check_a09.py` 通过）并核对 Android 官方文档；AI-07 经 GitHub API 核对 13 个开源项目；未运行全量测试/模拟器/真机/真实账号/耗时基准，未改业务源码及既有未提交改动。

## 2. 架构现状
- Windows：`next_ui/app.py` → `RealStageController`（`next_ui/controller.py` 7,704 行/359 方法/268 私有属性）→ `VideoQueue`/`worker.py`/`pan_engine.py`；经典五页 UI 与新工作台双轨；任务状态在 `VideoQueue.tasks`、`_video_tasks_live`、`_pan_tasks_raw`、`DownloadQueueModel`、经典 `DownloadQueue.rows` 多份镜像。
- Android A11：`LinkViewModel.kt` 1,438 行/约 90 方法 + 纯 Java 内核；`pending`/`queue` 仅内存，仅加密直链可跨进程恢复；无 Wrapper/CI/JVM 单测。
- 共享：仅 `tests/fixtures/share-import.json`（10 行）；无共享契约/实现。
- 发布：tag/HEAD/清单 `sourceSha` 绑定严格；真实安装验收仅手动、门禁只跑 15/16 个测试模块、多处硬编码 `0.1.0`。

## 3. 最值得关注的 10 个问题
1. `REL-001`/`ARCH-009`/`AND-004`（P1）：Android 先清除 MediaStore `IS_PENDING` 发布成品，再写索引且忽略 `commit()`，无待发布记录/对账（`TransferService.java:419-462`）→ 重复文件风险。
2. `REL-002`/`XPLAT-004`/`AND-004`（P1）：Android 任务仅驻内存，进程回收后除加密直链外全部不可恢复（`TransferService.java:25-27,183-187`）。
3. `TEST-001`/`OSS-003`（P1）：CI 仅跑 15/194、Release 仅 16/194 模块；故障注入/队列/业务审计/公网守卫/R2 单测不在门禁。
4. `CICD-001`/`CICD-003`/`CICD-005`（P1/P2）：Release 不强制真实 `Luma-Setup.exe` 安装验收；脚本/工作流硬编码 `0.1.0`；手动 dispatch 默认 `stable`。
5. `AND-001`/`AND-002`/`AND-011`（P1）：`targetSdk 35` 低于 Play 自 2026-08-31 起 API 36 要求；Release 用开发签名并可回退 debug/自动生成；升级链未建立。
6. `AND-012`/`AND-005`（P1，BLOCKED）：A11 无真机/Android 15/16 证据；`dataSync` FGS 6h/24h 超时未实测。
7. `ARCH-001`/`ARCH-007`（P1）：双端控制器/ViewModel 职责过宽，外部模块直读私有状态/静态服务。
8. `AI-001`（P1）：`PROJECT-STATE`/`MASTER-PLAN`/`ROADMAP`/`LINK-HANDOFF` 仍以 0.0.0 为当前，与 v0.1.0 冲突。
9. `OSS-001`/`ARCH-012`/`QUAL-003`（P1/P2）：`worker._run` 845 行、48 处 `if operation`，无注册表，新增能力跨 7+ 模块。
10. `UI-001`/`UI-002`（P1/P2）：四套设计令牌漂移；已否定的多色渐变/彩虹光效仍在核心控件。另 `XPLAT-001`（P1）共享契约缺失、`PERF-001`（P2）无 v0.1.0 基线。

## 4. P0 / P1 索引
- **P0：无**。
- **P1（19）**：`ARCH-001`、`ARCH-007`、`ARCH-009`、`REL-001`、`REL-002`、`TEST-001`、`CICD-001`、`XPLAT-001`、`XPLAT-004`、`AND-001`、`AND-002`、`AND-004`、`AND-005`、`AND-012`、`AI-001`、`UI-001`、`OSS-001`、`OSS-002`、`OSS-003`。按根因合并为 15 项技术债（`16-TECHNICAL-DEBT.md`）。

## 5. 立即处理的工程基础设施
单一测试套件入口驱动 CI/Release/CONTRIBUTING（TD-05）；Release 前强制真实安装验收/去硬编码/修 channel 默认值（TD-06）；`NEXT.md` 唯一当前状态+过期文档横幅、机器生成 TEST-MAP/文档清单（TD-08）；Android Gradle Wrapper、版本目录、Lint 基线、JVM 测试与 CI（TD-02）。

## 6. Android 开发前最应解决
`TD-01`（发布-索引一致性 + 任务恢复）→ `TD-02`（Gradle/CI）→ `TD-03`（签名、targetSdk、升级）→ `TD-07`（共享契约/向量）→ `TD-08`（状态/测试地图）→ `TD-04`（真机基线，设备并行）。不要先重写 Windows 控制器或引入跨平台栈。

## 7. 双端最值得共享
先 A/B/C 类：`share-import` 扩展向量、能力清单、视频/分集/格式、输出模式、任务阶段/动作与错误码 Schema、URL 归一化/来源、命名/冲突/去重/隐私/脱敏/重试规则。E 类保持原生：DPAPI vs Keystore、独占发布 vs MediaStore/SAF、进程调度 vs FGS/UIDT/WorkManager、QML vs Compose。共享实现与 Go 引擎/yt-dlp 上 Android 仅 HYPOTHESIS，暂不投入。

## 8. 低成本 AI vs 高级模型
**可交廉价模型**：过期文档横幅/链接核对、TEST-MAP 与清单生成脚本、状态一致性脚本、`worker._run` 分支按注册表机械迁移、JSON 向量/脱敏样本、Android 许可/checks 模板、性能脚本骨架、小文档修。**必须高级模型**：Android 发布对账/持久化状态机、签名与 targetSdk 决策、共享契约字段、控制器/ViewModel 边界、发布工作流安全改动。

## 9. 需高级模型复核的决策
1. **Android 分发/签名/targetSdk**：现状 `targetSdk 35`、Release 用开发签名。A=上 Google Play（API 36+正式签名+Android 15/16 回归，M，行为风险）；B=国内/侧载（记录 Play 脱节，仍需正式签名/指纹校验）。推荐先做签名隔离与指纹校验，渠道/targetSdk 由负责人拍板；假设：是否上 Play 未知。
2. **Android 恢复深度**：A=全来源持久化“用户确认计划”，敏感参数保持内存/加密边界；B=先修发布-索引对账并扩展少数来源。推荐 A 设计、B 增量（TASK-001→002）；假设：接受不可恢复任务给出重授权提示。
3. **共享路径**：A=仅规范/Schema/测试向量；B=共享 Python 解析器/Go 引擎/yt-dlp 封装（包体/内存/许可证未测）。推荐先 A，B 单独立 SPIKE；假设：Android 首版不需 Windows 全量站点。
4. **Windows 重构**：A=重写 controller/worker；B=测试锁定+静态注册表+纯逻辑小步抽离。推荐 B；假设：v0.1.0 行为为兼容基线。
5. **门禁扩张**：A=194 模块一次全进 CI；B=分层套件+先核心可靠集。推荐 B（耗时由 TASK-005 实测）。
6. **状态文档**：A=多源手改；B=`NEXT.md`+机器生成清单，旧文档标历史。推荐 B；假设：保留历史链接。

## 10. 最可能误报/需降级
- `XPLAT-008`、`PERF-002` 为 HYPOTHESIS，非已发生。
- `AND-001` 仅对 Google Play 分发构成阻断；不上 Play 则降为政策记录，不可只改数字。
- `UI-002` 属审美/方向（有明确偏好几处渐变），非功能缺陷；`UI-001/003` 静态计数可能含模板/测试/注释。
- `QUAL-005` 为函数内延迟导入；`QUAL-006/007/009` 为 P3 卫生项。
- “文件/函数长”本身不是 P0/P1；`ARCH-001`/`QUAL-003`/`ARCH-007` 真问题是职责集中、缺契约/测试缝，不应据此要求重写。
- Android Java/Kotlin 方法长度为启发式近似；机器人主目录 Skills 仅作重叠参考，非仓库缺陷。

## 11. 未解决争议
Android 是否复用部分 Windows 解析（无包体/冷启动/内存/ABI 实测）；Android 15+ 长下载用 FGS 还是 UIDT/WorkManager；`release_meta` 固定摘要与 Dependabot 更新如何协调；令牌单一机器可读源生成 QML/Compose/Python 的收益；是否必须上 Google Play。

## 12. 未验证与阻塞
无真机/Android 15/16/国内 ROM；无真实账号/网盘/锁屏/长视频/真实升级；无 A11 `checks.json`；无真实性能/电量/后台超时数据。未跑全量回归、未读 CI 远端日志、无覆盖率；未重构建 APK/安装包/重验签名；`pan-engine` 无源码；第三方仅目录/配置/API 核对，未克隆运行或性能对测。

## 13. 优先阅读
`16-TECHNICAL-DEBT.md`、`17-IMPROVEMENT-ROADMAP.md`、`18-TASK-CARDS.md`；`TransferService.java:25-27,153-202,419-464`、`TaskIndex.java`、`LinkViewModel.kt:1005-1148,1287-1300`；`ci.yml:48-91`、`release.yml:106-142,266-298`、`acceptance-install.yml:3-4`；`android/build.gradle.kts:3-20,32-70,79-93`、`android/build.py:12,36,70-103`；`controller.py:467-825,4219-4506`、`worker.py:830-1230`、`StageTokens.qml`、`SpectrumEdge.qml:37`；`PROJECT-STATE.md:3,77,105`、`ROADMAP.md:110`、`NEXT.md`。

## 14. 下一阶段直接执行
先 TASK-005（测试入口/CI 核心集）+ TASK-008（状态单一来源）；TASK-006 用测试 tag 演练（需授权）；Android：TASK-001→002→003，TASK-004 待分发渠道决策，TASK-012 设备排期并行；Windows：TASK-009/010/011，控制器大改后置；共享：TASK-007 在 001/002 状态字段确定后先落 5 类契约。执行前重核 `findings.json` 行号，禁止顺改业务范围外文件，完成后按卡片验收并留证据。
