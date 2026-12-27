package app.link.mobile;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.concurrent.atomic.AtomicLong;

/**
 * Pure-JDK PGC/season episode metadata, canonical ordering and selection plan model.
 *
 * <p>Stable episode identity is {@code seasonId:epId} (never title or cid alone);
 * the download identity additionally binds the current {@code cid}. Cross-season
 * entries are ignored by a season-bound {@link SeasonSelection}. Restricted items
 * can never be selected and are auto-removed with a counter when a refresh marks
 * them restricted. Methods on {@code SeasonSelection} are synchronized.</p>
 */
public final class BiliSeasonEpPlan {
    private static final int MAX_UNDO_STEPS = 20;
    private static final AtomicLong NEXT_REQUEST_TOKEN = new AtomicLong();

    private BiliSeasonEpPlan() {}

    public enum Kind { MAIN, SP, OTHER, PREVIEW }

    /** Immutable season episode record. Non-main episodeNo uses 0 or negative by convention. */
    public static final class Ep {
        public final long seasonId;
        public final long epId;
        public final long cid;
        public final String title;
        public final String longTitle;
        public final String badge;
        public final int episodeNo;
        public final Kind kind;
        public final boolean restricted;
        public final String restrictionCode;

        public Ep(long seasonId, long epId, long cid, String title, String longTitle,
                  String badge, int episodeNo, Kind kind, boolean restricted,
                  String restrictionCode) {
            if (seasonId <= 0L) throw new IllegalArgumentException("seasonId 必须 > 0");
            if (epId <= 0L) throw new IllegalArgumentException("epId 必须 > 0");
            if (cid <= 0L) throw new IllegalArgumentException("cid 必须 > 0");
            if (kind == null) throw new IllegalArgumentException("kind 必填");
            String cleanTitle = normalize(title);
            if (cleanTitle == null) throw new IllegalArgumentException("title 必填");
            if (kind == Kind.MAIN && episodeNo <= 0) {
                throw new IllegalArgumentException("MAIN 正片 episodeNo 必须 > 0");
            }
            String code = normalize(restrictionCode);
            boolean lockedByCode = "needVip".equalsIgnoreCase(code) || "needLogin".equalsIgnoreCase(code);
            this.seasonId = seasonId;
            this.epId = epId;
            this.cid = cid;
            this.title = cleanTitle;
            this.longTitle = normalize(longTitle);
            this.badge = normalize(badge);
            this.episodeNo = episodeNo;
            this.kind = kind;
            this.restricted = restricted || lockedByCode;
            this.restrictionCode = code;
        }

        public Ep(long seasonId, long epId, long cid, String title, String longTitle,
                  String badge, int episodeNo, Kind kind, boolean restricted) {
            this(seasonId, epId, cid, title, longTitle, badge, episodeNo, kind, restricted, null);
        }

        public long seasonId() {
            return seasonId;
        }

        public long epId() {
            return epId;
        }

        public long cid() {
            return cid;
        }

        public String title() {
            return title;
        }

        public String longTitle() {
            return longTitle;
        }

        public String badge() {
            return badge;
        }

        public int episodeNo() {
            return episodeNo;
        }

        public Kind kind() {
            return kind;
        }

        public boolean restricted() {
            return restricted;
        }

        public String restrictionCode() {
            return restrictionCode;
        }

        public boolean needsVip() {
            return "needVip".equalsIgnoreCase(restrictionCode);
        }

        public boolean needsLogin() {
            return "needLogin".equalsIgnoreCase(restrictionCode);
        }

        /** Stable PGC episode key; epId is stable across cid re-edits. */
        public String stableKey() {
            return seasonId + ":" + epId;
        }

        /** Download identity binds stable episode identity to the current track cid. */
        public String downloadIdentity() {
            return seasonId + ":" + epId + ":" + cid;
        }
    }

    /** Immutable download plan item carrying the selected episode's current cid. */
    public static final class DownloadItem {
        public final long epId;
        public final long cid;
        public final long seasonId;
        public final String stableKey;
        public final String downloadIdentity;

        DownloadItem(Ep ep) {
            this.epId = ep.epId;
            this.cid = ep.cid;
            this.seasonId = ep.seasonId;
            this.stableKey = ep.stableKey();
            this.downloadIdentity = ep.downloadIdentity();
        }

