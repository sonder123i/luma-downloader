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
    static final int DEFAULT_SEGMENTS=6;
    static final int INITIAL_LANES=4;

    // Keep old sidecars readable. A part owns a disjoint byte range and its own
    // digest. The number of parts is independent of the number of live sockets.
    static int partCount(long size,int ceiling) {
        if(size<64L*1024*1024 || ceiling<2)return Math.min(INITIAL_LANES,Math.max(1,ceiling));
        return (int)Math.min(64,Math.max(15,size/(12L*1024*1024)));
    }

    static final class Window {
        final int ceiling;
        int limit,clean,slow,errors;
        double average;
        Window(int ceiling) {
            this.ceiling=ceiling;
            limit=Math.min(INITIAL_LANES,ceiling);
        }
        void backoff() {
            limit=Math.max(1,++errors==1 ? limit-1 : limit/2);
            clean=slow=0;
            average=0;
        }
        void complete(double nanosPerByte) {
            slow=average>0 && nanosPerByte>2.2*average ? slow+1 : 0;
            if(slow>=3) {
                limit=Math.min(limit,Math.max(2,limit/2));
                average=0;
                slow=clean=0;
                return;
            }
            average=average==0 ? nanosPerByte : .85*average+.15*nanosPerByte;
            if(slow>0)clean=0;
            else if(++clean>=3){limit=Math.min(ceiling,limit+1);clean=errors=0;}
        }
    }
    static final long MIN_SEGMENT_BYTES=2L*1024*1024;
    static final long MIN_TOTAL_BYTES=8L*1024*1024;
    // Periodic persistence is bounded by either bytes or elapsed time. Pause,
    // failure and completion always go through forceAndSaveMeta independently.
    static boolean checkpointDue(long delta, long elapsedNanos) {
        return delta >= 4L*1024*1024 || (delta >= 256L*1024 && elapsedNanos >= 1_500_000_000L);
    }
    private static final int MAX_SEGMENT_RETRIES=3;
    private static final long RETRY_DELAY_MS=600L;
    private static final int BUFFER_SIZE=65536;
    private static final int MAX_META_BYTES=64*1024;

    /** Shared 429 cooldown windows only extend: a later shorter Retry-After never shrinks them. */
    static long mergeCooldownDeadline(long currentDeadlineMs,long proposedDeadlineMs) {
        return Math.max(currentDeadlineMs,proposedDeadlineMs);
    }
    static long extendCooldownDeadline(AtomicLong deadline,long proposedDeadlineMs) {
        return deadline.accumulateAndGet(proposedDeadlineMs,Math::max);
    }

    private SegmentedRangeDownloader() {}

    static long contiguous(List<Segment> parts) {
        long pos=0;
        for(Segment s:parts) {
            if(s.start!=pos)break;
            pos+=s.done.get();
            if(pos!=s.end+1)break;
        }
        return pos;
    }

    // Hash the same bytes as RangeFile.prefix, on the coordinator (never on a socket
    // worker). Only extend over immutable completed writes. Discard on every retry.
    private static final class PrefixHash {
        final java.security.MessageDigest digest=RangeFile.digest();
        final ByteBuffer buffer=ByteBuffer.allocate(256*1024);
        long pos;
        void advance(FileChannel channel,long end,RangeFile.Hook hook)throws IOException {
            while(pos<end) {
                if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
                buffer.clear();
                buffer.limit((int)Math.min(buffer.capacity(),end-pos));
                int n=channel.read(buffer,pos);
                if(n<=0)throw new EOFException();
                digest.update(buffer.array(),0,n);
                pos+=n;
            }
        }
    }

    static final class Segment {
        final long start,end;
        final AtomicLong done;
        final java.security.MessageDigest digest=RangeFile.digest();
        String expected="";
        synchronized String checksum() {
            try {
                java.security.MessageDigest copy=(java.security.MessageDigest)digest.clone();
                return Base64.getEncoder().encodeToString(copy.digest());
            } catch(CloneNotSupportedException unavailable) {
                return ""; // a provider without snapshot support must not trust unchecked bytes
            }
        }
        void validate(RandomAccessFile input,RangeFile.Hook hook)throws IOException {
            long remaining=done.get();
            if(remaining==0)return;
            input.seek(start);
            byte[] buf=new byte[65536];
            while(remaining>0 && !expected.isEmpty()) {
                if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
                int n=input.read(buf,0,(int)Math.min(buf.length,remaining));
                if(n<=0)throw new EOFException();
                digest.update(buf,0,n);
                remaining-=n;
            }
            if(expected.isEmpty() || !expected.equals(checksum())) {
                digest.reset();
                done.set(0);
            }
        }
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

    static final class Probe {
        final String etag;
        final long totalSize;
        Probe(String etag,long totalSize) { this.etag=etag;this.totalSize=totalSize; }
    }

    static boolean download(File file,String sourceHash,RangeFile.Open open,RangeFile.Progress progress,RangeFile.Hook hook)throws IOException {
        return download(file,sourceHash,open,progress,hook,DEFAULT_SEGMENTS);
    }

    // Old versions started one huge range per connection. Without a queue
    // of unclaimed parts, neither idle workers nor a new CDN can take over.
    // Keep each prefix's exact digest coverage. Validation still runs below,
    // before the old sidecar is replaced or any workers start.
    static List<Segment> redistribute(List<Segment> old,int limit){
        long remaining=0;
        int prefixes=0;
        for(Segment s:old){
            remaining+=s.remaining();
            if(s.done.get()>0 && s.remaining()>0)prefixes++;
        }
        int target=partCount(remaining,limit);
        if(limit<2 || remaining<64L*1024*1024 || old.size()>=target || old.size()+prefixes>=64)return old;
        List<Segment> parts=new ArrayList<>();
        for(Segment s:old){
            long count=s.done.get();
            if(count==0 || s.remaining()==0){parts.add(s);continue;}
            Segment prefix=new Segment(s.start,s.start+count-1,count);
            prefix.expected=s.expected;
            parts.add(prefix);
            parts.add(new Segment(s.start+count,s.end,0));
        }
        int budget=Math.min(64,target+prefixes);
        while(parts.size()<budget){
            int largest=-1;
            long length=2*MIN_SEGMENT_BYTES-1;
            for(int i=0;i<parts.size();i++){
                Segment s=parts.get(i);
                if(s.done.get()==0 && s.length()>length){largest=i;length=s.length();}
            }
            if(largest<0)break;
            Segment s=parts.get(largest);
            long mid=s.start+length/2;
            parts.set(largest,new Segment(s.start,mid-1,0));
            parts.add(largest+1,new Segment(mid,s.end,0));
        }
        return parts;
    }

    // Convert a verified, contiguous single-stream prefix into a finished part.
    // The original checkpoint stays authoritative until the new sidecar is durable.
    private static List<Segment> promote(File file,File checkpoint,String sourceHash,Probe hint,
                                         RangeFile.Hook hook,int limit)throws IOException {
        if(hint==null || limit<2 || checkpoint.length()>=4096 || !file.isFile()
                || !sourceHash.equals(RangeFile.hash(hook.representationIdentity())))return null;
        Segment prefix;
        try(DataInputStream in=new DataInputStream(new FileInputStream(checkpoint))){
            if(!sourceHash.equals(in.readUTF()))return null;
            in.readUTF();
            if(!hint.etag.equals(in.readUTF()) || hint.totalSize!=in.readLong())return null;
            long count=in.readLong();
            if(count<=0 || count>file.length() || file.length()>hint.totalSize || hint.totalSize-count<MIN_TOTAL_BYTES)return null;
            prefix=new Segment(0,count-1,count);
            prefix.expected=in.readUTF();
        }catch(EOFException | UTFDataFormatException malformed){return null;}
        try(RandomAccessFile input=new RandomAccessFile(file,"r")){
            prefix.validate(input,hook);
        }
        if(prefix.done.get()!=prefix.length())return null;
        long start=prefix.length(),remaining=hint.totalSize-start;
        List<Segment> parts=new ArrayList<>();
        parts.add(prefix);
        for(Segment part:planSegments(remaining,Math.min(63,partCount(remaining,limit))))
            parts.add(new Segment(start+part.start,start+part.end,0));
        return parts;
    }

    static boolean download(File file,String sourceHash,RangeFile.Open open,RangeFile.Progress progress,RangeFile.Hook hook,int maxSegments)throws IOException {
        if(file==null || open==null || hook==null)return false;
        File metaFile=new File(file+".seg.meta");
        File checkpoint=new File(file+".checkpoint");
        Probe hint=hook.initialProbe();
        List<Segment> upgraded=null;
        // Completed and unmatched legacy files stay on the single-stream path.
        if(checkpoint.exists()) {
            if(RangeFile.checkpointProgress(file)!=null) {
                upgraded=promote(file,checkpoint,sourceHash,hint,hook,maxSegments);
                if(upgraded==null)return false;
            } else {
                clearSegmentMeta(file);
                if(!checkpoint.delete())return false;
            }
        }
        if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
        Probe probe=hint!=null?hint:probe(open,hook);
        if(probe==null) {
            // Falling back to single-stream: never leave stale segmented sidecars behind.
            clearSegmentMeta(file);
            return false;
        }

        Meta existing=upgraded==null?readMeta(metaFile):null;
        boolean resume=existing!=null && existing.sourceHash.equals(sourceHash)
            && existing.etag.equals(probe.etag) && existing.totalSize==probe.totalSize
            && file.isFile() && file.length()==probe.totalSize;
        List<Segment> segments=upgraded!=null?upgraded:resume?redistribute(existing.segments,maxSegments):planSegments(probe.totalSize,partCount(probe.totalSize,maxSegments));
        if(resume)try(RandomAccessFile input=new RandomAccessFile(file,"r")) {
            for(Segment segment:segments)segment.validate(input,hook);
        }
        long remaining=0;
        for(Segment s:segments)remaining+=s.remaining();
        if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
        hook.checkSpace(remaining);
        if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();

        RandomAccessFile raf=null;
        FileChannel channel=null;
        ExecutorService pool=null;
        Job job=null;
        boolean streaming=false,success=false;
        PrefixHash rolling=null;
        try {
            raf=new RandomAccessFile(file,"rw");
            channel=raf.getChannel();
            if(!resume) {
                if(metaFile.exists() && !metaFile.delete())throw new IOException("Unable to reset segmented metadata");
                if(upgraded==null)channel.truncate(0);
                raf.setLength(probe.totalSize);
            }
            long initialDone=0;
            for(Segment s:segments)initialDone+=s.done.get();
            job=new Job(metaFile,sourceHash,probe.etag,probe.totalSize,segments,channel,open,progress,hook,initialDone);
            int lanes=0;
            for(Segment segment:segments)if(segment.remaining()>0)lanes++;
            int workers=Math.max(1,Math.min(lanes,Math.min(DEFAULT_SEGMENTS,maxSegments)));
            job.window=new Window(workers);
            hook.onRangeMode(job.window.limit);
            final Job work=job;
            work.forceAndSaveMeta();
            if(upgraded!=null && !checkpoint.delete())throw new IOException("Cannot retire single-stream checkpoint");
            work.report(true);
            if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
            streaming=hook.startPrefix(probe.totalSize,()->contiguous(segments));
            if(streaming)rolling=new PrefixHash();
            pool=Executors.newFixedThreadPool(workers,r->{
                Thread t=new Thread(r,"segmented-range");
                t.setDaemon(true);
                return t;
            });
            for(int i=0;i<workers;i++)pool.execute(work::runWorker);
            pool.shutdown();
            boolean cancelled=false;
            try {
                while(!pool.awaitTermination(100,TimeUnit.MILLISECONDS)) {
                    if(rolling!=null && !job.stop.get()) {
                        try {
                            rolling.advance(channel,Math.min(contiguous(segments),rolling.pos+(6L<<20)),hook);
                        } catch(IOException unavailable) {
                            rolling=null; // normal full prefix scan below
                        }
                    }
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
                if(failure instanceof RangeFile.HttpStatusException && ((RangeFile.HttpStatusException)failure).status==429)
                    failure=job.mergedRateLimit((RangeFile.HttpStatusException)failure);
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
            job.forceAndSaveMeta();
            java.security.MessageDigest digest;
            if(rolling!=null) {
                rolling.advance(channel,probe.totalSize,hook);
                digest=rolling.digest;
            } else {
                digest=RangeFile.prefix(file,probe.totalSize,(n,total)->{
                    if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
                });
            }
            RangeFile.save(file,checkpoint,sourceHash,sourceHash,probe.etag,probe.totalSize,probe.totalSize,digest);
            job.report(true);
            deleteMeta(metaFile);
            success=true;
            return true;
        } finally {
            if(streaming)hook.endPrefix(success);
            if(pool!=null)pool.shutdownNow();
            if(channel!=null)try { channel.close(); } catch(IOException ignored){}
            if(raf!=null)try { raf.close(); } catch(IOException ignored){}
        }
    }

    /** Fast read of persisted segmented progress for UI/checkpoint callers. */
    static int savedParts(File file) {
        Meta meta=readMeta(new File(file+".seg.meta"));
        return meta==null?0:meta.segments.size();
    }

    static String savedTag(File file) {
        Meta meta=readMeta(new File(file+".seg.meta"));
        return meta!=null && file.length()==meta.totalSize ? meta.etag : null;
    }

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
                        if(parts.length!=3 && parts.length!=4)return null;
                        long start=Long.parseLong(parts[0]),end=Long.parseLong(parts[1]),done=Long.parseLong(parts[2]);
                        if(start<0 || end<start || done<0 || done>end-start+1)return null;
                        Segment segment=new Segment(start,end,done);
                        if(parts.length==4)segment.expected=parts[3];
                        segments.add(segment);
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

    interface SyncData { void force() throws IOException; }

    static void saveMeta(File meta,String sourceHash,String etag,long totalSize,List<Segment> segments,SyncData sync)throws IOException {
        StringBuilder text=new StringBuilder();
        text.append("version=1\n");
        text.append("sourceHash=").append(sourceHash).append('\n');
        text.append("etag=").append(etag).append('\n');
        text.append("totalSize=").append(totalSize).append('\n');
        text.append("count=").append(segments.size()).append('\n');
        for(Segment s:segments) {
            synchronized(s) {
                text.append("seg=").append(s.start).append(',').append(s.end).append(',')
                    .append(s.done.get()).append(',').append(s.checksum()).append('\n');
            }
        }
        // Freeze every completed offset before the durability barrier. Concurrent
        // writes during force belong only to the next checkpoint.
        sync.force();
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
        return RangeFile.strongTag(etag);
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

    static boolean safeMediaHeaders(HttpURLConnection c) {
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
                    hook.untrack(c);
                    c.disconnect();
                    c=redirected;
                    continue;
                }
                break;
            }
            if(status>=300 && status<=399)return null;
            if(status==408 || status==429 || (status>=500 && status<=599))throw RangeFile.httpStatus(c,status);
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
        } catch(SocketTimeoutException timeout) {
            // A single probe timeout should degrade to the single-connection path rather than fail the task
            // (or skip single-stream retries) when no user cancellation is active.
            if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
            return null;
        } catch(InterruptedIOException stop) {
            throw stop;
        } catch(IOException e) {
            if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
            throw e;
        } finally {
            if(c!=null) {
                try { hook.untrack(c); } catch(RuntimeException ignored){}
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
        final AtomicLong cooldownDeadline=new AtomicLong(0L);
        final Object progressLock=new Object();
        final Object metaLock=new Object();
        final Set<HttpURLConnection> active=Collections.synchronizedSet(new HashSet<>());
        long reported=-1;
        volatile long lastSavedTotal;
        volatile long lastSavedNanos;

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

        long nextSpaceCheck;
        void checkLiveSpace(long done) throws IOException {
            if(done>=nextSpaceCheck) {
                hook.checkSpace(Math.max(0L,totalSize-done));
                nextSpaceCheck=done+16L*1024*1024;
            }
        }

        void forceAndSaveMeta()throws IOException {
            synchronized(metaLock) {
                long done=totalDone.get();
                checkLiveSpace(done);
                saveMeta(metaFile,sourceHash,etag,totalSize,segments,()->channel.force(false));
                lastSavedTotal=done;
                lastSavedNanos=System.nanoTime();
            }
        }

        void maybeSaveMeta() {
            long done=totalDone.get();
            if(!checkpointDue(done-lastSavedTotal,System.nanoTime()-lastSavedNanos))return;
            synchronized(metaLock) {
                done=totalDone.get();
                if(!checkpointDue(done-lastSavedTotal,System.nanoTime()-lastSavedNanos))return;
                try {
                    checkLiveSpace(done);
                    saveMeta(metaFile,sourceHash,etag,totalSize,segments,()->channel.force(false));
                    lastSavedTotal=done;
                    lastSavedNanos=System.nanoTime();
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
            try { hook.untrack(c); } catch(RuntimeException ignored) {}
        }

        HttpURLConnection openRange(long from,long to)throws IOException {
            HttpURLConnection other=hook.openAlternate(etag,totalSize);
            if(other!=null){
                try {
                    HttpURLConnection ready=connectRange(other,from,to,true);
                    if(ready!=null)return ready;
                } catch(IOException unavailable) {
                    if(hook.cancelled() || Thread.currentThread().isInterrupted() || stop.get())throw unavailable;
                    if(unavailable instanceof RangeFile.Invalid && !(unavailable instanceof RangeFile.HttpStatusException))
                        throw unavailable;
                    if(unavailable instanceof RangeFile.HttpStatusException && ((RangeFile.HttpStatusException)unavailable).status==429){
                        hook.rejectAlternate();
                        throw unavailable;
                    }
                }
                hook.rejectAlternate();
            }
            if(stop.get())return null;
            return connectRange(open.get(),from,to,false);
        }

        void awaitCooldown() throws IOException {
            while(!stop.get()) {
                if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
                long left=cooldownDeadline.get()-System.currentTimeMillis();
                if(left<=0L)return;
                try {
                    Thread.sleep(Math.min(50L,left));
                } catch(InterruptedException interrupted) {
                    Thread.currentThread().interrupt();
                    throw new InterruptedIOException();
                }
            }
            if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
        }

        void extendCooldown(int retryAfterSec) {
            if(retryAfterSec<=0)return;
            long proposed=System.currentTimeMillis()+retryAfterSec*1000L;
            extendCooldownDeadline(cooldownDeadline,proposed);
        }

        RangeFile.HttpStatusException mergedRateLimit(RangeFile.HttpStatusException failure) {
            long left=cooldownDeadline.get()-System.currentTimeMillis();
            int merged=failure.retryAfterSec;
            if(left>0L)merged=Math.max(merged,(int)Math.min(300L,(left+999L)/1000L));
            return merged==failure.retryAfterSec?failure:new RangeFile.HttpStatusException(429,merged);
        }

        HttpURLConnection connectRange(HttpURLConnection c,long from,long to,boolean alternate)throws IOException {
            if(c==null)throw new IOException("No connection available");
            boolean tracked=false,handedOff=false;
            try {
                awaitCooldown();
                if(stop.get())return null;
                int status=0;
                for(int hop=0;hop<6;hop++) {
                    if(stop.get())return null;
                    if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
                    c.setInstanceFollowRedirects(false);
                    tracked=true;
                    register(c);
                    c.setRequestProperty("Accept-Encoding","identity");
                    c.setRequestProperty("Range","bytes="+from+"-"+to);
                    c.setRequestProperty("If-Range",etag);
                    status=c.getResponseCode();
                    if(alternate && status>=300 && status<=399)return null;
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
                        tracked=false;
                        unregister(c);
                        try { c.disconnect(); } catch(RuntimeException ignored){}
                        c=redirected;
                        continue;
                    }
                    break;
                }
                if((status>=300 && status<=399) || status==200 || status==416) {
                    if(!alternate)signalFallback();
                    return null;
                }
                if(status!=206) {
                    RangeFile.HttpStatusException failure=RangeFile.httpStatus(c,status);
                    if(status==429)extendCooldown(failure.retryAfterSec);
                    throw failure;
                }
                long expected=to-from+1;
                String responseEtag=c.getHeaderField("ETag");
                long length=c.getContentLengthLong();
                boolean valid=safeMediaHeaders(c)
                    && responseEtag!=null && responseEtag.equals(etag)
                    && matchesContentRange(c.getHeaderField("Content-Range"),from,to,totalSize)
                    && (length<0 || length==expected);
                if(!valid) {
                    if(!alternate)signalFallback();
                    return null;
                }
                handedOff=true;
                return c;
            } finally {
                if(!handedOff) {
                    if(tracked)unregister(c);
                    try { c.disconnect(); } catch(RuntimeException ignored){}
                }
            }
        }

        boolean sleepRetry(int attempt) {
            long delayMs=RetryBudget.computeBackoffMs(attempt,0L,500L,2_400L);
            long retryDeadline=System.nanoTime()+delayMs*1_000_000L;
            while(!stop.get()) {
                if(hook.cancelled() || Thread.currentThread().isInterrupted())return false;
                long leftRetry=(retryDeadline-System.nanoTime())/1_000_000L;
                long leftCooldown=cooldownDeadline.get()-System.currentTimeMillis();
                long left=Math.max(leftRetry,leftCooldown);
                if(left<=0)return true;
                try { Thread.sleep(Math.min(50L,left)); }
                catch(InterruptedException e) {
                    Thread.currentThread().interrupt();
                    return false;
                }
            }
            return false;
        }

        Window window;
        int nextPart,running;

        // Only the scheduler holds this lock. Never wait for network or disk
        // under it. On backoff, current readers drain instead of losing bytes.
        synchronized int claim() throws InterruptedException {
            while(!stop.get() && nextPart<segments.size()) {
                if(segments.get(nextPart).remaining()==0){nextPart++;continue;}
                if(running<window.limit){running++;return nextPart++;}
                wait(100);
            }
            return -1;
        }

        synchronized void congestion() {
            int before=window.limit;
            window.backoff();
            if(before!=window.limit)hook.onRangeMode(window.limit);
        }

        void runWorker() {
            try {
                while(!stop.get()) {
                    int index=claim();
                    if(index<0)return;
                    long start=System.nanoTime(),bytes=segments.get(index).remaining();
                    boolean clean=runSegment(index);
                    synchronized(this) {
                        running--;
                        int before=window.limit;
                        if(clean && !stop.get())window.complete((System.nanoTime()-start)/(double)bytes);
                        if(before!=window.limit && nextPart<segments.size())hook.onRangeMode(window.limit);
                        notifyAll();
                    }
                }
            } catch(InterruptedException e) {
                Thread.currentThread().interrupt();
                pause();
            } catch(Throwable error) {
                if(!stop.get())fail(error);
            }
        }

        boolean runSegment(int index) {
            Segment segment=segments.get(index);
            int retries=0;
            while(!stop.get()) {
                if(hook.cancelled() || Thread.currentThread().isInterrupted()) {
                    pause();
                    return false;
                }
                if(segment.done.get()>=segment.length())return false;
                HttpURLConnection c=null;
                try {
                    long from=segment.start+segment.done.get();
                    long to=segment.end;
                    c=openRange(from,to);
                    if(c==null)return false;
                    try(InputStream in=c.getInputStream()) {
                        byte[] buffer=new byte[BUFFER_SIZE];
                        long pos=from;
                        long done=segment.done.get();
                        while(pos<=to) {
                            if(stop.get())return false;
                            if(hook.cancelled() || Thread.currentThread().isInterrupted()) {
                                pause();
                                return false;
                            }
                            int want=(int)Math.min(buffer.length,to-pos+1);
                            int n=in.read(buffer,0,want);
                            if(n<0)throw new EOFException();
                            if(n==0)continue;
                            if(stop.get())return false;
                            ByteBuffer chunk=ByteBuffer.wrap(buffer,0,n);
                            long writePos=pos;
                            while(chunk.hasRemaining()) {
                                int written=channel.write(chunk,writePos);
                                if(written<=0)throw new IOException("Unable to write segment");
                                writePos+=written;
                            }
                            pos+=n;
                            done+=n;
                            synchronized(segment) {
                                segment.digest.update(buffer,0,n);
                                segment.done.set(done);
                            }
                            totalDone.addAndGet(n);
                            try {
                                report(false);
                            } catch(InterruptedIOException pauseSignal) {
                                pause();
                                return false;
                            }
                            maybeSaveMeta();
                            if(stop.get())return false;
                        }
                        return retries==0;
                    }
                } catch(RangeFile.Invalid e) {
                    if(stop.get())return false;
                    // Stop all lanes on rate limiting. The outer retry loop observes
                    // Retry-After once and resumes the validated parts at lower concurrency.
                    if(e instanceof RangeFile.HttpStatusException && ((RangeFile.HttpStatusException)e).status==429) {
                        fail(mergedRateLimit((RangeFile.HttpStatusException)e));
                        return false;
                    }
                    if(e instanceof RangeFile.HttpStatusException && ((RangeFile.HttpStatusException)e).retryable()) {
                        if(++retries>MAX_SEGMENT_RETRIES) {
                            fail(e);
                            return false;
                        }
                        congestion();
                        if(!sleepRetry(retries))return false;
                    } else {
                        fail(e);
                        return false;
                    }
                } catch(SocketTimeoutException timeout) {
                    // Read timeout on one segment is a transient node/IO hiccup, not a user pause: retry it.
                    if(stop.get())return false;
                    if(hook.cancelled() || Thread.currentThread().isInterrupted()){pause();return false;}
                    if(RangeFile.isLowSpace(timeout)){fail(timeout);return false;}
                    if(++retries>MAX_SEGMENT_RETRIES){fail(timeout);return false;}
                    congestion();
                    if(!sleepRetry(retries))return false;
                } catch(InterruptedIOException pauseSignal) {
                    if(stop.get())return false;
                    pause();
                    return false;
                } catch(IOException e) {
                    if(stop.get())return false;
                    if(RangeFile.isLowSpace(e)) {
                        fail(e);
                        return false;
                    }
                    if(hook.cancelled() || Thread.currentThread().isInterrupted()) {
                        pause();
                        return false;
                    }
                    if(++retries>MAX_SEGMENT_RETRIES) {
                        fail(e);
                        return false;
                    }
                    congestion();
                    if(!sleepRetry(retries))return false;
                } catch(Throwable error) {
                    if(!stop.get())fail(error);
                    return false;
                } finally {
                    if(c!=null) {
                        unregister(c);
                        try { c.disconnect(); } catch(RuntimeException ignored){}
                    }
                }
            }
            return false;
        }
    }
}
