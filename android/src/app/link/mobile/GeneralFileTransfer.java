package app.link.mobile;

import java.io.*;
import java.net.*;
import java.nio.file.*;
import java.util.*;

/**
 * Pure-JVM transfer core for general HTTPS files.
 * Bounded redirect loop, no HTTPS->HTTP downgrade, exact Content-Range validation,
 * live TokenBucket rate limit and crash-safe sidecar checkpoint metadata.
 */
final class GeneralFileTransfer {
    /** Per-window space reservation for streams without Content-Length / Content-Range (A06). */
    static final long UNKNOWN_SPACE_WINDOW = 4L * 1024 * 1024;

    static boolean discardPartial(File part, boolean protectedOutput) throws IOException {
        if (protectedOutput) return false;
        Files.deleteIfExists(new File(part + ".gen-meta").toPath());
        Files.deleteIfExists(part.toPath());
        return true;
    }

    // One immutable answer per hop. Never consult another resolver on route failure.
    static final class PinnedAddresses {
        private final String host;
        private final List<InetAddress> addresses;

        PinnedAddresses(String host, InetAddress[] answer) throws RangeFile.Invalid {
            this.host = host;
            addresses = Collections.unmodifiableList(Arrays.asList(answer.clone()));
            if (addresses.isEmpty()) throw new RangeFile.Invalid();
            for (InetAddress address : addresses) {
                byte[] bytes = address.getAddress();
                if (address.isLoopbackAddress() || address.isAnyLocalAddress() || address.isSiteLocalAddress()
                        || address.isLinkLocalAddress() || address.isMulticastAddress()
                        || (bytes.length == 16 && (bytes[0] & 0xfe) == 0xfc)
                        || (bytes.length == 4 && (bytes[0] == 0 || (bytes[0] & 255) >= 240
                            || (bytes[0] == 100 && (bytes[1] & 0xc0) == 64)))) throw new RangeFile.Invalid();
            }
        }

        List<InetAddress> lookup(String name) throws UnknownHostException {
            if (!host.equalsIgnoreCase(name)) throw new UnknownHostException();
            return addresses;
        }
    }

    interface Hooks {
        boolean cancelled();
        boolean paused();
        boolean wifiAllowed() throws IOException;
        default HttpURLConnection open(URL url) throws IOException {
            return (HttpURLConnection) url.openConnection();
        }
        // A service can release the worker and wait for a network callback instead of polling here.
        default boolean deferOffline() { return false; }
        default boolean connected() { return true; }
        default void waiting(boolean waiting) {}
        default void checkSpace(long remainingBytes) throws IOException {}
        /** Window size (bytes) between disk space checks for unknown-length streams. */
        default long unknownSpaceWindow() { return UNKNOWN_SPACE_WINDOW; }
        void progress(long done, long total, long speedBps);
        default void onConnection(HttpURLConnection conn) {}
        default void onFileName(String suggestedName) {}
    }

    static final class Outcome {
        final String status;
        final File file;
        final long size;
        final String sha256;
        final String code;
        final String message;
        boolean pausePersistenceFailed() {
            return "failed".equals(status) && ("checkpoint_failed".equals(code) || "disk_full".equals(code));
        }
        Outcome(String status, File file, long size, String sha256, String code, String message) {
            this.status = status; this.file = file; this.size = size; this.sha256 = sha256; this.code = code; this.message = message;
        }
    }

    static Outcome run(String url, File part, long expectedSize, String expectedSha256,
                       RateLimitControl rateControl, Hooks hooks) {
        GeneralFilePlan.RateBucket bucket = new GeneralFilePlan.RateBucket(rateControl.rateBps());
        try {
            return downloadThrottled(url, part, expectedSize, expectedSha256, bucket, rateControl, hooks);
        } catch (IOException | RuntimeException t) {
            if (hooks.cancelled() && !hooks.paused())
                return new Outcome("cancelled", part, part.length(), "", "cancelled", "已取消。");
            if (t instanceof InterruptedIOException && !hooks.paused() && !(t instanceof java.net.SocketTimeoutException))
                return new Outcome("cancelled", part, part.length(), "", "cancelled", "已取消。");
            if (hooks.paused()) return new Outcome("paused", part, part.length(), "", "paused", "已暂停。");
            if (t instanceof InterruptedIOException)
                return new Outcome("paused", part, part.length(), "", "offline", "网络中断，已保留已下载内容。");
            return new Outcome("failed", part, part.length(), "", "network", classifyMessage(t));
        }
    }

