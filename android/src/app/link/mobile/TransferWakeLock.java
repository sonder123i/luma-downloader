package app.link.mobile;

import android.content.Context;
import android.os.PowerManager;
import android.os.SystemClock;

/** Bounded partial CPU lock. Never turns on the screen or changes device power settings. */
final class TransferWakeLock {
    private static final long LEASE = 10 * 60_000L;
    static final long RECONNECT_GRACE = 120_000L;
    private static final long SOLID_BUSY_RESET_MS = 60_000L;
    private final PowerManager.WakeLock lock;
    private long renewAt;
    private long graceUntil;

    TransferWakeLock(Context context, String tag) {
        PowerManager pm = context.getSystemService(PowerManager.class);
        lock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "Luma:" + tag);
        lock.setReferenceCounted(false);
    }

    void update(boolean busy) { update(busy, false); }

    synchronized void update(boolean busy, boolean waiting) {
        long now = SystemClock.elapsedRealtime();
        // Bridge a temporary loss of the active network with ONE bounded window: while graceUntil is
        // still in the future, neither repeated callbacks nor brief busy blips open a new acquire() call.
        if (!busy && waiting && graceUntil > now) return;
        if (graceUntil != 0L && now >= graceUntil) {
            if (lock.isHeld()) lock.release();
            graceUntil = 0L;
            renewAt = 0L;
        }
        if (busy) {
            if (!lock.isHeld() || now >= renewAt) {
                lock.acquire(LEASE);
                renewAt = now + LEASE / 2;
            }
        } else if (waiting && lock.isHeld() && graceUntil == 0L) {
            graceUntil = now + RECONNECT_GRACE;
            renewAt = 0L;
            lock.acquire(RECONNECT_GRACE);
        } else {
            if (lock.isHeld()) lock.release();
            renewAt = 0L;
        }
    }
}
