package app.link.mobile;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Pure-JVM checks for smart-library-v1 contract and SmartLibraryIndex behavior.
 * Reads the exact shared fixture generated from Python — no expected values are
 * recomputed here; every assertion is printed by caseId on failure.
 */
public final class SmartLibraryChecks {
    private static int checks = 0;

    public static void main(String[] args) throws Exception {
        if (args.length < 2) throw new IllegalArgumentException("usage: SmartLibraryChecks fixture.json runDir");
        File fixture = new File(args[0]);
        File runDir = new File(args[1]);
        runDir.mkdirs();
        String json = readAll(fixture);
        Map<String, Object> root = map(MiniJson.parse(json));
        require("smart-library-v1".equals(root.get("contract")), "contract name mismatch");
        require(Long.valueOf(1).equals(root.get("version")), "fixture version mismatch");

        // The title fallback and lookup key both used to contain the complete input.
        String privateSource = "https://example.invalid/private-path?custom=synthetic-marker#opaque";
        {
            File history = new File(runDir, "probe-index.json");
            SmartLibraryIndex library = new SmartLibraryIndex(history);
            String uri = "content://synthetic/old", newer = "content://synthetic/rebound";
            String rid = library.upsertResource(mapOf("sourceId", "general-file", "workKey", "general:" + uri,
                    "itemKey", "main", "contentType", "file"), mapOf("path", uri, "taskId", "t1"));
            require(library.recordProbe(rid, uri, uri, "missing"), "missing probe save");
            library = new SmartLibraryIndex(history);
            require("missing".equals(SmartLibraryIndex.observedState(library.findResource(rid), uri))
                    && list(library.query("issues", "", 5, 0).get("items")).size() == 1, "missing after restart");
            require(SmartLibraryIndex.observedState(library.findResource(rid), newer).isEmpty(), "old probe on new locator");
            require(library.recordProbe(rid, newer, newer, "uri_revoked")
                    && !library.recordProbe(rid, uri, newer, "ok"), "stale probe accepted");
            require("uri_revoked".equals(SmartLibraryIndex.observedState(library.findResource(rid), newer))
                    && !readAll(history).contains(newer), "SAF locator leaked or stale result replaced probe");
            require(library.recordProbe(rid, uri, uri, "ok")
                    && list(library.query("issues", "", 5, 0).get("items")).isEmpty(), "resolved issue still listed");
            // Simulate an already committed index but no sidecar, then replay a general receipt.
            Map<String, String> repaired = new HashMap<>();
            String digest = SmartLibraryIndex.sourceHash(privateSource);
            Map<String, Object> existing = library.findResource(rid);
            SmartLibraryIndex.restoreSourceHash(repaired, existing, uri, "other", digest);
            SmartLibraryIndex.restoreSourceHash(repaired, existing, newer, "t1", digest);
            SmartLibraryIndex.restoreSourceHash(repaired, existing, uri, "t1", privateSource);
            require(repaired.isEmpty(), "unrelated or unsafe receipt accepted");
            SmartLibraryIndex.restoreSourceHash(repaired, existing, uri, "t1", digest);
            SmartLibraryIndex.restoreSourceHash(repaired, existing, uri, "t1", SmartLibraryIndex.sourceHash("other"));
            require(digest.equals(repaired.get(rid)) && repaired.size() == 1 && library.resourceCount() == 1,
                    "repeated sync did not repair exactly one missing digest");
        }
        for (String suffix : Arrays.asList("", ".bak", ".tmp")) {
            File generation = new File(runDir, "library-sidecar.json" + suffix);
            Map<String, Object> old = mapOf("schema", 1L, "relocated", mapOf("doc", "content://local/1"),
                    "subs", mapOf("s", mapOf("url", privateSource, "workKey", privateSource,
                            "title", privateSource, "seenCount", 5L, "paused", true)),
                    "sourceUrls", mapOf("download", privateSource));
            java.nio.file.Files.write(generation.toPath(), MiniJson.write(old).getBytes(StandardCharsets.UTF_8));
            Map<String, Object> migrated = SmartLibraryIndex.migrateSidecar(generation);
            String sanitized = readAll(generation);
            require(!sanitized.contains("synthetic-marker") && !sanitized.contains("private-path"), "private metadata retained");
            Map<String, Object> row = map(map(migrated.get("subs")).get("s"));
            require(SmartLibraryIndex.sourceHash(privateSource).equals(row.get("sourceHash"))
                    && row.get("sourceHash").equals(map(migrated.get("sourceHashes")).get("download")), "lookup hash mismatch");
            require(Boolean.TRUE.equals(row.get("paused")) && Long.valueOf(5).equals(row.get("seenCount"))
                    && "content://local/1".equals(map(migrated.get("relocated")).get("doc")), "migration dropped local metadata");
            SmartLibraryIndex.migrateSidecar(generation);
            require(sanitized.equals(readAll(generation)), "migration not idempotent");
        }

        // A. Identity cases
        for (Object item : list(root.get("identityCases"))) {
            Map<String, Object> c = map(item);
            String caseId = str(c.get("caseId"));
            Map<String, Object> got = SmartLibraryContract.resourceIdentity(map(c.get("input")));
            require(str(got.get("resourceId")).equals(str(c.get("resourceId"))), caseId + " resourceId mismatch");
            require(str(got.get("workId")).equals(str(c.get("workId"))), caseId + " workId mismatch");
        }
        // Title-only difference must not change identity (I01 vs I02), account/source must change it.
        Map<String, Object> i1 = map(list(root.get("identityCases")).get(0));
        Map<String, Object> i2 = map(list(root.get("identityCases")).get(1));
        Map<String, Object> i3 = map(list(root.get("identityCases")).get(2));
        Map<String, Object> i4 = map(list(root.get("identityCases")).get(3));
        require(str(i1.get("resourceId")).equals(str(i2.get("resourceId"))), "I01/I02 rename must keep same identity");
        require(!str(i1.get("resourceId")).equals(str(i3.get("resourceId"))), "different account must NOT share identity");
        require(!str(i1.get("resourceId")).equals(str(i4.get("resourceId"))), "same title/workKey on different source must be independent");

        // B. URL identity cases
        for (Object item : list(root.get("urlIdentityCases"))) {
            Map<String, Object> c = map(item);
            String caseId = str(c.get("caseId"));
            Map<String, Object> got = SmartLibraryContract.identityFromUrl(str(c.get("url")));
            require(got != null, caseId + " url identity null");
            require(str(got.get("resourceId")).equals(str(c.get("resourceId"))), caseId + " url resourceId mismatch: " + got.get("resourceId") + " vs " + c.get("resourceId"));
            require(str(got.get("sourceUrl")).equals(str(c.get("sourceUrl"))), caseId + " sourceUrl must be sanitized");
            require(!str(got.get("sourceUrl")).contains("token="), caseId + " sourceUrl leaked token");
        }
        Map<String, Object> u0 = SmartLibraryContract.identityFromUrl(str(map(list(root.get("urlIdentityCases")).get(0)).get("url")));
        Map<String, Object> u1 = SmartLibraryContract.identityFromUrl(str(map(list(root.get("urlIdentityCases")).get(1)).get("url")));
        require(str(u0.get("resourceId")).equals(str(u1.get("resourceId"))), "U01 and U02 temp query must normalize to same resource");

        // C. Template cases
        for (Object item : list(root.get("templateCases"))) {
            Map<String, Object> c = map(item);
            String caseId = str(c.get("caseId"));
            Map<String, Object> expected = map(c.get("expected"));
            Map<String, Object> got = SmartLibraryContract.planRelative(
                str(c.get("template")), map(c.get("fields")), str(c.get("ext")), str(c.get("category")));
            require(Boolean.valueOf(str(expected.get("ok"))).equals(got.get("ok")), caseId + " ok mismatch");
            require(str(expected.get("relPath")).equals(str(got.get("relPath"))),
                caseId + " relPath mismatch: expected=" + expected.get("relPath") + " got=" + got.get("relPath"));
            require(str(expected.get("filename")).equals(str(got.get("filename"))), caseId + " filename mismatch");
            require(str(expected.get("ext")).equals(str(got.get("ext"))), caseId + " ext mismatch");
            require(!str(got.get("relPath")).contains(".."), caseId + " traversal in relPath");
        }
        for (Object bad : list(root.get("invalidTemplates"))) {
            String err = SmartLibraryContract.validateTemplate(str(bad));
            require(!err.isEmpty(), "invalid template accepted: " + bad);
        }

        // D. Automation condition cases
        for (Object item : list(root.get("conditionCases"))) {
            Map<String, Object> c = map(item);
            String caseId = str(c.get("caseId"));
            boolean expected = Boolean.TRUE.equals(c.get("expected"));
            boolean all = true;
            for (Object co : list(c.get("conditions"))) {
                if (!SmartLibraryContract.evalCondition(map(co), map(c.get("event")))) all = false;
            }
            require(all == expected, caseId + " condition result mismatch");
        }

        // E. SmartLibraryIndex behavior: ingest, dedup, tags, removal, restart persistence
        File idxFile = new File(runDir, "smart-index.json");
        SmartLibraryIndex idx = new SmartLibraryIndex(idxFile);
        Map<String, Object> cand1 = new LinkedHashMap<>();
        cand1.put("sourceId", "bilibili"); cand1.put("workKey", "BVX"); cand1.put("part", 1);
        cand1.put("contentType", "video"); cand1.put("title", "第一集"); cand1.put("quality", 720);
        Map<String, Object> art1 = new LinkedHashMap<>();
        art1.put("path", new File(runDir, "ep1.mp4").getAbsolutePath());
        art1.put("format", "mp4"); art1.put("quality", 720); art1.put("existsOnDisk", true);
        art1.put("fileState", "ok"); art1.put("integrity", "verified");
        String rid1 = idx.upsertResource(cand1, art1);
        File batchFile = new File(runDir, "batch.json");
        SmartLibraryIndex batch = new SmartLibraryIndex(batchFile);
        require(batch.importBatch(() -> {
            batch.upsertResource(cand1, art1);
            batch.upsertResource(mapOf("workKey", "second"), art1);
            require(!batchFile.exists(), "batch wrote per-item snapshots");
        }), "batch commit failed");
        require(new SmartLibraryIndex(batchFile).resourceCount() == 2, "batch not durable");
        java.nio.file.Files.move(batchFile.toPath(), new File(runDir, "batch.json.bak").toPath());
        SmartLibraryIndex restored = new SmartLibraryIndex(batchFile);
        require(restored.resourceCount() == 2 && restored.findResource(rid1) != null, "backup not recovered");
        require(list(restored.query("audio", "", 10, 0).get("items")).isEmpty()
                        && "第一集".equals(restored.findResource(rid1).get("title"))
                        && restored.findResource("not-indexed") == null,
                "filter hid detail or made a missing item appear indexed");
        restored.setFavorite(Arrays.asList(rid1), true);
        require(new SmartLibraryIndex(batchFile).resourceCount() == 2, "backup lost after first commit");
        java.nio.file.Files.createDirectory(new File(runDir, "batch.json.writing").toPath());
        require(!restored.importBatch(() -> restored.upsertResource(mapOf("workKey", "blocked"), art1)),
                "failed commit acknowledged");
        require(restored.storageFailed() && restored.resourceCount() == 2, "failed import survived rollback");
        require(new SmartLibraryIndex(batchFile).resourceCount() == 2, "failed import damaged index");
        File malformed = new File(runDir, "bad.json");
        java.nio.file.Files.write(malformed.toPath(), "{".getBytes(StandardCharsets.UTF_8));
        SmartLibraryIndex blocked = new SmartLibraryIndex(malformed);
        require(blocked.storageFailed() && !blocked.importBatch(() -> blocked.upsertResource(cand1, art1))
                        && "{".equals(readAll(malformed)),
                "unreadable library replaced with new index");
        // Temp file never counted as published product:
        Map<String, Object> candTmp = new LinkedHashMap<>();
        candTmp.put("sourceId", "bilibili"); candTmp.put("workKey", "BVTMP"); candTmp.put("part", 1);
        candTmp.put("contentType", "video"); candTmp.put("title", "半成品");
        Map<String, Object> artTmp = new LinkedHashMap<>();
        artTmp.put("path", new File(runDir, "x.mp4.part").getAbsolutePath());
        artTmp.put("existsOnDisk", true);
        idx.upsertResource(candTmp, artTmp);
        require(((Number) idx.query("all", "", 50, 0).get("total")).intValue() == 1, "temp .part file entered library");

        Map<String, Object> same = idx.matchCandidate(cand1);
        require("downloaded_ok".equals(same.get("status")), "dedup downloaded_ok failed: " + same.get("status"));
        Map<String, Object> up = new LinkedHashMap<>(cand1); up.put("quality", 1080);
        require("can_upgrade".equals(idx.matchCandidate(up).get("status")), "upgrade detection failed");
        Map<String, Object> otherSource = new LinkedHashMap<>(cand1); otherSource.put("sourceId", "otherSite");
        require("not_downloaded".equals(idx.matchCandidate(otherSource).get("status")), "different source merged by title!");

        // Queue claim dedup across owners + restart reconciliation.
        String ck = SmartLibraryIndex.claimKey(cand1);
        require(idx.tryClaim(ck, "manual"), "first claim must succeed");
        require(!idx.tryClaim(ck, "subscription"), "subscription duplicate claim must fail");
        require(!idx.tryClaim(ck, "rule"), "rule duplicate claim must fail");
        idx.bindClaimTask(ck, "task-9");

        // Subscriptions: first failure no baseline, baseline, reorder, empty protect.
        Map<String, Object> s0 = idx.applySubscriptionFetch("subA", "future_only", "notify_only", Arrays.asList("k1", "k2"), false, true, false);
        require("deferred".equals(s0.get("outcome")) && ((Number) s0.get("seenCount")).intValue() == 0, "failed first fetch created baseline");
        Map<String, Object> s1 = idx.applySubscriptionFetch("subA", "future_only", "notify_only", Arrays.asList("k1", "k2"), true, true, false);
        require("baseline".equals(s1.get("outcome")) && ((Number) s1.get("newCount")).intValue() == 0, "baseline must not auto-download history");
        Map<String, Object> s2 = idx.applySubscriptionFetch("subA", "future_only", "notify_only", Arrays.asList("k2", "k1"), true, true, false);
        require(((Number) s2.get("newCount")).intValue() == 0, "reorder must not create new items");
        Map<String, Object> s3 = idx.applySubscriptionFetch("subA", "future_only", "notify_only", new ArrayList<>(), true, true, false);
        require("empty_suspect".equals(s3.get("outcome")) && ((Number) s3.get("seenCount")).intValue() == 2, "empty response wiped baseline");

        List<String> both = Arrays.asList("a", "b");
        java.util.Set<String> receipts = new java.util.HashSet<>(both);
        Map<String,Object> off = idx.applySubscriptionFetch("off", "future_only", "auto", Arrays.asList("a"), true, true, true);
        require("baseline".equals(off.get("outcome")), "first future-only auto check must not enqueue");
        off = idx.applySubscriptionFetch("off", "future_only", "auto", both, true, true, true, receipts);
        require(Integer.valueOf(0).equals(off.get("queuedCount")) && Integer.valueOf(1).equals(off.get("pendingCount")), "global disabled bypass");
        idx.setGlobalAutomation(true, true);
        Map<String,Object> paused = idx.applySubscriptionFetch("partial", "include_existing", "auto", both, true, true, true, receipts);
        require(Integer.valueOf(0).equals(paused.get("queuedCount")) && Integer.valueOf(2).equals(paused.get("pendingCount")), "pause bypass");
        idx.setGlobalAutomation(true, false);
        Map<String,Object> unconfirmed = idx.applySubscriptionFetch("partial", "include_existing", "auto", both, true, true, false, receipts);
        require(Integer.valueOf(0).equals(unconfirmed.get("queuedCount")), "unconfirmed auto execution");
        Map<String,Object> noReceipt = idx.applySubscriptionFetch("partial", "include_existing", "auto", both, true, true, true);
        require(Integer.valueOf(0).equals(noReceipt.get("queuedCount")), "reported queue without receipt");
        Map<String,Object> partial = idx.applySubscriptionFetch("partial", "include_existing", "auto", both, true, true, true,
                java.util.Collections.singleton("a"));
        require(Integer.valueOf(1).equals(partial.get("queuedCount")) && Integer.valueOf(1).equals(partial.get("pendingCount")),
                "unaccepted item lost");
        Map<String,Object> incomplete = idx.applySubscriptionFetch("partial", "include_existing", "auto", Arrays.asList("c"), true, false, true);
        require("deferred".equals(incomplete.get("outcome")) && Integer.valueOf(2).equals(incomplete.get("seenCount")), "partial page changed baseline");
        Map<String,Object> remaining = new SmartLibraryIndex(idxFile).applySubscriptionFetch("partial", "include_existing", "auto", both, true, true, true, receipts);
        require(Integer.valueOf(1).equals(remaining.get("queuedCount")) && Integer.valueOf(0).equals(remaining.get("pendingCount")),
                "pending item lost or accepted twice");

        // Automation: loop guard, persistent event dedup, forbidden action, dry-run zero side effects.
        Map<String, Object> trig = mapOf("type", "task_created");
        List<Map<String, Object>> conds = new ArrayList<>();
        conds.add(mapOf("kind", "network_is", "value", "wifi"));
        List<Map<String, Object>> acts = new ArrayList<>();
        acts.add(mapOf("kind", "enqueue"));
        Map<String, Object> ev = mapOf("eventType", "task_created", "network", "wifi", "title", "样本", "originRuleId", "ruleX");
        require("loop_guard_self".equals(idx.evaluateRule("ruleX", "e1", trig, conds, acts, ev, true).get("outcome")), "self loop not blocked");
        Map<String, Object> ev2 = mapOf("eventType", "task_created", "network", "wifi", "title", "样本");
        require("dry_run_ok".equals(idx.evaluateRule("ruleY", "e2", trig, conds, acts, ev2, true).get("outcome")), "dry run failed");

        // Reload from disk -> persistence works (favorites, claims, baseline, processedEvents).
        idx.setFavorite(Arrays.asList(rid1), true);
        idx.setGlobalAutomation(true, false);
        Map<String, Object> ev3 = mapOf("eventType", "task_created", "network", "wifi", "title", "另一个");
        require("executed".equals(idx.evaluateRule("ruleZ", "persist-evt-1", trig, conds, acts, ev3, false).get("outcome")), "first automation execution failed");
        require("duplicate_event".equals(idx.evaluateRule("ruleZ", "persist-evt-1", trig, conds, acts, ev3, false).get("outcome")), "same-process duplicate event not blocked");

        SmartLibraryIndex idxReloaded = new SmartLibraryIndex(idxFile);
        require(((Number) idxReloaded.query("favorite", "第一集", 10, 0).get("total")).intValue() == 1, "favorite/search lost after reload");
        require(!idxReloaded.tryClaim(ck, "after_restart"), "claim lost after restart");
        Map<String, Object> s4 = idxReloaded.applySubscriptionFetch("subA", "future_only", "notify_only", Arrays.asList("k1", "k2", "k3"), true, true, false);
        require(((Number) s4.get("newCount")).intValue() == 1, "subscription seen lost after restart");
        require("duplicate_event".equals(idxReloaded.evaluateRule("ruleZ", "persist-evt-1", trig, conds, acts, ev3, false).get("outcome")), "processed event not deduped after restart");

        // Unknown condition kind -> never triggers even if in rule list.
        List<Map<String, Object>> badConds = new ArrayList<>();
        badConds.add(mapOf("kind", "eval_shell", "value", "true"));
        require("conditions_not_met".equals(idxReloaded.evaluateRule("ruleZ", "unknown-cond", trig, badConds, acts, ev3, false).get("outcome")), "unknown condition triggered rule");
        // Forbidden action -> blocked.
        List<Map<String, Object>> badActs = new ArrayList<>();
        badActs.add(mapOf("kind", "delete_file"));
        require("forbidden_action".equals(idxReloaded.evaluateRule("ruleZ", "bad-act", trig, conds, badActs, ev3, false).get("outcome")), "forbidden action accepted");

        // F. Clean index boundary: same filename, same size, different content; repeat sync; remove one without touching other or disk files.
        File cleanDir = new File(runDir, "clean-boundary");
        File dirA = new File(cleanDir, "folder-a");
        File dirB = new File(cleanDir, "folder-b");
        dirA.mkdirs();
        dirB.mkdirs();
        File fileA = new File(dirA, "sample.bin");
        File fileB = new File(dirB, "sample.bin");
        byte[] bytesA = "CONTENT-AAAA-1234".getBytes(StandardCharsets.UTF_8);
        byte[] bytesB = "CONTENT-BBBB-5678".getBytes(StandardCharsets.UTF_8);
        require(bytesA.length == bytesB.length, "boundary test files must have equal size");
        java.nio.file.Files.write(fileA.toPath(), bytesA);
        java.nio.file.Files.write(fileB.toPath(), bytesB);
        String shaA = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";
        String shaB = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb";

        File cleanIdxFile = new File(cleanDir, "clean-index.json");
        SmartLibraryIndex cleanIdx = new SmartLibraryIndex(cleanIdxFile);
        String uriA = "content://media/external/downloads/9001";
        String uriB = "content://media/external/downloads/9002";
        String ridA = cleanIdx.upsertResource(
            mapOf("sourceId", "general-file", "workKey", "general:" + uriA, "itemKey", "main",
                  "contentType", "file", "title", "sample", "workTitle", "sample"),
            mapOf("path", uriA, "format", "bin", "size", (long) bytesA.length, "sha256", shaA,
                  "published", true, "existsOnDisk", true, "fileState", "ok"));
        String ridB = cleanIdx.upsertResource(
            mapOf("sourceId", "general-file", "workKey", "general:" + uriB, "itemKey", "main",
                  "contentType", "file", "title", "sample", "workTitle", "sample"),
            mapOf("path", uriB, "format", "bin", "size", (long) bytesB.length, "sha256", shaB,
                  "published", true, "existsOnDisk", true, "fileState", "ok"));
        require(!ridA.equals(ridB), "same-name same-size different-content samples collapsed into one id");
        require(cleanIdx.resourceCount() == 2, "clean first sync must keep both samples");

        // Second sync with the exact same two items must remain idempotent (count stays 2).
        String ridA2 = cleanIdx.upsertResource(
            mapOf("sourceId", "general-file", "workKey", "general:" + uriA, "itemKey", "main",
                  "contentType", "file", "title", "sample", "workTitle", "sample"),
            mapOf("path", uriA, "format", "bin", "size", (long) bytesA.length, "sha256", shaA,
                  "published", true, "existsOnDisk", true, "fileState", "ok"));
        String ridB2 = cleanIdx.upsertResource(
            mapOf("sourceId", "general-file", "workKey", "general:" + uriB, "itemKey", "main",
                  "contentType", "file", "title", "sample", "workTitle", "sample"),
            mapOf("path", uriB, "format", "bin", "size", (long) bytesB.length, "sha256", shaB,
                  "published", true, "existsOnDisk", true, "fileState", "ok"));
        require(ridA.equals(ridA2) && ridB.equals(ridB2) && cleanIdx.resourceCount() == 2,
                "repeat sync duplicated same-name same-size entries");

        // Remove only the first entry from the library; the second entry and both disk files must survive unchanged.
        require(cleanIdx.removeFromLibrary(Arrays.asList(ridA)), "removing first boundary sample failed");
        SmartLibraryIndex cleanReloaded = new SmartLibraryIndex(cleanIdxFile);
        require(cleanReloaded.resourceCount() == 1, "remaining sample count mismatch after removing one");
        require(cleanReloaded.findResource(ridA) == null && cleanReloaded.findResource(ridB) != null,
                "removing first sample affected second sample");
        require(Arrays.equals(bytesA, java.nio.file.Files.readAllBytes(fileA.toPath())),
                "removing from library altered or deleted first disk file");
        require(Arrays.equals(bytesB, java.nio.file.Files.readAllBytes(fileB.toPath())),
                "removing from library altered or deleted second disk file");

        System.out.println("PASS smart-library-v1 java checks (" + checks + " assertions)");
    }

    private static Map<String, Object> mapOf(Object... kv) {
        Map<String, Object> m = new HashMap<>();
        for (int i = 0; i < kv.length; i += 2) m.put(String.valueOf(kv[i]), kv[i + 1]);
        return m;
    }

    private static String extName(String s) { return s; }

    private static void require(boolean cond, String msg) {
        checks++;
        if (!cond) throw new AssertionError(msg);
    }

    private static String readAll(File f) throws Exception {
        try (FileInputStream in = new FileInputStream(f)) {
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) >= 0) bos.write(buf, 0, n);
            return bos.toString(StandardCharsets.UTF_8.name());
        }
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> map(Object o) { return (Map<String, Object>) o; }

    @SuppressWarnings("unchecked")
    private static List<Object> list(Object o) { return (List<Object>) o; }

    private static String str(Object o) { return String.valueOf(o); }
}
