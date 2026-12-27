package app.link.mobile;

import android.content.Context;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.os.SystemClock;
import java.io.*;
import java.net.HttpURLConnection;
import java.net.URI;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.BooleanSupplier;

/** Foreground-only diagnostic. Never enqueues a task or publishes a file. */
final class BiliRouteCheck {
    private static final AtomicBoolean busy=new AtomicBoolean();
    private final Network network;
    private final ConnectivityManager manager;
    private final BooleanSupplier stopped;
    private final long deadline=SystemClock.elapsedRealtime()+45000;
    private final String ref;
    private final List<String> urls;
    private final PublicMedia.Stream stream;

    private BiliRouteCheck(Context context,PublicMedia.Stream stream,String ref,BooleanSupplier stopped){
        manager=context.getSystemService(ConnectivityManager.class);
        network=manager.getActiveNetwork();
        this.stopped=stopped;
        this.ref=ref;
        this.stream=stream;
        urls=MediaFailover.candidates(stream.url,stream.videoAlternates.toArray(new String[0]),MediaFailover.DEFAULT_MAX_CANDIDATES);
    }

    private boolean available(){
        NetworkCapabilities caps=network==null?null:manager.getNetworkCapabilities(network);
        return caps!=null && caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
            && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED)
            && network.equals(manager.getActiveNetwork()) && !NetGuard.get().blocksTask(true,"bili-route-check");
    }

    private boolean cancelled(){
        return stopped.getAsBoolean() || Thread.currentThread().isInterrupted() || SystemClock.elapsedRealtime()>=deadline;
    }

    private HttpURLConnection open(String raw)throws IOException{
        if(cancelled() || !available())throw new InterruptedIOException();
        URI uri=URI.create(raw);
        if(!Sources.trustedBiliCdn(uri))throw new RangeFile.Invalid();
        HttpURLConnection c=PublicMedia.openMedia(network,uri,ref);
        c.setConnectTimeout(3500);
        c.setReadTimeout(5000);
        c.setRequestProperty("Accept-Encoding","identity");
        return c;
    }

    static String run(Context context,PublicMedia.Stream stream,String ref,RecoveryPlan plan,boolean transfer,BooleanSupplier stopped){
        if(!busy.compareAndSet(false,true))return "上一次检测正在结束，请稍后再试";
        try{
            BiliRouteCheck test=new BiliRouteCheck(context,stream,ref,stopped);
            if(!test.available())return "请连接非计费 Wi-Fi 后再试";
            if(!transfer)return test.headers(context,plan);
            if(stream.audio==null)return "该画质为单文件，仅检查响应头";
            return test.measure(context.getCacheDir());
        }catch(InterruptedIOException stop){return "检测超时或网络已切换";}
        catch(IOException | RuntimeException failed){return "检测失败，请重新读取画质后再试";}
        finally{busy.set(false);}
    }

    private String headers(Context context,RecoveryPlan plan)throws IOException{
        // Read only this exact episode, quality and packaging. Do not scan the
        // queue or expose URLs, identifiers or validators in the diagnostic.
        StringBuilder key=new StringBuilder();
        for(byte b:RangeFile.digest().digest(plan.identity().getBytes(java.nio.charset.StandardCharsets.UTF_8)))
            key.append(String.format(Locale.ROOT,"%02x",b&255));
        android.content.SharedPreferences store=context.getSharedPreferences(TransferService.STORE,Context.MODE_PRIVATE);
        File file=new File(context.getFilesDir(),"transfers/"+key+"/primary");
        boolean sameTask=plan.encode().equals(store.getString(key+".plan",null));
        long[] saved=sameTask?RangeFile.checkpointProgress(file):null;
        String savedTag=saved==null?null:RangeFile.savedTag(file);
        boolean single=new File(file+".checkpoint").isFile();
        int matches=0;
        StringBuilder text=new StringBuilder();
        int eligible=0;
        for(int i=0;i<urls.size();i++){
            if(cancelled())throw new InterruptedIOException();
            HttpURLConnection c=open(urls.get(i));
            try{
                c.setRequestMethod("HEAD");
                c.setRequestProperty("Range","bytes=0-0");
                long start=SystemClock.elapsedRealtime();
                int code=c.getResponseCode();
                long ms=SystemClock.elapsedRealtime()-start;
                String range=c.getHeaderField("Content-Range");
                long size=code==206 && range!=null && range.startsWith("bytes 0-0/")
                    ?Long.parseLong(range.substring(10)):c.getContentLengthLong();
                boolean strong=RangeFile.strongTag(c.getHeaderField("ETag"));
                String reason;
                if(code!=200 && code!=206)reason="HTTP "+code;
                else if(stream.size>0 && stream.size!=size)reason="长度未确认";
                else if(!strong)reason="无强 ETag";
                else if(code!=206 || range==null || !range.equals("bytes 0-0/"+size))reason="分段待验证";
                else {
                    reason="可尝试分段";eligible++;
                    if(savedTag!=null && savedTag.equals(c.getHeaderField("ETag")) && saved[1]==size)matches++;
                }
                text.append("线路 ").append(i+1).append(" · ").append(ms).append(" ms · ").append(reason).append('\n');
            }catch(IOException | NumberFormatException error){
                text.append("线路 ").append(i+1).append(" · 无法确认\n");
            }finally{c.disconnect();}
        }
        text.append("响应头初检 · ").append(eligible).append(" 条符合分段条件");
        if(saved!=null && saved[0]<saved[1]){
            text.append("\n已有").append(single?"单连接":SegmentedRangeDownloader.savedParts(file)+" 个分块的").append("断点 · ")
                .append(android.text.format.Formatter.formatFileSize(context,saved[0]))
                .append("\n").append(matches).append(" 条分段线路匹配旧版本");
        }else if(sameTask && store.getBoolean(key+".paused",false)){
            text.append("\n已暂停 · 未找到可核对的断点");
        }
        return text.toString();
    }

    private String measure(File cache)throws IOException{
        File file=File.createTempFile("bili-speed-", ".part",cache);
        try{
            long start=SystemClock.elapsedRealtime();
            RangeFile.Hook guard=new RangeFile.Hook(){public boolean cancelled(){return BiliRouteCheck.this.cancelled();}};
            MediaFailover.Routes routes=MediaFailover.rank(urls,this::open,guard,null);
            String url=routes.ordered.get(0);
            long[] stats={0,0,0};
            int[] lanes={1};
            RangeFile.Hook hook=new RangeFile.Hook(){
                boolean fresh=true;
                public SegmentedRangeDownloader.Probe initialProbe(){
                    if(!fresh)return null;
                    fresh=false;
                    return routes.probe();
                }
                public boolean cancelled(){return BiliRouteCheck.this.cancelled();}
                public void onRangeMode(int n){lanes[0]=n;}
                public HttpURLConnection openAlternate(String tag,long total)throws IOException{
                    String next=routes.alternate(tag,total);
                    return next==null?null:open(next);
                }
                public void rejectAlternate(){routes.reject();}
                public HttpURLConnection openRedirect(URI next)throws IOException{return open(next.toString());}
            };
            try{
                RangeFile.download(file,url,()->open(url),(bytes,total)->{
                    if(total<=0 || bytes<=0)return;
                    long now=SystemClock.elapsedRealtime();
                    if(stats[0]==0)stats[0]=now;
                    stats[1]=now;
                    stats[2]=bytes;
                    if(lanes[0]>1)routes.observe(bytes,total,now);
                    if(bytes>=64L*1024*1024 || now-stats[0]>=20000)throw new InterruptedIOException();
                },hook);
            }catch(InterruptedIOException stop){
                if(cancelled() || stats[2]<64L*1024*1024 && stats[1]-stats[0]<20000)throw stop;
            }
            if(stats[1]<=stats[0])return "样本太短，无法估算速度";
            return String.format(Locale.ROOT,"视频轨平均 %.2f MB/s · %.1f MB\n起始线路 %d · %d 路 · 含选线 %.2f 秒",
                stats[2]/1000.0/(stats[1]-stats[0]),stats[2]/1e6,urls.indexOf(url)+1,lanes[0],(stats[1]-start)/1000.0);
        }finally{
            for(String suffix:new String[]{"",".seg.meta",".seg.meta.tmp",".checkpoint",".checkpoint.tmp"})
                new File(file+suffix).delete();
        }
    }
}
