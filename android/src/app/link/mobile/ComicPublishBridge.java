package app.link.mobile;

import android.content.*;
import android.database.Cursor;
import android.net.Uri;
import android.provider.DocumentsContract;
import java.io.*;
import java.nio.file.*;
import java.util.*;

/**
 * Bridges SAF user-picked directories and staged comic archives to the durable
 * Publication state machine + MediaStore (Download/LumaComics/).
 */
final class ComicPublishBridge {
    private ComicPublishBridge() {}

    static final class ImportedBook {
        final ComicPlan.Work work;
        final int ignoredFiles;
        ImportedBook(ComicPlan.Work work, int ignoredFiles) {
            this.work = work; this.ignoredFiles = ignoredFiles;
        }
    }

    /** Reconcile interrupted publication journals on process start. Never touches foreign rows. */
    static synchronized void reconcilePending(Context context) {
        File root = new File(context.getFilesDir(), "comic-transfers");
        File[] dirs = root.listFiles(File::isDirectory);
        if (dirs == null) return;
        for (File d : dirs) {
            if (!Publication.journal(d).isFile()) continue;
            try {
                ComicStore store = new ComicStore(context, d.getName());
                Publication.recover(d, store);
            } catch (RuntimeException ignored) {
                // Left in CHECK state; user can inspect; never deletes published files.
            }
        }
    }

    /**
     * Copy an explicitly user-picked SAF tree into private cache and build a ComicPlan.Work.
     * Originals are never modified or deleted. Subdirectories become chapters.
     */
    static ImportedBook importTree(Context context, Uri treeUri, String titleOverride) throws Exception {
        File base = new File(context.getCacheDir(), "comic-local/" + UUID.randomUUID().toString());
        try {
        base.mkdirs();
        Map<ComicPlan.Document, List<ComicPlan.Document>> groups = new TreeMap<>();
        int[] ignored = {0};
        String docId = DocumentsContract.getTreeDocumentId(treeUri);
        String rootName = treeUri.getLastPathSegment();
        String rootDisplay = queryDisplayName(context, DocumentsContract.buildDocumentUriUsingTree(treeUri, docId));
        if (titleOverride != null && !titleOverride.trim().isEmpty()) rootDisplay = titleOverride.trim();

        walkTree(context, treeUri, docId, "", base, 0, groups, ignored);
        List<ComicPlan.Document> groupKeys = new ArrayList<>(groups.keySet());
        if (groupKeys.isEmpty()) throw new IOException("所选目录中没有找到 JPEG/PNG 图片");

        ComicPlan.Work w = new ComicPlan.Work();
        w.workId = "local-" + UUID.randomUUID().toString().substring(0, 12);
        w.title = rootDisplay != null && !rootDisplay.isEmpty() ? rootDisplay : (rootName != null ? rootName : "本地漫画");
        w.language = "zh";
        w.direction = "ltr";
        w.groups.add(new ComicPlan.Group("main", "本地目录"));
        for (int i = 0; i < groupKeys.size(); i++) {
            ComicPlan.Document group = groupKeys.get(i);
            String g = group.name;
            List<ComicPlan.Document> files = groups.get(group);
            Collections.sort(files);
            List<ComicPlan.Page> pages = new ArrayList<>();
            int issues = 0;
            for (ComicPlan.Document image : files) {
                File f = image.file;
                try {
                    ComicImage.Info inf = ComicImage.inspect(f, 50_000_000L);
                    int pno = pages.size() + 1;
                    pages.add(new ComicPlan.Page(String.format(Locale.ROOT, "p%04d", pno), pno,
                            f.getAbsolutePath(), inf.ext, inf.width, inf.height, inf.size, inf.sha256));
                } catch (ComicImage.BadImage bad) {
                    issues++;
                }
            }
            String label = g.isEmpty() ? w.title : g;
            w.chapters.add(new ComicPlan.Chapter(String.format(Locale.ROOT, "c%04d", i + 1),
                    "main", label, i + 1, pages, issues));
        }
        for (ComicPlan.Chapter ch : w.chapters) {
            if (!ch.pages.isEmpty()) { w.coverUrl = ch.pages.get(0).filePath; break; }
        }
        return new ImportedBook(w, ignored[0]);
        } catch (Exception failure) {
            deleteOwnCacheDir(base);
            throw failure;
        } catch (Error failure) {
            deleteOwnCacheDir(base);
            throw failure;
        }
    }

    private static void deleteOwnCacheDir(File dir) {
        if (dir == null || !dir.exists()) return;
        File[] children = dir.listFiles();
        if (children != null) {
            for (File child : children) {
                if (child.isDirectory()) deleteOwnCacheDir(child);
                else if (child.exists()) child.delete();
            }
        }
        dir.delete();
    }

