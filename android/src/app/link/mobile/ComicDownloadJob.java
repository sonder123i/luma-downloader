package app.link.mobile;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicReference;

/**
 * Pure-JVM online comic download job with pause/resume/cancel, verified caching,
 * per-chapter or merged packaging, exclusive no-overwrite publication and receipts.
 */
final class ComicDownloadJob {
    // Packaging reads the files after all network workers finish. Hold the lease
    // through verification, including pauses, and skip pruning during any job.
    private static final Object CACHE_LOCK = new Object();
    private static int cacheUsers;
    private static final String CACHE_OWNER = ".luma-comic-cache-v1";
    private static final String CACHE_MARK = ".luma-comic-pages-v1";
    private static boolean ownsCache(File dir) {
        File owner = new File(dir, CACHE_OWNER);
        return owner.isFile() && !Files.isSymbolicLink(owner.toPath()) && owner.length() == 0;
    }
    private static final long CACHE_BUDGET = 256L << 20;
    private final Set<File> usedCaches = new HashSet<>();

    /** Public MangaDex chapter identities and output options only, never page URLs or credentials. */
    static final class Resume {
        final ComicPlan.Work book;
        final List<String> keys;
        final String format, mode, direction;
        Resume(ComicPlan.Work book, List<String> keys, String format, String mode, String direction) {
            this.book=book; this.keys=keys; this.format=format; this.mode=mode; this.direction=direction;
        }

        private static boolean isSafeId(String v, int maxLen) {
            return v != null && !v.isEmpty() && v.length() <= maxLen
                    && !v.contains("/") && !v.contains("\\") && !v.contains("..")
                    && v.matches("[A-Za-z0-9._:-]+");
        }

        void save(File root) throws IOException {
            Set<String> requested=new HashSet<>(keys);
            if (keys.isEmpty() || keys.size()>10000 || requested.size()!=keys.size()
                    || !isSafeId(book.sourceId, 32) || "local".equals(book.sourceId)) {
                throw new IOException("invalid selection");
            }
            boolean legacyMd = "mangadex".equals(book.sourceId);
            File tmp=new File(root,"resume.tmp");
            try (FileOutputStream stream=new FileOutputStream(tmp); DataOutputStream out=new DataOutputStream(stream)) {
                if (legacyMd) {
                    out.writeUTF("mangadex-v1");
                } else {
                    out.writeUTF("comic-v2");
                    out.writeUTF(book.sourceId);
                }
                out.writeUTF(root.getName());
                out.writeUTF(book.workId); out.writeUTF(book.title);
                out.writeUTF(book.author); out.writeUTF(book.language);
                out.writeUTF(format); out.writeUTF(mode); out.writeUTF(direction);
                out.writeInt(keys.size());
                for (ComicPlan.Chapter c : ComicPlan.defaultChapterOrder(book.chapters,book.groups)) {
                    if (!requested.remove(c.key())) continue;
                    if (!c.selectable(true)) throw new IOException("chapter unavailable");
                    out.writeUTF(c.groupId); out.writeUTF(c.chapterId); out.writeUTF(c.title);
                }
                if (!requested.isEmpty() || stream.getChannel().size() > 4L<<20) throw new IOException("selection changed");
                stream.getFD().sync();
            }
            Files.move(tmp.toPath(),new File(root,"resume.v1").toPath(),StandardCopyOption.ATOMIC_MOVE);
        }

        // Once an archive exists, only its receipt may drive recovery. Never republish from a plan.
        static Resume load(File root) {
            File file=new File(root,"resume.v1"), out=new File(root,"out");
            if (!file.isFile() || file.length()>4L<<20) return null;
            File receipt=new File(root,"state/comic-receipts.json");
            if (receipt.exists() && !emptyManifest(receipt)) return null;
            if (out.exists()) {
                String[] names=out.list();
                if (names==null || names.length!=0) return null;
            }
            try (DataInputStream in=new DataInputStream(new FileInputStream(file))) {
                String magic = in.readUTF();
                boolean legacyMd = "mangadex-v1".equals(magic);
                boolean multiV2 = "comic-v2".equals(magic);
                if (!legacyMd && !multiV2) return null;
                String sourceId = legacyMd ? "mangadex" : in.readUTF();
                if (!isSafeId(sourceId, 32) || "local".equals(sourceId)) return null;
                if (!root.getName().equals(in.readUTF())) return null;
                ComicPlan.Work b=new ComicPlan.Work();
                b.sourceId=sourceId; b.workId=in.readUTF(); b.title=in.readUTF();
                if (legacyMd) {
                    if (!UUID.fromString(b.workId).toString().equalsIgnoreCase(b.workId)) return null;
                } else if (!isSafeId(b.workId, 160)) {
                    return null;
                }
                b.author=in.readUTF(); b.language=in.readUTF();
                String fmt=in.readUTF(), mode=in.readUTF(), direction=in.readUTF();
                int n=in.readInt();
                if (n<1 || n>10000 || !fmt.matches("epub|cbz") || !mode.matches("chapter|selection")
                        || !direction.matches("ltr|rtl")) return null;
                Set<String> keys=new LinkedHashSet<>();
                for (int i=0;i<n;i++) {
                    String group=in.readUTF(), id=in.readUTF();
                    if (legacyMd) {
                        if (!group.matches("lang:[a-zA-Z0-9_-]{1,32}") || !UUID.fromString(id).toString().equalsIgnoreCase(id)) return null;
                    } else if (!isSafeId(group, 64) || !isSafeId(id, 160)) {
                        return null;
                    }
                    ComicPlan.Chapter chapter=new ComicPlan.Chapter(id,group,in.readUTF(),i,Collections.emptyList(),0);
                    if (!keys.add(chapter.key())) return null;
                    b.chapters.add(chapter);
                }
                return in.read()==-1 ? new Resume(b,new ArrayList<>(keys),fmt,mode,direction) : null;
            } catch (IOException | IllegalArgumentException invalid) { return null; }
        }
    }

