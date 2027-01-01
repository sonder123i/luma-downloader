package app.link.mobile;

import android.content.*;
import android.database.Cursor;
import android.net.Uri;
import android.os.Environment;
import android.provider.MediaStore;
import android.provider.MediaStore.MediaColumns;
import android.webkit.MimeTypeMap;
import java.io.*;
import java.util.*;

/**
 * Publication.Store for comic books. Uses Download/LumaComics/ and an isolated
 * SharedPreferences namespace ("linkComicPrefs") so comic products never mix
 * with video/transfer TaskIndex rows or TransferService cards.
 */
final class ComicStore implements Publication.Store {
    static final String DIR = "Download/LumaComics/";
    private static Uri downloadsUri() { return MediaStore.Downloads.EXTERNAL_CONTENT_URI; }
    private final ContentResolver resolver;
    private final SharedPreferences prefs;
    private final PublicationStoreSupport.Backend backend;
    private final String owner, id;
    final File folder;

    ComicStore(Context context, String id) {
        resolver = context.getContentResolver();
        owner = context.getPackageName();
        prefs = context.getSharedPreferences("linkComicPrefs", Context.MODE_PRIVATE);
        backend = null;
        this.id = id;
        folder = new File(context.getFilesDir(), "comic-transfers/" + id);
    }

    ComicStore(File folder, String id, String owner, PublicationStoreSupport.Backend backend) {
        this.resolver = null;
        this.prefs = null;
        this.backend = backend;
        this.owner = owner;
        this.id = id;
        this.folder = folder;
    }

    // These receipts are commit barriers. The caller must distinguish a durable write
    // from a failed commit before deleting the archive or marking the import complete.
    static synchronized boolean commitReceipts(SharedPreferences store, java.util.Map<String,String> rows) {
        java.util.Set<String> keys = new java.util.HashSet<>(
                store.getStringSet("receiptKeys", java.util.Collections.emptySet()));
        SharedPreferences.Editor edit = store.edit();
        for (java.util.Map.Entry<String,String> row : rows.entrySet()) {
            keys.add(row.getKey());
            edit.putString("receipt:" + row.getKey(), row.getValue());
        }
        return edit.putStringSet("receiptKeys", keys).commit();
    }

    static boolean commitImported(SharedPreferences store, java.util.Set<String> tokens) {
        return store.edit().putStringSet("importedComicTokens", new java.util.HashSet<>(tokens)).commit();
    }

