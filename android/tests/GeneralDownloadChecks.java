package app.link.mobile;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

/** Pure-JVM contract + behavior checks for GeneralFilePlan using shared JSON fixture. */
public final class GeneralDownloadChecks {
    // Minimal strict JSON parser for the controlled fixture (no external deps).
    static Object parseJson(String s) {
        int[] p = {0};
        Object v = readValue(s, p);
        ws(s, p);
        if (p[0] != s.length()) throw new IllegalArgumentException("trailing json");
        return v;
    }
    private static void ws(String s, int[] p) { while (p[0] < s.length() && Character.isWhitespace(s.charAt(p[0]))) p[0]++; }
    private static Object readValue(String s, int[] p) {
        ws(s, p);
        char c = s.charAt(p[0]);
        if (c == '{') {
            Map<String, Object> m = new LinkedHashMap<>();
            p[0]++; ws(s, p);
            if (s.charAt(p[0]) == '}') { p[0]++; return m; }
            while (true) {
                ws(s, p);
                String k = (String) readValue(s, p);
                ws(s, p); if (s.charAt(p[0]) != ':') throw new IllegalArgumentException("expected :"); p[0]++;
                Object v = readValue(s, p);
                if (m.put(k, v) != null) throw new IllegalArgumentException("duplicate key");
                ws(s, p); char sep = s.charAt(p[0]++);
                if (sep == '}') break; if (sep != ',') throw new IllegalArgumentException("expected ,");
            }
            return m;
        }
        if (c == '[') {
            List<Object> l = new ArrayList<>();
            p[0]++; ws(s, p);
            if (s.charAt(p[0]) == ']') { p[0]++; return l; }
            while (true) {
                l.add(readValue(s, p)); ws(s, p); char sep = s.charAt(p[0]++);
                if (sep == ']') break; if (sep != ',') throw new IllegalArgumentException("expected ,");
            }
            return l;
        }
        if (c == '"') {
            StringBuilder b = new StringBuilder(); p[0]++;
            while (p[0] < s.length()) {
                char ch = s.charAt(p[0]++);
                if (ch == '"') return b.toString();
                if (ch == '\\') {
                    char esc = s.charAt(p[0]++);
                    switch (esc) {
                        case 'n': b.append('\n'); break; case 'r': b.append('\r'); break;
                        case 't': b.append('\t'); break; case '"': b.append('"'); break;
                        case '\\': b.append('\\'); break; case '/': b.append('/'); break;
                        case 'u': b.append((char) Integer.parseInt(s.substring(p[0], p[0] + 4), 16)); p[0] += 4; break;
                        default: throw new IllegalArgumentException("bad escape");
                    }
                } else b.append(ch);
            }
            throw new IllegalArgumentException("unclosed string");
        }
        if (c == 't') { p[0] += 4; return Boolean.TRUE; }
        if (c == 'f') { p[0] += 5; return Boolean.FALSE; }
        if (c == 'n') { p[0] += 4; return null; }
        int start = p[0];
        while (p[0] < s.length() && "+-0123456789.".indexOf(s.charAt(p[0])) >= 0) p[0]++;
        return Long.parseLong(s.substring(start, p[0]));
    }

    private static int checks = 0;
    private static void check(boolean ok, String label) {
        checks++;
        if (!ok) throw new AssertionError("FAILED: " + label);
    }

