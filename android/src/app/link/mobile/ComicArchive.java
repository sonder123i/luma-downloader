package app.link.mobile;

import java.io.*;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.*;
import java.util.*;
import java.util.zip.*;

/**
 * Pure-JVM CBZ and fixed-layout EPUB 3.3 builder + re-open verifier.
 * Produces the same semantic structure (paths, page order, digests, OPF uuid,
 * direction, viewport dimensions) as Windows link_downloader/comics.
 */
final class ComicArchive {
    private static final String CONTAINER_XML =
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n" +
        "<container version=\"1.0\" xmlns=\"urn:oasis:names:tc:opendocument:xmlns:container\">\n" +
        "  <rootfiles>\n" +
        "    <rootfile full-path=\"OEBPS/content.opf\" media-type=\"application/oebps-package+xml\"/>\n" +
        "  </rootfiles>\n" +
        "</container>\n";

    private static final byte[] ZIP_EPOCH = new byte[4]; // unused, DOS timestamp below

    interface CancelCheck { boolean isCancelled(); }

    private ComicArchive() {}

    static Map<String, Object> writeCbz(List<ComicPlan.Chapter> chapters, File stage,
                                        CancelCheck cancel, Progress cb) throws Exception {
        if (chapters.isEmpty()) throw new IOException("empty chapter");
        // Combine pages in chapter order, ordinal numbering restarts at 1 for the package.
        List<ComicPlan.Page> all = new ArrayList<>();
        for (ComicPlan.Chapter ch : chapters) {
            for (ComicPlan.Page p : ch.pages) all.add(p);
        }
        if (all.isEmpty()) throw new IOException("empty_pages");
        if (stage.exists()) throw new IOException("stage exists");
        int digits = Math.max(4, String.valueOf(chapters.get(0).pages.size()).length());
        List<String> names = new ArrayList<>();
        List<String> digests = new ArrayList<>();
        try (OutputStream raw = new FileOutputStream(stage)) {
            ZipOutputStream zos = new ZipOutputStream(raw);
            for (int i = 0; i < all.size(); i++) {
                if (cancel != null && cancel.isCancelled()) throw new IOException("cancelled");
                ComicPlan.Page p = all.get(i);
                verifyImage(p);
                String name = String.format(Locale.ROOT, "%0" + digits + "d", i + 1) + p.ext;
                ZipEntry entry = new ZipEntry(name);
                entry.setMethod(ZipEntry.STORED);
                File f = new File(p.filePath);
                entry.setSize(f.length());
                entry.setCompressedSize(f.length());
                entry.setCrc(crc32(f));
                entry.setTime(1704067200000L); // 2024-01-01T00:00:00Z
                zos.putNextEntry(entry);
                try (InputStream in = new FileInputStream(f)) {
                    byte[] buf = new byte[65536];
                    for (int n; (n = in.read(buf)) != -1; ) zos.write(buf, 0, n);
                }
                zos.closeEntry();
                names.add(name);
                digests.add(ComicPlan.sha256File(f));
                if (cb != null) cb.onPage(i + 1, all.size());
            }
            zos.finish();
            zos.close();
        } catch (Exception e) {
            stage.delete();
            throw e;
        }
        Map<String, Object> v = verifyCbz(stage);
        if (!names.equals(v.get("entries")) || !digests.equals(v.get("sha256"))) {
            stage.delete();
            throw new IOException("cbz_verify_mismatch");
        }
        return v;
    }

    interface Progress { void onPage(int done, int total); }

    static Map<String, Object> verifyCbz(File file) throws Exception {
        ZipFile zf = new ZipFile(file);
        List<String> names = new ArrayList<>();
        List<String> digests = new ArrayList<>();
        try {
            Enumeration<? extends ZipEntry> en = zf.entries();
            int prev = 0;
            while (en.hasMoreElements()) {
                ZipEntry e = en.nextElement();
                String n = e.getName();
                if (n.startsWith("/") || n.contains("..") || n.contains("\\") || n.contains(":") || e.isDirectory()) {
                    throw new IOException("unsafe cbz path");
                }
                String base = n.substring(0, n.lastIndexOf('.'));
                if (!base.matches("\\d+")) throw new IOException("bad page name");
                int num = Integer.parseInt(base);
                if (num != prev + 1) throw new IOException("non-sequential page");
                prev = num;
                try (InputStream in = zf.getInputStream(e)) {
                    MessageDigest md = sha256();
                    byte[] buf = new byte[65536];
                    int total = 0;
                    for (int r; (r = in.read(buf)) != -1; ) { md.update(buf, 0, r); total += r; }
                    names.add(n);
                    digests.add(hex(md.digest()));
                }
            }
        } finally {
            zf.close();
        }
        if (names.isEmpty()) throw new IOException("empty cbz");
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("ok", true);
        out.put("format", "cbz");
        out.put("pageCount", names.size());
        out.put("entries", names);
        out.put("sha256", digests);
        return out;
    }

