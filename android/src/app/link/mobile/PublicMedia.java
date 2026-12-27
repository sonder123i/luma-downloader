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
        return connect(null,uri,referer);
    }
    static HttpURLConnection connect(android.net.Network network,URI uri,String referer)throws IOException {
        HttpURLConnection raw=(HttpURLConnection)(network!=null?network.openConnection(uri.toURL()):uri.toURL().openConnection());
        configure(raw,referer);
        SiteAuth.attach(raw,uri);
        return raw;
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
        return openMedia(null,uri,referer);
    }
    static HttpURLConnection openMedia(android.net.Network network,URI uri,String referer)throws IOException {
        HttpURLConnection raw=(HttpURLConnection)(network!=null?network.openConnection(uri.toURL()):uri.toURL().openConnection());
        return configure(raw,referer,MEDIA_UA);
    }
    static HttpURLConnection configureMedia(HttpURLConnection c,String referer) {
        return configure(c,referer,MEDIA_UA);
    }
    static JSONObject request(String path,String ref)throws Exception {
        return request(path,ref,null,null);
    }
    static JSONObject request(String path,String ref,android.net.Network network,java.util.function.BooleanSupplier cancelled)throws Exception {
        HttpURLConnection c=connect(network,URI.create(API+path),ref);
        try {
            if(cancelled!=null && cancelled.getAsBoolean())throw new InterruptedIOException("cancelled");
            int status=c.getResponseCode();
            if(status!=200)throw new Problem("B 站接口不可用（HTTP "+status+"），请稍后重试。");
            ByteArrayOutputStream bytes=new ByteArrayOutputStream();
            try(InputStream input=c.getInputStream()) {
                byte[] buf=new byte[16384];
                for(int n;(n=input.read(buf))!=-1;) {
                    if(cancelled!=null && cancelled.getAsBoolean())throw new InterruptedIOException("cancelled");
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
        final long durationSec;
        final String bvid;
        final int pageInBvid;
        final String picture;
        Part(JSONObject p,String defaultBv)throws Exception {
            number=p.getInt("page"); cid=p.getLong("cid"); title=p.optString("part");
            durationSec=p.optLong("duration",0);
            String pb=p.optString("bvid","");
            bvid=(pb==null || pb.isEmpty())?defaultBv:pb;
            pageInBvid=number;
            picture=DocumentCopy.biliCoverUrl(p.optString("first_frame",""));
            if(number<1 || cid<1 || bvid==null || !bvid.matches("BV[A-Za-z0-9]{10}"))
                throw new Problem("分集信息异常，已停止解析。");
        }
        private Part(int number,long cid,String title,long durationSec,String bvid,int pageInBvid,String pic)throws Exception {
            picture=DocumentCopy.biliCoverUrl(pic);
            this.number=number; this.cid=cid; this.title=title==null?"":title;
            this.durationSec=Math.max(0L,durationSec); this.bvid=bvid; this.pageInBvid=Math.max(1,pageInBvid);
            if(number<1 || cid<1 || bvid==null || !bvid.matches("BV[A-Za-z0-9]{10}"))
                throw new Problem("分集信息异常，已停止解析。");
        }
        static Part fromSeason(JSONObject ep,int seasonNumber)throws Exception {
            JSONObject arc=ep.optJSONObject("arc");
            long dur=arc==null?0L:arc.optLong("duration",0L);
            return new Part(seasonNumber,ep.getLong("cid"),ep.optString("title",""),dur,ep.optString("bvid",""),ep.optInt("page",1),
                arc==null?"":arc.optString("pic",""));
        }
        @Override public String toString(){return "P"+number+"  "+title;}
    }
    static final class Video {
        final String bv,title,author,coverUrl;
        final long durationSec;
        final List<Part> parts=new ArrayList<>();
        int index=-1;
        Video(JSONObject data,String id,int page)throws Exception { this(data,id,page,true); }
        Video(JSONObject data,String id,int page,boolean expandSeason)throws Exception {
            bv=data.getString("bvid"); title=data.getString("title");
            JSONObject owner=data.optJSONObject("owner");
            author=owner==null?"":owner.optString("name","");
            coverUrl=DocumentCopy.biliCoverUrl(data.optString("pic",""));
            durationSec=Math.max(0L,data.optLong("duration",0L));
            if(!bv.matches("BV[A-Za-z0-9]{10}") || !id.equals(id.startsWith("BV")?bv:"av"+data.getLong("aid")))
                throw new Problem("视频编号与请求不一致。");
            JSONArray list=data.getJSONArray("pages");
            Set<Integer> seen=new HashSet<>();
            List<Part> normalParts=new ArrayList<>();
            for(int i=0;i<list.length();i++) {
                Part p=new Part(list.getJSONObject(i),bv);
                if(!seen.add(p.number))throw new Problem("分集编号重复。");
                if(p.number==page)index=i;
                normalParts.add(p);
            }
            if(index<0)throw new Problem("找不到指定分集，请核对链接中的 p 参数。");
            parts.addAll(normalParts);
            // Cross-BV UP collection (ugc_season): expand only for a single-page BV default view whose current
            // cid is present in the collection; multi-page BV pages and recovery lookups keep raw pages.
            if(expandSeason && page==1 && normalParts.size()==1) {
                List<Part> seasonParts=seasonParts(data);
                if(seasonParts.size()>=2) {
                    long defaultCid=normalParts.get(index).cid;
                    int sIdx=-1;
                    for(int i=0;i<seasonParts.size();i++)if(seasonParts.get(i).cid==defaultCid){sIdx=i;break;}
                    if(sIdx>=0) { parts.clear(); parts.addAll(seasonParts); index=sIdx; }
                }
            }
        }
        private static List<Part> seasonParts(JSONObject data) {
            List<Part> out=new ArrayList<>();
            try {
                JSONObject us=data.optJSONObject("ugc_season");
                if(us==null)return out;
                JSONArray sections=us.optJSONArray("sections");
                if(sections==null)return out;
                Set<Long> seenCids=new HashSet<>();
                for(int i=0;i<sections.length() && out.size()<500;i++) {
                    JSONObject sec=sections.optJSONObject(i);
                    JSONArray eps=sec==null?null:sec.optJSONArray("episodes");
                    if(eps==null)continue;
                    for(int j=0;j<eps.length() && out.size()<500;j++) {
                        JSONObject ep=eps.optJSONObject(j);
                        if(ep==null)continue;
                        long cid=ep.optLong("cid",0L);
                        String ebv=ep.optString("bvid","");
                        if(cid<=0 || ebv==null || !ebv.matches("BV[A-Za-z0-9]{10}") || !seenCids.add(cid))continue;
                        out.add(Part.fromSeason(ep,out.size()+1));
                    }
                }
            } catch(Exception ignored) {
                return new ArrayList<>();
            }
            return out;
        }
        String cover(Part p) {
            if(bv.equals(p.bvid) && !coverUrl.isEmpty())return coverUrl;
            return p.picture;
        }
        void checkedPages() throws Problem {
            Set<Long> ids = new HashSet<>();
            for (Part p : parts) {
                if (!bv.equals(p.bvid) || !ids.add(p.cid))
                    throw new Problem("分 P 身份冲突，请重新解析。");
            }
        }
        Part confirmedPart(Part chosen) throws Problem {
            for (Part p : parts) {
                if (chosen == null ? p.pageInBvid == 1
                        : p.cid == chosen.cid && p.bvid.equals(chosen.bvid) && p.pageInBvid == chosen.pageInBvid)
                    return p;
            }
            throw new Problem("分 P 已变化，请重新核对列表。");
        }
        String ref(Part p){return "https://www.bilibili.com/video/"+p.bvid+"/?p="+p.pageInBvid;}
    }
    static Video inspect(String url)throws Exception { return inspect(url,null,null); }
    static Video inspect(String url,android.net.Network network,java.util.function.BooleanSupplier cancelled)throws Exception {
        return inspectInternal(url,network,cancelled,true);
    }
    /** Recovery lookup uses the BV's own raw pages so explicit ?p=N pages are never hidden by ugc_season expansion. */
    static Video inspectForRecovery(String url)throws Exception { return inspectInternal(url,null,null,false); }
    static Video inspectForRecovery(String url,android.net.Network network,java.util.function.BooleanSupplier cancelled)throws Exception {
        return inspectInternal(url,network,cancelled,false);
    }
    private static Video inspectInternal(String url,android.net.Network network,java.util.function.BooleanSupplier cancelled,boolean expandSeason)throws Exception {
        URI u=expand(url);
        Matcher m=Sources.VIDEO.matcher(u.getRawPath());
        if(!m.matches())throw new Problem("请输入视频详情页链接。");
        String id=m.group(1);
        int page=Sources.page(u);
        String key=id.startsWith("BV")?"bvid="+id:"aid="+id.substring(2);
        return new Video(request("web-interface/view?"+key,"https://www.bilibili.com/video/"+id+"/",network,cancelled),id,page,expandSeason);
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
                    } else if(codecs.startsWith("hev1") || codecs.startsWith("hvc1")) {
                        hevcLists.putIfAbsent(id,cands);
                    }
                }
                // Prefer AVC per quality. Never mix codecs in a byte-range failover list.
                Map<Integer,List<String>> videos=new LinkedHashMap<>(avcLists);
                hevcLists.forEach(videos::putIfAbsent);
                choices.keySet().retainAll(videos.keySet());
                for(int q:videos.keySet())choices.putIfAbsent(q,"画质 "+q);
                if(videos.isEmpty())throw new Problem("当前没有兼容的 H.264 / H.265 视频轨道。");
                quality=videos.containsKey(requested)?requested:videos.containsKey(reported)?reported:Collections.max(videos.keySet());
                List<String> selected=videos.get(quality);
                url=selected.get(0);
                videoAlternates.addAll(selected.subList(1,selected.size()));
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
            for(String candidate:trackCandidates(file))if(!candidate.equals(url))videoAlternates.add(candidate);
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
    static Stream stream(Video v,Part p,int requested)throws Exception { return stream(v,p,requested,null,null); }
    /** Fetch only the compatible DASH audio track (never combined with a durl single-file MP4 without audio). */
    static Stream audioStream(Video v,Part p)throws Exception { return audioStream(v,p,null,null); }
    static Stream audioStream(Video v,Part p,android.net.Network network,java.util.function.BooleanSupplier cancelled)throws Exception {
        String query="player/playurl?bvid="+p.bvid+"&cid="+p.cid+"&qn=64&fnval=16";
        return fromDashOnly(request(query,v.ref(p),network,cancelled));
    }
    static Stream fromDashOnly(JSONObject data)throws Exception { return new Stream(data,64); }
    static String pgcRequestUrl(long epId,long cid,String bvid,int quality) {
        if(epId<=0)throw new IllegalArgumentException("invalid epId");
        StringBuilder sb=new StringBuilder("https://api.bilibili.com/pgc/player/web/v2/playurl?fnval=16&qn=")
            .append(quality>0?quality:64).append("&fourk=1&ep_id=").append(epId);
        if(cid>0)sb.append("&cid=").append(cid);
        if(bvid!=null && bvid.matches("BV[A-Za-z0-9]{10}"))sb.append("&bvid=").append(bvid);
        return sb.toString();
    }
    static String pgcReferer(long epId){return "https://www.bilibili.com/bangumi/play/ep"+epId;}
    /** Normalizes the 3 known PGC playurl envelopes and rejects preview/geo/premium clips. */
    static JSONObject pgcVideoInfo(JSONObject root)throws Problem {
        if(root==null)throw new Problem("番剧播放接口返回为空，请稍后重试。");
        JSONObject info=root;
        for(String wrapper:new String[]{"raw","data","result","video_info"}) {
            Integer code=pgcInt(info.opt("code"));
            if(code!=null && code==-10403)
                throw new Problem("该番剧为大会员专享，未登录大会员无法下载正片。");
            if(info.has("code") && (code==null || code!=0))
                throw new Problem("暂时无法读取该番剧，请检查访问权限。");
            if("video_info".equals(wrapper))break;
            JSONObject next=info.optJSONObject(wrapper);
            if(next!=null)info=next;
        }
        JSONArray plugins=info.optJSONArray("plugins");
        for(int i=0;plugins!=null && i<plugins.length();i++) {
            JSONObject item=plugins.optJSONObject(i);
            if(item==null || !"AreaLimitPanel".equals(item.optString("name")))continue;
            JSONObject cfg=item.optJSONObject("config");
            if(cfg!=null && cfg.optBoolean("is_block",false))
                throw new Problem("该番剧在当前网络地区不可播放，已停止下载。");
        }
        JSONObject playCheck=info.optJSONObject("play_check");
        if((playCheck!=null && "PLAY_PREVIEW".equals(playCheck.opt("play_detail")))
                || "preview".equals(info.opt("play_video_type")))
            throw new Problem("当前仅提供试看片段，已拒绝把试看当作正片下载（需登录大会员）。");
        JSONObject video=info.optJSONObject("video_info");
        if(video==null)throw new Problem("番剧播放接口未返回可下载的音画轨道。");
        if(video.optBoolean("is_preview") || video.optInt("is_preview",0)==1)
            throw new Problem("当前仅提供试看片段，已停止下载。");
        boolean hasDash=video.optJSONObject("dash")!=null
            && video.optJSONObject("dash").optJSONArray("video")!=null
            && video.optJSONObject("dash").optJSONArray("video").length()>0;
        JSONArray durl=video.optJSONArray("durl");
        boolean hasDurl=durl!=null && durl.length()>0;
        if(!hasDash && !hasDurl)
            throw new Problem("番剧播放接口未返回可下载的音画轨道。");
        JSONArray existing=video.optJSONArray("accept_quality");
        if(existing==null || existing.length()==0) {
            LinkedHashSet<Integer> ids=new LinkedHashSet<>();
            JSONObject dash=video.optJSONObject("dash");
            JSONArray tracks=dash==null?null:dash.optJSONArray("video");
            for(int i=0;tracks!=null && i<tracks.length();i++) {
                JSONObject t=tracks.optJSONObject(i);
                int id=t==null?0:t.optInt("id",0);
                if(id>0)ids.add(id);
            }
            int reported=video.optInt("quality",0);
            if(reported>0)ids.add(reported);
            JSONArray q=new JSONArray();
            for(Integer id:ids)q.put(id.intValue());
            try { video.put("accept_quality",q); } catch (org.json.JSONException e) { throw new Problem("番剧画质列表解析失败。"); }
        }
        return video;
    }
    private static Integer pgcInt(Object value) {
        if(value instanceof Number)return ((Number)value).intValue();
        if(value instanceof String)try{return Integer.valueOf(((String)value).trim());}catch(NumberFormatException ignored){}
        return null;
    }
    static Stream pgcStream(long epId,long cid,String bvid,int requested,android.net.Network network,
                            java.util.function.BooleanSupplier cancelled)throws Exception {
        int quality=requested<=0?64:requested;
        String endpoint=pgcRequestUrl(epId,cid,bvid,quality);
        HttpURLConnection c=connect(network,URI.create(endpoint),pgcReferer(epId));
        try {
            if(cancelled!=null && cancelled.getAsBoolean())throw new InterruptedIOException("cancelled");
            int status=c.getResponseCode();
            if(status!=200)throw new Problem("番剧接口不可用（HTTP "+status+"），请稍后重试。");
            ByteArrayOutputStream bytes=new ByteArrayOutputStream();
            try(InputStream input=c.getInputStream()) {
                byte[] buf=new byte[16384];
                for(int n;(n=input.read(buf))!=-1;) {
                    if(cancelled!=null && cancelled.getAsBoolean())throw new InterruptedIOException("cancelled");
                    if(bytes.size()+n>4194304)throw new Problem("番剧返回信息过大。");
                    bytes.write(buf,0,n);
                }
            }
            JSONObject reply=new JSONObject(bytes.toString(StandardCharsets.UTF_8.name()));
            JSONObject info=pgcVideoInfo(reply);
            return new Stream(info,quality);
        } finally { c.disconnect(); }
    }
    /** Resolves a PGC episode's cid/bvid via the public season view endpoint. */
    static Part pgcEpisodePart(long epId,android.net.Network network,java.util.function.BooleanSupplier cancelled)
            throws Exception {
        if(epId<=0)throw new IllegalArgumentException("invalid epId");
        URI uri=URI.create("https://api.bilibili.com/pgc/view/web/season?ep_id="+epId);
        HttpURLConnection c=connect(network,uri,pgcReferer(epId));
        try {
            if(cancelled!=null && cancelled.getAsBoolean())throw new InterruptedIOException("cancelled");
            int status=c.getResponseCode();
            if(status!=200)throw new Problem("番剧信息接口不可用（HTTP "+status+"）。");
            ByteArrayOutputStream bytes=new ByteArrayOutputStream();
            try(InputStream input=c.getInputStream()) {
                byte[] buf=new byte[16384];
                for(int n;(n=input.read(buf))!=-1;) {
                    if(cancelled!=null && cancelled.getAsBoolean())throw new InterruptedIOException("cancelled");
                    if(bytes.size()+n>4194304)throw new Problem("番剧信息返回过大。");
                    bytes.write(buf,0,n);
                }
            }
            JSONObject root=new JSONObject(bytes.toString(StandardCharsets.UTF_8.name()));
            if(root.optInt("code",-1)!=0)throw new Problem("番剧信息接口返回错误。");
            JSONObject result=root.optJSONObject("result");
            if(result==null) {
                JSONObject data=root.optJSONObject("data");
                if(data!=null)result=data.optJSONObject("result");
            }
            if(result==null)throw new Problem("番剧信息缺少 result。");
            JSONObject found=null;
            JSONArray eps=result.optJSONArray("episodes");
            int position=0;
            int foundNumber=1;
            for(int i=0;eps!=null && i<eps.length();i++) {
                JSONObject row=eps.optJSONObject(i);
                if(row==null)continue;
                position++;
                if(row.optLong("id",0L)==epId) { found=row; foundNumber=position; break; }
            }
            if(found==null)found=result.optJSONObject("ep");
            if(found==null || found.optLong("id",epId)!=epId)
                throw new Problem("未找到指定番剧集信息。");
            long cid=found.optLong("cid",0L);
            String bvid=found.optString("bvid","");
            long dur=found.optLong("duration",0L)/1000L;
            String title=found.optString("long_title","").trim();
            if(title.isEmpty())title=found.optString("title","");
            String pic=found.optString("cover",found.optString("square_cover",""));
            if(cid<=0) {
                // Stream endpoint still accepts ep_id alone; represent missing cid with safe placeholder outside Part.
                return null;
            }
            return new Part(foundNumber,cid,title,dur,bvid,1,pic);
        } finally { c.disconnect(); }
    }
    static Stream stream(Video v,Part p,int requested,android.net.Network network,java.util.function.BooleanSupplier cancelled)throws Exception {
        int quality=requested==0?64:requested;
        String query="player/playurl?bvid="+p.bvid+"&cid="+p.cid+"&qn="+quality+"&fnval=";
        Stream single=null;
        try {
            single=new Stream(request(query+"0",v.ref(p),network,cancelled));
        } catch(Problem | JSONException ignored){}
        if(Thread.currentThread().isInterrupted() || (cancelled!=null && cancelled.getAsBoolean()))throw new InterruptedIOException();
        if(single==null) {
            try {
                single=new Stream(request(query+"1",v.ref(p),network,cancelled));
            } catch(Problem | JSONException ignored){}
            if(Thread.currentThread().isInterrupted() || (cancelled!=null && cancelled.getAsBoolean()))throw new InterruptedIOException();
        }
        try {
            Stream dash=new Stream(request(query+"16",v.ref(p),network,cancelled),requested);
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
