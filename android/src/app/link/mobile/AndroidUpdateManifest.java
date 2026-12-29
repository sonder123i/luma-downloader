package app.link.mobile;

import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.KeyFactory;
import java.security.MessageDigest;
import java.security.PublicKey;
import java.security.Signature;
import java.security.spec.X509EncodedKeySpec;
import java.util.ArrayList;
import java.util.Base64;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

/**
 * Pure-JVM verifier for Android update metadata. It uses the same detached
 * ECDSA P-256 payload convention as the desktop updater, but pins the public
 * key in the APK so a changed metadata host cannot change update trust.
 */
public final class AndroidUpdateManifest {
    static final String KEY_ID = "luma-update-2026-12";
    private static final String PUBLIC_KEY_PEM =
            "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAE975VVKUBPbJ19960XSNrN2B/m6Ku"
            + "jhc6zDMYraL11+O/ItDKdvyC7kNwMwcV7F9ecKX9Uk6FfuU26rF2XMwh/g==";
    private static final int MAX_APK_BYTES = 1024 * 1024 * 1024;
    private static final int MAX_MIRRORS = 8;

    public final String version;
    public final int versionCode;
    public final long size;
    public final String sha256;
    public final String sourceSha;
    public final String releaseNotes;
    public final boolean forceUpdate;
    public final List<Mirror> mirrors;
    public final String rawJson;
    final AndroidUpdateDelta delta;

    public static final class Mirror {
        public final String id;
        public final String name;
        public final String url;

        Mirror(String id, String name, String url) {
            this.id = id;
            this.name = name;
            this.url = url;
        }
    }

    private AndroidUpdateManifest(
            String version,
            int versionCode,
            long size,
            String sha256,
            String sourceSha,
            String releaseNotes,
            boolean forceUpdate,
            List<Mirror> mirrors,
            AndroidUpdateDelta delta,
            String rawJson) {
        this.delta = delta;
        this.version = version;
        this.versionCode = versionCode;
        this.size = size;
        this.sha256 = sha256;
        this.sourceSha = sourceSha;
        this.releaseNotes = releaseNotes;
        this.forceUpdate = forceUpdate;
        this.mirrors = Collections.unmodifiableList(mirrors);
        this.rawJson = rawJson;
    }

    @SuppressWarnings("unchecked")
    public static AndroidUpdateManifest parseVerified(String text) {
        if (text == null || text.length() > 256 * 1024) {
            throw new IllegalArgumentException("更新清单过大或为空。");
        }
        Object decoded;
        try {
            decoded = MiniJson.parse(text);
        } catch (RuntimeException exc) {
            throw new IllegalArgumentException("更新清单不是有效 JSON。", exc);
        }
        if (!(decoded instanceof Map)) throw new IllegalArgumentException("更新清单不是 JSON 对象。");
        Map<String, Object> root = (Map<String, Object>) decoded;
        if (!Long.valueOf(2).equals(root.get("schemaVersion"))) {
            throw new IllegalArgumentException("不支持的更新清单版本。");
        }
        if (!"stable".equals(root.get("channel"))) {
            throw new IllegalArgumentException("更新渠道无效。");
        }
        if (!KEY_ID.equals(root.get("keyId"))) {
            throw new IllegalArgumentException("更新签名密钥不受信任。");
        }

        String signatureText = requiredString(root, "signature", 2048);
        byte[] signature;
        try {
            signature = Base64.getDecoder().decode(signatureText);
        } catch (IllegalArgumentException exc) {
            throw new IllegalArgumentException("更新清单签名格式无效。", exc);
        }

        Map<String, Object> payload = new LinkedHashMap<>(root);
        payload.remove("signature");
        String canonical = MiniJson.write(sortedValue(payload));
        boolean valid;
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256")
                    .digest(canonical.getBytes(StandardCharsets.UTF_8));
            PublicKey key = KeyFactory.getInstance("EC").generatePublic(
                    new X509EncodedKeySpec(Base64.getDecoder().decode(PUBLIC_KEY_PEM)));
            Signature verifier = Signature.getInstance("NONEwithECDSA");
            verifier.initVerify(key);
            verifier.update(digest);
            valid = verifier.verify(signature);
        } catch (Exception exc) {
            throw new IllegalArgumentException("更新清单验签失败。", exc);
        }
        if (!valid) throw new IllegalArgumentException("更新清单验签失败。");

