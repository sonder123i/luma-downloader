package app.link.mobile;

import android.content.Context;
import android.content.SharedPreferences;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.os.Handler;
import android.os.Looper;

import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Global metered-network guard aligned with upstream NetGuard.kt.
 * - Only persisted state is the selected mode. Session consent and per-task exemptions live in memory
 *   and are forgotten after 60s back on unmetered Wi-Fi (scheduled via main Handler) or process exit.
 * - Per-task user exemption never bypasses a task's own strict "Wi-Fi only" flag.
 * - Only tasks marked heldByNet by a queue auto-resume; manual pauses are never overridden.
 */
public final class NetGuard {
    public static final String PREFS = "linkNetGuard";
    private static final long FORGET_DELAY_MS = 60_000L;
    private static final NetGuard INSTANCE = new NetGuard();

    private volatile java.lang.ref.WeakReference<Context> appRef = new java.lang.ref.WeakReference<>(null);
    private volatile String mode = NetPolicy.CONTINUE;
    private volatile boolean metered;
    private volatile boolean networkKnown;
    private volatile boolean sessionAllowed;
    private final Set<String> userExempt = ConcurrentHashMap.newKeySet();
    private final Set<Runnable> listeners = ConcurrentHashMap.newKeySet();
    private final Object lock = new Object();
    private Handler main;
    private Runnable forgetRunnable;
    private boolean registered;

    public static NetGuard get() { return INSTANCE; }

    public static String readMode(Context context) {
        return NetPolicy.normalizeMode(context.getApplicationContext()
                .getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString("mode", NetPolicy.CONTINUE));
    }

    private NetGuard() {}

    public void attach(Context context) {
        Context application = context.getApplicationContext();
        synchronized (lock) {
            appRef = new java.lang.ref.WeakReference<>(application);
            if (main == null) main = new Handler(Looper.getMainLooper());
            SharedPreferences prefs = application.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
            mode = NetPolicy.normalizeMode(prefs.getString("mode", NetPolicy.CONTINUE));
            // sessionAllowed and userExempt are intentionally NOT loaded from disk (in-memory only).
            if (!registered) {
                ConnectivityManager cm = application.getSystemService(ConnectivityManager.class);
                if (cm != null) {
                    try {
                        cm.registerDefaultNetworkCallback(new ConnectivityManager.NetworkCallback() {
                            @Override public void onAvailable(Network network) { refresh(cm); }
                            @Override public void onCapabilitiesChanged(Network network, NetworkCapabilities caps) { refresh(cm); }
                            @Override public void onLost(Network network) { refresh(cm); }
                        }, main);
                        registered = true;
                    } catch (RuntimeException ignored) { /* caller-side checks still apply */ }
                }
            }
        }
        refresh();
    }

