package app.link.mobile;

import java.io.*;
import java.util.concurrent.atomic.AtomicInteger;

/** Pure-JVM live tests directly exercising GeneralFileTransfer (redirect, pause/resume, SHA-256 rejection). */
public final class GeneralTransferLiveChecks {
    static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError("FAILED: " + label);
    }

    static class Ctx implements GeneralFileTransfer.Hooks {
        volatile boolean cancelled, paused;
        volatile long lastDone, lastTotal;
        final AtomicInteger connsOpened = new AtomicInteger();
        public boolean cancelled() { return cancelled; }
        public boolean paused() { return paused; }
        public boolean wifiAllowed() { return true; }
        public void progress(long done, long total, long speedBps) { lastDone = done; lastTotal = total; }
        @Override public void onConnection(java.net.HttpURLConnection c) { if (c != null) connsOpened.incrementAndGet(); }
    }

    public static void main(String[] args) throws Exception {
        String base = args[0]; // e.g. http://127.0.0.1:port
        String sha = args[1];  // expected sha of pattern 12MiB
        File dir = new File(args[2]);
        dir.mkdirs();

        // 1. Pause mid-stream, then resume -> exact file and byte prefix reused
        File p1 = new File(dir, "g1.part");
        Ctx c1 = new Ctx();
        c1.paused = false;
        new Thread(() -> { try { Thread.sleep(350); } catch (InterruptedException ignored) {} c1.paused = true; }).start();
        GeneralFileTransfer.RateLimitControl rc = new GeneralFileTransfer.RateLimitControl(0);
        GeneralFileTransfer.Outcome r1 = GeneralFileTransfer.run(base + "/files/pause.bin", p1, -1, "", rc, c1);
        check(r1.status.equals("paused") && r1.size > 0, "expected paused with partial bytes, got " + r1.status + " size=" + r1.size);
        long pauseSize = p1.length();
        Ctx c2 = new Ctx();
        GeneralFileTransfer.Outcome r2 = GeneralFileTransfer.run(base + "/files/pause.bin", p1, -1, sha, rc, c2);
        check(r2.status.equals("completed") && r2.size == 12L * 1024 * 1024, "resume must complete exact size, got " + r2.status + " size=" + r2.size);

        // 2. Redirect loop -> server /loop returns 302 to /loop -> must fail cleanly, not StackOverflow
        File lp = new File(dir, "loop.part");
        Ctx c3 = new Ctx();
        GeneralFileTransfer.Outcome rl = GeneralFileTransfer.run(base + "/loop", lp, -1, "", rc, c3);
        check(rl.status.equals("failed"), "redirect loop must fail gracefully");

        // 3. Wrong expected SHA-256 must not return completed
        File hp = new File(dir, "hash.part");
        Ctx c4 = new Ctx();
        GeneralFileTransfer.Outcome rh = GeneralFileTransfer.run(base + "/files/pause.bin", hp, -1, "0000000000000000000000000000000000000000000000000000000000000000", rc, c4);
        check(rh.status.equals("failed") && "checksum_mismatch".equals(rh.code), "checksum mismatch must block publish");

        System.out.println("GeneralTransferLiveChecks PASS pause_resume_size=" + pauseSize + " conns=" + c2.connsOpened.get());
    }
}
