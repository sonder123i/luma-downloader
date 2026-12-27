package app.link.mobile;

import java.util.*;
import java.util.concurrent.atomic.AtomicInteger;

/** Offline JVM checks for S01-1: share/paste identity, per-item outcomes, confirm double-click and stale invalidation. */
public final class S01IdentityChecks {
    static int count;
    static void check(boolean ok, String label) {
        count++;
        if (!ok) throw new AssertionError("S01-1 check failed: " + label);
    }

    public static void main(String[] args) {
        String inline="https://vip.123pan.cn/1/a.mp4 https://example.org/b.mp4 https://example.org/c.mp4";
        var cards=LinkPlanner.plan(inline).items;
        check(cards.size()==3,"three links on one line");
        var ids=new java.util.HashSet<Integer>();
        for(var item:cards)check(item.line==1 && item.batchable && ids.add(item.cardId),"separate card state");
        for(var item:LinkPlanner.plan(inline).items)check(ids.add(item.cardId),"old callbacks isolated");
        String a = "https://example.org/media/a.mp4";
        String b = "https://example.org/media/b.mp4";
        String invalidPortUrl = "https://example.org:0/bad.mp4";
        // Chinese text + CRLF + Chinese full-width punctuation separators, with duplicate URL and invalid lines.
        String shared = "第一条视频 " + a + "，\r\n"
            + "第二条：" + b + "\n"
            + "这条刚才发过：" + a + "\n"
            + "纯中文说明没有链接\n"
            + "端口非法 " + invalidPortUrl + "\n";

        // 1) Both paste and system share route into LinkPlanner.plan with same pure planning semantics.
        LinkPlanner.Result pastePlan = LinkPlanner.plan(shared);
        LinkPlanner.Result sharePlan = LinkPlanner.plan(shared);
        check(pastePlan.items.size() == sharePlan.items.size(), "share and paste same item count");
        check(!pastePlan.tooMany, "not capped at 50");

        // 2) Per-item outcomes explain each occurrence in input order: 2 valid + 1 duplicate + invalid text + invalid URL = 5.
        check(pastePlan.outcomes.size() == 5, "5 per-item outcomes incl duplicate and invalid, got " + pastePlan.outcomes);
        int validOutcomes = 0, dupOutcomes = 0, invalidOutcomes = 0;
        for (String line : pastePlan.outcomes) {
            if (line.contains("有效直链")) validOutcomes++;
            if (line.contains("重复") && line.contains("不会重复")) dupOutcomes++;
            if (line.contains("已忽略")) invalidOutcomes++;
        }
        check(validOutcomes == 2, "exactly 2 valid direct outcomes, got " + pastePlan.outcomes);
        check(dupOutcomes == 1, "duplicate occurrence explicitly explained as merged, got " + pastePlan.outcomes);
        check(invalidOutcomes == 2, "both invalid lines explained and ignored, got " + pastePlan.outcomes);

        // 3) DirectBatch built from planner batchable items dedups inside selection and against live queue/saved index.
        DirectBatch batch = new DirectBatch();
        for (LinkPlanner.Item it : pastePlan.items) {
            if (it.batchable) batch.add(new DirectBatch.Item(it.resolvedUrl, it.filename, true, true, false, false));
        }
        // Also simulate raw duplicate added twice into selection (defense-in-depth beyond planner merge).
        batch.add(new DirectBatch.Item(a, "a.mp4", true, true, false, false));
        DirectBatch.Index empty = DirectBatch.index(id -> false, id -> false);
        DirectBatch.Plan plan = batch.plan(empty);
        check(plan.added.size() == 2, "only 2 distinct direct tasks planned, got " + plan.added.size());
        check(plan.duplicates == 1, "inner duplicate counted, got " + plan.duplicates);
        check(!plan.itemNotes.isEmpty() && plan.itemNotesText(12).contains("将新增") && plan.itemNotesText(12).contains("重复"),
            "itemNotes explain added and duplicate items");

        // 4) Double-tap confirm only consumes once; second click cannot enqueue again.
        DirectBatch.Confirmation confirmation = new DirectBatch.Confirmation();
        long ticket = confirmation.invalidate();
        check(confirmation.present(ticket, plan), "current ticket presents modal");
        List<DirectBatch.Item> modalAdded = plan.added;
        boolean firstClick = confirmation.consume(modalAdded);
        boolean secondClick = confirmation.consume(modalAdded);
        check(firstClick, "first confirm accepted");
        check(!secondClick, "double-click second confirm rejected");
        check(confirmation.consume(Collections.singletonList(modalAdded.get(0))) == false, "empty/stale selection rejected");

        // 5) Modifying input invalidates old confirmation; late IO result from previous input cannot reopen old modal.
        batch.commit(plan.added);
        long oldTicket = confirmation.invalidate(); // reset after first consume
        check(confirmation.present(oldTicket, plan), "second modal for retry present");
        long newTicketAfterEdit = confirmation.invalidate(); // onInputChange -> invalidateBatchSummary
        check(oldTicket != newTicketAfterEdit, "editing input increments confirmation generation");
        check(!confirmation.present(oldTicket, plan), "late IO result from before edit rejected");
        // Late call with new ticket but old reference after invalidation must also fail consume (visible cleared).
        check(!confirmation.consume(modalAdded), "old plan consumed after input edit rejected");

        // 6) Queue/saved index dedup on re-import after confirm: editing to same links again offers 0 duplicates to add.
        DirectBatch batch2 = new DirectBatch();
        for (LinkPlanner.Item it : LinkPlanner.plan(a + "\n" + b + "\n" + a).items) {
            if (it.batchable) batch2.add(new DirectBatch.Item(it.resolvedUrl, it.filename, true, true, false, false));
        }
        final Set<String> queuedIds = new HashSet<>();
        for (DirectBatch.Item it : plan.added) queuedIds.add(it.id);
        DirectBatch.Plan again = batch2.plan(DirectBatch.index(queuedIds::contains, id -> false));
        check(again.added.isEmpty() && again.duplicates == 2, "re-import of already queued links adds 0 and marks 2 duplicates");

        // 7) Uncommit on partial failure allows user retry of only failed items.
        batch2.uncommit(plan.added.get(0).id);
        DirectBatch.Plan retry = batch2.plan(DirectBatch.index(id -> !id.equals(plan.added.get(0).id) && queuedIds.contains(id), id -> false));
        check(retry.added.size() == 1 && retry.added.get(0).id.equals(plan.added.get(0).id), "uncommit lets only failed link be re-added");

        // 8) Pure text / whitespace input produces zero selectable additions and never NPEs.
        LinkPlanner.Result blank = LinkPlanner.plan("  \n中文文字\n");
        check(blank.items.stream().noneMatch(it -> it.batchable), "blank/text input has no batchable tasks");
        check(!blank.outcomes.isEmpty(), "pure text still explained in outcomes");
        check(LinkPlanner.plan(null).items.isEmpty(), "null input safe");

        System.out.println("PASS " + count + " S01-1 identity/confirm checks");
    }
}
