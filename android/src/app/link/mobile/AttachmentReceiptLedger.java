package app.link.mobile;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Base64;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Pure-JDK cross-restart attachment receipt ledger for S08-3.
 *
 * <p>The main file is verified and locked by SHA-256. Attachments are tracked
 * independently so a partial success can retry only failed/pending items while
 * preserving successful receipts and the unchanged main file. Cancelled batches
 * (including cancelled MP3 transcode) never report COMPLETED.</p>
 */
public final class AttachmentReceiptLedger {
    private static final String VERSION_LINE = "version=1";
    private static final int MAX_FAILURE_CODE_LENGTH = 48;

    public record MainFile(String workEpisodeKey, String relativePath,
                           String sha256Hex, boolean verified) {
        public MainFile {
            workEpisodeKey = requireText(workEpisodeKey, "workEpisodeKey");
            relativePath = requireText(relativePath, "relativePath");
            if (sha256Hex == null)
                throw new IllegalArgumentException("sha256Hex 不能为空");
            sha256Hex = sha256Hex.trim();
            if (!sha256Hex.matches("[0-9a-f]{64}"))
                throw new IllegalArgumentException("sha256Hex 必须为 64 位小写十六进制");
        }
    }

    public record Attachment(String attachKey, String kindLabel, String relativePath) {
        public Attachment {
            attachKey = requireText(attachKey, "attachKey");
            kindLabel = requireText(kindLabel, "kindLabel");
            relativePath = requireText(relativePath, "relativePath");
        }
    }

    public record Receipt(String attachKey, boolean success, String sha256OrNull,
                          String pathOrNull) {
        public Receipt {
            attachKey = requireText(attachKey, "attachKey");
            if (success) {
                if (pathOrNull == null || pathOrNull.trim().isEmpty())
                    throw new IllegalArgumentException("成功回执 path 不能为空");
                pathOrNull = pathOrNull.trim();
                sha256OrNull = normalizeReceiptSha(sha256OrNull);
            } else {
                pathOrNull = blankToNull(pathOrNull);
                sha256OrNull = blankToNull(sha256OrNull);
            }
        }

        public static Receipt success(String attachKey, String pathOrNull, String sha256OrNull) {
            return new Receipt(attachKey, true, sha256OrNull, pathOrNull);
        }

        public static Receipt failure(String attachKey) {
            return new Receipt(attachKey, false, null, null);
        }
    }

    public enum State { PENDING, SUCCESS, FAILED }

    public enum OverallStatus {
        NOT_READY, IN_PROGRESS, PARTIAL_SUCCESS, COMPLETED, CANCELLED
    }

    private static final class Entry {
        Attachment attachment;
        State state = State.PENDING;
        String receiptSha256OrNull;
        String receiptPathOrNull;
        String failureReason;

        Entry(Attachment attachment) {
            this.attachment = attachment;
        }
    }

    private final LinkedHashMap<String, Entry> entries = new LinkedHashMap<>();
    private MainFile mainFile;
    private boolean cancelled;
    private boolean published;

    public synchronized void setMainFile(MainFile newMain) {
        if (newMain == null) throw new IllegalArgumentException("MainFile 不能为空");
        if (mainFile != null && mainFile.verified()
                && !mainFile.sha256Hex().equals(newMain.sha256Hex())) {
            throw new IllegalStateException("主文件成品摘要已锁定，拒绝覆盖不同成品");
        }
        if (mainFile != null && mainFile.verified() && newMain.verified()
                && mainFile.sha256Hex().equals(newMain.sha256Hex())) {
            return; // same verified digest: idempotent
        }
        if (mainFile != null && mainFile.verified()
                && mainFile.sha256Hex().equals(newMain.sha256Hex())) {
            return; // never downgrade an already verified digest with same sha
        }
        mainFile = newMain;
    }

    public synchronized MainFile mainFile() { return mainFile; }

    public synchronized boolean isCancelled() { return cancelled; }

