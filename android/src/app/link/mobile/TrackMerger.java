package app.link.mobile;

import java.io.File;
import java.io.IOException;
import java.io.InterruptedIOException;
import android.media.MediaExtractor;
import android.media.MediaFormat;

/** One output and the same publication policy for both muxers. */
final class TrackMerger {
    private TrackMerger() {}
    private static void check(JoinTracks.StopCheck stop)throws InterruptedIOException {
        if(stop.stopped() || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
    }
    static boolean merge(File video, File audio, File output, JoinTracks.StopCheck stop,
                         FastMp4.Progress progress)throws IOException {
        check(stop);
        if(output.getCanonicalFile().equals(video.getCanonicalFile()) ||
           output.getCanonicalFile().equals(audio.getCanonicalFile()))throw new IOException("Invalid mux target");
        boolean complete=false;
        try {
            long[] expected=FastMp4.write(video,audio,output,stop::stopped,progress);
            check(stop);
            try {
                validate(video,audio,output,expected);
                check(stop);
                complete=true;
                return true;
            } catch (InterruptedIOException cancelled) {
                throw cancelled;
            } catch (IOException | RuntimeException invalid) {
                // Retry with the system muxer.
            }
            check(stop);
        } catch(FastMp4.Unsupported unsupported) {
            // Retry with the system muxer.
        } finally {
            if (!complete && output.exists() && !output.delete())throw new IOException("Cannot reset mux staging file");
        }
        check(stop);
        if(progress!=null)progress.update(-2);
        JoinTracks.join(video,audio,output,stop);
        return false;
    }

    private static long duration(MediaExtractor e,int track)throws IOException {
        MediaFormat f=e.getTrackFormat(track);
        if(!f.containsKey(MediaFormat.KEY_DURATION))throw new IOException("Missing duration");
        long us=f.getLong(MediaFormat.KEY_DURATION);
        if(us<=0)throw new IOException("Empty track");
        return us;
    }
    private static long source(File path,String mime,long expected)throws IOException {
        MediaExtractor e=new MediaExtractor();
        try {
            e.setDataSource(path.getPath());
            if(e.getTrackCount()!=1)throw new IOException("Unexpected input tracks");
            MediaFormat f=e.getTrackFormat(JoinTracks.find(e,mime));
            long us=f.containsKey(MediaFormat.KEY_DURATION)?f.getLong(MediaFormat.KEY_DURATION):0;
            // Empty initialization segments can omit duration. Use the verified sample timeline.
            return us>0?us:expected;
        } finally { e.release(); }
    }
    static void validate(File video,File audio,File output,long[] expected)throws IOException {
        try(java.io.FileInputStream in=new java.io.FileInputStream(output)) {
            validate(video,audio,in.getFD(),expected);
        }
    }
    static void validate(File video,File audio,java.io.FileDescriptor output,long[] expected)throws IOException {
        MediaExtractor e=new MediaExtractor();
        try {
            e.setDataSource(output);
            if(e.getTrackCount()!=2)throw new IOException("Missing output track");
            int ai=JoinTracks.find(e,"audio/mp4a-latm"),vi=1-ai;
            String mime=e.getTrackFormat(vi).getString(MediaFormat.KEY_MIME);
            if(!"video/avc".equals(mime) && !"video/hevc".equals(mime))throw new IOException("Unexpected video format");
            long v=duration(e,vi),a=duration(e,ai);
            if(!JoinTracks.durationsMatch(source(video,mime,expected[0]),source(audio,"audio/mp4a-latm",expected[1]),v,a))
                throw new IOException("Track duration mismatch");
            for(int track:new int[]{vi,ai}) {
                e.selectTrack(track);
                e.seekTo(0,MediaExtractor.SEEK_TO_PREVIOUS_SYNC);
                if(e.getSampleSize()<=0)throw new IOException("Empty output");
                e.seekTo(Math.max(0,(track==vi?v:a)-100000),MediaExtractor.SEEK_TO_PREVIOUS_SYNC);
                if(e.getSampleSize()<=0)throw new IOException("Output not seekable");
                e.unselectTrack(track);
            }
        } finally {e.release();}
    }
}
