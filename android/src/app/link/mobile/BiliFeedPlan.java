package app.link.mobile;

import java.net.URI;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Objects;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Offline routing and selection. The caller validates media hosts and parses detail responses. */
public final class BiliFeedPlan {
    private BiliFeedPlan() {}

    public enum Kind { IMAGE_GALLERY, VIDEO_DYNAMIC, TEXT_ONLY, FORWARD_UNSUPPORTED, UNSUPPORTED }
    public enum Route { GALLERY_PREVIEW, VIDEO_CONFIRM, UNSUPPORTED }
    public enum ShareKind { DYNAMIC, VIDEO, SHORT_LINK, UNSUPPORTED }

    private static final String BV = "BV[A-Za-z0-9]{10}";
    private static final Pattern VIDEO = Pattern.compile("/video/(" + BV + "|av[0-9]{1,18})/?");
    private static final Pattern OPUS = Pattern.compile("/(?:opus|dynamic)/([0-9]{1,24})/?");
    private static final Pattern TIMELINE = Pattern.compile("/([0-9]{1,24})/?");

    private static String clean(String value) {
        return value == null ? "" : value.trim();
    }

    private static String identity(String value) {
        String id = clean(value);
        if (id.isEmpty()) throw new IllegalArgumentException("缺少稳定 ID");
        return id;
    }

    public static final class Share {
        public final ShareKind kind;
        public final String id;

        private Share(ShareKind kind, String id) {
            this.kind = kind;
            this.id = id;
        }
    }

    /** Exact authority (no credentials, empty port or non-default port), raw path only.
     * Query and fragment do not determine identity. Expand short links over HTTPS and recheck each hop. */
    public static Share classifyBiliShareUrl(String url) {
        Share rejected = new Share(ShareKind.UNSUPPORTED, "");
        URI uri;
        try {
            uri = URI.create(clean(url));
        } catch (IllegalArgumentException invalid) {
            return rejected;
        }
        boolean https = "https".equalsIgnoreCase(uri.getScheme());
        if ((!https && !"http".equalsIgnoreCase(uri.getScheme())) || uri.getHost() == null
                || uri.getRawUserInfo() != null) return rejected;
        String host = uri.getHost().toLowerCase(Locale.ROOT);
        String authority = uri.getRawAuthority();
        if (!host.equalsIgnoreCase(authority)
                && !(host + (https ? ":443" : ":80")).equalsIgnoreCase(authority)) return rejected;
        String path = uri.getRawPath();
        if (host.equals("b23.tv") || host.equals("bili2233.cn")) {
            return path.matches("/[A-Za-z0-9_-]{1,128}/?")
                    ? new Share(ShareKind.SHORT_LINK, "") : rejected;
        }
        boolean timeline = host.equals("t.bilibili.com");
        if (!timeline && !host.matches("(?:(?:www|m)\\.)?bilibili\\.com")) return rejected;
        Matcher post = (timeline ? TIMELINE : OPUS).matcher(path);
        if (post.matches()) return new Share(ShareKind.DYNAMIC, post.group(1));
        Matcher video = VIDEO.matcher(path);
        return !timeline && video.matches() ? new Share(ShareKind.VIDEO, video.group(1)) : rejected;
    }

    public static final class FeedEntry {
        public final String dynamicId, authorMid, title, videoBvid;
        public final Long videoCid;
        public final Kind kind;
        public final List<String> imageUrls;
        public final boolean available;

        public FeedEntry(String dynamicId, String authorMid, String title, Kind kind,
                         List<String> imageUrls, String videoBvid, Long videoCid, boolean available) {
            this.dynamicId = identity(dynamicId);
            this.authorMid = clean(authorMid);
            this.title = clean(title);
            this.kind = Objects.requireNonNull(kind);
            this.videoBvid = clean(videoBvid);
            this.videoCid = videoCid;
            this.available = available;
            this.imageUrls = kind == Kind.IMAGE_GALLERY && this.videoBvid.isEmpty() && imageUrls != null
                    ? Collections.unmodifiableList(new ArrayList<>(imageUrls)) : Collections.emptyList();
        }

