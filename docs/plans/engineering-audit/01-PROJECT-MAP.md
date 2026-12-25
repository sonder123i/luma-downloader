# 01 项目地图与工程规模 · Luma Downloader

> 审计角色：AI-01（原任务第 5 节）· 日期：2026-12-24（+08:00）· 只读静态审计
> 基线：`main` @ `7349831460df991b769a8d0bcbab0643299b51ed`，已发布 tag `v0.1.0` → `22bd813`；已知未提交：`docs/NEXT.md`(M)、`docs/README.md`(M)、未跟踪 `docs/plans/ANDROID-OSS-RESEARCH.md`（均未改动）。
> 数据文件：`docs/plans/engineering-audit/data/project-inventory.json`、`code-metrics.csv`、`module-dependencies.json`；原始扫描在 `.tmp/engineering-audit/AI-01/`。

## 1. 范围、方法与口径

- **纳入**：`git ls-files` 的 754 个已跟踪文件（约 17.4 MB，含图片/夹具）；其中自有源码按 `link_downloader/`（Windows 工作台+经典 UI）、`tests/`、`android/`、`scripts/`、`extension/`、`ui_next_poc/`（离线交互原型，单列）、`docs/` 分类统计。
- **排除（不计入自有业务源码行数）**：`.git`/`.venv`/.tools`/`.tmp`（约 7.8G）/`build`（约 7.5G）/`dist`/`archives`/`node_modules`/`__pycache__`/`android/.gradle`/`android/build`/引擎二进制/第三方生成或许可证文本/锁文件全文（`uv.lock` 仅按文本行计入 config）/用户数据/`design` 下 62 张图片/`third_party/` 许可证文本/测试媒体夹具。目录体积用 `du -sh` 近似记录，仅说明排除范围，不作性能结论。
- **行数口径**：`total=splitlines()`；`blank` 空行；Python `comment` 用 `tokenize` 的 COMMENT 行；其他语言用行首 `//`、`#`、`/*`、`*`、`<!--` 启发式；`code = total - blank - comment`；二进制/图片不计行。完整逐文件口径见 `data/code-metrics.csv` 与 `data/project-inventory.json.methodology`。
- **函数统计**：Python 用 `ast.parse`（`utf-8-sig`）精确遍历 `FunctionDef/AsyncFunctionDef`（含嵌套），`branch_nodes` 统计函数内 `If/For/While/Try/With/BoolOp/IfExp/comprehension/ExceptHandler` 节点数（含嵌套函数）；全仓 428 个 .py 共 9,715 个函数/方法定义，`link_downloader.*` 下 3,489 个。
- **Android 近似**：Kotlin/Java 行数来自原始文本；方法长度用正则+花括号扫描（216 条），仅覆盖顶层/类内方法样式，不含表达式体/lambda/匿名类，且把 Kotlin Compose 花括号块误识别为方法（例如 `Column`/`BoxWithConstraints`），**仅作相对排序线索，不能当精确方法清单**。QML/JS 未做 AST 复杂度分析。
- **重复检测**：函数体去除 docstring 后按 `ast.dump` 归一化 SHA1 分组（长度≥6 行、跨文件），再用 `difflib.SequenceMatcher` 对命中函数计算原文/标识符归一化相似度。
- **开工必读文档**：`AGENTS.md`（9 行）、`docs/NEXT.md`（15）、`docs/DEVELOPMENT-RULES.md`（59）、`docs/README.md`（18）、`README.md`（88）、`android/README.md`（105）、`docs/architecture/ARCHITECTURE.md`（80）、`docs/plans/ANDROID-OSS-RESEARCH.md`（69）均存在并已读；另读 `docs/PROJECT-STATE.md`、`docs/KNOWN-ISSUES.md`、`docs/MASTER-PLAN.md`、`pyproject.toml`、`engines.lock.json`、`android/build.gradle.kts`、`android/settings.gradle.kts`、`android/build.py`。未发现“开工必读”文件缺失。

## 2. 工程规模总览

