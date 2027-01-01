package app.link.mobile;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.BooleanSupplier;

import app.link.mobile.CnMediaGuard.Response;
import app.link.mobile.CnMediaGuard.Transport;
import app.link.mobile.CnMediaModels.CnMediaError;
import app.link.mobile.CnMediaModels.CnMediaError.Code;
import app.link.mobile.CnMediaModels.DownloadEntry;
import app.link.mobile.CnMediaModels.DownloadPlan;
import app.link.mobile.CnMediaModels.MediaItem;
import app.link.mobile.CnMediaModels.MediaKind;
import app.link.mobile.CnMediaModels.Post;
import app.link.mobile.CnMediaModels.PostRef;
import app.link.mobile.CnMediaModels.PostType;
import app.link.mobile.CnMediaModels.Site;

/** Offline pure-JVM verification for Douyin, Xiaohongshu and Kuaishou. */
public final class CnMediaChecks {
    private static int passed = 0;

    private static void check(boolean cond, String msg) {
        if (!cond) throw new AssertionError("FAIL: " + msg);
        passed++;
    }

    private static void checkThrows(Code expected, RunnableThrows r, String msg) {
        try {
            r.run();
        } catch (CnMediaError e) {
            check(e.code == expected, msg + " (expected " + expected + ", got " + e.code + ")");
            return;
        } catch (Exception e) {
            throw new AssertionError("FAIL: " + msg + " unexpected " + e);
        }
        throw new AssertionError("FAIL: " + msg + " expected " + expected + " but succeeded");
    }

    @FunctionalInterface
    private interface RunnableThrows {
        void run() throws Exception;
    }

    private static Response fakeResp(int status, byte[] body, Map<String, String> headers) {
        return new Response() {
            @Override public int status() { return status; }
            @Override public String header(String name) {
                for (Map.Entry<String, String> e : headers.entrySet()) {
                    if (e.getKey().equalsIgnoreCase(name)) return e.getValue();
                }
                return null;
            }
            @Override public long contentLength() { return body == null ? -1 : body.length; }
            @Override public InputStream body() {
                return body == null ? null : new ByteArrayInputStream(body);
            }
            @Override public void close() {}
        };
    }

    private static Response fakeResp(int status, byte[] body, String contentType) {
        Map<String, String> h = new HashMap<>();
        if (contentType != null) h.put("Content-Type", contentType);
        return fakeResp(status, body, h);
    }

    private static Map<String, String> headersOf(String... kv) {
        Map<String, String> m = new HashMap<>();
        for (int i = 0; i < kv.length; i += 2) m.put(kv[i], kv[i + 1]);
        return m;
    }

    // Minimal valid synthetic media headers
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

    public static void main(String[] args) throws Exception {
        testRecognitionAndPlanner();
        testDouyinParsing();
        testXiaohongshuParsing();
        testKuaishouParsing();
        testShortLinkExpansion();
        testDownloadAndRecovery();
        testFilenameAndSecurity();
        System.out.println("PASS CnMediaChecks: " + passed + " assertions");
    }

