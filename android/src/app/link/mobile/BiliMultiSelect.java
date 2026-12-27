package app.link.mobile;

import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

/**
 * Pure multi-selection rules for Bilibili parts (A11-013 / A11-014).
 * Preview and selection are separate: this class never holds a preview index, a stream URL
 * or a token, and filtering never mutates the selection set.
 */
final class BiliMultiSelect {
    /** Per-confirmation cap so an accidental select-all on a 500-episode show cannot flood the API. */
    static final int MAX_BATCH = 50;

    private BiliMultiSelect() {}

    static final class Summary {
        final int selectedCount, visibleSelectedCount, hiddenSelectedCount;
        final boolean visibleAllSelected;

        Summary(int selectedCount, int visibleSelectedCount, int hiddenSelectedCount, boolean visibleAllSelected) {
            this.selectedCount = selectedCount;
            this.visibleSelectedCount = visibleSelectedCount;
            this.hiddenSelectedCount = hiddenSelectedCount;
            this.visibleAllSelected = visibleAllSelected;
        }

        String label() {
            String base = "已勾选 " + selectedCount + " 集";
            return hiddenSelectedCount > 0
                    ? base + " · 其中 " + hiddenSelectedCount + " 集被筛选隐藏" : base;
        }
    }

    /** Immutable add/remove. */
    static Set<Long> toggle(Set<Long> selected, long cid, boolean checked) {
        LinkedHashSet<Long> next = new LinkedHashSet<>(selected);
        if (checked) next.add(cid);
        else next.remove(cid);
        return next;
    }

    /** Select-all-visible / clear-visible: only touches visible cids; hidden selections survive. */
    static Set<Long> toggleVisible(Set<Long> selected, Collection<Long> visibleCids, boolean checked) {
        LinkedHashSet<Long> next = new LinkedHashSet<>(selected);
        for (Long cid : visibleCids) {
            if (cid == null) continue;
            if (checked) next.add(cid);
            else next.remove(cid);
        }
        return next;
    }

    /** Indices into parts whose number or title matches the query; never touches selection. */
    static List<Integer> filterIndices(List<Long> cids, List<Integer> numbers, List<String> titles, String query) {
        List<Integer> out = new ArrayList<>();
        if (cids.size() != numbers.size() || cids.size() != titles.size()) {
            throw new IllegalArgumentException("part metadata length mismatch");
        }
        String q = query == null ? "" : query.trim().toLowerCase(Locale.ROOT);
        String pageToken = q.startsWith("p") ? q.substring(1) : q;
        boolean exactNumber = pageToken.matches("[0-9]{1,4}");
        for (int i = 0; i < cids.size(); i++) {
            if (q.isEmpty()) {
                out.add(i);
                continue;
            }
            String numStr = Integer.toString(numbers.get(i));
            String title = titles.get(i) == null ? "" : titles.get(i).toLowerCase(Locale.ROOT);
            if (exactNumber ? numStr.equals(pageToken.replaceFirst("^0+(?=\\d)", "")) : title.contains(q)) {
                out.add(i);
            }
        }
        return out;
    }

    static Summary summary(Set<Long> selected, Collection<Long> allCids, Collection<Long> visibleCids) {
        Set<Long> valid = validInAll(selected, allCids);
        int visSel = 0;
        for (Long cid : visibleCids) if (cid != null && valid.contains(cid)) visSel++;
        boolean allVis = !visibleCids.isEmpty() && visSel == visibleCids.size();
        return new Summary(valid.size(), visSel, valid.size() - visSel, allVis);
    }

    /** Drop stale cids (e.g. re-parsed video no longer has a previously checked part). */
    static Set<Long> prune(Set<Long> selected, List<Long> allCids) {
        return validInAll(selected, allCids);
    }

    /** Expand selected cids in canonical episode order, capped at MAX_BATCH. */
    static List<Long> orderedSelectedCids(Set<Long> selected, List<Long> allCids) {
        Set<Long> valid = validInAll(selected, allCids);
        List<Long> out = new ArrayList<>();
        for (Long cid : allCids) {
            if (cid != null && valid.contains(cid) && !out.contains(cid) && out.size() < MAX_BATCH) {
                out.add(cid);
            }
        }
        return out;
    }

