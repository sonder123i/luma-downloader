package app.link.mobile;

import android.app.*;
import android.content.*;
import android.database.Cursor;
import android.net.Uri;
import android.os.*;
import android.provider.MediaStore;
import java.io.*;
import java.net.*;
import java.security.MessageDigest;
import java.util.*;

/** Separate instrumentation APK, never included in the candidate. */
public final class M1Probe extends Instrumentation {
    static final int SIZE = 8*1024*1024;
    static final String TARGET = "app.link.mobile.m1verify";
    String phase, key;
    Bundle args;
    Context context;
    volatile long range = -1;
    final java.util.concurrent.CountDownLatch resumed = new java.util.concurrent.CountDownLatch(1);
    @Override public void callActivityOnResume(Activity activity) {
        super.callActivityOnResume(activity);
        if (activity.getClass().getName().equals("app.link.mobile.MainActivity")) resumed.countDown();
    }
    @Override public void onCreate(Bundle b) {
        super.onCreate(b);
        phase = b.getString("phase");
        args = b;
        key = b.getString("key");
        start();
    }
    void event(String value) {
        Bundle b = new Bundle();
        b.putString("m1", value);
        sendStatus(1, b);
    }
    static void require(boolean ok, String label) {
        if (!ok) throw new AssertionError(label);
    }
    // No external traffic. Only the reserved fixture host returns synthetic bytes.
    void installFixture(byte[] data) {
        URL.setURLStreamHandlerFactory(protocol -> !"https".equals(protocol) ? null : new URLStreamHandler() {
            protected URLConnection openConnection(URL url) throws IOException {
                if (!"192.0.2.1".equals(url.getHost())) throw new IOException("fixture only");
                return new HttpURLConnection(url) {
                    int offset;
                    public void connect() {}
                    public void disconnect() {}
                    public boolean usingProxy() { return false; }
                    public int getResponseCode() {
                        String h = getRequestProperty("Range");
                        offset = h == null ? 0 : Integer.parseInt(h.substring(6, h.length()-1));
                        range = offset;
                        return offset == 0 ? 200 : 206;
                    }
                    public String getHeaderField(String name) {
                        if ("ETag".equalsIgnoreCase(name)) return "\"m1\"";
                        if ("Content-Type".equalsIgnoreCase(name)) return "application/octet-stream";
                        if ("Content-Length".equalsIgnoreCase(name)) return ""+(SIZE-offset);
                        if (offset > 0 && "Content-Range".equalsIgnoreCase(name))
                            return "bytes "+offset+"-"+(SIZE-1)+"/"+SIZE;
                        return null;
                    }
                    public long getContentLengthLong() { return SIZE-offset; }
                    public InputStream getInputStream() {
                        final long start = SystemClock.elapsedRealtime();
                        return new ByteArrayInputStream(data,offset,SIZE-offset) {
                            public synchronized int read(byte[] b,int off,int len) {
                                if ("soak".equals(phase)) {
                                    long due = start + (long)(Math.min(count,pos+8192)-offset)*1850000/SIZE;
                                    SystemClock.sleep(Math.max(0,due-SystemClock.elapsedRealtime()));
                                    return super.read(b,off,Math.min(len,8192));
                                }
                                SystemClock.sleep("thaw".equals(phase) ? 370 : 45);
                                return super.read(b,off,Math.min(len,65536));
                            }
                        };
                    }
                };
            }
        });
    }
    String digest(byte[] bytes) throws Exception {
        StringBuilder s = new StringBuilder();
        for (byte b : MessageDigest.getInstance("SHA-256").digest(bytes)) s.append(String.format(Locale.ROOT,"%02x",b&255));
        return s.toString();
    }
    void verify(Uri uri, byte[] bytes) throws Exception {
        ContentResolver cr = context.getContentResolver();
        try (Cursor c = cr.query(uri,new String[]{"owner_package_name","relative_path","_display_name","is_pending","_size"},null,null,null)) {
            require(c != null && c.getCount()==1 && c.moveToFirst(),"missing row");
            require(TARGET.equals(c.getString(0)) && GeneralStore.DIR.equals(c.getString(1))
                && c.getString(2).startsWith(key) && c.getInt(3)==0 && c.getLong(4)==SIZE,"unexpected row");
        }
        try(InputStream in = cr.openInputStream(uri)) {
            byte[] block = new byte[65536];
            int p = 0;
            for(int n; (n=in.read(block))!=-1;) for(int i=0;i<n;i++) require(block[i]==bytes[p++],"wrong content");
            require(p==bytes.length,"truncated");
        }
    }
    void pending() throws Exception {
        GeneralStore store = new GeneralStore(context,key);
        if ("pending".equals(phase)) {
            Publication p = new Publication(store.folder,key+".bin");
            p.create(store, out -> {
                out.write(new byte[32768]);
                out.flush();
                require(store.inspect(p).pending,"missing pending");
                event("pending");
                SystemClock.sleep(20000);
                throw new IOException("test deadline");
            });
        } else {
            Publication p = Publication.load(store.folder);
            require(store.inspect(p).pending,"lost pending");
            GeneralDownloadManager m = GeneralDownloadManager.tryAcquire(context);
            require(m!=null && !Publication.journal(store.folder).exists(),"pending recovery");
            require(store.inspect(p)==null,"orphan");
            require(Publication.recover(store.folder,store)==Publication.State.FREE,"repeated recovery");
            event("cleared");
            m.shutdown();
        }
    }
    // A one-run test CA and CONNECT proxy apply only to this instrumentation process.
    // The production URL validator, HTTPS implementation and hostname checks stay intact.
    void wire() throws Exception {
        byte[] der=android.util.Base64.decode(args.getString("cert"),0);
        java.security.KeyStore store=java.security.KeyStore.getInstance("BKS");
        store.load(null,null);
        store.setCertificateEntry("fixture",java.security.cert.CertificateFactory.getInstance("X.509")
            .generateCertificate(new ByteArrayInputStream(der)));
        javax.net.ssl.TrustManagerFactory tm=javax.net.ssl.TrustManagerFactory.getInstance(
            javax.net.ssl.TrustManagerFactory.getDefaultAlgorithm());
        tm.init(store);
        javax.net.ssl.SSLContext tls=javax.net.ssl.SSLContext.getInstance("TLS");
        tls.init(null,tm.getTrustManagers(),null);
        javax.net.ssl.HttpsURLConnection.setDefaultSSLSocketFactory(tls.getSocketFactory());
        InetSocketAddress endpoint=new InetSocketAddress(
            "avd".equals(args.getString("route"))?"10.0.2.2":"127.0.0.1",Integer.parseInt(args.getString("port")));
        ProxySelector.setDefault(new ProxySelector(){
            public List<Proxy> select(URI uri) {
                require("192.0.2.1".equals(uri.getHost()),"fixture only");
                return Collections.singletonList(new Proxy(Proxy.Type.HTTP,endpoint));
            }
            public void connectFailed(URI uri,SocketAddress address,IOException e) {}
        });
    }
    void transfer() throws Exception {
        byte[] data = new byte[SIZE];
        for(int i=0;i<SIZE;i++) data[i]=(byte)(i%251);
        if (args.containsKey("cert")) wire(); else installFixture(data);
        Intent intent = context.getPackageManager().getLaunchIntentForPackage(TARGET);
        context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK));
        require(resumed.await(15,java.util.concurrent.TimeUnit.SECONDS),"activity not resumed");
        event("resumed");
        GeneralDownloadManager m = GeneralDownloadManager.tryAcquire(context);
        require(m!=null,"manager");
        ActivityManager system=context.getSystemService(ActivityManager.class);
        boolean restricted="restricted".equals(phase);
        if(restricted) {
            require(system.isBackgroundRestricted(),"restriction not applied");
            event("background");
            SystemClock.sleep(2500);
        }
        String url="https://192.0.2.1/"+key+".bin";
        String id;
        if ("resume".equals(phase) || "wireResume".equals(phase)) {
            GeneralDownloadManager.Task task=m.snapshot().stream().filter(t -> t.filename.startsWith(key)).findFirst().get();
            require("paused".equals(task.status),"unexpected restart "+task.status);
            id=task.id;
            if ("wireResume".equals(phase)) require(id.equals(args.getString("task")),"task changed");
            if(task.needsLink()) m.resumeWithOriginalLink(id,url);
            else m.resume(Collections.singleton(id));
        } else {
            id=m.create(url,key+".bin",1,digest(data));
        }
        boolean reported=false, locked=false;
        boolean soak="soak".equals(phase), waiting=false;
        boolean outage="outage".equals(phase);
        long deadline=SystemClock.elapsedRealtime()+(soak?1920000:"thaw".equals(phase)||outage?105000:60000);
        String manual=null;
        int parallelism=m.maxConcurrent();
        int samples=0;
        long waitingAt=0, stable=0;
        long lockedAt=0,lastSample=0,lastBytes=0;
        boolean permission=context.checkSelfPermission("android.permission.POST_NOTIFICATIONS")==0;
        event("permission "+permission+" enabled "+context.getSystemService(NotificationManager.class).areNotificationsEnabled());
        while(SystemClock.elapsedRealtime()<deadline) {
            GeneralDownloadManager.Task t=m.snapshot().stream().filter(x->x.id.equals(id)).findFirst().get();
            if(restricted) {
                require(range<0 && t.done==0 && t.productUri.isEmpty(),"download before foreground");
                if(("paused".equals(t.status) && "service_stopped".equals(t.errorCode))
                        || ("queued".equals(t.status) && t.message.contains("后台启动"))) {
                    require(!new File(context.getFilesDir(),"general-transfers/"+id+"/primary").exists(),
                            "unexpected partial");
                    event("blocked "+t.status);
                    long limit=SystemClock.elapsedRealtime()+15000;
                    while(system.isBackgroundRestricted() && SystemClock.elapsedRealtime()<limit)
                        SystemClock.sleep(100);
                    require(!system.isBackgroundRestricted(),"background policy not restored");
                    context.startActivity(intent);
                    SystemClock.sleep(1200);
                    restricted=false;
                    m.resume(Collections.singleton(id));
                    m.retryForeground();
                }
            }
            if("failed".equals(t.status)) throw new AssertionError("failed "+t.errorCode+" "+t.done);
            if(!reported && t.done>0) {
                if(outage) {
                    m.setMaxConcurrent(1);
                    manual=m.create(url+".manual",key+"-manual.bin",1,"");
                    m.pause(Collections.singleton(manual));
                    m.setMaxConcurrent(parallelism);
                }
                event("running "+range);
                reported=true;
            }
            if(!waiting && "waiting".equals(t.status)) {
                waitingAt=SystemClock.elapsedRealtime();
                stable=t.done;
                event("waiting "+stable);
                waiting=true;
            }
            boolean dark=!context.getSystemService(PowerManager.class).isInteractive()
                    && context.getSystemService(KeyguardManager.class).isKeyguardLocked();
            long now=SystemClock.elapsedRealtime();
            if (outage && manual!=null) {
                final String paused=manual;
                GeneralDownloadManager.Task other=m.snapshot().stream().filter(x->x.id.equals(paused)).findFirst().get();
                require("paused".equals(other.status) && other.done==0,"manual task restarted");
                if (waiting && samples<8 && now-waitingAt>=(samples+1)*7500L) {
                    long bytes=new File(context.getFilesDir(),"general-transfers/"+id+"/primary").length();
                    require(t.done==stable && bytes==stable && "waiting".equals(t.status),"offline write");
                    event("stable "+(++samples)+" "+bytes);
                }
            }
            if(!locked && dark) {
                event("locked "+t.done); locked=true;
                lockedAt=lastSample=now;
            }
            if ("thaw".equals(phase) && locked && now-lastSample>=5000) {
                long bytes=new File(context.getFilesDir(),"general-transfers/"+id+"/primary").length();
                event("thaw "+(now-lockedAt)/1000+" "+bytes+" "+dark);
                lastSample=now;
            }
            if(soak && locked) {
                require(dark,"lock interrupted at "+(now-lockedAt)/1000);
                if(now-lastSample>=60000) {
                    long bytes=new File(context.getFilesDir(),"general-transfers/"+id+"/primary").length();
                    event("sample "+(now-lockedAt)/1000+" "+t.done+" "+bytes);
                    require(bytes>lastBytes,"stalled on disk");
                    lastSample=now;
                    lastBytes=bytes;
                }
            }
            if ("active".equals(phase) && t.done>=3*1024*1024) {
                long size=new File(context.getFilesDir(),"general-transfers/"+id+"/primary").length();
                require(size>=3*1024*1024 && size<SIZE,"not active");
                event("active "+id+" "+size+" "+android.os.Process.myPid());
                if ("usb".equals(args.getString("route"))) {
                    SystemClock.sleep(3500);
                    require(new File(context.getFilesDir(),"general-transfers/"+id+"/primary").length()>size,
                            "no further writes");
                    event("selfKill");
                    android.os.Process.killProcess(android.os.Process.myPid());
                }
                SystemClock.sleep(15000);
                throw new AssertionError("process survived");
            }
            if("cut".equals(phase) && t.done>=3*1024*1024) {
                event("cut "+t.done); SystemClock.sleep(20000); throw new AssertionError("cut deadline");
            }
            if("completed".equals(t.status)) {
                if(soak) {
                    event("duration "+(now-lockedAt)/1000);
                    require(locked && now-lockedAt>=1800000,"short lock");
                }
                if("offline".equals(phase)) require(waiting && range>0,"no offline resume");
                if(outage) require(samples==8 && stable>0 && range==stable,"unstable resume");
                require(!"resume".equals(phase)||range>0,"full restart");
                Uri uri=Uri.parse(t.productUri);
                verify(uri,data);
                event("verified "+range+" "+locked);
                boolean released=false;
                for(int i=0;i<50;i++){
                    boolean active=false;
                    for(android.service.notification.StatusBarNotification n:context.getSystemService(NotificationManager.class).getActiveNotifications())
                        if(n.getId()==35) active=true;
                    if(!active) { released=true; break; }
                    SystemClock.sleep(100);
                }
                require(context.getContentResolver().delete(uri,null,null)==1,"cleanup");
                require(released,"foreground notification leaked");
                m.shutdown();
                return;
            }
            SystemClock.sleep(100);
        }
        throw new AssertionError("timeout "+m.snapshot().get(0).status);
    }
    @Override public void onStart() {
        Bundle result = new Bundle();
        try {
            context=getTargetContext();
            require(TARGET.equals(context.getPackageName()) && key.matches("m1[a-f0-9]{16}"),"scope");
            if ("pending".equals(phase)||"recover".equals(phase)) pending(); else transfer();
            result.putString("result","PASS");
            finish(Activity.RESULT_OK,result);
        } catch(Throwable e) {
            result.putString("result","FAIL "+e.getClass().getSimpleName()+" "+
                    (e instanceof AssertionError ? e.getMessage() : "")+" "+e.getStackTrace()[0]);
            finish(Activity.RESULT_CANCELED,result);
        }
    }
}
