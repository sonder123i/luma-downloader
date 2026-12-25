# 微光下载器 · R01 整合收尾与统一封版候选报告

日期：2026-12-25 · 工作目录：`E:\link` · 范围：M01–M07 漫画、E01–E08 多引擎与通用下载、S01–S08 智能资源管理与自动化

> 本报告是 R01 收尾的唯一总报告。所有未提交/未跟踪工作树修改均原地保留，**未执行 `git reset --hard`、`git clean`、`git commit`、`git push`、远端 CI、正式签名或对外发布**；`dist/` 三个已有正式产物逐字节未改。离线/离屏/构建结果与真实设备/真实站点结果严格分开标注；未授权验证项标「未验证（待授权）」。

## 0. 最终放行结论

**结论：C. 暂缓，仍缺必要验收证据。**

- 工程侧：本轮补齐三处局部接线；独立只读联合复核发现 **0 个 P0、14 个 P1、17 个 P2**，全部 P1 已修复并补最小回归；冻结回归 445 项完成（444 通过、1 项 50k 压测按约定沿用既有基线未重跑）；`lintDebug` 通过（`Lint found no new issues`）；Windows 候选便携包通过 `verify_portable.py --expect-pan123` 全部本地检查；扫描/审计 0 问题。
- 证据侧：仍缺**授权 Android 设备/模拟器实机运行、真实公网 B 站抽样与公开 HTTPS 文件下载、真实浏览器扩展加载、正式签名与版本号确认**，因此按规则不能直接判定 A 正式放行。上述外部证据补齐且无新增缺陷后，工程结论可转为 **A. 建议放行**。
- 其余 P2 建议项不阻断候选封版，见第 3.3 与第 7 节。

## 1. 候选产物清单与 `dist/` 保护确认

| 产物 | 路径（均在 `build/`，未复制到 `dist/`） | 大小 | SHA-256 | 自检结果 |
| --- | --- | ---: | --- | --- |
| Windows 候选便携包 | `build/release-r01/portable/LumaDownloader-0.1.0-win64-portable.zip` | 211,784,779 B | `9327dcac27a4fcf4e9c9773d423afe3fdddfb752a138ff4dfb6c4c5fd99d9afc` | `SOURCE_DATE_EPOCH=1767225600`；3589 条目；含 `comics/`、`downloads/`、`smartlib/`、新 QML；`.tools/bin` 无 aria2；`verify_portable --expect-pan123` 全部本地检查通过（41.8s，1 项 BLOCKED：真实 123 账号流程，属本地验证外） |
| Android 隔离 Debug 候选 | `build/release-r01/android/Link-r01-isolated-Debug.apk` | 67,175,353 B | `087da3be6d10d80b08d9e80361522ff32e3aa4a70fe6b66fc1a4bcfbfc50d0f0` | 包名 `app.link.mobile.smartlib`、versionCode 11 / 0.11.0-a11、minSdk 29 / targetSdk 35；dex 含 `Comic*`、`GeneralDownload*`、`SmartLibrary*` 三套入口；`lintDebug` exit 0 |
| 既有隔离包（未覆盖） | `build/multi-engine/Link-mcomic-Debug-isolated.apk` / `build/download-engine/Link-files-Debug-isolated.apk` / `build/smart-library/android/Link-smartlib-isolated-Debug.apk` | — | `6d9aa53b…ae50` / `ffa0e71f…1e6a` / `087da3be…50d0f0`（与 Android 候选同文件） | 保留原样供追溯，统一候选以 `build/release-r01/android/` 为准 |
| 已发布正式产物（未触碰） | `dist/LumaDownloader-0.1.0-win64-portable.zip` / `dist/Luma-Setup.exe` / `dist/android/Link-0.11.0-a11-release.apk` | — | `eee96a85…` / `9d143501…` / `4165bb16…`（完整值见收尾 `sha256sum` 记录） | 收尾时重新 `sha256sum` 与 `docs/NEXT.md` 基线一致 |

