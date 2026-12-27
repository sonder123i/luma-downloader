package app.link.mobile;

import java.math.BigDecimal;
import java.math.BigInteger;
import java.util.*;
import java.util.stream.Collectors;

/** Offline catalogue and archive layout only. Page integrity belongs to ComicIntegrityPlan. */
public final class ComicVolumePlan {
    private ComicVolumePlan() {}

    private static <T> List<T> snapshot(List<T> values) {
        return Collections.unmodifiableList(new ArrayList<>(values));
    }

    public enum Format { CBZ, EPUB, EPUB_VOLUME }
    public enum ReadingDirection { LTR, RTL }

    private static String required(String s) {
        if (s == null || s.trim().isEmpty()) throw new IllegalArgumentException("缺少标识或语言");
        return s.trim();
    }

    /** Bare zh defaults to simplified Chinese. Traditional Chinese remains distinct. */
    public static String language(String code) {
        return switch (required(code).replace('_', '-').toLowerCase(Locale.ROOT)) {
            case "zh", "zh-cn", "zh-hans", "zh-hans-cn", "zh-sg" -> "zh-Hans";
            case "zh-hant", "zh-tw", "zh-hk", "zh-hant-tw" -> "zh-Hant";
            default -> code.trim().replace('_', '-').toLowerCase(Locale.ROOT);
        };
    }

    public record Chapter(String id, String mangaId, BigDecimal volume, BigDecimal number,
                          String language, String group, String title, boolean external, int pageCount) {
        public Chapter {
            id = required(id);
            mangaId = required(mangaId);
            volume = volume == null ? BigDecimal.ZERO : volume.stripTrailingZeros();
            number = Objects.requireNonNull(number).stripTrailingZeros();
            language = ComicVolumePlan.language(language);
            group = group == null ? "" : group.trim();
            title = title == null ? "" : title;
            if (pageCount < 0) throw new IllegalArgumentException("页数不能为负");
        }

        public String disabledReason() {
            if (external) return "外部托管章节，无法下载";
            return pageCount == 0 ? "暂无可用页面" : "";
        }
    }

    private static final Comparator<Chapter> ORDER = Comparator.comparing(Chapter::volume)
            .thenComparing(Chapter::number).thenComparing(Chapter::id);

    public record VersionKey(String mangaId, BigDecimal volume, BigDecimal number, String language) {}
    public record Versions(VersionKey key, List<Chapter> candidates, Optional<Chapter> preferred) {
        public Versions { candidates = snapshot(candidates); }
    }
    public record Selection(List<Versions> versions, List<Chapter> selected,
                            Map<String, String> rejected, int duplicateRows, int alternateVersions) {
        public Selection {
            versions = snapshot(versions);
            selected = snapshot(selected);
            rejected = Collections.unmodifiableMap(new TreeMap<>(rejected));
        }
    }

    private static int rank(List<String> preferences, String value) {
        int index = preferences.indexOf(value);
        return index < 0 ? Integer.MAX_VALUE : index;
    }

    /**
     * Empty filter shows all languages. Null checkedIds picks one available translation per
     * volume/number. Explicit IDs (including an empty list) survive changes to the view filter.
     * Identical rows collapse by ID. Conflicting metadata for a stable ID fails closed.
     */
    public static Selection select(String mangaId, List<Chapter> rows, List<String> filter,
                                   List<String> preferredLanguages, List<String> preferredGroups,
                                   List<String> checkedIds) {
        String book = required(mangaId);
        Set<String> visible = new HashSet<>();
        for (String lang : filter) visible.add(language(lang));
        List<String> languages = preferredLanguages.stream().map(ComicVolumePlan::language).collect(Collectors.toList());
        Map<String, Chapter> byId = new HashMap<>();
        int duplicates = 0;
        for (Chapter c : rows) {
            if (!book.equals(c.mangaId())) continue;
            Chapter old = byId.putIfAbsent(c.id(), c);
            if (old != null) {
                if (!old.equals(c)) throw new IllegalArgumentException("章节 ID 数据冲突");
                duplicates++;
            }
        }
        Comparator<Chapter> preference = Comparator.comparing(Chapter::volume)
                .thenComparing(Chapter::number)
                .thenComparingInt(c -> rank(languages, c.language())).thenComparing(Chapter::language)
                .thenComparingInt(c -> rank(preferredGroups, c.group())).thenComparing(Chapter::group)
                .thenComparing(Chapter::id);
        Map<VersionKey, List<Chapter>> grouped = new LinkedHashMap<>();
        for (Chapter c : byId.values().stream().sorted(preference).collect(Collectors.toList())) {
            if (!visible.isEmpty() && !visible.contains(c.language())) continue;
            VersionKey key = new VersionKey(book, c.volume(), c.number(), c.language());
            grouped.computeIfAbsent(key, k -> new ArrayList<>()).add(c);
        }
        List<Versions> versions = new ArrayList<>();
        List<Chapter> selected = new ArrayList<>();
        Map<String, String> rejected = new TreeMap<>();
        int alternatives = 0;
        Chapter last = null;
        for (var entry : grouped.entrySet()) {
            List<Chapter> candidates = entry.getValue();
            alternatives += candidates.size() - 1;
            Optional<Chapter> best = candidates.stream().filter(c -> c.disabledReason().isEmpty()).findFirst();
            versions.add(new Versions(entry.getKey(), candidates, best));
            if (checkedIds != null || !best.isPresent()) continue;
            Chapter c = best.get();
            if (last == null || !last.volume().equals(c.volume()) || !last.number().equals(c.number())) {
                selected.add(c);
                last = c;
            }
        }
        if (checkedIds != null) {
            for (String id : new LinkedHashSet<>(checkedIds)) {
                Chapter c = byId.get(id);
                if (c == null) rejected.put(id, "章节不存在或不属于当前漫画");
                else if (!c.disabledReason().isEmpty()) rejected.put(id, c.disabledReason());
                else selected.add(c);
            }
        }
        selected.sort(ORDER);
        return new Selection(versions, selected, rejected, duplicates, alternatives);
    }

