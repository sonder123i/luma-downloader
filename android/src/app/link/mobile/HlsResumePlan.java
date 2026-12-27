package app.link.mobile;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.function.Function;

/**
 * Pure-JDK HLS playlist-change and valid-segment reuse planning for public,
 * unencrypted streams.
 *
 * <p>This class performs no file or network IO. Callers hand in immutable
 * playlist snapshots, local segment records and a disk-facts callback. The
 * returned plan keeps output strictly in the new playlist order and never
 * silently reuses a segment whose identity, init map or timeline context
 * changed.</p>
 */
public final class HlsResumePlan {
    private HlsResumePlan() {}

    public enum Kind {
        SAME_PLAYLIST,
        EXTEND_SAME_STREAM,
        RESET_NEW_PLAYLIST
    }

    public enum ActionKind {
        REUSE,
        FETCH
    }

    public record LocalDiskFacts(long byteCount, String sha256Hex) {
        public LocalDiskFacts {
            sha256Hex = normalizeHash(sha256Hex);
        }
    }

    public record VerifyResult(boolean reusable, boolean strongVerified, String reason) {
        public VerifyResult {
            reason = reason == null ? "" : reason;
        }
    }

    public record SegmentSpec(long mediaSeq, String uri, long durationMs,
                              long byteRangeStart, long byteRangeLength,
                              boolean discontinuity, String segmentKey) {
        public SegmentSpec {
            if (mediaSeq < 0) throw new IllegalArgumentException("分片序号不能为负数");
            uri = requireText(uri, "分片 URI");
            if (durationMs < 0) throw new IllegalArgumentException("分片时长不能为负数");
            validateByteRange(byteRangeStart, byteRangeLength);
            String expected = computeSegmentKey(mediaSeq, uri, byteRangeStart,
                    byteRangeLength, discontinuity);
            if (segmentKey == null || segmentKey.trim().isEmpty()) {
                segmentKey = expected;
            } else {
                segmentKey = segmentKey.trim();
                if (!segmentKey.equals(expected))
                    throw new IllegalArgumentException(
                            "分片身份键与序号、URI、字节区间或不连续标记不一致");
            }
        }

        public SegmentSpec(long mediaSeq, String uri, long durationMs,
                           long byteRangeStart, long byteRangeLength,
                           boolean discontinuity) {
            this(mediaSeq, uri, durationMs, byteRangeStart, byteRangeLength,
                    discontinuity, computeSegmentKey(mediaSeq, uri, byteRangeStart,
                            byteRangeLength, discontinuity));
        }

        public boolean hasByteRange() {
            return byteRangeLength >= 0L;
        }
    }

    public record Playlist(String playlistIdentity, long mediaSequence,
                           long targetDurationMs, boolean endList,
                           List<SegmentSpec> segments, String initMapUri) {
        public Playlist {
            playlistIdentity = requireText(playlistIdentity, "清单身份");
            if (mediaSequence < 0) throw new IllegalArgumentException("清单起始序号不能为负数");
            if (targetDurationMs < 0) throw new IllegalArgumentException("目标分片时长不能为负数");
            if (segments == null || segments.isEmpty())
                throw new IllegalArgumentException("清单分片列表不能为空");
            List<SegmentSpec> copy = new ArrayList<>();
            Set<String> keys = new HashSet<>();
            for (int i = 0; i < segments.size(); i++) {
                SegmentSpec segment = segments.get(i);
                if (segment == null) throw new IllegalArgumentException("清单分片不能为空");
                if (segment.mediaSeq() != mediaSequence + i)
                    throw new IllegalArgumentException("分片序号必须从 mediaSequence 起连续递增");
                if (!keys.add(segment.segmentKey()))
                    throw new IllegalArgumentException("清单内分片身份重复：" + segment.segmentKey());
                copy.add(segment);
            }
            segments = Collections.unmodifiableList(copy);
            initMapUri = blankToNull(initMapUri);
        }

        public static Playlist of(String playlistIdentity, long mediaSequence,
                                  long targetDurationMs, boolean endList,
                                  List<SegmentSpec> segments, String initMapUri) {
            return new Playlist(playlistIdentity, mediaSequence, targetDurationMs,
                    endList, segments, initMapUri);
        }

        public static Playlist of(String playlistIdentity, long mediaSequence,
                                  long targetDurationMs, boolean endList,
                                  List<SegmentSpec> segments) {
            return of(playlistIdentity, mediaSequence, targetDurationMs, endList,
                    segments, null);
        }

        public long lastMediaSequence() {
            return mediaSequence + segments.size() - 1L;
        }
    }

