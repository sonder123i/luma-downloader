# A11 验收环境盘点与设备演练准备（TASK-012 第一批 · R012 返工修订）

> 2026-12-24 R012 局部返工：保留原盘点与 40 条用例，补齐安装包/网络/证书前提、恢复条件、成对执行与可核对观测点；旧交接 `handoff-012.md` 原封不动。修订前 `a11-environment.md` SHA-256 `4b9240b3bf4a04a16ad1a19d1f7f0fac6a4f36eccf4de4b850c43e765d6ca823`、`a11-cases.csv` SHA-256 `f3302626292fac675f67af21f4f76294bae909077520273f76f373b600b52021`（改前快照存 `.tmp/batch-2/R012/` 随机子目录）；本轮仅改手册与 CSV，不操作设备、不生成密钥/夹具包/APK、不启动服务。

2026-12-24 · 仓库 `E:\link` · 基线 `main@7349831` · 仅只读盘点与文档/矩阵准备

**结论：准备工作离线通过（R012 返工后仍为仅准备工作，不代表任何设备用例通过）。** 本轮完成了 A11 源码预期、现存 APK、SDK 现有目录、旧 A10 历史与本轮设备边界的盘点，并交付 40 条可执行/受阻明确的验收用例；**未获设备操作授权，真机与模拟器结果全部为 NOT_RUN 或 BLOCKED（本轮 4 条 NOT_RUN、36 条 BLOCKED），不代表 A11 实机通过，也不代表可以发布。**

## 0. 边界、基线与目标文件

- 开工 `git rev-parse --short HEAD` = `7349831`，与任务预期一致；未切换、重置或修改分支。
- 开工既有工作树变更（属于其他会话或既有底稿，未触碰）：`docs/NEXT.md`、`docs/README.md` 为已修改；`docs/plans/engineering-audit/` 下审计文档、数据、其他任务卡为既有未跟踪文件。
- 本单只新增白名单内三个文件：本文件、`docs/plans/engineering-audit/batch-1/a11-cases.csv`、`docs/plans/engineering-audit/batch-1/handoff-012.md`；临时输出仅在 `.tmp/batch-1/012/` 的独立子目录，不纳入交付。开工时三个目标文件均不存在（NEW）。
- 未安装软件、未联网下载、未启动产品或模拟器、未执行 `adb`/列设备/读 `local.properties`/读 AVD 私有数据、未复制或重签 APK、未解包执行、未重建或上传；未访问账号、剪贴板、私人媒体或私密链接；未运行 `git add/commit/stash/restore/reset/clean/push`。
- 本轮不修改 `android/checks.json`、`android/README.md`、`android/tests`、现存 APK 或测试包；A10 证据仅作历史引用。
- R012 只修改白名单内 `docs/plans/engineering-audit/batch-1/a11-environment.md`、`docs/plans/engineering-audit/batch-1/a11-cases.csv` 并新增独立交接 `docs/plans/engineering-audit/batch-2/handoff-R012.md`；未改原交接或公共文档，未执行 `fixture_https.py`，未生成证书/夹具包/APK、未启动任何服务或设备操作。

## 1. 源码预期（静态读取，不代表 APK 实测或设备行为）

| 项目 | 源码/文档预期 | 依据与边界 |
|---|---|---|
| 包名与版本 | 默认 `applicationId` 为 `app.link.mobile`（可被 Gradle 属性 `linkAppId` 覆盖）；`versionCode 11`；`versionName 0.11.0-a11` | `android/build.gradle.kts:8-20`；实际包名/版本以 §2 APK 实测为准 |
| SDK 范围 | `minSdk 29`（Android 10 最低）；`targetSdk 35`（Android 15）；`compileSdk 37` | `android/build.gradle.kts:12-19`；打包时的 SDK 以 §2 为准 |
| 签名配置 | `debug` 与 `release` 都绑定 `signingConfigs.dev`；`dev` 在 `../.tmp/a01/debug.keystore` 存在时使用该开发密钥，否则回退 debug 签名 | `android/build.gradle.kts:32-58`；正式签名、发布密钥与 targetSdk 决策属 TASK-004，尚未实现；禁止把开发签名结果当正式签 |
| 权限与安全 | `INTERNET`、`FOREGROUND_SERVICE`、`FOREGROUND_SERVICE_DATA_SYNC`、`POST_NOTIFICATIONS`、`ACCESS_NETWORK_STATE`；`allowBackup=false`；`usesCleartextTraffic=false` | `android/AndroidManifest.xml:2-9`；离线夹具须走 HTTPS 本机回环 |
| 组件与入口 | `TransferService`：`exported=false`、`foregroundServiceType=dataSync`；`MainActivity`：`exported=true`、`singleTop`，含 MAIN/LAUNCHER 与 SEND `text/plain` | `android/AndroidManifest.xml:10-22`；收到分享文本后进入识别流程，见 `MainActivity.kt:151-168` |
| 已实现功能预期 | B 站公开内容支持单分集与画质选择（状态为单个 `selectedPartIndex`）；批量直链；已加密直链手动「恢复下载」；仅使用 Wi-Fi；SAF 系统选择器文件；任务筛选「全部/未完成/已完成」；宽度 `>=840dp` 显示双栏工作台 | `android/README.md` A07–A10 段；`LinkViewModel.kt:62,647-746,956-960`；`MainActivity.kt:178-180` |
| 尚未实现/后续项 | B 站多选第 2/8/60 集、筛选隐藏已选后保留选择与计数；发布-索引对账（TASK-001）；正式签名候选、同签双版本与异签拒绝测试包（TASK-004/TASK-003） | `20-INDEPENDENT-REVIEW.md`、`18-TASK-CARDS.md` TASK-001/004；用例标 FUTURE/BLOCKED，不把愿望当当前缺陷 |
| 前台服务时限 | `TransferService.onTimeout` 收到系统回调后停止服务并保存提示；Android 15 对 targetSdk 35 的 `dataSync` 适用后台累计 6h/24h 规则；真实自然超时未在真机验证 | `TransferService.java:471-479`；`docs/plans/ANDROID-OSS-RESEARCH.md` §4；只设计验证，不承诺永不终止 |
| 夹具边界与包型 | 既有 96 MiB 合成二进制仅用于传输/强停/摘要核对，**不是可播放样片**；普通包 `app.link.mobile` 不含测试证书信任，**不能直接使用**本地回环夹具；`fixture_https.py` 另建隔离夹具包 `app.link.mobile.fixture`（独立应用 ID，本地证书 CN/SAN=10.0.2.2、时效一天，服务只监听宿主 `127.0.0.1:18443`，仅模拟器可经 `10.0.2.2` 访问）。现有 A07 样本 96 MiB 按 64 KiB 节流 0.06 秒约 `1536 × 0.06 ≈ 92 秒` 传完，`serve` 循环约 1800 秒，均不能支撑自然 6 小时；超过 1 小时双轨样片与截断反例本轮未准备 | `android/tests/fixture_https.py:21-36,55-103,165-205`；`android/AndroidManifest.xml:1-24`；`android/build.gradle.kts:8-58`；相关用例已按 §2.1 包型区分 |

### 1.1 关键源码核对（R012 复核，静态读取）