    public record Series(String mangaId, BigDecimal volume, String language) {}
    public record Missing(Series series, List<Integer> numbers, Map<String, String> unavailable) {
        public Missing {
            numbers = snapshot(numbers);
            unavailable = Collections.unmodifiableMap(new TreeMap<>(unavailable));
        }
    }

    /** Only observed integer endpoints define the inclusive range, even if unavailable. */
    public static List<Missing> detectMissing(List<Chapter> rows) {
        Map<Series, List<Chapter>> series = new LinkedHashMap<>();
        for (Chapter c : rows.stream().sorted(Comparator.comparing(Chapter::mangaId)
                .thenComparing(Chapter::language).thenComparing(ORDER)).collect(Collectors.toList())) {
            series.computeIfAbsent(new Series(c.mangaId(), c.volume(), c.language()),
                    k -> new ArrayList<>()).add(c);
        }
        List<Missing> result = new ArrayList<>();
        for (var entry : series.entrySet()) {
            Set<Integer> present = new HashSet<>();
            Map<String, String> unavailable = new TreeMap<>();
            int min = Integer.MAX_VALUE, max = Integer.MIN_VALUE;
            for (Chapter c : entry.getValue()) {
                if (!c.disabledReason().isEmpty()) unavailable.put(c.id(), c.disabledReason());
                if (c.number().scale() > 0) continue;
                int n = c.number().intValueExact();
                min = Math.min(min, n);
                max = Math.max(max, n);
                if (c.disabledReason().isEmpty()) present.add(n);
            }
            if ((long) max - min > 1_000_000) throw new IllegalArgumentException("整数话范围过大");
            List<Integer> gaps = new ArrayList<>();
            for (long n = min; n <= max; n++) if (!present.contains((int) n)) gaps.add((int) n);
            result.add(new Missing(entry.getKey(), gaps, unavailable));
        }
        return snapshot(result);
    }

    public record LocalChapter(Chapter chapter, String folderName, List<String> files) {
        public LocalChapter {
            folderName = required(folderName);
            files = snapshot(files);
        }
    }
    public record Image(String source, String path) {}
    public record Toc(String archive, String id, String title, String href) {}
    public record Output(String chapterId, String folderName, String archive, String title,
                         String xhtml, List<Image> images, int ignored, String warning) {
        public Output { images = snapshot(images); }
    }
    public record Plan(Format format, ReadingDirection readingDirection, List<String> selectedChapterIds,
                       List<Output> chapters, List<Toc> toc, long totalPages, List<Missing> missing) {
        public Plan {
            Objects.requireNonNull(format);
            Objects.requireNonNull(readingDirection);
            selectedChapterIds = snapshot(selectedChapterIds);
            chapters = snapshot(chapters);
            toc = snapshot(toc);
            missing = snapshot(missing);
        }
    }

    private static final Set<String> EXTENSIONS = Set.of("jpg", "jpeg", "png", "webp", "gif", "bmp");

    private static String extension(String path) {
        return path.substring(path.lastIndexOf('.') + 1).toLowerCase(Locale.ROOT);
    }

