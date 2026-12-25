package app.link.mobile;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;

/**
 * Minimal pure-JVM HLS (M3U8) manifest parser prototype for public, unencrypted streams.
 * Explicitly refuses DRM/AES encryption, SAMPLE-AES, fMP4 EXT-X-MAP and BYTERANGE playlists
 * so unsupported content fails closed rather than silently producing wrong downloads.
 */
final class HlsMini {
    static final int MAX_MANIFEST_CHARS = 2 * 1024 * 1024;
    static final int MAX_SEGMENTS = 2000;
    static final int MAX_VARIANTS = 64;

    static final class Variant {
        final int bandwidth;
        final String resolution;
        final String uri;
        Variant(int bandwidth, String resolution, String uri) {
            this.bandwidth = bandwidth; this.resolution = resolution; this.uri = uri;
        }
    }

    static final class Playlist {
        final boolean master;
        final List<Variant> variants;
        final List<String> segments;
        final String endTag;
        Playlist(boolean master, List<Variant> variants, List<String> segments, String endTag) {
            this.master = master;
            this.variants = Collections.unmodifiableList(new ArrayList<>(variants));
            this.segments = Collections.unmodifiableList(new ArrayList<>(segments));
            this.endTag = endTag;
        }
    }

    static final class UnsupportedException extends IOException {
        UnsupportedException(String reason) { super("hls_unsupported:" + reason); }
    }

    private HlsMini() {}

    static Playlist parse(String text, String baseUrl, boolean allowLoopbackHttp) throws IOException {
        if (text == null || baseUrl == null) throw new UnsupportedException("empty_input");
        String body = text.startsWith("\uFEFF") ? text.substring(1) : text;
        if (body.length() > MAX_MANIFEST_CHARS) throw new UnsupportedException("manifest_too_large");
        String[] rawLines = body.split("\n", -1);
        if (rawLines.length > MAX_SEGMENTS * 4 + 2000) throw new UnsupportedException("too_many_lines");
        List<String> lines = new ArrayList<>(rawLines.length);
        for (String raw : rawLines) {
            String line = raw.replace("\r", "").trim();
            if (!line.isEmpty()) lines.add(line);
        }
        if (lines.isEmpty() || !"#EXTM3U".equals(lines.get(0))) throw new UnsupportedException("missing_extm3u_header");

        boolean master = false, media = false;
        List<Variant> variants = new ArrayList<>();
        List<String> segments = new ArrayList<>();
        String pendingInf = null;

        for (int i = 0; i < lines.size(); i++) {
            String line = lines.get(i);
            String upper = line.toUpperCase(Locale.ROOT);
            if (upper.startsWith("#EXT-X-KEY:")) {
                String method = attribute(line, "METHOD");
                if (method == null || !"NONE".equalsIgnoreCase(method)) {
                    throw new UnsupportedException("encrypted_hls_not_supported");
                }
                continue;
            }
            if (upper.startsWith("#EXT-X-SESSION-KEY:")) {
                String method = attribute(line, "METHOD");
                if (method != null && !"NONE".equalsIgnoreCase(method)) {
                    throw new UnsupportedException("drm_session_key");
                }
                continue;
            }
            if (upper.startsWith("#EXT-X-MAP:")) throw new UnsupportedException("fmp4_init_segment_not_supported");
            if (upper.startsWith("#EXT-X-BYTERANGE")) throw new UnsupportedException("byterange_not_supported");
            if (upper.startsWith("#EXT-X-STREAM-INF:")) {
                master = true;
                String bwRaw = attribute(line, "BANDWIDTH");
                int bw = 0;
                try { if (bwRaw != null) bw = Integer.parseInt(bwRaw); } catch (NumberFormatException ignored) {}
                String res = attribute(line, "RESOLUTION");
                String next = nextUri(lines, i + 1);
                if (next == null) throw new UnsupportedException("variant_missing_uri");
                URI resolved = resolveSafe(baseUrl, next, allowLoopbackHttp);
                variants.add(new Variant(Math.max(0, bw), res == null ? "" : res, resolved.toString()));
                if (variants.size() > MAX_VARIANTS) throw new UnsupportedException("too_many_variants");
                i = skipUriIndex(lines, i + 1);
                continue;
            }
            if (upper.startsWith("#EXTINF:")) {
                media = true;
                pendingInf = line;
                String next = nextUri(lines, i + 1);
                if (next == null) throw new UnsupportedException("segment_missing_uri");
                URI resolved = resolveSafe(baseUrl, next, allowLoopbackHttp);
                segments.add(resolved.toString());
                if (segments.size() > MAX_SEGMENTS) throw new UnsupportedException("too_many_segments");
                i = skipUriIndex(lines, i + 1);
                pendingInf = null;
            }
        }
        if (master && media) throw new UnsupportedException("mixed_playlist");
        if (!master && !media) throw new UnsupportedException("no_variants_or_segments");
        if (media && segments.isEmpty()) throw new UnsupportedException("empty_segments");
        return new Playlist(master, variants, segments, null);
    }

