package app.link.mobile;

import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.net.ConnectivityManager;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.MediaStore;
import android.provider.MediaStore.MediaColumns;
import android.webkit.MimeTypeMap;
import java.io.*;
import java.net.HttpURLConnection;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * Android general file download manager.
 * - Isolated SharedPreferences namespace "linkGeneralPrefs" (never touches video TaskIndex).
 * - Uses MediaPublication/Publication for crash-safe MediaStore publish (no overwrite).
 * - Single-owner executor with priority queue, max concurrent budget and Wi-Fi-only gate.
 */
public final class GeneralDownloadManager {
    public static final String DIR = Environment.DIRECTORY_DOWNLOADS + "/LumaFiles/";
    public static final String PREFS = "linkGeneralPrefs";
    private static final Uri DOWNLOADS = MediaStore.Downloads.EXTERNAL_CONTENT_URI;

    public static final String ST_QUEUED = "queued";
    public static final String ST_RUNNING = "running";
    public static final String ST_PAUSED = "paused";
    public static final String ST_DONE = "completed";
    public static final String ST_FAILED = "failed";
    public static final String ST_CANCELLED = "cancelled";

    public static final class Task {
        public final String id;
        public volatile String url;
        public volatile String filename;
        public volatile String status = ST_QUEUED;
        public volatile int priority = 1;
        public volatile long size = -1, done = 0, speedBps = 0;
        public volatile String message = "", errorCode = "", sha256 = "";
        public volatile String productUri = "";
        public volatile long createdAt = System.currentTimeMillis();
        public volatile long completedAt = 0;
        public volatile long speedLimitBps = 0;
        volatile Thread worker;
        volatile GeneralFileTransfer.RateLimitControl rateControl;

        Task(String id) { this.id = id; }
        public String displayStatus() {
            switch (status) {
                case ST_QUEUED: return "等待中";
                case ST_RUNNING: return "下载中";
                case ST_PAUSED: return "已暂停";
                case ST_DONE: return "已完成";
                case ST_FAILED: return "失败";
                case ST_CANCELLED: return "已取消";
                default: return status;
            }
        }
    }

    private final Context context;
    private final SharedPreferences prefs;
    private final ExecutorService pool = Executors.newCachedThreadPool(r -> {
        Thread t = new Thread(r, "luma-general-dl"); t.setDaemon(false); return t;
    });
    private final Map<String, Task> tasks = new ConcurrentHashMap<>();
    private final Map<String, Publication> pendingPublish = new ConcurrentHashMap<>();
    private volatile boolean shutdown = false;
    private volatile int maxConcurrent = 3;
    private volatile boolean wifiOnly = false;
    private volatile long globalRateBps = 0;

    public GeneralDownloadManager(Context context) {
        this.context = context.getApplicationContext();
        this.prefs = this.context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        maxConcurrent = Math.max(1, Math.min(6, prefs.getInt("maxConcurrent", 3)));
        wifiOnly = prefs.getBoolean("wifiOnly", false);
        globalRateBps = prefs.getLong("globalRateBps", 0);
        loadTasks();
        recoverPendingPublications();
    }

    private File baseDir() { return new File(context.getFilesDir(), "general-transfers"); }

    private void loadTasks() {
        File[] dirs = baseDir().listFiles();
        if (dirs == null) return;
        for (File d : dirs) {
            File meta = new File(d, "task.properties");
            if (!meta.isFile()) continue;
            Properties p = new Properties();
            try (InputStream in = new FileInputStream(meta)) { p.load(in); } catch (IOException ignored) { continue; }
            Task t = new Task(d.getName());
            t.url = p.getProperty("url", "");
            t.filename = p.getProperty("filename", "download");
            t.status = p.getProperty("status", ST_PAUSED);
            t.priority = Integer.parseInt(p.getProperty("priority", "1"));
            t.size = Long.parseLong(p.getProperty("size", "-1"));
            t.done = Long.parseLong(p.getProperty("done", "0"));
            t.message = p.getProperty("message", "");
            t.errorCode = p.getProperty("errorCode", "");
            t.sha256 = p.getProperty("sha256", "");
            t.speedLimitBps = Long.parseLong(p.getProperty("speedLimitBps", "0"));
            t.createdAt = Long.parseLong(p.getProperty("createdAt", String.valueOf(System.currentTimeMillis())));
            t.productUri = p.getProperty("productUri", "");
            if (t.status.equals(ST_DONE) && t.productUri.isEmpty()) t.productUri = prefs.getString("pub." + t.id + ".uri", "");
            t.completedAt = Long.parseLong(p.getProperty("completedAt", "0"));
            if (ST_RUNNING.equals(t.status)) {
                t.status = ST_PAUSED;
                t.message = "应用重启后已恢复断点，点击继续。";
            }
            tasks.put(t.id, t);
        }
    }

