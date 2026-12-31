package app.link.mobile;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.Collections;

/** Exercises the real signed update-manifest verifier without Android framework stubs. */
public final class AndroidUpdateManifestChecks {
    private static void check(boolean condition, String label) {
        if (!condition) throw new AssertionError(label);
    }

    private static void rejects(String json, String label) {
        try {
            AndroidUpdateManifest.parseVerified(json);
            throw new AssertionError(label);
        } catch (IllegalArgumentException expected) {
            check(expected.getMessage() != null && !expected.getMessage().isBlank(), label);
        }
    }

    private static void checkSignerCompatibility() {
        AndroidUpdatePolicy.SignatureResult match = AndroidUpdatePolicy.SignatureResult.MATCH;
        AndroidUpdatePolicy.SignatureResult mismatch = AndroidUpdatePolicy.SignatureResult.MISMATCH;
        AndroidUpdatePolicy.SignatureResult unreadable = AndroidUpdatePolicy.SignatureResult.UNREADABLE;
        var empty = Collections.<String>emptyList();

        var installedA = new AndroidUpdatePolicy.SignerInfo(Collections.singletonList("certA"), Collections.singletonList("certA"), false, empty);
        var candidateLegacyA = new AndroidUpdatePolicy.SignerInfo(null, null, false, Collections.singletonList("certA"));
        var candidateLegacyEmptySigningA = new AndroidUpdatePolicy.SignerInfo(empty, empty, false, Collections.singletonList("certA"));
        var candidateLegacyB = new AndroidUpdatePolicy.SignerInfo(null, null, false, Collections.singletonList("certB"));
        var candidateMissing = new AndroidUpdatePolicy.SignerInfo(null, null, false, empty);
        var installedMissing = new AndroidUpdatePolicy.SignerInfo(null, null, false, empty);
        var installedLegacyA = new AndroidUpdatePolicy.SignerInfo(null, null, false, Collections.singletonList("certA"));

        check(AndroidUpdatePolicy.compareSigners(installedA, candidateLegacyA) == match, "api29 legacy match with null signingInfo");
        check(AndroidUpdatePolicy.compareSigners(installedA, candidateLegacyEmptySigningA) == match, "api29 legacy match with empty signingInfo");
        check(AndroidUpdatePolicy.compareSigners(installedA, candidateLegacyB) == mismatch, "api29 legacy mismatch");
        check(AndroidUpdatePolicy.compareSigners(installedLegacyA, new AndroidUpdatePolicy.SignerInfo(Collections.singletonList("certA"), Collections.singletonList("certA"), false, empty)) == match, "installed legacy matches candidate signingInfo");
        check(AndroidUpdatePolicy.compareSigners(installedLegacyA, candidateLegacyA) == match, "both legacy match");

        var installedMulti = new AndroidUpdatePolicy.SignerInfo(Arrays.asList("certA", "certB"), empty, true, empty);
        var candidateMultiLegacyPartial = new AndroidUpdatePolicy.SignerInfo(null, null, false, Collections.singletonList("certA"));
        var candidateMultiLegacyOverlap = new AndroidUpdatePolicy.SignerInfo(null, null, false, Arrays.asList("certA", "certC"));
        var candidateMultiLegacyExact = new AndroidUpdatePolicy.SignerInfo(null, null, false, Arrays.asList("certB", "certA"));
        check(AndroidUpdatePolicy.compareSigners(installedMulti, candidateMultiLegacyPartial) == mismatch, "multi legacy partial subset rejected");
        check(AndroidUpdatePolicy.compareSigners(installedMulti, candidateMultiLegacyOverlap) == mismatch, "multi legacy partial overlap rejected");
        check(AndroidUpdatePolicy.compareSigners(installedMulti, candidateMultiLegacyExact) == match, "multi legacy exact set accepted");

        check(AndroidUpdatePolicy.compareSigners(installedMissing, candidateMissing) == unreadable, "both missing unreadable");
        check(AndroidUpdatePolicy.compareSigners(installedA, candidateMissing) == unreadable, "candidate missing unreadable");
        check(AndroidUpdatePolicy.compareSigners(installedMissing, candidateLegacyA) == unreadable, "installed missing unreadable");
        check(AndroidUpdatePolicy.compareSigners(installedA, new AndroidUpdatePolicy.SignerInfo(empty, empty, false, Arrays.asList(null, "  "))) == unreadable, "blank legacy unreadable");
        check(AndroidUpdatePolicy.compareSigners(null, candidateLegacyA) == unreadable, "null signer info unreadable");

        var installedRotatedB = new AndroidUpdatePolicy.SignerInfo(Collections.singletonList("certB"), Arrays.asList("certA", "certB"), false, Collections.singletonList("certA"));
        check(AndroidUpdatePolicy.compareSigners(installedRotatedB, new AndroidUpdatePolicy.SignerInfo(null, null, false, Collections.singletonList("certB"))) == match, "rotated current matches legacy current cert");
        check(AndroidUpdatePolicy.compareSigners(installedRotatedB, candidateLegacyA) == mismatch, "rotated current rejects legacy ancestor rollback");

        var candidateForwardB = new AndroidUpdatePolicy.SignerInfo(Collections.singletonList("certB"), Arrays.asList("certA", "certB"), false, empty);
        var candidateRollbackA = new AndroidUpdatePolicy.SignerInfo(Collections.singletonList("certA"), Collections.singletonList("certA"), false, empty);
        var installedBranchB = new AndroidUpdatePolicy.SignerInfo(Collections.singletonList("certB"), Arrays.asList("rootR", "certB"), false, empty);
        var candidateBranchC = new AndroidUpdatePolicy.SignerInfo(Collections.singletonList("certC"), Arrays.asList("rootR", "certC"), false, empty);
        var candidateWrongOrder = new AndroidUpdatePolicy.SignerInfo(Collections.singletonList("certB"), Arrays.asList("certB", "certA"), false, empty);
        check(AndroidUpdatePolicy.compareSigners(installedA, candidateForwardB) == match, "v3 forward rotation accepted");
        check(AndroidUpdatePolicy.compareSigners(installedRotatedB, candidateRollbackA) == mismatch, "v3 reverse rollback rejected");
        check(AndroidUpdatePolicy.compareSigners(installedBranchB, candidateBranchC) == mismatch, "v3 common ancestor only rejected");
        check(AndroidUpdatePolicy.compareSigners(installedA, candidateWrongOrder) == mismatch, "v3 wrong history order rejected");

        var candidateMultiExact = new AndroidUpdatePolicy.SignerInfo(Arrays.asList("certB", "certA"), empty, true, empty);
        var candidateMultiAsSingle = new AndroidUpdatePolicy.SignerInfo(Arrays.asList("certA", "certB"), empty, false, empty);
        var candidateMultiPartial = new AndroidUpdatePolicy.SignerInfo(Arrays.asList("certA", "certC"), empty, true, empty);
        check(AndroidUpdatePolicy.compareSigners(installedMulti, candidateMultiExact) == match, "multi signingInfo exact set accepted");
        check(AndroidUpdatePolicy.compareSigners(installedMulti, candidateMultiAsSingle) == mismatch, "multi vs single flag mismatch rejected");
        check(AndroidUpdatePolicy.compareSigners(installedMulti, candidateMultiPartial) == mismatch, "multi signingInfo partial overlap rejected");
    }

