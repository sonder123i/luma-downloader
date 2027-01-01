package app.link.mobile;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.URI;
import java.net.URL;
import java.net.UnknownHostException;
import java.nio.charset.Charset;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.function.BooleanSupplier;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import app.link.mobile.CnMediaModels.CnMediaError;
import app.link.mobile.CnMediaModels.CnMediaError.Code;
import app.link.mobile.CnMediaModels.MediaKind;
import app.link.mobile.CnMediaModels.Site;

/**
 * Controlled HTTP/URL guard for Douyin, Xiaohongshu and Kuaishou.
 * Separates page-host and media-CDN allow-lists per platform, validates every
 * redirect hop, blocks private/loopback hosts, enforces body/timeout/redirect
 * bounds, and exposes a Transport interface so offline JVM tests can inject
 * deterministic responses without relaxing any production check.
 */
public final class CnMediaGuard {
    private CnMediaGuard() {}

    public static final String MOBILE_UA =
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
                    + "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1";
    public static final String DESKTOP_UA =
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    + "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36";

    private static final Pattern HOST_LABEL =
            Pattern.compile("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?");
    private static final Pattern CHARSET_RE =
            Pattern.compile("(?i)charset\\s*=\\s*\"?([A-Za-z0-9_.-]+)\"?");
    private static final Pattern ILLEGAL_FILE_CHARS =
            Pattern.compile("[\\\\/:*?\"<>|\\p{Cntrl}]+");
    private static final Pattern URL_LIKE_IN_TITLE =
            Pattern.compile("(?i)https?://|(?:token|signature|vkey|cookie)=");

    public static final Set<String> DOUYIN_SHORT_HOSTS = setOf("v.douyin.com");
    public static final Set<String> KUAISHOU_SHORT_HOSTS = setOf("v.kuaishou.com");
    public static final Set<String> XHS_SHORT_HOSTS = setOf(
            "xhslink.com", "www.xhslink.com", "xhslink.cn", "www.xhslink.cn");

    public static final Set<String> DOUYIN_PAGE_HOSTS = setOf(
            "v.douyin.com", "douyin.com", "www.douyin.com", "m.douyin.com",
            "iesdouyin.com", "www.iesdouyin.com");
    public static final Set<String> DOUYIN_WORK_HOSTS = setOf(
            "douyin.com", "www.douyin.com", "m.douyin.com",
            "iesdouyin.com", "www.iesdouyin.com");
    public static final List<String> DOUYIN_MEDIA_DOMAINS =
            Arrays.asList("byteimg.com", "douyinpic.com", "douyinvod.com", "365yg.com");
    public static final Set<String> DOUYIN_REDIRECT_MEDIA_HOSTS = setOf("aweme.snssdk.com");

    public static final Set<String> XHS_PAGE_HOSTS = setOf(
            "xhslink.com", "www.xhslink.com", "xhslink.cn", "www.xhslink.cn",
            "xiaohongshu.com", "www.xiaohongshu.com", "m.xiaohongshu.com");
    public static final Set<String> XHS_WORK_HOSTS = setOf(
            "xiaohongshu.com", "www.xiaohongshu.com", "m.xiaohongshu.com");
    public static final List<String> XHS_MEDIA_DOMAINS = Collections.singletonList("xhscdn.com");
    public static final Set<String> XHS_MEDIA_EXACT = setOf("ci.xiaohongshu.com");

    public static final Set<String> KUAISHOU_PAGE_HOSTS = setOf(
            "v.kuaishou.com", "kuaishou.com", "www.kuaishou.com",
            "m.gifshow.com", "c.kuaishou.com", "v.m.kuaishou.com",
            "v.m.chenzhongtech.com");
    public static final Set<String> KUAISHOU_VIDEO_HOSTS = setOf("kuaishou.com", "www.kuaishou.com");
    public static final Set<String> KUAISHOU_PHOTO_HOSTS = setOf(
            "m.gifshow.com", "c.kuaishou.com", "v.m.kuaishou.com", "v.m.chenzhongtech.com");
    public static final List<String> KUAISHOU_MEDIA_DOMAINS =
            Arrays.asList("yximgs.com", "kwimgs.com", "kwai.net", "kwaicdn.com");

