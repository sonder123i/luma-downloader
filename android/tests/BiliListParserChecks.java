package app.link.mobile;

import java.io.IOException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/** Offline pure-JVM checks for {@link BiliListParser}. No network is used. */
public final class BiliListParserChecks {
    private static int passed = 0;

    private BiliListParserChecks() {}

    private interface Body {
        void run() throws Exception;
    }

    private interface Handler {
        String get(String url, String referer) throws IOException;
    }

    private static final class FakeTransport implements BiliListParser.Transport {
        final Handler handler;
        final List<String> urls = new ArrayList<>();
        final List<String> referers = new ArrayList<>();

        FakeTransport(Handler handler) { this.handler = handler; }

        @Override
        public String get(String url, String referer) throws IOException {
            urls.add(url);
            referers.add(referer);
            return handler.get(url, referer);
        }
    }

    public static void main(String[] args) throws Exception {
        testRouting();
        testShortLinks();
        testWbi();
        testCollectionPagingAndMerge();
        testCollectionErrors();
        testSeries();
        testFavorites();
        testSpaceUploads();
        testBangumi();
        System.out.println("PASS " + passed + " BiliListParserChecks");
    }

    private static void check(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
        passed++;
    }

    private static void expectProblem(String fragment, Body body) throws Exception {
        try {
            body.run();
        } catch (BiliListParser.Problem problem) {
            String message = problem.getMessage() == null ? "" : problem.getMessage();
            check(message.contains(fragment),
                    "expected problem containing '" + fragment + "' but got '" + message + "'");
            return;
        }
        throw new AssertionError("expected Problem containing: " + fragment);
    }

    private static String bv(int n) {
        return String.format(Locale.ROOT, "BV%010d", 1000000000L + n);
    }

    private static String qs(String value) {
        StringBuilder out = new StringBuilder("\"");
        for (int i = 0; i < value.length(); i++) {
            char c = value.charAt(i);
            if (c == '"' || c == '\\') out.append('\\').append(c);
            else if (c == '\n') out.append("\\n");
            else out.append(c);
        }
        return out.append('"').toString();
    }

    private static String longParam(String url, String key) {
        String prefix = key + "=";
        for (String part : url.substring(url.indexOf('?') + 1).split("&", -1)) {
            if (part.startsWith(prefix)) {
                try {
                    return part.substring(prefix.length());
                } catch (RuntimeException ignored) {
                    return "";
                }
            }
        }
        return "";
    }

    private static void testRouting() {
        BiliListParser.Target season = BiliListParser.parseTarget(
                "https://space.bilibili.com/12345/lists/6789");
        check(season != null && season.kind == BiliListParser.Kind.COLLECTION
                && season.mid == 12345L && season.listId == 6789L
                && "season".equals(season.listType), "lists URL routes to collection");

        BiliListParser.Target series = BiliListParser.parseTarget(
                "https://space.bilibili.com/12345/lists/6789?type=series");
        check(series != null && series.kind == BiliListParser.Kind.SERIES
                && "series".equals(series.listType), "type=series routes to series");

        BiliListParser.Target legacy = BiliListParser.parseTarget(
                "http://space.bilibili.com/12345/channel/collectiondetail?sid=555&mid=12345");
        check(legacy != null && legacy.kind == BiliListParser.Kind.COLLECTION
                && legacy.listId == 555L && legacy.mid == 12345L,
                "collectiondetail routes to collection");

        BiliListParser.Target sd = BiliListParser.parseTarget(
                "https://space.bilibili.com/12345/channel/seriesdetail?sid=777");
        check(sd != null && sd.kind == BiliListParser.Kind.SERIES && sd.listId == 777L,
                "seriesdetail routes to series");

        String[] uploadUrls = {
                "https://space.bilibili.com/12345/video",
                "https://space.bilibili.com/12345/upload/video/",
                "https://space.bilibili.com/12345"
        };
        for (String u : uploadUrls) {
            BiliListParser.Target t = BiliListParser.parseTarget(u);
            check(t != null && t.kind == BiliListParser.Kind.SPACE_UPLOADS && t.mid == 12345L,
                    "space upload route: " + u);
        }

        BiliListParser.Target fav = BiliListParser.parseTarget(
                "https://space.bilibili.com/12345/favlist?fid=888");
        check(fav != null && fav.kind == BiliListParser.Kind.FAVORITES && fav.listId == 888L,
                "space favlist routes to favorites");

        String[] mlUrls = {
                "https://www.bilibili.com/medialist/detail/ml888",
                "https://bilibili.com/medialist/play/ml888",
                "https://www.bilibili.com/medialist/detail?mlid=888"
        };
        for (String u : mlUrls) {
            BiliListParser.Target t = BiliListParser.parseTarget(u);
            check(t != null && t.kind == BiliListParser.Kind.FAVORITES && t.listId == 888L,
                    "medialist route: " + u);
        }

        BiliListParser.Target ep = BiliListParser.parseTarget(
                "https://www.bilibili.com/bangumi/play/ep12345");
        check(ep != null && ep.kind == BiliListParser.Kind.BANGUMI && ep.epId == 12345L,
                "bangumi ep route");
        BiliListParser.Target ss = BiliListParser.parseTarget(
                "https://www.bilibili.com/bangumi/play/ss678");
        check(ss != null && ss.kind == BiliListParser.Kind.BANGUMI && ss.seasonId == 678L,
                "bangumi ss route");
        BiliListParser.Target md = BiliListParser.parseTarget(
                "https://www.bilibili.com/bangumi/media/md24097891");
        check(md != null && md.kind == BiliListParser.Kind.BANGUMI && md.mediaId == 24097891L,
                "bangumi md route");
        BiliListParser.Target shortLink = BiliListParser.parseTarget("https://b23.tv/abc123");
        check(shortLink != null && shortLink.kind == BiliListParser.Kind.SHORT_LINK,
                "short link route");

        String[] rejected = {
                "https://www.bilibili.com/video/" + bv(1),
                "https://t.bilibili.com/12345",
                "https://www.bilibili.com/opus/12345",
                "https://space.bilibili.com/",
                "https://evil.bilibili.com/1/lists/2",
                "https://evil-hdslb.com/1/lists/2",
                "https://space.bilibili.com:8443/1/lists/2",
                "https://user:pass@space.bilibili.com/1/lists/2",
                "ftp://space.bilibili.com/1/lists/2",
                "",
                null
        };
        for (String bad : rejected) {
            check(BiliListParser.parseTarget(bad) == null, "rejected target: " + bad);
        }
    }

