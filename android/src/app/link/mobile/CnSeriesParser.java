package app.link.mobile;

import java.io.ByteArrayOutputStream;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.LinkedHashMap;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Pure-JDK parser for public Douyin collection / short-drama (playlet) pages.
 *
 * <p>Only parses public HTML embedded state ({@code RENDER_DATA},
 * {@code __NEXT_DATA__}, {@code window._ROUTER_DATA}) and never executes page
 * scripts, invents episode URLs from ordinals, or touches login cookies. All
 * toString and error messages stay free of full URLs and page titles.</p>
 */
public final class CnSeriesParser {
    private static final Pattern PATH = Pattern.compile(
            "/(?:share/)?(mix|collection|playlet/detail|series)/([1-9][0-9]{5,23})/?");
    private static final Pattern ID = Pattern.compile("[1-9][0-9]{5,23}");
    private static final int MAX_HTML_CHARS = 4_000_000;
    private static final int MAX_EPISODES = 1000;
    private static final int MAX_JSON_DEPTH = 48;
    private static final int MAX_JSON_STRING = 1_000_000;
    private static final int MAX_WALK_NODES = 50_000;

    private static final Set<String> HOSTS = Collections.unmodifiableSet(
            new HashSet<>(java.util.Arrays.asList(
                    "douyin.com", "www.douyin.com", "m.douyin.com",
                    "iesdouyin.com", "www.iesdouyin.com")));

    private static final String[] COLLECTION_KEYS = {"mix_id", "mixId"};
    private static final String[] SERIES_KEYS = {"series_id", "seriesId", "playlet_id"};
    private static final String[] LIST_KEYS = {
            "aweme_list", "awemeList", "item_list", "itemList",
            "episode_list", "episodeList", "episodes"};
    private static final String[] FLAG_KEYS = {
            "is_private", "is_delete", "is_locked", "isLocked", "need_pay", "needPay"};
    private static final String[] VID_KEYS = {
            "aweme_id", "awemeId", "item_id", "itemId"};
    private static final String[] TITLE_KEYS = {
            "desc", "title", "episode_name", "episodeName"};
    private static final String[] NUMBER_KEYS = {
            "episode_no", "episodeNo", "episode_number", "episodeNumber"};

    private CnSeriesParser() {}

    /** Fixed Chinese error that never echoes raw HTML or full URLs. */
    public static final class CnSeriesError extends Exception {
        private final boolean overLimit;
        public CnSeriesError(String message) { this(message, false); }
        private CnSeriesError(String message, boolean overLimit) { super(message); this.overLimit = overLimit; }
    }

    /** Recognized collection / series link. */
    public static final class Ref {
        public final String kindLabel;
        public final boolean series;
        public final String authorSite;
        public final String id;
        public final String canonicalUrl;

        private Ref(String kindLabel, boolean series, String id, String canonicalUrl) {
            this.kindLabel = kindLabel;
            this.series = series;
            this.authorSite = Sources.cnAuthor(URI.create(canonicalUrl));
            this.id = id;
            this.canonicalUrl = canonicalUrl;
        }

        public String kindLabel() { return kindLabel; }
        public boolean series() { return series; }
        public String id() { return id; }
        public String canonicalUrl() { return canonicalUrl; }

        @Override public String toString() {
            return "Ref{" + kindLabel + " id=" + id + "}";
        }
    }

    public static final class Episode {
        public final int index;
        public final String id;
        public final String title;
        public final String url;

        public Episode(int index, String id, String title, String url) {
            this.index = index;
            this.id = id;
            this.title = title == null ? "" : title;
            this.url = url;
        }

        public int index() { return index; }
        public String id() { return id; }
        public String title() { return title; }
        public String url() { return url; }

        @Override public String toString() {
            return "Episode{index=" + index + ", id=" + id + "}";
        }
    }

    public enum PageStop {
        END("页面标明已到末页"), NO_LINK("页面未提供下一页"), INVALID("分页地址或游标无效"),
        CONFLICT("页面给出了冲突的分页信息"), LOOP("下一页地址重复"), NO_NEW("下一页没有新增作品"),
        LIMIT("已达 5 页读取上限"), SIZE("已达到作品数量限制"),
        NETWORK("后续页面读取失败"), UNVERIFIED("后续页面没有可核对的作品");
        public final String label;
        PageStop(String label) { this.label = label; }
    }

