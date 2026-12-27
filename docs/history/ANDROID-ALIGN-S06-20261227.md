# ANDROID-ALIGN-S06-20261227 · S06 逐集画质、轨道与登录边界

- 计划：[S06](../plans/android-alignment/S06.md)，[对齐计划总表](../plans/android-alignment/README.md)
- 源码基线：当前工作树（2026-12-27），本轮只新建纯 Java 模型、JVM 测试与检查脚本，未修改任何现有文件。
- 实际包摘要：本轮未构建、未安装、未更新 `dist`（无新增 APK 摘要）；仅提交待主对话串行复跑的离线源码与断言。
- 结论边界：受任务约束未执行 `javac`/`java`，下表“开发中”均指代码与测试断言已写、尚未实际复跑，不代表离线通过。

## 主对话定稿验收结论（本节为最新状态，覆盖下方 worker 交付草稿中的「待复跑/未运行」字样）

- 定稿时间：2026-12-27 03:23 · 所有 JVM 测试均由主对话通过 `run_serial.py` 串行锁执行；真机 ADB/UI/安装只由主对话在 RMX2176（Android 12）单线程独占执行。
- 实际 APK：`link-mobile-debug.apk`（含 `BiliTrackPlan` 等模块与 `Part.durationSec` 本集时长展示、`UiEvent.NavigateTo` 导航修复），串行 `assembleDebug` 通过后 `install -r` 保数据安装。未 commit/push、未更新 `dist`、未动签名。

### 已串行复跑通过的离线测试

- `android/tests/check_s06_track.py`：`PASS 173 checks`（`BiliTrackPlan` 与 `Session`：可见/可下/设备可处理分层、统一档不匹配、显式改选/跳过、禁静默降档、实际轨道核对、首读重试旧代次拒绝、切集/切模式/刷新/权限与注销失效、单次票据防双击）。
- `android/tests/check_s06_auth_guard.py`：`PASS 56 S06AuthGuardChecks`（`BiliAuthSessionGuard`：ANONYMOUS/AUTHENTICATED/EXPIRED 状态、登录/会员档位权限原因、按 sessionTag+loginRequired+generation 隔离缓存、登录/注销/鉴权拒绝清缓存与迟到回调拒绝、Cookie/SESSDATA 等脱敏验证）。
- `android/tests/check_s05_enqueue.py`：`PASS 54 S05EnqueueChecks`（`BiliEnqueueVerifier`：入队项与确认快照逐规格核对、权限变化失效、子集重试与单次消费票据；支持入队前轨道核对）。
- `android/tests/check_media_selection.py`：`PASS 46 media and share checks`（含 `durl`/`hdmp4` 单文件路径解析、大小字段、非白名单伪装域名拒绝；`PublicMedia` 本轮新增 `Part.durationSec` 后复跑全过）。