    private static Set<Long> validInAll(Set<Long> selected, Collection<Long> allCids) {
        LinkedHashSet<Long> allowed = new LinkedHashSet<>();
        for (Long c : allCids) if (c != null) allowed.add(c);
        LinkedHashSet<Long> valid = new LinkedHashSet<>();
        for (Long c : selected) if (c != null && allowed.contains(c)) valid.add(c);
        return valid;
    }

    /** Outcome of a range spec like "1-3,8". On invalid syntax, ok=false and cids is empty. */
    static final class RangeParse {
        final boolean ok;
        final List<Long> cids = new ArrayList<>();
        final List<Integer> ignoredOutOfRange = new ArrayList<>();
        private Set<Long> orderedSelection = new LinkedHashSet<>();

        private RangeParse(boolean ok) { this.ok = ok; }

        String summary(int existingSelectedBefore, Set<Long> after) {
            int added = Math.max(0, after.size() - existingSelectedBefore);
            String s = "已加入 " + added + " 集勾选（当前共 " + after.size() + " 集）";
            if (!ignoredOutOfRange.isEmpty()) s += "，忽略超出范围的集号 " + ignoredOutOfRange.size() + " 个";
            return s;
        }
    }

    /**
     * Parse "1-3,8" (supports Chinese comma, spaces, hyphen/en-dash, optional P prefix per token).
     * Requires exact integer page numbers from parts' page values (NOT list index, since pages may skip numbers).
     * Never mutates input selection on invalid input.
     */
    static Set<Long> selectionAfterRange(Set<Long> currentSelected, RangeParse parsed) {
        return parsed.ok ? new LinkedHashSet<>(parsed.orderedSelection) : new LinkedHashSet<>(currentSelected);
    }

    static RangeParse parseRangeSpec(String spec, Set<Long> currentSelected, List<Long> allCids, List<Integer> numbers) {
        RangeParse invalid = new RangeParse(false);
        invalid.orderedSelection = new LinkedHashSet<>(currentSelected);
        if (allCids.size() != numbers.size()) throw new IllegalArgumentException("part metadata length mismatch");
        if (spec == null) return invalid;
        String s = spec.trim().replace('，', ',').replace('–', '-').replace('—', '-');
        if (s.isEmpty()) return invalid;
        String[] tokens = s.split(",", -1);
        List<Integer> requested = new ArrayList<>();
        for (String raw : tokens) {
            String tok = raw.trim().toLowerCase(Locale.ROOT);
            if (tok.startsWith("p")) tok = tok.substring(1).trim();
            if (tok.isEmpty()) return invalid;
            try {
                if (tok.contains("-")) {
                    String[] ends = tok.split("-", -1);
                    if (ends.length != 2) return invalid;
                    String ea = ends[0].trim(), eb = ends[1].trim();
                    if (ea.startsWith("p")) ea = ea.substring(1).trim();
                    if (eb.startsWith("p")) eb = eb.substring(1).trim();
                    int a = parsePositive(ea), b = parsePositive(eb);
                    if (a < 0 || b < 0 || a > b || (b - a) > 2000) return invalid;
                    for (int v = a; v <= b; v++) requested.add(v);
                } else {
                    int v = parsePositive(tok);
                    if (v < 0) return invalid;
                    requested.add(v);
                }
            } catch (Exception e) {
                return invalid;
            }
        }
        RangeParse out = new RangeParse(true);
        Set<Long> merged = new LinkedHashSet<>(currentSelected);
        Set<Long> cidsOut = new LinkedHashSet<>();
        for (int page : requested) {
            boolean found = false;
            for (int i = 0; i < numbers.size(); i++) {
                if (numbers.get(i) == page) {
                    cidsOut.add(allCids.get(i));
                    merged.add(allCids.get(i));
                    found = true;
                    break;
                }
            }
            if (!found && !out.ignoredOutOfRange.contains(page)) out.ignoredOutOfRange.add(page);
        }
        // Preserve canonical episode order in the merged set for predictable summaries.
        LinkedHashSet<Long> ordered = new LinkedHashSet<>();
        for (int i = 0; i < numbers.size(); i++) if (merged.contains(allCids.get(i))) ordered.add(allCids.get(i));
        out.cids.addAll(cidsOut);
        out.orderedSelection = ordered;
        return out;
    }

