package app.link.mobile;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.*;
import java.util.regex.Pattern;

/**
 * Offline format selection only. MediaPlaylistPlan owns entry identity and incremental updates.
 * pathTemplate is opaque preview metadata. SafeYtdlpArgs must validate actual paths and arguments.
 * One-based overrides refer to the supplied snapshot, never to positions after filtering.
 */
public final class YtdlpFormatPlan {
    private YtdlpFormatPlan() {}

    public enum Mode { AUTO, VIDEO_PLUS_AUDIO, SINGLE_FILE, AUDIO_ONLY, AUDIO_M4A, AUDIO_MP3 }
    public enum VideoCodec { NATIVE_H264, VP9, HEVC, AV1, UNKNOWN_CODEC }
    public static final Set<VideoCodec> DEFAULT_DEVICE = Set.of(VideoCodec.NATIVE_H264);
    private static final Pattern ID = Pattern.compile("[A-Za-z0-9._][A-Za-z0-9._-]{0,31}");
    private static final Pattern RESERVED = Pattern.compile("(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9]) *(\\..*)?");
    private static final Set<String> PROTOCOLS = Set.of("https", "http_dash_segments", "http");
    private static final Set<String> VIDEO_EXT = Set.of("mp4", "m4v", "webm", "mkv", "mov", "flv", "avi");

    private static String lower(String s) {
        return s == null ? "" : s.trim().toLowerCase(Locale.ROOT);
    }

    /** Retain invalid ids at the input boundary so that one bad row does not abort a playlist. */
    public record Format(String formatId, String ext, String vcodec, String acodec,
                         int height, int fps, int abr, int tbr, long filesize, long filesizeApprox,
                         String protocol, boolean hasDrm, boolean isStoryboard) {
        public Format {
            ext = lower(ext);
            vcodec = lower(vcodec);
            acodec = lower(acodec);
            protocol = lower(protocol);
            height = Math.max(0, height);
            fps = Math.max(0, fps);
            abr = Math.max(0, abr);
            tbr = Math.max(0, tbr);
        }
        public boolean video() { return !vcodec.isEmpty() && !vcodec.equals("none"); }
        public boolean audio() { return !acodec.isEmpty() && !acodec.equals("none"); }
        public Long bytes() {
            if (filesize > 0) return filesize;
            if (filesizeApprox > 0) return filesizeApprox;
            return null;
        }
        public VideoCodec family() {
            return switch (base(vcodec)) {
                case "h264", "avc1", "avc" -> VideoCodec.NATIVE_H264;
                case "vp9", "vp09" -> VideoCodec.VP9;
                case "hevc", "h265", "hev1", "hvc1" -> VideoCodec.HEVC;
                case "av1", "av01" -> VideoCodec.AV1;
                default -> VideoCodec.UNKNOWN_CODEC;
            };
        }
        private String sound() {
            return switch (base(acodec)) {
                case "mp4a", "aac" -> "aac";
                case "opus", "vorbis", "mp3" -> base(acodec);
                default -> "";
            };
        }
    }

    private static String base(String codec) {
        int dot = codec.indexOf('.');
        return dot < 0 ? codec : codec.substring(0, dot);
    }

    public record Item(String title, List<Format> formats) {
        public Item {
            title = Objects.requireNonNullElse(title, "");
            formats = List.copyOf(formats);
        }
    }

    /** Empty outputContainer selects automatically. Height zero means best available. */
    public record Settings(Mode mode, int preferredHeight, String outputContainer, String pathTemplate) {
        public Settings {
            Objects.requireNonNull(mode);
            if (preferredHeight < 0) throw new IllegalArgumentException("画质不能为负");
            outputContainer = lower(outputContainer);
            pathTemplate = Objects.requireNonNullElse(pathTemplate, "");
        }
    }

    /** Null fields inherit the batch value. Empty strings explicitly clear it. */
    public record PerItemOverride(Mode mode, Integer preferredHeight, String outputContainer,
                                  String pathTemplate) {
        public PerItemOverride {
            if (outputContainer != null) outputContainer = lower(outputContainer);
        }
        private Settings apply(Settings s) {
            return new Settings(mode == null ? s.mode : mode,
                    preferredHeight == null ? s.preferredHeight : preferredHeight,
                    outputContainer == null ? s.outputContainer : outputContainer,
                    pathTemplate == null ? s.pathTemplate : pathTemplate);
        }
    }