    private static void testRecognitionAndPlanner() {
        PostRef dyShort = CnMediaParser.recognize("https://v.douyin.com/AbCd123/");
        check(dyShort != null && dyShort.site == Site.DOUYIN && dyShort.isShort, "dy short");
        PostRef dyVideo = CnMediaParser.recognize("https://www.douyin.com/video/7123456789012345678");
        check(dyVideo != null && !dyVideo.isShort && "7123456789012345678".equals(dyVideo.postId), "dy video");
        PostRef dyNote = CnMediaParser.recognize("https://www.douyin.com/note/7123456789012345681");
        check(dyNote != null && dyNote.hintType == PostType.GALLERY, "dy note");
        PostRef dyModal = CnMediaParser.recognize("https://www.douyin.com/discover?modal_id=7123456789012345680");
        check(dyModal != null && "7123456789012345680".equals(dyModal.postId), "dy modal");
        check(CnMediaParser.recognize("https://www.douyin.com.evil.example/video/7123456789012345678") == null, "dy evil");
        check(CnMediaParser.recognize("https://127.0.0.1/video/7123456789012345678") == null, "ssrf ip");
        check(CnMediaParser.recognize("https://user@www.douyin.com/video/7123456789012345678") == null, "userinfo");

        PostRef xhs = CnMediaParser.recognize(
                "https://www.xiaohongshu.com/discovery/item/abcdef0123456789abcdef01?xsec_token=SYNTH_TOKEN_123&xsec_source=pc_share&extra=drop");
        check(xhs != null && xhs.site == Site.XIAOHONGSHU && xhs.hasContext(), "xhs context");
        check(!xhs.toString().contains("SYNTH_TOKEN_123"), "xhs context hidden from toString");
        check(xhs.contextUrl.contains("xsec_token=SYNTH_TOKEN_123") && !xhs.contextUrl.contains("extra="), "xhs context filtered");
        check("https://www.xiaohongshu.com/explore/abcdef0123456789abcdef01".equals(xhs.canonicalUrl), "xhs canonical");
        check(CnMediaParser.recognize("https://evil-xiaohongshu.com/explore/0123456789abcdef01234567") == null, "xhs evil");

        PostRef ks = CnMediaParser.recognize("https://m.gifshow.com/fw/photo/3xDemoKsPhoto02");
        check(ks != null && ks.site == Site.KUAISHOU && "3xDemoKsPhoto02".equals(ks.postId), "ks photo");
        check(CnMediaParser.recognize("https://kuaishou.com.example.org/short-video/3xDemoKsVideo01") == null, "ks evil");

        // Mixed input through LinkPlanner: CN links must NEVER be batchable or DIRECT_MEDIA
        String mixed = "看看这个抖音：https://v.douyin.com/AbCd123/，\n"
                + "小红书笔记（https://www.xiaohongshu.com/explore/0123456789abcdef01234567）\n"
                + "快手 https://www.kuaishou.com/short-video/3xDemoKsVideo01\n"
                + "https://www.bilibili.com/video/BV1xx411c7mD\n"
                + "https://example.org/media/demo.mp4\n"
                + "纯文字无链接\n";
        LinkPlanner.Result plan = LinkPlanner.plan(mixed);
        check(plan.items.size() == 6, "mixed size");
        check(plan.items.get(0).kind == LinkPlanner.Kind.CN_MEDIA && "douyin".equals(plan.items.get(0).source) && !plan.items.get(0).batchable, "plan dy");
        check(plan.items.get(1).kind == LinkPlanner.Kind.CN_MEDIA && "xiaohongshu".equals(plan.items.get(1).source) && !plan.items.get(1).batchable, "plan xhs");
        check(plan.items.get(2).kind == LinkPlanner.Kind.CN_MEDIA && "kuaishou".equals(plan.items.get(2).source) && !plan.items.get(2).batchable, "plan ks");
        check(plan.items.get(3).kind == LinkPlanner.Kind.BILI, "plan bili");
        check(plan.items.get(4).kind == LinkPlanner.Kind.DIRECT_MEDIA && plan.items.get(4).batchable, "plan direct");
        check(plan.items.get(5).kind == LinkPlanner.Kind.ISSUE, "plan issue");
        check(plan.unsupportedForSummary == 0 && plan.unsupportedSeen == 1, "cn not unsupported");
    }

