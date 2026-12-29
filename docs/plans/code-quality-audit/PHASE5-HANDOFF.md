# 第五阶段交接 · 架构重构与长期技术债治理（D01、D02）

- 更新时间：2026-12-29
- 阶段状态：**离线通过（含 Android 全量 Debug Kotlin + Java 编译通过）**
- 工作树基线：保留第一至第四阶段全部未提交改动，未执行提交、推送或发布。

## 1. 本阶段完成范围

### 1.1 D02：书架重复入口清理与历史文档/证据边界标注

- **书架重复入口消除**：移除 [SmartWorkspace.qml](../../../link_downloader/next_ui/qml/SmartWorkspace.qml) 中与「补全缺失章节」重复提交 `missing_only` 的「补全部缺失章节」按钮，保留职责清晰的三个操作入口：「补全缺失章节（`missing_only`）」、「补勾选章节（`selected`）」、「重新下载勾选（`redownload`）」。
- **文档与历史快照标注**：
  - 更新 [ARCHITECTURE.md](../../architecture/ARCHITECTURE.md) 顶部历史说明，明确区分早期 `v0.1.x` 桌面架构描述与当前 `v0.2.1`（Windows PySide6/QML + Android beta.3）实时架构。
  - 在 [checks.json](../../../android/checks.json) 添加 `_historical_archive_note`，标注其为 `A10 (versionCode 10)` 历史归档快照，避免误作当前主线实时验收结论。
- **回归验证**：在 [test_smart_s04_s07.py](../../../tests/test_smart_s04_s07.py) 补充单章（缺失/已下）、混合勾选（`selected` 与 `redownload`）及 QML 入口唯一性断言；[test_smart_windows_ui.py](../../../tests/test_smart_windows_ui.py) 离屏 QML 截图全路径 0 警告通过。

### 1.2 重复代码治理：Windows 五平台图集下载公共提取

- 新增无 UI 依赖公共模块 [gallery_download.py](../../../link_downloader/gallery_download.py)（131 行），统一提取 `discard_part()` 与 `download_gallery_resource()`（封装公开资源打开、HTTP 200 / `content-encoding` / MIME / 长度上限校验、限速分块写入排他 `.part`、分块或未知长度完整性核验、可选魔数扩展名纠正及原子 `replace` 发布）。
- 保留各平台私有错误类型、域名白名单谓词、文件名规则、用户提示文案及测试 monkeypatch 兼容参数 `media_mod`，重构以下 5 个图集模块：
  - [douyin_gallery.py](../../../link_downloader/douyin_gallery.py)
  - [x_gallery.py](../../../link_downloader/x_gallery.py)
  - [instagram_gallery.py](../../../link_downloader/instagram_gallery.py)
  - [kuaishou_gallery.py](../../../link_downloader/kuaishou_gallery.py)
  - [xiaohongshu_gallery.py](../../../link_downloader/xiaohongshu_gallery.py)（通过 `sniff_extension=True` 保留扩展名魔数校正）

### 1.3 D01（Windows）：`controller.py` 无界面业务规则渐进提取

- 新增纯业务规则模块 [enqueue_rules.py](../../../link_downloader/next_ui/enqueue_rules.py)（213 行），将以下与 Qt/QML 界面解耦的高风险编排规则从 [controller.py](../../../link_downloader/next_ui/controller.py) 中提取并集中维护：
  - `resolve_execution_url()`（执行链接选择与来源兜底）
  - `validate_selected_download_items()`（批量/选集提交校验、去重与边界检查）
  - `compute_output_args()`（输出目录、格式与命名模板参数计算）
  - `aggregate_background_task_count()`（W09 跨队列活跃任务聚合与保守失败关闭逻辑）
- `RealStageController` 保持全部 QML 槽位、信号与公开接口签名不变，未破坏现有兼容层与分派基线。

### 1.4 D01（Android）：Compose 重复回调装配提取与全量编译修复

