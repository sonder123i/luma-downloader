package app.link.mobile;

import java.io.File;
import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.List;
import java.util.Map;

/** Pure-JVM offline contract checks for Komiic, WeebCentral, Baozimh and Resume v2. */
public final class ComicBreezeSourcesChecks {
    private static int checks;
    private static final byte[] TINY_PNG = buildTinyPng();

    private static byte[] pngChunk(String type, byte[] data) {
        byte[] t = type.getBytes(StandardCharsets.US_ASCII);
        java.util.zip.CRC32 crc = new java.util.zip.CRC32();
        crc.update(t);
        crc.update(data);
        int len = data.length;
        int c = (int) crc.getValue();
        byte[] out = new byte[12 + len];
        out[0] = (byte) (len >>> 24); out[1] = (byte) (len >>> 16);
        out[2] = (byte) (len >>> 8); out[3] = (byte) len;
        System.arraycopy(t, 0, out, 4, 4);
        System.arraycopy(data, 0, out, 8, len);
        out[8 + len] = (byte) (c >>> 24); out[9 + len] = (byte) (c >>> 16);
        out[10 + len] = (byte) (c >>> 8); out[11 + len] = (byte) c;
        return out;
    }

    private static byte[] buildTinyPng() {
        byte[] sig = new byte[]{(byte) 0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A};
        byte[] ihdr = pngChunk("IHDR", new byte[]{0, 0, 0, 1, 0, 0, 0, 1, 8, 2, 0, 0, 0});
        java.util.zip.Deflater def = new java.util.zip.Deflater();
        def.setInput(new byte[]{0, (byte) 0xFF, 0, 0});
        def.finish();
        byte[] buf = new byte[64];
        int n = def.deflate(buf);
        def.end();
        byte[] idatData = new byte[n];
        System.arraycopy(buf, 0, idatData, 0, n);
        byte[] idat = pngChunk("IDAT", idatData);
        byte[] iend = pngChunk("IEND", new byte[0]);
        byte[] out = new byte[sig.length + ihdr.length + idat.length + iend.length];
        int p = 0;
        System.arraycopy(sig, 0, out, p, sig.length); p += sig.length;
        System.arraycopy(ihdr, 0, out, p, ihdr.length); p += ihdr.length;
        System.arraycopy(idat, 0, out, p, idat.length); p += idat.length;
        System.arraycopy(iend, 0, out, p, iend.length);
        return out;
    }
    private static final String STD_B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
    private static final String CUSTOM_B64 = "_-9876543210abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ";

    private static void ok(boolean cond, String msg) {
        if (!cond) throw new AssertionError("FAIL: " + msg);
        checks++;
    }

    private static String encodeBaozimh(String json) {
        String std = Base64.getUrlEncoder().withoutPadding().encodeToString(json.getBytes(StandardCharsets.UTF_8));
        StringBuilder mapped = new StringBuilder(std.length());
        for (int i = 0; i < std.length(); i++) mapped.append(CUSTOM_B64.charAt(STD_B64.indexOf(std.charAt(i))));
        StringBuilder joined = new StringBuilder(mapped.length());
        for (int i = 0, idx = 0; i < mapped.length(); i += 7, idx++) {
            String chunk = mapped.substring(i, Math.min(mapped.length(), i + 7));
            joined.append(idx % 2 == 1 ? new StringBuilder(chunk).reverse() : chunk);
        }
        int total = joined.length();
        int p3Len = total / 3;
        int p1Len = (total - p3Len) / 2;
        String p3 = joined.substring(0, p3Len);
        String p1 = joined.substring(p3Len, p3Len + p1Len);
        String p2 = joined.substring(p3Len + p1Len);
        return "J7r" + p1 + "kD" + p2 + "W4s" + p3 + "nQ";
    }

    private static ComicHttpUtil.Resp utf8(int code, String body) {
        return new ComicHttpUtil.Resp(code, body.getBytes(StandardCharsets.UTF_8), "text/plain");
    }

    public static void main(String[] args) throws Exception {
        File workDir = new File(args[0]);
        testKomiic();
        testWeebCentral();
        testBaozimh(workDir);
        testDirectSources();
        testResumeV2(workDir);
        System.out.println("PASS ComicBreezeSourcesChecks " + checks + " checks");
    }

