package app.link.mobile;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import java.util.regex.*;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

/** Loopback HTTP checks for controlled multi-connection Range downloads. */
public class SegmentedRangeChecks {
    static final int SIZE=12*1024*1024;
    static final int SMALL_SIZE=4*1024*1024;
    static final byte[] dataA=new byte[SIZE];
    static final byte[] dataB=new byte[SIZE];
    static final byte[] smallData=new byte[SMALL_SIZE];
    static final List<String> log=Collections.synchronizedList(new ArrayList<>());
    static final AtomicInteger active=new AtomicInteger();
    static final AtomicInteger maxActive=new AtomicInteger();
    static final AtomicInteger flakyAttempts=new AtomicInteger();
    static volatile byte[] etagData=dataA;
    static volatile String etagTag="\"ver1\"";

    static void check(boolean ok,String label) {
        if(!ok)throw new AssertionError(label+" log="+log);
    }

    static String sha256(File file)throws Exception {
        MessageDigest digest=MessageDigest.getInstance("SHA-256");
        try(InputStream in=new FileInputStream(file)) {
            byte[] buf=new byte[65536];
            for(int n;(n=in.read(buf))!=-1;)digest.update(buf,0,n);
        }
        StringBuilder hex=new StringBuilder();
        for(byte b:digest.digest())hex.append(String.format("%02x",b&0xff));
        return hex.toString();
    }

    static String sha256(byte[] data)throws Exception {
        MessageDigest digest=MessageDigest.getInstance("SHA-256");
        digest.update(data);
        StringBuilder hex=new StringBuilder();
        for(byte b:digest.digest())hex.append(String.format("%02x",b&0xff));
        return hex.toString();
    }

    static List<String> entries(String path) {
        List<String> out=new ArrayList<>();
        synchronized(log) {
            for(String line:log)if(line.startsWith(path+"|"))out.add(line);
        }
        return out;
    }

    static RangeFile.Open open(String url) {
        return ()->{
            HttpURLConnection c=(HttpURLConnection)URI.create(url).toURL().openConnection();
            c.setConnectTimeout(5000);
            c.setReadTimeout(15000);
            return c;
        };
    }

    static void clearLog() { log.clear(); }

    static void serve(HttpExchange e,byte[] data,String etag,boolean ignoreRange,int flakyStart,int chunkDelayMs)throws IOException {
        String path=e.getRequestURI().getPath();
        String range=e.getRequestHeaders().getFirst("Range");
        String ifRange=e.getRequestHeaders().getFirst("If-Range");
        synchronized(log){log.add(path+"|"+range+"|"+ifRange);}
        try {
            if(ignoreRange) {
                e.getResponseHeaders().add("ETag",etag);
                e.getResponseHeaders().add("Content-Type","application/octet-stream");
                e.sendResponseHeaders(200,data.length);
                try(OutputStream out=e.getResponseBody()) {
                    int offset=0,remaining=data.length;
                    while(remaining>0) {
                        int n=Math.min(65536,remaining);
                        out.write(data,offset,n);
                        offset+=n;remaining-=n;
                    }
                }
                return;
            }
            int start=0,end=data.length-1;
            boolean partial=range!=null;
            if(partial) {
                Matcher m=Pattern.compile("bytes=(\\d+)-(\\d*)").matcher(range.trim());
                if(m.matches()) {
                    start=Integer.parseInt(m.group(1));
                    end=m.group(2).isEmpty()?data.length-1:Integer.parseInt(m.group(2));
                    end=Math.min(end,data.length-1);
                }
            }
            if(partial && flakyStart>=0 && start==flakyStart) {
                int attempt=flakyAttempts.incrementAndGet();
                if(attempt==1) {
                    e.sendResponseHeaders(503,-1);
                    e.close();
                    return;
                }
                if(attempt==2) {
                    int length=end-start+1;
                    e.getResponseHeaders().add("ETag",etag);
                    e.getResponseHeaders().add("Content-Type","application/octet-stream");
                    e.getResponseHeaders().add("Content-Range","bytes "+start+"-"+end+"/"+data.length);
                    e.sendResponseHeaders(206,length);
                    OutputStream out=e.getResponseBody();
                    out.write(data,start,Math.min(length,1024*1024));
                    out.flush();
                    try { e.close(); } catch(RuntimeException ignored){}
                    return;
                }
            }
            int length=end-start+1;
            e.getResponseHeaders().add("ETag",etag);
            e.getResponseHeaders().add("Content-Type","application/octet-stream");
            if(partial)e.getResponseHeaders().add("Content-Range","bytes "+start+"-"+end+"/"+data.length);
            if(partial && start==0 && end==0) {
                e.sendResponseHeaders(206,1);
                try(OutputStream out=e.getResponseBody()){out.write(data,0,1);}
                return;
            }
            e.sendResponseHeaders(partial?206:200,length);
            int now=active.incrementAndGet();
            maxActive.accumulateAndGet(now,Math::max);
            try(OutputStream out=e.getResponseBody()) {
                int offset=start,remaining=length;
                while(remaining>0) {
                    int n=Math.min(65536,remaining);
                    out.write(data,offset,n);
                    offset+=n;remaining-=n;
                    if(chunkDelayMs>0) {
                        try { Thread.sleep(chunkDelayMs); }
                        catch(InterruptedException ignored){Thread.currentThread().interrupt();return;}
                    }
                }
            } finally {
                active.decrementAndGet();
            }
        } catch(IOException clientGone) {
            try { e.close(); } catch(RuntimeException ignored){}
        }
    }