    public static final class SeriesResult {
        public final PageStop stop;
        public final int pagesRead;
        public final String title;
        public final String kindLabel;
        public final String refId;
        public final List<Episode> episodes;
        private final String next;

        public SeriesResult(String title, String kindLabel, String refId, List<Episode> episodes) {
            this(title, kindLabel, refId, episodes, null);
        }

        private SeriesResult(String title, String kindLabel, String refId, List<Episode> episodes, String next) {
            this(title, kindLabel, refId, episodes, next, 1, next == null ? PageStop.NO_LINK : null);
        }

        private SeriesResult(String title, String kindLabel, String refId, List<Episode> episodes,
                             String next, int pagesRead, PageStop stop) {
            this.pagesRead = pagesRead;
            this.stop = stop;
            this.next = next;
            this.title = cleanTitle(title, 80);
            this.kindLabel = kindLabel;
            this.refId = refId;
            this.episodes = Collections.unmodifiableList(new ArrayList<>(episodes));
        }

        public String title() { return title; }
        public String kindLabel() { return kindLabel; }
        public String refId() { return refId; }
        public List<Episode> episodes() { return episodes; }

        @Override public String toString() {
            return "SeriesResult{" + kindLabel + " id=" + refId
                    + " count=" + episodes.size() + "}";
        }
    }

    /** Pure-local link recognition; returns null for anything outside exact whitelist. */
    public static Ref reference(String url) {
        if (url == null) return null;
        String raw = url.trim();
        try {
            URI u = URI.create(raw);
            String site = Sources.cnAuthor(u);
            if (site != null) {
                String path = u.getRawPath().replaceFirst("/$", "");
                String label = site.equals("douyin") ? "抖音" : site.equals("kuaishou") ? "快手" : "小红书";
                return new Ref(label + "作者作品", false, path.substring(path.lastIndexOf('/') + 1),
                        "https://" + u.getHost() + path);
            }
        } catch (IllegalArgumentException invalid) { return null; }
        int colon = raw.indexOf("://");
        if (colon <= 0 || !"https".equalsIgnoreCase(raw.substring(0, colon))) return null;
        int pathStart = raw.indexOf('/', colon + 3);
        String authority;
        String path;
        if (pathStart < 0) return null;
        authority = raw.substring(colon + 3, pathStart);
        path = raw.substring(pathStart);
        if (authority.isEmpty() || authority.indexOf('@') >= 0) return null;
        String hostPart = authority;
        int portColon = authority.indexOf(':');
        if (portColon >= 0) {
            if (!"443".equals(authority.substring(portColon + 1))) return null;
            hostPart = authority.substring(0, portColon);
        }
        String host = hostPart.toLowerCase(java.util.Locale.ROOT);
        if (!HOSTS.contains(host)) return null;
        // Canonical URL never carries an explicit port
        String canonicalAuthority = host;
        int cut = path.length();
        int q = path.indexOf('?');
        if (q >= 0) cut = Math.min(cut, q);
        int h = path.indexOf('#');
        if (h >= 0) cut = Math.min(cut, h);
        String cleanPath = path.substring(0, cut);
        Matcher m = PATH.matcher(cleanPath);
        if (!m.matches()) return null;
        String kind = m.group(1);
        boolean series = "series".equals(kind) || "playlet/detail".equals(kind);
        String id = m.group(2);
        String canonicalPath = cleanPath.endsWith("/")
                ? cleanPath.substring(0, cleanPath.length() - 1) : cleanPath;
        return new Ref(series ? "短剧" : "合集", series, id,
                "https://" + canonicalAuthority + canonicalPath);
    }

