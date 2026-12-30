package app.link.mobile;

import java.io.*;
import java.net.SocketTimeoutException;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.zip.CRC32;
import java.util.zip.ZipFile;

/** Pure-JVM offline checks for ComicMangaDex and ComicDownloadJob using FakeTransport. */
public class ComicOnlineChecks {
    static int checks = 0;
    static void check(boolean ok, String msg) {
        checks++;
        if (!ok) throw new AssertionError(msg);
    }

    static final String WORK_UUID = "11111111-1111-4111-8111-111111111111";
    static final String CH1_UUID = "aaaaaaaa-aaaa-4aaa-8aaa-000000000001";
    static final String CH2_UUID = "aaaaaaaa-aaaa-4aaa-8aaa-000000000002";
    static final String CH10_UUID = "aaaaaaaa-aaaa-4aaa-8aaa-000000000010";
    static final String CH15_UUID = "aaaaaaaa-aaaa-4aaa-8aaa-000000000015";
    static final String CH_EXT_UUID = "aaaaaaaa-aaaa-4aaa-8aaa-00000000eeee";
    static final String CH_EXTRA_UUID = "aaaaaaaa-aaaa-4aaa-8aaa-00000000ffff";
    static final String CH_EN_UUID = "aaaaaaaa-aaaa-4aaa-8aaa-00000000eeff";

    static final class ChFixture {
        final String id, lang, num, title;
        final int pages;
        final String externalUrl;
        ChFixture(String id, String lang, String num, String title, int pages, String externalUrl) {
            this.id = id; this.lang = lang; this.num = num; this.title = title;
            this.pages = pages; this.externalUrl = externalUrl;
        }
    }

    static final class FakeTransport implements ComicMangaDex.Transport {
        final List<String> requestedUrls = Collections.synchronizedList(new ArrayList<>());
        final AtomicInteger atHomeRequests = new AtomicInteger();
        final AtomicInteger imageRequests = new AtomicInteger();
        final Map<String, List<String>> atHomeOverride = new ConcurrentHashMap<>();
        final Map<String, Integer> imageFailuresBeforeSuccess = new ConcurrentHashMap<>();
        volatile String searchMode = "normal";
        volatile String specialError = null; // "403", "429", "timeout" on any request
        volatile String baseUrl = "https://uploads.mangadex.org";
        volatile String contentHash = "abcdef123456";
        volatile String imageHostOverride = null;
        volatile boolean returnHtmlPage = false;
        volatile boolean gateImages = false;
        final Object gateLock = new Object();
        volatile boolean gateOpen = false;
        final List<ChFixture> feed = new ArrayList<>();
        final Map<String, String> volumes = new HashMap<>();
        final Map<String, Integer> pageWidths = new HashMap<>();

        FakeTransport() {
            feed.add(new ChFixture(CH10_UUID, "zh", "10", "决战", 2, null));
            feed.add(new ChFixture(CH1_UUID, "zh", "1", "开端", 2, null));
            feed.add(new ChFixture(CH15_UUID, "zh", "1.5", "特别篇", 2, null));
            feed.add(new ChFixture(CH_EXTRA_UUID, "zh", null, "番外篇", 0, "https://external.example/ch/extra"));
            feed.add(new ChFixture(CH2_UUID, "zh", "2", "相遇", 3, null));
            feed.add(new ChFixture(CH_EN_UUID, "en", "1", "Start", 1, null));
        }

        @Override
        public ComicMangaDex.Resp get(String url, boolean binary, String... allowedHostSuffixes) throws IOException {
            requestedUrls.add(url);
            if (specialError != null) {
                String mode = specialError;
                if ("timeout".equals(mode)) throw new SocketTimeoutException("Read timed out");
                if ("403".equals(mode)) return new ComicMangaDex.Resp(403, "{\"result\":\"error\"}".getBytes(StandardCharsets.UTF_8), "application/json");
                if ("429".equals(mode)) return new ComicMangaDex.Resp(429, new byte[0], "application/json");
            }
            if (binary) {
                imageRequests.incrementAndGet();
                for (Map.Entry<String, Integer> e : imageFailuresBeforeSuccess.entrySet()) {
                    if (url.contains(e.getKey())) {
                        int remaining;
                        synchronized (imageFailuresBeforeSuccess) {
                            remaining = imageFailuresBeforeSuccess.get(e.getKey()) - 1;
                            imageFailuresBeforeSuccess.put(e.getKey(), remaining);
                        }
                        if (remaining >= 0) return new ComicMangaDex.Resp(500, new byte[0], "");
                    }
                }
                if (gateImages) {
                    synchronized (gateLock) {
                        while (!gateOpen) {
                            try { gateLock.wait(100); } catch (InterruptedException ex) { Thread.currentThread().interrupt(); break; }
                        }
                    }
                }
                if (returnHtmlPage) return new ComicMangaDex.Resp(200, "<html>error</html>".getBytes(StandardCharsets.UTF_8), "text/html");
                return new ComicMangaDex.Resp(200, tinyPng(pageWidths.getOrDefault(url.substring(url.lastIndexOf('/') + 1), 32), 48), "image/png");
            }

            String path = url.substring(ComicMangaDex.API_BASE.length());
            String json;
            if (path.startsWith("/manga?")) {
                if ("empty".equals(searchMode)) {
                    json = "{\"result\":\"ok\",\"data\":[]}";
                } else {
                    json = "{\"result\":\"ok\",\"data\":[{\"type\":\"manga\",\"id\":\"" + WORK_UUID + "\","
                            + "\"attributes\":{\"title\":{\"zh\":\"测试漫画\",\"en\":\"Test Comic\"},\"status\":\"ongoing\","
                            + "\"description\":{\"zh\":\"简介文本\"},\"availableTranslatedLanguages\":[\"zh\",\"en\"],\"originalLanguage\":\"ja\"},"
                            + "\"relationships\":[{\"type\":\"cover_art\",\"attributes\":{\"fileName\":\"cover.jpg\"}}]}]}";
                }
            } else if (path.startsWith("/manga/" + WORK_UUID + "?")) {
                json = "{\"result\":\"ok\",\"data\":{\"type\":\"manga\",\"id\":\"" + WORK_UUID + "\","
                        + "\"attributes\":{\"title\":{\"zh\":\"测试漫画\",\"en\":\"Test Comic\"},\"status\":\"ongoing\","
                        + "\"description\":{\"zh\":\"简介文本\"},\"availableTranslatedLanguages\":[\"zh\",\"en\"],\"originalLanguage\":\"ja\"},"
                        + "\"relationships\":[{\"type\":\"author\",\"attributes\":{\"name\":\"测试作者\"}}]}}";
            } else if (path.startsWith("/manga/" + WORK_UUID + "/feed")) {
                StringBuilder data = new StringBuilder();
                for (int i = 0; i < feed.size(); i++) {
                    if (i > 0) data.append(',');
                    ChFixture c = feed.get(i);
                    data.append("{\"type\":\"chapter\",\"id\":\"").append(c.id).append("\",\"attributes\":{")
                            .append("\"translatedLanguage\":\"").append(c.lang).append("\",")
                            .append("\"volume\":\"").append(volumes.getOrDefault(c.id, "")).append("\",")
                            .append("\"chapter\":").append(c.num == null ? "null" : "\"" + c.num + "\"").append(',')
                            .append("\"title\":\"").append(c.title).append("\",")
                            .append("\"pages\":").append(c.pages).append(',')
                            .append("\"externalUrl\":").append(c.externalUrl == null ? "null" : "\"" + c.externalUrl + "\"").append("}}");
                }
                json = "{\"result\":\"ok\",\"total\":" + feed.size() + ",\"data\":[" + data + "]}";
            } else if (path.startsWith("/at-home/server/")) {
                atHomeRequests.incrementAndGet();
                String cid = path.substring("/at-home/server/".length());
                List<String> files = atHomeOverride.get(cid);
                if (files == null) {
                    ChFixture f = findChapter(cid);
                    int count = f != null ? f.pages : 2;
                    files = new ArrayList<>();
                    for (int i = 1; i <= count; i++) files.add(String.format(Locale.ROOT, "page%d.png", i));
                }
                StringBuilder arr = new StringBuilder();
                for (int i = 0; i < files.size(); i++) { if (i > 0) arr.append(','); arr.append('"').append(files.get(i)).append('"'); }
                String hostUrl = imageHostOverride != null ? imageHostOverride : baseUrl;
                json = "{\"result\":\"ok\",\"baseUrl\":\"" + hostUrl + "\",\"chapter\":{\"hash\":\"" + contentHash + "\",\"data\":[" + arr + "]}}";
            } else {
                return new ComicMangaDex.Resp(404, new byte[0], "application/json");
            }
            return new ComicMangaDex.Resp(200, json.getBytes(StandardCharsets.UTF_8), "application/json");
        }

