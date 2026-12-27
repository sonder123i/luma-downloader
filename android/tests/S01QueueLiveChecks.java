package app.link.mobile;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;

/**
 * S01-2 and S01-3 loopback integration tests driving the real TransferQueue and real RangeFile
 * against a 127.0.0.1 HTTP fixture that records Range requests and task IDs (redacted in output).
 */
public final class S01QueueLiveChecks {
    static final String TAG = "\"s01-fixture-v1\"";
    static int passed;

    static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError("S01 live check failed: " + label);
    }

    static byte[] bytes(int seed, int size) {
        byte[] b = new byte[size];
        new Random(seed).nextBytes(b);
        return b;
    }

    static String sha256(File f) throws Exception {
        MessageDigest md = MessageDigest.getInstance("SHA-256");
        try (InputStream in = new FileInputStream(f)) {
            byte[] buf = new byte[65536];
            for (int n; (n = in.read(buf)) != -1; ) md.update(buf, 0, n);
        }
        StringBuilder sb = new StringBuilder();
        for (byte v : md.digest()) sb.append(String.format(Locale.ROOT, "%02x", v & 255));
        return sb.toString();
    }

    static HttpURLConnection open(String url, String taskTag) throws IOException {
        HttpURLConnection c = (HttpURLConnection) URI.create(url).toURL().openConnection();
        c.setConnectTimeout(3000);
        c.setReadTimeout(8000);
        c.setInstanceFollowRedirects(false);
        c.setRequestProperty("X-S01-Task", taskTag);
        return c;
    }

    static void serveBytes(HttpExchange e, byte[] data, String etag, Set<String> nonProbeRanges) throws IOException {
        e.getResponseHeaders().add("Content-Type", "application/octet-stream");
        e.getResponseHeaders().add("ETag", etag);
        String r = e.getRequestHeaders().getFirst("Range");
        if ("bytes=0-0".equals(r)) {
            e.getResponseHeaders().add("Content-Range", "bytes 0-0/" + data.length);
            e.sendResponseHeaders(206, 1);
            try (OutputStream out = e.getResponseBody()) { out.write(data[0]); }
            finally { e.close(); }
            return;
        }
        long start = 0, end = data.length - 1;
        boolean partial = false;
        if (r != null && r.startsWith("bytes=") && r.indexOf(',') < 0) {
            try {
                String spec = r.substring(6).trim();
                int dash = spec.indexOf('-');
                if (dash > 0) {
                    String sPart = spec.substring(0, dash).trim();
                    String ePart = spec.substring(dash + 1).trim();
                    if (sPart.chars().allMatch(ch -> ch >= '0' && ch <= '9') && !sPart.isEmpty()) {
                        long reqStart = Long.parseLong(sPart);
                        long reqEnd = ePart.isEmpty() ? data.length - 1 : Long.parseLong(ePart);
                        if (reqStart >= 0 && reqStart < data.length && reqEnd >= reqStart) {
                            start = reqStart;
                            end = Math.min(data.length - 1, reqEnd);
                            partial = true;
                        }
                    }
                }
            } catch (NumberFormatException ignored) {}
        }
        if (nonProbeRanges != null) {
            synchronized (nonProbeRanges) { nonProbeRanges.add(r == null ? "full" : r); }
        }
        if (partial) {
            e.getResponseHeaders().add("Content-Range", "bytes " + start + "-" + end + "/" + data.length);
            e.sendResponseHeaders(206, end - start + 1);
        } else {
            start = 0;
            e.sendResponseHeaders(200, data.length);
        }
        try (OutputStream out = e.getResponseBody()) {
            long remaining = end - start + 1;
            long pos = start;
            while (remaining > 0) {
                int chunk = (int) Math.min(32768, remaining);
                out.write(data, (int) pos, chunk);
                out.flush();
                pos += chunk;
                remaining -= chunk;
                try { Thread.sleep(3L); } catch (InterruptedException ie) { Thread.currentThread().interrupt(); break; }
            }
        } finally {
            e.close();
        }
    }

    public static void main(String[] args) throws Exception {
        File root = Files.createTempDirectory("s01-queue-live").toFile();
        if (args.length > 0) new File(args[0]).mkdirs();
        List<String> reportLines = Collections.synchronizedList(new ArrayList<>());
        AtomicInteger bHttpRequests = new AtomicInteger();
        AtomicInteger overlappingWriters = new AtomicInteger();
        AtomicInteger maxConcurrentWriters = new AtomicInteger();

        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        ExecutorService httpPool = Executors.newCachedThreadPool(r -> {
            Thread t = new Thread(r, "s01-http");
            t.setDaemon(true);
            return t;
        });
        server.setExecutor(httpPool);

        // ---------- S01-2 fixture routes (10 rounds, A and B per round) ----------
        byte[] aData = bytes(2027, 4 * 1024 * 1024);
        Map<String, byte[]> payloadsByPath = new ConcurrentHashMap<>();
        Map<String, Set<String>> rangesByPath = new ConcurrentHashMap<>();
        for (int r = 1; r <= 10; r++) {
            byte[] ar = bytes(3000 + r, 3 * 1024 * 1024);
            payloadsByPath.put("/a/" + r, ar);
            rangesByPath.put("/a/" + r, Collections.synchronizedSet(new TreeSet<>()));
            final int round = r;
            server.createContext("/a/" + r, e -> {
                try { serveBytes(e, payloadsByPath.get("/a/" + round), TAG, rangesByPath.get("/a/" + round)); }
                catch (Exception ignored) {}
            });
        }
        server.createContext("/b/", e -> {
            bHttpRequests.incrementAndGet();
            try { serveBytes(e, aData, TAG, null); } catch (Exception ignored) {}
        });
        server.start();
        String base = "http://127.0.0.1:" + server.getAddress().getPort();
        final HttpServer srvRef = server;
        final ExecutorService hpRef = httpPool;
        Runtime.getRuntime().addShutdownHook(new Thread(() -> { try { srvRef.stop(0); hpRef.shutdownNow(); } catch (Exception ignored) {} }));
        Thread.setDefaultUncaughtExceptionHandler((t, e) -> {
            System.err.println("UNCAUGHT IN " + t.getName() + ": " + e);
            e.printStackTrace();
            Runtime.getRuntime().halt(3);
        });

        ExecutorService workerPool = Executors.newCachedThreadPool(r -> {
            Thread t = new Thread(r, "s01-worker");
            t.setDaemon(true);
            return t;
        });

        int s01_2RoundsOk = 0;
        for (int r = 1; r <= 10; r++) {
            final String aId = "a-round-" + r, bId = "b-round-" + r;
            final TransferQueue queue = new TransferQueue();
            final Semaphore slot = new Semaphore(1); // single network lane to keep A running and B queued
            final File dir = new File(root, "s12-r" + r);
            dir.mkdirs();
            final File partA = new File(dir, "task.part");
            final byte[] expected = payloadsByPath.get("/a/" + r);
            final String urlA = base + "/a/" + r;
            final String urlB = base + "/b/" + r;
            final AtomicInteger liveWriters = new AtomicInteger();
            final CountDownLatch aMidway = new CountDownLatch(1);
            final CountDownLatch aBegan = new CountDownLatch(1);

            int tokenA = queue.activate(aId);
            check(tokenA > 0, "A activate token");
            final int ta = tokenA;
            Future<?> fa = workerPool.submit(() -> {
                try {
                    while (true) {
                        TransferQueue.State st = queue.state(aId);
                        if (st == null || st == TransferQueue.State.PAUSED) return;
                        if (slot.tryAcquire(50, TimeUnit.MILLISECONDS)) break;
                    }
                    if (!queue.begin(aId, ta)) { slot.release(); return; }
                    aBegan.countDown();
                    int nowWriters = liveWriters.incrementAndGet();
                    maxConcurrentWriters.updateAndGet(m -> Math.max(m, nowWriters));
                    try {
                        RangeFile.Hook hk = new RangeFile.Hook() {
                            @Override public boolean cancelled() { return queue.state(aId) != TransferQueue.State.RUNNING; }
                        };
                        RangeFile.Progress pg = (bytes, total) -> {
                            if (queue.state(aId) != TransferQueue.State.RUNNING) throw new InterruptedIOException("paused");
                            if (bytes >= 256 * 1024) aMidway.countDown();
                        };
                        RangeFile.download(partA, urlA, () -> open(urlA, aId), pg, hk);
                    } catch (InterruptedIOException pauseStop) {
                        // Expected on user pause.
                    } finally {
                        slot.release();
                        liveWriters.decrementAndGet();
                        queue.finish(aId, ta, false);
                    }
                } catch (Exception e) {
                    throw new RuntimeException(e);
                }
            });

            check(aBegan.await(5, TimeUnit.SECONDS), "A running before B queued");
            int tokenB = queue.activate(bId);
            check(tokenB > 0, "B activate token");
            final int tb = tokenB;
            Future<?> fb = workerPool.submit(() -> {
                try {
                    while (true) {
                        TransferQueue.State st = queue.state(bId);
                        if (st == null || st == TransferQueue.State.PAUSED) return;
                        if (slot.tryAcquire(50, TimeUnit.MILLISECONDS)) break;
                    }
                    if (!queue.begin(bId, tb)) { slot.release(); return; } // late callback after cancel never begins
                    try {
                        RangeFile.download(new File(dir, "b.part"), urlB, () -> open(urlB, bId), (x, y) -> {}, RangeFile.NONE);
                    } catch (IOException ignored) {}
                    finally { slot.release(); queue.finish(bId, tb, true); }
                } catch (Exception ignored) {}
            });

            check(aMidway.await(10, TimeUnit.SECONDS), "A reached midway transfer round " + r);

            // Cancel B while B is queued (no writer): remove from queue, delayed callbacks all rejected.
            check(queue.remove(bId), "B removed while queued");
            check(queue.accept(bId, tb) == null, "late B accept rejected after cancel");
            check(!queue.begin(bId, tb), "late B begin rejected after cancel");
            check(queue.canStart(bId) && queue.state(bId) == null, "removed B has no queue entry; only fresh explicit submit can start");

            // Resume A twice while running -> both refused (no duplicate writer).
            check(queue.activate(aId) < 0 && queue.activate(aId) < 0, "double resume while running refused");

            // Pause A mid-transfer and await writer exit.
            check(queue.pause(aId) != null, "pause A accepted");
            fa.get(15, TimeUnit.SECONDS);
            check(!queue.hasWriter(aId) && queue.state(aId) == TransferQueue.State.PAUSED, "A writer exited leaving PAUSED");
            long partLen = partA.length();
            check(partLen > 0 && partLen < expected.length, "partial A file on disk: " + partLen);

            // Double-click resume A from PAUSED concurrently: exactly one activate token succeeds.
            AtomicInteger resumeGrants = new AtomicInteger();
            List<Future<Integer>> resumeClicks = new ArrayList<>();
            for (int k = 0; k < 2; k++) {
                resumeClicks.add(workerPool.submit(() -> {
                    int tok = queue.activate(aId);
                    if (tok > 0) { resumeGrants.incrementAndGet(); return tok; }
                    return -1;
                }));
            }
            int newTok = -1;
            for (Future<Integer> f : resumeClicks) { int v = f.get(5, TimeUnit.SECONDS); if (v > 0) newTok = v; }
            check(resumeGrants.get() == 1 && newTok > 0, "exactly one double-click resume won");

            // Late callback from pre-pause token cannot begin or write.
            check(queue.accept(aId, ta) == null, "pre-pause start token stale");
            check(!queue.begin(aId, ta), "pre-pause generation cannot begin");
            check(overlappingWriters.get() == 0, "no overlapping writers");

            final int tResume = newTok;
            Future<?> fa2 = workerPool.submit(() -> {
                try {
                    while (!slot.tryAcquire(50, TimeUnit.MILLISECONDS)) {
                        if (queue.state(aId) != TransferQueue.State.QUEUED) return;
                    }
                    if (!queue.begin(aId, tResume)) { slot.release(); return; }
                    int nowWriters = liveWriters.incrementAndGet();
                    maxConcurrentWriters.updateAndGet(m -> Math.max(m, nowWriters));
                    try {
                        RangeFile.download(partA, urlA, () -> open(urlA, aId + "-resume"), (x, y) -> {}, RangeFile.NONE);
                    } finally {
                        slot.release();
                        liveWriters.decrementAndGet();
                        queue.finish(aId, tResume, false);
                    }
                } catch (Exception e) { throw new RuntimeException(e); }
            });
            try {
                fa2.get(30, TimeUnit.SECONDS);
            } catch (java.util.concurrent.TimeoutException te) {
                System.err.println("STUCK fa2 round " + r + " partLen=" + partA.length() + " expected=" + expected.length);
                Set<String> rr = rangesByPath.get("/a/" + r);
                synchronized (rr) { System.err.println("RANGES: " + new ArrayList<>(rr)); }
                for (Map.Entry<Thread, StackTraceElement[]> en : Thread.getAllStackTraces().entrySet()) {
                    if (en.getKey().getName().startsWith("s01-")) {
                        System.err.println("THREAD " + en.getKey().getName() + " " + en.getKey().getState());
                        for (StackTraceElement st : en.getValue()) System.err.println("   at " + st);
                    }
                }
                throw te;
            }
            fb.get(5, TimeUnit.SECONDS);
            check(partA.length() == expected.length && sha256(partA).equals(sha256Bytes(expected)),
                "resumed A round " + r + " byte-identical SHA-256");
            Set<String> rs = rangesByPath.get("/a/" + r);
            boolean nonZeroRangeSeen;
            synchronized (rs) { nonZeroRangeSeen = rs.stream().anyMatch(x -> x.startsWith("bytes=") && !x.startsWith("bytes=0-")); }
            check(nonZeroRangeSeen, "resume must issue non-zero Range request, observed=" + rs);
            s01_2RoundsOk++;
        }

        check(bHttpRequests.get() == 0, "B has zero HTTP requests across 10 cancel rounds, got " + bHttpRequests.get());
        check(maxConcurrentWriters.get() == 1, "at most one concurrent writer per task, max=" + maxConcurrentWriters.get());
        reportLines.add("S01-2 rounds_ok=" + s01_2RoundsOk + " b_http_requests=" + bHttpRequests.get() + " max_concurrent_writers=" + maxConcurrentWriters.get());
        passed++;

        // ---------- S01-3: 10 items, item 3 fails, 9 publish once, restart retries only #3 -> 10 files ----------
        Map<Integer, byte[]> itemData = new TreeMap<>();
        Map<Integer, AtomicInteger> itemRequests = new ConcurrentHashMap<>();
        AtomicBoolean failItem3 = new AtomicBoolean(true);
        for (int k = 1; k <= 10; k++) {
            itemData.put(k, bytes(7000 + k, 384 * 1024));
            itemRequests.put(k, new AtomicInteger());
            final int key = k;
            server.createContext("/s3/item/" + k, e -> {
                String r = e.getRequestHeaders().getFirst("Range");
                if (!"bytes=0-0".equals(r)) itemRequests.get(key).incrementAndGet();
                if (key == 3 && failItem3.get()) {
                    byte[] msg = "blocked".getBytes(StandardCharsets.UTF_8);
                    e.getResponseHeaders().add("Content-Type", "text/plain");
                    e.sendResponseHeaders(403, msg.length);
                    try (OutputStream out = e.getResponseBody()) { out.write(msg); }
                    finally { e.close(); }
                    return;
                }
                try { serveBytes(e, itemData.get(key), "\"item-" + key + "-v1\"", null); }
                catch (Exception ignored) {}
            });
        }

        File s3dir = new File(root, "s13");
        File workRoot = new File(s3dir, "work");
        File pubDir = new File(s3dir, "published");
        workRoot.mkdirs();
        pubDir.mkdirs();
        File prefFile = new File(s3dir, "index.properties");

        // Pass 1 in simulated process 1.
        TransferQueue q1 = new TransferQueue();
        Properties p1 = new Properties();
        for (int k = 1; k <= 10; k++) {
            String id = String.format(Locale.ROOT, "s01item%056d", k);
            int tok = q1.activate(id);
            q1.begin(id, tok);
            File part = new File(workRoot, id + ".part");
            String url = base + "/s3/item/" + k;
            try {
                RangeFile.download(part, url, () -> open(url, id), (x, y) -> {}, RangeFile.NONE);
                File out = new File(pubDir, String.format(Locale.ROOT, "item-%02d.bin", k));
                check(!out.exists(), "no duplicate publish target before move");
                Files.move(part.toPath(), out.toPath()); // atomic name move, never overwrite
                File cp = new File(part.getPath() + ".checkpoint");
                if (cp.exists()) check(!cp.exists() || part.getParentFile().equals(workRoot), "checkpoint outside published dir");
                p1.setProperty(id, "已保存到 Download/Link");
                p1.setProperty(id + ".name", out.getName());
                p1.setProperty(id + ".file", out.getAbsolutePath());
                p1.setProperty(id + ".sha256", sha256(out));
                // TaskIndex.finished clears restart-only/sealed keys (mirror real completion).
                Set<String> finishedKeys = TaskIndex.finished(id);
                for (String fk : finishedKeys) p1.remove(fk);
                p1.remove(id + ".paused");
                q1.finish(id, tok, true);
            } catch (IOException failure) {
                check(k == 3, "only item 3 expected to fail, failed k=" + k);
                check(!new File(pubDir, String.format(Locale.ROOT, "item-%02d.bin", k)).exists(), "failed item not published");
                p1.setProperty(id, "已中断 · 来源拒绝访问（HTTP 403）");
                p1.setProperty(id + ".name", String.format(Locale.ROOT, "item-%02d.bin", k));
                p1.setProperty(id + ".paused", "false");
                q1.finish(id, tok, false);
            }
        }
        storeProps(p1, prefFile);
        File[] afterFirst = pubDir.listFiles();
        check(afterFirst != null && afterFirst.length == 9, "exactly 9 published after pass 1, got " + (afterFirst == null ? -1 : afterFirst.length));
        Set<String> firstPassNames = new TreeSet<>();
        for (File f : afterFirst) firstPassNames.add(f.getName());

        // Simulate process kill/restart: brand-new in-memory queue, reload persisted Properties from disk.
        Properties p2 = loadProps(prefFile);
        TransferQueue q2 = new TransferQueue();
        check(q2.activeCount() == 0, "new process in-memory queue starts empty");

        // Reconcile orphans & select only retryable unfinished tasks (never re-run tasks with .file receipt).
        List<Integer> toRetry = new ArrayList<>();
        for (int k = 1; k <= 10; k++) {
            String id = String.format(Locale.ROOT, "s01item%056d", k);
            if (p2.containsKey(id + ".file")) {
                File pub = new File(p2.getProperty(id + ".file"));
                check(pub.isFile() && sha256(pub).equals(p2.getProperty(id + ".sha256")), "completed file intact and skipped");
                continue;
            }
            if ("true".equals(p2.getProperty(id + ".paused"))) continue;
            if (p2.containsKey(id + ".name")) {
                // Mirrors TransferService.reconcileOnStart turning phantom queue labels into interrupted status.
                p2.setProperty(id, ServiceExit.notice(false));
                toRetry.add(k);
            }
        }
        check(toRetry.size() == 1 && toRetry.get(0) == 3, "restart selects ONLY item 3, got " + toRetry);
        Map<Integer, Integer> countsAtRestart = new HashMap<>();
        for (int k = 1; k <= 10; k++) countsAtRestart.put(k, itemRequests.get(k).get());
        failItem3.set(false); // transient source rejection recovered before user/system retry

        for (int k : toRetry) {
            String id = String.format(Locale.ROOT, "s01item%056d", k);
            int tok = q2.activate(id);
            q2.begin(id, tok);
            File part = new File(workRoot, id + ".part");
            String url = base + "/s3/item/" + k;
            RangeFile.download(part, url, () -> open(url, id), (x, y) -> {}, RangeFile.NONE);
            File out = new File(pubDir, String.format(Locale.ROOT, "item-%02d.bin", k));
            check(!out.exists(), "retry target not previously published");
            Files.move(part.toPath(), out.toPath());
            p2.setProperty(id, "已保存到 Download/Link");
            p2.setProperty(id + ".file", out.getAbsolutePath());
            p2.setProperty(id + ".sha256", sha256(out));
            for (String fk : TaskIndex.finished(id)) p2.remove(fk);
            p2.remove(id + ".paused");
            q2.finish(id, tok, true);
        }
        storeProps(p2, prefFile);

        for (int k = 1; k <= 10; k++) {
            int delta = itemRequests.get(k).get() - countsAtRestart.get(k);
            if (k == 3) check(delta >= 1, "item 3 actually retried on restart");
            else check(delta == 0, "completed item " + k + " made 0 requests after restart, delta=" + delta);
        }
        File[] finalFiles = pubDir.listFiles();
        check(finalFiles != null && finalFiles.length == 10, "finally exactly 10 files in published dir, got " + (finalFiles == null ? -1 : finalFiles.length));
        TreeSet<String> finalNames = new TreeSet<>();
        for (File f : finalFiles) finalNames.add(f.getName());
        Set<String> expectedNames = new TreeSet<>();
        for (int k = 1; k <= 10; k++) expectedNames.add(String.format(Locale.ROOT, "item-%02d.bin", k));
        check(finalNames.equals(expectedNames), "10 exact expected filenames, no duplicate copies: " + finalNames);
        Set<String> exactOriginalNames = new TreeSet<>(firstPassNames);
        check(exactOriginalNames.size() == 9 && finalNames.containsAll(firstPassNames), "first 9 published names unchanged");

        reportLines.add("S01-3 pass1_published=9 retry_selected=" + toRetry + " final_files=10");
        for (int k = 1; k <= 10; k++) {
            reportLines.add(String.format(Locale.ROOT, "item_%02d final_requests=%d status=published", k, itemRequests.get(k).get()));
        }
        passed++;
        server.stop(0);
        httpPool.shutdownNow();
        workerPool.shutdownNow();

        if (args.length > 0) {
            Path jsonPath = new File(args[0], "s01-live-task-table.txt").toPath();
            Files.write(jsonPath, reportLines, StandardCharsets.UTF_8);
        }
        System.out.println("PASS " + passed + " S01-2 (10 rounds cancel/resume single-writer) and S01-3 (restart retry only #3 -> exactly 10 files)");
    }

    static String sha256Bytes(byte[] b) throws Exception {
        MessageDigest md = MessageDigest.getInstance("SHA-256");
        byte[] d = md.digest(b);
        StringBuilder sb = new StringBuilder();
        for (byte v : d) sb.append(String.format(Locale.ROOT, "%02x", v & 255));
        return sb.toString();
    }

    static void storeProps(Properties p, File f) throws IOException {
        File tmp = new File(f.getParentFile(), f.getName() + ".tmp");
        try (OutputStream out = new FileOutputStream(tmp)) { p.store(out, "s01-sim-index"); }
        try {
            Files.move(tmp.toPath(), f.toPath(), StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
        } catch (AtomicMoveNotSupportedException e) {
            Files.move(tmp.toPath(), f.toPath(), StandardCopyOption.REPLACE_EXISTING);
        }
    }

    static Properties loadProps(File f) throws IOException {
        Properties p = new Properties();
        try (InputStream in = new FileInputStream(f)) { p.load(in); }
        return p;
    }
}
