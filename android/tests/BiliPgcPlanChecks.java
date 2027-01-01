package app.link.mobile;

import org.json.JSONObject;

public final class BiliPgcPlanChecks {
    private static int passed = 0;

    private static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError("FAILED: " + label);
        passed++;
    }

    public static void main(String[] args) throws Exception {
        String url = PublicMedia.pgcRequestUrl(12345L, 67890L, "BV1xx411c7mD", 80);
        check(url.contains("ep_id=12345") && url.contains("cid=67890")
                && url.contains("bvid=BV1xx411c7mD") && url.contains("qn=80")
                && url.contains("fnver=0") && url.contains("fnval=144") && url.contains("fourk=1"),
                "requestUrl carries ep/cid/bvid/qn/fnver/fnval/fourk");
        String urlAuto = PublicMedia.pgcRequestUrl(12345L, 67890L, "BV1xx411c7mD", 0);
        check(urlAuto.contains("qn=120") && urlAuto.contains("fnver=0")
                && urlAuto.contains("fnval=144") && urlAuto.contains("fourk=1"),
                "requestUrl auto defaults to qn=120 with 4K dash flags");
        String url4k = PublicMedia.pgcRequestUrl(12345L, 67890L, "BV1xx411c7mD", 120);
        check(url4k.contains("qn=120") && url4k.contains("fnval=144") && url4k.contains("fourk=1"),
                "requestUrl carries qn=120");
        check("https://www.bilibili.com/bangumi/play/ep12345".equals(PublicMedia.pgcReferer(12345L)),
                "referer is bangumi play url");

        JSONObject videoInfo = new JSONObject()
                .put("quality", 64)
                .put("accept_quality", new org.json.JSONArray("[64,32]"))
                .put("dash", new JSONObject()
                        .put("video", new org.json.JSONArray()
                                .put(new JSONObject().put("id", 64).put("codecs", "avc1.640028")
                                        .put("baseUrl", "https://upos-sz-mirror.cos.bilivideo.com/v.m4s")))
                        .put("audio", new org.json.JSONArray()
                                .put(new JSONObject().put("id", 30280).put("codecs", "mp4a.40.2")
                                        .put("bandwidth", 192000)
                                        .put("baseUrl", "https://upos-sz-mirror.cos.bilivideo.com/a.m4s"))));
        JSONObject playInfo1 = new JSONObject().put("video_info", videoInfo).put("play_video_type", "whole");
        JSONObject shape1 = new JSONObject().put("code", 0).put("result", playInfo1);
        PublicMedia.Stream s1 = new PublicMedia.Stream(PublicMedia.pgcVideoInfo(shape1), 64);
        check(s1.quality == 64 && s1.audio != null, "shape 1 result.video_info parsed as DASH stream");

        JSONObject shape2 = new JSONObject().put("code", 0).put("raw", new JSONObject()
                .put("data", new JSONObject().put("video_info", videoInfo)));
        check(PublicMedia.pgcVideoInfo(shape2).optJSONObject("dash") != null,
                "shape 2 raw.data.video_info accepted");

        JSONObject shape3 = new JSONObject().put("data", new JSONObject().put("code", 0)
                .put("result", new JSONObject().put("video_info", videoInfo)));
        check(PublicMedia.pgcVideoInfo(shape3).optJSONObject("dash") != null,
                "shape 3 data.result.video_info accepted");

        expectProblem("试看", new JSONObject().put("code", 0).put("result", new JSONObject()
                .put("video_info", videoInfo)
                .put("play_check", new JSONObject().put("play_detail", "PLAY_PREVIEW"))));
        expectProblem("试看", new JSONObject().put("code", 0).put("result", new JSONObject()
                .put("video_info", videoInfo).put("play_video_type", "preview")));
        expectProblem("大会员", new JSONObject("{\"code\":-10403,\"message\":\"会员\"}"));
        expectProblem("地区", new JSONObject().put("code", 0).put("result", new JSONObject()
                .put("plugins", new org.json.JSONArray().put(new JSONObject()
                        .put("name", "AreaLimitPanel")
                        .put("config", new JSONObject().put("is_block", true))))
                .put("video_info", videoInfo)));
        expectProblem("大会员", new JSONObject().put("code", 0).put("raw", new JSONObject()
                .put("code", -10403).put("message", "会员")));
        expectProblem("地区", new JSONObject().put("code", 0).put("result", new JSONObject()
                .put("plugins", new org.json.JSONArray().put(new JSONObject()
                        .put("name", "AreaLimitPanel")
                        .put("config", new JSONObject().put("is_block", true))))
                .put("video_info", new JSONObject().put("quality", 64).put("dash", new JSONObject()
                        .put("video", new org.json.JSONArray().put(new JSONObject().put("id", 64)))))));
        expectProblem("音画轨道", new JSONObject("{\"code\":0,\"result\":{\"video_info\":{}}}"));

        expectProblem("大会员", new JSONObject().put("code", 0).put("raw", new JSONObject()
                .put("code", -10403).put("data", playInfo1)));
        expectProblem("访问权限", new JSONObject().put("code", -403).put("result", playInfo1));
        expectProblem("试看", new JSONObject().put("result", new JSONObject().put("video_info",
                new JSONObject(videoInfo.toString()).put("is_preview", 1))));
        RecoveryPlan rp = RecoveryPlan.pgc(12345L, 64, true);
        RecoveryPlan roundTrip = RecoveryPlan.read(rp.encode(), false, false);
        check(roundTrip.kind == RecoveryPlan.Kind.PGC && roundTrip.epId == 12345L
                && roundTrip.quality == 64 && roundTrip.separateAudio
                && roundTrip.accepts(64, true) && !roundTrip.accepts(32, true)
                && roundTrip.matchesRequest(
                        DirectBatch.Item.id(rp.identity()), false, false, true),
                "PGC RecoveryPlan encode/read round-trip and identity");
        check(RecoveryPlan.read("1:PGC:12345:64:bad", false, false).kind
                        == RecoveryPlan.Kind.UNKNOWN, "malformed PGC plan rejected");

        JSONObject videoInfo4k = new JSONObject()
                .put("quality", 120)
                .put("dash", new JSONObject()
                        .put("duration", 100)
                        .put("video", new org.json.JSONArray()
                                .put(new JSONObject().put("id", 120).put("codecs", "hev1.1.6.L150.90")
                                        .put("bandwidth", 8000000)
                                        .put("baseUrl", "https://upos-sz-mirror.cos.bilivideo.com/4k.m4s"))
                                .put(new JSONObject().put("id", 80).put("codecs", "avc1.640028")
                                        .put("bandwidth", 2500000)
                                        .put("baseUrl", "https://upos-sz-mirror.cos.bilivideo.com/1080.m4s")))
                        .put("audio", new org.json.JSONArray()
                                .put(new JSONObject().put("id", 30280).put("codecs", "mp4a.40.2")
                                        .put("bandwidth", 192000)
                                        .put("baseUrl", "https://upos-sz-mirror.cos.bilivideo.com/a.m4s"))));
        JSONObject shape4k = new JSONObject().put("code", 0).put("result",
                new JSONObject().put("video_info", videoInfo4k).put("play_video_type", "whole"));
        PublicMedia.Stream s4k = new PublicMedia.Stream(PublicMedia.pgcVideoInfo(shape4k), 0);
        check(s4k.quality == 120 && s4k.url.endsWith("/4k.m4s") && "超清 4K".equals(s4k.choices.get(120))
                && s4k.size == -1L && "H.265".equals(s4k.videoCodec),
                "PGC 4K HEVC auto-selected with fallback label and codec metadata");
        PublicMedia.Stream s4kSwitched = s4k.switchQuality(80, s4k.fetchedAtMs + 1000L);
        check(s4kSwitched != null && s4kSwitched != s4k && s4kSwitched.quality == 80
                && "H.264".equals(s4kSwitched.videoCodec) && s4kSwitched.size == -1L,
                "PGC DASH instant switchQuality returns immutable H.264 stream");
        RecoveryPlan rp4k = RecoveryPlan.pgc(12345L, 120, true);
        RecoveryPlan rp4kRoundTrip = RecoveryPlan.read(rp4k.encode(), false, false);
        check(rp4kRoundTrip.kind == RecoveryPlan.Kind.PGC && rp4kRoundTrip.epId == 12345L
                && rp4kRoundTrip.quality == 120 && rp4kRoundTrip.separateAudio,
                "PGC 4K RecoveryPlan encode/read round-trip");

        System.out.println("PASS " + passed + " BiliPgcPlanChecks");
    }

    private static void expectProblem(String part, JSONObject root) {
        try {
            PublicMedia.pgcVideoInfo(root);
        } catch (PublicMedia.Problem e) {
            check(e.getMessage() != null && e.getMessage().contains(part),
                    "problem message contains " + part + ": " + e.getMessage());
            return;
        } catch (Exception other) {
            throw new AssertionError("unexpected exception " + other.getClass().getName(), other);
        }
        throw new AssertionError("expected Problem containing " + part);
    }
}
