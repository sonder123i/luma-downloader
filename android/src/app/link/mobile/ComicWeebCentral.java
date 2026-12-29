package app.link.mobile;

import java.io.File;
import java.io.IOException;
import java.net.URI;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * WeebCentral clean-room pure-JVM adapter (login-free English manga via HTMX HTML).
 */
final class ComicWeebCentral implements ComicSource {
    static final String ORIGIN = "https://weebcentral.com";
    private static final String[] API_HOSTS = {"weebcentral.com"};
    private static final String[] IMAGE_HOSTS = {
            "weebcentral.com", "*.planeptune.us", "*.compsci88.com",
            "*.lowee.us", "*.mangasee123.com", "*.scans-hot.lean.us"
    };
    private static final Pattern ULID_RE = Pattern.compile("[0-9A-HJKMNP-TV-Z]{26}", Pattern.CASE_INSENSITIVE);
    private static final Pattern ANCHOR_RE = Pattern.compile("<a\\b[^>]*href=\"([^\"]+)\"[^>]*>(.*?)</a>", Pattern.DOTALL | Pattern.CASE_INSENSITIVE);
    private static final Pattern IMG_ALT_RE = Pattern.compile("alt=\"([^\"]*)\"", Pattern.CASE_INSENSITIVE);
    private static final Pattern IMG_SRC_RE = Pattern.compile("(?:src|data-src)=\"([^\"]+)\"", Pattern.CASE_INSENSITIVE);
    private static final Pattern IMG_TAG_RE = Pattern.compile("<img\\b[^>]*>", Pattern.CASE_INSENSITIVE);
    private static final Pattern SPAN_RE = Pattern.compile("<span\\b[^>]*>([^<]{1,120})</span>", Pattern.CASE_INSENSITIVE);
    private static final Pattern H1_RE = Pattern.compile("<h1\\b[^>]*>(.*?)</h1>", Pattern.DOTALL | Pattern.CASE_INSENSITIVE);
    private static final Pattern TITLE_RE = Pattern.compile("<title\\b[^>]*>(.*?)</title>", Pattern.DOTALL | Pattern.CASE_INSENSITIVE);

    interface Transport {
        ComicHttpUtil.Resp getText(CancelToken token, long gen, String url, boolean htmx) throws IOException;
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

    ComicWeebCentral() {
        this(defaultTransport(), 500L);
    }

    ComicWeebCentral(Transport transport, long minIntervalMs) {
        this.transport = transport;
        this.minIntervalMs = Math.max(0L, minIntervalMs);
    }

    private static Transport defaultTransport() {
        return new Transport() {
            @Override
            public ComicHttpUtil.Resp getText(CancelToken token, long gen, String url, boolean htmx) throws IOException {
                Map<String, String> headers = htmx
                        ? Map.of("Accept", "text/html,*/*;q=0.8", "HX-Request", "true")
                        : Map.of("Accept", "text/html,*/*;q=0.8");
                return ComicHttpUtil.request(token, gen, "GET", url, null, false, ORIGIN + "/", headers, API_HOSTS);
            }
            @Override
            public ComicHttpUtil.Resp getImage(CancelToken token, long gen, String url) throws IOException {
                return ComicHttpUtil.request(token, gen, "GET", url, null, true, ORIGIN + "/", null, IMAGE_HOSTS);
            }
            @Override
            public int getImageToFile(CancelToken token, long gen, String url, File dest) throws IOException {
                return ComicHttpUtil.getToFile(token, gen, url, dest, ComicHttpUtil.MAX_IMAGE_BYTES, ORIGIN + "/", IMAGE_HOSTS);
            }
        };
    }

    @Override public String id() { return "weebcentral"; }
    @Override public String displayName() { return "WeebCentral（英文）"; }
    @Override public String version() { return "1.0.0"; }
    @Override public boolean isDownloadAllowed() { return true; }

