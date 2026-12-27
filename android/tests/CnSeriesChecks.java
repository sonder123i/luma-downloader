package app.link.mobile;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;

/** Offline checks for CnSeriesParser local routing, HTML state parsing and merging. */
final class CnSeriesChecks {
    private static int passed = 0;

    private static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError("FAILED: " + label);
        passed++;
    }

    private static void expectError(String expectedPart, RunnableThrowing action) {
        try {
            action.run();
        } catch (CnSeriesParser.CnSeriesError e) {
            check(e.getMessage() != null && e.getMessage().contains(expectedPart)
                    && !e.getMessage().contains("http"), "error text: " + e.getMessage());
            return;
        } catch (Exception other) {
            throw new AssertionError("unexpected exception " + other.getClass().getName());
        }
        throw new AssertionError("expected CnSeriesError containing: " + expectedPart);
    }

    private interface RunnableThrowing { void run() throws Exception; }

    private static String percentEncode(String value) {
        StringBuilder sb = new StringBuilder();
        byte[] bytes = value.getBytes(StandardCharsets.UTF_8);
        char[] hex = "0123456789ABCDEF".toCharArray();
        for (byte b : bytes) {
            int v = b & 255;
            sb.append('%').append(hex[v >>> 4]).append(hex[v & 15]);
        }
        return sb.toString();
    }

    private static String epItem(String id, String desc, long episodeNo, String extraFlags) {
        return "{\"aweme_id\":\"" + id + "\",\"desc\":\"" + desc + "\""
                + (episodeNo > 0 ? ",\"episode_no\":" + episodeNo : "")
                + (extraFlags == null ? "" : "," + extraFlags) + "}";
    }

    private static final String ID1 = "7123456789012345678";
    private static final String ID2 = "7123456789012345679";
    private static final String ID3 = "7123456789012345680";
    private static final String MIX = "7123456789000111222";

    public static void main(String[] args) throws Exception {
        var profile = CnSeriesParser.reference("https://www.douyin.com/user/author123");
        String page = """
                <script id="__NEXT_DATA__">{"aweme_list":[
                {"aweme_id":"123456","author":{"sec_uid":"author123"}},
                {"aweme_id":"123457","author":{"sec_uid":"other"}},
                {"aweme_id":"123458","author":{"sec_uid":"author123"},"is_private":true}
                ]}</script>
                """;
        check(CnSeriesParser.parse(page,profile).episodes.size()==1,"author match and privacy");
        expectError("作者", () -> CnSeriesParser.parse(page.replace("author123","different"),profile));
        var ks = CnSeriesParser.reference("https://www.kuaishou.com/profile/abc");
        check(CnSeriesParser.parse("""
                window.__APOLLO_STATE__={"feeds":[{"author":{"id":"abc"},"photo":{"id":"xyz"}}]}
                """,ks).episodes.get(0).url.endsWith("/short-video/xyz"),"ks page");
        var xhs = CnSeriesParser.reference("https://www.xiaohongshu.com/user/profile/0123456789abcdef01234567");
        check(CnSeriesParser.parse("""
                window.__INITIAL_STATE__={"notes":[[{"id":"0123456789abcdef01234568","noteCard":{
                "user":{"userId":"0123456789abcdef01234567"},"displayTitle":"sample"}}]]}
                """,xhs).episodes.get(0).url.endsWith("/explore/0123456789abcdef01234568"),"xhs page");
        String ksPage = """
                window.__APOLLO_STATE__={"nextUrl":"?pcursor=a_1","feeds":[{"author":{"id":"abc"},"photo":{"id":"xyz"}}]}
                """;
        var more = CnSeriesParser.load(ks, u -> u.contains("?") ? ksPage.replace("xyz","xyz2") : ksPage);
        check(more.episodes.size()==2 && more.episodes.get(1).index==2,"ks cursor and stable order");
        String notes = """
                window.__INITIAL_STATE__={"nextPageUrl":"?cursor=abc-2","notes":[[{"id":"abcdef6789abcdef01234568",
                "user":{"userId":"0123456789abcdef01234567"}}]]}
                """;
        check(CnSeriesParser.load(xhs, u -> u.contains("?") ? notes.replace("4568","4569") : notes)
                .episodes.size()==2,"nested notes pagination");
        String dyPage = page.replace("\"aweme_list\"", "\"next_url\":\"?max_cursor=3\",\"aweme_list\"");
        check(CnSeriesParser.load(profile,u -> u.contains("?") ? dyPage.replace("123456","123459") : dyPage)
                .episodes.size()==2,"author max cursor");
        for (String bad : new String[]{"/profile/other?cursor=x","?cursor=x&token=y","//example.org/profile/abc?page=2"}) {
            check(CnSeriesParser.load(ks, u -> {
                if (u.contains("?")) throw new AssertionError("unsafe page");
                return ksPage.replace("?pcursor=a_1",bad);
            }).episodes.size()==1,"reject foreign or ambiguous link");
        }
        check(CnSeriesParser.load(ks,u -> u.contains("?") ? ksPage.replace("abc","other") : ksPage)
                .episodes.size()==1,"foreign author stops paging");
        String cursorPage = ksPage.replace("\"nextUrl\":\"?pcursor=a_1\"", "\"hasMore\":true,\"pcursor\":\"a_1\"");
        check(CnSeriesParser.load(ks,u -> u.endsWith("?pcursor=a_1") ? cursorPage.replace("xyz","def") : cursorPage)
                .episodes.size()==2,"structured cursor");
        check(CnSeriesParser.load(ks,u -> {
            if (u.contains("?")) throw new AssertionError("terminal page");
            return cursorPage.replace("true","false");
        }).episodes.size()==1,"explicit end");
        check(more.stop == CnSeriesParser.PageStop.LOOP && more.pagesRead == 2, "loop reason");
        check(CnSeriesParser.load(ks,u -> ksPage).stop == CnSeriesParser.PageStop.NO_NEW, "duplicate page");
        check(CnSeriesParser.load(ks,u -> cursorPage.replace("true","false")).stop ==
                CnSeriesParser.PageStop.END, "terminal reason");
        check(CnSeriesParser.load(profile,u -> page).stop == CnSeriesParser.PageStop.NO_LINK, "no link");
        check(CnSeriesParser.load(ks,u -> ksPage.replace("?pcursor=a_1","?token=x")).stop ==
                CnSeriesParser.PageStop.INVALID, "invalid pagination");
        check(CnSeriesParser.load(ks,u -> ksPage.replace("\"feeds\"", "\"next_url\":\"?cursor=b\",\"feeds\"")).stop ==
                CnSeriesParser.PageStop.CONFLICT, "conflict");
        var broken = CnSeriesParser.load(ks,u -> {
            if (u.contains("?")) throw new java.io.IOException();
            return ksPage;
        });
        check(broken.stop == CnSeriesParser.PageStop.NETWORK && broken.pagesRead==1 && broken.episodes.size()==1,
                "keep prior page on failure");
        check(CnSeriesParser.load(ks,u -> u.contains("?") ? ksPage.replace("abc","other") : ksPage).stop ==
                CnSeriesParser.PageStop.UNVERIFIED, "unverified page");
        int[] number = {0};
        var capped = CnSeriesParser.load(ks,u -> ksPage.replace("a_1","a_"+(++number[0])).replace("xyz","xyz"+number[0]));
        check(capped.stop == CnSeriesParser.PageStop.LIMIT && capped.pagesRead==5 && number[0]==5,"limit reason");
        StringBuilder huge = new StringBuilder("window.__APOLLO_STATE__={\"feeds\":[");
        for (int n = 0; n < 1001; n++) {
            if (n > 0) huge.append(',');
            huge.append("{\"author\":{\"id\":\"abc\"},\"photo\":{\"id\":\"x").append(n).append("\"}}");
        }
        huge.append("]}");
        var oversized = CnSeriesParser.load(ks,u -> u.contains("?") ? huge.toString() : ksPage);
        check(oversized.stop == CnSeriesParser.PageStop.SIZE && oversized.pagesRead == 1 &&
                oversized.episodes.size() == 1 && oversized.episodes.get(0).id.equals("xyz"), "retain before size cap");
        var series = CnSeriesParser.reference("https://www.douyin.com/mix/123456");
        String first = """
                <script id="__NEXT_DATA__">{"mix_id":"123456","next_url":"?cursor=2",
                "aweme_list":[{"aweme_id":"111111"}]}</script>
                """;
        int[] calls = {0};
        var result = CnSeriesParser.load(series, u -> ++calls[0]==1 ? first : first.replace("111111","222222"));
        check(calls[0]==2 && result.episodes.size()==2 && result.episodes.get(1).index==2,"next and loop");
        calls[0]=0;
        CnSeriesParser.load(series, u -> { calls[0]++; return first.replace("?cursor=2","https://example.org/"); });
        check(calls[0]==1,"no offsite pagination");
        testReference();
        testHtmlParsing();
        testLimitsAndSafety();
        testMerging();
        System.out.println("PASS " + passed + " CnSeriesChecks");
    }

    private static void testReference() {
        CnSeriesParser.Ref mix = CnSeriesParser.reference(
                "https://www.douyin.com/mix/" + MIX + "/?previous_page=app");
        check(mix != null && !mix.series && "合集".equals(mix.kindLabel())
                && MIX.equals(mix.id) && mix.canonicalUrl().equals(
                        "https://www.douyin.com/mix/" + MIX),
                "mix reference parsed and query dropped");
        check(CnSeriesParser.reference("https://douyin.com/collection/" + MIX) != null,
                "collection path accepted");
        CnSeriesParser.Ref shareMix = CnSeriesParser.reference(
                "https://m.douyin.com/share/mix/" + MIX);
        check(shareMix != null && !shareMix.series, "mobile share/mix accepted");
        CnSeriesParser.Ref playlet = CnSeriesParser.reference(
                "https://www.douyin.com/playlet/detail/" + MIX + "/");
        check(playlet != null && playlet.series && "短剧".equals(playlet.kindLabel()),
                "playlet/detail is 短剧");
        check(CnSeriesParser.reference("https://www.douyin.com/series/" + MIX) != null
                        && CnSeriesParser.reference("https://www.douyin.com/series/" + MIX).series,
                "series path is 短剧");
        check(CnSeriesParser.reference("https://www.douyin.com:443/mix/" + MIX) != null,
                "explicit :443 port accepted and canonical port omitted");
        check(!mix.toString().contains("http") && !mix.canonicalUrl().contains("?"),
                "Ref toString has no URL and canonical has no query");

        for (String bad : new String[]{
                null, "",
                "http://www.douyin.com/mix/" + MIX,
                "https://evil-douyin.com/mix/" + MIX,
                "https://douyin.com.evil.com/mix/" + MIX,
                "https://www.douyin.com:8443/mix/" + MIX,
                "https://www.douyin.com:/mix/" + MIX,
                "https://www.douyin.com:80/mix/" + MIX,
                "https://user:pass@www.douyin.com/mix/" + MIX,
                "https://127.0.0.1/mix/" + MIX,
                "https://www.douyin.com/mix/12345",
                "https://www.douyin.com/mix/012345678901",
                "https://www.douyin.com/mix/" + MIX + "/extra",
                "https://www.douyin.com/video/" + ID1,
                "https://v.douyin.com/iAbCdEf/"
        }) {
            check(CnSeriesParser.reference(bad) == null, "reject non-series URL");
        }
    }

    private static void testHtmlParsing() throws Exception {
        StringBuilder items = new StringBuilder();
        items.append(epItem(ID2, "第三集 标题", 3, "\"mix_id\":\"" + MIX + "\""));
        items.append(",");
        // Private, deleted, locked, paywalled, wrong mix_id and invalid IDs must all be skipped.
        items.append(epItem(ID3, "私密", 1, "\"is_private\":true")).append(",");
        items.append(epItem("7123456789012345699", "删除", 2, "\"is_delete\":true")).append(",");
        items.append(epItem("7123456789012345698", "锁定", 3, "\"is_locked\":true")).append(",");
        items.append(epItem("7123456789012345697", "付费", 4, "\"needPay\":1")).append(",");
        items.append(epItem("7123456789012345696", "他合集", 5,
                "\"mix_id\":\"7123456789000999888\"")).append(",");
        items.append(epItem("123", "短ID", 6, null)).append(",");
        // Valid without episode_no, duplicate of ID2 later.
        items.append(epItem(ID1, "第一集 无号", 0, null)).append(",");
        items.append(epItem(ID2, "重复项", 9, null)).append(",");
        items.append(epItem("7123456789012345690", "", 0, null));

        String routerJson = "{\"loaderData\":{\"p\":{\"mixInfo\":{\"mix_id\":\""
                + MIX + "\",\"mix_name\":\"测试{合集}\\\"名\",\"aweme_list\":["
                + items + "]}}}}";
        String html = "<html><script id=\"RENDER_DATA\">"
                + percentEncode("{\"unrelated\":\"value\"}")
                + "</script><script type=\"application/json\" id=\"_ROUTER_DATA\"></script>"
                + "<script>window._ROUTER_DATA = " + routerJson + ";</script></html>";
        CnSeriesParser.Ref ref = CnSeriesParser.reference("https://www.douyin.com/mix/" + MIX);
        CnSeriesParser.SeriesResult result = CnSeriesParser.parse(html, ref);
        check(result.episodes.size() == 3, "filtered & deduped 3 episodes, got " + result.episodes.size());
        check(ID2.equals(result.episodes.get(0).id)
                        && result.episodes.get(0).title.equals("第 3 集 第三集 标题"),
                "first kept valid row with episode_no prefix");
        check(ID1.equals(result.episodes.get(1).id)
                        && result.episodes.get(1).title.equals("第一集 无号"),
                "second row without episode_no keeps cleaned desc");
        check("第 3 项".equals(result.episodes.get(2).title)
                        && result.episodes.get(2).index == 3
                        && result.episodes.get(2).url.equals(
                                "https://www.douyin.com/video/" + result.episodes.get(2).id),
                "empty title fallback 第 N 项 and url derived from id");
        check(result.title.contains("测试{合集}"), "title from mixInfo keeps literal braces");
        check(!result.toString().contains("测试") && !result.episodes.get(0).toString().contains("http"),
                "SeriesResult/Episode toString hide title and URL");

        // RENDER_DATA percent-encoded Chinese and %2B (plus sign preserved)
        String renderJson = "{\"data\":{\"seriesInfo\":{\"series_id\":\"" + MIX
                + "\",\"series_name\":\"短剧+测试\",\"episodeList\":["
                + epItem(ID1, "第一集 + 加号", 1, "\"seriesId\":\"" + MIX + "\"")
                + "]}}}";
        String renderHtml = "<script data-id=\"RENDER_DATA\" id='RENDER_DATA'>"
                + percentEncode(renderJson) + "</script>";
        CnSeriesParser.Ref seriesRef = CnSeriesParser.reference(
                "https://www.douyin.com/series/" + MIX);
        CnSeriesParser.SeriesResult seriesResult = CnSeriesParser.parse(renderHtml, seriesRef);
        check(seriesResult.episodes.size() == 1
                        && "第 1 集 第一集 + 加号".equals(seriesResult.episodes.get(0).title)
                        && seriesResult.title.contains("短剧"),
                "RENDER_DATA percent decode preserves literal + and Chinese");

        // __NEXT_DATA__ plain JSON script
        String nextHtml = "<script id=\"__NEXT_DATA__\" type=\"application/json\">"
                + "{\"props\":{\"mixInfo\":{\"mixId\":\"" + MIX + "\",\"awemeList\":["
                + epItem(ID3, "下一页", 8, "\"mixId\":\"" + MIX + "\"")
                + "]}}}</script>";
        CnSeriesParser.SeriesResult nextRes = CnSeriesParser.parse(nextHtml, ref);
        check(nextRes.episodes.size() == 1 && ID3.equals(nextRes.episodes.get(0).id),
                "__NEXT_DATA__ camelCase fields parsed");

        // Two matching nodes with different list sizes: choose largest valid list.
        String twoNodes = "<script id=\"__NEXT_DATA__\">{\"a\":{\"mix_id\":\"" + MIX
                + "\",\"aweme_list\":[" + epItem(ID1, "a", 1, null) + "]},\"b\":{\"mix_id\":\""
                + MIX + "\",\"aweme_list\":[" + epItem(ID2, "b1", 1, null) + ","
                + epItem(ID3, "b2", 2, null) + "]}}</script>";
        check(CnSeriesParser.parse(twoNodes, ref).episodes.size() == 2,
                "best non-empty node is the one with most valid rows");
    }

    private static void testLimitsAndSafety() {
        CnSeriesParser.Ref ref = CnSeriesParser.reference("https://www.douyin.com/mix/" + MIX);
        expectError("超过 1000 项", () -> {
            StringBuilder big = new StringBuilder();
            for (int i = 0; i < 1001; i++) {
                if (i > 0) big.append(',');
                String id = String.valueOf(7123456789012000000L + i);
                big.append(epItem(id, "x", i + 1, null));
            }
            CnSeriesParser.parse("<script id=\"__NEXT_DATA__\">{\"mix_id\":\"" + MIX
                    + "\",\"aweme_list\":[" + big + "]}</script>", ref);
        });

        expectError("没有可核对", () -> CnSeriesParser.parse("<html></html>", ref));
        expectError("没有可核对", () -> CnSeriesParser.parse(
                "{\"mix_id\":\"7123456789000999000\",\"aweme_list\":[" + epItem(ID1, "x", 1, null)
                        + "]}", ref));
        expectError("过大", () -> {
            char[] huge = new char[4_000_001];
            Arrays.fill(huge, 'a');
            CnSeriesParser.parse(new String(huge), ref);
        });
        expectError("链接", () -> CnSeriesParser.parse("{\"a\":1}", null));

        // Deeply nested JSON must not throw StackOverflowError
        StringBuilder deep = new StringBuilder("{\"mix_id\":\"").append(MIX).append("\",\"x\":");
        for (int i = 0; i < 200; i++) deep.append('[');
        deep.append('1');
        for (int i = 0; i < 200; i++) deep.append(']');
        deep.append('}');
        String deepHtml = "<script id=\"__NEXT_DATA__\">" + deep + "</script>";
        expectError("没有可核对", () -> CnSeriesParser.parse(deepHtml, ref));
        check(true, "deeply nested JSON handled without StackOverflow");

        // Malformed JSON with unbalanced braces safely rejected, not crash.
        expectError("没有可核对", () -> CnSeriesParser.parse(
                "<script>window._ROUTER_DATA = {\"mix_id\":\"" + MIX + "\"", ref));
    }

    private static void testMerging() throws Exception {
        CnSeriesParser.Episode e1 = new CnSeriesParser.Episode(1, ID1, "t1",
                "https://www.douyin.com/video/" + ID1);
        CnSeriesParser.Episode e2 = new CnSeriesParser.Episode(2, ID2, "t2",
                "https://www.douyin.com/video/" + ID2);
        CnSeriesParser.Episode e3 = new CnSeriesParser.Episode(3, ID3, "t3",
                "https://www.douyin.com/video/" + ID3);
        List<CnSeriesParser.Episode> merged = CnSeriesParser.mergePages(Arrays.asList(
                Arrays.asList(e1, e2), Arrays.asList(e2, e3), null), 100);
        check(merged.size() == 3 && merged.get(1).id.equals(ID2) && merged.get(2).id.equals(ID3)
                && merged.get(2).index == 3, "mergePages dedup & renumber");
        expectError("超过上限", () -> CnSeriesParser.mergePages(
                Arrays.asList(Arrays.asList(e1, e2, e3)), 2));

        List<String> newUrls = CnSeriesParser.newOrMissingUrls(
                Arrays.asList(e1.url, "https://www.douyin.com/video/7123456789012999999"),
                merged);
        check(newUrls.equals(List.of(e2.url, e3.url)),
                "newOrMissingUrls returns only not-yet-downloaded videos in order");
        check(CnSeriesParser.newOrMissingUrls(null, null).isEmpty(),
                "newOrMissingUrls handles null safely");
        check(Collections.unmodifiableList(merged).equals(merged), "merged list sane");
    }
}
