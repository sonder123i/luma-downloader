package app.link.mobile;

import java.io.*;
import java.math.BigDecimal;
import java.net.HttpURLConnection;
import java.net.SocketTimeoutException;
import java.net.URI;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * MangaDex public REST API adapter (https://api.mangadex.org).
 * - Official public endpoints only; no cookies, account tokens or login bypass.
 * - Identifiable User-Agent: LumaComic/1.0 (Android).
 * - Chapter identity is chapter UUID; group is translated language. Never falls back to chapter 1.
 * - Image URLs and bytes never logged; images verified via ComicImage before returning.
 */
final class ComicMangaDex implements ComicSource {
    static final String API_BASE = "https://api.mangadex.org";
    static final String UPLOADS_HOST = "uploads.mangadex.org";
    static final String USER_AGENT = "LumaComic/1.0 (Android)";
    static final long MAX_IMAGE_BYTES = 40L * 1024 * 1024;
    static final long MAX_JSON_BYTES = 8L * 1024 * 1024;
    static final long MAX_IMAGE_PIXELS = 50_000_000L;

    private static final Pattern UUID_RE = Pattern.compile(
            "[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}");
    private static final List<String> LANG_PRIORITY = Arrays.asList("zh", "zh-hk", "zh-tw", "en", "ja");

    /** Pluggable HTTP transport for offline tests. */
    interface Transport {
        Resp get(String url, boolean binary, String... allowedHostSuffixes) throws IOException;
        default Resp get(CancelToken token, long generation, String url, boolean binary, String... hosts) throws IOException {
            return get(url, binary, hosts);
        }
    }

    static final class Resp {
        public final int status;
        public final byte[] body;
        public final String ctype;

        public Resp(int status, byte[] body, String ctype) {
            this.status = status;
            this.body = body == null ? new byte[0] : body;
            this.ctype = ctype == null ? "" : ctype;
        }
    }

    private final Transport transport;
    private final long minIntervalMs;
    private long lastRequestAt;

    ComicMangaDex() {
        this(null, 350L);
    }

    ComicMangaDex(Transport transport) {
        this(transport, 350L);
    }

    /** @param minIntervalMs minimum spacing between requests (tests may pass 0). */
    ComicMangaDex(Transport transport, long minIntervalMs) {
        this.transport = transport != null ? transport : new UrlConnectionTransport();
        this.minIntervalMs = minIntervalMs;
    }

    @Override public String id() { return "mangadex"; }
    @Override public String displayName() { return "MangaDex（公开 API）"; }
    @Override public String version() { return "1.0.0"; }
    @Override public boolean isDownloadAllowed() { return true; }

    @Override
    public boolean canHandle(String urlOrId) {
        if (urlOrId == null) return false;
        String s = urlOrId.trim();
        if (UUID_RE.matcher(s).matches()) return true;
        try {
            URI u = URI.create(s);
            String host = u.getHost() == null ? "" : u.getHost().toLowerCase(Locale.ROOT);
            String path = u.getPath() == null ? "" : u.getPath();
            return ("https".equalsIgnoreCase(u.getScheme()) || "http".equalsIgnoreCase(u.getScheme()))
                    && u.getRawUserInfo() == null
                    && (u.getPort() == -1 || u.getPort() == ("https".equalsIgnoreCase(u.getScheme()) ? 443 : 80))
                    && ("mangadex.org".equals(host) || "www.mangadex.org".equals(host))
                    && (path.startsWith("/title/") || path.startsWith("/chapter/"))
                    && findUuid(path) != null;
        } catch (RuntimeException e) {
            return false;
        }
    }

    private static String findUuid(String text) {
        if (text == null) return null;
        Matcher m = UUID_RE.matcher(text);
        return m.find() ? m.group().toLowerCase(Locale.ROOT) : null;
    }

    private static String workUuid(String workId) throws ComicSourceException {
        String s = workId == null ? "" : workId.trim();
        if (UUID_RE.matcher(s).matches()) return s.toLowerCase(Locale.ROOT);
        String found = findUuid(s);
        if (found != null) return found;
        throw new ComicSourceException("no_results", "无法识别的 MangaDex 作品 ID");
    }

    private void pace() {
        synchronized (this) {
            // Monotonic clock: wall-clock rollback never causes hours-long sleep inside the lock.
            long now = System.nanoTime() / 1000000L;
            long wait = minIntervalMs - (now - lastRequestAt);
            if (lastRequestAt > 0 && wait > 0) {
                try { Thread.sleep(wait); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
            }
            lastRequestAt = System.nanoTime() / 1000000L;
        }
    }

    // Policy pauses do not spend the retry budget. Retry only a request interrupted by that pause.
    private Resp request(CancelToken cancel, String url, boolean binary, String... hosts)
            throws IOException, ComicSourceException {
        CancelToken token = cancel == null ? new CancelToken() : cancel;
        for (;;) {
            long generation = token.awaitRequest();
            // Only pace MangaDex REST API JSON calls; static image CDN requests run concurrently.
            if (!binary) pace();
            if (token.interrupted(generation)) continue;
            try {
                Resp response = transport.get(token, generation, url, binary, hosts);
                if (!token.interrupted(generation)) return response;
            } catch (IOException | RuntimeException failure) {
                if (!token.interrupted(generation)) throw failure;
            }
        }
    }

    private String getJson(String pathQuery, String stage, CancelToken cancel) throws ComicSourceException {
        if (cancel != null) cancel.check();
        Resp r;
        try {
            r = request(cancel, API_BASE + pathQuery, false, "api.mangadex.org");
        } catch (IOException | RuntimeException e) {
            if (isTimeout(e)) {
                throw new ComicSourceException("search".equals(stage) ? "search_timeout" : "network_failed",
                        "连接来源超时，请稍后重试。", true, e);
            }
            throw new ComicSourceException("network_failed", "网络请求失败，请检查网络连接。", true, e);
        }
        if (r.status == 429) throw new ComicSourceException("http_429", "请求过于频繁（HTTP 429），建议退避 5 秒后重试。", true);
        if (r.status == 401) throw new ComicSourceException("login_required", "该内容需要登录，当前公开来源不支持。", false);
        if (r.status == 403) throw new ComicSourceException("http_403", "来源拒绝了访问（HTTP 403）。", false);
        if (r.status == 404) throw new ComicSourceException("no_results", "请求的资源不存在（HTTP 404）。", false);
        if (r.status >= 500) throw new ComicSourceException("source_unavailable", "来源服务暂时不可用（HTTP " + r.status + "）。", true);
        if (r.status != 200) throw new ComicSourceException("network_failed", "来源返回异常状态 HTTP " + r.status, false);
        return new String(r.body, StandardCharsets.UTF_8);
    }

    private static boolean isTimeout(Throwable e) {
        for (Throwable t = e; t != null; t = t.getCause()) {
            if (t instanceof SocketTimeoutException || t instanceof java.util.concurrent.TimeoutException) return true;
            String m = t.getMessage();
            if (m != null && m.toLowerCase(Locale.ROOT).contains("timed out")) return true;
        }
        return false;
    }

    // ---- Minimal JSON parser (standard Java only) ----
    static Object parseJson(String text) {
        return new JsonParser(text).parse();
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> obj(Object o) {
        return o instanceof Map ? (Map<String, Object>) o : new LinkedHashMap<>();
    }

    @SuppressWarnings("unchecked")
    private static List<Object> arr(Object o) {
        return o instanceof List ? (List<Object>) o : Collections.emptyList();
    }

    private static String str(Object o) { return o instanceof String ? (String) o : null; }

    private static int intVal(Object o, int fallback) {
        if (o instanceof Number) return ((Number) o).intValue();
        if (o instanceof String) {
            try { return Integer.parseInt(((String) o).trim()); } catch (NumberFormatException ignored) {}
        }
        return fallback;
    }

    private static String pickLocalized(Object localized, String fallback) {
        Map<String, Object> m = obj(localized);
        for (String k : new String[]{"zh", "zh-hk", "zh-tw", "zh-ro", "en", "ja-ro", "ja"}) {
            String v = str(m.get(k));
            if (v != null && !v.trim().isEmpty()) return v.trim();
        }
        for (Object v : m.values()) {
            if (v instanceof String && !((String) v).isEmpty()) return (String) v;
        }
        return fallback;
    }

    private static String statusZh(String status) {
        if (status == null) return "未知";
        switch (status) {
            case "ongoing": return "连载中";
            case "completed": return "已完结";
            case "hiatus": return "暂停连载";
            case "cancelled": return "已停更";
            default: return "未知";
        }
    }

    private static void ensureOk(Map<String, Object> payload) throws ComicSourceException {
        if (!"ok".equals(str(payload.get("result")))) {
            throw new ComicSourceException("source_unavailable", "来源返回了非成功状态。", true);
        }
    }

    private static String encode(String s) throws ComicSourceException {
        try { return URLEncoder.encode(s, "UTF-8").replace("+", "%20"); }
        catch (UnsupportedEncodingException e) { throw new AssertionError(e); }
    }

    @Override
    public List<SearchItem> search(String query, CancelToken cancel) throws ComicSourceException {
        String q = query == null ? "" : query.trim();
        if (q.isEmpty()) throw new ComicSourceException("no_results", "请输入搜索关键词或粘贴作品链接");
        if (ComicSource.looksLikeLink(q))
            throw new ComicSourceException("invalid_input", "无法识别的漫画链接");
        String qs = "/manga?title=" + encode(q) + "&limit=20&contentRating[]=safe&includes[]=cover_art";
        Map<String, Object> payload;
        try {
            payload = obj(parseJson(getJson(qs, "search", cancel)));
        } catch (ComicSourceException e) {
            throw e;
        } catch (RuntimeException e) {
            throw new ComicSourceException("source_unavailable", "来源返回了无法解析的响应。", true, e);
        }
        ensureOk(payload);
        List<SearchItem> out = new ArrayList<>();
        for (Object item : arr(payload.get("data"))) {
            Map<String, Object> m = obj(item);
            if (!"manga".equals(str(m.get("type")))) continue;
            String id = str(m.get("id"));
            if (id == null) continue;
            id = id.toLowerCase(Locale.ROOT);
            Map<String, Object> attrs = obj(m.get("attributes"));
            String coverFile = null, author = "";
            for (Object rel : arr(m.get("relationships"))) {
                Map<String, Object> rm = obj(rel);
                if ("cover_art".equals(str(rm.get("type")))) {
                    coverFile = str(obj(rm.get("attributes")).get("fileName"));
                } else if ("author".equals(str(rm.get("type"))) && author.isEmpty()) {
                    String n = str(obj(rm.get("attributes")).get("name"));
                    if (n != null) author = n;
                }
            }
            String title = pickLocalized(attrs.get("title"), id.substring(0, 8));
            String desc = pickLocalized(attrs.get("description"), "");
            if (desc.length() > 300) desc = desc.substring(0, 300);
        String coverUrl = coverFile != null ? "https://" + UPLOADS_HOST + "/covers/" + id + "/" + coverFile + ".512.jpg" : null;
            out.add(new SearchItem(id, title, author, statusZh(str(attrs.get("status"))), desc, coverUrl, id()));
        }
        if (out.isEmpty()) throw new ComicSourceException("no_results", "没有找到相关漫画，可尝试其他关键词");
        return out;
    }

    @Override
    public List<SearchItem> browse(String mode, CancelToken cancel) throws ComicSourceException {
        return browsePage(mode, 1, Map.of(), cancel);
    }

    Map<String, String> genres(CancelToken cancel) throws ComicSourceException {
        Map<String, Object> payload = obj(parseJsonSafe(getJson("/manga/tag", "browse", cancel)));
        ensureOk(payload);
        Map<String, String> result = new LinkedHashMap<>();
        for (Object item : arr(payload.get("data"))) {
            Map<String, Object> tag = obj(item);
            Map<String, Object> attrs = obj(tag.get("attributes"));
            String id = str(tag.get("id"));
            if (!"genre".equals(attrs.get("group")) || id == null || !UUID_RE.matcher(id).matches()) continue;
            String label = pickLocalized(attrs.get("name"), "");
            if (!label.isBlank()) result.put(id, label);
        }
        return result;
    }

    List<SearchItem> browsePage(String mode, int page, Map<String, String> filters, CancelToken cancel)
            throws ComicSourceException {
        String order = "latestUploadedChapter";
        String extra = "";
        if ("ranking".equals(mode)) {
            order = "followedCount";
        } else if ("category".equals(mode)) {
            String sort = filters.getOrDefault("sort", "rating");
            if (Set.of("rating", "followedCount", "latestUploadedChapter").contains(sort)) order = sort;
            String tag = filters.getOrDefault("genre", "");
            if (UUID_RE.matcher(tag).matches()) extra += "&includedTags[]=" + tag;
            String status = filters.getOrDefault("status", "");
            if (Set.of("ongoing", "completed", "hiatus", "cancelled").contains(status))
                extra += "&status[]=" + status;
        }
        String qs = "/manga?limit=24&offset=" + ((page - 1) * 24)
                + "&contentRating[]=safe&includes[]=cover_art&includes[]=author&order[" + order + "]=desc" + extra;
        Map<String, Object> payload;
        try {
            payload = obj(parseJson(getJson(qs, "browse", cancel)));
        } catch (ComicSourceException e) {
            throw e;
        } catch (RuntimeException e) {
            throw new ComicSourceException("source_unavailable", "来源返回了无法解析的响应。", true, e);
        }
        ensureOk(payload);
        List<SearchItem> out = new ArrayList<>();
        for (Object item : arr(payload.get("data"))) {
            Map<String, Object> m = obj(item);
            if (!"manga".equals(str(m.get("type")))) continue;
            String id = str(m.get("id"));
            if (id == null) continue;
            id = id.toLowerCase(Locale.ROOT);
            Map<String, Object> attrs = obj(m.get("attributes"));
            String coverFile = null, author = "";
            for (Object rel : arr(m.get("relationships"))) {
                Map<String, Object> rm = obj(rel);
                if ("cover_art".equals(str(rm.get("type")))) {
                    coverFile = str(obj(rm.get("attributes")).get("fileName"));
                } else if ("author".equals(str(rm.get("type"))) && author.isEmpty()) {
                    String n = str(obj(rm.get("attributes")).get("name"));
                    if (n != null) author = n;
                }
            }
            String title = pickLocalized(attrs.get("title"), id.substring(0, 8));
            String desc = pickLocalized(attrs.get("description"), "");
            if (desc.length() > 300) desc = desc.substring(0, 300);
            String coverUrl = coverFile != null ? "https://" + UPLOADS_HOST + "/covers/" + id + "/" + coverFile + ".512.jpg" : null;
            out.add(new SearchItem(id, title, author, statusZh(str(attrs.get("status"))), desc, coverUrl, id()));
        }
        return out;
    }

    private ComicPlan.Work getInfo(String wid, CancelToken cancel) throws ComicSourceException {
        Map<String, Object> payload = obj(parseJsonSafe(getJson(
                "/manga/" + wid + "?includes[]=cover_art&includes[]=author", "detail", cancel)));
        ensureOk(payload);
        Map<String, Object> data = obj(payload.get("data"));
        String id = str(data.get("id"));
        if (id == null || !wid.equalsIgnoreCase(id) || !"manga".equals(str(data.get("type")))) {
            throw new ComicSourceException("chapter_identity_mismatch", "作品详情身份与请求不一致");
        }
        id = id.toLowerCase(Locale.ROOT);
        Map<String, Object> attrs = obj(data.get("attributes"));
        ComicPlan.Work w = new ComicPlan.Work();
        w.workId = id;
        w.title = pickLocalized(attrs.get("title"), id.substring(0, 8));
        w.description = pickLocalized(attrs.get("description"), "");
        w.statusText = statusZh(str(attrs.get("status")));
        w.sourceId = id();
        w.sourceVersion = version();
        String orig = str(attrs.get("originalLanguage"));
        w.originalLanguage = orig == null ? "" : ComicLanguage.normalizeTag(orig);
        w.direction = "ja".equals(w.originalLanguage) ? "rtl" : "ltr";
        List<String> langs = new ArrayList<>();
        for (Object o : arr(attrs.get("availableTranslatedLanguages"))) {
            String s = str(o);
            if (s != null) langs.add(s.toLowerCase(Locale.ROOT));
        }
        w.language = pickPreferredLang(langs).replace('-', '_');
        String updatedRaw = str(attrs.get("updatedAt"));
        if (updatedRaw != null && updatedRaw.length() >= 19) {
            w.updatedAt = updatedRaw.substring(0, 19).replace('T', ' ');
        } else if (updatedRaw != null) {
            w.updatedAt = updatedRaw;
        }
        for (Object tagObj : arr(attrs.get("tags"))) {
            Map<String, Object> tagAttrs = obj(obj(tagObj).get("attributes"));
            String tagName = pickLocalized(tagAttrs.get("name"), "");
            if (!tagName.isEmpty() && w.tags.size() < 8) {
                w.tags.add(tagName);
            }
        }
        for (Object rel : arr(data.get("relationships"))) {
            Map<String, Object> rm = obj(rel);
            if ("author".equals(str(rm.get("type")))) {
                String n = str(obj(rm.get("attributes")).get("name"));
                if (n != null && w.author.isEmpty()) w.author = n;
            } else if ("cover_art".equals(str(rm.get("type")))) {
                String cf = str(obj(rm.get("attributes")).get("fileName"));
                if (cf != null && !cf.isEmpty()) {
                    w.coverUrl = "https://" + UPLOADS_HOST + "/covers/" + id + "/" + cf + ".512.jpg";
                }
            }
        }
        return w;
    }

    private static String pickPreferredLang(List<String> langs) {
        for (String p : LANG_PRIORITY) {
            for (String a : langs) if (a.equals(p) || a.startsWith(p + "-")) return a;
        }
        return langs.isEmpty() ? "en" : langs.get(0);
    }

    private static Object parseJsonSafe(String text) throws ComicSourceException {
        try { return parseJson(text); }
        catch (RuntimeException e) {
            throw new ComicSourceException("source_unavailable", "来源返回了无法解析的响应。", true, e);
        }
    }

    @Override
    public ComicPlan.Work getCatalog(String workId, CancelToken cancel) throws ComicSourceException {
        String wid = workUuid(workId);
        ComicPlan.Work info = getInfo(wid, cancel);
        Map<String, List<ComicPlan.Chapter>> byGroup = new TreeMap<>();
        Map<String, String> rawChapterNumbers = new HashMap<>();
        Map<String, BigDecimal> volumes = new HashMap<>();
        Set<String> seenIds = new HashSet<>();
        int offset = 0, limit = 500, total = -1;
        while (offset <= 9500) {
            if (cancel != null) cancel.check();
            String qs = "/manga/" + wid + "/feed?limit=" + limit + "&offset=" + offset
                    + "&contentRating[]=safe&order[chapter]=asc&includes[]=scanlation_group";
            Map<String, Object> payload = obj(parseJsonSafe(getJson(qs, "catalog", cancel)));
            ensureOk(payload);
            List<Object> items = arr(payload.get("data"));
            if (total < 0) total = intVal(payload.get("total"), items.size());
            for (Object o : items) {
                Map<String, Object> item = obj(o);
                if (!"chapter".equals(str(item.get("type")))) continue;
                String cid = str(item.get("id"));
                if (cid == null) continue;
                cid = cid.toLowerCase(Locale.ROOT);
                if (!UUID_RE.matcher(cid).matches() || !seenIds.add(cid)) continue;
                Map<String, Object> attrs = obj(item.get("attributes"));
                String lang = str(attrs.get("translatedLanguage"));
                lang = (lang == null || lang.isEmpty() ? "unknown" : lang).toLowerCase(Locale.ROOT);
                String extUrl = str(attrs.get("externalUrl"));
                int pages = intVal(attrs.get("pages"), 0);
                String chNum = str(attrs.get("chapter"));
                String chTitle = str(attrs.get("title"));
                String label = (chNum != null && !chNum.trim().isEmpty() ? "第" + chNum.trim() + "话" : "番外（" + cid.substring(0, 4) + "）");
                String title = label + (chTitle != null && !chTitle.trim().isEmpty() ? " · " + chTitle.trim() : "");
                int issues = ((extUrl != null && !extUrl.isEmpty()) || pages <= 0) ? 1 : 0;
                ComicPlan.Chapter ch = new ComicPlan.Chapter(cid, "lang:" + lang, title, 0, new ArrayList<>(), issues, pages > 0 ? pages : null);
                byGroup.computeIfAbsent(ch.groupId, k -> new ArrayList<>()).add(ch);
                if (chNum != null) rawChapterNumbers.put(cid, chNum.trim());
                String volume = str(attrs.get("volume"));
                BigDecimal volumeNumber = parseDec(volume == null ? null : volume.trim());
                if (volumeNumber != null) volumes.put(cid, volumeNumber);
                info.editionKeys.put(ch.key(), editionKey(ch.groupId, volume, chNum, cid));
                List<String> credits = new ArrayList<>();
                for (Object rel : arr(item.get("relationships"))) {
                    Map<String,Object> entry = obj(rel);
                    if (!"scanlation_group".equals(str(entry.get("type")))) continue;
                    String name = str(obj(entry.get("attributes")).get("name"));
                    if (name != null && !name.isEmpty()) credits.add(name);
                }
                String publisher = credits.isEmpty() ? "版本 " + cid.substring(0, 6) : String.join(" / ", credits);
                String availability = issues == 0 ? pages + " 页" :
                        extUrl != null && !extUrl.isEmpty() ? "外部托管" : "暂无页面";
                info.editionLabels.put(ch.key(), (volume == null || volume.isEmpty() ? "" : "卷 " + volume + " · ")
                        + publisher + " · " + availability);
            }
            offset += items.size();
            if (items.size() < limit || offset >= total) break;
        }
        List<String> groupIds = new ArrayList<>(byGroup.keySet());
        Collections.sort(groupIds, (a, b) -> {
            String la = ComicLanguage.codeFromGroupId(a), lb = ComicLanguage.codeFromGroupId(b);
            int ia = ComicLanguage.priorityRank(la, "zh", info.originalLanguage);
            int ib = ComicLanguage.priorityRank(lb, "zh", info.originalLanguage);
            if (ia != ib) return Integer.compare(ia, ib);
            return a.compareTo(b);
        });
        for (String gid : groupIds) {
            info.groups.add(new ComicPlan.Group(gid, groupTitle(gid)));
            List<ComicPlan.Chapter> list = byGroup.get(gid);
            Collections.sort(list, (a, b) -> {
                String na = rawChapterNumbers.get(a.chapterId), nb = rawChapterNumbers.get(b.chapterId);
                int c = compareChapterNum(na, nb);
                if (c != 0) return c;
                return ComicPlan.naturalCompare(a.title, b.title);
            });
            // Stable volume sort preserves chapter order within each volume. Keep unknown
            // volumes in their original slots to avoid a non-transitive mixed comparator.
            List<ComicPlan.Chapter> numbered = new ArrayList<>();
            for (ComicPlan.Chapter ch : list) if (volumes.containsKey(ch.chapterId)) numbered.add(ch);
            numbered.sort(Comparator.comparing(ch -> volumes.get(ch.chapterId)));
            int next = 0;
            for (int i = 0; i < list.size(); i++) {
                if (volumes.containsKey(list.get(i).chapterId)) list.set(i, numbered.get(next++));
            }
            int order = 1;
            for (ComicPlan.Chapter ch : list) {
                info.chapters.add(new ComicPlan.Chapter(ch.chapterId, ch.groupId, ch.title, order++, ch.pages, ch.issueCount, ch.declaredTotal));
            }
        }
        return info;
    }

    static String editionKey(String group, String volume, String number, String id) {
        BigDecimal n = parseDec(number == null ? null : number.trim());
        if (n == null) return group + "/extra/" + id;
        String vol = volume == null ? "" : volume.trim();
        BigDecimal v = parseDec(vol);
        return group + "/" + (v == null ? vol : v.stripTrailingZeros().toPlainString())
                + "/" + n.stripTrailingZeros().toPlainString();
    }

    // Data remains intact for version switching, retries and existing receipts.
    static List<List<ComicPlan.Chapter>> editionRows(ComicPlan.Work book) {
        Map<String,List<ComicPlan.Chapter>> rows = new LinkedHashMap<>();
        for (ComicPlan.Chapter ch : ComicPlan.defaultChapterOrder(book.chapters, book.groups)) {
            String key = book.editionKeys.getOrDefault(ch.key(), ch.key());
            rows.computeIfAbsent(key, ignored -> new ArrayList<>()).add(ch);
        }
        for (List<ComicPlan.Chapter> row : rows.values()) {
            if (row.size() > 1) row.sort(Comparator.comparingInt(c -> c.issueCount));
        }
        return new ArrayList<>(rows.values());
    }

    private static String groupTitle(String gid) {
        return ComicLanguage.readableLabel(ComicLanguage.codeFromGroupId(gid));
    }

    /** Compare MangaDex chapter numbers (decimals supported); null/extras sort after numbered chapters. */
    static int compareChapterNum(String a, String b) {
        BigDecimal da = parseDec(a), db = parseDec(b);
        if (da == null && db == null) return 0;
        if (da == null) return 1;
        if (db == null) return -1;
        int c = da.compareTo(db);
        return c;
    }

    private static BigDecimal parseDec(String s) {
        if (s == null || !s.matches("\\d+(\\.\\d+)?")) return null;
        try { return new BigDecimal(s); } catch (NumberFormatException e) { return null; }
    }

    @Override
    public List<PageSpec> getPages(String workId, String groupId, String chapterId, CancelToken cancel)
            throws ComicSourceException {
        String wid = workUuid(workId);
        String cid = chapterId == null ? "" : chapterId.trim().toLowerCase(Locale.ROOT);
        if (!UUID_RE.matcher(cid).matches()) throw new ComicSourceException("chapter_missing", "章节 ID 无效");

        // 1. Verify chapter exists in current feed (never fall back to chapter 1)
        boolean found = false;
        int expectedPages = 0, offset = 0, limit = 500, total = -1;
        while (offset <= 9500 && !found) {
            if (cancel != null) cancel.check();
            String qs = "/manga/" + wid + "/feed?limit=" + limit + "&offset=" + offset
                    + "&contentRating[]=safe&order[chapter]=asc&includes[]=scanlation_group";
            Map<String, Object> payload = obj(parseJsonSafe(getJson(qs, "catalog", cancel)));
            ensureOk(payload);
            List<Object> items = arr(payload.get("data"));
            if (total < 0) total = intVal(payload.get("total"), items.size());
            for (Object o : items) {
                Map<String, Object> item = obj(o);
                if (!"chapter".equals(str(item.get("type")))) continue;
                String id = str(item.get("id"));
                if (id != null && cid.equals(id.toLowerCase(Locale.ROOT))) {
                    Map<String, Object> attrs = obj(item.get("attributes"));
                    String extUrl = str(attrs.get("externalUrl"));
                    expectedPages = intVal(attrs.get("pages"), 0);
                    if ((extUrl != null && !extUrl.isEmpty()) || expectedPages <= 0) {
                        throw new ComicSourceException("download_forbidden", "外部托管或无可用页图的章节不支持直接下载");
                    }
                    found = true;
                    break;
                }
            }
            offset += items.size();
            if (items.size() < limit || offset >= total) break;
        }
        if (!found) throw new ComicSourceException("chapter_missing", "指定章节不在当前作品目录中，请刷新目录后重选");

        // 2. Fetch at-home page server list
        Map<String, Object> ah = obj(parseJsonSafe(getJson("/at-home/server/" + cid, "chapter", cancel)));
        if (!"ok".equals(str(ah.get("result")))) {
            throw new ComicSourceException("source_unavailable", "来源未返回可用的图片服务器清单", true);
        }
        String baseUrl = str(ah.get("baseUrl"));
        Map<String, Object> chapterBlock = obj(ah.get("chapter"));
        String hash = str(chapterBlock.get("hash"));
        List<Object> files = arr(chapterBlock.get("data"));
        if (baseUrl == null || !baseUrl.startsWith("https://") || hash == null || !hash.matches("[a-zA-Z0-9_-]{1,128}") || files.isEmpty()) {
            throw new ComicSourceException("missing_pages", "来源未返回有效页面清单");
        }
        if (expectedPages > 0 && files.size() != expectedPages) {
            throw new ComicSourceException("missing_pages", "章节页数不完整（声明 " + expectedPages + "，实际 " + files.size() + "）");
        }
        String base;
        try { base = baseUrl; }
        catch (Exception e) { throw new ComicSourceException("page_invalid", "图片服务器地址非法"); }
        URI baseUri = URI.create(base);
        String baseHost = baseUri.getHost() == null ? "" : baseUri.getHost().toLowerCase(Locale.ROOT);
        if (!isImageHost(baseHost)) throw new ComicSourceException("page_invalid", "图片服务器域名不在白名单内");

        Integer declared = expectedPages > 0 ? expectedPages : null;
        List<PageSpec> out = new ArrayList<>();
        for (int i = 0; i < files.size(); i++) {
            String fname = str(files.get(i));
            if (fname == null || fname.isEmpty() || fname.contains("?") || fname.contains("#") || fname.contains("/") || fname.contains("\\")) {
                throw new ComicSourceException("page_invalid", "页面文件名不合法");
            }
            String url = baseUrl.replaceAll("/+$", "") + "/data/" + hash + "/" + fname;
            out.add(new PageSpec(i + 1, cid + "/" + hash + "/" + fname,
                    url, id(), wid, groupId, cid, declared));
        }
        return out;
    }

    // Old favorites may still store the 512px URL. Prefer a thumbnail in grids.
    byte[] fetchCover(String url, boolean thumbnail, CancelToken cancel)
            throws IOException, ComicSourceException {
        if (url == null || !url.matches("https://uploads[.]mangadex[.]org/covers/[a-fA-F0-9-]+/[a-zA-Z0-9_-]+[.](jpg|png|jpeg|webp)([.](256|512)[.]jpg)?")) {
            return null;
        }
        String base = url.replaceFirst("[.](256|512)[.]jpg$", "");
        String preferred = base + (thumbnail ? ".256.jpg" : ".512.jpg");
        for (String candidate : new String[] { preferred, base }) {
            Resp r = request(cancel, candidate, true, UPLOADS_HOST, "*.mangadex.network");
            if (r.status == 404 || r.status == 200 && r.ctype.equalsIgnoreCase("text/html")) continue;
            if (r.status != 200 || !r.ctype.startsWith("image/") || r.body.length == 0) return null;
            return r.body;
        }
        return null;
    }

    private static boolean isImageHost(String host) {
        String h = host.toLowerCase(Locale.ROOT);
        return UPLOADS_HOST.equals(h) || h.endsWith(".mangadex.network");
    }

    @Override
    public void fetchPageToFile(PageSpec spec, java.io.File dest, CancelToken cancel)
            throws ComicSourceException, IOException {
        validatePageSpec(spec);
        if (cancel != null) cancel.check();
        if (transport instanceof UrlConnectionTransport) {
            UrlConnectionTransport urlTx = (UrlConnectionTransport) transport;
            long gen = cancel == null ? 0L : cancel.awaitRequest();
            int status;
            try {
                status = urlTx.getToFile(cancel == null ? new CancelToken() : cancel, gen,
                        spec.url, dest, MAX_IMAGE_BYTES, "uploads.mangadex.org", "*.mangadex.network");
            } catch (IOException | RuntimeException e) {
                if (cancel != null && cancel.isCancelled()) {
                    throw new ComicSourceException("cancelled", "已取消", false);
                }
                throw new ComicSourceException("network_failed", "下载图片网络失败", true, e);
            }
            checkPageHttpStatus(status);
            if (!dest.isFile() || dest.length() == 0L || dest.length() > MAX_IMAGE_BYTES) {
                throw new ComicSourceException("page_invalid", "图片内容为空或超出大小限制", false);
            }
            try {
                ComicImage.inspect(dest, MAX_IMAGE_PIXELS);
            } catch (ComicImage.BadImage e) {
                throw new ComicSourceException("page_invalid", "图片校验未通过（" + e.reason + "）", false);
            }
            return;
        }
        // Custom/test Transport fallback: keep full compatibility with in-memory test transports.
        byte[] body = fetchPage(spec, cancel);
        java.nio.file.Files.write(dest.toPath(), body);
    }

    private void validatePageSpec(PageSpec spec) throws ComicSourceException {
        if (spec == null || spec.url == null) throw new ComicSourceException("page_invalid", "页面描述为空");
        if (!id().equals(spec.sourceId)) {
            throw new ComicSourceException("chapter_identity_mismatch", "页面资源不属于当前来源，拒绝跨源取图");
        }
        String host;
        try {
            URI u = URI.create(spec.url);
            if (!"https".equalsIgnoreCase(u.getScheme())) throw new ComicSourceException("page_invalid", "图片地址必须使用 HTTPS");
            host = u.getHost() == null ? "" : u.getHost().toLowerCase(Locale.ROOT);
        } catch (ComicSourceException e) {
            throw e;
        } catch (RuntimeException e) {
            throw new ComicSourceException("page_invalid", "图片地址不合法");
        }
        if (!isImageHost(host)) throw new ComicSourceException("page_invalid", "图片域名不在来源白名单内");
    }

    private static void checkPageHttpStatus(int status) throws ComicSourceException {
        if (status == 429) throw new ComicSourceException("http_429", "图片请求过于频繁（HTTP 429），建议退避后重试", true);
        if (status == 401) throw new ComicSourceException("login_required", "图片需要登录后访问", false);
        if (status == 403) throw new ComicSourceException("http_403", "图片访问被拒绝（HTTP 403）", false);
        if (status != 200) throw new ComicSourceException("network_failed", "图片请求返回 HTTP " + status, status >= 500);
    }

    @Override
    public byte[] fetchPage(PageSpec spec, CancelToken cancel) throws ComicSourceException {
        validatePageSpec(spec);
        if (cancel != null) cancel.check();
        Resp r;
        try {
            r = request(cancel, spec.url, true, "uploads.mangadex.org", "*.mangadex.network");
        } catch (IOException | RuntimeException e) {
            throw new ComicSourceException("network_failed", "下载图片网络失败", true, e);
        }
        checkPageHttpStatus(r.status);
        byte[] body = r.body;
        if (body.length == 0 || body.length > MAX_IMAGE_BYTES) {
            throw new ComicSourceException("page_invalid", "图片内容为空或超出大小限制", false);
        }
        try {
            ComicImage.inspectBytes(body, MAX_IMAGE_PIXELS);
        } catch (ComicImage.BadImage e) {
            throw new ComicSourceException("page_invalid", "图片校验未通过（" + e.reason + "）", false);
        } catch (IOException e) {
            throw new ComicSourceException("page_invalid", "图片读取失败", false);
        }
        return body;
    }

    /** Default HttpURLConnection transport with per-hop host allowlist and size caps. */
    private static final class UrlConnectionTransport implements Transport {
        @Override
        public Resp get(String url, boolean binary, String... allowedHostSuffixes) throws IOException {
            return get(new CancelToken(), 0, url, binary, allowedHostSuffixes);
        }

        @Override public Resp get(CancelToken token, long generation, String url, boolean binary,
                                  String... allowedHostSuffixes) throws IOException {
            String current = url;
            for (int hop = 0; hop <= 4; hop++) {
                URI u = URI.create(current);
                if (!"https".equalsIgnoreCase(u.getScheme()) || u.getHost() == null
                        || !hostAllowed(u.getHost(), allowedHostSuffixes)) {
                    throw new IOException("redirect or host outside allowlist");
                }
                HttpURLConnection conn = (HttpURLConnection) u.toURL().openConnection();
                conn.setInstanceFollowRedirects(false);
                boolean cover = binary && u.getPath().startsWith("/covers/");
                conn.setConnectTimeout(cover ? 8000 : 20000);
                conn.setReadTimeout(cover ? 10000 : binary ? 30000 : 25000);
                conn.setRequestMethod("GET");
                conn.setRequestProperty("User-Agent", USER_AGENT);
                if (binary) conn.setRequestProperty("Referer", "https://mangadex.org/");
                conn.setRequestProperty("Accept", binary ? "image/*" : "application/json");
                try {
                    token.track(conn, generation);
                    int status = conn.getResponseCode();
                    if (status == 301 || status == 302 || status == 303 || status == 307 || status == 308) {
                        String loc = conn.getHeaderField("Location");
                        if (loc == null) return new Resp(status, new byte[0], "");
                        current = u.resolve(loc).toString();
                        continue;
                    }
                    long cap = cover ? MAX_JSON_BYTES : binary ? MAX_IMAGE_BYTES : MAX_JSON_BYTES;
                    InputStream in = status >= 400 ? conn.getErrorStream() : conn.getInputStream();
                    byte[] data = in == null ? new byte[0] : readCapped(in, cap, token, generation);
                    String ctype = conn.getContentType();
                    int semi = ctype != null ? ctype.indexOf(';') : -1;
                    return new Resp(status, data, semi >= 0 ? ctype.substring(0, semi).trim() : (ctype == null ? "" : ctype));
                } finally {
                    token.untrack(conn);
                    conn.disconnect();
                }
            }
            throw new IOException("too many redirects");
        }

        /** Streams binary response directly to file in 64 KiB chunks without whole-image heap buffering (A08). */
        int getToFile(CancelToken token, long generation, String url, java.io.File dest, long maxBytes,
                      String... allowedHostSuffixes) throws IOException {
            String current = url;
            for (int hop = 0; hop <= 4; hop++) {
                URI u = URI.create(current);
                if (!"https".equalsIgnoreCase(u.getScheme()) || u.getHost() == null
                        || !hostAllowed(u.getHost(), allowedHostSuffixes)) {
                    throw new IOException("redirect or host outside allowlist");
                }
                HttpURLConnection conn = (HttpURLConnection) u.toURL().openConnection();
                conn.setInstanceFollowRedirects(false);
                conn.setConnectTimeout(20000);
                conn.setReadTimeout(30000);
                conn.setRequestMethod("GET");
                conn.setRequestProperty("User-Agent", USER_AGENT);
                conn.setRequestProperty("Referer", "https://mangadex.org/");
                conn.setRequestProperty("Accept", "image/*");
                try {
                    token.track(conn, generation);
                    int status = conn.getResponseCode();
                    if (status == 301 || status == 302 || status == 303 || status == 307 || status == 308) {
                        String loc = conn.getHeaderField("Location");
                        if (loc == null) return status;
                        current = u.resolve(loc).toString();
                        continue;
                    }
                    if (status != 200) return status;
                    long declared = conn.getContentLengthLong();
                    if (declared > maxBytes) throw new IOException("response exceeds size cap");
                    try (InputStream in = conn.getInputStream();
                         java.io.FileOutputStream out = new java.io.FileOutputStream(dest)) {
                        if (in == null) return status;
                        byte[] buf = new byte[65536];
                        long total = 0L;
                        for (int n; (n = in.read(buf)) != -1; ) {
                            if (token.interrupted(generation)) throw new IOException("comic request suspended");
                            total += n;
                            if (total > maxBytes) throw new IOException("response exceeds size cap");
                            out.write(buf, 0, n);
                        }
                        out.flush();
                    }
                    return status;
                } finally {
                    token.untrack(conn);
                    conn.disconnect();
                }
            }
            throw new IOException("too many redirects");
        }

        private static byte[] readCapped(InputStream in, long cap, CancelToken token, long generation) throws IOException {
            try (InputStream s = in; ByteArrayOutputStream out = new ByteArrayOutputStream()) {
                byte[] buf = new byte[65536];
                long total = 0;
                for (int n; (n = s.read(buf)) != -1; ) {
                    if (token.interrupted(generation)) throw new IOException("comic request suspended");
                    total += n;
                    if (total > cap) throw new IOException("response exceeds size cap");
                    out.write(buf, 0, n);
                }
                return out.toByteArray();
            }
        }
    }

    static boolean hostAllowed(String host, String... suffixes) {
        String h = host.toLowerCase(Locale.ROOT).replaceAll("\\.+$", "");
        for (String rule : suffixes) {
            String r = rule.toLowerCase(Locale.ROOT);
            if (r.startsWith("*.")) {
                if (h.endsWith(r.substring(1)) && !h.equals(r.substring(2))) return true;
            } else if (h.equals(r)) return true;
        }
        return false;
    }

    /** Small strict JSON parser for standard Java only. */
    private static final class JsonParser {
        private final String s;
        private int p;

        JsonParser(String s) { this.s = s == null ? "" : s; }

        Object parse() {
            skipWs();
            Object v = value();
            skipWs();
            if (p != s.length()) throw new IllegalArgumentException("trailing json data");
            return v;
        }

        private void skipWs() {
            while (p < s.length() && Character.isWhitespace(s.charAt(p))) p++;
        }

        private Object value() {
            skipWs();
            if (p >= s.length()) throw new IllegalArgumentException("unexpected end of json");
            char c = s.charAt(p);
            if (c == '{') return object();
            if (c == '[') return array();
            if (c == '"') return string();
            if (s.startsWith("true", p)) { p += 4; return Boolean.TRUE; }
            if (s.startsWith("false", p)) { p += 5; return Boolean.FALSE; }
            if (s.startsWith("null", p)) { p += 4; return null; }
            return number();
        }

        private Map<String, Object> object() {
            Map<String, Object> m = new LinkedHashMap<>();
            p++;
            skipWs();
            if (p < s.length() && s.charAt(p) == '}') { p++; return m; }
            while (true) {
                skipWs();
                String key = string();
                skipWs();
                if (p >= s.length() || s.charAt(p) != ':') throw new IllegalArgumentException("expected ':'");
                p++;
                m.put(key, value());
                skipWs();
                if (p >= s.length()) throw new IllegalArgumentException("unterminated object");
                char c = s.charAt(p++);
                if (c == '}') return m;
                if (c != ',') throw new IllegalArgumentException("expected ','");
            }
        }

        private List<Object> array() {
            List<Object> list = new ArrayList<>();
            p++;
            skipWs();
            if (p < s.length() && s.charAt(p) == ']') { p++; return list; }
            while (true) {
                list.add(value());
                skipWs();
                if (p >= s.length()) throw new IllegalArgumentException("unterminated array");
                char c = s.charAt(p++);
                if (c == ']') return list;
                if (c != ',') throw new IllegalArgumentException("expected ','");
            }
        }

        private String string() {
            if (p >= s.length() || s.charAt(p) != '"') throw new IllegalArgumentException("expected string");
            p++;
            StringBuilder sb = new StringBuilder();
            while (p < s.length()) {
                char c = s.charAt(p++);
                if (c == '"') return sb.toString();
                if (c == '\\') {
                    if (p >= s.length()) throw new IllegalArgumentException("bad escape");
                    char e = s.charAt(p++);
                    switch (e) {
                        case '"': sb.append('"'); break;
                        case '\\': sb.append('\\'); break;
                        case '/': sb.append('/'); break;
                        case 'b': sb.append('\b'); break;
                        case 'f': sb.append('\f'); break;
                        case 'n': sb.append('\n'); break;
                        case 'r': sb.append('\r'); break;
                        case 't': sb.append('\t'); break;
                        case 'u':
                            if (p + 4 > s.length()) throw new IllegalArgumentException("bad unicode escape");
                            sb.append((char) Integer.parseInt(s.substring(p, p + 4), 16));
                            p += 4;
                            break;
                        default: throw new IllegalArgumentException("unknown escape");
                    }
                } else {
                    sb.append(c);
                }
            }
            throw new IllegalArgumentException("unterminated string");
        }

        private Object number() {
            int start = p;
            while (p < s.length() && "-+0123456789.eE".indexOf(s.charAt(p)) >= 0) p++;
            if (start == p) throw new IllegalArgumentException("unexpected token at " + p);
            return new BigDecimal(s.substring(start, p));
        }
    }
}
