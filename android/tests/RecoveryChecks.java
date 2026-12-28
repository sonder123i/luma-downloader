package app.link.mobile;

import java.util.*;

public final class RecoveryChecks {
    private static int count;
    private static void check(boolean value) {
        if(!value)throw new AssertionError("recovery assertion "+(count+1));
        count++;
    }
    private static final String BV="BV1234567890";
    private static TaskSnapshot.Card idle(String sealed,boolean pan,boolean doc) {
        return TaskSnapshot.build("key","sample","排队中",null,sealed,pan,doc,true,
                null,false,false,1024L,2048L);
    }

    public static void main(String[] args) {
        for(var kind:java.util.List.of(RecoveryPlan.Kind.BILI_SRT,RecoveryPlan.Kind.BILI_ASS,RecoveryPlan.Kind.BILI_XML)){
            var side=RecoveryPlan.attachment(kind,BV,73L);
            var read=RecoveryPlan.read(side.encode(),false,false);
            String id=DirectBatch.Item.id(side.identity());
            check(read.retryableAttachment(id,"a","a","a"));
            check(!read.retryableAttachment(id,"a","b","b"));
            check(!read.retryableAttachment(id,"a","a",null));
            check(!read.retryableAttachment(id,"a","a","old"));
            check(!read.retryableAttachment(id,null,null,null));
            check(!read.retryableAttachment(DirectBatch.Item.id(RecoveryPlan.attachment(kind,BV,74L).identity()),"a","a","a"));
            check(read.kind==kind && read.locate(BV,java.util.List.of(73L))==0);
            check(read.matchesRequest(DirectBatch.Item.id(side.identity()),false,false,false));
            check(!read.matchesRequest(DirectBatch.Item.id(RecoveryPlan.biliAudio(BV,73L).identity()),false,false,false));
        }
        RecoveryPlan original=RecoveryPlan.bili(BV,73,80,true);
        check(!original.retryableAttachment(DirectBatch.Item.id(original.identity()),"a","a","a"));
        var audio=RecoveryPlan.biliAudio(BV,73);
        check(!audio.retryableAttachment(DirectBatch.Item.id(audio.identity()),"a","a","a"));
        String stored=original.encode();
        check(stored.equals("1:BILI:BV1234567890:73:80:D"));
        RecoveryPlan plan=RecoveryPlan.read(stored,false,false);
        check(plan.encode().equals(stored));
        check(plan.locate(BV,Arrays.asList(73L,9L))==0);
        check(plan.locate(BV,Arrays.asList(9L,73L))==1);
        check(plan.locate(BV,Arrays.asList(9L,10L))<0);
        check(plan.locate(BV,Arrays.asList(73L,73L))<0);
        check(plan.locate("BV1234567891",Arrays.asList(73L))<0);
        check(plan.accepts(80,true));
        check(!plan.accepts(64,true) && !plan.accepts(112,true));
        check(!plan.accepts(80,false));
        check(RecoveryPlan.read("1:BILI:"+BV+":73:80:S",false,false).accepts(80,false));
        check(plan.identity().equals("bili:"+BV+":73:80"));
        check(!plan.identity().equals(RecoveryPlan.bili(BV,74,80,true).identity()));
        check(!plan.identity().equals(RecoveryPlan.bili(BV,73,64,true).identity()));
        check(!stored.contains("://") && !stored.contains("token") && !stored.contains("sample"));
        for(String invalid:new String[]{"", "2:DIRECT", "1:BILI", "1:OTHER", "1:BILI:x:1:2:D",
                "1:BILI:"+BV+":0:80:D","1:BILI:"+BV+":73:-1:D","1:BILI:"+BV+":73:80:X",
                "1:BILI:"+BV+":9223372036854775808:80:S",stored+":extra","1:DIRECT:token"}) {
            RecoveryPlan unknown=RecoveryPlan.read(invalid,false,false);
            check(unknown.kind==RecoveryPlan.Kind.UNKNOWN && unknown.locate(BV,Arrays.asList(73L))<0);
        }
        for(RecoveryPlan.Kind kind:new RecoveryPlan.Kind[]{RecoveryPlan.Kind.DIRECT,
                RecoveryPlan.Kind.DOCUMENT,RecoveryPlan.Kind.PAN,RecoveryPlan.Kind.SHARE}) {
            String encoded=RecoveryPlan.simple(kind).encode();
            check(encoded.equals("1:"+kind) && RecoveryPlan.read(encoded,false,false).kind==kind);
        }
        check(RecoveryPlan.read(null,true,false).hint(false).contains("授权"));
        check(RecoveryPlan.read(null,false,true).hint(false).contains("重新连接"));
        check(RecoveryPlan.read(null,false,false).hint(true).contains("Wi-Fi"));
        check(!RecoveryPlan.read(null,false,false).hint(false).contains("Wi-Fi"));
        TaskSnapshot.Card cold=TaskSnapshot.recovery(idle(null,false,false),plan.hint(true),true,true);
        check(cold.canResume && !cold.canRestoreSealed && cold.canDiscard && !cold.canOpen);
        check(cold.statusText.contains("已暂停") && cold.statusText.contains("原分集") &&
            !cold.statusText.contains("同一链接") && cold.statusText.contains("缓存断点"));
        check(TaskSnapshot.recovery(idle("cipher",false,false),"恢复",false,false).canRestoreSealed);
        check(TaskSnapshot.recovery(idle(null,false,true),"授权",true,false).canResume);
        check(TaskSnapshot.recovery(idle(null,true,false),"重新连接",false,false).canReconnectPan);
        for (boolean pending : new boolean[]{true,false}) {
            for (TransferQueue.State state : new TransferQueue.State[]{TransferQueue.State.PAUSED,null}) {
                var stopping = TaskSnapshot.build("key","sample","已暂停",null,"cipher",false,false,true,
                        state,true,pending,1024,2048);
                check(stopping.waitingWriterExit && !stopping.canDiscard && !stopping.canResume);
                check(!stopping.canRestoreSealed && !stopping.canReconnectPan);
                check(TaskSnapshot.recovery(stopping,"resume",true,false)==stopping);
            }
        }
        var panStopping = TaskSnapshot.build("key","sample","已暂停",null,null,true,false,false,
                null,true,false,0,-1);
        check(!panStopping.canReconnectPan && !panStopping.canDiscard);
        check(cold.statusText.contains("50%"));
        var near = TaskSnapshot.build("key","sample","HTTP 403",null,null,false,false,true,
                null,false,false,Long.MAX_VALUE-1,Long.MAX_VALUE);
        check(near.statusText.contains("99%") && near.statusText.contains("HTTP 403"));
        var complete = TaskSnapshot.build("key","sample","已暂停",null,null,false,false,true,
                null,false,false,2048,2048);
        check(complete.statusText.contains("待校验") && !complete.canOpen && !complete.canForget);
        var unknown = TaskSnapshot.build("key","sample","已暂停",null,null,false,false,true,
                null,false,false,2048,-1);
        check(unknown.statusText.contains("2.0 KB") && !unknown.statusText.contains("%"));
        var malformed = TaskSnapshot.build("key","sample","下载中 · 99999999999999%",null,null,false,false,true,
                TransferQueue.State.RUNNING,true,true,0,-1);
        check(malformed.progressPercent==-2 && malformed.canPause);
        TaskSnapshot.Card blocked=TaskSnapshot.checking("key","sample");
        check(TaskSnapshot.recovery(blocked,"resume",true,false)==blocked && !blocked.canResume);
        TaskSnapshot.Card done=TaskSnapshot.build("key","sample","done","uri",null,false,false,false,
                null,false,false,0,-1);
        check(TaskSnapshot.recovery(done,"resume",true,false)==done && !done.canResume);
        TransferQueue queue=new TransferQueue();
        String id=DirectBatch.Item.id(plan.identity());
        for(int i=0;i<2;i++) {
            RecoveryPlan restarted=RecoveryPlan.read(stored,false,false);
            check(id.equals(DirectBatch.Item.id(restarted.identity())) && queue.state(id)==null);
        }
        check(plan.matchesRequest(id,false,false,true));
        check(!plan.matchesRequest(id,false,false,false));
        check(!plan.matchesRequest(id,true,false,true));
        check(!plan.matchesRequest("wrong",false,false,true));
        check(!RecoveryPlan.current("first",null,false,null,null));
        check(!RecoveryPlan.current("first","later",false,null,null));
        check(RecoveryPlan.current("first","first",false,null,null));
        check(!RecoveryPlan.current(null,null,true,"cipher",null));
        check(!RecoveryPlan.current(null,null,true,"cipher","changed"));
        check(RecoveryPlan.current(null,null,true,"cipher","cipher"));
        int first=queue.activate(id);
        check(first>0 && queue.activate(id)<0 && queue.begin(id,first));
        queue.pause(id);
        check(queue.activate(id)<0);
        var draining=TaskSnapshot.build(id,"sample","已暂停",null,"cipher",false,false,true,
                queue.state(id),queue.hasWriter(id),false,0,-1);
        check(draining.waitingWriterExit && !draining.canRestoreSealed && !draining.canDiscard);
        check(!queue.remove(id));
        queue.end(id);
        var released=TaskSnapshot.build(id,"sample","已暂停",null,null,false,false,true,
                queue.state(id),queue.hasWriter(id),true,0,-1);
        check(!released.waitingWriterExit && released.canResume && released.canDiscard);
        check(!released.structureKey.equals(draining.structureKey));
        int next=queue.activate(id);
        check(next>first && !queue.begin(id,first) && queue.begin(id,next));
        for(String suffix:new String[]{".plan",".generation",".paused",".sealed"})
            check(TaskIndex.finished(id).contains(id+suffix) && TaskIndex.remove(id).contains(id+suffix));
        System.out.println("PASS "+count+" recovery checks");
    }
}
