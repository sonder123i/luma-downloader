package app.link.mobile;

import java.io.File;
import java.io.IOException;
import java.net.URI;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Base64;
import java.util.Comparator;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Baozimh clean-room pure-JVM adapter (login-free, baozimh.org + v2.apikk.top).
 * Enforces exact chapter ID matching (C02-B) and never falls back to chapter 1.
 */
final class ComicBaozimh implements ComicSource {
    static final String SITE = "https://baozimh.org";
    static final String API = "https://v2.apikk.top";
    private static final String IMG_DEFAULT = "https://c-nd3-1.6wm.top";
    private static final String IMG_LINE2 = "https://c-nd2-1.6wm.top";
    private static final String[] SITE_HOSTS = {"baozimh.org", "www.baozimh.org"};
    private static final String[] API_HOSTS = {"v2.apikk.top"};
    private static final String[] IMAGE_HOSTS = {"c-nd3-1.6wm.top", "c-nd2-1.6wm.top", "*.6wm.top"};
    private static final Pattern SLUG_RE = Pattern.compile("^[A-Za-z0-9_.-]{1,120}$");
    private static final Pattern URL_SLUG_RE = Pattern.compile("^/(?:manga|comic)/([A-Za-z0-9_.-]{1,120})/?$");
    private static final Pattern ANCHOR_RE = Pattern.compile("<a\\b[^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>", Pattern.DOTALL | Pattern.CASE_INSENSITIVE);
    private static final Pattern CARD_TITLE_RE = Pattern.compile("<h3\\b[^>]*cardtitle[^>]*>(.*?)</h3>", Pattern.DOTALL | Pattern.CASE_INSENSITIVE);
    private static final Pattern IMG_ALT_RE = Pattern.compile("alt=\"([^\"]*)\"", Pattern.CASE_INSENSITIVE);
    private static final Pattern IMG_SRC_RE = Pattern.compile("src=\"([^\"]+)\"", Pattern.CASE_INSENSITIVE);
    private static final Pattern DATA_MID_RE = Pattern.compile("data-mid=\"([^\"]+)\"", Pattern.CASE_INSENSITIVE);
    private static final Pattern H1_RE = Pattern.compile("<h1\\b[^>]*>(.*?)</h1>", Pattern.DOTALL | Pattern.CASE_INSENSITIVE);

    private static final String STD_B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    private static final String CUSTOM_B64 = "_-9876543210abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ";

    interface Transport {
        ComicHttpUtil.Resp getText(CancelToken token, long gen, String url, String... allowedHosts) throws IOException;
        ComicHttpUtil.Resp getImage(CancelToken token, long gen, String url) throws IOException;
        default int getImageToFile(CancelToken token, long gen, String url, File dest) throws IOException {
            ComicHttpUtil.Resp r = getImage(token, gen, url);
            if (r.status == 200) Files.write(dest.toPath(), r.body);
            return r.status;
        }
    }

    private final Transport transport;
    private final long minIntervalMs;
    private long nextAllowedMs;

    ComicBaozimh() {
        this(defaultTransport(), 500L);
    }

    ComicBaozimh(Transport transport, long minIntervalMs) {
        this.transport = transport;
        this.minIntervalMs = Math.max(0L, minIntervalMs);
    }

    private static Transport defaultTransport() {
        return new Transport() {
            @Override
            public ComicHttpUtil.Resp getText(CancelToken token, long gen, String url, String... allowedHosts) throws IOException {
                return ComicHttpUtil.request(token, gen, "GET", url, null, false, SITE + "/", null, allowedHosts);
            }
            @Override
            public ComicHttpUtil.Resp getImage(CancelToken token, long gen, String url) throws IOException {
                return ComicHttpUtil.request(token, gen, "GET", url, null, true, SITE + "/", null, IMAGE_HOSTS);
            }
            @Override
            public int getImageToFile(CancelToken token, long gen, String url, File dest) throws IOException {
                return ComicHttpUtil.getToFile(token, gen, url, dest, ComicHttpUtil.MAX_IMAGE_BYTES, SITE + "/", IMAGE_HOSTS);
            }
        };
    }