    /** Parse public HTML embedded state into ordered deduplicated episodes. */
    public static SeriesResult parse(String html, Ref ref) throws CnSeriesError {
        if (ref == null) throw new CnSeriesError("请使用抖音合集或短剧详情页链接。");
        if (html == null || html.isEmpty() || html.length() > MAX_HTML_CHARS)
            throw new CnSeriesError("页面内容为空或过大，无法识别。");
        List<Object> roots = extractRoots(html);
        if (roots.isEmpty())
            throw new CnSeriesError("页面没有可核对的公开分集列表，请粘贴具体作品链接。");

        if (ref.authorSite != null) return authorPosts(roots, ref);
        String next = null;
        String[] keys = ref.series ? SERIES_KEYS : COLLECTION_KEYS;
        List<Episode> bestRows = null;
        String bestTitle = null;

        ArrayDeque<Object> stack = new ArrayDeque<>();
        for (Object root : roots) if (root != null) stack.push(root);
        int visited = 0;
        while (!stack.isEmpty()) {
            if (++visited > MAX_WALK_NODES) break;
            Object current = stack.pollFirst();
            if (current instanceof List<?>) {
                List<?> list = (List<?>) current;
                for (Object item : list) if (item instanceof Map<?, ?> || item instanceof List<?>)
                    stack.addLast(item);
                continue;
            }
            if (!(current instanceof Map<?, ?>)) continue;
            Map<?, ?> node = (Map<?, ?>) current;
            for (Object value : node.values())
                if (value instanceof Map<?, ?> || value instanceof List<?>) stack.addLast(value);

            Object metaRaw = valueOf(node, ref.series
                    ? new String[]{"seriesInfo", "series_info"}
                    : new String[]{"mixInfo", "mix_info"});
            Map<?, ?> meta = metaRaw instanceof Map<?, ?> ? (Map<?, ?>) metaRaw : null;

            Set<String> ids = new HashSet<>();
            collectIds(node, keys, ids);
            if (meta != null) collectIds(meta, keys, ids);
            if (ids.isEmpty() || ids.size() != 1 || !ids.contains(ref.id)) continue;

            Object rawList = valueOf(node, LIST_KEYS);
            if (!(rawList instanceof List<?>)) continue;
            List<?> raw = (List<?>) rawList;
            if (raw.size() > MAX_EPISODES)
                throw new CnSeriesError("列表超过 1000 项，请分批粘贴作品链接。", true);

            List<Episode> rows = new ArrayList<>();
            Set<String> seen = new HashSet<>();
            for (Object itemObj : raw) {
                if (!(itemObj instanceof Map<?, ?>)) continue;
                Map<?, ?> item = (Map<?, ?>) itemObj;
                boolean mismatch = false;
                for (String key : keys) {
                    if (item.containsKey(key) && item.get(key) != null) {
                        String value = stringValue(item.get(key));
                        if (!ref.id.equals(value)) { mismatch = true; break; }
                    }
                }
                if (mismatch) continue;
                boolean blocked = false;
                for (String flag : FLAG_KEYS) {
                    if (truthy(item.get(flag))) { blocked = true; break; }
                }
                if (blocked) continue;
                Object vidRaw = valueOf(item, VID_KEYS);
                if (vidRaw == null) continue;
                String vid = stringValue(vidRaw);
                if (vid == null || !ID.matcher(vid).matches() || !seen.add(vid)) continue;
                String title = cleanTitle(firstText(item, TITLE_KEYS), 80);
                Object numRaw = valueOf(item, NUMBER_KEYS);
                if (numRaw instanceof Number && !(numRaw instanceof Boolean)) {
                    long number = ((Number) numRaw).longValue();
                    if (number > 0 && number <= 1000000L)
                        title = ("第 " + number + " 集 " + title).trim();
                }
                int position = rows.size() + 1;
                if (title.isEmpty()) title = "第 " + position + " 项";
                rows.add(new Episode(position, vid, title,
                        "https://www.douyin.com/video/" + vid));
            }
            if (!rows.isEmpty() && (bestRows == null || rows.size() > bestRows.size())) {
                Map<?, ?> titleNode = meta != null ? meta : node;
                String name = cleanTitle(firstText(titleNode, ref.series
                        ? new String[]{"series_name", "seriesName", "title"}
                        : new String[]{"mix_name", "mixName", "title"}), 80);
                bestRows = rows;
                next = nextPage(ref, firstText(node, new String[]{"next_url", "nextUrl", "nextPageUrl"}));
                bestTitle = name.isEmpty() ? "抖音" + ref.kindLabel : name;
            }
        }

        if (bestRows == null || bestRows.isEmpty())
            throw new CnSeriesError("页面没有可核对的公开分集列表，请粘贴具体作品链接。");
        List<Episode> numbered = new ArrayList<>();
        for (int i = 0; i < bestRows.size(); i++) {
            Episode e = bestRows.get(i);
            numbered.add(new Episode(i + 1, e.id, e.title, e.url));
        }
        return new SeriesResult(bestTitle, ref.kindLabel, ref.id, numbered, next);
    }

