package app.link.mobile;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

public class ComicLocalChecks {
    static int checks = 0;
    static void check(boolean ok, String msg) {
        checks++;
        if (!ok) throw new AssertionError(msg);
    }

    public static void main(String[] args) throws Exception {
        String mode = args.length > 0 ? args[0] : "selftest";
        File work = new File(args[1]);
        if ("cross".equals(mode)) {
            crossRun(work);
            return;
        }
        selftest(work);
        pngDepthAndInflaterChecks();
        jpegChecks();
        System.out.println("PASS ComicLocalChecks " + checks + " checks");
    }

    static void crossRun(File work) throws Exception {
        // Build identical directory tree from pre-placed images (made by Python) and write CBZ/EPUB
        File src = new File(work, "src");
        ComicPlan.Work w = loadFromDirs(src, work.getName());
        File out = new File(work, "out");
        out.mkdirs();
        for (String fmt : new String[]{"cbz", "epub"}) {
            for (String dir : new String[]{"ltr", "rtl"}) {
                ComicPlan.OutputPlan plan = ComicPlan.buildPlan(w, null, fmt, "selection", null, dir, out, "rename");
                File target = new File(out, plan.units.get(0).filename);
                // Avoid collision with user files and same-run loops
                if (target.exists()) target = new File(out, fmt + "-" + dir + target.getName());
                ComicArchive.writeCbzOrEpub(plan, w.title, w.author, target);
                File sem = new File(out, fmt + "-" + dir + ".semantic.json");
                Files.write(sem.toPath(), ComicArchive.semanticJson(target).getBytes(StandardCharsets.UTF_8));
            }
        }
        // Selection and publication failure scenarios
        runSharedNegatives(work);
    }

