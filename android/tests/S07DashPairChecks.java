package app.link.mobile;

import java.util.List;
import java.util.Set;

/** Pure-JVM assertions for DASH audio/video pairing, identity safety and fallback rules. */
public final class S07DashPairChecks {
    private static final String BV = "BV1TESTPLAY1";
    private static final long CID = 1001L;
    private static final long DUR = 600_000L;
    private static int passed;

    private S07DashPairChecks() {}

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

    private static BiliDashPairPlan.Candidate video(String bvid, long cid, String quality,
                                                    String codec, long bandwidth, Long bytes,
                                                    long durationMs, String fingerprint) {
        return BiliDashPairPlan.Candidate.video(bvid, cid, quality, codec, bandwidth, bytes,
                durationMs, fingerprint);
    }

    private static BiliDashPairPlan.Candidate audio(String bvid, long cid, String quality,
                                                    String codec, long bandwidth, Long bytes,
                                                    long durationMs, String fingerprint) {
        return BiliDashPairPlan.Candidate.audio(bvid, cid, quality, codec, bandwidth, bytes,
                durationMs, fingerprint);
    }

    private static BiliDashPairPlan.Request request(String targetQuality, List<String> preferred,
                                                     Set<String> supported, boolean fallback,
                                                     String audioPreferred) {
        return new BiliDashPairPlan.Request(BV, CID, targetQuality, preferred, supported,
                fallback, audioPreferred);
    }

    private static BiliDashPairPlan.Request request(String targetQuality, boolean fallback) {
        return request(targetQuality, List.of("h264"), Set.of("h264"), fallback, "aac");
    }

    private static boolean hasMessage(List<String> messages, String fragment) {
        for (String message : messages) if (message.contains(fragment)) return true;
        return false;
    }

    private static boolean hasContaining(List<String> values, String fragment) {
        for (String value : values) if (value.contains(fragment)) return true;
        return false;
    }

