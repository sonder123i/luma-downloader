# 08 · Android A11 正式开发准备度审计

- **审计日期**：2026-12-24（+08:00）
- **基线**：`E:\link`，`main` / `7349831`；`android/` 标注为 A11（`versionCode 11 / 0.11.0-a11`），`docs/NEXT.md` 明确 A11 仍为开发签名、未验真机/升级/真实账号/竞品同机对测。未改动任何 Android/Windows 源码与配置；未构建 APK、未启动模拟器/真机/应用。
- **范围**：原任务第 10 节全部检查项（Gradle、签名、Manifest、生命周期、后台/前台服务、通知、UIDT、WorkManager、锁屏、进程死亡、存储/SAF/MediaStore、Keystore、隐私、深色/无障碍/大字体/平板折叠屏、安装升级、应用内更新、厂商兼容、真机测试缺口）。
- **方法**：静态阅读 `android/build.gradle.kts`、`settings.gradle.kts`、`gradle.properties`、`build.py`、`AndroidManifest.xml`、`proguard-rules.pro`、全部 Kotlin/Java 源码与资源；只读解析现有 A11 APK（ZIP/ELF 结构、SHA-256）；本轮复跑 JVM 离线检查（`check_parser.py`、`check_a09.py` 均通过）；核对官方 Android 开发文档（见第 1 节，访问日期 2026-12-24）。
- **局限**：无真机/模拟器运行、无真实账号、无真实站点/网盘、无 APK 重构建；A11 没有对应版本的 `android/checks.json`（现存记录属 A10）。**本报告不把离线 JVM 检查、历史模拟器记录或静态对齐说成真机证据。**

## 0 总体结论

**A11 是结构清晰的实验性原型，可复用大量纯 Java 内核与静态正确的清单/存储边界，但不具备“独立公开产品”的发布准备度。** 最关键的阻断/优先项：

1. **发布配置未就绪（P1）**：`targetSdk 35` 已低于 Google Play 自 2026-08-31 起要求的 API 36（`AND-001`）；Release 仍使用开发签名，缺密钥会回退 debug 或自动生成开发密钥，构建脚本含开发调试口令且依赖 `.tmp/a01/debug.keystore`（`AND-002`）；无 Gradle Wrapper、JDK 版本未校验、`compileSdk 37` 依赖 `suppressUnsupportedCompileSdk`（`AND-003`）。
2. **可靠性与恢复（P1）**：进程死亡后除加密直链外任务参数全丢；MediaStore `IS_PENDING=0` 发布完成到索引 `commit` 之间存在崩溃窗口且无启动对账（`AND-004`）。Android 15 `dataSync` 前台服务 6 小时/24 小时限制与 `onTimeout` 仅离线/JVM 逻辑覆盖，真机未验（`AND-005`）。
3. **验证缺口（P1，BLOCKED）**：全部现有行为证据为 Android 11 x86_64 模拟器（A01–A10）与本轮 JVM 离线检查，缺 Android 10 最低版本、Android 15/16、国内厂商 ROM、真实账号/长视频/锁屏/升级/无障碍真机记录（`AND-012`）。
4. **可复用资产（事实）**：纯 Java 内核（`ShareParser`、`LinkPlanner`、`DirectBatch`、`RangeFile`、`TransferQueue`、`TaskExit`、`TaskSnapshot`、`TaskIndex`、`DocumentCopy`、`ErrorMapper`、`PublicMedia`/`Pan123` 模拟检查）可无设备测试；A11 APK 2,796,316 B，4 个 native `.so` 均为 16KB 对齐（静态验证），MediaStore `Download/Link` + `IS_PENDING` 与 Keystore AES-GCM 设计符合官方模型；深色模式/动态取色、基础 Compose 可访问描述与 48dp 触控目标已有实现但未真机验证（`AND-006`–`AND-010`）。

## 1 官方资料核验（访问日期均为 2026-12-24）

