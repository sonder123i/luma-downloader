# 微光下载器 · S01～S08 智能资源管理与自动化功能规格

版本：v1（2026-12-25） · 适用平台：Windows（PySide6/QML）、Android（Kotlin/JVM/Compose）

本文规定统一资源身份、资源库、智能去重与补下、文件命名与整理、订阅中心、漫画书架、下载方案、自动化规则及双端共享契约。实现位于独立包 `link_downloader/smartlib/`，Windows 通过 `next_ui/smart_bridge.py` 与 `SmartWorkspace.qml` 提供产品界面，Android 通过 `SmartLibraryIndex.java` 与 `SmartLibrary*` Kotlin 文件提供纯 JVM 决策与 Compose 界面。

## 1. 设计原则与存储边界

- **独立新库，绝不改旧库表结构**：统一资源库存储在应用私有目录下的独立 SQLite 文件 `smart_library.sqlite3`（WAL 模式、`PRAGMA foreign_keys=ON`、`user_version` 由 1 升至 4）。旧版 `history.sqlite3`（`user_version=2`）、`subscriptions.json`、`comic-history.json`、`linkGeneralPrefs`、`linkComicPrefs` 全部保留原格式。旧测试对 `history.sqlite3` 精确表集合与 `sqlite_master` 哈希的断言不受影响。
- **资源、任务、文件、回执四层分离**：资源身份不依赖文件名、标题或带签名/令牌的临时 URL；任务（Queue/Job）可指向多个版本文件；文件可重定位或产生多个画质/格式版本；回执（`receipts` 表或 M01 `receiptToken`）证明某次已验证产出。
- **数据安全底线**：从资源库移出记录、取消订阅、删除下载任务、删除自动化规则，均**绝不删除用户磁盘文件**。所有移动、批量改名必须先预览、经显式 `confirmed=True` 确认后执行；不提供自动覆盖。
- **确定性实现**：去重、身份、路径、规则均用确定性哈希、白名单解析和 SQLite 事务实现，不引入大模型调用或任意脚本执行平台。

## 2. 统一资源模型与身份契约（S01 / S13.4）

### 2.1 逻辑层级

```
Work（作品/系列/合集）
 ├─ Resource（资源项：某一集分P、某一话漫画、某张图/图集、某单曲、某文件）
 │   ├─ Artifact（成品版本：不同画质、编码、容器、语言、CBZ/EPUB 成品，各带验证戳与文件状态）
 │   ├─ Attachment（附件：字幕、封面、弹幕、NFO 等，按 kind+label+locator 区分）
 │   ├─ tags / favorite / subscription_id / last_opened_at
 │   └─ task_links + receipts（关联原任务 ID 与完成回执）
 └─ 漫画章节覆盖（comic_catalogs.chapters_json、epub_volumes.chapter_keys_json）
```

### 2.2 身份计算（双端逐字节一致）

- 账号分区 `accountScope`：为空表示公开/匿名；非空时截断或哈希为不透明分区标签。私有资源绝不跨 `accountScope` 匹配。
- 作品主键：`workKey` = 站点规范作品 ID（如 B 站 `BV1…`）、漫画 `workId`、或 `url:` + SHA-256(规范 URL 去凭据/易变参数后) 前 40 位。
- `itemKey`：视频分 P 为 `p:{part}`；漫画章节为 `ch:{groupId}/{chapterId}`；独立单条为 `main` 或 `item:{id}`。
- 计算算法（Python 与 Java 共用 `smart-library-v1` 夹具验证）：
  - 规范化 JSON 数组（UTF-8，无空格分隔，`ensure_ascii=False`）：
  - `workId = sha256("luma-smartlib-v1\0" + json(["work", sourceId, accountScope, workKey]))`
  - `resourceId = sha256("luma-smartlib-v1\0" + json(["res", sourceId, accountScope, workKey, itemKey, contentType]))`
- 标题改名、`spm_id_from`/`vd_source` 等跟踪参数、`token`/`sign`/`expires` 等临时签名参数变化、目录倒序，均不改变 `resourceId`。
- 漫画章节以 `(sourceId, workId, groupId, chapterId)` 为稳定键；`groupId` 不同（正篇 vs 番外）、语言不同、版本不同的同名章节绝不合并。

### 2.3 资源类型与分类

`contentType` ∈ `{video, audio, image, comic, pan, file}`（内部查询也支持 `gallery`）。资源库分类筛选：`all, recent, opened, favorite, video, audio, image, comic, pan, file, issues, tag, subscription, author, source`。列表只展示拥有 `published=1` 成品的资源；临时文件（`.part/.tmp/.crdownload/.download`）和未发布暂存文件永不进入已完成资源库。

