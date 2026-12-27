# Android 对齐计划 S10 · 播放列表条目与勾选/增量计划模型

- 日期：2026-12-27
- 源码基线：`E:\link` 当日工作树；本轮**只新建 4 个文件，未修改任何现有文件，未运行 JVM/真机测试、未执行 git 写操作、未构建 APK**。
- 本地状态：开发中（代码已写，待主对话串行 JVM 复跑）。
- 说明：纯内存值对象与模型，无网络、无 `android.*` / `org.json.*` 依赖；不记录任何带签名 URL。`check_s10_playlist.py` 只编译 `MediaPlaylistPlan.java` 与 `S10PlaylistChecks.java`。

## 新增文件

| 文件 | 作用 |
|---|---|
| `android/src/app/link/mobile/MediaPlaylistPlan.java` | `Entry`、`FormatChoice`、`OutputSpec`、`PlanSummary` 与线程安全 `PlaylistSession` |
| `android/tests/S10PlaylistChecks.java` | 分页去重、选中/不可用/反选、迟到令牌、四种格式后缀、大小与文件名清洗、三种增量计划断言 |
| `android/tests/check_s10_playlist.py` | 串行 `javac -J-Xmx256m` / `java -Xmx256m`，各 60 秒超时，`.tmp/` 临时目录自动清理 |
| `docs/history/ANDROID-ALIGN-S10-20261227.md` | 本报告 |

## 公开 API 清单（`package app.link.mobile`）

```java
public final class MediaPlaylistPlan {
    public static final class Entry {
        public final String entryId;              // 必填，trim 后非空，空/空白抛 IllegalArgumentException
        public final String title;                // 可空，空白归一为 null
        public final long durationSeconds;        // -1 未知；小于 -1 拒绝
        public final String webpageUrl;           // 必须是 HTTPS、有 host、无 userinfo
        public final boolean available;
        public final Map<String, Long> estimatedBytesByFormat; // null 或不可变防御拷贝

        public Entry(String entryId, String title, long durationSeconds, String webpageUrl,
                     boolean available, Map<String, Long> estimatedBytesByFormat);
        public String entryId();
        public String title();
        public long durationSeconds();
        public String webpageUrl();
        public boolean available();
        public Map<String, Long> estimatedBytesByFormat();
        public Long estimatedBytesFor(FormatChoice mode); // 缺失/null/非正值 -> null
    }

    public enum FormatChoice {
        VIDEO_MP4, VIDEO_BEST, AUDIO_M4A, AUDIO_MP3;
        public String formatKey();     // mp4 / best / m4a / mp3
        public String extension();     // .mp4 / .mp4 / .m4a / .mp3
        public String description();   // 中文格式描述
        public boolean isAudio();
    }

    public static final class OutputSpec {
        public final Entry entry;
        public final FormatChoice mode;
        public final String qualityLabel;         // 空白时回退 mode.description()
        public final Long estimatedBytesOrNull;   // 未知为 null
        public final String fileName;             // entryId + 清洗标题 + 模式后缀

        public OutputSpec(Entry entry, FormatChoice mode, String qualityLabel,
                          Long estimatedBytesOrNull);
        public static OutputSpec forEntry(Entry entry, FormatChoice mode);
        public String fileName();
        public String sizeLabel();                // null/非正值 -> "待定"，绝不输出 "0 B"
    }

    public static OutputSpec outputSpec(Entry entry, FormatChoice mode);
    public static OutputSpec outputSpec(Entry entry, FormatChoice mode,
                                        String qualityLabel, Long estimatedBytesOrNull);

    public static final class PlanSummary {
        public final List<OutputSpec> toFetch;    // 不可变，按列表顺序
        public final int skippedCompletedCount;
        public final int skippedUnavailableCount;
        public List<OutputSpec> toFetch();
        public int skippedCompletedCount();
        public int skippedUnavailableCount();
    }

    public static final class PlaylistSession {
        public PlaylistSession();
        public PlaylistSession(Set<String> alreadyCompletedIds, Set<String> failedIds);

        public synchronized long beginLoad();
        public synchronized long invalidate();    // generation++、清空选中，返回新代次
        public synchronized boolean applyIfCurrent(long token, List<Entry> page, String sourceListId);
        public synchronized void upsertPage(List<Entry> page, String sourceListId);

        public synchronized boolean setSelected(String entryId, boolean checked);
        public synchronized int selectAllAvailable();
        public synchronized int invertVisible(List<String> visibleIds);
        public synchronized void clearSelection();
        public synchronized boolean isSelected(String entryId);
        public synchronized int selectedCount();
        public synchronized boolean canSubmit();
        public synchronized List<Entry> selectedEntriesInOrder();
        public synchronized List<Entry> entries();
        public synchronized int size();
        public synchronized int removedUnavailableCount();
        public synchronized String sourceListId();

        public synchronized void setFormatChoice(FormatChoice mode);
        public synchronized FormatChoice formatChoice();
        public synchronized void setIncrementalState(Set<String> alreadyCompletedIds,
                                                       Set<String> failedIds);
        public synchronized Set<String> alreadyCompletedIds();
        public synchronized Set<String> failedIds();
        public synchronized PlanSummary planIncremental(boolean includeCompleted,
                                                         Set<String> failedOnlyFilter);
        public synchronized PlanSummary planIncremental(boolean includeCompleted,
                                                         Set<String> failedOnlyFilter,
                                                         FormatChoice mode);
    }
}
```

