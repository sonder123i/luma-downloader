package app.link.mobile;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * Pure-JDK DASH audio/video pairing planner for one Bilibili work/episode.
 *
 * <p>All candidates are filtered by exact bvid+cid before matching; cross-work or
 * cross-episode tracks are never mixed. Quality downgrade is opt-in only, codec
 * preferences and bandwidth ties are deterministic, and pair validation rejects
 * audio/video duration differences above 2 seconds (warning above 300 ms).</p>
 */
public final class BiliDashPairPlan {
    private BiliDashPairPlan() {}

    public enum Kind { VIDEO, AUDIO }

    /** Immutable track candidate. Unknown bandwidth/duration are -1; unknown bytes are null. */
    public static final class Candidate {
        public final String bvid;
        public final long cid;
        public final Kind kind;
        public final String qualityId;
        public final String codec;
        public final long bandwidth;
        public final Long estimatedBytes;
        public final long durationMs;
        public final String baseUrlFingerprint;

        public Candidate(String bvid, long cid, Kind kind, String qualityId, String codec,
                         long bandwidth, Long estimatedBytes, long durationMs,
                         String baseUrlFingerprint) {
            this.bvid = requireText(bvid, "bvid 必填");
            if (cid <= 0L) throw new IllegalArgumentException("cid 必须 > 0");
            if (kind == null) throw new IllegalArgumentException("kind 必填");
            this.cid = cid;
            this.kind = kind;
            this.qualityId = requireText(qualityId, "qualityId 必填");
            String normalizedCodec = requireText(codec, "codec 必填").toLowerCase(Locale.ROOT);
            this.codec = normalizedCodec;
            if (bandwidth < -1L) throw new IllegalArgumentException("bandwidth 必须为 -1 或 >= 0");
            this.bandwidth = bandwidth;
            if (estimatedBytes != null && estimatedBytes < 0L) {
                throw new IllegalArgumentException("estimatedBytes 必须为 null 或 >= 0");
            }
            this.estimatedBytes = estimatedBytes;
            if (durationMs < -1L) throw new IllegalArgumentException("durationMs 必须为 -1 或 >= 0");
            this.durationMs = durationMs;
            String fingerprint = requireText(baseUrlFingerprint, "baseUrlFingerprint 必填");
            if (fingerprint.indexOf('?') >= 0 || fingerprint.contains("://")) {
                throw new IllegalArgumentException("baseUrlFingerprint 不得包含完整 URL 或签名 query");
            }
            this.baseUrlFingerprint = fingerprint;
        }

        public static Candidate of(String bvid, long cid, Kind kind, String qualityId, String codec,
                                   long bandwidth, Long estimatedBytes, long durationMs,
                                   String baseUrlFingerprint) {
            return new Candidate(bvid, cid, kind, qualityId, codec, bandwidth, estimatedBytes,
                    durationMs, baseUrlFingerprint);
        }

        public static Candidate video(String bvid, long cid, String qualityId, String codec,
                                      long bandwidth, Long estimatedBytes, long durationMs,
                                      String baseUrlFingerprint) {
            return new Candidate(bvid, cid, Kind.VIDEO, qualityId, codec, bandwidth,
                    estimatedBytes, durationMs, baseUrlFingerprint);
        }

        public static Candidate audio(String bvid, long cid, String qualityId, String codec,
                                      long bandwidth, Long estimatedBytes, long durationMs,
                                      String baseUrlFingerprint) {
            return new Candidate(bvid, cid, Kind.AUDIO, qualityId, codec, bandwidth,
                    estimatedBytes, durationMs, baseUrlFingerprint);
        }

        public String bvid() {
            return bvid;
        }

        public long cid() {
            return cid;
        }

        public Kind kind() {
            return kind;
        }

        public String qualityId() {
            return qualityId;
        }

        public String codec() {
            return codec;
        }

        public long bandwidth() {
            return bandwidth;
        }

        public Long estimatedBytes() {
            return estimatedBytes;
        }

        public long durationMs() {
            return durationMs;
        }

        public String baseUrlFingerprint() {
            return baseUrlFingerprint;
        }

