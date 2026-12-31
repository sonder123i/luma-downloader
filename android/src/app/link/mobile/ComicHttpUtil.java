package app.link.mobile;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.Map;
import java.util.zip.GZIPInputStream;

/**
 * Shared pure-JVM HTTPS helper for online comic source adapters.
 * Enforces HTTPS-only, per-hop host allowlists, strict size caps, CancelToken
 * tracking, and minimal isolated headers for image fetches.
 */
final class ComicHttpUtil {
    static final String USER_AGENT =
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    + "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36";
    static final long MAX_TEXT_BYTES = 8L * 1024L * 1024L;
    static final long MAX_IMAGE_BYTES = 40L * 1024L * 1024L;
    static final long MAX_IMAGE_PIXELS = 50_000_000L;

    static final class Resp {
        final int status;
        final byte[] body;
        final String contentType;
        Resp(int status, byte[] body, String contentType) {
            this.status = status;
            this.body = body;
            this.contentType = contentType;
        }
    }

    private ComicHttpUtil() {}

    static boolean hostAllowed(String host, String... rules) {
        if (host == null || rules == null || rules.length == 0) return false;
        String h = host.toLowerCase(Locale.ROOT);
        while (h.endsWith(".")) h = h.substring(0, h.length() - 1);
        if (h.isEmpty()) return false;
        for (String raw : rules) {
            if (raw == null) continue;
            String rule = raw.trim().toLowerCase(Locale.ROOT);
            while (rule.endsWith(".")) rule = rule.substring(0, rule.length() - 1);
            if (rule.isEmpty()) continue;
            if (rule.startsWith("*.")) {
                String suffix = rule.substring(1);
                String bare = rule.substring(2);
                if (h.endsWith(suffix) && !h.equals(bare)) return true;
            } else if (h.equals(rule)) {
                return true;
            }
        }
        return false;
    }

    private static int effectivePort(URI uri) {
        if (uri.getPort() >= 0) return uri.getPort();
        if ("https".equalsIgnoreCase(uri.getScheme())) return 443;
        return "http".equalsIgnoreCase(uri.getScheme()) ? 80 : -1;
    }

    static boolean sameOrigin(URI a, URI b) {
        return a.getScheme() != null && a.getScheme().equalsIgnoreCase(b.getScheme())
                && a.getHost() != null && a.getHost().equalsIgnoreCase(b.getHost())
                && effectivePort(a) == effectivePort(b);
    }

    static final class RedirectHeaders {
        String referer;
        Map<String, String> extra;

        RedirectHeaders(String referer, Map<String, String> extra) {
            this.referer = referer;
            this.extra = extra;
        }

        void follow(URI from, URI to, int status, String method, boolean image, String... hosts)
                throws IOException {
            if (sameOrigin(from, to)) return;
            if ((status == 307 || status == 308) && "POST".equalsIgnoreCase(method)) {
                throw new IOException("cross-origin POST redirect refused");
            }
            extra = null;
            // A wildcard permits connection only. Never restore stripped headers on later hops.
            if (image && "https".equalsIgnoreCase(to.getScheme()) && effectivePort(to) == 443
                    && to.getRawUserInfo() == null && hosts != null) {
                for (String host : hosts) {
                    if (host != null && host.equalsIgnoreCase(to.getHost())) return;
                }
            }
            referer = null;
        }
    }

    static Resp request(
            ComicSource.CancelToken token,
            long generation,
            String method,
            String url,
            byte[] postBody,
            boolean binary,
            String referer,
            Map<String, String> extraHeaders,
            String... allowedHosts) throws IOException {
        return request(token, generation, method, url, postBody, binary, referer, extraHeaders,
                20000, binary ? 30000 : 25000, binary ? MAX_IMAGE_BYTES : MAX_TEXT_BYTES, allowedHosts);
    }

    // A slow poster must not monopolize the small discovery pool or buffer a full comic page.
    static Resp cover(ComicSource.CancelToken token, long generation, String url, String referer,
                      String... allowedHosts) throws IOException {
        return request(token, generation, "GET", url, null, true, referer, null,
                3200, 4500, 8L * 1024 * 1024, allowedHosts);
    }