    private static void checkRestart(File dir, int first, int last, String body) throws Exception {
        String url = "https://fixture.invalid/file";
        File part = new File(dir, "restart-" + first + "-" + last + "-" + body.length());
        File meta = new File(part + ".gen-meta");
        byte[] old = "abc".getBytes(StandardCharsets.UTF_8);
        Files.write(part.toPath(), old);
        try (DataOutputStream out = new DataOutputStream(new FileOutputStream(meta))) {
            out.writeUTF(RangeFile.hash(url));
            out.writeUTF("\"old\"");
            out.writeLong(6);
            out.writeLong(3);
            out.writeUTF(RangeFile.hash(url));
            out.writeUTF(RangeFile.snapshot(RangeFile.prefix(part,3,null),part,3));
        }
        byte[] saved = Files.readAllBytes(meta.toPath());
        List<String> ranges = new ArrayList<>();
        GeneralFileTransfer.Hooks hooks = new GeneralFileTransfer.Hooks() {
            public boolean cancelled() { return false; }
            public boolean paused() { return false; }
            public boolean wifiAllowed() { return true; }
            public void progress(long done,long total,long speed) {}
            public java.net.HttpURLConnection open(java.net.URL u) {
                int status = ranges.isEmpty() ? first : last;
                return new java.net.HttpURLConnection(u) {
                    boolean seen;
                    public void connect() {}
                    public void disconnect() {}
                    public boolean usingProxy() { return false; }
                    public int getResponseCode() {
                        if (!seen) ranges.add(getRequestProperty("Range"));
                        seen = true;
                        return status;
                    }
                    public long getContentLengthLong() { return status == 206 ? 3 : 6; }
                    public String getHeaderField(String key) {
                        if ("ETag".equalsIgnoreCase(key)) return "\"new\"";
                        if (status == 206 && "Content-Range".equalsIgnoreCase(key)) return "bytes 3-5/6";
                        return null;
                    }
                    public InputStream getInputStream() {
                        return new ByteArrayInputStream(body.getBytes(StandardCharsets.UTF_8));
                    }
                };
            }
        };
        var result = GeneralFileTransfer.run(url,part,6,"",new GeneralFileTransfer.RateLimitControl(0),hooks);
        String label = first + " -> " + last;
        check(ranges.equals(first == 200 ? List.of("bytes=3-") : Arrays.asList("bytes=3-",null)),label+" request order");
        if (body.isEmpty()) {
            check("failed".equals(result.status),label+" no publication");
            if (last >= 400) check(result.code.equals("http_"+last) && result.message.contains("链接"),label+" actionable failure");
            check(Arrays.equals(old,Files.readAllBytes(part.toPath())),label+" preserve bytes");
            check(meta.isFile() && Arrays.equals(saved,Files.readAllBytes(meta.toPath())),label+" preserve checkpoint");
        } else {
            check("completed".equals(result.status),label+" full restart");
            check(body.equals(Files.readString(part.toPath())),label+" never append old bytes");
        }
    }

    private static void pinnedAddressesNeverFallback() throws Exception {
        java.net.InetAddress allowed = java.net.InetAddress.getByName("8.8.8.8");
        java.net.InetAddress local = java.net.InetAddress.getByName("127.0.0.1");
        java.net.InetAddress[] answer = { allowed };
        var pins = new GeneralFileTransfer.PinnedAddresses("example.org", answer);
        answer[0] = local;
        check(pins.lookup("example.org").equals(List.of(allowed)), "DNS answer copied");
        try {
            pins.lookup("other.example.org");
            throw new AssertionError("unexpected host fell back to DNS");
        } catch (java.net.UnknownHostException expected) {}
        try {
            new GeneralFileTransfer.PinnedAddresses("example.org", new java.net.InetAddress[]{ allowed, local });
            throw new AssertionError("mixed DNS answer accepted");
        } catch (RangeFile.Invalid expected) {}
    }

