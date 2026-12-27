package app.link.mobile;

import com.sun.net.httpserver.HttpServer;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.InetSocketAddress;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.Arrays;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Production-pipeline integration checks for C5.
 * Compiles and executes the REAL production classes used by TransferService:
 *   ShareParser -> LinkPlanner -> CnMediaParser -> RecoveryPlan.cn()
 *   -> MediaFailover -> RangeFile -> CnMediaGuard.verifyStagedFile() -> Publication
 */
public final class CnMediaProdChecks {
    private static int passed = 0;
    static {
        check(DocumentCopy.biliCoverUrl("http://i0.hdslb.com/a.jpg").equals("https://i0.hdslb.com/a.jpg"),"cover");
        for(String raw:List.of("https://i0.hdslb.com.example/a.jpg","https://a@i0.hdslb.com/a.png",
                "https://i0.hdslb.com/a.mp4","https://example.org/hdslb.com/a.jpg"))
            check(DocumentCopy.biliCoverUrl(raw).isEmpty(),"reject invalid cover");
    }

    private static void check(boolean cond, String msg) {
        if (!cond) throw new AssertionError("FAIL: " + msg);
        passed++;
    }

    private static byte[] fakeJpeg(int extra) {
        byte[] b = new byte[12 + extra];
        b[0] = (byte) 0xFF; b[1] = (byte) 0xD8; b[2] = (byte) 0xFF; b[3] = (byte) 0xE0;
        b[4] = 0; b[5] = 0x10; b[6] = 'J'; b[7] = 'F'; b[8] = 'I'; b[9] = 'F';
        return b;
    }

    private static byte[] fakeMp4(int extra) {
        byte[] b = new byte[16 + extra];
        b[4] = 'f'; b[5] = 't'; b[6] = 'y'; b[7] = 'p';
        b[8] = 'i'; b[9] = 's'; b[10] = 'o'; b[11] = 'm';
        return b;
    }

    /** Minimal in-memory Publication.Store to verify end-to-end publish & receipt without MediaStore. */
    private static final class MemoryStore implements Publication.Store {
        final Map<String, byte[]> files = new LinkedHashMap<>();
        final Map<String, String> names = new LinkedHashMap<>();
        final Map<String, Boolean> pending = new LinkedHashMap<>();
        String indexedUri, indexedName;
        int nextId = 1;

        @Override public boolean markerExists(Publication p) { return false; }
        @Override public void discardMarkers(Publication p) {}
        @Override public String insert(Publication p) {
            String uri = "mem://downloads/" + (nextId++);
            names.put(uri, p.marker());
            pending.put(uri, true);
            return uri;
        }
        @Override public OutputStream output(String uri) {
            return new ByteArrayOutputStream() {
                @Override public void close() throws IOException {
                    files.put(uri, toByteArray());
                }
            };
        }
        @Override public InputStream input(String uri) {
            byte[] d = files.get(uri);
            return new ByteArrayInputStream(d == null ? new byte[0] : d);
        }
        @Override public Publication.Row inspect(Publication p) { return identity(p); }
        @Override public Publication.Row identity(Publication p) {
            String name = names.get(p.uri);
            Boolean isPend = pending.get(p.uri);
            if (name == null || isPend == null) return null;
            return new Publication.Row(isPend, name);
        }
        @Override public void cancelPending(Publication p) {
            files.remove(p.uri); names.remove(p.uri); pending.remove(p.uri);
        }
        @Override public void publish(Publication p) {
            names.put(p.uri, p.candidate(0));
            pending.put(p.uri, false);
        }
        @Override public boolean index(String uri, String displayName) {
            indexedUri = uri; indexedName = displayName;
            return true;
        }
        @Override public void clean() {}
    }