    private volatile String lastPersistenceError = "";
    public String lastPersistenceError() { return lastPersistenceError; }

    private synchronized void saveMeta(Task t) {
        try { writeMetaFile(t); lastPersistenceError = ""; }
        catch (IOException e) {
            lastPersistenceError = "任务记录保存失败（" + e.getClass().getSimpleName() + "），重启后列表可能未更新。";
        }
    }

    private void writeMetaFile(Task t) throws IOException {
        File d = folderFor(t.id);
        d.mkdirs();
        Properties p = new Properties();
        p.setProperty("url", safe(t.url));
        p.setProperty("filename", safe(t.filename));
        p.setProperty("status", safe(t.status));
        p.setProperty("priority", String.valueOf(t.priority));
        p.setProperty("size", String.valueOf(t.size));
        p.setProperty("done", String.valueOf(t.done));
        p.setProperty("message", safe(t.message));
        p.setProperty("errorCode", safe(t.errorCode));
        p.setProperty("sha256", safe(t.sha256));
        p.setProperty("speedLimitBps", String.valueOf(t.speedLimitBps));
        p.setProperty("createdAt", String.valueOf(t.createdAt));
        p.setProperty("completedAt", String.valueOf(t.completedAt));
        p.setProperty("productUri", t.productUri == null ? "" : t.productUri);
        File tmp = new File(d, "task.properties.tmp");
        try (OutputStream out = new FileOutputStream(tmp)) {
            p.store(out, "luma-general"); out.flush();
            java.nio.file.Files.move(tmp.toPath(), new File(d, "task.properties").toPath(),
                    java.nio.file.StandardCopyOption.REPLACE_EXISTING);
        }
    }

    private File folderFor(String id) { return new File(baseDir(), id); }
    private static String safe(String s) { return s == null ? "" : s.replace('\n', ' '); }

    /** Create a task from a user-confirmed URL. HTTP cleartext is disabled on Android for security. */
    public synchronized String create(String url, String filename, int priority, String expectedSha256) throws IOException {
        String u = url == null ? "" : url.trim();
        Uri parsed = Uri.parse(u);
        String scheme = parsed.getScheme();
        if ("http".equalsIgnoreCase(scheme)) {
            throw new IOException("Android 端默认禁止明文 HTTP，请使用 https:// 链接。");
        }
        if (!"https".equalsIgnoreCase(scheme) || parsed.getHost() == null || parsed.getUserInfo() != null) {
            throw new IOException("请输入有效的 https 文件链接。");
        }
        String host = parsed.getHost().toLowerCase(java.util.Locale.ROOT);
        if (host.equals("localhost") || host.endsWith(".local") || host.startsWith("127.")
                || host.startsWith("192.168.") || host.startsWith("10.") || host.startsWith("[::1")
                || host.matches("^172[.](1[6-9]|2[0-9]|3[01])[.].*")) {
            throw new IOException("通用下载仅允许公网地址，不支持本机或局域网地址。");
        }
        String id = UUID.randomUUID().toString().replace("-", "").substring(0, 20);
        Task t = new Task(id);
        t.url = u;
        String base = filename;
        if (base == null || base.trim().isEmpty()) {
            String seg = parsed.getLastPathSegment();
            base = seg == null ? "download" : seg;
        }
        t.filename = GeneralFilePlan.sanitizeFilename(base);
        t.priority = priority;
        t.sha256 = expectedSha256 == null ? "" : expectedSha256.trim();
        folderFor(id).mkdirs();
        try { writeMetaFile(t); lastPersistenceError = ""; }
        catch (IOException e) {
            lastPersistenceError = "任务记录写入失败（" + e.getClass().getSimpleName() + "），未加入队列。";
            throw e;
        }
        tasks.put(id, t);
        pump();
        return id;
    }

    public int importBatch(String text) {
        List<String[]> rows = GeneralFilePlan.parseBatch(text, currentUrls());
        int added = 0;
        for (String[] r : rows) {
            if (!"valid".equals(r[0])) continue;
            // Batch import skips invalid/unwritable rows; added count only reflects persisted tasks.
            try { create(r[1], null, 1, ""); added++; } catch (IOException ignored) {}
        }
        return added;
    }

    private Set<String> currentUrls() {
        Set<String> urls = new HashSet<>();
        for (Task t : tasks.values()) if (!ST_CANCELLED.equals(t.status)) urls.add(t.url);
        return urls;
    }

