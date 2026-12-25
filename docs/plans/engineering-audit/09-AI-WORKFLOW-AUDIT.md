# AI 开发效率与上下文工程审计（09 · AI Workflow Audit）

- 执行者：AI-05（原任务第 11 节）
- 审计日期：2026-12-24（+08:00）
- 基线：`E:\link`，分支 `main`，HEAD `7349831460df991b769a8d0bcbab0643299b51ed`，tag `v0.1.0` → `22bd813`，`pyproject.toml:3` 版本 `0.1.0`
- 工作区已知未提交修改（其他会话的工作，本轮未触碰）：`docs/NEXT.md`、`docs/README.md`，未跟踪 `docs/plans/ANDROID-OSS-RESEARCH.md`
- 方法/口径：只读检查。文档清单由 `.tmp/engineering-audit/AI-05/generate_inventory.py` 生成到 `docs/plans/engineering-audit/data/document-inventory.csv`；行数按 LF 计数（CSV `lines` 与 `wc -l` 一致），字节为磁盘文件大小；修改时间取文件系统 mtime，最近提交取 `git log --name-only` 对 `*.md` 的首见提交；`indexed_in_docs_readme_or_readme` 指 `README.md` 或 `docs/README.md` 存在指向该文件的 Markdown 链接（仅提及文件名标 `mentioned-name`）。未运行全量回归、未联网、未修改业务源码/测试/现有文档/Skills/配置。
- 局限：未核对外部站点或外部文档；机器人主目录 Skills 仅只读查看名称与首段；`docs/plans/engineering-audit/` 下其他执行者产物未纳入统计；`docs/plans/ANDROID-OSS-RESEARCH.md` 为他人未跟踪工作，仅作现状参考。

## 0. 结论摘要

| 维度 | 结论 |
|---|---|
| 文档规模 | 仓库 Markdown 80 个（跟踪 79 + 未跟踪 1），8,413 行，1,121,956 字节（约 1.07 MiB）；`docs/` 占 58 个 / 5,026 行，`design/` 8 个 / 2,648 行 |
| 入口扇出 | 根 `AGENTS.md` 仅 9 行（938 B），有效且克制；但它指向 `docs/NEXT.md`、`docs/DEVELOPMENT-RULES.md`、`docs/README.md`，后者有 38 个链接；原任务要求的 8 个开工必读文件合计 443 行 / 66,476 B |
| 状态冲突 | **存在真实冲突**：`docs/NEXT.md:3`、`README.md:15`、`release-notes/v0.1.0.md`、`pyproject.toml:3` 为 0.1.0 已发布；`docs/PROJECT-STATE.md:3`、`docs/MASTER-PLAN.md:3,33`、`ROADMAP.md:110`、`docs/LINK-HANDOFF.md:3-5` 仍以 0.0.0 / preview / “M4 未开始”为当前状态。自动迹象：23 个文档提到 `0.0.0`，19 个同时出现 `0.0.0` 与“当前”类措辞 |
| 规则体系 | 规则不缺失，但分散在 `AGENTS.md`、`docs/DEVELOPMENT-RULES.md`、`CONTRIBUTING.md`、`README.md`、`docs/plans/ORCA-PLAN.md` 第 0/7/8 节、`.github/workflows/ci.yml`；`DEVELOPMENT-RULES.md:38` 要求按变化同步三份状态文档，是多源冲突的制度来源 |
| 测试定位 | 194 个 `tests/test_*.py`，无 `docs/TEST-MAP.md` 或映射脚本；CI 只跑固定子集（`.github/workflows/ci.yml:48-91`）；离屏/代理/独立进程/夹具证书等注意点散落在 `CONTRIBUTING.md:36-38` 与个别文档 |
| 局部上下文 | 全仓只有根 `AGENTS.md`，`link_downloader/`（123 个顶层 py + 24 个 next_ui py + 43 个 QML）、`tests/`、`android/` 内均无 `AGENTS.md`/README；架构说明 `docs/architecture/ARCHITECTURE.md:3` 自述第 1 节为历史描述 |
| 多会话覆盖风险 | 真实存在：主工作区同时有其他会话未提交的 `docs/NEXT.md`、`docs/README.md` 与未跟踪但被两者链接的 `docs/plans/ANDROID-OSS-RESEARCH.md`；文件归属表 `docs/plans/ORCA-PLAN.md:157-163` 未覆盖这些入口文件；另一侧已有 3 个额外 git worktree（见第 11 节） |
| 交接证据 | `docs/NEXT.md` 证据密度高（哈希、验收数、未验边界）；但依赖 `.tmp/`、`build/` 等被忽略的本地路径（`NEXT.md`、`LINK-HANDOFF.md`、`KNOWN-ISSUES.md` 合计 32 处 `.tmp/`），`docs/README.md:18` 亦承认依赖本机文件；缺少机器可读交接字段 |
| 自动生成 | 已有 `scripts/workspace_audit.ps1` 做根目录卫生与 `docs/`+根链接检查，但只扫根与 `docs/`（`:28`），不检查版本/状态一致性、不生成清单或测试映射 |

findings 分片：`.tmp/engineering-audit/parts/findings-AI-05.json`（AI-001 ~ AI-010）。

## 1. 文档资产盘点

完整逐文件清单见 `docs/plans/engineering-audit/data/document-inventory.csv`（UTF-8，含表头，80 行）。列：`path, role, status_tag, lines, bytes, mtime, last_commit_hash, last_commit_date, tracked, dirty, indexed_in_docs_readme_or_readme, signals`。