    static Map<String, Object> writeEpub(List<ComicPlan.Chapter> chapters, String title, String author,
                                         String language, String direction, File stage,
                                         CancelCheck cancel, Progress cb) throws Exception {
        direction = "rtl".equals(direction) ? "rtl" : "ltr";
        language = language == null || language.trim().isEmpty() ? "zh" : language.trim();
        // Flatten ordered pages
        List<ComicPlan.Page> pages = new ArrayList<>();
        StringBuilder seed = new StringBuilder();
        seed.append(title).append('|').append(direction).append('|').append(language).append('|');
        for (ComicPlan.Chapter ch : chapters) {
            StringBuilder hashes = new StringBuilder();
            for (ComicPlan.Page p : ch.pages) {
                if (hashes.length() > 0) hashes.append(',');
                hashes.append(p.sha256);
            }
            seed.append(ch.groupId).append('/').append(ch.chapterId).append(':').append(hashes).append(',');
        }
        for (ComicPlan.Chapter ch : chapters) {
            List<ComicPlan.Page> sorted = new ArrayList<>(ch.pages);
            Collections.sort(sorted, (a, b) -> Integer.compare(a.ordinal, b.ordinal));
            pages.addAll(sorted);
        }
        // Python joins chapter strings with ',' where last chapter also ends with ','? Match exactly:
        // Python: ",".join(f"{g}/{c}:{pages}" for c in chapters) -> NO trailing comma.
        StringBuilder seed2 = new StringBuilder();
        seed2.append(title).append('|').append(direction).append('|').append(language).append('|');
        for (int i = 0; i < chapters.size(); i++) {
            if (i > 0) seed2.append(',');
            ComicPlan.Chapter ch = chapters.get(i);
            List<ComicPlan.Page> sp = new ArrayList<>(ch.pages);
            Collections.sort(sp, (a, b) -> Integer.compare(a.ordinal, b.ordinal));
            StringBuilder hs = new StringBuilder();
            for (int j = 0; j < sp.size(); j++) { if (j > 0) hs.append(','); hs.append(sp.get(j).sha256); }
            seed2.append(ch.groupId).append('/').append(ch.chapterId).append(':').append(hs);
        }
        String uid = uuid5(URL_NS, "luma-comic-epub:" + seed2.toString());

        StringBuilder manifest = new StringBuilder();
        StringBuilder spine = new StringBuilder();
        StringBuilder navLis = new StringBuilder();
        Map<String, byte[]> pageDocs = new LinkedHashMap<>();
        Map<String, ComicPlan.Page> imageRefs = new LinkedHashMap<>();

        for (int cIdx = 0; cIdx < chapters.size(); cIdx++) {
            ComicPlan.Chapter ch = chapters.get(cIdx);
            List<ComicPlan.Page> sp = new ArrayList<>(ch.pages);
            Collections.sort(sp, (a, b) -> Integer.compare(a.ordinal, b.ordinal));
            StringBuilder subLis = new StringBuilder();
            String firstHref = null;
            for (int pIdx = 0; pIdx < sp.size(); pIdx++) {
                ComicPlan.Page page = sp.get(pIdx);
                verifyImage(page);
                int seq = pageDocs.size() + 1;
                String imgHref = String.format(Locale.ROOT, "images/p%05d%s", seq, page.ext);
                String pageHref = String.format(Locale.ROOT, "pages/p%05d.xhtml", seq);
                String props = "";
                if (imageRefs.isEmpty()) props = " properties=\"cover-image\"";
                manifest.append("    <item id=\"img-").append(seq).append("\" href=\"").append(imgHref)
                        .append("\" media-type=\"").append(".webp".equals(page.ext) ? "image/webp"
                                : ".png".equals(page.ext) ? "image/png" : "image/jpeg")
                        .append("\"").append(props).append("/>\n");
                manifest.append("    <item id=\"page-").append(seq).append("\" href=\"").append(pageHref)
                        .append("\" media-type=\"application/xhtml+xml\"/>\n");
                spine.append("      <itemref idref=\"page-").append(seq).append("\"/>\n");
                if (firstHref == null) firstHref = pageHref;
                String pageLabel = "第 " + (pIdx + 1) + " 页";
                String alt = "第 " + seq + " 页";
                subLis.append("          <li><a href=\"").append(pageHref).append("\">")
                        .append(esc(ch.title)).append(" · 第 ").append(pIdx + 1).append(" 页</a></li>\n");
                String xhtml = "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n" +
                    "<html xmlns=\"http://www.w3.org/1999/xhtml\" xml:lang=\"" + esc(language) + "\" lang=\"" + esc(language) + "\">\n" +
                    "  <head>\n" +
                    "    <title>" + esc(title) + " · " + alt + "</title>\n" +
                    "    <meta charset=\"utf-8\"/>\n" +
                    "    <meta name=\"viewport\" content=\"width=" + page.width + ", height=" + page.height + "\"/>\n" +
                    "    <style type=\"text/css\">\n" +
                    "      html, body { margin: 0; padding: 0; width: 100%; height: 100%; background: #000; }\n" +
                    "      body { text-align: center; }\n" +
                    "      img { width: " + page.width + "px; height: " + page.height + "px; max-width: 100%; max-height: 100%; display: block; margin: 0 auto; object-fit: contain; }\n" +
                    "    </style>\n" +
                    "  </head>\n" +
                    "  <body>\n" +
                    "    <img src=\"../" + imgHref + "\" width=\"" + page.width + "\" height=\"" + page.height + "\" alt=\"" + alt + "\"/>\n" +
                    "  </body>\n" +
                    "</html>\n";
                pageDocs.put(pageHref, xhtml.getBytes(StandardCharsets.UTF_8));
                imageRefs.put(imgHref, page);
            }
            navLis.append("        <li><a href=\"").append(firstHref).append("\">").append(esc(ch.title)).append("</a>\n")
                  .append("          <ol>\n").append(subLis).append("          </ol>\n        </li>\n");
        }

        StringBuilder opf = new StringBuilder();
        opf.append("<?xml version=\"1.0\" encoding=\"utf-8\"?>\n")
           .append("<package xmlns=\"http://www.idpf.org/2007/opf\" xmlns:dc=\"http://purl.org/dc/elements/1.1/\" version=\"3.0\" unique-identifier=\"bookid\" xml:lang=\"")
           .append(esc(language)).append("\" dir=\"").append(direction).append("\">\n")
           .append("  <metadata>\n")
           .append("    <dc:identifier id=\"bookid\">urn:uuid:").append(uid).append("</dc:identifier>\n")
           .append("    <dc:title>").append(esc(title)).append("</dc:title>\n")
           .append("    <dc:language>").append(esc(language)).append("</dc:language>\n");
        if (author != null && !author.isEmpty()) opf.append("    <dc:creator>").append(esc(author)).append("</dc:creator>\n");
        opf.append("    <meta property=\"dcterms:modified\">2024-01-01T00:00:00Z</meta>\n")
           .append("    <meta property=\"rendition:layout\">pre-paginated</meta>\n")
           .append("    <meta property=\"rendition:orientation\">auto</meta>\n")
           .append("    <meta property=\"rendition:spread\">none</meta>\n")
           .append("  </metadata>\n  <manifest>\n")
           .append("    <item id=\"nav\" href=\"nav.xhtml\" media-type=\"application/xhtml+xml\" properties=\"nav\"/>\n")
           .append(manifest)
           .append("  </manifest>\n  <spine page-progression-direction=\"").append(direction).append("\">\n")
           .append(spine)
           .append("  </spine>\n</package>\n");

        String navXhtml = "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n" +
            "<html xmlns=\"http://www.w3.org/1999/xhtml\" xmlns:epub=\"http://www.idpf.org/2007/ops\" xml:lang=\"" + esc(language) + "\" lang=\"" + esc(language) + "\">\n" +
            "  <head>\n    <title>" + esc(title) + " · 目录</title>\n    <meta charset=\"utf-8\"/>\n  </head>\n" +
            "  <body>\n    <nav epub:type=\"toc\" id=\"toc\" role=\"doc-toc\">\n      <h1>" + esc(title) + "</h1>\n" +
            "      <ol>\n" + navLis + "      </ol>\n    </nav>\n  </body>\n</html>\n";

        if (stage.exists()) throw new IOException("stage exists");
        try (OutputStream raw = new FileOutputStream(stage)) {
            ZipOutputStream zos = new ZipOutputStream(raw);
            writeStored(zos, "mimetype", "application/epub+zip".getBytes(StandardCharsets.US_ASCII));
            writeDeflated(zos, "META-INF/container.xml", CONTAINER_XML.getBytes(StandardCharsets.UTF_8));
            writeDeflated(zos, "OEBPS/content.opf", opf.toString().getBytes(StandardCharsets.UTF_8));
            writeDeflated(zos, "OEBPS/nav.xhtml", navXhtml.getBytes(StandardCharsets.UTF_8));
            int idx = 0;
            for (Map.Entry<String, byte[]> e : pageDocs.entrySet()) {
                if (cancel != null && cancel.isCancelled()) throw new IOException("cancelled");
                writeDeflated(zos, "OEBPS/" + e.getKey(), e.getValue());
                idx++;
                if (cb != null) cb.onPage(idx, pageDocs.size());
            }
            for (Map.Entry<String, ComicPlan.Page> e : imageRefs.entrySet()) {
                ZipEntry ze = new ZipEntry("OEBPS/" + e.getKey());
                ze.setMethod(ZipEntry.STORED);
                File f = new File(e.getValue().filePath);
                ze.setSize(f.length());
                ze.setCompressedSize(f.length());
                ze.setCrc(crc32(f));
                ze.setTime(1704067200000L);
                zos.putNextEntry(ze);
                try (InputStream in = new FileInputStream(f)) {
                    byte[] buf = new byte[65536];
                    for (int n; (n = in.read(buf)) != -1; ) zos.write(buf, 0, n);
                }
                zos.closeEntry();
            }
            zos.finish();
            zos.close();
        } catch (Exception e) {
            stage.delete();
            throw e;
        }
        return verifyEpub(stage);
    }

