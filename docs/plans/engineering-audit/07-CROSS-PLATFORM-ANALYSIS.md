# 07 · Windows 与 Android 双端共享能力分析

- **审计日期**：2026-12-24（+08:00）
- **基线**：`E:\link`，`main` / `7349831`；工作区已有修改：`docs/NEXT.md`、`docs/README.md`，未跟踪 `docs/plans/ANDROID-OSS-RESEARCH.md`（均未改动）。v0.1.0 标签记录见 `docs/NEXT.md`。
- **范围**：原任务第 9 节列出的 28 项能力、6 条候选路径与 13 个比较维度；复用 `docs/plans/ANDROID-OSS-RESEARCH.md`、`docs/plans/UPSTREAM-PARITY-AUDIT-2026-12-23.md` 等既有调查，不重做竞品对测。
- **方法**：只读静态审查当前源码与构建配置；用项目虚拟环境只读运行了 Android 离线 JVM 检查（`check_parser.py`、`check_a09.py`，均通过）与 APK 只读结构检查；未构建 APK、未修改业务代码/配置、未启动模拟器/真机/正式应用、未联网访问真实站点/账号。
- **局限**：真实站点、真实网盘账号、Android 真机、性能/包体增量均未取证；外部竞品与候选库性能/许可证未在本轮联网复核。本报告不把历史文档、模拟器记录或离线断言当作真机/发布证据。

## 1 结论摘要

1. **共享现状是“两端各自原生 + 一个共享 10 行解析夹具”，不是共享核心。** Windows 有 12+ 站点/图集解析模块、yt-dlp/FFmpeg 链路、pan-engine 多网盘、输出计划/字幕/附件与 SQLite 历史；Android A11 只有分享文本识别、B 站公开单分集 H.264+AAC（单 MP4 或分轨 MediaMuxer 合并）、Dropbox 公开单文件、123 开放平台个人文件 REST、普通 HTTPS 直链与 SAF 读取。
2. **业务规则的重复面已出现且无契约**：URL 规范化/来源识别、命名/冲突/去重、错误文案/重试、任务状态/动作、日志脱敏规则在两端各有实现或缺失；唯一跨端共享测试样本为 `tests/fixtures/share-import.json`（10 行分享输入 + 6 个直链可下载性用例）。
3. **最值得共享的不是整套代码，而是可验证的契约层**：
   - **A（直接共享测试样本）**：已有 `share-import.json` 且被两端测试读取；可扩展为语言无关 JSON 向量。
   - **B（共享数据结构/协议）**：视频信息最小字段、分集标识、高度/编码/码率约束、输出计划/模式枚举、任务阶段/动作与错误码 Schema、网盘列表/分页/错误协议。
   - **C（共享业务规则）**：分享文本/链接提取边界、URL 规范化与来源规则、命名/冲突/去重规则、断点校验与重试策略、脱敏/隐私规则。
   - **E（必须平台原生）**：DPAPI vs Android Keystore、Windows 独占发布 vs MediaStore/SAF、后台调度（进程调度 vs 前台服务/UIDT/WorkManager）、UI 渲染（QML vs Compose）、网络绑定与限速执行。
   - **F（证据不足）**：站点规则目前无法安全抽取统一共享规则集（两端站点覆盖差大、真实站点样本未取证、实现依赖不同运行时）。
   - **D（共享实际代码）**：当前**不建议**直接共享核心业务/解析代码；在 B/C 契约与测试向量稳定后，仅可评估无平台依赖的纯逻辑（如命名/URL 归一/状态机）或经实测的运行时方案（见第 4 节路径 2/3/4，全部待测）。
4. **不迁移技术栈。** 未测得包体、冷启动、内存、ABI、后台存活等数据前，不建议为“共享”引入 Chaquopy/yt-dlp-android/Go 引擎或 Flutter/KMP/Rust；先以规范/JSON Schema/测试向量降低双端规则漂移，再按明确需求做独立原型（详见 `XPLAT-001`–`XPLAT-010`）。

## 2 28 项能力逐项结论（摘要；完整列见 `data/shared-capabilities.csv`）