### 1.1 按目录

| 目录 | 文件数 | 行数 | 字节 |
|---|---:|---:|---:|
| 根目录 `*.md` | 8 | 521 | 56,790 |
| `docs/`（含子目录） | 58 | 5,026 | 733,368 |
| `design/` | 8 | 2,648 | 306,807 |
| `android/` | 1 | 105 | 18,534 |
| `release-notes/` | 2 | 45 | 3,556 |
| `.github/` | 2 | 48 | 1,827 |
| `third_party/` | 1 | 20 | 1,074 |
| 合计 | 80 | 8,413 | 1,121,956 |

### 1.2 按角色（摘要）

| 角色 | 文件数 | 行数 | 说明 |
|---|---:|---:|---|
| 根入口/规则 | 8 | 521 | `AGENTS.md`、`README*.md`、`CONTRIBUTING.md`、`ROADMAP.md`、`CHANGELOG.md`、`CODE_OF_CONDUCT.md`、`THIRD-PARTY-NOTICES.md` |
| 当前状态与索引 | 5 | 250 | `docs/NEXT.md`（15 行）、`docs/README.md`、`docs/DEVELOPMENT-RULES.md`、`docs/WORKSPACE.md`、`docs/architecture/ARCHITECTURE.md` |
| 状态快照/交接/已知问题 | 4 | 608 | `PROJECT-STATE.md`（162 行）、`LINK-HANDOFF.md`（340 行）、`KNOWN-ISSUES.md`、`AGENT-TASKS.md`（另有 3 个 `*-NEXT.md` 交接 75 行） |
| 计划/对标/审计报告 | 12 | 1,824 | `docs/plans/` + `MASTER-PLAN.md` + `ROADMAP.md` + `PARITY-MATRIX.md` 等 |
| 阶段报告（`docs/WINDOWS-*` 等） | 16 | 762 | 单阶段验收记录，多数为历史 |
| 规格 | 2 | 708 | `docs/specs/MEGA-SPEC.md`、`AB-SPEC.md` |
| 历史归档 `docs/history/` | 12 | 393 | 含 `OSS-AUDIT-2026-12-23.md` 117 行 |
| 设计/调研 `design/` | 8 | 2,648 | `bridge_contract.md` 1,153 行、`DESIGN_SYSTEM.md` 437 行等 |

### 1.3 最长文档 Top 15（按 CSV `lines`）

| 排名 | 路径 | 行数 | 字节 | 类型/状态 |
|---:|---|---:|---:|---|
| 1 | `design/next_ui/bridge_contract.md` | 1153 | 127,681 | 设计契约，未索引 |
| 2 | `docs/specs/MEGA-SPEC.md` | 610 | 57,132 | 功能规格 |
| 3 | `docs/plans/LUMA-DESKTOP-PARITY.md` | 518 | 128,375 | 对标矩阵/计划 |
| 4 | `design/next_ui/DESIGN_SYSTEM.md` | 437 | 60,261 | 设计系统，未索引 |
| 5 | `docs/LINK-HANDOFF.md` | 340 | 83,639 | 交接，顶部为 2026-12-20 0.0.0 记录 |
| 6 | `design/next_ui/research/motion_shader_params.md` | 334 | 32,623 | 研究资料 |
| 7 | `docs/plans/ORCA-PLAN.md` | 255 | 23,318 | 2026-12-12 计划（含归属表、命令示例） |
| 8 | `design/next_ui/research/gene_mapping.md` | 221 | 33,474 | 研究资料 |
| 9 | `docs/ORCA-REQUESTS.md` | 192 | 15,119 | 接口需求清单 |
| 10 | `docs/plans/UPSTREAM-PARITY-AUDIT-2026-12-23.md` | 182 | 26,001 | 审计报告 |
| 11 | `docs/PARITY-MATRIX.md` | 175 | 15,119 | 对标矩阵 |
| 12 | `docs/PROJECT-STATE.md` | 162 | 37,075 | 状态快照（最上方为 2026-12-20，往下全是历史） |
| 13 | `ROADMAP.md` | 154 | 27,574 | 路线图（含 2026-12-20 后续计划） |
| 14 | `docs/plans/LUMA-EXPERIENCE.md` | 144 | 25,644 | 交互准则 |
| 15 | `design/next_ui/research/energy/README.md` | 139 | 15,590 | 研究资料 |

判定：`bridge_contract.md`、`LUMA-DESKTOP-PARITY.md`、`LINK-HANDOFF.md`、`PROJECT-STATE.md`、`ORCA-PLAN.md` 属于“单文件超过 250 行且混合多轮历史/当前”。它们不应在常规开工时全文读入，而应按章节/脚本摘要按需取用。

### 1.4 索引与孤立文档

