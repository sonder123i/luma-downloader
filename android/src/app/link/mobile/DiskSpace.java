package app.link.mobile;

import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.util.function.Function;

/**
 * Live volume free-space checks. Because filesystem usable-space already subtracts bytes written so far,
 * callers pass the CURRENT remaining bytes to write (never the original total) to avoid double-counting.
 */
final class DiskSpace {
    private static final long MIN_MARGIN = 16L * 1024 * 1024;
    private static final DiskSpace SHARED = new DiskSpace(DiskSpace::probeUsable);

    private final Function<File, Long> usableProbe;

    DiskSpace(Function<File, Long> usableProbe) { this.usableProbe = usableProbe; }

    static DiskSpace shared() { return SHARED; }

    private static long probeUsable(File dir) {
        File target = dir.getAbsoluteFile();
        while (target != null && !target.exists()) target = target.getParentFile();
        if (target == null) return -1L;
        try {
            return Files.getFileStore(target.toPath()).getUsableSpace();
        } catch (IOException | SecurityException e) {
            return -1L;
        }
    }

    static long marginFor(long bytes) {
        return Math.max(MIN_MARGIN, Math.max(0L, bytes) / 20);
    }

    long usable(File dir) { return usableProbe.apply(dir); }

    /** Throws LowSpaceException when usable space on dir's volume cannot cover remaining + safety margin. */
    void checkRemaining(File dir, long remainingBytes) throws IOException {
        if (remainingBytes <= 0) return;
        long available = usable(dir);
        if (available < 0) return; // probe unavailable: do not fail writes on an unknown reading
        long margin = marginFor(remainingBytes);
        if (available < remainingBytes + margin)
            throw new RangeFile.LowSpaceException(remainingBytes, Math.max(0L, available - margin));
    }
}