    /** primary is the sole file or video track. companion is present only for a pair. */
    public record Choice(Format primary, Format companion, String container) {
        public boolean passthrough() { return companion == null; }
        public Long estimatedBytes() {
            Long first = primary.bytes();
            Long second = companion == null ? null : companion.bytes();
            if (first == null) return second;
            if (second == null) return first;
            if (first > Long.MAX_VALUE - second) return null;
            return first + second;
        }
        public boolean incompleteEstimate() {
            return estimatedBytes() == null || primary.bytes() == null
                    || (companion != null && companion.bytes() == null);
        }
        public String sizeLabel() {
            Long n = estimatedBytes();
            return n == null ? "待定" : n + " B" + (incompleteEstimate() ? "（另一轨待定）" : "");
        }
    }

    public record Result(int itemIndex, Settings settings, Choice choice, String filename,
                         List<String> explanation, List<String> ignored) {
        public Result {
            explanation = List.copyOf(explanation);
            ignored = List.copyOf(ignored);
        }
        public boolean available() { return choice != null; }
    }

    public record Plan(List<Result> results, String confirmationToken) {
        public Plan { results = List.copyOf(results); }
        public void validateForSubmit(String currentToken) {
            if (!confirmationToken.equals(currentToken)) throw new IllegalStateException("计划已变化，请重新确认");
        }
    }

    public static Plan plan(List<Item> items, Settings defaults, Map<Integer, PerItemOverride> overrides,
                            Set<VideoCodec> device) {
        items = List.copyOf(items);
        overrides = Map.copyOf(overrides);
        device = Set.copyOf(device);
        for (int index : overrides.keySet()) {
            if (index < 1 || index > items.size()) throw new IllegalArgumentException("覆盖序号越界");
        }
        Fingerprint token = new Fingerprint();
        token.add("s10-v1", defaults.mode, defaults.preferredHeight, defaults.outputContainer,
                defaults.pathTemplate, items.size());
        for (VideoCodec codec : VideoCodec.values()) token.add(device.contains(codec));
        List<Result> results = new ArrayList<>();
        Set<String> names = new TreeSet<>(String.CASE_INSENSITIVE_ORDER);
        int index = 0;
        for (Item item : items) {
            PerItemOverride change = overrides.get(++index);
            Settings settings = change == null ? defaults : change.apply(defaults);
            token.add(index, item.title, change != null);
            if (change != null) token.add(change.mode, change.preferredHeight, change.outputContainer, change.pathTemplate);
            token.add(item.formats.size());
            for (Format f : item.formats) {
                token.add(f.formatId, f.ext, f.vcodec, f.acodec, f.height, f.fps, f.abr, f.tbr,
                        f.filesize, f.filesizeApprox, f.protocol, f.hasDrm, f.isStoryboard);
            }
            List<String> ignored = new ArrayList<>();
            List<String> why = new ArrayList<>();
            Choice choice = select(item.formats, settings, device, ignored, why);
            String name = "";
            if (choice != null) {
                name = filename(item.title, choice.container, names);
                token.add(choice.primary.formatId, choice.companion == null ? null : choice.companion.formatId);
            }
            token.add(name);
            results.add(new Result(index, settings, choice, name, why, ignored));
        }
        return new Plan(results, token.finish());
    }

    private static String reject(Format f, Set<VideoCodec> device) {
        if (f.hasDrm) return "DRM";
        if (f.isStoryboard) return "故事板";
        if (f.formatId == null || !ID.matcher(f.formatId).matches()) return "格式 ID 非法";
        if (!PROTOCOLS.contains(f.protocol)) return "不支持的协议";
        if (!f.video() && !f.audio()) return "无音视频轨";
        if (f.video()) {
            if (f.family() == VideoCodec.UNKNOWN_CODEC) return "未知视频编码";
            if (!device.contains(f.family())) return "设备未启用 " + f.family();
            if (!VIDEO_EXT.contains(f.ext)) return "不支持的视频容器";
        }
        if (f.audio() && f.sound().isEmpty()) return "未知音频编码";
        if (!f.video() && !audioContainer(f)) return "音轨与容器不兼容";
        if (f.video() && f.audio() && !singleContainer(f)) return "单文件容器与编码不兼容";
        return null;
    }

