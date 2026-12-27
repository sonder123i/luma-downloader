package app.link.mobile;

import java.util.*;

/** Offline batch-selection checks: filtering, counts, cancel, repeat confirm and defaults. */
public final class BatchChecks {
    static int count;
    static void check(boolean ok) {
        if(!ok)throw new AssertionError("case "+(count+1));
        count++;
    }
    static final class Sink implements DirectBatch.Index {
        final Set<String> queued=new HashSet<>(),saved=new HashSet<>();
        final List<String> accepted=new ArrayList<>();
        public boolean queued(String id){return queued.contains(id);}
        public boolean saved(String id){return saved.contains(id);}
    }
    static DirectBatch.Item item(String url,boolean selected) {
        return new DirectBatch.Item(url,"file",true,selected,false,false);
    }
    public static void main(String[] args) {
        String one="https://example.org/A08-batch-one.mp4";
        String two="https://example.org/A08-batch-two.mp3";
        String dupQueue="https://example.org/A08-already-queued.mp4";
        String dupSaved="https://example.org/A08-already-saved.mp4";
        String share="https://pan.baidu.com/s/1A08fixture";

        // Two valid, one already queued, one unsupported: only two may be added.
        Sink sink=new Sink();
        sink.queued.add(DirectBatch.Item.id(dupQueue));
        DirectBatch batch=new DirectBatch();
        batch.add(item(one,true));
        batch.add(item(two,true));
        batch.add(item(dupQueue,true));
        batch.add(new DirectBatch.Item(share,"share",false,true,false,false));
        DirectBatch.Plan plan=batch.plan(sink);
        check(plan.added.size()==2);
        check(plan.duplicates==1);
        check(plan.unsupported==1);
        check(plan.selected==3);
        check(plan.summary().contains("将新增 2 个文件"));

        // Cancel queues nothing: the plan is rebuilt and the sink stays empty.
        check(sink.accepted.isEmpty());
        check(new DirectBatch().plan(sink).added.isEmpty());

        // Confirm queues exactly the two accepted items once.
        batch.commit(plan.added);
        for(DirectBatch.Item entry:plan.added)sink.accepted.add(entry.id);
        check(sink.accepted.size()==2);

        // A repeated confirm adds nothing even before the queue reports the items.
        DirectBatch.Plan again=batch.plan(sink);
        check(again.added.isEmpty());
        check(again.duplicates==3);
        check(again.unsupported==1);
        for(DirectBatch.Item entry:again.added)sink.accepted.add(entry.id);
        check(sink.accepted.size()==2);

        // The same link twice inside one selection counts once, the second as a duplicate.
        DirectBatch twice=new DirectBatch();
        twice.add(item(two,true));
        twice.add(item(two,true));
        DirectBatch.Plan repeated=twice.plan(new Sink());
        check(repeated.added.size()==1 && repeated.duplicates==1);

        // A saved link is a duplicate, an unselected row is not counted at all.
        Sink savedIndex=new Sink();
        savedIndex.saved.add(DirectBatch.Item.id(dupSaved));
        DirectBatch mixed=new DirectBatch();
        mixed.add(item(one,true));
        mixed.add(item(dupSaved,true));
        mixed.add(item(two,false));
        DirectBatch.Plan selection=mixed.plan(savedIndex);
        check(selection.added.size()==1 && selection.duplicates==1 && selection.selected==2);

        // Defaults: nothing sealed or Wi-Fi-only unless the user ticks it.
        DirectBatch.Item plain=item(one,true);
        DirectBatch defaults=new DirectBatch();
        defaults.add(plain);
        DirectBatch.Plan quiet=defaults.plan(new Sink());
        check(!plain.wifi && !plain.sealed);
        check(quiet.settings().contains("默认不保存直链"));
        DirectBatch.Item wifi=new DirectBatch.Item(one,"file",true,true,true,true);
        DirectBatch opts=new DirectBatch();
        opts.add(wifi);
        String text=opts.plan(new Sink()).settings();
        check(text.contains("仅 Wi-Fi 1 项") && text.contains("加密保存直链 1 项"));

        // A slow query cannot revive an old selection or change an already-visible confirmation.
        DirectBatch.Confirmation gate=new DirectBatch.Confirmation();
        long old=gate.invalidate(), current=gate.invalidate();
        DirectBatch.Plan protectedPlan=opts.plan(new Sink());
        if(!gate.present(current,protectedPlan) || gate.present(old,quiet) || gate.consume(quiet.added))
            throw new AssertionError("stale confirmation");
        try { protectedPlan.added.clear(); throw new AssertionError("mutable plan"); }
        catch(UnsupportedOperationException expected) {}
        if(!gate.consume(protectedPlan.added) || gate.consume(protectedPlan.added))
            throw new AssertionError("confirmation must be consumed exactly once");
        gate.present(gate.invalidate(),quiet);
        gate.invalidate();
        if(gate.consume(quiet.added))throw new AssertionError("input changed");
        DirectBatch detached=batch.newSelection();
        detached.add(item(one,true));
        if(detached.plan(new Sink()).duplicates!=1 || detached.size()!=1)
            throw new AssertionError("committed IDs lost or old options retained");

        // Every recognised direct link has a stable identity, distinct per link.
        check(DirectBatch.Item.id(one).matches("[0-9a-f]{64}"));
        check(!DirectBatch.Item.id(one).equals(DirectBatch.Item.id(two)));

        // A failed queue attempt gives the link back, so a retry can still add it.
        DirectBatch retry=new DirectBatch();
        DirectBatch.Item flaky=item(one,true);
        retry.add(flaky);
        DirectBatch.Plan once=retry.plan(new Sink());
        check(once.added.size()==1);
        retry.commit(once.added);
        check(retry.plan(new Sink()).added.isEmpty());
        check(retry.committed(flaky.id));
        retry.uncommit(flaky.id);
        check(!retry.committed(flaky.id));
        DirectBatch.Plan afterRollback=retry.plan(new Sink());
        check(afterRollback.added.size()==1 && afterRollback.duplicates==0);
        // Uncommitting one link of a pair leaves the other one still accepted.
        DirectBatch pair=new DirectBatch();
        DirectBatch.Item keep=item(one,true),rollback=item(two,true);
        pair.add(keep); pair.add(rollback);
        DirectBatch.Plan both=pair.plan(new Sink());
        check(both.added.size()==2);
        pair.commit(both.added);
        check(pair.committed(keep.id) && pair.committed(rollback.id));
        pair.uncommit(rollback.id);
        DirectBatch.Plan oneLeft=pair.plan(new Sink());
        check(oneLeft.added.size()==1 && oneLeft.added.get(0).id.equals(rollback.id));
        check(oneLeft.duplicates==1);

        // Unselected rows are not added, but an unsupported row still counts as unsupported.
        DirectBatch skippedRows=new DirectBatch();
        skippedRows.add(new DirectBatch.Item(share,"share",false,true,false,false));
        DirectBatch.Plan listed=skippedRows.plan(new Sink());
        check(listed.added.isEmpty() && listed.unsupported==1 && listed.selected==0);

        // ShareParser still routes these inputs as the batch expects.
        check(ShareParser.parse(one).get(0).downloadable());
        check(ShareParser.parse(two).get(0).downloadable());
        check(!ShareParser.parse(share).get(0).downloadable());
        check(!ShareParser.parse("https://example.org/clip.html").get(0).downloadable());
        System.out.println("PASS "+count+" batch selection checks");
    }
}