| 主题 | 官方文档 | 核验要点（与 A11 对照） |
|---|---|---|
| 前台服务 6h/24h 超时 | https://developer.android.com/develop/background-work/services/fgs/timeout | 目标 Android 15+ 的 `dataSync`/`mediaProcessing` 24 小时内合计 6 小时；到限调用 `Service.onTimeout(int,int)`，未及时 `stopSelf()` 抛异常；回到前台重置计时；额度耗尽后台再启动抛 `ForegroundServiceStartNotAllowedException`。A11 targetSdk 35 适用，已实现 `onTimeout` 但未真机验证 |
| 前台服务类型 | https://developer.android.com/develop/background-work/services/fgs/service-types | Android 14+ 每项 FGS 必须声明类型与对应权限；`dataSync` 需 `FOREGROUND_SERVICE_DATA_SYNC`，无额外运行时权限；Android 15+ 不得从 `BOOT_COMPLETED` 启动 `dataSync`（A11 无开机接收器）。A11 清单已声明 |
| UIDT（用户发起的数据传输任务） | https://developer.android.com/develop/background-work/background-tasks/uidt | 官方术语为 **user-initiated data transfer (UIDT) job**（不是 UIDT 通知/服务）；API 34+；须 `JobScheduler` 任务、`JobService` + `RUN_USER_INITIATED_JOBS`、`JobInfo.Builder.setUserInitiated()`、`setNotification()`，只在用户可见时调度；无官方 Jetpack 支持库；低版本回退 FGS。用户于任务管理器按“停止”会立即杀进程且不回调 `onStopJob`。A11 未使用（非缺陷，属备选） |
| WorkManager 长任务适用条件 | https://developer.android.com/develop/background-work/background-tasks/persistent/how-to/long-running | WorkManager 长时 worker 通过 `setForeground()` 使用 FGS，Android 16 起可能耗尽应用 job 配额；官方建议用户发起的数据下载考虑 UIDT 而不是默认迁入 WorkManager。A11 未引入 WorkManager |
| 通知运行时权限 | https://developer.android.com/develop/ui/views/notifications/notification-permission | Android 13+ `POST_NOTIFICATIONS` 为运行时权限；未授权仍可启动 FGS，但通知可能不出现在通知抽屉（任务管理器仍可见）。A11 已声明并在入队时请求，缺解释/降级说明 |
| 共享媒体与分区存储 | https://developer.android.com/training/data-storage/shared/media | Android 10+ 写自有 `MediaStore.Downloads` 不需要存储权限，使用 `DISPLAY_NAME` + `RELATIVE_PATH` + `IS_PENDING`；不能直接改其他应用归属文件。A11 实现匹配（无 WRITE_EXTERNAL_STORAGE） |
| Android Keystore | https://developer.android.com/privacy-and-security/keystore | 密钥材料不进入应用进程，`AndroidKeyStore` 生成 AES 密钥；密钥不随备份/卸载保留。A11 `ResumeLink` 使用 AES-256-GCM + AAD=任务 id |
| 16 KB 页兼容 | https://developer.android.com/guide/practices/page-sizes | Android 15 起支持 16KB 页设备；targetSdk 35+ 的 64 位应用须支持，Google Play 自 **2027-02-01** 起拦截不兼容更新；纯 Java/Kotlin 默认支持但建议设备验证；`zipalign -c -P 16 -v 4` 检查。A11 静态对齐通过（第 2 节），无设备验证 |
| Google Play 目标 API | https://developer.android.com/google/play/requirements/target-sdk | 自 **2026-08-31** 起新应用与更新须 target API 36（Android 16），可申请延至 2026-11-01。A11 targetSdk 35 已不满足；若仅侧载/国内分发需产品明确渠道决策 |
| Android 15 行为变更 | https://developer.android.com/about/versions/15/behavior-changes-15 | targetSdk 35 默认边到边（Material3 组件自动处理 insets）；`dataSync` 后台 6h/24h 限制；`BOOT_COMPLETED` 限制等。A11 已 `enableEdgeToEdge` + Material3 Scaffold |

> 说明：以上官方页面只用于核验平台规则/术语，不构成对 A11 在该版本设备上行为的实测证据。

## 2 构建、签名与产物准备度

