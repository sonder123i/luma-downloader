# ANDROID-ALIGN-S11-20261227 · 媒体容器与编码重封装兼容性矩阵规划器

> **主对话复跑确认（2026-12-27 03:34）**：`check_s11_container_rules.py` 已串行实测通过，输出 `PASS 921 S11ContainerRulesChecks`（下方草稿中的「待复跑/开发中」字样均以此实测结果取代；模块为独立纯规则层，未直接修改生产 MediaMuxer 调用）。

- 计划：[S11](../plans/android-alignment/S11.md)（通用媒体输出与 HLS 扩展）、[S08](../plans/android-alignment/S08.md)（音频、封面、字幕和弹幕）。
- 源码基线：当前工作树（2026-12-27）。本轮只新建 4 个文件，未修改任何现有代码或既有报告；不执行 `java`/`javac`/`gradle`/`ffmpeg`/`adb` 或任何子进程，不联网，不做文件副作用，不做 git 写操作。
- 实际包摘要：本轮未构建、未安装、未更新 `dist`，无新增 APK。
- 结论边界：受任务约束未执行 `java`/`javac` 或任何子进程，纯 JDK 工具与断言状态为**开发中（代码已写，待主对话串行 JVM 复跑）**。

## 验收与范围表（README 七列格式）

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S08-1 / S11-2 原音轨不无谓转码与 MP3 真实编码边界 | 源音轨 `aac`/`mp3`/`opus`/`mp3float`/`mp4a` 分别对期望后缀 `m4a`/`mp3` 调用 `planAudioOutput` | 预期：`aac→m4a`、`mp3→mp3`（含 `mp3float` 别名）为 `DIRECT_REMUX` 且 `transcodeRequired=false`；`opus→m4a`、`mp3→m4a` 为 `NEEDS_TRANSCODE` 且提示需转 AAC；`aac→mp3`、`opus→mp3` 为 `NEEDS_TRANSCODE` 且原因含「需调用 MP3 编码器实际转码，不能只重命名后缀」；非法后缀 `wav`/`mp4`/空/null 抛 `IllegalArgumentException`。实际：规则与断言已写，待主对话串行 JVM 复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `android/src/app/link/mobile/MediaContainerRules.java`；`android/tests/S11ContainerRulesChecks.java` `checkPlanAudioOutput`；`android/tests/check_s11_container_rules.py` | 对齐「MP3 是真实可解码 MP3，不是改后缀冒充」；未调用真实编码器，真机编码由 S08 真机场景验证 | 主对话串行运行 `android/tests/check_s11_container_rules.py` |
| S08-1 / S08-2 / S11-2 容器重封装矩阵（视频/音频） | `Container` 6 种 × 视频编码 h264/hevc/av1/vp8/vp9/未知 × 音轨 aac/mp3/opus/vorbis/ac3/flac/alac/未知 | 预期：MP4 支持 h264/hevc/av1 与 aac/mp3，拒 vp8/vp9、拒 opus/vorbis 并提示转 AAC 或换 MKV/WebM；MKV 支持 h264/hevc/av1/vp8/vp9 与 aac/mp3/opus/vorbis/ac3/flac；WEBM 仅 vp8/vp9/av1 与 opus/vorbis，拒 h264/hevc 时原因含「WebM 容器不支持 H.264/H.265 视频轨，需转码或改用 MKV/MP4」，拒 aac；TS 支持 h264/hevc 与 aac/mp3，拒 av1/opus；M4A/MP3 含视频轨返回「目标为纯音频容器，不包含视频轨」；MP3 容器拒 aac 返回「AAC 原音轨不能直接改后缀当 MP3，需编码转换为 MP3」。别名 avc1/avc/x264→h264、hev1/hvc1/h265/x265→hevc、mp4a→aac、mp3float→mp3。实际：矩阵与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `MediaContainerRules.java` `canRemux`/`checkVideoCodec`/`checkAudioCodec`/`normalizeCodec`；`S11ContainerRulesChecks.java` `checkMp4Rules`/`checkMkvRules`/`checkWebmRules`/`checkPureAudioContainers`/`checkTsRules`/`checkGlobalInvariants` | 规则按容器格式能力保守制定（Android MediaMuxer 实际支持按设备 API 为准）；未接 FFmpeg/MediaMuxer | 主对话串行复跑 |
| S08-2 / S11-2 字幕内嵌能力分离判定 | `canEmbedSubtitle(container, format)` 覆盖 srt/ass/webvtt/mov_text 及大小写/空白 | 预期：MKV 支持 srt/ass/webvtt；MP4 仅支持 mov_text，直接 `srt`/`ass`/`webvtt` 返回 false（不把 srt/ass 归一为 mov_text）；WEBM/M4A/MP3/TS 返回 false；null/空白抛 `IllegalArgumentException`。`canRemux` 只管音视频，字幕参数不干扰其结论。实际：规则与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `MediaContainerRules.java` `canEmbedSubtitle`；`S11ContainerRulesChecks.java` `checkSubtitleMatrix` | 参照 Seal/Windows 工具箱字幕处理思路；真实 SRT→mov_text 转换与时间轴仍由上层/实测覆盖 | 主对话串行复跑 |
| S11-1 / S11-3 / S08-3 真机完整/中断、长转换取消、低空间、重启与输出落盘一致性 | 真实 TS/fMP4/分离音轨样例，真机 MediaMuxer/MediaCodec 编码封装、字幕烧录或内嵌、取消与空间检查 | 预期：接线方先经本矩阵判定可直封装或需转码，再走真机实际封装；中断/取消不产生假完成，临时产物归属可查。实际：未开始真机接线与验证；本类不操作文件/进程/设备 | 未开始（待主对话真机接线与真机验证） | 待主对话接入后记录 | 容器格式支持 ≠ 设备 MediaMuxer/编码器实际支持；需真机取证 | 主对话按 S11/S08 卡在真机逐场景验收 |

