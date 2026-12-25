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
        server.start();
        try {
            String base="http://127.0.0.1:"+server.getAddress().getPort();

            // 1. Normal 12 MiB file, 4 concurrent segments, SHA-256 exact, meta cleaned.
            clearLog();
            maxActive.set(0);
            File normal=new File(root,"normal");
            List<long[]> progress=new ArrayList<>();
            RangeFile.download(normal,base+"/seg",open(base+"/seg"),(bytes,total)->{
                synchronized(progress){progress.add(new long[]{bytes,total});}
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

            // MediaFailover candidate ordering and node failure classification.
            List<String> cands=MediaFailover.candidates("https://cdn1.example/a.m4s",
                new String[]{"https://cdn1.example/a.m4s","http://insecure.example/x","https://cdn2.example/b.m4s","https://cdn3.example/c.m4s","https://cdn4.example/d.m4s"},3);
            check(cands.size()==3 && cands.get(0).startsWith("https://cdn1.") && cands.get(1).startsWith("https://cdn2.") && cands.get(2).startsWith("https://cdn3."),
                    "MediaFailover dedups, filters non-https and caps at 3");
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
