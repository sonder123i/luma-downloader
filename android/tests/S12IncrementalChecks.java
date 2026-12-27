package app.link.mobile;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;

/** Offline JVM checks for S12 incremental ledger, diff fingerprints and editable saved plan. */
final class S12IncrementalChecks {
    private static int checks = 0;

    private static void check(boolean ok, String msg) {
        checks++;
        if (!ok) throw new AssertionError(msg);
    }

    private static void expectIllegalArgument(Runnable action, String msg) {
        try {
            action.run();
        } catch (IllegalArgumentException expected) {
            checks++;
            return;
        }
        throw new AssertionError(msg + "：未抛出 IllegalArgumentException");
    }

    private static String url(String path, String query) {
        return "https://cdn.example.invalid" + path + (query.isEmpty() ? "" : "?" + query);
    }

    private static CnIncrementalPlan.WorkItem gallery(String id, String title, boolean available,
                                                      String... imageUrls) {
        return new CnIncrementalPlan.WorkItem(id, title, "author-1", 1_700_000_000_000L,
                Arrays.asList(imageUrls), "", available);
    }

    private static CnIncrementalPlan.WorkItem video(String id, String title, boolean available,
                                                    String videoUrl) {
        return new CnIncrementalPlan.WorkItem(id, title, "author-1", 1_700_000_000_000L,
                Collections.emptyList(), videoUrl, available);
    }

    private static String b64(String value) {
        return java.util.Base64.getUrlEncoder().withoutPadding()
                .encodeToString(value.getBytes(java.nio.charset.StandardCharsets.UTF_8));
    }

