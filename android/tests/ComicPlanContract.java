import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;

/**
 * Independent pure-JVM comic download-plan decision model for M01.
 *
 * Consumes framed input facts and observed events and returns a framed result.
 * It never sees expected values, case ids or test titles.  All selection,
 * ordering, completeness, retry, cancellation, naming, index and publish
 * decisions are computed here.
 *
 * Wire format uses a binary frame: one type tag byte followed by a length-int
 * payload.  Strings are UTF-8; numbers are big-endian 64-bit longs; booleans
 * are 0/1 tags; null is its own tag.  Lists carry an int count, maps carry an
 * int count of key/value frames.  Types are explicit so missing, empty,
 * boolean, number and string stay distinct.
 */
public final class ComicPlanContract {
    static final int T_NULL = 0;
    static final int T_FALSE = 1;
    static final int T_TRUE = 2;
    static final int T_INT = 3;
    static final int T_STR = 4;
    static final int T_LIST = 5;
    static final int T_MAP = 6;

    static final Set<String> RESERVED = Set.of(
        "CON", "PRN", "AUX", "NUL",
        "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
        "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"
    );

    // ------------------------------------------------------------ frame io
    static final class Reader {
        private final byte[] data;
        private int pos;

        Reader(byte[] data) {
            this.data = data;
        }

        boolean done() {
            return pos == data.length;
        }

        int offset() {
            return pos;
        }

        int u8() throws FrameError {
            if (pos >= data.length) throw new FrameError();
            return data[pos++] & 0xff;
        }

        int i32() throws FrameError {
            int a = u8();
            int b = u8();
            int c = u8();
            int d = u8();
            return (a << 24) | (b << 16) | (c << 8) | d;
        }

        long i64() throws FrameError {
            long value = 0;
            for (int i = 0; i < 8; i++) {
                value = (value << 8) | (u8() & 0xffL);
            }
            return value;
        }

        byte[] bytes(int length) throws FrameError {
            if (length < 0 || length > data.length - pos) throw new FrameError();
            byte[] out = Arrays.copyOfRange(data, pos, pos + length);
            pos += length;
            return out;
        }

        Object value() throws FrameError {
            int tag = u8();
            switch (tag) {
                case T_NULL:
                    return null;
                case T_FALSE:
                    return Boolean.FALSE;
                case T_TRUE:
                    return Boolean.TRUE;
                case T_INT:
                    return i64();
                case T_STR: {
                    int length = i32();
                    if (length < 0 || length > 4 * 1024 * 1024) throw new FrameError();
                    byte[] chunk = bytes(length);
                    try {
                        java.nio.charset.CharsetDecoder decoder =
                            java.nio.charset.StandardCharsets.UTF_8.newDecoder()
                                .onMalformedInput(java.nio.charset.CodingErrorAction.REPORT)
                                .onUnmappableCharacter(java.nio.charset.CodingErrorAction.REPORT);
                        return decoder.decode(java.nio.ByteBuffer.wrap(chunk)).toString();
                    } catch (java.nio.charset.CharacterCodingException error) {
                        throw new FrameError();
                    }
                }
                case T_LIST: {
                    int count = i32();
                    if (count < 0 || count > 100000) throw new FrameError();
                    List<Object> list = new ArrayList<>(Math.min(count, 1024));
                    for (int i = 0; i < count; i++) list.add(value());
                    return list;
                }
                case T_MAP: {
                    int count = i32();
                    if (count < 0 || count > 100000) throw new FrameError();
                    Map<String, Object> map = new LinkedHashMap<>();
                    for (int i = 0; i < count; i++) {
                        Object key = value();
                        if (!(key instanceof String)) throw new FrameError();
                        Object item = value();
                        if (map.containsKey((String) key)) throw new FrameError();
                        map.put((String) key, item);
                    }
                    return map;
                }
                default:
                    throw new FrameError();
            }
        }
    }

    static final class FrameError extends Exception {
        FrameError() {
            super(null, null, false, false);
        }
    }

    static final class Writer {
        private final java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();

        void u8(int value) {
            out.write(value & 0xff);
        }

        void i32(int value) {
            u8(value >>> 24);
            u8(value >>> 16);
            u8(value >>> 8);
            u8(value);
        }

        void i64(long value) {
            for (int shift = 56; shift >= 0; shift -= 8) u8((int) (value >>> shift));
        }

