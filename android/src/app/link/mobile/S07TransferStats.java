package app.link.mobile;

import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Pure-JDK S07 transfer/probe/redownload/space/mux metrics collector and
 * dual-track verification helper.
 *
 * <p>All timestamps are injected by callers as {@code nowMs}; this class never
 * reads the clock, sleeps or performs IO. Mutating methods on {@link Meter} are
 * synchronized so multiple download/merge threads can account safely.</p>
 */
public final class S07TransferStats {
    public static final long DEFAULT_START_PTS_TOLERANCE_MS = 100L;
    private static final double BYTES_PER_MB = 1024.0 * 1024.0;

    private final LinkedHashMap<String, Meter> meters = new LinkedHashMap<>();

    public S07TransferStats() {}

    /** Return (creating if needed) the meter for a track/probe group label. */
    public synchronized Meter meter(String trackLabel) {
        String label = requireText(trackLabel, "trackLabel");
        Meter meter = meters.get(label);
        if (meter == null) {
            meter = new Meter(label);
            meters.put(label, meter);
        }
        return meter;
    }

    public synchronized Meter meterOrNull(String trackLabel) {
        if (trackLabel == null) return null;
        return meters.get(trackLabel.trim());
    }

    public synchronized List<String> trackLabels() {
        return Collections.unmodifiableList(new ArrayList<>(meters.keySet()));
    }

    public synchronized Map<String, Snapshot> snapshotAllAt(long nowMs) {
        LinkedHashMap<String, Snapshot> snapshots = new LinkedHashMap<>();
        for (Map.Entry<String, Meter> entry : meters.entrySet())
            snapshots.put(entry.getKey(), entry.getValue().snapshotAt(nowMs));
        return Collections.unmodifiableMap(snapshots);
    }

    public static final class Meter {
        private final String trackLabel;
        private long probeBytes;
        private long effectiveBytes;
        private long redownloadBytes;
        private long httpRequests;
        private long status429Count;
        private long status4xxOtherCount;
        private long status5xxCount;
        private long peakSpaceBytes;
        private long startedAtMs = -1L;
        private long downloadFinishedAtMs = -1L;
        private long muxStartedAtMs = -1L;
        private long muxFinishedAtMs = -1L;

        public Meter(String trackLabel) {
            this.trackLabel = requireText(trackLabel, "trackLabel");
        }

        public synchronized String trackLabel() { return trackLabel; }

        private void ensureStarted(long nowMs) {
            if (startedAtMs < 0L) startedAtMs = nowMs;
        }

        private static long checkedBytes(long bytes, String label) {
            if (bytes < 0L) throw new IllegalArgumentException(label + " 不能为负数");
            return bytes;
        }

        private static long safeAdd(long current, long delta) {
            return delta > Long.MAX_VALUE - current ? Long.MAX_VALUE : current + delta;
        }

        public synchronized Meter begin(long nowMs) {
            ensureStarted(nowMs);
            return this;
        }

        public synchronized Meter addProbeBytes(long bytes) {
            probeBytes = safeAdd(probeBytes, checkedBytes(bytes, "probeBytes"));
            return this;
        }

        public synchronized Meter addEffectiveBytes(long bytes, long nowMs) {
            checkedBytes(bytes, "effectiveBytes");
            ensureStarted(nowMs);
            effectiveBytes = safeAdd(effectiveBytes, bytes);
            return this;
        }

        public synchronized Meter addRedownloadBytes(long bytes) {
            redownloadBytes = safeAdd(redownloadBytes,
                    checkedBytes(bytes, "redownloadBytes"));
            return this;
        }

        public synchronized Meter addRequest() {
            if (httpRequests < Long.MAX_VALUE) httpRequests++;
            return this;
        }

        public synchronized Meter recordHttpStatus(int code) {
            if (code == 429) {
                if (status429Count < Long.MAX_VALUE) status429Count++;
            } else if (code >= 400 && code <= 499) {
                if (status4xxOtherCount < Long.MAX_VALUE) status4xxOtherCount++;
            } else if (code >= 500 && code <= 599) {
                if (status5xxCount < Long.MAX_VALUE) status5xxCount++;
            }
            return this;
        }

        public synchronized Meter markDownloadFinished(long nowMs) {
            ensureStarted(nowMs);
            if (downloadFinishedAtMs < 0L) downloadFinishedAtMs = nowMs;
            return this;
        }

        public synchronized Meter markMuxStart(long nowMs) {
            ensureStarted(nowMs);
            if (muxStartedAtMs < 0L) muxStartedAtMs = nowMs;
            return this;
        }

        public synchronized Meter markMuxEnd(long nowMs) {
            ensureStarted(nowMs);
            if (muxStartedAtMs < 0L) muxStartedAtMs = nowMs;
            if (muxFinishedAtMs < 0L) muxFinishedAtMs = nowMs;
            return this;
        }