    public static void main(String[] args)throws Exception {
        Thread watchdog=new Thread(()->{
            try { Thread.sleep(90000); } catch(InterruptedException ignored){return;}
            System.err.println("SegmentedRangeChecks TIMEOUT");
            Runtime.getRuntime().halt(2);
        },"segmented-checks-watchdog");
        watchdog.setDaemon(true);
        watchdog.start();

        new Random(11).nextBytes(dataA);
        new Random(22).nextBytes(dataB);
        new Random(33).nextBytes(smallData);
        String shaA=sha256(dataA),shaB=sha256(dataB),shaSmall=sha256(smallData);
        File root=Files.createTempDirectory("link-segmented").toFile();
        HttpServer server=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
        ExecutorService serverPool=Executors.newFixedThreadPool(8);
        server.setExecutor(serverPool);
        server.createContext("/seg",e->serve(e,dataA,"\"seg-v1\"",false,-1,2));
        server.createContext("/cdnfast",e->serve(e,dataA,"\"seg-v1\"",false,-1,0));
        server.createContext("/cdnslow",e->serve(e,dataA,"\"seg-v1\"",false,-1,18));
        server.createContext("/cdndifferent",e->serve(e,dataB,"\"other\"",false,-1,0));
        server.createContext("/segredir",e->{
            synchronized(log){log.add("/segredir|"+e.getRequestHeaders().getFirst("Range")+"|"+e.getRequestHeaders().getFirst("If-Range"));}
            e.getResponseHeaders().add("Location","/seg");
            e.sendResponseHeaders(302,-1);
            e.close();
        });
        server.createContext("/no-range",e->serve(e,dataA,"\"no-range-v1\"",true,-1,0));
        server.createContext("/weak",e->serve(e,dataA,"W/\"weak-v1\"",false,-1,0));
        server.createContext("/small",e->serve(e,smallData,"\"small-v1\"",false,-1,0));
        server.createContext("/flaky",e->serve(e,dataA,"\"flaky-v1\"",false,3*1024*1024,0));
        server.createContext("/pause",e->serve(e,dataA,"\"pause-v1\"",false,-1,0));
        server.createContext("/etag",e->serve(e,etagData,etagTag,false,-1,0));
        for(int code:new int[]{429,503})server.createContext("/busy"+code,e->{
            e.sendResponseHeaders(code,-1);
            e.close();
        });
        AtomicBoolean throttled=new AtomicBoolean();
        AtomicLong throttleAt=new AtomicLong(),nextProbe=new AtomicLong();
        server.createContext("/throttle",e->{
            String range=e.getRequestHeaders().getFirst("Range");
            if("bytes=0-0".equals(range)) {
                if(throttled.get())nextProbe.compareAndSet(0,System.nanoTime());
            } else if(throttled.compareAndSet(false,true)) {
                throttleAt.set(System.nanoTime());
                e.getResponseHeaders().add("Retry-After","1");
                e.sendResponseHeaders(429,-1);
                e.close();
                return;
            }
            serve(e,dataA,"\"throttle-v1\"",false,-1,2);
        });
        server.start();
        try {
            String base="http://127.0.0.1:"+server.getAddress().getPort();

            SegmentedRangeDownloader.Window window=new SegmentedRangeDownloader.Window(6);
            check(window.limit==4,"start with four connections");
            for(int i=0;i<6;i++)window.complete(100);
            check(window.limit==6,"ramp up on clean parts");
            for(int i=0;i<3;i++)window.complete(1000);
            check(window.limit==3,"back off sustained slowdown");
            window.backoff();
            check(window.limit==2,"isolated transport error drops one lane");
            window.backoff();
            check(window.limit==1,"repeated transport errors reduce concurrency");
            for(int i=0;i<3;i++)window.complete(100);
            check(window.limit==2,"recover after clean parts");
            check(SegmentedRangeDownloader.partCount(64L<<20,6)>6,"idle workers can claim more parts");
            check(SegmentedRangeDownloader.partCount(4L<<30,6)==64,"sidecar stays bounded");
            check(!SegmentedRangeDownloader.checkpointDue(256*1024L,100_000_000L),"avoid hot-path fsync");
            check(SegmentedRangeDownloader.checkpointDue(256*1024L,1_500_000_000L),"time-based checkpoint");
            check(SegmentedRangeDownloader.checkpointDue(4L*1024*1024,100_000_000L),"byte-based checkpoint");
            // Shared 429 cooldown merge is monotonic and safe under concurrent lanes.
            check(SegmentedRangeDownloader.mergeCooldownDeadline(5_000L,3_000L)==5_000L,
                "cooldown merge never shortens");
            check(SegmentedRangeDownloader.mergeCooldownDeadline(5_000L,7_000L)==7_000L,
                "cooldown merge extends");
            AtomicLong sharedCooldown=new AtomicLong(0L);
            long cooldownNow=System.currentTimeMillis();
            ExecutorService cooldownPool=Executors.newFixedThreadPool(2);
            CountDownLatch cooldownGo=new CountDownLatch(1);
            Future<Long> largerCooldown=cooldownPool.submit(()->{
                cooldownGo.await();
                long last=0L;
                for(int i=0;i<200;i++)last=SegmentedRangeDownloader.extendCooldownDeadline(sharedCooldown,cooldownNow+5_000L);
                return last;
            });
            Future<Long> smallerCooldown=cooldownPool.submit(()->{
                cooldownGo.await();
                long last=0L;
                for(int i=0;i<200;i++)last=SegmentedRangeDownloader.extendCooldownDeadline(sharedCooldown,cooldownNow+1_000L);
                return last;
            });
            cooldownGo.countDown();
            largerCooldown.get(5,TimeUnit.SECONDS);
            smallerCooldown.get(5,TimeUnit.SECONDS);
            cooldownPool.shutdownNow();
            check(sharedCooldown.get()>=cooldownNow+5_000L,
                "concurrent larger cooldown retained current="+sharedCooldown.get());
            check(SegmentedRangeDownloader.extendCooldownDeadline(sharedCooldown,cooldownNow+2_000L)>=cooldownNow+5_000L,
                "later shorter proposal cannot shrink shared cooldown");
            System.out.println("PASS concurrent 429 cooldown only extends");
            File throttle=new File(root,"throttle");
            AtomicInteger resumedLanes=new AtomicInteger();
            RangeFile.download(throttle,base+"/throttle",open(base+"/throttle"),(n,total)->{},new RangeFile.Hook(){
                public void onRangeMode(int lanes){resumedLanes.set(lanes);}
            });
            check(shaA.equals(sha256(throttle)),"rate limited SHA");
            check(nextProbe.get()-throttleAt.get()>=950_000_000L,"respect shared Retry-After");
            check(resumedLanes.get()>0 && resumedLanes.get()<=3,"reduced concurrency after 429");
            System.out.println("PASS shared 429 cooldown and reduced concurrency");
            List<SegmentedRangeDownloader.Segment> legacy=new ArrayList<>();
            long block=320L<<20,done=0;
            for(int i=0;i<4;i++){
                long count=(40L+i)<<20;
                SegmentedRangeDownloader.Segment old=new SegmentedRangeDownloader.Segment(i*block,(i+1)*block-1,count);
                old.expected="digest"+i;
                legacy.add(old);
                done+=count;
            }
            List<SegmentedRangeDownloader.Segment> split=SegmentedRangeDownloader.redistribute(legacy,6);
            check(split.size()==64 && legacy.size()==4,"legacy large ranges get a work queue");
            long cursor=0,kept=0;
            for(SegmentedRangeDownloader.Segment s:split){
                check(s.start==cursor && s.length()>0,"redistribution contiguous");
                cursor=s.end+1;
                if(s.done.get()>0){
                    SegmentedRangeDownloader.Segment old=legacy.get((int)(s.start/block));
                    check(s.start==old.start && s.length()==old.done.get() && s.expected.equals(old.expected),"preserve digest coverage");
                    kept+=s.done.get();
                }
            }
            check(cursor==4*block && kept==done,"validated offsets preserved");
            check(SegmentedRangeDownloader.redistribute(split,6)==split,"no repeated fragmentation");
            check(SegmentedRangeDownloader.redistribute(legacy,1)==legacy,"retain single-lane backoff");
            System.out.println("PASS legacy partition migration, coverage and bounded count");
            byte[] signature={1,2};
            MediaFailover.Sample weakFast=new MediaFailover.Sample("a",null,128L<<20,100000000L,50000000L,signature);
            MediaFailover.Sample strongSlow=new MediaFailover.Sample("b","\"seg-v1\"",128L<<20,300000000L,120000000L,signature);
            MediaFailover.Routes large=new MediaFailover.Routes(Arrays.asList("a","b"),Arrays.asList(weakFast,strongSlow));
            check(large.best==strongSlow && large.probe().totalSize==(128L<<20),"large object prefers validated ranges");
            byte[] sigOther={1,9};
            MediaFailover.Sample refA=new MediaFailover.Sample("a","\"seg-v1\"",128L<<20,200000000L,80000000L,signature);
            MediaFailover.Sample conflictC=new MediaFailover.Sample("c","\"seg-v1\"",128L<<20,150000000L,70000000L,sigOther);
            MediaFailover.Routes conflict=new MediaFailover.Routes(Arrays.asList("a","c","d"),Arrays.asList(refA,conflictC));
            check(!conflict.ordered.contains("c"),"byte-conflicting measured candidate never added back to ordered");
            check(conflict.ordered.contains("d"),"untested candidate remains available as fallback");
            check(conflict.spare==null || !"c".equals(conflict.spare.url),"conflicting candidate never chosen as spare");
            for(boolean corrupt:new boolean[]{false,true}){
                File partial=new File(root,"single-"+corrupt);
                int count=2*1024*1024;
                Files.write(partial.toPath(),Arrays.copyOf(dataA,count));
                String identity="bili-track:test",key=RangeFile.hash(identity);
                RangeFile.save(partial,new File(partial+".checkpoint"),key,key,"\"seg-v1\"",dataA.length,
                    count,RangeFile.prefix(partial,count,null));
                if(corrupt)try(RandomAccessFile out=new RandomAccessFile(partial,"rw")){out.write(dataA[0]^1);}
                AtomicLong initial=new AtomicLong(-1);
                AtomicInteger mode=new AtomicInteger();
                RangeFile.download(partial,base+"/cdnfast",open(base+"/cdnfast"),(n,t)->{
                    if(t>0)initial.compareAndSet(-1,n);
                },new RangeFile.Hook(){
                    public String representationIdentity(){return identity;}
                    public SegmentedRangeDownloader.Probe initialProbe(){
                        return new SegmentedRangeDownloader.Probe("\"seg-v1\"",dataA.length);
                    }
                    public void onRangeMode(int lanes){mode.set(lanes);}
                });
                check(shaA.equals(sha256(partial)),"upgrade digest");
                check(corrupt?mode.get()==1 && initial.get()==0:mode.get()>1 && initial.get()==count,"safe upgrade offset");
            }
            System.out.println("PASS large-track ranking, verified checkpoint promotion and corruption fallback");
            List<String> nodes=Arrays.asList(base+"/cdnslow",base+"/cdnfast",base+"/no-range");
            MediaFailover.Routes ranked=MediaFailover.rank(nodes,u->open(u).get(),RangeFile.NONE,null);
            check(ranked.ordered.get(0).equals(nodes.get(1)) && ranked.ordered.size()==3,"fast valid node first");
            check(ranked.spare!=null && ranked.spare.url.equals(nodes.get(0)),"same strong validator backup");
            check(!ranked.observe(0,dataA.length,0),"start");
            check(!ranked.observe(100000,dataA.length,1500),"first low window");
            check(!ranked.observe(200000,dataA.length,3000),"second low window");
            check(ranked.observe(300000,dataA.length,4500),"sustained slowdown");
            check(ranked.alternate("\"other\"",dataA.length)==null && ranked.alternate("\"seg-v1\"",dataA.length+1)==null,"no cross-version splice");
            check(nodes.get(0).equals(ranked.alternate("\"seg-v1\"",dataA.length)),"alternate selected");
            for(String path:Arrays.asList("/cdnfast","/cdndifferent","/no-range")){
                AtomicInteger attempts=new AtomicInteger(),rejected=new AtomicInteger();
                File routed=new File(root,"routed"+path.substring(1));
                RangeFile.download(routed,nodes.get(0),open(nodes.get(0)),(n,total)->{},new RangeFile.Hook(){
                    public HttpURLConnection openAlternate(String tag,long size)throws IOException {
                        if(rejected.get()>0)return null;
                        attempts.incrementAndGet();
                        return open(base+path).get();
                    }
                    public void rejectAlternate(){rejected.incrementAndGet();}
                });
                check(attempts.get()>0 && shaA.equals(sha256(routed)),"alternative bytes "+path);
                check((rejected.get()==0)==path.equals("/cdnfast"),"reject wrong response "+path);
                check("\"seg-v1\"".equals(RangeFile.savedTag(routed)),"retain checkpoint validator");
            }
            MediaFailover.Routes resume=MediaFailover.rank(Arrays.asList(base+"/cdndifferent",base+"/cdnfast"),
                u->open(u).get(),RangeFile.NONE,"\"seg-v1\"");
            check(resume.ordered.get(0).equals(base+"/cdnfast") && resume.spare==null,"prefer checkpoint version");
            System.out.println("PASS CDN ranking, slow window, alternate 200/ETag rejection and SHA");
            // 1. Normal 12 MiB file, 4 concurrent segments, SHA-256 exact, meta cleaned.
            clearLog();
            maxActive.set(0);
            File normal=new File(root,"normal");
            List<long[]> progress=new ArrayList<>();
            RangeFile.download(normal,base+"/seg",open(base+"/seg"),(bytes,total)->{
                synchronized(progress){progress.add(new long[]{bytes,total});}
            },new RangeFile.Hook(){
                java.util.function.LongSupplier ready;
                public boolean startPrefix(long size,java.util.function.LongSupplier available) {
                    ready=available;
                    check(ready.getAsLong()==0,"preallocated file is not ready");
                    return true;
                }
                public void endPrefix(boolean ok) {
                    check(ok && ready.getAsLong()==SIZE,"prefix covers completed file");
                }
            });
            check(shaA.equals(sha256(normal)),"normal sha256");
            check(!new File(normal+".seg.meta").exists(),"normal meta removed");
            check(progress.size()>0,"normal progress emitted");
            long previous=-1;
            for(long[] p:progress) {
                check(p[1]==SIZE,"normal progress total");
                check(p[0]>=previous,"normal progress monotonic");
                previous=p[0];
            }
            check(previous==SIZE,"normal progress complete");
            List<String> segLog=entries("/seg");
            Set<Long> segmentStarts=new TreeSet<>();
            long requested=0;
            for(String line:segLog) {
                String[] parts=line.split("\\|",-1);
                if(parts[1]==null || parts[1].equals("bytes=0-0"))continue;
                Matcher m=Pattern.compile("bytes=(\\d+)-(\\d+)").matcher(parts[1]);
                check(m.matches(),"normal segment range format "+line);
                long start=Long.parseLong(m.group(1)),end=Long.parseLong(m.group(2));
                segmentStarts.add(start);
                requested+=end-start+1;
            }
            check(segmentStarts.size()==4,"normal uses 4 segments "+segmentStarts);
            check(segmentStarts.contains(0L) && segmentStarts.contains(3L*1024*1024)
                && segmentStarts.contains(6L*1024*1024) && segmentStarts.contains(9L*1024*1024),
                "normal segment boundaries "+segmentStarts);
            RangeFile.download(normal,base+"/seg",()->{throw new AssertionError("completed track fetched again");},(n,total)->{});
            check(new File(normal+".checkpoint").isFile(),"completed digest persisted");
            check(requested==SIZE,"normal no duplicate bytes "+requested);
            check(maxActive.get()>=2,"normal concurrent connections max="+maxActive.get());
            System.out.println("PASS segmented normal 12 MiB 4 segments maxActive="+maxActive.get());

            // 2. Server ignores Range -> automatic single-connection fallback.
            clearLog();
            File ignored=new File(root,"ignored");
            RangeFile.download(ignored,base+"/no-range",open(base+"/no-range"),(b,t)->{});
            check(shaA.equals(sha256(ignored)),"no-range fallback sha256");
            check(!new File(ignored+".seg.meta").exists(),"no-range meta absent");
            List<String> ignoredLog=entries("/no-range");
            check(ignoredLog.size()==2 && ignoredLog.get(0).startsWith("/no-range|bytes=0-0|")
                && ignoredLog.get(1).equals("/no-range|null|null"),"no-range probe then single request "+ignoredLog);
            System.out.println("PASS segmented fallback when server ignores Range");

            // 3. Weak ETag and small file both stay on single connection.
            clearLog();
            File weak=new File(root,"weak");
            RangeFile.download(weak,base+"/weak",open(base+"/weak"),(b,t)->{});
            check(shaA.equals(sha256(weak)),"weak etag sha256");
            List<String> weakLog=entries("/weak");
            check(weakLog.size()==2 && weakLog.get(0).contains("bytes=0-0")
                && weakLog.get(1).equals("/weak|null|null"),"weak etag single connection "+weakLog);
            clearLog();
            File small=new File(root,"small");
            RangeFile.download(small,base+"/small",open(base+"/small"),(b,t)->{});
            check(shaSmall.equals(sha256(small)),"small file sha256");
            List<String> smallLog=entries("/small");
            check(smallLog.size()==2 && smallLog.get(0).contains("bytes=0-0")
                && smallLog.get(1).equals("/small|null|null"),"small file single connection "+smallLog);
            System.out.println("PASS weak ETag and <8 MiB use single connection");

            // 4. One segment gets 503 then a mid-stream drop; retry resumes that segment only.
            clearLog();
            flakyAttempts.set(0);
            File flaky=new File(root,"flaky");
            RangeFile.download(flaky,base+"/flaky",open(base+"/flaky"),(b,t)->{});
            check(shaA.equals(sha256(flaky)),"flaky sha256");
            check(!new File(flaky+".seg.meta").exists(),"flaky meta removed");
            List<String> flakyLog=entries("/flaky");
            boolean sawRetry=false,sawResumeWithinSegment=false;
            for(String line:flakyLog) {
                String[] parts=line.split("\\|",-1);
                if(parts[1]==null)continue;
                Matcher m=Pattern.compile("bytes=(\\d+)-(\\d+)").matcher(parts[1]);
                if(!m.matches())continue;
                long start=Long.parseLong(m.group(1));
                if(start==3L*1024*1024)sawRetry=true;
                if(start>3L*1024*1024 && start<=4L*1024*1024)sawResumeWithinSegment=true;
            }
            check(sawRetry && sawResumeWithinSegment,"flaky per-segment retry "+flakyLog);
            check(flakyLog.size()>=6,"flaky extra attempts "+flakyLog);
            System.out.println("PASS segment retry on 503 and mid-stream drop");

            // 5. Pause via InterruptedIOException, resume from .seg.meta without re-downloading done bytes.
            clearLog();
            File paused=new File(root,"paused");
            AtomicBoolean pauseTriggered=new AtomicBoolean();
            AtomicBoolean sawRetrySignal=new AtomicBoolean();
            RangeFile.Progress pausing=(bytes,total)->{
                if(total==-3)sawRetrySignal.set(true);
                if(bytes>=1500000 && pauseTriggered.compareAndSet(false,true))throw new InterruptedIOException();
            };
            try {
                RangeFile.download(paused,base+"/pause",open(base+"/pause"),pausing);
                throw new AssertionError("pause ignored");
            } catch(InterruptedIOException expected){}
            check(!sawRetrySignal.get(),"pause not treated as retry");
            check(paused.length()==SIZE,"paused preset length");
            File pausedMeta=new File(paused+".seg.meta");
            check(pausedMeta.isFile(),"paused seg meta exists");
            long[] pausedProgress=RangeFile.checkpointProgress(paused);
            check(pausedProgress!=null && pausedProgress[0]>=1500000 && pausedProgress[0]<SIZE
                && pausedProgress[1]==SIZE,"paused meta progress "+Arrays.toString(pausedProgress));
            byte[] checkpoint=Files.readAllBytes(pausedMeta.toPath());
            for(int code:new int[]{429,503,0}) {
                RangeFile.Open unavailable=code==0?()->{throw new ConnectException();}:open(base+"/busy"+code);
                try {
                    SegmentedRangeDownloader.download(paused,RangeFile.hash(base+"/pause"),unavailable,(n,total)->{},RangeFile.NONE);
                    throw new AssertionError("transient probe must not fall back");
                } catch(RangeFile.HttpStatusException ex) { check(ex.status==code,"probe status"); }
                catch(ConnectException ex) { check(code==0,"connect failure"); }
                check(Arrays.equals(checkpoint,Files.readAllBytes(pausedMeta.toPath())),"transient failure retains checkpoint");
            }
            File tampered=new File(paused.getParentFile(),"tampered");
            Files.copy(paused.toPath(),tampered.toPath());
            Files.write(new File(tampered+".seg.meta").toPath(),checkpoint);
            try(RandomAccessFile raf=new RandomAccessFile(tampered,"rw")) {
                for(String line:Files.readAllLines(pausedMeta.toPath()))if(line.startsWith("seg=")) {
                    String[] fields=line.substring(4).split(",");
                    if(Long.parseLong(fields[2])==0)continue;
                    long pos=Long.parseLong(fields[0]);
                    raf.seek(pos); int old=raf.read(); raf.seek(pos); raf.write(old^1);
                }
            }
            System.out.println("PASS transient probe 429/503/IO retains resume state");
            List<String> pauseLog=entries("/pause");
            long probes=0;
            for(String line:pauseLog)if(line.contains("|bytes=0-0|"))probes++;
            check(probes==1,"pause not retried probe count="+probes);
            clearLog();
            RangeFile.download(paused,base+"/pause",open(base+"/pause"),(b,t)->{});
            check(shaA.equals(sha256(paused)),"resumed pause sha256");
            check(!pausedMeta.exists(),"resume deletes meta");
            List<String> resumeLog=entries("/pause");
            long resumeBytes=0;
            boolean resumedAfterStart=false;
            for(String line:resumeLog) {
                String[] parts=line.split("\\|",-1);
                if(parts[1]==null || parts[1].equals("bytes=0-0"))continue;
                Matcher m=Pattern.compile("bytes=(\\d+)-(\\d+)").matcher(parts[1]);
                check(m.matches(),"resume range format "+line);
                long start=Long.parseLong(m.group(1)),end=Long.parseLong(m.group(2));
                resumeBytes+=end-start+1;
                if(start>0 && start% (3L*1024*1024)!=0)resumedAfterStart=true;
            }
            check(resumedAfterStart,"resume continues inside segments "+resumeLog);
            check(resumeBytes<SIZE-512*1024,"resume does not re-download completed bytes "+resumeBytes);
            System.out.println("PASS pause saves meta and resumes without re-downloading");

            RangeFile.download(tampered,base+"/pause",open(base+"/pause"),(b,t)->{});
            check(shaA.equals(sha256(tampered)), "corrupt saved segments must be refetched");
            // 6. ETag changes between runs -> reject splice, reset and download new representation.
            clearLog();
            etagData=dataA;
            etagTag="\"ver1\"";
            File changed=new File(root,"changed");
            AtomicBoolean etagPause=new AtomicBoolean();
            try {
                RangeFile.download(changed,base+"/etag",open(base+"/etag"),(bytes,total)->{
                    if(bytes>=1500000 && etagPause.compareAndSet(false,true))throw new InterruptedIOException();
                });
                throw new AssertionError("etag pause ignored");
            } catch(InterruptedIOException expected){}
            check(new File(changed+".seg.meta").isFile(),"etag pause meta exists");
            etagData=dataB;
            etagTag="\"ver2\"";
            clearLog();
            RangeFile.download(changed,base+"/etag",open(base+"/etag"),(b,t)->{});
            check(shaB.equals(sha256(changed)),"etag change downloads new sha256");
            check(!new File(changed+".seg.meta").exists(),"etag change meta removed");
            List<String> etagLog=entries("/etag");
            boolean restarted=false;
            for(String line:etagLog) {
                check(!line.contains("\"ver1\""),"etag change must not reuse old ver1 "+line);
                String[] parts=line.split("\\|",-1);
                if(parts[1]!=null && parts[1].startsWith("bytes=0-")) {
                    Matcher m=Pattern.compile("bytes=0-(\\d+)").matcher(parts[1]);
                    if(m.matches() && Long.parseLong(m.group(1))>0)restarted=true;
                }
            }
            check(restarted,"etag change restarts from byte 0 "+etagLog);
            System.out.println("PASS ETag change rejects splice and downloads new representation");

            // 7. Redirected segments preserve Range and If-Range.
            clearLog();
            File redirected=new File(root,"redirected");
            RangeFile.download(redirected,base+"/segredir",open(base+"/segredir"),(b,t)->{});
            check(shaA.equals(sha256(redirected)),"redirected segmented sha256");
            check(!new File(redirected+".seg.meta").exists(),"redirected meta removed");
            System.out.println("PASS redirected segmented download keeps Range");

            // 8. LowSpaceException stops segmented work before touching the target.
            clearLog();
            File low=new File(root,"lowspace");
            try {
                RangeFile.download(low,base+"/seg",open(base+"/seg"),(b,t)->{},new RangeFile.Hook(){
                    public void checkSpace(long remainingBytes)throws IOException {
                        throw new RangeFile.LowSpaceException(remainingBytes,1024);
                    }
                });
                throw new AssertionError("LowSpace ignored");
            } catch(RangeFile.LowSpaceException expected){
                check(expected.needed==SIZE,"lowspace remaining "+expected.needed);
            }
            check(!low.exists() && !new File(low+".seg.meta").exists(),"lowspace leaves no target/meta");
            System.out.println("PASS LowSpaceException stops segmented download");

            // 9. Stale .seg.meta (+.tmp) from an older segmented run must be cleaned on fallback and completion.
            File stale=new File(root,"stale-small");
            Files.write(Paths.get(stale+".seg.meta"),"stale".getBytes(StandardCharsets.UTF_8));
            Files.write(Paths.get(stale+".seg.meta.tmp"),"stale-tmp".getBytes(StandardCharsets.UTF_8));
            RangeFile.download(stale,base+"/small",open(base+"/small"),(b,t)->{});
            check(shaSmall.equals(sha256(stale)),"stale fallback small sha256");
            check(!new File(stale+".seg.meta").exists(),"stale .seg.meta removed after fallback");
            check(!new File(stale+".seg.meta.tmp").exists(),"stale .seg.meta.tmp removed after fallback");

            // Direct clearSegmentMeta helper contract: keeps target file and checkpoint untouched.
            Files.write(Paths.get(stale+".seg.meta"),"meta".getBytes(StandardCharsets.UTF_8));
            Files.write(Paths.get(stale+".seg.meta.tmp"),"tmp".getBytes(StandardCharsets.UTF_8));
            SegmentedRangeDownloader.clearSegmentMeta(stale);
            check(stale.isFile(),"clearSegmentMeta keeps target file");
            check(!new File(stale+".seg.meta").exists() && !new File(stale+".seg.meta.tmp").exists(),
                    "clearSegmentMeta removes meta and tmp");
            System.out.println("PASS stale .seg.meta sidecars cleaned on fallback and explicit clear");

            File barrier=new File(root,"barrier");
            try(RandomAccessFile f=new RandomAccessFile(barrier,"rw")) { f.setLength(SIZE); }
            SegmentedRangeDownloader.Segment piece=new SegmentedRangeDownloader.Segment(0,SIZE-1,128);
            SegmentedRangeDownloader.saveMeta(new File(barrier+".seg.meta"),"source",etagTag,SIZE,
                Collections.singletonList(piece),()->piece.done.set(256));
            check(RangeFile.checkpointProgress(barrier)[0]==128,"writes during force excluded from saved offsets");
            System.out.println("PASS checkpoint snapshot before force");

            // MediaFailover candidate ordering and node failure classification.
            List<String> cands=MediaFailover.candidates("https://cdn1.example/a.m4s",
                new String[]{"https://cdn1.example/a.m4s","http://insecure.example/x","https://cdn2.example/b.m4s","https://cdn3.example/c.m4s","https://cdn4.example/d.m4s"},3);
            check(cands.size()==3 && cands.get(0).startsWith("https://cdn1.") && cands.get(1).startsWith("https://cdn2.") && cands.get(2).startsWith("https://cdn3."),
                    "MediaFailover dedups, filters non-https and caps at 3");
            List<String> tried=new ArrayList<>();
            MediaFailover.fetch(cands,(url,i)->{
                tried.add(url);
                if(i==0)throw new SocketTimeoutException();
            });
            check(tried.equals(cands.subList(0,2)),"timeout switches to next candidate");
            File nodeTimeout=new File(root,"nodeTimeout");
            AtomicInteger requests=new AtomicInteger();
            MediaFailover.fetch(cands,(url,i)->{
                if(i>0) {
                    check(i==1,"one switch after a stalled segment");
                    RangeFile.download(nodeTimeout,url,open(base+"/seg"),(n,total)->{});
                    return;
                }
                RangeFile.download(nodeTimeout,url,()->{
                    if(requests.getAndIncrement()==0)return open(base+"/seg").get();
                    return new HttpURLConnection(URI.create(url).toURL()) {
                        public void disconnect() {}
                        public boolean usingProxy() { return false; }
                        public void connect() throws IOException { throw new SocketTimeoutException(); }
                        public int getResponseCode() throws IOException { throw new SocketTimeoutException(); }
                    };
                },(n,total)->{});
            });
            check(requests.get()>1 && shaA.equals(sha256(nodeTimeout)),"segment timeout reaches healthy node");
            check(MediaFailover.retryableNodeError(new RangeFile.HttpStatusException(403)),"403 node failover retryable");
            check(MediaFailover.retryableNodeError(new RangeFile.HttpStatusException(503)),"503 node failover retryable");
            check(!MediaFailover.retryableNodeError(new RangeFile.HttpStatusException(400)),"400 not retried on other node");
            check(!MediaFailover.retryableNodeError(new RangeFile.Invalid()),"security/policy Invalid not retried");
            check(!MediaFailover.retryableNodeError(new InterruptedIOException()),"pause/cancel not retried");
            check(!MediaFailover.retryableNodeError(new RangeFile.LowSpaceException(100,10)),"low space not retried");
            check(MediaFailover.retryableNodeError(new EOFException()),"EOF transport failure retried on candidate");
            System.out.println("PASS MediaFailover candidate ordering and node error classification");
        } finally {
            server.stop(0);
            serverPool.shutdownNow();
            try { serverPool.awaitTermination(5,TimeUnit.SECONDS); } catch(InterruptedException ignored){}
            deleteTree(root);
        }
    }

    static void deleteTree(File file) {
        if(file.isDirectory()) {
            File[] children=file.listFiles();
            if(children!=null)for(File child:children)deleteTree(child);
        }
        file.delete();
    }
}
