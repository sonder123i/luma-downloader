package app.link.mobile;

import java.io.*;
import java.util.*;

/**
 * Pure-JVM candidate URL ordering and node-failure classification for CDN failover.
 * Never retries pause/cancel, disk-full, or non-HTTP security/policy rejections.
 */
final class MediaFailover {
    static final int DEFAULT_MAX_CANDIDATES = 3;

    private MediaFailover() {}

    static List<String> candidates(String primary, String[] backups, int maxCandidates) {
        LinkedHashSet<String> seen = new LinkedHashSet<>();
        if (primary != null) seen.add(primary);
        if (backups != null) for (String b : backups) if (b != null && !b.isEmpty()) seen.add(b);
        List<String> out = new ArrayList<>();
        int cap = maxCandidates < 1 ? 1 : maxCandidates;
        for (String u : seen) {
            if (!u.startsWith("https://")) continue;
            out.add(u);
            if (out.size() >= cap) break;
        }
        return out;
    }

    static boolean retryableNodeError(IOException e) {
        if (e == null || e instanceof InterruptedIOException || RangeFile.isLowSpace(e)) return false;
        if (e instanceof RangeFile.HttpStatusException) {
            int code = ((RangeFile.HttpStatusException) e).status;
            return code == 403 || code == 404 || code == 410 || code == 408 || code == 429
                    || (code >= 500 && code <= 599);
        }
        // Plain EOF / socket IO failures may be specific to one PCDN node; policy Invalid is not.
        return !(e instanceof RangeFile.Invalid);
    }
}