    private static boolean emptyManifest(File receipt) {
        byte[] empty="{\"version\":1,\"records\":[]}".getBytes(StandardCharsets.UTF_8);
        try {
            return receipt.isFile() && receipt.length()==empty.length &&
                    Arrays.equals(Files.readAllBytes(receipt.toPath()),empty);
        } catch(IOException e) { return false; }
    }

    // Reconcile the private archive move before offering export. Neither filenames
    // alone nor an uncommitted intent without matching bytes establish ownership.
    static List<Map<String,String>> recoverMoved(File root) throws IOException {
        File state=new File(root,"state"), intent=new File(state,"move");
        List<Map<String,String>> existing=recoverRecords(state);
        if (!new File(intent,"comic-receipts.json").isFile()) return existing;
        List<Map<String,String>> prepared=recoverRecords(intent);
        if (prepared.isEmpty()) throw new IOException("invalid archive move");
        if (prepared.equals(existing)) {
            clearMove(state);
            return existing;
        }
        if (existing.size()>=prepared.size() || !existing.equals(prepared.subList(0,existing.size())))
            throw new IOException("conflicting archive move");
        File out=new File(root,"out").getCanonicalFile();
        Set<String> verified=new HashSet<>();
        for (Map<String,String> rec:prepared.subList(existing.size(),prepared.size())) {
            File target=new File(rec.get("path"));
            if (!out.equals(target.getCanonicalFile().getParentFile()) || Files.isSymbolicLink(target.toPath())
                    || !target.getName().equals(rec.get("fileName"))) throw new IOException("invalid archive path");
            if (!target.exists()) return existing;
            if (verified.add(target.getAbsolutePath()) && !ComicPlan.sha256File(target).equals(rec.get("sha256")))
                throw new IOException("archive changed");
        }
        writeReceipts(state,prepared);
        clearMove(state);
        return prepared;
    }

    private static void clearMove(File state) {
        File intent=new File(state,"move");
        new File(intent,"comic-receipts.json").delete();
        intent.delete();
    }

    static void trimCache(File root, long budget) {
        synchronized (CACHE_LOCK) {
            if (cacheUsers != 0 || budget < 0 || Files.isSymbolicLink(root.toPath())) return;
            File[] dirs = root.listFiles();
            if (dirs == null) return;
            List<File> pages = new ArrayList<>();
            long size = 0;
            for (File dir : dirs) {
                if (!dir.getName().matches("[0-9a-f]{24}") || !dir.isDirectory()
                        || Files.isSymbolicLink(dir.toPath()) || !ownsCache(dir)) continue;
                File marker = new File(dir, CACHE_MARK);
                if (!marker.isFile() || marker.length() != 0 || Files.isSymbolicLink(marker.toPath())) continue;
                File[] files = dir.listFiles();
                if (files == null) continue;
                for (File page : files) {
                    if (!page.getName().matches("[0-9]{4,8}[.](jpg|png|webp)") || !page.isFile()
                            || Files.isSymbolicLink(page.toPath())) continue;
                    size += page.length();
                    pages.add(page);
                }
            }
            if (size <= budget) return;
            pages.sort(Comparator.comparingLong(page -> page.getParentFile().lastModified()));
            for (File page : pages) {
                if (size <= budget) break;
                long bytes = page.length();
                if (page.delete()) size -= bytes;
            }
        }
    }
    interface Listener {
        void onProgress(Snapshot s);
        default void chapterCompleted(String chapterKey, File publishedFile) {}
    }

    static final class Snapshot {
        public final String status, currentChapter;
        public final int completedPages, totalPages, failedPages;
        public final List<String> products, failures, doneChapterKeys;

        Snapshot(String status, String currentChapter, int completedPages, int totalPages,
                 int failedPages, List<String> products, List<String> failures, List<String> doneChapterKeys) {
            this.status = status;
            this.currentChapter = currentChapter;
            this.completedPages = completedPages;
            this.totalPages = totalPages;
            this.failedPages = failedPages;
            this.products = Collections.unmodifiableList(new ArrayList<>(products));
            this.failures = Collections.unmodifiableList(new ArrayList<>(failures));
            this.doneChapterKeys = Collections.unmodifiableList(new ArrayList<>(doneChapterKeys));
        }

