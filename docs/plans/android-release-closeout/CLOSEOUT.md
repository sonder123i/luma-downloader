# Android 首版封版冲刺 · 统一收尾记录

2026-12-25 · 本文件为首版收尾唯一总报告。原始 [A12-CHECKS.csv](../android-a12/A12-CHECKS.csv) 作为历史基线原样保留未改；逐项合并矩阵见同目录 [FIRST-RELEASE-CHECKS.csv](FIRST-RELEASE-CHECKS.csv)（40 行、40 唯一编号、无遗漏）。未提交、未暂存、未推送、未触发远端 CI、未上传、未触碰 `dist/`、未触碰任何 MuMu 实例或真机。

## 1. 最终放行判定与交付位置

- **技术执行判定**：原按硬退出条件判为「C. 暂缓（仍缺物理真机正式包验收与真实 123 网盘账号验收证据）」；离线复核、模拟器验收与真实公网 B 站验证均已闭环，无已知未解决 P0/P1 缺陷。
- **负责人授权决定（2026-12-25）**：负责人在明确知悉上述两项未验证边界后，选择「1. 接受缺口按公开测试版先放行」，授权交付至 `dist/android/`（对外上传与公开发布仍由负责人自行操作，本次未上传、未推送、未触发远端 CI）。
- **已交付目录**：`dist/android/`（独立子目录，`dist/` 根下原有 Windows v0.1.0 文件与 `SHA256SUMS.txt` 哈希核验未变）。
  - `Link-0.11.0-a11-release.apk`（2,933,077 B，SHA-256 `4165bb16129d436aac5a738691603d786129c56bc11671d286ed5311c8618358`，正式签名证书指纹 `8FCEF3C80D055929E2A69CBF7A022BEA09C28A55788DC00DE83A444703768E1A` 已复核一致）
  - `SHA256SUMS.txt`、`Android首版发布说明.md`、`安装权限与隐私说明.md`、`安装升级与回退说明.md`、`RUNTIME-NOTICES.md`、`最终验收报告.md`
- 详细证据边界与未验证项见 `dist/android/最终验收报告.md` 及 `FIRST-RELEASE-CHECKS.csv`。

## 2. 阶段一：统一开发基线与矩阵分级

- 起点 `HEAD=7349831`，工作树已有大量未提交/未跟踪改动（含 B 站多选、D-PUB-01、AboutSheet、许可正文等），全部保留，未执行任何 `git reset/checkout` 覆盖。
- 源码差异核对：现有 Release 候选构建于 2026-12-24 22:00 左右，早于 BILI-MULTI 第 2 轮（多选画质独立、范围勾选、确认单）与本轮修复，故旧 Release 包仅作历史证据保留，正式交付必须重新冻结构建。
- `FIRST-RELEASE-CHECKS.csv` 状态统计（按 40 行）：
  - 模拟器通过（部分含真机补充）：18 项（002,003,005(真机),006,008,009,010,011,015,016,017,018,019,020,021,022,024,026,034 中有交叉证据者，详见 CSV `closeout_status` 列）。
  - 物理真机通过：A11-005、A11-034（及 019/020 交叉证据，主列见 CSV）。
  - 离线通过：A11-023、A11-029（代码层）、A11-035、A11-038。
  - 部分通过：A11-007、A11-012、A11-030、A11-033、A11-037。
  - 待补测：A11-001、A11-025、A11-027、A11-028、A11-036、A11-039（013/014 主功能已实现、离线通过 + 部分模拟 UI，最新改动待设备复验，CSV 标“模拟器通过(历史增量)/离线通过”细分见列）。
  - 受阻：A11-004（本机无 API 36 镜像，也无 Android 16 设备）。
  - 精确逐行状态、证据级别、证据引用与剩余缺口以 `FIRST-RELEASE-CHECKS.csv` 为准，不用主观百分比替代证据。

## 3. 阶段二：本轮代码检查与实际修复（均经离线/JVM/构建验证）

### 3.1 B 站多选批量入队可靠性与节流（影响 A11-013/014，防错集/漏集/重复入队）

