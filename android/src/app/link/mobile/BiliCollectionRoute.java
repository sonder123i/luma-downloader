package app.link.mobile;

import java.net.URI;
import java.net.URLDecoder;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Pure-JDK Bilibili share-link recognizer for video, UP season, collection,
 * medialist, bangumi PGC and short links. Performs no network access and never
 * guesses a BV id from a short code. Strict exact-host whitelist rejects
 * suffix-spoofed domains, userinfo and non-default ports.
 */
public final class BiliCollectionRoute {
    private static final Set<String> ALLOWED_HOSTS = new HashSet<>(Arrays.asList(
            "www.bilibili.com", "m.bilibili.com", "bilibili.com",
            "space.bilibili.com", "b23.tv", "bili2233.cn"));
    private static final Pattern SEASON_PATH = Pattern.compile(
            "(?i)^/(?:([0-9]+)/)?lists/([0-9]+)/?$");
    private static final Pattern COLLECTION_PATH = Pattern.compile(
            "(?i)^/(?:([0-9]+)/)?channel/collectiondetail/?$");
    private static final Pattern SHORT_CODE = Pattern.compile("[A-Za-z0-9_-]{1,128}");
    private static final Pattern BV_FORM = Pattern.compile("BV[A-Za-z0-9]{10}");
    private static final Pattern AV_FORM = Pattern.compile("[aA][vV][0-9]{1,18}");

    private BiliCollectionRoute() {}

    public enum Type {
        VIDEO_BV,
        VIDEO_AV,
        USER_SEASON,
        USER_COLLECTION,
        MEDIA_LIST,
        BANGUMI_EP,
        BANGUMI_SEASON,
        BANGUMI_MEDIA,
        SHORT_LINK,
        INVALID
    }

    /** Immutable parse result; invalid routes have all IDs defaulted (-1/null) and a Chinese reason. */
    public static final class Route {
        public final Type type;
        public final String bvid;
        public final long aid;
        public final int page;
        public final boolean pageParamInvalid;
        public final long mid;
        public final long seasonId;
        public final long collectionId;
        public final long mediaListId;
        public final long mediaId;
        public final long epId;
        public final String shortCode;
        public final boolean requiresExpand;
        public final boolean insecureHttp;
        public final String reason;

        Route(Type type, String bvid, long aid, int page, boolean pageParamInvalid,
              long mid, long seasonId, long collectionId, long mediaListId, long mediaId,
              long epId, String shortCode, boolean requiresExpand, boolean insecureHttp,
              String reason) {
            this.type = type;
            this.bvid = bvid;
            this.aid = aid;
            this.page = page;
            this.pageParamInvalid = pageParamInvalid;
            this.mid = mid;
            this.seasonId = seasonId;
            this.collectionId = collectionId;
            this.mediaListId = mediaListId;
            this.mediaId = mediaId;
            this.epId = epId;
            this.shortCode = shortCode;
            this.requiresExpand = requiresExpand;
            this.insecureHttp = insecureHttp;
            this.reason = reason;
        }

        public Type type() { return type; }
        public String bvid() { return bvid; }
        public long aid() { return aid; }
        public int page() { return page; }
        public boolean pageParamInvalid() { return pageParamInvalid; }
        public long mid() { return mid; }
        public long seasonId() { return seasonId; }
        public long collectionId() { return collectionId; }
        public long mediaListId() { return mediaListId; }
        public long mediaId() { return mediaId; }
        public long epId() { return epId; }
        public String shortCode() { return shortCode; }
        public boolean requiresExpand() { return requiresExpand; }
        public boolean insecureHttp() { return insecureHttp; }
        public String reason() { return reason; }
    }

