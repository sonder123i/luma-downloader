package app.link.mobile;

import java.util.*;

/** Offline JVM checks for S09 BiliFeedPlan dynamic routing, gallery selection and paged lists. */
public final class BiliFeedChecks {
    private static int passed;
    private static final String BV = "BV1xx411c7mD";

    private static void check(boolean ok, String msg) {
        if (!ok) throw new AssertionError("BiliFeedChecks failed: " + msg);
        passed++;
    }

    public static void main(String[] args) {
        testShareUrls();
        testRouting();
        testGallery();
        testPagedList();
        System.out.println("PASS " + passed + " BiliFeedChecks");
    }

    private static void testShareUrls() {
        check(BiliFeedPlan.classifyBiliShareUrl("https://www.bilibili.com/opus/123456789").kind == BiliFeedPlan.ShareKind.DYNAMIC
            && BiliFeedPlan.classifyBiliShareUrl("https://www.bilibili.com/opus/123456789").id.equals("123456789"), "opus URL dynamic id");
        check(BiliFeedPlan.classifyBiliShareUrl("https://t.bilibili.com/998877?from=feed").id.equals("998877")
            && BiliFeedPlan.classifyBiliShareUrl("https://t.bilibili.com/998877").kind == BiliFeedPlan.ShareKind.DYNAMIC, "t.bilibili timeline id ignoring query");
        check(BiliFeedPlan.classifyBiliShareUrl("https://www.bilibili.com/dynamic/112233").kind == BiliFeedPlan.ShareKind.DYNAMIC, "legacy dynamic path");
        BiliFeedPlan.Share v = BiliFeedPlan.classifyBiliShareUrl("https://www.bilibili.com/video/" + BV + "?p=3#reply");
        check(v.kind == BiliFeedPlan.ShareKind.VIDEO && v.id.equals(BV), "video URL with query/fragment resolves BV");
        check(BiliFeedPlan.classifyBiliShareUrl("https://www.bilibili.com/video/av170001").kind == BiliFeedPlan.ShareKind.VIDEO
            && BiliFeedPlan.classifyBiliShareUrl("https://www.bilibili.com/video/av170001").id.equals("av170001"), "av video URL");
        BiliFeedPlan.Share s = BiliFeedPlan.classifyBiliShareUrl("https://b23.tv/AbCdEf_1");
        check(s.kind == BiliFeedPlan.ShareKind.SHORT_LINK && s.id.isEmpty(), "b23 short link flagged without fake BV");

        String[] bad = {
            "https://bilibili.com.evil.org/opus/123",
            "https://evilbilibili.com/video/" + BV,
            "https://user:pass@www.bilibili.com/opus/123",
            "https://www.bilibili.com:8443/opus/123",
            "ftp://www.bilibili.com/opus/123",
            "javascript:alert(1)",
            "https://www.bilibili.com/123456",
            "not a url",
            "",
        };
        for (String u : bad) {
            check(BiliFeedPlan.classifyBiliShareUrl(u).kind == BiliFeedPlan.ShareKind.UNSUPPORTED, "rejected URL: " + u);
        }
        check(BiliFeedPlan.classifyBiliShareUrl(null).kind == BiliFeedPlan.ShareKind.UNSUPPORTED, "null URL safe rejected");
    }

