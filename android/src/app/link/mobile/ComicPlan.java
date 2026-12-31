package app.link.mobile;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.*;
import java.text.Normalizer;
import java.util.*;

/**
 * Pure-JVM comic model, natural sorting and output planning.
 * No Android classes: runs in plain JVM tests and inside the app.
 * Chapter identity is (groupId, chapterId), never display title.
 */
final class ComicPlan {
    static final String[] VALID_FORMATS = {"cbz", "epub"};
    static final String[] VALID_UNITS = {"chapter", "selection", "groups", "volume"};

    /** SAF names determine order. Private cache names are opaque and providers may ignore sortOrder. */
    static final class Document implements Comparable<Document> {
        final String name, id;
        final File file;
        Document(String name, String id, File file) {
            this.name = name; this.id = id; this.file = file;
        }
        @Override public int compareTo(Document other) {
            int c = naturalCompare(name, other.name);
            return c == 0 ? id.compareTo(other.id) : c;
        }
    }

    static String publicationStatus(int expected, int saved, boolean failed, boolean cancelled) {
        if (cancelled) return "cancelled";
        if (saved == 0) return "failed";
        return !failed && saved == expected ? "completed" : "partial_failed";
    }

    static final class Page {
        final String pageId;
        final int ordinal;
        final String filePath;
        final String ext;
        final int width;
        final int height;
        final long size;
        final String sha256;

        Page(String pageId, int ordinal, String filePath, String ext, int width, int height, long size, String sha256) {
            this.pageId = pageId;
            this.ordinal = ordinal;
            this.filePath = filePath;
            this.ext = ext.toLowerCase(Locale.ROOT);
            this.width = width;
            this.height = height;
            this.size = size;
            this.sha256 = sha256;
        }
    }

    static final class Chapter {
        final String chapterId;
        final String groupId;
        final String title;
        final int order;
        final List<Page> pages;
        final int issueCount;
        final Integer declaredTotal;

        Chapter(String chapterId, String groupId, String title, int order, List<Page> pages, int issueCount) {
            this(chapterId, groupId, title, order, pages, issueCount, null);
        }
        Chapter(String chapterId, String groupId, String title, int order, List<Page> pages, int issueCount, Integer declaredTotal) {
            this.chapterId = chapterId;
            this.groupId = groupId;
            this.title = title;
            this.order = order;
            this.pages = new ArrayList<>(pages);
            this.issueCount = issueCount;
            this.declaredTotal = declaredTotal;
        }

        String key() { return groupId + "/" + chapterId; }

        // Online catalogs describe chapters before pages have been fetched.
        boolean selectable(boolean online) { return online ? issueCount == 0 : complete(); }

        boolean complete() {
            if (issueCount > 0 || pages.isEmpty()) return false;
            for (int i = 0; i < pages.size(); i++) {
                if (pages.get(i).ordinal != i + 1) return false;
            }
            return true;
        }
    }

    static final class Group {
        final String groupId, title;
        Group(String groupId, String title) { this.groupId = groupId; this.title = title; }
    }

    static final class Work {
        String workId, title, author = "", description = "", statusText = "未知";
        String coverUrl = "", updatedAt = "";
        String language = "zh", originalLanguage = "", direction = "ltr";
        String sourceId = "local", sourceVersion = "1.0.0";
        final List<String> tags = new ArrayList<>();
        final List<Group> groups = new ArrayList<>();
        final List<Chapter> chapters = new ArrayList<>();
        // Display metadata only. Downloads and receipts always use Chapter.key().
        final java.util.Map<String,String> editionKeys = new java.util.HashMap<>();
        final java.util.Map<String,String> editionLabels = new java.util.HashMap<>();
    }

    static final class Unit {
        final String unitId, stem, filename;
        final List<Chapter> chapters;
        final int pages;
        final long estimatedBytes;
        final boolean ready;
        Unit(String unitId, String stem, String filename, List<Chapter> chapters, int pages, long bytes, boolean ready) {
            this.unitId = unitId; this.stem = stem; this.filename = filename; this.chapters = chapters;
            this.pages = pages; this.estimatedBytes = bytes; this.ready = ready;
        }
    }

    static final class OutputPlan {
        final String format, unitMode, direction, conflict, language, outputDir;
        final List<Unit> units;
        OutputPlan(String format, String unitMode, String direction, String conflict, String language,
                   String outputDir, List<Unit> units) {
            this.format = format; this.unitMode = unitMode; this.direction = direction; this.conflict = conflict;
            this.language = language; this.outputDir = outputDir; this.units = units;
        }
    }

    private ComicPlan() {}

