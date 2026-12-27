package app.link.mobile;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * Pure-JDK Bilibili dynamic / opus / cv image gallery resolver.
 *
 * <p>Reads {@code window.__INITIAL_STATE__} from the canonical HTML page using
 * a string-aware balanced brace scanner, then falls back to the public
 * {@code /x/polymer/web-dynamic/v1/opus/detail} and {@code .../detail} APIs
 * (for opus posts). No cookies, no login state and no org.json/Android
 * dependency. Never prints signed URLs or credentials in errors.</p>
 */
public final class BiliOpusParser {
    public static final String BROWSER_UA =
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    + "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
    public static final int MAX_ITEMS = 50;
    public static final int MAX_BODY_BYTES = 4 * 1024 * 1024;

    public static final String INVALID_URL = "B 站图文仅支持公开的动态或专栏链接。";
    public static final String PAGE_FAILED = "无法读取 B 站图文页面，请稍后重试。";
    public static final String NO_MEDIA = "这条 B 站动态或专栏里没有找到可下载的图片。";
    public static final String TOO_MANY = "这条 B 站动态或专栏的图片超过 50 项，无法识别。";
    public static final String ID_MISMATCH = "图文信息与链接不一致，请重新识别。";

    private static final int CONNECT_TIMEOUT_MS = 9000;
    private static final int READ_TIMEOUT_MS = 15000;
    private static final Set<String> PAGE_HOSTS = new HashSet<>(Arrays.asList(
            "bilibili.com", "www.bilibili.com", "m.bilibili.com", "t.bilibili.com"));
    private static final Set<String> FETCH_HOSTS = new HashSet<>(Arrays.asList(
            "api.bilibili.com", "bilibili.com", "www.bilibili.com",
            "m.bilibili.com", "t.bilibili.com"));
    private static final Pattern BV_PATTERN = Pattern.compile("BV[A-Za-z0-9]{10}");
    private static final Pattern OPUS_PATH = Pattern.compile("^/(?:opus|dynamic)/([0-9]{1,24})/?$");
    private static final Pattern T_PATH = Pattern.compile("^/([0-9]{1,24})/?$");
    private static final Pattern CV_PATH = Pattern.compile("^/read/(?:cv|mobile/)([0-9]{1,24})/?$");
    private static final String[] IMAGE_EXTENSIONS = {
            ".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif"
    };

    private static volatile BiliListParser.ConnectionFactory connectionFactory;

    private BiliOpusParser() {}

    public static final class Problem extends IOException {
        public Problem(String message) { super(message); }
        public Problem(String message, Throwable cause) { super(message, cause); }
    }

    public interface Transport {
        String get(String url, String referer) throws IOException;
    }

    public static void setConnectionFactory(BiliListParser.ConnectionFactory next) {
        connectionFactory = next;
    }

    public static Transport httpTransport() {
        return new DefaultTransport();
    }

    private static final class DefaultTransport implements Transport {
        @Override
        public String get(String url, String referer) throws IOException {
            URI uri = checkedFetchUri(url);
            HttpURLConnection conn = null;
            try {
                BiliListParser.ConnectionFactory factory = connectionFactory;
                URL target = new URL(uri.toString());
                conn = factory != null
                        ? factory.open(target)
                        : (HttpURLConnection) target.openConnection();
                conn.setInstanceFollowRedirects(false);
                conn.setConnectTimeout(CONNECT_TIMEOUT_MS);
                conn.setReadTimeout(READ_TIMEOUT_MS);
                conn.setRequestMethod("GET");
                SiteAuth.attach(conn, uri);
                conn.setRequestProperty("User-Agent", BROWSER_UA);
                conn.setRequestProperty("Accept-Encoding", "identity");
                conn.setRequestProperty("Accept", "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.5");
                if (referer != null && !referer.trim().isEmpty()) {
                    conn.setRequestProperty("Referer", referer);
                }
                int status = conn.getResponseCode();
                if (status != HttpURLConnection.HTTP_OK) {
                    throw new Problem(PAGE_FAILED);
                }
                long declared = conn.getContentLengthLong();
                if (declared > MAX_BODY_BYTES) throw new Problem("B 站返回内容过大，已中止读取。");
                InputStream in = conn.getInputStream();
                if (in == null) throw new Problem(PAGE_FAILED);
                try {
                    ByteArrayOutputStream out = new ByteArrayOutputStream();
                    byte[] buffer = new byte[8192];
                    int read;
                    long total = 0L;
                    while ((read = in.read(buffer)) != -1) {
                        total += read;
                        if (total > MAX_BODY_BYTES) {
                            throw new Problem("B 站返回内容过大，已中止读取。");
                        }
                        out.write(buffer, 0, read);
                    }
                    return new String(out.toByteArray(), StandardCharsets.UTF_8);
                } finally {
                    try {
                        in.close();
                    } catch (IOException ignored) {
                        // best effort close
                    }
                }
            } catch (Problem failure) {
                throw failure;
            } catch (IOException failure) {
                throw new Problem(PAGE_FAILED, failure);
            } catch (RuntimeException failure) {
                throw new Problem(PAGE_FAILED, failure);
            } finally {
                if (conn != null) conn.disconnect();
            }
        }
    }

