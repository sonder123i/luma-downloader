package app.link.mobile;

import java.io.*;
import java.net.*;
import java.util.*;
import javax.net.ssl.SSLException;

/**
 * A09 offline checks for pure-Java core modules extracted from MainActivity & TransferService:
 * LinkPlanner routing, ShareParser wrapper stripping, ErrorMapper classification, and TaskSnapshot
 * UI-agnostic state/structureKey stability.
 */
public final class CoreChecks {
    static int count;
    static void check(boolean ok) {
        if(!ok)throw new AssertionError("case "+(count+1));
        count++;
    }

    public static void main(String[] args) {
        // 1. ShareParser trailing wrappers & extended media suffixes
        check(ShareParser.parse("(https://example.org/clip(1).mp4)").get(0).url
            .equals("https://example.org/clip(1).mp4"));
        check(ShareParser.parse("https://example.org/movie.mkv.").get(0).downloadable());
        check(ShareParser.parse("https://example.org/sound.aac?v=1,").get(0).downloadable());
        check(ShareParser.parse("https://example.org/anim.gif!").get(0).downloadable());
        check(!ShareParser.parse("https://example.org/page.html").get(0).downloadable());
        check(ShareParser.parse((String)null).isEmpty());

        // 2. LinkPlanner classification, counts, batchability, filenames, and >50 limit
        String mixed = String.join("\n",
            "没有链接的一行",
            "https://www.bilibili.com/video/BV1234567890/?p=1",
            "https://www.dropbox.com/scl/fi/id1/demo.mp4?rlkey=pub&dl=0",
            "https://www.dropbox.com/home/private",
            "https://vip.123pan.cn/12345/dir/clip.mp4?sig=dummy-secret",
            "https://pan.baidu.com/s/1TestShare 提取码 Ab12",
            "https://example.org/direct.mkv?token=dummy-secret",
            "https://example.org/page.html"
        );
        LinkPlanner.Result plan=LinkPlanner.plan(mixed);
        check(!plan.tooMany && plan.totalRows==8 && plan.validCount==7);
        check(plan.unsupportedForSummary==3); // dropbox_invalid + share_handoff + unsupported
        check(plan.unsupportedSeen==4);       // adds ISSUE row as well
        check(plan.items.get(0).kind==LinkPlanner.Kind.ISSUE);
        check(plan.items.get(1).kind==LinkPlanner.Kind.BILI && !plan.items.get(1).batchable);
        check(plan.items.get(2).kind==LinkPlanner.Kind.DROPBOX_FILE
            && plan.items.get(2).resolvedUrl.endsWith("dl=1")
            && plan.items.get(2).filename.equals("demo.mp4"));
        check(plan.items.get(3).kind==LinkPlanner.Kind.DROPBOX_INVALID);
        check(plan.items.get(4).kind==LinkPlanner.Kind.DIRECT_123 && plan.items.get(4).batchable
            && plan.items.get(4).filename.equals("clip.mp4"));
        check(plan.items.get(5).kind==LinkPlanner.Kind.SHARE_HANDOFF
            && plan.items.get(5).password.equals("Ab12") && !plan.items.get(5).batchable);
        check(plan.items.get(6).kind==LinkPlanner.Kind.DIRECT_MEDIA && plan.items.get(6).batchable
            && plan.items.get(6).filename.equals("direct.mkv"));
        check(plan.items.get(7).kind==LinkPlanner.Kind.UNSUPPORTED && !plan.items.get(7).batchable);
        check(plan.summaryText().contains("已识别 7 条链接，1 条待检查，3 条不支持批量"));

        StringBuilder tooMany=new StringBuilder();
        for(int i=0;i<51;i++)tooMany.append("https://example.org/f").append(i).append(".mp4\n");
        LinkPlanner.Result capped=LinkPlanner.plan(tooMany.toString());
        check(capped.tooMany && capped.summaryText().contains("50"));

        // 3. ErrorMapper privacy-safe localized messages
        String secretLeak="https://example.org/a.mp4?token=dummy-secret";
        IOException noisy=new IOException("GET "+secretLeak+" failed");
        check(!ErrorMapper.classify(noisy,false,false,false,false,false).contains("dummy-secret"));
        check(ErrorMapper.classify(noisy,false,false,true,true,true).startsWith("系统后台下载时限已到"));
        check(ErrorMapper.classify(noisy,false,false,true,true,false).startsWith("已中断"));
        check(ErrorMapper.classify(noisy,false,false,true,false,false).startsWith("已中断"));
        check(ErrorMapper.classify(noisy,false,false,false,true,false).equals("已暂停"));
        check(ErrorMapper.classify(new RangeFile.OfflineException(),true,false,false,false,false).contains("Wi-Fi"));
        check(ErrorMapper.classify(new RangeFile.OfflineException(),false,false,false,false,false).contains("联网"));
        check(ErrorMapper.classify(new RangeFile.LowSpaceException(100,10),false,false,false,false,false).contains("空间不足"));
        check(ErrorMapper.classify(new IOException("write failed: ENOSPC"),false,false,false,false,false).contains("空间不足"));
        check(ErrorMapper.classify(new IOException(),false,true,false,false,false).contains("重新选择文件"));
        check(ErrorMapper.classify(new RangeFile.HttpStatusException(403),false,false,false,false,false).contains("403"));
        check(ErrorMapper.classify(new RangeFile.HttpStatusException(404),false,false,false,false,false).contains("404"));
        check(ErrorMapper.classify(new RangeFile.HttpStatusException(429),false,false,false,false,false).contains("429"));
        check(ErrorMapper.classify(new RangeFile.HttpStatusException(503),false,false,false,false,false).contains("503"));
        check(ErrorMapper.classify(new RangeFile.Invalid(),false,false,false,false,false).contains("来源不可用"));
        check(ErrorMapper.classify(new SSLException("cert "+secretLeak),false,false,false,false,false).contains("HTTPS"));
        check(ErrorMapper.classify(new UnknownHostException("cdn"),false,false,false,false,false).contains("连接超时"));

        // 4. TaskSnapshot state & structureKey stability (guarantees in-place updates never destroy Pause button)
        String tid=DirectBatch.Item.id("https://example.org/demo.mp4");
        TaskSnapshot.Card starting=TaskSnapshot.build(tid,"demo.mp4","排队中",null,"sealed",false,false,true,
            TransferQueue.State.RUNNING,true,true,0,-1);
        TaskSnapshot.Card prog1=TaskSnapshot.build(tid,"demo.mp4","下载中 · 1.0 MB / 10.0 MB · 10%",null,"sealed",false,false,true,
            TransferQueue.State.RUNNING,true,true,0,-1);
        TaskSnapshot.Card prog2=TaskSnapshot.build(tid,"demo.mp4","下载中 · 2.5 MB / 10.0 MB · 25%",null,"sealed",false,false,true,
            TransferQueue.State.RUNNING,true,true,0,-1);
        check(starting.phase==TaskSnapshot.Phase.RUNNING && starting.progressPercent==-2 && starting.canPause);
        check(prog1.progressPercent==10 && prog2.progressPercent==25);
        check(starting.structureKey.equals(prog1.structureKey) && prog1.structureKey.equals(prog2.structureKey));
        check(starting.sourceLabel.contains("仅 Wi-Fi") && starting.sourceLabel.contains("本机已加密"));

        TaskSnapshot.Card queued=TaskSnapshot.build(tid,"demo.mp4","排队中",null,null,false,false,false,
            TransferQueue.State.QUEUED,false,true,0,-1);
        check(queued.canPause && queued.canDiscard && !queued.structureKey.equals(prog1.structureKey));

        TaskSnapshot.Card unwinding=TaskSnapshot.build(tid,"demo.mp4","已暂停",null,null,false,false,false,
            TransferQueue.State.PAUSED,true,true,0,-1);
        check(unwinding.waitingWriterExit && !unwinding.canResume && !unwinding.canDiscard);

        TaskSnapshot.Card paused=TaskSnapshot.build(tid,"demo.mp4","已暂停",null,null,false,false,false,
            TransferQueue.State.PAUSED,false,true,0,-1);
        check(!paused.waitingWriterExit && paused.canResume && paused.canDiscard);

        TaskSnapshot.Card interrupted=TaskSnapshot.build(tid,"demo.mp4","系统后台下载时限已到，打开应用后可继续。",
            null,"sealed",false,false,false,null,false,false,73400320L,100663296L);
        check(interrupted.timedOut && interrupted.canRestoreSealed && interrupted.canDiscard);
        check(interrupted.statusText.startsWith("系统后台下载时限已到 · "));
        check(interrupted.statusText.contains("已缓存断点") && interrupted.statusText.contains("70.0 MB / 96.0 MB"));

        TaskSnapshot.Card docInterrupted=TaskSnapshot.build(tid,"pick.zip","已中断，点击继续下载",
            null,null,false,true,false,null,false,false,1024L,2048L);
        check(!docInterrupted.statusText.contains("已缓存断点") && docInterrupted.statusText.contains("重新选择"));

        TaskSnapshot.Card done=TaskSnapshot.build(tid,"demo.mp4","已完成 · Download / Link",
            "content://media/external/downloads/1",null,false,false,false,null,false,false,0,-1);
        check(done.phase==TaskSnapshot.Phase.DONE && done.canOpen && done.canForget && !done.canDiscard);

        // Explicit diagnostic failures (404, 403, offline timeout, low space) must stay visible on the card!
        TaskSnapshot.Card err404=TaskSnapshot.build(tid,"missing.mp4","文件不存在或已失效（HTTP 404）。",
            null,null,false,false,false,null,false,false,0,-1);
        check(err404.statusText.equals("文件不存在或已失效（HTTP 404）。") && err404.canDiscard);

        TaskSnapshot.Card err403WithCp=TaskSnapshot.build(tid,"expired.mp4","访问被拒绝（HTTP 403），链接可能已过期。",
            null,"sealed",false,false,false,null,false,false,2097152L,10485760L);
        check(err403WithCp.statusText.startsWith("访问被拒绝（HTTP 403）") && err403WithCp.statusText.contains("2.0 MB / 10.0 MB")
            && err403WithCp.canRestoreSealed);

        TaskSnapshot.Card wifiInterrupted=TaskSnapshot.build(tid,"w.mp4","等待 Wi-Fi · 最多 2 分钟",
            null,null,false,false,true,null,false,false,0,-1);
        check(wifiInterrupted.statusText.equals("重新导入同一链接可检查断点"));

        System.out.println("PASS "+count+" A09 core checks");
    }
}