        /** Null/absent/non-positive estimates show "待定", never "0 B". */
        public String sizeLabel() {
            if (estimatedBytes == null || estimatedBytes <= 0L) return "待定";
            long bytes = estimatedBytes;
            if (bytes < 1024L) return bytes + " B";
            if (bytes < 1024L * 1024L) return String.format(Locale.ROOT, "%.1f KB", bytes / 1024.0);
            if (bytes < 1024L * 1024L * 1024L) {
                return String.format(Locale.ROOT, "%.1f MB", bytes / (1024.0 * 1024.0));
            }
            return String.format(Locale.ROOT, "%.2f GB", bytes / (1024.0 * 1024.0 * 1024.0));
        }
    }

    /** Immutable matching request; device codec set must be non-empty. */
    public static final class Request {
        public final String bvid;
        public final long cid;
        public final String targetQualityId;
        public final List<String> preferredCodecs;
        public final Set<String> deviceSupportedVideoCodecs;
        public final boolean allowQualityFallback;
        public final String audioCodecPreferred;

        public Request(String bvid, long cid, String targetQualityId,
                       List<String> preferredCodecs, Set<String> deviceSupportedVideoCodecs,
                       String audioCodecPreferred) {
            this(bvid, cid, targetQualityId, preferredCodecs, deviceSupportedVideoCodecs,
                    false, audioCodecPreferred);
        }

        public Request(String bvid, long cid, String targetQualityId,
                       List<String> preferredCodecs, Set<String> deviceSupportedVideoCodecs,
                       boolean allowQualityFallback, String audioCodecPreferred) {
            this.bvid = requireText(bvid, "bvid 必填");
            if (cid <= 0L) throw new IllegalArgumentException("cid 必须 > 0");
            this.cid = cid;
            this.targetQualityId = requireText(targetQualityId, "targetQualityId 必填");
            this.preferredCodecs = copyCanonicalCodecs(preferredCodecs);
            this.deviceSupportedVideoCodecs = copyCanonicalCodecSet(deviceSupportedVideoCodecs);
            if (this.deviceSupportedVideoCodecs.isEmpty()) {
                throw new IllegalArgumentException("deviceSupportedVideoCodecs 不能为空");
            }
            this.allowQualityFallback = allowQualityFallback;
            String pref = normalize(audioCodecPreferred);
            this.audioCodecPreferred = pref == null ? null : pref.toLowerCase(Locale.ROOT);
        }

        public String bvid() {
            return bvid;
        }

        public long cid() {
            return cid;
        }

        public String targetQualityId() {
            return targetQualityId;
        }

        public List<String> preferredCodecs() {
            return preferredCodecs;
        }

        public Set<String> deviceSupportedVideoCodecs() {
            return deviceSupportedVideoCodecs;
        }

        public boolean allowQualityFallback() {
            return allowQualityFallback;
        }

        public String audioCodecPreferred() {
            return audioCodecPreferred;
        }
    }

    /** Result of pure pairing validation. */
    public static final class PairValidation {
        public final boolean valid;
        public final String error;
        public final List<String> errors;
        public final List<String> warnings;

        PairValidation(boolean valid, String error, List<String> errors, List<String> warnings) {
            this.valid = valid;
            this.error = error;
            this.errors = Collections.unmodifiableList(new ArrayList<>(errors));
            this.warnings = Collections.unmodifiableList(new ArrayList<>(warnings));
        }

        public boolean valid() {
            return valid;
        }

        public String error() {
            return error;
        }

        public List<String> errors() {
            return errors;
        }

        public List<String> warnings() {
            return warnings;
        }
    }

    /** Immutable matched pair (video-only/audio-only may have one side null). */
    public static final class Pair {
        public final Candidate video;
        public final Candidate audio;
        public final String planToken;
        public final boolean qualityFallbackUsed;
        public final List<String> messages;

