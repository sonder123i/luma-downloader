package app.link.mobile;

import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.concurrent.atomic.AtomicLong;

/**
 * Pure-JDK per-episode track planning for Bilibili.
 *
 * <p>Visible tiers, actually downloadable tiers and device-processable tracks are
 * kept separate. A unified quality never silently falls back: mismatches must be
 * resolved per episode by an explicit override or an explicit skip.</p>
 */
public final class BiliTrackPlan {
    public static final String DEFAULT_LOGIN_SESSION_TAG = "anonymous";
    private static final AtomicLong PLAN_TOKEN_SEQ = new AtomicLong();
    private static final AtomicLong CONTEXT_TOKEN_SEQ = new AtomicLong();

    private BiliTrackPlan() {}

    public enum QualityTier {
        /** Visible in the list, but blocked by login or membership permission. */
        VISIBLE_ONLY,
        /** Permission allows download and the device decoder supports the codec. */
        DOWNLOADABLE,
        /** Permission allows download, but this device decoder cannot handle the format. */
        DEVICE_INCOMPATIBLE
    }

    public enum Source {
        EXPLICIT_PER_EPISODE,
        INHERITED_UNIFIED,
        SKIPPED
    }

    public record Spec(String qualityId, String codec, int fps, String audioId,
                       boolean hasAudioTrack, Long estimatedBytes) {
        public Spec {
            qualityId = requireText(qualityId, "清晰度编号");
            codec = normalizeCodec(codec);
            if (fps < 0) throw new IllegalArgumentException("帧率不能为负数");
            String normalizedAudio = audioId == null ? "" : audioId.trim();
            if (normalizedAudio.equalsIgnoreCase("none")) normalizedAudio = "none";
            if (hasAudioTrack) {
                if (normalizedAudio.isEmpty() || normalizedAudio.equals("none"))
                    throw new IllegalArgumentException("有音轨时必须提供有效音轨编号");
            } else if (!normalizedAudio.isEmpty() && !normalizedAudio.equals("none")) {
                throw new IllegalArgumentException("无音轨标记与音轨编号不一致");
            }
            audioId = normalizedAudio;
            if (estimatedBytes != null && estimatedBytes <= 0L) estimatedBytes = null;
        }

        public String displaySize() {
            if (estimatedBytes == null) return "待定";
            long bytes = estimatedBytes;
            if (bytes < 1024L) return bytes + " B";
            double value = bytes;
            String[] units = {"KB", "MB", "GB", "TB"};
            int unit = 0;
            value /= 1024.0;
            while (value >= 1024.0 && unit < units.length - 1) {
                value /= 1024.0;
                unit++;
            }
            return String.format(Locale.ROOT, "%.2f %s", value, units[unit]);
        }

        public String fpsLabel() {
            return fps == 0 ? "未知帧率" : fps + " fps";
        }

        public String audioLabel() {
            if (hasAudioTrack) return "音轨 " + audioId;
            if ("none".equals(audioId)) return "无音轨（仅视频）";
            return "未提供音轨信息";
        }
    }

    public record TierCounts(int visible, int downloadable, int deviceProcessable) {
        public TierCounts {
            if (visible < 0 || downloadable < 0 || deviceProcessable < 0)
                throw new IllegalArgumentException("档位计数不能为负数");
        }

        public String label() {
            return "可见 " + visible + " / 可下载 " + downloadable + " / 设备可处理 " + deviceProcessable;
        }
    }

    public record TrackOption(Spec spec, boolean requiresLogin, boolean requiresVip,
                              boolean codecAllowedForDevice) {
        public TrackOption {
            if (spec == null) throw new IllegalArgumentException("轨道规格不能为空");
        }

        public TrackOption(Spec spec) {
            this(spec, false, false, true);
        }

        public static TrackOption free(Spec spec) {
            return new TrackOption(spec, false, false, true);
        }

        public static TrackOption loginOnly(Spec spec) {
            return new TrackOption(spec, true, false, true);
        }

        public static TrackOption vipOnly(Spec spec) {
            return new TrackOption(spec, true, true, true);
        }

        public static TrackOption deviceUnsupported(Spec spec) {
            return new TrackOption(spec, false, false, false);
        }

        public QualityTier tier(boolean loggedIn, boolean vipAllowed) {
            boolean denied = (requiresLogin && !loggedIn) || (requiresVip && !vipAllowed);
            if (denied) return QualityTier.VISIBLE_ONLY;
            if (!codecAllowedForDevice) return QualityTier.DEVICE_INCOMPATIBLE;
            return QualityTier.DOWNLOADABLE;
        }

        public boolean downloadable(boolean loggedIn, boolean vipAllowed) {
            return tier(loggedIn, vipAllowed) == QualityTier.DOWNLOADABLE;
        }
    }

    public record EpisodeAvailability(String episodeKey, String title, List<TrackOption> tracks,
                                      boolean loggedIn, boolean vipAllowed) {
        public EpisodeAvailability {
            episodeKey = requireText(episodeKey, "分集标识");
            title = title == null ? "" : title;
            if (tracks == null) throw new IllegalArgumentException("轨道列表不能为空");
            List<TrackOption> copy = new ArrayList<>();
            for (TrackOption track : tracks) {
                if (track == null) throw new IllegalArgumentException("轨道项不能为空");
                copy.add(track);
            }
            tracks = Collections.unmodifiableList(copy);
        }

        public List<TrackOption> downloadableTracks() {
            List<TrackOption> out = new ArrayList<>();
            for (TrackOption track : tracks)
                if (track.downloadable(loggedIn, vipAllowed)) out.add(track);
            return Collections.unmodifiableList(out);
        }

        public TierCounts tierCounts() {
            int visible = tracks.size();
            int downloadable = 0;
            int deviceProcessable = 0;
            for (TrackOption track : tracks) {
                if (track.codecAllowedForDevice()) deviceProcessable++;
                if (track.downloadable(loggedIn, vipAllowed)) downloadable++;
            }
            return new TierCounts(visible, downloadable, deviceProcessable);
        }
    }

    public record EpisodeChoice(String episodeKey, String title, Spec spec, Source source,
                                boolean confirmed) {
        public EpisodeChoice {
            episodeKey = requireText(episodeKey, "分集标识");
            title = title == null ? "" : title;
            if (spec == null) throw new IllegalArgumentException("分集轨道规格不能为空");
            if (source == null) throw new IllegalArgumentException("分集来源不能为空");
            if (source == Source.SKIPPED) confirmed = false;
        }
    }

    public record Mismatch(String episodeKey, String title, Spec expected, List<Spec> candidates,
                           Spec closest, String reason) {
        public Mismatch {
            episodeKey = requireText(episodeKey, "分集标识");
            title = title == null ? "" : title;
            if (expected == null) throw new IllegalArgumentException("期望规格不能为空");
            if (candidates == null) throw new IllegalArgumentException("候选规格不能为空");
            List<Spec> copy = new ArrayList<>();
            for (Spec spec : candidates) {
                if (spec == null) throw new IllegalArgumentException("候选规格不能为空");
                copy.add(spec);
            }
            candidates = Collections.unmodifiableList(copy);
            if (closest != null && !candidates.contains(closest))
                throw new IllegalArgumentException("最接近规格必须来自候选列表");
            reason = reason == null ? "" : reason;
        }

        public String describe() {
            return episodeKey + "：" + reason;
        }
    }

