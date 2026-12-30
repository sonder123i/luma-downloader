package app.link.mobile;

import android.app.*;
import android.content.*;
import android.content.pm.ServiceInfo;
import android.net.*;
import android.os.*;
import java.io.*;
import java.net.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;

/**
 * Bounded user-started transfers. Signed URLs never enter the task index.
 * One writer per task: a task keeps its writer slot, and its lock on the private files,
 * until the transfer method returns; a pause only invalidates the token so a queued run
 * is skipped instead of starting, and a resume is refused while the old writer unwinds.
 */
public final class TransferService extends Service {
    static final String STORE="linkTransfers", CHANNEL="transfers";
    static final int NOTICE_ONGOING=31, NOTICE_DONE=32;
    static final Map<String,Intent> pending=new ConcurrentHashMap<>();
    /** Queued, running and paused items in submission order. Guarded by its own lock. */
    static final TransferQueue queue=new TransferQueue();
    static final String ACTION_PAUSE_ALL="app.link.PAUSE_ALL_MEDIA";
    private static final ExecutorService socketCloser=Executors.newCachedThreadPool();
    private static final Map<String,ActiveHandle> activeHandles=new ConcurrentHashMap<>();

    private static final class ActiveHandle {
        final Object waitMonitor=new Object();
        final boolean wifiOnly;
        final String taskId;
        volatile boolean waiting;
        volatile boolean holdsNetSlot;
        long last;
        LiveMux live;
        ActiveHandle(boolean wifiOnly,String taskId) { this.wifiOnly=wifiOnly;this.taskId=taskId; }
        final AtomicBoolean cancelled=new AtomicBoolean();
        final Set<HttpURLConnection> connections=ConcurrentHashMap.newKeySet();
        void track(HttpURLConnection c) {
            if(c==null)return;
            if(cancelled.get()) { socketCloser.execute(()->{try{c.disconnect();}catch(RuntimeException ignored){}}); return; }
            connections.add(c);
            if(cancelled.get() && connections.remove(c)) {
                socketCloser.execute(()->{try{c.disconnect();}catch(RuntimeException ignored){}});
            }
        }
        void untrack(HttpURLConnection c) {
            if(c!=null) connections.remove(c);
        }
        /** Close all live sockets (for NetGuard policy change) without marking user cancellation. */
        void closeConnections() {
            List<HttpURLConnection> copy=new ArrayList<>(connections);
            for(HttpURLConnection c:copy) {
                connections.remove(c);
                socketCloser.execute(()->{try{c.disconnect();}catch(RuntimeException ignored){}});
            }
            synchronized(waitMonitor){waitMonitor.notifyAll();}
        }
        void abort() {
            cancelled.set(true);
            closeConnections();
        }
    }

    /** Ids this service instance accepted, so onDestroy clears only its own leftovers. */
    final Map<String,Integer> owned=new ConcurrentHashMap<>();
    final ExecutorService worker=TransferQueue.workers(false);
    private final ExecutorService copies=TransferQueue.workers(true);

    private void dispatch(Intent request,String id,String name,int token) {
        Uri doc=request.getParcelableExtra("doc");
        ExecutorService executor=doc!=null && isLocalProvider(doc) ? copies : worker;
        executor.execute(()->run(request,id,name,token));
    }
    private final Semaphore networkSlots=new Semaphore(2,true);
    private final Semaphore local=new Semaphore(2,true);
    private final Set<ActiveHandle> writers=ConcurrentHashMap.newKeySet();
    private final Handler main=new Handler(Looper.getMainLooper());
    private TransferWakeLock cpu;
    private volatile int latestStart;
    SharedPreferences prefs;
    volatile boolean closing,timedOut,aborted;

    private final Runnable netGuardListener = new Runnable() {
        public void run() {
            if(closing)return;
            NetGuard guard=NetGuard.get();
            // Active writers that are now blocked pause as net-held (release worker slot, never manual pause).
            for(ActiveHandle handle:writers) {
                String id=handleId.get(handle);
                if(id==null || !handle.holdsNetSlot)continue;
                if(guard.blocksOnline(handle.wifiOnly,id)) {
                    synchronized(handle) {
                        if(handle.holdsNetSlot)pauseForNet(getApplicationContext(),id,handle.wifiOnly);
                    }
                }
                synchronized(handle.waitMonitor){handle.waitMonitor.notifyAll();}
            }
            // Workers evaluate policy before claiming a slot. Do not pause local or stale callbacks.
            // Auto-release only net-held tasks when protection no longer blocks them.
            for(String heldId:new ArrayList<>(NetHold.heldIds())) {
                if(!NetHold.isNetHeld(heldId))continue;
                Intent req=pending.get(heldId);
                boolean wifiOnly=req!=null?req.getBooleanExtra("wifi",false):prefs.getBoolean(heldId+".wifi",false);
                if(guard.blocksTask(wifiOnly,heldId))continue;
                main.post(()->{ if(!closing)resumeHeldNow(heldId,req,wifiOnly); });
            }
            synchronized(waitGlobalMonitor){waitGlobalMonitor.notifyAll();}
        }
    };
    private final Map<ActiveHandle,String> handleId=new ConcurrentHashMap<>();

    private synchronized void updateCpu() {
        boolean busy=false;
        for(ActiveHandle handle:writers)if(!handle.waiting){busy=true;break;}
        cpu.update(!closing && busy,!closing && !writers.isEmpty());
    }

    private final Runnable renew=new Runnable() {
        public void run() {
            if(closing)return;
            updateCpu();
            main.postDelayed(this,240_000L);
        }
    };

    String stopped() {
        return ServiceExit.notice(timedOut);
    }

    /** Queued, running or paused; completed and legacy items are never in the queue. */
    private static final java.util.concurrent.atomic.AtomicBoolean reconciledOnce=new java.util.concurrent.atomic.AtomicBoolean();

    /**
     * After a process kill, onDestroy never runs and linkTransfers still says "排队中"/"传输中".
     * Normalize orphaned rows on first service/app contact so the task page offers resume instead
     * of a phantom queue entry. Never touches user-paused rows or live in-process writers.
     */
    static int reconcileOnStart(Context context) {
        if(!reconciledOnce.compareAndSet(false,true))return 0;
        SharedPreferences index=context.getSharedPreferences(STORE,MODE_PRIVATE);
        int changed=0;
        for(String key:index.getAll().keySet()) {
            if(!key.endsWith(".name"))continue;
            String id=key.substring(0,key.length()-5);
            if(!id.matches("[0-9a-f]{64}") || index.contains(id+".file"))continue;
            if(queue.state(id)!=null || queue.hasWriter(id) || pending.containsKey(id))continue;
            String current=index.getString(id,"");
            if(ServiceExit.orphanStatus(current,index.getBoolean(id+".paused",false),
                    queue.state(id)!=null, pending.containsKey(id), false, hasJournal(context,id))) {
                index.edit().putString(id,ServiceExit.notice(false)).apply();
                changed++;
            }
        }
        return changed;
    }

    static boolean scheduled(String id) {
        return !stateName(id).isEmpty();
    }
    static boolean paused(String id) {
        return "已暂停".equals(stateName(id));
    }
    /** A pause outlives the service only while its request is still in memory. */
    static String stateName(String id) {
        TransferQueue.State state=queue.state(id);
        if(state==null)return "";
        if(state==TransferQueue.State.QUEUED)return "排队中";
        if(state==TransferQueue.State.RUNNING)return "传输中";
        return pending.containsKey(id)?"已暂停":"";
    }
    /** Pause a queued or running item immediately; also disconnects an active socket. */
    static boolean pause(Context context,String id) {
        return pause(context,id,queue.revision(id));
    }
    static boolean pause(Context context,String id,int expectedRevision) {
        ActiveHandle handle;
        synchronized(queue) {
            if(queue.revision(id)!=expectedRevision)return false;
            if(queue.pause(id)==null && !NetHold.isNetHeld(id))return false;
            NetHold.markUserPaused(id);
            handle=activeHandles.get(id);
            context.getSharedPreferences(STORE,MODE_PRIVATE).edit().putBoolean(id+".paused",true).apply();
        }
        if(handle!=null)handle.abort();
        return true;
    }

    /** Pause for network policy only: marked heldByNet, never written as a manual pause. */
    static boolean pauseForNet(Context context,String id,boolean wifiOnly) {
        return pauseForNet(context,id,wifiOnly,null);
    }
    static boolean pauseForNet(Context context,String id,boolean wifiOnly,Integer expectedToken) {
        TransferQueue.State prev;
        ActiveHandle handle;
        synchronized(queue) {
            if(NetHold.isUserPaused(id))return false;
            prev=queue.pauseToken(id,expectedToken);
            if(prev==null)return false;
            NetHold.markNetHeld(id);
            handle=activeHandles.get(id);
            prefsSet(context,id,false,"流量保护暂停中 · 连回免费网络自动继续");
        }
        if(handle!=null)handle.closeConnections();
        synchronized(waitGlobalMonitor){waitGlobalMonitor.notifyAll();}
        return prev!=null;
    }

    private static final Object waitGlobalMonitor=new Object();

    private static void prefsSet(Context context,String id,boolean userPaused,String text) {
        context.getSharedPreferences(STORE,MODE_PRIVATE).edit().putBoolean(id+".paused",userPaused).putString(id,text).apply();
    }