    static Map<String, Object> verifyEpub(File file) throws Exception {
        ZipFile zf = new ZipFile(file);
        try {
            List<? extends ZipEntry> entries = Collections.list(zf.entries());
            if (entries.isEmpty() || !"mimetype".equals(entries.get(0).getName()) ||
                entries.get(0).getMethod() != ZipEntry.STORED) {
                throw new IOException("bad mimetype entry");
            }
            if (!"application/epub+zip".equals(new String(readAll(zf.getInputStream(entries.get(0))), StandardCharsets.US_ASCII))) {
                throw new IOException("bad mimetype content");
            }
            Set<String> names = new HashSet<>();
            for (ZipEntry e : entries) {
                if (e.getName().contains("..") || e.getName().startsWith("/")) throw new IOException("path traversal");
                names.add(e.getName());
            }
            javax.xml.parsers.DocumentBuilderFactory dbf = javax.xml.parsers.DocumentBuilderFactory.newInstance();
            dbf.setNamespaceAware(true);
            org.w3c.dom.Document opfDoc = dbf.newDocumentBuilder().parse(zf.getInputStream(zf.getEntry("OEBPS/content.opf")));
            org.w3c.dom.Element pkg = opfDoc.getDocumentElement();
            String direction = pkg.getAttribute("page-progression-direction");
            org.w3c.dom.NodeList spineEls = opfDoc.getElementsByTagName("spine");
            if (spineEls.getLength() != 1) throw new IOException("missing spine");
            direction = ((org.w3c.dom.Element) spineEls.item(0)).getAttribute("page-progression-direction");
            if (!"ltr".equals(direction) && !"rtl".equals(direction)) throw new IOException("bad direction");
            org.w3c.dom.NodeList metaEls = opfDoc.getElementsByTagName("meta");
            boolean modifiedFound = false;
            for (int i = 0; i < metaEls.getLength(); i++) {
                if ("dcterms:modified".equals(((org.w3c.dom.Element) metaEls.item(i)).getAttribute("property"))) modifiedFound = true;
            }
            if (opfDoc.getElementsByTagName("dc:identifier").getLength() == 0 || opfDoc.getElementsByTagName("dc:title").getLength() == 0
                || opfDoc.getElementsByTagName("dc:language").getLength() == 0 || !modifiedFound) {
                throw new IOException("opf missing required metadata");
            }
            String uid = opfDoc.getElementsByTagName("dc:identifier").item(0).getTextContent().replace("urn:uuid:", "").trim();

            Map<String, String> idToHref = new HashMap<>();
            org.w3c.dom.NodeList items = opfDoc.getElementsByTagName("item");
            for (int i = 0; i < items.getLength(); i++) {
                org.w3c.dom.Element it = (org.w3c.dom.Element) items.item(i);
                idToHref.put(it.getAttribute("id"), it.getAttribute("href"));
            }

            List<String> pageDigests = new ArrayList<>();
            org.w3c.dom.NodeList refs = ((org.w3c.dom.Element) spineEls.item(0)).getElementsByTagName("itemref");
            for (int i = 0; i < refs.getLength(); i++) {
                String href = idToHref.get(((org.w3c.dom.Element) refs.item(i)).getAttribute("idref"));
                if (href == null) throw new IOException("spine idref missing in manifest");
                String xhtmlPath = "OEBPS/" + href;
                if (zf.getEntry(xhtmlPath) == null) throw new IOException("missing xhtml");
                org.w3c.dom.Document xdoc = dbf.newDocumentBuilder().parse(zf.getInputStream(zf.getEntry(xhtmlPath)));
                org.w3c.dom.NodeList imgs = xdoc.getElementsByTagName("img");
                if (imgs.getLength() != 1) throw new IOException("expected single img");
                String src = ((org.w3c.dom.Element) imgs.item(0)).getAttribute("src");
                String imgPath = "OEBPS/" + (src.startsWith("../") ? src.substring(3) : src);
                if (zf.getEntry(imgPath) == null) throw new IOException("missing page image");
                pageDigests.add(hashStream(zf.getInputStream(zf.getEntry(imgPath))));
            }
            if (pageDigests.isEmpty()) throw new IOException("empty spine");
            Map<String, Object> out = new LinkedHashMap<>();
            out.put("ok", true);
            out.put("format", "epub");
            out.put("pageCount", pageDigests.size());
            out.put("pageDigests", pageDigests);
            out.put("direction", direction);
            out.put("uid", uid);
            return out;
        } finally {
            zf.close();
        }
    }

