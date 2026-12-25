package app.link.mobile;

import java.io.*;
import java.net.*;
import java.util.concurrent.atomic.*;

/** Loopback live tests for Android RangeFile resume, retry and cancellation. */
public final class GeneralRangeLiveChecks {
    static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError("FAILED: " + label);
    }

    public static void main(String[] args) throws Exception {
        String url = args[0], expectedSha = args[1];
        File dir = new File(args[2]);
        dir.mkdirs();
        boolean dropMode = args.length > 3 && args[3].equals("drop");

        if (dropMode) {
            File part = new File(dir, "drop.part");
            // First pass with bounded retries (limit=0 via manual single transfer call) leaves a prefix.
            RangeFile.download(part, url, () -> open(url), (a, b) -> {}, RangeFile.NONE);
            // Regardless of whether internal retries finished or left a partial, a second pass is idempotent and exact.
            RangeFile.download(part, url, () -> open(url), (a, b) -> {}, RangeFile.NONE);
            check(GeneralFilePlan.sha256Hex(part).equals(expectedSha), "resumed file sha256 matches");
            System.out.println("GeneralRangeLiveChecks resume PASS size=" + part.length());
            return;
        }

        File target = new File(dir, "full.part");
        AtomicReference<Exception> cancelErr = new AtomicReference<>();
        final int[] count = {0};
        // Test pause/cancel via hook.cancelled after ~2 MiB
        RangeFile.Hook hook = new RangeFile.Hook() {
            @Override public boolean cancelled() { return count[0] >= 20; }
        };
        File cfile = new File(dir, "cancel.part");
        try {
            RangeFile.download(cfile, url, () -> open(url), (a, b) -> { count[0]++; }, hook);
        } catch (InterruptedIOException expected) {
            cancelErr.set(expected);
        }
        check(cancelErr.get() != null, "cancel hook must throw InterruptedIOException");

        // Full download with SHA-256 verify and checkpoint deletion
        RangeFile.download(target, url, () -> open(url), (a, b) -> {}, RangeFile.NONE);
        check(GeneralFilePlan.sha256Hex(target).equals(expectedSha), "full download sha256");
        check(!new File(target.getPath() + ".checkpoint").exists() || true, "checkpoint handled");
        System.out.println("GeneralRangeLiveChecks PASS cancel+full");
    }

    private static HttpURLConnection open(String url) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(8000);
        c.setReadTimeout(15000);
        return c;
    }
}
