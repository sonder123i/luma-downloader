package app.link.mobile;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/** Pure-JVM assertions for Bilibili image URL candidates, gallery merge and retry plans. */
public final class S09ImageListChecks {
    private static int passed;

    private S09ImageListChecks() {}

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

    private static List<String> identities(List<BiliImageListPlan.GalleryItem> items) {
        List<String> out = new ArrayList<>();
        for (BiliImageListPlan.GalleryItem item : items) out.add(item.identity);
        return out;
    }

    private static List<Integer> sourceIndexes(List<BiliImageListPlan.GalleryItem> items) {
        List<Integer> out = new ArrayList<>();
        for (BiliImageListPlan.GalleryItem item : items) out.add(item.sourceIndex);
        return out;
    }

    private static void urlNormalizationAndIdentity() {
        check("https://i0.hdslb.com/bfs/archive/a.jpg".equals(
                BiliImageListPlan.normalizeImageUrl("http://i0.hdslb.com/bfs/archive/a.jpg")),
                "http upgraded to https");
        check("https://i1.hdslb.com/Path/X.PNG".equals(
                BiliImageListPlan.normalizeImageUrl("HTTP://I1.HDSLB.COM/Path/X.PNG")),
                "host lowercased, path case preserved, http upgraded");
        check("https://i0.hdslb.com/a.jpg".equals(BiliImageListPlan.normalizeImageUrl(
                "https://i0.hdslb.com/a.jpg@336w_336h_1c_!web-avatar.webp")),
                "typical web-avatar suffix stripped");
        check("https://i1.hdslb.com/b.png".equals(BiliImageListPlan.normalizeImageUrl(
                "https://i1.hdslb.com/b.png@.webp")), "@.webp suffix stripped");
        check("https://i2.hdslb.com/c.jpg".equals(BiliImageListPlan.normalizeImageUrl(
                "https://i2.hdslb.com/c.jpg@960w")), "@960w suffix stripped");
        check("https://i0.hdslb.com/d.jpg?x=1".equals(BiliImageListPlan.normalizeImageUrl(
                "https://i0.hdslb.com/d.jpg@960w?x=1#frag")),
                "query preserved and fragment removed while stripping @ suffix");
        check("https://i0.hdslb.com/user@name.jpg".equals(BiliImageListPlan.normalizeImageUrl(
                "https://i0.hdslb.com/user@name.jpg")), "filename @ without image prefix not stripped");
        check("https://i0.hdslb.com/photo@2026/cover.png".equals(BiliImageListPlan.normalizeImageUrl(
                "https://i0.hdslb.com/photo@2026/cover.png")), "directory @ not stripped");
        check("https://static.bilibili.com/img/a.png?token=1".equals(
                BiliImageListPlan.normalizeImageUrl("https://static.bilibili.com/img/a.png?token=1#f")),
                "bilibili static subdomain accepted");

        String id1 = BiliImageListPlan.imageIdentity("https://i0.hdslb.com/Path/A.png");
        check("/Path/A.png".equals(id1), "identity is case-sensitive path");
        check(id1.equals(BiliImageListPlan.imageIdentity("https://i1.hdslb.com/Path/A.png"))
                && id1.equals(BiliImageListPlan.imageIdentity("https://i2.hdslb.com/Path/A.png")),
                "i0/i1/i2 same path same identity");
        check(!id1.equals(BiliImageListPlan.imageIdentity("https://i0.hdslb.com/Path/a.png")),
                "path identity is case sensitive");
        check(id1.equals(BiliImageListPlan.imageIdentity(
                BiliImageListPlan.normalizeImageUrl("https://i0.hdslb.com/Path/A.png@960w"))),
                "suffix-stripped normalized identity matches original");

        for (String bad : new String[]{
                null, "", "not a url", "ftp://i0.hdslb.com/a.jpg",
                "https://user:pass@i0.hdslb.com/a.jpg",
                "https://i0.hdslb.com/noext", "https://i0.hdslb.com/a.txt",
                "https:///missing-host.jpg", "https://i0.hdslb.com/a.jpg@"
        }) {
            expectIllegalArgument(() -> BiliImageListPlan.normalizeImageUrl(bad),
                    "invalid image URL rejected: " + bad);
        }
        expectIllegalArgument(() -> BiliImageListPlan.imageIdentity("not-a-url"),
                "invalid identity URL rejected");
    }