    private static void testShortLinks() throws Exception {
        final Map<String, BiliListParser.LinkResponse> table = new HashMap<>();
        table.put("https://b23.tv/a1", new BiliListParser.LinkResponse(302, "https://b23.tv/a2", ""));
        table.put("https://b23.tv/a2", new BiliListParser.LinkResponse(302,
                "https://space.bilibili.com/100/lists/200", ""));
        BiliListParser.LinkTransport tx = new BiliListParser.LinkTransport() {
            @Override
            public BiliListParser.LinkResponse open(String url, String referer) {
                BiliListParser.LinkResponse r = table.get(url);
                return r != null ? r : new BiliListParser.LinkResponse(200, null, "<html></html>");
            }
        };
        BiliListParser.Target expanded = BiliListParser.expandShortLink("https://b23.tv/a1", tx);
        check(expanded.kind == BiliListParser.Kind.COLLECTION && expanded.mid == 100L
                && expanded.listId == 200L, "short link expands through redirects");
        check("https://space.bilibili.com/100/lists/200".equals(
                BiliListParser.expandShortUrl("https://b23.tv/a1", tx)),
                "expandShortUrl returns canonical list URL");
        table.put("https://b23.tv/v1", new BiliListParser.LinkResponse(302,
                "https://www.bilibili.com/video/BV1xx411c7mD/?p=2", ""));
        table.put("https://www.bilibili.com/video/BV1xx411c7mD/?p=2",
                new BiliListParser.LinkResponse(200, null,
                        "<html><a href=\"https://space.bilibili.com/999\">UP主页</a></html>"));
        check("https://www.bilibili.com/video/BV1xx411c7mD/?p=2".equals(
                BiliListParser.expandShortUrl("https://b23.tv/v1", tx)),
                "expandShortUrl preserves video landing URL without picking author link");
        table.put("https://b23.tv/o1", new BiliListParser.LinkResponse(302,
                "https://www.bilibili.com/opus/123456", ""));
        table.put("https://www.bilibili.com/opus/123456",
                new BiliListParser.LinkResponse(200, null, "<html></html>"));
        check("https://www.bilibili.com/opus/123456".equals(
                BiliListParser.expandShortUrl("https://b23.tv/o1", tx)),
                "expandShortUrl returns opus URL");

        table.put("https://b23.tv/s1", new BiliListParser.LinkResponse(302,
                "https://space.bilibili.com/100/lists/200?type=series", ""));
        check(BiliListParser.expandShortLink("https://b23.tv/s1", tx).kind == BiliListParser.Kind.SERIES,
                "short series retains type even if a same-number collection exists");
        expectProblem("列表", () -> BiliListParser.expandShortLink("https://b23.tv/v1", tx));
        table.put("https://b23.tv/evil", new BiliListParser.LinkResponse(302,
                "https://evil.example.com/steal", ""));
        expectProblem("不受支持的域名", new Body() {
            @Override public void run() throws Exception {
                BiliListParser.expandShortLink("https://b23.tv/evil",
                        new BiliListParser.LinkTransport() {
                            @Override public BiliListParser.LinkResponse open(String u, String r) {
                                return table.get(u);
                            }
                        });
            }
        });

        final Map<String, BiliListParser.LinkResponse> loops = new HashMap<>();
        loops.put("https://b23.tv/l1", new BiliListParser.LinkResponse(302, "https://b23.tv/l2", ""));
        loops.put("https://b23.tv/l2", new BiliListParser.LinkResponse(302, "https://b23.tv/l1", ""));
        expectProblem("循环", new Body() {
            @Override public void run() throws Exception {
                BiliListParser.expandShortLink("https://b23.tv/l1",
                        new BiliListParser.LinkTransport() {
                            @Override public BiliListParser.LinkResponse open(String u, String r) {
                                return loops.get(u);
                            }
                        });
            }
        });

        expectProblem("跳转次数过多", new Body() {
            @Override public void run() throws Exception {
                BiliListParser.expandShortLink("https://b23.tv/h0",
                        new BiliListParser.LinkTransport() {
                            @Override public BiliListParser.LinkResponse open(String u, String r) {
                                String tail = u.substring(u.lastIndexOf('/') + 1);
                                int n = Integer.parseInt(tail.substring(1));
                                return new BiliListParser.LinkResponse(302, "https://b23.tv/h" + (n + 1), "");
                            }
                        });
            }
        });
    }