    private static void testDouyinParsing() throws Exception {
        PostRef ref = CnMediaParser.recognize("https://www.douyin.com/note/7123456789012345681");
        String galleryHtml = "<script>window._ROUTER_DATA = {\"loaderData\":{\"note_page\":{\"videoInfoRes\":{"
                + "\"item_list\":[{\"aweme_id\":\"7123456789012345681\",\"desc\":\"测试图集\",\"author\":{\"nickname\":\"作者A\"},"
                + "\"images\":["
                + "{\"uri\":\"img1\",\"width\":1080,\"height\":1440,\"url_list\":[\"https://p3.douyinpic.com/a1.webp\",\"https://p3.douyinpic.com/a1.jpg\"]},"
                + "{\"uri\":\"img2\",\"url_list\":[\"https://p3.douyinpic.com/a2.jpg\"],\"video\":{\"play_addr\":{\"uri\":\"lv2\",\"url_list\":[\"https://v3.douyinvod.com/live2.mp4\"]}}},"
                + "{\"uri\":\"img3\",\"url_list\":[\"https://p3.douyinpic.com/a3.jpg\"]},"
                + "{\"uri\":\"img4\",\"url_list\":[\"https://p3.douyinpic.com/a4.jpg\"]},"
                + "{\"uri\":\"img5\",\"url_list\":[\"https://p3.douyinpic.com/a5.jpg\"]}"
                + "],\"music\":{\"uri\":\"m1\",\"duration\":15,\"play_url\":{\"url_list\":[\"https://v3.douyinvod.com/bgm.mp3\"]}}}]}}}}</script>";
        Post post = CnMediaParser.parseDouyinHtml(ref, galleryHtml, null, () -> false);
        check(post.type == PostType.GALLERY, "dy gallery type");
        check("测试图集".equals(post.title) && "作者A".equals(post.author), "dy metadata");
        // 5 images + 1 live photo + 1 audio = 7 items
        check(post.items.size() == 7, "dy gallery count=" + post.items.size());
        check(post.items.get(0).candidates.get(0).endsWith("a1.jpg"), "dy jpeg preferred");
        check(post.items.get(2).kind == MediaKind.LIVE && post.items.get(2).ordinal == 2, "dy live photo follows image 2");
        check(post.items.get(6).kind == MediaKind.AUDIO && post.items.get(6).ordinal == 0, "dy music last");

        // Selecting only image #2 and image #5 preserves ordinals 2 and 5
        Set<String> pick = new LinkedHashSet<>(Arrays.asList(
                post.items.get(1).selection(), post.items.get(5).selection()));
        DownloadPlan dp = CnMediaParser.plan(post, pick, 0);
        check(dp.entries.size() == 2, "dy plan 2 items");
        check(dp.entries.get(0).filename.contains("图片2"), "dy ordinal 2 kept: " + dp.entries.get(0).filename);
        check(dp.entries.get(1).filename.contains("图片5"), "dy ordinal 5 kept: " + dp.entries.get(1).filename);

        // Silent music (duration=0) excluded
        String silentHtml = galleryHtml.replace("\"duration\":15", "\"duration\":0");
        Post silentPost = CnMediaParser.parseDouyinHtml(ref, silentHtml, null, () -> false);
        check(silentPost.items.size() == 6, "dy silent music excluded");

        // ID mismatch rejected
        String wrongIdHtml = galleryHtml.replace("7123456789012345681", "9999999999999999999");
        checkThrows(Code.ID_MISMATCH, () -> CnMediaParser.parseDouyinHtml(ref, wrongIdHtml, null, () -> false), "dy id mismatch");

        // Deleted item via filter_list
        String deletedHtml = "<script>window._ROUTER_DATA = {\"loaderData\":{\"p\":{\"videoInfoRes\":{"
                + "\"item_list\":[],\"filter_list\":[{\"detail_msg\":\"作品已删除\"}]}}}}</script>";
        checkThrows(Code.NOT_FOUND, () -> CnMediaParser.parseDouyinHtml(ref, deletedHtml, null, () -> false), "dy deleted");

        // Video with DRM rejected
        String drmVideoHtml = "<script>window._ROUTER_DATA = {\"loaderData\":{\"p\":{\"videoInfoRes\":{"
                + "\"item_list\":[{\"aweme_id\":\"7123456789012345681\",\"video\":{\"has_drm\":true,\"play_addr\":{\"url_list\":[\"https://v3.douyinvod.com/v.mp4\"]}}}]}}}}</script>";
        checkThrows(Code.PAGE_ACCESS, () -> CnMediaParser.parseDouyinHtml(ref, drmVideoHtml, null, () -> false), "dy drm");

        // Public video accepted
        String videoHtml = "<script>window._ROUTER_DATA = {\"loaderData\":{\"p\":{\"videoInfoRes\":{"
                + "\"item_list\":[{\"aweme_id\":\"7123456789012345681\",\"desc\":\"公开视频\",\"video\":{\"duration\":12000,\"play_addr\":{\"url_list\":[\"https://v3.douyinvod.com/v.mp4\"]}}}]}}}}</script>";
        Post vp = CnMediaParser.parseDouyinHtml(ref, videoHtml, null, () -> false);
        check(vp.type == PostType.VIDEO && vp.items.size() == 1 && "00:12".equals(vp.durationLabel()), "dy video");

        // Slidesinfo enrichment when /share/video/ omits live-photo video entries
        String staticOnlyHtml = "<script>window._ROUTER_DATA = {\"loaderData\":{\"note_page\":{\"videoInfoRes\":{"
                + "\"item_list\":[{\"aweme_id\":\"7123456789012345681\",\"desc\":\"完整标题不含截断\",\"author\":{\"nickname\":\"作者A\"},"
                + "\"images\":["
                + "{\"uri\":\"img1\",\"width\":1080,\"height\":1440,\"url_list\":[\"https://p3.douyinpic.com/a1.jpg\"]},"
                + "{\"uri\":\"img2\",\"width\":1080,\"height\":1440,\"url_list\":[\"https://p3.douyinpic.com/a2.jpg\"]}"
                + "]}]}}}}</script>";
        String slidesJson = "{\"aweme_details\":[{\"aweme_id\":\"7123456789012345681\",\"desc\":\"截断……版本过低\",\"images\":["
                + "{\"uri\":\"img1\",\"clip_type\":2,\"url_list\":[\"https://p3.douyinpic.com/a1.jpg\"]},"
                + "{\"uri\":\"img2\",\"clip_type\":4,\"url_list\":[\"https://p3.douyinpic.com/a2.jpg\"],"
                + "\"video\":{\"play_addr\":{\"uri\":\"lv_s2\",\"url_list\":[\"https://api-play-hl.amemv.com/aweme/v1/play/\",\"https://v5-default.365yg.com/live2.mp4?sig=ok\"]}}}"
                + "]}]}";
        AtomicInteger slidesCalls = new AtomicInteger();
        Transport slidesTx = (u, h, c) -> {
            slidesCalls.incrementAndGet();
            check(u.contains("/web/api/v2/aweme/slidesinfo/"), "slidesinfo endpoint called: " + u);
            return fakeResp(200, slidesJson.getBytes(StandardCharsets.UTF_8), "application/json; charset=utf-8");
        };
        Post enriched = CnMediaParser.parseDouyinHtml(ref, staticOnlyHtml, slidesTx, () -> false);
        check(slidesCalls.get() == 1, "slidesinfo called once");
        check("完整标题不含截断".equals(enriched.title), "full share-page title preserved");
        check(enriched.items.size() == 3, "2 static + 1 live=" + enriched.items.size());
        check(enriched.items.get(2).kind == MediaKind.LIVE && enriched.items.get(2).ordinal == 2, "live ordinal 2");
        check(enriched.items.get(2).candidates.size() == 1
                && enriched.items.get(2).candidates.get(0).startsWith("https://v5-default.365yg.com/live2.mp4"),
                "only trusted 365yg candidate kept");

        // play_addr_h264 fallback when play_addr has only non-whitelisted hosts
        String h264Json = "{\"aweme_details\":[{\"aweme_id\":\"7123456789012345681\",\"images\":["
                + "{\"uri\":\"img1\"},"
                + "{\"uri\":\"img2\",\"video\":{\"play_addr\":{\"uri\":\"lv_p\",\"url_list\":[\"https://api-play-hl.amemv.com/aweme/v1/play/\"]},"
                + "\"play_addr_h264\":{\"uri\":\"lv_h264\",\"url_list\":[\"https://v11-default.365yg.com/live2-h264.mp4\"]}}}"
                + "]}]}";
        Post h264Post = CnMediaParser.parseDouyinHtml(ref, staticOnlyHtml,
                (u, h, c) -> fakeResp(200, h264Json.getBytes(StandardCharsets.UTF_8), "application/json"), () -> false);
        check(h264Post.items.size() == 3 && h264Post.items.get(2).candidates.get(0).contains("v11-default.365yg.com"),
                "play_addr_h264 fallback works");

        // Mismatched aweme_id in slidesinfo degrades silently to static images
        String wrongSlides = slidesJson.replace("7123456789012345681", "9999999999999999999");
        Post degradedId = CnMediaParser.parseDouyinHtml(ref, staticOnlyHtml,
                (u, h, c) -> fakeResp(200, wrongSlides.getBytes(StandardCharsets.UTF_8), "application/json"), () -> false);
        check(degradedId.items.size() == 2, "mismatched slidesinfo aweme_id ignored");

        // HTTP 500 or non-JSON slidesinfo degrades silently to static images
        Post degradedErr = CnMediaParser.parseDouyinHtml(ref, staticOnlyHtml,
                (u, h, c) -> fakeResp(500, "<html>err</html>".getBytes(StandardCharsets.UTF_8), "text/html"), () -> false);
        check(degradedErr.items.size() == 2, "failed slidesinfo degrades silently");

        // HTTP 429 from slidesinfo must propagate RATE_LIMITED
        checkThrows(Code.RATE_LIMITED, () -> CnMediaParser.parseDouyinHtml(ref, staticOnlyHtml,
                (u, h, c) -> fakeResp(429, new byte[0], headersOf("Retry-After", "12")), () -> false),
                "slidesinfo 429 propagated");

        // Share page that already has live video must not call slidesinfo
        AtomicInteger skippedSlides = new AtomicInteger();
        CnMediaParser.parseDouyinHtml(ref, galleryHtml, (u, h, c) -> {
            skippedSlides.incrementAndGet();
            return fakeResp(500, new byte[0], "text/plain");
        }, () -> false);
        check(skippedSlides.get() == 0, "slidesinfo skipped when video already present");
    }