| 能力 | 分类 | Windows 实现要点（文件:行） | Android A11 实现要点（文件:行） | 主要差异 / 建议共享方式 |
|---|---|---|---|---|
| 分享文本解析 | C | `link_input.py:177`，`domestic_share.py:119` | `ShareParser.java:94`，`LinkPlanner.java:45` | Android 不展开国内短链/裸 BV；已有共享 10 行夹具；继续 A+B |
| 链接提取 | C | `link_input.py:212` | `ShareParser.java:10,94` | Python/Java 边界差异；共享边界向量与问题码 |
| URL 规范化 | C | `domestic_share.py:60`，`bilibili.py:89` | `ShareParser.java:57`，`Sources.java:43` | Windows 含官方跳转/规范 id；Android 仅本地归一；共享前后对照向量 |
| 来源识别 | C | `domestic_share.py:27`，`link_input.py:252` | `Sources.java:9,29,36,43`，`LinkPlanner.java:45` | Android 来源集合小；共享枚举/判定表子集 |
| 站点规则 | F | 12+ 模块（`web_media.py:881`、`bilibili_collection.py:193` 等） | `PublicMedia.java:99`（B 站 view/playurl），`Pan123.java`，Dropbox | 覆盖面与运行时不同、真实样本未取证；仅共享适配器输出契约，不共享规则代码 |
| 视频信息 | B | `video_details.py:129`，`web_media.py:881` | `PublicMedia.java:83,99,108` | 字段差异大；定义最小公共字段与未知值语义 |
| 分集与合集 | B | `bilibili.py:221`，`bilibili_collection.py:193`，`nested_parts.py:6` | `PublicMedia.Video.parts:87`，`LinkViewModel.kt:647` | Android 仅单选 1 集、无合集；先共享 `(site,id,page/cid)` 模型与向量 |
| 图集 | B | `gallery_batch.py:39`，各站点图集模块 | 未发现（仅单文件图片后缀） | 数据模型/去重/失败保留规则可设计，Android 实现另行排期 |
| 清晰度选择 | B | `quality_details.py:354`，`source_choice.py:44`，`video_output.py:96` | `PublicMedia.java:108-169` | Windows 多编码/约束/批量上限；Android 仅 avc1+mp4a；共享格式/约束 Schema 与向量 |
| 音视频输出模式 | B | `video_output.py:73`，`output_plan.py:63` | 仅视频（`TransferService.java:396-402`，`JoinTracks.java:70`） | Android 无音频/MP3/片段/封面等模式；共享操作枚举与输出模式描述 |
| 字幕与附件 | B | `subtitle_download.py:301`，`cover_download.py:149`，`danmaku_download.py:192` | 未发现 | 共享附件类型/绑定/格式白名单 Schema；Android 后续按需实现 |
| 文件名清理 | C | `filename_safe.py:31`，`output_plan.py:150` | `DocumentCopy.java:10,45,66` | 白名单/长度/保留名/B 站模板不同；先共享向量与规则表 |
| 文件冲突处理 | C | `output_plan.py:44,103`（rename/skip，独占发布） | `TransferService.java:412-448,449-452`（MediaStore 自动改名） | Android 无冲突确认/skip，发布后回读实际名；共享冲突枚举与用例 |
| 去重规则 | C | `video_queue.py:901,947,957`，`gallery_batch.py:39` | `DirectBatch.java:27,65`，`LinkViewModel.kt:1389` | 身份构成不同（URL vs `ref#quality` vs token scope 等）；先定身份字段规范 |
| 下载任务状态 | B | `video_queue.py:56`，`download_queue.py:46,118` | `TransferQueue.java:17`，`TransferService.java:68`，`TaskSnapshot.java:51` | 状态源与阶段词不同；共享阶段/动作模型与展示规则 |
| 暂停与恢复 | C | `video_queue.py:118,546`，`media_resume.py`/`dash_resume.py`/`http_resume.py` | `RangeFile.java:144-264`，`ResumeLink.java:26`，`TransferService.java:76` | Android 仅加密直链跨进程恢复，进程内支持强 ETag 续传；见 `XPLAT-004`/`AND-004` |
| 错误码 | B | `platform_errors.py:9`，`failure_help.py:42`，`pan_engine.py:112` | `ErrorMapper.java:9`，`RangeFile.java:56`，`Pan123.java:28` | 无共享稳定错误码；共享分类表/码表与隐私约束 |
| 重试策略 | C | `worker.py:466,1247`（重试 2 次；429 停止） | `RangeFile.java:101-124`（408/429/5xx 及 IOException 最多 3 次，无 Retry-After） | 行为/次数/停止条件不同；共享重试资格矩阵与模拟服务器向量 |
| 历史记录 | B | `history.py:298`（SQLite/搜索/迁移/重定位） | SharedPreferences 任务索引；无 SQLite（`LinkViewModel.kt:1097,1255`） | Android 仅有任务索引；共享记录 Schema 与“移除记录不删成品”语义 |
| 下载计划 | B | `output_plan.py:44-128`，`output_confirmation.py:79` | 未发现显式计划对象（入队即定名，`TransferService.java:304,412`） | 共享输出计划 Schema/预检字段；Android 后续引入计划对象 |
| 网盘引擎协议 | B | `pan_engine.py:195`（JSON 行 IPC，多网盘） | `Pan123.java:34-96`（123 REST，内存令牌） | 协议完全不同；先共享协议/错误/分页夹具；Go 引擎上 Android 待测（路径 3） |
| 网络流量策略 | C | `bandwidth.py:11,47`，`scheduler.py:5`，`public_network.py:81` | `TransferService.java:277-300`（仅 Wi-Fi/非计量 VPN，单线程） | Android 无全局限速/私网 IP 拦截；规则/向量可共享，执行原生（E） |
| 登录与授权 | E | `bilibili_login.py`、`youtube_login.py`、DPAPI 存凭据 | 无站点登录；123 令牌内存；Keystore 加密直链（`ResumeLink.java:12-42`） | 全部原生；共享隐私/切换账号失效规则，不迁移实现 |
| 文件存储 | E | `output_plan.py:103` 独占发布；可配目录；`storage.py` | `TransferService.java:381-464` 私有暂存→MediaStore Download/Link；SAF 读取 | 平台原生；共享不覆盖/清理归属/空间预检规则与故障注入清单 |
| 后台调度 | E | `scheduler.py:5`，`video_queue.py`，子进程 worker | `TransferService.java:153-202,471-479` dataSync FGS；内存队列；无 WorkManager/UIDT | 平台原生；共享约束矩阵与恢复验收清单，不共享调度实现 |
| UI 状态 | B | `next_ui/controller.py:467`，`media_presentation.py:14`，QML | `LinkViewModel.kt:131`，`TaskSnapshot.java:51`，Compose | 框架不同、中文文案双份硬编码；共享状态/动作/文案键，UI 保持原生 |
| 日志与诊断 | C | `logsafe.py:36`，`diagnostics.py:53` | 未发现日志/诊断导出（`ErrorMapper.java:9`/Toast） | 共享脱敏规则与日志/诊断 Schema；Android 若新增日志需先有脱敏测试 |
| 测试样本 | A | `tests/fixtures/share-import.json` 被 `tests/test_cn_share.py:21` 使用 | `android/tests/check_parser.py:9` 使用同一文件 | 已有且本轮通过；扩展为多能力 JSON 向量，不迁移测试框架 |

