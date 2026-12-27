package app.link.mobile;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URI;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.function.BooleanSupplier;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import app.link.mobile.CnMediaGuard.Response;
import app.link.mobile.CnMediaGuard.Transport;
import app.link.mobile.CnMediaModels.CnMediaError;
import app.link.mobile.CnMediaModels.CnMediaError.Code;
import app.link.mobile.CnMediaModels.DownloadEntry;
import app.link.mobile.CnMediaModels.DownloadPlan;
import app.link.mobile.CnMediaModels.MediaItem;
import app.link.mobile.CnMediaModels.Post;
import app.link.mobile.CnMediaModels.PostRef;

/**
 * Pure-Java media downloader with temp staging, candidate failover, 403/expiry
 * single refresh, strict Range validation (never splices bytes from different
 * candidates), magic-byte verification (rejects HTML error pages on HTTP 200),
 * and per-item batch summaries for partial-failure retry.
 */
public final class CnMediaDownloader {
    private CnMediaDownloader() {}

    private static final Pattern CONTENT_RANGE_RE =
            Pattern.compile("(?i)bytes\\s+(\\d+)-(\\d+)/(\\d+|\\*)");

    public interface Progress {
        void onProgress(DownloadEntry entry, long received, long total);
    }

    public interface Refresher {
        /** Re-resolves the original PostRef once on 403/expired; returns updated Post or throws. */
        Post refresh(PostRef ref) throws CnMediaError;
    }

    public enum ItemStatus { SUCCESS, FAILED, SKIPPED }

    public static final class ItemResult {
        public final DownloadEntry entry;
        public final ItemStatus status;
        public final File file;
        public final long bytes;
        public final String errorMessage;
        public final Code errorCode;

        public ItemResult(DownloadEntry entry, ItemStatus status, File file,
                          long bytes, Code errorCode, String errorMessage) {
            this.entry = entry;
            this.status = status;
            this.file = file;
            this.bytes = bytes;
            this.errorCode = errorCode;
            this.errorMessage = errorMessage == null ? "" : errorMessage;
        }
    }

    public static final class BatchSummary {
        public final List<ItemResult> results;
        public final int succeeded;
        public final int failed;
        public final int skipped;

        public BatchSummary(List<ItemResult> results) {
            this.results = Collections.unmodifiableList(new ArrayList<>(results));
            int s = 0, f = 0, k = 0;
            for (ItemResult r : results) {
                if (r.status == ItemStatus.SUCCESS) s++;
                else if (r.status == ItemStatus.FAILED) f++;
                else k++;
            }
            this.succeeded = s;
            this.failed = f;
            this.skipped = k;
        }

        public String summaryText() {
            return "成功 " + succeeded + " · 失败 " + failed + (skipped > 0 ? " · 跳过 " + skipped : "");
        }

        public List<DownloadEntry> failedEntries() {
            List<DownloadEntry> out = new ArrayList<>();
            for (ItemResult r : results) {
                if (r.status == ItemStatus.FAILED) out.add(r.entry);
            }
            return out;
        }
    }

    /** Downloads a batch of entries into stageDir; already-existing valid targets are skipped. */
    public static BatchSummary downloadAll(DownloadPlan plan, File stageDir, Transport transport,
                                           Refresher refresher, Progress progress,
                                           BooleanSupplier cancelled) {
        List<ItemResult> results = new ArrayList<>();
        boolean refreshedOnce = false;
        Map<String, List<String>> refreshedCandidates = Collections.emptyMap();
        for (DownloadEntry entry : plan.entries) {
            if (cancelled != null && cancelled.getAsBoolean()) {
                results.add(new ItemResult(entry, ItemStatus.FAILED, null, 0,
                        Code.CANCELLED, "已取消。"));
                continue;
            }
            File existing = findExisting(stageDir, entry);
            if (existing != null && existing.length() > 0) {
                results.add(new ItemResult(entry, ItemStatus.SKIPPED, existing,
                        existing.length(), null, ""));
                continue;
            }
            List<String> candidates = refreshedCandidates.containsKey(entry.selection)
                    ? refreshedCandidates.get(entry.selection) : entry.candidates;
            try {
                File saved = downloadOne(entry, candidates, stageDir, transport, progress, cancelled);
                results.add(new ItemResult(entry, ItemStatus.SUCCESS, saved, saved.length(), null, ""));
            } catch (CnMediaError firstErr) {
                if (firstErr.code == Code.PAGE_ACCESS && refresher != null && !refreshedOnce
                        && plan.postRef != null) {
                    refreshedOnce = true;
                    try {
                        Post updated = refresher.refresh(plan.postRef);
                        if (!samePost(plan.postRef, updated.ref)) {
                            throw new CnMediaError(Code.ID_MISMATCH, "刷新后的作品与原作品不一致，请重新预览。");
                        }
                        refreshedCandidates = matchCandidates(updated);
                        List<String> nextUrls = refreshedCandidates.get(entry.selection);
                        if (nextUrls == null || nextUrls.isEmpty()) {
                            throw new CnMediaError(Code.SELECTION_CHANGED, "选中的媒体已变化，请重新预览作品。");
                        }
                        File saved = downloadOne(entry, nextUrls, stageDir, transport, progress, cancelled);
                        results.add(new ItemResult(entry, ItemStatus.SUCCESS, saved, saved.length(), null, ""));
                        continue;
                    } catch (CnMediaError refreshErr) {
                        results.add(new ItemResult(entry, ItemStatus.FAILED, null, 0,
                                refreshErr.code, refreshErr.getMessage()));
                        continue;
                    }
                }
                results.add(new ItemResult(entry, ItemStatus.FAILED, null, 0,
                        firstErr.code, firstErr.getMessage()));
            }
        }
        return new BatchSummary(results);
    }