        ChFixture findChapter(String cid) {
            for (ChFixture c : feed) if (c.id.equalsIgnoreCase(cid)) return c;
            return null;
        }

        void openGate() {
            synchronized (gateLock) { gateOpen = true; gateLock.notifyAll(); }
        }
    }

    public static void main(String[] args) throws Exception {
        File work = new File(args.length > 1 ? args[1] : System.getProperty("java.io.tmpdir"));
        work.mkdirs();

        testSearchAndErrors();
        testCatalogAndMissingChapter();
        int scaled = ReaderGeometry.height(1080, 20000, 720);
        int prevY = 0;
        for (int y = 0; y < scaled; y += ReaderGeometry.TILE) {
            int next = ReaderGeometry.sourceY(Math.min(scaled, y + ReaderGeometry.TILE), scaled, 20000);
            check(ReaderGeometry.sourceY(y, scaled, 20000) == prevY && next > prevY, "continuous source strip");
            prevY = next;
        }
        check(prevY == 20000 && ReaderGeometry.sample(6400, 4000, 1080) == 4, "last strip and bounded sampling");
        File cache = new File(work, "reader-cache");
        File leased = ComicDownloadJob.openReadingCache(cache, "a".repeat(24));
        File image = new File(leased, "0001.png");
        Files.write(image.toPath(), tinyPng(32, 48));
        ComicDownloadJob.trimCache(cache, 0);
        check(image.isFile(), "active reader prevents eviction");
        ComicDownloadJob.closeReadingCache(leased);
        ComicDownloadJob.trimCache(cache, 0);
        check(!image.exists(), "evict after reader closes");
        testComicLanguagePriority();
        testVolumeOrder(work);
        testTwoChapterCbzAndReceipts(work);
        testForgedIdentityRefused(work);
        testMissingPagesRefused(work);
        testPauseResumeCancel(work);
        testNetworkHold(work);
        testSameNameConflict(work);
        testImageValidationAndRetry(work);
        testSelectionEpubAndCacheReuse(work);
        testReceiptWriteFailureReported(work);

        System.out.println("PASS ComicOnlineChecks " + checks + " checks");
    }

    static void testSearchAndErrors() throws Exception {
        FakeTransport ft = new FakeTransport();
        ComicMangaDex src = new ComicMangaDex(ft, 0);
        List<ComicSource.SearchItem> items = src.search("测试", null);
        check(items.size() == 1 && WORK_UUID.equals(items.get(0).workId), "search returns manga item");
        check("测试漫画".equals(items.get(0).title) && src.id().equals(items.get(0).sourceId), "search localized title & sourceId");
        check(items.get(0).coverUrl != null && items.get(0).coverUrl.startsWith("https://uploads.mangadex.org/covers/"), "cover url on uploads host");
        String cover = items.get(0).coverUrl;
        check(src.fetchCover(cover, true, null) != null && ft.requestedUrls.get(ft.requestedUrls.size()-1).endsWith(".256.jpg"), "grid thumbnail");
        check(src.fetchCover(cover, false, null) != null && ft.requestedUrls.get(ft.requestedUrls.size()-1).endsWith(".512.jpg"), "detail cover");
        int before = ft.imageRequests.get();
        check(src.fetchCover(cover.replace("uploads.mangadex.org", "example.org"), true, null) == null
                && ft.imageRequests.get() == before, "reject foreign cover host before network");
        ft.returnHtmlPage = true;
        check(src.fetchCover(cover, true, null) == null && ft.imageRequests.get() == before + 2, "HTML not cached as cover; one original fallback");
        ft.returnHtmlPage = false;
        ft.specialError = "429";
        check(src.fetchCover(cover, true, null) == null, "no cover on rate limit");
        ft.specialError = null;
        check(src.canHandle(WORK_UUID) && src.canHandle("https://mangadex.org/title/" + WORK_UUID), "canHandle uuid & url");
        check(!src.canHandle("https://evil.example/title/" + WORK_UUID), "canHandle rejects other hosts");

        ft.searchMode = "empty";
        expectCode("no_results", () -> src.search("不存在", null));
        ft.searchMode = "normal";

        ft.specialError = "403";
        expectCode("http_403", () -> src.search("测试", null));
        ft.specialError = "429";
        expectCode("http_429", () -> src.search("测试", null));
        ft.specialError = "timeout";
        expectCode("search_timeout", () -> src.search("测试", null));
        ft.specialError = null;

        // Cancel token
        ComicSource.CancelToken tok = new ComicSource.CancelToken();
        tok.cancel();
        expectCode("cancelled", () -> src.getCatalog(WORK_UUID, tok));
    }