    public static void main(String[] args) throws Exception {
        var works = new java.util.ArrayList<CnMediaModels.Post>();
        for (String postId : List.of("123456","123457")) {
            var ref = CnMediaParser.recognize("https://www.douyin.com/video/" + postId);
            var media = new java.util.ArrayList<CnMediaModels.MediaItem>();
            for (int i=1; i<=2; i++) media.add(new CnMediaModels.MediaItem("abcdef012345678"+i, i,
                    CnMediaModels.MediaKind.IMAGE, "", 0, 0, "", "image/jpeg", List.of("https://example.org/a.jpg")));
            works.add(new CnMediaModels.Post(ref,"","","",0,CnMediaModels.PostType.UNKNOWN,media,""));
        }
        works.add(works.get(0));
        String saved = RecoveryPlan.cn("douyin","123456","image",1,"abcdef0123456781").identity();
        var picks = CnMediaParser.missingSelections(works, e -> saved.equals(
                RecoveryPlan.cn(e.site.key,e.postId,e.kind.key,e.ordinal,e.mediaId).identity()));
        check(picks.get(0).equals(java.util.Set.of(works.get(0).items.get(1).selection())), "only missing image");
        check(picks.get(1).size()==2 && picks.get(2).isEmpty(), "separate works and duplicate post");
        check(CnMediaParser.missingSelections(works,e -> true).stream().allMatch(java.util.Set::isEmpty), "no missing");

        testRecoveryPlanCn();
        testSharedVerifier();
        testSharedPagesFixture();
        testRenditions();
        testProductionRangeFailoverAndPublish();
        testProductionReorderedIdentity();
        System.out.println("PASS CnMediaProdChecks: " + passed + " assertions");
    }

    private static void testRenditions() throws Exception {
        var dyRef = CnMediaParser.recognize("https://www.douyin.com/video/7123456789012345681");
        String dy = """
            <script>window._ROUTER_DATA = {"loaderData":{"p":{"videoInfoRes":{"item_list":[
              {"aweme_id":"7123456789012345681","video":{
                "play_addr":{"width":640,"height":360,"url_list":["https://v.douyinvod.com/base.mp4"]},
                "bit_rate":[
                  {"gear_name":"full","play_addr":{"width":1080,"height":1920,
                    "url_list":["https://v.douyinvod.com/h.mp4?sig=a","https://v2.douyinvod.com/h.mp4"]}},
                  {"has_drm":1,"play_addr":{"width":2160,"height":3840,"url_list":["https://v.douyinvod.com/d.mp4"]}},
                  {"play_addr":{"width":4096,"height":4096,"url_list":["https://example.org/fake.mp4"]}}
                ]}}
            ]}}}}</script>
            """;
        var d = CnMediaParser.parseDouyinHtml(dyRef,dy,null,()->false).items.get(0);
        check(d.width==1080 && d.height==1920 && d.candidates.equals(List.of(
                "https://v.douyinvod.com/h.mp4?sig=a","https://v2.douyinvod.com/h.mp4")),"dy single tier");
        var refreshed = CnMediaParser.parseDouyinHtml(dyRef,dy.replace("sig=a","sig=b"),null,()->false);
        check(d.selection().equals(refreshed.items.get(0).selection()),"dy signature rotation");
        var lower = CnMediaParser.parseDouyinHtml(dyRef,dy.replace("1080","0"),null,()->false).items.get(0);
        check(lower.width==640 && !lower.selection().equals(d.selection()),"dy downgrade isolated");

        var xRef = CnMediaParser.recognize("https://www.xiaohongshu.com/explore/0123456789abcdef01234567");
        String xhs = """
            <script>window.__INITIAL_STATE__ = {"noteData":{"data":{"noteData":{"type":"video","video":{"media":{"stream":{
              "h264":[{"duration":6000,"width":720,"height":1280,"masterUrl":"https://sns-video-bd.xhscdn.com/l.mp4"}],
              "h265":[{"duration":6001,"width":1080,"height":1920,"masterUrl":"https://sns-video-bd.xhscdn.com/h.mp4",
                       "backupUrls":["https://sns-video-hw.xhscdn.com/h.mp4"]}],
              "av1":[{"duration":0,"width":4096,"height":4096,"masterUrl":"https://sns-video-bd.xhscdn.com/bad.mp4"}]
            }}}}}}}</script>
            """;
        var x = CnMediaParser.parseXiaohongshuHtml(xRef, xhs);
        var item = x.items.get(0);
        check(item.width==1080 && item.height==1920 && x.durationMs==6001 && item.qualityLabel.contains("H265")
                && item.candidates.size()==2 && item.candidates.stream().allMatch(u->u.endsWith("/h.mp4")),"xhs best valid track");
        var tie = CnMediaParser.parseXiaohongshuHtml(xRef,xhs.replace("720","1080").replace("1280","1920"));
        check(tie.items.get(0).qualityLabel.contains("H264") && tie.items.get(0).candidates.size()==1,"xhs equal codec rank");

        var ksRef = CnMediaParser.recognize("https://www.kuaishou.com/short-video/3xDemoKsPhoto02");
        String ks = """
            <script>window.INIT_STATE = {"a":{"photo":{"photoId":"3xDemoKsPhoto02","photoType":"VIDEO",
              "photoUrl":"https://alimov2.a.yximgs.com/default.mp4","photoH265Url":"https://alimov2.a.yximgs.com/other.mp4",
              "manifest":{"adaptationSet":[{"representation":[
                {"width":1280,"height":720,"url":"https://alimov2.a.yximgs.com/l.mp4"},
                {"width":3840,"height":2160,"url":"https://alimov2.a.yximgs.com/hls.m3u8?x=1"},
                {"width":1920,"height":1080,"url":"https://alimov2.a.yximgs.com/h.mp4",
                  "backupUrl":["https://alimov3.a.yximgs.com/h.mp4"]},
                {"width":999999999,"height":999999999,"url":"https://alimov2.a.yximgs.com/bad.mp4"}
              ]}]}}}}</script>
            """;
        var k = CnMediaParser.parseKuaishouHtml(ksRef,ks).items.get(0);
        check(k.width==1920 && k.height==1080 && k.candidates.equals(List.of(
                "https://alimov2.a.yximgs.com/h.mp4","https://alimov3.a.yximgs.com/h.mp4")),"ks isolated mirrors");
        var unknown = CnMediaParser.parseKuaishouHtml(ksRef,ks.replace("width","absent")).items.get(0);
        check(unknown.width==0 && unknown.height==0 && unknown.candidates.size()==1
                && unknown.candidates.get(0).endsWith("/default.mp4"),"ks fallback no cross-codec merge");
    }