    /** Canonical semantic snapshot for cross-platform comparison (CBZ or EPUB). */
    static String semanticJson(File file) throws Exception {
        Map<String, Object> v = file.getName().toLowerCase(Locale.ROOT).endsWith(".cbz") ? verifyCbz(file) : verifyEpub(file);
        List<String> entries = new ArrayList<>();
        List<String> hashes = new ArrayList<>();
        if (file.getName().endsWith(".cbz")) {
            entries.addAll((List<String>) v.get("entries"));
            hashes.addAll((List<String>) v.get("sha256"));
        } else {
            ZipFile zf = new ZipFile(file);
            List<String> names = new ArrayList<>();
            Enumeration<? extends ZipEntry> en = zf.entries();
            while (en.hasMoreElements()) {
                String n = en.nextElement().getName();
                if (n.startsWith("OEBPS/images/")) names.add(n.substring("OEBPS/".length()));
            }
            Collections.sort(names);
            for (String n : names) entries.add(n);
            hashes.addAll((List<String>) v.get("pageDigests"));
            zf.close();
        }
        StringBuilder sb = new StringBuilder();
        sb.append("{\"format\":\"").append(v.get("format")).append("\",\"pages\":").append(v.get("pageCount"));
        sb.append(",\"entries\":[");
        for (int i = 0; i < entries.size(); i++) { if (i > 0) sb.append(','); sb.append('"').append(entries.get(i)).append('"'); }
        sb.append("],\"sha256\":[");
        for (int i = 0; i < hashes.size(); i++) { if (i > 0) sb.append(','); sb.append('"').append(hashes.get(i)).append('"'); }
        sb.append(']');
        if ("epub".equals(v.get("format"))) {
            sb.append(",\"direction\":\"").append(v.get("direction")).append("\",\"uid\":\"").append(v.get("uid")).append('"');
        }
        sb.append('}');
        return sb.toString();
    }


