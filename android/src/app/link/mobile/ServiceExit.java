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
}