    @SuppressWarnings("unchecked")
    private static void testSharedPagesFixture() throws Exception {
        File fixture = new File("tests/fixtures/contracts/cn-media-pages-v1.json");
        check(fixture.isFile(), "shared cn-media-pages-v1.json exists");
        String jsonText = new String(Files.readAllBytes(fixture.toPath()), StandardCharsets.UTF_8);
        Map<String, Object> root = (Map<String, Object>) MiniJson.parse(jsonText);
        List<Object> cases = (List<Object>) root.get("page_cases");
        check(cases != null && cases.size() >= 8, "shared page cases loaded (" + (cases == null ? 0 : cases.size()) + ")");
        for (Object obj : cases) {
            Map<String, Object> c = (Map<String, Object>) obj;
            String id = String.valueOf(c.get("id"));
            String site = String.valueOf(c.get("site"));
            String url = String.valueOf(c.get("url"));
            String html = String.valueOf(c.get("html"));
            String expectError = c.containsKey("expect_error") ? String.valueOf(c.get("expect_error")) : null;
            CnMediaModels.PostRef ref = CnMediaParser.recognize(url);
            check(ref != null, id + " recognized");
            try {
                CnMediaModels.Post post;
                if ("douyin".equals(site)) {
                    post = CnMediaParser.parseDouyinHtml(ref, html, null, () -> false);
                } else if ("xiaohongshu".equals(site)) {
                    post = CnMediaParser.parseXiaohongshuHtml(ref, html);
                } else if ("kuaishou".equals(site)) {
                    post = CnMediaParser.parseKuaishouHtml(ref, html);
                } else {
                    throw new AssertionError("unknown site " + site);
                }
                check(expectError == null, id + " expected error " + expectError + " but succeeded");
                check(String.valueOf(c.get("expect_type")).equals(post.type.key), id + " type match");
                if (post.type == CnMediaModels.PostType.GALLERY) {
                    var expected = switch (site) {
                        case "douyin" -> SiteAuth.Site.DY;
                        case "xiaohongshu" -> SiteAuth.Site.XHS;
                        case "kuaishou" -> SiteAuth.Site.KS;
                        default -> throw new AssertionError();
                    };
                    SiteAuth.provider = key -> key == expected ? key.markers[0] + "=fixture" : null;
                    try {
                        var requests = new java.util.ArrayList<String>();
                        var resolved = CnMediaParser.resolve(ref, (address, headers, cancel) -> {
                            requests.add(address);
                            check(SiteAuth.target(java.net.URI.create(address)) == expected, id+" scoped official host");
                            byte[] bytes = html.getBytes(java.nio.charset.StandardCharsets.UTF_8);
                            return new CnMediaGuard.Response() {
                                public int status() { return 200; }
                                public String header(String name) { return name.equals("Content-Type") ? "text/html" : null; }
                                public long contentLength() { return bytes.length; }
                                public java.io.InputStream body() { return new java.io.ByteArrayInputStream(bytes); }
                                public void close() {}
                            };
                        }, () -> false);
                        check(requests.size()==1 && resolved.ref.postId.equals(ref.postId)
                                && resolved.items.size()==post.items.size(), id+" authenticated page identity");
                    } finally { SiteAuth.provider = key -> null; }
                }
                var missing = post.missingImages(m -> m.ordinal == 1);
                for (var media : post.items)
                    check(missing.contains(media.selection()) ==
                            (media.kind == CnMediaModels.MediaKind.IMAGE && media.ordinal != 1), id + " missing image");
                check(post.missingImages(m -> true).isEmpty(), id + " all blocked");
                var all=post.selectGallery(java.util.Set.of(),null);
                check(all.size()==post.items.size() && post.selectGallery(all,null).isEmpty(),id+" invert");
                for(var kind:CnMediaModels.MediaKind.values()){
                    var only=post.selectGallery(all,kind);
                    for(var media:post.items)
                        check(only.contains(media.selection())==(media.kind==kind),id+" filter "+kind);
                }
                List<Object> expectKinds = (List<Object>) c.get("expect_kinds");
                check(post.items.size() == expectKinds.size(), id + " item count match");
                for (int i = 0; i < expectKinds.size(); i++) {
                    check(String.valueOf(expectKinds.get(i)).equals(post.items.get(i).kind.key), id + " kind[" + i + "] match");
                }
                if (c.containsKey("expect_candidates_min")) {
                    int minCand = ((Number) c.get("expect_candidates_min")).intValue();
                    check(post.items.get(0).candidates.size() >= minCand, id + " min candidates");
                }
            } catch (CnMediaModels.CnMediaError err) {
                check(expectError != null && expectError.equals(err.code.name()),
                        id + " error match (want=" + expectError + ", got=" + err.code + ")");
            }
        }
    }