    private static URI checkedFetchUri(String rawUrl) throws Problem {
        URI uri;
        try {
            uri = URI.create(rawUrl == null ? "" : rawUrl);
        } catch (IllegalArgumentException bad) {
            throw new Problem(PAGE_FAILED);
        }
        String host = uri.getHost() == null ? "" : uri.getHost().toLowerCase(Locale.ROOT);
        if (!"https".equalsIgnoreCase(uri.getScheme()) || !FETCH_HOSTS.contains(host)
                || uri.getRawUserInfo() != null
                || (uri.getPort() != -1 && uri.getPort() != 443)) {
            throw new Problem(PAGE_FAILED);
        }
        return uri;
    }

    public static final class Target {
        /** For opus/dynamic this is the numeric id; for cv it is "cv&lt;id&gt;" like Windows. */
        public final String postId;
        /** "opus" or "cv". */
        public final String kind;
        public final String canonicalUrl;

        public Target(String postId, String kind, String canonicalUrl) {
            this.postId = postId;
            this.kind = kind;
            this.canonicalUrl = canonicalUrl;
        }

        /** Numeric id passed to the opus detail API. */
        public String apiId() {
            return postId.startsWith("cv") ? postId.substring(2) : postId;
        }

        @Override
        public String toString() {
            return "Target{kind=" + kind + ", postId=" + postId + "}";
        }
    }

    public static Target parseTarget(String rawUrl) {
        if (rawUrl == null) return null;
        String input = rawUrl.trim();
        if (input.isEmpty()) return null;
        URI uri;
        try {
            uri = URI.create(input);
        } catch (IllegalArgumentException bad) {
            return null;
        }
        String scheme = uri.getScheme();
        if (scheme == null || (!"http".equalsIgnoreCase(scheme) && !"https".equalsIgnoreCase(scheme))) {
            return null;
        }
        if (uri.getRawUserInfo() != null) return null;
        String host = uri.getHost() == null ? "" : uri.getHost().toLowerCase(Locale.ROOT);
        if (!PAGE_HOSTS.contains(host)) return null;
        int port = uri.getPort();
        if (port != -1 && !(port == 443 && "https".equalsIgnoreCase(scheme))
                && !(port == 80 && "http".equalsIgnoreCase(scheme))) {
            return null;
        }
        String path = uri.getPath() == null ? "" : uri.getPath();
        if ("t.bilibili.com".equals(host)) {
            java.util.regex.Matcher m = T_PATH.matcher(path);
            if (!m.matches()) return null;
            String pid = m.group(1);
            return new Target(pid, "opus", "https://www.bilibili.com/opus/" + pid);
        }
        java.util.regex.Matcher opus = OPUS_PATH.matcher(path);
        if (opus.matches()) {
            String pid = opus.group(1);
            return new Target(pid, "opus", "https://www.bilibili.com/opus/" + pid);
        }
        java.util.regex.Matcher cv = CV_PATH.matcher(path);
        if (cv.matches()) {
            String cvId = cv.group(1);
            return new Target("cv" + cvId, "cv", "https://www.bilibili.com/read/cv" + cvId + "/");
        }
        return null;
    }

