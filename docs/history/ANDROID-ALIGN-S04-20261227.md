# ANDROID-ALIGN-S04-20261227 · S04-2 公开未加密 HLS 清单变化对比与有效分片复用 / S04-3 双轨长视频尾标与截断

- 计划：[S04](../plans/android-alignment/S04.md)，[对齐计划总表](../plans/android-alignment/README.md)
- 源码基线：当前工作树（2026-12-27）。S04-2 轮新建纯 Java 模型、离线 JVM 断言与检查脚本；S04-3 轮最小放宽 `JoinTracks` 纯解析/对齐方法可见性并补强离线断言与合成样片生成脚本。未修改其他现有源码或数据文件。
- 实际包摘要：本轮未构建、未安装、未更新 `dist`；无新增 APK。
- 结论边界：受任务约束未执行 `java`/`javac`/`ffmpeg`/`ffprobe`，下表“开发中”均指代码、断言或生成脚本已写、尚未实际复跑，不代表离线通过；合成样片尚未生成，真机行未开始。

## 主对话定稿与 M1 汇总（本节为最新状态，覆盖下方草稿中的「未运行/未生成」字样）

- 定稿时间：2026-12-27 03:05 · 所有 JVM/FFmpeg 均由主对话在 `run_serial.py` 串行锁内运行（带硬超时、`FreeVirtualMemory` 前置检查，无并发重型任务）。
- 实际包：`android/build/outputs/apk/debug/link-mobile-debug.apk` 串行 `assembleDebug` 编译通过并装机验证（含放宽为包级 `JoinTracks` 解析方法与新增纯 Java 模块）。

### 已串行复跑通过的离线验证

- `android/tests/check_s04_hls_resume.py`：`PASS 133 S04HlsResumeChecks`（相同清单复用、暂停/断网/取消不假完成、单段长度/SHA 损坏只重取失效段、尾部追加与窗口前移、中间插入/身份/EXT-X-MAP 变化重置不混拼、discontinuity 隔离）。
- `android/tests/check_join_tracks_tail.py`：`PASS 59 JoinTracksTailChecks`（`durationsMatch` 在 3600s 容差恰为 1.0s、±1s 边界通过/超 1s 拒绝、截断反例全 false、负起始 PTS `commonBase` 不溢出、MP4 box 越界/截断 moov 安全拒绝）。
- `android/tests/check_batch_and_mux.py`：原有与新增断言全部通过。
- `android/tests/check_publication.py`：`PASS resetPublicationForRetry scenarios` + `PASS 17 publication scenarios + invalid journal, card, receipt, stranded rename`（覆盖发布账本中断、改名冲突 stranded rename、权限/异常注入、发布核对与重试不重复插行）。
- `android/tests/check_hls_mini.py`：`PASS HlsMiniChecks 17 checks` + `WebStreams discovery, guards, ordered TS, rejection, cancellation` + **`PASS generated H.264/AAC TS, both tracks decoded`**（回环公开未加密 TS 双轨生成与解码通过，DRM/加密/BYTERANGE 拒绝保持）。

### S04-3 超 60 分钟（3602s）合成双轨样片实测结果（真实 61 分钟素材已生成并核验）

- 生成：`make_s04_long_fixture.py --seconds 3602 --negative-pts` 使用 `E:\link\.tools\bin\ffmpeg.exe`（libx264 + aac，320x180@10fps `testsrc2` + 880Hz 正弦），总耗时 **42.5 秒**，目录总占用 **168.80 MiB**（<200 MiB 预算）：
  - 主样片 `long_av_61min.mp4`：42.47 MiB，**实测时长 3602.000s**，`manifest.json` 记录参考视频 36020 帧与 `(duration-2s)=3600s` 处参考尾帧 `framemd5 = 68f82f51db34987a9d3e7ad5533e6cc8`。
  - 参考轨 `reference_video.mp4`（31.14 MiB）与 `reference_audio.m4a`（10.81 MiB），截断反例 `truncated_video_short.mp4` / `truncated_audio_short.mp4`（3598s，少 4s），以及音频 -80ms 偏移的 `long_av_61min_negpts.mp4`。
  - 20s 小冒烟实测：正常样片 `--verify-only` rc=0（errors 为空），两个截断反例 `--verify-only` 均 rc=1（尾帧哈希不一致拒绝）。