        public String status() { return status; }
        public String currentChapter() { return currentChapter; }
        public int completedPages() { return completedPages; }
        public int totalPages() { return totalPages; }
        public int failedPages() { return failedPages; }
        public List<String> products() { return products; }
        public List<String> failures() { return failures; }
        public List<String> doneChapterKeys() { return doneChapterKeys; }
    }

    private final ComicSource source;
    private final ComicPlan.Work book;
    private final List<String> selectedKeys;
    private final String format, unitMode, direction;
    private final File outDir, cacheDir, stateDir;
    private final Listener listener;

    private final Object lock = new Object();
    private volatile boolean paused = false;
    private volatile boolean cancelled = false;
    private final ComicSource.CancelToken token = new ComicSource.CancelToken();

    private String status = "queued";
    private String currentChapter = "";
    private int completedPages = 0;
    private int totalPages = 0;
    private int failedPages = 0;
    private final List<String> products = new ArrayList<>();
    private final List<String> failures = new ArrayList<>();
    private final List<String> doneChapterKeys = new ArrayList<>();
    private final List<Map<String, String>> receipts = new ArrayList<>();

    ComicDownloadJob(ComicSource source, ComicPlan.Work book, List<String> selectedKeys,
                     String format, String unitMode, String direction,
                     File outDir, File cacheDir, File stateDir, Listener listener) {
        if (source == null || book == null || outDir == null || cacheDir == null || stateDir == null) {
            throw new IllegalArgumentException("null argument");
        }
        if (!"cbz".equals(format) && !"epub".equals(format)) throw new IllegalArgumentException("format");
        if (!"chapter".equals(unitMode) && !"selection".equals(unitMode)) throw new IllegalArgumentException("unitMode");
        this.source = source;
        this.book = book;
        this.selectedKeys = selectedKeys == null ? new ArrayList<>() : new ArrayList<>(selectedKeys);
        this.format = format;
        this.unitMode = unitMode;
        this.direction = direction == null ? book.direction : direction;
        this.outDir = outDir;
        this.cacheDir = cacheDir;
        this.stateDir = stateDir;
        this.listener = listener;
    }

    /** Starts job on a daemon worker thread. */
    Thread startAsync() {
        Thread t = new Thread(this::run, "comic-download-job");
        t.setDaemon(true);
        t.start();
        return t;
    }

    void setNetworkHeld(boolean held) {
        token.setHeld(held);
        emit();
    }

    void pause() {
        synchronized (lock) {
            if (!cancelled) {
                paused = true;
                token.setPaused(true);
                status = "paused";
                emit();
            }
        }
    }

    void resume() {
        synchronized (lock) {
            paused = false;
            token.setPaused(false);
            if ("paused".equals(status)) status = "downloading";
            lock.notifyAll();
        }
        emit();
    }

    void cancel() {
        Runnable disconnect;
        synchronized (lock) {
            cancelled = true;
            paused = false;
            disconnect = token.beginCancel();
            lock.notifyAll();
        }
        if (disconnect != null) {
            ComicResourceBudget.runAsyncCleanup(disconnect);
        }
    }

    public Snapshot snapshot() {
        synchronized (lock) { return snapshotLocked(); }
    }

    /** Read previously written receipts (for "already downloaded" detection and reopen history). */
    List<Map<String, String>> recoverRecords() {
        return recoverRecords(stateDir);
    }

    List<Map<String, String>> stagedRecords() {
        synchronized (lock) { return new ArrayList<>(receipts); }
    }

    static List<Map<String, String>> recoverRecords(File stateDir) {
        List<Map<String, String>> out = new ArrayList<>();
        File f = new File(stateDir, "comic-receipts.json");
        if (!f.isFile()) return out;
        try {
            Object root = ComicMangaDex.parseJson(new String(Files.readAllBytes(f.toPath()), StandardCharsets.UTF_8));
            if (root instanceof Map) {
                Object list = ((Map<?, ?>) root).get("records");
                if (list instanceof List) {
                    for (Object o : (List<?>) list) {
                        if (!(o instanceof Map)) continue;
                        Map<String, String> rec = new LinkedHashMap<>();
                        for (Map.Entry<?, ?> e : ((Map<?, ?>) o).entrySet()) {
                            if (e.getKey() != null && e.getValue() instanceof String) {
                                rec.put(String.valueOf(e.getKey()), (String) e.getValue());
                            }
                        }
                        if (rec.containsKey("chapterKey") && rec.containsKey("path")) out.add(rec);
                    }
                }
            }
        } catch (Exception ignored) {
            // Corrupt receipt file must never crash the caller.
        }
        return out;
    }

