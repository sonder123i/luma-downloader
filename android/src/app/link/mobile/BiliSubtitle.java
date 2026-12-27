package app.link.mobile;

import java.math.BigDecimal;
import java.math.RoundingMode;
import java.util.List;
import java.util.Locale;
import java.util.regex.Pattern;

/** Structured Bilibili subtitle body rows. Both timestamps are in seconds. */
public final class BiliSubtitle {
    private BiliSubtitle() {}

    public record SubtitleLine(double fromSeconds, double toSeconds, String content) {}

    private static final Pattern BREAK = Pattern.compile("(?i)<br\\s*/?>");
    private static final Pattern TAG = Pattern.compile("</?[a-zA-Z][^<>]*>");
    private static final Pattern EMPTY_LINES = Pattern.compile("\\n(?:[ \\t]*\\n)+");

    static long ticks(double seconds, int decimals) {
        if (!Double.isFinite(seconds)) throw new IllegalArgumentException("时间无效");
        return BigDecimal.valueOf(Math.max(0, seconds)).movePointRight(decimals)
                .setScale(0, RoundingMode.HALF_UP).longValueExact();
    }

    private static String stamp(long ms) {
        return String.format(Locale.ROOT, "%02d:%02d:%02d,%03d", ms / 3600000,
                ms / 60000 % 60, ms / 1000 % 60, ms % 1000);
    }

    public static String toSrt(List<SubtitleLine> lines) {
        StringBuilder out = new StringBuilder();
        int number = 0;
        for (SubtitleLine line : lines) {
            if (line.content == null) continue;
            String text = BREAK.matcher(line.content).replaceAll("\n");
            text = TAG.matcher(text).replaceAll("").replace('{', '｛').replace('}', '｝')
                    .replace("\r\n", "\n").replace('\r', '\n').trim();
            if (text.isEmpty()) continue;
            long start = ticks(line.fromSeconds, 3);
            long end = Math.max(Math.addExact(start, 1), ticks(line.toSeconds, 3));
            out.append(++number).append('\n').append(stamp(start)).append(" --> ")
                    .append(stamp(end)).append('\n')
                    .append(EMPTY_LINES.matcher(text).replaceAll("\n")).append("\n\n");
        }
        return out.toString();
    }

    /** Also used as the title of an embedded track. Keep the code for attachment identity. */
    public static String languageName(String code) {
        String key = code.trim().replace('_', '-').toLowerCase(Locale.ROOT);
        boolean automatic = key.startsWith("ai-");
        if (automatic) key = key.substring(3);
        String name = switch (key.split("-", 2)[0]) {
            case "zh" -> key.matches(".*-(hant|tw|hk|mo)(-.*)?") ? "中文（繁中）"
                    : key.equals("zh") ? "中文" : "中文（简中）";
            case "en" -> "英语";
            case "ja" -> "日语";
            case "ko" -> "韩语";
            default -> key.isEmpty() ? "待定" : key;
        };
        return automatic ? name + "（自动）" : name;
    }
}