## 容器能力矩阵（纯格式规则）

### 视频轨

| 容器 | 支持直接重封装的视频编码 | 明确拒绝（需转码或换容器） |
|---|---|---|
| `MP4`（`.mp4`） | `h264`、`hevc`、`av1` | `vp8`（不标准）、`vp9`（保守拒绝）、其他未知编码 |
| `MKV`（`.mkv`） | `h264`、`hevc`、`av1`、`vp8`、`vp9` | 列表外未知编码 |
| `WEBM`（`.webm`） | `vp8`、`vp9`、`av1`（允许无视频轨的纯音频 WebM） | `h264`/`hevc` →「WebM 容器不支持 H.264/H.265 视频轨，需转码或改用 MKV/MP4」；其他未知编码 |
| `TS`（`.ts`） | `h264`、`hevc` | `av1`（不常规支持）、`vp8`/`vp9`、其他未知编码 |
| `M4A`（`.m4a`）、`MP3`（`.mp3`） | 无（纯音频容器） | 任何非空视频轨 →「目标为纯音频容器，不包含视频轨」 |

### 音轨

| 容器 | 支持直接重封装的音轨编码 | 明确拒绝（需转码或换容器/换后缀） |
|---|---|---|
| `MP4` | `aac`、`mp3` | `opus`/`vorbis` →「容器对 Opus/Vorbis 音轨兼容性受限，需转 AAC 或换 MKV/WebM」；`ac3`/`flac`/其他未知编码 |
| `M4A` | `aac`、`alac`（可选支持） | `mp3`、`opus`/`vorbis`（提示转 AAC）、其他编码 |
| `MP3` | 仅 `mp3` | `aac` →「AAC 原音轨不能直接改后缀当 MP3，需编码转换为 MP3」；`opus`/`vorbis`/其他 |
| `MKV` | `aac`、`mp3`、`opus`、`vorbis`、`ac3`、`flac` | 列表外未知编码 |
| `WEBM` | `opus`、`vorbis` | `aac`（提示转 Opus/Vorbis 或改用 MKV/MP4）、`mp3`/其他 |
| `TS` | `aac`、`mp3` | `opus` →「TS 容器不支持 Opus 音轨，需转码或改用 MKV」；`vorbis`/其他 |

### 字幕内嵌（`canEmbedSubtitle` 独立判定）

| 容器 | 支持 | 不支持 |
|---|---|---|
| `MKV` | `srt`、`ass`、`webvtt` | `mov_text` 及其他 |
| `MP4` | 仅 `mov_text` | `srt`、`ass`、`webvtt` 及其他（SRT 字符串内嵌需上层先转为 mov_text，或改外挂字幕） |
| `WEBM` / `TS` / `M4A` / `MP3` | 无 | 全部（当前规则统一返回 false） |

### 音频输出计划（`planAudioOutput`）

