package app.link.mobile;

import android.content.Context;
import android.os.Handler;

/** Exercises the REAL NetGuard.java against controllable framework stubs. */
public final class NetGuardChecks {
    static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
    }

    public static void main(String[] args) throws Exception {
        Context ctx = new Context(null);
        // Seed legacy persisted keys from an older build: must NOT be restored on attach.
        ctx.getSharedPreferences("linkNetGuard", 0).edit().putBoolean("sessionAllowed", true).putString("mode", "ask").apply();
        android.net.NetworkCapabilities.metered = true;

        NetGuard g = NetGuard.get();
        g.attach(ctx);
        check(g.mode().equals("ask"), "mode restored from prefs");
        check(g.isMetered(), "metered network detected");
        check(g.blocked(), "ask mode blocks metered without session consent");
        check(!g.isSessionAllowed(), "persisted sessionAllowed must never be trusted across restart");

        // General task ids (20 hex) and video task ids (64 hex) are both accepted for exemption.
        String generalId = "0123456789abcdef0123";
        g.exemptTask(generalId);
        check(g.isTaskExempt(generalId) && !g.blocks(false, generalId), "20-char general task exemption works");
        // Task wifiOnly must never be bypassed by userExempt.
        check(g.blocks(true, generalId), "task wifiOnly cannot be bypassed by exemption on metered network");
        // Non-metered wifiOnly is allowed.
        android.net.NetworkCapabilities.metered = false;
        check(!g.blocks(true, generalId), "task wifiOnly allowed on free Wi-Fi");

        // Metered again; session consent + exemption must expire after 60s via Handler scheduling.
        android.net.NetworkCapabilities.metered = true;
        g.allowMeteredForSession(true);
        check(!g.blocked(), "session consent releases metered block");
        check(g.blocks(true, "not-exempt"), "task wifiOnly still blocks on metered even after session consent");
        android.net.NetworkCapabilities.metered = false;
        // Simulate callback refresh moving to free Wi-Fi so forget timer schedules.
        android.net.ConnectivityManager cm = (android.net.ConnectivityManager) ctx.getSystemService(android.content.Context.CONNECTIVITY_SERVICE);
        cm.callback.onCapabilitiesChanged(cm.activeNetwork, cm.caps);
        check(Handler.pendingCount() >= 1, "forgetConsent must be scheduled on Handler (not lazy-only)");

        // Cut back to metered before 60s elapses: timer cancelled (upstream semantics: leaving free network cancels countdown).
        android.net.NetworkCapabilities.metered = true;
        cm.callback.onCapabilitiesChanged(cm.activeNetwork, cm.caps);
        Handler.runAllScheduled();
        check(g.isSessionAllowed(), "returning to cellular within 60s keeps session consent");

        // Now stay on free Wi-Fi for full 60s and let the timer fire -> consent and exemptions cleared.
        android.net.NetworkCapabilities.metered = false;
        cm.callback.onCapabilitiesChanged(cm.activeNetwork, cm.caps);
        Handler.runAllScheduled();
        check(!g.isSessionAllowed() && !g.isTaskExempt(generalId), "after 60s on free Wi-Fi consent and exemptions are forgotten");

        // Wi-Fi-only global mode ignores session consent but per-task exempt never bypasses task wifiOnly.
        g.exemptTask(generalId);
        g.setMode(ctx, "wifi");
        g.exemptIfBlocked(false, generalId);
        check(!g.isTaskExempt(generalId), "strict mode revokes exemptions and rejects new grants");
        android.net.NetworkCapabilities.metered = true;
        cm.callback.onCapabilitiesChanged(cm.activeNetwork, cm.caps);
        g.allowMeteredForSession(true);
        check(g.blocked(), "wifi mode still blocks with session consent");
        check(g.blocks(true, generalId), "task wifiOnly still blocks even when global wifi allows");

        // Exemption ids restricted to hex (no arbitrary strings).
        g.exemptTask("../../bad");
        check(!g.isTaskExempt("../../bad"), "non-hex id rejected");
        System.out.println("PASS NetGuard real-class checks");
    }
}
