package app.link.mobile;

import java.net.URI;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.TreeSet;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** One session per input row. All calls, including result delivery, run on the UI thread. */
public final class BiliSelectionSession {
    private static final Pattern WORK = Pattern.compile("(?i)(BV[0-9a-z]+|av[0-9]+)");
    private static final Pattern ITEM = Pattern.compile(
            "[pP]?\\s*([0-9]+)(?:\\s*[-－–—~～]\\s*[pP]?\\s*([0-9]+))?");

    private static String normalize(String id) {
        if (id == null || !WORK.matcher(id).matches()) throw new IllegalArgumentException("作品编号无效");
        if (id.regionMatches(true, 0, "BV", 0, 2)) return "BV" + id.substring(2);
        String digits = id.substring(2).replaceFirst("^0+", "");
        if (digits.isEmpty()) throw new IllegalArgumentException("作品编号无效");
        return "av" + digits;
    }

    public static final class Link {
        public final String workId, error;
        public final int page; // -1 means no explicit p.
        public final boolean needsExpansion;

        private Link(String workId, int page, String error, boolean needsExpansion) {
            this.workId = workId;
            this.page = page;
            this.error = error;
            this.needsExpansion = needsExpansion;
        }
    }

    /** No network or stored URL. Resolve short links and av aliases upstream before merging. */
    public static Link parseLink(String input) {
        Link bad = new Link("", -1, "作品链接无效", false);
        String text = input == null ? "" : input.trim();
        try {
            if (WORK.matcher(text).matches()) return new Link(normalize(text), -1, "", false);
            URI uri = URI.create(text.contains("://") ? text : "https://" + text);
            if (!"https".equalsIgnoreCase(uri.getScheme()) && !"http".equalsIgnoreCase(uri.getScheme())) return bad;
            if (uri.getHost() == null || uri.getRawUserInfo() != null) return bad;
            String host = uri.getHost().toLowerCase(Locale.ROOT);
            if (host.equals("b23.tv") || host.equals("www.b23.tv")) {
                return new Link("", -1, "需展开短链", true);
            }
            if (!host.equals("bilibili.com") && !host.endsWith(".bilibili.com")) return bad;
            String path = uri.getRawPath();
            if (!path.startsWith("/video/")) return bad;
            String id = normalize(path.substring(7).replaceFirst("/$", ""));
            int page = -1;
            if (uri.getRawQuery() != null) {
                for (String param : uri.getRawQuery().split("&")) {
                    if (!param.equals("p") && !param.startsWith("p=")) continue;
                    if (page != -1 || !param.matches("p=[0-9]+")) return bad;
                    page = Integer.parseInt(param.substring(2));
                    if (page < 1) return bad;
                }
            }
            return new Link(id, page, "", false);
        } catch (IllegalArgumentException invalid) {
            return bad;
        }
    }

    public static final class Episode {
        public final String workId, key, title;
        public final long cid;
        public final int page;

        public Episode(String workId, long cid, int page, String title) {
            this.workId = normalize(workId);
            if (cid <= 0 || page <= 0) throw new IllegalArgumentException("分集编号无效");
            this.cid = cid;
            this.page = page;
            this.title = title == null ? "" : title;
            key = this.workId + ":" + cid;
        }
    }

    public static final class Range {
        public final Set<Integer> numbers;
        public final int errorItem; // 1-based, zero on success
        public final String error;

        private Range(Set<Integer> numbers, int item, String reason) {
            this.numbers = Collections.unmodifiableSet(numbers);
            errorItem = item;
            error = item == 0 ? "" : "第 " + item + " 项" + reason;
        }

        private static Range invalid(int item, String reason) {
            return new Range(Collections.emptySet(), item, reason);
        }
    }

    private final LinkedHashMap<String, Episode> rows = new LinkedHashMap<>();
    private Set<String> selected = new LinkedHashSet<>();
    private Set<String> previous;
    private String query = "";
    private Episode preview;
    private String defaultWork;
    private int defaultPage;
    private long generation;
    private boolean pending;

    /** Replace input. Use the resolved BV for av aliases, and -1 when no p was specified. */
    public long beginRequest(String workId, int page) {
        String id = normalize(workId);
        if (page != -1 && page <= 0) throw new IllegalArgumentException("分集序号无效");
        rows.clear();
        selected = new LinkedHashSet<>();
        previous = null;
        preview = null;
        query = "";
        defaultWork = id;
        defaultPage = page;
        return beginRequest();
    }