| 检查项 | 当前实现（证据） | 状态 | 结论/缺口 |
|---|---|---|---|
| Gradle Wrapper | 仓库无 `android/gradlew`、`gradlew.bat`、`gradle/wrapper/*`；`build.py:36-55` 依次找 wrapper → `GRADLE_HOME` → `~/.gradle/wrapper/dists/gradle-9.4.1-bin/*` → PATH | 未发现实现 | 干净机器/CI 不可复现；缺 wrapper 与官方校验 |
| Gradle / AGP / 插件 | AGP 9.1.0、Kotlin Compose 插件 2.3.10、Gradle 9.4.1（文档）；`settings.gradle.kts` 使用 `FAIL_ON_PROJECT_REPOS`；`gradle.properties` 设置 `android.suppressUnsupportedCompileSdk=37.0` | 部分实现 | compileSdk 37 超出 AGP 声明支持需抑制；升级策略未定义；`lint.abortOnError=false`（`build.gradle.kts:68-70`）使 lint 不阻断 |
| JDK / Android SDK 探测 | `build.py:12-33` 读 `ANDROID_HOME`/`ANDROID_SDK_ROOT`/`local.properties` 并校验 `build-tools/36.0.0/apksigner.bat`；`JAVA_HOME` 只检查 `bin/java.exe` 存在，未校验 Java 版本（文档要求 JDK 21；当前环境 `JAVA_HOME=D:\Java\jdk-17.0.16+8`、`ANDROID_HOME` 未设置、`local.properties` 不存在） | 部分实现 | 版本漂移风险；本轮无法按 README 复现官方构建 |
| Java / Kotlin 版本 | Java 11 source/target；Kotlin `jvmTarget JVM_11`；无 toolchain 断言 | 已有实现 | 未验证与 JDK 17/21 构建矩阵；不构成错误但需固定 |
| Kotlin / Compose 依赖 | Compose UI/Foundation/Animation 1.12.0、material3 1.5.0、material3-window-size-class 1.5.0、lifecycle 2.9.4、core-ktx 1.18.0、activity-compose 1.10.1 | 已有实现 | 版本较新且均从 Maven 解析；未引入版本目录；`material3-window-size-class` 已声明但代码未使用 |
| 包名 / applicationId | `namespace=app.link.mobile`；`applicationId` 由 `-PlinkAppId` 默认 `app.link.mobile`；测试包 `app.link.mobile.fixture` 历史存在 | 部分实现 | 默认占位式域名的归属与品牌固定方案未定；`build.py` 默认同值 |
| versionCode / versionName | `versionCode 11`、`versionName "0.11.0-a11"` 硬编码在 `build.gradle.kts:18-19`；`checks.json` 仍写 0.10.0-a10/code 10 | 部分实现 | 无自动递增/一致性校验；A11 产物无对应版本清单 |
| buildTypes | Release：`isMinifyEnabled=true`、`isShrinkResources=true`、默认 R8 + `proguard-rules.pro`；Debug 未开启压缩；两者均指向 `dev` 签名 | 部分实现 | 无 release 专用签名/字段差异；R8 mapping/符号化流程未记录 |
| 签名与缺失时行为 | `signingConfigs.dev` 优先 `../.tmp/a01/debug.keystore`，不存在则 `initWith(debug)`；`build.py:71-78` 在 `.tmp/a01/debug.keystore` 不存在时用 `keytool` 生成 RSA2048 开发证书；别名/口令为硬编码开发默认值；`apksigner verify` 不核对证书指纹/Subject；README 明确沿用 A01 开发签名 | 部分实现 | 开发签名不可发布；缺正式密钥不 fail-closed；异签升级不兼容；签名文件在 gitignore 的 `.tmp` 中（当前本机存在） |
| 原生库与 ABI | A11 APK 仅 4 个 `lib/androidx.graphics.path.so`（arm64-v8a、armeabi-v7a、x86、x86_64），均来自 AndroidX Compose 依赖；无自定义 NDK/FFmpeg/pan-engine 库；无 `abiFilters`/splits | 已有实现（静态） | 当前 4 ABI 均含；未做各 ABI 真机安装/运行；未来引入原生引擎需重新评审 ABI、16KB、许可 |
| 16 KB 页 | 只读解析 APK：4 个 `.so` ELF `PT_LOAD` 对齐 `0x4000`（16384），ZIP STORED 数据起始偏移均为 16384 整数倍；`build.py` 只做 `zipalign -c 4`，无 `-P 16` 校验；无 16KB 设备测试 | 已有实现（仅静态验证） | 当前静态符合；需补构建门禁与设备/模拟器冒烟（`AND-010`） |
| APK 体积（可核实来源） | `build/a11/Link-A11-android.apk` = 2,796,316 B（SHA-256 `1c6c3f6f06487b91a3df59532529559789f6fe1887e14aa9e2c8ddda634b6647`），103 ZIP 条目，`classes.dex` 2,477,976 B，`resources.arsc` 148,280 B，4 个 `.so` 约 37KB；`android/checks.json` 的 2,752,068 B 属 A10 | 已有实现（静态核实） | 不据此推算引入运行时/引擎后的体积；A11 无新 checks 记录 |
| 签名/安装产物 | 只用 apksigner verify 与 zipalign -c 4 作为构建后检查；无安装/升级/发布工作流 | 部分实现 | CI 无 Android 任务；正式签名与升级演练缺失（`AND-011`） |