    static void testComicLanguagePriority() {
        List<ComicPlan.Group> mixed = Arrays.asList(
                new ComicPlan.Group("lang:pt-br", ComicLanguage.readableLabel("pt-br")),
                new ComicPlan.Group("lang:en", ComicLanguage.readableLabel("en")),
                new ComicPlan.Group("lang:ja", ComicLanguage.readableLabel("ja")),
                new ComicPlan.Group("lang:zh-hk", ComicLanguage.readableLabel("zh-hk")),
                new ComicPlan.Group("lang:zh", ComicLanguage.readableLabel("zh"))
        );
        // 1) zh-CN phone + Japanese original -> zh, zh-hk, ja (orig), en, pt-br
        List<ComicPlan.Group> zhOrder = ComicLanguage.orderGroups(mixed, "zh-CN", "ja");
        check("lang:zh".equals(zhOrder.get(0).groupId)
                && "lang:zh-hk".equals(zhOrder.get(1).groupId)
                && "lang:ja".equals(zhOrder.get(2).groupId), "zh-CN prefers system lang then original ja");

        // 2) zh-CN phone + NO Chinese + Japanese original -> original ja first!
        List<ComicPlan.Group> noZh = Arrays.asList(
                new ComicPlan.Group("lang:pt-br", ComicLanguage.readableLabel("pt-br")),
                new ComicPlan.Group("lang:en", ComicLanguage.readableLabel("en")),
                new ComicPlan.Group("lang:ja", ComicLanguage.readableLabel("ja"))
        );
        List<ComicPlan.Group> origFirst = ComicLanguage.orderGroups(noZh, "zh-CN", "ja");
        check("lang:ja".equals(origFirst.get(0).groupId)
                && "lang:en".equals(origFirst.get(1).groupId), "fallback to original language when system lang absent");

        // 3) zh-TW phone -> zh-tw exact match first, then zh/zh-hk, then original ja
        List<ComicPlan.Group> twMixed = Arrays.asList(
                new ComicPlan.Group("lang:zh", ComicLanguage.readableLabel("zh")),
                new ComicPlan.Group("lang:zh-tw", ComicLanguage.readableLabel("zh-tw")),
                new ComicPlan.Group("lang:en", ComicLanguage.readableLabel("en")),
                new ComicPlan.Group("lang:ja", ComicLanguage.readableLabel("ja"))
        );
        List<ComicPlan.Group> twOrder = ComicLanguage.orderGroups(twMixed, "zh-Hant-TW", "ja");
        check("lang:zh-tw".equals(twOrder.get(0).groupId)
                && "lang:zh".equals(twOrder.get(1).groupId)
                && "lang:ja".equals(twOrder.get(2).groupId), "zh-Hant-TW prefers exact zh-tw then zh family then original");

        // 4) en-US phone -> en first, then original ja, then zh
        List<ComicPlan.Group> enOrder = ComicLanguage.orderGroups(mixed, "en-US", "ja");
        check("lang:en".equals(enOrder.get(0).groupId)
                && "lang:ja".equals(enOrder.get(1).groupId), "en-US prefers en then original ja");

        // 5) fr-FR phone without French -> Korean original first
        List<ComicPlan.Group> koBook = Arrays.asList(
                new ComicPlan.Group("lang:zh", ComicLanguage.readableLabel("zh")),
                new ComicPlan.Group("lang:en", ComicLanguage.readableLabel("en")),
                new ComicPlan.Group("lang:ko", ComicLanguage.readableLabel("ko"))
        );
        List<ComicPlan.Group> frOrder = ComicLanguage.orderGroups(koBook, "fr-FR", "ko");
        check("lang:ko".equals(frOrder.get(0).groupId), "absent system lang falls back to original ko");

        // 6) Human-readable labels (no raw "语言 pt-br")
        check("葡萄牙语（巴西）".equals(ComicLanguage.readableLabel("pt-br")), "readable pt-br label");
        check("西班牙语（拉美）".equals(ComicLanguage.readableLabel("es-la")), "readable es-la label");
        check(!ComicLanguage.readableLabel("vi").startsWith("语言 "), "no raw prefix for vi");
    }

    static void testCatalogAndMissingChapter() throws Exception {
        FakeTransport ft = new FakeTransport();
        ComicMangaDex src = new ComicMangaDex(ft, 0);
        ComicPlan.Work w = src.getCatalog(WORK_UUID, null);
        check(w.groups.size() == 2, "catalog groups by language");
        check("lang:zh".equals(w.groups.get(0).groupId) && "lang:en".equals(w.groups.get(1).groupId), "group order zh then en");
        ComicPlan.Work versions = new ComicPlan.Work();
        for (int i = 0; i < 3; i++) {
            String id = "v" + i;
            ComicPlan.Chapter ch = new ComicPlan.Chapter(id, "lang:en", "title " + i, i, Collections.emptyList(), i == 2 ? 0 : 1);
            versions.chapters.add(ch);
            versions.editionKeys.put(ch.key(), ComicMangaDex.editionKey("lang:en", "1", i == 0 ? "1.0" : "1", id));
        }
        List<List<ComicPlan.Chapter>> grouped = ComicMangaDex.editionRows(versions);
        check(grouped.size() == 1 && grouped.get(0).size() == 3 && grouped.get(0).get(0).chapterId.equals("v2"),
                "one visible chapter, downloadable edition first, all IDs preserved");
        Set<String> distinct = new HashSet<>();
        for (String[] e : new String[][] {{"en","1","1","a"},{"zh","1","1","b"},{"en","2","1","c"},
                {"en","1","1.5","d"},{"en","1",null,"e"},{"en","1",null,"f"}})
            distinct.add(ComicMangaDex.editionKey(e[0], e[1], e[2], e[3]));
        check(distinct.size() == 6, "languages, volumes, fractional and unnumbered extras remain distinct");
        check(w.chapters.size() == 6 && w.chapters.get(0).pages.isEmpty(), "6 chapters, pages empty in catalog");
        List<String> zhIds = new ArrayList<>();
        for (ComicPlan.Chapter c : w.chapters) if (c.groupId.equals("lang:zh")) zhIds.add(c.chapterId);
        check(zhIds.equals(Arrays.asList(CH1_UUID, CH15_UUID, CH2_UUID, CH10_UUID, CH_EXTRA_UUID)),
                "zh chapters sorted numerically: 1, 1.5, 2, 10, 番外 got " + zhIds);
        ComicPlan.Chapter extCh = w.chapters.get(4);
        check(w.chapters.get(0).selectable(true) && !w.chapters.get(0).selectable(false)
                && !extCh.selectable(true), "online catalog available before page fetch but external excluded");
        check(extCh.issueCount == 1 && !extCh.complete(), "external chapter flagged un-downloadable");
        check(w.chapters.get(0).title.startsWith("第1话"), "chapter title 第X话 · title");
        check(w.chapters.get(1).title.startsWith("第1.5话"), "decimal chapter number preserved");
        check(w.chapters.get(4).title.startsWith("番外"), "unnumbered extra titled 番外");

        int beforeAthome = ft.atHomeRequests.get();
        expectCode("chapter_missing", () -> src.getPages(WORK_UUID,
                "lang:zh", "bbbbbbbb-bbbb-4bbb-8bbb-000000000099", null));
        expectCode("chapter_missing", () -> src.getPages(WORK_UUID, "lang:zh",
                "bbbbbbbb-bbbb-4bbb-8bbb-000000000088", null));
        check(ft.atHomeRequests.get() == beforeAthome, "no /at-home/ request for missing chapter");

        expectCode("download_forbidden", () -> src.getPages(WORK_UUID, "lang:zh", CH_EXTRA_UUID, null));
        check(ft.atHomeRequests.get() == beforeAthome, "no /at-home/ request for external chapter");

        List<ComicSource.PageSpec> pages = src.getPages(WORK_UUID, "lang:zh", CH1_UUID, null);
        check(pages.size() == 2 && pages.get(0).ordinal == 1 && pages.get(1).ordinal == 2, "getPages ordinals 1..N");
        check(Integer.valueOf(2).equals(pages.get(0).totalDeclared), "totalDeclared from feed");
        check(CH1_UUID.equals(pages.get(0).chapterId) && WORK_UUID.equals(pages.get(0).workId)
                && "lang:zh".equals(pages.get(0).groupId) && src.id().equals(pages.get(0).sourceId), "PageSpec identity fields");
        check(pages.get(0).url.startsWith("https://uploads.mangadex.org/data/"), "image url built from baseUrl+hash");

        // Malicious baseUrl host rejected
        ft.imageHostOverride = "https://evil.example";
        expectCode("page_invalid", () -> src.getPages(WORK_UUID, "lang:zh", CH1_UUID, null));
        ft.imageHostOverride = null;

        // Non-image bytes rejected by fetchPage
        ft.returnHtmlPage = true;
        expectCode("page_invalid", () -> src.fetchPage(pages.get(0), null));
        ft.returnHtmlPage = false;
    }

