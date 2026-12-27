package app.link.mobile;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.UUID;

/** Immutable preview. Submit against the current instance only, never the dialog's stale copy. */
public final class BiliOutputPlan {
    /** One instance per selected part. An interrupted or incomplete row stays selected. */
    static final class RowProgress {
        private final int requested;
        private int satisfied;
        RowProgress(int requested) {
            if (requested < 1) throw new IllegalArgumentException();
            this.requested = requested;
        }
        boolean blocked(String state) {
            if (state == null) return false;
            if ("saved".equals(state) || "queued".equals(state)) satisfied++;
            return true;
        }
        void submitted() { satisfied++; }
        boolean complete() { return satisfied == requested; }
    }

    public enum Mode {
        VIDEO("mp4"), AUDIO_ORIGINAL("m4a"), AUDIO_MP3("mp3");
        public final String format;
        Mode(String format) { this.format = format; }
        public boolean requiresEncoding() { return this == AUDIO_MP3; }
    }
    public enum Type { COVER, SUBTITLE, XML, ASS }
    public enum Status { FAILED, CANCELLED, PARTIAL_SUCCESS, COMPLETED }

    private static <T> List<T> freeze(List<T> values) {
        return Collections.unmodifiableList(new ArrayList<>(values));
    }

    public record Quality(String qualityId, String reason) {}

    public static Quality restoreQualityOrFallback(String requested, List<String> available) {
        String first = null;
        for (String id : available) {
            if (id == null || id.trim().isEmpty()) continue;
            if (id.equals(requested)) return new Quality(id, "");
            if (first == null) first = id;
        }
        return first == null ? new Quality(null, "当前没有可用画质，请重新解析")
                : new Quality(first, "原画质不可用，请确认替代画质 " + first);
    }

    /** Estimates are per mode. Refresh them when changing source or video quality. */
    public record Episode(String workKey, String episodeKey, String title,
                          Long videoBytes, Long originalBytes, Long mp3Bytes) {
        public Episode {
            if (workKey.trim().isEmpty() || episodeKey.trim().isEmpty()
                    || workKey.contains("/") || episodeKey.contains("/"))
                throw new IllegalArgumentException("分集标识无效");
        }
        public String key() { return workKey + "/" + episodeKey; }
    }

    public record Options(boolean cover, List<String> languages, boolean xml, boolean ass,
                          boolean embed, int areaPercent) {
        public Options {
            languages = freeze(languages);
            Set<String> seen = new HashSet<>();
            for (String language : languages) {
                if (!language.matches("[a-zA-Z0-9_-]{1,32}") || !seen.add(language.toLowerCase(Locale.ROOT)))
                    throw new IllegalArgumentException("字幕语言重复或无效");
            }
            if (embed && languages.isEmpty()) throw new IllegalArgumentException("请选择内嵌字幕语言");
            if (areaPercent != 10 && areaPercent != 25 && areaPercent != 50
                    && areaPercent != 75 && areaPercent != 100) throw new IllegalArgumentException("弹幕范围无效");
        }
    }

    public record Attachment(String key, Type type, String language, String filename) {
        public String label() {
            return switch (type) {
                case COVER -> "封面";
                case SUBTITLE -> "字幕语言 · " + BiliSubtitle.languageName(language);
                case XML -> "弹幕 XML";
                case ASS -> "弹幕 ASS";
            };
        }
    }

    public record Preview(String key, String filename, String format, String directory,
                          Long estimatedBytes, List<Attachment> attachments, boolean embed) {
        public Preview {
            attachments = freeze(attachments);
            if (estimatedBytes != null && estimatedBytes <= 0) estimatedBytes = null;
        }
        public String sizeLabel() { return estimatedBytes == null ? "待定" : estimatedBytes + " B"; }

        /** Results are cumulative for this episode. Missing receipts count as failed. */
        public Result evaluate(MainReceipt main, List<AttachmentReceipt> receipts, boolean cancelled) {
            Map<Attachment, AttachmentReceipt> byFile = new HashMap<>();
            Set<Attachment> expected = new HashSet<>(attachments);
            for (AttachmentReceipt receipt : receipts) {
                if (!expected.contains(receipt.attachment) || byFile.put(receipt.attachment, receipt) != null)
                    throw new IllegalArgumentException("附件回执重复或与预览不符");
            }
            List<Attachment> failed = new ArrayList<>();
            for (Attachment attachment : attachments) {
                AttachmentReceipt receipt = byFile.get(attachment);
                if (receipt == null || !receipt.success) failed.add(attachment);
            }
            Status status = cancelled ? Status.CANCELLED : !main.success ? Status.FAILED
                    : failed.isEmpty() ? Status.COMPLETED : Status.PARTIAL_SUCCESS;
            return new Result(status, main, failed);
        }
    }

    public record MainReceipt(boolean success, String sha256) {
        public MainReceipt {
            if (success) requireDigest(sha256);
        }
    }
    public record AttachmentReceipt(Attachment attachment, boolean success, String path, String sha256) {
        public AttachmentReceipt {
            if (success) {
                requireDigest(sha256);
                if (path == null || path.trim().isEmpty()) throw new IllegalArgumentException("附件路径缺失");
            }
        }
    }
    private static void requireDigest(String digest) {
        if (digest == null || !digest.matches("[0-9a-fA-F]{64}")) throw new IllegalArgumentException("摘要无效");
    }