- 80 个文档中 46 个被 `README.md` 或 `docs/README.md` 以链接收录；34 个既无链接也未被提及，含：`design/next_ui/` 全部 8 个（2,648 行）、`docs/history/` 4 个、`docs/PROJECT-STATE.md`、`docs/AGENT-TASKS.md`、`docs/LINK-NEXT.md`、`docs/ORCA-NEXT.md`、`docs/ORCA-REQUESTS.md`、`docs/UI-REQUESTS.md`、`docs/WINDOWS-REVIEW-2026-12-19.md`、`docs/plans/LUMA-A-E-REPORT-2026-12-22.md`、`docs/plans/UPSTREAM-PARITY-AUDIT-2026-12-23.md`、`release-notes/v0.1.0-rc1.md` 等。
- 另一方面，`docs/README.md` 只以“历史”整行指向 `history/` 与 `ORCA-PARITY.md`，但 `docs/` 根目录仍混放 12 个非 history 的历史交接/快照文件（如 `ORCA-NEXT.md`、`LINK-NEXT.md`、`PROJECT-STATE.md`、`WINDOWS-*-2026-12-19/20` 等）。
- `docs/README.md:11` 仍写“Windows 验收 … 0.0.0 / preview / 未签名测试版”。

## 2. 根 `AGENTS.md` 与开发规则的有效性

### 2.1 根 `AGENTS.md` 现状

- 仓库版本：`AGENTS.md` 9 行、938 字节，自 `a339069`（2026-12-23 initial public-ready baseline）跟踪，当前无修改；不是 Orca 机器人生成文件（机器人主目录在 `<BOT_HOME>`，另有一套 Orca 规则，本轮不混同）。
- 有效部分：
  - `:3` 指定开工顺序：`docs/NEXT.md` → `docs/DEVELOPMENT-RULES.md` → 按任务查 `docs/README.md`，并声明历史命令/版本仅供追溯；
  - `:5-7` 根目录卫生、临时目录、凭据/隐私红线；
  - `:8` 要求跑相关离线测试与 `scripts/workspace_audit.ps1`；
  - `:9` 要求 `docs/NEXT.md` 控制在 15 行内并记录未验证范围。
- 缺口（对应 AI-010）：
  1. 未声明**文档优先级**（当 `NEXT.md` 与 `PROJECT-STATE`/`MASTER-PLAN` 冲突时以谁为准），而后者当前确有冲突；
  2. 未提 `docs/architecture/ARCHITECTURE.md` 作为跨模块入口；
  3. 未提离屏/隔离/独立进程/`NO_PROXY` 等测试前置（这些只在 `CONTRIBUTING.md:36-38`、`DEVELOPMENT-RULES.md:28`、`KNOWN-ISSUES.md:21`）；
  4. 未区分“谁可改入口文档”（多会话覆盖风险）。
- 结论：根 `AGENTS.md` 本身短小、方向正确，**不需要推倒重写**；应在保持 ≤15 行的前提下补上述 4 点指针，而不是复制规则正文（见 `10-CONTEXT-ENGINEERING.md`）。

### 2.2 规则分散、重复与冲突

| 主题 | 出现位置 | 一致性判断 |
|---|---|---|
| 开工阅读顺序 | `AGENTS.md:3`；`docs/README.md:3`；`docs/KNOWN-ISSUES.md:3` | 基本一致：以 `NEXT.md` 为入口 |
| 按需读取/不整仓读 | `DEVELOPMENT-RULES.md:18`；原审计要求第 18 节 | 一致，但无行级预算与“哪些文件不要读”清单 |
| 测试选择/全量冻结 | `DEVELOPMENT-RULES.md:26-27`；`CONTRIBUTING.md:30-33`；`README.md:48-49,66`；`ci.yml:48-91` | 原则一致；具体命令分散在 4 处，CI 与本地门禁子集不同 |
| 离屏/隐私/不冒充实测 | `DEVELOPMENT-RULES.md:28-31`；`CONTRIBUTING.md:42-45`；`README.md:35-40` | 一致，但无单页 `QUALITY-GATES` 汇总 |
| 短交接 15 行 | `AGENTS.md:9`；`DEVELOPMENT-RULES.md:19` | 形式满足“15 行”，但全文 3,638 字节，单行最高 324 字符（`docs/NEXT.md:4`），信息密度高、逐行 diff/合并粒度差（见 AI-007） |
| 状态更新归属 | `DEVELOPMENT-RULES.md:38` 要求节点变化更新 `MASTER-PLAN.md`、用户操作变化更新 `README.md`、状态变化更新 `PROJECT-STATE.md`，同时 `:19`/`AGENTS.md:9` 要求更新 `docs/NEXT.md` | **制度性多源同步**，直接导致 `PROJECT-STATE`/`MASTER-PLAN`/`ROADMAP` 滞后于 `NEXT.md`（AI-001、AI-004） |
| 文件归属/不覆盖 | `DEVELOPMENT-RULES.md:10,39`；`docs/plans/ORCA-PLAN.md:157-163`；`docs/AGENT-TASKS.md` | 归属表只列 5 个工作包/2016-12 的模块，不含当前共享入口文档与 `next_ui/` 新结构（AI-005） |
| 模型分工 | `DEVELOPMENT-RULES.md:9-12`（主控 Medium、高档仅难点、廉价批量） | 与当前“主控负责最终合并、DS High 开发、其余按需”的实际运行方式部分脱节（见第 10 节） |

## 3. 每次开工的必读成本

### 3.1 原任务要求首读的 8 个文件（实测）

| 文件 | 行数 | 字节 |
|---|---:|---:|
| `AGENTS.md` | 9 | 938 |
| `docs/NEXT.md` | 15 | 3,638 |
| `docs/DEVELOPMENT-RULES.md` | 59 | 8,416 |
| `docs/README.md` | 18 | 2,169 |
| `README.md` | 88 | 6,807 |
| `android/README.md` | 105 | 18,534 |
| `docs/architecture/ARCHITECTURE.md` | 80 | 11,803 |
| `docs/plans/ANDROID-OSS-RESEARCH.md` | 69 | 14,171 |
| 合计 | 443 | 66,476（约 65 KiB） |