## 3 Manifest、组件与权限

- **权限**（`android/AndroidManifest.xml:2-6`）：`INTERNET`、`FOREGROUND_SERVICE`、`FOREGROUND_SERVICE_DATA_SYNC`、`POST_NOTIFICATIONS`、`ACCESS_NETWORK_STATE`；无存储权限（符合分区存储写自有 MediaStore 要求）；无 `WAKE_LOCK`/`WifiLock`、无 `RUN_USER_INITIATED_JOBS`、无 `RECEIVE_BOOT_COMPLETED`。
- **组件**：`MainActivity` `exported=true`，含 `MAIN/LAUNCHER` 与 `ACTION_SEND` + `text/plain`（`:11-22`）；`TransferService` `exported=false`、`foregroundServiceType="dataSync"`（`:10`）。无其他导出组件/Provider/Receiver。
- **应用级**：`allowBackup="false"`、`usesCleartextTraffic="false"`、`roundIcon`、`label=@string/app_name`（`:7-9`）；无 `networkSecurityConfig`（默认信任系统 CA；`usesCleartextTraffic=false` 阻断明文 HTTP）。
- **分享入口**：`MainActivity.onCreate(saved==null)` 与 `onNewIntent` 处理 `ACTION_SEND`；`handleIncomingShareText` 将文本截断 16384 字符、切到 CREATE、保存到 `SavedStateHandle` 并立即 `identify`（只解析，不自动入队）。仅文本分享，无图片/多文件；`singleTop` 下热分享由 `onNewIntent` 处理。
- **风险/缺口**：`SavedStateHandle["input"]` 保存原始分享文本（可能含私密链接/提取码），见 `AND-006`；未验证冷启动/热启动/旋转/进程重建时的行为与重复 intent 处理。

## 4 生命周期、Compose 状态与进程死亡

- **Activity/Compose**：`MainActivity` 使用 `by viewModels()` 的 `LinkViewModel`（`AndroidViewModel`）；`setContent` 内 `collectAsStateWithLifecycle()` 收集 `StateFlow`；`DisposableEffect` 监听 `ON_RESUME`（`startTicker`、`refreshTasks`）/`ON_PAUSE`（`stopTicker`）；`LaunchedEffect` 收集一次性事件（Toast/权限/打开 URI 或外部链接）。`BackHandler` 仅在窄屏 TASKS 页回 CREATE。
- **状态保存**：`SavedStateHandle` 保存 `tasks`、`input`、`parsed`、`filter`、`limit`（`LinkViewModel.kt:188-195`）；`panSession`/`panHistory`/`panJob` 为 ViewModel 实例字段；`LinkViewModel.panSession` 在 `dismissPanSheet`/`onCleared`/开始下载时释放。README:42 声称“旋转重建界面…结束会话”，但 ViewModel 跨配置变更保留，实际旋转不会结束会话（`AND-006`）。
- **进程死亡恢复**：队列状态/待执行 `Intent` 在 `TransferService.pending` 内存；仅 SharedPreferences 键落盘（`id.name/time/状态/file/sealed/wifi/pan/doc`），`ResumeLink` 密文可让直链恢复；B 站/Dropbox/123/SAF 参数不落盘，状态卡提示重新导入/选择/连接。**发布-索引崩溃窗口**：先 `update(IS_PENDING=0)`，后查实际名称并 `commit()` 索引（`TransferService.java:446-457`），中间死亡会留下 MediaStore 成品与缺失/过期任务记录；无启动对账（`AND-004`）。
- **复用判断**：`viewModels()` + `StateFlow` + 纯 Java `TaskSnapshot` 是可保留的稳定基础；`SavedStateHandle`/会话边界与发布对账需修改，任务计划持久化是正式产品前置工作。

## 5 前后台执行、通知、锁屏与 UIDT/WorkManager