        void value(Object item) {
            if (item == null) {
                u8(T_NULL);
            } else if (item instanceof Boolean) {
                u8(((Boolean) item) ? T_TRUE : T_FALSE);
            } else if (item instanceof Integer || item instanceof Long) {
                u8(T_INT);
                i64(((Number) item).longValue());
            } else if (item instanceof String) {
                byte[] raw = ((String) item).getBytes(java.nio.charset.StandardCharsets.UTF_8);
                u8(T_STR);
                i32(raw.length);
                out.write(raw, 0, raw.length);
            } else if (item instanceof List) {
                List<?> list = (List<?>) item;
                u8(T_LIST);
                i32(list.size());
                for (Object element : list) value(element);
            } else if (item instanceof Map) {
                Map<?, ?> map = (Map<?, ?>) item;
                u8(T_MAP);
                i32(map.size());
                for (Map.Entry<?, ?> entry : map.entrySet()) {
                    value(String.valueOf(entry.getKey()));
                    value(entry.getValue());
                }
            } else {
                throw new IllegalArgumentException("unsupported frame value");
            }
        }

        byte[] bytes() {
            return out.toByteArray();
        }
    }

    // ------------------------------------------------------------ helpers
    static Object get(Object map, String key) {
        if (!(map instanceof Map)) throw new IllegalArgumentException();
        return ((Map<?, ?>) map).get(key);
    }

    static Map<?, ?> asMap(Object value) {
        if (!(value instanceof Map)) throw new IllegalArgumentException();
        return (Map<?, ?>) value;
    }

    static List<?> asList(Object value) {
        if (!(value instanceof List)) throw new IllegalArgumentException();
        return (List<?>) value;
    }

    static String str(Object value) {
        if (!(value instanceof String)) throw new IllegalArgumentException();
        return (String) value;
    }

    static int num(Object value) {
        if (!(value instanceof Long)) throw new IllegalArgumentException();
        long number = (Long) value;
        if (number > 1000000000L || number < -1000000000L) throw new IllegalArgumentException();
        return (int) number;
    }

    static boolean bool(Object value) {
        if (!(value instanceof Boolean)) throw new IllegalArgumentException();
        return (Boolean) value;
    }

    static String chapterKey(String group, String chapter) {
        return group + "/" + chapter;
    }

    static String pageKey(String chapter, int ordinal, String pageId) {
        return chapter + "#" + ordinal + ":" + pageId;
    }

    static int[] semver(String value) {
        String[] parts = value.split("\\.", -1);
        if (parts.length != 3) throw new IllegalArgumentException();
        int[] out = new int[3];
        for (int i = 0; i < 3; i++) out[i] = Integer.parseInt(parts[i]);
        return out;
    }

    static int compareSemver(String left, String right) {
        int[] a = semver(left);
        int[] b = semver(right);
        for (int i = 0; i < 3; i++) {
            if (a[i] != b[i]) return Integer.compare(a[i], b[i]);
        }
        return 0;
    }

    static final class Chapter {
        final String groupId;
        final String chapterId;
        final String title;
        final int order;

        Chapter(String groupId, String chapterId, String title, int order) {
            this.groupId = groupId;
            this.chapterId = chapterId;
            this.title = title;
            this.order = order;
        }
    }

    static final class Page {
        final String pageId;
        final int ordinal;
        final String digest;
        final String state;
        final Integer hint;

        Page(String pageId, int ordinal, String digest, String state, Integer hint) {
            this.pageId = pageId;
            this.ordinal = ordinal;
            this.digest = digest;
            this.state = state;
            this.hint = hint;
        }
    }

    static final class Manifest {
        final int version;
        final List<Page> pages;
        final Integer totalPages;

        Manifest(int version, List<Page> pages, Integer totalPages) {
            this.version = version;
            this.pages = pages;
            this.totalPages = totalPages;
        }
    }

    static String normalizeTitle(String title, int maxStem) {
        String nfc = java.text.Normalizer.normalize(title, java.text.Normalizer.Form.NFC);
        StringBuilder builder = new StringBuilder();
        for (int i = 0; i < nfc.length(); i++) {
            char ch = nfc.charAt(i);
            int code = ch;
            if (ch == '<' || ch == '>' || ch == ':' || ch == '"' || ch == '/' || ch == '\\'
                    || ch == '|' || ch == '?' || ch == '*' || code < 0x20 || code == 0x7f) {
                builder.append('_');
            } else {
                builder.append(ch);
            }
        }
        String stem = builder.toString().trim();
        while (stem.endsWith(" ") || stem.endsWith(".")) {
            stem = stem.substring(0, stem.length() - 1);
        }
        if (stem.isEmpty()) stem = "_";
        if (stem.codePointCount(0, stem.length()) > maxStem) {
            int end = stem.offsetByCodePoints(0, maxStem);
            stem = stem.substring(0, end);
            while (stem.endsWith(" ") || stem.endsWith(".")) {
                stem = stem.substring(0, stem.length() - 1);
            }
            if (stem.isEmpty()) stem = "_";
        }
        if (RESERVED.contains(stem.toUpperCase(java.util.Locale.ROOT))) {
            stem = "_" + stem;
        }
        return stem;
    }