- 正式核验（脚本 `.tmp/android-alignment/S04/verify_long_s04.py`，结果 JSON `long-fixture/s04-long-verify-results.json`）全部 PASS：
  1. `fixture_self_verify: PASS`（原样片 `--verify-only` 双轨时长误差 ≤1s 且尾帧哈希一致）。
  2. **真实双轨合并**：用 `ffmpeg -c copy` 将参考视频轨与参考音频轨重新封装为 `merged_full_ok.mp4` → `--verify-only` **PASS**（时长 3602s、尾标帧一致）；另造**截去末尾 2 秒的合并反例** `merged_missing_tail.mp4`（实测 3600.0s/3600.02s）→ `--verify-only` **rc=1 拒绝通过**。
  3. **真实 `JoinTracks.durationsMatch` Java 方法跑实测微秒时长**（同包 JVM harness 编译 `JoinTracks.java` 调用）：`full=3602.0/3602.0` 返回通过，`short=3600.0/3600.021769`（缺尾约 2 秒）返回 **false 拒绝**。
  4. **全片逐帧解码哈希一致（`check_mux.py`）**：用项目 `android/tests/check_mux.py`（FFmpeg `-v error -xerror -f streamhash`）对 `reference_video.mp4`（视频流）+ `reference_audio.m4a`（音频流）与 `merged_full_ok.mp4`（双轨输出）做**全片逐帧解码 SHA-256 哈希比对**，耗时 20.7s 返回 **rc=0**（输出 JSON 视频哈希 `3112128000, 631fcf0a...`、音频哈希 `317696400, a1c07089...` 与参考逐项相等；脚本内部断言不等即非零退出）。视频与音频 61 分钟每一解码帧都一致，末尾内容自然一致。
  5. **全片解码零错误**：`ffmpeg -v error -xerror -i merged_full_ok.mp4 -f null -` **rc=0 且 stderr 为 0 字节**。

- **证据边界（严格诚实标注）**：以上 `merged_full_ok.mp4` 是用桌面 FFmpeg `stream-copy` 从参考轨封装出来用于离线核验合并产物一致性/解码完整性/`durationsMatch` 判定的测试夹具，**不是手机端 `JoinTracks`（MediaMuxer）现场合并 61 分钟素材的证据**。手机端 `JoinTracks` 的纯逻辑（时长容差、box、PTS）已通过上述 JVM 测试；前序历史文档记录过 181 段 HLS 真机 MediaMuxer 封装成片与 PC 解码（见 `docs/history/ANDROID-HLS-ENGINE-20261226.md`），但本轮未重新在手机上跑 61 分钟 `JoinTracks` 现场合并，也未在真机播放器拖动到末 10 秒实测。

