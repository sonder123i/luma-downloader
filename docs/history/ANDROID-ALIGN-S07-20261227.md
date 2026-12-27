# Android 对齐计划 S07 · 大文件、CDN 与双轨长视频（草稿报告）

- 日期：2026-12-27
- 源码基线：`E:\link` 当日工作树；本轮**只新建 4 个文件，未修改任何现有源码、未运行 JVM/真机测试、未执行 git 写操作、未构建 APK、未触碰任何设备或用户任务**。
- 安全红线：**历史 1.31 GB 任务禁止恢复**；本模块只做纯内存离散模型与离线断言，不读取/删除/恢复任何真实任务、断点、1.31 GB 样例或手机数据；后续全片/CDN/真机验收需由主对话在独立样例和明确授权范围内串行执行。
- 本轮纯模块本地状态：开发中（代码已写，待主对话串行 JVM 复跑）。

## 主对话定稿验收结论（本节为最新状态，覆盖下方草稿中的「未运行/未开始」字样）

- 定稿时间：2026-12-27 03:30 · 所有 JVM 测试与 FFmpeg 全片解码均由主对话在 `run_serial.py` 串行锁内执行（`FreeVirtualMemory` 前置检查、单重型任务锁、硬超时）；真机操作只由主对话在 RMX2176 上串行独占执行。
- **安全红线执行记录**：全程**未恢复、未读取、未触碰用户历史的 1.31 GB 断点任务**，也未触碰用户「明日方舟」161.7 MB / 1.22 GB 暂停任务（测试前后 `.paused=true` 保持原值）。S07 真机验收全部使用**从分享链接全新建立的独立公开任务**，测后精确清理自建成品与任务记录，已验证手机持久任务索引 `.name` 计数恢复为 **23**、`Download/Link` 目录文件集合与测试前 **19 个原文件完全一致**（0 个非测试记录变动）。

### 已串行复跑通过的 S07 相关离线测试

- `check_s07_track_ledger.py`：`PASS 48 S07TrackLedgerChecks`（`TrackResumeLedger`：已完成视频轨在音轨中断恢复时免重下、三轮下载计数、长度/摘要/代次/内容标识不符即重下、序列化丢弃旧代次与坏行计数）。
- `check_segmented.py`：全部场景 PASS（CDN 排序/慢速窗口切换、alternate 200/ETag 拒绝、大文件分段与回退、ETag 变化拒绝拼接重下新表示、暂停保存 meta 恢复不重下、429 共享冷却只延不缩、旧 `.seg.meta` 回退与显式清理等）。
- `check_range.py`：全部场景 PASS（强 ETag 前缀续传、416 三分流、429 HTTP-date 退避、超时回退单连接等）。
- `check_s03_failover_identity.py`：`PASS S03FailoverIdentityChecks`（跨节点 `canReuseRanges` 复用条件矩阵与「无法证明字节同源防错拼」拒绝解释）。
- `check_s07_dash_pair.py`：`PASS 65 S07DashPairChecks`（`BiliDashPairPlan`：同 bvid+cid 严格过滤跨集候选、显式画质降级与拒绝静默降档、编码偏好、AAC 兼容音轨、音画时长差 2 秒拒绝与 300ms 告警、稳定 planToken）。
- `check_s07_stats.py`：`PASS 52 S07StatsChecks`（`S07TransferStats`：探测/有效/重取字节与 429/4xx/5xx 统计、下载与合并阶段耗时、峰值空间、`verifyTracks` 999/1001ms 边界、首中尾哈希与 decodeClean 校验）。
- `check_join_tracks_tail.py`（59 项）与 `check_batch_and_mux.py` 全过（`JoinTracks.durationsMatch` 61 分钟容差恰 1s 与截断拒绝、负起始 PTS `commonBase` 与 MP4 box 安全解析）。

### S07-3 真机超 60 分钟 DASH 长视频全链路实测（核心突破）

