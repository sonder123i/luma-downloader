# 分层上下文工程方案（10 · Context Engineering）

- 执行者：AI-05（原任务第 11 节）
- 审计基线：`E:\link` @ `main` / `7349831`，2026-12-24；已知未提交：`docs/NEXT.md`、`docs/README.md`、未跟踪 `docs/plans/ANDROID-OSS-RESEARCH.md`
- 性质：**设计方案，未创建/修改任何 `AGENTS.md`、`docs/PROJECT-MAP.md`、`docs/TEST-MAP.md`、`docs/QUALITY-GATES.md`、ADR 或脚本**。现状证据见 `09-AI-WORKFLOW-AUDIT.md` 与 `data/document-inventory.csv`。

## 1. 目标与设计原则

目标：让任意新 AI 会话在低 token 成本下先拿到“正确的当前状态 + 写范围 + 验收命令”，只在需要时下钻；机器可算的事实不再手写；历史可查但不干扰当前判断。

原则（逐条对应原任务要求）：

1. **复用现有文档**：`DEVELOPMENT-RULES.md`、`CONTRIBUTING.md`、`README.md`、`docs/architecture/ARCHITECTURE.md`、`docs/KNOWN-ISSUES.md` 继续作为事实来源，不另起一套规则正文。
2. **减少重复维护**：状态只在 `docs/NEXT.md` 写一份；命令只在 `docs/QUALITY-GATES.md` 写一份，其余文件链接它；机器统计由脚本生成。
3. **根目录简洁**：根保持 8 个允许的 Markdown 文件清单（`scripts/workspace_audit.ps1:26`），不新增根文档，只改 `AGENTS.md`。
4. **高频上下文简短**：默认必读 ≤4 个文件、目标 ≤12 KiB；每个局部 `AGENTS.md` ≤80 行。
5. **历史按需查**：`docs/history/` 只存归档，不在默认阅读路径；被索引的历史文档必须带“历史（日期）”横幅。
6. **当前状态明确归属**：`docs/NEXT.md` 是唯一“当前交接”；其余当前事实以代码/`pyproject.toml`/tag/`release-notes/` 为准；冲突时**代码与 release 事实 > NEXT.md > QUALITY-GATES > PROJECT-MAP > ADR > plans > history**，并在根 `AGENTS.md` 写明。
7. **机器事实交脚本**：清单、行数、链接、测试映射、模块规模、版本状态一致性全部可由脚本生成或校验，文档只保留解释与决策。
8. **避免新增无人维护文档**：控制新增文件总数 ≤6 个手写文件 + 2 个生成文件 + 1 个目录（ADR，先 0–3 条），且每个都有明确更新触发条件与责任人。

## 2. 分层结构总览

```
L0 根入口（每次必读，~15 行）
  AGENTS.md ........................................ 读什么、优先级、写范围、门禁、交接规则
L1 高频状态与门禁（默认读，~200 行组合）
  docs/NEXT.md ...................................... 唯一“当前状态/交接”（≤15 行且 ≤2 KiB）
  docs/QUALITY-GATES.md ............................. 命令、环境变量、耗时/边界、何时跑哪层
  docs/PROJECT-MAP.md ............................... 模块/入口地图（自动区块 + 手写边界）
L2 局部上下文（按目录命中，≤80 行/个）
  link_downloader/AGENTS.md ......................... 修改代码层：模块边界、写范围、最小验证、禁区
  tests/AGENTS.md ................................... 测试定位、特殊前置、断言红线、证据格式
  android/AGENTS.md ................................. Android 当前构建/检查/证据边界（与 Windows 隔离）
L3 按需参考（命中关键词才读）
  docs/architecture/ARCHITECTURE.md ................. 当前入口摘要 + 历史段（已有）
  docs/TEST-MAP.md .................................. 生成：源码模块 ↔ 测试文件/命令
  docs/architecture/decisions/ADR-xxxx.md ........... 少量长期决策
  docs/DEVELOPMENT-RULES.md / CONTRIBUTING.md / README.md  （仓库级规则与对外说明）
  docs/specs/、docs/plans/、design/ ................. 领域/设计/计划
L4 历史归档（默认不读）
  docs/history/ ..................................... 旧交接、审计、阶段快照
```

### 2.1 默认读取路径与预算

