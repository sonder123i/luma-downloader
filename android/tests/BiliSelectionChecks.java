package app.link.mobile;

import java.util.*;

final class BiliSelectionChecks {
    private static void check(boolean ok, String msg) {
        if (!ok) throw new AssertionError(msg);
    }

    public static void main(String[] args) {
        List<Long> cids = new ArrayList<>();
        List<Integer> numbers = new ArrayList<>();
        List<String> titles = new ArrayList<>();
        for (int i = 1; i <= 60; i++) {
            cids.add(1000L + i); numbers.add(i); titles.add(i == 8 ? "特别篇 终局" : "普通章节 " + i);
        }

        // 1. Default selection is empty: preview index is never implicitly selected.
        Set<Long> sel = Collections.emptySet();
        check(BiliMultiSelect.summary(sel, cids, cids).selectedCount == 0, "default unchecked");
        check(BiliMultiSelect.summary(sel, cids, cids).label().equals("已勾选 0 集"), "default label");

        // 2. A11-013: check part #2, #8, #60 out of order; expansion is in episode order.
        for (int idx : new int[]{59, 7, 1}) sel = BiliMultiSelect.toggle(sel, cids.get(idx), true);
        check(sel.size() == 3, "three selected");
        List<Long> ordered = BiliMultiSelect.orderedSelectedCids(sel, cids);
        check(ordered.equals(Arrays.asList(1002L, 1008L, 1060L)), "ordered by episode");

        // Re-toggling does not duplicate.
        sel = BiliMultiSelect.toggle(sel, 1008L, true);
        check(sel.size() == 3 && BiliMultiSelect.orderedSelectedCids(sel, cids).size() == 3, "dedupe");

        // 3. A11-014: filter "特别篇" hides #2 and #60; both remain selected and hidden count = 2.
        List<Integer> visIdx = BiliMultiSelect.filterIndices(cids, numbers, titles, "特别篇");
        check(visIdx.size() == 1 && visIdx.get(0) == 7, "title filter");
        List<Long> visCids = new ArrayList<>();
        for (int i : visIdx) visCids.add(cids.get(i));
        BiliMultiSelect.Summary sum = BiliMultiSelect.summary(sel, cids, visCids);
        check(sum.selectedCount == 3 && sum.visibleSelectedCount == 1 && sum.hiddenSelectedCount == 2, "hidden count");
        check(sum.label().contains("3 集") && sum.label().contains("2 集被筛选隐藏"), "explicit hidden label");
        check(sum.visibleAllSelected, "only visible item #8 is checked so visibleAllSelected is true");

        // Select-all-visible on filtered view must NOT select all 60 or touch hidden items.
        Set<Long> afterVisToggle = BiliMultiSelect.toggleVisible(sel, visCids, false);
        check(afterVisToggle.size() == 2 && afterVisToggle.contains(1002L) && afterVisToggle.contains(1060L)
            && !afterVisToggle.contains(1008L), "uncheck visible keeps hidden");

        // Filter by part number forms.
        check(BiliMultiSelect.filterIndices(cids, numbers, titles, "2").equals(List.of(1)), "filter number 2");
        check(BiliMultiSelect.filterIndices(cids, numbers, titles, "P2").equals(List.of(1)), "filter P2");
        check(BiliMultiSelect.filterIndices(cids, numbers, titles, "2").size() == 1, "P2 exact not P20");
        check(BiliMultiSelect.filterIndices(cids, numbers, titles, "  60 ").equals(List.of(59)), "trim filter");

        // Empty filter shows all and visibleAllSelected is true only when every visible cid is checked.
        List<Long> allVisCids = cids;
        Set<Long> selTwo = BiliMultiSelect.toggleVisible(Collections.emptySet(), List.of(1001L, 1002L), true);
        check(BiliMultiSelect.summary(selTwo, cids, List.of(1001L, 1002L)).visibleAllSelected, "all visible checked");
        check(!BiliMultiSelect.summary(selTwo, cids, allVisCids).visibleAllSelected, "not all visible");

        // Prune stale cids from an older parse.
        Set<Long> stale = new HashSet<>(Arrays.asList(1002L, 99999L));
        check(BiliMultiSelect.prune(stale, cids).equals(Set.of(1002L)), "prune stale");

        // Batch cap enforced deterministically.
        Set<Long> allSel = BiliMultiSelect.toggleVisible(Collections.emptySet(), cids, true);
        check(BiliMultiSelect.orderedSelectedCids(allSel, cids).size() == BiliMultiSelect.MAX_BATCH, "batch cap 50");

        // 4. Batch plan: confirm resolves ONLY selected cids (hidden #2/#60 plus visible #8 still all selected -> 3 items).
        int[] fetchCalls = {0};
        List<Long> fetchedOrder = new ArrayList<>();
        BiliMultiSelect.BatchPlan bp = BiliMultiSelect.planBatch(sel, cids, 80,
            (cid, q) -> {
                fetchCalls[0]++; fetchedOrder.add(cid);
                if (cid == 1008L) return null; // simulate #8 stream fetch failed -> skipped, others still added
                return new BiliMultiSelect.Resolved("https://upos.example/video_" + cid + ".m4s", null, "part-" + cid, q, false);
            },
            key -> key.startsWith("part-1060"));
        check(fetchCalls[0] == 3, "only selected cids resolved even when filtered to 1 item, got " + fetchCalls[0]);
        check(fetchedOrder.equals(List.of(1002L, 1008L, 1060L)), "resolution in episode order");
        check(bp.toEnqueue.size() == 1 && bp.skippedInvalid == 1 && bp.skippedAlreadyBlocked == 1, "skip counting");
        check(BiliMultiSelect.summaryText(bp).equals("已加入 1 集，跳过 2 集（已存在或地址不可用）"), "summary text");

        // 5. Duplicate cids in allCids input (corrupted list) are never enqueued twice; unselected cids are never fetched.
        fetchCalls[0] = 0;
        List<Long> dupCids = List.of(1002L, 1002L, 1005L, 1060L);
        Set<Long> twoPicks = Set.of(1002L, 1005L);
        BiliMultiSelect.BatchPlan bp2 = BiliMultiSelect.planBatch(twoPicks, dupCids, 64,
            (cid, q) -> { fetchCalls[0]++; return new BiliMultiSelect.Resolved("https://upos.example/" + cid, null, "p" + cid, q, false); }, null);
        check(fetchCalls[0] == 2 && bp2.toEnqueue.size() == 2, "unselected & duplicate protection");

        // 6. Cap of 50 per confirmation even if 60 selected.
        BiliMultiSelect.BatchPlan capped = BiliMultiSelect.planBatch(allSel, cids, 64,
            (cid, q) -> new BiliMultiSelect.Resolved("https://upos.example/" + cid, null, "p" + cid, q, false), null);
        check(capped.toEnqueue.size() == BiliMultiSelect.MAX_BATCH, "plan cap 50");


        // 7. Range spec parsing: "1-3,8" and "P1-P3，8" select exact pages; invalid specs leave selection unchanged.
        Set<Long> before = Set.of(1008L);
        BiliMultiSelect.RangeParse rp = BiliMultiSelect.parseRangeSpec("1-3,8", before, cids, numbers);
        check(rp.ok, "range spec valid");
        check(BiliMultiSelect.selectionAfterRange(before, rp).equals(Set.of(1001L, 1002L, 1003L, 1008L)), "range merge 1-3,8");
        BiliMultiSelect.RangeParse rp2 = BiliMultiSelect.parseRangeSpec(" P1-P3，8 ", before, cids, numbers);
        check(rp2.ok && BiliMultiSelect.selectionAfterRange(before, rp2).size() == 4, "chinese comma and P prefix");
        for (String bad : new String[]{"", "abc", "3-1", "1-", "0", "-5", "1,,2", "1-9999", "1.5"}) {
            BiliMultiSelect.RangeParse badRp = BiliMultiSelect.parseRangeSpec(bad, before, cids, numbers);
            check(!badRp.ok, "must reject bad range: " + bad);
            check(BiliMultiSelect.selectionAfterRange(before, badRp).equals(before), "bad range must not mutate selection");
        }
        BiliMultiSelect.RangeParse outRp = BiliMultiSelect.parseRangeSpec("2,999", before, cids, numbers);
        check(outRp.ok && outRp.ignoredOutOfRange.equals(List.of(999))
            && BiliMultiSelect.selectionAfterRange(before, outRp).contains(1002L), "out of range ignored with notice");

        // 8. Quality fallback counting: requested 80, #2 returns 64 (fallback), #60 returns 80 (exact).
        Set<Long> twoQ = Set.of(1002L, 1060L);
        BiliMultiSelect.BatchPlan qb = BiliMultiSelect.planBatch(twoQ, cids, 80,
            (cid, q) -> new BiliMultiSelect.Resolved("https://upos.example/" + cid, null, "p" + cid,
                cid == 1002L ? 64 : 80, false), null);
        check(qb.qualityFallbacks == 1 && qb.toEnqueue.size() == 2, "quality fallback counted");
        check(BiliMultiSelect.summaryText(qb).contains("1 集按实际可用画质下载"), "fallback summary explicit");

        // 9. Preview labels never come from preview index, only from selected set in canonical order.
        check(BiliMultiSelect.previewLabels(Set.of(1060L, 1002L), cids, numbers).equals(List.of("P2", "P60")), "preview labels ordered");

        System.out.println("BiliSelectionChecks: all passed");
    }
}