    public synchronized boolean isPublished() { return published; }

    /**
     * Register attachment metadata by unique attachKey. Re-registering the same
     * key updates metadata but preserves an existing SUCCESS receipt (and any
     * existing state/failure reason) rather than resetting it.
     */
    public synchronized void registerAttachment(Attachment attachment) {
        if (attachment == null) throw new IllegalArgumentException("Attachment 不能为空");
        Entry existing = entries.get(attachment.attachKey());
        if (existing == null) {
            entries.put(attachment.attachKey(), new Entry(attachment));
            published = false;
        } else {
            existing.attachment = attachment;
        }
    }

    public synchronized void recordReceipt(Receipt receipt) {
        if (receipt == null) throw new IllegalArgumentException("Receipt 不能为空");
        Entry entry = entries.get(receipt.attachKey());
        if (entry == null)
            throw new IllegalArgumentException("附件未登记：" + receipt.attachKey());
        if (entry.state == State.SUCCESS) {
            // Successful receipt is sticky and idempotent; repeated/failure callbacks
            // never erase an already accepted attachment.
            return;
        }
        if (receipt.success()) {
            entry.state = State.SUCCESS;
            entry.receiptSha256OrNull = receipt.sha256OrNull();
            entry.receiptPathOrNull = receipt.pathOrNull();
            entry.failureReason = null;
        } else {
            entry.state = State.FAILED;
            entry.receiptSha256OrNull = null;
            entry.receiptPathOrNull = null;
            entry.failureReason = "FAILED";
            published = false;
        }
    }

    public synchronized void recordReceipt(String attachKey, boolean success,
                                           String sha256OrNull, String pathOrNull) {
        recordReceipt(new Receipt(attachKey, success, sha256OrNull, pathOrNull));
    }

    /** Record a sanitized failure reason code (no raw URL, query or stack trace stored). */
    public synchronized void recordFailure(String attachKey, String reasonCode) {
        String key = requireText(attachKey, "attachKey");
        Entry entry = entries.get(key);
        if (entry == null) throw new IllegalArgumentException("附件未登记：" + key);
        if (entry.state == State.SUCCESS) return; // preserve success receipt
        entry.state = State.FAILED;
        entry.receiptSha256OrNull = null;
        entry.receiptPathOrNull = null;
        entry.failureReason = sanitizeFailureReason(reasonCode);
        published = false;
    }

    /**
     * MP3/transcode result guard: cancelled=true always records FAILED with
     * reason "转码已取消", even if the caller mistakenly passes success=true.
     */
    public synchronized void recordTranscodeResult(Attachment item, boolean success,
                                                   boolean cancelled, String path,
                                                   String sha256Hex) {
        if (item == null) throw new IllegalArgumentException("Attachment 不能为空");
        registerAttachment(item);
        Entry entry = entries.get(item.attachKey());
        if (cancelled) {
            entry.state = State.FAILED;
            entry.receiptSha256OrNull = null;
            entry.receiptPathOrNull = null;
            entry.failureReason = "转码已取消";
            published = false;
            return;
        }
        if (success) {
            Receipt receipt = new Receipt(item.attachKey(), true, sha256Hex, path);
            if (entry.state == State.SUCCESS) return;
            entry.state = State.SUCCESS;
            entry.receiptSha256OrNull = receipt.sha256OrNull();
            entry.receiptPathOrNull = receipt.pathOrNull();
            entry.failureReason = null;
            return;
        }
        if (entry.state == State.SUCCESS) return;
        entry.state = State.FAILED;
        entry.receiptSha256OrNull = null;
        entry.receiptPathOrNull = null;
        entry.failureReason = "转码失败";
        published = false;
    }

    public synchronized void cancelBatch() {
        cancelled = true;
    }