    private static Resp request(ComicSource.CancelToken token, long generation, String method,
            String url, byte[] postBody, boolean binary, String referer, Map<String, String> extraHeaders,
            int connectMs, int readMs, long cap, String... allowedHosts) throws IOException {
        String current = url;
        String curMethod = method;
        byte[] curBody = postBody;
        RedirectHeaders headers = new RedirectHeaders(referer, extraHeaders);
        for (int hop = 0; hop <= 4; hop++) {
            URI u = URI.create(current);
            if (!"https".equalsIgnoreCase(u.getScheme()) || u.getHost() == null
                    || !hostAllowed(u.getHost(), allowedHosts)) {
                throw new IOException("redirect or host outside allowlist");
            }
            if (u.getRawUserInfo() != null) {
                throw new IOException("userinfo disallowed");
            }
            HttpURLConnection conn = (HttpURLConnection) u.toURL().openConnection();
            conn.setInstanceFollowRedirects(false);
            conn.setConnectTimeout(connectMs);
            conn.setReadTimeout(readMs);
            conn.setRequestMethod(curMethod);
            referer = headers.referer;
            extraHeaders = headers.extra;
            conn.setRequestProperty("User-Agent", USER_AGENT);
            if (referer != null && !referer.isEmpty() && referer.indexOf('\r') < 0 && referer.indexOf('\n') < 0) {
                conn.setRequestProperty("Referer", referer);
            }
            if (binary) {
                conn.setRequestProperty("Accept", "image/webp,image/png,image/jpeg,image/*,*/*;q=0.8");
            } else {
                conn.setRequestProperty("Accept", "application/json,text/html,text/plain;q=0.9,*/*;q=0.1");
                conn.setRequestProperty("Accept-Language", "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7");
                conn.setRequestProperty("Accept-Encoding", "gzip");
                if (extraHeaders != null) {
                    for (Map.Entry<String, String> e : extraHeaders.entrySet()) {
                        String k = e.getKey(), v = e.getValue();
                        if (k != null && v != null && k.indexOf('\r') < 0 && k.indexOf('\n') < 0
                                && v.indexOf('\r') < 0 && v.indexOf('\n') < 0) {
                            conn.setRequestProperty(k, v);
                        }
                    }
                }
            }
            try {
                if (token != null) token.track(conn, generation);
                if (curBody != null && "POST".equals(curMethod)) {
                    conn.setDoOutput(true);
                    conn.setFixedLengthStreamingMode(curBody.length);
                    try (OutputStream out = conn.getOutputStream()) {
                        out.write(curBody);
                    }
                }
                int status = conn.getResponseCode();
                if (status == 301 || status == 302 || status == 303 || status == 307 || status == 308) {
                    String loc = conn.getHeaderField("Location");
                    if (loc == null) return new Resp(status, new byte[0], "");
                    URI next = u.resolve(loc);
                    headers.follow(u, next, status, curMethod, binary, allowedHosts);
                    if ("POST".equals(curMethod) && (status == 301 || status == 302 || status == 303)) {
                        curMethod = "GET";
                        curBody = null;
                    }
                    current = next.toString();
                    continue;
                }
                long declared = conn.getContentLengthLong();
                if (declared > cap) throw new IOException("response exceeds size cap");
                InputStream in = status >= 400 ? conn.getErrorStream() : conn.getInputStream();
                byte[] raw = in == null ? new byte[0] : readCapped(in, cap, token, generation);
                String enc = conn.getContentEncoding();
                if (!binary && enc != null && "gzip".equalsIgnoreCase(enc.trim()) && raw.length > 0) {
                    raw = gunzipCapped(raw, cap);
                }
                String ctype = conn.getContentType();
                int semi = ctype != null ? ctype.indexOf(';') : -1;
                String cleanType = semi >= 0 ? ctype.substring(0, semi).trim() : (ctype == null ? "" : ctype);
                return new Resp(status, raw, cleanType);
            } finally {
                if (token != null) token.untrack(conn);
                conn.disconnect();
            }
        }
        throw new IOException("too many redirects");
    }

    static int getToFile(
            ComicSource.CancelToken token,
            long generation,
            String url,
            File dest,
            long maxBytes,
            String referer,
            String... allowedHosts) throws IOException {
        String current = url;
        RedirectHeaders headers = new RedirectHeaders(referer, null);
        for (int hop = 0; hop <= 4; hop++) {
            URI u = URI.create(current);
            if (!"https".equalsIgnoreCase(u.getScheme()) || u.getHost() == null
                    || !hostAllowed(u.getHost(), allowedHosts)) {
                throw new IOException("redirect or host outside allowlist");
            }
            if (u.getRawUserInfo() != null) throw new IOException("userinfo disallowed");
            HttpURLConnection conn = (HttpURLConnection) u.toURL().openConnection();
            conn.setInstanceFollowRedirects(false);
            conn.setConnectTimeout(20000);
            conn.setReadTimeout(30000);
            conn.setRequestMethod("GET");
            referer = headers.referer;
            conn.setRequestProperty("User-Agent", USER_AGENT);
            if (referer != null && !referer.isEmpty() && referer.indexOf('\r') < 0 && referer.indexOf('\n') < 0) {
                conn.setRequestProperty("Referer", referer);
            }
            conn.setRequestProperty("Accept", "image/webp,image/png,image/jpeg,image/*,*/*;q=0.8");
            try {
                if (token != null) token.track(conn, generation);
                int status = conn.getResponseCode();
                if (status == 301 || status == 302 || status == 303 || status == 307 || status == 308) {
                    String loc = conn.getHeaderField("Location");
                    if (loc == null) return status;
                    URI next = u.resolve(loc);
                    headers.follow(u, next, status, "GET", true, allowedHosts);
                    current = next.toString();
                    continue;
                }
                if (status != 200) return status;
                long declared = conn.getContentLengthLong();
                if (declared > maxBytes) throw new IOException("response exceeds size cap");
                try (InputStream in = conn.getInputStream();
                     FileOutputStream out = new FileOutputStream(dest)) {
                    if (in == null) return status;
                    byte[] buf = new byte[65536];
                    long total = 0L;
                    for (int n; (n = in.read(buf)) != -1; ) {
                        if (token != null && token.interrupted(generation)) {
                            throw new IOException("comic request suspended");
                        }
                        total += n;
                        if (total > maxBytes) throw new IOException("response exceeds size cap");
                        out.write(buf, 0, n);
                    }
                    out.getFD().sync();
                }
                return status;
            } finally {
                if (token != null) token.untrack(conn);
                conn.disconnect();
            }
        }
        throw new IOException("too many redirects");
    }