    public static final class ImgItem {
        public final String url;
        public final String liveUrl;
        public final List<String> candidates;
        public final int width;
        public final int height;
        public final String identity;

        public ImgItem(String url, String liveUrl, List<String> candidates,
                       int width, int height, String identity) {
            this.url = url;
            this.liveUrl = liveUrl == null ? "" : liveUrl;
            this.candidates = Collections.unmodifiableList(new ArrayList<>(candidates));
            this.width = width;
            this.height = height;
            this.identity = identity;
        }
    }

    public static final class Gallery {
        public final String title;
        public final String author;
        public final String postId;
        public final List<ImgItem> items;
        public final int skippedCount;

        public Gallery(String title, String author, String postId,
                       List<ImgItem> items, int skippedCount) {
            this.title = title;
            this.author = author == null ? "" : author;
            this.postId = postId;
            this.items = Collections.unmodifiableList(new ArrayList<>(items));
            this.skippedCount = skippedCount;
        }
    }

    private static final class RawPic {
        final Object url;
        final Object liveUrl;
        final Object width;
        final Object height;

        RawPic(Object url, Object liveUrl, Object width, Object height) {
            this.url = url;
            this.liveUrl = liveUrl;
            this.width = width;
            this.height = height;
        }
    }

    private static final class Extracted {
        final List<ImgItem> items;
        final int skipped;
        final String videoBvid;
        final boolean tooMany;

        Extracted(List<ImgItem> items, int skipped, String videoBvid, boolean tooMany) {
            this.items = items;
            this.skipped = skipped;
            this.videoBvid = videoBvid;
            this.tooMany = tooMany;
        }
    }

    /**
     * Resolves a public opus/dynamic/cv link to its ordered original images.
     * HTML state is attempted first; NO_MEDIA on a valid page is not retried
     * through the API (matching Windows _load_opus).
     */
    public static Gallery resolve(String rawUrl, Transport tx) throws IOException {
        if (tx == null) throw new IllegalArgumentException("tx == null");
        Target target = parseTarget(rawUrl);
        if (target == null) throw new Problem(INVALID_URL);

        Problem pageError;
        try {
            String html = tx.get(target.canonicalUrl, "https://www.bilibili.com/");
            if (html == null || html.isEmpty() || html.length() > MAX_BODY_BYTES) {
                throw new Problem(PAGE_FAILED);
            }
            String stateJson = extractInitialState(html);
            if (stateJson == null) throw new Problem(PAGE_FAILED);
            Map<String, Object> state = parseMap(stateJson);
            Object detailObj = state.get("detail");
            if (!(detailObj instanceof Map)) throw new Problem(NO_MEDIA);
            @SuppressWarnings("unchecked")
            Map<String, Object> detail = (Map<String, Object>) detailObj;
            return buildGallery(detail, target.postId, target.canonicalUrl, 0);
        } catch (Problem error) {
            if (NO_MEDIA.equals(error.getMessage())
                    || (error.getMessage() != null
                        && (error.getMessage().startsWith("这是一条视频动态")
                            || error.getMessage().equals(TOO_MANY)
                            || error.getMessage().equals(ID_MISMATCH)))) {
                throw error;
            }
            pageError = error;
        } catch (IOException error) {
            pageError = new Problem(PAGE_FAILED, error);
        } catch (RuntimeException error) {
            pageError = new Problem(PAGE_FAILED, error);
        }

        if ("opus".equals(target.kind)) {
            Problem last = pageError;
            for (String path : new String[]{"opus/detail", "detail"}) {
                String url = "https://api.bilibili.com/x/polymer/web-dynamic/v1/"
                        + path + "?id=" + target.apiId();
                try {
                    String body = tx.get(url, target.canonicalUrl);
                    if (body == null || body.isEmpty() || body.length() > MAX_BODY_BYTES) {
                        throw new Problem(PAGE_FAILED);
                    }
                    Map<String, Object> root = parseMap(body);
                    long code = longValue(root.get("code"), Long.MIN_VALUE);
                    if (code != 0L) throw new Problem(PAGE_FAILED);
                    Map<String, Object> data = asMap(root.get("data"));
                    Map<String, Object> item = data == null ? null : asMap(data.get("item"));
                    if (item == null) throw new Problem(PAGE_FAILED);
                    if (item.containsKey("id_str") && item.get("id_str") != null) {
                        String declared = String.valueOf(item.get("id_str"));
                        if (!target.postId.equals(declared)) throw new Problem(ID_MISMATCH);
                    }
                    return buildGallery(item, target.postId, target.canonicalUrl, 0);
                } catch (Problem error) {
                    if (ID_MISMATCH.equals(error.getMessage())
                            || (error.getMessage() != null
                                && (error.getMessage().equals(NO_MEDIA)
                                    || error.getMessage().startsWith("这是一条视频动态")
                                    || error.getMessage().equals(TOO_MANY)))) {
                        throw error;
                    }
                    last = error;
                } catch (IOException error) {
                    last = new Problem(PAGE_FAILED, error);
                } catch (RuntimeException error) {
                    last = new Problem(PAGE_FAILED, error);
                }
            }
            throw last;
        }
        throw pageError;
    }