    /** Re-queue a net-held task once its previous writer has finished unwinding. Never touches manual pauses. */
    void resumeHeldNow(String id,Intent req,boolean wifiOnly) {
        if(closing || req==null || pending.get(id)!=req || !NetGuard.get().isOnline()
                || NetGuard.get().blocksTask(wifiOnly,id))return;
        // Still the same live foreground service and persisted generation. Reuse the
        // queue reservation instead of deleting the only request and restarting the service.
        synchronized(queue) {
            if(!NetHold.isNetHeld(id) || pending.get(id)!=req || queue.state(id)!=TransferQueue.State.PAUSED
                    || queue.hasWriter(id) || prefs.getBoolean(id+".paused",false))return;
            int token=queue.activate(id);
            if(token<0)return;
            try {
                owned.put(id,token);
                dispatch(req,id,req.getStringExtra("name"),token);
                NetHold.markUserResumed(id);
                prefs.edit().putString(id,"排队中").apply();
            } catch(RejectedExecutionException stopped) {
                owned.remove(id,token);
                queue.rollbackActivate(id,token);
            }
        }
    }

    private boolean idleWithoutHolds() {
        synchronized(queue) {
            return !NetHold.needsService(queue.activeCount());
        }
    }

    private final Runnable checkHeld=new Runnable() {
        public void run() {
            if(closing)return;
            if(idleWithoutHolds()){stopSelfResult(latestStart);return;}
            if(NetHold.heldIds().isEmpty())return;
            for(String id:new ArrayList<>(NetHold.heldIds())) {
                Intent request=pending.get(id);
                if(request!=null)resumeHeldNow(id,request,request.getBooleanExtra("wifi",false));
            }
            if(queue.activeCount()==0)updateOngoingSummary("流量保护暂停中，连回免费网络自动继续",-2,null);
            main.postDelayed(this,3000L);
        }
    };

    // Keep IO outside the queue monitor. A busy id is never a free slot.
    private static final Set<String> reconciling=ConcurrentHashMap.newKeySet();

    static boolean hasJournal(Context context,String id) {
        return Publication.journal(new File(context.getFilesDir(),"transfers/"+id)).exists();
    }

    // The task page polls frequently. Never rehash a blocked large file on every tick.
    private static final Map<String,Long> retryAfter=new ConcurrentHashMap<>();

    static boolean needsCheck(Context context,String id) {
        if(!hasJournal(context,id))return false;
        if(queue.hasWriter(id))return false;
        Long after=retryAfter.get(id);
        if(after!=null && SystemClock.elapsedRealtime()<after)return true;
        return reconcile(context,id)==Publication.State.CHECK;
    }

    static Publication.State reconcile(Context context,String id) {
        if(!id.matches("[0-9a-f]{64}") || !reconciling.add(id))return Publication.State.CHECK;
        try {
            if(queue.hasWriter(id) || queue.active(id))return Publication.State.CHECK;
            Publication.State state=new MediaPublication(context,id).reconcile();
            if(state==Publication.State.CHECK)retryAfter.put(id,SystemClock.elapsedRealtime()+60000L);
            else retryAfter.remove(id);
            if(state==Publication.State.SAVED && queue.remove(id))pending.remove(id);
            return state;
        } finally {reconciling.remove(id);}
    }

    /**
     * User-confirmed reset of a stuck publication check WITHOUT deleting downloaded bytes or task metadata.
     * Never touches non-pending MediaStore rows; keeps checkpoint/segment files so resume continues from prefix.
     */
    static boolean resetPublicationForRetry(Context context,String id) {
        if(id==null || !id.matches("[0-9a-f]{64}") || !reconciling.add(id))return false;
        try {
            SharedPreferences index=context.getSharedPreferences(STORE,MODE_PRIVATE);
            if(index.contains(id+".file"))return false;
            if(queue.active(id) || queue.hasWriter(id))return false;
            MediaPublication store=new MediaPublication(context,id);
            boolean ok=Publication.resetForRetry(store.folder,store);
            if(!ok)return false;
            pending.remove(id);
            NetHold.forget(id);
            retryAfter.remove(id);
            // Keep .generation, .plan, .sealed and .paused=false so both session-pending resume and
            // re-import/BILI resume still pass generation and identity checks.
            index.edit().putBoolean(id+".paused",false)
                    .putString(id,"发布记录已重置，已保留断点，可继续或重新导入").apply();
            queue.remove(id);
            return !Publication.journal(store.folder).exists() && !index.contains(id+".file");
        } finally {reconciling.remove(id);}
    }

    static boolean isolateConflict(Context context,String id,String receipt,String token) {
        if(!id.matches("[0-9a-f]{64}") || !reconciling.add(id))return false;
        try {
            if(scheduled(id) || queue.hasWriter(id))return false;
            MediaPublication store=new MediaPublication(context,id);
            if(!Publication.isolateConflict(store.folder,store,receipt,token))return false;
            retryAfter.remove(id);
            pending.remove(id);
            NetHold.forget(id);
            queue.remove(id);
            return true;
        } finally {reconciling.remove(id);}
    }

    static boolean forget(Context context,String id) {
        if(!id.matches("[0-9a-f]{64}") || !reconciling.add(id))return false;
        try {
            if(scheduled(id) || queue.hasWriter(id) || hasJournal(context,id))return false;
            SharedPreferences index=context.getSharedPreferences(STORE,MODE_PRIVATE);
            if(!index.contains(id+".file"))return false;
            SharedPreferences.Editor editor=index.edit();
            for(String key:TaskIndex.remove(id))editor.remove(key);
            return editor.commit();
        } finally {reconciling.remove(id);}
    }

    static boolean discard(Context context,String id,String phase,String generation,int revision,boolean journal) {
        if(id==null || !reconciling.add(id))return false;
        try {return discardLocked(context,id,phase,generation,revision,journal);}
        finally {reconciling.remove(id);}
    }

    private static boolean discardLocked(Context context,String id,String phase,String generation,int revision,boolean journal) {
        if(id==null || !id.matches("[0-9a-f]{64}")) return false;
        SharedPreferences index=context.getSharedPreferences(STORE,MODE_PRIVATE);
        if(index.contains(id+".file") || !Objects.equals(generation,index.getString(id+".generation",null))
                || hasJournal(context,id)!=journal)return false;
        // Automatic network recovery reuses the persisted generation. Check the
        // live reservation and detach it under the same lock as resume.
        synchronized(queue) {
            if(!phase.equals(stateName(id)) || (journal && queue.active(id))
                    || !queue.removeConfirmed(id,revision))return false;
        }
        if(journal)return discardJournalLocked(context,id,index);
        // A writer could have finished between the first check and queue removal.
        if(index.contains(id+".file") || hasJournal(context,id))return false;
        return deleteFolderAndForget(context,id,index);
    }

    /** User-confirmed exit from a stuck CHECK card. Never deletes published (non-pending) files. */
    private static boolean discardJournalLocked(Context context,String id,SharedPreferences index) {
        // Preserve the journal (including its marker UUID) until pending cleanup is verified.
        try {if(!new MediaPublication(context,id).cancelForDiscard())return false;}
        catch(RuntimeException uncertain) {return false;}
        if(index.contains(id+".file"))return false;
        return deleteFolderAndForget(context,id,index);
    }

    private static boolean deleteFolderAndForget(Context context,String id,SharedPreferences index) {
        File folder=new File(context.getFilesDir(),"transfers/"+id);
        if(folder.exists()) {
            File[] children=folder.listFiles();
            if(children!=null) {
                for(File part:children) {
                    if(java.nio.file.Files.isSymbolicLink(part.toPath()) || part.isDirectory())return false;
                    if(!part.delete())return false;
                }
            }
            if(!folder.delete())return false;
        }
        pending.remove(id);
        NetHold.forget(id);
        SharedPreferences.Editor editor=index.edit();
        for(String key:TaskIndex.remove(id))editor.remove(key);
        editor.apply();
        return true;
    }

    /** Returns false when the id is already scheduled or its previous writer is stopping. */
    static boolean start(Context context,Intent request) {
        String id=request==null?null:request.getStringExtra("id");
        if(id==null || !id.matches("[0-9a-f]{64}"))return false;
        if(!reconciling.add(id))return false;
        try {
            SharedPreferences index=context.getSharedPreferences(STORE,MODE_PRIVATE);
            if(index.contains(id+".file"))return false;
            if(!queue.canStart(id) || queue.hasWriter(id))return false;
            if(hasJournal(context,id)) {
                // A leftover publication journal after an interrupted publish must not permanently block
                // retry. Let durable recovery decide: SAVED = indexed already (just release pending);
                // FREE = confirmed clean; CHECK = still uncertain, do not overwrite the transaction.
                Publication.State state=new MediaPublication(context,id).reconcile();
                if(state==Publication.State.SAVED) {
                    pending.remove(id);
                    index.edit().remove(id+".paused").apply();
                    return false;
                }
                if(state!=Publication.State.FREE || hasJournal(context,id))return false;
            }
            return startReserved(context,request,id);
        } finally {reconciling.remove(id);}
    }

