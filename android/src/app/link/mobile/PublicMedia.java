package app.link.mobile;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.regex.Matcher;
import org.json.*;

final class PublicMedia {
    static final String UA="Mozilla/5.0 (Linux; Android 11) AppleWebKit/537.36 Chrome/122.0 Mobile Safari/537.36";
    /** Bilibili CDN rejects browser-mobile UAs with HTTP 403; use standard desktop Chrome UA for media bytes. */
    static final String MEDIA_UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36";
    static final String API="https://api.bilibili.com/x/";
    static final class Problem extends IOException {
        Problem(String message){ super(message); }
    }
    static HttpURLConnection connect(URI uri,String referer)throws IOException {
        return configure((HttpURLConnection)uri.toURL().openConnection(),referer);
    }
    static HttpURLConnection configure(HttpURLConnection c,String referer) {
        return configure(c,referer,UA);
    }
    static HttpURLConnection configure(HttpURLConnection c,String referer,String userAgent) {
        c.setConnectTimeout(9000);
        c.setReadTimeout(15000);
        c.setUseCaches(false);
        c.setInstanceFollowRedirects(false);
        c.setRequestProperty("User-Agent",userAgent);
        if(referer!=null)c.setRequestProperty("Referer",referer);
        return c;
    }
    static HttpURLConnection openMedia(URI uri,String referer)throws IOException {
        return configure((HttpURLConnection)uri.toURL().openConnection(),referer,MEDIA_UA);
    }
    static HttpURLConnection configureMedia(HttpURLConnection c,String referer) {
        return configure(c,referer,MEDIA_UA);
    }
    static JSONObject request(String path,String ref)throws Exception {
        HttpURLConnection c=connect(URI.create(API+path),ref);
        try {
            int status=c.getResponseCode();
            if(status!=200)throw new Problem("B 站接口不可用（HTTP "+status+"），请稍后重试。");
            ByteArrayOutputStream bytes=new ByteArrayOutputStream();
            try(InputStream input=c.getInputStream()) {
                byte[] buf=new byte[16384];
                for(int n;(n=input.read(buf))!=-1;) {
                    if(bytes.size()+n>4194304)throw new Problem("返回信息过大，请更换视频。");
                    bytes.write(buf,0,n);
                }
            }
            JSONObject reply=new JSONObject(bytes.toString(StandardCharsets.UTF_8.name()));
            int code=reply.getInt("code");
            if(code!=0)throw new Problem("暂时无法读取此公开视频（"+code+"）。请检查访问权限后重试。");
            return reply.getJSONObject("data");
        } finally {c.disconnect();}
    }
    static URI expand(String url)throws Exception {
        URI u=URI.create(url);
        for(int i=0;i<5;i++) {
            if(!Sources.bili(u))break;
            if(Sources.VIDEO.matcher(u.getRawPath()).matches() && u.getHost().endsWith("bilibili.com")) {
                if("https".equalsIgnoreCase(u.getScheme()))return u;
                if("http".equalsIgnoreCase(u.getScheme())) {
                    return new URI("https",null,u.getHost(),u.getPort(),u.getPath(),u.getQuery(),u.getFragment());
                }
                break;
            }
            if(!u.getHost().matches("b23\\.tv|bili2233\\.cn") || !"https".equalsIgnoreCase(u.getScheme())
                    || !u.getRawPath().matches("/[a-zA-Z0-9_-]{1,128}/?"))break;
            HttpURLConnection c=connect(u,null);
            try {
                int status=c.getResponseCode();
                if(status<300 || status>399 || c.getHeaderField("Location")==null)break;
                u=u.resolve(c.getHeaderField("Location"));
            } finally {c.disconnect();}
        }
        throw new Problem("请复制 B 站视频详情页的完整链接。");
    }
    static final class Part {
        final int number;
        final long cid;
        final String title;
        Part(JSONObject p)throws Exception {
            number=p.getInt("page"); cid=p.getLong("cid"); title=p.optString("part");
            if(number<1 || cid<1)throw new Problem("分集信息异常，已停止解析。");
        }
        @Override public String toString(){return "P"+number+"  "+title;}
    }
    static final class Video {
        final String bv,title,author,coverUrl;
        final long durationSec;
        final List<Part> parts=new ArrayList<>();
        int index=-1;
        Video(JSONObject data,String id,int page)throws Exception {
            bv=data.getString("bvid"); title=data.getString("title");
            JSONObject owner=data.optJSONObject("owner");
            author=owner==null?"":owner.optString("name","");
            String rawPic=data.optString("pic","");
            if(rawPic.startsWith("http://"))rawPic="https://"+rawPic.substring(7);
            coverUrl=(rawPic.startsWith("https://") && rawPic.contains("hdslb.com"))?rawPic:"";
            durationSec=Math.max(0L,data.optLong("duration",0L));
            if(!bv.matches("BV[A-Za-z0-9]{10}") || !id.equals(id.startsWith("BV")?bv:"av"+data.getLong("aid")))
                throw new Problem("视频编号与请求不一致。");
            JSONArray list=data.getJSONArray("pages");
            Set<Integer> seen=new HashSet<>();
            for(int i=0;i<list.length();i++) {
                Part p=new Part(list.getJSONObject(i));
                if(!seen.add(p.number))throw new Problem("分集编号重复。");
                if(p.number==page)index=i;
                parts.add(p);
            }
            if(index<0)throw new Problem("找不到指定分集，请核对链接中的 p 参数。");
        }
        String ref(Part p){return "https://www.bilibili.com/video/"+bv+"/?p="+p.number;}
    }
    static Video inspect(String url)throws Exception {
        URI u=expand(url);
        Matcher m=Sources.VIDEO.matcher(u.getRawPath());
        if(!m.matches())throw new Problem("请输入视频详情页链接。");
        String id=m.group(1);
        int page=Sources.page(u);
        String key=id.startsWith("BV")?"bvid="+id:"aid="+id.substring(2);
        return new Video(request("web-interface/view?"+key,"https://www.bilibili.com/video/"+id+"/"),id,page);
    }
    static final class Stream {
        final LinkedHashMap<Integer,String> choices=new LinkedHashMap<>();
        final int quality;
        final String url;
        String audio;
        final long size;
        final List<String> videoAlternates = new ArrayList<>();
        final List<String> audioAlternates = new ArrayList<>();
        Stream(JSONObject data)throws Exception {this(data,0);}
        Stream(JSONObject data,int requested)throws Exception {
            int reported=data.getInt("quality");
            JSONArray ids=data.optJSONArray("accept_quality"), labels=data.optJSONArray("accept_description");
            if(ids!=null)for(int i=0;i<ids.length();i++) {
                int q=ids.getInt(i);
                if(q>0)choices.put(q,labels==null?"画质 "+q:labels.optString(i,"画质 "+q));
            }
            if(!choices.containsKey(reported))choices.put(reported,"画质 "+reported);
            JSONObject dash=data.optJSONObject("dash");
            if(dash!=null) {
                Map<Integer,List<String>> avcLists=new LinkedHashMap<>();
                Map<Integer,List<String>> hevcLists=new LinkedHashMap<>();
                Map<Integer,String> avcVideos=new LinkedHashMap<>();
                Map<Integer,String> hevcVideos=new LinkedHashMap<>();
                JSONArray tracks=dash.getJSONArray("video");
                for(int i=0;i<tracks.length();i++) {
                    JSONObject t=tracks.getJSONObject(i);
                    String codecs=t.optString("codecs");
                    int id=t.optInt("id");
                    if(id<=0)continue;
                    List<String> cands=trackCandidates(t);
                    if(cands.isEmpty())continue;
                    if(codecs.startsWith("avc1")) {
                        avcLists.putIfAbsent(id,cands);
                        avcVideos.putIfAbsent(id,cands.get(0));
                    } else if(codecs.startsWith("hev1") || codecs.startsWith("hvc1")) {
                        hevcLists.putIfAbsent(id,cands);
                        hevcVideos.putIfAbsent(id,cands.get(0));
                    }
                }
                // Prefer H.264/AVC for widest compatibility; fall back to H.265/HEVC when AVC is absent
                // (Android 10+ MediaExtractor/MediaMuxer natively supports both video/avc and video/hevc).
                Map<Integer,String> videos=!avcVideos.isEmpty()?avcVideos:hevcVideos;
                choices.keySet().retainAll(videos.keySet());
                for(int q:videos.keySet())choices.putIfAbsent(q,"画质 "+q);
                if(videos.isEmpty())throw new Problem("当前没有兼容的 H.264 / H.265 视频轨道。");
                quality=videos.containsKey(requested)?requested:videos.containsKey(reported)?reported:Collections.max(videos.keySet());
                url=videos.get(quality);
                Map<Integer,List<String>> selectedLists=!avcLists.isEmpty()?avcLists:hevcLists;
                List<String> vc=selectedLists.get(quality);
                if(vc!=null)for(String u:vc)if(!u.equals(url))videoAlternates.add(u);
                size=-1;
                JSONArray sound=dash.optJSONArray("audio");
                long best=-1;
                JSONObject bestAudio=null;
                for(int i=0;sound!=null && i<sound.length();i++) {
                    JSONObject t=sound.getJSONObject(i);
                    long bitrate=t.optLong("bandwidth",0);
                    if(t.optString("codecs").startsWith("mp4a") && bitrate>best && trackUrl(t)!=null) {
                        bestAudio=t; best=bitrate;
                    }
                }
                if(bestAudio!=null) {
                    List<String> ac=trackCandidates(bestAudio);
                    if(!ac.isEmpty())audio=ac.get(0);
                    for(String u:ac)if(!u.equals(audio))audioAlternates.add(u);
                }
                if(url==null || audio==null)throw new Problem("此画质缺少兼容的 H.264/H.265 视频或 AAC 音轨。");
                return;
            }
            quality=reported;
            JSONArray d=data.optJSONArray("durl");
            String fmt=data.optString("format");
            if(d==null || d.length()!=1 || !(fmt!=null && (fmt.equals("mp4") || fmt.equals("hdmp4") || fmt.startsWith("mp4"))))
                throw new Problem("此分集未提供可用的单文件 MP4 或兼容音画轨道。");
            JSONObject file=d.getJSONObject(0);
            url=file.getString("url");size=file.optLong("size",-1);
            if(!Sources.trustedBiliCdn(URI.create(url)))
                throw new Problem("媒体地址不是支持的 HTTPS 视频源。");
        }
        private String trackUrl(JSONObject track) {
            List<String> c=trackCandidates(track);
            return c.isEmpty()?null:c.get(0);
        }
        private List<String> trackCandidates(JSONObject track) {
            LinkedHashSet<String> out=new LinkedHashSet<>();
            for(String key:new String[]{"baseUrl","base_url"}) {
                String raw=track.optString(key);
                if(raw==null || raw.isEmpty())continue;
                try {if(Sources.trustedBiliCdn(URI.create(raw)))out.add(raw);}
                catch(IllegalArgumentException ignored){}
            }
            for(String key:new String[]{"backupUrl","backup_url"}) {
                JSONArray arr=track.optJSONArray(key);
                if(arr==null)continue;
                for(int i=0;i<arr.length();i++) {
                    String raw=arr.optString(i);
                    if(raw==null || raw.isEmpty())continue;
                    try {if(Sources.trustedBiliCdn(URI.create(raw)))out.add(raw);}
                    catch(IllegalArgumentException ignored){}
                }
            }
            return new ArrayList<>(out);
        }
    }
    static Stream combine(Stream single,Stream dash,int requested) {
        if(single==null)return dash;
        if(dash==null)return single;
        // Prefer DASH when it satisfies the requested quality (prevents resume mismatch between single/dash),
        // falling back to single only when DASH doesn't match or single strictly offers higher quality.
        Stream selected=dash.quality==requested?dash:single.quality==requested?single:
            dash.quality>=single.quality?dash:single;
        Map<Integer,String> options=new TreeMap<>(Collections.reverseOrder());
        options.putAll(dash.choices);
        options.put(single.quality,single.choices.get(single.quality));
        selected.choices.clear();
        selected.choices.putAll(options);
        return selected;
    }
    static Stream stream(Video v,Part p,int requested)throws Exception {
        int quality=requested==0?64:requested;
        String query="player/playurl?bvid="+v.bv+"&cid="+p.cid+"&qn="+quality+"&fnval=";
        Stream single=null;
        try {
            single=new Stream(request(query+"0",v.ref(p)));
        } catch(Problem | JSONException ignored){}
        if(Thread.currentThread().isInterrupted())throw new InterruptedIOException();
        if(single==null) {
            try {
                single=new Stream(request(query+"1",v.ref(p)));
            } catch(Problem | JSONException ignored){}
            if(Thread.currentThread().isInterrupted())throw new InterruptedIOException();
        }
        try {
            Stream dash=new Stream(request(query+"16",v.ref(p)),requested);
            return combine(single,dash,requested);
        } catch(IOException | JSONException error) {
            if(single==null)throw error;
        }
        return single;
    }
    static String cloud(String shared)throws Exception {
        URI u=URI.create(shared);
        for(int i=0;i<5;i++) {
            if(!Sources.trusted(u,"dropbox.com") && !Sources.trusted(u,"dropboxusercontent.com"))break;
            HttpURLConnection c=connect(u,null);
            try {
                int status=c.getResponseCode();
                if(status>=300 && status<400 && c.getHeaderField("Location")!=null) {
                    u=u.resolve(c.getHeaderField("Location"));continue;
                }
                String type=c.getContentType();
                if(status==200 && type!=null && !type.toLowerCase(Locale.ROOT).contains("html")
                        && !type.toLowerCase(Locale.ROOT).contains("json"))return u.toString();
                break;
            } finally {c.disconnect();}
        }
        throw new Problem("未取得公开文件。请检查分享有效期和下载权限。");
    }
}