分类统计（28 项，以 CSV `category` 列为准）：A=1（测试样本）、B=12（视频信息、分集合集、图集、清晰度、输出模式、字幕附件、任务状态、错误码、历史、下载计划、网盘协议、UI 状态）、C=11（分享文本、链接提取、URL 规范化、来源识别、命名、冲突、去重、暂停恢复、重试、流量策略、日志诊断）、D=0、E=3（登录授权、文件存储、后台调度）、F=1（站点规则）。**说明**：D 类当前为空，是审计结论而非遗漏；在契约与实测缺失时直接共享代码的回归与运行时成本高于收益。

## 3 行为差异与维护成本热点

1. **恢复与持久化（最高影响）**：Windows 有跨重启队列、检查点、发布/暂存恢复（`video_queue.py:546,593`）；Android 仅 `sealed` 直链跨进程恢复，其他来源需要重新导入/选择/授权，并存在发布后索引未写崩溃窗口（`TransferService.java:446-457`）。对应 `XPLAT-004`、`AND-004`。
2. **命名/冲突/去重**：两端允许字符集、长度口径、冲突策略（预检 skip vs 系统自动改名）、任务身份字段不同；见 `XPLAT-003`。测试仅 `DocumentChecks`/`BatchChecks`/`CoreChecks` 各端自测。
3. **错误码与重试**：Windows 静态分类/建议 + 429 停止手动；Android 固定中文映射 + 429 自动重试 3 次；无共享码表与 Retry-After 处理，见 `XPLAT-005`。
4. **输出与站点能力落差**：Windows 12+ 站点、图集、字幕/封面/弹幕、多输出模式、批量画质；Android 只有 B 站单分集 H.264/AAC 与少量来源，无合集/图集/字幕/输出计划（`XPLAT-001`）。这是产品范围决策，不应伪装成“简单共享即可补齐”。
5. **安全/隐私规则**：Windows 有公网地址/重定向防护与日志脱敏、诊断；Android 直链与 123 下载地址未做私网 IP 限制（`XPLAT-010`），日志只靠不打印与固定 ErrorMapper 文案；状态契约与脱敏规则未共享（`XPLAT-007`、`XPLAT-009`）。
6. **测试与证据版本**：共享夹具仅 `share-import.json`；Android JVM 检查未接入 Gradle/CI，`android/checks.json` 仍为 A10（`XPLAT-002`、`AND-008`）。

