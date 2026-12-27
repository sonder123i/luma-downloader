package app.link.mobile;

import java.util.Collections;
import java.util.List;
import java.util.Set;

/** Offline JVM checks for pre-enqueue confirmation and receipt identity verification. */
final class S05EnqueueChecks {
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

    private static boolean hasError(List<String> errors, String... parts) {
        for (String error : errors) {
            boolean all = true;
            for (String part : parts) if (!error.contains(part)) all = false;
            if (all) return true;
        }
        return false;
    }

    private static BiliEnqueueVerifier.ConfirmedItem confirmed(String bvid, long cid, int page,
                                                               String qualityId, String codec,
                                                               String audio) {
        return new BiliEnqueueVerifier.ConfirmedItem(bvid, cid, page, qualityId, codec,
                audio, "plan-" + bvid);
    }

    private static BiliEnqueueVerifier.EnqueuedItem enqueued(
            BiliEnqueueVerifier.ConfirmedItem item, BiliEnqueueVerifier.Snapshot snapshot) {
        return new BiliEnqueueVerifier.EnqueuedItem(item.bvid(), item.cid(), item.page(),
                item.qualityId(), item.videoCodec(), item.audioIdOrMode(),
                snapshot.snapshotToken());
    }

    private static BiliEnqueueVerifier.EnqueuedItem replaced(
            BiliEnqueueVerifier.Snapshot snapshot, long cid, int page,
            String qualityId, String codec, String audio, String token) {
        return new BiliEnqueueVerifier.EnqueuedItem("BV1TEST", cid, page, qualityId, codec,
                audio, token);
    }