    private static String nextPage(Ref ref, String raw) {
        if (raw == null || raw.length() > 2048) return null;
        try {
            URI base = URI.create(ref.canonicalUrl);
            URI next = raw.startsWith("?") ? URI.create(ref.canonicalUrl + raw) : base.resolve(raw);
            if (!"https".equals(next.getScheme()) || !base.getRawAuthority().equals(next.getRawAuthority())
                    || !base.getRawPath().equals(next.getRawPath()) || next.getRawFragment() != null
                    || next.getRawQuery() == null || !next.getRawQuery().matches(
                        ref.authorSite == null ? "(?:page|page_num|cursor|max_cursor)=[0-9]{1,20}" :
                        "(?:(?:page|page_num|max_cursor)=[0-9]{1,20}|(?:p?cursor)=[A-Za-z0-9_-]{1,128})")) return null;
            return next.toString();
        } catch (IllegalArgumentException invalid) { return null; }
    }

    public interface PageReader { String read(String url) throws Exception; }

    public static SeriesResult load(Ref ref, PageReader reader) throws Exception {
        SeriesResult first = parse(reader.read(ref.canonicalUrl), ref);
        if (first.next == null) return first;
        String next = first.next;
        Set<String> visited = new HashSet<>();
        List<Episode> rows = first.episodes;
        int pages = 1;
        PageStop stop = first.stop;
        while (next != null) {
            if (!visited.add(next)) { stop = PageStop.LOOP; break; }
            if (pages >= 5) { stop = PageStop.LIMIT; break; }
            SeriesResult page;
            try {
                page = parse(reader.read(next), ref);
            } catch (CnSeriesError invalidPage) {
                stop = invalidPage.overLimit ? PageStop.SIZE : PageStop.UNVERIFIED;
                break;
            } catch (java.io.IOException unavailable) {
                stop = PageStop.NETWORK;
                break;
            }
            pages++;
            try {
                List<Episode> merged = mergePages(java.util.Arrays.asList(rows, page.episodes), MAX_EPISODES, ref.authorSite != null);
                if (merged.size() == rows.size()) { stop = PageStop.NO_NEW; break; }
                rows = merged;
                next = page.next;
                stop = page.stop;
            } catch (CnSeriesError tooMany) {
                stop = PageStop.SIZE;
                break;
            }
        }
        return new SeriesResult(first.title, ref.kindLabel, ref.id, rows, null, pages, stop);
    }