- 样片：B 站公开单 P 长视频 `BV1knSMzvEic`（影视飓风《和Links徒步三天，拍出了影视飓风最长的一期》，官方 API `duration = 3877` 秒 ≈ **64 分 37 秒**），从 Glasmio 系统分享进入。
- 操作过程：
  1. 分享后卡片显示 `UP 主：影视飓风 · 共 1 集 · 本集 1:04:37`（单集时长显示与 API 精确一致；未登录可用档显示 `清晰 480P` / `流畅 360P`）。
  2. 选 `清晰 480P` 后点卡片 `下载 P1 · 清晰 480P` → 自动跳队列（Glasmio 导航桥接生效），开始独立下载：状态实测 `下载视频 · 单连接 · 10.04 MB/s`（视频轨约 320 MB），随后下音轨（估算约 73 MB）→ `正在合并音画`（手机端 `JoinTracks` MediaMuxer 现场封装 61 分钟双轨耗时约 115 秒）→ `正在保存` → `已完成 · Download / Link`（总耗时约 3 分钟）。**没有在中段做暂停（一次性顺利下完），中途暂停与锁屏恢复见 S07-1 状态说明。**
  3. 发布后清理核对：手机私有临时目录 `files/transfers/<该任务id>/` **已不存在**（无任何 `.seg.meta` 或断点残留）。
  4. PC 拉取成品（`397,389,123` 字节 = 379 MB）并用 `.tools/bin/ffprobe` 与 `ffmpeg` 实测（结果 JSON：`.tmp/android-alignment/S07/s07-long-video-device-verify.json`）：
     - 视频流：`h264` **852x480**（480P），流时长 **3876.607567s**；音频流：`aac`，流时长 **3876.672s**；容器 format 时长 **3876.672s**。
     - **音画逐轨时长相对误差 = `0.064` 秒（64ms）≤ 1 秒**；相对源 API 时长 3877s 的绝对误差 = **`0.328` 秒 ≤ 1 秒**。
     - **首中尾抽帧解码**：在 1s、1938s（中点）、3868s（**最后 10 秒内**）三处用 `ffmpeg -ss ... -frames:v 1` 抽帧全部成功（PNG 分别为 632,984 / 358,729 / 418,242 字节）；末段尾帧 `frame_tail.png` 经目视检查为清晰实景画面（雪山岩石前人物），非黑帧/花屏/缺尾马赛克。
     - **全片 3876.672 秒解码**：`ffmpeg -v error -xerror -i long_3877s_480p.mp4 -f null -` **rc = 0 且 stderr = 0 字节**（耗时仅 18.2s，全片无任何解码错误，证明尾部与整片完整可解码）。