    private static void testRouting() {
        List<String> imgs = List.of("https://i0.hdslb.com/bfs/a.jpg", "https://i0.hdslb.com/bfs/b.jpg");
        BiliFeedPlan.FeedEntry gallery = new BiliFeedPlan.FeedEntry("1001", "42", "图集作品", BiliFeedPlan.Kind.IMAGE_GALLERY, imgs, "", null, true);
        BiliFeedPlan.Decision gd = BiliFeedPlan.routeOf(gallery);
        check(gd.route == BiliFeedPlan.Route.GALLERY_PREVIEW && gd.imageUrls.size() == 2, "pure image gallery routes to gallery preview");

        // Video dynamic mislabeled with cover in imageUrls must NEVER become gallery.
        BiliFeedPlan.FeedEntry mislabeledVideo = new BiliFeedPlan.FeedEntry(
            "1002", "42", "视频动态带封面", BiliFeedPlan.Kind.IMAGE_GALLERY,
            List.of("https://i0.hdslb.com/cover.jpg"), BV, 555L, true);
        BiliFeedPlan.Decision vd = BiliFeedPlan.routeOf(mislabeledVideo);
        check(vd.route == BiliFeedPlan.Route.VIDEO_CONFIRM && vd.videoBvid.equals(BV) && vd.imageUrls.isEmpty(),
            "video dynamic with videoBvid routes to VIDEO_CONFIRM and never leaks cover into gallery list");

        BiliFeedPlan.FeedEntry badVideo = new BiliFeedPlan.FeedEntry(
            "1003", "42", "坏视频", BiliFeedPlan.Kind.VIDEO_DYNAMIC, null, "NOT_A_BV", 1L, true);
        check(BiliFeedPlan.routeOf(badVideo).route == BiliFeedPlan.Route.UNSUPPORTED, "video dynamic without valid BV rejected");

        BiliFeedPlan.FeedEntry unavailable = new BiliFeedPlan.FeedEntry("1004", "42", "已删图集", BiliFeedPlan.Kind.IMAGE_GALLERY, imgs, "", null, false);
        BiliFeedPlan.Decision ud = BiliFeedPlan.routeOf(unavailable);
        check(ud.route == BiliFeedPlan.Route.UNSUPPORTED && ud.reason.contains("删除") || ud.reason.contains("无权"), "deleted/unavailable dynamic explained");

        BiliFeedPlan.FeedEntry textOnly = new BiliFeedPlan.FeedEntry("1005", "42", "纯文字", BiliFeedPlan.Kind.TEXT_ONLY, null, "", null, true);
        check(BiliFeedPlan.routeOf(textOnly).route == BiliFeedPlan.Route.UNSUPPORTED && !BiliFeedPlan.routeOf(textOnly).reason.isEmpty(), "text-only dynamic reason");

        BiliFeedPlan.FeedEntry emptyImages = new BiliFeedPlan.FeedEntry("1006", "42", "空图", BiliFeedPlan.Kind.IMAGE_GALLERY, List.of("", "  "), "", null, true);
        check(BiliFeedPlan.routeOf(emptyImages).route == BiliFeedPlan.Route.UNSUPPORTED, "blank-only image list treated as no downloadable images");

        String stem0 = gallery.imageFileStem(0);
        String stem1 = gallery.imageFileStem(1);
        check(stem0.endsWith("_001") && stem1.endsWith("_002") && !stem0.equals(stem1), "image file stems stable and indexed 001/002");
        check(!stem0.contains("/") && !stem0.contains(":"), "image file stem has no illegal filename separators");
        try {
            gallery.imageFileStem(5);
            throw new AssertionError("out-of-range image index should throw");
        } catch (IndexOutOfBoundsException expected) {
            passed++;
        }
    }

    private static void testGallery() {
        // Includes duplicate URL (must preserve slot count) and a blank slot (unavailable).
        List<String> urls = List.of("u0", "u1", "u0", "u2", "u3");
        BiliFeedPlan.GallerySelection sel = new BiliFeedPlan.GallerySelection(urls);
        check(sel.originalCount() == 5 && sel.unavailableCount() == 0, "all non-blank slots available including duplicate URL slots");
        check(sel.selectedUrlsInOrder().equals(urls), "initial selection preserves original order");

        List<String> urlsWithBlank = List.of("u0", "", "u2", "u3");
        BiliFeedPlan.GallerySelection bsel = new BiliFeedPlan.GallerySelection(urlsWithBlank);
        check(bsel.unavailableCount() == 1 && bsel.selectedIndices().size() == 3, "blank URL slot counted unavailable and not selected");

        BiliFeedPlan.GallerySelection inv = bsel.invertSelection();
        check(inv.selectedIndices().equals(Set.of(1)) == false, "unavailable blank index never becomes selected on invert");
        check(inv.selectedIndices().isEmpty() || inv.selectedIndices().stream().allMatch(i -> !urlsWithBlank.get(i).isEmpty()),
            "invert only within available slots");

        // Order test: select indices {3, 1} via Set (hash order arbitrary) -> output in original index order [u0? indices 1,3].
        BiliFeedPlan.GallerySelection pick = bsel.selectOnly(new HashSet<>(Arrays.asList(3, 2)));
        check(pick.selectedUrlsInOrder().equals(List.of("u2", "u3")), "selectedUrlsInOrder returns ascending original slot order regardless of Set input order");

        BiliFeedPlan.GallerySelection failedOnly = bsel.selectFailedOnly(Set.of(0, 3));
        check(failedOnly.selectedUrlsInOrder().equals(List.of("u0", "u3")), "selectFailedOnly picks only failed indices in order");

        BiliFeedPlan.GallerySelection afterLoss = bsel.markUnavailable(Set.of(2));
        check(afterLoss.unavailableCount() == 2 && !afterLoss.selectedIndices().contains(2), "newly unavailable image removed from selection and counted");
        check(bsel.selectOnly(Set.of(1)).selectedUrlsInOrder().isEmpty() && bsel.selectOnly(Set.of(1)).unavailableCount() == 1,
            "blank slot still not selectable");
        check(bsel.clearSelection().selectedIndices().isEmpty(), "clearSelection empties selection");
    }