- Android 安装器/正式签名：**未执行**；未调用正式密钥库，未读取/输出任何明文口令。版本号保持 `0.11.0-a11 / versionCode 11`（Windows 保持 `0.1.0`），是否提升待负责人确认。
- Windows 安装器候选：**未构建（受阻）**：本机未找到 `ISCC.exe`（Inno Setup 6 缺失）。已核对 `scripts/build_inno_setup.py` / `scripts/luma_installer.iss` 以候选便携 ZIP 为输入，新包会随 ZIP 进入安装器；但安装器 EXE 未生成/未验，`dist/Luma-Setup.exe` 未触碰。
- `engines.lock.json` 无 aria2；`.tools/bin` 仅 `ffmpeg/ffprobe/pan-engine/deno` 及 FFmpeg DLL；便携包仅含源码模块 `downloads/aria2_engine.py`（默认关闭、无二进制、无自动路由），符合 E01 准入 C。

## 2. 三大主线统一状态矩阵

状态词：离线通过 / 离屏通过 / 独立复核通过 / 模拟器通过 / 真机通过 / 真实站点通过 / 受阻 / 未验证。本轮未重跑的沿袭证据单独标「沿用」。

| 阶段 | 离线 / 离屏 / 构建 | 独立复核 | 真实环境 / 设备 | 结论 |
| --- | --- | --- | --- | --- |
| M01 契约回归 | 离线通过（本轮 `test_comic_plan_contract` + 77 例） | 通过（无 P1） | 不适用 | 离线通过 |
| M02 Windows 本地 CBZ | 离线通过（本轮 `test_comic_local` 等） | 通过 | Honeyview 阅读器沿用通过；Breeze 未装未验证 | 离线通过 + 部分阅读器证据 |
| M03 EPUB 3 导出 | 离线通过（本轮） | 通过 | EPUBCheck/Readest 沿用通过 | 离线通过 + 阅读器证据（沿用） |
| M04 Android 本地成书 | 离线通过（本轮 `check_comic_local` 14+9 检查） | 通过 | 模拟器/真机 **未验证（待授权）** | 离线通过；设备未验 |
| M05 来源接口/插件宿主 | 离线通过（本轮 `test_comic_sources`） | 通过 | JS 宿主仅实验结论，不进包 | 离线通过 |
| M06 MangaDex 真实来源 | 离线通过（本轮） | 通过 | Windows 公网真实站点沿用通过；Android 真网 **未验证** | Windows 真实站点通过（沿用）；Android 未验 |
| M07 双端集成 | 本轮离屏 UI 通过（0 QML warnings）；新书架精确直推离线通过 | 通过（P1-4/P1-10/P1-11/P1-12/P2-2 已修） | Android 设备操作 **未验证（待授权）** | Windows 离屏通过；Android 构建/离线通过 |
| E01 aria2 实验 | 隔离实验沿用（准入 C，不进包、默认关闭） | 通过 | 真实互联网未测 | 保留实验；不进正式包 |
| E02 统一引擎接口 | 本轮 `test_general_download_core/contract` 离线通过 | 通过 | — | 离线通过 |
| E03 通用 HTTP/HTTPS | 本轮离线/回环通过；新增 HTTPS→HTTP 降级拒绝 | 通过（P1-5/P2-13 已修） | 真实公网签名链接 **未验证（待授权）** | 离线通过；真实公网未验 |
| E04 分段/续传/选择 | 本轮使用既有离线回归通过 | 通过 | >4GiB 真实网络沿用未验证 | 离线通过 |
| E05 调度/限速/定时 | 本轮 `test_general_download_manager` 通过 | 通过 | 长时间挂机未验 | 离线通过 |
| E06 Windows 下载管理器 | 本轮 `test_download_ui_offscreen` 与生产引擎离屏通过 | 通过 | 4K/实机鼠标长期交互未验 | 离屏通过 |
| E07 浏览器扩展 | 本轮 `test_extension_bridge` + `test_extension_files_js` 通过；权限仅 `activeTab`+`nativeMessaging` | 通过 | 真实浏览器隔离 profile 加载 **未验证（待授权）** | 离线/管道通过；真实浏览器未验 |
| E08 Android 通用下载 | 本轮 `check_general_download`（49+回环）通过；候选 APK 含全部类 | 通过 | 模拟器/真机 **未验证（待授权）** | 离线/构建通过 |
| S01 统一资源库 | 本轮批次 A 83 项（含新接线/P1/UI/smart）通过 | 通过 | 真实用户大库/Android 真机未验 | 离线/离屏通过 |
| S02 去重与补下 | 本轮离线通过；claim 跨车道核对已补 | 通过（P1-2/P2-11 已修） | 真实站点全链未验 | 离线通过 |
| S03 命名与整理 | 本轮离线通过；跨卷最终校验失败清理与撤销真实 stat 已修 | 通过（organizer P1 核查通过） | 真实双物理盘未验 | 离线通过 |
| S04 订阅中心 | 本轮离线通过；旧 epoch 丢弃/URL 身份/事件载荷/漫画目录拉取已补 | 通过（P1-3/P1-7/P1-14/P2-12 已修） | 真实 B 站订阅低配额 **未验证（待授权）** | 离线通过 |
| S05 漫画书架与追更 | 本轮接线通过（精确键直推、分卷重试、空选择拒绝、缓存路径安全） | 通过（P1-4/P1-10/P1-11/P1-12） | 真实在线阅读/追更未验 | 离线通过 |
| S06 下载方案 | 本轮端到端透传离线通过（视频/通用/漫画，五级优先级+能力保护） | 通过（P2-10 部分处理） | 真实站点参数效果未验 | 离线通过 |
| S07 自动化规则 | 本轮真实 VideoQueue 生命周期端到端离线通过；默认关闭、防循环/预算/急停/可重开 | 通过（P1-1/6/7/8/9） | 真实环境规则运行未验 | 离线通过 |
| S08 双端集成 | Windows 离屏 0 QML warnings；Android JVM 87 断言+构建通过 | 通过 | Android 真机 SAF/MediaStore **未验证（待授权）** | 离线/离屏/构建通过 |