### S06 定稿验收表

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S06-1a 逐集画质/编码不匹配识别与改选/跳过（离线模型） | 3 集不同画质与编码夹具（含目标 1080P 仅在部分集有、部分集仅 HEVC 或锁定会员档），统一指定 1080P | 列出所有不匹配项与原因；未显式改选或跳过前 `canSubmit()==false` 禁止提交；改选非可下列表内规格抛异常拒绝；不支持静默降档；跳过项排除；未知大小显示「待定」不出现 0 | 离线通过 | `BiliTrackPlan.java`、`S06TrackChecks.java`、`check_s06_track.py`（173 项） | 对照 BDL/Windows bili_batch 概念 | 尚未把 `BiliTrackPlan` 接到 Glasmio 确认弹窗 UI（模型层完成） |
| S06-1b 真机指定 480P 实际轨道与输出规格核对 | RMX2176 未登录公开多 P `BV1h7pteyEww` 非连续选 P1/P48/P58，多选弹窗指定画质 `480P` 并下载 | 确认弹窗明示「目标画质：指定画质 480P（不可用集按实际可用画质）」；实际完成 3 集，成品文件名 `...-P1-32.mp4`、`...-P48-32.mp4`、`...-P58-32.mp4`（qn=32 即 480P），PC `ffprobe` 验证全部为 `h264 852x480`（480P 宽 852 高 480）+ `aac` 音轨合并 MP4，未静默降到 360P 或 720P | 实机通过 | `S05/s053-device-download-receipts.json`、成品 `ffprobe` 输出（时长 200.87s / 18.65s / 317.03s 与 P1/P48/P58 对应） | 对齐「用户确认规格与收到轨道相符」 | 测试文件与记录已在测后 100% 清理还原（原 23 条记录、19 个公共文件） |
| S06-2a 首读失败重试与迟到回调隔离（离线模型） | `BiliTrackPlan.Session` 首读失败 → `beginLoad` 重试新代次 → 旧代次回调 `completeLoad`；`BiliAuthSessionGuard` 注销后迟到回调 `applyTracksIfValid` | 旧代次回调返回 false 不覆盖新状态；注销/权限变化后旧 token 无法写入轨道或恢复缓存 | 离线通过 | `check_s06_track.py`、`check_s06_auth_guard.py` | 符合「旧回调无效」规则 | 无 |
| S06-2b 切集与切画质后预览文件名/时长一致（真机纯预览，零下载） | RMX2176 分享 `https://www.bilibili.com/video/BV1h7pteyEww?p=2` → 读取分集与画质 → 切集到 P3 → 切画质 360P 再切回 480P → 展开下载选项读取预览文件名 | 分享 `p=2` 默认选中 P2 且元信息显示 `本集 27:21`（B 站 API P2 `duration=1641s` = 27:21 精确一致）；切到 P3 后变为 `本集 28:43`（API P3=1723s = 28:43 精确）；切 360P 预览文件名变为 `...-P3-16.mp4`（qn16=360P），切回 480P 变为 `...-P3-32.mp4`（qn32=480P），分集保持 P3；大小未知标「大小待定」；测试全程未点下载，最终清空草稿后持久 `.name` 任务数 23→23 零新增 | 实机通过 | `S06/device-s06-p2-initial.png`、`device-s06-preview-360p.png`、`device-s06-preview-480p.png`、`S06/s06-preview-consistency.json` | 修复后本集时长不再只显示全合集总时长 | 无 |
| S06-2c 切模式返回、排队后刷新与权限变化使确认失效（离线模型） | `BiliTrackPlan.Session.switchOutputMode`（video↔audio）切回原画质恢复/回退说明且旧确认失效；`refreshEpisodeTracks` 后轨道消失使确认失效；`onAuthChanged`/`onLogout` 使非公开确认失效；`consumeConfirm` 同票据第二次 false | 全部按预期通过（173 项内断言）；切集本身不丢逐集确认计划 | 离线通过（模型层，UI 模式切换接线待 S08 模式按钮落地时一并接入） | `check_s06_track.py` | 对齐交互准则「模式常显可逆」 | 无 |
| S06-3a 未登录公开 DASH 双轨路径（真机实网） | RMX2176 未登录公开多 P 指定 480P 下载 3 集 | 实际走 DASH 分支（下载状态依次显示 `下载视频`→`下载音轨`/`正在合并音画`→`已完成 · Download / Link`），输出为合并封装 MP4，`ffprobe` 双轨 h264+aac 完整可解码，时长与源一致；发布成功 `.file` 回执落盘且未写 `.sealed`（`sealed_present=false`） | 实机通过 | `S05/s053-device-download-receipts.json` 与 PC `ffprobe` 输出 | 对齐 BDL/Link 480P 双轨合并 | 无 |
| S06-3b 单文件 `durl`/`hdmp4` 路径 | 离线 `MediaChecks` 构造 `durl`（含 http/非白名单域拒绝等反例）与 `hdmp4` 单文件 JSON；真机公开样例触发 | 离线 `Stream` 构造对合法单文件 MP4 读取 `url/size` 并拒绝非 `trustedBiliCdn` 伪冒域（`check_media_selection.py` 46 项全过）；`Stream` 对存在 DASH 的响应优先走 DASH，真机公开样例 `BV1h7pteyEww` 与 `BV12FCMz4EsD` 均返回 DASH 双轨，本轮未在真机公开样例中触发单文件 durl 分支 | 离线通过（真机单文件分支未触发） | `MediaChecks.java:35-51`、`check_media_selection.py` | 单文件分支仅当 playurl 响应无兼容 DASH 而走 `durl` 时进入 | 找一个服务端只给 `durl` 的公开旧视频（或接口夹具回环注入）补真机单文件合并/封装路径 |
| S06-3c 未登录 / 已授权 / 过期 / 有权限高画质及注销缓存失效 | 未登录真机已测；其余三态（已授权登录 Cookie、过期会话、会员高画质）需要授权测试账号 | 未登录公开画质（可见 720P/480P/360P、480P 可下）已实机验证；「已授权、过期、会员高画质」三态**缺授权测试账号未实测**，不标通过。注销后缓存失效已由 `BiliAuthSessionGuard`（按 sessionTag/loginRequired/generation 隔离、logout 与 `onAuthRejected` 清空缓存并作废代次、凭证脱敏）离线验证 | 部分受阻（未登录实机通过；已授权/过期/会员高画质缺授权账号受阻；注销缓存失效离线通过） | `S06` 截图与 JSON；`check_s06_auth_guard.py` | 未取证 | 需负责人提供测试用小号 Cookie（或扫码授权测试会话）后按三态复测 |

