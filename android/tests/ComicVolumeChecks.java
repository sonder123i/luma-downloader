package app.link.mobile;

import java.math.BigDecimal;
import java.util.*;
import static app.link.mobile.ComicVolumePlan.*;
import static app.link.mobile.ComicVolumePlan.Format.*;
import static app.link.mobile.ComicVolumePlan.ReadingDirection.*;

public final class ComicVolumeChecks {
    private static int passed;

    private static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
        passed++;
    }

    private static void fails(Class<? extends RuntimeException> type, Runnable action, String label) {
        try {
            action.run();
        } catch (RuntimeException e) {
            if (!type.isInstance(e)) throw e;
            check(true, label);
            return;
        }
        throw new AssertionError(label);
    }

    private static Chapter row(String id, String n, String lang, String group, boolean external, int pages) {
        return new Chapter(id, "book", null, new BigDecimal(n), lang, group, "../题\n" + n, external, pages);
    }

    private static Chapter chapter(String n) { return row("id" + n, n, "zh", "A", false, 2); }

    private static Selection defaults(List<Chapter> rows) {
        return select("book", rows, List.of(), List.of("zh"), List.of(), null);
    }

    private static void catalogue() {
        for (String code : List.of("zh", "ZH", "zh_CN", "zh-hans", " zh-Hans-CN ", "zh-sg"))
            check(language(code).equals("zh-Hans"), code);
        check(language("zh-TW").equals("zh-Hant"), "traditional");
        check(language("JA").equals("ja"), "Japanese");
        check(language("en").equals("en"), "English");
        Chapter a = chapter("12"), z = row("z", "12.0", "zh-CN", "Z", false, 2);
        Chapter en = row("e", "12", "en", "A", false, 3);
        Chapter ext = row("ext", "12", "zh", "0", true, 8);
        Chapter empty = row("zero", "14", "zh", "A", false, 0);
        Chapter other = new Chapter("other", "different", null, BigDecimal.ONE, "ja", "", "", false, 1);
        Chapter late = new Chapter("late", "book", BigDecimal.ONE, BigDecimal.ONE, "zh", "", "", false, 1);
        List<Chapter> rows = new ArrayList<>(List.of(z, other, en, ext, a, a, empty, late, chapter("13"), chapter("12.5")));
        Selection s = defaults(rows);
        check(s.duplicateRows() == 1, "repeated ID");
        check(s.alternateVersions() == 2, "different group IDs");
        check(s.versions().size() == 6, "version buckets");
        check(s.versions().getFirst().key().volume().equals(BigDecimal.ZERO), "no volume");
        check(s.versions().getFirst().key().number().equals(new BigDecimal("12")), "canonical key");
        check(s.versions().getFirst().candidates().equals(List.of(ext, a, z)), "candidate list");
        check(s.versions().getFirst().preferred().orElseThrow().equals(a), "skip external");
        check(s.versions().get(1).key().language().equals("en"), "language order");
        check(s.selected().equals(List.of(a, chapter("12.5"), chapter("13"), late)), "decimal and volume");
        Collections.reverse(rows);
        check(s.equals(defaults(rows)), "input order independence");
        check(select("book", rows, List.of("ZH_cn"), List.of(), List.of("Z"), null)
                .selected().getFirst().equals(z), "group preference");
        check(select("book", rows, List.of(), List.of("en"), List.of(), null)
                .selected().getFirst().equals(en), "preferred translation");
        check(select("book", rows, List.of("en"), List.of(), List.of(), null)
                .selected().equals(List.of(en)), "English only");
        check(select("book", rows, List.of("ja"), List.of(), List.of(), null)
                .versions().isEmpty(), "other manga excluded");
        Selection chosen = select("book", rows, List.of("en"), List.of(), List.of(),
                List.of("z", "z", "other", "ext", "zero", "absent"));
        check(chosen.selected().equals(List.of(z)), "hidden explicit selection");
        check(chosen.rejected().size() == 4, "invalid selection count");
        check(chosen.rejected().get("ext").contains("外部托管"), "external reason");
        check(chosen.rejected().get("zero").contains("页面"), "unavailable reason");
        check(chosen.rejected().containsKey("other"), "wrong manga");
        check(chosen.rejected().containsKey("absent"), "unknown ID");
        check(select("book", rows, List.of(), List.of(), List.of(), List.of()).selected().isEmpty(), "clear");
        check(select("book", rows, List.of(), List.of(), List.of(), List.of("z", "id12"))
                .selected().equals(List.of(a, z)), "explicit multiple versions sorted by ID");
        check(defaults(List.of(ext, en)).selected().equals(List.of(en)), "fallback translation");
        check(defaults(List.of(ext)).versions().getFirst().preferred().isEmpty(), "no usable version");
        fails(IllegalArgumentException.class, () -> defaults(List.of(a, row("id12","12","zh","A",true,2))), "conflicting id");
        fails(IllegalArgumentException.class, () -> row("x","1","en","",false,-1), "negative pages");
        fails(UnsupportedOperationException.class, () -> s.selected().clear(), "immutable selection");
        fails(UnsupportedOperationException.class, () -> s.versions().getFirst().candidates().clear(), "immutable candidates");
        fails(UnsupportedOperationException.class, () -> chosen.rejected().clear(), "immutable reasons");

        List<Chapter> large = new ArrayList<>();
        for (int i = 167; i >= 1; i--) large.add(chapter(Integer.toString(i)));
        Selection all = defaults(large);
        check(all.selected().size() == 167, "directory size");
        for (int i = 1; i <= 167; i++)
            check(all.selected().get(i - 1).id().equals("id" + i), "directory position " + i);
        check(detectMissing(large).getFirst().numbers().isEmpty(), "continuous directory");
    }

    private static void gaps() {
        List<Chapter> rows = List.of(chapter("1"), chapter("2"), chapter("4"), chapter("6"), chapter("12.5"));
        check(detectMissing(rows).getFirst().numbers().equals(List.of(3, 5)), "integer gaps");
        Chapter ext = row("e", "3", "zh", "", true, 5);
        Chapter zero = row("z", "5", "zh", "", false, 0);
        Missing result = detectMissing(List.of(ext, chapter("4"), zero)).getFirst();
        check(result.numbers().equals(List.of(3, 5)), "excluded endpoints");
        check(result.unavailable().get("e").contains("外部"), "missing external");
        check(result.unavailable().containsKey("z"), "missing unavailable");
        check(detectMissing(List.of(ext, chapter("3"))).getFirst().numbers().isEmpty(), "available alternative");
        check(detectMissing(List.of(chapter("1.5"))).getFirst().numbers().isEmpty(), "fraction only");
        check(detectMissing(List.of()).isEmpty(), "empty catalogue");
        check(detectMissing(List.of(chapter("1"), row("x","5","ja","",false,2))).size() == 2, "language partitions");
        check(detectMissing(List.of(chapter("1"), new Chapter("v","book",BigDecimal.ONE,
                BigDecimal.TEN,"zh","","",false,2))).size() == 2, "volume partitions");
        fails(UnsupportedOperationException.class, () -> result.numbers().clear(), "immutable gaps");
    }

    private static void imports() {
        List<String> files = new ArrayList<>(List.of("10.PNG", "1.png", "01.png", "2.webp", "sub/003.jpg",
                "cover.jpg", "page10.gif", "page2.bmp", "page2_12.JPEG", "page2_9.jpg",
                ".DS_Store", "notes.txt", ".hidden.png", "sub/.dir/a.png", "../bad.jpg", "/abs.jpg",
                "C:\\abs.jpg", "a\n.jpg", "sub\\003.jpg", "filejpg"));
        LocalChapter local = new LocalChapter(chapter("1"), "../元数据", files);
        files.clear();
        Plan p = plan(List.of(local), CBZ, LTR);
        Output out = p.chapters().getFirst();
        check(p.totalPages() == 10, "all image types");
        check(out.ignored() == 10, "ignored and duplicate paths");
        check(out.images().stream().map(Image::source).toList().equals(List.of("01.png", "1.png",
                "2.webp", "sub/003.jpg", "10.PNG", "cover.jpg", "page2.bmp", "page2_9.jpg",
                "page2_12.JPEG", "page10.gif")), "natural page order");
        check(out.images().get(4).path().equals("0005.png"), "lowercase extension");
        check(out.warning().contains("多于"), "extra images");
        check(out.folderName().equals("../元数据"), "source metadata");
        check(out.title().equals("../题\n1"), "raw title");
        check(out.xhtml().isEmpty(), "CBZ has no XHTML");
        check(p.toc().isEmpty(), "CBZ has no nav");
        Plan shortBook = plan(List.of(new LocalChapter(chapter("1"), "a", List.of("1.gif")),
                new LocalChapter(chapter("3"), "b", List.of("note.txt"))), EPUB_VOLUME, RTL);
        check(shortBook.chapters().getFirst().warning().equals("缺页 1"), "page deficit");
        check(shortBook.chapters().getLast().warning().contains("无有效"), "empty folder");
        check(shortBook.missing().getFirst().numbers().equals(List.of(2, 3)), "missing and empty");
        check(shortBook.totalPages() == 1, "actual total");
        fails(IllegalArgumentException.class, () -> plan(List.of(local, local), CBZ, LTR), "duplicate import");
        fails(IllegalArgumentException.class, () -> plan(List.of(new LocalChapter(
                row("ext","1","en","",true,2), "folder", List.of("x.jpg"))), EPUB, RTL), "external import");
    }

    private static void archives() {
        List<LocalChapter> locals = new ArrayList<>();
        for (int i = 10; i >= 1; i--) locals.add(new LocalChapter(chapter("" + i), "source" + i,
                List.of("10.png", "2.jpg")));
        Plan cbz = plan(locals, CBZ, LTR);
        Plan epub = plan(locals, EPUB, LTR);
        Plan volume = plan(locals, EPUB_VOLUME, RTL);
        locals.clear();
        check(volume.format() == EPUB_VOLUME, "format");
        check(volume.readingDirection() == RTL, "direction");
        check(volume.totalPages() == 20, "volume total");
        check(volume.chapters().size() == 10, "volume chapters");
        check(volume.toc().size() == 10, "nav size");
        check(epub.toc().size() == 10, "individual nav");
        check(cbz.chapters().stream().map(Output::archive).distinct().count() == 10, "separate CBZ");
        check(epub.chapters().stream().map(Output::archive).distinct().count() == 10, "separate EPUB");
        check(volume.chapters().stream().map(Output::archive).distinct().count() == 1, "combined EPUB");
        Set<String> paths = new HashSet<>();
        for (int i = 0; i < 10; i++) {
            String stem = String.format(Locale.ROOT, "ch%03d", i + 1);
            Output out = volume.chapters().get(i);
            Toc item = volume.toc().get(i);
            check(volume.selectedChapterIds().get(i).equals("id" + (i + 1)), "chapter order");
            check(out.chapterId().equals(volume.selectedChapterIds().get(i)), "chapter ID");
            check(cbz.chapters().get(i).archive().equals(stem + ".cbz"), "CBZ name");
            check(epub.chapters().get(i).archive().equals(stem + ".epub"), "EPUB name");
            check(epub.toc().get(i).archive().equals(epub.chapters().get(i).archive()), "individual nav archive");
            check(item.archive().equals("volume.epub"), "volume name");
            check(item.id().equals("ep" + (i + 1)), "stable internal ID");
            check(item.title().equals(out.title()), "nav title");
            check(item.href().equals(out.xhtml()), "nav target");
            check(paths.add(item.href()), "unique XHTML");
            check(item.href().equals("OEBPS/text/" + stem + ".xhtml"), "safe XHTML");
            check(out.images().getFirst().path().equals("OEBPS/images/" + stem + "_img0001.jpg"), "first image");
            check(out.images().getLast().path().equals("OEBPS/images/" + stem + "_img0002.png"), "last image");
            check(out.warning().isEmpty(), "page count matches");
            for (Image image : out.images()) check(paths.add(image.path()), "unique image");
        }
        List<String> ids = new ArrayList<>(volume.selectedChapterIds());
        Plan copy = new Plan(EPUB_VOLUME, RTL, ids, volume.chapters(), volume.toc(), 20, volume.missing());
        ids.clear();
        check(copy.equals(volume), "defensive ID copy");
        fails(UnsupportedOperationException.class, () -> volume.toc().clear(), "immutable toc");
        fails(UnsupportedOperationException.class, () -> volume.selectedChapterIds().clear(), "immutable IDs");
        fails(UnsupportedOperationException.class, () -> volume.chapters().clear(), "immutable chapters");
        fails(UnsupportedOperationException.class, () -> volume.chapters().getFirst().images().clear(), "immutable pages");
    }

    public static void main(String[] args) {
        catalogue();
        gaps();
        imports();
        archives();
        check(firstPageIndex() == 0, "first page");
        check(!isPageTurnReversed(LTR), "LTR gesture");
        check(isPageTurnReversed(RTL), "RTL gesture");
        for (ReadingDirection d : ReadingDirection.values()) {
            for (int i = 0; i < 10; i++) check(pageForPosition(i, 10, d) == i, "logical page");
            fails(IndexOutOfBoundsException.class, () -> pageForPosition(-1, 10, d), "before first");
            fails(IndexOutOfBoundsException.class, () -> pageForPosition(10, 10, d), "after last");
            fails(IndexOutOfBoundsException.class, () -> pageForPosition(0, 0, d), "no pages");
        }
        System.out.println("PASS " + passed + " ComicVolumeChecks");
    }
}
