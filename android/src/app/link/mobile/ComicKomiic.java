package app.link.mobile;

import java.io.File;
import java.io.IOException;
import java.math.BigDecimal;
import java.net.URI;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Komiic clean-room pure-JVM adapter (anonymous GraphQL API, no login).
 * Typically requires international network / VPN access.
 */
final class ComicKomiic implements ComicSource {
    static final String ORIGIN = "https://komiic.com";
    static final String GRAPHQL_URL = ORIGIN + "/api/query";
    private static final String[] ALLOWED_HOSTS = {"komiic.com", "www.komiic.com", "*.komiic.com"};
    private static final Pattern URL_RE = Pattern.compile("/comic/([A-Za-z0-9_-]{1,64})(?:/|$)");
    private static final Pattern ID_RE = Pattern.compile("^[0-9]{1,20}$");
    private static final Pattern KID_RE = Pattern.compile("^[A-Za-z0-9._-]{1,128}$");

    private static final String Q_SEARCH = "query searchComicAndAuthorQuery($keyword: String!) { "
            + "searchComicsAndAuthors(keyword: $keyword) { "
            + "comics { id title status imageUrl authors { id name } dateUpdated } } }";
    private static final String Q_RECENT = "query recentUpdate($pagination: Pagination!) { "
            + "recentUpdate(pagination: $pagination) { "
            + "id title status imageUrl authors { id name } dateUpdated } }";
    private static final String Q_HOT = "query hotComics($pagination: Pagination!) { "
            + "hotComics(pagination: $pagination) { "
            + "id title status imageUrl authors { id name } dateUpdated } }";
    private static final String Q_COMIC = "query comicByIds($comicIds: [ID]!) { "
            + "comicByIds(comicIds: $comicIds) { "
            + "id title status imageUrl authors { id name } dateUpdated } }";
    private static final String Q_CHAPTERS = "query chapterByComicId($comicId: ID!) { "
            + "chaptersByComicId(comicId: $comicId) { id serial type dateUpdated } }";
    private static final String Q_IMAGES = "query imagesByChapterId($chapterId: ID!) { "
            + "imagesByChapterId(chapterId: $chapterId) { id kid height width } }";

    interface Transport {
        ComicHttpUtil.Resp postJson(CancelToken token, long gen, String url, byte[] body) throws IOException;
        ComicHttpUtil.Resp getImage(CancelToken token, long gen, String url) throws IOException;
        default ComicHttpUtil.Resp getImage(CancelToken token, long gen, String url, String referer) throws IOException {
            return getImage(token, gen, url);
        }
        default int getImageToFile(CancelToken token, long gen, String url, File dest) throws IOException {
            ComicHttpUtil.Resp r = getImage(token, gen, url);
            if (r.status == 200) Files.write(dest.toPath(), r.body);
            return r.status;
        }
        default int getImageToFile(CancelToken token, long gen, String url, File dest, String referer) throws IOException {
            return getImageToFile(token, gen, url, dest);
        }
    }

    private final Transport transport;
    private final long minIntervalMs;
    private long nextAllowedMs;

    ComicKomiic() {
        this(defaultTransport(), 500L);
    }

    ComicKomiic(Transport transport, long minIntervalMs) {
        this.transport = transport;
        this.minIntervalMs = Math.max(0L, minIntervalMs);
    }

    private static Transport defaultTransport() {
        return new Transport() {
            @Override
            public ComicHttpUtil.Resp postJson(CancelToken token, long gen, String url, byte[] body) throws IOException {
                return ComicHttpUtil.request(token, gen, "POST", url, body, false, ORIGIN + "/",
                        Map.of("Content-Type", "application/json", "Accept", "application/json"), ALLOWED_HOSTS);
            }
            @Override
            public ComicHttpUtil.Resp getImage(CancelToken token, long gen, String url) throws IOException {
                return getImage(token, gen, url, ORIGIN + "/");
            }
            @Override
            public ComicHttpUtil.Resp getImage(CancelToken token, long gen, String url, String referer) throws IOException {
                return ComicHttpUtil.request(token, gen, "GET", url, null, true, safeReferer(referer), null, ALLOWED_HOSTS);
            }
            @Override
            public int getImageToFile(CancelToken token, long gen, String url, File dest) throws IOException {
                return getImageToFile(token, gen, url, dest, ORIGIN + "/");
            }
            @Override
            public int getImageToFile(CancelToken token, long gen, String url, File dest, String referer) throws IOException {
                return ComicHttpUtil.getToFile(token, gen, url, dest, ComicHttpUtil.MAX_IMAGE_BYTES, safeReferer(referer), ALLOWED_HOSTS);
            }
        };
    }