    /** Parses one raw URL/share-link string without any network access. */
    public static Route parse(String rawUrl) {
        if (rawUrl == null) return invalid("请输入 B 站链接");
        String input = rawUrl.trim();
        if (input.isEmpty()) return invalid("请输入 B 站链接");
        URI uri;
        try {
            uri = URI.create(input);
        } catch (IllegalArgumentException bad) {
            return invalid("链接格式无效或不是受支持的 B 站链接");
        }
        String scheme = uri.getScheme();
        if (scheme == null || (!"http".equalsIgnoreCase(scheme) && !"https".equalsIgnoreCase(scheme))) {
            return invalid("仅支持 http/https B 站链接");
        }
        if (uri.getRawUserInfo() != null) return invalid("链接不能包含用户信息");
        String host = uri.getHost();
        if (host == null || host.trim().isEmpty()) return invalid("链接缺少有效主机名");
        host = host.toLowerCase(Locale.ROOT);
        if (!ALLOWED_HOSTS.contains(host)) return invalid("不是受支持的 B 站域名");
        int port = uri.getPort();
        if (port == 0 || port > 65535 || port < -1) return invalid("端口不合法");
        if (port != -1 && port != 443 && !(port == 80 && "http".equalsIgnoreCase(scheme))) {
            return invalid("端口不合法");
        }
        boolean insecureHttp = "http".equalsIgnoreCase(scheme);
        String rawPath = uri.getRawPath();
        String path = rawPath == null || rawPath.isEmpty() ? "/" : rawPath;
        Query query = new Query(uri.getRawQuery());
        PageInfo pageInfo = parsePage(query);

        if ("b23.tv".equals(host) || "bili2233.cn".equals(host)) {
            String code = parseShortCode(path);
            if (code == null) return invalid("短链缺少有效 code");
            return route(Type.SHORT_LINK, null, -1L, pageInfo, -1L, -1L, -1L, -1L,
                    -1L, -1L, code, true, insecureHttp, "B 站短链，需先展开后重新解析");
        }

        String lowerPath = path.toLowerCase(Locale.ROOT);

        if (lowerPath.startsWith("/video/")) {
            String tail = path.substring("/video/".length());
            if (tail.endsWith("/")) tail = tail.substring(0, tail.length() - 1);
            if (tail.isEmpty() || tail.indexOf('/') >= 0) return invalid("视频链接格式无效");
            if (BV_FORM.matcher(tail).matches()) {
                return route(Type.VIDEO_BV, tail, -1L, pageInfo, -1L, -1L, -1L,
                        -1L, -1L, -1L, null, false, insecureHttp, "视频投稿 BV 链接");
            }
            if (AV_FORM.matcher(tail).matches()) {
                long aid = parseLongPositive(tail.substring(2));
                if (aid <= 0L) return invalid("av 号格式无效");
                return route(Type.VIDEO_AV, null, aid, pageInfo, -1L, -1L, -1L,
                        -1L, -1L, -1L, null, false, insecureHttp, "视频投稿 av 链接");
            }
            if (tail.startsWith("BV") || tail.startsWith("bv")) return invalid("BV 号格式无效");
            if (tail.length() >= 2 && (tail.charAt(0) == 'a' || tail.charAt(0) == 'A')
                    && (tail.charAt(1) == 'v' || tail.charAt(1) == 'V')) {
                return invalid("av 号格式无效");
            }
            return invalid("视频链接格式无效");
        }

        Matcher seasonPath = SEASON_PATH.matcher(path);
        if (seasonPath.matches()) {
            String midGroup = seasonPath.group(1);
            String seasonGroup = seasonPath.group(2);
            long mid = -1L;
            if (midGroup != null) {
                mid = parseLongPositive(midGroup);
                if (mid <= 0L) return invalid("mid 参数非法");
                if (query.contains("mid") && queryOptionalPositive(query, "mid") == INVALID_VALUE) {
                    return invalid("mid 参数非法");
                }
            } else {
                long queryMid = queryOptionalPositive(query, "mid");
                if (queryMid == INVALID_VALUE) return invalid("mid 参数非法");
                if (queryMid > 0L) mid = queryMid;
            }
            long seasonId = parseLongPositive(seasonGroup);
            if (seasonId <= 0L) return invalid("seasonId 参数非法");
            return route(Type.USER_SEASON, null, -1L, pageInfo, mid, seasonId,
                    -1L, -1L, -1L, -1L, null, false, insecureHttp, "UP 主合集链接");
        }
        if (lowerPath.startsWith("/lists/") || lowerPath.contains("/lists/")) {
            return invalid("UP 主合集链接格式无效");
        }

        Matcher collectionPath = COLLECTION_PATH.matcher(path);
        if (collectionPath.matches()) {
            long sid = queryRequiredPositive(query, "sid");
            if (sid <= 0L) return invalid("collection sid 参数非法");
            long mid = -1L;
            String pathMidGroup = collectionPath.group(1);
            if (pathMidGroup != null) {
                mid = parseLongPositive(pathMidGroup);
                if (mid <= 0L) return invalid("mid 参数非法");
            }
            if (query.contains("mid")) {
                long queryMid = queryOptionalPositive(query, "mid");
                if (queryMid == INVALID_VALUE) return invalid("mid 参数非法");
                if (queryMid > 0L) {
                    if (mid > 0L && mid != queryMid) return invalid("mid 参数非法");
                    mid = queryMid;
                }
            }
            return route(Type.USER_COLLECTION, null, -1L, pageInfo,
                    mid > 0L ? mid : -1L, -1L, sid, -1L, -1L, -1L,
                    null, false, insecureHttp, "UP 主收藏合集链接");
        }
        if (lowerPath.contains("/channel/collectiondetail")) {
            return invalid("收藏合集链接格式无效");
        }

        String mlTail = null;
        if (lowerPath.startsWith("/medialist/detail/")) {
            mlTail = path.substring("/medialist/detail/".length());
        } else if (lowerPath.startsWith("/medialist/play/")) {
            mlTail = path.substring("/medialist/play/".length());
        }
        if (mlTail != null) {
            if (mlTail.endsWith("/")) mlTail = mlTail.substring(0, mlTail.length() - 1);
            if (mlTail.length() > 2 && mlTail.substring(0, 2).equalsIgnoreCase("ml")
                    && mlTail.substring(2).matches("[0-9]+")) {
                long id = parseLongPositive(mlTail.substring(2));
                if (id > 0L) {
                    return route(Type.MEDIA_LIST, null, -1L, pageInfo, -1L, -1L,
                            -1L, id, -1L, -1L, null, false, insecureHttp, "收藏夹/播放列表 ml 链接");
                }
            }
            return invalid("mediaListId 格式无效");
        }
        if (query.contains("mlid")) {
            long id = queryRequiredPositive(query, "mlid");
            if (id <= 0L) return invalid("mlid 参数非法");
            return route(Type.MEDIA_LIST, null, -1L, pageInfo, -1L, -1L,
                    -1L, id, -1L, -1L, null, false, insecureHttp, "收藏夹/播放列表 mlid 链接");
        }
        if (lowerPath.startsWith("/medialist/")) return invalid("mediaList 链接格式无效");

        if (lowerPath.startsWith("/bangumi/play/")) {
            String tail = path.substring("/bangumi/play/".length());
            if (tail.endsWith("/")) tail = tail.substring(0, tail.length() - 1);
            if (tail.isEmpty() || tail.indexOf('/') >= 0) return invalid("番剧播放链接格式无效");
            if (tail.length() > 2 && tail.substring(0, 2).equalsIgnoreCase("ep")
                    && tail.substring(2).matches("[0-9]+")) {
                long epId = parseLongPositive(tail.substring(2));
                if (epId <= 0L) return invalid("ep 编号格式无效");
                long seasonId = queryOptionalPositive(query, "season_id", "seasonId");
                if (seasonId == INVALID_VALUE) return invalid("season_id 参数非法");
                return route(Type.BANGUMI_EP, null, -1L, pageInfo, -1L,
                        seasonId > 0L ? seasonId : -1L, -1L, -1L, -1L, epId,
                        null, false, insecureHttp, "番剧单集 ep 链接");
            }
            if (tail.length() > 2 && tail.substring(0, 2).equalsIgnoreCase("ss")
                    && tail.substring(2).matches("[0-9]+")) {
                long seasonId = parseLongPositive(tail.substring(2));
                if (seasonId <= 0L) return invalid("ss 编号格式无效");
                return route(Type.BANGUMI_SEASON, null, -1L, pageInfo, -1L, seasonId,
                        -1L, -1L, -1L, -1L, null, false, insecureHttp, "番剧季 ss 链接");
            }
            return invalid("番剧播放链接格式无效");
        }
        if (lowerPath.startsWith("/bangumi/media/")) {
            String tail = path.substring("/bangumi/media/".length());
            if (tail.endsWith("/")) tail = tail.substring(0, tail.length() - 1);
            if (tail.length() > 2 && tail.substring(0, 2).equalsIgnoreCase("md")
                    && tail.substring(2).matches("[0-9]+")) {
                long mediaId = parseLongPositive(tail.substring(2));
                if (mediaId <= 0L) return invalid("mediaId 格式无效");
                return route(Type.BANGUMI_MEDIA, null, -1L, pageInfo, -1L, -1L,
                        -1L, -1L, mediaId, -1L, null, false, insecureHttp,
                        "番剧 media_id 链接，md 不是 season_id，需再由接口转换");
            }
            return invalid("番剧 media 链接格式无效");
        }
        if (lowerPath.startsWith("/bangumi/")) return invalid("番剧链接格式无效");
        return invalid("无法识别该 B 站链接类型");
    }

