# 05 · 测试体系与质量门禁审计

- 范围：原审计任务第 8 节（测试框架、目录脚本、各类测试、夹具与环境污染、耗时、重复、模块-测试映射、分层策略、缺口）。
- 基线：`E:/link`，`main` @ `7349831460df991b769a8d0bcbab0643299b51ed`；tag `v0.1.0` → `22bd813`；审计日期 2026-12-24（+08:00）。
- 方法：静态盘点 `tests/`、`android/tests/`、`scripts/`、`.github/workflows/` 与历史验收文档；用项目 `.venv` Python 做 AST import/文本引用扫描（脚本与原始映射在 `.tmp/engineering-audit/AI-03/`）。未运行全量回归、模拟器/真机、真实账号或联网测试；`estimated_time` 无实测处一律留空。
- 相关机器数据：`docs/plans/engineering-audit/data/test-map.json`、`data/test-gaps.csv`；发现编号 `TEST-001`～`TEST-011`（见 `.tmp/engineering-audit/parts/findings-AI-03.json`）。

## 1. 结论摘要

1. **自动化门禁覆盖面远小于测试资产**：`tests/` 有 194 个受跟踪 `test_*.py`（静态 2,741 个 `test_` 定义），CI 仅运行 15 个模块（`ci.yml:48-91`），Release 仅 16 个（`release.yml:106-122`）；故障注入、队列回归、业务审计回归、SSRF 公网守卫、R2 镜像单测、更新/发布回归等均不在任何工作流中（`TEST-001`，P1）。
2. **安装与升级自动化不足**：真实 `Luma-Setup.exe` 的完整安装/卸载验收只存在于手动 `acceptance-install.yml`，不是 Release 前置（`CICD-001`，P1）；没有用上一版安装包做覆盖升级/回退的自动化（`TEST-011`，P2）。
3. **Android A11 证据过期**：`android/checks.json` 仍为 `0.10.0-a10` / versionCode 10，而 `build.gradle.kts` 已是 versionCode 11 / `0.11.0-a11`；Android 无任何 CI job、无 JUnit、无设备自动化（`TEST-006`、`CICD-006`）。
4. **状态语义与隔离不足**：`scripts/check.py` 的 DPAPI BLOCKED 仍退出 0；核心用例缺 `.tools/bin/pan-engine.exe` 时 `skipUnless` 静默跳过；多个测试使用固定 `.tmp/stage*`、`.tmp/parity127` 或固定截图路径（`TEST-003`、`TEST-004`）。
5. **没有覆盖率统计**：仓库无 coverage 配置/依赖/历史数据；本报告不提供任何覆盖率百分比，只提供静态模块-测试引用映射（`TEST-005`）。

## 2. 测试框架、目录与入口盘点

