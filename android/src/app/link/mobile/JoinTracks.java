package app.link.mobile;

import android.media.*;
import java.io.*;
import java.nio.ByteBuffer;

final class JoinTracks {
    interface StopCheck { boolean stopped(); }

    // Only inspect our newly created MP4. Never search for strings in sample data.
    static long child(RandomAccessFile in,long start,long end,int type)throws IOException {
        for(long pos=start;pos<=end-8;) {
            in.seek(pos);
            long size=Integer.toUnsignedLong(in.readInt());
            int kind=in.readInt();
            if(size==1) {
                if(end-pos<16)return -1;
                size=in.readLong();
                if(size<16 || kind==type)return -1;
            }
            if(size<8 || size>end-pos)return -1;
            if(kind==type)return pos;
            pos+=size;
        }
        return -1;
    }
    static long value(RandomAccessFile in,long at)throws IOException {
        in.seek(at);
        return Integer.toUnsignedLong(in.readInt());
    }
    static long box(RandomAccessFile in,long parent,int type)throws IOException {
        return parent<0?-1:child(in,parent+8,parent+value(in,parent),type);
    }
    static void alignVideoEdit(File target,long expectedUs)throws IOException {
        // Android 11 can write a single full-duration video edit whose start
        // precedes the first composition time. Players then discard trailing
        // B-frames. Match the edit to the first presented video sample only
        // when the edit spans our complete track and clips its last sample.
        try(RandomAccessFile f=new RandomAccessFile(target,"rw")) {
            long moov=child(f,0,f.length(),0x6d6f6f76);
            if(moov<0)throw new IOException("Missing or truncated moov box");
            long mvhd=box(f,moov,0x6d766864);
            long trak=box(f,moov,0x7472616b);
            long mdia=box(f,trak,0x6d646961),hdlr=box(f,mdia,0x68646c72);
            long mdhd=box(f,mdia,0x6d646864);
            long elst=box(f,box(f,trak,0x65647473),0x656c7374);
            long stbl=box(f,box(f,mdia,0x6d696e66),0x7374626c);
            long ctts=box(f,stbl,0x63747473);
            if(mvhd<0 || hdlr<0 || mdhd<0 || elst<0 || ctts<0 || value(f,hdlr+16)!=0x76696465
                    || value(f,mvhd+8)!=0 || value(f,mdhd+8)!=0 || value(f,ctts+8)!=0
                    || value(f,ctts)<24 || value(f,ctts+12)<1 || value(f,elst)!=28
                    || value(f,elst+8)!=0 || value(f,elst+12)!=1 || value(f,elst+24)!=65536)return;
            long movieScale=value(f,mvhd+20),trackScale=value(f,mdhd+20);
            if(movieScale==0 || trackScale==0)return;
            double duration=value(f,elst+16)*1e6/movieScale;
            long first=value(f,ctts+20),start=value(f,elst+20);
            if(Math.abs(duration-expectedUs)>2000 || first<=start || first>Integer.MAX_VALUE
                    || first-start>trackScale || first-start<trackScale/1000)return;
            f.seek(elst+20);
            f.writeInt((int)first);
        }
    }
    static int find(MediaExtractor reader,String mime)throws IOException {
        for(int i=0;i<reader.getTrackCount();i++)
            if(mime.equals(reader.getTrackFormat(i).getString(MediaFormat.KEY_MIME)))return i;
        throw new IOException("Missing "+mime);
    }
    /**
     * A merged output must carry the full source duration of each track. Missing tail frames or
     * a cut-off audio tail fails closed instead of being reported as a successful merge.
     */
    static boolean durationsMatch(long srcVideoUs,long srcAudioUs,long outVideoUs,long outAudioUs) {
        if(srcVideoUs<=0 || srcAudioUs<=0 || outVideoUs<=0 || outAudioUs<=0)return false;
        // Encoder priming/padding and B-frame timeline offsets are fixed millisecond-scale constants, not
        // proportional to clip length. Cap tolerance at 1s so an hour-long clip missing even 2s of tail
        // audio or video is still rejected, and keep source-pair tolerance at a tight 500 ms.
        long tolerance=Math.min(1000000L,Math.max(250000L,srcVideoUs/1000L));
        long sourcePairTolerance=500000L;
        if(Math.abs(srcVideoUs-srcAudioUs)>sourcePairTolerance)return false;
        return Math.abs(outVideoUs-srcVideoUs)<=tolerance && Math.abs(outAudioUs-srcAudioUs)<=tolerance;
    }
    private static boolean alive(MediaExtractor reader) {
        try { return reader.getTrackCount()>0; } catch(IllegalStateException gone) { return false; }
    }
    /**
     * Duration of track {@code index} from a dedicated extractor when the container lacks
     * KEY_DURATION, so scanning to EOF never moves the merge reader's cursor away from sample 0.
     */
    private static long trackDurationUs(String path,String mime,int expectedIndex)throws IOException {
        MediaExtractor probe=new MediaExtractor();
        try {
            probe.setDataSource(path);
            int index=-1;
            for(int i=0;i<probe.getTrackCount();i++)
                if(mime.equals(probe.getTrackFormat(i).getString(MediaFormat.KEY_MIME))){index=i;break;}
            if(index<0 || (expectedIndex>=0 && index!=expectedIndex))throw new IOException("Missing track "+mime);
            MediaFormat format=probe.getTrackFormat(index);
            if(format.containsKey(MediaFormat.KEY_DURATION))return format.getLong(MediaFormat.KEY_DURATION);
            long last=-1,prev=-1,first=-1,samples=0;
            probe.selectTrack(index);
            while(probe.getSampleSize()>0) {
                long t=probe.getSampleTime();
                if(first<0 || t<first)first=t;
                if(t>last){prev=last;last=t;}
                samples++;
                probe.advance();
            }
            if(!alive(probe))throw new IOException("MediaExtractor died during duration scan");
            if(samples==0 || last<0)throw new IOException("No samples in track");
            long step=last>prev && prev>=0?last-prev:33333L;
            long from=first<0?0:first;
            return Math.max(0L,last-from)+step;
        } finally {probe.release();}
    }
    /** Public shared base from non-negative first timestamps only (negative AAC priming must not delay audio). */
    static long commonBase(long videoFirstUs,long audioFirstUs) {
        long best=-1;
        if(videoFirstUs>=0)best=videoFirstUs;
        if(audioFirstUs>=0 && (best<0 || audioFirstUs<best))best=audioFirstUs;
        return best<0?0L:best;
    }
    // Fragment boundaries can round the first AAC sample back one audio tick.
    // Android MPEG4Writer aborts the whole mux on even a 22 us regression.
    static long audioPts(long previous, long current, int sampleRate) throws IOException {
        if (previous == Long.MIN_VALUE) return current;
        // Android 12 MPEG4Writer may advance the previous timestamp by up to
        // 99 us while coalescing stts entries. Keep one audio tick beyond that
        // window and leave ordinary AAC frame intervals entirely unchanged.
        if (current > previous && current - previous >= 250L) return current;
        if (sampleRate < 8000 || sampleRate > 384000) throw new IOException("Invalid AAC sample rate");
        long tick = (1_000_000L + sampleRate - 1L) / sampleRate;
        if (current < previous - tick || previous > Long.MAX_VALUE - 250L)
            throw new IOException("Non-monotonic AAC timeline");
        return previous + 250L;
    }

