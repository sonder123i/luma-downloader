# Android 对齐计划 S07 · 双轨 DASH 音画配对与组合安全计划器

- 日期：2026-12-27
- 源码基线：`E:\link` 当日工作树；本轮**只新建 4 个文件，未修改任何现有文件，未运行 JVM/真机测试、未执行 git 写操作、未构建 APK、未触碰任何设备或任务**。
- 本地状态：开发中（代码已写，待主对话串行 JVM 复跑）。
- 说明：`BiliDashPairPlan` 是完全自包含的纯 JDK 值对象与纯函数，不引用 `PublicMedia` / `BiliTrackPlan`、`android.*` 或 `org.json.*`，不保存/打印签名 query。未知大小一律显示「待定」，绝不显示 `0 B`。

## 新增文件

| 文件 | 作用 |
|---|---|
| `android/src/app/link/mobile/BiliDashPairPlan.java` | `Kind`/`Candidate`/`Request`/`Pair`/`PairValidation`/`MatchResult`/`validatePair`/`matchVideoAudio`/`matchAudioOnly` 等纯模型与确定性配对 |
| `android/tests/S07DashPairChecks.java` | 离线断言：跨作品/跨分集拒绝、时长 5s 拒绝/1s warning、画质降级开关、编码偏好、音轨兼容性、纯视频模式、planToken 与输入校验 |
| `android/tests/check_s07_dash_pair.py` | 串行 `javac -J-Xmx256m`/`java -Xmx256m`，各 60 秒超时，`.tmp/` 临时目录自动清理 |
| `docs/history/ANDROID-ALIGN-S07-DASH-20261227.md` | 本独立报告（未修改既有 `ANDROID-ALIGN-S07-20261227.md`） |

## 公开 API 签名（`package app.link.mobile`）

```java
public final class BiliDashPairPlan {
    public enum Kind { VIDEO, AUDIO }

    public static final class Candidate {
        public final String bvid;
        public final long cid;                 // > 0
        public final Kind kind;
        public final String qualityId;
        public final String codec;             // 保留原始小写编码值，如 h264/avc1/mp4a/aac/flac
        public final long bandwidth;           // bps，未知 -1
        public final Long estimatedBytes;      // 可空；null/<=0 显示待定
        public final long durationMs;          // -1 未知
        public final String baseUrlFingerprint; // 去 query 的稳定指纹，不含 ? 或 ://

        public Candidate(String bvid, long cid, Kind kind, String qualityId, String codec,
                         long bandwidth, Long estimatedBytes, long durationMs,
                         String baseUrlFingerprint);
        public static Candidate of(String bvid, long cid, Kind kind, String qualityId, String codec,
                                   long bandwidth, Long estimatedBytes, long durationMs,
                                   String baseUrlFingerprint);
        public static Candidate video(String bvid, long cid, String qualityId, String codec,
                                      long bandwidth, Long estimatedBytes, long durationMs,
                                      String baseUrlFingerprint);
        public static Candidate audio(String bvid, long cid, String qualityId, String codec,
                                      long bandwidth, Long estimatedBytes, long durationMs,
                                      String baseUrlFingerprint);
        // 访问器：bvid()/cid()/kind()/qualityId()/codec()/bandwidth()/estimatedBytes()/durationMs()/baseUrlFingerprint()
        public String sizeLabel();             // null/<=0 -> "待定"
    }

    public static final class Request {
        public final String bvid;
        public final long cid;
        public final String targetQualityId;
        public final List<String> preferredCodecs;
        public final Set<String> deviceSupportedVideoCodecs; // 空集/空白抛 IllegalArgumentException
        public final boolean allowQualityFallback;           // 默认 false
        public final String audioCodecPreferred;             // 可空表示不限编码

        public Request(String bvid, long cid, String targetQualityId,
                       List<String> preferredCodecs, Set<String> deviceSupportedVideoCodecs,
                       String audioCodecPreferred);          // fallback=false
        public Request(String bvid, long cid, String targetQualityId,
                       List<String> preferredCodecs, Set<String> deviceSupportedVideoCodecs,
                       boolean allowQualityFallback, String audioCodecPreferred);
        // 访问器同名方法
    }

    public static final class PairValidation {
        public final boolean valid;
        public final String error;             // 合法时 null
        public final List<String> errors;
        public final List<String> warnings;
        // 访问器 valid()/error()/errors()/warnings()
    }

    public static final class Pair {
        public final Candidate video;          // 音频独选模式可为 null
        public final Candidate audio;          // 纯视频模式为 null
        public final String planToken;         // SHA-256 前 32 位十六进制
        public final boolean qualityFallbackUsed;
        public final List<String> messages;
        public Pair(Candidate video, Candidate audio, boolean qualityFallbackUsed,
                    List<String> messages);
        // 访问器 video()/audio()/planToken()/qualityFallbackUsed()/messages()
    }

    public static final class MatchResult {
        public final boolean success;
        public final Pair pairOrNull;
        public final List<String> errors;
        public final List<String> messages;
        public final List<String> availableVideoQualities; // 设备支持档位，按 qualityId 数值降序
        // 访问器同名方法
    }

    public static PairValidation validatePair(Candidate video, Candidate audio,
                                              String expectedBvid, long expectedCid);
    public static String qualityLabel(String qualityId); // 80->1080P,64->720P,32->480P 等
    public static String codecFamily(String codec);      // avc1->h264, mp4a/m4a->aac 等
    public static String computePlanToken(Candidate video, Candidate audio);

    public static MatchResult matchVideoAudio(List<Candidate> pool, Request req); // requireAudio=true
    public static MatchResult matchVideoAudio(List<Candidate> pool, Request req, boolean requireAudio);
    public static MatchResult matchAudioOnly(List<Candidate> pool, Request req);
}
```