- `docs/README.md` 仅 18 行，却含 38 个链接；其中 `:11` 指向 0.0.0 验收汇总、`:12` 指向 11 个 `WINDOWS-*` 阶段文档、`:14` 指向 `MASTER-PLAN.md`（0.0.0 当前态）、`:15` 指向历史。
- 结论：8 个文件本身不算大（约 65 KiB），真正的问题是**指向物的可信度**：至少 3 个被索引文档的第一屏是过期状态，AI 必须额外读取/交叉核实 3–5 个文件才能判断“现在到底是什么版本”。典型情形是 AI 读完 `NEXT.md` 后按 `docs/README.md` 或 `NEXT.md:14` 打开 `LINK-HANDOFF.md`/`KNOWN-ISSUES.md`/`MASTER-PLAN.md`，再被 0.0.0/“M4 未开始”错误引导。

### 3.2 建议的高频读取预算（供 10 号文档落地）

- 默认开工只读 4 个短文件：`AGENTS.md`（≤15 行）、`docs/NEXT.md`（≤15 行且 ≤2 KB）、`docs/QUALITY-GATES.md`（目标 ≤80 行）、`docs/PROJECT-MAP.md` 的“入口/模块表”（目标 ≤120 行）；按任务选读 `android/AGENTS.md` / `link_downloader/AGENTS.md` / `tests/AGENTS.md`（每个 ≤80 行）。
- 其余（`ARCHITECTURE.md`、`LINK-HANDOFF`、`history/`、规格、设计研究）只在命中关键词或任务属于该领域时读取。

## 4. 过长文档与维护风险

- 超过 250 行的当前/半当前文档：`design/next_ui/bridge_contract.md`（1153）、`docs/specs/MEGA-SPEC.md`（610）、`docs/plans/LUMA-DESKTOP-PARITY.md`（518）、`design/next_ui/DESIGN_SYSTEM.md`（437）、`docs/LINK-HANDOFF.md`（340）、`docs/plans/ORCA-PLAN.md`（255）。
- 超过 100 行的历史混合文档：`docs/PROJECT-STATE.md`（162，顶部一行 1,000+ 字符，前 70 行是 12-20 至 12-12 倒序堆叠）、`ROADMAP.md`（154，含 2026-12-20 补充差距）、`docs/plans/UPSTREAM-PARITY-AUDIT-2026-12-23.md`（182）、`docs/PARITY-MATRIX.md`（175）。
- 建议：单文档正文超过 200 行时，把“当前结论”压到顶部 ≤40 行，历史/逐项证据迁 `docs/history/<topic>-<date>.md`，原位置只留摘要句与链接；`bridge_contract.md`/`DESIGN_SYSTEM.md` 保留原文但标明“设计参考，非当前状态”。

## 5. 过期内容与“历史被误认为当前”的实证

| 文档 | 行级证据 | 过期/误导点 | 实际现状 |
|---|---|---|---|
| `docs/PROJECT-STATE.md` | `:3`、`:7`、`:9`、`:77`、`:105` | 首屏即“0.0.0 / preview / 未签名测试版”的 Luma v2 包；`:77` 仍写“项目根目录 `.`（无 Git 元数据）”；`:105` 列出 C08 在途、O13–O16 由 DeepSeek 独立开发 | 已有 Git；v0.1.0 已发布；O13–O16/Stage 1–11 早已收口 |
| `docs/MASTER-PLAN.md` | `:3`、`:33`、`:79` | “当前为 0.0.0 / preview”；M4 Windows 正式版“未开始”；“当前 C15 换目录恢复，下一项 E04” | M4 对应版本已公开发布；当前工作为 Android 与发布后维护 |
| `ROADMAP.md` | `:110`、`:121-127` | “当前为 0.0.0 / preview / 未签名测试版”；§6 为 2026-12-20 补充差距 | 同上；§6 仍是有价值的待办事实来源，但未标注“历史补充” |
| `docs/LINK-HANDOFF.md` | `:1`、`:3`、`:5`、`:7` | 标题“当前交接”，首个章节是 2026-12-20 的 v2 0.0.0 测试包；正文 340 行/83 KiB | 当前交接在 `docs/NEXT.md`（2026-12-24，v0.1.0） |
| `docs/KNOWN-ISSUES.md` | `:3`、`:5`、`:12` | 顶部 2026-12-23 已改为 0.1.0，但 `:5` 称“当前最新产物推进至 R5 隔离候选包”，`:12` 起仍是 2026-12-12 快照 | 当前为 v0.1.0 正式发布；已知问题主体仍有参考价值，需清理“最新产物”措辞 |
| `docs/ORCA-NEXT.md` | `:1-25` | 无日期/无历史横幅的 O09–O12 交接，放在 `docs/` 根目录而非 `docs/history/` | 属历史阶段交接 |
| `docs/history/*`、`docs/plans/ORCA-PLAN.md` | 文件名/路径 | 已归档或旧计划，但 `ORCA-PLAN.md` 仍被 `docs/README.md:14` 列在“规划”行，且含有效归属表与命令示例 | 需保留“归属/命令”参考价值，但应明确其历史日期边界（2026-12-12） |