    private static void testWbi() {
        check("900150983cd24fb0d6963f7d28e17f72".equals(BiliListParser.md5Hex("abc")),
                "md5Hex standard vector abc");
        String imgKey = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
        String subKey = "fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210";
        String mixin = BiliListParser.mixinKey(imgKey, subKey);
        check(mixin.length() == 32, "mixinKey length is 32");

        Map<String, String> p1 = new LinkedHashMap<>();
        p1.put("b", "2");
        p1.put("a", "hello world!");
        p1.put("c", "x'()*");
        Map<String, String> p2 = new LinkedHashMap<>();
        p2.put("c", "x'()*");
        p2.put("a", "hello world!");
        p2.put("b", "2");
        Map<String, String> s1 = BiliListParser.wbiSign(p1, imgKey, subKey, 1700000000L);
        Map<String, String> s2 = BiliListParser.wbiSign(p2, imgKey, subKey, 1700000000L);
        check(s1.get("w_rid").matches("[0-9a-f]{32}"), "w_rid is 32 hex chars");
        check(s1.get("w_rid").equals(s2.get("w_rid")), "WBI signature ignores param insertion order");
        check("1700000000".equals(s1.get("wts")), "WBI adds wts");
        check(s1.get("c").equals("x"), "WBI strips !'()* from values");
        Map<String, String> p3 = new LinkedHashMap<>();
        p3.put("a", "hello world");
        p3.put("b", "2");
        p3.put("c", "x");
        check(BiliListParser.wbiSign(p3, imgKey, subKey, 1700000000L).get("w_rid")
                        .equals(s1.get("w_rid")), "filtered WBI params match cleaned values");
        check(!s1.get("w_rid").equals(
                BiliListParser.wbiSign(p1, imgKey, subKey, 1700000001L).get("w_rid")),
                "changing wts changes WBI signature");
        String query = BiliListParser.wbiSignedQuery(p1, imgKey, subKey, 1700000000L);
        check(query.contains("a=hello+world") && query.contains("w_rid=" + s1.get("w_rid")),
                "wbiSignedQuery uses form urlencoding with + for space");
    }

    private static String collectionPage(int pageNum, int pageSize, long total, String rowsJson) {
        return "{\"code\":0,\"data\":{\"page\":{\"page_num\":" + pageNum
                + ",\"page_size\":" + pageSize + ",\"total\":" + total
                + "},\"meta\":{\"name\":\"测试合集\"},\"archives\":[" + rowsJson + "]}}";
    }