    private static void crossTrackAndDuration() {
        BiliDashPairPlan.Candidate vMain = video(BV, CID, "80", "h264",
                4_000_000L, 1000L, DUR, "v-main");
        BiliDashPairPlan.Candidate vOtherBv = video("BVOTHERPLAY", CID, "80", "h264",
                4_000_000L, 1000L, DUR, "v-other-bv");
        BiliDashPairPlan.Candidate vOtherCid = video(BV, CID + 1L, "80", "h264",
                4_000_000L, 1000L, DUR, "v-other-cid");
        BiliDashPairPlan.Candidate aMain = audio(BV, CID, "30280", "aac",
                128_000L, 100L, DUR, "a-main");
        BiliDashPairPlan.Candidate aOtherBv = audio("BVOTHERPLAY", CID, "30280", "aac",
                128_000L, 100L, DUR, "a-other-bv");
        BiliDashPairPlan.Candidate aOtherCid = audio(BV, CID + 1L, "30280", "aac",
                128_000L, 100L, DUR, "a-other-cid");
        BiliDashPairPlan.Request req = request("80", false);
        BiliDashPairPlan.MatchResult result = BiliDashPairPlan.matchVideoAudio(
                List.of(vOtherBv, vOtherCid, aOtherBv, aOtherCid, vMain, aMain), req, true);
        check(result.success && result.errors.isEmpty(), "same work/episode pair succeeds");
        check(result.pairOrNull.video == vMain && result.pairOrNull.audio == aMain,
                "cross bvid/cid candidates never selected");
        check(result.pairOrNull.video.bvid.equals(BV) && result.pairOrNull.video.cid == CID
                && result.pairOrNull.audio.cid == CID, "selected pair identity exact");
        check(hasMessage(result.pairOrNull.messages, "已忽略 4 个跨作品/跨分集候选"),
                "cross candidates noted in messages");

        BiliDashPairPlan.PairValidation crossV = BiliDashPairPlan.validatePair(
                vOtherBv, aMain, BV, CID);
        check(!crossV.valid && crossV.error.contains("跨作品") && !crossV.errors.isEmpty(),
                "validatePair rejects cross-work video");
        BiliDashPairPlan.PairValidation crossVcid = BiliDashPairPlan.validatePair(
                vOtherCid, aMain, BV, CID);
        check(!crossVcid.valid && crossVcid.error.contains("跨分集"),
                "validatePair rejects cross-episode video");
        BiliDashPairPlan.PairValidation crossA = BiliDashPairPlan.validatePair(
                vMain, aOtherBv, BV, CID);
        check(!crossA.valid && crossA.error.contains("跨作品"),
                "validatePair rejects cross-work audio");
        BiliDashPairPlan.PairValidation crossAcid = BiliDashPairPlan.validatePair(
                vMain, aOtherCid, BV, CID);
        check(!crossAcid.valid && crossAcid.error.contains("跨分集"),
                "validatePair rejects cross-episode audio");
        BiliDashPairPlan.PairValidation wrongKind = BiliDashPairPlan.validatePair(
                aMain, vMain, BV, CID);
        check(!wrongKind.valid && wrongKind.error.contains("VIDEO"),
                "validatePair rejects wrong kind positions");
        BiliDashPairPlan.PairValidation pureVideo = BiliDashPairPlan.validatePair(
                vMain, null, BV, CID);
        check(pureVideo.valid && pureVideo.error == null && pureVideo.warnings.isEmpty(),
                "validatePair accepts explicit video-only");
        BiliDashPairPlan.PairValidation badExpectation = BiliDashPairPlan.validatePair(
                vMain, aMain, " ", CID);
        check(!badExpectation.valid && badExpectation.error.contains("期望"),
                "validatePair rejects invalid expected identity");

        BiliDashPairPlan.Candidate aFiveSec = audio(BV, CID, "30280", "aac",
                128_000L, 100L, DUR + 5_000L, "a-dur5");
        BiliDashPairPlan.PairValidation tooFar = BiliDashPairPlan.validatePair(
                vMain, aFiveSec, BV, CID);
        check(!tooFar.valid && tooFar.error.contains("音画时长差")
                && tooFar.error.contains("5000") && tooFar.error.contains("错拼"),
                "5s duration difference rejected with explanation");
        BiliDashPairPlan.MatchResult rejected = BiliDashPairPlan.matchVideoAudio(
                List.of(vMain, aFiveSec), req, true);
        check(!rejected.success && rejected.pairOrNull == null
                && rejected.errors.get(0).contains("音画时长差"),
                "matcher rejects 5s mismatched audio when audio required");
        BiliDashPairPlan.MatchResult videoOnly = BiliDashPairPlan.matchVideoAudio(
                List.of(vMain, aFiveSec), req, false);
        check(videoOnly.success && videoOnly.pairOrNull.audio == null
                && hasMessage(videoOnly.pairOrNull.messages, "仅视频轨无配对音轨"),
                "optional audio mode drops mismatched audio and explains video-only");

        BiliDashPairPlan.Candidate aOneSec = audio(BV, CID, "30280", "aac",
                128_000L, 100L, DUR + 1_000L, "a-dur1");
        BiliDashPairPlan.PairValidation slight = BiliDashPairPlan.validatePair(
                vMain, aOneSec, BV, CID);
        check(slight.valid && slight.warnings.size() == 1
                && slight.warnings.get(0).contains("音画时长差")
                && slight.warnings.get(0).contains("1000"),
                "1s duration difference allowed with warning");
        BiliDashPairPlan.MatchResult warnPair = BiliDashPairPlan.matchVideoAudio(
                List.of(vMain, aOneSec), req, true);
        check(warnPair.success && warnPair.errors.isEmpty()
                && hasMessage(warnPair.pairOrNull.messages, "音画时长差"),
                "1s warning included in pair messages");

        BiliDashPairPlan.Candidate aNear = audio(BV, CID, "30280", "aac",
                128_000L, 100L, DUR + 200L, "a-near");
        BiliDashPairPlan.PairValidation near = BiliDashPairPlan.validatePair(
                vMain, aNear, BV, CID);
        check(near.valid && near.warnings.isEmpty(), "<=300ms duration difference has no warning");
        BiliDashPairPlan.Candidate unknownDuration = audio(BV, CID, "30280", "aac",
                128_000L, 100L, -1L, "a-unknown-dur");
        check(BiliDashPairPlan.validatePair(vMain, unknownDuration, BV, CID).valid,
                "unknown duration does not reject pairing");
    }