    static void testVolumeOrder(File root) throws Exception {
        FakeTransport ft = new FakeTransport();
        ft.feed.clear();
        String[] ids = {CH1_UUID, CH2_UUID, CH10_UUID, CH15_UUID};
        List<String> expected = new ArrayList<>();
        for (int i = 0; i < ids.length; i++) {
            String id = ids[i], name = "slot" + i + ".png";
            expected.add("lang:zh/" + id);
            ft.feed.add(0, new ChFixture(id, "zh", String.valueOf(i % 2 + 1), "slot" + i, 1, null));
            ft.volumes.put(id, i < 2 ? "1" : "2");
            ft.atHomeOverride.put(id, Collections.singletonList(name));
            ft.pageWidths.put(name, 32 + i);
        }
        ft.feed.add(new ChFixture(CH_EN_UUID, "en", "1", "English", 1, null));
        ft.feed.add(new ChFixture(CH_EXTRA_UUID, "zh", null, "Extra", 1, null));
        ComicMangaDex src = new ComicMangaDex(ft, 0);
        ComicPlan.Work book = src.getCatalog(WORK_UUID, null);
        check(book.chapters.get(4).chapterId.equals(CH_EXTRA_UUID) && book.chapters.get(5).chapterId.equals(CH_EN_UUID),
                "unassigned extra and language order");
        List<String> reversed = new ArrayList<>(expected);
        Collections.reverse(reversed);
        for (String format : Arrays.asList("cbz", "epub")) {
            File dir = new File(root, "t-volume-" + format); deleteTree(dir); dir.mkdirs();
            ComicDownloadJob job = new ComicDownloadJob(src, book, reversed, format, "selection", "ltr",
                    new File(dir, "out"), new File(dir, "cache"), new File(dir, "state"), null);
            job.run();
            check(job.snapshot().doneChapterKeys.equals(expected), "volume order " + format + job.snapshot().failures);
            List<String> receipts = new ArrayList<>();
            for (Map<String,String> rec : job.recoverRecords()) receipts.add(rec.get("chapterKey"));
            check(receipts.equals(expected), "receipt order " + format);
            try (ZipFile zip = new ZipFile(job.snapshot().products.get(0))) {
                ReaderArchive reading = new ReaderArchive(zip);
                check(reading.size() == 4, "reader archive size " + format);
                for (int i = 0; i < reading.size(); i++) {
                    try (InputStream in = zip.getInputStream(reading.page(i))) {
                        check(Arrays.equals(in.readAllBytes(), tinyPng(32 + i, 48)), "reader page order " + format + i);
                    }
                }
                if ("cbz".equals(format)) {
                    for (int i = 0; i < 4; i++) {
                        try (InputStream in = zip.getInputStream(zip.getEntry("000" + (i + 1) + ".png"))) {
                            check(Arrays.equals(in.readAllBytes(), tinyPng(32 + i, 48)), "CBZ volume page " + i);
                        }
                    }
                } else {
                    try (InputStream in = zip.getInputStream(zip.getEntry("OEBPS/nav.xhtml"))) {
                        String nav = new String(in.readAllBytes(), StandardCharsets.UTF_8);
                        int prev = -1;
                        for (int i = 0; i < 4; i++) {
                            int at = nav.indexOf("slot" + i);
                            check(at > prev, "EPUB volume chapter " + i);
                            prev = at;
                        }
                    }
                }
            }
        }
    }

