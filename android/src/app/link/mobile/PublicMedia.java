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
    static final int DASH_4K_FNVAL = 16 | 128;
    static final int AUTO_DASH_QN = 120;
    static final long STREAM_SWITCH_TTL_MS = 5L * 60L * 1000L;
    private static final long WBI_TTL_MS = 10L * 60L * 1000L;
    private static final int[] WBI_MIXIN_TAB = {
        46,47,18,2,53,8,23,32,15,50,10,31,58,3,45,35,
        27,43,5,49,33,9,42,19,29,28,14,39,12,38,41,13,
        37,48,7,16,24,55,40,61,26,17,0,1,60,51,30,4,
        22,25,54,21,56,59,6,63,57,62,11,36,20,34,44,52
    };
    private static String wbiImgKey;
    private static String wbiSubKey;
    private static long wbiFetchedAtMs, wbiEpoch;

    static String qualityLabel(int q) {
        switch(q) {
            case 120: return "超清 4K";
            case 116: return "高清 1080P60";
            case 112: return "高清 1080P+";
            case 80: return "高清 1080P";
            case 64: return "高清 720P";
            case 32: return "清晰 480P";
            case 16: return "流畅 360P";
            default: return "画质 "+q;
        }
    }
    static String dashPlayurlPath(String bvid,long cid,int requested) {
        int qn=requested>0?requested:AUTO_DASH_QN;
        return "player/playurl?bvid="+bvid+"&cid="+cid+"&qn="+qn+"&fnver=0&fnval="+DASH_4K_FNVAL+"&fourk=1";
    }
    static String wbiMixinKey(String imgKey,String subKey) {
        String combined=(imgKey==null?"":imgKey.trim())+(subKey==null?"":subKey.trim());
        if(combined.length()<64)throw new IllegalArgumentException("WBI key too short");
        StringBuilder out=new StringBuilder(32);
        for(int i=0;i<32;i++)out.append(combined.charAt(WBI_MIXIN_TAB[i]));
        return out.toString();
    }
    private static String md5Hex(String text) {
        try {
            byte[] digest=java.security.MessageDigest.getInstance("MD5").digest(text.getBytes(StandardCharsets.UTF_8));
            char[] hex=new char[digest.length*2];
            char[] alphabet="0123456789abcdef".toCharArray();
            for(int i=0;i<digest.length;i++) {
                int v=digest[i]&0xff;
                hex[i*2]=alphabet[v>>>4];
                hex[i*2+1]=alphabet[v&0x0f];
            }
            return new String(hex);
        } catch(java.security.NoSuchAlgorithmException missing) {
            throw new IllegalStateException("MD5 unavailable",missing);
        }
    }
    static String wbiDashPlayurlPath(String bvid,long cid,int requested,String imgKey,String subKey,long wtsSec) {
        if(bvid==null || !bvid.matches("BV[A-Za-z0-9]{10}"))throw new IllegalArgumentException("invalid bvid");
        int qn=requested>0?requested:AUTO_DASH_QN;
        String query="bvid="+bvid+"&cid="+cid+"&fnval="+DASH_4K_FNVAL+"&fnver=0&fourk=1&qn="+qn+"&wts="+wtsSec;
        return "player/wbi/playurl?"+query+"&w_rid="+md5Hex(query+wbiMixinKey(imgKey,subKey));
    }
    private static String wbiKeyFromUrl(String rawUrl) {
        if(rawUrl==null || rawUrl.trim().isEmpty())return null;
        try {
            URI uri=URI.create(rawUrl.trim());
            String host=uri.getHost()==null?"":uri.getHost().toLowerCase(Locale.ROOT);
            int port=uri.getPort();
            if(!"https".equalsIgnoreCase(uri.getScheme()) || uri.getRawUserInfo()!=null
                    || (port!=-1 && port!=443)
                    || !(host.equals("hdslb.com") || host.endsWith(".hdslb.com")))return null;
            String path=uri.getPath();
            if(path==null || path.isEmpty())return null;
            int slash=path.lastIndexOf('/');
            String name=slash>=0?path.substring(slash+1):path;
            int dot=name.lastIndexOf('.');
            String stem=dot>0?name.substring(0,dot):name;
            return stem.length()>=32 && stem.matches("[A-Za-z0-9]+")?stem:null;
        } catch(IllegalArgumentException bad) {
            return null;
        }
    }
    static String[] parseWbiKeys(JSONObject navReply) {
        if(navReply==null)return null;
        int code=navReply.optInt("code",-999);
        if(code!=0 && code!=-101)return null;
        JSONObject data=navReply.optJSONObject("data");
        JSONObject wbiImg=data==null?null:data.optJSONObject("wbi_img");
        if(wbiImg==null)return null;
        String img=wbiKeyFromUrl(wbiImg.optString("img_url",""));
        String sub=wbiKeyFromUrl(wbiImg.optString("sub_url",""));
        if(img==null || sub==null)return null;
        return new String[]{img,sub};
    }
    static synchronized void clearWbiCache() {
        wbiImgKey=null;
        wbiSubKey=null;
        wbiFetchedAtMs=0L;
        wbiEpoch=-1L;
    }
    static synchronized String[] cacheWbiKeys(long epoch,String[] keys) {
        if(keys==null || epoch!=SiteAuth.epoch(SiteAuth.Site.BILI))return null;
        wbiImgKey=keys[0];
        wbiSubKey=keys[1];
        wbiEpoch=epoch;
        wbiFetchedAtMs=System.currentTimeMillis();
        return keys;
    }
    private static String[] fetchWbiKeys(String ref,android.net.Network network,
                                         java.util.function.BooleanSupplier cancelled)throws InterruptedIOException {
        final long epoch;
        synchronized(PublicMedia.class) {
            epoch=SiteAuth.epoch(SiteAuth.Site.BILI);
            long now=System.currentTimeMillis();
            if(wbiEpoch==epoch && wbiImgKey!=null && wbiSubKey!=null && now-wbiFetchedAtMs>=0L && now-wbiFetchedAtMs<WBI_TTL_MS) {
                return new String[]{wbiImgKey,wbiSubKey};
            }
        }
        if(Thread.currentThread().isInterrupted() || (cancelled!=null && cancelled.getAsBoolean()))
            throw new InterruptedIOException("cancelled");
        HttpURLConnection c=null;
        try {
            c=connect(network,URI.create(API+"web-interface/nav"),ref);
            if(cancelled!=null && cancelled.getAsBoolean())throw new InterruptedIOException("cancelled");
            int status=c.getResponseCode();
            if(status!=200)return null;
            ByteArrayOutputStream bytes=new ByteArrayOutputStream();
            try(InputStream input=c.getInputStream()) {
                byte[] buf=new byte[8192];
                for(int n;(n=input.read(buf))!=-1;) {
                    if(cancelled!=null && cancelled.getAsBoolean())throw new InterruptedIOException("cancelled");
                    if(bytes.size()+n>1048576)return null;
                    bytes.write(buf,0,n);
                }
            }
            String[] keys=parseWbiKeys(new JSONObject(bytes.toString(StandardCharsets.UTF_8.name())));
            return cacheWbiKeys(epoch,keys);
        } catch(InterruptedIOException stop) {
            if(isCancellationException(stop,cancelled))throw stop;
            return null;
        } catch(IOException | JSONException | SecurityException ignored) {
            return null;
        } finally {
            if(c!=null)c.disconnect();
        }
    }
    static final long STREAM_FALLBACK_BUDGET_MS=25000L;
    static boolean isCancelled(java.util.function.BooleanSupplier cancelled) {
        return Thread.currentThread().isInterrupted() || (cancelled!=null && cancelled.getAsBoolean());
    }
    static boolean isCancellationException(InterruptedIOException stop,java.util.function.BooleanSupplier cancelled) {
        if(isCancelled(cancelled))return true;
        return !(stop instanceof java.net.SocketTimeoutException);
    }
    interface ApiTransport {
        String[] wbiKeys(String referer)throws Exception;
        JSONObject request(String path,String referer)throws Exception;
    }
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
    static long estimateDashBytes(long videoBw,long audioBw,long durationSec) {
        if(durationSec<=0L || videoBw<=0L)return -1L;
        double bytes=((double)videoBw+Math.max(0L,audioBw))*(double)durationSec/8.0;
        if(!Double.isFinite(bytes) || bytes<1.0 || bytes>(double)Long.MAX_VALUE)return -1L;
        return (long)bytes;
    }
    private static final class DashTrack {
        final List<String> urls;
        final String codec;
        final long bandwidth;
        DashTrack(List<String> urls,String codec,long bandwidth) {
            this.urls=Collections.unmodifiableList(new ArrayList<>(urls));
            this.codec=codec;
            this.bandwidth=Math.max(0L,bandwidth);
        }
    }
    static final class Stream {
        final LinkedHashMap<Integer,String> choices=new LinkedHashMap<>();
        final LinkedHashMap<Integer,String> lockedChoices=new LinkedHashMap<>();
        final LinkedHashMap<Integer,String> unsupportedCodecChoices=new LinkedHashMap<>();
        final int quality;
        final String url;
        String audio;
        final long size;
        final long estimatedBytes;
        final String videoCodec;
        final long fetchedAtMs;
        final List<String> videoAlternates = new ArrayList<>();
        final List<String> audioAlternates = new ArrayList<>();
        private final Map<Integer,DashTrack> dashTracks;
        private final long dashDurationSec;
        private final long audioBandwidth;

        private Stream(Stream src,int targetQuality,DashTrack track) {
            this.choices.putAll(src.choices);
            this.lockedChoices.putAll(src.lockedChoices);
            this.unsupportedCodecChoices.putAll(src.unsupportedCodecChoices);
            this.quality=targetQuality;
            this.url=track.urls.get(0);
            this.videoAlternates.addAll(track.urls.subList(1,track.urls.size()));
            this.audio=src.audio;
            this.audioAlternates.addAll(src.audioAlternates);
            this.size=-1L;
            this.videoCodec=track.codec;
            this.fetchedAtMs=src.fetchedAtMs;
            this.dashTracks=src.dashTracks;
            this.dashDurationSec=src.dashDurationSec;
            this.audioBandwidth=src.audioBandwidth;
            this.estimatedBytes=estimateDashBytes(track.bandwidth,src.audioBandwidth,src.dashDurationSec);
        }
        Stream switchQuality(int targetQuality) {
            return switchQuality(targetQuality,System.currentTimeMillis());
        }
        Stream switchQuality(int targetQuality,long nowMs) {
            if(dashTracks.isEmpty() || audio==null || !dashTracks.containsKey(targetQuality))return null;
            if(nowMs-fetchedAtMs<0L || nowMs-fetchedAtMs>=STREAM_SWITCH_TTL_MS)return null;
            return new Stream(this,targetQuality,dashTracks.get(targetQuality));
        }
        Stream(JSONObject data)throws Exception {this(data,0);}
        Stream(JSONObject data,int requested)throws Exception {
            this.fetchedAtMs=System.currentTimeMillis();
            int reported=data.getInt("quality");
            JSONArray ids=data.optJSONArray("accept_quality"), labels=data.optJSONArray("accept_description");
            if(ids!=null)for(int i=0;i<ids.length();i++) {
                int q=ids.getInt(i);
                if(q>0) {
                    String rawLabel=(labels==null || i>=labels.length() || labels.isNull(i))?"":labels.optString(i,"").trim();
                    choices.put(q,rawLabel.isEmpty()?qualityLabel(q):rawLabel);
                }
            }
            if(!choices.containsKey(reported))choices.put(reported,qualityLabel(reported));
            JSONObject dash=data.optJSONObject("dash");
            if(dash!=null) {
                Map<Integer,DashTrack> avcTracks=new LinkedHashMap<>();
                Map<Integer,DashTrack> hevcTracks=new LinkedHashMap<>();
                LinkedHashSet<Integer> unsupportedTrackIds=new LinkedHashSet<>();
                JSONArray tracks=dash.getJSONArray("video");
                for(int i=0;i<tracks.length();i++) {
                    JSONObject t=tracks.getJSONObject(i);
                    String codecs=t.optString("codecs");
                    int id=t.optInt("id");
                    if(id<=0)continue;
                    List<String> cands=trackCandidates(t);
                    if(cands.isEmpty())continue;
                    long bw=t.optLong("bandwidth",0L);
                    if(codecs.startsWith("avc1")) {
                        avcTracks.putIfAbsent(id,new DashTrack(cands,"H.264",bw));
                    } else if(codecs.startsWith("hev1") || codecs.startsWith("hvc1")) {
                        hevcTracks.putIfAbsent(id,new DashTrack(cands,"H.265",bw));
                    } else {
                        unsupportedTrackIds.add(id);
                    }
                }
                // Prefer AVC per quality. Never mix codecs in a byte-range failover list.
                Map<Integer,DashTrack> videos=new LinkedHashMap<>(avcTracks);
                hevcTracks.forEach(videos::putIfAbsent);
                LinkedHashMap<Integer,String> allChoices=new LinkedHashMap<>(choices);
                choices.keySet().retainAll(videos.keySet());
                for(int q:videos.keySet())choices.putIfAbsent(q,qualityLabel(q));
                if(videos.isEmpty())throw new Problem("当前没有兼容的 H.264 / H.265 视频轨道。");
                Map<Integer,String> sortedChoices=new TreeMap<>(Collections.reverseOrder());
                sortedChoices.putAll(choices);
                choices.clear();
                choices.putAll(sortedChoices);
                int maxAvail=Collections.max(videos.keySet());
                Map<Integer,String> unsupported=new TreeMap<>(Collections.reverseOrder());
                for(int q:unsupportedTrackIds) {
                    if(!videos.containsKey(q)) {
                        String lbl=allChoices.getOrDefault(q,qualityLabel(q));
                        unsupported.put(q,lbl);
                    }
                }
                unsupportedCodecChoices.putAll(unsupported);
                Map<Integer,String> locked=new TreeMap<>(Collections.reverseOrder());
                for(Map.Entry<Integer,String> entry:allChoices.entrySet()) {
                    int q=entry.getKey();
                    if(!videos.containsKey(q) && !unsupported.containsKey(q) && q>maxAvail)locked.put(q,entry.getValue());
                }
                lockedChoices.putAll(locked);
                quality=videos.containsKey(requested)?requested:videos.containsKey(reported)?reported:maxAvail;
                DashTrack selected=videos.get(quality);
                url=selected.urls.get(0);
                videoAlternates.addAll(selected.urls.subList(1,selected.urls.size()));
                size=-1;
                videoCodec=selected.codec;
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
                long dur=dash.optLong("duration",0L);
                if(dur<=0L)dur=data.optLong("timelength",0L)/1000L;
                this.dashDurationSec=Math.max(0L,dur);
                this.audioBandwidth=best>0L?best:0L;
                this.estimatedBytes=estimateDashBytes(selected.bandwidth,this.audioBandwidth,this.dashDurationSec);
                this.dashTracks=Collections.unmodifiableMap(videos);
                return;
            }
            quality=reported;
            JSONArray d=data.optJSONArray("durl");
            String fmt=data.optString("format");
            if(d==null || d.length()!=1 || !(fmt!=null && (fmt.equals("mp4") || fmt.equals("hdmp4") || fmt.startsWith("mp4"))))
                throw new Problem("此分集未提供可用的单文件 MP4 或兼容音画轨道。");
            JSONObject file=d.getJSONObject(0);
            url=file.getString("url");size=file.optLong("size",-1);
            estimatedBytes=-1L;
            videoCodec="";
            dashTracks=Collections.emptyMap();
            dashDurationSec=0L;
            audioBandwidth=0L;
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
        if(selected!=dash && !dash.lockedChoices.isEmpty()) {
            selected.lockedChoices.putAll(dash.lockedChoices);
        }
        selected.lockedChoices.keySet().removeAll(options.keySet());
        return selected;
    }
    static Stream stream(Video v,Part p,int requested)throws Exception { return stream(v,p,requested,null,null); }
    static Stream streamForRecovery(Video v,Part p,RecoveryPlan plan)throws Exception {
        return streamForRecovery(v,p,plan,null,null);
    }
    /** Fetch only the compatible DASH audio track (never combined with a durl single-file MP4 without audio). */
    static Stream audioStream(Video v,Part p)throws Exception { return audioStream(v,p,null,null); }
    static Stream audioStream(Video v,Part p,android.net.Network network,java.util.function.BooleanSupplier cancelled)throws Exception {
        String query="player/playurl?bvid="+p.bvid+"&cid="+p.cid+"&qn=64&fnval=16";
        return fromDashOnly(request(query,v.ref(p),network,cancelled));
    }
    static Stream fromDashOnly(JSONObject data)throws Exception { return new Stream(data,64); }
    static String pgcRequestUrl(long epId,long cid,String bvid,int quality) {
        return pgcRequestUrl(epId,cid,bvid,quality,false);
    }
    static String pgcRequestUrl(long epId,long cid,String bvid,int quality,boolean singleFile) {
        if(epId<=0)throw new IllegalArgumentException("invalid epId");
        int fnval=singleFile?0:DASH_4K_FNVAL;
        StringBuilder sb=new StringBuilder("https://api.bilibili.com/pgc/player/web/v2/playurl?fnver=0&fnval=")
            .append(fnval).append("&qn=")
            .append(quality>0?quality:AUTO_DASH_QN);
        if(!singleFile)sb.append("&fourk=1");
        sb.append("&ep_id=").append(epId);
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
        return pgcStream(epId,cid,bvid,requested,false,network,cancelled);
    }
    static Stream pgcStreamForRecovery(long epId,long cid,String bvid,RecoveryPlan plan,
                                       android.net.Network network,
                                       java.util.function.BooleanSupplier cancelled)throws Exception {
        if(plan==null || plan.kind!=RecoveryPlan.Kind.PGC || plan.epId!=epId)
            throw new Problem("番剧恢复身份不匹配，已拒绝恢复。");
        Stream stream=pgcStream(epId,cid,bvid,plan.quality,!plan.separateAudio,network,cancelled);
        if(!plan.accepts(stream.quality,stream.audio!=null)) {
            throw new Problem(plan.separateAudio
                ?"原番剧音画分轨规格已不可用，请重新选择。"
                :"原番剧单文件规格已不可用，请重新选择。");
        }
        return stream;
    }
    private static Stream pgcStream(long epId,long cid,String bvid,int requested,boolean singleFile,
                                    android.net.Network network,
                                    java.util.function.BooleanSupplier cancelled)throws Exception {
        String endpoint=pgcRequestUrl(epId,cid,bvid,requested,singleFile);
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
            return new Stream(info,requested);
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
    private static boolean mayBeWbiRejected(String message) {
        if(message==null)return true;
        return message.contains("-403") || message.contains("-352") || message.contains("HTTP 412");
    }
    static Stream stream(Video v,Part p,int requested,android.net.Network network,java.util.function.BooleanSupplier cancelled)throws Exception {
        ApiTransport transport=new ApiTransport() {
            @Override public String[] wbiKeys(String referer)throws Exception {
                return fetchWbiKeys(referer,network,cancelled);
            }
            @Override public JSONObject request(String path,String referer)throws Exception {
                return PublicMedia.request(path,referer,network,cancelled);
            }
        };
        return stream(v,p,requested,cancelled,transport,System::currentTimeMillis,STREAM_FALLBACK_BUDGET_MS);
    }
    static Stream stream(Video v,Part p,int requested,java.util.function.BooleanSupplier cancelled,
                         ApiTransport transport,java.util.function.LongSupplier clock,long budgetMs)throws Exception {
        // Prefer DASH (WBI-signed first, then non-WBI) to avoid 1-2 extra legacy round-trips per inspect.
        long startMs=clock.getAsLong();
        String ref=v.ref(p);
        Exception dashError=null;
        if(isCancelled(cancelled))throw new InterruptedIOException("cancelled");
        String[] wbi=null;
        try {
            wbi=transport.wbiKeys(ref);
        } catch(InterruptedIOException stop) {
            if(isCancellationException(stop,cancelled))throw stop;
        } catch(IOException | JSONException | SecurityException ignored) {}
        if(wbi!=null && (budgetMs<=0 || clock.getAsLong()-startMs<budgetMs)) {
            try {
                String wbiPath=wbiDashPlayurlPath(p.bvid,p.cid,requested,wbi[0],wbi[1],clock.getAsLong()/1000L);
                return new Stream(transport.request(wbiPath,ref),requested);
            } catch(InterruptedIOException stop) {
                if(isCancellationException(stop,cancelled))throw stop;
                dashError=stop;
            } catch(IOException | JSONException err) {
                dashError=err;
                if(!(err instanceof Problem) || mayBeWbiRejected(err.getMessage()))clearWbiCache();
            }
        }
        if(isCancelled(cancelled))throw new InterruptedIOException("cancelled");
        if(budgetMs>0 && clock.getAsLong()-startMs>=budgetMs) {
            throw dashError!=null?dashError:new Problem("获取媒体流超时，请稍后重试。");
        }
        try {
            return new Stream(transport.request(dashPlayurlPath(p.bvid,p.cid,requested),ref),requested);
        } catch(InterruptedIOException stop) {
            if(isCancellationException(stop,cancelled))throw stop;
            dashError=stop;
        } catch(IOException | JSONException error) {
            dashError=error;
        }
        if(isCancelled(cancelled))throw new InterruptedIOException("cancelled");
        if(budgetMs>0 && clock.getAsLong()-startMs>=budgetMs) {
            throw dashError!=null?dashError:new Problem("获取媒体流超时，请稍后重试。");
        }
        // Fallback to legacy single-file MP4 (fnval=0 then fnval=1) when DASH is unavailable.
        int singleQuality=requested<=0?64:requested;
        String singleQuery="player/playurl?bvid="+p.bvid+"&cid="+p.cid+"&qn="+singleQuality+"&fnval=";
        for(String fnval:new String[]{"0","1"}) {
            if(isCancelled(cancelled))throw new InterruptedIOException("cancelled");
            if(budgetMs>0 && clock.getAsLong()-startMs>=budgetMs)break;
            try {
                return new Stream(transport.request(singleQuery+fnval,ref));
            } catch(InterruptedIOException stop) {
                if(isCancellationException(stop,cancelled))throw stop;
            } catch(IOException | JSONException ignored) {}
        }
        throw dashError!=null?dashError:new Problem("此分集未提供可用的单文件 MP4 或兼容音画轨道。");
    }
    /**
     * Recovery-specific stream resolution (A02): matches the original task's exact
     * track topology (single-file MP4 vs DASH separate audio) and identity first,
     * never silently splicing a different spec when both or only the other exist.
     */
    static Stream streamForRecovery(Video v,Part p,RecoveryPlan plan,
                                    android.net.Network network,
                                    java.util.function.BooleanSupplier cancelled)throws Exception {
        ApiTransport transport=new ApiTransport() {
            @Override public String[] wbiKeys(String referer)throws Exception {
                return fetchWbiKeys(referer,network,cancelled);
            }
            @Override public JSONObject request(String path,String referer)throws Exception {
                return PublicMedia.request(path,referer,network,cancelled);
            }
        };
        return streamForRecovery(v,p,plan,cancelled,transport,System::currentTimeMillis,STREAM_FALLBACK_BUDGET_MS);
    }
    static Stream streamForRecovery(Video v,Part p,RecoveryPlan plan,
                                    java.util.function.BooleanSupplier cancelled,
                                    ApiTransport transport,
                                    java.util.function.LongSupplier clock,
                                    long budgetMs)throws Exception {
        if(plan==null || plan.kind!=RecoveryPlan.Kind.BILI
                || p==null || v==null
                || !plan.bv.equals(p.bvid) || plan.cid!=p.cid) {
            throw new Problem("原分集身份不匹配，已拒绝恢复，请重新选择分集。");
        }
        long startMs=clock.getAsLong();
        String ref=v.ref(p);
        if(!plan.separateAudio) {
            // Original task was single-file MP4: query single-file endpoints ONLY (fnval=0, then fnval=1).
            String singleQuery="player/playurl?bvid="+p.bvid+"&cid="+p.cid+"&qn="+plan.quality+"&fnval=";
            Exception lastError=null;
            for(String fnval:new String[]{"0","1"}) {
                if(isCancelled(cancelled))throw new InterruptedIOException("cancelled");
                if(budgetMs>0 && clock.getAsLong()-startMs>=budgetMs)break;
                try {
                    Stream candidate=new Stream(transport.request(singleQuery+fnval,ref));
                    if(plan.accepts(candidate.quality,candidate.audio!=null)) {
                        return candidate;
                    }
                    lastError=new Problem("原单文件规格（画质 "+plan.quality+"）已不可用，请重新选择下载。");
                } catch(InterruptedIOException stop) {
                    if(isCancellationException(stop,cancelled))throw stop;
                    lastError=stop;
                } catch(IOException | JSONException err) {
                    lastError=err;
                }
            }
            if(lastError instanceof Problem)throw lastError;
            throw new Problem("原单文件规格已不可用，请重新选择下载。");
        }
        // Original task was DASH (separate audio): query DASH endpoints ONLY (WBI, then non-WBI).
        Exception lastError=null;
        if(isCancelled(cancelled))throw new InterruptedIOException("cancelled");
        String[] wbi=null;
        try {
            wbi=transport.wbiKeys(ref);
        } catch(InterruptedIOException stop) {
            if(isCancellationException(stop,cancelled))throw stop;
        } catch(IOException | JSONException | SecurityException ignored) {}
        if(wbi!=null && (budgetMs<=0 || clock.getAsLong()-startMs<budgetMs)) {
            try {
                String wbiPath=wbiDashPlayurlPath(p.bvid,p.cid,plan.quality,wbi[0],wbi[1],clock.getAsLong()/1000L);
                Stream candidate=new Stream(transport.request(wbiPath,ref),plan.quality);
                if(plan.accepts(candidate.quality,candidate.audio!=null)) {
                    return candidate;
                }
                lastError=new Problem("原音画分轨规格（画质 "+plan.quality+"）已不可用，请重新选择下载。");
            } catch(InterruptedIOException stop) {
                if(isCancellationException(stop,cancelled))throw stop;
                lastError=stop;
            } catch(IOException | JSONException err) {
                lastError=err;
                if(!(err instanceof Problem) || mayBeWbiRejected(err.getMessage()))clearWbiCache();
            }
        }
        if(isCancelled(cancelled))throw new InterruptedIOException("cancelled");
        if(budgetMs<=0 || clock.getAsLong()-startMs<budgetMs) {
            try {
                Stream candidate=new Stream(transport.request(dashPlayurlPath(p.bvid,p.cid,plan.quality),ref),plan.quality);
                if(plan.accepts(candidate.quality,candidate.audio!=null)) {
                    return candidate;
                }
                lastError=new Problem("原音画分轨规格（画质 "+plan.quality+"）已不可用，请重新选择下载。");
            } catch(InterruptedIOException stop) {
                if(isCancellationException(stop,cancelled))throw stop;
                lastError=stop;
            } catch(IOException | JSONException err) {
                lastError=err;
            }
        }
        if(lastError instanceof Problem)throw lastError;
        throw new Problem("原音画分轨规格已不可用，请重新选择下载。");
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