    private static void qualityFallbackAndUnsupportedCodec() {
        BiliDashPairPlan.Candidate v64 = video(BV, CID, "64", "h264",
                3_000_000L, 900L, DUR, "v64");
        BiliDashPairPlan.Candidate v32 = video(BV, CID, "32", "h264",
                1_500_000L, 500L, DUR, "v32");
        BiliDashPairPlan.Candidate aMain = audio(BV, CID, "30280", "aac",
                128_000L, 100L, DUR, "a-main");
        BiliDashPairPlan.MatchResult refused = BiliDashPairPlan.matchVideoAudio(
                List.of(v32, v64, aMain), request("80", false), true);
        check(!refused.success && refused.pairOrNull == null
                && refused.errors.get(0).contains("指定画质不可用且未开启降级，拒绝静默降档"),
                "missing target quality refuses silent downgrade");
        check(refused.availableVideoQualities.equals(List.of("64", "32")),
                "available video qualities sorted descending");

        BiliDashPairPlan.MatchResult downgraded = BiliDashPairPlan.matchVideoAudio(
                List.of(v32, v64, aMain), request("80", true), true);
        check(downgraded.success && downgraded.pairOrNull.video == v64
                && downgraded.pairOrNull.qualityFallbackUsed()
                && hasMessage(downgraded.pairOrNull.messages, "降级")
                && hasMessage(downgraded.pairOrNull.messages, "64"),
                "explicit fallback picks closest lower quality with notice");
        check(downgraded.pairOrNull.messages.stream().anyMatch(m ->
                m.contains("480P") || m.contains("720P")), "fallback message carries quality label");

        BiliDashPairPlan.Candidate v116 = video(BV, CID, "116", "h264",
                7_000_000L, 2000L, DUR, "v116");
        BiliDashPairPlan.Candidate v96 = video(BV, CID, "96", "h264",
                5_000_000L, 1500L, DUR, "v96");
        BiliDashPairPlan.MatchResult higherOnly = BiliDashPairPlan.matchVideoAudio(
                List.of(v116, v96, aMain), request("80", true), true);
        check(higherOnly.success && higherOnly.pairOrNull.video == v96
                && higherOnly.pairOrNull.qualityFallbackUsed(),
                "fallback with only higher qualities picks closest higher");

        BiliDashPairPlan.Candidate v80Av1 = video(BV, CID, "80", "av1",
                6_000_000L, 1800L, DUR, "v80-av1");
        BiliDashPairPlan.Request h264Only = request("80", List.of("h264"),
                Set.of("h264"), false, "aac");
        BiliDashPairPlan.MatchResult unsupportedRefused = BiliDashPairPlan.matchVideoAudio(
                List.of(v80Av1, v64, aMain), h264Only, true);
        check(!unsupportedRefused.success
                && unsupportedRefused.errors.get(0).contains("指定画质不可用且未开启降级，拒绝静默降档")
                && unsupportedRefused.errors.get(0).contains("不支持")
                && unsupportedRefused.availableVideoQualities.equals(List.of("64")),
                "target quality with unsupported codec refuses without fallback");
        BiliDashPairPlan.Request h264Fallback = request("80", List.of("h264"),
                Set.of("h264"), true, "aac");
        BiliDashPairPlan.MatchResult unsupportedFallback = BiliDashPairPlan.matchVideoAudio(
                List.of(v80Av1, v64, aMain), h264Fallback, true);
        check(unsupportedFallback.success && unsupportedFallback.pairOrNull.video == v64
                && unsupportedFallback.pairOrNull.qualityFallbackUsed()
                && hasMessage(unsupportedFallback.pairOrNull.messages, "降级"),
                "target quality unsupported codec falls back only when enabled");
    }