    private static final long INVALID_VALUE = -2L;

    private static Route invalid(String reason) {
        return new Route(Type.INVALID, null, -1L, 1, false, -1L, -1L, -1L, -1L, -1L,
                -1L, null, false, false, reason);
    }

    private static Route route(Type type, String bvid, long aid, PageInfo pageInfo,
                               long mid, long seasonId, long collectionId, long mediaListId,
                               long mediaId, long epId, String shortCode,
                               boolean requiresExpand, boolean insecureHttp, String reason) {
        return new Route(type, bvid, aid, pageInfo.page, pageInfo.invalid, mid, seasonId,
                collectionId, mediaListId, mediaId, epId, shortCode, requiresExpand,
                insecureHttp, reason);
    }

    private static final class PageInfo {
        int page = 1;
        boolean invalid;
    }

    private static PageInfo parsePage(Query query) {
        PageInfo info = new PageInfo();
        List<String> values = query.all("p");
        if (values.isEmpty()) return info;
        for (String value : values) {
            long parsed = parseLongPositive(value);
            if (parsed > 0L && parsed <= Integer.MAX_VALUE) {
                info.page = (int) parsed;
                info.invalid = false;
                return info;
            }
        }
        info.page = 1;
        info.invalid = true;
        return info;
    }

    private static String parseShortCode(String path) {
        if (path == null || !path.startsWith("/")) return null;
        String tail = path.substring(1);
        if (tail.endsWith("/")) tail = tail.substring(0, tail.length() - 1);
        if (tail.isEmpty()) return null;
        String[] parts = tail.split("/", -1);
        if (parts.length == 0 || parts.length > 2) return null;
        for (String part : parts) if (part.isEmpty()) return null;
        String code = parts[parts.length - 1];
        return SHORT_CODE.matcher(code).matches() ? code : null;
    }