    static void testTwoChapterCbzAndReceipts(File root) throws Exception {
        File dir = new File(root, "t-cbz"); deleteTree(dir); dir.mkdirs();
        FakeTransport ft = new FakeTransport();
        ComicMangaDex src = new ComicMangaDex(ft, 0);
        ComicPlan.Work book = src.getCatalog(WORK_UUID, null);
        List<String> keys = Arrays.asList("lang:zh/" + CH1_UUID, "lang:zh/" + CH2_UUID);
        List<ComicDownloadJob.Snapshot> snaps = new ArrayList<>();
        new ComicDownloadJob.Resume(book, keys, "cbz", "chapter", "ltr").save(dir);
        ComicDownloadJob.Resume plan = ComicDownloadJob.Resume.load(dir);
        check(plan != null && plan.keys.equals(keys) && plan.book.workId.equals(WORK_UUID)
            && plan.book.chapters.size()==2 && plan.book.coverUrl.isEmpty(), "reopen public selection without temporary URLs");
        check(plan.format.equals("cbz") && plan.mode.equals("chapter") && plan.direction.equals("ltr"), "reopen output settings");
        File resume = new File(dir, "resume.v1");
        byte[] bytesBefore = Files.readAllBytes(resume.toPath());
        Files.write(resume.toPath(), Arrays.copyOf(bytesBefore, bytesBefore.length - 1));
        check(ComicDownloadJob.Resume.load(dir)==null, "truncated plan rejected");
        Files.write(resume.toPath(), bytesBefore);
        File state = new File(dir, "state");
        ComicDownloadJob.writeReceipts(state, Collections.emptyList());
        check(ComicDownloadJob.Resume.load(dir)!=null,"empty receipt cannot hide interrupted download");
        Files.write(new File(state,"comic-receipts.json").toPath(), new byte[]{42});
        check(ComicDownloadJob.Resume.load(dir)==null,"corrupt receipt cannot authorize redownload");
        ComicDownloadJob.writeReceipts(state, Collections.emptyList());
        ComicDownloadJob job = new ComicDownloadJob(src, book, keys, "cbz", "chapter", "ltr",
                new File(dir, "out"), new File(dir, "cache"), new File(dir, "state"),
                s -> snaps.add(s));
        job.run();
        ComicDownloadJob.Snapshot fin = job.snapshot();
        check("completed".equals(fin.status), "two-chapter job completed, failures=" + fin.failures);
        check(ComicDownloadJob.Resume.load(dir)==null, "never redownload a staged archive");
        check(fin.products.size() == 2, "two CBZ products published");
        check(fin.doneChapterKeys.size() == 2 && fin.doneChapterKeys.containsAll(keys), "doneChapterKeys recorded");
        int expectedPageCount = 2;
        for (String p : fin.products) {
            File f = new File(p);
            check(f.isFile() && f.getName().endsWith(".cbz"), "product exists: " + f.getName());
            Map<String, Object> v = ComicArchive.verifyCbz(f);
            check(((Number) v.get("pageCount")).intValue() == (expectedPageCount == 2 && p.equals(fin.products.get(0)) ? 2 : 3),
                    "verifyCbz page count");
        }
        // Order verification: page digests of ch1 then ch2 match the expected PNG bytes
        File ch1Cbz = new File(fin.products.get(0));
        try (ZipFile zf = new ZipFile(ch1Cbz)) {
            check(zf.getEntry("0001.png") != null && zf.getEntry("0002.png") != null, "CBZ entries 0001.png, 0002.png");
        }
        File receiptFile = new File(dir, "state/comic-receipts.json");
        check(receiptFile.isFile(), "comic-receipts.json written");
        String rawReceipt = new String(Files.readAllBytes(receiptFile.toPath()), StandardCharsets.UTF_8);
        check(!rawReceipt.contains("https://") && !rawReceipt.contains("/data/"), "receipt contains no image URLs");
        List<Map<String, String>> recs = job.recoverRecords();
        check(recs.size() == 2 && recs.get(0).containsKey("sha256") && recs.get(0).containsKey("path"),
                "recoverRecords returns 2 records with sha256");

        // Tamper cached page: verify cache inspect rejects and re-downloads instead of blind reuse
        File cacheRoot = new File(dir, "cache");
        File chDir = Arrays.stream(cacheRoot.listFiles())
                .filter(d -> !new File(d, "0003.png").exists()).findFirst().orElseThrow();
        File page1 = new File(chDir, "0001.png");
        Files.write(page1.toPath(), new byte[]{1, 2, 3, 4});
        int imgBefore = ft.imageRequests.get();
        ComicDownloadJob job2 = new ComicDownloadJob(src, book, Collections.singletonList(keys.get(0)), "cbz", "chapter", "ltr",
                new File(dir, "out2"), cacheDirOf(dir), new File(dir, "state2"), null);
        job2.run();
        check("completed".equals(job2.snapshot().status), "job2 with tampered cache completed");
        check(ft.imageRequests.get() > imgBefore, "tampered cache re-fetched from source");
        String[] changes = {"same", "revision", "names"};
        for (String change : changes) {
            if ("revision".equals(change)) ft.contentHash = "ffffeeee";
            if ("names".equals(change)) ft.atHomeOverride.put(CH1_UUID, Arrays.asList("new1.png", "new2.png"));
            int before = ft.imageRequests.get();
            ComicDownloadJob rerun = new ComicDownloadJob(src, book, Collections.singletonList(keys.get(0)), "cbz",
                    "chapter", "ltr", new File(dir, "out-" + change), cacheDirOf(dir), new File(dir, "state-" + change), null);
            rerun.run();
            check("completed".equals(rerun.snapshot().status), "successful cache check " + change);
            check(ft.imageRequests.get() - before == ("same".equals(change) ? 0 : 2), "cache version " + change);
        }
    }

    static void testReceiptWriteFailureReported(File root) throws Exception {
        File dir = new File(root, "t-receipt-fail"); deleteTree(dir); dir.mkdirs();
        File stateDir = new File(dir, "state"); stateDir.mkdirs();
        File blockingTmp = new File(stateDir, ".comic-receipts.tmp");
        blockingTmp.mkdirs();
        Files.write(new File(blockingTmp, "keep").toPath(), new byte[]{1});
        FakeTransport ft = new FakeTransport();
        ComicMangaDex src = new ComicMangaDex(ft, 0);
        ComicPlan.Work book = src.getCatalog(WORK_UUID, null);
        List<String> keys = Collections.singletonList("lang:zh/" + CH1_UUID);
        ComicDownloadJob job = new ComicDownloadJob(src, book, keys, "cbz", "chapter", "ltr",
                new File(dir, "out"), new File(dir, "cache"), stateDir, null);
        job.run();
        ComicDownloadJob.Snapshot fin = job.snapshot();
        check("completed".equals(fin.status), "receipt write failure must not fail published chapter, status=" + fin.status);
        check(fin.products.size() == 1 && new File(fin.products.get(0)).isFile(), "published product retained");
        boolean foundWarn = false;
        for (String f : fin.failures) {
            if (f.contains("回执写入失败")) foundWarn = true;
            check(!f.contains(dir.getAbsolutePath()), "receipt failure message sanitized without absolute path");
        }
        check(foundWarn, "receipt write failure surfaced in failures");
        check(job.stagedRecords().size() == 1, "retain staged identity after receipt failure");
        deleteTree(blockingTmp);
        check(ComicDownloadJob.recoverMoved(dir).equals(job.stagedRecords()), "recover verified move after receipt failure");
        check(ComicDownloadJob.recoverMoved(dir).size()==1, "repeat reconciliation cannot duplicate receipt");
        File intent = new File(stateDir,"move");
        ComicDownloadJob.writeReceipts(intent,job.stagedRecords());
        Files.delete(new File(stateDir,"comic-receipts.json").toPath());
        File moved=new File(fin.products.get(0));
        byte[] saved=Files.readAllBytes(moved.toPath());
        Files.write(moved.toPath(),new byte[]{42});
        try {
            ComicDownloadJob.recoverMoved(dir);
            throw new AssertionError("changed archive recovered");
        } catch(IOException e) {
            check(ComicDownloadJob.recoverRecords(stateDir).isEmpty(),"mismatched move never committed");
        }
        Files.write(moved.toPath(),saved);
        check(ComicDownloadJob.recoverMoved(dir).equals(job.stagedRecords()),"first archive recovered before manifest");
        File recovered = new File(dir, "retry-state");
        ComicDownloadJob.writeReceipts(recovered, job.stagedRecords());
        check(ComicDownloadJob.recoverRecords(recovered).equals(job.stagedRecords()), "reopen staged identities");
        String expected = job.stagedRecords().get(0).get("sha256");
        try (InputStream input = new FileInputStream(fin.products.get(0))) {
            check(expected.equals(ComicPlan.sha256Stream(input)), "verified product matches receipt digest");
        }
        check(!expected.equals(ComicPlan.sha256Stream(new ByteArrayInputStream(new byte[]{42}))),
                "replaced output cannot pass receipt digest");
    }

    private static File cacheDirOf(File dir) { return new File(dir, "cache"); }