    private static void codecPreferenceAndAudioCompatibility() {
        BiliDashPairPlan.Candidate vAv1 = video(BV, CID, "80", "av1",
                3_000_000L, 800L, DUR, "v-av1");
        BiliDashPairPlan.Candidate vHevc = video(BV, CID, "80", "hevc",
                4_000_000L, 900L, DUR, "v-hevc");
        BiliDashPairPlan.Candidate vH264Low = video(BV, CID, "80", "h264",
                2_000_000L, 1000L, DUR, "v-h264-low");
        BiliDashPairPlan.Candidate vH264High = video(BV, CID, "80", "h264",
                6_000_000L, 1100L, DUR, "v-h264-high");
        BiliDashPairPlan.Candidate aAac = audio(BV, CID, "30280", "aac",
                128_000L, 100L, DUR, "a-aac-128");
        BiliDashPairPlan.Candidate aMp4a = audio(BV, CID, "30280", "mp4a",
                192_000L, 150L, DUR, "a-mp4a-192");
        BiliDashPairPlan.Candidate aFlac = audio(BV, CID, "30250", "flac",
                900_000L, 2000L, DUR, "a-flac-900");

        BiliDashPairPlan.MatchResult av1First = BiliDashPairPlan.matchVideoAudio(
                List.of(vH264High, vHevc, vAv1, aAac, aMp4a, aFlac),
                request("80", List.of("av1", "h264"), Set.of("h264", "hevc", "av1"),
                        false, "aac"), true);
        check(av1First.success && av1First.pairOrNull.video == vAv1,
                "preferred codec order av1 before h264 wins");
        check(hasMessage(av1First.pairOrNull.messages, "编码偏好匹配"),
                "codec preference match explained");
        check(av1First.pairOrNull.audio == aAac,
                "exact aac preference wins over higher-bandwidth mp4a and flac");
        check(hasMessage(av1First.pairOrNull.messages, "音频编码偏好匹配：aac"),
                "audio preference matched message");

        BiliDashPairPlan.MatchResult h264First = BiliDashPairPlan.matchVideoAudio(
                List.of(vAv1, vHevc, vH264Low, vH264High, aAac),
                request("80", List.of("h264", "av1"), Set.of("h264", "hevc", "av1"),
                        false, "aac"), true);
        check(h264First.success && h264First.pairOrNull.video == vH264High,
                "same preferred codec picks higher bandwidth node");

        BiliDashPairPlan.MatchResult defaultCodec = BiliDashPairPlan.matchVideoAudio(
                List.of(vAv1, vHevc, vH264Low, vH264High, aAac),
                request("80", List.of(), Set.of("h264", "hevc", "av1"), false, "aac"), true);
        check(defaultCodec.success && defaultCodec.pairOrNull.video == vH264High
                && hasMessage(defaultCodec.pairOrNull.messages, "未指定视频编码偏好"),
                "empty preference defaults to h264 priority");

        BiliDashPairPlan.MatchResult compatibleFallback = BiliDashPairPlan.matchVideoAudio(
                List.of(vH264High, aMp4a, aFlac), request("80", false), true);
        check(compatibleFallback.success && compatibleFallback.pairOrNull.audio == aMp4a
                && hasMessage(compatibleFallback.pairOrNull.messages, "MP4 兼容编码")
                && hasMessage(compatibleFallback.pairOrNull.messages, "mp4a"),
                "aac preference falls back to compatible mp4a but not flac");

        BiliDashPairPlan.MatchResult onlyFlacRequired = BiliDashPairPlan.matchVideoAudio(
                List.of(vH264High, aFlac), request("80", false), true);
        check(!onlyFlacRequired.success && onlyFlacRequired.pairOrNull == null
                && onlyFlacRequired.errors.get(0).contains("没有与 MP4 兼容的音频轨")
                && onlyFlacRequired.errors.get(0).contains("flac"),
                "aac preference rejects incompatible flac when audio required");
        BiliDashPairPlan.MatchResult onlyFlacOptional = BiliDashPairPlan.matchVideoAudio(
                List.of(vH264High, aFlac), request("80", false), false);
        check(onlyFlacOptional.success && onlyFlacOptional.pairOrNull.audio == null
                && hasMessage(onlyFlacOptional.pairOrNull.messages, "仅视频轨无配对音轨"),
                "optional audio allows video-only and explains");

        BiliDashPairPlan.MatchResult noAudioRequired = BiliDashPairPlan.matchVideoAudio(
                List.of(vH264High), request("80", List.of("h264"), Set.of("h264"), false, null), true);
        check(!noAudioRequired.success
                && noAudioRequired.errors.get(0).contains("没有可用音频轨"),
                "required audio fails when no audio candidates exist");

        BiliDashPairPlan.MatchResult unlimitedAudio = BiliDashPairPlan.matchVideoAudio(
                List.of(vH264High, aAac, aMp4a, aFlac),
                request("80", List.of("h264"), Set.of("h264"), false, null), true);
        check(unlimitedAudio.success && unlimitedAudio.pairOrNull.audio == aFlac
                && hasMessage(unlimitedAudio.pairOrNull.messages, "未指定音频编码偏好"),
                "null audio preference allows highest bandwidth audio");

        check("h264".equals(BiliDashPairPlan.codecFamily("avc1.640028"))
                && "aac".equals(BiliDashPairPlan.codecFamily("mp4a.40.2"))
                && "hevc".equals(BiliDashPairPlan.codecFamily("hvc1"))
                && "av1".equals(BiliDashPairPlan.codecFamily("av01")),
                "codec families normalize common tokens");
        check("1080P".equals(BiliDashPairPlan.qualityLabel("80"))
                && "720P".equals(BiliDashPairPlan.qualityLabel("64"))
                && "480P".equals(BiliDashPairPlan.qualityLabel("32")),
                "quality labels consistent with project mapping");
    }

