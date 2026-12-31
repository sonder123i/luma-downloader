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
    static final CountDownLatch firstByte = new CountDownLatch(1);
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
            if ("ETag".equals(name) && url.getPath().equals("/early-pause")) return "\"fixture\"";
            return "Location".equals(name) ? "https://192.168.1.2/test" : null;
        }
        public InputStream getInputStream() throws IOException {
            if (url.getPath().equals("/early-pause")) return new InputStream() {
                boolean sent;
                public int read() { throw new AssertionError("unexpected single byte read"); }
                public int read(byte[] b, int off, int len) throws IOException {
                    if (!sent) { sent = true; b[off] = 1; return 1; }
                    firstByte.countDown();
                    try { Thread.sleep(5000); }
                    catch (InterruptedException stopped) { throw new InterruptedIOException(); }
                    throw new AssertionError("pause did not interrupt read");
                }
            };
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
            if (url.getPath().equals("/changed-copy")) {
                byte[] changed = PublicationChecks.DATA.clone();
                changed[0] ^= 1;
                return new ByteArrayInputStream(changed);
            }
            return new ByteArrayInputStream(PublicationChecks.DATA);
        }
    }

    static void disconnectOutsideLockAndRejectStaleWrite(GeneralDownloadManager manager, Context context,
                                                         GeneralDownloadManager.Task task) throws Exception {
        AtomicBoolean called = new AtomicBoolean();
        manager.trackConnection(task.id, new HttpURLConnection(new URL("https://example.org/manual")) {
            public boolean usingProxy() { return false; }
            public void connect() {}
            public void disconnect() {
                check(!Thread.holdsLock(manager), "disconnect held scheduler lock");
                called.set(true);
                manager.trackConnection(task.id, null);
                manager.setPriority(task.id, 2);
            }
        });
        manager.pause(List.of(task.id));
        check(called.get(), "missing pause disconnect");
        Properties saved = new Properties();
        Path path = context.getFilesDir().toPath().resolve("general-transfers").resolve(task.id);
        try (InputStream input = Files.newInputStream(path.resolve("task.properties"))) { saved.load(input); }
        check("2".equals(saved.getProperty("priority")), "late pause overwrote newer metadata");
    }

    static void confirmedCancelDisconnectsOutsideLock(GeneralDownloadManager manager,
                                                       GeneralDownloadManager.Task task) throws Exception {
        AtomicBoolean called = new AtomicBoolean();
        manager.trackConnection(task.id, new HttpURLConnection(new URL("https://example.org/cancel")) {
            public boolean usingProxy() { return false; }
            public void connect() {}
            public void disconnect() {
                check(!Thread.holdsLock(manager), "confirmed cancellation held scheduler lock");
                called.set(true);
            }
        });
        check(manager.cancelOneIfUnchanged(task.id, "failed", task.filename)
                && task.status.equals("cancelled") && called.get(), "confirmed single cancellation failed");
    }

    private static void delayedStopAfterRemove(GeneralDownloadManager manager, Path base) throws Exception {
        android.net.NetworkCapabilities.online = false;
        try {
            String id = manager.create("https://example.org/delayed-stop", null, 1, "");
            GeneralDownloadManager.Task waiting = row(manager, id);
            await(() -> "waiting".equals(waiting.status) && !waiting.reserved, "waiting before stop");
            var session = GeneralTransferService.current;
            var revoke = session.getClass().getDeclaredMethod("revokeForStop", String.class);
            revoke.setAccessible(true);
            Runnable cleanup = (Runnable) revoke.invoke(session, "delayed-stop");
            check(cleanup != null && "paused".equals(waiting.status), "stop revoked");
            manager.remove(id, false);
            check(!Files.exists(base.resolve(id)), "remove before cleanup");
            cleanup.run();
            check(!Files.exists(base.resolve(id)), "late stop resurrected deleted task");
        } finally {
            android.net.NetworkCapabilities.online = true;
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
        String interruptedCopyId;
        String copyAddress = "https://example.org/changed-copy?fixture=copy-restart";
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
            GeneralDownloadManager.Task early = row(m, m.create("https://example.org/early-pause", null, 1, ""));
            check(firstByte.await(5, TimeUnit.SECONDS), "partial transfer started");
            m.pause(List.of(early.id, id, early.id));
            await(() -> !early.reserved && early.status.equals("paused"), "paused worker released");
            check(early.displayDone() == 1 && early.displaySize() == 3, "pause before progress tick shows checkpoint");
            check(t.status.equals("completed"), "completed peer untouched by pause");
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
            disconnectOutsideLockAndRejectStaleWrite(m, context, manual);
            check(!manual.message.contains("自动继续") && manual.errorCode.isEmpty(), "manual pause clears network wait");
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
            check(!m.removeRecordIfUnchanged(first.id, "running", first.filename),
                    "removed an active download");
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
            try {
                m.create(dedupUrl, null, 1, "a".repeat(64));
                throw new AssertionError("running duplicate silently ignored a new checksum");
            } catch (IOException expected) {
                check(row(m, dedupId).sha256.isEmpty(), "live checksum must not be changed");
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
            check(conflictId.equals(m.create(conflictUrl, null, 1, "0".repeat(64))), "same live checksum");
            try {
                m.create(conflictUrl, null, 1, "1".repeat(64));
                throw new AssertionError("running duplicate accepted conflicting checksum");
            } catch (IOException expected) {
                check(row(m, conflictId).sha256.equals("0".repeat(64)), "original live checksum preserved");
            }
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
            // The fake provider reports zero deletions. Preserve the row until explicitly unlisted.
            check(row(m, redownloadId) == redownloadRow, "unconfirmed deletion lost record");
            check(!m.removeRecordIfUnchanged(redownloadId, "paused", redownloadRow.filename),
                    "stale status removed record");
            check(!m.removeRecordIfUnchanged(redownloadId, "completed", "wrong-name"),
                    "stale filename removed record");
            check(!m.cancelOneIfUnchanged(redownloadId, "completed", redownloadRow.filename),
                    "cancelled published product");
            // Change the record during address validation, before the locked enqueue.
            android.net.Uri.beforeParse.set(() -> {
                check(!Thread.holdsLock(m), "copy validation held queue lock");
                check(m.removeRecordIfUnchanged(redownloadId, "completed", redownloadRow.filename),
                        "confirmed record-only removal failed");
            });
            try {
                m.createVerifiedCopy(redownloadId, redownloadRow.actualSha256, doneUrl);
                throw new AssertionError("copy accepted record removed during validation");
            } catch (IOException expected) {}
            check(android.net.Uri.beforeParse.get() == null, "copy validation hook missed");
            check(!m.removeRecordIfUnchanged(redownloadId, "completed", redownloadRow.filename),
                    "replayed removal");
            check(m.snapshot().stream().noneMatch(task -> task.id.equals(redownloadId)), "unlist failed");

            String originalDigest = t.actualSha256, originalUri = t.productUri;
            int beforeCopy = m.snapshot().size();
            for (String badDigest : new String[] { "", "broken", "0".repeat(64) }) {
                try {
                    m.createVerifiedCopy(id, badDigest, doneUrl);
                    throw new AssertionError("accepted stale copy confirmation");
                } catch (IOException expected) {}
            }
            try {
                m.createVerifiedCopy(redownloadId, originalDigest, doneUrl);
                throw new AssertionError("accepted removed record");
            } catch (IOException expected) {}
            try {
                m.createVerifiedCopy(id, originalDigest, "http://example.org/clear");
                throw new AssertionError("copy bypassed HTTPS policy");
            } catch (IOException expected) {}
            check(m.snapshot().size() == beforeCopy, "failed confirmation created a task");
            GeneralDownloadManager.Task copyTask = row(m, m.createVerifiedCopy(id, originalDigest,
                    "https://example.org/new-address"));
            await(() -> copyTask.status.equals("completed") && !copyTask.reserved, "verified copy");
            check(!copyTask.id.equals(id) && copyTask.sha256.equals(originalDigest)
                    && copyTask.actualSha256.equals(originalDigest), "copy verification policy");
            GeneralDownloadManager.Task changedTask = row(m, m.createVerifiedCopy(id, originalDigest,
                    "https://example.org/changed-copy"));
            await(() -> changedTask.status.equals("failed") && !changedTask.reserved, "changed copy");
            check(changedTask.errorCode.equals("checksum_mismatch") && changedTask.productUri.isEmpty(),
                    "mismatched copy published");
            try {
                m.createVerifiedCopy(id, originalDigest, "HTTPS://EXAMPLE.ORG:443/changed-copy");
                throw new AssertionError("copy took over unfinished task");
            } catch (IOException expected) {
                check(expected.getMessage().contains("未完成"), "wrong duplicate failure");
            }
            check(changedTask.status.equals("failed") && t.status.equals("completed")
                    && t.productUri.equals(originalUri) && t.actualSha256.equals(originalDigest)
                    && m.snapshot().size() == beforeCopy + 2, "copy changed original or failed row");
            check(!m.cancelOneIfUnchanged(changedTask.id, "paused", changedTask.filename)
                    && !m.cancelOneIfUnchanged(changedTask.id, "failed", "wrong-name")
                    && changedTask.status.equals("failed"), "stale confirmation cancelled task");
            confirmedCancelDisconnectsOutsideLock(m, changedTask);
            check(!m.cancelOneIfUnchanged(changedTask.id, "failed", changedTask.filename),
                    "replayed cancellation");
            m.remove(changedTask.id, false);
            m.remove(copyTask.id, false);

            // importBatch skips both queued/live URLs and input-internal duplicates, and counts only new rows.
            String newBatchUrl = "https://example.org/import-new-" + System.nanoTime();
            GeneralDownloadManager.ImportResult dedupBatch = m.importBatch(
                dedupUrl + "\n" + newBatchUrl + "\n" + newBatchUrl + "\nhttp://not-https.invalid/plain");
            check(dedupBatch.added == 1 && dedupBatch.skipped == 2, "importBatch skip counts wrong");
            check(dedupBatch.remaining.equals("http://not-https.invalid/plain"), "importBatch invalid line retained");
            long newBatchCount = m.snapshot().stream().filter(task -> newBatchUrl.equals(task.url)).count();
            check(newBatchCount == 1, "importBatch created duplicate new URL rows");
            GeneralDownloadManager.ImportResult immediateAgain = m.importBatch(newBatchUrl);
            check(immediateAgain.added == 0 && immediateAgain.skipped == 1 && immediateAgain.recoveryDrafts == 0, "immediate repeat importBatch not skipped");
            await(() -> m.snapshot().stream().anyMatch(task -> newBatchUrl.equals(task.url)
                    && task.status.equals("completed") && !task.reserved), "import-new batch task completed");
            android.net.Uri.beforeParse.set(() -> {
                check(!Thread.holdsLock(m), "source validation held queue lock");
                m.setEnabled(false);
            });
            int beforeDisable = m.snapshot().size();
            try {
                m.create("https://example.org/disabled-during-lookup", null, 1, "");
                throw new AssertionError("enqueued after disable during validation");
            } catch (IOException expected) {}
            check(!m.enabled() && m.snapshot().size() == beforeDisable, "disable not rechecked");
            try {
                m.create("https://example.org/blocked", null, 1, "");
                throw new AssertionError("disabled manager accepted a task");
            } catch (IOException expected) {}
            m.setEnabled(true);
            // An interrupted copy must retain the verification policy without persisting the URL.
            android.net.NetworkCapabilities.online = false;
            interruptedCopyId = m.createVerifiedCopy(id, originalDigest, copyAddress);
            GeneralDownloadManager.Task interruptedCopy = row(m, interruptedCopyId);
            await(() -> interruptedCopy.status.equals("waiting") && !interruptedCopy.reserved,
                    "offline copy did not release network slot");
            m.pause(List.of(interruptedCopyId));
            android.net.NetworkCapabilities.online = true;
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
        for (String key : List.of("hint", "shortPart", "wrongSource", "brokenMeta", "failedHint", "failedMissing")) {
            Path dir = Files.createDirectories(base.resolve(key));
            String hash = RangeFile.hash("https://example.org/" + key);
            String state = key.startsWith("failed")
                    ? "status=failed\nerrorCode=http_403\nmessage=HTTP 403\ndone=2\n" : "status=running\n";
            Files.writeString(dir.resolve("task.properties"), state + "sourceHash=" + hash);
            if (key.equals("failedMissing")) continue;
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
            GeneralDownloadManager.Task failed = row(restored, "failedHint");
            GeneralDownloadManager.Task missing = row(restored, "failedMissing");
            check(failed.displayDone() == 5 && failed.displaySize() == 20, "failed task checkpoint preview");
            check(failed.done == 2 && failed.size == -1 && missing.displayDone() == 2, "preview isolation");
            check(failed.message.contains("HTTP 403") && failed.message.contains("断点")
                    && failed.message.contains("原链接"), "cause plus actionable checkpoint hint");
            check(missing.message.contains("HTTP 403") && !missing.message.contains("断点"), "no imaginary checkpoint");
            int beforeBatch = requests.get();
            Path checkpoint = base.resolve("failedHint/primary.gen-meta");
            byte[] saved = Files.readAllBytes(checkpoint);
            String reason = failed.message;
            check(failed.requiresOriginalLink() && hint.requiresOriginalLink()
                    && !row(restored,id).requiresOriginalLink(), "route only missing originals to re-entry");
            int rowsBeforeMismatch = restored.snapshot().size();
            try {
                restored.resumeWithOriginalLink("failedHint", "https://example.org/failedHint?wrong=private");
                throw new AssertionError("different source attached to checkpoint");
            } catch (IOException rejected) {
                check(!rejected.getMessage().contains("private"), "no input in validation error");
            }
            check(failed.requiresOriginalLink() && restored.snapshot().size() == rowsBeforeMismatch
                    && requests.get() == beforeBatch, "no new task or request after mismatch");
            List<String> mixed = List.of("failedHint", "hint", id, "failedMissing", "failedHint");
            restored.resume(mixed);
            restored.pause(mixed);
            restored.resume(mixed);
            check(requests.get() == beforeBatch && failed.status.equals("failed") && hint.status.equals("paused")
                    && row(restored, id).status.equals("completed"), "blocked batch must not start workers");
            check(reason.equals(failed.message) && hint.message.contains("断点")
                    && missing.message.contains("HTTP 403"), "batch preserves reasons without duplicate hints");
            check(!restored.cancelIfUnchanged(Map.of("failedHint", "failed", "hint", "running")),
                    "reject stale cancellation as a batch");
            check(!restored.cancelIfUnchanged(Map.of("failedHint", "failed", id, "completed")),
                    "reject completed peer");
            check(failed.status.equals("failed") && hint.status.equals("paused"), "no partial cancellation");
            check(Arrays.equals(saved, Files.readAllBytes(checkpoint)), "batch keeps checkpoint bytes");
            check(restored.cancelIfUnchanged(Map.of("failedMissing", "failed"))
                    && missing.status.equals("cancelled"), "confirmed cancellation applies only to eligible fixture");
            restored.setRememberLinks(false);
            check(!Files.readString(encrypted).contains("sealed") && !Files.readString(encrypted).contains(privateUrl), "revoke removes secrets");
            check(row(restored, id).status.equals("completed"), "unreconciled commit");
            check(row(restored, id).productUri.equals(PublicationChecks.URI), "missing URI on restart");
            check(row(restored, "queued").status.equals("paused"), "stuck queue");
            check(!Files.readString(pending).contains("private") && row(restored,"queued").needsLink(), "legacy plaintext removed");
            check(Files.exists(bad) && !restored.takePersistenceError().isEmpty(), "bad row isolation");
            GeneralDownloadManager.Task copyAfterRestart = row(restored, interruptedCopyId);
            Path copyMeta = base.resolve(interruptedCopyId).resolve("task.properties");
            check(copyAfterRestart.requiresOriginalLink() && copyAfterRestart.sha256.equals(t.actualSha256)
                    && !Files.readString(copyMeta).contains("copy-restart"), "lost copy policy or persisted link");
            restored.resumeWithOriginalLink(interruptedCopyId, copyAddress);
            await(() -> copyAfterRestart.status.equals("failed") && !copyAfterRestart.reserved,
                    "resumed copy must reject changed bytes");
            check(copyAfterRestart.errorCode.equals("checksum_mismatch") && copyAfterRestart.productUri.isEmpty()
                    && row(restored, id).status.equals("completed")
                    && !Files.readString(copyMeta).contains("copy-restart"), "restart bypassed copy verification");
            GeneralDownloadManager.Task prior = row(restored, "rejoin");
            check(prior.needsLink() && prior.status.equals("paused"), "cold start needs original link");
            int beforeNeedsLinkImport = restored.snapshot().size();
            GeneralDownloadManager.ImportResult needsLinkBatch = restored.importBatch(exact + "\n" + exact);
            check(needsLinkBatch.added == 0 && needsLinkBatch.skipped == 2
                    && restored.snapshot().size() == beforeNeedsLinkImport,
                    "cold-start needsLink sourceHash skipped in importBatch");
            check(needsLinkBatch.recoveryDrafts == 1 && exact.equals(needsLinkBatch.remaining), "keep one missing-link draft for explicit rejoin");
            String ambiguous = "files: https://example.org/one https://example.org/two";
            String fresh = "HTTPS://EXAMPLE.ORG:443/new-batch";
            var mixedBatch = restored.importBatch(exact + "\n" + fresh + "\n" + ambiguous + "\n" + exact);
            check(mixedBatch.added == 1 && mixedBatch.skipped == 2 && mixedBatch.recoveryDrafts == 1
                    && mixedBatch.remaining.equals(exact + "\n" + ambiguous), "mixed draft retention");
            check(prior.needsLink() && prior.status.equals("paused"), "batch must not auto-resume cold task");
            await(() -> restored.snapshot().stream().anyMatch(task -> fresh.equals(task.url)
                    && task.status.equals("completed") && !task.reserved), "fresh batch row completed");
            int count = restored.snapshot().size();
            restored.resumeWithOriginalLink("failedHint", " https://example.org/failedHint ");
            check(!failed.requiresOriginalLink(), "accepted exact source");
            try {
                restored.resumeWithOriginalLink("failedHint", "https://example.org/failedHint");
                throw new AssertionError("stale dialog resumed twice");
            } catch (IOException expected) { /* one-shot action */ }
            await(() -> failed.status.equals("completed") && failed.worker == null, "target recovery completed");
            check(restored.snapshot().size() == count && row(restored,"failedHint") == failed,
                    "target recovery reuses original row");
            check(restored.create(exact, null, 1, "").equals(prior.id), "rejoin changed ID");
            await(() -> prior.status.equals("completed") && prior.worker == null, "rejoin completion");
            check(restored.snapshot().size() == count && prior.actualSha256.equals(t.actualSha256)
                    && !Files.readString(rejoin).contains("fixture=unique"), "rejoin privacy and digest");

            // --- A09: Cancelled task after restart (with sourceHash vs without sourceHash) ---
            Path cancelledWithHash = Files.createDirectories(base.resolve("cancelledWithHash"));
            String cancelledUrl = "https://example.org/cancelled-rejoin";
            Files.writeString(cancelledWithHash.resolve("task.properties"),
                    "status=cancelled\nsourceHash=" + RangeFile.hash(cancelledUrl) + "\nfilename=c1.bin\n");
            Path cancelledNoHash = Files.createDirectories(base.resolve("cancelledNoHash"));
            Files.writeString(cancelledNoHash.resolve("task.properties"),
                    "status=cancelled\nfilename=c2.bin\n");
            if (GeneralTransferService.current != null) GeneralTransferService.current.stop("restart");
            restored.shutdown();
            GeneralDownloadManager[] reopenedBox = {null};
            await(() -> (reopenedBox[0] = GeneralDownloadManager.tryAcquire(context)) != null, "A09 manager reopen");
            GeneralDownloadManager restoredA09 = reopenedBox[0];
            check(restoredA09 != null && restoredA09 != restored, "A09 fresh manager reopen from disk");
            try {
                GeneralDownloadManager.Task c1 = row(restoredA09, "cancelledWithHash");
                GeneralDownloadManager.Task c2 = row(restoredA09, "cancelledNoHash");
                // Cancelled task with valid sourceHash and missing link -> requiresOriginalLink=true, canResumeDirectly=false!
                check("cancelled".equals(c1.status) && c1.requiresOriginalLink() && !c1.canResumeDirectly(),
                        "A09 cancelled with sourceHash must require original link and disable direct resume");
                // Cancelled task without sourceHash -> neither canResumeDirectly nor requiresOriginalLink (no dead Resume button!)
                check("cancelled".equals(c2.status) && !c2.requiresOriginalLink() && !c2.canResumeDirectly(),
                        "A09 cancelled without sourceHash must not expose dead resume button");
                // Wrong link rejected for cancelled task
                try {
                    restoredA09.resumeWithOriginalLink("cancelledWithHash", "https://example.org/wrong-cancelled");
                    throw new AssertionError("A09 accepted wrong link for cancelled task");
                } catch (IOException expected) {}
                check("cancelled".equals(c1.status) && c1.requiresOriginalLink(), "A09 wrong link kept cancelled task untouched");
                // Exact original link accepted and completes!
                restoredA09.resumeWithOriginalLink("cancelledWithHash", cancelledUrl);
                await(() -> "completed".equals(c1.status) && !c1.reserved, "A09 cancelled task resumed with original link");
                check(c1.actualSha256.equals(t.actualSha256), "A09 resumed cancelled task verified");
            } finally {
                if (GeneralTransferService.current != null) GeneralTransferService.current.stop("done");
                restoredA09.shutdown();
            }

            // --- A08: stopAsync revokes session under short lock without blocking caller ---
            GeneralDownloadManager[] a08Box = {null};
            await(() -> (a08Box[0] = GeneralDownloadManager.tryAcquire(context)) != null, "A08 manager acquire");
            GeneralDownloadManager mA08 = a08Box[0];
            check(mA08 != null, "A08 manager acquire");
            try {
                delayedStopAfterRemove(mA08, base);
                GeneralDownloadManager.Session s1 = mA08.new Session();
                s1.stopAsync("async-stop"); // non-blocking path returns promptly
            } finally {
                if (GeneralTransferService.current != null) GeneralTransferService.current.stop("done");
                mA08.shutdown();
            }

            System.out.println("PASS manager: rapid resume, publication, confirmed actions, verified copy restart, validation races, local retry, index, corrupt row, network policy, ownership, A08/A09");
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
    @Override public String indexedUri() { return publishedUri(); }
    @Override public String indexedName() { return publishedName(); }
    Publication.State reconcile() {
        Publication.State st = Publication.recover(folder, this);
        if (st != Publication.State.FREE) return st;
        return indexedUri() != null ? Publication.State.SAVED : Publication.State.FREE;
    }
    PublicationStoreSupport.ReceiptStatus receiptStatus() {
        String uri = indexedUri();
        if (uri == null || uri.isEmpty()) return PublicationStoreSupport.ReceiptStatus.UNPUBLISHED;
        return PublicationStoreSupport.ReceiptStatus.PRESENT;
    }
    String publishedUri() { return context.prefs.getString(key + ".uri", null); }
    String publishedName() { return context.prefs.getString(key + ".name", null); }
    String findLegacyProduct(String name, long size) { return null; }
}
