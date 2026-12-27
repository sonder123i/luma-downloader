package app.link.mobile;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.math.BigInteger;
import java.net.HttpURLConnection;
import java.net.Inet4Address;
import java.net.Inet6Address;
import java.net.InetAddress;
import java.net.URI;
import java.net.URL;
import java.net.URLDecoder;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.security.cert.Certificate;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.util.Locale;
import java.util.Set;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import javax.net.ssl.HostnameVerifier;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLSocketFactory;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;

/**
 * Pure-JVM zero-cloud LAN collaboration protocol and client (v0.5 L01-L07).
 * Mirrors link_downloader/lan_sync/ and validates against
 * tests/fixtures/contracts/lan-sync-v1.json. No android.* dependencies.
 */
public final class LanSync {
    public static final int PROTOCOL_VERSION = 2;
    private static final SecureRandom RNG = new SecureRandom();

    private static final Set<String> SECRET_QUERY_KEYS = Set.of(
            "token", "access_token", "signature", "sign", "x-amz-signature",
            "x-amz-credential", "x-goog-signature", "password", "passwd", "auth",
            "authorization", "session", "sid", "cookie", "key", "apikey", "api_key",
            "secret", "jwt", "extract_code", "extraction_code"
    );

    private static final Set<String> WINDOWS_RESERVED = Set.of(
            "CON", "PRN", "AUX", "NUL",
            "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
            "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"
    );

    private static final String[] EXEC_SUFFIXES = {
            ".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".jse", ".wsf",
            ".wsh", ".msi", ".msp", ".scr", ".com", ".pif", ".hta", ".reg"
    };

    private LanSync() {}

    /** Return true iff raw is a literal loopback or RFC 1918 private LAN IP. */
    public static boolean isLanIp(String raw) {
        if (raw == null) return false;
        String text = raw.trim();
        if (text.startsWith("[") && text.endsWith("]")) {
            text = text.substring(1, text.length() - 1);
        }
        if (text.isEmpty()) return false;
        // Must be an IP literal (never trigger DNS lookup for hostnames).
        if (!looksLikeIpLiteral(text)) return false;
        try {
            InetAddress addr = InetAddress.getByName(text);
            byte[] b = addr.getAddress();
            if (b.length == 4) {
                return isAllowedIpv4(b);
            }
            if (addr instanceof Inet6Address) {
                // Check IPv4-mapped IPv6 (::ffff:a.b.c.d)
                boolean mapped = true;
                for (int i = 0; i < 10; i++) if (b[i] != 0) { mapped = false; break; }
                if (mapped && (b[10] & 0xFF) == 0xFF && (b[11] & 0xFF) == 0xFF) {
                    return isAllowedIpv4(new byte[]{b[12], b[13], b[14], b[15]});
                }
                return addr.isLoopbackAddress();
            }
            return false;
        } catch (Exception e) {
            return false;
        }
    }

    private static boolean looksLikeIpLiteral(String s) {
        if (s.contains(":")) {
            for (int i = 0; i < s.length(); i++) {
                char c = s.charAt(i);
                boolean ok = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f')
                        || (c >= 'A' && c <= 'F') || c == '.' || c == ':';
                if (!ok) return false;
            }
            return true;
        }
        // Strict canonical dotted-quad IPv4 (rejects 127.1, 012.0.0.1, dead.beef).
        String[] parts = s.split("\\.", -1);
        if (parts.length != 4) return false;
        for (String p : parts) {
            if (p.isEmpty() || p.length() > 3) return false;
            if (p.length() > 1 && p.charAt(0) == '0') return false;
            int val = 0;
            for (int i = 0; i < p.length(); i++) {
                char c = p.charAt(i);
                if (c < '0' || c > '9') return false;
                val = val * 10 + (c - '0');
            }
            if (val > 255) return false;
        }
        return true;
    }

    private static boolean isAllowedIpv4(byte[] b) {
        int a = b[0] & 0xFF;
        int c = b[1] & 0xFF;
        if (a == 127) return true;                          // loopback
        if (a == 10) return true;                           // RFC 1918
        if (a == 172 && c >= 16 && c <= 31) return true;    // RFC 1918
        if (a == 192 && c == 168) return true;              // RFC 1918
        return false; // excludes 0/8, 100.64/10, 169.254/16, public IPs
    }

    private static final BigInteger X25519_P = BigInteger.ONE.shiftLeft(255).subtract(BigInteger.valueOf(19));
    private static final BigInteger X25519_A24 = BigInteger.valueOf(121665);
    private static final byte[] X25519_BASEPOINT = new byte[]{
            9, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
            0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0
    };

    private static BigInteger decodeLittleEndian(byte[] b) {
        byte[] be = new byte[b.length + 1];
        for (int i = 0; i < b.length; i++) be[b.length - i] = b[i];
        return new BigInteger(be);
    }

    private static byte[] encodeLittleEndian32(BigInteger v) {
        byte[] be = v.mod(X25519_P).toByteArray();
        byte[] out = new byte[32];
        for (int i = 0; i < 32; i++) {
            int idx = be.length - 1 - i;
            if (idx >= 0) out[i] = be[idx];
        }
        return out;
    }