| 范围 | 文件数 | 文本总行 | 代码行（含注释口径） | 说明 |
| --- | ---: | ---: | ---: | --- |
| Windows 工作台+经典 UI（`link_downloader/` 自有源码） | 210（165 py + 43 qml + 1 js + 1 frag） | 82,169 | 72,804 | py 59,836 行 + qml 12,894 行 |
| Windows 单元/集成测试（`tests/`） | 217（213 py，其中 194 个 `test_*.py`；另 1 cs/1 json/1 cnf/夹具） | 91,349 | 77,654 | 测试:业务代码 ≈ 1.07:1 |
| Android 主源码（`android/src` + `android/compose`） | 23 java/kt（16 java + 7 kt）+ 11 xml + kts/properties/pro/py | 6,468 | 5,988 | java+kt 6,064 行/5,616 代码行 |
| Android 离线检查（`android/tests`） | 15（9 java + 6 py） | 1,555 | 1,332 | 无 Kotlin/Compose 自动化测试源集 |
| 构建/维护脚本（`scripts/` + 根 `setup.ps1` + 3 个 `.cmd`） | 42 | 13,275 | 11,765 | py 8,164、C# 3,034、ps1 219、Inno 175 等 |
| 浏览器扩展（`extension/`） | 5 | 125 | 118 | MV3 背景/页面脚本 |
| 离线交互原型（`ui_next_poc/`，不打包） | 32 | 10,494 | 9,350 | py 4,139 + qml 4,116 + json 夹具；`scripts/build_portable.py` 不打包 |
| 文档（`docs/` + 根 Markdown） | 68 | 5,743 | 3,535 | md 67 + html 1 |
| 设计/预览（`design/`） | 73 | 2,858（文本 11） | 2,136（文本） | 62 张 png，未计入业务源码 |
| 第三方许可证（`third_party/`） | 5 | 1,373 | 1,113 | 许可证文本 |
| CI 配置（`.github/`） | 11 | 804 | 719 | 5 个工作流 + 模板/安全/dependabot |
| 配置（pyproject/engines.lock/uv.lock/.editorconfig 等） | 7 | 366 | 323 | `uv.lock` 仅按文本行计 |
| 测试夹具/二进制（`test_asset` + windows_asset） | 16 | 10 | 10 | 图片/媒体/图标，不计行 |

**结论**：自有业务规模约 7.3 万代码行（Windows）+ 0.56 万（Android 主源码 Java/Kotlin）+ 1.2 万脚本；测试 Python 体量略大于业务代码，但 Android 侧 Kotlin/Compose 与 Service 业务基本没有 JVM 自动化覆盖（详见 `03-CODE-QUALITY.md` 与 `02-ARCHITECTURE-AUDIT.md`）。

## 3. Windows 核心模块清单

| 模块 | 行数 | 职责 |
| --- | ---: | --- |
| `link_downloader/next_ui/controller.py` | 7,704 | `RealStageController`：QML 属性/槽与全部工作台业务编排（76 Property、138 Slot、54 Signal、359 方法） |
| `link_downloader/link_page.py` | 4,152 | 经典统一入口页：解析/选集/图集/输出确认/入队/网盘联动 |
| `link_downloader/next_ui/models.py` | 2,966 | QML 列表模型：条目、选集、网盘、队列、历史、阶段（255 函数） |
| `link_downloader/next_ui/desktop_parity.py` | 1,818 | 桌面生命周期：单实例/托盘/热键/通知/主题/目录/更新检查/退出协调 |
| `link_downloader/video_queue.py` | 1,756 | 视频/直链/图集任务持久化、排队/并发/暂停/恢复、发布对账与清理 |
| `link_downloader/worker.py` | 1,732 | 子进程执行：yt-dlp/站点/直链/图集/字幕/音频/裁剪/直播下载与校验 |
| `link_downloader/next_ui/attachment_parity.py` | 1,421 | 分集/图集/附件输出计划、身份解析、提交参数与汇总 |
| `link_downloader/web_media.py` | 1,353 | 网页/公开媒体解析、受控公网请求与下载 |
| `link_downloader/next_ui/pan_parity.py` | 1,163 | 网盘打开流程/确认、设置读写回滚、目录路由 |
| `link_downloader/download_queue.py` | 845 | 经典界面统一队列视图（QWidget），合并视频与网盘任务 |
| `link_downloader/__main__.py` | 835 | 入口和文档：默认转发工作台，`--classic` 启 `VideoWindow` |
| `link_downloader/history.py` / `link_downloader/history_bridge.py` | 768 / 204 | 历史 SQLite schema/迁移/查询与写入桥 |
| `link_downloader/pan_engine.py` | 397 | pan-engine 子进程 JSON-lines IPC 与错误分类 |
| `link_downloader/settings.py` | 395 | `settings.json` 校验/备份/原子保存 |
| `link_downloader/download_job.py` | 443 | worker 子进程封装、读取 JSON 行、父进程独占发布 |
| `link_downloader/next_ui/qml/Main.qml` 等 43 个 QML | — | 工作台主界面、键位入口、设置/队列/详情/网盘覆盖层（最大 `PosterStage.qml` 1,475 行） |
| `ui/`（18 个 py） | — | 经典组件：主题/图标/媒体卡/选集/图集/输出选择 |

完整模块—依赖—入度见 `data/module-dependencies.json`（165 个 `link_downloader` 模块，272 条内部边，2 个循环见 03 报告）。

## 4. Android 核心模块清单