    private static final Map<String, String> MIME_EXT = buildMimeExt();

    private static Map<String, String> buildMimeExt() {
        Map<String, String> m = new HashMap<>();
        m.put("avif", ".avif");
        m.put("gif", ".gif");
        m.put("heic", ".heic");
        m.put("jpeg", ".jpg");
        m.put("jpg", ".jpg");
        m.put("m4a", ".m4a");
        m.put("mov", ".mov");
        m.put("mp3", ".mp3");
        m.put("mp4", ".mp4");
        m.put("mpeg", ".mp3");
        m.put("oga", ".oga");
        m.put("ogg", ".ogg");
        m.put("opus", ".opus");
        m.put("png", ".png");
        m.put("quicktime", ".mov");
        m.put("wav", ".wav");
        m.put("webm", ".webm");
        m.put("webp", ".webp");
        m.put("x-m4v", ".m4v");
        return Collections.unmodifiableMap(m);
    }

    private static Set<String> setOf(String... items) {
        return Collections.unmodifiableSet(new HashSet<>(Arrays.asList(items)));
    }

    /** Injectable HTTP transport so unit tests stay 100% offline. */
    public interface Response extends AutoCloseable {
        int status();
        String header(String name);
        long contentLength();
        InputStream body();
        @Override void close();
    }

    public interface Transport {
        Response open(String url, Map<String, String> headers, BooleanSupplier cancelled)
                throws IOException;
    }

    /** Default production transport: no auto-redirects, strict timeouts, cancel disconnects. */
    public static final Transport HTTP = new Transport() {
        @Override public Response open(String url, Map<String, String> headers,
                                       BooleanSupplier cancelled) throws IOException {
            if (cancelled != null && cancelled.getAsBoolean()) {
                throw new IOException("cancelled");
            }
            URI uri = parseSafeUri(url);
            if (uri == null || !"https".equalsIgnoreCase(uri.getScheme())) {
                throw new IOException("blocked url");
            }
            if (isBlockedHostLiteral(uri.getHost())) {
                throw new IOException("blocked private host");
            }
            HttpURLConnection conn = (HttpURLConnection) new URL(url).openConnection();
            conn.setConnectTimeout(10_000);
            conn.setReadTimeout(15_000);
            conn.setUseCaches(false);
            conn.setInstanceFollowRedirects(false);
            SiteAuth.attach(conn, uri);
            if (headers != null) {
                for (Map.Entry<String, String> e : headers.entrySet()) {
                    if (e.getKey() != null && e.getValue() != null) {
                        conn.setRequestProperty(e.getKey(), e.getValue());
                    }
                }
            }
            if (cancelled != null && cancelled.getAsBoolean()) {
                conn.disconnect();
                throw new IOException("cancelled");
            }
            int status = conn.getResponseCode();
            long len = conn.getContentLengthLong();
            InputStream stream;
            try {
                stream = status >= 400 ? conn.getErrorStream() : conn.getInputStream();
            } catch (IOException e) {
                stream = conn.getErrorStream();
            }
            final InputStream bodyStream = stream;
            return new Response() {
                @Override public int status() { return status; }
                @Override public String header(String name) {
                    return conn.getHeaderField(name);
                }
                @Override public long contentLength() { return len; }
                @Override public InputStream body() { return bodyStream; }
                @Override public void close() {
                    if (bodyStream != null) {
                        try { bodyStream.close(); } catch (IOException ignored) {}
                    }
                    conn.disconnect();
                }
            };
        }
    };

