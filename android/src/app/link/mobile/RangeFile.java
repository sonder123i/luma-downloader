package app.link.mobile;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.*;
import java.time.*;
import java.time.format.*;
import java.util.*;

/** Only append to a validated prefix of the same strong-ETag representation. */
final class RangeFile {
    /** Per-window space reservation for streams without Content-Length / Content-Range (A06). */
    static final long UNKNOWN_SPACE_WINDOW = 4L * 1024 * 1024;

    interface Progress { void update(long bytes,long total) throws InterruptedIOException; }
    interface Open { HttpURLConnection get() throws IOException; }
    interface Hook {
        default HttpURLConnection openAlternate(String tag,long size)throws IOException {return null;}
        default void rejectAlternate() {}
        default SegmentedRangeDownloader.Probe initialProbe(){return null;}
        default void onRangeMode(int lanes) {}
        // Live only for this one validated range job. Holes in a preallocated file are not data.
        default boolean startPrefix(long size,java.util.function.LongSupplier ready){return false;}
        default void endPrefix(boolean complete){}
        default void track(HttpURLConnection connection) {}
        default void untrack(HttpURLConnection connection) {}
        default boolean cancelled() { return false; }
        default void checkSpace(long remainingBytes) throws IOException {}
        /** Window size (bytes) between disk space checks for unknown-length streams. */
        default long unknownSpaceWindow() { return UNKNOWN_SPACE_WINDOW; }
        default HttpURLConnection openRedirect(URI next) throws IOException { return null; }
        /** Non-empty only when the caller knows two URLs serve the exact same track (e.g. refreshed Bilibili signed URLs). */
        default String representationIdentity() { return ""; }
        /** Invoked before retrying a transient failure: may block until network policy permits resuming. Returns whether connectivity changed. Never replenishes the attempt budget. */
        default boolean beforeRetry() throws IOException { return false; }
    }
    static final Hook NONE = new Hook() {};