| 模块 | 行数 | 职责 |
| --- | ---: | --- |
| `android/compose/app/link/mobile/LinkViewModel.kt` | 1,438 | 唯一 ViewModel：输入/解析/B 站/SAF/123 网盘/批量/任务列表/操作/去重 |
| `android/compose/app/link/mobile/MainActivity.kt` | 424 | Compose 宿主、权限/生命周期、双布局与回调接线 |
| `android/compose/app/link/mobile/ui/components/GeminiWorkspace.kt` | 902 | 新建页工作台 UI |
| `android/compose/app/link/mobile/ui/components/TasksSurface.kt` | 500 | 任务列表 UI（按 `id` 键）与操作 |
| `android/compose/app/link/mobile/ui/components/PanBrowserSheet.kt` | 303 | 123 网盘浏览/确认底部抽屉 |
| `android/compose/app/link/mobile/ui/components/DialogsAndSheets.kt` | 244 | 批量/文档/移除确认与 B 站选择器 |
| `android/compose/app/link/mobile/ui/theme/LinkTheme.kt` | 164 | M3 Expressive 主题与动态取色 |
| `android/src/app/link/mobile/TransferService.java` | 510 | 前台服务：串行下载、暂停/恢复、MediaStore 发布、索引写入 |
| `android/src/app/link/mobile/RangeFile.java` | 265 | HTTPS Range 续传、强 ETag/长度/摘要核对、重定向与重试 |
| `android/src/app/link/mobile/PublicMedia.java` | 216 | B 站/公开媒体解析与 CDN 请求 |
| `android/src/app/link/mobile/JoinTracks.java` | 136 | MediaExtractor/MediaMuxer 音画合并、B 帧编辑调整 |
| `android/src/app/link/mobile/TransferQueue.java` | 139 | 进程内队列状态机（QUEUED/RUNNING/PAUSED、generation/startToken/writer） |
| `android/src/app/link/mobile/Pan123.java` | 97 | 123 开放平台目录/下载地址 |
| `android/src/app/link/mobile/LinkPlanner.java` | 93 | 链接分类/批量汇总（纯 Java） |
| `android/src/app/link/mobile/TaskSnapshot.java` | 106 | 任务卡片只读模型（纯 Java，无 equals/hashCode） |
| `android/src/app/link/mobile/ShareParser.java` / `DirectBatch.java` | 137 / 97 | 分享解析与批量直链（纯 Java） |
| `android/src/app/link/mobile/DocumentCopy.java` / `Sources.java` / `ErrorMapper.java` / `ServiceExit.java` / `android/src/app/link/mobile/TaskIndex.java` / `android/src/app/link/mobile/ResumeLink.java` | 95 / 57 / 40 / 28 / 31 / 42 | 文档复制、域名/链接可信判定、错误脱敏、服务退出语义、索引键集合、Keystore 密封直链 |

Kotlin/Java 边界：纯 Java 内核不依赖 Android，由 `android/tests/check_*.py` 用 `javac/java` 运行；`TransferService/PublicMedia/Pan123/JoinTracks/LinkViewModel/Compose` 依赖 Android framework，无 JVM 测试（见 ARCH-007/011）。

## 5. 构建、维护与测试入口

- **构建/维护脚本**：`setup.ps1`（CPython 3.12.16/uv/引擎/venv）；`scripts/build_portable.py`（白名单裁剪 Qt/QML、固定 `SOURCE_DATE_EPOCH`）、`scripts/verify_portable.py --expect-pan123`；`scripts/build_inno_setup.py` + `scripts/luma_installer.iss` + `scripts/*.cs`（Inno Setup 6 + WPF）；`scripts/fetch_engines.py`、`make_update_manifest.py`、`publish_r2_mirror.py`、`r2_smoke_test.py`；`scripts/workspace_*` 与 `scan_leaks.py`；`scripts/check.py`；`scripts/portable_checks/*.py`（5 个包内探针）；`android/build.py`（Gradle assemble + apksigner/zipalign）；根入口 `Luma.cmd`→`--next-ui`、`Luma-Classic.cmd`→`--classic`、`Link-Workbench.cmd`、`启动诊断.cmd`（由打包脚本生成）。
- **测试入口**：Windows 离线单测/集成在 `tests/`（`.venv\Scripts\python.exe` + `QT_QPA_PLATFORM=offscreen`；CI 定义见 `.github/workflows/ci.yml`、`acceptance-install.yml`、`release.yml`、`r2-*.yml`）；Android 离线为 `python android/tests/check_parser.py`、`android/tests/check_range.py`、`check_a08.py`、`android/tests/check_a09.py`、`check_mux.py`（需 FFmpeg+样本），本地夹具 `fixture_https.py`；模拟器/真机记录在 `android/README.md` 与 `android/checks.json`（该文件属 A10，本轮未复跑）。
- **文档入口**：`README.md`、`docs/NEXT.md`、`docs/README.md`、`docs/architecture/ARCHITECTURE.md`、`docs/DEVELOPMENT-RULES.md`、`docs/KNOWN-ISSUES.md`、`docs/PROJECT-STATE.md`、`docs/MASTER-PLAN.md`、`docs/PARITY-MATRIX.md`、`android/README.md`、`docs/plans/ANDROID-OSS-RESEARCH.md`、`docs/plans/LUMA-EXPERIENCE.md`。

