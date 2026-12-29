package app.link.mobile;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.regex.*;
import java.util.zip.*;

/** Local CBZ and ComicArchive's fixed-layout EPUB. No WebView, XML entities or external references. */
final class ReaderArchive {
    private static final Pattern PAGE = Pattern.compile("<itemref idref=\"page-([0-9]{1,5})\"/>");
    private static final Pattern IMAGE = Pattern.compile("<img src=\"[.][.]/(images/p[0-9]{5}[.](?:jpeg|jpg|png|webp))\"");
    private static final Pattern NUMBER = Pattern.compile("[0-9]+");

    private static String order(String name) {
        Matcher match = NUMBER.matcher(name.toLowerCase(Locale.ROOT));
        StringBuffer output = new StringBuffer();
        while (match.find()) {
            String digits = match.group();
            match.appendReplacement(output, "000000000000".substring(Math.min(12, digits.length())) + digits);
        }
        return match.appendTail(output).toString();
    }

    private static String text(ZipFile zip, String name, int cap) throws IOException {
        ZipEntry entry = zip.getEntry(name);
        if (entry == null || entry.getSize() < 1 || entry.getSize() > cap) throw new IOException("invalid document");
        byte[] bytes = new byte[(int)entry.getSize()];
        try (DataInputStream in = new DataInputStream(zip.getInputStream(entry))) {
            in.readFully(bytes);
        }
        return new String(bytes, StandardCharsets.UTF_8);
    }

    private final ZipFile zip;
    private final boolean epub;
    private final List<String> pages = new ArrayList<>();

    ReaderArchive(ZipFile zip) throws IOException {
        this.zip = zip;
        if (zip.size() > 10000) throw new IOException("too many entries");
        epub = zip.getEntry("META-INF/container.xml") != null || zip.getEntry("OEBPS/content.opf") != null;
        if (epub) {
            Matcher m = PAGE.matcher(text(zip, "OEBPS/content.opf", 2 << 20));
            while (m.find()) {
                pages.add(String.format(Locale.ROOT, "OEBPS/pages/p%05d.xhtml", Integer.parseInt(m.group(1))));
                if (pages.size() > zip.size()) throw new IOException("invalid spine");
            }
        } else {
            Map<String,String> keys = new HashMap<>();
            Enumeration<? extends ZipEntry> it = zip.entries();
            while (it.hasMoreElements()) {
                ZipEntry entry = it.nextElement();
                String name = entry.getName();
                if (entry.isDirectory() || name.startsWith("__MACOSX/") || name.length() > 512) continue;
                String ext = name.substring(name.lastIndexOf('.') + 1).toLowerCase(Locale.ROOT);
                if (Set.of("jpg", "jpeg", "webp", "png").contains(ext)) {
                    pages.add(name);
                    keys.put(name, order(name));
                }
            }
            pages.sort(Comparator.comparing(keys::get));
        }
        if (pages.isEmpty()) throw new IOException("no supported pages");
    }

    int size() { return pages.size(); }

    ZipEntry page(int i) throws IOException {
        String name = pages.get(i);
        if (epub) {
            Matcher m = IMAGE.matcher(text(zip, name, 64 << 10));
            if (!m.find()) throw new IOException("unsupported page");
            name = "OEBPS/" + m.group(1);
        }
        ZipEntry entry = zip.getEntry(name);
        if (entry == null || entry.getSize() < 1 || entry.getSize() > (40L << 20)) throw new IOException("invalid page");
        return entry;
    }
}
