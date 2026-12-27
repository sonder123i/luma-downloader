package app.link.mobile;

import android.content.Context;
import java.io.*;
import java.lang.reflect.Field;
import java.net.*;
import java.util.*;
import java.util.concurrent.atomic.AtomicInteger;

/** S02-1 (15-min offline grace -> pause) and S02-3 (wifi-only vs metered / manual pause) checks on real GeneralDownloadManager + NetPolicy. */
public final class S02GeneralPolicyChecks {
    static int passed;
    static void check(boolean ok, String label) {
        passed++;
        if (!ok) throw new AssertionError("S02GeneralPolicyChecks failed: " + label);
    }

    static void setLongField(Object target, String fieldName, long value) throws Exception {
        Field f = target.getClass().getDeclaredField(fieldName);
        f.setAccessible(true);
        f.setLong(target, value);
    }

    static long getLongField(Object target, String fieldName) throws Exception {
        Field f = target.getClass().getDeclaredField(fieldName);
        f.setAccessible(true);
        return f.getLong(target);
    }

    public static void main(String[] args) throws Exception {
        Thread.setDefaultUncaughtExceptionHandler((t, e) -> { e.printStackTrace(); Runtime.getRuntime().halt(3); });
        Context context = new Context(new File(args[0]));
        GeneralDownloadManager m = GeneralDownloadManager.tryAcquire(context);
        try {
            m.setMaxConcurrent(1);
            m.setEnabled(true);
            android.net.NetworkCapabilities.online = false;
            GeneralTransferService.deny = false;

            String id = m.create("https://example.org/offline15m.bin", null, 1, "");
            GeneralDownloadManager.Task t = m.snapshot().stream().filter(x -> x.id.equals(id)).findFirst().orElseThrow();
            m.setEnabled(false);
            long wEnd = System.nanoTime() + java.util.concurrent.TimeUnit.SECONDS.toNanos(4);
            while ((t.reserved || t.worker != null) && System.nanoTime() < wEnd) Thread.sleep(10);
            check(!t.reserved, "no in-flight reservation before tick policy simulation");

            // Force task into WAITING state as GeneralFileTransfer does when offline (set via reflection to simulate mid-run offline outcome).
            Field st = t.getClass().getDeclaredField("status"); // volatile String package field
            st.setAccessible(true);
            st.set(t, "waiting");
            t.waitingSince = 10_000L;
            t.reserved = false;
            t.netHeld = false;
            Field netHeld = t.getClass().getDeclaredField("netHeld");
            netHeld.setAccessible(true);

            GeneralDownloadManager.Session session = m.new Session();
            Field sessF = GeneralDownloadManager.class.getDeclaredField("session");
            sessF.setAccessible(true);
            sessF.set(m, session);
            check(session != null, "session injected");
            // Force session.ready = true via reflection? Session.tick sets ready=true itself on first call when session==this.
            Field rdy = session.getClass().getDeclaredField("ready");
            rdy.setAccessible(true);
            rdy.setBoolean(session, true);

            // Simulate ticks during offline: clock value = waitingSince + elapsed (15 min limit minus margin stays waiting).
            long before = android.os.SystemClock.now;
            GeneralDownloadManager.Session s = session;
            try {
                // Advance elapsedRealtime via SystemClock.now stub: tick(now) param uses passed now for timeout check.
                s.tick(10_000L + GeneralDownloadManager.WAIT_LIMIT_MS - 1L);
                check("waiting".equals(t.status), "offline < 15 minutes stays WAITING (not paused prematurely), got " + t.status);
                check("等待网络已超时，点击继续可重试。".equals(t.message) == false, "timeout message not set before 15 min");

                // Policy-blocked hold time must NOT count toward offline grace budget: netHeld tick resets waitingSince to now.
                netHeld.setBoolean(t, true);
                long unblockNow = 10_000L + GeneralDownloadManager.WAIT_LIMIT_MS + 600_000L;
                s.tick(unblockNow);
                check(t.waitingSince == unblockNow && !t.netHeld, "net-held release resets offline grace clock instead of charging held time");
            } finally {
                android.os.SystemClock.now = before;
            }

            // Cross the 15-minute offline grace boundary from a fresh 15-min baseline: must turn PAUSED with timeout message and stay paused.
            t.status = "waiting";
            t.reserved = false;
            t.netHeld = false;
            t.waitingSince = 10_000L;
            s.tick(10_000L + GeneralDownloadManager.WAIT_LIMIT_MS - 1L);
            check("waiting".equals(t.status), "offline at 15 min minus 1ms still waiting");
            s.tick(10_000L + GeneralDownloadManager.WAIT_LIMIT_MS);
            check("paused".equals(t.status), "continuous offline >= 15 min turns WAITING into PAUSED, got " + t.status);
            check(t.message != null && t.message.contains("超时"), "timeout pause message explains reason, got " + t.message);
            s.tick(10_000L + GeneralDownloadManager.WAIT_LIMIT_MS + 60_000L);
            check("paused".equals(t.status), "timed-out paused task is NOT auto-resumed by later offline ticks");
            android.net.NetworkCapabilities.online = true;
            s.tick(10_000L + GeneralDownloadManager.WAIT_LIMIT_MS + 120_000L);
            check("paused".equals(t.status), "even after network returns, timeout-paused task needs explicit user resume");

            // NetPolicy / NetHold S02-3 rules (Wi-Fi only on metered cell: new task, auto retry, manual continue, cold start):
            check(NetPolicy.blocks(true, NetPolicy.WIFI, false, false), "WIFI mode blocks metered cellular");
            check(NetPolicy.blocks(true, NetPolicy.WIFI, true, true), "WIFI strict policy blocks even sessionAllowed/exempt flags on metered (userExempt semantics)");
            check(!NetPolicy.blocks(false, NetPolicy.WIFI, false, false), "unmetered Wi-Fi allows WIFI mode");
            check(NetPolicy.wifiOnlyAllowed(false, true, false), "wifiOnly allowed on free Wi-Fi");
            check(!NetPolicy.wifiOnlyAllowed(true, true, false), "wifiOnly refused on metered hotspot");

            // Hand-paused task vs net-held task across connectivity return and cold start:
            NetHold.clearAllForTest();
            NetHold.markNetHeld("net-held-1");
            NetHold.markUserPaused("manual-pause-1");
            check(NetHold.isNetHeld("net-held-1") && !NetHold.isUserPaused("net-held-1"), "net-held flag set for net-held-1");
            check(NetHold.isUserPaused("manual-pause-1") && !NetHold.isNetHeld("manual-pause-1"), "user pause never marked net-held");
            List<String> rel = NetHold.releasable(tid -> false); // nothing blocked now
            check(rel.contains("net-held-1") && !rel.contains("manual-pause-1"), "only net-held task releasable on return to Wi-Fi");
            check(!NetPolicy.shouldAutoRelease(NetHold.isNetHeld("manual-pause-1"), true, false, false, NetPolicy.WIFI, false),
                "manual-pause-1 never auto-resumes on Wi-Fi return");
            check(NetPolicy.shouldAutoRelease(NetHold.isNetHeld("net-held-1"), false, false, false, NetPolicy.WIFI, false),
                "net-held task auto-resumes on Wi-Fi return");
            NetHold.clearAllForTest();

            System.out.println("PASS " + passed + " S02GeneralPolicyChecks (15-min offline tick to paused, Wi-Fi/cellular policy and manual-pause isolation)");
        } finally {
            m.shutdown();
        }
        Runtime.getRuntime().exit(0);
    }
}