    @SuppressWarnings("unchecked")
    static List<Map<String, Object>> decodeChapterImages(String encoded) throws ComicSourceException {
        if (encoded == null || !encoded.startsWith("J7r") || !encoded.endsWith("nQ")) {
            throw new ComicSourceException("page_invalid", "包子漫画章节清单格式异常（x2）");
        }
        String inner = encoded.substring(3, encoded.length() - 2);
        String t1 = "kD", t2 = "W4s";
        int total = inner.length() - t1.length() - t2.length();
        if (total < 0) throw new ComicSourceException("page_invalid", "包子漫画章节清单长度异常（x3）");
        int p3Len = total / 3;
        int p1Len = (total - p3Len) / 2;
        int p2Len = total - p3Len - p1Len;
        String p1 = inner.substring(0, p1Len);
        String m1 = inner.substring(p1Len, p1Len + t1.length());
        int p2Start = p1Len + t1.length();
        String p2 = inner.substring(p2Start, p2Start + p2Len);
        int m2Start = p2Start + p2Len;
        String m2 = inner.substring(m2Start, m2Start + t2.length());
        String p3 = inner.substring(m2Start + t2.length());
        if (!t1.equals(m1) || !t2.equals(m2) || p3.length() != p3Len) {
            throw new ComicSourceException("page_invalid", "包子漫画章节清单校验失败（x4）");
        }
        String joined = p3 + p1 + p2;
        StringBuilder unrev = new StringBuilder(joined.length());
        for (int i = 0, idx = 0; i < joined.length(); i += 7, idx++) {
            String chunk = joined.substring(i, Math.min(joined.length(), i + 7));
            if (idx % 2 == 1) unrev.append(new StringBuilder(chunk).reverse());
            else unrev.append(chunk);
        }
        StringBuilder std = new StringBuilder(unrev.length());
        for (int i = 0; i < unrev.length(); i++) {
            int k = CUSTOM_B64.indexOf(unrev.charAt(i));
            if (k < 0) throw new ComicSourceException("page_invalid", "包子漫画章节清单字符异常（x1）");
            std.append(STD_B64.charAt(k));
        }
        try {
            byte[] raw = Base64.getUrlDecoder().decode(std.toString());
            String json = new String(raw, StandardCharsets.UTF_8);
            Object parsed = ComicMangaDex.parseJson(json);
            checkOrderTokens(json);
            if (!(parsed instanceof List)) throw new ComicSourceException("page_invalid", "包子漫画章节清单不是数组");
            int count = ((List<?>) parsed).size();
            // N distinct values in [0,N] are contiguous iff the unused slot is an endpoint.
            List<Map<String, Object>> out = new ArrayList<>(java.util.Collections.nCopies(count + 1, null));
            for (Object o : (List<?>) parsed) {
                if (!(o instanceof Map)) throw new ComicSourceException("page_invalid", "包子漫画页面信息缺失");
                Map<String, Object> page = (Map<String, Object>) o;
                Object order = page.get("order");
                int n = -1;
                if (order instanceof java.math.BigDecimal) {
                    java.math.BigDecimal value = (java.math.BigDecimal) order;
                    if (value.scale() == 0) n = value.intValueExact();
                } else if (order instanceof String && ((String) order).matches("[0-9]{1,10}")) {
                    n = Integer.parseInt((String) order);
                }
                if (n < 0 || n > count || out.get(n) != null)
                    throw new ComicSourceException("page_invalid", "包子漫画页码缺失、重复或不连续");
                out.set(n, page);
            }
            if (out.get(0) != null && out.get(count) != null)
                throw new ComicSourceException("page_invalid", "包子漫画页码不连续");
            out.remove(out.get(0) == null ? 0 : count);
            for (int i = 0; i < count; i++) {
                Map<String, Object> page = out.get(i);
                int n = i + 1;
                if (!(page.get("url") instanceof String) || ((String) page.get("url")).trim().isEmpty())
                    throw new ComicSourceException("page_invalid", "第 " + n + " 页图片路径为空");
                page.put("order", n);
            }
            return out;
        } catch (RuntimeException e) {
            throw new ComicSourceException("page_invalid", "包子漫画章节清单解码失败");
        }
    }

