package app.link.mobile;

import java.net.URI;

/** Offline checks for LinkPlanner/Sources routing of Bilibili lists, opus, and Douyin series. */
final class SiteRouteChecks {
    private static int count = 0;

    private static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError("FAILED: " + label);
        count++;
    }

    private static LinkPlanner.Item single(String url) {
        LinkPlanner.Result plan = LinkPlanner.plan(url);
        check(plan.items.size() == 1, "expected one planned item for " + url + " got " + plan.items.size());
        check(plan.items.get(0).url.equals(url), "ShareParser preserved URL " + url + " got " + plan.items.get(0).url);
        return plan.items.get(0);
    }

    private static void expectKind(String url, LinkPlanner.Kind kind, String source) {
        LinkPlanner.Item item = single(url);
        check(item.kind == kind, "expected " + kind + " for " + url + " got " + item.kind);
        check(!item.batchable, "must not be batchable: " + url);
        if (source != null) check(source.equals(item.source), "source mismatch for " + url + ": " + item.source);
    }

    public static void main(String[] args) {
        testBiliVideoUnchanged();
        testBiliOpus();
        testBiliLists();
        testHostAndAuthoritySafety();
        testDouyinSeries();
        expectKind("https://www.douyin.com/user/author123", LinkPlanner.Kind.CN_MEDIA, "douyin");
        expectKind("https://www.xiaohongshu.com/user/profile/0123456789abcdef01234567", LinkPlanner.Kind.CN_MEDIA, "xiaohongshu");
        expectKind("https://www.kuaishou.com/profile/12345", LinkPlanner.Kind.CN_MEDIA, "kuaishou");
        check(Sources.cnAuthor(URI.create("https://www.douyin.com/user/author123?modal_id=12345")) == null, "modal isn't a profile");
        check(Sources.cnAuthor(URI.create("https://www.kuaishou.com.example.org/profile/12345")) == null, "foreign profile");
        testOutcomesAndCounts();
        testParserParity();
        System.out.println("PASS " + count + " SiteRouteChecks");
    }

    private static void testBiliVideoUnchanged() {
        String bv = "BV1xx411c7mD";
        expectKind("https://www.bilibili.com/video/" + bv + "/", LinkPlanner.Kind.BILI, null);
        expectKind("https://www.bilibili.com/video/" + bv + "/?p=2", LinkPlanner.Kind.BILI, null);
        expectKind("https://bilibili.com/video/av170001", LinkPlanner.Kind.BILI, null);
        expectKind("https://m.bilibili.com/video/" + bv, LinkPlanner.Kind.BILI, null);
        expectKind("https://b23.tv/AbCdEf", LinkPlanner.Kind.BILI, null);
        expectKind("https://bili2233.cn/AbCdEf", LinkPlanner.Kind.BILI, null);
        expectKind("http://www.bilibili.com/video/" + bv, LinkPlanner.Kind.BILI, null);

        check(Sources.bili(URI.create("https://space.bilibili.com/12345/video")), "Sources.bili space host");
        check(!Sources.bili(URI.create("https://space.bilibili.com:443/12345/video")), "Sources.bili explicit port stays strict");
        check(!Sources.bili(URI.create("https://space.bilibili.com:8443/12345/video")), "Sources.bili bad port");
        check(!Sources.bili(URI.create("https://space.bilibili.com.evil.com/12345/video")), "Sources.bili suffix spoof");
        check(!Sources.bili(URI.create("https://user:pass@bilibili.com/video/BV1xx411c7mD")),
                "Sources.bili rejects userinfo");
    }

    private static void testBiliOpus() {
        expectKind("https://t.bilibili.com/1234567890", LinkPlanner.Kind.BILI_OPUS, null);
        expectKind("https://t.bilibili.com/12345/", LinkPlanner.Kind.BILI_OPUS, null);
        expectKind("https://www.bilibili.com/opus/123456789012", LinkPlanner.Kind.BILI_OPUS, null);
        expectKind("https://www.bilibili.com/dynamic/987654321?from=share", LinkPlanner.Kind.BILI_OPUS, null);
        expectKind("https://www.bilibili.com/read/cv123456", LinkPlanner.Kind.BILI_OPUS, null);
        expectKind("https://www.bilibili.com/read/cv123456/", LinkPlanner.Kind.BILI_OPUS, null);
        expectKind("https://m.bilibili.com/read/mobile/123456", LinkPlanner.Kind.BILI_OPUS, null);
    }

    private static void testBiliLists() {
        expectKind("https://space.bilibili.com/12345/lists/67890", LinkPlanner.Kind.BILI_LIST, null);
        expectKind("https://www.bilibili.com/12345/lists/67890?type=series", LinkPlanner.Kind.BILI_LIST, null);
        expectKind("https://www.bilibili.com/lists/67890?mid=12345", LinkPlanner.Kind.BILI_LIST, null);
        expectKind("https://www.bilibili.com/12345/channel/collectiondetail?sid=555", LinkPlanner.Kind.BILI_LIST, null);
        expectKind("https://www.bilibili.com/channel/collectiondetail?sid=555&mid=12345", LinkPlanner.Kind.BILI_LIST, null);
        expectKind("https://www.bilibili.com/medialist/detail/ml888", LinkPlanner.Kind.BILI_LIST, null);
        expectKind("https://www.bilibili.com/medialist/play/ml888", LinkPlanner.Kind.BILI_LIST, null);
        expectKind("https://www.bilibili.com/medialist/detail?mlid=888", LinkPlanner.Kind.BILI_LIST, null);
        expectKind("https://space.bilibili.com/12345/favlist?fid=888", LinkPlanner.Kind.BILI_LIST, null);
        expectKind("https://space.bilibili.com/12345/channel/seriesdetail?sid=777", LinkPlanner.Kind.BILI_LIST, null);
        expectKind("https://www.bilibili.com/bangumi/play/ss12345", LinkPlanner.Kind.BILI_LIST, null);
        expectKind("https://www.bilibili.com/bangumi/play/ep12345", LinkPlanner.Kind.BILI_LIST, null);
        expectKind("https://www.bilibili.com/bangumi/media/md24097891", LinkPlanner.Kind.BILI_LIST, null);
        expectKind("https://space.bilibili.com/12345/video", LinkPlanner.Kind.BILI_LIST, null);
        expectKind("https://space.bilibili.com/12345/video/", LinkPlanner.Kind.BILI_LIST, null);
        expectKind("https://space.bilibili.com/12345/upload/video", LinkPlanner.Kind.BILI_LIST, null);
        expectKind("https://space.bilibili.com/12345", LinkPlanner.Kind.BILI_LIST, null);
    }

    private static void testHostAndAuthoritySafety() {
        String[] neverNewKinds = {
                "https://evil-bilibili.com/12345/lists/67890",
                "https://evil.bilibili.com/12345/lists/67890",
                "https://space.bilibili.com.evil.com/12345/video",
                "https://space.bilibili.com.evil.com/12345/lists/67890",
                "https://t.bilibili.com.evil.com/123456",
                "https://user:pass@www.bilibili.com/12345/lists/67890",
                "https://user:pass@www.bilibili.com/opus/123456",
                "https://user:pass@space.bilibili.com/12345/video",
                "https://www.bilibili.com:8443/12345/lists/67890",
                "https://www.bilibili.com:8443/opus/123456",
                "https://space.bilibili.com:8443/12345/video",
                "https://www.bilibili.com:/lists/67890",
                "ftp://www.bilibili.com/12345/lists/67890",
                "https://www.bilibili.com/lists/0",
                "https://www.bilibili.com/lists/abc",
                "https://space.bilibili.com/0/video",
                "https://space.bilibili.com/12345/favlist",
                "https://www.bilibili.com/opus/not-a-number",
        };
        for (String raw : neverNewKinds) {
            LinkPlanner.Result plan = LinkPlanner.plan(raw);
            check(plan.items.size() == 1, "safety case planned once: " + raw);
            LinkPlanner.Kind k = plan.items.get(0).kind;
            check(k != LinkPlanner.Kind.BILI_LIST && k != LinkPlanner.Kind.BILI_OPUS,
                    "must not route to list/opus: " + raw + " got " + k);
        }
    }

    private static void testDouyinSeries() {
        String mix = "https://www.douyin.com/mix/7123456789000111222";
        LinkPlanner.Item mixItem = single(mix);
        check(mixItem.kind == LinkPlanner.Kind.CN_MEDIA && "douyin".equals(mixItem.source)
                && !mixItem.batchable, "douyin mix routed to CN_MEDIA/douyin");

        LinkPlanner.Item series = single("https://www.douyin.com/series/7123456789000111222?from=share");
        // ShareParser keeps query in url, so mix with query also stays CN_MEDIA/douyin.
        check(series.kind == LinkPlanner.Kind.CN_MEDIA && "douyin".equals(series.source)
                && !series.batchable, "douyin series with query routed to CN_MEDIA/douyin");

        expectKind("https://www.douyin.com/collection/7123456789000111222", LinkPlanner.Kind.CN_MEDIA, "douyin");
        expectKind("https://m.douyin.com/share/mix/7123456789000111222", LinkPlanner.Kind.CN_MEDIA, "douyin");
        expectKind("https://www.douyin.com/playlet/detail/7123456789000111222", LinkPlanner.Kind.CN_MEDIA, "douyin");
        expectKind("https://v.douyin.com/iAbCdEf/", LinkPlanner.Kind.CN_MEDIA, "douyin");
        expectKind("https://www.douyin.com/video/7123456789012345678", LinkPlanner.Kind.CN_MEDIA, "douyin");
    }

    private static void testOutcomesAndCounts() {
        String input = String.join("\n",
                "https://t.bilibili.com/1234567890",
                "https://www.bilibili.com/opus/1234567890",
                "https://space.bilibili.com/12345/lists/67890",
                "https://space.bilibili.com/12345/video",
                "https://evil-bilibili.com/mix/7123456789000111222", // non-whitelisted host, unsupported
                "https://www.douyin.com/mix/7123456789000111222");
        LinkPlanner.Result plan = LinkPlanner.plan(input);
        check(plan.items.size() == 6, "six rows planned");
        check(plan.validCount == 6, "six valid non-issue links");
        check(plan.unsupportedForSummary == 1 && plan.unsupportedSeen == 1, "only fake bili mix is unsupported");
        String outcomes = plan.outcomesText(10);
        check(!outcomes.contains("第 1 行：不支持") && !outcomes.contains("第 2 行：不支持")
                && !outcomes.contains("第 3 行：不支持") && !outcomes.contains("第 4 行：不支持")
                && !outcomes.contains("第 6 行：不支持"), "new kinds never described as unsupported: " + outcomes);
        check(outcomes.contains("B 站图文/动态链接"), "opus outcome text present");
        check(outcomes.contains("B 站合集/列表链接"), "list outcome text present");
    }

    private static void testParserParity() {
        String[] listCases = {
                "https://space.bilibili.com/12345/lists/6789",
                "https://space.bilibili.com/12345/lists/6789?type=series",
                "https://space.bilibili.com/12345/lists/6789?type=bogus",
                "https://space.bilibili.com/12345/lists/0",
                "http://space.bilibili.com/12345/channel/collectiondetail?sid=555&mid=12345",
                "https://space.bilibili.com/12345/channel/collectiondetail?sid=555",
                "https://space.bilibili.com/12345/channel/seriesdetail?sid=777",
                "https://space.bilibili.com/12345/channel/seriesdetail",
                "https://space.bilibili.com/12345/favlist?fid=888",
                "https://space.bilibili.com/12345/favlist?fid=abc",
                "https://space.bilibili.com/12345/video",
                "https://space.bilibili.com/12345/upload/video/",
                "https://space.bilibili.com/12345",
                "https://www.bilibili.com/medialist/detail/ml888",
                "https://bilibili.com/medialist/play/ml888",
                "https://www.bilibili.com/medialist/detail?mlid=888",
                "https://www.bilibili.com/bangumi/play/ep12345",
                "https://www.bilibili.com/bangumi/play/ss678",
                "https://www.bilibili.com/bangumi/media/md24097891",
                "https://www.bilibili.com/video/BV1xx411c7mD",
                "https://t.bilibili.com/12345",
                "https://www.bilibili.com/opus/12345",
                "https://space.bilibili.com:8443/1/lists/2",
                "https://user:pass@space.bilibili.com/1/lists/2",
                "https://www.bilibili.com/12345/lists/67890?mid=999",
                "https://space.bilibili.com/12345/lists/67890",
                "https://space.bilibili.com/12345/channel/collectiondetail?sid=555",
                "https://space.bilibili.com/medialist/detail?mlid=888",
        };
        for (String url : listCases) {
            BiliListParser.Target target = BiliListParser.parseTarget(url);
            boolean parserList = target != null && target.kind != BiliListParser.Kind.SHORT_LINK;
            boolean sourcesList = Sources.biliListTarget(URI.create(url));
            // space.bilibili.com/<mid> (root) is a SPACE_UPLOADS target; confirm both agree or route-level target agrees.
            check(parserList == sourcesList,
                    "list parser parity for " + url + " parser=" + parserList + " sources=" + sourcesList);
        }

        String[] opusCases = {
                "https://t.bilibili.com/12345",
                "https://t.bilibili.com/1234567890123456789012345",
                "https://www.bilibili.com/opus/1234567890123456789012345",
                "https://www.bilibili.com/opus/12345678901234567890123456",
                "https://www.bilibili.com/dynamic/987654",
                "https://www.bilibili.com/read/cv123456",
                "https://m.bilibili.com/read/mobile/123456",
                "https://www.bilibili.com/read/cv0",
                "https://www.bilibili.com/opus/0",
                "https://www.bilibili.com/opus/abc",
                "https://www.bilibili.com:8443/opus/12345",
                "https://user:pass@www.bilibili.com/opus/12345",
        };
        for (String url : opusCases) {
            boolean parserOpus = BiliOpusParser.parseTarget(url) != null;
            boolean sourcesOpus = Sources.biliOpus(URI.create(url));
            // BiliOpusParser accepts numeric-only ids including "0"; both parsers agree on syntax and authority.
            check(parserOpus == sourcesOpus,
                    "opus parser parity for " + url + " parser=" + parserOpus + " sources=" + sourcesOpus);
        }

        String[] douyinCases = {
                "https://www.douyin.com/mix/7123456789000111222",
                "https://www.douyin.com/mix/7123456789000111222/?previous_page=app",
                "https://douyin.com/collection/7123456789000111222",
                "https://m.douyin.com/share/mix/7123456789000111222",
                "https://www.douyin.com/playlet/detail/7123456789000111222/",
                "https://www.douyin.com/series/7123456789000111222",
                "https://www.douyin.com:443/mix/7123456789000111222",
                "https://www.douyin.com:8443/mix/7123456789000111222",
                "https://www.douyin.com:/mix/7123456789000111222",
                "https://www.douyin.com:80/mix/7123456789000111222",
                "http://www.douyin.com/mix/7123456789000111222",
                "https://user:pass@www.douyin.com/mix/7123456789000111222",
                "https://evil-douyin.com/mix/7123456789000111222",
                "https://www.douyin.com/mix/12345",
                "https://www.douyin.com/mix/012345678901",
                "https://www.douyin.com/mix/7123456789000111222/extra",
                "https://www.douyin.com/video/7123456789012345678",
                "https://v.douyin.com/iAbCdEf/",
        };
        for (String url : douyinCases) {
            boolean parserRef = CnSeriesParser.reference(url) != null;
            boolean sourcesRef = Sources.douyinSeries(URI.create(url));
            check(parserRef == sourcesRef,
                    "douyin parser parity for " + url + " parser=" + parserRef + " sources=" + sourcesRef);
        }
    }
}