`docs/history/` 现有 12 个文件 393 行，是好的归档惯例；问题是**归档不彻底**：`docs/PROJECT-STATE.md`（37 KB 的历史累积）、`docs/LINK-HANDOFF.md`（340 行）及 `docs/WINDOWS-*`（16 个文件 762 行）仍位于文档主目录并被 `docs/README.md` 主动链接。

## 6. 当前项目状态的冲突矩阵与时间戳证据

| 来源 | 更新时间/状态 | 关键断言 | 与事实冲突 |
|---|---|---|---|
| `docs/NEXT.md` | 2026-12-24，**未提交修改** | Windows v0.1.0 已发布，tag 指向 `22bd813`，验收产物哈希、Android A11 开源调研（链接 `plans/ANDROID-OSS-RESEARCH.md`，未跟踪） | 唯一与现状一致的“当前交接”，但依赖两个未提交文件 |
| `README.md` | `:15` “当前版本 v0.1.0（未签名测试版）”；`:40` 指向 `docs/NEXT.md`、`KNOWN-ISSUES.md`、`release-notes/v0.1.0.md` | 与 NEXT 一致 | — |
| `release-notes/v0.1.0.md` | `:1-3` “v0.1.0 首个公开测试版” | 已发布 | — |
| `pyproject.toml` | `:3` `version = "0.1.0"` | 版本 0.1.0 | — |
| `docs/PROJECT-STATE.md` | 顶部 2026-12-20 | 0.0.0 / preview；“尚未发布”（`:70`）；C08 在途（`:105`） | 冲突（版本/发布状态/在途任务） |
| `docs/MASTER-PLAN.md` | 顶部 2026-12-20 | 0.0.0 / preview；M4 未开始（`:33`）；当前 C15（`:79`） | 冲突 |
| `ROADMAP.md` | `:110` 2026-12-20 语境 | 0.0.0 / preview | 冲突 |
| `docs/KNOWN-ISSUES.md` | 顶部 2026-12-23 + 2026-12-22 R5 段 | 版本 0.1.0，但“最新产物”仍是 R5 候选包 | 部分冲突 |
| `docs/LINK-HANDOFF.md` | 顶部 2026-12-20 | 0.0.0 测试包为当前交接 | 冲突 |
| `docs/README.md` | `:3` 指向“项目交接 `LINK-HANDOFF.md`”；`:11` 0.0.0 验收 | 把历史交接与 0.0.0 验收当索引入口 | 误导 |
| `git tag v0.1.0` / HEAD | `22bd813` / `7349831` | 发布标签存在 | 注意：`NEXT.md:3-4` 说明产物哈希对应早期候选 `63a0cff`，属发布审计范围，本报告不展开 |

**结论（AI-001）**：不是“某一份文档过期”的孤立问题，而是缺少**单一当前状态归属**：`DEVELOPMENT-RULES.md:38` 仍要求多点更新，`docs/README.md` 同时把 `NEXT.md` 与 `LINK-HANDOFF.md` 当入口。AI 新会话按不同路径读取会得到相反结论，且这些过期文档并未标注“历史”。

## 7. 应由脚本自动生成或校验的信息

| 信息 | 现状 | 建议（方案见 10 号文档） | 优先级 |
|---|---|---|---|
| 文档清单（路径、行数、字节、最近提交、是否索引、状态标签、信号） | 本轮脚本生成到 `data/document-inventory.csv`；此前无 | 固化为 `scripts/doc_inventory.py`（只读，输出 CSV+JSON），CI 产物或按需生成，不再手抄进文档 | P2 |
| 文档链接检查 | `scripts/workspace_audit.ps1:28-33`，只扫根 `*.md` 与 `docs/**/*.md`；跳过 `.tmp/`、`build/` 路径 | 扩到 `android/README.md`、`release-notes/`、`design/**/*.md`；不因目录改名漏检 | P2 |
| 状态/版本文档一致性 | 无；本节冲突即证据 | 新脚本 `scripts/doc_state_check.py`：读取 `pyproject.toml`、`git tag`/`git describe`、`release-notes/`、`NEXT.md`；若 `NEXT.md`/`README.md` 声称已发布而任一被索引的“当前”文档首屏仍含 `0.0.0`/“未发布”/“未开始”则 exit 1（或要求其显式含“历史”横幅） | P1（配合 AI-001） |
| 测试映射 | 无；194 个测试文件靠人工记忆 | `scripts/test_map.py`：静态 AST/正则建立 `link_downloader/<module>.py` ↔ `tests/test_*.py`、android check 脚本映射，输出 `docs/TEST-MAP.md`（含“无直接测试的模块”列表）；人工只写例外注释 | P2 |
| 模块地图/规模 | 无；`ARCHITECTURE.md` 手工维护且含历史段落 | `scripts/project_map.py`：按目录列出模块、LOC、入口、QML、android 源文件数，输出到 `docs/PROJECT-MAP.md` 的自动区块（`<!-- generated -->` 边界） | P2 |
| 打包/校验清单一致性 | `ROADMAP.md:125-127` 自认：`EXTRA_ASSETS` 与 `REQUIRED_BUNDLE_FILES` 靠人工维护，无源码树↔清单比对 | 集合比对脚本（`ROADMAP.md:127` 已有验收门槛设想），与 AI 上下文无关但属高频返工点 | 交给工具链/发布审计 |
| 决策记录索引 | 无 `docs/architecture/decisions/` | 新增手写 ADR 目录 + 自动校验编号/状态（见 10 号文档），不自动生成正文 | P3 |
| 根目录卫生/泄漏 | `workspace_audit.ps1:25-27`、`scripts/scan_leaks.py` 已有 | 保持；将 `scan_leaks.py`/`workspace_audit.ps1`/`check.py` 的用途与耗时写进 `QUALITY-GATES.md` | 已有 |