    // BigDecimal loses the exponent spelling of 1e0. Scan validated JSON, skipping string contents.
    private static void checkOrderTokens(String json) {
        for (int i = 0; i < json.length(); i++) {
            if (json.charAt(i) != '"') continue;
            int start = i++;
            while (json.charAt(i) != '"') {
                if (json.charAt(i) == '\\') i++;
                i++;
            }
            int pos = i + 1;
            while (pos < json.length() && Character.isWhitespace(json.charAt(pos))) pos++;
            if (pos == json.length() || json.charAt(pos) != ':'
                    || !"order".equals(ComicMangaDex.parseJson(json.substring(start, i + 1)))) continue;
            pos++;
            while (Character.isWhitespace(json.charAt(pos))) pos++;
            if (json.charAt(pos) == '"') continue; // String orders are checked after decoding.
            int end = pos;
            while (end < json.length() && "-+0123456789.eE".indexOf(json.charAt(end)) >= 0) end++;
            if (!json.substring(pos, end).matches("[0-9]{1,10}")) throw new IllegalArgumentException("order");
        }
    }

    @Override public String id() { return "baozimh"; }
    @Override public String displayName() { return "包子漫画"; }
    @Override public String version() { return "1.0.0"; }
    @Override public boolean isDownloadAllowed() { return true; }

    @Override
    public boolean canHandle(String urlOrId) {
        String t = urlOrId == null ? "" : urlOrId.trim();
        if (t.toLowerCase(Locale.ROOT).startsWith("baozimh:")) {
            return SLUG_RE.matcher(t.substring(8).trim()).matches();
        }
        try {
            URI u = URI.create(t);
            String host = u.getHost() == null ? "" : u.getHost().toLowerCase(Locale.ROOT);
            return ("https".equalsIgnoreCase(u.getScheme()) || "http".equalsIgnoreCase(u.getScheme()))
                    && ("baozimh.org".equals(host) || "www.baozimh.org".equals(host))
                    && u.getPath() != null && URL_SLUG_RE.matcher(u.getPath()).matches();
        } catch (IllegalArgumentException e) {
            return false;
        }
    }

    static String extractSlug(String raw) throws ComicSourceException {
        String t = raw == null ? "" : raw.trim();
        if (t.toLowerCase(Locale.ROOT).startsWith("baozimh:")) t = t.substring(8).trim();
        if (SLUG_RE.matcher(t).matches()) return t;
        try {
            URI u = URI.create(t);
            String host = u.getHost() == null ? "" : u.getHost().toLowerCase(Locale.ROOT);
            if (("baozimh.org".equals(host) || "www.baozimh.org".equals(host)) && u.getPath() != null) {
                Matcher m = URL_SLUG_RE.matcher(u.getPath());
                if (m.matches()) return m.group(1);
            }
        } catch (IllegalArgumentException ignored) {}
        throw new ComicSourceException("no_results", "无法识别包子漫画作品 slug");
    }

    private synchronized void pace(CancelToken cancel) throws ComicSourceException {
        if (minIntervalMs <= 0) return;
        long wait = nextAllowedMs - System.currentTimeMillis();
        if (wait > 0) {
            try {
                if (cancel != null) cancel.check();
                Thread.sleep(Math.min(wait, 2000L));
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                throw new ComicSourceException("cancelled", "已取消", false);
            }
        }
        nextAllowedMs = System.currentTimeMillis() + minIntervalMs;
    }

    private String fetch(String url, CancelToken cancel, String... allowedHosts) throws ComicSourceException {
        if (cancel != null) cancel.check();
        pace(cancel);
        long gen = cancel == null ? 0L : cancel.awaitRequest();
        ComicHttpUtil.Resp r;
        try { r = transport.getText(cancel, gen, url, allowedHosts); }
        catch (IOException | RuntimeException e) {
            if (cancel != null && cancel.isCancelled()) throw new ComicSourceException("cancelled", "已取消", false);
            throw new ComicSourceException("network_failed", "连接包子漫画失败", true, e);
        }
        ComicHttpUtil.checkHttpStatus(r.status, "包子漫画 ");
        return ComicHttpUtil.utf8(r.body);
    }

    private String[] fetchDetailMeta(String slug, CancelToken cancel) throws ComicSourceException {
        String html = fetch(SITE + "/manga/" + ComicHttpUtil.urlEncode(slug), cancel, SITE_HOSTS);
        Matcher mm = DATA_MID_RE.matcher(html);
        if (!mm.find()) throw new ComicSourceException("source_unavailable", "包子漫画详情页缺少作品标识（mid）");
        String mid = mm.group(1).trim();
        Matcher h1 = H1_RE.matcher(html);
        String title = h1.find() ? ComicHttpUtil.cleanText(h1.group(1).replaceAll("<[^>]+>", "")) : slug;
        return new String[]{mid, title};
    }