    /**
     * Start a new retry round: clear cancelled and reset non-SUCCESS entries to
     * PENDING while keeping all SUCCESS receipts and the verified main file.
     */
    public synchronized void uncancelForRetry() {
        cancelled = false;
        published = false;
        for (Entry entry : entries.values()) {
            if (entry.state == State.SUCCESS) continue;
            entry.state = State.PENDING;
            entry.receiptSha256OrNull = null;
            entry.receiptPathOrNull = null;
            entry.failureReason = null;
        }
    }

    /** Mark the published output only after main file and every attachment are success. */
    public synchronized void markPublished() {
        if (summarize() != OverallStatus.COMPLETED)
            throw new IllegalStateException("仅主文件与全部附件均成功后，才可标记发布完成");
        published = true;
    }

    public synchronized OverallStatus summarize() {
        return summarize(false);
    }

    /**
     * Real-time state machine (priority: CANCELLED > NOT_READY > failed/pending):
     * cancelled -> CANCELLED; unverified/missing main -> NOT_READY; any FAILED ->
     * PARTIAL_SUCCESS; pending only -> IN_PROGRESS (or PARTIAL_SUCCESS when
     * batchFinished=true); all SUCCESS (including zero attachments) -> COMPLETED.
     */
    public synchronized OverallStatus summarize(boolean batchFinished) {
        if (cancelled) return OverallStatus.CANCELLED;
        if (mainFile == null || !mainFile.verified()) return OverallStatus.NOT_READY;
        boolean anyFailed = false;
        boolean anyPending = false;
        for (Entry entry : entries.values()) {
            if (entry.state == State.FAILED) anyFailed = true;
            else if (entry.state == State.PENDING) anyPending = true;
        }
        if (anyFailed) return OverallStatus.PARTIAL_SUCCESS;
        if (anyPending) {
            return batchFinished ? OverallStatus.PARTIAL_SUCCESS : OverallStatus.IN_PROGRESS;
        }
        return OverallStatus.COMPLETED;
    }

    /** Non-SUCCESS attachments in registration order; the main file is never included. */
    public synchronized List<Attachment> retryPlan() {
        List<Attachment> plan = new ArrayList<>();
        for (Entry entry : entries.values())
            if (entry.state != State.SUCCESS) plan.add(entry.attachment);
        return Collections.unmodifiableList(plan);
    }

    public synchronized List<String> pendingOrFailedKeys() {
        List<String> keys = new ArrayList<>();
        for (Entry entry : entries.values())
            if (entry.state != State.SUCCESS) keys.add(entry.attachment.attachKey());
        return Collections.unmodifiableList(keys);
    }

    public synchronized List<Attachment> attachments() {
        List<Attachment> all = new ArrayList<>();
        for (Entry entry : entries.values()) all.add(entry.attachment);
        return Collections.unmodifiableList(all);
    }

    public synchronized Attachment attachment(String attachKey) {
        if (attachKey == null) return null;
        Entry entry = entries.get(attachKey.trim());
        return entry == null ? null : entry.attachment;
    }

    public synchronized State state(String attachKey) {
        if (attachKey == null) return null;
        Entry entry = entries.get(attachKey.trim());
        return entry == null ? null : entry.state;
    }

    public synchronized String failureReason(String attachKey) {
        if (attachKey == null) return null;
        Entry entry = entries.get(attachKey.trim());
        return entry == null ? null : entry.failureReason;
    }

    public synchronized String receiptSha256(String attachKey) {
        if (attachKey == null) return null;
        Entry entry = entries.get(attachKey.trim());
        return entry == null ? null : entry.receiptSha256OrNull;
    }

    public synchronized String receiptPath(String attachKey) {
        if (attachKey == null) return null;
        Entry entry = entries.get(attachKey.trim());
        return entry == null ? null : entry.receiptPathOrNull;
    }

    public synchronized int registeredCount() { return entries.size(); }

    public synchronized int successCount() {
        int count = 0;
        for (Entry entry : entries.values()) if (entry.state == State.SUCCESS) count++;
        return count;
    }

