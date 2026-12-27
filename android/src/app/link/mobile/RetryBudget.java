package app.link.mobile;

import java.util.Locale;

/**
 * Shared retry budget for a single download range (track or segment).
 *
 * <p>Outer range retries, per-segment retries and candidate-node switches must
 * draw from the same ledger instead of each loop assuming it still owns three
 * retries. Time is always passed in by the caller as {@code nowMs}; this class
 * never sleeps and never performs IO.</p>
 */
public final class RetryBudget {
    /** Existing RangeFile/SegmentedRangeDownloader first retry wait is 600 ms. */
    private static final long BASE_BACKOFF_MS = 600L;

    private RetryBudget() {}

    public record Policy(int maxTotalAttempts, long maxElapsedMs,
                         long minBackoffMs, long maxBackoffMs) {
        public Policy {
            if (maxTotalAttempts < 1)
                throw new IllegalArgumentException("maxTotalAttempts 必须大于等于 1");
            if (maxElapsedMs <= 0L)
                throw new IllegalArgumentException("maxElapsedMs 必须大于 0");
            if (minBackoffMs < 0L)
                throw new IllegalArgumentException("minBackoffMs 必须大于等于 0");
            if (maxBackoffMs < minBackoffMs)
                throw new IllegalArgumentException("maxBackoffMs 必须大于等于 minBackoffMs");
        }

        public static Policy of(int maxTotalAttempts, long maxElapsedMs,
                                long minBackoffMs, long maxBackoffMs) {
            return new Policy(maxTotalAttempts, maxElapsedMs, minBackoffMs, maxBackoffMs);
        }

        /**
         * Conservative default aligned with existing fixed retry loops:
         * RangeFile.download and SegmentedRangeDownloader.runSegment both use
         * {@code ++retries > 3} (first attempt + at most 3 retries = 4 total)
         * and first wait 600 ms. Sharing one budget caps a single bad range at
         * 4 total attempts, 30 s wall clock, and exponential 600/1200/2400 ms
         * waits (500 ms floor, 2400 ms cap; server Retry-After is still honored).
         */
        public static Policy standard() {
            return new Policy(4, 30_000L, 500L, 2_400L);
        }
    }

    public record Permit(boolean allowed, String reason) {
        public Permit {
            reason = reason == null ? "" : reason;
        }
    }

    public record FailureDecision(boolean retry, long delayMs, String reason) {
        public FailureDecision {
            if (delayMs < 0L) delayMs = 0L;
            reason = reason == null ? "" : reason;
        }
    }

    public static final class Budget {
        private final Policy policy;
        private long startedAtMs = -1L;
        private long lastFailureAtMs = -1L;
        private int attemptsUsed = 0;
        private int failureCount = 0;
        private long totalBackoffMs = 0L;

        public Budget(Policy policy) {
            if (policy == null) throw new IllegalArgumentException("policy 不能为空");
            this.policy = policy;
        }

        public Policy policy() { return policy; }

        public synchronized int attemptsUsed() { return attemptsUsed; }

        public synchronized int remainingAttempts() {
            return Math.max(0, policy.maxTotalAttempts() - attemptsUsed);
        }

        public synchronized long totalBackoffMs() { return totalBackoffMs; }

        public synchronized int failureCount() { return failureCount; }

        public synchronized long startedAtMs() { return startedAtMs; }

        public synchronized long lastFailureAtMs() { return lastFailureAtMs; }

        /**
         * Reserve one attempt before issuing a request. A denied permit does not
         * consume an attempt; the first permitted call starts the wall-clock budget.
         */
        public synchronized Permit recordAttempt(long nowMs) {
            if (attemptsUsed >= policy.maxTotalAttempts()) {
                return new Permit(false,
                        "已达到最大尝试次数 " + policy.maxTotalAttempts() + "，停止重试");
            }
            if (attemptsUsed > 0) {
                long elapsed = nowMs - startedAtMs;
                if (elapsed >= policy.maxElapsedMs()) {
                    return new Permit(false, "已超出总重试时间预算 "
                            + formatSeconds(policy.maxElapsedMs()) + "，停止重试");
                }
            } else {
                startedAtMs = nowMs;
            }
            attemptsUsed++;
            return new Permit(true, "");
        }

        /**
         * Record one failed attempt and return the next backoff recommendation.
         * Retryable failures use max(exponential backoff, Retry-After), where the
         * exponential part is capped at maxBackoffMs but a positive server
         * Retry-After is never capped below the server value. The recommended delay
         * is added to totalBackoffMs. Non-retryable errors return retry=false.
         */
        public synchronized FailureDecision onFailure(long nowMs, long serverRetryAfterMs,
                                                      boolean retryableNodeError) {
            failureCount++;
            lastFailureAtMs = nowMs;
            if (!retryableNodeError) {
                return new FailureDecision(false, 0L, "不可重试错误，停止重试");
            }
            long delayMs = computeBackoffMs(failureCount, serverRetryAfterMs,
                    policy.minBackoffMs(), policy.maxBackoffMs());
            if (delayMs > Long.MAX_VALUE - totalBackoffMs) {
                totalBackoffMs = Long.MAX_VALUE;
            } else {
                totalBackoffMs += delayMs;
            }
            return new FailureDecision(true, delayMs, "");
        }
    }

    /**
     * Stateless exponential backoff with a 600 ms base floor and maxBackoffMs
     * cap. A positive serverRetryAfterMs is always honored even when it exceeds
     * maxBackoffMs. failureIndex is 1-based (values below 1 behave like 1).
     */
    public static long computeBackoffMs(int failureIndex, long serverRetryAfterMs,
                                        long minBackoffMs, long maxBackoffMs) {
        if (minBackoffMs < 0L)
            throw new IllegalArgumentException("minBackoffMs 必须大于等于 0");
        if (maxBackoffMs < minBackoffMs)
            throw new IllegalArgumentException("maxBackoffMs 必须大于等于 minBackoffMs");
        int index = Math.max(1, failureIndex);
        long exponential = Math.max(BASE_BACKOFF_MS, minBackoffMs);
        if (exponential > maxBackoffMs) exponential = maxBackoffMs;
        for (int i = 1; i < index; i++) {
            if (exponential >= maxBackoffMs) {
                exponential = maxBackoffMs;
                break;
            }
            if (exponential > maxBackoffMs / 2L) {
                exponential = maxBackoffMs;
                break;
            }
            exponential *= 2L;
        }
        if (exponential > maxBackoffMs) exponential = maxBackoffMs;
        long server = Math.max(0L, serverRetryAfterMs);
        return Math.max(exponential, server);
    }

    private static String formatSeconds(long milliseconds) {
        long seconds = milliseconds / 1000L;
        long remainder = milliseconds % 1000L;
        if (remainder == 0L) return seconds + " 秒";
        String fraction = String.format(Locale.ROOT, "%03d", remainder);
        int end = fraction.length();
        while (end > 0 && fraction.charAt(end - 1) == '0') end--;
        return seconds + "." + fraction.substring(0, end) + " 秒";
    }
}