    private static void testRecoveryPlanCn() {
        String stable = CnMediaModels.digest16("img-stable-1");
        RecoveryPlan plan = RecoveryPlan.cn("douyin", "7123456789012345681", "image", 2, stable);
        String encoded = plan.encode();
        check(encoded.startsWith("1:CN:douyin:7123456789012345681:image:2:"), "cn plan encode");
        check(!encoded.contains("http") && !encoded.contains("xsec"), "cn plan contains no url or token");

        RecoveryPlan decoded = RecoveryPlan.read(encoded, false, false);
        check(decoded.kind == RecoveryPlan.Kind.CN, "cn plan decode kind");
        check(decoded.cnSelection().equals("image.2." + stable), "cn plan selection roundtrip");
        check(decoded.matchesRequest(DirectBatch.Item.id(decoded.identity()), false, false, false), "cn plan matchesRequest");
        check(!decoded.matchesRequest(DirectBatch.Item.id("wrong"), false, false, false), "cn plan rejects wrong id");
        check(decoded.hint(true).contains("Wi-Fi"), "cn plan wifi hint preserved");

        // Malformed CN plan degrades to UNKNOWN
        check(RecoveryPlan.read("1:CN:evil:123:image:1:" + stable, false, false).kind == RecoveryPlan.Kind.UNKNOWN, "reject evil site");
        check(RecoveryPlan.read("1:CN:douyin:123:image:-1:" + stable, false, false).kind == RecoveryPlan.Kind.UNKNOWN, "reject negative ordinal");
        check(RecoveryPlan.read("1:CN:douyin:123:image:1:nothex", false, false).kind == RecoveryPlan.Kind.UNKNOWN, "reject bad digest");

        // Canonical reconstruction from persisted plan fields
        check("https://www.douyin.com/video/7123456789012345681".equals(
                CnMediaParser.canonicalUrl("douyin", "7123456789012345681")), "canonical dy");
        check("https://www.xiaohongshu.com/explore/0123456789abcdef01234567".equals(
                CnMediaParser.canonicalUrl("xiaohongshu", "0123456789abcdef01234567")), "canonical xhs");
        check("https://www.kuaishou.com/short-video/3xDemoKsPhoto02".equals(
                CnMediaParser.canonicalUrl("kuaishou", "3xDemoKsPhoto02")), "canonical ks");
    }

