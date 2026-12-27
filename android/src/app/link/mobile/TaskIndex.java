package app.link.mobile;

import java.util.*;

/**
 * Which keys the persistent task index keeps per task. One list, so discard, completion
 * and record removal cannot drift apart, and so the ciphertext boundary can be checked
 * without a device. Signed links are never among these keys: only the sealed blob is.
 */
final class TaskIndex {
    /** Keys cleared when a task is removed, together with the task state itself. */
    static final List<String> REMOVED=Collections.unmodifiableList(Arrays.asList(
        ".name",".time",".file",".doc",".sealed",".pan",".wifi",".receipt",".plan",".generation",".paused",".attachmentFailure"));
    /**
     * Keys a finished task must drop: the sealed link and restart-only metadata. The Wi-Fi and pan flags stay
     * because the completed card still shows its source, and neither holds a link or token.
     */
    static final List<String> FINISHED=Collections.unmodifiableList(Arrays.asList(
        ".sealed",".plan",".generation",".paused",".attachmentFailure"));

    static Set<String> remove(String id) {
        Set<String> keys=new LinkedHashSet<>();
        keys.add(id);
        for(String suffix:REMOVED)keys.add(id+suffix);
        return keys;
    }
    static Set<String> finished(String id) {
        Set<String> keys=new LinkedHashSet<>();
        for(String suffix:FINISHED)keys.add(id+suffix);
        return keys;
    }
}