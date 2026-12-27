package app.link.mobile;

import java.util.*;
import static app.link.mobile.YtdlpFormatPlan.*;
import static app.link.mobile.YtdlpFormatPlan.Mode.*;
import static app.link.mobile.YtdlpFormatPlan.VideoCodec.*;

public final class YtdlpFormatChecks {
    private static int passed;
    private static void check(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
        passed++;
    }

    private static Format track(String id, String ext, String v, String a, int h, long size, long approx) {
        return new Format(id, ext, v, a, h, 30, 128, 500, size, approx, "https", false, false);
    }
    private static Format video(String id, String codec, int h) {
        return track(id, "mp4", codec, "none", h, 100, 999);
    }
    private static final Format LOW = video("480", "h264", 480);
    private static final Format HD = video("720", "avc1.4d", 720);
    private static final Format FULL = video("1080", "avc", 1080);
    private static final Format AAC = track("140", "M4A", "NONE", "MP4A.40.2", 0, -1, 12);
    private static final Format OPUS = track("251", "webm", "none", "opus", 0, 0, 0);
    private static final Format MP3 = track("mp3", "mp3", "none", "mp3", 0, 15, 0);
    private static final Format SINGLE = track("durl", "mp4", "avc1", "aac", 720, 130, 0);
    private static final Settings BASE = new Settings(AUTO, 720, "", "shared");
    private static final Set<VideoCodec> ALL = EnumSet.allOf(VideoCodec.class);

    private static Result choose(Mode mode, int height, String ext, Set<VideoCodec> device, Format... rows) {
        return plan(List.of(new Item("clip", List.of(rows))), new Settings(mode, height, ext, ""),
                Map.of(), device).results().get(0);
    }
    private static Result one(Mode mode, Format... rows) {
        return choose(mode, 720, "", DEFAULT_DEVICE, rows);
    }
    private static boolean says(Result r, String text) {
        return String.join(" ", r.explanation()).contains(text);
    }
    private static void rejected(Format f, String reason) {
        Result r = one(AUTO, f, AAC);
        check(!r.available(), "unsafe row selected " + reason);
        check(String.join(" ", r.ignored()).contains(reason), "missing reason " + reason);
        check(r.filename().isEmpty(), "no phantom filename");
    }

    private static void filtering() {
        for (String id : Arrays.asList(null, "", "-x", "a+b", " a", "a ", "x/y", "x\n", "a".repeat(33))) {
            rejected(video(id, "avc", 720), "ID");
        }
        for (String protocol : List.of("mhtml", "websocket", "file", "ftp", "", "custom")) {
            rejected(new Format("v", "mp4", "avc", "none", 720, 0, 0, 0, 0, 0,
                    protocol, false, false), "协议");
        }
        for (String protocol : List.of("HTTPS", "http_dash_segments", "http")) {
            check(one(AUTO, new Format("v.1_a-2", "MP4", "avc", null, 720, 0, 0, 0,
                    0, 0, protocol, false, false), AAC).available(), protocol);
        }
        rejected(new Format("v", "mp4", "avc", "none", 0, 0, 0, 0, 0, 0, "https", true, false), "DRM");
        rejected(new Format("v", "mp4", "avc", "none", 0, 0, 0, 0, 0, 0, "https", false, true), "故事板");
        rejected(track("v", "mp4", "NONE", "none", 0, 0, 0), "无音视频");
        rejected(video("v", "avc1evil", 720), "未知视频");
        rejected(track("v", "mp4", "avc", "flac", 0, 0, 0), "未知音频");
        rejected(track("v", "mp4", "avc", "opus", 0, 0, 0), "单文件");
        rejected(track("v", "exe", "avc", "none", 0, 0, 0), "视频容器");
        Result conflict = one(AUTO, HD, video("720", "avc", 320), AAC);
        check(!conflict.available() && conflict.ignored().size() == 2, "ambiguous id");
        check(one(AUTO, HD, HD, AAC).ignored().size() == 1, "identical duplicate");
    }

