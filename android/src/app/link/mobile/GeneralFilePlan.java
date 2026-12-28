package app.link.mobile;

import java.io.*;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.*;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Pure-JVM general download plan helpers shared by Android service and JVM tests.
 * Mirrors link_downloader/downloads semantics (naming, categories, range checks,
 * deduplication, token bucket rate limit, SHA-256 verification).
 */
final class GeneralFilePlan {
    private GeneralFilePlan() {}

    static final int MAX_FILENAME = 180; // UTF-8 bytes, leaving space for publication suffixes
    private static final Pattern INVALID = Pattern.compile("[\\\\/:*?\"<>|\\p{Cntrl}]");
    private static final Pattern DEVICE = Pattern.compile(
        "^(?:CON|PRN|AUX|NUL|CONIN\\$|CONOUT\\$|(?:COM|LPT)[0-9¹²³])(?:\\..*)?$",
        Pattern.CASE_INSENSITIVE | Pattern.UNICODE_CASE);

    static final List<String> ARCHIVE = Arrays.asList("zip", "7z", "rar", "tar", "gz", "bz2", "xz", "tgz", "zst", "cab", "iso");
    static final List<String> SOFTWARE = Arrays.asList("exe", "msi", "apk", "dmg", "deb", "rpm");
    static final List<String> DOCUMENT = Arrays.asList("pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "txt", "md", "epub", "csv", "json");
    static final List<String> IMAGE = Arrays.asList("jpg", "jpeg", "png", "gif", "webp", "bmp", "svg", "avif", "tiff");
    static final List<String> AUDIO = Arrays.asList("mp3", "flac", "wav", "m4a", "aac", "ogg", "opus");
    static final List<String> VIDEO = Arrays.asList("mp4", "mkv", "webm", "mov", "avi", "flv", "ts");

    /** A display name is not a URL. Preserve Unicode, spaces and '#' in the stem. */
    static String extension(String filename) {
        int dot = filename == null ? -1 : filename.lastIndexOf('.');
        return dot < 0 ? "" : filename.substring(dot + 1).toLowerCase(Locale.ROOT);
    }

    static String category(String filename, String mime) {
        String ext = extension(filename);
        if (ARCHIVE.contains(ext)) return "archive";
        if (SOFTWARE.contains(ext)) return "software";
        if (DOCUMENT.contains(ext)) return "document";
        if (IMAGE.contains(ext)) return "image";
        if (AUDIO.contains(ext)) return "audio";
        if (VIDEO.contains(ext)) return "video";
        return "other";
    }

    static void saveFilename(Properties record, String filename, boolean fromUrl) {
        record.setProperty("filename", filename);
        record.setProperty("filenameFromUrl", Boolean.toString(fromUrl));
    }

    static boolean filenameFromUrl(Properties record) {
        // Legacy records cannot distinguish a user choice from a URL placeholder.
        return Boolean.parseBoolean(record.getProperty("filenameFromUrl", "false"));
    }

    static String sanitizeFilename(String raw) {
        String s = raw == null ? "" : raw.trim();
        s = s.replace("..", "_");
        s = INVALID.matcher(s).replaceAll("_").trim().replaceAll("[. ]+$", "");
        if (s.isEmpty() || s.equals(".") || s.equals("..")) s = "download";
        if (DEVICE.matcher(s).matches()) s = "_" + s;
        if (s.getBytes(StandardCharsets.UTF_8).length > MAX_FILENAME) {
            int dot = s.lastIndexOf('.');
            String ext = (dot > 0 && s.length() - dot <= 12) ? s.substring(dot) : "";
            int budget = MAX_FILENAME - ext.getBytes(StandardCharsets.UTF_8).length;
            int end = 0;
            while (end < s.length() - ext.length()) {
                int cp = s.codePointAt(end);
                budget -= cp <= 0x7f ? 1 : cp <= 0x7ff ? 2 : cp <= 0xffff ? 3 : 4;
                if (budget < 0) break;
                end += Character.charCount(cp);
            }
            String stem = s.substring(0, end).trim().replaceAll("[. ]+$", "");
            if (stem.isEmpty()) stem = "download";
            s = stem + ext;
        }
        if (DEVICE.matcher(s).matches()) s = "_" + s;
        return s;
    }

    /** Parse Content-Disposition (RFC 5987 filename* and quoted filename) safely. */
    static String filenameFromDisposition(String cd, String url) {
        String candidate = null;
        if (cd != null) {
            Matcher star = Pattern.compile("filename\\*\\s*=\\s*([^']*)'([^']*)'([^;\\r\\n]+)", Pattern.CASE_INSENSITIVE).matcher(cd);
            if (star.find()) {
                String charset = star.group(1).isEmpty() ? "UTF-8" : star.group(1).trim();
                String val = star.group(3).trim().replaceAll("^\"|\"$", "");
                try {
                    byte[] bytes = percentDecode(val);
                    candidate = new String(bytes, Charset.forNameSafe(charset));
                } catch (Exception ignored) {
                    try { candidate = new String(percentDecode(val), StandardCharsets.UTF_8); } catch (Exception ignored2) {}
                }
            }
            if (candidate == null) {
                Matcher m = Pattern.compile("filename\\s*=\\s*\"([^\"]+)\"", Pattern.CASE_INSENSITIVE).matcher(cd);
                if (m.find()) {
                    candidate = m.group(1);
                } else {
                    Matcher m2 = Pattern.compile("filename\\s*=\\s*([^;\\s]+)", Pattern.CASE_INSENSITIVE).matcher(cd);
                    if (m2.find()) candidate = m2.group(1);
                }
            }
        }
        if (candidate == null || candidate.trim().isEmpty()) {
            try {
                URI u = URI.create(url);
                String path = u.getPath() == null ? "" : u.getPath();
                if (!path.endsWith("/") && path.contains("/")) {
                    candidate = new String(percentDecode(path.substring(path.lastIndexOf('/') + 1)), StandardCharsets.UTF_8);
                }
            } catch (Exception ignored) {}
        }
        return sanitizeFilename(candidate == null ? "download" : candidate);
    }

    private static byte[] percentDecode(String s) {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            if (c == '%' && i + 2 < s.length()) {
                try {
                    out.write(Integer.parseInt(s.substring(i + 1, i + 3), 16));
                    i += 2;
                    continue;
                } catch (NumberFormatException ignored) {}
            }
            if (c < 128) out.write(c);
            else {
                byte[] b = String.valueOf(c).getBytes(StandardCharsets.UTF_8);
                out.write(b, 0, b.length);
            }
        }
        return out.toByteArray();
    }