## 6. 外部引擎与依赖

- **Python 运行时/依赖**（`pyproject.toml`）：CPython 3.12.16；`PySide6-Essentials==6.12.0`、`yt-dlp[default,curl-cffi]==2026.11.23`、`yt-dlp-ejs==0.8.0`、`qrcode==8.2`、`zxing-cpp==3.2.2`。静态使用核对：PySide6/yt_dlp/qrcode/zxingcpp/yt_dlp_ejs 均有实际引用（`yt_dlp_ejs` 由升级/校验脚本检查），未发现声明的直接依赖完全未用；`pyproject.toml` 无 test/dev 依赖组。
- **锁定外部引擎**（`engines.lock.json`）：`LinkDownloader-2.8.1-windows.zip`（含 `pan-engine.exe`、`ffmpeg/ffmpeg.exe`、`ffmpeg/ffprobe.exe` 与 FFmpeg DLL；SHA-256 记录于锁文件）；`deno-x86_64-pc-windows-msvc.zip` v2.9.8（`deno.exe`）。项目文档（`docs/NEXT.md:9-11`）另记自动更新 ECDSA P-256 签名清单、R2 镜像等；本轮不联网核对上游资产。
- **Android**（`android/build.gradle.kts`）：compileSdk 37 / targetSdk 35 / minSdk 29；versionCode 11 / versionName `0.11.0-a11`；AGP 9.1.0、Kotlin Compose 插件 2.3.10、Gradle 9.4.1（`android/build.py` 解析 wrapper/GRADLE_HOME/缓存/PATH，未随仓库提交 gradlew）；Java/Kotlin JVM target 11，构建用 JDK 21；依赖仅 `implementation`（core-ktx 1.18.0、activity-compose 1.10.1、lifecycle 2.9.4、Compose UI/foundation/animation 1.12.0、material3 1.5.0、material3-window-size-class 1.5.0、material-icons-extended 1.7.8），**无 testImplementation**；`lint { abortOnError = false }`。Release 仍用 `.tmp/a01/debug.keystore` 开发签名（`android/build.gradle.kts:32-58`），正式签名待定。

## 7. 启动路径、数据流与持久化

- **Windows 默认入口**：`Luma.cmd` / `python -m link_downloader --next-ui` → `__main__.main()`（`link_downloader/__main__.py:792`）→ 无 `--classic` 时 `next_ui.app.run_next_ui`（`link_downloader/next_ui/app.py:162`）→ 单实例 `SingleInstanceGuard` → `create_production_engine`（`link_downloader/next_ui/app.py:76`）创建 `StageImageProvider`、`RealStageController`、`QML QQmlApplicationEngine`、`DesktopController`、`WinFrameController`，把 `stage`/`desktop`/`winFrame` 设为 QML 上下文属性并 `load(next_ui/qml/Main.qml)`；默认 1200×880，最小 940×620（`link_downloader/next_ui/app.py:83-84`、`link_downloader/next_ui/qml/Main.qml:11-14`）。
- **Windows 经典入口**：`--classic` → `QApplication` → `VideoWindow`（`link_downloader/__main__.py:61`）创建经典 `PanPage`、`VideoQueue`、`HistoryBridge`、`DownloadQueue`、`LinkPage`、`HistoryPage`，单窗口五页签。
- **Android 入口**：`MainActivity.onCreate`（`android/compose/app/link/mobile/MainActivity.kt:66`）→ `setContent { LinkExpressiveTheme { LinkAppShell } }` → `LinkViewModel`（`AndroidViewModel`）→ `TransferService.start`（`startForegroundService` Intent id/name/url/ref/audio/expected/sealed/wifi）→ `TransferService.onStartCommand` 静态 `TransferQueue.activate` → 单线程 executor → `RangeFile.download` / `JoinTracks.join` → MediaStore `Downloads` `IS_PENDING` 发布 → SharedPreferences `linkTransfers` 记录 URI；ViewModel 由 1.2s ticker 读索引+静态队列重建 `TaskSnapshot.Card`。
- **主要数据流**（详见 `data/project-inventory.json.business_data_flow`）：
  1) 解析：QML/经典页输入 → controller `submitMixedText/triggerParse*` 或 `LinkPage.start_video` → `PreviewBridge` → `DownloadJob` 启动 `python -m link_downloader.worker` → `worker._run` inspect 操作 → JSON 行 → 预览归一化 → QML 模型/经典列表。
  2) 入队/下载：输出确认/经典 add → `attachment_parity`/`batch_parity` 生成计划 → `VideoQueue.enqueue_outputs/enqueue` 单次 `QSaveFile` 落盘 → `_start` → `DownloadJob` → worker 下载到暂存目录并校验 → `DownloadJob.process_finished` 调用 `publish_video/publish_output` 独占发布（rename/link，不覆盖）→ `VideoQueue.finished/commit_task` 更新历史绑定 → `HistoryBridge` 写 `history.sqlite3`。
  3) 恢复：`VideoQueue.load` 校验/迁移 `video-tasks.json` → `recover_publish/recover_stage/recover_cleanup` → 重新调度或等待用户重试（`link_downloader/video_queue.py:224-374`）。
  4) 网盘：controller/`PanPage` → `PanEngine.request`（JSON 行）→ `pan-engine.exe`（事件 `tasks`/`progress`/`captcha`/`storageError`/`ready`/`fatal` 与请求回调）→ controller `_pan_tasks_raw` / 经典 `DownloadQueue`；账号与任务由引擎持久化在 `pan/`（DPAPI 加密）。
  5) 图集/公开媒体：`preview_bridge.pick_inspect_operation` → `worker` 图集 inspect/download 或 `web_media.run` → 暂存/发布；各站点适配器见 `gallery_*` 与 `*_gallery.py`。
