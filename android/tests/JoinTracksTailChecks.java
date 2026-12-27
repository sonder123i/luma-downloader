package app.link.mobile;

import java.io.File;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/** Offline JVM checks for JoinTracks duration guard, negative PTS and MP4 box boundaries. */
final class JoinTracksTailChecks {
    private static int checks = 0;

    private static final int FTYP = 0x66747970;
    private static final int MOOV = 0x6d6f6f76;
    private static final int MVHD = 0x6d766864;
    private static final int TRAK = 0x7472616b;
    private static final int MDIA = 0x6d646961;
    private static final int EDTS = 0x65647473;
    private static final int ELST = 0x656c7374;
    private static final int MINF = 0x6d696e66;
    private static final int STBL = 0x7374626c;
    private static final int CTTS = 0x63747473;
    private static final int HDLR = 0x68646c72;
    private static final int MDHD = 0x6d646864;

    private static void check(boolean ok, String msg) {
        checks++;
        if (!ok) throw new AssertionError(msg);
    }

    private interface IoAction {
        void run() throws IOException;
    }

    private static void expectIoFailure(IoAction action, String msg) {
        try {
            action.run();
        } catch (IOException expected) {
            checks++;
            return;
        }
        throw new AssertionError(msg + "：未抛出 IOException");
    }

    private static void writeSyntheticMoov(File file, int movieScale, int trackScale,
                                           int segmentDuration, int mediaTime,
                                           int firstCttsOffset) throws IOException {
        try (RandomAccessFile out = new RandomAccessFile(file, "rw")) {
            out.setLength(0);
            // ftyp (16 bytes)
            out.writeInt(16);
            out.writeBytes("ftyp");
            out.writeBytes("isom");
            out.writeInt(0);
            // moov (180 bytes)
            out.writeInt(180);
            out.writeBytes("moov");
            // mvhd (24 bytes): version/flags at +8, movie timescale at +20
            out.writeInt(24);
            out.writeBytes("mvhd");
            out.writeInt(0);
            out.writeInt(0);
            out.writeInt(0);
            out.writeInt(movieScale);
            // trak (148 bytes)
            out.writeInt(148);
            out.writeBytes("trak");
            // mdia (104 bytes)
            out.writeInt(104);
            out.writeBytes("mdia");
            // hdlr (32 bytes): handler_type "vide" at +16
            out.writeInt(32);
            out.writeBytes("hdlr");
            out.writeInt(0);
            out.writeInt(0);
            out.writeBytes("vide");
            out.writeInt(0);
            out.writeInt(0);
            out.writeInt(0);
            // mdhd (24 bytes): version/flags at +8, track timescale at +20
            out.writeInt(24);
            out.writeBytes("mdhd");
            out.writeInt(0);
            out.writeInt(0);
            out.writeInt(0);
            out.writeInt(trackScale);
            // minf (40 bytes) -> stbl (32 bytes) -> ctts (24 bytes)
            out.writeInt(40);
            out.writeBytes("minf");
            out.writeInt(32);
            out.writeBytes("stbl");
            out.writeInt(24);
            out.writeBytes("ctts");
            out.writeInt(0);
            out.writeInt(1);
            out.writeInt(1);
            out.writeInt(firstCttsOffset);
            // edts (36 bytes) -> elst (28 bytes)
            out.writeInt(36);
            out.writeBytes("edts");
            out.writeInt(28);
            out.writeBytes("elst");
            out.writeInt(0);
            out.writeInt(1);
            out.writeInt(segmentDuration);
            out.writeInt(mediaTime);
            out.writeInt(65536);
        }
    }

    private static long findChild(RandomAccessFile in, long parent, int type) throws IOException {
        long target = JoinTracks.box(in, parent, type);
        if (target < 0) throw new AssertionError("合成 box 未找到: " + Integer.toHexString(type));
        return target;
    }

