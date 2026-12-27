package app.link.mobile;

import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

/** Offline pure-JVM checks for {@link BiliOpusParser}. No network is used. */
public final class BiliOpusParserChecks {
    private static int passed = 0;

    private interface Handler {
        String get(String url, String referer) throws IOException;
    }

    private static final class FakeTransport implements BiliOpusParser.Transport {
        final Handler handler;
        final List<String> urls = new ArrayList<>();

        FakeTransport(Handler handler) { this.handler = handler; }

        @Override
        public String get(String url, String referer) throws IOException {
            urls.add(url);
            return handler.get(url, referer);
        }
    }

    public static void main(String[] args) throws Exception {
        testParseTarget();
        testHtmlInitialStateNewModules();
        testLegacyModulesMapAndLive();
        testApiFallbackAndIdMismatch();
        testHostAndAtRules();
        testNoMediaAndVideoDynamicAndLimit();
        System.out.println("PASS " + passed + " BiliOpusParserChecks");
    }

    private static void check(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
        passed++;
    }

    private interface Body {
        void run() throws Exception;
    }

    private static void expectProblem(final String fragment, final String url,
                                      final Handler handler) throws Exception {
        try {
            BiliOpusParser.resolve(url, new FakeTransport(handler));
        } catch (BiliOpusParser.Problem problem) {
            String message = problem.getMessage() == null ? "" : problem.getMessage();
            check(message.contains(fragment),
                    "expected '" + fragment + "' but got '" + message + "'");
            return;
        }
        throw new AssertionError("expected Problem containing: " + fragment);
    }

    private static String pageHtml(String detailJson) {
        return "<!DOCTYPE html><html><head><script>window.__INITIAL_STATE__ = "
                + "{\"bili_ticket\":\"abc\",\"detail\":" + detailJson
                + ",\"referer\":\"x\\\"}y\"};</script></head><body></body></html>";
    }

    private static void testParseTarget() {
        BiliOpusParser.Target opus = BiliOpusParser.parseTarget("https://www.bilibili.com/opus/1234567890");
        check(opus != null && "opus".equals(opus.kind) && "1234567890".equals(opus.postId)
                && opus.canonicalUrl.equals("https://www.bilibili.com/opus/1234567890"),
                "opus URL parse");
        BiliOpusParser.Target dyn = BiliOpusParser.parseTarget("http://m.bilibili.com/dynamic/987/");
        check(dyn != null && "opus".equals(dyn.kind) && "987".equals(dyn.postId), "dynamic URL parse");
        BiliOpusParser.Target tUrl = BiliOpusParser.parseTarget("https://t.bilibili.com/555");
        check(tUrl != null && "opus".equals(tUrl.kind) && "555".equals(tUrl.postId), "t.bilibili URL parse");
        BiliOpusParser.Target cv = BiliOpusParser.parseTarget("https://www.bilibili.com/read/cv12345/");
        check(cv != null && "cv".equals(cv.kind) && "cv12345".equals(cv.postId), "cv URL parse");
        BiliOpusParser.Target mobileCv = BiliOpusParser.parseTarget(
                "https://www.bilibili.com/read/mobile/54321");
        check(mobileCv != null && "cv".equals(mobileCv.kind) && "cv54321".equals(mobileCv.postId),
                "read/mobile URL parse");

        String[] bad = {
                "https://evil.bilibili.com/opus/123",
                "https://bilibili.com.evil.org/opus/123",
                "https://www.bilibili.com:8443/opus/123",
                "https://u:p@www.bilibili.com/opus/123",
                "ftp://www.bilibili.com/opus/123",
                "https://www.bilibili.com/opus/",
                "https://www.bilibili.com/video/BV1xx411c7mD",
                "javascript:alert(1)"
        };
        for (String u : bad) {
            check(BiliOpusParser.parseTarget(u) == null, "rejected opus target: " + u);
        }
    }

