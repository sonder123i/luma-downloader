package app.link.mobile;

import java.net.URI;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/**
 * Pure-JDK Bilibili image URL normalization, original-image candidate ordering,
 * gallery de-duplication and incremental retry/filename planning.
 *
 * <p>Image identity is the case-sensitive normalized path only: mirrored hosts
 * {@code i0/i1/i2.hdslb.com} with the same path are one logical image. Bilibili
 * image hosts may carry an {@code @...} processing suffix after an image extension
 * (for example {@code .jpg@336w_336h_1c_!web-avatar.webp}); only that suffix is
 * stripped, never an {@code @} inside an ordinary filename. Strict mode restricts
 * hosts to {@code hdslb.com} / {@code *.hdslb.com} / {@code bilibili.com} /
 * {@code *.bilibili.com}; HTTP is always upgraded to HTTPS.</p>
 */
public final class BiliImageListPlan {
    private static final String[] IMAGE_EXTENSIONS = {
            ".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif"
    };
    private static final int MAX_FILENAME_BASE_CHARS = 80;

    private BiliImageListPlan() {}

    /** Immutable parsed image URL details used internally by pure helpers. */
    private static final class ParsedImage {
        final String normalizedUrl;
        final String originalVariantUrl;
        final String host;
        final String strippedPath;
        final String originalPath;
        final int port;
        final String query;

        ParsedImage(String normalizedUrl, String originalVariantUrl, String host,
                    String strippedPath, String originalPath, int port, String query) {
            this.normalizedUrl = normalizedUrl;
            this.originalVariantUrl = originalVariantUrl;
            this.host = host;
            this.strippedPath = strippedPath;
            this.originalPath = originalPath;
            this.port = port;
            this.query = query;
        }
    }

    /** Immutable gallery item with source position and original-first candidate chain. */
    public static final class GalleryItem {
        public final int sourceIndex;
        public final String primaryUrl;
        public final List<String> candidates;
        public final String identity;
        public final int mergedDuplicateCount;

        GalleryItem(int sourceIndex, String primaryUrl, List<String> candidates,
                    String identity, int mergedDuplicateCount) {
            this.sourceIndex = sourceIndex;
            this.primaryUrl = primaryUrl;
            this.candidates = Collections.unmodifiableList(new ArrayList<>(candidates));
            this.identity = identity;
            this.mergedDuplicateCount = mergedDuplicateCount;
        }

        public int sourceIndex() {
            return sourceIndex;
        }

        public String primaryUrl() {
            return primaryUrl;
        }

        public List<String> candidates() {
            return candidates;
        }

        public String identity() {
            return identity;
        }

        public int mergedDuplicateCount() {
            return mergedDuplicateCount;
        }
    }

    /** Immutable gallery planning summary. */
    public static final class GalleryPlan {
        public final List<GalleryItem> orderedItems;
        public final int totalInputCount;
        public final int validCount;
        public final int rejectedCount;
        public final List<String> rejectedReasons;
        public final int originalReportedCount;
        public final int effectiveUniqueCount;
        public final int mergedDuplicateCount;

        GalleryPlan(List<GalleryItem> orderedItems, int totalInputCount, int validCount,
                    int rejectedCount, List<String> rejectedReasons,
                    int originalReportedCount, int effectiveUniqueCount,
                    int mergedDuplicateCount) {
            this.orderedItems = Collections.unmodifiableList(new ArrayList<>(orderedItems));
            this.totalInputCount = totalInputCount;
            this.validCount = validCount;
            this.rejectedCount = rejectedCount;
            this.rejectedReasons = Collections.unmodifiableList(new ArrayList<>(rejectedReasons));
            this.originalReportedCount = originalReportedCount;
            this.effectiveUniqueCount = effectiveUniqueCount;
            this.mergedDuplicateCount = mergedDuplicateCount;
        }

        public List<GalleryItem> orderedItems() {
            return orderedItems;
        }

        public int totalInputCount() {
            return totalInputCount;
        }

        public int validCount() {
            return validCount;
        }

        public int rejectedCount() {
            return rejectedCount;
        }

        public List<String> rejectedReasons() {
            return rejectedReasons;
        }

        public int originalReportedCount() {
            return originalReportedCount;
        }

        public int effectiveUniqueCount() {
            return effectiveUniqueCount;
        }

        public int mergedDuplicateCount() {
            return mergedDuplicateCount;
        }
    }

    /**
     * Normalizes an image URL: only http/https, non-empty host and no userinfo;
     * upgrades HTTP to HTTPS, lowercases host, removes fragment, preserves query
     * and strips a Bilibili {@code @...} post-processing suffix from the path.
     * Throws IllegalArgumentException for unsafe/non-image inputs.
     */
    public static String normalizeImageUrl(String raw) {
        return parseImageUrl(raw).normalizedUrl;
    }

    /**
     * Logical image identity is the normalized path only (case-sensitive), so
     * i0/i1/i2 hosts or http/https spellings with the same path are one image.
     */
    public static String imageIdentity(String normalizedUrl) {
        return parseImageUrl(normalizedUrl).strippedPath;
    }