    public synchronized int failedCount() {
        int count = 0;
        for (Entry entry : entries.values()) if (entry.state == State.FAILED) count++;
        return count;
    }

    public synchronized int pendingCount() {
        int count = 0;
        for (Entry entry : entries.values()) if (entry.state == State.PENDING) count++;
        return count;
    }

    public synchronized List<String> toLines() {
        List<String> lines = new ArrayList<>();
        lines.add(VERSION_LINE);
        lines.add("cancelled=" + (cancelled ? "1" : "0"));
        lines.add("published=" + (published ? "1" : "0"));
        if (mainFile != null) {
            lines.add("main=" + encodeField(mainFile.workEpisodeKey())
                    + "\t" + encodeField(mainFile.relativePath())
                    + "\t" + encodeField(mainFile.sha256Hex())
                    + "\t" + (mainFile.verified() ? "1" : "0"));
        }
        for (Entry entry : entries.values()) {
            lines.add("att=" + encodeField(entry.attachment.attachKey())
                    + "\t" + encodeField(entry.attachment.kindLabel())
                    + "\t" + encodeField(entry.attachment.relativePath())
                    + "\t" + entry.state.name()
                    + "\t" + encodeField(entry.receiptSha256OrNull)
                    + "\t" + encodeField(entry.receiptPathOrNull)
                    + "\t" + encodeField(entry.failureReason));
        }
        return Collections.unmodifiableList(lines);
    }

    /**
     * Tolerant cold-start load: blank/comment/bad-version/missing-field/Base64
     * damaged lines are skipped while other valid lines continue. Invalid main
     * sha256 records ignore the main record (remains NOT_READY); never throws.
     */
    public static AttachmentReceiptLedger fromLines(List<String> lines) {
        AttachmentReceiptLedger ledger = new AttachmentReceiptLedger();
        if (lines == null) return ledger;
        boolean loadedCancelled = false;
        boolean loadedPublished = false;
        for (String raw : lines) {
            if (raw == null) continue;
            String line = raw;
            if (line.startsWith("\uFEFF")) line = line.substring(1);
            if (line.endsWith("\r")) line = line.substring(0, line.length() - 1);
            String trimmed = line.trim();
            if (trimmed.isEmpty() || trimmed.startsWith("#")) continue;
            if (line.startsWith("version=")) {
                // Only version=1 semantics are known; mismatched version lines are
                // skipped without aborting other recognizable/valid lines.
                continue;
            }
            if (line.startsWith("cancelled=")) {
                Boolean parsed = parseBooleanValue(line.substring("cancelled=".length()).trim());
                if (parsed != null) loadedCancelled = parsed;
                continue;
            }
            if (line.startsWith("published=")) {
                Boolean parsed = parseBooleanValue(line.substring("published=".length()).trim());
                if (parsed != null) loadedPublished = parsed;
                continue;
            }
            if (line.startsWith("main=")) {
                try {
                    String[] parts = line.substring("main=".length()).split("\t", -1);
                    if (parts.length != 4) continue;
                    String key = decodeField(parts[0]);
                    String path = decodeField(parts[1]);
                    String sha = decodeField(parts[2]);
                    boolean verified;
                    if ("1".equals(parts[3])) verified = true;
                    else if ("0".equals(parts[3])) verified = false;
                    else continue;
                    MainFile loaded = new MainFile(key, path, sha, verified);
                    try {
                        ledger.setMainFile(loaded);
                    } catch (RuntimeException ignored) {
                        // Conflicting/invalid duplicate main record is ignored.
                    }
                } catch (RuntimeException ignored) {
                    // Malformed main record: ignore it (main stays unverified/absent).
                }
                continue;
            }
            if (line.startsWith("att=")) {
                try {
                    String[] parts = line.substring("att=".length()).split("\t", -1);
                    if (parts.length != 7) continue;
                    String key = decodeField(parts[0]);
                    String label = decodeField(parts[1]);
                    String relPath = decodeField(parts[2]);
                    State state = State.valueOf(parts[3]);
                    String sha = decodeField(parts[4]);
                    String receiptPath = decodeField(parts[5]);
                    String failure = decodeField(parts[6]);
                    Attachment attachment = new Attachment(key, label, relPath);
                    if (state == State.SUCCESS) {
                        Receipt receipt = new Receipt(key, true,
                                blankToNull(sha), receiptPath);
                        ledger.registerAttachment(attachment);
                        ledger.recordReceipt(receipt);
                    } else if (state == State.FAILED) {
                        ledger.registerAttachment(attachment);
                        ledger.recordFailure(key,
                                failure == null || failure.trim().isEmpty()
                                        ? "FAILED" : failure);
                    } else {
                        ledger.registerAttachment(attachment);
                    }
                } catch (RuntimeException ignored) {
                    // Damaged/partial attachment line is skipped; valid lines survive.
                }
            }
        }
        ledger.cancelled = loadedCancelled;
        ledger.published = loadedPublished;
        return ledger;
    }