| 角色/任务 | 必读 | 可选 | 明确不要默认读 |
|---|---|---|---|
| 任意新会话 | `AGENTS.md`（≤15 行）→ `docs/NEXT.md`（≤15 行）→ `docs/QUALITY-GATES.md`（≤80 行） | `docs/PROJECT-MAP.md` 对应章节 | `LINK-HANDOFF.md` 全文、`PROJECT-STATE.md` 全文、`design/` 研究、`history/`、`docs/specs/MEGA-SPEC.md` |
| 改 `link_downloader/` | 上一行 + `link_downloader/AGENTS.md` + `docs/TEST-MAP.md` 中命中模块 | `docs/architecture/ARCHITECTURE.md` 第 3–5 节 | `ROADMAP.md` 历史段、`docs/WINDOWS-*` 阶段报告 |
| 改测试 | 上一行 + `tests/AGENTS.md` | `CONTRIBUTING.md:18-38` | 全量回归日志、`.tmp/` 旧报告 |
| 改 Android | `AGENTS.md` + `docs/NEXT.md` + `android/AGENTS.md` | `android/README.md` 当前 A11 构建节（`:57-72`） | Windows `next_ui/`、`design/next_ui/`、Windows 安装器文档 |
| 发布/打包 | `QUALITY-GATES.md` 发布节 + `docs/NEXT.md` + `release-notes/` 当前版本 | `README.md:56-75`、`.github/workflows/release.yml` | 历史包哈希清单（仅查对照时读） |
| 查“为什么这样定” | `docs/architecture/decisions/` 索引 | `docs/history/` 对应日期文件 | 整卷历史 |

预计默认必读量：`AGENTS.md`(≈1 KB) + `NEXT.md`(≤2 KB) + `QUALITY-GATES.md`(≈3–4 KB) ≈ 6–7 KB，比审计时“8 文件 65 KB + 被过期文档误导后的二次读取”显著下降。`PROJECT-MAP.md`/`TEST-MAP.md` 只读命中章节，不整读。

## 3. 对原任务列出的 10 个落点的逐项评估

