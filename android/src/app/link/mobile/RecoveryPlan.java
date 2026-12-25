package app.link.mobile;

import java.util.List;

/** Versioned allow-list. Never serialize an Intent, URL, title, document URI or session. */
final class RecoveryPlan {
    enum Kind { BILI, DIRECT, DOCUMENT, PAN, SHARE, UNKNOWN }
    final Kind kind;
    final String bv;
    final long cid;
    final int quality;
    final boolean separateAudio;

    private RecoveryPlan(Kind kind,String bv,long cid,int quality,boolean separateAudio) {
        this.kind=kind;
        this.bv=bv;
        this.cid=cid;
        this.quality=quality;
        this.separateAudio=separateAudio;
    }
    static RecoveryPlan simple(Kind kind) {
        if(kind==Kind.BILI)throw new IllegalArgumentException();
        return new RecoveryPlan(kind,null,0,0,false);
    }
    static RecoveryPlan bili(String bv,long cid,int quality,boolean separateAudio) {
        if(bv==null || !bv.matches("BV[A-Za-z0-9]{10}") || cid<=0 || quality<=0)
            throw new IllegalArgumentException();
        return new RecoveryPlan(Kind.BILI,bv,cid,quality,separateAudio);
    }
    String identity() {
        if(kind!=Kind.BILI)throw new IllegalStateException();
        return "bili:"+bv+":"+cid+":"+quality;
    }
    String encode() {
        if(kind==Kind.UNKNOWN)throw new IllegalStateException();
        return "1:"+kind+(kind==Kind.BILI?":"+bv+":"+cid+":"+quality+":"+(separateAudio?"D":"S"):"");
    }
    static RecoveryPlan read(String value,boolean doc,boolean pan) {
        if(value==null)return simple(doc?Kind.DOCUMENT:pan?Kind.PAN:Kind.DIRECT);
        if(value.length()<=96)try {
            String[] fields=value.split(":",-1);
            if(fields.length>=2 && "1".equals(fields[0])) {
                Kind kind=Kind.valueOf(fields[1]);
                if(kind==Kind.BILI && fields.length==6 && ("D".equals(fields[5]) || "S".equals(fields[5])))
                    return bili(fields[2],Long.parseLong(fields[3]),Integer.parseInt(fields[4]),"D".equals(fields[5]));
                if(kind!=Kind.BILI && fields.length==2)return simple(kind);
            }
        } catch(IllegalArgumentException malformed) { /* never echo the rejected value */ }
        return simple(Kind.UNKNOWN);
    }
    int locate(String actualBv,List<Long> cids) {
        if(kind!=Kind.BILI || !bv.equals(actualBv))return -1;
        int found=cids.indexOf(cid);
        return found>=0 && found==cids.lastIndexOf(cid)?found:-1;
    }
    boolean accepts(int actualQuality,boolean hasSeparateAudio) {
        return kind==Kind.BILI && quality==actualQuality && separateAudio==hasSeparateAudio;
    }
    boolean matchesRequest(String id,boolean doc,boolean pan,boolean audio) {
        if(kind==Kind.UNKNOWN || doc!=(kind==Kind.DOCUMENT) || pan!=(kind==Kind.PAN))return false;
        if(kind!=Kind.BILI)return !audio;
        return separateAudio==audio && DirectBatch.Item.id(identity()).equals(id);
    }
    static boolean current(String expected,String actual,boolean restoringSealed,String sealed,String saved) {
        if(expected!=null && !expected.equals(actual))return false;
        return !restoringSealed || (sealed!=null && sealed.equals(saved));
    }
    String hint(boolean wifi) {
        switch(kind) {
            case BILI:return "点击继续下载，重新核对原分集与画质";
            case DOCUMENT:return "请点重新读取，在系统选择器中重新授权原文件";
            case PAN:return "请重新连接 123 云盘并选择原文件";
            case SHARE:return "请在新建页重新导入原分享链接";
            case DIRECT:return "请在新建页重新导入同一直链"+(wifi?"，请确认仅 Wi-Fi 选项":"");
            default:return "无法识别任务计划，请重新导入并确认选项";
        }
    }
}