    private static void testDirectSources() throws Exception {
        int[] order = {0};
        ComicDirectSource copy = new ComicDirectSource(true, (t, g, url, image, ref, headers, host) -> {
            if (image) {
                ok(headers == null && ref.equals("https://mangacopy.com/"), "image header isolation");
                return new ComicHttpUtil.Resp(200, TINY_PNG, "image/png");
            }
            String data;
            if (url.contains("/comic2/")) {
                data = "{\"comic\":{\"name\":\"demo\",\"path_word\":\"abc\"},\"groups\":{\"g\":{\"count\":2,\"name\":\"G\"}}}";
            } else if (url.contains("/chapters?")) {
                int offset = url.contains("offset=0") ? 0 : 1;
                data = "{\"total\":2,\"offset\":" + offset + ",\"list\":[{\"uuid\":\"c" + offset
                        + "\",\"comic_path_word\":\"abc\",\"group_path_word\":\"g\",\"name\":\"C\"}]}";
            } else {
                ok(url.contains("/chapter2/c1?"), "exact non-first chapter");
                data = "{\"chapter\":{\"uuid\":\"c1\",\"comic_path_word\":\"abc\",\"group_path_word\":\"g\","
                        + "\"size\":2,\"words\":[1," + order[0] + "],\"contents\":[{\"url\":\"https://st.mangafunb.fun/2\"},"
                        + "{\"url\":\"https://st.mangafunb.fun/1\"}]}}";
            }
            return utf8(200, "{\"code\":200,\"results\":" + data + "}");
        });
        List<ComicSource.PageSpec> pages = copy.getPages("copy4000:abc", "g", "c1", null);
        ok(pages.size() == 2 && pages.get(0).url.endsWith("/1"), "restore copy order");
        copy.fetchPage(pages.get(0), null);
        order[0] = 1;
        try { copy.getPages("abc", "g", "c1", null); throw new AssertionError("duplicate order"); }
        catch (ComicSourceException e) { ok(e.code.equals("page_invalid"), "duplicate rejected"); }
        boolean[] allowed = {true};
        ComicDirectSource zai = new ComicDirectSource(false, (t,g,url,image,ref,headers,host) -> {
            String data = url.contains("/detail/")
                    ? "{\"id\":9,\"title\":\"demo\",\"chapters\":[{\"title\":\"G\",\"data\":[{\"chapter_id\":12,"
                        + "\"canRead\":" + allowed[0] + "},{\"chapter_id\":11}]}]}"
                    : "{\"comic_id\":9,\"chapter_id\":12,\"picnum\":1,\"page_url_hd\":[\"https://images.zaimanhua.com/1\"]}";
            return utf8(200, "{\"errno\":0,\"data\":{\"data\":" + data + "}}");
        });
        ComicPlan.Chapter ch = zai.getCatalog("9", null).chapters.get(1);
        ok(ch.chapterId.equals("12") && zai.getPages("9", ch.groupId, "12", null).size() == 1, "zai order");
        allowed[0] = false;
        try { zai.getPages("9", ch.groupId, "12", null); throw new AssertionError("locked chapter"); }
        catch (ComicSourceException e) { ok(e.code.equals("download_forbidden"), "locked chapter rejected"); }
    }