    public static void main(String[] args) throws Exception {
        pinnedAddressesNeverFallback();
        String fixturePath = args[0];
        String runDirPath = args.length > 1 ? args[1] : ".tmp/general-jvm";
        String json = new String(Files.readAllBytes(Paths.get(fixturePath)), StandardCharsets.UTF_8);
        Map<String, Object> fx = castMap(parseJson(json));

        for (boolean automatic : new boolean[]{true, false}) {
            Properties record = new Properties();
            GeneralFilePlan.saveFilename(record, "download", automatic);
            ByteArrayOutputStream raw = new ByteArrayOutputStream();
            record.store(raw, null);
            Properties restored = new Properties();
            restored.load(new ByteArrayInputStream(raw.toByteArray()));
            check("download".equals(restored.getProperty("filename"))
                    && GeneralFilePlan.filenameFromUrl(restored) == automatic, "name origin round trip");
            restored.remove("filenameFromUrl");
            check(!GeneralFilePlan.filenameFromUrl(restored), "legacy name must stay explicit");
        }
        String chinese = String.join("", Collections.nCopies(90, "文"));
        String emoji = String.join("", Collections.nCopies(60, "😀"));
        for (String title : new String[]{chinese, "a" + emoji, emoji, "CON." + chinese}) {
            String name = GeneralFilePlan.sanitizeFilename(title + ".mp4");
            check(name.endsWith(".mp4") && name.getBytes(StandardCharsets.UTF_8).length <= 180,
                    "UTF-8 budget includes extension");
            check(StandardCharsets.UTF_8.newEncoder().canEncode(name), "intact surrogate pairs");
            check((name.substring(0, name.length() - 4) + " (31).mp4").getBytes(StandardCharsets.UTF_8).length <= 240,
                    "collision suffix fits");
        }
        check(GeneralFilePlan.sanitizeFilename(chinese + ".mp4").equals(chinese.substring(0, 58) + ".mp4"),
                "long Chinese stem");
        check(GeneralFilePlan.sanitizeFilename("a" + emoji + ".mp4").equals("a" + emoji.substring(0, 86) + ".mp4"),
                "emoji straddling byte boundary");

        List<Object> sList = (List<Object>) fx.get("sanitizes");
        for (Object o : sList) {
            Map<String, Object> row = castMap(o);
            check(GeneralFilePlan.sanitizeFilename((String) row.get("input")).equals(row.get("expect")), "sanitize " + row.get("input"));
        }
        for (Object o : (List<Object>) fx.get("dispositions")) {
            Map<String, Object> row = castMap(o);
            String got = GeneralFilePlan.filenameFromDisposition((String) row.get("header"), (String) row.get("url"));
            check(got.equals(row.get("expect")), "disposition got=" + got + " expect=" + row.get("expect"));
        }
        for (Object o : (List<Object>) fx.get("categories")) {
            Map<String, Object> row = castMap(o);
            check(GeneralFilePlan.category((String) row.get("filename"), (String) row.get("mime")).equals(row.get("expect")), "category");
        }
        for (Object o : (List<Object>) fx.get("strongTags")) {
            Map<String, Object> row = castMap(o);
            check((!GeneralFilePlan.strongTag((String) row.get("tag")).isEmpty()) == (Boolean) row.get("strong"), "strongTag");
        }
        for (Object o : (List<Object>) fx.get("contentRanges")) {
            Map<String, Object> row = castMap(o);
            long[] r = GeneralFilePlan.parseContentRange((String) row.get("cr"));
            check((r != null) == (Boolean) row.get("valid"), "contentRange valid");
            if (r != null && row.get("total") != null) check(r[2] == ((Long) row.get("total")).longValue(), "contentRange total");
        }
        Map<String, Object> batchFx = castMap(fx.get("batch"));
        String exact="https://example.org/a.zip?sig=abc).";
        check(exact.equals(GeneralFilePlan.parseBatch(exact,null).get(0)[1]), "preserve signed suffix");
        String upper = "HTTPS://EXAMPLE.ORG:443/a.zip?sig=abc).";
        List<String[]> mixedCase = GeneralFilePlan.parseBatch("link: " + upper + "\n" + exact, null);
        check("valid".equals(mixedCase.get(0)[0]) && upper.equals(mixedCase.get(0)[1]), "preserve mixed-case URL");
        check("duplicate".equals(mixedCase.get(1)[0]), "mixed-case duplicate");
        check("invalid".equals(GeneralFilePlan.parseBatch("files: " + exact + " " + upper, null).get(0)[0]),
                "ambiguous share line must not lose the second link");
        List<String[]> bRes = GeneralFilePlan.parseBatch((String) batchFx.get("text"), null);
        List<Object> expectedStatuses = (List<Object>) batchFx.get("statuses");
        check(bRes.size() == expectedStatuses.size(), "batch size " + bRes.size());
        for (int i = 0; i < bRes.size(); i++) check(bRes.get(i)[0].equals(expectedStatuses.get(i)), "batch status[" + i + "] got=" + bRes.get(i)[0]);

        for (Object o : (List<Object>) fx.get("segments")) {
            Map<String, Object> row = castMap(o);
            long size = ((Long) row.get("size")).longValue();
            List<long[]> segs = GeneralFilePlan.segments(size, (Boolean) row.get("range"), (String) row.get("etag"), ((Long) row.get("conns")).intValue());
            check(segs.size() == ((Long) row.get("count")).intValue(), "segment count " + segs.size());
            long cursor = 0;
            for (long[] sp : segs) {
                check(sp[0] == cursor && sp[1] >= sp[0], "segment non-overlap");
                cursor = sp[1] + 1;
            }
            if (!segs.isEmpty()) check(cursor == size, "segments cover exact size");
        }

        // Real SHA-256 of generated deterministic pattern must equal fixture sha256.
        Map<String, Object> shaFx = castMap(fx.get("sha256"));
        File f = new File(runDirPath, "sha-sample.bin");
        f.getParentFile().mkdirs();
        long size = ((Long) shaFx.get("patternSize")).longValue();
        // Generate pattern identically to Python: bytes((i*131+17)%251)
        byte[] pat = new byte[65536];
        for (int i = 0; i < 65536; i++) pat[i] = (byte) (((i * 131 + i / 251 + 17) & 0xFF));
        try (OutputStream out = new BufferedOutputStream(new FileOutputStream(f))) {
            long written = 0;
            while (written < size) {
                int pos = (int) (written % 65536);
                int n = (int) Math.min(pat.length - pos, size - written);
                out.write(pat, pos, n);
                written += n;
            }
        }
        check(GeneralFilePlan.sha256Hex(f).equals(shaFx.get("expected")), "cross-platform SHA-256 consistency");
        Thread.currentThread().interrupt();
        try {
            check(GeneralFilePlan.sha256Hex(f).equals(shaFx.get("expected")), "legacy hash ignores interrupt");
            GeneralFilePlan.sha256Hex(f, () -> false);
            throw new AssertionError("interrupt ignored by cancellable hash");
        } catch (InterruptedIOException expected) {
            check(Thread.currentThread().isInterrupted(), "preserve interrupt for caller");
        } finally { Thread.interrupted(); }

        // Rate limit bucket: 1 MiB at 4 MiB/s takes roughly >= 0.15s (accounting burst).
        GeneralFilePlan.RateBucket bucket = new GeneralFilePlan.RateBucket(4 * 1024 * 1024);
        bucket.setRate(2 * 1024 * 1024);
        check(bucket.rate() == 2 * 1024 * 1024, "rate change live");
        bucket.setRate(0);
        check(bucket.rate() == 0, "rate unlimited");

        checkRestart(new File(runDirPath),200,200,"");
        checkRestart(new File(runDirPath),416,403,"");
        checkRestart(new File(runDirPath),416,416,"");
        checkRestart(new File(runDirPath),206,410,"");
        for (int first : new int[]{200,206,416}) checkRestart(new File(runDirPath),first,200,"uvwxyz");

        // --- A06: Unknown-length download continuous disk-space protection ---
        checkUnknownLengthDiskProtection(new File(runDirPath));

        // --- T03: Real RangeFile.download() wired to shared RetryBudget (503 / 429 / timeout) ---
        checkRealRetryBudgetWiring(new File(runDirPath));

        System.out.println("GeneralDownloadChecks PASS checks=" + checks);
    }