    private static String archiveRow(String bvid, long aid, String title) {
        StringBuilder out = new StringBuilder("{");
        if (bvid != null) out.append("\"bvid\":").append(qs(bvid)).append(',');
        out.append("\"aid\":").append(aid)
                .append(",\"title\":").append(qs(title))
                .append(",\"pic\":\"//i0.hdslb.com/bfs/archive/x.jpg@200w.webp\"")
                .append(",\"duration\":65}");
        return out.toString();
    }

    private static void testCollectionPagingAndMerge() throws Exception {
        final String page1;
        final String page2;
        List<String> p1 = new ArrayList<>();
        for (int i = 1; i <= 28; i++) {
            p1.add(archiveRow(bv(i), 1000L + i, "T" + i));
        }
        p1.add(archiveRow(bv(1), 1001L, "T1重复")); // duplicate BV on same/next position
        p1.add(archiveRow("bad-bv", 0L, "坏行")); // skipped
        page1 = collectionPage(1, 30, 33, join(p1));
        List<String> p2 = new ArrayList<>();
        p2.add(archiveRow(bv(29), 1029L, "T29"));
        p2.add(archiveRow(bv(30), 1030L, "T30"));
        p2.add(archiveRow(bv(2), 1002L, "T2重复"));
        page2 = collectionPage(2, 30, 33, join(p2));

        FakeTransport tx = new FakeTransport(new Handler() {
            @Override public String get(String url, String referer) {
                if (url.contains("page_num=1&")) return page1;
                if (url.contains("page_num=2&")) return page2;
                throw new IllegalStateException("unexpected url");
            }
        });
        BiliListParser.ArchiveList list = BiliListParser.fetchCollection(12345L, 6789L, tx);
        check("测试合集".equals(list.title), "collection title from meta.name");
        check(list.entries.size() == 30, "collection dedups to 30 unique items, got " + list.entries.size());
        check(list.skippedCount == 1, "invalid row counted in skippedCount");
        check(list.totalRemote == 33L && !list.truncated, "totalRemote and truncated flag");
        check(bv(1).equals(list.entries.get(0).bvid)
                && bv(28).equals(list.entries.get(27).bvid)
                && bv(29).equals(list.entries.get(28).bvid)
                && bv(30).equals(list.entries.get(29).bvid), "first-seen BV order preserved");
        check("https://i0.hdslb.com/bfs/archive/x.jpg".equals(list.entries.get(0).cover),
                "cover normalized to https without @ suffix");
        check(tx.urls.size() == 2 && tx.referers.get(0).contains("space.bilibili.com/12345/lists/6789"),
                "collection requests pages with page URL as referer");

        // AV-only row later linked to a BV row by shared aid merges into earliest position.
        String two = archiveRow(null, 555L, "仅AV") + "," + archiveRow(bv(50), 555L, "带BV");
        FakeTransport avTx = new FakeTransport(new Handler() {
            @Override public String get(String url, String referer) {
                return collectionPage(1, 30, 2, two);
            }
        });
        BiliListParser.ArchiveList merged = BiliListParser.fetchCollection(1L, 2L, avTx);
        check(merged.entries.size() == 1 && merged.entries.get(0).bvid.equals(bv(50))
                && merged.entries.get(0).aid == 555L && "仅AV".equals(merged.entries.get(0).title),
                "AV-only row merges with BV row at earliest position");

        FakeTransport avOnly = new FakeTransport(new Handler() {
            @Override public String get(String url, String referer) {
                return collectionPage(1, 30, 1, archiveRow(null, 777L, "纯AV"));
            }
        });
        BiliListParser.ArchiveList avList = BiliListParser.fetchCollection(1L, 2L, avOnly);
        check("av777".equals(avList.entries.get(0).bvid) && !avList.entries.get(0).hasBvid()
                && avList.entries.get(0).canonicalUrl().equals("https://www.bilibili.com/video/av777"),
                "AV-only entry uses canonical av URL");
    }

    private static String join(List<String> parts) {
        StringBuilder out = new StringBuilder();
        for (int i = 0; i < parts.size(); i++) {
            if (i > 0) out.append(',');
            out.append(parts.get(i));
        }
        return out.toString();
    }

