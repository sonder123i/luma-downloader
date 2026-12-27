package app.link.mobile;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;

/**
 * Pure-JDK comic page/chapter integrity audit and book-level missing-page fill
 * planner for S16.
 *
 * <p>All inputs are immutable snapshots; this class performs no file IO and
 * never deletes anything. Extra local files with unknown page indices are only
 * counted and reported, never removed by directory-difference rules.</p>
 */
public final class ComicIntegrityPlan {
    private ComicIntegrityPlan() {}

    public record PageExpect(int index, String pageId, long expectedBytes,
                             String expectedSha256HexOrNull) {
        public PageExpect {
            if (index <= 0) throw new IllegalArgumentException("页面 index 必须从 1 开始");
            pageId = requireText(pageId, "pageId");
            if (expectedBytes != -1L && expectedBytes <= 0L)
                throw new IllegalArgumentException("expectedBytes 必须大于 0，或 -1 表示未知");
            expectedSha256HexOrNull = normalizeHash(expectedSha256HexOrNull);
        }

        public PageExpect(int index, String pageId, long expectedBytes) {
            this(index, pageId, expectedBytes, null);
        }
    }

    public record PageLocal(int index, boolean present, long byteLength,
                            String sha256HexOrNull) {
        public PageLocal {
            if (index <= 0) throw new IllegalArgumentException("页面 index 必须从 1 开始");
            if (byteLength < 0L) throw new IllegalArgumentException("byteLength 不能为负数");
            sha256HexOrNull = normalizeHash(sha256HexOrNull);
        }

        public PageLocal(int index, boolean present, long byteLength) {
            this(index, present, byteLength, null);
        }
    }

    public record ChapterAudit(String chapterKey, int expectedCount, int presentValidCount,
                               List<Integer> missingIndices,
                               List<Integer> toRefetchIndices,
                               List<Integer> neverDownloadedIndices,
                               List<Integer> corruptOrMismatchedIndices,
                               int extraUnknownFilesCount,
                               boolean complete, boolean receiptEligible,
                               List<String> warnings, String reason) {
        public ChapterAudit {
            chapterKey = requireText(chapterKey, "chapterKey");
            if (expectedCount < 0 || presentValidCount < 0
                    || presentValidCount > expectedCount || extraUnknownFilesCount < 0)
                throw new IllegalArgumentException("章节审计计数无效");
            missingIndices = intListCopy(missingIndices, "missingIndices");
            toRefetchIndices = intListCopy(toRefetchIndices, "toRefetchIndices");
            neverDownloadedIndices = intListCopy(neverDownloadedIndices,
                    "neverDownloadedIndices");
            corruptOrMismatchedIndices = intListCopy(corruptOrMismatchedIndices,
                    "corruptOrMismatchedIndices");
            warnings = stringListCopy(warnings, "warnings");
            reason = reason == null ? "" : reason;
            receiptEligible = complete;
        }
    }

    public record ChapterInput(String chapterKey, List<PageExpect> expected,
                               List<PageLocal> local) {
        public ChapterInput {
            chapterKey = requireText(chapterKey, "chapterKey");
            if (expected == null) throw new IllegalArgumentException("expected 不能为空");
            if (local == null) throw new IllegalArgumentException("local 不能为空");
            expected = listCopy(expected, "expected");
            local = listCopy(local, "local");
        }

        public ChapterAudit audit() {
            return ComicIntegrityPlan.audit(chapterKey, expected, local);
        }
    }

