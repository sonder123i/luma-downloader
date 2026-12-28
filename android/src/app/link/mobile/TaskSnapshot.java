package app.link.mobile;

import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Immutable UI-agnostic task model for current View diffing and future Compose UI.
 * Kept pure Java so state formatting and action visibility rules run in offline JVM tests.
 */
final class TaskSnapshot {
    enum Phase { RUNNING, QUEUED, PAUSED, DONE, INTERRUPTED }

    private static final Pattern PERCENT=Pattern.compile("(?<![0-9])([0-9]{1,3})%$");

    static final class Card {
        final String id,name,sourceLabel,statusText,structureKey;
        final Phase phase;
        final boolean wifiOnly,timedOut,waitingWriterExit,document;
        final boolean canOpen,canPause,canResume,canRestoreSealed,canReconnectPan,canDiscard,canForget,canResetCheck;
        final int progressPercent;

        Card(String id,String name,String sourceLabel,String statusText,String structureKey,Phase phase,
             boolean wifiOnly,boolean timedOut,boolean waitingWriterExit,boolean document,
             boolean canOpen,boolean canPause,boolean canResume,boolean canRestoreSealed,
             boolean canReconnectPan,boolean canDiscard,boolean canForget,int progressPercent) {
            this(id,name,sourceLabel,statusText,structureKey,phase,wifiOnly,timedOut,waitingWriterExit,document,
                    canOpen,canPause,canResume,canRestoreSealed,canReconnectPan,canDiscard,canForget,false,progressPercent);
        }
        Card(String id,String name,String sourceLabel,String statusText,String structureKey,Phase phase,
             boolean wifiOnly,boolean timedOut,boolean waitingWriterExit,boolean document,
             boolean canOpen,boolean canPause,boolean canResume,boolean canRestoreSealed,
             boolean canReconnectPan,boolean canDiscard,boolean canForget,boolean canResetCheck,int progressPercent) {
            this.id=id; this.name=name; this.sourceLabel=sourceLabel; this.statusText=statusText;
            this.structureKey=structureKey; this.phase=phase; this.wifiOnly=wifiOnly;
            this.timedOut=timedOut; this.waitingWriterExit=waitingWriterExit; this.document=document;
            this.canOpen=canOpen; this.canPause=canPause; this.canResume=canResume;
            this.canRestoreSealed=canRestoreSealed; this.canReconnectPan=canReconnectPan;
            this.canDiscard=canDiscard; this.canForget=canForget; this.canResetCheck=canResetCheck;
            this.progressPercent=progressPercent;
        }
    }

    static Card indexedCheck(String id,String name) {
        return new Card(id,name==null?"文件":name,"下载任务",
            "已有完成回执，暂存记录仍待核对。可重试核对或隔离冲突记录，两份文件均保留。",
            id+":indexed-check",Phase.INTERRUPTED,false,false,false,false,
            false,false,false,false,false,false,false,true,-1);
    }

    static Card checking(String id,String name) {
        return new Card(id,name==null?"文件":name,"下载任务",
            "发布结果待核对，已保留断点。可点「重置发布核对」清理本次未发布的记录后继续下载（不会删除已保存到相册/目录的成品）。",
            id+":checking",Phase.INTERRUPTED,false,false,false,false,
            false,false,false,false,false,true,false,true,-1);
    }

    /** Only decorate idle, unfinished cards. Never turn a publication check into a retry. */
    static Card recovery(Card card,String hint,boolean resume,boolean paused) {
        if(card.phase!=Phase.INTERRUPTED || !card.canDiscard || card.canResume
                || card.canResetCheck || card.statusText.startsWith("成品待核对"))return card;
        String text=(paused?"已暂停 · ":"")+hint;
        int cached=card.statusText.indexOf("（已缓存断点 ");
        if(card.timedOut)text="系统后台下载时限已到 · "+text;
        else if(!card.statusText.startsWith("重新导入同一链接") &&
                !card.statusText.startsWith("可使用本机直链") &&
                !card.statusText.startsWith("请重新选择文件") &&
                !card.statusText.startsWith("请重新连接并选择原文件")) {
            text+=" · "+card.statusText;
            cached=-1;
        }
        if(cached>=0)text+=card.statusText.substring(cached);
        return new Card(card.id,card.name,card.sourceLabel,text,
            card.structureKey+":recovery:"+resume+":"+paused,card.phase,card.wifiOnly,
            card.timedOut,false,card.document,false,false,resume,card.canRestoreSealed,
            card.canReconnectPan,card.canDiscard,card.canResetCheck,-1);
    }

