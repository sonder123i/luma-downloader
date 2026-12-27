package app.link.mobile;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Base64;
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
    private boolean trustedMain, writeBlocked, saveFailed, importing, dirty;

    SmartLibraryIndex(File file) {
        this.file = file;
        load();
    }

    // Same encoding as RangeFile.hash / general task sourceHash. The library matches
    // local receipts only and never needs to reconstruct a user-supplied address.
    static String sourceHash(String source) {
        if (source == null || source.trim().isEmpty()) return "";
        try {
            return Base64.getUrlEncoder().withoutPadding().encodeToString(
                    MessageDigest.getInstance("SHA-256").digest(source.trim().getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException impossible) { throw new AssertionError(impossible); }
    }

    static void protectSubscription(Map<String, Object> sub) {
        String url = String.valueOf(sub.getOrDefault("url", "")).trim();
        String work = String.valueOf(sub.getOrDefault("workKey", "")).trim();
        String title = String.valueOf(sub.getOrDefault("title", "")).trim();
        if (title.isEmpty() || title.contains("://") || (!url.isEmpty() && title.contains(url)))
            sub.put("title", "未命名订阅");
        if (!url.isEmpty() || !work.isEmpty()) sub.put("sourceHash", sourceHash(url.isEmpty() ? work : url));
        sub.remove("url");
        sub.remove("workKey");
    }

    // Upgrade each prior generation independently. Replacing the main file alone
    // would rotate the unredacted version into the backup on the next save.
    static Map<String, Object> migrateSidecar(File source) throws IOException {
        Map<String, Object> root = readObject(source);
        if (!(root.get("subs") instanceof Map) || !(root.get("sourceUrls") instanceof Map)
                || !(root.get("relocated") instanceof Map)) throw new IOException("Invalid library metadata");
        String before = MiniJson.write(root);
        for (Object entry : castMap(root.get("subs")).values()) {
            if (!(entry instanceof Map)) throw new IOException("Invalid subscription metadata");
            protectSubscription(castMap(entry));
        }
        Map<String, Object> urls = castMap(root.get("sourceUrls"));
        Map<String, Object> hashes = castMap(root.get("sourceHashes"));
        for (String id : new ArrayList<>(urls.keySet())) {
            String value = String.valueOf(urls.get(id));
            // Only links generated from known, public comic identifiers may be reopened.
            if (!value.matches("https://mangadex[.]org/title/[0-9a-fA-F-]{32,36}")) {
                hashes.putIfAbsent(id, sourceHash(value));
                urls.remove(id);
            }
        }
        root.put("sourceHashes", hashes);
        String after = MiniJson.write(root);
        if (!before.equals(after)) replaceFile(source, after.getBytes(StandardCharsets.UTF_8));
        return root;
    }

    static Map<String, Object> readObject(File source) throws IOException {
        Object raw = MiniJson.parse(new String(Files.readAllBytes(source.toPath()), StandardCharsets.UTF_8));
        if (!(raw instanceof Map) || !Long.valueOf(SCHEMA).equals(castMap(raw).get("schema")))
            throw new IOException("Unknown library schema");
        return castMap(raw);
    }

    static void replaceFile(File destination, byte[] bytes) throws IOException {
        File tmp = new File(destination.getParentFile(), destination.getName() + ".writing");
        try (FileOutputStream out = new FileOutputStream(tmp)) {
            out.write(bytes);
            out.getFD().sync();
        }
        Files.move(tmp.toPath(), destination.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
    }

    private synchronized void load() {
        if (file == null) return;
        resources.clear(); claims.clear(); subscriptions.clear(); processedEvents.clear();
        globalAutomationEnabled = globalAutomationPaused = trustedMain = writeBlocked = false;
        for (String suffix : Arrays.asList("", ".bak", ".tmp")) {
            File source = new File(file.getParentFile(), file.getName() + suffix);
            if (!source.exists()) continue;
            try {
                Map<String, Object> root = readObject(source);
                for (String table : Arrays.asList("resources", "claims", "subscriptions")) {
                    if (!(root.get(table) instanceof Map)) throw new IOException("Missing library table");
                    for (Object row : castMap(root.get(table)).values())
                        if (!(row instanceof Map)) throw new IOException("Malformed library row");
                }
                castMap(root.get("resources")).forEach((key, row) -> resources.put(key, castMap(row)));
                castMap(root.get("claims")).forEach((key, row) -> claims.put(key, castMap(row)));
                castMap(root.get("subscriptions")).forEach((key, row) -> subscriptions.put(key, castMap(row)));
                processedEvents.addAll(castStrings(root.get("processedEvents")));
                globalAutomationEnabled = Boolean.TRUE.equals(root.get("automationEnabled"));
                globalAutomationPaused = Boolean.TRUE.equals(root.get("automationPaused"));
                trustedMain = suffix.isEmpty();
                writeBlocked = false;
                return;
            } catch (IOException | RuntimeException unreadable) {
                writeBlocked = true;
            }
        }
    }

    synchronized boolean storageFailed() { return writeBlocked || saveFailed; }

    synchronized boolean importBatch(Runnable collect) {
        if (importing || writeBlocked) return false;
        importing = true;
        dirty = false;
        try {
            collect.run();
        } catch (RuntimeException failed) {
            load();
            throw failed;
        } finally { importing = false; }
        return !dirty || save();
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

    private synchronized boolean save() {
        if (file == null) return true;
        if (importing) { dirty = true; return true; }
        if (writeBlocked) { load(); return false; }
        Map<String, Object> root = new LinkedHashMap<>();
        root.put("schema", SCHEMA);
        root.put("resources", resources);
        root.put("claims", claims);
        root.put("subscriptions", subscriptions);
        root.put("processedEvents", new ArrayList<String>(processedEvents));
        root.put("automationEnabled", globalAutomationEnabled);
        root.put("automationPaused", globalAutomationPaused);
        File bak = new File(file.getParentFile(), file.getName() + ".bak");
        try {
            if (file.getParentFile() != null) file.getParentFile().mkdirs();
            byte[] bytes = MiniJson.write(root).getBytes(StandardCharsets.UTF_8);
            if (trustedMain) replaceFile(bak, Files.readAllBytes(file.toPath()));
            replaceFile(file, bytes);
            trustedMain = true;
            saveFailed = false;
            return true;
        } catch (IOException | RuntimeException failed) {
            load();
            saveFailed = true;
            return false;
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

    // A probe belongs to the displayed file, not to every version of a resource.
    // Keep only its fingerprint here: a relocated SAF URI belongs in the sidecar.
    static String observedState(Map<String, ?> row, String locator) {
        Object state = row.get("observedState");
        return state instanceof String && sourceHash(locator).equals(row.get("observedLocator"))
                ? (String) state : "";
    }

    synchronized boolean recordProbe(String id, String locator, String current, String state) {
        Map<String, Object> row = resources.get(id);
        if (row == null || locator.isEmpty() || !locator.equals(current)
                || !Arrays.asList("missing", "uri_revoked", "permission_denied", "ok").contains(state)) return false;
        if (state.equals(observedState(row, locator))) return true;
        row.put("observedLocator", sourceHash(locator));
        row.put("observedState", state);
        for (Map<String, Object> a : artsOf(row)) {
            if (Boolean.TRUE.equals(a.get("published")) && locator.equals(a.get("path")))
                a.put("fileState", state);
        }
        return save();
    }

    // A retry after an interrupted sidecar write must match both the original
    // general download and its published artifact, never a reused URI alone.
    static void restoreSourceHash(Map<String, String> hashes, Map<String, ?> row,
                                  String uri, String taskId, String hash) {
        if (row == null || !("general:" + uri).equals(row.get("workKey"))
                || taskId.isEmpty() || !hash.matches("[a-zA-Z0-9_-]{43}")) return;
        String id = (String) row.get("resourceId");
        if (id == null || hashes.containsKey(id)) return;
        for (Object raw : castList(row.get("artifacts"))) {
            Map<String, Object> artifact = castMap(raw);
            if (Boolean.TRUE.equals(artifact.get("published")) && uri.equals(artifact.get("path"))
                    && taskId.equals(artifact.get("taskId"))) {
                hashes.put(id, hash);
                return;
            }
        }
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
        int to = from + Math.min(Math.max(1, limit), total - from);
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
        return save();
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
        return applySubscriptionFetch(subId, mode, actionMode, stableKeys, fetchOk, pageComplete, autoConfirm,
                Collections.emptySet());
    }

    // A request to automate is never evidence that an item was accepted. The local
    // library has no network queue; a producer must supply explicit accepted keys.
    synchronized Map<String, Object> applySubscriptionFetch(String subId, String mode, String actionMode,
                                                            List<String> stableKeys, boolean fetchOk,
                                                            boolean pageComplete, boolean autoConfirm,
                                                            Set<String> acceptedKeys) {
        Map<String, Object> out = new LinkedHashMap<>();
        Map<String, Object> sub = subscriptions.get(subId);
        if (sub == null) {
            sub = new LinkedHashMap<>();
            sub.put("mode", mode); sub.put("seen", new ArrayList<String>()); sub.put("baselineDone", false);
            subscriptions.put(subId, sub);
        }
        Set<String> seen = new LinkedHashSet<>(castStrings(sub.get("seen")));
        int oldCount = seen.size();
        if (!fetchOk || !pageComplete) {
            out.put("outcome", "deferred"); out.put("seenCount", seen.size()); out.put("newCount", 0); out.put("queuedCount", 0);
            return out;
        }
        Set<String> cur = new LinkedHashSet<>(stableKeys);
        if (cur.isEmpty() && !seen.isEmpty()) {
            // Single transient empty response never wipes baseline.
            sub.put("state", "needs_confirm");
            out.put("outcome", "empty_suspect"); out.put("seenCount", seen.size()); out.put("newCount", 0); out.put("queuedCount", 0);
            return out;
        }
        boolean first = !Boolean.TRUE.equals(sub.get("baselineDone"));
        boolean baseline = first && "future_only".equals(mode);
        sub.put("baselineDone", true);
        Set<String> fresh = new LinkedHashSet<>(cur);
        fresh.removeAll(seen);
        if (baseline) fresh.clear();
        seen.addAll(cur);
        sub.put("seen", new ArrayList<>(seen));
        Set<String> pending = new LinkedHashSet<>(castStrings(sub.get("pending")));
        pending.addAll(fresh);
        int before = pending.size();
        boolean authorized = "auto".equals(actionMode) && autoConfirm && globalAutomationEnabled && !globalAutomationPaused;
        if (authorized) pending.removeIf(key -> cur.contains(key) && acceptedKeys.contains(key));
        int queued = before - pending.size();
        sub.put("pending", new ArrayList<>(pending));
        if (!save()) {
            out.put("outcome", "deferred"); out.put("seenCount", oldCount); out.put("newCount", 0); out.put("queuedCount", queued);
            return out;
        }
        String outcome = baseline ? "baseline" : queued > 0 && pending.isEmpty() ? "done_auto"
                : !pending.isEmpty() && (first || authorized) ? "needs_pick" : fresh.isEmpty() ? "done" : "notified";
        out.put("outcome", outcome);
        out.put("pendingCount", pending.size());
        out.put("newCount", fresh.size()); out.put("queuedCount", queued); out.put("seenCount", seen.size());
        return out;
    }

    // ------------------------------------------------------------------
    // Automation rule evaluation + persistent event id dedup
    // ------------------------------------------------------------------
    synchronized void setGlobalAutomation(boolean enabled, boolean paused) {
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

    synchronized Map<String, Object> findResource(String id) {
        Map<String, Object> r = resources.get(id);
        if (r == null) return null;
        Map<String, Object> copy = new LinkedHashMap<>(r);
        copy.put("summaryState", summaryState(r));
        return copy;
    }

    synchronized int resourceCount() { return resources.size(); }
}