    static void testForgedIdentityRefused(File root) throws Exception {
        File dir = new File(root, "t-forge"); deleteTree(dir); dir.mkdirs();
        final AtomicInteger fetchCount = new AtomicInteger();
        final List<ComicSource.PageSpec> goodPages = new ArrayList<>();
        FakeTransport ft = new FakeTransport();
        ComicMangaDex delegate = new ComicMangaDex(ft, 0);

        ComicSource forged = new ComicSource() {
            public String id() { return delegate.id(); }
            public String displayName() { return delegate.displayName(); }
            public String version() { return delegate.version(); }
            public boolean isDownloadAllowed() { return delegate.isDownloadAllowed(); }
            public boolean canHandle(String u) { return delegate.canHandle(u); }
            public List<SearchItem> search(String q, CancelToken c) throws ComicSourceException { return delegate.search(q, c); }
            public ComicPlan.Work getCatalog(String w, CancelToken c) throws ComicSourceException { return delegate.getCatalog(w, c); }
            public List<PageSpec> getPages(String w, String g, String c, CancelToken cancel) throws ComicSourceException {
                List<PageSpec> real = delegate.getPages(w, g, c, cancel);
                List<PageSpec> bad = new ArrayList<>();
                // Simulate wrong chapter returned in manifest (chapterId mismatch)
                String wrongCid = CH2_UUID.equals(c) ? CH1_UUID : CH2_UUID;
                for (PageSpec p : real) {
                    bad.add(new PageSpec(p.ordinal, p.pageId, p.url, p.sourceId, p.workId, p.groupId, wrongCid, p.totalDeclared));
                }
                goodPages.clear();
                goodPages.addAll(bad);
                return bad;
            }
            public byte[] fetchPage(PageSpec spec, CancelToken cancel) throws ComicSourceException {
                fetchCount.incrementAndGet();
                return delegate.fetchPage(spec, cancel);
            }
        };
        ComicPlan.Work book = delegate.getCatalog(WORK_UUID, null);
        ComicDownloadJob job = new ComicDownloadJob(forged, book,
                Collections.singletonList("lang:zh/" + CH1_UUID), "cbz", "chapter", "ltr",
                new File(dir, "out"), new File(dir, "cache"), new File(dir, "state"), null);
        job.run();
        check("failed".equals(job.snapshot().status), "forged identity job failed");
        check(fetchCount.get() == 0, "zero fetchPage calls for forged identity");
        File[] outFiles = new File(dir, "out").listFiles();
        check(outFiles == null || outFiles.length == 0, "no CBZ produced for forged identity");
        check(job.snapshot().failures.toString().contains("chapter_identity_mismatch"), "failure reports chapter_identity_mismatch");
    }

    static void testMissingPagesRefused(File root) throws Exception {
        File dir = new File(root, "t-missing"); deleteTree(dir); dir.mkdirs();
        FakeTransport ft = new FakeTransport();
        ft.atHomeOverride.put(CH1_UUID, Collections.singletonList("only1.png"));
        ComicMangaDex src = new ComicMangaDex(ft, 0);
        expectCode("missing_pages", () -> src.getPages(WORK_UUID, "lang:zh", CH1_UUID, null));

        ComicPlan.Work book = src.getCatalog(WORK_UUID, null);
        ComicDownloadJob job = new ComicDownloadJob(src, book,
                Collections.singletonList("lang:zh/" + CH1_UUID), "cbz", "chapter", "ltr",
                new File(dir, "out"), new File(dir, "cache"), new File(dir, "state"), null);
        job.run();
        check("failed".equals(job.snapshot().status), "missing pages job failed");
        File[] outs = new File(dir, "out").listFiles();
        check(outs == null || outs.length == 0, "no CBZ produced when pages missing");
    }

    static void testNetworkHold(File root) throws Exception {
        File dir = new File(root, "t-network-hold");
        deleteTree(dir);
        FakeTransport ft = new FakeTransport();
        ComicMangaDex src = new ComicMangaDex(ft, 0);
        ComicPlan.Work book = src.getCatalog(WORK_UUID, null);
        java.util.concurrent.CountDownLatch blocked = new java.util.concurrent.CountDownLatch(1);
        ComicDownloadJob job = new ComicDownloadJob(src, book, Collections.singletonList("lang:zh/" + CH1_UUID),
                "cbz", "chapter", "ltr", new File(dir, "out"), cacheDirOf(dir), new File(dir, "state"),
                snap -> { if ("net_held".equals(snap.status)) blocked.countDown(); });
        job.setNetworkHeld(true);
        File marked = new File(cacheDirOf(dir), "0123456789abcdef01234567");
        File legacy = new File(cacheDirOf(dir), "1123456789abcdef01234567");
        check(marked.mkdirs() && legacy.mkdirs(), "create isolated cache fixtures");
        File page = new File(marked, "0001.png");
        File other = new File(marked, "notes.txt");
        File untouched = new File(legacy, "0001.jpg");
        for (File f : new File[]{page, other, untouched}) Files.write(f.toPath(), new byte[]{1,2,3});
        new File(marked, ".luma-comic-cache-v1").createNewFile();
        new File(marked, ".luma-comic-pages-v1").createNewFile();
        Thread worker = job.startAsync();
        try {
            check(blocked.await(3, java.util.concurrent.TimeUnit.SECONDS), "policy wait visible");
            check(ft.atHomeRequests.get() == 0 && ft.imageRequests.get() == 0, "no job traffic when held");
            job.pause();
            job.setNetworkHeld(false);
            check("paused".equals(job.snapshot().status), "policy release preserves manual pause");
            ComicDownloadJob.trimCache(cacheDirOf(dir), 0);
            check(page.isFile(), "no pruning while a job is paused");
            job.resume();
            worker.join(5000);
            check(!worker.isAlive() && "completed".equals(job.snapshot().status), "resume after policy and user release");
            check(new File(legacy, ".luma-comic-pages-v1").createNewFile(), "marker alone is insufficient");
            ComicDownloadJob.trimCache(cacheDirOf(dir), 0);
            check(!page.exists() && other.isFile() && untouched.isFile(), "only evict completed owned pages");
            check(job.recoverRecords().size()==1, "published archive receipts survive page eviction");
        } finally {
            job.cancel();
            worker.join(1000);
        }
        AtomicInteger closed = new AtomicInteger();
        ComicSource.CancelToken token = new ComicSource.CancelToken();
        long generation = token.awaitRequest();
        java.net.HttpURLConnection conn = new java.net.HttpURLConnection(new java.net.URL("https://invalid.example/")) {
            public void connect() {}
            public boolean usingProxy() { return false; }
            public void disconnect() { closed.incrementAndGet(); }
        };
        token.track(conn, generation);
        token.setHeld(true);
        check(closed.get() == 1 && token.interrupted(generation), "active socket disconnected on policy hold");
        token.untrack(conn);
        token.setHeld(false);
        check(token.awaitRequest() != generation, "old request invalid after quick network recovery");
        long g2 = token.awaitRequest();
        token.track(conn, g2);
        Runnable deferredClose = token.beginCancel();
        check(token.isCancelled() && token.interrupted(g2) && deferredClose != null && closed.get() == 1,
                "beginCancel marks cancelled synchronously and defers socket disconnect");
        deferredClose.run();
        check(closed.get() == 2, "deferred cancel runnable disconnects tracked socket");
        token.untrack(conn);
        check(new ComicSource.CancelToken().beginCancel() == null, "beginCancel returns null when no sockets tracked");
    }