    public void run() {
        synchronized (CACHE_LOCK) { cacheUsers++; }
        try {
            runWithCache();
        } finally {
            synchronized (CACHE_LOCK) {
                cacheUsers--;
                if ("completed".equals(snapshot().status)) {
                    for (File dir : usedCaches) {
                        // Only verified archives make their input pages disposable.
                        try {
                            new File(dir, CACHE_MARK).createNewFile();
                            dir.setLastModified(System.currentTimeMillis());
                        } catch (IOException ignored) { /* leave unmarked storage alone */ }
                    }
                }
                trimCache(cacheDir, CACHE_BUDGET);
            }
        }
    }

    private void runWithCache() {
        List<Map<String, String>> recovered = recoverRecords();
        synchronized (lock) { receipts.addAll(recovered); }
        try {
            emit();
            if (selectedKeys.isEmpty()) {
                synchronized (lock) {
                    failures.add("未选择任何章节");
                    status = "failed";
                }
                return;
            }
            Map<String, ComicPlan.Chapter> byKey = new LinkedHashMap<>();
            for (ComicPlan.Chapter c : book.chapters) byKey.put(c.key(), c);

            Set<String> wanted = new LinkedHashSet<>(selectedKeys);
            List<String> orderedKeys = new ArrayList<>();
            for (ComicPlan.Chapter c : ComicPlan.defaultChapterOrder(book.chapters, book.groups)) {
                if (wanted.remove(c.key())) orderedKeys.add(c.key());
            }
            orderedKeys.addAll(wanted);

            synchronized (lock) { totalPages = 0; }
            List<ComicPlan.Chapter> readyChapters = new ArrayList<>();
            List<String> readyKeys = new ArrayList<>();
            Set<String> failedKeys = new HashSet<>();

            for (String key : orderedKeys) {
                checkpoint();
                ComicPlan.Chapter ch = byKey.get(key);
                String groupId, chapterId;
                if (ch != null) {
                    groupId = ch.groupId;
                    chapterId = ch.chapterId;
                } else {
                    int slash = key.indexOf('/');
                    if (slash < 0) {
                        synchronized (lock) {
                            failures.add("章节键无效: " + key);
                        }
                        failedKeys.add(key);
                        continue;
                    }
                    groupId = key.substring(0, slash);
                    chapterId = key.substring(slash + 1);
                }
                final String chapterLabel = ch != null ? ch.title : chapterId;
                synchronized (lock) {
                    currentChapter = chapterLabel;
                    status = "downloading";
                }
                emit();
                try {
                    List<ComicPlan.Page> pages = downloadChapter(groupId, chapterId);
                    ComicPlan.Chapter completeCh = new ComicPlan.Chapter(
                            chapterId, groupId,
                            chapterLabel,
                            ch != null ? ch.order : readyChapters.size() + 1, pages, 0);
                    readyChapters.add(completeCh);
                    readyKeys.add(completeCh.key());
                    if ("chapter".equals(unitMode)) {
                        packageAndPublish(Collections.singletonList(completeCh), completeCh.key());
                        synchronized (lock) { doneChapterKeys.add(completeCh.key()); }
                    }
                } catch (CancelledException e) {
                    throw e;
                } catch (Exception e) {
                    String code = e instanceof ComicSourceException ? ((ComicSourceException) e).code : "network_failed";
                    synchronized (lock) {
                        failedPages++;
                        failures.add(key + ": " + code + " - " + safeMsg(e));
                    }
                    failedKeys.add(key);
                    // A source-wide restriction also applies to the remaining chapters.
                    if ("copy_restricted".equals(code)) break;
                }
                emit();
            }

            synchronized (lock) {
                if (cancelled || token.isCancelled()) {
                    status = "cancelled";
                } else if ("selection".equals(unitMode)) {
                    if (failedKeys.isEmpty() && !readyChapters.isEmpty()) {
                        status = "packaging";
                    }
                }
            }
            if (!cancelled && !token.isCancelled() && "selection".equals(unitMode)
                    && failedKeys.isEmpty() && !readyChapters.isEmpty()) {
                emit();
                packageAndPublish(readyChapters, String.join(",", readyKeys));
                synchronized (lock) { doneChapterKeys.addAll(readyKeys); }
            }
            synchronized (lock) {
                if (cancelled || token.isCancelled()) {
                    status = "cancelled";
                } else if ("selection".equals(unitMode)) {
                    if (failedKeys.isEmpty() && !readyChapters.isEmpty()) status = "completed";
                    else status = products.isEmpty() ? "failed" : "partial_failed";
                } else {
                    if (failedKeys.isEmpty() && !readyChapters.isEmpty()) status = "completed";
                    else if (!doneChapterKeys.isEmpty()) status = "partial_failed";
                    else status = "failed";
                }
            }
        } catch (CancelledException e) {
            synchronized (lock) { status = "cancelled"; }
        } catch (Exception e) {
            synchronized (lock) {
                failures.add(safeMsg(e));
                status = doneChapterKeys.isEmpty() && products.isEmpty() ? "failed" : "partial_failed";
            }
        } finally {
            emit();
            persistReceiptsQuietly();
        }
    }