### S04 定稿验收表（前置卡汇总）

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S04-1a 发布账本/同名/空间/权限/中断注入离线验证 | `check_publication.py` 17 场景 + `PublicationChecks` 覆盖改名冲突 stranded rename、stranded shell、外部异常、重试保护非 pending 记录 | 原件/非 pending 行不被误覆盖或误删；中断不留下假完成；`resetForRetry` 保留断点；重复发布被 index/URI 去重拒绝（`MediaPublication.index` 若 `.file` 已存在且 URI 不同直接 return false） | 离线通过 | `check_publication.py` 输出；`Publication.java`、`MediaPublication.java` | 对齐 Windows 成品保护 | 无 |
| S04-1b 清理只限本任务暂存、不误删原件（含越界拒绝） | 生产 `TransferService.deleteFolderAndForget` 只删 `files/transfers/<id>` 下非符号链接普通文件；卡片级撤销仅按单任务 ID | 真机 S01/S02/S03 三轮测试累计创建并清理了十余个测试任务，每次只删当次测试文件/任务，最终 `Download/Link` 19 个用户原文件集合与测试前完全一致、非目标任务记录变动数 0（真机实测） | 实机通过（撤销清理不误删）+ 离线通过（发布保护） | S01/S02/S03 报告中的还原核对数据 | 符合「只清理归属明确的本次暂存」 | 独立 `TrackMergeGuard` 纯模块（另一 worker 编写中）将进一步模型化合并准入 |
| S04-2a HLS 暂停/断网/取消/损坏一段/清单变化离线计划逻辑 | `HlsResumePlan` 133 项 JVM 断言 | 相同清单复用有效段、损坏段单独重取、清单身份/初始化映射变化不混拼全重置、暂停/部分失败不假完成 | 离线通过（模型层，未接 `WebStreams.download`） | `check_s04_hls_resume.py` | 对齐计划 S04-2 逻辑 | 尚未接入 `WebStreams.download`（现有 `recover` 仍按整份清单摘要前缀恢复，接线建议见下文） |
| S04-2b 公开未加密 HLS 离线引擎解析与双轨 TS 解码回环 | `check_hls_mini.py` | 17 项 HlsMini 解析断言（拒绝加密 key/DRM/BYTERANGE 等）+ WebStreams 公开地址防护/顺序 TS/取消回环 + H.264/AAC TS 双轨解码全部通过 | 离线通过（回环） | `check_hls_mini.py` | 复用前序 HLS 引擎 | 无 |
| S04-2c 真机 HLS 暂停/断网/取消/损坏/清单变化后手机播放器播到尾 | 历史 181 段 HLS 真机下载与暂停恢复证据在 `ANDROID-HLS-ENGINE-20261226.md`，本轮未重跑整套 5 场景真机 | 前序有 Apple 181 段真机完整下载 MP4、暂停保留 29 段从第 30 段接回完成证据；本轮未对后改清理逻辑重测真机 5 场景与手机播放器播尾 | 部分未验证（历史证据存在，本轮未重测后改版本） | `docs/history/ANDROID-HLS-ENGINE-20261226.md`（历史证据，不冒充本轮新包验收） | 未取证 | 候选冻结包上对最新包重测 Apple 181 段 5 场景 + 手机播放器播尾 |
| S04-3a 超 60 分钟带尾标合并样片时长容差/尾帧/全片解码与截断反例（PC 离线合成与重封装核验） | 3602s 合成双轨样片 + 参考轨 FFmpeg 合并产物与缺 2 秒尾反例 + `JoinTracks.durationsMatch` | 逐轨时长误差 0s（≤1s）；尾帧哈希与参考一致；`check_mux` 全片逐帧解码 streamhash 双轨完全一致 rc=0；`ffmpeg -xerror` 全片解码 rc=0 stderr 0B；缺尾反例被脚本与 `JoinTracks.durationsMatch` 双重拒绝 | 离线通过（合成夹具 + PC FFmpeg 封装，非手机 MediaMuxer 现场合并） | `.tmp/android-alignment/S04/long-fixture/s04-long-verify-results.json`、`check_mux.py` 输出 JSON、`verify_long_s04.py` 日志 | 与计划「离线夹具与实网分列」一致 | 见 S04-3b |
| S04-3b 手机端 `JoinTracks` 现场合并 >60 分钟样片与真机播放器拖至末 10 秒 | 需将 42 MB 长样片分轨推到手机并经 Android MediaMuxer 现场合并 | 本轮未执行（手机 MediaMuxer 现场 61 分钟合并与播放器末 10 秒拖动需预留专门真机窗口与人工/播放器自动化配合） | 未开始（待专门真机合并窗口） | 待复测 | 未取证竞品 | 候选包窗口把参考音视频轨放入测试环境跑 `JoinTracks.join` 并系统播放器拖尾、ffprobe 回验 |
| M1 前置汇总（S01～S03 未满足项如实列出） | S01、S02、S03 各卡定稿报告 | 未满足/受阻项汇总：**S01-3d** 真机第 3 项重试后凑满第 10 份落盘（真机无受信本地 TLS 源，离线已 10/10 通过）；**S02-2c** 两类任务各锁屏持续 ≥30 分钟时长（锁屏完成与释放已实机通过，30 分钟时长未测）与 **S02-3a** 切蜂窝实网四分支（手机无 SIM，策略离线矩阵通过）；**S03-2c** `MediaFailover` 新解释接口展示接线与真机过期签名注入未单独做；**S03-3d** 通用文件队列真机 Keystore 冷启解密未单独做 | 部分满足（S01–S03 离线核心稳定性通过，上述指定真机/长时/无 SIM 子项未满足，不标 M1 整里程碑全过） | `ANDROID-ALIGN-S01/S02/S03-20261227.md` | 未取证竞品 | 按上述各行「复测」条件在具备测试 CA/SIM/人工窗口时补证 |


---