| # | 文件/目录 | 必要性 | 建议动作 | 位置与内容边界 | 维护方式/上限 |
|---:|---|---|---|---|---|
| 1 | 根 `AGENTS.md` | **必要，已有** | 保留并微调（不重写） | 保留现有 9 行；补：① 文档优先级一句话；② 跨模块先看 `docs/architecture/ARCHITECTURE.md`；③ 门禁入口指向 `docs/QUALITY-GATES.md` 与 `tests/AGENTS.md`；④ 入口文件只主控/协调者可改、开工先看 `git status` | ≤15 行 / ≤1.5 KB；手写；改动仅主控/负责人 |
| 2 | `android/AGENTS.md` | **必要** | 新建（短） | 只写 Android 专属：`android/README.md` 当前 A11 节入口（`:1-5`、`:57-72`）、`versionCode 11` 事实源 `android/build.gradle.kts`、构建前置（JDK 21/JDK 17/SDK/Build Tools 36.0.0 指向 `android/README.md:58-62`）、离线检查脚本清单（`android/tests/check_parser.py`、`check_range.py`、`check_a08.py`、`check_a09.py`、`check_mux.py`、`fixture_https.py`）、证据边界（模拟器/真机/未验项）、写范围 `android/**` + `build/a11` 规则；明确**不参与** Windows 打包 | ≤70 行；手写；随 A11→下一版更新；引用 `android/README.md` 不复制历史 A03–A10 |
| 3 | `link_downloader/AGENTS.md` | **必要** | 新建（短） | 只写代码层“改哪里、边界、跑什么”：分层表压缩自 `docs/architecture/ARCHITECTURE.md` 第 2 节并注明以其为准；当前入口（`python -m link_downloader --next-ui`、`RealStageController`、`desktop_parity.py`；经典 `--classic`）；安全红线（`public_network.py`/`web_media.py` SSRF 守卫、凭据不落日志、`pan_engine` 边界——引用 `CONTRIBUTING.md:42-45`）；测试选择一句话 + 指向 `docs/TEST-MAP.md` 与 `tests/AGENTS.md`；写范围与共享文件（`next_ui/controller.py`、`qml/`、`worker.py`、`video_queue.py`、`pan_engine.py`）需高级复核；禁止事项（不改发布产物、不真实下载/账号、不动用户数据） | ≤80 行；手写；模块分层变化时更新；不复制函数级细节 |
| 4 | `tests/AGENTS.md` | **必要** | 新建（短） | 只写测试运行契约：最小命令 `.venv\Scripts\python.exe -m unittest tests.test_x`；环境（`QT_QPA_PLATFORM=offscreen`、`QT_QPA_FONTDIR=C:\Windows\Fonts`、`NO_PROXY=127.0.0.1,localhost`）；特殊约束（`test_tray_coalesce` 独立进程、`parity127_fixtures/make_assets.py` 预生成证书、真实账号/网络测试 `BLOCKED` 处理）；只增不改弱断言；证据格式（命令、exit code、通过/失败/跳过数、隔离目录、未验项）；指向 `docs/QUALITY-GATES.md`、`docs/TEST-MAP.md`；不列 194 个测试文件名 | ≤80 行；手写；测试框架/前置变化时更新 |
| 5 | `docs/PROJECT-MAP.md` | **建议** | 新建（半自动） | 定位“快速看懂项目结构”：顶部手写 10–15 行（产品一句话、两个入口、进程边界、目录树）；`<!-- generated:project-map -->` 区块由 `scripts/project_map.py` 生成（目录、模块数、LOC、`next_ui/qml`、`android/`、`scripts/`、测试数）；再手写“常见任务 → 先看哪 3 个文件”路由表（解析、队列/恢复、历史库、网盘、UI/QML、Android、打包发布、测试）。不写状态、不写发布哈希、不写历史 | 总 ≤150 行；自动区块禁手改；生成脚本读仓库即可刷新；`ARCHITECTURE.md` 保留为契约细节，本项目地图只做导航 |
| 6 | `docs/TEST-MAP.md` | **建议** | 新建（纯生成） | 由 `scripts/test_map.py` 生成：每个 `link_downloader/*.py`/`next_ui/*.py` → 命中的 `tests/test_*.py`（按模块导入/命名匹配），并给出可直接执行的 `unittest` 模块列表；标注无直接测试的模块（供审计）；列出 android `check_*.py` 与对应源文件；顶部注明“生成文件、勿手改、运行方式”。人工只维护同目录 `tests/test_map_overrides.toml`（或脚本常量）处理例外（如集成测试映射多模块） | ≤约 250–400 行（自动）；全量生成不手写；文件头放生成命令与日期不写死在正文（或 CI diff 校验） |
| 7 | `docs/QUALITY-GATES.md` | **必要** | 新建（汇总，不复制解释） | 单一“跑什么命令”入口：L0 静态门禁（`scripts/scan_leaks.py`、`scripts/workspace_audit.ps1`、`scripts/doc_state_check.py`(拟)）；L1 环境自检（`scripts/check.py`）；L2 按改动范围选测（`tests/AGENTS.md` + `TEST-MAP.md`）；L3 联合回归/冻结（`verify_portable.py --expect-pan123`、`build_portable.py --include-next-ui`、`build_inno_setup.py`、`release_meta.py`，引用 `README.md:56-69`）；L4 发布（`release.yml`、`publish_r2_mirror.py`、`make_update_manifest.py`，注明需授权）。每行写：命令、何时跑、已知耗时/范围（只写已有记录，不编造新数字）、不需要跑的情况、证据落点。禁止写成新规则 | ≤90 行；手写但内容引用现有文件；脚本/CI 变化时同步（CI 最好引用同一命令清单） |
| 8 | `docs/architecture/decisions/` | **受限必要** | 新建目录 + 模板 + 先 3–5 条 ADR；**不**回填所有历史 | 只记录“未来 AI 会反复问为什么”的长期决策，每条 ≤60 行：背景/决策/替代方案/后果/证据路径。建议初始条目：ADR-0001 单一当前状态与文档优先级（`NEXT.md` 唯一当前态，其余快照归档）；ADR-0002 Windows 与 Android 独立演进/共享边界（引用 `ARCHITECTURE.md` 与 `ANDROID-OSS-RESEARCH.md`）；ADR-0003 测试与证据标准（离线≠实机、BLOCKED 单列，引用 `DEVELOPMENT-RULES.md` §3/§5）；ADR-0004 发布产物与源码版本绑定（tag/候选/构建输入）；ADR-0005 模型分工与写归属（引用 `DEVELOPMENT-RULES.md` §1/§4）。每个新决策由主控写入，编号递增，状态 `proposed/accepted/superseded` | 目录 ≤1 个 README/索引 + 少量 ADR；总行数控制在可一次读索引（≤30 行）；不为每次修复建 ADR |
| 9 | `docs/NEXT.md` | **必要，已是核心** | 保留并强化约束 | 唯一定义“当前状态/交接”：首行日期；≤15 行；**每行 ≤300 字符且总文件 ≤2 KiB**；固定顺序：版本与发布、当前目标/在途、已验证（命令+结果数）、未验证/BLOCKED、风险/下一步、入口/历史链接。不允许在这里堆验收故事；旧交接整段移 `docs/history/` 并更新链接。谁可改：主控/协调者（或明确委托）；worker 提供变更摘要而非直接并发编辑 | ≤15 行 / ≤2 KiB；手写（或由主控从 Item 汇总）；每次交接更新一次 |
| 10 | `docs/history/` | **必要，已有** | 保持并完成归档 | 归档规则：文件名 `TOPIC-YYYY-MM-DD.md` 或 `TOPIC-Rxx-Ryy-YYYY-MM-DD.md`；文件首行加横幅“历史记录（截至 YYYY-MM-DD），不代表当前状态”并指回 `docs/NEXT.md`；迁移 `PROJECT-STATE.md` 历史段、`LINK-HANDOFF.md` 旧章节、`ORCA-NEXT.md`、`LINK-NEXT.md`、`docs/WINDOWS-*-2026-12-19/20` 阶段报告中不再需要的部分（保留原文件位置时首屏只留摘要 + 链接）。索引：`docs/README.md` 的“历史”行 + `docs/history/README.md`（可选，若加 ≤30 行）。默认不读 | 只增不改历史；每次大交接迁移一次；`workspace_audit.ps1` 继续检查链接与“同时修正引用”（`AGENTS.md:5`） |