- **当前后台模型**：`TransferService` `onStartCommand` 调用 `startForeground(31, notification, FOREGROUND_SERVICE_TYPE_DATA_SYNC)`，单线程 `ExecutorService` 串行下载；`CHECKPOINT` 等通过 `RangeFile` 写私有目录；`onTimeout(startId,fgsType)` 置 `timedOut/closing/aborted`、`abortAllActive()`、发送“后台下载已暂停”通知并 `stopSelf()`（`:471-479`）；`onDestroy` 用 `ServiceExit.idle/aborted` 决定保留暂停还是清队列（`:488-509`）。**离线测试**：`QueueChecks` 104 项、`ServiceExitChecks` 16 项（本轮 `check_a09.py` 通过）；**真机未验证**。
- **Android 15 限制（官方）**：targetSdk 35 命中 `dataSync` 6 小时/24 小时总限额；A11 用户每次从可见 Activity 发起，首次从后台运行有 6 小时额度，回到前台重置；额度耗尽后再从后台启动会抛异常。`onTimeout` 实现路径在真实系统上是否被调用/足够快停止、Sticky 行为与重启恢复未验证（`AND-005`）。
- **锁屏下载**：无 `WAKE_LOCK` 或 `WifiManager.WifiLock`；`wifiOnly` 通过 `Network.openConnection` 绑定 Wi-Fi/非计量 VPN 网络，无网络最多等 2 分钟（`TransferService.java:277-300`）；README 只有 A05 Android 11 模拟器熄屏记录，A11 无新真机记录。锁屏/Doze/厂商省电下能否持续、CPU 是否休眠、Wi-Fi 是否掉线**待真机**。
- **通知**：创建低重要性渠道 `transfers`；`POST_NOTIFICATIONS` 在入队/批量确认事件请求（SDK>=33）；拒绝后 FGS 通知可能只在任务管理器可见（官方说明）——A11 无降级/解释/设置入口。完成通知在队列最后一项完成时发送（`queue.activeCount()<=1`）。
- **UIDT**：未实现；官方名称为 user-initiated data transfer (UIDT) job，API 34+，需 `RUN_USER_INITIATED_JOBS`、`JobService`、`setUserInitiated()`、通知；免 App Standby 配额但用户任务管理器停止会直接杀进程。仅适合作为后续长下载备选并需真机原型；低版本仍需 FGS 回退。
- **WorkManager**：未引入；官方说明长时 worker 依赖 FGS，Android 16 起可能耗尽 job 配额，不推荐将长下载整体迁入。仅适合未来的可延迟同步/清理类任务（若引入需评估 FGS 类型与配额）。
- **厂商兼容**：无任何 ROM 适配/专有权限引导；全部历史证据为 AOSP Android 11 x86_64 模拟器；国内厂商后台清理/锁屏/安装兼容**未取证**。

## 6 文件存储、MediaStore、SAF 与清理边界

- **私有暂存**：`filesDir/transfers/<id>/primary|audio|joined.mp4|*.checkpoint`（`TransferService.java:383-385`，`RangeFile.java:145`）；未完成任务 `discard` 校验 id 为 64 位 hex、无 `.file` 记录、持有写入者门闩（`queue.remove`）、拒绝符号链接/子目录后删除文件并清 TaskIndex 键（`:84-107`），有 `DocumentChecks`/`TaskIndexChecks` 覆盖基础逻辑（无设备）。
- **成品发布**：`ContentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI)`，设置 `DISPLAY_NAME`、`RELATIVE_PATH=Download/Link`、MIME（按后缀或 octet-stream）、`IS_PENDING=1`；写完 `update(IS_PENDING=0)`；查询回读实际 `DISPLAY_NAME`；写入索引 `.name`/状态/`.file`；失败 finally 删除未发布 MediaStore 条目（`:412-464`）。符合官方分区存储模型（minSdk 29，不需要存储权限）。
- **SAF/用户文件**：`OpenMultipleDocuments("*/*")`，每次最多 20 个，拒绝非 `content` scheme；用 `ContentResolver.query` 取 `_display_name`/`_size`；`TransferService` 读取内容 URI 复制到 MediaStore；读取权限通过 Intent `FLAG_GRANT_READ_URI_PERMISSION` 临时传递，未调用 `takePersistableUriPermission`；进程死亡后需重新选择（README 明示），这是能力边界而非静默失败。
- **空间检查**：`ensureSpace` 用 `dir.getUsableSpace()` 判断 `needed + 16MiB`（下载/合并）或 `+8MiB`（发布/文档）；`RangeFile` 在获取输出流前再查 `checkSpace(remaining)`；内部暂存与 MediaStore 默认卷同属用户数据分区时覆盖同一剩余空间，但**未验证外置/可适配存储/厂商多卷与同时多任务的空间竞争**；`join` 与发布期间存在双份空间峰值。
- **风险**：发布成功→索引写成功之间崩溃（`AND-004`）；私有目录清理失败时 `discard` 已移除队列条目且不恢复（当前实现返回 false，保留目录，但队列项已删）；真机需验证。
- **缺失文件/记录**：`alreadySavedBlocking` 打开 `.file` URI 校验，若已移除则删除 `.file` 并将状态改“原文件已移除，可重新下载”；`forget` 移除记录键但不删 MediaStore 成品；旧版 `DownloadManager` 记录只读展示/移除偏好。