    private static SeriesResult authorPosts(List<Object> roots, Ref ref) throws CnSeriesError {
        boolean dy = ref.authorSite.equals("douyin"), xhs = ref.authorSite.equals("xiaohongshu");
        String[] owners = dy ? new String[]{"sec_uid","secUid"} : new String[]{"userId","user_id","id"};
        String[] works = dy ? VID_KEYS : xhs ? new String[]{"noteId","note_id","id"} : new String[]{"photoId","photo_id","id"};
        String prefix = dy ? "https://www.douyin.com/video/" : xhs
                ? "https://www.xiaohongshu.com/explore/" : "https://www.kuaishou.com/short-video/";
        ArrayDeque<Object> todo = new ArrayDeque<>(roots);
        Map<String,Episode> rows = new LinkedHashMap<>();
        Set<String> links = new HashSet<>();
        boolean terminal = false;
        int visited = 0;
        while (!todo.isEmpty() && ++visited <= MAX_WALK_NODES) {
            Object node = todo.removeFirst();
            if (node instanceof List<?>) {
                for (Object child : (List<?>)node)
                    if (child instanceof Map || child instanceof List) todo.addLast(child);
                continue;
            }
            if (!(node instanceof Map<?,?>)) continue;
            Map<?,?> map = (Map<?,?>)node;
            for (Map.Entry<?,?> field : map.entrySet()) {
                Object value = field.getValue();
                String key = String.valueOf(field.getKey());
                boolean list = dy ? key.equals("aweme_list") || key.equals("awemeList") :
                        xhs ? key.equals("notes") || key.equals("noteList") :
                        key.equals("feeds") || key.equals("photoList");
                if (!list) {
                    if (value instanceof Map || value instanceof List) todo.addLast(value);
                    continue;
                }
                if (!(value instanceof List<?>)) continue;
                List<Object> items = new ArrayList<>();
                for (Object raw : (List<?>)value) {
                    if (xhs && raw instanceof List<?>) items.addAll((List<?>)raw);
                    else items.add(raw);
                }
                boolean matched = false;
                for (Object raw : items) {
                    if (!(raw instanceof Map<?,?>)) continue;
                    Map<?,?> row = (Map<?,?>)raw;
                    Object inner = row.get(xhs ? "noteCard" : "photo");
                    Map<?,?> post = inner instanceof Map<?,?> ? (Map<?,?>)inner : row;
                    Object author = valueOf(post, new String[]{"author","user"});
                    if (author == null) author = row.get("author");
                    if (!(author instanceof Map<?,?>) || !ref.id.equals(firstText((Map<?,?>)author, owners))) continue;
                    boolean blocked = false;
                    for (String flag : FLAG_KEYS)
                        if (truthy(post.get(flag)) || truthy(row.get(flag))) blocked = true;
                    if (blocked) continue;
                    String id = firstText(post, works);
                    if (id == null) id = firstText(row, works);
                    if (id == null || !(dy ? ID.matcher(id).matches() : xhs ?
                            id.matches("[0-9a-fA-F]{24}") : id.matches("[a-zA-Z0-9_-]{1,128}"))) continue;
                    String outer = firstText(row, works);
                    if (outer != null && !id.equals(outer)) continue;
                    matched = true;
                    if (rows.containsKey(id)) continue;
                    String title = cleanTitle(firstText(post, new String[]{"desc","displayTitle","title","caption"}),80);
                    int n = rows.size()+1;
                    rows.put(id, new Episode(n,id,title.isEmpty() ? "作品 " + n : title,prefix + id));
                    if (rows.size() > MAX_EPISODES) throw new CnSeriesError("作品过多，请分批粘贴。", true);
                }
                if (matched) {
                    String more = firstText(map, new String[]{"has_more", "hasMore"});
                    if (more != null && !"true".equalsIgnoreCase(more) && !"1".equals(more)) {
                        if ("false".equalsIgnoreCase(more) || "0".equals(more)) terminal = true;
                        else links.add(null);
                        continue;
                    }
                    boolean explicit = false;
                    for (String fieldName : new String[]{"next_url", "nextUrl", "nextPageUrl"}) {
                        String raw = firstText(map, new String[]{fieldName});
                        if (raw != null) {
                            explicit = true;
                            links.add(nextPage(ref, raw));
                        }
                    }
                    if (!explicit && more != null) {
                        String keyName = dy ? "max_cursor" : xhs ? "cursor" : "pcursor";
                        String token = firstText(map, new String[]{keyName, dy ? "maxCursor" : "nextCursor"});
                        if (token != null && !"0".equals(token) && !"no_more".equals(token)
                                && token.matches("[a-zA-Z0-9_-]{1,128}"))
                            links.add(nextPage(ref, "?" + keyName + "=" + token));
                        else links.add(null);
                    }
                }
            }
        }
        if (rows.isEmpty()) throw new CnSeriesError("未找到能核对作者的公开作品，请粘贴单条作品链接。");
        PageStop stop = links.size() > 1 || terminal && !links.isEmpty() ? PageStop.CONFLICT
                : terminal ? PageStop.END : links.contains(null) ? PageStop.INVALID
                : links.isEmpty() ? PageStop.NO_LINK : null;
        return new SeriesResult(ref.kindLabel, ref.kindLabel, ref.id, new ArrayList<>(rows.values()),
                stop == null ? links.iterator().next() : null, 1, stop);
    }

    /** Merge multiple pages by stable episode id, keeping first occurrence order. */
    public static List<Episode> mergePages(List<List<Episode>> pages, int maxTotal)
            throws CnSeriesError {
        return mergePages(pages, maxTotal, false);
    }