    private static void testKomiic() throws Exception {
        final String[] lastReferer = {null};
        ComicKomiic src = new ComicKomiic(new ComicKomiic.Transport() {
            @Override public ComicHttpUtil.Resp postJson(ComicSource.CancelToken t, long g, String u, byte[] b) {
                String body = new String(b, StandardCharsets.UTF_8);
                if (body.contains("searchComicAndAuthorQuery")) {
                    return utf8(200, "{\"data\":{\"searchComicsAndAuthors\":{\"comics\":[{\"id\":\"101\",\"title\":\"測試\",\"status\":\"ONGOING\",\"imageUrl\":\"/c.jpg\",\"authors\":[{\"name\":\"甲\"}]}]}}}");
                }
                if (body.contains("comicByIds")) {
                    return utf8(200, "{\"data\":{\"comicByIds\":[{\"id\":\"101\",\"title\":\"測試\",\"status\":\"ONGOING\",\"imageUrl\":\"/c.jpg\",\"authors\":[{\"name\":\"甲\"}]}]}}");
                }
                if (body.contains("chapterByComicId")) {
                    return utf8(200, "{\"data\":{\"chaptersByComicId\":[{\"id\":\"c2\",\"serial\":\"2\",\"type\":\"chapter\"},{\"id\":\"c1\",\"serial\":\"1\",\"type\":\"chapter\"},{\"id\":\"2435\",\"serial\":\"2\",\"type\":\"book\"}]}}");
                }
                if (body.contains("imagesByChapterId")) {
                    return utf8(200, "{\"data\":{\"imagesByChapterId\":[{\"id\":\"p1\",\"kid\":\"kid_1\"}]}}");
                }
                return utf8(404, "{}");
            }
            @Override public ComicHttpUtil.Resp getImage(ComicSource.CancelToken t, long g, String u) {
                return new ComicHttpUtil.Resp(200, TINY_PNG, "image/png");
            }
            @Override public ComicHttpUtil.Resp getImage(ComicSource.CancelToken t, long g, String u, String referer) {
                lastReferer[0] = referer;
                return new ComicHttpUtil.Resp(200, TINY_PNG, "image/png");
            }
        }, 0L);
        ok(src.canHandle("https://komiic.com/comic/101"), "komiic url handle");
        ok(src.canHandle("komiic:101"), "komiic prefix handle");
        ok(!src.canHandle("https://evil.example/comic/101"), "komiic rejects foreign url");
        ok(src.search("測試", null).get(0).workId.equals("101"), "komiic search");
        ComicPlan.Work w = src.getCatalog("101", null);
        ok(w.chapters.size() == 3 && w.chapters.get(0).chapterId.equals("c1"), "komiic order");
        List<ComicSource.PageSpec> pages = src.getPages("101", "type:book", "2435", null);
        ok(pages.size() == 1 && pages.get(0).url.equals("https://komiic.com/api/image/kid_1"), "komiic page url");
        ok(src.fetchPage(pages.get(0), null).length == TINY_PNG.length, "komiic fetch valid png");
        ok("https://komiic.com/comic/101/chapter/2435/images/all".equals(lastReferer[0]), "komiic chapter referer");
        boolean threwMissing = false;
        try { src.getPages("101", "type:chapter", "missing", null); }
        catch (ComicSourceException e) { threwMissing = "chapter_missing".equals(e.code); }
        ok(threwMissing, "komiic no fallback ch1");
        ComicKomiic quota = new ComicKomiic(new ComicKomiic.Transport() {
            @Override public ComicHttpUtil.Resp postJson(ComicSource.CancelToken t, long g, String u, byte[] b) {
                return utf8(404, "{}");
            }
            @Override public ComicHttpUtil.Resp getImage(ComicSource.CancelToken t, long g, String u) {
                return new ComicHttpUtil.Resp(402, new byte[0], "application/json");
            }
        }, 0L);
        boolean threw402 = false;
        try { quota.fetchPage(pages.get(0), null); }
        catch (ComicSourceException e) { threw402 = "http_402".equals(e.code); }
        ok(threw402, "komiic 402 daily quota");
    }

    private static void testWeebCentral() throws Exception {
        String wUlid = "01J7ABC123DEF456GHJ789KMNP";
        String c1 = "01J7AAA111AAA111AAA111AAA1";
        String c2 = "01J7BBB222BBB222BBB222BBB2";
        ComicWeebCentral src = new ComicWeebCentral(new ComicWeebCentral.Transport() {
            @Override public ComicHttpUtil.Resp getText(ComicSource.CancelToken t, long g, String u, boolean htmx) {
                if (u.contains("/search/data")) return utf8(200, "<a href=\"/series/" + wUlid + "/demo\"><img src=\"https://temp.compsci88.com/cover/demo.jpg\" alt=\"Demo cover\"></a>");
                if (u.contains("/full-chapter-list")) return utf8(200, "<a href=\"/chapters/" + c2 + "\"><span class=\"grow\">Ch 2</span></a><a href=\"/chapters/" + c1 + "\"><span class=\"grow\">Ch 1</span></a>");
                if (u.contains("/images?")) return utf8(200, "<img src=\"https://scans-hot.planeptune.us/m/001.png\"><img src=\"/static/logo.png\">");
                return utf8(200, "<html><head><title>Demo | Weeb Central</title></head><body><h1>Demo</h1>Author(s): Jane Status: Complete</body></html>");
            }
            @Override public ComicHttpUtil.Resp getImage(ComicSource.CancelToken t, long g, String u) {
                return new ComicHttpUtil.Resp(200, TINY_PNG, "image/png");
            }
        }, 0L);
        ok(src.canHandle("https://weebcentral.com/series/" + wUlid + "/demo"), "wc url handle");
        ok(src.search("demo", null).get(0).workId.equals(wUlid), "wc search");
        ComicPlan.Work w = src.getCatalog(wUlid, null);
        ok(w.chapters.get(0).chapterId.equals(c1) && w.chapters.get(1).chapterId.equals(c2), "wc oldest first");
        List<ComicSource.PageSpec> pages = src.getPages(wUlid, "lang:en", c2, null);
        ok(pages.size() == 1 && pages.get(0).url.contains("planeptune.us"), "wc filtered images");
        ok(src.fetchPage(pages.get(0), null).length == TINY_PNG.length, "wc valid png");
    }