| 类别 | 位置/入口 | 事实 | 状态 |
|---|---|---|---|
| Python 单元/集成 | `tests/test_*.py`（194 个） | 193 个模块含 `unittest`；`test_parity127_batch_support.py` 为辅助模块无 `TestCase`；全仓无 `pytest` 依赖/配置 | 已有实现，运行靠显式 `python -m unittest tests.<mod>` |
| Python 夹具/辅助 | `tests/fixtures/`、`tests/parity127_fixtures/`、`tests/public_network_fixture.py`、`tests/pan_detect_sim.py` | 小型共享夹具（`share-import.json`、`worker-720p.mp4`）+ 大型 parity127 隔离运行框架（cert harness/isolated_runner）+ loopback 解析夹具 | 已有实现 |
| 环境自检 | `scripts/check.py` | 检查 Qt offscreen、DPAPI 内存往返、Deno、FFmpeg/FFprobe、yt-dlp、pan-engine；缺二进制直接报错退出，DPAPI 不可用仅打印 `BLOCKED` 仍 exit 0 | 已有实现，退出码语义不足 |
| 安装/更新契约 | `tests.test_setup_uninstall`、`test_inno_setup`、`test_installer_ui`、`test_update_manifest`、`test_updater_bridge` | 离线契约/模拟为主；CI 运行其中 4 个（不含 `test_installer_ui`），Release 运行 5 个 | 已有实现（CI/Release 不一致见 `TEST-001`） |
| 打包验收 | `scripts/verify_portable.py --zip ... --expect-pan123` | 校验成员/摘要/启动器/Qt/引擎/worker/QML 工作台/pan123 套件/SSRF/本地回环下载与重开；允许 `BLOCKED` 真实 123 账号项，有 FAIL 才 exit 1 | 已有实现，Release 执行 |
| 完整安装验收 | `scripts/acceptance_install_check.py` + `.github/workflows/acceptance-install.yml` | 手动 `workflow_dispatch`；静默安装→版本探测→启动→种子数据→卸载→注册项/数据哈希核对；版本断言硬编码 `0.1.0` | 已有实现，手动且硬编码版本 |
| 泄漏/文档审计 | `scripts/scan_leaks.py`、`scripts/workspace_audit.ps1` | CI 运行 `scan_leaks.py` 与一段内联 Python（非 `workspace_audit.ps1`）；脚本规则与 CI 内联版本存在差异（`CICD-008`、`CICD-010`） | 已有实现 |
| 发布预检 | `python -B -m link_downloader.release_meta` | 校验锁文件固定 SHA-256、版本、CPython 3.12、已安装依赖版本、引擎归档成员；Release 运行，CI 不运行 | 已有实现 |
| Android JVM 离线 | `android/tests/check_parser.py`、`check_range.py`、`check_a08.py`、`check_a09.py` + 9 个 `*Checks.java` | 纯 `javac`/`java` 主类断言，经 `JAVA_HOME` 调用；无 JUnit/Gradle test；`check_a09` 重复包含 `check_a08` 的 5 组套件（`TEST-007`） | 已有实现，未接 CI |
| Android 模拟器人工夹具 | `android/tests/fixture_https.py` | `build/serve/list` 本机 HTTPS 合成样本，供模拟器手工点击；A08/A09/A10 记录见 `android/README.md`，A11 无记录 | 仅有历史人工记录 |
| C# 旧安装器测试 | `tests/WindowsSetupTest.cs` | 对应已被 Inno/WPF 取代的 `scripts/WindowsSetup.cs`；未被任何工作流/README 引用 | 遗留资产（`TEST-009`） |
| 未采用的框架 | — | 项目 venv 19 个发行包不含 pytest/coverage/ruff/mypy/pyright；`pyproject.toml` 无 dev 依赖组 | 不适用 |

## 3. 各类测试现状（区分已有证据与未取证）