        public long epId() {
            return epId;
        }

        public long cid() {
            return cid;
        }

        public long seasonId() {
            return seasonId;
        }

        public String stableKey() {
            return stableKey;
        }

        public String downloadIdentity() {
            return downloadIdentity;
        }
    }

    /**
     * Canonical order: MAIN (episodeNo asc, then epId asc) -> SP -> OTHER -> PREVIEW;
     * non-main groups sort by epId asc, then seasonId asc. Duplicate seasonId:epId rows
     * keep the preferred row: non-restricted first, then larger cid (newer source), then
     * a deterministic metadata tie-break so reversed/overlapping pages produce the same
     * list regardless of arrival order.
     */
    public static List<Ep> sortCanonical(List<Ep> eps) {
        if (eps == null || eps.isEmpty()) return Collections.emptyList();
        Map<String, Ep> unique = new LinkedHashMap<>();
        for (Ep ep : eps) {
            if (ep == null) continue;
            String key = ep.stableKey();
            Ep existing = unique.get(key);
            if (existing == null || prefer(ep, existing) < 0) unique.put(key, ep);
        }
        List<Ep> out = new ArrayList<>(unique.values());
        out.sort((a, b) -> {
            int c = Integer.compare(groupRank(a.kind), groupRank(b.kind));
            if (c != 0) return c;
            if (a.kind == Kind.MAIN) {
                c = Integer.compare(a.episodeNo, b.episodeNo);
                if (c != 0) return c;
            }
            c = Long.compare(a.epId, b.epId);
            if (c != 0) return c;
            return Long.compare(a.seasonId, b.seasonId);
        });
        return Collections.unmodifiableList(out);
    }

    private static int groupRank(Kind kind) {
        switch (kind) {
            case MAIN: return 0;
            case SP: return 1;
            case OTHER: return 2;
            case PREVIEW: return 3;
            default: return 4;
        }
    }

    /** Total preference order for duplicate stableKey rows; negative means a is preferred. */
    private static int prefer(Ep a, Ep b) {
        int c = Boolean.compare(a.restricted, b.restricted);
        if (c != 0) return c;
        c = Long.compare(b.cid, a.cid); // larger cid preferred
        if (c != 0) return c;
        c = Integer.compare(groupRank(a.kind), groupRank(b.kind));
        if (c != 0) return c;
        c = Integer.compare(a.episodeNo, b.episodeNo);
        if (c != 0) return c;
        c = compareNullable(a.title, b.title);
        if (c != 0) return c;
        c = compareNullable(a.longTitle, b.longTitle);
        if (c != 0) return c;
        c = compareNullable(a.badge, b.badge);
        if (c != 0) return c;
        c = compareNullable(a.restrictionCode, b.restrictionCode);
        if (c != 0) return c;
        c = Long.compare(a.epId, b.epId);
        if (c != 0) return c;
        return Long.compare(a.seasonId, b.seasonId);
    }

    private static int compareNullable(String a, String b) {
        if (a == null && b == null) return 0;
        if (a == null) return 1;
        if (b == null) return -1;
        return a.compareTo(b);
    }

    private static String normalize(String value) {
        if (value == null) return null;
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }

    /**
     * Season-bound thread-safe selection session.
     * Selection changes push snapshots for bounded undo; restricted rows cannot be selected.
     */
    public static final class SeasonSelection {
        private final long seasonId;
        private final LinkedHashMap<String, Ep> episodes = new LinkedHashMap<>();
        private final LinkedHashSet<Long> selected = new LinkedHashSet<>();
        private final ArrayDeque<Set<Long>> undoStack = new ArrayDeque<>();
        private long generation;
        private int ignoredForeignCount;
        private int removedRestrictedCount;

        public SeasonSelection(long seasonId) {
            if (seasonId <= 0L) throw new IllegalArgumentException("seasonId 必须 > 0");
            this.seasonId = seasonId;
        }

        public long seasonId() {
            return seasonId;
        }

        public synchronized long beginRequest() {
            // Process-global token prevents a stale token from another season's new
            // SeasonSelection instance from colliding with a fresh session token.
            generation = NEXT_REQUEST_TOKEN.incrementAndGet();
            return generation;
        }

