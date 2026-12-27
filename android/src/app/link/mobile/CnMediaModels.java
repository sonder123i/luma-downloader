package app.link.mobile;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;

/**
 * Shared pure-Java domain models for Douyin, Xiaohongshu and Kuaishou posts.
 * Temporary media URLs and Xiaohongshu share context stay in memory only and
 * are excluded from toString() and task persistence.
 */
public final class CnMediaModels {
    private CnMediaModels() {}

    public static final int MAX_ITEMS = 50;
    public static final int MAX_REDIRECTS = 6;
    public static final long HTML_LIMIT_BYTES = 4L * 1024 * 1024;
    public static final long MEDIA_LIMIT_BYTES = 256L * 1024 * 1024;
    public static final int MAX_JSON_DEPTH = 48;

    public enum Site {
        DOUYIN("douyin", "抖音"),
        XIAOHONGSHU("xiaohongshu", "小红书"),
        KUAISHOU("kuaishou", "快手");

        public final String key;
        public final String label;

        Site(String key, String label) {
            this.key = key;
            this.label = label;
        }

        public static Site fromKey(String key) {
            if (key == null) return null;
            for (Site s : values()) {
                if (s.key.equals(key)) return s;
            }
            return null;
        }
    }

    public enum PostType {
        VIDEO("video", "视频"),
        GALLERY("gallery", "图集"),
        UNKNOWN("unknown", "待定");

        public final String key;
        public final String label;

        PostType(String key, String label) {
            this.key = key;
            this.label = label;
        }
    }

    public enum MediaKind {
        VIDEO("video", "视频", "video/", ".mp4"),
        IMAGE("image", "图片", "image/", ".jpg"),
        LIVE("live", "实况", "video/", ".mp4"),
        AUDIO("audio", "背景音乐", "audio/", ".mp3");

        public final String key;
        public final String label;
        public final String mimeFamily;
        public final String defaultExt;

        MediaKind(String key, String label, String mimeFamily, String defaultExt) {
            this.key = key;
            this.label = label;
            this.mimeFamily = mimeFamily;
            this.defaultExt = defaultExt;
        }
    }

    /** Fixed, displayable error codes that never echo raw URLs, cookies or tokens. */
    public static final class CnMediaError extends Exception {
        public enum Code {
            INVALID_URL,
            SHORT_RESOLVE_FAILED,
            BLOCKED_HOST,
            PAGE_ACCESS,
            LOGIN_REQUIRED,
            CAPTCHA_REQUIRED,
            CONTEXT_REQUIRED,
            RATE_LIMITED,
            NOT_FOUND,
            NO_DATA,
            ID_MISMATCH,
            CONFLICT,
            NO_MEDIA,
            UNSUPPORTED_STREAM,
            TOO_MANY,
            SELECTION_CHANGED,
            MEDIA_FAILED,
            MEDIA_TYPE,
            MEDIA_TOO_LARGE,
            MEDIA_EMPTY,
            RANGE_MISMATCH,
            CANCELLED,
            NETWORK_ERROR
        }

        public final Code code;
        public final int retryAfterSec;

        public CnMediaError(Code code, String message) {
            this(code, message, 0);
        }

        public CnMediaError(Code code, String message, int retryAfterSec) {
            super(message);
            this.code = code;
            this.retryAfterSec = Math.max(0, Math.min(retryAfterSec, 300));
        }

        @Override public String toString() {
            return "CnMediaError{" + code + ", retryAfter=" + retryAfterSec + "}";
        }
    }

    /**
     * Recognised reference before or after short-link resolution.
     * Short links carry isShort=true and empty postId until resolved.
     * contextUrl (e.g., Xiaohongshu xsec_token) lives in memory only.
     */
    public static final class PostRef {
        public final Site site;
        public final boolean isShort;
        public final String postId;
        public final String requestUrl;
        public final String canonicalUrl;
        public final PostType hintType;
        /** Memory-only share context (never persisted, never logged in toString). */
        public final String contextUrl;