        /** Periodic temporary+output space samples; negative values are ignored. */
        public synchronized Meter recordSpaceUsage(long usedBytes) {
            if (usedBytes < 0L) return this;
            if (usedBytes > peakSpaceBytes) peakSpaceBytes = usedBytes;
            return this;
        }

        public synchronized long probeBytes() { return probeBytes; }

        public synchronized long effectiveBytes() { return effectiveBytes; }

        public synchronized long redownloadBytes() { return redownloadBytes; }

        public synchronized long httpRequests() { return httpRequests; }

        public synchronized long status429Count() { return status429Count; }

        public synchronized long status4xxOtherCount() { return status4xxOtherCount; }

        public synchronized long status5xxCount() { return status5xxCount; }

        public synchronized long peakSpaceBytes() { return peakSpaceBytes; }

        public synchronized long startedAtMs() { return startedAtMs; }

        public synchronized long downloadFinishedAtMs() { return downloadFinishedAtMs; }

        public synchronized long muxStartedAtMs() { return muxStartedAtMs; }

        public synchronized long muxFinishedAtMs() { return muxFinishedAtMs; }

        public synchronized long downloadElapsedMs(long nowMs) {
            return downloadElapsed(startedAtMs, downloadFinishedAtMs, nowMs);
        }

        public synchronized long muxElapsedMs(long nowMs) {
            return muxElapsed(muxStartedAtMs, muxFinishedAtMs, nowMs);
        }

        public synchronized Snapshot snapshotAt(long nowMs) {
            return new Snapshot(trackLabel, probeBytes, effectiveBytes, redownloadBytes,
                    httpRequests, status429Count, status4xxOtherCount, status5xxCount,
                    startedAtMs, downloadFinishedAtMs, muxStartedAtMs, muxFinishedAtMs,
                    peakSpaceBytes, downloadElapsedMs(nowMs), muxElapsedMs(nowMs));
        }
    }

    public record Snapshot(String trackLabel, long probeBytes, long effectiveBytes,
                           long redownloadBytes, long httpRequests,
                           long status429Count, long status4xxOtherCount,
                           long status5xxCount, long startedAtMs,
                           long downloadFinishedAtMs, long muxStartedAtMs,
                           long muxFinishedAtMs, long peakSpaceBytes,
                           long downloadElapsedMs, long muxElapsedMs) {
        public Snapshot {
            trackLabel = trackLabel == null ? "" : trackLabel;
        }

        /** Redownload bytes divided by all accounted bytes; zero denominator -> 0.0. */
        public double wasteRatio() {
            double denominator = (double) effectiveBytes + (double) redownloadBytes
                    + (double) probeBytes;
            if (denominator <= 0.0) return 0.0;
            return (double) redownloadBytes / denominator;
        }

        public String summaryLine() {
            return "请求 " + httpRequests + " 次"
                    + " | 探测 " + formatMb(probeBytes) + " MB"
                    + " | 有效 " + formatMb(effectiveBytes) + " MB"
                    + " | 重取 " + formatMb(redownloadBytes) + " MB"
                    + " | 429=" + status429Count + " 次"
                    + " | 峰值空间 " + formatMb(peakSpaceBytes) + " MB"
                    + " | " + durationLabel("下载耗时", downloadElapsedMs)
                    + " | " + durationLabel("合并耗时", muxElapsedMs);
        }
    }

    public record TrackExpect(String trackId, long expectedDurationMs,
                              long expectedStartPtsMs,
                              String referenceFirstFrameMd5,
                              String referenceMiddleFrameMd5,
                              String referenceLastFrameMd5) {
        public TrackExpect {
            trackId = requireText(trackId, "trackId");
            if (expectedDurationMs < 0L)
                throw new IllegalArgumentException("expectedDurationMs 不能为负数");
            referenceFirstFrameMd5 = requireText(referenceFirstFrameMd5, "首帧参考哈希");
            referenceMiddleFrameMd5 = requireText(referenceMiddleFrameMd5, "中帧参考哈希");
            referenceLastFrameMd5 = requireText(referenceLastFrameMd5, "尾帧参考哈希");
        }
    }

    public record TrackActual(String trackId, long actualDurationMs, long actualStartPtsMs,
                              String actualFirstFrameMd5, String actualMiddleFrameMd5,
                              String actualLastFrameMd5, boolean decodeClean) {
        public TrackActual {
            trackId = requireText(trackId, "trackId");
            if (actualDurationMs < 0L)
                throw new IllegalArgumentException("actualDurationMs 不能为负数");
            actualFirstFrameMd5 = normalizeHash(actualFirstFrameMd5);
            actualMiddleFrameMd5 = normalizeHash(actualMiddleFrameMd5);
            actualLastFrameMd5 = normalizeHash(actualLastFrameMd5);
        }
    }

