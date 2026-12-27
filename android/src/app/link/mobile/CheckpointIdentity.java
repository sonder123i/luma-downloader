package app.link.mobile;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.time.ZonedDateTime;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.util.Base64;
import java.util.Locale;

/**
 * Pure-JDK checkpoint identity, Range-response validation, cross-node reuse and
 * bounded rate-limit backoff decisions for S03.
 *
 * <p>All types are immutable/stateless and safe to share between download lanes.
 * No URL is persisted here: the initial URL is represented only by its lowercase
 * SHA-256 hex digest. Reasons never contain raw URLs, ETags or resource tags.</p>
 */
final class CheckpointIdentity {
    private CheckpointIdentity() {}

    static final String LINE_VERSION = "v=1";
    private static final DateTimeFormatter HTTP_DATE = DateTimeFormatter.RFC_1123_DATE_TIME;

    enum Decision {
        ACCEPT_RESUME,
        RESTART_FROM_ZERO_ON_NEW_FILE,
        REJECT_SOURCE_BAD_RANGE,
        VERIFY_LOCAL_COMPLETE,
        DISCARD_STALE_CHECKPOINT_AND_RESTART
    }

    enum BackoffAction {
        RETRY_AFTER_DELAY,
        GIVE_UP_RATE_LIMIT
    }

    /** Result of a Range/checkpoint decision. Only ACCEPT_RESUME permits reusing a prefix. */
    static final class RangeDecision {
        final Decision decision;
        final String reason;
        final long resumeFrom;
        final long totalLength;
        final boolean allowAppend;

        RangeDecision(Decision decision, String reason, long resumeFrom, long totalLength, boolean allowAppend) {
            this.decision = decision;
            this.reason = reason;
            this.resumeFrom = resumeFrom;
            this.totalLength = totalLength;
            this.allowAppend = allowAppend;
        }

        boolean is(Decision expected) {
            return decision == expected;
        }

        @Override public String toString() {
            return "RangeDecision{" + decision + ", resumeFrom=" + resumeFrom
                    + ", totalLength=" + totalLength + ", allowAppend=" + allowAppend
                    + ", reason=" + reason + "}";
        }
    }

    /**
     * Immutable checkpoint identity. String fields are trimmed; blank values become null.
     * Every field is Base64URL-encoded on one line, so tabs, CR/LF, '=' and non-ASCII
     * content cannot break the record or inject extra lines.
     */
    static final class Meta {
        final String etag;
        final String lastModified;
        final long totalLength;
        final String resourceTag;
        final String startUrlHash;

        Meta(String etag, String lastModified, long totalLength, String resourceTag, String startUrlHash) {
            if (totalLength < -1L) throw new IllegalArgumentException("totalLength must be -1 or >= 0");
            this.etag = normalize(etag);
            this.lastModified = normalize(lastModified);
            this.totalLength = totalLength;
            this.resourceTag = normalize(resourceTag);
            String hash = normalize(startUrlHash);
            this.startUrlHash = hash == null ? null : hash.toLowerCase(Locale.ROOT);
        }

        boolean isStrongEtag() {
            return CheckpointIdentity.isStrongEtag(etag);
        }

        boolean isWeakEtag() {
            return CheckpointIdentity.isWeakEtag(etag);
        }

        String toLine() {
            return LINE_VERSION
                    + "\tetag=" + encodeField(etag)
                    + "\tlastModified=" + encodeField(lastModified)
                    + "\ttotal=" + totalLength
                    + "\tresourceTag=" + encodeField(resourceTag)
                    + "\tstartUrlHash=" + encodeField(startUrlHash);
        }

