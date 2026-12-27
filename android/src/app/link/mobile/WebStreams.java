package app.link.mobile;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.regex.*;

/** Public page discovery and finite MPEG-TS playlists. No cookies, script evaluation or URL persistence. */
final class WebStreams {
    interface Session {
        HttpURLConnection open(URI uri) throws IOException;
        void close(HttpURLConnection connection);
        void check(long remaining) throws IOException;
        void progress(int segment,int total) throws IOException;
    }
    static final class Choice {
        final String url,label,audio;
        final boolean hls,inspectFirst;
        Choice(URI uri,String type,boolean hls) {
            this(uri,type,hls,false);
        }
        Choice(URI uri,String type,boolean hls,boolean inspectFirst) {
            this(uri,type,hls,inspectFirst,null);
        }
        Choice(URI uri,String type,boolean hls,boolean inspectFirst,URI soundtrack) {
            audio=soundtrack==null?null:soundtrack.toString();
            url=uri.toString();
            this.inspectFirst=inspectFirst;
            label=type+" · "+uri.getHost();
            this.hls=hls;
        }
    }
    static URI safe(URI u) throws IOException {
        String h=u.getHost();
        if(!"https".equalsIgnoreCase(u.getScheme()) || h==null || u.getRawUserInfo()!=null
                || u.getPort()!=-1 && u.getPort()!=443 || u.getRawFragment()!=null
                || h.indexOf('.')<1 || h.contains(":") || h.matches("[0-9.]+")
                || u.toString().length()>8192) throw new IOException("address");
        return u;
    }
    static void publicAddresses(InetAddress[] addresses)throws IOException {
        if(addresses.length==0) throw new IOException("dns");
        for(InetAddress a:addresses) {
            byte[] b=a.getAddress();
            int x=b[0]&255,y=b[1]&255;
            if(a.isSiteLocalAddress() || a.isLoopbackAddress() || a.isLinkLocalAddress()
                    || a.isAnyLocalAddress() || a.isMulticastAddress()
                    || b.length==16 && (x&224)!=32
                    || b.length==4 && (x==0 || x>=224 || x==100 && y>=64 && y<=127
                    || x==198 && (y==18 || y==19))) throw new IOException("private");
        }
    }
    private interface Reader<T> { T read(URI base,InputStream stream,long length)throws IOException; }
    private static <T> T get(Session s,URI u,Reader<T> read)throws IOException {
        for(int hop=0;hop<=4;hop++) {
            s.check(0);
            HttpURLConnection c=s.open(safe(u));
            try {
                c.setInstanceFollowRedirects(false);
                c.setRequestProperty("Accept-Encoding","identity");
                int status=c.getResponseCode();
                if(status==301 || status==302 || status==303 || status==307 || status==308) {
                    String next=c.getHeaderField("Location");
                    if(next==null)throw new IOException("redirect");
                    try { u=u.resolve(next); } catch(IllegalArgumentException e){throw new IOException("redirect");}
                    continue;
                }
                if(status!=200 || c.getContentEncoding()!=null && !"identity".equalsIgnoreCase(c.getContentEncoding()))
                    throw new IOException("response");
                try(InputStream in=c.getInputStream()) { return read.read(u,in,c.getContentLengthLong()); }
            } finally { s.close(c); }
        }
        throw new IOException("redirect");
    }
    private static String text(Session s,InputStream in,long length)throws IOException {
        int limit=HlsMini.MAX_MANIFEST_CHARS;
        if(length>limit)throw new IOException("size");
        ByteArrayOutputStream out=new ByteArrayOutputStream();
        byte[] buf=new byte[16384];
        for(int n;(n=in.read(buf))!=-1;) {
            s.check(0);
            if(out.size()+n>limit)throw new IOException("size");
            out.write(buf,0,n);
        }
        if(length>=0 && out.size()!=length)throw new IOException("short");
        return new String(out.toByteArray(),StandardCharsets.UTF_8).replaceFirst("^\uFEFF","");
    }
    static List<Choice> inspect(Session s,String raw)throws IOException {
        return get(s,URI.create(raw),(base,in,length)->{
            String body=text(s,in,length);
            if(!body.trim().startsWith("#EXTM3U"))return page(base,body);
            HlsMini.Playlist list=HlsMini.parse(body,base.toString(),false);
            List<Choice> out=new ArrayList<>();
            if(list.master) {
                for(HlsMini.Variant v:list.variants) {
                    String res=v.resolution.matches("[0-9]{1,5}x[0-9]{1,5}")?v.resolution:"HLS";
                    out.add(new Choice(safe(URI.create(v.uri)), res+(v.bandwidth>0?" · "+v.bandwidth/1000+" kbps":""),true));
                }
            } else out.add(new Choice(base,"HLS · "+list.segments.size()+" 段",true));
            return out;
        });
    }