- **持久化数据与职责**（`docs/architecture/ARCHITECTURE.md:60-66` + 源码核对）：

| 位置 | 文件/目录 | 职责/所有者 |
| --- | --- | --- |
| `%LOCALAPPDATA%/LinkDownloadDesktop`（`link_downloader/settings.py:22,104`；`controller.default_data_dir`） | `settings.json` | 设置偏好（`SettingsStore`，原子写+损坏备份） |
| 同上 | `video-tasks.json`、`video-tasks.lock` | 视频/直链/图集任务记录与元数据（`VideoQueue`，`QSaveFile` + `QLockFile`；`state`、`priority`、`pendingPublish`、`stage`、`removedPartials` 等由 `VideoQueue.load` 校验/迁移） |
| 同上 | `history.sqlite3` | 解析/分享/完成任务与文件绑定（`HistoryStore`/`HistoryBridge`） |
| 同上 | `pan/` | pan-engine 数据目录；`tasks.json` 由引擎写入（`storage.read_tasks` 校验），账号/令牌由引擎 DPAPI 加密 |
| 同上 | `pan-unknown-receipts.json` | 网盘未知/在途回执账本（`ReceiptLedger`，`link_downloader/next_ui/receipt_ledger.py:42`） |
| 同上 | `public-thumbs-v1/*.rgba` | 公开缩略图磁盘缓存（`PublicCovers`，≤128 文件/长边 ≤192px，`link_downloader/public_covers.py:9-20`） |
| 用户下载目录 | 成品、暂存目录（带所有权令牌）、`.link-resume-*`/`.link-dash-*` 断点 | 由 `DownloadJob`/worker/video_queue 管理，发布不覆盖已有 |
| 内存（不落盘） | 私有 URL、提取码、分享上下文、网盘会话令牌、预览图片 | `VideoQueue.private_urls/contexts/site_sources/channel_sources`、controller `_private_*`、`PreviewBridge`、`public_covers` 仅公开匿名缩略图入盘 |
| Android | `SharedPreferences` `linkTransfers`（id/name/time/file/doc/pan/wifi/sealed）、`tasks`（legacy DownloadManager 映射）；`files/transfers/<id>/{primary,audio,joined.mp4,*.checkpoint}`；MediaStore `Download/Link`；Android Keystore AES-GCM 密钥 | `TransferService`/`LinkViewModel`/`TaskIndex`/`ResumeLink`；`sealed` 是 AES-GCM 密文，明文 URL 只在 Intent/静态 `pending` 与内存会话 |

## 8. 最大 30 个业务源码文件（Windows `link_downloader/`）