| 源音轨（规范化后） | 期望后缀 | 模式 | `transcodeRequired` | 原因要点 |
|---|---|---|---|---|
| `aac`（含 `mp4a` 别名） | `m4a` | `DIRECT_REMUX` | `false` | 原 AAC 音轨直接封装 M4A，无转码损失 |
| `opus` / `mp3` / 其他非 AAC | `m4a` | `NEEDS_TRANSCODE` | `true` | 不能只改后缀冒充 M4A，需调用 AAC 编码器实际转码为 M4A |
| `mp3`（含 `mp3float` 别名） | `mp3` | `DIRECT_REMUX` | `false` | 原 MP3 音轨直接封装 MP3，无转码损失 |
| `aac` / `opus` / 其他非 MP3 | `mp3` | `NEEDS_TRANSCODE` | `true` | 需调用 MP3 编码器实际转码，不能只重命名后缀 |
| 任意 | 非 `m4a`/`mp3`（如 `wav`、`mp4`、空、null） | 抛 `IllegalArgumentException` | — | 仅支持 m4a/mp3 |

## 编码器与容器能力的区分说明（重要）

- 本类描述的是**容器格式规范层面**“某编码轨能否直接放进某容器”的保守规则，用于在规划阶段决定 `DIRECT_REMUX` 还是 `NEEDS_TRANSCODE`、选择容器，以及明确拒绝“改后缀冒充 MP3 / 把 Opus 塞进 M4A 不提示”等错误。
- **容器格式支持 ≠ 设备 MediaMuxer / MediaCodec 一定支持**：
  - 例如 `av1` in `MP4` 在容器标准上允许，本矩阵标为可重封装；但 Android `MediaMuxer` 是否接受 AV1 轨、系统是否有 AV1 硬件编码器，取决于设备 API 级别与厂商实现，真机必须用 `MediaMuxer` 实际轨道格式检查并做试封装，失败时按设备能力回退为转码或换容器。
  - `hevc` in `MP4`/`TS`、`flac`/`ac3` in `MKV` 等同样成立：容器规范允许不代表具体设备的 `MediaMuxer`、播放器或后续转码链路一定可读写。
  - `vp9`/`vp8` in `MP4` 本规则保守拒绝（部分播放器/复用器能放，但兼容面不稳），如需支持应由主对话在真机取证后调整规则，而不是绕过本矩阵硬塞。
  - `M4A` 的 `alac` 仅作为可选格式能力列明；Android 端实际编码/封装能力以真机验证为准。
- 本类不进行任何 IO、不探测文件、不调用编码器；未知或列表外编码一律返回不兼容并给出可读原因（不做静默放行）。涉及的未知时长/大小等「待定」语义仍按 S07/S11 各自报告处理，不在本类伪造为 0。

## 公开 API 签名与规则

入口类 `app.link.mobile.MediaContainerRules`（`final`，私有构造，全部方法静态，纯 JDK，仅 `import java.util.Locale`、`java.util.Objects`）：

- `enum Container { MP4, MKV, WEBM, M4A, MP3, TS }`
  - `String extension()`：`.mp4` / `.mkv` / `.webm` / `.m4a` / `.mp3` / `.ts`
  - `String displayName()`：中文显示名（如「MP4 视频」「M4A 音频」）
  - `boolean isAudioOnlyContainer()`：`M4A`、`MP3` 为 true
- `record Compatibility(boolean compatible, boolean requiresTranscode, String reason)`：紧凑构造器校验 `compatible=true` 时 `requiresTranscode` 不得为 true
- `enum OutputMode { DIRECT_REMUX, NEEDS_TRANSCODE }`
- `record AudioOutputPlan(String targetExtension, OutputMode mode, boolean transcodeRequired, String reason)`：紧凑构造器校验模式与 `transcodeRequired` 一致
- `static String normalizeCodec(String rawCodec)`：trim + 小写；`avc1`/`avc`/`x264`→`h264`，`hev1`/`hvc1`/`h265`/`x265`→`hevc`，`mp4a`→`aac`，`mp3float`→`mp3`，`opus`/`mp3`/`vp8`/`vp9`/`av1` 保持；未知编码小写原样返回；null/空白抛 `IllegalArgumentException`
- `static Compatibility canRemux(Container container, String videoCodecOrNull, String audioCodecOrNull, String subtitleFormatOrNull)`：纯音视频规则；`videoCodecOrNull==null` 表示无视频轨（纯音频输出），M4A/MP3 遇非空视频轨直接拒绝；`subtitleFormatOrNull` 不参与判定，字幕由 `canEmbedSubtitle` 单独判定；不兼容时 `compatible=false`、`requiresTranscode=true` 且 `reason` 为可读中文原因；兼容时 `compatible=true`、`requiresTranscode=false`
- `static boolean canEmbedSubtitle(Container container, String subtitleFormat)`：trim + 小写，不做别名归一；MKV 支持 `srt`/`ass`/`webvtt`；MP4 仅 `mov_text`；其他容器 false；null/空白抛 `IllegalArgumentException`
- `static AudioOutputPlan planAudioOutput(String sourceAudioCodec, String targetExtLower)`：目标后缀接受 `m4a`/`mp3`（大小写、首尾空白及前导点容忍），其他抛 `IllegalArgumentException`；`m4a` 仅 `aac` 直封装，`mp3` 仅 `mp3` 直封装，其余 `NEEDS_TRANSCODE`

