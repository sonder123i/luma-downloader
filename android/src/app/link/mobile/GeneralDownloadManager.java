package app.link.mobile;

import android.content.*;
import android.net.ConnectivityManager;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.os.Environment;
import java.io.*;
import java.net.HttpURLConnection;
import java.util.*;
import java.util.concurrent.*;

/**
 * Android general file download manager.
 * - Isolated SharedPreferences namespace "linkGeneralPrefs" (never touches video TaskIndex).
 * - Uses MediaPublication/Publication for crash-safe MediaStore publish (no overwrite).
 * - Single-owner executor with priority queue, max concurrent budget and Wi-Fi-only gate.
 */
public final class GeneralDownloadManager {
    public static final String DIR = Environment.DIRECTORY_DOWNLOADS + "/LumaFiles/";
    public static final String PREFS = "linkGeneralPrefs";
    private final Object publicationLock = new Object();

    public static final String ST_QUEUED = "queued";
    public static final String ST_RUNNING = "running";
    public static final String ST_WAITING = "waiting";
    public static final String ST_PAUSED = "paused";
    public static final String ST_SAVING = "saving";
    public static final String ST_DONE = "completed";
    public static final String ST_FAILED = "failed";
    public static final String ST_CANCELLED = "cancelled";

    public static final class Task {
        public final String id;
        public volatile String url;
        String sourceHash = "", sealed = "";
        public boolean needsLink() {
            return (url == null || url.isEmpty()) && actualSha256.isEmpty() && !ST_DONE.equals(status);
        }
        public volatile String filename;
        public volatile String status = ST_QUEUED;
        public volatile int priority = 1;
        public volatile long size = -1, done = 0, speedBps = 0;
        // Checkpoint display only. Never use these values for Range, validation or publication.
        private volatile long savedOffset, savedTotal;
        private volatile boolean missingOriginal;
        public boolean requiresOriginalLink() {
            return missingOriginal && needsLink() && resumableStatus();
        }
        /** Unified recovery rule (A09): true iff the task can resume directly without supplying a link. */
        public boolean canResumeDirectly() {
            return resumableStatus() && !needsLink();
        }
        private boolean resumableStatus() {
            return ST_PAUSED.equals(status) || ST_FAILED.equals(status) || ST_CANCELLED.equals(status);
        }
        private boolean previewable() { return ST_PAUSED.equals(status) || ST_FAILED.equals(status); }
        private boolean hasPreview() { return previewable() && savedOffset > 0; }
        public long displayDone() { return hasPreview() ? savedOffset : done; }
        public long displaySize() { return hasPreview() ? savedTotal : size; }

        private static final String NEED_LINK = "请重新提交原链接以核对并继续下载。";
        private static final String NEED_LINK_WITH_PART = "已找到断点，请重新提交原链接以核对进度。";
        private static final String RE_ADD_LINK = "缺少原链接记录，请重新添加下载。";
        private static final String CHECK_PART = "已找到断点，继续时将核对文件和来源。";

        private void recoveryHint() {
            missingOriginal = needsLink() && sourceHash.matches("[A-Za-z0-9_-]{43}");
            String hint = needsLink()
                    ? (missingOriginal ? (hasPreview() ? NEED_LINK_WITH_PART : NEED_LINK) : RE_ADD_LINK)
                    : hasPreview() ? CHECK_PART : "";
            if (!ST_FAILED.equals(status)) {
                if (!hint.isEmpty()) message = hint;
                return;
            }
            // A settings change can persist the decorated message. Replace an old
            // suffix when the checkpoint disappears or the user repeats Resume.
            for (String prior : new String[]{NEED_LINK, NEED_LINK_WITH_PART, RE_ADD_LINK, CHECK_PART}) {
                if (message.equals(prior)) message = "";
                else if (message.endsWith(" · " + prior))
                    message = message.substring(0, message.length() - (" · " + prior).length());
            }
            if (!hint.isEmpty()) message = message.isEmpty() ? hint : message + " · " + hint;
        }
        public volatile String message = "", errorCode = "", sha256 = "";
        public volatile String productUri = "";
        public volatile long createdAt = System.currentTimeMillis();
        public volatile long completedAt = 0;
        public volatile long speedLimitBps = 0;
        public volatile String actualSha256 = "";
        volatile boolean filenameFromUrl;
        // Guarded by the manager. Reservation spans submission through final cleanup.
        boolean reserved, resumePending, localOnly;
        volatile boolean netHeld;
        volatile long runToken;
        long metaRevision;
        long waitingSince;
        volatile Thread worker;
        volatile GeneralFileTransfer.RateLimitControl rateControl;

        Task(String id) { this.id = id; }
        public String displayStatus() { return displayStatus(status); }
        public String displayStatus(String state) {
            switch (state) {
                case ST_QUEUED: return "等待中";
                case ST_RUNNING: return "下载中";
                case ST_WAITING: return "等待网络";
                case ST_PAUSED: return "已暂停";
                case ST_SAVING: return "正在保存";
                case ST_DONE: return "已完成";
                case ST_FAILED: return "失败";
                case ST_CANCELLED: return "已取消";
                default: return state;
            }
        }
    }

    private final Context context;
    private final SharedPreferences prefs;
    private final ExecutorService pool = Executors.newCachedThreadPool(r -> {
        Thread t = new Thread(r, "luma-general-dl"); t.setDaemon(false); return t;
    });
    private final Map<String, Task> tasks = new ConcurrentHashMap<>();
    private volatile boolean enabled;
    private volatile boolean shutdown = false;
    private volatile int maxConcurrent = 3;
    private volatile boolean wifiOnly = false;
    private volatile long globalRateBps = 0;

    // Multiple Activity instances can overlap. Only open the next generation after every
    // previous writer (including MediaStore publication) has finished its final metadata write.
    private static GeneralDownloadManager shared;
    private int owners = 1;
    private static volatile GeneralDownloadManager.Session current;
    private static final java.util.concurrent.atomic.AtomicLong tokens = new java.util.concurrent.atomic.AtomicLong();
    private Session session;
    static final long WAIT_LIMIT_MS = 15 * 60_000L;

    static Session lookup(long token) {
        Session s = current;
        return s != null && s.token == token ? s : null;
    }

    static final class ActivityCounts {
        final int transfers, saving, queued, waiting;
        ActivityCounts(int transfers, int saving, int queued, int waiting) {
            this.transfers = transfers;
            this.saving = saving;
            this.queued = queued;
            this.waiting = waiting;
        }
    }

    // Service commands are serialized off the main thread. A stale Android callback cannot
    // clear a replacement session or pause work accepted by another startId.
    final class Session {
        final long token = tokens.incrementAndGet();
        boolean ready;