## 配对规则矩阵

| 维度 | 规则 | 结果/提示 |
|---|---|---|
| 作品/分集边界 | 仅保留 `bvid.equals(req.bvid)` 且 `cid == req.cid` 的候选；其余全部忽略 | 不混入；`messages` 写「已忽略 N 个跨作品/跨分集候选」；`validatePair` 拒绝并写「跨作品/跨分集」原因 |
| 视频目标画质 | 只在设备支持编码的同集视频候选中找 `qualityId.equals(targetQualityId)` | 命中则 `qualityFallbackUsed=false` |
| 目标画质缺失/仅不支持编码 + 未开启降级 | `allowQualityFallback=false`（默认）绝不静默降档 | 失败：`errors` 含「指定画质不可用且未开启降级，拒绝静默降档」+ 原因区分/可用档位，`availableVideoQualities` 按数值降序 |
| 目标画质缺失/仅不支持编码 + 显式降级 | `allowQualityFallback=true`：选 `qualityId` 数值最接近且 ≤ 目标的最大档；若全部高于目标则选最近高档；`qualityFallbackUsed=true` | 提示「未找到指定画质/指定画质无设备支持编码，已按显式允许降级到 `<label>`（`<id>`）」 |
| 视频编码偏好 | `preferredCodecs` 规范化后按列表顺序优先；未命中列表则排在所有偏好之后按默认 `h264→hevc→av1→其他`；列表为空同样默认 `h264→hevc→av1` | 命中提示「编码偏好匹配：`family`」，未命中提示回退编码 |
| 同编码多节点 | 同一画质/编码组按 `bandwidth` 高者优先；`bandwidth` 相同时（含未知 -1）`estimatedBytes` 已知且较小者优先；仍相同保持输入首次顺序 | 排序稳定可复现 |
| 音频编码偏好 | `audioCodecPreferred` 非空时先找精确匹配（忽略大小写）；无精确匹配时回退到 MP4 兼容的 `aac/mp4a/m4a` 族并写原因；若偏好为 `aac` 绝不选 `flac` 等不兼容编码。`audioCodecPreferred=null` 表示不限编码 | 精确匹配「音频编码偏好匹配」；回退「音频偏好 X 未命中，使用 MP4 兼容编码」；纯 flac 且偏好 aac 时失败并说明 MP4 兼容原因 |
| 音频带宽选择 | 同一有效编码组内 `bandwidth` 高者优先，tie-break 为较小已知 `estimatedBytes` 再保留首项 | 稳定选择 |
| 必需/可选音轨 | `requireAudio=true` 无兼容音轨 → 失败并写明确原因；`requireAudio=false` 允许无音轨视频轨 | 纯视频 `Pair.audio=null`，`messages` 含「仅视频轨无配对音轨」及未配对原因 |
| 音画时长 | 两轨 `durationMs` 均已知时：差值 `>2000ms` 拒绝并写「音画时长差 Xms（Xs）…拒绝配对（疑似错轨/错拼）」；`>300ms 且 ≤2000ms` 允许但写 warning；`≤300ms` 或任一方未知不告警 | `validatePair` 返回 `valid/error/warnings`；匹配器过滤时长差 >2s 的音频并优先尝试下一兼容音轨，全部不匹配时按必需/可选规则处理 |
| 纯音频 | `matchAudioOnly` 只从同 `bvid`/`cid` 音频候选按偏好与带宽选取，`Pair.video=null` | 无兼容音频时返回明确失败；`availableVideoQualities` 可作 UI 参考 |
| planToken | 对 `bvid|cid|video.qualityId|video.codec|video.baseUrlFingerprint||audio.qualityId|audio.codec|audio.baseUrlFingerprint` 做 SHA-256 并取前 32 位小写十六进制（缺轨用 `-`） | 同内容重复计算相同；任一轨 baseUrl 指纹、画质/编码或 bvid/cid 改变则 token 改变 |
| 大小显示 | `estimatedBytes` 为 null 或 `<=0` | `sizeLabel()` 返回「待定」，绝不返回 `0 B` |