        String version = requiredString(root, "version", 64);
        long rawCode = requiredLong(root, "versionCode");
        if (rawCode < 1 || rawCode > Integer.MAX_VALUE) {
            throw new IllegalArgumentException("更新 versionCode 无效。");
        }
        long size = requiredLong(root, "size");
        if (size < 1 || size > MAX_APK_BYTES) {
            throw new IllegalArgumentException("更新包大小无效。");
        }
        String sha256 = requiredString(root, "sha256", 64);
        if (!sha256.matches("[0-9a-f]{64}")) {
            throw new IllegalArgumentException("更新包 SHA-256 无效。");
        }
        String sourceSha = optionalString(root, "sourceSha", 64);
        if (!sourceSha.isEmpty() && !sourceSha.matches("[0-9a-f]{7,40}")) {
            throw new IllegalArgumentException("更新源码提交标识无效。");
        }
        String releaseNotes = optionalString(root, "releaseNotes", 20_000);
        Object force = root.get("forceUpdate");
        if (!(force instanceof Boolean)) throw new IllegalArgumentException("更新 forceUpdate 无效。");

        Object rawMirrors = root.get("mirrors");
        if (!(rawMirrors instanceof List)) throw new IllegalArgumentException("更新镜像列表无效。");
        List<?> entries = (List<?>) rawMirrors;
        if (entries.isEmpty() || entries.size() > MAX_MIRRORS) {
            throw new IllegalArgumentException("更新镜像数量无效。");
        }
        List<Mirror> mirrors = new ArrayList<>();
        for (Object entry : entries) {
            if (!(entry instanceof Map)) throw new IllegalArgumentException("更新镜像项无效。");
            Map<String, Object> item = (Map<String, Object>) entry;
            String id = requiredString(item, "id", 32);
            String name = requiredString(item, "name", 40);
            String url = requiredString(item, "url", 2048);
            if (!id.matches("[a-z0-9-]{1,32}")) {
                throw new IllegalArgumentException("更新镜像标识无效。");
            }
            try {
                URI uri = URI.create(url);
                if (!"https".equalsIgnoreCase(uri.getScheme())
                        || uri.getHost() == null
                        || uri.getRawUserInfo() != null) {
                    throw new IllegalArgumentException("更新镜像地址不安全。");
                }
            } catch (RuntimeException exc) {
                throw new IllegalArgumentException("更新镜像地址无效。", exc);
            }
            mirrors.add(new Mirror(id, name, url));
        }

        return new AndroidUpdateManifest(
                version,
                (int) rawCode,
                size,
                sha256,
                sourceSha,
                releaseNotes,
                (Boolean) force,
                mirrors,
                AndroidUpdateDelta.parse(root.get("androidReuse"), size),
                text);
    }

    private static String requiredString(Map<String, Object> values, String name, int maxLength) {
        String value = optionalString(values, name, maxLength);
        if (value.isEmpty()) throw new IllegalArgumentException("更新清单缺少 " + name + "。");
        return value;
    }

    private static String optionalString(Map<String, Object> values, String name, int maxLength) {
        Object raw = values.get(name);
        if (raw == null) return "";
        if (!(raw instanceof String)) throw new IllegalArgumentException(name + " 必须是字符串。");
        String value = ((String) raw).trim();
        if (value.length() > maxLength) throw new IllegalArgumentException(name + " 过长。");
        for (int i = 0; i < value.length(); i++) {
            if (Character.isISOControl(value.charAt(i))) {
                throw new IllegalArgumentException(name + " 包含控制字符。");
            }
        }
        return value;
    }

    private static long requiredLong(Map<String, Object> values, String name) {
        Object raw = values.get(name);
        if (!(raw instanceof Long)) throw new IllegalArgumentException(name + " 必须是整数。");
        return (Long) raw;
    }

    @SuppressWarnings("unchecked")
    private static Object sortedValue(Object value) {
        if (value instanceof Map) {
            TreeMap<String, Object> sorted = new TreeMap<>();
            for (Map.Entry<String, Object> entry : ((Map<String, Object>) value).entrySet()) {
                sorted.put(entry.getKey(), sortedValue(entry.getValue()));
            }
            return sorted;
        }
        if (value instanceof List) {
            List<Object> ordered = new ArrayList<>();
            for (Object item : (List<Object>) value) ordered.add(sortedValue(item));
            return ordered;
        }
        return value;
    }
}
