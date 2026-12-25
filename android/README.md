# Link Android A11 · 0.11.0-a11（实验性伴生端，Compose + Material 3 Expressive）

> **实验性状态说明**：本目录是独立演进的 Android 伴生端，不参与 Windows 桌面安装包构建，当前代码版本为 `versionCode 11 / 0.11.0-a11`（见 `build.gradle.kts`）。下文 A10/A09 等段落保留为各阶段的历史验收记录，其中 A10 的文件哈希与包名对应历史 A10 构建，不代表当前 A11 产物。

Android 10 及以上内测，优先沿用 A01 开发签名（当前 versionCode 11）。本版基于 **Kotlin + Jetpack Compose + Material 3 Expressive（material3 1.5.0）** 重构移动端界面，复用 A09 纯 Java 下载与队列内核。

## 通用 HTTPS 文件下载（当前源码新增，未打入已发布正式 APK）

- 新增底部「文件」标签（`MainTab.FILES`）与顶部「文件」入口（`GeneralDownloadScreen.kt` / `GeneralDownloadController.kt` / `GeneralDownloadManager.java`）。
- 复用 `RangeFile`（强 ETag 断点恢复与重定向校验）与 `GeneralStore`/`Publication`（MediaStore `IS_PENDING` 无覆盖发布，目录为 `Download/LumaFiles/`），独立 `SharedPreferences` 命名空间 `linkGeneralPrefs` 与任务目录 `filesDir/general-transfers/`，不污染视频任务索引 `TaskIndex`。
- 支持 HTTPS 直链单任务确认、批量粘贴去重（保留 query 差异）、暂停/继续/取消与批量操作、任务优先级、单任务与全局动态限速（`TokenBucket`）、仅 Wi-Fi、并发任务预算、应用重启后断点保留与历史恢复，以及可选 SHA-256 完整性校验（校验失败不发布）。
- **安全边界**：遵循 Android 默认 `usesCleartextTraffic="false"`，仅接受 `https://` 链接（明文 HTTP 提示不支持，不放宽全局明文策略）；不引入 aria2（E01 准入 C，原生引擎满足业务目标且无外部可执行程序维护负担）；功能总开关关闭后旧任务与已下载文件保留。
- **纯 JVM 测试**：`python -B android/tests/check_general_download.py`（共享契约夹具 `tests/fixtures/contracts/general-download-v1.json` 与 Windows 端共用，另含回环下载取消与断流恢复测试），并已加入 `offlineJvm` 门禁列表。

## A10 · Material 3 Expressive + Gemini 式交互重构
1. **视觉与动效体系**（[LinkTheme.kt](compose/app/link/mobile/ui/theme/LinkTheme.kt)）：接入 `MaterialExpressiveTheme` 与 `MotionScheme.expressive()` 弹簧物理动效；Android 12+ 支持壁纸动态取色（Material You），Android 10/11 回退至 Gemini 风格蓝紫浅色与深色（Dark Mode）色调层级，启用 Edge-to-Edge 与等宽数字排版（`tnum`）。
2. **Gemini 式工作台与自适应画布**（[MainActivity.kt](compose/app/link/mobile/MainActivity.kt)、[GeminiWorkspace.kt](compose/app/link/mobile/ui/components/GeminiWorkspace.kt)）：手机端提供拇指区底部胶囊输入框（`粘贴并识别`/`清空`/`识别链接`）与平静空白引导页；当批量直链出现时自动展开底部常驻汇总条（全选/取消全选/查看汇总）；平板与折叠屏（`>= 840dp`）自动切换为左工作台 + 右实时任务队列双栏画布。
3. **无闪烁状态流与波形任务页**（[LinkViewModel.kt](compose/app/link/mobile/LinkViewModel.kt)、[TasksSurface.kt](compose/app/link/mobile/ui/components/TasksSurface.kt)）：以 `StateFlow` 与 `LazyColumn`（按 `id` 固定键）替代旧 View 轮询重建；使用 M3E `LinearWavyProgressIndicator` 波形进度条与 `ContainedLoadingIndicator`，分段式 `SingleChoiceSegmentedButtonRow` 筛选「全部 / 未完成 / 已完成」，并支持新任务入队自动平滑顶置。
4. **安全与交互升级**（[PanBrowserSheet.kt](compose/app/link/mobile/ui/components/PanBrowserSheet.kt)、[DialogsAndSheets.kt](compose/app/link/mobile/ui/components/DialogsAndSheets.kt)）：123 云盘弹窗升级为 `ModalBottomSheet`（保留 `SecureFlagPolicy.SecureOn` 防截屏且令牌仅驻留会话内存），B 站分集/画质选配升级为底部抽屉选择器；所有直链「仅 Wi-Fi」与「加密保存」延续默认关闭。