## 验收表

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S04-2 相同清单与暂停恢复 | 3 段公开未加密 HLS 虚拟清单；本地 3 段有效、仅首段有效、部分 FETCH 成功/失败 | 预期相同身份且分片 key 顺序一致时走 `SAME_PLAYLIST`：有效段全部 `REUSE`、零重复下载；暂停后只把缺失段按新清单顺序列为 `FETCH`；无 FETCH 成功、部分成功或任一失败时 `allFinishedAfterApplying=false`，全部 FETCH 成功且复用有效才 true。实际：代码与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `android/src/app/link/mobile/HlsResumePlan.java`；`android/tests/S04HlsResumeChecks.java` 第 1～3 节；`android/tests/check_s04_hls_resume.py` | 对齐 S04-2“相同清单复用有效段”；未做 Windows/竞品同条件对测 | 主对话串行运行 `check_s04_hls_resume.py` |
| S04-2 单段损坏重取 | 本地记录齐全，单段磁盘长度不符；另一场景长度一致但 SHA-256 不符；另测无 SHA 仅长度弱核验、身份不符、非正字节数 | 预期损坏只使该段 `FETCH`，前后健康段保持 `REUSE`；SHA/长度不符、身份不符、非正字节数均 fail closed；缺 SHA 或未重算实际 SHA 时注明“仅长度核验/弱核验”。实际：断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S04HlsResumeChecks` 第 2～4 节；`HlsResumePlan.verifyLocal` | 对齐“失效段重取”，不信任未校验字节 | 主对话串行复跑 |
| S04-2 清单尾部追加与窗口前移 | 同一 `playlistIdentity`、同 `initMapUri`：尾部追加 2 段；窗口首序号前进并淘汰首 2 段，另放无关本地文件 | 预期均走 `EXTEND_SAME_STREAM`：重叠且核验通过的段 `REUSE`，新增段按新清单顺序 `FETCH`；窗口淘汰旧段仅列入 `expiredLocalKeys`，不碰重叠段与无关 key。实际：代码与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S04HlsResumeChecks` 第 5～6 节；`HlsResumePlan.decideReuse` | 对齐同流直播推进/追加；未接真实直播流 | 主对话串行复跑；真实直播流待接线后验证 |
| S04-2 中间插入与同序号换 URI | 中间插入新分片使后续内容出现在不同序号；另一场景首部/中部同序号 URI 被替换；均放无关本地文件 | 预期中间插入/不兼容平移走 `RESET_NEW_PLAYLIST`，全部新段 `FETCH`、旧段绝不进入复用、`discardedLocalKeys` 仅列本任务旧清单暂存段；同序号换 URI 走同流但该段强制 `FETCH` 且 `discardStale=true`，旧暂存段列入清理，前后一致段才可复用。实际：代码与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S04HlsResumeChecks` 第 7～8 节 | 对齐“变化清单不混拼”；禁止错序/旧 key 顶替 | 主对话串行复跑 |
| S04-2 身份/EXT-X-MAP 变化与 discontinuity | `playlistIdentity` 改变；仅 `initMapUri` 改变；同序号段加 `discontinuity=true` | 预期身份或初始化映射变化走 `RESET_NEW_PLAYLIST`，即使分片 key 相同也全部重取并列旧暂存段；`discontinuity` 改变身份键，普通段字节不得静默复用；`RESET` 中文原因明确说明不混用旧清单片段。实际：代码与断言已写，待复跑 | 开发中（代码已写，待主对话串行 JVM 复跑） | `S04HlsResumeChecks` 第 1、9～11 节；`computeSegmentKey` | 对齐清单初始化上下文/不连续点变化的安全边界 | 主对话串行复跑 |
| S04-2 真机公开 HLS 播放与双轨可解码 | 公开未加密 HLS 暂停、断网、取消、损坏一段、清单变化后成品由手机播放器播到尾并双轨解码 | 预期播放器可播到尾且双轨解码通过、无错拼或假完成。实际：未开始（本轮只有纯 Java 离线模型） | 未开始（待主对话真机验证） | 待主对话接线并构建后记录真机证据；历史 181 段证据见 `docs/history/ANDROID-HLS-ENGINE-20261226.md` | 未取证竞品 | 主对话接线、串行构建并在授权真机复测 |

## S04-3 双轨长视频合并、尾标与截断反例（本轮补充）

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S04-3 `durationsMatch` 超 60 分钟容差与截断反例 | 3600s 与 61 分钟基准测试输出视频/音频 ±0.9s、±1.0s 边界、超 1s、±1.5s、±5s；输出音频少 2s、视频少 2s、双轨都少 2s | 现有实现 `tolerance=min(1_000_000, max(250_000, srcVideoUs/1000))`，在 3600s/61 分钟下恰为 `1_000_000us`（含等于），即 ±1.0s 通过、1_000_001us 起拒绝；±1.5s/±5s 与单轨/双轨少 2s 全部返回 false。实际：测试已补，待复跑 | 开发中（测试已补，待主对话串行 JVM 复跑） | `android/tests/JoinTracksTailChecks.java` 第 1 节；`android/tests/BatchAndMuxChecks.java` 第 5 节新增断言；`android/tests/check_join_tracks_tail.py` | 对齐 S04-3“逐轨时长误差 ≤1 秒、截断反例不得报成功”；未做 Windows/竞品对测 | 主对话串行运行 `check_join_tracks_tail.py` 与 `check_batch_and_mux.py` |
| S04-3 负起始 PTS 与 `commonBase` | 负 `videoFirstUs`（-80ms、-213ms）与正/负 `audioFirstUs` 组合；含 `Long.MIN_VALUE` 极端值 | 预期公共基准始终非负，正负混合取最早非负起点，全负回退 0，不产生负 duration 或 long 溢出，负 AAC priming 相对偏移保留。实际：断言已补，待复跑 | 开发中（测试已补，待主对话串行 JVM 复跑） | `JoinTracksTailChecks` 第 2 节；`JoinTracks.commonBase` | 对齐 S07-3 负起始 PTS 回归；未做真机 | 主对话串行复跑 |
| S04-3 MP4 box 安全解析、编辑列表对齐与损坏 moov 拒绝 | 合成 ftyp+moov/trak/mdia/mvhd/hdlr/mdhd/edts/elst/minf/stbl/ctts；size<8、size>剩余长度、extended size=Long.MAX_VALUE、截断 moov | 预期合法合成 moov 中 `alignVideoEdit` 只把 elst media_time 对齐到首帧 ctts，长度不变；越界 box 统一返回 -1、不死循环/不 OOM；缺失或截断 moov 抛 `IOException` 且不改写损坏文件。实际：最小放宽 `JoinTracks.child/value/box/alignVideoEdit` 为包级 static，并让 `alignVideoEdit` 在缺失/截断 moov 时抛 IO；断言已补，待复跑 | 开发中（测试已补，待主对话串行 JVM 复跑） | `JoinTracks.java` 第 10～62 行；`JoinTracksTailChecks` 第 3 节 | 纯离线 box 边界；未做真机 MediaMuxer/Extractor 回归 | 主对话串行复跑并跑既有 `check_batch_and_mux.py` 防回归 |
| S04-3 超 60 分钟带尾标合成双轨样片与截断反例 | `make_s04_long_fixture.py` 用本机 ffmpeg lavfi `testsrc2` 320x180@10 + `sine=880` 生成默认 3602s 双轨、纯视频/纯音频参考、少 4s 的截断视频/音频反例；可选 `--negative-pts` 生成 -80ms 音频偏移变体 | 预期脚本解析 ffmpeg 路径与 libx264/mpeg4、aac 可用性，检查目标盘剩余 >2GB 与总输出 <200MB；`manifest.json` 记录参考视频帧数、format/流时长及参考视频 `(duration-2s)` 尾帧 framemd5 哈希；`--verify-only` 校验双轨、逐轨时长误差 ≤1.0s、尾帧哈希一致并输出 JSON/退出码。实际：脚本已写，未运行 | 开发中（生成脚本已写，待主对话用本机 ffmpeg 生成并做合并验证） | `android/tests/make_s04_long_fixture.py`；S04-3 执行顺序见下文 | 合成样片仅离线/自建夹具证据，不冒充真实公网或真机 | 主对话先 `--seconds 20` 冒烟再 `--seconds 3602` 正式生成并合并 |
| S04-3 真机播放器拖至尾标/首中尾音画/全片解码 | 生成样片经 Android 端合并后，真机播放器拖至最后 10 秒、PC 全片解码零错误、首中尾预期音画与尾标一致 | 预期尾帧哈希与参考一致、逐轨时长相对各自参考误差 ≤1 秒、无截断假成功。实际：未开始 | 未开始（待主对话真机验证） | 待主对话生成样片、合并并记录真机/PC 证据 | 未取证竞品 | 主对话完成串行生成、合并与真机复测 |

**尾标调研结论（只读核对）**：`JoinTracks` 与 `TransferService`/`MediaPublication` 没有写入业务字符串尾标或专用结束标记。`JoinTracks` 通过 `MediaMuxer` 写 MP4、仅在完整 edit 覆盖整轨且裁剪末样本时对齐 `elst` 的 media_time，合并后靠 `MediaExtractor` 存活检查与 `durationsMatch` 防缺尾假成功；`TransferService` 在 HLS 分支另用 `MediaMetadataRetriever` 校验封装时长，DASH 分支再走发布流程。计划 README 中的“尾标”指重封装后的末尾媒体内容标记（本卡/历史 `run_emulator_closeout.py` 用桌面 FFmpeg 的尾帧/解码 `streamhash` 验证），不是生产代码人为写入的字符串。合成样片采用 `testsrc2` 运动画面 + 880Hz 正弦音频，由 `manifest.json` 记录参考视频 `(duration-2s)` 的单帧 `framemd5` 哈希与帧数/流时长作为可机验尾标基准，未臆造业务标记。

## 变更文件清单（S04-2 轮为新建；S04-3 轮另有修改与新建）

S04-2 轮新建，保留记录：

- `android/src/app/link/mobile/HlsResumePlan.java`：纯 JDK HLS 清单身份、本地段核验、清单变化分类与按新清单顺序的复用/重取计划。
- `android/tests/S04HlsResumeChecks.java`：离线 JVM 断言，覆盖相同清单、暂停/断网/取消汇总、单段损坏、尾部追加、窗口前移、中间插入重置、同序号替换 `discardStale`、身份/EXT-X-MAP 重置、discontinuity 身份隔离及工厂参数校验。
- `android/tests/check_s04_hls_resume.py`：串行 `javac`/`java` 检查脚本（各 `timeout=90`，`-J-Xmx256m`/`-Xmx256m`，临时目录自动清理）。
- `docs/history/ANDROID-ALIGN-S04-20261227.md`：本报告（含 S04-2 与 S04-3 记录）。

S04-3 轮新增/修改：

- 修改 `android/src/app/link/mobile/JoinTracks.java`：仅将纯 box 解析/对齐方法 `child/value/box/alignVideoEdit` 放宽为包级 `static`，并在 `alignVideoEdit` 缺失或截断 `moov` 时抛 `IOException`；现有 `join(File,File,File)`、`join(File,File,File,StopCheck)`、`durationsMatch`、`commonBase` 签名与行为保持兼容。
- 修改 `android/tests/BatchAndMuxChecks.java`：仅在原第 5 节追加 60 分钟 1.0s 边界、超 1s、1.5s 缺尾、双轨少 2s 与负起始 PTS 组合断言，未删改原有断言。
- 新建 `android/tests/JoinTracksTailChecks.java`：独立纯 JVM 断言（超 60 分钟容差/截断反例、负起始 PTS、合成 MP4 box 安全解析与损坏 moov 拒绝）。
- 新建 `android/tests/check_join_tracks_tail.py`：独立编译/运行入口（`javac -J-Xmx256m -cp android.jar`、`java -Xmx256m -ea -cp work+android.jar`、各 `timeout=60`）。
- 新建 `android/tests/make_s04_long_fixture.py`：只写未运行的合成样片生成/校验脚本（ffmpeg/ffprobe 参数、超时、磁盘余量与输出体积预算、manifest 尾帧哈希、`--verify-only`）。

未触碰 `HlsMini.java`、`WebStreams.java`、`TransferService.java`、`LinkViewModel.kt`、`docs/NEXT.md`、`PublicMedia.java` 等现有文件；S04-3 仅修改上述 `JoinTracks.java`、`BatchAndMuxChecks.java` 与本报告。

## 公开 API 签名摘要

入口类 `app.link.mobile.HlsResumePlan`（只 import `java.*`，不引用 `HlsMini`/`android.*`/`org.json.*`，类内无文件/网络 IO）：

- 枚举：`Kind { SAME_PLAYLIST, EXTEND_SAME_STREAM, RESET_NEW_PLAYLIST }`，`ActionKind { REUSE, FETCH }`
- `SegmentSpec(long mediaSeq, String uri, long durationMs, long byteRangeStart, long byteRangeLength, boolean discontinuity)`（自动计算 key）与带 `String segmentKey` 的重载（校验与字段一致）；`hasByteRange()`
- `computeSegmentKey(long mediaSeq, String uri, long byteRangeStart, long byteRangeLength, boolean discontinuity)`：稳定身份包含序号、URI、字节区间（`-1/-1` 表示整段无 BYTERANGE）与不连续点标记
- `Playlist.of(String playlistIdentity, long mediaSequence, long targetDurationMs, boolean endList, List<SegmentSpec> segments, String initMapUri)`（另有省略 `initMapUri` 的重载）；`lastMediaSequence()`
- `LocalSegment(String segmentKey, long byteCount, String sha256Hex, String etag)`（另有省略 `etag` 的重载）
- `LocalDiskFacts(long byteCount, String sha256Hex)`
- `VerifyResult(boolean reusable, boolean strongVerified, String reason)`
- `verifyLocal(LocalSegment local, SegmentSpec target, long actualDiskByteCount, String actualDiskSha256OrNull)` → `VerifyResult`
- `decideReuse(Playlist oldPlaylist, Playlist newPlaylist, Map<String, LocalSegment> localByKey, Function<SegmentSpec, LocalDiskFacts> diskInspector)` → `Plan`
- `Action(SegmentSpec target, ActionKind action, String reason, boolean discardStale)`
- `Plan(Kind kind, List<Action> orderedActions, List<String> discardedLocalKeys, List<String> expiredLocalKeys, String reason)`；方法：`countReuse()`、`countFetch()`、`toDownload()`（仅 FETCH，严格按 `newPlaylist` 播放顺序）、`allFinishedAfterApplying(Map<String, Boolean> fetchResults)`（FETCH 必须全部为 true；REUSE 若被显式标 false 也视为失效；缺失 FETCH 结果或暂停/取消零成功时返回 false）

## 测试命令与结果

- 命令（仓库根目录，主对话串行执行，不与其他重型 JVM/Gradle 并发）：
  - `.venv/Scripts/python.exe android/tests/check_s04_hls_resume.py`（或 `python android/tests/check_s04_hls_resume.py`）
- 脚本行为：`JAVA_HOME/bin/javac(.exe)` 优先，其次 `shutil.which("javac")`，再回退 `D:/jdk21/bin`；`javac -J-Xmx256m -encoding UTF-8`；`java -Xmx256m -ea`；两个 subprocess 各 `timeout=90`；临时目录位于 `.tmp` 自动清理；成功打印 `PASS <n> S04HlsResumeChecks` 与 `PASS S04 offline HLS resume and playlist-change checks`。
- 实际结果：**未运行**（任务禁止执行 `java`/`javac` 及调用 Java 的脚本）。已静态自查：仅 `java.*` import，无 `HlsMini`/`android.*`/`org.json.*` 引用；括号/字符串定界平衡；检查脚本 Python AST 语法通过。断言数量以主对话复跑输出为准。

## S04-3 主对话执行顺序与脚本参数

1. `python -B android/tests/check_join_tracks_tail.py`：独立运行 `JoinTracksTailChecks`（打印 `PASS <n> JoinTracksTailChecks`），覆盖时长容差/截断、负起始 PTS、box 边界与损坏 moov 拒绝。
2. `python -B android/tests/check_batch_and_mux.py`：既有批次/合并守卫回归（含新增边界断言），确认 `JoinTracks` 最小增强无回归。
3. 小秒数冒烟：`python -B android/tests/make_s04_long_fixture.py --seconds 20`，先验证 ffmpeg 路径/编码器选择、参考轨、截断反例、`manifest.json` 与 `--verify-only` 流程。
4. 正式超 60 分钟样片：`python -B android/tests/make_s04_long_fixture.py --seconds 3602 --negative-pts`（如只需默认样片可省略 `--negative-pts`；脚本输出目录默认 `.tmp/android-alignment/S04/long-fixture`）。
5. 合并后校验：主对话用 `JoinTracks` 合并/搬运样片后执行 `python -B android/tests/make_s04_long_fixture.py --verify-only --verify-file <joined.mp4>`；默认不带 `--verify-file` 时校验输出目录下 `long_av_61min.mp4`。`--verify-only` 只读校验双轨、逐轨时长相对参考误差 ≤1.0s、参考 `(duration-2s)` 尾帧 `framemd5` 哈希一致，输出 JSON 并以 0/1 退出；截断反例应返回非 0。

`make_s04_long_fixture.py` 参数：`--ffmpeg`（优先于 `FFMPEG` 环境变量、`.tools`/`build` 下搜索排除 `ffplay`、`PATH`）、`--out`、`--seconds`（默认 3602）、`--negative-pts`（额外生成 `long_av_61min_negpts.mp4`，对音频加 -80ms 偏移并保留时间戳/编辑列表）、`--verify-only`、`--verify-file`（别名 `--input`）。生成前检查目标盘剩余空间 >2GB 且估算总输出 <200MB；生成后逐文件 `os.stat` 打印输出目录占用并再次校验 <200MB；生成命令 timeout 600s、单帧抽取 60s、ffprobe 30s，全部 `subprocess.run(..., shell=False)`。本轮未运行任何 Java/FFmpeg 命令，仅做脚本 AST 与 Java 括号/字符串定界静态自查。

## 已知风险与回退

- 风险：未实际过 `javac`，可能存在编译细节或断言差异，待主对话串行复跑确认。
- 风险：`HlsMini` 当前仍拒绝 `EXT-X-MAP`（fMP4）、`BYTERANGE` 与直播清单；本模型已按字段支持这些输入，但解析适配层后续需独立扩展并保持 fail closed，不能因模型支持而放宽现有解析拒绝规则。
- 风险：同序号换 URI 采用“仅该段强制重取并 `discardStale=true`、其余身份一致重叠段复用”的 `EXTEND_SAME_STREAM` 策略；若上层产品要求任何重叠段身份不一致都整单重置，可将 `hasStaleOverlap` 分支改走 `RESET_NEW_PLAYLIST`，但当前实现保证不混拼且复用前均逐段强/弱核验。
- 风险：`JoinTracks` 本轮仅放宽纯解析方法可见性并让 `alignVideoEdit` 对缺失/截断 moov 抛 `IOException`；若目标 MP4 不走常规完整 `moov` 输出将被 fail closed 拒绝（符合防误报成功目标），但需主对话跑 `check_batch_and_mux.py` 及真机/合并回归确认无兼容问题。
- 风险：`make_s04_long_fixture.py` 的 `--negative-pts` 变体通过 remux `-itsoffset -0.08` + `-copyts -avoid_negative_ts disabled` 生成，尚未在真实本机 ffmpeg 运行；若该构建对负时间戳 remux 有限制，主对话可按报错调整或仅用默认样片+既有负 PTS 回归先验收，并保留失败样例。
- 风险：合成样片脚本的帧哈希用 `framemd5`（MD5 帧哈希），不是逐帧 SHA-256；报告与 `manifest.json` 明确标注算法，用于同一解码画面的尾帧一致性比对，不冒充整文件 SHA-256。
- 回退：S04-2 轮只新增 4 个文件，删除对应新增文件即可；S04-3 轮可回退 `JoinTracks.java` 的 4 处可见性/缺失 moov 检查与 `BatchAndMuxChecks.java` 的新增断言，并删除 `JoinTracksTailChecks.java`、`check_join_tracks_tail.py`、`make_s04_long_fixture.py` 及本报告新增小节；不影响既有下载、发布数据或历史样片。

## 主对话接线建议（只读核对 Android 端入口后给出）

当前 HLS 下载入口（只读确认，未修改）：

- `android/src/app/link/mobile/WebStreams.java`：`WebStreams.download(WebStreams.Session s, String raw, File target)` 负责取 m3u8、调用 `HlsMini.parse`、写 `target + ".hls.part"` 与日志 `target + ".hls.log"`。现有 `recover(...)` 只按“整份清单摘要（32 字节）+ 每段（结束偏移 + 分片 SHA-256，40 字节）”恢复同一清单的前缀，无法表达滑动窗口/清单变化后的分段复用。
- `android/src/app/link/mobile/TransferService.java`：HLS 分支由 `request.getBooleanExtra("hls", false)` 进入（约 974 行），在 `WebStreams.Session` 回调中把进度/网络检查/磁盘预留接到 `WebStreams.download(...)`，并把返回的 `durationMs` 写入 `hlsDurationMs`；封装时校验输出时长。
- `android/compose/app/link/mobile/LinkViewModel.kt` 的 `enqueueWeb(choice, wifiOnly)` 把 `choice.hls`、`choice.url` 等放入 `TransferService` Intent；`GeminiWorkspace.kt` 目前也会用 `HlsMini` 做入口预览。

建议接线步骤：

1. 在 `WebStreams` 的任务专属暂存目录内为 `HlsResumePlan.Playlist` 建立适配：`playlistIdentity` 用规范化后的选定变体/流标识；`mediaSequence` 取 `#EXT-X-MEDIA-SEQUENCE`；`targetDurationMs` 取 `#EXT-X-TARGETDURATION` 换算；`endList` 取 `#EXT-X-ENDLIST`；`initMapUri` 取 `#EXT-X-MAP`（无则 null）；分片 URI 仅保留用于身份比较的稳定规范化标识，不把签名查询参数/完整签名链接写入日志。
2. 每段暂存文件与 `LocalSegment` 元数据按 `segmentKey` 定位（建议以 `segmentKey` 的 SHA-256 作安全文件名，避免把 URL 当路径）；`diskInspector` 读取该段实际字节数并在需要时重算 SHA-256（不重算时传 `sha256Hex=null`，结果会注明“仅长度核验”）。元数据与文件必须都属于当前任务目录；清理时只删除 `Plan.discardedLocalKeys` 与 `Plan.expiredLocalKeys` 中列出的 key，绝不按目录差集清理。
3. 每次刷新/重连清单得到新 `Playlist` 后调用 `HlsResumePlan.decideReuse(oldPlaylist, newPlaylist, localByKey, diskInspector)`：`SAME_PLAYLIST` 跳过所有 `REUSE` 段，仅按 `orderedActions`/`toDownload()` 顺序重取 `FETCH`；`EXTEND_SAME_STREAM` 复用重叠有效段、按 `discardStale` 清理被替换旧段并顺序下载新增段；`RESET_NEW_PLAYLIST` 先丢弃旧清单暂存段，再按新清单顺序全部重取，绝不把旧前缀剩余段直接拼到新清单尾部。
4. 下载/复制完成后把每段实际结果写入 `fetchResults`（`segmentKey -> 成功/失败`），只有 `plan.allFinishedAfterApplying(fetchResults)` 为 true 才允许把 `target + ".hls.part"` 重命名/进入 `TransferService` 的封装与时长校验；暂停、断网、取消或部分失败都必须保持未完成状态，恢复时重新读取清单并重新决策。若继续保留现有单文件 journal，可先只接 `SAME_PLAYLIST` 的分段校验，再迁移到按段暂存目录以支持窗口前移和 `discardedLocalKeys`/`expiredLocalKeys` 精确清理。
5. 真机验收仍按 S04-2 要求覆盖暂停、断网、取消、损坏一段和清单变化；离线模型通过不等于真机播放器与双轨解码通过。

## 下一卡

- 本卡 S04-2 离线复跑与真机补证完成前，不声称整卡通过；后续按计划继续 S04-3 / S05 衔接。