    private static List<Episode> mergePages(List<List<Episode>> pages, int maxTotal, boolean verifiedAuthor)
            throws CnSeriesError {
        if (pages == null || maxTotal <= 0)
            throw new CnSeriesError("分页数据或数量上限无效。");
        List<Episode> out = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        int totalValid = 0;
        for (List<Episode> page : pages) {
            if (page == null) continue;
            for (Episode ep : page) {
                if (ep == null || ep.id == null || (!verifiedAuthor && !ID.matcher(ep.id).matches())) continue;
                totalValid++;
                if (totalValid > maxTotal)
                    throw new CnSeriesError("分页作品累计超过上限（" + maxTotal + " 项）。");
                if (!seen.add(ep.id)) continue;
                int index = out.size() + 1;
                out.add(new Episode(index, ep.id, ep.title, ep.url));
            }
        }
        return Collections.unmodifiableList(out);
    }

    /** Return remote episodes whose stable video URLs are not already known, in remote order. */
    public static List<String> newOrMissingUrls(Collection<String> knownUrls,
                                               List<Episode> remote) {
        Set<String> known = new HashSet<>();
        if (knownUrls != null) {
            for (String u : knownUrls) if (u != null && !u.isEmpty()) known.add(u);
        }
        List<String> out = new ArrayList<>();
        Set<String> emitted = new HashSet<>();
        if (remote == null) return Collections.unmodifiableList(out);
        for (Episode ep : remote) {
            if (ep == null || ep.url == null || !ID.matcher(ep.id == null ? "" : ep.id).matches())
                continue;
            if (!known.contains(ep.url) && emitted.add(ep.url)) out.add(ep.url);
        }
        return Collections.unmodifiableList(out);
    }

    // -----------------------------------------------------------------------
    // HTML state extraction
    // -----------------------------------------------------------------------

    private static List<Object> extractRoots(String html) {
        List<Object> roots = new ArrayList<>();
        roots.addAll(parseScriptBlocks(html, "RENDER_DATA", true));
        roots.addAll(parseScriptBlocks(html, "__NEXT_DATA__", false));
        for (String marker : new String[]{"window.__INITIAL_STATE__", "window.INIT_STATE", "window.__APOLLO_STATE__"}) {
            int at = html.indexOf(marker);
            if (at < 0) continue;
            int eq = html.indexOf('=', at + marker.length());
            if (eq < 0 || eq - at > 80) continue;
            String json = extractBalancedJson(html, eq + 1);
            Object parsed = json == null ? null : tryParseJson(json);
            if (parsed != null) roots.add(parsed);
        }
        int router = html.indexOf("_ROUTER_DATA");
        while (router >= 0) {
            int eq = html.indexOf('=', router + "_ROUTER_DATA".length());
            if (eq >= 0 && eq - router < 200) {
                String json = extractBalancedJson(html, eq + 1);
                if (json != null) {
                    Object parsed = tryParseJson(json);
                    if (parsed != null) roots.add(parsed);
                }
            }
            router = html.indexOf("_ROUTER_DATA", router + "_ROUTER_DATA".length());
        }
        return roots;
    }

    private static List<Object> parseScriptBlocks(String html, String id, boolean percentEncoded) {
        List<Object> out = new ArrayList<>();
        Pattern open = Pattern.compile("<script\\b([^>]*)>",
                Pattern.CASE_INSENSITIVE);
        Matcher m = open.matcher(html);
        int from = 0;
        while (from < html.length() && m.find(from)) {
            String attrs = m.group(1);
            String blockId = scriptAttr(attrs, "id");
            if (!id.equals(blockId)) {
                from = m.end();
                continue;
            }
            int close = html.indexOf("</script", m.end());
            if (close < 0) break;
            String body = html.substring(m.end(), close).trim();
            from = close + 8;
            if (body.isEmpty()) continue;
            try {
                if (percentEncoded && body.charAt(0) == '%') body = percentDecodeUtf8(body);
                Object parsed = tryParseJson(body);
                if (parsed != null) out.add(parsed);
            } catch (RuntimeException ignored) {
                // A malformed script block is skipped; other blocks still parse.
            }
        }
        return out;
    }

    private static String scriptAttr(String attrs, String name) {
        Matcher m = Pattern.compile("(?:^|\\s)" + name + "\\s*=\\s*(\"([^\"]*)\"|'([^']*)'|([^\\s>]+))",
                Pattern.CASE_INSENSITIVE).matcher(attrs);
        if (!m.find()) return null;
        if (m.group(2) != null) return m.group(2);
        if (m.group(3) != null) return m.group(3);
        return m.group(4);
    }