    /** Pure-JVM RFC 7748 X25519 scalar multiplication (compatible with Android API 29+). */
    public static byte[] x25519(byte[] scalarBytes, byte[] uBytes) {
        if (scalarBytes.length != 32 || uBytes.length != 32) {
            throw new IllegalArgumentException("X25519 inputs must be 32 bytes");
        }
        byte[] k = scalarBytes.clone();
        k[0] &= (byte) 248;
        k[31] &= (byte) 127;
        k[31] |= (byte) 64;
        BigInteger kInt = decodeLittleEndian(k);
        byte[] u = uBytes.clone();
        u[31] &= (byte) 127;
        BigInteger x1 = decodeLittleEndian(u).mod(X25519_P);

        BigInteger x2 = BigInteger.ONE;
        BigInteger z2 = BigInteger.ZERO;
        BigInteger x3 = x1;
        BigInteger z3 = BigInteger.ONE;
        int swap = 0;
        BigInteger p = X25519_P;

        for (int t = 254; t >= 0; t--) {
            int kt = kInt.testBit(t) ? 1 : 0;
            swap ^= kt;
            if (swap == 1) {
                BigInteger tmp = x2; x2 = x3; x3 = tmp;
                tmp = z2; z2 = z3; z3 = tmp;
            }
            swap = kt;
            BigInteger A = x2.add(z2).mod(p);
            BigInteger AA = A.multiply(A).mod(p);
            BigInteger B = x2.subtract(z2).mod(p);
            BigInteger BB = B.multiply(B).mod(p);
            BigInteger E = AA.subtract(BB).mod(p);
            BigInteger C = x3.add(z3).mod(p);
            BigInteger D = x3.subtract(z3).mod(p);
            BigInteger DA = D.multiply(A).mod(p);
            BigInteger CB = C.multiply(B).mod(p);
            BigInteger t1 = DA.add(CB).mod(p);
            BigInteger t2 = DA.subtract(CB).mod(p);
            x3 = t1.multiply(t1).mod(p);
            z3 = x1.multiply(t2.multiply(t2).mod(p)).mod(p);
            x2 = AA.multiply(BB).mod(p);
            z2 = E.multiply(AA.add(X25519_A24.multiply(E)).mod(p)).mod(p);
        }
        if (swap == 1) {
            BigInteger tmp = x2; x2 = x3; x3 = tmp;
            tmp = z2; z2 = z3; z3 = tmp;
        }
        BigInteger res = x2.multiply(z2.modPow(p.subtract(BigInteger.valueOf(2)), p)).mod(p);
        return encodeLittleEndian32(res);
    }

    public static byte[] hkdfSha256(byte[] ikm, byte[] salt, byte[] info, int length) throws Exception {
        byte[] s = (salt == null || salt.length == 0) ? new byte[32] : salt;
        Mac ext = Mac.getInstance("HmacSHA256");
        ext.init(new SecretKeySpec(s, "HmacSHA256"));
        byte[] prk = ext.doFinal(ikm);

        byte[] out = new byte[length];
        byte[] prev = new byte[0];
        int pos = 0, counter = 1;
        while (pos < length) {
            Mac exp = Mac.getInstance("HmacSHA256");
            exp.init(new SecretKeySpec(prk, "HmacSHA256"));
            exp.update(prev);
            exp.update(info);
            exp.update((byte) counter);
            prev = exp.doFinal();
            int copy = Math.min(prev.length, length - pos);
            System.arraycopy(prev, 0, out, pos, copy);
            pos += copy;
            counter++;
        }
        return out;
    }

    public static boolean isAllZero(byte[] data) {
        int acc = 0;
        for (byte b : data) acc |= (b & 0xFF);
        return acc == 0;
    }