    private static void testSharedVerifier() throws Exception {
        File dir = Files.createTempDirectory("cn-verify-").toFile();
        try {
            File jpg = new File(dir, "ok.jpg");
            Files.write(jpg.toPath(), fakeJpeg(32));
            check(".jpg".equals(CnMediaGuard.verifyStagedFile(jpg, "image/")), "valid jpeg accepted");

            File htmlDisguised = new File(dir, "fake.jpg");
            Files.write(htmlDisguised.toPath(), "<!DOCTYPE html><html>error</html>".getBytes(StandardCharsets.UTF_8));
            boolean rejectedHtml = false;
            try { CnMediaGuard.verifyStagedFile(htmlDisguised, "image/"); }
            catch (CnMediaModels.CnMediaError e) { rejectedHtml = e.code == CnMediaModels.CnMediaError.Code.MEDIA_TYPE; }
            check(rejectedHtml, "disguised 200 HTML rejected by shared verifier");

            File mp4AsJpg = new File(dir, "wrong.jpg");
            Files.write(mp4AsJpg.toPath(), fakeMp4(32));
            boolean rejectedMismatch = false;
            try { CnMediaGuard.verifyStagedFile(mp4AsJpg, "image/"); }
            catch (CnMediaModels.CnMediaError e) { rejectedMismatch = e.code == CnMediaModels.CnMediaError.Code.MEDIA_TYPE; }
            check(rejectedMismatch, "mp4 masquerading as image rejected");

            File empty = new File(dir, "empty.jpg");
            Files.write(empty.toPath(), new byte[0]);
            boolean rejectedEmpty = false;
            try { CnMediaGuard.verifyStagedFile(empty, "image/"); }
            catch (CnMediaModels.CnMediaError e) { rejectedEmpty = e.code == CnMediaModels.CnMediaError.Code.MEDIA_EMPTY; }
            check(rejectedEmpty, "empty file rejected");

            // Corrupt MP4 ftyp header (boxSize=3 < 8) rejected by O(1) header sanity check
            byte[] badMp4 = fakeMp4(16);
            badMp4[3] = 3;
            File corruptMp4 = new File(dir, "corrupt.mp4");
            Files.write(corruptMp4.toPath(), badMp4);
            boolean rejectedBadBox = false;
            try { CnMediaGuard.verifyStagedFile(corruptMp4, "video/"); }
            catch (CnMediaModels.CnMediaError e) { rejectedBadBox = e.code == CnMediaModels.CnMediaError.Code.MEDIA_TYPE; }
            check(rejectedBadBox, "corrupt mp4 box size rejected");

            // Truncated PNG signature rejected
            byte[] badPng = new byte[]{(byte) 0x89, 'P', 'N', 'G', 0, 0, 0, 0, 0, 0, 0, 0};
            File corruptPng = new File(dir, "corrupt.png");
            Files.write(corruptPng.toPath(), badPng);
            boolean rejectedBadPng = false;
            try { CnMediaGuard.verifyStagedFile(corruptPng, "image/"); }
            catch (CnMediaModels.CnMediaError e) { rejectedBadPng = e.code == CnMediaModels.CnMediaError.Code.MEDIA_TYPE; }
            check(rejectedBadPng, "corrupt png header rejected");

            check("image/".equals(CnMediaGuard.expectedMimeFamilyFromName("测试 图片2.jpg")), "mime infer jpg");
            check("video/".equals(CnMediaGuard.expectedMimeFamilyFromName("测试.mp4")), "mime infer mp4");
            check("audio/".equals(CnMediaGuard.expectedMimeFamilyFromName("测试 背景音乐.mp3")), "mime infer mp3");
        } finally {
            deleteRec(dir);
        }
    }

