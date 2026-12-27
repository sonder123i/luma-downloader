package app.link.mobile;

import java.io.IOException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.List;
import java.util.Map;

/**
 * Pure-JDK bridge from Bilibili subtitle JSON text to {@link BiliSubtitle}.
 *
 * <p>Parsing is bounded: input JSON is capped at 4 MiB characters, body rows at
 * 20,000, and each line's content is truncated to 2,000 chars. Malformed JSON,
 * missing/non-array body, invalid rows, or limit violations throw a short
 * {@link IOException}; no external entities or code are evaluated.</p>
 */
public final class BiliSubtitleJson {
    public static final int MAX_JSON_CHARS = 4 * 1024 * 1024;
    public static final int MAX_BODY_ENTRIES = 20_000;
    public static final int MAX_TEXT_CHARS = 2_000;
    private static final int MAX_JSON_DEPTH = 64;

    private BiliSubtitleJson() {}

    /**
     * Parses body rows, skips blank content, keeps the original order for equal
     * {@code from} values, and returns an immutable list sorted by {@code from}.
     */
    public static List<BiliSubtitle.SubtitleLine> parseBodyLines(String json) throws IOException {
        if (json == null) throw new IOException("字幕 JSON 为空");
        if (json.length() > MAX_JSON_CHARS) throw new IOException("字幕 JSON 超过大小上限");
        checkNesting(json);
        Object parsed;
        try {
            parsed = MiniJson.parse(json);
        } catch (RuntimeException invalid) {
            throw new IOException("字幕 JSON 格式无效", invalid);
        }
        if (!(parsed instanceof Map)) throw new IOException("字幕 JSON 缺少 body 数组");
        Map<?, ?> root = (Map<?, ?>) parsed;
        Object bodyValue = root.get("body");
        if (!(bodyValue instanceof List)) throw new IOException("字幕 JSON 缺少 body 数组");
        List<?> body = (List<?>) bodyValue;
        if (body.size() > MAX_BODY_ENTRIES) throw new IOException("字幕条数超过上限");

        List<BiliSubtitle.SubtitleLine> lines = new ArrayList<>(body.size());
        for (Object row : body) {
            if (!(row instanceof Map)) throw new IOException("字幕行格式无效");
            Map<?, ?> map = (Map<?, ?>) row;
            Object fromValue = map.get("from");
            Object toValue = map.get("to");
            if (!(fromValue instanceof Number) || !(toValue instanceof Number)) {
                throw new IOException("字幕时间无效");
            }
            double from = ((Number) fromValue).doubleValue();
            double to = ((Number) toValue).doubleValue();
            if (!Double.isFinite(from) || !Double.isFinite(to)) throw new IOException("字幕时间无效");
            Object contentValue = map.get("content");
            if (contentValue == null) continue;
            if (!(contentValue instanceof String)) throw new IOException("字幕文本无效");
            String content = (String) contentValue;
            if (content.length() > MAX_TEXT_CHARS) content = content.substring(0, MAX_TEXT_CHARS);
            if (content.trim().isEmpty()) continue;
            lines.add(new BiliSubtitle.SubtitleLine(from, to, content));
        }
        lines.sort(Comparator.comparingDouble(BiliSubtitle.SubtitleLine::fromSeconds));
        return Collections.unmodifiableList(new ArrayList<>(lines));
    }

    /** Converts subtitle JSON directly to SRT using {@link BiliSubtitle#toSrt(List)} rules. */
    public static String toSrt(String json) throws IOException {
        return BiliSubtitle.toSrt(parseBodyLines(json));
    }

    /**
     * Returns the first available language key in {@code preferredLangOrder}.
     * Language keys are compared after trimming, lowercasing and treating '_' as '-'.
     * Entries with null/blank resource values are unavailable; no match returns null.
     */
    public static String selectSubtitleTrack(Map<String, String> lanToUrlOrJson, List<String> preferredLangOrder) {
        if (lanToUrlOrJson == null || lanToUrlOrJson.isEmpty()
                || preferredLangOrder == null || preferredLangOrder.isEmpty()) return null;
        for (String preferred : preferredLangOrder) {
            String wanted = normalizeLanguage(preferred);
            if (wanted == null) continue;
            for (Map.Entry<String, String> entry : lanToUrlOrJson.entrySet()) {
                String resource = entry.getValue();
                if (resource == null || resource.trim().isEmpty()) continue;
                if (wanted.equals(normalizeLanguage(entry.getKey()))) return entry.getKey();
            }
        }
        return null;
    }

    private static String normalizeLanguage(String code) {
        if (code == null) return null;
        String value = code.trim().replace('_', '-');
        return value.isEmpty() ? null : value.toLowerCase(java.util.Locale.ROOT);
    }

    static void checkNesting(String json) throws IOException {
        int depth = 0;
        boolean inString = false;
        boolean escaped = false;
        for (int i = 0; i < json.length(); i++) {
            char c = json.charAt(i);
            if (inString) {
                if (escaped) {
                    escaped = false;
                } else if (c == '\\') {
                    escaped = true;
                } else if (c == '"') {
                    inString = false;
                }
            } else if (c == '"') {
                inString = true;
            } else if (c == '{' || c == '[') {
                if (++depth > MAX_JSON_DEPTH) throw new IOException("字幕 JSON 嵌套过深");
            } else if ((c == '}' || c == ']') && depth > 0) {
                depth--;
            }
        }
    }
}