## 7 Keystore、隐私与日志

- **Keystore**：`ResumeLink` 别名 `link.resume.v1`，AES-256-GCM，无用户认证/StrongBox；`seal(id,url)` 用任务 id 作 AAD 与 IV/ciphertext Base64 拼接存 SharedPreferences `$id.sealed`；`open` 校验同一任务 id/AAD。密钥不可导出，`allowBackup=false` 防密文备份；密钥丢失/卸载重装后无法解密，UI 提示重新导入。**未验证**：真机 Keystore 生成/重启/锁屏/密钥重置/Android 多用户；无离线 JVM 测试（framework 依赖）。
- **隐私边界**：无 `android.util.Log`/`println`/`printStackTrace` 调用；错误通过 `ErrorMapper` 固定中文模板输出（不拼接异常原文，`CoreChecks` 有断言），任务索引不存 URL（只存 `.sealed` 密文/名称/状态）；`PanBrowserSheet` 使用 `SecureFlagPolicy.SecureOn` 防截屏，令牌输入 `PasswordVisualTransformation` + 长度上限 8220，会话只在 ViewModel 内存且不存偏好；分享/粘贴输入只用于当次解析与入队 Intents（不写盘）。但 `SavedStateHandle["input"]` 会保存原始输入（见 `AND-006`）；无日志脱敏/诊断导出能力（与 Windows `logsafe.py`/`diagnostics.py` 不对等，`XPLAT-007`）。
- **通知内容**：显示文件名、来源/状态文案（如“直链 · 仅 Wi-Fi”“下载中 · 进度”），无 URL/令牌/提取码；`PanBrowserSheet` 显示 `entry.name` 与大小。错误 `ErrorMapper` 不包含响应原文。**未取证**：真机通知栏截屏、锁屏通知可见性、Android 13 拒绝权限后的展示。

## 8 深色模式、无障碍、大字体与自适应布局

- **深色模式/主题**：`LinkExpressiveTheme(darkTheme = isSystemInDarkTheme())`（`LinkTheme.kt:144-163`）；SDK>=31 使用 `dynamicLightColorScheme/dynamicDarkColorScheme`（壁纸取色），否则回退自定义 Gemini Light/Dark；`MaterialExpressiveTheme` + `MotionScheme.expressive()`；`res/values-night/styles.xml` 提供启动主题。A10 `checks.json` 记录模拟器浅/深色渲染，**A11 未重新截图验证**；未测对比度、动态取色真机、手动切换/动画降级。
- **无障碍**：令牌输入有 `semantics { contentDescription = "访问令牌" }`，刷新按钮有描述；多数图标 `contentDescription=null` 但均伴随文字标签；按钮多数 `defaultMinSize(minHeight>=48.dp)`；`PanBrowserSheet` 返回按钮 44dp；`Surface(onClick=...)` 列表项无显式 Role/描述。**风险**：`CheckOptionRow` 外层 `Row.clickable` + 内层 `Checkbox(onCheckedChange)` 嵌套可点区域，读屏可能重复/触发歧义；无 TalkBack/Accessibility Scanner/键盘焦点/语义测试。
- **大字体**：Typography 使用 sp 随系统缩放；主要页面用 `LazyColumn`；但 PanBrowserSheet 文件列表固定 `height(360.dp)` 且名称/标题 `maxLines=1 + Ellipsis`，分集选择 `maxLines=1`，在 200% 字体/横屏/小高度设备可能过度截断。无 Compose UI 测试验证。
- **平板/折叠屏**：`BoxWithConstraints` 以 `maxWidth >= 840.dp` 切换窄屏底部导航 vs 宽屏左输入(0.45)+右任务(0.55)双栏；`material3-window-size-class` 依赖已加入但未使用；无 `WindowLayoutInfo`/铰链/折叠姿态/窗口尺寸变化处理；宽屏 `widthIn(max=...)` 限制内容宽。checks.json 明确“>=840dp 平板/折叠屏”为未验证项；A11 未重测。手机横屏可能仍按窄屏处理（宽度是否达 840dp 取决设备/密度）。