    private static int parsePositive(String t) {
        if (!t.matches("[0-9]{1,4}")) throw new NumberFormatException();
        int v = Integer.parseInt(t);
        if (v <= 0) throw new NumberFormatException();
        return v;
    }

    /** Only a successful service acceptance consumes a selected part. */
    static final class Submission {
        private final Set<Long> remaining;
        private final int total, preferred;
        private int fallbackCount;

        Submission(Set<Long> chosen, int preferred) {
            this.remaining = new LinkedHashSet<>(chosen);
            this.total = remaining.size();
            this.preferred = preferred;
        }

        void accepted(long cid, int quality) {
            if (remaining.remove(cid) && preferred > 0 && preferred != quality) fallbackCount++;
        }
        int added() { return total - remaining.size(); }
        Set<Long> remaining() { return new LinkedHashSet<>(remaining); }
        String summary() {
            String text = "已加入 " + added() + " 集";
            if (fallbackCount > 0) text += "，其中 " + fallbackCount + " 集按实际可用画质下载";
            if (!remaining.isEmpty()) text += "，其余 " + remaining.size() + " 集未加入，已保留勾选";
            return text;
        }
    }

    static final class TargetQuality {
        final int quality; // 0 = automatic (each part's default)
        TargetQuality(int quality) { this.quality = Math.max(0, quality); }
        String shortLabel() {
            switch (quality) {
                case 0: return "自动";
                case 80: return "1080P";
                case 64: return "720P";
                case 32: return "480P";
                default: return "画质编号 " + quality;
            }
        }
        String label() { return quality == 0 ? "自动（各集默认画质）" : "指定画质 " + shortLabel() + "（不可用集按实际可用画质）"; }
    }

    static List<String> previewLabels(Set<Long> selected, List<Long> allCids, List<Integer> numbers) {
        List<Long> ord = orderedSelectedCids(selected, allCids);
        List<String> labels = new ArrayList<>();
        for (Long cid : ord) {
            int idx = allCids.indexOf(cid);
            if (idx >= 0) labels.add("P" + numbers.get(idx));
        }
        return labels;
    }

    /** Pure value for a resolved stream so batch planning stays JVM-testable without org.json or Android. */
    static final class Resolved {
        final String url, audio, name, ref, identity;
        final int quality;
        final boolean separateAudio;
        final long cid;
        final List<String> videoAlternates, audioAlternates;

        Resolved(String url, String audio, String name, int quality, boolean separateAudio) {
            this(url, audio, name, quality, separateAudio, 0L, null, null);
        }

        Resolved(String url, String audio, String name, int quality, boolean separateAudio,
                 long cid, String ref, String identity) {
            this(url, audio, name, quality, separateAudio, cid, ref, identity,
                    Collections.<String>emptyList(), Collections.<String>emptyList());
        }

        Resolved(String url, String audio, String name, int quality, boolean separateAudio,
                 long cid, String ref, String identity,
                 List<String> videoAlternates, List<String> audioAlternates) {
            this.url = url; this.audio = audio; this.name = name;
            this.quality = quality; this.separateAudio = separateAudio;
            this.cid = cid; this.ref = ref; this.identity = identity;
            this.videoAlternates = videoAlternates == null ? Collections.<String>emptyList() : new ArrayList<>(videoAlternates);
            this.audioAlternates = audioAlternates == null ? Collections.<String>emptyList() : new ArrayList<>(audioAlternates);
        }

        boolean valid() {
            return url != null && url.startsWith("https://") && quality > 0 && name != null && !name.isEmpty();
        }
    }

    interface Resolver {
        Resolved resolve(long cid, int preferredQuality) throws Exception;
    }

    /** Optional cancellation and pacing hook between episode resolutions. */
    interface Gate {
        boolean stillValid();
        void pauseBetweenParts() throws Exception;
    }