### S06 变更文件补充（相对下方 worker 草稿）

- `BiliTrackPlan.java`（worker 新建，173 项通过）之外，本轮其他支撑模块：`BiliAuthSessionGuard.java`（56 项通过）、`BiliEnqueueVerifier.java`（54 项通过）。
- 本轮顺手改进单集时长展示：`PublicMedia.Part` 新增 `durationSec`（解析 API `pages[].duration`，`durationSec=p.optLong("duration",0)`，兼容无该字段默认 0 不显示），`GeminiWorkspace.kt` 分集元信息行在「共 N 集」后追加「本集 mm:ss」（或 h:mm:ss），解决先前只显示全合集 57 小时总时长导致用户难以核对单集时长的问题；已通过 `assembleDebug` 和真机截图验证。
- 下方草稿中「待主对话串行 JVM 复跑」的状态均已由本节复跑结果取代。


---

## 验收表

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S06-1 统一档不匹配与逐集处置 | 3 集夹具：第 1 集 1080P h264 + 720P h264；第 2 集仅 1080P/720P hevc；第 3 集 1080P VIP 锁定 + 480P h264。统一指定 `80/h264` | 预期列出第 2 集编码不一致、第 3 集会员锁定共 2 项 mismatch，未处置 `canSubmit=false`；逐集改选有效 hevc + 跳过第 3 集后可提交；不可下载/VIP/设备不支持规格改选抛 `IllegalArgumentException`；未知大小显示“待定”。实际：代码与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `android/src/app/link/mobile/BiliTrackPlan.java`；`android/tests/S06TrackChecks.java` 第 1～6 节；`android/tests/check_s06_track.py` | 对齐 Windows 批量逐集画质不静默降档；未与竞品同条件对测 | 主对话串行运行 `check_s06_track.py` |
| S06-1 下载实际轨道核对 | 对已确认计划传入实际 `{episodeKey: Spec}` 映射：完全一致、换编码、换音轨、缺集、跳过集泄漏、未完成计划 | 预期完全一致返回空差异；换编码/换音轨逐项检出中文原因；缺集、额外跳过集、未完成计划均不得通过。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `android/tests/S06TrackChecks.java` 第 6 节；`BiliTrackPlan.Plan.assertDownloadMatches` | 与 Windows 实际轨道核对目标一致；未取证竞品 | 主对话串行复跑 |
| S06-2 首读失败重试与旧回调 | `beginLoad` → `loadFailed(ep1)` → 重试 `beginLoad` 得到新 generation；旧 generation `completeLoad` 在重试前后均返回 false | 预期旧回调丢弃、不写入/不覆盖缓存；新 generation 回调成功。实际：状态机与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `BiliTrackPlan.Session`；`S06TrackChecks` 第 7 节 | 对齐取消/重试释放与迟到回调隔离原则 | 主对话串行复跑 |
| S06-2 切集保持逐集计划 | 3 集计划逐集改选/跳过后 `selectEpisode(ep2)` | 预期焦点切换，计划 token、逐集来源与跳过标记保持不变。实际：代码与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `BiliTrackPlan.Session.selectEpisode`；`S06TrackChecks` 第 8 节 | 对齐位置保持与逐集确认 | 主对话串行复跑 |
| S06-2 切模式返回与恢复/回退 | 已确认计划切 `audio` 再切回 `video`；另造原 1080P 消失、仅剩 480P/360P 场景 | 预期切模式使旧 token 失效、`confirmationValid=false`，保留逐集计划；原档位仍在时恢复并说明需重新确认，原档位消失时回退并给出“原画质已不可用，已选最高可用 480P”，不自动沿用旧确认。实际：代码与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `BiliTrackPlan.Session.switchOutputMode`；`S06TrackChecks` 第 9～10 节 | 对齐模式常显可逆、改档说明原因；未做真机 UI | 主对话串行复跑 |
| S06-2 排队后解析刷新 | 已确认轨道仍在且权限未变；轨道消失；权限状态变化 | 预期仍在且权限未变时保留确认并返回“已核对刷新”；消失/权限变化使该集确认自动失效并生成 mismatch，禁止静默换轨。实际：代码与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `BiliTrackPlan.Session.refreshEpisodeTracks`；`S06TrackChecks` 第 10～11 节 | 对齐排队后刷新确认与失败交代 | 主对话串行复跑 |
| S06-2 登录变化/注销缓存与票据防重 | 登录专属 1080P 与公开档混合；`onAuthChanged` 换标签；`onLogout`；`confirmTicket` 连点两次 | 预期仅非公开免费档确认失效、计划登录标签更新、旧 token 作废；注销清空缓存登录专属档只保留公开档；同票据第二次消费 false。实际：代码与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `BiliTrackPlan.Session.onAuthChanged/onLogout/consumeConfirm`；`S06TrackChecks` 第 12～13 节 | 对齐切账号旧确认失效与隐私边界 | 主对话串行复跑；真实账号权限另见 S06-3 |
| S06-3 真机公开样例（单文件与 DASH） | 公开 B 站样例分别走单文件 MP4 与 DASH 轨道，核对逐集预览、实际轨道、切换/刷新 | 预期预览字段与实际下载规格一致、未知大小“待定”、无静默改档。实际：未开始 | 未开始（待主对话真机验证） | 待主对话真机记录；本卡仅提供纯 Java 模型与离线断言 | 未取证竞品 | 主对话接线并安装后，在授权真机选公开样例复测 |
| S06-3 未登录/已授权/过期/会员画质 | 未登录公开档、已授权高画质、授权过期、会员画质、注销后缓存 | 预期未登录只可下公开档、过期/注销后高画质确认失效、会员档仅会员可下且显示锁定原因。实际：真实账号部分未开始；公开可测路径为未登录公开 480P/360P 单文件与 DASH 预览/下载、未登录对 1080P 的锁定原因与不可提交断言、注销缓存清理与登录标签变化离线状态机；已授权/过期/会员真实账号权限与真机成品需真实账号验证 | 受阻（缺授权账号） | 离线模型 `BiliTrackPlan` 与 `S06TrackChecks` 第 2、12、13 节；真机待补 | 未取证竞品 | 由主对话提供已授权测试账号（及过期/会员样例）后，按未登录→已授权→注销顺序真机复测；先复跑公开路径 |