    private static void testPagedList() {
        BiliFeedPlan.PagedSelection p = new BiliFeedPlan.PagedSelection();
        List<BiliFeedPlan.Item> page1 = new ArrayList<>();
        for (int i = 1; i <= 6; i++) page1.add(new BiliFeedPlan.Item("k" + i, "条目" + i, true, "m" + i));
        // Page 2 repeats k5, k6 plus k7..k12 (12 unique keys total across 2 pages)
        List<BiliFeedPlan.Item> page2 = new ArrayList<>();
        page2.add(new BiliFeedPlan.Item("k5", "条目5(更新)", true, "m5u"));
        page2.add(new BiliFeedPlan.Item("k6", "条目6", true, "m6"));
        for (int i = 7; i <= 12; i++) page2.add(new BiliFeedPlan.Item("k" + i, "条目" + i, true, "m" + i));

        p.upsertPage(page1, 1);
        p.upsertPage(page2, 2);
        check(p.items().size() == 12, "12 unique items across pages with duplicates merged, got " + p.items().size());

        p.selectPage(1);
        p.setSelected("k7", true);
        check(p.selectedCount() == 7 && p.selectedKeys().size() == 7, "cross-page selection accumulates without duplicate counts");
        check(p.selectedKeys().containsAll(Set.of("k1", "k2", "k3", "k4", "k5", "k6", "k7")), "selectedKeys exact 7 keys");

        // Tombstone on page 2 for selected k7 -> removed from selection and counted.
        List<BiliFeedPlan.Item> tomb = List.of(new BiliFeedPlan.Item("k7", "条目7", false, ""));
        p.upsertPage(tomb, 2);
        check(!p.selectedKeys().contains("k7") && p.selectedCount() == 6 && p.removedUnavailableSelectedCount() == 1,
            "selected item turning unavailable auto-removed and counted");
        // setSelected on unavailable must not select
        p.setSelected("k7", true);
        check(!p.selectedKeys().contains("k7"), "cannot manually select unavailable item");

        // Out-of-order pages on fresh instance (page 2 arrives before page 1)
        BiliFeedPlan.PagedSelection oo = new BiliFeedPlan.PagedSelection();
        oo.upsertPage(List.of(new BiliFeedPlan.Item("b2", "B2", true, ""), new BiliFeedPlan.Item("b3", "B3", true, "")), 2);
        oo.upsertPage(List.of(new BiliFeedPlan.Item("b1", "B1", true, "")), 1);
        oo.selectPage(1);
        oo.selectPage(2);
        check(oo.selectedCount() == 3 && oo.items().size() == 3, "out-of-order pages keep selection complete without duplicates");

        // Auth expiry privacy and stale request token protection
        BiliFeedPlan.PagedSelection secretP = new BiliFeedPlan.PagedSelection();
        String secretTitle = "私密收藏视频标题_DO_NOT_LEAK";
        secretP.upsertPage(List.of(new BiliFeedPlan.Item("s1", secretTitle, true, "私密标签")), 1);
        secretP.setSelected("s1", true);
        List<BiliFeedPlan.Item> oldSnapshot = secretP.items();
        long tokenBefore = secretP.generation();
        secretP.onAuthExpired();

        check(secretP.selectedCount() == 0 && secretP.selectedKeys().isEmpty(), "auth expiry clears all selection");
        check(secretP.generation() != tokenBefore, "auth expiry increments generation");
        for (BiliFeedPlan.Item it : oldSnapshot) {
            check(!it.available() && !it.displayTitle().contains("DO_NOT_LEAK") && !it.toString().contains("DO_NOT_LEAK")
                && it.metaLine().isEmpty(), "pre-expiry published Item snapshot no longer exposes private title/meta after auth expiry");
            check(it.displayTitle().equals("需重新授权查看"), "revoked snapshot displayTitle placeholder, got " + it.displayTitle());
        }
        for (BiliFeedPlan.Item it : secretP.items()) {
            check(!it.displayTitle().contains("DO_NOT_LEAK") && !it.toString().contains("DO_NOT_LEAK"), "current items hide private title");
        }
        boolean lateApplied = secretP.applyIfCurrent(tokenBefore,
            List.of(new BiliFeedPlan.Item("s2", "迟到私有标题", true, "")), 2);
        check(!lateApplied, "late applyIfCurrent with pre-expiry token rejected");
        secretP.upsertPage(List.of(new BiliFeedPlan.Item("s3", "迟到私有标题2", true, "")), 2);
        for (BiliFeedPlan.Item it : secretP.items()) {
            check(!it.displayTitle().contains("迟到私有标题") && !it.toString().contains("迟到私有标题2"), "no items added after auth expiry even via direct upsert");
        }
        try {
            new BiliFeedPlan.PagedSelection().upsertPage(List.of(), 0);
            throw new AssertionError("pageNumber < 1 must throw IllegalArgumentException");
        } catch (IllegalArgumentException expected) {
            passed++;
        }
    }
}
