package app.link.mobile;

import java.util.*;

final class BiliSelectionChecks {
    private static int checks;
    private static void check(boolean ok, String msg) {
        checks++;
        if (!ok) throw new AssertionError(msg);
    }

    private static BiliMultiSelect.Resolved item(long cid, int q) {
        return new BiliMultiSelect.Resolved("https://fixture.invalid/" + cid, null, "p" + cid,
                q, false, cid, "synthetic", "fixture-" + cid);
    }

    private static void retryChecks(List<Long> cids, List<Integer> numbers) {
        Set<Long> all = new LinkedHashSet<>(cids);
        var first = BiliMultiSelect.preview(all, cids, numbers);
        Set<Long> tail = new LinkedHashSet<>(all);
        tail.removeAll(first.batch);
        var unavailable = BiliMultiSelect.planBatch(first.batch, cids, 80, BiliSelectionChecks::item, key -> true);
        var blocked = new BiliMultiSelect.Submission(first.batch, 80);
        blocked.dispatch(unavailable, () -> true, r -> { throw new AssertionError("blocked started"); });
        check(blocked.restored(tail).equals(all) && blocked.added() == 0, "all blocked retain all");
        var prior = blocked.triedAfter(first, true);
        var next = BiliMultiSelect.preview(all, cids, numbers, prior);
        check(next.batch.equals(tail) && next.deferred() == 50, "blocked prefix starved later parts");
        check(next.labels.get(0).equals("P51") && next.labels.get(9).equals("P60"), "next labels");
        check(!next.matches(first), "stale confirmation accepted");
        check(BiliMultiSelect.summary(all, cids, cids).actionLabel(all, prior).contains("本批 10 集"),
                "button must agree with preview");
        var second = new BiliMultiSelect.Submission(next.batch, 80);
        check(second.triedAfter(next, false).equals(prior), "cancelled second batch lost progress");
        check(second.triedAfter(next, true).isEmpty(), "all blocked cannot begin a new pass");
        Set<Long> changed = new LinkedHashSet<>(all);
        changed.remove(1060L);
        check(!BiliMultiSelect.preview(changed, cids, numbers, prior).batch.contains(1060L), "uncheck revived");
        check(BiliMultiSelect.preview(first.batch, cids, numbers, prior).batch.equals(first.batch),
                "explicit retry after unchecking tail");

        var mixed = BiliMultiSelect.planBatch(first.batch, cids, 80, (cid, q) -> {
            if (cid == 1001L) throw new java.net.SocketTimeoutException();
            return item(cid, q);
        }, key -> key.equals("id:fixture-1002"));
        mixed.toEnqueue.add(0, item(1003L, 80));
        mixed.toEnqueue.add(0, item(1060L, 80));
        var partial = new BiliMultiSelect.Submission(first.batch, 80);
        List<Long> starts = new ArrayList<>();
        Set<Long> accepted = new LinkedHashSet<>();
        boolean[] active = {true};
        try {
            partial.dispatch(mixed, () -> active[0], r -> {
                starts.add(r.cid);
                if (r.cid == 1003L) return false;
                if (r.cid == 1004L) throw new java.io.IOException();
                if (r.cid == 1006L) active[0] = false; // cancellation during successful start
                return accepted.add(r.cid);
            });
            throw new AssertionError("lost cancellation");
        } catch (java.util.concurrent.CancellationException expected) {}
        check(starts.equals(List.of(1003L, 1004L, 1005L, 1006L)), "duplicate or out of scope service call");
        check(partial.added() == 2 && accepted.equals(Set.of(1005L, 1006L)), "lost in-flight receipt");
        var retained = partial.restored(tail);
        check(retained.size() == 58 && Collections.disjoint(retained, accepted), "accepted CIDs reselected");
        check(retained.containsAll(tail) && retained.containsAll(Set.of(1001L,1002L,1003L,1004L)), "lost failures");
        var tried = partial.triedAfter(first, false);
        check(tried.isEmpty(), "cancel must not advance full batch");
        for (int pass = 0; pass < 2; pass++) {
            var p = BiliMultiSelect.preview(retained, cids, numbers, tried);
            check(Collections.disjoint(accepted, p.batch), "retry repeated successful submission");
            var submit = new BiliMultiSelect.Submission(p.batch, 80);
            var plan = BiliMultiSelect.planBatch(p.batch, cids, 80, BiliSelectionChecks::item, null);
            submit.dispatch(plan, () -> true, r -> {
                if (!accepted.add(r.cid)) throw new AssertionError("duplicate start");
                return true;
            });
            retained.removeAll(p.batch);
            retained = submit.restored(retained);
            tried = submit.triedAfter(p, true);
        }
        check(retained.isEmpty() && accepted.equals(all), "two retry confirmations cover 60 exactly once");
        var never = new BiliMultiSelect.Submission(first.batch, 80);
        try {
            never.dispatch(mixed, () -> false, r -> { throw new AssertionError("cancelled start"); });
            throw new AssertionError("cancel before dispatch ignored");
        } catch (java.util.concurrent.CancellationException expected) {}
        check(never.restored(tail).equals(all), "early cancellation lost selection");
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

        var preview = BiliMultiSelect.preview(allSel, cids, numbers);
        check(preview != null && preview.batch.size() == 50 && preview.deferred() == 10, "50+10 split");
        check(preview.labels.get(49).equals("P50") && !preview.batch.contains(1051L), "first batch boundary");
        check(BiliMultiSelect.summary(allSel, cids, visCids).actionLabel().contains("余 10 集"), "deferred count");
        check(BiliMultiSelect.summary(sel, cids, List.of(1008L, 1008L)).hiddenSelectedCount == 2,
                "duplicate visible row counted twice");
        Set<Long> changed = new LinkedHashSet<>(allSel);
        changed.remove(1060L);
        check(!preview.matches(BiliMultiSelect.preview(changed, cids, numbers)), "changed deferred selection");
        var reordered = new ArrayList<>(cids);
        Collections.swap(reordered, 0, 1);
        check(!preview.matches(BiliMultiSelect.preview(allSel, reordered, numbers)), "order changed");
        var renumbered = new ArrayList<>(numbers);
        renumbered.set(59, 99);
        check(!preview.matches(BiliMultiSelect.preview(allSel, cids, renumbered)), "page changed");
        check(preview.matches(BiliMultiSelect.preview(new HashSet<>(allSel), cids, numbers)), "stable preview");
        check(BiliMultiSelect.preview(stale, cids, numbers) == null, "missing selected CID");
        check(BiliMultiSelect.preview(Set.of(1L), List.of(1L, 1L), List.of(1, 2)) == null, "ambiguous CID");
        check(BiliMultiSelect.preview(Set.of(1L), List.of(1L, 2L), List.of(1, 1)) == null, "ambiguous page");
        check(BiliMultiSelect.preview(Set.of(1L), List.of(1L), List.of(0)) == null, "invalid page");
        var rest = new LinkedHashSet<>(allSel);
        rest.removeAll(preview.batch);
        var second = BiliMultiSelect.preview(rest, cids, numbers);
        check(second.batch.size() == 10 && second.labels.get(0).equals("P51") && second.deferred() == 0, "second batch");
        var sparse = BiliMultiSelect.parseRangeSpec("P2-P5，5,8,8", Set.of(), List.of(2L, 5L), List.of(2, 5));
        check(sparse.cids.equals(List.of(2L, 5L)) && sparse.ignoredOutOfRange.equals(List.of(3, 4, 8)), "sparse repeats");
        check(!BiliMultiSelect.parseRangeSpec("PP1-P2", sel, cids, numbers).ok, "double P");
        check(!BiliMultiSelect.parseRangeSpec("1".repeat(121), sel, cids, numbers).ok, "long input");
        check(!BiliMultiSelect.parseRangeSpec("1" + " ".repeat(119) + ",2", sel, cids, numbers).ok,
                "valid prefix silently accepted");
        check(!BiliMultiSelect.parseRangeSpec("1", sel, List.of(1L, 2L), List.of(1, 1)).ok, "duplicate page");
        retryChecks(cids, numbers);
        System.out.println("BiliSelectionChecks: all passed (" + checks + ")");
    }
}