    private static Uri target(String raw) throws IOException {
        Uri uri = Uri.parse(raw);
        long row = ContentUris.parseId(uri);
        Uri downloads = downloadsUri();
        Uri primary = MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY);
        Publication.require(row > 0 && (ContentUris.withAppendedId(downloads, row).equals(uri)
                || ContentUris.withAppendedId(primary, row).equals(uri)));
        return uri;
    }

    private static final String MARKER_WHERE = MediaColumns.DISPLAY_NAME + " LIKE ? AND "
            + MediaColumns.RELATIVE_PATH + "=? AND " + MediaColumns.IS_PENDING + "=1 AND ("
            + MediaColumns.OWNER_PACKAGE_NAME + "=? OR " + MediaColumns.OWNER_PACKAGE_NAME + " IS NULL)";
    private static final String ONLY_PENDING = MediaColumns.IS_PENDING + "=1 AND ("
            + MediaColumns.OWNER_PACKAGE_NAME + "=? OR " + MediaColumns.OWNER_PACKAGE_NAME + " IS NULL) AND "
            + MediaColumns.DISPLAY_NAME + "=? AND " + MediaColumns.RELATIVE_PATH + "=?";
    private String[] markerArgs(Publication p) { return new String[]{"link-" + p.token + "%", DIR, owner}; }
    private String[] expectedArgs(Publication p) { return new String[]{owner, p.marker(), DIR}; }

    @Override public boolean markerExists(Publication p) throws IOException {
        if (backend != null) return backend.markerExists(p);
        try (Cursor c = resolver.query(MediaStore.setIncludePending(downloadsUri()),
                new String[]{MediaColumns._ID}, MARKER_WHERE, markerArgs(p), null)) {
            Publication.require(c != null);
            return c.moveToFirst();
        }
    }

    @Override public void discardMarkers(Publication p) throws IOException {
        if (backend != null) { backend.discardMarkers(p); return; }
        resolver.delete(downloadsUri(), MARKER_WHERE, markerArgs(p));
    }

    @Override public String insert(Publication p) throws IOException {
        if (backend != null) return backend.insert(p);
        ContentValues values = new ContentValues();
        values.put(MediaColumns.DISPLAY_NAME, p.marker());
        values.put(MediaColumns.RELATIVE_PATH, DIR);
        values.put(MediaColumns.MIME_TYPE, mimeFor(p.name));
        values.put(MediaColumns.IS_PENDING, 1);
        Uri uri = resolver.insert(downloadsUri(), values);
        Publication.require(uri != null);
        return target(uri.toString()).toString();
    }

    static String mimeFor(String name) {
        if (name.toLowerCase(Locale.ROOT).endsWith(".cbz")) return "application/vnd.comicbook+zip";
        if (name.toLowerCase(Locale.ROOT).endsWith(".epub")) return "application/epub+zip";
        return "application/octet-stream";
    }

    @Override public OutputStream output(String uri) throws IOException {
        if (backend != null) return backend.output(uri);
        return resolver.openOutputStream(target(uri));
    }

    @Override public InputStream input(String uri) throws IOException {
        if (backend != null) return backend.input(uri);
        return resolver.openInputStream(target(uri));
    }

    @Override public Publication.Row inspect(Publication p) throws IOException {
        if (backend != null) return backend.inspect(p);
        String[] keys = {MediaColumns.OWNER_PACKAGE_NAME, MediaColumns.RELATIVE_PATH,
                MediaColumns.DISPLAY_NAME, MediaColumns.IS_PENDING};
        try (Cursor c = resolver.query(MediaStore.setIncludePending(target(p.uri)), keys, null, null, null)) {
            Publication.require(c != null);
            if (!c.moveToFirst()) return null; // Store contract: absent row returns null, never throws
            Publication.require(c.getCount() == 1);
            String own = c.getString(0), path = c.getString(1), disp = c.getString(2);
            int pending = c.isNull(3) ? -1 : c.getInt(3);
            if (!Publication.matchesRow(own, owner, path, DIR, disp, pending, p)) {
                throw new IOException("comic publication row ownership mismatch");
            }
            return new Publication.Row(pending == 1, disp);
        }
    }

    @Override public Publication.Row identity(Publication p) throws IOException {
        if (backend != null) return backend.identity(p);
        return inspect(p);
    }

    @Override public void cancelPending(Publication p) throws IOException {
        if (backend != null) { backend.cancelPending(p); return; }
        resolver.delete(target(p.uri), ONLY_PENDING, expectedArgs(p));
        try (Cursor c = resolver.query(MediaStore.setIncludePending(target(p.uri)),
                new String[]{MediaColumns.IS_PENDING}, null, null, null)) {
            Publication.require(c != null && !c.moveToFirst());
        }
    }

    private boolean nameTaken(String candidate) throws IOException {
        File dir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
        if (new File(new File(dir, "LumaComics"), candidate).exists()) return true;
        try (Cursor c = resolver.query(MediaStore.setIncludePending(downloadsUri()),
                new String[]{MediaColumns._ID}, MediaColumns.DISPLAY_NAME + "=? AND " + MediaColumns.RELATIVE_PATH + "=?",
                new String[]{candidate, DIR}, null)) {
            Publication.require(c != null);
            return c.getCount() > 0;
        }
    }

    @Override public void publish(Publication p) throws IOException {
        if (backend != null) { backend.publish(p); return; }
        for (int attempt = 0; attempt < 32; attempt++) {
            String candidate = p.candidate(attempt);
            if (nameTaken(candidate)) continue;
            ContentValues values = new ContentValues();
            values.put(MediaColumns.DISPLAY_NAME, candidate);
            values.put(MediaColumns.IS_PENDING, 0);
            try {
                int n = resolver.update(target(p.uri), values, ONLY_PENDING, expectedArgs(p));
                if (n == 1) return;
            } catch (RuntimeException e) {
                throw new Publication.RenameConflict(e);
            }
            throw new IOException("comic publish update count 0");
        }
        throw new IOException("comic publish rename exhausted");
    }

    @Override public String indexedUri() {
        return backend != null ? backend.getString(id + ".file") : prefs.getString(id + ".file", null);
    }

    @Override public String indexedName() {
        return backend != null ? backend.getString(id + ".name") : prefs.getString(id + ".name", null);
    }

    @Override public boolean index(String uri, String displayName) {
        String previous = indexedUri();
        if (!PublicationStoreSupport.canCommitReceipt(previous, uri)) return false;
        if (backend != null) {
            Map<String, String> puts = new LinkedHashMap<>();
            puts.put(id + ".file", uri);
            puts.put(id + ".name", displayName);
            puts.put(id + ".mime", mimeFor(displayName));
            puts.put(id + ".ts", String.valueOf(System.currentTimeMillis()));
            return backend.commitStrings(puts, Arrays.asList(
                    id + ".sealed", id + ".plan", id + ".generation", id + ".paused"));
        }
        SharedPreferences.Editor ed = prefs.edit();
        for (String suffix : new String[]{".sealed", ".plan", ".generation", ".paused"}) ed.remove(id + suffix);
        return ed.putString(id + ".file", uri)
                .putString(id + ".name", displayName)
                .putString(id + ".mime", mimeFor(displayName))
                .putString(id + ".ts", String.valueOf(System.currentTimeMillis()))
                .commit();
    }

    @Override public void clean() throws IOException {
        for (String f : new String[]{"primary", "audio", "joined.mp4"}) {
            new File(folder, f).delete();
        }
    }

    Publication.State reconcile() {
        Publication.State result = Publication.recover(folder, this);
        if (result != Publication.State.FREE) return result;
        return indexedUri() != null ? Publication.State.SAVED : Publication.State.FREE;
    }

    PublicationStoreSupport.ReceiptStatus receiptStatus() {
        String uri = indexedUri();
        if (uri == null || uri.isEmpty()) return PublicationStoreSupport.ReceiptStatus.UNPUBLISHED;
        if (backend != null) return backend.queryPublishedStatus(uri);
        try (Cursor c = resolver.query(MediaStore.setIncludePending(target(uri)),
                new String[]{MediaColumns.IS_PENDING}, null, null, null)) {
            if (c == null) return PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
            if (!c.moveToFirst()) return PublicationStoreSupport.ReceiptStatus.MISSING_AFTER_PUBLISH;
            if (c.getColumnCount() != 1 || c.isNull(0) || c.getInt(0) != 0)
                return PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
            return PublicationStoreSupport.ReceiptStatus.PRESENT;
        } catch (IOException | RuntimeException unavailable) {
            return PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
        }
    }

    /**
     * Checks whether a published comic URI or absolute local path still exists on mounted storage.
     * Never deletes files and never treats permission/provider errors as missing: only returns
     * {@link PublicationStoreSupport.ReceiptStatus#MISSING_AFTER_PUBLISH} when the MediaStore row
     * is confirmed absent, opening the MediaStore descriptor throws {@link FileNotFoundException},
     * or a local file path does not exist without a security error.
     */
    static PublicationStoreSupport.ReceiptStatus publishedStatus(Context context, String rawUri) {
        if (rawUri == null || rawUri.trim().isEmpty()) {
            return PublicationStoreSupport.ReceiptStatus.UNPUBLISHED;
        }
        String trimmed = rawUri.trim();
        Uri parsed;
        try {
            parsed = Uri.parse(trimmed);
        } catch (RuntimeException ignored) {
            return PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
        }
        String scheme = parsed.getScheme();
        if ((scheme == null && trimmed.startsWith("/")) || "file".equalsIgnoreCase(scheme)) {
            if (!isExternalStorageReadable()) {
                return PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
            }
            String path = "file".equalsIgnoreCase(scheme) ? parsed.getPath() : trimmed;
            if (path == null || path.isEmpty()) {
                return PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
            }
            try {
                File f = new File(path);
                if (f.exists()) {
                    return f.isFile()
                            ? PublicationStoreSupport.ReceiptStatus.PRESENT
                            : PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
                }
                return PublicationStoreSupport.ReceiptStatus.MISSING_AFTER_PUBLISH;
            } catch (SecurityException ignored) {
                return PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
            }
        }
        if (!"content".equalsIgnoreCase(scheme) || !isExternalStorageReadable()) {
            return PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
        }
        final Uri mediaUri;
        try {
            mediaUri = target(trimmed);
        } catch (IOException | RuntimeException ignored) {
            return PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
        }
        ContentResolver resolver = context.getContentResolver();
        try (Cursor c = resolver.query(MediaStore.setIncludePending(mediaUri),
                new String[]{MediaColumns.IS_PENDING}, null, null, null)) {
            if (c == null) return PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
            if (!c.moveToFirst()) return PublicationStoreSupport.ReceiptStatus.MISSING_AFTER_PUBLISH;
            if (c.getColumnCount() != 1 || c.isNull(0) || c.getInt(0) != 0) {
                return PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
            }
        } catch (SecurityException | IllegalArgumentException | IllegalStateException ignored) {
            return PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
        } catch (RuntimeException ignored) {
            return PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
        }
        try (android.os.ParcelFileDescriptor fd = resolver.openFileDescriptor(mediaUri, "r")) {
            return fd != null
                    ? PublicationStoreSupport.ReceiptStatus.PRESENT
                    : PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
        } catch (FileNotFoundException missing) {
            return PublicationStoreSupport.ReceiptStatus.MISSING_AFTER_PUBLISH;
        } catch (SecurityException | IllegalArgumentException | IllegalStateException ignored) {
            return PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
        } catch (IOException | RuntimeException ignored) {
            return PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
        }
    }

    private static boolean isExternalStorageReadable() {
        try {
            String state = Environment.getExternalStorageState();
            return Environment.MEDIA_MOUNTED.equals(state)
                    || Environment.MEDIA_MOUNTED_READ_ONLY.equals(state);
        } catch (RuntimeException ignored) {
            return false;
        }
    }

    private static long parseTimestamp(String raw) {
        if (raw == null || raw.trim().isEmpty()) return 0L;
        try {
            long value = Long.parseLong(raw.trim());
            return value > 0L ? value : 0L;
        } catch (NumberFormatException ignored) {
            return 0L;
        }
    }

    String publishedUri() { return indexedUri(); }
    String publishedName() { return indexedName(); }

    /** All indexed comic products for history/library view. */
    static List<String[]> allPublished(Context context) {
        SharedPreferences prefs = context.getSharedPreferences("linkComicPrefs", Context.MODE_PRIVATE);
        Map<String, Map<String, String>> byId = new TreeMap<>(Collections.reverseOrder());
        for (Map.Entry<String, ?> e : prefs.getAll().entrySet()) {
            String k = e.getKey();
            if (k.endsWith(".file")) {
                String id = k.substring(0, k.length() - 5);
                Map<String, String> row = byId.computeIfAbsent(id, x -> new TreeMap<>());
                row.put("uri", String.valueOf(e.getValue()));
                row.put("name", prefs.getString(id + ".name", "未命名"));
                row.put("ts", prefs.getString(id + ".ts", "0"));
            }
        }
        List<String[]> out = new ArrayList<>();
        for (Map<String, String> row : byId.values()) {
            out.add(new String[]{row.get("uri"), row.get("name"), row.get("ts")});
        }
        out.sort((a, b) -> Long.compare(parseTimestamp(b[2]), parseTimestamp(a[2])));
        return out;
    }
}