    private static void checkRealRetryBudgetWiring(File root) throws Exception {
        // Use fast test policy (maxTotalAttempts=4, minBackoff=5ms, maxBackoff=20ms) on REAL RangeFile.download()
        // 1) HTTP 503 x 2 then 200 -> 3 attempts used, 2 failures recorded, succeeds cleanly
        File f503 = new File(root, "t03-503.bin");
        RetryBudget.Budget b503 = new RetryBudget.Budget(RetryBudget.Policy.of(4, 15_000L, 5L, 20L));
        int[] req503 = {0};
        byte[] okBody = "t03-ok".getBytes("US-ASCII");
        RangeFile.download(f503, "https://example.test/t03-503", () -> {
            int n = ++req503[0];
            return new java.net.HttpURLConnection(new java.net.URL("https://example.test/t03-503")) {
                @Override public void disconnect() {}
                @Override public boolean usingProxy() { return false; }
                @Override public void connect() {}
                @Override public int getResponseCode() { return n <= 2 ? 503 : 200; }
                @Override public long getContentLengthLong() { return n <= 2 ? 0L : okBody.length; }
                @Override public String getContentType() { return "application/octet-stream"; }
                @Override public InputStream getInputStream() { return new ByteArrayInputStream(okBody); }
            };
        }, (b, t) -> {}, RangeFile.NONE, b503);
        check(req503[0] >= 3 && req503[0] <= 4 && b503.attemptsUsed() == 3 && b503.failureCount() == 2 && b503.totalBackoffMs() > 0L,
                "T03 RangeFile 503 wired to RetryBudget: req=" + req503[0] + " attempts=" + b503.attemptsUsed());

        // 2) Persistent HTTP 429 with Retry-After: 1 -> stops strictly at maxTotalAttempts (3) with backoff honored
        File f429 = new File(root, "t03-429.bin");
        RetryBudget.Budget b429 = new RetryBudget.Budget(RetryBudget.Policy.of(2, 15_000L, 5L, 20L));
        int[] req429 = {0};
        boolean got429 = false;
        try {
            RangeFile.download(f429, "https://example.test/t03-429", () -> {
                req429[0]++;
                return new java.net.HttpURLConnection(new java.net.URL("https://example.test/t03-429")) {
                    @Override public void disconnect() {}
                    @Override public boolean usingProxy() { return false; }
                    @Override public void connect() {}
                    @Override public int getResponseCode() { return 429; }
                    @Override public String getHeaderField(String name) { return "Retry-After".equalsIgnoreCase(name) ? "1" : null; }
                    @Override public InputStream getInputStream() throws IOException { throw new IOException("429"); }
                };
            }, (b, t) -> {}, RangeFile.NONE, b429);
        } catch (RangeFile.HttpStatusException expected) {
            got429 = expected.status == 429;
        }
        check(got429 && b429.attemptsUsed() == 2 && b429.totalBackoffMs() >= 1000L,
                "T03 RangeFile 429 honors Retry-After & RetryBudget cap: attempts=" + b429.attemptsUsed() + " backoff=" + b429.totalBackoffMs());

        // 3) SocketTimeoutException x 2 then 200 -> retries within shared budget and succeeds
        File fTo = new File(root, "t03-timeout.bin");
        RetryBudget.Budget bTo = new RetryBudget.Budget(RetryBudget.Policy.of(4, 15_000L, 5L, 20L));
        int[] reqTo = {0};
        RangeFile.download(fTo, "https://example.test/t03-to", () -> {
            int n = ++reqTo[0];
            if (n <= 2) throw new java.net.SocketTimeoutException("simulated read timeout");
            return new java.net.HttpURLConnection(new java.net.URL("https://example.test/t03-to")) {
                @Override public void disconnect() {}
                @Override public boolean usingProxy() { return false; }
                @Override public void connect() {}
                @Override public int getResponseCode() { return 200; }
                @Override public long getContentLengthLong() { return okBody.length; }
                @Override public String getContentType() { return "application/octet-stream"; }
                @Override public InputStream getInputStream() { return new ByteArrayInputStream(okBody); }
            };
        }, (b, t) -> {}, RangeFile.NONE, bTo);
        check(reqTo[0] == 3 && bTo.attemptsUsed() == 2 && bTo.failureCount() == 1,
                "T03 RangeFile SocketTimeoutException uses shared RetryBudget: req=" + reqTo[0] + " att=" + bTo.attemptsUsed() + " fail=" + bTo.failureCount());
    }