| # | 文件 | 语言 | 总行 | 代码行 |
| ---: | --- | --- | ---: | ---: |
| 1 | `link_downloader/next_ui/controller.py` | py | 7704 | 7028 |
| 2 | `link_downloader/link_page.py` | py | 4152 | 3844 |
| 3 | `link_downloader/next_ui/models.py` | py | 2966 | 2599 |
| 4 | `link_downloader/next_ui/desktop_parity.py` | py | 1818 | 1613 |
| 5 | `link_downloader/video_queue.py` | py | 1756 | 1594 |
| 6 | `link_downloader/worker.py` | py | 1732 | 1485 |
| 7 | `link_downloader/next_ui/qml/PosterStage.qml` | qml | 1475 | 1381 |
| 8 | `link_downloader/next_ui/attachment_parity.py` | py | 1421 | 1264 |
| 9 | `link_downloader/web_media.py` | py | 1353 | 1185 |
| 10 | `link_downloader/next_ui/qml/SettingsOverlay.qml` | qml | 1287 | 1208 |
| 11 | `link_downloader/next_ui/pan_parity.py` | py | 1163 | 956 |
| 12 | `link_downloader/next_ui/qml/Main.qml` | qml | 1113 | 1020 |
| 13 | `link_downloader/link_input.py` | py | 1027 | 860 |
| 14 | `link_downloader/bilibili_login.py` | py | 1010 | 846 |
| 15 | `link_downloader/next_ui/updater_bridge.py` | py | 943 | 850 |
| 16 | `link_downloader/instagram_gallery.py` | py | 913 | 748 |
| 17 | `link_downloader/pan_page.py` | py | 869 | 783 |
| 18 | `link_downloader/kuaishou_gallery.py` | py | 855 | 717 |
| 19 | `link_downloader/download_queue.py` | py | 845 | 763 |
| 20 | `link_downloader/__main__.py` | py | 835 | 748 |
| 21 | `link_downloader/ui/gallery_picker.py` | py | 830 | 709 |
| 22 | `link_downloader/x_gallery.py` | py | 769 | 646 |
| 23 | `link_downloader/history.py` | py | 768 | 685 |
| 24 | `link_downloader/next_ui/qml/QueueIsland.qml` | qml | 752 | 687 |
| 25 | `link_downloader/xiaohongshu_gallery.py` | py | 727 | 631 |
| 26 | `link_downloader/next_ui/qml/InspectorPod.qml` | qml | 699 | 646 |
| 27 | `link_downloader/douyin_gallery.py` | py | 692 | 586 |
| 28 | `link_downloader/telegram_dialog.py` | py | 666 | 613 |
| 29 | `link_downloader/bilibili_opus.py` | py | 626 | 544 |
| 30 | `link_downloader/youtube_login.py` | py | 622 | 512 |

Android 最大文件：`android/compose/app/link/mobile/LinkViewModel.kt` 1,438、`android/compose/app/link/mobile/MainActivity.kt` 424、`GeminiWorkspace.kt` 902、`TasksSurface.kt` 500、`PanBrowserSheet.kt` 303、`android/src/app/link/mobile/TransferService.java` 510、`android/src/app/link/mobile/RangeFile.java` 265、`DialogsAndSheets.kt` 244、`android/src/app/link/mobile/PublicMedia.java` 216、`LinkTheme.kt` 164、`android/src/app/link/mobile/JoinTracks.java` 136、`android/src/app/link/mobile/TransferQueue.java` 139。

## 9. 最长 30 个可识别函数/方法

Python（AST 精确；`branch` 为分支类节点数，含嵌套）：

| # | 模块 | 函数/方法 | 行数 | branch | 行范围 |
| ---: | --- | --- | ---: | ---: | --- |
| 1 | `worker` | `_run` | 845 | 245 | 830–1674 |
| 2 | `link_page` | `LinkPage.__init__` | 497 | 9 | 171–667 |
| 3 | `next_ui.controller` | `RealStageController.__init__` | 299 | 35 | 527–825 |
| 4 | `next_ui.controller` | `enqueueEntry` | 288 | 154 | 4219–4506 |
| 5 | `next_ui.updater_bridge` | `_default_download` | 265 | 96 | 276–540 |
| 6 | `link_page` | `video_parsed` | 253 | 84 | 1952–2204 |
| 7 | `download_queue` | `DownloadQueue.__init__` | 228 | 8 | 145–372 |
| 8 | `__main__` | `VideoWindow.__init__` | 221 | 8 | 62–282 |
| 9 | `next_ui.controller` | `_on_preview_list` | 221 | 104 | 2653–2873 |
| 10 | `next_ui.attachment_parity` | `plan_attachments` | 203 | 59 | 608–810 |
| 11 | `web_media` | `_download_media` | 202 | 87 | 1117–1318 |
| 12 | `link_page` | `start_video` | 200 | 27 | 1289–1488 |
| 13 | `settings_page` | `SettingsDialog.__init__` | 192 | 10 | 54–245 |
| 14 | `next_ui.controller` | `_submit_next_pan_chunk` | 188 | 41 | 6767–6954 |
| 15 | `video_queue` | `VideoQueue.enqueue` | 186 | 93 | 823–1008 |
| 16 | `next_ui.batch_parity` | `output_confirmation_plan` | 184 | 74 | 388–571 |
| 17 | `next_ui.controller` | `_build_output_confirmation` | 179 | 101 | 4726–4904 |
| 18 | `next_ui.controller` | `_normalize_real_task` | 177 | 97 | 1525–1701 |
| 19 | `link_page` | `show_detail` | 169 | 42 | 2730–2898 |
| 20 | `next_ui.preview_bridge` | `_finish_job` | 169 | 72 | 380–548 |
| 21 | `link_page` | `add_entry` | 168 | 72 | 3174–3341 |
| 22 | `video_queue` | `_start` | 168 | 58 | 1130–1297 |
| 23 | `next_ui.controller` | `_on_preview_metadata` | 163 | 86 | 2467–2629 |
| 24 | `history_page` | `HistoryPage.__init__` | 161 | 3 | 56–216 |
| 25 | `public_network` | `_make_handler` | 160 | 22 | 94–253 |
| 26 | `ui.icons` | `_draw` | 153 | 35 | 25–177 |
| 27 | `pan_page` | `PanPage.__init__` | 152 | 5 | 38–189 |
| 28 | `link_page` | `show_collection_detail` | 151 | 45 | 2900–3050 |
| 29 | `video_queue` | `VideoQueue.load` | 151 | 90 | 224–374 |
| 30 | `next_ui.attachment_parity` | `summarize_bundle` | 146 | 85 | 1133–1278 |