    public static void main(String[] args) {
        // 1. WorkItem validation, stable path-only fingerprints and query stripping.
        String w1Image1 = url("/img/w1-1.jpg", "sig=old-a");
        String w1Image2 = url("/img/w1-2.jpg", "sig=old-b");
        CnIncrementalPlan.WorkItem w1Old = gallery("w1", "作品 1", true, w1Image1, w1Image2);
        CnIncrementalPlan.WorkItem w1Resigned = gallery("w1", "作品 1", true,
                url("/img/w1-1.jpg", "sig=new-a&expires=999"),
                url("/img/w1-2.jpg", "sig=new-b"));
        check(w1Old.fingerprint().equals(w1Resigned.fingerprint()),
                "图集同 path 不同签名 query 指纹不变");
        check(CnIncrementalPlan.pathIdentity(w1Image1).equals("/img/w1-1.jpg"),
                "路径身份只取 URI.getRawPath");
        check(w1Old.hasImages() && !w1Old.hasVideo() && w1Old.hasPayload(), "图集 payload 判定");
        CnIncrementalPlan.WorkItem w1PathChanged = gallery("w1", "作品 1", true,
                url("/img/w1-1-new.jpg", "sig=new-a"), url("/img/w1-2.jpg", "sig=new-b"));
        check(!w1Old.fingerprint().equals(w1PathChanged.fingerprint()),
                "图集内容路径变化指纹改变");
        CnIncrementalPlan.WorkItem w1OrderChanged = gallery("w1", "作品 1", true,
                w1Image2, w1Image1);
        check(!w1Old.fingerprint().equals(w1OrderChanged.fingerprint()),
                "图集顺序进入指纹");
        CnIncrementalPlan.WorkItem vqOld = video("vq", "视频 q", true,
                url("/video/vq.mp4", "sig=old"));
        CnIncrementalPlan.WorkItem vqResigned = video("vq", "视频 q", true,
                url("/video/vq.mp4", "sig=new&expires=999"));
        check(vqOld.fingerprint().equals(vqResigned.fingerprint()),
                "视频换签名 query 不误判变更");
        CnIncrementalPlan.WorkItem vqPath = video("vq", "视频 q", true,
                url("/video/vq-v2.mp4", "sig=new"));
        check(!vqOld.fingerprint().equals(vqPath.fingerprint()),
                "视频路径变化指纹改变");
        expectIllegalArgument(() -> gallery("   ", "blank", true, w1Image1),
                "workId 为空必须拒绝");
        expectIllegalArgument(() -> new CnIncrementalPlan.WorkItem("x", "t", "a", -1L,
                List.of(w1Image1), "", true), "负发布时间必须拒绝");
        expectIllegalArgument(() -> new CnIncrementalPlan.WorkItem("x", "t", "a", 0L,
                null, "", true), "null images 必须拒绝");
        CnIncrementalPlan.WorkItem emptyPayload = new CnIncrementalPlan.WorkItem(
                "empty-1", "空内容", "author-1", 0L, List.of(), "", true);
        check(!emptyPayload.hasPayload(), "空内容 hasPayload=false");
        check(emptyPayload.unavailableReason().contains("没有可下载"),
                "空内容作品给出不可用原因");
        List<String> mutableImages = new ArrayList<>(List.of(w1Image1, w1Image2));
        CnIncrementalPlan.WorkItem copiedImages = new CnIncrementalPlan.WorkItem(
                "copy-1", "副本", "author-1", 1L, mutableImages, "", true);
        mutableImages.clear();
        check(copiedImages.images().size() == 2, "WorkItem 持有不可变图片副本");

        // 2. First import: 5 works all NEW in remote order.
        CnIncrementalPlan.WorkItem w2Old = gallery("w2", "作品 2", true,
                url("/img/w2-1.jpg", "sig=old"), url("/img/w2-2.jpg", "sig=old"),
                url("/img/w2-3.jpg", "sig=old"));
        CnIncrementalPlan.WorkItem w3Old = video("w3", "视频 3", true,
                url("/video/w3.mp4", "sig=old"));
        CnIncrementalPlan.WorkItem w4Old = gallery("w4", "作品 4", true,
                url("/img/w4-1.jpg", "sig=old"));
        CnIncrementalPlan.WorkItem w5Old = video("w5", "视频 5", true,
                url("/video/w5.mp4", "sig=old"));
        List<CnIncrementalPlan.WorkItem> firstRemote = List.of(
                w1Old, w2Old, w3Old, w4Old, w5Old);
        CnIncrementalPlan.Ledger ledger = new CnIncrementalPlan.Ledger();
        CnIncrementalPlan.IncrementalPlan firstPlan = ledger.diff(firstRemote);
        check(firstPlan.newCount() == 5 && firstPlan.newWorks().equals(firstRemote),
                "首次 5 作品全部为 NEW 且保持顺序");
        check(firstPlan.changedCount() == 0 && firstPlan.failedOrIncompleteCount() == 0
                && firstPlan.unchangedCount() == 0 && firstPlan.unavailableCount() == 0,
                "首次其余分类为空");
        check(firstPlan.toDownloadCount() == 5 && firstPlan.totalRemoteCount() == 5,
                "首次 toDownload 5 项");
        for (int i = 0; i < firstRemote.size(); i++) {
            CnIncrementalPlan.PlanItem item = firstPlan.toDownload().get(i);
            check(item.type() == CnIncrementalPlan.ActionType.NEW, "首次项类型 NEW");
            check(item.work().workId().equals(firstRemote.get(i).workId()),
                    "首次 toDownload 保持远端顺序");
            check(item.reason().contains("新作品"), "首次中文原因");
            check(item.fullRedownload(), "新作品整作品下载");
        }
        check(firstPlan.toDownload().get(0).missingImageIndices().equals(List.of(0, 1)),
                "新图集缺全部 2 图索引");
        check(firstPlan.toDownload().get(1).missingImageIndices().equals(List.of(0, 1, 2)),
                "3 图新图集缺 3 图索引");
        check(firstPlan.toDownload().get(2).missingImageIndices().isEmpty(),
                "新视频无缺失图片索引");
        check(firstPlan.changedOnlyMissingImages().isEmpty(), "首次无差异图片列表");

        for (int i = 0; i < firstRemote.size(); i++) {
            CnIncrementalPlan.WorkItem work = firstRemote.get(i);
            ledger.put(work.workId(), work.fingerprint(),
                    "author-1/" + work.workId() + ".mp4", 1000L + i, work.images().size());
        }
        check(ledger.recordCount() == 5 && ledger.failedCount() == 0, "首轮完成后账本 5 条");

        // 3. Second import: insert w6, w2 gains 2 images, unchanged skip, unavailable separate.
        CnIncrementalPlan.WorkItem w6 = gallery("w6", "新作品 6", true,
                url("/img/w6-1.jpg", "sig=new"), url("/img/w6-2.jpg", "sig=new"));
        String w2New4 = url("/img/w2-4.jpg", "sig=new");
        String w2New5 = url("/img/w2-5.jpg", "sig=new");
        CnIncrementalPlan.WorkItem w2Updated = gallery("w2", "作品 2", true,
                url("/img/w2-1.jpg", "sig=new"), url("/img/w2-2.jpg", "sig=new"),
                url("/img/w2-3.jpg", "sig=new"), w2New4, w2New5);
        CnIncrementalPlan.WorkItem w7Unavailable = gallery("w7", "失效作品 7", false,
                url("/img/w7-1.jpg", "sig=new"));
        List<CnIncrementalPlan.WorkItem> secondRemote = List.of(
                w6, w1Resigned, w2Updated, w3Old, w4Old, w5Old, w7Unavailable);
        CnIncrementalPlan.IncrementalPlan secondPlan = ledger.diff(secondRemote);
        check(secondPlan.newCount() == 1 && secondPlan.newWorks().size() == 1
                && secondPlan.newWorks().get(0).workId().equals("w6"),
                "第二次新增仅 w6");
        check(secondPlan.changedCount() == 1 && secondPlan.changedWorks().get(0).workId().equals("w2"),
                "第二次仅 w2 变更");
        check(secondPlan.failedOrIncompleteCount() == 0, "第二次无失败/不完整");
        check(secondPlan.unchangedCount() == 4, "第二次 4 个未变作品跳过");
        List<String> unchangedIds = new ArrayList<>();
        for (CnIncrementalPlan.WorkItem work : secondPlan.unchanged())
            unchangedIds.add(work.workId());
        check(unchangedIds.equals(List.of("w1", "w3", "w4", "w5")),
                "签名 query 变化不把未变作品判为变更");
        check(secondPlan.unavailableCount() == 1
                && secondPlan.unavailable().get(0).work().workId().equals("w7"),
                "available=false 作品列入 unavailable");
        check(secondPlan.unavailable().get(0).reason().contains("不可访问"),
                "不可用作品中文原因");
        check(secondPlan.toDownloadCount() == 2, "第二次仅下载 w6/w2 两项");
        check(secondPlan.totalRemoteCount() == 7, "总远端计数 7");
        check(secondPlan.toDownload().get(0).work().workId().equals("w6")
                && secondPlan.toDownload().get(0).type() == CnIncrementalPlan.ActionType.NEW,
                "toDownload 按远端顺序：w6 NEW");
        CnIncrementalPlan.PlanItem updateItem = secondPlan.toDownload().get(1);
        check(updateItem.work().workId().equals("w2")
                && updateItem.type() == CnIncrementalPlan.ActionType.UPDATE,
                "toDownload 第二项 w2 UPDATE");
        check(updateItem.missingImageIndices().equals(List.of(3, 4)),
                "w2 仅补新增 2 图索引 [3,4]");
        check(updateItem.missingImageUrls().equals(List.of(w2New4, w2New5)),
                "w2 仅补新增 2 图 URL");
        check(!updateItem.fullRedownload() && updateItem.reason().contains("图集")
                && updateItem.reason().contains("2"), "w2 差异补下原因");
        check(secondPlan.changedOnlyMissingImages().size() == 1,
                "changedOnlyMissingImages 仅含变更图集 w2");
        CnIncrementalPlan.MissingImages missing = secondPlan.changedOnlyMissingImages().get(0);
        check(missing.work().workId().equals("w2")
                && missing.indices().equals(List.of(3, 4))
                && missing.urls().equals(List.of(w2New4, w2New5)),
                "changedOnlyMissingImages 索引/URL 正确");
        for (CnIncrementalPlan.PlanItem item : secondPlan.toDownload())
            check(!item.work().workId().equals("w7"), "unavailable 不得进入 toDownload");
        CnIncrementalPlan.SavedPlan secondSaved = CnIncrementalPlan.SavedPlan.fromPlan(
                secondPlan, "plan-w6-w2", 1_700_000_100_000L, "/Download/author-1");
        check(secondSaved.selectedWorkIds().equals(List.of("w6", "w2"))
                && !secondSaved.submittableWorkIds().contains("w7"),
                "不可用作品不进入可提交勾选");

        CnIncrementalPlan.IncrementalPlan withUnchanged = ledger.diff(secondRemote, true);
        check(withUnchanged.unchangedCount() == 4 && withUnchanged.toDownloadCount() == 6,
                "includeUnchanged=true 显式包含 4 个未变作品");
        boolean sawForcedUnchanged = false;
        for (CnIncrementalPlan.PlanItem item : withUnchanged.toDownload()) {
            if (item.work().workId().equals("w1")) {
                sawForcedUnchanged = item.reason().contains("includeUnchanged");
            }
        }
        check(sawForcedUnchanged, "includeUnchanged 项有明确原因");

        // 4. Incomplete gallery -> RETRY only missing; failed set; video path change.
        String[] g6Urls = new String[]{
                url("/img/g6-1.jpg", "sig=old"), url("/img/g6-2.jpg", "sig=old"),
                url("/img/g6-3.jpg", "sig=old"), url("/img/g6-4.jpg", "sig=old"),
                url("/img/g6-5.jpg", "sig=old"), url("/img/g6-6.jpg", "sig=old")
        };
        CnIncrementalPlan.WorkItem g6 = gallery("g6", "缺页图集 6", true, g6Urls);
        CnIncrementalPlan.Ledger partialLedger = new CnIncrementalPlan.Ledger();
        partialLedger.put("g6", g6.fingerprint(), "author-1/g6", 2000L, 4);
        CnIncrementalPlan.IncrementalPlan partialPlan = partialLedger.diff(List.of(g6));
        check(partialPlan.failedOrIncompleteCount() == 1
                && partialPlan.failedOrIncomplete().get(0).workId().equals("g6"),
                "图集少下 2 张列入 failedOrIncomplete");
        CnIncrementalPlan.PlanItem retryItem = partialPlan.toDownload().get(0);
        check(retryItem.type() == CnIncrementalPlan.ActionType.RETRY,
                "不完整图集项类型 RETRY");
        check(retryItem.missingImageIndices().equals(List.of(4, 5)),
                "不完整图集只补缺的索引 [4,5]");
        check(retryItem.missingImageUrls().equals(List.of(g6Urls[4], g6Urls[5])),
                "不完整图集只补缺的 URL");
        check(!retryItem.fullRedownload() && retryItem.reason().contains("仅补缺失"),
                "不完整补下原因明确");
        check(partialPlan.changedOnlyMissingImages().isEmpty(),
                "不完整重试不计入 changedOnlyMissingImages");

        CnIncrementalPlan.WorkItem v9 = video("v9", "失败视频 9", true,
                url("/video/v9.mp4", "sig=x"));
        partialLedger.markFailed("v9");
        CnIncrementalPlan.IncrementalPlan failedPlan = partialLedger.diff(List.of(g6, v9));
        check(failedPlan.failedOrIncompleteCount() == 2,
                "失败集合中作品也列入 failedOrIncomplete");
        check(failedPlan.toDownload().get(1).work().workId().equals("v9")
                && failedPlan.toDownload().get(1).type() == CnIncrementalPlan.ActionType.RETRY
                && failedPlan.toDownload().get(1).fullRedownload()
                && failedPlan.toDownload().get(1).reason().contains("失败"),
                "失败视频整作品 RETRY");
        check(failedPlan.toDownload().get(1).missingImageIndices().isEmpty(),
                "失败视频无图片索引");

        CnIncrementalPlan.WorkItem gFailedFull = gallery("gf", "失败图集", true,
                url("/img/gf-1.jpg", "sig=old"), url("/img/gf-2.jpg", "sig=old"));
        partialLedger.put("gf", gFailedFull.fingerprint(), "author-1/gf", 2500L, 2);
        partialLedger.markFailed("gf");
        CnIncrementalPlan.IncrementalPlan failedFullPlan = partialLedger.diff(List.of(gFailedFull));
        check(failedFullPlan.toDownload().get(0).type() == CnIncrementalPlan.ActionType.RETRY
                && failedFullPlan.toDownload().get(0).fullRedownload()
                && failedFullPlan.toDownload().get(0).missingImageIndices().equals(List.of(0, 1)),
                "失败记录整作品可安全重下");

        CnIncrementalPlan.Ledger videoLedger = new CnIncrementalPlan.Ledger();
        videoLedger.put("vq", vqOld.fingerprint(), "author-1/vq.mp4", 3000L, 0);
        CnIncrementalPlan.IncrementalPlan sameVideoPlan = videoLedger.diff(List.of(vqResigned));
        check(sameVideoPlan.changedCount() == 0 && sameVideoPlan.unchangedCount() == 1
                && sameVideoPlan.toDownloadCount() == 0,
                "视频换 query 签名跳过不重下");
        CnIncrementalPlan.IncrementalPlan changedVideoPlan = videoLedger.diff(List.of(vqPath));
        check(changedVideoPlan.changedCount() == 1 && changedVideoPlan.toDownloadCount() == 1,
                "视频路径变化标记 changed");
        CnIncrementalPlan.PlanItem changedVideo = changedVideoPlan.toDownload().get(0);
        check(changedVideo.type() == CnIncrementalPlan.ActionType.UPDATE
                && changedVideo.fullRedownload()
                && changedVideo.missingImageIndices().isEmpty()
                && changedVideo.reason().contains("视频")
                && changedVideo.reason().contains("整作品"),
                "视频路径变化整作品重下并标原因");

        CnIncrementalPlan.WorkItem g4Old = gallery("g4", "同数量改图", true,
                url("/img/g4-1.jpg", "sig=old"), url("/img/g4-2.jpg", "sig=old"));
        CnIncrementalPlan.Ledger g4Ledger = new CnIncrementalPlan.Ledger();
        g4Ledger.put("g4", g4Old.fingerprint(), "author-1/g4", 4000L, 2);
        CnIncrementalPlan.WorkItem g4Changed = gallery("g4", "同数量改图", true,
                url("/img/g4-1-new.jpg", "sig=old"), url("/img/g4-2.jpg", "sig=old"));
        CnIncrementalPlan.IncrementalPlan g4Plan = g4Ledger.diff(List.of(g4Changed));
        CnIncrementalPlan.PlanItem g4Item = g4Plan.toDownload().get(0);
        check(g4Plan.changedCount() == 1 && g4Item.type() == CnIncrementalPlan.ActionType.UPDATE
                && g4Item.fullRedownload()
                && g4Item.missingImageIndices().equals(List.of(0, 1))
                && g4Item.reason().contains("整作品重新下载"),
                "同数量换图路径整作品重下，避免漏掉被替换图");
        check(g4Plan.changedOnlyMissingImages().size() == 1
                && g4Plan.changedOnlyMissingImages().get(0).indices().equals(List.of(0, 1)),
                "整作品重下时差异列表包含需重下图片");

        CnIncrementalPlan.IncrementalPlan duplicatePlan = new CnIncrementalPlan.Ledger()
                .diff(List.of(w1Old, w1Old, emptyPayload));
        check(duplicatePlan.newCount() == 1 && duplicatePlan.unavailableCount() == 1
                && duplicatePlan.toDownloadCount() == 1,
                "重复 workId 去重且空内容作品不可用");
        check(duplicatePlan.unavailable().get(0).reason().contains("没有可下载"),
                "空内容不可用原因");
        CnIncrementalPlan.Ledger clearedFailure = new CnIncrementalPlan.Ledger();
        clearedFailure.markFailed("w1");
        clearedFailure.put("w1", w1Old.fingerprint(), "author-1/w1", 5000L, 2);
        check(!clearedFailure.isFailed("w1"), "成功记录清除同 workId 失败标记");

        // 5. Ledger serialization roundtrip and damaged-line tolerance.
        CnIncrementalPlan.Ledger round = new CnIncrementalPlan.Ledger();
        round.put("work-1", "fp-1", "作者/作品 1.jpg", 1000L, 3);
        round.put("work-2", "fp-2", "author-1/work-2.mp4", 2000L, 0);
        round.markFailed("failed-1");
        round.markFailed("failed-2");
        List<String> ledgerLines = round.toLines();
        CnIncrementalPlan.Ledger restored = CnIncrementalPlan.Ledger.fromLines(ledgerLines);
        check(restored.toLines().equals(ledgerLines), "Ledger 文本往返完全一致");
        check(restored.records().equals(round.records()), "Ledger 记录映射往返一致");
        check(restored.failedWorkIds().equals(round.failedWorkIds()), "Ledger 失败集合往返一致");
        check("fp-1".equals(restored.record("work-1").workShaOrFingerprint())
                && restored.record("work-1").imageCount() == 3
                && restored.record("work-1").completedAtMs() == 1000L,
                "Ledger 往返字段值正确");
        List<String> damaged = new ArrayList<>(ledgerLines);
        damaged.add(1, "garbage line");
        damaged.add(3, "R\t@@@\tbroken");
        damaged.add(4, "F\tnot-base64\ttoo-many");
        damaged.add("R\tonly\tthree");
        CnIncrementalPlan.Ledger tolerant = CnIncrementalPlan.Ledger.fromLines(damaged);
        check(tolerant.record("work-1") != null && tolerant.record("work-2") != null,
                "损坏行不影响其余有效记录");
        check(tolerant.failedWorkIds().contains("failed-1")
                && tolerant.failedWorkIds().contains("failed-2"), "损坏行不影响失败集合");
        check(CnIncrementalPlan.Ledger.fromLines(null).recordCount() == 0,
                "null Ledger 行返回空账本");
        check(CnIncrementalPlan.Ledger.fromLines(List.of("old-format")).recordCount() == 0,
                "旧/坏格式不抛未捕获异常");
        check(CnIncrementalPlan.Ledger.fromLines(List.of(
                "v1\tCN_LEDGER", "R\t%%%", "F\t%%%", "END")).recordCount() == 0,
                "纯损坏数据行不崩溃");

        // 6. SavedPlan editing, revision ticket invalidation and FAILED_ONLY mode.
        CnIncrementalPlan.SavedPlan saved = CnIncrementalPlan.SavedPlan.fromPlan(
                secondPlan, "plan-001", 1_700_000_100_000L, "/Download/author-1");
        check("plan-001".equals(saved.planId())
                && saved.createdAtMs() == 1_700_000_100_000L
                && "/Download/author-1".equals(saved.targetDirectory()),
                "SavedPlan 基本字段");
        check(saved.selectedWorkIds().equals(List.of("w6", "w2"))
                && saved.excludedWorkIds().isEmpty(), "SavedPlan 默认勾选 toDownload 顺序");
        check(saved.mode() == CnIncrementalPlan.SavedPlan.Mode.ALL_SELECTED
                && saved.revision() == 1L && saved.canSubmit(), "SavedPlan 初始可提交");
        check(saved.submittableWorkIds().equals(List.of("w6", "w2")),
                "ALL_SELECTED 提交勾选项");
        String ticket1 = saved.submitTicket();
        check(ticket1 != null, "初始票据存在");
        saved.toggleWork("w6");
        check(saved.selectedWorkIds().equals(List.of("w2"))
                && saved.excludedWorkIds().equals(List.of("w6")),
                "toggleWork 取消勾选并进入排除列表");
        check(saved.revision() == 2L, "编辑后 revision 递增");
        check(saved.canSubmit() && saved.submittableWorkIds().equals(List.of("w2")),
                "剩余勾选项仍可提交");
        check(!saved.consumeSubmit(ticket1), "旧 revision 票据在编辑后作废");
        String ticket2 = saved.submitTicket();
        check(ticket2 != null && !ticket2.equals(ticket1), "新 revision 票据不同");
        check(saved.consumeSubmit(ticket2), "当前 revision 票据首次提交成功");
        check(!saved.consumeSubmit(ticket2), "同票据第二次提交被拒（防双击）");
        saved.toggleWork("w6");
        check(saved.selectedWorkIds().equals(List.of("w2", "w6"))
                && saved.excludedWorkIds().isEmpty(), "再次 toggle 恢复勾选");
        check(saved.revision() == 3L && !saved.consumeSubmit(ticket2),
                "再次编辑旧票据仍失效");
        String ticket3 = saved.submitTicket();
        check(ticket3 != null && !ticket3.equals(ticket2) && saved.consumeSubmit(ticket3),
                "新 revision 可重新确认提交");

        CnIncrementalPlan.SavedPlan emptyDir = CnIncrementalPlan.SavedPlan.create(
                "plan-empty-dir", 1L, "   ", CnIncrementalPlan.SavedPlan.Mode.ALL_SELECTED,
                List.of("w1"), List.of(), List.of());
        check(!emptyDir.canSubmit() && emptyDir.submitTicket() == null
                && !emptyDir.consumeSubmit("anything"), "目标目录为空时 canSubmit=false");
        CnIncrementalPlan.SavedPlan emptySelection = CnIncrementalPlan.SavedPlan.create(
                "plan-empty-sel", 1L, "/Download", CnIncrementalPlan.SavedPlan.Mode.ALL_SELECTED,
                List.of(), List.of(), List.of());
        check(!emptySelection.canSubmit() && emptySelection.submittableWorkIds().isEmpty(),
                "勾选为空时 canSubmit=false");
        CnIncrementalPlan.SavedPlan allExcluded = CnIncrementalPlan.SavedPlan.create(
                "plan-excluded", 1L, "/Download", CnIncrementalPlan.SavedPlan.Mode.ALL_SELECTED,
                List.of("w1", "w2"), List.of("w1", "w2"), List.of());
        check(allExcluded.selectedWorkIds().isEmpty() && !allExcluded.canSubmit(),
                "全部被排除后退化为不可提交");
        saved.setTargetDirectory("   ");
        check(saved.revision() == 4L && !saved.canSubmit() && saved.submitTicket() == null,
                "编辑目标目录为空使提交失效");
        saved.setTargetDirectory("/Download/author-1");
        check(saved.revision() == 5L && saved.canSubmit(), "恢复目标目录后可提交");

        CnIncrementalPlan.SavedPlan failedOnly = CnIncrementalPlan.SavedPlan.create(
                "plan-failed", 5000L, "/Download/author-1",
                CnIncrementalPlan.SavedPlan.Mode.ALL_SELECTED,
                List.of("w1", "w2", "w3", "w4"), List.of(), List.of());
        String beforeFailedTicket = failedOnly.submitTicket();
        failedOnly.excludeFailed(List.of("w2", "w4", "w-unknown"));
        check(failedOnly.mode() == CnIncrementalPlan.SavedPlan.Mode.FAILED_ONLY,
                "excludeFailed 切换到 FAILED_ONLY");
        check(failedOnly.failedWorkIds().equals(List.of("w2", "w4", "w-unknown")),
                "excludeFailed 更新失败集合");
        check(failedOnly.revision() == 2L, "excludeFailed 递增 revision");
        check(!failedOnly.consumeSubmit(beforeFailedTicket),
                "excludeFailed 使旧票据失效");
        check(failedOnly.canSubmit()
                && failedOnly.submittableWorkIds().equals(List.of("w2", "w4")),
                "FAILED_ONLY 只提交已勾选失败项并保持顺序");
        String failedTicket = failedOnly.submitTicket();
        check(failedTicket != null && failedOnly.consumeSubmit(failedTicket)
                && !failedOnly.consumeSubmit(failedTicket), "FAILED_ONLY 票据单次消费");
        failedOnly.toggleWork("w2");
        check(failedOnly.submittableWorkIds().equals(List.of("w4")),
                "取消勾选失败项后不再提交该项");
        failedOnly.toggleWork("w4");
        check(!failedOnly.canSubmit() && failedOnly.submittableWorkIds().isEmpty()
                && failedOnly.submitTicket() == null, "失败项全部取消勾选后不可提交");
        failedOnly.toggleWork("w2");
        check(failedOnly.submittableWorkIds().equals(List.of("w2")),
                "仅恢复失败项勾选可只补该项");
        failedOnly.setMode(CnIncrementalPlan.SavedPlan.Mode.ALL_SELECTED);
        check(failedOnly.mode() == CnIncrementalPlan.SavedPlan.Mode.ALL_SELECTED
                && failedOnly.submittableWorkIds().equals(List.of("w1", "w3", "w2")),
                "切回 ALL_SELECTED 提交全部勾选项");

        CnIncrementalPlan.SavedPlan savedFromFailedPlan = CnIncrementalPlan.SavedPlan.fromPlan(
                failedPlan, "plan-from-failed", 6000L, "/Download/author-1");
        check(savedFromFailedPlan.failedWorkIds().equals(List.of("g6", "v9")),
                "fromPlan 带入失败集合");

        // 7. SavedPlan serialization roundtrip and bad/old format tolerance.
        CnIncrementalPlan.SavedPlan rich = CnIncrementalPlan.SavedPlan.create(
                "plan\tid\n第二行|pipe", 123456789L, "/path/with spaces/作者",
                CnIncrementalPlan.SavedPlan.Mode.FAILED_ONLY,
                List.of("w1", "w2", "w3"), List.of("w9"), List.of("w2", "w4"));
        String encoded = rich.encode();
        check(encoded.startsWith("v1"), "SavedPlan 编码以 v1 开头");
        CnIncrementalPlan.SavedPlan decoded = CnIncrementalPlan.SavedPlan.decode(encoded);
        check(decoded.planId().equals(rich.planId()), "SavedPlan planId 转义往返");
        check(decoded.createdAtMs() == rich.createdAtMs(), "SavedPlan createdAt 往返");
        check(decoded.targetDirectory().equals(rich.targetDirectory()),
                "SavedPlan 目标目录转义往返");
        check(decoded.mode() == rich.mode(), "SavedPlan mode 往返");
        check(decoded.revision() == rich.revision(), "SavedPlan revision 往返");
        check(decoded.selectedWorkIds().equals(rich.selectedWorkIds()),
                "SavedPlan 勾选列表往返");
        check(decoded.excludedWorkIds().equals(rich.excludedWorkIds()),
                "SavedPlan 排除列表往返");
        check(decoded.failedWorkIds().equals(rich.failedWorkIds()),
                "SavedPlan 失败列表往返");
        check(decoded.submittableWorkIds().equals(rich.submittableWorkIds()),
                "SavedPlan 往返后提交集合一致");
        check(Objects.equals(decoded.submitTicket(), rich.submitTicket()),
                "SavedPlan 往返后票据一致");
        List<String> corruptedSavedLines = new ArrayList<>(rich.toLines());
        corruptedSavedLines.add(2, "S\t@@@");
        corruptedSavedLines.add("unknown\tline");
        CnIncrementalPlan.SavedPlan tolerantSaved =
                CnIncrementalPlan.SavedPlan.fromLines(corruptedSavedLines);
        check(tolerantSaved.selectedWorkIds().equals(rich.selectedWorkIds())
                && tolerantSaved.mode() == rich.mode(),
                "SavedPlan 坏行跳过且保留有效字段");
        check(!CnIncrementalPlan.SavedPlan.decode("v0\tlegacy-plan").canSubmit(),
                "老格式返回不可提交空方案");
        check(!CnIncrementalPlan.SavedPlan.decode(null).canSubmit()
                && !CnIncrementalPlan.SavedPlan.decode("").canSubmit(),
                "null/空串返回空方案不抛异常");
        String brokenPlan = "v1\tCN_SAVED_PLAN\nT\tbad\nP\t@@@\nM\tBROKEN\n"
                + "D\t@@@\nS\t@@@\nEND";
        CnIncrementalPlan.SavedPlan brokenDecoded = CnIncrementalPlan.SavedPlan.decode(brokenPlan);
        check(!brokenDecoded.canSubmit() && brokenDecoded.selectedWorkIds().isEmpty(),
                "SavedPlan 全部坏行安全返回空方案");
        String minimalValid = "v1\tCN_SAVED_PLAN\nT\t10\nP\t" + b64("plan-min")
                + "\nD\t" + b64("/Download") + "\nM\tALL_SELECTED\nR\t7\nS\t"
                + b64("w1") + "\nEND";
        CnIncrementalPlan.SavedPlan minimal = CnIncrementalPlan.SavedPlan.decode(minimalValid);
        check(minimal.planId().equals("plan-min") && minimal.revision() == 7L
                && minimal.canSubmit() && minimal.submittableWorkIds().equals(List.of("w1")),
                "SavedPlan 最小合法行解析");
        checkPerImageFingerprints();

        System.out.println("PASS " + checks + " S12IncrementalChecks");
    }