    /**
     * Local record for a downloaded segment. Invalid values such as a
     * non-positive byteCount are allowed to reach {@link #verifyLocal} so the
     * checker can fail closed with an explicit reason instead of trusting them.
     */
    public record LocalSegment(String segmentKey, long byteCount,
                               String sha256Hex, String etag) {
        public LocalSegment {
            segmentKey = segmentKey == null ? "" : segmentKey.trim();
            sha256Hex = normalizeHash(sha256Hex);
            etag = blankToNull(etag);
        }

        public LocalSegment(String segmentKey, long byteCount, String sha256Hex) {
            this(segmentKey, byteCount, sha256Hex, null);
        }

        public LocalSegment(String segmentKey, long byteCount) {
            this(segmentKey, byteCount, null, null);
        }
    }

    public record Action(SegmentSpec target, ActionKind action, String reason,
                         boolean discardStale) {
        public Action {
            if (target == null) throw new IllegalArgumentException("目标分片不能为空");
            if (action == null) throw new IllegalArgumentException("动作类型不能为空");
            reason = reason == null ? "" : reason;
            if (action == ActionKind.REUSE && discardStale)
                throw new IllegalArgumentException("复用动作不能标记废弃旧暂存段");
        }

        public Action(SegmentSpec target, ActionKind action, String reason) {
            this(target, action, reason, false);
        }
    }

    public record Plan(Kind kind, List<Action> orderedActions,
                       List<String> discardedLocalKeys, List<String> expiredLocalKeys,
                       String reason) {
        public Plan {
            if (kind == null) throw new IllegalArgumentException("计划类型不能为空");
            if (orderedActions == null || orderedActions.isEmpty())
                throw new IllegalArgumentException("计划动作列表不能为空");
            List<Action> actionCopy = new ArrayList<>();
            for (Action action : orderedActions) {
                if (action == null) throw new IllegalArgumentException("计划动作不能为空");
                actionCopy.add(action);
            }
            orderedActions = Collections.unmodifiableList(actionCopy);
            discardedLocalKeys = freezeKeys(discardedLocalKeys);
            expiredLocalKeys = freezeKeys(expiredLocalKeys);
            reason = reason == null ? "" : reason;
        }

        public int countReuse() {
            int count = 0;
            for (Action action : orderedActions)
                if (action.action() == ActionKind.REUSE) count++;
            return count;
        }

        public int countFetch() {
            int count = 0;
            for (Action action : orderedActions)
                if (action.action() == ActionKind.FETCH) count++;
            return count;
        }

        /** Required downloads in strict new-playlist playback order. */
        public List<SegmentSpec> toDownload() {
            List<SegmentSpec> out = new ArrayList<>();
            for (Action action : orderedActions)
                if (action.action() == ActionKind.FETCH) out.add(action.target());
            return Collections.unmodifiableList(out);
        }

        /**
         * A fetch result map uses segmentKey -> true/false. Missing or false
         * entries for a required FETCH keep the result unfinished. A REUSE
         * entry explicitly marked false means it is no longer valid and also
         * keeps the result unfinished; absent REUSE entries stay valid.
         */
        public boolean allFinishedAfterApplying(Map<String, Boolean> fetchResults) {
            Map<String, Boolean> results = fetchResults == null
                    ? Collections.<String, Boolean>emptyMap() : fetchResults;
            for (Action action : orderedActions) {
                String key = action.target().segmentKey();
                if (action.action() == ActionKind.REUSE) {
                    if (Boolean.FALSE.equals(results.get(key))) return false;
                } else if (!Boolean.TRUE.equals(results.get(key))) {
                    return false;
                }
            }
            return true;
        }
    }