    private static void audioOnlyAndPlanToken() {
        BiliDashPairPlan.Candidate a128 = audio(BV, CID, "30280", "aac",
                128_000L, 100L, DUR, "a-128");
        BiliDashPairPlan.Candidate a256 = audio(BV, CID, "30280", "aac",
                256_000L, 200L, DUR, "a-256");
        BiliDashPairPlan.Candidate aCross = audio(BV, CID + 1L, "30280", "aac",
                999_000L, 900L, DUR, "a-cross");
        BiliDashPairPlan.Request req = request("80", false);
        BiliDashPairPlan.MatchResult audioOnly = BiliDashPairPlan.matchAudioOnly(
                List.of(aCross, a128, a256), req);
        check(audioOnly.success && audioOnly.pairOrNull.video == null
                && audioOnly.pairOrNull.audio == a256 && audioOnly.errors.isEmpty(),
                "audio-only selects highest bandwidth same-episode audio");
        check(hasMessage(audioOnly.pairOrNull.messages, "已忽略 1 个跨作品/跨分集候选"),
                "audio-only ignores cross candidates");

        BiliDashPairPlan.Candidate vA = video(BV, CID, "80", "h264",
                4_000_000L, 1000L, DUR, "v-fp-a");
        BiliDashPairPlan.Candidate vB = video(BV, CID, "80", "h264",
                4_000_000L, 1000L, DUR, "v-fp-b");
        BiliDashPairPlan.Candidate aA = audio(BV, CID, "30280", "aac",
                128_000L, 100L, DUR, "a-fp-a");
        BiliDashPairPlan.Candidate aB = audio(BV, CID, "30280", "aac",
                128_000L, 100L, DUR, "a-fp-b");
        BiliDashPairPlan.MatchResult one = BiliDashPairPlan.matchVideoAudio(
                List.of(vA, aA), req, true);
        BiliDashPairPlan.MatchResult two = BiliDashPairPlan.matchVideoAudio(
                List.of(vA, aA), req, true);
        check(one.success && two.success, "token baseline matches succeed");
        String token = one.pairOrNull.planToken;
        check(token.matches("[0-9a-f]{32}") && token.equals(two.pairOrNull.planToken)
                && token.equals(BiliDashPairPlan.computePlanToken(vA, aA)),
                "planToken deterministic 32-char SHA-256 prefix");
        BiliDashPairPlan.MatchResult videoFpChanged = BiliDashPairPlan.matchVideoAudio(
                List.of(vB, aA), req, true);
        BiliDashPairPlan.MatchResult audioFpChanged = BiliDashPairPlan.matchVideoAudio(
                List.of(vA, aB), req, true);
        check(videoFpChanged.success && !token.equals(videoFpChanged.pairOrNull.planToken),
                "planToken changes when video baseUrl fingerprint changes");
        check(audioFpChanged.success && !token.equals(audioFpChanged.pairOrNull.planToken),
                "planToken changes when audio baseUrl fingerprint changes");
    }