    /** Never throws: receipt persistence failure is recorded as a sanitized failure entry. */
    private void persistReceiptsQuietly() {
        try {
            writeReceipts();
        } catch (IOException e) {
            synchronized (lock) {
                String msg = "回执写入失败（" + e.getClass().getSimpleName() + "），重启后已下载标记可能需核对成品文件";
                if (!failures.contains(msg)) failures.add(msg);
            }
            emit();
        }
    }

    private static final class CancelledException extends Exception {}

    private void checkpoint() throws CancelledException {
        synchronized (lock) {
            while (paused && !cancelled && !token.isCancelled()) {
                try {
                    status = "paused";
                    lock.wait();
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                    cancelled = true;
                    token.cancel();
                }
            }
            if (cancelled || token.isCancelled()) throw new CancelledException();
            if ("paused".equals(status)) status = "downloading";
        }
    }

    static String chapterFingerprint(ComicSource source, ComicPlan.Work book, String groupId,
            String chapterId, List<ComicSource.PageSpec> specs) throws ComicSourceException {
        if (specs == null || specs.isEmpty()) {
            throw new ComicSourceException("missing_pages", "章节页面清单为空", false);
        }
        // Identity & ordinal verification BEFORE any fetchPage happens.
        for (int i = 0; i < specs.size(); i++) {
            ComicSource.PageSpec s = specs.get(i);
            if (s == null || s.ordinal != i + 1
                    || !source.id().equals(s.sourceId)
                    || !book.workId.equals(s.workId)
                    || !groupId.equals(s.groupId)
                    || !chapterId.equals(s.chapterId)
                    || s.pageId == null || s.pageId.isEmpty()
                    || s.url == null || s.url.isEmpty()) {
                throw new ComicSourceException("chapter_identity_mismatch",
                        "章节页面清单身份与请求不一致，拒绝下载", false);
            }
        }
        Integer declared = specs.get(0).totalDeclared;
        if (declared != null && declared > 0 && declared != specs.size()) {
            throw new ComicSourceException("missing_pages", "清单页数与来源声明不一致", false);
        }

        StringBuilder fpSeed = new StringBuilder("page-v4:");
        fpSeed.append(source.id()).append('|').append(book.workId).append('|')
                .append(groupId).append('|').append(chapterId).append('|');
        for (int i = 0; i < specs.size(); i++) {
            if (i > 0) fpSeed.append(',');
            ComicSource.PageSpec spec = specs.get(i);
            String page = spec.pageId;
            fpSeed.append(page.length()).append(':').append(page);
            // Some sources use ordinal IDs. Bind those to the path (including Komiic kid).
            try {
                java.net.URI uri = java.net.URI.create(spec.url);
                if (uri.getHost() == null || uri.getScheme() == null) throw new IllegalArgumentException();
                fpSeed.append('|').append(resourcePageId(chapterId, spec.ordinal, uri));
            } catch (IllegalArgumentException invalid) {
                throw new ComicSourceException("page_invalid", "页面资源地址无效", false);
            }
        }
        String fingerprint = sha256Hex(fpSeed.toString().getBytes(StandardCharsets.UTF_8)).substring(0, 24);
        return fingerprint;
    }

    // The reader and packager share immutable, atomically published page files.
    static File openReadingCache(File root, String fingerprint) throws IOException {
        synchronized (CACHE_LOCK) {
            File dir = new File(root, fingerprint);
            if (!fingerprint.matches("[0-9a-f]{24}") || Files.isSymbolicLink(dir.toPath()))
                throw new IOException("invalid cache directory");
            if (dir.mkdirs()) {
                new File(dir, CACHE_OWNER).createNewFile();
                new File(dir, CACHE_MARK).createNewFile();
            }
            if (!ownsCache(dir)) throw new IOException("unowned page cache");
            cacheUsers++;
            dir.setLastModified(System.currentTimeMillis());
            return dir;
        }
    }

    static void closeReadingCache(File dir) {
        synchronized (CACHE_LOCK) {
            cacheUsers--;
            trimCache(dir.getParentFile(), CACHE_BUDGET);
        }
    }