    private static void testXiaohongshuParsing() throws Exception {
        PostRef ref = CnMediaParser.recognize("https://www.xiaohongshu.com/explore/0123456789abcdef01234567");
        // Includes bare `undefined` outside quotes AND literal "undefined" INSIDE title string!
        String html = "<script>window.__INITIAL_STATE__ = {\"note\":{\"noteDetailMap\":{"
                + "\"0123456789abcdef01234567\":{\"note\":{"
                + "\"noteId\":\"0123456789abcdef01234567\",\"type\":\"normal\","
                + "\"title\":\"标题含undefined字样\",\"user\":{\"nickname\":\"作者B\"},"
                + "\"extra\":undefined,"
                + "\"imageList\":["
                + "{\"fileId\":\"f1\",\"urlOriginal\":\"http://sns-webpic-qc.xhscdn.com/orig1.jpg\",\"livePhoto\":true,\"stream\":{\"h264\":[{\"masterUrl\":\"https://sns-video-bd.xhscdn.com/live1.mp4\"}]}},"
                + "{\"fileId\":\"f2\",\"infoList\":[{\"imageScene\":\"WB_DFT\",\"url\":\"https://sns-webpic-qc.xhscdn.com/thumb2.jpg\"},{\"imageScene\":\"ORIGINAL\",\"url\":\"https://sns-webpic-qc.xhscdn.com/orig2.jpg\"}]}"
                + "]}}}}}</script>";
        Post post = CnMediaParser.parseXiaohongshuHtml(ref, html);
        check(post.type == PostType.GALLERY, "xhs gallery");
        check("标题含undefined字样".equals(post.title), "xhs preserves undefined inside string");
        check(post.items.size() == 3, "xhs 2 images + 1 live");
        check(post.items.get(0).candidates.get(0).startsWith("https://sns-webpic-qc.xhscdn.com/orig1.jpg"), "xhs http upgraded to https");
        check(post.items.get(2).candidates.get(0).endsWith("orig2.jpg"), "xhs ORIGINAL scene preferred");

        // Video note with backupUrls
        String videoHtml = "<script>window.__INITIAL_STATE__ = {\"note\":{\"noteDetailMap\":{"
                + "\"0123456789abcdef01234567\":{\"note\":{"
                + "\"noteId\":\"0123456789abcdef01234567\",\"type\":\"video\",\"title\":\"测试视频\","
                + "\"video\":{\"media\":{\"stream\":{\"h264\":[{\"duration\":5000,\"masterUrl\":\"https://sns-video-bd.xhscdn.com/m.mp4\",\"backupUrls\":[\"https://sns-video-hw.xhscdn.com/b1.mp4\"]}]}}}"
                + "}}}}}</script>";
        Post vp = CnMediaParser.parseXiaohongshuHtml(ref, videoHtml);
        check(vp.type == PostType.VIDEO && vp.items.get(0).candidates.size() == 2, "xhs video master+backup");

        // Note ID mismatch
        String badId = videoHtml.replace("\"noteId\":\"0123456789abcdef01234567\"", "\"noteId\":\"ffffffffffffffffffffffff\"");
        checkThrows(Code.ID_MISMATCH, () -> CnMediaParser.parseXiaohongshuHtml(ref, badId), "xhs id mismatch");

        // Login page
        checkThrows(Code.LOGIN_REQUIRED, () -> CnMediaParser.parseXiaohongshuHtml(ref, "<html>请登录 login</html>"), "xhs login");
    }