        ActivityCounts tick(long now) {
            synchronized (GeneralDownloadManager.this) {
                if (session != this) return null;
                ready = true;
                for (Task task : tasks.values()) {
                    if (!ST_WAITING.equals(task.status) || task.reserved) continue;
                    boolean policyBlocked = NetGuard.get().blocksOnline(wifiOnly, task.id);
                    // Time blocked by policy is never charged to the offline grace period.
                    if (policyBlocked) {
                        task.netHeld = true;
                        continue;
                    }
                    if (task.netHeld) {
                        task.waitingSince = now;
                        task.netHeld = false;
                    }
                    if (now - task.waitingSince >= WAIT_LIMIT_MS) {
                        task.status = ST_PAUSED;
                        task.netHeld = false;
                        task.message = "等待网络已超时，点击继续可重试。";
                        saveMeta(task);
                        continue;
                    }
                    if (connected() && taskPolicyAllowed(task)) {
                        task.status = ST_QUEUED;
                        task.netHeld = false;
                        task.errorCode = task.message = "";
                    }
                }
                pump();
                int transfers = 0, saving = 0, queued = 0, waiting = 0;
                for (Task t : tasks.values()) {
                    if (t.reserved) {
                        if (ST_SAVING.equals(t.status)) saving++;
                        else transfers++;
                    } else if (ST_QUEUED.equals(t.status)) queued++;
                    else if (ST_WAITING.equals(t.status)) waiting++;
                }
                if (transfers + saving + queued + waiting == 0) {
                    detach();
                    return null;
                }
                return new ActivityCounts(transfers, saving, queued, waiting);
            }
        }

        void pauseTransfers() {
            List<Runnable> effects;
            synchronized (GeneralDownloadManager.this) {
                if (session != this) return;
                effects = stopLocked(tasks.keySet(), false);
            }
            finishStops(effects);
        }

        void stop(String reason) {
            Runnable cleanup = revokeForStop(reason);
            if (cleanup != null) cleanup.run();
        }

        /** Non-blocking stop for service onDestroy/onTimeout: revokes under short lock, cleans up off-thread (A08). */
        void stopAsync(String reason) {
            Runnable cleanup = revokeForStop(reason);
            if (cleanup != null) ComicResourceBudget.runAsyncCleanup(cleanup);
        }

        private Runnable revokeForStop(String reason) {
            final List<Runnable> toPersist = new ArrayList<>();
            final List<HttpURLConnection> toDisconnect = new ArrayList<>();
            synchronized (GeneralDownloadManager.this) {
                if (session != this) return null;
                ready = false;
                for (Task task : tasks.values()) {
                    task.resumePending = false;
                    if (!(ST_RUNNING.equals(task.status) || ST_WAITING.equals(task.status)
                            || ST_QUEUED.equals(task.status))) continue;
                    task.status = ST_PAUSED;
                    task.message = reason;
                    task.errorCode = "service_stopped";
                    toPersist.add(snapshotWrite(task));
                    HttpURLConnection connection = activeConns.get(task.id);
                    if (connection != null) toDisconnect.add(connection);
                    Thread w = task.worker;
                    if (w != null && w != Thread.currentThread()) w.interrupt();
                }
                current = session = null;
            }
            return () -> {
                for (HttpURLConnection conn : toDisconnect) {
                    try { conn.disconnect(); } catch (RuntimeException ignored) {}
                }
                for (Runnable write : toPersist) write.run();
                shutdown();
            };
        }

        private void detach() {
            current = session = null;
            shutdown(); // Drop only the service's reference. A visible Activity keeps its owner.
        }
    }

    private long foregroundRetryAt;
    private static final long FOREGROUND_RETRY_COOLDOWN_MS = 30_000L;

    private void requestForeground() {
        if (session != null) return;
        long now = android.os.SystemClock.elapsedRealtime();
        if (now < foregroundRetryAt) return;
        synchronized (GeneralDownloadManager.class) {
            if (shutdown) return;
            owners++;
        }
        Session created = new Session();
        current = session = created;
        try {
            GeneralTransferService.request(context, created.token);
        } catch (RuntimeException denied) {
            // Keep user-queued work retryable instead of parking it in paused; retry on foreground return.
            foregroundRetryAt = now + FOREGROUND_RETRY_COOLDOWN_MS;
            for (Task task : tasks.values()) {
                if (ST_QUEUED.equals(task.status)) task.message = "系统暂未允许后台启动，回到文件页自动重试。";
            }
            if (session == created) {
                current = session = null;
                shutdown(); // release the extra owner
            }
        }
    }

    /** User-visible return to foreground: retry FGS immediately. */
    public synchronized void retryForeground() { retryForegroundInternal(true); }

    /** Periodic poll retry: respects the 30s FGS denial cooldown. */
    public synchronized void retryForegroundCooldown() { retryForegroundInternal(false); }

    private synchronized void retryForegroundInternal(boolean immediate) {
        if (shutdown || !enabled) return;
        if (session != null) { pump(); return; }
        if (immediate) foregroundRetryAt = 0;
        boolean hasQueued = false;
        for (Task t : tasks.values()) {
            if (ST_QUEUED.equals(t.status) && !t.reserved) { hasQueued = true; break; }
        }
        if (!hasQueued) return;
        pump();
    }

    static synchronized GeneralDownloadManager tryAcquire(Context context) {
        if (shared != null && shared.shutdown) {
            if (!shared.pool.isTerminated() || shared.pendingStops.get() != 0) return null;
            shared = null;
        }
        if (shared == null) shared = new GeneralDownloadManager(context);
        else shared.owners++;
        return shared;
    }