        /** Original zero-based index, independent of preview filters. Caller supplies the extension. */
        public String imageFileStem(int index) {
            if (index < 0 || index >= imageUrls.size()) throw new IndexOutOfBoundsException();
            String name = title.replaceAll("[\\p{Cntrl}\\\\/:*?\"<>|]+", "_")
                    .replaceAll("^[. ]+|[. ]+$", "");
            if (name.codePointCount(0, name.length()) > 48) name = name.substring(0, name.offsetByCodePoints(0, 48));
            return (name.isEmpty() ? "动态" : name) + "_" + dynamicId.replaceAll("[^A-Za-z0-9_-]", "_")
                    + "_" + String.format(Locale.ROOT, "%03d", index + 1);
        }
    }

    public static final class Decision {
        public final Route route;
        public final String reason, videoBvid;
        public final List<String> imageUrls;

        private Decision(Route route, FeedEntry entry, String reason) {
            this.route = route;
            this.reason = reason;
            videoBvid = route == Route.VIDEO_CONFIRM ? entry.videoBvid : "";
            imageUrls = route == Route.GALLERY_PREVIEW ? entry.imageUrls : Collections.emptyList();
        }
    }

    public static Decision routeOf(FeedEntry entry) {
        if (!entry.available) return new Decision(Route.UNSUPPORTED, entry, "动态已删除或当前无权查看");
        // A video identity wins even if an upstream adapter mislabels its cover as a gallery.
        if (entry.kind == Kind.VIDEO_DYNAMIC || !entry.videoBvid.isEmpty()) {
            if (!entry.videoBvid.matches(BV)) return new Decision(Route.UNSUPPORTED, entry, "缺少有效视频编号");
            return new Decision(Route.VIDEO_CONFIRM, entry, "");
        }
        if (entry.kind == Kind.IMAGE_GALLERY) {
            for (String url : entry.imageUrls) {
                if (!clean(url).isEmpty()) return new Decision(Route.GALLERY_PREVIEW, entry, "");
            }
            return new Decision(Route.UNSUPPORTED, entry, "没有可下载的图片");
        }
        return new Decision(Route.UNSUPPORTED, entry, entry.kind == Kind.TEXT_ONLY
                ? "纯文字动态没有可下载的媒体" : "暂不支持此类动态，请查看原帖");
    }

    /** Immutable. Preserve every original slot, including duplicate URLs. Blank slots are unavailable. */
    public static final class GallerySelection {
        private final List<String> urls;
        private final Set<Integer> available, selected;

        public GallerySelection(List<String> urls) {
            this.urls = Collections.unmodifiableList(new ArrayList<>(urls));
            Set<Integer> valid = new LinkedHashSet<>();
            for (int i = 0; i < urls.size(); i++) if (!clean(urls.get(i)).isEmpty()) valid.add(i);
            available = Collections.unmodifiableSet(valid);
            selected = available;
        }

        private GallerySelection(List<String> urls, Set<Integer> available, Set<Integer> selected) {
            this.urls = urls;
            this.available = Collections.unmodifiableSet(available);
            this.selected = Collections.unmodifiableSet(selected);
        }

        public int originalCount() { return urls.size(); }
        public int unavailableCount() { return urls.size() - available.size(); }
        public Set<Integer> selectedIndices() { return selected; }

        public GallerySelection markUnavailable(Set<Integer> indices) {
            Set<Integer> valid = new LinkedHashSet<>(available);
            valid.removeAll(indices);
            Set<Integer> keep = new LinkedHashSet<>(selected);
            keep.retainAll(valid);
            return new GallerySelection(urls, valid, keep);
        }

        public GallerySelection invertSelection() {
            Set<Integer> next = new LinkedHashSet<>(available);
            next.removeAll(selected);
            return new GallerySelection(urls, available, next);
        }

        public GallerySelection selectOnly(Set<Integer> indices) {
            Set<Integer> next = new LinkedHashSet<>(available);
            next.retainAll(indices);
            return new GallerySelection(urls, available, next);
        }