        /**
         * Parses a v=1 line. Unknown versions, malformed tokens, duplicate fields and bad
         * Base64 return null instead of throwing. Optional fields may be absent for tolerant
         * reads (null / -1), while a missing or invalid total is rejected. Legacy binary
         * ".checkpoint" and ".seg.meta" formats are not line records and must keep their own
         * parsers; an unrecognized non-v1 line returns null.
         */
        static Meta fromLine(String line) {
            if (line == null) return null;
            try {
                String value = line;
                if (value.endsWith("\r")) value = value.substring(0, value.length() - 1);
                if (value.isEmpty() || value.indexOf('\n') >= 0 || value.indexOf('\r') >= 0) return null;
                String[] parts = value.split("\t", -1);
                if (parts.length == 0 || !LINE_VERSION.equals(parts[0])) return null;
                String etag = null;
                String lastModified = null;
                String resourceTag = null;
                String startUrlHash = null;
                long totalLength = 0L;
                boolean hasTotal = false, hasEtag = false, hasLastModified = false;
                boolean hasResourceTag = false, hasStartUrlHash = false;
                for (int i = 1; i < parts.length; i++) {
                    String part = parts[i];
                    int eq = part.indexOf('=');
                    if (eq <= 0) return null;
                    String key = part.substring(0, eq);
                    String raw = part.substring(eq + 1);
                    switch (key) {
                        case "etag":
                            if (hasEtag) return null;
                            hasEtag = true;
                            etag = decodeField(raw);
                            break;
                        case "lastModified":
                            if (hasLastModified) return null;
                            hasLastModified = true;
                            lastModified = decodeField(raw);
                            break;
                        case "total":
                            if (hasTotal || raw.isEmpty()) return null;
                            hasTotal = true;
                            totalLength = Long.parseLong(raw);
                            break;
                        case "resourceTag":
                            if (hasResourceTag) return null;
                            hasResourceTag = true;
                            resourceTag = decodeField(raw);
                            break;
                        case "startUrlHash":
                            if (hasStartUrlHash) return null;
                            hasStartUrlHash = true;
                            startUrlHash = decodeField(raw);
                            break;
                        default:
                            return null;
                    }
                }
                if (!hasTotal || totalLength < -1L) return null;
                if (startUrlHash != null && !isSha256Hex(startUrlHash)) return null;
                return new Meta(etag, lastModified, totalLength, resourceTag, startUrlHash);
            } catch (RuntimeException malformed) {
                return null;
            }
        }
    }

    /** Result of a 429 decision. GIVE_UP_RATE_LIMIT has delayMs == -1. */
    static final class BackoffDecision {
        final BackoffAction action;
        final long delayMs;
        final String reason;

        BackoffDecision(BackoffAction action, long delayMs, String reason) {
            this.action = action;
            this.delayMs = delayMs;
            this.reason = reason;
        }

        boolean isGiveUp() {
            return action == BackoffAction.GIVE_UP_RATE_LIMIT;
        }

        @Override public String toString() {
            return "BackoffDecision{" + action + ", delayMs=" + delayMs + ", reason=" + reason + "}";
        }
    }

    /**
     * Bounded 429 backoff. Exponential backoff is capped at capDelayMs, while an explicit
     * Retry-After is always honored: delay = max(cappedExponential, parsedRetryAfter).
     * Therefore the returned delay is never shorter than the server's Retry-After, even
     * when Retry-After is greater than capDelayMs.
     */
    static final class BackoffPolicy {
        final int maxAttempts;
        final long baseDelayMs;
        final long capDelayMs;

        BackoffPolicy(int maxAttempts, long baseDelayMs, long capDelayMs) {
            if (maxAttempts < 1) throw new IllegalArgumentException("maxAttempts must be >= 1");
            if (baseDelayMs < 1L) throw new IllegalArgumentException("baseDelayMs must be >= 1");
            if (capDelayMs < baseDelayMs) throw new IllegalArgumentException("capDelayMs must be >= baseDelayMs");
            this.maxAttempts = maxAttempts;
            this.baseDelayMs = baseDelayMs;
            this.capDelayMs = capDelayMs;
        }

        /**
         * @param attemptSoFar 1-based number of attempts already made for this rate limit
         * @param retryAfterHeader integer seconds or RFC-1123 HTTP-date; invalid falls back to exponential
         * @param nowEpochMs current wall clock used to convert HTTP-date to a delay
         */
        BackoffDecision onRateLimited(int attemptSoFar, String retryAfterHeader, long nowEpochMs) {
            if (attemptSoFar >= maxAttempts) {
                return new BackoffDecision(BackoffAction.GIVE_UP_RATE_LIMIT, -1L,
                        "429 限流重试次数已达上限（" + maxAttempts + " 次），已停止重试，请稍后再试。");
            }
            long exponential = exponentialDelayMs(attemptSoFar);
            long retryAfterMs = parseRetryAfterMs(retryAfterHeader, nowEpochMs);
            long delay = Math.max(exponential, retryAfterMs);
            String reason = retryAfterMs > exponential
                    ? "遵守 Retry-After，等待 " + delay + " 毫秒后重试。"
                    : "按指数退避等待 " + delay + " 毫秒后重试。";
            return new BackoffDecision(BackoffAction.RETRY_AFTER_DELAY, delay, reason);
        }

