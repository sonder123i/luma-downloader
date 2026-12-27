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
        if(args.length==3) {
            JoinTracks.join(new java.io.File(args[0]),new java.io.File(args[1]),new java.io.File(args[2]));
            check(new java.io.File(args[2]).length()>0);
        }
        System.out.println("PASS "+passed+" media and share checks");
    }
}
