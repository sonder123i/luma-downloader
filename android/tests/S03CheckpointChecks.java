package app.link.mobile;

import java.time.Instant;

/** Pure-JVM assertions for S03 checkpoint identity, Range decisions, failover reuse and 429 backoff. */
public final class S03CheckpointChecks {
    private static final String STRONG_A = "\"s03-v1\"";
    private static final String STRONG_B = "\"s03-v2\"";
    private static final String WEAK_A = "W/\"s03-v1\"";
    private static final String WEAK_OTHER = "W/\"s03-other\"";

    private S03CheckpointChecks() {}

    private static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
    }

    private static void etagClassification() {
        check(CheckpointIdentity.isStrongEtag(STRONG_A), "quoted strong etag");
        check(!CheckpointIdentity.isStrongEtag(WEAK_A), "weak etag is not strong");
        check(!CheckpointIdentity.isStrongEtag(null), "null etag");
        check(!CheckpointIdentity.isStrongEtag("   "), "blank etag");
        check(!CheckpointIdentity.isStrongEtag("\"a\", \"b\""), "multi-value etag");
        check(CheckpointIdentity.isWeakEtag(WEAK_A), "weak etag detected");
        check(!CheckpointIdentity.isWeakEtag(STRONG_A), "strong etag is not weak");

        String hash = CheckpointIdentity.sha256Hex("https://cdn.example.test/segment.bin");
        CheckpointIdentity.Meta meta = new CheckpointIdentity.Meta(
                "  " + STRONG_A + "  ", " Sun, 27 Dec 2026 01:00:00 GMT ",
                4096L, "  bili:BV1:cid:80:qn  ", "  " + hash + "  ");
        check(STRONG_A.equals(meta.etag), "etag trimmed");
        check("Sun, 27 Dec 2026 01:00:00 GMT".equals(meta.lastModified), "lastModified trimmed");
        check("bili:BV1:cid:80:qn".equals(meta.resourceTag), "resourceTag trimmed");
        check(hash.equals(meta.startUrlHash), "startUrlHash normalized");
        check(meta.isStrongEtag() && !meta.isWeakEtag(), "meta strong etag");

        CheckpointIdentity.Meta weak = new CheckpointIdentity.Meta(WEAK_A, null, -1L, null, null);
        check(!weak.isStrongEtag() && weak.isWeakEtag(), "weak meta etag");
        check(weak.totalLength == -1L && weak.lastModified == null && weak.startUrlHash == null,
                "nullable defaults");
        check("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
                .equals(CheckpointIdentity.sha256Hex("abc")), "sha256 known vector");
        check(hash.length() == 64 && hash.matches("[0-9a-f]{64}"), "sha256 lowercase hex");
        check(!hash.equals("https://cdn.example.test/segment.bin"), "hash is not plaintext");
        check(CheckpointIdentity.sha256Hex(null).equals(CheckpointIdentity.sha256Hex("")),
                "null hashes as empty");
    }

    private static void metaSerialization() {
        String urlHash = CheckpointIdentity.sha256Hex("https://cdn.example.test/segment.bin");
        CheckpointIdentity.Meta meta = new CheckpointIdentity.Meta(
                STRONG_A, "Sun, 27 Dec 2026 01:00:00 GMT", 4096L,
                "bili:BV1\tcid=1\nqn=80\u4e2d\u6587", urlHash);
        String line = meta.toLine();
        check(line.startsWith("v=1\t"), "version prefix");
        check(line.indexOf('\n') < 0 && line.indexOf('\r') < 0, "single line without CR/LF");
        check(line.split("\t", -1).length == 6, "exactly six tab fields");
        check(!line.contains("cid=1") && !line.contains("segment.bin"), "values encoded");
        CheckpointIdentity.Meta back = CheckpointIdentity.Meta.fromLine(line);
        check(back != null, "roundtrip parsed");
        check(STRONG_A.equals(back.etag), "roundtrip etag");
        check(meta.lastModified.equals(back.lastModified), "roundtrip lastModified");
        check(back.totalLength == 4096L, "roundtrip totalLength");
        check(meta.resourceTag.equals(back.resourceTag), "roundtrip resourceTag with tab/newline/equals");
        check(urlHash.equals(back.startUrlHash), "roundtrip startUrlHash");
        check(back.isStrongEtag(), "roundtrip strong etag");
        check(CheckpointIdentity.Meta.fromLine(line + "\r") != null, "trailing CR tolerated");

        CheckpointIdentity.Meta sparse = new CheckpointIdentity.Meta(null, null, -1L, null, null);
        CheckpointIdentity.Meta sparseBack = CheckpointIdentity.Meta.fromLine(sparse.toLine());
        check(sparseBack != null && sparseBack.etag == null && sparseBack.lastModified == null
                && sparseBack.totalLength == -1L && sparseBack.resourceTag == null
                && sparseBack.startUrlHash == null, "sparse roundtrip");

        CheckpointIdentity.Meta partial = CheckpointIdentity.Meta.fromLine("v=1\ttotal=12");
        check(partial != null && partial.totalLength == 12L && partial.etag == null
                && partial.startUrlHash == null, "missing optional fields tolerated");

        String[] malformed = {
                null,
                "",
                "not-a-meta-line",
                "v=2\ttotal=1",
                "v=1",
                "v=1\ttotal=abc",
                "v=1\ttotal=-2",
                "v=1\ttotal=10\tetag=***",
                "v=1\ttotal=10\tetag=YQ==\n",
                "v=1\ttotal=10\ttotal=11",
                "v=1\ttotal=10\tunknown=1",
                "v=1\ttotal=10\tstartUrlHash=deadbeef",
                "v=1\ttotal=10\tetag=Y"
        };
        for (int i = 0; i < malformed.length; i++) {
            check(CheckpointIdentity.Meta.fromLine(malformed[i]) == null, "malformed line " + i);
        }
    }

    private static void partialResponseAcceptAndRangeErrors() {
        CheckpointIdentity.RangeDecision ok = CheckpointIdentity.validatePartialResponse(
                100L, 199L, 1000L, true, "bytes 100-199/1000", 100L, STRONG_A);
        check(ok.is(CheckpointIdentity.Decision.ACCEPT_RESUME) && ok.allowAppend
                && ok.resumeFrom == 100L && ok.totalLength == 1000L, "correct 206 resume");
        check(ok.reason.contains("复用"), "accept reason");

        CheckpointIdentity.RangeDecision fromZero = CheckpointIdentity.validatePartialResponse(
                0L, 99L, 1000L, true, "bytes 0-99/1000", 100L, STRONG_A);
        check(fromZero.is(CheckpointIdentity.Decision.ACCEPT_RESUME)
                && fromZero.resumeFrom == 0L && fromZero.totalLength == 1000L, "206 from zero");
        CheckpointIdentity.RangeDecision freshUnknownValidator = CheckpointIdentity.validatePartialResponse(
                0L, 99L, -1L, true, "bytes 0-99/1000", 100L, WEAK_A);
        check(freshUnknownValidator.is(CheckpointIdentity.Decision.ACCEPT_RESUME),
                "zero prefix needs no old-version proof");

        CheckpointIdentity.RangeDecision unknownHint = CheckpointIdentity.validatePartialResponse(
                100L, 199L, -1L, true, "bytes 100-199/1000", -1L, STRONG_A);
        check(unknownHint.is(CheckpointIdentity.Decision.ACCEPT_RESUME)
                && unknownHint.totalLength == 1000L, "unknown hint uses response total");

        CheckpointIdentity.RangeDecision ignoredFromMiddle = CheckpointIdentity.validatePartialResponse(
                300L, 399L, 1000L, false, null, 1000L, STRONG_A);
        check(ignoredFromMiddle.is(CheckpointIdentity.Decision.RESTART_FROM_ZERO_ON_NEW_FILE)
                && !ignoredFromMiddle.allowAppend && ignoredFromMiddle.resumeFrom == 0L,
                "200 ignores Range never appends");
        CheckpointIdentity.RangeDecision ignoredFromZero = CheckpointIdentity.validatePartialResponse(
                0L, 999L, 1000L, false, "bytes 0-999/1000", 1000L, STRONG_A);
        check(ignoredFromZero.is(CheckpointIdentity.Decision.RESTART_FROM_ZERO_ON_NEW_FILE)
                && !ignoredFromZero.allowAppend && ignoredFromZero.resumeFrom == 0L,
                "200 from zero overwrites");
        CheckpointIdentity.RangeDecision ignoredNewLength = CheckpointIdentity.validatePartialResponse(
                100L, 199L, 1000L, false, null, 800L, STRONG_B);
        check(ignoredNewLength.is(CheckpointIdentity.Decision.RESTART_FROM_ZERO_ON_NEW_FILE)
                && !ignoredNewLength.allowAppend && ignoredNewLength.totalLength == 800L,
                "200 restart uses full body length");

        CheckpointIdentity.RangeDecision startBehind = CheckpointIdentity.validatePartialResponse(
                100L, 199L, 1000L, true, "bytes 90-199/1000", 110L, STRONG_A);
        check(startBehind.is(CheckpointIdentity.Decision.REJECT_SOURCE_BAD_RANGE)
                && !startBehind.allowAppend, "206 start regression rejected");
        CheckpointIdentity.RangeDecision startAhead = CheckpointIdentity.validatePartialResponse(
                100L, 199L, 1000L, true, "bytes 120-199/1000", 80L, STRONG_A);
        check(startAhead.is(CheckpointIdentity.Decision.REJECT_SOURCE_BAD_RANGE)
                && !startAhead.allowAppend, "206 start ahead rejected");
        CheckpointIdentity.RangeDecision inverted = CheckpointIdentity.validatePartialResponse(
                100L, 199L, 1000L, true, "bytes 100-99/1000", 0L, STRONG_A);
        check(inverted.is(CheckpointIdentity.Decision.REJECT_SOURCE_BAD_RANGE)
                && !inverted.allowAppend, "206 inverted range rejected");
        CheckpointIdentity.RangeDecision endAtTotal = CheckpointIdentity.validatePartialResponse(
                100L, 1000L, 1000L, true, "bytes 100-1000/1000", 901L, STRONG_A);
        check(endAtTotal.is(CheckpointIdentity.Decision.REJECT_SOURCE_BAD_RANGE)
                && !endAtTotal.allowAppend, "206 end >= total rejected");
        CheckpointIdentity.RangeDecision endBeyondRequest = CheckpointIdentity.validatePartialResponse(
                100L, 150L, 1000L, true, "bytes 100-199/1000", 100L, STRONG_A);
        check(endBeyondRequest.is(CheckpointIdentity.Decision.REJECT_SOURCE_BAD_RANGE),
                "206 end beyond requested range rejected");
        CheckpointIdentity.RangeDecision totalMismatch = CheckpointIdentity.validatePartialResponse(
                100L, 199L, 1000L, true, "bytes 100-199/2000", 100L, STRONG_A);
        check(totalMismatch.is(CheckpointIdentity.Decision.REJECT_SOURCE_BAD_RANGE),
                "206 total mismatch rejected");
        CheckpointIdentity.RangeDecision bodyMismatch = CheckpointIdentity.validatePartialResponse(
                100L, 199L, 1000L, true, "bytes 100-199/1000", 99L, STRONG_A);
        check(bodyMismatch.is(CheckpointIdentity.Decision.REJECT_SOURCE_BAD_RANGE),
                "206 body length mismatch rejected");
        CheckpointIdentity.RangeDecision malformedRange = CheckpointIdentity.validatePartialResponse(
                100L, 199L, 1000L, true, "bytes */1000", 100L, STRONG_A);
        check(malformedRange.is(CheckpointIdentity.Decision.REJECT_SOURCE_BAD_RANGE),
                "malformed Content-Range rejected");
        CheckpointIdentity.RangeDecision badRequest = CheckpointIdentity.validatePartialResponse(
                200L, 100L, 1000L, true, "bytes 200-299/1000", 100L, STRONG_A);
        check(badRequest.is(CheckpointIdentity.Decision.REJECT_SOURCE_BAD_RANGE),
                "invalid requested range rejected");
    }

    private static void notSatisfiableBranches() {
        CheckpointIdentity.RangeDecision complete = CheckpointIdentity.validateRangeNotSatisfiable(
                1000L, 1000L, 1000L, 1000L, STRONG_A);
        check(complete.is(CheckpointIdentity.Decision.VERIFY_LOCAL_COMPLETE)
                && !complete.allowAppend && complete.resumeFrom == 1000L
                && complete.reason.contains("SHA-256") && complete.reason.contains("\u6821\u9a8c"),
                "416 local complete needs final verification");

        String hash = CheckpointIdentity.sha256Hex("https://cdn.example.test/segment.bin");
        CheckpointIdentity.Meta local = new CheckpointIdentity.Meta(STRONG_A, null, 1000L, null, hash);
        CheckpointIdentity.RangeDecision completeWithMeta = CheckpointIdentity.validateRangeNotSatisfiable(
                local, 1000L, 1000L, 1000L, STRONG_A);
        check(completeWithMeta.is(CheckpointIdentity.Decision.VERIFY_LOCAL_COMPLETE),
                "416 meta strong etag local complete");

        CheckpointIdentity.RangeDecision offsetBeyond = CheckpointIdentity.validateRangeNotSatisfiable(
                1200L, 1200L, 1200L, 1000L, STRONG_A);
        check(offsetBeyond.is(CheckpointIdentity.Decision.DISCARD_STALE_CHECKPOINT_AND_RESTART)
                && !offsetBeyond.allowAppend, "416 offset beyond total discards");
        CheckpointIdentity.RangeDecision localBeyond = CheckpointIdentity.validateRangeNotSatisfiable(
                1200L, 1100L, 1000L, 1000L, STRONG_A);
        check(localBeyond.is(CheckpointIdentity.Decision.DISCARD_STALE_CHECKPOINT_AND_RESTART),
                "416 local bytes beyond total discards");
        CheckpointIdentity.RangeDecision serverTotalChanged = CheckpointIdentity.validateRangeNotSatisfiable(
                500L, 500L, 500L, 1000L, STRONG_A);
        check(serverTotalChanged.is(CheckpointIdentity.Decision.DISCARD_STALE_CHECKPOINT_AND_RESTART),
                "416 server total differs from checkpoint discards");
        CheckpointIdentity.RangeDecision localShort = CheckpointIdentity.validateRangeNotSatisfiable(
                400L, 400L, 1000L, 1000L, STRONG_A);
        check(localShort.is(CheckpointIdentity.Decision.DISCARD_STALE_CHECKPOINT_AND_RESTART),
                "416 inconsistent local offset discards");
        CheckpointIdentity.RangeDecision equalLengthNewContent =
                CheckpointIdentity.validateRangeNotSatisfiable(local, 1000L, 1000L, 1000L, STRONG_B);
        check(equalLengthNewContent.is(CheckpointIdentity.Decision.DISCARD_STALE_CHECKPOINT_AND_RESTART),
                "416 equal length new strong etag discards");
        CheckpointIdentity.RangeDecision weakMismatch = CheckpointIdentity.validateRangeNotSatisfiable(
                new CheckpointIdentity.Meta(WEAK_A, null, 1000L, null, hash),
                1000L, 1000L, 1000L, WEAK_OTHER);
        check(weakMismatch.is(CheckpointIdentity.Decision.DISCARD_STALE_CHECKPOINT_AND_RESTART),
                "416 weak etag mismatch discards");
        CheckpointIdentity.RangeDecision unknownServerTotal = CheckpointIdentity.validateRangeNotSatisfiable(
                1000L, 1000L, 1000L, -1L, STRONG_A);
        check(unknownServerTotal.is(CheckpointIdentity.Decision.DISCARD_STALE_CHECKPOINT_AND_RESTART),
                "416 unknown server total discards");
    }

    private static void strongEtagIdentityOn206() {
        String hash = CheckpointIdentity.sha256Hex("https://cdn.example.test/segment.bin");
        CheckpointIdentity.Meta local = new CheckpointIdentity.Meta(
                STRONG_A, "Sun, 27 Dec 2026 01:00:00 GMT", 1000L, "bili:version-1", hash);
        CheckpointIdentity.RangeDecision same = CheckpointIdentity.validatePartialResponse(
                local, 100L, 199L, 1000L, true, "bytes 100-199/1000", 100L, STRONG_A);
        check(same.is(CheckpointIdentity.Decision.ACCEPT_RESUME) && same.allowAppend,
                "matching strong etag accepts");

        CheckpointIdentity.RangeDecision changed = CheckpointIdentity.validatePartialResponse(
                local, 100L, 199L, 1000L, true, "bytes 100-199/1000", 100L, STRONG_B);
        check(changed.is(CheckpointIdentity.Decision.DISCARD_STALE_CHECKPOINT_AND_RESTART)
                && !changed.allowAppend && changed.resumeFrom == 0L,
                "equal length different strong etag discards stale checkpoint");

        CheckpointIdentity.RangeDecision localWeak = CheckpointIdentity.validatePartialResponse(
                new CheckpointIdentity.Meta(WEAK_A, null, 1000L, "version-1", hash),
                100L, 199L, 1000L, true, "bytes 100-199/1000", 100L, WEAK_A);
        check(localWeak.is(CheckpointIdentity.Decision.DISCARD_STALE_CHECKPOINT_AND_RESTART),
                "local weak etag cannot prove same version");

        CheckpointIdentity.RangeDecision responseWeak = CheckpointIdentity.validatePartialResponse(
                local, 100L, 199L, 1000L, true, "bytes 100-199/1000", 100L, WEAK_A);
        check(responseWeak.is(CheckpointIdentity.Decision.DISCARD_STALE_CHECKPOINT_AND_RESTART),
                "response weak etag discards");

        CheckpointIdentity.RangeDecision missingResponseTag = CheckpointIdentity.validatePartialResponse(
                100L, 199L, 1000L, true, "bytes 100-199/1000", 100L, null);
        check(missingResponseTag.is(CheckpointIdentity.Decision.DISCARD_STALE_CHECKPOINT_AND_RESTART),
                "missing strong response etag discards");
    }

    private static void crossNodeReuse() {
        String hash = CheckpointIdentity.sha256Hex("https://cdn-a.example.test/file");
        CheckpointIdentity.Meta strong = new CheckpointIdentity.Meta(STRONG_A, null, 4096L, null, hash);
        check(CheckpointIdentity.canReuseCheckpointAcrossNode(strong, STRONG_A, 4096L, null),
                "same strong etag allows reuse");
        check(CheckpointIdentity.reuseReasonOrExplain(strong, STRONG_A, 4096L, null).contains("强 ETag"),
                "strong etag reason");

        CheckpointIdentity.Meta tagged = new CheckpointIdentity.Meta(
                null, null, 2048L, "bili:BV1:cid:80:qn", hash);
        String tag = "bili:BV1:cid:80:qn";
        check(CheckpointIdentity.canReuseCheckpointAcrossNode(tagged, null, 2048L, tag),
                "same resourceTag and length allows reuse");
        check(CheckpointIdentity.reuseReasonOrExplain(tagged, null, 2048L, tag).contains("内容版本标识"),
                "resourceTag reason");
        check(!CheckpointIdentity.canReuseCheckpointAcrossNode(tagged, null, 2047L, tag),
                "resourceTag length mismatch refuses");

        CheckpointIdentity.Meta noIdentity = new CheckpointIdentity.Meta(null, null, 1024L, null, hash);
        check(!CheckpointIdentity.canReuseCheckpointAcrossNode(noIdentity, null, 1024L, null),
                "host change without identity refuses reuse");
        String explain = CheckpointIdentity.reuseReasonOrExplain(noIdentity, null, 1024L, null);
        check(explain.contains("无法核对") && explain.contains("重新下载"),
                "missing identity explains refusal");
        check(!CheckpointIdentity.canReuseCheckpointAcrossNode(
                new CheckpointIdentity.Meta(WEAK_A, null, 1024L, null, hash), WEAK_A, 1024L, null),
                "weak etag alone cannot reuse");
        check(!CheckpointIdentity.canReuseCheckpointAcrossNode(strong, STRONG_B, 4096L, null),
                "different strong etag refuses");
        check(CheckpointIdentity.reuseReasonOrExplain(strong, STRONG_B, 4096L, null).contains("无法核对"),
                "strong mismatch explanation");
        check(!CheckpointIdentity.canReuseCheckpointAcrossNode(strong, STRONG_A, 4095L, null),
                "strong etag with conflicting length refuses");
        check(!CheckpointIdentity.canReuseCheckpointAcrossNode(null, STRONG_A, 4096L, null),
                "null local meta refuses");
        check(CheckpointIdentity.reuseReasonOrExplain(null, STRONG_A, 4096L, null).contains("无法核对"),
                "null local meta explanation");
    }

    private static void backoffAndCooldown() {
        Instant now = Instant.parse("2026-12-27T00:59:55Z");
        long nowMs = now.toEpochMilli();
        CheckpointIdentity.BackoffPolicy policy = new CheckpointIdentity.BackoffPolicy(10, 1000L, 5000L);

        CheckpointIdentity.BackoffDecision seconds = policy.onRateLimited(1, "2", nowMs);
        check(seconds.action == CheckpointIdentity.BackoffAction.RETRY_AFTER_DELAY
                && seconds.delayMs == 2000L, "Retry-After integer seconds");
        CheckpointIdentity.BackoffDecision httpDate = policy.onRateLimited(
                1, "Sun, 27 Dec 2026 01:00:00 GMT", nowMs);
        check(httpDate.action == CheckpointIdentity.BackoffAction.RETRY_AFTER_DELAY
                && httpDate.delayMs == 5000L, "Retry-After HTTP-date");
        CheckpointIdentity.BackoffDecision pastDate = policy.onRateLimited(
                1, "Sun, 27 Dec 2026 00:59:00 GMT", nowMs);
        check(pastDate.delayMs == 1000L, "past HTTP-date falls back to exponential");
        CheckpointIdentity.BackoffDecision invalid = policy.onRateLimited(1, "not-a-date", nowMs);
        check(invalid.delayMs == 1000L, "invalid Retry-After falls back to exponential");
        CheckpointIdentity.BackoffDecision attempt2 = policy.onRateLimited(2, "1", nowMs);
        check(attempt2.delayMs == 2000L, "max of Retry-After and exponential");
        CheckpointIdentity.BackoffDecision capped = policy.onRateLimited(4, null, nowMs);
        check(capped.delayMs == 5000L, "exponential capped");
        CheckpointIdentity.BackoffDecision longCap = new CheckpointIdentity.BackoffPolicy(100, 1000L, 5000L)
                .onRateLimited(60, null, nowMs);
        check(longCap.delayMs == 5000L, "large attempt stays capped");

        CheckpointIdentity.BackoffDecision overCapRetryAfter = policy.onRateLimited(1, "30", nowMs);
        check(overCapRetryAfter.delayMs == 30000L && overCapRetryAfter.delayMs >= 30000L,
                "Retry-After above cap is still honored");

        CheckpointIdentity.BackoffDecision giveUp = policy.onRateLimited(10, "2", nowMs);
        check(giveUp.action == CheckpointIdentity.BackoffAction.GIVE_UP_RATE_LIMIT
                && giveUp.isGiveUp() && giveUp.delayMs < 0L, "max attempts gives up");
        check(policy.onRateLimited(11, null, nowMs).isGiveUp(), "over max attempts gives up");

        CheckpointIdentity.BackoffPolicy shortPolicy = new CheckpointIdentity.BackoffPolicy(3, 100L, 1000L);
        check(shortPolicy.onRateLimited(1, null, nowMs).action
                == CheckpointIdentity.BackoffAction.RETRY_AFTER_DELAY, "attempt 1 retries");
        check(shortPolicy.onRateLimited(2, null, nowMs).action
                == CheckpointIdentity.BackoffAction.RETRY_AFTER_DELAY, "attempt 2 retries");
        check(shortPolicy.onRateLimited(3, null, nowMs).action
                == CheckpointIdentity.BackoffAction.GIVE_UP_RATE_LIMIT, "attempt 3 gives up");
        check(new CheckpointIdentity.BackoffPolicy(1, 100L, 100L).onRateLimited(1, null, nowMs).isGiveUp(),
                "single attempt gives up");
        check(shortPolicy.onRateLimited(0, "0", nowMs).delayMs == 100L,
                "zero Retry-After uses exponential base");

        check(CheckpointIdentity.mergeCooldownDeadline(10_000L, 5_000L) == 10_000L,
                "cooldown merge never shortens");
        check(CheckpointIdentity.mergeCooldownDeadline(10_000L, 15_000L) == 15_000L,
                "cooldown merge extends");
        check(CheckpointIdentity.BackoffPolicy.mergeCooldownDeadline(10_000L, 10_000L) == 10_000L,
                "cooldown merge equal");
        long baseDeadline = 500_000L;
        long laterDeadline = baseDeadline + policy.onRateLimited(1, "2", nowMs).delayMs;
        long smallerProposal = baseDeadline + policy.onRateLimited(1, null, nowMs).delayMs;
        long merged = CheckpointIdentity.mergeCooldownDeadline(
                CheckpointIdentity.mergeCooldownDeadline(baseDeadline, laterDeadline), smallerProposal);
        check(merged == laterDeadline, "concurrent smaller 429 proposal cannot shrink cooldown");
    }

    public static void main(String[] args) {
        etagClassification();
        metaSerialization();
        partialResponseAcceptAndRangeErrors();
        notSatisfiableBranches();
        strongEtagIdentityOn206();
        crossNodeReuse();
        backoffAndCooldown();
        System.out.println("PASS S03CheckpointChecks");
    }
}
