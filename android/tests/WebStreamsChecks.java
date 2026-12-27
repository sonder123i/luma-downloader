package app.link.mobile;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.*;

final class WebStreamsChecks {
    static final String ROOT="https://media.example.org/";
    static final String VOD="#EXTM3U\n#EXTINF:4,\na.ts\n#EXTINF:3,\nb.ts\n#EXT-X-ENDLIST\n";
    static void ok(boolean value){if(!value)throw new AssertionError();}
    interface Attempt { void run()throws IOException; }
    static void reject(Attempt a)throws IOException {
        try { a.run(); throw new AssertionError("unexpected acceptance"); }
        catch(IOException expected) {}
    }
    static class Mock implements WebStreams.Session {
        Map<String,byte[]> files=new HashMap<>();
        int current,opened,closed,firstRequests;
        boolean cancel;
        public HttpURLConnection open(URI u)throws IOException{
            opened++;
            if(u.getPath().equals("/a.ts"))firstRequests++;
            byte[] data=files.get(u.getPath());
            return new HttpURLConnection(u.toURL()) {
                public void disconnect(){}
                public boolean usingProxy(){return false;}
                public void connect(){}
                public int getResponseCode(){return data==null?404:200;}
                public long getContentLengthLong(){return data.length;}
                public InputStream getInputStream(){return new ByteArrayInputStream(data);}
            };
        }
        public void close(HttpURLConnection c){closed++;}
        public void check(long bytes)throws IOException { if(cancel && current==2)throw new InterruptedIOException(); }
        public void progress(int i,int n){current=i;ok(i>=1 && i<=n);}
    }
    public static void main(String[] args)throws Exception {
        Mock m=new Mock();
        m.files.put("/page",("<script>\"<video src='x.mp4'>\"</script><!-- <video src='a.mp4'> -->"
            +"<meta content='/v.mp4?a=1&amp;b=2' property='og:video'>"
            +"<video><source src='list.m3u8'><source src='http://example.org/x.mp4'></video>")
            .getBytes(StandardCharsets.UTF_8));
        List<WebStreams.Choice> page=WebStreams.inspect(m,ROOT+"page");
        ok(page.size()==2 && page.get(0).url.equals(ROOT+"v.mp4?a=1&b=2") && page.get(1).inspectFirst);
        String json="<script type='application/ld+json'>{\"@graph\":[{\"@type\":\"VideoObject\",\"contentUrl\":\"clip.mp4\"}]}</script>";
        ok(WebStreams.page(URI.create(ROOT),json).get(0).url.equals(ROOT+"clip.mp4"));
        ok(WebStreams.page(URI.create(ROOT),json.replace("VideoObject","ImageObject")).isEmpty());
        m.files.put("/master", "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1200000,RESOLUTION=1280x720\nlist.m3u8\n".getBytes());
        WebStreams.Choice v=WebStreams.inspect(m,ROOT+"master").get(0);
        ok(!v.inspectFirst && v.label.contains("1280x720") && v.url.equals(ROOT+"list.m3u8"));
        reject(()->WebStreams.publicAddresses(new InetAddress[]{InetAddress.getByName("127.0.0.1")}));
        reject(()->WebStreams.safe(URI.create("https://foo@media.example.org/list")));
        for(String bad:new String[]{VOD.replace("#EXT-X-ENDLIST",""),VOD.replace("a.ts","#EXT-X-KEY:METHOD=AES-128\na.ts"),
                VOD.replace("a.ts","#EXT-X-DISCONTINUITY\na.ts"),VOD.replace("a.ts","http://media.example.org/a.ts"),
                VOD.replace("a.ts","a.ts\nextra.ts"),VOD.replace("4,","NaN,")})
            reject(()->HlsMini.parse(bad,ROOT,false));
        m.files.put("/list.m3u8",VOD.getBytes());
        byte[] packets=new byte[188*400];
        for(int i=0;i<packets.length;i+=188)packets[i]=0x47;
        m.files.put("/a.ts",packets);
        File f=Files.createTempFile("web-streams",".ts").toFile();
        try {
            for(byte[] invalid:new byte[][]{new byte[0],"<html>".getBytes(),Arrays.copyOf(packets,377),new byte[376]}) {
                m.files.put("/b.ts",invalid);
                reject(()->WebStreams.download(m,v.url,f));
                ok(!f.exists());
            }
            byte[] second=packets.clone();
            second[1]=42;
            m.files.put("/b.ts",second);
            m.cancel=true;
            reject(()->WebStreams.download(m,v.url,f));
            ok(!f.exists());
            m.cancel=false;
            ok(m.firstRequests==1);
            ok(WebStreams.download(m,v.url,f)==7000);
            ok(m.firstRequests==1);
            ok(f.length()==2*packets.length && Files.readAllBytes(f.toPath())[packets.length+1]==42);
            try(RandomAccessFile corrupt=new RandomAccessFile(f,"rw")){ corrupt.write(0); }
            WebStreams.download(m,v.url,f);
            ok(m.firstRequests==2 && Files.readAllBytes(f.toPath())[0]==0x47);
            m.files.put("/list.m3u8",VOD.replace("4,","5,").getBytes());
            ok(WebStreams.download(m,v.url,f)==8000 && m.firstRequests==3);
            ok(m.closed==m.opened);
        } finally {
            Files.deleteIfExists(f.toPath());
            Files.deleteIfExists(new File(f+".hls.log").toPath());
            Files.deleteIfExists(new File(f+".hls.part").toPath());
        }
        if(args.length==1) {
            File dir=new File(args[0]);
            for(String path:new String[]{"clip.m3u8","clip0.ts","clip1.ts"})
                m.files.put("/"+path,Files.readAllBytes(new File(dir,path).toPath()));
            long duration=WebStreams.download(m,ROOT+"clip.m3u8",new File(dir,"result.ts"));
            ok(m.current==2 && Math.abs(duration-2000)<100);
        }
        System.out.println("PASS WebStreams discovery, guards, ordered TS, rejection, cancellation");
    }
}