    private static void testProductionRangeFailoverAndPublish() throws Exception {
        byte[] jpeg = fakeJpeg(256);
        AtomicInteger rlHits = new AtomicInteger(0);
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        int port = server.getAddress().getPort();
        String base = "http://127.0.0.1:" + port;

        server.createContext("/bad404.jpg", ex -> {
            ex.sendResponseHeaders(404, -1);
            ex.close();
        });
        server.createContext("/ok.jpg", ex -> {
            ex.getResponseHeaders().set("Content-Type", "image/jpeg");
            ex.getResponseHeaders().set("ETag", "\"prod-etag-1\"");
            String range = ex.getRequestHeaders().getFirst("Range");
            if (range != null && range.startsWith("bytes=")) {
                int start = Integer.parseInt(range.substring(6).replace("-", ""));
                byte[] tail = Arrays.copyOfRange(jpeg, start, jpeg.length);
                ex.getResponseHeaders().set("Content-Range", "bytes " + start + "-" + (jpeg.length - 1) + "/" + jpeg.length);
                ex.sendResponseHeaders(206, tail.length);
                try (OutputStream os = ex.getResponseBody()) { os.write(tail); }
            } else {
                ex.sendResponseHeaders(200, jpeg.length);
                try (OutputStream os = ex.getResponseBody()) { os.write(jpeg); }
            }
            ex.close();
        });
        server.createContext("/html200.jpg", ex -> {
            byte[] html = "<html><body>waf block</body></html>".getBytes(StandardCharsets.UTF_8);
            ex.getResponseHeaders().set("Content-Type", "image/jpeg");
            ex.sendResponseHeaders(200, html.length);
            try (OutputStream os = ex.getResponseBody()) { os.write(html); }
            ex.close();
        });
        server.createContext("/rl1.jpg", ex -> {
            if (rlHits.incrementAndGet() == 1) {
                ex.getResponseHeaders().set("Retry-After", "1");
                ex.sendResponseHeaders(429, -1);
                ex.close();
                return;
            }
            ex.getResponseHeaders().set("Content-Type", "image/jpeg");
            ex.sendResponseHeaders(200, jpeg.length);
            try (OutputStream os = ex.getResponseBody()) { os.write(jpeg); }
            ex.close();
        });
        server.createContext("/rl60.jpg", ex -> {
            ex.getResponseHeaders().set("Retry-After", "60");
            ex.sendResponseHeaders(429, -1);
            ex.close();
        });
        server.start();

        File dir = Files.createTempDirectory("cn-prod-pipe-").toFile();
        try {
            // 1. Primary 404 -> Backup 200 via REAL RangeFile + verifyStagedFile + Publication
            File staged = new File(dir, "primary");
            List<String> urls = Arrays.asList(base + "/bad404.jpg", base + "/ok.jpg");
            MediaFailover.fetch(urls, (u, idx) ->
                RangeFile.download(staged, u, () -> (HttpURLConnection) new URL(u).openConnection(), (b, t) -> {})
            );
            String verifiedExt = CnMediaGuard.verifyStagedFile(staged, "image/");
            check(".jpg".equals(verifiedExt) && staged.length() == jpeg.length, "failover+RangeFile+verify ok");

            MemoryStore store = new MemoryStore();
            Publication pub = new Publication(dir, "测试图集 图片2.jpg");
            String finalName = pub.create(store, out -> {
                try (InputStream in = new FileInputStream(staged)) {
                    DocumentCopy.copy(in, out, staged.length(), (g, t) -> {});
                }
            });
            check("测试图集 图片2.jpg".equals(finalName) && store.indexedName != null, "Publication receipt ok");

            // 2. HTTP 200 HTML disguised as image/jpeg is rejected by shared verifier before publish
            File htmlFile = new File(dir, "html_primary");
            RangeFile.download(htmlFile, base + "/html200.jpg",
                () -> (HttpURLConnection) new URL(base + "/html200.jpg").openConnection(), (b, t) -> {});
            boolean blockedHtml = false;
            try { CnMediaGuard.verifyStagedFile(htmlFile, CnMediaGuard.expectedMimeFamilyFromName("x.jpg")); }
            catch (CnMediaModels.CnMediaError e) { blockedHtml = true; }
            check(blockedHtml, "disguised 200 HTML blocked before Publication");

            // 3. HTTP 429 with Retry-After: 1 succeeds after respecting wait
            File rlFile = new File(dir, "rl1");
            long t0 = System.currentTimeMillis();
            RangeFile.download(rlFile, base + "/rl1.jpg",
                () -> (HttpURLConnection) new URL(base + "/rl1.jpg").openConnection(), (b, t) -> {});
            long elapsed = System.currentTimeMillis() - t0;
            check(rlFile.length() == jpeg.length && rlHits.get() >= 2 && elapsed >= 950L,
                    "429 Retry-After=1 respected (hits=" + rlHits.get() + ", elapsed=" + elapsed + "ms)");

            // 4. HTTP 429 with Retry-After: 60 fails fast without blocking worker thread
            File rl60File = new File(dir, "rl60");
            boolean rl60Failed = false;
            try {
                RangeFile.download(rl60File, base + "/rl60.jpg",
                    () -> (HttpURLConnection) new URL(base + "/rl60.jpg").openConnection(), (b, t) -> {});
            } catch (RangeFile.HttpStatusException e) {
                rl60Failed = e.status == 429 && e.retryAfterSec == 60;
            }
            check(rl60Failed, "429 Retry-After=60 surfaced cleanly and fast");
        } finally {
            server.stop(0);
            deleteRec(dir);
        }
    }

