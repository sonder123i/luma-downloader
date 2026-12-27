package app.link.mobile;

import android.content.Context;
import java.io.*;
import java.net.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;

/** S01-2 checks on the real GeneralDownloadManager scheduler: 10 rounds of queued-B cancel and double-resume A. */
public final class S01GeneralChecks {
    static final Map<String, AtomicInteger> streamOpens = new ConcurrentHashMap<>();
    static final Map<Integer, CountDownLatch> firstStreamOpened = new ConcurrentHashMap<>();
    static final AtomicInteger bNetworkOpens = new AtomicInteger();
    static int checks;

    static void check(boolean ok, String label) {
        checks++;
        if (!ok) throw new AssertionError("S01GeneralChecks failed: " + label);
    }

    static long startOffset(HttpURLConnection c) {
        String r = c.getRequestProperty("Range");
        if (r != null && r.startsWith("bytes=") && r.endsWith("-")) {
            try { return Long.parseLong(r.substring(6, r.length() - 1).trim()); } catch (NumberFormatException ignored) {}
        }
        return 0L;
    }

    static GeneralDownloadManager.Task row(GeneralDownloadManager m, String id) {
        return m.snapshot().stream().filter(t -> t.id.equals(id)).findFirst().orElseThrow();
    }

    static byte pattern(long pos) { return (byte) ((pos * 31 + 7) & 0xff); }

    static class Source extends HttpURLConnection {
        volatile boolean closed;
        final long start;
        Source(URL url) throws IOException { super(url); this.start = startOffset(this); }
        @Override public void connect() {}
        @Override public boolean usingProxy() { return false; }
        @Override public void disconnect() { closed = true; }
        @Override public int getResponseCode() { return start > 0 ? 206 : 200; }
        @Override public long getContentLengthLong() { return 65536L - start; }
        @Override public String getHeaderField(String name) {
            if ("ETag".equalsIgnoreCase(name)) return "\"gen-fixture-1\"";
            if ("Content-Range".equalsIgnoreCase(name) && start > 0) return "bytes " + start + "-65535/65536";
            if ("Content-Type".equalsIgnoreCase(name)) return "application/octet-stream";
            return null;
        }
        @Override public InputStream getInputStream() throws IOException {
            String path = url.getPath();
            AtomicInteger cnt = streamOpens.computeIfAbsent(path, k -> new AtomicInteger());
            int attempt = cnt.incrementAndGet();
            if (path.startsWith("/b-")) bNetworkOpens.incrementAndGet();
            final int round = path.startsWith("/a-") ? Integer.parseInt(path.substring(3)) : -1;
            final long baseStart = start;
            if (round > 0 && attempt == 1 && start == 0) firstStreamOpened.computeIfAbsent(round, k -> new CountDownLatch(1)).countDown();
            return new InputStream() {
                long delivered = baseStart;
                @Override public int read() throws IOException { byte[] b = new byte[1]; int n = read(b, 0, 1); return n < 0 ? -1 : b[0] & 255; }
                @Override public int read(byte[] b, int off, int len) throws IOException {
                    if (closed) throw new SocketException("Socket closed by pause/cancel");
                    if (round > 0 && attempt == 1 && start == 0 && delivered - baseStart >= 8192) {
                        long end = System.currentTimeMillis() + 4000;
                        while (!closed && System.currentTimeMillis() < end) {
                            try { Thread.sleep(5); } catch (InterruptedException e) { throw new InterruptedIOException(); }
                        }
                        if (closed) throw new SocketException("Socket closed by pause");
                    }
                    if (delivered >= 65536) return -1;
                    int n = (int) Math.min(Math.min(len, 4096), 65536 - delivered);
                    for (int i = 0; i < n; i++) b[off + i] = pattern(delivered + i);
                    delivered += n;
                    try { Thread.sleep(2L); } catch (InterruptedException e) { throw new InterruptedIOException(); }
                    return n;
                }
                @Override public void close() { closed = true; }
            };
        }
    }

    public static void main(String[] args) throws Exception {
        Thread.setDefaultUncaughtExceptionHandler((t, e) -> { e.printStackTrace(); Runtime.getRuntime().halt(3); });
        URL.setURLStreamHandlerFactory(scheme -> !"https".equals(scheme) ? null : new URLStreamHandler() {
            protected URLConnection openConnection(URL url) { try { return new Source(url); } catch (IOException e) { throw new RuntimeException(e); } }
        });
        Context context = new Context(new File(args[0]));
        GeneralDownloadManager m = GeneralDownloadManager.tryAcquire(context);
        try {
            m.setMaxConcurrent(1);
            m.setWifiOnly(false);
            NetGuard.get().resetForTest();

            for (int r = 1; r <= 10; r++) {
                String idA = m.create("https://example.org/a-" + r, "fileA-" + r + ".bin", 1, "");
                String idB = m.create("https://example.org/b-" + r, "fileB-" + r + ".bin", 1, "");
                List<String> onlyA = Collections.singletonList(idA);

                long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
                while (!firstStreamOpened.containsKey(r)) {
                    check(System.nanoTime() < deadline, "round " + r + " A first stream started");
                    Thread.sleep(5);
                }
                check("queued".equals(row(m, idB).status) || "waiting".equals(row(m, idB).status) || "running".equals(row(m, idB).status),
                    "B non-terminal before cancel, was " + row(m, idB).status);

                // Cancel B and double-resume A while first writer is unwinding after pause.
                m.cancel(Collections.singletonList(idB));
                m.pause(onlyA);
                m.resume(onlyA);
                m.resume(onlyA);

                check("cancelled".equals(row(m, idB).status), "B cancelled status");

                deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(12);
                while (!"completed".equals(row(m, idA).status)) {
                    GeneralDownloadManager.Task cur = row(m, idA);
                    if (System.nanoTime() >= deadline || "failed".equals(cur.status)) {
                        throw new AssertionError("round " + r + " A failed/stuck status=" + cur.status
                            + " errorCode=" + cur.errorCode + " message=" + cur.message + " done=" + cur.done + " size=" + cur.size);
                    }
                    Thread.sleep(15);
                }
                check(bNetworkOpens.get() == 0, "B zero network body opens so far, got " + bNetworkOpens.get());
            }
            check(bNetworkOpens.get() == 0, "final B network opens == 0");
            System.out.println("PASS " + checks + " S01GeneralChecks (10 rounds queued-B cancel 0 B streams + double-resume A all completed)");
        } finally {
            m.shutdown();
        }
        Runtime.getRuntime().exit(0);
    }
}
