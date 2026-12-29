package app.link.mobile;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;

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

    public static void main(String[] args) throws Exception {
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
