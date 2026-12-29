package app.link.mobile;

import java.io.InterruptedIOException;
import java.util.*;

final class BatchAndMuxChecks {
    private static void check(boolean ok, String msg) {
        if (!ok) throw new AssertionError(msg);
    }

    public static void main(String[] args) throws Exception {
        List<Long> cids = List.of(11L, 12L, 13L, 14L, 15L);
        Set<Long> choices = new LinkedHashSet<>(cids);
        BiliMultiSelect.Submission accepted = new BiliMultiSelect.Submission(choices, 80);
        accepted.accepted(11L, 80);
        accepted.accepted(11L, 64);
        accepted.accepted(13L, 64);
        check(accepted.added() == 2 && choices.size() == 5, "only distinct accepted CIDs consume a selection");
        check(accepted.remaining().equals(Set.of(12L, 14L, 15L)), "failed and interrupted CIDs are retained");
        check(accepted.summary().contains("其中 1 集") && accepted.summary().contains("其余 3 集"),
            "actual accepted quality fallback and retained counts");
        check(new BiliMultiSelect.TargetQuality(120).shortLabel().equals("4K")
            && new BiliMultiSelect.TargetQuality(116).shortLabel().equals("1080P60")
            && new BiliMultiSelect.TargetQuality(112).shortLabel().equals("1080P+")
            && new BiliMultiSelect.TargetQuality(80).label().contains("1080P")
            && new BiliMultiSelect.TargetQuality(64).shortLabel().equals("720P")
            && new BiliMultiSelect.TargetQuality(32).shortLabel().equals("480P")
            && !new BiliMultiSelect.TargetQuality(127).label().contains("127P"), "Bili quality codes are not heights");

        // 1. Gate cancellation after 2 resolved parts: remaining 3 must NOT be fetched or marked invalid.
        List<Long> resolved = new ArrayList<>();
        int[] pauses = {0};
        BiliMultiSelect.BatchPlan cancelled = BiliMultiSelect.planBatch(
            new HashSet<>(cids), cids, 64,
            (cid, q) -> {
                resolved.add(cid);
                return new BiliMultiSelect.Resolved("https://cdn.example/" + cid, null, "p" + cid, q, false);
            },
            null,
            new BiliMultiSelect.Gate() {
                @Override public boolean stillValid() { return resolved.size() < 2; }
                @Override public void pauseBetweenParts() { pauses[0]++; }
            });
        check(cancelled.cancelled, "gate cancellation sets cancelled");
        check(resolved.equals(List.of(11L, 12L)), "stops resolving after cancel: " + resolved);
        check(cancelled.skippedInvalid == 0 && cancelled.toEnqueue.size() == 2, "cancel does not misreport invalid");
        check(pauses[0] == 1, "pace pause invoked between parts only: " + pauses[0]);
        check(BiliMultiSelect.summaryText(cancelled).equals("批量入队已取消"), "cancel summary explicit");

        // 2. InterruptedIOException with thread interrupt flag is treated as cancellation, not invalid part.
        BiliMultiSelect.BatchPlan ioCancel = BiliMultiSelect.planBatch(
            Set.of(11L, 12L, 13L), cids, 0,
            (cid, q) -> { Thread.currentThread().interrupt(); throw new InterruptedIOException("user cancel"); },
            null, null);
        Thread.interrupted();
        check(ioCancel.cancelled && ioCancel.toEnqueue.isEmpty() && ioCancel.skippedInvalid == 0,
            "interrupted InterruptedIOException cancels batch without false invalid");

        // 2b. A single SocketTimeoutException skips only that episode and resolves the rest.
        List<Long> timeoutSeen = new ArrayList<>();
        BiliMultiSelect.BatchPlan timedOutPart = BiliMultiSelect.planBatch(
            Set.of(11L, 12L, 13L), cids, 0,
            (cid, q) -> {
                timeoutSeen.add(cid);
                if (cid == 12L) throw new java.net.SocketTimeoutException("connect timed out");
                return new BiliMultiSelect.Resolved("https://cdn.example/" + cid, null, "p" + cid, q > 0 ? q : 64, false);
            }, null, null);
        check(!timedOutPart.cancelled && timeoutSeen.equals(List.of(11L, 12L, 13L))
            && timedOutPart.skippedInvalid == 1 && timedOutPart.toEnqueue.size() == 2,
            "socket timeout skips one part without cancelling remaining selection");
        Thread.interrupted();

        // 3. InterruptedException from pacing restores interrupt flag and stops.
        BiliMultiSelect.BatchPlan intCancel = BiliMultiSelect.planBatch(
            Set.of(11L, 12L, 13L), cids, 0,
            (cid, q) -> new BiliMultiSelect.Resolved("https://cdn.example/" + cid, null, "p" + cid, q > 0 ? q : 64, false),
            null,
            new BiliMultiSelect.Gate() {
                @Override public boolean stillValid() { return true; }
                @Override public void pauseBetweenParts() throws Exception { throw new InterruptedException("stop"); }
            });
        check(intCancel.cancelled && intCancel.toEnqueue.size() == 1 && intCancel.skippedInvalid == 0,
            "pacing interrupt after first part stops cleanly without false invalid");
        Thread.interrupted(); // clear flag for remaining assertions

        // 4. Ordinary per-part failure still skips only that part and continues others.
        BiliMultiSelect.BatchPlan partial = BiliMultiSelect.planBatch(
            Set.of(11L, 12L, 13L), cids, 80,
            (cid, q) -> {
                if (cid == 12L) throw new java.io.IOException("HTTP 429");
                return new BiliMultiSelect.Resolved("https://cdn.example/" + cid, null, "p" + cid, q, false);
            }, null, null);
        check(!partial.cancelled && partial.skippedInvalid == 1 && partial.toEnqueue.size() == 2,
            "single failure does not break others");

        // 5. JoinTracks duration guard: full-length passes; truncated tail (>250ms) fails closed.
        check(JoinTracks.audioPts(Long.MIN_VALUE, -23000, 44100) == -23000, "negative priming intact");
        long fixed = JoinTracks.audioPts(1783529319L, 1783529297L, 44100);
        check(fixed == 1783529569L, "RMX2176 AAC boundary regression");
        check(JoinTracks.audioPts(fixed, 1783552517L, 44100) == 1783552517L, "no cumulative shift");
        check(JoinTracks.audioPts(1000, 1000, 48000) == 1250, "equal timestamps");
        try {
            JoinTracks.audioPts(50000, 27000, 44100);
            throw new AssertionError("reject whole frame regression");
        } catch (java.io.IOException expected) { }
        long near = JoinTracks.audioPts(1783529274L, 1783529297L, 44100);
        check(near > 1783529274L + 99 + 23, "tiny positive step survives writer rounding");
        check(JoinTracks.audioPts(near, 1783552517L, 44100) == 1783552517L, "writer guard does not shift next frame");
        long h = 3_660_000_000L; // 61 minutes in microseconds
        check(JoinTracks.durationsMatch(h, h, h, h), "full match passes");
        check(JoinTracks.durationsMatch(h, h, h - 100_000L, h), "tiny B-frame rounding tolerated");
        check(!JoinTracks.durationsMatch(h, h, h - 120_000_000L, h), "120s missing video tail rejected");
        check(!JoinTracks.durationsMatch(h, h, h, h - 120_000_000L), "120s missing audio tail rejected");
        check(!JoinTracks.durationsMatch(h, h, 0L, h), "empty output track rejected");
        check(!JoinTracks.durationsMatch(h, h - 120_000_000L, h, h - 120_000_000L), "source pair mismatch: truncated input audio 120s shorter than video rejected");
        check(JoinTracks.durationsMatch(h, h + 50_000L, h, h + 50_000L), "50ms priming delta between input tracks accepted");
        check(JoinTracks.durationsMatch(h, h + 200_000L, h, h + 200_000L), "200ms source pair delta accepted");
        check(!JoinTracks.durationsMatch(h, h - 2_000_000L, h, h - 2_000_000L), "61-min clip missing 2s source audio tail rejected");
        check(!JoinTracks.durationsMatch(h, h, h, h - 2_000_000L), "61-min output missing 2s muxed audio tail rejected");
        check(!JoinTracks.durationsMatch(h, h + 800_000L, h, h + 800_000L), "800ms source pair mismatch above 500ms rejected");
        long base60 = 3_600_000_000L;
        check(JoinTracks.durationsMatch(base60, base60, base60 - 1_000_000L, base60), "60-min 1.0s boundary tolerated");
        check(!JoinTracks.durationsMatch(base60, base60, base60 + 1_000_001L, base60), "60-min over 1s boundary rejected");
        check(!JoinTracks.durationsMatch(base60, base60, base60 - 1_500_000L, base60), "60-min 1.5s missing video tail rejected");
        check(!JoinTracks.durationsMatch(base60, base60, base60 - 2_000_000L, base60 - 2_000_000L), "60-min both tracks missing 2s tail rejected");
        // Shared base ignores negative AAC priming: audio and video both keep their relative offset.
        check(JoinTracks.commonBase(0L, -21_333L) == 0L, "negative audio priming never pulls base below zero");
        check(JoinTracks.commonBase(40_000L, -21_333L) == 40_000L, "positive video start used when audio starts negative");
        check(JoinTracks.commonBase(5_000L, 2_000L) == 2_000L, "earliest non-negative timestamp chosen");
        check(JoinTracks.commonBase(-5_000L, -2_000L) == 0L, "all-negative timestamps fall back to zero");
        check(JoinTracks.commonBase(-80_000L, -213_000L) == 0L, "both negative video and audio starts fall back to zero");
        check(JoinTracks.commonBase(-213_000L, 15_000L) == 15_000L, "negative video start with positive audio chooses audio");
        // CancellationException thrown by coroutine pacing must propagate, never be swallowed as plan.cancelled.
        final boolean[] cancelEscaped = {false};
        try {
            BiliMultiSelect.planBatch(Set.of(11L, 12L, 13L), cids, 0,
                (cid, q) -> new BiliMultiSelect.Resolved("https://cdn.example/" + cid, null, "p" + cid, q, false),
                null,
                new BiliMultiSelect.Gate() {
                    @Override public boolean stillValid() { return true; }
                    @Override public void pauseBetweenParts() { throw new java.util.concurrent.CancellationException("job cancelled"); }
                });
        } catch (java.util.concurrent.CancellationException expected) {
            cancelEscaped[0] = true;
        }
        check(cancelEscaped[0], "coroutine CancellationException escapes planBatch so caller restores selection");

        // 6. A11-023 offline-timeout card must not spin forever or claim completion, and offers recovery.
        TaskSnapshot.Card directTimeout = TaskSnapshot.build(
            "a".repeat(64), "sample.mp4", "网络未恢复，请联网后继续下载。", null, null,
            false, false, false, null, false, false, 3_145_728L, 96L * 1024 * 1024);
        check(directTimeout.phase == TaskSnapshot.Phase.INTERRUPTED, "offline timeout is INTERRUPTED");
        check(!directTimeout.canOpen && !directTimeout.canPause, "offline timeout never openable or pausable");
        check(directTimeout.statusText.contains("已缓存断点 3.0 MB / 96.0 MB"), "checkpoint size shown: " + directTimeout.statusText);
        check(directTimeout.canDiscard, "can remove stuck task");
        TaskSnapshot.Card directDeco = TaskSnapshot.recovery(directTimeout, "请在新建页重新导入同一直链", false, false);
        check(directDeco.statusText.startsWith("请在新建页重新导入同一直链"), "actionable reimport hint: " + directDeco.statusText);
        check(directDeco.statusText.contains("网络未恢复"), "keeps cause reason: " + directDeco.statusText);

        TaskSnapshot.Card sealedTimeout = TaskSnapshot.build(
            "b".repeat(64), "sample.mp4", "网络未恢复，请联网后继续下载。", null, "sealed-value",
            false, false, false, null, false, false, 3_145_728L, 96L * 1024 * 1024);
        check(sealedTimeout.canRestoreSealed, "sealed link offers direct resume button");
        check(!sealedTimeout.canResume, "sealed resume uses canRestoreSealed channel");

        System.out.println("PASS batch gate, mux duration guard and offline-timeout card checks");
    }
}
