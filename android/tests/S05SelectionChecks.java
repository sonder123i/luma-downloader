package app.link.mobile;

import java.util.ArrayList;
import java.util.List;

public final class S05SelectionChecks {
    private static void check(boolean ok, String message) {
        if (!ok) throw new AssertionError(message);
    }

    private static BiliSelectionSession.Episode row(String work, long cid, int page) {
        return new BiliSelectionSession.Episode(work, cid, page, "同名");
    }

    private static void selection() {
        BiliSelectionSession s = new BiliSelectionSession();
        check(!s.canSubmit() && !s.undo() && s.hiddenSelectedCount() == 0, "empty session");
        check(!s.applyResult(s.requestToken(), List.of()), "no request yet");
        check(s.applyResult(s.beginRequest(), List.of()) && s.visibleRows().isEmpty(), "empty page");
        check(s.selectRange("1").errorItem == 1 && s.backToList() == null, "empty selection");
        List<BiliSelectionSession.Episode> all = new ArrayList<>();
        for (int i = 1; i <= 60; i++) {
            all.add(new BiliSelectionSession.Episode("BVabc", 1000L + i, i,
                    i == 8 || i == 58 ? "特别篇" : "普通篇"));
        }
        for (int offset = 0; offset < 60; offset += 20) {
            check(s.applyResult(s.beginRequest(), all.subList(offset, offset + 20)), "load page");
        }
        List<BiliSelectionSession.Episode> four = List.of(all.get(0), all.get(1), all.get(2), all.get(7));
        check(s.selectRange("1-3,8").error.isEmpty() && s.selectedRows().equals(four), "60 rows");
        check(new ArrayList<>(s.selectRange(" 8， P1 ～ P3 , 2－3　").numbers)
                .equals(List.of(1, 2, 3, 8)), "ordered unique range");
        s.setFilter("特别篇");
        check(s.visibleRows().equals(List.of(all.get(7), all.get(57))) && s.hiddenSelectedCount() == 3,
                "cross-page search");
        check(s.preview(all.get(57).key) == all.get(57) && s.selectedRows().equals(four), "preview");
        check(s.backToList().equals(all.get(57).key) && s.hiddenSelectedCount() == 3
                && s.selectedRows().equals(four), "return anchor and checks");
        s.clearSelection();
        check(!s.canSubmit() && s.selectedRows().isEmpty() && s.hiddenSelectedCount() == 0, "clear");
        check(s.undo() && s.canSubmit() && s.selectedRows().equals(four) && !s.undo(), "one undo");
        for (String bad : new String[]{"0", "-1", "61", "5-3", "abc", "", " ", "1-", "1.5",
                "1-61", "99999999999999999999", "1 2"}) {
            BiliSelectionSession.Range r = s.selectRange(bad);
            check(r.errorItem == 1 && !r.error.isEmpty() && r.numbers.isEmpty(), "invalid " + bad);
            check(s.selectedRows().equals(four), "atomic failure");
        }
        for (String bad : List.of("2,61", "2,,5", "2,", "2,abc")) {
            BiliSelectionSession.Range r = s.selectRange(bad);
            check(r.errorItem == 2 && r.error.contains("第 2 项") && s.selectedRows().equals(four),
                    "bad second item");
        }
        s.setFilter("P58");
        check(s.hiddenSelectedCount() == 4 && s.visibleRows().equals(List.of(all.get(57))), "numeric");
        check(s.selectRange("1-60").numbers.size() == 60 && !s.canSubmit(), "no silent truncation");
        check(s.undo() && s.selectedRows().equals(four), "undo range");
        s.setChecked(all.get(2).key, false);
        check(s.selectedRows().size() == 3 && s.undo() && s.selectedRows().equals(four), "undo toggle");
    }

    private static void series() {
        BiliSelectionSession s = new BiliSelectionSession();
        var a = row("bvAbC", 101, 1);
        var b = row("BVAbC", 102, 3);
        var c = row("BVother", 101, 3);
        long first = s.beginRequest("BVAbC", 3);
        check(s.applyResult(first, List.of(a, c)) && !s.canSubmit(), "same page wrong work");
        check(!s.applyResult(first, List.of(b)), "single use");
        check(s.applyResult(s.beginRequest(), List.of(row("BVAbC", 101, 4), b, b)), "overlap");
        check(s.applyResult(s.beginRequest(), List.of(a, c, b)), "repeat");
        check(s.visibleRows().equals(List.of(a, c, b)) && s.selectedRows().equals(List.of(b)),
                "first occurrence, distinct CID and work");
        check(b.key.equals("BVAbC:102") && b.page == 3, "download identity");
        s.selectRange("1-2");
        s.setChecked(a.key, false);
        check(s.selectedRows().equals(List.of(c)), "same CID different work");
        s.setChecked(b.key, true);
        check(s.selectedRows().equals(List.of(c, b)), "stable order");
        s.beginRequest("BVAbC", 3);
        s.clearSelection();
        check(s.applyResult(s.requestToken(), List.of(b)) && !s.canSubmit(), "no deferred recheck");
        long old = s.beginRequest();
        long latest = s.beginRequest();
        check(latest > old && latest == s.requestToken(), "generation");
        check(s.applyResult(latest, List.of(a)) && !s.applyResult(old, List.of(c))
                && s.visibleRows().equals(List.of(b, a)), "late page");
        s.setChecked(a.key, true);
        s.preview(a.key);
        s.setFilter("无匹配");
        long cancelled = s.beginRequest("BVAbC", 1);
        s.cancelRequest();
        check(!s.applyResult(cancelled, List.of(a)), "cancelled");
        long retry = s.beginRequest("BVother", 3);
        check(!s.applyResult(cancelled, List.of(a)) && s.applyResult(retry, List.of(c))
                && !s.applyResult(cancelled, List.of(b)), "late A before and after B");
        check(s.visibleRows().equals(List.of(c)) && s.selectedRows().equals(List.of(c))
                && !s.undo() && s.backToList() == null, "new input isolated");
    }

    private static void links() {
        var link = BiliSelectionSession.parseLink("bilibili.com/video/bvAbC/?x=1&p=3#top");
        check(link.workId.equals("BVAbC") && link.page == 3 && link.error.isEmpty(), "p link");
        var av = BiliSelectionSession.parseLink("https://www.bilibili.com/video/AV00042");
        check(av.workId.equals("av42") && av.page == -1, "av normalization");
        check(BiliSelectionSession.parseLink("BVAbC").workId.equals("BVAbC"), "bare BV");
        var shortLink = BiliSelectionSession.parseLink("https://b23.tv/example");
        check(shortLink.needsExpansion && shortLink.workId.isEmpty()
                && shortLink.error.equals("需展开短链"), "expand upstream");
        for (String bad : List.of("fakebilibili.com/video/BVabc", "av0", "bilibili.com/video/av1?p=0",
                "bilibili.com/video/BVa?p=1&p=2", "bilibili.com/video/BVa?p=999999999999", "")) {
            check(!BiliSelectionSession.parseLink(bad).error.isEmpty(), "invalid link");
        }
    }

    public static void main(String[] args) {
        selection();
        series();
        links();
        System.out.println("PASS S05SelectionChecks");
    }
}