    private static void walkTree(Context context, Uri treeUri, String parentDocId, String relPath, File destDir,
                                 int depth, Map<ComicPlan.Document, List<ComicPlan.Document>> groups, int[] ignored) throws Exception {
        if (depth > 4) return;
        ComicPlan.Document chapter = new ComicPlan.Document(relPath, parentDocId, destDir);
        Uri childrenUri = DocumentsContract.buildChildDocumentsUriUsingTree(treeUri, parentDocId);
        try (Cursor c = context.getContentResolver().query(childrenUri,
                new String[]{DocumentsContract.Document.COLUMN_DOCUMENT_ID,
                        DocumentsContract.Document.COLUMN_DISPLAY_NAME,
                        DocumentsContract.Document.COLUMN_MIME_TYPE,
                        DocumentsContract.Document.COLUMN_SIZE},
                null, null, DocumentsContract.Document.COLUMN_DISPLAY_NAME)) {
            if (c == null) throw new IOException("无法读取所选目录");
            while (c.moveToNext()) {
                String id = c.getString(0);
                String name = c.getString(1) == null ? "file" : c.getString(1);
                String mime = c.getString(2);
                Uri docUri = DocumentsContract.buildDocumentUriUsingTree(treeUri, id);
                if (".".equals(name) || "..".equals(name)) continue;
                if (DocumentsContract.Document.MIME_TYPE_DIR.equals(mime)) {
                    File sub = uniqueChildDir(destDir, sanitize(name));
                    sub.mkdirs();
                    String childRel = relPath.isEmpty() ? name : relPath + "/" + name;
                    walkTree(context, treeUri, id, childRel,
                            sub, depth + 1, groups, ignored);
                } else {
                    String lower = name.toLowerCase(Locale.ROOT);
                    if (lower.endsWith(".jpg") || lower.endsWith(".jpeg") || lower.endsWith(".png")) {
                        File out = File.createTempFile("page-", lower.endsWith(".png") ? ".png" : ".jpg", destDir);
                        try (InputStream in = context.getContentResolver().openInputStream(docUri);
                             FileOutputStream fos = new FileOutputStream(out)) {
                            if (in == null) throw new IOException("cannot open " + name);
                            byte[] buf = new byte[65536];
                            for (int n; (n = in.read(buf)) != -1; ) fos.write(buf, 0, n);
                        }
                        groups.computeIfAbsent(chapter, k -> new ArrayList<>()).add(new ComicPlan.Document(name, id, out));
                    } else if (!name.startsWith(".")) {
                        ignored[0]++;
                    }
                }
            }
        }
    }

    private static String sanitize(String name) {
        String s = name.replaceAll("[\\\\/:*?\"<>|]", "_");
        return (".".equals(s) || "..".equals(s)) ? "_" : s;
    }

    private static File uniqueChildDir(File parent, String safeName) {
        File base = new File(parent, safeName);
        if (!base.exists()) return base;
        for (int i = 1; i < 10000; i++) {
            File c = new File(parent, safeName + "_" + i);
            if (!c.exists()) return c;
        }
        return new File(parent, safeName + "_" + UUID.randomUUID().toString().substring(0, 8));
    }

    private static String queryDisplayName(Context context, Uri docUri) {
        try (Cursor c = context.getContentResolver().query(docUri,
                new String[]{DocumentsContract.Document.COLUMN_DISPLAY_NAME}, null, null, null)) {
            return c != null && c.moveToFirst() ? c.getString(0) : null;
        } catch (RuntimeException e) {
            return null;
        }
    }

    /**
     * Publish a verified local archive into Download/LumaComics/ via Publication.
     * Copies archive into an owned publication folder as "primary" (enables D-PUB-01 rebuild),
     * writes into a MediaStore IS_PENDING row, verifies SHA-256 after re-read, renames
     * exclusively (candidate (1)..(31) avoidance), indexes under comic prefs only.
     */
    static synchronized String[] publishArchive(Context context, String taskId, File archive,
                                                String displayName, String digest) throws IOException {
        // Stable per-output identity lets a retry find the same journal or index even after process death.
        String key = taskId + "|" + archive.getName() + "|" + digest;
        String id = UUID.nameUUIDFromBytes(key.getBytes(java.nio.charset.StandardCharsets.UTF_8))
                .toString().replace("-", "");
        ComicStore store = new ComicStore(context, id);
        File folder = store.folder;
        if (store.reconcile() == Publication.State.CHECK)
            throw new IOException("上次发布尚待核对");
        boolean alreadyIndexed = store.indexedUri() != null;
        if (!alreadyIndexed) {
            Publication.require(archive.isFile());
            if (!folder.isDirectory() && !folder.mkdirs()) throw new IOException("无法创建发布目录");
            File primary = new File(folder, "primary");
            try (FileOutputStream out = new FileOutputStream(primary)) {
                Files.copy(archive.toPath(), out);
                out.getFD().sync();
            }
            Publication.require(digest.equals(ComicPlan.sha256File(primary)));
            Publication p = new Publication(folder, displayName);
            p.create(store, out -> Files.copy(primary.toPath(), out));
        }
        // Publication.create returns a display name. Only the committed index supplies the URI.
        String uri = store.indexedUri();
        String name = store.indexedName();
        Publication.require(uri != null && name != null);
        if (alreadyIndexed) {
            PublicationStoreSupport.ReceiptStatus st = store.receiptStatus();
            if (st == PublicationStoreSupport.ReceiptStatus.MISSING_AFTER_PUBLISH) {
                throw new IOException("成品已发布，但文件已被移动或删除");
            }
            if (st == PublicationStoreSupport.ReceiptStatus.UNAVAILABLE) {
                throw new IOException("存储提供方暂时不可用，请稍后重试");
            }
        }
        try (InputStream in = store.input(uri)) {
            Publication.require(digest.equals(ComicPlan.sha256Stream(in)));
        }
        return new String[]{uri, name};
    }
}
