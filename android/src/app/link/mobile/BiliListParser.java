package app.link.mobile;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.UnsupportedEncodingException;
import java.net.HttpURLConnection;
import java.net.URI;
import java.net.URL;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collection;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.regex.Pattern;

/**
 * Pure-JDK Bilibili public list and bangumi metadata parser.
 *
 * <p>Covers UP creator seasons ({@code seasons_archives_list}), series lists
 * ({@code x/series/archives}), favourites folders, UP upload lists with WBI
 * signing and bangumi PGC season episode lists. No login cookie, no account
 * state and no Android/org.json dependency. Callers may inject a custom
 * {@link Transport} for bounded, cookie-free networking or offline fixtures.</p>
 */
public final class BiliListParser {
    public static final String USER_AGENT =
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    + "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36";
    public static final int COLLECTION_PAGE_SIZE = 30;
    public static final int FAVORITES_PAGE_SIZE = 20;
    public static final int MAX_COLLECTION_TOTAL = 3000;
    public static final long DEFAULT_SPACE_MAX_COUNT = 300L;
    public static final int MAX_BODY_BYTES = 4 * 1024 * 1024;
    public static final int MAX_SHORT_HOPS = 5;
    public static final int NESTED_COLLECTION_ATTRIBUTE = 156;

    private static final int CONNECT_TIMEOUT_MS = 9000;
    private static final int READ_TIMEOUT_MS = 15000;
    private static final Pattern BV_PATTERN = Pattern.compile("BV[A-Za-z0-9]{10}");
    private static final Pattern POSITIVE_ID = Pattern.compile("[1-9][0-9]{0,18}");
    private static final Set<String> PAGE_HOSTS = new HashSet<>(Arrays.asList(
            "bilibili.com", "www.bilibili.com", "m.bilibili.com", "space.bilibili.com"));
    private static final Set<String> SHORT_HOSTS = new HashSet<>(Arrays.asList(
            "b23.tv", "bili2233.cn"));
    private static final Set<String> NETWORK_HOSTS = new HashSet<>(Arrays.asList(
            "api.bilibili.com", "www.bilibili.com", "m.bilibili.com",
            "space.bilibili.com", "t.bilibili.com", "bilibili.com",
            "b23.tv", "bili2233.cn"));
    private static final int[] MIXIN_KEY_ENC_TAB = {
            46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
            27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
            37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
            22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52
    };

    private static volatile ConnectionFactory connectionFactory;

    private BiliListParser() {}

    /** Raised for safe-to-display Bilibili metadata lookup failures. */
    public static class Problem extends IOException {
        public Problem(String message) { super(message); }
        public Problem(String message, Throwable cause) { super(message, cause); }
    }

    /** Bounded public GET transport returning a complete JSON or HTML body. */
    public interface Transport {
        String get(String url, String referer) throws IOException;
    }

    /** Optional transport seam for short-link redirect chains. */
    public interface LinkTransport {
        LinkResponse open(String url, String referer) throws IOException;
    }

    /** Optional socket factory so Android callers can bind a specific Network. */
    public interface ConnectionFactory {
        HttpURLConnection open(URL url) throws IOException;
    }

    /** Supplies the current epoch timestamp in seconds for WBI signing. */
    public interface LongSupplier {
        long getAsLong();
    }

    public static void setConnectionFactory(ConnectionFactory next) {
        connectionFactory = next;
    }

    public static Transport httpTransport() {
        return new DefaultTransport();
    }

    public static LinkTransport linkTransport() {
        return new DefaultTransport();
    }

    public static final class LinkResponse {
        public final int status;
        public final String location;
        public final String body;

        public LinkResponse(int status, String location, String body) {
            this.status = status;
            this.location = location;
            this.body = body == null ? "" : body;
        }
    }

    private static final class DefaultTransport implements Transport, LinkTransport {
        @Override
        public String get(String url, String referer) throws IOException {
            HttpURLConnection conn = openChecked(url, referer);
            try {
                int status = conn.getResponseCode();
                if (status != HttpURLConnection.HTTP_OK) {
                    throw new Problem("B 站接口暂时不可用（HTTP " + status + "），请稍后重试。");
                }
                return readBoundedBody(conn);
            } finally {
                conn.disconnect();
            }
        }

        @Override
        public LinkResponse open(String url, String referer) throws IOException {
            HttpURLConnection conn = openChecked(url, referer);
            try {
                int status = conn.getResponseCode();
                String location = conn.getHeaderField("Location");
                String body = status == HttpURLConnection.HTTP_OK ? readBoundedBody(conn) : "";
                return new LinkResponse(status, location, body);
            } finally {
                conn.disconnect();
            }
        }

        private HttpURLConnection openChecked(String url, String referer) throws IOException {
            URI uri = checkedNetworkUri(url);
            HttpURLConnection conn = null;
            try {
                ConnectionFactory factory = connectionFactory;
                URL target = new URL(uri.toString());
                if (factory != null) {
                    conn = factory.open(target);
                } else {
                    conn = (HttpURLConnection) target.openConnection();
                }
                conn.setInstanceFollowRedirects(false);
                conn.setConnectTimeout(CONNECT_TIMEOUT_MS);
                conn.setReadTimeout(READ_TIMEOUT_MS);
                conn.setRequestMethod("GET");
                SiteAuth.attach(conn, uri);
                conn.setRequestProperty("User-Agent", USER_AGENT);
                conn.setRequestProperty("Accept-Encoding", "identity");
                conn.setRequestProperty("Accept", "application/json,text/html;q=0.9,*/*;q=0.5");
                if (referer != null && !referer.trim().isEmpty()) {
                    conn.setRequestProperty("Referer", referer);
                }
                return conn;
            } catch (IOException failure) {
                if (conn != null) conn.disconnect();
                throw failure;
            } catch (RuntimeException failure) {
                if (conn != null) conn.disconnect();
                throw new Problem("无法建立 B 站连接，请稍后重试。", failure);
            }
        }

