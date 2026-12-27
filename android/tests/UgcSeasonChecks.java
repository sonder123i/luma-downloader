package app.link.mobile;

import java.util.*;
import org.json.JSONArray;
import org.json.JSONObject;

/** Offline checks for cross-BV ugc_season expansion and per-part BV identity. */
public final class UgcSeasonChecks {
    private static int passed;
    private static void check(boolean ok, String msg) {
        if (!ok) throw new AssertionError("UgcSeasonChecks: " + msg);
        passed++;
    }
    interface Trial { void run() throws Exception; }
    private static JSONObject dataWithSeasonForMulti(JSONObject multiPage) { return multiPage; }

    private static void reject(Trial t, String msg) throws Exception {
        try { t.run(); } catch (PublicMedia.Problem | IllegalArgumentException expected) { passed++; return; }
        throw new AssertionError("expected rejection: " + msg);
    }

    public static void main(String[] args) throws Exception {
        JSONObject data = new JSONObject("{bvid:'BV1qm756EEyH',aid:100,title:'LNN',duration:57,owner:{name:'UP'},"
            + "pages:[{page:1,cid:111,duration:57,part:'p1'}]}");
        JSONObject us = new JSONObject("{id:8509319,title:'学习经验',sections:[{episodes:["
            + "{cid:111,bvid:'BV1qm756EEyH',title:'第1集 主讲',arc:{duration:57}},"
            + "{cid:222,bvid:'BV1QK7h6nEme',title:'第2集 跨BV',arc:{duration:116}},"
            + "{cid:333,bvid:'BV1Fp7P6dEZ4',title:'第3集 跨BV三',arc:{duration:26}},"
            + "{cid:111,bvid:'BV1qm756EEyH',title:'重复cid应跳过',arc:{duration:99}},"
            + "{cid:-5,bvid:'BV1BAD',title:'非法cid跳过'},"
            + "{cid:444,bvid:'bad-bv',title:'非法BV跳过'}"
            + "]}]}");
        data.put("ugc_season", us);
        data.put("pic","https://i0.hdslb.com/home.jpg");
        us.getJSONArray("sections").getJSONObject(0).getJSONArray("episodes")
            .getJSONObject(1).getJSONObject("arc").put("pic","http://i1.hdslb.com/second.png");

        PublicMedia.Video v = new PublicMedia.Video(data, "BV1qm756EEyH", 1);
        check(v.parts.size() == 3, "3 valid unique season episodes kept, got " + v.parts.size());
        check(v.index == 0, "default index matches main BV page cid -> 0");
        check(v.parts.get(0).bvid.equals("BV1qm756EEyH") && v.parts.get(0).number == 1, "ep1 bvid and season number 1");
        check(v.parts.get(1).bvid.equals("BV1QK7h6nEme") && v.parts.get(1).number == 2 && v.parts.get(1).cid == 222L, "ep2 own bvid and season number 2");
        check(v.parts.get(1).durationSec == 116L, "ep2 duration from arc.duration");
        check(v.cover(v.parts.get(0)).equals("https://i0.hdslb.com/home.jpg"),"entry cover");
        check(v.cover(v.parts.get(1)).equals("https://i1.hdslb.com/second.png"),"selected BV cover");
        check(v.cover(v.parts.get(2)).isEmpty(),"missing cover never reuses another BV");
        check(v.parts.get(2).number == 3 && v.parts.get(2).bvid.equals("BV1Fp7P6dEZ4"), "ep3 season number 3");
        check(v.ref(v.parts.get(1)).equals("https://www.bilibili.com/video/BV1QK7h6nEme/?p=1"), "ref uses per-part bvid, got " + v.ref(v.parts.get(1)));
        check(v.parts.get(1).toString().startsWith("P2  "), "display label P2 with title");

        // Range selection and preview labels work on season numbering
        List<Long> allCids = new ArrayList<>();
        List<Integer> numbers = new ArrayList<>();
        for (PublicMedia.Part p : v.parts) { allCids.add(p.cid); numbers.add(p.number); }
        BiliMultiSelect.RangeParse rp = BiliMultiSelect.parseRangeSpec("1,3", new HashSet<>(), allCids, numbers);
        check(rp.ok && rp.cids.equals(Arrays.asList(111L, 333L)), "range 1,3 maps to cids 111 and 333 across different BVs");
        List<String> labels = BiliMultiSelect.previewLabels(new HashSet<>(rp.cids), allCids, numbers);
        check(labels.equals(Arrays.asList("P1", "P3")), "preview labels P1,P3 in canonical season order");

        // RecoveryPlan locate for episode 2: inspecting its own BV (which also expands season) locates by unique cid
        String epBv = v.parts.get(1).bvid;
        RecoveryPlan plan = RecoveryPlan.bili(epBv, v.parts.get(1).cid, 32, true);
        check(plan.bv.equals(epBv) && plan.locate(v.bv.equals(epBv) ? epBv : epBv, allCids) == 1, "locate finds episode 2 by unique cid in season list");
        // And when plan.bv inspected page returns non-expanded single-BV pages for that BV:
        List<Long> ownCids = new ArrayList<>(List.of(222L));
        check(plan.locate(epBv, ownCids) == 0 && plan.locate("BV1qm756EEyH", allCids) == -1, "locate strict on matching bv and unique cid");

        // Explicit ?p=2 keeps single-BV pages (no season expansion surprise)
        JSONObject multiPage = new JSONObject("{bvid:'BV1234567890',aid:23,title:'M',pages:[{page:1,cid:11},{page:2,cid:22}]}");
        multiPage.put("ugc_season", us);
        PublicMedia.Video explicitP2 = new PublicMedia.Video(multiPage, "BV1234567890", 2);
        check(explicitP2.parts.size() == 2 && explicitP2.index == 1 && explicitP2.parts.get(1).bvid.equals("BV1234567890"),
            "explicit page=2 keeps normal pages with default bvid");
        check(explicitP2.ref(explicitP2.parts.get(1)).endsWith("/?p=2"), "normal part ref ends with /?p=2");

        // R1-04/R3-06: multi-page BV must not lose P2..Pn on default page=1 either; recovery raw pages locate P2.
        PublicMedia.Video defaultPage1Multi = new PublicMedia.Video(multiPage, "BV1234567890", 1);
        check(defaultPage1Multi.parts.size() == 2 && defaultPage1Multi.parts.get(1).cid == 22L,
            "multi-page BV default page=1 never clobbered by ugc_season");
        PublicMedia.Video recoveryRaw = new PublicMedia.Video(multiPage, "BV1234567890", 1, false);
        check(recoveryRaw.parts.size() == 2 && recoveryRaw.parts.get(1).cid == 22L && recoveryRaw.bv.equals("BV1234567890"),
            "expandSeason=false gives raw BV pages for recovery locate of P2");

        // Single-page BV whose current cid is absent from ugc_season must not default to another BV's episode.
        JSONObject seasonMissingMain = new JSONObject("{bvid:'BV1234567890',aid:23,title:'Solo',pages:[{page:1,cid:81}]}");
        seasonMissingMain.put("ugc_season", new JSONObject("{sections:[{episodes:["
            + "{cid:901,bvid:'BV1QK7h6nEme',title:'other1'},"
            + "{cid:902,bvid:'BV1Fp7P6dEZ4',title:'other2'}]}]}"));
        PublicMedia.Video missingMain = new PublicMedia.Video(seasonMissingMain, "BV1234567890", 1);
        check(missingMain.parts.size() == 1 && missingMain.parts.get(0).bvid.equals("BV1234567890") && missingMain.index == 0,
            "season missing current cid never defaults index to other BV episode");

        // R1-07/R3-07: pure DASH audio recovery never returns durl single stream lacking separate audio.
        JSONObject mixedPlay = new JSONObject("{quality:64,format:'mp4',durl:[{url:'https://upos-sz-mirror.bilivideo.com/s.mp4?sign=1',size:625000}],"
            + "dash:{video:[{id:16,codecs:'avc1.64001f',baseUrl:'https://upos-sz-mirror.bilivideo.com/v16.m4s?sign=1'}],"
            + "audio:[{id:30216,bandwidth:128000,codecs:'mp4a.40.2',baseUrl:'https://upos-sz-mirror.bilivideo.com/a.m4s?sign=1'}]}}");
        PublicMedia.Stream dashAudioOnly = PublicMedia.fromDashOnly(mixedPlay);
        check(dashAudioOnly.audio != null && dashAudioOnly.url.contains("v16.m4s"), "dashOnly audio recovery keeps separate AAC track even with durl present");

        // Single-episode season (<2 valid eps) does not replace normal parts
        JSONObject singleSeason = new JSONObject("{bvid:'BV1234567890',aid:23,title:'S',pages:[{page:1,cid:81}]}");
        singleSeason.put("ugc_season", new JSONObject("{sections:[{episodes:[{cid:81,bvid:'BV1234567890',title:'only'}]}]}"));
        check(new PublicMedia.Video(singleSeason, "BV1234567890", 1).parts.size() == 1, "single episode ugc_season falls back to pages");

        // Malformed sections never crash Video construction
        JSONObject broken = new JSONObject("{bvid:'BV1234567890',aid:23,title:'B',pages:[{page:1,cid:81}]}");
        broken.put("ugc_season", new JSONObject("{sections:'not-array'}"));
        check(new PublicMedia.Video(broken, "BV1234567890", 1).parts.size() == 1, "malformed ugc_season sections safely ignored");

        reject(() -> new PublicMedia.Part(new JSONObject("{page:1,cid:1,bvid:'evil'}"), "BV1234567890"), "invalid explicit part bvid rejected");

        // BILI_AUDIO recovery plan: distinct identity from video plan, strict roundtrip and matching
        RecoveryPlan ap = RecoveryPlan.biliAudio("BV1QK7h6nEme", 39393626662L);
        check(ap.kind == RecoveryPlan.Kind.BILI_AUDIO && ap.identity().equals("bili_audio:BV1QK7h6nEme:39393626662"), "biliAudio identity format");
        check(ap.encode().equals("1:BILI_AUDIO:BV1QK7h6nEme:39393626662"), "biliAudio encode format");
        RecoveryPlan back = RecoveryPlan.read(ap.encode(), false, false);
        check(back.kind == RecoveryPlan.Kind.BILI_AUDIO && back.identity().equals(ap.identity()), "biliAudio roundtrip");
        check(!ap.identity().equals(plan.identity()), "biliAudio identity differs from video plan identity");
        String aid = DirectBatch.Item.id(ap.identity());
        check(ap.matchesRequest(aid, false, false, false) && !ap.matchesRequest(aid, false, false, true) && !ap.matchesRequest("0".repeat(64), false, false, false),
            "matchesRequest strict on no-audio flag and sha256 id");
        check(ap.locate("BV1QK7h6nEme", List.of(39393626662L)) == 0 && ap.locate("BV1QK7h6nEme", List.of(1L, 1L)) == -1, "biliAudio locate uses unique cid and matching bv");
        check(!ap.hint(true).isEmpty(), "biliAudio hint non-empty");
        reject(() -> RecoveryPlan.simple(RecoveryPlan.Kind.BILI_AUDIO), "simple(BILI_AUDIO) rejected");
        check(RecoveryPlan.read("1:BILI_AUDIO", false, false).kind == RecoveryPlan.Kind.UNKNOWN
            && RecoveryPlan.read("1:BILI_AUDIO:bad:5", false, false).kind == RecoveryPlan.Kind.UNKNOWN
            && RecoveryPlan.read("1:BILI_AUDIO:BV1QK7h6nEme:-3", false, false).kind == RecoveryPlan.Kind.UNKNOWN, "malformed BILI_AUDIO strings decode as UNKNOWN");

        System.out.println("PASS " + passed + " UgcSeasonChecks");
    }
}