    public static void main(String[] args) throws Exception {
        checkSignerCompatibility();
        check(AndroidUpdatePolicy.permissionMessage(false, 500).contains("请允许"), "permission denied");
        check(AndroidUpdatePolicy.permissionMessage(true, 600000) == null, "resume authorized install");
        check(AndroidUpdatePolicy.permissionMessage(true, 600001).contains("已获得"), "late return");
        check(AndroidUpdatePolicy.permissionMessage(true, -1) != null, "clock moved backwards");
        check(AndroidUpdatePolicy.shouldPrompt(14, false, false, -1, 0, 100), "first launch");
        check(!AndroidUpdatePolicy.shouldPrompt(14, false, false, 14, 0, 100), "ignore this version");
        check(AndroidUpdatePolicy.shouldPrompt(15, false, false, 14, 0, 100), "next version");
        check(!AndroidUpdatePolicy.shouldPrompt(14, false, false, -1, 101, 100), "snoozed");
        check(AndroidUpdatePolicy.shouldPrompt(14, false, false, -1, 101, 101), "snooze expires");
        check(!AndroidUpdatePolicy.shouldPrompt(14, false, true, -1, 0, 100), "paused or active");
        check(AndroidUpdatePolicy.shouldPrompt(14, true, true, 14, 101, 100), "mandatory wins");
        check(AndroidUpdatePolicy.eta(100, 50, 0) == null, "no speed");
        check(AndroidUpdatePolicy.eta(100, 100, 2) == null, "finished");
        check("约剩 3 秒".equals(AndroidUpdatePolicy.eta(100, 75, 10)), "round seconds up");
        check("约剩 2 分钟".equals(AndroidUpdatePolicy.eta(610, 0, 10)), "round minutes up");
        check("约剩 1 小时 1 分钟".equals(AndroidUpdatePolicy.eta(3660, 0, 1)), "hour estimate");
        Path work = Path.of(args[1]);
        byte[] target = Files.readAllBytes(work.resolve("target.apk"));
        Object plan = MiniJson.parse(Files.readString(work.resolve("reuse.json")));
        AndroidUpdateDelta delta = AndroidUpdateDelta.parse(plan, target.length);
        check(delta != null && AndroidUpdateDelta.parse(plan, 100) == null, "range bounds");
        var partial = work.resolve("Luma-test.apk.part");
        var segments = delta.seed(work.resolve("base.apk").toFile(), partial.toFile(), target.length, () -> false);
        byte[] assembled = Files.readAllBytes(partial);
        long reused = 0;
        for (long[] row : segments) {
            int offset = (int) (row[0] + row[2]);
            System.arraycopy(target, offset, assembled, offset, (int) row[1] - offset);
            reused += row[2];
        }
        check(reused == 250000 && java.util.Arrays.equals(assembled, target), "byte exact delta");
        try {
            delta.seed(work.resolve("base.apk").toFile(), partial.toFile(), target.length, () -> true);
            throw new AssertionError("cancel ignored");
        } catch (java.util.concurrent.CancellationException expected) { }
        var dir = work.toFile();
        check(!AndroidUpdateFiles.removeInstalled(dir, "../Luma-test.apk", 1, 1), "no traversal");
        check(!AndroidUpdateFiles.removeInstalled(dir, "Luma-test.apk", 2, 1) && Files.exists(partial),
                "pending package protected");
        Files.writeString(work.resolve("Luma-test.apk.part.json"), "{}");
        Files.writeString(work.resolve("Luma-test.apk"), "owned");
        check(AndroidUpdateFiles.removeInstalled(dir, "Luma-test.apk", 2, 2), "installed cleanup");
        check(!Files.exists(partial) && !Files.exists(work.resolve("Luma-test.apk.part.json"))
                && !Files.exists(work.resolve("Luma-test.apk")) && Files.exists(work.resolve("target.apk")),
                "cleanup scope");
        Path fixture = Path.of(args[0]);
        String json = Files.readString(fixture, StandardCharsets.UTF_8);
        AndroidUpdateManifest manifest = AndroidUpdateManifest.parseVerified(json);
        check("0.1.0-beta.2".equals(manifest.version), "version parsed");
        check(manifest.versionCode == 13, "versionCode parsed");
        check(manifest.mirrors.size() == 2, "two mirrors parsed");
        check("r2".equals(manifest.mirrors.get(0).id), "Cloudflare R2 is primary");
        check("github".equals(manifest.mirrors.get(1).id), "GitHub is fallback");
        check(manifest.mirrors.get(0).url.startsWith("https://"), "primary is HTTPS");

        rejects(json.replace("应用内更新提醒", "应用内自动下载"), "tampered release notes rejected");
        rejects(json.replace("\"versionCode\": 13", "\"versionCode\": 14"), "tampered version rejected");
        rejects(json.replace("\"keyId\": \"luma-update-2026-12\"", "\"keyId\": \"other\""), "untrusted key rejected");
        rejects(json.replaceFirst("[{]", "{\"androidReuse\":{},"), "unsigned delta rejected");
        rejects("{}", "empty manifest rejected");
        System.out.println("PASS Android update policy, delta, cleanup and signed manifest checks");
    }
}