    private static void testKuaishouParsing() throws Exception {
        PostRef ref = CnMediaParser.recognize("https://www.kuaishou.com/short-video/3xDemoKsPhoto02");
        String atlasHtml = "<script>window.INIT_STATE = {\"entry1\":{\"photo\":{"
                + "\"photoId\":\"3xDemoKsPhoto02\",\"caption\":\"快手图集\",\"userName\":\"作者C\","
                + "\"ext_params\":{\"atlas\":{\"cdn\":[\"p1.a.yximgs.com\"],\"list\":[\"/upic/1.jpg\",\"/upic/2.jpg\"],\"music\":\"/umusic/bgm.mp3\"}}"
                + "}}}</script>";
        Post post = CnMediaParser.parseKuaishouHtml(ref, atlasHtml);
        check(post.type == PostType.GALLERY && post.items.size() == 3, "ks gallery 2+1");
        check("https://p1.a.yximgs.com/upic/1.jpg".equals(post.items.get(0).candidates.get(0)), "ks cdn resolved");

        // Foreign-only CDN yields no usable images
        String foreignCdn = atlasHtml.replace("p1.a.yximgs.com", "evil.example.org");
        checkThrows(Code.NO_MEDIA, () -> CnMediaParser.parseKuaishouHtml(ref, foreignCdn), "ks foreign cdn blocked");

        // Multiple conflicting photoIds rejected
        String conflictHtml = "<script>window.INIT_STATE = {"
                + "\"a\":{\"photo\":{\"photoId\":\"3xDemoKsPhoto02\",\"photoType\":\"VIDEO\",\"photoUrl\":\"https://alimov2.a.yximgs.com/1.mp4\"}},"
                + "\"b\":{\"photo\":{\"photoId\":\"otherId\",\"photoType\":\"VIDEO\",\"photoUrl\":\"https://alimov2.a.yximgs.com/2.mp4\"}}"
                + "}</script>";
        checkThrows(Code.CONFLICT, () -> CnMediaParser.parseKuaishouHtml(ref, conflictHtml), "ks multi id conflict");

        // HLS-only video refused with UNSUPPORTED_STREAM
        String hlsHtml = "<script>window.INIT_STATE = {\"a\":{\"photo\":{"
                + "\"photoId\":\"3xDemoKsPhoto02\",\"photoType\":\"VIDEO\","
                + "\"photoUrl\":\"https://alimov2.a.yximgs.com/live/stream.m3u8?k=1\"}}}</script>";
        checkThrows(Code.UNSUPPORTED_STREAM, () -> CnMediaParser.parseKuaishouHtml(ref, hlsHtml), "ks hls rejected");

        // Valid video accepted
        String videoHtml = "<script>window.INIT_STATE = {\"a\":{\"photo\":{"
                + "\"photoId\":\"3xDemoKsPhoto02\",\"photoType\":\"VIDEO\",\"caption\":\"快手视频\",\"duration\":8000,"
                + "\"mainMvUrls\":[{\"url\":\"https://alimov2.a.yximgs.com/ok.mp4\"}]}}}</script>";
        Post vp = CnMediaParser.parseKuaishouHtml(ref, videoHtml);
        check(vp.type == PostType.VIDEO && vp.items.size() == 1, "ks video ok");
    }

