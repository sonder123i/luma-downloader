package app.link.mobile;

import java.util.*;
import java.util.regex.*;

/**
 * Pure selection/preview state for chapter pickers on both platforms.
 * - Clicking a title only previews; ticking changes selection.
 * - Filtering never mutates selection; hidden selected count is explicit.
 * - Clearing the last item keeps zero selection.
 * - Batch changes support one-level undo; refresh preserves selection by stable key.
 * - Downloaded-only state relies on verified receipt keys, never same-name files.
 */
final class ComicSelection {
    private final LinkedHashSet<String> selected = new LinkedHashSet<>();
    private final Set<String> downloadedReceiptKeys = new HashSet<>();
    private LinkedHashSet<String> undoSnapshot = null;
    private String previewKey = null;
    private List<String> allKeys = new ArrayList<>();

    static final class Summary {
        final int selectedCount, visibleSelectedCount, hiddenSelectedCount, filteredCount;
        final String previewKey;
        final List<String> orderedKeys;
        Summary(int sel, int visSel, int hidSel, int filtered, String previewKey, List<String> ordered) {
            this.selectedCount = sel; this.visibleSelectedCount = visSel; this.hiddenSelectedCount = hidSel;
            this.filteredCount = filtered; this.previewKey = previewKey; this.orderedKeys = ordered;
        }
    }

    void refreshCatalog(List<ComicPlan.Chapter> chapters, List<ComicPlan.Group> groups) {
        List<ComicPlan.Chapter> ordered = ComicPlan.defaultChapterOrder(chapters, groups);
        Set<String> valid = new HashSet<>();
        List<String> keys = new ArrayList<>();
        for (ComicPlan.Chapter c : ordered) { valid.add(c.key()); keys.add(c.key()); }
        selected.retainAll(valid);
        allKeys = keys;
        if (previewKey != null && !valid.contains(previewKey)) previewKey = null;
        undoSnapshot = null;
    }

    void clickTitle(String key) { previewKey = key; }

    void setChecked(String key, boolean checked) {
        if (checked) selected.add(key); else selected.remove(key);
    }

    void toggleAllVisible(Collection<String> visibleKeys) {
        List<String> present = new ArrayList<>();
        for (String k : visibleKeys) if (allKeys.contains(k)) present.add(k);
        boolean allOn = !present.isEmpty() && selected.containsAll(present);
        undoSnapshot = new LinkedHashSet<>(selected);
        if (allOn) selected.removeAll(present); else selected.addAll(present);
    }

    void invertVisible(Collection<String> visibleKeys) {
        undoSnapshot = new LinkedHashSet<>(selected);
        for (String k : visibleKeys) {
            if (!allKeys.contains(k)) continue;
            if (!selected.remove(k)) selected.add(k);
        }
    }

    /** Range like "1-3,8" over the currently visible filtered list (1-based). */
    int applyRange(String rangeText, List<String> visibleKeys) {
        if (rangeText == null) return 0;
        Matcher m = Pattern.compile("^(\\d+)(?:-(\\d+))?$").matcher("");
        int added = 0;
        undoSnapshot = new LinkedHashSet<>(selected);
        for (String token : rangeText.split(",")) {
            token = token.trim();
            if (token.isEmpty()) continue;
            m = Pattern.compile("^(\\d+)(?:-(\\d+))?$").matcher(token);
            if (!m.matches()) throw new IllegalArgumentException("invalid range token");
            int a = Integer.parseInt(m.group(1));
            int b = m.group(2) == null ? a : Integer.parseInt(m.group(2));
            if (a > b) { int tmp = a; a = b; b = tmp; }
            for (int i = a; i <= b; i++) {
                if (i >= 1 && i <= visibleKeys.size() && allKeys.contains(visibleKeys.get(i - 1))) {
                    if (selected.add(visibleKeys.get(i - 1))) added++;
                }
            }
        }
        return added;
    }

    void clear() { undoSnapshot = new LinkedHashSet<>(selected); selected.clear(); }

    boolean undo() {
        if (undoSnapshot == null) return false;
        selected.clear();
        selected.addAll(undoSnapshot);
        undoSnapshot = null;
        return true;
    }

    /** Only called with keys from verified task receipts. */
    void setDownloadedReceipts(Collection<String> receiptKeys) {
        downloadedReceiptKeys.clear();
        downloadedReceiptKeys.addAll(receiptKeys);
    }

    int selectOnlyNotDownloaded() {
        undoSnapshot = new LinkedHashSet<>(selected);
        int before = selected.size();
        selected.removeAll(downloadedReceiptKeys);
        return before - selected.size();
    }

    Summary summary(Collection<String> visibleKeys) {
        int vis = 0;
        for (String k : visibleKeys) if (selected.contains(k)) vis++;
        List<String> ordered = new ArrayList<>();
        for (String k : allKeys) if (selected.contains(k)) ordered.add(k);
        // Keep explicit user selection order for orderedKeys where not in allKeys
        for (String k : selected) if (!ordered.contains(k)) ordered.add(k);
        return new Summary(selected.size(), vis, selected.size() - vis, visibleKeys.size(), previewKey, ordered);
    }
}