    private static void testCollectionErrors() throws Exception {
        // total changes on page 2
        final String p1 = fullRowsPage(1, 30, 60);
        expectProblem("发生变化", new Body() {
            @Override public void run() throws Exception {
                BiliListParser.fetchCollection(1L, 2L, new FakeTransport(new Handler() {
                    @Override public String get(String url, String referer) {
                        return url.contains("page_num=1&") ? p1 : fullRowsPage(2, 30, 61);
                    }
                }));
            }
        });

        // archives count mismatch on page 1
        expectProblem("数据不完整", new Body() {
            @Override public void run() throws Exception {
                BiliListParser.fetchCollection(1L, 2L, new FakeTransport(new Handler() {
                    @Override public String get(String url, String referer) {
                        return collectionPage(1, 30, 60, archiveRow(bv(1), 1L, "只有一条"));
                    }
                }));
            }
        });

        // aid shared by two different BVs
        String conflictAid = archiveRow(bv(1), 100L, "A") + "," + archiveRow(bv(2), 100L, "B");
        expectProblem("冲突", new Body() {
            @Override public void run() throws Exception {
                BiliListParser.fetchCollection(1L, 2L, new FakeTransport(new Handler() {
                    @Override public String get(String url, String referer) {
                        return collectionPage(1, 30, 2, conflictAid);
                    }
                }));
            }
        });

        // one BV with two different aids
        String conflictBv = archiveRow(bv(1), 100L, "A") + "," + archiveRow(bv(1), 101L, "A2");
        expectProblem("冲突", new Body() {
            @Override public void run() throws Exception {
                BiliListParser.fetchCollection(1L, 2L, new FakeTransport(new Handler() {
                    @Override public String get(String url, String referer) {
                        return collectionPage(1, 30, 2, conflictBv);
                    }
                }));
            }
        });

        expectProblem("没有可下载", new Body() {
            @Override public void run() throws Exception {
                BiliListParser.fetchCollection(1L, 2L, new FakeTransport(new Handler() {
                    @Override public String get(String url, String referer) {
                        return collectionPage(1, 30, 0, "");
                    }
                }));
            }
        });

        expectProblem("过多", new Body() {
            @Override public void run() throws Exception {
                BiliListParser.fetchCollection(1L, 2L, new FakeTransport(new Handler() {
                    @Override public String get(String url, String referer) {
                        return collectionPage(1, 30, 3001, "");
                    }
                }));
            }
        });

        expectProblem("没有找到这个合集", new Body() {
            @Override public void run() throws Exception {
                BiliListParser.fetchCollection(1L, 2L, new FakeTransport(new Handler() {
                    @Override public String get(String url, String referer) {
                        return "{\"code\":-404,\"message\":\"not found\"}";
                    }
                }));
            }
        });

        expectProblem("分页信息不一致", new Body() {
            @Override public void run() throws Exception {
                BiliListParser.fetchCollection(1L, 2L, new FakeTransport(new Handler() {
                    @Override public String get(String url, String referer) {
                        return "{\"code\":0,\"data\":{\"page\":{\"page_num\":2,\"page_size\":30,\"total\":30},"
                                + "\"archives\":[" + fullRowRange(1, 30) + "]}}";
                    }
                }));
            }
        });
    }

    private static String fullRowsPage(int pageNum, int pageSize, long total) {
        int start = (pageNum - 1) * pageSize + 1;
        int end = (int) Math.min(total, (long) pageNum * pageSize);
        StringBuilder rows = new StringBuilder();
        for (int i = start; i <= end; i++) {
            if (rows.length() > 0) rows.append(',');
            rows.append(archiveRow(bv(i), 1000L + i, "T" + i));
        }
        return collectionPage(pageNum, pageSize, total, rows.toString());
    }

    private static String fullRowRange(int start, int end) {
        StringBuilder rows = new StringBuilder();
        for (int i = start; i <= end; i++) {
            if (rows.length() > 0) rows.append(',');
            rows.append(archiveRow(bv(i), 1000L + i, "T" + i));
        }
        return rows.toString();
    }

    private static void testSeries() throws Exception {
        FakeTransport tx = new FakeTransport(new Handler() {
            @Override public String get(String url, String referer) {
                if (url.contains("/x/series/series?")) {
                    return "{\"code\":0,\"data\":{\"meta\":{\"name\":\"系列精选\"}}}";
                }
                if (url.contains("pn=1&")) {
                    return "{\"code\":0,\"data\":{\"page\":{\"total\":31,\"size\":30,\"pn\":1},"
                            + "\"archives\":[" + fullRowRange(1, 30) + "]}}";
                }
                return "{\"code\":0,\"data\":{\"page\":{\"total\":31,\"size\":30,\"pn\":2},"
                        + "\"archives\":[" + archiveRow(bv(31), 1031L, "T31") + "]}}";
            }
        });
        BiliListParser.Target target = BiliListParser.parseTarget(
                "https://space.bilibili.com/42/lists/77?type=series");
        BiliListParser.ArchiveList list = BiliListParser.fetchCollection(target, tx);
        check("系列精选".equals(list.title) && list.entries.size() == 31 && list.skippedCount == 0,
                "series list fetched and merged across pages");
    }