    private static void testShortLinkExpansion() throws Exception {
        PostRef shortRef = CnMediaParser.recognize("https://v.douyin.com/AbCd123/");
        Transport tx = (url, headers, cancel) -> {
            if (url.contains("v.douyin.com")) {
                return fakeResp(302, new byte[0], headersOf("Location", "https://www.douyin.com/video/7123456789012345678"));
            }
            return fakeResp(404, new byte[0], "text/html");
        };
        PostRef expanded = CnMediaParser.expandShortLink(shortRef, tx, () -> false);
        check(!expanded.isShort && "7123456789012345678".equals(expanded.postId), "short link expanded");

        Transport evilTx = (url, headers, cancel) ->
                fakeResp(302, new byte[0], headersOf("Location", "https://evil.example.org/video/123"));
        checkThrows(Code.BLOCKED_HOST, () -> CnMediaParser.expandShortLink(shortRef, evilTx, () -> false), "short evil redirect blocked");
    }

    private static void testDownloadAndRecovery() throws Exception {
        File dir = Files.createTempDirectory("cn-media-test-").toFile();
        try {
            // 1. Reject HTTP 200 HTML error page
            DownloadEntry htmlEntry = new DownloadEntry("t_html", Site.DOUYIN, "1", "m1", "image.1.m1",
                    1, MediaKind.IMAGE, "test 图片1.jpg", "image/", "https://www.douyin.com/",
                    Collections.singletonList("https://p3.douyinpic.com/e1.jpg"));
            Transport htmlTx = (u, h, c) -> fakeResp(200, "<html>error page</html>".getBytes(StandardCharsets.UTF_8), "image/jpeg");
            checkThrows(Code.MEDIA_TYPE, () -> CnMediaDownloader.downloadOne(htmlEntry, htmlEntry.candidates, dir, htmlTx, null, () -> false), "reject 200 html");

            // 2. Failover from 404 first candidate to valid second candidate
            byte[] jpeg = fakeJpeg(64);
            DownloadEntry failoverEntry = new DownloadEntry("t_fo", Site.XIAOHONGSHU, "2", "m2", "image.1.m2",
                    1, MediaKind.IMAGE, "failover 图片1.jpg", "image/", "https://www.xiaohongshu.com/",
                    Arrays.asList("https://sns-webpic-qc.xhscdn.com/bad.jpg", "https://sns-webpic-qc.xhscdn.com/good.jpg"));
            Transport foTx = (u, h, c) -> u.contains("bad.jpg")
                    ? fakeResp(404, new byte[0], "text/html")
                    : fakeResp(200, jpeg, "image/jpeg");
            File foFile = CnMediaDownloader.downloadOne(failoverEntry, failoverEntry.candidates, dir, foTx, null, () -> false);
            check(foFile.isFile() && foFile.length() == jpeg.length, "failover succeeded");

            // 3. 429 Retry-After surfaced
            Transport rlTx = (u, h, c) -> fakeResp(429, new byte[0], headersOf("Retry-After", "45"));
            try {
                CnMediaDownloader.downloadOne(htmlEntry, htmlEntry.candidates, dir, rlTx, null, () -> false);
                throw new AssertionError("expected 429");
            } catch (CnMediaError e) {
                check(e.code == Code.RATE_LIMITED && e.retryAfterSec == 45, "429 retry-after parsed");
            }

            // 4. Range resume with matching ETag & start
            byte[] mp4 = fakeMp4(100);
            File part = new File(dir, ".t_rng.part");
            File meta = new File(dir, ".t_rng.etag");
            String url = "https://v3.douyinvod.com/r.mp4";
            try (FileOutputStream fos = new FileOutputStream(part)) { fos.write(mp4, 0, 40); }
            try (FileOutputStream fos = new FileOutputStream(meta)) {
                fos.write((CnMediaModels.digest16(url) + "|\"etag-v1\"").getBytes(StandardCharsets.UTF_8));
            }
            DownloadEntry rngEntry = new DownloadEntry("t_rng", Site.DOUYIN, "3", "m3", "video.1.m3",
                    1, MediaKind.VIDEO, "rng.mp4", "video/", "https://www.douyin.com/",
                    Collections.singletonList(url));
            Transport rngTx = (u, h, c) -> {
                check("bytes=40-".equals(h.get("Range")), "range header sent");
                byte[] tail = Arrays.copyOfRange(mp4, 40, mp4.length);
                return fakeResp(206, tail, headersOf(
                        "Content-Type", "video/mp4",
                        "Content-Range", "bytes 40-" + (mp4.length - 1) + "/" + mp4.length));
            };
            File rngFile = CnMediaDownloader.downloadOne(rngEntry, rngEntry.candidates, dir, rngTx, null, () -> false);
            check(rngFile.length() == mp4.length, "range resumed cleanly");

            // 5. Range mismatch refused (never splice!)
            File part2 = new File(dir, ".t_bad.part");
            File meta2 = new File(dir, ".t_bad.etag");
            try (FileOutputStream fos = new FileOutputStream(part2)) { fos.write(mp4, 0, 40); }
            try (FileOutputStream fos = new FileOutputStream(meta2)) {
                fos.write((CnMediaModels.digest16(url) + "|\"etag-v1\"").getBytes(StandardCharsets.UTF_8));
            }
            DownloadEntry badRng = new DownloadEntry("t_bad", Site.DOUYIN, "4", "m4", "video.1.m4",
                    1, MediaKind.VIDEO, "badrng.mp4", "video/", "https://www.douyin.com/",
                    Collections.singletonList(url));
            Transport badRngTx = (u, h, c) -> fakeResp(206, Arrays.copyOfRange(mp4, 20, mp4.length),
                    headersOf("Content-Type", "video/mp4", "Content-Range", "bytes 20-" + (mp4.length - 1) + "/" + mp4.length));
            checkThrows(Code.RANGE_MISMATCH, () -> CnMediaDownloader.downloadOne(badRng, badRng.candidates, dir, badRngTx, null, () -> false), "range mismatch refused");

            // 6. Partial gallery failure + retry only failed item + 403 single refresh
            File galDir = new File(dir, "gal");
            PostRef gRef = new PostRef(Site.DOUYIN, false, "777", "https://www.douyin.com/note/777",
                    "https://www.douyin.com/note/777", PostType.GALLERY, null);
            List<MediaItem> items = Arrays.asList(
                    new MediaItem("s1", 1, MediaKind.IMAGE, "图片 1", 0, 0, "", "image/jpeg", Collections.singletonList("https://p3.douyinpic.com/1.jpg")),
                    new MediaItem("s2", 2, MediaKind.IMAGE, "图片 2", 0, 0, "", "image/jpeg", Collections.singletonList("https://p3.douyinpic.com/2.jpg")),
                    new MediaItem("s3", 3, MediaKind.IMAGE, "图片 3", 0, 0, "", "image/jpeg", Collections.singletonList("https://p3.douyinpic.com/3.jpg"))
            );
            Post gPost = new Post(gRef, "合集", "作者", "", 0, PostType.GALLERY, items, "");
            DownloadPlan gPlan = CnMediaParser.plan(gPost, new LinkedHashSet<>(Arrays.asList("image.1.s1", "image.2.s2", "image.3.s3")), 0);
            AtomicInteger failTwo = new AtomicInteger(1);
            Transport gTx = (u, h, c) -> {
                if (u.endsWith("/2.jpg") && failTwo.get() > 0) return fakeResp(403, new byte[0], "text/html");
                return fakeResp(200, jpeg, "image/jpeg");
            };
            CnMediaDownloader.BatchSummary first = CnMediaDownloader.downloadAll(gPlan, galDir, gTx, null, null, () -> false);
            check(first.succeeded == 2 && first.failed == 1 && first.skipped == 0, "partial failure 2 ok 1 fail");
            failTwo.set(0);
            CnMediaDownloader.BatchSummary second = CnMediaDownloader.downloadAll(gPlan, galDir, gTx, null, null, () -> false);
            check(second.succeeded == 1 && second.failed == 0 && second.skipped == 2, "retry skipped 2 downloaded 1");
        } finally {
            deleteRecursive(dir);
        }
    }