    public record MismatchReport(Plan plan, List<Mismatch> mismatches,
                                 boolean needsExplicitResolution) {
        public MismatchReport {
            if (plan == null) throw new IllegalArgumentException("计划不能为空");
            if (mismatches == null) throw new IllegalArgumentException("不匹配列表不能为空");
            mismatches = Collections.unmodifiableList(new ArrayList<>(mismatches));
            needsExplicitResolution = !mismatches.isEmpty();
        }
    }

    public record DownloadDiff(String episodeKey, Spec expected, Spec actual, String reason) {
        public DownloadDiff {
            episodeKey = episodeKey == null ? "" : episodeKey;
            reason = reason == null ? "" : reason;
        }
    }

    public record ModeSwitchResult(String mode, String qualityId, String codec,
                                   boolean restoredOriginal, String reason) {}

    public record RefreshResult(boolean retained, boolean invalidated, String message,
                                Plan plan, Mismatch mismatch) {}

    public record AuthChangeResult(boolean changed, Plan plan, List<String> invalidatedEpisodes,
                                   String message) {
        public AuthChangeResult {
            invalidatedEpisodes = invalidatedEpisodes == null
                    ? Collections.emptyList()
                    : Collections.unmodifiableList(new ArrayList<>(invalidatedEpisodes));
            message = message == null ? "" : message;
        }
    }

    // ---------------------------------------------------------------------
    // Pure helpers
    // ---------------------------------------------------------------------

    private static String requireText(String value, String label) {
        if (value == null || value.trim().isEmpty())
            throw new IllegalArgumentException(label + "不能为空");
        return value.trim();
    }

    private static String normalizeCodec(String codec) {
        return requireText(codec, "编码").toLowerCase(Locale.ROOT);
    }

    private static String normalizeTargetCodec(String codec) {
        if (codec == null) return null;
        String trimmed = codec.trim();
        return trimmed.isEmpty() ? null : trimmed.toLowerCase(Locale.ROOT);
    }

    private static String normalizeTag(String tag) {
        if (tag == null || tag.trim().isEmpty()) return DEFAULT_LOGIN_SESSION_TAG;
        return tag.trim();
    }

    private static String nextToken() {
        return "plan-" + PLAN_TOKEN_SEQ.incrementAndGet();
    }

    private static String nextContextToken() {
        return "ctx-" + CONTEXT_TOKEN_SEQ.incrementAndGet();
    }

    public static String qualityLabel(String qualityId) {
        String id = requireText(qualityId, "清晰度编号");
        if ("16".equals(id)) return "360P";
        if ("32".equals(id)) return "480P";
        if ("64".equals(id)) return "720P";
        if ("80".equals(id)) return "1080P";
        if ("112".equals(id)) return "1080P+";
        if ("116".equals(id)) return "1080P60";
        if ("120".equals(id)) return "4K";
        if ("125".equals(id)) return "HDR";
        if ("126".equals(id)) return "杜比视界";
        if ("127".equals(id)) return "8K";
        return id;
    }

    private static Integer parseQn(String qualityId) {
        try {
            return Integer.valueOf(Integer.parseInt(qualityId));
        } catch (NumberFormatException ignored) {
            return null;
        }
    }

    private static boolean requiresVipQuality(String qualityId, int width, int height) {
        Integer qn = parseQn(qualityId);
        if (qn != null) return qn >= 112;
        String upper = qualityId.toUpperCase(Locale.ROOT);
        if (upper.contains("VIP") || upper.contains("会员") || upper.contains("4K")
                || upper.contains("8K") || upper.contains("HDR") || upper.contains("DOLBY")
                || upper.contains("杜比") || upper.contains("1080P+") || upper.contains("1080P60"))
            return true;
        return height >= 1440 || width >= 2560;
    }

    private static boolean requiresLoginQuality(String qualityId, int width, int height) {
        Integer qn = parseQn(qualityId);
        if (qn != null) return qn >= 64;
        String upper = qualityId.toUpperCase(Locale.ROOT);
        if (upper.contains("720P") || upper.contains("1080P") || upper.contains("4K")
                || upper.contains("8K") || upper.contains("HDR") || upper.contains("VIP"))
            return true;
        return height >= 720 || width >= 1280;
    }

    /**
     * Classify one quality/format using Bilibili qn rules and the explicit device
     * codec capability. Locked visibility takes precedence over device support:
     * an unavailable quality cannot be downloaded even if the codec is supported.
     */
    public static QualityTier classifyTier(String qualityId, String codec, int width, int height,
                                           boolean loggedIn, boolean vipAllowed,
                                           boolean codecAllowedForDevice) {
        String id = requireText(qualityId, "清晰度编号");
        normalizeCodec(codec);
        boolean vip = requiresVipQuality(id, width, height);
        boolean login = vip || requiresLoginQuality(id, width, height);
        if ((login && !loggedIn) || (vip && !vipAllowed)) return QualityTier.VISIBLE_ONLY;
        if (!codecAllowedForDevice) return QualityTier.DEVICE_INCOMPATIBLE;
        return QualityTier.DOWNLOADABLE;
    }

    private static int compareQuality(String a, String b) {
        Integer qa = parseQn(a);
        Integer qb = parseQn(b);
        if (qa != null && qb != null) return Integer.compare(qa, qb);
        if (qa != null) return 1;
        if (qb != null) return -1;
        return a.compareToIgnoreCase(b);
    }

    private static int codecPreference(String codec) {
        if ("h264".equals(codec)) return 4;
        if ("hevc".equals(codec) || "h265".equals(codec)) return 3;
        if ("av1".equals(codec)) return 2;
        return 1;
    }

    private static long audioRank(String audioId) {
        if (audioId == null || audioId.isEmpty() || "none".equals(audioId)) return -1L;
        try {
            return Long.parseLong(audioId);
        } catch (NumberFormatException ignored) {
            return 0L;
        }
    }

    /** Positive when {@code a} is a better candidate than {@code b}. */
    private static int compareTrackOption(TrackOption a, TrackOption b, String preferredCodec) {
        int c = compareQuality(a.spec().qualityId(), b.spec().qualityId());
        if (c != 0) return c;
        c = Integer.compare(a.spec().fps(), b.spec().fps());
        if (c != 0) return c;
        int ca = codecPreference(a.spec().codec());
        int cb = codecPreference(b.spec().codec());
        if (preferredCodec != null) {
            if (a.spec().codec().equals(preferredCodec)) ca += 20;
            if (b.spec().codec().equals(preferredCodec)) cb += 20;
        }
        c = Integer.compare(ca, cb);
        if (c != 0) return c;
        c = Boolean.compare(a.spec().hasAudioTrack(), b.spec().hasAudioTrack());
        if (c != 0) return c;
        c = Long.compare(audioRank(a.spec().audioId()), audioRank(b.spec().audioId()));
        if (c != 0) return c;
        long sa = a.spec().estimatedBytes() == null ? -1L : a.spec().estimatedBytes();
        long sb = b.spec().estimatedBytes() == null ? -1L : b.spec().estimatedBytes();
        c = Long.compare(sa, sb);
        if (c != 0) return c;
        return b.spec().toString().compareTo(a.spec().toString());
    }