    private static boolean startReserved(Context context,Intent request,String id) {
        SharedPreferences index=context.getSharedPreferences(STORE,MODE_PRIVATE);
        String expected=request.getStringExtra("restoreGeneration");
        if(!RecoveryPlan.current(expected,index.getString(id+".generation",null),
                request.getBooleanExtra("restoreSealed",false),request.getStringExtra("sealed"),
                index.getString(id+".sealed",null)))return false;
        boolean doc=request.hasExtra("doc"),pan=request.getLongExtra("expected",-1)>=0;
        RecoveryPlan plan=RecoveryPlan.read(request.getStringExtra("plan"),doc,pan);
        if(request.getStringExtra("name")==null ||
            !plan.matchesRequest(id,doc,pan,request.getStringExtra("audio")!=null))return false;
        if(request.getBooleanExtra("retryFailedAttachment",false) &&
                (index.getBoolean(id+".paused",false) || !plan.retryableAttachment(id,expected,
                    index.getString(id+".generation",null),index.getString(id+".attachmentFailure",null))))return false;
        request.removeExtra("retryFailedAttachment");
        int token=queue.activate(id);
        if(token<0)return false;
        try {
            String generation=UUID.randomUUID().toString();
            // Callers use IO. Persist the complete choice before handing off to the system.
            boolean saved=index.edit().putString(id+".generation",generation)
                .remove(id+".attachmentFailure")
                .putString(id+".plan",plan.encode()).putBoolean(id+".paused",false)
                .putString(id+".sealed",request.getStringExtra("sealed"))
                .putBoolean(id+".wifi",request.getBooleanExtra("wifi",false))
                .putBoolean(id+".pan",pan).putBoolean(id+".doc",doc)
                .putString(id,"排队中").putString(id+".name",request.getStringExtra("name"))
                .putLong(id+".time",System.currentTimeMillis()).commit();
            if(!saved) {
                queue.rollbackActivate(id,token);
                return false;
            }
            request.putExtra("token",token).putExtra("restoreGeneration",generation);
            if(doc) {
                Uri document=request.getParcelableExtra("doc");
                request.setClipData(ClipData.newRawUri("document",document));
                request.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            }
            synchronized(queue) {
                context.startForegroundService(request);
                if(queue.accept(id,token)==TransferQueue.State.QUEUED)NetHold.markUserResumed(id);
            }
            return true;
        } catch(RuntimeException e){
            queue.rollbackActivate(id,token);
            index.edit().putString(id,index.getBoolean(id+".paused",false)?"已暂停":ServiceExit.notice(false)).apply();
            throw e;
        }
    }

    @Override public IBinder onBind(Intent intent){return null;}
    @Override public void onCreate() {
        super.onCreate();
        reconcileOnStart(this);
        prefs=getSharedPreferences(STORE,MODE_PRIVATE);
        NetGuard.get().attach(this);
        NetGuard.get().addListener(netGuardListener);
        cpu=new TransferWakeLock(this,"media");
        main.post(renew);
        getSystemService(NotificationManager.class).createNotificationChannel(
            new NotificationChannel(CHANNEL,"Luma 后台下载",NotificationManager.IMPORTANCE_LOW));
    }

