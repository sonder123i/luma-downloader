package app.link.mobile;

import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.Executors;

/** Pure-JVM + loopback HTTP checks for HlsMini (public unencrypted HLS parser prototype). */
public final class HlsMiniChecks {
    static int checks = 0;
    static void ok(boolean cond, String msg) {
        checks++;
        if (!cond) throw new AssertionError(msg);
    }

    static void expectReject(String text, String label) {
        try {
            HlsMini.parse(text, "https://media.example.com/live/a.m3u8", false);
            throw new AssertionError("expected rejection for " + label);
        } catch (java.io.IOException expected) {
            checks++;
        }
    }

    public static void main(String[] args) throws Exception {
        String master = "#EXTM3U\n"
                + "#EXT-X-STREAM-INF:BANDWIDTH=800000,RESOLUTION=1280x720\nres/720/index.m3u8\n"
                + "#EXT-X-STREAM-INF:BANDWIDTH=2400000,RESOLUTION=1920x1080\n1080.m3u8\n";
        HlsMini.Playlist mp = HlsMini.parse(master, "https://media.example.com/live/master.m3u8", false);
        ok(mp.master && mp.variants.size() == 2, "master variants count");
        ok("https://media.example.com/live/res/720/index.m3u8".equals(mp.variants.get(0).uri), "relative variant resolved");
        ok(mp.variants.get(1).bandwidth == 2400000, "variant bandwidth parsed");
        String audioOnly="#EXT-X-STREAM-INF:BANDWIDTH=41457,CODECS=\"mp4a.40.2\"\naudio.m3u8\n";
        String mixed="#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=232370,CODECS=\"mp4a.40.2, avc1.4d4015\"\nvideo.m3u8\n"+audioOnly;
        ok(HlsMini.parse(mixed,"https://media.example.com/index.m3u8",false).variants.size()==1,"exclude audio-only fallback");
        expectReject("#EXTM3U\n"+audioOnly,"audio only");

        String media = "#EXTM3U\n#EXT-X-TARGETDURATION:10\n#EXT-X-KEY:METHOD=NONE\n"
                + "#EXTINF:10.0,\nseg0.ts\n#EXTINF:9.5,\nseg1.ts\n#EXTINF:5.0,\nseg2.ts\n#EXT-X-ENDLIST\n";
        HlsMini.Playlist mp2 = HlsMini.parse(media, "https://media.example.com/live/index.m3u8", false);
        ok(!mp2.master && mp2.segments.size() == 3, "media segments count 3");
        ok("https://media.example.com/live/seg0.ts".equals(mp2.segments.get(0)), "relative segment resolved");

        expectReject("#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI=\"https://example.com/k\"\n#EXTINF:10,\na.ts\n", "AES-128 refused");
        expectReject("#EXTM3U\n#EXT-X-KEY:METHOD=SAMPLE-AES-CTR\n#EXTINF:10,\na.ts\n", "SAMPLE-AES refused");
        expectReject("#EXTM3U\n#EXT-X-SESSION-KEY:METHOD=SAMPLE-AES,URI=\"skd://k\"\n#EXTINF:10,\na.ts\n", "DRM session key refused");
        expectReject("#EXTM3U\n#EXT-X-MAP:URI=\"init.mp4\"\n#EXTINF:10,\na.m4s\n", "fMP4 map refused");
        expectReject("#EXTM3U\n#EXT-X-BYTERANGE:1000@0\n#EXTINF:10,\na.ts\n", "byterange refused");
        expectReject("#EXTM3U\n#EXTINF:10,\nhttp://media.example.com/a.ts\n", "non-https segment refused");
        expectReject("#EXTM3U\n#EXTINF:10,\nhttps://192.168.1.5/a.ts\n", "private IP segment refused");
        expectReject("<html>not playlist</html>", "non-m3u8 html refused");

        // Real loopback fetch + parse; loopback HTTP allowed ONLY with explicit test flag
        HttpServer srv = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        srv.setExecutor(Executors.newSingleThreadExecutor(r -> {
            Thread t = new Thread(r, "hls-test-http"); t.setDaemon(true); return t;
        }));
        srv.createContext("/list.m3u8", ex -> {
            byte[] body = media.getBytes(StandardCharsets.UTF_8);
            ex.getResponseHeaders().add("Content-Type", "application/vnd.apple.mpegurl");
            ex.sendResponseHeaders(200, body.length);
            ex.getResponseBody().write(body);
            ex.close();
        });
        srv.start();
        try {
            String url = "http://127.0.0.1:" + srv.getAddress().getPort() + "/list.m3u8";
            HlsMini.Playlist fetched = HlsMini.fetchAndParse(url, true);
            ok(fetched.segments.size() == 3, "loopback fetched 3 segments");
            boolean blockedWithoutFlag = false;
            try { HlsMini.fetchAndParse(url, false); }
            catch (HlsMini.UnsupportedException e) { blockedWithoutFlag = true; }
            ok(blockedWithoutFlag, "loopback http rejected when allowLoopbackHttp=false");
        } finally {
            srv.stop(0);
        }
        System.out.println("PASS HlsMiniChecks " + checks + " checks");
    }
}