    static String humanBytes(long bytes) {
        if(bytes<1024)return bytes+" B";
        if(bytes<1024L*1024L)return String.format(Locale.ROOT,"%.1f KB",bytes/1024.0);
        if(bytes<1024L*1024L*1024L)return String.format(Locale.ROOT,"%.1f MB",bytes/(1024.0*1024.0));
        return String.format(Locale.ROOT,"%.2f GB",bytes/(1024.0*1024.0*1024.0));
    }

    private static boolean isGenericProgressOrInterrupt(String status) {
        return status.equals("等待下载") || status.equals("排队中") || status.equals("已暂停")
            || status.startsWith("下载中") || status.startsWith("下载视频") || status.startsWith("下载音轨")
            || status.startsWith("校验断点") || status.startsWith("正在") || status.startsWith("读取中")
            || status.startsWith("网络波动") || status.startsWith("等待 Wi-Fi") || status.startsWith("等待网络")
            || status.startsWith("已中断") || status.startsWith("系统后台下载时限已到");
    }

    static Card build(String id,String name,String storedStatus,String fileUri,String sealed,
                      boolean pan,boolean doc,boolean wifiOnly,TransferQueue.State queueState,
                      boolean hasWriter,boolean hasPending,long checkpointBytes,long checkpointTotal) {
        boolean done=fileUri!=null;
        boolean queued=!done && queueState==TransferQueue.State.QUEUED;
        boolean running=!done && queueState==TransferQueue.State.RUNNING;
        boolean held=!done && queueState==TransferQueue.State.PAUSED && hasPending;
        // State, pending requests and writer ownership are sampled separately.
        // A stopping writer still owns the files even after pending disappears.
        boolean waitingWriterExit=!done && !running && !queued && hasWriter;
        String safeStored=storedStatus==null?"等待下载":storedStatus;
        boolean timedOut=safeStored.startsWith("系统后台下载时限已到");

        String source=(doc?"授权文件":pan?"123 云盘":sealed!=null?"直链 · 本机已加密":"链接下载")
            +(wifiOnly?" · 仅 Wi-Fi":"");
        Phase phase=done?Phase.DONE:running?Phase.RUNNING:queued?Phase.QUEUED:held?Phase.PAUSED:Phase.INTERRUPTED;

        String text=safeStored;
        if(queued) text="排队中 · 等待前一个任务结束";
        else if(running) text=safeStored.equals("排队中")?"正在启动":safeStored;
        else if(waitingWriterExit) text="正在等待写入结束…";
        else if(held) text=safeStored.startsWith("流量保护")?safeStored:"已暂停 · 点击继续可重新排队";
        else if(!done && !hasPending) {
            String base=isGenericProgressOrInterrupt(safeStored)
                ?(timedOut?"系统后台下载时限已到 · ":"")
                    +(sealed!=null?"可使用本机直链检查断点":pan?"请重新连接并选择原文件":doc?"请重新选择文件":"重新导入同一链接可检查断点")
                :safeStored;
            if(!doc && checkpointBytes>0) {
                String cached=humanBytes(checkpointBytes);
                if(checkpointTotal>=checkpointBytes) {
                    cached+=" / "+humanBytes(checkpointTotal);
                    // Cached bytes do not imply a verified or published file.
                    cached+=checkpointBytes==checkpointTotal ? " · 待校验"
                        : " · "+Math.min(99,(int)(100.0*checkpointBytes/checkpointTotal))+"%";
                }
                text=base+"（已缓存断点 "+cached+"）";
            } else {
                text=base;
            }
        }

        int pct=-1;
        if(running) {
            Matcher m=PERCENT.matcher(text);
            pct=m.find()?Math.max(0,Math.min(100,Integer.parseInt(m.group(1)))):-2;
        } else if(queued) {
            pct=-2;
        }

        boolean canOpen=done;
        boolean canPause=queued || running;
        boolean canResume=!waitingWriterExit && (held || (phase==Phase.INTERRUPTED && hasPending));
        boolean canRestoreSealed=!waitingWriterExit && phase==Phase.INTERRUPTED && !hasPending && sealed!=null;
        boolean canReconnectPan=!waitingWriterExit && phase==Phase.INTERRUPTED && pan;
        boolean canDiscard=!waitingWriterExit && (queued || held || phase==Phase.INTERRUPTED);
        boolean canForget=done;

        String structureKey=id+":"+phase+":"+waitingWriterExit+":"+canOpen+":"+canResume
            +":"+canRestoreSealed+":"+canReconnectPan+":"+canDiscard+":"+doc+":"+source;

        return new Card(id,name==null?"文件":name,source,text,structureKey,phase,wifiOnly,timedOut,
            waitingWriterExit,doc,canOpen,canPause,canResume,canRestoreSealed,canReconnectPan,
            canDiscard,canForget,pct);
    }
}