## 9 安装升级、应用内更新与国内厂商

- **安装升级**：`versionCode 11`/`versionName 0.11.0-a11` 为开发签名配置；A10 记录在 Android 11 x86_64 模拟器从 A09（code 9）覆盖安装 A10 保留加密任务与“恢复下载”；A11 未做升级验证。无正式签名两版升级、异签拒绝、降级、卸载重装数据边界记录。
- **应用内更新**：未发现任何版本检查、更新下载或安装器代码（Android 目录无 update/updater 模块）；Windows 端的 `update_check.py`/`update_manifest.py` 不适用于 APK。需产品明确分发渠道（Play 内更新/商店/侧载手动更新）；若做 Play In-App Updates 需接入 Play Core 并验证；若侧载需处理“未知来源安装”权限与签名一致性。
- **国内厂商兼容**：无厂商适配；只有 AOSP Android 11 x86_64 模拟器证据。OSS 调研引用竞品 Link v2.7.1 的 vivo/OPPO 安装兼容反馈，本项目**未取证**；至少需要 1–2 台国内厂商真机验证全新安装、同签升级、损坏包拒绝、锁屏/后台保活/省电策略与文件管理器可见性。

## 10 测试体系与真机缺口

**本轮实际执行（只读/离线）**

- `python android/tests/check_parser.py` → `PASS shared 10-line fixture and 6 routing cases`（JDK 17 JVM，无设备）。
- `python android/tests/check_a09.py` → 6 套全部通过：core 51、batch 33、queue 104、index 14、exit 16、document 19（合计 237 项，JDK 17，无设备）。
- 备注：本轮未运行 `check_range.py`、`check_a08.py`、`MediaChecks`/`PanChecks`/`check_mux.py`（需特定 JDK/Android framework/模拟器环境）；历史 A03–A10 模拟器记录见 `android/README.md:75-103` 与 `android/checks.json`，**均不属 A11 产物**。

**离线可覆盖（已有纯 Java 解耦，值得复用）**

- 分享解析与路由：`ShareParser`、`LinkPlanner`、`Sources`、`DirectBatch`、`ErrorMapper`、`TaskSnapshot`、`TransferQueue`、`ServiceExit`、`TaskIndex`、`DocumentCopy`、`RangeFile`（JVM 回环 HTTP）、`Pan123`/`PublicMedia`（Android org.json 环境下的模拟响应检查）、`JoinTracks`（需真实 MediaMuxer/模拟器与样片，`MediaChecks` 可选参数）。
- 缺口：`ResumeLink`（Android Keystore）、`TransferService`/`Lifecycle`/Compose 无自动化测试；`check_*.py` 未接入 Gradle 或 CI（`.github/workflows/` 无 Android 任务）；`android/checks.json` 仍为 A10 数据；A11 APK 哈希/证书/截图/模拟器结果未归档；`lint { abortOnError=false }` 且无 Lint/detekt/ktlint/Compose Test 门禁。

**必须真机/设备验证清单（当前 BLOCKED/未取证）**

