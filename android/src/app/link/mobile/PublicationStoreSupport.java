package app.link.mobile;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.Map;

/**
 * Shared receipt & MediaStore adapter contract for MediaPublication, GeneralStore,
 * and ComicStore (A04). Pure Java with zero Android SDK dependencies so all three
 * real production adapters can be exercised in offline JVM recovery tests.
 */
final class PublicationStoreSupport {
    static final String MEDIA_PREFS = "linkTransfers";
    static final String GENERAL_PREFS = "linkGeneralPrefs";
    static final String COMIC_PREFS = "linkComicPrefs";

    private PublicationStoreSupport() {}

    /**
     * Distinguishes durable publication receipt state from temporary provider outages
     * and user-initiated file deletion/moves after publication.
     */
    enum ReceiptStatus {
        /** No publication receipt has been committed for this task. */
        UNPUBLISHED,
        /** Receipt committed and the published MediaStore row is present and non-pending. */
        PRESENT,
        /** Receipt committed, but the user moved or deleted the published row (row genuinely absent). */
        MISSING_AFTER_PUBLISH,
        /** Provider temporarily unavailable, permission error, or row still pending/uncertain. */
        UNAVAILABLE
    }

    /**
     * Minimal storage/provider backend used by package-private adapter constructors
     * for realistic offline adapter testing; Android constructors use ContentResolver
     * and SharedPreferences directly.
     */
    interface Backend {
        boolean markerExists(Publication p) throws IOException;
        void discardMarkers(Publication p) throws IOException;
        String insert(Publication p) throws IOException;
        OutputStream output(String uri) throws IOException;
        InputStream input(String uri) throws IOException;
        Publication.Row inspect(Publication p) throws IOException;
        default Publication.Row identity(Publication p) throws IOException { return inspect(p); }
        void cancelPending(Publication p) throws IOException;
        void publish(Publication p) throws IOException;
        ReceiptStatus queryPublishedStatus(String uri);
        String getString(String key);
        boolean commitStrings(Map<String, String> puts, Iterable<String> removes);
    }

    /**
     * Shared guard preventing a committed publication receipt from being overwritten
     * by a different URI, while keeping repeat commits of the same URI idempotent.
     */
    static boolean canCommitReceipt(String previousUri, String newUri) {
        if (newUri == null || newUri.isEmpty()) {
            return false;
        }
        return previousUri == null || previousUri.isEmpty() || previousUri.equals(newUri);
    }
}
