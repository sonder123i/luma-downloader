package app.link.mobile;

import java.net.InetAddress;
import java.net.URI;
import java.net.URISyntaxException;
import java.net.UnknownHostException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Offline input plan only. No fetch, decryption, local reuse or muxing.
 * Resolve relative references and recheck DNS and redirects at the network boundary.
 * AES metadata is not permission to pass encrypted bytes to a clear-stream muxer.
 */
public final class HlsFmp4Plan {
    private HlsFmp4Plan() {}
    public static final int MAX_SEGMENTS = 10_000;
    public enum Mode { TS, FMP4 }
    public record ByteRange(long start, long length) {}
    public record Key(String method, String uri, String iv) {
        @Override public String toString() { return "Key[redacted]"; }
    }
    private static final Key CLEAR = new Key("NONE", null, null);
    public record InitMap(String uri, ByteRange range, Key key) {
        @Override public String toString() { return "InitMap[range=" + range + "]"; }
    }
    public record Segment(long sequence, double durationSec, String uri, ByteRange range,
                          InitMap initMap, Key key, int discontinuityGroup) {
        @Override public String toString() { return "Segment[sequence=" + sequence + "]"; }
    }
    public record AudioTrack(String groupId, String language, String uri) {
        @Override public String toString() { return "AudioTrack[redacted]"; }
    }
    public record AudioSelection(AudioTrack track, String explanation) {}
    public record AudioPairCheck(boolean withinTolerance, double differenceSec,
                                 double toleranceSec, String explanation) {}
    public record Fmp4Plan(Mode mode, long mediaSequence, List<Segment> segments,
                           double totalDurationSec, int discontinuityCount,
                           List<AudioTrack> audioTracks, AudioSelection selectedAudio) {
        public Fmp4Plan {
            segments = Collections.unmodifiableList(new ArrayList<>(segments));
            audioTracks = Collections.unmodifiableList(new ArrayList<>(audioTracks));
        }
        @Override public String toString() {
            return "Fmp4Plan[mode=" + mode + ", segments=" + segments.size()
                    + ", discontinuities=" + discontinuityCount + "]";
        }
    }

    public static AudioSelection selectAudioTrack(List<AudioTrack> tracks, String preferredLanguage) {
        AudioTrack first = null;
        if (tracks != null) for (AudioTrack track : tracks) {
            if (track == null || !safeUri(track.uri(), false)) continue;
            if (first == null) first = track;
            if (preferredLanguage != null && !preferredLanguage.trim().isEmpty()
                    && preferredLanguage.trim().equalsIgnoreCase(track.language())) {
                return new AudioSelection(track, "已匹配首选语言");
            }
        }
        return new AudioSelection(first, first == null ? "没有可用的独立音轨" : "未匹配首选语言，使用首条可用音轨");
    }

    /** Compare complete media plans. Different segment boundaries are allowed. */
    public static AudioPairCheck validateAudioPairing(Fmp4Plan main, Fmp4Plan audio) {
        double diff = Math.abs(main.totalDurationSec() - audio.totalDurationSec());
        double tolerance = Math.max(1.5, main.totalDurationSec() * 0.01);
        boolean ok = diff <= tolerance;
        return new AudioPairCheck(ok, diff, tolerance,
                ok ? "音画总时长在容差内，仍需核对首尾同步" : "音画时长偏差超出容差，请检查音轨与分段完整性");
    }