## 变更文件清单（全部新建，未修改现有文件）

- `android/src/app/link/mobile/BiliTrackPlan.java`：纯 JDK 逐集轨道规格、分层计数、统一档不匹配、显式改选/跳过、下载规格核对与会话状态机。
- `android/tests/S06TrackChecks.java`：离线 JVM 断言，覆盖 S06-1 与 S06-2 全部列出的分支。
- `android/tests/check_s06_track.py`：串行 `javac`/`java` 检查脚本（各 `timeout=90`，堆 256 MiB，临时目录自动清理）。
- `docs/history/ANDROID-ALIGN-S06-20261227.md`：本报告。

未触碰 `BiliMultiSelect.java`、`BiliOutputPlan.java`、`BiliFeedPlan.java`、`PublicMedia.java`、`LinkViewModel.kt`、`docs/NEXT.md` 等现有文件。

## 公开 API 签名摘要

入口类 `app.link.mobile.BiliTrackPlan`（只 import `java.*`，不依赖 `android.*`/`org.json.*`）：

- 枚举：`QualityTier { VISIBLE_ONLY, DOWNLOADABLE, DEVICE_INCOMPATIBLE }`，`Source { EXPLICIT_PER_EPISODE, INHERITED_UNIFIED, SKIPPED }`
- `Spec(String qualityId, String codec, int fps, String audioId, boolean hasAudioTrack, Long estimatedBytes)`；方法 `displaySize()`（null/≤0 归为“待定”）、`fpsLabel()`（0 → “未知帧率”）、`audioLabel()`（区分“音轨 id”/“无音轨（仅视频）”/“未提供音轨信息”）
- `TierCounts(int visible, int downloadable, int deviceProcessable)`
- `TrackOption(Spec spec, boolean requiresLogin, boolean requiresVip, boolean codecAllowedForDevice)`；工厂 `free/loginOnly/vipOnly/deviceUnsupported`；`tier(loggedIn, vipAllowed)`、`downloadable(...)`
- `EpisodeAvailability(String episodeKey, String title, List<TrackOption> tracks, boolean loggedIn, boolean vipAllowed)`；`downloadableTracks()`、`tierCounts()`
- `EpisodeChoice(String episodeKey, String title, Spec spec, Source source, boolean confirmed)`
- `Mismatch(String episodeKey, String title, Spec expected, List<Spec> candidates, Spec closest, String reason)`；`describe()`
- `MismatchReport(Plan plan, List<Mismatch> mismatches, boolean needsExplicitResolution)`
- `DownloadDiff(String episodeKey, Spec expected, Spec actual, String reason)`
- `ModeSwitchResult(String mode, String qualityId, String codec, boolean restoredOriginal, String reason)`
- `RefreshResult(boolean retained, boolean invalidated, String message, Plan plan, Mismatch mismatch)`
- `AuthChangeResult(boolean changed, Plan plan, List<String> invalidatedEpisodes, String message)`
- `classifyTier(String qualityId, String codec, int width, int height, boolean loggedIn, boolean vipAllowed, boolean codecAllowedForDevice)`
- `applyUnifiedQuality(List<EpisodeAvailability> availability, String targetQualityId, String targetCodecOrNull)` / 带 `String loginSessionTag` 重载 → `MismatchReport`（`report.plan()` 为初版计划）
- `resolveByOverride(Plan plan, String episodeKey, Spec chosenSpec, EpisodeAvailability availability)` → 新 `Plan`（新 token；规格不在实际可下载列表抛 `IllegalArgumentException`）
- `resolveBySkip(Plan plan, String episodeKey)` → 新 `Plan`（新 token；标记 `SKIPPED`）
- `qualityLabel(String qualityId)`（如 `32 → 480P`、`80 → 1080P`）