    static void selftest(File work) throws Exception {
        List<ComicPlan.Document> docs = new ArrayList<>(Arrays.asList(
                new ComicPlan.Document("第10话", "10", new File(work, "a")),
                new ComicPlan.Document("第2话", "2z", new File(work, "b")),
                new ComicPlan.Document("第1话", "1", new File(work, "c")),
                new ComicPlan.Document("第2话", "2a", new File(work, "d"))));
        Collections.sort(docs);
        check(docs.get(0).id.equals("1") && docs.get(1).id.equals("2a")
                && docs.get(2).id.equals("2z") && docs.get(3).id.equals("10"), "original names + stable document order");
        check("failed".equals(ComicPlan.publicationStatus(2, 0, true, false)), "all exports failed");
        check("failed".equals(ComicPlan.publicationStatus(0, 0, false, false)), "empty must not succeed");
        check("partial_failed".equals(ComicPlan.publicationStatus(2, 1, false, false)), "one output missing");
        check("partial_failed".equals(ComicPlan.publicationStatus(2, 2, true, false)), "some chapters failed");
        check("completed".equals(ComicPlan.publicationStatus(2, 2, false, false)), "all exports confirmed");
        check("cancelled".equals(ComicPlan.publicationStatus(2, 1, false, true)), "cancel preserves prior output");
        File src = new File(work, "src");
        // Build synthetic valid PNGs using minimal PNG bytes generator (pure Java)
        File ch1 = new File(src, "第2话"); ch1.mkdirs();
        File ch2 = new File(src, "第10话"); ch2.mkdirs();
        for (int i = 1; i <= 3; i++) Files.write(new File(ch1, i + ".png").toPath(), tinyPng(40 + i, 60));
        for (int i = 1; i <= 2; i++) Files.write(new File(ch2, i + ".png").toPath(), tinyPng(50 + i, 70));
        Files.write(new File(ch1, "bad.webp").toPath(), new byte[]{1,2,3});
        Files.write(new File(ch1, "corrupt.png").toPath(), new byte[]{1,2,3,4,5});

        // Pure PNG parser for header dimensions
        ComicPlan.Work w = loadFromDirs(src, work.getName());
        // ch "第2话" has 3 good pngs + 1 bad + 1 webp -> issues
        ComicPlan.Chapter c2 = w.chapters.get(0);
        check(c2.pages.size() == 3, "natural sorted png count");
        check(!c2.complete() && c2.issueCount == 2, "issues recorded and incomplete");
        check(w.chapters.size() == 2, "chapter count");

        // Selection rules
        ComicSelection sel = new ComicSelection();
        sel.refreshCatalog(w.chapters, w.groups);
        sel.clickTitle(c2.key());
        sel.summary(w.chapters.stream().map(ComicPlan.Chapter::key).toList());
        check(sel.summary(Arrays.asList(c2.key())).selectedCount == 0, "preview does not select");
        sel.setChecked(c2.key(), true);
        check(sel.summary(Arrays.asList(c2.key())).selectedCount == 1, "checked adds");
        sel.setChecked(c2.key(), false);
        check(sel.summary(Arrays.asList(c2.key())).selectedCount == 0, "uncheck last stays zero");
        sel.setChecked(c2.key(), true);
        sel.invertVisible(Collections.singletonList(c2.key()));
        check(sel.summary(Arrays.asList(c2.key())).selectedCount == 0, "invert removes");
        check(sel.undo() && sel.summary(Arrays.asList(c2.key())).selectedCount == 1, "undo restores");
        // Hidden selected count
        ComicSelection.Summary s = sel.summary(new ArrayList<>());
        check(s.selectedCount == 1 && s.hiddenSelectedCount == 1, "hidden selected count");
        // Range
        sel.applyRange("2", Arrays.asList(c2.key(), w.chapters.get(1).key()));
        check(sel.summary(Arrays.asList(c2.key(), w.chapters.get(1).key())).selectedCount == 2, "range select");

        // Publication Store integration via fake in-memory store (MIME application/vnd.comicbook+zip)
        FakeStore store = new FakeStore(); new File(work, "pub").mkdirs();
        Publication pub = new Publication(new File(work, "pub"), "第2话.cbz");
        File cleanSrc = new File(work, "clean"); cleanSrc.mkdirs();
        Files.write(new File(cleanSrc, "p1.png").toPath(), tinyPng(30, 40));
        ComicPlan.Work cw = loadFromDirs(cleanSrc, "clean");
        ComicArchive.writeCbz(Collections.singletonList(cw.chapters.get(0)), new File(work, "staged.cbz"), null, null);
        byte[] cbzBytes = Files.readAllBytes(new File(work, "staged.cbz").toPath());
        String uri = pub.create(store, out -> out.write(cbzBytes));
        check(!pub.journal(pub.folder).exists(), "journal cleared after index");
        check(("第2话.cbz".equals(uri) || "第2话 (1).cbz".equals(uri)) && !fstorePending(store), "published name returned");

        // Fault: store fails after insert (D-PUB-01 safety: pending rows reconciled without duplicates)
        FakeStore fstore = new FakeStore(); new File(work, "pub2").mkdirs();
        fstore.failAtIndexOnce = true;
        Publication pub2 = new Publication(new File(work, "pub2"), "合卷.epub");
        File epubStage = new File(work, "epub.cbz");
        try {
            ComicArchive.writeEpub(Collections.singletonList(cw.chapters.get(0)), "测试", "", "zh", "rtl",
                    new File(work, "stage.epub"), null, null);
            byte[] eb = Files.readAllBytes(new File(work, "stage.epub").toPath());
            pub2.create(fstore, out -> out.write(eb));
            throw new AssertionError("expected index failure");
        } catch (IOException expected) {
            Publication.State st = Publication.recover(pub2.folder, fstore);
            check(st == Publication.State.SAVED, "recover saved after index fault, got " + st);
            check(fstore.publishedCount == 1, "only one visible product after recovery");
        }
    }

    static void runSharedNegatives(File work) throws Exception {
        // Cancellation must leave no staged visible archive and never touch source files
        File src = new File(work, "src");
        int beforeCount = src.listFiles().length;
        ComicPlan.Work w = loadFromDirs(src, work.getName());
        File cstage = new File(work, "cancel.cbz");
        try {
            ComicArchive.writeCbz(Collections.singletonList(w.chapters.get(0)), cstage, () -> true, null);
            throw new AssertionError("expected cancel");
        } catch (IOException expected) {
            check(!cstage.exists(), "cancel leaves no partial cbz");
        }
        check(src.listFiles().length == beforeCount, "source files untouched");
    }

