package app.link.mobile;

import java.util.ArrayList;
import java.util.List;
import java.util.Set;

/** Offline JVM checks for comic page/chapter integrity audit and book fill plans. */
final class S16ComicIntegrityChecks {
    private static int checks = 0;

    private static void check(boolean ok, String msg) {
        checks++;
        if (!ok) throw new AssertionError(msg);
    }

    private static void expectIllegalArgument(Runnable action, String msg) {
        try {
            action.run();
        } catch (IllegalArgumentException expected) {
            checks++;
            return;
        }
        throw new AssertionError(msg + "：未抛出 IllegalArgumentException");
    }

    private static String sha(int page) {
        String hex = Integer.toHexString(page);
        return "0".repeat(64 - hex.length()) + hex;
    }

    private static ComicIntegrityPlan.PageExpect expect(int index, long expectedBytes) {
        return new ComicIntegrityPlan.PageExpect(index, "page-" + index, expectedBytes);
    }

    private static ComicIntegrityPlan.PageExpect expectSha(int index, long expectedBytes,
                                                           String sha) {
        return new ComicIntegrityPlan.PageExpect(index, "page-" + index, expectedBytes, sha);
    }

    private static ComicIntegrityPlan.PageLocal local(int index, long byteLength, String sha) {
        return new ComicIntegrityPlan.PageLocal(index, true, byteLength, sha);
    }

    private static List<ComicIntegrityPlan.PageExpect> pages(int count) {
        List<ComicIntegrityPlan.PageExpect> out = new ArrayList<>();
        for (int i = 1; i <= count; i++) out.add(expect(i, 1000L + i));
        return out;
    }

    private static List<ComicIntegrityPlan.PageExpect> pagesWithSha(int count) {
        List<ComicIntegrityPlan.PageExpect> out = new ArrayList<>();
        for (int i = 1; i <= count; i++) out.add(expectSha(i, 1000L + i, sha(i)));
        return out;
    }

    private static List<ComicIntegrityPlan.PageLocal> healthyLocals(int count) {
        List<ComicIntegrityPlan.PageLocal> out = new ArrayList<>();
        for (int i = 1; i <= count; i++) out.add(local(i, 1000L + i, sha(i)));
        return out;
    }