## A09 · 稳态加固、错误归因与业务层解耦
1. **传输与断点稳态**：`TransferService` 接入 `ActiveHandle` 句柄，点击暂停或后台超时触发即刻 `disconnect()` + 唤醒等待，暂停实测 0.61s 内断开连接；任务结束清理单线程中断标志防止队列中毒；`仅 Wi-Fi` 识别非计费 Wi-Fi-over-VPN；`RangeFile` 显式跟随最多 6 跳 HTTPS 重定向并保留 `Range`/`If-Range`、拒绝 HTTPS→HTTP 降级与含用户信息重定向，区分 `408/429/5xx` 瞬时自动重试与 `401/403/404/410` / 空间不足（`LowSpaceException`/`ENOSPC`）立即失败，`ErrorMapper` 统一映射脱敏中文错误提示。
2. **命名、合并与交互防误触**：`DocumentCopy` 改用保后缀头部截断与前导点安全清洗，提供 `urlFileName` 与 B 站分集描述文件名 `biliPartFileName`；`ShareParser` 剥离链接末尾中英文标点与外围成对括号，补充 `mkv/aac/gif` 直链识别；`JoinTracks` 采用 1 MiB 起步动态缓冲并拦截异常清理残片。任务页改为原地更新状态文案与进度条，不重建正在点击的按钮；新建页增加「粘贴并识别」「清空」及底部常驻批量汇总条（含全选/取消全选，逐项选项仍默认关闭）；取消 `restore()` 对 `hasWindowFocus()` 的误拦截，强停/重启中断页显示本地已缓存断点大小。
3. **无界面核心层解耦**：抽离纯 Java 模块 [LinkPlanner.java](src/app/link/mobile/LinkPlanner.java)、[TaskSnapshot.java](src/app/link/mobile/TaskSnapshot.java) 与 [ErrorMapper.java](src/app/link/mobile/ErrorMapper.java)，与 [ShareParser.java](src/app/link/mobile/ShareParser.java)、[DirectBatch.java](src/app/link/mobile/DirectBatch.java)、[TransferQueue.java](src/app/link/mobile/TransferQueue.java)、[RangeFile.java](src/app/link/mobile/RangeFile.java)、[DocumentCopy.java](src/app/link/mobile/DocumentCopy.java) 共同构成 UI 无关内核，供后续 Kotlin + Jetpack Compose + Material 3 Expressive 重构直接复用。

## A08 · 批量直链、队列管理与长队列恢复
识别结果中，普通 HTTPS 媒体直链和 123 文件直链的卡片会多出「加入批量选择」。勾选后页面底部出现汇总入口，确认前先列出将新增的文件数、重复项数和不可下载项数，并说明本次是否启用「仅使用 Wi-Fi」或「加密保存此直链」。两项默认关闭；未勾选时不保存链接。取消不会入队，重复点确认只新增有效且不重复的项。B 站、有效 Dropbox 单文件和系统选择器文件仍按各自卡片单独下载，不进批量汇总。

任务页把「排队中」「传输中」「已暂停」分开显示。排队项在轮到前可立刻暂停，前序任务结束后不会被自动启动；暂停项可继续或移除。批量操作只有「全部暂停」「全部继续」「移除空闲任务」，只作用于排队与暂停项，已完成的文件和旧版系统下载不受影响。

排队与暂停只在当前进程内有效。进程被系统结束后，加密直链可在任务卡手动「恢复下载」，未保存链接和授权文件会提示重新导入或重新选择。断点续传仍要求强 ETag 与已保存内容摘要一致，断点间隔上限约 16 MiB。

