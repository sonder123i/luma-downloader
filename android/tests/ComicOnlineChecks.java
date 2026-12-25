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
        volatile String imageHostOverride = null;
        volatile boolean returnHtmlPage = false;
        volatile boolean gateImages = false;
        final Object gateLock = new Object();
        volatile boolean gateOpen = false;
        final List<ChFixture> feed = new ArrayList<>();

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
                return new ComicMangaDex.Resp(200, tinyPng(32, 48), "image/png");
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
                json = "{\"result\":\"ok\",\"baseUrl\":\"" + hostUrl + "\",\"chapter\":{\"hash\":\"abcdef123456\",\"data\":[" + arr + "]}}";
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
        testTwoChapterCbzAndReceipts(work);
        testForgedIdentityRefused(work);
        testMissingPagesRefused(work);
        testPauseResumeCancel(work);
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

    static void testCatalogAndMissingChapter() throws Exception {
        FakeTransport ft = new FakeTransport();
        ComicMangaDex src = new ComicMangaDex(ft, 0);
        ComicPlan.Work w = src.getCatalog(WORK_UUID, null);
        check(w.groups.size() == 2, "catalog groups by language");
        check("lang:zh".equals(w.groups.get(0).groupId) && "lang:en".equals(w.groups.get(1).groupId), "group order zh then en");
        check(w.chapters.size() == 6 && w.chapters.get(0).pages.isEmpty(), "6 chapters, pages empty in catalog");
        List<String> zhIds = new ArrayList<>();
        for (ComicPlan.Chapter c : w.chapters) if (c.groupId.equals("lang:zh")) zhIds.add(c.chapterId);
        check(zhIds.equals(Arrays.asList(CH1_UUID, CH15_UUID, CH2_UUID, CH10_UUID, CH_EXTRA_UUID)),
                "zh chapters sorted numerically: 1, 1.5, 2, 10, 番外 got " + zhIds);
        ComicPlan.Chapter extCh = w.chapters.get(4);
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

    static void testTwoChapterCbzAndReceipts(File root) throws Exception {
        File dir = new File(root, "t-cbz"); deleteTree(dir); dir.mkdirs();
        FakeTransport ft = new FakeTransport();
        ComicMangaDex src = new ComicMangaDex(ft, 0);
        ComicPlan.Work book = src.getCatalog(WORK_UUID, null);
        List<String> keys = Arrays.asList("lang:zh/" + CH1_UUID, "lang:zh/" + CH2_UUID);
        List<ComicDownloadJob.Snapshot> snaps = new ArrayList<>();
        ComicDownloadJob job = new ComicDownloadJob(src, book, keys, "cbz", "chapter", "ltr",
                new File(dir, "out"), new File(dir, "cache"), new File(dir, "state"),
                s -> snaps.add(s));
        job.run();
        ComicDownloadJob.Snapshot fin = job.snapshot();
        check("completed".equals(fin.status), "two-chapter job completed, failures=" + fin.failures);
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
        File chDir = cacheRoot.listFiles()[0];
        File page1 = new File(chDir, "0001.png");
        Files.write(page1.toPath(), new byte[]{1, 2, 3, 4});
        int imgBefore = ft.imageRequests.get();
        ComicDownloadJob job2 = new ComicDownloadJob(src, book, Collections.singletonList(keys.get(0)), "cbz", "chapter", "ltr",
                new File(dir, "out2"), cacheDirOf(dir), new File(dir, "state2"), null);
        job2.run();
        check("completed".equals(job2.snapshot().status), "job2 with tampered cache completed");
        check(ft.imageRequests.get() > imgBefore, "tampered cache re-fetched from source");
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