    private static void testHtmlInitialStateNewModules() throws Exception {
        String detail = "{"
                + "\"modules\":["
                + "  {\"module_author\":{\"name\":\"画师小明\"}},"
                + "{\"module_title\": {\"text\": \"  } 干扰 { 作品标题 \\\"尾\\\" \\\\ 完}\"}},"
                + "  {\"module_top\":{\"display\":{\"opus\":{\"pics\":["
                + "     {\"url\":\"//i0.hdslb.com/bfs/new_dyn/abc123.jpg@960w_960h.webp\",\"width\":960,\"height\":640,\"live_url\":\"//i0.hdslb.com/bfs/live/abc.mp4\"}"
                + "  ]}}}},"
                + "  {\"module_content\":{\"paragraphs\":["
                + "     {\"pic\":{\"pics\":[{\"src\":\"http://i1.hdslb.com/bfs/new_dyn/def456.png@480w.webp\"},{\"url\":\"https://i0.hdslb.com/bfs/new_dyn/abc123.jpg\"}]}}"
                + "  ]}}"
                + "],"
                + "\"basic\":{\"title\":\"兜底标题 - 哔哩哔哩\"}"
                + "}";
        final String html = pageHtml(detail);
        BiliOpusParser.Gallery gallery = BiliOpusParser.resolve("https://www.bilibili.com/opus/7788",
                new FakeTransport(new Handler() {
                    @Override public String get(String url, String referer) {
                        check(url.equals("https://www.bilibili.com/opus/7788"), "HTML canonical URL fetched");
                        return html;
                    }
                }));
        check("画师小明".equals(gallery.author), "author from module_author");
        check(gallery.title.contains("作品标题"), "title from module_title with brace decoys intact");
        check(gallery.items.size() == 2 && gallery.skippedCount == 1,
                "gallery dedups same image identity across hosts and keeps live URL");
        BiliOpusParser.ImgItem first = gallery.items.get(0);
        check(first.url.equals("https://i0.hdslb.com/bfs/new_dyn/abc123.jpg"),
                "@ processing suffix stripped after extension");
        check(!first.liveUrl.isEmpty(), "live photo URL preserved");
        check(first.candidates.size() >= 2 && first.candidates.contains(first.url),
                "candidates list includes primary URL");
        check(gallery.items.get(1).url.equals("https://i1.hdslb.com/bfs/new_dyn/def456.png"),
                "http image URL upgraded to https and suffix stripped");
    }

    private static void testLegacyModulesMapAndLive() throws Exception {
        String detail = "{"
                + "\"modules\":{"
                + "  \"module_author\":{\"name\":\"动态作者\"},"
                + "  \"module_dynamic\":{"
                + "     \"desc\":{\"text\":\"旧版动态正文\"},"
                + "     \"major\":{\"draw\":{\"items\":["
                + "        {\"src\":\"//i2.hdslb.com/bfs/album/pic1.jpeg@336w.webp\",\"src_live\":\"\",\"live_src\":\"https://cn-gotcha.bilivideo.com/live-bvc/test.m4s\"},"
                + "        {\"src\":\"https://i1.hdslb.com/bfs/album/pic2.webp\"}"
                + "     ]}}"
                + "  }"
                + "}}";
        final String html = pageHtml(detail);
        BiliOpusParser.Gallery gallery = BiliOpusParser.resolve("https://t.bilibili.com/6666",
                new FakeTransport(new Handler() {
                    @Override public String get(String url, String referer) {
                        return html;
                    }
                }));
        check("动态作者".equals(gallery.author) && gallery.title.equals("旧版动态正文"),
                "legacy module_author and desc text");
        check(gallery.items.size() == 2, "legacy draw.items extracted");
        check(gallery.items.get(0).liveUrl.contains("bilivideo.com"),
                "live_src accepted on bilivideo domain");
        boolean hasI0Mirror = false;
        for (String candidate : gallery.items.get(0).candidates) {
            if (candidate.startsWith("https://i0.hdslb.com/bfs/album/pic1.jpeg")) hasI0Mirror = true;
        }
        check(hasI0Mirror, "i2 host includes i0.hdslb.com mirror candidate");
    }

    private static void testApiFallbackAndIdMismatch() throws Exception {
        final String apiJson = "{\"code\":0,\"data\":{\"item\":{\"id_str\":\"1001\","
                + "\"modules\":[{\"module_title\":{\"text\":\"API标题\"},\"module_author\":{\"name\":\"API作者\"}},"
                + "{\"module_content\":{\"paragraphs\":[{\"pic\":{\"pics\":[{\"url\":\"https://i0.hdslb.com/bfs/new_dyn/api.webp\"}]}}]}}]}}}";
        FakeTransport tx = new FakeTransport(new Handler() {
            @Override public String get(String url, String referer) throws IOException {
                if (url.startsWith("https://www.bilibili.com/opus/")) return "<html>风控验证壳</html>";
                check(url.equals("https://api.bilibili.com/x/polymer/web-dynamic/v1/opus/detail?id=1001"),
                        "falls back to opus/detail API with id");
                return apiJson;
            }
        });
        BiliOpusParser.Gallery gallery = BiliOpusParser.resolve("https://www.bilibili.com/opus/1001", tx);
        check("API标题".equals(gallery.title) && "API作者".equals(gallery.author)
                && gallery.items.size() == 1, "API fallback returns gallery");
        check(tx.urls.size() == 2, "fallback stops after first successful API");

        FakeTransport secondFallback = new FakeTransport(new Handler() {
            @Override public String get(String url, String referer) throws IOException {
                if (url.startsWith("https://www.bilibili.com/opus/")) throw new java.io.IOException("blocked");
                if (url.contains("opus/detail")) return "{\"code\":-352,\"data\":null}";
                return apiJson;
            }
        });
        BiliOpusParser.Gallery second = BiliOpusParser.resolve("https://www.bilibili.com/opus/1001", secondFallback);
        check(second.items.size() == 1 && secondFallback.urls.size() == 3,
                "falls back from opus/detail to detail");

        expectProblem("图文信息与链接不一致", "https://www.bilibili.com/opus/1001", new Handler() {
            @Override public String get(String url, String referer) throws IOException {
                if (url.startsWith("https://www.bilibili.com/opus/")) return "not html state";
                return apiJson.replace("\"id_str\":\"1001\"", "\"id_str\":\"9999\"");
            }
        });

        expectProblem("无法读取", "https://www.bilibili.com/read/cv42/", new Handler() {
            @Override public String get(String url, String referer) {
                check(!url.contains("api.bilibili.com"), "cv failure must not hit opus API");
                throw new RuntimeException("http 412");
            }
        });
    }

