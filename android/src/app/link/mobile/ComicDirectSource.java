package app.link.mobile;

import java.io.File;
import java.io.IOException;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.*;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Anonymous APIs only. Image requests never receive the API headers. */
final class ComicDirectSource implements ComicSource {
    interface Transport {
        ComicHttpUtil.Resp request(CancelToken token, long gen, String url, boolean image,
                                   String referer, Map<String, String> headers, String host) throws IOException;
    }

    private final boolean copy;
    private final String api, referer, images;
    private final Pattern link;
    private final Transport transport;
    private long nextRequest;
    private volatile Restriction recentDenial;

    private static final class Restriction {
        final String path, message;
        final long at = System.nanoTime();
        Restriction(String path, String message) { this.path = path; this.message = message; }
    }

    static ComicDirectSource copy4000() { return new ComicDirectSource(true, null); }
    static ComicDirectSource zaimanhua() { return new ComicDirectSource(false, null); }

    ComicDirectSource(boolean copy, Transport transport) {
        this.copy = copy;
        this.transport = transport;
        api = copy ? "https://api.mangacopy.com/api/v3" : "https://v4api.zaimanhua.com/app/v1";
        referer = copy ? "https://mangacopy.com/" : "https://www.zaimanhua.com/";
        images = copy ? "*.mangafunb.fun" : "images.zaimanhua.com";
        link = Pattern.compile(copy
                ? "https?://(?:www\\.)?(?:copy4000|copy5000|mangacopy)\\.com/comic/([A-Za-z0-9_-]{1,160})/?(?:[?#].*)?"
                : "https?://(?:www\\.|m\\.)?zaimanhua\\.com/(?:comic|manhua)/(\\d{1,16})(?:\\.html)?/?(?:[?#].*)?");
    }

    public String id() { return copy ? "copy4000" : "zaimanhua"; }
    public String displayName() { return copy ? "拷贝漫画 Copy4000" : "再漫画"; }
    public String version() { return "1.0.0"; }
    public boolean isDownloadAllowed() { return true; }

    private String workId(String raw, boolean bare) {
        String text = raw == null ? "" : raw.trim();
        Matcher m = link.matcher(text);
        if (m.matches()) return m.group(1);
        if (text.startsWith(id() + ":")) text = text.substring(id().length() + 1);
        else if (!bare) return "";
        return text.matches(copy ? "[A-Za-z0-9_-]{1,160}" : "[0-9]{1,16}") ? text : "";
    }

    public boolean canHandle(String text) { return !workId(text, false).isEmpty(); }

    private static void require(boolean ok) throws ComicSourceException {
        if (!ok) throw new ComicSourceException("source_unavailable", "来源数据不完整，请刷新目录后重试。", false);
    }

    private static void identity(boolean ok) throws ComicSourceException {
        if (!ok) throw new ComicSourceException("chapter_identity_mismatch", "作品、分组或章节不匹配，已停止下载。", false);
    }

    private static void access(Map<String,Object> row) throws ComicSourceException {
        for (String k : List.of("is_lock", "is_banned", "is_fee")) {
            if (Boolean.TRUE.equals(row.get(k)) || "1".equals(str(row.get(k)))) denied();
        }
        for (String k : List.of("canRead", "canDownload")) {
            if (Boolean.FALSE.equals(row.get(k)) || "0".equals(str(row.get(k)))) denied();
        }
    }

    private static void denied() throws ComicSourceException {
        throw new ComicSourceException("download_forbidden", "该作品或章节未开放匿名下载。", false);
    }

    @SuppressWarnings("unchecked")
    private static Map<String,Object> obj(Object value) throws ComicSourceException {
        require(value instanceof Map);
        return (Map<String,Object>) value;
    }

    private static List<?> list(Object value) throws ComicSourceException {
        require(value instanceof List);
        return (List<?>) value;
    }

    private static String str(Object v) { return v == null ? "" : v.toString().trim(); }

    private static int number(Object v) throws ComicSourceException {
        try { return Integer.parseInt(str(v)); }
        catch (NumberFormatException e) { throw new ComicSourceException("source_unavailable", "来源数字字段无效。"); }
    }

