package app.link.mobile;

import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Pure-JDK deterministic scheduling kernel with aging priority, global concurrency
 * and per-source concurrency limits. Time is always injected as {@code nowMs};
 * no system clock, sleeping, network or Android dependency is used.
 *
 * <p>Aging formula (agingIntervalMs &gt; 0):
 * {@code boost = min(maxBoostSteps, max(0, nowMs - queuedSinceMs) / agingIntervalMs)};
 * {@code effective = min(min(15, basePriority + maxBoostSteps), basePriority + boost)}.
 * Priority input is clamped to [0, 10]. Entering RUNNING/PAUSED freezes earned boost;
 * resuming preserves it and starts a new queue timer. Scheduler methods are synchronized.</p>
 */
public final class FairQueueScheduler {
    public static final int MIN_PRIORITY = 0;
    public static final int MAX_PRIORITY = 10;
    public static final int DEFAULT_MAX_BOOST_STEPS = 10;
    public static final int EFFECTIVE_CAP_LIMIT = 15;
    public static final int DEFAULT_MAX_CONCURRENT = 3;
    public static final int DEFAULT_PER_SOURCE_LIMIT = 2;
    public static final long DEFAULT_AGING_INTERVAL_MS = 1000L;
    public static final int CONCURRENCY_LIMIT_MAX = 32;

    private final Map<String, Job> jobs = new LinkedHashMap<>();
    private final int maxConcurrent;
    private final int perSourceLimit;
    private final long agingIntervalMs;
    private long nextSubmittedOrder;
    private long lastNowMs;

    public FairQueueScheduler() {
        this(DEFAULT_MAX_CONCURRENT, DEFAULT_PER_SOURCE_LIMIT, DEFAULT_AGING_INTERVAL_MS);
    }

    public FairQueueScheduler(int maxConcurrent, int perSourceLimit, long agingIntervalMs) {
        if (maxConcurrent < 1 || maxConcurrent > CONCURRENCY_LIMIT_MAX) {
            throw new IllegalArgumentException("maxConcurrent 必须在 1..32 之间");
        }
        if (perSourceLimit < 1 || perSourceLimit > CONCURRENCY_LIMIT_MAX) {
            throw new IllegalArgumentException("perSourceLimit 必须在 1..32 之间");
        }
        this.maxConcurrent = maxConcurrent;
        this.perSourceLimit = perSourceLimit;
        this.agingIntervalMs = agingIntervalMs;
    }

    public int maxConcurrent() {
        return maxConcurrent;
    }

    public int perSourceLimit() {
        return perSourceLimit;
    }

    public long agingIntervalMs() {
        return agingIntervalMs;
    }

    public enum Status { QUEUED, RUNNING, PAUSED, CANCELLED, DONE }

    /** Immutable job snapshot. priority and basePriority both expose the clamped base priority. */
    public static final class JobView {
        public final String id;
        public final int priority;
        public final int basePriority;
        public final int effectivePriority;
        public final Status status;
        public final long queuedSinceMs;
        public final long startedAtMs;
        public final long doneAtMs;
        public final String sourceKey;
        public final long submittedOrder;
        public final long createdAtMs;

        JobView(Job job, int effectivePriority) {
            this.id = job.id;
            this.priority = job.basePriority;
            this.basePriority = job.basePriority;
            this.effectivePriority = effectivePriority;
            this.status = job.status;
            this.queuedSinceMs = job.queuedSinceMs;
            this.startedAtMs = job.startedAtMs;
            this.doneAtMs = job.doneAtMs;
            this.sourceKey = job.sourceKey;
            this.submittedOrder = job.submittedOrder;
            this.createdAtMs = job.createdAtMs;
        }

        public String id() { return id; }
        public int priority() { return priority; }
        public int basePriority() { return basePriority; }
        public int effectivePriority() { return effectivePriority; }
        public Status status() { return status; }
        public long queuedSinceMs() { return queuedSinceMs; }
        public long startedAtMs() { return startedAtMs; }
        public long doneAtMs() { return doneAtMs; }
        public String sourceKey() { return sourceKey; }
        public long submittedOrder() { return submittedOrder; }
        public long createdAtMs() { return createdAtMs; }
    }

    private static final class Job {
        final String id;
        final int basePriority;
        final String sourceKey;
        final long createdAtMs;
        final long submittedOrder;
        Status status = Status.QUEUED;
        long queuedSinceMs;
        long startedAtMs = -1L;
        long doneAtMs = -1L;
        int savedBoost;