    /**
     * Parses a URL string strictly: rejects control chars, whitespace, backslash,
     * userinfo, malformed trailing colon port, and non-default port.
     */
    public static URI parseSafeUri(String raw) {
        if (raw == null) return null;
        String text = raw.trim();
        if (text.isEmpty() || text.length() > 4096) return null;
        for (int i = 0; i < text.length(); i++) {
            char c = text.charAt(i);
            if (c <= 0x20 || c >= 0x7F || c == '\\') return null;
        }
        URI uri;
        try {
            uri = URI.create(text);
        } catch (IllegalArgumentException e) {
            return null;
        }
        String scheme = uri.getScheme();
        String host = uri.getHost();
        if (scheme == null || host == null || host.isEmpty()) return null;
        String ls = scheme.toLowerCase(Locale.ROOT);
        if (!"https".equals(ls) && !"http".equals(ls)) return null;
        if (uri.getRawUserInfo() != null) return null;
        String auth = uri.getRawAuthority();
        if (auth == null || auth.endsWith(":")) return null;
        int port = uri.getPort();
        int expectedPort = "https".equals(ls) ? 443 : 80;
        if (port != -1 && port != expectedPort) return null;
        return uri;
    }

    /** True if host is a valid ASCII DNS name without empty labels. */
    public static boolean isValidHostname(String host) {
        if (host == null || host.isEmpty() || host.length() > 253) return false;
        if (host.startsWith(".") || host.endsWith(".") || host.contains("..")) return false;
        String lower = host.toLowerCase(Locale.ROOT);
        String[] labels = lower.split("\\.", -1);
        for (String label : labels) {
            if (!HOST_LABEL.matcher(label).matches()) return false;
        }
        return true;
    }

    /** Rejects localhost, numeric/private/loopback/link-local IP literals. */
    public static boolean isBlockedHostLiteral(String host) {
        if (host == null || host.isEmpty()) return true;
        String h = host.toLowerCase(Locale.ROOT);
        if (h.startsWith("[") && h.endsWith("]")) {
            h = h.substring(1, h.length() - 1);
        }
        if ("localhost".equals(h) || h.endsWith(".localhost") || h.endsWith(".local")) {
            return true;
        }
        if (h.matches("\\d{1,3}(?:\\.\\d{1,3}){3}") || h.contains(":")) {
            try {
                InetAddress addr = InetAddress.getByName(h);
                return addr.isLoopbackAddress() || addr.isAnyLocalAddress()
                        || addr.isLinkLocalAddress() || addr.isSiteLocalAddress()
                        || addr.isMulticastAddress();
            } catch (UnknownHostException e) {
                return true;
            }
        }
        return false;
    }

    public static boolean hostMatchesDomain(String host, List<String> domains) {
        if (host == null || !isValidHostname(host)) return false;
        String lower = host.toLowerCase(Locale.ROOT);
        if (isBlockedHostLiteral(lower)) return false;
        for (String d : domains) {
            if (lower.equals(d) || lower.endsWith("." + d)) return true;
        }
        return false;
    }

    public static boolean isAllowedPageHost(Site site, String host) {
        if (site == null || host == null) return false;
        String lower = host.toLowerCase(Locale.ROOT);
        if (!isValidHostname(lower) || isBlockedHostLiteral(lower)) return false;
        switch (site) {
            case DOUYIN: return DOUYIN_PAGE_HOSTS.contains(lower);
            case XIAOHONGSHU: return XHS_PAGE_HOSTS.contains(lower);
            case KUAISHOU:
                return KUAISHOU_PAGE_HOSTS.contains(lower) || lower.endsWith(".m.chenzhongtech.com");
            default: return false;
        }
    }