    private static void testProductionReorderedIdentity() throws Exception {
        // Simulate re-resolving a gallery where image order changed:
        // Original plan selected image #2 (stableId of "dy_img_2").
        String html1 = "<script>window._ROUTER_DATA = {\"loaderData\":{\"p\":{\"videoInfoRes\":{\"item_list\":[{"
                + "\"aweme_id\":\"7123456789012345681\",\"desc\":\"排序测试\",\"images\":["
                + "{\"uri\":\"dy_img_1\",\"url_list\":[\"https://p3.douyinpic.com/1.jpg\"]},"
                + "{\"uri\":\"dy_img_2\",\"url_list\":[\"https://p3.douyinpic.com/2.jpg\"]}"
                + "]}]}}}}</script>";
        String htmlReordered = "<script>window._ROUTER_DATA = {\"loaderData\":{\"p\":{\"videoInfoRes\":{\"item_list\":[{"
                + "\"aweme_id\":\"7123456789012345681\",\"desc\":\"排序测试\",\"images\":["
                + "{\"uri\":\"dy_img_2\",\"url_list\":[\"https://p3.douyinpic.com/2.jpg\"]},"
                + "{\"uri\":\"dy_img_1\",\"url_list\":[\"https://p3.douyinpic.com/1.jpg\"]}"
                + "]}]}}}}</script>";
        CnMediaModels.PostRef ref = CnMediaParser.recognize("https://www.douyin.com/note/7123456789012345681");
        CnMediaModels.Post p1 = CnMediaParser.parseDouyinHtml(ref, html1, null, () -> false);
        CnMediaModels.Post p2 = CnMediaParser.parseDouyinHtml(ref, htmlReordered, null, () -> false);
        CnMediaModels.MediaItem img2 = p1.items.get(1);
        RecoveryPlan plan = RecoveryPlan.cn("douyin", ref.postId, img2.kind.key, img2.ordinal, img2.stableId);
        // After reorder, selection "image.2.<id2>" does NOT silently match "image.1.<id2>" or "image.2.<id1>"!
        boolean matchedWrong = false;
        for (CnMediaModels.MediaItem m : p2.items) {
            if (plan.cnSelection().equals(m.selection())) matchedWrong = true;
        }
        check(!matchedWrong, "reordered gallery refuses silent wrong-item match");
    }

    private static void deleteRec(File f) {
        if (f.isDirectory()) {
            File[] cs = f.listFiles();
            if (cs != null) for (File c : cs) deleteRec(c);
        }
        f.delete();
    }
}
