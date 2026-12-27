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

        for (String test : new String[]{"partial", "unknown", "short", "huge", "empty"}) {
            GeneralFileTransfer.Outcome rejected = GeneralFileTransfer.run(base + "/invalid/" + test,
                    new File(dir, "invalid-" + test), -1, "", new GeneralFileTransfer.RateLimitControl(0), new Ctx());
            check("failed".equals(rejected.status) && "invalid_response".equals(rejected.code),
                    "invalid response " + test + " must never publish: " + rejected.status + "/" + rejected.code);
        }
        // 1. Pause mid-stream, then resume -> exact file and byte prefix reused
        File p1 = new File(dir, "g1.part");
        Ctx c1 = new Ctx();
        c1.paused = false;
        new Thread(() -> { try { Thread.sleep(350); } catch (InterruptedException ignored) {} c1.paused = true; }).start();
        GeneralFileTransfer.RateLimitControl rc = new GeneralFileTransfer.RateLimitControl(0);
        GeneralFileTransfer.Outcome r1 = GeneralFileTransfer.run(base + "/files/pause.bin", p1, -1, "", rc, c1);
        check(r1.status.equals("paused") && r1.size > 0, "expected paused with partial bytes, got " + r1.status + " size=" + r1.size);
        long pauseSize = p1.length();
        File cancelledPart = new File(dir, "cancelled.part");
        File cancelledMeta = new File(cancelledPart + ".gen-meta");
        java.nio.file.Files.copy(p1.toPath(), cancelledPart.toPath());
        java.nio.file.Files.copy(new File(p1 + ".gen-meta").toPath(), cancelledMeta.toPath());
        check(!GeneralFileTransfer.discardPartial(cancelledPart, true)
                && cancelledPart.length() == pauseSize && cancelledMeta.isFile(), "protected publication preserved");
        check(GeneralFileTransfer.discardPartial(cancelledPart, false)
                && !cancelledPart.exists() && !cancelledMeta.exists(), "discard paused checkpoint");
        check(GeneralFileTransfer.discardPartial(cancelledPart, false)
                && !cancelledPart.exists() && !cancelledMeta.exists(), "cancel before first write");
        Ctx restart = new Ctx() {
            @Override public void onConnection(java.net.HttpURLConnection c) {
                super.onConnection(c);
                if (c != null) check(c.getRequestProperty("Range") == null, "cancelled offset reused");
            }
        };
        check("completed".equals(GeneralFileTransfer.run(base + "/files/pause.bin", cancelledPart, -1, sha, rc, restart).status)
                && restart.connsOpened.get() == 1, "fresh download after cancellation");

        for (boolean cancel : new boolean[]{false, true}) {
            File full = new File(dir, "verify-" + cancel + ".part");
            Ctx stopHash = new Ctx() {
                int blocks;
                boolean verifying;
                @Override public void progress(long done, long total, long speed) {
                    verifying = done == total && speed == 0;
                }
                @Override public boolean cancelled() {
                    if (verifying && ++blocks == 3) {
                        cancelled = cancel;
                        paused = !cancel;
                    }
                    return cancelled;
                }
            };
            GeneralFileTransfer.Outcome stoppedHash = GeneralFileTransfer.run(base + "/verify", full, -1, sha, rc, stopHash);
            check((cancel ? "cancelled" : "paused").equals(stoppedHash.status) && stoppedHash.sha256.isEmpty()
                    && new File(full + ".gen-meta").isFile() && sha.equals(GeneralFilePlan.sha256Hex(full)),
                    "stop during hash must preserve unpublished bytes and checkpoint");
            if (cancel) {
                GeneralFileTransfer.discardPartial(full, false);
                check(!full.exists() && !new File(full + ".gen-meta").exists(), "cancel after hash worker exits");
            } else {
                File mismatch = new File(dir, "verify-mismatch.part");
                File mismatchMeta = new File(mismatch + ".gen-meta");
                java.nio.file.Files.copy(full.toPath(), mismatch.toPath());
                java.nio.file.Files.copy(new File(full + ".gen-meta").toPath(), mismatchMeta.toPath());
                Ctx wrong = new Ctx();
                GeneralFileTransfer.Outcome rejected = GeneralFileTransfer.run(base + "/verify", mismatch, -1,
                        "0000000000000000000000000000000000000000000000000000000000000000", rc, wrong);
                check("checksum_mismatch".equals(rejected.code) && wrong.connsOpened.get() == 0 && !mismatchMeta.exists(),
                        "failed local verification must invalidate the pending marker");
                Ctx local = new Ctx();
                GeneralFileTransfer.Outcome resumed = GeneralFileTransfer.run(base + "/verify", full, -1, sha, rc, local);
                check("completed".equals(resumed.status) && sha.equals(resumed.sha256) && local.connsOpened.get() == 0,
                        "paused verification resumes locally");
            }
        }
        File corrupt = new File(dir, "corrupt.part");
        java.nio.file.Files.copy(p1.toPath(), corrupt.toPath());
        java.nio.file.Files.copy(new File(p1 + ".gen-meta").toPath(), new File(corrupt + ".gen-meta").toPath());
        try (RandomAccessFile f = new RandomAccessFile(corrupt, "rw")) {
            int first = f.read(); f.seek(0); f.write(first ^ 1);
        }
        try (DataInputStream in = new DataInputStream(new FileInputStream(corrupt + ".gen-meta"))) {
            check(in.readUTF().equals(RangeFile.hash(base + "/files/pause.bin")), "URL must not persist");
        }
        GeneralFileTransfer.Outcome fixed = GeneralFileTransfer.run(base + "/files/pause.bin", corrupt, -1, "", rc, new Ctx());
        check("completed".equals(fixed.status) && sha.equals(fixed.sha256), "same-length prefix corruption");
        Ctx c2 = new Ctx();
        GeneralFileTransfer.Outcome r2 = GeneralFileTransfer.run(base + "/files/pause.bin", p1, -1, sha, rc, c2);
        check(r2.status.equals("completed") && r2.size == 12L * 1024 * 1024, "resume must complete exact size, got " + r2.status + " size=" + r2.size);

        // A redirected resource can reuse an ETag from a different URL. Do not splice that prefix.
        File redirected = new File(dir, "redirect.part");
        java.nio.file.Files.write(redirected.toPath(), new byte[]{1,2,3,4});
        try (DataOutputStream meta = new DataOutputStream(new FileOutputStream(redirected + ".gen-meta"))) {
            meta.writeUTF(RangeFile.hash(base + "/redirect"));
            meta.writeUTF("\"fixture-etag-v1\"");
            meta.writeLong(12L * 1024 * 1024);
            meta.writeLong(4);
            meta.writeUTF(RangeFile.hash(base + "/old-target"));
            meta.writeUTF(RangeFile.snapshot(RangeFile.prefix(redirected,4,null),redirected,4));
        }
        Ctx redirectedCtx = new Ctx();
        GeneralFileTransfer.Outcome replaced = GeneralFileTransfer.run(
                base + "/redirect", redirected, -1, sha, rc, redirectedCtx);
        check("completed".equals(replaced.status) && redirectedCtx.connsOpened.get() == 4,
                "changed target must request a full representation even with identical ETag and total");

        AtomicInteger wifiChecks = new AtomicInteger();
        Ctx joining = new Ctx() {
            @Override public boolean wifiAllowed() { return wifiChecks.incrementAndGet() >= 3; }
            @Override public void waiting(boolean active) {
                check(connsOpened.get() == 0, "must wait for Wi-Fi before opening first connection");
            }
        };
        GeneralFileTransfer.Outcome joined = GeneralFileTransfer.run(
                base + "/wifi", new File(dir, "wifi.part"), -1, sha, rc, joining);
        check("completed".equals(joined.status) && joining.connsOpened.get() == 1 && wifiChecks.get() >= 3,
                "initial Wi-Fi outage must recover automatically");
        Ctx manualPause = new Ctx() {
            @Override public boolean wifiAllowed() { return false; }
            @Override public void waiting(boolean active) { if (active) paused = true; }
        };
        GeneralFileTransfer.Outcome stopped = GeneralFileTransfer.run(
                base + "/wifi", new File(dir, "manual.part"), -1, "", rc, manualPause);
        check("paused".equals(stopped.status) && manualPause.paused && manualPause.connsOpened.get() == 0,
                "user pause while waiting must not dispatch a network request");

        // The socket keeps supplying buffered bytes after the default network disappears.
        File buffered = new File(dir, "buffered.part");
        Ctx lost = new Ctx() {
            @Override public boolean deferOffline() { return true; }
            @Override public boolean connected() { return lastDone == 0; }
        };
        GeneralFileTransfer.Outcome held = GeneralFileTransfer.run(
                base + "/buffered", buffered, -1, sha, new GeneralFileTransfer.RateLimitControl(1048576), lost);
        check("waiting".equals(held.status) && held.size > 0 && held.size == buffered.length()
                && held.size < 12 * 1024 * 1024, "buffered response must yield offline before completion");
        long prefix = held.size;
        Ctx online = new Ctx() {
            @Override public void onConnection(java.net.HttpURLConnection c) {
                if (c != null) check(("bytes=" + prefix + "-").equals(c.getRequestProperty("Range")),
                        "resume must request the saved prefix boundary");
            }
        };
        check("completed".equals(GeneralFileTransfer.run(base + "/buffered", buffered, -1, sha, rc, online).status),
                "buffered recovery checksum");

        AtomicInteger offlineChecks = new AtomicInteger();
        AtomicInteger transitions = new AtomicInteger();
        Ctx flaky = new Ctx() {
            @Override public boolean connected() { return connsOpened.get() == 0 || offlineChecks.incrementAndGet() > 3; }
            @Override public void waiting(boolean active) {
                check(active == (transitions.getAndIncrement() == 0), "wait then reconnect");
            }
        };
        GeneralFileTransfer.Outcome recovered = GeneralFileTransfer.run(
                base + "/offline", new File(dir, "offline.part"), -1, sha, rc, flaky);
        check("completed".equals(recovered.status) && transitions.get() == 2 && flaky.connsOpened.get() == 2,
                "network outage must wait and resume with correct checksum");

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

        // 4. Pause when sidecar checkpoint path is unwritable (blocked by non-empty directory):
        // must return failed/checkpoint_failed, never claim breakpoint preserved.
        File badPart = new File(dir, "badcp.part");
        File blockedMeta = new File(badPart.getPath() + ".gen-meta");
        blockedMeta.mkdirs();
        File blocker = new File(blockedMeta, "blocker");
        java.nio.file.Files.write(blocker.toPath(), new byte[]{1});
        final Ctx c5 = new Ctx();
        Thread p5 = new Thread(() -> { try { Thread.sleep(250); } catch (InterruptedException ignored) {} c5.paused = true; });
        p5.setDaemon(true);
        p5.start();
        GeneralFileTransfer.Outcome rBad = GeneralFileTransfer.run(base + "/files/pause.bin", badPart, -1, "", rc, c5);
        check("failed".equals(rBad.status) && "checkpoint_failed".equals(rBad.code),
                "unwritable checkpoint on pause must fail checkpoint_failed, got " + rBad.status + "/" + rBad.code);
        check(!rBad.message.contains("断点已保留"), "must never claim breakpoint preserved when meta write failed");

        Ctx disconnect = new Ctx() {
            java.net.HttpURLConnection conn;
            @Override public void onConnection(java.net.HttpURLConnection c) { conn = c; }
            @Override public void progress(long done, long total, long speedBps) {
                if (!paused && done > 0) {
                    paused = true;
                    conn.disconnect();
                }
            }
        };
        GeneralFileTransfer.Outcome disconnected = GeneralFileTransfer.run(
                base + "/files/pause.bin", badPart, -1, "", rc, disconnect);
        check(disconnected.pausePersistenceFailed(), "disconnect during pause must check checkpoint write");
        check(rBad.pausePersistenceFailed(), "manager must propagate failed pause");
        check(!r1.pausePersistenceFailed(), "normal pause stays paused");
        check(new GeneralFileTransfer.Outcome("failed", p1, 0, "", "disk_full", "").pausePersistenceFailed(),
                "manager must propagate disk_full even after a pause request");
        // Apply a new limit after transfer starts, verify it without restarting.
        GeneralFilePlan.RateBucket live = new GeneralFilePlan.RateBucket(0);
        GeneralFileTransfer.RateLimitControl limit = new GeneralFileTransfer.RateLimitControl(0);
        Ctx changing = new Ctx() {
            @Override public void progress(long done, long total, long speed) {
                if (done >= total) return;
                if (lastDone == 0) limit.setRateBps(512 * 1024);
                else if (live.rate() == 512 * 1024) {
                    limit.setRateBps(0);
                    paused = true;
                }
                lastDone = done;
            }
        };
        GeneralFileTransfer.Outcome changed = GeneralFileTransfer.downloadThrottled(
                base + "/files/pause.bin", new File(dir, "live-limit.part"), -1, "", live, limit, changing);
        check(changing.paused && "paused".equals(changed.status) && changing.connsOpened.get() == 1,
                "live rate change must reach active bucket without reopening the connection");

        // HTTP 416 (prefix no longer valid on shortened/replaced target) must reset to byte 0 and complete.
        File r416 = new File(dir, "stale-416.part");
        java.nio.file.Files.write(r416.toPath(), new byte[900_000]);
        String staleUrl = base + "/files/pause.bin";
        try (DataOutputStream out = new DataOutputStream(new FileOutputStream(r416 + ".gen-meta"))) {
            out.writeUTF(RangeFile.hash(staleUrl));
            out.writeUTF("\"old\"");
            out.writeLong(12L * 1024 * 1024);
            out.writeLong(r416.length());
            out.writeUTF(RangeFile.hash(staleUrl));
            out.writeUTF(RangeFile.snapshot(RangeFile.prefix(r416,r416.length(),null),r416,r416.length()));
        }
        AtomicInteger attempts416 = new AtomicInteger();
        Ctx c416 = new Ctx() {
            public java.net.HttpURLConnection open(java.net.URL u) throws java.io.IOException {
                java.net.HttpURLConnection c = (java.net.HttpURLConnection) u.openConnection();
                if (attempts416.incrementAndGet() > 1) return c;
                return new java.net.HttpURLConnection(u) {
                    public void connect() {}
                    public void disconnect() { c.disconnect(); }
                    public boolean usingProxy() { return false; }
                    public void setRequestProperty(String k, String v) { c.setRequestProperty(k, v); }
                    public String getRequestProperty(String k) { return c.getRequestProperty(k); }
                    public int getResponseCode() throws java.io.IOException {
                        check("bytes=900000-".equals(c.getRequestProperty("Range")), "416 must exercise a range");
                        return 416;
                    }
                };
            }
        };
        GeneralFileTransfer.Outcome o416 = GeneralFileTransfer.run(base + "/files/pause.bin", r416, -1, sha,
                new GeneralFileTransfer.RateLimitControl(0), c416);
        check(attempts416.get()==2 && "completed".equals(o416.status) && o416.size == 12L * 1024 * 1024 && sha.equals(o416.sha256),
                "HTTP 416 with non-zero stale offset must realign to 0 and complete, got " + o416.status + "/" + o416.code);

        // Pause after bytes beyond the 2 MiB periodic checkpoint must persist the latest offset in .gen-meta.
        File latePause = new File(dir, "late-pause.part");
        Ctx lateCtx = new Ctx() {
            long lastLogged;
            public boolean wifiAllowed() { return true; }
            public void progress(long done, long total, long speedBps) { lastLogged = done; }
            public boolean paused() { return paused || lastLogged >= 2_600_000L; }
        };
        GeneralFileTransfer.Outcome lateOut = GeneralFileTransfer.run(base + "/files/pause.bin", latePause, -1, sha,
                new GeneralFileTransfer.RateLimitControl(0), lateCtx);
        check("paused".equals(lateOut.status) && lateOut.size >= 2_600_000L,
                "pause past 2 MiB window must checkpoint: " + lateOut.status + " size=" + lateOut.size);
        long[] resumedMeta = new long[1];
        try (DataInputStream in = new DataInputStream(new FileInputStream(latePause + ".gen-meta"))) {
            in.readUTF(); in.readUTF(); in.readLong();
            resumedMeta[0] = in.readLong();
        }
        check(resumedMeta[0] == lateOut.size && resumedMeta[0] >= 2_600_000L,
                ".gen-meta must hold latest offset after pause, meta=" + resumedMeta[0] + " file=" + latePause.length());

        System.out.println("GeneralTransferLiveChecks PASS pause_resume_size=" + pauseSize + " conns=" + c2.connsOpened.get() + " checkpoint_fail_blocked + 416 + pause-meta");
    }
}