    private static long parseLongPositive(String value) {
        if (value == null) return -1L;
        String text = value.trim();
        if (text.isEmpty()) return -1L;
        for (int i = 0; i < text.length(); i++) {
            char c = text.charAt(i);
            if (c < '0' || c > '9') return -1L;
        }
        try {
            long parsed = Long.parseLong(text);
            return parsed > 0L ? parsed : -1L;
        } catch (NumberFormatException overflow) {
            return -1L;
        }
    }

    private static long queryRequiredPositive(Query query, String key) {
        List<String> values = query.all(key);
        if (values.isEmpty()) return -1L;
        for (String value : values) {
            long parsed = parseLongPositive(value);
            if (parsed > 0L) return parsed;
        }
        return INVALID_VALUE;
    }

    private static long queryOptionalPositive(Query query, String... keys) {
        if (keys == null) return -1L;
        for (String key : keys) {
            if (query.contains(key)) {
                long value = queryRequiredPositive(query, key);
                return value > 0L ? value : INVALID_VALUE;
            }
        }
        return -1L;
    }

    private static final class Query {
        private final Map<String, List<String>> values = new LinkedHashMap<>();

        Query(String raw) {
            if (raw == null || raw.isEmpty()) return;
            for (String part : raw.split("&", -1)) {
                if (part.isEmpty()) continue;
                int eq = part.indexOf('=');
                String rawKey = eq < 0 ? part : part.substring(0, eq);
                String rawValue = eq < 0 ? "" : part.substring(eq + 1);
                String key = decode(rawKey);
                if (key == null) continue;
                String value = decode(rawValue);
                List<String> list = values.get(key);
                if (list == null) {
                    list = new ArrayList<>();
                    values.put(key, list);
                }
                list.add(value);
            }
        }

        boolean contains(String key) {
            return values.containsKey(key);
        }

        List<String> all(String key) {
            List<String> list = values.get(key);
            return list == null ? Collections.emptyList() : list;
        }

        private static String decode(String value) {
            try {
                return URLDecoder.decode(value, "UTF-8");
            } catch (Exception invalid) {
                return null;
            }
        }
    }
}