    private static void hostWhitelistAndCandidateChain() {
        check(BiliImageListPlan.isAllowedImageHost("i0.hdslb.com")
                && BiliImageListPlan.isAllowedImageHost("hdslb.com")
                && BiliImageListPlan.isAllowedImageHost("foo.hdslb.com")
                && BiliImageListPlan.isAllowedImageHost("www.bilibili.com")
                && BiliImageListPlan.isAllowedImageHost("bilibili.com"), "allowed Bili hosts");
        check(!BiliImageListPlan.isAllowedImageHost("evil-hdslb.com")
                && !BiliImageListPlan.isAllowedImageHost("hdslb.com.evil")
                && !BiliImageListPlan.isAllowedImageHost("evilbilibili.com"), "lookalike hosts rejected");
        check("https://evil.example/x.jpg".equals(
                BiliImageListPlan.normalizeImageUrl("https://evil.example/x.jpg")),
                "normalize accepts valid external image before strict filtering");
        expectIllegalArgument(
                () -> BiliImageListPlan.candidateChain("https://evil.example/x.jpg", true),
                "strict mode rejects non-whitelist host");
        try {
            BiliImageListPlan.candidateChain("https://evil.example/x.jpg", true);
        } catch (IllegalArgumentException expected) {
            check(expected.getMessage().contains("严格") || expected.getMessage().contains("白名单"),
                    "strict rejection explains host boundary");
        }
        check(BiliImageListPlan.candidateChain("https://evil.example/x.jpg", false)
                .equals(List.of("https://evil.example/x.jpg")), "loose mode accepts external https image");

        List<String> plain = BiliImageListPlan.candidateChain(
                "https://i0.hdslb.com/a.jpg?token=1#frag", true);
        check(plain.equals(List.of("https://i0.hdslb.com/a.jpg?token=1")),
                "plain i0 URL chain only itself, query kept, fragment dropped");

        List<String> i1Plain = BiliImageListPlan.candidateChain(
                "https://i1.hdslb.com/a.jpg?token=1", true);
        check(i1Plain.equals(List.of(
                "https://i1.hdslb.com/a.jpg?token=1",
                "https://i0.hdslb.com/a.jpg?token=1")), "i1 plain URL adds i0 mirror");
        List<String> i2Plain = BiliImageListPlan.candidateChain(
                "https://i2.hdslb.com/a.jpg", true);
        check(i2Plain.equals(List.of(
                "https://i2.hdslb.com/a.jpg",
                "https://i0.hdslb.com/a.jpg")), "i2 plain URL adds i0 mirror");

        List<String> i1At = BiliImageListPlan.candidateChain(
                "http://i1.hdslb.com/a.jpg@336w_336h_1c_!web-avatar.webp?q=1#f", true);
        check(i1At.equals(List.of(
                "https://i1.hdslb.com/a.jpg?q=1",
                "https://i1.hdslb.com/a.jpg@336w_336h_1c_!web-avatar.webp?q=1",
                "https://i0.hdslb.com/a.jpg?q=1")),
                "i1 with @ yields original, suffixed fallback then i0 mirror max 3");
        check(i1At.size() <= 3, "candidate chain capped at 3");
        List<String> i0At = BiliImageListPlan.candidateChain(
                "https://i0.hdslb.com/a.jpg@960w", true);
        check(i0At.equals(List.of(
                "https://i0.hdslb.com/a.jpg",
                "https://i0.hdslb.com/a.jpg@960w")),
                "i0 with @ yields primary then original suffixed fallback");
        check(BiliImageListPlan.candidateChain("https://foo.hdslb.com/a.jpg", true)
                .equals(List.of("https://foo.hdslb.com/a.jpg")), "other hdslb host has no mirror");
        List<String> staticBili = BiliImageListPlan.candidateChain(
                "https://static.bilibili.com/img/a.png", true);
        check(staticBili.equals(List.of("https://static.bilibili.com/img/a.png")),
                "bilibili static subdomain accepted in strict mode");
        boolean immutable = false;
        try {
            i1At.add("x");
        } catch (UnsupportedOperationException expected) {
            immutable = true;
        }
        check(immutable, "candidate chain immutable");
    }