    // Match the desktop web_media subset: explicit HTML5 video and Open Graph video tags.
    private static final Pattern ATTR=Pattern.compile("(?i)\\s(src|property|content|type)\\s*=\\s*(?:\"([^\"]*)\"|'([^']*)'|([^\\s>]+))");
    private static void candidate(Map<String,Choice> out,URI base,String src) {
        if(src==null || out.size()>=16)return;
        try {
            URI u=safe(base.resolve(src.trim()));
            String path=u.getPath().toLowerCase(Locale.ROOT);
            boolean hls=path.endsWith(".m3u8");
            if(hls || path.endsWith(".mp4"))out.put(u.toString(),new Choice(u,hls?"HLS":"MP4",hls,hls));
        } catch(IOException|IllegalArgumentException ignored) {}
    }
    private static void structured(Map<String,Choice> out,URI base,Object value) {
        if(value instanceof List<?>) {
            for(Object row:(List<?>)value)structured(out,base,row);
        } else if(value instanceof Map<?,?>) {
            Map<?,?> obj=(Map<?,?>)value;
            if("VideoObject".equals(obj.get("@type")) && obj.get("contentUrl") instanceof String)
                candidate(out,base,(String)obj.get("contentUrl"));
            structured(out,base,obj.get("@graph"));
            structured(out,base,obj.get("video"));
        }
    }
    private static void readJson(Map<String,Choice> out,URI base,String text) {
        // Bound nesting before passing untrusted embedded data to the recursive JSON reader.
        int depth=0;
        boolean quoted=false;
        for(int i=0;i<text.length();i++) {
            char c=text.charAt(i);
            if(quoted && c=='\\'){i++;continue;}
            if(c=='"')quoted=!quoted;
            if(quoted)continue;
            if(c=='{' || c=='[') { if(++depth>32)return; }
            if(c=='}' || c==']') { if(--depth<0)return; }
        }
        if(depth!=0 || quoted)return;
        try { structured(out,base,MiniJson.parse(text)); }
        catch(IllegalArgumentException|IndexOutOfBoundsException ignored) {}
    }
    static List<Choice> page(URI base,String html) {
        Map<String,Choice> out=new LinkedHashMap<>();
        int pos=0;
        boolean video=false;
        while(out.size()<16 && (pos=html.indexOf('<',pos))>=0) {
            if(html.startsWith("<!--",pos)) {
                int end=html.indexOf("-->",pos+4);
                if(end<0)break;
                pos=end+3;
                continue;
            }
            int end=html.indexOf('>',pos);
            if(end<0)break;
            int start=pos+1;
            pos=end+1;
            if(end-start>16384)continue;
            String tag=html.substring(start,end);
            String name=tag.split("[\\s/]",2)[0].toLowerCase(Locale.ROOT);
            if(tag.equalsIgnoreCase("/video"))video=false;
            if(name.equals("script") || name.equals("style")) {
                Matcher close=Pattern.compile("(?i)</"+name+"\\s*>").matcher(html);
                if(!close.find(pos))break;
                if(name.equals("script") && close.start()-pos<=131072
                        && tag.matches("(?is).*\\stype\\s*=\\s*['\"]application/ld\\+json['\"].*"))
                    readJson(out,base,html.substring(pos,close.start()));
                pos=close.end();
                continue;
            }
            if(name.equals("video"))video=true;
            else if(!name.equals("meta") && !(name.equals("source") && video))continue;
            Matcher m=ATTR.matcher(tag);
            Map<String,String> attrs=new HashMap<>();
            while(m.find())attrs.put(m.group(1).toLowerCase(Locale.ROOT),
                m.group(2)!=null?m.group(2):m.group(3)!=null?m.group(3):m.group(4));
            if(name.equals("meta") && !attrs.getOrDefault("property","").matches("(?i)og:video(?::url|:secure_url)?"))continue;
            String src=attrs.get(name.equals("meta")?"content":"src");
            if(src!=null)candidate(out,base,src.replace("&amp;","&"));
        }
        return new ArrayList<>(out.values());
    }