    public record VerifyReport(boolean pass, List<String> failures, List<String> warnings,
                               int expectedTrackCount, int actualTrackCount,
                               long toleranceMs, long startPtsToleranceMs) {
        public VerifyReport {
            failures = immutableStrings(failures, "failures");
            warnings = immutableStrings(warnings, "warnings");
            if (expectedTrackCount < 0 || actualTrackCount < 0)
                throw new IllegalArgumentException("轨道计数不能为负数");
            if (toleranceMs < 0L || startPtsToleranceMs < 0L)
                throw new IllegalArgumentException("容差不能为负数");
        }

        public String toMarkdownRow() {
            return toMarkdownRow("S07-3 轨时长与首中尾帧核对",
                    "S07TransferStats.verifyTracks（逐轨参考/实际）",
                    "android/tests/S07StatsChecks.java",
                    pass ? "无需复测" : "按失败项修复后重跑 verifyTracks");
        }

        public String toMarkdownRow(String scenario, String sample, String evidencePath,
                                    String retest) {
            String state = pass ? "离线通过" : "离线未通过";
            StringBuilder expectedActual = new StringBuilder();
            expectedActual.append("期望 ").append(expectedTrackCount).append(" 轨 / 实测 ")
                    .append(actualTrackCount).append(" 轨；时长容差 ")
                    .append(toleranceMs).append(" ms；起始 PTS 归一化容差 ±")
                    .append(startPtsToleranceMs).append(" ms；")
                    .append(pass ? "全部核对通过" : "存在失败项");
            if (!warnings.isEmpty()) {
                expectedActual.append("；告警：").append(String.join("；", warnings));
            }
            String difference;
            if (failures.isEmpty() && warnings.isEmpty()) {
                difference = "无";
            } else if (failures.isEmpty()) {
                difference = "告警：" + String.join("；", warnings);
            } else {
                difference = String.join("；", failures);
                if (!warnings.isEmpty()) difference += "；告警：" + String.join("；", warnings);
            }
            return "| " + markdownCell(scenario) + " | " + markdownCell(sample) + " | "
                    + markdownCell(expectedActual.toString()) + " | " + markdownCell(state)
                    + " | " + markdownCell(evidencePath == null ? "" : evidencePath)
                    + " | " + markdownCell(difference)
                    + " | " + markdownCell(retest == null ? "" : retest) + " |";
        }
    }

    public static VerifyReport verifyTracks(List<TrackExpect> expected,
                                            List<TrackActual> actual,
                                            long toleranceMs) {
        return verifyTracks(expected, actual, toleranceMs, DEFAULT_START_PTS_TOLERANCE_MS);
    }

