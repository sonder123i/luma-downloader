package app.link.mobile;

import java.nio.charset.StandardCharsets;
import java.util.Map;

/** Run against the debug Java and Kotlin class directories with kotlin-stdlib on the JVM classpath. */
public final class ComicFeedChecks {
    static void check(boolean valid) {
        if (!valid) throw new AssertionError();
    }

    static ComicDirectSource source(boolean copy, String path, String json) {
        return new ComicDirectSource(copy, (token, gen, url, image, ref, headers, host) -> {
            check(url.contains(path));
            check(url.indexOf("platform=") == url.lastIndexOf("platform="));
            return new ComicHttpUtil.Resp(200, json.getBytes(StandardCharsets.UTF_8), "application/json");
        });
    }

    static ComicDiscoverItem first(ComicDirectSource source, String tab, Map<String,String> options, int page) {
        FeedPage result = ComicFeedsKt.feed(source, new FeedQuery(source.id(), tab, options), page, new ComicSource.CancelToken());
        check(!result.getMore() && result.getItems().size() == 1);
        return result.getItems().get(0);
    }

    static void otherSources() {
        String id = "11111111-2222-3333-4444-555555555555";
        var dex = new ComicMangaDex((url, binary, hosts) -> {
            String json;
            if (url.endsWith("/manga/tag")) {
                json = """
                    {"result":"ok","data":[{"id":"%s","attributes":{"group":"genre","name":{"en":"Adventure"}}}]}
                    """.formatted(id);
            } else {
                check(url.contains("includedTags[]=" + id) && url.contains("offset=24"));
                check(url.contains("status[]=ongoing") && url.contains("contentRating[]=safe"));
                check(url.contains("order[followedCount]=desc"));
                json = """
                    {"result":"ok","data":[]}
                    """;
            }
            return new ComicMangaDex.Resp(200, json.getBytes(StandardCharsets.UTF_8), "application/json");
        }, 0);
        var token = new ComicSource.CancelToken();
        check("冒险".equals(ComicFeedsKt.genreFields(dex, token).get(0).getChoices().get(id)));
        var filters = Map.of("genre", id, "status", "ongoing", "sort", "followedCount");
        check(!ComicFeedsKt.feed(dex, new FeedQuery(dex.id(), "category", filters), 2, token).getMore());
        var komiic = new ComicKomiic(new ComicKomiic.Transport() {
            public ComicHttpUtil.Resp postJson(ComicSource.CancelToken t, long gen, String url, byte[] body) {
                var request = (Map<?,?>) ComicMangaDex.parseJson(new String(body, StandardCharsets.UTF_8));
                var variables = (Map<?,?>) request.get("variables");
                var pagination = (Map<?,?>) variables.get("pagination");
                String op = request.get("operationName").toString();
                if ("comicByCategories".equals(op)) {
                    check(variables.get("categoryId").toString().equals("[8]"));
                    check("END".equals(pagination.get("status")) && "FAVORITE_COUNT".equals(pagination.get("orderBy")));
                } else {
                    check("hotComics".equals(op) && "VIEWS".equals(pagination.get("orderBy")));
                }
                String json = """
                    {"data":{"%s":[]}}
                    """.formatted(op);
                return new ComicHttpUtil.Resp(200, json.getBytes(StandardCharsets.UTF_8), "application/json");
            }
            public ComicHttpUtil.Resp getImage(ComicSource.CancelToken t, long gen, String url) {
                throw new AssertionError();
            }
        }, 0);
        var options = Map.of("genre", "8", "status", "END", "sort", "FAVORITE_COUNT");
        ComicFeedsKt.feed(komiic, new FeedQuery(komiic.id(), "category", options), 1, token);
        ComicFeedsKt.feed(komiic, new FeedQuery(komiic.id(), "ranking", Map.of("period", "VIEWS")), 1, token);
    }

    static void sourcePolicy() {
        long[] now = {1000};
        var policy = new ComicSourcePolicy("jjmhw,komiic,missing,komiic", java.util.Set.of("jjmhw", "weebcentral"), () -> now[0]);
        check(!policy.getOrder().contains("jjmhw") && policy.getOrder().size() == 6 && policy.getOrder().get(0).equals("komiic"));
        check(policy.tier("weebcentral", false) == 3 && policy.tier("copy4000", false) == 2);
        check(policy.tier("komiic", true) == 1);
        check(policy.record("komiic", 20, "cancelled") == null);
        check(policy.record("komiic", 200, "no_results") == null);
        check(policy.record("komiic", 200, "no_chapters") == null);
        check(policy.record("komiic", 200, "catalog_login_required") == null);
        policy.record("komiic", 500, "network_failed");
        check(policy.tier("komiic", false) == 0);
        String data = policy.record("komiic", 10000, "network_failed");
        check(policy.tier("komiic", false) == 1 && policy.tier("zaimanhua", false) == 0);
        var fresh = new ComicSourcePolicy("", java.util.Set.of(), () -> now[0]);
        fresh.restore("komiic", "bad," + data);
        check(fresh.tier("komiic", false) == 1);
        fresh.record("komiic", 200, null);
        fresh.record("komiic", 400, null);
        check(fresh.tier("komiic", false) == 0 && fresh.summary("komiic").contains("50%"));
        check(fresh.summary("komiic").contains("300 ms"));
        for (int i=0; i<15; i++) data = fresh.record("komiic", 7000, null);
        check(fresh.tier("komiic", false) == 1 && data.split(",").length == 12);
        now[0] += 86400001L;
        check(fresh.tier("komiic", false) == 0 && fresh.summary("komiic").equals("暂无记录"));
    }

    public static void main(String[] args) {
        sourcePolicy();
        otherSources();
        var tags = source(false, "/comic/filter/classify", """
            {"errno":0,"data":{"classifyList":[{"title":"题材","list":[{"tagId":9,"tagName":"冒险"}]}]}}
            """);
        check("冒险".equals(ComicFeedsKt.taxonomy(tags, new ComicSource.CancelToken()).get(0).getChoices().get("9")));
        var category = source(false, "page=2&sortType=1&theme=9", """
            {"errno":0,"data":{"totalNum":19,"comicList":[{"id":32,"name":"分类作品","last_update_chapter_name":"第7话"}]}}
            """);
        var book = first(category, "category", Map.of("theme","9"), 2);
        check(book.getWorkId().equals("32") && book.getTitle().equals("分类作品"));
        var rank = source(true, "date_type=day&audience_type=female&limit=12&offset=12", """
            {"code":200,"results":{"total":13,"list":[{"sort":13,"sort_last":17,"comic":{"name":"排行作品","path_word":"demo"}}]}}
            """);
        var ranked = first(rank, "ranking", Map.of("date","day","audience","female"), 2);
        check(ranked.getRank() == 13 && ranked.getRankChange() == 4);
        var latest = source(true, "/update/newest?", """
            {"code":200,"results":{"total":1,"list":[{"comic":{"name":"作品","path_word":"demo","last_chapter_name":"第3话"}}]}}
            """);
        check(first(latest, "update", Map.of(), 1).getChapter().equals("第3话"));
        var week = source(false, "by_time=2&rank_type=0&page=2", """
            {"errno":0,"data":[{"comic_id":"M_12","title":"周榜作品"}]}
            """);
        check(first(week, "ranking", Map.of(), 2).getRank() == 11);
        check(ComicFeedsKt.comicTabs("baozimh").size() == 1);
        System.out.println("ComicFeedChecks PASS");
    }
}
