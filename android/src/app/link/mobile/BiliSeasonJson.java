package app.link.mobile;

import java.io.IOException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Pure-JDK parser bridge from Bilibili PGC {@code /pgc/view/web/season} JSON to
 * {@link BiliSeasonEpPlan.Ep} rows.
 *
 * <p>Input is bounded to 8 MiB characters; malformed JSON, missing/invalid
 * season_id or episodes, and non-zero API code throw a short IOException.
 * API error messages never echo the upstream message text. Candidate rows with
 * foreign season_id or missing/invalid id/cid/title are skipped and counted
 * instead of being converted into unsafe download entries.</p>
 */
public final class BiliSeasonJson {
    public static final int MAX_JSON_CHARS = 8 * 1024 * 1024;
    private static final int MAX_JSON_DEPTH = 64;

    private BiliSeasonJson() {}

    /** Immutable parsed season result. */
    public static final class ParsedSeason {
        public final long seasonId;
        public final String title;
        public final List<BiliSeasonEpPlan.Ep> episodes;
        public final int skippedForeignCount;
        public final int skippedInvalidCount;

        ParsedSeason(long seasonId, String title, List<BiliSeasonEpPlan.Ep> episodes,
                     int skippedForeignCount, int skippedInvalidCount) {
            this.seasonId = seasonId;
            this.title = title;
            this.episodes = Collections.unmodifiableList(new ArrayList<>(episodes));
            this.skippedForeignCount = skippedForeignCount;
            this.skippedInvalidCount = skippedInvalidCount;
        }

        public long seasonId() {
            return seasonId;
        }

        public String title() {
            return title;
        }

        public List<BiliSeasonEpPlan.Ep> episodes() {
            return episodes;
        }

        public int skippedForeignCount() {
            return skippedForeignCount;
        }

        public int skippedInvalidCount() {
            return skippedInvalidCount;
        }
    }

    /**
     * Parses a season JSON response. Throws IOException for all parse/limit/API-code
     * failures; row-level invalid rows are skipped and counted.
     */
    public static ParsedSeason parse(String json) throws IOException {
        if (json == null) throw new IOException("番剧 JSON 为空");
        if (json.length() > MAX_JSON_CHARS) throw new IOException("番剧 JSON 超过大小上限");
        if (json.trim().isEmpty()) throw new IOException("番剧 JSON 为空");
        checkNesting(json);
        Object parsed;
        try {
            parsed = MiniJson.parse(json);
        } catch (RuntimeException invalid) {
            throw new IOException("番剧 JSON 格式无效", invalid);
        }
        try {
            return parseRoot(parsed);
        } catch (IOException controlled) {
            throw controlled;
        } catch (RuntimeException malformed) {
            throw new IOException("番剧 JSON 解析失败", malformed);
        }
    }