| 测试类型 | 已有实现/证据 | 判定 |
|---|---|---|
| 单元测试 | 194 个 Python 模块大量纯规则/契约测试；Android CoreChecks/BatchChecks/QueueChecks 等纯 Java 断言（`android/checks.json` 记录历史 `check_a09` 6/6 套件、237 断言，属 A10 记录） | 已有实现并有历史记录；本轮未重跑 |
| 集成测试 | `tests/test_next_ui_integration.py`、`test_integrated_workflow.py`、`test_parity127_*`（Qt 离屏 + 隔离工作目录/本机回环）；`test_business_audit_regressions.py` 等 | 已有实现；多数未进入 CI |
| 下载故障注入 | `tests/test_fault_injection.py`（静态 11 个 `test_`：QSaveFile 短写/拒开/取消、SQLite 满、强杀锁、回环下载 206/416/200/ETag 更换、429/503 等）；`docs/WINDOWS-FAULT-INJECTION.md` 记录 2026-12-20 11/11 与相关回归 30/30；`tests/test_http_resume.py`、`test_dash_resume.py`、`test_media_ranges.py` | 已有实现，有历史离线记录；不在 CI/Release |
| UI 离屏 | 测试普遍设置 `QT_QPA_PLATFORM=offscreen`（多数 `setdefault`）；`test_next_ui_contracts/motion/integration`、`test_ui_shell.py` 等；QML warnings 断言见 `test_next_ui_motion.py`/`test_next_ui_integration.py`；CI 运行三个 `test_next_ui_*` | 已有实现并有 CI 覆盖；仅离屏 |
| 截图测试 | 约 16 个模块调用 `grab()/save(.png)/grabWindow()` 或记录截图路径（如 `test_output_pipeline.py:158` 写 `.tmp/c10-confirm.png`）；无基线/像素对比 | 仅人工产物，非视觉回归（`TEST-008`） |
| Android JVM 离线 | `android/tests/check_parser.py`（共享 `tests/fixtures/share-import.json` + 6 路由用例）、`check_range.py`（Range/重定向/503/断点间隔等 14 项历史输出）、`check_a08.py`/`check_a09.py` | 已有实现；A11 未记录 |
| Android 模拟器 | `docs`/`android/README.md` 记录 Android 11 x86_64 模拟器 A03–A10 的升级、批量、暂停、强停续传、302/503、界面截图等；A10 见 `android/checks.json` | 历史人工证据；A11 未取证 |
| Android 真机 | `android/README.md:75,83,93`、`docs/NEXT.md:13` 明确未验真机、Android 15 前台服务超时、真实网盘/B 站/Dropbox 账号 | 未验证（BLOCKED/未取证） |
| Windows 安装/升级 | 单版本安装/卸载由 `acceptance_install_check.py`（手动 workflow）与 CI Inno stub 冒烟覆盖；`tests/test_updater_bridge.py` 离线模拟更新；跨版本真实升级/回退未自动化（`TEST-011`） | 部分实现 |
| 打包后验收 | `verify_portable.py` 在 Release 执行并在历史文档 `docs/NEXT.md:5` 记录 39.3s/0 FAIL（候选 0.1.0 历史值，非本轮实测）；`acceptance_install_check.py` 覆盖真实安装包 | 已有实现；未本轮复跑 |
| 真实账号 vs 模拟响应 | `CONTRIBUTING.md:44` 与 `docs/WINDOWS-RELEASE-CHECKLIST.md:14-29` 要求区分；测试使用模拟响应/本机回环/合成样本；文档明确 B 站/YouTube 等真实账号未验，真实 123 账号在 `verify_portable` 中标 `BLOCKED` | 模拟响应为主；真实账号未验证 |

## 4. 模块-测试映射

完整 89 条映射见 `docs/plans/engineering-audit/data/test-map.json`（含模块/主文件、直接测试、间接测试、推荐命令、依赖环境、联网情况、预计耗时、证据、自动化状态）。统计口径：

- 以 AST import 判定 `direct_tests`；文本引用/子进程/字符串 patch/文件名匹配归入 `indirect_tests` 并明确“不代表行为覆盖”。
- 165 个 `link_downloader` Python 模块中 153 个被至少一个测试模块直接 import；7 个模块未发现任何测试 import 或文本引用：`url_guard.py`、`torrent_verify.py`、`next_ui/pan_recovery_bridge.py`、`next_ui/site_window.py`、`next_ui/win_frame.py`、`ui/gemini_workspace.py`、`ui/media_card_cover.py`（`TEST-002`）。
- 本映射不是覆盖率；**无任何行/分支覆盖百分比**。

代表模块（节选；命令均为仓库现有入口）：

