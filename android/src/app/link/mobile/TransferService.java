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
 * Serial, user-started transfers. Signed URLs never enter the task index.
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
    private static final ExecutorService socketCloser=Executors.newCachedThreadPool();
    private static final Map<String,ActiveHandle> activeHandles=new ConcurrentHashMap<>();

    private static final class ActiveHandle {
        final Object waitMonitor=new Object();
        final AtomicBoolean cancelled=new AtomicBoolean();
        final AtomicReference<HttpURLConnection> connection=new AtomicReference<>();
        void abort() {
            cancelled.set(true);
            synchronized(waitMonitor){waitMonitor.notifyAll();}
            HttpURLConnection c=connection.getAndSet(null);
            if(c!=null) {
                socketCloser.execute(()->{
                    try{c.disconnect();}catch(RuntimeException ignored){}
                });
            }
        }
    }

    /** Ids this service instance accepted, so onDestroy clears only its own leftovers. */
    final Set<String> owned=ConcurrentHashMap.newKeySet();
    final ExecutorService worker=Executors.newSingleThreadExecutor();
    SharedPreferences prefs;
    long last;
    volatile boolean closing,timedOut,aborted;
    volatile String running;
    volatile boolean wifiOnly;

    String stopped() {
        return ServiceExit.notice(timedOut);
    }

    /** Queued, running or paused; completed and legacy items are never in the queue. */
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
        TransferQueue.State prev=queue.pause(id);
        if(prev==null)return false;
        context.getSharedPreferences(STORE,MODE_PRIVATE).edit().putBoolean(id+".paused",true).apply();
        ActiveHandle handle=activeHandles.get(id);
        if(handle!=null)handle.abort();
        return true;
    }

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

    static boolean discard(Context context,String id) {
        if(id==null || !reconciling.add(id))return false;
        try {return discardLocked(context,id);}
        finally {reconciling.remove(id);}
    }

    private static boolean discardLocked(Context context,String id) {
        if(id==null || !id.matches("[0-9a-f]{64}")) return false;
        SharedPreferences index=context.getSharedPreferences(STORE,MODE_PRIVATE);
        if(index.contains(id+".file"))return false;
        if(hasJournal(context,id))return discardJournalLocked(context,id,index);
        // Taking the queue entry first is the single-writer guard: no run can begin now,
        // and a live writer makes this fail before any file is touched.
        if(!queue.remove(id))return false;
        // A writer could have finished between the first check and queue removal.
        if(index.contains(id+".file") || hasJournal(context,id))return false;
        return deleteFolderAndForget(context,id,index);
    }

    /** User-confirmed exit from a stuck CHECK card. Never deletes published (non-pending) files. */
    private static boolean discardJournalLocked(Context context,String id,SharedPreferences index) {
        if(queue.active(id) || queue.hasWriter(id))return false;
        if(!queue.remove(id))return false;
        // Best effort removal of our own pending row only; a user exit never depends on MediaStore state.
        try {new MediaPublication(context,id).cancelForDiscard();} catch(RuntimeException ignored) {}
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
            if(hasJournal(context,id) ||
                context.getSharedPreferences(STORE,MODE_PRIVATE).contains(id+".file"))return false;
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
        int token=queue.activate(id);
        if(token<0)return false;
        try {
            String generation=UUID.randomUUID().toString();
            // Callers use IO. Persist the complete choice before handing off to the system.
            boolean saved=index.edit().putString(id+".generation",generation)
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
            context.startForegroundService(request);
            return true;
        } catch(RuntimeException e){queue.rollbackActivate(id,token);throw e;}
    }

    @Override public IBinder onBind(Intent intent){return null;}
    @Override public void onCreate() {
        super.onCreate();
        prefs=getSharedPreferences(STORE,MODE_PRIVATE);
        getSystemService(NotificationManager.class).createNotificationChannel(
            new NotificationChannel(CHANNEL,"Luma 后台下载",NotificationManager.IMPORTANCE_LOW));
    }

    Notification notification(String title,String text,int pct,boolean ongoing) {
        PendingIntent show=PendingIntent.getActivity(this,0,
            new Intent(this,MainActivity.class).setAction("app.link.TASKS"),PendingIntent.FLAG_IMMUTABLE);
        Notification.Builder b=new Notification.Builder(this,CHANNEL)
            .setContentTitle(title).setContentText(text)
            .setContentIntent(show)
            .setSmallIcon(ongoing?android.R.drawable.stat_sys_download:android.R.drawable.stat_sys_download_done)
            .setOngoing(ongoing).setAutoCancel(!ongoing);
        if(ongoing && pct>=0)b.setProgress(100,pct,false);
        else if(ongoing && pct==-2)b.setProgress(0,0,true);
        return b.build();
    }

    void notifyOnce(String title,String text) {
        try {
            getSystemService(NotificationManager.class).notify(NOTICE_DONE,notification(title,text,-1,false));
        } catch(RuntimeException ignored){}
    }

    @Override public int onStartCommand(Intent request,int flags,int startId) {
        startForeground(NOTICE_ONGOING,notification("Luma · 微光下载器","正在处理下载队列",-2,true),
            ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        String id=request==null?null:request.getStringExtra("id");
        String name=request==null?null:request.getStringExtra("name");
        if(id==null || !id.matches("[0-9a-f]{64}") || name==null) {
            if(queue.activeCount()==0)stopSelfResult(startId);
            return START_NOT_STICKY;
        }
        // The caller reserved a token before startForegroundService, so a pause, discard or
        // discard-and-restart taken since then is visible here. accept() returns null when
        // this request no longer belongs to the current entry; it must then write nothing,
        // or it would overwrite a newer request or resurrect a discarded task.
        int token=request.getIntExtra("token",0);
        if(token<=0) {
            if(queue.activeCount()==0)stopSelfResult(startId);
            return START_NOT_STICKY;
        }
        TransferQueue.State accepted=queue.accept(id,token);
        if(accepted==null) {
            if(queue.activeCount()==0)stopSelfResult(startId);
            return START_NOT_STICKY;
        }
        final int queuedToken=token;
        final boolean held=accepted==TransferQueue.State.PAUSED;
        pending.put(id,request);
        owned.add(id);
        if(held)prefs.edit().putBoolean(id+".paused",true).putString(id,"已暂停").apply();
        if(held) {
            // Paused before this request arrived: keep it for resuming, do not run it.
            if(queue.activeCount()==0)stopSelfResult(startId);
            return START_NOT_STICKY;
        }
        try {worker.execute(()->run(request,id,name,queuedToken,startId));}
        catch(RejectedExecutionException stopping) {
            queue.remove(id);
            pending.remove(id);
            owned.remove(id);
            if(!prefs.contains(id+".file"))prefs.edit().putString(id,stopped()).apply();
            stopSelfResult(startId);
        }
        return START_NOT_STICKY;
    }

    void run(Intent request,String id,String name,int token,int startId) {
        boolean began=false;
        ActiveHandle handle=null;
        try {
            if(!queue.begin(id,token)) {
                // Paused or removed while waiting behind another transfer: never start it.
                if(queue.state(id)==TransferQueue.State.PAUSED)prefs.edit().putString(id,"已暂停").apply();
                return;
            }
            began=true;
            handle=new ActiveHandle( );
            activeHandles.put(id,handle);
            synchronized(this) {
                // A stop that began before this run took the writer must still be reported,
                // so fall through to the catch block and write the stopped() text instead of
                // returning with "排队中" left in the index.
                if(closing || queue.state(id)==TransferQueue.State.PAUSED)throw new InterruptedIOException();
                running=id;
                wifiOnly=request.getBooleanExtra("wifi",false);
            }
            transfer(request,id,name,handle);
        } catch(Exception e) {
            boolean stop=queue.state(id)==TransferQueue.State.PAUSED;
            String message=ErrorMapper.classify(e,wifiOnly,request.hasExtra("doc"),closing,stop,timedOut);
            prefs.edit().putString(id,message).apply();
        } finally {
            if(handle!=null) {
                handle.abort();
                activeHandles.remove(id,handle);
            }
            queue.end(id);
            synchronized(this){if(id.equals(running))running=null;}
            // Clear any leftover interrupt state on the single-thread executor before next task runs.
            Thread.interrupted();
            // This instance no longer owes anything for the id, whether or not it began, so
            // an idle stop on the way out keeps paused items but never claims them.
            owned.remove(id);
            // An aborted service (timeout or outside stop) drops the entry its writer held so the task
            // page offers "恢复下载". A run that never began must not drop anything, because
            // a pause-then-resume may already own a newer entry for the same id. A normal
            // pause stays in either case, since it blocks a second writer.
            if(began && (aborted || queue.state(id)!=TransferQueue.State.PAUSED)) {
                if(queue.remove(id))pending.remove(id);
                if(aborted && !prefs.contains(id+".file"))prefs.edit().putString(id,stopped()).apply();
            } else if(!began && aborted && queue.state(id)==TransferQueue.State.PAUSED
                    && !queue.hasWriter(id)) {
                // The request this run carried was paused before it could begin, and the
                // service is going away, so the pause cannot be resumed from memory.
                if(queue.remove(id))pending.remove(id);
                if(!prefs.contains(id+".file"))prefs.edit().putString(id,stopped()).apply();
            }
            if(!closing && queue.activeCount()==0)stopSelfResult(startId);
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
        try {
            getSystemService(NotificationManager.class).notify(NOTICE_ONGOING,notification(name,text,pct,true));
        } catch(RuntimeException ignored){}
    }

    Network waitForNetwork(String id,String name,ActiveHandle handle)throws IOException {
        ConnectivityManager manager=getSystemService(ConnectivityManager.class);
        long until=SystemClock.elapsedRealtime()+120000;
        boolean waiting=false;
        while(true) {
            check(id,handle);
            Network network=manager.getActiveNetwork();
            NetworkCapabilities caps=manager.getNetworkCapabilities(network);
            boolean wifiOrUnmeteredVpn=caps!=null
                && (caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
                    || (caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN) && !manager.isActiveNetworkMetered()))
                && !caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR);
            if(caps!=null && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
                && (!wifiOnly || wifiOrUnmeteredVpn))return network;
            if(!waiting){status(id,name,wifiOnly?"等待 Wi-Fi · 最多 2 分钟":"等待网络恢复 · 最多 2 分钟",-2);waiting=true;}
            long remaining=until-SystemClock.elapsedRealtime();
            if(remaining<=0)throw new Offline();
            synchronized(handle.waitMonitor) {
                check(id,handle);
                try {handle.waitMonitor.wait(Math.min(750L,remaining));}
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

    HttpURLConnection openConnection(Network network,URI uri,String ref,boolean followAuto)throws IOException {
        return openConnection(network,uri,ref,followAuto,false);
    }

    HttpURLConnection openConnection(Network network,URI uri,String ref,boolean followAuto,boolean afterBiliRedirect)throws IOException {
        boolean officialCdn=Sources.trustedBiliCdn(uri);
        if(!"https".equalsIgnoreCase(uri.getScheme()) || uri.getHost()==null || uri.getRawUserInfo()!=null)
            throw new RangeFile.Invalid();
        // Initial requests carrying a Bilibili Referer must target official bilivideo domains. After a
        // legitimate 302 from bilivideo.com to a partner CDN (e.g. *.nexitech.cn), follow over HTTPS and
        // send only the generic origin referer https://www.bilibili.com/ (partner CDNs enforce bilibili
        // anti-leech Referer check and return 403 without it), never a video-specific URL or user info.
        if(ref!=null && !officialCdn && !afterBiliRedirect)
            throw new RangeFile.Invalid();
        String effectiveRef=ref==null?null:(officialCdn?ref:"https://www.bilibili.com/");
        HttpURLConnection c=wifiOnly && network!=null
            ?PublicMedia.configureMedia((HttpURLConnection)network.openConnection(uri.toURL()),effectiveRef)
            :PublicMedia.openMedia(uri,effectiveRef);
        if(followAuto)c.setInstanceFollowRedirects(true);
        return c;
    }

    void fetch(String id,String name,String raw,String ref,String label,File file,ActiveHandle handle)throws IOException {
        last=0;
        long[] previous={-1};
        final Network[] boundNetwork={null};
        RangeFile.Hook hook=new RangeFile.Hook() {
            public void track(HttpURLConnection connection) {
                handle.connection.set(connection);
                if(connection!=null && (closing || handle.cancelled.get() || queue.state(id)==TransferQueue.State.PAUSED)) {
                    if(handle.connection.compareAndSet(connection,null)) {
                        socketCloser.execute(()->{ try{connection.disconnect();}catch(RuntimeException ignored){} });
                    }
                }
            }
            public boolean cancelled() {
                return closing || handle.cancelled.get() || queue.state(id)==TransferQueue.State.PAUSED;
            }
            public void checkSpace(long remainingBytes)throws IOException {
                if(remainingBytes>0)ensureSpace(file.getParentFile(),remainingBytes,16L*1024*1024);
            }
            public HttpURLConnection openRedirect(URI next)throws IOException {
                boolean cameFromBili=ref!=null;
                return openConnection(boundNetwork[0],next,ref,false,cameFromBili);
            }
        };
        RangeFile.download(file,raw,()->{
            check(id,handle);
            Network network=waitForNetwork(id,name,handle);
            boundNetwork[0]=network;
            URI uri=URI.create(raw);
            if(ref!=null && !Sources.trustedBiliCdn(uri))
                throw new RangeFile.Invalid();
            // Always handle redirects in RangeFile when referer is set so Bilibili CDN 302
            // preserves Range/If-Range over HTTPS and never downgrades to HTTP.
            return openConnection(network,uri,ref,false);
        },(got,total)->{
            check(id,handle);
            if(total==-3) {
                last=0;
                status(id,name,"网络波动，正在自动重试…",-2);
                return;
            }
            long now=SystemClock.elapsedRealtime();
            if(last==0 || now-last>750) {
                String speed=previous[0]>=0 && got>previous[0] && last>0 && total!=-2?
                    android.text.format.Formatter.formatFileSize(this,(got-previous[0])*1000/(now-last))+"/s · ":"";
                last=now;
                previous[0]=total==-2?-1:got;
                String size=android.text.format.Formatter.formatFileSize(this,got);
                int pct=-2;
                if(total>0) {
                    pct=(int)Math.max(0,Math.min(100,got*100/total));
                    size+=" / "+android.text.format.Formatter.formatFileSize(this,total)+" · "+pct+"%";
                }
                status(id,name,(total==-2?"校验断点":label)+" · "+speed+size,pct);
            }
        },hook);
    }

    /** Tries the primary CDN node then trusted backup nodes on node-specific HTTP/IO failures. */
    private void fetchWithCandidates(String id,String name,String primaryUrl,String[] backups,
                                     String ref,String label,File file,ActiveHandle handle)throws IOException {
        List<String> urls=MediaFailover.candidates(primaryUrl,backups,MediaFailover.DEFAULT_MAX_CANDIDATES);
        if(urls.isEmpty())throw new RangeFile.Invalid();
        IOException last=null;
        for(int i=0;i<urls.size();i++) {
            check(id,handle);
            try {
                fetch(id,name,urls.get(i),ref,label,file,handle);
                return;
            } catch(InterruptedIOException stop) {
                throw stop;
            } catch(IOException e) {
                if(!MediaFailover.retryableNodeError(e))throw e;
                last=e;
                check(id,handle);
                if(i+1<urls.size())status(id,name,label+" · 候选源切换中…",-2);
            }
        }
        throw last!=null?last:new IOException("No candidate source");
    }

    void transfer(Intent request,String id,String name,ActiveHandle handle)throws IOException {
        check(id,handle);
        File folder=new File(getFilesDir(),"transfers/"+id);
        if(!folder.isDirectory() && !folder.mkdirs())throw new IOException();
        File primary=new File(folder,"primary"), audio=new File(folder,"audio"), output=primary;
        String ref=request.getStringExtra("ref"),second=request.getStringExtra("audio");
        Uri doc=request.getParcelableExtra("doc");
        if(doc==null) {
            fetchWithCandidates(id,name,request.getStringExtra("url"),request.getStringArrayExtra("urlBackups"),
                ref,second==null?"下载中":"下载视频",primary,handle);
        }
        long expected=request.getLongExtra("expected",-1);
        if(expected>=0 && primary.length()!=expected) {
            new File(primary+".checkpoint").delete();
            SegmentedRangeDownloader.clearSegmentMeta(primary);
            throw new RangeFile.Invalid();
        }
        if(second!=null) {
            fetchWithCandidates(id,name,second,request.getStringArrayExtra("audioBackups"),ref,"下载音轨",audio,handle);
            check(id,handle);
            ensureSpace(folder,primary.length()+audio.length(),16L*1024*1024);
            status(id,name,"正在合并音画",-2);
            output=new File(folder,"joined.mp4");
            JoinTracks.join(primary,audio,output,()->closing || handle.cancelled.get() || queue.state(id)==TransferQueue.State.PAUSED);
        }
        check(id,handle);
        if(doc==null) {
            ensureSpace(folder,output.length(),8L*1024*1024);
            status(id,name,"正在保存",-2);
        } else {
            long docSize=request.getLongExtra("size",-1);
            if(docSize>0)ensureSpace(folder,docSize,8L*1024*1024);
        }
        File source=output;
        MediaPublication store=new MediaPublication(this,id);
        Publication publication=new Publication(folder,name);
        // Persist the indexed task before an insert can leave an orphan.
        Publication.require(prefs.edit().putString(id+".receipt",publication.token).commit());
        String actual=publication.create(store,out->{
            if(doc!=null) {
                status(id,name,"正在读取授权文件",-2);
                last=0;
                try(InputStream in=getContentResolver().openInputStream(doc)) {
                    DocumentCopy.copy(in,out,request.getLongExtra("size",-1),(got,total)->{
                        check(id,handle);
                        long now=SystemClock.elapsedRealtime();
                        if(last==0 || now-last>750) {
                            last=now;
                            int pct=total>0?(int)Math.max(0,Math.min(100,got*100/total)):-2;
                            status(id,name,"读取中 · "+(total>0?pct+"%":(got/1024)+" KB"),pct);
                        }
                    });
                }
            } else try(InputStream in=new FileInputStream(source)) {
                DocumentCopy.copy(in,out,source.length(),(got,total)->check(id,handle));
            }
            check(id,handle);
        });
        // Publication succeeded: never leave stale segmented metadata behind for this id.
        SegmentedRangeDownloader.clearSegmentMeta(primary);
        pending.remove(id);
        if(queue.activeCount()<=1)notifyOnce("下载完成",actual+" 已保存到 Download/Link");
    }

    private void abortAllActive() {
        for(ActiveHandle handle:activeHandles.values())handle.abort();
    }

    @Override public void onTimeout(int startId,int fgsType) {
        timedOut=true;
        closing=true;
        aborted=true;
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
            // A paused item is kept in an idle stop and reported on an abort. The running
            // task keeps its lock until its own writer unwinds, which acts on `aborted`.
            for(String id:queue.ids()) {
                if(id.equals(running) || queue.hasWriter(id))continue;
                owned.remove(id);
                if(idle)continue;
                if(!queue.remove(id))continue;
                pending.remove(id);
                if(!prefs.contains(id+".file"))prefs.edit().putString(id,stopped()).apply();
            }
        }
        super.onDestroy();
    }
}