    public static Fmp4Plan parse(String text, List<AudioTrack> externalAudioTracks,
                                 String preferredAudioLanguage) {
        if (text == null || text.length() > 8 * 1024 * 1024) throw bad("清单为空或过大");
        Parser parser = new Parser();
        int start = text.startsWith("\uFEFF") ? 1 : 0;
        for (int i = start; i <= text.length(); i++) {
            if (i < text.length() && text.charAt(i) != '\n' && text.charAt(i) != '\r') continue;
            if (i - start > 65536) throw bad("清单行过长");
            String line = text.substring(start, i);
            for (int j = 0; j < line.length(); j++) {
                char c = line.charAt(j);
                if (c != '\t' && Character.isISOControl(c)) throw bad("清单含非法控制字符");
            }
            line = line.trim();
            start = i + 1;
            if (!line.isEmpty()) parser.accept(line);
        }
        if (!parser.header) throw bad("缺少 #EXTM3U 文件头");
        if (!parser.end) throw bad("缺少 #EXT-X-ENDLIST，不支持直播或未结束的点播清单");
        if (externalAudioTracks != null) for (AudioTrack track : externalAudioTracks) parser.addAudio(track);
        return new Fmp4Plan(parser.map == null ? Mode.TS : Mode.FMP4, parser.sequence,
                parser.segments, parser.total, parser.group, parser.audio,
                selectAudioTrack(parser.audio, preferredAudioLanguage));
    }

    private static final class Parser {
        final List<Segment> segments = new ArrayList<>();
        final List<AudioTrack> audio = new ArrayList<>();
        boolean header, end, sequenceSeen, pendingMap, pendingGroup;
        long sequence;
        int group;
        double duration, total;
        String rangeSpec;
        Key key = CLEAR;
        InitMap map;

        void addAudio(AudioTrack track) {
            if (track == null || !safeUri(track.uri(), false)) return;
            if (audio.size() >= MAX_SEGMENTS) throw bad("音轨数量超限");
            audio.add(track);
        }

        void accept(String line) {
            if (!header) {
                if (!line.equals("#EXTM3U")) throw bad("首行必须为 #EXTM3U");
                header = true;
                return;
            }
            if (line.startsWith("#") && !line.startsWith("#EXT")) return;
            if (!line.startsWith("#")) {
                if (end || duration == 0) throw bad("分段 URI 缺少对应的 EXTINF");
                append(line);
                return;
            }
            int colon = line.indexOf(':');
            String tag = colon < 0 ? line : line.substring(0, colon);
            String value = colon < 0 ? "" : line.substring(colon + 1);
            if (tag.equals("#EXT-X-STREAM-INF") || tag.equals("#EXT-X-I-FRAME-STREAM-INF"))
                throw bad("不支持主清单，请输入具体码率的媒体子清单");
            if (end) throw bad("结束标记后存在额外标签");
            // BYTERANGE is the only segment modifier allowed between EXTINF and URI.
            if (duration > 0 && !tag.equals("#EXT-X-BYTERANGE")) throw bad("EXTINF 后缺少分段 URI");
            if (rangeSpec != null && !tag.equals("#EXTINF")) throw bad("字节范围后缺少分段");
            switch (tag) {
                case "#EXT-X-ENDLIST" -> {
                    if (colon >= 0 || segments.isEmpty() || pendingMap || pendingGroup)
                        throw bad("清单结束处缺少有效分段");
                    end = true;
                }
                case "#EXT-X-MEDIA-SEQUENCE" -> {
                    if (sequenceSeen || !segments.isEmpty()) throw bad("媒体序号重复或位置错误");
                    sequence = number(value);
                    sequenceSeen = true;
                }
                case "#EXTINF" -> {
                    int comma = value.indexOf(',');
                    if (comma < 1) throw bad("EXTINF 缺少时长或逗号");
                    String seconds = value.substring(0, comma);
                    if (!seconds.matches("[0-9]+(?:\\.[0-9]+)?")) throw bad("分段时长格式无效");
                    duration = Double.parseDouble(seconds);
                    if (duration <= 0 || !Double.isFinite(duration)) throw bad("分段时长必须为有限正数");
                }
                case "#EXT-X-BYTERANGE" -> rangeSpec = value;
                case "#EXT-X-KEY" -> key = parseKey(attributes(value));
                case "#EXT-X-MAP" -> {
                    Map<String, String> attrs = attributes(value);
                    String uri = checkedUri(attrs.get("URI"), false);
                    ByteRange range = parseRange(attrs.get("BYTERANGE"), uri, null);
                    if (key != CLEAR && key.iv() == null) throw bad("加密初始化段必须显式指定 IV");
                    InitMap next = new InitMap(uri, range, key);
                    if (pendingMap || (!segments.isEmpty() && (map == null || (!pendingGroup && !next.equals(map)))))
                        throw bad("不支持 TS 与 fMP4 混合或组内切换初始化段");
                    map = next;
                    pendingMap = true;
                }
                case "#EXT-X-DISCONTINUITY" -> {
                    if (colon >= 0 || pendingGroup || pendingMap) throw bad("不连续标记位置无效");
                    group++;
                    pendingGroup = true;
                }
                case "#EXT-X-MEDIA" -> {
                    Map<String, String> attrs = attributes(value);
                    if (!"AUDIO".equals(attrs.get("TYPE"))) throw bad("仅支持独立音轨声明");
                    addAudio(new AudioTrack(attrs.get("GROUP-ID"), attrs.get("LANGUAGE"), attrs.get("URI")));
                }
                case "#EXT-X-VERSION", "#EXT-X-TARGETDURATION", "#EXT-X-PROGRAM-DATE-TIME",
                     "#EXT-X-INDEPENDENT-SEGMENTS", "#EXT-X-DISCONTINUITY-SEQUENCE" -> { }
                case "#EXT-X-PLAYLIST-TYPE" -> {
                    if (!value.equals("VOD") && !value.equals("EVENT")) throw bad("未知播放清单类型");
                }
                default -> throw bad("不支持的 HLS 标签或清单类型");
            }
        }