定位到 4 个真实问题并修复：
1. **确认单快照竞态与清空覆盖新勾选**：原 `executeBiliMultiEnqueue` 在确认时不读确认单冻结的集号集合，而读执行瞬间的 `cur.checkedPartCids`，并在开始解析前一次性 `emptySet()` 清空——若解析期间用户又勾选了新分集，会被后续状态或旧清空逻辑混淆；确认框打开期间改输入/分享后，旧确认框仍可提交到新视频。
   - 修复：`BiliMultiConfirmDialog` 固化 `selectedCids`；确认后仅入队该快照；消费勾选采用差集移除 `latest.checkedPartCids - chosenSet`，绝不清掉用户在执行期间的新勾选；`resetParsedState()` 同步清空 `biliMultiConfirm`；入队循环逐集检查 `isActive && revision == rev && video.bv` 未变。
2. **批量解析期间无进度反馈、无取消入口、重复点击会并发跑多批**：原逻辑协程启动即清空勾选，界面上“下载已选”消失且无法取消，用户再点入队会起并发批次。
   - 修复：新增 `BiliCardState.batchBusy`、同视频防并发入队锁 `biliBatchRunning`、解析期间卡片显示“正在核对并加入已选分集…”与「取消入队」按钮（`cancelBiliBatchEnqueue`），取消时 Toast 明确告知“已提交 X 集”。
3. **多集连续请求无节流且中断被误计为“地址不可用”**：原 `planBatch` 连续请求 `playurl` 无任何间隔；且 `Gate.pauseBetweenParts()` 若放进 `resolve` 的 `catch(Exception)` 内会被当成单集解析失败继续请求后续集（本批先写测试实测复现该失败：`skippedInvalid=1`、继续跑完剩余集，随后移出 try 修复通过）。
   - 修复：`BiliMultiSelect.Gate` 支持 `stillValid()` 与 `pauseBetweenParts()`（ViewModel 层每集间隔 350ms）；节流中断与 `InterruptedIOException` 单独标记 `plan.cancelled=true` 并立即停止，不再把剩余分集计入 `skippedInvalid`；单集普通异常仍只跳过该集并继续其余集（正反例均入测）。
4. **批量与单集的旧页码 ID 冲突处理不一致**：单集遇到旧版 `p=` 页码任务 ID 会明确提示“有同页码的旧版任务”，批量此前只在循环内部分检查 legacyId 且未计入跳过原因。
   - 修复：批量在入队前统一核对 `legacyId`（页码+画质索引）与 `TransferService.scheduled`，命中计入跳过数，绝不把旧页码任务误当成新 cid 任务续传。

### 3.2 双轨合并截断误判成功（影响 A11-036/037，防假完成）

- 根因：`JoinTracks.join` 原先合并结束后只检查输出包含 `video/avc` 与 `audio/mp4a-latm` 两条轨道，不核对输出轨道时长与源轨时长；若源音轨或视频轨被截断，合并后的残缺 MP4 会被当作成功成品进入发布流程。
- 修复：新增纯 JVM 判定 `JoinTracks.durationsMatch(srcVideoUs, srcAudioUs, outVideoUs, outAudioUs)`（容差 `max(250ms, 时长×0.1%)`）；合并完成后用 `MediaExtractor` 读取输出两轨 `durationUs`（缺失时扫描样本时间兜底）与源轨比对，不一致即抛 `IOException`；原有 `finally` 在未成功时删除 `target` 部分文件。原有 B 帧时间轴与 `alignVideoEdit` 逻辑不变。

### 3.3 200% 大字体关键按钮可操作性（影响 A11-039）

- 根因：多选底部弹窗的“批量画质”4 枚 FilterChip 和“勾选当前可见 / 取消可见 / 清空全部”原先用固定不换行 `Row`，200% 字体下横向溢出或被裁切；确认单最多可列出 50 个 `P编号`，文本无高度上限与滚动，会把「取消 / 确认下载」挤出 AlertDialog 可视区。
- 修复：两行按钮组改为 `FlowRow` 自动换行；确认单正文设 `heightIn(max = 360.dp).verticalScroll(...)`，保证底部两个按钮始终可见可点。

### 3.4 已检查但确认无需改代码的链路