## 4 候选路径比较（13 个统一维度）

> **口径**：仅写仓库可核实事实或“待测/待核验”。APK 当前基线为 `build/a11/Link-A11-android.apk` 2,796,316 B（只读实测），含 4 个约 37 KB 的 `libandroidx.graphics.path.so`；不据此推算任何引入方案增量。性能/冷启动/内存无 A11 实测数据。许可证只引用仓库 `THIRD-PARTY-NOTICES.md`/`pyproject.toml`/`engines.lock.json`，外部运行时/库许可证未在本轮联网核验的标“待核验”。

| 维度 | 路径1：仅共享规范/JSON Schema/测试向量 | 路径2：共享部分 Python 解析器（Android 嵌入 Python） | 路径3：单独为 Android 编译 Go pan-engine | 路径4：独立 yt-dlp Android 封装 | 路径5：延续 Java/Kotlin 原生解析 | 路径6：引入跨平台核心库（KMP/Flutter/Rust 等） |
|---|---|---|---|---|---|---|
| 功能覆盖 | 仅契约/验收，不新增运行时能力 | 可复用 Windows Python 解析规则子集（需确认解析器不依赖 Qt/桌面路径）；站点覆盖待测 | 复用 pan-engine 多网盘协议（123/Baidu/Quark/MEGA/PikPak/TG 等能力取决于 Android 构建/配置）；媒体解析不覆盖 | 复用 yt-dlp 大量站点提取器；需 JS 运行时/EJS 与 FFmpeg 处理能力（文档调研记录，未实测） | 当前 B 站单集/Dropbox/123 直链/SAF 可继续扩展；站点/图集/字幕等需逐个补 | 取决于所选框架生态与现有代码迁移范围；等于重写/迁移核心，覆盖需重新验证 |
| 维护成本 | 低（文档+向量持续维护），需两端同步映射 | 中-高（Python 包+解析器随上游更新、JNI/打包、异常桥接、双运行时） | 中-高（Go 模块+NDK/CGO 或 gomobile、协议适配、Android 生命周期/权限/后台） | 中（封装库版本、Python/yt-dlp/EJS/FFmpeg 依赖更新链长，受上游行为影响） | 中-高（站点规则长期手写；但无跨运行时构建链，现有测试/JVM 可复用） | 极高（迁移现有 QML/Compose/Java/Python 资产与发布链，长期双端统一但前期重写） |
| APK 体积 | 无增量（仅测试/文档资产，文档不进 APK） | **待测**（Python 运行时+依赖+解析器；Chaquopy 限制/包体未实测） | **待测**（Go 二进制/Go runtime+CGO，是否分 ABI；当前无 Android 构建） | **待测**（Python+yt-dlp+EJS/Deno 或 QuickJS+FFmpeg 可选，竞品包体不可直接换算） | 当前 APK 2,796,316 B；新增站点解析代码增量小（待测精确值） | **待测**（框架运行时/引擎体积取决于方案） |
| 冷启动 | 无变化 | **待测**（Python 解释器/模块初始化；首次解压/加载未知） | **待测**（Go 进程/库加载与 IPC） | **待测**（yt-dlp import、EJS/JS 运行时初始化） | 当前基线未测；新增解析为 Java/Kotlin 代码，预计不引入新运行时（需测） | **待测**（新引擎启动代价，需完整测量） |
| 内存占用 | 无变化 | **待测**（Python 堆+解析对象与 Android 进程共存） | **待测**（独立进程或 in-process Go 内存） | **待测**（Python/JS 运行时与下载缓冲叠加） | 当前未测；纯 Java/Kotlin 对象模型相对可控但仍需基线 | **待测** |
| ABI 支持 | 与现有 APK 相同（4 个 ABI 的图形 .so，32/64 位均含） | **待核验/待测**：Python 运行时 ABI 矩阵与 NDK 限制（本地调研记录 Chaquopy 存在 32 位限制，未在本轮实测） | **待测**：需为 arm64-v8a/armeabi-v7a/x86/x86_64 或多 ABI 构建策略，Go/CGO NDK 支持未验证 | **待测**：封装库支持的 ABI 与 16KB 页/原生库对齐未知 | 当前 4 ABI 均可运行 Java 内核；无需原生库扩展（除非引入新原生组件） | **待测**（框架/引擎 ABI 支持） |
| 调试难度 | 低（规则/向量可读、可定位差异） | 高（Java/Kotlin↔Python 异常/栈、混淆 R8、native 崩溃、Python 日志） | 高（跨语言 IPC/进程、Go/NDK 崩溃、R8 不受影响但 so 符号化） | 中-高（第三方封装、Python 扩展、站点 extractor 上游变化） | 低-中（现有 JVM 离线检查、源码同栈；Compose/framework 部分仍需设备） | 极高（新框架工具链+双端 UI/逻辑桥接） |
| 自动化测试成本 | 低（JSON 向量可被两端 Python/JVM 测试读取） | 中-高（需在 Android/JVM 环境加载 Python；设备/模拟器/CI 依赖） | 中-高（需 NDK 构建、设备验证多 ABI、协议模拟；JVM 不可直接跑 Go） | 高（封装库在 JVM 难运行，主要靠设备/模拟器+网络夹具） | 低-中（已有 JVM 纯 Java 测试与脚本模式；framework/UI 测试待补） | 极高（需为新栈重建测试/CI/截图/设备矩阵） |
| 依赖更新 | 低（规范版本化；无运行时依赖） | 高（CPython/第三方包/Python 解析器/安全补丁；许可材料重做） | 中-高（Go 模块、NDK/AGP、上游 pan-engine 源码固定 commit，需追踪 `pan/go.sum`） | 高（yt-dlp 高频更新、EJS/JS 运行时、FFmpeg 版本与 CVE） | 低-中（仅 AndroidX/Compose/Kotlin 与规则代码更新；站点规则需随站点变更） | 高（整套框架/引擎升级并迁移两端） |
| 许可证/分发材料 | 低（自有 GPL-3.0-or-later 文档/测试；无新第三方） | 仓库已有 CPython PSF-2.0 与 Python 依赖清单（Windows 版）；Android 嵌入运行时/Chaquopy 许可与随 APK 材料**待核验** | pan-engine 上游 GPL-3.0（`THIRD-PARTY-NOTICES.md` 记录，取自第三方二进制）；Android 构建产物对应源码/许可材料需重做 | yt-dlp Unlicense、yt-dlp-ejs 多许可、requests Apache-2.0 等已有 Windows 清单；**Android 封装库与 FFmpeg/JS 运行时许可待核验**，须随 APK 生成 Android 专属清单（`THIRD-PARTY-NOTICES.md:73-75` 已提示） | 现有 AndroidX/Compose/Kotlin 依赖已有；当前尚无 Android 专属许可清单（`AND-002`/`AND-001` 相关），但无新增运行时 | 新框架/引擎许可证与随包材料需全面评估；迁移期双栈材料翻倍 |
| 离线能力 | 不改变应用离线能力；仅离线测试 | **待测**（解析器若依赖网络则仍需在线；嵌入 Python 不自动带来离线，首次加载/模块打包需验证） | **待测**（pan-engine 自身需联网访问网盘；离线仅限队列/本地文件/Dropbox 公开等场景） | **待测**（yt-dlp 需网络；离线仅 UI/队列/已缓存/本地处理） | 当前与离线场景一致：解析需网络，任务索引/断点/本地 SAF 可离线触发 | **待测** |
| 回退能力 | 极高（可随时停用向量/Schema 不影响运行） | 中（可保留 Java 原生路径并存但双栈复杂；移除 Python 包需恢复解析缺口） | 中（可保留 REST 直连回退；双实现期间需路由开关与测试） | 中（可回退 Java 原生子集，但被封装的站点能力丢失；需版本锁定与灰度） | 高（当前路径；可逐模块替换，不影响既有能力） | 低（迁移后回退涉及数据/UI/任务协议，成本高） |
| 未来扩展成本 | 中（契约稳定后新能力各端实现成本可预测；站点/图集仍需双实现） | 低-中（Python 解析器新站点可同步 Windows）；但 Android 专用能力/包体积/ABI 风险长期存在 | 中-低（网盘协议统一后新增网盘两端共享）；但构建/多 ABI/后台限制长期成本待测 | 低-中（海外多站点覆盖快）；但依赖升级/许可/包体长期重） | 中-高（新站点/图集/网盘需 Android 单独实现；但不受跨运行时约束） | 低（统一框架后长期一套 UI/逻辑）但前提是完成高成本迁移 |

