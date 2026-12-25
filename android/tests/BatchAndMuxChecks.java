package app.link.mobile;

import java.io.InterruptedIOException;
import java.util.*;

final class BatchAndMuxChecks {
    private static void check(boolean ok, String msg) {
        if (!ok) throw new AssertionError(msg);
    }

    public static void main(String[] args) throws Exception {
        List<Long> cids = List.of(11L, 12L, 13L, 14L, 15L);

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

        // 2. Resolver throwing InterruptedIOException is treated as cancellation, not invalid part.
        BiliMultiSelect.BatchPlan ioCancel = BiliMultiSelect.planBatch(
            Set.of(11L, 12L, 13L), cids, 0,
            (cid, q) -> { throw new InterruptedIOException("user cancel"); }, null, null);
        check(ioCancel.cancelled && ioCancel.toEnqueue.isEmpty() && ioCancel.skippedInvalid == 0,
            "InterruptedIOException cancels batch without false invalid");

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