- 夹具构建与验证边界：`android/tests/fixture_https.py:21-31` 定义样本与节流 `A07-synthetic.mp4`（96 MiB，0.06 秒/64 KiB，约 92 秒完成）；`:55-98` 复制 android 到临时 work，生成一天有效本地证书（CN/SAN=`10.0.2.2`），写 `@xml/fixture` 仅信任 `@raw/fixture` 的网络安全配置，追加 `--app-id app.link.mobile.fixture` 构建；`:167-171` 在带 Range 且 `If-Range != tag` 时直接返回 412；`:193-204` HTTPS 服务只监听宿主 `127.0.0.1:18443`，循环 `time.monotonic() + 1800` 后结束。原包 `android/AndroidManifest.xml:1-24` 无测试证书/`networkSecurityConfig`，`android/build.gradle.kts:8-58` 仅配置正常的 `app.link.mobile` 应用与开发签名，均不能证明普通包可连接本地夹具。
- 超时与恢复条件：`TransferService.java:181-187` 在收到请求时保存 `id.sealed`、`id.wifi`、名称与状态；`:471-479` 的 `onTimeout` 置 `timedOut/closing/aborted`、abort 活动连接、通知并 `stopSelf()`；`:225-247` 在收尾时因 `aborted` 移除 `pending`/队列条目并写入 `ServiceExit.notice(timedOut)`。`TaskSnapshot.java:90-96` 中未完成卡片只有在 `!hasPending && sealed != null` 时显示「恢复下载」（`canRestoreSealed`）；未加密保存无 `sealed` 时只能显示重新导入/检查断点提示。`LinkViewModel.kt:1128-1148`（单项）与 `:1150-1198`（批量）用 `ResumeLink.open(id, sealed)` 解密、校验 `sha256Key(url)==id` 且为 HTTPS 后重新入队，解密失败提示「本机无法解密，请重新导入原链接。」。因此 A11-027 的「恢复下载」前提必须包含勾选加密保存及有效密文；未保存分支只能重新导入，不能混算。
- 续传与响应分支：`RangeFile.java:149-162` 读取并校验 `.checkpoint`/前缀；`:173-176` 从已保存偏移发 `Range` 与 `If-Range`；`:204-214` 仅在 206 且当前 URL 哈希、强 ETag、Content-Range 均匹配时续传；200 且无 Content-Range 重置偏移从头下载完整内容；416 或校验不符 206 重置偏移重试；412 等落入 `HttpStatusException`（`:56-62` 的 `retryable` 仅 408/429/5xx，412 不自动重试），由 `ErrorMapper.java:21-28` 提示「来源返回异常（HTTP 412），请刷新链接。」。故 A11-026 不能要求 412 一定自动重下，需区分安全失败与服务器提供完整新内容的从头下载。
- 样本进入合并路径：生产入口仅 `TransferService.java:396-403` 在请求带第二音轨（`audio` extra，B 站 DASH 双轨）时调用 `JoinTracks.join`；`android/tests/MediaChecks.java` 与 Sources、ShareParser、JoinTracks、PublicMedia 一同编译转 DEX 后在 Android 模拟器通过 `app_process` 加载运行（`android/README.md:101`，使用框架 `android.media` 的 MediaExtractor/MediaMuxer，见 `JoinTracks.java:3,71,80`），仅当传入三个路径时才直接调用 `JoinTracks.join` 并只检查输出文件非空（`MediaChecks.java:83-86`），属 Android 框架直接调用，不经过应用任务判定。应区分桌面 JVM、Android 框架直接调用、应用任务端到端、外部解码比对四种证据：现有直接调用入口可用于合并组件验证，但不能证明应用任务会拒绝截断，且本轮未实测。尚无已登记专用测试入口让授权长双轨样本真正进入应用任务流程，A11-036/037 因此保持受阻，不能把外部工具检出截断当作应用已拒绝截断。

## 2. 现存 APK 实测（仅只读静态检查）

仅定位 `build/a11/Link-A11-android.apk`；未复制、重签、解包执行、重建或上传。

| 检查项 | 工具/方式（只读） | 实测结果 | 边界 |
|---|---|---|---|
| 文件大小与摘要 | 文件属性、SHA-256 读取 | `2,796,316` 字节；SHA-256 `1c6c3f6f06487b91a3df59532529559789f6fe1887e14aa9e2c8ddda634b6647` | 仅此现存文件；不代表与当前源码逐字对应 |
| ZIP 条目 ABI | Python 标准库只读 ZIP 目录 | 共 103 条目；存在 `lib/` 下 4 个 ABI 目录：`arm64-v8a`、`armeabi-v7a`、`x86`、`x86_64` | 未解压、未执行；ABI 存在不能替代 ELF/16 KB 页兼容与设备运行验证 |
| 包名与版本 | `E:\AndroidSdk\build-tools\36.0.0\aapt.exe dump badging`（exit 0） | `package name='app.link.mobile'`；`versionCode='11'`；`versionName='0.11.0-a11'`；`sdkVersion:'29'`；`targetSdkVersion:'35'`；`compileSdkVersion='37'` | 只提取任务允许字段；不复制标签/身份等其余输出 |
| 签名校验 | `E:\AndroidSdk\build-tools\36.0.0\apksigner.bat version` = `0.9`；`verify --verbose --print-certs`（经 `cmd.exe`，JDK 17 环境；exit 0） | `Verifies`；v1 `false`、v2 `true`、v3 `false`、v3.1 `false`、v4 `false`；Signer #1 公有证书 SHA-256 `a9c2bf81f7472858a066aeff1c727d7f2751fa24e4bbb28da14082c616950f6c`；证书 DN 匹配 `CN=Android Debug` → **开发签名标志 = 是** | 只记录方案、证书摘要与开发标志；不记录完整证书、DN 文本、密钥或配置；验签只证明包未被改动，不证明来源可发布 |
| ZIP 对齐 | `E:\AndroidSdk\build-tools\36.0.0\zipalign.exe -c -P 16 -v 4`（exit 0） | 末行 `Verification successful` | 仅 ZIP 对齐与 16 KB 页提示检查；**不能代替 ELF 段对齐检查，也不能代替设备安装/运行验证** |
| 工具可用性 | `command -v` 与目录核对 | 当前 Git Bash `PATH` 上未找到 `aapt/apksigner/zipalign`；`E:\AndroidSdk\build-tools\{34.0.0,35.0.0,36.0.0}` 各自含 `aapt.exe`、`aapt2.exe`、`apksigner.bat`+`lib/apksigner.jar`、`zipalign.exe`；本单使用 36.0.0 完整路径 | 未安装任何工具；`ANDROID_HOME`、`ANDROID_SDK_ROOT` 当前 shell 为空，`JAVA_HOME` 指向 JDK 17；SDK 位于 `E:\AndroidSdk` |
| 未做项 | — | 未做 ELF 16 KB 段检查、未安装/启动、未验证真实签名/升级兼容 | 需在后续设备演练与 TASK-004 中补证 |

### 2.1 用例 → 安装包 / 网络 / 证据分组表（R012 新增）

**原包与本地测试证书不混用**：§2 现存 APK 只含 `app.link.mobile` 业务代码与系统信任配置，`AndroidManifest.xml` 未声明 `networkSecurityConfig`、ZIP 未含夹具证书；因此原包无法通过本地自签夹具的 TLS 校验，“夹具服务运行”绝不证明原包能连接。夹具包是独立 `applicationId`，不能覆盖升级原包，其结果也不能算作原包完整验收。普通网络或真实 B 站样本不默认可用仅信任本地证书的夹具包；实体机不能使用 `10.0.2.2`（仅模拟器宿主别名），在未获得经授权的可达测试端点与配套测试包前一律记受阻。**禁止**对公网开放夹具、关闭 TLS 校验或导入系统根证书。