    @SuppressWarnings("unchecked")
    private Map<String, Object> fetchMangaApi(String mid, CancelToken cancel) throws ComicSourceException {
        String qs = "mid=" + ComicHttpUtil.urlEncode(mid) + "&mode=all";
        String body = fetch(API + "/api/manga/get?" + qs, cancel, API_HOSTS);
        Object parsed;
        try { parsed = ComicMangaDex.parseJson(body); }
        catch (RuntimeException e) { throw new ComicSourceException("source_unavailable", "包子漫画目录 API 异常", true); }
        if (!(parsed instanceof Map)) throw new ComicSourceException("source_unavailable", "包子漫画目录 API 异常");
        Map<String, Object> root = (Map<String, Object>) parsed;
        Object code = root.get("code");
        if (!(code instanceof Number) || ((Number) code).intValue() != 200 || !(root.get("data") instanceof Map)) {
            throw new ComicSourceException("source_unavailable", "包子漫画目录 API 返回错误");
        }
        return (Map<String, Object>) root.get("data");
    }

    @Override
    public List<SearchItem> search(String query, CancelToken cancel) throws ComicSourceException {
        String kw = query == null ? "" : query.trim();
        if (kw.isEmpty()) throw new ComicSourceException("no_results", "请输入搜索关键词或粘贴包子漫画链接");
        String html = fetch(SITE + "/s?q=" + ComicHttpUtil.urlEncode(kw) + "&page=1", cancel, SITE_HOSTS);
        List<SearchItem> out = parseCards(html);
        if (out.isEmpty()) throw new ComicSourceException("no_results", "包子漫画未找到匹配作品");
        return out;
    }

    @Override
    public List<SearchItem> browse(String mode, CancelToken cancel) throws ComicSourceException {
        String html = fetch(SITE + "/", cancel, SITE_HOSTS);
        return parseCards(html);
    }

    private List<SearchItem> parseCards(String html) {
        List<SearchItem> out = new ArrayList<>();
        Set<String> seen = new LinkedHashSet<>();
        Matcher a = ANCHOR_RE.matcher(html);
        while (a.find()) {
            String path;
            try { path = URI.create(a.group(1)).getPath(); } catch (IllegalArgumentException e) { continue; }
            if (path == null) continue;
            Matcher sm = URL_SLUG_RE.matcher(path);
            if (!sm.matches()) continue;
            String slug = sm.group(1);
            if (!seen.add(slug)) continue;
            String inner = a.group(2);
            Matcher tm = CARD_TITLE_RE.matcher(inner);
            Matcher am = IMG_ALT_RE.matcher(inner);
            Matcher cm = IMG_SRC_RE.matcher(inner);
            String title = tm.find() ? ComicHttpUtil.cleanText(tm.group(1).replaceAll("<[^>]+>", ""))
                    : (am.find() ? ComicHttpUtil.cleanText(am.group(1)) : "");
            if (title.isEmpty()) continue;
            String cover = cm.find() ? cm.group(1).trim() : null;
            if (cover != null && !cover.startsWith("https://")) cover = null;
            out.add(new SearchItem(slug, title, "", "未知", "", cover, id()));
        }
        return out;
    }