    static void writeCbzOrEpub(ComicPlan.OutputPlan plan, String title, String author, File target) throws Exception {
        File parent = target.getParentFile();
        if (parent != null) parent.mkdirs();
        File stage = new File(parent, ".stage-" + UUID.randomUUID().toString() + plan.units.get(0).filename);
        List<ComicPlan.Chapter> chs = new ArrayList<>();
        for (ComicPlan.Unit u : plan.units) chs.addAll(u.chapters);
        if ("cbz".equals(plan.format)) writeCbz(chs, stage, null, null);
        else writeEpub(chs, chs.size() == 1 ? title : chs.size() == 1 ? title : plan.units.get(0).stem, author, plan.language, plan.direction, stage, null, null);
        if (target.exists()) { stage.delete(); throw new IOException("target exists"); }
        if (osIsWindows()) {
            Files.move(stage.toPath(), target.toPath());
        } else {
            Files.move(stage.toPath(), target.toPath(), StandardCopyOption.ATOMIC_MOVE);
        }
    }

    private static boolean osIsWindows() {
        return System.getProperty("os.name", "").toLowerCase(Locale.ROOT).contains("win");
    }

    private static final UUID URL_NS = UUID.fromString("6ba7b811-9dad-11d1-80b4-00c04fd430c8");