- 新增统一绑定组件 [WorkspaceBindings.kt](../../../android/compose/app/link/mobile/ui/components/WorkspaceBindings.kt)（166 行），封装 `GeminiWorkspaceFor()` 与 `ParsedResultCardFor()`，消除 [MainActivity.kt](../../../android/compose/app/link/mobile/MainActivity.kt)（平板与手机双布局分支）及 [GlasmioPreviewApp.kt](../../../android/compose/app/link/mobile/ui/glasmio/GlasmioPreviewApp.kt) 中重复装配的数十组 ViewModel 回调与状态参数。
- **全量编译发现并修复 A05 遗留可见性缺陷**：串行执行 `:compileDebugJavaWithJavac --no-daemon --offline` 时，发现 [AccountVault.java](../../../android/src/app/link/mobile/AccountVault.java) 调用的 `PublicMedia.clearWbiCache()` 为 `private` 权限导致编译失败；已将 [PublicMedia.java](../../../android/src/app/link/mobile/PublicMedia.java) 中该方法调整为同包可见（package-private），全量 Kotlin + Java Debug 编译随后一次通过。

## 2. 结构指标对比（重构前后）

| 维度 / 文件 | 改动统计（相对阶段 4 后 / HEAD） | 说明 |
|---|---|---|
| 5 个 Windows 图集模块 | `-484` 行重复代码，新增 `gallery_download.py` 131 行 | 净减少约 353 行重复下载与 staging 实现 |
| `next_ui/controller.py` | 净减约 141 行，提取至 `enqueue_rules.py` 213 行 | 现为 7,835 行；核心建单/校验/计数规则可独立单测 |
| `MainActivity.kt` + `GlasmioPreviewApp.kt` | 共净减约 208 行，提取至 `WorkspaceBindings.kt` 166 行 | 消除 3 处重复回调绑定，保持双布局与预览行为一致 |
| 11 个重构文件合计 diff | `+136 / -703`（净删 567 行），新增 3 个内聚模块共 510 行 | 逻辑集中且保持 100% 公开接口兼容 |

## 3. 回归验证结果

| 验证项 | 命令 / 范围 | 结果 |
|---|---|---|
| Windows 图集全量回归（批次 1） | `test_worker_gallery_dispatch`, `test_douyin_gallery`, `test_x_gallery` | **106 项通过**（60.89s） |
| Windows 图集全量回归（批次 2） | `test_instagram_gallery`, `test_kuaishou_gallery`, `test_xiaohongshu_gallery` | **175 项通过**（118.48s） |
| Smart UI / 书架 D02 / 控制器回归 | `test_smart_s04_s07`（含新增 D02 单章/混合选集与 QML 断言）、`test_smart_windows_ui`、`test_updater_bridge`、`test_episode_actions`、`test_episode_refresh`、`test_queue_regression` | **89 + 11 项全部通过**（QML 0 警告） |
| 分派与测试清单静态门禁 | `scripts/audit_worker_dispatch.py --check` + `scripts/windows_test_inventory.py --check` | **通过（退出码 0）** |
| Android 全量 Debug 编译 | `gradlew.bat :compileDebugJavaWithJavac --no-daemon --offline`（含 `:compileDebugKotlin`，`-Xmx1024m`，in-process） | **BUILD SUCCESSFUL（58s）** |
| Android 普通下载与静态源码校验 | `android/tests/check_general_download.py`（含 `MainActivity.kt` 静态断言与 12 MiB 回环续传） | **113 项 + 实时回环全部通过** |
| Windows 快速门禁 | `scripts/gate.py --suite fast` | **18 模块 281 项通过**（38.25s） |
| 工作区文档与空间体检 | `scripts/workspace_audit.ps1` | **345 文档，0 问题，E 盘可用 59.52 GiB** |

## 4. 剩余结构性技术债（按计划留待后续迭代，不在本次推倒重写）

1. `link_downloader/next_ui/controller.py`（7,835 行）与 `android/compose/app/link/mobile/LinkViewModel.kt`（3,608 行）仍属于大编排器，后续可在各自业务迭代中继续按领域切片（如解析协调、下载任务投影、账号/设置编排）渐进拆分，避免一次性大改带来回归风险。
2. `link_downloader/worker.py` 与 `android/src/app/link/mobile/TransferService.java` 仍承载较多平台分派与生命周期状态，需结合后续实机与集成测试逐步解耦。
3. 历史旧目录/文档中的早期版本记录已标注边界，未做自动删除，保留用于版本追溯。

## 5. 未验证范围与下一阶段入口

- **未验证范围**：真机/模拟器 APK 安装运行、真实 B 站/网盘/漫画公网站点、Windows 安装包真实更新重启流程、大规模压测。
- **下一步**：立即进入第六阶段（25 项问题逐项复核、`ACCEPTANCE-MATRIX.md`、16 项跨端一致性验证、全量离线回归与独立代码复核、11 维度重新评分、`PHASE6-HANDOFF.md` 与 `FINAL-REPORT.md`）。