- 请求校验：`deviceSupportedVideoCodecs` 为空/null/仅空白时构造即抛 `IllegalArgumentException`（选定并固定为构造期校验）；`bvid`、`qualityId`、`targetQualityId` 必填；`cid>0`；`Candidate` 的 `bvid/codec/fingerprint` 必填，`bandwidth/durationMs>=-1`，`estimatedBytes>=0`，指纹拒绝 `?` 与 `://`。
- `codecFamily` 兼容常见 token：`avc1*`/avc→`h264`、`hev1*`/`hvc1*`/h265→`hevc`、`av01*`→`av1`、`mp4a*`/m4a→`aac`、`opus*`→`opus`。
- 质量标签与项目现有规则一致：80→1080P、64→720P、32→480P、16→360P、116→1080P60、112→1080P+、120→4K、74→720P60、6→240P；未知回退 `画质<id>`。

## 跨集防错拼设计

1. 匹配入口第一时间按 `bvid` 与 `cid` 双键过滤，跨作品/跨集候选不进入视频或音频候选池；被忽略数量只写中文计数提示，不写 URL。
2. `validatePair` 是独立纯校验出口：视频/音频位置必须分别为 `Kind.VIDEO`/`Kind.AUDIO`，两者 `bvid` 均等于期望值且 `cid` 均等于期望值；`Pair` 构造时再次调用该校验，防止绕过匹配器手工拼错。
3. 音频候选逐个通过时长校验后才入选，5 秒差等错轨不会被静默配对；超过 2 秒直接拒绝，1 秒级差异保留 warning，避免略短/略长音频被隐藏。
4. 只有显式 `allowQualityFallback=true` 才允许降档，默认 false；降档结果强制 `qualityFallbackUsed=true` 并附中文提示，避免 UI 误以为原画质。
5. `planToken` 把两轨基址指纹、画质、编码、作品/分集全部绑定，任一轨道版本/节点内容变化都会生成新 token；`baseUrlFingerprint` 要求为去 query 指纹，不持久化签名 URL。

## 测试与命令

`S07DashPairChecks` 覆盖：跨 bvid/同 bvid 跨 cid 视频/音频不配对与 `validatePair` 错误、4 个跨集候选忽略提示、5s 时长差拒绝与 1s warning、≤300ms 无 warning、目标画质缺失拒绝且 `availableVideoQualities=["64","32"]`、显式降级选 64、仅高于目标时选最近高档、目标画质仅不支持编码时拒绝/降级、`preferredCodecs` 顺序与空偏好默认 h264、同编码按带宽选节点、aac 偏好排除 flac/兼容 mp4a 回退/仅 flac 必需失败/可选纯视频模式说明、无音频失败、null 音频偏好不限编码、音频独选与跨集忽略、planToken 稳定与基址指纹变化、未知大小「待定」/0 不显示 `0 B`、候选/请求非法输入、null 请求与空池失败。

```bash
# 在仓库根目录，使用项目虚拟环境，串行执行
python android/tests/check_s07_dash_pair.py
```

脚本仅编译 `BiliDashPairPlan.java` 与 `S07DashPairChecks.java`；优先 `JAVA_HOME`，其次 `shutil.which`，回退 `D:/jdk21/bin`；`javac -J-Xmx256m`/`java -Xmx256m` 各 60 秒超时；临时目录位于 `<repo>/.tmp/` 并自动清理；成功输出 `PASS S07 DASH audio/video pairing checks`，测试末尾打印 `PASS <n> S07DashPairChecks`。

本轮未执行该脚本，状态：开发中（代码已写，待主对话串行 JVM 复跑）。

## 接入 `TransferService` / `PublicMedia` 的建议（只读核对，未修改）

现有位置（只读 `TransferService.java` / `PublicMedia.java`）：

