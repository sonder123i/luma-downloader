package app.link.mobile;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

/** Pure-JVM assertions for PGC season JSON parsing and metadata inference. */
public final class S09SeasonJsonChecks {
    private static int passed;

    private S09SeasonJsonChecks() {}

    private interface Call {
        void run() throws Exception;
    }

    private static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
        passed++;
    }

    private static IOException expectIOException(Call call, String label) {
        try {
            call.run();
        } catch (IOException expected) {
            check(expected.getMessage() != null && !expected.getMessage().trim().isEmpty(),
                    label + " has message");
            return expected;
        } catch (Exception other) {
            throw new AssertionError(label + " threw unexpected " + other, other);
        }
        throw new AssertionError(label + " did not throw");
    }

    private static String row(long id, long cid, String title, String extraJson) {
        return "{\"id\":" + id + ",\"cid\":" + cid + ",\"title\":\"" + title + "\""
                + (extraJson == null || extraJson.isEmpty() ? "" : "," + extraJson) + "}";
    }

    private static String seasonJson(String episodesJson) {
        return "{\"code\":0,\"message\":\"success\",\"result\":{\"season_id\":1001,"
                + "\"title\":\" 测试番剧 \",\"episodes\":[" + episodesJson + "]}}";
    }

    private static BiliSeasonEpPlan.Ep find(List<BiliSeasonEpPlan.Ep> eps, long epId) {
        for (BiliSeasonEpPlan.Ep ep : eps) if (ep.epId == epId) return ep;
        return null;
    }

    private static void standardSeasonWithResultWrapper() throws IOException {
        String json = "{\"code\":0,\"message\":\"ok\",\"result\":{\"season_id\":1001,"
                + "\"title\":\" 测试番剧 \",\"episodes\":["
                + "{\"id\":9001,\"season_id\":1001,\"cid\":1101,\"title\":\"1\","
                + "\"long_title\":\" 第一话 \",\"badge\":\"\",\"badge_info\":{\"text\":\"限免\"}},"
                + "{\"id\":9002,\"season_id\":1001,\"cid\":1102,\"title\":\"2\","
                + "\"long_title\":\"第二话\",\"badge\":\"会员\",\"badge_info\":{\"text\":\"限免\"}},"
                + "{\"id\":9003,\"season_id\":1001,\"cid\":1103,\"title\":\"SP\","
                + "\"long_title\":\"特别篇\",\"badge_info\":{\"text\":\"独家\"}},"
                + "{\"id\":9004,\"season_id\":1001,\"cid\":1104,\"title\":\"先导片\"},"
                + "{\"id\":9101,\"season_id\":2002,\"cid\":1201,\"title\":\"他季1\"},"
                + "{\"id\":9005,\"season_id\":1001,\"title\":\"缺cid\"}"
                + "]}}";
        BiliSeasonJson.ParsedSeason parsed = BiliSeasonJson.parse(json);
        check(parsed.seasonId == 1001L && "测试番剧".equals(parsed.title),
                "season id/title parsed from result wrapper");
        check(parsed.episodes.size() == 4, "four valid episodes parsed");
        check(parsed.skippedForeignCount == 1, "foreign season row skipped and counted");
        check(parsed.skippedInvalidCount == 1, "missing-cid row skipped and counted");

        BiliSeasonEpPlan.Ep ep1 = find(parsed.episodes, 9001);
        BiliSeasonEpPlan.Ep ep2 = find(parsed.episodes, 9002);
        BiliSeasonEpPlan.Ep ep3 = find(parsed.episodes, 9003);
        BiliSeasonEpPlan.Ep ep4 = find(parsed.episodes, 9004);
        check(ep1 != null && ep1.seasonId == 1001L && ep1.cid == 1101L
                && "1".equals(ep1.title) && "第一话".equals(ep1.longTitle)
                && "限免".equals(ep1.badge) && ep1.kind == BiliSeasonEpPlan.Kind.MAIN
                && ep1.episodeNo == 1 && !ep1.restricted && ep1.restrictionCode == null,
                "episode 1 MAIN with 限免 badge_info fallback");
        check(ep2 != null && ep2.cid == 1102L && "2".equals(ep2.title)
                && "会员".equals(ep2.badge) && ep2.kind == BiliSeasonEpPlan.Kind.MAIN
                && ep2.episodeNo == 2 && ep2.restricted && ep2.needsVip()
                && "needVip".equals(ep2.restrictionCode),
                "episode 2 会员 restricted with direct badge priority");
        check(ep3 != null && ep3.cid == 1103L && "SP".equals(ep3.title)
                && "独家".equals(ep3.badge) && ep3.kind == BiliSeasonEpPlan.Kind.SP
                && ep3.episodeNo == 0 && !ep3.restricted,
                "SP episode inferred with badge_info");
        check(ep4 != null && ep4.cid == 1104L && "先导片".equals(ep4.title)
                && ep4.kind == BiliSeasonEpPlan.Kind.PREVIEW && ep4.episodeNo == 0,
                "preview episode inferred");
        check(find(parsed.episodes, 9101) == null && find(parsed.episodes, 9005) == null,
                "foreign/invalid rows not returned");
        boolean immutable = false;
        try {
            parsed.episodes.add(ep1);
        } catch (UnsupportedOperationException expected) {
            immutable = true;
        }
        check(immutable, "parsed episodes immutable");
    }

    private static void rootAndWrapperCompatibility() throws IOException {
        String rootDirect = "{\"season_id\":1001,\"title\":\"根对象\",\"episodes\":["
                + "{\"id\":9001,\"cid\":1101,\"title\":\"1\",\"badge_info\":{\"text\":\"限免\"}}"
                + "]}";
        BiliSeasonJson.ParsedSeason root = BiliSeasonJson.parse(rootDirect);
        check(root.seasonId == 1001L && "根对象".equals(root.title)
                && root.episodes.size() == 1 && root.episodes.get(0).cid == 1101L
                && !root.episodes.get(0).restricted && "限免".equals(root.episodes.get(0).badge),
                "root object without result wrapper parses");

        String fallbackRoot = "{\"result\":{\"no_episodes\":true},\"season_id\":1001,"
                + "\"episodes\":[{\"id\":9002,\"cid\":1102,\"title\":\"2\"}]}";
        BiliSeasonJson.ParsedSeason fallback = BiliSeasonJson.parse(fallbackRoot);
        check(fallback.seasonId == 1001L && fallback.episodes.size() == 1
                && fallback.episodes.get(0).epId == 9002L,
                "result without episodes falls back to root object");

        String rootSeasonId = "{\"season_id\":1001,\"result\":{\"episodes\":["
                + "{\"id\":9003,\"cid\":1103,\"title\":\"3\"}]}}";
        BiliSeasonJson.ParsedSeason fallbackSeason = BiliSeasonJson.parse(rootSeasonId);
        check(fallbackSeason.seasonId == 1001L && fallbackSeason.episodes.size() == 1
                && fallbackSeason.episodes.get(0).episodeNo == 3,
                "result episodes can use root season_id fallback");
    }

    private static void restrictedAndKindMatrix() throws IOException {
        List<String> rows = new ArrayList<>();
        rows.add(row(9101, 101, "1", "\"badge\":\"限免\""));
        rows.add(row(9102, 102, "2", "\"need_vip\":true"));
        rows.add(row(9103, 103, "3", "\"vip\":1"));
        rows.add(row(9104, 104, "4", "\"vip\":{\"free\":false}"));
        rows.add(row(9105, 105, "5", "\"vip\":{\"status\":1}"));
        rows.add(row(9106, 106, "6", "\"badge\":\"会员限免\""));
        rows.add(row(9107, 107, "7", "\"need_login\":true"));
        rows.add(row(9108, 108, "12.5", null));
        rows.add(row(9201, 201, "SP", null));
        rows.add(row(9202, 202, "特别篇", null));
        rows.add(row(9203, 203, "特典", null));
        rows.add(row(9204, 204, "先导片", null));
        rows.add(row(9205, 205, "预告", null));
        rows.add(row(9206, 206, "PV01", null));
        rows.add(row(9207, 207, "片花", null));
        rows.add(row(9208, 208, "OAD", null));
        rows.add(row(9209, 209, "其他", null));
        rows.add(row(9210, 210, "sp2", "\"badge\":\"免费\""));
        BiliSeasonJson.ParsedSeason parsed = BiliSeasonJson.parse(
                seasonJson(String.join(",", rows)));
        check(parsed.episodes.size() == rows.size() && parsed.skippedInvalidCount == 0
                && parsed.skippedForeignCount == 0, "matrix rows all parsed");

        check(!find(parsed.episodes, 9101).restricted, "限免 is not restricted");
        check(find(parsed.episodes, 9102).restricted
                && find(parsed.episodes, 9102).needsVip(), "need_vip true restricted");
        check(find(parsed.episodes, 9103).restricted
                && find(parsed.episodes, 9103).needsVip(), "vip 1 restricted");
        check(find(parsed.episodes, 9104).restricted
                && find(parsed.episodes, 9104).needsVip(), "vip object free=false restricted");
        check(find(parsed.episodes, 9105).restricted
                && find(parsed.episodes, 9105).needsVip(), "vip object status=1 restricted");
        check(!find(parsed.episodes, 9106).restricted, "会员限免 stays unrestricted");
        check(find(parsed.episodes, 9107).restricted
                && find(parsed.episodes, 9107).needsLogin()
                && "needLogin".equals(find(parsed.episodes, 9107).restrictionCode),
                "need_login restricted as needLogin");

        BiliSeasonEpPlan.Ep decimal = find(parsed.episodes, 9108);
        check(decimal.kind == BiliSeasonEpPlan.Kind.MAIN && decimal.episodeNo == 12
                && "12.5".equals(decimal.title), "decimal episode title is MAIN with leading integer");
        for (long id : new long[]{9201, 9202, 9203}) {
            check(find(parsed.episodes, id).kind == BiliSeasonEpPlan.Kind.SP
                    && find(parsed.episodes, id).episodeNo == 0, "SP kind inferred for " + id);
        }
        for (long id : new long[]{9204, 9205, 9206, 9207}) {
            check(find(parsed.episodes, id).kind == BiliSeasonEpPlan.Kind.PREVIEW
                    && find(parsed.episodes, id).episodeNo == 0, "PREVIEW kind inferred for " + id);
        }
        check(find(parsed.episodes, 9208).kind == BiliSeasonEpPlan.Kind.OTHER
                && find(parsed.episodes, 9208).episodeNo == 0, "OAD inferred OTHER");
        check(find(parsed.episodes, 9209).kind == BiliSeasonEpPlan.Kind.OTHER
                && find(parsed.episodes, 9209).episodeNo == 0, "other label inferred OTHER");
        check(find(parsed.episodes, 9210).kind == BiliSeasonEpPlan.Kind.SP
                && !find(parsed.episodes, 9210).restricted, "lowercase sp and 免费 inferred");
    }

    private static void errorAndPrivacyChecks() {
        String badCode = "{\"code\":-404,\"message\":\"PRIVATE_COOKIE_ABC secret context\","
                + "\"result\":{\"season_id\":1001,\"episodes\":[]}}";
        IOException codeError = expectIOException(() -> BiliSeasonJson.parse(badCode),
                "non-zero code rejects");
        check(codeError.getMessage().contains("-404")
                && !codeError.getMessage().contains("PRIVATE_COOKIE_ABC")
                && !codeError.getMessage().contains("secret context"),
                "API code error omits upstream message");

        expectIOException(() -> BiliSeasonJson.parse(null), "null input");
        expectIOException(() -> BiliSeasonJson.parse(""), "empty input");
        expectIOException(() -> BiliSeasonJson.parse("  "), "blank input");
        expectIOException(() -> BiliSeasonJson.parse("not json"), "non-json input");
        expectIOException(() -> BiliSeasonJson.parse("[]"), "array root");
        expectIOException(() -> BiliSeasonJson.parse("{\"result\":{\"episodes\":[]}}"),
                "missing season_id");
        expectIOException(() -> BiliSeasonJson.parse("{\"result\":{\"season_id\":0,\"episodes\":[]}}"),
                "zero season_id");
        expectIOException(() -> BiliSeasonJson.parse("{\"result\":{\"season_id\":1001}}"),
                "missing episodes array");
        expectIOException(() -> BiliSeasonJson.parse("{\"result\":{\"season_id\":1001,\"episodes\":{}}}"),
                "episodes not array");
        expectIOException(() -> BiliSeasonJson.parse("{\"result\":{\"season_id\":\"bad\",\"episodes\":[]}}"),
                "non-numeric season_id");

        String rowTypes = "{\"result\":{\"season_id\":1001,\"episodes\":["
                + "null, 1, \"text\", {}, "
                + "{\"id\":1,\"cid\":0,\"title\":\"1\"}, "
                + "{\"id\":0,\"cid\":1,\"title\":\"1\"}, "
                + "{\"id\":2,\"cid\":2,\"title\":\" \"}, "
                + "{\"id\":3,\"cid\":3,\"title\":\"1\",\"season_id\":2002}, "
                + "{\"id\":4,\"cid\":4,\"title\":\"1\",\"season_id\":0}, "
                + "{\"id\":5,\"cid\":5,\"title\":\"1\"}"
                + "]}}";
        try {
            BiliSeasonJson.ParsedSeason parsed = BiliSeasonJson.parse(rowTypes);
            check(parsed.episodes.size() == 1 && parsed.episodes.get(0).epId == 5L,
                    "valid row survives malformed row types");
            check(parsed.skippedInvalidCount == 8 && parsed.skippedForeignCount == 1,
                    "malformed/foreign rows counted without CCE: invalid="
                            + parsed.skippedInvalidCount + " foreign=" + parsed.skippedForeignCount);
        } catch (IOException unexpected) {
            throw new AssertionError("row type tolerance threw " + unexpected, unexpected);
        }

        String oversized = String.valueOf(new char[BiliSeasonJson.MAX_JSON_CHARS + 1]);
        long start = System.nanoTime();
        expectIOException(() -> BiliSeasonJson.parse(oversized), "oversized JSON");
        long elapsedMs = (System.nanoTime() - start) / 1_000_000L;
        check(elapsedMs < 500L, "oversized JSON rejected quickly: " + elapsedMs + "ms");
    }

    public static void main(String[] args) throws Exception {
        standardSeasonWithResultWrapper();
        rootAndWrapperCompatibility();
        restrictedAndKindMatrix();
        errorAndPrivacyChecks();
        System.out.println("PASS " + passed + " S09SeasonJsonChecks");
    }
}