    @Override
    @SuppressWarnings("unchecked")
    public ComicPlan.Work getCatalog(String workId, CancelToken cancel) throws ComicSourceException {
        String slug = extractSlug(workId);
        String[] meta = fetchDetailMeta(slug, cancel);
        Map<String, Object> data = fetchMangaApi(meta[0], cancel);
        List<Object[]> parsed = new ArrayList<>();
        Set<String> seen = new LinkedHashSet<>();
        Object rawCh = data.get("chapters");
        if (rawCh instanceof List) {
            for (Object o : (List<?>) rawCh) {
                if (!(o instanceof Map)) continue;
                Map<String, Object> m = (Map<String, Object>) o;
                String chId = m.get("id") == null ? "" : String.valueOf(m.get("id")).trim();
                if (chId.isEmpty() || !seen.add(chId)) continue;
                Map<String, Object> attrs = m.get("attributes") instanceof Map ? (Map<String, Object>) m.get("attributes") : Map.of();
                String title = attrs.get("title") == null ? ("章节 " + chId) : ComicHttpUtil.cleanText(String.valueOf(attrs.get("title")));
                int order = attrs.get("order") instanceof Number ? ((Number) attrs.get("order")).intValue() : 0;
                parsed.add(new Object[]{order, chId, title});
            }
        }
        parsed.sort(Comparator.comparingInt((Object[] a) -> (Integer) a[0]).thenComparing(a -> (String) a[1]));

        ComicPlan.Work work = new ComicPlan.Work();
        work.sourceId = id();
        work.workId = slug;
        String apiTitle = data.get("title") == null ? "" : String.valueOf(data.get("title")).trim();
        work.title = apiTitle.isEmpty() ? meta[1] : apiTitle;
        Object apiCover = data.get("cover");
        if (apiCover != null) {
            String cv = String.valueOf(apiCover).trim();
            if (cv.startsWith("https://")) work.coverUrl = cv;
        }
        Object apiDesc = data.get("desc");
        if (apiDesc != null) work.description = ComicHttpUtil.cleanText(String.valueOf(apiDesc));
        work.language = "zh";
        work.direction = "ltr";
        String st = data.get("status") == null ? "" : String.valueOf(data.get("status"));
        work.statusText = (st.contains("連載") || st.contains("连载") || "ongoing".equalsIgnoreCase(st)) ? "连载中"
                : ((st.contains("完結") || st.contains("完结") || "completed".equalsIgnoreCase(st)) ? "已完结" : "未知");
        if (!parsed.isEmpty()) {
            work.groups.add(new ComicPlan.Group("main", "正篇"));
            int ord = 1;
            for (Object[] row : parsed) {
                work.chapters.add(new ComicPlan.Chapter((String) row[1], "main", (String) row[2], ord++, List.of(), 0));
            }
        }
        return work;
    }

    @Override
    @SuppressWarnings("unchecked")
    public List<PageSpec> getPages(String workId, String groupId, String chapterId, CancelToken cancel)
            throws ComicSourceException {
        String slug = extractSlug(workId);
        String reqCh = chapterId == null ? "" : chapterId.trim();
        if (reqCh.isEmpty()) throw new ComicSourceException("chapter_missing", "未指定有效的章节 ID");
        String[] meta = fetchDetailMeta(slug, cancel);
        Map<String, Object> data = fetchMangaApi(meta[0], cancel);
        int matches = 0;
        Object rawCh = data.get("chapters");
        if (rawCh instanceof List) {
            for (Object o : (List<?>) rawCh) {
                if (!(o instanceof Map)) continue;
                String rid = ((Map<String, Object>) o).get("id") == null ? "" : String.valueOf(((Map<String, Object>) o).get("id")).trim();
                if (reqCh.equals(rid)) matches++;
            }
        }
        if (matches == 0) throw new ComicSourceException("chapter_missing", "目录中不存在指定章节，禁止回退第 1 话");
        if (matches > 1) throw new ComicSourceException("chapter_identity_mismatch", "目录中存在重复章节 ID");

        String qs = "m=" + ComicHttpUtil.urlEncode(meta[0]) + "&c=" + ComicHttpUtil.urlEncode(reqCh);
        String body = fetch(API + "/api/v2/chapter/getinfo?" + qs, cancel, API_HOSTS);
        Object parsed;
        try { parsed = ComicMangaDex.parseJson(body); }
        catch (RuntimeException e) { throw new ComicSourceException("source_unavailable", "包子漫画章节接口异常", true); }
        if (!(parsed instanceof Map)) throw new ComicSourceException("source_unavailable", "包子漫画章节数据为空");
        Map<String, Object> root = (Map<String, Object>) parsed;
        if (!(root.get("code") instanceof Number) || ((Number) root.get("code")).intValue() != 200
                || !(root.get("data") instanceof Map)) {
            throw new ComicSourceException("source_unavailable", "包子漫画章节数据为空");
        }
        Object infoObj = ((Map<String, Object>) root.get("data")).get("info");
        if (!(infoObj instanceof Map)) throw new ComicSourceException("source_unavailable", "包子漫画章节信息为空");
        Object imgsObj = ((Map<String, Object>) infoObj).get("images");
        if (!(imgsObj instanceof Map)) throw new ComicSourceException("page_invalid", "包子漫画图片清单为空");
        Map<String, Object> imgs = (Map<String, Object>) imgsObj;
        String enc = imgs.get("images") == null ? "" : String.valueOf(imgs.get("images")).trim();
        int line = imgs.get("line") instanceof Number ? ((Number) imgs.get("line")).intValue() : 0;
        List<Map<String, Object>> decoded = decodeChapterImages(enc);
        if (decoded.isEmpty()) throw new ComicSourceException("page_invalid", "包子漫画章节解码后为空");
        String host = line == 2 ? IMG_LINE2 : IMG_DEFAULT;

        List<PageSpec> out = new ArrayList<>(decoded.size());
        for (int i = 0; i < decoded.size(); i++) {
            String rel = ((String) decoded.get(i).get("url")).trim();
            String url = rel.startsWith("https://") ? rel : (host + (rel.startsWith("/") ? rel : ("/" + rel)));
            URI u;
            try { u = URI.create(url); }
            catch (IllegalArgumentException e) { throw new ComicSourceException("page_invalid", "图片路径格式异常"); }
            if (!"https".equalsIgnoreCase(u.getScheme()) || !ComicHttpUtil.hostAllowed(u.getHost(), IMAGE_HOSTS)) {
                throw new ComicSourceException("page_invalid", "第 " + (i + 1) + " 页图片域名不在白名单内");
            }
            out.add(new PageSpec(i + 1, ComicDownloadJob.resourcePageId(reqCh, i + 1, u),
                    url, id(), slug, groupId == null ? "main" : groupId, reqCh, decoded.size()));
        }
        return out;
    }

