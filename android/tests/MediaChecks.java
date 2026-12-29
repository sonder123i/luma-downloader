package app.link.mobile;

import java.net.URI;
import org.json.JSONObject;

/** Run with Android's real org.json implementation and deterministic sample responses. */
public class MediaChecks {
    static int passed;
    static void check(boolean value) {
        if (!value) throw new AssertionError("case " + (passed+1));
        passed++;
    }
    interface Trial { void run() throws Exception; }
    static void reject(Trial trial) throws Exception {
        try { trial.run(); }
        catch (PublicMedia.Problem | IllegalArgumentException expected) { passed++; return; }
        throw new AssertionError("expected rejection " + (passed+1));
    }
    public static void main(String[] args) throws Exception {
        String id="BV1234567890";
        JSONObject data=new JSONObject("{bvid:'BV1234567890',aid:23,title:'Lesson',pages:[{page:1,cid:81},{page:2,cid:93}]}");
        PublicMedia.Video video=new PublicMedia.Video(data,id,2);
        video.checkedPages();
        check(video.confirmedPart(null).cid==81);
        check(video.confirmedPart(video.parts.get(1)).cid==93);
        JSONObject changed=new JSONObject(data.toString());
        changed.getJSONArray("pages").getJSONObject(1).put("cid",101);
        reject(()->new PublicMedia.Video(changed,id,1).confirmedPart(video.parts.get(1)));
        changed.getJSONArray("pages").getJSONObject(1).put("cid",81);
        reject(()->new PublicMedia.Video(changed,id,1).checkedPages());
        changed.getJSONArray("pages").getJSONObject(1).put("cid",93).put("bvid","BV0987654321");
        reject(()->new PublicMedia.Video(changed,id,1).checkedPages());
        check(video.index==1 && video.parts.get(1).cid==93);
        check(video.ref(video.parts.get(1)).endsWith("/?p=2"));
        check(new PublicMedia.Video(data,"av23",1).index==0);
        reject(()->new PublicMedia.Video(data,"av42",1));
        reject(()->new PublicMedia.Video(data,"BV0987654321",1));
        reject(()->new PublicMedia.Video(data,id,3));
        data.getJSONArray("pages").getJSONObject(1).put("page",1);
        reject(()->new PublicMedia.Video(data,id,1));
        reject(()->Sources.page(URI.create("https://bilibili.com/?p=2&p=1")));
        reject(()->Sources.page(URI.create("https://bilibili.com/?p=0")));
        check(!Sources.bili(URI.create("https://b23.tv.example.com/demo")));
        for(String okImage : new String[]{
                "https://i0.hdslb.com/bfs/archive/a.jpg",
                "https://i1.hdslb.com/bfs/a.png@480w_480h_1c.webp",
                "https://i2.hdslb.com/a.gif",
                "https://hdslb.com/bfs/x.webp",
                "https://i0.hdslb.com/bfs/note/a.avif",
                "https://i0.hdslb.com/bfs/note/b.bmp@960w.webp"}) {
            check(Sources.trustedBiliImage(URI.create(okImage)));
        }
        for(String badImage : new String[]{
                "https://evil-hdslb.com/a.jpg",
                "https://i0.hdslb.com.evil.org/a.jpg",
                "http://i0.hdslb.com/a.jpg",
                "https://user@i0.hdslb.com/a.jpg",
                "https://i0.hdslb.com:8443/a.jpg",
                "https://i0.hdslb.com/a.mp4",
                "https://i0.hdslb.com/a.mp4@480w.jpg",
                "https://i0.hdslb.com/",
                "https://cdn.bilivideo.com/a.jpg"}) {
            check(!Sources.trustedBiliImage(URI.create(badImage)));
        }
        JSONObject play=new JSONObject("{quality:32,format:'mp4',accept_quality:[64,32,16],"+
            "accept_description:['720P','480P','360P'],durl:[{url:'https://cdn.bilivideo.com/a.mp4',size:200}]}");
        PublicMedia.Stream stream=new PublicMedia.Stream(play);
        JSONObject hdmp4=new JSONObject("{quality:64,format:'hdmp4',accept_quality:[64,16],durl:[{url:'https://upos-sz-mirror.bilivideo.com/a.mp4?sign=1',size:341413}]}");
        PublicMedia.Stream hd=new PublicMedia.Stream(hdmp4);
        check(hd.quality==64 && hd.size==341413 && hd.url.startsWith("https://upos-sz-mirror.bilivideo.com/") && hd.audio==null);
        hdmp4.put("format","flv");
        reject(()->new PublicMedia.Stream(hdmp4));
        check(stream.quality==32 && stream.size==200);
        check(stream.choices.size()==3 && stream.choices.get(64).equals("720P"));
        check(stream.choices.get(stream.quality).equals("480P"));
        play.put("format","dash");
        reject(()->new PublicMedia.Stream(play));
        play.put("format","mp4");
        play.getJSONArray("durl").getJSONObject(0).put("url","https://cdn.bilivideo.com.example.org/test");
        reject(()->new PublicMedia.Stream(play));
        play.getJSONArray("durl").getJSONObject(0).put("url","https://cdn.bilivideo.com/test");
        play.getJSONArray("durl").put(new JSONObject());
        reject(()->new PublicMedia.Stream(play));
        String shared="https://www.dropbox.com/scl/fi/abc/file.mp4?rlkey=fake";
        check(Sources.dropbox(shared+"&dl=0&raw=1").equals(shared+"&dl=1"));
        check(Sources.dropbox("https://dropbox.com/s/abc/file.pdf").endsWith("file.pdf?dl=1"));
        check(!ShareParser.parse(shared).get(0).downloadable());
        check(ShareParser.parse(shared).get(0).source.equals("dropbox"));
        check(Sources.dropbox(shared.replace("/fi/","/fo/"))==null);
        check(Sources.dropbox(shared.replace("www.","other."))==null);
        check(Sources.dropbox(shared.replace("https:","http:"))==null);
        check(!Sources.trusted(URI.create("https://www.dropbox.com@example.org/s/file"),"dropbox.com"));
        String direct="https://vip.123pan.cn/12345/folder/file.pdf?signature=fixture";
        check(Sources.direct123(direct));
        check(ShareParser.parse(direct).get(0).source.equals("pan123"));
        check(!Sources.direct123(direct.replace("vip.","vip.example.")));
        check(!Sources.direct123(direct.replace("https:","http:")));
        check(!Sources.direct123("https://www.123pan.com/s/12345"));
        check(Sources.share("https://pan.baidu.com/s/test"));
        check(Sources.share("https://pan.quark.cn/s/test"));
        check(Sources.share("https://www.123pan.com/s/Test-123"));
        check(!Sources.share("https://pan.quark.cn.example.org/s/test"));
        JSONObject dash=new JSONObject("{quality:64,accept_quality:[80,64],accept_description:['1080P','720P'],"+
            "dash:{video:[{id:80,codecs:'hev1',baseUrl:'https://cdn.bilivideo.com/hevc',backup_url:['https://cdn.bilivideo.com/hevc-backup']},"+
            "{id:64,codecs:'avc1.42',base_url:'https://cdn.bilivideo.com/video'}],"+
            "audio:[{codecs:'mp4a.40',baseUrl:'https://cdn.bilivideo.com/low',bandwidth:40},"+
            "{codecs:'mp4a.40',baseUrl:'https://cdn.bilivideo.com/high',bandwidth:80}]}}");
        PublicMedia.Stream pair=new PublicMedia.Stream(dash);
        check(pair.audio.endsWith("/high") && pair.url.endsWith("/video"));
        check(pair.choices.size()==2 && pair.choices.containsKey(64) && pair.choices.containsKey(80));
        PublicMedia.Stream hevc=new PublicMedia.Stream(dash,80);
        check(hevc.quality==80 && hevc.url.endsWith("/hevc"));
        check(hevc.videoAlternates.size()==1 && hevc.videoAlternates.get(0).endsWith("/hevc-backup"));
        check(new PublicMedia.Stream(dash,120).quality==64);
        dash.put("quality",80);
        check(new PublicMedia.Stream(dash).quality==80);
        dash.getJSONObject("dash").getJSONArray("video").put(new JSONObject(
            "{id:80,codecs:'avc1',baseUrl:'https://cdn.bilivideo.com/avc'}"));
        PublicMedia.Stream avc=new PublicMedia.Stream(dash,80);
        check(avc.url.endsWith("/avc") && avc.videoAlternates.isEmpty());
        PublicMedia.Stream union=PublicMedia.combine(stream,pair,32);
        check(union.quality==32 && union.audio==null && union.choices.size()==3);
        check(PublicMedia.combine(stream,pair,64).audio!=null);
        check(PublicMedia.combine(hd,pair,64)==pair);
        dash.getJSONObject("dash").remove("audio");
        reject(()->new PublicMedia.Stream(dash));
        String dashAuto=PublicMedia.dashPlayurlPath("BV1xx411c7mD",123L,0);
        check(dashAuto.contains("qn=120") && dashAuto.contains("fnver=0")
            && dashAuto.contains("fnval=144") && dashAuto.contains("fourk=1"));
        String dash1080=PublicMedia.dashPlayurlPath("BV1xx411c7mD",123L,80);
        check(dash1080.contains("qn=80") && dash1080.contains("fnver=0")
            && dash1080.contains("fnval=144") && dash1080.contains("fourk=1"));
        String wbiImg="7cd084941338484aae1ad9425b84077c";
        String wbiSub="4932caff0ff746eab6f01bf08b70ac45";
        check("ea1db124af3c7062474693fa704f4ff8".equals(PublicMedia.wbiMixinKey(wbiImg,wbiSub)));
        String wbiPath=PublicMedia.wbiDashPlayurlPath("BV1xx411c7mD",123L,0,wbiImg,wbiSub,1700000000L);
        check("player/wbi/playurl?bvid=BV1xx411c7mD&cid=123&fnval=144&fnver=0&fourk=1&qn=120&wts=1700000000&w_rid=23f022b7e008959c4477da8fd53b7bee".equals(wbiPath));
        JSONObject navOk=new JSONObject().put("code",0).put("data",new JSONObject().put("wbi_img",new JSONObject()
            .put("img_url","https://i0.hdslb.com/bfs/wbi/"+wbiImg+".png")
            .put("sub_url","https://i0.hdslb.com/bfs/wbi/"+wbiSub+".png")));
        String[] parsedOk=PublicMedia.parseWbiKeys(navOk);
        check(parsedOk!=null && parsedOk[0].equals(wbiImg) && parsedOk[1].equals(wbiSub));
        JSONObject navGuest=new JSONObject(navOk.toString()).put("code",-101);
        check(PublicMedia.parseWbiKeys(navGuest)!=null);
        JSONObject navBadHost=new JSONObject().put("code",0).put("data",new JSONObject().put("wbi_img",new JSONObject()
            .put("img_url","https://evil.example.org/bfs/wbi/"+wbiImg+".png")
            .put("sub_url","https://i0.hdslb.com/bfs/wbi/"+wbiSub+".png")));
        check(PublicMedia.parseWbiKeys(navBadHost)==null);
        JSONObject navBadUrl=new JSONObject().put("code",0).put("data",new JSONObject().put("wbi_img",new JSONObject()
            .put("img_url","not a url")
            .put("sub_url","https://i0.hdslb.com/bfs/wbi/"+wbiSub+".png")));
        check(PublicMedia.parseWbiKeys(navBadUrl)==null);
        JSONObject dash4k=new JSONObject("{quality:120,accept_quality:[120,116,80],"+
            "dash:{duration:120,video:[{id:120,codecs:'hev1.1.6.L150.90',bandwidth:8000000,baseUrl:'https://cdn.bilivideo.com/4k-hevc'},"+
            "{id:116,codecs:'avc1.640032',bandwidth:4000000,baseUrl:'https://cdn.bilivideo.com/1080p60-avc'}],"+
            "audio:[{codecs:'mp4a.40.2',baseUrl:'https://cdn.bilivideo.com/audio',bandwidth:192000}]}}");
        PublicMedia.Stream auto4k=new PublicMedia.Stream(dash4k,0);
        check(auto4k.quality==120 && auto4k.url.endsWith("/4k-hevc") && "超清 4K".equals(auto4k.choices.get(120)));
        check(auto4k.size==-1L && "H.265".equals(auto4k.videoCodec)
            && auto4k.estimatedBytes==(8000000L+192000L)*120L/8L);
        check(auto4k.lockedChoices.isEmpty());
        PublicMedia.Stream switched116=auto4k.switchQuality(116,auto4k.fetchedAtMs+1000L);
        check(switched116!=null && switched116!=auto4k && switched116.quality==116
            && switched116.url.endsWith("/1080p60-avc") && "H.264".equals(switched116.videoCodec)
            && switched116.size==-1L && switched116.fetchedAtMs==auto4k.fetchedAtMs
            && switched116.estimatedBytes==(4000000L+192000L)*120L/8L);
        check(auto4k.switchQuality(116,auto4k.fetchedAtMs+PublicMedia.STREAM_SWITCH_TTL_MS)==null);
        check(auto4k.switchQuality(32,auto4k.fetchedAtMs+1000L)==null);
        check(stream.switchQuality(32)==null);
        JSONObject dashTimeLen=new JSONObject("{quality:80,timelength:60000,accept_quality:[120,116,80,64],"+
            "accept_description:['超清 4K','高清 1080P60','高清 1080P','高清 720P'],"+
            "dash:{video:[{id:80,codecs:'avc1.640028',bandwidth:2000000,baseUrl:'https://cdn.bilivideo.com/1080p'},"+
            "{id:64,codecs:'avc1.64001f',bandwidth:1000000,baseUrl:'https://cdn.bilivideo.com/720p'}],"+
            "audio:[{codecs:'mp4a.40.2',baseUrl:'https://cdn.bilivideo.com/audio',bandwidth:128000}]}}");
        PublicMedia.Stream lockedStream=new PublicMedia.Stream(dashTimeLen,80);
        check(lockedStream.size==-1L && lockedStream.estimatedBytes==(2000000L+128000L)*60L/8L);
        check(lockedStream.lockedChoices.size()==2
            && "超清 4K".equals(lockedStream.lockedChoices.get(120))
            && "高清 1080P60".equals(lockedStream.lockedChoices.get(116))
            && !lockedStream.lockedChoices.containsKey(80)
            && !lockedStream.lockedChoices.containsKey(64));
        check(new PublicMedia.Stream(dash4k,120).quality==120);
        check(new PublicMedia.Stream(dash4k,116).quality==116);
        JSONObject unsortedDash=new JSONObject()
            .put("quality",80)
            .put("accept_quality",new org.json.JSONArray("[64,120,80]"))
            .put("accept_description",new org.json.JSONArray()
                .put("720P").put("").put(JSONObject.NULL))
            .put("dash",new JSONObject()
                .put("video",new org.json.JSONArray()
                    .put(new JSONObject().put("id",64).put("codecs","avc1.64001f").put("baseUrl","https://cdn.bilivideo.com/v64"))
                    .put(new JSONObject().put("id",120).put("codecs","hev1.1.6.L150.90").put("baseUrl","https://cdn.bilivideo.com/v120"))
                    .put(new JSONObject().put("id",80).put("codecs","avc1.640028").put("baseUrl","https://cdn.bilivideo.com/v80")))
                .put("audio",new org.json.JSONArray()
                    .put(new JSONObject().put("codecs","mp4a.40.2").put("bandwidth",128000).put("baseUrl","https://cdn.bilivideo.com/a"))));
        PublicMedia.Stream sortedStream=new PublicMedia.Stream(unsortedDash,0);
        check(new java.util.ArrayList<>(sortedStream.choices.keySet()).equals(java.util.List.of(120,80,64)));
        check("超清 4K".equals(sortedStream.choices.get(120))
            && "高清 1080P".equals(sortedStream.choices.get(80))
            && "720P".equals(sortedStream.choices.get(64)));
        PublicMedia.Stream combined4k=PublicMedia.combine(stream,auto4k,0);
        check(combined4k.quality==120 && combined4k.choices.keySet().iterator().next()==120);

        // --- A02: original-spec recovery, timeout vs cancellation, fallback budget ---
        runA02Checks(video, dash4k, hdmp4);

        // --- A03: single-file media exact size & MP4 container integrity ---
        runA03Checks(hd, auto4k);

        // --- A10: truthful quality & authorization guidance ---
        runA10Checks(auto4k, lockedStream);

        if(args.length==3) {
            JoinTracks.join(new java.io.File(args[0]),new java.io.File(args[1]),new java.io.File(args[2]));
            check(new java.io.File(args[2]).length()>0);
        }
        System.out.println("PASS "+passed+" media and share checks");
    }