    private GeneralDownloadManager(Context context) {
        this.context = context.getApplicationContext();
        this.prefs = this.context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        enabled = prefs.getBoolean("enabled", true);
        maxConcurrent = Math.max(1, Math.min(6, prefs.getInt("maxConcurrent", 3)));
        wifiOnly = prefs.getBoolean("wifiOnly", false);
        globalRateBps = prefs.getLong("globalRateBps", 0);
        NetGuard.get().attach(this.context);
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
            try {
                Properties p = new Properties();
                try (InputStream in = new FileInputStream(meta)) { p.load(in); }
                Task t = new Task(d.getName());
                t.url = "";
                t.sourceHash = p.getProperty("sourceHash", "");
                t.sealed = rememberLinks() ? p.getProperty("sealed", "") : "";
                if (!t.sealed.isEmpty()) {
                    try {
                        String opened = ResumeLink.open("general:" + t.id, t.sealed);
                        if (RangeFile.hash(opened).equals(t.sourceHash)) t.url = opened;
                    } catch (Exception unavailable) { /* the user can re-import the same link */ }
                }
                String legacy = p.getProperty("url", "");
                if (!legacy.isEmpty()) t.sourceHash = RangeFile.hash(legacy);
                t.filename = p.getProperty("filename", "download");
                t.filenameFromUrl = GeneralFilePlan.filenameFromUrl(p);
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
                t.actualSha256 = p.getProperty("actualSha256", "");
                if (ST_RUNNING.equals(t.status) || ST_WAITING.equals(t.status) || ST_QUEUED.equals(t.status) || ST_SAVING.equals(t.status)) {
                    t.status = ST_PAUSED;
                    t.message = "应用重启，点击继续以核对进度。";
                }
                if (ST_DONE.equals(t.status)) t.sealed = "";
                if (p.containsKey("url") || new File(d, "task.properties.tmp").exists()
                        || (t.sealed.isEmpty() && p.containsKey("sealed"))) saveMeta(t);
                File[] checkpoints = d.listFiles((dir, name) -> name.equals("primary.gen-meta")
                        || ((name.startsWith("primary.gen-meta.") || name.matches("task-[0-9]+\\.tmp"))
                            && name.endsWith(".tmp")));
                if (checkpoints != null) for (File checkpoint : checkpoints) {
                    if (!checkpoint.isFile()) continue;
                    try {
                        boolean obsolete = checkpoint.getName().endsWith(".tmp");
                        if (!obsolete) try (DataInputStream in = new DataInputStream(new FileInputStream(checkpoint))) {
                            String source = in.readUTF();
                            obsolete = source.contains("://");
                            if (!obsolete) readPreview(t, checkpoint, in, source);
                        }
                        if (obsolete) java.nio.file.Files.deleteIfExists(checkpoint.toPath());
                    } catch (IOException invalid) { lastPersistenceError = "旧断点需要重新核对。"; }
                }
                if (!Publication.journal(d).exists()) t.recoveryHint();
                tasks.put(t.id, t);
            } catch (IOException | IllegalArgumentException corrupt) {
                // Keep the task folder for recovery; one malformed row must not crash app startup.
                lastPersistenceError = "有任务记录损坏，已保留原始文件，其他任务可继续使用。";
            }
        }
    }

    private static void readPreview(Task t, File checkpoint, DataInputStream in, String source) throws IOException {
        if (t.previewable() && t.actualSha256.isEmpty()
                && checkpoint.length() < 4096 && source.equals(t.sourceHash)
                && source.matches("[A-Za-z0-9_-]{43}")) {
            String tag = in.readUTF();
            long total = in.readLong(), offset = in.readLong();
            String target = in.readUTF(), prefix = in.readUTF();
            File part = new File(checkpoint.getParentFile(), "primary");
            if (offset > 0 && total > offset && part.isFile() && part.length() >= offset
                    && (t.size <= 0 || t.size == total) && in.available() == 0
                    && !GeneralFilePlan.strongTag(tag).isEmpty()
                    && target.matches("[A-Za-z0-9_-]{43}") && prefix.matches("[A-Za-z0-9+/]{43}=")) {
                t.savedTotal = total;
                t.savedOffset = offset;
            }
        }
    }

    private void refreshPreview(Task t) {
        try {
            File checkpoint = new File(folderFor(t.id), "primary.gen-meta");
            if (!checkpoint.isFile() || checkpoint.length() >= 4096) return;
            try (DataInputStream in = new DataInputStream(new FileInputStream(checkpoint))) {
                readPreview(t, checkpoint, in, in.readUTF());
            }
        } catch (IOException | SecurityException ignored) {
            // Display only. A preview failure must not alter the transfer outcome.
        }
    }

    private volatile String lastPersistenceError = "";
    public synchronized String takePersistenceError() {
        String error = lastPersistenceError;
        lastPersistenceError = "";
        return error;
    }

    private synchronized void saveMeta(Task t) {
        try { writeMetaFile(t); }
        catch (IOException e) {
            lastPersistenceError = "任务记录保存失败（" + e.getClass().getSimpleName() + "），重启后列表可能未更新。";
        }
    }

    private void writeMetaFile(Task t) throws IOException {
        ++t.metaRevision;
        File d = folderFor(t.id);
        d.mkdirs();
        Properties p = metadata(t);
        writeProperties(new File(d, "task.properties.tmp"), p);
        replaceMeta(new File(d, "task.properties.tmp"), d);
    }

    private Properties metadata(Task t) {
        Properties p = new Properties();
        p.setProperty("sourceHash", t.sourceHash);
        if (!t.sealed.isEmpty() && !ST_DONE.equals(t.status)) p.setProperty("sealed", t.sealed);
        GeneralFilePlan.saveFilename(p, safe(t.filename), t.filenameFromUrl);
        p.setProperty("status", safe(t.status));
        p.setProperty("priority", String.valueOf(t.priority));
        p.setProperty("size", String.valueOf(t.size));
        p.setProperty("done", String.valueOf(t.done));
        p.setProperty("message", safe(t.message));
        p.setProperty("errorCode", safe(t.errorCode));
        p.setProperty("sha256", safe(t.sha256));
        p.setProperty("actualSha256", safe(t.actualSha256));
        p.setProperty("speedLimitBps", String.valueOf(t.speedLimitBps));
        p.setProperty("createdAt", String.valueOf(t.createdAt));
        p.setProperty("completedAt", String.valueOf(t.completedAt));
        p.setProperty("productUri", t.productUri == null ? "" : t.productUri);
        return p;
    }

    private void writeProperties(File tmp, Properties p) throws IOException {
        try (FileOutputStream out = new FileOutputStream(tmp)) {
            p.store(out, "luma-general");
            out.getFD().sync();
        }
    }

    private void replaceMeta(File tmp, File d) throws IOException {
        java.nio.file.Files.move(tmp.toPath(), new File(d, "task.properties").toPath(),
                java.nio.file.StandardCopyOption.REPLACE_EXISTING);
    }

    private File folderFor(String id) { return new File(baseDir(), id); }
    private static String safe(String s) { return s == null ? "" : s.replace('\n', ' '); }

    public interface Transport {
        HttpURLConnection open(java.net.URL url, android.net.Network network) throws IOException;
    }

    private static Transport transport() throws IOException {
        try {
            return (Transport) Class.forName("app.link.mobile.GeneralPinnedTransport")
                    .getDeclaredConstructor().newInstance();
        } catch (ReflectiveOperationException failure) {
            throw new IOException("Pinned transport unavailable", failure);
        }
    }

    private static boolean publicDestination(String url) {
        return publicDestination(url, true);
    }

    private static boolean publicDestination(String url, boolean preflight) {
        try {
            java.net.URI uri = java.net.URI.create(url);
            if (!"https".equalsIgnoreCase(uri.getScheme()) || uri.getHost() == null
                    || uri.getRawUserInfo() != null || uri.getPort() > 65535 || uri.getPort() == 0) return false;
            String host = uri.getHost().toLowerCase(Locale.ROOT);
            if (host.endsWith(".")) host = host.substring(0, host.length() - 1);
            if (host.startsWith("[") || host.matches("[0-9.]+")) {
                if (host.contains("%")) return false;
                new GeneralFileTransfer.PinnedAddresses(host, java.net.InetAddress.getAllByName(host));
                return true;
            }
            if (!host.contains(".") || host.endsWith(".localhost") || host.endsWith(".local") || host.endsWith(".internal"))
                return false;
            if (preflight) new GeneralFileTransfer.PinnedAddresses(host, java.net.InetAddress.getAllByName(host));
            return true;
        } catch (IllegalArgumentException | SecurityException | IOException invalid) {
            return false;
        }
    }

    /** Create a task from a user-confirmed URL. HTTP cleartext is disabled on Android for security. */
    public String create(String url, String filename, int priority, String expectedSha256) throws IOException {
        String u = url == null ? "" : url.trim();
        Uri parsed = validateSource(u, expectedSha256);
        synchronized (this) {
            return createLocked(u, parsed, filename, priority, expectedSha256, false);
        }
    }

    /** Require a fresh task. Never reconfigure an unfinished download from the same source. */
    public String createVerifiedCopy(String id, String digest, String url) throws IOException {
        Task confirmed;
        synchronized (this) { confirmed = checkedProduct(id, digest); }
        String u = url == null ? "" : url.trim();
        Uri parsed = validateSource(u, digest);
        synchronized (this) {
            Task original = checkedProduct(id, digest);
            if (original != confirmed) throw new IOException("原记录已变化，请重新核对。");
            return createLocked(u, parsed, original.filename, 1, original.actualSha256, true);
        }
    }

    private Task checkedProduct(String id, String digest) throws IOException {
        Task original = id == null ? null : tasks.get(id);
        if (original == null || !ST_DONE.equals(original.status) || digest == null
                || !digest.matches("[a-fA-F0-9]{64}") || !digest.equalsIgnoreCase(original.actualSha256))
            throw new IOException("原记录已变化或缺少有效校验值，请重新核对。");
        return original;
    }

    // DNS may block. Allow transfer callbacks and foreground service control while validating.
    private Uri validateSource(String u, String expectedSha256) throws IOException {
        if (shutdown || !enabled) throw new IOException("通用下载已关闭。");
        if (expectedSha256 != null && !expectedSha256.trim().isEmpty()
                && !expectedSha256.trim().matches("[a-fA-F0-9]{64}")) throw new IOException("SHA-256 应为 64 位十六进制字符。");
        Uri parsed;
        try { parsed = Uri.parse(u); }
        catch (IllegalArgumentException invalid) { throw new IOException("请输入有效的 https 文件链接。"); }
        String scheme = parsed.getScheme();
        if ("http".equalsIgnoreCase(scheme)) {
            throw new IOException("Android 端默认禁止明文 HTTP，请使用 https:// 链接。");
        }
        if (!"https".equalsIgnoreCase(scheme) || parsed.getHost() == null || parsed.getUserInfo() != null) {
            throw new IOException("请输入有效的 https 文件链接。");
        }
        if (!publicDestination(u)) {
            throw new IOException("通用下载仅允许公网 HTTPS 地址，请检查链接。");
        }
        return parsed;
    }

    private String createLocked(String u, Uri parsed, String filename, int priority, String expectedSha256,
                                boolean freshOnly) throws IOException {
        if (shutdown || !enabled) throw new IOException("通用下载已关闭。");
        String sourceHash = RangeFile.hash(u);
        String dedupKey = GeneralFilePlan.dedupKey(u);
        String sha = expectedSha256 == null ? "" : expectedSha256.trim();
        for (Task old : tasks.values()) {
            if (ST_DONE.equals(old.status)) continue;
            boolean sameSource = sourceHash.equals(old.sourceHash)
                    || (old.url != null && !old.url.isEmpty()
                        && dedupKey.equals(GeneralFilePlan.dedupKey(old.url)));
            if (!sameSource) continue;
            if (freshOnly) throw new IOException("该链接已有未完成任务，请先在文件任务中核对。");
            if (Publication.journal(folderFor(old.id)).exists()) continue;

            // Validate before any cleanup, including rejoining cancelled work.
            if (!sha.isEmpty() && !old.sha256.isEmpty() && !old.sha256.equalsIgnoreCase(sha))
                throw new IOException("与原任务校验值冲突，请先核对。");
            if (ST_CANCELLED.equals(old.status) && old.reserved) {
                // Worker is still unwinding cancellation. Reuse resumePending so release()
                // discards partial data before queuing the same task once.
                if (!sha.isEmpty()) old.sha256 = sha;
                remember(old, u);
                old.url = u;
                old.sourceHash = sourceHash;
                old.resumePending = true;
                saveMeta(old);
                return old.id;
            }
            if (ST_CANCELLED.equals(old.status) && !discardCancelled(old))
                throw new IOException(lastPersistenceError);

            boolean active = ST_RUNNING.equals(old.status) || ST_QUEUED.equals(old.status)
                    || ST_WAITING.equals(old.status) || ST_SAVING.equals(old.status);
            boolean needsLink = old.needsLink();
            if (active && !needsLink) {
                // An active worker may already have captured its verification policy.
                if (!sha.isEmpty() && old.sha256.isEmpty())
                    throw new IOException("原任务未设置校验值，无法在执行中追加。请先暂停任务再提交。");
                return old.id;
            }

            if (!sha.isEmpty()) old.sha256 = sha;
            remember(old, u);
            if (filename != null && !filename.trim().isEmpty()) {
                old.filename = GeneralFilePlan.sanitizeFilename(filename);
                old.filenameFromUrl = false;
            }
            old.url = u;
            old.sourceHash = sourceHash;
            if (active || old.reserved) {
                old.resumePending = true;
            } else {
                old.netHeld = false;
                old.status = ST_QUEUED;
                old.message = old.errorCode = "";
                saveMeta(old);
            }
            pump();
            return old.id;
        }
        String id = UUID.randomUUID().toString().replace("-", "").substring(0, 20);
        Task t = new Task(id);
        t.url = u;
        t.sourceHash = sourceHash;
        remember(t, u);
        String base = filename;
        if (base == null || base.trim().isEmpty()) {
            String seg = parsed.getLastPathSegment();
            base = seg == null ? "download" : seg;
        }
        t.filenameFromUrl = filename == null || filename.trim().isEmpty();
        t.filename = GeneralFilePlan.sanitizeFilename(base);
        t.priority = priority;
        t.sha256 = expectedSha256 == null ? "" : expectedSha256.trim();
        folderFor(id).mkdirs();
        try { writeMetaFile(t); }
        catch (IOException e) {
            lastPersistenceError = "任务记录写入失败（" + e.getClass().getSimpleName() + "），未加入队列。";
            throw e;
        }
        tasks.put(id, t);
        pump();
        return id;
    }

    public boolean rememberLinks() { return prefs.getBoolean("rememberLinks", false); }
    public synchronized void setRememberLinks(boolean allow) {
        prefs.edit().putBoolean("rememberLinks", allow).apply();
        if (!allow) for (Task t : tasks.values()) if (!t.sealed.isEmpty()) {
            t.sealed = "";
            saveMeta(t);
        }
    }
    private void remember(Task t, String url) throws IOException {
        if (!rememberLinks()) { t.sealed = ""; return; }
        try { t.sealed = ResumeLink.seal("general:" + t.id, url); }
        catch (Exception failure) { throw new IOException("无法加密保存链接，未提交任务。"); }
    }

    public static final class ImportResult {
        public int added, skipped, recoveryDrafts;
        public String remaining;
    }

    public ImportResult importBatch(String text) {
        ImportResult result = new ImportResult();
        List<String> remaining = new ArrayList<>();
        Set<String> seen = new HashSet<>();
        Set<String> seenHashes = new HashSet<>();
        Set<String> missingLinks = new HashSet<>();
        for (Task t : new ArrayList<>(tasks.values())) {
            if (ST_CANCELLED.equals(t.status)) continue;
            if (t.url != null && !t.url.isEmpty()) seen.add(GeneralFilePlan.dedupKey(t.url));
            if (t.sourceHash != null && !t.sourceHash.isEmpty()) {
                seenHashes.add(t.sourceHash);
                if (t.needsLink() && t.previewable()) missingLinks.add(t.sourceHash);
            }
        }
        for (String line : text.split("\\R")) {
            List<String[]> rows = GeneralFilePlan.parseBatch(line, null);
            if (rows.isEmpty()) continue;
            String[] row = rows.get(0);
            if ("valid".equals(row[0])) {
                String key = GeneralFilePlan.dedupKey(row[1]);
                String hash = RangeFile.hash(row[1]);
                if (seen.contains(key) || seenHashes.contains(hash)) {
                    // Keep one draft for explicit recovery. A batch must not silently
                    // restart paused work or consume the only copy of a private URL.
                    if (missingLinks.remove(hash)) {
                        remaining.add(line);
                        result.recoveryDrafts++;
                    }
                    result.skipped++;
                    continue;
                }
                try {
                    create(row[1], null, 1, "");
                    seen.add(key);
                    seenHashes.add(hash);
                    result.added++;
                    continue;
                } catch (IOException failed) { /* preserve the original input */ }
            }
            remaining.add(line);
        }
        result.remaining = String.join("\n", remaining);
        return result;
    }

    public void setEnabled(boolean value) {
        List<Runnable> effects;
        synchronized (this) {
            enabled = value;
            prefs.edit().putBoolean("enabled", value).apply();
            if (value) return;
            effects = stopLocked(tasks.keySet(), false);
        }
        finishStops(effects);
    }

    public void setWifiOnly(boolean value) {
        List<HttpURLConnection> connections = new ArrayList<>();
        synchronized (this) {
            if (wifiOnly == value) return;
            wifiOnly = value;
            prefs.edit().putBoolean("wifiOnly", value).apply();
            if (!value) return;
            for (Task t : tasks.values()) {
                if (!ST_RUNNING.equals(t.status)) continue;
                t.status = ST_PAUSED;
                t.resumePending = true;
                HttpURLConnection c = activeConns.get(t.id);
                if (c != null) connections.add(c);
            }
        }
        for (HttpURLConnection c : connections) {
            try { c.disconnect(); } catch (RuntimeException ignored) {}
        }
    }
    public boolean enabled() { return enabled; }
    public boolean wifiOnly() { return wifiOnly; }
    public synchronized void setMaxConcurrent(int value) { maxConcurrent = Math.max(1, Math.min(6, value)); prefs.edit().putInt("maxConcurrent", maxConcurrent).apply(); pump(); }
    public int maxConcurrent() { return maxConcurrent; }
    public synchronized void setGlobalRateBps(long v) {
        globalRateBps = Math.max(0, v);
        prefs.edit().putLong("globalRateBps", globalRateBps).apply();
        for (Task task : tasks.values()) {
            GeneralFileTransfer.RateLimitControl control = task.rateControl;
            if (control != null) control.setRateBps(effectiveRate(task));
        }
    }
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
        List<Runnable> effects;
        synchronized (this) { effects = stopLocked(ids, false); }
        finishStops(effects);
    }

    private final java.util.concurrent.atomic.AtomicInteger pendingStops = new java.util.concurrent.atomic.AtomicInteger();

    private List<Runnable> stopLocked(Collection<String> ids, boolean cancel) {
        List<Runnable> effects = new ArrayList<>();
        for (String id : ids) {
            Task t = tasks.get(id);
            if (t == null || ST_DONE.equals(t.status) || ST_SAVING.equals(t.status)) continue;
            t.resumePending = false;
            if (cancel) {
                if (ST_CANCELLED.equals(t.status) && t.reserved) continue;
                ++t.runToken;
                t.status = ST_CANCELLED;
            } else {
                if (!(ST_RUNNING.equals(t.status) || ST_WAITING.equals(t.status) || ST_QUEUED.equals(t.status))) continue;
                if (ST_WAITING.equals(t.status)) {
                    t.message = "已手动暂停，点击继续后再检查网络。";
                    t.errorCode = "";
                }
                t.status = ST_PAUSED;
            }
            t.netHeld = false;
            HttpURLConnection connection = activeConns.get(id);
            // Interrupt before releasing the monitor: a pooled thread may next serve another task.
            Thread worker = t.worker;
            if (worker != null && worker != Thread.currentThread()) worker.interrupt();
            if (connection != null) effects.add(() -> {
                try { connection.disconnect(); } catch (RuntimeException ignored) {}
            });
            if (cancel && !t.reserved) {
                t.reserved = true; // Rejoin/remove must wait for the sole cleanup owner.
                t.localOnly = true;
                effects.add(() -> release(t));
            } else {
                effects.add(snapshotWrite(t));
            }
        }
        pendingStops.incrementAndGet();
        return effects;
    }

    private void finishStops(List<Runnable> effects) {
        try {
            for (Runnable effect : effects) effect.run();
            pump();
        } finally {
            pendingStops.decrementAndGet();
        }
    }

    // Snapshot under the queue lock. Only the final generation check and rename need it again.
    private Runnable snapshotWrite(Task t) {
        long revision = ++t.metaRevision;
        long token = t.runToken;
        Properties properties = metadata(t);
        return () -> {
            File dir = folderFor(t.id);
            File tmp = null;
            try {
                // An unreserved task can be removed during fsync. Keep the open file
                // outside its directory, on the same filesystem for the final move.
                tmp = File.createTempFile("task-", ".tmp", baseDir());
                writeProperties(tmp, properties);
                synchronized (this) {
                    if (tasks.get(t.id) == t && t.metaRevision == revision && t.runToken == token) {
                        replaceMeta(tmp, dir);
                        tmp = null;
                    }
                }
            } catch (IOException | SecurityException failure) {
                synchronized (this) {
                    if (tasks.get(t.id) == t && t.metaRevision == revision && t.runToken == token)
                        lastPersistenceError = "任务记录保存失败，重启后列表可能未更新。";
                }
            } finally {
                if (tmp != null) tmp.delete();
            }
        };
    }

    /** Reattach only the exact source for this row. Never create a different task. */
    public void resumeWithOriginalLink(String id, String input) throws IOException {
        String url = input == null ? "" : input.trim();
        String source = RangeFile.hash(url);
        synchronized (this) { checkOriginal(id, source); }
        // DNS can block. Do not hold the scheduler lock while checking the address.
        if (!publicDestination(url)) throw new IOException("请检查网络和原 HTTPS 链接。");
        synchronized (this) {
            Task task = checkOriginal(id, source);
            remember(task, url);
            task.url = url;
            task.missingOriginal = false;
            resume(Collections.singletonList(id));
        }
    }

    private Task checkOriginal(String id, String source) throws IOException {
        Task task = tasks.get(id);
        if (!enabled || shutdown || task == null || task.reserved || !task.requiresOriginalLink()
                || Publication.journal(folderFor(id)).exists())
            throw new IOException("任务状态已改变，请刷新后重试。");
        if (!source.equals(task.sourceHash))
            throw new IOException("与原链接不一致，请核对完整链接和参数。原任务未变更。");
        return task;
    }

    public void resume(Collection<String> ids) {
        for (String id : ids) {
            Task t = tasks.get(id);
            if (t == null) continue;
            synchronized (this) {
                if (ST_PAUSED.equals(t.status) || ST_FAILED.equals(t.status) || ST_CANCELLED.equals(t.status)) {
                    if (!enabled || shutdown || tasks.get(id) != t) continue;
                    if (t.reserved) {
                        t.resumePending = true;
                        continue;
                    }
                    // A process may have died after persisting cancellation but before release().
                    if (ST_CANCELLED.equals(t.status) && !discardCancelled(t)) continue;
                    if (t.needsLink() && !Publication.journal(folderFor(t.id)).exists()) {
                        t.recoveryHint();
                        continue;
                    }
                    t.netHeld = false;
                    t.status = ST_QUEUED;
                    t.message = "";
                    t.errorCode = "";
                    saveMeta(t);
                }
            }
        }
        pump();
    }

    /** Recheck the confirmed batch against live workers, not just the last UI poll. */
    public boolean cancelIfUnchanged(Map<String, String> confirmed) {
        return cancelConfirmed(new LinkedHashMap<>(confirmed), null);
    }

    private boolean cancelConfirmed(Map<String, String> confirmed, String filename) {
        List<Runnable> effects;
        synchronized (this) {
            if (shutdown || confirmed.isEmpty()) return false;
            for (Map.Entry<String, String> entry : confirmed.entrySet()) {
                Task t = tasks.get(entry.getKey());
                if (t == null || !t.status.equals(entry.getValue())
                        || (filename != null && !t.filename.equals(filename))
                        || ST_DONE.equals(t.status) || ST_SAVING.equals(t.status)
                        || ST_CANCELLED.equals(t.status)) return false;
            }
            effects = stopLocked(confirmed.keySet(), true);
        }
        finishStops(effects);
        return true;
    }

    public void cancel(Collection<String> ids) {
        List<Runnable> effects;
        synchronized (this) { effects = stopLocked(ids, true); }
        finishStops(effects);
    }

    // Caller owns the queue lock or the exclusive reservation after the writer exits.
    private boolean discardCancelled(Task t) {
        File dir = folderFor(t.id);
        try {
            if (GeneralFileTransfer.discardPartial(new File(dir, "primary"),
                    !t.actualSha256.isEmpty() || !t.productUri.isEmpty() || Publication.journal(dir).exists()
                            || !prefs.getString("pub." + t.id + ".uri", "").isEmpty())) {
                synchronized (this) {
                    t.savedOffset = t.savedTotal = 0;
                    t.done = t.speedBps = 0;
                    t.message = t.errorCode = "";
                }
            }
            return true;
        } catch (IOException | SecurityException failure) {
            synchronized (this) {
                lastPersistenceError = "取消后暂存文件未清理完毕，请重试。";
                t.resumePending = false;
            }
            return false;
        }
    }

    /** Single-row confirmations bind the displayed name and status to the same live task. */
    public boolean cancelOneIfUnchanged(String id, String status, String filename) {
        return filename != null && cancelConfirmed(Collections.singletonMap(id, status), filename);
    }

    public synchronized boolean removeRecordIfUnchanged(String id, String status, String filename) {
        Task task = tasks.get(id);
        if (shutdown || task == null || !task.filename.equals(filename) || !task.status.equals(status)
                || ST_RUNNING.equals(status) || ST_SAVING.equals(status)) return false;
        remove(id, false);
        return !tasks.containsKey(id);
    }

    public synchronized void remove(String id, boolean deleteProduct) {
        Task t = tasks.get(id);
        if (t == null || ST_RUNNING.equals(t.status)) return;
        if (t.reserved || Publication.journal(folderFor(id)).exists()) {
            lastPersistenceError = "任务仍在收尾或等待发布核对，请稍后重试。";
            return;
        }
        if (deleteProduct && ST_DONE.equals(t.status)) {
            if (!t.productUri.startsWith("content://media/")) {
                lastPersistenceError = "成品位置尚未核实，已保留任务。";
                return;
            }
            try {
                if (context.getContentResolver().delete(Uri.parse(t.productUri), null, null) != 1) {
                    lastPersistenceError = "未确认成品已删除，已保留任务。";
                    return;
                }
            }
            catch (RuntimeException e) {
                lastPersistenceError = "媒体库成品删除未完成，任务保留以便重试删除。";
                return;
            }
        }
        String key = "pub." + id;
        prefs.edit().remove(key + ".uri").remove(key + ".name").remove(key + ".mime").remove(key + ".ts").apply();
        deleteTree(folderFor(id));
        tasks.remove(id);
        pump();
    }

    public synchronized void setPriority(String id, int priority) {
        Task t = tasks.get(id);
        if (t != null) { t.priority = Math.max(0, Math.min(2, priority)); saveMeta(t); pump(); }
    }

    public synchronized void setSpeedLimit(String id, long bps) {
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
        if (shutdown || !enabled) return;
        int running = 0, active = 0;
        for (Task t : tasks.values()) if (t.reserved) {
            active++;
            if (!t.localOnly) running++;
        }
        // Allow overlap with a single serialized publisher. Bound all in-flight staging files.
        if (running >= maxConcurrent || active >= maxConcurrent + 1) return;
        List<Task> ready = new ArrayList<>();
        for (Task t : tasks.values()) {
            if (ST_QUEUED.equals(t.status) && !t.reserved) {
                ready.add(t);
            }
        }
        if (ready.isEmpty()) return;
        if (session == null) {
            requestForeground();
            return;
        }
        if (!session.ready) return;
        ready.sort((a, b) -> {
            int p = Integer.compare(b.priority, a.priority);
            return p != 0 ? p : Long.compare(a.createdAt, b.createdAt);
        });
        for (Task t : ready) {
            if (running >= maxConcurrent || active >= maxConcurrent + 1) break;
            active++;
            t.reserved = true;
            long token = ++t.runToken;
            t.savedOffset = 0;
            t.status = ST_RUNNING;
            saveMeta(t);
            running++;
            pool.submit(() -> runTask(t, token));
        }
    }

    private boolean connected() {
        ConnectivityManager cm = context.getSystemService(ConnectivityManager.class);
        android.net.Network n = cm == null ? null : cm.getActiveNetwork();
        NetworkCapabilities caps = n == null ? null : cm.getNetworkCapabilities(n);
        return caps != null && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET);
    }

    private boolean wifiAllowed() { return taskPolicyAllowed(null); }

    private boolean taskPolicyAllowed(Task t) {
        NetGuard guard = NetGuard.get();
        guard.attach(context);
        return !guard.blocks(wifiOnly, t == null ? null : t.id);
    }

    private boolean mustBindNetwork() {
        if (wifiOnly) return true;
        NetGuard guard = NetGuard.get();
        return !NetPolicy.CONTINUE.equals(guard.mode());
    }

    private boolean isWifi(NetworkCapabilities nc) {
        if (nc == null) return false;
        boolean temp = android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.R
                && nc.hasCapability(NetworkCapabilities.NET_CAPABILITY_TEMPORARILY_NOT_METERED);
        ConnectivityManager cm = (ConnectivityManager) context.getSystemService(Context.CONNECTIVITY_SERVICE);
        boolean metered = NetPolicy.metered(nc.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED), temp,
                nc.hasTransport(NetworkCapabilities.TRANSPORT_VPN), nc.hasTransport(NetworkCapabilities.TRANSPORT_WIFI),
                nc.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET), nc.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR),
                cm != null && cm.isActiveNetworkMetered());
        return NetPolicy.wifiOnlyAllowed(metered, nc.hasTransport(NetworkCapabilities.TRANSPORT_WIFI),
                nc.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET));
    }

    void trackConnection(String id, HttpURLConnection conn) {
        if (conn != null) activeConns.put(id, conn);
        else activeConns.remove(id);
    }

    private void runTask(Task t, long token) {
        synchronized (this) {
            if (ST_RUNNING.equals(t.status) && !shutdown) {
                t.worker = Thread.currentThread();
                saveMeta(t);
            }
        }
        if (t.worker != Thread.currentThread()) {
            release(t);
            return;
        }
        final File part = new File(folderFor(t.id), "primary");
        final GeneralFileTransfer.RateLimitControl rc = new GeneralFileTransfer.RateLimitControl(effectiveRate(t));
        synchronized (this) { t.rateControl = rc; rc.setRateBps(effectiveRate(t)); }
        GeneralFileTransfer.Hooks hooks = new GeneralFileTransfer.Hooks() {
            @Override public boolean cancelled() { return ST_CANCELLED.equals(t.status); }
            @Override public boolean paused() { return t.runToken != token || ST_PAUSED.equals(t.status) || shutdown; }
            @Override public boolean wifiAllowed() { return GeneralDownloadManager.this.taskPolicyAllowed(t); }
            @Override public HttpURLConnection open(java.net.URL url) throws IOException {
                if (!publicDestination(url.toExternalForm(), false)) throw new RangeFile.Invalid();
                if (!mustBindNetwork()) return transport().open(url, null);
                ConnectivityManager cm = context.getSystemService(ConnectivityManager.class);
                android.net.Network network = cm == null ? null : cm.getActiveNetwork();
                NetworkCapabilities caps = network == null ? null : cm.getNetworkCapabilities(network);
                if (caps == null || !caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
                        || !taskPolicyAllowed(t) || (wifiOnly && !isWifi(caps)))
                    throw new IOException("Wi-Fi unavailable");
                return transport().open(url, network);
            }
            @Override public boolean deferOffline() { return true; }
            @Override public boolean connected() { return GeneralDownloadManager.this.connected(); }
            @Override public void checkSpace(long remainingBytes) throws IOException {
                File dir = folderFor(t.id);
                dir.mkdirs();
                DiskSpace.shared().checkRemaining(dir, remainingBytes);
            }
            @Override public void onConnection(HttpURLConnection conn) { trackConnection(t.id, conn); }
            @Override public void onFileName(String suggestedName) {
                synchronized (GeneralDownloadManager.this) {
                    // Prefer server Content-Disposition filename over URL-derived placeholder when present.
                    if (suggestedName != null && t.filenameFromUrl && !suggestedName.equals(t.filename)) {
                        t.filename = GeneralFilePlan.sanitizeFilename(suggestedName);
                        saveMeta(t);
                    }
                }
            }
            @Override public void progress(long done, long total, long speedBps) {
                t.done = done; if (total > 0) t.size = total; t.speedBps = speedBps;
            }
        };
        try {
            // A crash or failed publish may leave a fully verified local file or a journal.
            File dir = folderFor(t.id);
            if (Publication.journal(dir).exists() || !t.actualSha256.isEmpty()) {
                synchronized (this) {
                    if (!ST_RUNNING.equals(t.status)) return;
                    t.status = ST_SAVING;
                }
                synchronized (publicationLock) {
                    GeneralStore store = new GeneralStore(context, t.id);
                    Publication.State recovered = Publication.recover(dir, store);
                    if (recovered == Publication.State.CHECK) throw new IOException("pending publication");
                    if (restoreIndex(t, store)) return;
                    if (!t.actualSha256.isEmpty() && part.isFile() && part.length() == t.size
                            && (t.sha256.isEmpty() || t.sha256.equalsIgnoreCase(t.actualSha256))
                            && t.actualSha256.equals(GeneralFilePlan.sha256Hex(part))) {
                        publishFile(t, part, store);
                        return;
                    }
                }
                synchronized (this) {
                    t.actualSha256 = "";
                    t.status = enabled && !shutdown && session != null && session.ready ? ST_RUNNING : ST_PAUSED;
                    if (!ST_RUNNING.equals(t.status)) return;
                }
            }

            if (t.needsLink()) {
                synchronized (this) {
                    if (ST_RUNNING.equals(t.status)) {
                        t.status = ST_PAUSED;
                        t.recoveryHint();
                    }
                }
                return;
            }
            GeneralFileTransfer.Outcome outcome = GeneralFileTransfer.run(t.url, part, t.size, t.sha256, rc, hooks);
            synchronized (this) {
                // A stale worker's outcome must never overwrite a newer run's status or bookkeeping.
                if (t.runToken != token && !ST_CANCELLED.equals(t.status)) return;
                if (ST_CANCELLED.equals(t.status)) return;
                if (ST_PAUSED.equals(t.status) && !outcome.pausePersistenceFailed()) {
                    if (ST_PAUSED.equals(outcome.status) && !"service_stopped".equals(t.errorCode)) t.message = outcome.message;
                    if (ST_DONE.equals(outcome.status)) {
                        t.done = t.size = outcome.size;
                        t.actualSha256 = outcome.sha256;
                        t.message = "文件已校验，继续即可保存。";
                    }
                    return;
                }
                if (!ST_DONE.equals(outcome.status)) {
                    if (ST_WAITING.equals(outcome.status)) {
                        t.waitingSince = android.os.SystemClock.elapsedRealtime();
                        t.done = outcome.size;
                    }
                    t.status = outcome.status;
                    t.errorCode = outcome.code;
                    boolean policyHold = ST_WAITING.equals(outcome.status) && NetGuard.get().blocksOnline(wifiOnly, t.id);
                    t.netHeld = policyHold;
                    t.message = ST_WAITING.equals(outcome.status)
                            ? (policyHold ? "流量保护暂停中，连回免费网络自动继续" : (wifiOnly ? "等待免费 Wi-Fi" : "等待网络恢复，15 分钟内自动继续"))
                            : outcome.message;
                    if (outcome.pausePersistenceFailed()) t.resumePending = false;
                    return;
                }
                t.done = t.size = outcome.size;
                t.actualSha256 = outcome.sha256;
                t.status = ST_SAVING;
                t.message = "正在保存到下载目录";
                t.localOnly = true;
                saveMeta(t);
                pump();
            }
            // Never hold the queue monitor during a potentially multi-GB MediaStore copy.
            synchronized (publicationLock) {
                publishFile(t, part, new GeneralStore(context, t.id));
            }
        } catch (IOException | RuntimeException failure) {
            synchronized (this) {
                if (t.runToken == token && !ST_CANCELLED.equals(t.status) && !ST_PAUSED.equals(t.status)) {
                    t.status = ST_FAILED;
                    t.errorCode = "publish_failed";
                    t.message = "保存未完成，点击继续以核对成品和暂存文件。";
                }
            }
        } finally {
            release(t);
        }
    }

    private void release(Task t) {
        Runnable write;
        synchronized (this) {
            t.rateControl = null;
            t.speedBps = 0;
            activeConns.remove(t.id);
            t.worker = null;
            if (!ST_CANCELLED.equals(t.status)) {
                if (t.previewable() && !t.resumePending && t.actualSha256.isEmpty()) refreshPreview(t);
                write = finishReleaseLocked(t);
            } else {
                write = null;
            }
        }
        if (write == null) {
            discardCancelled(t);
            synchronized (this) { write = finishReleaseLocked(t); }
        }
        write.run();
        pump();
    }

    private Runnable finishReleaseLocked(Task t) {
        t.localOnly = false;
        t.reserved = false;
        if (t.resumePending && enabled && !shutdown && (ST_PAUSED.equals(t.status) || ST_CANCELLED.equals(t.status))) {
            t.status = ST_QUEUED;
            t.errorCode = t.message = "";
        }
        t.resumePending = false;
        return snapshotWrite(t);
    }

    private static long usableSpace(File dir) {
        if (dir == null) return 0;
        File probe = dir.exists() ? dir : dir.getParentFile();
        if (probe == null || !probe.exists()) return 0;
        try {
            android.os.StatFs stat = new android.os.StatFs(probe.getAbsolutePath());
            return stat.getAvailableBlocksLong() * stat.getBlockSizeLong();
        } catch (IllegalArgumentException invalid) {
            return 0;
        }
    }

    private void publishFile(Task t, File part, GeneralStore store) throws IOException {
        File pubDir = new File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), "LumaFiles");
        long need = part.length();
        // Also account for another task's staged file still awaiting export on the same volume.
        DiskSpace.shared().checkRemaining(pubDir, need);
        Publication p = new Publication(store.folder, t.filename);
        // create() returns the final display name, not the MediaStore URI.
        String displayName = p.create(store, out -> {
            try (FileInputStream in = new FileInputStream(part)) {
                byte[] buf = new byte[65536];
                for (int n; (n = in.read(buf)) != -1; ) out.write(buf, 0, n);
            }
        });
        markPublished(t, p.uri, displayName);
    }

    private void markPublished(Task t, String uri, String displayName) {
        t.sealed = "";
        t.productUri = uri;
        t.filename = displayName;
        t.message = "已保存到 Download/LumaFiles/" + displayName;
        t.errorCode = "";
        if (t.completedAt == 0) t.completedAt = System.currentTimeMillis();
        t.status = ST_DONE;
    }

    private void markPublishedMissing(Task t, String uri, String displayName) {
        t.sealed = "";
        t.productUri = uri;
        t.filename = displayName;
        t.message = "成品已发布，但文件已被移动或删除";
        t.errorCode = "";
        if (t.completedAt == 0) t.completedAt = System.currentTimeMillis();
        t.status = ST_DONE;
    }

    private boolean restoreIndex(Task t, GeneralStore store) {
        String uri = store.indexedUri();
        String name = store.indexedName();
        if (uri == null || !uri.startsWith("content://media/") || name == null || name.isEmpty()) return false;
        PublicationStoreSupport.ReceiptStatus st = store.receiptStatus();
        if (st == PublicationStoreSupport.ReceiptStatus.PRESENT) {
            markPublished(t, uri, name);
            return true;
        }
        if (st == PublicationStoreSupport.ReceiptStatus.MISSING_AFTER_PUBLISH) {
            markPublishedMissing(t, uri, name);
            return true;
        }
        throw new IllegalStateException("unverified publication");
    }

    private void recoverPendingPublications() {
        File[] dirs = baseDir().listFiles();
        if (dirs == null) return;
        for (File d : dirs) {
            Task task = tasks.get(d.getName());
            if (!Publication.journal(d).exists() && (task == null || ST_DONE.equals(task.status))) continue;
            try {
                GeneralStore store = new GeneralStore(context, d.getName());
                Publication.State recovered = store.reconcile();
                if (recovered == Publication.State.CHECK) {
                    lastPersistenceError = "部分任务的发布恢复未完成，请打开任务页核对成品。";
                } else if (task != null && restoreIndex(task, store)) {
                    saveMeta(task);
                }
            } catch (RuntimeException e) {
                lastPersistenceError = "部分任务的发布恢复未完成，请打开任务页核对成品。";
            }
        }
    }

    /** Resolve old builds that wrote the display name in place of a content URI. */
    public String productForOpen(String id) {
        Task t = tasks.get(id);
        if (t == null || !ST_DONE.equals(t.status)) return null;
        String previous = t.productUri;
        if (previous.startsWith("content://media/")) return previous;
        GeneralStore store = new GeneralStore(context, id);
        String found = store.findLegacyProduct(previous, t.size > 0 ? t.size : t.done);
        synchronized (this) {
            if (found == null || tasks.get(id) != t || !store.index(found, previous)) return null;
            markPublished(t, found, previous);
            saveMeta(t);
            return found;
        }
    }

    /** Best-effort cleanup of internal task temp folder; published products are unaffected. */
    private static void deleteTree(File f) {
        if (f == null || !f.exists()) return;
        if (f.isDirectory()) { File[] kids = f.listFiles(); if (kids != null) for (File k : kids) deleteTree(k); }
        try { f.delete(); } catch (SecurityException ignored) {}
    }

    public void shutdown() {
        synchronized (GeneralDownloadManager.class) {
            if (owners == 0 || --owners > 0) return;
            shutdown = true;
        }
        stopWorkers();
    }

    private synchronized void stopWorkers() {
        for (Task t : tasks.values()) {
            if (ST_RUNNING.equals(t.status) || ST_WAITING.equals(t.status) || ST_QUEUED.equals(t.status)) {
                t.status = ST_PAUSED;
                saveMeta(t);
            }
        }
        // Let committed publications finish. Running transfers observe the pause flag.
        pool.shutdown();
    }
}
