package app.link.mobile;

import android.app.*;
import android.content.*;
import android.content.pm.ServiceInfo;
import android.net.*;
import android.net.wifi.WifiManager;
import android.os.*;
import java.util.concurrent.*;

/** One foreground-service session per general file queue. Never runs tasks before startForeground succeeds. */
public final class GeneralTransferService extends Service {
    private static final int NOTICE = 35;
    private static final String TOKEN = "session", PAUSE = "app.link.PAUSE_FILES";
    private final ScheduledExecutorService events = Executors.newSingleThreadScheduledExecutor();
    private final ConnectivityManager.NetworkCallback callback = new ConnectivityManager.NetworkCallback() {
        @Override public void onAvailable(Network network) { changed(); }
        @Override public void onCapabilitiesChanged(Network network, NetworkCapabilities caps) { changed(); }
        @Override public void onLost(Network network) { changed(); }
        @Override public void onBlockedStatusChanged(Network network, boolean blocked) { changed(); }
    };
    private boolean registered;
    private TransferWakeLock cpu;
    private WifiManager.WifiLock wifiLock;
    private GeneralDownloadManager.Session owner;
    private int latest;
    private String previous = "";
    private ScheduledFuture<?> timer;
    private volatile boolean aborting;

    static void request(Context context, long token) {
        if (context.startForegroundService(new Intent(context, GeneralTransferService.class)
                .putExtra(TOKEN, token)) == null) throw new IllegalStateException("service unavailable");
    }

    @Override public IBinder onBind(Intent request) { return null; }