    /** Stable identity includes media sequence, URI, byte range and discontinuity flag. */
    public static String computeSegmentKey(long mediaSeq, String uri,
                                           long byteRangeStart, long byteRangeLength,
                                           boolean discontinuity) {
        if (mediaSeq < 0) throw new IllegalArgumentException("分片序号不能为负数");
        String normalizedUri = requireText(uri, "分片 URI");
        validateByteRange(byteRangeStart, byteRangeLength);
        return "seq=" + mediaSeq + ";uri=" + normalizedUri.length() + ":" + normalizedUri
                + ";range=" + byteRangeStart + ":" + byteRangeLength
                + ";disc=" + (discontinuity ? "1" : "0");
    }

    /**
     * Verify whether an already written local segment is complete and safe to
     * reuse for the target segment.
     */
    public static VerifyResult verifyLocal(LocalSegment local, SegmentSpec target,
                                           long actualDiskByteCount,
                                           String actualDiskSha256OrNull) {
        if (local == null || target == null)
            return new VerifyResult(false, false, "本地记录或目标分片为空，不可复用");
        if (local.segmentKey() == null || local.segmentKey().isEmpty()
                || !local.segmentKey().equals(target.segmentKey()))
            return new VerifyResult(false, false, "分片身份不一致，禁止复用旧暂存段");
        if (local.byteCount() <= 0L)
            return new VerifyResult(false, false, "本地记录字节数无效，不可复用");
        if (actualDiskByteCount <= 0L)
            return new VerifyResult(false, false, "实际磁盘分片不存在或字节数无效，不可复用");
        if (actualDiskByteCount != local.byteCount())
            return new VerifyResult(false, false,
                    "实际磁盘字节数与本地记录不一致，分片损坏需重取");
        String expectedSha = local.sha256Hex();
        String actualSha = normalizeHash(actualDiskSha256OrNull);
        if (expectedSha != null) {
            if (actualSha != null) {
                if (!expectedSha.equals(actualSha))
                    return new VerifyResult(false, false, "SHA-256 不一致，本地分片损坏需重取");
                return new VerifyResult(true, true, "身份、字节数与 SHA-256 强核验通过");
            }
            return new VerifyResult(true, false,
                    "实际未重算 SHA-256，仅长度核验通过（弱核验）");
        }
        return new VerifyResult(true, false,
                "本地记录无 SHA-256，仅长度核验通过（弱核验）");
    }