    private static java.security.MessageDigest sha() {
        try {return java.security.MessageDigest.getInstance("SHA-256");}
        catch(java.security.NoSuchAlgorithmException e){throw new AssertionError(e);}
    }

    // Private journal: manifest digest followed by (end offset, segment digest).
    // A torn last record or partial TS is discarded, never a reason to trust unchecked bytes.
    private static int recover(Session s, RandomAccessFile log,RandomAccessFile out,byte[] key,
                               int total,byte[] buf)throws IOException {
        byte[] stored=new byte[32];
        long end=0;
        int count=0;
        if(log.length()>=32)log.readFully(stored);
        if(Arrays.equals(key,stored)) {
            while(count<total && log.length()-log.getFilePointer()>=40) {
                long next=log.readLong();
                log.readFully(stored);
                if(next<=end || next>out.length() || (next-end)%188!=0 || next-end>256L*1024*1024)break;
                java.security.MessageDigest hash=sha();
                for(long left=next-end;left>0;) {
                    s.check(0);
                    int n=(int)Math.min(left,buf.length);
                    out.readFully(buf,0,n);
                    hash.update(buf,0,n);
                    left-=n;
                }
                if(!Arrays.equals(stored,hash.digest()))break;
                end=next;
                count++;
            }
        }
        out.setLength(end);
        log.setLength(32+40L*count);
        log.seek(0);
        log.write(key);
        log.seek(log.length());
        return count;
    }

    static long download(Session s,String raw,File target)throws IOException {
        java.security.MessageDigest manifest=sha();
        HlsMini.Playlist list=get(s,URI.create(raw),(base,in,length)->{
            String body=text(s,in,length);
            manifest.update((base+"\n"+body).getBytes(StandardCharsets.UTF_8));
            return HlsMini.parse(body,base.toString(),false);
        });
        if(list.master)throw new IOException("select_variant");
        File part=new File(target+".hls.part"), journal=new File(target+".hls.log");
        if(target.isFile() && !part.exists() && !target.renameTo(part))throw new IOException("stage");
        try(RandomAccessFile out=new RandomAccessFile(part,"rw");
            RandomAccessFile log=new RandomAccessFile(journal,"rw")) {
            byte[] buf=new byte[65536];
            int first=recover(s,log,out,manifest.digest(),list.segments.size(),buf);
            for(int i=first;i<list.segments.size();i++) {
                s.progress(i+1,list.segments.size());
                long start=out.length();
                for(int attempt=0;;attempt++) {
                    out.setLength(start);
                    out.seek(start);
                    try {
                        java.security.MessageDigest digest=sha();
                        get(s,URI.create(list.segments.get(i)),(base,in,length)->{
                            long limit=256L*1024*1024;
                            if(length>limit)throw new IOException("size");
                            long count=0;
                            for(int n;(n=in.read(buf))!=-1;) {
                                if(count+n>limit)throw new IOException("size");
                                s.check(n);
                                for(int j=(int)((188-count%188)%188);j<n;j+=188)
                                    if(buf[j]!=0x47)throw new IOException("ts_sync");
                                out.write(buf,0,n);
                                digest.update(buf,0,n);
                                count+=n;
                            }
                            if(count<376 || count%188!=0 || length>=0 && count!=length)
                                throw new IOException("incomplete");
                            return count;
                        });
                        out.getFD().sync();
                        log.writeLong(out.length());
                        log.write(digest.digest());
                        log.getFD().sync();
                        break;
                    } catch(SocketTimeoutException | SocketException transientError) {
                        s.check(0);
                        if(attempt>=1)throw transientError;
                    }
                }
            }
        }
        s.check(0);
        if(!part.renameTo(target))throw new IOException("stage");
        return list.durationMs;
    }
}