    @Override public void onCreate() {
        super.onCreate();
        cpu = new TransferWakeLock(this, "files");
        getSystemService(NotificationManager.class).createNotificationChannel(
                new NotificationChannel(TransferService.CHANNEL, "Luma 后台下载", NotificationManager.IMPORTANCE_LOW));
        try {
            WifiManager wm = (WifiManager) getApplicationContext().getSystemService(WIFI_SERVICE);
            if (wm != null) {
                wifiLock = wm.createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "Luma:files");
                wifiLock.setReferenceCounted(false);
            }
        } catch (RuntimeException ignored) {}
    }

    private Notification notification(String text, long token, boolean canPause) {
        PendingIntent open = PendingIntent.getActivity(this, NOTICE,
                new Intent(this, MainActivity.class).setAction("app.link.FILES"), PendingIntent.FLAG_IMMUTABLE);
        Notification.Builder builder = new Notification.Builder(this, TransferService.CHANNEL)
                .setSmallIcon(android.R.drawable.stat_sys_download).setContentTitle("微光 · 文件下载")
                .setContentText(text).setContentIntent(open).setOngoing(true).setOnlyAlertOnce(true);
        if (canPause) {
            Intent pause = new Intent(this, GeneralTransferService.class).setAction(PAUSE)
                    .setIdentifier(Long.toString(token)).putExtra(TOKEN, token);
            builder.addAction(new Notification.Action.Builder(null, "全部暂停",
                    PendingIntent.getService(this, NOTICE, pause, PendingIntent.FLAG_IMMUTABLE)).build());
        }
        return builder.build();
    }

    private boolean foreground(GeneralDownloadManager.Session next) {
        try {
            int type = android.os.Build.VERSION.SDK_INT >= 34
                    ? ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE
                    : ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC;
            startForeground(NOTICE, notification("准备文件队列", next == null ? 0 : next.token, true), type);
            // ActivityManager can silently refuse promotion under a background restriction.
            return (getForegroundServiceType() & type) == type;
        } catch (RuntimeException denied) {
            return false;
        }
    }

    /**
     * Pure session-token pause routing (A07): only accepts a pause intent whose
     * notification token matches the active owner session (or, after service recreation
     * when owner is null, matches the live looked-up session). Never routes a stale
     * notification token to a newer replacement session.
     */
    static GeneralDownloadManager.Session resolvePauseTarget(
            long token,
            GeneralDownloadManager.Session owner,
            GeneralDownloadManager.Session lookedUp) {
        if (token <= 0L) return null;
        if (owner != null) {
            return owner.token == token ? owner : null;
        }
        return lookedUp != null && lookedUp.token == token ? lookedUp : null;
    }

    @Override public synchronized int onStartCommand(Intent intent, int flags, int startId) {
        latest = startId;
        long token = intent == null ? 0 : intent.getLongExtra(TOKEN, 0);
        GeneralDownloadManager.Session next = GeneralDownloadManager.lookup(token);
        if (PAUSE.equals(intent == null ? null : intent.getAction())) {
            GeneralDownloadManager.Session target = resolvePauseTarget(token, owner, next);
            if (target != null) {
                events.execute(() -> { target.pauseTransfers(); refresh(); });
            } else if (owner == null) {
                stopSelfResult(startId);
            }
            return START_NOT_STICKY;
        }
        if (next == null) {
            if (owner == null) stopSelfResult(startId);
            return START_NOT_STICKY;
        }
        // Promote to foreground BEFORE adopting a session or letting tick() start workers.
        if (!foreground(next)) {
            String reason = "系统未允许后台下载，请回到文件页继续。";
            // The new session has not been adopted yet, so abort() alone cannot detach it.
            try {
                if (next != owner) next.stop(reason);
            } finally {
                abort(reason);
            }
            return START_NOT_STICKY;
        }
        owner = next;
        aborting = false;
        if (!registered) {
            try {
                getSystemService(ConnectivityManager.class).registerDefaultNetworkCallback(callback);
                registered = true;
            } catch (RuntimeException unavailable) { /* periodic check remains active */ }
        }
        if (timer == null) timer = events.scheduleWithFixedDelay(this::refresh, 0, 2, TimeUnit.SECONDS);
        else changed();
        return START_NOT_STICKY;
    }

    private void changed() {
        try { events.execute(this::refresh); }
        catch (RejectedExecutionException stopped) { /* callback already in flight at destruction */ }
    }

    private void refresh() {
        final int startId;
        final GeneralDownloadManager.Session active;
        synchronized (this) {
            if (aborting) return;
            startId = latest;
            active = owner;
        }
        if (active == null) return;
        try {
            GeneralDownloadManager.ActivityCounts counts = active.tick(SystemClock.elapsedRealtime());
            synchronized (this) {
                if (active != owner || startId != latest || aborting) return;
                if (counts == null) {
                    releaseLocks();
                    stopForeground(STOP_FOREGROUND_REMOVE);
                    stopSelfResult(startId);
                    return;
                }
                boolean working = counts.transfers + counts.saving > 0;
                cpu.update(working, counts.waiting > 0);
                if (wifiLock != null) {
                    try {
                        if (working && !wifiLock.isHeld()) wifiLock.acquire();
                        else if (!working && wifiLock.isHeld()) wifiLock.release();
                    } catch (RuntimeException ignored) {}
                }
                String text = "下载 " + counts.transfers + " · 保存 " + counts.saving +
                        " · 排队 " + counts.queued + " · 等网络 " + counts.waiting;
                String key = active.token + text;
                if (previous.equals(key)) return;
                previous = key;
                boolean canPause = counts.transfers + counts.queued + counts.waiting > 0;
                try {
                    getSystemService(NotificationManager.class).notify(NOTICE, notification(text, active.token, canPause));
                } catch (SecurityException disabled) { /* notifications disabled by user */ }
            }
        } catch (RuntimeException failure) {
            active.stop("后台下载遇到异常，回到文件页可重试。");
            stopSelfResult(startId);
        }
    }

    private synchronized void releaseLocks() {
        cpu.update(false);
        if (wifiLock != null) {
            try { if (wifiLock.isHeld()) wifiLock.release(); } catch (RuntimeException ignored) {}
        }
    }

    private void abort(String reason) {
        GeneralDownloadManager.Session active;
        synchronized (this) {
            aborting = true;
            active = owner;
            owner = null;
            releaseLocks();
        }
        if (active != null) {
            try { active.stopAsync(reason); } catch (RuntimeException ignored) {}
        }
        try { stopForeground(STOP_FOREGROUND_REMOVE); } catch (RuntimeException ignored) {}
        stopSelf();
    }

    @Override public void onTimeout(int startId, int fgsType) {
        abort("系统后台时限已到，回到文件页点击继续。");
    }

    @Override public void onDestroy() {
        synchronized (this) { aborting = true; }
        if (registered) {
            try { getSystemService(ConnectivityManager.class).unregisterNetworkCallback(callback); }
            catch (RuntimeException ignored) {}
            registered = false;
        }
        if (timer != null) { timer.cancel(false); timer = null; }
        GeneralDownloadManager.Session active;
        synchronized (this) {
            active = owner;
            owner = null;
            releaseLocks();
        }
        stopForeground(STOP_FOREGROUND_REMOVE);
        // Revoke session ownership immediately under short lock and run disk/socket teardown off main thread (A08).
        if (active != null) {
            try { active.stopAsync("后台服务已停止，回到文件页可继续。"); } catch (RuntimeException ignored) {}
        }
        events.shutdown();
        super.onDestroy();
    }
}