    private SharedPreferences prefs() {
        Context c = appRef.get();
        return c == null ? null : c.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    private void refresh() {
        Context c = appRef.get();
        if (c == null) return;
        ConnectivityManager cm = c.getSystemService(ConnectivityManager.class);
        if (cm != null) refresh(cm);
    }

    private static boolean isMeteredCaps(ConnectivityManager cm, NetworkCapabilities caps) {
        boolean tempNotMetered = android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.R
                && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_TEMPORARILY_NOT_METERED);
        return NetPolicy.metered(
                caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED), tempNotMetered,
                caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN),
                caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI),
                caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET),
                caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR), cm.isActiveNetworkMetered());
    }

    private void refresh(ConnectivityManager cm) {
        Network n = cm.getActiveNetwork();
        NetworkCapabilities caps = n == null ? null : cm.getNetworkCapabilities(n);
        boolean known = caps != null && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET);
        boolean m = caps == null ? metered : isMeteredCaps(cm, caps);
        boolean changed;
        synchronized (lock) {
            boolean oldBlocked = blockedLocked();
            boolean wasKnown = networkKnown;
            boolean wasMetered = metered;
            metered = m;
            networkKnown = known;
            if (known && !m) scheduleForgetLocked();
            else cancelForgetLocked();
            changed = oldBlocked != blockedLocked() || m != wasMetered || known != wasKnown;
        }
        if (changed) notifyChange();
    }

    private void scheduleForgetLocked() {
        if (forgetRunnable != null || !networkKnown || main == null
                || (!sessionAllowed && userExempt.isEmpty())) return;
        final Handler h = main;
        forgetRunnable = new Runnable() {
            @Override public void run() {
                synchronized (lock) {
                    forgetRunnable = null;
                    if (metered) return;
                    sessionAllowed = false;
                    userExempt.clear();
                }
                notifyChange();
            }
        };
        h.postDelayed(forgetRunnable, FORGET_DELAY_MS);
    }

    private void cancelForgetLocked() {
        if (forgetRunnable != null && main != null) {
            main.removeCallbacks(forgetRunnable);
            forgetRunnable = null;
        }
    }

    private boolean blockedLocked() {
        return NetPolicy.blocks(metered, mode, sessionAllowed, false);
    }

    private void notifyChange() {
        for (Runnable r : listeners) {
            try { r.run(); } catch (RuntimeException ignored) {}
        }
    }

    public void addListener(Runnable listener) {
        listeners.add(listener);
    }

    public void removeListener(Runnable listener) { listeners.remove(listener); }

    public String mode() { return mode; }

    public boolean isMetered() { return metered; }

    public boolean isSessionAllowed() { return sessionAllowed; }

    public boolean isNetworkKnown() { return networkKnown; }

    /** Whether global policy currently blocks non-wifiOnly transfers. */
    public boolean blocked() {
        synchronized (lock) { return blockedLocked(); }
    }

    /** Combined check: strict per-task wifiOnly OR global NetGuard policy. */
    public boolean blocks(boolean taskWifiOnly) {
        return blocks(taskWifiOnly, null);
    }

    /** True only when an active default network currently offers internet connectivity. */
    public boolean isOnline() {
        Context c = appRef.get();
        if (c == null) return networkKnown;
        ConnectivityManager cm = c.getSystemService(ConnectivityManager.class);
        if (cm == null) return false;
        Network n = cm.getActiveNetwork();
        NetworkCapabilities caps = n == null ? null : cm.getNetworkCapabilities(n);
        return caps != null && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET);
    }

    /** Policy block for non-offline cases: offline tasks are plain offline, never counted as NetGuard-held. */
    public boolean blocksOnline(boolean taskWifiOnly, String taskId) {
        return isOnline() && blocks(taskWifiOnly, taskId);
    }

    /** Block check including per-task user exemption (which never bypasses taskWifiOnly). */
    public boolean blocks(boolean taskWifiOnly, String taskId) {
        if (taskWifiOnly) return !wifiOnlyOnCurrent();
        synchronized (lock) {
            if (NetPolicy.ASK.equals(mode) && taskId != null && userExempt.contains(taskId)) return false;
            return blockedLocked();
        }
    }

    public boolean blocksTask(boolean taskWifiOnly, String taskId) {
        return blocks(taskWifiOnly, taskId);
    }

    private boolean wifiOnlyOnCurrent() {
        Context c = appRef.get();
        if (c == null) return false;
        ConnectivityManager cm = c.getSystemService(ConnectivityManager.class);
        if (cm == null) return false;
        Network n = cm.getActiveNetwork();
        NetworkCapabilities caps = n == null ? null : cm.getNetworkCapabilities(n);
        if (caps == null) return false;
        boolean m = isMeteredCaps(cm, caps);
        return NetPolicy.wifiOnlyAllowed(m, caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI),
                caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET));
    }

    /** Called when user taps "continue anyway" for a specific task. Never bypasses task wifiOnly. */
    public void exemptTask(String id) {
        if (!validId(id) || !NetPolicy.ASK.equals(mode)) return;
        boolean changed;
        synchronized (lock) { changed = NetPolicy.ASK.equals(mode) && userExempt.add(id); }
        scheduleForgetIfOnWifi();
        if (changed) notifyChange();
    }

    /** Grant exemption only when the user explicitly resumed a task that NetGuard is currently holding. */
    public void exemptIfBlocked(boolean taskWifiOnly, String id) {
        if (taskWifiOnly || !validId(id)) return;
        if (!blocked()) return;
        exemptTask(id);
    }

    private static boolean validId(String id) {
        if (id == null || id.isEmpty() || id.length() > 128) return false;
        for (int i = 0; i < id.length(); i++) {
            char ch = id.charAt(i);
            if (!((ch >= '0' && ch <= '9') || (ch >= 'a' && ch <= 'f') || (ch >= 'A' && ch <= 'F'))) return false;
        }
        return true;
    }

    public boolean isTaskExempt(String id) { return userExempt.contains(id); }

    private void scheduleForgetIfOnWifi() {
        synchronized (lock) { if (!metered) scheduleForgetLocked(); }
    }

    /** Allow all non-wifiOnly downloads on cellular for the current metered session (memory only). */
    public void allowMeteredForSession(boolean allow) {
        synchronized (lock) {
            sessionAllowed = allow && NetPolicy.ASK.equals(mode);
            if (!allow) userExempt.clear();
            if (!metered) scheduleForgetLocked();
        }
        notifyChange();
    }

    public void setMode(Context context, String newMode) {
        attach(context);
        String m = NetPolicy.normalizeMode(newMode);
        synchronized (lock) {
            if (!mode.equals(m)) {
                sessionAllowed = false;
                userExempt.clear();
            }
            mode = m;
            if (!metered) scheduleForgetLocked();
        }
        SharedPreferences prefs = prefs();
        if (prefs != null) prefs.edit().putString("mode", m).apply();
        // Always notify: queue holds also depend on task wifiOnly / exemptions, not just global blocked.
        notifyChange();
    }

    public String summaryText() {
        if (!metered) return "当前：免费网络";
        if (blocked()) return NetPolicy.ASK.equals(mode) ? "当前：移动数据（等待你确认）" : "当前：移动数据（已暂停保护）";
        return "当前：移动数据（已允许下载）";
    }
}