    /** Extracts the raw JSON text of window.__INITIAL_STATE__ from an HTML page. */
    public static String extractInitialState(String html) {
        if (html == null || html.length() > MAX_BODY_BYTES) return null;
        Pattern marker = Pattern.compile("window\\.__INITIAL_STATE__\\s*=");
        java.util.regex.Matcher m = marker.matcher(html);
        if (!m.find()) return null;
        int i = m.end();
        while (i < html.length() && Character.isWhitespace(html.charAt(i))) i++;
        if (i >= html.length() || html.charAt(i) != '{') return null;
        int depth = 0;
        boolean inString = false;
        boolean escaped = false;
        int limit = Math.min(html.length(), MAX_BODY_BYTES);
        for (int j = i; j < limit; j++) {
            char c = html.charAt(j);
            if (inString) {
                if (escaped) escaped = false;
                else if (c == '\\') escaped = true;
                else if (c == '"') inString = false;
                continue;
            }
            if (c == '"') inString = true;
            else if (c == '{') depth++;
            else if (c == '}') {
                depth--;
                if (depth == 0) {
                    String candidate = html.substring(i, j + 1);
                    try {
                        parseMap(candidate);
                        return candidate;
                    } catch (Problem invalid) {
                        // Keep scanning in case an earlier brace block was a decoy assignment.
                    }
                }
            }
        }
        return null;
    }

    private static Gallery buildGallery(Map<String, Object> detail, String postId,
                                        String canonicalUrl, int depth) throws Problem {
        if (depth > 8) throw new Problem(PAGE_FAILED);
        Extracted extracted = extractImages(detail);
        if (extracted.tooMany) throw new Problem(TOO_MANY);
        if (extracted.items.isEmpty()) {
            if (extracted.videoBvid != null) {
                throw new Problem("这是一条视频动态（" + extracted.videoBvid
                        + "），请使用视频链接解析下载。");
            }
            throw new Problem(NO_MEDIA);
        }
        String title = detailTitle(detail);
        if (title.isEmpty()) title = "B站图文 " + postId;
        String author = detailAuthor(detail);
        return new Gallery(title, author, postId, extracted.items, extracted.skipped);
    }

