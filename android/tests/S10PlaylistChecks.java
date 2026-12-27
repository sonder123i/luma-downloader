package app.link.mobile;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

/** Pure-JVM assertions for playlist entries, selection, output specs and incremental plans. */
public final class S10PlaylistChecks {
    private static int passed;

    private S10PlaylistChecks() {}

    private static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
        passed++;
    }

    private static Map<String, Long> sizes(Long mp4, Long m4a, Long mp3) {
        Map<String, Long> map = new LinkedHashMap<>();
        map.put("mp4", mp4);
        map.put("m4a", m4a);
        map.put("mp3", mp3);
        return map;
    }

    private static MediaPlaylistPlan.Entry entry(String id, String title, boolean available,
                                                  Map<String, Long> sizes) {
        return new MediaPlaylistPlan.Entry(id, title, 120L,
                "https://www.youtube.com/watch?v=" + id, available, sizes);
    }

    private static MediaPlaylistPlan.Entry entry(String id, String title, boolean available) {
        return entry(id, title, available, sizes(10_000_000L, null, 3_000_000L));
    }

    private static List<String> ids(MediaPlaylistPlan.PlanSummary summary) {
        List<String> out = new ArrayList<>();
        for (MediaPlaylistPlan.OutputSpec spec : summary.toFetch) out.add(spec.entry.entryId);
        return out;
    }

    private static boolean safeFilename(String name) {
        if (name == null || name.isEmpty() || name.length() > 125) return false;
        if (name.startsWith(".") || name.endsWith(".") || name.endsWith(" ")) return false;
        for (int i = 0; i < name.length(); i++) {
            char c = name.charAt(i);
            if (c == '\\' || c == '/' || c == ':' || c == '*' || c == '?' || c == '"'
                    || c == '<' || c == '>' || c == '|' || c < 0x20 || c == 0x7f) return false;
        }
        return true;
    }

    private static void paginationAndDefensiveCopies() {
        Map<String, Long> inputSizes = sizes(1000L, 200L, 300L);
        MediaPlaylistPlan.Entry first = entry("v1", " 第一集 ", true, inputSizes);
        inputSizes.put("mp4", 999L);
        check(first.estimatedBytesFor(MediaPlaylistPlan.FormatChoice.VIDEO_MP4) == 1000L,
                "entry defensively copies estimated-byte map");
        boolean mapImmutable = false;
        try {
            first.estimatedBytesByFormat.put("mp4", 1L);
        } catch (UnsupportedOperationException expected) {
            mapImmutable = true;
        }
        check(mapImmutable, "estimated-byte map immutable");
        check("第一集".equals(first.title) && "v1".equals(first.entryId), "entry fields normalized");
        boolean rejected = false;
        try {
            new MediaPlaylistPlan.Entry(" ", "t", 0, "https://example.test/v", true, null);
        } catch (IllegalArgumentException expected) {
            rejected = true;
        }
        check(rejected, "blank entryId rejected");
        rejected = false;
        try {
            new MediaPlaylistPlan.Entry("v", "t", -2, "https://example.test/v", true, null);
        } catch (IllegalArgumentException expected) {
            rejected = true;
        }
        check(rejected, "duration below -1 rejected");
        rejected = false;
        try {
            new MediaPlaylistPlan.Entry("v", "t", 0, "http://example.test/v", true, null);
        } catch (IllegalArgumentException expected) {
            rejected = true;
        }
        check(rejected, "non-https webpageUrl rejected");
        rejected = false;
        try {
            new MediaPlaylistPlan.Entry("v", "t", 0, "https://u:p@example.test/v", true, null);
        } catch (IllegalArgumentException expected) {
            rejected = true;
        }
        check(rejected, "userinfo webpageUrl rejected");

        MediaPlaylistPlan.PlaylistSession session = new MediaPlaylistPlan.PlaylistSession();
        long token = session.beginLoad();
        check(token > 0, "beginLoad returns positive token");
        check(session.applyIfCurrent(token, List.of(
                first,
                entry("v2", "第二集", true, sizes(2000L, 400L, 500L)),
                entry("v3", "第三集", true, sizes(3000L, 600L, 700L))), "PL-1"), "first page applied");
        check(session.applyIfCurrent(token, List.of(
                entry("v2", "第二集-更新", true, sizes(2500L, 450L, 550L)),
                entry("v4", "第四集", true, sizes(4000L, 800L, 900L))), "PL-1"), "second page applied");
        List<MediaPlaylistPlan.Entry> rows = session.entries();
        check(rows.size() == 4, "dedup keeps unique ids across pages");
        check("v1".equals(rows.get(0).entryId) && "v2".equals(rows.get(1).entryId)
                && "v3".equals(rows.get(2).entryId) && "v4".equals(rows.get(3).entryId),
                "pagination dedup preserves order");
        check("第二集-更新".equals(rows.get(1).title), "duplicate id updates metadata in place");
        check("PL-1".equals(session.sourceListId()), "source list id tracked");
        boolean listImmutable = false;
        try {
            rows.add(entry("x", "x", true));
        } catch (UnsupportedOperationException expected) {
            listImmutable = true;
        }
        check(listImmutable, "entries() list immutable");
    }

    private static void selectionAndUnavailable() {
        MediaPlaylistPlan.PlaylistSession session = new MediaPlaylistPlan.PlaylistSession();
        session.upsertPage(Arrays.asList(
                entry("a1", "一", true),
                entry("a2", "二", true),
                entry("a3", "三", true),
                entry("a4", "四", false)), "PL-SEL");
        check(session.setSelected("a4", true) == false, "cannot select unavailable");
        check(session.selectAllAvailable() == 3, "select all available only");
        check(!session.isSelected("a4") && session.selectedCount() == 3, "selection state after selectAll");
        session.clearSelection();
        check(session.selectedEntriesInOrder().isEmpty() && !session.canSubmit(),
                "clearSelection does not auto-select first row");
        check(session.selectedCount() == 0, "selected count cleared");

        session.setSelected("a1", true);
        session.setSelected("a2", true);
        session.setSelected("a3", true);
        int changed = session.invertVisible(List.of("a2", "a4", "missing"));
        check(changed == 1, "invertVisible toggles existing available visible only");
        check(!session.isSelected("a2") && session.isSelected("a1") && session.isSelected("a3"),
                "invert visible does not touch hidden entries or unavailable");
        session.clearSelection();
        session.setSelected("a1", true);
        session.setSelected("a3", true);
        session.invertVisible(List.of("a1", "a3"));
        check(session.selectedEntriesInOrder().isEmpty(), "visible subset invert can clear selection");

        session.selectAllAvailable();
        session.upsertPage(List.of(
                entry("a2", "二-不可用", false),
                entry("a3", "三", true)), "PL-SEL");
        check(session.removedUnavailableCount() == 1, "selected becoming unavailable increments count");
        check(!session.isSelected("a2") && !session.selectedEntriesInOrder().contains(session.entries().get(1)),
                "unavailable entry removed from selection");
        check(session.entries().size() == 4, "metadata update does not add duplicate row");
        session.setSelected("a2", true);
        session.upsertPage(List.of(entry("a2", "二-恢复", true)), "PL-SEL");
        check(session.setSelected("a2", true), "restored available entry can be selected again");
        check(session.removedUnavailableCount() == 1, "removed count stays cumulative");

        session.clearSelection();
        check(!session.canSubmit(), "canSubmit false after clear");
        session.selectAllAvailable();
        session.setFormatChoice(MediaPlaylistPlan.FormatChoice.AUDIO_MP3);
        check(session.formatChoice() == MediaPlaylistPlan.FormatChoice.AUDIO_MP3, "format choice stored");
    }

    private static void lateCallbacksAndInvalidate() {
        MediaPlaylistPlan.PlaylistSession session = new MediaPlaylistPlan.PlaylistSession();
        check(!session.applyIfCurrent(0, List.of(entry("x", "x", true)), "LIST"), "zero token rejected");
        long load1 = session.beginLoad();
        check(session.applyIfCurrent(load1,
                List.of(entry("old1", "旧一", true), entry("old2", "旧二", true)), "LIST-A"),
                "first load accepted");
        session.selectAllAvailable();
        check(session.canSubmit(), "old list selected");

        long load2 = session.beginLoad();
        check(load2 > load1, "beginLoad increments token");
        check(!session.applyIfCurrent(load1,
                List.of(entry("late", "迟到", true)), "LIST-B"),
                "stale token late response rejected");
        check(session.entries().size() == 2 && "old1".equals(session.entries().get(0).entryId),
                "stale response wrote no entries");
        check("LIST-A".equals(session.sourceListId()) && session.canSubmit(),
                "stale response left source and selection untouched");

        long invalidToken = session.invalidate();
        check(!session.canSubmit() && session.selectedEntriesInOrder().isEmpty(),
                "invalidate clears selection");
        check(!session.applyIfCurrent(load2, List.of(entry("late2", "迟到2", true)), "LIST-B"),
                "token invalidated before apply is rejected");
        long load3 = session.beginLoad();
        check(load3 > invalidToken, "beginLoad after invalidate creates newer token");
        check(session.applyIfCurrent(load3,
                List.of(entry("new1", "新一", true)), "LIST-B"),
                "current token with new source accepted");
        check(session.entries().size() == 1 && "new1".equals(session.entries().get(0).entryId),
                "switching source replaces old playlist rows");
        check(!session.canSubmit(), "new source starts with empty selection");
        check(session.applyIfCurrent(load2, List.of(entry("late3", "迟到3", true)), "LIST-B") == false,
                "older token still rejected after new source load");
    }

    private static void outputSpecsAndFilenames() {
        MediaPlaylistPlan.Entry plural = entry("v1", "A/B:C*?\"<>| 标题", true,
                sizes(10_000_000L, null, 3_000_000L));
        MediaPlaylistPlan.OutputSpec mp4 = MediaPlaylistPlan.outputSpec(
                plural, MediaPlaylistPlan.FormatChoice.VIDEO_MP4);
        MediaPlaylistPlan.OutputSpec best = MediaPlaylistPlan.outputSpec(
                plural, MediaPlaylistPlan.FormatChoice.VIDEO_BEST);
        MediaPlaylistPlan.OutputSpec m4a = MediaPlaylistPlan.outputSpec(
                plural, MediaPlaylistPlan.FormatChoice.AUDIO_M4A);
        MediaPlaylistPlan.OutputSpec mp3 = MediaPlaylistPlan.outputSpec(
                plural, MediaPlaylistPlan.FormatChoice.AUDIO_MP3);
        check(mp4.fileName().endsWith(".mp4") && best.fileName().endsWith(".mp4")
                && m4a.fileName().endsWith(".m4a") && mp3.fileName().endsWith(".mp3"),
                "all four format suffixes");
        check(mp4.fileName().equals("v1_A_B_C_标题.mp4"), "illegal filename chars cleaned and collapsed");
        check(safeFilename(mp4.fileName()) && safeFilename(m4a.fileName()), "generated filenames safe");
        check(mp4.estimatedBytesOrNull() != null && mp4.estimatedBytesOrNull() == 10_000_000L,
                "video mp4 estimate uses mp4 key");
        check(best.estimatedBytesOrNull() != null && best.estimatedBytesOrNull() == 10_000_000L,
                "VIDEO_BEST falls back to mp4 estimate key");
        check(m4a.estimatedBytesOrNull() == null && "待定".equals(m4a.sizeLabel()),
                "null estimate is unknown, label 待定");
        check(mp3.estimatedBytesOrNull() != null && mp3.estimatedBytesOrNull() == 3_000_000L,
                "mp3 estimate uses mp3 key");
        check(!mp3.sizeLabel().equals("待定") && !mp3.sizeLabel().equals("0 B"), "known size label");
        check(mp4.qualityLabel().contains("MP4") && best.qualityLabel().contains("最佳")
                && m4a.qualityLabel().contains("不转码") && mp3.qualityLabel().contains("转码"),
                "mode descriptions used as default quality labels");
        check(m4a.mode.isAudio() && mp3.mode.isAudio() && !mp4.mode.isAudio(), "audio mode classification");

        MediaPlaylistPlan.Entry noMap = entry("v-null-title", null, true, null);
        MediaPlaylistPlan.OutputSpec noMapMp4 = MediaPlaylistPlan.outputSpec(
                noMap, MediaPlaylistPlan.FormatChoice.VIDEO_MP4);
        check("v-null-title.mp4".equals(noMapMp4.fileName()), "null title uses entryId as filename body");
        check(noMapMp4.estimatedBytesOrNull() == null && "待定".equals(noMapMp4.sizeLabel()),
                "missing map estimate is unknown");
        MediaPlaylistPlan.OutputSpec explicit = MediaPlaylistPlan.outputSpec(
                plural, MediaPlaylistPlan.FormatChoice.AUDIO_MP3, "  128K  ", 1234L);
        check("128K".equals(explicit.qualityLabel()) && explicit.sizeLabel().equals("1.2 KB"),
                "explicit quality label and known size label");
        MediaPlaylistPlan.OutputSpec zeroSize = MediaPlaylistPlan.outputSpec(
                plural, MediaPlaylistPlan.FormatChoice.AUDIO_MP3, null, 0L);
        check("待定".equals(zeroSize.sizeLabel()), "zero estimate never displays 0 B");
        check(zeroSize.qualityLabel().equals(MediaPlaylistPlan.FormatChoice.AUDIO_MP3.description()),
                "blank quality label falls back to mode description");

        MediaPlaylistPlan.Entry longTitle = entry("long-id", "标题".repeat(200), true);
        MediaPlaylistPlan.OutputSpec longSpec = MediaPlaylistPlan.outputSpec(
                longTitle, MediaPlaylistPlan.FormatChoice.VIDEO_MP4);
        check(longSpec.fileName().startsWith("long-id_") && safeFilename(longSpec.fileName()),
                "long title filename bounded and safe");
        MediaPlaylistPlan.Entry reserved = entry("CON", null, true);
        check(MediaPlaylistPlan.outputSpec(reserved, MediaPlaylistPlan.FormatChoice.VIDEO_MP4)
                .fileName().equals("_CON.mp4"), "reserved Windows device name guarded");
        for (String reservedId : new String[]{"con", "Prn", "AUX", "nul", "COM1", "lpt9", "CON.mp4"}) {
            MediaPlaylistPlan.OutputSpec reservedSpec = MediaPlaylistPlan.outputSpec(
                    entry(reservedId, null, true), MediaPlaylistPlan.FormatChoice.VIDEO_MP4);
            check(reservedSpec.fileName().startsWith("_") && safeFilename(reservedSpec.fileName()),
                    "reserved Windows device name guarded case-insensitively: " + reservedId);
        }
        check(MediaPlaylistPlan.outputSpec(entry("CON.txt", null, true),
                MediaPlaylistPlan.FormatChoice.VIDEO_MP4).fileName().equals("_CON.txt.mp4"),
                "reserved device stem with extension guarded");
        check(MediaPlaylistPlan.outputSpec(entry("v1", "CON", true),
                MediaPlaylistPlan.FormatChoice.VIDEO_MP4).fileName().equals("v1_CON.mp4"),
                "non-reserved prefixed title remains unchanged");
        MediaPlaylistPlan.Entry traversal = entry("id/with:bad*chars", "../..\\evil\n", true);
        MediaPlaylistPlan.OutputSpec traversalSpec = MediaPlaylistPlan.outputSpec(
                traversal, MediaPlaylistPlan.FormatChoice.AUDIO_M4A);
        check(safeFilename(traversalSpec.fileName())
                && !traversalSpec.fileName().contains("..")
                && traversalSpec.fileName().startsWith("id_with_bad_chars_"),
                "path traversal chars stripped from id and title");

        Map<String, Long> explicitKeys = new LinkedHashMap<>();
        explicitKeys.put("VIDEO_BEST", 8_000_000L);
        explicitKeys.put("mp4", 2_000_000L);
        MediaPlaylistPlan.Entry keyed = entry("k1", "keyed", true, explicitKeys);
        check(keyed.estimatedBytesFor(MediaPlaylistPlan.FormatChoice.VIDEO_BEST) == 8_000_000L,
                "explicit mode key preferred over fallback format key");
    }

    private static void incrementalPlans() {
        MediaPlaylistPlan.PlaylistSession session = new MediaPlaylistPlan.PlaylistSession(
                Set.of("e2", "e4"), Set.of("e1", "e3"));
        session.upsertPage(List.of(
                entry("e1", "一", true),
                entry("e2", "二", true),
                entry("e3", "三", true),
                entry("e4", "四", false),
                entry("e5", "五", true)), "PLAN");
        session.selectAllAvailable();
        check(session.selectedCount() == 4, "plan setup selected four available rows");
        session.setFormatChoice(MediaPlaylistPlan.FormatChoice.VIDEO_MP4);

        MediaPlaylistPlan.PlanSummary failedOnly = session.planIncremental(false, Set.of("e1", "e3", "e4"));
        check(ids(failedOnly).equals(List.of("e1", "e3")), "failed-only plan keeps order and selected failed");
        check(failedOnly.toFetch.size() == 2 && failedOnly.skippedCompletedCount == 0
                && failedOnly.skippedUnavailableCount == 1, "failed-only counts");
        check(failedOnly.toFetch.get(0).entry.entryId.equals("e1")
                && failedOnly.toFetch.get(0).mode == MediaPlaylistPlan.FormatChoice.VIDEO_MP4,
                "failed-only output specs use session format");

        MediaPlaylistPlan.PlanSummary normal = session.planIncremental(false, null);
        check(ids(normal).equals(List.of("e1", "e3", "e5")), "normal incremental skips completed e2");
        check(normal.toFetch.size() == 3 && normal.skippedCompletedCount == 1
                && normal.skippedUnavailableCount == 1, "normal incremental counts");

        MediaPlaylistPlan.PlanSummary includeCompleted = session.planIncremental(true, null);
        check(ids(includeCompleted).equals(List.of("e1", "e2", "e3", "e5")),
                "include-completed plan re-fetches completed selected rows");
        check(includeCompleted.toFetch.size() == 4 && includeCompleted.skippedCompletedCount == 0
                && includeCompleted.skippedUnavailableCount == 1, "include-completed counts");

        MediaPlaylistPlan.PlanSummary audioPlan = session.planIncremental(true, null,
                MediaPlaylistPlan.FormatChoice.AUDIO_MP3);
        check(audioPlan.toFetch.size() == 4
                && audioPlan.toFetch.get(0).fileName().endsWith(".mp3")
                && audioPlan.toFetch.get(0).mode == MediaPlaylistPlan.FormatChoice.AUDIO_MP3,
                "planIncremental can override output mode");

        session.clearSelection();
        session.setSelected("e5", true);
        session.setSelected("e1", true);
        check(ids(session.planIncremental(false, null)).equals(List.of("e1", "e5")),
                "plan order follows playlist order rather than click order");

        MediaPlaylistPlan.PlaylistSession emptyFilter = new MediaPlaylistPlan.PlaylistSession(
                Collections.emptySet(), Collections.emptySet());
        emptyFilter.upsertPage(List.of(entry("z1", "z", true)), "Z");
        emptyFilter.selectAllAvailable();
        check(emptyFilter.planIncremental(false, Collections.emptySet()).toFetch.isEmpty(),
                "empty failed-only filter fetches nothing");
        check(emptyFilter.alreadyCompletedIds().isEmpty() && emptyFilter.failedIds().isEmpty(),
                "session incremental sets readable");
    }

    public static void main(String[] args) {
        paginationAndDefensiveCopies();
        selectionAndUnavailable();
        lateCallbacksAndInvalidate();
        outputSpecsAndFilenames();
        incrementalPlans();
        System.out.println("PASS " + passed + " S10PlaylistChecks");
    }
}
