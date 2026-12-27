package app.link.mobile;

import android.content.Context;
import java.io.*;
import java.net.*;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import java.util.function.BooleanSupplier;

/** No outgoing requests. Each transfer has one deterministic three-byte body. */
public final class GeneralManagerChecks {
    static final CountDownLatch reading = new CountDownLatch(1), releaseRead = new CountDownLatch(1);
    static final CountDownLatch saving = new CountDownLatch(1), releaseSave = new CountDownLatch(1);
    static final CountDownLatch unbound = new CountDownLatch(1), disconnected = new CountDownLatch(1);
    static final CountDownLatch closing = new CountDownLatch(1), finishClosing = new CountDownLatch(1);
    static final CountDownLatch dedupEntered = new CountDownLatch(1), dedupRelease = new CountDownLatch(1);
    static final CountDownLatch conflictEntered = new CountDownLatch(1), conflictRelease = new CountDownLatch(1);
    static final AtomicInteger dedupOpens = new AtomicInteger();
    static final BlockingQueue<String> starts = new LinkedBlockingQueue<>();
    static final Semaphore budgetGate = new Semaphore(0);
    static final AtomicInteger requests = new AtomicInteger();
    static final AtomicBoolean sampleFirstAttempt = new AtomicBoolean();

    static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
    }

    static void await(BooleanSupplier done, String label) throws Exception {
        long end = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        while (!done.getAsBoolean()) {
            check(System.nanoTime() < end, label);
            Thread.sleep(5);
        }
    }

    static GeneralDownloadManager.Task row(GeneralDownloadManager manager, String id) {
        return manager.snapshot().stream().filter(t -> t.id.equals(id)).findFirst().orElseThrow();
    }

    static class Source extends HttpURLConnection {
        final int attempt = requests.incrementAndGet();
        Source(URL url) { super(url); }
        public void connect() {}
        public boolean usingProxy() { return false; }
        public void disconnect() {
            if (url.getPath().equals("/wifi") && unbound.getCount() == 0) disconnected.countDown();
        }
        public int getResponseCode() { return url.getPath().equals("/redirect") ? 302 : 200; }
        public long getContentLengthLong() { return 3; }
        public String getHeaderField(String name) {
            return "Location".equals(name) ? "https://192.168.1.2/test" : null;
        }
        public InputStream getInputStream() throws IOException {
            if (url.getPath().equals("/dedup-conflict")) {
                conflictEntered.countDown();
                try { conflictRelease.await(8, TimeUnit.SECONDS); }
                catch (InterruptedException e) { throw new InterruptedIOException("conflict interrupted"); }
            }
            if (url.getPath().equals("/dedup-live")) {
                dedupOpens.incrementAndGet();
                dedupEntered.countDown();
                try {
                    while (!dedupRelease.await(200, TimeUnit.MILLISECONDS)) {
                        if (Thread.currentThread().isInterrupted())
                            throw new InterruptedIOException("dedup interrupted");
                    }
                } catch (InterruptedException e) {
                    Thread.currentThread().interrupt();
                    throw new InterruptedIOException("dedup interrupted");
                }
            }
            if (url.getPath().startsWith("/budget")) {
                starts.add(url.getPath());
                try { check(budgetGate.tryAcquire(6, TimeUnit.SECONDS), "budget gate timeout"); }
                catch (InterruptedException e) { throw new InterruptedIOException(); }
            }
            if (url.getPath().equals("/wifi") && unbound.getCount() > 0) {
                unbound.countDown();
                try { check(disconnected.await(5, TimeUnit.SECONDS), "old network still in use"); }
                catch (InterruptedException e) { throw new InterruptedIOException(); }
                throw new IOException("policy changed");
            }
            if (url.getPath().equals("/closing")) {
                closing.countDown();
                try { check(finishClosing.await(5, TimeUnit.SECONDS), "shutdown timeout"); }
                catch (InterruptedException e) { throw new InterruptedIOException(); }
                throw new IOException("shutdown");
            }
            if (url.getPath().equals("/sample.mp4") && sampleFirstAttempt.compareAndSet(false, true)) {
                reading.countDown();
                try { check(releaseRead.await(6, TimeUnit.SECONDS), "read timeout"); }
                catch (InterruptedException e) { throw new InterruptedIOException(); }
                throw new IOException("pause disconnected old worker");
            }
            return new ByteArrayInputStream(PublicationChecks.DATA);
        }
    }

    public static void main(String[] args) throws Exception {
        URL.setURLStreamHandlerFactory(scheme -> !"https".equals(scheme) ? null : new URLStreamHandler() {
            protected URLConnection openConnection(URL url) { return new Source(url); }
        });
        Context context = new Context(new File(args[0]));
        TransferWakeLock cpu = new TransferWakeLock(context, "fixture");
        android.os.PowerManager.WakeLock lock = android.os.PowerManager.last;
        cpu.update(false);
        cpu.update(true);
        cpu.update(true);
        check(!lock.counted && lock.acquisitions == 1 && lock.timeout > 0, "unbounded CPU lease");
        android.os.SystemClock.now += lock.timeout / 2;
        cpu.update(true);
        check(lock.acquisitions == 2 && lock.held, "lease renewal");
        cpu.update(false);
        cpu.update(false);
        check(lock.releases == 1 && !lock.held, "idle wake lock leaked");
        cpu.update(false, true);
        check(!lock.held, "offline submission must not wake device");
        cpu.update(true);
        cpu.update(false, true);
        int grace = lock.acquisitions;
        check(lock.held && lock.timeout == TransferWakeLock.RECONNECT_GRACE, "missing reconnection grace");
        android.os.SystemClock.now += TransferWakeLock.RECONNECT_GRACE - 1;
        cpu.update(false, true);
        check(lock.acquisitions == grace, "network callback extended grace indefinitely");
        android.os.SystemClock.now++;
        cpu.update(false, true);
        check(!lock.held, "held CPU during prolonged outage");
        cpu.update(true);
        cpu.update(false, true);
        cpu.update(true);
        check(lock.timeout > TransferWakeLock.RECONNECT_GRACE, "short lease after recovery");
        cpu.update(false);
        check(!lock.held, "service exit did not release lock");
        android.os.SystemClock.now = 500;
        GeneralDownloadManager m = GeneralDownloadManager.tryAcquire(context);
        m.setMaxConcurrent(1);
        int beforeSample = requests.get();
        String id = m.create("https://example.org/sample.mp4", null, 1, "");
        List<String> ids = Collections.singletonList(id);
        GeneralDownloadManager.Task t = row(m, id);
        try {
            check(reading.await(5, TimeUnit.SECONDS), "first read");
            GeneralDownloadManager secondOwner = GeneralDownloadManager.tryAcquire(context);
            check(secondOwner == m, "overlapping activities must share one writer");
            secondOwner.shutdown();
            m.pause(ids);
            m.resume(ids);
            m.resume(ids);
            check(requests.get() == beforeSample + 1, "second worker started before cleanup");
            releaseRead.countDown();
            check(saving.await(5, TimeUnit.SECONDS), "deferred resume did not publish");
            check(requests.get() == beforeSample + 2, "only one resume");
            m.cancel(ids);
            m.remove(id, false);
            check(row(m, id).status.equals("saving"), "save protected from cancel and removal");
            GeneralDownloadManager.Task parallel = row(m, m.create("https://example.org/parallel", null, 1, ""));
            await(() -> parallel.status.equals("saving"), "publisher occupied the only network slot");
            GeneralDownloadManager.Task capped = row(m, m.create("https://example.org/capped", null, 1, ""));
            check(capped.status.equals("queued"), "unbounded publish backlog");
            releaseSave.countDown();
            await(() -> capped.status.equals("completed") && capped.worker == null, "backlog did not drain");

            if (GeneralTransferService.current != null) GeneralTransferService.current.tick(999);
            GeneralTransferService.deny = true;
            GeneralDownloadManager.Task denied = row(m, m.create("https://example.org/denied", null, 1, ""));
            check(denied.status.equals("queued") && !denied.reserved, "foreground denial keeps task queued without worker");
            int reqAtDeny = requests.get();
            // Automatic pump from another task during cooldown must not spin startForegroundService.
            m.create("https://example.org/denied2", null, 1, "");
            check(requests.get() == reqAtDeny && denied.status.equals("queued"), "cooldown must suppress pump retry after denial");
            GeneralTransferService.deny = false;
            android.os.SystemClock.now += 31_000L;
            m.retryForeground();
            await(() -> row(m, denied.id).status.equals("completed") && row(m, denied.id).worker == null, "denied task resumes after cooldown");
            await(() -> t.worker == null && t.status.equals("completed"), "completion");
            check(t.productUri.equals(PublicationChecks.URI), "URI confused with filename");
            check(t.filename.equals("sample (1).mp4"), "renamed display name");
            check(t.actualSha256.length() == 64, "digest lost");
            check(m.productForOpen(id).equals(t.productUri), "open URI");
            check(context.prefs.getString("pub." + id + ".uri", "").equals(t.productUri), "clobbered index");

            GeneralStore.blockInsert = true;
            String retry = m.create("https://example.org/second.mp4", null, 1, "");
            GeneralDownloadManager.Task r = row(m, retry);
            await(() -> r.status.equals("failed") && r.worker == null, "failed insert");
            int before = requests.get();
            GeneralStore.blockInsert = false;
            m.resume(Collections.singletonList(retry));
            await(() -> r.status.equals("completed") && r.worker == null, "local retry");
            check(requests.get() == before, "publish retry redownloaded the file");
            int redirects = requests.get();
            GeneralDownloadManager.Task blocked = row(m, m.create("https://example.org/redirect", null, 1, ""));
            await(() -> blocked.status.equals("failed") && blocked.worker == null, "private redirect");
            check(requests.get() == redirects + 1, "opened nonpublic redirect");

            GeneralDownloadManager.Task wifi = row(m, m.create("https://example.org/wifi", null, 1, ""));
            check(unbound.await(5, TimeUnit.SECONDS), "default network read");
            m.setWifiOnly(true);
            await(() -> wifi.status.equals("completed") && wifi.worker == null, "wifi rebind");
            check(android.net.Network.bound.get() == 1 && disconnected.getCount() == 0, "not bound to Wi-Fi");

            GeneralDownloadManager.Session stale = GeneralTransferService.current;
            check(stale.tick(500) == null, "idle foreground did not detach");
            android.net.NetworkCapabilities.online = false;
            GeneralDownloadManager.Task offline = row(m, m.create("https://example.org/offline", null, 1, ""));
            await(() -> offline.status.equals("waiting") && offline.worker == null, "offline still holds worker");
            GeneralDownloadManager.Task manual = row(m, m.create("https://example.org/manual", null, 1, ""));
            await(() -> manual.status.equals("waiting") && manual.worker == null, "offline queue blocked");
            m.pause(List.of(manual.id));
            stale.pauseTransfers();
            stale.stop("late destroy");
            GeneralDownloadManager.Session live = GeneralTransferService.current;
            check(live.tick(1000).waiting == 1, "waiting lost or manual pause scheduled");
            android.net.NetworkCapabilities.online = true;
            android.net.NetworkCapabilities.metered = true;
            check(live.tick(2000).waiting == 1, "policy hold");
            check(live.tick(1000000).waiting == 1, "policy must not time out");
            android.net.NetworkCapabilities.metered = false;
            live.tick(1001000);
            await(() -> offline.status.equals("completed") && offline.worker == null, "network did not resume");
            check(manual.status.equals("paused"), "manual pause overwritten by network");
            android.net.NetworkCapabilities.online = false;
            m.resume(List.of(manual.id));
            await(() -> manual.status.equals("waiting") && manual.worker == null, "second wait");
            check(live.tick(manual.waitingSince + GeneralDownloadManager.WAIT_LIMIT_MS) == null && manual.status.equals("paused"),
                    "offline deadline should pause and detach");
            m.resume(List.of(manual.id));
            await(() -> manual.status.equals("waiting") && manual.worker == null, "notification setup");
            GeneralDownloadManager.Session notice = GeneralTransferService.current;
            notice.pauseTransfers();
            android.net.NetworkCapabilities.online = true;
            check(notice.tick(3000) == null && manual.status.equals("paused"), "notification pause resumed");
            GeneralDownloadManager.Task first = row(m, m.create("https://example.org/budget1", null, 1, ""));
            check("/budget1".equals(starts.poll(3, TimeUnit.SECONDS)), "first network slot");
            GeneralDownloadManager.Task fifo = row(m, m.create("https://example.org/budget2", null, 1, ""));
            GeneralDownloadManager.Task priority = row(m, m.create("https://example.org/budget3", null, 1, ""));
            m.setPriority(priority.id, 2);
            check(starts.isEmpty() && fifo.status.equals("queued"), "priority must not preempt");
            m.setMaxConcurrent(2);
            check("/budget3".equals(starts.poll(3, TimeUnit.SECONDS)), "priority or live budget increase lost");
            m.setMaxConcurrent(1);
            budgetGate.release();
            await(() -> first.worker == null || priority.worker == null, "first budget release");
            check(starts.isEmpty() && fifo.status.equals("queued"), "budget decrease overcommitted");
            budgetGate.release();
            check("/budget2".equals(starts.poll(3, TimeUnit.SECONDS)), "remaining queued task starved");
            budgetGate.release();
            await(() -> fifo.status.equals("completed") && fifo.worker == null, "budget drain");
            GeneralDownloadManager.ImportResult mixed=m.importBatch(
                "https://example.org/part).\ninvalid\nhttps://example.org/part).");
            check(mixed.added==1 && mixed.skipped==1 && mixed.remaining.equals("invalid"),"invalid draft retained");
            await(()->m.snapshot().stream().anyMatch(task->task.url.endsWith("part).") && task.status.equals("completed")
                    && task.worker==null),"signed suffix retained");

            // P0 dedup: same URL submitted repeatedly or concurrently must never create parallel tasks.
            m.setMaxConcurrent(1);
            String dedupUrl = "https://example.org/dedup-live?part=1";
            int sizeBeforeDedup = m.snapshot().size();
            String dedupId = m.create(dedupUrl, null, 1, "");
            check(dedupEntered.await(5, TimeUnit.SECONDS), "dedup task entered running read");
            for (int i = 0; i < 3; i++) {
                check(dedupId.equals(m.create(dedupUrl, null, 1, "")), "running duplicate create changed ID");
                check(dedupId.equals(m.create("HTTPS://EXAMPLE.ORG:443/dedup-live?part=1", null, 1, "")),
                        "normalized duplicate create changed ID");
            }
            ExecutorService submitters = Executors.newFixedThreadPool(4);
            try {
                List<Future<String>> futures = new ArrayList<>();
                for (int i = 0; i < 4; i++) {
                    futures.add(submitters.submit(() -> m.create(dedupUrl, null, 1, "")));
                }
                for (Future<String> f : futures) {
                    check(dedupId.equals(f.get(5, TimeUnit.SECONDS)), "concurrent duplicate create changed ID");
                }
            } finally {
                submitters.shutdownNow();
            }
            check(m.snapshot().size() == sizeBeforeDedup + 1, "duplicate create added task rows");
            check(dedupOpens.get() == 1, "duplicate create opened extra network streams");

            // Different query string is a different task identity.
            String queryPeerId = m.create(dedupUrl + "&copy=1", null, 1, "");
            check(!dedupId.equals(queryPeerId), "different query must stay distinct tasks");

            // Explicit create on a paused task reuses its ID and resumes it rather than duplicating it.
            GeneralDownloadManager.Task pauseTarget = row(m, dedupId);
            m.pause(List.of(dedupId, queryPeerId));
            GeneralDownloadManager.Task peerRow = row(m, queryPeerId);
            await(() -> !pauseTarget.reserved && !peerRow.reserved
                    && (peerRow.status.equals("paused") || peerRow.status.equals("completed")),
                    "dedup workers released after pause");
            int pausedSize = m.snapshot().size();
            check(dedupId.equals(m.create(dedupUrl, null, 1, "")), "paused create must reuse ID");
            check(m.snapshot().size() == pausedSize, "paused create added task row");
            dedupRelease.countDown();
            await(() -> pauseTarget.status.equals("completed") && pauseTarget.worker == null, "dedup task completed");

            // Expected SHA-256 conflict on a non-active task must be reported without creating a row.
            String conflictUrl = "https://example.org/dedup-conflict";
            String conflictId = m.create(conflictUrl, null, 1,
                    "0000000000000000000000000000000000000000000000000000000000000000");
            check(conflictEntered.await(5, TimeUnit.SECONDS), "conflict task entered read");
            m.pause(Collections.singletonList(conflictId));
            GeneralDownloadManager.Task conflictTask = row(m, conflictId);
            await(() -> !conflictTask.reserved && conflictTask.status.equals("paused"), "conflict task paused");
            int conflictSizeBefore = m.snapshot().size();
            boolean conflictRejected = false;
            try {
                m.create(conflictUrl, null, 1,
                        "1111111111111111111111111111111111111111111111111111111111111111");
            } catch (IOException expectedConflict) {
                conflictRejected = expectedConflict.getMessage() != null
                        && expectedConflict.getMessage().contains("冲突");
            }
            check(conflictRejected, "conflicting expectedSha256 must be rejected");
            check(m.snapshot().size() == conflictSizeBefore, "rejected conflict must not add a row");
            conflictRelease.countDown();
            m.remove(conflictId, false);
            m.setMaxConcurrent(2);
            m.resume(Collections.singletonList(queryPeerId));
            await(() -> peerRow.status.equals("completed") && !peerRow.reserved, "query peer completed");
            m.remove(queryPeerId, false);

            // Completed tasks keep the existing explicit re-download behavior (new row, old record preserved).
            String doneUrl = row(m, id).url;
            int beforeRedownload = m.snapshot().size();
            String redownloadId = m.create(doneUrl, null, 1, "");
            check(!id.equals(redownloadId), "completed task must not be overwritten by new create");
            GeneralDownloadManager.Task redownloadRow = row(m, redownloadId);
            await(() -> redownloadRow.status.equals("completed") && redownloadRow.worker == null,
                    "explicit re-download completed");
            check(m.snapshot().size() == beforeRedownload + 1 && row(m, id).status.equals("completed"),
                    "explicit re-download removed original record");
            m.remove(redownloadId, true);

            // importBatch skips both queued/live URLs and input-internal duplicates, and counts only new rows.
            String newBatchUrl = "https://example.org/import-new-" + System.nanoTime();
            GeneralDownloadManager.ImportResult dedupBatch = m.importBatch(
                dedupUrl + "\n" + newBatchUrl + "\n" + newBatchUrl + "\nhttp://not-https.invalid/plain");
            check(dedupBatch.added == 1 && dedupBatch.skipped == 2, "importBatch skip counts wrong");
            check(dedupBatch.remaining.equals("http://not-https.invalid/plain"), "importBatch invalid line retained");
            long newBatchCount = m.snapshot().stream().filter(task -> newBatchUrl.equals(task.url)).count();
            check(newBatchCount == 1, "importBatch created duplicate new URL rows");
            GeneralDownloadManager.ImportResult immediateAgain = m.importBatch(newBatchUrl);
            check(immediateAgain.added == 0 && immediateAgain.skipped == 1, "immediate repeat importBatch not skipped");
            await(() -> m.snapshot().stream().anyMatch(task -> newBatchUrl.equals(task.url)
                    && task.status.equals("completed") && !task.reserved), "import-new batch task completed");
            m.setEnabled(false);
            try {
                m.create("https://example.org/blocked", null, 1, "");
                throw new AssertionError("disabled manager accepted a task");
            } catch (IOException expected) {}
            m.setEnabled(true);
            m.create("https://example.org/closing", null, 1, "");
            check(closing.await(5, TimeUnit.SECONDS), "last read");
            m.shutdown();
            GeneralDownloadManager reopened = GeneralDownloadManager.tryAcquire(context);
            check(reopened == m, "Activity exit stopped the foreground writer");
            reopened.shutdown();
            GeneralTransferService.current.stop("timeout");
            check(GeneralDownloadManager.tryAcquire(context) == null, "overlapping writer generations");
        } finally {
            releaseRead.countDown();
            releaseSave.countDown();
            dedupRelease.countDown();
            budgetGate.release(3);
            finishClosing.countDown();
            m.shutdown();
        }

        Path base = context.getFilesDir().toPath().resolve("general-transfers");
        Path bad = Files.createDirectories(base.resolve("bad")).resolve("task.properties");
        Files.writeString(bad, "done=not-a-number");
        Path pending = Files.createDirectories(base.resolve("queued")).resolve("task.properties");
        Path rejoin = Files.createDirectories(base.resolve("rejoin")).resolve("task.properties");
        String exact = "https://example.org/rejoin?fixture=unique";
        Files.writeString(rejoin, "status=running\nsourceHash=" + RangeFile.hash(exact));
        for (String key : List.of("hint", "shortPart", "wrongSource", "brokenMeta")) {
            Path dir = Files.createDirectories(base.resolve(key));
            String hash = RangeFile.hash("https://example.org/" + key);
            Files.writeString(dir.resolve("task.properties"), "status=running\nsourceHash=" + hash);
            Files.write(dir.resolve("primary"), new byte[key.equals("shortPart") ? 2 : 7]);
            try (DataOutputStream out = new DataOutputStream(Files.newOutputStream(dir.resolve("primary.gen-meta")))) {
                out.writeUTF(key.equals("wrongSource") ? RangeFile.hash(exact) : hash);
                out.writeUTF("\"fixture\"");
                out.writeLong(20);
                out.writeLong(5);
                out.writeUTF(hash);
                if (!key.equals("brokenMeta")) out.writeUTF(Base64.getEncoder().encodeToString(RangeFile.digest().digest(new byte[5])));
            }
        }
        Path encrypted = Files.createDirectories(base.resolve("secured")).resolve("task.properties");
        String privateUrl="https://example.org/private";
        String sealed=ResumeLink.seal("general:secured",privateUrl);
        Files.writeString(encrypted,"status=paused\nsealed="+sealed+"\nsourceHash="+RangeFile.hash(privateUrl));
        context.prefs.edit().putBoolean("rememberLinks", true).apply();
        Files.writeString(pending, "status=queued\nurl=https://fixture.invalid/?secret=private");
        // Simulate process loss just after publication index commit, before task properties save.
        Path meta = base.resolve(id).resolve("task.properties");
        Files.writeString(meta, "status=saving");
        GeneralDownloadManager[] acquired = new GeneralDownloadManager[1];
        await(() -> (acquired[0] = GeneralDownloadManager.tryAcquire(context)) != null, "writer teardown");
        GeneralDownloadManager restored = acquired[0];
        try {
            check(row(restored,"secured").url.equals(privateUrl), "opt-in restores authenticated URL");
            GeneralDownloadManager.Task hint = row(restored, "hint");
            check(hint.displayDone() == 5 && hint.displaySize() == 20 && hint.needsLink(), "bounded checkpoint preview");
            check(hint.done == 0 && hint.size == -1 && hint.status.equals("paused"), "preview cannot change transfer state");
            for (String key : List.of("shortPart", "wrongSource", "brokenMeta")) {
                check(row(restored, key).displayDone() == 0, "reject invalid checkpoint preview " + key);
            }
            restored.setRememberLinks(false);
            check(!Files.readString(encrypted).contains("sealed") && !Files.readString(encrypted).contains(privateUrl), "revoke removes secrets");
            check(row(restored, id).status.equals("completed"), "unreconciled commit");
            check(row(restored, id).productUri.equals(PublicationChecks.URI), "missing URI on restart");
            check(row(restored, "queued").status.equals("paused"), "stuck queue");
            check(!Files.readString(pending).contains("private") && row(restored,"queued").needsLink(), "legacy plaintext removed");
            check(Files.exists(bad) && !restored.takePersistenceError().isEmpty(), "bad row isolation");
            GeneralDownloadManager.Task prior = row(restored, "rejoin");
            check(prior.needsLink() && prior.status.equals("paused"), "cold start needs original link");
            int beforeNeedsLinkImport = restored.snapshot().size();
            GeneralDownloadManager.ImportResult needsLinkBatch = restored.importBatch(exact + "\n" + exact);
            check(needsLinkBatch.added == 0 && needsLinkBatch.skipped == 2
                    && restored.snapshot().size() == beforeNeedsLinkImport,
                    "cold-start needsLink sourceHash skipped in importBatch");
            int count = restored.snapshot().size();
            check(restored.create(exact, null, 1, "").equals(prior.id), "rejoin changed ID");
            await(() -> prior.status.equals("completed") && prior.worker == null, "rejoin completion");
            check(restored.snapshot().size() == count && prior.actualSha256.equals(t.actualSha256)
                    && !Files.readString(rejoin).contains("fixture=unique"), "rejoin privacy and digest");
            System.out.println("PASS manager: rapid resume, publication, local retry, index, restart, corrupt row, network policy, ownership");
        } finally {
            if (GeneralTransferService.current != null) GeneralTransferService.current.tick(999);
            restored.shutdown();
        }
    }
}

// Only the Android provider is replaced. The real journal performs insertion, copy and commit.
final class GeneralStore extends PublicationChecks {
    static volatile boolean blockInsert;
    final File folder;
    final Context context;
    final String key;
    GeneralStore(Context c, String id) {
        context = c;
        key = "pub." + id;
        folder = new File(c.getFilesDir(), "general-transfers/" + id);
        fault = "";
    }
    @Override public String insert(Publication p) throws IOException {
        if (blockInsert) throw new IOException("simulated storage error");
        GeneralManagerChecks.saving.countDown();
        try {
            if (!GeneralManagerChecks.releaseSave.await(5, TimeUnit.SECONDS)) throw new IOException("queue blocked");
        } catch (InterruptedException e) { throw new IOException(e); }
        return super.insert(p);
    }
    @Override public boolean index(String uri, String name) {
        if (!super.index(uri, name)) return false;
        context.prefs.putString(key + ".uri", uri).putString(key + ".name", name);
        return true;
    }
    String publishedUri() { return context.prefs.getString(key + ".uri", null); }
    String publishedName() { return context.prefs.getString(key + ".name", null); }
    String findLegacyProduct(String name, long size) { return null; }
}
