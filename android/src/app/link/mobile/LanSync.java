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
import java.util.Locale;
import java.util.Set;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/**
 * Pure-JVM zero-cloud LAN collaboration protocol and client (v0.5 L01-L06).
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
        BigInteger res = x2.multiply(z2.modPow(p.subtract(BigInteger.TWO), p)).mod(p);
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
                    String dk = URLDecoder.decode(k, StandardCharsets.UTF_8).trim().toLowerCase(Locale.ROOT);
                    if (SECRET_QUERY_KEYS.contains(dk)) return null;
                }
            }
            return s;
        } catch (Exception e) {
            return null;
        }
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

    /** Strictly LAN/loopback client mirroring link_downloader/lan_sync/client.py. */
    public static final class Client {
        private final String host;
        private final int port;
        private final String deviceId;
        private final String deviceName;
        private volatile String sessionKeyHex;

        public Client(String host, int port, String deviceId, String deviceName, String sessionKeyHex) {
            if (!isLanIp(host)) throw new IllegalArgumentException("Only RFC 1918 LAN or loopback IP allowed");
            this.host = host.trim();
            this.port = port;
            this.deviceId = deviceId;
            this.deviceName = deviceName;
            this.sessionKeyHex = sessionKeyHex == null ? "" : sessionKeyHex;
        }

        public void setSessionKeyHex(String hex) { this.sessionKeyHex = hex == null ? "" : hex; }
        public String getSessionKeyHex() { return sessionKeyHex; }

        public HttpResult request(String method, String path, byte[] body, String contentType,
                                  boolean signed, String nonceOverride, String tsOverride,
                                  String metaDigest, String[][] extraHeaders) throws Exception {
            byte[] payload = body == null ? new byte[0] : body;
            String hostPart = host.contains(":") && !host.startsWith("[") ? "[" + host + "]" : host;
            URL url = new URL("http://" + hostPart + ":" + port + path);
            HttpURLConnection conn = (HttpURLConnection) url.openConnection();
            conn.setConnectTimeout(5000);
            conn.setReadTimeout(15000);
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
                try (OutputStream os = conn.getOutputStream()) {
                    os.write(payload);
                }
            }
            int code = conn.getResponseCode();
            InputStream is = code >= 400 ? conn.getErrorStream() : conn.getInputStream();
            String respBody = is == null ? "" : readAllUtf8(is);
            conn.disconnect();
            return new HttpResult(code, respBody);
        }

        /** Two-step key-confirmed X25519 pairing.
         *  Client submits clientProof FIRST; server locks out after 5 wrong guesses
         *  and returns serverProof ONLY upon success (no single-request offline oracle). */
        public HttpResult pairSecure(String code) throws Exception {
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
            if (r1.status != 200 || (!r1.body.contains("\"ok\": true") && !r1.body.contains("\"ok\":true"))) {
                return r1;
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
            HttpResult r2 = request("POST", "/v1/pair/confirm", confirmJson.getBytes(StandardCharsets.UTF_8),
                    "application/json; charset=utf-8", false, null, null, "", null);
            if (r2.status != 200 || (!r2.body.contains("\"ok\": true") && !r2.body.contains("\"ok\":true"))) {
                return r2;
            }
            String sProof = extractJsonString(r2.body, "serverProof");
            if (sProof == null || !isHex(sProof.trim(), 64, 64)
                    || !MessageDigest.isEqual(
                        expServerProof.getBytes(StandardCharsets.US_ASCII),
                        sProof.trim().toLowerCase(Locale.ROOT).getBytes(StandardCharsets.US_ASCII))) {
                return new HttpResult(403, "{\"ok\":false,\"error\":\"server_proof_mismatch\"}");
            }
            this.sessionKeyHex = toHex(sessionKey);
            return r2;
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

        public HttpResult putChunk(String transferId, String filename, long offset, long totalSize,
                                   String expectedSha256, byte[] chunk) throws Exception {
            String encName = URLEncoder.encode(sanitizeFilename(filename), StandardCharsets.UTF_8)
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
            return out.toString(StandardCharsets.UTF_8);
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