    /** Strict host whitelist for Bilibili image CDN and static subdomains. */
    public static boolean isAllowedImageHost(String host) {
        if (host == null) return false;
        String lower = host.trim().toLowerCase(Locale.ROOT);
        if (lower.isEmpty()) return false;
        return lower.equals("hdslb.com") || lower.endsWith(".hdslb.com")
                || lower.equals("bilibili.com") || lower.endsWith(".bilibili.com");
    }

    /**
     * Returns at most 3 unique ordered candidates:
     * 1) stripped original image URL;
     * 2) only when the input had a stripped {@code @} suffix, the original suffixed URL;
     * 3) only for i1/i2.hdslb.com, the i0.hdslb.com mirror with the same path/query.
     */
    public static List<String> candidateChain(String normalizedOrRawUrl, boolean strictHost) {
        ParsedImage parsed = parseImageUrl(normalizedOrRawUrl);
        if (strictHost && !isAllowedImageHost(parsed.host)) {
            throw new IllegalArgumentException("非白名单图床域名（严格模式）");
        }
        LinkedHashSet<String> out = new LinkedHashSet<>();
        out.add(parsed.normalizedUrl);
        if (parsed.originalVariantUrl != null && !parsed.originalVariantUrl.equals(parsed.normalizedUrl)) {
            out.add(parsed.originalVariantUrl);
        }
        if ("i1.hdslb.com".equals(parsed.host) || "i2.hdslb.com".equals(parsed.host)) {
            out.add(buildUrl("i0.hdslb.com", parsed.port, parsed.strippedPath, parsed.query));
        }
        List<String> list = new ArrayList<>();
        for (String url : out) {
            if (list.size() >= 3) break;
            list.add(url);
        }
        return Collections.unmodifiableList(list);
    }

    /**
     * Builds a gallery from input order. Invalid URLs are rejected with indexed
     * Chinese reasons; duplicate identities merge into the first item while
     * preserving relative order. Strict mode blocks non-whitelist hosts.
     */
    public static GalleryPlan buildGallery(List<String> rawUrls, boolean strictHost) {
        List<String> inputs = rawUrls == null ? Collections.emptyList() : rawUrls;
        int total = inputs.size();
        int valid = 0;
        int rejected = 0;
        List<String> reasons = new ArrayList<>();
        List<ItemBuilder> builders = new ArrayList<>();
        LinkedHashMap<String, ItemBuilder> byIdentity = new LinkedHashMap<>();
        for (int i = 0; i < total; i++) {
            String raw = inputs.get(i);
            try {
                List<String> chain = candidateChain(raw, strictHost);
                valid++;
                String primary = chain.get(0);
                String identity = imageIdentity(primary);
                ItemBuilder existing = byIdentity.get(identity);
                if (existing != null) {
                    existing.mergedDuplicateCount++;
                    continue;
                }
                ItemBuilder builder = new ItemBuilder(i + 1, primary, chain, identity);
                builders.add(builder);
                byIdentity.put(identity, builder);
            } catch (RuntimeException bad) {
                rejected++;
                String reason = bad.getMessage();
                if (reason == null || reason.trim().isEmpty()) {
                    reason = "非 HTTPS 图片或非法地址";
                }
                reasons.add("第 " + (i + 1) + " 张：" + reason);
            }
        }
        List<GalleryItem> items = new ArrayList<>(builders.size());
        for (ItemBuilder builder : builders) {
            items.add(new GalleryItem(builder.sourceIndex, builder.primaryUrl,
                    builder.candidates, builder.identity, builder.mergedDuplicateCount));
        }
        return new GalleryPlan(items, total, valid, rejected, reasons, total, items.size(),
                valid - items.size());
    }

    /** Returns not-yet-succeeded gallery items in original gallery order. */
    public static List<GalleryItem> planRetryFailed(GalleryPlan plan, Set<String> succeededIdentities) {
        if (plan == null) return Collections.emptyList();
        Set<String> succeeded = succeededIdentities == null
                ? Collections.emptySet() : succeededIdentities;
        List<GalleryItem> out = new ArrayList<>();
        for (GalleryItem item : plan.orderedItems) {
            if (!succeeded.contains(item.identity)) out.add(item);
        }
        return Collections.unmodifiableList(out);
    }

    /** Generates base_01.ext ... for a whole gallery in orderedItems order. */
    public static List<String> fileNames(GalleryPlan plan, String baseName) {
        if (plan == null) return Collections.emptyList();
        return fileNames(plan.orderedItems, baseName);
    }

    /** Generates continuous base_01.ext ... for a selected subset in its given order. */
    public static List<String> fileNames(List<GalleryItem> items, String baseName) {
        if (items == null || items.isEmpty()) return Collections.emptyList();
        String safeBase = safeBaseName(baseName);
        List<String> out = new ArrayList<>(items.size());
        int index = 1;
        for (GalleryItem item : items) {
            if (item == null) continue;
            String extension = extensionOf(item.primaryUrl);
            out.add(safeBase + "_" + String.format(Locale.ROOT, "%02d", index) + extension);
            index++;
        }
        return Collections.unmodifiableList(out);
    }