    private static void devices() {
        Map<VideoCodec, List<String>> aliases = Map.of(
                NATIVE_H264, List.of("H264", "avc", "AVC1.4d"),
                VP9, List.of("vp9", "vp9.2", "vp09.00"),
                HEVC, List.of("hevc", "h265", "hev1", "hvc1.1"),
                AV1, List.of("av1", "av01.0"));
        aliases.forEach((family, codecs) -> {
            for (String codec : codecs) {
                Format v = video("v", codec, 720);
                check(v.family() == family, codec);
                check(one(AUTO, v, AAC).available() == (family == NATIVE_H264), "defaults " + codec);
                Result r = choose(VIDEO_PLUS_AUDIO, 720, "MP4", Set.of(family), v, AAC);
                boolean conservative = family == VP9 || family == AV1;
                check(r.available(), "device " + codec);
                check(r.choice().container().equals(conservative ? "mkv" : "mp4"), "container " + codec);
                check(says(r, "回退") == conservative, "fallback " + codec);
                check(says(r, "MP4") == conservative, "compatibility " + codec);
            }
        });
        check(!choose(AUTO, 0, "", ALL, video("x", "unknown", 720), AAC).available(), "unknown codec");
        check(!choose(AUTO, 0, "", Set.of(), HD, AAC).available(), "empty device");
        for (Format sound : List.of(MP3, OPUS, track("o", "ogg", null, "vorbis", 0, 0, 0))) {
            Result r = choose(AUTO, 0, "mp4", ALL, HD, sound);
            check(r.filename().equals("clip.mkv"), "strict MP4 audio");
            check(says(r, "不兼容"), "explain MP4 refusal");
        }
    }

    private static void selection() {
        Result exact = one(VIDEO_PLUS_AUDIO, FULL, HD, LOW, AAC, SINGLE);
        check(exact.choice().primary().equals(HD), "exact height");
        check(exact.choice().companion().equals(AAC), "pair");
        check(!exact.choice().passthrough() && says(exact, "精确"), "pair note");
        Result lower = one(AUTO, FULL, LOW, video("360", "avc", 360), AAC);
        check(lower.choice().primary().equals(LOW) && says(lower, "不超过"), "lower");
        Result higher = one(AUTO, FULL, video("900", "avc", 900), AAC);
        check(higher.choice().primary().equals(FULL) && says(higher, "无更低"), "higher");
        check(says(one(AUTO, video("v", "avc", 0), AAC), "待定"), "unknown height");
        check(!one(SINGLE_FILE, FULL, AAC).available(), "never pair single");
        check(!one(VIDEO_PLUS_AUDIO, SINGLE, AAC).available(), "never split single");
        check(one(SINGLE_FILE, SINGLE, FULL, AAC).choice().companion() == null, "single");
        check(one(AUTO, SINGLE, HD, AAC).choice().primary().equals(SINGLE), "tie");
        check(choose(AUTO, 0, "", ALL, FULL, AAC, SINGLE).choice().primary().equals(FULL), "best");
        check(choose(AUTO, 0, "mkv", ALL, HD, AAC).filename().equals("clip.mkv"), "explicit mkv");
        Result exactVp9 = choose(AUTO, 1080, "mp4", ALL, video("vp", "vp9", 1080), HD, AAC);
        check(exactVp9.filename().equals("clip.mkv") && says(exactVp9, "精确"), "height before container");
        check(says(exactVp9, "回退"), "report container fallback");
        check(one(AUDIO_ONLY, AAC, OPUS, MP3).choice().primary().equals(AAC), "audio default");
        check(one(AUDIO_M4A, OPUS, AAC).filename().equals("clip.m4a"), "m4a");
        check(says(one(AUDIO_M4A, OPUS), "回退"), "no m4a");
        check(one(AUDIO_M4A, OPUS).filename().equals("clip.webm"), "retain container");
        check(one(AUDIO_MP3, AAC, MP3).filename().equals("clip.mp3"), "real mp3");
        check(one(AUDIO_MP3, MP3).choice().passthrough(), "passthrough");
        check(!one(AUDIO_ONLY, SINGLE).available(), "no extraction");
        Result noMp3 = one(AUDIO_MP3, AAC, OPUS);
        check(!noMp3.available() && says(noMp3, "无原始 MP3 音轨，本模型不做伪转码声明"), "no fake mp3");
        check(HD.bytes() == 100 && AAC.bytes() == 12, "exact then approximate");
        check(exact.choice().estimatedBytes() == 112 && !exact.choice().incompleteEstimate(), "total");
        Choice partial = one(AUTO, HD, OPUS).choice();
        check(partial.incompleteEstimate() && partial.estimatedBytes() == 100, "partial");
        Format unknown = track("x", "mp4", "h264", "none", 720, -1, -1);
        check(one(AUTO, unknown, AAC).choice().estimatedBytes() == 12, "audio known");
        Choice empty = one(AUTO, unknown, OPUS).choice();
        check(empty.estimatedBytes() == null && empty.sizeLabel().equals("待定"), "both unknown");
        check(one(AUDIO_ONLY, OPUS).choice().sizeLabel().equals("待定"), "unknown audio");
        Format huge = track("big", "mp4", "avc", null, 720, Long.MAX_VALUE, 0);
        check(one(AUTO, huge, AAC).choice().estimatedBytes() == null, "overflow");
    }

