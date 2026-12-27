package app.link.mobile;

import java.io.IOException;
import java.util.*;

/** Pure-JVM assertions for the Bilibili subtitle JSON -> SRT bridge. */
public final class S08SubtitleJsonChecks {
    private static int passed;

    private S08SubtitleJsonChecks() {}

    private static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
        passed++;
    }

    private interface Call {
        void run() throws Exception;
    }

    private static void expectIOException(Call call, String label) {
        try {
            call.run();
        } catch (IOException expected) {
            check(expected.getMessage() != null && !expected.getMessage().trim().isEmpty(),
                    label + " has explanatory message");
            return;
        } catch (Exception other) {
            throw new AssertionError(label + " threw unexpected " + other, other);
        }
        throw new AssertionError(label + " did not throw");
    }

    private static void normalSrtAndStableSort() throws IOException {
        String json = "{\"font_size\":0.4,\"font_color\":\"#FFFFFF\",\"background_color\":\"#000000\","
                + "\"body\":["
                + "{\"from\":2.5,\"to\":4.0,\"content\":\"第二行\\n换行\"},"
                + "{\"from\":0.12,\"to\":2.5,\"content\":\"你好\"},"
                + "{\"from\":4.0,\"to\":5.0,\"content\":\"第三行<br>下一行\"}"
                + "]}";
        List<BiliSubtitle.SubtitleLine> lines = BiliSubtitleJson.parseBodyLines(json);
        check(lines.size() == 3, "normal body count");
        check(Math.abs(lines.get(0).fromSeconds() - 0.12) < 1e-9
                && Math.abs(lines.get(1).fromSeconds() - 2.5) < 1e-9
                && Math.abs(lines.get(2).fromSeconds() - 4.0) < 1e-9, "sorted by from");
        check("你好".equals(lines.get(0).content()), "first line text");
        check("第二行\n换行".equals(lines.get(1).content()), "multiline content preserved");
        check("第三行<br>下一行".equals(lines.get(2).content()), "raw markup preserved in parsed lines");

        String expected = "1\n"
                + "00:00:00,120 --> 00:00:02,500\n"
                + "你好\n\n"
                + "2\n"
                + "00:00:02,500 --> 00:00:04,000\n"
                + "第二行\n换行\n\n"
                + "3\n"
                + "00:00:04,000 --> 00:00:05,000\n"
                + "第三行\n下一行\n\n";
        String srt = BiliSubtitleJson.toSrt(json);
        check(expected.equals(srt), "SRT format, numbering, Chinese and multiline");
        check(srt.equals(BiliSubtitle.toSrt(lines)), "bridge SRT equals BiliSubtitle output");

        boolean immutable = false;
        try {
            lines.add(new BiliSubtitle.SubtitleLine(0, 1, "x"));
        } catch (UnsupportedOperationException expectedImmutable) {
            immutable = true;
        }
        check(immutable, "parsed list is immutable");

        String sameFrom = "{\"body\":["
                + "{\"from\":1,\"to\":2,\"content\":\"A\"},"
                + "{\"from\":0.5,\"to\":1,\"content\":\"Z\"},"
                + "{\"from\":1,\"to\":2,\"content\":\"B\"}"
                + "]}";
        List<BiliSubtitle.SubtitleLine> stable = BiliSubtitleJson.parseBodyLines(sameFrom);
        check(stable.size() == 3 && "Z".equals(stable.get(0).content())
                && "A".equals(stable.get(1).content()) && "B".equals(stable.get(2).content()),
                "equal from preserves original order");
    }

    private static void precisionAndExistingRules() throws IOException {
        String json = "{\"body\":["
                + "{\"from\":0.12,\"to\":2.5,\"content\":\"精度\"},"
                + "{\"from\":1.2345,\"to\":1.2345,\"content\":\"等时\"},"
                + "{\"from\":3,\"to\":2,\"content\":\"倒序\"}"
                + "]}";
        String expected = "1\n"
                + "00:00:00,120 --> 00:00:02,500\n"
                + "精度\n\n"
                + "2\n"
                + "00:00:01,235 --> 00:00:01,236\n"
                + "等时\n\n"
                + "3\n"
                + "00:00:03,000 --> 00:00:03,001\n"
                + "倒序\n\n";
        check(expected.equals(BiliSubtitleJson.toSrt(json)),
                "millisecond rounding and to<=from existing BiliSubtitle rule");

        String markup = "{\"body\":[{\"from\":1,\"to\":2,"
                + "\"content\":\"<b> A </b>{x}<br/>B\\r\\n\\r\\n\\r\\nC\"}]}";
        String srt = BiliSubtitleJson.toSrt(markup);
        check(("1\n00:00:01,000 --> 00:00:02,000\nA ｛x｝\nB\nC\n\n").equals(srt),
                "BiliSubtitle tag/brace/BR/blank-line cleanup preserved");
    }

    private static void blankAndLimits() throws IOException {
        String blanks = "{\"body\":["
                + "{\"from\":0.1,\"to\":0.2,\"content\":\"   \"},"
                + "{\"from\":0.2,\"to\":0.3,\"content\":\"\\n\\t\"},"
                + "{\"from\":0.3,\"to\":0.4},"
                + "{\"from\":0.4,\"to\":0.5,\"content\":null},"
                + "{\"from\":0.5,\"to\":0.6,\"content\":\"保留\"}"
                + "]}";
        List<BiliSubtitle.SubtitleLine> lines = BiliSubtitleJson.parseBodyLines(blanks);
        check(lines.size() == 1 && "保留".equals(lines.get(0).content()), "blank/missing content skipped");
        check(BiliSubtitleJson.toSrt(blanks).startsWith("1\n"), "SRT numbering skips blank rows");

        String longText = "{\"body\":[{\"from\":0,\"to\":1,\"content\":\""
                + "a".repeat(BiliSubtitleJson.MAX_TEXT_CHARS + 500) + "\"}]}";
        List<BiliSubtitle.SubtitleLine> truncated = BiliSubtitleJson.parseBodyLines(longText);
        check(truncated.size() == 1 && truncated.get(0).content().length() == BiliSubtitleJson.MAX_TEXT_CHARS,
                "single text truncated to max chars");

        String tooMany = tooManyBody(BiliSubtitleJson.MAX_BODY_ENTRIES + 1);
        expectIOException(() -> {
            BiliSubtitleJson.parseBodyLines(tooMany);
        }, "body count over limit");

        String oversized = " ".repeat(BiliSubtitleJson.MAX_JSON_CHARS + 1);
        long start = System.nanoTime();
        expectIOException(() -> {
            BiliSubtitleJson.parseBodyLines(oversized);
        }, "oversized JSON");
        long elapsedMs = (System.nanoTime() - start) / 1_000_000L;
        check(elapsedMs < 1_000L, "oversized JSON rejected quickly: " + elapsedMs + "ms");
    }

    private static String tooManyBody(int count) {
        StringBuilder out = new StringBuilder(count * 32 + 16);
        out.append("{\"body\":[");
        for (int i = 0; i < count; i++) {
            if (i > 0) out.append(',');
            out.append("{\"from\":0,\"to\":1,\"content\":\"x\"}");
        }
        out.append("]}");
        return out.toString();
    }

    private static void malformedInputs() {
        String[] malformed = {
                "",
                "{",
                "not json",
                "{\"font_size\":0.4}",
                "{\"body\":{}}",
                "{\"body\":\"text\"}",
                "{\"body\":null}",
                "{\"body\":[1]}",
                "{\"body\":[{\"from\":\"0\",\"to\":1,\"content\":\"x\"}]}",
                "{\"body\":[{\"from\":0,\"to\":null,\"content\":\"x\"}]}",
                "{\"body\":[{\"from\":0,\"to\":1,\"content\":12}]}",
                "{\"body\":[{\"from\":1e999,\"to\":2,\"content\":\"x\"}]}"
        };
        expectIOException(() -> {
            BiliSubtitleJson.parseBodyLines(null);
        }, "null JSON");
        for (int i = 0; i < malformed.length; i++) {
            final String sample = malformed[i];
            expectIOException(() -> {
                BiliSubtitleJson.parseBodyLines(sample);
            }, "malformed JSON case " + i);
        }
        String deep = "{\"body\":[" + "[".repeat(80) + "]".repeat(80) + "]}";
        expectIOException(() -> {
            BiliSubtitleJson.parseBodyLines(deep);
        }, "too deep JSON");
        expectIOException(() -> {
            BiliSubtitleJson.toSrt("{\"missing\":true}");
        }, "toSrt propagates malformed input");
    }

    private static void languageSelection() {
        Map<String, String> tracks = new LinkedHashMap<>();
        tracks.put("zh-CN", "{\"body\":[]}");
        tracks.put("zh-Hant", "{\"body\":[]}");
        tracks.put("en-US", "{\"body\":[]}");
        check("en-US".equals(BiliSubtitleJson.selectSubtitleTrack(
                tracks, List.of("ja-JP", "en-US", "zh-CN"))), "first available preferred language");
        check("zh-Hant".equals(BiliSubtitleJson.selectSubtitleTrack(
                tracks, List.of("zh-Hant", "en-US"))), "preference order beats map insertion order");
        check("zh-CN".equals(BiliSubtitleJson.selectSubtitleTrack(
                tracks, List.of("ZH_cn"))), "language code normalized for matching");
        check(BiliSubtitleJson.selectSubtitleTrack(tracks, List.of("fr-FR")) == null,
                "no available language returns null");
        check(BiliSubtitleJson.selectSubtitleTrack(null, List.of("zh-CN")) == null,
                "null map returns null");
        check(BiliSubtitleJson.selectSubtitleTrack(tracks, null) == null,
                "null preference returns null");
        check(BiliSubtitleJson.selectSubtitleTrack(Collections.emptyMap(), List.of("zh-CN")) == null,
                "empty map returns null");
        check(BiliSubtitleJson.selectSubtitleTrack(tracks, Collections.emptyList()) == null,
                "empty preference returns null");

        Map<String, String> withBlank = new LinkedHashMap<>();
        withBlank.put("ja-JP", null);
        withBlank.put("ko-KR", "   ");
        withBlank.put("en-US", "resource");
        List<String> prefs = Arrays.<String>asList(null, " ", "ja-JP", "ko-KR", "en-US");
        check("en-US".equals(BiliSubtitleJson.selectSubtitleTrack(withBlank, prefs)),
                "blank/null resources and preferences skipped without crash");
    }

    public static void main(String[] args) throws Exception {
        normalSrtAndStableSort();
        precisionAndExistingRules();
        blankAndLimits();
        malformedInputs();
        languageSelection();
        System.out.println("PASS " + passed + " S08SubtitleJsonChecks");
    }
}