        public PostRef(Site site, boolean isShort, String postId, String requestUrl,
                       String canonicalUrl, PostType hintType, String contextUrl) {
            this.site = site;
            this.isShort = isShort;
            this.postId = postId == null ? "" : postId;
            this.requestUrl = requestUrl == null ? "" : requestUrl;
            this.canonicalUrl = canonicalUrl == null ? "" : canonicalUrl;
            this.hintType = hintType == null ? PostType.UNKNOWN : hintType;
            this.contextUrl = (contextUrl == null || contextUrl.isEmpty()) ? null : contextUrl;
        }

        /** Stable dedup key: canonical post identity once known, else normalized short URL. */
        public String dedupKey() {
            if (!isShort && !postId.isEmpty()) {
                return site.key + ":" + postId;
            }
            return site.key + ":short:" + canonicalUrl;
        }

        public boolean hasContext() {
            return contextUrl != null && !contextUrl.isEmpty();
        }

        @Override public String toString() {
            return "PostRef{site=" + site.key + ", short=" + isShort
                    + ", postId=" + postId + ", type=" + hintType.key
                    + ", hasContext=" + hasContext() + "}";
        }
    }

    /** One ordered media item belonging to a resolved Post. */
    public static final class MediaItem {
        public final String stableId;
        public final int ordinal;
        public final MediaKind kind;
        public final String title;
        public final int width;
        public final int height;
        public final String qualityLabel;
        public final String mimeHint;
        /** Memory-only ordered candidate URLs; never logged or persisted. */
        public final List<String> candidates;

        public MediaItem(String stableId, int ordinal, MediaKind kind, String title,
                         int width, int height, String qualityLabel, String mimeHint,
                         List<String> candidates) {
            this.stableId = stableId;
            this.ordinal = ordinal;
            this.kind = kind;
            this.title = title;
            this.width = Math.max(0, width);
            this.height = Math.max(0, height);
            this.qualityLabel = qualityLabel == null ? "" : qualityLabel;
            this.mimeHint = mimeHint == null ? "" : mimeHint;
            this.candidates = Collections.unmodifiableList(new ArrayList<>(candidates));
        }

        /** Selection token matching Windows format: "<kind>.<ordinal>.<16-hex-digest>". */
        public String selection() {
            return kind.key + "." + ordinal + "." + stableId;
        }

        /** Thumbnail preview candidate for images (never returns video/audio URL). */
        public String previewImageUrl() {
            if (kind == MediaKind.IMAGE && !candidates.isEmpty()) {
                return candidates.get(0);
            }
            return "";
        }

        @Override public String toString() {
            return "MediaItem{" + selection() + ", title=" + title
                    + ", candidates=" + candidates.size() + "}";
        }
    }

    /** Fully resolved single post ready for preview and selection. */
    public static final class Post {
        public final PostRef ref;
        public final String title;
        public final String author;
        public final String coverUrl;
        public final long durationMs;
        public final PostType type;
        public final List<MediaItem> items;
        public final String notice;

        public Post(PostRef ref, String title, String author, String coverUrl,
                    long durationMs, PostType type, List<MediaItem> items, String notice) {
            this.ref = ref;
            this.title = title == null ? "" : title;
            this.author = author == null ? "" : author;
            this.coverUrl = coverUrl == null ? "" : coverUrl;
            this.durationMs = Math.max(0L, durationMs);
            this.type = type == null ? PostType.UNKNOWN : type;
            this.items = Collections.unmodifiableList(new ArrayList<>(items));
            this.notice = notice == null ? "" : notice;
        }

        public java.util.Set<String> missingImages(java.util.function.Predicate<MediaItem> blocked) {
            java.util.Set<String> selected = new java.util.LinkedHashSet<>();
            for (MediaItem item : items) {
                if (item.kind == MediaKind.IMAGE && !blocked.test(item)) selected.add(item.selection());
            }
            return selected;
        }