    static String hash(String text) {
        try {
            return Base64.getUrlEncoder().withoutPadding().encodeToString(
                MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8)));
        } catch(NoSuchAlgorithmException e){throw new AssertionError(e);}
    }
    static MessageDigest digest() {
        try{return MessageDigest.getInstance("SHA-256");}
        catch(NoSuchAlgorithmException e){throw new AssertionError(e);}
    }
    static MessageDigest prefix(File file,long remaining,Progress progress)throws IOException {
        MessageDigest digest=digest();
        try(InputStream in=new FileInputStream(file)) {
            byte[] buf=new byte[65536];
            long total=remaining;
            while(remaining>0) {
                int n=in.read(buf,0,(int)Math.min(remaining,buf.length));
                if(n<=0)throw new EOFException();
                digest.update(buf,0,n);
                remaining-=n;
                if(progress!=null)progress.update(total-remaining,-2);
            }
        }
        return digest;
    }
    static String snapshot(MessageDigest digest,File file,long count)throws IOException {
        MessageDigest copy;
        try {copy=(MessageDigest)digest.clone();}
        catch(CloneNotSupportedException e){copy=prefix(file,count,null);}
        return Base64.getEncoder().encodeToString(copy.digest());
    }

    static class Invalid extends IOException {}
    static class OfflineException extends Invalid {}
    static class HttpStatusException extends Invalid {
        final int status;
        final int retryAfterSec;
        HttpStatusException(int status) { this(status, 0); }
        HttpStatusException(int status, int retryAfterSec) {
            this.status=status;
            this.retryAfterSec=Math.max(0, Math.min(retryAfterSec, 300));
        }
        boolean retryable() {
            return status==408 || status==429 || (status>=500 && status<=599);
        }
    }
    /** Parse Retry-After seconds or RFC-1123 HTTP-date, clamped to [0,300]; invalid/past -> 0. */
    static int retryAfterSeconds(String headerValue, long nowEpochMs) {
        if(headerValue==null)return 0;
        String value=headerValue.trim();
        if(value.isEmpty())return 0;
        boolean digits=true;
        for(int i=0;i<value.length();i++) {
            char ch=value.charAt(i);
            if(ch<'0' || ch>'9'){digits=false;break;}
        }
        if(digits) {
            try {
                long seconds=Long.parseLong(value);
                return (int)Math.max(0L,Math.min(300L,seconds));
            } catch(NumberFormatException overflow) {
                return 0;
            }
        }
        try {
            ZonedDateTime date=ZonedDateTime.parse(value,DateTimeFormatter.RFC_1123_DATE_TIME);
            long deltaMs=date.toInstant().toEpochMilli()-nowEpochMs;
            if(deltaMs<=0L)return 0;
            if(deltaMs>=300_000L)return 300;
            return (int)((deltaMs+999L)/1000L);
        } catch(DateTimeParseException | ArithmeticException invalid) {
            return 0;
        }
    }
    static HttpStatusException httpStatus(HttpURLConnection c, int status) {
        int retryAfter = 0;
        if (c != null && status == 429) {
            retryAfter = retryAfterSeconds(c.getHeaderField("Retry-After"), System.currentTimeMillis());
        }
        return new HttpStatusException(status, retryAfter);
    }
    static class LowSpaceException extends IOException {
        final long needed, available;
        LowSpaceException(long needed,long available) { this.needed=needed; this.available=available; }
    }

    // Ranking hint only. Resume still validates identity, digest, response and size.
    static String savedTag(File file) {
        if(file==null || !file.isFile())return null;
        File checkpoint=new File(file+".checkpoint");
        if(checkpoint.isFile() && checkpoint.length()<4096){
            try(DataInputStream in=new DataInputStream(new FileInputStream(checkpoint))){
                in.readUTF();in.readUTF();
                String tag=in.readUTF();
                if(strongTag(tag))return tag;
            }catch(IOException ignored){}
        }
        return SegmentedRangeDownloader.savedTag(file);
    }

    /** Fast O(1) read of persisted checkpoint progress without hashing the entire partial file. */
    static long[] checkpointProgress(File file) {
        if(file==null || !file.isFile())return null;
        File meta=new File(file+".checkpoint");
        if(!meta.isFile() || meta.length()>=4096)return SegmentedRangeDownloader.metaProgress(file);
        try(DataInputStream in=new DataInputStream(new FileInputStream(meta))) {
            in.readUTF(); in.readUTF(); in.readUTF();
            long total=in.readLong();
            long count=in.readLong();
            if(count>0 && count<=file.length() && (total<=0 || count<=total))
                return new long[]{count,total};
        } catch(IOException ignored){}
        return SegmentedRangeDownloader.metaProgress(file);
    }

    static void save(File file,File meta,String source,String target,String tag,long total,long count,MessageDigest digest)throws IOException {
        File temp=new File(meta+".tmp");
        try(FileOutputStream stream=new FileOutputStream(temp);DataOutputStream data=new DataOutputStream(stream)) {
            data.writeUTF(source);data.writeUTF(target);data.writeUTF(tag);
            data.writeLong(total);data.writeLong(count);data.writeUTF(snapshot(digest,file,count));
            stream.getFD().sync();
        }
        try {
            Files.move(temp.toPath(),meta.toPath(),StandardCopyOption.REPLACE_EXISTING,StandardCopyOption.ATOMIC_MOVE);
        } catch(AtomicMoveNotSupportedException fallback) {
            Files.move(temp.toPath(),meta.toPath(),StandardCopyOption.REPLACE_EXISTING);
        }
    }

    static void download(File file,String source,Open open,Progress progress)throws IOException {
        download(file,source,open,progress,NONE);
    }

    static void download(File file,String source,Open open,Progress progress,Hook hook)throws IOException {
        download(file,source,open,progress,hook,new RetryBudget.Budget(RetryBudget.Policy.standard()));
    }

    static void download(File file,String source,Open open,Progress progress,Hook hook,
                         RetryBudget.Budget budget)throws IOException {
        String identity=hook.representationIdentity();
        String sourceHash=identity==null || identity.isEmpty()?hash(source):hash(identity);
        boolean fallback=false;
        int lanes=SegmentedRangeDownloader.DEFAULT_SEGMENTS;
        IOException lastFailure=null;
        for(;;) {
            RetryBudget.Permit permit=budget.recordAttempt(System.currentTimeMillis());
            if(!permit.allowed()) {
                if(lastFailure!=null)throw lastFailure;
                throw new IOException(permit.reason());
            }
            try {
                if(!fallback && SegmentedRangeDownloader.download(file,sourceHash,open,progress,hook,lanes))return;
                fallback=true;
                hook.onRangeMode(1);
                transfer(file,sourceHash,open,progress,hook);return;
            }
            catch(HttpStatusException e) {
                lastFailure=e;
                if(!e.retryable() || hook.cancelled() || Thread.currentThread().isInterrupted())throw e;
                if(e.status==429)lanes=Math.max(1,lanes/2);
                long serverRetryAfterMs=0L;
                if(e.status==429 && e.retryAfterSec>0) {
                    if(e.retryAfterSec>15) throw e;
                    serverRetryAfterMs=e.retryAfterSec*1000L;
                }
                RetryBudget.FailureDecision decision=budget.onFailure(System.currentTimeMillis(),serverRetryAfterMs,true);
                if(!decision.retry() || budget.remainingAttempts()<=0)throw e;
                progress.update(file.length(),-3);
                try{Thread.sleep(decision.delayMs());}catch(InterruptedException stop){
                    Thread.currentThread().interrupt();throw new InterruptedIOException();
                }
            }
            catch(Invalid e) {
                // Policy/format rejection is not resumable; drop stale segmented sidecars.
                SegmentedRangeDownloader.clearSegmentMeta(file);
                throw e;
            }
            // A deliberate pause (or thread interrupt) stops immediately; a bare socket read timeout is a
            // transient network error and must go through the shared retry budget below.
            catch(InterruptedIOException stop){
                lastFailure=stop;
                if(!(stop instanceof SocketTimeoutException) || hook.cancelled() || Thread.currentThread().isInterrupted())throw stop;
                hook.beforeRetry();
                if(isLowSpace(stop))throw stop;
                RetryBudget.FailureDecision decision=budget.onFailure(System.currentTimeMillis(),0L,true);
                if(!decision.retry() || budget.remainingAttempts()<=0)throw stop;
                progress.update(file.length(),-3);
                try{Thread.sleep(decision.delayMs());}catch(InterruptedException sleepStop){
                    Thread.currentThread().interrupt();throw new InterruptedIOException();
                }
            }
            catch(LowSpaceException full){throw full;}
            catch(IOException e) {
                lastFailure=e;
                hook.beforeRetry();
                if(isLowSpace(e) || hook.cancelled() || Thread.currentThread().isInterrupted())throw e;
                RetryBudget.FailureDecision decision=budget.onFailure(System.currentTimeMillis(),0L,true);
                if(!decision.retry() || budget.remainingAttempts()<=0)throw e;
                progress.update(file.length(),-3);
                try{Thread.sleep(decision.delayMs());}catch(InterruptedException stop){
                    Thread.currentThread().interrupt();throw new InterruptedIOException();
                }
            }
        }
    }

    static boolean strongTag(String tag) {
        if(tag==null || tag.length()<3 || tag.length()>514 || tag.charAt(0)!=34 || tag.charAt(tag.length()-1)!=34)return false;
        for(int j=1;j<tag.length()-1;j++) { char ch=tag.charAt(j); if(ch!='!' && (ch<'#' || ch>'~'))return false; }
        return true;
    }
    static long parseUnsatisfiedRangeTotal(String value) {
        if(value==null)return -1;
        String text=value.trim();
        if(!text.regionMatches(true,0,"bytes */",0,8))return -1;
        String digits=text.substring(8).trim();
        if(digits.isEmpty())return -1;
        for(int i=0;i<digits.length();i++) {
            char ch=digits.charAt(i);
            if(ch<'0' || ch>'9')return -1;
        }
        try {
            long total=Long.parseLong(digits);
            return total>0L?total:-1;
        } catch(NumberFormatException overflow) {
            return -1;
        }
    }
    private static boolean verifyCompletedLocal(File file,File meta,long start,long total,String tag) {
        if(start<=0L || total<=0L || start>total || file==null || !file.isFile() || file.length()!=total)return false;
        if(meta==null || !meta.isFile() || meta.length()>=4096 || !strongTag(tag))return false;
        try(DataInputStream in=new DataInputStream(new FileInputStream(meta))) {
            in.readUTF(); in.readUTF();
            String storedTag=in.readUTF();
            long storedTotal=in.readLong();
            long count=in.readLong();
            String expected=in.readUTF();
            if(!strongTag(storedTag) || !storedTag.equals(tag) || storedTotal!=total || count!=total)return false;
            return expected.equals(snapshot(prefix(file,count,null),file,count));
        } catch(IOException invalid) {
            return false;
        }
    }
    static boolean isLowSpace(Throwable e) {
        Throwable cur=e;
        for(int i=0;i<8 && cur!=null;i++,cur=cur.getCause()) {
            if(cur instanceof LowSpaceException)return true;
            String msg=cur.getMessage();
            if(msg!=null) {
                String lower=msg.toLowerCase(Locale.ROOT);
                if(lower.contains("enospc") || lower.contains("no space left") || lower.contains("not enough space") || lower.contains("disk full"))
                    return true;
            }
        }
        return false;
    }

    static void transfer(File file,String source,Open open,Progress progress)throws IOException {
        transfer(file,source,open,progress,NONE);
    }

    static void transfer(File file,String source,Open open,Progress progress,Hook hook)throws IOException {
        File meta=new File(file+".checkpoint");
        String identity=hook.representationIdentity();
        boolean stableIdentity=identity!=null && !identity.isEmpty();
        String sourceKey=stableIdentity?hash(identity):source;
        long start=0,total=-1;
        String tag=null,target=null;
        MessageDigest digest=digest();
        if(file.isFile() && meta.isFile() && meta.length()<4096) {
            try(DataInputStream in=new DataInputStream(new FileInputStream(meta))) {
                String storedSource=in.readUTF();
                target=in.readUTF();tag=in.readUTF();total=in.readLong();
                boolean sameSource=sourceKey.equals(storedSource) || source.equals(storedSource);
                if(sameSource) {
                    long n=in.readLong();
                    if(n>0 && n<=total && n<=file.length() && file.length()<=total) {
                        String expected=in.readUTF();
                        digest=prefix(file,n,progress);
                        if(expected.equals(snapshot(digest,file,n)))start=n;
                    }
                }
            } catch(InterruptedIOException stop){throw stop;}
            catch(IOException ignored){start=0;}
        }
        if(start>0 && start==total){progress.update(start,total);return;}
        for(int pass=0;pass<2;pass++) {
            HttpURLConnection c=open.get();
            try {
                int status=0;
                for(int hop=0;hop<6;hop++) {
                    if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
                    c.setInstanceFollowRedirects(false);
                    hook.track(c);
                    c.setRequestProperty("Accept-Encoding","identity");
                    if(start>0) {
                        c.setRequestProperty("Range","bytes="+start+"-");
                        c.setRequestProperty("If-Range",tag);
                    }
                    status=c.getResponseCode();
                    if(status>=300 && status<=399 && status!=304) {
                        String loc=c.getHeaderField("Location");
                        if(loc==null || loc.isEmpty())throw new HttpStatusException(status);
                        URI base,next;
                        try {
                            base=c.getURL().toURI();
                            next=base.resolve(loc);
                        } catch(URISyntaxException | IllegalArgumentException bad){throw new Invalid();}
                        String nextScheme=next.getScheme();
                        if(nextScheme==null || next.getHost()==null || next.getRawUserInfo()!=null)throw new Invalid();
                        if("https".equalsIgnoreCase(base.getScheme()) && !"https".equalsIgnoreCase(nextScheme))
                            throw new Invalid();
                        if(!"https".equalsIgnoreCase(nextScheme) && !"http".equalsIgnoreCase(nextScheme))
                            throw new Invalid();
                        HttpURLConnection redirected=hook.openRedirect(next);
                        if(redirected==null)redirected=(HttpURLConnection)next.toURL().openConnection();
                        hook.untrack(c);
                        c.disconnect();
                        c=redirected;
                        continue;
                    }
                    break;
                }
                if(status>=300 && status<=399)throw new HttpStatusException(status);
                String current=hash(c.getURL().toString());
                String etag=c.getHeaderField("ETag");
                long length=c.getContentLengthLong();
                String contentRange=c.getHeaderField("Content-Range");
                boolean fullContentRange=contentRange==null
                    || (length>0 && ("bytes 0-"+(length-1)+"/"+length).equalsIgnoreCase(contentRange.trim()));
                boolean sameTag=strongTag(tag) && tag.equals(etag);
                boolean sameTarget=stableIdentity ? sameTag : (target!=null && target.equals(current) && tag!=null && tag.equals(etag));
                if(start>0 && status==206 && sameTarget
                    && length==total-start && ("bytes "+start+"-"+(total-1)+"/"+total).equalsIgnoreCase(contentRange)) {
                    // The prior prefix belongs to this representation.
                } else if(status==200 && fullContentRange) {
                    start=0; total=length;
                } else if(status==416) {
                    long serverTotal=parseUnsatisfiedRangeTotal(contentRange);
                    if(serverTotal>0L) {
                        boolean sameStrong=strongTag(tag) && tag.equals(etag);
                        if(start>0L && start==serverTotal && file.isFile() && file.length()==serverTotal && total==serverTotal && sameStrong
                                && verifyCompletedLocal(file,meta,start,serverTotal,tag)) {
                            MessageDigest full=prefix(file,serverTotal,null);
                            start=serverTotal; total=serverTotal;
                            SegmentedRangeDownloader.clearSegmentMeta(file);
                            save(file,meta,sourceKey,current,etag,total,start,full);
                            progress.update(start,total);
                            return;
                        }
                        if(start>0L) {
                            // Do not destroy prior bytes/checkpoint until fallback delivers valid new data.
                            start=0L; total=-1L; tag=null; target=null; digest=digest();
                            continue;
                        }
                    } else if(start>0L) {
                        // 416 without a usable Content-Range keeps the reset-to-zero recovery without early truncation.
                        start=0L; total=-1L; tag=null; target=null; digest=digest();
                        continue;
                    }
                    throw new HttpStatusException(status);
                } else if(start>0 && status==206) {
                    start=0L; total=-1L; tag=null; target=null; digest=digest();
                    continue;
                } else if(status==200) {
                    throw new Invalid();
                } else {
                    int retryAfter=status==429
                        ? retryAfterSeconds(c.getHeaderField("Retry-After"),System.currentTimeMillis()) : 0;
                    throw new HttpStatusException(status,retryAfter);
                }
                String encoding=c.getContentEncoding();
                String type=String.valueOf(c.getContentType()).toLowerCase(Locale.ROOT);
                if((encoding!=null && !"identity".equalsIgnoreCase(encoding)) || type.contains("html")
                        || type.contains("json") || total==0)throw new Invalid();
                long unknownWindow=Math.max(65536L,hook.unknownSpaceWindow());
                if(total>0)hook.checkSpace(Math.max(0,total-start));
                else hook.checkSpace(unknownWindow);
                boolean resume=total>0 && strongTag(etag);
                try(InputStream input=c.getInputStream();RandomAccessFile out=new RandomAccessFile(file,"rw")) {
                    boolean started=false;
                    byte[] buf=new byte[65536];
                    long count=start;
                    long next=start+1024*1024;
                    long nextSpaceCheck=total>0 ? start+16L*1024*1024 : start+unknownWindow;
                    long interval=1024*1024;
                    Throwable primaryFailure=null;
                    try {
                        for(int n;(n=input.read(buf))!=-1;) {
                            if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
                            if(n==0)continue;
                            if(total>=0 && n>total-count)throw new Invalid();
                            if(!started) {
                                // Do not truncate or delete the existing checkpoint on headers alone:
                                // an empty 200, first-read disconnect, or cancel must preserve the prior stage.
                                if(start==0) {
                                    digest.reset();
                                    if(meta.exists() && !meta.delete())throw new IOException();
                                    SegmentedRangeDownloader.clearSegmentMeta(file);
                                }
                                out.setLength(start);
                                out.seek(start);
                                progress.update(count,total);
                                started=true;
                            }
                            if(total<=0 && count+n>nextSpaceCheck) {
                                hook.checkSpace(unknownWindow);
                                nextSpaceCheck=count+unknownWindow;
                            }
                            out.write(buf,0,n);count+=n;
                            if(total>0 && count>=nextSpaceCheck) {
                                hook.checkSpace(total-count);
                                nextSpaceCheck=count+16L*1024*1024;
                            }
                            if(resume)digest.update(buf,0,n);
                            if(resume && count>=next && count<total) {
                                out.getFD().sync();
                                save(file,meta,sourceKey,current,etag,total,count,digest);
                                interval=Math.min(16L*1024*1024,interval*2);
                                next=count+interval;
                            }
                            progress.update(count,total);
                        }
                        if(!started || count==0 || total>0 && count!=total)throw new EOFException();
                    } catch(Throwable failure) {
                        primaryFailure=failure;
                        throw failure;
                    } finally {
                        try {
                            if(started) {
                                out.getFD().sync();
                                if(resume && count>0 && file.length()==count) {
                                    save(file,meta,sourceKey,current,etag,total,count,digest);
                                }
                            }
                        } catch(IOException secondary) {
                            if(primaryFailure==null)throw secondary;
                        }
                    }
                }
                return;
            } finally {hook.untrack(c);c.disconnect();}
        }
        throw new Invalid();
    }
}
