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
    interface Hooks {
        boolean cancelled();
        boolean paused();
        boolean wifiAllowed() throws IOException;
        void progress(long done, long total, long speedBps);
        default void onConnection(HttpURLConnection conn) {}
    }

    static final class Outcome {
        final String status;
        final File file;
        final long size;
        final String sha256;
        final String code;
        final String message;
        Outcome(String status, File file, long size, String sha256, String code, String message) {
            this.status = status; this.file = file; this.size = size; this.sha256 = sha256; this.code = code; this.message = message;
        }
    }

    static Outcome run(String url, File part, long expectedSize, String expectedSha256,
                       RateLimitControl rateControl, Hooks hooks) {
        try {
            if (!hooks.wifiAllowed()) {
                return new Outcome("paused", part, part.length(), "", "offline", "仅 Wi-Fi 下载已开启，等待连接 Wi-Fi。");
            }
        } catch (IOException e) {
            return new Outcome("failed", part, part.length(), "", "network", "网络状态检查失败。");
        }
        GeneralFilePlan.RateBucket bucket = new GeneralFilePlan.RateBucket(rateControl.rateBps());
        try {
            return downloadThrottled(url, part, expectedSize, expectedSha256, bucket, rateControl, hooks);
        } catch (Throwable t) {
            if (t instanceof InterruptedIOException || hooks.cancelled()) {
                return new Outcome("cancelled", part, part.length(), "", "cancelled", "已取消。");
            }
            if (hooks.paused()) return new Outcome("paused", part, part.length(), "", "paused", "已暂停。");
            return new Outcome("failed", part, part.length(), "", "network", classifyMessage(t));
        }
    }

    static Outcome downloadThrottled(String url, File part, long expectedSize, String expectedSha256,
                                     GeneralFilePlan.RateBucket bucket, RateLimitControl rc, Hooks hooks) throws IOException {
        long offset = 0;
        File meta = new File(part.getPath() + ".gen-meta");
        String expectedTag = "";
        if (part.isFile() && meta.isFile() && meta.length() < 4096) {
            try (DataInputStream in = new DataInputStream(new FileInputStream(meta))) {
                String storedUrl = in.readUTF();
                expectedTag = in.readUTF();
                long storedTotal = in.readLong();
                long storedOff = in.readLong();
                if (url.equals(storedUrl) && part.length() == storedOff && storedOff > 0) {
                    offset = storedOff;
                    if (expectedSize <= 0) expectedSize = storedTotal;
                }
            } catch (IOException ignored) { offset = 0; expectedTag = ""; }
        }

        long total = expectedSize;
        for (int attempt = 0; attempt < 4; attempt++) {
            HttpURLConnection c = null;
            try {
                if (hooks.cancelled()) throw new InterruptedIOException("cancelled");
                if (hooks.paused()) throw new PauseException();
                if (!hooks.wifiAllowed()) return new Outcome("paused", part, part.length(), "", "offline", "仅 Wi-Fi 下载已开启，等待 Wi-Fi。");

                String currentUrl = url;
                for (int hop = 0; hop < 6; hop++) {
                    c = (HttpURLConnection) new URL(currentUrl).openConnection();
                    c.setInstanceFollowRedirects(false);
                    c.setConnectTimeout(15000);
                    c.setReadTimeout(30000);
                    c.setRequestProperty("Accept-Encoding", "identity");
                    if (offset > 0) {
                        c.setRequestProperty("Range", "bytes=" + offset + "-");
                        if (!expectedTag.isEmpty()) c.setRequestProperty("If-Range", expectedTag);
                    }
                    hooks.onConnection(c);
                    int status = c.getResponseCode();
                    if (status >= 300 && status < 400) {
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

                int status = c.getResponseCode();
                String etag = c.getHeaderField("ETag");
                if (offset > 0) {
                    String cr = c.getHeaderField("Content-Range");
                    long[] crv = GeneralFilePlan.parseContentRange(cr);
                    boolean tagOk = !expectedTag.isEmpty() && expectedTag.equals(etag);
                    if (status != 206 || !tagOk || crv == null || crv[0] != offset) {
                        c.disconnect();
                        hooks.onConnection(null);
                        c = null;
                        offset = 0;
                        try (FileOutputStream trunc = new FileOutputStream(part, false)) { trunc.flush(); }
                        try { saveMeta(meta, url, "", total, 0); }
                        catch (IOException metaErr) { if (RangeFile.isLowSpace(metaErr)) throw metaErr; }
                        continue;
                    }
                    if (crv[2] > 0) total = crv[2];
                } else {
                    if (status == 416) {
                        offset = 0;
                        continue;
                    }
                    if (status != 200 && status != 206) throw new RangeFile.HttpStatusException(status);
                    if (status == 206) {
                        long[] crv = GeneralFilePlan.parseContentRange(c.getHeaderField("Content-Range"));
                        if (crv == null || crv[0] != 0) {
                            throw new RangeFile.Invalid();
                        }
                        if (crv[2] > 0) total = crv[2];
                    } else {
                        long cl = c.getContentLengthLong();
                        if (cl >= 0) total = cl;
                    }
                    String st = GeneralFilePlan.strongTag(etag);
                    expectedTag = st;
                    String ct = String.valueOf(c.getContentType()).toLowerCase(Locale.ROOT);
                    if (ct.contains("text/html") || ct.contains("application/xhtml")) {
                        return new Outcome("failed", part, 0, "", "not_a_file", "返回的是网页而非文件。");
                    }
                }

                long bytesWindow = 0;
                long lastLog = System.currentTimeMillis();
                try (InputStream in = c.getInputStream();
                     RandomAccessFile out = new RandomAccessFile(part, "rw")) {
                    out.setLength(offset);
                    out.seek(offset);
                    byte[] buf = new byte[65536];
                    long nextSave = offset + 2 * 1024 * 1024;
                    for (int n; (n = in.read(buf)) != -1; ) {
                        if (hooks.cancelled() || Thread.currentThread().isInterrupted()) throw new InterruptedIOException("cancelled");
                        if (hooks.paused()) throw new PauseException();
                        if (total > 0 && offset + n > total) throw new IOException("overflow beyond content length");
                        bucket.acquire(n);
                        out.write(buf, 0, n);
                        offset += n;
                        bytesWindow += n;
                        long now = System.currentTimeMillis();
                        long dt = now - lastLog;
                        if (dt >= 300) {
                            long bps = bytesWindow * 1000L / Math.max(1L, dt);
                            hooks.progress(offset, total, bps);
                            lastLog = now; bytesWindow = 0;
                        }
                        if (offset >= nextSave) {
                            out.getFD().sync();
                            // Periodic checkpoint best-effort; pause/completion enforce strict save below.
                            try { saveMeta(meta, url, expectedTag, total, offset); }
                            catch (IOException metaErr) { if (RangeFile.isLowSpace(metaErr)) throw metaErr; }
                            nextSave = offset + 4 * 1024 * 1024;
                        }
                    }
                    out.getFD().sync();
                    try { saveMeta(meta, url, expectedTag, total, offset); }
                    catch (IOException metaErr) { if (RangeFile.isLowSpace(metaErr)) throw metaErr; }
                    hooks.progress(offset, total, 0);
                }
                if (total > 0 && offset != total) {
                    if (attempt < 3) { if (sleepQuiet(500L * (attempt + 1))) continue; else return cancelledOutcome(part, offset); }
                    return new Outcome("failed", part, offset, "", "incomplete", "文件长度与服务器声明不一致。");
                }
                String sha = GeneralFilePlan.sha256Hex(part);
                if (expectedSha256 != null && !expectedSha256.isEmpty() && !expectedSha256.equalsIgnoreCase(sha)) {
                    return new Outcome("failed", part, offset, sha, "checksum_mismatch", "SHA-256 校验失败，未发布成品。");
                }
                meta.delete();
                return new Outcome("completed", part, offset, sha, "", "");
            } catch (PauseException stop) {
                try { saveMeta(meta, url, expectedTag, total, offset); }
                catch (IOException metaErr) {
                    if (RangeFile.isLowSpace(metaErr)) return new Outcome("failed", part, offset, "", "disk_full", "手机存储空间不足，暂停断点未能保存。");
                    return new Outcome("failed", part, offset, "", "checkpoint_failed", "暂停断点写入失败，请检查存储空间后重试。");
                }
                return new Outcome("paused", part, offset, "", "paused", "已暂停，断点已保留。");
            } catch (InterruptedIOException stop) {
                try { saveMeta(meta, url, expectedTag, total, offset); }
                catch (IOException metaErr) {
                    if (hooks.cancelled()) return new Outcome("cancelled", part, part.length(), "", "cancelled", "已取消。");
                    if (RangeFile.isLowSpace(metaErr)) return new Outcome("failed", part, offset, "", "disk_full", "手机存储空间不足，断点未能保存。");
                    return new Outcome("failed", part, offset, "", "checkpoint_failed", "断点写入失败，请检查存储空间后重试。");
                }
                if (hooks.cancelled()) return new Outcome("cancelled", part, offset, "", "cancelled", "已取消。");
                if (attempt < 3) { if (sleepQuiet(400L * (attempt + 1))) continue; else return cancelledOutcome(part, offset); }
                return new Outcome("failed", part, offset, "", "timeout", "网络中断或超时，可从断点重试。");
            } catch (RangeFile.HttpStatusException e) {
                if (!e.retryable() || attempt >= 3) {
                    return new Outcome("failed", part, part.length(), "", "http_" + e.status, classifyMessage(e));
                }
                if (!sleepQuiet(600L * (attempt + 1))) return cancelledOutcome(part, part.length());
            } catch (IOException e) {
                if (hooks.cancelled()) return cancelledOutcome(part, part.length());
                if (hooks.paused()) return new Outcome("paused", part, part.length(), "", "paused", "已暂停。");
                if (RangeFile.isLowSpace(e)) return new Outcome("failed", part, part.length(), "", "disk_full", "手机存储空间不足，请清理后重试。");
                if (attempt >= 3) return new Outcome("failed", part, part.length(), "", "network", classifyMessage(e));
                if (!sleepQuiet(500L * (attempt + 1))) return cancelledOutcome(part, part.length());
            } finally {
                hooks.onConnection(null);
                if (c != null) c.disconnect();
            }
        }
        return new Outcome("failed", part, part.length(), "", "retry", "多次重试失败。");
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

    private static void saveMeta(File meta, String url, String tag, long total, long offset) throws IOException {
        File tmp = new File(meta.getParentFile(), meta.getName() + "." + System.nanoTime() + ".tmp");
        try (FileOutputStream fos = new FileOutputStream(tmp); DataOutputStream out = new DataOutputStream(fos)) {
            out.writeUTF(url); out.writeUTF(tag == null ? "" : tag);
            out.writeLong(total); out.writeLong(offset);
            out.flush(); fos.getFD().sync();
        } catch (IOException e) {
            try { Files.deleteIfExists(tmp.toPath()); } catch (IOException ignored) {}
            throw e;
        }
        try {
            Files.move(tmp.toPath(), meta.toPath(), StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
        } catch (java.nio.file.AtomicMoveNotSupportedException ex) {
            Files.move(tmp.toPath(), meta.toPath(), StandardCopyOption.REPLACE_EXISTING);
        }
    }

    private static boolean sleepQuiet(long ms) {
        try { Thread.sleep(ms); return true; }
        catch (InterruptedException e) { Thread.currentThread().interrupt(); return false; }
    }

    private static String classifyMessage(Throwable t) {
        if (t instanceof RangeFile.HttpStatusException) {
            int code = ((RangeFile.HttpStatusException) t).status;
            if (code == 401 || code == 403) return "访问被拒绝（HTTP " + code + "），链接可能已过期。";
            if (code == 404 || code == 410) return "文件不存在或已失效（HTTP " + code + "）。";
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