    private static void testBaozimh(File workDir) throws Exception {
        byte[] webp = Base64.getDecoder().decode("UklGRhoAAABXRUJQVlA4TA0AAAAvAAAAEAcQERGIiP4HAA==");
        var requests = new java.util.concurrent.atomic.AtomicInteger();
        String enc = encodeBaozimh("[{\"order\":2,\"url\":\"/2.png\"},{\"order\":1,\"url\":\"/1.png\"}]");
        List<Map<String, Object>> dec = ComicBaozimh.decodeChapterImages(enc);
        ok(dec.size() == 2, "baozimh decoder roundtrip");
        ComicBaozimh src = new ComicBaozimh(new ComicBaozimh.Transport() {
            @Override public ComicHttpUtil.Resp getText(ComicSource.CancelToken t, long g, String u, String... h) {
                if (u.contains("/s?")) return utf8(200, "<a href=\"/manga/demo-slug\"><h3 class=\"cardtitle\">演示</h3></a>");
                if (u.contains("/manga/demo-slug")) return utf8(200, "<div data-mid=\"9988\"><h1>演示</h1></div>");
                if (u.contains("/api/manga/get")) return utf8(200, "{\"code\":200,\"data\":{\"title\":\"演示\",\"status\":\"連載中\",\"chapters\":[{\"id\":\"A\",\"attributes\":{\"title\":\"2A\",\"order\":2}},{\"id\":\"2\",\"attributes\":{\"title\":\"1B\",\"order\":1}}]}}");
                return utf8(200, "{\"code\":200,\"data\":{\"info\":{\"mid\":\"9988\",\"images\":{\"line\":2,\"images\":\"" + enc + "\"}}}}");
            }
            @Override public ComicHttpUtil.Resp getImage(ComicSource.CancelToken t, long g, String u) {
                requests.incrementAndGet();
                if (u.endsWith("/1.png")) return new ComicHttpUtil.Resp(200, webp, "image/webp");
                return new ComicHttpUtil.Resp(200, TINY_PNG, "image/png");
            }
        }, 0L);
        ok(src.canHandle("https://baozimh.org/manga/demo-slug"), "baozimh url");
        ok(src.search("演示", null).get(0).workId.equals("demo-slug"), "baozimh search");
        List<ComicSource.PageSpec> pages = src.getPages("demo-slug", "main", "2", null);
        ok(pages.size() == 2 && pages.get(0).url.equals("https://c-nd2-1.6wm.top/1.png"), "baozimh c02b + line2");
        ComicPlan.Work book = src.getCatalog("demo-slug", null);
        for (String format : List.of("cbz", "epub")) {
            ComicDownloadJob job = new ComicDownloadJob(src, book, List.of("main/2"), format, "chapter", "ltr",
                    new File(workDir, format), new File(workDir, "cache"), new File(workDir, "state"), null);
            job.run();
            ok(job.snapshot().products.size() == 1, format + " " + job.snapshot().failures);
            ok(requests.get() == 2, "reuse cached WebP + PNG");
            try (var zip = new java.util.zip.ZipFile(job.snapshot().products.get(0))) {
                if ("cbz".equals(format)) {
                    ok(zip.getEntry("0001.webp") != null && zip.getEntry("0002.png") != null, "mixed CBZ");
                } else {
                    String opf = new String(zip.getInputStream(zip.getEntry("OEBPS/content.opf")).readAllBytes(),
                            StandardCharsets.UTF_8);
                    ok(opf.contains("p00001.webp\" media-type=\"image/webp\""), "WebP EPUB MIME");
                }
            }
        }
        boolean threwMissing = false;
        try { src.getPages("demo-slug", "main", "nope", null); }
        catch (ComicSourceException e) { threwMissing = "chapter_missing".equals(e.code); }
        ok(threwMissing, "baozimh no fallback ch1");
    }

    private static void testResumeV2(File workDir) throws Exception {
        File taskDir = new File(workDir, "task-komiic-1");
        ok(taskDir.mkdirs(), "mkdir task");
        ComicPlan.Work w = new ComicPlan.Work();
        w.sourceId = "komiic";
        w.workId = "101";
        w.title = "測試";
        w.language = "zh-Hant";
        w.groups.add(new ComicPlan.Group("type:chapter", "章节"));
        w.chapters.add(new ComicPlan.Chapter("c1", "type:chapter", "第 1 话", 1, List.of(), 0));
        new ComicDownloadJob.Resume(w, List.of("type:chapter/c1"), "cbz", "chapter", "rtl").save(taskDir);
        ComicDownloadJob.Resume loaded = ComicDownloadJob.Resume.load(taskDir);
        ok(loaded != null && "komiic".equals(loaded.book.sourceId) && "101".equals(loaded.book.workId), "resume comic-v2 roundtrip");
    }
}