## 3. 本轮实际补齐的接线与修复缺陷清单

### 3.1 三处局部接线

1. **漫画书架 → 在线漫画精确选章直推**：`ComicBridge.selectChaptersByKeys` 严格按 `(groupId, chapterId)`（MangaDex 的 group 已编码语言）+ `source_id/work_id` 匹配，禁止标题匹配与跨源；来源未加载/作品不符/章节从目录消失/输出计划未就绪/功能关闭都明确提示且零入队、保留原选择；预览与提交复用同一 `ComicOutputPlan`（`ComicDownloadTask` 支持冻结 plan）；`SmartBridge.bookDownloadAction` 已接直推；新增 `enqueueSmartItem` 供订阅/自动化漫画条目入队且不改浏览状态。
2. **宿主真实事件 → 自动化总线**：`SmartRuntime.observe_host_task` / 持久 lineage / `_all_queue_tasks` / `_hook_pause|priority|retry`；`SmartBridge` 增加线程安全 `_hostEvent`、`_managerChanged` 队列信号、任务世代跟踪与迟到丢弃；`DownloadManager` 回调跨线程只走 Qt 信号；`VideoQueue` queued/completed/failed 状态迁移端到端触发白名单规则，默认关闭零事件零副作用；自动入库在自动化关闭时仍工作。
3. **下载方案 Preset 全字段透传**：`SmartRuntime.prepare_enqueue` 统一执行五级优先级、保存目录、能力核对与降级保护；视频（画质/编码/音轨模式/附件封面字幕/命名模板/冲突/跳过已下载/优先级/并发偏好）、通用文件（模板/连接数/优先级/冲突/校验）、漫画（CBZ/EPUB、方向、目录、冲突）分别透传；`_dispatch_subscription_item` 去除伪造任务 ID；订阅自动下载、规则入队、手动/批量补下预检均走统一入口；预检页新增方案选择 chips（离屏 0 warnings）。

### 3.2 独立复核 P1/P2 修复与回归（16 项新回归 `tests/test_release_r01_p1_fixes.py`）