## 8. 缺少局部上下文说明的模块

实测（只读计数）：
- `link_downloader/` 顶层 123 个 `.py`、`next_ui/` 24 个 `.py`、`next_ui/qml/` 43 个 `.qml`；
- `android/src`、`android/compose` 共 23 个 Java/Kotlin 源文件；
- `scripts/` 21 个 `.py` 脚本；
- `tests/` 194 个 `test_*.py`。

全仓仅根 `AGENTS.md` 一个路径上下文文件（`git ls-files '*AGENTS*'` 只返回 `AGENTS.md`），`link_downloader/`、`tests/`、`android/` 无 README/AGENTS。高风险无局部说明区域：

1. `link_downloader/next_ui/controller.py` 与 `qml/`（`ARCHITECTURE.md:3` 称控制器约 7,700 行）：QML ↔ 控制器 ↔ 队列契约只散在 `ARCHITECTURE.md` 与历史 `ORCA-REQUESTS.md`/`bridge_contract.md`；
2. `worker.py`/`download_job.py`/`video_queue.py`/`pan_engine.py` 的进程与持久化边界（`ARCHITECTURE.md` 第 3–5 节有摘要，但无“改这里必须跑哪些测试”的指针）；
3. 站点适配器群（`bilibili*.py`、`douyin_*`、`kuaishou_*`、`xiaohongshu_*`、`x_*`、`instagram_*`、`youtube_*`、`domestic_*`）：新站点/修站点时无 checklist，SSRF 红线只在 `CONTRIBUTING.md:43` 与 `DEVELOPMENT-RULES.md:31`；
4. `tests/`：194 个模块无分组/标记说明，仅 `CONTRIBUTING.md:33-38` 提到 4 个核心模块与 2 个特殊约束；
5. `android/`：`android/README.md` 105 行但 A03–A10 历史占约 90 行，当前 A11 构建/检查命令在 `:57-72`，没有“改某模块跑哪条 `check_*`”的映射；
6. `scripts/`：`verify_portable.py`（1,433 行）、`build_portable.py`（1,007 行）、`publish_r2_mirror.py`（1,003 行）无入口说明文档，需读 docstring/`README.md:56-69`。

建议：不做每模块 README；只补 3 个目录级 `AGENTS.md`（`android/`、`link_downloader/`、`tests/`）+ 2 个生成型总览（`PROJECT-MAP.md`、`TEST-MAP.md`），并让 `ARCHITECTURE.md` 顶部保留“当前入口摘要、历史段落下移”的做法（该文件 `:3` 已做对了一半）。

## 9. 高频重复工作与需要重复定位的测试

| 重复工作 | 证据 | 建议承接 |
|---|---|---|
| 开工确认“现在是什么版本/哪些已发布” | 第 5、6 节；多源冲突 | `NEXT.md` 单一当前态 + `doc_state_check.py` |
| 每次改文档后核对链接/根目录/历史搬迁 | `AGENTS.md:5,8`；`workspace_audit.ps1` 已部分自动化 | 扩展 audit 覆盖范围；历史迁移模板 |
| 找“改这个文件要跑哪些测试” | 194 个 `test_*.py`；`DEVELOPMENT-RULES.md:26`；`CONTRIBUTING.md:30-38`；CI 仅固定子集 `ci.yml:48-91` | 生成 `TEST-MAP.md` + 在 `link_downloader/AGENTS.md` 给出“按层选测”表 |
| 记住测试环境前置条件 | `CONTRIBUTING.md:36-38`（`test_tray_coalesce` 独立进程、`parity127_fixtures/make_assets.py` 生成 `*.pem`）；`KNOWN-ISSUES.md:21`（`NO_PROXY=127.0.0.1,localhost`）；`DEVELOPMENT-RULES.md:28`（offscreen+字体）。静态检索：101 个测试文件含 `offscreen`/`QT_QPA_PLATFORM`，28 个含 `NO_PROXY` | 集中进 `tests/AGENTS.md` + `QUALITY-GATES.md`；可加包装脚本 `scripts/run_tests.py`（概念，不安装） |
| 迭代时重复读长历史文档 | 第 1.3 节 Top 15；`LINK-HANDOFF.md` 83 KB、`PROJECT-STATE.md` 37 KB | 历史归档 + 每文档摘要首屏 + `history/` 按需查 |
| 更新多处状态/打包清单 | `DEVELOPMENT-RULES.md:38`；`ROADMAP.md:125-127`；`docs/AGENT-TASKS.md`、`docs/NEXT.md`、`docs/PROJECT-STATE.md` 多处重复验收数字 | 单一状态源（`NEXT.md`）+ `release-notes/`；其他文档只引用不复制数字 |
| 手工整理“本轮改了哪些文件/证据在哪” | `DEVELOPMENT-RULES.md:19`；`NEXT.md` 为自由文本；`.tmp` 引用 32 处 | 统一交接模板（下节） |

## 10. 廉价模型与高级模型的分工建议

依据 `DEVELOPMENT-RULES.md:9-12`（高档仅难点、廉价批量并行、归属互斥）与当前实际（主控负责整合/最终合并，开发/测试 worker 使用 DeepSeek-V4.1 High，另有人类负责人决定产品方向），建议按“可判定性/影响面”而非任务大小分派：

