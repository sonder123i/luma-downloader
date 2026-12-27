package app.link.mobile;

import java.io.*;
import java.net.HttpURLConnection;
import java.net.URI;
import java.util.concurrent.*;
import java.util.*;

/**
 * Pure-JVM candidate URL ordering and node-failure classification for CDN failover.
 * Never retries pause/cancel, disk-full, or non-HTTP security/policy rejections.
 */
final class MediaFailover {
    static final int DEFAULT_MAX_CANDIDATES = 3;

    private static final String REUSE_STRONG_ETAG = "强 ETag 一致，复用已校验区间";
    private static final String REUSE_RESOURCE_TAG = "内容版本标识与长度一致";
    private static final String REUSE_STRONG_ETAG_CHANGED = "强 ETag 不一致，内容版本已变，重新下载";
    private static final String REUSE_NO_IDENTITY =
            "新旧节点缺少一致的强 ETag 或内容标识，无法证明字节同源，已放弃旧区间从头下载以防错拼";

    private MediaFailover() {}

    /**
     * Immutable representation identity across CDN nodes. {@code etag} keeps the trimmed
     * raw validator (including a W/ weak validator when present); {@code strongEtag} is
     * non-null only when the raw value is a valid quoted strong ETag. {@code resourceTag}
     * is a normalized business content identity, and {@code contentLength} is -1 if unknown.
     */
    static final class Representation {
        final String etag;
        final String strongEtag;
        final String resourceTag;
        final long contentLength;

        Representation(String strongEtagInput, String resourceTag, long contentLength) {
            if (contentLength < -1L) throw new IllegalArgumentException("contentLength must be -1 or >= 0");
            this.etag = normalize(strongEtagInput);
            this.strongEtag = RangeFile.strongTag(this.etag) ? this.etag : null;
            this.resourceTag = normalize(resourceTag);
            this.contentLength = contentLength;
        }

        boolean hasStrongEtag() {
            return strongEtag != null;
        }

        boolean hasWeakEtag() {
            return etag != null && (etag.startsWith("W/") || etag.startsWith("w/"));
        }

        boolean hasResourceTag() {
            return resourceTag != null;
        }
    }

    /** Result of a cross-node range reuse check, carrying a short Chinese explanation. */
    static final class ReuseDecision {
        final boolean reuse;
        final String reason;

        ReuseDecision(boolean reuse, String reason) {
            this.reuse = reuse;
            this.reason = reason;
        }

        @Override public String toString() {
            return "ReuseDecision{reuse=" + reuse + ", reason=" + reason + "}";
        }
    }

    /**
     * Decide whether ranges already validated on the old node can be reused on a candidate
     * node. A strong-ETag mismatch always vetoes reuse; equal strong ETags require compatible
     * lengths. Weak ETags are never treated as strong proof; only equal weak values may fall
     * through to an explicit resourceTag+known equal positive length proof. Without proof
     * the old ranges are abandoned with an explanation instead of risking a mixed splice.
     */
    static ReuseDecision canReuseRanges(Representation local, Representation candidate) {
        if (local == null || candidate == null) {
            return new ReuseDecision(false, REUSE_NO_IDENTITY);
        }
        if (local.hasStrongEtag() && candidate.hasStrongEtag()) {
            if (!local.strongEtag.equals(candidate.strongEtag)) {
                return new ReuseDecision(false, REUSE_STRONG_ETAG_CHANGED);
            }
            if (!lengthCompatible(local.contentLength, candidate.contentLength)) {
                return new ReuseDecision(false, REUSE_NO_IDENTITY);
            }
            return new ReuseDecision(true, REUSE_STRONG_ETAG);
        }
        if (local.hasWeakEtag() || candidate.hasWeakEtag()) {
            if (local.etag != null && candidate.etag != null && !local.etag.equals(candidate.etag)) {
                return new ReuseDecision(false, REUSE_NO_IDENTITY);
            }
        }
        if (local.resourceTag != null && candidate.resourceTag != null
                && local.resourceTag.equals(candidate.resourceTag)
                && local.contentLength > 0L && candidate.contentLength > 0L
                && local.contentLength == candidate.contentLength) {
            return new ReuseDecision(true, REUSE_RESOURCE_TAG);
        }
        return new ReuseDecision(false, REUSE_NO_IDENTITY);
    }