    public static void main(String[] args) throws Exception {
        // 1. 60-minute tolerance boundaries and truncation counterexamples.
        final long base = 3_600_000_000L; // 3600 s in microseconds
        final long longBase = 3_660_000_000L; // 61 min in microseconds
        check(JoinTracks.durationsMatch(base, base, base, base), "3600s exact match");
        check(JoinTracks.durationsMatch(longBase, longBase, longBase, longBase), "61min exact match");
        check(JoinTracks.durationsMatch(base, base, base - 900_000L, base),
                "3600s video -0.9s within tolerance");
        check(JoinTracks.durationsMatch(base, base, base + 900_000L, base),
                "3600s video +0.9s within tolerance");
        check(JoinTracks.durationsMatch(base, base, base, base - 900_000L),
                "3600s audio -0.9s within tolerance");
        check(JoinTracks.durationsMatch(base, base, base, base + 900_000L),
                "3600s audio +0.9s within tolerance");
        check(JoinTracks.durationsMatch(base, base, base - 1_000_000L, base),
                "3600s video -1.0s boundary accepted");
        check(JoinTracks.durationsMatch(base, base, base + 1_000_000L, base),
                "3600s video +1.0s boundary accepted");
        check(JoinTracks.durationsMatch(base, base, base, base - 1_000_000L),
                "3600s audio -1.0s boundary accepted");
        check(JoinTracks.durationsMatch(base, base, base, base + 1_000_000L),
                "3600s audio +1.0s boundary accepted");
        check(!JoinTracks.durationsMatch(base, base, base - 1_000_001L, base),
                "3600s video over 1s rejected");
        check(!JoinTracks.durationsMatch(base, base, base + 1_000_001L, base),
                "3600s video over +1s rejected");
        check(!JoinTracks.durationsMatch(base, base, base, base - 1_000_001L),
                "3600s audio over 1s rejected");
        check(!JoinTracks.durationsMatch(base, base, base, base + 1_000_001L),
                "3600s audio over +1s rejected");
        check(!JoinTracks.durationsMatch(base, base, base - 1_500_000L, base),
                "3600s video -1.5s rejected");
        check(!JoinTracks.durationsMatch(base, base, base + 1_500_000L, base),
                "3600s video +1.5s rejected");
        check(!JoinTracks.durationsMatch(base, base, base, base - 1_500_000L),
                "3600s audio -1.5s rejected");
        check(!JoinTracks.durationsMatch(base, base, base, base + 1_500_000L),
                "3600s audio +1.5s rejected");
        check(!JoinTracks.durationsMatch(base, base, base - 5_000_000L, base),
                "3600s video -5s rejected");
        check(!JoinTracks.durationsMatch(base, base, base, base + 5_000_000L),
                "3600s audio +5s rejected");
        check(JoinTracks.durationsMatch(longBase, longBase, longBase - 1_000_000L, longBase),
                "61min video -1.0s boundary accepted");
        check(!JoinTracks.durationsMatch(longBase, longBase, longBase + 1_000_001L, longBase),
                "61min video +1.000001s rejected");
        check(!JoinTracks.durationsMatch(longBase, longBase, longBase, longBase - 1_500_000L),
                "61min audio -1.5s rejected");

        check(!JoinTracks.durationsMatch(base, base, base, base - 2_000_000L),
                "truncated counterexample: audio 2s shorter rejected");
        check(!JoinTracks.durationsMatch(base, base, base - 2_000_000L, base),
                "truncated counterexample: video 2s shorter rejected");
        check(!JoinTracks.durationsMatch(base, base, base - 2_000_000L, base - 2_000_000L),
                "truncated counterexample: both tracks 2s shorter rejected");
        check(!JoinTracks.durationsMatch(base, base, 0L, base),
                "truncated counterexample: zero output track rejected");

        // 2. Negative starting PTS common base remains non-negative and keeps offsets.
        check(JoinTracks.commonBase(-80_000L, -21_333L) == 0L,
                "negative video/audio priming falls back to zero base");
        check(JoinTracks.commonBase(-80_000L, 15_000L) == 15_000L,
                "negative video with positive audio chooses positive audio");
        check(JoinTracks.commonBase(-213_000L, 0L) == 0L,
                "negative video with zero audio returns zero");
        check(JoinTracks.commonBase(40_000L, -80_000L) == 40_000L,
                "positive video with negative audio chooses video");
        check(JoinTracks.commonBase(-213_000L, 120_000L) == 120_000L,
                "negative -213ms video with positive audio");
        check(JoinTracks.commonBase(120_000L, 80_000L) == 80_000L,
                "both positive chooses earliest");
        check(JoinTracks.commonBase(0L, 0L) == 0L, "both zero");
        check(JoinTracks.commonBase(Long.MIN_VALUE, -213_000L) == 0L,
                "extreme negative start has no overflow");
        check(JoinTracks.commonBase(Long.MAX_VALUE, -1L) == Long.MAX_VALUE,
                "max positive start retained");
        long baseNegative = JoinTracks.commonBase(-80_000L, -213_000L);
        check(baseNegative >= 0L && baseNegative == 0L
                && (-80_000L - baseNegative) == -80_000L
                && (-213_000L - baseNegative) == -213_000L,
                "all-negative base does not overflow or clamp priming PTS");
        long baseMixed = JoinTracks.commonBase(40_000L, -80_000L);
        check(baseMixed == 40_000L && (40_000L - baseMixed) == 0L
                && (-80_000L - baseMixed) == -120_000L,
                "mixed base keeps relative audio/video offset");

        // 3. MP4 box safe parsing and edit-list alignment on synthetic boxes.
        List<Path> created = new ArrayList<>();
        Path dir = Files.createTempDirectory("s04-join-tail-");
        try {
            final File good = dir.resolve("aligned.mp4").toFile();
            created.add(good.toPath());
            final int segmentDuration = 4000;
            final int movieScale = 1000;
            final int trackScale = 10_000;
            final int oldMediaTime = 10_000;
            final int firstCttsOffset = 12_000;
            final long expectedUs = 4_000_000L; // 4000 * 1e6 / 1000
            writeSyntheticMoov(good, movieScale, trackScale, segmentDuration,
                    oldMediaTime, firstCttsOffset);

            try (RandomAccessFile in = new RandomAccessFile(good, "rw")) {
                check(in.length() == 196L, "合成 MP4 长度");
                long moov = JoinTracks.child(in, 0L, in.length(), MOOV);
                check(moov == 16L, "定位 moov 偏移");
                check(JoinTracks.box(in, -1L, TRAK) == -1L, "负 parent 返回 -1");
                long mvhd = findChild(in, moov, MVHD);
                long trak = findChild(in, moov, TRAK);
                long mdia = findChild(in, trak, MDIA);
                long hdlr = findChild(in, mdia, HDLR);
                long mdhd = findChild(in, mdia, MDHD);
                long edts = findChild(in, trak, EDTS);
                long elst = findChild(in, edts, ELST);
                long minf = findChild(in, mdia, MINF);
                long stbl = findChild(in, minf, STBL);
                long ctts = findChild(in, stbl, CTTS);
                check(JoinTracks.value(in, hdlr + 16) == 0x76696465L, "合成 hdlr 为 vide");
                check(JoinTracks.value(in, mvhd + 8) == 0L
                        && JoinTracks.value(in, mdhd + 8) == 0L
                        && JoinTracks.value(in, ctts + 8) == 0L,
                        "合成 box version/flags 均为 0");
                check(JoinTracks.value(in, elst + 20) == oldMediaTime,
                        "对齐前 elst media_time 为旧值");
            }
            JoinTracks.alignVideoEdit(good, expectedUs);
            try (RandomAccessFile in = new RandomAccessFile(good, "rw")) {
                long moov = JoinTracks.child(in, 0L, in.length(), MOOV);
                long trak = findChild(in, moov, TRAK);
                long elst = findChild(in, findChild(in, trak, EDTS), ELST);
                check(JoinTracks.value(in, elst + 20) == firstCttsOffset,
                        "alignVideoEdit 将 elst media_time 对齐到首帧合成时间");
                check(JoinTracks.value(in, elst + 16) == segmentDuration,
                        "alignVideoEdit 保持整条轨 edit 时长");
                check(in.length() == 196L, "alignVideoEdit 不改文件长度");
            }

            // 3a. Box size < 8 must fail closed and align must reject missing moov.
            final File shortBox = dir.resolve("size-lt8.mp4").toFile();
            created.add(shortBox.toPath());
            try (RandomAccessFile out = new RandomAccessFile(shortBox, "rw")) {
                out.writeInt(4);
                out.writeBytes("moov");
                out.writeInt(0);
                out.writeInt(123);
            }
            try (RandomAccessFile in = new RandomAccessFile(shortBox, "rw")) {
                check(JoinTracks.child(in, 0L, in.length(), MOOV) == -1L,
                        "box size < 8 返回 -1 且不死循环");
                check(JoinTracks.box(in, 0L, TRAK) == -1L,
                        "损坏 parent box size 返回 -1");
            }
            byte[] shortBefore = Files.readAllBytes(shortBox.toPath());
            expectIoFailure(() -> JoinTracks.alignVideoEdit(shortBox, expectedUs),
                    "size < 8 损坏 moov 必须拒绝");
            check(Arrays.equals(shortBefore, Files.readAllBytes(shortBox.toPath())),
                    "拒绝时不得改写损坏文件");

            // 3b. Box size > remaining bytes must not seek permanently or allocate.
            final File overRemaining = dir.resolve("size-over-remaining.mp4").toFile();
            created.add(overRemaining.toPath());
            try (RandomAccessFile out = new RandomAccessFile(overRemaining, "rw")) {
                out.writeInt(8);
                out.writeBytes("free");
                out.writeInt(100);
                out.writeBytes("moov");
            }
            try (RandomAccessFile in = new RandomAccessFile(overRemaining, "rw")) {
                check(JoinTracks.child(in, 0L, in.length(), MOOV) == -1L,
                        "box size > 剩余长度返回 -1");
            }
            expectIoFailure(() -> JoinTracks.alignVideoEdit(overRemaining, expectedUs),
                    "声明长度超出文件的 moov 必须拒绝");

            // 3c. Extended 64-bit size with Long.MAX_VALUE must fail closed without OOM.
            final File hugeExtended = dir.resolve("size-extended-huge.mp4").toFile();
            created.add(hugeExtended.toPath());
            try (RandomAccessFile out = new RandomAccessFile(hugeExtended, "rw")) {
                out.writeInt(1);
                out.writeBytes("moov");
                out.writeLong(Long.MAX_VALUE);
                out.writeInt(0);
            }
            try (RandomAccessFile in = new RandomAccessFile(hugeExtended, "rw")) {
                check(JoinTracks.child(in, 0L, in.length(), TRAK) == -1L,
                        "超大 extended size 越界返回 -1，不分配内存");
                check(JoinTracks.child(in, 0L, in.length(), MOOV) == -1L,
                        "超大 extended size 目标 box fail closed");
            }
            expectIoFailure(() -> JoinTracks.alignVideoEdit(hugeExtended, expectedUs),
                    "超大 extended size moov 必须拒绝");

            // 3d. Truncated valid moov must be rejected and left untouched.
            final File truncated = dir.resolve("truncated-moov.mp4").toFile();
            created.add(truncated.toPath());
            writeSyntheticMoov(truncated, movieScale, trackScale, segmentDuration,
                    oldMediaTime, firstCttsOffset);
            try (RandomAccessFile out = new RandomAccessFile(truncated, "rw")) {
                out.setLength(100L);
            }
            byte[] truncatedBefore = Files.readAllBytes(truncated.toPath());
            try (RandomAccessFile in = new RandomAccessFile(truncated, "rw")) {
                check(JoinTracks.child(in, 0L, in.length(), MOOV) == -1L,
                        "截断 moov 不再被定位");
            }
            expectIoFailure(() -> JoinTracks.alignVideoEdit(truncated, expectedUs),
                    "截断损坏 moov 必须拒绝而非跳过");
            check(Arrays.equals(truncatedBefore, Files.readAllBytes(truncated.toPath())),
                    "截断 moov 被拒绝后内容保持不变");
        } finally {
            for (Path path : created) Files.deleteIfExists(path);
            Files.deleteIfExists(dir);
        }

        System.out.println("PASS " + checks + " JoinTracksTailChecks");
    }
}
