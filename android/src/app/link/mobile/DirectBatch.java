package app.link.mobile;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import java.util.function.Predicate;

/**
 * Selection and summary for batch direct links. No Android types, so the same rules run in
 * the activity and in offline checks. A summary is always built before anything is queued;
 * committing records the accepted ids, so a second confirm cannot queue a link twice.
 */
final class DirectBatch {
    /** Lookups for what already exists: the live queue and the completed index. */
    interface Index {
        boolean queued(String id);
        boolean saved(String id);
    }
    static final class Item {
        final String url, name, id;
        final boolean supported;
        boolean selected, wifi, sealed;
        Item(String url,String name,boolean supported,boolean selected,boolean wifi,boolean sealed) {
            this.url=url; this.name=name; this.id=id(url); this.supported=supported;
            this.selected=selected; this.wifi=wifi; this.sealed=sealed;
        }
        static String id(String identity) {
            try {
                byte[] bytes=MessageDigest.getInstance("SHA-256").digest(identity.getBytes(StandardCharsets.UTF_8));
                StringBuilder out=new StringBuilder(64);
                for(byte value:bytes)out.append(String.format(Locale.ROOT,"%02x",value&255));
                return out.toString();
            }catch(Exception e){throw new IllegalStateException(e);}
        }
    }
    static final class Plan {
        final List<Item> added;
        final int duplicates, unsupported, selected;
        Plan(List<Item> added,int duplicates,int unsupported,int selected) {
            this.added=added; this.duplicates=duplicates; this.unsupported=unsupported; this.selected=selected;
        }
        String summary() {
            return "将新增 "+added.size()+" 个文件\n重复 "+duplicates+" 项    不可下载 "+unsupported+" 项"
                +(selected==0?"":"\n本次选择 "+selected+" 项");
        }
        /** Counts the per-item options the user actually enabled. */
        String settings() {
            int wifi=0,sealed=0;
            for(Item item:added) {if(item.wifi)wifi++; if(item.sealed)sealed++;}
            if(wifi==0 && sealed==0)return "默认不保存直链，也不限制网络。";
            return (wifi>0?"仅 Wi-Fi "+wifi+" 项    ":"")+(sealed>0?"加密保存直链 "+sealed+" 项":"");
        }
    }
    private final List<Item> items=new ArrayList<>();
    private final Set<String> committed=new HashSet<>();

    void add(Item item) {items.add(item);}
    int size() {return items.size();}

    /**
     * Counts before queueing. Unsupported rows are always counted, selectable or not. A link
     * already committed, queued or saved is a duplicate, and so is the second occurrence
     * inside this selection.
     */
    Plan plan(Index index) {
        List<Item> added=new ArrayList<>();
        Set<String> seen=new HashSet<>();
        int duplicates=0,unsupported=0,selected=0;
        for(Item item:items) {
            if(!item.supported) {unsupported++; continue;}
            if(!item.selected)continue;
            selected++;
            if(committed.contains(item.id) || index.queued(item.id) || index.saved(item.id) || !seen.add(item.id)) {
                duplicates++; continue;
            }
            added.add(item);
        }
        return new Plan(added,duplicates,unsupported,selected);
    }
    /** Marks the accepted links so a repeated confirm adds nothing. */
    void commit(List<Item> added) {
        for(Item item:added)committed.add(item.id);
    }
    /**
     * Releases an accepted link that could not be queued, so the user can retry it instead
     * of it being remembered as handled forever.
     */
    void uncommit(String id) {committed.remove(id);}
    boolean committed(String id) {return committed.contains(id);}

    static Index index(Predicate<String> queued,Predicate<String> saved) {
        return new Index() {
            public boolean queued(String id){return queued.test(id);}
            public boolean saved(String id){return saved.test(id);}
        };
    }
}