### 2.4 文件状态机（13 种）

`unchecked`（尚未检查）、`ok`（正常）、`moved`（按设备号+inode 在同目录有限扫描 ≤2048 项/16 子目录内确认移动，或按 SHA-256 验证）、`missing`（原目录可访问且路径不存在）、`volume_offline`（驱动器根/挂载锚点不可达）、`dir_inaccessible`（EIO/ESTALE/UNC/目录异常）、`permission_denied`（EACCES/EPERM）、`uri_revoked`（Android SAF/MediaStore 授权失效或读取失败）、`content_changed`（size/mtime/file_id 与完成戳不符）、`hash_mismatch`（重算 SHA-256 不一致，有缓存 `(size, mtime_ns)` 防重复哈希）、`suspect_corrupt`、`missing_attachment`（`missing_attachments > 0` 提示）、`incomplete`。

底线：存储未连接、目录不可达、权限失效或 URI 不可读，一律不得判为「文件已删除」，保持待确认/不可用状态并提供重新检查或重新定位入口。

## 3. 旧历史只读迁移（S01 6.3）

- `import_history_store(history_db_path, target_store, batch_size=500, fail_after=None)` 用 SQLite URI `mode=ro` + `PRAGMA query_only=ON` 只读打开旧 `history.sqlite3`（兼容 v1/v2 schema）。
- 游标：`completed_files.completed_at` + `rowid`，与导入数据在同一目标库事务内写入 `migrations` 表；批次提交原子，中断重启后从游标继续，重复执行幂等不产生重复资源（`UNIQUE(work_id,item_key,content_type)` 与 locator 唯一约束兜底）。
- 只导入磁盘上实际存在、非临时文件且归属一致的 `completed_files` 记录；失败、未完成、文件已不存在的记录不进入已完成资源列表，但旧库行原样保留、绝不删除。
- 目标库自身 schema 升级使用单个 `BEGIN IMMEDIATE` 事务：先建基础表 → `ALTER TABLE` 补列 → 重建触发器/索引 → 回填派生计数（`pub_count/total_size/issue_count/item_count/max_dl/ok_count`）→ 重建独立 FTS5 trigram 表 → 更新 `user_version`，任何异常整体 `ROLLBACK`。

## 4. 智能去重、核对与补下（S02）

### 4.1 匹配层级

1. 来源稳定资源 ID（`sourceId + accountScope + workKey + itemKey + contentType`）。
2. 稳定作品与分集/章节身份（`chapterId`/`part`）。
3. 章节覆盖与页身份（漫画 coverage chapter keys，页身份已验证才允许局部补页）。
4. 用户明确确认的历史关联（`user_links`）。
5. 经验证的文件内容 SHA-256 摘要。
6. 文件大小与元数据（仅辅助，不单独自动判重）。
7. 标题/文件名相似性：仅返回 `hint` 提示，**绝不**作为自动已下载或合并依据。

候选状态枚举：`downloaded_ok`、`not_downloaded`、`downloading`、`needs_check`（含未校验、存储暂不可达、权限失效）、`file_missing`、`file_corrupt`、`can_upgrade`、`missing_attachments`、`unknown`。
只有 `not_downloaded`、`file_missing`、`file_corrupt` 默认进入建议下载集合；`needs_check` 与 `unknown` 不会被自动当作已完成也不会静默自动勾选。`can_upgrade` 和 `missing_attachments` 由用户显式选择批量模式触发。

### 4.2 选择一致性与批量模式

- 批量模式：`only_undownloaded`（仅未下载）、`missing_and_corrupt`（仅缺失/损坏）、`only_upgrade`（仅画质升级）、`only_attachments`（仅补附件）、`keep_selection`（保留现有）、`redownload_all`（全部重下）。
- 筛选（关键词或状态）只改变可见行，绝不改变勾选集合；明确报告 `hiddenSelectedCount` 与隐藏已选 ID；「清空选择」后保持 0，绝不自动补回首项；所有批量改选保存 `undoSelection` 支持撤销。

### 4.3 补下、质量升级与队列幂等