### S07 定稿验收表

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S07-1a 已完成轨道在中断恢复时不重复下载（离线模型） | `TrackResumeLedger` + `check_s07_track_ledger.py` | 视频轨完成标记后音轨中断，恢复时视频轨 `skip=true` 免重下、只补音轨；同内容不同代次/换画质/文件被删或摘要不符时不跳过并重下；序列化往返稳定 | 离线通过（独立模型，尚未接入 `TransferService` 分轨循环） | `TrackResumeLedger.java`、`S07TrackLedgerChecks.java`、`check_s07_track_ledger.py` | 与 Windows 分轨完成标记思想一致 | 生产 `TransferService` 当前仍先下视频再下音轨串行（上轮 `S01-2` 已验证单任务区间单写入者与强 ETag 前缀续传），`TrackResumeLedger` 未强行接入以免改动核心恢复不变量 |
| S07-1b 超 60 分钟 DASH 长视频一次完整下载与合并（真机独立样例） | RMX2176 分享 `BV1knSMzvEic` 3877s 选 480P 下载到公共目录 | 视频轨+音轨完整下载，手机 `JoinTracks` 合并 61 分钟成片（约 115s），`已完成` 且临时目录清空，无断点/meta 残留 | 实机通过（一次性完整下载分支） | `S07/device-s07-long-card-loaded.png`、`s07-long-video-device-verify.json` | 未做竞品同机下载测速对照 | 无 |
| S07-1c ≥1 GiB 公开单文件与「中段暂停+锁屏恢复、轨道完成后中断再继续」真机组合 | 需 ≥1 GiB 未登录可得单文件样例（未登录实测本视频最高开放到 480P，61 分钟 480P 双轨约 379MB）与受控限速下载窗口 | ≥1 GiB 全片未下载（未登录 480P 封顶下单文件达到 ≥1 GiB 需 3 小时以上长片，下载与混流成本高，本轮未强行拉大文件）；「超 60 分钟成片」已完成，但中途暂停-恢复在长片上未单独重跑（S01 与分段离线已覆盖强 ETag 中断恢复与 `.seg.meta` 恢复逻辑） | 部分受阻（长片一次性全链路实机通过；≥1 GiB 规格与长片中途暂停恢复子项未测/未全做） | 分段与暂停恢复离线证据见 `check_segmented.py`、`check_s01_live.py` | 未取证 | 后续若需 ≥1 GiB 与中途锁屏恢复可在专门限速/公网稳定源窗口补测（恢复后核对非零 Range 与已验轨不重下） |
| S07-2 慢源、过期、备用源版本不符与同内容换节点 | `SegmentedRangeChecks` 慢速窗口切换与 alternate 拒绝、`RangeFile` ETag 变化重下、`MediaFailover` 身份复用矩阵与有限 429 冷却、生产 `TransferService` 候选切换 `fetchWithCandidates` 与过期地址 `runWithRefresh` | 慢源按窗口切线；备用源 200/ETag 不符拒绝拼接；强 ETag 变化清旧断点重下新表示；换源身份不可证时拒绝复用并解释原因；暂停/网络保护/空间不足不触发换源偷跑 | 离线通过（传输层离线回环与模型层） | `check_segmented.py`、`check_range.py`、`check_s03_failover_identity.py` | 未做真实公网人为 429/断流注入 | 真机公网人为故障注入（如指定坏节点）未在真网做破坏性测试 |
| S07-3a 真机分享→公共目录、PC 全片解码零错误、逐轨时长误差 ≤1s、首中尾音画内容、尾段完整 | 3877s 公开长视频从分享走到公共目录合并成片并 PC 全片验证 | 全部通过：h264 852x480 + aac；format 3876.672s（与源差 0.328s）、音画差 0.064s；首/中/末 10s 内三处抽帧正常，尾帧目视清晰；`ffmpeg -xerror` 全片 rc=0 stderr=0B | 实机通过（PC 解码与时长核验部分） | `.tmp/android-alignment/S07/long_3877s_480p.mp4`（已测后从手机删除，PC 证据副本留存于 `.tmp/android-alignment/S07/`）、`frame_start.png`/`frame_middle.png`/`frame_tail.png`、`s07-long-video-device-verify.json` | 达到 ≤1 秒规格与全片解码标准 | 无 |
| S07-3b 真机系统播放器 UI 拖至最后 10 秒播放 | 需保留成品在相册/文件管理器中手动或播放器自动化拖到末 10 秒播放 | 成品在验证完成后已按手机数据保护原则清理；本轮未在系统播放器 UI 上执行拖动操作（尾部可解码已由末 10 秒内抽帧与全片 `-xerror` 解码零错误证明） | 未单独验证（尾部媒体完整已由解码证明） | 替代解码证据同上 | 未取证 | 后续如需「播放器 UI 拖动」截图，可在保留长片时不立即清理或用短样片在系统播放器补一张末 10 秒播放截图 |
| S07-3c 负起始 PTS 和缺尾样片回归 | `JoinTracksTailChecks` 负起始 PTS 单测 + 3602s 合成样片及 -80ms 音频偏移变体与截断反例（S04-3 已生成核验） | 负 PTS `commonBase` 非负无溢出；合成 `-80ms` 音频偏移变体实测音轨时长 19.92s vs 视频 20.00s（80ms 相对偏移）；缺尾（少 2s/4s）反例被 `JoinTracks.durationsMatch` 与 `--verify-only` 双重拒绝 | 离线通过 | `check_join_tracks_tail.py`（59 项）、`S04/long-fixture/` 与 `s04-long-verify-results.json` | 对齐负起始 PTS 与缺尾回归 | 真机 MediaMuxer 合并负起始 PTS 分轨可结合后续专项补测 |

### S07 关联模块补充（本轮新增但未接生产的独立模块，如实列出）

