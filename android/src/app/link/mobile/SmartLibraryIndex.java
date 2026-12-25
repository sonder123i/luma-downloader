package app.link.mobile;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.Comparator;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

/**
 * Cross-platform resource index for Android (and pure JVM verification).
 * Stores a compact versioned JSON document atomically in an app-private file.
 * Shares field names and business rules with Windows SmartLibraryStore:
 * - resourceId computed by SmartLibraryContract.resourceIdentity
 * - only published non-temporary verified files are completed products
 * - file states distinguish missing vs volume_offline vs content_changed
 * - title/filename NEVER merges different sources or accounts
 * - queue claims and subscription seen baselines persist across restarts.
 */
final class SmartLibraryIndex {
    static final long SCHEMA = 1L;

    private final File file;
    private final Map<String, Map<String, Object>> resources = new LinkedHashMap<>();
    private final Map<String, Map<String, Object>> claims = new LinkedHashMap<>();
    private final Map<String, Map<String, Object>> subscriptions = new LinkedHashMap<>();
    private final Set<String> processedEvents = new HashSet<>();
    private boolean globalAutomationEnabled = false;
    private boolean globalAutomationPaused = false;

    SmartLibraryIndex(File file) {
        this.file = file;
        load();
    }

    private synchronized void load() {
        if (file == null || !file.isFile()) return;
        try (FileInputStream in = new FileInputStream(file)) {
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) >= 0) bos.write(buf, 0, n);
            Object parsed = MiniJson.parse(bos.toString(StandardCharsets.UTF_8.name()));
            if (!(parsed instanceof Map)) return;
            Map<String, Object> root = castMap(parsed);
            if (((Number) root.getOrDefault("schema", 0L)).longValue() != SCHEMA) return;
            for (Map.Entry<String, Object> e : castMap(root.get("resources")).entrySet()) {
                resources.put(e.getKey(), castMap(e.getValue()));
            }
            for (Map.Entry<String, Object> e : castMap(root.get("claims")).entrySet()) {
                claims.put(e.getKey(), castMap(e.getValue()));
            }
            for (Map.Entry<String, Object> e : castMap(root.get("subscriptions")).entrySet()) {
                subscriptions.put(e.getKey(), castMap(e.getValue()));
            }
            processedEvents.addAll(castStrings(root.get("processedEvents")));
            globalAutomationEnabled = Boolean.TRUE.equals(root.get("automationEnabled"));
        } catch (Exception ignored) {
            // Corrupted local index is never used to delete disk files; callers can rebuild from receipts.
        }
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> castMap(Object v) {
        return v instanceof Map ? (Map<String, Object>) v : new LinkedHashMap<>();
    }

    @SuppressWarnings("unchecked")
    private static List<Object> castList(Object v) {
        return v instanceof List ? (List<Object>) v : new ArrayList<>();
    }

    private static List<String> castStrings(Object v) {
        List<String> out = new ArrayList<>();
        for (Object o : castList(v)) out.add(String.valueOf(o));
        return out;
    }

    private synchronized void save() {
        if (file == null) return;
        Map<String, Object> root = new LinkedHashMap<>();
        root.put("schema", SCHEMA);
        root.put("resources", resources);
        root.put("claims", claims);
        root.put("subscriptions", subscriptions);
        root.put("processedEvents", new ArrayList<String>(processedEvents));
        root.put("automationEnabled", globalAutomationEnabled);
        File tmp = new File(file.getParentFile(), file.getName() + ".tmp");
        File bak = new File(file.getParentFile(), file.getName() + ".bak");
        try {
            file.getParentFile().mkdirs();
            byte[] bytes = MiniJson.write(root).getBytes(StandardCharsets.UTF_8);
            try (FileOutputStream out = new FileOutputStream(tmp)) {
                out.write(bytes);
                out.getFD().sync();
            }
            if (file.isFile()) {
                if (bak.exists()) bak.delete();
                file.renameTo(bak);
            }
            if (!tmp.renameTo(file)) {
                // Windows fallback: overwrite only after backup exists.
                try (FileOutputStream out = new FileOutputStream(file)) { out.write(bytes); }
                tmp.delete();
            }
        } catch (IOException ignored) {
            // Fail-closed: keep in-memory state but never delete user files.
        }
    }

    // ------------------------------------------------------------------
    // Resource ingest and queries
    // ------------------------------------------------------------------
    static String itemKeyOf(Map<String, Object> cand) {
        if (cand.get("itemKey") != null && !cand.get("itemKey").toString().isEmpty()) return cand.get("itemKey").toString();
        if (cand.get("chapterId") != null && !cand.get("chapterId").toString().isEmpty()) {
            return "ch:" + cand.getOrDefault("groupId", "main") + "/" + cand.get("chapterId");
        }
        Object part = cand.get("part");
        if (part != null) {
            try { return "p:" + ((Number) part).intValue(); } catch (Exception ignored) {}
        }
        return "main";
    }

    static boolean isTemporaryName(String path) {
        String n = path.toLowerCase(Locale.ROOT);
        String name = n.contains("/") ? n.substring(n.lastIndexOf('/') + 1) : n;
        return name.endsWith(".part") || name.endsWith(".tmp") || name.endsWith(".crdownload") || name.endsWith(".download");
    }

    synchronized String upsertResource(Map<String, Object> cand, Map<String, Object> artifact) {
        String sourceId = String.valueOf(cand.getOrDefault("sourceId", "local"));
        String workKey = String.valueOf(cand.getOrDefault("workKey", ""));
        if (workKey.isEmpty() && cand.get("url") != null) {
            Map<String, Object> fromUrl = SmartLibraryContract.identityFromUrl(String.valueOf(cand.get("url")));
            if (fromUrl != null) { workKey = String.valueOf(fromUrl.get("workKey")); sourceId = String.valueOf(fromUrl.get("sourceId")); }
        }
        String ct = String.valueOf(cand.getOrDefault("contentType", "file"));
        String itemKey = itemKeyOf(cand);
        String acct = String.valueOf(cand.getOrDefault("accountScope", ""));
        Map<String, Object> idIn = new LinkedHashMap<>();
        idIn.put("source_id", sourceId); idIn.put("work_key", workKey); idIn.put("item_key", itemKey);
        idIn.put("content_type", ct); idIn.put("account_scope", acct);
        Map<String, Object> ident = SmartLibraryContract.resourceIdentity(idIn);
        String rid = (String) ident.get("resourceId");

        Map<String, Object> r = resources.get(rid);
        long now = System.currentTimeMillis();
        if (r == null) {
            r = new LinkedHashMap<>();
            r.put("resourceId", rid);
            r.put("workId", ident.get("workId"));
            r.put("sourceId", sourceId);
            r.put("workKey", workKey);
            r.put("itemKey", itemKey);
            r.put("accountScope", acct);
            r.put("contentType", ct);
            r.put("title", String.valueOf(cand.getOrDefault("title", workKey)));
            r.put("workTitle", String.valueOf(cand.getOrDefault("workTitle", cand.getOrDefault("title", workKey))));
            r.put("author", String.valueOf(cand.getOrDefault("author", "")));
            r.put("favorite", false);
            r.put("tags", new ArrayList<String>());
            r.put("lastOpenedAt", 0L);
            r.put("createdAt", now);
            r.put("artifacts", new ArrayList<Map<String, Object>>());
        }
        r.put("updatedAt", now);
        if (artifact != null && artifact.get("path") != null) {
            String loc = String.valueOf(artifact.get("path"));
            boolean published = !Boolean.FALSE.equals(artifact.get("published")) && !isTemporaryName(loc);
            boolean exists = artifact.get("existsOnDisk") == null || Boolean.TRUE.equals(artifact.get("existsOnDisk"));
            String state = !published ? "incomplete" : (exists ? String.valueOf(artifact.getOrDefault("fileState", "ok")) : "missing");
            Map<String, Object> a = new LinkedHashMap<>();
            a.put("path", loc);
            a.put("format", String.valueOf(artifact.getOrDefault("format", extOf(loc))));
            a.put("quality", artifact.get("quality"));
            a.put("qualityRank", SmartLibraryContract.qualityRank(artifact.get("quality")));
            a.put("size", artifact.get("size"));
            a.put("sha256", artifact.getOrDefault("sha256", ""));
            a.put("fileState", state);
            a.put("integrity", artifact.getOrDefault("integrity", "verified"));
            a.put("published", published);
            a.put("taskId", String.valueOf(artifact.getOrDefault("taskId", "")));
            List<Map<String, Object>> arts = artsOf(r);
            boolean replaced = false;
            for (int i = 0; i < arts.size(); i++) {
                if (loc.equals(arts.get(i).get("path"))) { arts.set(i, a); replaced = true; break; }
            }
            if (!replaced) arts.add(a);
            r.put("artifacts", arts);
            r.put("downloadedAt", now);
        }
        resources.put(rid, r);
        save();
        return rid;
    }

    private static String extOf(String path) {
        int dot = path.lastIndexOf('.');
        return dot >= 0 && dot > path.length() - 12 ? path.substring(dot + 1).toLowerCase(Locale.ROOT) : "";
    }

    @SuppressWarnings("unchecked")
    private static List<Map<String, Object>> artsOf(Map<String, Object> r) {
        List<Map<String, Object>> out = new ArrayList<>();
        for (Object o : castList(r.get("artifacts"))) if (o instanceof Map) out.add(castMap(o));
        return out;
    }

    static String summaryState(Map<String, Object> r) {
        List<Map<String, Object>> arts = artsOf(r);
        boolean hasPublished = false;
        for (Map<String, Object> a : arts) {
            if (!Boolean.TRUE.equals(a.get("published"))) continue;
            hasPublished = true;
            String st = String.valueOf(a.get("fileState"));
            if (("ok".equals(st) || "moved".equals(st)) && !Set.of("checksum_mismatch", "corrupt").contains(String.valueOf(a.get("integrity")))) {
                return "ok";
            }
        }
        for (Map<String, Object> a : arts) if ("incomplete".equals(a.get("fileState"))) return "incomplete";
        return hasPublished ? "issue" : "none";
    }

    synchronized Map<String, Object> query(String category, String text, int limit, int offset) {
        String q = text == null ? "" : text.trim().toLowerCase(Locale.ROOT);
        List<Map<String, Object>> matched = new ArrayList<>();
        for (Map<String, Object> r : resources.values()) {
            boolean hasPub = false;
            for (Map<String, Object> a : artsOf(r)) if (Boolean.TRUE.equals(a.get("published"))) hasPub = true;
            if (!hasPub) continue;
            String catOk = category;
            switch (category) {
                case "all": case "recent": break;
                case "opened": if (!isPos(r.get("lastOpenedAt"))) continue; break;
                case "favorite": if (!Boolean.TRUE.equals(r.get("favorite"))) continue; break;
                case "video": case "audio": case "image": case "comic": case "pan": case "file":
                    if (!category.equals(r.get("contentType"))) continue; break;
                case "issues": if (!"issue".equals(summaryState(r))) continue; break;
                default: break;
            }
            if (!q.isEmpty()) {
                String hay = (String.valueOf(r.get("title")) + " " + r.get("workTitle") + " " + r.get("author") + " " + castStrings(r.get("tags"))).toLowerCase(Locale.ROOT);
                if (!hay.contains(q)) continue;
            }
            Map<String, Object> copy = new LinkedHashMap<>(r);
            copy.put("summaryState", summaryState(r));
            matched.add(copy);
        }
        Collections.sort(matched, (a, b) -> Long.compare(num(b.get("updatedAt")), num(a.get("updatedAt"))));
        int total = matched.size();
        int from = Math.min(Math.max(0, offset), total);
        int to = Math.min(from + Math.max(1, limit), total);
        Map<String, Object> out = new LinkedHashMap<>();
        out.put("total", total);
        out.put("items", new ArrayList<>(matched.subList(from, to)));
        return out;
    }

    private static boolean isPos(Object v) { return v instanceof Number && ((Number) v).longValue() > 0; }
    private static long num(Object v) { return v instanceof Number ? ((Number) v).longValue() : 0L; }

    synchronized void setFavorite(List<String> ids, boolean fav) {
        for (String id : ids) if (resources.containsKey(id)) resources.get(id).put("favorite", fav);
        save();
    }

    synchronized void setTags(List<String> ids, List<String> add, List<String> remove) {
        for (String id : ids) {
            Map<String, Object> r = resources.get(id);
            if (r == null) continue;
            Set<String> tags = new LinkedHashSet<>(castStrings(r.get("tags")));
            for (String t : add) if (t != null && !t.trim().isEmpty()) tags.add(t.trim());
            for (String t : remove) tags.remove(t.trim());
            r.put("tags", new ArrayList<>(tags));
        }
        save();
    }

    synchronized boolean removeFromLibrary(List<String> ids) {
        // Removes index records ONLY, never deletes files.
        for (String id : ids) resources.remove(id);
        save();
        return true;
    }

    synchronized void markOpened(String id) {
        if (resources.containsKey(id)) { resources.get(id).put("lastOpenedAt", System.currentTimeMillis()); save(); }
    }

    // ------------------------------------------------------------------
    // Dedup matching (stable identity first; filename never auto-matches)
    // ------------------------------------------------------------------
    synchronized Map<String, Object> matchCandidate(Map<String, Object> cand) {
        Map<String, Object> out = new LinkedHashMap<>();
        String sourceId = String.valueOf(cand.getOrDefault("sourceId", ""));
        String workKey = String.valueOf(cand.getOrDefault("workKey", ""));
        String acct = String.valueOf(cand.getOrDefault("accountScope", ""));
        String ct = String.valueOf(cand.getOrDefault("contentType", "video"));
        String itemKey = itemKeyOf(cand);
        if (sourceId.isEmpty() || workKey.isEmpty()) {
            out.put("status", "unknown"); out.put("reason", "缺少稳定作品身份，不凭标题自动认定已下载");
            return out;
        }
        Map<String, Object> idIn = new LinkedHashMap<>();
        idIn.put("source_id", sourceId); idIn.put("work_key", workKey); idIn.put("item_key", itemKey);
        idIn.put("content_type", ct); idIn.put("account_scope", acct);
        String rid = (String) SmartLibraryContract.resourceIdentity(idIn).get("resourceId");
        Map<String, Object> r = resources.get(rid);
        if (r == null) {
            // Check queue claims (already downloading).
            String ck = claimKey(cand);
            Map<String, Object> cl = claims.get(ck);
            if (cl != null && "active".equals(cl.get("state"))) {
                out.put("status", "downloading"); out.put("taskId", cl.get("taskId"));
            } else {
                out.put("status", "not_downloaded");
            }
            out.put("resourceId", rid);
            return out;
        }
        out.put("resourceId", rid);
        int wantQ = cand.get("quality") != null ? SmartLibraryContract.qualityRank(cand.get("quality")) : 0;
        boolean hasOk = false, hasCorrupt = false, hasMissing = false, upgradeable = false, lowerOk = false;
        for (Map<String, Object> a : artsOf(r)) {
            if (!Boolean.TRUE.equals(a.get("published"))) continue;
            String st = String.valueOf(a.get("fileState"));
            if ("missing".equals(st)) hasMissing = true;
            else if ("hash_mismatch".equals(st) || "content_changed".equals(st)) hasCorrupt = true;
            else if (("ok".equals(st) || "moved".equals(st))) {
                hasOk = true;
                long qr = num(a.get("qualityRank"));
                if (wantQ > qr && wantQ > 0) { upgradeable = true; lowerOk = true; }
            }
        }
        if (hasOk) {
            if (upgradeable && !Boolean.TRUE.equals(cand.get("ignoreQuality"))) {
                out.put("status", "can_upgrade");
            } else {
                out.put("status", "downloaded_ok");
            }
        } else if (hasCorrupt) out.put("status", "file_corrupt");
        else if (hasMissing) out.put("status", "file_missing");
        else out.put("status", "needs_check");
        return out;
    }

    static String claimKey(Map<String, Object> cand) {
        String src = String.valueOf(cand.getOrDefault("sourceId", ""));
        String wk = String.valueOf(cand.getOrDefault("workKey", ""));
        String acct = String.valueOf(cand.getOrDefault("accountScope", ""));
        String ct = String.valueOf(cand.getOrDefault("contentType", "video"));
        String q = String.valueOf(cand.getOrDefault("quality", ""));
        String ik = itemKeyOf(cand);
        return SmartLibraryContract.sha256Hex(MiniJson.write(Arrays.asList(src, acct, wk, ik, ct, q)).getBytes(StandardCharsets.UTF_8));
    }

    synchronized boolean tryClaim(String claimKey, String owner) {
        Map<String, Object> c = claims.get(claimKey);
        if (c != null && ("active".equals(c.get("state")) || "reserved".equals(c.get("state")))) return false;
        Map<String, Object> nc = new LinkedHashMap<>();
        nc.put("state", "active"); nc.put("owner", owner); nc.put("taskId", ""); nc.put("at", System.currentTimeMillis());
        claims.put(claimKey, nc);
        save();
        return true;
    }

    synchronized void bindClaimTask(String claimKey, String taskId) {
        Map<String, Object> c = claims.get(claimKey);
        if (c != null) { c.put("taskId", taskId); c.put("state", "active"); save(); }
    }

    synchronized void reconcileClaims(Map<String, String> taskStatusById) {
        for (Map.Entry<String, Map<String, Object>> e : claims.entrySet()) {
            Map<String, Object> c = e.getValue();
            String tid = String.valueOf(c.getOrDefault("taskId", ""));
            if (tid.isEmpty()) continue;
            String st = taskStatusById.get(tid);
            if (st == null || Set.of("failed", "cancelled").contains(st)) {
                c.put("state", "released");
            }
        }
        save();
    }

    // ------------------------------------------------------------------
    // Subscription baseline + incremental (pure offline state machine)
    // ------------------------------------------------------------------
    synchronized Map<String, Object> applySubscriptionFetch(String subId, String mode, String actionMode,
                                                            List<String> stableKeys, boolean fetchOk,
                                                            boolean pageComplete, boolean autoConfirm) {
        Map<String, Object> out = new LinkedHashMap<>();
        Map<String, Object> sub = subscriptions.get(subId);
        if (sub == null) {
            sub = new LinkedHashMap<>();
            sub.put("mode", mode); sub.put("seen", new ArrayList<String>()); sub.put("baselineDone", false);
            subscriptions.put(subId, sub);
        }
        Set<String> seen = new LinkedHashSet<>(castStrings(sub.get("seen")));
        if (!fetchOk || !pageComplete) {
            out.put("outcome", "deferred"); out.put("seenCount", seen.size()); out.put("newCount", 0); out.put("queuedCount", 0);
            save();
            return out;
        }
        Set<String> cur = new LinkedHashSet<>(stableKeys);
        if (cur.isEmpty() && !seen.isEmpty() && !autoConfirm) {
            // Single transient empty response never wipes baseline.
            sub.put("state", "needs_confirm");
            out.put("outcome", "empty_suspect"); out.put("seenCount", seen.size()); out.put("newCount", 0); out.put("queuedCount", 0);
            save();
            return out;
        }
        if (!Boolean.TRUE.equals(sub.get("baselineDone"))) {
            sub.put("baselineDone", true);
            if ("future_only".equals(mode)) {
                sub.put("seen", new ArrayList<>(cur));
                out.put("outcome", "baseline"); out.put("newCount", 0); out.put("queuedCount", 0); out.put("seenCount", cur.size());
                save();
                return out;
            }
            // include_existing: queue all (bounded by caller budget; here report count).
            List<String> todo = new ArrayList<>(cur);
            sub.put("seen", new ArrayList<>(cur));
            int q = ("auto".equals(actionMode) && globalAutomationEnabled) ? todo.size() : 0;
            sub.put("pending", q > 0 ? new ArrayList<String>() : new ArrayList<>(todo));
            out.put("outcome", q > 0 ? "done_auto" : "needs_pick"); out.put("newCount", 0); out.put("queuedCount", q);
            out.put("seenCount", cur.size());
            save();
            return out;
        }
        List<String> fresh = new ArrayList<>();
        for (String k : cur) if (!seen.contains(k)) fresh.add(k);
        seen.addAll(cur);
        sub.put("seen", new ArrayList<>(seen));
        int queued = ("auto".equals(actionMode) && !globalAutomationPaused) ? fresh.size() : 0;
        List<String> pending = new ArrayList<>(castStrings(sub.get("pending")));
        if (queued == 0) pending.addAll(fresh);
        sub.put("pending", pending);
        out.put("outcome", queued > 0 ? "done_auto" : (fresh.isEmpty() ? "done" : "notified"));
        out.put("newCount", fresh.size()); out.put("queuedCount", queued); out.put("seenCount", seen.size());
        save();
        return out;
    }

    // ------------------------------------------------------------------
    // Automation rule evaluation + persistent event id dedup
    // ------------------------------------------------------------------
    void setGlobalAutomation(boolean enabled, boolean paused) {
        globalAutomationEnabled = enabled;
        globalAutomationPaused = paused;
        save();
    }

    synchronized Map<String, Object> evaluateRule(String ruleId, String eventId, Map<String, Object> trigger,
                                                 List<Map<String, Object>> conditions, List<Map<String, Object>> actions,
                                                 Map<String, Object> event, boolean dryRun) {
        Map<String, Object> out = new LinkedHashMap<>();
        String tType = String.valueOf(trigger.getOrDefault("type", ""));
        if (!tType.equals(event.get("eventType"))) { out.put("outcome", "trigger_mismatch"); return out; }
        String origin = String.valueOf(event.getOrDefault("originRuleId", ""));
        @SuppressWarnings("unchecked")
        List<String> chain = event.get("causalChain") instanceof List ? castStrings(event.get("causalChain")) : new ArrayList<>();
        if (Set.of("task_created", "download_succeeded", "file_verified").contains(tType)
                && (ruleId.equals(origin) || chain.contains(ruleId))) {
            out.put("outcome", "loop_guard_self"); return out;
        }
        if (chain.contains(ruleId)) { out.put("outcome", "loop_guard_chain"); return out; }
        if (num(event.get("depth")) >= 3) { out.put("outcome", "max_depth_reached"); return out; }
        if (!dryRun) {
            if (!globalAutomationEnabled || globalAutomationPaused) { out.put("outcome", "automation_disabled"); return out; }
            if (!processedEvents.add(ruleId + ":" + eventId)) { out.put("outcome", "duplicate_event"); return out; }
            save();
        }
        boolean ok = true;
        for (Map<String, Object> c : conditions) {
            Map<String, Object> ev = new LinkedHashMap<>(event);
            if (!ev.containsKey("network") && event.get("networkType") != null) ev.put("network", event.get("networkType"));
            if (!SmartLibraryContract.evalCondition(c, ev)) { ok = false; break; }
        }
        out.put("matched", ok);
        if (!ok) { out.put("outcome", "conditions_not_met"); return out; }
        List<String> planned = new ArrayList<>();
        for (Map<String, Object> a : actions) {
            String kind = String.valueOf(a.getOrDefault("kind", ""));
            if (Set.of("shell", "exec", "run_command", "delete_file", "overwrite", "run_script").contains(kind.toLowerCase(Locale.ROOT))) {
                out.put("outcome", "forbidden_action");
                return out;
            }
            planned.add(kind);
        }
        out.put("plannedActions", planned);
        out.put("outcome", dryRun ? "dry_run_ok" : "executed");
        return out;
    }

    synchronized int resourceCount() { return resources.size(); }
}
