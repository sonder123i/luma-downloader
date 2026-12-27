package app.link.mobile;

import java.net.URI;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * Pure-JDK playlist entry, selection, output preference and incremental plan model for S10.
 *
 * <p>No network, Android or JSON dependency is used. Entries are immutable and keyed by a
 * stable platform id (never by display title). PlaylistSession methods are synchronized so
 * selections and late page callbacks remain consistent across UI/worker threads.</p>
 */
public final class MediaPlaylistPlan {
    private static final int MAX_FILENAME_ID_CHARS = 64;
    private static final int MAX_FILENAME_TITLE_CHARS = 80;
    private static final int MAX_FILENAME_BASE_CHARS = 120;
    private static final int MAX_WEBPAGE_URL_CHARS = 8192;

    private MediaPlaylistPlan() {}

    /** Immutable playlist entry. Unknown duration is -1; unknown size values are null. */
    public static final class Entry {
        public final String entryId;
        public final String title;
        public final long durationSeconds;
        public final String webpageUrl;
        public final boolean available;
        public final Map<String, Long> estimatedBytesByFormat;

        public Entry(String entryId, String title, long durationSeconds, String webpageUrl,
                     boolean available, Map<String, Long> estimatedBytesByFormat) {
            if (entryId == null || entryId.trim().isEmpty()) {
                throw new IllegalArgumentException("entryId 必填");
            }
            if (durationSeconds < -1L) {
                throw new IllegalArgumentException("durationSeconds 必须为 -1 或 >= 0");
            }
            String url = normalize(webpageUrl);
            if (url == null || url.length() > MAX_WEBPAGE_URL_CHARS) {
                throw new IllegalArgumentException("webpageUrl 无效");
            }
            URI uri;
            try {
                uri = URI.create(url);
            } catch (IllegalArgumentException invalid) {
                throw new IllegalArgumentException("webpageUrl 无效", invalid);
            }
            if (!"https".equalsIgnoreCase(uri.getScheme()) || uri.getHost() == null
                    || uri.getHost().isEmpty() || uri.getRawUserInfo() != null) {
                throw new IllegalArgumentException("webpageUrl 必须是 HTTPS 地址");
            }
            this.entryId = entryId.trim();
            this.title = normalize(title);
            this.durationSeconds = durationSeconds;
            this.webpageUrl = url;
            this.available = available;
            this.estimatedBytesByFormat = copyEstimatedBytes(estimatedBytesByFormat);
        }

        public String entryId() {
            return entryId;
        }

        public String title() {
            return title;
        }

        public long durationSeconds() {
            return durationSeconds;
        }

        public String webpageUrl() {
            return webpageUrl;
        }

        public boolean available() {
            return available;
        }

        public Map<String, Long> estimatedBytesByFormat() {
            return estimatedBytesByFormat;
        }

        /**
         * Looks up estimated bytes by mode key or common format keys. Missing, null or
         * non-positive values are returned as null so callers display "待定", never 0 B.
         */
        public Long estimatedBytesFor(FormatChoice mode) {
            if (mode == null || estimatedBytesByFormat == null) return null;
            for (String key : mode.sizeKeys()) {
                if (estimatedBytesByFormat.containsKey(key)) {
                    Long value = estimatedBytesByFormat.get(key);
                    return value != null && value > 0L ? value : null;
                }
            }
            return null;
        }
    }

    /** Mutually exclusive output modes with fixed extension and human description. */
    public enum FormatChoice {
        VIDEO_MP4("mp4", ".mp4", "优先视频 MP4 容器（合并兼容格式）"),
        VIDEO_BEST("best", ".mp4", "最佳可用画质"),
        AUDIO_M4A("m4a", ".m4a", "原音轨（M4A，不转码）"),
        AUDIO_MP3("mp3", ".mp3", "MP3 转码");

        private final String formatKey;
        private final String extension;
        private final String description;

        FormatChoice(String formatKey, String extension, String description) {
            this.formatKey = formatKey;
            this.extension = extension;
            this.description = description;
        }

        public String formatKey() {
            return formatKey;
        }

        public String extension() {
            return extension;
        }

        public String description() {
            return description;
        }

        public boolean isAudio() {
            return this == AUDIO_M4A || this == AUDIO_MP3;
        }

        List<String> sizeKeys() {
            switch (this) {
                case VIDEO_MP4:
                    return Arrays.asList("VIDEO_MP4", "video_mp4", "mp4", "MP4");
                case VIDEO_BEST:
                    return Arrays.asList("VIDEO_BEST", "video_best", "best", "BEST", "mp4", "MP4");
                case AUDIO_M4A:
                    return Arrays.asList("AUDIO_M4A", "audio_m4a", "m4a", "M4A");
                case AUDIO_MP3:
                    return Arrays.asList("AUDIO_MP3", "audio_mp3", "mp3", "MP3");
                default:
                    return Collections.emptyList();
            }
        }
    }