| 包型/样本标识 | 用例 ID | 包名、构建来源与版本/哈希 | 网络路径与证书有效期核验 | 所需授权与边界 | 证据与可归因原包 |
|---|---|---|---|---|---|
| `P-ORIG` | A11-001–005、A11-012、A11-038 | 原开发签 A11 包：`app.link.mobile`，`build/a11/Link-A11-android.apk`，`0.11.0-a11`/versionCode 11，SHA-256 `1c6c3f6f06487b91a3df59532529559789f6fe1887e14aa9e2c8ddda634b6647`，开发签证书 SHA-256 `a9c2bf81f7472858a066aeff1c727d7f2751fa24e4bbb28da14082c616950f6c`（来源 `android/build.py` + 设备现成产物，仅静态核对） | 普通互联网与系统信任；不得接入仅信任本地测试证书的夹具包路径（A11-012 走真实公开 B 站网络）；不要求本地证书；记录设备系统时间 | 设备操作授权；正式发布仍需 TASK-004，不把开发签当正式签；A11-004/005 环境分别待提供 | 脱敏安装/启动/任务截图、包 SHA-256、versionCode/Name、设备 API/ABI；**可归因原包**（仅限现存文件，不证明与当前源码逐字对应、ELF 16 KB 或设备可运行） |
| `P-FIXTURE` | A11-009–011、A11-015–030（030 为实体机变体，当前受阻）、A11-034–035、A11-039–040 | 隔离夹具包：`app.link.mobile.fixture`，由 `android/tests/fixture_https.py:55-98` 复制 `android/` 到临时 work，改 label 与 manifest 加 `@xml/fixture`，用 `build.py --app-id app.link.mobile.fixture` 输出到 `<work>/build/a11/Link-A11-android.apk`；`versionCode 11 / 0.11.0-a11`，**当前未生成、未登记摘要** | 仅模拟器：`10.0.2.2:18443` → 宿主 `127.0.0.1:18443`；本地自签 CA 证书 `CN=10.0.2.2`、SAN `IP:10.0.2.2`、**有效期一天**（`-days 1`）；`network_security_config` 仅信任 `@raw/fixture`，不信任系统 CA；执行前核对模拟器/设备时钟与证书 `notBefore/notAfter`，过期需在授权隔离目录重新生成并重新登记 | 设备操作授权 + 显式批准的夹具构建/密钥生成与回环服务运行授权（本轮均未执行）；独立应用 ID，不覆盖原包；不得用于真实账号/普通公网样本（只信任本地证书）；实体机无授权可达端点时受阻 | 另记实际包 SHA-256、证书 SHA-256 与有效期、构建来源/命令、业务代码或 DEX 差异比对及局限（若与 A11 原包 `classes.dex` 不同，需列出差异并说明仅证明夹具构建行为）；**不可归因原包**，传输成功不能记作原包完整验收 |
| `P-INJECT` | A11-031–033 | 后续注入测试包：由 TASK-001 提供测试构建，`applicationId`/版本/包哈希/证书执行前登记为可识别测试包（不得覆盖原包或混入原包验收；当前不存在） | 按其登记的网络信任配置使用隔离回环/受控夹具（若走本地夹具则证书主机 10.0.2.2、一天有效并同样核对）；仅隔离 API 35 设备 | 负责人/主控批准 TASK-001 故障注入构建与设备授权；禁止改交付包业务语义 | 注入点触发阶段日志、构建来源、包/证书摘要、注入包与原包差异局限；**不可归因原包** |
| `P-RELEASE` | A11-006 | 正式签名候选包：`app.link.mobile`（TASK-004 切换后的正式签候选；包名以 TASK-004 决策为准，当前未提供）；版本/包哈希/证书 SHA-256 执行前登记 | 普通互联网/系统信任；隔离 API 35 模拟器且无同包名应用 | 负责人正式签名/分发决策与设备授权；禁止用开发签替代 | 证书 SHA-256（不含完整证书/密钥）、签名方案、版本、脱敏安装/启动截图、包哈希；独立于开发签证据 |
| `P-UPGRADE` | A11-007–008 | 升级/异签测试包：A11-007 为 TASK-004 升级链（依赖 TASK-003 构建基线）提供的同证书 SHA-256、versionCode 递增 v1<v2 的 `app.link.mobile`；A11-008 为 TASK-004 提供的同包名异签 A/B 包；版本/包哈希/证书摘要执行前登记 | A11-008 仅隔离模拟器；A11-007 若在实体机续传需经授权的可达 HTTPS 测试端点与匹配证书（标准夹具的 `10.0.2.2` 与一天本地证书对实体机不可用，也不得公网开放/关闭校验/装系统根证书） | 设备授权 + TASK-004 提供隔离候选；不得重签现存 APK、不得使用/暴露真实发布密钥 | 两包证书摘要对比、versionCode、包哈希、记录/成品保留截图与 Range 摘要；**不可归因原包** |
| `P-FUTURE` | A11-013–014 | 后续功能版本 `app.link.mobile` 包（多选/筛选保留尚未实现，包名/签名/版本/哈希待后续候选登记；不得用当前 A11 冒充） | 按后续候选登记的网络路径与证书核验；仅隔离 API 35 环境 | 设备授权 + 后续版本实现并登记候选 | 后续版本构建与版本/哈希记录；当前不可执行，不记为当前缺陷 |
| `P-TRUSTED` | A11-036–037 | 需另备可信样本（非现成 APK 独立类别）：超过 60 分钟授权/自制双轨媒体（H.264 视频 + AAC 音频独立轨，尾部可识别画面/声音标记）及截断反例，记录来源/授权、轨道时长、截断位置与 SHA-256；应用安装包须按实际入口另行登记（`P-ORIG`/`P-FIXTURE`/`P-INJECT` 之一） | 授权公开网络或经批准的可达端点；若用本地夹具须另登记夹具包/证书；离线解码/ffprobe 类核对不联网下载 | 样本授权与设备授权；**必须明确专用测试入口使样本真正进入应用 `JoinTracks`**：当前仅 `TransferService.java:396-403` 在请求含第二音轨（B 站 DASH 双轨）时调用，`android/tests/MediaChecks.java` 经编译转 DEX 后在 Android 模拟器通过 `app_process` 运行（`android/README.md:101`），仅三参数时直接调用 `JoinTracks.join` 并只检查输出非空（`:83-86`），属 Android 框架直接调用、不经过应用任务判定，不能替代应用任务端到端证据且本轮未实测；无入口时受阻 | 样本授权/摘要、源与成品轨道测量、进入 `JoinTracks` 的专用入口与任务日志、应用自身任务状态/提示；**外部工具检出截断不记为应用已拒绝截断**；桌面 JVM、Android 框架直接调用、应用任务端到端与外部解码比对四种证据分开记录，仅能证明核对方法或合并输出，不能替代应用完整拒绝判定 |