| 编号 | 问题 | 修复与验证 |
| --- | --- | --- |
| P1-1 | 通用/漫画完成事件跨线程 QTimer 失效、自动化关闭时自动入库不触发 | manager 回调仅发 Qt 队列信号，槽内调度 live sync；漫画完成始终调度入库；真实 `DownloadManager` 线程+Qt 事件循环回归通过 |
| P1-2 | `reconcile_claims` 只认视频队列，通用/漫画运行中 claim 被误释放 | `queue_lookup` 汇总 video/files/comic；`active_states` 增 `resolving/packaging/verifying`；跨车道 claim 保持/完成回归通过 |
| P1-3 | 订阅 pending URL 被脱敏丢 `?p=2`，漫画 workId/groupId 缺失 | pending 保存 canonical locator、补齐 workId/groupId/language/itemKey；`?p=2` 跨选择/重启入队回归通过 |
| P1-4 | 书架章节回退按 chapterId 匹配跨语言误判已下载 | 仅遗留无 `ch:` 键行可回退，要求 group 匹配；同名不同语言章节测试通过 |
| P1-5 | skip-existing 误报校验通过；重复入库洗回异常状态；ingest NameError | skip 校验已存在目标哈希（不一致失败不覆盖）；仅 `checksumVerified=True` 标 `checksum_ok`；同 task 重复入库幂等保留 file_state；修复 `ingest_general_task`；回归通过 |
| P1-6 | 快任务/重试换代漏发终态事件或迟到 task_created | 桥侧世代跟踪 + 终态 token；task_created 仅首见非终态发；快失败两代触发两次回归通过 |
| P1-7 | 内置订阅/漫画自动化规则无法入队 | 订阅事件携带条目、漫画发 `chapter_discovered`，pump 补目录/收藏；内置两模板端到端假宿主回归通过 |
| P1-8 | lineage 500 条 FIFO 淘汰可绕过防循环 | 改为 14 天/20000 条保留并持久化；620 条+重启回归通过 |
| P1-9 | 紧急停用后无法重新开启自动化 | 重开时清除 `global_paused` 与订阅暂停标记；回归通过 |
| P1-10 | 漫画重试丢失显式分卷；暂停旧任务未取消 | 任务保存 `volumeGroups`；重试取消旧 paused job；volume2 重试两卷回归通过 |
| P1-11 | 未勾选点击补勾选/重下回退为补全部缺失 | 空选择明确拒绝；QML 标签修正为「补全部缺失章节」；回归通过 |
| P1-12 | `workId` 未净化导致缓存路径越界 | `enqueueSmartItem` 拒绝非法路径字符/跨来源；缓存路径 source/workId/fingerprint 哈希化；回归通过 |
| P1-13 | 通用下载原始签名 URL 落盘 `tasks.json` | 接入 `queue_privacy`：敏感/签名 URL 仅内存，落盘 canonical 占位并标 `authRequired`；重启暂停要求重贴；回归通过 |
| P1-14 | MangaDex 订阅 UI 误称支持且每 30s 失败循环 | 无 `comic_work` 直接拒绝并说明；有 `comic_work` 走 `MangaDexSource` 目录拉取；失败写回退避状态，避免轮询 toast 循环；回归通过 |
| 2.4 | organizer 跨卷最终校验失败残留坏目标；撤销 stamp 用旧 stat | 坏目标清理、源保留；撤销按恢复后真实 stat 更新；跨卷模拟分支回归通过 |
| 其它 | runner ledger token 未校验/完成不验摘要；传输允许 HTTPS→HTTP；SmartBridge 关闭不等待 worker；QML 标签 | token 十六进制校验+完成文件大小/SHA-256 核验；Windows 拒绝降级重定向；关闭 join 自身 worker；QML 修正；回归通过 |

### 3.3 复核 P2 处理与遗留

- 已顺手处理：`ingest_general_task`、`selectChaptersByKeys` 失败不改选择、`ExportLedger` token/摘要、SQLite 部分 JSON 解析保护、`save_settings` 原子写、预检默认目录不覆盖方案 `saveDir`、预检方案列表含漫画、方案导入 `overwrite_conflicts`、`claim_key_for` 计入 groupId、host event 站点/身份字段、自动化 retry hook 被拒不计预算。
- 明确遗留（P2，不阻断候选，见第 7 节）：`organizer_runs` 启动崩溃恢复未自动对账；`>128MB` 文件撤销仅查尺寸；SQLite 少量只读方法仍未统一加锁且 `recheck_files` 长事务持锁；`recheck_files`/`precheckItems` 大列表在 UI 线程的性能边界；ComicBridge `_tasks` 终态清理/更细粒度锁；`event_log` 无清理策略；`runner` 对非任务状态的外部替换仅靠能力范围约束。复核未发现 P0；P1 已全部关闭。