    /** Convenience boolean overload for simple callers. */
    static boolean canReuseRanges(String localStrongEtag, String localResourceTag, long localContentLength,
                                  String candidateStrongEtag, String candidateResourceTag, long candidateContentLength) {
        return canReuseRanges(new Representation(localStrongEtag, localResourceTag, localContentLength),
                new Representation(candidateStrongEtag, candidateResourceTag, candidateContentLength)).reuse;
    }

    private static boolean lengthCompatible(long localLength, long candidateLength) {
        return localLength < 0L || candidateLength < 0L || localLength == candidateLength;
    }

    /**
     * Scenario-aware node switch predicate for CDN failover. 401/403 (expired signed URL),
     * 408/429, 5xx, and caller-classified timeout/connection reset may switch to another
     * candidate; 404 is false because a missing direct resource is usually global, so the
     * caller must distinguish node-specific signed URLs/expiry explicitly. Other 4xx are false.
     */
    static boolean shouldSwitchNodeOnStatus(int httpStatus, boolean timedOut) {
        if (timedOut) return true;
        return httpStatus == 401 || httpStatus == 403 || httpStatus == 408
                || httpStatus == 410 || httpStatus == 412 || httpStatus == 429
                || (httpStatus >= 500 && httpStatus <= 599);
    }

    /** IOException overload preserving local LowSpace/pause/policy rejections as non-switchable. */
    static boolean shouldSwitchNodeOnStatus(IOException failure) {
        if (failure == null || RangeFile.isLowSpace(failure)) return false;
        if (failure instanceof RangeFile.HttpStatusException) {
            return shouldSwitchNodeOnStatus(((RangeFile.HttpStatusException) failure).status, false);
        }
        if (failure instanceof InterruptedIOException) return failure instanceof java.net.SocketTimeoutException;
        return !(failure instanceof RangeFile.Invalid);
    }

    static List<String> candidates(String primary, String[] backups, int maxCandidates) {
        LinkedHashSet<String> seen = new LinkedHashSet<>();
        if (primary != null) seen.add(primary);
        if (backups != null) for (String b : backups) if (b != null && !b.isEmpty()) seen.add(b);
        List<String> out = new ArrayList<>();
        int cap = maxCandidates < 1 ? 1 : maxCandidates;
        for (String u : seen) {
            if (!safeHttpsUrl(u)) continue;
            out.add(u);
            if (out.size() >= cap) break;
        }
        return out;
    }

    private static boolean safeHttpsUrl(String value) {
        if (value == null || value.isEmpty()) return false;
        try {
            URI uri = URI.create(value);
            return "https".equalsIgnoreCase(uri.getScheme())
                    && uri.getHost() != null && !uri.getHost().isEmpty()
                    && uri.getRawUserInfo() == null;
        } catch (IllegalArgumentException invalid) {
            return false;
        }
    }

    private static String normalize(String value) {
        if (value == null) return null;
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }

    interface Connect { HttpURLConnection open(String url) throws IOException; }

    static final int SAMPLE=512*1024;
    static final class Sample {
        final String url,tag;
        final long size,nanos,cost;
        final byte[] prefix;
        Sample(String url,String tag,long size,long nanos,long bodyNanos,byte[] prefix){
            this.url=url;this.tag=tag;this.size=size;this.nanos=nanos;this.prefix=prefix;
            // Estimate sustained service time. De-emphasize a one-off handshake;
            // on large objects a strong validator unlocks concurrent requests.
            long transport=Math.max(10_000_000L,bodyNanos);
            long weight=size>=SegmentedRangeDownloader.MIN_TOTAL_BYTES && RangeFile.strongTag(tag)?2:4;
            cost=nanos+weight*transport;
        }
        boolean sameBytes(Sample s){return size==s.size && Arrays.equals(prefix,s.prefix);}
    }