    /** Generated per-entry output preview: safe filename, label and optional size. */
    public static final class OutputSpec {
        public final Entry entry;
        public final FormatChoice mode;
        public final String qualityLabel;
        public final Long estimatedBytesOrNull;
        public final String fileName;

        public OutputSpec(Entry entry, FormatChoice mode, String qualityLabel, Long estimatedBytesOrNull) {
            if (entry == null) throw new IllegalArgumentException("entry 必填");
            if (mode == null) throw new IllegalArgumentException("mode 必填");
            this.entry = entry;
            this.mode = mode;
            String label = normalize(qualityLabel);
            this.qualityLabel = label == null ? mode.description() : label;
            this.estimatedBytesOrNull = estimatedBytesOrNull;
            this.fileName = buildFileName(entry, mode);
        }

        public static OutputSpec forEntry(Entry entry, FormatChoice mode) {
            if (entry == null) throw new IllegalArgumentException("entry 必填");
            if (mode == null) throw new IllegalArgumentException("mode 必填");
            return new OutputSpec(entry, mode, mode.description(), entry.estimatedBytesFor(mode));
        }

        public Entry entry() {
            return entry;
        }

        public FormatChoice mode() {
            return mode;
        }

        public String qualityLabel() {
            return qualityLabel;
        }

        public Long estimatedBytesOrNull() {
            return estimatedBytesOrNull;
        }

        public String fileName() {
            return fileName;
        }

        /** Unknown/absent/non-positive size always renders "待定", never "0 B". */
        public String sizeLabel() {
            if (estimatedBytesOrNull == null || estimatedBytesOrNull <= 0L) return "待定";
            long bytes = estimatedBytesOrNull;
            if (bytes < 1024L) return bytes + " B";
            if (bytes < 1024L * 1024L) return String.format(Locale.ROOT, "%.1f KB", bytes / 1024.0);
            if (bytes < 1024L * 1024L * 1024L) {
                return String.format(Locale.ROOT, "%.1f MB", bytes / (1024.0 * 1024.0));
            }
            return String.format(Locale.ROOT, "%.2f GB", bytes / (1024.0 * 1024.0 * 1024.0));
        }
    }

    /** Build a default OutputSpec using the entry's estimated size for the selected mode. */
    public static OutputSpec outputSpec(Entry entry, FormatChoice mode) {
        return OutputSpec.forEntry(entry, mode);
    }

    public static OutputSpec outputSpec(Entry entry, FormatChoice mode, String qualityLabel,
                                        Long estimatedBytesOrNull) {
        return new OutputSpec(entry, mode, qualityLabel, estimatedBytesOrNull);
    }

    /** Incremental plan result in playlist order. */
    public static final class PlanSummary {
        public final List<OutputSpec> toFetch;
        public final int skippedCompletedCount;
        public final int skippedUnavailableCount;

        PlanSummary(List<OutputSpec> toFetch, int skippedCompletedCount, int skippedUnavailableCount) {
            this.toFetch = Collections.unmodifiableList(new ArrayList<>(toFetch));
            this.skippedCompletedCount = skippedCompletedCount;
            this.skippedUnavailableCount = skippedUnavailableCount;
        }

        public List<OutputSpec> toFetch() {
            return toFetch;
        }

        public int skippedCompletedCount() {
            return skippedCompletedCount;
        }

        public int skippedUnavailableCount() {
            return skippedUnavailableCount;
        }
    }

    /**
     * Thread-safe playlist selection and incremental planning session.
     * {@code sourceListId} identifies the current playlist; a different non-null source
     * replaces the old page rows/selection. Stable entry ids deduplicate rows in order.
     */
    public static final class PlaylistSession {
        private final LinkedHashMap<String, Entry> entries = new LinkedHashMap<>();
        private final LinkedHashSet<String> selected = new LinkedHashSet<>();
        private Set<String> alreadyCompletedIds = Collections.emptySet();
        private Set<String> failedIds = Collections.emptySet();
        private String sourceListId;
        private long generation;
        private int removedUnavailableCount;
        private FormatChoice formatChoice = FormatChoice.VIDEO_BEST;

        public PlaylistSession() {}

        public PlaylistSession(Set<String> alreadyCompletedIds, Set<String> failedIds) {
            setIncrementalState(alreadyCompletedIds, failedIds);
        }

        public synchronized long beginLoad() {
            return ++generation;
        }

        /** Increments generation, clears current selection, and returns the new generation. */
        public synchronized long invalidate() {
            generation++;
            selected.clear();
            return generation;
        }

        public synchronized boolean applyIfCurrent(long token, List<Entry> page, String sourceListId) {
            if (token <= 0L || token != generation) return false;
            upsertPageLocked(page, sourceListId);
            return true;
        }