| 模块 | 主要文件 | 直接测试（示例） | 间接/说明 | 推荐命令 | 依赖/联网 | 预计耗时 | 证据 |
|---|---|---|---|---|---|---|---|
| 工作台控制器 | `link_downloader/next_ui/controller.py` | `test_account_center`、`test_next_ui_integration`、`test_business_audit_regressions` 等 34 个 | 大量 UI/控制器间接用例 | `.venv\Scripts\python.exe -m unittest tests.<直接测试>` | `.venv`、Qt offscreen、部分回环 HTTP；不联网 | 未实测 | `docs/architecture/ARCHITECTURE.md:3` |
| 下载队列 | `link_downloader/video_queue.py` | `test_queue_regression`、`test_fault_injection`、`test_queue_v2` 等 | `test_parity127_*` | 同上 | `.venv`、Qt offscreen；不联网 | 未实测 | `docs/WINDOWS-FAULT-INJECTION.md:9-10` |
| 下载执行器 | `link_downloader/worker.py`、`download_job.py` | `test_public_network`、`test_clip_download`、`test_fault_injection` 等 | 多站点套件经模拟响应/本地回环 | 同上 | `.venv`、`.tools/bin`、Qt offscreen；不联网 | 未实测 | `docs/WINDOWS-FAULT-INJECTION.md:17-23` |
| 网盘引擎适配 | `link_downloader/pan_engine.py` | `test_pan123`、`test_mega`、`test_queue_regression`（部分 `skipUnless` pan-engine.exe） | 真实 123 账号无自动化 | `scripts/check.py`；`-m unittest tests.test_pan123 tests.test_mega tests.test_queue_regression` | `.venv`、`.tools/bin/pan-engine.exe`；不联网 | 未实测 | `tests/test_queue_regression.py:619` |
| 持久化/设置/历史 | `settings.py`、`history.py`、`history_bridge.py`、`storage.py` | `test_history`、`test_fault_injection`、`test_library_v1` 等 | 多任务/UI 套件 | `-m unittest tests.test_history tests.test_fault_injection` | `.venv`；不联网 | 未实测 | `docs/WINDOWS-FAULT-INJECTION.md:11` |
| URL/SSRF 守卫 | `public_network.py`、`url_guard.py` | `test_public_network`、`test_clip_download`（部分） | `url_guard` 无独立测试 | `-m unittest tests.test_public_network` | `.venv`；本地回环/桩 | 未实测 | `CONTRIBUTING.md:43` |
| 输出计划/发布/清理 | `output_plan.py`、`output_confirmation.py`、`queue_publish.py`、`stage_cleanup.py` | `test_output_pipeline`、`test_business_audit_regressions`、`test_parity127_b6_round3_followup` | 断言覆盖独占发布/暂存所有权 | `-m unittest tests.test_output_pipeline tests.test_business_audit_regressions` | `.venv`、Qt offscreen、ffprobe；不联网 | 未实测 | `tests/test_business_audit_regressions.py:1-8` |
| 更新/发布元数据 | `release_meta.py`、`update_manifest.py`、`update_check.py` | `test_release_readiness`、`test_update_manifest`、`test_release_build_fixes` | `test_update_manifest` 在 CI；`release_meta` 预检仅 Release | `python -B -m link_downloader.release_meta`；`-m unittest tests.test_release_readiness tests.test_update_manifest` | `.venv`、`.tools/bin`；不联网 | 未实测 | `docs/WINDOWS-RELEASE-CHECKLIST.md:8-12` |
| 打包脚本 | `scripts/build_portable.py`、`verify_portable.py` | `test_entry_defaults`、`test_next_ui_*`（契约） | `test_release_build_fixes`、`test_review_release` | `scripts/verify_portable.py --zip ... --work ... --expect-pan123` | 已构建 ZIP、Windows、包内运行时；仅回环 HTTP | 历史 39.3s（非本轮） | `docs/NEXT.md:5` |
| 安装器 | `scripts/build_inno_setup.py`、`build_modern_ui.py`、`luma_installer.iss`、`LumaInstallerUI.cs` | `test_inno_setup`、`test_installer_ui`、`test_setup_uninstall` | CI stub 冒烟/Release 真实构建 | `-m unittest tests.test_inno_setup tests.test_installer_ui` | Inno Setup 6、.NET Framework 4.x；不联网 | 未实测 | `ci.yml:48-80`、`release.yml:124-142` |
| 站点解析/图集 | `bilibili*.py`、`web_media.py`、`douyin/kuaishou/x/xiaohongshu/instagram_gallery.py` 等 | `test_bilibili_*`、`test_web_media`、`test_*_gallery` 等 | 多为模拟响应/回环；`bilibili_collection.py` 主要经子进程/动态引用 | `-m unittest tests.test_web_media tests.test_bilibili_parts` 等 | `.venv`、`.tools/bin`（部分）、Qt offscreen；不联网 | 未实测 | `docs/KNOWN-ISSUES.md:33` |
| Android 解析/Range/队列 | `android/src/.../ShareParser.java`、`RangeFile.java`、`TransferQueue.java` 等 | `android/tests/check_parser.py`、`check_range.py`、`check_a09.py` | `check_a08.py` 为 a09 子集重复 | `.venv\Scripts\python.exe android\tests\check_a09.py`（需 `JAVA_HOME`） | JDK、无设备；不联网 | 未实测 | `android/README.md:64-70` |
| Android 网盘/合流/界面 | `Pan123.java`、`PublicMedia.java`、`JoinTracks.java`、Compose UI、`TransferService.java` | 无自动脚本直接覆盖 | `PanChecks`/`MediaChecks` 需模拟器 `app_process`；界面靠人工夹具与历史 A10 记录 | 见 `android/README.md:85-101`；A11 未记录 | Android SDK/模拟器/adb；本地回环 | 未实测 | `android/checks.json:44-88` |
| 7 个无测试引用模块 | `url_guard.py`、`torrent_verify.py`、`next_ui/pan_recovery_bridge.py`、`next_ui/site_window.py`、`next_ui/win_frame.py`、`ui/gemini_workspace.py`、`ui/media_card_cover.py` | 无直接测试 | 仅可能经导入间接执行 | 无现成测试；按 `test-gaps.csv` GAP-004 补 | — | — | AST/文本扫描结果 |
| 遗留旧安装器测试 | `tests/WindowsSetupTest.cs` | 无 | 未接任何工作流 | 无 | 旧 `WindowsSetup.cs` | — | `TEST-009` |

