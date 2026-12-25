# S01–S08 数据迁移与兼容性说明

## 1. 数据库与文件清单

| 存储 | 位置 | 本轮是否改动旧结构 | 说明 |
| --- | --- | --- | --- |
| 旧历史库 | `<data_dir>/history.sqlite3`（`user_version=2`） | **否**，仅以 `mode=ro` 读取 | 原 `histories/task_bindings/completed_files/library_works/library_versions` 表结构与数据完全不动 |
| 新统一资源库 | `<data_dir>/smart_library.sqlite3`（`user_version=4`） | 新建独立库 | 包含 works/resources/artifacts/attachments/tags/task_links/receipts/subscriptions_v2/presets/automation_rules/epub_volumes/queue_claims/processed_events/event_log/organize_runs 等表与独立 FTS5 trigram 虚表 |
| 旧订阅 JSON | `<data_dir>/subscriptions.json`（`version=1`） | **否** | 旧 `Subscriptions` 类继续读写；新 `SubscriptionCenter.import_legacy_feeds()` 可只读导入为默认不自动开启的旧基线记录 |
| 旧订阅/自动化配置 | `<data_dir>/smart_library_settings.json` | 新建独立小文件 | 模板、分类开关、自动化总开关、订阅暂停开关，默认关闭自动化 |
| 漫画历史 | `comic-history.json` 与 `linkComicPrefs` | **否**，只读 | 依据 `receiptToken` 与 `products` 文件存在性导入；同一章节与合订本覆盖记录到 `epub_volumes` |
| 通用文件记录 | `<data_dir>/general_downloads/tasks.json` 与 Android `linkGeneralPrefs`/`task.properties` | **否**，只读 | 只导入 `status=completed` 且成品文件非临时后缀且存在的记录 |
| Android 本地索引 | `filesDir/smart-library/smart-index.json` | 新建 | 由 `SmartLibraryIndex.java` 原子写入（tmp→fsync→bak→rename）；损坏时安全忽略，绝不删除用户文件 |

## 2. 旧历史导入算法与幂等性

`link_downloader.smartlib.ingest.import_history_store(legacy_db, store, batch_size=500, fail_after=None, migration_name="legacy_history_v2")`：

1. 只读连接：`sqlite3.connect(Path.resolve().as_uri() + "?mode=ro", uri=True)` 并设 `PRAGMA query_only=ON`，打开失败或 schema 缺少核心列直接返回 `done=False` 并说明原因，绝不尝试修复或改写旧库。
2. 增量游标：游标是 JSON `[completed_at, rowid]`（兼容旧 v1 无游标状态从空字符串起扫）。每批在目标库 **一个 `BEGIN IMMEDIATE` 事务**内同时写入 `works/resources/artifacts/receipts/task_links` 与 `migrations.cursor`。
3. 断点恢复与幂等：
   - 模拟进程在提交若干批次后被强制终止（`fail_after=N` 抛 `InterruptedError`），已提交批次的游标与资源一致落盘；重新打开新 `SmartLibraryStore` 连接调用同一函数从游标继续。
   - 全量完成后再次执行返回 `imported=0`，`resources` 行数与 `resource_id` 集合不变（`UNIQUE(work_id,item_key,content_type)`、稳定 UUID/哈希 `artifact_id` 和 `locator UNIQUE` 兜底）。
4. 有效成品过滤：导入前逐条 `lstat` 检查绝对路径、非符号链接、普通文件、`st_size > 0` 且非 `.part/.tmp/.crdownload` 等临时后缀。文件已丢失的旧完成记录保留在旧库不动，但不标入新库已完成资源列表。
5. 可回退性：新库独立于旧库，若新库文件损坏或需回退，关闭 `SmartLibraryStore` 后重命名/删除 `smart_library.sqlite3` 再重建即可，旧历史、原下载队列和用户媒体文件不受影响。

## 3. 新库自身 Schema 迁移（user_version 1 → 4）

- v1 → v2：新增触发器维护的派生列 `resources.pub_count, total_size` 与 `works.item_count, max_dl`，支持有序索引分页。
- v2 → v3：新增 `resources.issue_count` 及索引 `idx_res_issues`（加速「文件异常」分类）。
- v3 → v4：修复 `subscriptions_v2.epoch` 列、触发器显式表别名（消除 `WHERE work_id=(SELECT work_id ...)` 被绑定为内表列导致的全表更新），并将 FTS5 改为**不带 `content=` 绑定的独立虚表**（删除时用 `DELETE FROM resources_fts WHERE rowid=OLD.rowid`，彻底避免外部内容表删除时报 `SQL logic error`）。
- `_open()` 在一个 `BEGIN IMMEDIATE` 事务内依次执行：建缺失基础表 → `_ensure_added_columns`（幂等 `ALTER TABLE`）→ 删除旧触发器并执行 `SCHEMA_SQL` 建当前触发器/索引/FTS → `_backfill_derived`（一次性回填派生计数并重建 FTS 内容）→ 设置 `PRAGMA user_version=4` → `COMMIT`。任何步骤抛错执行 `ROLLBACK`，库文件保持迁移前版本与内容完整。`test_smart_s01_s03.SchemaUpgradeTests` 使用合成 v1 库验证升级后数据、搜索、删除与触发器计数正确。

## 4. 功能开关与回退边界

- 关闭统一资源库或卸载新代码后，旧 `HistoryStore`、旧 `Subscriptions`、`VideoQueue`、`ComicBridge`、`DownloadManager` 全部按原逻辑工作（在 178 项原有业务回归中实测验证）。
- 新库默认不做后台全盘文件扫描、不在启动时对历史媒体重算 SHA-256；文件检查仅在用户点击「检查文件状态」或单资源操作时按 `limit<=5000` 分页/限量执行，可用 `recheck_files` 的 `cancel` 回调取消。