1. 新装/同签升级/异签拒绝/换正式签名迁移（Android 10、13、15、16 至少各一台）。
2. 分享入口：微信/浏览器/视频 App 分享文本与短链、冷启动/热启动、旋转/分屏/进程重建；输入与 SavedStateHandle 隐私边界。
3. B 站公开多 P：选集/画质切换/过期地址重解析/合并；长视频（>1 小时、多 B 帧）与截断/损坏反例的 `MediaMuxer` 成品完整性。
4. 断点恢复：强停/杀进程/Android 15 `onTimeout`/断网/切 Wi-Fi↔蜂窝/服务器忽略 Range/弱 ETag/长度变化；非加密来源（B 站、123、Dropbox、SAF）进程死亡后的行为与提示。
5. 锁屏/Dose/厂商省电下长下载；仅 Wi-Fi 等待 2 分钟与恢复。
6. 123 开放平台/系统文件提供方的真实授权小文件、令牌失效、分页、目录与权限撤销（真实账号需用户授权，BLOCKED）。
7. MediaStore 保存：同名自动改名、重启后打开、移除记录不删成品、`IS_PENDING` 发布崩溃对账、低空间/只读/多卷。
8. Keystore 加密恢复全链路、清除数据/重装/密钥失效错误路径与防截屏。
9. 深浅色/动态取色/200% 字体/横屏/平板/折叠屏/TalkBack；国内厂商 ROM 兼容。

## 11 准备度评估矩阵与发现索引

完整逐项矩阵（要求/依据、当前实现、证据、状态、缺口、验证方式、风险备注）见 `data/android-readiness.csv`（35 行，状态枚举：已有实现并有测试证明 / 已有实现但证据不足 / 部分实现 / 未发现实现 / 不适用 / 未取证）。本报告对应机器可读发现（`.tmp/engineering-audit/parts/findings-AI-04.json`）：

| 编号 | 优先级 | 主题 | 关键证据 |
|---|---|---|---|
| `AND-001` | P1 | targetSdk 35 < Play API 36（2026-08-31 生效） | `android/build.gradle.kts:12-20`；官方 target-sdk 页 |
| `AND-002` | P1 | 开发签名用于 Release、缺密钥回退/自动生成 | `build.gradle.kts:32-59`；`build.py:70-78` |
| `AND-003` | P2 | 无 Wrapper、JDK/工具链未固定、compileSdk 37 抑制、lint 不阻断 | `build.py:12-55`；`gradle.properties:5` |
| `AND-004` | P1 | 进程死亡丢任务参数；发布成功到索引写崩溃窗口 | `TransferService.java:183-187,446-457`；`LinkViewModel.kt:1128-1148` |
| `AND-005` | P1 | Android 15 dataSync 6h/24h 限制、无 UIDT/WorkManager 评估、无 WakeLock | `TransferService.java:153-155,277-300,471-479`；官方 FGS timeout/UIDT 页 |
| `AND-006` | P2 | SavedStateHandle 存原始输入；旋转会话保留与 README 不符 | `LinkViewModel.kt:188-195,259-310,212-218`；`README:42` |
| `AND-007` | P2 | 无障碍/大字体/平板折叠屏静态缺口与无 UI 测试 | `GeminiWorkspace.kt:758-778`；`PanBrowserSheet.kt:204-250` |
| `AND-008` | P2 | 无 Gradle/CI 测试、checks.json 仍为 A10 | `android/tests/check_a09.py`；`android/checks.json`；`.github/workflows/` |
| `AND-009` | P3 | 中文硬编码、无资源国际化/英文 | `res/values/strings.xml`；`ErrorMapper.java:9-39` |
| `AND-010` | P3 | 16KB 仅静态验证、构建无 `-P 16` 门禁 | `build.py:95-102`；APK `.so` 结构检查 |
| `AND-011` | P2 | 安装升级/应用内更新/国内厂商路径未建立 | `build.gradle.kts:15-20`；`checks.json:44-50` |
| `AND-012` | P1（BLOCKED） | 真机证据缺口与 A11 验收版本错配 | `android/README.md:75-103`；`checks.json:82-89` |

**A11 可直接复用项**：纯 Java 解析/路由/队列/断点/文档命名内核与离线测试；`MainActivity`+`ViewModel`+`StateFlow` 的 Compose 骨架；`RangeFile` 强 ETag/断点规则；`Pan123` 会话内存令牌与响应校验；`ResumeLink` Keystore AES-GCM 设计；MediaStore `IS_PENDING` + `Download/Link` 发布与 SAF 只读授权；`TaskSnapshot` 的未完成动作/断点提示结构。
**发布前必须先解决**：`AND-001`、`AND-002`、`AND-004`、`AND-005`、`AND-012`（以及 `AND-003`/`AND-008` 的构建与测试门禁、`AND-011` 的签名升级方案）。**不得将 A11 实验原型作为可发布产品**；当前公开材料中的真实验收结论需待真机/真实账号证据补齐后重做。