    private static void runA02Checks(PublicMedia.Video video, JSONObject dash4k, JSONObject single64Raw) throws Exception {
        PublicMedia.Part p1 = video.parts.get(0);
        PublicMedia.Part p2 = video.parts.get(1);
        JSONObject single64 = new JSONObject(single64Raw.toString()).put("format", "hdmp4");
        JSONObject dash64 = new JSONObject(
            "{quality:64,accept_quality:[80,64],accept_description:['1080P','720P']," +
            "dash:{video:[{id:64,codecs:'avc1.42',baseUrl:'https://cdn.bilivideo.com/v64'}]," +
            "audio:[{codecs:'mp4a.40',baseUrl:'https://cdn.bilivideo.com/a64',bandwidth:128000}]}}");

        // 1. Original task was single-file (separateAudio=false), now BOTH single-file & DASH exist:
        //    streamForRecovery MUST query single-file first and succeed with single-file!
        RecoveryPlan singlePlan = RecoveryPlan.bili(p1.bvid, p1.cid, 64, false);
        java.util.List<String> calls1 = new java.util.ArrayList<>();
        PublicMedia.ApiTransport bothAvailable = new PublicMedia.ApiTransport() {
            @Override public String[] wbiKeys(String ref) { calls1.add("wbi"); return new String[]{"img", "sub"}; }
            @Override public JSONObject request(String path, String ref) {
                calls1.add(path);
                if (path.contains("fnval=0") || path.contains("fnval=1")) return single64;
                return dash64;
            }
        };
        PublicMedia.Stream recSingle = PublicMedia.streamForRecovery(
            video, p1, singlePlan, () -> false, bothAvailable, () -> 1000L, 10000L);
        check(recSingle.audio == null && recSingle.quality == 64 && recSingle.size == 341413L);
        check(singlePlan.accepts(recSingle.quality, recSingle.audio != null));
        check(calls1.size() == 1 && calls1.get(0).contains("fnval=0"));

        // 2. Original task was DASH (separateAudio=true), both exist -> queries DASH and succeeds
        RecoveryPlan dashPlan = RecoveryPlan.bili(p1.bvid, p1.cid, 64, true);
        java.util.List<String> calls2 = new java.util.ArrayList<>();
        PublicMedia.ApiTransport dashTransport = new PublicMedia.ApiTransport() {
            @Override public String[] wbiKeys(String ref) { calls2.add("wbi"); return new String[]{"7cd084941338484aae1ad9425b84077c", "4932caff0ff746eab6f01bf08b70ac45"}; }
            @Override public JSONObject request(String path, String ref) {
                calls2.add(path);
                return dash64;
            }
        };
        PublicMedia.Stream recDash = PublicMedia.streamForRecovery(
            video, p1, dashPlan, () -> false, dashTransport, () -> 1000L, 10000L);
        check(recDash.audio != null && recDash.quality == 64);
        check(dashPlan.accepts(recDash.quality, recDash.audio != null));
        check(calls2.stream().noneMatch(s -> s.contains("fnval=0")));

        // 3. Original single-file disappeared (only DASH returned even on fnval=0/1) -> rejects clearly, NEVER returns DASH
        PublicMedia.ApiTransport onlyDashNow = new PublicMedia.ApiTransport() {
            @Override public String[] wbiKeys(String ref) { return null; }
            @Override public JSONObject request(String path, String ref) { return dash64; }
        };
        reject(() -> PublicMedia.streamForRecovery(video, p1, singlePlan, () -> false, onlyDashNow, () -> 1000L, 10000L));

        // 4. Original DASH disappeared -> NEVER falls back to single-file
        java.util.List<String> calls4 = new java.util.ArrayList<>();
        PublicMedia.ApiTransport dashGone = new PublicMedia.ApiTransport() {
            @Override public String[] wbiKeys(String ref) { return null; }
            @Override public JSONObject request(String path, String ref) throws Exception {
                calls4.add(path);
                if (path.contains("fnval=0") || path.contains("fnval=1")) return single64;
                throw new PublicMedia.Problem("no dash");
            }
        };
        reject(() -> PublicMedia.streamForRecovery(video, p1, dashPlan, () -> false, dashGone, () -> 1000L, 10000L));
        check(calls4.stream().noneMatch(s -> s.endsWith("fnval=0") || s.endsWith("fnval=1")));

        // 5. Different episode (cid mismatch) -> rejected immediately with 0 network calls
        java.util.List<String> calls5 = new java.util.ArrayList<>();
        PublicMedia.ApiTransport unused = new PublicMedia.ApiTransport() {
            @Override public String[] wbiKeys(String ref) { calls5.add("wbi"); return null; }
            @Override public JSONObject request(String path, String ref) { calls5.add(path); return single64; }
        };
        reject(() -> PublicMedia.streamForRecovery(video, p2, singlePlan, () -> false, unused, () -> 1000L, 10000L));
        check(calls5.isEmpty());

        // 6. SocketTimeoutException vs user cancellation in stream():
        //    Timeout on WBI & non-WBI DASH falls back to single-file; user cancellation stops immediately.
        java.util.List<String> timeoutCalls = new java.util.ArrayList<>();
        PublicMedia.ApiTransport timeoutFallback = new PublicMedia.ApiTransport() {
            @Override public String[] wbiKeys(String ref) throws Exception {
                timeoutCalls.add("wbi");
                throw new java.net.SocketTimeoutException("nav timeout");
            }
            @Override public JSONObject request(String path, String ref) throws Exception {
                timeoutCalls.add(path);
                if (path.contains("fnval=144")) throw new java.net.SocketTimeoutException("dash timeout");
                return single64;
            }
        };
        PublicMedia.Stream afterTimeout = PublicMedia.stream(
            video, p1, 64, () -> false, timeoutFallback, () -> 1000L, 25000L);
        check(afterTimeout.audio == null && afterTimeout.quality == 64);
        check(timeoutCalls.size() == 3 && timeoutCalls.get(2).contains("fnval=0"));

        // 7. User cancellation stops immediately without fallback
        java.util.concurrent.atomic.AtomicBoolean cancelled = new java.util.concurrent.atomic.AtomicBoolean(false);
        java.util.List<String> cancelCalls = new java.util.ArrayList<>();
        PublicMedia.ApiTransport cancelTransport = new PublicMedia.ApiTransport() {
            @Override public String[] wbiKeys(String ref) throws Exception {
                cancelCalls.add("wbi");
                cancelled.set(true);
                throw new java.io.InterruptedIOException("cancelled");
            }
            @Override public JSONObject request(String path, String ref) {
                cancelCalls.add(path);
                return single64;
            }
        };
        boolean gotCancel = false;
        try {
            PublicMedia.stream(video, p1, 64, cancelled::get, cancelTransport, () -> 1000L, 25000L);
        } catch (java.io.InterruptedIOException expected) {
            gotCancel = true;
        }
        check(gotCancel && cancelCalls.size() == 1);

        // 8. Total fallback time budget caps retries when clock advances past budgetMs
        long[] now = {0L};
        java.util.List<String> budgetCalls = new java.util.ArrayList<>();
        PublicMedia.ApiTransport slowTransport = new PublicMedia.ApiTransport() {
            @Override public String[] wbiKeys(String ref) throws Exception {
                budgetCalls.add("wbi");
                now[0] += 10000L;
                throw new java.net.SocketTimeoutException("slow nav");
            }
            @Override public JSONObject request(String path, String ref) throws Exception {
                budgetCalls.add(path);
                now[0] += 20000L;
                throw new java.net.SocketTimeoutException("slow dash");
            }
        };
        boolean timedOut = false;
        try {
            PublicMedia.stream(video, p1, 64, () -> false, slowTransport, () -> now[0], 25000L);
        } catch (java.net.SocketTimeoutException | PublicMedia.Problem expected) {
            timedOut = true;
        }
        check(timedOut && budgetCalls.size() == 2); // stopped before single-file fnval=0/1

        // 9. PGC single-file recovery URL uses fnval=0 without fourk=1
        String pgcSingleUrl = PublicMedia.pgcRequestUrl(12345L, 99L, "BV1234567890", 64, true);
        String pgcDashUrl = PublicMedia.pgcRequestUrl(12345L, 99L, "BV1234567890", 64, false);
        check(pgcSingleUrl.contains("fnval=0") && !pgcSingleUrl.contains("fourk=1"));
        check(pgcDashUrl.contains("fnval=144") && pgcDashUrl.contains("fourk=1"));
    }