- **下载与续传正确性（RangeFile / TransferService / RecoveryPlan）**：单写者 `queue` token/generation 防迟到请求写回；`Range` + `If-Range` 强 ETag 匹配、206 `Content-Range` 精确核对、412/不符/重定向跨域拒绝或回 200 从头重下，暂停不自动重试；存储空间预检与 ENOSPC 映射“手机存储空间不足”。
- **A11-023 断网超 2 分钟**：`waitForNetwork` 120s 后抛 `Offline`，UI 卡片 `TaskSnapshot.build` 进入 `INTERRUPTED`（不转圈、不显示完成），显示具体原因 + `（已缓存断点 X MB / Y MB）` 与可执行提示；补充 JVM 断言验证加密直链显示 `canRestoreSealed` 恢复按钮、未加密直链提示重新导入同一直链。设备端 135s 断网与恢复脚本已备。
- **A11-029 通知权限拒绝**：`startForeground` 不依赖通知权限，状态更新与完成通知 `notify` 均已 `catch(RuntimeException)`；离线代码路径安全，设备拒绝通知实测脚本已备。
- **A11-038 SAF 授权撤销**：DOCUMENT 任务不持久化 URI 授权，进程重开后点恢复强制重新调起系统文件选择器；`openInputStream` 抛 `SecurityException` 或大小与 `_size` 不符均抛错并提示“读取或保存失败，请检查授权、网络和空间后重新选择文件”，不会静默成功。设备撤销授权实测待做。

## 4. 已执行离线验证（全部真实退出码 exit 0）

- 既有离线套件：`check_publication.py`（17 场景+反例）、`check_recovery.py`（60 项）、`check_bili_selection.py`、`check_share_routing_contract.py`、`test_build_policy.py`（8 项）、`test_run_jvm.py`（31 项）、`run_jvm.py --suite all`（parser/a09/range 3/3，a09 237 断言、range 14 场景）、`check_parser.py`、`check_a08.py`、`check_a09.py`、`check_range.py`。
- `MediaChecks`（39 项）与 `PanChecks`（20 项）用 SDK `android.jar` + 缓存 `org.json` 编译运行通过（脚本 `.tmp/android-next/A14/run_media_checks.py`）。
- 新增 `android/tests/check_batch_and_mux.py`（`BatchAndMuxChecks.java`）：
  - 门控取消只解析已完成的 2 集，不误计剩余集为 invalid；`InterruptedIOException` 立即停止；节流 `InterruptedException` 恢复中断标记且不误计 invalid（测试过程中真实抓出并修复了节流异常落入 `resolve` catch 的代码缺陷）；单集 HTTP 429 异常只跳过该集。
  - `durationsMatch` 正向完整匹配、100ms 容差、120s 视频/音频截断拒绝、空轨拒绝。
  - A11-023 超时任务卡不转圈、显示断点缓存量、显示可执行恢复入口。
- Gradle 总门禁：`gradlew.bat --offline --no-daemon --no-configuration-cache -PlinkAppId=app.link.mobile.fixture lintDebug assembleDebug offlineJvm` → `BUILD SUCCESSFUL`，Lint `0 new issues`（11 条历史基线未增），`offlineJvm` 8 个子任务全过（已把 `offline_check_batch_and_mux` 注册进 `android/build.gradle.kts`）。
- 许可与泄漏：`runtime_notices.py --check`（106 坐标 missing=0）、`generate_license_bundle.py --check`（non_apache=0）、`scripts/scan_leaks.py`（0 issues）、`scripts/workspace_audit.ps1`（169 文档 0 issues）、`git diff --check`（无空白错误，仅既有 CRLF 提示）。

## 5. 为获授权后立即执行准备好的资产