**证书/夹具包执行前核对（后续授权时做，本轮不执行）**：只读核对包 SHA-256 与 `apksigner` 证书摘要/有效期，读取夹具证书 `notBefore/notAfter` 与 SAN/CN（不复制完整证书、私钥或口令）；对夹具包与同版本原包比对 `classes.dex` 或业务类字节差异并写入记录，说明 R8/打包差异造成的局限。夹具包仅用于表中 `P-FIXTURE` 用例；其余用例不得引用其传输结果作为原包证据。

## 3. SDK 现有目录（仅目录名与目标 system.img 是否存在）

仅检查 `E:\AndroidSdk` 下列位置；未遍历用户主目录、未读 `local.properties`、AVD 私有数据或设备列表。

| 类别 | 观察到的名称/存在性 | 说明 |
|---|---|---|
| build-tools | `34.0.0`、`35.0.0`、`36.0.0` | 工具均已存在，命令可用性见 §2 |
| platforms | `android-35`、`android-36`、`android-37`、`android-37.0` | 仅目录名 |
| system-images | `android-30/default/x86_64`（`system.img` 存在，3,232,759,808 B）；`android-30/google_apis/arm64-v8a`（`system.img` 存在，3,232,759,808 B）；`android-35/default/x86_64`（`system.img` 存在，1,622,147,072 B） | 仅确认文件存在；**存在镜像不保证能启动**，本轮未启动模拟器 |
| 在已查位置未发现 | 在 `E:\AndroidSdk\system-images` 未发现 API 29（Android 10）、API 36（Android 16）或 Android 15 ARM64 镜像 | 只写“在已查位置未发现”，不推断其他位置；不联网下载 |

## 4. 旧 A10 历史证据（非 A11，不得改写为 A11 通过）

| 来源 | 记录内容 | 边界 |
|---|---|---|
| `android/checks.json` | 版本 `0.10.0-a10`、`versionCode 10`、历史 APK `2,752,068` 字节、SHA-256 `19f4761e107dc1f437542ff090270b3bd7f834c30ead66a0b1710ed1b9d10431`；Android 11 x86_64 模拟器 `LinkX`（ADB `-P 5089`）完成 A09→A10 升级并保留已加密任务与恢复入口；强停后显示缓存断点约 18.9 MB 并从 19,791,872 字节恢复 96 MiB 合成样本；Android 15 真实超时未验 | 当前 `checks.json` 仍属 A10，**没有 A11 的 checks 记录**；96 MiB 合成二进制不可播放 |
| `docs/PROJECT-STATE.md:15`（2026-12-19 评审前旧 APK 快照；收尾时行号，并行改动可能漂移） | 旧 A10 APK 在 `E:\AndroidSdk\system-images\android-35\default\x86_64` 建立的 `Link15`（`E:\link\.tmp\a15\avd\Link15.avd`）环境完成 3 项补验：动态取色、1280×800dp 双栏、**专用模拟环境缩短为 10 s 的 `FGS (dataSync) timed out`**（约 16 ms 干净停服、通知与 14.8 MB / 96.0 MB 断点），以及多密文批量恢复；同时记录旧 APK 的 `startForeground` 3 参合规缺口（T-06），修复仅在 `build/a10-fix` 且未设备复验 | 均属旧 A10 APK 历史，不是 A11 证据；仅用于设计重复步骤与确认需要新的 A11 验证 |
| `android/README.md` A08–A10 历史段 | 历史模拟器与离线记录、96 MiB 合成夹具、明确“Android 15 真实前台服务超时无法在 Android 11 模拟器触发” | 历史记录不复制成 A11 实机通过 |

## 5. 当前设备证据

- **本轮未获设备操作授权**：未列出设备、未执行 `adb`、未读取 AVD 私有数据、未启动模拟器、未安装任何 APK、未修改任何设备设置。
- 因此当前设备证据为“无”：所有真机/模拟器用例的 `actual` 均为空，`status` 仅为 `NOT_RUN` 或 `BLOCKED`（R012 修订后 40 条中 **4 条 NOT_RUN、36 条 BLOCKED**：NOT_RUN 仅 A11-002、A11-003、A11-012、A11-038，前提已齐只缺获授权实际执行；其余因缺夹具包/注入包/正式候选/后续版本/实体机可达端点/长样本/设备授权等记 BLOCKED，并在每行写恢复条件）。**这是“未获本轮操作授权/准备条件未齐”，不是“没有设备”。**
- 未访问账号、剪贴板、真实媒体、私密链接或用户安装。本轮未生成/安装夹具包、未启动回环服务、未执行 `fixture_https.py`。

## 6. 后续设备演练环境矩阵（仅设计，不执行）

以下均为后续经授权后的操作设计，**不提供会覆盖用户安装、清数据或修改全局系统设置的可直接运行命令**；任何设备操作前先确认设备归属、备份必要设置项并在专用环境执行。后续执行前先按 §2.1 核对包型、包摘要、证书有效期与网络路径：原包（`P-ORIG`）只走普通网络/系统信任，不得接入本地夹具；`P-FIXTURE` 仅用于模拟器 `10.0.2.2:18443`（本地证书一天有效）；实体机没有经授权的可达端点与匹配测试包时保持 BLOCKED；不得对公网开放夹具、关闭 TLS 校验或导入系统根证书。网络切换类用例还必须记录设备侧实际活动网络（Wi-Fi/移动数据），宿主服务日志单独不证明手机走哪种网络。

| 环境 | 资格条件 | 隔离方式 | 必要授权 | 应捕获的脱敏证据 | 停止条件 | 恢复方法 |
|---|---|---|---|---|---|---|
| Android 10 / API 29 下限 | 一台 Android 10 真机（或后续提供的隔离 API 29 环境）；记录匿名机型类别/版本；现有已查位置无 API 29 镜像 | 不存放用户重要数据的专用测试机；如用模拟器仅用可丢弃专用 AVD | 设备所有者明确授权安装/卸载测试包与设备操作 | 匿名系统版本/API、安装结果与首屏/任务页截图、成品/任务计数与摘要、崩溃日志脱敏摘要、APK SHA-256 | 连续两次安装或启动失败；出现崩溃、白屏或疑似影响设备稳定/用户数据时立即停止并保留证据 | 仅卸载本次测试包；恢复为测试改动的设置；模拟器删除专用 AVD；不恢复出厂、不清用户数据 |
| Android 11 / API 30 | 专用可丢弃 API 30 x86_64 AVD（镜像文件存在，不保证可启动） | 专用 AVD，不加载个人数据；不与日常设备共享存储 | 负责人授权启动模拟器并安装测试包 | API 30/ABI、安装与启动截图、回环服务请求偏移日志（Range/If-Range）、成品 SHA-256、版本截图 | 模拟器两次无法启动；安装/启动失败；回环夹具或数据污染影响结论时停止 | 关闭并删除专用 AVD；关闭回环服务；清理本次测试任务与成品；不改其他 AVD |
| Android 15 / API 35 | 专用 API 35 x86_64 AVD（用于后台超时等专用场景），或获授权的 Android 15 真机；记录实际 API 级别 | 专用可丢弃 AVD 或专用真机；缩短超时只在专用模拟器实例配置并记录 | 设备操作授权；若调整模拟器超时，仅限该隔离实例，不触碰用户设备 | API 级别、超时触发时间与脱敏系统日志、通知/断点截图、恢复 Range 日志、成品 SHA-256、超时配置说明 | 超时后服务反复重启/崩溃；数据异常或无法恢复；两次验证结果矛盾时停止并保留现场 | 删除/重置专用 AVD；恢复字号/通知/超时等设置；关闭回环服务；清理本次测试数据；真机仅卸载测试包 |
| Android 16 / API 36 | 后续提供已安装 API 36 镜像或获授权 Android 16 真机（当前已查 SDK 未发现镜像，不联网下载） | 专用可丢弃模拟器 AVD 或专用真机 | 提供环境并取得设备操作授权 | API 级别、安装/启动/任务页截图、系统行为差异记录、崩溃日志脱敏摘要 | 安装/启动连续两次失败；新系统行为阻断主流程且无说明时停止并记录 | 删除专用环境；仅在测试设备卸载测试包；恢复改动的必要设置 |
| 国内厂商 ARM64 真机 | 获授权的国内厂商 ARM64 专用机；记录匿名厂商类别、Android 版本与 ABI；确认同包名旧测试包归属 | 不登录个人账号、不访问个人文件；专用测试机；按需记录原设置项 | 设备所有者明确授权安装测试包、锁屏/解锁与网络/省电演练 | 匿名类别/Android 版本/ABI、安装提示与解锁录屏或截图、厂商后台/省电限制说明、任务与成品摘要、崩溃脱敏摘要 | 厂商安装拦截两次无法继续；反复崩溃或重启；影响设备稳定性；疑似触碰用户数据时立即停止 | 仅在专用机卸载本次测试包；恢复被改动的通知/显示/网络设置；保留用户数据；不恢复出厂、不删除用户文件 |