    static Outcome downloadThrottled(String url, File part, long expectedSize, String expectedSha256,
                                     GeneralFilePlan.RateBucket bucket, RateLimitControl rc, Hooks hooks) throws IOException {
        long offset = 0;
        java.security.MessageDigest digest = RangeFile.digest();
        File meta = new File(part.getPath() + ".gen-meta");
        String expectedTag = "";
        String target = RangeFile.hash(url);
        if (part.isFile() && meta.isFile() && meta.length() < 4096) {
            String verifiedSha = null;
            try (DataInputStream in = new DataInputStream(new FileInputStream(meta))) {
                String storedUrl = in.readUTF();
                expectedTag = in.readUTF();
                long storedTotal = in.readLong();
                long storedOff = in.readLong();
                String storedTarget = in.available() > 0 ? in.readUTF() : RangeFile.hash(url);
                String expectedPrefix = in.readUTF();
                // Only an explicit post-EOF marker permits offline verification. A periodic
                // checkpoint can reach Content-Length before the response has ended.
                if (in.available() > 0 && in.readBoolean() && storedOff > 0 && storedTotal == storedOff
                        && part.length() == storedOff && RangeFile.hash(url).equals(storedUrl)) {
                    String sha = GeneralFilePlan.sha256Hex(part, () -> hooks.cancelled() || hooks.paused());
                    if (sha.equals(expectedPrefix)) verifiedSha = sha;
                }
                if (RangeFile.hash(url).equals(storedUrl) && part.length() >= storedOff && storedOff > 0
                        && !GeneralFilePlan.strongTag(expectedTag).isEmpty() && storedTotal > storedOff) {
                    digest = RangeFile.prefix(part, storedOff, (n, ignored) -> {
                        if (hooks.cancelled() || hooks.paused()) throw new InterruptedIOException();
                    });
                    if (!RangeFile.snapshot(digest, part, storedOff).equals(expectedPrefix))
                        throw new IOException("invalid local prefix");
                    target = storedTarget;
                    offset = storedOff;
                    expectedSize = storedTotal;
                }
            } catch (InterruptedIOException stopped) {
                return new Outcome(hooks.cancelled() ? "cancelled" : "paused", part, part.length(), "", "paused", "校验已暂停，原断点已保留。");
            } catch (IOException ignored) { offset = 0; expectedTag = ""; }
            if (verifiedSha != null) {
                long size = part.length();
                hooks.progress(size, size, 0);
                return verified(part, meta, size, verifiedSha, expectedSha256);
            }
        }

        long total = expectedSize;
        boolean requestFull = false;
        for (int attempt = 0; attempt < 4; attempt++) {
            HttpURLConnection c = null;
            try {
                if (hooks.cancelled()) throw new InterruptedIOException("cancelled");
                if (hooks.paused()) throw new PauseException();
                if (!hooks.connected() || !hooks.wifiAllowed()) {
                    Outcome saved = checkpointPause(part, meta, url, expectedTag, total, offset, target, digest);
                    if (saved.pausePersistenceFailed()) return saved;
                    if (hooks.deferOffline())
                        return new Outcome("waiting", part, offset, "", "offline", "等待可用网络，恢复后自动继续。");
                    hooks.waiting(true);
                    try {
                        long deadline = System.nanoTime() + 120_000_000_000L;
                        while (!hooks.connected() || !hooks.wifiAllowed()) {
                            if (hooks.cancelled()) return cancelledOutcome(part, offset);
                            if (hooks.paused()) return saved;
                            if (System.nanoTime() >= deadline)
                                return new Outcome("paused", part, offset, "", "offline", "网络未恢复，已暂停，可点击继续。");
                            if (!sleepQuiet(350L)) return cancelledOutcome(part, offset);
                        }
                    } finally { hooks.waiting(false); }
                }

                // Realign the request without discarding the verified local prefix.
                long requestOffset = requestFull ? 0 : offset;
                String currentUrl = url;
                for (int hop = 0; hop < 6; hop++) {
                    if (hooks.cancelled()) return cancelledOutcome(part, offset);
                    if (hooks.paused()) throw new PauseException();
                    c = hooks.open(new URL(currentUrl));
                    c.setInstanceFollowRedirects(false);
                    c.setConnectTimeout(15000);
                    c.setReadTimeout(30000);
                    c.setRequestProperty("Accept-Encoding", "identity");
                    if (requestOffset > 0) {
                        c.setRequestProperty("Range", "bytes=" + requestOffset + "-");
                        if (!expectedTag.isEmpty()) c.setRequestProperty("If-Range", expectedTag);
                    }
                    hooks.onConnection(c);
                    if (hooks.cancelled()) return cancelledOutcome(part, offset);
                    if (hooks.paused()) throw new PauseException();
                    int status = c.getResponseCode();
                    if (status == 301 || status == 302 || status == 303 || status == 307 || status == 308) {
                        String loc = c.getHeaderField("Location");
                        c.disconnect();
                        hooks.onConnection(null);
                        c = null;
                        if (loc == null) throw new IOException("redirect missing location");
                        URI baseUri = URI.create(currentUrl);
                        URI next;
                        try { next = baseUri.resolve(loc); } catch (Exception bad) { throw new IOException("bad redirect"); }
                        String ns = next.getScheme();
                        String bs = baseUri.getScheme();
                        if (ns == null || next.getHost() == null || next.getUserInfo() != null
                                || (!"https".equalsIgnoreCase(ns) && !"http".equalsIgnoreCase(ns))) {
                            throw new IOException("unsafe redirect target");
                        }
                        if ("https".equalsIgnoreCase(bs) && !"https".equalsIgnoreCase(ns)) {
                            throw new IOException("refuse https to http downgrade");
                        }
                        currentUrl = next.toString();
                        continue;
                    }
                    break;
                }

                if (c == null) throw new RangeFile.Invalid();
                int status = c.getResponseCode();
                if (status == 416 && requestOffset > 0) {
                    attempt--; // One full request, never a second realignment on a fresh 416.
                    requestFull = true;
                    continue;
                }
                if (status != 200 && status != 206) throw new RangeFile.HttpStatusException(status);
                String encoding = c.getContentEncoding();
                String ct = String.valueOf(c.getContentType()).toLowerCase(Locale.ROOT);
                if (encoding != null && !"identity".equalsIgnoreCase(encoding)) throw new RangeFile.Invalid();
                if (ct.contains("text/html") || ct.contains("application/xhtml"))
                    return new Outcome("failed", part, offset, "", "not_a_file", "返回的是网页而非文件。");

                String cdHeader = c.getHeaderField("Content-Disposition");
                if (cdHeader != null && !cdHeader.trim().isEmpty())
                    hooks.onFileName(GeneralFilePlan.filenameFromDisposition(cdHeader, currentUrl));
                long length = c.getContentLengthLong();
                String header = c.getHeaderField("Content-Range");
                String etag = GeneralFilePlan.strongTag(c.getHeaderField("ETag"));
                String currentTarget = RangeFile.hash(currentUrl);
                long start = status == 206 ? requestOffset : 0;
                long responseTotal = length;
                // An open-ended request must return the entire suffix of one representation.
                if (status == 206 || header != null) {
                    long[] range = GeneralFilePlan.parseContentRange(header);
                    if (range == null || range[2] <= 0 || range[0] != start || range[1] != range[2] - 1
                            || (length >= 0 && length != range[2] - start)) throw new RangeFile.Invalid();
                    responseTotal = range[2];
                }
                if (responseTotal == 0) throw new RangeFile.Invalid();
                if (start > 0 && (etag.isEmpty() || !etag.equals(expectedTag)
                        || !target.equals(currentTarget) || (total > 0 && total != responseTotal))) {
                    // A different validator or redirect target cannot extend these bytes.
                    requestFull = true;
                    continue;
                }
                long unknownWindow = Math.max(65536L, hooks.unknownSpaceWindow());
                long initialReserve = responseTotal > 0 ? Math.max(0L, responseTotal - start) : unknownWindow;
                hooks.checkSpace(initialReserve);
                long bytesWindow = 0;
                long lastLog = System.nanoTime();
                try (InputStream in = c.getInputStream();
                     RandomAccessFile out = new RandomAccessFile(part, "rw")) {
                    boolean started = false;
                    byte[] buf = new byte[65536];
                    long nextSave = start + 2 * 1024 * 1024;
                    long nextSpaceCheck = responseTotal > 0 ? start + 16L * 1024 * 1024 : start + unknownWindow;
                    for (int n; (n = in.read(buf)) != -1; ) {
                        if (hooks.paused()) throw new PauseException();
                        if (hooks.cancelled()) throw new InterruptedIOException("cancelled");
                        if (Thread.currentThread().isInterrupted()) throw new InterruptedIOException("interrupted");
                        if (n == 0) continue;
                        if (responseTotal > 0 && n > responseTotal - (started ? offset : start))
                            throw new RangeFile.Invalid();
                        long limit = rc.rateBps();
                        if (limit != bucket.rate()) bucket.setRate(limit);
                        bucket.acquire(n);
                        if (hooks.paused()) throw new PauseException();
                        if (hooks.cancelled()) throw new InterruptedIOException("cancelled");
                        long now = System.nanoTime();
                        long dt = (now - lastLog) / 1_000_000L;
                        if (dt >= 300 && (!hooks.connected() || !hooks.wifiAllowed())) {
                            // A buffered read can succeed long after the default network disappears.
                            // Never report waiting/paused if the checkpoint could not be persisted.
                            Outcome saved = checkpointPause(part, meta, url, expectedTag, total, offset, target, digest);
                            if (saved.pausePersistenceFailed()) return saved;
                            if (!hooks.deferOffline()) return new Outcome("paused", part, offset, "", "offline", "网络策略已限制当前连接，已保留断点。");
                            return new Outcome("waiting", part, offset, "", "offline", "等待可用网络，恢复后自动继续。");
                        }
                        if (!started) {
                            // Do not truncate on headers alone: an expired link can return
                            // an empty 200 or disconnect before the first usable byte.
                            if (start == 0 && meta.isFile()) Files.delete(meta.toPath());
                            out.setLength(start);
                            if (start == 0) digest.reset();
                            offset = start;
                            total = responseTotal;
                            target = currentTarget;
                            expectedTag = etag;
                            out.seek(offset);
                            requestFull = false;
                            started = true;
                        }
                        if (total <= 0 && offset + n > nextSpaceCheck) {
                            try {
                                hooks.checkSpace(unknownWindow);
                            } catch (IOException spaceErr) {
                                if (offset > 0 && RangeFile.isLowSpace(spaceErr)) {
                                    out.getFD().sync();
                                    try { saveMeta(part, meta, url, expectedTag, total, offset, target, digest); }
                                    catch (IOException ignored) {}
                                }
                                throw spaceErr;
                            }
                            nextSpaceCheck = offset + unknownWindow;
                        }
                        out.write(buf, 0, n);
                        digest.update(buf, 0, n);
                        offset += n;
                        bytesWindow += n;
                        if (total > 0 && offset >= nextSpaceCheck) {
                            try {
                                hooks.checkSpace(total - offset);
                            } catch (IOException spaceErr) {
                                if (offset > 0 && RangeFile.isLowSpace(spaceErr)) {
                                    out.getFD().sync();
                                    try { saveMeta(part, meta, url, expectedTag, total, offset, target, digest); }
                                    catch (IOException ignored) {}
                                }
                                throw spaceErr;
                            }
                            nextSpaceCheck = offset + 16L * 1024 * 1024;
                        }
                        if (dt >= 300) {
                            long bps = bytesWindow * 1000L / Math.max(1L, dt);
                            hooks.progress(offset, total, bps);
                            lastLog = now; bytesWindow = 0;
                        }
                        if (offset >= nextSave) {
                            out.getFD().sync();
                            // Periodic checkpoint best-effort; pause/completion enforce strict save below.
                            try { saveMeta(part, meta, url, expectedTag, total, offset, target, digest); }
                            catch (IOException metaErr) { if (RangeFile.isLowSpace(metaErr)) throw metaErr; }
                            nextSave = offset + 4 * 1024 * 1024;
                        }
                    }
                    if (!started) throw new RangeFile.Invalid();
                    out.getFD().sync();
                    try { saveMeta(part, meta, url, expectedTag, total, offset, target, digest); }
                    catch (IOException metaErr) { if (RangeFile.isLowSpace(metaErr)) throw metaErr; }
                    hooks.progress(offset, total, 0);
                }
                if (offset == 0) throw new RangeFile.Invalid();
                if (total > 0 && offset != total) {
                    if (attempt < 3) { if (sleepQuiet(500L * (attempt + 1))) continue; else return cancelledOutcome(part, offset); }
                    return new Outcome("failed", part, offset, "", "incomplete", "文件长度与服务器声明不一致。");
                }
                try {
                    String sha = GeneralFilePlan.sha256Hex(part, () -> hooks.cancelled() || hooks.paused());
                    return verified(part, meta, offset, sha, expectedSha256);
                } catch (InterruptedIOException stopped) {
                    Thread.interrupted();
                    try {
                        saveMeta(part, meta, url, expectedTag, offset, offset, target, digest, true);
                    } catch (IOException failure) {
                        return new Outcome("failed", part, offset, "", RangeFile.isLowSpace(failure)
                                ? "disk_full" : "checkpoint_failed", "校验断点保存失败，请检查存储空间。");
                    }
                    return hooks.cancelled() ? cancelledOutcome(part, offset)
                            : new Outcome("paused", part, offset, "", "paused", "校验已暂停，继续即可重新校验。");
                }
            } catch (PauseException stop) {
                Thread.interrupted();
                return checkpointPause(part, meta, url, expectedTag, total, offset, target, digest);
            } catch (InterruptedIOException stop) {
                boolean interruptedFlag = Thread.interrupted();
                if (hooks.paused()) return checkpointPause(part, meta, url, expectedTag, total, offset, target, digest);
                if (hooks.cancelled() || interruptedFlag)
                    return checkpointPause(part, meta, url, expectedTag, total, offset, target, digest);
                // Bare socket timeout / read interruption without pause flag: checkpoint then retry within budget.
                Outcome saved = checkpointPause(part, meta, url, expectedTag, total, offset, target, digest);
                if (saved.pausePersistenceFailed()) return saved;
                if (attempt < 3) {
                    if (sleepQuiet(400L * (attempt + 1))) continue;
                    return checkpointPause(part, meta, url, expectedTag, total, offset, target, digest);
                }
                return new Outcome("failed", part, offset, "", "timeout", offset > 0 && total > offset && !GeneralFilePlan.strongTag(expectedTag).isEmpty()
                        ? "网络中断或超时，已保留断点，重试时会核对文件。"
                        : "网络中断或超时，请检查连接后重试，可能需要重新下载。");
            } catch (RangeFile.HttpStatusException e) {
                Thread.interrupted();
                if (!e.retryable() || attempt >= 3) {
                    return new Outcome("failed", part, part.length(), "", "http_" + e.status, classifyMessage(e));
                }
                if (!sleepQuiet(600L * (attempt + 1))) return checkpointPause(part, meta, url, expectedTag, total, offset, target, digest);
            } catch (RangeFile.Invalid invalid) {
                return new Outcome("failed", part, offset, "", "invalid_response", "响应内容不完整或范围异常，未保存成品。");
            } catch (IOException e) {
                Thread.interrupted();
                if (hooks.paused() || e instanceof PauseException)
                    return checkpointPause(part, meta, url, expectedTag, total, offset, target, digest);
                if (hooks.cancelled()) return checkpointPause(part, meta, url, expectedTag, total, offset, target, digest);
                if (RangeFile.isLowSpace(e)) return new Outcome("failed", part, part.length(), "", "disk_full", "手机存储空间不足，请清理后重试。");
                Outcome saved = checkpointPause(part, meta, url, expectedTag, total, offset, target, digest);
                if (saved.pausePersistenceFailed()) return saved;
                if (attempt >= 3) return new Outcome("failed", part, part.length(), "", "network", classifyMessage(e));
                if (!sleepQuiet(500L * (attempt + 1))) return checkpointPause(part, meta, url, expectedTag, total, offset, target, digest);
            } finally {
                hooks.onConnection(null);
                if (c != null) c.disconnect();
            }
        }
        return new Outcome("failed", part, part.length(), "", "retry", "多次重试失败。");
    }