## 5. 共享夹具、环境隔离与污染

- **共享夹具**：`tests/fixtures/share-import.json` 被 Windows `test_cn_share.py` 与 Android `check_parser.py:8-12` 共同读取，是当前唯一明确跨端共享的测试向量；`worker-720p.mp4` 仅 Windows 使用。URL 规范化/文件名清洗/错误码/续传决策等纯规则向量未共享（`TEST-010`）。
- **parity127 夹具**：`CONTRIBUTING.md:38` 要求先运行 `tests/parity127_fixtures/make_assets.py` 生成被 `.gitignore` 忽略的证书；`support.py:164` 在缺失时抛错；夹具工作根默认位于 `.tmp/parity127/独立成品验收套件/`，可经 `PARITY127_RUN_ROOT` 覆盖但限组临时根内（`runpaths.py:118-131`）。
- **固定路径/残留**：`test_release_readiness.py:21`（`.tmp/stage7-release-20261220`）、`test_fault_injection.py:21`（`.tmp/stage8-faults-20261220`）、`test_parity127_desktop.py:24`（`.tmp/parity127/B1/work/tests`）、`test_output_pipeline.py:158`（`.tmp/c10-confirm.png`）等；部分在固定根下再用 `TemporaryDirectory`，但并行/中断残留仍可能影响（`TEST-004`）。
- **进程级单例**：`tests.test_tray_coalesce` 会单独创建 `QApplication`，`CONTRIBUTING.md:37` 要求独立进程运行，勿与 `test_next_ui_motion` 混跑。
- **跳过/阻塞语义**：43 处 skip 装饰器或 `skipTest`；`test_queue_regression.py:619`、`test_mega.py:2084`、`test_pan123.py:1540` 在 `.tools/bin/pan-engine.exe` 缺失时跳过；`test_m4*`/`test_m5*` 依赖 PATH 中 ffmpeg/ffprobe；`scripts/check.py:56-57` DPAPI BLOCKED 仍 exit 0；`docs/WINDOWS-OVERNIGHT-2026-12-20.md:7,38` 记录过隔离 PATH 缺 FFmpeg/FFprobe 导致跳过与 2 项失败。
- **代理/网络**：测试通过本机 127.0.0.1 回环服务与模拟响应工作；多个套件在子进程 env 中设置 `NO_PROXY=127.0.0.1,localhost`（如 `test_clip_download.py:542`、`test_pan123.py:1554`），避免系统代理影响（`docs/KNOWN-ISSUES.md:21`）。未发现自动化套件访问真实账号/真实下载目录；parity127 通过环境变量把 USERPROFILE/APPDATA/TEMP 重定向到隔离目录。