### 分路径建议

- **路径 1（规范/JSON Schema/测试向量）**：**优先、可立即推进但本轮不实现**。与 `XPLAT-001`–`XPLAT-010` 对齐；低成本、可回退、不改变 Windows v0.1.0。验收是可执行的共享向量与 Schema 校验，而非只写文档。
- **路径 5（延续 Kotlin/Java 原生）**：**作为 A11 近期主线**。保持当前无新增编译时依赖/2.8MB 级包体与 JVM 可测性，优先补 A11 稳定性（发布/索引一致性、恢复、安全校验）再扩能力；站点/图集扩展速度受限于原生实现，但可逐模块演进。
- **路径 2（共享 Python 解析器）**：仅当“持续同步 Windows 国内站点规则”成为独立需求，且经隔离 SPIKE 测得包体/ABI/冷启动/内存/许可可接受后再考虑；其收益主要在解析器复用，不应以“共享”为由默认引入双运行时。
- **路径 3（Android Go pan-engine）**：仅当需要接入多网盘普通分享/转存（123 之外的百度/夸克等）时评估；当前 Android 仅个人 123 开放平台令牌，而 Windows 引擎锁定的 `pan-engine.exe` 为 Windows 二进制，无 Android 构建/ABI/包体/16KB/后台证据。
- **路径 4（yt-dlp Android 封装）**：仅当海外多站点成为首要需求；依赖更新快、许可与随包材料复杂，需先做最小 SPIKE 并验证 EJS/JS 运行时与 FFmpeg 责任边界（本地调研已记录，未实测）。
- **路径 6（跨平台核心库）**：**不建议在当前阶段考虑**；会引入前端/运行时重构，违背“不默认迁移技术栈”，且与现有 Windows v0.1.0 稳定目标冲突。只有负责人明确以长期单一 UI/逻辑栈为战略目标，并完成独立架构论证后才进入评估。
- **不推荐**：为共享而共享、默认迁移 Flutter/KMP/Rust、在无实测时以竞品包体/宣传性能做排期。