    public static boolean isAllowedMediaHost(Site site, String host) {
        if (site == null || host == null) return false;
        String lower = host.toLowerCase(Locale.ROOT);
        if (!isValidHostname(lower) || isBlockedHostLiteral(lower)) return false;
        switch (site) {
            case DOUYIN:
                return DOUYIN_REDIRECT_MEDIA_HOSTS.contains(lower)
                        || hostMatchesDomain(lower, DOUYIN_MEDIA_DOMAINS);
            case XIAOHONGSHU:
                return XHS_MEDIA_EXACT.contains(lower)
                        || (lower.endsWith(".xhscdn.com")
                            && hostMatchesDomain(lower, XHS_MEDIA_DOMAINS));
            case KUAISHOU:
                return hostMatchesDomain(lower, KUAISHOU_MEDIA_DOMAINS);
            default:
                return false;
        }
    }

    /** Validates and normalizes a media URL; optionally upgrades XHS http:// xhscdn to https://. */
    public static String normalizeMediaUrl(Site site, String raw, boolean allowHttpUpgrade) {
        URI uri = parseSafeUri(raw);
        if (uri == null) return null;
        String scheme = uri.getScheme().toLowerCase(Locale.ROOT);
        if ("http".equals(scheme)) {
            if (!allowHttpUpgrade) return null;
            scheme = "https";
        } else if (!"https".equals(scheme)) {
            return null;
        }
        String host = uri.getHost().toLowerCase(Locale.ROOT);
        if (!isAllowedMediaHost(site, host)) return null;
        String path = uri.getRawPath();
        if (path == null || path.isEmpty()) path = "/";
        String query = uri.getRawQuery();
        return "https://" + host + path + (query == null || query.isEmpty() ? "" : "?" + query);
    }

    public static String declaredMime(String contentType) {
        if (contentType == null) return "";
        int semi = contentType.indexOf(';');
        String main = semi < 0 ? contentType : contentType.substring(0, semi);
        return main.trim().toLowerCase(Locale.ROOT);
    }

    public static boolean isHtmlType(String contentType) {
        String mime = declaredMime(contentType);
        return "text/html".equals(mime) || "application/xhtml+xml".equals(mime);
    }

    public static int parseRetryAfterSec(String headerValue) {
        if (headerValue == null) return 0;
        String s = headerValue.trim();
        if (s.matches("\\d{1,4}")) {
            try {
                return Math.min(300, Math.max(0, Integer.parseInt(s)));
            } catch (NumberFormatException ignored) {}
        }
        return 0;
    }

    public static String readBoundedText(Response resp, long limitBytes, BooleanSupplier cancelled)
            throws IOException, CnMediaError {
        String encoding = resp.header("Content-Encoding");
        if (encoding != null && !encoding.trim().isEmpty()
                && !"identity".equalsIgnoreCase(encoding.trim())) {
            throw new CnMediaError(Code.PAGE_ACCESS, "页面返回了不支持的压缩编码，已停止解析。");
        }
        InputStream in = resp.body();
        if (in == null) return "";
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buf = new byte[16384];
        long total = 0;
        int n;
        while ((n = in.read(buf)) != -1) {
            if (cancelled != null && cancelled.getAsBoolean()) {
                throw new CnMediaError(Code.CANCELLED, "已取消解析。");
            }
            total += n;
            if (total > limitBytes) {
                throw new CnMediaError(Code.NO_DATA, "返回页面过大，已停止解析。");
            }
            out.write(buf, 0, n);
        }
        Charset cs = StandardCharsets.UTF_8;
        String ct = resp.header("Content-Type");
        if (ct != null) {
            Matcher m = CHARSET_RE.matcher(ct);
            if (m.find()) {
                try {
                    cs = Charset.forName(m.group(1));
                } catch (RuntimeException ignored) {
                    cs = StandardCharsets.UTF_8;
                }
            }
        }
        return new String(out.toByteArray(), cs);
    }

