package app.link.mobile;

import android.content.*;
import android.database.Cursor;
import android.net.Uri;
import android.os.Environment;
import android.provider.MediaStore;
import android.provider.MediaStore.MediaColumns;
import android.webkit.MimeTypeMap;
import java.io.*;
import java.nio.file.Files;
import java.util.*;

/**
 * Publication.Store for general downloaded files. Publishes into Download/LumaFiles/
 * with durable journal recovery, IS_PENDING lifecycle, non-overwrite rename and
 * a private SharedPreferences index separate from video/comic tasks.
 */
final class GeneralStore implements Publication.Store {
    static final String DIR = Environment.DIRECTORY_DOWNLOADS + "/LumaFiles/";
    private static final Uri DOWNLOADS = MediaStore.Downloads.EXTERNAL_CONTENT_URI;
    private final ContentResolver resolver;
    private final SharedPreferences prefs;
    private final String owner, id;
    final File folder;

    GeneralStore(Context context, String id) {
        resolver = context.getContentResolver();
        owner = context.getPackageName();
        prefs = context.getSharedPreferences(GeneralDownloadManager.PREFS, Context.MODE_PRIVATE);
        this.id = id;
        folder = new File(context.getFilesDir(), "general-transfers/" + id);
        folder.mkdirs();
    }