    public record Result(Status status, MainReceipt main, List<Attachment> failed) {
        public Result { failed = freeze(failed); }
        public Retry retryOnlyFailedAttachments() {
            if (status != Status.PARTIAL_SUCCESS || !main.success)
                throw new IllegalStateException("当前状态不可补下附件");
            return new Retry(main.sha256, failed);
        }
    }
    public record Retry(String expectedMainSha256, List<Attachment> attachments) {
        public Retry {
            requireDigest(expectedMainSha256);
            attachments = freeze(attachments);
        }
        public boolean downloadMain() { return false; }
        /** Verify the actual published bytes before and after retry. */
        public void verifyMain(String actualSha256) {
            if (!expectedMainSha256.equalsIgnoreCase(actualSha256))
                throw new IllegalStateException("主文件摘要已变化，请核对文件");
        }
    }

    public final String planToken = UUID.randomUUID().toString();
    public final Mode mode;
    public final String qualityId;
    public final String savedVideoQualityId;
    public final String directory;
    public final Options options;
    public final List<Preview> previews;
    private final List<Episode> episodes;

    public BiliOutputPlan(String qualityId, String directory, Options options, List<Episode> episodes) {
        this(Mode.VIDEO, qualityId, directory, options, episodes);
    }

    private BiliOutputPlan(Mode mode, String saved, String directory, Options options, List<Episode> episodes) {
        this.mode = Objects.requireNonNull(mode);
        this.savedVideoQualityId = saved;
        this.qualityId = mode == Mode.VIDEO ? saved : null;
        for (String part : directory.split("/", -1)) {
            if (part.isEmpty() || !clean(part).equals(part)) throw new IllegalArgumentException("相对目录无效");
        }
        this.directory = directory;
        this.options = Objects.requireNonNull(options);
        this.episodes = freeze(episodes);
        this.previews = build();
    }

    public BiliOutputPlan withMode(Mode next) {
        return new BiliOutputPlan(next, savedVideoQualityId, directory, options, episodes);
    }
    public BiliOutputPlan withQuality(String id, List<Episode> refreshed) {
        return new BiliOutputPlan(mode, id, directory, options, refreshed);
    }
    public BiliOutputPlan withDirectory(String next) {
        return new BiliOutputPlan(mode, savedVideoQualityId, next, options, episodes);
    }
    public BiliOutputPlan withOptions(Options next) {
        return new BiliOutputPlan(mode, savedVideoQualityId, directory, next, episodes);
    }
    public BiliOutputPlan withEpisodes(List<Episode> next) {
        return new BiliOutputPlan(mode, savedVideoQualityId, directory, options, next);
    }
    public List<Preview> submit(String token) {
        if (!planToken.equals(token)) throw new IllegalStateException("输出计划已变更，请重新确认");
        if (previews.isEmpty() || (mode == Mode.VIDEO && (qualityId == null || qualityId.trim().isEmpty())))
            throw new IllegalStateException("请选择分集和可用画质");
        return previews;
    }

    private static String clean(String s) {
        return s.replaceAll("[\\\\/:*?\"<>|\\p{Cc}]", "_").replaceAll("^[. ]+|[. ]+$", "");
    }

    // Leave room for the longest sidecar suffix. Bound both UTF-16 units and UTF-8 bytes.
    private static String stem(String base, String suffix) {
        int end = 0, bytes = 0;
        while (end < base.length()) {
            int cp = base.codePointAt(end);
            int next = end + Character.charCount(cp);
            bytes += cp < 128 ? 1 : cp < 2048 ? 2 : cp < 65536 ? 3 : 4;
            if (next + suffix.length() > 83 || bytes + suffix.length() > 218) break;
            end = next;
        }
        return clean(base.substring(0, end)) + suffix;
    }

    private List<Preview> build() {
        List<Preview> rows = new ArrayList<>();
        Set<String> keys = new HashSet<>(), names = new HashSet<>();
        for (Episode ep : episodes) {
            String key = ep.key();
            if (!keys.add(key)) throw new IllegalArgumentException("分集重复");
            String base = clean(ep.title);
            if (base.isEmpty()) base = "未命名";
            if (base.matches("(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\\..*)?")) base = "_" + base;
            String name = stem(base, "");
            int number = rows.size() + 1;
            while (!names.add(name.toLowerCase(Locale.ROOT))) name = stem(base, " P" + number++);
            List<Attachment> files = new ArrayList<>();
            if (options.cover) files.add(new Attachment(key, Type.COVER, "", name + ".jpg"));
            for (String lang : options.languages)
                files.add(new Attachment(key, Type.SUBTITLE, lang, name + "." + lang + ".srt"));
            if (options.xml) files.add(new Attachment(key, Type.XML, "", name + ".xml"));
            if (options.ass) files.add(new Attachment(key, Type.ASS, "", name + ".ass"));
            Long size = switch (mode) {
                case VIDEO -> ep.videoBytes;
                case AUDIO_ORIGINAL -> ep.originalBytes;
                case AUDIO_MP3 -> ep.mp3Bytes;
            };
            rows.add(new Preview(key, name + "." + mode.format, mode.format, directory, size,
                    files, mode == Mode.VIDEO && options.embed));
        }
        return freeze(rows);
    }
}