    /** Downloads a single entry trying candidates in order, with strict validation & resume check. */
    public static File downloadOne(DownloadEntry entry, List<String> candidates, File stageDir,
                                   Transport transport, Progress progress,
                                   BooleanSupplier cancelled) throws CnMediaError {
        if (candidates == null || candidates.isEmpty()) {
            throw new CnMediaError(Code.NO_MEDIA, "没有可用的媒体下载地址。");
        }
        if (!stageDir.exists() && !stageDir.mkdirs()) {
            throw new CnMediaError(Code.MEDIA_FAILED, "无法创建临时下载目录。");
        }
        Transport tx = transport == null ? CnMediaGuard.HTTP : transport;
        CnMediaError lastError = null;
        for (String url : candidates) {
            if (cancelled != null && cancelled.getAsBoolean()) {
                throw new CnMediaError(Code.CANCELLED, "已取消下载。");
            }
            try {
                return attemptCandidate(entry, url, stageDir, tx, progress, cancelled);
            } catch (CnMediaError e) {
                lastError = e;
                if (e.code == Code.CANCELLED || e.code == Code.RATE_LIMITED
                        || e.code == Code.MEDIA_TOO_LARGE) {
                    throw e;
                }
                // Failover to next candidate on 403/404/network/type/truncation
            }
        }
        throw lastError != null ? lastError
                : new CnMediaError(Code.MEDIA_FAILED, "媒体下载失败，请重试。");
    }