    // ------------------------------------------------------------ model
    static final class Model {
        final Map<?, ?> input;
        String error;
        String completeness = "none";
        String catalogStatus = "none";
        Boolean catalogOk;
        List<Chapter> catalog = new ArrayList<>();
        List<String> groupOrder = new ArrayList<>();
        Map<String, String> titles = new HashMap<>();
        String previewed = "";
        List<String> chapters = new ArrayList<>();
        Set<String> opened = new HashSet<>();
        Map<String, Manifest> manifests = new HashMap<>();
        Map<String, Map<String, String>> retained = new HashMap<>();
        Set<String> failedPages = new HashSet<>();
        int attempt = 1;
        Map<String, Integer> attemptsUsed = new HashMap<>();
        Map<String, Integer> pageAttempt = new HashMap<>();
        boolean closed;
        boolean interrupted;
        String crashedPhase;
        int publishCount;
        Set<String> published = new HashSet<>();
        List<String> indexActions = new ArrayList<>();
        boolean indexed;
        int visible;
        int stale;
        int pageRequests;
        Map<String, Integer> active = new HashMap<>();
        Set<String> cancelled = new HashSet<>();
        Map<String, Integer> schedAttempt = new HashMap<>();
        Map<String, Integer> backoff = new HashMap<>();
        List<String> written = new ArrayList<>();
        int peak;

        Model(Map<?, ?> input) {
            this.input = input;
        }

        String mode() {
            return str(get(get(input, "request"), "mode"));
        }

        int limit(String key) {
            return num(get(get(input, "limits"), key));
        }

        void fail(String code) {
            if (error == null) error = code;
        }

        // -- events --------------------------------------------------
        void onCatalog(Map<?, ?> event) {
            if (!bool(get(event, "ok"))) {
                catalogStatus = "unavailable";
                catalogOk = false;
                fail("catalog_unavailable");
                return;
            }
            catalogOk = true;
            groupOrder = new ArrayList<>();
            for (Object group : asList(get(event, "groupOrder"))) groupOrder.add(str(group));
            List<Chapter> source = new ArrayList<>();
            if (event.containsKey("chapterGeneration")) {
                Map<?, ?> gen = asMap(get(event, "chapterGeneration"));
                int count = num(get(gen, "count"));
                String prefix = str(get(gen, "idPrefix"));
                int digits = num(get(gen, "idDigits"));
                String group = str(get(gen, "groupId"));
                for (int i = 1; i <= count; i++) {
                    String formatted = prefix + String.format("%0" + digits + "d", i);
                    source.add(new Chapter(group, formatted, formatted, i));
                }
                if (groupOrder.isEmpty()) groupOrder.add(group);
            } else {
                for (Object raw : asList(get(event, "chapters"))) {
                    Map<?, ?> entry = asMap(raw);
                    source.add(new Chapter(
                        str(get(entry, "groupId")),
                        str(get(entry, "chapterId")),
                        str(get(entry, "title")),
                        num(get(entry, "order"))
                    ));
                }
            }
            List<Chapter> valid = new ArrayList<>();
            Set<String> seen = new HashSet<>();
            for (Chapter entry : source) {
                if (entry.chapterId.isEmpty()) continue;
                String identity = chapterKey(entry.groupId, entry.chapterId);
                if (!seen.add(identity)) continue;
                valid.add(entry);
            }
            Object declaredRaw = get(event, "declaredTotal");
            Object truncatedRaw = get(event, "truncated");
            boolean truncated = truncatedRaw != null && bool(truncatedRaw);
            if (truncated || (declaredRaw != null && valid.size() < num(declaredRaw))) {
                catalogStatus = "incomplete";
            } else {
                catalogStatus = "complete";
            }
            catalog = valid;
            for (Chapter entry : valid) {
                titles.put(chapterKey(entry.groupId, entry.chapterId), entry.title);
            }
            if (!chapters.isEmpty()) {
                Set<String> present = new HashSet<>();
                for (Chapter entry : valid) {
                    present.add(chapterKey(entry.groupId, entry.chapterId));
                }
                for (String selected : chapters) {
                    if (!present.contains(selected)) fail("identity_unclear");
                }
            }
        }

        void onPreview(Map<?, ?> event) {
            String key = chapterKey(str(get(event, "groupId")), str(get(event, "logicalKey")));
            if (titles.containsKey(key)) previewed = key;
        }