    static void testPauseResumeCancel(File root) throws Exception {
        File dir = new File(root, "t-cancel"); deleteTree(dir); dir.mkdirs();
        FakeTransport ft = new FakeTransport();
        ComicMangaDex src = new ComicMangaDex(ft, 0);
        ComicPlan.Work book = src.getCatalog(WORK_UUID, null);
        List<String> keys = Arrays.asList("lang:zh/" + CH1_UUID, "lang:zh/" + CH2_UUID);
        List<ComicDownloadJob.Snapshot> statuses = Collections.synchronizedList(new ArrayList<>());

        ComicDownloadJob[] holder = new ComicDownloadJob[1];
        ComicDownloadJob job = new ComicDownloadJob(src, book, keys, "cbz", "chapter", "ltr",
                new File(dir, "out"), new File(dir, "cache"), new File(dir, "state"),
                s -> {
                    statuses.add(s);
                    // Gate at chapter 2 manifest accounting (totalPages becomes 5) BEFORE any
                    // chapter 2 worker is submitted; gating after a page finished raced with
                    // the 4-thread page pool where pages 2-3 had already passed the gate check.
                    if ("downloading".equals(s.status) && s.doneChapterKeys.size() == 1 && s.totalPages >= 5) {
                        ft.gateImages = true;
                    }
                });
        holder[0] = job;

        // Pause before starting, verify status paused and no work progresses, then resume.
        job.pause();
        check("paused".equals(job.snapshot().status), "pause sets status paused");
        Thread t = job.startAsync();
        Thread.sleep(200);
        check(job.snapshot().completedPages == 0, "paused job makes no progress");
        job.resume();
        check(!"paused".equals(job.snapshot().status), "resume leaves paused status");

        // Wait until gated on chapter 2 image fetch
        long deadline = System.currentTimeMillis() + 5000;
        while (!ft.gateImages && System.currentTimeMillis() < deadline) Thread.sleep(20);
        check(ft.gateImages, "job reached chapter 2 image gate");
        // Give worker a moment to enter transport wait
        Thread.sleep(150);
        job.cancel();
        ft.openGate();
        t.join(10000);
        check(!t.isAlive(), "cancelled job thread terminated");
        check("cancelled".equals(job.snapshot().status), "status is cancelled, got " + job.snapshot().status);
        File[] outFiles = new File(dir, "out").listFiles();
        check(outFiles != null && outFiles.length == 1, "only chapter 1 published file remains in outDir");
        Map<String, Object> v = ComicArchive.verifyCbz(outFiles[0]);
        check(((Number) v.get("pageCount")).intValue() == 2, "already-published chapter 1 CBZ intact");
        List<Map<String, String>> recs = job.recoverRecords();
        check(recs.size() == 1, "receipts contain only completed chapter 1");
    }

    static void testSameNameConflict(File root) throws Exception {
        File dir = new File(root, "t-conflict"); deleteTree(dir); dir.mkdirs();
        File outDir = new File(dir, "out"); outDir.mkdirs();
        FakeTransport ft = new FakeTransport();
        ComicMangaDex src = new ComicMangaDex(ft, 0);
        ComicPlan.Work book = src.getCatalog(WORK_UUID, null);

        String stem = ComicPlan.cleanStem(book.title + "_" + book.chapters.get(0).title);
        File existing = new File(outDir, stem + ".cbz");
        byte[] sentinel = "USER-EXISTING-FILE-PROTECTED".getBytes(StandardCharsets.UTF_8);
        Files.write(existing.toPath(), sentinel);

        ComicDownloadJob job = new ComicDownloadJob(src, book,
                Collections.singletonList(book.chapters.get(0).key()), "cbz", "chapter", "ltr",
                outDir, new File(dir, "cache"), new File(dir, "state"), null);
        job.run();
        check("completed".equals(job.snapshot().status), "conflict job completed");
        byte[] after = Files.readAllBytes(existing.toPath());
        check(Arrays.equals(sentinel, after), "pre-existing file bytes completely unchanged");
        check(job.snapshot().products.size() == 1 && !job.snapshot().products.get(0).equals(existing.getAbsolutePath()),
                "new file published under non-conflicting name");
        File[] files = outDir.listFiles((d, n) -> n.endsWith(".cbz"));
        check(files != null && files.length == 2, "two distinct CBZ files in outDir");
    }

    static void testImageValidationAndRetry(File root) throws Exception {
        File dir = new File(root, "t-retry"); deleteTree(dir); dir.mkdirs();
        FakeTransport ft = new FakeTransport();
        ComicMangaDex src = new ComicMangaDex(ft, 0);
        ComicPlan.Work book = src.getCatalog(WORK_UUID, null);

        // Retry once on 500 then succeed
        String pageMarker = "page1.png";
        ft.imageFailuresBeforeSuccess.put(pageMarker, 1);
        int before = ft.imageRequests.get();
        ComicDownloadJob job = new ComicDownloadJob(src, book,
                Collections.singletonList("lang:zh/" + CH1_UUID), "cbz", "chapter", "ltr",
                new File(dir, "out"), new File(dir, "cache"), new File(dir, "state"), null);
        job.run();
        check("completed".equals(job.snapshot().status), "retryable 500 recovered on retry");
        check(ft.imageRequests.get() > before + 2, "fetchPage retried failed page");
    }

    static void testSelectionEpubAndCacheReuse(File root) throws Exception {
        File dir = new File(root, "t-epub"); deleteTree(dir); dir.mkdirs();
        FakeTransport ft = new FakeTransport();
        ComicMangaDex src = new ComicMangaDex(ft, 0);
        ComicPlan.Work book = src.getCatalog(WORK_UUID, null);
        List<String> keys = Arrays.asList("lang:zh/" + CH1_UUID, "lang:zh/" + CH2_UUID);
        ComicDownloadJob job = new ComicDownloadJob(src, book, keys, "epub", "selection", "rtl",
                new File(dir, "out"), new File(dir, "cache"), new File(dir, "state"), null);
        job.run();
        check("completed".equals(job.snapshot().status) && job.snapshot().products.size() == 1, "selection mode outputs single EPUB");
        File epub = new File(job.snapshot().products.get(0));
        Map<String, Object> v = ComicArchive.verifyEpub(epub);
        check(((Number) v.get("pageCount")).intValue() == 5 && "rtl".equals(v.get("direction")), "merged EPUB verified with 5 pages & rtl");

        // Selection EPUB with one failing chapter must produce NO merged EPUB
        ft.specialError = "403";
        File out2 = new File(dir, "out2");
        ComicDownloadJob job2 = new ComicDownloadJob(src, book, keys, "epub", "selection", "rtl",
                out2, new File(dir, "cache2"), new File(dir, "state2"), null);
        job2.run();
        File[] o2 = out2.listFiles();
        check(o2 == null || o2.length == 0, "partial selection failure produces no merged EPUB");
        check(!"completed".equals(job2.snapshot().status), "partial selection status not completed");

        // --- A08: Global bounded page concurrency & non-blocking async cancel ---
        testA08ResourceBudgetAndAsyncCancel(root);
    }

