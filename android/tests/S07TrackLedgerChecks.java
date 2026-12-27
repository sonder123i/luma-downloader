package app.link.mobile;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;

/** Pure-JVM assertions for completed track resume ledger and track-skip decisions. */
public final class S07TrackLedgerChecks {
    private static int passed;

    private S07TrackLedgerChecks() {}

    private interface Call {
        void run() throws Exception;
    }

    private static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
        passed++;
    }

    private static void expectIllegalArgument(Call call, String label) {
        try {
            call.run();
        } catch (IllegalArgumentException expected) {
            check(expected.getMessage() != null && !expected.getMessage().trim().isEmpty(),
                    label + " has message");
            return;
        } catch (Exception other) {
            throw new AssertionError(label + " threw unexpected " + other, other);
        }
        throw new AssertionError(label + " did not throw");
    }

    private static void expectIllegalState(Call call, String label) {
        try {
            call.run();
        } catch (IllegalStateException expected) {
            check(expected.getMessage() != null && !expected.getMessage().trim().isEmpty(),
                    label + " has message");
            return;
        } catch (Exception other) {
            throw new AssertionError(label + " threw unexpected " + other, other);
        }
        throw new AssertionError(label + " did not throw");
    }

    private static String sha256(byte[] data) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(data);
            StringBuilder out = new StringBuilder(64);
            for (byte b : digest) out.append(String.format("%02x", b & 0xff));
            return out.toString();
        } catch (Exception impossible) {
            throw new AssertionError(impossible);
        }
    }

    private static TrackResumeLedger.Entry entry(TrackResumeLedger.Kind kind, long bytes, String sha,
                                                  String etag, String tag, String temp) {
        return new TrackResumeLedger.Entry(kind, bytes, sha, etag, tag, temp);
    }

    private static void resumeFlow() {
        byte[] videoBytes = "video-track-payload-v1".getBytes(StandardCharsets.UTF_8);
        byte[] audioBytes = "audio-track-payload-v1".getBytes(StandardCharsets.UTF_8);
        String videoSha = sha256(videoBytes);
        String audioSha = sha256(audioBytes);
        String gen = "plan-gen-1";
        String videoTag = "bvid:BV1:cid:100:qn:80:video";
        String audioTag = "bvid:BV1:cid:100:qn:80:audio";
        TrackResumeLedger.Entry videoEntry = entry(TrackResumeLedger.Kind.VIDEO, videoBytes.length,
                videoSha, "\"etag-v1\"", videoTag, "primary");
        TrackResumeLedger.Entry audioEntry = entry(TrackResumeLedger.Kind.AUDIO, audioBytes.length,
                audioSha, "\"etag-v1\"", audioTag, "audio");
        TrackResumeLedger.LocalFileProbe videoProbe = TrackResumeLedger.LocalFileProbe.of(
                true, videoBytes.length, videoSha);
        TrackResumeLedger.LocalFileProbe audioProbe = TrackResumeLedger.LocalFileProbe.of(
                true, audioBytes.length, audioSha);
        AtomicInteger videoDownloads = new AtomicInteger();
        AtomicInteger audioDownloads = new AtomicInteger();
        AtomicInteger mergeRuns = new AtomicInteger();

        TrackResumeLedger.Ledger ledger = new TrackResumeLedger.Ledger(gen);
        TrackResumeLedger.Decision firstVideo = ledger.shouldSkipDownload(
                TrackResumeLedger.Kind.VIDEO, gen, videoTag, videoProbe);
        check(!firstVideo.skip, "round1 video has no record yet");
        if (!firstVideo.skip) {
            videoDownloads.incrementAndGet();
            ledger.markComplete(TrackResumeLedger.Kind.VIDEO, videoEntry, videoBytes.length);
        }
        TrackResumeLedger.Decision firstAudio = ledger.shouldSkipDownload(
                TrackResumeLedger.Kind.AUDIO, gen, audioTag, audioProbe);
        check(!firstAudio.skip, "round1 audio has no record yet");
        if (!firstAudio.skip) {
            audioDownloads.incrementAndGet();
            // Simulate interruption before audio completes/verifies: no markComplete.
        }
        check(videoDownloads.get() == 1 && audioDownloads.get() == 1, "round1 downloads both tracks");
        check(ledger.completedEntry(TrackResumeLedger.Kind.VIDEO) != null
                && !ledger.hasCompleted(TrackResumeLedger.Kind.AUDIO), "round1 only video completed");

        // New recovery caller loads persisted text; video must be skipped, audio must download.
        String persistedAfterVideo = ledger.toText();
        TrackResumeLedger.Ledger resumed = TrackResumeLedger.Ledger.fromText(persistedAfterVideo, gen);
        TrackResumeLedger.Decision videoDecision = resumed.shouldSkipDownload(
                TrackResumeLedger.Kind.VIDEO, gen, videoTag, videoProbe);
        check(videoDecision.skip
                && "已完成轨道（大小与内容身份一致），跳过重复下载".equals(videoDecision.reason),
                "round2 verified video skipped with exact reason");
        if (!videoDecision.skip) videoDownloads.incrementAndGet();
        TrackResumeLedger.Decision audioDecision = resumed.shouldSkipDownload(
                TrackResumeLedger.Kind.AUDIO, gen, audioTag, audioProbe);
        check(!audioDecision.skip && audioDecision.reason.contains("没有该轨道"),
                "round2 interrupted audio must download");
        if (!audioDecision.skip) {
            audioDownloads.incrementAndGet();
            resumed.markComplete(TrackResumeLedger.Kind.AUDIO, audioEntry, audioBytes.length);
        }
        check(videoDownloads.get() == 1 && audioDownloads.get() == 2,
                "round2 only audio downloaded, video count unchanged");

        // Both tracks complete: third resume skips both and proceeds straight to merge marker.
        String persistedBoth = resumed.toText();
        TrackResumeLedger.Ledger complete = TrackResumeLedger.Ledger.fromText(persistedBoth, gen);
        TrackResumeLedger.Decision videoAgain = complete.shouldSkipDownload(
                TrackResumeLedger.Kind.VIDEO, gen, videoTag, videoProbe);
        TrackResumeLedger.Decision audioAgain = complete.shouldSkipDownload(
                TrackResumeLedger.Kind.AUDIO, gen, audioTag, audioProbe);
        if (!videoAgain.skip) videoDownloads.incrementAndGet();
        if (!audioAgain.skip) audioDownloads.incrementAndGet();
        check(videoAgain.skip && audioAgain.skip, "round3 both completed tracks skipped");
        if (videoAgain.skip && audioAgain.skip) mergeRuns.incrementAndGet();
        check(videoDownloads.get() == 1 && audioDownloads.get() == 2 && mergeRuns.get() == 1,
                "round3 zero track downloads and direct merge marker");

        TrackResumeLedger.Summary doneSummary = complete.summary(
                TrackResumeLedger.Kind.VIDEO, TrackResumeLedger.Kind.AUDIO);
        check(doneSummary.completedCount == 2 && doneSummary.completedKinds.equals(
                List.of(TrackResumeLedger.Kind.VIDEO, TrackResumeLedger.Kind.AUDIO))
                && doneSummary.missingKinds.isEmpty(), "summary both tracks complete");
        TrackResumeLedger.Summary allKinds = complete.summary();
        check(allKinds.completedCount == 2
                && allKinds.missingKinds.equals(List.of(TrackResumeLedger.Kind.PRIMARY_SINGLE)),
                "default summary reports remaining enum kind");
    }

    private static void verificationFailures() {
        byte[] videoBytes = "video-track-payload-v1".getBytes(StandardCharsets.UTF_8);
        String videoSha = sha256(videoBytes);
        String gen = "plan-gen-1";
        String tag = "bvid:BV1:cid:100:qn:80:video";
        TrackResumeLedger.Entry videoEntry = entry(TrackResumeLedger.Kind.VIDEO, videoBytes.length,
                videoSha, "\"etag-v1\"", tag, "primary");
        TrackResumeLedger.Ledger ledger = new TrackResumeLedger.Ledger(gen);
        ledger.markComplete(TrackResumeLedger.Kind.VIDEO, videoEntry);

        TrackResumeLedger.Decision deleted = ledger.shouldSkipDownload(TrackResumeLedger.Kind.VIDEO,
                gen, tag, TrackResumeLedger.LocalFileProbe.of(false, videoBytes.length, videoSha));
        check(!deleted.skip && deleted.reason.contains("不存在"), "deleted file forces redownload");

        TrackResumeLedger.Decision wrongLength = ledger.shouldSkipDownload(TrackResumeLedger.Kind.VIDEO,
                gen, tag, TrackResumeLedger.LocalFileProbe.of(true, videoBytes.length + 1L, videoSha));
        check(!wrongLength.skip && wrongLength.reason.contains("大小"), "length mismatch forces redownload");

        String wrongSha = sha256("different-local-bytes".getBytes(StandardCharsets.UTF_8));
        TrackResumeLedger.Decision wrongDigest = ledger.shouldSkipDownload(TrackResumeLedger.Kind.VIDEO,
                gen, tag, TrackResumeLedger.LocalFileProbe.of(true, videoBytes.length, wrongSha));
        check(!wrongDigest.skip && wrongDigest.reason.contains("SHA-256"),
                "recomputed SHA mismatch forces redownload");

        TrackResumeLedger.Decision invalidProbeSha = ledger.shouldSkipDownload(
                TrackResumeLedger.Kind.VIDEO, gen, tag,
                TrackResumeLedger.LocalFileProbe.of(true, videoBytes.length, "not-hex"));
        check(!invalidProbeSha.skip && invalidProbeSha.reason.contains("SHA-256"),
                "invalid probe SHA forces redownload");

        TrackResumeLedger.Decision noSha = ledger.shouldSkipDownload(TrackResumeLedger.Kind.VIDEO,
                gen, tag, TrackResumeLedger.LocalFileProbe.of(true, videoBytes.length, null));
        check(noSha.skip && noSha.reason.contains("已完成轨道")
                && noSha.reason.contains("跳过重复下载") && noSha.reason.contains("未重算"),
                "null probe SHA verifies length/identity and notes digest not recomputed");

        TrackResumeLedger.Decision changedTag = ledger.shouldSkipDownload(TrackResumeLedger.Kind.VIDEO,
                gen, "bvid:BV1:cid:100:qn:80:video-reencoded",
                TrackResumeLedger.LocalFileProbe.of(true, videoBytes.length, videoSha));
        check(!changedTag.skip && changedTag.reason.contains("身份"),
                "representation tag change forces redownload");

        TrackResumeLedger.Decision changedGeneration = ledger.shouldSkipDownload(
                TrackResumeLedger.Kind.VIDEO, "plan-gen-2", tag,
                TrackResumeLedger.LocalFileProbe.of(true, videoBytes.length, videoSha));
        check(!changedGeneration.skip && changedGeneration.reason.contains("代次"),
                "plan generation change invalidates old record");
    }

    private static void generationConflictAndIdempotence() {
        byte[] data1 = "track-a".getBytes(StandardCharsets.UTF_8);
        byte[] data2 = "track-b".getBytes(StandardCharsets.UTF_8);
        String sha1 = sha256(data1);
        String sha2 = sha256(data2);
        String tag = "bvid:BV1:cid:1:qn:80:audio";
        TrackResumeLedger.Entry first = entry(TrackResumeLedger.Kind.AUDIO, data1.length, sha1,
                "\"e1\"", tag, "audio");
        TrackResumeLedger.Entry second = entry(TrackResumeLedger.Kind.AUDIO, data2.length, sha2,
                "\"e2\"", tag, "audio");

        TrackResumeLedger.Ledger ledger = new TrackResumeLedger.Ledger("gen-1");
        ledger.markComplete(TrackResumeLedger.Kind.AUDIO, first, data1.length);
        String once = ledger.toText();
        ledger.markComplete(TrackResumeLedger.Kind.AUDIO, first);
        ledger.markComplete(TrackResumeLedger.Kind.AUDIO, first, data1.length);
        check(ledger.summary(TrackResumeLedger.Kind.AUDIO).completedCount == 1
                && ledger.toText().equals(once), "repeated markComplete is idempotent");

        expectIllegalState(() -> {
            ledger.markComplete(TrackResumeLedger.Kind.AUDIO, second, data2.length);
        }, "different SHA in same plan generation rejected");

        ledger.setPlanGeneration("gen-2");
        ledger.markComplete(TrackResumeLedger.Kind.AUDIO, second, data2.length);
        check(ledger.summary(TrackResumeLedger.Kind.AUDIO).completedCount == 1,
                "new plan generation accepts new SHA");
        TrackResumeLedger.Decision oldGenOnSwitched = ledger.shouldSkipDownload(
                TrackResumeLedger.Kind.AUDIO, "gen-1", tag,
                TrackResumeLedger.LocalFileProbe.of(true, data1.length, sha1));
        check(!oldGenOnSwitched.skip, "switched ledger rejects old generation lookup");
        TrackResumeLedger.Decision newGen = ledger.shouldSkipDownload(
                TrackResumeLedger.Kind.AUDIO, "gen-2", tag,
                TrackResumeLedger.LocalFileProbe.of(true, data2.length, sha2));
        check(newGen.skip, "new generation entry skips with matching content");

        expectIllegalArgument(() -> {
            ledger.markComplete(TrackResumeLedger.Kind.AUDIO, second, data2.length - 1L);
        }, "actualVerifiedBytes mismatch rejected");
    }

    private static void serializationAndMalformed() {
        byte[] videoBytes = "video-serial".getBytes(StandardCharsets.UTF_8);
        byte[] audioBytes = "audio-serial".getBytes(StandardCharsets.UTF_8);
        String vSha = sha256(videoBytes);
        String aSha = sha256(audioBytes);
        String gen = "gen-valid";
        TrackResumeLedger.Entry video = entry(TrackResumeLedger.Kind.VIDEO, videoBytes.length,
                vSha, "\"etag\tv1\"", "tag\twith\nnewline=中文", "primary/part\t1");
        TrackResumeLedger.Entry audio = entry(TrackResumeLedger.Kind.AUDIO, audioBytes.length,
                aSha.toUpperCase(java.util.Locale.ROOT), "\"etag-v1\"", "bvid:BV1:cid:1:qn:80:audio", "audio");
        check(aSha.equals(audio.sha256Hex), "uppercase SHA normalized lowercase");

        TrackResumeLedger.Ledger ledger = new TrackResumeLedger.Ledger(gen);
        ledger.markComplete(TrackResumeLedger.Kind.VIDEO, video);
        ledger.markComplete(TrackResumeLedger.Kind.AUDIO, audio);
        String text = ledger.toText();
        int newlineCount = 0;
        for (int i = 0; i < text.length(); i++) if (text.charAt(i) == '\n') newlineCount++;
        check(text.endsWith("\n") && newlineCount == 2 && text.split("\n", -1).length == 3,
                "two records are line-oriented safe encoding");
        TrackResumeLedger.Ledger loaded = TrackResumeLedger.Ledger.fromText(text, gen);
        check(loaded.droppedStaleCount() == 0 && text.equals(loaded.toText()),
                "roundtrip preserves text and order");
        TrackResumeLedger.Entry loadedVideo = loaded.completedEntry(TrackResumeLedger.Kind.VIDEO);
        check(loadedVideo != null && "\"etag\tv1\"".equals(loadedVideo.strongEtag)
                && "tag\twith\nnewline=中文".equals(loadedVideo.representationTag)
                && "primary/part\t1".equals(loadedVideo.tempPathHash)
                && vSha.equals(loadedVideo.sha256Hex), "special chars roundtrip safely");
        TrackResumeLedger.Decision skipVideo = loaded.shouldSkipDownload(TrackResumeLedger.Kind.VIDEO,
                gen, video.representationTag, TrackResumeLedger.LocalFileProbe.of(
                        true, videoBytes.length, vSha));
        check(skipVideo.skip, "loaded ledger skips verified video");

        String crlf = TrackResumeLedger.Ledger.fromText(text.replace("\n", "\r\n"), gen).toText();
        check(text.equals(crlf), "CRLF input tolerated");

        TrackResumeLedger.Ledger old = new TrackResumeLedger.Ledger("gen-old");
        old.markComplete(TrackResumeLedger.Kind.VIDEO, entry(TrackResumeLedger.Kind.VIDEO,
                videoBytes.length, vSha, null, "old-tag", "primary"));
        String oldLine = old.toText();
        String[] malformed = {
                "broken-line",
                "=abc",
                "gen-valid/VIDEO=",
                "gen-valid/UNKNOWN=YWJj",
                "gen-valid/VIDEO=%%%notbase64",
                "gen-valid/AUDIO=YWJj",
                "gen-valid/PRIMARY_SINGLE=YWJj"
        };
        String dirty = text + oldLine + String.join("\n", malformed) + "\n\n";
        TrackResumeLedger.Ledger cleaned = TrackResumeLedger.Ledger.fromText(dirty, gen);
        int expectedDropped = malformed.length + 1;
        check(cleaned.droppedStaleCount() == expectedDropped,
                "stale and malformed lines counted: " + cleaned.droppedStaleCount()
                        + " expected " + expectedDropped);
        check(cleaned.summary(TrackResumeLedger.Kind.VIDEO, TrackResumeLedger.Kind.AUDIO)
                .completedCount == 2, "valid records survive dirty text");
        check(cleaned.toText().equals(text), "cleaned ledger prints only current valid records");
        check(cleaned.summary().droppedStaleCount == expectedDropped,
                "summary exposes dropped stale count");

        TrackResumeLedger.Ledger crossGen = TrackResumeLedger.Ledger.fromText(text, "gen-new");
        check(crossGen.droppedStaleCount() == 2 && crossGen.completedEntry(TrackResumeLedger.Kind.VIDEO) == null
                && crossGen.completedEntry(TrackResumeLedger.Kind.AUDIO) == null,
                "expected generation mismatch drops all stale records");
        TrackResumeLedger.Ledger garbage = TrackResumeLedger.Ledger.fromText("???\n===\r\n\u0000", gen);
        check(garbage.droppedStaleCount() >= 2 && garbage.toText().isEmpty(),
                "garbage text does not throw and yields empty ledger");

        TrackResumeLedger.TrackKey key = new TrackResumeLedger.TrackKey("gen/x", TrackResumeLedger.Kind.AUDIO);
        check(key.key().equals("gen/x/AUDIO")
                && TrackResumeLedger.TrackKey.parse("gen/x/AUDIO").planGeneration.equals("gen/x")
                && TrackResumeLedger.TrackKey.parse("gen/x/AUDIO").kind == TrackResumeLedger.Kind.AUDIO,
                "TrackKey encoding/parsing");
    }

    private static void invalidInputs() {
        String sha = "a".repeat(64);
        expectIllegalArgument(() -> {
            new TrackResumeLedger.Entry(TrackResumeLedger.Kind.VIDEO, 0L, sha, null, "tag", "temp");
        }, "zero expectedBytes rejected");
        expectIllegalArgument(() -> {
            new TrackResumeLedger.Entry(TrackResumeLedger.Kind.VIDEO, -1L, sha, null, "tag", "temp");
        }, "negative expectedBytes rejected");
        expectIllegalArgument(() -> {
            new TrackResumeLedger.Entry(TrackResumeLedger.Kind.VIDEO, 10L, "a".repeat(63), null, "tag", "temp");
        }, "short sha rejected");
        expectIllegalArgument(() -> {
            new TrackResumeLedger.Entry(TrackResumeLedger.Kind.VIDEO, 10L, "g".repeat(64), null, "tag", "temp");
        }, "non-hex sha rejected");
        expectIllegalArgument(() -> {
            new TrackResumeLedger.Entry(TrackResumeLedger.Kind.VIDEO, 10L, sha, null, " ", "temp");
        }, "blank representationTag rejected");
        expectIllegalArgument(() -> {
            new TrackResumeLedger.Entry(TrackResumeLedger.Kind.VIDEO, 10L, sha, null, "tag", "temp?token=secret");
        }, "URL query in tempPathHash rejected");
        expectIllegalArgument(() -> {
            new TrackResumeLedger.Entry(null, 10L, sha, null, "tag", "temp");
        }, "null kind rejected");

        TrackResumeLedger.Ledger ledger = new TrackResumeLedger.Ledger("gen");
        TrackResumeLedger.Entry entry = new TrackResumeLedger.Entry(
                TrackResumeLedger.Kind.VIDEO, 10L, sha.toUpperCase(java.util.Locale.ROOT),
                "  \"etag\"  ", " tag ", " temp ");
        check(sha.equals(entry.sha256Hex) && "\"etag\"".equals(entry.strongEtag)
                && "tag".equals(entry.representationTag) && "temp".equals(entry.tempPathHash),
                "entry trims and lowercase-normalizes valid fields");
        ledger.markComplete(TrackResumeLedger.Kind.VIDEO, entry);
        expectIllegalArgument(() -> {
            ledger.markComplete(TrackResumeLedger.Kind.AUDIO, entry);
        }, "entry kind mismatch rejected");
        TrackResumeLedger.Summary videoOnly = ledger.summary(
                TrackResumeLedger.Kind.VIDEO, TrackResumeLedger.Kind.PRIMARY_SINGLE);
        check(videoOnly.completedCount == 1
                && videoOnly.completedKinds.equals(List.of(TrackResumeLedger.Kind.VIDEO))
                && videoOnly.missingKinds.equals(List.of(TrackResumeLedger.Kind.PRIMARY_SINGLE)),
                "summary completed/missing kinds");

        TrackResumeLedger.Entry single = new TrackResumeLedger.Entry(
                TrackResumeLedger.Kind.PRIMARY_SINGLE, 20L, "b".repeat(64), null, "single-tag", "primary");
        ledger.markComplete(TrackResumeLedger.Kind.PRIMARY_SINGLE, single);
        List<String> ids = new ArrayList<>();
        ids.add(single.kind().name());
        check(ids.contains("PRIMARY_SINGLE") && ledger.hasCompleted(TrackResumeLedger.Kind.PRIMARY_SINGLE),
                "primary single kind tracked");
    }

    public static void main(String[] args) {
        resumeFlow();
        verificationFailures();
        generationConflictAndIdempotence();
        serializationAndMalformed();
        invalidInputs();
        System.out.println("PASS " + passed + " S07TrackLedgerChecks");
    }
}