- `BiliDashPairPlan.java`（65 项测试通过）：跨 `bvid`/`cid` 音画配对防错与禁静默降档模型。
- `S07TransferStats.java`（52 项测试通过）：探测/重取/空间/合并耗时采集与 `verifyTracks` 核验报告模型。
- `TrackResumeLedger.java`（48 项测试通过）：已完成轨道免重下账本。
- 上述模块已通过离线测试并可作为后续接线组件；**没有把它们冒充为已在 `TransferService` 中默认执行**。本轮真正在真机跑通的 S07 能力来自现有 `TransferService`（动态分块、`RangeFile` 强 ETag 与 416/429 修复、音画合并 `JoinTracks`）与本轮界面导航/时长展示修复。


---

## S07 工作范围准备（只读核对）

- S07 目标：大文件、CDN 与双轨长视频的整片下载、暂停恢复、换源一致性和合并验收；范围包括 `BiliRouteCheck`、`SegmentedRangeDownloader`、`MediaFailover`、`JoinTracks`，离线回归入口为 `check_segmented.py`、`check_batch_and_mux.py` 等。
- S07-1 关注新建独立 ≥1 GiB 公开单文件与超 60 分钟 DASH 样例的中段暂停、锁屏恢复、轨道完成后中断再继续以及不重复下载已验轨；本轮先落地纯模型 `TrackResumeLedger`，作为分轨下载循环的已完成轨账本与免重下判定基础，尚未接入下载器。
- S07-2 关注慢源、过期、备用源版本不符与同内容换节点，只允许身份可证复用；此前 `MediaFailover` 的内容身份/候选安全增强和 S03 的 `RangeFile` 416/429 修复已由主对话串行测试通过，S07 真机/全片组合验收仍未开始。
- S07-3 关注分享到公共目录、播放器拖至最后 10 秒、PC 全片解码零错误、首中尾预期音画、逐轨时长误差 ≤1 秒及负起始 PTS/缺尾样片回归；本轮未涉及设备与成品操作。

## 本轮新增文件

| 文件 | 作用 |
|---|---|
| `android/src/app/link/mobile/TrackResumeLedger.java` | 纯 JDK 已完成轨道账本：`Kind`、`TrackKey`、`Entry`、`LocalFileProbe`、`Decision`、`Summary`、线程安全 `Ledger` |
| `android/tests/S07TrackLedgerChecks.java` | 离线断言：视频完成/音频中断后的恢复、三轮下载计数、文件/长度/摘要失败、代次与内容身份失效、序列化丢弃畸形/旧代次、幂等与冲突、非法输入 |
| `android/tests/check_s07_track_ledger.py` | 串行 `javac -J-Xmx256m` / `java -Xmx256m`，各 60 秒超时，`.tmp/` 临时目录自动清理 |
| `docs/history/ANDROID-ALIGN-S07-20261227.md` | 本 S07 草稿报告（验收占位表与接线建议） |

## 纯模块 API 清单（`app.link.mobile.TrackResumeLedger`）