        public Pair(Candidate video, Candidate audio, boolean qualityFallbackUsed,
                    List<String> messages) {
            if (video == null && audio == null) {
                throw new IllegalArgumentException("video 与 audio 不能同时为空");
            }
            if (video != null && video.kind != Kind.VIDEO) {
                throw new IllegalArgumentException("video 必须是 VIDEO 轨道");
            }
            if (audio != null && audio.kind != Kind.AUDIO) {
                throw new IllegalArgumentException("audio 必须是 AUDIO 轨道");
            }
            if (video != null && audio != null) {
                PairValidation validation = validatePair(video, audio, video.bvid, video.cid);
                if (!validation.valid) throw new IllegalArgumentException(validation.error);
            }
            this.video = video;
            this.audio = audio;
            this.qualityFallbackUsed = qualityFallbackUsed;
            this.messages = copyMessages(messages);
            this.planToken = computePlanToken(video, audio);
        }

        public Candidate video() {
            return video;
        }

        public Candidate audio() {
            return audio;
        }

        public String planToken() {
            return planToken;
        }

        public boolean qualityFallbackUsed() {
            return qualityFallbackUsed;
        }

        public List<String> messages() {
            return messages;
        }
    }

    /** Match outcome including ordered available quality ids for UI hints. */
    public static final class MatchResult {
        public final boolean success;
        public final Pair pairOrNull;
        public final List<String> errors;
        public final List<String> messages;
        public final List<String> availableVideoQualities;

        MatchResult(boolean success, Pair pairOrNull, List<String> errors, List<String> messages,
                    List<String> availableVideoQualities) {
            this.success = success;
            this.pairOrNull = pairOrNull;
            this.errors = Collections.unmodifiableList(new ArrayList<>(errors));
            this.messages = Collections.unmodifiableList(new ArrayList<>(messages));
            this.availableVideoQualities = Collections.unmodifiableList(
                    new ArrayList<>(availableVideoQualities));
        }

        public boolean success() {
            return success;
        }

        public Pair pairOrNull() {
            return pairOrNull;
        }

        public List<String> errors() {
            return errors;
        }

        public List<String> messages() {
            return messages;
        }

        public List<String> availableVideoQualities() {
            return availableVideoQualities;
        }
    }

    /** Static pairing validation: same bvid/cid/kind and duration difference bounds. */
    public static PairValidation validatePair(Candidate video, Candidate audio,
                                              String expectedBvid, long expectedCid) {
        String wantedBvid = normalize(expectedBvid);
        if (wantedBvid == null || expectedCid <= 0L) {
            return invalid("期望的作品/分集无效");
        }
        if (video == null) return invalid("视频轨缺失");
        if (video.kind != Kind.VIDEO) return invalid("轨道类型错误：视频轨位置不是 VIDEO");
        if (!video.bvid.equals(wantedBvid)) return invalid("跨作品轨道：视频 bvid 与期望不一致，拒绝配对");
        if (video.cid != expectedCid) return invalid("跨分集轨道：视频 cid 与期望不一致，拒绝配对");
        List<String> warnings = new ArrayList<>();
        if (audio != null) {
            if (audio.kind != Kind.AUDIO) return invalid("轨道类型错误：音频轨位置不是 AUDIO");
            if (!audio.bvid.equals(wantedBvid)) return invalid("跨作品音轨：audio.bvid 与期望不一致，拒绝配对");
            if (audio.cid != expectedCid) return invalid("跨分集音轨：audio.cid 与期望不一致，拒绝配对");
            if (video.durationMs >= 0L && audio.durationMs >= 0L) {
                long diff = Math.abs(video.durationMs - audio.durationMs);
                if (diff > 2000L) {
                    return invalid("音画时长差 " + diff + "ms（" + seconds(diff)
                            + "s），超过 2000ms 上限，拒绝配对（疑似错轨/错拼）");
                }
                if (diff > 300L) {
                    warnings.add("音画时长差 " + diff + "ms（" + seconds(diff)
                            + "s），超过 300ms 提醒阈值（≤2000ms 允许）");
                }
            }
        }
        return new PairValidation(true, null, Collections.emptyList(), warnings);
    }

    /** Standard Bilibili qn labels (consistent with existing media quality labels). */
    public static String qualityLabel(String qualityId) {
        String id = qualityId == null ? "" : qualityId.trim();
        switch (id) {
            case "120": return "4K";
            case "116": return "1080P60";
            case "112": return "1080P+";
            case "80": return "1080P";
            case "74": return "720P60";
            case "64": return "720P";
            case "32": return "480P";
            case "16": return "360P";
            case "6": return "240P";
            default: return id.isEmpty() ? "未知画质" : "画质" + id;
        }
    }