- 补附件仅下载缺失附件种类，保护已有主成品。
- 质量升级始终写入新文件（`conflict=rename`），旧版本保留至新版本校验通过且由用户决定是否清理；不覆盖原文件。
- 局部补页要求 `page_identities_verified=True` 且仅补缺失页；否则自动切换为整话完整重下并提示原因，不覆盖原成品。
- 队列幂等通过持久 `queue_claims(claim_key PRIMARY KEY, task_id, owner, state, resource_id, created_at, updated_at)` 原子预留实现：`try_claim`（`INSERT ... ON CONFLICT`）在任何业务 `enqueue` 之前执行；`commit_claim` 绑定任务 ID；`reconcile_claims` 在重启后对照持久队列：pending/running → 保持 active，failed/cancelled/已移除 → 释放为 released，预留超时未落任务 → 释放，避免永久卡死。

## 5. 命名模板、路径安全与批量整理（S03）

### 5.1 有限模板语法

- 支持 `{字段}`、`{字段:03}`（仅序号/分集补零宽度 1–4）、`{下载日期:YYYY-MM}`（仅日期字段）和 `{字段|回退文本}`（简单字面量回退）。
- 有限字段（支持中文及英文别名）：标题、作者、作品名、合集、分集、章节名、序号、来源、发布日期、下载日期、画质、分辨率、音质、语言、格式、资源ID、扩展名。
- 禁止：属性访问、索引、`!r` 转换、嵌套花括号 `{a|{b}}`、未知字段、绝对路径开头、反斜杠目录、盘符、`..` 或 `.` 目录跳转段、控制字符。绝不执行 Python/Shell/JS。
- **关键安全不变量**：字段值中的 `/`、`\`、`／`、`＼` 在拼接时一律替换为 `_`，只有模板字面量中的 `/` 才代表目录层级；字段值里的 `..` 无法构成目录逃逸。
- 文件名段清洗：非法字符替换 `_`、去尾部点/空格、UTF-16 长度预算（单段 ≤110，总路径 ≤230 字符）、Windows 保留设备名（含 `CONIN$`、`COM¹` 等）前缀 `_`；剥离 `.exe/.bat/.cmd/.ps1` 等可执行尾缀，合并重复目标扩展名（`视频.mp4` + `mp4` 不变成 `.mp4.mp4`）。
- 路径计划器 `plan_relative` 与 `plan_output` 为预览与执行**唯一共用入口**；`plan_output` 额外拒绝越过 `base_dir.resolve()` 的目标和路径链中的符号链接/目录联接点（junction），冲突策略只允许 `rename` 或 `skip`。

### 5.2 自动分类与批量整理

- 分类模式：`none`（默认，不改变既有目录结构）、`type`、`source`、`author`、`work`、`month`、`custom`；仅用户显式开启后应用到后续任务。
- `preview_organize` 输出完整操作清单（源路径、目标路径、是否冲突改名、是否跨卷、缺失字段、警告、跳过原因），不动磁盘。
- `execute_organize(confirmed=True)` 先把操作计划写入 `organize_runs` 再逐项执行并逐条持久化进度；同卷 `os.rename`（遇到目标存在直接抛错跳过，绝不覆盖）；跨卷先复制到 `.smartlib-move-*.part` 临时文件并核对大小与 SHA-256，再重命名落盘并二次校验后才删除源文件。
- `undo_organize(confirmed=True)` 逆序撤销：原位置已有新文件（哪怕同名）时拒绝覆盖；当前目标文件已被外部修改（大小或 SHA-256 改变）时拒绝盲目撤销并保留现场；索引随撤销同步更新。

## 6. 统一订阅中心（S04）

- 保留旧 `Subscriptions`（`subscriptions.py`）继续服务原设置入口；新增 `SubscriptionCenter`（表 `subscriptions_v2`）支持漫画作品和扩展策略，能力声明由 `source_capability(url)` 给出：已验证支持 B 站空间/公开合集/公开收藏夹/分 P、抖音公开合集/剧集、漫画作品；未验证通用 URL 明确返回 `supported=False` 并提示限制。
- 首次策略：`future_only`（默认，仅建基线不下载历史）、`import_choose`（导入现有条目到 pending，等用户手动勾选，绝不自动下载）、`include_existing`（含现有并按明确配额分批）。首次完整读取失败（网络错误、授权失败、分页不完整）**不提交基线**，进入退避。
- 增量与异常保护：
  - 按稳定业务键集合差集识别新增，目录倒序、乱序或标题改名不产生新条目。
  - 单次空响应返回 `empty_suspect` 并完整保留历史 `seen` 与基线；只有用户显式确认空列表或初始即为空目录时处理，且即便确认空也不清空旧 `seen`（防止来源恢复后数百历史被误判为新内容重下）。
  - 分页未完整（`pageComplete=False`）时不推进 seen/不提交更新基线。
- 自动下载门槛：仅当用户明确 `confirm_auto=True` 且开启 `action_mode='auto'` 时执行；受每轮 `batch_limit`、每日 `daily_limit`（按本地日重置）、Wi-Fi（`wifi_only`）、时段窗口（支持跨午夜）、最低磁盘空间与全局暂停约束。
- 暂停/恢复递增 `epoch`：迟到的旧轮次回调（`epoch` 不匹配）标记为 `stale_ignored` 仅记录不自动入队；`enabled=False` 的订阅即使收到迟到的检查结果也只更新 pending 列表，绝不自动下载（用户手动勾选 pending 下载除外）。退避：网络错误 300s 起、限流 1800s 起，指数翻倍上限 ×32。取消订阅不删除历史文件与资源。

## 7. 漫画书架与追更（S05）

- 书架卡片展示封面、标题、作者、来源、已下载章节数/已知目录数（区分目录完整性与仅从回执统计）、最新章节、更新状态、待补数量、文件异常数、最近更新、收藏与追更状态；筛选支持全部/收藏/正在追更/有更新/已完结/本地导入/文件异常/最近打开。
- 阅读进度严格区分于最近打开：只有外部阅读器提供 `verified_receipt=True` 回执才写入 `reading_progress_json`；否则返回 `receiptAvailable=False`，UI 明示无阅读进度回执，绝不编造读到第几页。
- 章节动作：`missing_only`（默认仅补缺失与损坏章节）、`selected`（勾选补未完成）、`range`（范围补未下载）、`redownload`（用户显式重下指定章节且仍用不覆盖冲突策略）。目录增量更新按章节 key 合并，目录暂时缺章或截断时不丢已记录章节。
- EPUB 合卷更新：`volume_info` 返回每个合卷覆盖的章节清单及未覆盖章节；`plan_epub_update` 支持 `append_volume`（只收录未进入任何合卷的新增话）与 `rebuild_volume`（输出全新候选路径）。`finalize_epub_candidate` 先用 `verify_epub` 完整校验，校验失败不碰原文件；`replace=False` 时保留原合卷与新卷并存；`replace=True` 还需 `confirmed=True`，先重命名原文件为 `.bak-<ts>` 再移动新文件到位，失败自动回滚备份。

## 8. 下载方案预设（S06）

- 8 个内置方案与真实业务能力对齐：视频收藏、手机观看、音频提取（原音轨）、图集收藏、漫画收藏（CBZ 单话）、电子书（EPUB 合卷 + 阅读方向）、通用文件（摘要校验）、批量归档（跳过已完成）。
- 自定义 CRUD、复制、重命名、删除、设默认、按来源/类型指定、临时覆盖。参数经 `sanitize_params` 与 `validate_params` 校验白名单值域。
- 优先级解析 `resolve`：用户本次明确选择 `user_choice` > 任务覆盖 `task_override` > 订阅/规则指定 `context_preset` > 资源类型默认 `type_default` > 系统默认 `system`。
- 能力核对 `check_capability`：如 `qualityMode='height_limit'` 要求上限 `maxHeight`，仅当所有可用流都高于上限才判定需要回退；`allowFallback=False`（默认）直接返回不可用原因，不静默改变画质/音频模式/格式；只有预先允许 `allowFallback=True` 才记录明确降级动作。
- 导入导出 `schema='luma-smartlib-presets', version=1`：导出剔除 `saveDir`、Cookie、Token、凭据头与提取码；`preview_import` 给出 add/unchanged/conflict_new_copy 差异预览；`apply_import(confirmed=False)` 直接拒绝执行，冲突默认保留原方案并新建副本。

## 9. 自动化规则系统（S07）

- 规则 = 触发器 `trigger` + 条件列表 `conditions`（全部 AND）+ 动作列表 `actions` + 限额 `limits`。规则默认 `enabled=False`；全局自动化开关 `global_enabled` 默认 `False`；急停 `global_paused` 同时停发内部因果事件并阻止派发。
- 触发器白名单：`manual, subscription_updated, chapter_discovered, task_created, download_succeeded, download_failed, file_verified, scheduled_time, network_restored, resource_check`。
- 条件白名单：来源、作者、作品关键词、资源类型、文件扩展名、标题包含/排除、大小上下限、画质上下限、已下载状态、收藏状态、网络类型、时间窗、剩余磁盘空间、当日预算。**未知条件一律保守判为不通过（False）**。
- 动作白名单：应用下载方案、入队（带去重与因果标记）、调整优先级、添加标签、加入收藏、使用分类目录、标记待处理、软件内部通知、预算内重试、暂停任务。**禁止** Shell/脚本/外部命令、删除文件、覆盖已有成品、自动执行下载的程序、上传个人文件、发送外部邮件或调用付费业务（保存时直接拒绝 `validate_rule`）。
- 可解释与试运行：`describe` 生成中文「当/如果/那么/安全限制」摘要；`test_run_rule` 以 `dry_run=True` 运行，返回逐条件命中 trace、命中/未命中原因、拟执行动作、预计保存目录与停止方式，且不写 `processed_events`、不产生任何真实副作用。
- 防失控：
  - 持久事件唯一键 `{rule_id}:{event_id}` 写入 `processed_events`，同一事件重复投递或应用重启后重放均被去重。
  - 因果链元数据 `originRuleId` / `causalChain` / `depth` 随入队副作用传播；动作派生的 `task_created`、`download_succeeded`、`file_verified` 事件不重新触发本规则或因果链中已有规则（防 A→B→A 循环），且受 `maxDepth`（上限 5）与全局深度上限 5 约束。
  - 单规则每日 `dailyDownloadCap`、全局每日 `globalDailyCap`、单次处理条目上限 `maxItemsPerRun`、有限重试次数 `maxRetries` 与指数延迟；队列层再叠加 `queue_claims` 与同一资源锁。

## 10. 双端共享与界面集成（S08）

- **共享契约夹具**：`tests/fixtures/contracts/smart-library-v1.json`（资源身份 5 例、URL 身份 3 例、模板与相对路径 5 例、非法模板 6 例、自动化条件 7 例）由 Python 引擎计算期望值。Java 侧 `SmartLibraryContract` 独立实现并在纯 JDK（无 `org.json`/Android 依赖）下运行 87 项断言；Python 侧 `test_smart_contract_and_perf.py` 直接对照同一 JSON，另在测试中拉起 `javac/java` 对拍。Android 本地索引 `SmartLibraryIndex.java` 同样用共享身份算法实现资源去重、队列 claim、订阅基线与规则事件去重，并在 JVM 中验证落盘重启一致性。
- **Windows 集成**：
  - `SmartBridge`（`smart_bridge.py`，上下文属性 `smart`，或 `ctrl.smartBridge`）管理单个 `SmartRuntime`。
  - 顶栏新增「资源库」路由 `library`（`SmartWorkspace.qml`），含 7 个子视图：资源库、智能补下、批量整理、漫画书架、订阅中心、下载方案、自动化。
  - 原 `history` 路由与 `TimeFilmArchive` 保持不变（不占用 `Ctrl+1..4` 快捷键），两处界面通过「旧历史时间轴 →」「统一资源库 →」按钮双向跳转；原 `Subscriptions`、`HistoryStore`、`ComicBridge` 与 `DownloadBridge` 继续正常运行，由 SmartBridge 增量观察完成事件自动入库。
- **Android 集成**：
  - `MainTab.SMART_LIBRARY` 加入 `LinkViewModel.kt`（标签状态以 `tabName` 持久化到 `SavedStateHandle`，旋转/进程恢复后保持），`MainActivity.kt` 顶栏「资源库」入口进入 `SmartLibraryScreen(controller = smartLibVm)`。
  - `SmartLibraryAndroidBridge` 只读汇聚 `linkComicPrefs` 回执（Unit Separator 分隔格式）、`linkGeneralPrefs` 与 `general-transfers/<id>/task.properties` 已完成记录、`linkTransfers` 非加密完成项（绝不触碰 `.sealed`/`.plan` 密文）以及 MediaStore 中 `Download/LumaFiles/`、`Download/LumaComics/`、`Download/Link/` 的非暂存已发布文件，按 URI 去重入库；SAF 文件授权失效或不可读时标记 `uri_revoked`/`permission_denied`，移出列表不删除 MediaStore 原文件。
  - Compose UI 采用移动端单栏 + 顶部 Tab + FilterChip LazyRow + 网格/列表切换 + 详情底部弹窗 + 批量选择操作条 + 内部 BackHandler（先关详情、再清选择、再清搜索），支持深浅色与大字体，内置 SAF `OpenDocument` 重新定位入口；后台精确闹钟不作为承诺（界面如实提示系统节电调度限制）。
