package app.link.mobile;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

import java.io.*;
import java.net.*;
import java.nio.file.*;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;

/**
 * S02-1 offline check with REAL wall-clock 60-second network outage on loopback:
 * - Task A downloads, loses network for 60s (server socket closed), sampled 8 times after stabilization with 0 bytes/mtime change.
 * - User-paused task B (paused manually at outage start) never writes during outage and never auto-resumes when network returns.
 * - When network returns at t=60s, A resumes on the SAME task id and issues a non-zero Range request, finishing byte-exact.
 */
public final class S02OfflineRangeChecks {
    static final String TAG = "\"s02-strong-etag-v1\"";
    static final CountDownLatch aFirstWindow = new CountDownLatch(1);
    static final CountDownLatch bFirstWindow = new CountDownLatch(1);
    static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError("S02 check failed: " + label);
    }

    static void serveOne(HttpExchange e, byte[] d, String tag, AtomicBoolean bPausedOnce,
                         AtomicInteger bRequestsAfterPause, List<String> ranges, AtomicBoolean netOnline) throws IOException {
        if (!netOnline.get()) { e.close(); return; }
        String r = e.getRequestHeaders().getFirst("Range");
        if (tag.equals("B")) {
            if (bPausedOnce.get()) bRequestsAfterPause.incrementAndGet();
            ranges.add(r == null ? "full" : r);
        } else {
            ranges.add(r == null ? "full" : r);
        }
        e.getResponseHeaders().add("Content-Type", "application/octet-stream");
        e.getResponseHeaders().add("ETag", TAG);
        if ("bytes=0-0".equals(r)) {
            e.getResponseHeaders().add("Content-Range", "bytes 0-0/" + d.length);
            e.sendResponseHeaders(206, 1);
            try (OutputStream out = e.getResponseBody()) { out.write(d[0]); }
            finally { e.close(); }
            return;
        }
        long start = 0;
        boolean partial = false;
        if (r != null && r.startsWith("bytes=") && r.endsWith("-")) {
            try { start = Long.parseLong(r.substring(6, r.length() - 1)); partial = start > 0; } catch (Exception ignored) {}
        }
        long len = d.length - start;
        if (partial) {
            e.getResponseHeaders().add("Content-Range", "bytes " + start + "-" + (d.length - 1) + "/" + d.length);
            e.sendResponseHeaders(206, len);
        } else e.sendResponseHeaders(200, d.length);
        try (OutputStream out = e.getResponseBody()) {
            long pos = start;
            long firstCap = (tag.equals("A") && !partial) ? start + 131072L : (tag.equals("B") && !partial ? start + 65536L : -1L);
            while (pos < d.length) {
                int n = (int) Math.min(32768L, d.length - pos);
                out.write(d, (int) pos, n);
                out.flush();
                pos += n;
                if (tag.equals("B") && !partial && firstCap > 0 && pos >= firstCap && !bPausedOnce.get()) {
                    bFirstWindow.countDown();
                    long holdEnd = System.currentTimeMillis() + 15000L;
                    while (!bPausedOnce.get() && System.currentTimeMillis() < holdEnd) {
                        try { Thread.sleep(20L); } catch (InterruptedException ie) { Thread.currentThread().interrupt(); return; }
                    }
                    return;
                }
                if (tag.equals("A") && firstCap > 0 && pos >= firstCap) {
                    aFirstWindow.countDown();
                    long holdEnd = System.currentTimeMillis() + 25000L;
                    while (netOnline.get() && System.currentTimeMillis() < holdEnd) {
                        try { Thread.sleep(20L); } catch (InterruptedException ie) { Thread.currentThread().interrupt(); return; }
                    }
                    return;
                }
                try { Thread.sleep(3L); } catch (InterruptedException ie) { Thread.currentThread().interrupt(); break; }
            }
        } finally { e.close(); }
    }

    public static void main(String[] args) throws Exception {
        long tStart = System.currentTimeMillis();
        Thread.setDefaultUncaughtExceptionHandler((t, e) -> { e.printStackTrace(); Runtime.getRuntime().halt(3); });
        File root = Files.createTempDirectory("s02-offline60").toFile();
        byte[] src = new byte[3 * 1024 * 1024];
        new Random(20270227).nextBytes(src);

        AtomicBoolean bPausedOnce = new AtomicBoolean(false);
        AtomicInteger bRequestsAfterPause = new AtomicInteger();
        List<String> rangesA = Collections.synchronizedList(new ArrayList<>());
        List<String> rangesB = Collections.synchronizedList(new ArrayList<>());

        final AtomicBoolean serverNetUp = new AtomicBoolean(true);
        final HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        final int livePort = server.getAddress().getPort();
        server.createContext("/a", e -> { try { serveOne(e, src, "A", bPausedOnce, bRequestsAfterPause, rangesA, serverNetUp); } catch (Exception ignored) {} });
        server.createContext("/b", e -> { try { serveOne(e, src, "B", bPausedOnce, bRequestsAfterPause, rangesB, serverNetUp); } catch (Exception ignored) {} });
        ExecutorService httpPool = Executors.newCachedThreadPool(r -> { Thread t = new Thread(r, "s02-http"); t.setDaemon(true); return t; });
        server.setExecutor(httpPool);
        server.start();

        // Keep netOnline and serverNetUp identical via single reference
        final AtomicBoolean online = serverNetUp;

        final TransferQueue queue = new TransferQueue();
        NetHold.clearAllForTest();
        final String idA = "s02-task-A-original-id";
        final String idB = "s02-task-B-user-paused-id";
        final File dirA = new File(root, "taskA"), dirB = new File(root, "taskB");
        dirA.mkdirs(); dirB.mkdirs();
        final File partA = new File(dirA, "part.bin"), partB = new File(dirB, "part.bin");
        final String urlA = "http://127.0.0.1:" + livePort + "/a";
        final String urlB = "http://127.0.0.1:" + livePort + "/b";
        final Set<HttpURLConnection> connsB = ConcurrentHashMap.newKeySet();

        int ta = queue.activate(idA);
        check(ta > 0 && queue.begin(idA, ta), "A started");
        FutureTask<Object> fa = new FutureTask<>(() -> {
            try {
                RangeFile.Hook hkA = new RangeFile.Hook() {
                    @Override public boolean cancelled() { return queue.state(idA) != TransferQueue.State.RUNNING; }
                    @Override public boolean beforeRetry() throws IOException {
                        // Mirrors TransferService.waitForNetwork before retry: block while offline, never sleep user-paused forever.
                        while (!online.get()) {
                            if (queue.state(idA) != TransferQueue.State.RUNNING) throw new InterruptedIOException("paused");
                            try { Thread.sleep(200L); } catch (InterruptedException e) { Thread.currentThread().interrupt(); throw new InterruptedIOException(); }
                        }
                        return true;
                    }
                };
                RangeFile.download(partA, urlA, () -> {
                    if (!online.get()) {
                        try { Thread.sleep(150L); } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
                        throw new SocketException("Network offline (simulated interface down)");
                    }
                    HttpURLConnection c = (HttpURLConnection) URI.create(urlA).toURL().openConnection();
                    c.setConnectTimeout(2500);
                    c.setReadTimeout(3500);
                    c.setRequestProperty("Connection", "close");
                    return c;
                }, (bytes, total) -> {
                    if (queue.state(idA) != TransferQueue.State.RUNNING) throw new InterruptedIOException("paused");
                }, hkA);
                queue.finish(idA, ta, true);
            } catch (Exception e) { throw new RuntimeException(e); }
            return null;
        });
        Thread thA = new Thread(fa, "s02-A-worker");
        thA.setDaemon(true);
        thA.start();

        int tb = queue.activate(idB);
        check(tb > 0 && queue.begin(idB, tb), "B started");
        FutureTask<Object> fb = new FutureTask<>(() -> {
            try {
                RangeFile.Hook hkB = new RangeFile.Hook() {
                    @Override public boolean cancelled() { return queue.state(idB) != TransferQueue.State.RUNNING; }
                    @Override public void track(HttpURLConnection c) { connsB.add(c); }
                    @Override public void untrack(HttpURLConnection c) { connsB.remove(c); }
                };
                RangeFile.download(partB, urlB, () -> {
                    HttpURLConnection c = (HttpURLConnection) URI.create(urlB).toURL().openConnection();
                    c.setConnectTimeout(2500);
                    c.setReadTimeout(3500);
                    c.setRequestProperty("Connection", "close");
                    return c;
                }, (x, y) -> {}, hkB);
                queue.finish(idB, tb, true);
            } catch (Exception ignored) {
            } finally {
                queue.endWriterForKeep(idB, tb);
            }
            return null;
        });
        Thread thB = new Thread(fb, "s02-B-worker");
        thB.setDaemon(true);
        thB.start();

        check(aFirstWindow.await(10, TimeUnit.SECONDS) && bFirstWindow.await(10, TimeUnit.SECONDS), "A and B first windows sent");
        Thread.sleep(300);
        check(partA.length() >= 65536 && partA.length() < src.length, "A partial prefix on disk before outage: " + partA.length());
        check(partB.length() > 0 && partB.length() < src.length, "B partial prefix on disk before user pause: " + partB.length());

        // t=0 outage: drop network AND user manually pauses B (never converted to net hold).
        long outageStart = System.currentTimeMillis();
        online.set(false);
        NetHold.markUserPaused(idB);
        queue.pause(idB);
        bPausedOnce.set(true);
        for (HttpURLConnection c : connsB) c.disconnect();
        thB.join(8000);
        // Server stays listening but rejects/closes immediately while offline=true (zero TCP accept on phone interface).

        // 5 seconds settle for socket teardown, then 8 samples spaced 6s apart (42s span) -> all inside 60s outage.
        Thread.sleep(5000);
        List<Long> samplesLen = new ArrayList<>();
        List<Long> samplesMtime = new ArrayList<>();
        List<Long> samplesBLen = new ArrayList<>();
        for (int i = 0; i < 8; i++) {
            samplesLen.add(partA.length());
            samplesMtime.add(partA.lastModified());
            samplesBLen.add(partB.length());
            if (i < 7) Thread.sleep(6000L);
        }
        for (Long l : samplesLen) check(l.equals(samplesLen.get(0)), "A bytes written during offline outage");
        for (Long t : samplesMtime) check(t.equals(samplesMtime.get(0)), "A mtime changed during offline outage");
        for (Long b : samplesBLen) check(b.equals(samplesBLen.get(0)), "user-paused B bytes changed during offline");
        check(samplesLen.get(0) > 0 && samplesLen.get(0) < src.length, "A partial length at outage strictly partial: " + samplesLen.get(0));
        check(bRequestsAfterPause.get() == 0, "user-paused B made zero HTTP requests after user pause");

        // Sleep remaining time to reach 60.0s real outage.
        long remainMs = 60000L - (System.currentTimeMillis() - outageStart);
        if (remainMs > 0) Thread.sleep(remainMs);

        // Restore network at t=60s. A resumes on the SAME task id and sends non-zero Range. B is user-paused so must stay paused.
        online.set(true);
        List<String> releasable = NetHold.releasable(id -> !online.get());
        check(!releasable.contains(idB), "NetHold.releasable excludes user-paused B");
        check(NetPolicy.shouldAutoRelease(NetHold.isNetHeld(idB), true, false, false, NetPolicy.WIFI, false) == false,
            "user-paused B must never auto-release on network return");

        fa.get(45, TimeUnit.SECONDS);
        fb.get(5, TimeUnit.SECONDS);
        check(sha256(partA).equals(sha256Bytes(src)), "A resumed after 60s outage is byte-exact (SHA-256 match)");
        check(partB.length() == samplesBLen.get(0), "user-paused B never downloaded more bytes after network recovery");

        boolean nonZeroRangeOnResume = false;
        synchronized (rangesA) {
            for (String r : rangesA) {
                if (r.startsWith("bytes=") && !r.equals("bytes=0-0")) {
                    int dash = r.indexOf('-');
                    String num = dash > 0 ? r.substring(6, dash) : "";
                    try { if (Long.parseLong(num.trim()) > 0) nonZeroRangeOnResume = true; } catch (Exception ignored) {}
                }
            }
        }
        check(nonZeroRangeOnResume, "server saw non-zero Range on resume after outage; ranges=" + rangesA);

        long totalSec = (System.currentTimeMillis() - tStart) / 1000;
        server.stop(0);
        httpPool.shutdownNow();
        NetHold.clearAllForTest();
        String summary = "S02-1 offline_seconds=60 samples=8 zero_write_confirmed=true user_paused_B_requests_after_pause="
            + bRequestsAfterPause.get() + " same_task_id=" + idA + " non_zero_range_resume=true total_wall_s=" + totalSec;
        System.out.println("PASS S02OfflineRangeChecks :: " + summary);

        try (var stream = Files.walk(root.toPath())) {
            stream.sorted(Comparator.reverseOrder()).forEach(p -> { try { Files.deleteIfExists(p); } catch (IOException ignored) {} });
        }
        Runtime.getRuntime().exit(0);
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

    static String sha256Bytes(byte[] b) throws Exception {
        byte[] d = MessageDigest.getInstance("SHA-256").digest(b);
        StringBuilder sb = new StringBuilder();
        for (byte v : d) sb.append(String.format(Locale.ROOT, "%02x", v & 255));
        return sb.toString();
    }
}