    /** Canonical codec family used for matching (e.g. avc1->h264, mp4a/m4a->aac). */
    public static String codecFamily(String codec) {
        String value = codec == null ? "" : codec.trim().toLowerCase(Locale.ROOT);
        if (value.startsWith("avc1") || value.equals("avc") || value.equals("h264")) return "h264";
        if (value.startsWith("hev1") || value.startsWith("hvc1")
                || value.equals("h265") || value.equals("hevc")) return "hevc";
        if (value.startsWith("av01") || value.equals("av1")) return "av1";
        if (value.startsWith("mp4a") || value.equals("m4a") || value.equals("aac")) return "aac";
        if (value.equals("flac")) return "flac";
        if (value.startsWith("opus")) return "opus";
        return value;
    }

    /** Stable 32-char SHA-256 prefix over bvid+cid+quality/codec/fingerprint of both tracks. */
    public static String computePlanToken(Candidate video, Candidate audio) {
        if (video == null && audio == null) throw new IllegalArgumentException("缺少轨道");
        Candidate base = video != null ? video : audio;
        String canonical = "v1|" + base.bvid + "|" + base.cid + "|"
                + (video == null ? "-" : video.qualityId + "|" + video.codec + "|" + video.baseUrlFingerprint)
                + "||"
                + (audio == null ? "-" : audio.qualityId + "|" + audio.codec + "|" + audio.baseUrlFingerprint);
        return sha256Hex(canonical).substring(0, 32);
    }

    public static MatchResult matchVideoAudio(List<Candidate> pool, Request req) {
        return matchVideoAudio(pool, req, true);
    }