    private static int findVideoTrack(MediaExtractor reader)throws IOException {
        for(int i=0;i<reader.getTrackCount();i++) {
            String mime=reader.getTrackFormat(i).getString(MediaFormat.KEY_MIME);
            if("video/avc".equals(mime) || "video/hevc".equals(mime))return i;
        }
        throw new IOException("Expected video/avc or video/hevc");
    }
    static void join(File video,File sound,File target)throws IOException {
        join(video,sound,target,()->false);
    }
    static void join(File video,File sound,File target,StopCheck stopCheck)throws IOException {
        MediaExtractor v=new MediaExtractor(), a=new MediaExtractor();
        long duration=0;
        boolean ok=false;
        try {
            v.setDataSource(video.getPath()); a.setDataSource(sound.getPath());
            int vi=findVideoTrack(v),ai=find(a,"audio/mp4a-latm");
            long srcVideoUs=trackDurationUs(video.getPath(),v.getTrackFormat(vi).getString(MediaFormat.KEY_MIME),vi);
            long srcAudioUs=trackDurationUs(sound.getPath(),"audio/mp4a-latm",ai);
            v.selectTrack(vi);a.selectTrack(ai);
            // AAC priming (encoder-delay) commonly gives the first audio sample a small negative PTS;
            // a negative timestamp is a valid sample, whereas sampleSize<=0 marks EOF. Never treat negative PTS as empty.
            if(v.getSampleSize()<=0 || a.getSampleSize()<=0)throw new IOException("Empty track");
            long base=commonBase(v.getSampleTime(),a.getSampleTime());
            MediaMuxer mux=new MediaMuxer(target.getPath(),MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4);
            try {
                MediaFormat af=a.getTrackFormat(ai);
                boolean adts=video.equals(sound) && af.containsKey(MediaFormat.KEY_IS_ADTS)
                        && af.getInteger(MediaFormat.KEY_IS_ADTS)==1;
                int hz=af.containsKey(MediaFormat.KEY_SAMPLE_RATE)?af.getInteger(MediaFormat.KEY_SAMPLE_RATE):0;
                long lastAudioPts=Long.MIN_VALUE;
                long audioStart=a.getSampleTime()-base,frames=0;
                if(adts)af.setInteger(MediaFormat.KEY_IS_ADTS,0);
                int videoOut=mux.addTrack(v.getTrackFormat(vi)),audioOut=mux.addTrack(af);
                ByteBuffer data=ByteBuffer.allocateDirect(1024*1024);
                final int maxBuffer=8*1024*1024;
                MediaCodec.BufferInfo info=new MediaCodec.BufferInfo();
                long latest=-1,previous=-1;
                mux.start();
                while(v.getSampleSize()>0 || a.getSampleSize()>0) {
                    if((stopCheck!=null && stopCheck.stopped()) || Thread.currentThread().isInterrupted())
                        throw new InterruptedIOException();
                    boolean useVideo=a.getSampleSize()<=0 || (v.getSampleSize()>0 && v.getSampleTime()<=a.getSampleTime());
                    MediaExtractor r=useVideo?v:a;
                    long sampleSize=r.getSampleSize();
                    if(sampleSize>maxBuffer || (r.getSampleFlags()&MediaExtractor.SAMPLE_FLAG_ENCRYPTED)!=0)
                        throw new IOException("Unsupported sample");
                    if(sampleSize>data.capacity()) {
                        int cap=Math.min(maxBuffer,(int)Math.max(sampleSize,data.capacity()*2L));
                        data=ByteBuffer.allocateDirect(cap);
                    }
                    data.clear();
                    int size=r.readSampleData(data,0);
                    if(size<=0)throw new IOException("Invalid sample");
                    int flags=(r.getSampleFlags()&MediaExtractor.SAMPLE_FLAG_SYNC)!=0?MediaCodec.BUFFER_FLAG_KEY_FRAME:0;
                    // Keep negative AAC priming timestamps intact (MediaMuxer turns them into a skip-samples edit
                    // list); clamping them to 0 turns priming into an audible extra frame and shifts all audio.
                    long pts=r.getSampleTime()-base;
                    if (!useVideo && !adts) {
                        pts=audioPts(lastAudioPts,pts,hz);
                        lastAudioPts=pts;
                    }
                    info.set(0,size,pts,flags);
                    if(useVideo) {
                        if(pts>latest){previous=latest;latest=pts;}
                        else if(pts<latest && pts>previous)previous=pts;
                    }
                    if(adts && !useVideo) {
                        // Android TS extractors can group many ADTS frames under a single PES timestamp.
                        // MP4 requires one raw AAC-LC access unit per sample, without the ADTS header.
                        for(int off=0;off<size;) {
                            if(size-off<7 || (data.get(off)&255)!=255 || (data.get(off+1)&246)!=240
                                    || (data.get(off+2)&192)!=64 || (data.get(off+6)&3)!=0 || hz<=0)
                                throw new IOException("Unsupported ADTS frame");
                            int header=(data.get(off+1)&1)==1?7:9;
                            int len=((data.get(off+3)&3)<<11)|((data.get(off+4)&255)<<3)|((data.get(off+5)&224)>>5);
                            if(len<=header || len>size-off)throw new IOException("Truncated ADTS frame");
                            info.set(off+header,len-header,audioStart+frames*1024000000L/hz,MediaCodec.BUFFER_FLAG_KEY_FRAME);
                            mux.writeSampleData(audioOut,data,info);
                            frames++;
                            off+=len;
                        }
                    } else mux.writeSampleData(useVideo?videoOut:audioOut,data,info);
                    r.advance();
                }
                // The extractor service can die mid-read and surface as ordinary EOF; never save half a video.
                if(!alive(v) || !alive(a))throw new IOException("MediaExtractor died during merge");
                // Estimate full video duration from last presentation timestamps without writing a dummy EOS sample.
                if(previous>=0)duration=latest+(latest-previous);
                mux.stop();
            } finally {mux.release();}
            if(duration>0)alignVideoEdit(target,duration);
            MediaExtractor check=new MediaExtractor();
            try {
                check.setDataSource(target.getPath());
                if(!alive(check))throw new IOException("Output extractor unavailable");
                int cvi=findVideoTrack(check),cai=find(check,"audio/mp4a-latm");
                long outVideoUs=trackDurationUs(target.getPath(),check.getTrackFormat(cvi).getString(MediaFormat.KEY_MIME),cvi);
                long outAudioUs=trackDurationUs(target.getPath(),"audio/mp4a-latm",cai);
                if(!durationsMatch(srcVideoUs,srcAudioUs,outVideoUs,outAudioUs))
                    throw new IOException("Merged duration mismatch: video "+outVideoUs+"/"+srcVideoUs
                        +" us, audio "+outAudioUs+"/"+srcAudioUs+" us");
            } finally {check.release();}
            ok=true;
        } catch(IllegalStateException | IllegalArgumentException e) {
            throw new IOException("Mux failed: "+e.getMessage(),e);
        } finally {
            v.release();a.release();
            if(!ok && target.exists())target.delete();
        }
    }
}