        Job(String id, int basePriority, String sourceKey, long nowMs, long submittedOrder) {
            this.id = id;
            this.basePriority = basePriority;
            this.sourceKey = sourceKey;
            this.createdAtMs = nowMs;
            this.queuedSinceMs = nowMs;
            this.submittedOrder = submittedOrder;
        }
    }

    /** Pure aging calculation for one continuous queue wait; negative elapsed is treated as 0. */
    public static int effectivePriority(int basePriority, long queuedSinceMs, long nowMs,
                                        long agingIntervalMs) {
        return effectivePriority(basePriority, queuedSinceMs, nowMs, agingIntervalMs,
                DEFAULT_MAX_BOOST_STEPS);
    }

    /** Pure aging calculation with explicit maxBoostSteps. */
    public static int effectivePriority(int basePriority, long queuedSinceMs, long nowMs,
                                        long agingIntervalMs, int maxBoostSteps) {
        int base = clampPriority(basePriority);
        if (agingIntervalMs <= 0L || maxBoostSteps <= 0) return base;
        long waited = safeWait(queuedSinceMs, nowMs);
        long rawSteps = waited / agingIntervalMs;
        long boost = Math.min((long) maxBoostSteps, rawSteps);
        int cap = (int) Math.min((long) EFFECTIVE_CAP_LIMIT, (long) base + maxBoostSteps);
        return (int) Math.min((long) cap, (long) base + boost);
    }

    /** Adds a new unique job; duplicate id (including completed/cancelled) returns false. */
    public synchronized boolean enqueue(String id, int basePriority, String sourceKey, long nowMs) {
        lastNowMs = nowMs;
        String cleanId = normalizeId(id);
        if (cleanId == null || jobs.containsKey(cleanId)) return false;
        String source = sourceKey == null || sourceKey.trim().isEmpty()
                ? "default" : sourceKey.trim();
        Job job = new Job(cleanId, clampPriority(basePriority), source, nowMs, ++nextSubmittedOrder);
        jobs.put(cleanId, job);
        return true;
    }

    /**
     * Starts one eligible queued job if global and per-source slots are available.
     * Returns its immutable view, or null when no job can run now.
     */
    public synchronized JobView pickNext(long nowMs) {
        lastNowMs = nowMs;
        return pickNextInternal(nowMs);
    }

    /** Fills currently free slots in deterministic order and returns the newly started jobs. */
    public synchronized List<JobView> pump(long nowMs) {
        lastNowMs = nowMs;
        List<JobView> started = new ArrayList<>();
        while (runningCount() < maxConcurrent) {
            JobView next = pickNextInternal(nowMs);
            if (next == null) break;
            started.add(next);
        }
        return Collections.unmodifiableList(started);
    }

    public synchronized List<JobView> tick(long nowMs) {
        return pump(nowMs);
    }

    /** Convenience tick using the last injected time (for callers that already advanced time). */
    public synchronized List<JobView> tick() {
        return pump(lastNowMs);
    }

    /** Pauses RUNNING (releasing its slot) or QUEUED (freezing current boost). */
    public synchronized boolean pause(String id, long nowMs) {
        lastNowMs = nowMs;
        Job job = find(id);
        if (job == null) return false;
        if (job.status == Status.QUEUED) {
            freezeQueuedBoost(job, nowMs);
            job.status = Status.PAUSED;
            job.queuedSinceMs = nowMs;
            return true;
        }
        if (job.status == Status.RUNNING) {
            job.status = Status.PAUSED;
            job.queuedSinceMs = nowMs;
            return true;
        }
        return false;
    }

    /** Resumes PAUSED to QUEUED, preserving savedBoost and resetting queue wait start. */
    public synchronized boolean resume(String id, long nowMs) {
        lastNowMs = nowMs;
        Job job = find(id);
        if (job == null || job.status != Status.PAUSED) return false;
        job.status = Status.QUEUED;
        job.queuedSinceMs = nowMs;
        return true;
    }

    /** Cancels QUEUED/PAUSED/RUNNING; RUNNING cancellation releases its concurrency slot. */
    public synchronized boolean cancel(String id, long nowMs) {
        lastNowMs = nowMs;
        Job job = find(id);
        if (job == null) return false;
        if (job.status != Status.QUEUED && job.status != Status.PAUSED
                && job.status != Status.RUNNING) return false;
        if (job.status == Status.QUEUED) freezeQueuedBoost(job, nowMs);
        job.status = Status.CANCELLED;
        job.doneAtMs = nowMs;
        return true;
    }

