package app.link.mobile;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

/** Offline JVM checks for RetryBudget policy, backoff, time cap and concurrent permits. */
final class S03RetryBudgetChecks {
    private static int checks = 0;

    private static void check(boolean ok, String msg) {
        checks++;
        if (!ok) throw new AssertionError(msg);
    }

    private static void expectIllegalArgument(Runnable action, String msg) {
        try {
            action.run();
        } catch (IllegalArgumentException expected) {
            checks++;
            return;
        }
        throw new AssertionError(msg + "：未抛出 IllegalArgumentException");
    }

    public static void main(String[] args) throws Exception {
        // 1. Default policy and validation.
        RetryBudget.Policy standard = RetryBudget.Policy.standard();
        check(standard.maxTotalAttempts() == 4, "standard aligns 1 initial + 3 retries");
        check(standard.maxElapsedMs() > 0L && standard.maxElapsedMs() <= 60_000L,
                "standard wall-clock budget conservative");
        check(standard.minBackoffMs() >= 0L
                && standard.maxBackoffMs() >= standard.minBackoffMs(),
                "standard backoff bounds valid");
        check(RetryBudget.computeBackoffMs(1, 0L, standard.minBackoffMs(),
                standard.maxBackoffMs()) == 600L, "standard first retry 600ms");
        check(RetryBudget.computeBackoffMs(2, 0L, standard.minBackoffMs(),
                standard.maxBackoffMs()) == 1200L, "standard second retry 1200ms");
        check(RetryBudget.computeBackoffMs(3, 0L, standard.minBackoffMs(),
                standard.maxBackoffMs()) == 2400L, "standard third retry 2400ms");
        check(RetryBudget.computeBackoffMs(4, 0L, standard.minBackoffMs(),
                standard.maxBackoffMs()) == 2400L, "standard backoff capped 2400ms");

        RetryBudget.Policy custom = RetryBudget.Policy.of(5, 1500L, 1000L, 5000L);
        check(custom.maxTotalAttempts() == 5 && custom.maxElapsedMs() == 1500L
                && custom.minBackoffMs() == 1000L && custom.maxBackoffMs() == 5000L,
                "custom policy fields");
        expectIllegalArgument(() -> RetryBudget.Policy.of(0, 1000L, 0L, 1000L),
                "maxTotalAttempts 0 rejected");
        expectIllegalArgument(() -> RetryBudget.Policy.of(-1, 1000L, 0L, 1000L),
                "negative maxTotalAttempts rejected");
        expectIllegalArgument(() -> RetryBudget.Policy.of(4, 0L, 0L, 1000L),
                "zero maxElapsedMs rejected");
        expectIllegalArgument(() -> RetryBudget.Policy.of(4, -1L, 0L, 1000L),
                "negative maxElapsedMs rejected");
        expectIllegalArgument(() -> RetryBudget.Policy.of(4, 1000L, -1L, 1000L),
                "negative minBackoffMs rejected");
        expectIllegalArgument(() -> RetryBudget.Policy.of(4, 1000L, 500L, 499L),
                "maxBackoffMs below minBackoffMs rejected");
        expectIllegalArgument(() -> new RetryBudget.Budget(null), "null policy rejected");

        // 2. Stateless exponential backoff, cap and server Retry-After priority.
        check(RetryBudget.computeBackoffMs(1, 0L, 500L, 2400L) == 600L, "index1 600ms");
        check(RetryBudget.computeBackoffMs(2, 0L, 500L, 2400L) == 1200L, "index2 1200ms");
        check(RetryBudget.computeBackoffMs(3, 0L, 500L, 2400L) == 2400L, "index3 2400ms");
        check(RetryBudget.computeBackoffMs(4, 0L, 500L, 2400L) == 2400L, "index4 capped");
        check(RetryBudget.computeBackoffMs(100, 0L, 500L, 2400L) == 2400L,
                "large index capped without overflow");
        check(RetryBudget.computeBackoffMs(0, 0L, 500L, 2400L) == 600L,
                "index below 1 behaves like first failure");
        check(RetryBudget.computeBackoffMs(1, 0L, 1000L, 5000L) == 1000L,
                "min floor above baseline used");
        check(RetryBudget.computeBackoffMs(2, 0L, 1000L, 5000L) == 2000L,
                "min floor exponential index2");
        check(RetryBudget.computeBackoffMs(3, 0L, 1000L, 5000L) == 4000L,
                "min floor exponential index3");
        check(RetryBudget.computeBackoffMs(4, 0L, 1000L, 5000L) == 5000L,
                "min floor exponential capped");
        check(RetryBudget.computeBackoffMs(1, 0L, 0L, 0L) == 0L,
                "zero cap disables exponential wait");
        check(RetryBudget.computeBackoffMs(1, 0L, 500L, 550L) == 550L,
                "cap below 600ms base respected");
        check(RetryBudget.computeBackoffMs(1, 1000L, 500L, 2400L) == 1000L,
                "server Retry-After above exponential wins");
        check(RetryBudget.computeBackoffMs(2, 1000L, 500L, 2400L) == 1200L,
                "exponential above smaller Retry-After wins");
        check(RetryBudget.computeBackoffMs(1, 500L, 500L, 2400L) == 600L,
                "exponential 600ms satisfies 500ms Retry-After");
        check(RetryBudget.computeBackoffMs(1, 5000L, 500L, 2400L) == 5000L,
                "server Retry-After above maxBackoff not capped down");
        check(RetryBudget.computeBackoffMs(10, 5000L, 500L, 2400L) == 5000L,
                "later server Retry-After still honored");
        check(RetryBudget.computeBackoffMs(1, -100L, 500L, 2400L) == 600L,
                "negative server Retry-After treated as zero");
        check(RetryBudget.computeBackoffMs(100, 0L, 500L, Long.MAX_VALUE) == Long.MAX_VALUE,
                "huge maxBackoff saturates safely without overflow");
        expectIllegalArgument(() -> RetryBudget.computeBackoffMs(1, 0L, -1L, 1000L),
                "computeBackoff rejects negative min");
        expectIllegalArgument(() -> RetryBudget.computeBackoffMs(1, 0L, 500L, 400L),
                "computeBackoff rejects max below min");

        // 3. Attempt permit boundary: first N allowed, N+1 denied without consuming.
        RetryBudget.Budget attempts = new RetryBudget.Budget(
                RetryBudget.Policy.of(4, 30_000L, 500L, 2400L));
        for (int i = 0; i < 4; i++) {
            RetryBudget.Permit permit = attempts.recordAttempt(1000L + i);
            check(permit.allowed(), "attempt " + (i + 1) + " allowed");
            check(permit.reason().isEmpty(), "allowed permit has no rejection reason");
            check(attempts.attemptsUsed() == i + 1, "attemptsUsed increments only on allow");
        }
        RetryBudget.Permit over = attempts.recordAttempt(1004L);
        check(!over.allowed(), "attempt 5 denied");
        check("已达到最大尝试次数 4，停止重试".equals(over.reason()),
                "attempt rejection reason exact: " + over.reason());
        check(attempts.attemptsUsed() == 4 && attempts.remainingAttempts() == 0,
                "denied permit did not consume extra attempt");
        check(attempts.startedAtMs() == 1000L, "first attempt starts wall-clock budget");

        // 4. Wall-clock budget rejects even when attempts remain.
        RetryBudget.Budget timed = new RetryBudget.Budget(
                RetryBudget.Policy.of(10, 1000L, 500L, 2400L));
        check(timed.recordAttempt(5000L).allowed(), "first attempt at t=5000 allowed");
        check(timed.recordAttempt(5999L).allowed(), "elapsed 999ms allowed");
        RetryBudget.Permit timeDenied = timed.recordAttempt(6000L);
        check(!timeDenied.allowed(), "elapsed exactly 1000ms denied");
        check("已超出总重试时间预算 1 秒，停止重试".equals(timeDenied.reason()),
                "time rejection reason exact: " + timeDenied.reason());
        check(timed.attemptsUsed() == 2 && timed.remainingAttempts() == 8,
                "time rejection leaves attempt count unchanged");
        RetryBudget.Permit stillDenied = timed.recordAttempt(7000L);
        check(!stillDenied.allowed()
                && "已超出总重试时间预算 1 秒，停止重试".equals(stillDenied.reason()),
                "expired budget stays denied");

        RetryBudget.Budget fractional = new RetryBudget.Budget(
                RetryBudget.Policy.of(10, 1500L, 500L, 2400L));
        check(fractional.recordAttempt(0L).allowed(), "fractional budget first attempt");
        check(fractional.recordAttempt(1499L).allowed(), "fractional budget 1499ms allowed");
        RetryBudget.Permit fractionDenied = fractional.recordAttempt(1500L);
        check(!fractionDenied.allowed()
                && "已超出总重试时间预算 1.5 秒，停止重试".equals(fractionDenied.reason()),
                "fractional seconds reason: " + fractionDenied.reason());

        // 5. Failure backoff accumulation and non-retryable decision.
        RetryBudget.Budget exponential = new RetryBudget.Budget(
                RetryBudget.Policy.of(4, 30_000L, 500L, 2400L));
        check(exponential.recordAttempt(0L).allowed(), "initial attempt for backoff budget");
        RetryBudget.FailureDecision f1 = exponential.onFailure(100L, 0L, true);
        check(f1.retry() && f1.delayMs() == 600L, "failure 1 waits 600ms");
        RetryBudget.FailureDecision f2 = exponential.onFailure(200L, 0L, true);
        check(f2.retry() && f2.delayMs() == 1200L, "failure 2 waits 1200ms");
        RetryBudget.FailureDecision f3 = exponential.onFailure(300L, 0L, true);
        check(f3.retry() && f3.delayMs() == 2400L, "failure 3 waits 2400ms");
        RetryBudget.FailureDecision f4 = exponential.onFailure(400L, 0L, true);
        check(f4.retry() && f4.delayMs() == 2400L, "failure 4 capped 2400ms");
        check(exponential.failureCount() == 4 && exponential.lastFailureAtMs() == 400L,
                "failure count and timestamp tracked");
        check(exponential.totalBackoffMs() == 600L + 1200L + 2400L + 2400L,
                "totalBackoffMs accumulates all suggested delays");
        check(exponential.attemptsUsed() == 1, "onFailure does not grant or consume attempts");

        RetryBudget.Budget server = new RetryBudget.Budget(
                RetryBudget.Policy.of(6, 30_000L, 500L, 2400L));
        RetryBudget.FailureDecision s1 = server.onFailure(0L, 1000L, true);
        check(s1.retry() && s1.delayMs() == 1000L, "server Retry-After 1000ms wins over 600ms");
        RetryBudget.FailureDecision s2 = server.onFailure(10L, 500L, true);
        check(s2.retry() && s2.delayMs() == 1200L, "exponential 1200ms wins over 500ms");
        RetryBudget.FailureDecision s3 = server.onFailure(20L, 5000L, true);
        check(s3.retry() && s3.delayMs() == 5000L,
                "server Retry-After 5000ms not capped below by maxBackoff");
        RetryBudget.FailureDecision s4 = server.onFailure(30L, 0L, true);
        check(s4.retry() && s4.delayMs() == 2400L, "no Retry-After uses capped exponential");
        RetryBudget.FailureDecision s5 = server.onFailure(40L, -100L, true);
        check(s5.retry() && s5.delayMs() == 2400L, "negative Retry-After ignored");
        check(server.totalBackoffMs() == 1000L + 1200L + 5000L + 2400L + 2400L,
                "server delays included in totalBackoffMs");

        RetryBudget.Budget nonRetryable = new RetryBudget.Budget(RetryBudget.Policy.standard());
        RetryBudget.FailureDecision stop = nonRetryable.onFailure(1000L, 5000L, false);
        check(!stop.retry() && stop.delayMs() == 0L, "non-retryable error returns retry=false");
        check(stop.reason().contains("不可重试") && stop.reason().contains("停止重试"),
                "non-retryable reason Chinese: " + stop.reason());
        check(nonRetryable.totalBackoffMs() == 0L && nonRetryable.failureCount() == 1,
                "non-retryable failure records count but no backoff");

        // 6. Concurrent permit race: 8 threads share a 4-attempt budget, exactly 4 win.
        final RetryBudget.Budget shared = new RetryBudget.Budget(
                RetryBudget.Policy.of(4, 10_000L, 500L, 2400L));
        final int threadCount = 8;
        final CountDownLatch ready = new CountDownLatch(threadCount);
        final CountDownLatch start = new CountDownLatch(1);
        final CountDownLatch done = new CountDownLatch(threadCount);
        final AtomicInteger allowedCount = new AtomicInteger();
        final AtomicInteger deniedCount = new AtomicInteger();
        final AtomicInteger badReasonCount = new AtomicInteger();
        final AtomicReference<Throwable> workerFailure = new AtomicReference<>();
        final String expectedDeniedReason = "已达到最大尝试次数 4，停止重试";
        List<Thread> workers = new ArrayList<>();
        for (int i = 0; i < threadCount; i++) {
            Thread worker = new Thread(() -> {
                try {
                    ready.countDown();
                    start.await();
                    RetryBudget.Permit permit = shared.recordAttempt(1000L);
                    if (permit.allowed()) {
                        if (!permit.reason().isEmpty()) badReasonCount.incrementAndGet();
                        allowedCount.incrementAndGet();
                    } else {
                        if (!expectedDeniedReason.equals(permit.reason()))
                            badReasonCount.incrementAndGet();
                        deniedCount.incrementAndGet();
                    }
                } catch (Throwable error) {
                    workerFailure.compareAndSet(null, error);
                } finally {
                    done.countDown();
                }
            });
            worker.setDaemon(true);
            worker.start();
            workers.add(worker);
        }
        boolean allReady = ready.await(5L, TimeUnit.SECONDS);
        start.countDown();
        boolean allDone = done.await(5L, TimeUnit.SECONDS);
        for (Thread worker : workers) worker.join(2000L);
        boolean anyAlive = false;
        for (Thread worker : workers) if (worker.isAlive()) anyAlive = true;
        check(allReady, "all 8 workers reached start gate");
        check(allDone, "all 8 workers completed");
        check(workerFailure.get() == null, "no worker threw: " + workerFailure.get());
        check(!anyAlive, "all worker threads exited");
        check(allowedCount.get() == 4, "exactly 4 permits allowed, got " + allowedCount.get());
        check(deniedCount.get() == 4, "exactly 4 permits denied, got " + deniedCount.get());
        check(shared.attemptsUsed() == 4 && shared.remainingAttempts() == 0,
                "shared budget attemptsUsed exactly equals maxTotalAttempts");
        check(badReasonCount.get() == 0, "all accepted/denied reasons consistent under race");

        System.out.println("PASS " + checks + " S03RetryBudgetChecks");
    }
}