## 6. 执行时间与重复工作

- **已有时间证据（均非本轮实测）**：
  - `docs/NEXT.md:5`：0.1.0 冻结源码 `verify_portable.py --expect-pan123` exit 0，**39.3s**，0 FAIL，仅 BLOCKED 真实 123 账号；3532 项 SHA256SUMS。
  - `docs/WINDOWS-OVERNIGHT-2026-12-20.md:35-38`：Stage 11 覆盖 117 个模块、按用例去重 1,913 项（1,909 通过、2 失败、0 错误、2 跳过）；A 批 468 通过后离屏主题切换耗时，**运行 6 分钟后人工中止**；B 批按模块分进程续跑 1,441 通过。
  - `docs/WINDOWS-FAULT-INJECTION.md:27-28`：fault_injection 11/11、相关回归 30/30（无耗时）。
  - `docs/R2-MIRROR.md:66`：5 个模块 65 项通过（无耗时）。
  - 工作流超时：CI 15 分钟（`ci.yml:15`）、Release 30 分钟（`release.yml:26`）、验收 45 分钟（`acceptance-install.yml:18`）。
  - **未发现按测试模块记录的耗时基线**；`test-map.json` 中预计耗时均为 `null`（除 verify_portable 引用历史值并标注）。
- **重复测试/编译**：
  - CI 与 Release 重复运行相同子集（Release 多 `test_installer_ui`，少 CI 的 Inno stub 冒烟），未复用 CI 结果属于设计取舍，本身不是缺陷。
  - Android：`check_a08.py` 的 5 组套件与 `check_a09.py` 的 5 组相同，README 要求两者都跑；每组各自 `javac` 编译共享源码（`DirectBatch/ShareParser/TransferQueue` 等多次编译）；`check_range.py` 与 `check_a09` 的 core 也重叠（`TEST-007`）。
  - 历史 Stage 11 已出现单模块长时间挂起（离屏主题切换），说明无筛选全量运行不适合每次修改；本报告建议的分层策略见下一节与 `06-QUALITY-GATES-PROPOSAL.md`。

## 7. 缺少自动化验证的关键模块/场景