        void onSelect(Map<?, ?> event) {
            if (Boolean.FALSE.equals(catalogOk)) {
                fail("catalog_unavailable");
                return;
            }
            String scope = str(get(get(input, "request"), "scope"));
            if (scope.equals("book") && catalogStatus.equals("incomplete")) {
                fail("catalog_incomplete");
                return;
            }
            List<String> items = new ArrayList<>();
            for (Object raw : asList(get(event, "items"))) {
                Map<?, ?> item = asMap(raw);
                items.add(str(get(item, "groupId")) + "\u0000" + str(get(item, "logicalKey")));
            }
            if (scope.equals("book") && items.isEmpty()) {
                for (Chapter entry : catalog) {
                    items.add(entry.groupId + "\u0000" + entry.chapterId);
                }
            }
            Map<String, Chapter> index = new LinkedHashMap<>();
            for (Chapter entry : catalog) {
                index.put(chapterKey(entry.groupId, entry.chapterId), entry);
            }
            List<String> resolved = new ArrayList<>();
            for (String item : items) {
                String identity = item.replace('\u0000', '/');
                if (!index.containsKey(identity)) {
                    fail("chapter_not_in_catalog");
                    return;
                }
                resolved.add(identity);
            }
            if (resolved.isEmpty()) {
                chapters = new ArrayList<>();
                fail("empty_selection");
                return;
            }
            if (str(get(event, "order")).equals("explicit")) {
                chapters = resolved;
            } else {
                Map<String, Integer> rank = new HashMap<>();
                for (int i = 0; i < groupOrder.size(); i++) rank.put(groupOrder.get(i), i);
                final Map<String, Integer> rankCopy = rank;
                final Map<String, Chapter> indexCopy = index;
                List<String> ordered = new ArrayList<>(resolved);
                ordered.sort((left, right) -> {
                    Chapter a = indexCopy.get(left);
                    Chapter b = indexCopy.get(right);
                    int groupA = rankCopy.getOrDefault(a.groupId, rankCopy.size());
                    int groupB = rankCopy.getOrDefault(b.groupId, rankCopy.size());
                    if (groupA != groupB) return Integer.compare(groupA, groupB);
                    if (a.order != b.order) return Integer.compare(a.order, b.order);
                    return a.chapterId.compareTo(b.chapterId);
                });
                chapters = ordered;
            }
        }

        void onClear() {
            chapters = new ArrayList<>();
            if (!mode().equals("preview")) fail("empty_selection");
        }

        void onOpened(Map<?, ?> event) {
            if (error != null) return;
            String group = str(get(event, "groupId"));
            String key = chapterKey(group, str(get(event, "logicalKey")));
            if (!chapters.contains(key)) {
                fail("chapter_identity_mismatch");
                return;
            }
            Object responseRaw = get(event, "response");
            if (responseRaw == null) {
                fail("chapter_missing");
                return;
            }
            Map<?, ?> response = asMap(responseRaw);
            if (!bool(get(response, "ok"))) {
                fail("chapter_missing");
                return;
            }
            Map<?, ?> source = asMap(get(input, "source"));
            if (!str(get(response, "sourceId")).equals(str(get(source, "id")))
                    || !str(get(response, "workId")).equals(str(get(input, "workId")))
                    || !str(get(response, "groupId")).equals(group)
                    || !str(get(response, "logicalKey")).equals(str(get(event, "logicalKey")))) {
                fail("chapter_identity_mismatch");
                return;
            }
            opened.add(key);
        }

        List<Page> expandPages(Map<?, ?> event) {
            List<Page> pages = new ArrayList<>();
            if (event.containsKey("page_generation")) {
                Map<?, ?> gen = asMap(get(event, "page_generation"));
                int count = num(get(gen, "count"));
                String idPrefix = str(get(gen, "idPrefix"));
                int idDigits = num(get(gen, "idDigits"));
                String digestPrefix = str(get(gen, "digestPrefix"));
                int digestDigits = num(get(gen, "digestDigits"));
                Map<?, ?> digestOver = gen.containsKey("digestOverrides")
                    ? asMap(get(gen, "digestOverrides")) : Map.of();
                Map<?, ?> stateOver = gen.containsKey("stateOverrides")
                    ? asMap(get(gen, "stateOverrides")) : Map.of();
                for (int i = 1; i <= count; i++) {
                    String pageId = idPrefix + String.format("%0" + idDigits + "d", i);
                    String key = String.valueOf(i);
                    String digest = digestOver.containsKey(key)
                        ? str(get(digestOver, key))
                        : digestPrefix + String.format("%0" + digestDigits + "d", i);
                    String state = stateOver.containsKey(key) ? str(get(stateOver, key)) : "valid";
                    pages.add(new Page(pageId, i, digest, state, null));
                }
                return pages;
            }
            for (Object raw : asList(get(event, "pages"))) {
                Map<?, ?> item = asMap(raw);
                Object hintRaw = get(item, "orderHint");
                Integer hint = hintRaw == null ? null : num(hintRaw);
                Object digestRaw = get(item, "digest");
                pages.add(new Page(
                    str(get(item, "pageId")),
                    num(get(item, "ordinal")),
                    digestRaw == null ? null : str(digestRaw),
                    str(get(item, "state")),
                    hint
                ));
            }
            return pages;
        }