## 变更文件清单（全部新建，未修改现有文件）

- `android/src/app/link/mobile/MediaContainerRules.java`：纯 JDK 静态容器/编码兼容矩阵与音频输出决策模型。
- `android/tests/S11ContainerRulesChecks.java`：离线 JVM 断言，覆盖枚举、别名归一、MP4/MKV/WEBM/M4A/MP3/TS 矩阵、字幕矩阵、`planAudioOutput` 全分支、非法输入与全矩阵不变量；末尾打印 `PASS <n> S11ContainerRulesChecks`。
- `android/tests/check_s11_container_rules.py`：独立检查脚本（`JAVA_HOME`/`shutil.which`/`D:/jdk21/bin` 回退；`javac -J-Xmx256m -encoding UTF-8`、`java -Xmx256m -ea`；各 `timeout=60`；临时目录位于 `<repo>/.tmp/` 自动清理；只编译 `MediaContainerRules.java` 与 `S11ContainerRulesChecks.java`）。
- `docs/history/ANDROID-ALIGN-S11-20261227.md`：本报告。

未触碰 `docs/NEXT.md`、`BiliOutputPlan.java`、`JoinTracks.java`、`CnIncrementalPlan.java` 或任何现有文件。

## 只读接线建议（本轮未修改现有代码）

- 在 S08 的输出规划层（`BiliOutputPlan` 及音频/MP3/原音轨互斥选择路径）中，对用户选择的输出后缀调用 `planAudioOutput(源音轨编码, 后缀)`：
  - 只有返回 `DIRECT_REMUX` 才可把原音轨直接封装为目标文件（如 AAC→`.m4a`、MP3→`.mp3`）。
  - 返回 `NEEDS_TRANSCODE` 时必须在界面上如实展示原因，并走真实编码器（AAC 编码或 MP3 编码）生成目标文件；禁止仅修改扩展名或直接拷贝流生成 `.mp3`/`.m4a`。
- 在双轨合并/重封装入口（`JoinTracks` 及未来通用输出封装器）选择目标容器前调用 `canRemux`：
  - `compatible && !requiresTranscode` 时才尝试原轨直封装；否则按 `reason` 提示转码或改容器（例如 Opus 音轨优先选 MKV/WebM，而不是硬塞 M4A）。
  - 需要选容器时可据此给出建议：视频含 VP9、音轨 Opus → MKV/WebM；AAC 音轨 + H.264 → MP4/M4A 均可；TS 输出避免 Opus/AV1。
- 字幕内嵌单独调用 `canEmbedSubtitle`：MP4 内嵌仅在字幕已转换为 `mov_text` 后放行，原始 `srt`/`ass` 应走转换流程或外挂；MKV 可直接内嵌 srt/ass/webvtt。
- 真机接线时务必在 `canRemux` 通过后再做设备能力探测/试封装：`MediaMuxer.addTrack` 与 `MediaCodec` 编码能力以设备实际返回为准；若设备不支持（如部分旧机型的 AV1/HEVC 封装），需将规划结果降级为转码或提示用户，并保留失败样例与修复前后差异到 S11/S08 真机报告。
- 容器规则不能替代 S08-3 的附件回执账本与 S11-3 的取消/低空间保护：转码取消不产生假完成、临时产物归属、主文件摘要锁定仍由对应模块负责。

## 测试命令与结果

状态：**开发中（代码已写，待主对话串行 JVM 复跑）**。本轮受铁律约束未运行 `javac`/`java`，仅对源码做了人工与静态括号/导入检查（`MediaContainerRules.java` 仅 `java.util.*` 导入；测试类引用与方法签名已逐项核对）。请主对话串行执行：

```bash
.venv/Scripts/python.exe android/tests/check_s11_container_rules.py
```

预期输出：`PASS <n> S11ContainerRulesChecks` 后接 `PASS S11 offline media container rules checks`。若主对话发现断言失败或编译问题，请将报错行号反馈，由后续单文件修复任务处理，不弱化测试断言。