    static ComicPlan.Work loadFromDirs(File root, String workId) throws Exception {
        ComicPlan.Work w = new ComicPlan.Work();
        w.workId = workId;
        w.title = "跨端测试《作品》";
        w.author = "作者甲";
        w.groups.add(new ComicPlan.Group("main", "正篇"));
        File[] dirs = root.listFiles(File::isDirectory);
        Arrays.sort(dirs, (a, b) -> ComicPlan.naturalCompare(a.getName(), b.getName()));
        List<File> roots = dirs.length > 0 ? Arrays.asList(dirs) : Collections.singletonList(root);
        for (int i = 0; i < roots.size(); i++) {
            File d = roots.get(i);
            File[] all = d.listFiles();
            Arrays.sort(all, (a, b) -> ComicPlan.naturalCompare(a.getName(), b.getName()));
            List<ComicPlan.Page> pages = new ArrayList<>();
            int issues = 0;
            for (File f : all) {
                String name = f.getName().toLowerCase(Locale.ROOT);
                if (!(name.endsWith(".png") || name.endsWith(".jpg") || name.endsWith(".jpeg"))) {
                    if (name.endsWith(".webp")) issues++;
                    continue;
                }
                try {
                    ComicImage.Info inf = ComicImage.inspect(f, 50_000_000L);
                    int pno = pages.size() + 1;
                    pages.add(new ComicPlan.Page(String.format(Locale.ROOT, "p%04d", pno), pno,
                            f.getAbsolutePath(), inf.ext, inf.width, inf.height, inf.size, inf.sha256));
                } catch (ComicImage.BadImage bad) {
                    issues++;
                }
            }
            w.chapters.add(new ComicPlan.Chapter(String.format(Locale.ROOT, "c%04d", i + 1), "main",
                    dirs.length > 0 ? d.getName() : root.getName(), i + 1, pages, issues));
        }
        return w;
    }

    static int[] pngSize(File f) throws IOException {
        byte[] b = new byte[24];
        try (InputStream in = new FileInputStream(f)) { if (in.read(b) != 24) throw new IOException("short png"); }
        int w = ((b[16]&255)<<24)|((b[17]&255)<<16)|((b[18]&255)<<8)|(b[19]&255);
        int h = ((b[20]&255)<<24)|((b[21]&255)<<16)|((b[22]&255)<<8)|(b[23]&255);
        return new int[]{w, h};
    }

    static byte[] tinyPng(int w, int h) throws IOException {
        ByteArrayOutputStream raw = new ByteArrayOutputStream();
        for (int y = 0; y < h; y++) { raw.write(0); for (int x = 0; x < w; x++) raw.write(new byte[]{(byte)200, 40, 50}); }
        java.util.zip.Deflater def = new java.util.zip.Deflater(6);
        byte[] in = raw.toByteArray();
        def.setInput(in); def.finish();
        byte[] tmpBuf = new byte[in.length * 2 + 1024];
        int written = def.deflate(tmpBuf);
        byte[] comp = java.util.Arrays.copyOf(tmpBuf, written);
        def.end();
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        out.write(new byte[]{(byte)137,'P','N','G',13,10,26,10});
        writeChunk(out, "IHDR", be(w), be(h), new byte[]{8,2,0,0,0});
        writeChunk(out, "IDAT", comp);
        writeChunk(out, "IEND", new byte[0]);
        return out.toByteArray();
    }
    static byte[] be(int v) { return new byte[]{(byte)(v>>24),(byte)(v>>16),(byte)(v>>8),(byte)v}; }
    static void writeChunk(ByteArrayOutputStream out, String type, byte[]... parts) throws IOException {
        int len = 0; for (byte[] p : parts) len += p.length;
        out.write(be(len));
        byte[] typeB = type.getBytes(StandardCharsets.US_ASCII);
        java.util.zip.CRC32 crc = new java.util.zip.CRC32();
        crc.update(typeB); out.write(typeB);
        for (byte[] p : parts) { crc.update(p); out.write(p); }
        out.write(be((int) crc.getValue()));
    }

