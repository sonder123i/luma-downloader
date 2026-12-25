package app.link.mobile;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.*;
import java.util.*;

/** Only append to a validated prefix of the same strong-ETag representation. */
final class RangeFile {
    interface Progress { void update(long bytes,long total) throws InterruptedIOException; }
    interface Open { HttpURLConnection get() throws IOException; }
    interface Hook {
        default void track(HttpURLConnection connection) {}
        default boolean cancelled() { return false; }
        default void checkSpace(long remainingBytes) throws IOException {}
        default HttpURLConnection openRedirect(URI next) throws IOException { return null; }
    }
    static final Hook NONE = new Hook() {};

    static String hash(String text) {
        try {
            return Base64.getUrlEncoder().withoutPadding().encodeToString(
                MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8)));
        } catch(NoSuchAlgorithmException e){throw new AssertionError(e);}
    }
    private static MessageDigest digest() {
        try{return MessageDigest.getInstance("SHA-256");}
        catch(NoSuchAlgorithmException e){throw new AssertionError(e);}
    }
    private static MessageDigest prefix(File file,long remaining,Progress progress)throws IOException {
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
    private static String snapshot(MessageDigest digest,File file,long count)throws IOException {
        MessageDigest copy;
        try {copy=(MessageDigest)digest.clone();}
        catch(CloneNotSupportedException e){copy=prefix(file,count,null);}
        return Base64.getEncoder().encodeToString(copy.digest());
    }

    static class Invalid extends IOException {}
    static class OfflineException extends Invalid {}
    static class HttpStatusException extends Invalid {
        final int status;
        HttpStatusException(int status) { this.status=status; }
        boolean retryable() {
            return status==408 || status==429 || (status>=500 && status<=599);
        }
    }
    static class LowSpaceException extends IOException {
        final long needed, available;
        LowSpaceException(long needed,long available) { this.needed=needed; this.available=available; }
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

    private static void save(File file,File meta,String source,String target,String tag,long total,long count,MessageDigest digest)throws IOException {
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
        String sourceHash=hash(source);
        boolean fallback=false;
        int retries=0;
        for(;;) {
            try {
                if(!fallback && SegmentedRangeDownloader.download(file,sourceHash,open,progress,hook))return;
                fallback=true;
                transfer(file,sourceHash,open,progress,hook);return;
            }
            catch(HttpStatusException e) {
                if(!e.retryable() || ++retries>3 || hook.cancelled() || Thread.currentThread().isInterrupted())throw e;
                progress.update(file.length(),-3);
                try{Thread.sleep(600L*retries);}catch(InterruptedException stop){
                    Thread.currentThread().interrupt();throw new InterruptedIOException();
                }
            }
            catch(Invalid e) {
                // Policy/format rejection is not resumable; drop stale segmented sidecars.
                SegmentedRangeDownloader.clearSegmentMeta(file);
                throw e;
            }
            // A pause is a deliberate stop, not a transient failure: never retry it.
            catch(InterruptedIOException stop){throw stop;}
            catch(LowSpaceException full){throw full;}
            catch(IOException e) {
                if(isLowSpace(e) || ++retries>3 || hook.cancelled() || Thread.currentThread().isInterrupted())throw e;
                progress.update(file.length(),-3);
                try{Thread.sleep(600L*retries);}catch(InterruptedException stop){
                    Thread.currentThread().interrupt();throw new InterruptedIOException();
                }
            }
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
        long start=0,total=-1;
        String tag=null,target=null;
        MessageDigest digest=digest();
        if(file.isFile() && meta.isFile() && meta.length()<4096) {
            try(DataInputStream in=new DataInputStream(new FileInputStream(meta))) {
                if(source.equals(in.readUTF())) {
                    target=in.readUTF();tag=in.readUTF();total=in.readLong();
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
                        hook.track(null);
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
                if(start>0 && status==206 && target.equals(current) && tag.equals(etag)
                    && length==total-start && ("bytes "+start+"-"+(total-1)+"/"+total).equalsIgnoreCase(contentRange)) {
                    // The prior prefix belongs to this representation.
                } else if(status==200 && fullContentRange) {
                    start=0; total=length;
                } else if(start>0 && (status==416 || status==206)) {
                    start=0; continue;
                } else if(status==200) {
                    throw new Invalid();
                } else throw new HttpStatusException(status);
                String encoding=c.getContentEncoding();
                String type=String.valueOf(c.getContentType()).toLowerCase(Locale.ROOT);
                if((encoding!=null && !"identity".equalsIgnoreCase(encoding)) || type.contains("html")
                        || type.contains("json") || total==0)throw new Invalid();
                if(total>0)hook.checkSpace(Math.max(0,total-start));
                boolean resume=total>0 && etag!=null && etag.matches("\"[!#-~]{1,512}\"");
                try(InputStream input=c.getInputStream();RandomAccessFile out=new RandomAccessFile(file,"rw")) {
                    if(start==0)digest.reset();
                    out.setLength(start);out.seek(start);
                    if(start==0 && meta.exists() && !meta.delete())throw new IOException();
                    if(start==0)SegmentedRangeDownloader.clearSegmentMeta(file);
                    byte[] buf=new byte[65536];
                    long count=start;
                    long next=start+1024*1024;
                    long interval=1024*1024;
                    progress.update(count,total);
                    Throwable primaryFailure=null;
                    try {
                        for(int n;(n=input.read(buf))!=-1;) {
                            if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
                            if(total>=0 && n>total-count)throw new Invalid();
                            out.write(buf,0,n);count+=n;
                            if(resume)digest.update(buf,0,n);
                            if(resume && count>=next && count<total) {
                                out.getFD().sync();
                                save(file,meta,source,current,etag,total,count,digest);
                                interval=Math.min(16L*1024*1024,interval*2);
                                next=count+interval;
                            }
                            progress.update(count,total);
                        }
                        if(count==0 || total>0 && count!=total)throw new EOFException();
                    } catch(Throwable failure) {
                        primaryFailure=failure;
                        throw failure;
                    } finally {
                        try {
                            out.getFD().sync();
                            if(resume && count>0 && file.length()==count) {
                                save(file,meta,source,current,etag,total,count,digest);
                            }
                        } catch(IOException secondary) {
                            if(primaryFailure==null)throw secondary;
                        }
                    }
                }
                return;
            } finally {hook.track(null);c.disconnect();}
        }
        throw new Invalid();
    }
}