    @Override
    public boolean canHandle(String urlOrId) {
        String t = urlOrId == null ? "" : urlOrId.trim();
        if (ULID_RE.matcher(t).matches()) return true;
        try {
            URI u = URI.create(t);
            String host = u.getHost() == null ? "" : u.getHost().toLowerCase(Locale.ROOT);
            return ("https".equalsIgnoreCase(u.getScheme()) || "http".equalsIgnoreCase(u.getScheme()))
                    && ("weebcentral.com".equals(host) || "www.weebcentral.com".equals(host))
                    && u.getPath() != null && (u.getPath().contains("/series/") || u.getPath().contains("/chapters/"));
        } catch (IllegalArgumentException e) {
            return false;
        }
    }

    static String extractUlid(String input) throws ComicSourceException {
        if (input == null) throw new ComicSourceException("no_results", "无法识别 WeebCentral 作品 ULID");
        Matcher m = ULID_RE.matcher(input);
        if (m.find()) return m.group().toUpperCase(Locale.ROOT);
        throw new ComicSourceException("no_results", "无法识别 WeebCentral 作品 ULID");
    }

    private static String absUrl(String raw) {
        String t = raw == null ? "" : raw.trim();
        if (t.isEmpty()) return "";
        if (t.startsWith("//")) return "https:" + t;
        if (t.startsWith("/")) return ORIGIN + t;
        return t;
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

    private String fetchHtml(String pathAndQuery, boolean htmx, CancelToken cancel) throws ComicSourceException {
        if (cancel != null) cancel.check();
        pace(cancel);
        long gen = cancel == null ? 0L : cancel.awaitRequest();
        ComicHttpUtil.Resp r;
        try {
            r = transport.getText(cancel, gen, ORIGIN + pathAndQuery, htmx);
        } catch (IOException | RuntimeException e) {
            if (cancel != null && cancel.isCancelled()) throw new ComicSourceException("cancelled", "已取消", false);
            throw new ComicSourceException("network_failed", "连接 WeebCentral 失败", true, e);
        }
        ComicHttpUtil.checkHttpStatus(r.status, "WeebCentral ");
        return ComicHttpUtil.utf8(r.body);
    }

    private List<SearchItem> parseCards(String html) {
        List<SearchItem> out = new ArrayList<>();
        Set<String> seen = new LinkedHashSet<>();
        Matcher a = ANCHOR_RE.matcher(html);
        while (a.find()) {
            String href = a.group(1);
            if (!href.contains("/series/")) continue;
            Matcher um = ULID_RE.matcher(href);
            if (!um.find()) continue;
            String ulid = um.group().toUpperCase(Locale.ROOT);
            if (!seen.add(ulid)) continue;
            String inner = a.group(2);
            Matcher altM = IMG_ALT_RE.matcher(inner);
            Matcher srcM = IMG_SRC_RE.matcher(inner);
            String alt = altM.find() ? ComicHttpUtil.cleanText(altM.group(1)) : "";
            String src = srcM.find() ? absUrl(srcM.group(1)) : "";
            if (alt.isEmpty() && src.isEmpty()) continue;
            String title = alt.replaceAll("(?i)\\s+cover$", "").trim();
            if (title.isEmpty()) title = ulid.substring(0, 8);
            String cover = src.isEmpty() ? ("https://temp.compsci88.com/cover/fallback/" + ulid + ".jpg") : src;
            out.add(new SearchItem(ulid, title, "", "未知", "", cover, id()));
        }
        return out;
    }

    private List<String[]> parseChapterList(String html) {
        List<String[]> out = new ArrayList<>();
        Set<String> seen = new LinkedHashSet<>();
        Matcher a = ANCHOR_RE.matcher(html);
        while (a.find()) {
            String href = a.group(1);
            if (!href.contains("/chapters/")) continue;
            Matcher um = ULID_RE.matcher(href);
            if (!um.find()) continue;
            String ulid = um.group().toUpperCase(Locale.ROOT);
            if (!seen.add(ulid)) continue;
            String inner = a.group(2);
            Matcher sp = SPAN_RE.matcher(inner);
            String name = sp.find() ? ComicHttpUtil.cleanText(sp.group(1)) : ComicHttpUtil.cleanText(inner.replaceAll("<[^>]+>", " "));
            if (name.length() > 80) name = name.substring(0, 80);
            if (name.isEmpty()) name = "Chapter " + ulid.substring(ulid.length() - 6);
            out.add(new String[]{ulid, name});
        }
        return out;
    }

    @Override
    public List<SearchItem> search(String query, CancelToken cancel) throws ComicSourceException {
        String kw = query == null ? "" : query.trim();
        if (kw.isEmpty()) throw new ComicSourceException("no_results", "请输入搜索关键词或粘贴 WeebCentral 链接");
        String q = ComicHttpUtil.urlEncode(kw);
        String html = fetchHtml("/search/data?text=" + q + "&sort=Popularity&order=Descending&limit=24&offset=0&display_mode=Full+Display", true, cancel);
        List<SearchItem> items = parseCards(html);
        if (items.isEmpty()) throw new ComicSourceException("no_results", "WeebCentral 未找到匹配漫画，可尝试英文名");
        return items;
    }

    @Override
    public List<SearchItem> browse(String mode, CancelToken cancel) throws ComicSourceException {
        String html = "update".equals(mode)
                ? fetchHtml("/", false, cancel)
                : fetchHtml("/search/data?author=&text=&sort=Popularity&order=Descending&official=Any&anime=Any&adult=Any&display_mode=Full+Display", true, cancel);
        return parseCards(html);
    }

    @Override
    public ComicPlan.Work getCatalog(String workId, CancelToken cancel) throws ComicSourceException {
        String ulid = extractUlid(workId);
        String detailHtml = fetchHtml("/series/" + ulid, false, cancel);
        String chHtml = fetchHtml("/series/" + ulid + "/full-chapter-list", true, cancel);
        Matcher h1 = H1_RE.matcher(detailHtml);
        String title = h1.find() ? ComicHttpUtil.cleanText(h1.group(1).replaceAll("<[^>]+>", "")) : "";
        if (title.isEmpty()) {
            Matcher ti = TITLE_RE.matcher(detailHtml);
            if (ti.find()) title = ComicHttpUtil.cleanText(ti.group(1)).replaceAll("(?i)\\s*\\|\\s*Weeb Central$", "");
        }
        String plain = ComicHttpUtil.cleanText(detailHtml.replaceAll("<[^>]+>", " "));
        String author = extractBetween(plain, "Author\\(s\\):\\s*(.+?)\\s*(?:Tags?\\(s\\)|Type:|Status:|Released:|Official)");
        String statusRaw = extractBetween(plain, "Status:\\s*([A-Za-z]+)").toLowerCase(Locale.ROOT);
        String statusZh = statusRaw.contains("complete") ? "已完结" : (statusRaw.contains("ongoing") ? "连载中" : "未知");

        List<String[]> entries = parseChapterList(chHtml);
        Collections.reverse(entries);
        ComicPlan.Work work = new ComicPlan.Work();
        work.sourceId = id();
        work.workId = ulid;
        work.title = title.isEmpty() ? ("Series " + ulid.substring(0, 8)) : title;
        work.author = author;
        work.statusText = statusZh;
        work.coverUrl = "https://temp.compsci88.com/cover/fallback/" + ulid + ".jpg";
        work.language = "en";
        work.direction = "rtl";
        if (!entries.isEmpty()) {
            work.groups.add(new ComicPlan.Group("lang:en", "English"));
            int order = 1;
            for (String[] e : entries) {
                work.chapters.add(new ComicPlan.Chapter(e[0], "lang:en", e[1], order++, List.of(), 0));
            }
        }
        return work;
    }

    private static String extractBetween(String text, String regex) {
        Matcher m = Pattern.compile(regex, Pattern.CASE_INSENSITIVE).matcher(text);
        return m.find() ? ComicHttpUtil.cleanText(m.group(1)) : "";
    }

    @Override
    public List<PageSpec> getPages(String workId, String groupId, String chapterId, CancelToken cancel)
            throws ComicSourceException {
        String ulid = extractUlid(workId);
        String reqCh = chapterId == null ? "" : chapterId.trim().toUpperCase(Locale.ROOT);
        if (!ULID_RE.matcher(reqCh).matches()) throw new ComicSourceException("chapter_missing", "无效的 WeebCentral 章节 ULID");

        String chHtml = fetchHtml("/series/" + ulid + "/full-chapter-list", true, cancel);
        boolean found = false;
        for (String[] e : parseChapterList(chHtml)) {
            if (reqCh.equals(e[0])) { found = true; break; }
        }
        if (!found) throw new ComicSourceException("chapter_missing", "目录中不存在指定章节，禁止回退第 1 话");

        String imgHtml = fetchHtml("/chapters/" + reqCh + "/images?is_prev=False", true, cancel);
        List<String> urls = new ArrayList<>();
        Set<String> seen = new LinkedHashSet<>();
        Matcher im = IMG_TAG_RE.matcher(imgHtml);
        while (im.find()) {
            Matcher sm = IMG_SRC_RE.matcher(im.group());
            if (!sm.find()) continue;
            String src = absUrl(sm.group(1));
            String low = src.toLowerCase(Locale.ROOT);
            if (low.contains("/static/") || low.matches(".*(brand|logo|icon|avatar|badge).*")) continue;
            if (!low.matches(".*\\.(jpe?g|png|webp|avif|gif)(\\?.*)?$") && !low.contains("planeptune")) continue;
            if (seen.add(src)) urls.add(src);
        }
        if (urls.isEmpty()) throw new ComicSourceException("page_invalid", "未解析到章节图片");
        List<PageSpec> out = new ArrayList<>(urls.size());
        for (int i = 0; i < urls.size(); i++) {
            String u = urls.get(i);
            URI uri = URI.create(u);
            if (!"https".equalsIgnoreCase(uri.getScheme()) || !ComicHttpUtil.hostAllowed(uri.getHost(), IMAGE_HOSTS)) {
                throw new ComicSourceException("page_invalid", "第 " + (i + 1) + " 页图片域名不在白名单内");
            }
            out.add(new PageSpec(i + 1, reqCh + "-" + String.format(Locale.ROOT, "%03d", i + 1),
                    u, id(), ulid, groupId == null ? "lang:en" : groupId, reqCh, urls.size()));
        }
        return out;
    }

    private void validatePage(PageSpec spec) throws ComicSourceException {
        if (spec == null || spec.url == null) throw new ComicSourceException("page_invalid", "页面描述为空");
        if (!id().equals(spec.sourceId)) throw new ComicSourceException("chapter_identity_mismatch", "拒绝跨源取图");
        URI u = URI.create(spec.url);
        if (!"https".equalsIgnoreCase(u.getScheme()) || !ComicHttpUtil.hostAllowed(u.getHost(), IMAGE_HOSTS)) {
            throw new ComicSourceException("page_invalid", "WeebCentral 图片域名不在白名单内");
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
        ComicHttpUtil.checkHttpStatus(status, "WeebCentral 图片 ");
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
        ComicHttpUtil.checkHttpStatus(r.status, "WeebCentral 图片 ");
        if (r.body.length == 0 || r.body.length > ComicHttpUtil.MAX_IMAGE_BYTES) {
            throw new ComicSourceException("page_invalid", "图片内容为空或超限", false);
        }
        try { ComicImage.inspectBytesWithWebp(r.body, ComicHttpUtil.MAX_IMAGE_PIXELS); }
        catch (IOException bad) { throw new ComicSourceException("page_invalid", "图片校验未通过", false); }
        return r.body;
    }
}
