package app.link.mobile;

import java.io.File;
import java.io.IOException;
import java.net.URI;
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
        testRedirectOrigins();
        testRedirectHeaders();
        testRedirectPost();
        testByteBudget();
        testKomiic();
        testWeebCentral();
        testBaozimhPageOrder();
        testBaozimh(workDir);
        testDirectSources(workDir);
        String reset = new ComicSourceException("network_failed", "", true,
                new java.net.SocketException("Connection reset private-test")).networkHint();
        ok(reset.contains("重置") && !reset.contains("private-test"), "reset hint hides transport details");
        ok(new ComicSourceException("network_failed", "", true, new java.net.SocketTimeoutException())
                .networkHint().contains("超时"), "distinguish timeout from reset");
        ok(new ComicSourceException("network_failed", "", true, new java.net.UnknownHostException())
                .networkHint().contains("DNS"), "DNS failure hint");
        testResumeV2(workDir);
        System.out.println("PASS ComicBreezeSourcesChecks " + checks + " checks");
    }

    private static void testRedirectOrigins() {
        URI site = URI.create("https://KOMIIC.com/a");
        ok(ComicHttpUtil.sameOrigin(site, URI.create("https://komiic.com:443/b")), "HTTPS default");
        ok(ComicHttpUtil.sameOrigin(URI.create("http://a.test"), URI.create("http://A.test:80")), "HTTP default");
        for (String other : new String[]{"http://komiic.com:443", "https://komiic.com:8443", "https://www.komiic.com"}) {
            ok(!ComicHttpUtil.sameOrigin(site, URI.create(other)), "different origin " + other);
        }
    }

    private static void testRedirectHeaders() throws Exception {
        URI site = URI.create(ComicKomiic.ORIGIN);
        URI www = URI.create("https://www.komiic.com/page");
        String ref = site + "/comic/1/chapter/2/images/all";
        Map<String, String> extra = Map.of("Authorization", "test", "Cookie", "test", "X-Key", "test");
        String[] hosts = {"komiic.com", "www.komiic.com", "*.komiic.com"};
        ComicHttpUtil.RedirectHeaders h = new ComicHttpUtil.RedirectHeaders(ref, extra);
        h.follow(site, site.resolve("/page"), 302, "GET", false, hosts);
        ok(h.extra == extra && ref.equals(h.referer), "same origin headers");
        h.follow(site, www, 302, "GET", true, hosts);
        ok(h.extra == null && ref.equals(h.referer), "approved image keeps only chapter referer");
        h.follow(www, site, 302, "GET", false, hosts);
        ok(h.extra == null && h.referer == null, "text redirect strips headers");
        for (String target : new String[]{"https://other.komiic.com", "https://komiic.com:8443", "https://other.test"}) {
            h = new ComicHttpUtil.RedirectHeaders(ref, extra);
            h.follow(site, URI.create(target), 302, "GET", true, hosts);
            ok(h.extra == null && h.referer == null, "unapproved image " + target);
        }
    }

    private static void testRedirectPost() throws Exception {
        URI site = URI.create(ComicKomiic.ORIGIN);
        for (int status : new int[]{307, 308}) {
            ComicHttpUtil.RedirectHeaders h = new ComicHttpUtil.RedirectHeaders(null, null);
            h.follow(site, site.resolve("/query"), status, "POST", false);
            try {
                h.follow(site, URI.create("https://komiic.com:8443"), status, "POST", false);
                throw new AssertionError("cross-origin POST allowed");
            } catch (IOException expected) {
                ok(expected.getMessage().contains("POST"), "reject POST " + status);
            }
        }
    }

    private static void testByteBudget() {
        long cap = 48L * 1024 * 1024;
        ok(ComicResourceBudget.tryAcquireBytes(Long.MAX_VALUE) == null, "oversize denied");
        try (ComicResourceBudget.BytePermit p = ComicResourceBudget.tryAcquireBytes(cap - 1)) {
            ok(p != null && ComicResourceBudget.tryAcquireBytes(2) == null, "aggregate cap");
            throw new OutOfMemoryError("simulated");
        } catch (OutOfMemoryError expected) {
            if (!"simulated".equals(expected.getMessage())) throw expected;
        }
        try (ComicResourceBudget.BytePermit p = ComicResourceBudget.tryAcquireBytes(cap)) {
            ok(p != null && ComicResourceBudget.tryAcquireBytes(1) == null, "capacity restored after error");
        }
    }

    private static void testDirectSources(File workDir) throws Exception {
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
        ok(copy.canHandle("https://www.copy5000.com/comic/abc"), "new copy link");
        int[] attempts = {0};
        ComicDirectSource limited = new ComicDirectSource(true, (t,g,url,image,ref,headers,host) -> {
            attempts[0]++;
            return utf8(210, "{}");
        });
        ComicDownloadJob blocked = new ComicDownloadJob(limited, copy.getCatalog("abc", null),
                List.of("g/c0", "g/c1"), "cbz", "chapter", "ltr", new File(workDir, "limited-out"),
                new File(workDir, "limited-cache"), new File(workDir, "limited-state"), null);
        blocked.run();
        ok(attempts[0] == 1 && "failed".equals(blocked.snapshot().status)
                && blocked.snapshot().products.isEmpty(), "restriction stops batch without publishing");
        for (int status : new int[]{200, 210}) {
            int[] calls = {0};
            ComicDirectSource restricted = new ComicDirectSource(true, (t,g,url,image,ref,headers,host) -> {
                calls[0]++;
                if (url.contains("/comics?")) return utf8(200, "{\"code\":200,\"results\":{\"list\":[]}}");
                return utf8(status, "{\"code\":210,\"message\":\"更新 1小時 private-test\"}");
            });
            for (String id : List.of("abc", "abc", "xyz")) {
                try { restricted.getCatalog(id, null); throw new AssertionError("restricted catalog"); }
                catch (ComicSourceException e) {
                    ok(e.code.equals("copy_restricted") && !e.retryable, "copy restriction");
                    ok(e.getMessage().contains("1 小时") && !e.getMessage().contains("private-test"), "safe wait hint");
                }
            }
            ok(calls[0] == 2 && restricted.browse("update", null).isEmpty(), "scope rejection to one work");
        }
        List<ComicSource.PageSpec> pages = copy.getPages("copy4000:abc", "g", "c1", null);
        ok(pages.size() == 2 && pages.get(0).url.endsWith("/1"), "restore copy order");
        ok(pages.get(0).pageId.equals(ComicDownloadJob.resourcePageId("c1", 1,
                java.net.URI.create(pages.get(0).url + "?sig=new"))), "copy signed page identity");
        copy.fetchPage(pages.get(0), null);
        order[0] = 1;
        try { copy.getPages("abc", "g", "c1", null); throw new AssertionError("duplicate order"); }
        catch (ComicSourceException e) { ok(e.code.equals("page_invalid"), "duplicate rejected"); }
        boolean[] allowed = {true};
        ComicDirectSource zai = new ComicDirectSource(false, (t,g,url,image,ref,headers,host) -> {
            if (url.contains("/detail/8?")) return utf8(200,
                    "{\"errno\":0,\"data\":{\"data\":{\"id\":8,\"title\":\"demo\",\"chapters\":[],\"is_need_login\":1}}}");
            String data = url.contains("/detail/")
                    ? "{\"id\":9,\"title\":\"demo\",\"chapters\":[{\"title\":\"G\",\"data\":[{\"chapter_id\":12,"
                        + "\"canRead\":" + allowed[0] + "},{\"chapter_id\":11}]}]}"
                    : "{\"comic_id\":9,\"chapter_id\":12,\"picnum\":1,\"page_url_hd\":[\"https://images.zaimanhua.com/1\"]}";
            return utf8(200, "{\"errno\":0,\"data\":{\"data\":" + data + "}}");
        });
        try { zai.getCatalog("8", null); throw new AssertionError("login gate"); }
        catch (ComicSourceException e) { ok(e.code.equals("catalog_login_required"), "login gate identified"); }
        ComicPlan.Chapter ch = zai.getCatalog("9", null).chapters.get(1);
        ok(ch.chapterId.equals("12") && zai.getPages("9", ch.groupId, "12", null).size() == 1, "zai order");
        var zaiPage = zai.getPages("9", ch.groupId, "12", null).get(0);
        ok(zaiPage.pageId.equals(ComicDownloadJob.resourcePageId("12", 1,
                java.net.URI.create(zaiPage.url + "?token=new"))), "zai signed page identity");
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
        ok(!testResourceFingerprint(src, w, pages.get(0), pages.get(0).url).equals(
                testResourceFingerprint(src, w, pages.get(0), "https://komiic.com/api/image/kid_2")), "kid change");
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

    private static String testResourceFingerprint(ComicSource src, ComicPlan.Work book,
            ComicSource.PageSpec p, String... urls) throws Exception {
        List<ComicSource.PageSpec> pages = new java.util.ArrayList<>();
        for (int i = 0; i < urls.length; i++)
            pages.add(new ComicSource.PageSpec(i + 1, p.pageId + i, urls[i], p.sourceId,
                    p.workId, p.groupId, p.chapterId, urls.length));
        return ComicDownloadJob.chapterFingerprint(src, book, p.groupId, p.chapterId, pages);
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
        String a = "https://scans-hot.planeptune.us/a.webp", b = "https://scans-hot.planeptune.us/b.webp";
        ok(!testResourceFingerprint(src, w, pages.get(0), a, b).equals(
                testResourceFingerprint(src, w, pages.get(0), b, a)), "wc path swap");
        ok(src.fetchPage(pages.get(0), null).length == TINY_PNG.length, "wc valid png");
    }

    private static void testBaozimhPageOrder() throws Exception {
        String one = "{\"order\":1,\"url\":\"/1\"}";
        String two = "{\"order\":2,\"url\":\"/2\"}";
        String three = "{\"order\":3,\"url\":\"/3\"}";
        for (String orders : List.of("0,1", "\"1\",\"2\"")) {
            String[] pair = orders.split(",");
            String rows = "[{\"order\":" + pair[0] + ",\"url\":\"/1\"},{\"order\":" + pair[1] + ",\"url\":\"/2\"}]";
            var normalized = ComicBaozimh.decodeChapterImages(encodeBaozimh(rows));
            for (int i = 0; i < 2; i++) {
                ok(Integer.valueOf(i + 1).equals(normalized.get(i).get("order"))
                        && ("/" + (i + 1)).equals(normalized.get(i).get("url")), "normalize page order");
            }
        }
        for (String rows : List.of(one + ",null," + three, one + "," + three, one + "," + one,
                "{\"order\":0,\"url\":\"/0\"}," + two, "{\"order\":true,\"url\":\"/1\"}",
                "{\"order\":1.0,\"url\":\"/1\"}", "{\"order\":\"x\",\"url\":\"/1\"}",
                "{\"order\":1e0,\"url\":\"/1\"}",
                "{\"order\":4294967297,\"url\":\"/1\"}",
                "{\"url\":\"/1\"}", "{\"order\":1.5,\"url\":\"/1\"}", "{\"order\":1,\"url\":\" \"}")) {
            try {
                ComicBaozimh.decodeChapterImages(encodeBaozimh("[" + rows + "]"));
                throw new AssertionError("accepted incomplete page list");
            } catch (ComicSourceException e) { ok("page_invalid".equals(e.code), "reject invalid page"); }
        }
        var sorted = ComicBaozimh.decodeChapterImages(encodeBaozimh("[" + three + "," + two + "," + one + "]"));
        for (int i = 0; i < 3; i++) ok(("/" + (i + 1)).equals(sorted.get(i).get("url")), "restore page order");
    }

    private static byte[] webpChunk(String name, byte[] payload) {
        return java.nio.ByteBuffer.allocate(8 + payload.length + (payload.length & 1))
                .order(java.nio.ByteOrder.LITTLE_ENDIAN).put(name.getBytes(StandardCharsets.US_ASCII))
                .putInt(payload.length).put(payload).array();
    }

    private static byte[] webpFile(byte[]... chunks) throws Exception {
        var body = new java.io.ByteArrayOutputStream();
        body.write("WEBP".getBytes(StandardCharsets.US_ASCII));
        for (byte[] chunk : chunks) body.write(chunk);
        return webpChunk("RIFF", body.toByteArray());
    }

    private static void testWebpStructure(byte[] valid) throws Exception {
        ComicImage.inspectBytesWithWebp(valid, 50_000_000L);
        ComicImage.inspectBytesWithWebp(webpFile(webpChunk("VP8L",
                new byte[]{0x2f, 0, 0, 0, 0x10, 0x45, 0x44, 0x44, 0})), 50_000_000L);
        ComicImage.inspectBytesWithWebp(valid, 50_000_000L);
        byte[] vp8 = {0x30, 0, 0, (byte) 0x9d, 1, 0x2a, 1, 0, 1, 0, 0, 0};
        byte[] zero = vp8.clone(), version = vp8.clone();
        zero[0] = 0x10;
        version[0] = 0x38;
        byte[] flags = new byte[10];
        flags[0] = 0x10;
        byte[] emptyAlpha = webpFile(webpChunk("VP8X", flags), webpChunk("ALPH", new byte[0]), webpChunk("VP8 ", vp8));
        byte[] wide = vp8.clone(), wideFlags = flags.clone();
        wide[6] = 2;
        wideFlags[4] = 1;
        byte[] shortAlpha = webpFile(webpChunk("VP8X", wideFlags), webpChunk("ALPH", new byte[]{0, 1}),
                webpChunk("VP8 ", wide));
        flags[0] = 2;
        var animation = new java.io.ByteArrayOutputStream();
        animation.write(webpChunk("VP8X", flags));
        animation.write(webpChunk("ANIM", new byte[6]));
        byte[] frame = new byte[16 + valid.length - 12];
        System.arraycopy(valid, 12, frame, 16, valid.length - 12);
        byte[] chunk = webpChunk("ANMF", frame);
        for (int i = 0; i < 512; i++) animation.write(chunk);
        ComicImage.inspectBytesWithWebp(webpFile(animation.toByteArray()), 50_000_000L);
        animation.write(chunk);
        for (byte[] bad : List.of(webpFile(webpChunk("VP8L", new byte[]{0x2f, 0, 0, 0, 0, 0})),
                webpFile(webpChunk("VP8L", new byte[]{0x2f, 0, 0, 0, 0, (byte) 0x88, (byte) 0x88, (byte) 0xe8, 0x3f})),
                webpFile(webpChunk("VP8L", new byte[]{0x2f, 0, 0, 0, 0, 0, 0, 0, 0, 1})),
                webpFile(webpChunk("VP8L", new byte[]{0x2f, 0, 0, 0, 0, 0, 0, 0})), shortAlpha,
                webpFile(webpChunk("VP8L", new byte[]{0x2f, 0, 0, 0, 0, 0, 0, 0, 1})),
                webpFile(webpChunk("VP8 ", zero)), webpFile(webpChunk("VP8 ", version)),
                emptyAlpha, webpFile(animation.toByteArray()))) {
            try {
                ComicImage.inspectBytesWithWebp(bad, 50_000_000L);
                throw new AssertionError("accepted malformed or excessive WebP");
            } catch (ComicImage.BadImage expected) { ok(true, "reject malformed or excessive WebP"); }
        }
    }

    private static void testInvalidWebpCache(File dir, byte[] valid) throws Exception {
        byte[] empty = new byte[30];
        System.arraycopy("RIFF".getBytes(StandardCharsets.US_ASCII), 0, empty, 0, 4);
        System.arraycopy("WEBPVP8X".getBytes(StandardCharsets.US_ASCII), 0, empty, 8, 8);
        empty[4] = 22;
        empty[16] = 10;
        byte[] overrun = valid.clone();
        java.util.Arrays.fill(overrun, 16, 20, (byte) 0xff);
        for (byte[] bad : List.of(empty, overrun, java.util.Arrays.copyOf(valid, valid.length - 1))) {
            try {
                ComicImage.inspectBytesWithWebp(bad, 50_000_000L);
                throw new AssertionError("accepted incomplete WebP");
            } catch (ComicImage.BadImage expected) { ok(true, "reject incomplete WebP"); }
        }
        java.nio.file.Files.createDirectories(dir.toPath());
        java.nio.file.Files.write(new File(dir, "0001.webp").toPath(), empty);
        java.nio.file.Files.write(new File(dir, "0002.webp").toPath(), overrun);
    }

    private static String queryFingerprint(ComicBaozimh src, ComicPlan.Work book, String[] response,
            String first, String second) throws Exception {
        response[0] = encodeBaozimh("[{\"order\":1,\"url\":\"/img?" + first
                + "\"},{\"order\":2,\"url\":\"/img?" + second + "\"}]");
        var pages = src.getPages("demo-slug", "main", "2", null);
        for (var page : pages) ok(!page.pageId.contains("="), "query excluded from page ID");
        return ComicDownloadJob.chapterFingerprint(src, book, "main", "2", pages);
    }

    private static void testQueryFingerprint(ComicBaozimh src, ComicPlan.Work book, String[] response) throws Exception {
        String key = queryFingerprint(src, book, response, "id=A", "id=B");
        ok(!key.equals(queryFingerprint(src, book, response, "id=B", "id=A")), "query swap");
        ok(!key.equals(queryFingerprint(src, book, response, "id=A", "id=C")), "query replacement");
        ok(!queryFingerprint(src, book, response, "key=A", "id=C").equals(
                queryFingerprint(src, book, response, "key=B", "id=C")), "business key change");
        ok(!queryFingerprint(src, book, response, "id=A&id=B", "id=C").equals(
                queryFingerprint(src, book, response, "id=B&id=A", "id=C")), "repeated id order");
        ok(key.equals(queryFingerprint(src, book, response, "id=A&token=a", "id=B&token=b")), "token refresh");
        ok(!queryFingerprint(src, book, response, "id=A&size=2&token=a", "id=B").equals(
                queryFingerprint(src, book, response, "size=2&ToKeN=b&id=A", "id=B")), "query order");
        ok(!queryFingerprint(src, book, response, "id=A&%69d=B", "id=C").equals(
                queryFingerprint(src, book, response, "%69d=B&id=A", "id=C")), "escaped repeated id order");
        for (String name : List.of("exp", "sp", "sr", "X-Amz-Date"))
            ok(!queryFingerprint(src, book, response, name + "=1", "id=C").equals(
                    queryFingerprint(src, book, response, name + "=2", "id=C")), "business " + name);
        ok(key.equals(queryFingerprint(src, book, response, "id=A&%74oken=a",
                "X-Amz-Date=42&X-Amz-Signature=s&X-Amz-Credential=c&id=B")), "signed query refresh");
    }

    private static void testBaozimh(File workDir) throws Exception {
        byte[] webp = Base64.getDecoder().decode("UklGRhoAAABXRUJQVlA4TA0AAAAvAAAAEAcQERGIiP4HAA==");
        var requests = new java.util.concurrent.atomic.AtomicInteger();
        String enc = encodeBaozimh("[{\"order\":2,\"url\":\"/2.png\"},{\"order\":1,\"url\":\"/1.png\"}]");
        List<Map<String, Object>> dec = ComicBaozimh.decodeChapterImages(enc);
        String[] response = {enc};
        ok(dec.size() == 2, "baozimh decoder roundtrip");
        ComicBaozimh src = new ComicBaozimh(new ComicBaozimh.Transport() {
            @Override public ComicHttpUtil.Resp getText(ComicSource.CancelToken t, long g, String u, String... h) {
                if (u.contains("/s?")) return utf8(200, "<a href=\"/manga/demo-slug\"><h3 class=\"cardtitle\">演示</h3></a>");
                if (u.contains("/manga/demo-slug")) return utf8(200, "<div data-mid=\"9988\"><h1>演示</h1></div>");
                if (u.contains("/api/manga/get")) return utf8(200, "{\"code\":200,\"data\":{\"title\":\"演示\",\"status\":\"連載中\",\"chapters\":[{\"id\":\"A\",\"attributes\":{\"title\":\"2A\",\"order\":2}},{\"id\":\"2\",\"attributes\":{\"title\":\"1B\",\"order\":1}}]}}");
                return utf8(200, "{\"code\":200,\"data\":{\"info\":{\"mid\":\"9988\",\"images\":{\"line\":2,\"images\":\"" + response[0] + "\"}}}}");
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
        String explicit = pages.get(0).url.replace(".top/", ".top:443/");
        String standard = testResourceFingerprint(src, book, pages.get(0), explicit);
        ok(standard.equals(testResourceFingerprint(src, book, pages.get(0), pages.get(0).url)), "default HTTPS port");
        ok(!standard.equals(testResourceFingerprint(src, book, pages.get(0), explicit.replace(":443/", ":8443/"))),
                "nonstandard HTTPS port");
        String key = ComicDownloadJob.chapterFingerprint(src, book, "main", "2", pages);
        response[0] = encodeBaozimh("[{\"order\":1,\"url\":\"/2.png\"},{\"order\":2,\"url\":\"/1.png\"}]");
        var swapped = src.getPages("demo-slug", "main", "2", null);
        ok(!key.equals(ComicDownloadJob.chapterFingerprint(src, book, "main", "2", swapped)), "swap invalidates cache");
        response[0] = encodeBaozimh("[{\"order\":1,\"url\":\"/1.png?token=a&expires=2&sig=b\"},{\"order\":2,\"url\":\"/2.png\"}]");
        var refreshed = src.getPages("demo-slug", "main", "2", null);
        ok(key.equals(ComicDownloadJob.chapterFingerprint(src, book, "main", "2", refreshed)), "signature refresh keeps cache");
        testQueryFingerprint(src, book, response);
        testWebpStructure(webp);
        response[0] = enc;
        testInvalidWebpCache(new File(new File(workDir, "cache"), key), webp);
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