| 缺口编号 | 模块/场景 | 缺失验证 | 优先级 |
|---|---|---|---|
| GAP-001 | CI/Release 范围 | 194 模块仅 15/16 个进入自动门禁；核心可靠性与回归套件缺失（`TEST-001`） | P1 |
| GAP-002 | 安装器真实产物验收 | Release 不依赖真实 `Luma-Setup.exe` 安装/卸载验收（`CICD-001`） | P1 |
| GAP-003 | 跨版本升级/回退 | 无真实双版本覆盖安装与回退自动化（`TEST-011`） | P2 |
| GAP-004 | 7 个无测试引用模块 | `url_guard`、`torrent_verify`、`pan_recovery_bridge`、`site_window`、`win_frame`、`gemini_workspace`、`media_card_cover`（`TEST-002`） | P2 |
| GAP-005 | SKIPPED/BLOCKED | 缺依赖/DPAPI 失败被计为通过（`TEST-003`） | P2 |
| GAP-006 | 固定临时目录 | `.tmp/stage*`、`.tmp/parity127`、`.tmp/cXX` 截图路径（`TEST-004`） | P2 |
| GAP-007 | 覆盖率 | 无工具/无基线（`TEST-005`） | P2 |
| GAP-008 | Android A11 | `checks.json` 停留在 A10（`TEST-006`） | P2 |
| GAP-009 | Android JVM 脚本 | a08/a09 重复编译/运行（`TEST-007`） | P2 |
| GAP-010 | Android CI | 无 Android 工作流、无 wrapper/JUnit/设备自动化（`CICD-006`） | P2 |
| GAP-011 | 设备/真实账号 | 真机、Android 15 超时、真实网盘/站点仅文档边界 | P2 |
| GAP-012 | UI 视觉回归 | 无截图基线/像素对比（`TEST-008`） | P3 |
| GAP-013 | 共享向量 | 仅 `share-import.json` 跨端共享（`TEST-010`） | P2 |
| GAP-014 | 遗留/命名 | `WindowsSetupTest.cs` 未接入；辅助模块以 `test_` 命名（`TEST-009`） | P3 |
| GAP-015 | 真实 vs 模拟标注 | 全为模拟/离线，需报告结构强制标注范围 | P2 |

## 8. 分层测试策略（建议，不是现状）

| 层级 | 触发时机 | 包含内容 | 目的/约束 |
|---|---|---|---|
| L0 每次修改 | 本地 `dev.ps1 check` + `dev.ps1 test -Changed` | `scan_leaks.py`、单一实现的 workspace audit、改动映射到的直接测试（见 `test-map.json`）+ 固定核心冒烟（`test_release_build_fixes`/`test_public_network`/轻量核心） | 秒级~分钟级；只读、不联网；文档改动只查链接/语法 |
| L1 模块完成 | 模块任务收尾、PR 前 `dev.ps1 test -Platform windows`（或 `-Scope module`） | 该模块直接/间接测试 + 受影响的集成套件（如队列改动→queue/fault/output；更新器→update/updater/R2） | 复用已有结果（同源码/依赖/环境不重复跑）；CI 运行固定核心集 |
| L2 候选冻结 | 冻结候选包前 `dev.ps1 verify` | 全量离线 unittest（按进程分组，规避 QApplication/离屏挂起）、`release_meta`、`scan_leaks`、`workspace_audit`、`build` + `verify_portable --expect-pan123`、安装验收（可选手动/CI runner） | 只在冻结时跑一次；允许清单内的 BLOCKED（真实 123 账号）不阻断 |
| L3 仅设备/真实环境 | 发版前人工/独立环境 | Android 真机/模拟器 A11+、Android 15 前台服务超时、真实账号矩阵、干净 Windows 安装升级、代码签名/SmartScreen | 保持 BLOCKED/未验证标记，不混入离线通过；结果写报告不写入自动门禁为“通过” |
| 共享夹具 | 双端规则变更时 | `tests/fixtures/` 下 JSON 向量、合成媒体/证书生成脚本、统一临时根环境变量 | 一套向量两端消费；只共享数据/规则，不共享平台代码 |

## 9. 局限与未取证

- 未运行任何测试（含轻量 `check.py`）；所有“通过/失败”数字均引用仓库文档历史记录并注明日期，Android 数字仅到 A10。
- AST 映射无法识别纯动态 import/子进程字符串调用；`indirect_tests` 可能包含仅注释/字符串提及，需结合 `test-map.json` 的 `evidence` 人工复核。
- 未读取 GitHub Actions 远端运行日志（审计禁止联网/触发工作流）；工作流耗时与历史失败数未知。
- 未统计覆盖率，未测量任何模块耗时；不得把本报告解释为“已证明覆盖充分”。