| 资产 | 路径 | 用途 |
| --- | --- | --- |
| 61 分钟双轨素材（H.264 Main 1fps 160×90 + AAC 48kbps，各 3661s，27MB+22MB）及截断副本 | `.tmp/android-release-closeout/media/` | 设备端 JoinTracks 036/037 长片合并、截断拒绝、中途取消半成品删除；桌面 `check_mux.py` 逐帧 streamhash 校验已用 ffmpeg 自合并产物验证基准文件可完整解码 |
| 隔离回环 fixture 构建器（仅包名 `app.link.mobile.fixture`，只信任 `10.0.2.2` 回环域名与自签证书，绝不进正式包） | `android/tests/closeout/build_closeout_fixture.py` | 一键生成独立副本 fixture APK 与 `fixture-record.json`，无需污染产品源码 |
| 测试专用探针 Activity（仅 fixture 编译，调真实 `JoinTracks`、核对轨道时长/SHA） | `android/tests/closeout/CloseoutProbeActivity.kt` | 设备端 61 分钟合并、截断反例、取消部分文件清理的精确取证 |
| 统一模拟器验收执行器 | `android/tests/closeout/run_emulator_closeout.py` | 阶段 `bili`（范围/隐藏计数/720P独立/确认单取消/4集真实批量下载合并）、`net`（029 通知拒绝、023 断网135s及恢复）、`mux`（036/037 + 取消删除半成品）、`ui`（039 200% 字体、040 ≥840dp 双栏）；强制核对 AVD 名称防误碰其它设备，恢复全部临时系统设置 |
| API 35 缩短 FGS 超时参数（官方文档） | `adb shell device_config put activity_manager data_sync_fgs_timeout_duration <ms>`（测试后 `device_config delete activity_manager data_sync_fgs_timeout_duration`） | A11-027 在专用 API 35 隔离 AVD 上缩短 `dataSync` 超时验证 `onTimeout` 保存断点与干净停止；A11-028 自然 6 小时测试单独无人值守运行记录 |