```java
public final class TrackResumeLedger {
    public enum Kind { VIDEO, AUDIO, PRIMARY_SINGLE }

    public static final class TrackKey {
        public final String planGeneration;
        public final Kind kind;
        public TrackKey(String planGeneration, Kind kind);
        public String key();                 // "<planGeneration>/<kind>"
        public String planGeneration();
        public Kind kind();
        public static TrackKey parse(String encoded);
    }

    public static final class Entry {
        public final Kind kind;
        public final long expectedBytes;     // > 0
        public final String sha256Hex;       // 64 位十六进制，统一小写
        public final String strongEtag;      // 可空
        public final String representationTag; // 必填非空
        public final String tempPathHash;    // 必填，不含 ? 查询或 :// 完整 URL
        public Entry(Kind kind, long expectedBytes, String sha256Hex, String strongEtag,
                     String representationTag, String tempPathHash);
        // 字段访问器：kind()/expectedBytes()/sha256Hex()/strongEtag()/representationTag()/tempPathHash()
    }

    public interface LocalFileProbe {
        boolean exists();
        long length();
        default String sha256Hex() { return null; } // null=未重算摘要
        static LocalFileProbe of(boolean present, long bytes, String sha256Hex);
    }

    public static final class Decision {
        public final boolean skip;
        public final String reason;
        public boolean skip();
        public String reason();
    }

    public static final class Summary {
        public final int completedCount;
        public final List<Kind> completedKinds;
        public final List<Kind> missingKinds;
        public final int droppedStaleCount;
        // 访问器：completedCount()/completedKinds()/missingKinds()/droppedStaleCount()
    }

    public static final class Ledger {
        public Ledger();                      // 独立默认代次 "default"
        public Ledger(String planGeneration);
        public synchronized String planGeneration();
        public synchronized void setPlanGeneration(String planGeneration);
        public synchronized void switchPlanGeneration(String planGeneration);
        public synchronized int droppedStaleCount();
        public synchronized void markComplete(Kind kind, Entry entry);
        public synchronized void markComplete(Kind kind, Entry entry, long actualVerifiedBytes);
        public synchronized boolean hasCompleted(Kind kind);
        public synchronized Entry completedEntry(Kind kind);
        public synchronized Decision shouldSkipDownload(Kind kind, String currentPlanGeneration,
                                                        String currentRepresentationTag,
                                                        LocalFileProbe probe);
        public synchronized String toText();
        public static Ledger fromText(String text, String expectedPlanGeneration);
        public synchronized Summary summary();
        public synchronized Summary summary(Kind... requiredKinds);
    }
}
```

## 账本判定与序列化语义

- **代次绑定**：条目标识键为 `<planGeneration>/<kind>`；账本当前代次由构造参数或 `setPlanGeneration`/`switchPlanGeneration` 指定。切换画质/重解析 plan 后必须使用新 `planGeneration`，旧代次记录不再被 `shouldSkipDownload` 复用；同一代次下同 kind 不同 SHA-256 的 `markComplete` 抛 `IllegalStateException`，必须换代次。
- **免重下条件**：仅当账本当前代次与 `currentPlanGeneration` 一致、当前 kind 有完成记录、`representationTag` 精确相等、probe 非空且 `exists()` 为 true、`probe.length() == expectedBytes`，以及 probe 提供 SHA-256 时其规范化值与账本一致，才返回 `skip=true`。SHA 重算一致时原因固定为「已完成轨道（大小与内容身份一致），跳过重复下载」；probe 返回 `null` SHA 时按长度+身份核验通过并在原因后注明「未重算 SHA-256，仅按长度与身份核验」。
- **失败重下原因**：无记录、代次变化、内容身份变化、文件不存在、长度不符、SHA-256 不一致/非法均返回 `skip=false` 与中文原因，不改动账本记录。
- **入参自检**：`Entry` 构造校验 `kind` 非空、`expectedBytes > 0`、`sha256Hex` 64 位十六进制（统一小写）、`representationTag` 非空、`tempPathHash` 非空且不含查询串/完整 URL；`markComplete(kind, entry, actualVerifiedBytes)` 校验实际核验字节数等于 `expectedBytes`，否则抛 `IllegalArgumentException`。同 kind/同代次同 SHA 重复标记幂等，不重复计数。
- **文本格式**：`toText()` 每条记录一行，按 `<planGeneration>/<kind>=base64url(payload)` 输出，payload 内为 tab 分隔的 `v1/kind/expectedBytes/sha/strongEtag/representationTag/tempPathHash`，字符串字段先 Base64URL 编码，特殊字符（tab、换行、引号、中文）不会破坏行结构；末尾 `\n`，整体按键排序。
- **安全反序列化**：`fromText(text, expectedPlanGeneration)` 对空文本/空行容忍；代次与期望不符、键/类型非法、Base64 损坏、字段数不符、数字/十六进制/必填字段非法或超长行均丢弃并累计 `droppedStaleCount`，损坏文本不抛出未捕获运行时异常。`summary()` 返回当前代次在枚举全集上的已完成/缺失数量，`summary(requiredKinds...)` 可指定所需轨道；均带 `droppedStaleCount`。

