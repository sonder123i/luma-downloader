package app.link.mobile;

import java.io.*;
import java.nio.ByteBuffer;
import java.util.*;
import java.util.function.BooleanSupplier;

/**
 * Lossless, bounded ISO BMFF remux for one local AVC/HEVC file and one local AAC
 * file. Unsupported layouts are delegated to the existing Android muxer.
 * No decoder, elementary-stream rewriting, external references or in-place edits.
 */
final class FastMp4 {
    private FastMp4() {}
    interface Progress { void update(int percent) throws IOException; }
    static final class Unsupported extends IOException {
        Unsupported() { super("Unsupported MP4 layout"); }
    }
    private static void need(boolean valid) throws Unsupported { if (!valid) throw new Unsupported(); }
    private static void poll(BooleanSupplier stop) throws InterruptedIOException {
        if (Thread.currentThread().isInterrupted() || stop.getAsBoolean()) throw new InterruptedIOException();
    }
    private static final int MAX_SAMPLES=650000, MAX_META=12<<20, MAX_CHUNK=4<<20;
    private static long u(int n) { return Integer.toUnsignedLong(n); }
    private static int tag(String s) {
        return s.charAt(0)<<24 | s.charAt(1)<<16 | s.charAt(2)<<8 | s.charAt(3);
    }
    private static byte[] box(String name, byte[]... parts) throws IOException {
        int n=8;
        for(byte[] p:parts) { need(p.length<=MAX_META-n); n+=p.length; }
        ByteBuffer b=ByteBuffer.allocate(n).putInt(n).putInt(tag(name));
        for(byte[] p:parts)b.put(p);
        return b.array();
    }
    private static byte[] ints(int... words) {
        ByteBuffer b=ByteBuffer.allocate(words.length*4);
        for(int i:words)b.putInt(i);
        return b.array();
    }
    private static final byte[] EMPTY=new byte[0];
    // Child views include their headers. No recursive descent on input-controlled depth.
    private static final class Boxes {
        final Map<Integer,ByteBuffer> byType=new HashMap<>();
        Boxes(ByteBuffer parent) throws IOException {
            for(int pos=8;pos<parent.limit();) {
                need(parent.limit()-pos>=8 && byType.size()<48);
                int n=parent.getInt(pos), type=parent.getInt(pos+4);
                need(n>=8 && n<=parent.limit()-pos);
                ByteBuffer part=parent.duplicate();
                part.position(pos); part.limit(pos+n);
                need(byType.put(type,part.slice())==null);
                pos+=n;
            }
        }
        boolean has(String name) {return byType.containsKey(tag(name));}
        ByteBuffer get(String name) throws IOException {
            ByteBuffer b=byType.get(tag(name));need(b!=null);return b.duplicate();
        }
        byte[] bytes(String name) throws IOException {
            ByteBuffer b=get(name);byte[] raw=new byte[b.remaining()];b.get(raw);return raw;
        }
        byte[] optional(String name)throws IOException {return has(name)?bytes(name):EMPTY;}
        void only(String... names) throws IOException {
            Set<Integer> allowed=new HashSet<>();
            for(String s:names)allowed.add(tag(s));
            need(allowed.containsAll(byType.keySet()));
        }
    }
    private static final class Span {
        final long src, timeUs;
        final int bytes, samples;
        long dst;
        Span(long src,long timeUs,int bytes,int samples) {
            this.src=src;this.timeUs=timeUs;this.bytes=bytes;this.samples=samples;
        }
    }
    private static final class Runs {
        final ByteArrayOutputStream data=new ByteArrayOutputStream();
        final DataOutputStream out=new DataOutputStream(data);
        int value,count;
        void add(int next)throws IOException {
            if(count>0 && value!=next)flush();
            value=next;count++;
        }
        void flush()throws IOException {
            if(count>0){out.writeInt(count);out.writeInt(value);count=0;}
        }
        byte[] table(String name,int version)throws IOException {
            flush();return box(name,ints(version<<24,data.size()/8),data.toByteArray());
        }
    }
    private static final class Track {
        final boolean video;
        final RandomAccessFile in;
        final List<Span> chunks=new ArrayList<>();
        final BooleanSupplier stop;
        Boxes moov,trak,mdia,minf,stbl;
        int scale,movieScale,trackId,samples,defaultDuration,defaultSize,defaultFlags;
        long ticks,mediaBytes,presentationMs,firstComposition;
        boolean fragmented,negativeCts,hasCts;
        final Runs times=new Runs(),offsets=new Runs();
        final ByteArrayOutputStream sizes=new ByteArrayOutputStream(),keys=new ByteArrayOutputStream();
        final DataOutputStream sz=new DataOutputStream(sizes),sync=new DataOutputStream(keys);
        long chunkStart,chunkTime;
        int chunkBytes,chunkSamples;
        Track(RandomAccessFile file,boolean video,BooleanSupplier stop)throws IOException {
            this(file,video,stop,null);
        }
        Track(RandomAccessFile file,boolean video,BooleanSupplier stop,Live live)throws IOException {
            this.in=file;this.video=video;this.stop=stop;
            long len=in.length(),plainStart=-1,plainEnd=0,fragment=-1;
            int boxCount=0;
            ByteBuffer pending=null;
            for(long pos=0;pos<len;) {
                poll(stop);need(++boxCount<60000 && len-pos>=8);
                if(live!=null)live.await(Math.min(pos+16,len));
                in.seek(pos);
                long n=u(in.readInt());int type=in.readInt(),header=8;
                if(n==1){n=in.readLong();header=16;}
                need(n>=header && n<=len-pos);
                if(type==tag("moov") || type==tag("moof")) {
                    need(header==8 && n<=MAX_META && pending==null);
                    if(live!=null)live.await(pos+n);
                    byte[] data=new byte[(int)n];in.seek(pos);in.readFully(data);
                    if(type==tag("moov")) {
                        need(moov==null);init(ByteBuffer.wrap(data));
                        if(live!=null)need(fragmented);
                    } else {
                        need(fragmented && plainStart<0 && n<=(1<<20));
                        pending=ByteBuffer.wrap(data);fragment=pos;
                    }
                } else if(type==tag("mdat")) {
                    if(pending!=null) {
                        if(live!=null)live.await(pos+n);
                        fragment(pending,fragment,pos+header,pos+n);pending=null;
                        if(live!=null) {
                            flush();
                            live.append(this,false);
                        }
                    } else {
                        need(plainStart<0 && !fragmented);plainStart=pos+header;plainEnd=pos+n;
                    }
                } else {
                    need(type==tag("ftyp") || type==tag("styp") || type==tag("sidx") ||
                         type==tag("free") || type==tag("skip") || type==tag("mfra") || type==tag("prft"));
                }
                pos+=n;
            }
            need(moov!=null && pending==null);
            if(!fragmented)plain(plainStart,plainEnd);
            flush();
            need(samples>0 && mediaBytes>0 && ticks>0 && ticks<=0xffffffffL);
            if(fragmented) {
                need(!video || keys.size()>0);
                if(presentationMs==0)presentationMs=Math.round(ticks*1000.0/scale);
            }
            need(Math.abs(ticks*1000.0/scale-presentationMs)<=500);
            need(presentationMs>0 && presentationMs<=86400000L);
        }
        void init(ByteBuffer b)throws IOException {
            moov=new Boxes(b);
            need(!moov.has("pssh") && !moov.has("cmov"));
            ByteBuffer mv=moov.get("mvhd");need(mv.get(8)==0 && mv.limit()==108);
            movieScale=mv.getInt(20);need(movieScale>0);
            trak=new Boxes(moov.get("trak"));trak.only("tkhd","edts","mdia","udta");
            ByteBuffer tk=trak.get("tkhd");need(tk.get(8)==0 && tk.limit()==92);
            trackId=tk.getInt(20);
            presentationMs=Math.round(u(tk.getInt(28))*1000.0/movieScale);
            mdia=new Boxes(trak.get("mdia"));
            need(mdia.get("hdlr").getInt(16)==tag(video?"vide":"soun"));
            ByteBuffer md=mdia.get("mdhd");need(md.get(8)==0 && md.limit()==32);
            scale=md.getInt(20);need(scale>0 && scale<=10000000);
            minf=new Boxes(mdia.get("minf"));
            ByteBuffer ref=new Boxes(minf.get("dinf")).get("dref");
            need(ref.limit()==28 && ref.getInt(12)==1 && ref.getInt(16)==12 &&
                 ref.getInt(20)==tag("url ") && ref.getInt(24)==1);
            stbl=new Boxes(minf.get("stbl"));
            stbl.only("stsd","stts","ctts","stss","stsz","stsc","stco","co64","sgpd","sbgp","sdtp");
            ByteBuffer desc=stbl.get("stsd");
            need(desc.getInt(12)==1 && desc.getInt(16)==desc.limit()-16 && desc.getShort(30)==1);
            int codec=desc.getInt(20);
            need(video?(codec==tag("avc1") || codec==tag("hvc1") || codec==tag("hev1")):codec==tag("mp4a"));
            fragmented=moov.has("mvex");
            if(fragmented) {
                need(stbl.get("stsz").getInt(16)==0 && stbl.get("stts").getInt(12)==0);
                ByteBuffer t=new Boxes(moov.get("mvex")).get("trex");
                need(t.getInt(12)==trackId && t.getInt(16)==1);
                defaultDuration=t.getInt(20);defaultSize=t.getInt(24);defaultFlags=t.getInt(28);
            }
        }
        void flush()throws IOException {
            if(chunkSamples==0)return;
            need(chunks.size()<50000);
            chunks.add(new Span(chunkStart,chunkTime,chunkBytes,chunkSamples));
            chunkSamples=chunkBytes=0;
        }
        void sample(long pos,int bytes,int duration)throws IOException {
            need(bytes>0 && bytes<=8*1024*1024 && duration>0 && ++samples<=MAX_SAMPLES);
            if((samples&4095)==0)poll(stop);
            long time=ticks*1000000L/scale;
            if(chunkSamples>0 && (pos!=chunkStart+chunkBytes || time-chunkTime>=500000 ||
                    chunkBytes+bytes>MAX_CHUNK))flush();
            if(chunkSamples==0){chunkStart=pos;chunkTime=time;}
            chunkSamples++;chunkBytes+=bytes;mediaBytes+=bytes;ticks+=duration;
            need(ticks<=0xffffffffL);
        }
        void plain(long start,long end)throws IOException {
            need(start>=0 && presentationMs>0);
            ByteBuffer sizes=stbl.get("stsz"), times=stbl.get("stts"), map=stbl.get("stsc");
            int n=sizes.getInt(16),fixed=sizes.getInt(12);
            need(n>0 && n<=MAX_SAMPLES && sizes.limit()==20+(fixed==0?4*n:0));
            boolean wide=stbl.has("co64");
            need(wide!=stbl.has("stco"));
            ByteBuffer index=stbl.get(wide?"co64":"stco");
            int count=index.getInt(12),ranges=map.getInt(12),runs=times.getInt(12);
            need(count>0 && count<=n && index.limit()==16+count*(wide?8:4));
            need(ranges>0 && ranges<=count && map.limit()==16+12*ranges && map.getInt(16)==1);
            need(runs>0 && runs<=n && times.limit()==16+8*runs);
            int range=0,run=0,left=0,delta=0;
            long pos=start;
            for(int chunk=1;chunk<=count;chunk++) {
                if(range+1<ranges && map.getInt(16+12*(range+1))==chunk)range++;
                int length=map.getInt(20+12*range);
                need(length>0 && length<=n-samples && map.getInt(24+12*range)==1);
                long offset=wide?index.getLong(16+8*(chunk-1)):u(index.getInt(16+4*(chunk-1)));
                need(pos==offset);
                for(int i=0;i<length;i++) {
                    if(left==0) {
                        need(run<runs);
                        left=times.getInt(16+8*run);delta=times.getInt(20+8*run);run++;
                        need(left>0);
                    }
                    int bytes=fixed==0?sizes.getInt(20+4*samples):fixed;
                    sample(pos,bytes,delta);left--;pos+=bytes;
                }
            }
            need(range+1==ranges && samples==n && pos==end && left==0 && run==runs);
            need(ticks==u(mdia.get("mdhd").getInt(24)));
            if(stbl.has("ctts")) {
                ByteBuffer ct=stbl.get("ctts");
                int entries=ct.getInt(12);
                need(entries>0 && entries<=n && ct.limit()==16+8*entries);
                long total=0;
                for(int i=0;i<entries;i++){int num=ct.getInt(16+8*i);need(num>0);total+=num;}
                need(total==n);
            }
            if(stbl.has("stss")) {
                ByteBuffer k=stbl.get("stss");
                int entries=k.getInt(12),last=0;
                need(entries>0 && entries<=n && k.limit()==16+4*entries);
                for(int i=0;i<entries;i++){int key=k.getInt(16+4*i);need(key>last && key<=n);last=key;}
            }
        }
        void fragment(ByteBuffer b,long moof,long start,long end)throws IOException {
            Boxes mf=new Boxes(b);
            mf.only("mfhd","traf","prft");
            Boxes traf=new Boxes(mf.get("traf"));
            traf.only("tfhd","tfdt","trun");
            ByteBuffer h=traf.get("tfhd");h.position(8);
            int f=h.getInt();need((f&~0x2003b)==0 && h.getInt()==trackId);
            long base=(f&1)!=0?h.getLong():moof;
            if((f&2)!=0)need(h.getInt()==1);
            int dur=(f&8)!=0?h.getInt():defaultDuration;
            int size=(f&16)!=0?h.getInt():defaultSize;
            int flags=(f&32)!=0?h.getInt():defaultFlags;
            need(!h.hasRemaining());
            ByteBuffer tfdt=traf.get("tfdt");
            need(tfdt.get(8)==0 || tfdt.get(8)==1);
            long decode=tfdt.get(8)==1?tfdt.getLong(12):u(tfdt.getInt(12));
            need(decode==ticks);
            ByteBuffer t=traf.get("trun");t.position(8);
            int fmt=t.getInt(),n=t.getInt();
            need(n>0 && n<=MAX_SAMPLES-samples && (fmt&~0x1000f05)==0);
            long pos=base+((fmt&1)!=0?t.getInt():0);
            need(pos==start && base>=0 && base<=in.length());
            int first=(fmt&4)!=0?t.getInt():flags;
            for(int i=0;i<n;i++) {
                int d=(fmt&256)!=0?t.getInt():dur;
                int len=(fmt&512)!=0?t.getInt():size;
                int attr=(fmt&1024)!=0?t.getInt():(i==0?first:flags);
                int cts=(fmt&2048)!=0?t.getInt():0;
                need(cts>=0 || (fmt>>>24)==1);
                need(Math.abs((long)cts)<=10L*scale);
                if(samples==0)firstComposition=cts;
                sample(pos,len,d);pos+=len;
                sz.writeInt(len);times.add(d);offsets.add(cts);
                hasCts|=cts!=0;negativeCts|=cts<0;
                if(video && (attr&0x10000)==0 && ((attr>>>24)&3)!=1)sync.writeInt(samples);
            }
            need(!t.hasRemaining() && pos==end);
            if(video)need(keys.size()>0);
        }
        byte[] edits()throws IOException {
            if(!trak.has("edts"))return EMPTY;
            byte[] list=new Boxes(trak.get("edts")).bytes("elst");
            ByteBuffer b=ByteBuffer.wrap(list);
            need(list.length==28 && b.getInt(8)==0 && b.getInt(12)==1 &&
                 b.getInt(20)>=0 && b.getInt(24)==65536);
            long length=Math.round(u(b.getInt(16))*1000.0/movieScale);
            // DASH initialization segments can leave the sole edit open-ended.
            // Resolve only an edit beginning at the first presentation timestamp.
            // Keep media_time intact so B-frame delay does not shift A/V sync.
            if(fragmented && b.getInt(16)==0) {
                need(b.getInt(20)==firstComposition && firstComposition<=scale);
                need(Math.abs(ticks*1000.0/scale-presentationMs)<=2);
                if(firstComposition==0)return EMPTY; // no-op edit, avoid rounding AAC to milliseconds
            } else need(Math.abs(length-presentationMs)<=1);
            b.putInt(16,(int)presentationMs);
            return box("edts",list);
        }
        byte[] build(long shift)throws IOException {
            ByteBuffer co=ByteBuffer.allocate(8+8*chunks.size()).putInt(0).putInt(chunks.size());
            ByteBuffer sc=ByteBuffer.allocate(8+12*chunks.size()).putInt(0).putInt(0);
            int last=0,entries=0;
            for(int i=0;i<chunks.size();i++) {
                Span span=chunks.get(i);co.putLong(span.dst+shift);
                if(last!=span.samples) {
                    last=span.samples;entries++;
                    sc.putInt(i+1).putInt(last).putInt(1);
                }
            }
            sc.putInt(4,entries);
            byte[] stts,ctts,stss,stsz;
            if(fragmented) {
                stts=times.table("stts",0);
                ctts=hasCts?offsets.table("ctts",negativeCts?1:0):EMPTY;
                stss=video?box("stss",ints(0,keys.size()/4),keys.toByteArray()):EMPTY;
                stsz=box("stsz",ints(0,0,samples),sizes.toByteArray());
            } else {
                stts=stbl.bytes("stts");ctts=stbl.optional("ctts");
                stss=stbl.optional("stss");stsz=stbl.bytes("stsz");
            }
            byte[] table=box("stbl",stbl.bytes("stsd"),stts,ctts,stss,
                    box("stsc",Arrays.copyOf(sc.array(),sc.position())),stsz,box("co64",co.array()),
                    stbl.optional("sgpd"),stbl.optional("sbgp"),stbl.optional("sdtp"));
            byte[] mediaInfo=box("minf",minf.bytes(video?"vmhd":"smhd"),minf.bytes("dinf"),table);
            byte[] md=mdia.bytes("mdhd");ByteBuffer.wrap(md).putInt(24,(int)ticks);
            byte[] tk=trak.bytes("tkhd");ByteBuffer.wrap(tk).putInt(20,video?1:2).putInt(28,(int)presentationMs);
            return box("trak",tk,edits(),box("mdia",md,mdia.bytes("hdlr"),mediaInfo));
        }
    }
    // A complete fragment becomes one mdat. co64 indexes the interleaved data;
    // the final moov is appended only after every sample and timestamp is known.
    private static final class Live {
        final java.util.function.LongSupplier ready;
        final Track audio;
        final BooleanSupplier stop;
        final OutputStream out;
        final byte[] buffer=new byte[256*1024];
        int iv,ia;
        long written,payload;
        Live(java.util.function.LongSupplier ready,Track audio,BooleanSupplier stop,OutputStream out) {
            this.ready=ready;this.audio=audio;this.stop=stop;this.out=out;
        }
        void await(long end)throws IOException {
            while(ready.getAsLong()<end) {
                poll(stop);
                try {Thread.sleep(35);}
                catch(InterruptedException e) {Thread.currentThread().interrupt();throw new InterruptedIOException();}
            }
            poll(stop);
        }
        void append(Track v,boolean finish)throws IOException {
            long boundary=v.ticks*1000000L/v.scale;
            int end=ia;
            long bytes=0;
            while(end<audio.chunks.size() && (finish || audio.chunks.get(end).timeUs<boundary))
                bytes+=audio.chunks.get(end++).bytes;
            for(int i=iv;i<v.chunks.size();i++)bytes+=v.chunks.get(i).bytes;
            if(bytes==0)return;
            need(bytes<=0xffffffffL-8);
            out.write(ints((int)(8+bytes),tag("mdat")));
            written+=8;
            long begin=written;
            while(iv<v.chunks.size() || ia<end) {
                boolean video=ia==end || next(v,audio,iv,ia);
                Span span=video?v.chunks.get(iv++):audio.chunks.get(ia++);
                RandomAccessFile in=video?v.in:audio.in;
                span.dst=written;
                if(in.getFilePointer()!=span.src)in.seek(span.src);
                for(int left=span.bytes;left>0;) {
                    poll(stop);
                    int n=Math.min(left,buffer.length);
                    in.readFully(buffer,0,n);
                    out.write(buffer,0,n);
                    left-=n;
                    written+=n;
                }
            }
            need(written-begin==bytes);
            payload+=bytes;
        }
    }

