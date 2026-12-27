package app.link.mobile;

import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;

/**
 * Tracks tasks paused BY global/per-task network protection (upstream heldByNet semantics).
 * Process-local by design: process death normalizes non-user-paused holds to resumable interrupted rows,
 * never overriding a user's explicit pause. User-paused tasks never enter this set.
 */
final class NetHold {
    private static final Set<String> HELD = ConcurrentHashMap.newKeySet();
    private static final Set<String> USER_PAUSED = ConcurrentHashMap.newKeySet();

    private NetHold() {}

    static void markNetHeld(String id) {
        if (id == null) return;
        if (!USER_PAUSED.contains(id)) HELD.add(id);
    }

    static void markUserPaused(String id) {
        if (id == null) return;
        HELD.remove(id);
        USER_PAUSED.add(id);
    }

    static void markUserResumed(String id) {
        if (id == null) return;
        USER_PAUSED.remove(id);
        HELD.remove(id);
    }

    static void forget(String id) {
        if (id == null) return;
        HELD.remove(id);
        USER_PAUSED.remove(id);
    }

    static boolean isNetHeld(String id) { return id != null && HELD.contains(id); }

    static java.util.Collection<String> heldIds() { return HELD; }

    static boolean needsService(int activeCount) { return activeCount > 0 || !HELD.isEmpty(); }

    static boolean isUserPaused(String id) { return id != null && USER_PAUSED.contains(id); }

    /** Ids held by network protection that are no longer blocked and were not manually paused. */
    static List<String> releasable(java.util.function.Predicate<String> stillBlocked) {
        List<String> out = new ArrayList<>();
        for (String id : HELD) {
            if (USER_PAUSED.contains(id)) continue;
            if (!stillBlocked.test(id)) out.add(id);
        }
        return out;
    }

    static void clearAllForTest() { HELD.clear(); USER_PAUSED.clear(); }
}