    private static Outcome verified(File part, File meta, long size, String sha, String expected) {
        // A checksum mismatch must retry the network, not the same pending verification.
        meta.delete();
        if (expected != null && !expected.isEmpty() && !expected.equalsIgnoreCase(sha))
            return new Outcome("failed", part, size, sha, "checksum_mismatch", "SHA-256 校验失败，未发布成品。");
        return new Outcome("completed", part, size, sha, "", "");
    }

    static final class RateLimitControl {
        volatile long rateBps;
        RateLimitControl(long rateBps) { this.rateBps = Math.max(0, rateBps); }
        long rateBps() { return rateBps; }
        void setRateBps(long v) { rateBps = Math.max(0, v); }
    }

    private static final class PauseException extends IOException {}

    private static Outcome cancelledOutcome(File part, long size) {
        return new Outcome("cancelled", part, size, "", "cancelled", "已取消。");
    }

    // Disconnecting a blocked read can surface as a plain IOException on Android.
    private static Outcome checkpointPause(File part, File meta, String url, String tag, long total, long offset, String target, java.security.MessageDigest digest) {
        if (offset == 0) {
            // Nothing persisted yet; remove any stale metadata so a future resume cannot pair a new offset with old bytes.
            try { Files.deleteIfExists(meta.toPath()); }
            catch (IOException fail) {
                if (RangeFile.isLowSpace(fail))
                    return new Outcome("failed", part, 0, "", "disk_full", "手机存储空间不足，断点未能保存。");
                return new Outcome("failed", part, 0, "", "checkpoint_failed", "断点清理失败，请检查存储空间后重试。");
            }
            return new Outcome("paused", part, 0, "", "paused", "已暂停。");
        }
        try {
            try (RandomAccessFile data = new RandomAccessFile(part, "rw")) {
                if (data.length() != offset) throw new IOException("partial length mismatch");
                data.getFD().sync();
            }
            saveMeta(part, meta, url, tag, total, offset, target, digest);
            boolean resumable = total > offset && !GeneralFilePlan.strongTag(tag).isEmpty();
            return new Outcome("paused", part, offset, "", "paused", resumable
                    ? "已暂停，断点已保留。" : "已暂停，服务器未提供完整续传条件，继续时可能重新下载。");
        } catch (IOException e) {
            if (RangeFile.isLowSpace(e)) return new Outcome("failed", part, offset, "", "disk_full", "手机存储空间不足，断点未能保存。");
            return new Outcome("failed", part, offset, "", "checkpoint_failed", "断点写入失败，请检查存储空间后重试。");
        }
    }