    static List<Object[]> naturalKey(String text) {
        List<Object[]> out = new ArrayList<>();
        int i = 0, n = text.length();
        while (i < n) {
            char c = text.charAt(i);
            if (Character.isDigit(c)) {
                int j = i;
                while (j < n && Character.isDigit(text.charAt(j))) j++;
                String digits = text.substring(i, j);
                out.add(new Object[]{0, new java.math.BigInteger(digits), digits.length(), ""});
                i = j;
            } else {
                int j = i;
                while (j < n && !Character.isDigit(text.charAt(j))) j++;
                String chunk = text.substring(i, j);
                out.add(new Object[]{1, chunk.toLowerCase(Locale.ROOT), chunk, 0});
                i = j;
            }
        }
        return out;
    }

    static int naturalCompare(String a, String b) {
        List<Object[]> ka = naturalKey(a), kb = naturalKey(b);
        for (int i = 0; i < Math.min(ka.size(), kb.size()); i++) {
            Object[] x = ka.get(i), y = kb.get(i);
            int tx = (int) x[0], ty = (int) y[0];
            if (tx != ty) return Integer.compare(tx, ty);
            if (tx == 0) {
                int c = ((java.math.BigInteger) x[1]).compareTo((java.math.BigInteger) y[1]);
                if (c != 0) return c;
                c = Integer.compare((int) x[2], (int) y[2]);
                if (c != 0) return c;
            } else {
                String sx = (String) x[1], sy = (String) y[1];
                int c = sx.compareTo(sy);
                if (c != 0) return c;
                c = ((String) x[2]).compareTo((String) y[2]);
                if (c != 0) return c;
            }
        }
        return Integer.compare(ka.size(), kb.size());
    }

    static List<Chapter> defaultChapterOrder(List<Chapter> chapters, List<Group> groups) {
        List<String> gOrder = new ArrayList<>();
        for (Group g : groups) gOrder.add(g.groupId);
        for (Chapter c : chapters) if (!gOrder.contains(c.groupId)) gOrder.add(c.groupId);
        final Map<String, Integer> idx = new HashMap<>();
        for (int i = 0; i < gOrder.size(); i++) idx.put(gOrder.get(i), i);
        List<Chapter> sorted = new ArrayList<>(chapters);
        Collections.sort(sorted, (a, b) -> {
            int c = Integer.compare(idx.get(a.groupId), idx.get(b.groupId));
            if (c != 0) return c;
            c = Integer.compare(a.order, b.order);
            if (c != 0) return c;
            return a.chapterId.compareTo(b.chapterId);
        });
        return sorted;
    }

    static String cleanStem(String value) {
        String text = Normalizer.normalize(value == null ? "" : value, Normalizer.Form.NFC)
                .replaceAll("[<>:\"/\\\\|?*\\x00-\\x1f\\x7f\\u202a-\\u202e\\u2066-\\u2069]", "_").trim();
        while (text.endsWith(".") || text.endsWith(" ")) text = text.substring(0, text.length() - 1).trim();
        if (text.isEmpty()) text = "未命名";
        if (text.matches("(?i)^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\\..*)?$")) text = "_" + text;
        if (text.length() > 100) text = text.substring(0, 100).replaceAll("[. ]+$", "");
        return text;
    }

    static String uniqueName(File dir, String stem, String ext, String conflict, Set<String> reserved) {
        String base = cleanStem(stem);
        if (base.length() > 110) base = base.substring(0, 110).replaceAll("[. ]+$", "");
        for (int n = 0; n < 10000; n++) {
            String name = base + (n == 0 ? "" : " (" + n + ")") + ext;
            if (reserved != null && reserved.contains(name.toLowerCase(Locale.ROOT))) {
                if ("skip".equals(conflict)) return null;
                continue;
            }
            if ("skip".equals(conflict) && new File(dir, name).exists()) return null;
            if (!new File(dir, name).exists()) {
                if (reserved != null) reserved.add(name.toLowerCase(Locale.ROOT));
                return name;
            }
        }
        throw new IllegalStateException("Too many filename conflicts");
    }