        public java.util.Set<String> selectGallery(java.util.Set<String> current, MediaKind kind) {
            java.util.Set<String> selected=new java.util.LinkedHashSet<>();
            for(MediaItem item:items) {
                if(kind==null ? !current.contains(item.selection()) : item.kind==kind)
                    selected.add(item.selection());
            }
            return selected;
        }

        public String displayTitle() {
            if (!title.isEmpty()) return title;
            return ref.site.label + type.label + (ref.postId.isEmpty() ? "" : " " + ref.postId);
        }

        public String durationLabel() {
            if (durationMs <= 0) return "";
            long sec = durationMs / 1000L;
            long h = sec / 3600L;
            long m = (sec % 3600L) / 60L;
            long s = sec % 60L;
            if (h > 0) return String.format(Locale.ROOT, "%d:%02d:%02d", h, m, s);
            return String.format(Locale.ROOT, "%02d:%02d", m, s);
        }
    }

    /** Concrete planned download entry for one selected MediaItem. */
    public static final class DownloadEntry {
        public final String taskId;
        public final Site site;
        public final String postId;
        public final String mediaId;
        public final String selection;
        public final int ordinal;
        public final MediaKind kind;
        public final String filename;
        public final String mimeFamily;
        public final String referer;
        /** Memory-only candidate URLs. */
        public final List<String> candidates;

        public DownloadEntry(String taskId, Site site, String postId, String mediaId,
                             String selection, int ordinal, MediaKind kind, String filename,
                             String mimeFamily, String referer, List<String> candidates) {
            this.taskId = taskId;
            this.site = site;
            this.postId = postId;
            this.mediaId = mediaId;
            this.selection = selection;
            this.ordinal = ordinal;
            this.kind = kind;
            this.filename = filename;
            this.mimeFamily = mimeFamily;
            this.referer = referer;
            this.candidates = Collections.unmodifiableList(new ArrayList<>(candidates));
        }

        @Override public String toString() {
            return "DownloadEntry{site=" + site.key + ", postId=" + postId
                    + ", selection=" + selection + ", filename=" + filename + "}";
        }
    }

    /** Immutable snapshot shared between preview confirmation and queue submission. */
    public static final class DownloadPlan {
        public final PostRef postRef;
        public final String title;
        public final PostType type;
        public final List<DownloadEntry> entries;
        public final int selectedCount;
        public final int hiddenSelectedCount;

        public DownloadPlan(PostRef postRef, String title, PostType type,
                            List<DownloadEntry> entries, int selectedCount,
                            int hiddenSelectedCount) {
            this.postRef = postRef;
            this.title = title;
            this.type = type;
            this.entries = Collections.unmodifiableList(new ArrayList<>(entries));
            this.selectedCount = selectedCount;
            this.hiddenSelectedCount = Math.max(0, hiddenSelectedCount);
        }

        public String workTaskKey() {
            return sha256Hex("cn:" + postRef.site.key + ":" + postRef.postId);
        }
    }

    public static String taskIdentity(Site site, String postId, MediaItem item, String outputMode) {
        String mode = (outputMode == null || outputMode.isEmpty()) ? "default" : outputMode;
        return sha256Hex("cn:" + site.key + ":" + postId + ":" + item.kind.key
                + ":" + item.ordinal + ":" + item.stableId + ":" + mode);
    }

    public static String sha256Hex(String value) {
        try {
            byte[] bytes = MessageDigest.getInstance("SHA-256")
                    .digest(value.getBytes(StandardCharsets.UTF_8));
            StringBuilder out = new StringBuilder(64);
            for (byte b : bytes) {
                out.append(String.format(Locale.ROOT, "%02x", b & 255));
            }
            return out.toString();
        } catch (Exception e) {
            throw new IllegalStateException("SHA-256 unavailable", e);
        }
    }

    public static String digest16(String value) {
        return sha256Hex(value).substring(0, 16);
    }
}
