package app.link.mobile;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Pure-JVM language normalization, display naming, and priority sorting for comics.
 *
 * Priority order requested by users:
 *   0. Exact match with the phone's system language (e.g. zh-TW -> zh-tw, zh-CN -> zh)
 *   1. Same base language family as the phone's system language (e.g. zh-CN -> zh-hk/zh-tw)
 *   2. The comic's original language (e.g. ja for manga, ko for manhwa, zh for manhua)
 *   3. Common fallback order (zh, zh-hk, zh-tw, en, ja, ko)
 *   4. Remaining languages sorted alphabetically by readable label
 */
public final class ComicLanguage {
    private static final List<String> COMMON_FALLBACK = Arrays.asList("zh", "zh-hk", "zh-tw", "en", "ja", "ko");
    private static final Map<String, String> LABELS = new HashMap<>();

    static {
        LABELS.put("zh", "简体中文");
        LABELS.put("zh-hans", "简体中文");
        LABELS.put("zh-hk", "繁体中文（港）");
        LABELS.put("zh-tw", "繁体中文（台）");
        LABELS.put("zh-hant", "繁体中文");
        LABELS.put("zh-ro", "中文（罗马音）");
        LABELS.put("en", "英语");
        LABELS.put("ja", "日语");
        LABELS.put("ja-ro", "日语（罗马音）");
        LABELS.put("ko", "韩语");
        LABELS.put("ko-ro", "韩语（罗马音）");
        LABELS.put("fr", "法语");
        LABELS.put("de", "德语");
        LABELS.put("es", "西班牙语");
        LABELS.put("es-la", "西班牙语（拉美）");
        LABELS.put("pt", "葡萄牙语");
        LABELS.put("pt-br", "葡萄牙语（巴西）");
        LABELS.put("ru", "俄语");
        LABELS.put("it", "意大利语");
        LABELS.put("vi", "越南语");
        LABELS.put("id", "印尼语");
        LABELS.put("th", "泰语");
        LABELS.put("pl", "波兰语");
        LABELS.put("uk", "乌克兰语");
        LABELS.put("tr", "土耳其语");
        LABELS.put("ar", "阿拉伯语");
        LABELS.put("ms", "马来语");
        LABELS.put("nl", "荷兰语");
        LABELS.put("sv", "瑞典语");
        LABELS.put("cs", "捷克语");
        LABELS.put("hu", "匈牙利语");
        LABELS.put("ro", "罗马尼亚语");
        LABELS.put("fa", "波斯语");
        LABELS.put("hi", "印地语");
        LABELS.put("bn", "孟加拉语");
        LABELS.put("tl", "他加禄语");
        LABELS.put("my", "缅甸语");
    }

    private ComicLanguage() {}

    /** Extract the language code from a group id like {@code lang:zh-hk}. */
    public static String codeFromGroupId(String gid) {
        if (gid == null) return "";
        String raw = gid.startsWith("lang:") ? gid.substring(5) : gid;
        return normalizeTag(raw);
    }

    /** Normalize BCP-47 / Java locale tags into MangaDex-style lowercase tags. */
    public static String normalizeTag(String raw) {
        if (raw == null) return "";
        String tag = raw.trim().replace('_', '-').toLowerCase(Locale.ROOT);
        if (tag.isEmpty()) return "";
        // Strip trailing Unicode/script subtags that MangaDex does not use for Simplified/Traditional Chinese.
        if (tag.equals("zh-cn") || tag.equals("zh-sg") || tag.startsWith("zh-hans")) return "zh";
        if (tag.startsWith("zh-hant-hk") || tag.equals("zh-hk")) return "zh-hk";
        if (tag.startsWith("zh-hant-tw") || tag.startsWith("zh-hant-mo") || tag.equals("zh-tw") || tag.equals("zh-mo") || tag.equals("zh-hant")) {
            return "zh-tw";
        }
        return tag;
    }

    /** Base ISO language family (e.g. {@code zh-tw} -> {@code zh}, {@code pt-br} -> {@code pt}). */
    public static String baseLang(String raw) {
        String norm = normalizeTag(raw);
        int dash = norm.indexOf('-');
        return dash > 0 ? norm.substring(0, dash) : norm;
    }

