# 当前 Luma Downloader · 微光下载器（2026-12-25）

- **产物与工作树安全**：`dist/` 未覆盖/未重签/未提交 Git（zip `eee96a85…`、exe `9d143501…`、release APK `4165bb16…` 未变）；未执行 reset/clean/commit/push；旧 `history.sqlite3` 只读兼容。
- **R01 收尾基线（保持 C 暂缓发行）**：详见 [R01 报告](plans/release-r01/REPORT.md)。工程侧 P0/P1 清零；候选便携包 `build/release-r01/portable/LumaDownloader-0.1.0-win64-portable.zip`（`9327dcac…`）与 Android 隔离包 `build/release-r01/android/Link-r01-isolated-Debug.apk`（`087da3be…`）已就绪；安装器缺 Inno Setup 6。
- **v0.3 浏览器助手与 P2 收口（已完成+独立复核）**：扩展 `v0.2.0`（`contextMenus` 三入口、角标、`169.254.*`/`100.64.0.0/10`/`[::ffff:*]` 拦截，见 [WINDOWS-EXTENSION.md](WINDOWS-EXTENSION.md)）；`smartlib/store.py` 统一锁、`recheck_files` 锁外 I/O+修 `stamp_size`+乐观锁、`prune_event_log`、`organizer.reconcile_incomplete_runs` 只读崩溃对账。
- **v0.4 来源健康度与内容生态补齐（H01～H06 已完成+独立复核）**：详见 [V04 报告](plans/multi-engine/V04-SOURCE-HEALTH-REPORT.md)。
  - 新增 `source_health.py` 与纯 JVM `SourceHealth.java`（共享 `source-health-v1.json` 22 用例，覆盖 10 大站点家族错误分类、退避冷却、脱敏汇总）。
  - 新增 `comics/sources/safety.py` 与 `test_comic_direct_contracts.py`（落地 `DIRECT-SOURCES.md` 8 组反例）；`SourceRegistry.search_all` 与 `ComicBridge.switchSourceSafely`（隔离失败、禁自动换源、清旧确认）；`ComicWorkspace.qml` 新增第 4 页签「来源状态」。
  - 独立只读复核发现 **1 P0 / 3 P1 / 多项 P2**（`switchSourceSafely` 信号崩溃与未清旧 `_book`、双端 `retryAfter` 负数/NaN 差异、`enforce_allowed_host` 多处绕过等），已全部修复并补回归。
- **本轮验证通过（离线/构建级）**：`test_source_health` + `test_comic_direct_contracts` + `test_comic_sources` + `test_comic_bridge` 24/24；`check_source_health.py` 83 checks (22 fixtures)；QML 离屏加载 OK；`scan_leaks.py` 0 issues；`workspace_audit.ps1` 0 issues。
- **未验证（待授权）**：Android 设备/SAF/Compose 集成运行；真实 B 站合集/HTTPS 文件公网抽测；真实浏览器隔离 profile 加载扩展 v0.2.0；国内真实漫画源许可与接入；Inno Setup 6 安装器；正式签名、版本号、Git 里程碑提交与是否覆盖 `dist/`。
- **下一步**：① 优先完成 Git 里程碑提交与 R01+v0.3+v0.4 外部验收/发版决策；② 下一开发主线建议为 **v0.5 零云端双端局域网协作（互传与任务接力）** 或按需接入获许可真实新来源。