    private static TrackOption bestDownloadableTrack(EpisodeAvailability availability,
                                                     String preferredCodec) {
        TrackOption best = null;
        for (TrackOption track : availability.tracks()) {
            if (!track.downloadable(availability.loggedIn(), availability.vipAllowed())) continue;
            if (best == null || compareTrackOption(track, best, preferredCodec) > 0) best = track;
        }
        return best;
    }

    private static TrackOption findDownloadableTrack(EpisodeAvailability availability,
                                                     String qualityId, String codecOrNull) {
        String codec = normalizeTargetCodec(codecOrNull);
        TrackOption best = null;
        for (TrackOption track : availability.tracks()) {
            if (!track.downloadable(availability.loggedIn(), availability.vipAllowed())) continue;
            if (!track.spec().qualityId().equals(qualityId)) continue;
            if (codec != null && !track.spec().codec().equals(codec)) continue;
            if (best == null || compareTrackOption(track, best, codec) > 0) best = track;
        }
        return best;
    }

    private static TrackOption findDownloadableExact(EpisodeAvailability availability, Spec spec) {
        for (TrackOption track : availability.tracks()) {
            if (track.spec().equals(spec)
                    && track.tier(availability.loggedIn(), availability.vipAllowed())
                    == QualityTier.DOWNLOADABLE)
                return track;
        }
        return null;
    }

    private static List<TrackOption> sortedDownloadable(EpisodeAvailability availability,
                                                        String preferredCodec) {
        List<TrackOption> options = new ArrayList<>();
        for (TrackOption track : availability.tracks())
            if (track.downloadable(availability.loggedIn(), availability.vipAllowed())) options.add(track);
        // Insertion sort keeps this deterministic without relying on comparator contracts.
        for (int i = 1; i < options.size(); i++) {
            TrackOption current = options.get(i);
            int j = i - 1;
            while (j >= 0 && compareTrackOption(options.get(j), current, preferredCodec) < 0) {
                options.set(j + 1, options.get(j));
                j--;
            }
            options.set(j + 1, current);
        }
        return options;
    }

    private static List<Spec> uniqueSpecs(List<TrackOption> tracks) {
        LinkedHashSet<Spec> unique = new LinkedHashSet<>();
        for (TrackOption track : tracks) unique.add(track.spec());
        return new ArrayList<>(unique);
    }

    private static String lockIssue(EpisodeAvailability availability, TrackOption track) {
        boolean needLogin = track.requiresLogin() && !availability.loggedIn();
        boolean needVip = track.requiresVip() && !availability.vipAllowed();
        if (needLogin && needVip) return "仅登录且会员可见，当前未登录且会员权限未解锁";
        if (needLogin) return "仅登录可见，当前未登录";
        if (needVip) return "仅会员可见，当前会员权限未解锁";
        return "当前权限不可下载";
    }

    private static String summarizeQualities(List<TrackOption> tracks) {
        LinkedHashSet<String> labels = new LinkedHashSet<>();
        for (TrackOption track : tracks)
            labels.add(track.spec().qualityId() + "（" + qualityLabel(track.spec().qualityId()) + "）");
        return String.join("、", labels);
    }

    private static String summarizeCodecs(List<TrackOption> tracks) {
        LinkedHashSet<String> codecs = new LinkedHashSet<>();
        for (TrackOption track : tracks) codecs.add(track.spec().codec());
        return String.join("、", codecs);
    }

    private static String mismatchReason(EpisodeAvailability availability, String targetQualityId,
                                         String targetCodec) {
        String targetLabel = targetQualityId + "（" + qualityLabel(targetQualityId) + "）";
        List<TrackOption> sameQuality = new ArrayList<>();
        for (TrackOption track : availability.tracks())
            if (track.spec().qualityId().equals(targetQualityId)) sameQuality.add(track);
        if (sameQuality.isEmpty()) {
            if (availability.tracks().isEmpty())
                return "该集没有任何可见轨道，无法匹配目标清晰度 " + targetLabel;
            return "该集没有目标清晰度 " + targetLabel + "，现有清晰度：" + summarizeQualities(availability.tracks());
        }
        List<TrackOption> matchingCodec;
        if (targetCodec != null) {
            matchingCodec = new ArrayList<>();
            for (TrackOption track : sameQuality)
                if (track.spec().codec().equals(targetCodec)) matchingCodec.add(track);
            if (matchingCodec.isEmpty()) {
                return "目标清晰度 " + targetLabel + " 没有编码 " + targetCodec
                        + "，该集仅有编码：" + summarizeCodecs(sameQuality);
            }
        } else {
            matchingCodec = sameQuality;
        }
        LinkedHashSet<String> issues = new LinkedHashSet<>();
        String specLabel = targetLabel + (targetCodec == null ? "" : "/" + targetCodec);
        for (TrackOption track : matchingCodec) {
            QualityTier tier = track.tier(availability.loggedIn(), availability.vipAllowed());
            if (tier == QualityTier.DOWNLOADABLE) continue;
            if (tier == QualityTier.VISIBLE_ONLY) {
                issues.add("目标规格 " + specLabel + " " + lockIssue(availability, track));
            } else if (tier == QualityTier.DEVICE_INCOMPATIBLE) {
                issues.add("目标规格 " + specLabel + "（编码 " + track.spec().codec() + "）设备解码器不支持");
            }
        }
        if (!issues.isEmpty()) return String.join("；", issues);
        return "目标规格 " + specLabel + " 当前不可下载";
    }

    private static Mismatch mismatchForSpec(EpisodeAvailability availability, Spec expected,
                                            String reason) {
        List<TrackOption> sorted = sortedDownloadable(availability, expected.codec());
        List<Spec> candidates = uniqueSpecs(sorted);
        Spec closest = candidates.isEmpty() ? null : candidates.get(0);
        return new Mismatch(availability.episodeKey(), availability.title(), expected,
                candidates, closest, reason);
    }

    private static Mismatch buildMismatch(EpisodeAvailability availability, String targetQualityId,
                                          String targetCodec) {
        Spec expected = new Spec(targetQualityId, targetCodec == null ? "any" : targetCodec,
                0, "", false, null);
        return mismatchForSpec(availability, expected,
                mismatchReason(availability, targetQualityId, targetCodec));
    }

    private static String describeSpec(Spec spec) {
        return spec.qualityId() + "/" + spec.codec() + "/" + spec.fpsLabel()
                + "/" + spec.audioLabel() + "/" + spec.displaySize();
    }