        void onPageList(Map<?, ?> event) {
            if (error != null || closed) return;
            String group = str(get(event, "groupId"));
            String key = chapterKey(group, str(get(event, "logicalKey")));
            if (!chapters.contains(key)) return;
            int version = num(get(event, "listVersion"));
            Manifest previous = manifests.get(key);
            if (previous != null && version <= previous.version) return;
            List<Page> pages = expandPages(event);
            Object totalRaw = get(event, "totalPages");
            Integer total = totalRaw == null ? null : num(totalRaw);
            if (pages.isEmpty()) {
                manifests.put(key, new Manifest(version, pages, total));
                completeness = "empty";
                fail("empty_pages");
                return;
            }
            Set<String> ids = new HashSet<>();
            for (Page page : pages) {
                if (!ids.add(page.pageId)) {
                    completeness = "conflict";
                    fail("duplicate_page");
                    return;
                }
            }
            int[] ordinals = new int[pages.size()];
            for (int i = 0; i < pages.size(); i++) ordinals[i] = pages.get(i).ordinal;
            Arrays.sort(ordinals);
            for (int i = 0; i < ordinals.length; i++) {
                if (ordinals[i] != i + 1) {
                    completeness = "conflict";
                    fail("page_index_gap");
                    return;
                }
            }
            boolean anyHint = false;
            boolean anyNullHint = false;
            Set<Integer> hintSet = new HashSet<>();
            boolean hintMismatch = false;
            for (Page page : pages) {
                if (page.hint != null) {
                    anyHint = true;
                    hintSet.add(page.hint);
                    if (page.hint != page.ordinal) hintMismatch = true;
                } else {
                    anyNullHint = true;
                }
            }
            if (anyHint && (anyNullHint || hintSet.size() != pages.size() || hintMismatch)) {
                completeness = "conflict";
                fail("page_order_conflict");
                return;
            }
            pages.sort(Comparator.comparingInt(page -> page.ordinal));
            String completenessNow;
            if (total == null) completenessNow = "manifest_only";
            else if (pages.size() < total) completenessNow = "missing_pages";
            else completenessNow = "complete";
            for (Page page : pages) {
                if (page.state.equals("empty")) {
                    completenessNow = total != null ? "missing_pages" : "manifest_only";
                }
            }
            if (previous != null && retained.containsKey(key)) {
                Map<String, Page> oldPages = new HashMap<>();
                for (Page page : previous.pages) oldPages.put(page.pageId, page);
                Map<String, String> oldRetained = retained.get(key);
                Map<String, String> newRetained = new HashMap<>();
                boolean unknown = false;
                for (Page page : pages) {
                    if (page.state.equals("empty")) continue;
                    if (!oldRetained.containsKey(page.pageId)) continue;
                    if (page.digest == null || !oldPages.containsKey(page.pageId)) {
                        unknown = true;
                    } else if (oldPages.get(page.pageId).digest.equals(oldRetained.get(page.pageId))
                            && oldRetained.get(page.pageId).equals(page.digest)) {
                        newRetained.put(page.pageId, oldRetained.get(page.pageId));
                    }
                }
                if (unknown) {
                    completenessNow = "conflict";
                    retained.put(key, new HashMap<>());
                    fail("identity_unclear");
                } else {
                    retained.put(key, newRetained);
                }
            }
            manifests.put(key, new Manifest(version, pages, total));
            completeness = completenessNow;
            if (completenessNow.equals("manifest_only")
                    && !bool(get(get(input, "request"), "acceptManifestOnly"))
                    && mode().equals("execute")) {
                fail("confirmation_required");
            }
        }

        void onPageVerified(Map<?, ?> event) {
            if (error != null || closed) return;
            String group = str(get(event, "groupId"));
            String key = chapterKey(group, str(get(event, "logicalKey")));
            Manifest manifest = manifests.get(key);
            if (manifest == null) return;
            String pageId = str(get(event, "pageId"));
            Page page = null;
            for (Page candidate : manifest.pages) {
                if (candidate.pageId.equals(pageId)) page = candidate;
            }
            if (page == null) return;
            Map<String, String> held = retained.computeIfAbsent(key, unused -> new HashMap<>());
            if (held.containsKey(pageId)) {
                stale++;
                return;
            }
            String slot = key + "\u0000" + pageId;
            int seen = pageAttempt.getOrDefault(slot, 0);
            int requestAttempt = num(get(event, "attempt"));
            if (requestAttempt != Math.max(seen + 1, attempt)) {
                stale++;
                return;
            }
            pageAttempt.put(slot, requestAttempt);
            pageRequests++;
            if (page.state.equals("empty")) return;
            int used = attemptsUsed.getOrDefault(slot, 0) + 1;
            attemptsUsed.put(slot, used);
            Object supplied = get(event, "digest");
            String digest = supplied == null ? null : str(supplied);
            if (page.digest != null && !page.digest.equals(digest)) {
                failedPages.add(slot);
                return;
            }
            held.put(pageId, digest);
        }