    public static void main(String[] args) {
        final String bv = "BV1TEST";
        final BiliEnqueueVerifier.ConfirmedItem i1 = confirmed(bv, 101L, 1, "80", "h264", "30280");
        final BiliEnqueueVerifier.ConfirmedItem i2 = confirmed(bv, 205L, 3, "80", "h264", "30280");
        final BiliEnqueueVerifier.ConfirmedItem i3 = confirmed(bv, 309L, 8, "80", "h264", "30280");

        // 1. Snapshot validation, token order sensitivity, summary and ticket.
        BiliEnqueueVerifier.Snapshot snapshot = new BiliEnqueueVerifier.Snapshot(
                List.of(i1, i2, i3));
        check(snapshot.selectionSummary().equals(List.of(
                "BV1TEST:101", "BV1TEST:205", "BV1TEST:309")),
                "非连续选 3 集稳定键保序");
        check(snapshot.snapshotToken().matches("[0-9a-f]{32}"),
                "snapshotToken 为 32 位 SHA-256 十六进制前缀");
        check(snapshot.createdAuthTag().equals("anonymous"), "默认 authTag 为 anonymous");
        check(snapshot.confirmTicket() != null
                && snapshot.confirmTicket().matches("[0-9a-f\\-]{36}"),
                "confirmTicket 为 UUID 字符串");
        BiliEnqueueVerifier.Snapshot sameOrder = new BiliEnqueueVerifier.Snapshot(
                List.of(i1, i2, i3));
        check(sameOrder.snapshotToken().equals(snapshot.snapshotToken()),
                "同顺序同规格 snapshotToken 一致");
        check(!sameOrder.confirmTicket().equals(snapshot.confirmTicket()),
                "同内容新快照 confirmTicket 不同");
        BiliEnqueueVerifier.Snapshot reordered = new BiliEnqueueVerifier.Snapshot(
                List.of(i2, i1, i3));
        check(!reordered.snapshotToken().equals(snapshot.snapshotToken()),
                "同规格不同顺序 snapshotToken 不同（顺序影响下载顺序）");
        BiliEnqueueVerifier.Snapshot changedSpec = new BiliEnqueueVerifier.Snapshot(
                List.of(i1, confirmed(bv, 205L, 3, "64", "h264", "30280"), i3));
        check(!changedSpec.snapshotToken().equals(snapshot.snapshotToken()),
                "任一集轨道变化使 snapshotToken 变化");
        check(new BiliEnqueueVerifier.Snapshot(List.of(i1), "  ").createdAuthTag()
                .equals("anonymous"), "空白 authTag 归一为 anonymous");
        check(new BiliEnqueueVerifier.Snapshot(List.of(i1), "login-A").createdAuthTag()
                .equals("login-A"), "自定义登录会话标签保留");
        expectIllegalArgument(() -> new BiliEnqueueVerifier.Snapshot(List.of()),
                "空确认列表必须拒绝");
        expectIllegalArgument(() -> new BiliEnqueueVerifier.Snapshot(List.of(i1, i1)),
                "重复 stableKey 必须拒绝");
        expectIllegalArgument(() -> new BiliEnqueueVerifier.ConfirmedItem(
                "  ", 1L, 1, "80", "h264", "30280", "p"), "空 bvid 必须拒绝");
        expectIllegalArgument(() -> new BiliEnqueueVerifier.ConfirmedItem(
                bv, 0L, 1, "80", "h264", "30280", "p"), "cid<=0 必须拒绝");
        expectIllegalArgument(() -> new BiliEnqueueVerifier.ConfirmedItem(
                bv, 1L, 0, "80", "h264", "30280", "p"), "page<=0 必须拒绝");
        expectIllegalArgument(() -> new BiliEnqueueVerifier.EnqueuedItem(
                bv, 1L, 1, "80", "h264", "30280", "  "), "空来源 token 必须拒绝");

        // 2. Full matching enqueue and each mismatch branch.
        BiliEnqueueVerifier.EnqueuedItem e1 = enqueued(i1, snapshot);
        BiliEnqueueVerifier.EnqueuedItem e2 = enqueued(i2, snapshot);
        BiliEnqueueVerifier.EnqueuedItem e3 = enqueued(i3, snapshot);
        List<BiliEnqueueVerifier.EnqueuedItem> exact = List.of(e1, e2, e3);
        BiliEnqueueVerifier.VerifyResult exactResult = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, exact, "anonymous", true);
        check(exactResult.ok() && exactResult.errors().isEmpty()
                && exactResult.acceptedItemsInOrder().equals(List.of(i1, i2, i3)),
                "完全一致的入队集合通过并返回有序确认项");
        BiliEnqueueVerifier.VerifyResult exactResult5 = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, exact, "anonymous", true, false);
        check(exactResult5.ok() && exactResult5.errors().isEmpty(),
                "五参默认 allowSubsetRetry=false 完全一致通过");

        BiliEnqueueVerifier.VerifyResult missing = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, List.of(e1, e3), "anonymous", true);
        check(!missing.ok() && hasError(missing.errors(), "BV1TEST:205", "缺少")
                && hasError(missing.errors(), "不一致"), "少一集（缺 cid 205）报错且不通过");

        BiliEnqueueVerifier.EnqueuedItem extra999 = replaced(snapshot, 999L, 4,
                "80", "h264", "30280", snapshot.snapshotToken());
        BiliEnqueueVerifier.VerifyResult extra = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, List.of(e1, e2, e3, extra999), "anonymous", true);
        check(!extra.ok() && hasError(extra.errors(), "BV1TEST:999", "不在已选")
                && hasError(extra.errors(), "入队数量 4", "确认选集数量 3"),
                "混入未选 cid 999 报多余并指明 ID");
        BiliEnqueueVerifier.EnqueuedItem extra102 = replaced(snapshot, 102L, 2,
                "80", "h264", "30280", snapshot.snapshotToken());
        BiliEnqueueVerifier.VerifyResult wrongPart = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, List.of(e1, extra102, e3), "anonymous", true);
        check(!wrongPart.ok() && hasError(wrongPart.errors(), "BV1TEST:102", "不在已选"),
                "错下 P2 其它 cid 102 被判未在已选列表");

        BiliEnqueueVerifier.EnqueuedItem lowQuality = replaced(snapshot, 205L, 3,
                "64", "h264", "30280", snapshot.snapshotToken());
        BiliEnqueueVerifier.VerifyResult qualityResult = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, List.of(e1, lowQuality, e3), "anonymous", true);
        check(!qualityResult.ok()
                && hasError(qualityResult.errors(), "BV1TEST:205", "画质", "80", "64")
                && qualityResult.acceptedItemsInOrder().equals(List.of(i1, i3)),
                "画质 80 被降为 64 检出且不将该集列入 accepted");

        BiliEnqueueVerifier.EnqueuedItem badCodec = replaced(snapshot, 309L, 8,
                "80", "av1", "30280", snapshot.snapshotToken());
        BiliEnqueueVerifier.VerifyResult codecResult = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, List.of(e1, e2, badCodec), "anonymous", true);
        check(!codecResult.ok()
                && hasError(codecResult.errors(), "BV1TEST:309", "编码", "h264", "av1"),
                "编码 h264 被换为 av1 检出");

        BiliEnqueueVerifier.EnqueuedItem badAudio = replaced(snapshot, 101L, 1,
                "80", "h264", "30232", snapshot.snapshotToken());
        BiliEnqueueVerifier.VerifyResult audioResult = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, List.of(badAudio, e2, e3), "anonymous", true);
        check(!audioResult.ok()
                && hasError(audioResult.errors(), "BV1TEST:101", "音轨", "30280", "30232"),
                "音轨被换检出");

        BiliEnqueueVerifier.EnqueuedItem badPage = replaced(snapshot, 205L, 2,
                "80", "h264", "30280", snapshot.snapshotToken());
        BiliEnqueueVerifier.VerifyResult pageResult = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, List.of(e1, badPage, e3), "anonymous", true);
        check(!pageResult.ok()
                && hasError(pageResult.errors(), "BV1TEST:205", "页码", "3", "2"),
                "page 不符检出");

        BiliEnqueueVerifier.EnqueuedItem staleToken = replaced(snapshot, 205L, 3,
                "80", "h264", "30280", "stale-token");
        BiliEnqueueVerifier.VerifyResult tokenResult = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, List.of(e1, staleToken, e3), "anonymous", true);
        check(!tokenResult.ok()
                && hasError(tokenResult.errors(), "BV1TEST:205", "sourceSnapshotToken", "不一致"),
                "sourceSnapshotToken 不符检出");

        BiliEnqueueVerifier.EnqueuedItem allWrong = replaced(snapshot, 205L, 2,
                "64", "av1", "30232", "stale-token");
        BiliEnqueueVerifier.VerifyResult multiError = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, List.of(allWrong), "anonymous", true, true);
        check(!multiError.ok()
                && hasError(multiError.errors(), "BV1TEST:205", "sourceSnapshotToken")
                && hasError(multiError.errors(), "BV1TEST:205", "页码")
                && hasError(multiError.errors(), "BV1TEST:205", "画质")
                && hasError(multiError.errors(), "BV1TEST:205", "编码")
                && hasError(multiError.errors(), "BV1TEST:205", "音轨")
                && multiError.errors().size() >= 5,
                "单项多项不符全部列入 errors 不短路");

        BiliEnqueueVerifier.VerifyResult authChanged = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, exact, "login-B", true);
        check(!authChanged.ok()
                && hasError(authChanged.errors(), "登录会话", "anonymous", "login-B")
                && authChanged.acceptedItemsInOrder().isEmpty(),
                "登录会话标签变化整体失败且 accepted 为空");
        BiliEnqueueVerifier.VerifyResult notAuthorized = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, exact, "anonymous", false);
        check(!notAuthorized.ok()
                && hasError(notAuthorized.errors(), "授权", "失效")
                && notAuthorized.acceptedItemsInOrder().isEmpty(),
                "snapshotStillAuthorized=false 整体失败且 accepted 为空");
        BiliEnqueueVerifier.Snapshot loginSnapshot = new BiliEnqueueVerifier.Snapshot(
                List.of(i1), "login-A");
        BiliEnqueueVerifier.VerifyResult loginOk = BiliEnqueueVerifier.verifyEnqueues(
                loginSnapshot, List.of(enqueued(i1, loginSnapshot)), "login-A", true);
        check(loginOk.ok(), "匹配登录会话标签且授权有效时通过");
        BiliEnqueueVerifier.VerifyResult loginBad = BiliEnqueueVerifier.verifyEnqueues(
                loginSnapshot, List.of(enqueued(i1, loginSnapshot)), "login-B", true);
        check(!loginBad.ok() && hasError(loginBad.errors(), "登录会话", "login-A", "login-B"),
                "不同登录标签拒绝");

        BiliEnqueueVerifier.VerifyResult duplicate = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, List.of(e1, e2, e3, e2), "anonymous", true);
        check(!duplicate.ok()
                && hasError(duplicate.errors(), "重复包含分集", "BV1TEST:205"),
                "toEnqueue 内部重复 stableKey 报错");
        BiliEnqueueVerifier.VerifyResult empty = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, List.of(), "anonymous", true);
        check(!empty.ok() && hasError(empty.errors(), "入队列表为空"),
                "空 toEnqueue 失败");
        BiliEnqueueVerifier.VerifyResult emptySubset = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, List.of(), "anonymous", true, true);
        check(!emptySubset.ok() && hasError(emptySubset.errors(), "入队列表为空"),
                "空 toEnqueue 即使允许子集重试也失败");

        // 3. allowSubsetRetry behaviour.
        BiliEnqueueVerifier.VerifyResult subsetOne = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, List.of(e2), "anonymous", true, true);
        check(subsetOne.ok() && subsetOne.errors().isEmpty()
                && subsetOne.acceptedItemsInOrder().equals(List.of(i2)),
                "allowSubsetRetry=true 只重试 1 个失败项且规格一致通过");
        BiliEnqueueVerifier.VerifyResult subsetTwo = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, List.of(e1, e3), "anonymous", true, true);
        check(subsetTwo.ok() && subsetTwo.errors().isEmpty()
                && subsetTwo.acceptedItemsInOrder().equals(List.of(i1, i3)),
                "allowSubsetRetry=true 传 2 集通过");
        BiliEnqueueVerifier.VerifyResult subsetDefault = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, List.of(e2), "anonymous", true, false);
        check(!subsetDefault.ok() && hasError(subsetDefault.errors(), "BV1TEST:101", "缺少")
                && hasError(subsetDefault.errors(), "BV1TEST:309", "缺少"),
                "默认不允许子集重试");
        BiliEnqueueVerifier.VerifyResult subsetExtra = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, List.of(e2, extra999), "anonymous", true, true);
        check(!subsetExtra.ok() && hasError(subsetExtra.errors(), "BV1TEST:999", "不在已选"),
                "子集重试混入未选 ID 仍拒绝");
        BiliEnqueueVerifier.VerifyResult subsetBadTrack = BiliEnqueueVerifier.verifyEnqueues(
                snapshot, List.of(lowQuality), "anonymous", true, true);
        check(!subsetBadTrack.ok()
                && hasError(subsetBadTrack.errors(), "BV1TEST:205", "画质", "80", "64"),
                "子集重试仍严格核对每项轨道");

        // 4. ConsumptionGuard single-use ticket per snapshotToken.
        BiliEnqueueVerifier.ConsumptionGuard guard = new BiliEnqueueVerifier.ConsumptionGuard();
        String ticket = snapshot.confirmTicket();
        check(!guard.consumeOnce(snapshot, "wrong-ticket"), "错误 ticket 消费失败");
        check(!guard.isConsumed(snapshot.snapshotToken())
                && guard.consumedCount() == 0, "错误 ticket 不标记已消费");
        check(guard.consumeOnce(snapshot, ticket), "正确 ticket 首次消费成功");
        check(!guard.consumeOnce(snapshot, ticket), "同票据/同 snapshotToken 第二次消费失败");
        check(guard.isConsumed(snapshot.snapshotToken()) && guard.consumedCount() == 1,
                "消费后记录 snapshotToken");
        check(!guard.consumeOnce(null, ticket) && !guard.consumeOnce(snapshot, null),
                "guard 对 null 输入安全返回 false");
        BiliEnqueueVerifier.Snapshot sameContent = new BiliEnqueueVerifier.Snapshot(
                List.of(i1, i2, i3));
        check(sameContent.snapshotToken().equals(snapshot.snapshotToken())
                && !sameContent.confirmTicket().equals(ticket),
                "同内容新快照 snapshotToken 相同但 ticket 不同");
        check(!guard.consumeOnce(sameContent, sameContent.confirmTicket()),
                "已消费的 snapshotToken 不接受同内容新快照票据");

        // 5. Receipt multiset against confirmed selection minus allowed skips.
        List<String> selectedKeys = snapshot.selectionSummary();
        BiliEnqueueVerifier.ReceiptCheck receiptOk = BiliEnqueueVerifier
                .verifyReceiptsAgainstSelection(snapshot, selectedKeys, Set.of());
        check(receiptOk.ok() && receiptOk.missing().isEmpty()
                && receiptOk.unexpected().isEmpty() && receiptOk.duplicated().isEmpty(),
                "恰好 3 集回执与所选 ID 一一对应通过");
        BiliEnqueueVerifier.ReceiptCheck receiptMissing = BiliEnqueueVerifier
                .verifyReceiptsAgainstSelection(snapshot,
                        List.of("BV1TEST:101", "BV1TEST:309"), Set.of());
        check(!receiptMissing.ok()
                && receiptMissing.missing().equals(List.of("BV1TEST:205"))
                && receiptMissing.unexpected().isEmpty()
                && receiptMissing.duplicated().isEmpty(),
                "漏 1 集报 missing");
        BiliEnqueueVerifier.ReceiptCheck receiptExtra = BiliEnqueueVerifier
                .verifyReceiptsAgainstSelection(snapshot,
                        List.of("BV1TEST:101", "BV1TEST:205", "BV1TEST:309", "BV1TEST:999"),
                        Set.of());
        check(!receiptExtra.ok()
                && receiptExtra.unexpected().equals(List.of("BV1TEST:999"))
                && receiptExtra.missing().isEmpty()
                && receiptExtra.duplicated().isEmpty(),
                "多 1 集报 unexpected");
        BiliEnqueueVerifier.ReceiptCheck receiptDup = BiliEnqueueVerifier
                .verifyReceiptsAgainstSelection(snapshot,
                        List.of("BV1TEST:101", "BV1TEST:205", "BV1TEST:309", "BV1TEST:205"),
                        Set.of());
        check(!receiptDup.ok()
                && receiptDup.duplicated().equals(List.of("BV1TEST:205"))
                && receiptDup.missing().isEmpty()
                && receiptDup.unexpected().isEmpty(),
                "重复 1 集报 duplicated");
        BiliEnqueueVerifier.ReceiptCheck receiptSkip = BiliEnqueueVerifier
                .verifyReceiptsAgainstSelection(snapshot,
                        List.of("BV1TEST:101", "BV1TEST:309"), Set.of("BV1TEST:205"));
        check(receiptSkip.ok() && receiptSkip.missing().isEmpty()
                && receiptSkip.unexpected().isEmpty() && receiptSkip.duplicated().isEmpty(),
                "allowedSkippedKeys 中的分集不计 missing");
        BiliEnqueueVerifier.ReceiptCheck receiptSkipMissing = BiliEnqueueVerifier
                .verifyReceiptsAgainstSelection(snapshot,
                        List.of("BV1TEST:101"), Set.of("BV1TEST:205"));
        check(!receiptSkipMissing.ok()
                && receiptSkipMissing.missing().equals(List.of("BV1TEST:309")),
                "允许跳过后仍漏报剩余缺集");
        BiliEnqueueVerifier.ReceiptCheck receiptSkippedPresent = BiliEnqueueVerifier
                .verifyReceiptsAgainstSelection(snapshot, selectedKeys, Set.of("BV1TEST:205"));
        check(!receiptSkippedPresent.ok()
                && receiptSkippedPresent.unexpected().equals(List.of("BV1TEST:205")),
                "回执出现已允许跳过的集合仍视为 unexpected");

        System.out.println("PASS " + checks + " S05EnqueueChecks");
    }
}