    /** Result of planning a batch before touching any download service. */
    static final class BatchPlan {
        final List<Resolved> toEnqueue = new ArrayList<>();
        int skippedDuplicates, skippedInvalid, skippedAlreadyBlocked, qualityFallbacks;
        boolean cancelled;
    }

    static BatchPlan planBatch(Set<Long> selected, List<Long> allCids, int preferredQuality,
                               Resolver resolver, java.util.function.Predicate<String> alreadyBlocked) {
        return planBatch(selected, allCids, preferredQuality, resolver, alreadyBlocked, null);
    }

    /**
     * Expand selected cids in canonical episode order. Only cids passed in selected are resolved;
     * filter-hidden selections are included because selection and filtering are independent.
     * Confirmation happens before calling this method; cancelling never calls it.
     * Interruption or an invalid gate stops cleanly without counting remaining parts as invalid.
     */
    static BatchPlan planBatch(Set<Long> selected, List<Long> allCids, int preferredQuality,
                               Resolver resolver, java.util.function.Predicate<String> alreadyBlocked,
                               Gate gate) {
        BatchPlan plan = new BatchPlan();
        Set<Long> chosen = validInAll(selected, allCids);
        Set<Long> seen = new LinkedHashSet<>();
        boolean fetchedOne = false;
        for (Long cid : allCids) {
            if (gate != null && !gate.stillValid()) { plan.cancelled = true; break; }
            if (Thread.currentThread().isInterrupted()) { plan.cancelled = true; break; }
            if (cid == null || !chosen.contains(cid) || seen.contains(cid)) continue;
            seen.add(cid);
            if (plan.toEnqueue.size() >= MAX_BATCH) break;
            try {
                if (fetchedOne && gate != null) gate.pauseBetweenParts();
            } catch (InterruptedException interrupted) {
                Thread.currentThread().interrupt();
                plan.cancelled = true;
                break;
            } catch (java.util.concurrent.CancellationException cancelledByCaller) {
                // Never swallow coroutine cancellation: outer handler restores unsubmitted checks.
                throw cancelledByCaller;
            } catch (Exception interrupted) {
                plan.cancelled = true;
                break;
            }
            if (gate != null && !gate.stillValid()) { plan.cancelled = true; break; }
            if (Thread.currentThread().isInterrupted()) { plan.cancelled = true; break; }
            try {
                Resolved r = resolver.resolve(cid, preferredQuality);
                fetchedOne = true;
                if (r == null || !r.valid()) { plan.skippedInvalid++; continue; }
                if (preferredQuality > 0 && r.quality != preferredQuality) plan.qualityFallbacks++;
                String key = r.identity != null ? "id:" + r.identity : r.name + "#" + r.quality;
                if (alreadyBlocked != null && alreadyBlocked.test(key)) { plan.skippedAlreadyBlocked++; continue; }
                plan.toEnqueue.add(r);
            } catch (java.io.InterruptedIOException interrupted) {
                // A SocketTimeoutException on one episode must not discard the remaining selection.
                // Only a real thread interrupt (user cancelled the coroutine/job) stops the batch.
                if (Thread.currentThread().isInterrupted()
                        || !(interrupted instanceof java.net.SocketTimeoutException)) {
                    Thread.currentThread().interrupt();
                    plan.cancelled = true;
                    break;
                }
                plan.skippedInvalid++;
            } catch (Exception ignored) {
                if (ignored instanceof java.util.concurrent.CancellationException) throw (java.util.concurrent.CancellationException) ignored;
                if (Thread.currentThread().isInterrupted()) {
                    plan.cancelled = true;
                    break;
                }
                plan.skippedInvalid++;
            }
        }
        return plan;
    }

    static String summaryText(BatchPlan plan) {
        if (plan.cancelled) return "批量入队已取消";
        int skipped = plan.skippedInvalid + plan.skippedAlreadyBlocked;
        String base = "已加入 " + plan.toEnqueue.size() + " 集";
        if (plan.qualityFallbacks > 0) base += "（其中 " + plan.qualityFallbacks + " 集按实际可用画质下载）";
        return skipped == 0 ? base : base + "，跳过 " + skipped + " 集（已存在或地址不可用）";
    }
}