## 4. 独立联合复核记录

- 执行方式：独立只读子代理（116 次只读工具调用，未运行 Gradle/javac/Python 测试/构建），主控当时无构建/测试进程，系统空闲虚拟内存约 14 GB。
- 范围：`smartlib/*`、`next_ui/smart_bridge.py`、`comic_bridge.py`、`SmartWorkspace.qml`、`comics/*`、`downloads/*`（含 transport/native_engine/manager/models/bridge）、`extension_bridge.py`、`organizer.py`、Android `Comic*/General*/SmartLibrary*`/`MainActivity.kt`/`LinkViewModel.kt`/Manifest/`build.gradle.kts`/`build.py`，以及三份既有 REPORT/NEXT 的证据真实性。
- 结论：**0 P0 / 14 P1 / 17 P2**；报告真实性方面指出旧报告三处接线仍写未完成、lint 记录不一致、APK 哈希引用缺失、通用下载原始 URL 落盘与「无凭据落盘」矛盾、M02-M07 称崩溃日志已清理但文件仍在等。上述 P1 已全部修复并有回归；旧报告已加 R01 更正注记/清理残留日志，本报告为最终口径。
- 未复核范围：未执行任何测试/设备/网络操作；未完整逐行审查 7700 行 `controller.py`、Android 全部 Java 类与 `aria2_engine.py` 全量逻辑（按重点抽查）。

## 5. 本轮真实执行的验收/自检结果

| 项 | 结果 | 证据/说明 |
| --- | --- | --- |
| Python 冻结回归（四批串行） | **445 项完成：444 通过、1 跳过** | 批次 A 83（新接线/P1/UI/smoke+smart 全套，1 skip=50k 压测未重跑）、B 83（漫画+通用下载+扩展 JS）、C1 164（旧核心/订阅/历史/队列/UI 契约/扩展/gate）、C2 115（motion/integration/故障注入/输出/parity）；均为本轮 P1 修复后新跑 |
| Android 纯 JVM 离线检查 | 全部通过 | `check_comic_plan_contract`（77/77 + 负例）、`check_comic_local`（14+9）、`check_general_download`（49+回环）、`check_smart_library`（87 断言），本轮修复前/后 Python 改动不影响 Android 已复用本日结果 |
| Android Gradle（单任务，`-Xmx1024m` + in-process，`--no-daemon --no-parallel --offline`） | `lintDebug` exit 0；`assembleDebug` UP-TO-DATE | `Lint found no new issues (11 errors filtered by baseline lint-baseline.xml)`，`lint-baseline.xml` 未改；候选 APK 哈希见第 1 节；收尾无残留 java 进程 |
| 安全/工作区审计 | `scan_leaks.py` 0 issues；`workspace_audit.ps1` 0 issues（182 文档） | 测试清单已更新：230 modules / 31 ci / 16 release / 198 neither |
| Windows 候选便携包 | 构建成功；`verify_portable --expect-pan123` 全部本地检查通过 | 41.8s；1 BLOCKED=真实 123 账号流程（本地验证外）；已确认新包/QML 存在、无 aria2 二进制、源哈希稳定；`build/release-r01/portable-verify.log` |
| 离屏截图 | 0 QML warnings | `build/release-r01/windows-ui/01_precheck_preset_row.png`、`02_..._compact.png`；既有 `build/smart-library/windows-ui/` 9 张沿用/本轮复验 |
| 沿用但本轮未重跑 | 真实 MangaDex/M06、EPUBCheck/Readest、Honeyview、50k 压测、Gradle offlineJvm 全部目标 | 均来自本轮之前同日记录；不冒充本轮新跑；Android 代码未改，JVM 检查本轮已单跑 |

## 6. 真实环境验收操作清单与验收表（待授权，未执行）

### 6.1 Android 隔离测试包（`app.link.mobile.smartlib`，绝不覆盖正式版 `app.link.mobile`）