    private static void checkPerImageFingerprints() {
        String i0 = url("/img/fp-0.jpg", "sig=a");
        String i1 = url("/img/fp-1.jpg", "sig=a");
        String i2 = url("/img/fp-2.jpg", "sig=a");
        String i3 = url("/img/fp-3.jpg", "sig=a");
        CnIncrementalPlan.WorkItem oldW = gallery("fp-w", "逐图指纹", true, i0, i1, i2);
        CnIncrementalPlan.Ledger ledger = new CnIncrementalPlan.Ledger();
        ledger.put("fp-w", oldW, "author-1/fp-w", 8000L);
        CnIncrementalPlan.Ledger restored = CnIncrementalPlan.Ledger.fromLines(ledger.toLines());
        check(restored.toLines().equals(ledger.toLines()),
                "逐图指纹账本 toLines 往返一致");
        check(restored.record("fp-w").imagePathFingerprints()
                        .equals(ledger.record("fp-w").imagePathFingerprints())
                && restored.record("fp-w").imagePathFingerprints().size() == 3,
                "逐图指纹持久化后数量与值保留");

        // Middle index 1 replaced, tail grew by 2 (indices 3,4); queries rotated on all.
        String rep1 = url("/img/fp-1-replaced.jpg", "sig=new");
        String add3 = url("/img/fp-3.jpg", "sig=new");
        String add4 = url("/img/fp-4.jpg", "sig=new");
        CnIncrementalPlan.WorkItem newW = gallery("fp-w", "逐图指纹", true,
                url("/img/fp-0.jpg", "sig=new"), rep1,
                url("/img/fp-2.jpg", "sig=new"), add3, add4);
        CnIncrementalPlan.IncrementalPlan plan = restored.diff(List.of(newW));
        check(plan.changedCount() == 1 && plan.toDownloadCount() == 1
                && plan.toDownload().get(0).type() == CnIncrementalPlan.ActionType.UPDATE,
                "中间替换+尾部新增判为 UPDATE");
        CnIncrementalPlan.PlanItem item = plan.toDownload().get(0);
        check(item.missingImageIndices().equals(List.of(1, 3, 4)),
                "缺失/替换图片索引精确为 [1,3,4]，不含仅换签名的 [0,2]");
        check(item.missingImageUrls().equals(List.of(rep1, add3, add4)),
                "missingImageUrls 精确对应替换与新增图片 URL");
        check(!item.fullRedownload() && !item.missingImageIndices().isEmpty(),
                "逐图差异不触发整作品重下");
        check(plan.changedOnlyMissingImages().size() == 1
                && plan.changedOnlyMissingImages().get(0).indices().equals(List.of(1, 3, 4)),
                "changedOnlyMissingImages 同步精确索引");

        // Remote shrink -> full redownload conservatively.
        CnIncrementalPlan.WorkItem shrunk = gallery("fp-w", "逐图指纹", true, i0, i1);
        CnIncrementalPlan.PlanItem shrinkItem = restored.diff(List.of(shrunk))
                .toDownload().get(0);
        check(shrinkItem.fullRedownload()
                && shrinkItem.missingImageIndices().equals(List.of(0, 1))
                && shrinkItem.reason().contains("数量减少"),
                "远端图集数量减少保守整作品重下");

        // Legacy count-only record without per-image fingerprints keeps old behaviour.
        CnIncrementalPlan.Ledger legacy = new CnIncrementalPlan.Ledger();
        legacy.put("fp-w", oldW.fingerprint(), "author-1/fp-w", 8000L, 2);
        check(legacy.record("fp-w").imagePathFingerprints() == null,
                "旧 4 参 put 记录无逐图指纹标记");
        CnIncrementalPlan.PlanItem legacyItem = legacy.diff(List.of(newW)).toDownload().get(0);
        check(legacyItem.missingImageIndices().equals(List.of(2, 3, 4)),
                "旧记录无逐图指纹时仍按 count 补尾部");
        CnIncrementalPlan.Ledger legacyRestored = CnIncrementalPlan.Ledger.fromLines(legacy.toLines());
        check(legacyRestored.record("fp-w").imagePathFingerprints() == null
                && legacyRestored.toLines().equals(legacy.toLines()),
                "旧 6 列 R 行序列化往返保持无逐图指纹");

        // Corrupted 7-column row is skipped without crashing or poisoning others.
        List<String> badLines = new ArrayList<>(ledger.toLines());
        badLines.add(1, "R\t" + b64("bad-fp") + "\t" + b64("fp") + "\t" + b64("p")
                + "\t10\t2\t" + b64("not-a-fp-list,with-bad-format-too-long-to-match-count")
                + "\textra\textra2");
        badLines.add(1, "R\t" + b64("bad-fp2") + "\t" + b64("fp") + "\t" + b64("p")
                + "\t10\t2\t" + b64("onlyone"));
        CnIncrementalPlan.Ledger tolerant = CnIncrementalPlan.Ledger.fromLines(badLines);
        check(tolerant.record("bad-fp2") == null && tolerant.recordCount() == 1,
                "损坏的 7 列逐图指纹行安全跳过且保留正常记录");
    }
}