    private List<ComicPlan.Page> downloadChapter(String groupId, String chapterId) throws Exception {
        List<ComicSource.PageSpec> specs = source.getPages(book.workId, groupId, chapterId, token);
        String fingerprint = chapterFingerprint(source, book, groupId, chapterId, specs);
        File chCache = new File(cacheDir, fingerprint);
        if (Files.isSymbolicLink(chCache.toPath())) throw new IOException("invalid cache directory");
        synchronized (CACHE_LOCK) {
            if (chCache.mkdirs()) {
                new File(chCache, CACHE_OWNER).createNewFile();
            } else if (!chCache.isDirectory()) {
                throw new IOException("cannot create cache directory");
            }
            File marker = new File(chCache, CACHE_MARK);
            if (ownsCache(chCache) && marker.isFile() && marker.length() == 0 && !Files.isSymbolicLink(marker.toPath())) {
                Files.delete(marker.toPath());
            }
            if (ownsCache(chCache)) usedCaches.add(chCache);
        }

        synchronized (lock) { totalPages += specs.size(); }
        emit();

        ComicPlan.Page[] ordered = new ComicPlan.Page[specs.size()];
        ExecutorService pool = ComicResourceBudget.pagePool();
        AtomicReference<Exception> firstError = new AtomicReference<>();
        // Refill on any completion so a long chapter cannot queue ahead of every other job.
        CompletionService<Void> finished = new ExecutorCompletionService<>(pool);
        Set<Future<Void>> futures = new HashSet<>();
        try {
            int next = 0;
            while (next < specs.size() || !futures.isEmpty()) {
                if (next == specs.size() || futures.size() >= ComicResourceBudget.MAX_GLOBAL_PAGE_WORKERS
                        || firstError.get() != null) {
                    if (futures.isEmpty()) break;
                    try {
                        Future<Void> done = finished.take();
                        futures.remove(done);
                        done.get();
                    } catch (InterruptedException ie) {
                        Thread.currentThread().interrupt();
                        throw new CancelledException();
                    } catch (ExecutionException ee) {
                        firstError.compareAndSet(null, new IOException("漫画页面处理失败", ee.getCause()));
                    }
                    continue;
                }
                final int idx = next++;
                final ComicSource.PageSpec spec = specs.get(idx);
                futures.add(finished.submit(() -> {
                    boolean acquired = false;
                    try {
                        if (firstError.get() != null) return;
                        checkpoint();
                        File cached = null;
                        ComicImage.Info info = null;
                        String stem = String.format(Locale.ROOT, "%04d", spec.ordinal);
                        for (String ext : new String[]{".jpg", ".png", ".webp"}) {
                            File candidate = new File(chCache, stem + ext);
                            if (!candidate.isFile()) continue;
                            try {
                                ComicImage.Info verified = ComicImage.inspectWithWebp(candidate, 50_000_000L);
                                if (!verified.ext.equals(ext)) continue;
                                info = verified;
                                cached = candidate;
                                break;
                            } catch (IOException invalid) {
                                // Keep the previous copy until the verified replacement is ready.
                            }
                        }
                        if (cached == null) {
                            if (!ComicResourceBudget.acquirePagePermit(token::isCancelled)) {
                                throw new CancelledException();
                            }
                            acquired = true;
                            checkpoint();
                            File tmp = new File(chCache, String.format(Locale.ROOT, ".part-%04d-%s.tmp", spec.ordinal, UUID.randomUUID()));
                            try {
                                info = fetchToFileWithRetry(spec, tmp);
                                checkpoint();
                                File dst = new File(chCache, String.format(Locale.ROOT, "%04d%s", spec.ordinal, info.ext));
                                Files.move(tmp.toPath(), dst.toPath(), StandardCopyOption.REPLACE_EXISTING);
                                cached = dst;
                            } catch (ComicImage.BadImage e) {
                                throw new ComicSourceException("page_invalid", "图片校验失败（" + e.reason + "）", false);
                            } finally {
                                if (tmp.exists()) tmp.delete();
                            }
                        }
                        ordered[idx] = new ComicPlan.Page(spec.pageId, spec.ordinal, cached.getAbsolutePath(),
                                info.ext, info.width, info.height, info.size, info.sha256);
                        synchronized (lock) { completedPages++; }
                        emit();
                    } catch (Exception e) {
                        firstError.compareAndSet(null, e);
                    } finally {
                        if (acquired) ComicResourceBudget.releasePagePermit();
                    }
                }, null));
            }
        } finally {
            for (Future<?> f : futures) f.cancel(true);
        }
        Exception err = firstError.get();
        if (err != null) throw err;
        List<ComicPlan.Page> result = new ArrayList<>(ordered.length);
        for (ComicPlan.Page p : ordered) {
            if (p == null) throw new ComicSourceException("missing_pages", "章节部分页面未能完成下载", true);
            result.add(p);
        }
        return result;
    }

    private ComicImage.Info fetchToFileWithRetry(ComicSource.PageSpec spec, File dest) throws Exception {
        Exception last = null;
        for (int attempt = 0; attempt < 3; attempt++) {
            checkpoint();
            try {
                source.fetchPageToFile(spec, dest, token);
                if (cancelled || token.isCancelled()) throw new CancelledException();
                return ComicImage.inspectWithWebp(dest, 50_000_000L);
            } catch (ComicSourceException e) {
                if ("cancelled".equals(e.code)) {
                    cancelled = true;
                    throw new CancelledException();
                }
                last = e;
                if (!e.retryable || attempt == 2) throw e;
            } catch (CancelledException e) {
                throw e;
            } catch (Exception e) {
                last = e;
                if (attempt == 2) throw e;
            }
            try { Thread.sleep(80L * (attempt + 1)); }
            catch (InterruptedException e) { Thread.currentThread().interrupt(); }
        }
        throw last;
    }

