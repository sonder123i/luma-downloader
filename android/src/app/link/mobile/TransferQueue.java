package app.link.mobile;

import java.util.*;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * In-process transfer queue. Android-free so ordering, pause and resume races can be
 * checked on a JVM. Each id has at most one writer: activate() hands out a run token,
 * begin() refuses it once the item was paused or removed, and a resume is refused until
 * the previous writer has released the slot.
 *
 * Two tokens are kept per entry on purpose. `generation` changes on pause as well as on
 * activate, so a queued run that was paused while the service was still starting cannot
 * begin. `startToken` changes only on activate, so a delayed onStartCommand can tell
 * whether the request it carries still belongs to the current entry, and accept() drops
 * one that was paused-and-resumed or discarded-and-restarted in the meantime.
 */
final class TransferQueue {
    // Leave room for two transfers while two previous jobs merge or publish.
    // Local SAF copies never wait behind workers blocked on network policy.
    static ExecutorService workers(boolean localCopy) {
        return Executors.newFixedThreadPool(localCopy ? 1 : 4, job -> {
            Thread thread=new Thread(job,localCopy ? "luma-copy" : "luma-video");
            thread.setDaemon(true);
            return thread;
        });
    }
    enum State { QUEUED, RUNNING, PAUSED }
    private static final class Entry {
        final String id;
        State state=State.QUEUED;
        int generation;
        int startToken;
        boolean writer;
        boolean resumed;
        Entry(String id){this.id=id;}
    }
    private final LinkedHashMap<String,Entry> entries=new LinkedHashMap<>();
    /** Queue-wide, so a token from any earlier run is always older than a later one. */
    private int tokens;

    /** True when a start may be requested: new, or paused with no writer still stopping. */
    synchronized boolean canStart(String id) {
        Entry entry=entries.get(id);
        return entry==null || (entry.state==State.PAUSED && !entry.writer);
    }
    /** Reserve a queued run and return its token, or -1 when already scheduled. */
    synchronized int activate(String id) {
        Entry entry=entries.get(id);
        boolean wasPaused=false;
        if(entry==null) {entry=new Entry(id); entries.put(id,entry);}
        else if(entry.writer || entry.state!=State.PAUSED) return -1;
        else wasPaused=true;
        entry.state=State.QUEUED;
        entry.resumed=wasPaused;
        entry.generation=++tokens;
        entry.startToken=entry.generation;
        return entry.generation;
    }
    /**
     * Rolls back an activate() whose startForegroundService call threw before reaching
     * onStartCommand: restores PAUSED if the entry already existed as PAUSED, else removes it.
     */
    synchronized void rollbackActivate(String id,int token) {
        Entry entry=entries.get(id);
        if(entry==null || entry.writer || entry.startToken!=token) return;
        if(entry.resumed) {
            entry.state=State.PAUSED;
            entry.generation=++tokens;
        } else {
            entries.remove(id);
        }
    }
    /**
     * The state the owner of this start token should act on, or null when the token is no
     * longer current: the item was discarded, discarded and restarted, or paused and
     * resumed since the request was built. A paused item still reports PAUSED, so the
     * caller can record the request without treating it as newly queued.
     */
    synchronized State accept(String id,int token) {
        Entry entry=entries.get(id);
        if(entry==null || entry.startToken!=token) return null;
        return entry.state;
    }
    /** Take the writer slot for a queued run; false when the token is stale, paused or busy. */
    synchronized boolean begin(String id,int generation) {
        Entry entry=entries.get(id);
        if(entry==null || entry.writer || entry.state!=State.QUEUED || entry.generation!=generation) return false;
        entry.state=State.RUNNING; entry.writer=true; return true;
    }
    /** Release the writer slot, keeping the state so a paused item survives its writer. */
    synchronized void end(String id) {
        Entry entry=entries.get(id);
        if(entry!=null) entry.writer=false;
    }
    /** End this writer's claim while keeping the entry (used by net-held pause to keep a PAUSED entry). */
    synchronized boolean endWriterForKeep(String id,int token) {
        Entry entry=entries.get(id);
        if(entry==null || entry.startToken!=token || !entry.writer)return false;
        entry.writer=false;
        return true;
    }
    /** A rejected or duplicate callback never owns a live writer, even for the same token. */
    synchronized boolean dropUnstarted(String id,int token) {
        Entry entry=entries.get(id);
        if(entry==null || entry.startToken!=token || entry.writer)return false;
        entries.remove(id);
        return true;
    }
    /** Retire only this generation, atomically with release of the writer. */
    synchronized boolean finish(String id,int token,boolean abort) {
        Entry entry=entries.get(id);
        if(entry==null || entry.startToken!=token || !entry.writer)return false;
        entry.writer=false;
        if(!abort && entry.state==State.PAUSED)return false;
        entries.remove(id);
        return true;
    }
    /** Pause a queued or running item and invalidate its run token; null when not pausable. */
    synchronized State pause(String id) {
        return pauseToken(id,null);
    }
    /** Pause only when entry belongs to expectedToken (null means any); stale workers never pause a new entry. */
    synchronized State pauseToken(String id,Integer expectedToken) {
        Entry entry=entries.get(id);
        if(entry==null || entry.state==State.PAUSED) return null;
        if(expectedToken!=null && entry.startToken!=expectedToken.intValue()) return null;
        State previous=entry.state;
        entry.state=State.PAUSED;
        entry.generation=++tokens;
        return previous;
    }
    /** Clear the entry; refused while a writer still owns the task files. */
    synchronized int revision(String id) {
        Entry entry=entries.get(id);
        return entry==null ? 0 : entry.generation;
    }
    synchronized boolean removeConfirmed(String id,int revision) {
        return revision(id)==revision && remove(id);
    }
    synchronized boolean remove(String id) {
        Entry entry=entries.get(id);
        if(entry==null) return true;
        if(entry.writer) return false;
        entries.remove(id);
        return true;
    }
    synchronized State state(String id) {
        Entry entry=entries.get(id);
        return entry==null?null:entry.state;
    }
    synchronized boolean active(String id) {
        State state=state(id);
        return state==State.QUEUED || state==State.RUNNING;
    }
    synchronized boolean hasWriter(String id) {
        Entry entry=entries.get(id);
        return entry!=null && entry.writer;
    }
    /** Entries that still need the service; a paused item with a live writer keeps it. */
    synchronized int activeCount() {
        int count=0;
        for(Entry entry:entries.values()) if(entry.state!=State.PAUSED || entry.writer) count++;
        return count;
    }
    /** Ids queued or running, in submission order. Paused items are not included. */
    synchronized List<String> activeIds() {
        List<String> ids=new ArrayList<>();
        for(Entry entry:entries.values())
            if(entry.state==State.QUEUED || entry.state==State.RUNNING) ids.add(entry.id);
        return ids;
    }
    synchronized List<String> ids() {
        return new ArrayList<>(entries.keySet());
    }
    synchronized String signature() {
        StringBuilder out=new StringBuilder();
        for(Entry entry:entries.values())
            out.append(entry.id).append(':').append(entry.state).append(entry.writer?'w':'q').append(',');
        return out.toString();
    }
}