    public static MatchResult matchVideoAudio(List<Candidate> pool, Request req, boolean requireAudio) {
        List<String> messages = new ArrayList<>();
        if (req == null) return failure("配对请求为空", messages, Collections.emptyList());
        List<Candidate> all = pool == null ? Collections.emptyList() : pool;
        int ignoredCross = 0;
        List<Candidate> videoSame = new ArrayList<>();
        List<Candidate> audioSame = new ArrayList<>();
        for (Candidate c : all) {
            if (c == null) continue;
            if (!c.bvid.equals(req.bvid) || c.cid != req.cid) {
                ignoredCross++;
                continue;
            }
            if (c.kind == Kind.VIDEO) videoSame.add(c);
            else if (c.kind == Kind.AUDIO) audioSame.add(c);
        }
        if (ignoredCross > 0) messages.add("已忽略 " + ignoredCross + " 个跨作品/跨分集候选");

        List<Candidate> supportedVideos = new ArrayList<>();
        for (Candidate c : videoSame) {
            if (req.deviceSupportedVideoCodecs.contains(codecFamily(c.codec))) supportedVideos.add(c);
        }
        List<String> qualities = sortedQualities(supportedVideos);
        List<Candidate> targetGroup = new ArrayList<>();
        for (Candidate c : supportedVideos) {
            if (c.qualityId.equals(req.targetQualityId)) targetGroup.add(c);
        }
        boolean targetHadUnsupported = false;
        if (targetGroup.isEmpty()) {
            for (Candidate c : videoSame) {
                if (c.qualityId.equals(req.targetQualityId)) {
                    targetHadUnsupported = true;
                    break;
                }
            }
            if (!req.allowQualityFallback) {
                String error = "指定画质不可用且未开启降级，拒绝静默降档"
                        + (targetHadUnsupported ? "（目标画质仅含设备不支持的编码）" : "")
                        + "；可用档位：" + (qualities.isEmpty() ? "无" : String.join(",", qualities));
                return failure(error, messages, qualities);
            }
            Map<String, List<Candidate>> groups = new LinkedHashMap<>();
            for (Candidate c : supportedVideos) {
                List<Candidate> group = groups.get(c.qualityId);
                if (group == null) {
                    group = new ArrayList<>();
                    groups.put(c.qualityId, group);
                }
                group.add(c);
            }
            if (groups.isEmpty()) {
                return failure("没有可用的视频轨（同作品同分集且编码受设备支持）", messages, qualities);
            }
            Long targetQn = parseLong(req.targetQualityId);
            String chosenQuality = null;
            if (targetQn != null) {
                Long bestLower = null;
                String bestLowerId = null;
                Long bestHigher = null;
                String bestHigherId = null;
                for (String qid : groups.keySet()) {
                    Long q = parseLong(qid);
                    if (q == null) continue;
                    if (q <= targetQn && (bestLower == null || q > bestLower)) {
                        bestLower = q;
                        bestLowerId = qid;
                    }
                    if (q > targetQn && (bestHigher == null || q < bestHigher)) {
                        bestHigher = q;
                        bestHigherId = qid;
                    }
                }
                chosenQuality = bestLowerId != null ? bestLowerId : bestHigherId;
            }
            if (chosenQuality == null) chosenQuality = qualities.isEmpty() ? null : qualities.get(0);
            if (chosenQuality == null || !groups.containsKey(chosenQuality)) {
                return failure("没有可用的视频轨（同作品同分集且编码受设备支持）", messages, qualities);
            }
            targetGroup = groups.get(chosenQuality);
            messages.add((targetHadUnsupported ? "指定画质无设备支持编码" : "未找到指定画质")
                    + "，已按显式允许降级到 " + qualityLabel(chosenQuality)
                    + "（" + chosenQuality + "）");
        }
        boolean qualityFallbackUsed = !containsQuality(supportedVideos, req.targetQualityId);
        Candidate video = selectBestVideo(targetGroup, req.preferredCodecs);
        if (video == null) return failure("选中的视频档位没有设备支持编码", messages, qualities);
        String videoFamily = codecFamily(video.codec);
        if (req.preferredCodecs.isEmpty()) {
            messages.add("未指定视频编码偏好，默认按 h264/hevc/av1 优先选择：" + video.codec);
        } else if (req.preferredCodecs.contains(videoFamily)) {
            messages.add("编码偏好匹配：" + videoFamily);
        } else {
            messages.add("未命中编码偏好，回退到设备支持编码：" + video.codec);
        }

        Candidate audio = null;
        String audioFailure = null;
        if (!audioSame.isEmpty()) {
            List<Candidate> rankedAudio = rankAudio(audioSame, req.audioCodecPreferred);
            String lastDurationError = null;
            for (Candidate candidate : rankedAudio) {
                PairValidation validation = validatePair(video, candidate, req.bvid, req.cid);
                if (validation.valid) {
                    audio = candidate;
                    messages.addAll(validation.warnings);
                    break;
                }
                if (lastDurationError == null) lastDurationError = validation.error;
            }
            if (audio == null) {
                audioFailure = lastDurationError != null
                        ? lastDurationError
                        : noCompatibleAudioReason(req, audioSame);
            }
        } else {
            audioFailure = noCompatibleAudioReason(req, audioSame);
        }
        if (audio != null) {
            messages.add(audioMessage(req.audioCodecPreferred, audio));
        }
        if (audio == null) {
            if (requireAudio) {
                return failure(audioFailure == null ? "没有可用音频轨" : audioFailure,
                        messages, qualities);
            }
            messages.add("仅视频轨无配对音轨");
            if (audioFailure != null) messages.add("音频轨未配对：" + audioFailure);
        }
        Pair pair = new Pair(video, audio, qualityFallbackUsed, messages);
        return new MatchResult(true, pair, Collections.emptyList(), messages, qualities);
    }