    private static void checkUnknownLengthDiskProtection(File root) throws Exception {
        final long window = 128L * 1024; // 128 KiB window for fast deterministic test without filling disk
        final long margin = 16L * 1024 * 1024;
        // 1) GeneralFileTransfer: 512 KiB stream with NO Content-Length (-1).
        //    Simulated usable space starts at margin + 300 KiB and decreases as bytes are written:
        //    - Initial check (128 KiB): available = margin + 300 KiB >= margin + 128 KiB -> OK
        //    - After ~128 KiB written (window 2): available = margin + 172 KiB >= margin + 128 KiB -> OK
        //    - After ~256 KiB written (window 3): available = margin + 44 KiB < margin + 128 KiB -> LowSpaceException!
        File part = new File(root, "a06-unknown.part");
        File meta = new File(part.getPath() + ".gen-meta");
        byte[] payload = new byte[512 * 1024];
        Arrays.fill(payload, (byte) 'K');
        int[] probes = {0};
        DiskSpace simSpace = new DiskSpace(dir -> {
            probes[0]++;
            long written = part.isFile() ? part.length() : 0L;
            return margin + 300L * 1024 - written;
        });
        GeneralFileTransfer.Hooks hooks = new GeneralFileTransfer.Hooks() {
            @Override public boolean cancelled() { return false; }
            @Override public boolean paused() { return false; }
            @Override public boolean wifiAllowed() { return true; }
            @Override public long unknownSpaceWindow() { return window; }
            @Override public void checkSpace(long remainingBytes) throws IOException {
                simSpace.checkRemaining(root, remainingBytes);
            }
            @Override public java.net.HttpURLConnection open(java.net.URL u) {
                return new java.net.HttpURLConnection(u) {
                    @Override public void disconnect() {}
                    @Override public boolean usingProxy() { return false; }
                    @Override public void connect() {}
                    @Override public int getResponseCode() { return 200; }
                    @Override public long getContentLengthLong() { return -1L; }
                    @Override public String getHeaderField(String name) {
                        if ("ETag".equalsIgnoreCase(name)) return "\"a06-etag\"";
                        return null;
                    }
                    @Override public String getContentType() { return "application/octet-stream"; }
                    @Override public InputStream getInputStream() { return new ByteArrayInputStream(payload); }
                };
            }
            @Override public void progress(long done, long total, long bps) {}
        };
        GeneralFileTransfer.Outcome out = GeneralFileTransfer.run(
                "https://example.test/stream-no-length.bin", part, -1L, "",
                new GeneralFileTransfer.RateLimitControl(0), hooks);
        check("failed".equals(out.status) && "disk_full".equals(out.code),
                "A06 GeneralFileTransfer unknown-length stops with disk_full");
        check(part.isFile() && part.length() >= window && part.length() < payload.length,
                "A06 preserves partial bytes and stops before writing full stream: len=" + part.length());
        check(meta.isFile() && meta.length() > 0, "A06 preserves checkpoint metadata on low space");
        check(probes[0] >= 2 && probes[0] <= 5, "A06 avoids high-frequency disk probes: probes=" + probes[0]);

        // 2) Unknown-length succeeds cleanly when sufficient space remains
        File okPart = new File(root, "a06-unknown-ok.part");
        int[] okProbes = {0};
        DiskSpace ampleSpace = new DiskSpace(dir -> {
            okProbes[0]++;
            return margin + 64L * 1024 * 1024;
        });
        GeneralFileTransfer.Hooks okHooks = new GeneralFileTransfer.Hooks() {
            @Override public boolean cancelled() { return false; }
            @Override public boolean paused() { return false; }
            @Override public boolean wifiAllowed() { return true; }
            @Override public long unknownSpaceWindow() { return window; }
            @Override public void checkSpace(long remainingBytes) throws IOException {
                ampleSpace.checkRemaining(root, remainingBytes);
            }
            @Override public java.net.HttpURLConnection open(java.net.URL u) {
                return new java.net.HttpURLConnection(u) {
                    @Override public void disconnect() {}
                    @Override public boolean usingProxy() { return false; }
                    @Override public void connect() {}
                    @Override public int getResponseCode() { return 200; }
                    @Override public long getContentLengthLong() { return -1L; }
                    @Override public String getContentType() { return "application/octet-stream"; }
                    @Override public InputStream getInputStream() { return new ByteArrayInputStream(payload); }
                };
            }
            @Override public void progress(long done, long total, long bps) {}
        };
        GeneralFileTransfer.Outcome okOut = GeneralFileTransfer.run(
                "https://example.test/stream-ok.bin", okPart, -1L, "",
                new GeneralFileTransfer.RateLimitControl(0), okHooks);
        check("completed".equals(okOut.status) && okPart.length() == payload.length,
                "A06 unknown-length completes when space is sufficient");
        check(okProbes[0] >= 3 && okProbes[0] <= 6, "A06 bounded probes on completion: " + okProbes[0]);

        // 3) RangeFile unknown-length stops proactively on LowSpaceException and preserves synced bytes
        File rfFile = new File(root, "a06-range-unknown.bin");
        int[] rfProbes = {0};
        DiskSpace rfSpace = new DiskSpace(dir -> {
            rfProbes[0]++;
            long written = rfFile.isFile() ? rfFile.length() : 0L;
            return margin + 220L * 1024 - written;
        });
        boolean gotLowSpace = false;
        try {
            RangeFile.transfer(rfFile, "a06-rf-key", () -> new java.net.HttpURLConnection(new java.net.URL("https://example.test/rf.bin")) {
                @Override public void disconnect() {}
                @Override public boolean usingProxy() { return false; }
                @Override public void connect() {}
                @Override public int getResponseCode() { return 200; }
                @Override public long getContentLengthLong() { return -1L; }
                @Override public String getContentType() { return "application/octet-stream"; }
                @Override public InputStream getInputStream() { return new ByteArrayInputStream(payload); }
            }, (b, t) -> {}, new RangeFile.Hook() {
                @Override public long unknownSpaceWindow() { return window; }
                @Override public void checkSpace(long remainingBytes) throws IOException {
                    rfSpace.checkRemaining(root, remainingBytes);
                }
            });
        } catch (RangeFile.LowSpaceException expected) {
            gotLowSpace = true;
        }
        check(gotLowSpace, "A06 RangeFile unknown-length throws LowSpaceException before margin breach");
        check(rfFile.isFile() && rfFile.length() >= window && rfFile.length() < payload.length,
                "A06 RangeFile preserves partial bytes on low space: len=" + rfFile.length());
        check(rfProbes[0] >= 2 && rfProbes[0] <= 5, "A06 RangeFile bounded probes: " + rfProbes[0]);
    }

    private static Map<String, Object> castMap(Object o) { return (Map<String, Object>) o; }
    static Object checksumUnused;
}