    /**
     * Compare the old playlist snapshot with the newly fetched manifest and
     * build a strict playback-order plan.
     */
    public static Plan decideReuse(Playlist oldPlaylist, Playlist newPlaylist,
                                   Map<String, LocalSegment> localByKey,
                                   Function<SegmentSpec, LocalDiskFacts> diskInspector) {
        if (oldPlaylist == null || newPlaylist == null)
            throw new IllegalArgumentException("新旧清单均不能为空");
        Map<String, LocalSegment> locals = localByKey == null
                ? Collections.<String, LocalSegment>emptyMap() : localByKey;

        boolean sameIdentity = oldPlaylist.playlistIdentity()
                .equals(newPlaylist.playlistIdentity());
        boolean sameInitMap = Objects.equals(oldPlaylist.initMapUri(), newPlaylist.initMapUri());
        List<String> oldKeys = keysOf(oldPlaylist);
        List<String> newKeys = keysOf(newPlaylist);
        if (sameIdentity && sameInitMap && oldKeys.equals(newKeys)) {
            List<Action> actions = new ArrayList<>();
            for (SegmentSpec target : newPlaylist.segments()) {
                VerifyResult check = inspectLocal(target, locals, diskInspector);
                if (check.reusable()) {
                    actions.add(new Action(target, ActionKind.REUSE,
                            "相同清单，本地分片核验通过（" + check.reason() + "）"));
                } else {
                    actions.add(new Action(target, ActionKind.FETCH,
                            "相同清单，本地分片不可复用：" + check.reason()));
                }
            }
            return new Plan(Kind.SAME_PLAYLIST, actions,
                    Collections.emptyList(), Collections.emptyList(),
                    "清单身份、初始化映射与分片顺序均未变化，复用已核验分片，仅下载缺失、损坏或未完成分片");
        }

        if (!sameIdentity) {
            return resetPlan(oldPlaylist, newPlaylist, locals,
                    "目标身份已变化（" + oldPlaylist.playlistIdentity()
                            + " → " + newPlaylist.playlistIdentity() + "）");
        }
        if (!sameInitMap) {
            return resetPlan(oldPlaylist, newPlaylist, locals,
                    "初始化映射 EXT-X-MAP 已变化（"
                            + displayInitMap(oldPlaylist.initMapUri()) + " → "
                            + displayInitMap(newPlaylist.initMapUri()) + "）");
        }
        if (newPlaylist.mediaSequence() < oldPlaylist.mediaSequence()) {
            return resetPlan(oldPlaylist, newPlaylist, locals,
                    "新清单首个分片序号回退（" + newPlaylist.mediaSequence()
                            + " < " + oldPlaylist.mediaSequence() + "）");
        }
        if (newPlaylist.lastMediaSequence() < oldPlaylist.lastMediaSequence()) {
            return resetPlan(oldPlaylist, newPlaylist, locals,
                    "新清单缩短并移除了尾部原有分片，不能按滑动窗口续用");
        }
        if (hasIncompatibleShift(oldPlaylist, newPlaylist)) {
            return resetPlan(oldPlaylist, newPlaylist, locals,
                    "分片序列发生不兼容平移（相同分片内容出现在不同序号），不能安全续用旧片段");
        }
        if (newPlaylist.mediaSequence() > oldPlaylist.lastMediaSequence()) {
            // Old window fully evicted with no overlap: nothing can be reused in any case.
            List<Action> actions = new ArrayList<>();
            for (SegmentSpec target : newPlaylist.segments())
                actions.add(new Action(target, ActionKind.FETCH,
                        "同一流新窗口与旧窗口无重叠，按新清单顺序重新下载"));
            List<String> expired = new ArrayList<>();
            for (SegmentSpec oldSegment : oldPlaylist.segments())
                if (locals.containsKey(oldSegment.segmentKey()))
                    expired.add(oldSegment.segmentKey());
            return new Plan(Kind.EXTEND_SAME_STREAM, actions,
                    Collections.emptyList(), expired,
                    "同一流清单向前推进，旧窗口已全部淘汰，新窗口分片全部重新下载");
        }

        Map<Long, SegmentSpec> oldBySeq = new LinkedHashMap<>();
        for (SegmentSpec oldSegment : oldPlaylist.segments())
            oldBySeq.put(oldSegment.mediaSeq(), oldSegment);

        LinkedHashSet<String> expired = new LinkedHashSet<>();
        for (SegmentSpec oldSegment : oldPlaylist.segments()) {
            if (oldSegment.mediaSeq() < newPlaylist.mediaSequence()
                    && locals.containsKey(oldSegment.segmentKey()))
                expired.add(oldSegment.segmentKey());
        }

        LinkedHashSet<String> discarded = new LinkedHashSet<>();
        List<Action> actions = new ArrayList<>();
        boolean hasStaleOverlap = false;
        for (SegmentSpec target : newPlaylist.segments()) {
            SegmentSpec oldSegment = oldBySeq.get(target.mediaSeq());
            if (oldSegment != null) {
                if (!oldSegment.segmentKey().equals(target.segmentKey())) {
                    hasStaleOverlap = true;
                    if (locals.containsKey(oldSegment.segmentKey()))
                        discarded.add(oldSegment.segmentKey());
                    actions.add(new Action(target, ActionKind.FETCH,
                            "同一流同序号分片身份已变化（内容被替换或上下文改变），旧暂存段作废并强制重取",
                            true));
                } else {
                    VerifyResult check = inspectLocal(target, locals, diskInspector);
                    if (check.reusable()) {
                        actions.add(new Action(target, ActionKind.REUSE,
                                "同一流重叠分片身份一致，本地核验通过（" + check.reason() + "）"));
                    } else {
                        actions.add(new Action(target, ActionKind.FETCH,
                                "同一流重叠分片身份一致，但本地不可复用：" + check.reason()));
                    }
                }
            } else {
                actions.add(new Action(target, ActionKind.FETCH,
                        "同一流新增分片，需要下载"));
            }
        }
        String planReason = hasStaleOverlap
                ? "同一流清单向前推进，可复用重叠且身份一致的有效分片；同序号身份变化的段作废重取，新增段重新下载"
                : "同一流清单向前推进，复用重叠且身份一致的有效分片，仅下载新增、缺失或核验失败的分片";
        return new Plan(Kind.EXTEND_SAME_STREAM, actions,
                new ArrayList<>(discarded), new ArrayList<>(expired), planReason);
    }

