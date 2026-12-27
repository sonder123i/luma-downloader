package app.link.mobile;

import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashMap;
import java.util.Map;

/** Offline pure-JVM checks for metered policy, cross-task space budget and sanitized crash log. */
public final class NetAndBudgetChecks {
    static int count;
    static void check(boolean ok, String label) {
        count++;
        if (!ok) throw new AssertionError(label);
    }

    public static void main(String[] args) throws Exception {
        // 1. NetPolicy classification
        check(!NetPolicy.metered(true, false, false, true, false, false, false), "NOT_METERED Wi-Fi is unmetered");
        check(!NetPolicy.metered(false, true, false, false, false, true, true), "TEMPORARILY_NOT_METERED cellular is unmetered");
        check(!NetPolicy.metered(true, false, false, true, false, false, false), "declared free Wi-Fi is unmetered");
        check(NetPolicy.metered(false, false, false, true, false, false, true), "metered Wi-Fi hotspot is metered");
        check(NetPolicy.metered(false, false, false, false, false, true, true), "cellular is metered");
        check(!NetPolicy.metered(false, false, true, true, false, false, true), "VPN over Wi-Fi is unmetered even if VPN metered flag true");
        check(NetPolicy.metered(false, false, true, false, false, true, true), "VPN over cellular is metered");
        check(!NetPolicy.wifiOnlyAllowed(true, true, false), "metered hotspot is NOT accepted by wifiOnly");
        check(NetPolicy.wifiOnlyAllowed(false, true, false), "unmetered Wi-Fi accepted by wifiOnly");

        // 2. NetPolicy modes & release rules
        check(!NetPolicy.blocks(false, "ask", false, false), "Wi-Fi never blocks");
        check(NetPolicy.blocks(true, "ask", false, false), "ask blocks metered before consent");
        check(!NetPolicy.blocks(true, "ask", true, false), "ask allows after session consent");
        check(NetPolicy.blocks(true, "wifi", true, false), "wifi mode still blocks even with session consent");
        check(!NetPolicy.blocks(true, "continue", false, false), "continue never blocks");
        check(NetPolicy.blocks(true, "wifi", true, true), "strict mode rejects stale exemptions");
        check(!NetPolicy.blocks(true, "ask", false, true), "user-exempt task runs on metered");
        check(!NetPolicy.shouldAutoRelease(true, true, false, false, "ask", false), "user-paused task never auto-resumes");
        check(NetPolicy.shouldAutoRelease(true, false, false, false, "ask", false), "net-held task auto-resumes on free Wi-Fi");
        check(!NetPolicy.shouldAutoRelease(false, false, false, false, "ask", false), "not-held task not auto-resumed");
        check(NetPolicy.shouldHold(true, true) && !NetPolicy.shouldHold(false, true), "hold only active/queued tasks");

        // 3. DiskSpace live checks: usable space already excludes written bytes, so passing CURRENT remaining
        // bytes avoids double-counting written data (the bug SpaceBudget's static reservation suffered from).
        File root = Files.createTempDirectory("budget-test").toFile();
        try {
            long[] free = {1024L * 1024 * 1024}; // 1 GiB real free space
            File dirA = new File(root, "a"), dirB = new File(root, "b");
            dirA.mkdirs(); dirB.mkdirs();
            DiskSpace budget = new DiskSpace(d -> free[0]);
            budget.checkRemaining(dirA, 900L * 1024 * 1024); // 900 MiB + 45 MiB margin < 1 GiB
            boolean lowThrown = false;
            try { budget.checkRemaining(dirB, 1100L * 1024 * 1024); }
            catch (RangeFile.LowSpaceException expected) { lowThrown = true; }
            check(lowThrown, "remaining bytes exceeding free space minus margin is refused");
            // After writing 800 MiB to disk, real free space drops to 200 MiB; remaining need is only 100 MiB -> must pass.
            free[0] = 200L * 1024 * 1024;
            budget.checkRemaining(dirA, 100L * 1024 * 1024);
            // Checking remaining with tiny remaining (<margin scale) still passes near disk full with margin.
            try { budget.checkRemaining(dirA, 190L * 1024 * 1024); check(false, "should refuse when margin cannot fit"); }
            catch (RangeFile.LowSpaceException expected) { check(expected.available > 0, "LowSpaceException reports positive usable"); }
        } finally {
            for (File f : root.listFiles()) f.delete();
            root.delete();
        }

        // 3b. NetHold: only network-held tasks auto-release; manual pauses always win over later net holds.
        NetHold.clearAllForTest();
        NetHold.markNetHeld("t-net");
        NetHold.markUserPaused("t-user");
        NetHold.markNetHeld("t-user"); // net guard fires after user paused: must NOT override manual pause
        check(NetHold.isNetHeld("t-net") && !NetHold.isNetHeld("t-user"), "user pause never converted into net hold");
        java.util.List<String> release = NetHold.releasable(id -> false);
        check(release.equals(java.util.List.of("t-net")), "only net-held task is releasable when network free");
        check(NetHold.needsService(0), "last network hold must retain its listener after releasing writer");
        NetHold.markUserResumed("t-net");
        check(!NetHold.needsService(0) && NetHold.needsService(1), "manual pause does not keep service alive");
        check(NetHold.releasable(id -> false).isEmpty(), "released hold removed from net-held set");
        NetHold.clearAllForTest();

        // 4. CrashLog redaction: URL/query/cookie/message never appear, class/category/frames do.
        Throwable cause = new IOException("https://secret.example/download?token=TOPSECRET Cookie=SESSDATA12345");
        Throwable crash = new IllegalStateException("Bearer MY_PRIVATE_TOKEN", cause);
        String report = CrashLog.render(crash, "2026-12-26 11:00:00");
        check(report.contains("java.lang.IllegalStateException"), "exception class name recorded");
        check(report.contains("category=IllegalStateException"), "category recorded");
        check(report.contains("at app.link.mobile.NetAndBudgetChecks"), "stack frames recorded");
        check(!report.contains("TOPSECRET") && !report.contains("SESSDATA") && !report.contains("MY_PRIVATE_TOKEN")
                && !report.contains("secret.example") && !report.contains("https://"), "URL, token and cookie never in crash log: " + report);
        check(CrashLog.render(new java.net.SocketTimeoutException("timeout"), "t").contains("category=SocketTimeoutException"),
                "SocketTimeout category mapped");
        check(CrashLog.render(new RuntimeException("x"), "t").contains("category=OtherException"), "fallback category mapped");

        // Verify write() atomically produces a bounded file and does not throw on repeat writes
        Path tmpDir = Files.createTempDirectory("crash-log-test");
        try {
            CrashLog.write(tmpDir.toFile(), crash);
            CrashLog.write(tmpDir.toFile(), new NullPointerException());
            Path log = tmpDir.resolve("crash.log");
            check(Files.isRegularFile(log), "crash.log created");
            String content = Files.readString(log);
            check(content.contains("NullPointerException") && !content.contains("IllegalStateException"), "latest crash overwrites bounded file");
            check(!Files.exists(tmpDir.resolve("crash.log.tmp")), "no leftover tmp file");
        } finally {
            for (Path p : (Iterable<Path>) Files.list(tmpDir)::iterator) Files.deleteIfExists(p);
            Files.deleteIfExists(tmpDir);
        }

        System.out.println("PASS " + count + " NetPolicy, DiskSpace, NetHold and CrashLog checks");
    }
}
