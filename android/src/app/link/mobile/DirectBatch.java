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
        final boolean selected, wifi, sealed;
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
        final List<String> itemNotes;
        Plan(List<Item> added,int duplicates,int unsupported,int selected) {
            this(added,duplicates,unsupported,selected,Collections.<String>emptyList());
        }
        Plan(List<Item> added,int duplicates,int unsupported,int selected,List<String> itemNotes) {
            this.added=Collections.unmodifiableList(new ArrayList<>(added));
            this.duplicates=duplicates; this.unsupported=unsupported; this.selected=selected;
            this.itemNotes=Collections.unmodifiableList(new ArrayList<>(itemNotes));
        }
        String summary() {
            return "将新增 "+added.size()+" 个文件\n重复 "+duplicates+" 项    不可下载 "+unsupported+" 项"
                +(selected==0?"":"\n本次选择 "+selected+" 项");
        }
        /** Per-item decision lines, bounded for dialog display. */
        String itemNotesText(int maxLines) {
            StringBuilder sb=new StringBuilder();
            int limit=Math.min(itemNotes.size(),Math.max(1,maxLines));
            for(int i=0;i<limit;i++) {
                if(i>0)sb.append('\n');
                sb.append(itemNotes.get(i));
            }
            if(itemNotes.size()>limit)sb.append("\n…另有 ").append(itemNotes.size()-limit).append(" 项");
            return sb.toString();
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

    /** Main-thread owner. IO receives only a detached snapshot, never a live selection. */
    static final class Confirmation {
        private long generation;
        private Plan visible;
        long invalidate() {
            visible=null;
            return ++generation;
        }
        boolean present(long ticket,Plan plan) {
            if(ticket!=generation)return false;
            visible=plan;
            return true;
        }
        boolean consume(List<Item> selection) {
            if(visible==null || visible.added!=selection || selection.isEmpty())return false;
            invalidate();
            return true;
        }
    }

    DirectBatch newSelection() {
        DirectBatch snapshot=new DirectBatch();
        snapshot.committed.addAll(committed);
        return snapshot;
    }

    void add(Item item) {items.add(item);}
    int size() {return items.size();}

    /**
     * Counts before queueing. Unsupported rows are always counted, selectable or not. A link
     * already committed, queued or saved is a duplicate, and so is the second occurrence
     * inside this selection.
     */
    Plan plan(Index index) {
        List<Item> added=new ArrayList<>();
        List<String> notes=new ArrayList<>();
        Set<String> seen=new HashSet<>();
        int duplicates=0,unsupported=0,selected=0,n=0;
        for(Item item:items) {
            n++;
            String label=safeLabel(item);
            if(!item.supported) {unsupported++; notes.add("第"+n+"项：不可下载，已跳过（"+label+"）"); continue;}
            if(!item.selected){notes.add("第"+n+"项：未勾选，不下载（"+label+"）"); continue;}
            selected++;
            if(committed.contains(item.id) || index.queued(item.id) || index.saved(item.id) || !seen.add(item.id)) {
                duplicates++; notes.add("第"+n+"项：重复，自动跳过（"+label+"）"); continue;
            }
            added.add(item);
            notes.add("第"+n+"项：将新增入队（"+label+"）");
        }
        return new Plan(added,duplicates,unsupported,selected,notes);
    }

    private static String safeLabel(Item item) {
        String name=item.name==null?"":item.name.trim();
        if(name.isEmpty() || name.startsWith("http://") || name.startsWith("https://"))name="直链文件";
        if(name.length()>32)name=name.substring(0,32)+"…";
        return name;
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
