package app.link.mobile;

import java.io.File;
import java.util.*;
import java.util.concurrent.*;

/** Regression checks for review fixes: concurrent ComicImage, selection clear/undo, online plan readiness. */
public class ComicReviewChecks {
    public static void main(String[] args) throws Exception {
        int checks = 0;
        // 1. Online catalog plan ready even though pages empty (P0-1)
        ComicPlan.Work w = new ComicPlan.Work();
        w.workId = "w1"; w.title = "在线作品"; w.sourceId = "mangadex";
        w.groups.add(new ComicPlan.Group("lang:zh", "简体中文"));
        List<ComicPlan.Page> empty = new ArrayList<>();
        w.chapters.add(new ComicPlan.Chapter("uuid1", "lang:zh", "第1话", 1, empty, 0, 20));
        w.chapters.add(new ComicPlan.Chapter("uuid2", "lang:zh", "番外（abcd）", 2, empty, 0, 8));
        w.chapters.add(new ComicPlan.Chapter("uuid3", "lang:zh", "外部章节", 3, empty, 1, null));
        File out = new File(System.getProperty("java.io.tmpdir"), "comic-review-" + UUID.randomUUID());
        out.mkdirs();
        try {
            ComicPlan.OutputPlan p = ComicPlan.buildPlan(w, Arrays.asList("lang:zh/uuid1", "lang:zh/uuid2"), "cbz", "chapter", null, "ltr", out, "rename");
            check(p.units.size() == 2 && p.units.get(0).ready && p.units.get(0).pages == 20, "online plan ready with declared pages");
            checks += 2;
            ComicPlan.OutputPlan pBad = ComicPlan.buildPlan(w, Arrays.asList("lang:zh/uuid3"), "cbz", "chapter", null, "ltr", out, "rename");
            check(!pBad.units.get(0).ready, "external chapter blocked");
            checks++;

            // 2. ComicSelection.clear undo (P1-6)
            ComicSelection sel = new ComicSelection();
            sel.refreshCatalog(w.chapters, w.groups);
            sel.setChecked("lang:zh/uuid1", true);
            sel.clear();
            check(sel.summary(Collections.singletonList("lang:zh/uuid1")).selectedCount == 0, "clear gives zero");
            check(sel.undo() && sel.summary(Collections.singletonList("lang:zh/uuid1")).selectedCount == 1, "undo after clear restores");
            checks += 2;

            // 3. Concurrent ComicImage.inspect on different size PNGs (P1-6 static state race)
            int threads = 4, iters = 60;
            ExecutorService pool = Executors.newFixedThreadPool(threads);
            List<Future<Boolean>> futs = new ArrayList<>();
            for (int t = 0; t < threads; t++) {
                final int seed = t + 1;
                futs.add(pool.submit(() -> {
                    File dir = new File(out, "t" + seed); dir.mkdirs();
                    for (int i = 1; i <= iters; i++) {
                        int wpx = 20 + seed * 7, hpx = 30 + seed * 11;
                        File f = new File(dir, i + ".png");
                        java.nio.file.Files.write(f.toPath(), makePng(wpx, hpx));
                        ComicImage.Info info = ComicImage.inspect(f, 50_000_000L);
                        if (info.width != wpx || info.height != hpx) return false;
                    }
                    return true;
                }));
            }
            for (Future<Boolean> f : futs) { check(f.get(30, TimeUnit.SECONDS), "concurrent PNG inspect"); checks++; }
            pool.shutdownNow();
        } finally {
            deleteRec(out);
        }
        System.out.println("PASS ComicReviewChecks " + checks + " checks");
    }

    static void check(boolean ok, String msg) { if (!ok) throw new AssertionError(msg); }

    static byte[] makePng(int w, int h) throws Exception {
        java.io.ByteArrayOutputStream raw = new java.io.ByteArrayOutputStream();
        for (int y = 0; y < h; y++) { raw.write(0); for (int x = 0; x < w; x++) raw.write(new byte[]{10, 20, 30}); }
        java.util.zip.Deflater def = new java.util.zip.Deflater(6);
        def.setInput(raw.toByteArray()); def.finish();
        byte[] tmp = new byte[h * w * 5 + 1024];
        int n = def.deflate(tmp); def.end();
        byte[] comp = Arrays.copyOf(tmp, n);
        java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
        out.write(new byte[]{(byte)137,'P','N','G',13,10,26,10});
        chunk(out, "IHDR", be(w), be(h), new byte[]{8,2,0,0,0});
        chunk(out, "IDAT", comp);
        chunk(out, "IEND", new byte[0]);
        return out.toByteArray();
    }
    static byte[] be(int v) { return new byte[]{(byte)(v>>24),(byte)(v>>16),(byte)(v>>8),(byte)v}; }
    static void chunk(java.io.ByteArrayOutputStream out, String t, byte[]... parts) throws Exception {
        int len = 0; for (byte[] p : parts) len += p.length;
        out.write(be(len));
        byte[] tb = t.getBytes(java.nio.charset.StandardCharsets.US_ASCII);
        java.util.zip.CRC32 c = new java.util.zip.CRC32(); c.update(tb); out.write(tb);
        for (byte[] p : parts) { c.update(p); out.write(p); }
        out.write(be((int) c.getValue()));
    }
    static void deleteRec(File f) {
        if (f.isDirectory()) for (File c : f.listFiles() == null ? new File[0] : f.listFiles()) deleteRec(c);
        f.delete();
    }
}