| 任务类型 | 建议档位 | 条件/边界 |
|---|---|---|
| 文档清单/链接修复/归档迁移/状态标签修正 | 低成本模型（完成后跑 `workspace_audit.ps1` + `doc_state_check.py`） | 不改规则语义、不改产品结论；迁移历史必须整段搬运并核对引用 |
| 按已批准接口补单测/夹具/错误文案/重复性小修 | 低成本模型 | 范围单文件/单模块；先有可复现失败或验收条件；不得弱化断言；必须给出命令与输出 |
| 单站点离线夹具回归（响应样本已脱敏） | 低成本模型，但需人工/高级复核安全红线 | 禁止真实账号/真实网络；不得改 `public_network.py` 守卫语义 |
| 跨模块协议/队列/持久化/中断恢复/队列状态机 | 高级模型复核 | `ARCHITECTURE.md` 第 3–5 节契约、`controller.py`/队列/引擎边界；改动必须补集成/重启读回证据 |
| 安全边界（SSRF、凭据存储、日志脱敏、更新验签） | 必须高级模型 + 负责人复核 | `CONTRIBUTING.md:42-45`、`DEVELOPMENT-RULES.md:31` |
| 发布/打包/版本号/更新清单/R2/安装器 | 必须高级模型 + 负责人明确授权 | `DEVELOPMENT-RULES.md:36-37`；禁止模型自行发布 |
| Android 新功能/Keystore/MediaStore/FGS/Compose 架构 | 高级模型复核 | 当前 Android 为实验性；需真机/模拟器边界说明 |
| 根 `AGENTS.md`/规则/ADR/Skill 变更 | 负责人或主控批准 | 属于元规则，不能由批量 worker 自行改 |
| 评审/合并冲突裁决/最终验收 | 主控（高级） | 一次联合审查（`DEVELOPMENT-RULES.md:20`） |

原则落点：**低风险、可脚本验证、写范围单一** → 廉价；**跨接口、涉及数据/凭据/发布、不可逆或需要解释证据** → 高级复核。每条任务在交接里写明“不需要高级复核的理由”，否则默认复核。

## 11. 多模型协作的文件覆盖风险（实证）

事实：
- 主工作区当前存在其他会话的未提交修改：`M docs/NEXT.md`、`M docs/README.md`，未跟踪 `docs/plans/ANDROID-OSS-RESEARCH.md`；且 `git diff` 显示两份修改后的入口文档都链接到该未跟踪文件（`docs/NEXT.md:13`、`docs/README.md:7`）。若只提交其中一份或并行覆盖，`workspace_audit.ps1` 会报缺失链接或丢失进度。
- 同一仓库存在多个 worktree：`E:/link [main]`、`<USER_HOME>/orca/workspaces/link/dolphin [sonder123i/verify-release-package-install]`、`E:/luma-real-acceptance-20261223/settings-wt [sonder123i/settings-center-parity]`、`E:/luma-real-acceptance-20261223/ui-polish-wt [sonder123i/polish-queue-and-remaining-ui]`（`git worktree list`）。说明已有“独立工作区”实践，但主工作区仍被多个会话直接写入。
- 现有保护：
  - `DEVELOPMENT-RULES.md:10`“文件归属互斥，写范围不重叠”；`:39`“保留他人修改：有同名改动先比对，不覆盖”；
  - `docs/plans/ORCA-PLAN.md:157-165` 归属表（集成/媒体/网盘/数据/验证与构建），但没有列出 `docs/NEXT.md`、`docs/README.md`、`docs/AGENTS` 之外更多根规则/入口文档、`docs/AGENT-TASKS.md`、`docs/PROJECT-STATE.md`、`docs/plans/*` 的写入归属，也早于 `next_ui/` 当前结构；
  - `docs/AGENTS` 规则要求每次改动更新 `docs/NEXT.md`（`AGENTS.md:9`）——意味着**所有**会话都被制度要求写同一个文件，天然冲突。
- 风险等级：P2（当前仅文档级，已有比对习惯与 worktree 手段；但一旦并发覆盖，可能丢失交接信息或引入死链）。
- 建议：
  1. 根 `AGENTS.md` 或 `docs/OWNERSHIP.md`（或并入 `PROJECT-MAP.md`）给出**入口文件白名单归属**：`docs/NEXT.md`、`docs/README.md`、`AGENTS.md`、`README.md`、`docs/PROJECT-STATE.md`、`docs/MASTER-PLAN.md` 只允许主控/协调者或其明确委托者编辑；worker 只提交差异草稿到 Item/回复，或只改自己的 `docs/history/` 新文件；
  2. 有未提交修改时禁止在原工作区并行开工：开工脚本检查 `git status --porcelain` 中是否含他人文件（可用 `git worktree add` 隔离，或至少显式确认）；
  3. 未提交文件互相引用时，提交必须成组；`workspace_audit.ps1` 进入同一门禁。

## 12. 交接是否保留足够证据

优点（FACT）：
- `docs/NEXT.md` 每条带时间、提交号、包大小/SHA-256、命令与 exit code、验收计数、未验边界（`:3-15`），质量高于一般项目；`docs/history/OSS-AUDIT-2026-12-23.md`（117 行）有完整基线/范围/证据；`DEVELOPMENT-RULES.md:43` 定义统一状态词。
- 历史归档目录 `docs/history/` 已存在，命名含日期（`NEXT-R13-R18-2026-12-23.md`）。

