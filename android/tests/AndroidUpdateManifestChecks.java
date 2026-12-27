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
        rejects("{}", "empty manifest rejected");
        System.out.println("PASS Android signed update manifest checks");
    }
}