    private byte[] fetchWithRetry(ComicSource.PageSpec spec) throws Exception {
        Exception last = null;
        for (int attempt = 0; attempt < 3; attempt++) {
            checkpoint();
            try {
                byte[] b = source.fetchPage(spec, token);
                if (cancelled || token.isCancelled()) throw new CancelledException();
                return b;
            } catch (ComicSourceException e) {
                if ("cancelled".equals(e.code)) {
                    cancelled = true;
                    throw new CancelledException();
                }
                last = e;
                if (!e.retryable || attempt == 2) throw e;
            } catch (CancelledException e) {
                throw e;
            } catch (Exception e) {
                last = e;
                if (attempt == 2) throw e;
            }
            try { Thread.sleep(80L * (attempt + 1)); }
            catch (InterruptedException e) { Thread.currentThread().interrupt(); }
        }
        throw last;
    }

    private void packageAndPublish(List<ComicPlan.Chapter> chapters, String chapterKeyForReceipt) throws Exception {
        checkpoint();
        String prevStatus;
        synchronized (lock) {
            prevStatus = status;
            status = "packaging";
        }
        emit();
        String stem = ComicPlan.cleanStem(chapters.size() == 1
                ? book.title + "_" + chapters.get(0).title
                : book.title);
        String ext = "." + format;
        if (!stateDir.isDirectory() && !stateDir.mkdirs() && !stateDir.isDirectory()) {
            throw new IOException("cannot create state dir");
        }
        if (!outDir.isDirectory() && !outDir.mkdirs() && !outDir.isDirectory()) {
            throw new IOException("cannot create output dir");
        }
        File stageDir = new File(stateDir, "stage-" + UUID.randomUUID());
        if (!stageDir.mkdirs()) throw new IOException("cannot create stage dir");
        File stage = new File(stageDir, stem + ext);
        ComicArchive.CancelCheck cancelCheck = () -> cancelled || token.isCancelled();
        ComicArchive.Progress progressCb = (done, total) -> { /* packaging progress already in status */ };
        try {
            if ("cbz".equals(format)) ComicArchive.writeCbz(chapters, stage, cancelCheck, progressCb);
            else ComicArchive.writeEpub(chapters, book.title, book.author, book.language, direction, stage, cancelCheck, progressCb);
            synchronized (lock) { status = "verifying"; }
            emit();
            if ("cbz".equals(format)) ComicArchive.verifyCbz(stage);
            else ComicArchive.verifyEpub(stage);
            if (cancelled || token.isCancelled()) throw new CancelledException();

            // Exclusive move without REPLACE_EXISTING; avoid collisions with " (n)".
            String sha = ComicPlan.sha256File(stage);
            File published = null;
            List<Map<String, String>> newReceipts = new ArrayList<>();
            for (int n = 0; n < 10000 && published == null; n++) {
                String name = stem + (n == 0 ? "" : " (" + n + ")") + ext;
                File candidate = new File(outDir, name);
                if (candidate.exists()) continue;
                newReceipts.clear();
                for (ComicPlan.Chapter ch : chapters) {
                    Map<String, String> rec = new LinkedHashMap<>();
                    rec.put("chapterKey", ch.key());
                    rec.put("sourceId", source.id());
                    rec.put("workId", book.workId);
                    rec.put("format", format);
                    rec.put("fileName", name);
                    rec.put("path", candidate.getAbsolutePath());
                    rec.put("sha256", sha);
                    newReceipts.add(rec);
                }
                List<Map<String,String>> prepared=stagedRecords();
                prepared.addAll(newReceipts);
                writeReceipts(new File(stateDir,"move"),prepared);
                try {
                    Files.move(stage.toPath(), candidate.toPath());
                    published = candidate;
                } catch (FileAlreadyExistsException conflict) {
                    // Try next candidate name.
                }
            }
            if (published == null) throw new IOException("too many filename conflicts");
            synchronized (lock) {
                status = prevStatus.equals("packaging") ? "downloading" : prevStatus;
                products.add(published.getAbsolutePath());
                receipts.addAll(newReceipts);
            }
            // Published products already exist on disk: receipt write failure must not
            // misclassify them as failed chapters; record a sanitized warning instead.
            persistReceiptsQuietly();
            emit();
            if (listener != null) listener.chapterCompleted(chapterKeyForReceipt, published);
        } catch (Exception e) {
            if (cancelled || token.isCancelled() || (e.getMessage() != null && e.getMessage().contains("cancelled"))) {
                throw new CancelledException();
            }
            throw e;
        } finally {
            stage.delete();
            File[] leftovers = stageDir.listFiles();
            if (leftovers != null) for (File f : leftovers) f.delete();
            stageDir.delete();
        }
    }

    private void writeReceipts() throws IOException {
        synchronized (lock) {
            writeReceipts(stateDir, receipts);
            clearMove(stateDir);
        }
    }

