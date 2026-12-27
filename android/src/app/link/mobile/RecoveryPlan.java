package app.link.mobile;

import java.util.List;

/** Versioned allow-list. Never serialize an Intent, URL, title, document URI or session. */
final class RecoveryPlan {
    enum Kind { BILI, BILI_AUDIO, BILI_SRT, BILI_ASS, BILI_XML, CN, DIRECT, DOCUMENT, PAN, SHARE, PGC, UNKNOWN }
    final Kind kind;
    final long epId;
    final String bv;
    final long cid;
    final int quality;
    final boolean separateAudio;
    // Non-secret CN media identity fields (no temporary URL, no xsec_token, no title)
    final String cnSite;
    final String cnPostId;
    final String cnMediaKind;
    final int cnOrdinal;
    final String cnStableId;

    private RecoveryPlan(Kind kind,String bv,long cid,int quality,boolean separateAudio,
                         String cnSite,String cnPostId,String cnMediaKind,int cnOrdinal,String cnStableId) {
        this(kind,bv,cid,quality,separateAudio,cnSite,cnPostId,cnMediaKind,cnOrdinal,cnStableId,0L);
    }
    private RecoveryPlan(Kind kind,String bv,long cid,int quality,boolean separateAudio,
                         String cnSite,String cnPostId,String cnMediaKind,int cnOrdinal,String cnStableId,long epId) {
        this.kind=kind;
        this.epId=epId;
        this.bv=bv;
        this.cid=cid;
        this.quality=quality;
        this.separateAudio=separateAudio;
        this.cnSite=cnSite;
        this.cnPostId=cnPostId;
        this.cnMediaKind=cnMediaKind;
        this.cnOrdinal=cnOrdinal;
        this.cnStableId=cnStableId;
    }
    static boolean attachment(Kind kind) {
        return kind==Kind.BILI_SRT || kind==Kind.BILI_ASS || kind==Kind.BILI_XML;
    }
    static RecoveryPlan attachment(Kind kind,String bv,long cid) {
        if(!attachment(kind) || bv==null || !bv.matches("BV[A-Za-z0-9]{10}") || cid<=0)
            throw new IllegalArgumentException();
        return new RecoveryPlan(kind,bv,cid,0,false,null,null,null,0,null);
    }
    static RecoveryPlan simple(Kind kind) {
        if(kind==Kind.BILI || kind==Kind.BILI_AUDIO || attachment(kind) || kind==Kind.CN || kind==Kind.PGC)throw new IllegalArgumentException();
        return new RecoveryPlan(kind,null,0,0,false,null,null,null,0,null);
    }
    static RecoveryPlan pgc(long epId,int quality,boolean separateAudio) {
        if(epId<=0 || quality<=0)throw new IllegalArgumentException();
        return new RecoveryPlan(Kind.PGC,null,0,quality,separateAudio,null,null,null,0,null,epId);
    }
    static RecoveryPlan bili(String bv,long cid,int quality,boolean separateAudio) {
        if(bv==null || !bv.matches("BV[A-Za-z0-9]{10}") || cid<=0 || quality<=0)
            throw new IllegalArgumentException();
        return new RecoveryPlan(Kind.BILI,bv,cid,quality,separateAudio,null,null,null,0,null);
    }
    static RecoveryPlan cn(String site,String postId,String mediaKind,int ordinal,String stableId) {
        if(site==null || !site.matches("douyin|xiaohongshu|kuaishou")
                || postId==null || !postId.matches("[A-Za-z0-9_-]{1,128}")
                || mediaKind==null || !mediaKind.matches("video|image|live|audio")
                || ordinal<0 || ordinal>500
                || stableId==null || !stableId.matches("[0-9a-f]{16}"))
            throw new IllegalArgumentException();
        return new RecoveryPlan(Kind.CN,null,0,0,false,site,postId,mediaKind,ordinal,stableId);
    }
    static RecoveryPlan biliAudio(String bv,long cid) {
        if(bv==null || !bv.matches("BV[A-Za-z0-9]{10}") || cid<=0)
            throw new IllegalArgumentException();
        return new RecoveryPlan(Kind.BILI_AUDIO,bv,cid,0,false,null,null,null,0,null);
    }
    String identity() {
        if(kind==Kind.BILI)return "bili:"+bv+":"+cid+":"+quality;
        if(attachment(kind))return kind.name().toLowerCase(java.util.Locale.ROOT)+":"+bv+":"+cid;
        if(kind==Kind.BILI_AUDIO)return "bili_audio:"+bv+":"+cid;
        if(kind==Kind.CN)return "cn:"+cnSite+":"+cnPostId+":"+cnMediaKind+":"+cnOrdinal+":"+cnStableId;
        if(kind==Kind.PGC)return "pgc:"+epId+":"+quality;
        throw new IllegalStateException();
    }
    String cnSelection() {
        if(kind!=Kind.CN)throw new IllegalStateException();
        return cnMediaKind+"."+cnOrdinal+"."+cnStableId;
    }
    String encode() {
        if(kind==Kind.UNKNOWN)throw new IllegalStateException();
        if(kind==Kind.BILI)return "1:BILI:"+bv+":"+cid+":"+quality+":"+(separateAudio?"D":"S");
        if(attachment(kind))return "1:"+kind+":"+bv+":"+cid;
        if(kind==Kind.BILI_AUDIO)return "1:BILI_AUDIO:"+bv+":"+cid;
        if(kind==Kind.CN)return "1:CN:"+cnSite+":"+cnPostId+":"+cnMediaKind+":"+cnOrdinal+":"+cnStableId;
        if(kind==Kind.PGC)return "1:PGC:"+epId+":"+quality+":"+(separateAudio?"D":"S");
        return "1:"+kind;
    }
    static RecoveryPlan read(String value,boolean doc,boolean pan) {
        if(value==null)return simple(doc?Kind.DOCUMENT:pan?Kind.PAN:Kind.DIRECT);
        if(value.length()<=192)try {
            String[] fields=value.split(":",-1);
            if(fields.length>=2 && "1".equals(fields[0])) {
                Kind kind=Kind.valueOf(fields[1]);
                if(kind==Kind.BILI && fields.length==6 && ("D".equals(fields[5]) || "S".equals(fields[5])))
                    return bili(fields[2],Long.parseLong(fields[3]),Integer.parseInt(fields[4]),"D".equals(fields[5]));
                if(attachment(kind) && fields.length==4)
                    return attachment(kind,fields[2],Long.parseLong(fields[3]));
                if(kind==Kind.BILI_AUDIO && fields.length==4)
                    return biliAudio(fields[2],Long.parseLong(fields[3]));
                if(kind==Kind.CN && fields.length==7)
                    return cn(fields[2],fields[3],fields[4],Integer.parseInt(fields[5]),fields[6]);
                if(kind==Kind.PGC && fields.length==5 && ("D".equals(fields[4]) || "S".equals(fields[4])))
                    return pgc(Long.parseLong(fields[2]),Integer.parseInt(fields[3]),"D".equals(fields[4]));
                if(kind!=Kind.BILI && kind!=Kind.BILI_AUDIO && kind!=Kind.CN && kind!=Kind.PGC && fields.length==2)return simple(kind);
            }
        } catch(IllegalArgumentException malformed) { /* never echo the rejected value */ }
        return simple(Kind.UNKNOWN);
    }
    int locate(String actualBv,List<Long> cids) {
        if((kind!=Kind.BILI && kind!=Kind.BILI_AUDIO && !attachment(kind)) || !bv.equals(actualBv))return -1;
        int found=cids.indexOf(cid);
        return found>=0 && found==cids.lastIndexOf(cid)?found:-1;
    }
    boolean accepts(int actualQuality,boolean hasSeparateAudio) {
        return (kind==Kind.BILI || kind==Kind.PGC) && quality==actualQuality && separateAudio==hasSeparateAudio;
    }
    boolean matchesRequest(String id,boolean doc,boolean pan,boolean audio) {
        if(kind==Kind.UNKNOWN || doc!=(kind==Kind.DOCUMENT) || pan!=(kind==Kind.PAN))return false;
        if(kind==Kind.BILI)return separateAudio==audio && DirectBatch.Item.id(identity()).equals(id);
        if(kind==Kind.BILI_AUDIO || attachment(kind))return !audio && DirectBatch.Item.id(identity()).equals(id);
        if(kind==Kind.CN)return !audio && DirectBatch.Item.id(identity()).equals(id);
        if(kind==Kind.PGC)return separateAudio==audio && DirectBatch.Item.id(identity()).equals(id);
        return !audio;
    }
    boolean retryableAttachment(String id, String expected, String generation, String failedGeneration) {
        return attachment(kind) && expected != null && !expected.isEmpty()
                && expected.equals(generation) && expected.equals(failedGeneration)
                && matchesRequest(id,false,false,false);
    }

    static boolean current(String expected,String actual,boolean restoringSealed,String sealed,String saved) {
        if(expected!=null && !expected.equals(actual))return false;
        return !restoringSealed || (sealed!=null && sealed.equals(saved));
    }
    String hint(boolean wifi) {
        switch(kind) {
            case BILI:return "点击继续下载，重新核对原分集与画质";
            case BILI_SRT:case BILI_ASS:case BILI_XML:return "点击继续，重新读取该分集公开附件";
            case BILI_AUDIO:return "点击继续下载，重新核对原分集与音轨";
            case CN:return "点击继续下载，重新解析并核对原作品与媒体"+(wifi?"（保留仅 Wi-Fi 设置）":"");
            case PGC:return "点击继续下载，重新核对番剧集与画质"+(wifi?"（保留仅 Wi-Fi 设置）":"");
            case DOCUMENT:return "请点重新读取，在系统选择器中重新授权原文件";
            case PAN:return "请重新连接 123 云盘并选择原文件";
            case SHARE:return "请在新建页重新导入原分享链接";
            case DIRECT:return "请在新建页重新导入同一直链"+(wifi?"，请确认仅 Wi-Fi 选项":"");
            default:return "无法识别任务计划，请重新导入并确认选项";
        }
    }
}
