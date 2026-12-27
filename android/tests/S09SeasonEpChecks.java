package app.link.mobile;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Set;

/** Pure-JVM assertions for PGC season episode identity, canonical order, selection and plans. */
public final class S09SeasonEpChecks {
    private static final long SEASON = 1001L;
    private static final long OTHER_SEASON = 2002L;
    private static int passed;

    private S09SeasonEpChecks() {}

    private interface Call {
        void run() throws Exception;
    }

    private static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
        passed++;
    }

    private static void expectIllegalArgument(Call call, String label) {
        try {
            call.run();
        } catch (IllegalArgumentException expected) {
            check(expected.getMessage() != null && !expected.getMessage().trim().isEmpty(),
                    label + " has message");
            return;
        } catch (Exception other) {
            throw new AssertionError(label + " threw unexpected " + other, other);
        }
        throw new AssertionError(label + " did not throw");
    }

    private static BiliSeasonEpPlan.Ep main(long season, long epId, long cid, String title, int no,
                                             boolean restricted) {
        return new BiliSeasonEpPlan.Ep(season, epId, cid, title, "第" + no + "话", null,
                no, BiliSeasonEpPlan.Kind.MAIN, restricted, null);
    }

    private static BiliSeasonEpPlan.Ep special(long season, long epId, long cid, String title,
                                               BiliSeasonEpPlan.Kind kind, boolean restricted) {
        return new BiliSeasonEpPlan.Ep(season, epId, cid, title, null,
                kind == BiliSeasonEpPlan.Kind.SP ? "特典" : null, 0, kind, restricted, null);
    }

    private static List<Long> planEpIds(List<BiliSeasonEpPlan.DownloadItem> plan) {
        List<Long> out = new ArrayList<>();
        for (BiliSeasonEpPlan.DownloadItem item : plan) out.add(item.epId);
        return out;
    }

    private static List<Long> planCids(List<BiliSeasonEpPlan.DownloadItem> plan) {
        List<Long> out = new ArrayList<>();
        for (BiliSeasonEpPlan.DownloadItem item : plan) out.add(item.cid);
        return out;
    }

    private static BiliSeasonEpPlan.Ep find(List<BiliSeasonEpPlan.Ep> eps, long epId) {
        for (BiliSeasonEpPlan.Ep ep : eps) if (ep.epId == epId) return ep;
        return null;
    }

    private static void sortingAndIdentity() {
        BiliSeasonEpPlan.Ep m1 = main(SEASON, 101, 1101, "1", 1, false);
        BiliSeasonEpPlan.Ep m2 = main(SEASON, 102, 1102, "2", 2, false);
        BiliSeasonEpPlan.Ep m3 = main(SEASON, 103, 1103, "3", 3, false);
        BiliSeasonEpPlan.Ep m4 = main(SEASON, 104, 1104, "4", 4, false);
        BiliSeasonEpPlan.Ep m5 = main(SEASON, 105, 1105, "5", 5, false);
        BiliSeasonEpPlan.Ep sp1 = special(SEASON, 201, 1201, "SP1", BiliSeasonEpPlan.Kind.SP, false);
        BiliSeasonEpPlan.Ep sp2 = special(SEASON, 202, 1202, "SP2", BiliSeasonEpPlan.Kind.SP, false);
        BiliSeasonEpPlan.Ep other = special(SEASON, 305, 1305, "特典", BiliSeasonEpPlan.Kind.OTHER, false);
        BiliSeasonEpPlan.Ep preview = special(SEASON, 300, 1300, "先导片", BiliSeasonEpPlan.Kind.PREVIEW, false);
        List<BiliSeasonEpPlan.Ep> mixed = List.of(preview, m5, sp2, m2, other, sp1, m4, m1, m3);
        List<BiliSeasonEpPlan.Ep> sorted = BiliSeasonEpPlan.sortCanonical(mixed);
        List<Long> ids = new ArrayList<>();
        for (BiliSeasonEpPlan.Ep ep : sorted) ids.add(ep.epId);
        check(ids.equals(List.of(101L, 102L, 103L, 104L, 105L, 201L, 202L, 305L, 300L)),
                "canonical order MAIN by episodeNo then SP then OTHER then PREVIEW");
        check(sorted.get(0).stableKey().equals("1001:101")
                && sorted.get(0).downloadIdentity().equals("1001:101:1101"),
                "stable and download identities");
        check(m1.episodeNo() == 1 && sp1.episodeNo() == 0
                && sp1.kind() == BiliSeasonEpPlan.Kind.SP && preview.kind() == BiliSeasonEpPlan.Kind.PREVIEW,
                "main/SP/PREVIEW metadata");
        boolean immutable = false;
        try {
            sorted.add(m1);
        } catch (UnsupportedOperationException expected) {
            immutable = true;
        }
        check(immutable, "sortCanonical returns immutable list");
        check(BiliSeasonEpPlan.sortCanonical(null).isEmpty(), "null sort input returns empty");

        BiliSeasonEpPlan.Ep v1old = main(SEASON, 101, 1101, "1-旧", 1, false);
        BiliSeasonEpPlan.Ep v1new = main(SEASON, 101, 1201, "1-新", 1, false);
        BiliSeasonEpPlan.Ep v2low = main(SEASON, 102, 1102, "2", 2, false);
        BiliSeasonEpPlan.Ep v2highRestricted = main(SEASON, 102, 1302, "2-高cid受限", 2, true);
        List<BiliSeasonEpPlan.Ep> pageA = List.of(v1old, v2low);
        List<BiliSeasonEpPlan.Ep> pageB = List.of(v1new, v2highRestricted);
        List<BiliSeasonEpPlan.Ep> asc = BiliSeasonEpPlan.sortCanonical(concat(pageA, pageB));
        List<BiliSeasonEpPlan.Ep> desc = BiliSeasonEpPlan.sortCanonical(concat(pageB, pageA));
        check(asc.size() == 2 && desc.size() == 2, "duplicate epId deduped");
        check(find(asc, 101).cid == 1201L && find(asc, 101).title.equals("1-新")
                && find(desc, 101).cid == 1201L && find(desc, 101).title.equals("1-新"),
                "same epId non-restricted prefers larger cid regardless order");
        check(find(asc, 102).cid == 1102L && find(desc, 102).cid == 1102L
                && !find(asc, 102).restricted && !find(desc, 102).restricted,
                "same epId prefers non-restricted over larger restricted cid");
        for (int i = 0; i < asc.size(); i++) {
            check(asc.get(i).cid == desc.get(i).cid && asc.get(i).title.equals(desc.get(i).title),
                    "reversed duplicate pages converge at index " + i);
        }

        BiliSeasonEpPlan.Ep foreignSameEpId = main(OTHER_SEASON, 101, 2201, "他季1", 1, false);
        List<BiliSeasonEpPlan.Ep> cross = BiliSeasonEpPlan.sortCanonical(
                List.of(v1old, foreignSameEpId, v2low));
        check(cross.size() == 3 && find(cross, 101) != null,
                "same epId across different seasonId is not merged");
        check(cross.stream().anyMatch(e -> e.stableKey().equals("1001:101"))
                && cross.stream().anyMatch(e -> e.stableKey().equals("2002:101")),
                "stableKey includes seasonId");

        BiliSeasonEpPlan.Ep needVip = new BiliSeasonEpPlan.Ep(SEASON, 106, 1106, "6",
                null, "会员", 6, BiliSeasonEpPlan.Kind.MAIN, false, " needVip ");
        BiliSeasonEpPlan.Ep needLogin = new BiliSeasonEpPlan.Ep(SEASON, 204, 1204, "SP限制",
                null, null, 0, BiliSeasonEpPlan.Kind.SP, false, "needLogin");
        check(needVip.restricted && needVip.needsVip() && "needVip".equals(needVip.restrictionCode()),
                "needVip restriction code implies restricted");
        check(needLogin.restricted && needLogin.needsLogin(), "needLogin implies restricted");
    }

    private static <T> List<T> concat(List<T> a, List<T> b) {
        List<T> out = new ArrayList<>(a);
        out.addAll(b);
        return out;
    }

    private static List<BiliSeasonEpPlan.Ep> seasonPage() {
        return List.of(
                special(SEASON, 300, 1300, "先导片", BiliSeasonEpPlan.Kind.PREVIEW, false),
                special(SEASON, 201, 1201, "SP1", BiliSeasonEpPlan.Kind.SP, false),
                main(SEASON, 104, 1104, "4", 4, false),
                main(SEASON, 101, 1101, "1", 1, false),
                special(SEASON, 305, 1305, "特典", BiliSeasonEpPlan.Kind.OTHER, false),
                main(SEASON, 105, 1105, "5", 5, false),
                special(SEASON, 202, 1202, "SP2", BiliSeasonEpPlan.Kind.SP, false),
                main(SEASON, 102, 1102, "2", 2, false),
                main(SEASON, 103, 1103, "3", 3, false));
    }

    private static void selectionRangeAndPlan() {
        BiliSeasonEpPlan.SeasonSelection session = new BiliSeasonEpPlan.SeasonSelection(SEASON);
        long token = session.beginRequest();
        check(session.applyPage(token, seasonPage(), SEASON), "current page applied");
        check(session.size() == 9 && session.episodes().get(0).epId == 101L,
                "session stores canonical sorted episodes");
        check(!session.canSubmit() && session.selectedEpIds().isEmpty(), "empty selection cannot submit");

        StringBuilder error = new StringBuilder("stale");
        check(session.selectRangeByCanonicalPosition("1-3", error), "range 1-3 accepted");
        check(error.length() == 0, "valid range clears error output");
        check(session.selectedEpIds().equals(Set.of(101L, 102L, 103L)),
                "range 1-3 selects only MAIN episodes 1..3, not SP/PREVIEW");
        List<BiliSeasonEpPlan.DownloadItem> plan = session.toDownloadPlan();
        check(planEpIds(plan).equals(List.of(101L, 102L, 103L))
                && planCids(plan).equals(List.of(1101L, 1102L, 1103L)),
                "download plan maps each MAIN epId to exact cid");
        check(plan.get(0).stableKey.equals("1001:101")
                && plan.get(0).downloadIdentity.equals("1001:101:1101")
                && plan.get(0).seasonId == SEASON, "download plan identity fields");

        session.clear();
        check(session.selectedEpIds().isEmpty() && !session.canSubmit(), "clear empties selection");
        check(session.undo() && session.selectedEpIds().equals(Set.of(101L, 102L, 103L))
                && session.canSubmit(), "undo restores selection before clear");

        check(session.selectRangeByCanonicalPosition("1,3,5", error), "non-contiguous range accepted");
        List<BiliSeasonEpPlan.DownloadItem> nonContiguous = session.toDownloadPlan();
        check(planEpIds(nonContiguous).equals(List.of(101L, 103L, 105L))
                && planCids(nonContiguous).equals(List.of(1101L, 1103L, 1105L)),
                "non-contiguous three episodes keep epId/cid correspondence");

        String[] badRanges = {"", "  ", "abc", "1-", "-1", "0", "1,,2", "3-1", "1-99", "1-3,99", "1-2-3"};
        for (String bad : badRanges) {
            StringBuilder err = new StringBuilder("old");
            boolean accepted = session.selectRangeByCanonicalPosition(bad, err);
            check(!accepted && err.length() > 0 && !err.toString().equals("old"),
                    "invalid range rejected with message: " + bad);
            check(session.selectedEpIds().equals(Set.of(101L, 103L, 105L)),
                    "invalid range leaves selection untouched: " + bad);
        }
        StringBuilder err = new StringBuilder("old");
        check(!session.selectRangeByCanonicalPosition(null, err) && err.length() > 0,
                "null range rejected with message");
        check(session.selectedEpIds().equals(Set.of(101L, 103L, 105L)),
                "null range leaves selection untouched");

        check(session.selectRangeByCanonicalPosition(" 1 - 3 ", error) && error.length() == 0,
                "spaces around range accepted");
        check(session.selectedEpIds().equals(Set.of(101L, 102L, 103L)),
                "valid range replaces selection atomically");
        boolean selectedImmutable = false;
        try {
            session.selectedEpIds().add(101L);
        } catch (UnsupportedOperationException expected) {
            selectedImmutable = true;
        }
        check(selectedImmutable, "selectedEpIds immutable");
        boolean planImmutable = false;
        try {
            session.toDownloadPlan().add(plan.get(0));
        } catch (UnsupportedOperationException expected) {
            planImmutable = true;
        }
        check(planImmutable, "download plan immutable");

        session.setSelected(103, false);
        check(!session.selectedEpIds().contains(103L) && session.selectedEpIds().contains(102L),
                "setSelected(false) removes one episode");
        session.clear();
        check(!session.canSubmit(), "canSubmit false after second clear");
        check(session.undo() && session.selectedEpIds().equals(Set.of(101L, 102L)),
                "undo restores set before second clear");
    }

    private static void restrictedAndRefresh() {
        BiliSeasonEpPlan.Ep restrictedFlag = main(SEASON, 106, 1106, "6", 6, true);
        BiliSeasonEpPlan.Ep restrictedCode = new BiliSeasonEpPlan.Ep(SEASON, 204, 1204, "SP限制",
                null, null, 0, BiliSeasonEpPlan.Kind.SP, false, "needLogin");
        List<BiliSeasonEpPlan.Ep> page = concat(seasonPage(), List.of(restrictedFlag, restrictedCode));
        BiliSeasonEpPlan.SeasonSelection session = new BiliSeasonEpPlan.SeasonSelection(SEASON);
        long token = session.beginRequest();
        check(session.applyPage(token, page, SEASON), "restricted page applied");
        check(!session.isSelectable(106) && !session.isSelectable(204), "restricted rows not selectable");
        check(!session.setSelected(106, true) && !session.setSelected(204, true),
                "restricted rows reject selection");
        check(!session.selectedEpIds().contains(106L) && !session.selectedEpIds().contains(204L),
                "restricted rows never enter selection");
        check(session.setSelected(101, true) && session.setSelected(102, true)
                && session.setSelected(103, true), "select three available rows");
        check(session.selectedEpIds().equals(Set.of(101L, 102L, 103L)), "three rows selected");

        long refreshToken = session.beginRequest();
        BiliSeasonEpPlan.Ep ep102Restricted = main(SEASON, 102, 1102, "2", 2, true);
        check(session.applyPage(refreshToken, List.of(ep102Restricted), SEASON),
                "same-cid restricted refresh applied");
        check(session.removedRestrictedCount() == 1, "auto-removal counted once");
        check(session.selectedEpIds().equals(Set.of(101L, 103L)), "restricted epId removed from selection");
        check(!session.isSelectable(102) && !session.toDownloadPlan().stream()
                .anyMatch(item -> item.epId == 102L), "download plan excludes restricted row");
        check(!session.setSelected(102, true), "cannot reselect restricted row");

        long restoreToken = session.beginRequest();
        BiliSeasonEpPlan.Ep ep102Restored = main(SEASON, 102, 1102, "2", 2, false);
        check(session.applyPage(restoreToken, List.of(ep102Restored), SEASON),
                "same-cid access restore applied");
        check(session.isSelectable(102), "restored row selectable again");
        check(session.selectedEpIds().equals(Set.of(101L, 103L)),
                "restored row is not auto-selected");
        check(session.setSelected(102, true) && session.selectedEpIds().contains(102L),
                "restored row can be selected");
        check(session.removedRestrictedCount() == 1, "removedRestrictedCount stays cumulative");
    }

    private static void tokenForeignAndOrderIndependence() {
        BiliSeasonEpPlan.SeasonSelection oldSeason = new BiliSeasonEpPlan.SeasonSelection(OTHER_SEASON);
        long oldToken = oldSeason.beginRequest();
        check(oldSeason.applyPage(oldToken,
                List.of(main(OTHER_SEASON, 101, 2201, "他季1", 1, false)), OTHER_SEASON),
                "old season page applied");
        BiliSeasonEpPlan.SeasonSelection newSeason = new BiliSeasonEpPlan.SeasonSelection(3003L);
        long newToken = newSeason.beginRequest();
        check(newToken != oldToken, "request tokens do not collide across season sessions");
        check(!newSeason.applyPage(oldToken,
                List.of(main(OTHER_SEASON, 101, 2201, "他季迟到", 1, false)), 3003L),
                "old season token rejected by new season selection");
        check(newSeason.episodes().isEmpty(), "stale cross-season callback wrote nothing");
        check(!newSeason.applyPage(newToken,
                List.of(main(OTHER_SEASON, 101, 2201, "错季页", 1, false)), OTHER_SEASON),
                "page season mismatch rejected");
        check(newSeason.episodes().isEmpty() && newSeason.ignoredForeignCount() == 0,
                "page season mismatch leaves state untouched");

        BiliSeasonEpPlan.SeasonSelection session = new BiliSeasonEpPlan.SeasonSelection(SEASON);
        long tokenA = session.beginRequest();
        List<BiliSeasonEpPlan.Ep> pageA = List.of(
                main(SEASON, 101, 1101, "1", 1, false),
                main(OTHER_SEASON, 101, 2201, "他季101", 1, false));
        check(session.applyPage(tokenA, pageA, SEASON), "current page with foreign row accepted");
        check(session.ignoredForeignCount() == 1 && session.episodes().size() == 1,
                "foreign season row ignored and counted");
        check(session.episodes().get(0).stableKey().equals("1001:101"),
                "same epId foreign season did not overwrite current season");

        long tokenB = session.beginRequest();
        check(!session.applyPage(tokenA, List.of(main(SEASON, 102, 1102, "迟到2", 2, false)), SEASON),
                "stale same-season token rejected");
        check(session.episodes().size() == 1, "stale callback wrote no row");
        check(session.applyPage(tokenB, List.of(main(SEASON, 102, 1102, "2", 2, false)), SEASON),
                "new token accepted");
        check(session.episodes().size() == 2, "new token merged row");

        List<BiliSeasonEpPlan.Ep> ascA = List.of(
                main(SEASON, 101, 1101, "1-旧", 1, false),
                main(SEASON, 102, 1102, "2", 2, false));
        List<BiliSeasonEpPlan.Ep> ascB = List.of(
                main(SEASON, 101, 1201, "1-新", 1, false),
                main(SEASON, 102, 1302, "2-受限", 2, true));
        BiliSeasonEpPlan.SeasonSelection forward = new BiliSeasonEpPlan.SeasonSelection(SEASON);
        long tf = forward.beginRequest();
        forward.applyPage(tf, ascA, SEASON);
        forward.applyPage(tf, ascB, SEASON);
        BiliSeasonEpPlan.SeasonSelection reverse = new BiliSeasonEpPlan.SeasonSelection(SEASON);
        long tr = reverse.beginRequest();
        reverse.applyPage(tr, ascB, SEASON);
        reverse.applyPage(tr, ascA, SEASON);
        check(find(forward.episodes(), 101).cid == 1201L
                && find(reverse.episodes(), 101).cid == 1201L
                && find(forward.episodes(), 102).cid == 1102L
                && find(reverse.episodes(), 102).cid == 1102L,
                "duplicate pages converge independently of arrival order");
        forward.setSelected(101, true);
        reverse.setSelected(101, true);
        check(forward.toDownloadPlan().get(0).downloadIdentity.equals(
                reverse.toDownloadPlan().get(0).downloadIdentity),
                "arrival order does not change download cid");

        BiliSeasonEpPlan.SeasonSelection capped = new BiliSeasonEpPlan.SeasonSelection(SEASON);
        long tc = capped.beginRequest();
        capped.applyPage(tc, List.of(main(SEASON, 101, 1101, "1", 1, false)), SEASON);
        for (int i = 0; i < 25; i++) {
            capped.setSelected(101, true);
            capped.setSelected(101, false);
        }
        check(capped.undoDepth() <= 20, "undo snapshot stack bounded to 20");
    }

    private static void validation() {
        expectIllegalArgument(() -> new BiliSeasonEpPlan.SeasonSelection(0L),
                "non-positive season selection rejected");
        expectIllegalArgument(() -> new BiliSeasonEpPlan.Ep(0L, 1, 1, "1", null, null, 1,
                BiliSeasonEpPlan.Kind.MAIN, false), "non-positive seasonId rejected");
        expectIllegalArgument(() -> new BiliSeasonEpPlan.Ep(1L, 0, 1, "1", null, null, 1,
                BiliSeasonEpPlan.Kind.MAIN, false), "non-positive epId rejected");
        expectIllegalArgument(() -> new BiliSeasonEpPlan.Ep(1L, 1, 0, "1", null, null, 1,
                BiliSeasonEpPlan.Kind.MAIN, false), "non-positive cid rejected");
        expectIllegalArgument(() -> new BiliSeasonEpPlan.Ep(1L, 1, 1, " ", null, null, 1,
                BiliSeasonEpPlan.Kind.MAIN, false), "blank title rejected");
        expectIllegalArgument(() -> new BiliSeasonEpPlan.Ep(1L, 1, 1, "1", null, null, 0,
                BiliSeasonEpPlan.Kind.MAIN, false), "MAIN zero episodeNo rejected");
        expectIllegalArgument(() -> new BiliSeasonEpPlan.Ep(1L, 1, 1, "1", null, null, 1,
                null, false), "null kind rejected");

        BiliSeasonEpPlan.Ep special = new BiliSeasonEpPlan.Ep(1L, 2, 3, " SP ", " 副标题 ",
                " 限免 ", 0, BiliSeasonEpPlan.Kind.SP, false, null);
        check("SP".equals(special.title) && "副标题".equals(special.longTitle)
                && "限免".equals(special.badge) && special.episodeNo == 0
                && !special.restricted, "non-main zero episodeNo and trimmed metadata accepted");
        check(special.stableKey().equals("1:2") && special.downloadIdentity().equals("1:2:3"),
                "identity formatting");
    }

    public static void main(String[] args) {
        sortingAndIdentity();
        selectionRangeAndPlan();
        restrictedAndRefresh();
        tokenForeignAndOrderIndependence();
        validation();
        System.out.println("PASS " + passed + " S09SeasonEpChecks");
    }
}