    public static MatchResult matchAudioOnly(List<Candidate> pool, Request req) {
        List<String> messages = new ArrayList<>();
        if (req == null) return failure("配对请求为空", messages, Collections.emptyList());
        List<Candidate> all = pool == null ? Collections.emptyList() : pool;
        int ignoredCross = 0;
        List<Candidate> audioSame = new ArrayList<>();
        List<Candidate> supportedVideos = new ArrayList<>();
        for (Candidate c : all) {
            if (c == null) continue;
            if (!c.bvid.equals(req.bvid) || c.cid != req.cid) {
                ignoredCross++;
                continue;
            }
            if (c.kind == Kind.AUDIO) audioSame.add(c);
            else if (c.kind == Kind.VIDEO
                    && req.deviceSupportedVideoCodecs.contains(codecFamily(c.codec))) {
                supportedVideos.add(c);
            }
        }
        if (ignoredCross > 0) messages.add("已忽略 " + ignoredCross + " 个跨作品/跨分集候选");
        List<String> qualities = sortedQualities(supportedVideos);
        List<Candidate> ranked = rankAudio(audioSame, req.audioCodecPreferred);
        if (ranked.isEmpty()) {
            return failure(noCompatibleAudioReason(req, audioSame), messages, qualities);
        }
        Candidate audio = ranked.get(0);
        messages.add(audioMessage(req.audioCodecPreferred, audio));
        Pair pair = new Pair(null, audio, false, messages);
        return new MatchResult(true, pair, Collections.emptyList(), messages, qualities);
    }

    private static boolean containsQuality(List<Candidate> candidates, String qualityId) {
        for (Candidate c : candidates) if (c.qualityId.equals(qualityId)) return true;
        return false;
    }

    private static Candidate selectBestVideo(List<Candidate> group, List<String> preferred) {
        if (group.isEmpty()) return null;
        List<Candidate> sorted = new ArrayList<>(group);
        sorted.sort((a, b) -> {
            int c = Integer.compare(codecRank(a.codec, preferred), codecRank(b.codec, preferred));
            if (c != 0) return c;
            c = Long.compare(b.bandwidth, a.bandwidth);
            if (c != 0) return c;
            c = compareEstimated(a.estimatedBytes, b.estimatedBytes);
            if (c != 0) return c;
            return a.codec.compareTo(b.codec);
        });
        return sorted.get(0);
    }

    private static int codecRank(String codec, List<String> preferred) {
        String family = codecFamily(codec);
        if (!preferred.isEmpty()) {
            int index = preferred.indexOf(family);
            if (index >= 0) return index;
            return preferred.size() + defaultCodecRank(family);
        }
        return defaultCodecRank(family);
    }

    private static int defaultCodecRank(String family) {
        if ("h264".equals(family)) return 0;
        if ("hevc".equals(family)) return 1;
        if ("av1".equals(family)) return 2;
        return 3;
    }

    private static List<Candidate> rankAudio(List<Candidate> candidates, String preferred) {
        List<Candidate> exact = new ArrayList<>();
        List<Candidate> compatible = new ArrayList<>();
        String pref = normalize(preferred);
        if (pref == null) {
            List<Candidate> all = new ArrayList<>(candidates);
            all.sort(BiliDashPairPlan::compareAudioQuality);
            return all;
        }
        String lowerPref = pref.toLowerCase(Locale.ROOT);
        for (Candidate c : candidates) {
            if (c.codec.equals(lowerPref)) {
                exact.add(c);
            } else if ("aac".equals(codecFamily(c.codec))) {
                compatible.add(c);
            }
        }
        exact.sort(BiliDashPairPlan::compareAudioQuality);
        compatible.sort(BiliDashPairPlan::compareAudioQuality);
        List<Candidate> ranked = new ArrayList<>(exact);
        ranked.addAll(compatible);
        return ranked;
    }

    private static int compareAudioQuality(Candidate a, Candidate b) {
        int c = Long.compare(b.bandwidth, a.bandwidth);
        if (c != 0) return c;
        c = compareEstimated(a.estimatedBytes, b.estimatedBytes);
        if (c != 0) return c;
        return a.codec.compareTo(b.codec);
    }

    private static String audioMessage(String preferred, Candidate audio) {
        String pref = normalize(preferred);
        if (pref == null) {
            return "未指定音频编码偏好，按最高码率选择：" + audio.codec;
        }
        String lowerPref = pref.toLowerCase(Locale.ROOT);
        if (audio.codec.equals(lowerPref)) {
            return "音频编码偏好匹配：" + lowerPref;
        }
        return "音频偏好 " + lowerPref + " 未命中，使用 MP4 兼容编码：" + audio.codec;
    }

