package app.link.mobile;

import java.io.*;
import java.net.*;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;

/**
 * Controlled multi-connection Range downloader. Pure JVM (no android.*) so it stays
 * testable with a loopback HTTP fixture. Any representation that cannot be split
 * safely falls back to RangeFile.transfer(...) by returning false.
 */
final class SegmentedRangeDownloader {
    static final int DEFAULT_SEGMENTS=4;
    static final long MIN_SEGMENT_BYTES=2L*1024*1024;
    static final long MIN_TOTAL_BYTES=8L*1024*1024;
    private static final long SAVE_INTERVAL=256L*1024;
    private static final int MAX_SEGMENT_RETRIES=3;
    private static final long RETRY_DELAY_MS=600L;
    private static final int BUFFER_SIZE=65536;
    private static final int MAX_META_BYTES=64*1024;

    private SegmentedRangeDownloader() {}

    private static final class Segment {
        final long start,end;
        final AtomicLong done;
        Segment(long start,long end,long done) {
            this.start=start;this.end=end;this.done=new AtomicLong(done);
        }
        long length() { return end-start+1; }
        long remaining() { return length()-done.get(); }
    }

    private static final class Meta {
        String sourceHash,etag;
        long totalSize;
        final List<Segment> segments=new ArrayList<>();
    }

    private static final class Probe {
        final String etag;
        final long totalSize;
        Probe(String etag,long totalSize) { this.etag=etag;this.totalSize=totalSize; }
    }

    static boolean download(File file,String sourceHash,RangeFile.Open open,RangeFile.Progress progress,RangeFile.Hook hook)throws IOException {
        return download(file,sourceHash,open,progress,hook,DEFAULT_SEGMENTS);
    }

    static boolean download(File file,String sourceHash,RangeFile.Open open,RangeFile.Progress progress,RangeFile.Hook hook,int maxSegments)throws IOException {
        if(file==null || open==null || hook==null)return false;
        File metaFile=new File(file+".seg.meta");
        File checkpoint=new File(file+".checkpoint");
        // Preserve legacy single-connection resume/complete state.
        if(checkpoint.exists()) {
            if(RangeFile.checkpointProgress(file)!=null) {
                if(metaFile.exists())metaFile.delete();
                return false;
            }
            clearSegmentMeta(file);
            if(!checkpoint.delete())return false;
        }
        if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
        Probe probe=probe(open,hook);
        if(probe==null) {
            // Falling back to single-stream: never leave stale segmented sidecars behind.
            clearSegmentMeta(file);
            return false;
        }

        Meta existing=readMeta(metaFile);
        boolean resume=existing!=null && existing.sourceHash.equals(sourceHash)
            && existing.etag.equals(probe.etag) && existing.totalSize==probe.totalSize
            && file.isFile() && file.length()==probe.totalSize;
        List<Segment> segments=resume?existing.segments:planSegments(probe.totalSize,maxSegments);
        long remaining=0;
        for(Segment s:segments)remaining+=s.remaining();
        if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
        hook.checkSpace(remaining);
        if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();

        RandomAccessFile raf=null;
        FileChannel channel=null;
        ExecutorService pool=null;
        Job job=null;
        try {
            raf=new RandomAccessFile(file,"rw");
            channel=raf.getChannel();
            if(!resume) {
                if(metaFile.exists() && !metaFile.delete())throw new IOException("Unable to reset segmented metadata");
                channel.truncate(0);
                raf.setLength(probe.totalSize);
            }
            long initialDone=0;
            for(Segment s:segments)initialDone+=s.done.get();
            job=new Job(metaFile,sourceHash,probe.etag,probe.totalSize,segments,channel,open,progress,hook,initialDone);
            final Job work=job;
            work.forceAndSaveMeta();
            work.report(true);
            if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
            pool=Executors.newFixedThreadPool(segments.size(),r->{
                Thread t=new Thread(r,"segmented-range");
                t.setDaemon(true);
                return t;
            });
            for(int i=0;i<segments.size();i++) {
                final int index=i;
                pool.execute(()->work.runSegment(index));
            }
            pool.shutdown();
            boolean cancelled=false;
            try {
                while(!pool.awaitTermination(100,TimeUnit.MILLISECONDS)) {
                    if(hook.cancelled() || Thread.currentThread().isInterrupted()) {
                        job.pause();
                        pool.shutdownNow();
                        cancelled=true;
                        break;
                    }
                }
            } catch(InterruptedException stop) {
                Thread.currentThread().interrupt();
                job.pause();
                pool.shutdownNow();
                cancelled=true;
            }
            if(cancelled || job.paused.get() || hook.cancelled() || Thread.currentThread().isInterrupted()) {
                job.pause();
                pool.shutdownNow();
                awaitQuietly(pool);
                try { job.forceAndSaveMeta(); } catch(IOException ignored){}
                throw new InterruptedIOException();
            }
            if(job.failure.get()!=null) {
                pool.shutdownNow();
                awaitQuietly(pool);
                Throwable failure=job.failure.get();
                try { job.forceAndSaveMeta(); }
                catch(IOException secondary) { failure.addSuppressed(secondary); }
                if(failure instanceof IOException)throw (IOException)failure;
                if(failure instanceof RuntimeException)throw (RuntimeException)failure;
                if(failure instanceof Error)throw (Error)failure;
                throw new IOException(failure);
            }
            if(job.fallback.get()) {
                pool.shutdownNow();
                awaitQuietly(pool);
                try { channel.truncate(0); } catch(IOException ignored){}
                deleteMeta(metaFile);
                return false;
            }
            pool.shutdownNow();
            awaitQuietly(pool);
            boolean complete=file.length()==probe.totalSize;
            for(Segment s:segments)if(s.done.get()!=s.length())complete=false;
            if(!complete) {
                job.forceAndSaveMeta();
                throw new IOException("Segmented download incomplete");
            }
            channel.force(true);
            job.report(true);
            deleteMeta(metaFile);
            return true;
        } finally {
            if(pool!=null)pool.shutdownNow();
            if(channel!=null)try { channel.close(); } catch(IOException ignored){}
            if(raf!=null)try { raf.close(); } catch(IOException ignored){}
            try { hook.track(null); } catch(RuntimeException ignored){}
        }
    }