    private static String favMedia(String bvid, long id, long type, long attr, String title) {
        return "{\"type\":" + type + ",\"attr\":" + attr + ",\"id\":" + id
                + (bvid == null ? "" : ",\"bvid\":\"" + bvid + "\"")
                + ",\"title\":" + qs(title) + ",\"cover\":\"http://i1.hdslb.com/bfs/archive/c.jpg\"}";
    }

    private static void testFavorites() throws Exception {
        final StringBuilder page1Rows = new StringBuilder();
        page1Rows.append(favMedia(bv(1), 101L, 2, 0, "正常1")).append(',');
        page1Rows.append(favMedia(bv(2), 102L, 3, 0, "非视频")).append(',');
        page1Rows.append(favMedia(bv(3), 103L, 2, 1, "失效视频")).append(',');
        page1Rows.append(favMedia(null, 0L, 2, 0, "已失效视频"));
        for (int i = 5; i <= 20; i++) {
            page1Rows.append(',').append(favMedia(bv(i), 100L + i, 2, 0, "正常" + i));
        }
        // 22 items: page 1 = 20, page 2 = 2 (one valid + one duplicate)
        final String p1 = "{\"code\":0,\"data\":{\"info\":{\"title\":\"默认收藏夹\","
                + "\"media_count\":22,\"attr\":0},\"has_more\":true,\"medias\":["
                + page1Rows + "]}}";
        final String p2 = "{\"code\":0,\"data\":{\"info\":{\"title\":\"默认收藏夹\","
                + "\"media_count\":22,\"attr\":0},\"has_more\":false,\"medias\":["
                + favMedia(bv(22), 122L, 2, 0, "正常22") + ","
                + favMedia(bv(1), 101L, 2, 0, "正常1") + "]}}";
        FakeTransport tx = new FakeTransport(new Handler() {
            @Override public String get(String url, String referer) {
                return url.contains("pn=1&") ? p1 : p2;
            }
        });
        BiliListParser.ArchiveList list = BiliListParser.fetchFavorites(888L, tx);
        check(list.entries.size() == 18 && list.skippedCount == 3,
                "favorites skips non-video and invalid rows; got entries=" + list.entries.size()
                        + " skipped=" + list.skippedCount);
        check("默认收藏夹".equals(list.title) && list.totalRemote == 22L, "favorites metadata");

        expectProblem("不一致", new Body() {
            @Override public void run() throws Exception {
                BiliListParser.fetchFavorites(888L, new FakeTransport(new Handler() {
                    @Override public String get(String url, String referer) {
                        return p1.replace("\"has_more\":true", "\"has_more\":false");
                    }
                }));
            }
        });

        expectProblem("发生变化", new Body() {
            @Override public void run() throws Exception {
                BiliListParser.fetchFavorites(888L, new FakeTransport(new Handler() {
                    @Override public String get(String url, String referer) {
                        return url.contains("pn=1&") ? p1 : p2.replace("\"media_count\":22", "\"media_count\":23");
                    }
                }));
            }
        });

        final String repeated = "{\"code\":0,\"data\":{\"info\":{\"title\":\"F\","
                + "\"media_count\":40},\"medias\":["
                + fullFavRange(1, 20) + "]}}";
        expectProblem("重复内容", new Body() {
            @Override public void run() throws Exception {
                BiliListParser.fetchFavorites(888L, new FakeTransport(new Handler() {
                    @Override public String get(String url, String referer) {
                        return repeated;
                    }
                }));
            }
        });

        expectProblem("私密", new Body() {
            @Override public void run() throws Exception {
                BiliListParser.fetchFavorites(888L, new FakeTransport(new Handler() {
                    @Override public String get(String url, String referer) {
                        return "{\"code\":0,\"data\":{\"info\":{\"title\":\"私密\",\"media_count\":0,"
                                + "\"attr\":1},\"medias\":[]}}";
                    }
                }));
            }
        });

        expectProblem("私密", new Body() {
            @Override public void run() throws Exception {
                BiliListParser.fetchFavorites(888L, new FakeTransport(new Handler() {
                    @Override public String get(String url, String referer) {
                        return "{\"code\":-403,\"data\":null}";
                    }
                }));
            }
        });
    }

    private static String fullFavRange(int start, int end) {
        StringBuilder out = new StringBuilder();
        for (int i = start; i <= end; i++) {
            if (out.length() > 0) out.append(',');
            out.append(favMedia(bv(i), 1000L + i, 2, 0, "F" + i));
        }
        return out.toString();
    }