    public record BookFillPlan(String workId,
                               List<String> skipWholeChapters,
                               List<String> wholeChaptersToDownload,
                               Map<String, List<Integer>> partialRefetchPages,
                               List<String> receiptMismatchChapters,
                               List<ChapterAudit> audits,
                               int totalRefetchPages) {
        public BookFillPlan {
            workId = requireText(workId, "workId");
            skipWholeChapters = stringListCopy(skipWholeChapters, "skipWholeChapters");
            wholeChaptersToDownload = stringListCopy(wholeChaptersToDownload,
                    "wholeChaptersToDownload");
            receiptMismatchChapters = stringListCopy(receiptMismatchChapters,
                    "receiptMismatchChapters");
            audits = listCopy(audits, "audits");
            LinkedHashMap<String, List<Integer>> pagesCopy = new LinkedHashMap<>();
            if (partialRefetchPages != null) {
                for (Map.Entry<String, List<Integer>> entry : partialRefetchPages.entrySet()) {
                    if (entry.getKey() == null || entry.getValue() == null)
                        throw new IllegalArgumentException("partialRefetchPages 含空项");
                    pagesCopy.put(entry.getKey(), intListCopy(entry.getValue(),
                            "partialRefetchPages"));
                }
            }
            partialRefetchPages = Collections.unmodifiableMap(pagesCopy);
            if (totalRefetchPages < 0)
                throw new IllegalArgumentException("totalRefetchPages 不能为负数");
        }

        /** Input chapter order is preserved; partial page count excludes whole-chapter downloads. */
        public String summaryText() {
            int partialPages = 0;
            for (List<Integer> pages : partialRefetchPages.values())
                partialPages += pages.size();
            return "共 " + audits.size() + " 章：整章可跳过 "
                    + skipWholeChapters.size() + " 章，整章补下 "
                    + wholeChaptersToDownload.size() + " 章，局部补页 "
                    + partialPages + " 页";
        }

        public ChapterAudit auditFor(String chapterKey) {
            if (chapterKey == null) return null;
            for (ChapterAudit audit : audits)
                if (audit.chapterKey().equals(chapterKey)) return audit;
            return null;
        }
    }

    /**
     * Audit one chapter. Expected pages are sorted by index; missing files and
     * present-but-length/sha-mismatched files are separated but both require
     * refetch. Extra unknown-index local files are counted only and never deleted.
     */
    public static ChapterAudit audit(String chapterKey, List<PageExpect> expectedPages,
                                     List<PageLocal> localPages) {
        String key = requireText(chapterKey, "chapterKey");
        if (expectedPages == null) throw new IllegalArgumentException("expectedPages 不能为空");
        if (localPages == null) throw new IllegalArgumentException("localPages 不能为空");

        TreeMap<Integer, PageExpect> expectedByIndex = new TreeMap<>();
        for (PageExpect page : expectedPages) {
            if (page == null) throw new IllegalArgumentException("期望页不能为空");
            if (expectedByIndex.putIfAbsent(page.index(), page) != null)
                throw new IllegalArgumentException("期望页 index 重复：" + page.index());
        }
        LinkedHashMap<Integer, PageLocal> localByIndex = new LinkedHashMap<>();
        for (PageLocal page : localPages) {
            if (page == null) throw new IllegalArgumentException("本地页不能为空");
            localByIndex.putIfAbsent(page.index(), page);
        }

        int extraUnknown = 0;
        for (PageLocal local : localPages)
            if (!expectedByIndex.containsKey(local.index())) extraUnknown++;

        List<Integer> neverDownloaded = new ArrayList<>();
        List<Integer> corruptOrMismatched = new ArrayList<>();
        List<Integer> missing = new ArrayList<>();
        List<String> warnings = new ArrayList<>();
        int presentValid = 0;

        for (Map.Entry<Integer, PageExpect> entry : expectedByIndex.entrySet()) {
            int index = entry.getKey();
            PageExpect expect = entry.getValue();
            PageLocal local = localByIndex.get(index);
            if (local == null || !local.present()) {
                neverDownloaded.add(index);
                missing.add(index);
                continue;
            }
            boolean corrupt = local.byteLength() <= 0L;
            if (!corrupt && expect.expectedBytes() > 0L
                    && local.byteLength() != expect.expectedBytes()) {
                corrupt = true;
            }
            if (!corrupt && expect.expectedSha256HexOrNull() != null
                    && local.sha256HexOrNull() != null
                    && !expect.expectedSha256HexOrNull().equals(local.sha256HexOrNull())) {
                corrupt = true;
            }
            if (corrupt) {
                corruptOrMismatched.add(index);
                missing.add(index);
                continue;
            }
            presentValid++;
            if (expect.expectedBytes() <= 0L) {
                warnings.add("第 " + index + " 页预期大小未知（expectedBytes="
                        + expect.expectedBytes() + "），核验降级为本地存在、字节数>0 与可用摘要比对");
            }
            if (expect.expectedSha256HexOrNull() != null && local.sha256HexOrNull() == null) {
                warnings.add("第 " + index + " 页本地未提供 SHA-256，仅按存在与长度核验");
            }
        }
        if (extraUnknown > 0) {
            warnings.add("存在 " + extraUnknown + " 个非期望序号的本地残留文件，仅计数提醒，不会自动删除");
        }

        int expectedCount = expectedByIndex.size();
        boolean complete = expectedCount > 0
                && neverDownloaded.isEmpty() && corruptOrMismatched.isEmpty();
        String reason;
        if (expectedCount == 0) {
            reason = "章节期望页为空，不能视为完整成书";
        } else if (complete) {
            reason = "全页核验通过，可出具整章回执";
        } else {
            List<String> details = new ArrayList<>();
            if (!neverDownloaded.isEmpty())
                details.add("缺失 " + neverDownloaded.size() + " 页");
            if (!corruptOrMismatched.isEmpty())
                details.add("损坏或长度/摘要不符 " + corruptOrMismatched.size() + " 页");
            reason = "章节不完整：" + String.join("，", details)
                    + "，需补下 " + missing.size() + " 页";
        }
        return new ChapterAudit(key, expectedCount, presentValid, missing, missing,
                neverDownloaded, corruptOrMismatched, extraUnknown, complete, complete,
                warnings, reason);
    }