    public synchronized void setWifiOnly(boolean value) { wifiOnly = value; prefs.edit().putBoolean("wifiOnly", value).apply(); }
    public boolean wifiOnly() { return wifiOnly; }
    public synchronized void setMaxConcurrent(int value) { maxConcurrent = Math.max(1, Math.min(6, value)); prefs.edit().putInt("maxConcurrent", maxConcurrent).apply(); }
    public int maxConcurrent() { return maxConcurrent; }
    public synchronized void setGlobalRateBps(long v) { globalRateBps = Math.max(0, v); prefs.edit().putLong("globalRateBps", v).apply(); }
    public long globalRateBps() { return globalRateBps; }

    public List<Task> snapshot() {
        List<Task> out = new ArrayList<>(tasks.values());
        out.sort((a, b) -> {
            int p = Integer.compare(b.priority, a.priority);
            return p != 0 ? p : Long.compare(a.createdAt, b.createdAt);
        });
        return out;
    }

    public void pause(Collection<String> ids) {
        for (String id : ids) {
            Task t = tasks.get(id);
            if (t == null) continue;
            synchronized (this) {
                if (ST_RUNNING.equals(t.status) || ST_QUEUED.equals(t.status)) {
                    t.status = ST_PAUSED;
                    saveMeta(t);
                    HttpURLConnection c = activeConns.get(id);
                    if (c != null) c.disconnect();
                }
            }
        }
        pump();
    }

    public void resume(Collection<String> ids) {
        for (String id : ids) {
            Task t = tasks.get(id);
            if (t == null) continue;
            synchronized (this) {
                if (ST_PAUSED.equals(t.status) || ST_FAILED.equals(t.status) || ST_CANCELLED.equals(t.status)) {
                    t.status = ST_QUEUED;
                    t.message = "";
                    t.errorCode = "";
                    saveMeta(t);
                }
            }
        }
        pump();
    }

    public void cancel(Collection<String> ids) {
        for (String id : ids) {
            Task t = tasks.get(id);
            if (t == null) continue;
            synchronized (this) {
                if (!ST_DONE.equals(t.status)) {
                    t.status = ST_CANCELLED;
                    saveMeta(t);
                    HttpURLConnection c = activeConns.get(id);
                    if (c != null) c.disconnect();
                    Thread w = t.worker;
                    if (w != null && w != Thread.currentThread()) w.interrupt();
                }
            }
        }
        pump();
    }

    public void remove(String id, boolean deleteProduct) {
        Task t = tasks.get(id);
        if (t == null || ST_RUNNING.equals(t.status)) return;
        if (t.worker != null && t.worker.isAlive()) return;
        if (deleteProduct && t.productUri != null && !t.productUri.isEmpty()) {
            try { context.getContentResolver().delete(Uri.parse(t.productUri), null, null); }
            catch (RuntimeException e) {
                lastPersistenceError = "媒体库成品删除未完成，任务保留以便重试删除。";
                return;
            }
        }
        prefs.edit().remove("pub." + id + ".uri").remove("pub." + id + ".name").apply();
        deleteTree(folderFor(id));
        tasks.remove(id);
        pump();
    }

    public void setPriority(String id, int priority) {
        Task t = tasks.get(id);
        if (t != null) { t.priority = Math.max(0, Math.min(2, priority)); saveMeta(t); pump(); }
    }

    public void setSpeedLimit(String id, long bps) {
        Task t = tasks.get(id);
        if (t != null) {
            t.speedLimitBps = Math.max(0, bps);
            if (t.rateControl != null) t.rateControl.setRateBps(effectiveRate(t));
            saveMeta(t);
        }
    }

    private long effectiveRate(Task t) {
        if (globalRateBps <= 0) return t.speedLimitBps;
        return t.speedLimitBps <= 0 ? globalRateBps : Math.min(globalRateBps, t.speedLimitBps);
    }

    private final Map<String, HttpURLConnection> activeConns = new ConcurrentHashMap<>();

    /** Single source of truth for dispatch: respects maxConcurrent and never double-submits a live worker. */
    public synchronized void pump() {
        if (shutdown) return;
        int running = 0;
        for (Task t : tasks.values()) if (ST_RUNNING.equals(t.status)) running++;
        if (running >= maxConcurrent) return;
        List<Task> ready = new ArrayList<>();
        for (Task t : tasks.values()) {
            if (ST_QUEUED.equals(t.status) && (t.worker == null || !t.worker.isAlive())) {
                ready.add(t);
            }
        }
        ready.sort((a, b) -> {
            int p = Integer.compare(b.priority, a.priority);
            return p != 0 ? p : Long.compare(a.createdAt, b.createdAt);
        });
        for (Task t : ready) {
            if (running >= maxConcurrent) break;
            t.status = ST_RUNNING;
            saveMeta(t);
            running++;
            pool.submit(() -> runTask(t));
        }
    }