    /** Fast read of persisted segmented progress for UI/checkpoint callers. */
    static long[] metaProgress(File file) {
        if(file==null || !file.isFile())return null;
        Meta meta=readMeta(new File(file+".seg.meta"));
        if(meta==null || file.length()!=meta.totalSize)return null;
        long done=0;
        for(Segment s:meta.segments)done+=s.done.get();
        if(done<=0 || done>meta.totalSize)return null;
        return new long[]{done,meta.totalSize};
    }

    /** Best-effort removal of .seg.meta and its temp file; never removes .checkpoint. */
    static void clearSegmentMeta(File file) {
        if(file==null)return;
        File meta=new File(file+".seg.meta");
        if(meta.exists())meta.delete();
        File temp=new File(meta+".tmp");
        if(temp.exists())temp.delete();
    }

    private static void deleteMeta(File meta)throws IOException {
        if(meta.exists() && !meta.delete())throw new IOException("Unable to delete segmented metadata");
        File temp=new File(meta+".tmp");
        if(temp.exists())temp.delete();
    }

    private static List<Segment> planSegments(long totalSize,int maxSegments) {
        int limit=maxSegments<1?1:maxSegments;
        long raw=totalSize/MIN_SEGMENT_BYTES;
        int count=(int)Math.min(limit,Math.max(1L,raw));
        long base=totalSize/count,remainder=totalSize%count;
        List<Segment> segments=new ArrayList<>(count);
        for(int i=0;i<count;i++) {
            long start=i*base+Math.min(i,remainder);
            long size=base+(i<remainder?1:0);
            segments.add(new Segment(start,start+size-1,0));
        }
        return segments;
    }