        private static String readBoundedBody(HttpURLConnection conn) throws IOException {
            long declared = conn.getContentLengthLong();
            if (declared > MAX_BODY_BYTES) {
                throw new Problem("B 站返回内容过大，已中止读取。");
            }
            InputStream in = conn.getInputStream();
            if (in == null) throw new Problem("B 站返回内容为空。");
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
                    // Closing an already consumed response stream is best effort.
                }
            }
        }
    }

    private static URI checkedNetworkUri(String rawUrl) throws Problem {
        if (rawUrl == null) throw new Problem("请求地址无效。");
        URI uri;
        try {
            uri = URI.create(rawUrl);
        } catch (IllegalArgumentException bad) {
            throw new Problem("请求地址无效。");
        }
        String scheme = uri.getScheme();
        String host = uri.getHost() == null ? "" : uri.getHost().toLowerCase(Locale.ROOT);
        if (!"https".equalsIgnoreCase(scheme) || !NETWORK_HOSTS.contains(host)) {
            throw new Problem("请求地址不在允许的 B 站域名范围内。");
        }
        if (uri.getRawUserInfo() != null) throw new Problem("请求地址不能包含用户信息。");
        if (uri.getPort() != -1 && uri.getPort() != 443) {
            throw new Problem("请求地址端口不受支持。");
        }
        if (uri.getRawFragment() != null) throw new Problem("请求地址不能包含片段。");
        return uri;
    }

    public enum Kind {
        COLLECTION,
        SERIES,
        FAVORITES,
        SPACE_UPLOADS,
        BANGUMI,
        SHORT_LINK
    }

    /** Immutable local route description; never carries credentials. */
    public static final class Target {
        public final Kind kind;
        public final long mid;
        /** Season id, series id or favourites folder id depending on {@link #kind}. */
        public final long listId;
        public final long epId;
        public final long seasonId;
        public final long mediaId;
        public final String listType;
        public final String shortCode;
        public final String canonicalUrl;
        public final BiliCollectionRoute.Route route;

        Target(Kind kind, long mid, long listId, long epId, long seasonId, long mediaId,
               String listType, String shortCode, String canonicalUrl,
               BiliCollectionRoute.Route route) {
            this.kind = kind;
            this.mid = mid;
            this.listId = listId;
            this.epId = epId;
            this.seasonId = seasonId;
            this.mediaId = mediaId;
            this.listType = listType == null ? "" : listType;
            this.shortCode = shortCode;
            this.canonicalUrl = canonicalUrl;
            this.route = route;
        }

        public Kind kind() { return kind; }
        public long mid() { return mid; }
        public long listId() { return listId; }
        public long epId() { return epId; }
        public long seasonId() { return seasonId; }
        public long mediaId() { return mediaId; }
        public String listType() { return listType; }
        public String shortCode() { return shortCode; }
        public String canonicalUrl() { return canonicalUrl; }

        @Override
        public String toString() {
            return "Target{" + kind + ", canonical=" + canonicalUrl + "}";
        }
    }

    /**
     * Purely local recognizer for Bilibili list/favourite/space/bangumi links.
     * Returns {@code null} for ordinary single videos, dynamic/opus pages,
     * malformed links, non-default ports or non-whitelisted hosts.
     */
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
        boolean shortHost = SHORT_HOSTS.contains(host);
        if (!shortHost && !PAGE_HOSTS.contains(host)) return null;
        int port = uri.getPort();
        if (port != -1 && !(port == 443 && "https".equalsIgnoreCase(scheme))
                && !(port == 80 && "http".equalsIgnoreCase(scheme))) {
            return null;
        }
        String path = uri.getPath() == null ? "/" : uri.getPath();
        String lowerPath = path.toLowerCase(Locale.ROOT);
        Map<String, String> query = parseQueryMap(uri.getRawQuery());

        if (shortHost) {
            String code = shortCodeOf(path);
            if (code == null) return null;
            String canonical = "https://" + host + "/" + code;
            return new Target(Kind.SHORT_LINK, 0L, 0L, 0L, 0L, 0L,
                    "", code, canonical, BiliCollectionRoute.parse(canonical));
        }

        if ("t.bilibili.com".equals(host) || lowerPath.startsWith("/opus/")
                || lowerPath.startsWith("/dynamic/") || lowerPath.startsWith("/read/")
                || lowerPath.startsWith("/video/")) {
            return null;
        }

        if ("space.bilibili.com".equals(host)) {
            java.util.regex.Matcher fav = java.util.regex.Pattern
                    .compile("^/([1-9][0-9]*)/favlist/?$").matcher(path);
            if (fav.matches()) {
                Long fid = singlePositiveQuery(uri.getRawQuery(), "fid");
                if (fid == null) return null;
                return new Target(Kind.FAVORITES, 0L, fid.longValue(), 0L, 0L, 0L,
                        "", null, "https://www.bilibili.com/medialist/detail/ml" + fid,
                        BiliCollectionRoute.parse("https://www.bilibili.com/medialist/detail/ml" + fid));
            }
        }

        BiliCollectionRoute.Route route = BiliCollectionRoute.parse(input);
        if (route.type == BiliCollectionRoute.Type.USER_SEASON) {
            String typeParam = query.get("type");
            if (typeParam != null && !"season".equalsIgnoreCase(typeParam.trim())
                    && !"series".equalsIgnoreCase(typeParam.trim())) {
                return null;
            }
            if (route.mid <= 0L || route.seasonId <= 0L) return null;
            boolean series = typeParam != null && "series".equalsIgnoreCase(typeParam.trim());
            String canonical = "https://space.bilibili.com/" + route.mid + "/lists/" + route.seasonId;
            if (series) {
                return new Target(Kind.SERIES, route.mid, route.seasonId, 0L, 0L, 0L,
                        "series", null, canonical + "?type=series", route);
            }
            return new Target(Kind.COLLECTION, route.mid, route.seasonId, 0L, 0L, 0L,
                    "season", null, canonical, route);
        }
        if (route.type == BiliCollectionRoute.Type.USER_COLLECTION) {
            long mid = route.mid > 0L ? route.mid : positiveOrZero(query.get("mid"));
            String canonical = mid > 0L
                    ? "https://space.bilibili.com/" + mid + "/channel/collectiondetail?sid=" + route.collectionId
                    : "https://space.bilibili.com/channel/collectiondetail?sid=" + route.collectionId;
            return new Target(Kind.COLLECTION, mid, route.collectionId, 0L, 0L, 0L,
                    "season", null, canonical, route);
        }
        if (route.type == BiliCollectionRoute.Type.MEDIA_LIST) {
            if (route.mediaListId <= 0L) return null;
            String canonical = "https://www.bilibili.com/medialist/detail/ml" + route.mediaListId;
            return new Target(Kind.FAVORITES, 0L, route.mediaListId, 0L, 0L, 0L,
                    "", null, canonical, route);
        }
        if (route.type == BiliCollectionRoute.Type.BANGUMI_EP) {
            String canonical = "https://www.bilibili.com/bangumi/play/ep" + route.epId;
            return new Target(Kind.BANGUMI, 0L, 0L, route.epId, route.seasonId > 0L ? route.seasonId : 0L,
                    0L, "", null, canonical, route);
        }
        if (route.type == BiliCollectionRoute.Type.BANGUMI_SEASON) {
            String canonical = "https://www.bilibili.com/bangumi/play/ss" + route.seasonId;
            return new Target(Kind.BANGUMI, 0L, 0L, 0L, route.seasonId,
                    0L, "", null, canonical, route);
        }
        if (route.type == BiliCollectionRoute.Type.BANGUMI_MEDIA) {
            String canonical = "https://www.bilibili.com/bangumi/media/md" + route.mediaId;
            return new Target(Kind.BANGUMI, 0L, 0L, 0L, 0L, route.mediaId,
                    "", null, canonical, route);
        }

        if ("space.bilibili.com".equals(host)) {
            java.util.regex.Matcher seriesDetail = java.util.regex.Pattern
                    .compile("^/([1-9][0-9]*)/channel/seriesdetail/?$").matcher(path);
            if (seriesDetail.matches()) {
                long mid = positiveOrZero(seriesDetail.group(1));
                Long sid = singlePositiveQuery(uri.getRawQuery(), "sid");
                if (mid <= 0L || sid == null) return null;
                String canonical = "https://space.bilibili.com/" + mid + "/channel/seriesdetail?sid=" + sid;
                return new Target(Kind.SERIES, mid, sid.longValue(), 0L, 0L, 0L,
                        "series", null, canonical, null);
            }
            java.util.regex.Matcher upload = java.util.regex.Pattern
                    .compile("^/([1-9][0-9]*)(?:/(?:upload/)?video)?/?$").matcher(path);
            if (upload.matches()) {
                long mid = positiveOrZero(upload.group(1));
                if (mid <= 0L) return null;
                String canonical = "https://space.bilibili.com/" + mid + "/video";
                return new Target(Kind.SPACE_UPLOADS, mid, 0L, 0L, 0L, 0L,
                        "", null, canonical, null);
            }
            return null;
        }

        if (("www.bilibili.com".equals(host) || "bilibili.com".equals(host))
                && lowerPath.startsWith("/medialist")) {
            Long fid = positiveOrNull(query.get("mlid"));
            if (fid == null) fid = positiveOrNull(query.get("fid"));
            if (fid != null) {
                String canonical = "https://www.bilibili.com/medialist/detail/ml" + fid;
                return new Target(Kind.FAVORITES, 0L, fid.longValue(), 0L, 0L, 0L,
                        "", null, canonical, BiliCollectionRoute.parse(canonical));
            }
        }
        return null;
    }

    /**
     * Expands a b23.tv / bili2233.cn short link with at most 5 validated hops.
     * Every hop must use HTTPS on the Bilibili/short-link host whitelist and
     * the final address must be a supported list target.
     */
    public static Target expandShortLink(String rawUrl, LinkTransport tx) throws IOException {
        Target target = parseTarget(expandShortUrl(rawUrl, tx));
        if (target == null || target.kind == Kind.SHORT_LINK)
            throw new Problem("短链未能展开为支持的合集或列表链接。");
        return target;
    }

    /**
     * Follows only validated 3xx redirects for a short link and returns the canonical list URL
     * when it resolves to a list, or the final HTTP 200 URL (video, opus, space root, etc.) so
     * callers can route non-list destinations without guessing URLs from unrelated page links.
     */
    public static String expandShortUrl(String rawUrl, LinkTransport tx) throws IOException {
        if (tx == null) throw new IllegalArgumentException("tx == null");
        Target initial = parseTarget(rawUrl);
        if (initial == null || initial.kind != Kind.SHORT_LINK) {
            throw new Problem("这不是受支持的 B 站短链。");
        }
        String current = initial.canonicalUrl;
        Set<String> visited = new HashSet<>();
        visited.add(current);
        int hops = 0;
        while (true) {
            checkedNetworkUri(current);
            LinkResponse response = tx.open(current, "https://www.bilibili.com/");
            if (response == null) throw new Problem("短链服务暂时不可用，请稍后重试。");
            int status = response.status;
            if (status == 301 || status == 302 || status == 303 || status == 307 || status == 308) {
                String location = response.location == null ? "" : response.location.trim();
                if (location.isEmpty()) throw new Problem("短链跳转缺少目标地址。");
                String next;
                try {
                    URI resolved = URI.create(current).resolve(location);
                    String text = resolved.toString();
                    if ("http://".equalsIgnoreCase(text.substring(0, Math.min(7, text.length())))) {
                        text = "https://" + text.substring(7);
                    }
                    next = text;
                } catch (Exception bad) {
                    throw new Problem("短链跳转目标无效。");
                }
                URI nextUri;
                try {
                    nextUri = URI.create(next);
                } catch (IllegalArgumentException bad) {
                    throw new Problem("短链跳转目标无效。");
                }
                String nextHost = nextUri.getHost() == null ? "" : nextUri.getHost().toLowerCase(Locale.ROOT);
                if (!"https".equalsIgnoreCase(nextUri.getScheme())
                        || (!NETWORK_HOSTS.contains(nextHost) && !SHORT_HOSTS.contains(nextHost))) {
                    throw new Problem("短链跳转到了不受支持的域名。");
                }
                checkedNetworkUri(next);
                if (!visited.add(next)) {
                    throw new Problem("短链跳转出现循环，请直接使用完整链接。");
                }
                hops++;
                if (hops > MAX_SHORT_HOPS) {
                    throw new Problem("短链跳转次数过多，请直接使用完整链接。");
                }
                current = next;
                continue;
            }
            if (status != 200) {
                throw new Problem("短链服务暂时不可用（HTTP " + status + "），请稍后重试。");
            }
            Target target = parseTarget(current);
            if (target != null && target.kind != Kind.SHORT_LINK) return target.canonicalUrl;
            checkedNetworkUri(current);
            return current;
        }
    }

    public static final class ArchiveEntry {
        /** Canonical BV id, or "av&lt;aid&gt;" when only a positive aid is known. */
        public final String bvid;
        public final long aid;
        public final String title;
        public final String cover;
        public final long durationSec;
        public final long mid;

        public ArchiveEntry(String bvid, long aid, String title, String cover,
                            long durationSec, long mid) {
            this.bvid = bvid == null ? "" : bvid;
            this.aid = aid > 0L ? aid : 0L;
            this.title = title == null || title.trim().isEmpty() ? "未命名投稿" : title.trim();
            this.cover = cover == null ? "" : cover;
            this.durationSec = durationSec > 0L ? durationSec : 0L;
            this.mid = mid > 0L ? mid : 0L;
        }

        public boolean hasBvid() { return BV_PATTERN.matcher(bvid).matches(); }
        public String videoId() { return bvid; }
        public String canonicalUrl() { return "https://www.bilibili.com/video/" + bvid; }

        @Override
        public String toString() {
            return "ArchiveEntry{" + bvid + ", title=" + title + "}";
        }
    }

    public static final class ArchiveList {
        public final String title;
        public final List<ArchiveEntry> entries;
        public final long totalRemote;
        public final int skippedCount;
        public final boolean truncated;
        public final String truncatedReason;

        public ArchiveList(String title, List<ArchiveEntry> entries, long totalRemote,
                           int skippedCount, boolean truncated, String truncatedReason) {
            this.title = title == null || title.trim().isEmpty() ? "未命名列表" : title.trim();
            this.entries = Collections.unmodifiableList(new ArrayList<>(entries));
            this.totalRemote = totalRemote;
            this.skippedCount = skippedCount;
            this.truncated = truncated;
            this.truncatedReason = truncatedReason == null ? "" : truncatedReason;
        }

        public String title() { return title; }
        public List<ArchiveEntry> entries() { return entries; }
        public long totalRemote() { return totalRemote; }
        public int skippedCount() { return skippedCount; }
        public boolean truncated() { return truncated; }
    }

    public static final class BangumiEp {
        public final String bvid;
        public final long cid;
        public final long epId;
        public final String title;
        public final long durationSec;
        public final int pageInBvid;
        public final long aid;

        public BangumiEp(String bvid, long cid, long epId, String title,
                         long durationSec, int pageInBvid, long aid) {
            this.bvid = bvid;
            this.cid = cid > 0L ? cid : 0L;
            this.epId = epId;
            this.title = title == null || title.trim().isEmpty() ? "番剧集 " + epId : title.trim();
            this.durationSec = durationSec > 0L ? durationSec : 0L;
            this.pageInBvid = pageInBvid > 0 ? pageInBvid : 1;
            this.aid = aid > 0L ? aid : 0L;
        }

        public String canonicalUrl() {
            return "https://www.bilibili.com/bangumi/play/ep" + epId;
        }

        @Override
        public String toString() {
            return "BangumiEp{epId=" + epId + ", bvid=" + bvid + ", cid=" + cid + "}";
        }
    }

    public static final class BangumiList {
        public final String title;
        public final List<BangumiEp> entries;
        public final int skippedCount;
        public final long seasonId;
        public final long targetEpId;

        public BangumiList(String title, List<BangumiEp> entries, int skippedCount,
                           long seasonId, long targetEpId) {
            this.title = title == null || title.trim().isEmpty() ? "番剧" : title.trim();
            this.entries = Collections.unmodifiableList(new ArrayList<>(entries));
            this.skippedCount = skippedCount;
            this.seasonId = seasonId;
            this.targetEpId = targetEpId;
        }
    }

    // ---------------------------------------------------------------------
    // WBI signing (pure functions, deterministic for fixed inputs)
    // ---------------------------------------------------------------------

    public static String md5Hex(String text) {
        byte[] digest;
        try {
            digest = MessageDigest.getInstance("MD5")
                    .digest(text.getBytes(StandardCharsets.UTF_8));
        } catch (NoSuchAlgorithmException missing) {
            throw new IllegalStateException("MD5 unavailable", missing);
        }
        char[] hex = new char[digest.length * 2];
        char[] alphabet = "0123456789abcdef".toCharArray();
        for (int i = 0; i < digest.length; i++) {
            int v = digest[i] & 0xff;
            hex[i * 2] = alphabet[v >>> 4];
            hex[i * 2 + 1] = alphabet[v & 0x0f];
        }
        return new String(hex);
    }

    public static String mixinKey(String imgKey, String subKey) {
        String combined = (imgKey == null ? "" : imgKey.trim())
                + (subKey == null ? "" : subKey.trim());
        if (combined.length() < 64) {
            throw new IllegalArgumentException("WBI 密钥长度不足");
        }
        StringBuilder out = new StringBuilder(32);
        for (int i = 0; i < 32; i++) {
            int index = MIXIN_KEY_ENC_TAB[i];
            out.append(combined.charAt(index));
        }
        return out.toString();
    }

    /**
     * Returns sorted params including wts and w_rid, matching yt-dlp's
     * {@code _sign_wbi}: filter !'()* from values, sort keys, urlencode
     * (quote_plus semantics), append mixinKey and MD5 hex.
     */
    public static Map<String, String> wbiSign(Map<String, String> params, String imgKey,
                                             String subKey, long wtsSec) {
        TreeMap<String, String> sorted = new TreeMap<>();
        if (params != null) {
            for (Map.Entry<String, String> entry : params.entrySet()) {
                if (entry.getKey() == null) continue;
                if ("w_rid".equals(entry.getKey()) || "wts".equals(entry.getKey())) continue;
                sorted.put(entry.getKey(), cleanWbiValue(entry.getValue()));
            }
        }
        sorted.put("wts", Long.toString(wtsSec));
        StringBuilder query = new StringBuilder();
        boolean first = true;
        for (Map.Entry<String, String> entry : sorted.entrySet()) {
            if (!first) query.append('&');
            first = false;
            query.append(urlEncodeForm(entry.getKey())).append('=')
                    .append(urlEncodeForm(entry.getValue()));
        }
        String wRid = md5Hex(query.toString() + mixinKey(imgKey, subKey));
        sorted.put("w_rid", wRid);
        return Collections.unmodifiableMap(new TreeMap<>(sorted));
    }

    /** Encoded query string of {@link #wbiSign} in sorted key order. */
    public static String wbiSignedQuery(Map<String, String> params, String imgKey,
                                       String subKey, long wtsSec) {
        return formEncode(wbiSign(params, imgKey, subKey, wtsSec));
    }

    private static String cleanWbiValue(String value) {
        if (value == null) return "";
        StringBuilder out = new StringBuilder(value.length());
        for (int i = 0; i < value.length(); i++) {
            char c = value.charAt(i);
            if (c != '!' && c != '\'' && c != '(' && c != ')' && c != '*') {
                out.append(c);
            }
        }
        return out.toString();
    }

    private static String urlEncodeForm(String value) {
        byte[] bytes = value.getBytes(StandardCharsets.UTF_8);
        StringBuilder out = new StringBuilder(bytes.length + 8);
        char[] hex = "0123456789ABCDEF".toCharArray();
        for (byte b : bytes) {
            int v = b & 0xff;
            char c = (char) v;
            if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9')
                    || c == '-' || c == '_' || c == '.' || c == '~') {
                out.append(c);
            } else if (c == ' ') {
                out.append('+');
            } else {
                out.append('%').append(hex[v >>> 4]).append(hex[v & 0x0f]);
            }
        }
        return out.toString();
    }

    private static String formEncode(Map<String, String> sortedParams) {
        StringBuilder out = new StringBuilder();
        boolean first = true;
        for (Map.Entry<String, String> entry : sortedParams.entrySet()) {
            if (!first) out.append('&');
            first = false;
            out.append(urlEncodeForm(entry.getKey())).append('=')
                    .append(urlEncodeForm(entry.getValue()));
        }
        return out.toString();
    }

    // ---------------------------------------------------------------------
    // Collection / series listings
    // ---------------------------------------------------------------------

    public static ArchiveList fetchCollection(Target target, Transport tx) throws IOException {
        if (target == null || tx == null) throw new IllegalArgumentException("target/tx == null");
        if (target.kind == Kind.SERIES) return fetchSeries(target.mid, target.listId, target.canonicalUrl, tx);
        if (target.kind != Kind.COLLECTION || target.listId <= 0L) {
            throw new Problem("这不是受支持的 UP 主合集链接。");
        }
        return fetchCollection(target.mid, target.listId, target.canonicalUrl, tx);
    }

    public static ArchiveList fetchCollection(long mid, long seasonId, Transport tx) throws IOException {
        if (mid <= 0L) {
            throw new Problem("合集链接缺少有效的 UP 主 ID，请使用带 mid 的合集地址。");
        }
        return fetchCollection(mid, seasonId,
                "https://space.bilibili.com/" + mid + "/lists/" + seasonId, tx);
    }

    private static ArchiveList fetchCollection(long mid, long seasonId, String referer,
                                               Transport tx) throws IOException {
        if (seasonId <= 0L || tx == null) throw new IllegalArgumentException("bad seasonId/tx");
        String baseUrl = "https://api.bilibili.com/x/polymer/web-space/seasons_archives_list?mid="
                + mid + "&season_id=" + seasonId + "&page_num=1&page_size=" + COLLECTION_PAGE_SIZE;
        Map<String, Object> first = requireApiData(getJsonMap(tx, baseUrl, referer), Kind.COLLECTION);
        PageMeta meta = readCollectionPageMeta(first, 1, "合集");
        if (meta.total == 0) throw new Problem("这个合集没有可下载的投稿。");
        if (meta.total > MAX_COLLECTION_TOTAL) {
            throw new Problem("合集投稿过多（共 " + meta.total + " 条），暂不支持一次列出。");
        }
        String title = cleanTitle(mapText(mapOrNull(first.get("meta")), "name"), "未命名合集");
        int pageCount = (int) ((meta.total + meta.pageSize - 1L) / meta.pageSize);
        Folder folder = new Folder();
        for (int number = 1; number <= pageCount; number++) {
            Map<String, Object> data = first;
            if (number > 1) {
                String url = "https://api.bilibili.com/x/polymer/web-space/seasons_archives_list?mid="
                        + mid + "&season_id=" + seasonId + "&page_num=" + number
                        + "&page_size=" + meta.pageSize;
                data = requireApiData(getJsonMap(tx, url, referer), Kind.COLLECTION);
                PageMeta now = readCollectionPageMeta(data, number, "合集");
                if (now.total != meta.total || now.pageSize != meta.pageSize) {
                    throw new Problem("合集分页信息发生变化，请稍后重试。");
                }
            }
            List<Object> rows = listOrNull(data.get("archives"));
            if (rows == null) throw new Problem("合集列表格式异常，请稍后重试。");
            long expected = number < pageCount ? meta.pageSize
                    : meta.total - meta.pageSize * (pageCount - 1);
            if (rows.size() != expected) {
                throw new Problem("合集分页数据不完整，请稍后重试。");
            }
            for (Object raw : rows) folder.absorbArchive(mapOrNull(raw), "合集");
        }
        List<ArchiveEntry> entries = folder.snapshot();
        if (entries.isEmpty()) throw new Problem("这个合集没有可下载的投稿。");
        return new ArchiveList(title, entries, meta.total, folder.skipped, false, "");
    }

    private static ArchiveList fetchSeries(long mid, long seriesId, String referer,
                                           Transport tx) throws IOException {
        if (seriesId <= 0L || tx == null) throw new IllegalArgumentException("bad seriesId/tx");
        String title = "系列 " + seriesId;
        try {
            Map<String, Object> metaPayload = getJsonMap(tx,
                    "https://api.bilibili.com/x/series/series?series_id=" + seriesId, referer);
            if (metaPayload != null && intOrZero(metaPayload.get("code")) == 0) {
                Map<String, Object> data = mapOrNull(metaPayload.get("data"));
                String name = cleanTitle(mapText(mapOrNull(data == null ? null : data.get("meta")),
                        "name"), "");
                if (!name.isEmpty()) title = name;
            }
        } catch (IOException ignored) {
            // Series metadata title is decorative; pagination verification below is authoritative.
        }

        Map<String, Object> first = requireApiData(getJsonMap(tx,
                "https://api.bilibili.com/x/series/archives?mid=" + mid + "&series_id="
                        + seriesId + "&pn=1&ps=" + COLLECTION_PAGE_SIZE, referer), Kind.SERIES);
        Map<String, Object> page = mapOrNull(first.get("page"));
        if (page == null) throw new Problem("系列列表格式异常，请稍后重试。");
        long total = strictNonNegativeLong(page.get("total"), "系列列表");
        long size = strictPositiveLong(page.get("size"), "系列列表");
        requirePageNumber(page.get("pn"), 1, "系列分页信息不一致，请稍后重试。");
        if (total == 0) throw new Problem("这个系列没有可下载的投稿。");
        if (total > MAX_COLLECTION_TOTAL) {
            throw new Problem("系列投稿过多（共 " + total + " 条），暂不支持一次列出。");
        }
        int pageCount = (int) ((total + size - 1L) / size);
        Folder folder = new Folder();
        for (int number = 1; number <= pageCount; number++) {
            Map<String, Object> data = first;
            if (number > 1) {
                data = requireApiData(getJsonMap(tx,
                        "https://api.bilibili.com/x/series/archives?mid=" + mid + "&series_id="
                                + seriesId + "&pn=" + number + "&ps=" + size, referer), Kind.SERIES);
                Map<String, Object> nowPage = mapOrNull(data.get("page"));
                if (nowPage == null) throw new Problem("系列列表格式异常，请稍后重试。");
                long nowTotal = strictNonNegativeLong(nowPage.get("total"), "系列列表");
                long nowSize = strictPositiveLong(nowPage.get("size"), "系列列表");
                requirePageNumber(nowPage.get("pn"), number, "系列分页信息不一致，请稍后重试。");
                if (nowTotal != total || nowSize != size) {
                    throw new Problem("系列分页信息发生变化，请稍后重试。");
                }
            }
            List<Object> rows = listOrNull(data.get("archives"));
            if (rows == null) throw new Problem("系列列表格式异常，请稍后重试。");
            long expected = number < pageCount ? size : total - size * (pageCount - 1);
            if (rows.size() != expected) throw new Problem("系列分页数据不完整，请稍后重试。");
            for (Object raw : rows) folder.absorbArchive(mapOrNull(raw), "系列");
        }
        List<ArchiveEntry> entries = folder.snapshot();
        if (entries.isEmpty()) throw new Problem("这个系列没有可下载的投稿。");
        return new ArchiveList(title, entries, total, folder.skipped, false, "");
    }

    // ---------------------------------------------------------------------
    // Favorites folders
    // ---------------------------------------------------------------------

    public static ArchiveList fetchFavorites(Target target, Transport tx) throws IOException {
        if (target == null || target.kind != Kind.FAVORITES || target.listId <= 0L) {
            throw new Problem("这不是受支持的收藏夹链接。");
        }
        return fetchFavorites(target.listId, tx);
    }

    public static ArchiveList fetchFavorites(long mediaId, Transport tx) throws IOException {
        if (mediaId <= 0L) throw new IllegalArgumentException("mediaId <= 0");
        if (tx == null) throw new IllegalArgumentException("tx == null");
        String referer = "https://www.bilibili.com/medialist/detail/ml" + mediaId;
        Map<String, Object> first = requireFavoritesData(
                getJsonMap(tx, favPageUrl(mediaId, 1, FAVORITES_PAGE_SIZE), referer));
        requirePublicFolder(first);
        String title = cleanTitle(mapText(mapOrNull(first.get("info")), "title"),
                "收藏夹 " + mediaId);
        long total = readFavoritesCount(first);
        if (total == 0) throw new Problem("这个收藏夹还没有收藏内容。");
        if (total > MAX_COLLECTION_TOTAL) {
            throw new Problem("这个收藏夹的收藏过多（共 " + total + " 条），暂不支持一次列出。");
        }
        int pageCount = (int) ((total + FAVORITES_PAGE_SIZE - 1L) / FAVORITES_PAGE_SIZE);
        Folder folder = new Folder();
        Map<String, Integer> seenPageIdentities = new HashMap<>();
        for (int number = 1; number <= pageCount; number++) {
            Map<String, Object> data = first;
            if (number > 1) {
                data = requireFavoritesData(getJsonMap(
                        tx, favPageUrl(mediaId, number, FAVORITES_PAGE_SIZE), referer));
                requirePublicFolder(data);
                if (readFavoritesCount(data) != total) {
                    throw new Problem("收藏夹分页信息发生变化，请稍后重试。");
                }
            }
            List<Object> rows = listOrNull(data.get("medias"));
            if (rows == null) throw new Problem("收藏夹列表格式异常，请稍后重试。");
            long expected = number < pageCount ? FAVORITES_PAGE_SIZE
                    : total - FAVORITES_PAGE_SIZE * (pageCount - 1);
            if (rows.size() != expected) throw new Problem("收藏夹分页数据不完整，请稍后重试。");
            checkHasMore(data, number < pageCount);
            String pageIdentity = pageIdentityOf(rows);
            if (!pageIdentity.isEmpty()) {
                Integer previous = seenPageIdentities.put(pageIdentity, number);
                if (previous != null) {
                    throw new Problem("收藏夹分页返回了重复内容（第 " + previous + " 页与第 "
                            + number + " 页相同），请稍后重试。");
                }
            }
            for (Object raw : rows) folder.absorbFavorite(mapOrNull(raw));
        }
        List<ArchiveEntry> entries = folder.snapshot();
        if (entries.isEmpty()) throw new Problem("这个收藏夹没有可用的公开视频投稿。");
        return new ArchiveList(title, entries, total, folder.skipped, false, "");
    }

    private static String favPageUrl(long mediaId, int pn, int ps) {
        return "https://api.bilibili.com/x/v3/fav/resource/list?media_id=" + mediaId
                + "&pn=" + pn + "&ps=" + ps;
    }

    private static void requirePublicFolder(Map<String, Object> data) throws Problem {
        Map<String, Object> info = mapOrNull(data.get("info"));
        if (info == null) return;
        Object attr = info.get("attr");
        long bits;
        if (attr instanceof Boolean) {
            bits = (Boolean) attr ? 1L : 0L;
        } else if (attr instanceof Number) {
            bits = ((Number) attr).longValue();
        } else if (attr instanceof String) {
            String text = ((String) attr).trim();
            if (text.matches("[0-9]{1,10}")) {
                try {
                    bits = Long.parseLong(text);
                } catch (NumberFormatException ignored) {
                    bits = 0L;
                }
            } else {
                bits = 0L;
            }
        } else {
            bits = 0L;
        }
        if ((bits & 1L) != 0L) {
            throw new Problem("这个收藏夹是私密的，只有创建者登录后才能查看。");
        }
    }

    private static long readFavoritesCount(Map<String, Object> data) throws Problem {
        Map<String, Object> info = mapOrNull(data.get("info"));
        if (info == null) throw new Problem("收藏夹列表格式异常，请稍后重试。");
        return strictNonNegativeLong(info.get("media_count"), "收藏夹列表");
    }

    private static void checkHasMore(Map<String, Object> data, boolean expected) throws Problem {
        if (!data.containsKey("has_more")) return;
        Object value = data.get("has_more");
        Boolean actual = null;
        if (value instanceof Boolean) actual = (Boolean) value;
        else if (value instanceof Number) {
            long v = ((Number) value).longValue();
            if (v == 0L || v == 1L) actual = Boolean.valueOf(v == 1L);
        }
        if (actual == null || actual.booleanValue() != expected) {
            throw new Problem("收藏夹分页信息不一致，请稍后重试。");
        }
    }

    private static String pageIdentityOf(List<Object> rows) {
        Set<String> ids = new java.util.TreeSet<>();
        for (Object raw : rows) {
            Map<String, Object> map = mapOrNull(raw);
            if (map == null) continue;
            String bv = cleanBvid(map.get("bvid"));
            if (bv != null) {
                ids.add("bv:" + bv);
                continue;
            }
            long aid = positiveAid(map.get("id"));
            if (aid > 0L) ids.add("aid:" + aid);
        }
        return ids.isEmpty() ? "" : ids.toString();
    }

    // ---------------------------------------------------------------------
    // Space uploads (WBI signed)
    // ---------------------------------------------------------------------

    public static ArchiveList fetchSpaceUploads(Target target, long maxCount, LongSupplier nowSec,
                                                Transport tx) throws IOException {
        if (target == null || target.kind != Kind.SPACE_UPLOADS) {
            throw new Problem("这不是受支持的 UP 主投稿链接。");
        }
        return fetchSpaceUploads(target.mid, maxCount, nowSec, tx);
    }

    public static ArchiveList fetchSpaceUploads(long mid, long maxCount, LongSupplier nowSec,
                                                Transport tx) throws IOException {
        if (mid <= 0L) throw new IllegalArgumentException("mid <= 0");
        if (tx == null) throw new IllegalArgumentException("tx == null");
        if (nowSec == null) nowSec = new LongSupplier() {
            @Override public long getAsLong() {
                return System.currentTimeMillis() / 1000L;
            }
        };
        long cap = maxCount <= 0L ? DEFAULT_SPACE_MAX_COUNT : Math.min(maxCount, MAX_COLLECTION_TOTAL);
        String referer = "https://space.bilibili.com/" + mid + "/video";

        Map<String, Object> nav = getJsonMap(tx, "https://api.bilibili.com/x/web-interface/nav", referer);
        if (nav == null || intOrZero(nav.get("code")) != 0) {
            throw new Problem("获取投稿列表签名失败，请检查网络后重试。");
        }
        Map<String, Object> navData = mapOrNull(nav.get("data"));
        Map<String, Object> wbiImg = navData == null ? null : mapOrNull(navData.get("wbi_img"));
        String imgKey = wbiKeyFromUrl(mapText(wbiImg, "img_url"));
        String subKey = wbiKeyFromUrl(mapText(wbiImg, "sub_url"));

        int ps = COLLECTION_PAGE_SIZE;
        int hardMaxPages = (int) Math.min(Integer.MAX_VALUE / 2L,
                Math.max(1L, (MAX_COLLECTION_TOTAL + ps - 1L) / ps + 2L));
        String title = "";
        long total = -1L;
        int pageCountToRead = 0;
        int pagesRead = 0;
        boolean truncated = false;
        String truncatedReason = "";
        Folder folder = new Folder();

        for (int pageNum = 1; pageNum <= hardMaxPages; pageNum++) {
            Map<String, String> params = new LinkedHashMap<>();
            params.put("keyword", "");
            params.put("mid", Long.toString(mid));
            params.put("order", "pubdate");
            params.put("order_avoided", "true");
            params.put("platform", "web");
            params.put("pn", Integer.toString(pageNum));
            params.put("ps", Integer.toString(ps));
            params.put("tid", "0");
            params.put("web_location", "333.1387");
            params.put("special_type", "");
            params.put("index", "0");
            params.put("dm_img_list", "[]");
            params.put("dm_img_str", "V2ViR0wgMS4wIChPcGVuR0wgRVMgMi4wIENocm9taXVtKQ");
            params.put("dm_cover_img_str", "QU5HTEUgKEludGVsKQ");
            long wts = nowSec.getAsLong();
            String url = "https://api.bilibili.com/x/space/wbi/arc/search?"
                    + wbiSignedQuery(params, imgKey, subKey, wts);
            Map<String, Object> data = requireApiData(getJsonMap(tx, url, referer), Kind.SPACE_UPLOADS);
            Map<String, Object> page = mapOrNull(data.get("page"));
            if (page == null) throw new Problem("投稿列表格式异常，请稍后重试。");
            long pageTotal = strictNonNegativeLong(page.get("count"), "投稿列表");
            long pageSize = strictPositiveLong(page.get("ps"), "投稿列表");
            requirePageNumber(page.get("pn"), pageNum, "投稿分页信息不一致，请稍后重试。");
            if (pageNum == 1) {
                total = pageTotal;
                ps = (int) pageSize;
                if (total == 0) throw new Problem("这个 UP 主没有可下载的投稿。");
                pageCountToRead = (int) Math.min(Integer.MAX_VALUE / 2L, (total + pageSize - 1L) / pageSize);
            } else if (pageTotal != total || pageSize != ps) {
                throw new Problem("投稿分页信息发生变化，请稍后重试。");
            }

            Map<String, Object> list = mapOrNull(data.get("list"));
            List<Object> rows = list == null ? null : listOrNull(list.get("vlist"));
            if (rows == null) throw new Problem("投稿列表格式异常，请稍后重试。");
            long expected = pageNum < pageCountToRead ? ps : total - ps * (long) (pageCountToRead - 1);
            if (rows.size() != expected) {
                throw new Problem("投稿分页数据不完整，请稍后重试。");
            }
            if (title.isEmpty()) {
                for (Object raw : rows) {
                    String author = mapText(mapOrNull(raw), "author");
                    if (author != null && !author.trim().isEmpty()) {
                        title = author.trim();
                        break;
                    }
                }
            }
            pagesRead = pageNum;
            boolean unconsumedInPage = false;
            for (int rowIdx = 0; rowIdx < rows.size(); rowIdx++) {
                if (folder.liveCount() >= cap) {
                    unconsumedInPage = true;
                    break;
                }
                Object raw = rows.get(rowIdx);
                Map<String, Object> item = mapOrNull(raw);
                if (item == null) {
                    folder.skipped++;
                    continue;
                }
                Map<String, Object> meta = mapOrNull(item.get("meta"));
                long attr = meta != null && meta.get("attribute") instanceof Number
                        ? ((Number) meta.get("attribute")).longValue() : Long.MIN_VALUE;
                if (attr == NESTED_COLLECTION_ATTRIBUTE) {
                    folder.skipped++;
                    continue;
                }
                folder.absorbUpload(item);
            }
            if (unconsumedInPage || (folder.liveCount() >= cap
                    && (pageNum < pageCountToRead || total > folder.liveCount()))) {
                truncated = true;
                truncatedReason = "已达到单次最多读取 " + cap + " 条投稿的上限";
                break;
            }
            if (pageNum >= pageCountToRead) break;
        }

        if (pagesRead < pageCountToRead) {
            truncated = true;
            truncatedReason = "投稿分页数超过读取上限";
        }
        List<ArchiveEntry> entries = folder.snapshot();
        if (entries.isEmpty()) throw new Problem("这个 UP 主没有可下载的投稿。");
        if (title.isEmpty()) title = "UP 主 " + mid;
        return new ArchiveList(title, entries, total, folder.skipped, truncated, truncatedReason);
    }

    public static long parseDurationSeconds(Object value) {
        if (value == null || value instanceof Boolean) return 0L;
        if (value instanceof Number) {
            double d = ((Number) value).doubleValue();
            return d > 0 && !Double.isNaN(d) && !Double.isInfinite(d) ? (long) d : 0L;
        }
        String text = value.toString().trim();
        if (text.isEmpty()) return 0L;
        if (text.matches("[0-9]+(?:\\.[0-9]+)?")) {
            try {
                double d = Double.parseDouble(text);
                return d > 0 ? (long) d : 0L;
            } catch (NumberFormatException ignored) {
                return 0L;
            }
        }
        String[] parts = text.split(":", -1);
        if (parts.length < 2 || parts.length > 3) return 0L;
        long total = 0L;
        for (String part : parts) {
            String p = part.trim();
            if (!p.matches("[0-9]{1,4}")) return 0L;
            try {
                int n = Integer.parseInt(p);
                total = total * 60L + n;
            } catch (NumberFormatException overflow) {
                return 0L;
            }
        }
        return total;
    }

    private static String wbiKeyFromUrl(String rawUrl) throws Problem {
        if (rawUrl == null || rawUrl.trim().isEmpty()) {
            throw new Problem("获取投稿列表签名失败，请稍后重试。");
        }
        URI uri;
        try {
            uri = URI.create(rawUrl.trim());
        } catch (IllegalArgumentException bad) {
            throw new Problem("获取投稿列表签名失败，请稍后重试。");
        }
        String host = uri.getHost() == null ? "" : uri.getHost().toLowerCase(Locale.ROOT);
        if (!"https".equalsIgnoreCase(uri.getScheme())
                || !(host.equals("hdslb.com") || host.endsWith(".hdslb.com"))) {
            throw new Problem("投稿列表签名密钥地址异常。");
        }
        String path = uri.getPath();
        String name = path == null ? "" : path.substring(path.lastIndexOf('/') + 1);
        int dot = name.lastIndexOf('.');
        String key = dot > 0 ? name.substring(0, dot) : name;
        if (!key.matches("[A-Za-z0-9]{8,64}")) {
            throw new Problem("投稿列表签名密钥格式异常。");
        }
        return key;
    }

    // ---------------------------------------------------------------------
    // Bangumi PGC episodes
    // ---------------------------------------------------------------------

    public static BangumiList fetchBangumi(Target target, Transport tx) throws IOException {
        if (target == null || target.kind != Kind.BANGUMI || tx == null) {
            throw new Problem("这不是受支持的番剧链接。");
        }
        if (target.epId > 0L) {
            return fetchBangumiSeasonOrEpisode(0L, target.epId, target.seasonId, target.canonicalUrl, tx);
        }
        if (target.seasonId > 0L) {
            return fetchBangumiSeasonOrEpisode(target.seasonId, 0L, 0L, target.canonicalUrl, tx);
        }
        if (target.mediaId > 0L) {
            return fetchBangumiByMediaId(target.mediaId, tx);
        }
        throw new Problem("番剧链接缺少有效的 season_id 或 ep_id。");
    }

    public static BangumiList fetchBangumi(BiliCollectionRoute.Route route, Transport tx)
            throws IOException {
        if (route == null || tx == null) throw new IllegalArgumentException("route/tx == null");
        if (route.type == BiliCollectionRoute.Type.BANGUMI_EP) {
            String referer = "https://www.bilibili.com/bangumi/play/ep" + route.epId;
            return fetchBangumiSeasonOrEpisode(0L, route.epId,
                    route.seasonId > 0L ? route.seasonId : 0L, referer, tx);
        }
        if (route.type == BiliCollectionRoute.Type.BANGUMI_SEASON) {
            return fetchBangumiSeasonOrEpisode(route.seasonId, 0L, 0L,
                    "https://www.bilibili.com/bangumi/play/ss" + route.seasonId, tx);
        }
        if (route.type == BiliCollectionRoute.Type.BANGUMI_MEDIA) {
            return fetchBangumiByMediaId(route.mediaId, tx);
        }
        throw new Problem("这不是受支持的番剧链接。");
    }

    private static BangumiList fetchBangumiByMediaId(long mediaId, Transport tx) throws IOException {
        if (mediaId <= 0L) throw new Problem("番剧 media_id 无效。");
        String mediaUrl = "https://www.bilibili.com/bangumi/media/md" + mediaId;
        String html = getTextChecked(tx, mediaUrl, "https://www.bilibili.com/");
        String json = extractObjectJson(html, "window.__INITIAL_STATE__");
        if (json == null) {
            throw new Problem("无法读取番剧页面信息，请稍后重试。");
        }
        Map<String, Object> state;
        try {
            state = mapOrNull(parseJson(json));
        } catch (Problem bad) {
            throw new Problem("无法解析番剧页面数据，请稍后重试。", bad);
        }
        Map<String, Object> mediaInfo = state == null ? null : mapOrNull(state.get("mediaInfo"));
        long seasonId = mediaInfo == null ? 0L : positiveAid(mediaInfo.get("season_id"));
        if (seasonId <= 0L) {
            throw new Problem("番剧页面未提供 season_id，请改用 ss 或 ep 链接。");
        }
        return fetchBangumiSeasonOrEpisode(seasonId, 0L, 0L, mediaUrl, tx);
    }

    private static BangumiList fetchBangumiSeasonOrEpisode(long seasonId, long epId,
                                                           long hintSeasonId, String referer,
                                                           Transport tx) throws IOException {
        String endpoint = "https://api.bilibili.com/pgc/view/web/season";
        String url = epId > 0L ? endpoint + "?ep_id=" + epId : endpoint + "?season_id=" + seasonId;
        String body = getTextChecked(tx, url, referer);
        Map<String, Object> root;
        try {
            root = mapOrNull(parseJson(body));
        } catch (Problem bad) {
            throw new Problem("番剧信息返回内容无法识别，请稍后重试。", bad);
        }
        if (root == null) throw new Problem("番剧信息返回内容无法识别，请稍后重试。");
        long code = longValue(root.get("code"), -1L);
        Map<String, Object> result = mapOrNull(root.get("result"));
        if (result == null) {
            Map<String, Object> data = mapOrNull(root.get("data"));
            result = data == null ? null : mapOrNull(data.get("result"));
            if (code == -1L && data != null) code = longValue(data.get("code"), -1L);
        }
        if (code != 0L || result == null) {
            if (code == -404L) throw new Problem("没有找到这部番剧，请检查链接。");
            if (code == -10403L) throw new Problem("这部番剧当前需要大会员或地区权限才能查看。");
            throw new Problem("无法读取这部番剧的剧集信息，请稍后重试。");
        }

        long actualSeasonId = positiveAid(result.get("season_id"));
        if (actualSeasonId <= 0L) actualSeasonId = seasonId > 0L ? seasonId : hintSeasonId;
        if (seasonId > 0L && actualSeasonId > 0L && actualSeasonId != seasonId) {
            throw new Problem("番剧信息与链接不一致，请重新识别。");
        }
        String title = cleanTitle(mapText(result, "title"), "番剧 " + actualSeasonId);
        List<Object> episodes = listOrNull(result.get("episodes"));
        if (episodes == null) throw new Problem("番剧集数列表为空或格式异常。");

        List<BangumiEp> out = new ArrayList<>();
        Set<String> seenBvCid = new HashSet<>();
        Set<Long> seenEpId = new HashSet<>();
        int skipped = 0;
        boolean targetFound = epId <= 0L;
        for (Object raw : episodes) {
            Map<String, Object> ep = mapOrNull(raw);
            if (ep == null) {
                skipped++;
                continue;
            }
            long thisEpId = positiveAid(ep.get("id"));
            if (epId > 0L && thisEpId == epId) targetFound = true;
            String badge = mapText(ep, "badge");
            String badgeLower = badge == null ? "" : badge.toLowerCase(Locale.ROOT);
            long epStatus = longValue(ep.get("ep_status"), 0L);
            boolean nonMain = badge != null && (badge.contains("预告") || badge.contains("PV")
                    || badge.contains("特典") || badge.contains("花絮") || badgeLower.contains("preview")
                    || badgeLower.contains("trailer"));
            String bv = cleanBvid(ep.get("bvid"));
            long cid = positiveAid(ep.get("cid"));
            if (nonMain || epStatus < 0L || bv == null) {
                skipped++;
                continue;
            }
            String longTitle = cleanText(mapText(ep, "long_title"));
            String shortTitle = cleanText(mapText(ep, "title"));
            String epTitle;
            if (!shortTitle.isEmpty() && !longTitle.isEmpty() && !shortTitle.equals(longTitle)) {
                epTitle = shortTitle + " " + longTitle;
            } else if (!longTitle.isEmpty()) {
                epTitle = longTitle;
            } else {
                epTitle = shortTitle.isEmpty() ? "第 " + out.size() + 1 + " 集" : shortTitle;
            }
            long durationMs = longValue(ep.get("duration"), 0L);
            long durationSec = durationMs > 0L ? (durationMs + 999L) / 1000L
                    : parseDurationSeconds(ep.get("length"));
            int pageInBvid = (int) longValue(ep.get("page_in_bvid"), longValue(ep.get("page"), 1L));
            long aid = positiveAid(ep.get("aid"));
            BangumiEp item = new BangumiEp(bv, cid, thisEpId, epTitle, durationSec, pageInBvid, aid);
            String key = bv + ":" + cid;
            if (!seenBvCid.add(key)) continue;
            if (thisEpId > 0L && !seenEpId.add(thisEpId)) continue;
            out.add(item);
        }

        if (epId > 0L && !targetFound) {
            throw new Problem("该番剧单集不在剧集列表中，请检查 ep 链接。");
        }
        if (epId > 0L) {
            List<BangumiEp> selected = new ArrayList<>();
            for (BangumiEp item : out) {
                if (item.epId == epId) selected.add(item);
            }
            if (selected.isEmpty()) {
                throw new Problem("该番剧单集暂时无法公开解析（可能是预告或受限制内容）。");
            }
            return new BangumiList(title, selected, skipped, actualSeasonId, epId);
        }
        if (out.isEmpty()) throw new Problem("这部番剧没有可解析的正片剧集。");
        return new BangumiList(title, out, skipped, actualSeasonId, 0L);
    }

    /** Parse ep/ss/md from a raw link; b23.tv must be expanded first. */
    public static BangumiList fetchBangumi(String rawUrl, Transport tx) throws IOException {
        Target target = parseTarget(rawUrl);
        if (target == null) throw new Problem("这不是受支持的番剧链接。");
        return fetchBangumi(target, tx);
    }

    // ---------------------------------------------------------------------
    // Shared merging model (matches Windows identity-conflict semantics)
    // ---------------------------------------------------------------------

    private static final class Candidate {
        final String bvid;
        final long aid;
        final String title;
        final String cover;
        final long durationSec;
        final long mid;

        Candidate(String bvid, long aid, String title, String cover, long durationSec, long mid) {
            this.bvid = bvid;
            this.aid = aid;
            this.title = title;
            this.cover = cover;
            this.durationSec = durationSec;
            this.mid = mid;
        }

        String key() { return bvid != null ? "bv:" + bvid : "aid:" + aid; }
    }

    private static final class MutableEntry {
        String bvid;
        long aid;
        final String title;
        final String cover;
        final long durationSec;
        final long mid;
        final int order;
        final List<String> aliases = new ArrayList<>();
        boolean alive = true;

        MutableEntry(Candidate c, int order) {
            this.bvid = c.bvid;
            this.aid = c.aid > 0L ? c.aid : 0L;
            this.title = c.title;
            this.cover = c.cover;
            this.durationSec = c.durationSec;
            this.mid = c.mid;
            this.order = order;
            this.aliases.add(c.key());
        }

        ArchiveEntry toPublic() {
            String id = bvid != null ? bvid : "av" + aid;
            return new ArchiveEntry(id, aid, title, cover, durationSec, mid);
        }
    }

    private static final class Folder {
        final List<MutableEntry> entries = new ArrayList<>();
        final Map<String, MutableEntry> byAlias = new HashMap<>();
        final Map<Long, MutableEntry> byAid = new HashMap<>();
        int skipped;

        long liveCount() {
            long count = 0L;
            for (MutableEntry e : entries) if (e.alive) count++;
            return count;
        }

        List<ArchiveEntry> snapshot() {
            List<ArchiveEntry> out = new ArrayList<>();
            for (MutableEntry e : entries) if (e.alive) out.add(e.toPublic());
            return out;
        }

        void absorbArchive(Map<String, Object> raw, String label) throws Problem {
            if (raw == null) {
                skipped++;
                return;
            }
            Candidate c = candidateFrom(raw, false, "pic", "duration");
            if (c == null) {
                skipped++;
                return;
            }
            fold(c, label);
        }

        void absorbFavorite(Map<String, Object> raw) throws Problem {
            if (!isUsableFavorite(raw)) {
                skipped++;
                return;
            }
            String cover = mapText(raw, "cover");
            Candidate c = candidateFrom(raw, true, "cover", "duration");
            if (c == null) {
                skipped++;
                return;
            }
            fold(c, "收藏夹");
        }

        void absorbUpload(Map<String, Object> raw) throws Problem {
            Candidate c = candidateFrom(raw, true, "pic", "length");
            if (c == null) {
                skipped++;
                return;
            }
            fold(c, "投稿");
        }

        private void fold(Candidate item, String label) throws Problem {
            MutableEntry same = byAlias.get(item.key());
            if (same != null) {
                learnAid(same, item.aid, label);
                return;
            }
            MutableEntry other = item.aid > 0L ? byAid.get(item.aid) : null;
            if (other != null) {
                if (item.bvid == null) return;
                if (other.bvid != null) throw conflict(label);
                byAlias.put(item.key(), other);
                other.aliases.add(item.key());
                other.bvid = item.bvid;
                byAid.put(item.aid, other);
                return;
            }
            MutableEntry state = new MutableEntry(item, entries.size());
            entries.add(state);
            byAlias.put(item.key(), state);
            if (item.aid > 0L) byAid.put(item.aid, state);
        }

        private void learnAid(MutableEntry same, long newAid, String label) throws Problem {
            if (newAid <= 0L) return;
            if (same.aid > 0L) {
                if (same.aid != newAid) throw conflict(label);
                return;
            }
            same.aid = newAid;
            MutableEntry other = byAid.get(newAid);
            if (other == null || other == same) {
                byAid.put(newAid, same);
                return;
            }
            MutableEntry keeper = same.order <= other.order ? same : other;
            MutableEntry dropped = keeper == same ? other : same;
            if (keeper.bvid != null && dropped.bvid != null
                    && !keeper.bvid.equals(dropped.bvid)) {
                throw conflict(label);
            }
            if (dropped.bvid != null && keeper.bvid == null) keeper.bvid = dropped.bvid;
            for (String alias : dropped.aliases) byAlias.put(alias, keeper);
            keeper.aliases.addAll(dropped.aliases);
            keeper.aid = newAid;
            dropped.alive = false;
            byAid.put(newAid, keeper);
        }

        private Problem conflict(String label) {
            return new Problem(label + "数据异常：投稿标识对应关系冲突，请稍后重试。");
        }
    }

    private static boolean isUsableFavorite(Map<String, Object> raw) {
        if (raw == null) return false;
        long type = longValue(raw.get("type"), Long.MIN_VALUE);
        if (type != 2L) return false;
        Object attr = raw.get("attr");
        boolean attrOk;
        if (attr == null) attrOk = true;
        else if (attr instanceof Boolean) attrOk = !(Boolean) attr;
        else if (attr instanceof Number) attrOk = ((Number) attr).longValue() == 0L;
        else attrOk = "0".equals(attr.toString().trim());
        if (!attrOk) return false;
        String title = mapText(raw, "title");
        if (title != null && title.trim().contains("已失效视频")
                && cleanBvid(raw.get("bvid")) == null && positiveAid(raw.get("id")) <= 0L) {
            return false;
        }
        return cleanBvid(raw.get("bvid")) != null || positiveAid(raw.get("id")) > 0L;
    }

    private static Candidate candidateFrom(Map<String, Object> raw, boolean avFromId,
                                           String coverKey, String durationKey) {
        if (raw == null) return null;
        String bv = cleanBvid(raw.get("bvid"));
        long aid = positiveAid(raw.get(avFromId && raw.get("aid") == null ? "id" : "aid"));
        if (aid <= 0L && avFromId) aid = positiveAid(raw.get("id"));
        if (bv == null && aid <= 0L) return null;
        String title = cleanText(mapText(raw, "title"));
        String cover = normalizeCover(mapText(raw, coverKey));
        long duration = parseDurationSeconds(raw.get(durationKey));
        if (duration <= 0L) duration = parseDurationSeconds(raw.get("duration"));
        return new Candidate(bv, aid, title, cover, duration, positiveAid(raw.get("mid")));
    }

    private static String cleanBvid(Object raw) {
        if (!(raw instanceof String)) return null;
        String text = ((String) raw).trim();
        return BV_PATTERN.matcher(text).matches() ? text : null;
    }

    private static String normalizeCover(String raw) {
        if (raw == null) return "";
        String text = raw.trim();
        if (text.startsWith("//")) text = "https:" + text;
        else if (text.startsWith("http://")) text = "https://" + text.substring(7);
        if (!text.startsWith("https://")) return "";
        try {
            URI uri = URI.create(text);
            String host = uri.getHost() == null ? "" : uri.getHost().toLowerCase(Locale.ROOT);
            if (uri.getRawUserInfo() != null) return "";
            if (uri.getPort() != -1 && uri.getPort() != 443) return "";
            if (!host.equals("hdslb.com") && !host.endsWith(".hdslb.com")) return "";
            String path = uri.getPath() == null ? "" : uri.getPath();
            int at = path.lastIndexOf('@');
            if (at > 0) path = path.substring(0, at);
            return "https://" + host + path;
        } catch (IllegalArgumentException bad) {
            return "";
        }
    }

    private static long positiveAid(Object value) {
        if (value == null || value instanceof Boolean) return 0L;
        if (value instanceof Number) {
            double d = ((Number) value).doubleValue();
            if (d > 0 && d <= Long.MAX_VALUE && d == Math.floor(d)) return (long) d;
            return 0L;
        }
        String text = value.toString().trim();
        if (text.startsWith("av") || text.startsWith("AV")) text = text.substring(2);
        if (!POSITIVE_ID.matcher(text).matches()) return 0L;
        try {
            return Long.parseLong(text);
        } catch (NumberFormatException overflow) {
            return 0L;
        }
    }

    private static long positiveOrZero(String text) {
        Long value = positiveOrNull(text);
        return value == null ? 0L : value.longValue();
    }

    private static Long positiveOrNull(String text) {
        if (text == null || !POSITIVE_ID.matcher(text.trim()).matches()) return null;
        try {
            return Long.valueOf(Long.parseLong(text.trim()));
        } catch (NumberFormatException overflow) {
            return null;
        }
    }

    private static Long singlePositiveQuery(String rawQuery, String key) {
        if (rawQuery == null) return null;
        Long found = null;
        for (String part : rawQuery.split("&", -1)) {
            int eq = part.indexOf('=');
            String k = decodeForm(eq < 0 ? part : part.substring(0, eq));
            if (!key.equals(k)) continue;
            if (found != null) return null;
            String v = decodeForm(eq < 0 ? "" : part.substring(eq + 1));
            found = positiveOrNull(v);
            if (found == null) return null;
        }
        return found;
    }

    private static Map<String, String> parseQueryMap(String rawQuery) {
        Map<String, String> out = new LinkedHashMap<>();
        if (rawQuery == null || rawQuery.isEmpty()) return out;
        for (String part : rawQuery.split("&", -1)) {
            if (part.isEmpty()) continue;
            int eq = part.indexOf('=');
            String key = decodeForm(eq < 0 ? part : part.substring(0, eq));
            String value = decodeForm(eq < 0 ? "" : part.substring(eq + 1));
            if (key != null && !out.containsKey(key)) out.put(key, value == null ? "" : value);
        }
        return out;
    }

    private static String decodeForm(String value) {
        try {
            return URLDecoder.decode(value, "UTF-8");
        } catch (Exception bad) {
            return null;
        }
    }

    private static String shortCodeOf(String path) {
        if (path == null || !path.startsWith("/")) return null;
        String tail = path.substring(1);
        if (tail.endsWith("/")) tail = tail.substring(0, tail.length() - 1);
        if (tail.isEmpty() || tail.length() > 256) return null;
        return tail.matches("[A-Za-z0-9_/-]{1,256}") ? tail : null;
    }

    private static String cleanText(String text) {
        return text == null ? "" : text.trim().replaceAll("[\\r\\n\\t]+", " ");
    }

    private static String cleanTitle(String text, String fallback) {
        String clean = cleanText(text);
        if (clean.length() > 120) clean = clean.substring(0, 120);
        return clean.isEmpty() ? fallback : clean;
    }

    private static Map<String, Object> mapOrNull(Object value) {
        if (!(value instanceof Map)) return null;
        @SuppressWarnings("unchecked")
        Map<String, Object> cast = (Map<String, Object>) value;
        return cast;
    }

    private static List<Object> listOrNull(Object value) {
        if (!(value instanceof List)) return null;
        @SuppressWarnings("unchecked")
        List<Object> cast = (List<Object>) value;
        return cast;
    }

    private static String mapText(Map<String, Object> map, String key) {
        if (map == null) return null;
        Object value = map.get(key);
        return value instanceof String ? (String) value : null;
    }

    private static long intOrZero(Object value) {
        return longValue(value, 0L);
    }

    private static long longValue(Object value, long fallback) {
        if (value == null || value instanceof Boolean) return fallback;
        if (value instanceof Number) {
            double d = ((Number) value).doubleValue();
            if (Double.isNaN(d) || Double.isInfinite(d)) return fallback;
            return (long) d;
        }
        String text = value.toString().trim();
        try {
            return Long.parseLong(text);
        } catch (NumberFormatException ignored) {
            return fallback;
        }
    }

    private static long strictNonNegativeLong(Object value, String label) throws Problem {
        if (value instanceof Boolean || value == null) {
            throw new Problem(label + "格式异常，请稍后重试。");
        }
        long v;
        if (value instanceof Number) {
            double d = ((Number) value).doubleValue();
            if (Double.isNaN(d) || Double.isInfinite(d) || d != Math.floor(d)) {
                throw new Problem(label + "格式异常，请稍后重试。");
            }
            v = ((Number) value).longValue();
        } else if (value instanceof String && ((String) value).trim().matches("-?[0-9]{1,18}")) {
            try {
                v = Long.parseLong(((String) value).trim());
            } catch (NumberFormatException bad) {
                throw new Problem(label + "格式异常，请稍后重试。");
            }
        } else {
            throw new Problem(label + "格式异常，请稍后重试。");
        }
        if (v < 0L) throw new Problem(label + "格式异常，请稍后重试。");
        return v;
    }

    private static long strictPositiveLong(Object value, String label) throws Problem {
        long v = strictNonNegativeLong(value, label);
        if (v <= 0L || v > Integer.MAX_VALUE) throw new Problem(label + "格式异常，请稍后重试。");
        return v;
    }

    private static void requirePageNumber(Object value, int requested, String message) throws Problem {
        if (value == null) return;
        long v = longValue(value, Long.MIN_VALUE);
        if (v != requested) throw new Problem(message);
    }

    private static PageMeta readCollectionPageMeta(Map<String, Object> data, int requested, String label)
            throws Problem {
        Map<String, Object> page = mapOrNull(data.get("page"));
        if (page == null) throw new Problem(label + "列表格式异常，请稍后重试。");
        long total = strictNonNegativeLong(page.get("total"), label + "列表");
        long size = strictPositiveLong(page.get("page_size"), label + "列表");
        requirePageNumber(page.get("page_num"), requested, label + "分页信息不一致，请稍后重试。");
        PageMeta meta = new PageMeta();
        meta.total = total;
        meta.pageSize = size;
        return meta;
    }

    private static final class PageMeta {
        long total;
        long pageSize;
    }

    private static String getTextChecked(Transport tx, String url, String referer) throws IOException {
        if (tx == null) throw new IllegalArgumentException("tx == null");
        String body;
        try {
            body = tx.get(url, referer);
        } catch (Problem p) {
            throw p;
        } catch (IOException failure) {
            throw new Problem("读取 B 站列表失败，请检查网络后重试。", failure);
        } catch (RuntimeException failure) {
            throw new Problem("读取 B 站列表失败，请稍后重试。", failure);
        }
        if (body == null || body.trim().isEmpty()) throw new Problem("B 站接口返回内容为空。");
        if (body.length() > MAX_BODY_BYTES) throw new Problem("B 站返回内容过大，已中止读取。");
        return body;
    }

    private static Map<String, Object> getJsonMap(Transport tx, String url, String referer)
            throws IOException {
        String body = getTextChecked(tx, url, referer);
        Object parsed;
        try {
            parsed = parseJson(body);
        } catch (Problem bad) {
            throw new Problem("B 站接口返回内容无法识别，请稍后重试。", bad);
        }
        Map<String, Object> map = mapOrNull(parsed);
        if (map == null) throw new Problem("B 站接口返回内容格式异常，请稍后重试。");
        return map;
    }

    private static Map<String, Object> requireApiData(Map<String, Object> root, Kind kind)
            throws Problem {
        long code = longValue(root.get("code"), Long.MIN_VALUE);
        if (code != 0L) {
            if (kind == Kind.COLLECTION) {
                if (code == -404L) throw new Problem("没有找到这个合集，请检查链接。");
                if (code == -403L || code == 62002L) {
                    throw new Problem("这个合集当前不可访问，请稍后重试。");
                }
                throw new Problem("无法读取这个合集的投稿列表，请检查链接后重试。");
            }
            if (kind == Kind.SERIES) {
                if (code == -404L) throw new Problem("没有找到这个系列，请检查链接。");
                throw new Problem("无法读取这个系列的投稿列表，请稍后重试。");
            }
            if (code == -404L) throw new Problem("没有找到这个 UP 主，请检查链接。");
            if (code == -101L) throw new Problem("这个 UP 主空间需要登录后才能访问。");
            if (code == -352L || code == -412L) {
                throw new Problem("站点暂时限制了访问，请稍后重试。");
            }
            throw new Problem("无法读取这个 UP 主的投稿列表，请稍后重试。");
        }
        Map<String, Object> data = mapOrNull(root.get("data"));
        if (data == null) throw new Problem("B 站接口返回数据为空，请稍后重试。");
        return data;
    }

    private static Map<String, Object> requireFavoritesData(Map<String, Object> root)
            throws Problem {
        long code = longValue(root.get("code"), Long.MIN_VALUE);
        if (code != 0L) {
            if (code == -403L || code == -101L) {
                throw new Problem("这个收藏夹是私密的，只有创建者登录后才能查看。");
            }
            if (code == -404L) throw new Problem("没有找到这个收藏夹，请检查链接。");
            if (code == -352L || code == -412L) throw new Problem("站点暂时限制了访问，请稍后重试。");
            throw new Problem("无法读取这个收藏夹的投稿列表，请检查链接后重试。");
        }
        Map<String, Object> data = mapOrNull(root.get("data"));
        if (data == null) throw new Problem("收藏夹接口返回数据为空，请稍后重试。");
        return data;
    }

    // ---------------------------------------------------------------------
    // Pure-JDK bounded JSON parser and balanced-object extractor
    // ---------------------------------------------------------------------

    /**
     * Extracts the first balanced JSON object starting after {@code marker}
     * (for example {@code window.__INITIAL_STATE__}). String literals and
     * escape sequences such as \" and \\u007d are tracked correctly.
     * Returns null when the marker or object is absent or unbalanced.
     */
    static String extractObjectJson(String text, String marker) {
        if (text == null || marker == null || marker.isEmpty()) return null;
        if (text.length() > MAX_BODY_BYTES) return null;
        int searchFrom = 0;
        while (searchFrom <= text.length() - marker.length()) {
            int at = text.indexOf(marker, searchFrom);
            if (at < 0) return null;
            int i = at + marker.length();
            while (i < text.length() && Character.isWhitespace(text.charAt(i))) i++;
            if (i < text.length() && text.charAt(i) == '=') {
                i++;
                while (i < text.length() && Character.isWhitespace(text.charAt(i))) i++;
            }
            if (i < text.length() && text.charAt(i) == '{') {
                String balanced = scanBalancedObject(text, i);
                if (balanced != null) return balanced;
            }
            searchFrom = at + marker.length();
        }
        return null;
    }

    private static String scanBalancedObject(String text, int start) {
        int depth = 0;
        boolean inString = false;
        boolean escaped = false;
        int maxEnd = Math.min(text.length(), MAX_BODY_BYTES);
        for (int i = start; i < maxEnd; i++) {
            char c = text.charAt(i);
            if (inString) {
                if (escaped) {
                    escaped = false;
                } else if (c == '\\') {
                    escaped = true;
                } else if (c == '"') {
                    inString = false;
                }
                continue;
            }
            if (c == '"') {
                inString = true;
            } else if (c == '{') {
                depth++;
                if (depth > 64) return null;
            } else if (c == '}') {
                depth--;
                if (depth == 0) return text.substring(start, i + 1);
                if (depth < 0) return null;
            }
        }
        return null;
    }

    /** Package-visible pure JDK JSON parser (max nesting depth 64, <= 4 MiB). */
    static Object parseJson(String text) throws Problem {
        if (text == null || text.length() > MAX_BODY_BYTES) {
            throw new Problem("JSON 数据超出大小限制。");
        }
        JsonReader reader = new JsonReader(text);
        Object value = reader.readValue(0);
        reader.skipWhitespace();
        if (reader.pos != reader.text.length()) throw new Problem("JSON 尾部存在多余内容。");
        return value;
    }

    private static final class JsonReader {
        final String text;
        int pos;

        JsonReader(String text) { this.text = text; }

        void skipWhitespace() {
            while (pos < text.length()) {
                char c = text.charAt(pos);
                if (c == ' ' || c == '\n' || c == '\r' || c == '\t') pos++;
                else break;
            }
        }

        Object readValue(int depth) throws Problem {
            if (depth > 64) throw new Problem("JSON 嵌套层级过深。");
            skipWhitespace();
            if (pos >= text.length()) throw new Problem("JSON 意外结束。");
            char c = text.charAt(pos);
            if (c == '{') return readObject(depth + 1);
            if (c == '[') return readArray(depth + 1);
            if (c == '"') return readString();
            if (text.startsWith("true", pos)) {
                pos += 4;
                return Boolean.TRUE;
            }
            if (text.startsWith("false", pos)) {
                pos += 5;
                return Boolean.FALSE;
            }
            if (text.startsWith("null", pos)) {
                pos += 4;
                return null;
            }
            return readNumber();
        }

        private Map<String, Object> readObject(int depth) throws Problem {
            Map<String, Object> out = new LinkedHashMap<>();
            pos++;
            skipWhitespace();
            if (pos < text.length() && text.charAt(pos) == '}') {
                pos++;
                return out;
            }
            while (true) {
                skipWhitespace();
                if (pos >= text.length() || text.charAt(pos) != '"') {
                    throw new Problem("JSON 对象缺少字符串键。");
                }
                String key = readString();
                skipWhitespace();
                if (pos >= text.length() || text.charAt(pos) != ':') {
                    throw new Problem("JSON 对象缺少冒号。");
                }
                pos++;
                out.put(key, readValue(depth));
                skipWhitespace();
                if (pos >= text.length()) throw new Problem("JSON 对象未闭合。");
                char next = text.charAt(pos++);
                if (next == '}') return out;
                if (next != ',') throw new Problem("JSON 对象分隔符异常。");
            }
        }

        private List<Object> readArray(int depth) throws Problem {
            List<Object> out = new ArrayList<>();
            pos++;
            skipWhitespace();
            if (pos < text.length() && text.charAt(pos) == ']') {
                pos++;
                return out;
            }
            while (true) {
                out.add(readValue(depth));
                skipWhitespace();
                if (pos >= text.length()) throw new Problem("JSON 数组未闭合。");
                char next = text.charAt(pos++);
                if (next == ']') return out;
                if (next != ',') throw new Problem("JSON 数组分隔符异常。");
            }
        }

        private String readString() throws Problem {
            pos++;
            StringBuilder out = new StringBuilder();
            while (pos < text.length()) {
                char c = text.charAt(pos++);
                if (c == '"') return out.toString();
                if (c < 0x20) throw new Problem("JSON 字符串含未转义控制字符。");
                if (c != '\\') {
                    out.append(c);
                    continue;
                }
                if (pos >= text.length()) throw new Problem("JSON 转义不完整。");
                char esc = text.charAt(pos++);
                switch (esc) {
                    case '"': out.append('"'); break;
                    case '\\': out.append('\\'); break;
                    case '/': out.append('/'); break;
                    case 'b': out.append('\b'); break;
                    case 'f': out.append('\f'); break;
                    case 'n': out.append('\n'); break;
                    case 'r': out.append('\r'); break;
                    case 't': out.append('\t'); break;
                    case 'u':
                        if (pos + 4 > text.length()) throw new Problem("JSON unicode 转义不完整。");
                        String hex = text.substring(pos, pos + 4);
                        if (!hex.matches("[0-9a-fA-F]{4}")) throw new Problem("JSON unicode 转义无效。");
                        out.append((char) Integer.parseInt(hex, 16));
                        pos += 4;
                        break;
                    default:
                        throw new Problem("JSON 转义字符无效。");
                }
            }
            throw new Problem("JSON 字符串未闭合。");
        }

        private Number readNumber() throws Problem {
            int start = pos;
            if (pos < text.length() && text.charAt(pos) == '-') pos++;
            while (pos < text.length() && text.charAt(pos) >= '0' && text.charAt(pos) <= '9') pos++;
            boolean decimal = false;
            if (pos < text.length() && text.charAt(pos) == '.') {
                decimal = true;
                pos++;
                while (pos < text.length() && text.charAt(pos) >= '0' && text.charAt(pos) <= '9') pos++;
            }
            if (pos < text.length() && (text.charAt(pos) == 'e' || text.charAt(pos) == 'E')) {
                decimal = true;
                pos++;
                if (pos < text.length() && (text.charAt(pos) == '+' || text.charAt(pos) == '-')) pos++;
                while (pos < text.length() && text.charAt(pos) >= '0' && text.charAt(pos) <= '9') pos++;
            }
            String token = text.substring(start, pos);
            if (!token.matches("-?[0-9]+(?:\\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")
                    || token.startsWith("0") && token.length() > 1 && Character.isDigit(token.charAt(1))) {
                throw new Problem("JSON 数值格式无效。");
            }
            try {
                if (!decimal) return Long.valueOf(Long.parseLong(token));
                double d = Double.parseDouble(token);
                if (Double.isInfinite(d) || Double.isNaN(d)) throw new Problem("JSON 数值超出范围。");
                return Double.valueOf(d);
            } catch (NumberFormatException overflow) {
                try {
                    double d = Double.parseDouble(token);
                    if (Double.isInfinite(d) || Double.isNaN(d)) throw new Problem("JSON 数值超出范围。");
                    return Double.valueOf(d);
                } catch (NumberFormatException again) {
                    throw new Problem("JSON 数值无效。");
                }
            }
        }
    }
}