    private static String describeDifference(Spec expected, Spec actual) {
        List<String> parts = new ArrayList<>();
        if (!expected.qualityId().equals(actual.qualityId()))
            parts.add("清晰度不一致：确认 " + expected.qualityId() + "，实际 " + actual.qualityId());
        if (!expected.codec().equals(actual.codec()))
            parts.add("编码不一致：确认 " + expected.codec() + "，实际 " + actual.codec());
        if (expected.fps() != actual.fps())
            parts.add("帧率不一致：确认 " + expected.fpsLabel() + "，实际 " + actual.fpsLabel());
        if (expected.hasAudioTrack() != actual.hasAudioTrack()
                || !expected.audioId().equals(actual.audioId()))
            parts.add("音轨不一致：确认 " + expected.audioLabel() + "，实际 " + actual.audioLabel());
        if (!Objects.equals(expected.estimatedBytes(), actual.estimatedBytes()))
            parts.add("大小不一致：确认 " + expected.displaySize() + "，实际 " + actual.displaySize());
        if (parts.isEmpty()) parts.add("轨道规格不一致");
        return String.join("；", parts);
    }

    private static boolean isPublicFreeTrack(EpisodeAvailability availability, Spec spec) {
        if (availability == null) return false;
        for (TrackOption track : availability.tracks()) {
            if (track.spec().equals(spec) && !track.requiresLogin() && !track.requiresVip()
                    && track.codecAllowedForDevice())
                return true;
        }
        return false;
    }

    private static EpisodeAvailability publicOnlyCopy(EpisodeAvailability availability) {
        List<TrackOption> tracks = new ArrayList<>();
        for (TrackOption track : availability.tracks())
            if (!track.requiresLogin() && !track.requiresVip()) tracks.add(track);
        return new EpisodeAvailability(availability.episodeKey(), availability.title(),
                tracks, false, false);
    }

    private static EpisodeAvailability publicOnlyOrSynthetic(EpisodeAvailability cached,
                                                              EpisodeChoice choice) {
        if (cached == null)
            return new EpisodeAvailability(choice.episodeKey(), choice.title(),
                    Collections.emptyList(), false, false);
        return publicOnlyCopy(cached);
    }

    private static EpisodeAvailability emptyAvailabilityFor(EpisodeChoice choice) {
        return new EpisodeAvailability(choice.episodeKey(), choice.title(),
                Collections.emptyList(), false, false);
    }

    // ---------------------------------------------------------------------
    // Unified quality and explicit resolution
    // ---------------------------------------------------------------------

    public static MismatchReport applyUnifiedQuality(List<EpisodeAvailability> availability,
                                                     String targetQualityId,
                                                     String targetCodecOrNull) {
        return applyUnifiedQuality(availability, targetQualityId, targetCodecOrNull,
                DEFAULT_LOGIN_SESSION_TAG);
    }

    public static MismatchReport applyUnifiedQuality(List<EpisodeAvailability> availability,
                                                     String targetQualityId,
                                                     String targetCodecOrNull,
                                                     String loginSessionTag) {
        if (availability == null || availability.isEmpty())
            throw new IllegalArgumentException("没有可规划的分集轨道");
        String targetQuality = requireText(targetQualityId, "目标清晰度");
        String targetCodec = normalizeTargetCodec(targetCodecOrNull);
        String tag = normalizeTag(loginSessionTag);

        List<EpisodeChoice> choices = new ArrayList<>();
        LinkedHashMap<String, Mismatch> unresolved = new LinkedHashMap<>();
        LinkedHashMap<String, TierCounts> tiers = new LinkedHashMap<>();
        Set<String> seen = new LinkedHashSet<>();

        for (EpisodeAvailability episode : availability) {
            if (episode == null) throw new IllegalArgumentException("分集轨道不能为空");
            String key = episode.episodeKey();
            if (!seen.add(key)) throw new IllegalArgumentException("分集标识重复：" + key);
            tiers.put(key, episode.tierCounts());
            TrackOption match = findDownloadableTrack(episode, targetQuality, targetCodec);
            if (match != null) {
                choices.add(new EpisodeChoice(key, episode.title(), match.spec(),
                        Source.INHERITED_UNIFIED, true));
            } else {
                Mismatch mismatch = buildMismatch(episode, targetQuality, targetCodec);
                unresolved.put(key, mismatch);
                choices.add(new EpisodeChoice(key, episode.title(), mismatch.expected(),
                        Source.INHERITED_UNIFIED, false));
            }
        }
        Plan plan = new Plan(choices, nextToken(), tag, targetQuality, targetCodec,
                unresolved, tiers);
        return new MismatchReport(plan, plan.mismatches(), plan.needsExplicitResolution());
    }

    public static Plan resolveByOverride(Plan plan, String episodeKey, Spec chosenSpec,
                                         EpisodeAvailability availability) {
        if (plan == null) throw new IllegalArgumentException("计划不能为空");
        String key = requireText(episodeKey, "分集标识");
        if (availability == null || !availability.episodeKey().equals(key))
            throw new IllegalArgumentException("可用轨道与分集不匹配");
        if (chosenSpec == null) throw new IllegalArgumentException("改选规格不能为空");
        EpisodeChoice current = plan.choice(key);
        if (current == null) throw new IllegalArgumentException("计划中没有该分集：" + key);
        TrackOption chosen = findDownloadableExact(availability, chosenSpec);
        if (chosen == null) {
            String detail = "";
            for (TrackOption track : availability.tracks()) {
                if (track.spec().equals(chosenSpec)) {
                    QualityTier tier = track.tier(availability.loggedIn(), availability.vipAllowed());
                    if (tier == QualityTier.VISIBLE_ONLY)
                        detail = "（" + lockIssue(availability, track) + "）";
                    else if (tier == QualityTier.DEVICE_INCOMPATIBLE)
                        detail = "（设备解码器不支持）";
                    break;
                }
            }
            throw new IllegalArgumentException("所选规格不在该集实际可下载列表内"
                    + detail + "：" + describeSpec(chosenSpec));
        }
        List<EpisodeChoice> choices = new ArrayList<>(plan.choices);
        for (int i = 0; i < choices.size(); i++) {
            if (choices.get(i).episodeKey().equals(key)) {
                choices.set(i, new EpisodeChoice(key, current.title(), chosen.spec(),
                        Source.EXPLICIT_PER_EPISODE, true));
                break;
            }
        }
        LinkedHashMap<String, Mismatch> unresolved = new LinkedHashMap<>(plan.unresolved);
        unresolved.remove(key);
        LinkedHashMap<String, TierCounts> tiers = new LinkedHashMap<>(plan.tiers);
        tiers.put(key, availability.tierCounts());
        return new Plan(choices, nextToken(), plan.loginSessionTag, plan.targetQualityId,
                plan.targetCodec, unresolved, tiers);
    }