    private static Meta readMeta(File meta) {
        if(meta==null || !meta.isFile() || meta.length()<=0 || meta.length()>MAX_META_BYTES)return null;
        try {
            byte[] raw=Files.readAllBytes(meta.toPath());
            String text=new String(raw,StandardCharsets.UTF_8);
            String version=null,sourceHash=null,etag=null;
            long totalSize=-1;
            int count=-1;
            List<Segment> segments=new ArrayList<>();
            for(String line:text.split("\n")) {
                if(line.endsWith("\r"))line=line.substring(0,line.length()-1);
                if(line.isEmpty())continue;
                int eq=line.indexOf('=');
                if(eq<=0)return null;
                String key=line.substring(0,eq),value=line.substring(eq+1);
                switch(key) {
                    case "version": version=value; break;
                    case "sourceHash": sourceHash=value; break;
                    case "etag": etag=value; break;
                    case "totalSize": totalSize=Long.parseLong(value); break;
                    case "count": count=Integer.parseInt(value); break;
                    case "seg": {
                        String[] parts=value.split(",",-1);
                        if(parts.length!=3)return null;
                        long start=Long.parseLong(parts[0]),end=Long.parseLong(parts[1]),done=Long.parseLong(parts[2]);
                        if(start<0 || end<start || done<0 || done>end-start+1)return null;
                        segments.add(new Segment(start,end,done));
                        break;
                    }
                    default: return null;
                }
            }
            if(!"1".equals(version) || sourceHash==null || sourceHash.isEmpty() || !strongEtag(etag))return null;
            if(totalSize<MIN_TOTAL_BYTES || count!=segments.size() || count<1 || count>64)return null;
            long expected=0;
            for(Segment s:segments) {
                if(s.start!=expected)return null;
                expected=s.end+1;
            }
            if(expected!=totalSize)return null;
            Meta metaData=new Meta();
            metaData.sourceHash=sourceHash;
            metaData.etag=etag;
            metaData.totalSize=totalSize;
            metaData.segments.addAll(segments);
            return metaData;
        } catch(RuntimeException | IOException bad) {
            return null;
        }
    }

    private static void saveMeta(File meta,String sourceHash,String etag,long totalSize,List<Segment> segments)throws IOException {
        StringBuilder text=new StringBuilder();
        text.append("version=1\n");
        text.append("sourceHash=").append(sourceHash).append('\n');
        text.append("etag=").append(etag).append('\n');
        text.append("totalSize=").append(totalSize).append('\n');
        text.append("count=").append(segments.size()).append('\n');
        for(Segment s:segments) {
            text.append("seg=").append(s.start).append(',').append(s.end).append(',').append(s.done.get()).append('\n');
        }
        File temp=new File(meta+".tmp");
        try(FileOutputStream out=new FileOutputStream(temp)) {
            out.write(text.toString().getBytes(StandardCharsets.UTF_8));
            out.getFD().sync();
        }
        try {
            Files.move(temp.toPath(),meta.toPath(),StandardCopyOption.REPLACE_EXISTING,StandardCopyOption.ATOMIC_MOVE);
        } catch(AtomicMoveNotSupportedException fallback) {
            Files.move(temp.toPath(),meta.toPath(),StandardCopyOption.REPLACE_EXISTING);
        }
    }

    private static boolean strongEtag(String etag) {
        if(etag==null || etag.isEmpty() || etag.length()>512)return false;
        if(etag.startsWith("W/") || etag.startsWith("w/"))return false;
        for(int i=0;i<etag.length();i++) {
            char c=etag.charAt(i);
            if(c<=0x20 || c==0x7f)return false;
        }
        return true;
    }

    private static long parseProbeRange(String value) {
        if(value==null)return -1;
        String v=value.trim();
        if(v.length()<10 || !v.regionMatches(true,0,"bytes ",0,6))return -1;
        int dash=v.indexOf('-',6);
        if(dash<0)return -1;
        int slash=v.indexOf('/',dash+1);
        if(slash<0)return -1;
        String first=v.substring(6,dash).trim(),last=v.substring(dash+1,slash).trim(),total=v.substring(slash+1).trim();
        if(!first.equals("0") || !last.equals("0"))return -1;
        try {
            long parsed=Long.parseLong(total);
            return parsed>0?parsed:-1;
        } catch(NumberFormatException bad) {
            return -1;
        }
    }

    private static boolean matchesContentRange(String value,long start,long end,long total) {
        if(value==null)return false;
        return value.trim().equalsIgnoreCase("bytes "+start+"-"+end+"/"+total);
    }

    private static boolean safeMediaHeaders(HttpURLConnection c) {
        String encoding=c.getContentEncoding();
        String type=String.valueOf(c.getContentType()).toLowerCase(Locale.ROOT);
        return (encoding==null || "identity".equalsIgnoreCase(encoding))
            && !type.contains("html") && !type.contains("json");
    }