    private static String noCompatibleAudioReason(Request req, List<Candidate> audioSame) {
        LinkedHashSet<String> observed = new LinkedHashSet<>();
        for (Candidate c : audioSame) observed.add(c.codec);
        String pref = req.audioCodecPreferred;
        if (pref == null) return audioSame.isEmpty() ? "没有可用音频轨" : "没有可用音频轨";
        if ("aac".equals(codecFamily(pref))) {
            return "没有与 MP4 兼容的音频轨（偏好 " + pref
                    + "，仅接受 aac/mp4a/m4a，已忽略不兼容编码："
                    + (observed.isEmpty() ? "无" : String.join(",", observed)) + "）";
        }
        return "未找到偏好音频编码 " + pref
                + "，且没有与 MP4 兼容的 aac/mp4a/m4a 音频轨（已忽略编码："
                + (observed.isEmpty() ? "无" : String.join(",", observed)) + "）";
    }

    private static List<String> sortedQualities(List<Candidate> supportedVideos) {
        LinkedHashSet<String> distinct = new LinkedHashSet<>();
        for (Candidate c : supportedVideos) distinct.add(c.qualityId);
        List<String> out = new ArrayList<>(distinct);
        out.sort((a, b) -> {
            Long qa = parseLong(a);
            Long qb = parseLong(b);
            if (qa != null && qb != null) {
                int c = Long.compare(qb, qa);
                if (c != 0) return c;
            } else if (qa != null) {
                return -1;
            } else if (qb != null) {
                return 1;
            }
            return a.compareTo(b);
        });
        return out;
    }

    private static int compareEstimated(Long a, Long b) {
        boolean aKnown = a != null && a > 0L;
        boolean bKnown = b != null && b > 0L;
        if (aKnown && bKnown) return Long.compare(a, b);
        if (aKnown) return -1;
        if (bKnown) return 1;
        return 0;
    }

    private static MatchResult failure(String error, List<String> messages, List<String> qualities) {
        List<String> errors = new ArrayList<>();
        errors.add(error == null || error.trim().isEmpty() ? "配对失败" : error);
        return new MatchResult(false, null, errors, messages, qualities);
    }

    private static PairValidation invalid(String error) {
        List<String> errors = new ArrayList<>();
        errors.add(error);
        return new PairValidation(false, error, errors, Collections.emptyList());
    }

    private static Long parseLong(String value) {
        if (value == null) return null;
        try {
            return Long.parseLong(value.trim());
        } catch (NumberFormatException invalid) {
            return null;
        }
    }

    private static String seconds(long millis) {
        return String.format(Locale.ROOT, "%.1f", millis / 1000.0);
    }

    private static String requireText(String value, String message) {
        String text = normalize(value);
        if (text == null) throw new IllegalArgumentException(message);
        return text;
    }

    private static String normalize(String value) {
        if (value == null) return null;
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }

    private static List<String> copyCanonicalCodecs(List<String> source) {
        if (source == null || source.isEmpty()) return Collections.emptyList();
        LinkedHashSet<String> unique = new LinkedHashSet<>();
        for (String codec : source) {
            String normalized = normalize(codec);
            if (normalized != null) unique.add(codecFamily(normalized));
        }
        return Collections.unmodifiableList(new ArrayList<>(unique));
    }

    private static Set<String> copyCanonicalCodecSet(Set<String> source) {
        if (source == null || source.isEmpty()) return Collections.emptySet();
        LinkedHashSet<String> unique = new LinkedHashSet<>();
        for (String codec : source) {
            String normalized = normalize(codec);
            if (normalized != null) unique.add(codecFamily(normalized));
        }
        return Collections.unmodifiableSet(unique);
    }

    private static List<String> copyMessages(List<String> source) {
        if (source == null || source.isEmpty()) return Collections.emptyList();
        return Collections.unmodifiableList(new ArrayList<>(source));
    }

    private static String sha256Hex(String value) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256")
                    .digest(value.getBytes(StandardCharsets.UTF_8));
            StringBuilder out = new StringBuilder(64);
            for (byte b : digest) out.append(String.format(Locale.ROOT, "%02x", b & 0xff));
            return out.toString();
        } catch (NoSuchAlgorithmException impossible) {
            throw new AssertionError(impossible);
        }
    }
}