`BiliTrackPlan.Plan`（不可变）：

- `choices()`、`token()`、`loginSessionTag()`、`targetQualityId()`、`targetCodec()`、`choice(episodeKey)`、`acceptsToken(candidate)`
- `previewLines()`：`分集标识 | 清晰度/qualityId | 编码 | 帧率 | 音轨 | 大小`
- `mismatches()`、`needsExplicitResolution()`、`mismatchReport()`
- `submittableChoices()`（仅已确认继承项/显式改选项）、`canSubmit()`（仍有未处理 mismatch 或无可提交项时为 false）
- `assertDownloadMatches(Map<String, Spec> actualSpecMap)` → `List<DownloadDiff>`（空列表才表示逐集完全一致；未完成计划、缺集、额外集均报失败）
- `tierCounts()`、`episodeTierCounts(episodeKey)`

`BiliTrackPlan.Session`：

- 构造：`Session()` / `Session(String loginSessionTag)`
- 读入：`beginLoad()` → `long`，`loadFailed(episodeKey)`，`completeLoad(long token, EpisodeAvailability result)` → `boolean`
- 只读状态：`generation()`、`qualityContextToken()`、`loginSessionTag()`、`confirmationValid()`、`plan()`、`focusedEpisodeKey()`、`outputMode()`、`lastNotice()`、`canSubmit()`、`availability(episodeKey)`
- 计划：`applyUnifiedQuality(targetQualityId, targetCodecOrNull)` 及带列表重载，`resolveByOverride(episodeKey, chosenSpec, availability)`，`resolveBySkip(episodeKey)`
- 交互：`selectEpisode(episodeKey)`、`switchOutputMode("video"|"audio"|"mp3")` → `ModeSwitchResult`、`refreshEpisodeTracks(episodeKey, newAvailability)` → `RefreshResult`
- 权限：`onAuthChanged(newLoginSessionTag)` → `AuthChangeResult`、`onLogout()` → `AuthChangeResult`
- 确认票据：`confirmTicket()`（当前上下文 token）、`consumeConfirm(ticket)`（校验当前 token 且 `plan.canSubmit()`，同票据只成功一次）

## 测试命令与结果

- 命令（仓库根目录，主对话串行执行，确保无其他重型 JVM 并发）：
  - `.venv/Scripts/python.exe android/tests/check_s06_track.py`（或 `python android/tests/check_s06_track.py`）
- 脚本行为：优先 `JAVA_HOME/bin/javac(.exe)`，其次 `shutil.which("javac")`，再回退 `D:/jdk21/bin`；两个 subprocess 均 `timeout=90`；`javac -J-Xmx256m`，`java -Xmx256m -ea`；临时目录位于 `.tmp` 自动清理；成功打印 `S06TrackChecks: PASS <N> checks` 与 `PASS S06 offline track plan and session checks`。
- 实际结果：**未运行**（任务禁止执行 `java`/`javac` 及调用 Java 的脚本）。已做的静态自查：只 import `java.*`，无 `android.*`/`org.json.*`；括号/字符串定界平衡；检查脚本 Python AST 语法通过。编译与断言结果以主对话复跑为准。