    private static void testSpaceUploads() throws Exception {
        final String nav = "{\"code\":0,\"data\":{\"wbi_img\":{"
                + "\"img_url\":\"https://i0.hdslb.com/bfs/wbi/0123456789abcdef0123456789abcdef.png\","
                + "\"sub_url\":\"https://i0.hdslb.com/bfs/wbi/fedcba9876543210fedcba9876543210.png\"}}}";
        Handler okHandler = new Handler() {
            @Override public String get(String url, String referer) {
                if (url.endsWith("/x/web-interface/nav")) return nav;
                if (url.contains("/x/space/wbi/arc/search?")) {
                    if (!url.contains("w_rid=") || !url.contains("wts=1700000000")) {
                        throw new AssertionError("space request missing WBI params: " + url);
                    }
                    String vlist = "{"
                            + "\"bvid\":\"" + bv(1) + "\",\"aid\":11,\"title\":\"投稿1\",\"length\":\"12:34\",\"author\":\"阿B\"},"
                            + "{\"bvid\":\"" + bv(2) + "\",\"aid\":12,\"title\":\"嵌套合集\",\"meta\":{\"attribute\":156},\"length\":\"01:00\"},"
                            + "{\"bvid\":\"" + bv(3) + "\",\"aid\":13,\"title\":\"投稿3\",\"length\":\"01:02:03\",\"author\":\"阿B\"}";
                    return "{\"code\":0,\"data\":{\"page\":{\"count\":3,\"ps\":30,\"pn\":1},"
                            + "\"list\":{\"vlist\":[" + vlist + "]}}}";
                }
                throw new AssertionError("unexpected space url " + url);
            }
        };
        FakeTransport tx = new FakeTransport(okHandler);
        BiliListParser.LongSupplier fixedClock = new BiliListParser.LongSupplier() {
            @Override public long getAsLong() { return 1700000000L; }
        };
        BiliListParser.ArchiveList list = BiliListParser.fetchSpaceUploads(999L, 300L, fixedClock, tx);
        check("阿B".equals(list.title) && list.entries.size() == 2 && list.skippedCount == 1,
                "space uploads skip attribute==156 nested collection");
        check(list.entries.get(0).durationSec == 754L && list.entries.get(1).durationSec == 3723L,
                "space vlist mm:ss and hh:mm:ss length parsed");
        check(!list.truncated, "space uploads not truncated when all pages consumed");

        check(BiliListParser.parseDurationSeconds("05:06") == 306L
                && BiliListParser.parseDurationSeconds("2:00:00") == 7200L
                && BiliListParser.parseDurationSeconds(45) == 45L
                && BiliListParser.parseDurationSeconds("abc") == 0L
                && BiliListParser.parseDurationSeconds("1:xx") == 0L,
                "parseDurationSeconds handles all formats");

        Handler cappedHandler = new Handler() {
            @Override public String get(String url, String referer) {
                if (url.endsWith("/x/web-interface/nav")) return nav;
                StringBuilder rows = new StringBuilder();
                for (int i = 1; i <= 30; i++) {
                    if (rows.length() > 0) rows.append(',');
                    rows.append("{\"bvid\":\"").append(bv(i)).append("\",\"aid\":").append(100 + i)
                            .append(",\"title\":\"V").append(i).append("\",\"length\":\"03:00\"}");
                }
                return "{\"code\":0,\"data\":{\"page\":{\"count\":90,\"ps\":30,\"pn\":1},"
                        + "\"list\":{\"vlist\":[" + rows + "]}}}";
            }
        };
        BiliListParser.ArchiveList capped = BiliListParser.fetchSpaceUploads(999L, 5L, fixedClock,
                new FakeTransport(cappedHandler));
        check(capped.entries.size() == 5 && capped.truncated
                && !capped.truncatedReason.isEmpty(), "maxCount truncates space uploads explicitly");

        expectProblem("密钥地址异常", new Body() {
            @Override public void run() throws Exception {
                BiliListParser.fetchSpaceUploads(999L, 300L, fixedClock,
                        new FakeTransport(new Handler() {
                            @Override public String get(String url, String referer) {
                                return "{\"code\":0,\"data\":{\"wbi_img\":{"
                                        + "\"img_url\":\"https://evil.com/0123456789abcdef.png\","
                                        + "\"sub_url\":\"https://evil.com/fedcba9876543210.png\"}}}";
                            }
                        }));
            }
        });
    }