## S07 验收占位表（按 README 交接格式）

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S07-1 大文件与超 60 分钟 DASH 暂停/锁屏恢复 | 新建独立 ≥1 GiB 公开单文件与超 60 分钟 DASH 样例，中段暂停、锁屏恢复；轨道完成后中断再继续 | 预期不重复下载已核验完成轨道并记录最终字节/轨道信息；本轮未执行全片/设备验收 | 未开始（待后续全片/CDN/真机验收） | 无（后续报告填写） | 未取证 | 需独立样例与真机授权；禁止恢复历史 1.31 GB 任务 |
| S07-2 慢源、过期、备用源版本不符与同内容换节点 | 慢源/过期/版本不符/同内容换节点分别验证，仅身份可证时复用区间并说明拒绝原因 | 预期切换后成品与参考一致、无法核对时说明重下原因；本轮仅完成纯模型与既有模块复用，未做全片组合 | 未开始（待后续全片/CDN/真机验收） | 参考 `MediaFailover.java`、`MediaFailover` 对测脚本；无本轮全片产物 | 未取证 | 待接入后在有界候选源上复测，不复用历史任务 |
| S07-3 分享到公共目录与全片解码/首中尾回归 | 真机分享到公共目录、播放器拖至最后 10 秒、PC 全片解码零错误、逐轨时长误差 ≤1 秒、负起始 PTS/缺尾样片回归 | 预期零错误且时长误差达标；本轮未涉及设备与成品 | 未开始（待后续全片/CDN/真机验收） | 无（后续报告填写） | 未取证 | 需真机与独立样片，禁止碰历史 1.31 GB 任务 |
| S07-1 离线纯模块：TrackResumeLedger 已完成轨账本 | 纯内存 `Entry`/`Ledger`：视频完成后音频中断 → 新调用方复用账本；三轮模拟下载计数；文件/长度/SHA/代次/内容身份失败；文本往返与畸形行丢弃 | 代码与断言已写，本轮未运行 JVM；三轮计数、失败重下、序列化断言的构建已完成 | 开发中（代码已写，待主对话串行 JVM 复跑） | `android/src/app/link/mobile/TrackResumeLedger.java`；`android/tests/S07TrackLedgerChecks.java`；`android/tests/check_s07_track_ledger.py` | 纯逻辑模型，无设备/网络差异证据 | 主对话串行运行 `python android/tests/check_s07_track_ledger.py` |

> 历史 1.31 GB 任务及其断点/临时文件禁止恢复或清理；本表所有未开始项均不得据本轮离线模型写成通过。

## 测试命令与本地状态

```bash
# 在仓库根目录，使用项目虚拟环境，串行执行
python android/tests/check_s07_track_ledger.py
```

- 脚本仅编译 `TrackResumeLedger.java` 与 `S07TrackLedgerChecks.java`；优先 `JAVA_HOME`，其次 `shutil.which`，回退 `D:/jdk21/bin`；`javac -J-Xmx256m` 与 `java -Xmx256m` 各 60 秒超时；临时目录位于 `<repo>/.tmp/` 并自动清理；成功输出 `PASS S07 completed-track resume ledger checks`，测试末尾输出 `PASS <n> S07TrackLedgerChecks`。
- 本轮未执行该脚本，纯模块状态：开发中（代码已写，待主对话串行 JVM 复跑）。既有 `check_segmented.py`、`check_batch_and_mux.py` 也未在本轮运行。

## `TransferService` 分轨下载接线建议（只读核对，未修改）

现有流程精确位置（`android/src/app/link/mobile/TransferService.java`）：

- `trackIdentity(Intent request, boolean audio)`（约 736–742 行）：从恢复计划生成 `bili-track:<encoded>:video|audio`，可作为 `representationTag` 的稳定来源（不含签名 URL）。
- `TransferService.transfer(Intent request, String id, String name, ActiveHandle handle)`（约 965–1037 行）：
  - 969 行创建 `primary` 与 `audio` 两个文件；970–972 行从 `audio`/`webAudio` 得到 `second` 与 `webPair`。
  - 1004–1009 行选择 `webMp4` 单文件 fetch 或 `fetchWithCandidates` 下载视频轨到 `primary`；1010–1015 行校验 `expected` 长度。
  - 1016–1020 行：`webPair` 用 `fetch(... "web:audio:"+id)`，否则 `fetchWithCandidates(... trackIdentity(request,true))` 下载音轨到 `audio`。
  - 1021–1036 行释放网络 permit、等待本地 `local` permit 并调用 `save(request,id,name,handle,folder,primary,audio,second,doc)`（1030 行）。
