package app.link.mobile;

import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Shared resource budget and bounded executors for comic downloads & cleanup (A08).
 * Prevents unbounded thread explosion (previously 8 threads per chapter) and
 * bounds concurrent in-flight page fetches & async socket disconnects.
 */
final class ComicResourceBudget {
    /** Global cap on concurrent comic page download threads across all active tasks. */
    static final int MAX_GLOBAL_PAGE_WORKERS = 4;
    /** Maximum concurrent in-flight page downloads allowed globally. */
    static final int MAX_CONCURRENT_PAGES = 4;
    /** Global in-flight image memory budget for non-streaming fallback paths. */
    static final int MAX_INFLIGHT_MIB = 48;
    private static long availableBytes = MAX_INFLIGHT_MIB * 1024L * 1024L;

    /** Use in try-with-resources around buffer allocation and use. Null means no capacity. */
    static synchronized BytePermit tryAcquireBytes(long bytes) {
        if (bytes <= 0 || bytes > availableBytes) return null;
        BytePermit permit = new BytePermit(bytes); // Allocate before charging, even on OOM.
        availableBytes -= bytes;
        return permit;
    }

    static final class BytePermit implements AutoCloseable {
        private long bytes;

        private BytePermit(long bytes) { this.bytes = bytes; }

        @Override public void close() {
            synchronized (ComicResourceBudget.class) {
                availableBytes += bytes;
                bytes = 0;
            }
        }
    }

    private static final AtomicInteger PAGE_THREAD_SEQ = new AtomicInteger();
    private static final AtomicInteger CLEANUP_THREAD_SEQ = new AtomicInteger();

    private static final ExecutorService PAGE_POOL = createBoundedPool("comic-page-dl", MAX_GLOBAL_PAGE_WORKERS, PAGE_THREAD_SEQ);
    private static final ExecutorService CLEANUP_POOL = createBoundedPool("luma-async-cleanup", 2, CLEANUP_THREAD_SEQ);
    private static final Semaphore PAGE_PERMITS = new Semaphore(MAX_CONCURRENT_PAGES, true);

    private ComicResourceBudget() {}

    private static ExecutorService createBoundedPool(String prefix, int threads, AtomicInteger seq) {
        ThreadPoolExecutor exec = new ThreadPoolExecutor(
                threads, threads, 30L, TimeUnit.SECONDS,
                new LinkedBlockingQueue<>(),
                r -> {
                    Thread t = new Thread(r, prefix + "-" + seq.incrementAndGet());
                    t.setDaemon(true);
                    return t;
                });
        exec.allowCoreThreadTimeOut(true);
        return exec;
    }

    static ExecutorService pagePool() {
        return PAGE_POOL;
    }

    /** Acquire one global concurrent page permit, honouring cancellation/interrupts promptly. */
    static boolean acquirePagePermit(java.util.function.BooleanSupplier isCancelled) throws InterruptedException {
        while (!PAGE_PERMITS.tryAcquire(100, TimeUnit.MILLISECONDS)) {
            if (isCancelled != null && isCancelled.getAsBoolean()) {
                return false;
            }
            if (Thread.currentThread().isInterrupted()) {
                throw new InterruptedException("interrupted waiting for comic page permit");
            }
        }
        boolean acquired = false;
        try {
            acquired = isCancelled == null || !isCancelled.getAsBoolean();
            return acquired;
        } finally {
            if (!acquired) PAGE_PERMITS.release();
        }
    }

    static void releasePagePermit() {
        PAGE_PERMITS.release();
    }

    static int availablePagePermits() {
        return PAGE_PERMITS.availablePermits();
    }

    /** Run socket disconnects or non-blocking teardown off the caller/UI thread and outside locks. */
    static void runAsyncCleanup(Runnable task) {
        if (task == null) return;
        try {
            CLEANUP_POOL.execute(() -> {
                try { task.run(); } catch (RuntimeException ignored) {}
            });
        } catch (RejectedExecutionException fallback) {
            Thread t = new Thread(task, "luma-cleanup-fallback");
            t.setDaemon(true);
            t.start();
        }
    }
}