    private static final class ItemBuilder {
        final int sourceIndex;
        final String primaryUrl;
        final List<String> candidates;
        final String identity;
        int mergedDuplicateCount;

        ItemBuilder(int sourceIndex, String primaryUrl, List<String> candidates, String identity) {
            this.sourceIndex = sourceIndex;
            this.primaryUrl = primaryUrl;
            this.candidates = candidates;
            this.identity = identity;
        }
    }

    private static ParsedImage parseImageUrl(String raw) {
        if (raw == null) throw new IllegalArgumentException("非 HTTPS 图片或非法地址");
        String input = raw.trim();
        if (input.isEmpty()) throw new IllegalArgumentException("非 HTTPS 图片或非法地址");
        URI uri;
        try {
            uri = URI.create(input);
        } catch (IllegalArgumentException invalid) {
            throw new IllegalArgumentException("非 HTTPS 图片或非法地址");
        }
        String scheme = uri.getScheme();
        if (scheme == null || (!"http".equalsIgnoreCase(scheme) && !"https".equalsIgnoreCase(scheme))) {
            throw new IllegalArgumentException("非 HTTPS 图片或非法地址");
        }
        if (uri.getRawUserInfo() != null) {
            throw new IllegalArgumentException("图片地址含 userinfo，拒绝");
        }
        String host = uri.getHost();
        if (host == null || host.trim().isEmpty()) {
            throw new IllegalArgumentException("非 HTTPS 图片或非法地址");
        }
        host = host.toLowerCase(Locale.ROOT);
        String rawPath = uri.getRawPath();
        if (rawPath == null || rawPath.isEmpty()) {
            throw new IllegalArgumentException("图片路径缺少合法扩展名");
        }
        String strippedPath = isAllowedImageHost(host) ? stripBilibiliAtSuffix(rawPath) : rawPath;
        if (!hasImageExtension(strippedPath)) {
            throw new IllegalArgumentException("图片路径缺少合法扩展名");
        }
        int port = uri.getPort();
        String query = uri.getRawQuery();
        String normalized = buildUrl(host, port, strippedPath, query);
        String originalVariant = strippedPath.equals(rawPath)
                ? null : buildUrl(host, port, rawPath, query);
        return new ParsedImage(normalized, originalVariant, host, strippedPath, rawPath, port, query);
    }

    private static String stripBilibiliAtSuffix(String path) {
        int at = path.lastIndexOf('@');
        if (at <= 0 || at >= path.length() - 1) return path;
        String prefix = path.substring(0, at);
        return hasImageExtension(prefix) ? prefix : path;
    }

    private static boolean hasImageExtension(String path) {
        String lower = path.toLowerCase(Locale.ROOT);
        for (String extension : IMAGE_EXTENSIONS) {
            if (lower.endsWith(extension)) return true;
        }
        return false;
    }

    private static String extensionOf(String url) {
        try {
            URI uri = URI.create(url);
            String path = uri.getRawPath();
            if (path != null) {
                String lower = path.toLowerCase(Locale.ROOT);
                for (String extension : IMAGE_EXTENSIONS) {
                    if (lower.endsWith(extension)) return extension;
                }
            }
        } catch (IllegalArgumentException ignored) {
            // fall through to default
        }
        return ".jpg";
    }

    private static String buildUrl(String host, int port, String rawPath, String rawQuery) {
        StringBuilder out = new StringBuilder("https://").append(host);
        if (port != -1) out.append(':').append(port);
        out.append(rawPath);
        if (rawQuery != null && !rawQuery.isEmpty()) out.append('?').append(rawQuery);
        return out.toString();
    }

    private static String safeBaseName(String baseName) {
        if (baseName == null) return "image";
        String trimmed = baseName.trim();
        if (trimmed.isEmpty()) return "image";
        StringBuilder out = new StringBuilder(Math.min(trimmed.length(), MAX_FILENAME_BASE_CHARS));
        boolean lastUnderscore = false;
        for (int i = 0; i < trimmed.length() && out.length() < MAX_FILENAME_BASE_CHARS; i++) {
            char c = trimmed.charAt(i);
            boolean forbidden = c == '\\' || c == '/' || c == ':' || c == '*' || c == '?'
                    || c == '"' || c == '<' || c == '>' || c == '|' || c < 0x20 || c == 0x7f;
            char mapped = forbidden || Character.isWhitespace(c) ? '_' : c;
            if (mapped == '_' && lastUnderscore) continue;
            out.append(mapped);
            lastUnderscore = mapped == '_';
        }
        String clean = out.toString();
        int start = 0;
        int end = clean.length();
        while (start < end && (clean.charAt(start) == '.' || clean.charAt(start) == '_'
                || clean.charAt(start) == ' ')) start++;
        while (end > start && (clean.charAt(end - 1) == '.' || clean.charAt(end - 1) == '_'
                || clean.charAt(end - 1) == ' ')) end--;
        clean = clean.substring(start, end);
        return clean.isEmpty() ? "image" : clean;
    }
}