    private static Extracted extractImages(Map<String, Object> detail) {
        List<RawPic> raw = new ArrayList<>();
        Object modulesObj = detail.get("modules");
        List<Object> modulesList = asList(modulesObj);
        if (modulesList != null) {
            for (Object modObj : modulesList) {
                Map<String, Object> mod = asMap(modObj);
                if (mod == null) continue;
                Map<String, Object> content = asMap(mod.get("module_content"));
                if (content != null) {
                    List<Object> paragraphs = asList(content.get("paragraphs"));
                    if (paragraphs != null) {
                        for (Object pObj : paragraphs) {
                            Map<String, Object> para = asMap(pObj);
                            if (para == null) continue;
                            Map<String, Object> pic = asMap(para.get("pic"));
                            if (pic != null) appendPics(pic.get("pics"), raw);
                        }
                    }
                    appendPics(content.get("pics"), raw);
                }
                Map<String, Object> top = asMap(mod.get("module_top"));
                Map<String, Object> display = top == null ? null : asMap(top.get("display"));
                if (display != null) {
                    Map<String, Object> album = asMap(display.get("album"));
                    if (album != null) appendPics(album.get("pics"), raw);
                    Map<String, Object> opus = asMap(display.get("opus"));
                    if (opus != null) appendPics(opus.get("pics"), raw);
                }
            }
        } else {
            Map<String, Object> modules = asMap(modulesObj);
            Map<String, Object> dynamic = modules == null ? null : asMap(modules.get("module_dynamic"));
            Map<String, Object> major = dynamic == null ? null : asMap(dynamic.get("major"));
            if (major != null) {
                Map<String, Object> draw = asMap(major.get("draw"));
                if (draw != null) appendPics(draw.get("items"), raw);
                Map<String, Object> opus = asMap(major.get("opus"));
                if (opus != null) {
                    appendPics(opus.get("pics"), raw);
                    appendPics(opus.get("images"), raw);
                }
                Map<String, Object> article = asMap(major.get("article"));
                if (article != null) appendPics(article.get("pics"), raw);
            }
        }

        List<ImgItem> out = new ArrayList<>();
        Map<String, Integer> byIdentity = new LinkedHashMap<>();
        int skipped = 0;
        for (RawPic pic : raw) {
            String url = normalizeImageUrl(pic.url);
            if (url.isEmpty()) {
                skipped++;
                continue;
            }
            String identity = BiliImageListPlan.imageIdentity(url);
            Integer existingIndex = byIdentity.get(identity);
            String live = normalizeLiveUrl(pic.liveUrl);
            if (existingIndex != null) {
                skipped++;
                if (!live.isEmpty()) {
                    ImgItem prev = out.get(existingIndex.intValue());
                    if (prev.liveUrl.isEmpty()) {
                        out.set(existingIndex.intValue(), new ImgItem(prev.url, live,
                                prev.candidates, prev.width, prev.height, prev.identity));
                    }
                }
                continue;
            }
            if (out.size() >= MAX_ITEMS) {
                // Signal limit violation via an unambiguous skipped sentinel handled by caller.
                // Keep accumulating distinct identities so limit is checked after dedup.
            }
            List<String> candidates = buildCandidates(url);
            int width = positiveDimension(pic.width);
            int height = positiveDimension(pic.height);
            byIdentity.put(identity, Integer.valueOf(out.size()));
            out.add(new ImgItem(url, live, candidates, width, height, identity));
        }
        if (out.size() > MAX_ITEMS) {
            out.clear();
            return new Extracted(Collections.<ImgItem>emptyList(), skipped, null, true);
        }
        if (!out.isEmpty()) {
            return new Extracted(out, skipped, null, false);
        }
        return new Extracted(out, skipped, findVideoBvid(detail, 0), false);
    }

    private static List<String> buildCandidates(String normalized) {
        LinkedHashSet<String> set = new LinkedHashSet<>();
        try {
            List<String> chain = BiliImageListPlan.candidateChain(normalized, true);
            if (!chain.isEmpty()) set.add(chain.get(0));
        } catch (IllegalArgumentException ignored) {
            // normalized already passed whitelist checks
        }
        set.add(normalized);
        try {
            URI uri = URI.create(normalized);
            for (String mirrorHost : new String[]{"i0.hdslb.com", "i1.hdslb.com", "i2.hdslb.com"}) {
                StringBuilder mirror = new StringBuilder("https://").append(mirrorHost)
                        .append(uri.getRawPath());
                if (uri.getRawQuery() != null && !uri.getRawQuery().isEmpty()) {
                    mirror.append('?').append(uri.getRawQuery());
                }
                set.add(mirror.toString());
            }
        } catch (RuntimeException ignored) {
            // ignore mirror derivation failure
        }
        List<String> list = new ArrayList<>();
        for (String url : set) {
            if (list.size() >= 3) break;
            list.add(url);
        }
        return Collections.unmodifiableList(list);
    }