        /**
         * Applies a page only for the current request token and this session's season.
         * Stale token or mismatched page season returns false without changing any state.
         */
        public synchronized boolean applyPage(long token, List<Ep> page, long pageSeasonId) {
            if (token <= 0L || token != generation || pageSeasonId != seasonId) return false;
            if (page == null) return true;
            for (Ep incoming : page) {
                if (incoming == null) continue;
                if (incoming.seasonId != seasonId) {
                    ignoredForeignCount++;
                    continue;
                }
                String key = incoming.stableKey();
                Ep existing = episodes.get(key);
                if (existing == null) {
                    episodes.put(key, incoming);
                    if (incoming.restricted) selected.remove(incoming.epId);
                    continue;
                }
                Ep chosen;
                if (incoming.cid == existing.cid) {
                    // Same cid is a metadata/access refresh; newer page wins.
                    chosen = incoming;
                } else {
                    chosen = prefer(incoming, existing) < 0 ? incoming : existing;
                }
                if (chosen == existing) {
                    if (existing.restricted) selected.remove(existing.epId);
                    continue;
                }
                episodes.put(key, chosen);
                if (incoming.restricted && selected.remove(incoming.epId)) {
                    removedRestrictedCount++;
                }
            }
            return true;
        }

        public synchronized List<Ep> episodes() {
            return sortCanonical(new ArrayList<>(episodes.values()));
        }

        public synchronized int size() {
            return episodes.size();
        }

        public synchronized boolean isSelectable(long epId) {
            Ep ep = find(epId);
            return ep != null && !ep.restricted;
        }

        public synchronized boolean isSelected(long epId) {
            Ep ep = find(epId);
            return ep != null && !ep.restricted && selected.contains(epId);
        }

        /** Selects/deselects one selectable episode by stable epId. */
        public synchronized boolean setSelected(long epId, boolean checked) {
            Ep ep = find(epId);
            if (ep == null) return false;
            if (checked) {
                if (ep.restricted) return false;
                if (selected.contains(epId)) return true;
                pushUndo();
                selected.add(epId);
                return true;
            }
            if (!selected.contains(epId)) return false;
            pushUndo();
            selected.remove(epId);
            return true;
        }

        /**
         * Selects a replacement set from a range expression like "1-3,8". Numbers refer
         * to MAIN episodeNo values only (SP/PREVIEW never count toward 话数). The whole
         * expression is validated atomically; invalid syntax or out-of-range numbers set
         * a Chinese error in errorOut and leave selection untouched. Restricted MAIN rows
         * inside a valid range are skipped because they are not selectable.
         */
        public synchronized boolean selectRangeByCanonicalPosition(String rangeSpec, StringBuilder errorOut) {
            if (errorOut != null) errorOut.setLength(0);
            TreeMap<Integer, Integer> mainCounts = new TreeMap<>();
            for (Ep ep : episodes.values()) {
                if (ep.kind == Kind.MAIN) {
                    mainCounts.merge(ep.episodeNo, 1, Integer::sum);
                }
            }
            if (mainCounts.isEmpty()) {
                setError(errorOut, "当前番剧没有可选择的 MAIN 正片集数");
                return false;
            }
            if (rangeSpec == null || rangeSpec.trim().isEmpty()) {
                setError(errorOut, "集数范围为空，请输入如 1-3,8");
                return false;
            }
            List<int[]> ranges = new ArrayList<>();
            String[] parts = rangeSpec.split(",", -1);
            for (String raw : parts) {
                String part = raw == null ? "" : raw.trim();
                if (part.isEmpty()) {
                    setError(errorOut, "集数范围包含空项：" + rangeSpec.trim());
                    return false;
                }
                int dash = part.indexOf('-');
                if (dash >= 0) {
                    if (part.indexOf('-', dash + 1) >= 0) {
                        setError(errorOut, "非法集数范围：" + part);
                        return false;
                    }
                    int start = parsePositiveInt(part.substring(0, dash).trim());
                    int end = parsePositiveInt(part.substring(dash + 1).trim());
                    if (start <= 0 || end <= 0) {
                        setError(errorOut, "非法集数范围：" + part);
                        return false;
                    }
                    if (start > end) {
                        setError(errorOut, "集数范围起止倒置：" + part);
                        return false;
                    }
                    ranges.add(new int[]{start, end});
                } else {
                    int single = parsePositiveInt(part);
                    if (single <= 0) {
                        setError(errorOut, "非法正片集数：" + part);
                        return false;
                    }
                    ranges.add(new int[]{single, single});
                }
            }
            int minMain = mainCounts.firstKey();
            int maxMain = mainCounts.lastKey();
            for (int[] range : ranges) {
                long expected = (long) range[1] - (long) range[0] + 1L;
                long covered = 0L;
                for (Integer no : mainCounts.keySet()) {
                    if (no >= range[0] && no <= range[1]) covered++;
                }
                if (covered != expected) {
                    String span = range[0] == range[1] ? String.valueOf(range[0])
                            : range[0] + "-" + range[1];
                    setError(errorOut, "正片集数范围 " + span
                            + " 超出正片范围或包含不存在的集数（正片范围 " + minMain + "-" + maxMain + "）");
                    return false;
                }
            }
            LinkedHashSet<Long> next = new LinkedHashSet<>();
            for (Ep ep : episodes()) {
                if (ep.kind != Kind.MAIN || ep.restricted) continue;
                for (int[] range : ranges) {
                    if (ep.episodeNo >= range[0] && ep.episodeNo <= range[1]) {
                        next.add(ep.epId);
                        break;
                    }
                }
            }
            if (!next.equals(selected)) {
                pushUndo();
                selected.clear();
                selected.addAll(next);
            }
            return true;
        }