    /**
     * Build a book-level fill plan in input chapter order. A trusted receipt only
     * skips a chapter when local audit is also complete; receipt/local mismatch
     * never skips and refetches only missing or corrupt pages.
     */
    public static BookFillPlan planBook(String workId, List<ChapterInput> chapters,
                                        Set<String> trustedChapterKeysWithValidReceipts) {
        String wid = requireText(workId, "workId");
        if (chapters == null) throw new IllegalArgumentException("chapters 不能为空");
        Set<String> trusted = new HashSet<>();
        if (trustedChapterKeysWithValidReceipts != null) {
            for (String key : trustedChapterKeysWithValidReceipts)
                if (key != null) trusted.add(key.trim());
        }
        List<String> skipWhole = new ArrayList<>();
        List<String> wholeDownload = new ArrayList<>();
        LinkedHashMap<String, List<Integer>> partialPages = new LinkedHashMap<>();
        List<String> receiptMismatch = new ArrayList<>();
        List<ChapterAudit> audits = new ArrayList<>();
        Set<String> seenKeys = new HashSet<>();
        int totalRefetch = 0;

        for (ChapterInput chapter : chapters) {
            if (chapter == null) throw new IllegalArgumentException("章节输入不能为空");
            String key = chapter.chapterKey();
            if (!seenKeys.add(key))
                throw new IllegalArgumentException("章节 key 重复：" + key);
            ChapterAudit audit = chapter.audit();
            audits.add(audit);
            boolean trustedReceipt = trusted.contains(key);
            if (trustedReceipt && audit.complete()) {
                skipWhole.add(key);
                continue;
            }
            if (trustedReceipt && !audit.complete()) {
                receiptMismatch.add(key);
            }
            List<Integer> refetch = audit.toRefetchIndices();
            totalRefetch += refetch.size();
            if (refetch.isEmpty()) continue;
            if (audit.presentValidCount() == 0) {
                wholeDownload.add(key);
            } else {
                partialPages.put(key, refetch);
            }
        }
        return new BookFillPlan(wid, skipWhole, wholeDownload, partialPages,
                receiptMismatch, audits, totalRefetch);
    }

    private static String normalizeHash(String value) {
        if (value == null) return null;
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed.toLowerCase(Locale.ROOT);
    }

    private static String requireText(String value, String label) {
        if (value == null || value.trim().isEmpty())
            throw new IllegalArgumentException(label + " 不能为空");
        return value.trim();
    }

    private static <T> List<T> listCopy(List<T> values, String label) {
        if (values == null) throw new IllegalArgumentException(label + " 不能为空");
        List<T> copy = new ArrayList<>();
        for (T value : values) {
            if (value == null) throw new IllegalArgumentException(label + " 不能包含空项");
            copy.add(value);
        }
        return Collections.unmodifiableList(copy);
    }

    private static List<String> stringListCopy(List<String> values, String label) {
        return listCopy(values, label);
    }

    private static List<Integer> intListCopy(List<Integer> values, String label) {
        if (values == null) throw new IllegalArgumentException(label + " 不能为空");
        List<Integer> copy = new ArrayList<>();
        for (Integer value : values) {
            if (value == null) throw new IllegalArgumentException(label + " 不能包含空值");
            copy.add(value);
        }
        return Collections.unmodifiableList(copy);
    }
}