    private static ParsedSeason parseRoot(Object parsed) throws IOException {
        if (!(parsed instanceof Map)) throw new IOException("番剧 JSON 根对象无效");
        Map<?, ?> root = (Map<?, ?>) parsed;
        checkApiCode(root);

        Map<?, ?> season = root;
        Object resultValue = root.get("result");
        if (resultValue instanceof Map) {
            Map<?, ?> result = (Map<?, ?>) resultValue;
            if (result.get("episodes") instanceof List) season = result;
        }
        long seasonId = positiveLong(season.get("season_id"));
        if (seasonId <= 0L && season != root) seasonId = positiveLong(root.get("season_id"));
        if (seasonId <= 0L) throw new IOException("番剧 JSON 缺少有效 season_id");
        Object episodesValue = season.get("episodes");
        if (!(episodesValue instanceof List)) throw new IOException("番剧 JSON 缺少 episodes 数组");
        String title = stringValue(season.get("title"));
        if (title == null && season != root) title = stringValue(root.get("title"));

        int skippedForeign = 0;
        int skippedInvalid = 0;
        List<BiliSeasonEpPlan.Ep> episodes = new ArrayList<>();
        for (Object rowValue : (List<?>) episodesValue) {
            if (!(rowValue instanceof Map)) {
                skippedInvalid++;
                continue;
            }
            Map<?, ?> row = (Map<?, ?>) rowValue;
            try {
                Object rowSeasonValue = row.get("season_id");
                if (rowSeasonValue != null) {
                    long rowSeason = positiveLong(rowSeasonValue);
                    if (rowSeason <= 0L) {
                        skippedInvalid++;
                        continue;
                    }
                    if (rowSeason != seasonId) {
                        skippedForeign++;
                        continue;
                    }
                }
                long epId = positiveLong(row.get("id"));
                if (epId <= 0L) epId = positiveLong(row.get("ep_id"));
                long cid = positiveLong(row.get("cid"));
                if (epId <= 0L || cid <= 0L) {
                    skippedInvalid++;
                    continue;
                }
                String label = labelText(row.get("title"));
                if (label == null) {
                    skippedInvalid++;
                    continue;
                }
                String longTitle = stringValue(row.get("long_title"));
                String badge = badgeText(row);
                boolean needVip = truthy(row.get("need_vip")) || vipRestricted(row.get("vip"));
                boolean badgeVip = badge != null && badge.contains("会员") && !badge.contains("限免");
                boolean needLogin = truthy(row.get("need_login"));
                boolean restricted = needVip || badgeVip || needLogin;
                String restrictionCode = restricted
                        ? ((needVip || badgeVip) ? "needVip" : "needLogin") : null;
                Inferred inferred = inferKind(label);
                episodes.add(new BiliSeasonEpPlan.Ep(seasonId, epId, cid, label, longTitle,
                        badge, inferred.episodeNo, inferred.kind, restricted, restrictionCode));
            } catch (RuntimeException rowInvalid) {
                skippedInvalid++;
            }
        }
        return new ParsedSeason(seasonId, title, episodes, skippedForeign, skippedInvalid);
    }

    private static void checkApiCode(Map<?, ?> root) throws IOException {
        if (!root.containsKey("code")) return;
        Long code = asLong(root.get("code"));
        if (code != null && code != 0L) {
            // Deliberately omit upstream message to avoid leaking risk-control/account context.
            throw new IOException("番剧 season 接口返回错误（code=" + code + "）");
        }
    }

    private static String badgeText(Map<?, ?> row) {
        String direct = stringValue(row.get("badge"));
        if (direct != null) return direct;
        Object badgeInfo = row.get("badge_info");
        if (badgeInfo instanceof Map) {
            String text = stringValue(((Map<?, ?>) badgeInfo).get("text"));
            if (text != null) return text;
        }
        if (badgeInfo instanceof String) return stringValue(badgeInfo);
        return null;
    }

    private static boolean truthy(Object value) {
        if (value instanceof Boolean) return (Boolean) value;
        if (value instanceof Number) {
            double d = ((Number) value).doubleValue();
            return Double.isFinite(d) && d != 0.0;
        }
        if (value instanceof String) {
            String text = ((String) value).trim();
            return "true".equalsIgnoreCase(text) || "1".equals(text);
        }
        return false;
    }

    private static boolean vipRestricted(Object value) {
        if (value == null) return false;
        if (value instanceof Boolean) return (Boolean) value;
        if (value instanceof Number) return ((Number) value).longValue() != 0L;
        if (value instanceof String) return truthy(value);
        if (value instanceof Map) {
            Map<?, ?> object = (Map<?, ?>) value;
            Object free = object.get("free");
            if (free instanceof Boolean) return !((Boolean) free);
            if (free instanceof Number) return ((Number) free).longValue() == 0L;
            if (free instanceof String) {
                String text = ((String) free).trim();
                if ("true".equalsIgnoreCase(text) || "1".equals(text)) return false;
                if ("false".equalsIgnoreCase(text) || "0".equals(text)) return true;
            }
            Object status = object.containsKey("status") ? object.get("status") : object.get("vip_status");
            Long statusValue = asLong(status);
            if (statusValue != null) return statusValue != 0L;
            Object flag = object.containsKey("is_vip") ? object.get("is_vip") : object.get("vip");
            if (flag instanceof Boolean) return (Boolean) flag;
            if (flag instanceof Number) return ((Number) flag).longValue() != 0L;
            return false;
        }
        return false;
    }

