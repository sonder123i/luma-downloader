package app.link.mobile;

/**
 * Pure-Java metered-network policy aligned with upstream NetGuard:
 *  - Unmetered network ("free") = NOT_METERED or TEMPORARILY_NOT_METERED capability, or a VPN whose
 *    underlay is Wi-Fi/Ethernet (or non-cellular).
 *  - Modes: "continue" (never block), "wifi" (block on metered), "ask" (block on metered unless the
 *    user allowed this session on metered).
 *  - Only tasks paused BY network protection auto-resume; user-paused tasks never do.
 */
final class NetPolicy {
    static final String ASK = "ask", CONTINUE = "continue", WIFI = "wifi";

    private NetPolicy() {}

    static String normalizeMode(String mode) {
        if (CONTINUE.equals(mode) || WIFI.equals(mode)) return mode;
        return ASK;
    }

    /** True when the active network is metered (cellular or metered hotspot). */
    static boolean metered(boolean notMetered, boolean temporarilyNotMetered,
                           boolean vpn, boolean wifi, boolean ethernet, boolean cellular,
                           boolean systemMetered) {
        if (notMetered || temporarilyNotMetered) return false;
        if (vpn) {
            // VPN over Wi-Fi/Ethernet is free; a VPN with explicit cellular transport is metered;
            // unknown underlay with non-cellular transport follows non-cellular = free (upstream rule).
            if (wifi || ethernet) return false;
            return cellular;
        }
        // Plain Wi-Fi/Ethernet without NOT_METERED can still be a metered hotspot (systemMetered=true).
        if (wifi || ethernet) return systemMetered;
        return true;
    }

    static boolean blocks(boolean metered, String mode, boolean sessionAllowed, boolean userExempt) {
        if (!metered) return false;
        String m = normalizeMode(mode);
        if (CONTINUE.equals(m)) return false;
        if (WIFI.equals(m)) return true;
        return !sessionAllowed && !userExempt;
    }

    /** Per-task/global "Wi-Fi only" rule: only unmetered Wi-Fi/Ethernet (or VPN over it). Metered hotspot is NOT free Wi-Fi. */
    static boolean wifiOnlyAllowed(boolean metered, boolean wifi, boolean ethernet) {
        return !metered && (wifi || ethernet);
    }

    static boolean shouldHold(boolean activeOrQueued, boolean blocked) {
        return activeOrQueued && blocked;
    }

    /** Auto-resume only tasks held by NetGuard, never user-paused ones. */
    static boolean shouldAutoRelease(boolean heldByNet, boolean userPaused, boolean userExempt,
                                     boolean metered, String mode, boolean sessionAllowed) {
        return heldByNet && !userPaused
                && !blocks(metered, mode, sessionAllowed, userExempt);
    }
}