    private static void validationAndLabels() {
        String fp = "path/fp";
        expectIllegalArgument(() -> video(" ", CID, "80", "h264", 1L, null, DUR, fp),
                "blank bvid rejected");
        expectIllegalArgument(() -> video(BV, 0L, "80", "h264", 1L, null, DUR, fp),
                "non-positive cid rejected");
        expectIllegalArgument(() -> video(BV, CID, " ", "h264", 1L, null, DUR, fp),
                "blank quality rejected");
        expectIllegalArgument(() -> video(BV, CID, "80", " ", 1L, null, DUR, fp),
                "blank codec rejected");
        expectIllegalArgument(() -> video(BV, CID, "80", "h264", -2L, null, DUR, fp),
                "bandwidth below -1 rejected");
        expectIllegalArgument(() -> video(BV, CID, "80", "h264", 1L, -1L, DUR, fp),
                "negative estimatedBytes rejected");
        expectIllegalArgument(() -> video(BV, CID, "80", "h264", 1L, null, -2L, fp),
                "duration below -1 rejected");
        expectIllegalArgument(() -> video(BV, CID, "80", "h264", 1L, null, DUR, "fp?token=secret"),
                "fingerprint with query rejected");
        expectIllegalArgument(() -> video(BV, CID, "80", "h264", 1L, null, DUR, "https://cdn/x"),
                "fingerprint full URL rejected");
        expectIllegalArgument(() -> new BiliDashPairPlan.Candidate(BV, CID, null, "80",
                "h264", 1L, null, DUR, fp), "null kind rejected");

        expectIllegalArgument(() -> request("80", List.of("h264"), Set.of(), false, "aac"),
                "empty device codec set rejected");
        expectIllegalArgument(() -> request("80", List.of("h264"), null, false, "aac"),
                "null device codec set rejected");
        expectIllegalArgument(() -> request("80", List.of(" "), Set.of(" "), false, "aac"),
                "blank-only device codec set rejected");
        expectIllegalArgument(() -> new BiliDashPairPlan.Request(" ", CID, "80",
                List.of("h264"), Set.of("h264"), false, "aac"), "request blank bvid rejected");
        BiliDashPairPlan.Request defaults = new BiliDashPairPlan.Request(BV, CID, "80",
                List.of("h264"), Set.of("h264"), "aac");
        check(!defaults.allowQualityFallback, "allowQualityFallback defaults to false");

        BiliDashPairPlan.Candidate unknown = video(BV, CID, "80", "h264", -1L, null, -1L, fp);
        check("待定".equals(unknown.sizeLabel()) && !"0 B".equals(unknown.sizeLabel()),
                "missing estimated bytes shows 待定");
        BiliDashPairPlan.Candidate zero = video(BV, CID, "80", "h264", -1L, 0L, -1L, fp);
        check("待定".equals(zero.sizeLabel()), "zero estimate never shows 0 B");
        BiliDashPairPlan.Candidate known = video(BV, CID, "80", "h264", 1L, 1234L, -1L, fp);
        check(!known.sizeLabel().equals("待定") && known.sizeLabel().contains("KB"),
                "known estimate gets readable label");

        BiliDashPairPlan.Candidate v = video(BV, CID, "80", "h264", 1L, null, DUR, fp);
        BiliDashPairPlan.Candidate a = audio(BV, CID, "30280", "aac", 1L, null, DUR, fp);
        BiliDashPairPlan.MatchResult failure = BiliDashPairPlan.matchVideoAudio(
                List.of(v, a), request("80", false), false);
        check(failure.success && failure.availableVideoQualities.equals(List.of("80")),
                "success exposes available quality list");
        BiliDashPairPlan.MatchResult nullReq = BiliDashPairPlan.matchVideoAudio(List.of(v), null, true);
        check(!nullReq.success && nullReq.pairOrNull == null && !nullReq.errors.isEmpty(),
                "null request returns explicit failure");
        BiliDashPairPlan.MatchResult emptyPool = BiliDashPairPlan.matchVideoAudio(
                List.of(), request("80", false), true);
        check(!emptyPool.success && emptyPool.availableVideoQualities.isEmpty(),
                "empty pool returns explicit failure");
    }

    public static void main(String[] args) {
        crossTrackAndDuration();
        qualityFallbackAndUnsupportedCodec();
        codecPreferenceAndAudioCompatibility();
        audioOnlyAndPlanToken();
        validationAndLabels();
        System.out.println("PASS " + passed + " S07DashPairChecks");
    }
}
