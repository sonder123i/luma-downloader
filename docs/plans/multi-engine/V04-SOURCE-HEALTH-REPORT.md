# 微光下载器 · v0.4 来源健康度与内容生态补齐（H01～H06）报告

日期：2026-12-25 · 工作目录：`E:\link` · 未触碰 `dist/` 正式产物、未执行 Git 提交/推送、未复制无许可第三方插件、未访问未授权真实站点。

## 1. 阶段完成状态（严格区分离线 / 构建 / 未验证）

| 阶段 | 实现内容 | 验证结果 | 未验证范围 |
| --- | --- | --- | --- |
| **H01 来源健康度与脱敏诊断内核** | 新增 `link_downloader/source_health.py`：8 种健康状态、24 个别名、20 条静态恢复表、滑动窗口耗时、指数退避与 `retry_after` 冷却（拒绝负数/NaN）、停用再启用保留故障状态、`source_id` 脱敏收敛、中性错误（含 `source_disabled`）不计失败 | `tests/test_source_health.py` 离线通过；`tests/fixtures/contracts/source-health-v1.json` 22 用例通过 | 真实长时公网统计未测 |
| **H02 漫画多源安全辅助层与 8 组反例** | 新增 `link_downloader/comics/sources/safety.py`（纯自有实现）：`find_exact_chapter`、`verify_returned_chapter_id`、`check_catalog_completeness`、`select_page_variant`、`order_groups_and_chapters`、`verify_catalog_reorder_identity`、`build_image_headers`、`sniff_image_extension`、`enforce_allowed_host`（拒绝空 userinfo、非公网 IP/CGNAT/`ipv4_mapped`、非 443 端口、反斜杠、通配符前导/双点、空 allowlist） | `tests/test_comic_direct_contracts.py` 8/8 离线通过（覆盖 `C02-B`、`C04-C`、`C04-Z`、`C01-Z`、`C07-B`、`M05-C`、`M05-Z`、`M05-X`） | 国内三候选（包子/Copy4000/再漫画）未接真实站点（需许可与可达性确认） |
| **H03 多源聚合搜索与手动换源核对** | `SourceRegistry` 接入 `SourceHealthTracker`、`search_all`（隔离失败、冷却跳过并保留真实冷却错误码、`cancelled` 标记）、`validate_manual_source_switch`；`ComicBridge` 暴露 `sourceStatuses`（含健康快照）、`setSourceEnabled`、`resetSourceCooldown`、`switchSourceSafely`（忙时/未知源拦截，清空旧作品/选集/筛选/预览/错误并正确 emit 信号）并给 `searchOrOpen` 接入冷却与健康记录 | `test_source_health` + `test_comic_sources` + `test_comic_bridge` 离线通过（含 `switchSourceSafely` 实测） | 无新增真实在线来源（MangaDex 桌面基线沿用） |
| **H04 既有站点恢复诊断对齐** | `source_health.py` 新增 `classify_site_error`，覆盖 `bilibili`、`douyin`、`kuaishou`、`xiaohongshu`、`youtube`、`pan123`、`baidu`、`quark`、`mega`、`generic_http` 统一健康分类与中文恢复建议 | 离线单测通过 | 未改写既有 7700 行 `controller.py` 解析主流程 |
| **H05 双端契约与轻量 UI** | 新增纯 JVM `android/src/app/link/mobile/SourceHealth.java` 与 `android/tests/check_source_health.py`（共享 22 契约夹具）；Windows `ComicWorkspace.qml` 新增第 4 页签「来源状态」（文字徽章、成功/失败数、冷却倒计时、恢复提示、解除冷却与启停开关、空态提示与窄窗 `elide`/`wrapMode`） | `check_source_health.py` **PASS 83 checks (22 fixture cases)**；QML 离屏加载 `OK` | Android 隔离包未重新打包/未上设备运行；未将新页签接进 Android Compose |
| **H06 回归、审计与独立只读复核** | 独立只读复核发现 **1 P0 / 3 P1 / 多项 P2**（详见第 2 节），P0、全部 P1 与关键 P2 已修复并补回归测试 | Python 24/24 + JVM 83 checks + `scan_leaks.py` 0 issues + `workspace_audit.ps1` 0 issues | 真实浏览器/设备/站点与 `dist/` 发布仍待负责人授权 |

## 2. 独立只读复核修复闭环

- **P0（已修并加真实回归）**：`ComicBridge.switchSourceSafely` 误调不存在信号 `selectionChanged`，已改为 `selectionSummaryChanged`；同时修复 P1 发现的旧 `_book` / `_search_filter` / `_group_filter` / `_preview_text` / `_error_text` 未清空与 `errorChanged` 误拼写（改为 `errorTextChanged`），并加 `_busy` 与未知来源检查。
- **P1（全部已修）**：
  1. `source_health.py` 与 `SourceHealth.java` 对 `http_429` 的负数 / `NaN` `retryAfter` 统一回退到指数退避。
  2. `safety.py` 的 `enforce_allowed_host` 修复空 userinfo（`https://@host/`）、非公网 IP / CGNAT `100.64.0.1` / `0.0.0.0` / `::` / `ipv4_mapped`、通配符前导/双点、非 443 端口、反斜杠/CRLF、空 allowlist fail-open。
- **P2（关键项已修）**：`safety.py` 清洗 `None`/空白 ID、重复 ID 与 `declared_total<=0` 分页上限、禁 `str` 传入 `select_page_variant`、加固 `Referer`；`source_health.py` / `SourceHealth.java` 将 `source_disabled` 列入中性码、脱敏 `source_id`、停用再启用保留原故障/冷却；`base.py` `search_all` 保留真实冷却错误码与 `cancelled` 标记；`ComicWorkspace.qml` 补空态、窄窗 `elide`/`wrapMode`、`sourceStatusList.width` 与 `schema_changed`/`degraded` 边框；`check_source_health.py` 清未使用 import。
- **明确遗留（低影响）**：`ComicBridge.refreshCatalog` 后续可补健康冷却接入；`ComicWorkspace.qml` 冷却倒计时暂未加自动刷新 `Timer`（可手动刷新或重进页签）；Android Compose 尚未展示「来源状态」页签；未接真实国内漫画源（需合规许可与可达性确认）。

## 3. 待用户授权的外部事项（集中汇总）

1. 完成 R01 + v0.3 + v0.4 的 **Git 里程碑提交**（目前工作树含多轮未提交改动，未执行提交/推送）。
2. 按 [R01 报告](../release-r01/REPORT.md) 第 9 节完成 Android 设备验收、公开 B 站/HTTPS 文件抽测、隔离浏览器 profile 加载 `extension/` v0.2.0、安装 Inno Setup 6、正式签名与是否覆盖 `dist/`。
3. 如后续要接入国内真实漫画源（包子/Copy4000/再漫画）或其他新站点，请先确认许可与网络可达性目标。