        public synchronized void clear() {
            if (selected.isEmpty()) return;
            pushUndo();
            selected.clear();
        }

        public synchronized boolean undo() {
            if (undoStack.isEmpty()) return false;
            Set<Long> previous = undoStack.removeLast();
            selected.clear();
            for (Long epId : previous) {
                Ep ep = find(epId);
                if (ep != null && !ep.restricted) selected.add(epId);
            }
            return true;
        }

        public synchronized boolean canSubmit() {
            for (Long epId : selected) {
                Ep ep = find(epId);
                if (ep != null && !ep.restricted) return true;
            }
            return false;
        }

        /** Immutable selected epIds (only present, non-restricted rows). */
        public synchronized Set<Long> selectedEpIds() {
            LinkedHashSet<Long> out = new LinkedHashSet<>();
            for (Ep ep : episodes()) {
                if (!ep.restricted && selected.contains(ep.epId)) out.add(ep.epId);
            }
            return Collections.unmodifiableSet(out);
        }

        /** Download items in canonical order with each epId bound to its current cid. */
        public synchronized List<DownloadItem> toDownloadPlan() {
            List<DownloadItem> out = new ArrayList<>();
            for (Ep ep : episodes()) {
                if (!ep.restricted && selected.contains(ep.epId)) {
                    out.add(new DownloadItem(ep));
                }
            }
            return Collections.unmodifiableList(out);
        }

        public synchronized int ignoredForeignCount() {
            return ignoredForeignCount;
        }

        public synchronized int removedRestrictedCount() {
            return removedRestrictedCount;
        }

        public synchronized int undoDepth() {
            return undoStack.size();
        }

        private Ep find(long epId) {
            for (Ep ep : episodes.values()) {
                if (ep.epId == epId) return ep;
            }
            return null;
        }

        private void pushUndo() {
            if (undoStack.size() >= MAX_UNDO_STEPS) undoStack.removeFirst();
            undoStack.addLast(new LinkedHashSet<>(selected));
        }

        private static void setError(StringBuilder errorOut, String message) {
            if (errorOut == null) return;
            errorOut.setLength(0);
            errorOut.append(message);
        }

        private static int parsePositiveInt(String value) {
            if (value == null || value.isEmpty()) return -1;
            for (int i = 0; i < value.length(); i++) {
                char c = value.charAt(i);
                if (c < '0' || c > '9') return -1;
            }
            try {
                long parsed = Long.parseLong(value);
                if (parsed <= 0L || parsed > Integer.MAX_VALUE) return -1;
                return (int) parsed;
            } catch (NumberFormatException invalid) {
                return -1;
            }
        }
    }
}