    private static Probe probe(RangeFile.Open open,RangeFile.Hook hook)throws IOException {
        HttpURLConnection c=null;
        try {
            if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
            c=open.get();
            if(c==null)return null;
            int status=0;
            for(int hop=0;hop<6;hop++) {
                if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
                c.setInstanceFollowRedirects(false);
                hook.track(c);
                c.setRequestProperty("Accept-Encoding","identity");
                c.setRequestProperty("Range","bytes=0-0");
                status=c.getResponseCode();
                if(status>=300 && status<=399 && status!=304) {
                    String location=c.getHeaderField("Location");
                    if(location==null || location.isEmpty())throw new RangeFile.HttpStatusException(status);
                    URI base,next;
                    try {
                        base=c.getURL().toURI();
                        next=base.resolve(location);
                    } catch(URISyntaxException | IllegalArgumentException bad) {
                        throw new RangeFile.Invalid();
                    }
                    String nextScheme=next.getScheme();
                    if(nextScheme==null || next.getHost()==null || next.getRawUserInfo()!=null)throw new RangeFile.Invalid();
                    if("https".equalsIgnoreCase(base.getScheme()) && !"https".equalsIgnoreCase(nextScheme))throw new RangeFile.Invalid();
                    if(!"https".equalsIgnoreCase(nextScheme) && !"http".equalsIgnoreCase(nextScheme))throw new RangeFile.Invalid();
                    HttpURLConnection redirected=hook.openRedirect(next);
                    if(redirected==null)redirected=(HttpURLConnection)next.toURL().openConnection();
                    hook.track(null);
                    c.disconnect();
                    c=redirected;
                    continue;
                }
                break;
            }
            if(status>=300 && status<=399)return null;
            if(status==408 || status==429 || (status>=500 && status<=599))return null;
            if(status==416)return null;
            if(status!=206) {
                if(status>=400)throw new RangeFile.HttpStatusException(status);
                return null;
            }
            if(!safeMediaHeaders(c))return null;
            long total=parseProbeRange(c.getHeaderField("Content-Range"));
            String etag=c.getHeaderField("ETag");
            long length=c.getContentLengthLong();
            if(total<MIN_TOTAL_BYTES || !strongEtag(etag))return null;
            if(length>=0 && length!=1)return null;
            return new Probe(etag,total);
        } catch(RangeFile.Invalid e) {
            throw e;
        } catch(InterruptedIOException stop) {
            throw stop;
        } catch(IOException e) {
            if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
            if(RangeFile.isLowSpace(e))throw e;
            return null;
        } finally {
            if(c!=null) {
                try { hook.track(null); } catch(RuntimeException ignored){}
                try { c.disconnect(); } catch(RuntimeException ignored){}
            }
        }
    }