        public GallerySelection selectFailedOnly(Set<Integer> failed) { return selectOnly(failed); }
        public GallerySelection clearSelection() { return selectOnly(Collections.emptySet()); }

        public List<String> selectedUrlsInOrder() {
            List<String> result = new ArrayList<>();
            for (int i : selected) result.add(urls.get(i));
            return Collections.unmodifiableList(result);
        }
    }

    // All published rows, including previously replaced ones, share the same revocation flag.
    private static final class Access {
        volatile boolean expired;
    }

    public static final class Item {
        public final String key;
        private final String title, metaLine;
        private final boolean available;
        private final Access access;

        public Item(String key, String title, boolean available, String metaLine) {
            this(key, title, available, metaLine, new Access());
        }

        private Item(String key, String title, boolean available, String metaLine, Access access) {
            this.key = identity(key);
            this.title = clean(title);
            this.available = available;
            this.metaLine = clean(metaLine);
            this.access = access;
        }

        public boolean available() { return !access.expired && available; }
        public String metaLine() { return available() ? metaLine : ""; }
        public String displayTitle() {
            if (access.expired) return "需重新授权查看";
            return available ? (title.isEmpty() ? "未命名" : title) : "不可用";
        }

        @Override public String toString() { return available() ? "Item" : displayTitle(); }
    }

    /** One instance per list and authorization session. Pages are deltas, with explicit unavailable
     * tombstones. First arrival owns the row and page, latest accepted update supplies metadata. */
    public static final class PagedSelection {
        private final Map<String, Item> rows = new LinkedHashMap<>();
        private final Map<Integer, List<String>> pages = new LinkedHashMap<>();
        private final Set<String> selected = new HashSet<>();
        private final Access access = new Access();
        private long generation;
        private int removed;

        public synchronized long generation() { return generation; }
        public synchronized int removedUnavailableSelectedCount() { return removed; }
        public synchronized List<Item> items() {
            return Collections.unmodifiableList(new ArrayList<>(rows.values()));
        }

        public synchronized boolean applyIfCurrent(long token, List<Item> page, int pageNumber) {
            if (access.expired || token != generation) return false;
            upsertPage(page, pageNumber);
            return true;
        }

        public synchronized void upsertPage(List<Item> pageItems, int pageNumber) {
            if (access.expired) return;
            if (pageNumber < 1) throw new IllegalArgumentException("页码从 1 开始");
            List<String> page = pages.computeIfAbsent(pageNumber, ignored -> new ArrayList<>());
            for (Item input : pageItems) {
                Item row = new Item(input.key, input.displayTitle(), input.available(), input.metaLine(), access);
                if (rows.put(row.key, row) == null) page.add(row.key);
                if (!row.available() && selected.remove(row.key)) removed++;
            }
        }

        public synchronized void setSelected(String key, boolean value) {
            Item row = rows.get(key);
            if (value && row != null && row.available()) selected.add(key);
            else selected.remove(key);
        }

        public synchronized void selectPage(int pageNumber) { changePage(pageNumber, true); }
        public synchronized void clearPage(int pageNumber) { changePage(pageNumber, false); }
        public synchronized void invertPage(int pageNumber) { changePage(pageNumber, null); }

        private void changePage(int number, Boolean value) {
            for (String key : pages.getOrDefault(number, Collections.emptyList())) {
                setSelected(key, value == null ? !selected.contains(key) : value);
            }
        }

        /** Submission snapshot follows display order, independent of click order. */
        public synchronized Set<String> selectedKeys() {
            Set<String> keys = new LinkedHashSet<>();
            for (Item row : rows.values()) if (row.available() && selected.contains(row.key)) keys.add(row.key);
            return Collections.unmodifiableSet(keys);
        }

        public synchronized int selectedCount() { return selected.size(); }

        public synchronized void onAuthExpired() {
            access.expired = true;
            generation++;
            selected.clear();
            rows.replaceAll((key, old) -> new Item(key, "", false, "", access));
        }
    }
}