    static String uuid5(UUID ns, String name) throws Exception {
        MessageDigest sha1 = MessageDigest.getInstance("SHA-1");
        sha1.update(longToBytes(ns.getMostSignificantBits()));
        sha1.update(longToBytes(ns.getLeastSignificantBits()));
        sha1.update(name.getBytes(StandardCharsets.UTF_8));
        byte[] hash = sha1.digest();
        hash[6] = (byte) ((hash[6] & 0x0f) | 0x50);
        hash[8] = (byte) ((hash[8] & 0x3f) | 0x80);
        long msb = 0, lsb = 0;
        for (int i = 0; i < 8; i++) msb = (msb << 8) | (hash[i] & 0xffL);
        for (int i = 8; i < 16; i++) lsb = (lsb << 8) | (hash[i] & 0xffL);
        return new UUID(msb, lsb).toString();
    }

    private static byte[] longToBytes(long v) {
        byte[] b = new byte[8];
        for (int i = 7; i >= 0; i--) { b[i] = (byte) (v & 255); v >>>= 8; }
        return b;
    }

    private static void verifyImage(ComicPlan.Page p) throws IOException {
        File f = new File(p.filePath);
        if (!f.isFile() || ComicPlan.sha256File(f).hashCode() == 0) throw new IOException("missing image");
        if (!ComicPlan.sha256File(f).equals(p.sha256)) throw new IOException("image changed");
    }

    private static MessageDigest sha256() {
        try { return MessageDigest.getInstance("SHA-256"); } catch (NoSuchAlgorithmException e) { throw new AssertionError(e); }
    }
    private static String hex(byte[] b) {
        StringBuilder sb = new StringBuilder();
        for (byte x : b) sb.append(String.format(Locale.ROOT, "%02x", x & 255));
        return sb.toString();
    }
    private static String hashStream(InputStream in) throws Exception {
        MessageDigest md = sha256();
        try (InputStream s = in) {
            byte[] buf = new byte[65536];
            for (int n; (n = s.read(buf)) != -1; ) md.update(buf, 0, n);
        }
        return hex(md.digest());
    }
    private static long crc32(File f) throws IOException {
        java.util.zip.CRC32 crc = new java.util.zip.CRC32();
        try (InputStream in = new FileInputStream(f)) {
            byte[] buf = new byte[65536];
            for (int n; (n = in.read(buf)) != -1; ) crc.update(buf, 0, n);
        }
        return crc.getValue();
    }
    private static void writeStored(ZipOutputStream zos, String name, byte[] data) throws IOException {
        ZipEntry e = new ZipEntry(name);
        e.setMethod(ZipEntry.STORED);
        e.setSize(data.length);
        e.setCompressedSize(data.length);
        java.util.zip.CRC32 crc = new java.util.zip.CRC32();
        crc.update(data);
        e.setCrc(crc.getValue());
        e.setTime(1704067200000L);
        zos.putNextEntry(e);
        zos.write(data);
        zos.closeEntry();
    }
    private static void writeDeflated(ZipOutputStream zos, String name, byte[] data) throws IOException {
        ZipEntry e = new ZipEntry(name);
        e.setMethod(ZipEntry.DEFLATED);
        e.setTime(1704067200000L);
        zos.putNextEntry(e);
        zos.write(data);
        zos.closeEntry();
    }
    private static byte[] readAll(InputStream in) throws IOException {
        try (InputStream s = in) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            for (int n; (n = s.read(buf)) != -1; ) out.write(buf, 0, n);
            return out.toByteArray();
        }
    }
    private static String esc(String s) {
        if (s == null) return "";
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                .replace("\"", "&quot;").replace("'", "&#39;");
    }
}