### 3.1 明确不建议新建/保留为现状的项

- **不**为 123 个 `link_downloader/*.py`、24 个 `next_ui/*.py`、每个站点适配器、每个测试文件建独立 README/AGENTS；局部信息只到“目录级 3 个 AGENTS + 2 个生成 map”。
- **不**新建 `docs/STATUS.md`、`PROJECT-STATE` 替代品、`docs/RULES.md` 等与现有文件重叠的文档；`docs/PROJECT-STATE.md` 保留为历史快照（顶部加“历史，截至 2026-12-20，当前见 NEXT.md”横幅），不再要求维护。
- **不**保留“两层以上”的 `AGENTS.md`（例如 `link_downloader/next_ui/AGENTS.md`）；如在实现中发现 QML 桥接细节频繁出错，先写入 `link_downloader/AGENTS.md` 的 5–10 行“契约速查”，超过 80 行再考虑拆出。
- **不**为每个历史修复生成 ADR；只在跨模块架构/流程/发布策略决策时写。
- **不**新增定时任务或常驻脚本刷新 map；生成脚本由按需运行/CI 校验触发。

## 4. 文件落点、初始内容边界与硬约束

| 落点 | 新建/修改 | 目标篇幅 | 必含 | 必不含 |
|---|---|---|---|---|
| `AGENTS.md`（根） | 修改（+4–6 行） | ≤15 行 | 阅读顺序、优先级、门禁指针、归属与 `git status` 提示 | 状态数字、发布哈希、规则全文 |
| `link_downloader/AGENTS.md` | 新建 | ≤80 行 | 分层/入口摘要、写范围、安全红线、选测方法 | 历史、函数细节、验收记录 |
| `tests/AGENTS.md` | 新建 | ≤80 行 | 环境/特殊约束、命令模板、证据格式、断言红线 | 194 文件清单（放 TEST-MAP）、全量测试输出 |
| `android/AGENTS.md` | 新建 | ≤70 行 | 当前 A11 入口、构建/检查命令、证据边界、写范围 | Windows 说明、A03–A10 历史复述 |
| `docs/QUALITY-GATES.md` | 新建 | ≤90 行 | 分级命令、触发条件、证据落点、外部授权边界 | 重写规则解释、新标准 |
| `docs/PROJECT-MAP.md` | 新建 | ≤150 行（含自动块） | 入口/目录/任务路由；自动生成区块 | 当前状态、哈希、历史 |
| `docs/TEST-MAP.md` | 新建（生成） | ≤400 行 | 模块↔测试↔命令映射、例外、android 检查 | 手写数字（可再生成） |
| `docs/NEXT.md` | 修订 | ≤15 行 / ≤2 KiB | 日期、版本、在途、验证/未验、下一步、链接 | 旧故事、多个版本并列 |
| `docs/architecture/decisions/` | 新建 | 索引 ≤30 行；ADR ≤60 行/条 | ADR-0001..0005 初批 + 模板 | 逐 bug 记录、实现细节 |
| `docs/history/` | 已有，补归档 | 不变 | 横幅、日期命名、链回 NEXT | 当前状态引用 |

