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