    private static void testFilenameAndSecurity() {
        String longTitle = String.join("", Collections.nCopies(60, "长标题测试/\\:*?\"<>|"));
        String fn = CnMediaGuard.safeFileName(longTitle, MediaKind.IMAGE, 5, "image/jpeg");
        check(fn.endsWith(" 图片5.jpg"), "truncated filename keeps ordinal: " + fn);
        check(fn.length() <= 120, "filename bounded");
        check(fn.getBytes(StandardCharsets.UTF_8).length <= 180, "filename utf8 bounded (<=180B) to prevent ext4 truncation");
        check(CnMediaGuard.isBlockedHostLiteral("127.0.0.1"), "loopback blocked");
        check(CnMediaGuard.isBlockedHostLiteral("192.168.1.1"), "lan blocked");
        check(CnMediaGuard.isBlockedHostLiteral("localhost"), "localhost blocked");
        check(!CnMediaGuard.isAllowedMediaHost(Site.XIAOHONGSHU, "xhscdn.com.evil.org"), "pseudo cdn blocked");
        check(CnMediaGuard.isAllowedMediaHost(Site.DOUYIN, "v5-default.365yg.com"), "dy 365yg allowed");
        check(!CnMediaGuard.isAllowedMediaHost(Site.DOUYIN, "365yg.com.evil.org"), "dy pseudo 365yg blocked");
        check(!CnMediaGuard.isAllowedMediaHost(Site.DOUYIN, "not365yg.com"), "dy suffix 365yg blocked");
        check(Sources.trustedCnCdn(java.net.URI.create("https://v5-se-ex-mc-default.365yg.com/live.mp4"),
                "https://www.douyin.com/"), "TransferService trustedCnCdn allows 365yg for douyin");
        check(!Sources.trustedCnCdn(java.net.URI.create("https://v5-default.365yg.com/live.mp4"),
                "https://www.xiaohongshu.com/"), "TransferService blocks cross-site 365yg referer");
        check(!Sources.trustedCnCdn(java.net.URI.create("https://365yg.com.evil.org/live.mp4"),
                "https://www.douyin.com/"), "TransferService blocks pseudo 365yg");
    }

    private static void deleteRecursive(File f) {
        if (f.isDirectory()) {
            File[] children = f.listFiles();
            if (children != null) for (File c : children) deleteRecursive(c);
        }
        f.delete();
    }
}