    private boolean wifiAllowed() {
        if (!wifiOnly) return true;
        ConnectivityManager cm = (ConnectivityManager) context.getSystemService(Context.CONNECTIVITY_SERVICE);
        if (cm == null) return false;
        NetworkCapabilities nc = cm.getNetworkCapabilities(cm.getActiveNetwork());
        return nc != null && nc.hasTransport(NetworkCapabilities.TRANSPORT_WIFI);
    }

    void trackConnection(String id, HttpURLConnection conn) {
        if (conn != null) activeConns.put(id, conn);
        else activeConns.remove(id);
    }

    private void runTask(Task t) {
        synchronized (this) {
            Thread cur = t.worker;
            if (cur != null && cur != Thread.currentThread() && cur.isAlive()) return;
            if (!ST_RUNNING.equals(t.status)) return;
            t.worker = Thread.currentThread();
            saveMeta(t);
        }
        final File part = new File(folderFor(t.id), "primary");
        final GeneralFileTransfer.RateLimitControl rc = new GeneralFileTransfer.RateLimitControl(effectiveRate(t));
        t.rateControl = rc;
        GeneralFileTransfer.Hooks hooks = new GeneralFileTransfer.Hooks() {
            @Override public boolean cancelled() { return ST_CANCELLED.equals(t.status) || shutdown; }
            @Override public boolean paused() { return ST_PAUSED.equals(t.status) || shutdown; }
            @Override public boolean wifiAllowed() { return GeneralDownloadManager.this.wifiAllowed(); }
            @Override public void onConnection(HttpURLConnection conn) { trackConnection(t.id, conn); }
            @Override public void progress(long done, long total, long speedBps) {
                t.done = done; if (total > 0) t.size = total; t.speedBps = speedBps;
            }
        };
        GeneralFileTransfer.Outcome outcome = GeneralFileTransfer.run(t.url, part, t.size, t.sha256, rc, hooks);
        synchronized (this) {
            try {
                if (ST_CANCELLED.equals(t.status)) {
                    part.delete();
                    new File(part.getPath() + ".gen-meta").delete();
                } else if (ST_PAUSED.equals(t.status)) {
                    // User pause took effect: keep paused state and partial prefix.
                } else if (ST_DONE.equals(outcome.status)) {
                    String uri = publishFile(t, part);
                    t.productUri = uri;
                    t.status = ST_DONE;
                    t.message = "已保存到 Download/LumaFiles/" + t.filename;
                    t.completedAt = System.currentTimeMillis();
                    prefs.edit().putString("pub." + t.id + ".uri", uri).putString("pub." + t.id + ".name", t.filename).apply();
                } else {
                    t.status = outcome.status;
                    t.errorCode = outcome.code;
                    t.message = outcome.message;
                }
            } catch (IOException e) {
                if (!ST_CANCELLED.equals(t.status)) {
                    t.status = ST_FAILED;
                    t.errorCode = "publish_failed";
                    t.message = "保存到媒体库失败，文件暂存保留，可重试。";
                }
            } finally {
                t.rateControl = null;
                activeConns.remove(t.id);
                saveMeta(t);
                t.worker = null;
            }
        }
        pump();
    }

    private String publishFile(Task t, File part) throws IOException {
        GeneralStore store = new GeneralStore(context, t.id);
        store.folder.mkdirs();
        Publication p = (Publication.journal(store.folder).exists() ? Publication.load(store.folder) : new Publication(store.folder, t.filename));
        return p.create(store, out -> {
            try (FileInputStream in = new FileInputStream(part)) {
                byte[] buf = new byte[65536];
                for (int n; (n = in.read(buf)) != -1; ) out.write(buf, 0, n);
            }
        });
    }

    private void recoverPendingPublications() {
        File[] dirs = baseDir().listFiles();
        if (dirs == null) return;
        for (File d : dirs) {
            try {
                GeneralStore store = new GeneralStore(context, d.getName());
                if (Publication.journal(store.folder).exists()) {
                    Publication.recover(store.folder, store);
                }
            } catch (RuntimeException e) {
                lastPersistenceError = "部分任务的发布恢复未完成，请打开任务页核对成品。";
            }
        }
    }

    /** Best-effort cleanup of internal task temp folder; published products are unaffected. */
    private static void deleteTree(File f) {
        if (f == null || !f.exists()) return;
        if (f.isDirectory()) { File[] kids = f.listFiles(); if (kids != null) for (File k : kids) deleteTree(k); }
        try { f.delete(); } catch (SecurityException ignored) {}
    }

    public void shutdown() {
        shutdown = true;
        for (Task t : tasks.values()) if (ST_RUNNING.equals(t.status)) { t.status = ST_PAUSED; saveMeta(t); }
        pool.shutdownNow();
    }
}