    /** Bounded fetch of M3U8 over HTTPS (or loopback HTTP only when explicitly allowed for tests). */
    static Playlist fetchAndParse(String manifestUrl, boolean allowLoopbackHttp) throws IOException {
        URI uri = validateUri(manifestUrl, allowLoopbackHttp);
        HttpURLConnection conn = null;
        try {
            conn = (HttpURLConnection) uri.toURL().openConnection();
            conn.setConnectTimeout(5000);
            conn.setReadTimeout(8000);
            conn.setInstanceFollowRedirects(false);
            conn.setRequestProperty("Accept-Encoding", "identity");
            int status = conn.getResponseCode();
            if (status >= 300 && status <= 399) throw new UnsupportedException("redirect_not_auto_followed");
            if (status != 200) throw new IOException("HTTP " + status);
            byte[] bytes;
            try (InputStream in = conn.getInputStream()) {
                ByteArrayOutputStream out = new ByteArrayOutputStream();
                byte[] buf = new byte[16384];
                int total = 0;
                while (true) {
                    int n = in.read(buf);
                    if (n < 0) break;
                    total += n;
                    if (total > MAX_MANIFEST_CHARS) throw new UnsupportedException("manifest_too_large");
                    out.write(buf, 0, n);
                }
                bytes = out.toByteArray();
            }
            return parse(new String(bytes, StandardCharsets.UTF_8), uri.toString(), allowLoopbackHttp);
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    private static URI resolveSafe(String baseUrl, String next, boolean allowLoopbackHttp) throws UnsupportedException {
        try {
            URI resolved = URI.create(baseUrl).resolve(next);
            return validateUri(resolved.toString(), allowLoopbackHttp);
        } catch (IllegalArgumentException e) {
            throw new UnsupportedException("invalid_segment_uri");
        }
    }

    private static URI validateUri(String raw, boolean allowLoopbackHttp) throws UnsupportedException {
        try {
            URI u = URI.create(raw.trim());
            String scheme = u.getScheme() == null ? "" : u.getScheme().toLowerCase(Locale.ROOT);
            String host = u.getHost();
            if (host == null || host.isEmpty() || u.getRawUserInfo() != null) throw new UnsupportedException("bad_uri_authority");
            if ("https".equals(scheme)) {
                if (isPrivateLiteral(host)) throw new UnsupportedException("private_ip_host");
                return u;
            }
            if (allowLoopbackHttp && "http".equals(scheme) && isLoopbackHost(host)) return u;
            throw new UnsupportedException("https_required");
        } catch (IllegalArgumentException e) {
            throw new UnsupportedException("invalid_uri");
        }
    }

    private static boolean isLoopbackHost(String host) {
        String h = host.toLowerCase(Locale.ROOT);
        return "localhost".equals(h) || h.equals("127.0.0.1") || h.equals("[::1]") || h.equals("::1");
    }

    private static boolean isPrivateLiteral(String host) {
        String h = host.toLowerCase(Locale.ROOT);
        if (isLoopbackHost(h)) return true;
        if (h.matches("\\d+\\.\\d+\\.\\d+\\.\\d+")) {
            String[] p = h.split("\\.");
            int a = Integer.parseInt(p[0]), b = Integer.parseInt(p[1]);
            return a == 10 || a == 127 || (a == 172 && b >= 16 && b <= 31) || (a == 192 && b == 168)
                    || (a == 169 && b == 254) || a == 0;
        }
        return h.startsWith("[") && h.endsWith("]");
    }

    private static String nextUri(List<String> lines, int from) {
        for (int i = from; i < lines.size(); i++) {
            String l = lines.get(i);
            if (!l.startsWith("#")) return l;
        }
        return null;
    }

    private static int skipUriIndex(List<String> lines, int from) {
        for (int i = from; i < lines.size(); i++) {
            if (!lines.get(i).startsWith("#")) return i;
        }
        return lines.size() - 1;
    }

    private static String attribute(String line, String key) {
        String prefix = key + "=";
        int idx = line.indexOf(prefix);
        if (idx < 0) return null;
        int start = idx + prefix.length();
        if (start < line.length() && line.charAt(start) == '"') {
            int end = line.indexOf('"', start + 1);
            return end < 0 ? null : line.substring(start + 1, end);
        }
        int end = start;
        while (end < line.length() && line.charAt(end) != ',' && line.charAt(end) != ' ') end++;
        return line.substring(start, end);
    }
}