    private static void saveMeta(File part, File meta, String url, String tag, long total, long offset, String target, java.security.MessageDigest digest) throws IOException {
        saveMeta(part, meta, url, tag, total, offset, target, digest, false);
    }

    private static void saveMeta(File part, File meta, String url, String tag, long total, long offset,
                                 String target, java.security.MessageDigest digest, boolean pendingVerification) throws IOException {
        File tmp = new File(meta.getParentFile(), meta.getName() + "." + System.nanoTime() + ".tmp");
        try (FileOutputStream fos = new FileOutputStream(tmp); DataOutputStream out = new DataOutputStream(fos)) {
            out.writeUTF(RangeFile.hash(url)); out.writeUTF(tag == null ? "" : tag);
            out.writeLong(total); out.writeLong(offset); out.writeUTF(target);
            if (pendingVerification) {
                out.writeUTF(GeneralFilePlan.digestHex(digest));
                out.writeBoolean(true);
            } else out.writeUTF(RangeFile.snapshot(digest, part, offset));
            out.flush(); fos.getFD().sync();
        } catch (IOException e) {
            try { Files.deleteIfExists(tmp.toPath()); } catch (IOException ignored) {}
            throw e;
        }
        try {
            Files.move(tmp.toPath(), meta.toPath(), StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
        } catch (java.nio.file.AtomicMoveNotSupportedException ex) {
            Files.move(tmp.toPath(), meta.toPath(), StandardCopyOption.REPLACE_EXISTING);
        } finally {
            Files.deleteIfExists(tmp.toPath());
        }
    }

    private static boolean sleepQuiet(long ms) {
        try { Thread.sleep(ms); return true; }
        catch (InterruptedException e) { Thread.currentThread().interrupt(); return false; }
    }

    private static String classifyMessage(Throwable t) {
        if (t instanceof RangeFile.HttpStatusException) {
            int code = ((RangeFile.HttpStatusException) t).status;
            if (code == 401 || code == 403) return "访问被拒绝（HTTP " + code + "），请核对访问权限或重新获取有效链接。";
            if (code == 404 || code == 410) return "文件不存在或已失效（HTTP " + code + "），请核对原文件并重新获取链接。";
            if (code == 416) return "服务器拒绝下载范围（HTTP 416），请核对原文件或更换有效链接。";
            if (code == 429) return "请求过于频繁（HTTP 429），请稍后重试。";
            return "服务器返回错误（HTTP " + code + "），请稍后重试。";
        }
        if (RangeFile.isLowSpace(t)) return "存储空间不足，请清理后重试。";
        for (Throwable c = t; c != null; c = c.getCause()) {
            if (c instanceof java.net.UnknownHostException || c instanceof java.net.SocketTimeoutException || c instanceof java.net.ConnectException)
                return "网络连接失败或超时，请检查网络后重试。";
            if (c instanceof javax.net.ssl.SSLException) return "HTTPS 安全连接验证失败。";
        }
        return "下载未完成，请检查网络与存储后重试。";
    }
}