    /** Clean a display title and strip control chars / URL-like leaked tokens. */
    public static String cleanTitle(String raw) {
        if (raw == null) return "";
        StringBuilder sb = new StringBuilder(raw.length());
        for (int i = 0; i < raw.length(); i++) {
            char c = raw.charAt(i);
            if (c < 0x20 || c == 0x7F) sb.append(' ');
            else sb.append(c);
        }
        String collapsed = sb.toString().replaceAll("\\s+", " ").trim();
        if (collapsed.length() > 120) collapsed = collapsed.substring(0, 120).trim();
        if (URL_LIKE_IN_TITLE.matcher(collapsed).find()) return "";
        return collapsed;
    }

    /**
     * Build a safe filename that always preserves the original ordinal even after truncation.
     * Bounds BOTH char count (<=48) and UTF-8 byte length (<=180 total) so Android MediaProvider /
     * Linux ext4 (NAME_MAX=255 bytes) never rewrites the middle of the filename with "..." and
     * breaks MediaPublication.identity() matching!
     * Example: "示例标题 图片2.jpg", "示例标题 实况2.mp4", "示例标题 背景音乐.mp3".
     */
    public static String safeFileName(String title, MediaKind kind, int ordinal, String contentType) {
        String ext = extensionFor(kind, contentType);
        String marker = kind == MediaKind.AUDIO
                ? kind.label
                : (kind == MediaKind.VIDEO ? "" : kind.label + ordinal);
        String suffix = (marker.isEmpty() ? "" : " " + marker) + ext;
        String base = ILLEGAL_FILE_CHARS.matcher(cleanTitle(title)).replaceAll(" ")
                .replaceAll("\\s+", " ").trim();
        base = base.replaceAll("^[. ]+|[. ]+$", "");
        if (base.isEmpty()) base = kind.label;
        int suffixBytes = suffix.getBytes(StandardCharsets.UTF_8).length;
        int maxBaseBytes = Math.max(24, 180 - suffixBytes);
        base = truncateUtf8Safe(base, 48, maxBaseBytes).replaceAll("[. ]+$", "");
        if (base.isEmpty()) base = kind.label;
        return base + suffix;
    }

    private static String truncateUtf8Safe(String s, int maxChars, int maxBytes) {
        StringBuilder out = new StringBuilder();
        int bytes = 0;
        int i = 0;
        while (i < s.length() && out.length() < maxChars) {
            int cp = s.codePointAt(i);
            int charCount = Character.charCount(cp);
            String chunk = s.substring(i, i + charCount);
            int chunkBytes = chunk.getBytes(StandardCharsets.UTF_8).length;
            if (bytes + chunkBytes > maxBytes) break;
            if (out.length() + charCount > maxChars) break;
            out.append(chunk);
            bytes += chunkBytes;
            i += charCount;
        }
        return out.toString();
    }

    public static String extensionFor(MediaKind kind, String contentType) {
        String mime = declaredMime(contentType);
        int slash = mime.indexOf('/');
        String sub = slash >= 0 ? mime.substring(slash + 1) : "";
        String ext = MIME_EXT.get(sub);
        if (ext == null || ext.isEmpty()) ext = kind.defaultExt;
        if (kind == MediaKind.AUDIO && ".mp4".equals(ext)) return ".m4a";
        return ext;
    }

