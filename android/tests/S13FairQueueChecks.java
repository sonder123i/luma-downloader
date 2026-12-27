package app.link.mobile;

import java.util.ArrayList;
import java.util.List;

/** Pure-JVM deterministic assertions for aging priority and fair slot scheduling. */
public final class S13FairQueueChecks {
    private static int passed;

    private S13FairQueueChecks() {}

    private static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
        passed++;
    }

    private static void expectIllegalArgument(Call call, String label) {
        try {
            call.run();
        } catch (IllegalArgumentException expected) {
            check(expected.getMessage() != null && !expected.getMessage().trim().isEmpty(),
                    label + " has message");
            return;
        } catch (Exception other) {
            throw new AssertionError(label + " threw unexpected " + other, other);
        }
        throw new AssertionError(label + " did not throw");
    }

    private interface Call {
        void run() throws Exception;
    }

    private static FairQueueScheduler.JobView find(List<FairQueueScheduler.JobView> views, String id) {
        for (FairQueueScheduler.JobView view : views) if (view.id.equals(id)) return view;
        return null;
    }

    private static List<String> ids(List<FairQueueScheduler.JobView> views) {
        List<String> out = new ArrayList<>();
        for (FairQueueScheduler.JobView view : views) out.add(view.id);
        return out;
    }

    private static void agingFormulaAndConstructor() {
        check(FairQueueScheduler.effectivePriority(1, 0, 0, 1000) == 1,
                "no wait keeps base priority");
        check(FairQueueScheduler.effectivePriority(1, 0, 999, 1000) == 1,
                "interval - 1ms gives no boost");
        check(FairQueueScheduler.effectivePriority(1, 0, 1000, 1000) == 2,
                "exact interval gives +1");
        check(FairQueueScheduler.effectivePriority(1, 0, 1999, 1000) == 2,
                "just before second interval still +1");
        check(FairQueueScheduler.effectivePriority(1, 0, 2000, 1000) == 3,
                "second interval gives +2");
        check(FairQueueScheduler.effectivePriority(1, 0, 10_000, 1000) == 11,
                "boost capped at base + maxBoostSteps");
        check(FairQueueScheduler.effectivePriority(1, 0, 1_000_000, 1000) == 11,
                "long wait never exceeds effective cap for base 1");
        check(FairQueueScheduler.effectivePriority(10, 0, 0, 1000) == 10,
                "base 10 start");
        check(FairQueueScheduler.effectivePriority(10, 0, 100_000, 1000) == 15,
                "base 10 capped at global effective cap 15");
        check(FairQueueScheduler.effectivePriority(0, 0, 100_000, 1000) == 10,
                "base 0 cap min(15, 0+10)=10");
        check(FairQueueScheduler.effectivePriority(1, 5000, 4000, 1000) == 1,
                "clock rollback produces zero boost, not negative");
        check(FairQueueScheduler.effectivePriority(1, 5000, 5000, 1000) == 1,
                "zero elapsed gives zero boost");
        check(FairQueueScheduler.effectivePriority(1, 0, 100_000, 0) == 1,
                "zero aging interval disables aging");
        check(FairQueueScheduler.effectivePriority(1, 0, 100_000, -5) == 1,
                "negative aging interval disables aging");
        check(FairQueueScheduler.effectivePriority(-5, 0, 0, 1000) == 0,
                "low base priority clamped to 0");
        check(FairQueueScheduler.effectivePriority(99, 0, 0, 1000) == 10,
                "high base priority clamped to 10");
        check(FairQueueScheduler.effectivePriority(1, 0, 1000, 1000, 3) == 2
                && FairQueueScheduler.effectivePriority(1, 0, 10_000, 1000, 3) == 4,
                "explicit maxBoostSteps overload");

        expectIllegalArgument(() -> new FairQueueScheduler(0, 1, 1000),
                "maxConcurrent 0 rejected");
        expectIllegalArgument(() -> new FairQueueScheduler(33, 1, 1000),
                "maxConcurrent 33 rejected");
        expectIllegalArgument(() -> new FairQueueScheduler(1, 0, 1000),
                "perSourceLimit 0 rejected");
        expectIllegalArgument(() -> new FairQueueScheduler(1, 33, 1000),
                "perSourceLimit 33 rejected");
        FairQueueScheduler defaults = new FairQueueScheduler();
        check(defaults.maxConcurrent() == 3 && defaults.perSourceLimit() == 2
                && defaults.agingIntervalMs() == 1000L, "default scheduler configuration");
    }

    private static void agingPreventsStarvation() {
        // Without aging: constant fresh priority-10 jobs keep p1 (priority 1) queued forever.
        FairQueueScheduler noAging = new FairQueueScheduler(1, 1, 0);
        check(noAging.enqueue("p1", 1, "slow", 0), "enqueue p1 noAging");
        check(noAging.enqueue("h0", 10, "fast", 0), "enqueue h0 noAging");
        List<FairQueueScheduler.JobView> initialNoAging = noAging.pump(0);
        check(initialNoAging.size() == 1 && initialNoAging.get(0).id.equals("h0"),
                "noAging starts high priority first even though p1 arrived first");
        String currentNoAging = "h0";
        for (int step = 1; step <= 30; step++) {
            long now = step * 500L;
            check(noAging.complete(currentNoAging, now), "noAging complete " + step);
            check(noAging.enqueue("h" + step, 10, "fast", now), "noAging enqueue high " + step);
            List<FairQueueScheduler.JobView> started = noAging.pump(now);
            check(started.size() == 1, "noAging keeps one slot filled " + step);
            currentNoAging = started.get(0).id;
            check(!currentNoAging.equals("p1"), "without aging p1 is starved at step " + step);
            check(noAging.runningCount() == 1 && noAging.runningCount("fast") == 1
                    && noAging.runningCount("slow") == 0, "noAging slot bounds " + step);
        }
        FairQueueScheduler.JobView starved = noAging.job("p1", 30_000);
        check(starved != null && starved.status == FairQueueScheduler.Status.QUEUED
                && starved.effectivePriority == 1, "p1 remained low priority without aging");

        // With aging: p1's effective priority rises and wins within a bounded number of steps.
        FairQueueScheduler aging = new FairQueueScheduler(1, 1, 1000);
        check(aging.enqueue("p1", 1, "slow", 0), "enqueue p1 aging");
        check(aging.enqueue("h0", 10, "fast", 0), "enqueue h0 aging");
        List<FairQueueScheduler.JobView> initial = aging.pump(0);
        check(initial.size() == 1 && initial.get(0).id.equals("h0"),
                "aging initially still prefers high priority");
        String current = "h0";
        int p1Step = -1;
        for (int step = 1; step <= 40; step++) {
            long now = step * 500L;
            check(aging.complete(current, now), "aging complete " + step);
            check(aging.enqueue("h" + step, 10, "fast", now), "aging enqueue high " + step);
            List<FairQueueScheduler.JobView> started = aging.pump(now);
            check(!started.isEmpty(), "aging pump starts some job at step " + step);
            for (FairQueueScheduler.JobView view : started) {
                check(aging.runningCount() <= 1 && aging.runningCount("fast") <= 1
                        && aging.runningCount("slow") <= 1, "aging slot limits step " + step);
            }
            current = started.get(0).id;
            if ("p1".equals(current)) {
                p1Step = step;
                break;
            }
        }
        check(p1Step > 0 && p1Step < 40, "aging selects p1 in finite steps: " + p1Step);
        long p1StartMs = p1Step * 500L;
        FairQueueScheduler.JobView runningP1 = aging.job("p1", p1StartMs);
        check(runningP1 != null && runningP1.status == FairQueueScheduler.Status.RUNNING
                && runningP1.startedAtMs == p1StartMs
                && runningP1.effectivePriority >= 10,
                "p1 is RUNNING with boosted effective priority");
        check(aging.runningCount() == 1 && aging.runningCount("slow") == 1,
                "p1 occupies the only slot after winning");

        // Scheduler clock rollback does not subtract boost.
        FairQueueScheduler rollback = new FairQueueScheduler(1, 1, 1000);
        rollback.enqueue("r", 2, "s", 5000);
        FairQueueScheduler.JobView back = rollback.job("r", 4000);
        check(back != null && back.effectivePriority == 2 && back.status == FairQueueScheduler.Status.QUEUED,
                "scheduler clock rollback keeps base priority");
    }

    private static void perSourceLimitAndFifo() {
        FairQueueScheduler scheduler = new FairQueueScheduler(2, 1, 10_000);
        check(scheduler.enqueue("a1", 5, "sourceA", 0), "enqueue a1");
        check(scheduler.enqueue("a2", 4, "sourceA", 0), "enqueue a2");
        check(scheduler.enqueue("b1", 1, "sourceB", 0), "enqueue b1");
        List<FairQueueScheduler.JobView> first = scheduler.pump(0);
        check(ids(first).equals(List.of("a1", "b1")),
                "perSourceLimit=1 starts a1 then fills slot with other source instead of a2");
        check(scheduler.runningCount() == 2 && scheduler.runningCount("sourceA") == 1
                && scheduler.runningCount("sourceB") == 1, "exact running counts after first pump");
        check(scheduler.job("a2", 0).status == FairQueueScheduler.Status.QUEUED,
                "same-source a2 remains queued");
        check(scheduler.complete("a1", 100), "complete a1");
        List<FairQueueScheduler.JobView> second = scheduler.pump(100);
        check(ids(second).equals(List.of("a2")), "a2 starts once sourceA slot frees");
        check(scheduler.runningCount() == 2 && scheduler.runningCount("sourceA") == 1,
                "per-source running count still 1 after a2 starts");
        check(scheduler.complete("b1", 200) && scheduler.complete("a2", 200),
                "complete remaining jobs");
        check(scheduler.runningCount() == 0 && scheduler.pump(200).isEmpty(),
                "no running jobs after all complete");

        FairQueueScheduler fifo = new FairQueueScheduler(1, 1, 0);
        check(fifo.enqueue("first", 5, "x", 0) && fifo.enqueue("second", 5, "y", 0)
                && fifo.enqueue("third", 5, "z", 0), "enqueue equal priority jobs");
        check(ids(fifo.snapshot(0)).equals(List.of("first", "second", "third")),
                "snapshot equal effective priority sorted by FIFO submission");
        check(ids(fifo.pump(0)).equals(List.of("first")), "pump picks first FIFO");
        check(fifo.complete("first", 10) && ids(fifo.pump(10)).equals(List.of("second")),
                "next FIFO after complete");
        check(fifo.complete("second", 20) && ids(fifo.pump(20)).equals(List.of("third")),
                "last FIFO after complete");

        // Priority clamp + snapshot fields/defaults.
        FairQueueScheduler clamp = new FairQueueScheduler(1, 1, 0);
        check(clamp.enqueue("high", 99, "s", 0) && clamp.enqueue("low", -5, null, 0),
                "enqueue clamped priorities and default source");
        List<FairQueueScheduler.JobView> views = clamp.snapshot(0);
        check(ids(views).equals(List.of("high", "low")), "snapshot effective order high first");
        FairQueueScheduler.JobView high = find(views, "high");
        FairQueueScheduler.JobView low = find(views, "low");
        check(high.priority == 10 && high.basePriority == 10 && high.effectivePriority == 10
                && high.status == FairQueueScheduler.Status.QUEUED
                && high.startedAtMs == -1 && high.doneAtMs == -1 && high.createdAtMs == 0
                && high.submittedOrder == 1, "high JobView clamped and initialized");
        check(low.priority == 0 && low.basePriority == 0 && low.effectivePriority == 0
                && "default".equals(low.sourceKey) && low.submittedOrder == 2,
                "low priority clamped to 0 and null source defaults to default");
    }

    private static void pauseResumeCancelAndDuplicates() {
        FairQueueScheduler scheduler = new FairQueueScheduler(1, 1, 1000);
        check(scheduler.enqueue("p", 2, "A", 0), "enqueue p");
        check(scheduler.enqueue("q", 1, "B", 0), "enqueue q");
        check(ids(scheduler.pump(0)).equals(List.of("p")), "p starts first");
        check(scheduler.pause("p", 500), "pause RUNNING p");
        FairQueueScheduler.JobView pausedP = scheduler.job("p", 500);
        check(pausedP.status == FairQueueScheduler.Status.PAUSED
                && scheduler.runningCount() == 0, "pause releases running slot");
        check(ids(scheduler.pump(500)).equals(List.of("q")), "q fills released slot");
        check(scheduler.job("p", 6000).effectivePriority == 2,
                "paused job does not keep aging");
        check(scheduler.resume("p", 2000), "resume paused p");
        FairQueueScheduler.JobView resumed = scheduler.job("p", 2000);
        check(resumed.status == FairQueueScheduler.Status.QUEUED && resumed.queuedSinceMs == 2000
                && resumed.effectivePriority == 2, "resume re-queues with saved boost");
        check(scheduler.job("p", 2999).effectivePriority == 2
                && scheduler.job("p", 3000).effectivePriority == 3,
                "resumed queue aging restarts from resume time");
        check(scheduler.complete("q", 3000), "complete q");
        check(ids(scheduler.pump(3000)).equals(List.of("p")), "p starts again after q");
        check(scheduler.cancel("p", 4000), "cancel RUNNING p");
        FairQueueScheduler.JobView cancelled = scheduler.job("p", 4000);
        check(cancelled.status == FairQueueScheduler.Status.CANCELLED
                && cancelled.doneAtMs == 4000 && scheduler.runningCount() == 0,
                "cancel running frees slot and sets doneAtMs");
        check(!scheduler.cancel("p", 4100) && !scheduler.complete("p", 4100),
                "cancel/complete terminal job returns false");
        check(!scheduler.pause("missing", 4000) && !scheduler.resume("missing", 4000)
                && !scheduler.cancel("missing", 4000) && !scheduler.complete("missing", 4000),
                "unknown job operations return false");

        // Paused job keeps previously earned boost and does not gain more while paused.
        FairQueueScheduler boost = new FairQueueScheduler(1, 1, 1000);
        check(boost.enqueue("blocker", 10, "X", 0), "enqueue blocker");
        check(boost.enqueue("waiter", 1, "Y", 0), "enqueue waiter");
        check(ids(boost.pump(0)).equals(List.of("blocker")), "blocker starts");
        check(boost.job("waiter", 2500).effectivePriority == 3,
                "waiter earned +2 after 2500ms");
        check(boost.pause("waiter", 2500), "pause queued waiter freezes boost");
        check(boost.job("waiter", 2500).status == FairQueueScheduler.Status.PAUSED,
                "waiter paused");
        check(boost.job("waiter", 10_000).effectivePriority == 3,
                "paused waiter retains boost without new aging");
        check(boost.resume("waiter", 10_000), "resume waiter");
        check(boost.job("waiter", 10_000).effectivePriority == 3,
                "resume retains saved boost immediately");
        check(boost.job("waiter", 10_999).effectivePriority == 3,
                "resumed waiter interval-1ms adds nothing");
        check(boost.job("waiter", 11_000).effectivePriority == 4,
                "resumed waiter adds +1 after new interval");
        check(boost.job("waiter", 30_000).effectivePriority == 11,
                "resumed waiter total boost still capped");
        check(boost.complete("blocker", 30_000), "complete blocker");

        // Duplicate ids are rejected; clamping and invalid ids behave safely.
        FairQueueScheduler dup = new FairQueueScheduler(1, 1, 0);
        check(dup.enqueue("same", 1, "s", 0), "first enqueue same id succeeds");
        check(!dup.enqueue("same", 9, "other", 10), "duplicate id rejected");
        check(!dup.enqueue(" ", 1, "s", 10) && !dup.enqueue(null, 1, "s", 10),
                "blank/null id rejected");
        check(dup.snapshot(0).size() == 1 && dup.job("same", 0).basePriority == 1,
                "duplicate enqueue did not overwrite existing job");
        check(dup.cancel("same", 20), "cancel queued job");
        check(!dup.enqueue("same", 1, "s", 30), "cancelled id still considered duplicate");

        // Slot accounting after RUNNING cancel and refill.
        FairQueueScheduler slots = new FairQueueScheduler(2, 1, 1000);
        slots.enqueue("r1", 10, "A", 0);
        slots.enqueue("r2", 5, "A", 0);
        slots.enqueue("r3", 4, "B", 0);
        slots.enqueue("r4", 3, "C", 0);
        check(ids(slots.pump(0)).equals(List.of("r1", "r3")), "slots initial fill");
        check(slots.cancel("r1", 100), "cancel running r1");
        check(slots.runningCount() == 1, "cancel reduced running count");
        check(ids(slots.pump(100)).equals(List.of("r2")), "r2 refills slot");
        check(slots.runningCount() == 2 && slots.runningCount("A") == 1
                && slots.runningCount("B") == 1 && slots.runningCount("C") == 0,
                "slot counts remain exact after cancel/refill");
    }

    public static void main(String[] args) {
        agingFormulaAndConstructor();
        agingPreventsStarvation();
        perSourceLimitAndFifo();
        pauseResumeCancelAndDuplicates();
        System.out.println("PASS " + passed + " S13FairQueueChecks");
    }
}