        void append(String uri) {
            int index = segments.size();
            if (index >= MAX_SEGMENTS || sequence > Long.MAX_VALUE - index) throw bad("分段数量或序号超限");
            checkedUri(uri, false);
            Segment previous = index == 0 ? null : segments.get(index - 1);
            ByteRange range = parseRange(rangeSpec, uri, previous);
            total += duration;
            if (!Double.isFinite(total)) throw bad("总时长超限");
            segments.add(new Segment(sequence + index, duration, uri, range, map, key, group));
            duration = 0;
            rangeSpec = null;
            pendingMap = pendingGroup = false;
        }
    }

    // An init map never seeds a media offset. Map ranges require an explicit offset.
    private static ByteRange parseRange(String spec, String uri, Segment previous) {
        if (spec == null) return null;
        int at = spec.indexOf('@');
        long length = number(at < 0 ? spec : spec.substring(0, at));
        long start;
        if (at >= 0) start = number(spec.substring(at + 1));
        else {
            if (previous == null || previous.range() == null || !uri.equals(previous.uri()))
                throw bad("缺少同资源的前一媒体段范围，请显式指定偏移");
            start = previous.range().start() + previous.range().length();
        }
        if (length == 0 || start > Long.MAX_VALUE - length) throw bad("字节范围长度无效或越界");
        return new ByteRange(start, length);
    }

    private static long number(String value) {
        if (!value.matches("[0-9]+")) throw bad("需要非负整数");
        try { return Long.parseLong(value); }
        catch (NumberFormatException ignored) { throw bad("整数超限"); }
    }

    private static Key parseKey(Map<String, String> attrs) {
        String method = attrs.get("METHOD");
        if ("NONE".equals(method) && attrs.size() == 1) return CLEAR;
        if (!"AES-128".equals(method) || !"identity".equals(attrs.getOrDefault("KEYFORMAT", "identity")))
            throw bad("不支持该加密方式或密钥格式");
        String uri = checkedUri(attrs.get("URI"), true);
        String iv = attrs.get("IV");
        if (iv != null) {
            if (!iv.matches("0[xX][0-9a-fA-F]{32}")) throw bad("密钥 IV 必须为 16 字节十六进制数");
            iv = "0x" + iv.substring(2).toUpperCase(Locale.ROOT);
        }
        return new Key(method, uri, iv);
    }