## 模型语义

- **去重保序**：`PlaylistSession.upsertPage` / `applyIfCurrent` 按稳定 `entryId` 写入 `LinkedHashMap`；重复 ID 原地更新元数据，不新增行、不改变首次出现位置；`null` 条目忽略。`sourceListId` 非空且与当前来源不同时清空旧页条目/选中/`removedUnavailableCount`，用于换播放列表后从新列表开始（迟到响应仍先被 token 拦截）。
- **自动移出不可用**：同一 ID 的 `available` 由 `true` 变 `false` 时，若该行处于选中集则移出并 `removedUnavailableCount++`；未选中行变不可用不增计数。`setSelected(id,true)` 对不可用/不存在行返回 `false`；`selectAllAvailable()` 仅选中可用行；`clearSelection()` 不自动补首项；`selectedEntriesInOrder()` 只返回当前仍可用且选中的条目并按列表顺序；`canSubmit()` 等价于存在可选中的可用行。
- **可见子集反选**：`invertVisible(visibleIds)` 仅对传入的可见 ID 去重后反选，隐藏行状态不变；不可用/不存在 ID 不加入选中。
- **迟到回调**：`beginLoad()` 递增并返回 generation；`applyIfCurrent(token, page, sourceListId)` 在 `token <= 0` 或 `token != generation` 时立即返回 `false` 且不写条目/不改来源/不动选中。`invalidate()` 递增代次并清空选中，旧令牌全部失效。
- **大小与格式 key**：`estimatedBytesByFormat` 做防御性不可变拷贝（键 trim、空键跳过，值 null 保留）。`estimatedBytesFor` 依次尝试：模式枚举名（如 `VIDEO_MP4`）、小写名、格式短键（`mp4`/`best`/`m4a`/`mp3`）与大写扩展名；`VIDEO_BEST` 在缺少 `best` 时回退 `mp4`。找不到、值为 null 或值 `<= 0` 一律返回 null；`OutputSpec.sizeLabel()` 对 null/`<= 0` 统一返回「待定」。
- **文件名清洗**：基于 `entryId`（截断至 64 字符）与清洗后的 `title`（截断至 80 字符）拼接，中间用 `_`；标题为 null/空白时主体只用 `entryId`。非法字符 `\\ / : * ? " < > |`、控制字符与空白折叠为 `_`；去除首尾点/空格/下划线，规避 Windows 保留名（`CON/PRN/AUX/NUL/COM1-9/LPT1-9` 前加 `_`）；总主体上限 120 字符后再追加 `.mp4`/`.m4a`/`.mp3`。生成名只含安全字符且避免 `..` 路径片段。
- **增量计划**：`planIncremental(includeCompleted, failedOnlyFilter)` 只遍历当前选中且可用的条目，按列表顺序输出 `OutputSpec`（默认使用 session 的 `formatChoice`，初始 `VIDEO_BEST`）：
  - 仅补失败项：`failedOnlyFilter != null` 时只保留 ID 在该集合中的条目（通常传入 `session.failedIds()` 或上次失败集合），再按 `includeCompleted` 跳过已完成项并计数；
  - 正常增量：`failedOnlyFilter == null && !includeCompleted` 排除 `alreadyCompletedIds`，递增 `skippedCompletedCount`；
  - 包含已完成重下：`includeCompleted == true` 不因已完成跳过；
  - `skippedUnavailableCount` 统计当前列表中 `available == false` 的条目数（不可用行不进入 `toFetch`，也不会被选中）。