        void onPageFailed(Map<?, ?> event) {
            if (error != null || closed) return;
            String group = str(get(event, "groupId"));
            String key = chapterKey(group, str(get(event, "logicalKey")));
            Manifest manifest = manifests.get(key);
            if (manifest == null) return;
            String pageId = str(get(event, "pageId"));
            Page page = null;
            for (Page candidate : manifest.pages) {
                if (candidate.pageId.equals(pageId)) page = candidate;
            }
            if (page == null) return;
            Map<String, String> held = retained.computeIfAbsent(key, unused -> new HashMap<>());
            if (held.containsKey(pageId)) {
                stale++;
                return;
            }
            String slot = key + "\u0000" + pageId;
            int seen = pageAttempt.getOrDefault(slot, 0);
            int requestAttempt = num(get(event, "attempt"));
            if (requestAttempt != Math.max(seen + 1, attempt)) {
                stale++;
                return;
            }
            pageAttempt.put(slot, requestAttempt);
            pageRequests++;
            attemptsUsed.put(slot, attemptsUsed.getOrDefault(slot, 0) + 1);
            failedPages.add(slot);
        }

        void onPageBatch(Map<?, ?> event) {
            if (error != null || closed) return;
            String group = str(get(event, "groupId"));
            String key = chapterKey(group, str(get(event, "logicalKey")));
            Manifest manifest = manifests.get(key);
            if (manifest == null) return;
            if (num(get(event, "attempt")) != attempt) return;
            Map<String, String> held = retained.computeIfAbsent(key, unused -> new HashMap<>());
            int low = num(get(event, "fromOrdinal"));
            int high = num(get(event, "toOrdinal"));
            for (Page page : manifest.pages) {
                if (page.ordinal < low || page.ordinal > high) continue;
                if (page.state.equals("empty") || held.containsKey(page.pageId)) continue;
                held.put(page.pageId, page.digest);
                pageRequests++;
            }
        }

        void onComplete(Map<?, ?> event) {
            if (closed) return;
            if (num(get(event, "attempt")) != attempt) {
                stale++;
                return;
            }
            if (error != null) return;
            finalizePlan();
        }

        void onCancelRetry(Map<?, ?> event) {
            if (closed) return;
            if (num(get(event, "atAttempt")) != attempt) return;
            attempt++;
        }

        void onCrash(Map<?, ?> event) {
            if (closed || error != null) return;
            String phase = str(get(event, "phase"));
            crashedPhase = phase;
            interrupted = true;
            closed = true;
            attempt++;
            if (phase.equals("published_unindexed") || phase.equals("indexed")) {
                if (!chapters.isEmpty()) {
                    publishCount = chapters.size();
                    visible = chapters.size();
                }
                if (phase.equals("indexed")) {
                    indexed = true;
                    indexActions.add("index");
                    if (chapters.size() > 1) indexActions.add("index");
                }
            }
        }

        void onReopen(Map<?, ?> event) {
            closed = false;
            Object visibleRaw = get(event, "visible");
            boolean evidenceComplete = bool(get(event, "evidenceComplete"));
            boolean isIndexed = bool(get(event, "indexed"));
            if (visibleRaw != null) visible = Math.max(visible, 1);
            if (!chapters.isEmpty()
                    && ("published_unindexed".equals(crashedPhase) || "indexed".equals(crashedPhase))) {
                visible = chapters.size();
            }
            if (!evidenceComplete) {
                fail("manual_review");
                return;
            }
            if (visibleRaw == null) {
                if (isIndexed) fail("manual_review");
                return;
            }
            Map<?, ?> sheet = asMap(visibleRaw);
            if (!bool(get(sheet, "owned")) || !bool(get(sheet, "digestMatches"))) {
                fail("manual_review");
                return;
            }
            if (!isIndexed) {
                if (!chapters.isEmpty()
                        && ("published_unindexed".equals(crashedPhase)
                            || "indexed".equals(crashedPhase))) {
                    for (int i = 0; i < chapters.size(); i++) indexActions.add("index");
                } else {
                    indexActions.add("index");
                }
                indexed = true;
            }
            if (publishCount > 0) interrupted = false;
        }

        void onSchedStart(Map<?, ?> event) {
            if (error != null) return;
            String task = str(get(event, "taskId"));
            String pageId = str(get(event, "pageId"));
            int requestAttempt = num(get(event, "attempt"));
            int at = num(get(event, "at"));
            if (cancelled.contains(task)) return;
            if (at < backoff.getOrDefault(task, 0)) {
                fail("retry_too_early");
                return;
            }
            String slot = task + "\u0000" + pageId;
            if (requestAttempt <= schedAttempt.getOrDefault(slot, 0)) {
                stale++;
                return;
            }
            int activeTotal = 0;
            for (int count : active.values()) activeTotal += count;
            active.put(task, active.getOrDefault(task, 0) + 1);
            int now = 0;
            for (int count : active.values()) now += count;
            peak = Math.max(peak, now);
            if (activeTotal + 1 > limit("sourceInFlight")) {
                fail("concurrency_violation");
                return;
            }
            schedAttempt.put(slot, requestAttempt);
        }