前置：指定一台专用设备/模拟器序列号并确认归属（不操作 MuMu 实例、不清理用户数据）；先核对 `adb -s <serial> shell pm list packages | grep app.link.mobile`；只安装隔离包：

    E:\AndroidSdk\platform-tools\adb.exe -s <serial> install -r build\release-r01\android\Link-r01-isolated-Debug.apk
    E:\AndroidSdk\platform-tools\adb.exe -s <serial> shell am start -n app.link.mobile.smartlib/app.link.mobile.MainActivity
    adb -s <serial> exec-out screencap -p > .tmp\release-r01\device\<step>.png

| 验收项 | 预期 | 状态 |
| --- | --- | --- |
| 冷启动/底部与顶栏入口 | 应用启动；「漫画」「文件」「资源库」三个入口可达；系统返回回到新建页 | 未验证（待授权设备） |
| 漫画本地成书 CBZ/EPUB | 选择合成目录/合成示例或安全公开内容，生成 CBZ/EPUB，打开/无阅读器提示明确 | 未验证（待授权） |
| 通用 HTTPS 文件下载/暂停恢复 | 合成 HTTPS 文件（不碰个人文件），暂停/继续/取消后无半成品发布 | 未验证（待授权） |
| 统一资源库 | 搜索/分类/收藏/标签/文件状态（缺失/权限/URI）展示正确；移出不删文件 | 未验证（待授权） |
| SAF 重新定位与授权失效 | 授权失效提示 `uri_revoked`/权限提示，不误报丢失；重新定位成功 | 未验证（待授权） |
| 系统返回与大字体布局 | 大字体下主要按钮可达、无截断；Back 逐级关闭详情/清除选择/回新建 | 未验证（待授权） |
| 系统版本证据 | 记录 `ro.build.version.sdk`、型号、指纹；Android 12 结果不得冒充当 Android 15；无对应设备则保留缺口 | 未验证（待授权） |

### 6.2 真实站点低配额抽测（需确认公开目标）

- 目标：1–2 个公开 B 站作者/合集 + 1–2 个合法公开 HTTPS 普通文件；小配额、只建立基线/核对识别/去重/补下计划，不开启无人值守高频轮询，不触碰私密账号内容。
- 公开文件命令（脚本已备好并通过回环离线验证）：

      .\.venv\Scripts\python.exe -B scripts\r01_public_file_smoke.py --authorized \
        --url <公开HTTPS文件1> --expect-sha256 <公开SHA256> \
        --work-dir .tmp\release-r01\public-file

  验证项：探测不拉全量、下载、暂停/继续、SHA-256 核对、取消清理无残留；报告输出到 `.tmp/release-r01/public-file`（不含完整签名 URL）。**状态：未验证（待授权公开 URL）**。
- B 站基线核对：在授权目标上只做 1–2 轮列表读取，核对识别/去重/补下计划，不自动下载；状态：未验证（待授权目标）。

### 6.3 浏览器扩展真实加载（需授权隔离 profile）

- 仅在隔离 `--user-data-dir=.tmp\release-r01\browser-profile` 加载 `extension/`，不修改个人浏览器配置；如需 native messaging host 注册，仅接受用户本机临时配置授权。
- 验收项：`activeTab`+`nativeMessaging` 权限最小；发送普通文件链接（`kind:"files"`）→ 用户确认前不入队 → 确认后进入「文件下载」批量确认列表（`pageTab=1`）；内网/回环/凭据参数 URL 被拒绝；状态：**未验证（待授权）**。

### 6.4 其他

- Breeze 阅读器（可选）：本机未安装，Windows CBZ 导入页序未验证；Honeyview/Readest/EPUBCheck 记录沿用。
- 跨物理双盘整理：仅合成跨卷分支（EXDEV 模拟）通过，真实双物理盘未验证。

## 7. 已知问题、支持范围、回退与未验证风险