    private static String normalizeImageUrl(Object rawObj) {
        if (!(rawObj instanceof String)) return "";
        String src = ((String) rawObj).trim();
        if (src.isEmpty()) return "";
        if (src.startsWith("//")) src = "https:" + src;
        else if (src.startsWith("http://")) src = "https://" + src.substring(7);
        if (!src.startsWith("https://")) return "";
        URI uri;
        try {
            uri = URI.create(src);
        } catch (IllegalArgumentException bad) {
            return "";
        }
        String host = uri.getHost() == null ? "" : uri.getHost().toLowerCase(Locale.ROOT);
        if (!isHdslbHost(host)) return "";
        if (uri.getRawUserInfo() != null || (uri.getPort() != -1 && uri.getPort() != 443)) return "";
        String path = uri.getPath() == null ? "" : uri.getPath();
        int at = path.lastIndexOf('@');
        if (at > 0 && at < path.length() - 1) {
            String prefix = path.substring(0, at);
            if (hasImageExtension(prefix)) path = prefix;
        }
        if (!hasImageExtension(path)) return "";
        StringBuilder clean = new StringBuilder("https://").append(host).append(path);
        if (uri.getRawQuery() != null && !uri.getRawQuery().isEmpty()) {
            clean.append('?').append(uri.getRawQuery());
        }
        try {
            return BiliImageListPlan.normalizeImageUrl(clean.toString());
        } catch (IllegalArgumentException bad) {
            return "";
        }
    }

    private static String normalizeLiveUrl(Object rawObj) {
        if (!(rawObj instanceof String)) return "";
        String src = ((String) rawObj).trim();
        if (src.startsWith("//")) src = "https:" + src;
        else if (src.startsWith("http://")) src = "https://" + src.substring(7);
        if (!src.startsWith("https://")) return "";
        try {
            URI uri = URI.create(src);
            String host = uri.getHost() == null ? "" : uri.getHost().toLowerCase(Locale.ROOT);
            boolean allowed = isHdslbHost(host)
                    || host.equals("bilivideo.com") || host.endsWith(".bilivideo.com");
            if (!allowed || host.contains("..")) return "";
            if (uri.getRawUserInfo() != null || (uri.getPort() != -1 && uri.getPort() != 443)) return "";
            String path = uri.getPath() == null ? "" : uri.getPath().toLowerCase(Locale.ROOT);
            boolean videoLike = path.endsWith(".mp4") || path.endsWith(".m4s")
                    || path.endsWith(".mov") || path.endsWith(".webm");
            return videoLike ? src : "";
        } catch (IllegalArgumentException bad) {
            return "";
        }
    }

    private static boolean isHdslbHost(String host) {
        if (host == null || host.isEmpty() || host.contains("..")) return false;
        return host.equals("hdslb.com") || host.endsWith(".hdslb.com");
    }

    private static boolean hasImageExtension(String path) {
        String lower = path.toLowerCase(Locale.ROOT);
        for (String ext : IMAGE_EXTENSIONS) {
            if (lower.endsWith(ext)) return true;
        }
        return false;
    }

    private static int positiveDimension(Object value) {
        if (value == null || value instanceof Boolean) return 0;
        long v = -1L;
        if (value instanceof Number) v = ((Number) value).longValue();
        else {
            String text = value.toString().trim();
            if (text.matches("[0-9]{1,6}")) {
                try {
                    v = Long.parseLong(text);
                } catch (NumberFormatException ignored) {
                    v = -1L;
                }
            }
        }
        return v > 0L && v <= 100000L ? (int) v : 0;
    }

    private static void appendPics(Object picsObj, List<RawPic> raw) {
        List<Object> pics = asList(picsObj);
        if (pics == null) return;
        for (Object item : pics) {
            Map<String, Object> map = asMap(item);
            if (map != null) {
                Object url = map.get("url");
                if (!(url instanceof String) || ((String) url).trim().isEmpty()) url = map.get("src");
                Object live = map.get("live_url");
                if (!(live instanceof String) || ((String) live).trim().isEmpty()) live = map.get("live_src");
                raw.add(new RawPic(url, live, map.get("width"), map.get("height")));
            }
        }
    }