        public synchronized void upsertPage(List<Entry> page, String sourceListId) {
            upsertPageLocked(page, sourceListId);
        }

        private void upsertPageLocked(List<Entry> page, String sourceListId) {
            String nextSource = normalize(sourceListId);
            if (nextSource != null && this.sourceListId != null
                    && !nextSource.equals(this.sourceListId)) {
                entries.clear();
                selected.clear();
                removedUnavailableCount = 0;
            }
            if (nextSource != null) this.sourceListId = nextSource;
            if (page == null) return;
            for (Entry entry : page) {
                if (entry == null) continue;
                String id = entry.entryId;
                Entry previous = entries.get(id);
                if (previous != null && previous.available && !entry.available) {
                    if (selected.remove(id)) removedUnavailableCount++;
                }
                if (!entry.available) selected.remove(id);
                entries.put(id, entry);
            }
        }

        public synchronized boolean setSelected(String entryId, boolean checked) {
            if (entryId == null) return false;
            String id = entryId.trim();
            Entry entry = entries.get(id);
            if (entry == null) return false;
            if (checked) {
                if (!entry.available) return false;
                selected.add(id);
            } else {
                selected.remove(id);
            }
            return true;
        }

        public synchronized int selectAllAvailable() {
            selected.clear();
            for (Entry entry : entries.values()) {
                if (entry.available) selected.add(entry.entryId);
            }
            return selected.size();
        }

        /** Toggles only the supplied visible subset; hidden entries keep their state. */
        public synchronized int invertVisible(List<String> visibleIds) {
            if (visibleIds == null || visibleIds.isEmpty()) return 0;
            LinkedHashSet<String> visible = new LinkedHashSet<>();
            for (String id : visibleIds) {
                if (id != null) visible.add(id.trim());
            }
            int changed = 0;
            for (String id : visible) {
                Entry entry = entries.get(id);
                if (entry == null) continue;
                if (!entry.available) {
                    selected.remove(id);
                    continue;
                }
                if (!selected.remove(id)) {
                    selected.add(id);
                    changed++;
                } else {
                    changed++;
                }
            }
            return changed;
        }

        /** Clears selection without auto-selecting the first row. */
        public synchronized void clearSelection() {
            selected.clear();
        }

        public synchronized boolean isSelected(String entryId) {
            if (entryId == null) return false;
            String id = entryId.trim();
            Entry entry = entries.get(id);
            return entry != null && entry.available && selected.contains(id);
        }

        public synchronized int selectedCount() {
            int count = 0;
            for (Entry entry : entries.values()) {
                if (entry.available && selected.contains(entry.entryId)) count++;
            }
            return count;
        }

        public synchronized boolean canSubmit() {
            for (Entry entry : entries.values()) {
                if (entry.available && selected.contains(entry.entryId)) return true;
            }
            return false;
        }

        /** Returns immutable selected available entries in playlist order. */
        public synchronized List<Entry> selectedEntriesInOrder() {
            List<Entry> out = new ArrayList<>();
            for (Entry entry : entries.values()) {
                if (entry.available && selected.contains(entry.entryId)) out.add(entry);
            }
            return Collections.unmodifiableList(out);
        }

        public synchronized List<Entry> entries() {
            return Collections.unmodifiableList(new ArrayList<>(entries.values()));
        }

        public synchronized int size() {
            return entries.size();
        }

        public synchronized int removedUnavailableCount() {
            return removedUnavailableCount;
        }

        public synchronized String sourceListId() {
            return sourceListId;
        }

        public synchronized void setFormatChoice(FormatChoice mode) {
            if (mode != null) formatChoice = mode;
        }

        public synchronized FormatChoice formatChoice() {
            return formatChoice;
        }

        public synchronized void setIncrementalState(Set<String> alreadyCompletedIds, Set<String> failedIds) {
            this.alreadyCompletedIds = copyIds(alreadyCompletedIds);
            this.failedIds = copyIds(failedIds);
        }

        public synchronized Set<String> alreadyCompletedIds() {
            return alreadyCompletedIds;
        }

        public synchronized Set<String> failedIds() {
            return failedIds;
        }

        /**
         * Builds an ordered incremental plan for selected available rows in playlist order.
         * Non-null failedOnlyFilter restricts fetching to those failed ids (failed-only retry).
         * includeCompleted=false skips already completed ids; true re-fetches them.
         * skippedUnavailableCount counts unavailable rows present in the current page.
         */
        public synchronized PlanSummary planIncremental(boolean includeCompleted, Set<String> failedOnlyFilter) {
            return planIncremental(includeCompleted, failedOnlyFilter, formatChoice);
        }