    @Override public String id() { return "komiic"; }
    @Override public String displayName() { return "Komiic"; }
    @Override public String version() { return "1.0.0"; }
    @Override public boolean isDownloadAllowed() { return true; }

    @Override
    public boolean canHandle(String urlOrId) {
        String text = urlOrId == null ? "" : urlOrId.trim();
        if (text.toLowerCase(Locale.ROOT).startsWith("komiic:")) {
            return ID_RE.matcher(text.substring(7).trim()).matches();
        }
        try {
            URI u = URI.create(text);
            String host = u.getHost() == null ? "" : u.getHost().toLowerCase(Locale.ROOT);
            return ("https".equalsIgnoreCase(u.getScheme()) || "http".equalsIgnoreCase(u.getScheme()))
                    && ("komiic.com".equals(host) || "www.komiic.com".equals(host))
                    && u.getPath() != null && URL_RE.matcher(u.getPath()).find();
        } catch (IllegalArgumentException e) {
            return false;
        }
    }

    static String extractWorkId(String raw) throws ComicSourceException {
        String s = raw == null ? "" : raw.trim();
        if (s.toLowerCase(Locale.ROOT).startsWith("komiic:")) s = s.substring(7).trim();
        if (ID_RE.matcher(s).matches()) return s;
        try {
            URI u = URI.create(s);
            if (u.getPath() != null) {
                Matcher m = URL_RE.matcher(u.getPath());
                if (m.find()) return m.group(1);
            }
        } catch (IllegalArgumentException ignored) {}
        throw new ComicSourceException("no_results", "无法识别 Komiic 作品 ID");
    }