    private static byte[] box(String type, byte[] payload) {
        int total = 8 + payload.length;
        byte[] out = new byte[total];
        out[0] = (byte) ((total >>> 24) & 0xFF);
        out[1] = (byte) ((total >>> 16) & 0xFF);
        out[2] = (byte) ((total >>> 8) & 0xFF);
        out[3] = (byte) (total & 0xFF);
        byte[] t = type.getBytes(java.nio.charset.StandardCharsets.US_ASCII);
        System.arraycopy(t, 0, out, 4, 4);
        System.arraycopy(payload, 0, out, 8, payload.length);
        return out;
    }

    private static byte[] concat(byte[]... parts) {
        int len = 0;
        for (byte[] p : parts) len += p.length;
        byte[] out = new byte[len];
        int off = 0;
        for (byte[] p : parts) { System.arraycopy(p, 0, out, off, p.length); off += p.length; }
        return out;
    }

    private static void rejectInvalid(Trial trial) throws Exception {
        try { trial.run(); }
        catch (RangeFile.Invalid expected) { passed++; return; }
        throw new AssertionError("expected RangeFile.Invalid " + (passed + 1));
    }

    private static void runA03Checks(PublicMedia.Stream singleStream, PublicMedia.Stream dashStream) throws Exception {
        // 1. exactMediaSize separates single-file exact size from DASH estimatedBytes
        check(SingleFileIntegrity.exactMediaSize(singleStream) == 341413L);
        check(dashStream.estimatedBytes > 0L && SingleFileIntegrity.exactMediaSize(dashStream) == -1L);
        JSONObject unknownSizeJson = new JSONObject(
            "{quality:32,format:'mp4',accept_quality:[32],durl:[{url:'https://cdn.bilivideo.com/u.mp4'}]}");
        PublicMedia.Stream unknownSizeStream = new PublicMedia.Stream(unknownSizeJson);
        check(SingleFileIntegrity.exactMediaSize(unknownSizeStream) == -1L);

        // 2. BiliMultiSelect.Resolved preserves exactSize only for single-file
        BiliMultiSelect.Resolved resSingle = new BiliMultiSelect.Resolved(
            "https://cdn.bilivideo.com/a.mp4", null, "a.mp4", 64, false, 81L,
            "https://www.bilibili.com/video/BV1234567890/", "bili:1",
            java.util.Collections.emptyList(), java.util.Collections.emptyList(), 341413L);
        BiliMultiSelect.Resolved resDash = new BiliMultiSelect.Resolved(
            "https://cdn.bilivideo.com/v.m4s", "https://cdn.bilivideo.com/a.m4s", "a.mp4", 80, true, 81L,
            "https://www.bilibili.com/video/BV1234567890/", "bili:2",
            java.util.Collections.emptyList(), java.util.Collections.emptyList(), 999999L);
        check(resSingle.exactSize == 341413L && resDash.exactSize == -1L);

        // 3. shouldVerifyContainer covers BILI & PGC single-file without affecting DASH or DOC
        check(SingleFileIntegrity.shouldVerifyContainer(RecoveryPlan.Kind.BILI, false, false, false, false, false));
        check(SingleFileIntegrity.shouldVerifyContainer(RecoveryPlan.Kind.PGC, false, false, false, false, false));
        check(!SingleFileIntegrity.shouldVerifyContainer(RecoveryPlan.Kind.BILI, true, false, false, false, false));
        check(!SingleFileIntegrity.shouldVerifyContainer(RecoveryPlan.Kind.DOCUMENT, false, true, false, false, false));

        // 4. Isolated media samples
        java.nio.file.Path dir = java.nio.file.Files.createTempDirectory("a03-media-");
        try {
            byte[] ftyp = box("ftyp", "isom\0\0\0\2isomiso2".getBytes(java.nio.charset.StandardCharsets.US_ASCII));
            byte[] moov = box("moov", new byte[]{0, 0, 0, 8, 'm', 'v', 'h', 'd'});
            byte[] mdat = box("mdat", new byte[]{1, 2, 3, 4, 5, 6, 7, 8});
            byte[] validMp4 = concat(ftyp, moov, mdat);

            java.io.File good = dir.resolve("good.mp4").toFile();
            java.nio.file.Files.write(good.toPath(), validMp4);
            // Exact size matches -> PASS
            SingleFileIntegrity.verifyStagedMedia(good, "video.mp4", validMp4.length, true);
            passed++;
            // Unknown size (-1) with valid MP4 container -> PASS (no false rejection)
            SingleFileIntegrity.verifyStagedMedia(good, "video.mp4", -1L, true);
            passed++;
            // Self-consistent short HTTP length vs server-declared durl.size -> REJECTED!
            rejectInvalid(() -> SingleFileIntegrity.verifyStagedMedia(good, "video.mp4", validMp4.length + 100L, true));

            // Truncated MP4 missing moov/mdat (only ftyp) -> REJECTED even when size unknown!
            java.io.File onlyFtyp = dir.resolve("only-ftyp.mp4").toFile();
            java.nio.file.Files.write(onlyFtyp.toPath(), ftyp);
            rejectInvalid(() -> SingleFileIntegrity.verifyStagedMedia(onlyFtyp, "video.mp4", -1L, true));

            // Truncated trailing box (mdat declares larger size than EOF) -> REJECTED!
            byte[] cutMp4 = java.util.Arrays.copyOf(validMp4, validMp4.length - 3);
            java.io.File truncated = dir.resolve("truncated.mp4").toFile();
            java.nio.file.Files.write(truncated.toPath(), cutMp4);
            rejectInvalid(() -> SingleFileIntegrity.verifyStagedMedia(truncated, "video.mp4", -1L, true));

            // HTML error page disguised as MP4 -> REJECTED!
            java.io.File html = dir.resolve("err.mp4").toFile();
            java.nio.file.Files.write(html.toPath(), "<!DOCTYPE html><html>403</html>".getBytes(java.nio.charset.StandardCharsets.UTF_8));
            rejectInvalid(() -> SingleFileIntegrity.verifyStagedMedia(html, "video.mp4", -1L, true));

            // Wrong content type (JPEG bytes saved as .mp4) -> REJECTED!
            java.io.File jpgAsMp4 = dir.resolve("jpg.mp4").toFile();
            java.nio.file.Files.write(jpgAsMp4.toPath(), new byte[]{(byte)0xFF, (byte)0xD8, (byte)0xFF, (byte)0xE0, 0, 16, 'J', 'F', 'I', 'F', 0, 1, 1, 0, 0, 1, 0, 1, 0, 0, 0, 0, 0, 0});
            rejectInvalid(() -> SingleFileIntegrity.verifyStagedMedia(jpgAsMp4, "video.mp4", -1L, true));

            // Empty file -> REJECTED!
            java.io.File empty = dir.resolve("empty.mp4").toFile();
            java.nio.file.Files.write(empty.toPath(), new byte[0]);
            rejectInvalid(() -> SingleFileIntegrity.verifyStagedMedia(empty, "video.mp4", -1L, true));
        } finally {
            try (java.util.stream.Stream<java.nio.file.Path> walk = java.nio.file.Files.walk(dir)) {
                walk.sorted(java.util.Comparator.reverseOrder()).forEach(p -> p.toFile().delete());
            }
        }
    }