## 测试与命令

`S10PlaylistChecks` 覆盖：分页去重保序与重复 ID 就地更新、Entry 防御性拷贝/必填与 URL 校验、选中不可用拒绝、全选可用、清空不可提交、跨页部分可见反选、选中条目变不可用移出并计数、恢复后可再选、`beginLoad/applyIfCurrent/invalidate` 迟到响应拒绝与换源替换、四种格式后缀、模式描述/大小 key 回退、未知大小 null 与「待定」、零值不显示 `0 B`、null 标题用 entryId、非法字符与超长/保留名/路径穿越文件名清洗、仅补失败/正常增量/包含已完成三种计划的顺序与计数、模式覆盖与空失败过滤。

```bash
# 在仓库根目录，使用项目虚拟环境，串行执行
python android/tests/check_s10_playlist.py
```

脚本仅编译 `MediaPlaylistPlan.java` 与 `S10PlaylistChecks.java`；`javac -J-Xmx256m`/`java -Xmx256m` 各 60s 超时，临时目录位于 `<repo>/.tmp/` 并自动清理；成功输出 `PASS S10 playlist entry, selection and incremental plan checks`，测试末尾打印 `PASS <n> S10PlaylistChecks`。

## 主对话接线建议（只读核对现有 Android 接入）

- **现有 yt-dlp/网页入口现状**：
  - `WebStreams.java` 本身没有 yt-dlp 调用；它提供 `WebStreams.safe(URI)`（HTTPS、无 userinfo、host 校验、长度上限）、`WebStreams.publicAddresses(InetAddress[])`、`WebStreams.inspect(Session, String)`（公开网页/HLS 探测）、`WebStreams.download(Session, String, File)` 与 `WebStreams.Choice`（`url`/`label`/`audio`/`hls`/`inspectFirst`，构造时用 `safe(URI)` 校验）。
  - Android 的真实 yt-dlp 桥在 `android/compose/app/link/mobile/DesktopExtractor.kt`：`DesktopExtractor.supports(url)` 匹配 YouTube/Vimeo/Dailymotion，`DesktopExtractor.resolve(context, url, policy)` 启动内置 Python/yt-dlp 提取器，读取 JSON 后用 `WebStreams.Choice(WebStreams.safe(URI.create(item["url"])), label, false, false, audio)` 返回候选；暂未支持播放列表 operation。
  - `LinkViewModel.enqueueWeb(choice: WebStreams.Choice, wifiOnly: Boolean)` 现按 `hls:`/`web:` + URL + audio 计算任务 id，以默认 `Video-<id>.mp4` 文件名入队 `TransferService`；`GeminiWorkspace` 的 `WebStreamPanel` 调 `DesktopExtractor.resolve` / `WebStreams.inspect`。
  - 桌面 Python `link_downloader/youtube_playlist.py` 已有公开播放列表概念可对照：`Entry(index, title, url, duration_ms)`、canonical `https://www.youtube.com/watch?v=<id>`、稳定 video id 去重、`availability` 显式不可用信号、上限 1000；Android 侧可沿用其字段映射。