    static boolean fstorePending(FakeStore s) { return s.pending; }
    static final class FakeStore implements Publication.Store {
        byte[] data; boolean pending; int publishedCount, inserts; boolean failAtIndexOnce;
        public boolean markerExists(Publication p) { return data != null; }
        public String insert(Publication p) throws IOException {
            inserts++; data = new byte[0]; pending = true;
            return "content://media/external/downloads/" + inserts;
        }
        public OutputStream output(String uri) { return new ByteArrayOutputStream() {
            public void close() throws IOException { super.close(); data = toByteArray(); }
        }; }
        public InputStream input(String uri) { return data == null ? null : new ByteArrayInputStream(data); }
        public Publication.Row inspect(Publication p) { return data == null ? null : new Publication.Row(pending, pending ? p.marker() : p.name); }
        public void cancelPending(Publication p) { data = null; pending = false; }
        public void publish(Publication p) throws IOException { pending = false; publishedCount++; }
        public boolean index(String uri, String displayName) {
            if (failAtIndexOnce) { failAtIndexOnce = false; return false; }
            return true;
        }
        public void clean() throws IOException {}
    }

    private static byte[] pngChunk(String type, byte[] body) throws Exception {
        java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
        byte[] t = type.getBytes(StandardCharsets.US_ASCII);
        int len = body.length;
        out.write((len >>> 24) & 255); out.write((len >>> 16) & 255); out.write((len >>> 8) & 255); out.write(len & 255);
        out.write(t); out.write(body);
        java.util.zip.CRC32 crc = new java.util.zip.CRC32();
        crc.update(t); crc.update(body);
        long c = crc.getValue();
        out.write((int)(c >>> 24) & 255); out.write((int)(c >>> 16) & 255); out.write((int)(c >>> 8) & 255); out.write((int)c & 255);
        return out.toByteArray();
    }

    private static byte[] buildTinyPng(int w, int h, int color, int depth, byte[] raw, byte[] dict) throws Exception {
        java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
        byte[] sig = {(byte)137, 80, 78, 71, 13, 10, 26, 10};
        out.write(sig);
        java.io.ByteArrayOutputStream ihdr = new java.io.ByteArrayOutputStream();
        ihdr.write((w >>> 24) & 255); ihdr.write((w >>> 16) & 255); ihdr.write((w >>> 8) & 255); ihdr.write(w & 255);
        ihdr.write((h >>> 24) & 255); ihdr.write((h >>> 16) & 255); ihdr.write((h >>> 8) & 255); ihdr.write(h & 255);
        ihdr.write(depth); ihdr.write(color); ihdr.write(0); ihdr.write(0); ihdr.write(0);
        out.write(pngChunk("IHDR", ihdr.toByteArray()));
        java.util.zip.Deflater def = new java.util.zip.Deflater();
        if (dict != null) def.setDictionary(dict);
        def.setInput(raw);
        def.finish();
        java.io.ByteArrayOutputStream comp = new java.io.ByteArrayOutputStream();
        byte[] buf = new byte[512];
        while (!def.finished()) comp.write(buf, 0, def.deflate(buf));
        def.end();
        out.write(pngChunk("IDAT", comp.toByteArray()));
        out.write(pngChunk("IEND", new byte[0]));
        return out.toByteArray();
    }

    static void rejectJpeg(byte[] data, String reason) throws IOException {
        try { ComicImage.inspectBytes(data, 50_000_000L); }
        catch (ComicImage.BadImage e) { check(reason.equals(e.reason), "JPEG rejection " + e.reason); return; }
        throw new AssertionError("accepted invalid JPEG");
    }

    static byte[] jpeg(int... scan) {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        for (int b : new int[]{255,216, 255,192,0,11,8,0,1,0,1,1,1,17,0, 255,218,0,8,1,1,0,0,63,0}) out.write(b);
        for (int b : scan) out.write(b);
        out.write(255); out.write(217);
        return out.toByteArray();
    }