    private static void immutable(Runnable action) {
        try { action.run(); throw new AssertionError("mutable"); }
        catch (UnsupportedOperationException expected) { passed++; }
    }

    private static void playlist() {
        List<Item> items = new ArrayList<>();
        List<Format> rows = new ArrayList<>(List.of(HD, HD, FULL, AAC));
        for (int i = 1; i <= 20; i++) {
            items.add(new Item("Part " + i, i == 5 ? List.of() : i == 8 ? List.of(LOW, AAC) : rows));
        }
        rows.clear();
        Plan original = plan(items, BASE, Map.of(), DEFAULT_DEVICE);
        Map<Integer, PerItemOverride> changes = new HashMap<>();
        changes.put(2, new PerItemOverride(AUDIO_M4A, null, null, "music"));
        changes.put(8, new PerItemOverride(null, 1080, "webm", null));
        Plan edited = plan(items, BASE, changes, DEFAULT_DEVICE);
        check(edited.results().size() == 20, "keep all entries");
        for (Result r : edited.results()) {
            int i = r.itemIndex();
            if (i == 2) {
                check(r.filename().equals("Part 2.m4a") && r.settings().pathTemplate().equals("music"), "audio override");
                check(r.settings().preferredHeight() == 720, "keep height");
            } else if (i == 8) {
                check(r.settings().preferredHeight() == 1080 && r.choice().primary().equals(LOW), "override height");
                check(says(r, "目标容器") && says(r, "1080P"), "both fallback reasons");
                check(r.settings().pathTemplate().equals("shared"), "inherit path");
            } else {
                check(r.equals(original.results().get(i - 1)), "isolate " + i);
                check(r.settings().equals(BASE), "uniform " + i);
                if (i == 5) check(!r.available() && !r.explanation().isEmpty(), "unavailable");
                else {
                    check(r.choice().primary().equals(HD), "720p " + i);
                    check(r.ignored().size() == 1, "duplicate " + i);
                }
            }
        }
        String token = edited.confirmationToken();
        check(token.matches("[0-9a-f]{64}"), "sha256");
        check(token.equals(plan(items, BASE, changes, DEFAULT_DEVICE).confirmationToken()), "repeat");
        check(!token.equals(original.confirmationToken()), "override changed");
        check(!token.equals(plan(items, BASE, changes, ALL).confirmationToken()), "device changed");
        check(!token.equals(plan(items, new Settings(AUTO, 721, "", "shared"), changes,
                DEFAULT_DEVICE).confirmationToken()), "new target same tracks");
        changes.put(2, new PerItemOverride(AUDIO_M4A, null, null, "other"));
        check(!token.equals(plan(items, BASE, changes, DEFAULT_DEVICE).confirmationToken()), "path changed");
        edited.validateForSubmit(token);
        try { edited.validateForSubmit(original.confirmationToken()); throw new AssertionError("stale"); }
        catch (IllegalStateException expected) { passed++; }
        changes.clear();
        items.clear();
        check(edited.results().size() == 20 && edited.results().get(1).settings().pathTemplate().equals("music"), "snapshot");
        immutable(() -> edited.results().clear());
        immutable(() -> edited.results().get(0).ignored().clear());
        immutable(() -> edited.results().get(0).explanation().clear());
        immutable(() -> new Item("x", List.of(HD)).formats().clear());
    }

    private static void names() {
        List<Item> items = new ArrayList<>();
        for (String title : List.of("con", "CON", "con", "con-2", "prn.txt", "AUX", "nul", "COM9",
                "lpt1", "A/\\:*?\"<>|\u0001B", "...", "字".repeat(110), "字".repeat(110))) {
            items.add(new Item(title, List.of(SINGLE)));
        }
        List<Result> results = plan(items, BASE, Map.of(), DEFAULT_DEVICE).results();
        List<String> expected = List.of("_con", "_CON-2", "_con-3", "con-2", "_prn.txt", "_AUX", "_nul",
                "_COM9", "_lpt1", "AB", "video", "字".repeat(100), "字".repeat(98) + "-2");
        for (int i = 0; i < expected.size(); i++) {
            check(results.get(i).filename().equals(expected.get(i) + ".mp4"), "name " + i);
        }
    }

    public static void main(String[] args) {
        filtering();
        devices();
        selection();
        playlist();
        names();
        check(passed >= 100, "coverage");
        System.out.println("PASS " + passed + " YtdlpFormatChecks");
    }
}