    public static Plan resolveBySkip(Plan plan, String episodeKey) {
        if (plan == null) throw new IllegalArgumentException("计划不能为空");
        String key = requireText(episodeKey, "分集标识");
        EpisodeChoice current = plan.choice(key);
        if (current == null) throw new IllegalArgumentException("计划中没有该分集：" + key);
        List<EpisodeChoice> choices = new ArrayList<>(plan.choices);
        for (int i = 0; i < choices.size(); i++) {
            if (choices.get(i).episodeKey().equals(key)) {
                choices.set(i, new EpisodeChoice(key, current.title(), current.spec(),
                        Source.SKIPPED, false));
                break;
            }
        }
        LinkedHashMap<String, Mismatch> unresolved = new LinkedHashMap<>(plan.unresolved);
        unresolved.remove(key);
        return new Plan(choices, nextToken(), plan.loginSessionTag, plan.targetQualityId,
                plan.targetCodec, unresolved, plan.tiers);
    }

    // ---------------------------------------------------------------------
    // Immutable plan
    // ---------------------------------------------------------------------

    public static final class Plan {
        private final List<EpisodeChoice> choices;
        private final String token;
        private final String loginSessionTag;
        private final String targetQualityId;
        private final String targetCodec;
        private final Map<String, Mismatch> unresolved;
        private final Map<String, TierCounts> tiers;

        private Plan(List<EpisodeChoice> choices, String token, String loginSessionTag,
                     String targetQualityId, String targetCodec,
                     Map<String, Mismatch> unresolved, Map<String, TierCounts> tiers) {
            if (choices == null) throw new IllegalArgumentException("分集计划不能为空");
            this.choices = Collections.unmodifiableList(new ArrayList<>(choices));
            this.token = requireText(token, "确认令牌");
            this.loginSessionTag = normalizeTag(loginSessionTag);
            this.targetQualityId = requireText(targetQualityId, "目标清晰度");
            this.targetCodec = normalizeTargetCodec(targetCodec);
            Map<String, Mismatch> unresolvedCopy = new LinkedHashMap<>();
            if (unresolved != null) unresolvedCopy.putAll(unresolved);
            this.unresolved = Collections.unmodifiableMap(unresolvedCopy);
            Map<String, TierCounts> tierCopy = new LinkedHashMap<>();
            if (tiers != null) {
                for (Map.Entry<String, TierCounts> entry : tiers.entrySet()) {
                    if (entry.getKey() != null && entry.getValue() != null)
                        tierCopy.put(entry.getKey(), entry.getValue());
                }
            }
            this.tiers = Collections.unmodifiableMap(tierCopy);
        }

        public List<EpisodeChoice> choices() { return choices; }

        public String token() { return token; }

        public String loginSessionTag() { return loginSessionTag; }

        public String targetQualityId() { return targetQualityId; }

        public String targetCodec() { return targetCodec; }

        public EpisodeChoice choice(String episodeKey) {
            for (EpisodeChoice choice : choices)
                if (choice.episodeKey().equals(episodeKey)) return choice;
            return null;
        }

        public boolean acceptsToken(String candidate) {
            return candidate != null && token.equals(candidate);
        }

        public List<String> previewLines() {
            List<String> lines = new ArrayList<>();
            for (EpisodeChoice choice : choices) {
                Spec spec = choice.spec();
                String quality;
                if (choice.source() == Source.SKIPPED) {
                    quality = "已跳过（" + spec.qualityId() + "）";
                } else if (!choice.confirmed()) {
                    quality = "待确认（" + spec.qualityId() + "）";
                } else {
                    quality = spec.qualityId();
                }
                lines.add(choice.episodeKey() + " | " + quality + " | " + spec.codec()
                        + " | " + spec.fpsLabel() + " | " + spec.audioLabel()
                        + " | " + spec.displaySize());
            }
            return Collections.unmodifiableList(lines);
        }

        public List<Mismatch> mismatches() {
            List<Mismatch> out = new ArrayList<>();
            for (EpisodeChoice choice : choices) {
                Mismatch mismatch = unresolved.get(choice.episodeKey());
                if (mismatch != null) out.add(mismatch);
            }
            return Collections.unmodifiableList(out);
        }

        public boolean needsExplicitResolution() { return !unresolved.isEmpty(); }

        public MismatchReport mismatchReport() {
            List<Mismatch> list = mismatches();
            return new MismatchReport(this, list, !list.isEmpty());
        }

        public List<EpisodeChoice> submittableChoices() {
            List<EpisodeChoice> out = new ArrayList<>();
            for (EpisodeChoice choice : choices) {
                if (choice.confirmed() && choice.source() != Source.SKIPPED
                        && !unresolved.containsKey(choice.episodeKey()))
                    out.add(choice);
            }
            return Collections.unmodifiableList(out);
        }

        public boolean canSubmit() {
            if (!unresolved.isEmpty()) return false;
            List<EpisodeChoice> submittable = submittableChoices();
            if (submittable.isEmpty()) return false;
            for (EpisodeChoice choice : choices) {
                if (choice.source() == Source.SKIPPED) continue;
                if (!choice.confirmed()) return false;
            }
            for (EpisodeChoice choice : submittable)
                if (choice.source() == Source.SKIPPED) return false;
            return true;
        }

        public TierCounts tierCounts() {
            int visible = 0;
            int downloadable = 0;
            int deviceProcessable = 0;
            for (TierCounts counts : tiers.values()) {
                visible += counts.visible();
                downloadable += counts.downloadable();
                deviceProcessable += counts.deviceProcessable();
            }
            return new TierCounts(visible, downloadable, deviceProcessable);
        }

        public TierCounts episodeTierCounts(String episodeKey) {
            return tiers.get(episodeKey);
        }

        public List<DownloadDiff> assertDownloadMatches(Map<String, Spec> actualSpecMap) {
            Map<String, Spec> actual = actualSpecMap == null
                    ? Collections.<String, Spec>emptyMap() : actualSpecMap;
            List<DownloadDiff> diffs = new ArrayList<>();
            if (!canSubmit()) {
                diffs.add(new DownloadDiff("*", null, null,
                        "计划尚有未处理的不匹配、未确认分集或没有可提交分集，禁止提交"));
            }
            List<EpisodeChoice> expected = submittableChoices();
            Set<String> expectedKeys = new LinkedHashSet<>();
            for (EpisodeChoice choice : expected) {
                String key = choice.episodeKey();
                expectedKeys.add(key);
                Spec actualSpec = actual.get(key);
                if (actualSpec == null) {
                    diffs.add(new DownloadDiff(key, choice.spec(), null,
                            "缺少实际下载轨道，确认规格为 " + describeSpec(choice.spec())));
                } else if (!choice.spec().equals(actualSpec)) {
                    diffs.add(new DownloadDiff(key, choice.spec(), actualSpec,
                            describeDifference(choice.spec(), actualSpec)));
                }
            }
            List<String> extraKeys = new ArrayList<>();
            for (String key : actual.keySet())
                if (key == null || !expectedKeys.contains(key)) extraKeys.add(key);
            extraKeys.sort((a, b) -> String.valueOf(a).compareTo(String.valueOf(b)));
            for (String key : extraKeys) {
                EpisodeChoice matchedChoice = key == null ? null : choice(key);
                String reason;
                if (matchedChoice != null && matchedChoice.source() == Source.SKIPPED) {
                    reason = "本集已跳过，不应出现实际下载轨道";
                } else if (matchedChoice != null && !matchedChoice.confirmed()) {
                    reason = "本集尚未完成确认，不应出现实际下载轨道";
                } else {
                    reason = "出现计划外分集的实际下载轨道";
                }
                diffs.add(new DownloadDiff(key == null ? "null" : key, null,
                        actual.get(key), reason));
            }
            return Collections.unmodifiableList(diffs);
        }
    }