    private static boolean audioContainer(Format f) {
        return switch (f.sound()) {
            case "aac" -> Set.of("m4a", "mp4", "aac").contains(f.ext);
            case "opus" -> Set.of("webm", "opus", "ogg").contains(f.ext);
            case "vorbis" -> Set.of("webm", "ogg").contains(f.ext);
            case "mp3" -> f.ext.equals("mp3");
            default -> false;
        };
    }

    private static boolean mp4(Format video, Format audio) {
        return (video.family() == VideoCodec.NATIVE_H264 || video.family() == VideoCodec.HEVC)
                && audio.sound().equals("aac");
    }

    private static boolean singleContainer(Format f) {
        return switch (f.ext) {
            case "mp4", "m4v", "mov" -> mp4(f, f);
            case "webm" -> (f.family() == VideoCodec.VP9 || f.family() == VideoCodec.AV1)
                    && (f.sound().equals("opus") || f.sound().equals("vorbis"));
            case "mkv" -> true;
            default -> false;
        };
    }

    private static Choice select(List<Format> rows, Settings s, Set<VideoCodec> device,
                                 List<String> ignored, List<String> why) {
        List<Format> videos = new ArrayList<>();
        List<Format> sounds = new ArrayList<>();
        List<Choice> options = new ArrayList<>();
        Map<String, Format> seen = new HashMap<>();
        Set<String> ambiguous = new HashSet<>();
        for (Format f : rows) {
            Format old = seen.putIfAbsent(f.formatId, f);
            if (old != null && !old.equals(f)) ambiguous.add(f.formatId);
        }
        int row = 0;
        for (Format f : rows) {
            row++;
            String reason = reject(f, device);
            if (reason == null && ambiguous.contains(f.formatId)) reason = "同 ID 格式冲突";
            if (reason == null && seen.remove(f.formatId) == null) reason = "重复格式";
            if (reason != null) {
                ignored.add("#" + row + " " + reason);
                continue;
            }
            if (!f.video()) sounds.add(f);
            else if (!f.audio()) videos.add(f);
            else if (s.mode == Mode.AUTO || s.mode == Mode.SINGLE_FILE) options.add(new Choice(f, null, f.ext));
        }
        boolean audioOnly = s.mode == Mode.AUDIO_ONLY || s.mode == Mode.AUDIO_MP3 || s.mode == Mode.AUDIO_M4A;
        if (audioOnly) {
            for (Format a : sounds) {
                if (s.mode != Mode.AUDIO_MP3 || a.sound().equals("mp3")) options.add(new Choice(a, null, a.ext));
            }
        } else if (s.mode != Mode.SINGLE_FILE) {
            // Only AAC changes MP4 eligibility. Keep one winner per compatibility class
            // to avoid materializing an unbounded video × audio product on the phone.
            Comparator<Format> audioOrder = Comparator.comparingInt(YtdlpFormatPlan::soundRank)
                    .thenComparingInt(Format::abr).thenComparing(Format::formatId);
            Map<Boolean, Format> winners = new HashMap<>();
            for (Format a : sounds) {
                winners.merge(a.sound().equals("aac"), a, java.util.function.BinaryOperator.maxBy(audioOrder));
            }
            for (Format v : videos) {
                for (Format a : winners.values()) {
                    if (mp4(v, a)) options.add(new Choice(v, a, "mp4"));
                    options.add(new Choice(v, a, "mkv"));
                }
            }
        }
        if (options.isEmpty()) {
            why.add(switch (s.mode) {
                case AUDIO_MP3 -> "无原始 MP3 音轨，本模型不做伪转码声明";
                case AUDIO_M4A, AUDIO_ONLY -> "无可直存的独立音轨";
                case SINGLE_FILE -> "无含音轨的兼容单文件";
                case VIDEO_PLUS_AUDIO -> "无兼容的独立音画配对";
                case AUTO -> "无兼容的音画格式";
            });
            if (!audioOnly && s.preferredHeight > 0) why.add(s.preferredHeight + "P 不可用");
            return null;
        }

        // Exact / highest below / highest available, then preferred container.
        // AUTO ties prefer a complete single file, then MP4, AAC, fps, bitrate and stable ids.
        String requested = s.mode == Mode.AUDIO_M4A ? "m4a" : s.outputContainer;
        if (s.mode == Mode.AUDIO_M4A && !s.outputContainer.isEmpty() && !s.outputContainer.equals("m4a")) {
            why.add("M4A 模式优先于容器偏好");
        }
        Comparator<Choice> order = Comparator
                .comparingLong((Choice c) -> audioOnly ? 0 : heightRank(c.primary.height, s.preferredHeight))
                .thenComparingInt(c -> c.container.equals(requested) ? 1 : 0)
                .thenComparingInt(c -> c.passthrough() ? 1 : 0)
                .thenComparingInt(c -> c.container.equals(audioOnly ? "m4a" : "mp4") ? 1 : 0)
                .thenComparingInt(c -> soundRank(soundTrack(c)))
                .thenComparingInt(c -> c.primary.fps)
                .thenComparingInt(c -> c.primary.tbr)
                .thenComparingInt(c -> soundTrack(c).abr)
                .thenComparing(c -> c.primary.formatId)
                .thenComparing(c -> soundTrack(c).formatId);
        Choice best = Collections.max(options, order);
        if (!requested.isEmpty() && !best.container.equals(requested)) {
            why.add("所选规格下目标容器不可用或编码不兼容，回退到 " + best.container);
        }
        if (best.companion != null && !mp4(best.primary, best.companion)) {
            why.add("MP4 仅接受 H.264/HEVC + AAC，所选轨道需封装为 MKV");
        }
        if (!audioOnly) {
            int h = best.primary.height;
            if (h == 0) why.add("画质待定，无法确认目标 " + (s.preferredHeight > 0 ? s.preferredHeight + "P" : "画质"));
            else if (s.preferredHeight == 0) why.add("最高可用画质 " + h + "P");
            else if (h == s.preferredHeight) why.add("精确匹配 " + h + "P");
            else why.add(s.preferredHeight + "P 不可用，" + (h < s.preferredHeight
                    ? "回退到不超过目标的最高画质 " : "无更低画质，改用最高可用画质 ") + h + "P");
        }
        why.add(best.passthrough() ? "原文件直存，不转码" : "独立音画合并，不转码");
        return best;
    }