    private synchronized void pace(CancelToken cancel) throws ComicSourceException {
        if (minIntervalMs <= 0) return;
        long now = System.currentTimeMillis();
        long wait = nextAllowedMs - now;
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

    @SuppressWarnings("unchecked")
    private Map<String, Object> query(String op, String variablesJson, String q, CancelToken cancel)
            throws ComicSourceException {
        if (cancel != null) cancel.check();
        pace(cancel);
        String body = "{\"operationName\":" + ComicHttpUtil.jsonEscape(op)
                + ",\"variables\":" + variablesJson
                + ",\"query\":" + ComicHttpUtil.jsonEscape(q) + "}";
        long gen = cancel == null ? 0L : cancel.awaitRequest();
        ComicHttpUtil.Resp r;
        try {
            r = transport.postJson(cancel, gen, GRAPHQL_URL, body.getBytes(StandardCharsets.UTF_8));
        } catch (IOException | RuntimeException e) {
            if (cancel != null && cancel.isCancelled()) throw new ComicSourceException("cancelled", "已取消", false);
            throw new ComicSourceException("network_failed", "连接 Komiic 失败（请确认 VPN / 国际网络）", true, e);
        }
        ComicHttpUtil.checkHttpStatus(r.status, "Komiic ");
        Object parsed;
        try {
            parsed = ComicMangaDex.parseJson(ComicHttpUtil.utf8(r.body));
        } catch (RuntimeException e) {
            throw new ComicSourceException("source_unavailable", "Komiic 返回了无法解析的响应", true);
        }
        if (!(parsed instanceof Map)) throw new ComicSourceException("source_unavailable", "Komiic 响应格式异常", true);
        Map<String, Object> root = (Map<String, Object>) parsed;
        Object errs = root.get("errors");
        if (errs instanceof List && !((List<?>) errs).isEmpty()) {
            String msg = "";
            Object first = ((List<?>) errs).get(0);
            if (first instanceof Map) msg = String.valueOf(((Map<?, ?>) first).get("message")).toLowerCase(Locale.ROOT);
            if (msg.contains("quota") || msg.contains("limit") || msg.contains("429")) {
                throw new ComicSourceException("http_429", "Komiic 匿名配额受限，请稍后重试", true);
            }
            if (msg.contains("auth") || msg.contains("login") || msg.contains("unauthorized")) {
                throw new ComicSourceException("login_required", "该查询需要登录，当前仅支持匿名公开访问", false);
            }
            throw new ComicSourceException("source_unavailable", "Komiic 接口返回错误", true);
        }
        Object data = root.get("data");
        if (!(data instanceof Map)) throw new ComicSourceException("source_unavailable", "Komiic 响应缺少数据", true);
        return (Map<String, Object>) data;
    }

    private static String statusZh(Object raw) {
        String t = raw == null ? "" : String.valueOf(raw).trim().toUpperCase(Locale.ROOT);
        if ("ONGOING".equals(t) || "SERIALIZING".equals(t)) return "连载中";
        if ("END".equals(t) || "COMPLETED".equals(t) || "FINISHED".equals(t)) return "已完结";
        return "未知";
    }

    private static String normalizeCover(Object raw) {
        String t = raw == null ? "" : String.valueOf(raw).trim();
        if (t.isEmpty()) return null;
        if (t.startsWith("/")) t = ORIGIN + t;
        try {
            URI u = URI.create(t);
            if ("https".equalsIgnoreCase(u.getScheme()) && ComicHttpUtil.hostAllowed(u.getHost(), ALLOWED_HOSTS)) return t;
        } catch (IllegalArgumentException ignored) {}
        return null;
    }

    @SuppressWarnings("unchecked")
    private static String authorsOf(Map<String, Object> item) {
        Object raw = item.get("authors");
        if (!(raw instanceof List)) return "";
        StringBuilder sb = new StringBuilder();
        for (Object o : (List<?>) raw) {
            if (o instanceof Map) {
                Object n = ((Map<String, Object>) o).get("name");
                if (n != null && !String.valueOf(n).trim().isEmpty()) {
                    if (sb.length() > 0) sb.append("、");
                    sb.append(String.valueOf(n).trim());
                }
            }
        }
        return sb.toString();
    }

    @SuppressWarnings("unchecked")
    private SearchItem toSearchItem(Map<String, Object> item) {
        Object rawId = item.get("id");
        if (rawId == null) return null;
        String wid = String.valueOf(rawId).trim();
        if (wid.isEmpty()) return null;
        Object rawTitle = item.get("title");
        String title = rawTitle == null ? "" : String.valueOf(rawTitle).trim();
        return new SearchItem(wid, title.isEmpty() ? ("作品 " + wid) : title, authorsOf(item),
                statusZh(item.get("status")), "", normalizeCover(item.get("imageUrl")), id());
    }

    @Override
    @SuppressWarnings("unchecked")
    public List<SearchItem> search(String query, CancelToken cancel) throws ComicSourceException {
        String kw = query == null ? "" : query.trim();
        if (kw.isEmpty()) throw new ComicSourceException("no_results", "请输入搜索关键词或粘贴 Komiic 链接");
        Map<String, Object> data = query("searchComicAndAuthorQuery",
                "{\"keyword\":" + ComicHttpUtil.jsonEscape(kw) + "}", Q_SEARCH, cancel);
        Object node = data.get("searchComicsAndAuthors");
        List<SearchItem> out = new ArrayList<>();
        if (node instanceof Map) {
            Object comics = ((Map<String, Object>) node).get("comics");
            if (comics instanceof List) {
                for (Object o : (List<?>) comics) {
                    if (o instanceof Map) {
                        SearchItem si = toSearchItem((Map<String, Object>) o);
                        if (si != null) out.add(si);
                        if (out.size() >= 30) break;
                    }
                }
            }
        }
        if (out.isEmpty()) throw new ComicSourceException("no_results", "Komiic 未找到匹配漫画，可尝试繁体或英文名");
        return out;
    }

    @Override
    @SuppressWarnings("unchecked")
    public List<SearchItem> browse(String mode, CancelToken cancel) throws ComicSourceException {
        return browsePage(mode, 1, Map.of(), cancel);
    }

    @SuppressWarnings("unchecked")
    List<SearchItem> browsePage(String mode, int page, Map<String, String> filters, CancelToken cancel)
            throws ComicSourceException {
        boolean ranking = "ranking".equals(mode);
        boolean category = "category".equals(mode);
        String op = category ? "comicByCategories" : ranking ? "hotComics" : "recentUpdate";
        String q = category ? "query comicByCategories($categoryId: [ID!]!, $pagination: Pagination!) { "
                + "comicByCategories(categoryId: $categoryId, pagination: $pagination) { "
                + "id title status imageUrl authors { id name } dateUpdated } }" : ranking ? Q_HOT : Q_RECENT;
        String order = ranking ? "MONTH_VIEWS" : "DATE_UPDATED";
        String status = "";
        String ids = "";
        if (ranking && "VIEWS".equals(filters.get("period"))) order = "VIEWS";
        if (category) {
            String sort = filters.getOrDefault("sort", "");
            if ("VIEWS".equals(sort) || "FAVORITE_COUNT".equals(sort)) order = sort;
            String state = filters.getOrDefault("status", "");
            if ("ONGOING".equals(state) || "END".equals(state)) status = state;
            String id = filters.getOrDefault("genre", "");
            ids = "\"categoryId\":[" + (id.matches("[1-9][0-9]?") ? "\"" + id + "\"" : "") + "],";
        }
        String vars = "{" + ids + "\"pagination\":{\"limit\":24,\"offset\":" + ((page - 1) * 24)
                + ",\"orderBy\":\"" + order + "\",\"asc\":false,\"status\":\"" + status + "\"}}";
        Map<String, Object> data = query(op, vars, q, cancel);
        Object rows = data.get(op);
        List<SearchItem> out = new ArrayList<>();
        if (rows instanceof List) {
            for (Object o : (List<?>) rows) {
                if (o instanceof Map) {
                    SearchItem si = toSearchItem((Map<String, Object>) o);
                    if (si != null) out.add(si);
                }
            }
        }
        return out;
    }

    @Override
    @SuppressWarnings("unchecked")
    public ComicPlan.Work getCatalog(String workId, CancelToken cancel) throws ComicSourceException {
        String cid = extractWorkId(workId);
        Map<String, Object> infoData = query("comicByIds", "{\"comicIds\":[" + ComicHttpUtil.jsonEscape(cid) + "]}", Q_COMIC, cancel);
        Object itemsObj = infoData.get("comicByIds");
        if (!(itemsObj instanceof List) || ((List<?>) itemsObj).isEmpty() || !(((List<?>) itemsObj).get(0) instanceof Map)) {
            throw new ComicSourceException("no_results", "Komiic 未找到该作品");
        }
        Map<String, Object> info = (Map<String, Object>) ((List<?>) itemsObj).get(0);
        Map<String, Object> chData = query("chapterByComicId", "{\"comicId\":" + ComicHttpUtil.jsonEscape(cid) + "}", Q_CHAPTERS, cancel);
        Object rawChapters = chData.get("chaptersByComicId");

        List<Map<String, String>> chList = new ArrayList<>();
        List<Map<String, String>> bkList = new ArrayList<>();
        if (rawChapters instanceof List) {
            for (Object o : (List<?>) rawChapters) {
                if (!(o instanceof Map)) continue;
                Map<String, Object> m = (Map<String, Object>) o;
                String chId = m.get("id") == null ? "" : String.valueOf(m.get("id")).trim();
                if (chId.isEmpty()) continue;
                String serial = m.get("serial") == null ? "" : String.valueOf(m.get("serial")).trim();
                String type = m.get("type") == null ? "chapter" : String.valueOf(m.get("type")).trim().toLowerCase(Locale.ROOT);
                Map<String, String> entry = Map.of("id", chId, "serial", serial);
                if ("book".equals(type)) bkList.add(entry);
                else chList.add(entry);
            }
        }

        Comparator<Map<String, String>> cmp = (a, b) -> {
            String sa = a.get("serial"), sb = b.get("serial");
            boolean na = sa != null && sa.matches("\\d+(\\.\\d+)?");
            boolean nb = sb != null && sb.matches("\\d+(\\.\\d+)?");
            if (na && nb) return new BigDecimal(sa).compareTo(new BigDecimal(sb));
            if (na != nb) return na ? -1 : 1;
            return String.valueOf(sa).compareTo(String.valueOf(sb));
        };
        chList.sort(cmp);
        bkList.sort(cmp);

        ComicPlan.Work work = new ComicPlan.Work();
        work.sourceId = id();
        work.workId = cid;
        work.title = info.get("title") == null ? ("作品 " + cid) : String.valueOf(info.get("title")).trim();
        work.author = authorsOf(info);
        work.statusText = statusZh(info.get("status"));
        work.coverUrl = normalizeCover(info.get("imageUrl"));
        work.language = "zh-Hant";
        work.direction = "rtl";
        int order = 1;
        if (!chList.isEmpty()) {
            work.groups.add(new ComicPlan.Group("type:chapter", "章节（话）"));
            for (Map<String, String> e : chList) {
                String t = e.get("serial").isEmpty() ? ("话 " + e.get("id")) : ("第 " + e.get("serial") + " 话");
                work.chapters.add(new ComicPlan.Chapter(e.get("id"), "type:chapter", t, order++, List.of(), 0));
            }
        }
        if (!bkList.isEmpty()) {
            work.groups.add(new ComicPlan.Group("type:book", "单行本（卷）"));
            for (Map<String, String> e : bkList) {
                String t = e.get("serial").isEmpty() ? ("卷 " + e.get("id")) : ("第 " + e.get("serial") + " 卷");
                work.chapters.add(new ComicPlan.Chapter(e.get("id"), "type:book", t, order++, List.of(), 0));
            }
        }
        return work;
    }

    @Override
    @SuppressWarnings("unchecked")
    public List<PageSpec> getPages(String workId, String groupId, String chapterId, CancelToken cancel)
            throws ComicSourceException {
        String cid = extractWorkId(workId);
        String reqCh = chapterId == null ? "" : chapterId.trim();
        if (reqCh.isEmpty()) throw new ComicSourceException("chapter_missing", "未指定有效的章节 ID");

        Map<String, Object> chData = query("chapterByComicId", "{\"comicId\":" + ComicHttpUtil.jsonEscape(cid) + "}", Q_CHAPTERS, cancel);
        int matches = 0;
        Object rawChapters = chData.get("chaptersByComicId");
        if (rawChapters instanceof List) {
            for (Object o : (List<?>) rawChapters) {
                if (!(o instanceof Map)) continue;
                Map<String, Object> m = (Map<String, Object>) o;
                String rid = m.get("id") == null ? "" : String.valueOf(m.get("id")).trim();
                String rtype = "book".equalsIgnoreCase(String.valueOf(m.get("type"))) ? "type:book" : "type:chapter";
                if (reqCh.equals(rid) && rtype.equals(groupId)) matches++;
            }
        }
        if (matches == 0) throw new ComicSourceException("chapter_missing", "目录中不存在指定章节，禁止回退第 1 话");
        if (matches > 1) throw new ComicSourceException("chapter_identity_mismatch", "目录中存在重复章节身份");

        Map<String, Object> imgData = query("imagesByChapterId", "{\"chapterId\":" + ComicHttpUtil.jsonEscape(reqCh) + "}", Q_IMAGES, cancel);
        Object rawImgs = imgData.get("imagesByChapterId");
        if (!(rawImgs instanceof List) || ((List<?>) rawImgs).isEmpty()) {
            throw new ComicSourceException("chapter_missing", "该章节暂无图片或需要登录访问");
        }
        List<?> list = (List<?>) rawImgs;
        List<PageSpec> pages = new ArrayList<>(list.size());
        for (int i = 0; i < list.size(); i++) {
            Object o = list.get(i);
            if (!(o instanceof Map)) throw new ComicSourceException("page_invalid", "第 " + (i + 1) + " 页数据异常");
            Map<String, Object> m = (Map<String, Object>) o;
            String kid = m.get("kid") == null ? "" : String.valueOf(m.get("kid")).trim();
            if (!KID_RE.matcher(kid).matches()) throw new ComicSourceException("page_invalid", "第 " + (i + 1) + " 页缺少有效图片标识");
            String pid = m.get("id") == null ? (reqCh + "-" + (i + 1)) : String.valueOf(m.get("id"));
            String encodedKid = ComicHttpUtil.urlEncode(kid);
            pages.add(new PageSpec(i + 1, pid, ORIGIN + "/api/image/" + encodedKid, id(), cid, groupId, reqCh, list.size()));
        }
        return pages;
    }

    private static String safeReferer(String referer) {
        if (referer == null || referer.isEmpty()) return ORIGIN + "/";
        try {
            URI u = URI.create(referer);
            if (ComicHttpUtil.sameOrigin(URI.create(ORIGIN), u) && u.getRawUserInfo() == null
                    && u.getRawQuery() == null && u.getRawFragment() == null
                    && u.getRawPath().matches("/comic/[0-9]{1,20}/chapter/[0-9]{1,20}/images/all")) {
                return referer;
            }
        } catch (IllegalArgumentException ignored) {}
        return ORIGIN + "/";
    }

    static String imageReferer(PageSpec spec) {
        if (spec != null && spec.workId != null && spec.chapterId != null
                && ID_RE.matcher(spec.workId).matches() && ID_RE.matcher(spec.chapterId).matches()) {
            return ORIGIN + "/comic/" + spec.workId + "/chapter/" + spec.chapterId + "/images/all";
        }
        return ORIGIN + "/";
    }

    private static void checkImageStatus(int status) throws ComicSourceException {
        if (status == 402) {
            throw new ComicSourceException("http_402", "Komiic 今日匿名图片额度已达上限，请明天再试", false);
        }
        if (status == 400) {
            throw new ComicSourceException("http_400", "Komiic 图片请求被拒绝（HTTP 400）", false);
        }
        ComicHttpUtil.checkHttpStatus(status, "Komiic 图片 ");
    }

    private void validatePage(PageSpec spec) throws ComicSourceException {
        if (spec == null || spec.url == null) throw new ComicSourceException("page_invalid", "页面描述为空");
        if (!id().equals(spec.sourceId)) throw new ComicSourceException("chapter_identity_mismatch", "拒绝跨源取图");
        URI u = URI.create(spec.url);
        if (!"https".equalsIgnoreCase(u.getScheme()) || !ComicHttpUtil.hostAllowed(u.getHost(), ALLOWED_HOSTS)
                || u.getPath() == null || !u.getPath().startsWith("/api/image/")) {
            throw new ComicSourceException("page_invalid", "Komiic 图片地址不在白名单内");
        }
    }

    @Override
    public void fetchPageToFile(PageSpec spec, File dest, CancelToken cancel) throws ComicSourceException, IOException {
        validatePage(spec);
        if (cancel != null) cancel.check();
        pace(cancel);
        long gen = cancel == null ? 0L : cancel.awaitRequest();
        int status;
        String referer = imageReferer(spec);
        try {
            status = transport.getImageToFile(cancel, gen, spec.url, dest, referer);
        } catch (IOException | RuntimeException e) {
            if (cancel != null && cancel.isCancelled()) throw new ComicSourceException("cancelled", "已取消", false);
            throw new ComicSourceException("network_failed", "下载图片失败", true, e);
        }
        checkImageStatus(status);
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
        String referer = imageReferer(spec);
        try { r = transport.getImage(cancel, gen, spec.url, referer); }
        catch (IOException | RuntimeException e) { throw new ComicSourceException("network_failed", "下载图片失败", true, e); }
        checkImageStatus(r.status);
        if (r.body.length == 0 || r.body.length > ComicHttpUtil.MAX_IMAGE_BYTES) {
            throw new ComicSourceException("page_invalid", "图片内容为空或超限", false);
        }
        try { ComicImage.inspectBytesWithWebp(r.body, ComicHttpUtil.MAX_IMAGE_PIXELS); }
        catch (IOException bad) { throw new ComicSourceException("page_invalid", "图片校验未通过", false); }
        return r.body;
    }
}