    private static final class Charset {
        static java.nio.charset.Charset forNameSafe(String name) {
            try { return java.nio.charset.Charset.forName(name); }
            catch (Exception e) { return StandardCharsets.UTF_8; }
        }
    }

    static String strongTag(String tag) {
        return RangeFile.strongTag(tag) ? tag : "";
    }

    /** Exact Content-Range parser returning [start, end, total] or null on invalid. */
    static long[] parseContentRange(String cr) {
        if (cr == null) return null;
        Matcher m = Pattern.compile("^bytes\\s+(\\d+)-(\\d+)/(\\d+|\\*)$", Pattern.CASE_INSENSITIVE).matcher(cr.trim());
        if (!m.matches()) return null;
        try {
            long s = Long.parseLong(m.group(1)), e = Long.parseLong(m.group(2));
            if (e < s) return null;
            if (m.group(3).equals("*")) return new long[]{s, e, -1};
            long total = Long.parseLong(m.group(3));
            if (total <= e) return null;
            return new long[]{s, e, total};
        } catch (NumberFormatException overflow) {
            return null;
        }
    }

    /** Normalize only scheme/host case and default port; query order is preserved verbatim. */
    static String dedupKey(String url) {
        try {
            URI u = URI.create(url);
            String scheme = u.getScheme().toLowerCase(Locale.ROOT);
            String host = u.getHost() == null ? "" : u.getHost().toLowerCase(Locale.ROOT);
            int port = u.getPort();
            boolean def = (scheme.equals("http") && port == 80) || (scheme.equals("https") && port == 443);
            String authority = host + (port <= 0 || def ? "" : ":" + port);
            String path = (u.getRawPath() == null || u.getRawPath().isEmpty()) ? "/" : u.getRawPath();
            String query = u.getRawQuery();
            return scheme + "://" + authority + path + (query != null ? "?" + query : "");
        } catch (Exception e) {
            return url;
        }
    }

    private static final Pattern BATCH_URL = Pattern.compile("https?://[^\\s<>\"']+", Pattern.CASE_INSENSITIVE);