    static long[] stream(File v,File a,OutputStream sink,java.util.function.LongSupplier ready,
                         BooleanSupplier stop)throws IOException {
        Runtime runtime=Runtime.getRuntime();
        need(runtime.maxMemory()-runtime.totalMemory()+runtime.freeMemory()>96L*1024*1024);
        try(RandomAccessFile vi=new RandomAccessFile(v,"r");RandomAccessFile ai=new RandomAccessFile(a,"r")) {
            Track audio=new Track(ai,false,stop);
            BufferedOutputStream out=new BufferedOutputStream(sink,512*1024);
            Live live=new Live(ready,audio,stop,out);
            byte[] ftyp=box("ftyp",ints(tag("isom"),512,tag("isom"),tag("iso6"),tag("mp41")));
            out.write(ftyp);
            live.written=ftyp.length;
            Track video=new Track(vi,true,stop,live);
            need(Math.abs(video.presentationMs-audio.presentationMs)<=500);
            live.append(video,true);
            need(live.payload==video.mediaBytes+audio.mediaBytes);
            byte[] moov=movie(video,audio,0);
            poll(stop);
            out.write(moov);
            out.flush();
            return new long[]{video.presentationMs*1000,audio.presentationMs*1000,live.written+moov.length};
        } catch(IndexOutOfBoundsException | java.nio.BufferUnderflowException | IllegalArgumentException | EOFException invalid) {
            throw new Unsupported();
        }
    }