        private long exponentialDelayMs(int attemptSoFar) {
            int attempt = Math.max(1, attemptSoFar);
            long delay = baseDelayMs;
            for (int i = 1; i < attempt; i++) {
                if (delay >= capDelayMs || delay > capDelayMs / 2L) {
                    delay = capDelayMs;
                    break;
                }
                delay *= 2L;
            }
            return Math.min(delay, capDelayMs);
        }

        /** Concurrent 429 lanes only extend the shared cooldown window, never shorten it. */
        static long mergeCooldownDeadline(long currentDeadlineMs, long proposedDeadlineMs) {
            return Math.max(currentDeadlineMs, proposedDeadlineMs);
        }

        private static long parseRetryAfterMs(String header, long nowEpochMs) {
            if (header == null) return 0L;
            String value = header.trim();
            if (value.isEmpty()) return 0L;
            if (allDigits(value)) {
                try {
                    long seconds = Long.parseLong(value);
                    if (seconds <= 0L) return 0L;
                    if (seconds > Long.MAX_VALUE / 1000L) return 0L;
                    return seconds * 1000L;
                } catch (NumberFormatException overflow) {
                    return 0L;
                }
            }
            try {
                ZonedDateTime date = ZonedDateTime.parse(value, HTTP_DATE);
                long delta = date.toInstant().toEpochMilli() - nowEpochMs;
                return Math.max(0L, delta);
            } catch (DateTimeParseException | ArithmeticException invalid) {
                return 0L;
            }
        }

        private static boolean allDigits(String value) {
            if (value.isEmpty()) return false;
            for (int i = 0; i < value.length(); i++) {
                char c = value.charAt(i);
                if (c < '0' || c > '9') return false;
            }
            return true;
        }
    }

    static long mergeCooldownDeadline(long currentDeadlineMs, long proposedDeadlineMs) {
        return BackoffPolicy.mergeCooldownDeadline(currentDeadlineMs, proposedDeadlineMs);
    }

