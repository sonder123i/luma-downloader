package app.link.mobile;

/** Pure-JVM assertions for multi-form Bilibili share-link routing and identity extraction. */
public final class S05CollectionRouteChecks {
    private static final String BV = "BV1xx411c7mD";
    private static int passed;

    private S05CollectionRouteChecks() {}

    private static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
        passed++;
    }

    private static BiliCollectionRoute.Route parse(String raw) {
        return BiliCollectionRoute.parse(raw);
    }

    private static void checkInvalid(String raw, String label) {
        BiliCollectionRoute.Route route = parse(raw);
        check(route.type == BiliCollectionRoute.Type.INVALID, label + " is INVALID");
        check(route.reason != null && !route.reason.trim().isEmpty(), label + " has reason");
        check(route.bvid == null && route.aid == -1L && route.page == 1
                && !route.pageParamInvalid && route.mid == -1L && route.seasonId == -1L
                && route.collectionId == -1L && route.mediaListId == -1L
                && route.mediaId == -1L && route.epId == -1L && route.shortCode == null
                && !route.requiresExpand, label + " has defaulted fields");
    }

    private static void videoRoutes() {
        BiliCollectionRoute.Route bv = parse("https://www.bilibili.com/video/" + BV + "/?p=48");
        check(bv.type == BiliCollectionRoute.Type.VIDEO_BV && BV.equals(bv.bvid)
                && bv.aid == -1L && bv.page == 48 && !bv.pageParamInvalid
                && bv.mid == -1L && bv.seasonId == -1L && bv.collectionId == -1L
                && bv.mediaListId == -1L && bv.mediaId == -1L && bv.epId == -1L
                && bv.shortCode == null && !bv.requiresExpand && !bv.insecureHttp
                && bv.reason != null && !bv.reason.isEmpty(),
                "BV video with p=48");

        String mixedCaseBv = "BV1AbCdEfGhJ";
        BiliCollectionRoute.Route casePath = parse(
                "https://m.bilibili.com/Video/" + mixedCaseBv + "?p=%34%38");
        check(casePath.type == BiliCollectionRoute.Type.VIDEO_BV
                && mixedCaseBv.equals(casePath.bvid) && casePath.page == 48
                && !casePath.pageParamInvalid, "path prefix case-insensitive, BV case preserved, p decoded");

        BiliCollectionRoute.Route http = parse("http://www.bilibili.com/video/" + BV + "?p=2");
        check(http.type == BiliCollectionRoute.Type.VIDEO_BV && http.page == 2
                && http.insecureHttp && !http.requiresExpand, "http video accepted and marked insecure");
        BiliCollectionRoute.Route bare = parse("https://bilibili.com/video/" + BV);
        check(bare.type == BiliCollectionRoute.Type.VIDEO_BV && BV.equals(bare.bvid)
                && bare.page == 1, "bare bilibili.com video accepted");
        BiliCollectionRoute.Route defaultPort = parse(
                "https://www.bilibili.com:443/video/" + BV);
        check(defaultPort.type == BiliCollectionRoute.Type.VIDEO_BV, "explicit 443 port accepted");
        BiliCollectionRoute.Route httpPort = parse(
                "http://www.bilibili.com:80/video/" + BV);
        check(httpPort.type == BiliCollectionRoute.Type.VIDEO_BV, "explicit http 80 port accepted");

        for (String badP : new String[]{"abc", "0", "-1", "999999999999999999999"}) {
            BiliCollectionRoute.Route route = parse(
                    "https://www.bilibili.com/video/" + BV + "?p=" + badP);
            check(route.type == BiliCollectionRoute.Type.VIDEO_BV
                    && route.page == 1 && route.pageParamInvalid,
                    "invalid p marks pageParamInvalid: " + badP);
        }
        BiliCollectionRoute.Route multipleP1 = parse(
                "https://www.bilibili.com/video/" + BV + "?p=abc&p=3");
        check(multipleP1.page == 3 && !multipleP1.pageParamInvalid,
                "multiple p uses first valid integer");
        BiliCollectionRoute.Route multipleP2 = parse(
                "https://www.bilibili.com/video/" + BV + "?p=4&p=abc");
        check(multipleP2.page == 4 && !multipleP2.pageParamInvalid,
                "first p valid wins without invalidation");

        BiliCollectionRoute.Route av = parse("https://www.bilibili.com/video/av170001?p=2");
        check(av.type == BiliCollectionRoute.Type.VIDEO_AV && av.bvid == null
                && av.aid == 170001L && av.page == 2 && !av.pageParamInvalid
                && av.reason != null && !av.reason.isEmpty(), "av170001?p=2");
        BiliCollectionRoute.Route avUpper = parse("https://www.bilibili.com/VIDEO/AV170001");
        check(avUpper.type == BiliCollectionRoute.Type.VIDEO_AV && avUpper.aid == 170001L
                && avUpper.page == 1, "uppercase VIDEO/AV routed as av aid");

        checkInvalid("https://www.bilibili.com/video/BV123", "short BV");
        checkInvalid("https://www.bilibili.com/video/bv1xx411c7mD", "lowercase bv prefix");
        checkInvalid("https://www.bilibili.com/video/avabc", "non-numeric av");
        checkInvalid("https://www.bilibili.com/video/av0", "zero av");
        checkInvalid("https://www.bilibili.com/video/", "empty video id");
    }

    private static void seasonAndCollectionRoutes() {
        BiliCollectionRoute.Route season = parse(
                "https://space.bilibili.com/123/lists/456?type=season");
        check(season.type == BiliCollectionRoute.Type.USER_SEASON
                && season.mid == 123L && season.seasonId == 456L
                && season.collectionId == -1L && season.page == 1
                && !season.requiresExpand && season.reason != null && !season.reason.isEmpty(),
                "space UP season path extracts mid/seasonId");
        BiliCollectionRoute.Route seasonQueryMid = parse(
                "https://www.bilibili.com/lists/789?type=season&mid=123");
        check(seasonQueryMid.type == BiliCollectionRoute.Type.USER_SEASON
                && seasonQueryMid.mid == 123L && seasonQueryMid.seasonId == 789L,
                "lists path with query mid");
        BiliCollectionRoute.Route seasonNoMid = parse("https://space.bilibili.com/lists/789");
        check(seasonNoMid.type == BiliCollectionRoute.Type.USER_SEASON
                && seasonNoMid.mid == -1L && seasonNoMid.seasonId == 789L,
                "season permits optional mid");
        checkInvalid("https://space.bilibili.com/abc/lists/456", "non-numeric season mid");
        checkInvalid("https://space.bilibili.com/123/lists/abc", "non-numeric season id");
        checkInvalid("https://space.bilibili.com/123/lists/789?mid=bad",
                "invalid query mid on path season");

        BiliCollectionRoute.Route collection = parse(
                "https://space.bilibili.com/123/channel/collectiondetail?sid=987&mid=123");
        check(collection.type == BiliCollectionRoute.Type.USER_COLLECTION
                && collection.collectionId == 987L && collection.mid == 123L
                && collection.seasonId == -1L && collection.mediaListId == -1L
                && collection.reason != null && !collection.reason.isEmpty(),
                "collectiondetail extracts collectionId=sid and mid");
        BiliCollectionRoute.Route collectionNoMid = parse(
                "https://www.bilibili.com/channel/collectiondetail?sid=987");
        check(collectionNoMid.type == BiliCollectionRoute.Type.USER_COLLECTION
                && collectionNoMid.collectionId == 987L && collectionNoMid.mid == -1L,
                "collectiondetail allows optional mid");
        checkInvalid("https://www.bilibili.com/channel/collectiondetail?mid=123",
                "collection missing sid");
        checkInvalid("https://www.bilibili.com/channel/collectiondetail?sid=0&mid=123",
                "collection zero sid");
        checkInvalid("https://www.bilibili.com/channel/collectiondetail?sid=987&mid=bad",
                "collection invalid mid");
    }

    private static void mediaListAndBangumiRoutes() {
        BiliCollectionRoute.Route detail = parse(
                "https://www.bilibili.com/medialist/detail/ml123456");
        check(detail.type == BiliCollectionRoute.Type.MEDIA_LIST
                && detail.mediaListId == 123456L && detail.reason != null
                && !detail.reason.isEmpty(), "medialist detail ml id");
        BiliCollectionRoute.Route play = parse(
                "https://www.bilibili.com/medialist/play/ml654321");
        check(play.type == BiliCollectionRoute.Type.MEDIA_LIST
                && play.mediaListId == 654321L, "medialist play ml id compatibility");
        BiliCollectionRoute.Route queryMlid = parse(
                "https://www.bilibili.com/medialist?mlid=555");
        check(queryMlid.type == BiliCollectionRoute.Type.MEDIA_LIST
                && queryMlid.mediaListId == 555L, "query mlid parameter");
        checkInvalid("https://www.bilibili.com/medialist/detail/mlabc", "invalid ml path id");
        checkInvalid("https://www.bilibili.com/medialist?mlid=0", "zero mlid");

        BiliCollectionRoute.Route ep = parse(
                "https://www.bilibili.com/bangumi/play/ep12345");
        check(ep.type == BiliCollectionRoute.Type.BANGUMI_EP && ep.epId == 12345L
                && ep.seasonId == -1L && ep.reason != null && !ep.reason.isEmpty(),
                "bangumi ep path");
        BiliCollectionRoute.Route epWithSeason = parse(
                "https://www.bilibili.com/bangumi/play/ep12345?season_id=67890");
        check(epWithSeason.type == BiliCollectionRoute.Type.BANGUMI_EP
                && epWithSeason.epId == 12345L && epWithSeason.seasonId == 67890L,
                "bangumi ep optional season_id query");
        BiliCollectionRoute.Route epUpper = parse(
                "https://www.bilibili.com/BANGUMI/PLAY/EP12345");
        check(epUpper.type == BiliCollectionRoute.Type.BANGUMI_EP
                && epUpper.epId == 12345L, "bangumi path prefix case-insensitive");
        checkInvalid("https://www.bilibili.com/bangumi/play/epabc", "invalid ep id");
        checkInvalid("https://www.bilibili.com/bangumi/play/ep12345?season_id=bad",
                "invalid ep season_id query");

        BiliCollectionRoute.Route ss = parse(
                "https://www.bilibili.com/bangumi/play/ss67890");
        check(ss.type == BiliCollectionRoute.Type.BANGUMI_SEASON
                && ss.seasonId == 67890L && ss.epId == -1L && ss.mediaId == -1L
                && ss.reason != null && !ss.reason.isEmpty(), "bangumi ss season link");
        checkInvalid("https://www.bilibili.com/bangumi/play/ssabc", "invalid ss id");

        BiliCollectionRoute.Route md = parse(
                "https://www.bilibili.com/bangumi/media/md99999");
        check(md.type == BiliCollectionRoute.Type.BANGUMI_MEDIA
                && md.mediaId == 99999L && md.seasonId == -1L && md.epId == -1L
                && md.reason != null && md.reason.contains("media")
                && !md.reason.contains("season_id 67890"),
                "md is BANGUMI_MEDIA mediaId, never fabricated as seasonId");
        check(md.mediaId != md.seasonId && md.mediaId == 99999L,
                "mediaId and seasonId explicitly distinct");
        checkInvalid("https://www.bilibili.com/bangumi/media/mdabc", "invalid md id");
        checkInvalid("https://www.bilibili.com/bangumi/other/123", "unknown bangumi path");
    }

    private static void shortLinks() {
        BiliCollectionRoute.Route shortLink = parse("https://b23.tv/AbCdEf");
        check(shortLink.type == BiliCollectionRoute.Type.SHORT_LINK
                && "AbCdEf".equals(shortLink.shortCode)
                && shortLink.requiresExpand && !shortLink.insecureHttp
                && shortLink.bvid == null && shortLink.aid == -1L
                && shortLink.page == 1 && shortLink.reason != null
                && !shortLink.reason.isEmpty(), "b23.tv short link code and expand flag");
        BiliCollectionRoute.Route httpShort = parse("http://b23.tv/AbCdEf");
        check(httpShort.type == BiliCollectionRoute.Type.SHORT_LINK
                && "AbCdEf".equals(httpShort.shortCode)
                && httpShort.requiresExpand && httpShort.insecureHttp,
                "http b23.tv accepted, marked insecure and requires expand");
        BiliCollectionRoute.Route alt = parse("https://bili2233.cn/XyZ_12");
        check(alt.type == BiliCollectionRoute.Type.SHORT_LINK
                && "XyZ_12".equals(alt.shortCode) && alt.requiresExpand,
                "bili2233.cn short link");
        BiliCollectionRoute.Route trailingSlash = parse("https://b23.tv/AbCdEf/");
        check(trailingSlash.type == BiliCollectionRoute.Type.SHORT_LINK
                && "AbCdEf".equals(trailingSlash.shortCode), "short link trailing slash");
        checkInvalid("https://b23.tv/", "empty short code");
        checkInvalid("https://b23.tv/a/b/c", "too many short path segments");
        checkInvalid("https://bili2233.cn/", "empty bili2233 short code");
    }

    private static void securityBoundaries() {
        checkInvalid("https://bilibili.com.evil.org/video/" + BV, "bilibili suffix spoof");
        checkInvalid("https://evilbilibili.com/video/" + BV, "bilibili prefix spoof");
        checkInvalid("https://b23.tv.evil.org/AbCdEf", "short host suffix spoof");
        checkInvalid("https://space.bilibili.com.evil.org/123/lists/456", "space spoof");
        checkInvalid("https://user@bilibili.com/video/" + BV, "userinfo username");
        checkInvalid("https://user:pass@www.bilibili.com/video/" + BV, "userinfo user:pass");
        checkInvalid("https://www.bilibili.com:444/video/" + BV, "non-default port");
        checkInvalid("https://www.bilibili.com:0/video/" + BV, "zero port");
        checkInvalid("javascript:alert(1)", "javascript scheme");
        checkInvalid("file:///etc/passwd", "file scheme");
        checkInvalid("ftp://b23.tv/AbCdEf", "ftp scheme");
        checkInvalid(null, "null input");
        checkInvalid("", "empty input");
        checkInvalid("   ", "blank input");
        checkInvalid("纯中文文本", "plain Chinese text");
        checkInvalid("https://www.bilibili.com/unknown/path", "unknown Bili path");
    }

    public static void main(String[] args) {
        videoRoutes();
        seasonAndCollectionRoutes();
        mediaListAndBangumiRoutes();
        shortLinks();
        securityBoundaries();
        System.out.println("PASS " + passed + " S05CollectionRouteChecks");
    }
}