    /** Detect real media format from magic bytes; returns null if unknown or HTML. */
    public static String sniffExt(byte[] head, int len) {
        if (head == null || len <= 0) return null;
        if (len >= 3 && (head[0] & 0xFF) == 0xFF && (head[1] & 0xFF) == 0xD8 && (head[2] & 0xFF) == 0xFF) {
            return ".jpg";
        }
        if (len >= 8 && (head[0] & 0xFF) == 0x89 && head[1] == 'P' && head[2] == 'N' && head[3] == 'G') {
            return ".png";
        }
        if (len >= 6 && head[0] == 'G' && head[1] == 'I' && head[2] == 'F' && head[3] == '8') {
            return ".gif";
        }
        if (len >= 12 && head[0] == 'R' && head[1] == 'I' && head[2] == 'F' && head[3] == 'F'
                && head[8] == 'W' && head[9] == 'E' && head[10] == 'B' && head[11] == 'P') {
            return ".webp";
        }
        if (len >= 12 && head[4] == 'f' && head[5] == 't' && head[6] == 'y' && head[7] == 'p') {
            String brand = new String(head, 8, 4, StandardCharsets.US_ASCII).toLowerCase(Locale.ROOT);
            if (brand.startsWith("avi")) return ".avif";
            if (brand.startsWith("hei") || brand.startsWith("mif") || brand.startsWith("msf")) return ".heic";
            if (brand.startsWith("m4a")) return ".m4a";
            if (brand.startsWith("qt")) return ".mov";
            return ".mp4";
        }
        if (len >= 3 && head[0] == 'I' && head[1] == 'D' && head[2] == '3') return ".mp3";
        if (len >= 2 && (head[0] & 0xFF) == 0xFF && (head[1] & 0xE0) == 0xE0) return ".mp3";
        if (len >= 4 && head[0] == 'O' && head[1] == 'g' && head[2] == 'g' && head[3] == 'S') return ".ogg";
        if (len >= 4 && head[0] == 0x1A && head[1] == 0x45 && (head[2] & 0xFF) == 0xDF && (head[3] & 0xFF) == 0xA3) {
            return ".webm";
        }
        return null;
    }

    /** True if the leading bytes look like an HTML/XML error page rather than binary media. */
    public static boolean looksLikeHtml(byte[] head, int len) {
        if (head == null || len <= 0) return false;
        int n = Math.min(len, 64);
        String s = new String(head, 0, n, StandardCharsets.US_ASCII).trim().toLowerCase(Locale.ROOT);
        return s.startsWith("<!doctype") || s.startsWith("<html") || s.startsWith("<head")
                || s.startsWith("<body") || s.startsWith("<?xml") || s.startsWith("<script");
    }

    /**
     * Shared production verifier called by BOTH TransferService.save() and CnMediaDownloader.
     * Rejects empty files, HTML/XML error pages disguised as HTTP 200 media, and mismatched
     * magic-byte families (e.g. JPEG bytes expected when MP4/HTML arrived).
     * Returns the verified extension (e.g. ".jpg", ".mp4") or null when format is ambiguous
     * but non-HTML and non-empty.
     */
    public static String verifyStagedFile(java.io.File file, String expectedMimeFamily)
            throws CnMediaError {
        if (file == null || !file.isFile() || file.length() <= 0) {
            throw new CnMediaError(Code.MEDIA_EMPTY, "媒体文件为空，无法发布。");
        }
        int headLen = (int) Math.min(64, file.length());
        byte[] head = new byte[headLen];
        try (java.io.FileInputStream in = new java.io.FileInputStream(file)) {
            int off = 0;
            while (off < headLen) {
                int r = in.read(head, off, headLen - off);
                if (r <= 0) break;
                off += r;
            }
            headLen = off;
        } catch (IOException e) {
            throw new CnMediaError(Code.MEDIA_FAILED, "无法读取已下载的媒体文件进行校验。");
        }
        return verifyHeader(head, headLen, file.length(), expectedMimeFamily);
    }