- **建议接法**：
  1. 播放列表加载：用户确认播放列表链接后调用 `long token = session.invalidate(); token = session.beginLoad();`（或仅 `beginLoad()` 表示新请求），在 worker/协程 IO 中解析 flat playlist，将每条映射为 `MediaPlaylistPlan.Entry`：`entryId` 用平台稳定 ID（YouTube 11 位 video id，不用标题），`title` 用展示标题，`durationSeconds` 用 `duration_ms / 1000.0`（未知 -1），`webpageUrl` 用 canonical HTTPS 单视频地址，`available` 由提取器显式 private/deleted/unavailable/premium 信号决定，`estimatedBytesByFormat` 放预估值（键用 `mp4`/`best`/`m4a`/`mp3` 或模式名，未知值保留 null）。回到 UI 线程后调用 `session.applyIfCurrent(token, page, sourceListId)`；若链接切换/取消已 `invalidate()`，迟到结果自动丢弃。
  2. 列表勾选：列表行用 `session.setSelected(entryId, checked)`；“全选可用”用 `selectAllAvailable()`；分页/筛选后的当前可见 ID 切片用 `session.invertVisible(visibleIds)`，隐藏行不受影响；清空用 `clearSelection()`；提交按钮依据 `canSubmit()` / `selectedEntriesInOrder()`，不要把标题当 key 或按序号存储。
  3. 格式与预览：用户选择互斥模式后 `session.setFormatChoice(choice)`；每个条目预览用 `MediaPlaylistPlan.outputSpec(entry, choice)` 取 `fileName()`、`qualityLabel()`、`sizeLabel()`（未知显示「待定」）。`VIDEO_MP4`/`VIDEO_BEST` 为 `.mp4`，`AUDIO_M4A` 为 `.m4a`，`AUDIO_MP3` 为 `.mp3`。
  4. 入队：以 `PlanSummary plan = session.planIncremental(includeCompleted, failedOnly? session.failedIds(): null)`（或带 mode 重载）得到有序 `OutputSpec`；`alreadyCompletedIds` 可来自任务索引/已保存成品核对，`failedIds` 来自上次失败集合。对每个 `spec.entry.webpageUrl` 走 `DesktopExtractor.resolve(context, url) { policy }`（仅支持的站点；其它公开页面用 `WebStreams.inspect`），从候选中按 `spec.mode` 选 `WebStreams.Choice`，经 `WebStreams.safe(URI)` 校验后交给 `LinkViewModel.enqueueWeb(choice, wifiOnly)` 或按现有 `TransferService` 入队参数组装（id 仍用稳定 URL/轨道身份，`name` 建议使用 `spec.fileName` 以保留预览文件名）。当前 `WebStreams.Choice` 只有视频/分轨合并语义，纯 `AUDIO_M4A`/`AUDIO_MP3` 仍需主对话在提取器/转换层补齐音频选择与 MP3 转码，不应在本纯模型内伪造。
  5. 失败/不可用：页面刷新导致选中项 `available` 变 false 时 session 自动移出并累计 `removedUnavailableCount`，UI 可提示“已移除 N 项不可用条目”；`planIncremental` 的 `skippedCompletedCount`/`skippedUnavailableCount` 可用于入队结果摘要。

本报告未修改 `WebStreams.java`、`DesktopExtractor.kt`、`LinkViewModel.kt`、`TransferService.java` 或任何现有文件。本轮未执行 JVM，状态：`开发中（代码已写，待主对话串行 JVM 复跑）`。
