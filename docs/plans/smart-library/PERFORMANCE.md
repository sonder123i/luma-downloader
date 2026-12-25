# S01–S08 合成资源库性能基线与实测结果

日期：2026-12-25 · 环境：Windows 10/11 x64、CPython 3.12.16、SQLite 3.54.1（Python 内置）、`perf_counter` 计时（中位数取 5 次重复最小/中位）。所有数据为**合成离线数据**（无真实站点、无真实用户文件），文件正文不写入磁盘以隔离测试纯数据库与索引开销；查询结果封装（`ResourceQuery` → `Resource` 对象及批量 artifact/tag 映射）计入耗时。

原始 JSON 见 `build/smart-library/performance-results.json`（`SL_PERF_FULL=1` 运行 `tests/test_smart_contract_and_perf.py` 生成）。每次规模独立建库并在测后清理对应数据库文件（不碰其他目录）。

## 1. 最终实测结果（v4 schema，含独立 FTS5 trigram、触发器派生计数、部分索引）

| 指标 | 100 条 | 1,000 条 | 10,000 条 | 50,000 条 |
| --- | ---: | ---: | ---: | ---: |
| 空库首次打开并建 schema | 24.0 ms | 23.0 ms | 24.0 ms | 24.0 ms |
| 批量导入灌入（含派生回填+FTS rebuild） | 0.026 s | 0.316 s | 5.365 s | 47.41 s |
| 关闭后重新打开数据库 | 3.2 ms | 3.4 ms | 3.3 ms | 5.1 ms |
| 首页 60 条（按更新时间倒序）中位耗时 | **1.34 ms** | **1.42 ms** | **1.56 ms** | **9.90 ms** |
| 关键词检索（FTS5 trigram 短语）中位耗时 | **0.25 ms** | **0.79 ms** | **19.65 ms** | **156.3 ms** |
| 关键词 + 视频类型组合筛选中位耗时 | 0.17 ms | 0.36 ms | 17.16 ms | 125.3 ms |
| 「文件异常」状态筛选中位耗时 | 0.64 ms | 1.52 ms | 12.01 ms | 72.92 ms |
| 按体积降序排序中位耗时 | 1.47 ms | 1.68 ms | 1.60 ms | 12.04 ms |
| 按作品聚合取一页（60 个作品）中位耗时 | 0.70 ms | 0.90 ms | 13.35 ms | 85.69 ms |
| 1000 条大型合集下载前去重核对耗时 | 30.87 ms | 35.11 ms | 35.27 ms | 75.69 ms |
| SQLite 数据库文件大小（含 FTS 与索引） | — | — | 22.66 MB | 115.68 MB |

## 2. 优化前后对比与根因（如实记录调优过程）

首轮基准（v1 schema、无派生列、相关子查询 `EXISTS` 和逐行求和排序）在 50,000 条时实测首页 **618.8 ms**、关键词 LIKE 搜索 **1489 ms**、异常筛选 **616.9 ms**、体积排序 **1185.7 ms**、作品聚合 **1389.9 ms**。

优化动作与踩坑记录：

1. **分页与排序走部分索引**：将 `pub_count`、`total_size` 作为 `resources` 反规范化列并由触发器维护，查询条件用 `r.pub_count > 0` 代替 `EXISTS (SELECT 1 FROM artifacts ...)`，让 SQLite 直接走 `idx_res_pub_updated` / `idx_res_pub_size_desc` 部分索引并 LIMIT 60 短路。50,000 条下首页从 618.8 ms 降至 **9.90 ms**（提升约 62 倍），体积排序从 1185.7 ms 降至 **12.04 ms**（约 98 倍）。
2. **作品聚合消除 N+1 与全表 GROUP BY**：在 `works` 表维护 `item_count/max_dl/ok_count` 并建 `idx_works_maxdl` 索引，`group_by('work')` 直接按索引分页 `works`，整页封面只做一次批量查询，消除逐作品子循环。50,000 条下从 1389.9 ms 降至 **85.69 ms**（约 16 倍）。
3. **中文检索改为 FTS5 trigram**：短词（<3 字符）保留 `LIKE` 兜底，≥3 字符走 FTS5 trigram `MATCH`；实测 50,000 条下检索从 1489 ms 降至 **156.3 ms**。trigram 虚表使用**不带外部内容绑定的独立表** + `DELETE FROM ... WHERE rowid=OLD.rowid` 触发器，消除了外部内容表在部分删除时报 `SQL logic error` 的隐患。
4. **发现并修复触发器内 O(N²) 全表更新**：在压测中发现批量插入 10,000 条耗时数分钟卡死，根因有两处：
   - `UPDATE works SET ... WHERE work_id=(SELECT work_id FROM resources ...)` 中外层裸列 `work_id` 被 SQL 解析器绑定到内层子查询表的 `work_id`（`t.col=t.col` 恒真），导致**每插一条数据就更新整张 `works` 表全部行**。修复：所有触发器 UPDATE 均使用显式表别名（`UPDATE works AS w SET ... WHERE w.work_id=(SELECT r0.work_id FROM resources r0 WHERE r0.resource_id=NEW.resource_id)`）和独立子查询别名 `r0/rs`。
   - `ok_count` 触发器子查询 `JOIN ... WHERE file_state IN (...)` 被优化器以 `idx_art_state (file_state)` 为驱动索引全扫所有 `ok` 文件。修复：改为 `resources r CROSS JOIN artifacts a ON a.resource_id=r.resource_id WHERE r.work_id=w.work_id` 强制从当前作品小集合驱动；10,000 条 artifact 插入从 **14.35 s 降至 1.13 s**。`ok_count` 一致性经专门断言（插入后值=1）验证。
5. **灌入耗时说明**：上表 `bulkIngestSec` 为**同步逐行 INSERT 并同时维护全部触发器和 FTS 增量写入**的合成压力吞吐（50k 含每行触发器 + FTS 约 47s，即平均约 1000 行/秒）。真实业务中增量入库每次下载完成只有几条，耗时 <5 ms/条；大规模旧历史导入通过单事务分批写入进一步摊薄开销。UI 主线程不执行大规模文件扫描或磁盘遍历。