Android 近似（正则+花括号扫描；**含误识别**：`BoxWithConstraints`/`Column`/`ModalBottomSheet` 为 Compose 块而非方法；仅作线索）：`RangeFile.transfer` 144–264（121 行）、`LinkViewModel.buildTaskSnapshot` 1005–1095（91）、`TransferService.transfer` 381–465（85）、`MainActivity.onCreate` 66–149（84）、`JoinTracks.join` 70–135（66）、`TransferService.fetch` 324–379（56）、`TransferService.run` 204–257（54）、`LinkViewModel.loadBiliStream` 660–710（51）。

## 10. 职责集中、被引用与关键入口

- **职责最集中候选**（按代码体量/方法数/状态量）：① `next_ui/controller.py`（7,704 行、359 方法、76 Property、138 Slot、268 私有属性，覆盖解析/选集/图集/批量/输出确认/入队/网盘/设置/历史/键盘/更新桥）；② `next_ui/models.py`（2,966 行、255 方法、8 个模型类）；③ `link_downloader/link_page.py`（4,152 行、131 方法，经典页全套流程）；④ `link_downloader/next_ui/desktop_parity.py`（1,818 行、135 方法，托盘/热键/通知/退出/主题/目录/更新检查）；⑤ `link_downloader/worker.py`（`_run` 845 行/245 分支，全部操作分派）；⑥ Android `android/compose/app/link/mobile/LinkViewModel.kt`（1,438 行，约 90 方法，唯一 ViewModel）。
- **被引用较多公共模块**（仅统计 `link_downloader` 内部 `.py` 导入方，含函数内导入）：

| 模块 | 引用方文件数 | 引用它的测试文件数 | 路径 |
| --- | ---: | ---: | --- |
| `brand` | 12 | 7 | `link_downloader/brand.py` |
| `ui.icons` | 12 | 3 | `link_downloader/ui/icons.py` |
| `pan_dialogs` | 10 | 1 | `link_downloader/pan_dialogs.py` |
| `ui.theme` | 9 | 30 | `link_downloader/ui/theme.py` |
| `ui.components` | 8 | 2 | `link_downloader/ui/components.py` |
| `pan_engine` | 7 | 13 | `link_downloader/pan_engine.py` |
| `ui.gemini_workspace` | 7 | 0 | `link_downloader/ui/gemini_workspace.py` |
| `output_plan` | 7 | 5 | `link_downloader/output_plan.py` |
| `media_resume` | 7 | 6 | `link_downloader/media_resume.py` |
| `history` | 7 | 68 | `link_downloader/history.py` |
| `download_job` | 6 | 28 | `link_downloader/download_job.py` |
| `ui.media_card_format` | 6 | 17 | `link_downloader/ui/media_card_format.py` |
| `platform_errors` | 6 | 1 | `link_downloader/platform_errors.py` |
| `link_input` | 6 | 25 | `link_downloader/link_input.py` |
| `media_ranges` | 6 | 2 | `link_downloader/media_ranges.py` |
| `download_queue` | 5 | 12 | `link_downloader/download_queue.py` |
| `media_binding` | 5 | 7 | `link_downloader/media_binding.py` |
| `preview_service` | 5 | 4 | `link_downloader/preview_service.py` |
| `storage` | 5 | 9 | `link_downloader/storage.py` |
| `media_presentation` | 5 | 9 | `link_downloader/media_presentation.py` |

- **关键业务入口与对应测试**（测试文件存在且为静态映射；本轮未执行）：