    static void jpegChecks() throws IOException {
        rejectJpeg(jpeg(), "corrupt");
        rejectJpeg(jpeg(32, 10, 13), "corrupt");
        rejectJpeg(jpeg(255, 208), "corrupt");
        rejectJpeg(new byte[]{-1,-40,-1,-64,0,2}, "corrupt");
        byte[] bad = jpeg(42);
        bad[11] = 3;
        rejectJpeg(bad, "corrupt");
        bad = jpeg(42);
        Arrays.fill(bad, 7, 11, (byte) 255);
        rejectJpeg(bad, "oversize");
        bad = jpeg(42, 217);
        rejectJpeg(Arrays.copyOf(bad, bad.length - 2), "truncated");
        rejectJpeg(Arrays.copyOf(bad, bad.length + 1), "truncated");
        rejectJpeg(jpeg(42, 255,218,0,8,1,1,0,0,63,0), "corrupt");
        check(ComicImage.inspectBytes(jpeg(42), 1).width == 1, "one byte scan");
        check(ComicImage.inspectBytes(jpeg(255,0,255,208,42), 1).height == 1, "stuffing and restart");
        for (boolean progressive : new boolean[]{false, true}) {
            javax.imageio.ImageWriter writer = javax.imageio.ImageIO.getImageWritersByFormatName("jpeg").next();
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            try (javax.imageio.stream.ImageOutputStream stream = new javax.imageio.stream.MemoryCacheImageOutputStream(out)) {
                writer.setOutput(stream);
                javax.imageio.ImageWriteParam param = writer.getDefaultWriteParam();
                param.setProgressiveMode(progressive ? param.MODE_DEFAULT : param.MODE_DISABLED);
                java.awt.image.BufferedImage img = new java.awt.image.BufferedImage(16, 16, java.awt.image.BufferedImage.TYPE_INT_RGB);
                writer.write(null, new javax.imageio.IIOImage(img, null, null), param);
            } finally { writer.dispose(); }
            check(ComicImage.inspectBytes(out.toByteArray(), 256).width == 16, "real JPEG progressive=" + progressive);
        }
    }

    static void pngDepthAndInflaterChecks() throws Exception {
        byte[] gray1 = buildTinyPng(3, 1, 0, 1, new byte[]{0, (byte)0xA0}, null);
        ComicImage.Info gi = ComicImage.inspectBytes(gray1, 1_000_000L);
        check(gi.width == 3 && gi.height == 1 && ".png".equals(gi.ext), "R2-14 1-bit grayscale PNG accepted");
        // Split even the zlib header and trailer, with an empty chunk between slices.
        ByteArrayOutputStream split = new ByteArrayOutputStream();
        split.write(gray1, 0, 33);
        for (int i = 41; i < gray1.length - 16; i++) {
            split.write(pngChunk("IDAT", new byte[]{gray1[i]}));
            split.write(pngChunk("IDAT", new byte[0]));
        }
        split.write(pngChunk("IEND", new byte[0]));
        check(ComicImage.inspectBytes(split.toByteArray(), 3).width == 3, "R2-05 fragmented IDAT");
        ByteArrayOutputStream truncated = new ByteArrayOutputStream();
        truncated.write(gray1, 0, 33);
        truncated.write(pngChunk("IDAT", Arrays.copyOfRange(gray1, 41, gray1.length - 17)));
        truncated.write(pngChunk("IEND", new byte[0]));
        try { ComicImage.inspectBytes(truncated.toByteArray(), 3); throw new AssertionError("truncated IDAT"); }
        catch (ComicImage.BadImage e) { check("truncated".equals(e.reason), "R2-05 truncated IDAT"); }

        byte[] gray4 = buildTinyPng(2, 1, 0, 4, new byte[]{0, 0x12}, null);
        check(ComicImage.inspectBytes(gray4, 1_000_000L).height == 1, "R2-14 4-bit grayscale PNG accepted");

        byte[] pal16 = buildTinyPng(1, 1, 3, 16, new byte[]{0, 0, 1}, null);
        boolean palRejected = false;
        try { ComicImage.inspectBytes(pal16, 1_000_000L); } catch (ComicImage.BadImage expected) { palRejected = true; }
        check(palRejected, "R2-14 16-bit palette PNG rejected");

        // R2-04: zlib stream requiring preset dictionary must fail fast instead of spinning forever.
        final boolean[] rejected = {false};
        final byte[] dictPng = buildTinyPng(2, 1, 2, 8, new byte[]{0, 10, 20, 30, 40, 50, 60}, new byte[]{10, 20, 30, 40});
        Thread t = new Thread(() -> {
            try { ComicImage.inspectBytes(dictPng, 1_000_000L); }
            catch (ComicImage.BadImage expected) { rejected[0] = true; }
            catch (Exception ignored) {}
        });
        t.setDaemon(true);
        t.start();
        t.join(3000L);
        check(!t.isAlive() && rejected[0], "R2-04 preset-dictionary PNG rejected promptly without infinite loop");
    }
}