### 签名与升级演练边界（单独约束，不与开发签结果混淆）

| 场景 | 做法与边界 | 停止/恢复 |
|---|---|---|
| 开发签与正式签分开 | 开发签仅用现有开发签名 A11（证书摘要见 §2）；正式签候选与发布密钥流程由 TASK-004 提供，单独建记录；不得把开发签安装/升级结果写成正式签通过 | 缺正式签候选则保持 BLOCKED，不用开发签替代 |
| 同签双版本升级 | 仅在两个 APK 经离线核对证书 SHA-256 相同且 `versionCode` 递增、并获得授权的专用测试机执行；先记录 v1 记录/成品摘要，再覆盖升级并核对保留情况 | 升级后记录/成品丢失或出现重复成品即停止并保留证据；仅在测试设备卸载测试包 |
| 异签拒绝覆盖 | 只在可丢弃隔离模拟器中准备同包名异签测试包，验证系统拒绝且数据保留；绝不覆盖用户设备已有安装；不重签、不泄露真实密钥 | 若系统允许异签覆盖或数据被清，立即停止并记录；删除隔离 AVD 即可恢复 |

## 7. 测试矩阵、抽查与复跑校验

- 交付文件：`docs/plans/engineering-audit/batch-1/a11-cases.csv`（UTF-8，无 BOM，14 列，首行严格为任务指定字段，40 条用例 `A11-001`–`A11-040`，由 `csv.writer` 生成，单元格不含真实 URL 或公式，`actual` 全空）。
- 统计（R012 修订后）：`evidence_type` = EMULATOR 36 / PHYSICAL 4；`scope` = CURRENT 22 / REGRESSION 13 / FUTURE 5；`status` = **NOT_RUN 4（A11-002、A11-003、A11-012、A11-038）/ BLOCKED 36**；36 条 BLOCKED 均含具体原因与「恢复条件」。旧计数 26/14 已作废，不再沿用。
- 每行 `preconditions` 以唯一短标识 `【包型:P-XXX】` 开头（原 A11、隔离测试包、后续注入包、正式候选、升级测试包、后续版本、需另备可信样本），与 §2.1 分组表逐项对应；每行写出对应包名/样本与授权、网络/证书前提及可观察证据。
- 组别覆盖：安装/启动/锁屏/签名升级 `A11-001`–`A11-008`；系统分享冷启动/重复提交/B 站单分集与画质 `A11-009`–`A11-012`；后续多选与筛选保留（后续版本）`A11-013`–`A11-014`；合成直链加密/未加密、暂停、进程回收、用户强停、断网、切网、内容变化 `A11-015`–`A11-026`；Android 15 前台服务超时（缩短/自然）、通知权限、锁屏长下载 `A11-027`–`A11-030`；媒体库发布前/发布后索引前中断、权限异常、同名、空间不足 `A11-031`–`A11-035`；超过一小时双轨样片与截断反例、SAF 授权过期、字体放大、宽屏 `A11-036`–`A11-040`。
- 可执行性抽查（3 条 + 受阻对照）：
  - `A11-002`：前提已具备（API 30 镜像存在、`P-ORIG` 原包已核摘要），获设备授权后在专用 AVD 安装、启动、查看版本即可执行；通过/失败由安装结果、首屏与 `0.11.0-a11/11` 直接判断（NOT_RUN）。
  - `A11-012`：仅用 `P-ORIG` 原包 + 普通公网，不接入本地夹具；公开多 P 样本可访问时可直接按步骤判断所选分 P 与画质（若公网/样本不可用则记录受阻，不算通过）。
  - `A11-038`：`P-ORIG` 原包在 API 30 隔离模拟器用系统文件选择器选本地测试文件并模拟授权失效，可直接观察错误提示与重新选择结果（NOT_RUN）。
  - 对照（均 BLOCKED，不能照旧跑）：`A11-009`/`A11-015`/`A11-016` 缺已生成登记的 `P-FIXTURE` 夹具包与证书有效期；`A11-017`→`018`、`A11-019`→`020` 必须成对保留同一断点且以持久化断点核对 Range；`A11-026` 缺 `P-FIXTURE` 与内容/ETag 切换变体且 412 只作安全失败；`A11-027` 需 `P-FIXTURE`、缩短超时实例与加密保存/密文恢复前提；`A11-028`/`030` 现有约 92 秒样本与 1800 秒服务循环不能支撑 6 小时/10–15 分钟；`A11-031`–`033` 需 TASK-001 注入包；`A11-036`/`037` 需授权超长双轨样本与进入 `JoinTracks` 的专用测试入口，外部工具检出不等于应用拒绝截断。
- **第一轮首测建议（两组）**：
  - **拿到设备授权可开始（前提已具备，当前 NOT_RUN）**：`A11-002`（API 30 原包装机/冷启动）、`A11-003`（API 35 原包启动/布局）、`A11-012`（API 35 原包+普通公网 B 站公开样本）、`A11-038`（API 30 原包 SAF 授权失效）。
  - **等待新夹具（先构建并登记 `P-FIXTURE` 夹具包、证书摘要/有效期、DEX/业务差异，当前 BLOCKED）**：获得授权后第一批 `A11-009`、`A11-015`、`A11-016`、`A11-017`→`018`、`A11-019`→`020`；随后按专门条件 `A11-026`（内容/ETag 切换隔离变体）、`A11-027`（缩短 dataSync 超时+加密恢复/未加密重新导入两分支）、`A11-028`（>6 小时限速夹具与窗口）、`A11-030`（实体机授权可达端点与匹配测试包、10–15 分钟夹具）、`A11-034`/`035`/`039`/`040`；`A11-031`–`033` 等 TASK-001 注入包；`A11-036`/`037` 等授权超长双轨样本与 `JoinTracks` 专用入口。

### 可复跑校验命令