        void onSchedEnd(Map<?, ?> event) {
            String task = str(get(event, "taskId"));
            String pageId = str(get(event, "pageId"));
            if (active.getOrDefault(task, 0) > 0) active.put(task, active.get(task) - 1);
            if (cancelled.contains(task)) {
                stale++;
                return;
            }
            String slot = task + "\u0000" + pageId;
            if (num(get(event, "attempt")) != schedAttempt.getOrDefault(slot, 0)) {
                stale++;
                return;
            }
            String outcome = str(get(event, "outcome"));
            if (outcome.equals("ok")) {
                written.add(task + "#" + pageId);
            } else if (outcome.equals("rate_limited")) {
                Object delayRaw = get(event, "retryAfterMs");
                int delay = delayRaw == null ? limit("baseBackoffMs") : num(delayRaw);
                backoff.put(task, num(get(event, "at")) + delay);
            }
        }

        void onCancelTask(Map<?, ?> event) {
            String task = str(get(event, "taskId"));
            cancelled.add(task);
            active.put(task, 0);
        }

        // -- finalize -------------------------------------------------
        void finalizePlan() {
            int maxRetries = limit("maxRetries");
            for (String key : chapters) {
                Manifest manifest = manifests.get(key);
                if (manifest == null) {
                    fail("empty_pages");
                    continue;
                }
                if (manifest.pages.isEmpty()) {
                    fail("empty_pages");
                    continue;
                }
                if (manifest.totalPages != null && manifest.pages.size() < manifest.totalPages) {
                    fail("missing_pages");
                    continue;
                }
                boolean emptySeen = false;
                for (Page page : manifest.pages) {
                    if (page.state.equals("empty")) emptySeen = true;
                }
                if (emptySeen) {
                    fail("missing_pages");
                    continue;
                }
                Map<String, String> held = retained.computeIfAbsent(key, unused -> new HashMap<>());
                boolean anyMissing = false;
                boolean exhausted = false;
                for (Page page : manifest.pages) {
                    if (held.containsKey(page.pageId)) continue;
                    anyMissing = true;
                    String slot = key + "\u0000" + page.pageId;
                    if (attemptsUsed.getOrDefault(slot, 0) > maxRetries) exhausted = true;
                }
                if (anyMissing) {
                    fail(exhausted ? "retry_exhausted" : "missing_pages");
                    continue;
                }
                if (published.contains(key)) continue;
                published.add(key);
                publishCount++;
                indexActions.add("index");
                visible++;
            }
            if (error == null) interrupted = false;
        }

        // -- result ---------------------------------------------------
        List<Map<String, Object>> outputs() {
            Set<String> used = new HashSet<>();
            for (Object raw : asList(get(get(input, "output"), "existingNames"))) {
                used.add(str(raw).toLowerCase(java.util.Locale.ROOT));
            }
            int maxStem = num(get(get(input, "output"), "maxStemCodepoints"));
            List<Map<String, Object>> rows = new ArrayList<>();
            for (String key : chapters) {
                String title = titles.get(key);
                if (title == null) {
                    int slash = key.indexOf('/');
                    title = slash < 0 ? key : key.substring(slash + 1);
                }
                String stem = normalizeTitle(title, maxStem);
                String name = stem + ".cbz";
                if (used.contains(name.toLowerCase(java.util.Locale.ROOT))) {
                    int number = 2;
                    while (used.contains((stem + " (" + number + ").cbz")
                            .toLowerCase(java.util.Locale.ROOT))) number++;
                    name = stem + " (" + number + ").cbz";
                }
                used.add(name.toLowerCase(java.util.Locale.ROOT));
                Map<String, Object> row = new LinkedHashMap<>();
                row.put("chapter", key);
                row.put("name", name);
                rows.add(row);
            }
            return rows;
        }