    private synchronized long begin(CancelToken token) throws ComicSourceException {
        if (token != null) token.check();
        long wait = nextRequest - System.nanoTime() / 1_000_000;
        if (transport == null && wait > 0) {
            try { Thread.sleep(Math.min(350, wait)); }
            catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                throw new ComicSourceException("cancelled", "已取消", false);
            }
        }
        nextRequest = System.nanoTime() / 1_000_000 + 350;
        return token == null ? 0L : token.awaitRequest();
    }

    private byte[] request(String url, boolean image, CancelToken token) throws ComicSourceException {
        String host = image ? images : URI.create(api).getHost();
        Map<String,String> headers = !image && copy ? Map.of("platform", "1", "region", "0",
                "version", "2025.05.09", "webp", "1", "Origin", "https://mangacopy.com") : null;
        long gen = begin(token);
        try {
            ComicHttpUtil.Resp r = transport == null
                    ? ComicHttpUtil.request(token, gen, "GET", url, null, image, referer, headers, host)
                    : transport.request(token, gen, url, image, referer, headers, host);
            if (token != null) token.check();
            if (copy && r.status == 210) {
                String hint = "";
                if (!image && r.body != null && r.body.length <= 16384) {
                    try {
                        Object data = ComicMangaDex.parseJson(ComicHttpUtil.utf8(r.body));
                        if (data instanceof Map) hint = str(((Map<?,?>) data).get("message"));
                    } catch (RuntimeException ignored) { /* HTTP status is sufficient. */ }
                }
                throw copyRestriction(image ? "" : URI.create(url).getPath(), hint);
            }
            ComicHttpUtil.checkHttpStatus(r.status, displayName());
            return r.body;
        } catch (IOException e) {
            if (token != null) token.check();
            throw new ComicSourceException("network_failed", displayName() + "连接失败，请检查网络。", true, e);
        }
    }

    private ComicSourceException copyRestriction(String path, String hint) {
        String message = "拷贝漫画限制访问（210）。";
        if (hint.contains("更新") && (hint.contains("1小時") || hint.contains("1小时"))) {
            message += "来源提示更新其官方客户端后等待 1 小时。";
        } else {
            message += "请查看来源官方提示，稍后重试或切换漫画源。";
        }
        // Retain only the denied catalog path, never a query, image URL or server message.
        if (path.startsWith("/api/v3/comic2/")) recentDenial = new Restriction(path, message);
        return new ComicSourceException("copy_restricted", message, false);
    }

    Object api(String path, CancelToken token) throws ComicSourceException {
        if (token != null) token.check();
        Restriction denial = recentDenial;
        if (denial != null && denial.path.equals("/api/v3" + path)
                && System.nanoTime() - denial.at < 30_000_000_000L) {
            throw new ComicSourceException("copy_restricted", denial.message, false);
        }
        String params = copy ? "platform=1" : "platform=android&_v=2.3.7&_c=101_01_01_000&timestamp=" + System.currentTimeMillis()/1000;
        byte[] bytes = request(api + path + (copy && path.contains("platform=") ? "" : (path.contains("?") ? "&" : "?") + params), false, token);
        Map<String,Object> root;
        try { root = obj(ComicMangaDex.parseJson(ComicHttpUtil.utf8(bytes))); }
        catch (RuntimeException e) { throw new ComicSourceException("source_unavailable", "来源响应无法解析。"); }
        if (copy) {
            int code = number(root.get("code"));
            if (code == 210) throw copyRestriction("/api/v3" + path, str(root.get("message")));
            require(code == 200);
            Map<String,Object> result = obj(root.get("results"));
            access(result);
            return result;
        }
        if (root.containsKey("errno") && number(root.get("errno")) != 0) denied();
        Object data = root.get("data");
        if (path.startsWith("/comic/detail/") || path.startsWith("/comic/chapter/")) return obj(data).get("data");
        return data;
    }

    private boolean validImage(String url) {
        try {
            URI u = URI.create(url);
            return "https".equals(u.getScheme()) && u.getRawUserInfo() == null && (u.getPort() == -1 || u.getPort() == 443)
                    && ComicHttpUtil.hostAllowed(u.getHost(), images);
        } catch (IllegalArgumentException e) { return false; }
    }

    SearchItem card(Map<String,Object> row) throws ComicSourceException {
        String wid = copy ? str(row.get("path_word")) : str(row.getOrDefault("comic_id", row.get("id"))).replaceFirst("^[Mm]_", "");
        String cover = str(row.getOrDefault("coverUrl", row.get("cover")));
        Object authors = row.getOrDefault("authors", row.get("author"));
        List<String> names = new ArrayList<>();
        if (authors instanceof List) {
            for (Object item : list(authors)) names.add(item instanceof Map ? str(obj(item).get("name")) : str(item));
        } else names.add(str(authors));
        return new SearchItem(workId(wid, true), str(row.get(copy || !row.containsKey("title") ? "name" : "title")), String.join("、", names), "未知",
                str(row.get(copy ? "brief" : "description")), validImage(cover) ? cover : "", id());
    }

    private List<SearchItem> cards(Object data) throws ComicSourceException {
        List<SearchItem> result = new ArrayList<>();
        for (Object item : list(data)) {
            SearchItem c = card(obj(item));
            if (!workId(c.workId, true).isEmpty() && !c.title.isEmpty()) result.add(c);
        }
        return result;
    }

    public List<SearchItem> search(String query, CancelToken token) throws ComicSourceException {
        String q = ComicHttpUtil.urlEncode(query.trim());
        require(!q.isEmpty());
        String path = copy ? "/search/comic?limit=20&offset=0&q=" + q
                : "/search/unified?type=comic&page=1&pageSize=20&keyword=" + q;
        return cards(obj(api(path, token)).get("list"));
    }

    public List<SearchItem> browse(String mode, CancelToken token) throws ComicSourceException {
        if (!copy) return cards(api("/comic/update/list/12/1", token));
        String order = "ranking".equals(mode) ? "-popular" : "-datetime_updated";
        return cards(obj(api("/comics?limit=12&offset=0&ordering=" + order, token)).get("list"));
    }

    private static String groupKey(String title) {
        try {
            byte[] hash = MessageDigest.getInstance("SHA-256").digest(title.getBytes(StandardCharsets.UTF_8));
            StringBuilder result = new StringBuilder("z");
            for (int i = 0; i < 8; i++) result.append(String.format(Locale.ROOT, "%02x", hash[i] & 255));
            return result.toString();
        } catch (NoSuchAlgorithmException e) { throw new AssertionError(e); }
    }

    public ComicPlan.Work getCatalog(String workId, CancelToken token) throws ComicSourceException {
        return catalog(workId, null, null, token);
    }

    private ComicPlan.Work catalog(String raw, String gid, String cid, CancelToken token) throws ComicSourceException {
        String wid = workId(raw, true);
        require(!wid.isEmpty());
        Map<String,Object> data = obj(api((copy ? "/comic2/" : "/comic/detail/") + wid, token));
        SearchItem info = card(copy ? obj(data.get("comic")) : data);
        identity(info.workId.equals(wid) && !info.title.isEmpty());
        ComicPlan.Work book = new ComicPlan.Work();
        book.workId = wid;
        book.sourceId = id();
        book.title = info.title;
        book.coverUrl = info.coverUrl;
        book.description = info.description;
        book.author = info.author;
        if (copy) {
            for (var entry : obj(data.get("groups")).entrySet()) {
                String group = entry.getKey();
                require(group.matches("[A-Za-z0-9_-]{1,128}"));
                Map<String,Object> meta = obj(entry.getValue());
                book.groups.add(new ComicPlan.Group(group, str(meta.get("name"))));
                int offset = 0, total = number(meta.get("count"));
                for (int page = 0; page < 8 && offset < total; page++) {
                    String path = "/comic/" + wid + "/group/" + group + "/chapters?limit=500&offset=" + offset;
                    Map<String,Object> batch = obj(api(path, token));
                    require(number(batch.get("total")) == total && number(batch.get("offset")) == offset);
                    List<?> rows = list(batch.get("list"));
                    require(!rows.isEmpty());
                    for (Object item : rows) {
                        Map<String,Object> row = obj(item);
                        identity(group.equals(row.get("group_path_word")) && wid.equals(row.get("comic_path_word")));
                        add(book, group, str(row.get("uuid")), str(row.get("name")), row, gid, cid);
                    }
                    offset += rows.size();
                }
                require(offset == total);
            }
        } else {
            Set<String> ids = new HashSet<>();
            for (Object item : list(data.get("chapters"))) {
                Map<String,Object> group = obj(item);
                String title = str(group.get("title"));
                if (title.isEmpty()) title = "正篇";
                String key = groupKey(title);
                identity(ids.add(key));
                book.groups.add(new ComicPlan.Group(key, title));
                List<?> rows = list(group.get("data"));
                for (int i = rows.size() - 1; i >= 0; i--) {
                    Map<String,Object> row = obj(rows.get(i));
                    add(book, key, str(row.get("chapter_id")), str(row.get("chapter_title")), row, gid, cid);
                }
            }
        }
        if (!copy && book.chapters.isEmpty() &&
                (Boolean.TRUE.equals(data.get("is_need_login")) || "1".equals(str(data.get("is_need_login"))))) {
            throw new ComicSourceException("catalog_login_required", "再漫画要求登录后查看此目录，可换源搜索同名作品。", false);
        }
        Set<String> keys = new HashSet<>();
        for (ComicPlan.Chapter ch : book.chapters) identity(keys.add(ch.key()));
        if (cid != null) identity(keys.contains(gid + "/" + cid));
        return book;
    }

    private static void add(ComicPlan.Work book, String group, String chapter, String name,
                            Map<String,Object> row, String gid, String cid) throws ComicSourceException {
        require(chapter.matches("[A-Za-z0-9_-]{1,128}"));
        if (group.equals(gid) && chapter.equals(cid)) access(row);
        book.chapters.add(new ComicPlan.Chapter(chapter, group, name, book.chapters.size() + 1, List.of(), 0));
    }

    public List<PageSpec> getPages(String raw, String gid, String cid, CancelToken token) throws ComicSourceException {
        identity(cid != null && gid != null && cid.matches("[A-Za-z0-9_-]{1,128}"));
        String wid = catalog(raw, gid, cid, token).workId;
        List<String> urls = new ArrayList<>();
        Map<String,Object> chapter;
        if (copy) {
            chapter = obj(obj(api("/comic/" + wid + "/chapter2/" + cid, token)).get("chapter"));
            identity(cid.equals(chapter.get("uuid")) && wid.equals(chapter.get("comic_path_word"))
                    && gid.equals(chapter.get("group_path_word")));
            access(chapter);
            // Each response can shuffle contents. words maps each entry to its zero-based page.
            List<?> contents = list(chapter.get("contents"));
            List<?> order = list(chapter.get("words"));
            require(order.size() == contents.size());
            urls.addAll(Collections.nCopies(contents.size(), ""));
            for (int i = 0; i < contents.size(); i++) {
                int index = number(order.get(i));
                if (index < 0 || index >= urls.size() || !urls.get(index).isEmpty()) {
                    throw new ComicSourceException("page_invalid", "章节页码重复或缺失。");
                }
                String url = str(obj(contents.get(i)).get("url"));
                require(!url.isEmpty());
                urls.set(index, url);
            }
        } else {
            chapter = obj(api("/comic/chapter/" + wid + "/" + cid, token));
            identity(cid.equals(str(chapter.get("chapter_id"))) && wid.equals(str(chapter.get("comic_id"))));
            access(chapter);
            Object hd = chapter.get("page_url_hd");
            for (Object url : list(hd instanceof List && !list(hd).isEmpty() ? hd : chapter.get("page_url"))) urls.add(str(url));
        }
        Object declared = chapter.get(copy ? "size" : "picnum");
        Integer total = declared == null ? null : number(declared);
        if (urls.isEmpty() || (total != null && total != urls.size())) {
            throw new ComicSourceException("page_invalid", "章节页数不完整。");
        }
        List<PageSpec> result = new ArrayList<>();
        for (String url : urls) {
            if (!validImage(url)) throw new ComicSourceException("page_invalid", "图片地址缺失或不受支持。");
            int i = result.size() + 1;
            result.add(new PageSpec(i, ComicDownloadJob.resourcePageId(cid, i, URI.create(url)), url, id(), wid, gid, cid, total));
        }
        return result;
    }

    private void validate(PageSpec page) throws ComicSourceException {
        identity(page != null && id().equals(page.sourceId));
        if (page.url == null || !validImage(page.url)) throw new ComicSourceException("page_invalid", "图片地址无效。");
    }

    public byte[] fetchPage(PageSpec page, CancelToken token) throws ComicSourceException {
        validate(page);
        byte[] bytes = request(page.url, true, token);
        try { ComicImage.inspectBytesWithWebp(bytes, ComicHttpUtil.MAX_IMAGE_PIXELS); }
        catch (IOException e) { throw new ComicSourceException("page_invalid", "图片校验失败。"); }
        return bytes;
    }

    public void fetchPageToFile(PageSpec page, File dest, CancelToken token) throws ComicSourceException, IOException {
        validate(page);
        if (transport != null) {
            ComicSource.super.fetchPageToFile(page, dest, token);
            return;
        }
        int status = ComicHttpUtil.getToFile(token, begin(token), page.url, dest, ComicHttpUtil.MAX_IMAGE_BYTES, referer, images);
        if (copy && status == 210) throw copyRestriction("", "");
        ComicHttpUtil.checkHttpStatus(status, displayName());
        ComicImage.inspectWithWebp(dest, ComicHttpUtil.MAX_IMAGE_PIXELS);
    }
}
