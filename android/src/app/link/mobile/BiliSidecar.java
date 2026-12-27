package app.link.mobile;

import java.io.*;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.zip.*;

/** One public attachment per queue item. Temporary track URLs stay inside the fetch. */
final class BiliSidecar {
    interface Loader { String read(URI url) throws IOException; }
    static final class Unavailable extends IOException {}
    private static final int LIMIT=2*1024*1024;

    static String read(InputStream raw,String encoding,RunnableCheck check)throws IOException {
        Inflater inflater=null;
        try {
            InputStream in=raw;
            if("gzip".equalsIgnoreCase(encoding))in=new GZIPInputStream(raw);
            else if("deflate".equalsIgnoreCase(encoding)){
                PushbackInputStream peek=new PushbackInputStream(raw,2);
                int a=peek.read(),b=peek.read();
                if(b<0)throw new EOFException();
                peek.unread(b);peek.unread(a);
                inflater=new Inflater(!((a&15)==8 && (a*256+b)%31==0));
                in=new InflaterInputStream(peek,inflater);
            } else if(encoding!=null && !"identity".equalsIgnoreCase(encoding))throw new IOException();
            ByteArrayOutputStream out=new ByteArrayOutputStream();
            byte[] buf=new byte[16384];
            try(InputStream body=in) {
                for(int n;(n=body.read(buf))!=-1;) {
                    check.run();
                    if(out.size()+n>LIMIT)throw new IOException();
                    out.write(buf,0,n);
                }
            }
            return StandardCharsets.UTF_8.newDecoder().decode(java.nio.ByteBuffer.wrap(out.toByteArray())).toString();
        } finally {if(inflater!=null)inflater.end();}
    }
    interface RunnableCheck {void run() throws IOException;}

    private static URI track(String raw){
        try {
            URI u=URI.create(raw.startsWith("//")?"https:"+raw:raw);
            String host=u.getHost();
            if(!"https".equals(u.getScheme()) || host==null || u.getUserInfo()!=null ||
                    u.getPort()!=-1 || u.getFragment()!=null)return null;
            if(host.equals("aisubtitle.hdslb.com") || host.equals("subtitle.bilibili.com")
                    || host.equals("i0.hdslb.com") || host.equals("i1.hdslb.com")
                    || host.equals("i2.hdslb.com"))return u;
        } catch(IllegalArgumentException ignored){}
        return null;
    }

    static byte[] render(String bv,long cid,String ext,Loader loader)throws IOException {
        if(bv==null || !bv.matches("BV[A-Za-z0-9]{10}") || cid<=0 ||
                !ext.matches("srt|ass|xml"))throw new IOException();
        try {
            String output;
            if(ext.equals("srt")){
                String json=loader.read(URI.create("https://api.bilibili.com/x/player/wbi/v2?bvid="+bv+"&cid="+cid));
                BiliSubtitleJson.checkNesting(json);
                if(!(MiniJson.parse(json) instanceof Map<?,?> root) ||
                        !(root.get("code") instanceof Number code) || code.intValue()!=0 ||
                        !(root.get("data") instanceof Map<?,?> data) ||
                        !(data.get("subtitle") instanceof Map<?,?> sub) ||
                        !(sub.get("subtitles") instanceof List<?> rows))throw new Unavailable();
                Map<String,String> tracks=new LinkedHashMap<>();
                for(Object row:rows)if(row instanceof Map<?,?> item && item.get("lan") instanceof String lan &&
                        item.get("subtitle_url") instanceof String url && !lan.trim().isEmpty()){
                    URI safe=track(url);
                    if(safe!=null)tracks.putIfAbsent(lan,safe.toString());
                }
                if(tracks.isEmpty())throw new Unavailable();
                String lang=BiliSubtitleJson.selectSubtitleTrack(tracks,Arrays.asList("zh-CN","zh-Hans","zh","zh-Hant","ai-zh"));
                String url=lang==null?tracks.values().iterator().next():tracks.get(lang);
                output=BiliSubtitleJson.toSrt(loader.read(URI.create(url)));
            } else {
                String xml=loader.read(URI.create("https://comment.bilibili.com/"+cid+".xml"));
                if(xml.length()>1024*1024)throw new IOException();
                var items=BiliDanmaku.parseXml(xml);
                if(items.isEmpty())throw new Unavailable();
                output=ext.equals("xml")?xml:BiliDanmaku.toAss(items,1920,1080,100,bv);
            }
            if(output.trim().isEmpty())throw new Unavailable();
            return output.getBytes(StandardCharsets.UTF_8);
        } catch(IllegalArgumentException | ArithmeticException e){throw new IOException("附件内容无效");}
    }
}