    private static File attemptCandidate(DownloadEntry entry, String startUrl, File stageDir,
                                         Transport tx, Progress progress,
                                         BooleanSupplier cancelled) throws CnMediaError {
        String current = startUrl;
        File partFile = new File(stageDir, "." + entry.taskId + ".part");
        File metaFile = new File(stageDir, "." + entry.taskId + ".etag");
        long existingBytes = partFile.isFile() ? partFile.length() : 0L;
        String savedTag = readSmallText(metaFile);
        String candidateDigest = CnMediaModels.digest16(startUrl.split("\\?", 2)[0]);

        for (int hop = 0; hop < CnMediaModels.MAX_REDIRECTS; hop++) {
            if (cancelled != null && cancelled.getAsBoolean()) {
                throw new CnMediaError(Code.CANCELLED, "已取消下载。");
            }
            URI u = CnMediaGuard.parseSafeUri(current);
            if (u == null || !"https".equalsIgnoreCase(u.getScheme())
                    || !CnMediaGuard.isAllowedMediaHost(entry.site, u.getHost())) {
                throw new CnMediaError(Code.BLOCKED_HOST, "该媒体地址不允许下载。");
            }

            Map<String, String> headers = new LinkedHashMap<>();
            headers.put("User-Agent", CnMediaGuard.DESKTOP_UA);
            headers.put("Accept", entry.mimeFamily + "*,application/octet-stream");
            if (entry.referer != null && !entry.referer.isEmpty()) {
                headers.put("Referer", entry.referer);
            }
            // Only send Range when we have a strong ETag tied to the same candidate identity.
            boolean canResume = existingBytes > 0 && savedTag != null
                    && savedTag.startsWith(candidateDigest + "|\"");
            String savedEtag = canResume ? savedTag.substring(candidateDigest.length() + 1) : null;
            if (canResume) {
                headers.put("Range", "bytes=" + existingBytes + "-");
                headers.put("If-Range", savedEtag);
            }

            try (Response resp = tx.open(current, headers, cancelled)) {
                int st = resp.status();
                if (st == 429) {
                    throw new CnMediaError(Code.RATE_LIMITED, "请求过于频繁，请稍后重试。",
                            CnMediaGuard.parseRetryAfterSec(resp.header("Retry-After")));
                }
                if (st >= 300 && st < 400) {
                    String loc = resp.header("Location");
                    if (loc == null || loc.trim().isEmpty()) {
                        throw new CnMediaError(Code.MEDIA_FAILED, "媒体地址跳转无效。");
                    }
                    String next = u.resolve(loc.trim()).toString();
                    String norm = CnMediaGuard.normalizeMediaUrl(entry.site, next, false);
                    if (norm == null) {
                        throw new CnMediaError(Code.BLOCKED_HOST, "媒体跳转到了不受支持的域名。");
                    }
                    current = norm;
                    continue;
                }
                if (st == 401 || st == 403) {
                    throw new CnMediaError(Code.PAGE_ACCESS, "媒体地址已过期或访问受限。");
                }
                if (st == 404 || st == 410) {
                    throw new CnMediaError(Code.NOT_FOUND, "媒体资源不存在或已失效。");
                }
                if (st != 200 && st != 206) {
                    throw new CnMediaError(Code.MEDIA_FAILED, "媒体下载失败（HTTP " + st + "）。");
                }

                String encoding = resp.header("Content-Encoding");
                if (encoding != null && !encoding.trim().isEmpty()
                        && !"identity".equalsIgnoreCase(encoding.trim())) {
                    throw new CnMediaError(Code.MEDIA_FAILED, "媒体返回了不支持的压缩编码。");
                }
                String contentType = resp.header("Content-Type");
                String mime = CnMediaGuard.declaredMime(contentType);
                if (!mime.isEmpty() && !mime.startsWith(entry.mimeFamily)
                        && !"application/octet-stream".equals(mime)) {
                    throw new CnMediaError(Code.MEDIA_TYPE, "返回内容不是预期的图片、视频或音频。");
                }

                boolean append = false;
                long expectedTotal = resp.contentLength();
                if (st == 206) {
                    if (!canResume) {
                        throw new CnMediaError(Code.RANGE_MISMATCH, "断点校验不匹配，已拒绝拼接。");
                    }
                    String range = resp.header("Content-Range");
                    Matcher rm = range == null ? null : CONTENT_RANGE_RE.matcher(range.trim());
                    if (rm == null || !rm.matches()) {
                        throw new CnMediaError(Code.RANGE_MISMATCH, "服务器返回了无效的断点范围。");
                    }
                    long rangeStart = Long.parseLong(rm.group(1));
                    if (rangeStart != existingBytes) {
                        throw new CnMediaError(Code.RANGE_MISMATCH, "断点起点不一致，已拒绝拼接。");
                    }
                    String totalStr = rm.group(3);
                    if (!"*".equals(totalStr)) {
                        expectedTotal = Long.parseLong(totalStr);
                    } else if (expectedTotal >= 0) {
                        expectedTotal = existingBytes + expectedTotal;
                    }
                    append = true;
                } else {
                    // HTTP 200: restart cleanly (never append a 200 body onto a partial file!)
                    existingBytes = 0L;
                }

                long respLen = resp.contentLength();
                if (respLen > CnMediaModels.MEDIA_LIMIT_BYTES
                        || (expectedTotal > 0 && expectedTotal > CnMediaModels.MEDIA_LIMIT_BYTES)) {
                    throw new CnMediaError(Code.MEDIA_TOO_LARGE, "媒体文件超过 256 MiB，无法下载。");
                }

                String etag = resp.header("ETag");
                if (etag != null && etag.startsWith("\"") && etag.endsWith("\"")) {
                    writeSmallText(metaFile, candidateDigest + "|" + etag);
                } else if (!append) {
                    metaFile.delete();
                }

                long received = append ? existingBytes : 0L;
                long writtenThisAttempt = 0L;
                InputStream in = resp.body();
                if (in == null) {
                    throw new CnMediaError(Code.MEDIA_EMPTY, "媒体文件为空，无法下载。");
                }
                try (OutputStream out = new FileOutputStream(partFile, append)) {
                    byte[] buf = new byte[16384];
                    int n;
                    while ((n = in.read(buf)) != -1) {
                        if (cancelled != null && cancelled.getAsBoolean()) {
                            throw new CnMediaError(Code.CANCELLED, "已取消下载。");
                        }
                        writtenThisAttempt += n;
                        received += n;
                        if (received > CnMediaModels.MEDIA_LIMIT_BYTES) {
                            throw new CnMediaError(Code.MEDIA_TOO_LARGE, "媒体文件超过 256 MiB，无法下载。");
                        }
                        out.write(buf, 0, n);
                        if (progress != null) progress.onProgress(entry, received, expectedTotal);
                    }
                }
                if (received <= 0) {
                    partFile.delete();
                    metaFile.delete();
                    throw new CnMediaError(Code.MEDIA_EMPTY, "媒体文件为空，无法下载。");
                }
                if (respLen >= 0 && writtenThisAttempt != respLen) {
                    throw new CnMediaError(Code.MEDIA_FAILED, "下载数据不完整，已保留临时断点。");
                }
                if (expectedTotal > 0 && received != expectedTotal) {
                    throw new CnMediaError(Code.MEDIA_FAILED, "下载数据长度不一致。");
                }

                // Reuse the exact same verifier called by TransferService.save() in production.
                String realExt;
                try {
                    realExt = CnMediaGuard.verifyStagedFile(partFile, entry.mimeFamily);
                } catch (CnMediaError verifyErr) {
                    partFile.delete();
                    metaFile.delete();
                    throw verifyErr;
                }
                String finalName = entry.filename;
                if (realExt != null) {
                    int dot = finalName.lastIndexOf('.');
                    String curExt = dot >= 0 ? finalName.substring(dot).toLowerCase(Locale.ROOT) : "";
                    if (".jpeg".equals(curExt)) curExt = ".jpg";
                    if (!realExt.equals(curExt)) {
                        String stem = dot >= 0 ? finalName.substring(0, dot) : finalName;
                        finalName = stem + realExt;
                    }
                }
                File target = uniqueTarget(stageDir, finalName);
                if (!partFile.renameTo(target)) {
                    throw new CnMediaError(Code.MEDIA_FAILED, "无法保存已下载的媒体文件。");
                }
                metaFile.delete();
                return target;
            } catch (IOException | IllegalArgumentException e) {
                if (cancelled != null && cancelled.getAsBoolean()) {
                    throw new CnMediaError(Code.CANCELLED, "已取消下载。");
                }
                throw new CnMediaError(Code.MEDIA_FAILED, "媒体下载失败，请重试。");
            }
        }
        throw new CnMediaError(Code.MEDIA_FAILED, "媒体跳转次数过多。");
    }