    private static byte[] readCapped(InputStream in, long cap, ComicSource.CancelToken token, long gen)
            throws IOException {
        try (InputStream stream = in) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[16384];
            long total = 0L;
            for (int n; (n = stream.read(buf)) != -1; ) {
                if (token != null && token.interrupted(gen)) throw new IOException("comic request suspended");
                total += n;
                if (total > cap) throw new IOException("response exceeds size cap");
                out.write(buf, 0, n);
            }
            return out.toByteArray();
        }
    }

    private static byte[] gunzipCapped(byte[] raw, long cap) throws IOException {
        try (GZIPInputStream gis = new GZIPInputStream(new ByteArrayInputStream(raw))) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[16384];
            long total = 0L;
            for (int n; (n = gis.read(buf)) != -1; ) {
                total += n;
                if (total > cap) throw new IOException("decompressed response exceeds cap");
                out.write(buf, 0, n);
            }
            return out.toByteArray();
        }
    }

    static String jsonEscape(String s) {
        StringBuilder sb = new StringBuilder("\"");
        if (s != null) {
            for (int i = 0; i < s.length(); i++) {
                char c = s.charAt(i);
                switch (c) {
                    case '\\': sb.append("\\\\"); break;
                    case '"': sb.append("\\\""); break;
                    case '\n': sb.append("\\n"); break;
                    case '\r': sb.append("\\r"); break;
                    case '\t': sb.append("\\t"); break;
                    default:
                        if (c < 0x20) sb.append(String.format(Locale.ROOT, "\\u%04x", (int) c));
                        else sb.append(c);
                }
            }
        }
        return sb.append('"').toString();
    }

    static void checkHttpStatus(int status, String label) throws ComicSourceException {
        if (status == 429) throw new ComicSourceException("http_429", label + "请求过于频繁（HTTP 429），请稍后重试", true);
        if (status == 401) throw new ComicSourceException("login_required", label + "需要登录后访问", false);
        if (status == 403) throw new ComicSourceException("http_403", label + "拒绝访问（HTTP 403，可能触发站点校验）", false);
        if (status != 200) throw new ComicSourceException("network_failed", label + "返回 HTTP " + status, status >= 500);
    }

    static String htmlUnescape(String s) {
        if (s == null || s.indexOf('&') < 0) return s == null ? "" : s;
        String out = s.replace("&nbsp;", " ")
                .replace("&quot;", "\"")
                .replace("&#39;", "'")
                .replace("&apos;", "'")
                .replace("&lt;", "<")
                .replace("&gt;", ">");
        // Numeric entities
        StringBuilder sb = new StringBuilder(out.length());
        int i = 0;
        while (i < out.length()) {
            char c = out.charAt(i);
            if (c == '&' && i + 3 < out.length() && out.charAt(i + 1) == '#') {
                int semi = out.indexOf(';', i + 2);
                if (semi > i + 2 && semi - i <= 10) {
                    try {
                        String num = out.substring(i + 2, semi);
                        int cp = (num.startsWith("x") || num.startsWith("X"))
                                ? Integer.parseInt(num.substring(1), 16)
                                : Integer.parseInt(num, 10);
                        if (cp > 0 && cp <= 0x10FFFF) {
                            sb.appendCodePoint(cp);
                            i = semi + 1;
                            continue;
                        }
                    } catch (NumberFormatException ignored) {}
                }
            }
            sb.append(c);
            i++;
        }
        return sb.toString().replace("&amp;", "&");
    }

    static String cleanText(String s) {
        return htmlUnescape(s).replaceAll("[\\s\\u3000]+", " ").trim();
    }

    static String utf8(byte[] bytes) {
        return new String(bytes, StandardCharsets.UTF_8);
    }

    /** API-1 safe UTF-8 query encoding (URLEncoder.encode(String, Charset) requires Android API 33+). */
    static String urlEncode(String s) {
        if (s == null) return "";
        try {
            return java.net.URLEncoder.encode(s, "UTF-8");
        } catch (java.io.UnsupportedEncodingException e) {
            throw new IllegalStateException("UTF-8 unavailable", e);
        }
    }
}