    static OutputPlan buildPlan(Work book, List<String> selectedKeys, String format, String unitMode,
                                List<List<String>> volumeGroups, String direction, File outDir, String conflict) {
        if (!Arrays.asList(VALID_FORMATS).contains(format)) throw new IllegalArgumentException("format");
        if (!Arrays.asList(VALID_UNITS).contains(unitMode)) throw new IllegalArgumentException("unitMode");
        if (!"rename".equals(conflict) && !"skip".equals(conflict)) throw new IllegalArgumentException("conflict");
        if (selectedKeys != null && selectedKeys.isEmpty()) throw new IllegalArgumentException("empty_selection");
        String dir = direction == null ? book.direction : direction;
        if (!"ltr".equals(dir) && !"rtl".equals(dir)) throw new IllegalArgumentException("direction");
        String ext = "cbz".equals(format) ? ".cbz" : ".epub";
        Map<String, Chapter> byKey = new LinkedHashMap<>();
        for (Chapter c : book.chapters) {
            if (byKey.containsKey(c.key())) throw new IllegalArgumentException("duplicate chapter identity");
            byKey.put(c.key(), c);
        }
        List<Unit> units = new ArrayList<>();
        Set<String> reserved = new TreeSet<>();
        if (volumeGroups != null) {
            unitMode = "groups";
            int v = 0;
            for (List<String> group : volumeGroups) {
                v++;
                List<Chapter> chs = new ArrayList<>();
                for (String key : group) {
                    Chapter c = byKey.get(key);
                    if (c == null) throw new IllegalArgumentException("chapter_missing");
                    if (!chs.contains(c)) chs.add(c);
                }
                chs = defaultChapterOrder(chs, book.groups);
                addUnit(units, reserved, !"local".equals(book.sourceId), "vol-" + v, cleanStem(book.title + "_第" + v + "卷") + ext,
                        book.title + "_第" + v + "卷", chs, outDir, ext, conflict);
            }
        } else {
            List<Chapter> chosen = new ArrayList<>();
            if (selectedKeys != null) {
                Set<String> seen = new HashSet<>();
                for (String key : selectedKeys) {
                    Chapter c = byKey.get(key);
                    if (c == null) throw new IllegalArgumentException("chapter_missing");
                    if (seen.add(key)) chosen.add(c);
                }
            } else {
                chosen.addAll(book.chapters);
            }
            List<Chapter> ordered = defaultChapterOrder(chosen, book.groups);
            if ("chapter".equals(unitMode)) {
                for (Chapter c : ordered) {
                    String stem = book.title + "_" + c.title;
                    addUnit(units, reserved, !"local".equals(book.sourceId), "unit-" + c.key(), null, stem, Collections.singletonList(c), outDir, ext, conflict);
                }
            } else if ("groups".equals(unitMode)) {
                Map<String, List<Chapter>> grouped = new LinkedHashMap<>();
                for (Chapter c : ordered) {
                    List<Chapter> list = grouped.computeIfAbsent(c.groupId, k -> new ArrayList<>());
                    list.add(c);
                }
                for (Map.Entry<String, List<Chapter>> e : grouped.entrySet()) {
                    String gt = e.getKey();
                    for (Group g : book.groups) if (g.groupId.equals(e.getKey())) gt = g.title;
                    addUnit(units, reserved, !"local".equals(book.sourceId), "grp-" + e.getKey(), null, book.title + "_" + gt, e.getValue(), outDir, ext, conflict);
                }
            } else {
                addUnit(units, reserved, !"local".equals(book.sourceId), "selection", null, book.title, ordered, outDir, ext, conflict);
            }
        }
        return new OutputPlan(format, unitMode, dir, conflict, book.language, outDir.getAbsolutePath(), units);
    }

    private static void addUnit(List<Unit> units, Set<String> reserved, boolean bookIsOnline, String id, String forcedName,
                                String stem, List<Chapter> chs, File outDir, String ext, String conflict) {
        String name = forcedName != null ? forcedName : uniqueName(outDir, stem, ext, conflict, reserved);
        if (forcedName != null && reserved != null) reserved.add(forcedName.toLowerCase(Locale.ROOT));
        int pages = 0;
        long bytes = 0;
        boolean ready = !chs.isEmpty();
        for (Chapter c : chs) {
            if (!c.selectable(bookIsOnline)) ready = false;
            if (bookIsOnline) {
                pages += c.pages.size() > 0 ? c.pages.size() : (c.declaredTotal != null ? c.declaredTotal : 0);
            } else {
                pages += c.pages.size();
            }
            for (Page p : c.pages) bytes += p.size;
        }
        if (name == null) ready = false;
        String fname = name != null ? name : cleanStem(stem) + ext;
        units.add(new Unit(id, stem, fname, chs, pages, bytes, ready));
    }

    static String sha256File(File file) throws IOException {
        try (InputStream in = new FileInputStream(file)) {
            return sha256Stream(in);
        }
    }

    static String sha256Stream(InputStream in) throws IOException {
        if (in == null) throw new IOException("archive unavailable");
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] buf = new byte[65536];
            for (int n; (n = in.read(buf)) != -1; ) md.update(buf, 0, n);
            StringBuilder sb = new StringBuilder();
            for (byte b : md.digest()) sb.append(String.format(Locale.ROOT, "%02x", b & 255));
            return sb.toString();
        } catch (NoSuchAlgorithmException e) {
            throw new AssertionError(e);
        }
    }
}