    private static byte[] movie(Track video,Track audio,long shift)throws IOException {
        byte[] mv=video.moov.bytes("mvhd");
        ByteBuffer.wrap(mv).putInt(20,1000).putInt(24,(int)Math.max(video.presentationMs,audio.presentationMs)).putInt(104,3);
        return box("moov",mv,video.build(shift),audio.build(shift));
    }
    static long[] write(File v,File a,File target,BooleanSupplier stop,Progress progress)throws IOException {
        return emit(v,a,target,null,stop,progress);
    }
    // The publication transaction owns the stream and its digest. Never close it here.
    static long[] writeTo(File v,File a,OutputStream sink,BooleanSupplier stop,Progress progress)throws IOException {
        return emit(v,a,null,Objects.requireNonNull(sink),stop,progress);
    }
    private static long[] emit(File v,File a,File target,OutputStream sink,BooleanSupplier stop,Progress progress)throws IOException {
        Runtime runtime=Runtime.getRuntime();
        need(runtime.maxMemory()-runtime.totalMemory()+runtime.freeMemory()>96L*1024*1024);
        need(!v.equals(a) && !v.equals(target) && !a.equals(target));
        try(RandomAccessFile vi=new RandomAccessFile(v,"r");RandomAccessFile ai=new RandomAccessFile(a,"r")) {
            Track video=new Track(vi,true,stop),audio=new Track(ai,false,stop);
            need(Math.abs(video.presentationMs-audio.presentationMs)<=500);
            int iv=0,ia=0;long count=0;
            while(iv<video.chunks.size() || ia<audio.chunks.size()) {
                Span span=next(video,audio,iv,ia)?video.chunks.get(iv++):audio.chunks.get(ia++);
                span.dst=count;count+=span.bytes;
            }
            need(count==video.mediaBytes+audio.mediaBytes);
            byte[] ftyp=box("ftyp",ints(tag("isom"),512,tag("isom"),tag("iso6"),tag("mp41")));
            int length=movie(video,audio,0).length;
            long shift=ftyp.length+length+16L;
            byte[] moov=movie(video,audio,shift);
            need(moov.length==length);
            poll(stop);
            try(FileOutputStream local=target==null?null:new FileOutputStream(target)) {
                OutputStream out=local!=null?local:new BufferedOutputStream(sink,512*1024);
                out.write(ftyp);out.write(moov);
                out.write(ByteBuffer.allocate(16).putInt(1).putInt(tag("mdat")).putLong(count+16).array());
                byte[] buffer=new byte[512*1024];
                iv=ia=0;long copied=0,last=System.nanoTime();
                while(iv<video.chunks.size() || ia<audio.chunks.size()) {
                    boolean isVideo=next(video,audio,iv,ia);
                    Span span=isVideo?video.chunks.get(iv++):audio.chunks.get(ia++);
                    RandomAccessFile in=isVideo?vi:ai;
                    if(in.getFilePointer()!=span.src)in.seek(span.src);
                    for(int remaining=span.bytes;remaining>0;) {
                        poll(stop);
                        int n=Math.min(buffer.length,remaining);
                        in.readFully(buffer,0,n);out.write(buffer,0,n);remaining-=n;copied+=n;
                        if(progress!=null && System.nanoTime()-last>=800000000L) {
                            progress.update((int)Math.min(99,copied*100/count));last=System.nanoTime();
                        }
                    }
                }
                need(copied==count);
                out.flush();
                if(local!=null) {
                    need(local.getChannel().position()==shift+count);
                    local.getFD().sync();
                }
            }
            return new long[]{video.presentationMs*1000,audio.presentationMs*1000,shift+count};
        } catch(IndexOutOfBoundsException | java.nio.BufferUnderflowException | IllegalArgumentException | EOFException invalid) {
            throw new Unsupported();
        }
    }
    private static boolean next(Track v,Track a,int iv,int ia) {
        return ia==a.chunks.size() || iv<v.chunks.size() && v.chunks.get(iv).timeUs<=a.chunks.get(ia).timeUs;
    }
}