不足（RISK）：
1. **机器可读性弱**：交接是 15 行超长自由文本，没有固定字段；机器无法直接判断“哪项已通过/哪项 BLOCKED/证据位置”。`NEXT.md:4-6` 单行含多个 SHA/计数/限定，人眼 diffs 困难。
2. **证据易失**：被 `gitignore` 的 `.tmp/`（`.gitignore:3`）与 `build/`（`:6`）被当作证据引用——`docs/NEXT.md`、`docs/LINK-HANDOFF.md`、`docs/KNOWN-ISSUES.md` 合计 32 处 `.tmp/`；`docs/README.md:18` 明确“本地快照、构建包和验收截图依赖本机文件”。换机器、清理或新 worktree 后无法复核，迫使重新跑测试。
3. **证据入口不明**：报告指向 `.tmp/.../report.md`，但没有“本轮证据根目录 + 文件清单 + SHA-256 前缀”；`build/` 下存在多个历史包（`NEXT.md:4` 仍引用 `build/business-closeout-63a0cff/` 与 `dist/`），难以自动区分当前/历史。
4. **不可验证项未结构化**：仅以自然语言写在长行里（`NEXT.md:7`），没有 `unverified/blocked` 列表，无法被脚本/仪表盘聚合。

建议（不新增大量文档）：延续 `NEXT.md` ≤15 行，但加一个 5–8 行固定的“证据表”字段（每项：状态词、命令/测试名、结果数、证据路径/哈希），或把证据索引写在 `release-notes/<version>.md` 的固定小节；证据本体若必须留在 `.tmp`，至少把脱敏摘要 JSON（不含账号/链接）复制进 `docs/history/` 或 `release-notes/`，由 `scan_leaks.py` 检查后再提交。

## 13. Findings 对照

| ID | 标题 | 类别 | 严重度 | 主要证据 | 状态 |
|---|---|---|---|---|---|
| AI-001 | 多个“当前状态”来源互相冲突且未标历史 | FACT/RISK | P1 | 第 5、6 节；`docs/NEXT.md:3` vs `docs/PROJECT-STATE.md:3`、`docs/MASTER-PLAN.md:3,33`、`ROADMAP.md:110`、`docs/LINK-HANDOFF.md:3-5` | verified |
| AI-002 | 上下文入口扇出到 38 链接，长历史混合文档未分层 | FACT | P2 | 第 1.3、3 节；`docs/README.md:11-15`、`docs/LINK-HANDOFF.md` 340 行、`docs/PROJECT-STATE.md` 162 行 | verified |
| AI-003 | 194 个测试模块缺测试映射，定位与门禁知识分散 | FACT | P2 | 第 9 节；`CONTRIBUTING.md:30-38`、`ci.yml:48-91`、无 `TEST-MAP` | verified |
| AI-004 | 状态多点手工同步规则 + 缺少自动一致性校验 | FACT/RISK | P2 | `DEVELOPMENT-RULES.md:38`；`workspace_audit.ps1:28-33` | verified |
| AI-005 | 多会话共享工作区存在入口文档覆盖风险 | RISK | P2 | `git status` 脏文件与未跟踪互链；`ORCA-PLAN.md:157-163`；`AGENTS.md:9` | partial（并发行为未实测，只读证据） |
| AI-006 | 交接证据依赖被忽略的 `.tmp`/`build`，可移植性不足 | FACT/RISK | P2 | `.gitignore:3,6`；32 处 `.tmp/`；`docs/README.md:18` | verified |
| AI-007 | `docs/NEXT.md` “15 行”被高密度长行绕过（15 行 3,638 B，单行最高 324 字符） | FACT | P3 | `docs/NEXT.md:4-6`；`DEVELOPMENT-RULES.md:19` | verified |
| AI-008 | 缺少模块/测试目录的局部上下文与 ADR | FACT | P2 | 第 8 节；`git ls-files '*AGENTS*'` 仅根文件；`ARCHITECTURE.md:3` | verified |
| AI-009 | 现有 Luma Skills 位于机器人主目录、与候选 8 个重叠且仓库内无说明 | FACT | P3 | `<BOT_HOME>\skills\`（6 个 luma-* + 3 个通用）；仓库无 `skills/` | verified（只读） |
| AI-010 | 根 `AGENTS.md` 缺文档优先级、架构入口与测试前置指针 | FACT | P3 | `AGENTS.md:3-9` vs `CONTRIBUTING.md:36-38`、`DEVELOPMENT-RULES.md:28` | verified |

## 14. 未验证 / 局限

- 未统计机器人主目录 Skills 的全部正文与历史变更（仅查看 frontmatter 与首段，路径见 AI-009）。
- “101 个测试含 offscreen/`QT_QPA_PLATFORM`、28 个含 `NO_PROXY`”为静态字符串检索计数，不代表这些测试已运行或必然需要对应环境。
- 未运行 `workspace_audit.ps1`/全量测试以验证当前工作区审计结果（只读审查规则允许，但为节省开销未执行；脚本行为通过读源码确认）。
- 其他执行者可能正在修改 `docs/NEXT.md`、`docs/README.md`；本报告基于 2026-12-24 审计时刻的 `git status` 与文件内容，之后可能变化。
- 文件覆盖风险为结构性风险（RISK），没有真实发生覆盖事故的日志证据。