    private static Boolean parseBooleanValue(String value) {
        if (value == null) return null;
        String normalized = value.trim().toLowerCase(Locale.ROOT);
        if ("1".equals(normalized) || "true".equals(normalized)) return Boolean.TRUE;
        if ("0".equals(normalized) || "false".equals(normalized)) return Boolean.FALSE;
        return null;
    }

    private static String normalizeReceiptSha(String sha256OrNull) {
        String normalized = blankToNull(sha256OrNull);
        if (normalized == null) return null;
        normalized = normalized.toLowerCase(Locale.ROOT);
        if (!normalized.matches("[0-9a-f]{64}"))
            throw new IllegalArgumentException("成功回执 sha256 必须为 64 位十六进制");
        return normalized;
    }

    private static String sanitizeFailureReason(String raw) {
        if (raw == null) return "FAILED";
        String value = raw.trim();
        if (value.isEmpty()) return "FAILED";
        int end = value.length();
        for (int i = 0; i < value.length(); i++) {
            char ch = value.charAt(i);
            if (ch == '\r' || ch == '\n') {
                end = i;
                break;
            }
        }
        value = value.substring(0, end).trim();
        if (value.isEmpty()) return "FAILED";
        if (value.contains("://") || value.indexOf('?') >= 0 || value.indexOf('&') >= 0)
            return "FAILED";
        StringBuilder out = new StringBuilder();
        int codePoints = 0;
        boolean lastUnderscore = false;
        for (int i = 0; i < value.length(); ) {
            int cp = value.codePointAt(i);
            i += Character.charCount(cp);
            boolean allowed = Character.isLetterOrDigit(cp)
                    || cp == '_' || cp == '-' || cp == '.' || cp == ':';
            if (allowed) {
                out.appendCodePoint(cp);
                lastUnderscore = false;
            } else if (Character.isWhitespace(cp) && !lastUnderscore) {
                out.append('_');
                lastUnderscore = true;
            }
            codePoints++;
            if (out.codePointCount(0, out.length()) >= MAX_FAILURE_CODE_LENGTH) break;
        }
        if (out.length() == 0) return "FAILED";
        return out.toString();
    }

    private static String encodeField(String value) {
        String safe = value == null ? "" : value;
        return Base64.getUrlEncoder().withoutPadding()
                .encodeToString(safe.getBytes(StandardCharsets.UTF_8));
    }

    private static String decodeField(String value) {
        if (value == null) throw new IllegalArgumentException("编码字段为空");
        return new String(Base64.getUrlDecoder().decode(value), StandardCharsets.UTF_8);
    }

    private static String blankToNull(String value) {
        if (value == null) return null;
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }

    private static String requireText(String value, String label) {
        if (value == null || value.trim().isEmpty())
            throw new IllegalArgumentException(label + " 不能为空");
        return value.trim();
    }
}