    /** Issue a new single-use ticket for pagination or retry. Only the latest request may commit. */
    public long beginRequest() {
        pending = true;
        return ++generation;
    }

    public long requestToken() { return generation; }

    public void cancelRequest() {
        pending = false;
        generation++;
    }

    /** First occurrence wins, preserving global row numbers across overlaps and duplicate pages. */
    public boolean applyResult(long token, List<Episode> page) {
        if (!pending || token != generation) return false;
        pending = false;
        for (Episode row : page) {
            if (rows.putIfAbsent(row.key, row) != null) continue;
            if (row.page == defaultPage && row.workId.equals(defaultWork)) {
                selected.add(row.key);
                defaultPage = -1;
            }
        }
        return true;
    }

    /** Strict replacement using loaded, unfiltered 1-based positions, never the per-work page. */
    public Range selectRange(String spec) {
        String[] items = (spec == null ? "" : spec).replace('　', ' ').split("[,，]", -1);
        Set<Integer> numbers = new TreeSet<>();
        for (int i = 0; i < items.length; i++) {
            Matcher m = ITEM.matcher(items[i].trim());
            if (!m.matches()) return Range.invalid(i + 1, "格式无效，请输入如 1-3,8 的集号");
            try {
                int first = Integer.parseInt(m.group(1));
                int last = m.group(2) == null ? first : Integer.parseInt(m.group(2));
                if (first < 1 || last < 1) return Range.invalid(i + 1, "集号应从 1 开始");
                if (last < first) return Range.invalid(i + 1, "范围倒序，请从小到大填写");
                if (last > rows.size()) return Range.invalid(i + 1, "超出已加载范围");
                for (int n = first - 1; n < last; n++) numbers.add(n + 1);
            } catch (NumberFormatException overflow) {
                return Range.invalid(i + 1, "集号过大");
            }
        }
        Set<String> next = new LinkedHashSet<>();
        int n = 0;
        for (String key : rows.keySet()) if (numbers.contains(++n)) next.add(key);
        replace(next);
        return new Range(numbers, 0, "");
    }

    private void replace(Set<String> next) {
        defaultPage = -1; // even clearing an empty list cancels an outstanding p default
        if (next.equals(selected)) return;
        previous = selected;
        selected = next;
    }

    public void setChecked(String key, boolean checked) {
        if (!rows.containsKey(key)) return;
        Set<String> next = new LinkedHashSet<>(selected);
        if (checked) next.add(key);
        else next.remove(key);
        replace(next);
    }

    public void clearSelection() { replace(new LinkedHashSet<>()); }

    public boolean undo() {
        if (previous == null) return false;
        selected = previous;
        previous = null;
        return true;
    }

    public boolean canSubmit() {
        return !selected.isEmpty() && selected.size() <= BiliMultiSelect.MAX_BATCH;
    }

    public List<Episode> selectedRows() {
        List<Episode> result = new ArrayList<>();
        for (Episode row : rows.values()) if (selected.contains(row.key)) result.add(row);
        return result;
    }

    public void setFilter(String filter) { query = filter == null ? "" : filter; }

    public List<Episode> visibleRows() {
        List<Episode> all = new ArrayList<>(rows.values());
        if (query.trim().isEmpty()) return all;
        List<Long> cids = new ArrayList<>();
        List<Integer> numbers = new ArrayList<>();
        List<String> titles = new ArrayList<>();
        for (Episode row : all) {
            cids.add(row.cid);
            numbers.add(numbers.size() + 1);
            titles.add(row.title);
        }
        List<Episode> visible = new ArrayList<>();
        for (int i : BiliMultiSelect.filterIndices(cids, numbers, titles, query)) visible.add(all.get(i));
        return visible;
    }

    public int hiddenSelectedCount() {
        int hidden = selected.size();
        for (Episode row : visibleRows()) if (selected.contains(row.key)) hidden--;
        return hidden;
    }

    public Episode preview(String key) {
        preview = rows.get(key);
        return preview;
    }

    /** Return the stable scroll anchor to the list. */
    public String backToList() {
        String anchor = preview == null ? null : preview.key;
        preview = null;
        return anchor;
    }
}