- **支持范围**：Windows 便携包（`--next-ui` 工作台，含漫画/文件下载/资源库）；Android 隔离 Debug 候选（`app.link.mobile.smartlib`，非正式签名包，不替代 `dist/` 正式版）。aria2 保持隔离实验不进包、默认关闭；扩展右键接管/DOM 嗅探/自动接管未实现。
- **默认开关**：自动化总开关默认关闭；订阅自动下载必须显式确认且默认仅通知/手动；漫画来源、通用下载管理器可独立关闭；关闭新功能后旧历史/订阅/队列/漫画/通用旧逻辑保持兼容（旧库只读，未改 `history.sqlite3` 表结构）。
- **回退**：候选均在 `build/`；`dist/` 正式产物未改，沿用旧版即可回退。新智能资源库独立 `smart_library.sqlite3`，删除/改名后重建不影响旧历史；签到/清单无外部副作用。
- **未验证风险**：① 授权设备 Android 12/15 真机或模拟器完整验收（SAF、MediaStore、大字体、强停恢复）；② 真实 B 站公开列表基线/增量与公开 HTTPS 文件真实公网（含签名/CDN 行为）；③ 真实浏览器扩展加载；④ 正式签名与版本号/升级链；⑤ 真实双物理盘跨卷大文件与长时间挂机；⑥ Android 正式 R8/Release 与 lint baseline 之外的既有 11 条历史告警（未改 baseline）；⑦ Windows 安装器候选未构建（缺 ISCC）；⑧ P2 遗留项（见 3.3）。
- **发布前禁止**：未经负责人授权不得用正式密钥签名/上传/推送/覆盖 `dist/`；不得将隔离包冒充正式版；不得把本报告离线结果当成真机/真实站点通过。

## 8. 建议 Git 里程碑提交范围清单（仅清单，未执行）

当前工作树包含前序多轮未提交修改与大量未跟踪文件；如负责人授权存档，建议按逻辑分组提交（不夹带 `build/`、`.tmp/`、日志或用户数据）：

1. `link_downloader/smartlib/*`、`link_downloader/next_ui/smart_bridge.py`、`SmartWorkspace.qml`、`link_downloader/comics/*`、`link_downloader/next_ui/comic_bridge.py`、`link_downloader/downloads/*`、`link_downloader/next_ui/{controller,app,models,...}.py` 与其 QML/扩展改动（R01 接线与 P1 修复）。
2. 新增/更新测试：`tests/test_smart_*.py`、`tests/test_comic_*.py`、`tests/test_general_download_*.py`、`tests/test_download_*.py`、`tests/test_release_r01_*.py`、`tests/comic_helpers.py`、`tests/download_helpers.py`、`tests/test_comic_*.py` 等；`scripts/r01_public_file_smoke.py`、`scripts/e01_aria2_experiment.py` 等脚本。
3. Android 源码/配置/测试与 CI 工作流：`android/compose/**`、`android/src/**`、`android/tests/**`、`android/build.gradle.kts`、`android/gradle/**`、`.github/workflows/android-*.yml` 等（按仓库现状）。
4. 文档与规格：`docs/specs/*`、`docs/plans/{smart-library,download-engine,multi-engine,release-r01}/**`、`docs/NEXT.md`、既有报告更正注记、`tests/windows-test-inventory.json`。
5. 明确不入库：`build/`、`.tmp/`、`dist/` 既有产物、`.tools/`、`.venv/`、缓存、日志、崩溃转储、个人数据。

## 9. 最少需要用户完成的授权/操作清单

1. **设备授权**：指定可用 Android 设备/模拟器序列号（告知系统版本），授权安装 `build/release-r01/android/Link-r01-isolated-Debug.apk`（包名 `app.link.mobile.smartlib`，不覆盖正式版、不碰个人数据）完成第 6.1 节验收。
2. **公开测试目标授权**：确认 1–2 个公开 B 站作者/合集 URL 与 1–2 个公开 HTTPS 普通文件 URL（及公开 SHA-256 如有），授权运行第 6.2 节低配额抽测/`r01_public_file_smoke.py`。
3. **浏览器隔离验收授权**：授权在隔离浏览器 profile 加载 `extension/`（如需 native messaging host 仅做本机临时/隔离配置），完成第 6.3 节验收。
4. **发布身份授权**：确认版本号（保持 `0.1.0` / `0.11.0-a11` 或提升）及是否授权用正式密钥库进行 Android 正式签名（口令由您在本机终端输入；签名相关环境变量与证书指纹见 `android/RELEASE.md`，由您控制，勿写入对话/日志）；Windows 安装器需安装 Inno Setup 6 后补建。
5. **Git 与 `dist/` 决策**：是否授权 `git commit`/`git push` 归档当前工作树（建议按第 8 节范围），以及验收通过后是否授权将候选复制并覆盖到 `dist/` 正式发布；本轮均未执行。