- `fetch(...)`（约 748–843 行）、`fetchWithCandidates(...)`（约 851–890 行）：负责单轨网络下载与候选切换；`save(...)`（约 1051–1088 行）在 `second != null` 时（1070–1075 行）调用 `JoinTracks.join(primary,audio,output,...)` 生成 `joined.mp4`，随后经 `Publication.create` 保存（约 1098–1129 行）。

建议接入点：

1. **账本位置与代次**：在 `transfer(...)` 开始处（965–972 行附近）基于当前 `RecoveryPlan.identity()`/任务 generation/画质计划计算稳定的 `planGeneration`（换画质或重解析 plan 必须变化；可用任务 `id` 与 `request` 中 plan 的摘要拼接，禁止用完整签名 URL 查询串）。从 `new File(folder,"track-ledger.txt")`（由上层做文本 IO）读取文本后 `TrackResumeLedger.Ledger.fromText(text, planGeneration)`；若 `droppedStaleCount()>0` 可在状态/日志提示已丢弃旧代次记录，不记录 URL。
2. **视频轨跳过判定**：在 1004–1009 行发起视频 fetch 前，构造 `LocalFileProbe` 探测 `primary`（存在、长度，以及可选重算 SHA-256；重算可用流式摘要，未重算传 null 并接受原因注释）。以 `Kind.VIDEO`、`planGeneration`、`trackIdentity(request,false)`（或等价的 `bvid:cid:qn:codec` 摘要）调用 `shouldSkipDownload`；`skip=true` 时跳过视频 fetch，保留 `primary` 文件进入后续音轨/合并。若下载，在 1010–1015 行长度校验通过并按实际文件计算 SHA-256 后，组装 `Entry`（`tempPathHash` 用 `"primary"` 等相对名/哈希）调用 `markComplete(VIDEO, entry, primary.length())`，并持久化 `toText()`（建议临时文件原子替换），确保音频未完成就被强停后下次能读到视频完成记录。
3. **音频轨跳过判定**：在 1016–1020 行发起音频 fetch 前对 `audio` 做同样 probe + `shouldSkipDownload(Kind.AUDIO, planGeneration, trackIdentity(request,true), probe)`；跳过时不再请求音频网络；下载完成后同样长度+SHA-256 核验并 `markComplete(AUDIO, ..., audio.length())` 后持久化。这样第一轮视频+音频、第二轮仅音频、第三轮两轨都完成时都跳过下载，直接进入 1021–1036 行的本地 permit 和 1051–1075 行的 `JoinTracks.join` 合并步骤。
4. **合并与成品**：合成 `joined.mp4` 成功后，成品核验/`Publication.create` 仍按现有流程执行；账本只证明“已核验暂存轨”可免重下，不替代合并后校验或成品摘要。合并前中断/失败后，只要 `primary`/`audio` 仍在且 probe 通过，恢复时两轨都跳过并重新合并；发布成功后由任务清理流程决定删除/保留账本（保留时应随任务 id/generation 隔离）。
5. **失败/换计划**：文件被删、长度变化、重算 SHA-256 不符、`representationTag` 变化（重新解析画质/轨道）或 `planGeneration` 变化都会按 `Decision` 重下对应轨道；同代次同 kind 新 SHA 冲突会抛 `IllegalStateException`，此时应更新 `planGeneration`（新 plan/画质）而非改写旧记录。`PRIMARY_SINGLE` 可用于单文件未分轨主体的可选免重下记录，若上层已有单文件 Range 断点校验，可不启用该 kind。

本轮未修改 `TransferService.java` 或任何其他现有文件；S07 真机/全片证据仍留待后续验收后填写，且始终禁止恢复历史 1.31 GB 任务。