    static void testA08ResourceBudgetAndAsyncCancel(File root) throws Exception {
        File dir = new File(root, "t-a08"); deleteTree(dir); dir.mkdirs();
        byte[] samplePng = tinyPng(4, 4);
        java.util.concurrent.atomic.AtomicInteger inFlight = new java.util.concurrent.atomic.AtomicInteger();
        java.util.concurrent.atomic.AtomicInteger maxObserved = new java.util.concurrent.atomic.AtomicInteger();
        java.util.concurrent.CountDownLatch disconnectCalled = new java.util.concurrent.CountDownLatch(1);

        ComicSource slowBoundedSource = new ComicSource() {
            @Override public String id() { return "sim"; }
            @Override public String displayName() { return "Sim"; }
            @Override public String version() { return "1"; }
            @Override public boolean isDownloadAllowed() { return true; }
            @Override public boolean canHandle(String u) { return true; }
            @Override public List<SearchItem> search(String q, CancelToken c) { return Collections.emptyList(); }
            @Override public ComicPlan.Work getCatalog(String w, CancelToken c) { return new ComicPlan.Work(); }
            @Override public List<PageSpec> getPages(String w, String g, String ch, CancelToken c) {
                List<PageSpec> list = new ArrayList<>();
                for (int i = 1; i <= 10; i++) {
                    list.add(new PageSpec(i, ch + "-p" + i, "https://uploads.mangadex.org/data/h/p" + i + ".png",
                            "sim", w, g, ch, 10));
                }
                return list;
            }
            @Override public byte[] fetchPage(PageSpec spec, CancelToken c) throws ComicSourceException {
                int cur = inFlight.incrementAndGet();
                maxObserved.accumulateAndGet(cur, Math::max);
                try {
                    Thread.sleep(30L);
                    c.check();
                    return samplePng;
                } catch (InterruptedException ie) {
                    Thread.currentThread().interrupt();
                    throw new ComicSourceException("cancelled", "cancelled", false);
                } finally {
                    inFlight.decrementAndGet();
                }
            }
        };

        ComicPlan.Work work = new ComicPlan.Work();
        work.workId = "w-a08"; work.title = "BudgetTest"; work.language = "zh"; work.direction = "ltr";
        work.groups.add(new ComicPlan.Group("g1", "zh"));
        work.chapters.add(new ComicPlan.Chapter("ch1", "g1", "Ch1", 1, Collections.emptyList(), 0));
        work.chapters.add(new ComicPlan.Chapter("ch2", "g1", "Ch2", 2, Collections.emptyList(), 0));

        // 1) Two concurrent ComicDownloadJobs with 10 pages each MUST NOT exceed MAX_CONCURRENT_PAGES globally
        ComicDownloadJob j1 = new ComicDownloadJob(slowBoundedSource, work,
                Collections.singletonList(work.chapters.get(0).key()), "cbz", "chapter", "ltr",
                new File(dir, "out1"), new File(dir, "cache1"), new File(dir, "state1"), null);
        ComicDownloadJob j2 = new ComicDownloadJob(slowBoundedSource, work,
                Collections.singletonList(work.chapters.get(1).key()), "cbz", "chapter", "ltr",
                new File(dir, "out2"), new File(dir, "cache2"), new File(dir, "state2"), null);
        Thread t1 = new Thread(j1::run);
        Thread t2 = new Thread(j2::run);
        t1.start(); t2.start();
        t1.join(15000); t2.join(15000);
        check("completed".equals(j1.snapshot().status) && "completed".equals(j2.snapshot().status), "A08 both concurrent jobs completed");
        check(maxObserved.get() > 1, "A08 pages actually download in parallel");
        check(maxObserved.get() <= ComicResourceBudget.MAX_CONCURRENT_PAGES,
                "A08 peak concurrent pages " + maxObserved.get() + " exceeded global cap " + ComicResourceBudget.MAX_CONCURRENT_PAGES);
        check(ComicResourceBudget.availablePagePermits() == ComicResourceBudget.MAX_CONCURRENT_PAGES,
                "A08 all page permits released cleanly");

        // 2) Cancel returns immediately (< 150ms) even when socket.disconnect() blocks for 350ms
        ComicSource.CancelToken slowToken = new ComicSource.CancelToken();
        java.net.HttpURLConnection slowConn = new java.net.HttpURLConnection(new java.net.URL("https://uploads.mangadex.org/slow")) {
            @Override public void disconnect() {
                try { Thread.sleep(350L); } catch (InterruptedException ignored) {}
                disconnectCalled.countDown();
            }
            @Override public boolean usingProxy() { return false; }
            @Override public void connect() {}
        };
        slowToken.track(slowConn, slowToken.awaitRequest());
        long startNs = System.nanoTime();
        Runnable asyncClose = slowToken.beginCancel();
        if (asyncClose != null) ComicResourceBudget.runAsyncCleanup(asyncClose);
        long elapsedMs = (System.nanoTime() - startNs) / 1_000_000L;
        check(elapsedMs < 150L, "A08 async cancel must not block caller thread: " + elapsedMs + "ms");
        check(disconnectCalled.await(3, java.util.concurrent.TimeUnit.SECONDS), "A08 async disconnect executed off-thread");
    }

    interface ThrowingCall { void run() throws Exception; }

    static void expectCode(String code, ThrowingCall call) {
        try {
            call.run();
            check(false, "expected ComicSourceException code " + code + " but nothing thrown");
        } catch (ComicSourceException e) {
            check(code.equals(e.code), "expected code " + code + " got " + e.code);
        } catch (Exception e) {
            check(false, "expected ComicSourceException " + code + " got " + e);
        }
    }

    static byte[] tinyPng(int w, int h) throws IOException {
        ByteArrayOutputStream raw = new ByteArrayOutputStream();
        for (int y = 0; y < h; y++) {
            raw.write(0);
            for (int x = 0; x < w; x++) raw.write(new byte[]{(byte) (120 + (x % 100)), 60, 90});
        }
        java.util.zip.Deflater def = new java.util.zip.Deflater(6);
        byte[] in = raw.toByteArray();
        def.setInput(in);
        def.finish();
        byte[] tmpBuf = new byte[in.length * 2 + 1024];
        int written = def.deflate(tmpBuf);
        byte[] comp = Arrays.copyOf(tmpBuf, written);
        def.end();
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        out.write(new byte[]{(byte) 137, 'P', 'N', 'G', 13, 10, 26, 10});
        writeChunk(out, "IHDR", be(w), be(h), new byte[]{8, 2, 0, 0, 0});
        writeChunk(out, "IDAT", comp);
        writeChunk(out, "IEND", new byte[0]);
        return out.toByteArray();
    }

    static byte[] be(int v) { return new byte[]{(byte) (v >> 24), (byte) (v >> 16), (byte) (v >> 8), (byte) v}; }

    static void writeChunk(ByteArrayOutputStream out, String type, byte[]... parts) throws IOException {
        int len = 0;
        for (byte[] p : parts) len += p.length;
        out.write(be(len));
        byte[] typeB = type.getBytes(StandardCharsets.US_ASCII);
        CRC32 crc = new CRC32();
        crc.update(typeB);
        out.write(typeB);
        for (byte[] p : parts) { crc.update(p); out.write(p); }
        out.write(be((int) crc.getValue()));
    }

    static void deleteTree(File f) {
        if (f == null || !f.exists()) return;
        File[] kids = f.listFiles();
        if (kids != null) for (File k : kids) deleteTree(k);
        f.delete();
    }
}