    static void writeReceipts(File stateDir, List<Map<String, String>> receipts) throws IOException {
        if (!stateDir.isDirectory() && !stateDir.mkdirs() && !stateDir.isDirectory()) {
            throw new IOException("cannot create state dir");
        }
        StringBuilder sb = new StringBuilder("{\"version\":1,\"records\":[");
        for (int i = 0; i < receipts.size(); i++) {
            if (i > 0) sb.append(',');
            Map<String, String> r = receipts.get(i);
            sb.append('{');
            String[] keys = {"chapterKey", "sourceId", "workId", "format", "fileName", "path", "sha256"};
            for (int k = 0; k < keys.length; k++) {
                if (k > 0) sb.append(',');
                sb.append('"').append(keys[k]).append("\":\"").append(jsonEscape(r.get(keys[k]))).append('"');
            }
            sb.append('}');
        }
        sb.append("]}");
        File tmp = new File(stateDir, ".comic-receipts.tmp");
        try {
            try (FileOutputStream stream = new FileOutputStream(tmp)) {
                stream.write(sb.toString().getBytes(StandardCharsets.UTF_8));
                stream.getFD().sync();
            }
            try {
                Files.move(tmp.toPath(), new File(stateDir, "comic-receipts.json").toPath(),
                        StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
            } catch (AtomicMoveNotSupportedException e) {
                Files.move(tmp.toPath(), new File(stateDir, "comic-receipts.json").toPath(), StandardCopyOption.REPLACE_EXISTING);
            }
        } catch (IOException failure) {
            try { Files.deleteIfExists(tmp.toPath()); } catch (IOException ignored) {}
            throw failure;
        }
    }

    private static String jsonEscape(String s) {
        if (s == null) return "";
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            switch (c) {
                case '"': sb.append("\\\""); break;
                case '\\': sb.append("\\\\"); break;
                case '\n': sb.append("\\n"); break;
                case '\r': sb.append("\\r"); break;
                case '\t': sb.append("\\t"); break;
                default:
                    if (c < 0x20) sb.append(String.format(Locale.ROOT, "\\u%04x", (int) c));
                    else sb.append(c);
            }
        }
        return sb.toString();
    }

    private void emit() {
        Snapshot snap = snapshot();
        if (listener != null) listener.onProgress(snap);
    }

    private Snapshot snapshotLocked() {
        String visible = "downloading".equals(status) && token.held() ? "net_held" : status;
        return new Snapshot(visible, currentChapter, completedPages, totalPages, failedPages,
                products, failures, doneChapterKeys);
    }

    private static String safeMsg(Throwable t) {
        String m = t.getMessage();
        return m == null || m.isEmpty() ? t.getClass().getSimpleName() : m;
    }

    private static String queryName(String field) {
        int eq = field.indexOf('=');
        String raw = eq < 0 ? field : field.substring(0, eq);
        try {
            return java.net.URLDecoder.decode(raw.replace("+", "%2B"), "UTF-8");
        } catch (java.io.UnsupportedEncodingException impossible) {
            throw new AssertionError(impossible);
        }
    }

    // Shared by downloads and reading via chapterFingerprint. Never persist signed query strings.
    static String resourcePageId(String chapter, int ordinal, java.net.URI uri) {
        String scheme = uri.getScheme().toLowerCase(Locale.ROOT);
        int port = uri.getPort();
        if (port == -1) port = "https".equals(scheme) ? 443 : 80;
        String resource = "page-v4:" + scheme + "://" + uri.getHost().toLowerCase(Locale.ROOT)
                + ":" + port + uri.getRawPath();
        String query = uri.getRawQuery();
        if (query != null) {
            String[] parts = query.split("&", -1);
            Set<String> names = new HashSet<>();
            for (String part : parts) names.add(queryName(part).toLowerCase(Locale.ROOT));
            boolean sas = names.contains("sig") && names.contains("sv") && names.contains("se");
            boolean aws = names.contains("x-amz-signature") && names.contains("x-amz-credential");
            List<String> fields = new ArrayList<>();
            for (String field : parts) {
                String name = queryName(field).toLowerCase(Locale.ROOT);
                if (name.matches("token|sig|sign|signature|expires|security-token|access_token|auth_key")
                        || (sas && name.matches("se|sp|sv|sr|st|spr|sip"))
                        || (aws && name.matches("x-amz-(signature|credential|date|algorithm|expires|signedheaders|security-token)")))
                    continue;
                // Keep wire spelling and order, including differently escaped aliases of a repeated key.
                fields.add(field);
            }
            if (!fields.isEmpty()) resource += "?" + String.join("&", fields);
        }
        String hash = sha256Hex(resource.getBytes(StandardCharsets.UTF_8)).substring(0, 24);
        return String.format(Locale.ROOT, "%s-%03d-%s", chapter, ordinal, hash);
    }

    private static String sha256Hex(byte[] data) {
        try {
            byte[] h = MessageDigest.getInstance("SHA-256").digest(data);
            StringBuilder sb = new StringBuilder();
            for (byte b : h) sb.append(String.format(Locale.ROOT, "%02x", b & 255));
            return sb.toString();
        } catch (Exception e) {
            throw new AssertionError(e);
        }
    }
}