    // ---------------------------------------------------------------------
    // Session controller for S06-2
    // ---------------------------------------------------------------------

    public static final class Session {
        private long generation;
        private String qualityContextToken;
        private String loginSessionTag;
        private final LinkedHashMap<String, EpisodeAvailability> availability =
                new LinkedHashMap<>();
        private Plan plan;
        private String currentMode = "video";
        private String focusedEpisodeKey;
        private String previousVideoQualityId;
        private String previousVideoCodec;
        private boolean confirmationValid;
        private boolean loading;
        private String failedEpisodeKey = "";
        private final Set<String> consumedTickets = new LinkedHashSet<>();
        private String lastNotice = "";

        public Session() {
            this(DEFAULT_LOGIN_SESSION_TAG);
        }

        public Session(String loginSessionTag) {
            this.loginSessionTag = normalizeTag(loginSessionTag);
            this.qualityContextToken = nextContextToken();
        }

        private void installPlan(Plan next, boolean valid) {
            this.plan = next;
            this.qualityContextToken = nextContextToken();
            this.confirmationValid = valid && next != null && next.canSubmit();
        }

        private String effectiveFocusKey() {
            if (focusedEpisodeKey != null) return focusedEpisodeKey;
            if (plan != null && !plan.choices().isEmpty())
                return plan.choices().get(0).episodeKey();
            if (!availability.isEmpty()) return availability.keySet().iterator().next();
            return null;
        }

        private void savePreviousVideoStateFromPlan(Plan source) {
            if (source == null) return;
            String key = effectiveFocusKey();
            EpisodeChoice choice = key == null ? null : source.choice(key);
            if (choice != null && choice.confirmed()) {
                previousVideoQualityId = choice.spec().qualityId();
                previousVideoCodec = choice.spec().codec();
            } else {
                previousVideoQualityId = source.targetQualityId();
                previousVideoCodec = source.targetCodec();
            }
        }

        private String currentQualityId() {
            String key = effectiveFocusKey();
            if (plan != null && key != null) {
                EpisodeChoice choice = plan.choice(key);
                if (choice != null && choice.confirmed()) return choice.spec().qualityId();
            }
            return plan == null ? null : plan.targetQualityId();
        }

        private String currentQualityCodec() {
            String key = effectiveFocusKey();
            if (plan != null && key != null) {
                EpisodeChoice choice = plan.choice(key);
                if (choice != null && choice.confirmed()) return choice.spec().codec();
            }
            return plan == null ? null : plan.targetCodec();
        }

        public long generation() { return generation; }

        public String qualityContextToken() { return qualityContextToken; }

        public String loginSessionTag() { return loginSessionTag; }

        public boolean confirmationValid() { return confirmationValid; }

        public Plan plan() { return plan; }

        public String focusedEpisodeKey() { return focusedEpisodeKey; }

        public String outputMode() { return currentMode; }

        public String lastNotice() { return lastNotice; }

        public boolean canSubmit() { return plan != null && plan.canSubmit(); }

        public EpisodeAvailability availability(String episodeKey) {
            return episodeKey == null ? null : availability.get(episodeKey);
        }

        /** Start a first read or a retry. Every call issues a new generation. */
        public long beginLoad() {
            loading = true;
            generation++;
            failedEpisodeKey = "";
            return generation;
        }

        /** Mark the current read failed. Late callbacks are rejected until a new beginLoad. */
        public void loadFailed(String episodeKey) {
            loading = false;
            failedEpisodeKey = episodeKey == null ? "" : episodeKey.trim();
            lastNotice = failedEpisodeKey.isEmpty()
                    ? "轨道读取失败，请重试" : "第 " + failedEpisodeKey + " 集轨道读取失败，请重试";
        }

        /** Accept only the latest pending generation; stale callbacks never overwrite state. */
        public boolean completeLoad(long token, EpisodeAvailability result) {
            if (!loading || token != generation || result == null) return false;
            loading = false;
            availability.put(result.episodeKey(), result);
            if (focusedEpisodeKey == null) focusedEpisodeKey = result.episodeKey();
            lastNotice = "已读取第 " + result.episodeKey() + " 集轨道";
            return true;
        }

        public MismatchReport applyUnifiedQuality(String targetQualityId,
                                                  String targetCodecOrNull) {
            if (availability.isEmpty())
                throw new IllegalStateException("尚未读取任何分集轨道");
            return applyUnifiedQuality(new ArrayList<>(availability.values()),
                    targetQualityId, targetCodecOrNull);
        }

        public MismatchReport applyUnifiedQuality(List<EpisodeAvailability> episodes,
                                                  String targetQualityId,
                                                  String targetCodecOrNull) {
            MismatchReport report = BiliTrackPlan.applyUnifiedQuality(episodes, targetQualityId,
                    targetCodecOrNull, loginSessionTag);
            for (EpisodeAvailability episode : episodes) {
                availability.put(episode.episodeKey(), episode);
                if (focusedEpisodeKey == null) focusedEpisodeKey = episode.episodeKey();
            }
            plan = report.plan();
            savePreviousVideoStateFromPlan(plan);
            qualityContextToken = nextContextToken();
            confirmationValid = !report.needsExplicitResolution() && plan.canSubmit();
            lastNotice = report.needsExplicitResolution()
                    ? "存在 " + report.mismatches().size() + " 项画质不匹配，请逐集处理"
                    : "画质已核对";
            return report;
        }

        public Plan resolveByOverride(String episodeKey, Spec chosenSpec,
                                      EpisodeAvailability episodeAvailability) {
            if (plan == null) throw new IllegalStateException("尚无画质计划");
            Plan next = BiliTrackPlan.resolveByOverride(plan, episodeKey, chosenSpec,
                    episodeAvailability);
            availability.put(episodeAvailability.episodeKey(), episodeAvailability);
            installPlan(next, next.canSubmit());
            lastNotice = next.canSubmit() ? "已改选本集画质" : "已改选本集画质，仍有待处理项";
            return next;
        }

        public Plan resolveBySkip(String episodeKey) {
            if (plan == null) throw new IllegalStateException("尚无画质计划");
            Plan next = BiliTrackPlan.resolveBySkip(plan, episodeKey);
            installPlan(next, next.canSubmit());
            lastNotice = next.canSubmit() ? "已跳过该集" : "已跳过该集，仍有待处理项";
            return next;
        }