    Notification notification(String title,String text,int pct,boolean ongoing) {
        PendingIntent show=PendingIntent.getActivity(this,0,
            new Intent(this,MainActivity.class).setAction("app.link.TASKS"),PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        Notification.Builder b=new Notification.Builder(this,CHANNEL)
            .setContentTitle(title).setContentText(text)
            .setContentIntent(show)
            .setSmallIcon(ongoing?android.R.drawable.stat_sys_download:android.R.drawable.stat_sys_download_done)
            .setOngoing(ongoing).setAutoCancel(!ongoing);
        if(ongoing) {
            Intent pauseAll=new Intent(this,TransferService.class).setAction(ACTION_PAUSE_ALL);
            PendingIntent pi=PendingIntent.getService(this,31,pauseAll,PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
            b.addAction(new Notification.Action.Builder(null,"全部暂停",pi).build());
            int transfers=0;
            for(String activeId:queue.activeIds())if(queue.state(activeId)==TransferQueue.State.RUNNING)transfers++;
            if(transfers>1)b.setContentText(transfers+" 项下载中 · "+text);
            if(pct>=0)b.setProgress(100,pct,false);
            else b.setProgress(0,0,true);
        } else if(pct>=0)b.setProgress(100,pct,false);
        return b.build();
    }

    void notifyTask(String id,String title,String text) {
        int nid=1000+(id.hashCode()&0xffff);
        try {
            getSystemService(NotificationManager.class).notify(nid,notification(title,text,-1,false));
        } catch(RuntimeException ignored){}
    }

    void notifyOnce(String title,String text) {
        try {
            getSystemService(NotificationManager.class).notify(NOTICE_DONE,notification(title,text,-1,false));
        } catch(RuntimeException ignored){}
    }

    @Override public int onStartCommand(Intent request,int flags,int startId) {
        latestStart=startId;
        if(request!=null && ACTION_PAUSE_ALL.equals(request.getAction())) {
            for(String activeId:queue.ids())pause(this,activeId);
            if(queue.activeCount()==0){stopForeground(STOP_FOREGROUND_REMOVE);stopSelfResult(startId);}
            else updateOngoingSummary();
            return START_NOT_STICKY;
        }
        String id=request==null?null:request.getStringExtra("id");
        try {
            int fgsType=Build.VERSION.SDK_INT>=34?ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE
                :ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC;
            startForeground(NOTICE_ONGOING,notification("Luma · 微光下载器","正在处理下载队列",-2,true),fgsType);
            if ((getForegroundServiceType() & fgsType) != fgsType) {
                throw new IllegalStateException("Foreground promotion denied");
            }
        } catch(RuntimeException denied) {
            if(id!=null && queue.dropUnstarted(id,request.getIntExtra("token",0))) {
                pending.remove(id);
                prefs.edit().putString(id,"系统未允许后台下载，请回到任务页继续。").apply();
            }
            if(idleWithoutHolds())stopSelfResult(startId);
            return START_NOT_STICKY;
        }
        String name=request==null?null:request.getStringExtra("name");
        if(id==null || !id.matches("[0-9a-f]{64}") || name==null) {
            if(idleWithoutHolds())stopSelfResult(startId);
            return START_NOT_STICKY;
        }
        // The caller reserved a token before startForegroundService, so a pause, discard or
        // discard-and-restart taken since then is visible here. accept() returns null when
        // this request no longer belongs to the current entry; it must then write nothing,
        // or it would overwrite a newer request or resurrect a discarded task.
        int token=request.getIntExtra("token",0);
        if(token<=0) {
            if(idleWithoutHolds())stopSelfResult(startId);
            return START_NOT_STICKY;
        }
        final int queuedToken=token;
        final boolean held;
        synchronized(queue) {
            TransferQueue.State accepted=queue.accept(id,token);
            if(accepted==null || accepted==TransferQueue.State.RUNNING || Integer.valueOf(token).equals(owned.get(id))) {
                if(idleWithoutHolds())stopSelfResult(startId);
                return START_NOT_STICKY;
            }
            held=accepted==TransferQueue.State.PAUSED;
            pending.put(id,request);
            owned.put(id,token);
        }
        if(held && !NetHold.isNetHeld(id))prefs.edit().putBoolean(id+".paused",true).putString(id,"已暂停").apply();
        if(held) {
            // Paused before this request arrived: keep it for resuming, do not run it.
            if(idleWithoutHolds())stopSelfResult(startId);
            return START_NOT_STICKY;
        }
        try {dispatch(request,id,name,queuedToken);}
        catch(RejectedExecutionException stopping) {
            if(queue.dropUnstarted(id,token))pending.remove(id,request);
            owned.remove(id,token);
            if(!prefs.contains(id+".file"))prefs.edit().putString(id,stopped()).apply();
            stopSelfResult(startId);
        }
        return START_NOT_STICKY;
    }

    void run(Intent request,String id,String name,int token) {
        ActiveHandle handle=null;
        try {
            Uri documentUri=request.getParcelableExtra("doc");
            boolean document=documentUri!=null;
            boolean localDocument=document && isLocalProvider(documentUri);
            // Acquire a network slot (2 concurrent transfers max) BEFORE claiming the writer: waiting for a
            // network slot never blocks on local merge/save, and NetGuard hold releases the slot promptly.
            while(true) {
                check(id,null);
                if(queue.accept(id,token)==null)return;
                if(queue.state(id)==TransferQueue.State.PAUSED) {
                    if(!NetHold.isNetHeld(id))prefs.edit().putString(id,"已暂停").apply();
                    return;
                }
                if(localDocument)break;
                if(NetGuard.get().blocksOnline(request.getBooleanExtra("wifi",false),id)) {
                    pauseForNet(getApplicationContext(),id,request.getBooleanExtra("wifi",false),token);
                    return;
                }
                if(document || networkSlots.tryAcquire(300,TimeUnit.MILLISECONDS))break;
            }

            try {
                if(!queue.begin(id,token)) {
                    if(queue.accept(id,token)==TransferQueue.State.PAUSED && !NetHold.isNetHeld(id))
                        prefs.edit().putString(id,"已暂停").apply();
                    return;
                }
                handle=new ActiveHandle(request.getBooleanExtra("wifi",false),id);
                handle.holdsNetSlot=!document;
                handleId.put(handle,id);
                activeHandles.put(id,handle);
                synchronized(this) {
                    if(closing || queue.state(id)==TransferQueue.State.PAUSED)throw new InterruptedIOException();
                    writers.add(handle);
                    updateCpu();
                }
                runWithRefresh(request,id,name,handle);
            } finally {
                if(!document && (handle==null || handle.holdsNetSlot))networkSlots.release();
            }
        } catch(Exception e) {
            boolean netHoldNow=NetHold.isNetHeld(id) || handle!=null && handle.holdsNetSlot && NetGuard.get().blocksOnline(request.getBooleanExtra("wifi",false),id);
            boolean stop=queue.state(id)==TransferQueue.State.PAUSED;
            String message=netHoldNow && !prefs.getBoolean(id+".paused",false)
                    ?"流量保护暂停中 · 连回免费网络自动继续"
                    :ErrorMapper.classify(e,request.getBooleanExtra("wifi",false),request.hasExtra("doc"),closing,stop,timedOut);
            if(!stop && !netHoldNow && !closing && e instanceof BiliSidecar.Unavailable)
                message="本集没有可用的公开字幕或弹幕，视频不受影响。";
            if(queue.accept(id,token)!=null) {
                SharedPreferences.Editor update=prefs.edit().putString(id,message);
                if(!stop && !netHoldNow && !closing && !aborted && !prefs.contains(id+".file")
                        && RecoveryPlan.attachment(RecoveryPlan.read(request.getStringExtra("plan"),false,false).kind)) {
                    update.putString(id+".attachmentFailure",request.getStringExtra("restoreGeneration"));
                }
                update.apply();
                if(netHoldNow && !prefs.getBoolean(id+".paused",false)) {
                    pauseForNet(getApplicationContext(),id,request.getBooleanExtra("wifi",false),token);
                } else if(!closing && !stop && queue.state(id)!=TransferQueue.State.PAUSED && !prefs.contains(id+".file")) {
                    notifyTask(id,"下载未完成",name+" · "+message);
                }
            }
        } finally {
            if(handle!=null)handleId.remove(handle);
            if(handle!=null) {
                handle.abort();
                activeHandles.remove(id,handle);
                writers.remove(handle);
                updateCpu();
            }
            Thread.interrupted();
            // Older queued callbacks may now run concurrently with a resumed writer.
            if(handle!=null || !queue.hasWriter(id))owned.remove(id,token);
            // Net-held pause keeps the queue entry (and pending Intent) alive for NetGuard auto-resume.
            boolean netHeld=NetHold.isNetHeld(id) && !prefs.getBoolean(id+".paused",false);
            if(netHeld) {
                // Release this writer claim only; entry stays PAUSED with no writer so start()/listener can resume.
                if(handle!=null)queue.endWriterForKeep(id,token);
                owned.remove(id,token);
                pending.putIfAbsent(id,request);
            }
            boolean retired=!netHeld && (handle!=null ? queue.finish(id,token,aborted)
                    : aborted && queue.dropUnstarted(id,token));
            // A net-held task must stay scheduled/PAUSED in queue so the card shows it and listener resumes it.
            if(NetHold.isNetHeld(id) && !prefs.getBoolean(id+".paused",false) && !aborted && !closing) {
                prefs.edit().putString(id,"流量保护暂停中 · 连回免费网络自动继续").apply();
            } else if(retired) {
                // Keep the Intent in memory for non-abort failures so resumeTask can retry one tap
                // (pending is still guarded by queue state, and process death clears it safely).
                if(aborted) pending.remove(id,request);
                if(aborted && !prefs.contains(id+".file"))prefs.edit().putString(id,stopped()).apply();
            }
            int latest=latestStart;
            if(!closing && idleWithoutHolds())stopSelfResult(latest);
            else if(!closing && netHeld)main.post(()->{
                main.removeCallbacks(checkHeld);
                checkHeld.run();
            });
        }
    }

    void check(String id,ActiveHandle handle)throws InterruptedIOException {
        if(closing || (handle!=null && handle.cancelled.get())
                || queue.state(id)==TransferQueue.State.PAUSED || Thread.currentThread().isInterrupted())
            throw new InterruptedIOException();
    }

    void status(String id,String name,String text) {
        status(id,name,text,-2);
    }

    void status(String id,String name,String text,int pct) {
        if(closing)return;
        prefs.edit().putString(id,text).apply();
        updateOngoingSummary(text,pct,name);
    }

    private long lastNoticeAt;
    private void updateOngoingSummary() { updateOngoingSummary(null,-2,null); }

    private void updateOngoingSummary(String latestText,int latestPct,String latestName) {
        if(closing || idleWithoutHolds())return;
        long now=SystemClock.elapsedRealtime();
        if(latestText==null && now-lastNoticeAt<1000)return;
        lastNoticeAt=now;
        try {
            String text=latestText==null?"正在处理下载队列":latestText;
            String name=latestName==null?"微光下载":latestName;
            getSystemService(NotificationManager.class).notify(NOTICE_ONGOING,notification(name,text,latestPct,true));
        } catch(RuntimeException ignored){}
    }

    Network waitForNetwork(String id,String name,ActiveHandle handle)throws IOException {
        ConnectivityManager manager=getSystemService(ConnectivityManager.class);
        NetGuard guard=NetGuard.get();
        guard.attach(getApplicationContext());
        boolean wifiOnly=handle.wifiOnly;
        boolean waiting=false,policyNotified=false;
        while(true) {
            // Explicit user cancel/service abort/pause throws immediately; pure policy hold also pauses the
            // queue entry as net-held so the worker slot is released and NetGuard can auto-resume it later.
            if(closing || handle.cancelled.get() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
            if(queue.state(id)==TransferQueue.State.PAUSED)throw new InterruptedIOException();
            Network network=manager.getActiveNetwork();
            NetworkCapabilities caps=network==null?null:manager.getNetworkCapabilities(network);
            boolean online=caps!=null && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET);
            boolean policyBlocked=online && guard.blocksTask(wifiOnly,id);
            if(online && !policyBlocked) {
                if(!network.equals(manager.getActiveNetwork()))continue;
                if(waiting){handle.waiting=false;updateCpu();}
                return network;
            }
            waiting=true;
            handle.waiting=true;
            updateCpu();
            if(policyBlocked) {
                // Convert to a durable net-held pause: release worker thread and CPU wake lock completely.
                pauseForNet(getApplicationContext(),id,wifiOnly);
                throw new InterruptedIOException();
            }
            if(!policyNotified) {
                status(id,name,"等待网络恢复（保留断点，联网后自动继续）",-2);
                policyNotified=true;
            }
            synchronized(handle.waitMonitor) {
                try {handle.waitMonitor.wait(750L);}
                catch(InterruptedException e){Thread.currentThread().interrupt();throw new InterruptedIOException();}
            }
        }
    }

    static class Offline extends RangeFile.OfflineException {}

    static void ensureSpace(File dir,long neededBytes,long marginBytes)throws IOException {
        if(neededBytes<0)return;
        long avail=dir.getUsableSpace();
        if(avail<neededBytes+marginBytes)throw new RangeFile.LowSpaceException(neededBytes,avail);
    }

    private HttpURLConnection openConnection(Network network,URI uri,String ref,boolean wifiOnly,boolean afterBiliRedirect)throws IOException {
        boolean cnOrigin=Sources.isCnOriginReferer(ref);
        boolean officialCnCdn=cnOrigin && Sources.trustedCnCdn(uri,ref);
        boolean officialCdn=!cnOrigin && (Sources.trustedBiliCdn(uri) || Sources.trustedBiliImage(uri));
        if(!"https".equalsIgnoreCase(uri.getScheme()) || uri.getHost()==null || uri.getRawUserInfo()!=null)
            throw new RangeFile.Invalid();
        // Initial requests carrying a site Referer must target that site's official CDN domains.
        // Cross-site Referer forwarding is never allowed.
        if(ref!=null && !officialCdn && !officialCnCdn && !(afterBiliRedirect && !cnOrigin))
            throw new RangeFile.Invalid();
        if(afterBiliRedirect && !officialCdn && !officialCnCdn && !publicHostLiteralSafe(uri.getHost()))
            throw new RangeFile.Invalid();
        String effectiveRef=ref==null?null:(officialCnCdn?ref:(officialCdn?ref:"https://www.bilibili.com/"));
        // Bind to the Network that passed waitForNetwork so sockets never silently route over a new
        // default cellular interface before NetGuard's callback catches up.
        HttpURLConnection c=network!=null
            ?PublicMedia.openMedia(network,uri,effectiveRef)
            :PublicMedia.openMedia(uri,effectiveRef);
        return c;
    }

    /** Block literal loopback/private/link-local targets on redirected non-bilibili CDN URLs. */
    private static boolean publicHostLiteralSafe(String host) {
        try {
            String h=host.toLowerCase(Locale.ROOT);
            if(!h.matches("[0-9.]+") && !h.contains(":"))return true; // DNS host; scheme/userinfo already checked
            java.net.InetAddress a=java.net.InetAddress.getByName(h);
            byte[] b=a.getAddress();
            if(a.isLoopbackAddress() || a.isAnyLocalAddress() || a.isSiteLocalAddress() || a.isLinkLocalAddress())return false;
            return !(b.length==4 && (b[0]==0 || (b[0]&255)>=240 || (b[0]==100 && (b[1]&0xc0)==64)));
        } catch(Exception e) { return false; }
    }

    private String trackIdentity(Intent request,boolean audio) {
        String encoded=request.getStringExtra("plan");
        if(encoded==null)return "";
        if(encoded.startsWith("1:BILI:"))return "bili-track:"+encoded+(audio?":audio":":video");
        if(encoded.startsWith("1:PGC:"))return "bili-track:"+encoded+(audio?":audio":":video");
        if(encoded.startsWith("1:CN:"))return "cn-track:"+encoded;
        return "";
    }

    void fetch(String id,String name,String raw,String ref,String label,File file,ActiveHandle handle,String resumeId)throws IOException {
        fetch(id,name,raw,ref,label,file,handle,resumeId,null);
    }

    private void fetch(String id,String name,String raw,String ref,String label,File file,ActiveHandle handle,
                       String resumeId,MediaFailover.Routes routes)throws IOException {
        handle.last=0;
        long[] previous={-1};
        final java.util.concurrent.atomic.AtomicInteger rangeLanes=new java.util.concurrent.atomic.AtomicInteger(1);
        RangeFile.Hook hook=new RangeFile.Hook() {
            public HttpURLConnection openAlternate(String tag,long size)throws IOException {
                String alternative=routes==null?null:routes.alternate(tag,size);
                if(alternative==null)return null;
                check(id,handle);
                return openConnection(waitForNetwork(id,name,handle),URI.create(alternative),ref,handle.wifiOnly,false);
            }
            public void rejectAlternate(){if(routes!=null)routes.reject();}
            private boolean sampled;
            public SegmentedRangeDownloader.Probe initialProbe(){
                if(routes==null || sampled)return null;
                sampled=true;
                return routes.probe();
            }
            public void onRangeMode(int lanes) { rangeLanes.set(lanes); }
            public boolean startPrefix(long size,java.util.function.LongSupplier ready) {
                return handle.live!=null && handle.live.start(file,size,ready);
            }
            public void endPrefix(boolean complete) {
                if(!complete)handle.live.aborted=true;
            }
            public void track(HttpURLConnection connection) {
                handle.track(connection);
                if(connection!=null && (closing || handle.cancelled.get() || queue.state(id)==TransferQueue.State.PAUSED)) {
                    handle.untrack(connection);
                    socketCloser.execute(()->{ try{connection.disconnect();}catch(RuntimeException ignored){} });
                }
            }
            public void untrack(HttpURLConnection connection) {
                handle.untrack(connection);
            }
            public boolean cancelled() {
                // Policy hold is a pause for network transfer loops too (exit loop immediately to free worker).
                return closing || handle.cancelled.get() || queue.state(id)==TransferQueue.State.PAUSED
                        || NetGuard.get().blocksOnline(handle.wifiOnly,id);
            }
            public boolean beforeRetry() throws IOException {
                // On transient failure, if network policy or connectivity blocks transfers, block in
                // waitForNetwork (with no 15-minute cap and zero CPU wake lock) until free network returns.
                waitForNetwork(id,name,handle);
                return false;
            }
            public void checkSpace(long remainingBytes)throws IOException {
                DiskSpace.shared().checkRemaining(file.getParentFile(),remainingBytes);
            }
            public HttpURLConnection openRedirect(URI next)throws IOException {
                Network network=waitForNetwork(id,name,handle);
                if(resumeId!=null && resumeId.startsWith("web:"))
                    WebStreams.publicAddresses(network.getAllByName(WebStreams.safe(next).getHost()));
                boolean cameFromBili=ref!=null;
                return openConnection(network,next,ref,handle.wifiOnly,cameFromBili);
            }
            public String representationIdentity() { return resumeId==null?"":resumeId; }
        };
        RangeFile.download(file,raw,()->{
            check(id,handle);
            Network network=waitForNetwork(id,name,handle);
            URI uri=URI.create(raw);
            if(resumeId!=null && resumeId.startsWith("web:"))
                WebStreams.publicAddresses(network.getAllByName(WebStreams.safe(uri).getHost()));
            if(ref!=null && !Sources.trustedBiliCdn(uri) && !Sources.trustedBiliImage(uri)
                    && !Sources.trustedCnCdn(uri,ref))
                throw new RangeFile.Invalid();
            // Always handle redirects in RangeFile when referer is set so Bilibili CDN 302
            // preserves Range/If-Range over HTTPS and never downgrades to HTTP.
            return openConnection(network,uri,ref,handle.wifiOnly,false);
        },(got,total)->{
            check(id,handle);
            if(total==-3) {
                handle.last=0;
                status(id,name,"网络波动，正在自动重试…",-2);
                return;
            }
            long now=SystemClock.elapsedRealtime();
            if(routes!=null && rangeLanes.get()>1 && routes.observe(got,total,now)){
                status(id,name,label+" · 持续低速，后续分段切换线路",-2);
                handle.last=now;
                previous[0]=got;
                return;
            }
            if(handle.last==0 || now-handle.last>750) {
                String speed=previous[0]>=0 && got>previous[0] && handle.last>0 && total!=-2?
                    android.text.format.Formatter.formatFileSize(this,(got-previous[0])*1000/(now-handle.last))+"/s · ":"";
                handle.last=now;
                previous[0]=total==-2?-1:got;
                String size=android.text.format.Formatter.formatFileSize(this,got);
                int pct=-2;
                if(total>0) {
                    pct=(int)Math.max(0,Math.min(100,got*100/total));
                    size+=" / "+android.text.format.Formatter.formatFileSize(this,total)+" · "+pct+"%";
                }
                int lanes=rangeLanes.get();
                String mode=lanes>1 ? lanes+" 路分段" : "单连接";
                status(id,name,(total==-2?"校验断点":label+" · "+mode)+" · "+speed+size,pct);
            }
        },hook);
    }

    private static boolean trustedProbeUrl(String url) {
        try {return Sources.trustedBiliCdn(URI.create(url));}
        catch(IllegalArgumentException invalid){return false;}
    }

    /** Probe only trusted Bilibili video candidates on unmetered networks. */
    private void fetchWithCandidates(String id,String name,String primaryUrl,String[] backups,
                                     String ref,String label,File file,ActiveHandle handle,String resumeId)throws IOException {
        List<String> urls=MediaFailover.candidates(primaryUrl,backups,MediaFailover.DEFAULT_MAX_CANDIDATES);
        MediaFailover.Routes selection=null;
        if(urls.size()>1 && resumeId!=null && resumeId.startsWith("bili-track:") && resumeId.endsWith(":video")
                && urls.stream().allMatch(TransferService::trustedProbeUrl)){
            Network network=waitForNetwork(id,name,handle);
            ConnectivityManager cm=getSystemService(ConnectivityManager.class);
            NetworkCapabilities caps=network==null || cm==null?null:cm.getNetworkCapabilities(network);
            if(caps!=null && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED)){
                status(id,name,"正在测速 · "+urls.size()+" 条视频线路",-2);
                selection=MediaFailover.rank(urls,u->{
                    check(id,handle);
                    return openConnection(network,URI.create(u),ref,handle.wifiOnly,false);
                },new RangeFile.Hook(){
                    public boolean cancelled(){
                        return closing || handle.cancelled.get() || queue.state(id)==TransferQueue.State.PAUSED
                            || NetGuard.get().blocksTask(handle.wifiOnly,id);
                    }
                    public void track(HttpURLConnection c){handle.track(c);}
                    public void untrack(HttpURLConnection c){handle.untrack(c);}
                },RangeFile.savedTag(file));
            }
        }
        final MediaFailover.Routes routes=selection;
        MediaFailover.fetch(routes==null?urls:routes.ordered,(url,index)->{
            check(id,handle);
            if(index>0)status(id,name,label+" · 候选源切换中…",-2);
            try {
                fetch(id,name,url,ref,label,file,handle,resumeId,index==0?routes:null);
            } catch(IOException failure) {
                // A socket closed by NetGuard, user pause or service stop is NOT a bad CDN node:
                // never failover to backup URLs (which would keep consuming blocked data).
                if(closing || handle.cancelled.get() || queue.state(id)==TransferQueue.State.PAUSED
                        || NetGuard.get().blocksOnline(handle.wifiOnly,id)
                        || (failure instanceof InterruptedIOException && !(failure instanceof java.net.SocketTimeoutException))) throw new InterruptedIOException();
                throw failure;
            }
        });
    }

    /**
     * Bilibili signed URLs expire after roughly two hours, which previously failed overnight batches.
     * On 401/403/404/410/412 for a BILI plan, resolve fresh stream URLs once (keeping partial files so
     * strong-ETag resume continues where possible) before reporting failure to the user.
     */
    void runWithRefresh(Intent request,String id,String name,ActiveHandle handle)throws IOException {
        try {
            transfer(request,id,name,handle);
        } catch(RangeFile.HttpStatusException e) {
            int code=e.status;
            if(code!=401 && code!=403 && code!=404 && code!=410 && code!=412)throw e;
            RecoveryPlan plan=RecoveryPlan.read(request.getStringExtra("plan"),false,false);
            if(handle.cancelled.get() || closing)throw e;
            if(plan.kind==RecoveryPlan.Kind.CN) {
                if(!plan.matchesRequest(id,false,false,request.getStringExtra("audio")!=null))throw e;
                String canonical=CnMediaParser.canonicalUrl(plan.cnSite,plan.cnPostId);
                CnMediaModels.PostRef cnRef=canonical==null?null:CnMediaParser.recognize(canonical);
                if(cnRef==null)throw e;
                status(id,name,"下载地址已过期，正在重新解析原作品…",-2);
                waitForNetwork(id,name,handle);
                check(id,handle);
                java.util.function.BooleanSupplier cancelCheck=()->handle.cancelled.get() || closing
                        || queue.state(id)==TransferQueue.State.PAUSED || Thread.currentThread().isInterrupted();
                CnMediaModels.Post updated;
                try { updated=CnMediaParser.resolve(cnRef,CnMediaGuard.HTTP,cancelCheck); }
                catch(CnMediaModels.CnMediaError refreshFailure) { throw e; }
                check(id,handle);
                if(!cnRef.site.equals(updated.ref.site) || !cnRef.postId.equals(updated.ref.postId))throw e;
                String wantSel=plan.cnSelection();
                CnMediaModels.MediaItem matched=null;
                for(CnMediaModels.MediaItem m:updated.items) {
                    if(wantSel.equals(m.selection())) { matched=m; break; }
                }
                if(matched==null || matched.candidates.isEmpty())throw e;
                request.putExtra("url",matched.candidates.get(0))
                    .putExtra("ref",CnMediaParser.defaultReferer(updated.ref.site))
                    .putExtra("urlBackups",matched.candidates.size()>1
                        ?matched.candidates.subList(1,matched.candidates.size()).toArray(new String[0])
                        :new String[0]);
                transfer(request,id,name,handle);
                return;
            }
            if(plan.kind==RecoveryPlan.Kind.PGC) {
                if(!plan.matchesRequest(id,false,false,request.getStringExtra("audio")!=null))throw e;
                status(id,name,"番剧播放地址已过期，正在重新获取…",-2);
                Network net=waitForNetwork(id,name,handle);
                check(id,handle);
                java.util.function.BooleanSupplier cancelCheck=()->handle.cancelled.get() || closing
                        || queue.state(id)==TransferQueue.State.PAUSED || Thread.currentThread().isInterrupted();
                long cid=0L;
                String bvid=null;
                try {
                    PublicMedia.Part p=PublicMedia.pgcEpisodePart(plan.epId,net,cancelCheck);
                    if(p!=null) { cid=p.cid; bvid=p.bvid; }
                } catch(InterruptedIOException cancelled) { throw cancelled; }
                catch(Exception ignored) { }
                PublicMedia.Stream stream;
                try { stream=PublicMedia.pgcStream(plan.epId,cid,bvid,plan.quality,net,cancelCheck); }
                catch(InterruptedIOException cancelled) { throw cancelled; }
                catch(Exception refreshFailure) { throw e; }
                if(!plan.accepts(stream.quality,stream.audio!=null))throw e;
                request.putExtra("url",stream.url).putExtra("ref",PublicMedia.pgcReferer(plan.epId))
                    .putExtra("urlBackups",stream.videoAlternates.toArray(new String[0]));
                if(stream.audio!=null)request.putExtra("audio",stream.audio);
                else request.removeExtra("audio");
                request.putExtra("audioBackups",stream.audioAlternates.toArray(new String[0]));
                transfer(request,id,name,handle);
                return;
            }
            if(plan.kind!=RecoveryPlan.Kind.BILI && plan.kind!=RecoveryPlan.Kind.BILI_AUDIO)throw e;
            if(!plan.matchesRequest(id,false,false,request.getStringExtra("audio")!=null))throw e;
            status(id,name,"下载地址已过期，正在重新获取…",-2);
            Network net=waitForNetwork(id,name,handle);
            check(id,handle);
            java.util.function.BooleanSupplier cancelCheck=()->handle.cancelled.get() || closing
                    || queue.state(id)==TransferQueue.State.PAUSED || Thread.currentThread().isInterrupted();
            PublicMedia.Video video;
            try { video=PublicMedia.inspectForRecovery("https://www.bilibili.com/video/"+plan.bv+"/",net,cancelCheck); }
            catch(InterruptedIOException cancelled) { throw cancelled; }
            catch(Exception refreshFailure) { throw e; }
            check(id,handle);
            List<Long> cids=new ArrayList<>();
            for(PublicMedia.Part part:video.parts)cids.add(part.cid);
            int pos=plan.locate(video.bv,cids);
            if(pos<0)throw e;
            PublicMedia.Part part=video.parts.get(pos);
            if(plan.kind==RecoveryPlan.Kind.BILI_AUDIO) {
                PublicMedia.Stream audioStream;
                try { audioStream=PublicMedia.audioStream(video,part,net,cancelCheck); }
                catch(InterruptedIOException cancelled) { throw cancelled; }
                catch(Exception refreshFailure) { throw e; }
                if(audioStream.audio==null)throw e;
                request.putExtra("url",audioStream.audio).putExtra("ref",video.ref(part))
                    .putExtra("urlBackups",audioStream.audioAlternates.toArray(new String[0]));
                request.removeExtra("audio");
                transfer(request,id,name,handle);
                return;
            }
            PublicMedia.Stream stream;
            try { stream=PublicMedia.streamForRecovery(video,part,plan,net,cancelCheck); }
            catch(InterruptedIOException cancelled) { throw cancelled; }
            catch(Exception refreshFailure) { throw e; }
            if(!plan.accepts(stream.quality,stream.audio!=null))throw e;
            request.putExtra("url",stream.url).putExtra("ref",video.ref(part))
                .putExtra("urlBackups",stream.videoAlternates.toArray(new String[0]));
            if(stream.audio!=null) {
                request.putExtra("audio",stream.audio);
                request.removeExtra("mediaExactSize");
            } else {
                request.removeExtra("audio");
                long exact=SingleFileIntegrity.exactMediaSize(stream);
                if(exact>0)request.putExtra("mediaExactSize",exact);
                else request.removeExtra("mediaExactSize");
            }
            request.putExtra("audioBackups",stream.audioAlternates.toArray(new String[0]));
            transfer(request,id,name,handle);
        }
    }

    void transfer(Intent request,String id,String name,ActiveHandle handle)throws IOException {
        check(id,handle);
        File folder=new File(getFilesDir(),"transfers/"+id);
        if(!folder.isDirectory() && !folder.mkdirs())throw new IOException();
        File primary=new File(folder,"primary"), audio=new File(folder,"audio");
        String ref=request.getStringExtra("ref"),second=request.getStringExtra("audio");
        boolean webPair=request.getBooleanExtra("webMp4",false) && request.hasExtra("webAudio");
        if(webPair)second=request.getStringExtra("webAudio");
        Uri doc=request.getParcelableExtra("doc");
        RecoveryPlan side=RecoveryPlan.read(request.getStringExtra("plan"),doc!=null,false);
        if(RecoveryPlan.attachment(side.kind)) {
            String ext=side.kind.name().substring(5).toLowerCase(Locale.ROOT);
            if(!name.endsWith("."+ext) || second!=null || doc!=null)throw new RangeFile.Invalid();
            status(id,name,ext.equals("srt")?"读取公开字幕":"读取分集弹幕",-2);
            byte[] body=BiliSidecar.render(side.bv,side.cid,ext,uri->{
                Network net=waitForNetwork(id,name,handle);
                WebStreams.publicAddresses(net.getAllByName(uri.getHost()));
                check(id,handle);
                HttpURLConnection c=PublicMedia.openMedia(net,uri,"https://www.bilibili.com/video/"+side.bv+"/");
                SiteAuth.attach(c,uri);
                handle.track(c);
                try {
                    check(id,handle);
                    int code=c.getResponseCode();
                    if(code!=200)throw new RangeFile.HttpStatusException(code);
                    return BiliSidecar.read(c.getInputStream(),c.getContentEncoding(),()->{
                        check(id,handle);
                        if(NetGuard.get().blocksOnline(handle.wifiOnly,id))throw new InterruptedIOException();
                    });
                } finally {handle.untrack(c);c.disconnect();}
            });
            check(id,handle);
            DiskSpace.shared().checkRemaining(folder,body.length);
            try(FileOutputStream out=new FileOutputStream(primary)){
                out.write(body);
                out.getFD().sync();
            }
        } else if(request.getBooleanExtra("hls",false)) {
            long durationMs=WebStreams.download(new WebStreams.Session() {
                long reserved;
                public HttpURLConnection open(URI uri)throws IOException {
                    Network network=waitForNetwork(id,name,handle);
                    WebStreams.publicAddresses(network.getAllByName(uri.getHost()));
                    check(0);
                    HttpURLConnection c=PublicMedia.openMedia(network,uri,null);
                    handle.track(c);
                    return c;
                }
                public void close(HttpURLConnection c) { handle.untrack(c); c.disconnect(); }
                public void check(long bytes)throws IOException {
                    TransferService.this.check(id,handle);
                    if(NetGuard.get().blocksOnline(handle.wifiOnly,id))throw new InterruptedIOException();
                    if(bytes>reserved) {
                        reserved=4L*1024*1024;
                        DiskSpace.shared().checkRemaining(folder,reserved);
                    }
                    reserved-=bytes;
                }
                public void progress(int index,int total) {
                    long now=SystemClock.elapsedRealtime();
                    if(index==1 || index==total || now-handle.last>750) {
                        handle.last=now;
                        status(id,name,"下载分片 "+index+" / "+total,-2);
                    }
                }
            },request.getStringExtra("url"),primary);
            request.putExtra("hlsDurationMs",durationMs);
        } else if(request.getBooleanExtra("webMp4",false)) {
            fetch(id,name,request.getStringExtra("url"),null,"下载视频",primary,handle,"web:"+id);
        } else if(doc==null && second!=null && side.kind==RecoveryPlan.Kind.BILI
                && name.toLowerCase(Locale.ROOT).endsWith(".mp4")) {
            long started=SystemClock.elapsedRealtime();
            // The small audio track provides the full timeline. Keep the normal Range
            // files and their individual retry/ETag checkpoints as the source of truth.
            fetchWithCandidates(id,name,second,request.getStringArrayExtra("audioBackups"),ref,
                    "下载音轨",audio,handle,trackIdentity(request,true));
            LiveMux live=new LiveMux(id,name,handle,primary,audio);
            handle.live=live;
            boolean fetched=false;
            try {
                fetchWithCandidates(id,name,request.getStringExtra("url"),request.getStringArrayExtra("urlBackups"),
                        ref,"下载视频",primary,handle,trackIdentity(request,false));
                long wanted=request.getLongExtra("expected",-1);
                if(wanted>=0 && primary.length()!=wanted) {
                    new File(primary+".checkpoint").delete();
                    SegmentedRangeDownloader.clearSegmentMeta(primary);
                    throw new RangeFile.Invalid();
                }
                check(id,handle);
                fetched=true;
            } finally {
                handle.live=null;
                if(!fetched)live.finish(false);
            }
            releaseNetwork(handle);
            long received=SystemClock.elapsedRealtime();
            if(live.finish(true)) {
                long done=SystemClock.elapsedRealtime();
                android.util.Log.i("LumaMux","live=true fetch_ms="+(received-started)
                        +" tail_ms="+(done-received)+" total_ms="+(done-started));
                return;
            }
            // Both input checkpoints are complete. Use the regular direct mux below.
            saveLocal(request,id,name,handle,folder,primary,audio,second,doc);
            return;
        } else if(doc==null) {
            fetchWithCandidates(id,name,request.getStringExtra("url"),request.getStringArrayExtra("urlBackups"),
                ref,second==null?"下载中":"下载视频",primary,handle,trackIdentity(request,false));
        }
        long expected=request.getLongExtra("expected",-1);
        if(expected>=0 && primary.length()!=expected) {
            new File(primary+".checkpoint").delete();
            SegmentedRangeDownloader.clearSegmentMeta(primary);
            throw new RangeFile.Invalid();
        }
        if(webPair && second!=null) {
            fetch(id,name,second,null,"下载音轨",audio,handle,"web:audio:"+id);
        } else if(second!=null) {
            fetchWithCandidates(id,name,second,request.getStringArrayExtra("audioBackups"),ref,"下载音轨",audio,handle,trackIdentity(request,true));
        }
        // Hand back the network permit BEFORE waiting for local merge/save (upstream VideoSlots.switchTo),
        // so two merging/moving tasks never starve queued downloads.
        releaseNetwork(handle);
        saveLocal(request,id,name,handle,folder,primary,audio,second,doc);
    }

    private void releaseNetwork(ActiveHandle handle) {
        synchronized(handle) {
            if(handle.holdsNetSlot) { handle.holdsNetSlot=false; networkSlots.release(); }
        }
    }

    private void saveLocal(Intent request,String id,String name,ActiveHandle handle,File folder,
                           File primary,File audio,String second,Uri doc)throws IOException {
        boolean holdingLocal=false;
        try {
            while(!local.tryAcquire(300,TimeUnit.MILLISECONDS))check(id,handle);
            holdingLocal=true;
            save(request,id,name,handle,folder,primary,audio,second,doc);
        } catch(InterruptedException stopped) {
            Thread.currentThread().interrupt();
            throw new InterruptedIOException();
        } finally {
            if(holdingLocal)local.release();
        }
    }

    private static boolean isLocalProvider(Uri uri) {
        String authority=uri.getAuthority();
        return "com.android.externalstorage.documents".equals(authority)
                || "com.android.providers.downloads.documents".equals(authority)
                || "com.android.providers.media.documents".equals(authority);
    }

    private void checkDocumentPolicy(String id,Uri doc)throws InterruptedIOException {
        if(!isLocalProvider(doc) && NetGuard.get().blocksOnline(false,id))
            throw new InterruptedIOException("Document provider requires network consent");
    }

    // At most one speculative writer; keep a local slot available to regular saves.
    private final Semaphore liveSlot=new Semaphore(1);
    private final class LiveMux {
        final String id,name;
        final ActiveHandle handle;
        final File primary,audio,folder;
        final CountDownLatch accepted=new CountDownLatch(1);
        volatile boolean aborted;
        Thread worker;
        String actual;
        IOException failure;
        boolean publishing;
        LiveMux(String id,String name,ActiveHandle handle,File primary,File audio) {
            this.id=id;this.name=name;this.handle=handle;
            this.primary=primary;this.audio=audio;folder=primary.getParentFile();
        }
        boolean start(File file,long size,java.util.function.LongSupplier ready) {
            if(worker!=null || !file.equals(primary) || size<(64L<<20) || size>(32L<<30)
                    || Publication.journal(folder).exists() || !liveSlot.tryAcquire())return false;
            if(!local.tryAcquire()){liveSlot.release();return false;}
            try {
                DiskSpace.shared().checkRemaining(folder,size*2+audio.length());
                worker=new Thread(()->run(ready),"live-mp4");
                worker.start();
                return true;
            } catch(IOException | RuntimeException unavailable) {
                worker=null;local.release();liveSlot.release();
                return false;
            }
        }
        boolean stopped() {
            return aborted || closing || handle.cancelled.get() || queue.state(id)==TransferQueue.State.PAUSED;
        }
        void run(java.util.function.LongSupplier ready) {
            try {
                MediaPublication store=new MediaPublication(TransferService.this,id);
                Publication p=new Publication(folder,name);
                Publication.require(prefs.edit().putString(id+".receipt",p.token).commit());
                class Writer implements Publication.Writer,Publication.PendingCheck {
                    long[] expected;
                    public void write(OutputStream out)throws IOException {
                        expected=FastMp4.stream(primary,audio,out,ready,LiveMux.this::stopped);
                    }
                    public void validate()throws IOException {
                        // No publication until the downloader has checked lengths, synced
                        // all ranges, committed its checkpoint and accepted this generation.
                        try {
                            while(!accepted.await(100,TimeUnit.MILLISECONDS))
                                if(stopped())throw new InterruptedIOException();
                        } catch(InterruptedException e) {
                            Thread.currentThread().interrupt();throw new InterruptedIOException();
                        }
                        if(stopped())throw new InterruptedIOException();
                        store.validateMux(p,primary,audio,expected);
                        check(id,handle);
                        publishing=true;
                    }
                }
                Writer w=new Writer();
                actual=p.create(store,w,w);
            } catch(IOException | RuntimeException problem) {
                failure=new IOException("Live MP4 incomplete",problem);
            } finally {local.release();liveSlot.release();}
        }
        boolean finish(boolean ok)throws IOException {
            if(worker==null)return false;
            if(!ok)aborted=true;
            if(ok && !aborted && worker.isAlive())status(id,name,"正在保存",-2);
            accepted.countDown();
            boolean interrupted=false;
            while(worker.isAlive()) {
                try {worker.join();} catch(InterruptedException e){aborted=true;interrupted=true;}
            }
            if(interrupted)Thread.currentThread().interrupt();
            if(actual!=null){saved(id,primary,audio,actual);return true;}
            if(!ok)return false; // ordinary task reconciliation handles a paused transfer
            check(id,handle);
            if(publishing || Publication.recover(folder,new MediaPublication(TransferService.this,id))!=Publication.State.FREE)
                throw failure!=null?failure:new IOException("Unresolved publication");
            return false;
        }
    }

    private boolean publishMux(String id,String name,ActiveHandle handle,File folder,File primary,File audio)throws IOException {
        File root=Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
        DiskSpace.shared().checkRemaining(root,primary.length()+audio.length());
        MediaPublication store=new MediaPublication(this,id);
        Publication publication=new Publication(folder,name);
        Publication.require(prefs.edit().putString(id+".receipt",publication.token).commit());
        long start=SystemClock.elapsedRealtime();
        status(id,name,"正在合并音画",-2);
        class DirectMux implements Publication.Writer, Publication.PendingCheck {
            long[] expected;
            long verified;
            public void write(OutputStream out)throws IOException {
                check(id,handle);
                expected=FastMp4.writeTo(primary,audio,out,
                    ()->closing || handle.cancelled.get() || queue.state(id)==TransferQueue.State.PAUSED,
                    pct->{check(id,handle);status(id,name,"正在合并音画 · "+pct+"%",pct);});
                check(id,handle);
            }
            public void validate()throws IOException {
                check(id,handle);
                try {
                    store.validateMux(publication,primary,audio,expected);
                } catch(InterruptedIOException stopped) {
                    throw stopped;
                } catch(IOException | RuntimeException invalid) {
                    throw new FastMp4.Unsupported();
                }
                check(id,handle);
                verified=SystemClock.elapsedRealtime();
                status(id,name,"正在保存",-2);
            }
        }
        DirectMux mux=new DirectMux();
        String actual;
        try {
            actual=publication.create(store,mux,mux);
        } catch(FastMp4.Unsupported unsupported) {
            check(id,handle);
            // Only retry once the original transaction is provably gone.
            if(Publication.recover(folder,store)!=Publication.State.FREE)throw unsupported;
            check(id,handle);
            return false;
        }
        android.util.Log.i("LumaMux","direct=true mux_ms="+(mux.verified-start)
                +" save_ms="+(SystemClock.elapsedRealtime()-mux.verified));
        saved(id,primary,audio,actual);
        return true;
    }

    private void save(Intent request,String id,String name,ActiveHandle handle,File folder,
                      File primary,File audio,String second,Uri doc)throws IOException {
        check(id,handle);
        File output=primary;
        if(request.getBooleanExtra("hls",false)) {
            DiskSpace.shared().checkRemaining(folder,primary.length());
            status(id,name,"正在封装 MP4",-2);
            output=new File(folder,"joined.mp4");
            // Two independent extractors read the muxed TS; reuse existing A/V checks and MP4 writer.
            JoinTracks.join(primary,primary,output,()->closing || handle.cancelled.get() || queue.state(id)==TransferQueue.State.PAUSED);
            // Both TS tracks could have ended early at the same boundary.
            android.media.MediaMetadataRetriever probe=new android.media.MediaMetadataRetriever();
            try {
                probe.setDataSource(output.getPath());
                String length=probe.extractMetadata(android.media.MediaMetadataRetriever.METADATA_KEY_DURATION);
                long expectedMs=request.getLongExtra("hlsDurationMs",0);
                if(length==null || expectedMs<=0 || Math.abs(Long.parseLong(length)-expectedMs)>Math.min(2000,Math.max(500,expectedMs/100)))
                    throw new IOException("hls_duration");
            } finally { probe.release(); }
        } else if(second!=null) {
            if(doc==null && name.toLowerCase(Locale.ROOT).endsWith(".mp4")
                    && publishMux(id,name,handle,folder,primary,audio))return;
            DiskSpace.shared().checkRemaining(folder,primary.length()+audio.length());
            status(id,name,"正在合并音画",-2);
            output=new File(folder,"joined.mp4");
            long muxStart=SystemClock.elapsedRealtime();
            boolean fastMux=TrackMerger.merge(primary,audio,output,
                    ()->closing || handle.cancelled.get() || queue.state(id)==TransferQueue.State.PAUSED,
                    pct->{
                        check(id,handle);
                        status(id,name,pct<0?"正在合并音画 · 兼容模式":"正在合并音画 · "+pct+"%",pct);
                    });
            android.util.Log.i("LumaMux","fast="+fastMux+" mux_ms="+(SystemClock.elapsedRealtime()-muxStart));
        }
        check(id,handle);
        RecoveryPlan savePlan=RecoveryPlan.read(
                request.getStringExtra("plan"),doc!=null,request.getLongExtra("expected",-1)>=0);
        long exactMediaSize=second==null?request.getLongExtra("mediaExactSize",-1L):-1L;
        boolean verifyContainer=SingleFileIntegrity.shouldVerifyContainer(
                savePlan.kind,second!=null,doc!=null,
                request.getBooleanExtra("biliCover",false),
                request.getBooleanExtra("webMp4",false),
                Sources.isCnOriginReferer(request.getStringExtra("ref")));
        if(doc==null && (verifyContainer || exactMediaSize>0L)) {
            boolean requireMp4=second==null && (savePlan.kind==RecoveryPlan.Kind.BILI
                    || savePlan.kind==RecoveryPlan.Kind.PGC
                    || request.getBooleanExtra("webMp4",false));
            try {
                SingleFileIntegrity.verifyStagedMedia(output,name,exactMediaSize,requireMp4);
            } catch(IOException invalid) {
                output.delete();
                new File(output+".checkpoint").delete();
                SegmentedRangeDownloader.clearSegmentMeta(output);
                throw (invalid instanceof RangeFile.Invalid)?invalid:new RangeFile.Invalid();
            }
        }
        File pubRoot=Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
        if(doc==null) {
            DiskSpace.shared().checkRemaining(pubRoot,output.length());
            status(id,name,"正在保存",-2);
        } else {
            long docSize=request.getLongExtra("size",-1);
            if(docSize>0)DiskSpace.shared().checkRemaining(pubRoot,docSize);
        }
        File source=output;
        MediaPublication store=new MediaPublication(this,id);
        Publication publication=new Publication(folder,name);
        // Persist the indexed task before an insert can leave an orphan.
        Publication.require(prefs.edit().putString(id+".receipt",publication.token).commit());
        long saveStart=SystemClock.elapsedRealtime();
        String actual=publication.create(store,out->{
            if(doc!=null) {
                status(id,name,"正在读取授权文件",-2);
                handle.last=0;
                checkDocumentPolicy(id,doc);
                try(InputStream in=getContentResolver().openInputStream(doc)) {
                    DocumentCopy.copy(in,out,request.getLongExtra("size",-1),(got,total)->{
                        check(id,handle);
                        checkDocumentPolicy(id,doc);
                        long now=SystemClock.elapsedRealtime();
                        if(handle.last==0 || now-handle.last>750) {
                            handle.last=now;
                            int pct=total>0?(int)Math.max(0,Math.min(100,got*100/total)):-2;
                            status(id,name,"读取中 · "+(total>0?pct+"%":(got/1024)+" KB"),pct);
                        }
                    });
                }
            } else try(InputStream in=new FileInputStream(source)) {
                handle.last=SystemClock.elapsedRealtime();
                DocumentCopy.copy(in,out,source.length(),(got,total)->{
                    check(id,handle);
                    long now=SystemClock.elapsedRealtime();
                    if(total>0 && now-handle.last>=1000) {
                        int pct=(int)Math.min(99,100.0*got/total);
                        status(id,name,"正在保存 · "+pct+"%",pct);
                        handle.last=now;
                    }
                });
            }
            check(id,handle);
        });
        if(second!=null && doc==null)
            android.util.Log.i("LumaMux","save_ms="+(SystemClock.elapsedRealtime()-saveStart));
        saved(id,primary,audio,actual);
    }

    private void saved(String id,File primary,File audio,String actual) {
        // Publication succeeded: never leave stale segmented metadata behind for this id.
        SegmentedRangeDownloader.clearSegmentMeta(primary);
        SegmentedRangeDownloader.clearSegmentMeta(audio);
        pending.remove(id);
        if(queue.activeCount()<=1)notifyOnce("下载完成",actual+" 已保存到 Download/Link");
    }

    private void abortAllActive() {
        for(ActiveHandle handle:writers)handle.abort();
    }

    @Override public void onTimeout(int startId,int fgsType) {
        timedOut=true;
        closing=true;
        aborted=true;
        updateCpu();
        abortAllActive();
        notifyOnce("后台下载已暂停","系统后台下载时限已到，点击打开应用可继续。");
        stopForeground(STOP_FOREGROUND_REMOVE);
        stopSelf();
    }
    /**
     * An idle stop is the service leaving because nothing else needs it: every item is
     * either paused by the user or already finished. Anything else is an abort (timeout or
     * an outside stop), where the process can no longer honour its queue.
     */
    boolean idleStop() {
        return ServiceExit.idle(timedOut,queue.activeCount());
    }
    @Override public void onDestroy(){
        boolean idle=idleStop();
        synchronized(this) {
            closing=true;
            // Only an abort makes unwinding writers drop their entries; an idle stop has no
            // writer left to unwind, and its paused items must stay resumable.
            aborted=aborted || ServiceExit.aborted(timedOut,idle);
            abortAllActive();
            worker.shutdownNow();
            copies.shutdownNow();
            main.removeCallbacks(renew);
            main.removeCallbacks(checkHeld);
            updateCpu();
            if(!idle)for(Map.Entry<String,Integer> entry:owned.entrySet()) {
                String id=entry.getKey();
                synchronized(queue) {
                    if(!queue.dropUnstarted(id,entry.getValue()))continue;
                    pending.remove(id);
                    if(!prefs.contains(id+".file"))prefs.edit().putString(id,stopped()).apply();
                }
            }
        }
        NetGuard.get().removeListener(netGuardListener);
        // A destroyed service cannot promise automatic resumption. Keep the request
        // available for a user retry, but never leave a phantom hold in the next service.
        synchronized(queue) {
            for(String id:new ArrayList<>(NetHold.heldIds())) {
                if(queue.state(id)!=TransferQueue.State.PAUSED)continue;
                NetHold.markUserPaused(id);
                prefsSet(this,id,true,stopped());
            }
        }
        super.onDestroy();
    }
}