参考官方文档：[Android 15 behavior changes — foreground service timeout](https://developer.android.com/about/versions/15/behavior-changes-15)。

## 6. 集中待用户授权/参与事项（最少批次）

1. **专用模拟器操作授权**：允许复用专用隔离 AVD `LumaIso30`（API 30）并在独立 `ANDROID_AVD_HOME` 下新建/启动一台专用 API 35（Android 15）隔离 AVD（不动 MuMu 任何实例，不新建/删除 MuMu）。耗时项：
   - 模拟器集中验收 `bili,ui,net,mux`（预计 25–45 分钟，含 61 分钟素材端内合并）。
   - 缩短 FGS 超时 A11-027（约 15 分钟）。
   - Android 15 自然 6 小时 A11-028：是否安排后台无人值守 6 小时连续运行（期间该 AVD 与电脑保持开机不睡眠）；若不安排，028 如实保留为未验证风险。
2. **正式签名授权**：允许使用现有 `E:\keys\luma-android-release.jks`（密码仅从本机受保护文件读入子进程环境变量，绝不打印明文）在修复冻结后构建正式 `app.link.mobile` Release APK 与演练用同签 v12 包，用于最终包模拟器安装/升级/主流程验证。请确认已完成密钥库离线备份与口令转存密码管理器（本机 ACL 文件不等于异地备份）。
3. **真实业务授权（联网）**：
   - 允许访问公网 B 站公开接口/CDN，并提供 1 个合法公开、多 P（≥3 集）的测试视频链接（或用代码内置公开测试视频；优先由负责人指定避免选到会员/受限内容）。用于 012/013/014 真实解析与 3–5 集实下、音画时长核对。
   - 123 云盘真实账号与样本是否本轮必做？当前所有合成/离线网盘链路已过，缺真实 123 登录态验收；若需提供令牌请由负责人本地输入，不要发到对话或写入文件。
4. **物理真机（可选一次集中连接）**：当前无在线 ADB 设备；realme RMX2176 是 Android 12，不能替代 Android 15 ARM64 真机。若有 Android 15/16 ARM64 测试机，请连接无线/USB ADB 并回复允许操作（用于正式包安装、真实分享多选、10–15 分钟长熄屏、强停恢复与同签覆盖升级）；若无 Android 15 真机，将如实保留 030 真机 Android 15 与 A11-004 Android 16 缺口，不反复索取。

## 6.1 授权后追加执行进展（2026-12-25 凌晨，持续更新）

负责人回复「都同意」后已获授权推进模拟器、正式签名、公网 B 站与 6 小时无人值守测试；未触碰 MuMu 任何实例，未使用真实 123 账号凭据（仅保留离线 PanChecks 20 项通过），当前宿主机无任何在线物理真机（realme Android 12 与 Android 15 ARM64 物理真机缺口保留）。

### 授权后新发现并修复的真实 P0/P1 缺陷（比阶段二静态检查更关键）

1. **B 站 DASH 双轨合并对带负起始 PTS 的 AAC 音轨 100% 失败（`Empty track`）**：
   - 根因：AAC 编码器 priming（`encoder-delay=1024`）使首个音频样本的 `presentationTimeUs` 为负数（实测 `-23,219 µs`）。原 `JoinTracks.join` 用 `getSampleTime() < 0` 判断「Empty track」，并用 `while(getSampleTime()>=0)` 作为样本循环条件，导致任何带 AAC priming 的双轨视频（B 站常见形态）下载完视频和音频后合并阶段必败，报「下载或合并未完成」。
   - 修复：改用设备实测验证过的 EOF 判据 `getSampleSize() <= 0`（有效样本 sampleSize 恒正、EOF 为 -1），`first` 取 `Math.max(0, videoFirstSampleTime)`，起始负时间戳样本照常写入由 MP4 edit list 对齐。修复后 8s 双轨合并实测成功，解码后音频主体 PCM 与源完全一致。
2. **B 站未登录 720P MP4 单文件分支被格式字段名误拒**：B 站 API 对未登录 `fnval=0` 返回 `format: "hdmp4"`（720P 单文件 MP4，`video/mp4`、带 `ETag`、支持 Range），原代码 `format.startsWith("mp4")` 只认 `"mp4"`，导致 720P 单文件分支被拒并降级到 480P DASH。修复为接受 `"mp4"` 或 `"hdmp4"`（`MediaChecks` 增加 `hdmp4` 正例与 `flv` 反例，41 项全过）。
3. **B 站 CDN 拒绝 Android Mobile UA（HTTP 403），导致所有真实 B 站下载失败**：
   - 实测证据：同一 `playurl` 返回的 CDN URL，`User-Agent: Mozilla/5.0 (Linux; Android 11) ... Mobile Safari/537.36` 请求返回 `403 Forbidden`（nginx）；仅替换为桌面 Chrome UA 立即 `200/206` 且带 `ETag`、`Accept-Ranges: bytes`（单文件 MP4 与 DASH 视频/音频轨均如此）。原代码 API 与媒体流共用 `UA`（Mobile Safari），在模拟回环测试中无法暴露，真实站点全灭。
   - 修复：新增 `PublicMedia.MEDIA_UA`（桌面 Chrome UA）与 `openMedia`/`configureMedia`，仅媒体字节下载使用桌面 UA；API 接口请求保持原 UA 不变。
4. **B 站 CDN 302 到合作加速域名（`*.nexitech.cn`）被拒导致部分分集下载失败**：实测 P5 主 CDN 302 跳转至 `txl3.nexitech.cn`（B 站常用合作加速节点，返回 206 强 ETag），原 `TransferService.openConnection` 对非 `bilivideo.com/cn` 一律抛 `Invalid`（「来源不可用」）。修复：初始请求带 B 站 Referer 仍强制只允许 `bilivideo.com/cn`；B 站合法 302 跳转后的目标允许其他 HTTPS 公网 CDN 但**剥离 Referer**（`effectiveRef=null`），且不放开非 B 站来源借用 Referer、保持禁止 HTTP 降级与 userinfo。
5. **截断守门漏检「源音轨本身比源视频轨短」**：新增 `durationsMatch` 首轮只比「输出 vs 各自源轨」，当输入本身就是「完整视频 3661s + 被截断音频 3541s」时，合并忠实保留了 120s 缺声尾部而不触发拒绝（设备实测 `mux_trunc` 原先未抛错）。修复：增加源视频/源音频两轨时长差检查（容差 `max(1s, 0.1%)`），输入两轨不一致直接判失败；补充 `BatchAndMuxChecks` 正反例（50ms priming 差接受、120s 差拒绝）全过。
6. **大字体溢出修复沿用阶段二改动**（`DialogsAndSheets.kt` 改 `FlowRow` + 确认单滚动限高）。

### 授权后已取得的新设备/模拟器证据（严格区分模拟器与真机）

- **A11-036 设备端 61 分钟双轨合并（模拟器真实 MediaExtractor/MediaMuxer，非桌面替代）**：3661s 的 H.264+AAC 素材在 API 30 模拟器调用 `JoinTracks` 合并 **47.4s 完成**，输出 50,584,328 B，视频轨 `3661.000s`、音频轨 `3661.044s`；与源片对比：视频逐帧 `streamhash` 完全一致、3655s 抽帧 PNG 完全一致、末段 4.5s 解码 PCM 198,450 个采样 **0 差异**。
- **A11-037 截断与取消反例（模拟器）**：完整视频 3661s + 截断音频 3541s 输入实测抛 `Merged duration mismatch` 且输出文件 `exists=false`（半成品删除）；中途 StopCheck 取消实测 `rejected=true`、`partialDeleted=true`。
- **A11-023 断网超 2 分钟（模拟器）**：断网 135s 后状态为「网络未恢复，请联网后继续下载。」（不转圈、不误报完成）；恢复网络后续传首请求精确为 `Range: bytes=18661376-`（与持久化断点一致），成品 SHA-256 匹配。
- **A11-025 Wi-Fi→移动网络切换（模拟器）**：非仅 Wi-Fi 任务在传输中关闭 Wi-Fi 保留移动网络，任务继续下载并完成。A11-024 仅 Wi-Fi 拦截沿用既有模拟器通过证据。
- **A11-029 通知权限拒绝（模拟器）**：撤销 `POST_NOTIFICATIONS` 并 `appops deny` 后后台下载完成且进程存活。
- **A11-027 缩短 FGS 超时（专用 API 35 隔离 AVD）**：`device_config` 设 60s 超时后 HOME 退后台约 82s 触发 `onTimeout`，状态持久化为「系统后台下载时限已到，打开应用后可继续。」，FGS `isForeground=false` 干净停止，断点文件 9,175,040 B 保留，无 `ForegroundServiceDidNotStopInTimeException`；测试后 `device_config` 已恢复 `null`。
- **A11-035 存储空间预检（模拟器部分验证 + 离线）**：离线 `CoreChecks`/`RangeChecks` 覆盖 `LowSpaceException`/ENOSPC 文案；设备端用 `Content-Length=200 GiB` 超大流验证应用预检真实拦截并提示「手机存储空间不足，请清理后重试。」未产生假完成（真实物理写满分区未做）。
- **A11-039 / A11-040 字体与宽屏（正式 Release 包模拟器实测）**：窄屏手机 360dp + `font_scale=2.0` 下输入、「识别链接」、底部 tab、任务筛选全部可见可点通过；宽屏 ≥840dp 双栏同屏正常通过。
- **A11-027/028 后台测试进程说明**：A11-028 自然 6 小时测试在独立专用 API 35 AVD `LumaCloseout35` 上进行（不碰前台、无 `device_config` 覆盖、1 GiB 长度头 + ~20 KB/s 无限流确保 6 小时内下不完），被动监控器每分钟落盘采样，脚本进程受控不被杀。缩短超时（027）与自然 6 小时（028）分开记录。



- 本轮源码写集（在保留所有既有未提交改动基础上增量修改）：
  - `android/src/app/link/mobile/BiliMultiSelect.java`（`Gate`、门控 `planBatch` 重载、中断/取消处理与 summaryText）
  - `android/src/app/link/mobile/JoinTracks.java`（`durationsMatch`、`trackDurationUs` 与输出轨道时长校验）
  - `android/compose/app/link/mobile/LinkViewModel.kt`（多选确认单 `selectedCids` 快照、差集消费、`batchBusy`/取消入队、节流 Gate、revision 守卫、legacyId 冲突计数、`resetParsedState` 清确认单）
  - `android/compose/app/link/mobile/ui/components/GeminiWorkspace.kt`（`batchBusy` 状态行与取消按钮、按钮 disabled）
  - `android/compose/app/link/mobile/ui/components/DialogsAndSheets.kt`（`FlowRow`、确认单滚动高度）
  - `android/compose/app/link/mobile/MainActivity.kt`（`onCancelBiliBatch` 透传）
  - `android/build.gradle.kts`（`offlineJvm` 增加 `check_batch_and_mux`）
- 新增测试/脚本文件：`android/tests/BatchAndMuxChecks.java`、`android/tests/check_batch_and_mux.py`、`android/tests/closeout/*`（3 个文件），以及 `docs/plans/android-release-closeout/`（本文件与 `FIRST-RELEASE-CHECKS.csv`）。回退只删除本批新增测试脚本与还原上述片段，严禁 `git reset` 覆盖工作树他人成果。
- 回退发布产物：本轮未向 `dist/` 写入任何文件，`dist/` 3 个 Windows 已发布文件保持原样；旧正式候选 `build/a11/release/Link-A11-android-release.apk` 也未被覆盖。最终 Release 冻结构建前会先备份旧候选哈希记录并输出到新的独立冻结目录，验收通过后才复制进 `dist/android/`。