    /** Extract one balanced JSON object/array, respecting string literals and escapes. */
    static String extractBalancedJson(String text, int fromIndex) {
        int i = fromIndex;
        while (i < text.length() && Character.isWhitespace(text.charAt(i))) i++;
        if (i >= text.length() || (text.charAt(i) != '{' && text.charAt(i) != '[')) return null;
        int limit = Math.min(text.length(), i + MAX_HTML_CHARS);
        StringBuilder sb = new StringBuilder();
        int depth = 0;
        boolean inString = false, escaped = false;
        for (; i < limit; i++) {
            char c = text.charAt(i);
            sb.append(c);
            if (inString) {
                if (escaped) escaped = false;
                else if (c == '\\') escaped = true;
                else if (c == '"') inString = false;
            } else {
                if (c == '"') inString = true;
                else if (c == '{' || c == '[') depth++;
                else if (c == '}' || c == ']') {
                    depth--;
                    if (depth == 0) return sb.toString();
                    if (depth < 0) return null;
                }
            }
        }
        return null;
    }

    /** Percent-decode UTF-8 without treating literal '+' as space (unlike URLDecoder). */
    static String percentDecodeUtf8(String input) {
        ByteArrayOutputStream buffer = new ByteArrayOutputStream(input.length());
        for (int i = 0; i < input.length();) {
            char c = input.charAt(i);
            if (c == '%' && i + 2 < input.length()) {
                int h1 = Character.digit(input.charAt(i + 1), 16);
                int h2 = Character.digit(input.charAt(i + 2), 16);
                if (h1 < 0 || h2 < 0) throw new IllegalArgumentException("bad percent escape");
                buffer.write((h1 << 4) | h2);
                i += 3;
            } else {
                int cp = input.codePointAt(i);
                byte[] b = new String(Character.toChars(cp)).getBytes(StandardCharsets.UTF_8);
                buffer.write(b, 0, b.length);
                i += Character.charCount(cp);
            }
        }
        return new String(buffer.toByteArray(), StandardCharsets.UTF_8);
    }

    // -----------------------------------------------------------------------
    // Bounded non-recursive JSON parser (depth <= 48)
    // -----------------------------------------------------------------------

    private static Object tryParseJson(String json) {
        try {
            return new JsonParser(json).parse();
        } catch (RuntimeException bad) {
            return null;
        }
    }

    private static final class JsonParser {
        private final String s;
        private int i;

        JsonParser(String s) { this.s = s; }

        Object parse() {
            skipWs();
            Object v = readValue(0);
            skipWs();
            if (i != s.length()) throw new IllegalArgumentException("trailing");
            return v;
        }

        private void skipWs() {
            while (i < s.length() && Character.isWhitespace(s.charAt(i))) i++;
        }

        private Object readValue(int depth) {
            if (depth > MAX_JSON_DEPTH) throw new IllegalArgumentException("too deep");
            skipWs();
            if (i >= s.length()) throw new IllegalArgumentException("eof");
            char c = s.charAt(i);
            if (c == '{') {
                i++;
                Map<String, Object> map = new LinkedHashMap<>();
                skipWs();
                if (i < s.length() && s.charAt(i) == '}') { i++; return map; }
                while (true) {
                    skipWs();
                    String key = readString();
                    skipWs();
                    if (i >= s.length() || s.charAt(i) != ':')
                        throw new IllegalArgumentException("colon");
                    i++;
                    map.put(key, readValue(depth + 1));
                    skipWs();
                    if (i >= s.length()) throw new IllegalArgumentException("eof");
                    char sep = s.charAt(i++);
                    if (sep == '}') return map;
                    if (sep != ',') throw new IllegalArgumentException("comma");
                }
            }
            if (c == '[') {
                i++;
                List<Object> list = new ArrayList<>();
                skipWs();
                if (i < s.length() && s.charAt(i) == ']') { i++; return list; }
                while (true) {
                    list.add(readValue(depth + 1));
                    skipWs();
                    if (i >= s.length()) throw new IllegalArgumentException("eof");
                    char sep = s.charAt(i++);
                    if (sep == ']') return list;
                    if (sep != ',') throw new IllegalArgumentException("comma");
                }
            }
            if (c == '"') return readString();
            if (s.startsWith("true", i)) { i += 4; return Boolean.TRUE; }
            if (s.startsWith("false", i)) { i += 5; return Boolean.FALSE; }
            if (s.startsWith("null", i)) { i += 4; return null; }
            int start = i;
            while (i < s.length() && "+-0123456789.eE".indexOf(s.charAt(i)) >= 0) i++;
            if (start == i) throw new IllegalArgumentException("token");
            String token = s.substring(start, i);
            try {
                if (token.indexOf('.') >= 0 || token.indexOf('e') >= 0 || token.indexOf('E') >= 0)
                    return Double.valueOf(token);
                return Long.valueOf(token);
            } catch (NumberFormatException e) {
                throw new IllegalArgumentException("number");
            }
        }