        /** Focus another episode without clearing or reordering the saved per-episode plan. */
        public void selectEpisode(String episodeKey) {
            String key = requireText(episodeKey, "分集标识");
            boolean known = availability.containsKey(key)
                    || (plan != null && plan.choice(key) != null);
            if (!known) throw new IllegalArgumentException("分集不存在：" + key);
            focusedEpisodeKey = key;
        }

        public ModeSwitchResult switchOutputMode(String mode) {
            String normalized = normalizeMode(mode);
            if (normalized.equals(currentMode)) {
                return new ModeSwitchResult(currentMode, currentQualityId(),
                        currentQualityCodec(), true, "");
            }
            String previousMode = currentMode;
            if ("video".equals(previousMode)) savePreviousVideoStateFromPlan(plan);
            currentMode = normalized;
            if (!"video".equals(normalized)) {
                qualityContextToken = nextContextToken();
                confirmationValid = false;
                lastNotice = "已切换到" + modeLabel(normalized) + "模式，请重新确认";
                return new ModeSwitchResult(normalized, currentQualityId(),
                        currentQualityCodec(), false, lastNotice);
            }
            return restoreVideoMode();
        }

        private ModeSwitchResult restoreVideoMode() {
            String key = effectiveFocusKey();
            EpisodeAvailability current = key == null ? null : availability.get(key);
            TrackOption original = null;
            if (current != null && previousVideoQualityId != null)
                original = findDownloadableTrack(current, previousVideoQualityId,
                        previousVideoCodec);
            if (original != null) {
                Plan restored;
                if (plan != null) {
                    restored = new Plan(plan.choices, nextToken(), plan.loginSessionTag,
                            plan.targetQualityId, plan.targetCodec, plan.unresolved, plan.tiers);
                } else {
                    MismatchReport report = BiliTrackPlan.applyUnifiedQuality(
                            new ArrayList<>(availability.values()),
                            original.spec().qualityId(), original.spec().codec(),
                            loginSessionTag);
                    restored = report.plan();
                }
                plan = restored;
                previousVideoQualityId = original.spec().qualityId();
                previousVideoCodec = original.spec().codec();
                qualityContextToken = nextContextToken();
                confirmationValid = false;
                lastNotice = "已恢复原视频画质，请重新确认";
                return new ModeSwitchResult("video", original.spec().qualityId(),
                        original.spec().codec(), true, "");
            }
            TrackOption fallback = current == null ? null : bestDownloadableTrack(current, null);
            if (fallback == null) {
                plan = null;
                qualityContextToken = nextContextToken();
                confirmationValid = false;
                String reason = previousVideoQualityId == null
                        ? "当前分集没有可用的视频档位"
                        : "原画质已不可用，当前分集没有可用的视频档位";
                lastNotice = reason;
                return new ModeSwitchResult("video", null, null, false, reason);
            }
            MismatchReport report = BiliTrackPlan.applyUnifiedQuality(
                    new ArrayList<>(availability.values()), fallback.spec().qualityId(),
                    fallback.spec().codec(), loginSessionTag);
            plan = report.plan();
            previousVideoQualityId = fallback.spec().qualityId();
            previousVideoCodec = fallback.spec().codec();
            qualityContextToken = nextContextToken();
            confirmationValid = false;
            String reason = "原画质已不可用，已选最高可用 "
                    + qualityLabel(fallback.spec().qualityId());
            lastNotice = reason;
            return new ModeSwitchResult("video", fallback.spec().qualityId(),
                    fallback.spec().codec(), false, reason);
        }

        public RefreshResult refreshEpisodeTracks(String episodeKey,
                                                  EpisodeAvailability newAvailability) {
            String key = requireText(episodeKey, "分集标识");
            if (newAvailability == null || !newAvailability.episodeKey().equals(key))
                throw new IllegalArgumentException("刷新轨道与分集不匹配");
            EpisodeAvailability oldAvailability = availability.get(key);
            availability.put(key, newAvailability);
            if (focusedEpisodeKey == null) focusedEpisodeKey = key;
            if (plan == null) {
                lastNotice = "已核对刷新";
                return new RefreshResult(false, false, "已核对刷新", null, null);
            }
            EpisodeChoice oldChoice = plan.choice(key);
            if (oldChoice == null) {
                lastNotice = "已核对刷新";
                return new RefreshResult(false, false, "已核对刷新", plan, null);
            }
            List<EpisodeChoice> newChoices = new ArrayList<>(plan.choices);
            LinkedHashMap<String, Mismatch> newUnresolved = new LinkedHashMap<>(plan.unresolved);
            LinkedHashMap<String, TierCounts> newTiers = new LinkedHashMap<>(plan.tiers);
            newTiers.put(key, newAvailability.tierCounts());

            if (oldChoice.source() == Source.SKIPPED) {
                plan = new Plan(newChoices, plan.token, plan.loginSessionTag,
                        plan.targetQualityId, plan.targetCodec, newUnresolved, newTiers);
                lastNotice = "已核对刷新";
                return new RefreshResult(false, false, "已核对刷新", plan, null);
            }
            if (!oldChoice.confirmed()) {
                plan = new Plan(newChoices, plan.token, plan.loginSessionTag,
                        plan.targetQualityId, plan.targetCodec, newUnresolved, newTiers);
                lastNotice = "已核对刷新";
                return new RefreshResult(false, false, "已核对刷新", plan,
                        newUnresolved.get(key));
            }

            TrackOption newTrack = null;
            boolean stillDownloadable = false;
            for (TrackOption track : newAvailability.tracks()) {
                if (!track.spec().equals(oldChoice.spec())) continue;
                if (newTrack == null) newTrack = track;
                if (track.tier(newAvailability.loggedIn(), newAvailability.vipAllowed())
                        == QualityTier.DOWNLOADABLE) stillDownloadable = true;
            }
            boolean permissionUnchanged = oldAvailability == null
                    || (oldAvailability.loggedIn() == newAvailability.loggedIn()
                    && oldAvailability.vipAllowed() == newAvailability.vipAllowed());

            if (stillDownloadable && permissionUnchanged) {
                plan = new Plan(newChoices, plan.token, plan.loginSessionTag,
                        plan.targetQualityId, plan.targetCodec, newUnresolved, newTiers);
                lastNotice = "已核对刷新";
                return new RefreshResult(true, false, "已核对刷新", plan, null);
            }

            String reason;
            if (newTrack == null) {
                reason = "刷新后原确认轨道已消失，请重新选择本集画质";
            } else {
                QualityTier newTier = newTrack.tier(newAvailability.loggedIn(),
                        newAvailability.vipAllowed());
                if (newTier == QualityTier.VISIBLE_ONLY)
                    reason = "刷新后权限不足，原确认轨道不可再下载，请重新选择本集画质";
                else if (newTier == QualityTier.DEVICE_INCOMPATIBLE)
                    reason = "刷新后设备不再支持原确认轨道，请重新选择本集画质";
                else
                    reason = "刷新后登录或权限状态已变化，原确认已失效，请重新确认本集画质";
            }
            Mismatch mismatch = mismatchForSpec(newAvailability, oldChoice.spec(), reason);
            newUnresolved.put(key, mismatch);
            for (int i = 0; i < newChoices.size(); i++) {
                if (newChoices.get(i).episodeKey().equals(key)) {
                    newChoices.set(i, new EpisodeChoice(key, oldChoice.title(),
                            oldChoice.spec(), oldChoice.source(), false));
                    break;
                }
            }
            Plan next = new Plan(newChoices, nextToken(), plan.loginSessionTag,
                    plan.targetQualityId, plan.targetCodec, newUnresolved, newTiers);
            installPlan(next, false);
            lastNotice = reason;
            return new RefreshResult(false, true, reason, next, mismatch);
        }