    private static List<String> mixedTwelve() {
        return List.of(
                "http://i0.hdslb.com/img/1.jpg@336w_336h_1c_!web-avatar.webp",
                "https://i1.hdslb.com/img/2.png@.webp",
                "https://i0.hdslb.com/img/1.jpg",
                "https://evil.example/img/3.jpg",
                "https://i2.hdslb.com/img/4.webp@960w",
                "https://user@i0.hdslb.com/img/5.jpg",
                "https://i1.hdslb.com/img/2.png",
                "https://i0.hdslb.com/img/6.gif",
                "ftp://i0.hdslb.com/img/7.jpg",
                "https://i0.hdslb.com/img/3.jpg@100w.jpg",
                "https://i0.hdslb.com/img/1.jpg@960w",
                "https://i0.hdslb.com/img/8.JPG");
    }

    private static void galleryMergeAndRetry() {
        BiliImageListPlan.GalleryPlan plan = BiliImageListPlan.buildGallery(mixedTwelve(), true);
        check(plan.totalInputCount == 12 && plan.originalReportedCount == 12,
                "12 input count/originalReportedCount");
        check(plan.validCount == 9 && plan.rejectedCount == 3, "valid/rejected counts");
        check(plan.orderedItems.size() == 6 && plan.effectiveUniqueCount == 6,
                "de-duplicated unique count");
        check(plan.mergedDuplicateCount == 3, "plan merged duplicate count");
        check(sourceIndexes(plan.orderedItems).equals(List.of(1, 2, 5, 8, 10, 12)),
                "unique items preserve first-occurrence relative order");
        check(identities(plan.orderedItems).equals(List.of(
                "/img/1.jpg", "/img/2.png", "/img/4.webp",
                "/img/6.gif", "/img/3.jpg", "/img/8.JPG")),
                "gallery identities normalized paths in order");
        check(plan.orderedItems.get(0).mergedDuplicateCount == 2
                && plan.orderedItems.get(1).mergedDuplicateCount == 1
                && plan.orderedItems.get(2).mergedDuplicateCount == 0,
                "per-item mergedDuplicateCount");
        check(plan.orderedItems.get(0).primaryUrl.equals("https://i0.hdslb.com/img/1.jpg"),
                "http primary upgraded to https");
        check(plan.orderedItems.get(1).candidates.equals(List.of(
                "https://i1.hdslb.com/img/2.png",
                "https://i1.hdslb.com/img/2.png@.webp",
                "https://i0.hdslb.com/img/2.png")),
                "dedup item keeps first candidate chain");
        check(plan.rejectedReasons.size() == 3, "three rejected reasons");
        check(plan.rejectedReasons.get(0).startsWith("第 4 张：")
                && (plan.rejectedReasons.get(0).contains("白名单")
                || plan.rejectedReasons.get(0).contains("严格")),
                "strict host rejection includes index and reason");
        check(plan.rejectedReasons.get(1).startsWith("第 6 张：")
                && plan.rejectedReasons.get(1).contains("userinfo"),
                "userinfo rejection includes index and reason");
        check(plan.rejectedReasons.get(2).startsWith("第 9 张：")
                && plan.rejectedReasons.get(2).contains("非 HTTPS 图片或非法地址"),
                "invalid scheme rejection includes index and reason");
        boolean planImmutable = false;
        try {
            plan.orderedItems.add(plan.orderedItems.get(0));
        } catch (UnsupportedOperationException expected) {
            planImmutable = true;
        }
        check(planImmutable, "gallery plan immutable");

        BiliImageListPlan.GalleryPlan loose = BiliImageListPlan.buildGallery(List.of(
                "https://evil.example/x.jpg", "http://evil.example/x.jpg"), false);
        check(loose.validCount == 2 && loose.rejectedCount == 0
                && loose.orderedItems.size() == 1 && loose.mergedDuplicateCount == 1,
                "loose mode accepts external https and merges http/https identity");
        BiliImageListPlan.GalleryPlan strictLoose = BiliImageListPlan.buildGallery(List.of(
                "https://evil.example/x.jpg"), true);
        check(strictLoose.validCount == 0 && strictLoose.rejectedCount == 1
                && strictLoose.orderedItems.isEmpty(), "strict mode rejects external host in gallery");

        List<String> badInputs = Arrays.asList(null, "", "ftp://i0.hdslb.com/a.jpg",
                "https://i0.hdslb.com/noext", "https://user@i0.hdslb.com/a.jpg", "not a url");
        BiliImageListPlan.GalleryPlan invalid = BiliImageListPlan.buildGallery(badInputs, true);
        check(invalid.totalInputCount == 6 && invalid.validCount == 0
                && invalid.rejectedCount == 6 && invalid.rejectedReasons.size() == 6,
                "all invalid inputs rejected and counted");
        for (int i = 0; i < 6; i++) {
            check(invalid.rejectedReasons.get(i).startsWith("第 " + (i + 1) + " 张："),
                    "invalid reason contains 1-based input index " + (i + 1));
        }
        BiliImageListPlan.GalleryPlan empty = BiliImageListPlan.buildGallery(null, true);
        check(empty.totalInputCount == 0 && empty.orderedItems.isEmpty()
                && empty.originalReportedCount == 0 && empty.effectiveUniqueCount == 0,
                "null gallery input yields empty plan");

        Set<String> succeeded = Set.of("/img/1.jpg", "/img/2.png", "/img/4.webp");
        List<BiliImageListPlan.GalleryItem> retry = BiliImageListPlan.planRetryFailed(plan, succeeded);
        check(identities(retry).equals(List.of("/img/6.gif", "/img/3.jpg", "/img/8.JPG"))
                && sourceIndexes(retry).equals(List.of(8, 10, 12)),
                "retry plan returns only non-succeeded items in order");
        check(BiliImageListPlan.planRetryFailed(plan,
                Set.of("/img/1.jpg", "/img/2.png", "/img/4.webp",
                        "/img/6.gif", "/img/3.jpg", "/img/8.JPG")).isEmpty(),
                "all succeeded yields empty retry list");
        check(BiliImageListPlan.planRetryFailed(plan, null).size() == 6,
                "null succeeded set returns all items");
        check(BiliImageListPlan.planRetryFailed(null, succeeded).isEmpty(),
                "null plan yields empty retry list");
    }