        private String readString() {
            if (i >= s.length() || s.charAt(i) != '"')
                throw new IllegalArgumentException("string");
            i++;
            StringBuilder sb = new StringBuilder();
            while (i < s.length()) {
                char c = s.charAt(i++);
                if (c == '"') {
                    if (sb.length() > MAX_JSON_STRING)
                        throw new IllegalArgumentException("string too long");
                    return sb.toString();
                }
                if (c == '\\') {
                    if (i >= s.length()) throw new IllegalArgumentException("escape");
                    char esc = s.charAt(i++);
                    switch (esc) {
                        case '"': sb.append('"'); break;
                        case '\\': sb.append('\\'); break;
                        case '/': sb.append('/'); break;
                        case 'b': sb.append('\b'); break;
                        case 'f': sb.append('\f'); break;
                        case 'n': sb.append('\n'); break;
                        case 'r': sb.append('\r'); break;
                        case 't': sb.append('\t'); break;
                        case 'u':
                            if (i + 4 > s.length()) throw new IllegalArgumentException("unicode");
                            sb.append((char) Integer.parseInt(s.substring(i, i + 4), 16));
                            i += 4;
                            break;
                        default: throw new IllegalArgumentException("escape");
                    }
                } else {
                    sb.append(c);
                }
            }
            throw new IllegalArgumentException("unclosed string");
        }
    }

    // -----------------------------------------------------------------------
    // Value helpers aligned with Python douyin_series.py semantics
    // -----------------------------------------------------------------------

    private static void collectIds(Map<?, ?> map, String[] keys, Set<String> out) {
        for (String key : keys) {
            Object value = map.get(key);
            if (value != null) {
                String text = stringValue(value);
                if (text != null) out.add(text);
            }
        }
    }

    private static Object valueOf(Map<?, ?> map, String[] keys) {
        for (String key : keys) {
            Object value = map.get(key);
            if (value != null) return value;
        }
        return null;
    }

    private static String firstText(Map<?, ?> map, String[] keys) {
        Object value = valueOf(map, keys);
        return value == null ? null : stringValue(value);
    }

    private static String stringValue(Object value) {
        if (value == null || value instanceof Map<?, ?> || value instanceof List<?>) return null;
        if (value instanceof String) return (String) value;
        if (value instanceof Boolean) return ((Boolean) value) ? "True" : "False";
        return String.valueOf(value);
    }

    private static boolean truthy(Object value) {
        if (value == null) return false;
        if (value instanceof Boolean) return (Boolean) value;
        if (value instanceof Number) return ((Number) value).doubleValue() != 0.0d;
        if (value instanceof String) return !((String) value).isEmpty();
        if (value instanceof Collection<?>) return !((Collection<?>) value).isEmpty();
        if (value instanceof Map<?, ?>) return !((Map<?, ?>) value).isEmpty();
        return true;
    }

    private static String cleanTitle(String value, int maxChars) {
        if (value == null) return "";
        String cleaned = value.replaceAll("[\\p{Cntrl}\\s]+", " ").trim();
        if (cleaned.length() <= maxChars) return cleaned;
        int end = Math.max(0, Math.min(cleaned.length(), maxChars));
        if (end > 0 && Character.isHighSurrogate(cleaned.charAt(end - 1))) end--;
        return cleaned.substring(0, end).trim();
    }
}