    // Only an exact 206 response can win a probe. Never follow a redirect or
    // buffer a server's full 200 response. The transfer still validates each part.
    static Sample sample(String url,Connect connect,RangeFile.Hook hook,long deadline)throws IOException {
        if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
        long start=System.nanoTime();
        HttpURLConnection c=connect.open(url);
        try {
            hook.track(c);
            c.setConnectTimeout(1800);
            c.setReadTimeout(1800);
            c.setInstanceFollowRedirects(false);
            c.setRequestProperty("Range","bytes=0-"+(SAMPLE-1));
            c.setRequestProperty("Accept-Encoding","identity");
            if(hook.cancelled() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
            if(c.getResponseCode()!=206 || !SegmentedRangeDownloader.safeMediaHeaders(c)
                    || c.getContentLengthLong()!=SAMPLE)return null;
            String range=c.getHeaderField("Content-Range");
            String head="bytes 0-"+(SAMPLE-1)+"/";
            if(range==null || !range.startsWith(head))return null;
            long size;
            try {size=Long.parseLong(range.substring(head.length()));}catch(NumberFormatException invalid){return null;}
            if(size<SAMPLE)return null;
            java.security.MessageDigest hash=RangeFile.digest();
            long bodyStart=System.nanoTime();
            try(InputStream in=c.getInputStream()){
                byte[] buf=new byte[32768];
                for(int left=SAMPLE;left>0;){
                    if(hook.cancelled() || Thread.currentThread().isInterrupted() || System.nanoTime()>=deadline)return null;
                    int n=in.read(buf,0,Math.min(left,buf.length));
                    if(n<0)return null;
                    hash.update(buf,0,n);
                    left-=n;
                }
            }
            return new Sample(url,c.getHeaderField("ETag"),size,System.nanoTime()-start,System.nanoTime()-bodyStart,hash.digest());
        } finally {hook.untrack(c);c.disconnect();}
    }

    static Routes rank(List<String> all,Connect connect,RangeFile.Hook hook,String savedTag)throws InterruptedIOException {
        if(all.size()<2)return new Routes(all,Collections.emptyList());
        ExecutorService pool=Executors.newFixedThreadPool(Math.min(DEFAULT_MAX_CANDIDATES,all.size()),r->{
            Thread t=new Thread(r,"cdn-sample");t.setDaemon(true);return t;
        });
        CompletionService<Sample> results=new ExecutorCompletionService<>(pool);
        List<Sample> samples=new ArrayList<>();
        long deadline=System.nanoTime()+2500000000L;
        try{
            for(String url:all)results.submit(()->sample(url,connect,hook,deadline));
            long until=deadline;
            for(int i=0;i<all.size();i++){
                if(hook.cancelled())throw new InterruptedIOException();
                Future<Sample> ready=results.poll(Math.max(0,until-System.nanoTime()),TimeUnit.NANOSECONDS);
                if(ready==null)break;
                try{
                    Sample s=ready.get();
                    if(s!=null){
                        samples.add(s);
                        if(RangeFile.strongTag(s.tag) && (savedTag==null || savedTag.equals(s.tag)))until=Math.min(until,System.nanoTime()+400000000L);
                    }
                }catch(ExecutionException ignored){ /* optional sampling never removes a fallback */ }
            }
        }catch(InterruptedException stop){
            Thread.currentThread().interrupt();throw new InterruptedIOException();
        }finally{pool.shutdownNow();}
        if(hook.cancelled())throw new InterruptedIOException();
        if(savedTag!=null)samples.removeIf(s->!savedTag.equals(s.tag));
        return new Routes(all,samples);
    }

    static final class Routes {
        final List<String> ordered;
        final Sample best,spare;
        private long last=-1,offset;
        private double peak;
        private int slow;
        private volatile boolean switched,rejected;

        Routes(List<String> all,List<Sample> results){
            List<Sample> valid=new ArrayList<>(results);
            java.util.Set<String> conflicting=new java.util.HashSet<>();
            for(Sample s:results)if(s.url.equals(all.get(0))) {
                for(Sample other:results)if(!s.sameBytes(other))conflicting.add(other.url);
                valid.removeIf(other->!s.sameBytes(other));
            }
            valid.sort(Comparator.comparingLong(s->s.cost));
            // A brief burst on a non-resumable node can beat a full TLS handshake
            // on a range-capable CDN. For large tracks compare against a bounded
            // three-lane budget, not the cost of just one connection.
            if(!valid.isEmpty() && valid.get(0).size>=64L*1024*1024 && !RangeFile.strongTag(valid.get(0).tag)){
                Sample first=valid.get(0);
                for(int i=1;i<valid.size();i++){
                    Sample candidate=valid.get(i);
                    if(candidate.cost>first.cost*3)break;
                    if(first.sameBytes(candidate) && RangeFile.strongTag(candidate.tag)){
                        valid.add(0,valid.remove(i));break;
                    }
                }
            }
            // Near ties favor a resumable route with a verified spare, then
            // the original node. Do not move an existing transfer for noise.
            if(!valid.isEmpty()){
                long maxCost=valid.get(0).cost*5/4;
                Sample choice=valid.get(0);
                int priority=-1;
                for(Sample s:valid){
                    if(s.cost>maxCost)break;
                    int score=s.url.equals(all.get(0))?1:0;
                    if(RangeFile.strongTag(s.tag)){
                        score+=2;
                        for(Sample peer:valid)if(s!=peer && s.sameBytes(peer) && s.tag.equals(peer.tag)){
                            score+=2;break;
                        }
                    }
                    if(score>priority){priority=score;choice=s;}
                }
                valid.remove(choice);
                valid.add(0,choice);
            }
            best=valid.isEmpty()?null:valid.get(0);
            Sample backup=null;
            LinkedHashSet<String> order=new LinkedHashSet<>();
            for(Sample s:valid){
                order.add(s.url);
                if(backup==null && s!=best && best.sameBytes(s) && RangeFile.strongTag(best.tag)
                    && best.tag.equals(s.tag))backup=s;
            }
            for(String url:all)if(!conflicting.contains(url))order.add(url);
            ordered=new ArrayList<>(order);
            spare=backup;
        }

        SegmentedRangeDownloader.Probe probe(){
            return best!=null && RangeFile.strongTag(best.tag) && best.size>=SegmentedRangeDownloader.MIN_TOTAL_BYTES
                ?new SegmentedRangeDownloader.Probe(best.tag,best.size):null;
        }

        // Only future ranges move. In-flight writes, checkpoint ownership and
        // digest state remain untouched. One trial per track avoids oscillation.
        boolean observe(long bytes,long total,long nowMs){
            if(spare==null || switched || rejected || total!=best.size || total-bytes<8L*1024*1024)return false;
            if(last<0 || bytes<offset){last=nowMs;offset=bytes;slow=0;return false;}
            long elapsed=nowMs-last;
            if(elapsed<1500)return false;
            double speed=(bytes-offset)*1000.0/elapsed;
            last=nowMs;offset=bytes;
            double sampleRate=SAMPLE*1e9/spare.nanos;
            boolean poor=speed<Math.max(peak*.45,2.5*1024*1024) && (speed<peak*.45 || sampleRate>speed*1.25);
            peak=Math.max(speed,peak*.95);
            slow=poor?slow+1:0;
            if(slow<3)return false;
            switched=true;
            return true;
        }
        String alternate(String tag,long total){
            return switched && !rejected && best.size==total && best.tag.equals(tag)?spare.url:null;
        }
        void reject(){rejected=true;}
    }


    interface Fetch { void run(String url, int index) throws IOException; }

    static void fetch(List<String> urls, Fetch fetch) throws IOException {
        if (urls.isEmpty()) throw new RangeFile.Invalid();
        for (int i = 0; i < urls.size(); i++) {
            try {
                fetch.run(urls.get(i), i);
                return;
            } catch (IOException e) {
                if (i + 1 == urls.size() || !retryableNodeError(e)) throw e;
            }
        }
    }

    static boolean retryableNodeError(IOException e) {
        if (e == null || RangeFile.isLowSpace(e)) return false;
        if (e instanceof InterruptedIOException) return e instanceof java.net.SocketTimeoutException;
        if (e instanceof RangeFile.HttpStatusException) {
            int code = ((RangeFile.HttpStatusException) e).status;
            return code == 403 || code == 404 || code == 410 || code == 412 || code == 408 || code == 429
                    || (code >= 500 && code <= 599);
        }
        // Plain EOF / socket IO failures may be specific to one PCDN node; policy Invalid is not.
        return !(e instanceof RangeFile.Invalid);
    }
}