### 4.1 新增确定性脚本（建议，均未实现于本轮）

| 脚本（建议路径） | 作用 | 输入 | 输出/退出码 | 只读 |
|---|---|---|---|---|
| `scripts/doc_inventory.py` | 复现本轮 CSV 清单与统计 | 仓库 | `docs/plans/engineering-audit/data/document-inventory.csv`（或参数指定输出），exit 0 | 是（除指定输出） |
| `scripts/project_map.py` | 生成 `docs/PROJECT-MAP.md` 的自动区块；`--check` 模式只比对不写 | 仓库 | stdout 区块，或 `--check` 有差异 exit 1 | `--check` 只读 |
| `scripts/test_map.py` | 生成 `docs/TEST-MAP.md`；`--check` 校验过期 | 仓库 | 映射文档/差异 | `--check` 只读 |
| `scripts/doc_state_check.py` | 校验状态一致性：版本/发布事实 vs 被索引“当前”文档中的 0.0.0/“未发布”/“未开始”；历史文档缺横幅；`NEXT.md` 行数/字节预算；`docs/README` 链接是否指向历史文件时缺提示 | `pyproject.toml`、`git tag`(可选离线读取)、`docs/NEXT.md`、`docs/README.md` 等 | 问题列表；有 P1 类冲突 exit 1 | 是 |
| `scripts/workspace_audit.ps1`（扩展） | 链接扫描扩大到 `android/README.md`、`release-notes/`、`design/**/*.md`；根卫生不变 | 仓库 | 现状输出 + 新增问题 | 是 |

这些脚本应只用项目 `.venv\Scripts\python.exe` 运行；不联网、不写业务文件；`--check` 模式纳入 CI 的 `Workspace audit` 步骤（`.github/workflows/ci.yml:43-46`）。注意：`scripts/workspace_audit.ps1` 与 CI 目前各自内嵌了一份 lint 逻辑（`ci.yml:46`），建议抽成同一个 Python 入口，避免双维护。

## 5. 当前状态归属与冲突裁决规则（写入根 `AGENTS.md` 与 ADR-0001）

1. **发布/版本事实**：`pyproject.toml`、`git tag`、`release-notes/v0.1.0.md` 为事实；`README.md` 面向用户的版本说明与之保持一致。
2. **当前交接**：仅 `docs/NEXT.md`；其中“已验证/未验证”必须带命令与结果。其他文档若声称当前状态，一律以 NEXT 为准。
3. **历史文档**：放 `docs/history/` 或正文首行带“历史记录（截至 YYYY-MM-DD），当前见 docs/NEXT.md”；被 `docs/README.md` 链接的历史文档，索引行必须放在“历史”分组。
4. **规则冲突**：`DEVELOPMENT-RULES.md` 是规则正文；`QUALITY-GATES.md` 仅命令汇总；`CONTRIBUTING.md` 对外贡献门禁；三者冲突时以 `DEVELOPMENT-RULES.md` 为准并在同步任务里修正另外两处（不允许静默分叉）。
5. **代码事实 > 文档事实**：任何文档中的路径/行号/版本若与源码不符，以源码与脚本检查为准。
6. **当前状态禁止复制**：除 `NEXT.md` 与 `release-notes/` 外，不再要求 `DEVELOPMENT-RULES.md:38` 把里程碑/状态同步到 `MASTER-PLAN.md`、`PROJECT-STATE.md`；改为“历史计划不改写，当前状态只看 NEXT”。这需要修订 `DEVELOPMENT-RULES.md:38`（本轮不改，由主控决定）。

## 6. 迁移步骤与验收（建议，按优先级）