    private static void awaitQuietly(ExecutorService pool) {
        try {
            pool.awaitTermination(5,TimeUnit.SECONDS);
        } catch(InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    private static final class Job {
        final File metaFile;
        final String sourceHash,etag;
        final long totalSize;
        final List<Segment> segments;
        final FileChannel channel;
        final RangeFile.Open open;
        final RangeFile.Progress progress;
        final RangeFile.Hook hook;
        final AtomicBoolean stop=new AtomicBoolean();
        final AtomicBoolean paused=new AtomicBoolean();
        final AtomicBoolean fallback=new AtomicBoolean();
        final AtomicReference<Throwable> failure=new AtomicReference<>();
        final AtomicLong totalDone=new AtomicLong();
        final Object progressLock=new Object();
        final Object metaLock=new Object();
        final Set<HttpURLConnection> active=Collections.synchronizedSet(new HashSet<>());
        long reported=-1;
        long lastSavedTotal;

        Job(File metaFile,String sourceHash,String etag,long totalSize,List<Segment> segments,
            FileChannel channel,RangeFile.Open open,RangeFile.Progress progress,RangeFile.Hook hook,long initialDone) {
            this.metaFile=metaFile;
            this.sourceHash=sourceHash;
            this.etag=etag;
            this.totalSize=totalSize;
            this.segments=segments;
            this.channel=channel;
            this.open=open;
            this.progress=progress;
            this.hook=hook;
            this.totalDone.set(initialDone);
            this.lastSavedTotal=initialDone;
        }

        void report(boolean force)throws InterruptedIOException {
            if(progress==null)return;
            long done=totalDone.get();
            synchronized(progressLock) {
                if(done<reported)done=reported;
                if(!force && done==reported)return;
                progress.update(done,totalSize);
                reported=done;
            }
        }

        void forceAndSaveMeta()throws IOException {
            synchronized(metaLock) {
                channel.force(false);
                saveMeta(metaFile,sourceHash,etag,totalSize,segments);
                lastSavedTotal=totalDone.get();
            }
        }

        void maybeSaveMeta() {
            long done=totalDone.get();
            if(done-lastSavedTotal<SAVE_INTERVAL)return;
            synchronized(metaLock) {
                done=totalDone.get();
                if(done-lastSavedTotal<SAVE_INTERVAL)return;
                try {
                    channel.force(false);
                    saveMeta(metaFile,sourceHash,etag,totalSize,segments);
                    lastSavedTotal=done;
                } catch(IOException e) {
                    fail(e);
                }
            }
        }

        void halt() {
            stop.set(true);
            List<HttpURLConnection> copy;
            synchronized(active) {
                copy=new ArrayList<>(active);
                active.clear();
            }
            for(HttpURLConnection c:copy) {
                try { c.disconnect(); } catch(RuntimeException ignored){}
            }
        }

        void pause() {
            paused.set(true);
            halt();
        }

        void signalFallback() {
            fallback.set(true);
            halt();
        }

        void fail(Throwable error) {
            failure.compareAndSet(null,error);
            halt();
        }

        void register(HttpURLConnection c) {
            active.add(c);
            hook.track(c);
        }

        void unregister(HttpURLConnection c) {
            active.remove(c);
        }

        HttpURLConnection openRange(long from,long to)throws IOException {
            HttpURLConnection c=open.get();
            if(c==null)throw new IOException("No connection available");
            int status=0;
            for(int hop=0;hop<6;hop++) {
                if(stop.get())return null;
                if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
                c.setInstanceFollowRedirects(false);
                register(c);
                c.setRequestProperty("Accept-Encoding","identity");
                c.setRequestProperty("Range","bytes="+from+"-"+to);
                c.setRequestProperty("If-Range",etag);
                status=c.getResponseCode();
                if(status>=300 && status<=399 && status!=304) {
                    String location=c.getHeaderField("Location");
                    if(location==null || location.isEmpty())throw new RangeFile.HttpStatusException(status);
                    URI base,next;
                    try {
                        base=c.getURL().toURI();
                        next=base.resolve(location);
                    } catch(URISyntaxException | IllegalArgumentException bad) {
                        throw new RangeFile.Invalid();
                    }
                    String nextScheme=next.getScheme();
                    if(nextScheme==null || next.getHost()==null || next.getRawUserInfo()!=null)throw new RangeFile.Invalid();
                    if("https".equalsIgnoreCase(base.getScheme()) && !"https".equalsIgnoreCase(nextScheme))throw new RangeFile.Invalid();
                    if(!"https".equalsIgnoreCase(nextScheme) && !"http".equalsIgnoreCase(nextScheme))throw new RangeFile.Invalid();
                    HttpURLConnection redirected=hook.openRedirect(next);
                    if(redirected==null)redirected=(HttpURLConnection)next.toURL().openConnection();
                    unregister(c);
                    try { c.disconnect(); } catch(RuntimeException ignored){}
                    c=redirected;
                    continue;
                }
                break;
            }
            if(status>=300 && status<=399) {
                unregister(c);try { c.disconnect(); } catch(RuntimeException ignored){}
                signalFallback();
                return null;
            }
            if(status==200) {
                unregister(c);try { c.disconnect(); } catch(RuntimeException ignored){}
                signalFallback();
                return null;
            }
            if(status==408 || status==429 || (status>=500 && status<=599)) {
                unregister(c);try { c.disconnect(); } catch(RuntimeException ignored){}
                throw new RangeFile.HttpStatusException(status);
            }
            if(status==416) {
                unregister(c);try { c.disconnect(); } catch(RuntimeException ignored){}
                signalFallback();
                return null;
            }
            if(status!=206) {
                unregister(c);try { c.disconnect(); } catch(RuntimeException ignored){}
                throw new RangeFile.HttpStatusException(status);
            }
            long expected=to-from+1;
            String responseEtag=c.getHeaderField("ETag");
            long length=c.getContentLengthLong();
            boolean valid=safeMediaHeaders(c)
                && responseEtag!=null && responseEtag.equals(etag)
                && matchesContentRange(c.getHeaderField("Content-Range"),from,to,totalSize)
                && (length<0 || length==expected);
            if(!valid) {
                unregister(c);try { c.disconnect(); } catch(RuntimeException ignored){}
                signalFallback();
                return null;
            }
            return c;
        }

        boolean sleepRetry(int attempt) {
            long deadline=System.nanoTime()+RETRY_DELAY_MS*attempt*1_000_000L;
            while(!stop.get()) {
                if(hook.cancelled() || Thread.currentThread().isInterrupted())return false;
                long left=(deadline-System.nanoTime())/1_000_000L;
                if(left<=0)return true;
                try { Thread.sleep(Math.min(50L,left)); }
                catch(InterruptedException e) {
                    Thread.currentThread().interrupt();
                    return false;
                }
            }
            return false;
        }

        void runSegment(int index) {
            Segment segment=segments.get(index);
            int retries=0;
            while(!stop.get()) {
                if(hook.cancelled() || Thread.currentThread().isInterrupted()) {
                    pause();
                    return;
                }
                if(segment.done.get()>=segment.length())return;
                HttpURLConnection c=null;
                try {
                    long from=segment.start+segment.done.get();
                    long to=segment.end;
                    c=openRange(from,to);
                    if(c==null)return;
                    try(InputStream in=c.getInputStream()) {
                        byte[] buffer=new byte[BUFFER_SIZE];
                        long pos=from;
                        long done=segment.done.get();
                        while(pos<=to) {
                            if(stop.get())return;
                            if(hook.cancelled() || Thread.currentThread().isInterrupted()) {
                                pause();
                                return;
                            }
                            int want=(int)Math.min(buffer.length,to-pos+1);
                            int n=in.read(buffer,0,want);
                            if(n<0)throw new EOFException();
                            if(n==0)continue;
                            if(stop.get())return;
                            ByteBuffer chunk=ByteBuffer.wrap(buffer,0,n);
                            long writePos=pos;
                            while(chunk.hasRemaining()) {
                                int written=channel.write(chunk,writePos);
                                if(written<=0)throw new IOException("Unable to write segment");
                                writePos+=written;
                            }
                            pos+=n;
                            done+=n;
                            segment.done.set(done);
                            totalDone.addAndGet(n);
                            try {
                                report(false);
                            } catch(InterruptedIOException pauseSignal) {
                                pause();
                                return;
                            }
                            maybeSaveMeta();
                            if(stop.get())return;
                        }
                        return;
                    }
                } catch(RangeFile.Invalid e) {
                    if(stop.get())return;
                    if(e instanceof RangeFile.HttpStatusException && ((RangeFile.HttpStatusException)e).retryable()) {
                        if(++retries>MAX_SEGMENT_RETRIES) {
                            fail(e);
                            return;
                        }
                        if(!sleepRetry(retries))return;
                    } else {
                        fail(e);
                        return;
                    }
                } catch(InterruptedIOException pauseSignal) {
                    if(stop.get())return;
                    pause();
                    return;
                } catch(IOException e) {
                    if(stop.get())return;
                    if(RangeFile.isLowSpace(e)) {
                        fail(e);
                        return;
                    }
                    if(hook.cancelled() || Thread.currentThread().isInterrupted()) {
                        pause();
                        return;
                    }
                    if(++retries>MAX_SEGMENT_RETRIES) {
                        fail(e);
                        return;
                    }
                    if(!sleepRetry(retries))return;
                } catch(Throwable error) {
                    if(!stop.get())fail(error);
                    return;
                } finally {
                    if(c!=null) {
                        unregister(c);
                        try { c.disconnect(); } catch(RuntimeException ignored){}
                    }
                }
            }
        }
    }
}