| 入口 | 职责 | 主要对应测试 |
| --- | --- | --- |
| `link_downloader/__main__.py:792 main()` / `link_downloader/next_ui/app.py:76 create_production_engine` | 进程入口与工作台装配 | `tests/test_entry_defaults.py`、`test_ui_shell.py`、`tests/test_next_ui_integration.py`、`tests/test_next_ui_contracts.py`、`test_parity127_desktop.py` |
| `link_downloader/next_ui/controller.py:4219 enqueueEntry` / `:4960 submitOutputConfirmation` / `:4726 _build_output_confirmation` | 入队/输出确认 | `tests/test_next_ui_contracts.py`、`tests/test_next_ui_integration.py`、`tests/test_output_confirmation_parity.py`、`test_review_controller*.py`、`test_parity127_*.py` |
| `link_downloader/next_ui/controller.py:6639 panDownloadSelected` / `:6767 _submit_next_pan_chunk` | 网盘选择/分块提交 | `tests/test_parity127_pan_bridge.py`、`test_parity127_pan_task3.py`、`test_review_controller.py` |
| `link_downloader/video_queue.py:773 enqueue_outputs` / `:823 enqueue` / `:224 load` / `:1130 _start` | 本地队列持久化/调度/恢复 | `tests/test_queue_v2.py`、`test_queue_regression.py`、`tests/test_output_confirmation_parity.py`、`test_review_queue_d1.py`、`test_task_delete_parity.py` |
| `link_downloader/download_job.py:135 start` / `:356 process_finished` / `:394 finish`；`link_downloader/worker.py:819 run` / `:830 _run` / `:1677 main` | 下载子进程与发布 | `tests/test_worker_phases.py`、`test_output_pipeline.py`、`test_fault_injection.py`、`test_parity127_e2e*.py`、各站点测试 |
| `link_downloader/pan_engine.py:195 PanEngine` / `:277 request` | 网盘引擎 IPC | `tests/test_fault_injection.py`、`test_queue_regression.py`、`test_parity127_pan_bridge.py`、`test_m5_ui.py` |
| `link_downloader/history_bridge.py:29 HistoryBridge` / `link_downloader/history.py:299 HistoryStore` | 历史、重开、重定位 | `tests/test_history.py`、`test_completed_history.py`、`test_history_relocate_store.py`、`test_library_v1.py` |
| `link_downloader/link_page.py:3174 add_entry` / `:1289 start_video` / `:1952 video_parsed`、`link_downloader/pan_page.py:382 parse_share` / `:687 download` | 经典五页入口 | `tests/test_review_queue_d1_boundary.py`、`test_bilibili_parts.py`、`test_cn_share.py`、`test_cn_social.py`、`test_pan123.py` |
| `android/src/app/link/mobile/TransferService.java:153 onStartCommand` / `android/src/app/link/mobile/TransferService.java:381 transfer`；`android/compose/app/link/mobile/LinkViewModel.kt:179` | Android 下载/发布/ViewModel | `android/tests/check_a09.py`（6 套 Java 内核）、`android/tests/check_parser.py`、`android/tests/check_range.py`；ViewModel/Service/Compose 无自动化测试 |

## 11. 死代码、未使用依赖与不确定项

- **死模块/死顶层函数候选**：对 `link_downloader/**/*.py` 顶层函数与模块名做全仓文本引用检查（含 tests/scripts/docs/QML/JSON），未发现“无任何其他文本引用”的顶层函数或模块；但 QML/Python 动态调用、字符串导入/分派存在，未做运行时穷尽，不能据文本断言不存在死代码。
- **未使用导入**：AST 检查排除 `__future__.annotations` 后得到 27 个未引用绑定（3 个属原型）；典型见 QUAL-007。
- **声明依赖**：`pyproject.toml` 直接依赖均在源码/脚本中有引用；`android/build.gradle.kts` 依赖按源码使用无自动未用依赖检查（未接 lint/detekt）。
- **未验证**：真实账号/网盘/外网 CDN、真机 Android 15 FGS 超时、真实安装/升级/回滚、QML 可见桌面观感、性能数值均不在本轮取证/复跑范围；`android/checks.json` 属 A10 历史记录，不能当作 A11 当前真机证据。

## 12. 局限

- 行/函数统计基于仓库 tracked 文件，未含 ignored/untracked 历史验收产物与 `.tmp`、`build`；`design/`、`third_party/`、`ui_next_poc/` 单列不混入 Windows 业务源码。
- Android Kotlin/Java 方法长度是启发式近似，Compose 区块误识别已在上面注明；未运行任何 Android 设备/模拟器或 Gradle 测试。
- 测试数量为“文件中出现 def test_ 或字符引用”的静态映射，不代表本轮执行通过；未运行完整测试套件，避免耗时与污染隔离环境。
- 目录体积为 `du -sh` 近似；未评估性能与包体实测。