    private static boolean samePost(PostRef a, PostRef b) {
        return a != null && b != null && a.site == b.site && !a.postId.isEmpty()
                && a.postId.equals(b.postId);
    }

    private static Map<String, List<String>> matchCandidates(Post updated) {
        Map<String, List<String>> map = new LinkedHashMap<>();
        for (MediaItem item : updated.items) {
            map.put(item.selection(), item.candidates);
        }
        return map;
    }

    private static File findExisting(File dir, DownloadEntry entry) {
        File direct = new File(dir, entry.filename);
        return direct.isFile() ? direct : null;
    }

    private static File uniqueTarget(File dir, String name) {
        File direct = new File(dir, name);
        if (!direct.exists()) return direct;
        int dot = name.lastIndexOf('.');
        String stem = dot >= 0 ? name.substring(0, dot) : name;
        String ext = dot >= 0 ? name.substring(dot) : "";
        for (int i = 1; i <= 32; i++) {
            File alt = new File(dir, stem + " (" + i + ")" + ext);
            if (!alt.exists()) return alt;
        }
        return new File(dir, stem + " (" + System.currentTimeMillis() + ")" + ext);
    }

    private static byte[] readHead(File file, int maxBytes) throws IOException {
        int size = (int) Math.min(maxBytes, file.length());
        byte[] buf = new byte[size];
        try (InputStream in = new FileInputStream(file)) {
            int off = 0;
            while (off < size) {
                int r = in.read(buf, off, size - off);
                if (r <= 0) break;
                off += r;
            }
        }
        return buf;
    }

    private static String readSmallText(File file) {
        if (!file.isFile() || file.length() > 512) return null;
        try {
            byte[] data = readHead(file, (int) file.length());
            return new String(data, java.nio.charset.StandardCharsets.UTF_8).trim();
        } catch (IOException e) {
            return null;
        }
    }

    private static void writeSmallText(File file, String value) {
        try (OutputStream out = new FileOutputStream(file)) {
            out.write(value.getBytes(java.nio.charset.StandardCharsets.UTF_8));
        } catch (IOException ignored) {}
    }
}