    private static void testBangumi() throws Exception {
        final String seasonJson = "{\"code\":0,\"result\":{\"season_id\":678,\"title\":\"测试番剧\","
                + "\"episodes\":["
                + "{\"id\":1001,\"bvid\":\"" + bv(1) + "\",\"cid\":501,\"aid\":71,\"title\":\"1\","
                + "\"long_title\":\"开始\",\"duration\":1440000,\"badge\":\"\"},"
                + "{\"id\":1002,\"bvid\":\"" + bv(2) + "\",\"cid\":502,\"title\":\"预告\",\"long_title\":\"预告片\","
                + "\"duration\":60000,\"badge\":\"预告\"},"
                + "{\"id\":1003,\"bvid\":\"\",\"cid\":0,\"title\":\"缺BV\",\"duration\":60000},"
                + "{\"id\":1004,\"bvid\":\"" + bv(4) + "\",\"cid\":0,\"title\":\"3\",\"long_title\":\"无cid\","
                + "\"duration\":90000}"
                + "]}}";
        FakeTransport ssTx = new FakeTransport(new Handler() {
            @Override public String get(String url, String referer) {
                check(url.equals("https://api.bilibili.com/pgc/view/web/season?season_id=678"),
                        "ss requests pgc/view/web/season?season_id=");
                return seasonJson;
            }
        });
        BiliListParser.BangumiList ssList = BiliListParser.fetchBangumi(
                "https://www.bilibili.com/bangumi/play/ss678", ssTx);
        check(ssList.entries.size() == 2 && ssList.skippedCount == 2 && ssList.seasonId == 678L,
                "bangumi filters previews and missing BV rows");
        check(ssList.entries.get(0).cid == 501L && ssList.entries.get(0).durationSec == 1440L
                && ssList.entries.get(0).title.contains("开始")
                && ssList.entries.get(1).cid == 0L && ssList.entries.get(1).bvid.equals(bv(4)),
                "bangumi episode fields and ms-to-sec duration");

        FakeTransport epTx = new FakeTransport(new Handler() {
            @Override public String get(String url, String referer) {
                check(url.equals("https://api.bilibili.com/pgc/view/web/season?ep_id=1001"),
                        "ep requests pgc/view/web/season?ep_id=");
                return seasonJson;
            }
        });
        BiliListParser.BangumiList epList = BiliListParser.fetchBangumi(
                "https://www.bilibili.com/bangumi/play/ep1001", epTx);
        check(epList.entries.size() == 1 && epList.entries.get(0).epId == 1001L
                && epList.targetEpId == 1001L, "bangumi ep returns only target episode");

        expectProblem("不在剧集列表", new Body() {
            @Override public void run() throws Exception {
                BiliListParser.fetchBangumi("https://www.bilibili.com/bangumi/play/ep9999",
                        new FakeTransport(new Handler() {
                            @Override public String get(String url, String referer) {
                                return seasonJson;
                            }
                        }));
            }
        });

        final String html = "<html><script>window.__INITIAL_STATE__={\"mediaInfo\":{"
                + "\"title\":\"含 } 和 \\\" 与 " + "\\" + "u007d 的标题\",\"season_id\":678},\"other\":[1,2]};</script></html>";
        FakeTransport mdTx = new FakeTransport(new Handler() {
            @Override public String get(String url, String referer) {
                if (url.equals("https://www.bilibili.com/bangumi/media/md999")) return html;
                if (url.equals("https://api.bilibili.com/pgc/view/web/season?season_id=678")) {
                    return seasonJson;
                }
                throw new AssertionError("unexpected md url " + url);
            }
        });
        BiliListParser.BangumiList mdList = BiliListParser.fetchBangumi(
                "https://www.bilibili.com/bangumi/media/md999", mdTx);
        check(mdList.seasonId == 678L && mdList.entries.size() == 2,
                "bangumi md resolves season_id via balanced __INITIAL_STATE__");

        expectProblem("没有找到这部番剧", new Body() {
            @Override public void run() throws Exception {
                BiliListParser.fetchBangumi("https://www.bilibili.com/bangumi/play/ss999",
                        new FakeTransport(new Handler() {
                            @Override public String get(String url, String referer) {
                                return "{\"code\":-404,\"result\":null}";
                            }
                        }));
            }
        });

        expectProblem("不一致", new Body() {
            @Override public void run() throws Exception {
                BiliListParser.fetchBangumi("https://www.bilibili.com/bangumi/play/ss999",
                        new FakeTransport(new Handler() {
                            @Override public String get(String url, String referer) {
                                return seasonJson;
                            }
                        }));
            }
        });
    }
}