    private static boolean image(String path) {
        if (path.indexOf(':') >= 0 || path.chars().anyMatch(Character::isISOControl)) return false;
        for (String component : path.split("/", -1)) {
            if (component.isEmpty() || component.startsWith(".")) return false;
        }
        return path.lastIndexOf('.') > path.lastIndexOf('/') && EXTENSIONS.contains(extension(path));
    }

    private static String basename(String path) {
        return path.substring(path.lastIndexOf('/') + 1);
    }

    private static boolean digit(char c) { return c >= '0' && c <= '9'; }

    private static int compareFiles(String a, String b) {
        String x = basename(a), y = basename(b);
        int i = 0, j = 0;
        while (i < x.length() && j < y.length()) {
            boolean numeric = digit(x.charAt(i));
            if (numeric != digit(y.charAt(j))) return Character.compare(x.charAt(i), y.charAt(j));
            int startX = i, startY = j;
            while (i < x.length() && digit(x.charAt(i)) == numeric) i++;
            while (j < y.length() && digit(y.charAt(j)) == numeric) j++;
            String left = x.substring(startX, i), right = y.substring(startY, j);
            int cmp = numeric ? new BigInteger(left).compareTo(new BigInteger(right)) : left.compareTo(right);
            if (cmp != 0) return cmp;
        }
        int cmp = Integer.compare(x.length() - i, y.length() - j);
        if (cmp == 0) cmp = x.compareTo(y);
        return cmp == 0 ? a.compareTo(b) : cmp;
    }

    /** Input is an explicit local selection. Source labels are metadata, never output paths. */
    public static Plan plan(List<LocalChapter> locals, Format format, ReadingDirection direction) {
        List<Chapter> selected = new ArrayList<>();
        List<Output> outputs = new ArrayList<>();
        List<Toc> toc = new ArrayList<>();
        Set<String> ids = new HashSet<>();
        long total = 0;
        boolean epub = format != Format.CBZ;
        for (LocalChapter local : locals.stream().sorted(Comparator.comparing(LocalChapter::chapter, ORDER)).collect(Collectors.toList())) {
            Chapter c = local.chapter();
            if (!ids.add(c.id()) || (!selected.isEmpty() && !selected.get(0).mangaId().equals(c.mangaId())))
                throw new IllegalArgumentException("重复章节或跨书导入");
            if (c.external()) throw new IllegalArgumentException(c.disabledReason());
            int n = selected.size() + 1;
            String stem = String.format(Locale.ROOT, "ch%03d", n);
            String archive = format == Format.EPUB_VOLUME ? "volume.epub" : stem + (epub ? ".epub" : ".cbz");
            String xhtml = epub ? "OEBPS/text/" + stem + ".xhtml" : "";
            String title = c.title().trim().isEmpty() ? "第" + c.number().toPlainString() + "话" : c.title();
            if (epub) toc.add(new Toc(archive, "ep" + n, title, xhtml));
            List<Image> images = new ArrayList<>();
            for (String path : local.files().stream().map(s -> s.replace('\\', '/'))
                    .filter(ComicVolumePlan::image).distinct().sorted(ComicVolumePlan::compareFiles).collect(Collectors.toList())) {
                String page = String.format(Locale.ROOT, "%04d.%s", images.size() + 1, extension(path));
                images.add(new Image(path, epub ? "OEBPS/images/" + stem + "_img" + page : page));
            }
            int count = images.size();
            String warning = count == 0 ? "无有效图片" : c.pageCount() == 0 ? "预期页数未知"
                    : count < c.pageCount() ? "缺页 " + (c.pageCount() - count)
                    : count > c.pageCount() ? "图片多于预期" : "";
            outputs.add(new Output(c.id(), local.folderName(), archive, title, xhtml, images,
                    local.files().size() - count, warning));
            selected.add(new Chapter(c.id(), c.mangaId(), c.volume(), c.number(), c.language(),
                    c.group(), c.title(), false, count));
            total += count;
        }
        return new Plan(format, direction, selected.stream().map(Chapter::id).collect(Collectors.toList()),
                outputs, toc, total, detectMissing(selected));
    }

    /** Logical positions always follow original page order. Only the gesture reverses. */
    public static int firstPageIndex() { return 0; }
    public static boolean isPageTurnReversed(ReadingDirection direction) {
        return Objects.requireNonNull(direction) == ReadingDirection.RTL;
    }
    public static int pageForPosition(int position, int pageCount, ReadingDirection direction) {
        Objects.requireNonNull(direction);
        if (position < 0 || position >= pageCount) throw new IndexOutOfBoundsException();
        return position;
    }
}