    private static final class Inferred {
        final BiliSeasonEpPlan.Kind kind;
        final int episodeNo;

        Inferred(BiliSeasonEpPlan.Kind kind, int episodeNo) {
            this.kind = kind;
            this.episodeNo = episodeNo;
        }
    }

    private static Inferred inferKind(String title) {
        String text = title.trim();
        int digits = 0;
        while (digits < text.length() && Character.isDigit(text.charAt(digits))) digits++;
        if (digits > 0) {
            boolean numeric = digits == text.length();
            if (!numeric && text.charAt(digits) == '.' && digits + 1 < text.length()) {
                numeric = true;
                for (int i = digits + 1; i < text.length(); i++) {
                    if (!Character.isDigit(text.charAt(i))) {
                        numeric = false;
                        break;
                    }
                }
            }
            if (numeric) {
                try {
                    long value = Long.parseLong(text.substring(0, digits));
                    if (value > 0L && value <= Integer.MAX_VALUE) {
                        return new Inferred(BiliSeasonEpPlan.Kind.MAIN, (int) value);
                    }
                } catch (NumberFormatException ignored) {
                    // fall through to OTHER zero
                }
                return new Inferred(BiliSeasonEpPlan.Kind.OTHER, 0);
            }
        }
        String upper = text.toUpperCase(Locale.ROOT);
        if (upper.contains("SP") || text.contains("特别篇") || text.contains("特典")) {
            return new Inferred(BiliSeasonEpPlan.Kind.SP, 0);
        }
        if (text.contains("先导") || text.contains("预告") || upper.contains("PV")
                || text.contains("片花")) {
            return new Inferred(BiliSeasonEpPlan.Kind.PREVIEW, 0);
        }
        return new Inferred(BiliSeasonEpPlan.Kind.OTHER, 0);
    }

    private static Long asLong(Object value) {
        if (value instanceof Number) {
            if (value instanceof Double || value instanceof Float) {
                double d = ((Number) value).doubleValue();
                if (!Double.isFinite(d) || d != Math.floor(d)
                        || d < Long.MIN_VALUE || d > Long.MAX_VALUE) return null;
                return (long) d;
            }
            return ((Number) value).longValue();
        }
        if (value instanceof String) {
            String text = ((String) value).trim();
            if (text.isEmpty()) return null;
            int start = text.charAt(0) == '-' || text.charAt(0) == '+' ? 1 : 0;
            if (start >= text.length()) return null;
            for (int i = start; i < text.length(); i++) {
                if (text.charAt(i) < '0' || text.charAt(i) > '9') return null;
            }
            try {
                return Long.parseLong(text);
            } catch (NumberFormatException overflow) {
                return null;
            }
        }
        return null;
    }

    private static long positiveLong(Object value) {
        Long parsed = asLong(value);
        return parsed != null && parsed > 0L ? parsed : -1L;
    }

    private static String labelText(Object value) {
        if (value instanceof String) return stringValue(value);
        if (value instanceof Number) {
            double d = ((Number) value).doubleValue();
            if (Double.isFinite(d) && d == Math.floor(d)) return String.valueOf(((Number) value).longValue());
            return stringValue(String.valueOf(value));
        }
        return null;
    }

    private static String stringValue(Object value) {
        if (!(value instanceof String)) return null;
        String text = ((String) value).trim();
        return text.isEmpty() ? null : text;
    }

    private static void checkNesting(String json) throws IOException {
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
                if (++depth > MAX_JSON_DEPTH) throw new IOException("番剧 JSON 嵌套过深");
            } else if ((c == '}' || c == ']') && depth > 0) {
                depth--;
            }
        }
    }
}
