package app.link.mobile;

import java.util.*;

/**
 * Checks the persistent index key boundaries without a device: completion and removal
 * clear the sealed link, and no plaintext URL or token is ever a stored key.
 */
public final class TaskIndexChecks {
    static int count;
    static void check(boolean ok) {
        if(!ok)throw new AssertionError("case "+(count+1));
        count++;
    }
    static void apply(Map<String,String> store,Set<String> keys) {
        for(String key:keys)store.remove(key);
    }
    public static void main(String[] args) {
        String id=DirectBatch.Item.id("https://example.org/A08-batch-one.mp4");
        check(TaskIndex.finished(id).contains(id+".attachmentFailure"));
        check(TaskIndex.remove(id).contains(id+".attachmentFailure"));
        Map<String,String> store=new LinkedHashMap<>();
        store.put(id,"排队中");
        store.put(id+".name","A08-batch-one.mp4");
        store.put(id+".time","1");
        store.put(id+".sealed","dummy.iv.dummy.ciphertext");
        store.put(id+".wifi","true");
        store.put(id+".pan","false");
        store.put(id+".doc","false");

        // A finished task keeps its record and file, and drops only the resumable ciphertext.
        // The Wi-Fi flag stays so the completed card can still show how it was fetched.
        store.put(id+".file","content://media/external/downloads/1");
        store.put(id,"已完成 · Download / Link");
        apply(store,TaskIndex.finished(id));
        check(!store.containsKey(id+".sealed"));
        check(store.containsKey(id+".wifi") && store.containsKey(id+".pan"));
        check(store.containsKey(id+".name") && store.containsKey(id+".file"));

        // Removing a record clears every key that belongs to the task and nothing else.
        store.put("other.task","keep");
        apply(store,TaskIndex.remove(id));
        check(!store.containsKey(id) && !store.containsKey(id+".name"));
        check(!store.containsKey(id+".file") && !store.containsKey(id+".doc"));
        check(store.get("other.task").equals("keep"));

        // Discarding a paused, unfinished task clears its sealed link as well.
        String paused=DirectBatch.Item.id("https://example.org/A08-batch-two.mp3");
        store.put(paused,"已暂停");
        store.put(paused+".name","A08-batch-two.mp3");
        store.put(paused+".sealed","dummy.iv.dummy.ciphertext");
        store.put(paused+".wifi","true");
        apply(store,TaskIndex.remove(paused));
        check(store.keySet().stream().noneMatch(key->key.startsWith(paused)));

        // No key in the index ever contains the plaintext URL or its query.
        String privateUrl="https://example.org/A08-batch-one.mp4?token=dummy-secret";
        String privateId=DirectBatch.Item.id(privateUrl);
        Map<String,String> keys=new LinkedHashMap<>();
        keys.put(privateId,"等待下载");
        keys.put(privateId+".name","A08-batch-one.mp4");
        keys.put(privateId+".sealed","dummy.iv.dummy.ciphertext");
        for(String key:keys.keySet())check(!key.contains("dummy-secret") && !key.contains("http"));
        check(!keys.values().toString().contains("dummy-secret"));
        // The state key is the id itself; option keys only carry known suffixes.
        for(String key:keys.keySet())
            check(key.equals(privateId) || TaskIndex.REMOVED.stream().anyMatch(key::endsWith));

        System.out.println("PASS "+count+" task index clearing checks");
    }
}