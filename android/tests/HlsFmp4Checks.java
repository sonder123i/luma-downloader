package app.link.mobile;

import java.util.ArrayList;
import java.util.List;
import static app.link.mobile.HlsFmp4Plan.*;

public final class HlsFmp4Checks {
    private static int passed;
    private static final String HEADER = "#EXTM3U\n";
    private static final String END = "#EXT-X-ENDLIST\n";
    private static final String ONE = "#EXTINF:1,\na.ts\n";
    private static final String MAP = "#EXT-X-MAP:URI=\"init.mp4\"\n";
    private static final String FRAG = "#EXTINF:2.5,\nchunk.m4s\n";
    private static final String CUT = "#EXT-X-DISCONTINUITY\n";
    private static final String KEY = "#EXT-X-KEY:METHOD=AES-128,URI=\"https://keys.example/key?q=privateMarker,2\"";
    private static final String HEX = "0123456789abcdef0123456789abcdef";

    private static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
        passed++;
    }

    private static Fmp4Plan vod(String body) {
        return parse(HEADER + body + END, List.of(), null);
    }

    private static void reject(String text, String reason) {
        try {
            parse(text, List.of(), null);
            throw new AssertionError("Unexpected acceptance at check " + (passed + 1));
        } catch (IllegalArgumentException e) {
            String message = e.getMessage();
            check(message != null && !message.isEmpty() && message.contains(reason)
                    && !message.contains("privateMarker") && e.getCause() == null, "safe rejection " + passed);
        }
    }

    private static void invalid(String body) { reject(HEADER + body + END, ""); }

    private static void immutable(Runnable edit) {
        try {
            edit.run();
            throw new AssertionError("mutable plan");
        } catch (UnsupportedOperationException expected) { passed++; }
    }

    private static void playlists() {
        for (String input : new String[]{null, "", " ", ONE + END, "#comment\n" + HEADER + ONE + END,
                "#EXTM3U-extra\n" + ONE + END, "\uFEFF#M3U\n" + ONE + END}) reject(input, "");
        reject(HEADER + ONE, "直播");
        reject(HEADER + MAP + FRAG, "直播");
        reject(HEADER + "#EXT-X-STREAM-INF:BANDWIDTH=10\nchild.m3u8", "请输入具体码率的媒体子清单");
        reject(HEADER + "#EXT-X-I-FRAME-STREAM-INF:URI=\"a\"\n", "主清单");
        Fmp4Plan ts = parse("\uFEFF \r\n #EXTM3U \r\n#FOO\n#EXT-X-VERSION:3\n"
                + "#EXT-X-PLAYLIST-TYPE:VOD\n#EXT-X-TARGETDURATION:5\n#EXT-X-MEDIA-SEQUENCE:83\n"
                + "#EXTINF:4.1,title,more\n#comment\n path/a.ts \n\n#EXTINF:0.2,\rhttps://cdn.example/b.ts\n"
                + END + "#done", null, null);
        check(ts.mode() == Mode.TS, "TS");
        check(ts.mediaSequence() == 83, "start");
        check(ts.segments().size() == 2, "count");
        check(ts.segments().get(0).sequence() == 83, "first index");
        check(ts.segments().get(1).sequence() == 84, "last index");
        check(ts.segments().get(0).uri().equals("path/a.ts"), "relative");
        check(ts.segments().get(1).uri().equals("https://cdn.example/b.ts"), "https");
        check(ts.segments().get(0).durationSec() == 4.1, "first duration");
        check(ts.segments().get(1).durationSec() == 0.2, "last duration");
        check(Math.abs(ts.totalDurationSec() - 4.3) < 1e-9, "sum");
        check(ts.discontinuityCount() == 0, "continuous");
        check(ts.segments().get(0).initMap() == null, "no map");
        check(ts.segments().get(1).range() == null, "whole object");
        check(vod(ONE).mediaSequence() == 0, "default sequence");
        immutable(() -> ts.segments().clear());
        for (String bad : List.of("", "orphan.ts\n", "#EXTINF:3,\n", "#EXTINF:2\nb\n",
                "#EXTINF:1,\n" + ONE, "#EXTINF:2,\n" + CUT + "a\n", ONE + "extra.ts\n",
                ONE + END, ONE + END + ONE, ONE + CUT, "#EXT-X-GAP\n" + ONE,
                "#EXT-X-UNKNOWN:x\n" + ONE, "#EXT-X-PLAYLIST-TYPE:LIVE\n" + ONE,
                ONE + "#EXT-X-MEDIA-SEQUENCE:4\n", "#EXT-X-MEDIA-SEQUENCE:1\n#EXT-X-MEDIA-SEQUENCE:2\n" + ONE,
                "#EXT-X-MEDIA-SEQUENCE:9223372036854775807\n" + ONE + ONE)) invalid(bad);
        for (String seq : List.of("-1", "+1", "NaN", "1.0", "", "9223372036854775808"))
            invalid("#EXT-X-MEDIA-SEQUENCE:" + seq + "\n" + ONE);
        for (String duration : List.of("0", "-1", "0.0", "Infinity", "NaN", "1e3", "1f", "", "1.2.3", "9".repeat(310)))
            invalid("#EXTINF:" + duration + ",\na\n");
        invalid(ONE.repeat(MAX_SEGMENTS + 1));
    }

    private static String ranged(String spec, String file) {
        return "#EXTINF:2,\n#EXT-X-BYTERANGE:" + spec + "\n" + file + "\n";
    }

    private static void fragments() {
        String init = "#EXT-X-MAP:URI=\"file.mp4?x=1,2\",BYTERANGE=\"90@5\"\n";
        String file = "file.mp4?x=1,2";
        String first = ranged("100@95", file);
        Fmp4Plan plan = vod(init + first + ranged("7", file) + CUT + ranged("10", file)
                + CUT + MAP + FRAG);
        List<Segment> s = plan.segments();
        check(plan.mode() == Mode.FMP4, "CMAF");
        check(plan.discontinuityCount() == 2, "cut count");
        check(s.size() == 4, "fragments");
        check(s.get(0).initMap().uri().equals(file), "quoted comma");
        check(s.get(0).initMap().range().equals(new ByteRange(5, 90)), "map range");
        check(s.get(0).range().equals(new ByteRange(95, 100)), "explicit offset");
        check(s.get(1).range().equals(new ByteRange(195, 7)), "implicit offset");
        check(s.get(2).range().equals(new ByteRange(202, 10)), "chained offset");
        check(s.get(0).discontinuityGroup() == 0, "initial group");
        check(s.get(1).discontinuityGroup() == 0, "same group");
        check(s.get(2).discontinuityGroup() == 1, "next group");
        check(s.get(3).discontinuityGroup() == 2, "last group");
        check(s.get(1).initMap() == s.get(0).initMap(), "inherit map");
        check(s.get(2).initMap() == s.get(0).initMap(), "inherit across cut");
        check(s.get(3).initMap().uri().equals("init.mp4"), "new map");
        check(s.get(3).initMap().range() == null, "full map");
        check(plan.totalDurationSec() == 8.5, "timeline");
        check(vod("#EXT-X-BYTERANGE:7@0\n" + ONE).segments().get(0).range().start() == 0, "range before EXTINF");
        check(vod(MAP + FRAG + MAP + FRAG).segments().size() == 2, "repeat same map");
        for (String spec : List.of("1", "0@0", "-1@4", "1@-1", "1@", "@1", "2@0@1", "1.5@0",
                "x@3", "1@9223372036854775807", "9223372036854775808@0", "")) {
            invalid(ranged(spec, file));
            invalid("#EXT-X-MAP:URI=\"init\",BYTERANGE=\"" + spec + "\"\n" + FRAG);
        }
        invalid(init + ranged("5", file));
        invalid(first + ranged("5", "other"));
        invalid(ONE + ranged("4", "a.ts"));
        invalid(first + "#EXT-X-BYTERANGE:2@1\n");
        invalid("#EXT-X-BYTERANGE:1@0\n" + first);
        invalid(ONE + MAP + FRAG);
        invalid(ONE + CUT + MAP + FRAG);
        invalid(init + FRAG + MAP + FRAG);
        invalid(MAP + FRAG + CUT + MAP);
        invalid("#EXT-X-MAP:BYTERANGE=\"1@0\"\n" + FRAG);
        invalid("#EXT-X-MAP:URI=init.mp4\n" + FRAG);
        invalid("#EXT-X-MAP:URI=\"init\",BYTERANGE=2@1\n" + FRAG);
        invalid(MAP + FRAG + "#EXTINF:3,\n");
    }

    private static void addresses() {
        for (String uri : List.of("../file", "a/../b", "a/%2E%2e/b", "%252e%252e/file", "x\\y", "x%5cy",
                "javascript:alert(1)", "JaVaScRiPt:x", "data:text/plain,a", "file:///tmp/x",
                "a\tb", "a%00b", "a%0db", "a\u0001b", "a\u0001", "//cdn.example/a", "https:///a",
                "http://cdn.example/a", "https://user@cdn.example/a", "https://localhost/a",
                "https://127.0.0.1/a", "https://127.1/a", "https://2130706433/a", "https://0x7f000001/a",
                "https://10.1.1.1/a", "https://172.16.1.1/a", "https://192.168.1.1/a",
                "https://169.254.1.1/a", "https://[::1]/a", "https://[fc00::1]/a",
                "https://[::ffff:127.0.0.1]/a", "https://cdn.example:65536/a", "x%ZZ")) {
            invalid("#EXTINF:1,\n" + uri + "\n");
            invalid("#EXT-X-MAP:URI=\"" + uri + "\"\n" + FRAG);
        }
        check(vod("#EXTINF:1,\nfolder/part..1.ts?q=1,2\n").segments().size() == 1, "valid filename");
    }

    private static void encryption() {
        String encrypted = KEY + ",IV=0X" + HEX + "\n";
        Fmp4Plan plan = vod(encrypted + MAP + FRAG + FRAG + "#EXT-X-KEY:METHOD=NONE\n" + FRAG);
        Segment first = plan.segments().get(0);
        check(first.key().method().equals("AES-128"), "AES");
        check(first.key().iv().equals("0x0123456789ABCDEF0123456789ABCDEF"), "normalized IV");
        check(first.key().uri().equals("https://keys.example/key?q=privateMarker,2"), "key comma");
        check(first.key().equals(first.initMap().key()), "map encryption");
        check(plan.segments().get(1).key().equals(first.key()), "key inheritance");
        check(plan.segments().get(2).key().method().equals("NONE"), "clear key");
        check(plan.segments().get(2).key().uri() == null, "no stale key");
        check(vod(KEY + "\n" + ONE).segments().get(0).key().iv() == null, "sequence-derived IV");
        for (Object item : List.of(plan, first, first.key(), first.initMap(), plan.segments()))
            check(!item.toString().contains("privateMarker"), "redaction");
        for (String method : List.of("SAMPLE-AES", "SAMPLE-AES-CTR", "SAMPLE-AES-CENC", "FairPlay", "NONE", ""))
            invalid(KEY.replace("AES-128", method) + "\n" + ONE);
        for (String uri : List.of("http://keys.example/k", "https://user@keys.example/k", "skd://keys.example/k",
                "key.bin", "https:///k", "https://127.0.0.1/k", ""))
            invalid("#EXT-X-KEY:METHOD=AES-128,URI=\"" + uri + "\"\n" + ONE);
        for (String iv : List.of(HEX, "0x", "0x12", "0x" + HEX + "0", "0xg" + HEX.substring(1)))
            invalid(KEY + ",IV=" + iv + "\n" + ONE);
        for (String suffix : List.of(",", ",METHOD=NONE", ",URI=\"a\"", ",KEYFORMAT=\"com.widevine\"",
                ",KEYFORMAT=\"com.apple.streamingkeydelivery\"", ",IV", ",,IV=0x" + HEX))
            invalid(KEY + suffix + "\n" + ONE);
        invalid("#EXT-X-KEY:METHOD=AES-128\n" + ONE);
        invalid(KEY.substring(0, KEY.length() - 1) + "\n" + ONE);
        invalid(KEY + "\n" + MAP + FRAG);
    }

    private static void audio() {
        AudioTrack bad = new AudioTrack("g", "zh", "../bad");
        AudioTrack zh = new AudioTrack("g", "zh", "audio.m3u8?q=privateMarker");
        List<AudioTrack> external = new ArrayList<>(List.of(bad, zh));
        String declaration = "#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID=\"g\",LANGUAGE=\"en\",URI=\"en.m3u8?x=1,2\"\n";
        Fmp4Plan main = parse(HEADER + declaration + ONE + ONE + END, external, "ZH");
        external.clear();
        check(main.audioTracks().size() == 2, "copied valid candidates");
        check(main.audioTracks().get(0).uri().equals("en.m3u8?x=1,2"), "audio URI");
        check(main.audioTracks().get(0).groupId().equals("g"), "audio group");
        check(main.selectedAudio().track().equals(zh), "preferred language");
        check(main.selectedAudio().explanation().contains("已匹配"), "selection explanation");
        check(!main.selectedAudio().toString().contains("privateMarker"), "track privacy");
        AudioSelection fallback = selectAudioTrack(main.audioTracks(), "zh-CN");
        check(fallback.track().language().equals("en"), "exact match only");
        check(fallback.explanation().contains("首条"), "fallback explanation");
        check(selectAudioTrack(List.of(bad, zh), null).track().equals(zh), "skip invalid");
        check(selectAudioTrack(List.of(bad), "zh").track() == null, "no valid candidates");
        immutable(() -> main.audioTracks().add(zh));
        AudioPairCheck shortPair = validateAudioPairing(main, vod("#EXTINF:3.5,\na.aac\n"));
        check(shortPair.withinTolerance(), "inclusive floor");
        check(shortPair.toleranceSec() == 1.5, "floor");
        check(shortPair.differenceSec() == 1.5, "absolute difference");
        Fmp4Plan longer = vod("#EXTINF:200,\nv.ts\n");
        AudioPairCheck close = validateAudioPairing(longer, vod("#EXTINF:198,\na.aac\n"));
        check(close.withinTolerance(), "inclusive percent");
        check(close.toleranceSec() == 2, "one percent");
        AudioPairCheck drift = validateAudioPairing(longer, vod("#EXTINF:202.01,\na.aac\n"));
        check(!drift.withinTolerance(), "too long");
        check(drift.explanation().contains("音画时长偏差"), "warning");
        check(!validateAudioPairing(longer, main).withinTolerance(), "too short");
        reject(HEADER + declaration + "#EXTINF:1,\na.aac\n", "直播");
    }

    public static void main(String[] args) {
        playlists();
        fragments();
        addresses();
        encryption();
        audio();
        check(passed >= 110, "coverage");
        System.out.println("PASS " + passed + " HlsFmp4Checks");
    }
}