    static String verifyHeader(byte[] head, int headLen, long size, String expectedMimeFamily)
            throws CnMediaError {
        if (headLen <= 0) {
            throw new CnMediaError(Code.MEDIA_EMPTY, "媒体文件为空，无法发布。");
        }
        if (looksLikeHtml(head, headLen)) {
            throw new CnMediaError(Code.MEDIA_TYPE, "服务器返回了网页错误页，不是有效媒体，已拒绝发布。");
        }
        String realExt = sniffExt(head, headLen);
        if (".png".equals(realExt) && (headLen < 8
                || head[4] != 0x0D || head[5] != 0x0A || head[6] != 0x1A || head[7] != 0x0A)) {
            throw new CnMediaError(Code.MEDIA_TYPE, "PNG 文件头不完整，已拒绝发布。");
        }
        if (".gif".equals(realExt) && (headLen < 6
                || !((head[4] == '7' || head[4] == '9') && head[5] == 'a'))) {
            throw new CnMediaError(Code.MEDIA_TYPE, "GIF 文件头不完整，已拒绝发布。");
        }
        if (".webp".equals(realExt)) {
            long riffSize = ((head[4] & 0xFFL) | ((head[5] & 0xFFL) << 8)
                    | ((head[6] & 0xFFL) << 16) | ((head[7] & 0xFFL) << 24));
            if (headLen < 12 || riffSize <= 0) {
                throw new CnMediaError(Code.MEDIA_TYPE, "WEBP 容器长度无效，已拒绝发布。");
            }
        }
        if (".mp4".equals(realExt) || ".mov".equals(realExt) || ".m4a".equals(realExt)
                || ".heic".equals(realExt) || ".avif".equals(realExt)) {
            long boxSize = (((head[0] & 0xFFL) << 24) | ((head[1] & 0xFFL) << 16)
                    | ((head[2] & 0xFFL) << 8) | (head[3] & 0xFFL));
            if (headLen < 16 || size < 16 || (boxSize != 0 && boxSize != 1 && boxSize < 8)) {
                throw new CnMediaError(Code.MEDIA_TYPE, "媒体容器头部损坏或已截断，已拒绝发布。");
            }
        }
        if (expectedMimeFamily != null && !expectedMimeFamily.isEmpty() && realExt != null) {
            boolean ok;
            if (expectedMimeFamily.startsWith("image/")) {
                ok = ".jpg".equals(realExt) || ".png".equals(realExt) || ".gif".equals(realExt)
                        || ".webp".equals(realExt) || ".avif".equals(realExt) || ".heic".equals(realExt);
            } else if (expectedMimeFamily.startsWith("video/")) {
                ok = ".mp4".equals(realExt) || ".mov".equals(realExt) || ".webm".equals(realExt);
            } else if (expectedMimeFamily.startsWith("audio/")) {
                ok = ".mp3".equals(realExt) || ".m4a".equals(realExt) || ".ogg".equals(realExt)
                        || ".mp4".equals(realExt);
            } else {
                ok = true;
            }
            if (!ok) {
                throw new CnMediaError(Code.MEDIA_TYPE, "文件实际格式与预期媒体类型不符，已拒绝发布。");
            }
        }
        return realExt;
    }

    /** Infers expected MIME family ("image/", "video/", "audio/") from a CN media filename extension. */
    public static String expectedMimeFamilyFromName(String filename) {
        if (filename == null) return "";
        int dot = filename.lastIndexOf('.');
        if (dot < 0) return "";
        String ext = filename.substring(dot + 1).toLowerCase(Locale.ROOT);
        if ("jpg".equals(ext) || "jpeg".equals(ext) || "png".equals(ext) || "webp".equals(ext)
                || "gif".equals(ext) || "avif".equals(ext) || "heic".equals(ext)) return "image/";
        if ("mp4".equals(ext) || "mov".equals(ext) || "webm".equals(ext) || "m4v".equals(ext)) return "video/";
        if ("mp3".equals(ext) || "m4a".equals(ext) || "ogg".equals(ext) || "opus".equals(ext)
                || "wav".equals(ext) || "flac".equals(ext)) return "audio/";
        return "";
    }

    public static String pathExtension(String url) {
        URI uri = parseSafeUri(url);
        if (uri == null) return "";
        String path = uri.getRawPath();
        if (path == null) return "";
        int slash = path.lastIndexOf('/');
        String name = slash >= 0 ? path.substring(slash + 1) : path;
        int dot = name.lastIndexOf('.');
        if (dot <= 0 || dot == name.length() - 1) return "";
        return name.substring(dot + 1).toLowerCase(Locale.ROOT);
    }

    public static boolean hasPathExtension(String url) {
        return !pathExtension(url).isEmpty();
    }
}