    static String sha256Hex(String text) {
        String value = text == null ? "" : text;
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256")
                    .digest(value.getBytes(StandardCharsets.UTF_8));
            char[] digits = "0123456789abcdef".toCharArray();
            char[] out = new char[digest.length * 2];
            for (int i = 0; i < digest.length; i++) {
                int b = digest[i] & 0xff;
                out[i * 2] = digits[b >>> 4];
                out[i * 2 + 1] = digits[b & 0x0f];
            }
            return new String(out);
        } catch (NoSuchAlgorithmException impossible) {
            throw new AssertionError(impossible);
        }
    }

    static boolean isStrongEtag(String etag) {
        String value = normalize(etag);
        if (value == null) return false;
        if (isWeakEtag(value)) return false;
        return value.indexOf(',') < 0;
    }

    static boolean isWeakEtag(String etag) {
        String value = normalize(etag);
        return value != null && (value.startsWith("W/") || value.startsWith("w/"));
    }

    /**
     * Structural Range check without a local Meta. When requestedFrom > 0 a strong response
     * ETag is required; weak/missing validators are conservatively treated as unproven and
     * restart from zero. Use the Meta overload to compare the stored strong ETag directly.
     */
    static RangeDecision validatePartialResponse(long requestedFrom, long requestedToInclusive,
            long totalLengthHint, boolean got206, String contentRangeHeader,
            long bodyLengthIfKnown, String responseEtag) {
        return validatePartialResponse(null, requestedFrom, requestedToInclusive, totalLengthHint,
                got206, contentRangeHeader, bodyLengthIfKnown, responseEtag);
    }

    /**
     * Same decision with the stored checkpoint identity available. Strong ETag mismatch
     * (including equal-length new content) discards the stale checkpoint; a weak local or
     * response ETag cannot prove the same representation and also forces a safe restart.
     */
    static RangeDecision validatePartialResponse(Meta localMeta, long requestedFrom,
            long requestedToInclusive, long totalLengthHint, boolean got206,
            String contentRangeHeader, long bodyLengthIfKnown, String responseEtag) {
        if (requestedFrom < 0L || requestedToInclusive < requestedFrom) {
            return reject("请求 Range 区间无效，拒绝源响应。");
        }
        long hint = localMeta != null && localMeta.totalLength >= 0L
                ? localMeta.totalLength : totalLengthHint;
        String responseStrong = normalize(responseEtag);
        if (!got206) {
            long resolvedTotal = bodyLengthIfKnown >= 0L
                    ? bodyLengthIfKnown : (hint >= 0L ? hint : -1L);
            String reason = requestedFrom > 0L
                    ? "服务端返回 200 忽略 Range，禁止把完整正文追加到旧断点；必须写新临时文件从 0 重下并替换。"
                    : "服务端返回 200 完整正文，覆盖写目标文件并从 0 开始。";
            return new RangeDecision(Decision.RESTART_FROM_ZERO_ON_NEW_FILE, reason,
                    0L, resolvedTotal, false);
        }
        if (localMeta != null && requestedFrom > 0L && localMeta.isStrongEtag()
                && isStrongEtag(responseEtag) && !localMeta.etag.equals(responseStrong)) {
            return stale("206 强 ETag 不一致（即使总长相同，内容已变化），旧断点作废并从头重下。", -1L);
        }
        long[] parsed = parseContentRange(contentRangeHeader);
        if (parsed == null) return reject("206 缺少合法 Content-Range，拒绝拼接。");
        long start = parsed[0], end = parsed[1], total = parsed[2];
        if (start != requestedFrom) return reject("206 Content-Range 起点与请求不一致，拒绝拼接。");
        if (end < start) return reject("206 Content-Range 区间倒置，拒绝拼接。");
        if (end >= total) return reject("206 Content-Range 终点超出总长，拒绝拼接。");
        if (end > requestedToInclusive) return reject("206 Content-Range 终点超出请求区间，拒绝拼接。");
        if (hint >= 0L && total != hint) return reject("206 总长与已知断点长度不一致，拒绝拼接。");
        long expectedBody = end - start + 1L;
        if (bodyLengthIfKnown >= 0L && bodyLengthIfKnown != expectedBody) {
            return reject("206 正文长度与 Content-Range 不一致，拒绝拼接。");
        }
        if (requestedFrom > 0L && !isStrongEtag(responseEtag)) {
            return stale("响应缺少可核对的强 ETag（弱标识或缺失不作为复用依据），旧断点作废并从头重下。", total);
        }
        if (localMeta != null && requestedFrom > 0L) {
            if (!localMeta.isStrongEtag()) {
                return stale("本地断点缺少强 ETag，无法证明与响应同一版本，旧断点作废并从头重下。", total);
            }
            if (!localMeta.etag.equals(responseStrong)) {
                return stale("强 ETag 不一致，内容已变化，旧断点作废并从头重下。", total);
            }
        }
        String reason = requestedFrom == 0L
                ? "206 区间正确，从文件头开始写入。"
                : "206 区间与断点一致，可复用已下载前缀。";
        return new RangeDecision(Decision.ACCEPT_RESUME, reason, requestedFrom, total, true);
    }

    /**
     * HTTP 416 handling. Local bytes == server total requires final length+SHA-256/ETag
     * verification; an offset beyond total, a conflicting server total, or another
     * inconsistent offset discards the stale checkpoint and restarts.
     */
    static RangeDecision validateRangeNotSatisfiable(long localBytes, long requestedFrom,
            long checkpointTotalLength, long serverTotalLength, String responseEtag) {
        return validateRangeNotSatisfiableCore(null, localBytes, requestedFrom,
                checkpointTotalLength, serverTotalLength, responseEtag);
    }

    static RangeDecision validateRangeNotSatisfiable(Meta localMeta, long localBytes,
            long requestedFrom, long serverTotalLength, String responseEtag) {
        long checkpointTotal = localMeta == null ? -1L : localMeta.totalLength;
        return validateRangeNotSatisfiableCore(localMeta, localBytes, requestedFrom,
                checkpointTotal, serverTotalLength, responseEtag);
    }

    private static RangeDecision validateRangeNotSatisfiableCore(Meta localMeta, long localBytes,
            long requestedFrom, long checkpointTotalLength, long serverTotalLength, String responseEtag) {
        if (localBytes < 0L || requestedFrom < 0L) {
            return stale("416 本地偏移无效，旧断点作废并从头重下。", serverTotalLength);
        }
        if (serverTotalLength <= 0L) {
            return stale("416 服务端总长未知或无效，旧断点作废并从头重下。", -1L);
        }
        if (requestedFrom > serverTotalLength) {
            return stale("416 请求偏移超过服务端总长，旧断点作废并从头重下。", serverTotalLength);
        }
        if (checkpointTotalLength >= 0L && checkpointTotalLength != serverTotalLength) {
            return stale("416 服务端总长与断点记录不一致，旧断点作废并从头重下。", serverTotalLength);
        }
        if (localBytes > serverTotalLength) {
            return stale("416 本地字节数超过服务端总长，旧断点作废并从头重下。", serverTotalLength);
        }
        boolean localStrong = localMeta != null && localMeta.isStrongEtag();
        boolean responseStrong = isStrongEtag(responseEtag);
        if (localStrong && responseStrong && !localMeta.etag.equals(normalize(responseEtag))) {
            return stale("416 强 ETag 不一致（内容已变化），旧断点作废并从头重下。", serverTotalLength);
        }
        if (localMeta != null && localMeta.isWeakEtag() && isWeakEtag(responseEtag)
                && !localMeta.etag.equals(normalize(responseEtag))) {
            return stale("416 弱 ETag 标识不一致，旧断点作废并从头重下。", serverTotalLength);
        }
        if (localBytes == serverTotalLength) {
            String reason = "416 本地字节数等于服务端总长，需完成长度与 SHA-256/ETag 完整校验后才能视为完成。";
            if (!localStrong || !responseStrong) {
                reason += "当前 ETag 为弱标识或缺失，不可单独证明同一版本，必须完成最终摘要校验。";
            }
            return new RangeDecision(Decision.VERIFY_LOCAL_COMPLETE, reason, localBytes,
                    serverTotalLength, false);
        }
        return stale("416 与本地偏移不一致（本地未达服务端总长），旧断点作废并从头重下。", serverTotalLength);
    }

    /**
     * Cross-node reuse is allowed only when a strong ETag matches or a non-empty stable
     * resourceTag matches with the same known positive length. A different host alone,
     * weak ETags, or missing identity material is never sufficient.
     */
    static boolean canReuseCheckpointAcrossNode(Meta localMeta, String candidateStrongEtag,
            long candidateLength, String candidateResourceTag) {
        if (localMeta == null) return false;
        String localStrong = normalize(localMeta.etag);
        String candidateStrong = normalize(candidateStrongEtag);
        boolean strongMatch = localMeta.isStrongEtag() && isStrongEtag(candidateStrong)
                && localStrong.equals(candidateStrong)
                && (candidateLength < 0L || localMeta.totalLength < 0L
                    || candidateLength == localMeta.totalLength);
        if (strongMatch) return true;
        String localTag = normalize(localMeta.resourceTag);
        String candidateTag = normalize(candidateResourceTag);
        return localTag != null && candidateTag != null && localTag.equals(candidateTag)
                && localMeta.totalLength > 0L && candidateLength == localMeta.totalLength;
    }

    static String reuseReasonOrExplain(Meta localMeta, String candidateStrongEtag,
            long candidateLength, String candidateResourceTag) {
        if (canReuseCheckpointAcrossNode(localMeta, candidateStrongEtag, candidateLength, candidateResourceTag)) {
            String localStrong = normalize(localMeta.etag);
            String candidateStrong = normalize(candidateStrongEtag);
            boolean strongMatch = localMeta.isStrongEtag() && isStrongEtag(candidateStrong)
                    && localStrong.equals(candidateStrong);
            String localTag = normalize(localMeta.resourceTag);
            String candidateTag = normalize(candidateResourceTag);
            boolean tagMatch = localTag != null && candidateTag != null && localTag.equals(candidateTag)
                    && localMeta.totalLength > 0L && candidateLength == localMeta.totalLength;
            if (strongMatch && tagMatch) {
                return "复用依据：强 ETag 一致，且内容版本标识与长度一致，可复用已下载断点。";
            }
            if (strongMatch) return "复用依据：强 ETag 一致，可复用已下载断点。";
            return "复用依据：内容版本标识一致且长度一致（" + candidateLength + " 字节），可复用已下载断点。";
        }
        if (localMeta == null) {
            return "新旧节点缺少可核对的 ETag/内容标识，无法核对本地断点，已从头重新下载以防错拼。";
        }
        String localStrong = normalize(localMeta.etag);
        String candidateStrong = normalize(candidateStrongEtag);
        if (localMeta.isStrongEtag() && isStrongEtag(candidateStrong) && !localStrong.equals(candidateStrong)) {
            return "新旧节点的强 ETag 不一致，无法核对为同一内容，已从头重新下载以防错拼。";
        }
        String localTag = normalize(localMeta.resourceTag);
        String candidateTag = normalize(candidateResourceTag);
        if (localTag != null && candidateTag != null && localTag.equals(candidateTag)
                && candidateLength != localMeta.totalLength) {
            return "新旧节点的内容版本标识一致但长度不一致，无法核对为同一内容，已从头重新下载以防错拼。";
        }
        if (localMeta.isStrongEtag() && isStrongEtag(candidateStrong) && localStrong.equals(candidateStrong)
                && candidateLength >= 0L && localMeta.totalLength >= 0L
                && candidateLength != localMeta.totalLength) {
            return "新旧节点的强 ETag 相同但长度不一致，无法核对为同一内容，已从头重新下载以防错拼。";
        }
        return "新旧节点缺少可核对的 ETag/内容标识，无法核对是否同一版本，已从头重新下载以防错拼。";
    }

    private static RangeDecision reject(String reason) {
        return new RangeDecision(Decision.REJECT_SOURCE_BAD_RANGE, reason, -1L, -1L, false);
    }

    private static RangeDecision stale(String reason, long totalLength) {
        return new RangeDecision(Decision.DISCARD_STALE_CHECKPOINT_AND_RESTART, reason, 0L, totalLength, false);
    }

    private static long[] parseContentRange(String header) {
        if (header == null) return null;
        String value = header.trim();
        if (value.length() < 11 || !value.regionMatches(true, 0, "bytes ", 0, 6)) return null;
        String body = value.substring(6).trim();
        int dash = body.indexOf('-');
        if (dash <= 0) return null;
        int slash = body.indexOf('/', dash + 1);
        if (slash < 0 || body.indexOf('/', slash + 1) >= 0) return null;
        long start = parseNonNegative(body.substring(0, dash).trim());
        long end = parseNonNegative(body.substring(dash + 1, slash).trim());
        long total = parseNonNegative(body.substring(slash + 1).trim());
        if (start < 0L || end < 0L || total <= 0L) return null;
        return new long[]{start, end, total};
    }

    private static long parseNonNegative(String text) {
        if (text == null || text.isEmpty()) return -1L;
        for (int i = 0; i < text.length(); i++) {
            char c = text.charAt(i);
            if (c < '0' || c > '9') return -1L;
        }
        try {
            return Long.parseLong(text);
        } catch (NumberFormatException overflow) {
            return -1L;
        }
    }

    private static String normalize(String value) {
        if (value == null) return null;
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }

    private static String encodeField(String value) {
        if (value == null || value.isEmpty()) return "";
        return Base64.getUrlEncoder().withoutPadding()
                .encodeToString(value.getBytes(StandardCharsets.UTF_8));
    }

    private static String decodeField(String encoded) {
        if (encoded == null || encoded.isEmpty()) return null;
        return new String(Base64.getUrlDecoder().decode(encoded), StandardCharsets.UTF_8);
    }

    private static boolean isSha256Hex(String value) {
        if (value == null || value.length() != 64) return false;
        for (int i = 0; i < value.length(); i++) {
            char c = value.charAt(i);
            boolean hex = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
            if (!hex) return false;
        }
        return true;
    }
}