    private static void runA10Checks(PublicMedia.Stream auto4k, PublicMedia.Stream lockedStream) throws Exception {
        // 1. 480P-only video (no lockedChoices, no unsupported codecs):
        //    MUST NOT fabricate fake 4K/1080P locked chips or misleading login/VIP banner!
        JSONObject only480 = new JSONObject(
            "{quality:32,accept_quality:[32,16],accept_description:['清晰 480P','流畅 360P']," +
            "dash:{video:[{id:32,codecs:'avc1.64001e',baseUrl:'https://cdn.bilivideo.com/480'}," +
            "{id:16,codecs:'avc1.640015',baseUrl:'https://cdn.bilivideo.com/360'}]," +
            "audio:[{codecs:'mp4a.40.2',baseUrl:'https://cdn.bilivideo.com/a',bandwidth:64000}]}}");
        PublicMedia.Stream s480 = new PublicMedia.Stream(only480, 32);
        check(s480.lockedChoices.isEmpty() && s480.unsupportedCodecChoices.isEmpty());
        BiliQualityGuidance.Guidance g480Guest = BiliQualityGuidance.describe(s480, false, false);
        check(g480Guest.lockedTiers.isEmpty() && g480Guest.reason == BiliQualityGuidance.Reason.NONE && !g480Guest.showBanner());

        // 2. AV1-only 4K track: classified as unsupportedCodecChoices (NOT lockedChoices / VIP!)
        JSONObject av1Only4k = new JSONObject(
            "{quality:80,accept_quality:[120,80],accept_description:['超清 4K','高清 1080P']," +
            "dash:{video:[{id:120,codecs:'av01.0.08M.08',baseUrl:'https://cdn.bilivideo.com/4k-av1'}," +
            "{id:80,codecs:'avc1.640028',baseUrl:'https://cdn.bilivideo.com/1080'}]," +
            "audio:[{codecs:'mp4a.40.2',baseUrl:'https://cdn.bilivideo.com/a',bandwidth:128000}]}}");
        PublicMedia.Stream sAv1 = new PublicMedia.Stream(av1Only4k, 80);
        check(sAv1.lockedChoices.isEmpty() && sAv1.unsupportedCodecChoices.containsKey(120));
        BiliQualityGuidance.Guidance gAv1 = BiliQualityGuidance.describe(sAv1, false, false);
        check(gAv1.lockedTiers.isEmpty() && gAv1.reason == BiliQualityGuidance.Reason.CODEC_UNSUPPORTED
            && gAv1.showBanner() && gAv1.bannerText.contains("AV1") && gAv1.actionLabel.isEmpty());

        // 3. Server-reported locked tiers (4K + 1080P60): distinguishes unauthenticated vs expired vs valid session
        BiliQualityGuidance.Guidance gGuest = BiliQualityGuidance.describe(lockedStream, false, false);
        check(gGuest.lockedTiers.size() == 2 && gGuest.lockedTiers.get(0).quality == 120
            && gGuest.reason == BiliQualityGuidance.Reason.UNAUTHENTICATED && gGuest.showBanner());

        BiliQualityGuidance.Guidance gExpired = BiliQualityGuidance.describe(lockedStream, true, false);
        check(gExpired.lockedTiers.size() == 2 && gExpired.reason == BiliQualityGuidance.Reason.AUTH_EXPIRED
            && gExpired.bannerText.contains("过期"));

        BiliQualityGuidance.Guidance gAuthed = BiliQualityGuidance.describe(lockedStream, true, true);
        check(gAuthed.lockedTiers.size() == 2 && gAuthed.reason == BiliQualityGuidance.Reason.ACCOUNT_OR_VIP_RESTRICTED
            && gAuthed.bannerText.contains("大会员"));

        // 4. Legitimate 4K stream remains completely unlocked and functional
        BiliQualityGuidance.Guidance g4k = BiliQualityGuidance.describe(auto4k, true, true);
        check(auto4k.quality == 120 && g4k.lockedTiers.isEmpty() && !g4k.showBanner());
    }
}