    private static String findVideoBvid(Object node, int depth) {
        if (node == null || depth > 8) return null;
        Map<String, Object> map = asMap(node);
        if (map != null) {
            for (Map.Entry<String, Object> entry : map.entrySet()) {
                String key = entry.getKey();
                if ("bvid".equals(key) && entry.getValue() instanceof String) {
                    String candidate = ((String) entry.getValue()).trim();
                    if (BV_PATTERN.matcher(candidate).matches()) return candidate;
                }
            }
            for (Map.Entry<String, Object> entry : map.entrySet()) {
                String key = entry.getKey();
                if ("modules".equals(key) || "archive".equals(key) || "major".equals(key) || "module_dynamic".equals(key)
                        || "desc".equals(key) || "additional".equals(key)) {
                    String found = findVideoBvid(entry.getValue(), depth + 1);
                    if (found != null) return found;
                }
            }
            return null;
        }
        List<Object> list = asList(node);
        if (list != null) {
            for (Object item : list) {
                String found = findVideoBvid(item, depth + 1);
                if (found != null) return found;
            }
        }
        return null;
    }

    private static String detailTitle(Map<String, Object> detail) {
        String title = "";
        List<Object> modules = asList(detail.get("modules"));
        if (modules != null) {
            for (Object modObj : modules) {
                Map<String, Object> mod = asMap(modObj);
                Map<String, Object> mt = mod == null ? null : asMap(mod.get("module_title"));
                String text = stringOf(mt, "text");
                if (!text.trim().isEmpty()) {
                    title = text.trim();
                    break;
                }
            }
        }
        Map<String, Object> basic = asMap(detail.get("basic"));
        if (title.isEmpty() && basic != null) {
            String rawTitle = stringOf(basic, "title");
            title = rawTitle.replaceAll("\\s*-\\s*哔哩哔哩\\s*$", "").trim();
        }
        if (title.isEmpty()) {
            Map<String, Object> modulesMap = asMap(detail.get("modules"));
            Map<String, Object> dynamic = modulesMap == null
                    ? null : asMap(modulesMap.get("module_dynamic"));
            Map<String, Object> desc = dynamic == null ? null : asMap(dynamic.get("desc"));
            title = stringOf(desc, "text").trim();
        }
        return cleanTitle(title);
    }

    private static String detailAuthor(Map<String, Object> detail) {
        Map<String, Object> author = null;
        List<Object> modules = asList(detail.get("modules"));
        if (modules != null) {
            for (Object modObj : modules) {
                Map<String, Object> mod = asMap(modObj);
                if (mod != null && asMap(mod.get("module_author")) != null) {
                    author = asMap(mod.get("module_author"));
                    break;
                }
            }
        } else {
            Map<String, Object> modulesMap = asMap(detail.get("modules"));
            if (modulesMap != null) author = asMap(modulesMap.get("module_author"));
        }
        return cleanTitle(stringOf(author, "name"));
    }

    private static String cleanTitle(String raw) {
        if (raw == null) return "";
        String clean = raw.trim().replaceAll("[\\r\\n\\t]+", " ");
        return clean.length() > 120 ? clean.substring(0, 120) : clean;
    }

    private static String stringOf(Map<String, Object> map, String key) {
        if (map == null) return "";
        Object value = map.get(key);
        return value instanceof String ? (String) value : "";
    }

    private static long longValue(Object value, long fallback) {
        if (value instanceof Number) return ((Number) value).longValue();
        if (value instanceof String) {
            try {
                return Long.parseLong(((String) value).trim());
            } catch (NumberFormatException ignored) {
                return fallback;
            }
        }
        return fallback;
    }

    private static Map<String, Object> asMap(Object value) {
        if (!(value instanceof Map)) return null;
        @SuppressWarnings("unchecked")
        Map<String, Object> cast = (Map<String, Object>) value;
        return cast;
    }

    private static List<Object> asList(Object value) {
        if (!(value instanceof List)) return null;
        @SuppressWarnings("unchecked")
        List<Object> cast = (List<Object>) value;
        return cast;
    }

    private static Map<String, Object> parseMap(String json) throws Problem {
        Object parsed;
        try {
            parsed = BiliListParser.parseJson(json);
        } catch (Exception bad) {
            throw new Problem(PAGE_FAILED, bad);
        }
        Map<String, Object> map = asMap(parsed);
        if (map == null) throw new Problem(PAGE_FAILED);
        return map;
    }
}