    private static void testHostAndAtRules() throws Exception {
        String detail = "{\"modules\":[{\"module_content\":{\"paragraphs\":[{\"pic\":{\"pics\":["
                + "{\"url\":\"https://i0.hdslb.com/bfs/album/user@name.jpg@960w.webp\"},"
                + "{\"url\":\"https://i0.hdslb.com/bfs/album/user@name2.jpg\"},"
                + "{\"url\":\"https://evil-hdslb.com/bfs/album/evil.jpg\"},"
                + "{\"url\":\"https://hdslb.com.evil.net/bfs/album/evil2.jpg\"},"
                + "{\"url\":\"https://i0.hdslb.com/bfs/album/video.mp4\"},"
                + "{\"url\":\"https://i0.hdslb.com/bfs/album/user@name.jpg\"}"
                + "]}}]}}]}";
        final String html = pageHtml(detail);
        BiliOpusParser.Gallery gallery = BiliOpusParser.resolve("https://www.bilibili.com/opus/321",
                new FakeTransport(new Handler() {
                    @Override public String get(String url, String referer) { return html; }
                }));
        check(gallery.items.size() == 2, "only valid hdslb images kept and deduped");
        check(gallery.items.get(0).url.equals("https://i0.hdslb.com/bfs/album/user@name.jpg"),
                "trailing @suffix stripped while filename @ preserved");
        check(gallery.items.get(1).url.equals("https://i0.hdslb.com/bfs/album/user@name2.jpg"),
                "filename without trailing @suffix untouched");
    }

    private static void testNoMediaAndVideoDynamicAndLimit() throws Exception {
        String textOnly = "{\"modules\":[{\"module_dynamic\":{\"desc\":{\"text\":\"只有文字\"}}},{\"module_author\":{\"name\":\"某人\"}}]}";
        expectProblem("没有找到可下载的图片", "https://www.bilibili.com/opus/555",
                new Handler() {
                    @Override public String get(String url, String referer) {
                        return pageHtml(textOnly);
                    }
                });

        String videoDynamic = "{\"modules\":{\"module_author\":{\"name\":\"UP\"},\"module_dynamic\":{"
                + "\"desc\":{\"text\":\"投稿了新视频\"},\"major\":{\"archive\":{\"bvid\":\"BV1xx411c7mD\",\"title\":\"视频\"}}}}}";
        expectProblem("这是一条视频动态（BV1xx411c7mD）", "https://www.bilibili.com/opus/556",
                new Handler() {
                    @Override public String get(String url, String referer) {
                        return pageHtml(videoDynamic);
                    }
                });

        StringBuilder many = new StringBuilder("{\"modules\":[{\"module_content\":{\"paragraphs\":[{\"pic\":{\"pics\":[");
        for (int i = 1; i <= 51; i++) {
            if (i > 1) many.append(',');
            many.append("{\"url\":\"https://i0.hdslb.com/bfs/new_dyn/unique").append(i).append(".jpg\"}");
        }
        many.append("]}}]}}]}");
        expectProblem("超过 50", "https://www.bilibili.com/opus/557", new Handler() {
            @Override public String get(String url, String referer) {
                return pageHtml(many.toString());
            }
        });

        String decoyText = "\"文字 } \\\" \\\\ " + "\\" + "u007d\"";
        String rawState = "{\"detail\":" + textOnly.replace("\"只有文字\"", decoyText) + "}";
        String html = "window.__INITIAL_STATE__ = " + rawState + "; window.__pinia = {};";
        check(BiliOpusParser.extractInitialState(html).equals(rawState),
                "extractInitialState returns exact balanced JSON despite escaped quotes/braces");
        check(BiliOpusParser.extractInitialState("<html>no marker</html>") == null,
                "missing marker returns null");
    }
}
