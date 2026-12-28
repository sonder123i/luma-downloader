package app.link.mobile;

import java.util.*;
import java.util.concurrent.*;

/**
 * Offline queue checks: queued vs running, immediate pause behind a large task, resume
 * races, writer exclusivity and removal boundaries. No Android types are involved.
 */
public final class QueueChecks {
    static int count;
    static void check(boolean ok) {
        if(!ok)throw new AssertionError("case "+(count+1));
        count++;
    }
    static String id(char c) {return String.valueOf(c).repeat(64);}

    public static void main(String[] args) throws Exception {
        // A queued item is not running, and a running item is not queued.
        TransferQueue queue=new TransferQueue();
        int a=queue.activate(id('a'));
        check(a>0 && queue.state(id('a'))==TransferQueue.State.QUEUED);
        check(!queue.active(id('b')));
        check(queue.begin(id('a'),a));
        check(queue.state(id('a'))==TransferQueue.State.RUNNING);
        check(queue.hasWriter(id('a')));

        // A second run for the same id is refused while the first owns it.
        check(queue.activate(id('a'))<0);

        // A queued item behind a running one pauses at once and never begins.
        int b=queue.activate(id('b'));
        check(queue.state(id('b'))==TransferQueue.State.QUEUED);
        check(queue.pause(id('b'))==TransferQueue.State.QUEUED);
        check(queue.state(id('b'))==TransferQueue.State.PAUSED);
        // The service reaching the stale token must not start it.
        check(!queue.begin(id('b'),b));
        check(queue.state(id('b'))==TransferQueue.State.PAUSED);
        // Its own writer slot was never taken.
        check(!queue.hasWriter(id('b')));

        // Resume while the old writer still unwinds is refused, then allowed.
        check(queue.hasWriter(id('a')));
        check(queue.activate(id('a'))<0);
        queue.end(id('a'));
        check(!queue.hasWriter(id('a')));
        // A finished run leaves the queue, which is what makes a resume possible again.
        check(queue.remove(id('a')));
        int again=queue.activate(id('a'));
        check(again>0 && queue.begin(id('a'),again));

        // Pausing a running item invalidates the token of that run too.
        check(queue.pause(id('a'))==TransferQueue.State.RUNNING);
        check(queue.state(id('a'))==TransferQueue.State.PAUSED);
        check(!queue.begin(id('a'),again));

        // A paused item keeps its writer until that writer ends, so removal waits for it.
        check(queue.hasWriter(id('a')));
        check(!queue.remove(id('a')));
        queue.end(id('a'));
        check(queue.remove(id('a')));

        // Removing a paused item with no writer works; its ciphertext is then cleared elsewhere.
        int c=queue.activate(id('c'));
        check(queue.begin(id('c'),c));
        queue.pause(id('c'));
        queue.end(id('c'));
        check(queue.remove(id('c')));
        check(queue.state(id('c'))==null);

        // Nothing left needs the service once every item is paused and unwound.
        TransferQueue idle=new TransferQueue();
        int d=idle.activate(id('d'));
        check(idle.activeCount()==1);
        check(idle.begin(id('d'),d));
        idle.pause(id('d'));
        // A paused item with a live writer still needs the service to finish unwinding.
        check(idle.activeCount()==1);
        idle.end(id('d'));
        check(idle.activeCount()==0);
        // A queued item paused before it ever started needs no service at all.
        check(idle.activate(id('d'))>0);
        idle.pause(id('d'));
        check(idle.activeCount()==0);

        // Batch pause touches only items in the queue; a completed id is simply absent.
        TransferQueue many=new TransferQueue();
        for(char x:new char[]{'e','f','g'})many.activate(String.valueOf(x).repeat(64));
        many.begin(id('e'),1);
        check(many.pause(id('e'))!=null);
        check(many.pause(id('f'))!=null);
        check(many.pause(id('g'))!=null);
        check(many.pause(id('z'))==null);
        check(many.state(id('h'))==null);
        // Only the paused item whose writer is still unwinding keeps the service alive.
        check(many.activeCount()==1);

        // Items run in submission order and a queued item keeps its own token.
        TransferQueue ordered=new TransferQueue();
        int ti=ordered.activate(id('i'));
        int tj=ordered.activate(id('j'));
        List<String> order=ordered.ids();
        check(order.equals(Arrays.asList(id('i'),id('j'))));
        check(ti>0 && tj>ti);
        check(ordered.begin(id('i'),ti));
        // The next item is still queued, so it holds no writer of its own.
        check(!ordered.hasWriter(id('j')));
        check(ordered.state(id('j'))==TransferQueue.State.QUEUED);
        // Once the first writer ends and leaves, the next one runs in submission order.
        ordered.end(id('i'));
        check(ordered.remove(id('i')));
        check(ordered.begin(id('j'),tj));
        check(ordered.hasWriter(id('j')) && !ordered.hasWriter(id('i')));

        // Stale tokens from an earlier generation never win after a pause and resume.
        TransferQueue race=new TransferQueue();
        int old=race.activate(id('k'));
        race.pause(id('k'));
        int fresh=race.activate(id('k'));
        check(fresh>old);
        check(!race.begin(id('k'),old));
        check(race.begin(id('k'),fresh));

        // A duplicate start while queued is refused, so a re-tap cannot double-queue.
        check(race.activate(id('k'))<0);

        // Signature changes when state changes, so the task page re-renders.
        TransferQueue sig=new TransferQueue();
        String empty=sig.signature();
        sig.activate(id('l'));
        String queued=sig.signature();
        check(!empty.equals(queued));
        sig.begin(id('l'),1);
        check(!queued.equals(sig.signature()));

        // Concurrent pause/resume storms never leave two writers for one id.
        final TransferQueue storm=new TransferQueue();
        final String shared=id('m');
        final java.util.concurrent.atomic.AtomicInteger writers=new java.util.concurrent.atomic.AtomicInteger();
        final java.util.concurrent.atomic.AtomicBoolean overlap=new java.util.concurrent.atomic.AtomicBoolean();
        ExecutorService pool=Executors.newFixedThreadPool(4);
        List<Future<?>> tasks=new ArrayList<>();
        for(int t=0;t<4;t++)tasks.add(pool.submit(()->{
            for(int i=0;i<400;i++) {
                int token=storm.activate(shared);
                if(token<0) {Thread.yield(); continue;}
                if(storm.begin(shared,token)) {
                    if(writers.incrementAndGet()!=1)overlap.set(true);
                    storm.pause(shared);
                    writers.decrementAndGet();
                    storm.end(shared);
                    storm.remove(shared);
                }
            }
        }));
        for(Future<?> task:tasks)task.get();
        pool.shutdown();
        check(!overlap.get());
        check(!storm.hasWriter(shared));

        // Behind a large running task, a queued item pauses at once and never starts:
        // the service reaches its stale token after the first transfer finishes.
        final TransferQueue live=new TransferQueue();
        final List<String> started=Collections.synchronizedList(new ArrayList<>());
        ExecutorService serial=Executors.newSingleThreadExecutor();
        final CountDownLatch bigStarted=new CountDownLatch(1);
        final CountDownLatch release=new CountDownLatch(1);
        String big=id('n'),small=id('o');
        int bigToken=live.activate(big);
        int smallToken=live.activate(small);
        Future<?> bigRun=serial.submit(()->{
            if(!live.begin(big,bigToken))return;
            started.add("big");
            bigStarted.countDown();
            try{release.await(5,TimeUnit.SECONDS);}catch(InterruptedException ignored){}
            live.end(big);
            live.remove(big);
        });
        check(bigStarted.await(5,TimeUnit.SECONDS));
        // The small item is only queued; pausing it here must stop it before it begins.
        check(live.state(small)==TransferQueue.State.QUEUED);
        check(live.pause(small)!=null);
        release.countDown();
        bigRun.get(5,TimeUnit.SECONDS);
        Future<?> smallRun=serial.submit(()->{
            if(!live.begin(small,smallToken)) {
                if(live.state(small)==TransferQueue.State.PAUSED)started.add("paused");
                return;
            }
            started.add("small");
        });
        smallRun.get(5,TimeUnit.SECONDS);
        serial.shutdown();
        check(!started.contains("small"));
        check(started.contains("big"));
        check(live.state(small)==TransferQueue.State.PAUSED);
        // Resuming after the big task is gone queues it again with a new token.
        int resumed=live.activate(small);
        check(resumed>smallToken && live.begin(small,resumed));

        // Completed and legacy ids are not in the queue, so batch pause cannot touch them.
        String done=id('p'),legacy=id('q');
        check(live.state(done)==null && live.state(legacy)==null);
        check(live.pause(done)==null && live.pause(legacy)==null);
        check(!live.active(done) && !live.active(legacy));
        check(live.remove(done) && live.remove(legacy));
        check(live.state(done)==null && live.state(legacy)==null);
        // The paused item that was really in the queue is the only one still scheduled.
        check(live.state(small)==TransferQueue.State.RUNNING);
        check(live.activeCount()==1);

        // A delayed onStartCommand after a pause must not be treated as newly queued: the
        // start token survives pause, so accept() reports PAUSED and the caller records that.
        TransferQueue delayed=new TransferQueue();
        int pendingToken=delayed.activate(id('r'));
        check(delayed.accept(id('r'),pendingToken)==TransferQueue.State.QUEUED);
        check(delayed.pause(id('r'))!=null);
        check(delayed.accept(id('r'),pendingToken)==TransferQueue.State.PAUSED);
        check(!delayed.begin(id('r'),pendingToken));
        // Resume then issues a new start token, and the old request is no longer accepted.
        int resumedToken=delayed.activate(id('r'));
        check(resumedToken!=pendingToken);
        check(delayed.accept(id('r'),pendingToken)==null);
        check(delayed.accept(id('r'),resumedToken)==TransferQueue.State.QUEUED);

        // Discard then restart creates a new entry; the discarded request must be dropped.
        TransferQueue reused=new TransferQueue();
        int firstRun=reused.activate(id('s'));
        check(reused.remove(id('s')));
        check(reused.accept(id('s'),firstRun)==null);
        int secondRun=reused.activate(id('s'));
        check(secondRun>firstRun);
        check(reused.accept(id('s'),firstRun)==null);
        check(reused.accept(id('s'),secondRun)==TransferQueue.State.QUEUED);

        // A token for an id that was never queued is rejected instead of creating an entry.
        TransferQueue unknown=new TransferQueue();
        check(unknown.accept(id('t'),7)==null);
        check(unknown.state(id('t'))==null);
        check(unknown.ids().isEmpty());

        // Pausing an item that was never activated is refused, so a stale tap changes nothing.
        check(unknown.pause(id('t'))==null);
        check(unknown.ids().isEmpty());

        // An idle stop leaves a user-paused item in place; a failed begin() must not have
        // removed the owned bookkeeping that marks it as this instance's item.
        TransferQueue idleStop=new TransferQueue();
        int heldToken=idleStop.activate(id('u'));
        idleStop.pause(id('u'));
        check(!idleStop.begin(id('u'),heldToken));
        check(idleStop.state(id('u'))==TransferQueue.State.PAUSED);
        check(idleStop.activeCount()==0);
        // The entry survives, so the task page can still show 已暂停 and resume it.
        check(idleStop.ids().contains(id('u')));
        check(idleStop.remove(id('u')));
        check(idleStop.ids().isEmpty());

        // An aborted service reports every non-running item as interrupted instead.
        TransferQueue abort=new TransferQueue();
        abort.activate(id('v'));
        abort.activate(id('w'));
        abort.pause(id('w'));
        // A paused item still counts as kept when nothing is running: idle, not aborted.
        check(abort.activeCount()==1);
        for(String id:abort.ids())abort.remove(id);
        check(abort.ids().isEmpty());
        check(abort.activeCount()==0);

        // activeIds lists only what still needs a run, in submission order.
        TransferQueue orderedActive=new TransferQueue();
        orderedActive.activate(id('x'));
        orderedActive.activate(id('y'));
        orderedActive.activate(id('z'));
        orderedActive.pause(id('y'));
        check(orderedActive.activeIds().equals(Arrays.asList(id('x'),id('z'))));
        check(orderedActive.ids().equals(Arrays.asList(id('x'),id('y'),id('z'))));

        // A09: rollbackActivate restores PAUSED on resume failure and removes brand-new entries.
        TransferQueue rb=new TransferQueue();
        int rbNew=rb.activate(id('1'));
        check(rb.state(id('1'))==TransferQueue.State.QUEUED);
        rb.rollbackActivate(id('1'),rbNew);
        check(rb.state(id('1'))==null && rb.activeCount()==0);

        int rbPause=rb.activate(id('2'));
        check(rb.begin(id('2'),rbPause));
        rb.pause(id('2'));
        rb.end(id('2'));
        int rbResume=rb.activate(id('2'));
        check(rb.state(id('2'))==TransferQueue.State.QUEUED);
        rb.rollbackActivate(id('2'),rbResume-1); // stale token ignored
        check(rb.state(id('2'))==TransferQueue.State.QUEUED);
        rb.rollbackActivate(id('2'),rbResume);
        check(rb.state(id('2'))==TransferQueue.State.PAUSED && rb.activeCount()==0);
        int rbRetry=rb.activate(id('2'));
        check(rbRetry>rbResume && rb.accept(id('2'),rbResume)==null);
        check(rb.accept(id('2'),rbRetry)==TransferQueue.State.QUEUED && rb.begin(id('2'),rbRetry));

        // A delayed queued runnable loses the race to a newer writer in the two-worker pool.
        check(!rb.finish(id('2'),rbResume,true));
        check(!rb.begin(id('2'),rbRetry));
        check(!rb.dropUnstarted(id('2'),rbRetry));
        check(rb.hasWriter(id('2')) && !rb.canStart(id('2')));
        int other=rb.activate(id('3'));
        check(rb.begin(id('3'),other) && rb.activeCount()==2);
        check(rb.finish(id('3'),other,false) && rb.activeCount()==1);
        rb.pause(id('2'));
        check(!rb.finish(id('2'),rbRetry,false) && rb.canStart(id('2')));
        check(!rb.finish(id('2'),rbRetry,true));
        check(rb.dropUnstarted(id('2'),rbRetry) && rb.ids().isEmpty());

        // Token-scoped net pause never pauses a replacement task with a newer startToken.
        TransferQueue tq=new TransferQueue();
        int oldToken=tq.activate(id('4'));
        check(tq.dropUnstarted(id('4'),oldToken));
        int newToken=tq.activate(id('4'));
        check(newToken!=oldToken && tq.pauseToken(id('4'),oldToken)==null);
        check(tq.state(id('4'))==TransferQueue.State.QUEUED && tq.accept(id('4'),newToken)!=null);
        check(tq.pauseToken(id('4'),newToken)==TransferQueue.State.QUEUED && tq.state(id('4'))==TransferQueue.State.PAUSED);
        check(tq.canStart(id('4')));

        // Old confirmation after automatic resume and another pause (same phase).
        int confirmed=tq.revision(id('4'));
        int autoResumeToken=tq.activate(id('4'));
        check(!tq.removeConfirmed(id('4'),confirmed));
        check(tq.pauseToken(id('4'),autoResumeToken)==TransferQueue.State.QUEUED);
        check(!tq.removeConfirmed(id('4'),confirmed));
        check(tq.removeConfirmed(id('4'),tq.revision(id('4'))));
        check(!tq.removeConfirmed(id('4'),confirmed));

        System.out.println("PASS "+count+" queue state checks");
    }
}