    private static long heightRank(int height, int target) {
        return height > 0 && height <= target ? (long) Integer.MAX_VALUE + height : height;
    }

    private static Format soundTrack(Choice c) { return c.companion == null ? c.primary : c.companion; }

    private static int soundRank(Format f) {
        return switch (f.sound()) {
            case "aac" -> 4;
            case "opus" -> 3;
            case "vorbis" -> 2;
            default -> 1;
        };
    }

    private static String filename(String title, String ext, Set<String> used) {
        String stem = title.replaceAll("[\\\\/:*?\"<>|\\p{Cc}]", "").trim().replaceAll("[. ]+$", "");
        if (stem.isEmpty()) stem = "video";
        if (RESERVED.matcher(stem).matches()) stem = "_" + stem;
        for (int n = 1; ; n++) {
            String suffix = n == 1 ? "" : "-" + n;
            int length = Math.min(100 - suffix.length(), stem.codePointCount(0, stem.length()));
            String name = stem.substring(0, stem.offsetByCodePoints(0, length)).replaceAll("[. ]+$", "")
                    + suffix + "." + ext;
            if (used.add(name)) return name;
        }
    }

    /** Length framing distinguishes delimiters, empty strings and missing override fields. */
    private static final class Fingerprint {
        private final MessageDigest digest;
        Fingerprint() {
            try { digest = MessageDigest.getInstance("SHA-256"); }
            catch (NoSuchAlgorithmException impossible) { throw new AssertionError(impossible); }
        }
        void add(Object... fields) {
            for (Object field : fields) {
                String value = field == null ? "" : field.toString();
                String length = field == null ? "-1:" : value.length() + ":";
                digest.update(length.getBytes(StandardCharsets.UTF_8));
                digest.update(value.getBytes(StandardCharsets.UTF_8));
            }
        }
        String finish() {
            StringBuilder out = new StringBuilder(64);
            for (byte b : digest.digest()) out.append(Integer.toHexString(256 + (b & 255)).substring(1));
            return out.toString();
        }
    }
}