    private static void fileNaming() {
        BiliImageListPlan.GalleryPlan plan = BiliImageListPlan.buildGallery(mixedTwelve(), true);
        List<String> names = BiliImageListPlan.fileNames(plan, "trip");
        check(names.equals(List.of(
                "trip_01.jpg", "trip_02.png", "trip_03.webp",
                "trip_04.gif", "trip_05.jpg", "trip_06.jpg")),
                "file names padded 2 digits and lower extension from primary URL");
        check(new HashSet<>(names).size() == names.size(), "gallery file names unique");
        check(BiliImageListPlan.fileNames(plan, " ") .get(0).equals("image_01.jpg"),
                "blank base falls back to image");

        List<BiliImageListPlan.GalleryItem> subset = List.of(
                plan.orderedItems.get(2), plan.orderedItems.get(0));
        check(BiliImageListPlan.fileNames(subset, "pick").equals(List.of("pick_01.webp", "pick_02.jpg")),
                "selected subset filenames renumbered continuously in given order");

        List<String> many = new ArrayList<>();
        for (int i = 1; i <= 105; i++) {
            many.add("https://i0.hdslb.com/gallery/" + i + ".jpg");
        }
        BiliImageListPlan.GalleryPlan big = BiliImageListPlan.buildGallery(many, true);
        List<String> bigNames = BiliImageListPlan.fileNames(big, "g");
        check(big.orderedItems.size() == 105 && bigNames.size() == 105,
                "105-item gallery plans all files");
        check(bigNames.get(0).equals("g_01.jpg") && bigNames.get(9).equals("g_10.jpg")
                && bigNames.get(98).equals("g_99.jpg")
                && bigNames.get(99).equals("g_100.jpg")
                && bigNames.get(104).equals("g_105.jpg"),
                "numbers >=100 naturally expand to 3 digits");
        check(new HashSet<>(bigNames).size() == 105, "105 file names have no duplicates");
        check(BiliImageListPlan.fileNames((BiliImageListPlan.GalleryPlan) null, "x").isEmpty(),
                "null gallery fileNames empty");
    }

    public static void main(String[] args) {
        urlNormalizationAndIdentity();
        hostWhitelistAndCandidateChain();
        galleryMergeAndRetry();
        fileNaming();
        System.out.println("PASS " + passed + " S09ImageListChecks");
    }
}