    private static final Pattern ATTRIBUTE = Pattern.compile(
            "([A-Z0-9-]+)=(?:\"([^\"]*)\"|([^,\"]++))(?:,|$)");

    private static Map<String, String> attributes(String input) {
        if (input.isEmpty() || input.endsWith(",")) throw bad("属性列表不完整");
        Map<String, String> attrs = new HashMap<>();
        Matcher matcher = ATTRIBUTE.matcher(input);
        int pos = 0;
        while (pos < input.length()) {
            if (!matcher.region(pos, input.length()).lookingAt()) throw bad("属性格式无效");
            String name = matcher.group(1);
            if (matcher.group(2) == null && (name.equals("URI") || name.equals("BYTERANGE")))
                throw bad("地址与初始化段字节范围必须使用双引号");
            String value = matcher.group(2) == null ? matcher.group(3) : matcher.group(2);
            if (attrs.size() >= 64 || attrs.put(name, value) != null) throw bad("属性过多或重复");
            pos = matcher.end();
        }
        return attrs;
    }

    private static String checkedUri(String raw, boolean key) {
        if (!safeUri(raw, key)) throw bad(key ? "密钥需要安全的 HTTPS 地址" : "分段或初始化段地址不安全");
        return raw;
    }

    private static boolean safeUri(String raw, boolean key) {
        if (raw == null || raw.isEmpty() || raw.startsWith("//")) return false;
        try {
            URI uri = new URI(raw);
            if (uri.isOpaque() || uri.getRawFragment() != null) return false;
            String path = uri.getPath();
            if (path == null || path.contains("\\") || path.contains("%") || path.startsWith("//")
                    || ("/" + path + "/").contains("/../")) return false;
            String decoded = uri.getSchemeSpecificPart();
            for (int i = 0; i < decoded.length(); i++) {
                char c = decoded.charAt(i);
                if (Character.isISOControl(c) || c == '\\') return false;
            }
            if (!uri.isAbsolute()) return !key && !path.isEmpty() && uri.getRawAuthority() == null;
            return "https".equalsIgnoreCase(uri.getScheme()) && uri.getRawUserInfo() == null
                    && uri.getPort() != 0 && uri.getPort() <= 65535 && publicHost(uri.getHost());
        } catch (URISyntaxException | UnknownHostException ignored) {
            return false;
        }
    }

    private static boolean publicHost(String host) throws UnknownHostException {
        if (host == null || host.isEmpty() || host.length() > 254) return false;
        host = host.toLowerCase(Locale.ROOT);
        if (host.endsWith(".")) host = host.substring(0, host.length() - 1);
        if (host.startsWith("[")) {
            // URI has already validated the bracketed IPv6 literal. Never resolve DNS names.
            if (host.contains("%")) return false;
            InetAddress ip = InetAddress.getByName(host);
            byte[] bytes = ip.getAddress();
            return bytes.length == 16 && (bytes[0] & 0xe0) == 0x20
                    && !host.startsWith("[2002:");
        }
        if (!host.contains(".") || host.endsWith(".localhost") || host.endsWith(".local")) return false;
        if (!host.matches("(?:0x[0-9a-f]+|[0-9]+)(?:\\.(?:0x[0-9a-f]+|[0-9]+))*")) return true;
        String[] parts = host.split("\\.");
        if (parts.length != 4) return false;
        for (String part : parts) {
            if (!part.matches("0|[1-9][0-9]{0,2}") || Integer.parseInt(part) > 255) return false;
        }
        int a = Integer.parseInt(parts[0]), b = Integer.parseInt(parts[1]);
        return a != 0 && a != 10 && a != 127 && a < 224 && !(a == 169 && b == 254)
                && !(a == 172 && b >= 16 && b <= 31) && !(a == 192 && b == 168)
                && !(a == 100 && b >= 64 && b <= 127) && !(a == 198 && (b == 18 || b == 19));
    }

    private static IllegalArgumentException bad(String message) {
        return new IllegalArgumentException(message);
    }
}