    private static Uri target(String raw) throws IOException {
        Uri uri = Uri.parse(raw);
        long row = ContentUris.parseId(uri);
        Uri primary = MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY);
        Publication.require(row > 0 && (ContentUris.withAppendedId(DOWNLOADS, row).equals(uri)
                || ContentUris.withAppendedId(primary, row).equals(uri)));
        return uri;
    }

    static String mimeFor(String name) {
        String ext = MimeTypeMap.getFileExtensionFromUrl(name);
        String mime = ext == null || ext.isEmpty() ? null : MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext.toLowerCase(Locale.ROOT));
        return mime == null ? "application/octet-stream" : mime;
    }

    private static final String MARKER_WHERE = MediaColumns.DISPLAY_NAME + " LIKE ? AND "
            + MediaColumns.RELATIVE_PATH + "=? AND " + MediaColumns.IS_PENDING + "=1 AND ("
            + MediaColumns.OWNER_PACKAGE_NAME + "=? OR " + MediaColumns.OWNER_PACKAGE_NAME + " IS NULL)";

    private String[] markerArgs(Publication p) { return new String[]{"link-" + p.token + "%", DIR, owner}; }

    @Override public boolean markerExists(Publication p) throws IOException {
        try (Cursor c = resolver.query(MediaStore.setIncludePending(DOWNLOADS),
                new String[]{MediaColumns._ID}, MARKER_WHERE, markerArgs(p), null)) {
            Publication.require(c != null);
            return c.moveToFirst();
        }
    }

    @Override public void discardMarkers(Publication p) throws IOException {
        resolver.delete(DOWNLOADS, MARKER_WHERE, markerArgs(p));
    }

    @Override public String insert(Publication p) throws IOException {
        folder.mkdirs();
        ContentValues values = new ContentValues();
        values.put(MediaColumns.DISPLAY_NAME, p.marker());
        values.put(MediaColumns.RELATIVE_PATH, DIR);
        values.put(MediaColumns.MIME_TYPE, mimeFor(p.name));
        values.put(MediaColumns.IS_PENDING, 1);
        Uri uri = resolver.insert(DOWNLOADS, values);
        Publication.require(uri != null);
        return uri.toString();
    }

    @Override public OutputStream output(String uri) throws IOException { return resolver.openOutputStream(target(uri)); }
    @Override public InputStream input(String uri) throws IOException { return resolver.openInputStream(target(uri)); }

    static boolean rowMatches(String ownPackage, String expectedPackage, String relativePath, String expectedDir,
                              String displayName, int isPending, Publication p) {
        return Publication.matchesRow(ownPackage, expectedPackage, relativePath, expectedDir, displayName, isPending, p);
    }

    @Override public Publication.Row inspect(Publication p) throws IOException {
        String[] keys = {MediaColumns.OWNER_PACKAGE_NAME, MediaColumns.RELATIVE_PATH, MediaColumns.DISPLAY_NAME, MediaColumns.IS_PENDING};
        try (Cursor c = resolver.query(MediaStore.setIncludePending(target(p.uri)), keys, null, null, null)) {
            Publication.require(c != null);
            if (!c.moveToFirst()) return null;
            Publication.require(c.getCount() == 1);
            String own = c.getString(0), path = c.getString(1), display = c.getString(2);
            int pending = c.isNull(3) ? -1 : c.getInt(3);
            if (!rowMatches(own, owner, path, DIR, display, pending, p)) {
                // A row that is genuinely gone is null; an existing row we cannot prove is ours is an error.
                throw new IOException("publication row ownership mismatch");
            }
            return new Publication.Row(pending == 1, display);
        }
    }

    private static final String ONLY_PENDING = MediaColumns.IS_PENDING + "=1 AND (" +
            MediaColumns.OWNER_PACKAGE_NAME + "=? OR " + MediaColumns.OWNER_PACKAGE_NAME + " IS NULL) AND " +
            MediaColumns.DISPLAY_NAME + "=? AND " + MediaColumns.RELATIVE_PATH + "=?";

    @Override public void cancelPending(Publication p) throws IOException {
        resolver.delete(target(p.uri), ONLY_PENDING, new String[]{owner, p.marker(), DIR});
        try (Cursor c = resolver.query(MediaStore.setIncludePending(target(p.uri)),
                new String[]{MediaColumns.IS_PENDING}, null, null, null)) {
            Publication.require(c != null && !c.moveToFirst());
        }
    }

    private boolean nameTaken(String candidate) throws IOException {
        File dir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
        if (new File(new File(dir, "LumaFiles"), candidate).exists()) return true;
        try (Cursor c = resolver.query(MediaStore.setIncludePending(DOWNLOADS),
                new String[]{MediaColumns._ID}, MediaColumns.DISPLAY_NAME + "=? AND " + MediaColumns.RELATIVE_PATH + "=?",
                new String[]{candidate, DIR}, null)) {
            return c != null && c.getCount() > 0;
        }
    }

    @Override public void publish(Publication p) throws IOException {
        for (int attempt = 0; attempt < 32; attempt++) {
            String candidate = p.candidate(attempt);
            if (nameTaken(candidate)) continue;
            ContentValues values = new ContentValues();
            values.put(MediaColumns.DISPLAY_NAME, candidate);
            values.put(MediaColumns.MIME_TYPE, mimeFor(p.name));
            values.put(MediaColumns.IS_PENDING, 0);
            try {
                if (resolver.update(target(p.uri), values, ONLY_PENDING,
                        new String[]{owner, p.marker(), DIR}) == 1) return;
            } catch (RuntimeException e) {
                throw new Publication.RenameConflict(e);
            }
            throw new IOException("publish update count 0");
        }
        throw new IOException("general publish rename exhausted");
    }

    @Override public boolean index(String uri, String displayName) {
        SharedPreferences.Editor ed = prefs.edit();
        ed.putString("pub." + id + ".uri", uri)
                .putString("pub." + id + ".name", displayName)
                .putString("pub." + id + ".mime", mimeFor(displayName))
                .putString("pub." + id + ".ts", String.valueOf(System.currentTimeMillis()));
        return ed.commit();
    }

    @Override public void clean() throws IOException {
        // Remove any timestamped saveMeta temp leftovers (primary.gen-meta.<nano>.tmp) so folder.delete() succeeds.
        File[] leftovers = folder.listFiles();
        if (leftovers != null) for (File lf : leftovers) {
            String n = lf.getName();
            if (n.startsWith("primary.gen-meta.") && n.endsWith(".tmp")) Files.deleteIfExists(lf.toPath());
        }
        for (String f : new String[]{"primary", "joined.mp4"}) {
            Files.deleteIfExists(new File(folder, f).toPath());
            Files.deleteIfExists(new File(folder, f + ".gen-meta").toPath());
            Files.deleteIfExists(new File(folder, f + ".gen-meta.tmp").toPath());
            Files.deleteIfExists(new File(folder, f + ".checkpoint").toPath());
            Files.deleteIfExists(new File(folder, f + ".checkpoint.tmp").toPath());
            SegmentedRangeDownloader.clearSegmentMeta(new File(folder, f));
        }
    }

    String findLegacyProduct(String name, long bytes) {
        if (name == null || name.isEmpty() || bytes <= 0) return null;
        String where = MediaColumns.OWNER_PACKAGE_NAME + "=? AND " + MediaColumns.RELATIVE_PATH
                + "=? AND " + MediaColumns.DISPLAY_NAME + "=? AND " + MediaColumns.SIZE
                + "=? AND " + MediaColumns.IS_PENDING + "=0";
        try (Cursor c = resolver.query(DOWNLOADS, new String[]{MediaColumns._ID}, where,
                new String[]{owner, DIR, name, Long.toString(bytes)}, null)) {
            if (c == null || c.getCount() != 1 || !c.moveToFirst()) return null;
            return ContentUris.withAppendedId(DOWNLOADS, c.getLong(0)).toString();
        } catch (RuntimeException unavailable) {
            return null;
        }
    }

    String publishedUri() { return prefs.getString("pub." + id + ".uri", null); }
    String publishedName() { return prefs.getString("pub." + id + ".name", null); }
}