    /** Completes RUNNING job and releases its slot; non-running returns false. */
    public synchronized boolean complete(String id, long nowMs) {
        lastNowMs = nowMs;
        Job job = find(id);
        if (job == null || job.status != Status.RUNNING) return false;
        job.status = Status.DONE;
        job.doneAtMs = nowMs;
        return true;
    }

    /** Snapshot at the last injected time (updated by mutations/pump/pick/snapshot(now)). */
    public synchronized List<JobView> snapshot() {
        return snapshotAt(lastNowMs);
    }

    /** Snapshot evaluated at an explicit injected time, sorted by effectivePriority desc then FIFO. */
    public synchronized List<JobView> snapshot(long nowMs) {
        return snapshotAt(nowMs);
    }

    public synchronized JobView job(String id, long nowMs) {
        Job job = find(id);
        return job == null ? null : view(job, nowMs);
    }

    public synchronized JobView job(String id) {
        return job(id, lastNowMs);
    }

    public synchronized int runningCount() {
        int count = 0;
        for (Job job : jobs.values()) if (job.status == Status.RUNNING) count++;
        return count;
    }

    public synchronized int runningCount(String sourceKey) {
        String source = sourceKey == null || sourceKey.trim().isEmpty()
                ? "default" : sourceKey.trim();
        int count = 0;
        for (Job job : jobs.values()) {
            if (job.status == Status.RUNNING && job.sourceKey.equals(source)) count++;
        }
        return count;
    }

    private List<JobView> snapshotAt(long nowMs) {
        List<Job> ordered = new ArrayList<>(jobs.values());
        ordered.sort((a, b) -> {
            int c = Integer.compare(jobEffective(b, nowMs), jobEffective(a, nowMs));
            if (c != 0) return c;
            return Long.compare(a.submittedOrder, b.submittedOrder);
        });
        List<JobView> out = new ArrayList<>(ordered.size());
        for (Job job : ordered) out.add(view(job, nowMs));
        return Collections.unmodifiableList(out);
    }

    private JobView pickNextInternal(long nowMs) {
        if (runningCount() >= maxConcurrent) return null;
        Job best = null;
        int bestEffective = Integer.MIN_VALUE;
        for (Job job : jobs.values()) {
            if (job.status != Status.QUEUED) continue;
            if (runningCount(job.sourceKey) >= perSourceLimit) continue;
            int effective = jobEffective(job, nowMs);
            if (best == null || effective > bestEffective
                    || (effective == bestEffective && job.submittedOrder < best.submittedOrder)) {
                best = job;
                bestEffective = effective;
            }
        }
        if (best == null) return null;
        freezeQueuedBoost(best, nowMs);
        best.status = Status.RUNNING;
        best.startedAtMs = nowMs;
        return view(best, nowMs);
    }

    private JobView view(Job job, long nowMs) {
        return new JobView(job, jobEffective(job, nowMs));
    }

    private Job find(String id) {
        String cleanId = normalizeId(id);
        return cleanId == null ? null : jobs.get(cleanId);
    }

    private int jobEffective(Job job, long nowMs) {
        int base = job.basePriority;
        int cap = (int) Math.min((long) EFFECTIVE_CAP_LIMIT,
                (long) base + DEFAULT_MAX_BOOST_STEPS);
        if (job.status == Status.QUEUED) {
            int current = waitBoost(job.queuedSinceMs, nowMs, agingIntervalMs);
            int total = Math.min(DEFAULT_MAX_BOOST_STEPS, job.savedBoost + current);
            return Math.min(cap, base + total);
        }
        return Math.min(cap, base + job.savedBoost);
    }

    private void freezeQueuedBoost(Job job, long nowMs) {
        if (job.status != Status.QUEUED) return;
        int current = waitBoost(job.queuedSinceMs, nowMs, agingIntervalMs);
        job.savedBoost = Math.min(DEFAULT_MAX_BOOST_STEPS, job.savedBoost + current);
    }

    private static int waitBoost(long queuedSinceMs, long nowMs, long agingIntervalMs) {
        if (agingIntervalMs <= 0L) return 0;
        long waited = safeWait(queuedSinceMs, nowMs);
        return (int) Math.min((long) DEFAULT_MAX_BOOST_STEPS, waited / agingIntervalMs);
    }

    private static long safeWait(long queuedSinceMs, long nowMs) {
        if (nowMs <= queuedSinceMs) return 0L;
        long diff = nowMs - queuedSinceMs;
        return diff < 0L ? 0L : diff;
    }

    private static int clampPriority(int priority) {
        return Math.max(MIN_PRIORITY, Math.min(MAX_PRIORITY, priority));
    }

    private static String normalizeId(String id) {
        if (id == null) return null;
        String trimmed = id.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }
}