本版在 Android 11 x86_64 模拟器用本机 HTTPS 合成样本验收：覆盖升级保留 8 条记录；批量汇总只新增 2 项；96 MiB 文件强停后从 73 MiB、重启后从 21 MiB、断网恢复后从 11 MiB 续传，成品 SHA-256 与样本一致。记录见 [build/a08/checks.json](../build/a08/checks.json)。[Android 15 前台服务超时](https://developer.android.com/develop/background-work/services/fgs/timeout)仍需独立的 Android 15 环境验证，本轮未取证；真机与真实网盘账号同样未验。

## A07 · 网络与后台任务
普通媒体直链、123 文件直链可单独勾选「仅使用 Wi-Fi 下载此文件」。默认关闭。启用后绑定当前 Wi-Fi 网络，无可用 Wi-Fi 时最多等待两分钟，超时后需要手动继续。该选项会随加密直链的恢复保留。重新导入时请重新勾选。此设置不覆盖网页解析、开放平台、系统文件选择器或其他任务。下载中显示近期速度、已传大小和已知总量。

123 云盘弹窗新增「从系统选择文件」，只适用于系统选择器可见的文件提供方。未登录真实网盘。服务收到后台超时回调后请求停止，等待旧写入结束后再释放该任务。未实测 [Android 15 前台服务时限](https://developer.android.com/develop/background-work/services/fgs/timeout)。

## 恢复下载
识别普通 HTTPS 文件直链或 123 文件直链后，可自行勾选「加密保存此直链，重启后可继续」，默认关闭。使用 [Android Keystore](https://developer.android.com/privacy-and-security/keystore) 中的 AES 密钥，按任务标识绑定 GCM 密文。任务完成或移除时从任务索引清除密文。只有链接按此方式加密，任务名称和状态仍可见。

进程退出后打开「下载任务 → 未完成 → 恢复下载」。需要手动点击。链接过期或密钥不可用时重新导入。系统选择器、B 站、Dropbox 和 123 开放平台临时地址不提供此选项。未完成的 123 开放平台新任务可在任务卡重新连接，再选择文件。遇到 401 或 403 时可直接重新授权，令牌仍只用于当前会话。

支持强校验的文件从约 1 MiB 开始写入断点，间隔逐渐增加至约 16 MiB。恢复时校验已保存前缀，可在校验中暂停。实际能否接续还取决于服务器响应。
 
## 123 云盘个人文件
在新建下载中选择「连接 123 云盘」，输入本人已有的开放平台 Access Token。请勿输入登录密码、网页 Cookie 或开发者密钥，也不要在聊天、日志或截图中分享令牌。进入目录后可以翻页，选择非空文件并确认下载。目录页只显示本页未删除的普通文件和文件夹。

本次连接只请求文件列表和下载地址。令牌仅保存在会话内存中，关闭弹窗、旋转重建界面或开始下载后结束会话。结束会话不会撤销平台上的令牌。下载服务只接收临时地址和必要的任务信息，保存之前检查文件长度。切换令牌后同一文件可能被视作新任务。地址过期请重新连接并选取文件。暂不支持空文件以及下载服务拦截的 HTML、JSON 响应。

这是已有令牌的内测入口，未接入一键登录、转存或普通分享站内选文件。目录和下载地址接口使用模拟响应验证，未实测真实账号。协议参考 [开放平台接入说明镜像](https://github.com/25class/123Open-Docs) 和 [OpenList 的 123 开放平台实现](https://github.com/OpenListTeam/OpenList/tree/main/drivers/123_open)。

- B 站多分集视频支持「多选分集」按集号（如 2、8、60）或标题筛选勾选，勾选默认全不选；筛选时保留已选分集并明示「其中 N 集被筛选隐藏」，单次最多提交 50 集，取消不入队。未实现之前该能力标 FUTURE，现在见 [增量验收](../docs/plans/android-next/BILI-MULTI-RESULT.md)。
## 使用
- 链接下载在发起连接或重试时如无可用网络，最多等待 2 分钟。期间可暂停，超时后可手动继续。网络恢复可能使用移动数据。系统选择器任务由文件提供方处理网络。
- 新建下载 → 网盘与设备文件 → 选择文件。支持系统文件选择器中可见的网盘与本机文件。一次最多选 20 个，核对名称和大小后点保存。网盘是否出现取决于对应应用的系统文件集成和登录状态。没有接入的网盘请使用官方页面。
- 授权文件按选择器返回的地址去重。原文件更新后，如需再保存，请先移除旧记录。文件选取授权可能失效，重新选取即可。此类任务暂停后从头读取，原进程退出后需重新选择。保存期间可能使用移动数据。
- 下载任务可按未完成、已完成筛选，每页显示 20 条，支持加载更多。已完成的任务可打开文件或仅移除记录。移除记录不会删除成品。
- B 站支持公开 BV、av 详情页与部分短链。选择分集和画质。支持单文件 MP4 和 H.264 + AAC 分轨自动合并。只显示可用轨道，多个视频片段、加密视频和登录内容暂不支持。地址过期时重新解析。
- 123 云盘支持 vip.123pan.cn 的 HTTPS 文件直链。普通百度、夸克、123 分享可手动复制提取码、转到官方页面选文件。百度和夸克暂不支持账号接入。请勿向他人发送含私密地址或提取码的截图。
- 保留 Dropbox 公开单文件与常用媒体直链。MEGA 与 PikPak 仅本地分类。
- 新任务由前台服务串行下载，应用切到后台仍可运行。Android 13 及以后会申请通知权限。文件保存到 Download/Link，合并期间需为临时音视频和成品预留空间。旧版系统下载任务仍可查看。
- 任务卡可暂停和继续。未选择加密保存时，原进程退出后需重新导入原链接。强 ETag、地址、文件长度、已保存内容摘要和范围响应符合条件时才接续。弱校验、链接变化、服务器忽略范围或断点损坏时重新下载。暂停或失败后可以移除未完成任务，确认后清理对应的私有断点和临时文件。

## 构建
使用 JDK 21（Gradle 构建）+ JDK 17 或 21（离线检查）、Gradle 9.4.1、AGP 9.1.0、Android SDK（compileSdk 37 / targetSdk 35）、Build Tools 36.0.0、Python 3.12。`android/build.py` 不内置任何开发者机器专属路径，调用前须显式设置：

- `ANDROID_HOME`（或在 `android/local.properties` 中写 `sdk.dir=...`）：Android SDK 路径，需已安装 Build Tools `36.0.0`。
- `JAVA_HOME`：JDK 21 路径（AGP 9.1 / Gradle 9.4 要求）。
- 已提供 Gradle 9.4.1 Wrapper，发行包 SHA-256 见 [Wrapper 配置](gradle/wrapper/gradle-wrapper.properties)。依赖已缓存时，在仓库根运行以下命令。尚未填充缓存时需要先准备发行包、SDK 与依赖。Lint 将新增警告作为错误，既有 11 项记录在 [基线](lint-baseline.xml)，禁止为消除新错误直接覆盖基线。

    $env:LUMA_PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
    .\android\gradlew.bat -p android --offline offlineJvm lintDebug assembleDebug runtimeInventory
    .\.venv\Scripts\python.exe -B android/tests/check_publication.py
    .\.venv\Scripts\python.exe -B android/tests/check_recovery.py

[Android 15 独立模拟器验收记录](../docs/plans/engineering-audit/ANDROID-DEVICE-REVIEW.md)包含独立测试包的构建、强停演练与未验证范围。

在仓库根目录运行：

    python android/tests/check_parser.py
    python android/tests/check_range.py
    python android/tests/check_a08.py
    python android/tests/check_a09.py
    python android/build.py

`android/build.py` 调用 Gradle 构建并开启 R8 压缩与资源裁剪，默认 Dev 优先使用 `.tmp/a01/debug.keystore`，缺失时使用 SDK Debug 身份。正式 Release 缺材料即失败。[构建、签名和迁移](RELEASE.md) · [安装、权限与隐私说明](INSTALL-AND-PRIVACY.md) · [A11 本地验收](a11/checks.json) · [运行时依赖清单](RUNTIME-NOTICES.md)。当前产物为 `build/a11/Link-A11-android.apk`（每次构建后哈希以实际文件为准）。历史 A10 包（`build/a10/Link-A10-android.apk`）的 2,752,068 字节与哈希记录仅对应 A10 验收。源码包不含密钥、Gradle 本地缓存或测试证书。

## 复核
A10 在 Android 11 x86_64 模拟器（`LinkX`，`-P 5089`）覆盖 A09（`versionCode 9 → 10`），已加密任务与「恢复下载」按钮完整保留。独立测试包（`app.link.mobile.fixture`）验证：Gemini 引导页与深色模式渲染、123 云盘安全 `ModalBottomSheet` 开关、剪贴板粘贴/清空、常驻批量条与默认不勾选、302 跳转与 503 重试成品 SHA-256 一致、HTTP 404/403 明确报错、下载中 `LinearWavyProgressIndicator` 实时渲染与 0.66s 暂停断连、排队项自动接续完成、强停显示「已缓存断点 18.9 MB / 96.0 MB」并从 19,791,872 字节续传完成 96 MiB 样本。记录见 [build/a10/checks.json](../build/a10/checks.json)。复测可运行 `python android/tests/fixture_https.py build --work .tmp/a10/fixture` 与 `serve --work .tmp/a10/fixture`。

A09 在 Android 11 x86_64 模拟器（`LinkX`，`-P 5089`）覆盖 A08 保留已加密记录与「恢复下载」入口。独立测试包（`app.link.mobile.fixture`，`classes.dex` 与交付包一致）通过剪贴板粘贴/清空、底部常驻批量条、302 跳转（`A08-batch-one.mp4`）、503 瞬时重试（`A08-batch-two.mp3`）、404/403 中文错误卡片显示、0.61s 暂停即刻断连、紧邻排队项 `A08-queue-three.webm` 自动接续完成、强停显示「已缓存断点 24.3 MB / 96.0 MB」并从 25,427,968 字节续传完成 `A07-synthetic.mp4`，四份成品 SHA-256 全部一致。记录见 [build/a09/checks.json](../build/a09/checks.json)。复测可运行 `python android/tests/fixture_https.py build --work .tmp/a09/fixture` 与 `serve --work .tmp/a09/fixture`（含 `/redir/`、`/transient503/`、`/denied403.mp4`、`/missing404.mp4`）。

A08 在 Android 11 x86_64 模拟器上覆盖 A07 保留 8 条记录（7 已完成、1 未完成）。批量输入 3 条受支持直链加 1 条普通分享时，汇总显示「将新增 2 个文件／重复 1 项／不可下载 1 项」，取消后任务数不变，确认后只新增 2 项，再次确认显示「将新增 0 个文件」。独立测试包与交付包 classes.dex 哈希相同，交付包不含密钥或测试证书。

96 MiB 合成二进制仅用 mp4 后缀触发直链识别，不能播放。强停后加密直链可从 73 MiB 手动恢复；模拟器重启后重新导入同一链接从 21 MiB 续传；关闭 Wi-Fi 保留移动数据时进入「等待 Wi-Fi · 最多 2 分钟」，恢复后从 11 MiB 自动续传；停服务后回到重新导入提示。四份成品 SHA-256 与夹具清单一致。记录见 [build/a08/checks.json](../build/a08/checks.json)。

Android 15 真实前台服务超时无法在 Android 11 模拟器触发，服务退出规则由离线 ServiceExitChecks 覆盖，真实超时仍未取证。

使用本机 OpenSSL 和 Android 模拟器复测时，运行以下命令。第二条在前台提供本机回环服务，可用 Ctrl+C 停止。

    python android/tests/fixture_https.py build
    python android/tests/fixture_https.py serve
    python android/tests/fixture_https.py list

夹具提供四个样本：A07-synthetic.mp4（96 MiB，A07 沿用）、A08-batch-one.mp4（1 MiB）、A08-batch-two.mp3（约 2 MiB）、A08-queue-three.webm（8 MiB）。清单写入 .tmp/a08/fixture/samples.json，含各样本 SHA-256。仅安装 .tmp/a08/fixture/build/a08/Link-A08-android.apk 到隔离模拟器，按需分享 https://10.0.2.2:18443/ 下的样本名。禁止将测试包或 .tmp 下的密钥作为交付物。

A06 在 Android 11 模拟器覆盖 A05。断网创建加密直链任务，在开始传输前强停，冷启动后手动恢复，MDN 样片哈希一致。JVM 本地回环测试另行验证中途快照续传、取消校验和 65 MiB 文件断点间隔。123 接口模拟检查 20 项。未验证真机大文件中途强停、真实网盘账号或 Android 15 前台服务超时。

A06 的 PanChecks.java 使用模拟连接，不需要账号。将其与 Pan123、DocumentCopy、PublicMedia、ShareParser、JoinTracks、Sources 一同编译为 DEX 并打包 check.zip，推送到模拟器 /data/local/tmp 后运行以下命令。

    adb shell "CLASSPATH=/data/local/tmp/check.zip app_process /system/bin app.link.mobile.PanChecks"

A05 在 Android 11 模拟器覆盖 A04 后旧记录保留。断网提交 MDN 公开样片任务，回桌面恢复网络后自动完成，SHA-256 与原样本相同。另一条任务断网等待时暂停，继续后熄屏联网，熄屏状态下已核对成品哈希。此项不覆盖真机网络切换和长时间休眠。

MediaChecks.java 与 Sources、ShareParser、JoinTracks 和 PublicMedia 一同编译并转为 DEX 后，在 Android 模拟器通过 app_process 加载以获得框架原生库。传入三个路径，分别为已授权的 H.264 分轨文件、AAC 分轨文件和新 MP4 输出路径。使用 python android/tests/check_mux.py video.mp4 audio.m4a joined.mp4 --ffmpeg <FFmpeg路径> 比较两轨解码摘要。检查记录见 checks.json。

A04 在 Android 11 模拟器上验证了系统选择器本机多选、样本内容、历史记录、筛选和移除记录。没有使用真实网盘账号。

A03 已在 Android 11 x86_64 模拟器验证覆盖安装、公开列表画质切换、MDN 公开样片后台传输及分轨样片合并。断流为 JVM 本地回环测试。未做真机锁屏、Android 15 时限、真实网盘文件、B 站实际下载成品或复杂时间轴的全面验收。