        Map<String, Object> result() {
            if (error == null && !mode().equals("preview") && !catalogStatus.equals("none")
                    && chapters.isEmpty()) {
                error = "empty_selection";
            }
            String decision;
            String code;
            if (error != null) {
                decision = "reject";
                code = error;
            } else if (interrupted) {
                decision = "reject";
                code = "interrupted";
            } else {
                decision = "accept";
                code = "ok";
            }
            List<String> pages = new ArrayList<>();
            List<String> retainedPages = new ArrayList<>();
            List<String> refetch = new ArrayList<>();
            for (String key : chapters) {
                Manifest manifest = manifests.get(key);
                if (manifest == null) continue;
                Map<String, String> held = retained.getOrDefault(key, Map.of());
                for (Page page : manifest.pages) {
                    String entry = pageKey(key, page.ordinal, page.pageId);
                    pages.add(entry);
                    if (held.containsKey(page.pageId)) {
                        retainedPages.add(entry);
                    } else if (failedPages.contains(key + "\u0000" + page.pageId)) {
                        refetch.add(entry);
                    }
                }
            }
            Map<String, Object> out = new LinkedHashMap<>();
            out.put("planId", str(get(get(input, "request"), "planId")));
            out.put("decision", decision);
            out.put("code", code);
            out.put("completeness", completeness);
            out.put("catalogStatus", catalogStatus);
            out.put("chapters", new ArrayList<>(chapters));
            out.put("previewed", previewed);
            out.put("pages", pages);
            out.put("retainedPages", retainedPages);
            out.put("refetchPages", refetch);
            out.put("pageRequests", pageRequests);
            out.put("publishCount", publishCount);
            out.put("indexActions", new ArrayList<>(indexActions));
            out.put("outputs", outputs());
            out.put("peakConcurrency", peak);
            out.put("staleIgnored", stale);
            out.put("writtenPages", new ArrayList<>(written));
            out.put("visibleProducts", visible);
            out.put("targetRef", str(get(get(input, "output"), "targetRef")));
            return out;
        }
    }

    // ------------------------------------------------------------ gate
    static String preflight(Map<?, ?> inp) {
        Map<?, ?> auth = asMap(get(inp, "auth"));
        if (!bool(get(auth, "downloadAllowed"))) return "download_forbidden";
        if (!str(get(auth, "authorization")).equals("valid")) return "authorization_required";
        if (compareSemver(str(get(auth, "pluginVersion")),
                str(get(auth, "minPluginVersion"))) < 0) {
            return "version_unsupported";
        }
        if (compareSemver(str(get(auth, "hostVersion")),
                str(get(auth, "minHostVersion"))) < 0) {
            return "version_unsupported";
        }
        Set<String> known = Set.of("catalog", "chapter_list", "page_fetch");
        for (Object raw : asList(get(auth, "requiredCapabilities"))) {
            String capability = str(raw);
            if (!known.contains(capability)) return "unsupported_requirement";
        }
        return null;
    }

    static Map<String, Object> compute(Map<?, ?> inp, List<?> events) {
        String gate = preflight(inp);
        if (gate != null) {
            Model blocked = new Model(inp);
            blocked.error = gate;
            return blocked.result();
        }
        Model model = new Model(inp);
        for (Object raw : events) {
            Map<?, ?> event = asMap(raw);
            String kind = str(get(event, "kind"));
            switch (kind) {
                case "catalog": model.onCatalog(event); break;
                case "preview_click": model.onPreview(event); break;
                case "select": model.onSelect(event); break;
                case "clear_selection": model.onClear(); break;
                case "chapter_opened": model.onOpened(event); break;
                case "page_list": model.onPageList(event); break;
                case "page_verified": model.onPageVerified(event); break;
                case "page_failed": model.onPageFailed(event); break;
                case "page_batch_verified": model.onPageBatch(event); break;
                case "complete": model.onComplete(event); break;
                case "cancel_retry": model.onCancelRetry(event); break;
                case "crash": model.onCrash(event); break;
                case "reopen": model.onReopen(event); break;
                case "schedule_start": model.onSchedStart(event); break;
                case "schedule_end": model.onSchedEnd(event); break;
                case "cancel_task": model.onCancelTask(event); break;
                default: throw new IllegalArgumentException("unknown event kind");
            }
        }
        return model.result();
    }

    // ------------------------------------------------------------ entry
    static Map<String, Object> workItem(Object raw) throws FrameError {
        Map<?, ?> item = asMap(raw);
        String tag = str(get(item, "tag"));
        Map<?, ?> input = asMap(get(item, "input"));
        List<?> events = asList(get(item, "events"));
        return compute(input, events);
    }

    public static void main(String[] args) throws Exception {
        byte[] stdin = System.in.readAllBytes();
        Reader reader = new Reader(stdin);
        Writer writer = new Writer();
        Object root = reader.value();
        if (!reader.done()) throw new FrameError();
        Map<?, ?> request = asMap(root);
        Object itemsRaw = get(request, "items");
        List<?> items = asList(itemsRaw);
        List<Object> results = new ArrayList<>();
        for (Object raw : items) {
            Map<?, ?> item = asMap(raw);
            String tag = str(get(item, "tag"));
            Map<String, Object> result = workItem(raw);
            Map<String, Object> row = new LinkedHashMap<>();
            row.put("tag", tag);
            row.put("result", result);
            results.add(row);
        }
        Map<String, Object> envelope = new LinkedHashMap<>();
        envelope.put("results", results);
        writer.value(envelope);
        System.out.write(writer.bytes());
        System.out.flush();
    }
}