### Phase 0（只定规则，不改行为，0.5 天级）
- 主控批准本方案与 ADR-0001；在 `docs/NEXT.md` 顶部声明“本文件是唯一当前状态”，并给 `docs/PROJECT-STATE.md`、`docs/MASTER-PLAN.md`、`ROADMAP.md`、`docs/LINK-HANDOFF.md`、`docs/KNOWN-ISSUES.md` 加历史/时效横幅（只加横幅，不删历史内容）。
- 把其他会话的未提交工作（`ANDROID-OSS-RESEARCH.md`、`NEXT.md`、`docs/README.md`）先作为一组提交，避免并行修改冲突。

### Phase 1（脚本先行，1 天内）
- 实现 `scripts/doc_state_check.py`、`scripts/test_map.py`、`scripts/project_map.py`（先 `--check` 只读模式），跑一次生成 `docs/TEST-MAP.md`、`docs/PROJECT-MAP.md`。
- `doc_state_check.py` 在现状上应能报出本报告 AI-001 的冲突（用于证明有效，不立刻全仓修）。

### Phase 2（写局部上下文与门禁，1–2 天）
- 写 3 个目录 `AGENTS.md` 与 `docs/QUALITY-GATES.md`；修订根 `AGENTS.md`（≤15 行）。
- 修订 `docs/README.md`：入口行只留 `NEXT.md` + `QUALITY-GATES.md` + `PROJECT-MAP.md`；`LINK-HANDOFF.md` 移到“历史/参考”；`PROJECT-STATE.md` 标注历史。

### Phase 3（归档与 ADR）
- 迁移 `docs/LINK-NEXT.md`、`docs/ORCA-NEXT.md`、阶段报告与 `LINK-HANDOFF.md` 旧章节进 `docs/history/`（保留旧路径薄壳或更新所有引用），修正链接并跑 `workspace_audit.ps1`。
- 写 ADR-0001..0005；ADR-0003/0004 可引用 `/docs/plans/engineering-audit/` 的结论。
- 按 `11-SKILLS-PROPOSAL.md` 评审 Skills（仅评审，不安装）。

### 验收标准（建议）
- 新会话只读 `AGENTS.md` + `docs/NEXT.md` + `docs/QUALITY-GATES.md` 就能回答：当前版本与是否发布、下一步、写范围、要跑哪些门禁、遇到冲突看谁。
- 默认必读总量 ≤12 KiB（当前 8 文件 66,476 B）；`docs/NEXT.md` ≤15 行且 ≤2 KiB；3 个局部 AGENTS 均 ≤80 行。
- `scripts/doc_state_check.py --check` 对当前冲突返回非零；修正横幅后可降为 0（或仅剩明确记录的过渡项）。
- `scripts/test_map.py --check`、`scripts/project_map.py --check` 在 CI 中可复现；`scripts/workspace_audit.ps1` 0 问题。
- 新增文档数量 ≤6 个手写 + 2 个生成 + 1 个 ADR 目录（先 ≤5 条 ADR）；无每模块 README。
- 任意被 `docs/README.md` 链接的文档，如首屏断言当前状态，必须与 `NEXT.md`/`pyproject.toml` 一致或显式标历史。

## 7. 维护成本与放弃条件

- **维护责任**：根 `AGENTS.md`、`DEVELOPMENT-RULES.md`、ADR、`docs/NEXT.md`、`docs/README.md` 归主控/协调者；目录 `AGENTS.md` 归对应领域负责人（Windows 代码/测试/Android），但只允许改“入口与边界”事实，规则变更需主控；`PROJECT-MAP`/`TEST-MAP` 自动生成，不人工维护。
- **每轮成本估计**：交接时只更新 `NEXT.md`（≤15 行），不再同步 3 份状态文档（省去原 `DEVELOPMENT-RULES.md:38` 的多点手工维护）；文档迁移按里程碑做一次，链接检查交给 CI。
- **若某文件 2 个里程碑未更新且无人查阅**：优先删/归档而不是继续维护；`docs/PROJECT-MAP.md` 若与 `ARCHITECTURE.md` 重复过多，可只保留自动区块与任务路由表。
- **风险**：新增脚本本身也成为维护面；因此脚本只做只读检查/生成，不嵌入业务逻辑，且共用现有 `workspace_audit` 入口。若团队不接受新增 3 个脚本，最小可行集是只做 `doc_state_check.py`（解决最高优先级的 AI-001/AI-004）+ 手工 `TEST-MAP.md`（一次性，之后由 CI 链接检查兜底），其余 2 个脚本后置。