    private static VerifyResult inspectLocal(SegmentSpec target,
                                             Map<String, LocalSegment> locals,
                                             Function<SegmentSpec, LocalDiskFacts> diskInspector) {
        LocalSegment local = locals.get(target.segmentKey());
        if (local == null)
            return new VerifyResult(false, false, "本地未找到该分片记录");
        LocalDiskFacts facts = diskInspector == null ? null : diskInspector.apply(target);
        long bytes = facts == null ? 0L : facts.byteCount();
        String sha = facts == null ? null : facts.sha256Hex();
        return verifyLocal(local, target, bytes, sha);
    }

    private static Plan resetPlan(Playlist oldPlaylist, Playlist newPlaylist,
                                  Map<String, LocalSegment> locals, String detail) {
        String reason = "清单初始化映射或分片序列已变化，为防止错拼将不混用旧清单片段（"
                + detail + "）";
        List<Action> actions = new ArrayList<>();
        for (SegmentSpec target : newPlaylist.segments())
            actions.add(new Action(target, ActionKind.FETCH,
                    reason + "；本段按新清单重新下载"));
        List<String> discarded = new ArrayList<>();
        for (SegmentSpec oldSegment : oldPlaylist.segments())
            if (locals.containsKey(oldSegment.segmentKey()))
                discarded.add(oldSegment.segmentKey());
        return new Plan(Kind.RESET_NEW_PLAYLIST, actions,
                discarded, Collections.emptyList(), reason);
    }

    private static boolean hasIncompatibleShift(Playlist oldPlaylist, Playlist newPlaylist) {
        long newStart = newPlaylist.mediaSequence();
        if (newStart > oldPlaylist.lastMediaSequence()) return false;
        Map<String, Set<Long>> oldSeqsByContent = new HashMap<>();
        for (SegmentSpec oldSegment : oldPlaylist.segments()) {
            if (oldSegment.mediaSeq() < newStart) continue;
            String content = contentSignature(oldSegment);
            Set<Long> seqs = oldSeqsByContent.get(content);
            if (seqs == null) {
                seqs = new HashSet<>();
                oldSeqsByContent.put(content, seqs);
            }
            seqs.add(oldSegment.mediaSeq());
        }
        for (SegmentSpec newSegment : newPlaylist.segments()) {
            Set<Long> oldSeqs = oldSeqsByContent.get(contentSignature(newSegment));
            if (oldSeqs != null && !oldSeqs.contains(newSegment.mediaSeq())) return true;
        }
        return false;
    }

    private static String contentSignature(SegmentSpec segment) {
        String uri = segment.uri();
        return "uri=" + uri.length() + ":" + uri
                + ";range=" + segment.byteRangeStart() + ":" + segment.byteRangeLength();
    }

    private static List<String> keysOf(Playlist playlist) {
        List<String> keys = new ArrayList<>();
        for (SegmentSpec segment : playlist.segments()) keys.add(segment.segmentKey());
        return Collections.unmodifiableList(keys);
    }

    private static List<String> freezeKeys(List<String> keys) {
        if (keys == null) return Collections.emptyList();
        LinkedHashSet<String> unique = new LinkedHashSet<>();
        for (String key : keys) if (key != null) unique.add(key);
        return Collections.unmodifiableList(new ArrayList<>(unique));
    }

    private static String displayInitMap(String initMapUri) {
        return initMapUri == null ? "无" : initMapUri;
    }

    private static void validateByteRange(long start, long length) {
        if (start == -1L && length == -1L) return;
        if (start < 0L || length <= 0L)
            throw new IllegalArgumentException("字节范围无效：start 须 ≥0 且 length 须 >0，或用 -1/-1 表示整段");
    }

    private static String normalizeHash(String value) {
        if (value == null) return null;
        String trimmed = value.trim();
        if (trimmed.isEmpty()) return null;
        return trimmed.toLowerCase(Locale.ROOT);
    }

    private static String blankToNull(String value) {
        if (value == null) return null;
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }

    private static String requireText(String value, String label) {
        if (value == null || value.trim().isEmpty())
            throw new IllegalArgumentException(label + "不能为空");
        return value.trim();
    }
}