- `TransferService.runWithRefresh(Intent request, String id, String name, ActiveHandle handle)`（约 897–963 行）：对 BILI 计划重新解析后，942 行 `PublicMedia.inspect("https://www.bilibili.com/video/"+plan.bv+"/", net, cancelCheck)` 取得 `PublicMedia.Video`；946–950 行通过 `plan.locate(...)` 定位当前 `PublicMedia.Part`（含 `cid`）；951–954 行 `PublicMedia.stream(video, part, plan.quality, net, cancelCheck)` 得到 `PublicMedia.Stream`；955 行 `plan.accepts(stream.quality, stream.audio != null)` 校验；956–960 行把 `stream.url`、`stream.audio`、`stream.videoAlternates`、`stream.audioAlternates` 写入 request 后调用 `transfer(...)`。
- `PublicMedia.Stream`（约 140–214 行）：当前解析 DASH `video` 数组时每个画质优先 AVC 并合并 HEVC 备选，只保留一个 `quality` 和一组 `videoAlternates`；`audio` 数组只筛选 `mp4a` 且带宽最高的一条放入 `audio`/`audioAlternates`。`PublicMedia.Part` 有 `number/cid/title`，`PublicMedia.Video` 有 `bv/parts/durationSec`。
- `TransferService.transfer(...)`（约 965–1037 行）：969 行创建 `primary` 与 `audio` 文件；1006–1009 行下载视频轨到 `primary`；1010–1015 行校验 `expected` 长度；1016–1020 行下载音频轨到 `audio`；1030 行调用 `save(...)`（1051–1088 行）并在 1070–1075 行 `JoinTracks.join(primary, audio, output, ...)` 合并。

建议接线：

1. **候选池构造**：在 BILI 解析完成 `PublicMedia.Video`/`Part` 后，从原始 `dash.video` 与 `dash.audio` 轨道（需主对话在 `PublicMedia` 增加或复用 track 列表解析，保留每档每条轨道的 `codecs`、`id`/qualityId、`bandwidth`、时长与去 query path 指纹）构造 `BiliDashPairPlan.Candidate` 列表：`bvid=video.bv`、`cid=part.cid`、`kind=VIDEO/AUDIO`、`qualityId` 为 B 站 qn 或音质 id 字符串、`codec` 取原始 codecs 首段/token、`durationMs` 取轨道/分集时长毫秒（未知 -1）、`baseUrlFingerprint` 用稳定路径/版本摘要（不含签名 query）。同时在调用作用域内维护 `fingerprint -> 实际候选 URL/备份列表` 的内存映射，避免把签名 URL 写进 Candidate/账本/日志。
2. **请求构造**：用户选择画质/编码偏好/是否允许降级/音频编码偏好后构造 `Request(video.bv, part.cid, String.valueOf(plan.quality), preferredCodecs, deviceSupportedVideoCodecs, allowQualityFallback, audioCodecPreferred)`；`deviceSupportedVideoCodecs` 来自设备解码能力探测（非空）。`allowQualityFallback` 必须来自用户显式设置，默认 false；`preferredCodecs` 可来自设置项（如 `h264,av1`）；`audioCodecPreferred="aac"` 可避免 MP4 封装选中 flac。
3. **调用与回填**：调用 `MatchResult result = BiliDashPairPlan.matchVideoAudio(pool, req, plan.separateAudio || request.hasExtra("audio"))`（或纯视频模式 `requireAudio=false`；音频独选走 `matchAudioOnly`）。`result.success` 为 false 时把 `result.errors` 的脱敏中文原因呈现给用户（不写 URL）；成功时用 `pair.video.baseUrlFingerprint`/`pair.audio.baseUrlFingerprint` 从步骤 1 的映射取实际 URL 与备份，填充现有 956–960 行的 `url`/`urlBackups`/`audio`/`audioBackups`，并把 `pair.planToken` 作为任务/账本 `planGeneration` 或身份摘要来源（与 `TrackResumeLedger` 配合），若 `pair.qualityFallbackUsed` 或 `pair.messages` 有提示则写入状态提示/确认 UI。
4. **降级/失败策略**：若用户未开启降级，`result.errors` 中「指定画质不可用且未开启降级，拒绝静默降档」直接展示并保留 `availableVideoQualities` 供 UI 让用户重选；用户显式开启后再用 `allowQualityFallback=true` 重试/解析并展示「已按显式允许降级到…」提示。任何跨 bvid/cid、时长差 >2s、flac 与 aac 不兼容等均在进入 `TransferService.transfer` 之前拦截，避免错误轨道落入 `primary`/`audio` 后再到 `JoinTracks.join` 才发现。
5. **与已有断点/换源衔接**：`Pair.planToken` 可作为分轨恢复计划代次来源；`pair.video`/`pair.audio` 的指纹与 `TrackResumeLedger` 的 `representationTag`/`tempPathHash` 对齐（如 `bvid:cid:qn:codec` 摘要），换源/重解析后若 planToken 变化则旧轨记录按代次作废，避免跨版本误用。

本报告未修改 `TransferService.java`、`PublicMedia.java`、`BiliTrackPlan.java` 或任何现有文件；本轮未运行 JVM，状态：`开发中（代码已写，待主对话串行 JVM 复跑）`。