## 5 证据与未验证项

- **本轮已执行（只读）**：`python android/tests/check_parser.py` → `PASS shared 10-line fixture and 6 routing cases`；`python android/tests/check_a09.py` → 6 套 237 项通过（core 51、batch 33、queue 104、index 14、exit 16、document 19）。两者使用 `JAVA_HOME` 指向的 JDK 17 进行 JVM 测试，未涉及 Android framework/设备。
- **APK 只读核对**：`build/a11/Link-A11-android.apk` 2,796,316 B，SHA-256 `1c6c3f6f06487b91a3df59532529559789f6fe1887e14aa9e2c8ddda634b6647`；103 ZIP 条目；仅 `libandroidx.graphics.path.so` 4 个 ABI；ELF PT_LOAD p_align=16384 且 STORED 数据偏移均 16KB 对齐。`android/checks.json` 仍属 A10（2,752,068 B），不可用于证明 A11。
- **未验证/阻塞**：真实站点/账号、真机/模拟器 A11、远程依赖更新、候选库许可证与包体/性能被标为“待测/待核验”，不形成实测结论；候选路径 2/3/4/6 均未做原型构建或设备运行。

## 6 相关发现索引（详见 `.tmp/engineering-audit/parts/findings-AI-04.json`）

- `XPLAT-001`（P1）能力/契约不对称；`XPLAT-002`（P2）共享样本窄；`XPLAT-003`（P2）命名/冲突/去重规则分叉；`XPLAT-004`（P1）恢复/持久化语义差距；`XPLAT-005`（P2）错误/重试分叉；`XPLAT-006`（P2）网盘协议双轨；`XPLAT-007`（P2）日志/脱敏未共享；`XPLAT-008`（P2）候选路径缺实测；`XPLAT-009`（P2）UI 状态/文案重复；`XPLAT-010`（P2）Android 缺少对等私网/重定向安全校验。