    /**
     * Verify duration, negative-start PTS edit-list offset, first/middle/last
     * frame hashes and full-decode cleanliness for every expected track.
     *
     * <p>Start PTS differences within ±startPtsToleranceMs are treated as a
     * commonBase edit-list offset; larger differences are surfaced as warnings
     * (never silently hidden) for manual review. Frame hash mismatch, duration
     * over tolerance, missing/extra tracks and decode errors are failures.</p>
     */
    public static VerifyReport verifyTracks(List<TrackExpect> expected,
                                            List<TrackActual> actual,
                                            long toleranceMs,
                                            long startPtsToleranceMs) {
        if (expected == null || actual == null)
            throw new IllegalArgumentException("expected/actual 列表不能为空");
        if (toleranceMs < 0L)
            throw new IllegalArgumentException("toleranceMs 不能为负数");
        if (startPtsToleranceMs < 0L)
            throw new IllegalArgumentException("startPtsToleranceMs 不能为负数");

        List<String> failures = new ArrayList<>();
        List<String> warnings = new ArrayList<>();
        LinkedHashMap<String, TrackExpect> expectedById = new LinkedHashMap<>();
        LinkedHashMap<String, TrackActual> actualById = new LinkedHashMap<>();

        for (TrackExpect expect : expected) {
            if (expect == null) {
                failures.add("期望轨道列表包含空项");
                continue;
            }
            if (expectedById.putIfAbsent(expect.trackId(), expect) != null)
                failures.add("期望轨道 trackId 重复：" + expect.trackId());
        }
        for (TrackActual measure : actual) {
            if (measure == null) {
                failures.add("实际测量列表包含空项");
                continue;
            }
            if (actualById.putIfAbsent(measure.trackId(), measure) != null)
                failures.add("实际测量 trackId 重复：" + measure.trackId());
        }
        if (expectedById.isEmpty()) failures.add("期望轨道列表为空，无法核对");

        for (Map.Entry<String, TrackExpect> entry : expectedById.entrySet()) {
            String id = entry.getKey();
            TrackExpect expect = entry.getValue();
            TrackActual measure = actualById.get(id);
            if (measure == null) {
                failures.add("缺少轨道 " + id + "：实际测量中不存在");
                continue;
            }
            long durationDelta = Math.abs(measure.actualDurationMs()
                    - expect.expectedDurationMs());
            if (durationDelta > toleranceMs) {
                failures.add("轨道 " + id + " 时长偏差 " + durationDelta
                        + " ms 超过容差 " + toleranceMs + " ms（期望 "
                        + expect.expectedDurationMs() + " ms，实际 "
                        + measure.actualDurationMs() + " ms）");
            }

            long ptsDelta = measure.actualStartPtsMs() - expect.expectedStartPtsMs();
            if (ptsDelta != 0L) {
                if (Math.abs(ptsDelta) <= startPtsToleranceMs) {
                    warnings.add("轨道 " + id + " 起始 PTS 偏移 " + ptsDelta
                            + " ms 在 ±" + startPtsToleranceMs
                            + " ms 编辑列表归一化容差内（期望 "
                            + expect.expectedStartPtsMs() + " ms，实际 "
                            + measure.actualStartPtsMs() + " ms）");
                } else {
                    warnings.add("轨道 " + id + " 起始 PTS 偏移 " + ptsDelta
                            + " ms 超过 ±" + startPtsToleranceMs
                            + " ms 归一化容差，需人工核对（期望 "
                            + expect.expectedStartPtsMs() + " ms，实际 "
                            + measure.actualStartPtsMs() + " ms）");
                }
            }

            checkFrame(failures, id, "首帧",
                    expect.referenceFirstFrameMd5(), measure.actualFirstFrameMd5());
            checkFrame(failures, id, "中帧",
                    expect.referenceMiddleFrameMd5(), measure.actualMiddleFrameMd5());
            checkFrame(failures, id, "尾帧",
                    expect.referenceLastFrameMd5(), measure.actualLastFrameMd5());

            if (!measure.decodeClean()) {
                failures.add("轨道 " + id + " 全片解码存在错误（decodeClean=false）");
            }
        }

        for (String id : actualById.keySet()) {
            if (!expectedById.containsKey(id))
                failures.add("多出未预期轨道 " + id);
        }

        return new VerifyReport(failures.isEmpty(), failures, warnings,
                expectedById.size(), actualById.size(), toleranceMs, startPtsToleranceMs);
    }

    private static void checkFrame(List<String> failures, String trackId, String partLabel,
                                   String expectedHash, String actualHash) {
        String expected = normalizeHash(expectedHash);
        String actual = normalizeHash(actualHash);
        if (expected.isEmpty() || actual.isEmpty() || !expected.equals(actual)) {
            failures.add("轨道 " + trackId + " " + partLabel + "哈希不匹配（参考 "
                    + (expected.isEmpty() ? "缺失" : expected) + "，实际 "
                    + (actual.isEmpty() ? "缺失" : actual) + "）");
        }
    }

    private static String normalizeHash(String value) {
        return value == null ? "" : value.trim().toLowerCase(Locale.ROOT);
    }

    private static long downloadElapsed(long startedAtMs, long finishedAtMs, long nowMs) {
        if (startedAtMs < 0L) return -1L;
        long end = finishedAtMs >= 0L ? finishedAtMs : nowMs;
        return Math.max(0L, end - startedAtMs);
    }

    private static long muxElapsed(long startedAtMs, long finishedAtMs, long nowMs) {
        if (startedAtMs < 0L) return -1L;
        long end = finishedAtMs >= 0L ? finishedAtMs : nowMs;
        return Math.max(0L, end - startedAtMs);
    }

    private static String formatMb(long bytes) {
        return String.format(Locale.ROOT, "%.1f", bytes / BYTES_PER_MB);
    }

    private static String durationLabel(String label, long elapsedMs) {
        if (elapsedMs < 0L) return label + " 未发生";
        return label + " " + String.format(Locale.ROOT, "%.1f", elapsedMs / 1000.0) + " s";
    }

    private static String markdownCell(String value) {
        return (value == null ? "" : value)
                .replace("|", "\\|")
                .replace("\r", " ")
                .replace("\n", " ");
    }

    private static String requireText(String value, String label) {
        if (value == null || value.trim().isEmpty())
            throw new IllegalArgumentException(label + " 不能为空");
        return value.trim();
    }

    private static List<String> immutableStrings(List<String> values, String label) {
        if (values == null) throw new IllegalArgumentException(label + " 不能为空");
        List<String> copy = new ArrayList<>();
        for (String value : values) {
            if (value == null) throw new IllegalArgumentException(label + " 不能包含空项");
            copy.add(value);
        }
        return Collections.unmodifiableList(copy);
    }
}