    public static void main(String[] args) {
        // 1. 10 expected pages, 8 local: pages 4 and 7 never downloaded.
        List<ComicIntegrityPlan.PageExpect> expected10 = pages(10);
        List<ComicIntegrityPlan.PageLocal> localEight = new ArrayList<>();
        for (int i = 1; i <= 10; i++) {
            if (i == 4 || i == 7) continue;
            localEight.add(local(i, 1000L + i, sha(i)));
        }
        ComicIntegrityPlan.ChapterAudit missingTwo = ComicIntegrityPlan.audit(
                "ch-missing", expected10, localEight);
        check(missingTwo.expectedCount() == 10 && missingTwo.presentValidCount() == 8,
                "10 期望页本地 8 页计数");
        check(missingTwo.neverDownloadedIndices().equals(List.of(4, 7))
                && missingTwo.corruptOrMismatchedIndices().isEmpty(),
                "缺第 4、7 页归入 neverDownloadedIndices");
        check(missingTwo.missingIndices().equals(List.of(4, 7))
                && missingTwo.toRefetchIndices().equals(List.of(4, 7)),
                "missingIndices 与 toRefetchIndices 按升序列出 [4,7]");
        check(!missingTwo.complete() && !missingTwo.receiptEligible(),
                "缺页章节 complete/receiptEligible 均为 false");
        check(missingTwo.reason().contains("章节不完整")
                && missingTwo.reason().contains("缺失 2 页")
                && missingTwo.reason().contains("需补下 2 页"),
                "缺页原因写明缺失数量与需补页数");
        check(missingTwo.extraUnknownFilesCount() == 0, "无多余残留文件");

        List<ComicIntegrityPlan.PageLocal> localTen = new ArrayList<>(localEight);
        localTen.add(local(4, 1000L + 4, sha(4)));
        localTen.add(local(7, 1000L + 7, sha(7)));
        ComicIntegrityPlan.ChapterAudit completed = ComicIntegrityPlan.audit(
                "ch-missing", expected10, localTen);
        check(completed.presentValidCount() == 10
                && completed.missingIndices().isEmpty()
                && completed.toRefetchIndices().isEmpty()
                && completed.complete() && completed.receiptEligible(),
                "补齐后 10 页 complete=true 且具备整章回执资格");

        // 2. Page 2 length mismatch + page 5 sha mismatch; only these two refetch.
        List<ComicIntegrityPlan.PageExpect> expectedSha10 = pagesWithSha(10);
        List<ComicIntegrityPlan.PageLocal> localCorrupt = new ArrayList<>();
        for (int i = 1; i <= 10; i++) {
            if (i == 2) {
                localCorrupt.add(local(2, 999L, sha(2))); // expected 1002
            } else if (i == 5) {
                localCorrupt.add(local(5, 1005L, sha(55))); // expected sha(5)
            } else {
                localCorrupt.add(local(i, 1000L + i, sha(i)));
            }
        }
        ComicIntegrityPlan.ChapterAudit corrupted = ComicIntegrityPlan.audit(
                "ch-corrupt", expectedSha10, localCorrupt);
        check(corrupted.corruptOrMismatchedIndices().equals(List.of(2, 5)),
                "第 2 页长度不符 + 第 5 页 sha 不符 -> corruptOrMismatchedIndices=[2,5]");
        check(corrupted.neverDownloadedIndices().isEmpty()
                && corrupted.missingIndices().equals(List.of(2, 5))
                && corrupted.toRefetchIndices().equals(List.of(2, 5)),
                "损坏页也进入 missing/toRefetch，仅重取 2/5");
        check(corrupted.presentValidCount() == 8
                && !corrupted.complete() && !corrupted.receiptEligible(),
                "损坏页存在时视为不完整且不可出回执");
        check(!corrupted.toRefetchIndices().contains(1)
                && !corrupted.toRefetchIndices().contains(3),
                "第 1/3 页健康页不在重取列表");

        // 3. Two extra unknown-index files are counted only, never deleted.
        List<ComicIntegrityPlan.PageLocal> withExtras = new ArrayList<>(healthyLocals(10));
        withExtras.add(local(90, 123L, sha(90)));
        withExtras.add(local(91, 456L, sha(91)));
        ComicIntegrityPlan.ChapterAudit extraAudit = ComicIntegrityPlan.audit(
                "ch-extra", expected10, withExtras);
        check(extraAudit.extraUnknownFilesCount() == 2
                && extraAudit.complete() && extraAudit.receiptEligible(),
                "多余 2 个未知 residue 只计数，不影响完整性与回执资格");
        check(extraAudit.toRefetchIndices().isEmpty()
                && extraAudit.missingIndices().isEmpty(),
                "未知残留文件不进入补下/删除动作列表");
        boolean warningSaysNoDelete = false;
        for (String warning : extraAudit.warnings()) {
            if (warning.contains("残留") && warning.contains("不会自动删除"))
                warningSaysNoDelete = true;
        }
        check(warningSaysNoDelete, "额外文件给出仅计数提醒且不会自动删除");

        // 4. Empty chapter expected pages is never complete.
        ComicIntegrityPlan.ChapterAudit empty = ComicIntegrityPlan.audit(
                "ch-empty", List.of(), List.of());
        check(empty.expectedCount() == 0 && empty.presentValidCount() == 0
                && !empty.complete() && !empty.receiptEligible(),
                "期望 0 页章节 complete/receiptEligible=false");
        check("章节期望页为空，不能视为完整成书".equals(empty.reason()),
                "空章节给出明确不可完整原因");
        check(empty.missingIndices().isEmpty() && empty.toRefetchIndices().isEmpty(),
                "空章节无页可补");

        // 5. Unknown expectedBytes=-1 downgraded verification warning, still valid.
        ComicIntegrityPlan.ChapterAudit unknownSize = ComicIntegrityPlan.audit(
                "ch-unknown", List.of(new ComicIntegrityPlan.PageExpect(1, "page-1", -1L)),
                List.of(new ComicIntegrityPlan.PageLocal(1, true, 777L, sha(1))));
        check(unknownSize.complete() && unknownSize.presentValidCount() == 1
                && unknownSize.receiptEligible(), "expectedBytes=-1 按存在/长度>0 核验可完整");
        boolean hasUnknownSizeWarning = false;
        for (String warning : unknownSize.warnings()) {
            if (warning.contains("预期大小未知") && warning.contains("降级"))
                hasUnknownSizeWarning = true;
        }
        check(hasUnknownSizeWarning, "expectedBytes=-1 给出核验降级说明");

        // 6. Book fill plan: A trusted+complete skip; B receipt mismatch refill 2;
        //    C completely missing whole chapter download.
        ComicIntegrityPlan.ChapterInput chapterA = new ComicIntegrityPlan.ChapterInput(
                "ch-A", pages(5), healthyLocals(5));
        List<ComicIntegrityPlan.PageLocal> bLocals = new ArrayList<>();
        for (int i = 1; i <= 5; i++) {
            if (i == 2 || i == 5) continue;
            bLocals.add(local(i, 1000L + i, sha(i)));
        }
        ComicIntegrityPlan.ChapterInput chapterB = new ComicIntegrityPlan.ChapterInput(
                "ch-B", pages(5), bLocals);
        ComicIntegrityPlan.ChapterInput chapterC = new ComicIntegrityPlan.ChapterInput(
                "ch-C", pages(4), List.of());
        Set<String> trusted = Set.of("ch-A", "ch-B");
        ComicIntegrityPlan.BookFillPlan plan = ComicIntegrityPlan.planBook(
                "book-1", List.of(chapterA, chapterB, chapterC), trusted);
        check("book-1".equals(plan.workId()), "整书计划保留 workId");
        check(plan.skipWholeChapters().equals(List.of("ch-A")),
                "A 章有有效回执且本地完整 -> 整章跳过");
        check(plan.receiptMismatchChapters().equals(List.of("ch-B")),
                "B 章回执失真 -> 列入 receiptMismatchChapters");
        check(plan.wholeChaptersToDownload().equals(List.of("ch-C")),
                "C 章完全无本地文件 -> wholeChaptersToDownload");
        check(plan.partialRefetchPages().keySet().equals(Set.of("ch-B"))
                && plan.partialRefetchPages().get("ch-B").equals(List.of(2, 5)),
                "B 章不盲信回执，只补缺失 2 页且不重下健康页");
        check(!plan.skipWholeChapters().contains("ch-B")
                && !plan.wholeChaptersToDownload().contains("ch-B"),
                "回执失真 B 章绝不跳过/不误判为整章无复用");
        check(!plan.partialRefetchPages().containsKey("ch-C")
                && !plan.partialRefetchPages().containsKey("ch-A"),
                "整章补下 C/跳过 A 不进入局部分组");
        check(plan.totalRefetchPages() == 6,
                "totalRefetchPages = B 局部 2 页 + C 整章 4 页 = 6");
        check("共 3 章：整章可跳过 1 章，整章补下 1 章，局部补页 2 页"
                        .equals(plan.summaryText()),
                "整书摘要准确：" + plan.summaryText());
        check(plan.audits().size() == 3
                && plan.audits().get(0).chapterKey().equals("ch-A")
                && plan.audits().get(1).chapterKey().equals("ch-B")
                && plan.audits().get(2).chapterKey().equals("ch-C"),
                "audits 按输入章节顺序保存");
        check(plan.auditFor("ch-B") != null
                && plan.auditFor("ch-B").toRefetchIndices().equals(List.of(2, 5)),
                "auditFor 可查单章审计结果");
        check(plan.auditFor("ch-B").presentValidCount() == 3,
                "B 章 3 个健康页保留复用");

        // Reversed input order produces stable corresponding output order.
        ComicIntegrityPlan.BookFillPlan reversed = ComicIntegrityPlan.planBook(
                "book-1", List.of(chapterC, chapterB, chapterA), trusted);
        check(reversed.audits().get(0).chapterKey().equals("ch-C")
                && reversed.wholeChaptersToDownload().equals(List.of("ch-C"))
                && reversed.receiptMismatchChapters().equals(List.of("ch-B"))
                && reversed.skipWholeChapters().equals(List.of("ch-A"))
                && reversed.totalRefetchPages() == 6,
                "整书输出按输入章节顺序稳定");

        // Simulate filling all missing pages and valid receipts for all chapters.
        ComicIntegrityPlan.ChapterInput chapterAAfter = new ComicIntegrityPlan.ChapterInput(
                "ch-A", pages(5), healthyLocals(5));
        ComicIntegrityPlan.ChapterInput chapterBAfter = new ComicIntegrityPlan.ChapterInput(
                "ch-B", pages(5), healthyLocals(5));
        ComicIntegrityPlan.ChapterInput chapterCAfter = new ComicIntegrityPlan.ChapterInput(
                "ch-C", pages(4), healthyLocals(4));
        ComicIntegrityPlan.BookFillPlan completedPlan = ComicIntegrityPlan.planBook(
                "book-1", List.of(chapterAAfter, chapterBAfter, chapterCAfter),
                Set.of("ch-A", "ch-B", "ch-C"));
        check(completedPlan.skipWholeChapters().equals(List.of("ch-A", "ch-B", "ch-C"))
                && completedPlan.wholeChaptersToDownload().isEmpty()
                && completedPlan.partialRefetchPages().isEmpty()
                && completedPlan.receiptMismatchChapters().isEmpty()
                && completedPlan.totalRefetchPages() == 0,
                "全部补齐后整书无补下需求");
        check("共 3 章：整章可跳过 3 章，整章补下 0 章，局部补页 0 页"
                        .equals(completedPlan.summaryText()),
                "补齐后摘要准确：" + completedPlan.summaryText());

        // Partial progress: B completed + trusted now skipped, C still whole.
        ComicIntegrityPlan.BookFillPlan intermediate = ComicIntegrityPlan.planBook(
                "book-1", List.of(chapterA, chapterBAfter, chapterC),
                Set.of("ch-A", "ch-B"));
        check(intermediate.skipWholeChapters().equals(List.of("ch-A", "ch-B"))
                && intermediate.wholeChaptersToDownload().equals(List.of("ch-C"))
                && intermediate.partialRefetchPages().isEmpty()
                && intermediate.totalRefetchPages() == 4
                && "共 3 章：整章可跳过 2 章，整章补下 1 章，局部补页 0 页"
                .equals(intermediate.summaryText()),
                "模拟部分补齐后摘要与总补页数准确");

        // 7. Input validation and immutable input copies.
        expectIllegalArgument(() -> new ComicIntegrityPlan.PageExpect(0, "p", 100L),
                "PageExpect index<=0 拒绝");
        expectIllegalArgument(() -> new ComicIntegrityPlan.PageExpect(1, " ", 100L),
                "PageExpect 空 pageId 拒绝");
        expectIllegalArgument(() -> new ComicIntegrityPlan.PageExpect(1, "p", 0L),
                "PageExpect expectedBytes=0 拒绝");
        expectIllegalArgument(() -> new ComicIntegrityPlan.PageExpect(1, "p", -2L),
                "PageExpect expectedBytes<-1 拒绝");
        expectIllegalArgument(() -> new ComicIntegrityPlan.PageLocal(0, true, 1L),
                "PageLocal index<=0 拒绝");
        expectIllegalArgument(() -> new ComicIntegrityPlan.PageLocal(1, true, -1L),
                "PageLocal negative byteLength 拒绝");
        expectIllegalArgument(() -> ComicIntegrityPlan.audit("ch",
                List.of(new ComicIntegrityPlan.PageExpect(1, "p1", 10L),
                        new ComicIntegrityPlan.PageExpect(1, "p2", 10L)), List.of()),
                "期望页 index 重复拒绝");
        expectIllegalArgument(() -> ComicIntegrityPlan.planBook(" ",
                List.of(), Set.of()), "planBook 空 workId 拒绝");
        expectIllegalArgument(() -> ComicIntegrityPlan.planBook("book",
                List.of(chapterA, chapterA), Set.of()), "planBook 重复 chapterKey 拒绝");

        List<ComicIntegrityPlan.PageExpect> mutableExpected = new ArrayList<>();
        mutableExpected.add(new ComicIntegrityPlan.PageExpect(1, "p1", 10L));
        List<ComicIntegrityPlan.PageLocal> mutableLocal = new ArrayList<>();
        mutableLocal.add(new ComicIntegrityPlan.PageLocal(1, true, 10L));
        ComicIntegrityPlan.ChapterInput copiedInput = new ComicIntegrityPlan.ChapterInput(
                "ch-copy", mutableExpected, mutableLocal);
        mutableExpected.clear();
        mutableLocal.clear();
        check(copiedInput.expected().size() == 1 && copiedInput.local().size() == 1
                && copiedInput.audit().complete(), "ChapterInput 持有不可变输入副本");

        System.out.println("PASS " + checks + " S16ComicIntegrityChecks");
    }
}