    private void validatePage(PageSpec spec) throws ComicSourceException {
        if (spec == null || spec.url == null) throw new ComicSourceException("page_invalid", "页面描述为空");
        if (!id().equals(spec.sourceId)) throw new ComicSourceException("chapter_identity_mismatch", "拒绝跨源取图");
        URI u = URI.create(spec.url);
        if (!"https".equalsIgnoreCase(u.getScheme()) || !ComicHttpUtil.hostAllowed(u.getHost(), IMAGE_HOSTS)) {
            throw new ComicSourceException("page_invalid", "包子漫画图片域名不在白名单内");
        }
    }

    @Override
    public void fetchPageToFile(PageSpec spec, File dest, CancelToken cancel) throws ComicSourceException, IOException {
        validatePage(spec);
        if (cancel != null) cancel.check();
        pace(cancel);
        long gen = cancel == null ? 0L : cancel.awaitRequest();
        int status;
        try { status = transport.getImageToFile(cancel, gen, spec.url, dest); }
        catch (IOException | RuntimeException e) {
            if (cancel != null && cancel.isCancelled()) throw new ComicSourceException("cancelled", "已取消", false);
            throw new ComicSourceException("network_failed", "下载图片失败", true, e);
        }
        ComicHttpUtil.checkHttpStatus(status, "包子漫画图片 ");
        try { ComicImage.inspectWithWebp(dest, ComicHttpUtil.MAX_IMAGE_PIXELS); }
        catch (ComicImage.BadImage bad) { throw new ComicSourceException("page_invalid", "图片校验未通过（" + bad.reason + "）", false); }
    }

    @Override
    public byte[] fetchPage(PageSpec spec, CancelToken cancel) throws ComicSourceException {
        validatePage(spec);
        if (cancel != null) cancel.check();
        pace(cancel);
        long gen = cancel == null ? 0L : cancel.awaitRequest();
        ComicHttpUtil.Resp r;
        try { r = transport.getImage(cancel, gen, spec.url); }
        catch (IOException | RuntimeException e) { throw new ComicSourceException("network_failed", "下载图片失败", true, e); }
        ComicHttpUtil.checkHttpStatus(r.status, "包子漫画图片 ");
        if (r.body.length == 0 || r.body.length > ComicHttpUtil.MAX_IMAGE_BYTES) {
            throw new ComicSourceException("page_invalid", "图片内容为空或超限", false);
        }
        try { ComicImage.inspectBytesWithWebp(r.body, ComicHttpUtil.MAX_IMAGE_PIXELS); }
        catch (IOException bad) { throw new ComicSourceException("page_invalid", "图片校验未通过", false); }
        return r.body;
    }
}
