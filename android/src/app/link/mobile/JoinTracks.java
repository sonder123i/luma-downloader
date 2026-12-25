package app.link.mobile;

import android.media.*;
import java.io.*;
import java.nio.ByteBuffer;

final class JoinTracks {
    interface StopCheck { boolean stopped(); }

    // Only inspect our newly created MP4. Never search for strings in sample data.
    private static long child(RandomAccessFile in,long start,long end,int type)throws IOException {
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
    private static long value(RandomAccessFile in,long at)throws IOException {
        in.seek(at);
        return Integer.toUnsignedLong(in.readInt());
    }
    private static long box(RandomAccessFile in,long parent,int type)throws IOException {
        return parent<0?-1:child(in,parent+8,parent+value(in,parent),type);
    }
    private static void alignVideoEdit(File target,long expectedUs)throws IOException {
        // Android 11 can write a single full-duration video edit whose start
        // precedes the first composition time. Players then discard trailing
        // B-frames. Match the edit to the first presented video sample only
        // when the edit spans our complete track and clips its last sample.
        try(RandomAccessFile f=new RandomAccessFile(target,"rw")) {
            long moov=child(f,0,f.length(),0x6d6f6f76);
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
    private static long trackDurationUs(MediaExtractor reader,int index) {
        MediaFormat format=reader.getTrackFormat(index);
        if(format.containsKey(MediaFormat.KEY_DURATION))return format.getLong(MediaFormat.KEY_DURATION);
        long last=-1;
        reader.selectTrack(index);
        try {
            while(reader.getSampleSize()>0) {
                last=Math.max(last,reader.getSampleTime());
                reader.advance();
            }
        } finally {reader.unselectTrack(index);}
        return last+33333L;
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
            long srcVideoUs=trackDurationUs(v,vi),srcAudioUs=trackDurationUs(a,ai);
            v.selectTrack(vi);a.selectTrack(ai);
            // AAC priming (encoder-delay) commonly gives the first audio sample a small negative PTS;
            // a negative timestamp is a valid sample, whereas sampleSize<=0 marks EOF. Never treat negative PTS as empty.
            if(v.getSampleSize()<=0 || a.getSampleSize()<=0)throw new IOException("Empty track");
            long first=Math.max(0L,v.getSampleTime());
            MediaMuxer mux=new MediaMuxer(target.getPath(),MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4);
            try {
                int videoOut=mux.addTrack(v.getTrackFormat(vi)),audioOut=mux.addTrack(a.getTrackFormat(ai));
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
                    info.set(0,size,r.getSampleTime(),flags);
                    if(useVideo) {
                        long pts=info.presentationTimeUs;
                        if(pts>latest){previous=latest;latest=pts;}
                        else if(pts<latest && pts>previous)previous=pts;
                    }
                    mux.writeSampleData(useVideo?videoOut:audioOut,data,info);
                    r.advance();
                }
                // B-frames can make the last decoded sample earlier than the
                // final presentation timestamp. Explicitly finish the timeline.
                if(previous>=0) {
                    duration=latest+(latest-previous)-first;
                    info.set(0,0,latest+(latest-previous),MediaCodec.BUFFER_FLAG_END_OF_STREAM);
                    mux.writeSampleData(videoOut,data,info);
                }
                mux.stop();
            } finally {mux.release();}
            if(duration>0)alignVideoEdit(target,duration);
            MediaExtractor check=new MediaExtractor();
            try {
                check.setDataSource(target.getPath());
                int cvi=findVideoTrack(check),cai=find(check,"audio/mp4a-latm");
                long outVideoUs=trackDurationUs(check,cvi),outAudioUs=trackDurationUs(check,cai);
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