        public synchronized PlanSummary planIncremental(boolean includeCompleted, Set<String> failedOnlyFilter,
                                                        FormatChoice mode) {
            FormatChoice chosen = mode == null ? formatChoice : mode;
            Set<String> failedFilter = failedOnlyFilter == null ? null : copyIds(failedOnlyFilter);
            List<OutputSpec> toFetch = new ArrayList<>();
            int skippedCompleted = 0;
            for (Entry entry : entries.values()) {
                if (!entry.available) continue;
                String id = entry.entryId;
                if (!selected.contains(id)) continue;
                if (failedFilter != null && !failedFilter.contains(id)) continue;
                if (!includeCompleted && alreadyCompletedIds.contains(id)) {
                    skippedCompleted++;
                    continue;
                }
                toFetch.add(outputSpec(entry, chosen));
            }
            int skippedUnavailable = 0;
            for (Entry entry : entries.values()) {
                if (!entry.available) skippedUnavailable++;
            }
            return new PlanSummary(toFetch, skippedCompleted, skippedUnavailable);
        }
    }

    private static Map<String, Long> copyEstimatedBytes(Map<String, Long> source) {
        if (source == null) return null;
        Map<String, Long> copy = new LinkedHashMap<>();
        for (Map.Entry<String, Long> entry : source.entrySet()) {
            if (entry.getKey() == null) continue;
            String key = entry.getKey().trim();
            if (key.isEmpty()) continue;
            copy.put(key, entry.getValue());
        }
        return Collections.unmodifiableMap(copy);
    }

    private static Set<String> copyIds(Set<String> source) {
        if (source == null || source.isEmpty()) return Collections.emptySet();
        LinkedHashSet<String> copy = new LinkedHashSet<>();
        for (String id : source) {
            if (id != null && !id.trim().isEmpty()) copy.add(id.trim());
        }
        return Collections.unmodifiableSet(copy);
    }

    private static String normalize(String value) {
        if (value == null) return null;
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }

    private static String buildFileName(Entry entry, FormatChoice mode) {
        String id = sanitizeComponent(entry.entryId, MAX_FILENAME_ID_CHARS);
        if (id == null) id = "item";
        String title = sanitizeComponent(entry.title, MAX_FILENAME_TITLE_CHARS);
        String base = title == null ? id : id + "_" + title;
        if (base.length() > MAX_FILENAME_BASE_CHARS) base = base.substring(0, MAX_FILENAME_BASE_CHARS);
        base = trimUnsafeEnds(base);
        if (base.isEmpty()) base = "item";
        if (base.length() > MAX_FILENAME_BASE_CHARS) {
            base = trimUnsafeEnds(base.substring(0, MAX_FILENAME_BASE_CHARS));
            if (base.isEmpty()) base = "item";
        }
        if (isReservedWindowsName(base)) base = "_" + base;
        return base + mode.extension();
    }

    private static String sanitizeComponent(String value, int maxChars) {
        if (value == null) return null;
        StringBuilder out = new StringBuilder(Math.min(value.length(), maxChars));
        boolean lastUnderscore = false;
        for (int i = 0; i < value.length() && out.length() < maxChars; i++) {
            char c = value.charAt(i);
            boolean forbidden = c == '\\' || c == '/' || c == ':' || c == '*' || c == '?'
                    || c == '"' || c == '<' || c == '>' || c == '|' || c < 0x20 || c == 0x7f;
            char mapped = forbidden || Character.isWhitespace(c) ? '_' : c;
            if (mapped == '_' && lastUnderscore) continue;
            out.append(mapped);
            lastUnderscore = mapped == '_';
        }
        String clean = trimUnsafeEnds(out.toString());
        if (clean.isEmpty()) return null;
        if (clean.length() > maxChars) clean = trimUnsafeEnds(clean.substring(0, maxChars));
        return clean.isEmpty() ? null : clean;
    }

    private static String trimUnsafeEnds(String value) {
        int start = 0;
        int end = value.length();
        while (start < end && isUnsafeEnd(value.charAt(start))) start++;
        while (end > start && isUnsafeEnd(value.charAt(end - 1))) end--;
        return value.substring(start, end);
    }

    private static boolean isUnsafeEnd(char c) {
        return c == '.' || c == ' ' || c == '_';
    }

    private static boolean isReservedWindowsName(String value) {
        if (value == null) return false;
        String upper = value.toUpperCase(Locale.ROOT).trim();
        int dot = upper.indexOf('.');
        String stem = (dot >= 0 ? upper.substring(0, dot) : upper).trim();
        if (stem.equals("CON") || stem.equals("PRN") || stem.equals("AUX") || stem.equals("NUL")) {
            return true;
        }
        if (stem.length() == 4 && (stem.startsWith("COM") || stem.startsWith("LPT"))) {
            char digit = stem.charAt(3);
            return digit >= '1' && digit <= '9';
        }
        return false;
    }
}