    public static String hmacHex(byte[] key, String msg) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(key, "HmacSHA256"));
        return toHex(mac.doFinal(msg.getBytes(StandardCharsets.UTF_8)));
    }

    public static String extractJsonString(String json, String key) {
        if (json == null || key == null) return null;
        java.util.regex.Matcher m = java.util.regex.Pattern
                .compile("\"" + java.util.regex.Pattern.quote(key) + "\"\\s*:\\s*\"([^\"]*)\"")
                .matcher(json);
        return m.find() ? m.group(1) : null;
    }

    public static String sha256Hex(byte[] data) throws Exception {
        MessageDigest md = MessageDigest.getInstance("SHA-256");
        return toHex(md.digest(data));
    }

    public static String transferMetaDigest(String offset, String totalSize,
                                            String encodedFilename, String sha256) throws Exception {
        String raw = String.join("|",
                offset.trim(), totalSize.trim(), encodedFilename.trim(), sha256.trim().toLowerCase(Locale.ROOT));
        return sha256Hex(raw.getBytes(StandardCharsets.UTF_8));
    }

    public static String computeSignature(String sessionKeyHex, String method, String path,
                                          String deviceId, String timestamp, String nonce,
                                          String bodySha256, String metaDigest) throws Exception {
        byte[] key = fromHex(sessionKeyHex);
        String canonical = String.join("\n",
                method.trim().toUpperCase(Locale.ROOT),
                path.trim(),
                (deviceId == null ? "" : deviceId.trim()),
                timestamp.trim(),
                nonce.trim().toLowerCase(Locale.ROOT),
                bodySha256.trim().toLowerCase(Locale.ROOT),
                (metaDigest == null ? "" : metaDigest.trim().toLowerCase(Locale.ROOT)));
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(key, "HmacSHA256"));
        return toHex(mac.doFinal(canonical.getBytes(StandardCharsets.UTF_8)));
    }

    public static boolean verifySignature(String sessionKeyHex, String method, String path,
                                          String deviceId, String timestamp, String nonce,
                                          String bodySha256, String metaDigest, String signature) {
        if (signature == null) return false;
        String sig = signature.trim().toLowerCase(Locale.ROOT);
        if (sig.length() != 64) return false;
        try {
            String expected = computeSignature(sessionKeyHex, method, path, deviceId, timestamp, nonce, bodySha256, metaDigest);
            return MessageDigest.isEqual(
                    expected.getBytes(StandardCharsets.US_ASCII),
                    sig.getBytes(StandardCharsets.US_ASCII));
        } catch (Exception e) {
            return false;
        }
    }

    public static String sanitizeHandoffUrl(String raw) {
        if (raw == null) return null;
        String s = raw.trim();
        if (s.isEmpty() || s.length() > 2048 || s.contains("\\")) return null;
        for (int i = 0; i < s.length(); i++) {
            if (Character.isWhitespace(s.charAt(i))) return null;
        }
        try {
            URI u = new URI(s);
            String scheme = u.getScheme() == null ? "" : u.getScheme().toLowerCase(Locale.ROOT);
            if (!"http".equals(scheme) && !"https".equals(scheme)) return null;
            if (u.getRawUserInfo() != null) return null;
            String host = u.getHost();
            if (host == null || host.isEmpty()) return null;
            String hl = host.toLowerCase(Locale.ROOT);
            if (hl.startsWith("[") && hl.endsWith("]")) hl = hl.substring(1, hl.length() - 1);
            while (hl.endsWith(".")) hl = hl.substring(0, hl.length() - 1);
            if ("localhost".equals(hl) || hl.endsWith(".local") || hl.endsWith(".internal")) return null;
            if (looksLikeIpLiteral(hl)) {
                InetAddress addr = InetAddress.getByName(hl);
                byte[] b = addr.getAddress();
                if (b.length == 4) {
                    if (!isPublicIpv4(b)) return null;
                } else if (addr instanceof Inet6Address) {
                    boolean mapped = true;
                    for (int i = 0; i < 10; i++) if (b[i] != 0) { mapped = false; break; }
                    if (mapped && (b[10] & 0xFF) == 0xFF && (b[11] & 0xFF) == 0xFF) {
                        if (!isPublicIpv4(new byte[]{b[12], b[13], b[14], b[15]})) return null;
                    } else if (addr.isLoopbackAddress() || addr.isLinkLocalAddress()
                            || addr.isAnyLocalAddress() || addr.isMulticastAddress()
                            || addr.isSiteLocalAddress() || ((b[0] & 0xFE) == 0xFC)) {
                        return null;
                    }
                }
            }
            String q = u.getRawQuery();
            if (q != null && !q.isEmpty()) {
                for (String pair : q.split("&")) {
                    if (pair.isEmpty()) continue;
                    String k = pair.split("=", 2)[0];
                    String dk = URLDecoder.decode(k, "UTF-8").trim().toLowerCase(Locale.ROOT);
                    if (SECRET_QUERY_KEYS.contains(dk)) return null;
                }
            }
            return s;
        } catch (Exception e) {
            return null;
        }
    }

    public static int readTimeoutMs(String path) {
        return "/v1/resolve".equals(path) ? 65_000 : 15_000;
    }

    /** In-memory identity for an already validated direct link. Preserve signed paths and queries. */
    public static URI directKey(String clean) {
        URI uri = URI.create(clean.trim());
        String path = uri.getRawPath();
        String query = uri.getRawQuery();
        int port = uri.getPort();
        return URI.create("https://" + uri.getHost().toLowerCase(Locale.ROOT)
                + (port < 0 || port == 443 ? "" : ":" + port)
                + (path.isEmpty() ? "/" : path) + (query == null ? "" : "?" + query));
    }

    /** Public HTTPS direct link validated for local download planning (stricter than generic handoff). */
    public static String safePublicHttpsDownloadUrl(String raw) {
        String clean = sanitizeHandoffUrl(raw);
        if (clean == null) return null;
        if (!clean.regionMatches(true, 0, "https://", 0, 8)) return null;
        try {
            String host = new URI(clean).getHost();
            if (host == null) return null;
            String h = host.toLowerCase(Locale.ROOT); if (h.startsWith("[") && h.endsWith("]")) h = h.substring(1, h.length() - 1);
            // Reject non-canonical numeric IPv4 forms (e.g. 127.1, 2130706433, 0x7f000001, trailing octal 0177.0.0.1)
            // that InetAddress.getByName might interpret as loopback/private addresses.
            if (h.matches("[0-9.]+")) {
                String[] parts = h.split("[.]", -1);
                if (parts.length != 4) return null;
                for (String part : parts) {
                    if (part.isEmpty() || (part.length() > 1 && part.charAt(0) == '0')) return null;
                    int v = Integer.parseInt(part);
                    if (v > 255) return null;
                }
            } else if (h.matches("[0-9xXa-fA-F]+") && (h.matches("[0-9]{9,}") || h.startsWith("0x") || h.startsWith("0X"))) {
                return null;
            }
            InetAddress resolved = InetAddress.getByName(h);
            if (!isPublicAddressStrict(resolved)) return null;
            return clean;
        } catch (Exception e) {
            return null;
        }
    }

    private static boolean isPublicAddressStrict(InetAddress addr) {
        byte[] b = addr.getAddress();
        if (b.length == 4) return isPublicIpv4(b);
        if (b.length == 16) {
            boolean v4Mapped = true;
            for (int i = 0; i < 10; i++) if (b[i] != 0) { v4Mapped = false; break; }
            if (v4Mapped && (b[10] & 0xFF) == 0xFF && (b[11] & 0xFF) == 0xFF)
                return isPublicIpv4(new byte[]{b[12], b[13], b[14], b[15]});
            if (addr.isLoopbackAddress() || addr.isLinkLocalAddress() || addr.isAnyLocalAddress()
                    || addr.isMulticastAddress() || addr.isSiteLocalAddress() || ((b[0] & 0xFE) == 0xFC)) return false;
            // Also reject documentation/other reserved ranges conservatively (not in 2000::/3 global unicast).
            return (b[0] & 0xE0) == 0x20;
        }
        return false;
    }

    /** Sanitized, user-actionable Chinese reason for L07 resolve failures (never echoes URL/headers). */
    public static String classifyResolveFailure(Throwable err) {
        Throwable cur = err;
        for (int i = 0; i < 6 && cur != null; i++, cur = cur.getCause()) {
            if (cur instanceof java.net.SocketTimeoutException)
                return "电脑端解析超时（等待响应超过 " + (readTimeoutMs("/v1/resolve") / 1000) + " 秒），输入草稿已保留，可直接重试。";
            if (cur instanceof java.net.UnknownHostException)
                return "找不到电脑地址（网络不可达），输入草稿已保留，请检查局域网后重试。";
            if (cur instanceof java.net.ConnectException)
                return "无法连接电脑解析服务，请确认电脑端局域网协作已开启；输入草稿已保留。";
            if (cur instanceof javax.net.ssl.SSLException)
                return "TLS 证书校验失败，请核对电脑端证书指纹后重新配对；输入草稿已保留。";
        }
        return "电脑端解析失败（连接中断或电脑端异常），输入草稿已保留，可重试。";
    }

    private static boolean isPublicIpv4(byte[] b) {
        int a = b[0] & 0xFF, c = b[1] & 0xFF;
        if (a == 0 || a == 10 || a == 127) return false;
        if (a == 100 && c >= 64 && c <= 127) return false;   // CGNAT
        if (a == 169 && c == 254) return false;              // link-local
        if (a == 172 && c >= 16 && c <= 31) return false;    // RFC 1918
        if (a == 192 && c == 168) return false;              // RFC 1918
        if (a == 198 && (c == 18 || c == 19)) return false;  // benchmark
        if (a >= 224) return false;                          // multicast & reserved
        return true;
    }

    private static String stripDotsAndSpaces(String s) {
        int start = 0, end = s.length();
        while (start < end && (Character.isWhitespace(s.charAt(start)) || s.charAt(start) == '.')) start++;
        while (end > start && (Character.isWhitespace(s.charAt(end - 1)) || s.charAt(end - 1) == '.')) end--;
        return s.substring(start, end);
    }

    private static String applyNameGuards(String base) {
        base = stripDotsAndSpaces(base);
        if (base.isEmpty()) return "lan_file.bin";
        int dot = base.indexOf('.');
        String stem = (dot >= 0 ? base.substring(0, dot) : base).trim().toUpperCase(Locale.ROOT);
        if (WINDOWS_RESERVED.contains(stem)) base = "_" + base;
        String lower = base.toLowerCase(Locale.ROOT);
        for (String suf : EXEC_SUFFIXES) {
            if (lower.endsWith(suf)) {
                base = base + ".bin";
                break;
            }
        }
        return base;
    }

    public static String sanitizeFilename(String raw) {
        String s = raw == null ? "" : raw.replace('\\', '/');
        int slash = s.lastIndexOf('/');
        String base = slash >= 0 ? s.substring(slash + 1) : s;
        StringBuilder sb = new StringBuilder(base.length());
        for (int i = 0; i < base.length(); i++) {
            char c = base.charAt(i);
            if (c < 0x20 || "<>:\"/\\|?*".indexOf(c) >= 0) sb.append('_');
            else sb.append(c);
        }
        base = applyNameGuards(sb.toString());
        if (base.length() > 180) {
            int lastDot = base.lastIndexOf('.');
            if (lastDot > 0 && base.length() - lastDot <= 12) {
                String ext = base.substring(lastDot);
                base = stripDotsAndSpaces(base.substring(0, 180 - ext.length())) + ext;
            } else {
                base = base.substring(0, 180);
            }
            base = applyNameGuards(base);
        }
        return base;
    }

    private static String jsonEscape(String s) {
        if (s == null) return "";
        StringBuilder sb = new StringBuilder(s.length() + 4);
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            if (c == '\\') sb.append("\\\\");
            else if (c == '"') sb.append("\\\"");
            else if (c < 0x20) sb.append(' ');
            else sb.append(c);
        }
        return sb.toString();
    }

    public static final class HttpResult {
        public final int status;
        public final String body;

        public HttpResult(int status, String body) {
            this.status = status;
            this.body = body;
        }
    }

    public static boolean isValidTlsPin(String fp) {
        return fp != null && isHex(fp.trim(), 64, 64);
    }

    /** Parsed representation of a `luma-lan://pair?...` QR/text pairing URI. */
    public static final class PairingUri {
        public final String host;
        public final int port;
        public final String code;
        public final String deviceId;
        public final String deviceName;
        public final String tlsPinSha256;

        public PairingUri(String host, int port, String code, String deviceId,
                          String deviceName, String tlsPinSha256) {
            this.host = host;
            this.port = port;
            this.code = code;
            this.deviceId = deviceId;
            this.deviceName = deviceName;
            this.tlsPinSha256 = tlsPinSha256;
        }
    }

    public static PairingUri parsePairingUri(String raw) {
        if (raw == null) throw new IllegalArgumentException("Empty pairing URI");
        String trimmed = raw.trim();
        URI u;
        try {
            u = new URI(trimmed);
        } catch (Exception e) {
            throw new IllegalArgumentException("Invalid pairing URI syntax");
        }
        if (!"luma-lan".equalsIgnoreCase(u.getScheme()) || !"pair".equalsIgnoreCase(u.getHost())) {
            throw new IllegalArgumentException("Unsupported pairing URI scheme/host");
        }
        String q = u.getRawQuery();
        if (q == null || q.isEmpty()) throw new IllegalArgumentException("Missing pairing URI query");
        String host = "", portStr = "", code = "", devId = "", devName = "", fp = "";
        for (String pair : q.split("&")) {
            if (pair.isEmpty()) continue;
            String[] kv = pair.split("=", 2);
            String k, v;
            try {
                k = URLDecoder.decode(kv[0], "UTF-8");
                v = kv.length > 1 ? URLDecoder.decode(kv[1].replace("+", "%20"), "UTF-8") : "";
            } catch (Exception e) {
                throw new IllegalArgumentException("Invalid pairing URI encoding");
            }
            switch (k) {
                case "host": host = v.trim(); break;
                case "port": portStr = v.trim(); break;
                case "code": code = v.trim(); break;
                case "id": devId = v.trim(); break;
                case "name": devName = v.trim(); break;
                case "fp": fp = v.trim().toLowerCase(Locale.ROOT); break;
                default: break;
            }
        }
        if (!isLanIp(host)) throw new IllegalArgumentException("Only RFC 1918 LAN or loopback IP allowed");
        int port;
        try {
            port = Integer.parseInt(portStr);
        } catch (NumberFormatException e) {
            throw new IllegalArgumentException("Invalid pairing port");
        }
        if (port < 1 || port > 65535) throw new IllegalArgumentException("Pairing port out of range");
        if (code.length() != 6) throw new IllegalArgumentException("Invalid pairing code");
        for (int i = 0; i < 6; i++) {
            char c = code.charAt(i);
            if (c < '0' || c > '9') throw new IllegalArgumentException("Invalid pairing code");
        }
        if (!fp.isEmpty() && !isValidTlsPin(fp)) {
            throw new IllegalArgumentException("Invalid TLS certificate fingerprint");
        }
        return new PairingUri(host, port, code, devId, devName, fp);
    }

    private static SSLSocketFactory buildPinnedSocketFactory(final byte[] expectedPinBytes) throws Exception {
        TrustManager[] tms = new TrustManager[]{
                new X509TrustManager() {
                    @Override
                    public void checkClientTrusted(X509Certificate[] chain, String authType) throws CertificateException {
                        throw new CertificateException("client_auth_not_supported");
                    }

                    @Override
                    public void checkServerTrusted(X509Certificate[] chain, String authType) throws CertificateException {
                        if (chain == null || chain.length == 0 || chain[0] == null) {
                            throw new CertificateException("missing_peer_certificate");
                        }
                        chain[0].checkValidity();
                        byte[] digest;
                        try {
                            digest = MessageDigest.getInstance("SHA-256").digest(chain[0].getEncoded());
                        } catch (Exception e) {
                            throw new CertificateException("cert_hash_failed", e);
                        }
                        if (!MessageDigest.isEqual(digest, expectedPinBytes)) {
                            throw new CertificateException("tls_pin_mismatch");
                        }
                    }

                    @Override
                    public X509Certificate[] getAcceptedIssuers() {
                        return new X509Certificate[0];
                    }
                }
        };
        SSLContext ctx = SSLContext.getInstance("TLS");
        ctx.init(null, tms, RNG);
        return ctx.getSocketFactory();
    }

    private static HostnameVerifier buildPinnedHostnameVerifier(final byte[] expectedPinBytes) {
        return (hostname, session) -> {
            try {
                Certificate[] certs = session.getPeerCertificates();
                if (certs == null || certs.length == 0 || !(certs[0] instanceof X509Certificate)) {
                    return false;
                }
                byte[] digest = MessageDigest.getInstance("SHA-256").digest(certs[0].getEncoded());
                return MessageDigest.isEqual(digest, expectedPinBytes);
            } catch (Exception e) {
                return false;
            }
        };
    }

    /** Strictly LAN/loopback client mirroring link_downloader/lan_sync/client.py. */
    public static final class Client {
        private final String host;
        private final int port;
        private final String deviceId;
        private final String deviceName;
        private final String tlsPinSha256;
        private final SSLSocketFactory pinnedSocketFactory;
        private final HostnameVerifier pinnedHostnameVerifier;
        private volatile String sessionKeyHex;

        public Client(String host, int port, String deviceId, String deviceName, String sessionKeyHex) {
            this(host, port, deviceId, deviceName, sessionKeyHex, "");
        }

        public Client(String host, int port, String deviceId, String deviceName,
                      String sessionKeyHex, String tlsPinSha256) {
            if (!isLanIp(host)) throw new IllegalArgumentException("Only RFC 1918 LAN or loopback IP allowed");
            String pin = tlsPinSha256 == null ? "" : tlsPinSha256.trim().toLowerCase(Locale.ROOT);
            if (!pin.isEmpty() && !isValidTlsPin(pin)) {
                throw new IllegalArgumentException("Invalid TLS certificate fingerprint (expected 64 hex chars)");
            }
            this.host = host.trim();
            this.port = port;
            this.deviceId = deviceId;
            this.deviceName = deviceName;
            this.sessionKeyHex = sessionKeyHex == null ? "" : sessionKeyHex;
            this.tlsPinSha256 = pin;
            if (!pin.isEmpty()) {
                try {
                    byte[] pinBytes = fromHex(pin);
                    this.pinnedSocketFactory = buildPinnedSocketFactory(pinBytes);
                    this.pinnedHostnameVerifier = buildPinnedHostnameVerifier(pinBytes);
                } catch (Exception e) {
                    throw new IllegalStateException("Failed to initialize pinned TLS context", e);
                }
            } else {
                this.pinnedSocketFactory = null;
                this.pinnedHostnameVerifier = null;
            }
        }

        public void setSessionKeyHex(String hex) { this.sessionKeyHex = hex == null ? "" : hex; }
        public String getSessionKeyHex() { return sessionKeyHex; }
        public String getTlsPinSha256() { return tlsPinSha256; }
        public boolean isTlsEnabled() { return !tlsPinSha256.isEmpty(); }

        public HttpResult request(String method, String path, byte[] body, String contentType,
                                  boolean signed, String nonceOverride, String tsOverride,
                                  String metaDigest, String[][] extraHeaders) throws Exception {
            byte[] payload = body == null ? new byte[0] : body;
            String hostPart = host.contains(":") && !host.startsWith("[") ? "[" + host + "]" : host;
            String scheme = isTlsEnabled() ? "https" : "http";
            URL url = new URL(scheme + "://" + hostPart + ":" + port + path);
            HttpURLConnection conn = (HttpURLConnection) url.openConnection();
            activeConnection.set(conn);
            try {
            checkActive();
            if (isTlsEnabled()) {
                HttpsURLConnection https = (HttpsURLConnection) conn;
                https.setSSLSocketFactory(pinnedSocketFactory);
                https.setHostnameVerifier(pinnedHostnameVerifier);
            }
            conn.setConnectTimeout(5000);
            // The desktop inspect worker has a 60 s deadline. Other LAN calls stay short.
            conn.setReadTimeout(readTimeoutMs(path));
            conn.setRequestMethod(method);
            conn.setInstanceFollowRedirects(false);
            if (contentType != null && !contentType.isEmpty()) {
                conn.setRequestProperty("Content-Type", contentType);
            }
            if (extraHeaders != null) {
                for (String[] kv : extraHeaders) conn.setRequestProperty(kv[0], kv[1]);
            }
            if (signed) {
                String ts = tsOverride != null ? tsOverride : String.valueOf(System.currentTimeMillis() / 1000L);
                String nonce = nonceOverride != null ? nonceOverride : randomHex(16);
                String bodySha = sha256Hex(payload);
                String sig = computeSignature(sessionKeyHex, method, path, deviceId, ts, nonce, bodySha, metaDigest);
                conn.setRequestProperty("X-Luma-Device", deviceId);
                conn.setRequestProperty("X-Luma-Ts", ts);
                conn.setRequestProperty("X-Luma-Nonce", nonce);
                conn.setRequestProperty("X-Luma-Sign", sig);
            }
            if (payload.length > 0 || "POST".equals(method) || "PUT".equals(method)) {
                conn.setDoOutput(true);
                conn.setFixedLengthStreamingMode(payload.length);
                checkActive();
                try (OutputStream os = conn.getOutputStream()) {
                    checkActive();
                    os.write(payload);
                }
            }
            checkActive();
            int code = conn.getResponseCode();
            InputStream is = code >= 400 ? conn.getErrorStream() : conn.getInputStream();
            try {
                String respBody = is == null ? "" : readAllUtf8(is);
                return new HttpResult(code, respBody);
            } finally {
                if (is != null) { try { is.close(); } catch (Exception ignored) {} }
            }
            } finally {
                conn.disconnect();
                activeConnection.compareAndSet(conn, null);
            }
        }

        private final java.util.concurrent.atomic.AtomicReference<HttpURLConnection> activeConnection =
                new java.util.concurrent.atomic.AtomicReference<>();
        private volatile boolean closed;
        private void checkActive() throws java.io.InterruptedIOException {
            if (closed) throw new java.io.InterruptedIOException("LAN client closed");
        }
        /** Disconnect permanently, including the gap between pair/init and pair/confirm. */
        public void cancelActive() {
            closed = true;
            HttpURLConnection c = activeConnection.getAndSet(null);
            if (c != null) { try { c.disconnect(); } catch (RuntimeException ignored) {} }
        }

        /** Two-step key-confirmed X25519 pairing.
         *  Client submits clientProof FIRST; server locks out after 5 wrong guesses
         *  and returns serverProof ONLY upon success (no single-request offline oracle). */
        public HttpResult pairSecure(String code) throws Exception {
            checkActive();
            byte[] cPriv = new byte[32];
            RNG.nextBytes(cPriv);
            byte[] cPub = x25519(cPriv, X25519_BASEPOINT);
            String cPubHex = toHex(cPub);
            String cNonceHex = randomHex(16);
            String initJson = "{\"deviceId\":\"" + jsonEscape(deviceId)
                    + "\",\"deviceName\":\"" + jsonEscape(deviceName)
                    + "\",\"clientPub\":\"" + cPubHex
                    + "\",\"clientNonce\":\"" + cNonceHex + "\"}";
            HttpResult r1 = request("POST", "/v1/pair/init", initJson.getBytes(StandardCharsets.UTF_8),
                    "application/json; charset=utf-8", false, null, null, "", null);
            checkActive();
            if (r1.status != 200) return r1;
            if (!pairAccepted(r1.body)) {
                return new HttpResult(403, "{\"ok\":false,\"error\":\"pair_not_accepted\"}");
            }
            String sPubHex = extractJsonString(r1.body, "serverPub");
            String sNonceHex = extractJsonString(r1.body, "serverNonce");
            String sDevId = extractJsonString(r1.body, "serverDeviceId");
            String pairId = extractJsonString(r1.body, "pairId");
            if (sPubHex == null || sNonceHex == null || sDevId == null || pairId == null
                    || !isHex(sPubHex, 64, 64) || !isHex(sNonceHex, 32, 64)) {
                return new HttpResult(403, "{\"ok\":false,\"error\":\"invalid_pair_response\"}");
            }
            byte[] shared = x25519(cPriv, fromHex(sPubHex));
            if (isAllZero(shared)) {
                return new HttpResult(403, "{\"ok\":false,\"error\":\"invalid_server_key\"}");
            }
            String transcriptRaw = String.join("|",
                    "luma-lan-v2", deviceId.trim(), sDevId.trim(),
                    cPubHex.toLowerCase(Locale.ROOT), sPubHex.toLowerCase(Locale.ROOT),
                    cNonceHex.toLowerCase(Locale.ROOT), sNonceHex.toLowerCase(Locale.ROOT));
            String transcriptHex = sha256Hex(transcriptRaw.getBytes(StandardCharsets.UTF_8));
            byte[] cNb = fromHex(cNonceHex);
            byte[] sNb = fromHex(sNonceHex);
            byte[] salt = new byte[cNb.length + sNb.length];
            System.arraycopy(cNb, 0, salt, 0, cNb.length);
            System.arraycopy(sNb, 0, salt, cNb.length, sNb.length);
            byte[] sessionKey = hkdfSha256(shared, salt, ("luma-lan-v2-session|" + transcriptHex).getBytes(StandardCharsets.UTF_8), 32);
            byte[] proofKey = hkdfSha256(shared, salt, ("luma-lan-v2-proof|" + transcriptHex).getBytes(StandardCharsets.UTF_8), 32);

            String cleanCode = code == null ? "" : code.trim();
            String clientProof = hmacHex(proofKey, "client|" + cleanCode + "|" + transcriptHex);
            String expServerProof = hmacHex(proofKey, "server|" + cleanCode + "|" + transcriptHex);
            String confirmJson = "{\"pairId\":\"" + jsonEscape(pairId)
                    + "\",\"clientProof\":\"" + clientProof + "\"}";
            checkActive();
            HttpResult r2 = request("POST", "/v1/pair/confirm", confirmJson.getBytes(StandardCharsets.UTF_8),
                    "application/json; charset=utf-8", false, null, null, "", null);
            if (r2.status != 200) return r2;
            if (!pairAccepted(r2.body)) {
                return new HttpResult(403, "{\"ok\":false,\"error\":\"pair_not_accepted\"}");
            }
            String sProof = extractJsonString(r2.body, "serverProof");
            if (sProof == null || !isHex(sProof.trim(), 64, 64)
                    || !MessageDigest.isEqual(
                        expServerProof.getBytes(StandardCharsets.US_ASCII),
                        sProof.trim().toLowerCase(Locale.ROOT).getBytes(StandardCharsets.US_ASCII))) {
                return new HttpResult(403, "{\"ok\":false,\"error\":\"server_proof_mismatch\"}");
            }
            checkActive();
            this.sessionKeyHex = toHex(sessionKey);
            return r2;
        }

        // Only a top-level boolean can signal success. Skip quoted values and nested objects.
        private static boolean pairAccepted(String body) {
            int depth = 0;
            for (int i = 0; i < body.length(); i++) {
                char c = body.charAt(i);
                if (c == '{' || c == '[') depth++;
                else if (c == '}' || c == ']') depth--;
                else if (c == '"') {
                    int start = i;
                    while (++i < body.length() && body.charAt(i) != '"') {
                        if (body.charAt(i) == '\\') i++;
                    }
                    if (depth == 1 && body.startsWith("\"ok\"", start)) {
                        int pos = i + 1;
                        while (pos < body.length() && Character.isWhitespace(body.charAt(pos))) pos++;
                        if (pos < body.length() && body.charAt(pos) == ':') {
                            return java.util.regex.Pattern.compile("\\s*true\\s*[,}]")
                                    .matcher(body).region(pos + 1, body.length()).lookingAt();
                        }
                    }
                }
            }
            return false;
        }

        public HttpResult pair(String code) throws Exception {
            return pairSecure(code);
        }

        public HttpResult sendHandoffJson(String jsonBody, String nonceOverride, String tsOverride) throws Exception {
            return request("POST", "/v1/handoff", jsonBody.getBytes(StandardCharsets.UTF_8),
                    "application/json; charset=utf-8", true, nonceOverride, tsOverride, "", null);
        }

        public HttpResult sendConfigJson(String jsonBody) throws Exception {
            return request("POST", "/v1/config", jsonBody.getBytes(StandardCharsets.UTF_8),
                    "application/json; charset=utf-8", true, null, null, "", null);
        }

        /** L07: resolve a public link through the paired desktop engine (signed + pinned). */
        public HttpResult sendResolveJson(String jsonBody) throws Exception {
            return sendResolveJson(jsonBody, null, null);
        }

        public HttpResult sendResolveJson(String jsonBody, String nonceOverride, String tsOverride) throws Exception {
            return request("POST", "/v1/resolve", jsonBody.getBytes(StandardCharsets.UTF_8),
                    "application/json; charset=utf-8", true, nonceOverride, tsOverride, "", null);
        }

        public HttpResult putChunk(String transferId, String filename, long offset, long totalSize,
                                   String expectedSha256, byte[] chunk) throws Exception {
            String encName = URLEncoder.encode(sanitizeFilename(filename), "UTF-8")
                    .replace("+", "%20");
            String meta = transferMetaDigest(String.valueOf(offset), String.valueOf(totalSize), encName, expectedSha256);
            String[][] extra = {
                    {"X-Offset", String.valueOf(offset)},
                    {"X-Total-Size", String.valueOf(totalSize)},
                    {"X-Filename", encName},
                    {"X-Sha256", expectedSha256},
            };
            return request("PUT", "/v1/transfer/" + transferId, chunk,
                    "application/octet-stream", true, null, null, meta, extra);
        }

        public HttpResult transferStatus(String transferId) throws Exception {
            return request("GET", "/v1/transfer/" + transferId, new byte[0], null, true, null, null, "", null);
        }

        public HttpResult cancelTransfer(String transferId) throws Exception {
            return request("DELETE", "/v1/transfer/" + transferId, new byte[0], null, true, null, null, "", null);
        }
    }

    private static boolean isHex(String s, int minLen, int maxLen) {
        if (s == null || s.length() < minLen || s.length() > maxLen || (s.length() & 1) != 0) return false;
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            boolean ok = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
            if (!ok) return false;
        }
        return true;
    }

    private static String readAllUtf8(InputStream is) throws Exception {
        final int maxBytes = 256 * 1024;
        try (InputStream in = is; ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            byte[] buf = new byte[4096];
            int n, total = 0;
            while ((n = in.read(buf)) != -1) {
                total += n;
                if (total > maxBytes) throw new IllegalStateException("response_too_large");
                out.write(buf, 0, n);
            }
            return new String(out.toByteArray(), StandardCharsets.UTF_8);
        }
    }

    private static String randomHex(int bytesLen) {
        byte[] b = new byte[bytesLen];
        RNG.nextBytes(b);
        return toHex(b);
    }

    private static String toHex(byte[] b) {
        StringBuilder sb = new StringBuilder(b.length * 2);
        for (byte x : b) sb.append(String.format("%02x", x & 0xFF));
        return sb.toString();
    }

    private static byte[] fromHex(String hex) {
        String s = hex.trim();
        if ((s.length() & 1) != 0) throw new IllegalArgumentException("Odd hex length");
        byte[] out = new byte[s.length() / 2];
        for (int i = 0; i < out.length; i++) {
            out[i] = (byte) Integer.parseInt(s.substring(i * 2, i * 2 + 2), 16);
        }
        return out;
    }
}
