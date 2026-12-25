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

    @Override public boolean markerExists(Publication p) throws IOException {
        try (Cursor c = resolver.query(MediaStore.setIncludePending(DOWNLOADS),
                new String[]{MediaColumns._ID}, MediaColumns.DISPLAY_NAME + " LIKE ?",
                new String[]{"link-" + p.token + "%"}, null)) {
            return c != null && c.moveToFirst();
        }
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

    @Override public Publication.Row inspect(Publication p) throws IOException {
        String[] keys = {MediaColumns.OWNER_PACKAGE_NAME, MediaColumns.RELATIVE_PATH, MediaColumns.DISPLAY_NAME, MediaColumns.IS_PENDING};
        try (Cursor c = resolver.query(MediaStore.setIncludePending(target(p.uri)), keys, null, null, null)) {
            Publication.require(c != null && c.moveToFirst() && c.getCount() == 1);
            String own = c.getString(0);
            if (own != null && !owner.equals(own)) return null;
            boolean pending = c.getInt(3) == 1;
            boolean ownDir = DIR.equals(c.getString(1));
            if (!ownDir) return null;
            return new Publication.Row(pending, c.getString(2));
        }
    }

    @Override public void cancelPending(Publication p) throws IOException {
        resolver.delete(target(p.uri), MediaColumns.IS_PENDING + "=1", null);
    }

    private boolean nameTaken(String candidate) throws IOException {
        File dir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
        if (new File(new File(dir, "LumaFiles"), candidate).exists()) return true;
        try (Cursor c = resolver.query(MediaStore.setIncludePending(DOWNLOADS),
                new String[]{MediaColumns._ID}, MediaColumns.DISPLAY_NAME + "=?", new String[]{candidate}, null)) {
            return c != null && c.getCount() > 0;
        }
    }

    @Override public void publish(Publication p) throws IOException {
        for (int attempt = 0; attempt < 32; attempt++) {
            String candidate = p.candidate(attempt);
            if (nameTaken(candidate)) continue;
            ContentValues values = new ContentValues();
            values.put(MediaColumns.DISPLAY_NAME, candidate);
            values.put(MediaColumns.IS_PENDING, 0);
            try {
                int n = resolver.update(target(p.uri), values, MediaColumns.IS_PENDING + "=1", null);
                if (n == 1) return;
            } catch (RuntimeException e) {
                throw new Publication.RenameConflict(e);
            }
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
        for (String f : new String[]{"primary", "primary.gen-meta"}) {
            new File(folder, f).delete();
        }
    }

    String publishedUri() { return prefs.getString("pub." + id + ".uri", null); }
    String publishedName() { return prefs.getString("pub." + id + ".name", null); }
}
