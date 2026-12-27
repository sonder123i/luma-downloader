package app.link.mobile;

/**
 * How a stopping service should treat the queue. Kept Android-free so the timeout and idle
 * stop paths can be checked on a JVM; the real Android 15 foreground-service timeout still
 * needs a device to fire.
 *
 * An idle stop is decided before shutdown and means "nothing else needs me": every item is
 * paused by the user or already finished. Anything else is an abort, where the process can
 * no longer honour its queue and unfinished items must be reported as interrupted.
 */
final class ServiceExit {
    /** True when the stop is the service's own idle exit rather than a forced one. */
    static boolean idle(boolean timedOut,int activeCount) {
        return !timedOut && activeCount==0;
    }
    /** True when unwinding writers must drop their entries and report the interruption. */
    static boolean aborted(boolean timedOut,boolean idle) {
        return timedOut || !idle;
    }
    /**
     * The status to store for an unfinished item when the service goes away.
     * `timedOut` selects the system-limit wording; everything else is a plain interruption.
     */
    static String notice(boolean timedOut) {
        return timedOut?"系统后台下载时限已到，打开应用后可继续。":"已中断，点击继续下载";
    }

    /** True when persisted status still says active even though no queue/pending writer owns it. */
    static boolean orphanStatus(String stored, boolean userPaused, boolean hasQueue, boolean hasPending,
                                boolean hasFile, boolean hasJournal) {
        if (userPaused || hasQueue || hasPending || hasFile || hasJournal || stored == null) return false;
        // Explicit active-progress prefixes (same vocabulary as TaskSnapshot's progress strings). Never use
        // a bare "下载" prefix, which would swallow ErrorMapper's "下载或合并未完成，请检查…后重试。"
        for (String prefix : ACTIVE_PREFIXES) if (stored.startsWith(prefix)) return true;
        return stored.equals("排队中") || stored.equals("等待下载") || stored.startsWith("网络波动")
                || stored.startsWith("等待 Wi-Fi") || stored.startsWith("等待网络")
                || stored.startsWith("下载地址已过期") || stored.startsWith("流量保护暂停中")
                || stored.startsWith("等待免费 Wi-Fi");
    }

    private static final String[] ACTIVE_PREFIXES = {
        "下载中", "下载视频", "下载音轨", "正在合并", "正在保存", "正在读取", "读取中", "校验断点"
    };
}