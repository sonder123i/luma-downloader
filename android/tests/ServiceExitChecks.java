package app.link.mobile;

import java.util.*;

/**
 * Offline checks for the stop/timeout decisions. The Android 15 foreground-service timeout
 * itself cannot be fired on the Android 11 emulator, so only the state rules are covered.
 */
public final class ServiceExitChecks {
    static int count;
    static void check(boolean ok) {
        if(!ok)throw new AssertionError("case "+(count+1));
        count++;
    }
    public static void main(String[] args) {
        // Everything is paused: the service left on its own, so nothing is aborted.
        check(ServiceExit.idle(false,0));
        check(!ServiceExit.aborted(false,ServiceExit.idle(false,0)));
        // A running or queued item means the stop was forced.
        check(!ServiceExit.idle(false,1));
        check(ServiceExit.aborted(false,ServiceExit.idle(false,1)));
        // A timeout is always an abort, even with nothing active.
        check(!ServiceExit.idle(true,0));
        check(ServiceExit.aborted(true,ServiceExit.idle(true,0)));
        check(!ServiceExit.idle(true,2));
        check(ServiceExit.aborted(true,ServiceExit.idle(true,2)));

        // Wording: the timeout prefix is what the task page must keep, and is distinct.
        String limited=ServiceExit.notice(true),plain=ServiceExit.notice(false);
        check(limited.startsWith("系统后台下载时限已到"));
        check(plain.startsWith("已中断"));
        check(!limited.equals(plain));

        // The queue agrees on when nothing is left to run.
        TransferQueue queue=new TransferQueue();
        String id=DirectBatch.Item.id("https://example.org/A08-queue-three.webm");
        queue.activate(id);
        check(ServiceExit.idle(false,queue.activeCount())==false);
        queue.pause(id);
        check(queue.activeCount()==0);
        check(ServiceExit.idle(false,queue.activeCount()));
        // The paused entry is still there for the task page to show and resume.
        check(queue.ids().contains(id));
        // After the pause is cleared, the service must not have called it an abort.
        check(!ServiceExit.aborted(false,ServiceExit.idle(false,0)));

        // Process-kill orphans are normalized, but user pauses, journals and completed files are not.
        check(ServiceExit.orphanStatus("排队中",false,false,false,false,false));
        check(ServiceExit.orphanStatus("正在合并音画",false,false,false,false,false));
        check(!ServiceExit.orphanStatus("排队中",true,false,false,false,false));
        check(!ServiceExit.orphanStatus("排队中",false,true,false,false,false));
        check(!ServiceExit.orphanStatus("排队中",false,false,true,false,false));
        check(!ServiceExit.orphanStatus("排队中",false,false,false,true,false));
        check(!ServiceExit.orphanStatus("排队中",false,false,false,false,true));
        check(!ServiceExit.orphanStatus("已暂停",false,false,false,false,false));
        check(!ServiceExit.orphanStatus("下载或合并未完成，请检查网络、存储空间后重试。",false,false,false,false,false));
        check(ServiceExit.orphanStatus("下载视频 · 1.2 MB / 10.0 MB",false,false,false,false,false));
        check(!ServiceExit.orphanStatus("访问被拒绝（HTTP 403），链接可能已过期。",false,false,false,false,false));

        System.out.println("PASS "+count+" service exit checks");
    }
}