以下在仓库根执行，仅读取 CSV 与环境手册并用项目虚拟环境校验；要求全部通过（主校验 + 8 个内存反例均被拒绝；第 8 个把 036 运行环境改回「桌面 JVM 直接调用」旧说法，须因缺少 Android `app_process`/应用任务边界被拒绝）退出码 0。本次 FIX-R012 结果见 `docs/plans/engineering-audit/batch-2/handoff-FIX-R012.md`（旧 R012 记录见 `handoff-R012.md`）：

```powershell
@'
# -*- coding: utf-8 -*-
"""Validate the A11 matrix and the package/network registry in the environment manual."""
import csv
import re
import sys
from collections import Counter
from copy import deepcopy
from pathlib import Path

csv_path = Path(sys.argv[1])
env_path = Path(sys.argv[2])
raw_csv = csv_path.read_bytes()
raw_env = env_path.read_bytes()
assert not raw_csv.startswith(b"\xef\xbb\xbf") and not raw_env.startswith(b"\xef\xbb\xbf")
csv_text = raw_csv.decode("utf-8")
env_text = raw_env.decode("utf-8")

HEADER = ["id","scenario","platform","evidence_type","scope","preconditions","steps","expected","failure_signal","evidence_required","cleanup","status","actual","blocker"]
TAGS = {"P-ORIG","P-FIXTURE","P-INJECT","P-RELEASE","P-UPGRADE","P-FUTURE","P-TRUSTED"}
E = {"EMULATOR","PHYSICAL"}
S = {"CURRENT","REGRESSION","FUTURE"}
T = {"NOT_RUN","BLOCKED"}
NOT_RUN_IDS = {"A11-002","A11-003","A11-012","A11-038"}
FIRST_PAIR = ("A11-017","A11-018")
SECOND_PAIR = ("A11-019","A11-020")

with csv_path.open(encoding="utf-8", newline="") as f:
    parsed = list(csv.reader(f))
assert parsed[0] == HEADER and all(len(x) == 14 for x in parsed[1:]), "header/14-column check failed"
base_rows = [dict(zip(HEADER, x)) for x in parsed[1:]]

def tag_of(row):
    m = re.findall("\u3010\u5305\u578b:(P-[A-Z]+)\u3011", row["preconditions"])
    assert len(m) == 1 and m[0] in TAGS, f"{row['id']} package tag missing/ambiguous: {m}"
    return m[0]

def check(rows, env):
    assert len(rows) == 40, "must keep 40 rows"
    assert [x["id"] for x in rows] == [f"A11-{i:03d}" for i in range(1, 41)], "IDs must stay A11-001..A11-040"
    assert all(isinstance(x, dict) and set(x) == set(HEADER) for x in rows)
    by = {x["id"]: x for x in rows}
    for i in TAGS:
        assert f"| `{i}` |" in env, f"package type {i} not documented in environment manual table"
    for evidence in ("10.0.2.2", "127.0.0.1:18443", "\u672c\u5730\u6d4b\u8bd5\u8bc1\u4e66", "\u6709\u6548\u671f"):
        assert evidence in env, f"manual missing fixture/network boundary: {evidence}"
    if True:
        pass
    for x in rows:
        tid = x["id"]
        assert x["evidence_type"] in E and x["scope"] in S and x["status"] in T
        assert x["actual"] == "", f"{tid} actual must stay empty"
        req = [k for k in HEADER if k not in ("actual", "blocker")]
        assert all(x[k].strip() for k in req), f"{tid} empty required field"
        assert not any(v[:1] in ("=", "+", "-", "@") for v in x.values() if v), f"{tid} formula-like cell"
        assert "http://" not in "".join(x.values()) and "https://" not in "".join(x.values()), f"{tid} contains URL"
        if x["status"] == "BLOCKED":
            assert len(x["blocker"].strip()) >= 20 and "\u6062\u590d\u6761\u4ef6" in x["blocker"], f"{tid} blocked reason/recovery missing"
        else:
            assert x["blocker"] == "", f"{tid} NOT_RUN must not carry blocker"
        tag = tag_of(x)
        pre = x["preconditions"]
        txt = " ".join(x.values())
        if tag == "P-ORIG":
            assert "app.link.mobile" in pre and "app.link.mobile.fixture" not in pre.split("\u3010\u5305\u578b:P-ORIG\u3011", 1)[1], f"{tid} ORIG package wrong"
            assert "10.0.2.2" not in pre and "\u672c\u5730\u8bc1\u4e66" not in pre, f"{tid} mixes original APK with local test certificate/alias"
        if tag == "P-FIXTURE":
            assert "app.link.mobile.fixture" in pre, f"{tid} fixture package missing in preconditions"
            assert "10.0.2.2" in pre and ("\u8bc1\u4e66" in pre and "\u6709\u6548\u671f" in pre), f"{tid} fixture certificate/host/validity missing"
            assert "\u5939\u5177\u5305" in x["blocker"] or "\u6d4b\u8bd5\u5305" in x["blocker"], f"{tid} fixture blocker lacks package prerequisite"
        if tag == "P-INJECT":
            assert "TASK-001" in pre and "\u6ce8\u5165" in pre and "\u6ce8\u5165" in x["blocker"], f"{tid} injection package prerequisite missing"
            assert "P-INJECT" in pre, f"{tid} future injection package not named"
        if tag == "P-RELEASE":
            assert "TASK-004" in x["blocker"] and "\u6b63\u5f0f" in pre, f"{tid} release candidate prerequisite missing"
        if tag == "P-UPGRADE":
            assert "\u8bc1\u4e66" in pre and ("TASK-004" in txt or "TASK-003" in txt), f"{tid} upgrade package prerequisite missing"
        if tag == "P-FUTURE":
            assert x["status"] == "BLOCKED" and "\u540e\u7eed\u7248\u672c" in x["blocker"], f"{tid} future capability must be blocked"
        if tag == "P-TRUSTED":
            assert "JoinTracks" in pre and "\u4e13\u7528" in pre and "\u5916\u90e8" in txt, f"{tid} trusted sample / JoinTracks entry not explicit"
        if tid in ("A11-036", "A11-037"):
            assert "JoinTracks" in txt and ("\u4e13\u7528\u6d4b\u8bd5\u5165\u53e3" in pre or "\u4e13\u7528\u5165\u53e3" in pre or "\u4e13\u7528\u6d4b\u8bd5\u5165\u53e3" in txt), f"{tid} JoinTracks injection/entry premise missing"
            assert "\u5916\u90e8" in txt and ("\u4e0d" in txt), f"{tid} external-only truncation check not separated"
            assert "\u53d7\u963b" in txt or "BLOCKED" in txt, f"{tid} must stay blocked"
        if x["status"] == "BLOCKED" and tid in ("A11-031","A11-032","A11-033"):
            assert "TASK-001" in x["blocker"], f"{tid} must name TASK-001 injection dependency"
    # exact current status split, prevents copying old 26/14 or marking fixture cases runnable
    got_not_run = {x["id"] for x in rows if x["status"] == "NOT_RUN"}
    assert got_not_run == NOT_RUN_IDS, f"unexpected NOT_RUN set: {sorted(got_not_run)}"
    # pair 017->018 and 019->020: no early cleanup, same state
    for first, second in (FIRST_PAIR, SECOND_PAIR):
        a, b = by[first], by[second]
        assert "\u4e0d\u5f97" in a["cleanup"] and "\u6e05\u7406" in a["cleanup"] and second in a["cleanup"], f"{first} cleanup must defer until {second}"
        assert first in b["preconditions"] and "\u4e0d\u5f97" in b["preconditions"] and "\u540c\u4e00" in b["preconditions"], f"{second} must continue {first} same state"
        assert "\u6301\u4e45\u5316\u65ad\u70b9" in b["expected"] and "\u6301\u4e45\u5316\u65ad\u70b9" in b["steps"], f"{second} must verify against persisted checkpoint"
        assert ("UI" in b["preconditions"] or "UI" in b["steps"]) and ("\u56db\u820d\u4e94\u5165" in b["preconditions"] or "\u56db\u820d\u4e94\u5165" in b["steps"]), f"{second} must reject rounded UI MB as offset"
    for tid in ("A11-016","A11-018","A11-020"):
        assert "\u6301\u4e45\u5316\u65ad\u70b9" in by[tid]["steps"] and "UI" in by[tid]["steps"] and "\u56db\u820d\u4e94\u5165" in by[tid]["steps"], f"{tid} checkpoint verification missing"
    # 009 cold-start evidence and process absence before share
    r9 = by["A11-009"]
    assert "PID" in r9["preconditions"] and "\u51b7\u542f\u52a8" in r9["steps"] and ("PID" in r9["evidence_required"]), "009 cold-start evidence missing"
    assert "\u5212\u6389\u6700\u8fd1\u4efb\u52a1" in (r9["preconditions"] + r9["expected"]), "009 must reject recents-swipe as process death proof"
    # 015 synthetic content only URI read + digest, not player success
    r15 = by["A11-015"]
    assert "\u5916\u90e8\u64ad\u653e\u5668" in r15["expected"] and "URI" in r15["expected"] and "\u4e0d\u8981\u6c42" in r15["expected"], "015 must not require player success"
    assert "\u6458\u8981" in r15["expected"], "015 digest check missing"
    # 026 response branches: 412 safe failure, 200 full content, 416/206 reset, no mandatory auto-redownload
    r26 = by["A11-026"]
    t26 = " ".join(r26.values())
    for marker in ("412", "200", "416", "206", "If-Range", "Content-Range", "\u62fc\u63a5"):
        assert marker in t26, f"026 missing response branch marker {marker}"
    assert "\u4e0d\u8981\u6c42 412 \u4e00\u5b9a\u81ea\u52a8\u91cd\u4e0b" in t26 or "\u4e0d\u8981\u6c42 412" in t26, "026 must not require 412 auto redownload"
    # 027 encrypted-save precondition, sealed recovery, unencrypted reimport, real callback vs active stop
    r27 = by["A11-027"]
    t27 = " ".join(r27.values())
    assert "\u52a0\u5bc6\u4fdd\u5b58" in r27["preconditions"], "027 must require encrypted-save checkbox"
    assert "\u5bc6\u6587" in t27 and "\u89e3\u5bc6" in t27 and "\u6062\u590d\u4e0b\u8f7d" in t27, "027 sealed recovery premise missing"
    assert "\u672a\u52fe\u9009" in t27 and "\u91cd\u65b0\u5bfc\u5165" in t27, "027 unencrypted reimport expectation missing"
    assert "onTimeout" in t27 and "\u4e3b\u52a8\u505c\u670d" in t27 and "\u771f\u5b9e" in t27, "027 must separate real timeout callback from active stop"
    assert "\u6301\u4e45\u5316\u65ad\u70b9" in t27, "027 must compare resume offset to persisted checkpoint"
    # 028/030 duration vs lifecycle vs system limit, physical endpoint bound
    r28 = by["A11-028"]
    t28 = " ".join(r28.values())
    assert "1536" in t28 and "1800" in t28 and "6 \u5c0f\u65f6" in t28 and "\u4f20\u8f93" in t28 and "\u670d\u52a1" in t28, "028 must distinguish transfer duration, service loop and system limit"
    r30 = by["A11-030"]
    t30 = " ".join(r30.values())
    assert "10.0.2.2" in t30 and "127.0.0.1:18443" in t30 and "\u5b9e\u4f53\u673a" in t30 and "\u53ef\u8fbe" in t30 and "\u53d7\u963b" in r30["blocker"], "030 physical endpoint boundary missing"
    assert "10\u201315 \u5206\u949f" in t30 and "92 \u79d2" in t30, "030 sample duration vs lock-screen window missing"
    assert "6 \u5c0f\u65f6" in t30 and "\u4e0d\u4ee3\u66ff" in t30, "030 must not stand for natural 6h rule"
    # 026/030 single-policy constraints
    for tid in ("A11-030",):
        assert "\u5173\u95ed\u6821\u9a8c" in by[tid]["blocker"] and "\u516c\u7f51\u5f00\u653e" in by[tid]["blocker"], f"{tid} must forbid public exposure/verification disable"
    # 031..033 pending injection, not manual timing
    for tid in ("A11-031","A11-032","A11-033"):
        assert "\u624b\u5de5\u65f6\u673a" in by[tid]["preconditions"] or "\u624b\u52a8" in by[tid]["preconditions"], f"{tid} must not replace injection with timing guess"
    # 036 MediaChecks: DEX via Android app_process, three-path direct join component check only
    assert "\u79bb\u7ebf JVM" not in env, "manual must not describe MediaChecks as offline JVM"
    assert "app_process" in env and "\u4e0d\u7ecf\u8fc7\u5e94\u7528\u4efb\u52a1" in env, "manual must state Android app_process execution and application-task boundary"
    r36 = by["A11-036"]
    t36 = " ".join(r36.values())
    assert "\u79bb\u7ebf JVM" not in t36 and "\u53ea\u662f\u79bb\u7ebf" not in t36, "A11-036 MediaChecks runtime must not be described as desktop/offline JVM (must be Android app_process DEX)"
    assert "app_process" in t36, "A11-036 MediaChecks runtime must state Android app_process DEX execution"
    assert "\u4e0d\u7ecf\u8fc7\u5e94\u7528\u4efb\u52a1" in t36, "A11-036 must keep application-task boundary"
    assert "MediaChecks" in t36 and "JoinTracks.join" in t36 and "\u975e\u7a7a" in t36, "A11-036 MediaChecks three-path direct join/non-empty check missing"
    for kind in ("\u684c\u9762 JVM", "Android \u6846\u67b6\u76f4\u63a5\u8c03\u7528", "\u5e94\u7528\u4efb\u52a1", "\u5916\u90e8\u89e3\u7801\u6bd4\u5bf9"):
        assert kind in t36, f"A11-036 evidence kind missing: {kind}"
    return {
        "rows": len(rows),
        "scope": dict(Counter(x["scope"] for x in rows)),
        "status": dict(Counter(x["status"] for x in rows)),
        "evidence": dict(Counter(x["evidence_type"] for x in rows)),
        "tags": dict(Counter(tag_of(x) for x in rows)),
    }

stats = check(base_rows, env_text)
print("PASS", stats)

def must_fail(name, mutate, expect=None):
    rows = deepcopy(base_rows)
    mutate(rows)
    try:
        check(rows, env_text)
    except AssertionError as exc:
        msg = str(exc)
        if expect is not None:
            assert expect in msg, f"{name} rejected for wrong reason: {msg}"
        print("REJECTED", name, msg[:90])
        return
    raise AssertionError(f"mutation not rejected: {name}")

must_fail("loss_of_package_type", lambda rs: rs[0].update(preconditions=re.sub("\u3010\u5305\u578b:P-[A-Z]+\u3011", "", rs[0]["preconditions"])))
must_fail("loss_of_recovery_premise", lambda rs: [r.update(preconditions=r["preconditions"].replace("\u52a0\u5bc6\u4fdd\u5b58", ""), expected=r["expected"].replace("\u52a0\u5bc6\u5206\u652f", "").replace("\u6062\u590d\u4e0b\u8f7d", "")) for r in rs if r["id"] == "A11-027"])
must_fail("conflicting_status", lambda rs: [r.update(status="NOT_RUN") for r in rs if r["id"] == "A11-015"])
must_fail("blocked_without_recovery", lambda rs: [r.update(blocker="\u7f3a\u5c11\u73af\u5883") for r in rs if r["id"] == "A11-001"])
must_fail("early_cleanup_in_pair", lambda rs: [r.update(cleanup="\u7acb\u5373\u79fb\u9664\u4efb\u52a1\u4e0e\u6210\u54c1") for r in rs if r["id"] == "A11-017"])
must_fail("orig_with_local_cert_alias", lambda rs: [r.update(preconditions=r["preconditions"] + "\uff1b\u8fde\u63a5 10.0.2.2 \u672c\u5730\u8bc1\u4e66\u5939\u5177") for r in rs if r["id"] == "A11-002"])
must_fail("trusted_without_join_entry", lambda rs: [r.update(preconditions=r["preconditions"].replace("JoinTracks", ""), blocker=r["blocker"].replace("JoinTracks", "")) for r in rs if r["id"] == "A11-036"])
def revert_036_runtime(rs):
    for r in rs:
        if r["id"] == "A11-036":
            r["preconditions"] = r["preconditions"].replace("\u5728 Android \u6a21\u62df\u5668\u901a\u8fc7 app_process \u52a0\u8f7d\u8fd0\u884c", "\u53ea\u662f\u79bb\u7ebf JVM \u76f4\u63a5\u8c03\u7528")
            r["blocker"] = r["blocker"].replace("\u4e8e Android \u6a21\u62df\u5668\u7ecf app_process \u8fd0\u884c DEX", "\u4e3a\u79bb\u7ebf JVM \u76f4\u63a5\u8c03\u7528")
must_fail("media_checks_runtime_reverted", revert_036_runtime, "MediaChecks runtime must not be described")
print("SELF-TEST 8/8 rejected as expected")
'@ | .\.venv\Scripts\python.exe -B - docs/plans/engineering-audit/batch-1/a11-cases.csv docs/plans/engineering-audit/batch-1/a11-environment.md
```