    /** Parse batch text: deduplicates while preserving query parameters. */
    static List<String[]> parseBatch(String text, Set<String> existingUrls) {
        List<String[]> out = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        Set<String> existing = new HashSet<>();
        if (existingUrls != null) for (String u : existingUrls) existing.add(dedupKey(u));
        if (text == null) return out;
        for (String line : text.replace("\r\n", "\n").replace('\r', '\n').split("\n")) {
            String s = line.trim();
            if (s.isEmpty() || s.startsWith("#")) continue;
            String url = s;
            if (!s.regionMatches(true, 0, "http://", 0, 7) && !s.regionMatches(true, 0, "https://", 0, 8)) {
                Matcher m = BATCH_URL.matcher(s);
                if (!m.find()) {
                    out.add(new String[]{"invalid", s.length() > 60 ? s.substring(0, 60) : s, "不是有效的 http/https 链接"});
                    continue;
                }
                url = m.group();
                if (m.find()) {
                    out.add(new String[]{"invalid", "", "请将多个链接分行粘贴"});
                    continue;
                }
            }
            try {
                URI u = URI.create(url);
                String scheme = u.getScheme();
                if ((!"http".equalsIgnoreCase(scheme) && !"https".equalsIgnoreCase(scheme)) || u.getHost() == null || u.getRawUserInfo() != null) {
                    out.add(new String[]{"invalid", url, "仅支持 http/https 链接"});
                    continue;
                }
            } catch (Exception e) {
                out.add(new String[]{"invalid", url, "链接格式无效"});
                continue;
            }
            String key = dedupKey(url);
            if (seen.contains(key)) out.add(new String[]{"duplicate", url, "输入内重复链接"});
            else if (existing.contains(key)) out.add(new String[]{"existing", url, "已在任务列表中"});
            else { seen.add(key); out.add(new String[]{"valid", url, ""}); }
        }
        return out;
    }

    /** Compute ordered non-overlapping segments [start, end] or empty list for single stream. */
    static List<long[]> segments(long size, boolean rangeSupported, String etag, int maxConnections) {
        List<long[]> out = new ArrayList<>();
        if (!rangeSupported || size < 8L * 1024 * 1024 || etag == null || etag.isEmpty() || maxConnections <= 1)
            return out;
        int n = Math.min(Math.min(maxConnections, 8), (int) Math.max(1, size / (8L * 1024 * 1024)));
        if (n <= 1) return out;
        long block = 4L * 1024 * 1024;
        long step = ((size + n - 1) / n + block - 1) / block * block;
        long cur = 0;
        while (cur < size && out.size() < n - 1) {
            long end = Math.min(size - 1, cur + step - 1);
            if (end >= size - 1) break;
            out.add(new long[]{cur, end});
            cur = end + 1;
        }
        if (cur < size) out.add(new long[]{cur, size - 1});
        if (out.size() <= 1) return new ArrayList<>();
        return out;
    }

    static String sha256Hex(File file) throws IOException {
        return sha256Hex(file, null);
    }

    static String sha256Hex(File file, java.util.function.BooleanSupplier stop) throws IOException {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            try (InputStream in = new FileInputStream(file)) {
                byte[] buf = new byte[65536];
                while (true) {
                    if (stop != null && (Thread.currentThread().isInterrupted() || stop.getAsBoolean()))
                        throw new InterruptedIOException("verification interrupted");
                    int n = in.read(buf);
                    if (n == -1) break;
                    md.update(buf, 0, n);
                }
            }
            return digestHex(md);
        } catch (NoSuchAlgorithmException e) {
            throw new IOException("SHA-256 unavailable");
        }
    }

    static String digestHex(MessageDigest md) {
        StringBuilder sb = new StringBuilder();
        for (byte b : md.digest()) sb.append(String.format(Locale.ROOT, "%02x", b));
        return sb.toString();
    }

    /** Live-adjustable token bucket (0 = unlimited). */
    static final class RateBucket {
        private volatile long rateBps;
        private double tokens;
        private long lastNs = System.nanoTime();
        RateBucket(long rateBps) { this.rateBps = Math.max(0, rateBps); }
        long rate() { return rateBps; }
        void setRate(long r) { rateBps = Math.max(0, r); synchronized (this) { tokens = 0; lastNs = System.nanoTime(); } }
        synchronized void acquire(int count) throws InterruptedIOException {
            long r = rateBps;
            if (r <= 0 || count <= 0) return;
            long now = System.nanoTime();
            double burst = Math.max(r * 0.25, 4096);
            tokens = Math.min(burst, tokens + (now - lastNs) / 1e9 * r);
            lastNs = now;
            tokens -= count;
            double need = -tokens / (double) r;
            if (need > 0) {
                try { Thread.sleep((long) (need * 1000), (int) ((need * 1e9) % 1e6)); }
                catch (InterruptedException e) { Thread.currentThread().interrupt(); throw new InterruptedIOException("cancelled"); }
            }
        }
    }
}