## 已知风险与回退

- 风险：本文件未实际经过 `javac`，可能存在编译细节或断言输出需微调；`Plan`/`Session` 在 `BiliTrackPlan.java` 内以嵌套类暴露，接线时需使用 `BiliTrackPlan.Plan`/`BiliTrackPlan.Session` 全名。
- 风险：`refreshEpisodeTracks` 对“权限位发生变化但轨道仍可下”的情况采取保守失效策略，宁可要求重新确认也不沿用旧确认；若产品希望公开档在登录位变化时保留，可在接线评审中收紧为仅非公开/权限收紧时失效。
- 回退：本轮只新增上述 4 个文件，回退时仅删除这 4 个新增文件即可，不涉及现有源码或数据。

## 主对话接线建议

1. **PublicMedia/解析适配层（不把 JSON 传进本类）**：在上层把 `PublicMedia.Stream` 与 playurl 的可见轨道转为 `BiliTrackPlan.TrackOption`/`EpisodeAvailability`。`episodeKey` 复用 `BiliSelectionSession.Episode.key`（`workId:cid`），绝不用标题。`qualityId` 用接口清晰度编号字符串（如 `"80"`/`"64"`）；`codec` 映射 `avc1→h264`、`hev1/hvc1→hevc`、`av01→av1`；`fps` 取已知帧率，未知填 0；`audioId` 取实际音频轨 `id`（如 `"30280"`/`"30232"`），纯视频明确传 `("none", false)`，未拿到音轨信息传 `("", false)`；`estimatedBytes` 仅在服务端大小 `> 0` 时传入，否则传 `null`（本类会把 `≤0` 归为“待定”）。`requiresLogin`/`requiresVip` 按接口权限/清晰度标记填写，`codecAllowedForDevice` 由设备 `MediaCodec` 能力探测，不能只看清晰度。
2. **逐集加载与确认卡**：每集首读调用 `session.beginLoad()`，回调携带 generation 调 `session.completeLoad(token, availability)`，返回 false 时丢弃结果；全部集读完后 `session.applyUnifiedQuality(targetQualityId, targetCodec)`，把 `MismatchReport.mismatches` 展示在确认卡（`reason`、`candidates`、`closest` 可直接用）。用户逐集改选调用 `session.resolveByOverride(key, chosenSpec, availability)`（`chosenSpec` 必须取自该集当前可下载候选），跳过调用 `session.resolveBySkip(key)`。`Plan.previewLines()` 与 `tierCounts()`/`episodeTierCounts()` 可用于逐集明细和“可见/可下载/设备可处理”计数。
3. **刷新、模式与权限**：排队后重新解析某集调用 `session.refreshEpisodeTracks(key, newAvailability)`；`retained=false && invalidated=true` 时把 `mismatch` 重新打开为待处理，绝不沿用旧确认。切视频/原音轨/MP3 时调用 `session.switchOutputMode(mode)`，`restoredOriginal=false` 时展示 `reason`（如“原画质已不可用，已选最高可用 480P”），切模式后必须重新拿票据确认。登录标签变化调 `session.onAuthChanged(tag)`，注销调 `session.onLogout()`，并用返回的 `invalidatedEpisodes` 刷新确认卡。
4. **提交与下载后核对**：仅在 `session.plan().canSubmit()` 为 true 后取 `confirmTicket()`，用户点击确认时 `consumeConfirm(ticket)` 消费一次；随后把实际交给下载器的轨道规格组装成 `Map<String, Spec>` 调 `plan.assertDownloadMatches(actualMap)`，返回非空时禁止入队/合并并展示差异。避免任何层用“最高可用”直接替换已确认的逐集规格；唯一允许的显式改档入口是 `resolveByOverride` 或用户在确认卡上确认的新计划。
5. **真机 S06-3**：主对话复跑离线通过后，先用公开样例分别核对单文件与 DASH 路径的逐集预览和实际成品轨道；随后在具备授权账号时补未登录→已授权→过期→注销顺序，缺账号期间只报公开路径结果，不把离线状态机测试写成真实账号权限通过。

## 下一卡

- 下一卡为 S07 大文件、CDN 与双轨长视频（见 [S07](../plans/android-alignment/S07.md)）；本卡真机与接线完成前不进入。