## 8. 待补项（按恢复条件排序）

| 待补项 | 当前状态 | 恢复条件/下一步 |
|---|---|---|
| Android 10/API 29 环境 | 已查位置无镜像，无获授权真机 | 提供获授权 Android 10 真机或隔离 API 29 环境后执行 `A11-001` |
| Android 16/API 36 环境 | 已查位置无镜像 | 提供已安装 API 36 镜像或获授权 Android 16 环境后执行 `A11-004` |
| Android 15 真机与国内厂商 ARM64 真机 | 未确认设备、未获授权 | 提供获授权的专用测试机后执行 `A11-005`、`A11-007`、`A11-030`；`A11-006`、`A11-008` 另需 TASK-004 包后在隔离模拟器执行 |
| 隔离夹具包 `app.link.mobile.fixture` 与本地证书 | 本轮未执行 `fixture_https.py`，未生成/未登记摘要、证书有效期与 DEX/业务差异 | 后续授权构建并登记实际包 SHA-256、证书摘要/notBefore-notAfter、代码/DEX 差异与局限后，再按 §2.1 执行 `P-FIXTURE` 用例 |
| 正式签候选、同签第二版本、异签测试包 | 仅一个开发签 A11 候选包 | 由 TASK-004 升级链（依赖 TASK-003 构建基线）提供并登记证书摘要/版本/哈希后执行 `A11-006`–`A11-008` |
| 发布前中断、发布后索引前中断、URI 权限异常注入 | 交付包无注入点，无后续注入测试包 | 待 TASK-001 提供专用故障注入点、可识别且已登记摘要/证书的测试构建后执行 `A11-031`–`A11-033`；不得用人工卡时间代替 |
| 服务器内容/ETag 切换夹具 | `fixture_https.py` 样本与 ETag 固定，无切换开关 | 先准备并登记夹具包，再在专属临时目录准备隔离切换变体（覆盖 412 安全失败、200 全量从头、416 重置分支）后执行 `A11-026` |
| 超过 1 小时双轨样片、截断反例与 JoinTracks 专用入口 | 未准备授权/自制夹具；尚无已登记专用测试入口使授权长双轨样本进入应用任务流程的 `JoinTracks`（`MediaChecks.java` 为编译转 DEX 后在 Android 模拟器经 `app_process` 的 Android 框架直接调用，仅三参数时直接调用 `JoinTracks.join` 并只查输出非空，不经过应用任务判定，本轮未实测；现有入口可用作组件验证） | 准备授权或自制样片与截断反例、离线解码环境，并登记使样本进入应用 `JoinTracks` 的专用测试入口（或授权超长公开 B 站 DASH 样本路径）后执行 `A11-036`、`A11-037`；外部工具检出截断不记为应用已拒绝 |
| Android 15 自然 6 小时/24 小时长时运行与长时限速夹具 | 现有 96 MiB 夹具约 1536×0.06 秒≈92 秒完成，`serve` 循环仅 1800 秒 | 准备并登记可持续超过 6 小时的可控限速夹具与长样本、隔离环境与授权测试窗口后执行 `A11-028` |
| 实体机可达端点与 10–15 分钟限速夹具 | 标准夹具仅宿主 `127.0.0.1:18443`、证书仅 `10.0.2.2` 一天有效，实体机不可达；现有样本约 92 秒 | 获得授权 Android 15 ARM64 真机、经批准的可达 HTTPS 测试端点与匹配的已登记测试包、10–15 分钟限速夹具后执行 `A11-030`；禁止公网开放、关闭校验、导入系统根证书 |
| ELF 16 KB 段对齐/设备运行 | 仅做 ZIP 对齐与静态验签 | 后续在设备环境补 ELF 检查与安装运行验证；不得用 `zipalign` 结果替代 |
| 后续多选与筛选保留版本 | 当前 A11 未实现，无 `P-FUTURE` 候选包 | 后续版本实现并登记包名/版本/签名/哈希后执行 `A11-013`、`A11-014` |

## 9. 本轮实际执行的只读检查

仅在临时目录 `.tmp/batch-1/012/run-tv7Eco/`（历史）与 `.tmp/batch-2/R012/<随机子目录>/`（R012）运行生成/校验脚本，使用项目虚拟环境 `python -B`，无缓存写入仓库；未运行任何设备命令、未执行 `fixture_https.py`、未生成密钥/夹具包/APK、未启动服务。统一收尾检查结果见 `docs/plans/engineering-audit/batch-2/handoff-R012.md`；历史交接 `docs/plans/engineering-audit/batch-1/handoff-012.md` 保持原样。
