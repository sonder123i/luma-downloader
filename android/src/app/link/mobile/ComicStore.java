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
    static final String DIR = Environment.DIRECTORY_DOWNLOADS + "/LumaComics/";
    private static final Uri DOWNLOADS = MediaStore.Downloads.EXTERNAL_CONTENT_URI;
    private final ContentResolver resolver;
    private final SharedPreferences prefs;
    private final String owner, id;
    final File folder;

    ComicStore(Context context, String id) {
        resolver = context.getContentResolver();
        owner = context.getPackageName();
        prefs = context.getSharedPreferences("linkComicPrefs", Context.MODE_PRIVATE);
        this.id = id;
        folder = new File(context.getFilesDir(), "comic-transfers/" + id);
    }

    private static Uri target(String raw) throws IOException {
        Uri uri = Uri.parse(raw);
        long row = ContentUris.parseId(uri);
        Uri primary = MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY);
        Publication.require(row > 0 && (ContentUris.withAppendedId(DOWNLOADS, row).equals(uri)
                || ContentUris.withAppendedId(primary, row).equals(uri)));
        return uri;
    }

    @Override public boolean markerExists(Publication p) throws IOException {
        try (Cursor c = resolver.query(MediaStore.setIncludePending(DOWNLOADS),
                new String[]{MediaColumns._ID}, MediaColumns.DISPLAY_NAME + " LIKE ?",
                new String[]{"link-" + p.token + "%"}, null)) {
            return c != null && c.moveToFirst();
        }
    }

    @Override public String insert(Publication p) throws IOException {
        ContentValues values = new ContentValues();
        values.put(MediaColumns.DISPLAY_NAME, p.marker());
        values.put(MediaColumns.RELATIVE_PATH, DIR);
        values.put(MediaColumns.MIME_TYPE, mimeFor(p.name));
        values.put(MediaColumns.IS_PENDING, 1);
        Uri uri = resolver.insert(DOWNLOADS, values);
        Publication.require(uri != null);
        return uri.toString();
    }

    static String mimeFor(String name) {
        if (name.toLowerCase(Locale.ROOT).endsWith(".cbz")) return "application/vnd.comicbook+zip";
        if (name.toLowerCase(Locale.ROOT).endsWith(".epub")) return "application/epub+zip";
        return "application/octet-stream";
    }

    @Override public OutputStream output(String uri) throws IOException {
        return resolver.openOutputStream(target(uri));
    }

    @Override public InputStream input(String uri) throws IOException {
        return resolver.openInputStream(target(uri));
    }

    @Override public Publication.Row inspect(Publication p) throws IOException {
        String[] keys = {MediaColumns.OWNER_PACKAGE_NAME, MediaColumns.RELATIVE_PATH,
                MediaColumns.DISPLAY_NAME, MediaColumns.IS_PENDING};
        try (Cursor c = resolver.query(MediaStore.setIncludePending(target(p.uri)), keys, null, null, null)) {
            Publication.require(c != null && c.moveToFirst() && c.getCount() == 1);
            String disp = c.getString(2);
            boolean pending = c.getInt(3) == 1;
            boolean ownDir = DIR.equals(c.getString(1));
            if (!ownDir) return null;
            return new Publication.Row(pending, disp);
        }
    }

    @Override public void cancelPending(Publication p) throws IOException {
        resolver.delete(target(p.uri), MediaColumns.IS_PENDING + "=1", null);
    }

    private boolean nameTaken(String candidate) throws IOException {
        File dir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
        if (new File(new File(dir, "LumaComics"), candidate).exists()) return true;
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
        throw new IOException("comic publish rename exhausted");
    }

    @Override public boolean index(String uri, String displayName) {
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
        for (File f : folder.listFiles() == null ? new File[0] : folder.listFiles()) {
            if (f.getName().endsWith(".tmp") || f.getName().endsWith(".epub") || f.getName().endsWith(".cbz")) {
                if (!Publication.journal(folder).exists()) f.delete();
            }
        }
    }

    String publishedUri() { return prefs.getString(id + ".file", null); }
    String publishedName() { return prefs.getString(id + ".name", null); }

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
        out.sort((a, b) -> Long.compare(Long.parseLong(b[2]), Long.parseLong(a[2])));
        return out;
    }
}