        public AuthChangeResult onAuthChanged(String newLoginSessionTag) {
            String nextTag = normalizeTag(newLoginSessionTag);
            if (plan == null) {
                boolean changed = !loginSessionTag.equals(nextTag);
                loginSessionTag = nextTag;
                lastNotice = changed ? "登录状态已更新" : "登录状态未变化";
                return new AuthChangeResult(changed, null, Collections.emptyList(), lastNotice);
            }
            if (nextTag.equals(plan.loginSessionTag)) {
                loginSessionTag = nextTag;
                return new AuthChangeResult(false, plan, Collections.emptyList(), "登录状态未变化");
            }
            List<EpisodeChoice> newChoices = new ArrayList<>(plan.choices);
            LinkedHashMap<String, Mismatch> newUnresolved = new LinkedHashMap<>(plan.unresolved);
            List<String> invalidated = new ArrayList<>();
            for (int i = 0; i < newChoices.size(); i++) {
                EpisodeChoice choice = newChoices.get(i);
                if (choice.source() == Source.SKIPPED || !choice.confirmed()) continue;
                EpisodeAvailability cached = availability.get(choice.episodeKey());
                if (isPublicFreeTrack(cached, choice.spec())) continue;
                invalidated.add(choice.episodeKey());
                EpisodeAvailability publicAvailability = publicOnlyOrSynthetic(cached, choice);
                String reason = "登录状态已变化，原确认的非公开档位已失效，请重新选择本集画质";
                Mismatch mismatch = mismatchForSpec(publicAvailability, choice.spec(), reason);
                newUnresolved.put(choice.episodeKey(), mismatch);
                newChoices.set(i, new EpisodeChoice(choice.episodeKey(), choice.title(),
                        choice.spec(), choice.source(), false));
            }
            Plan next = new Plan(newChoices, nextToken(), nextTag, plan.targetQualityId,
                    plan.targetCodec, newUnresolved, plan.tiers);
            loginSessionTag = nextTag;
            plan = next;
            qualityContextToken = nextContextToken();
            confirmationValid = false;
            lastNotice = invalidated.isEmpty()
                    ? "登录状态已更新，请重新确认"
                    : "登录状态已变化，" + invalidated.size() + " 集原确认已失效";
            return new AuthChangeResult(true, next, invalidated, lastNotice);
        }

        public AuthChangeResult onLogout() {
            LinkedHashMap<String, EpisodeAvailability> filtered = new LinkedHashMap<>();
            for (Map.Entry<String, EpisodeAvailability> entry : availability.entrySet())
                filtered.put(entry.getKey(), publicOnlyCopy(entry.getValue()));
            availability.clear();
            availability.putAll(filtered);
            loginSessionTag = DEFAULT_LOGIN_SESSION_TAG;

            if (plan == null) {
                qualityContextToken = nextContextToken();
                confirmationValid = false;
                lastNotice = "已注销，登录专属画质缓存已清除";
                return new AuthChangeResult(true, null, Collections.emptyList(), lastNotice);
            }

            List<EpisodeChoice> newChoices = new ArrayList<>(plan.choices);
            LinkedHashMap<String, Mismatch> newUnresolved = new LinkedHashMap<>(plan.unresolved);
            LinkedHashMap<String, TierCounts> newTiers = new LinkedHashMap<>();
            for (Map.Entry<String, EpisodeAvailability> entry : filtered.entrySet()) {
                if (plan.tiers.containsKey(entry.getKey()))
                    newTiers.put(entry.getKey(), entry.getValue().tierCounts());
            }
            for (Map.Entry<String, TierCounts> entry : plan.tiers.entrySet())
                newTiers.putIfAbsent(entry.getKey(), entry.getValue());

            List<String> invalidated = new ArrayList<>();
            for (int i = 0; i < newChoices.size(); i++) {
                EpisodeChoice choice = newChoices.get(i);
                if (choice.source() == Source.SKIPPED || !choice.confirmed()) continue;
                EpisodeAvailability publicAvailability = filtered.get(choice.episodeKey());
                boolean retained = false;
                if (publicAvailability != null) {
                    for (TrackOption track : publicAvailability.tracks()) {
                        if (track.spec().equals(choice.spec())
                                && track.tier(publicAvailability.loggedIn(),
                                publicAvailability.vipAllowed()) == QualityTier.DOWNLOADABLE) {
                            retained = true;
                            break;
                        }
                    }
                }
                if (retained) continue;
                invalidated.add(choice.episodeKey());
                EpisodeAvailability useAvailability = publicAvailability != null
                        ? publicAvailability : emptyAvailabilityFor(choice);
                String reason = "已注销，原登录专属档位已清除，请重新选择公开档位";
                Mismatch mismatch = mismatchForSpec(useAvailability, choice.spec(), reason);
                newUnresolved.put(choice.episodeKey(), mismatch);
                newChoices.set(i, new EpisodeChoice(choice.episodeKey(), choice.title(),
                        choice.spec(), choice.source(), false));
            }
            Plan next = new Plan(newChoices, nextToken(), DEFAULT_LOGIN_SESSION_TAG,
                    plan.targetQualityId, plan.targetCodec, newUnresolved, newTiers);
            plan = next;
            qualityContextToken = nextContextToken();
            confirmationValid = false;
            lastNotice = invalidated.isEmpty()
                    ? "已注销，登录专属画质缓存已清除，请重新确认"
                    : "已注销，登录专属画质缓存已清除，" + invalidated.size() + " 集原确认已失效";
            return new AuthChangeResult(true, next, invalidated, lastNotice);
        }

        public String confirmTicket() {
            return plan == null ? null : qualityContextToken;
        }

        public boolean consumeConfirm(String ticket) {
            if (ticket == null || plan == null || !plan.canSubmit()) return false;
            if (!qualityContextToken.equals(ticket)) return false;
            if (!consumedTickets.add(ticket)) return false;
            confirmationValid = false;
            lastNotice = "已确认提交";
            return true;
        }
    }

    private static String normalizeMode(String mode) {
        String normalized = mode == null ? "" : mode.trim().toLowerCase(Locale.ROOT);
        if ("video".equals(normalized) || "audio".equals(normalized) || "mp3".equals(normalized))
            return normalized;
        throw new IllegalArgumentException("不支持的输出模式：" + (mode == null ? "" : mode));
    }

    private static String modeLabel(String mode) {
        if ("audio".equals(mode)) return "音频";
        if ("mp3".equals(mode)) return "MP3";
        return "视频";
    }
}