    /** True if {@code lang} is an exact normalized match for the phone's system language. */
    public static boolean isExactSystemMatch(String lang, String systemTag) {
        String n = normalizeTag(lang);
        String sys = normalizeTag(systemTag);
        return !n.isEmpty() && !sys.isEmpty() && n.equals(sys);
    }

    /** True if {@code lang} matches the phone's base language family (including exact match). */
    public static boolean isSystemFamilyMatch(String lang, String systemTag) {
        String b = baseLang(lang);
        String sb = baseLang(systemTag);
        return !b.isEmpty() && !sb.isEmpty() && b.equals(sb);
    }

    /** True if {@code lang} matches the comic's original language (avoiding romanized variants). */
    public static boolean isOriginalMatch(String lang, String originalLang) {
        String n = normalizeTag(lang);
        String o = normalizeTag(originalLang);
        if (n.isEmpty() || o.isEmpty()) return false;
        if (n.endsWith("-ro") && !o.endsWith("-ro")) return false;
        return n.equals(o) || baseLang(n).equals(baseLang(o));
    }

    /**
     * Rank key: lower sorts earlier.
     * Returns {@code {tier, subRank}} encoded as a single integer.
     */
    public static int priorityRank(String lang, String systemTag, String originalLang) {
        String n = normalizeTag(lang);
        if (n.isEmpty()) return 9999;

        // Tier 0: exact system language match (e.g. phone zh-CN -> zh, phone zh-TW -> zh-tw)
        if (isExactSystemMatch(n, systemTag)) return 0;

        // Tier 1: same base family as system language (avoid romanized ahead of real translation)
        if (isSystemFamilyMatch(n, systemTag)) {
            boolean romanized = n.endsWith("-ro");
            int fb = commonFallbackIndex(n);
            return (romanized ? 150 : 100) + Math.min(fb, 40);
        }

        // Tier 2: comic's original language
        if (isOriginalMatch(n, originalLang)) {
            return n.equals(normalizeTag(originalLang)) ? 200 : 210;
        }

        // Tier 3: common fallback languages
        int fb = commonFallbackIndex(n);
        if (fb < COMMON_FALLBACK.size()) return 300 + fb;

        // Tier 4: everything else alphabetically
        return 400;
    }

    private static int commonFallbackIndex(String norm) {
        for (int i = 0; i < COMMON_FALLBACK.size(); i++) {
            String p = COMMON_FALLBACK.get(i);
            if (norm.equals(p)) return i;
        }
        return 99;
    }

    /** Human-readable Chinese label without ugly raw {@code 语言 xx} prefixes where avoidable. */
    public static String readableLabel(String raw) {
        String norm = normalizeTag(raw);
        if (norm.isEmpty()) return "未知语言";
        String known = LABELS.get(norm);
        if (known != null) return known;
        try {
            Locale loc = Locale.forLanguageTag(norm);
            String name = loc.getDisplayName(Locale.SIMPLIFIED_CHINESE);
            if (name != null && !name.trim().isEmpty() && !name.equalsIgnoreCase(norm)) {
                return name;
            }
        } catch (RuntimeException ignored) {
            // Fall through to raw code below.
        }
        String base = LABELS.get(baseLang(norm));
        if (base != null) return base + " (" + norm + ")";
        return norm.toUpperCase(Locale.ROOT);
    }

    /** Label with {@code （原版）} tag when it matches the comic's original language. */
    public static String groupDisplayLabel(String gid, String originalLang) {
        String code = codeFromGroupId(gid);
        return readableLabel(code);
    }

    /** Sort comic language groups by: system language -> original language -> common fallback -> alphabetical. */
    public static List<ComicPlan.Group> orderGroups(List<ComicPlan.Group> groups, String systemTag, String originalLang) {
        List<ComicPlan.Group> sorted = new ArrayList<>(groups);
        sorted.sort(Comparator
                .comparingInt((ComicPlan.Group g) -> {
                    if ("all".equals(g.groupId)) return -1;
                    return priorityRank(codeFromGroupId(g.groupId), systemTag, originalLang);
                })
                .thenComparing(g -> readableLabel(codeFromGroupId(g.groupId)))
                .thenComparing(g -> g.groupId));
        return sorted;
    }
}
