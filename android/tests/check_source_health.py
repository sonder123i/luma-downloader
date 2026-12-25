"""Pure-JVM contract check for SourceHealth.java against source-health-v1.json (v0.4 H05)."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "android" / "src" / "app" / "link" / "mobile" / "SourceHealth.java"
FIXTURE = ROOT / "tests" / "fixtures" / "contracts" / "source-health-v1.json"

HARNESS = r"""
import app.link.mobile.SourceHealth;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public class SourceHealthChecks {
    private static int checks = 0;
    private static void eq(Object expected, Object actual, String label) {
        checks++;
        if (expected == null ? actual != null : !expected.equals(actual)) {
            throw new AssertionError(label + ": expected=" + expected + " actual=" + actual);
        }
    }
    private static void ok(boolean cond, String label) {
        checks++;
        if (!cond) throw new AssertionError(label);
    }

    public static void main(String[] args) throws Exception {
        String raw = Files.readString(Path.of(args[0]), StandardCharsets.UTF_8);
        Pattern pat = Pattern.compile(
            "\\{\"inputCode\":\\s*\"([^\"]+)\",\\s*\"expectedNormalized\":\\s*\"([^\"]+)\",\\s*"
            + "\"expectedState\":\\s*\"([^\"]+)\",\\s*\"expectedRetryable\":\\s*(true|false)\\}"
        );
        Matcher m = pat.matcher(raw);
        int matched = 0;
        while (m.find()) {
            matched++;
            String inCode = m.group(1), expNorm = m.group(2), expState = m.group(3);
            boolean expRetry = Boolean.parseBoolean(m.group(4));
            SourceHealth.Recovery rec = SourceHealth.recoveryForError(inCode);
            eq(expNorm, rec.code, "norm:" + inCode);
            eq(expState, rec.healthState, "state:" + inCode);
            eq(expRetry, rec.retryable, "retry:" + inCode);
        }
        ok(matched >= 20, "expected >=20 fixture cases, got " + matched);

        final double[] now = {100.0};
        SourceHealth.Tracker tr = new SourceHealth.Tracker(() -> now[0]);
        eq(SourceHealth.UNKNOWN, tr.snapshot("mangadex").state, "initial unknown");
        SourceHealth.Snapshot s1 = tr.recordFailure("mangadex", "http_429", 15.0);
        eq(SourceHealth.RATE_LIMITED, s1.state, "429 state");
        eq(15.0, s1.cooldownRemainingSec, "429 retry-after");
        now[0] = 116.0;
        eq(SourceHealth.DEGRADED, tr.snapshot("mangadex").state, "expired cooldown -> degraded");
        // Neutral error must not increment failure counters.
        SourceHealth.Snapshot s2 = tr.recordFailure("mangadex", "cancelled", null);
        eq(1, s2.failCount, "cancelled keeps failCount");
        // Disabled overrides display without erasing counters.
        tr.setDisabled("mangadex", true);
        eq(SourceHealth.DISABLED, tr.snapshot("mangadex").state, "disabled state");
        tr.setDisabled("mangadex", false);
        tr.recordSuccess("mangadex");
        SourceHealth.Snapshot s3 = tr.snapshot("mangadex");
        eq(SourceHealth.HEALTHY, s3.state, "success recovers");
        eq(0, s3.consecutiveFailures, "success resets streak");
        eq(0.0, s3.cooldownRemainingSec, "success clears cooldown");
        // Negative / NaN retryAfter must fall back to exponential backoff (10s).
        SourceHealth.Snapshot sNeg = tr.recordFailure("neg_src", "http_429", -5.0);
        eq(10.0, sNeg.cooldownRemainingSec, "negative retryAfter uses backoff");
        SourceHealth.Snapshot sNan = tr.recordFailure("nan_src", "http_429", Double.NaN);
        eq(10.0, sNan.cooldownRemainingSec, "NaN retryAfter uses backoff");
        // Disabling then re-enabling must preserve underlying fault state.
        tr.setDisabled("nan_src", true);
        eq(SourceHealth.DISABLED, tr.snapshot("nan_src").state, "disabled hides fault");
        tr.setDisabled("nan_src", false);
        eq(SourceHealth.RATE_LIMITED, tr.snapshot("nan_src").state, "re-enable keeps prior rate_limited");
        // Unsafe sourceId must be sanitized to unknown.
        eq("unknown", tr.snapshot("https://evil.com?token=abc").sourceId, "sanitize sourceId");
        // 403 backoff and manual reset
        SourceHealth.Snapshot s4 = tr.recordFailure("other", "http_403", null);
        ok(s4.cooldownRemainingSec >= 30.0, "403 cooldown");
        tr.resetCooldown("other");
        eq(0.0, tr.cooldownRemaining("other"), "manual cooldown reset");
        System.out.println("PASS SourceHealthChecks " + checks + " checks (" + matched + " fixture cases)");
    }
}
"""


def main() -> int:
    javac = shutil.which("javac")
    java = shutil.which("java")
    if not javac or not java:
        print("BLOCKED: javac/java not found")
        return 2
    with tempfile.TemporaryDirectory(prefix="luma-source-health-") as tmp:
        td = Path(tmp)
        harness_file = td / "SourceHealthChecks.java"
        harness_file.write_text(HARNESS, encoding="utf-8")
        out_dir = td / "classes"
        out_dir.mkdir()
        subprocess.run(
            [javac, "-J-Xmx256m", "-encoding", "UTF-8", "-d", str(out_dir), str(SRC), str(harness_file)],
            check=True, timeout=60,
        )
        res = subprocess.run(
            [java, "-Xmx256m", "-cp", str(out_dir), "SourceHealthChecks", str(FIXTURE)],
            check=True, timeout=60, text=True, capture_output=True,
        )
        print(res.stdout.strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
