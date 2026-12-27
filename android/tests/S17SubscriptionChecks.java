package app.link.mobile;

import java.util.ArrayList;
import java.util.List;

/** Offline JVM checks for S17 subscription trigger dedupe, cooldown and failure backoff. */
final class S17SubscriptionChecks {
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

    private static SubscriptionTriggerRules.Rule rule(String id, boolean enabled, int max,
                                                       long cooldownMs, long baselineMs) {
        return new SubscriptionTriggerRules.Rule(id, "author-1", enabled, max,
                cooldownMs, baselineMs);
    }

    private static SubscriptionTriggerRules.Item item(String id, long publishTimeMs,
                                                       boolean available) {
        return new SubscriptionTriggerRules.Item(id, publishTimeMs, "标题-" + id, available);
    }

    public static void main(String[] args) {
        // 1. Validation and disabled rules produce all-zero decisions.
        expectIllegalArgument(() -> new SubscriptionTriggerRules.Rule(
                " ", "author-1", true, 1, 0L, 0L), "空 ruleId 拒绝");
        expectIllegalArgument(() -> new SubscriptionTriggerRules.Rule(
                "r", " ", true, 1, 0L, 0L), "空 sourceKey 拒绝");
        expectIllegalArgument(() -> new SubscriptionTriggerRules.Rule(
                "r", "author-1", true, 0, 0L, 0L), "maxItemsPerRun=0 拒绝");
        expectIllegalArgument(() -> new SubscriptionTriggerRules.Rule(
                "r", "author-1", true, 1, -1L, 0L), "负 cooldownMs 拒绝");
        expectIllegalArgument(() -> new SubscriptionTriggerRules.Item(
                " ", 1L, "t", true), "空 stableId 拒绝");
        check(SubscriptionTriggerRules.FAILURE_PAUSE_THRESHOLD == 5,
                "失败熔断阈值为 5");

        SubscriptionTriggerRules.Engine engine = new SubscriptionTriggerRules.Engine();
        SubscriptionTriggerRules.Rule disabled = rule("r-disabled", false, 10, 1000L, 100L);
        SubscriptionTriggerRules.Decision disabledDecision = engine.evaluate(
                disabled, List.of(item("new-1", 500L, true)), 1000L);
        check(!disabledDecision.triggered()
                && !disabledDecision.inCooldown()
                && disabledDecision.acceptedStableIds().isEmpty()
                && disabledDecision.skippedDuplicateCount() == 0
                && disabledDecision.skippedBaselineOrOldCount() == 0
                && disabledDecision.skippedUnavailableCount() == 0
                && disabledDecision.skippedOverLimitCount() == 0,
                "enabled=false 不触发且所有计数为 0");
        check(engine.seenCount("r-disabled") == 0
                && engine.lastTriggeredAtMs("r-disabled") == -1L,
                "禁用规则不写账本");

        // 2. Pure dry-run evaluate twice is identical and never pollutes seen/cooldown.
        SubscriptionTriggerRules.Rule dryRule = rule("r-dry", true, 10, 5000L, 100L);
        List<SubscriptionTriggerRules.Item> dryItems = List.of(
                item("dry-b", 300L, true),
                item("dry-a", 200L, true),
                item("dry-old", 50L, true),
                item("dry-bad", 400L, false));
        SubscriptionTriggerRules.Decision dry1 = engine.evaluate(dryRule, dryItems, 1000L);
        SubscriptionTriggerRules.Decision dry2 = engine.evaluate(dryRule, dryItems, 1000L);
        check(dry1.equals(dry2) && dry1.triggered()
                && dry1.acceptedStableIds().equals(List.of("dry-a", "dry-b")),
                "连续两次 dry-run 结果完全相同");
        check(dry1.skippedBaselineOrOldCount() == 1
                && dry1.skippedUnavailableCount() == 1
                && dry1.skippedOverLimitCount() == 0,
                "dry-run 跳过分类正确");
        check(engine.seenCount("r-dry") == 0
                && engine.lastTriggeredAtMs("r-dry") == -1L
                && !engine.isInCooldown(dryRule, 1001L),
                "dry-run 不消费 seenIds/不更新冷却账本");
        check(engine.cooldownUntilMs(dryRule, 777L) == 777L,
                "从未触发的规则下次可触发时间为 nowMs");

        // 3. 10 candidates: 2 unavailable + 3 baseline-old + 3 new + 2 same-batch duplicates.
        SubscriptionTriggerRules.Engine classifyEngine = new SubscriptionTriggerRules.Engine();
        SubscriptionTriggerRules.Rule classifyRule = rule("r-classify", true, 10, 1000L, 100L);
        List<SubscriptionTriggerRules.Item> ten = List.of(
                item("u-1", 120L, false),
                item("u-2", 130L, false),
                item("old-1", 100L, true),  // equal baseline is old
                item("old-2", 80L, true),
                item("old-3", 99L, true),
                item("new-b", 300L, true),
                item("new-a", 300L, true),
                item("new-c", 250L, true),
                item("new-b", 300L, true),  // same-batch duplicate
                item("new-c", 260L, true)); // same-batch duplicate
        SubscriptionTriggerRules.Decision classified = classifyEngine.evaluate(
                classifyRule, ten, 1000L);
        check(classified.triggered() && !classified.inCooldown(),
                "10 候选存在有效新作时触发");
        check(classified.skippedUnavailableCount() == 2,
                "2 个 unavailable 计数准确");
        check(classified.skippedBaselineOrOldCount() == 3,
                "3 个发布时间 <= baseline 旧作计数准确");
        check(classified.skippedDuplicateCount() == 2,
                "同批次 2 个重复 stableId 计入 duplicate");
        check(classified.skippedOverLimitCount() == 0,
                "maxItemsPerRun=10 不超限");
        check(classified.acceptedStableIds().equals(List.of("new-c", "new-a", "new-b")),
                "accepted 按发布时间升序（同时间 a 在 b 前）");
        check(classified.acceptedCount()
                        + classified.skippedDuplicateCount()
                        + classified.skippedBaselineOrOldCount()
                        + classified.skippedUnavailableCount()
                        + classified.skippedOverLimitCount() == ten.size(),
                "分类计数总和等于候选总数");
        check(classifyEngine.seenCount("r-classify") == 0,
                "evaluate 不改 seenIds（基线旧作也未污染账本）");
        SubscriptionTriggerRules.Decision classifiedAgain = classifyEngine.evaluate(
                classifyRule, ten, 1001L);
        check(classifiedAgain.equals(classified),
                "未 commit 前再次 evaluate 分类/结果稳定一致");

        SubscriptionTriggerRules.Engine limitedEngine = new SubscriptionTriggerRules.Engine();
        SubscriptionTriggerRules.Rule limitedRule = rule("r-limit", true, 2, 1000L, 100L);
        SubscriptionTriggerRules.Decision limited = limitedEngine.evaluate(
                limitedRule, ten, 1000L);
        check(limited.acceptedStableIds().equals(List.of("new-c", "new-a"))
                && limited.skippedOverLimitCount() == 1
                && limited.skippedDuplicateCount() == 2
                && limited.skippedBaselineOrOldCount() == 3
                && limited.skippedUnavailableCount() == 2,
                "maxItemsPerRun=2 时只取前 2 个并计 1 个超限");
        check(limitedEngine.seenCount("r-limit") == 0
                && limitedEngine.lastTriggeredAtMs("r-limit") == -1L,
                "超限 dry-run 仍不写账本");

        // 4. Partial failure commit: succeeded seen, failed retried after cooldown.
        SubscriptionTriggerRules.Engine commitEngine = new SubscriptionTriggerRules.Engine();
        SubscriptionTriggerRules.Rule commitRule = rule("r-commit", true, 10, 1000L, 100L);
        List<SubscriptionTriggerRules.Item> firstBatch = List.of(
                item("n-1", 200L, true),
                item("n-2", 210L, true),
                item("n-3", 220L, true));
        SubscriptionTriggerRules.Decision first = commitEngine.evaluate(
                commitRule, firstBatch, 1000L);
        check(first.triggered()
                && first.acceptedStableIds().equals(List.of("n-1", "n-2", "n-3")),
                "首次 3 个新作品按序选中");
        commitEngine.commitRun(commitRule, 1000L,
                List.of("n-1", "n-2"), List.of("n-3"), 3);
        check(commitEngine.seenCount("r-commit") == 2
                && commitEngine.isSeen("r-commit", "n-1")
                && commitEngine.isSeen("r-commit", "n-2")
                && !commitEngine.isSeen("r-commit", "n-3"),
                "commitRun 只把成功 2 项加入 seen，失败 n-3 保留可补下");
        check(commitEngine.lastTriggeredAtMs("r-commit") == 1000L,
                "commitRun 更新 lastTriggeredAtMs");

        SubscriptionTriggerRules.Decision inCooldown = commitEngine.evaluate(
                commitRule, firstBatch, 1500L);
        check(!inCooldown.triggered() && inCooldown.inCooldown()
                && inCooldown.acceptedStableIds().isEmpty()
                && inCooldown.skippedDuplicateCount() == 0
                && inCooldown.skippedBaselineOrOldCount() == 0
                && inCooldown.skippedUnavailableCount() == 0
                && inCooldown.skippedOverLimitCount() == 0,
                "冷却期内 evaluate 返回 inCooldown=true 且不消费候选");
        check(commitEngine.isInCooldown(commitRule, 1500L)
                && !commitEngine.isInCooldown(commitRule, 2000L),
                "冷却边界为 now-last < cooldownMs");
        check(commitEngine.cooldownUntilMs(commitRule, 1500L) == 2000L
                && commitEngine.cooldownUntilMs(commitRule, 2500L) == 2500L,
                "cooldownUntilMs 返回下次可触发绝对时间");
        check(commitEngine.seenCount("r-commit") == 2
                && commitEngine.lastTriggeredAtMs("r-commit") == 1000L,
                "冷却拒绝不改 seenIds 与 lastTriggeredAtMs");

        List<SubscriptionTriggerRules.Item> retryBatch = List.of(
                item("n-1", 200L, true),
                item("n-2", 210L, true),
                item("n-3", 220L, true));
        SubscriptionTriggerRules.Decision retry = commitEngine.evaluate(
                commitRule, retryBatch, 2000L);
        check(retry.triggered() && !retry.inCooldown()
                && retry.acceptedStableIds().equals(List.of("n-3"))
                && retry.skippedDuplicateCount() == 2,
                "冷却后只补失败 n-3，成功 n-1/n-2 走 duplicate 跳过");
        commitEngine.commitRun(commitRule, 2000L, List.of("n-3"), List.of(), 1);
        check(commitEngine.seenCount("r-commit") == 3
                && commitEngine.isSeen("r-commit", "n-3"),
                "补下成功后 n-3 进入 seen");
        SubscriptionTriggerRules.Decision afterAllSeen = commitEngine.evaluate(
                commitRule, retryBatch, 3000L);
        check(!afterAllSeen.triggered() && !afterAllSeen.inCooldown()
                && afterAllSeen.acceptedStableIds().isEmpty()
                && afterAllSeen.skippedDuplicateCount() == 3,
                "全部已见后 triggered=false 且全部计 duplicate");

        // 0-match check commitRun(attemptedCount=0) can still establish cooldown.
        SubscriptionTriggerRules.Engine zeroEngine = new SubscriptionTriggerRules.Engine();
        SubscriptionTriggerRules.Rule zeroRule = rule("r-zero", true, 10, 500L, 100L);
        SubscriptionTriggerRules.Decision zero = zeroEngine.evaluate(
                zeroRule, List.of(item("old-only", 50L, true)), 100L);
        check(!zero.triggered() && zero.skippedBaselineOrOldCount() == 1
                && zeroEngine.seenCount("r-zero") == 0,
                "只有旧作时 triggered=false 且不写 seen");
        zeroEngine.commitRun(zeroRule, 100L, List.of(), List.of(), 0);
        SubscriptionTriggerRules.Decision zeroCooldown = zeroEngine.evaluate(
                zeroRule, List.of(item("new-later", 200L, true)), 300L);
        check(zeroCooldown.inCooldown() && !zeroCooldown.triggered(),
                "0 命中提交后更新冷却，冷却期内不触发");
        SubscriptionTriggerRules.Decision zeroAfter = zeroEngine.evaluate(
                zeroRule, List.of(item("new-later", 200L, true)), 600L);
        check(zeroAfter.triggered()
                && zeroAfter.acceptedStableIds().equals(List.of("new-later")),
                "冷却结束后可触发新作品");

        // 5. Deterministic sorting: publishTime ascending, stableId tie-break.
        SubscriptionTriggerRules.Rule sortRule = rule("r-sort", true, 10, 0L, 0L);
        List<SubscriptionTriggerRules.Item> orderA = List.of(
                item("b", 200L, true),
                item("a", 200L, true),
                item("c", 100L, true),
                item("d", 300L, true));
        List<SubscriptionTriggerRules.Item> orderB = new ArrayList<>();
        orderB.add(item("d", 300L, true));
        orderB.add(item("a", 200L, true));
        orderB.add(item("c", 100L, true));
        orderB.add(item("b", 200L, true));
        SubscriptionTriggerRules.Decision sortedA = new SubscriptionTriggerRules.Engine()
                .evaluate(sortRule, orderA, 1000L);
        SubscriptionTriggerRules.Decision sortedB = new SubscriptionTriggerRules.Engine()
                .evaluate(sortRule, orderB, 1000L);
        check(sortedA.acceptedStableIds().equals(List.of("c", "a", "b", "d")),
                "乱序输入按 publishTime 升序、同时间 stableId 字典序输出");
        check(sortedA.equals(sortedB),
                "两次不同乱序输入得到完全一致的确定性排序结果");

        // 6. Consecutive failures: threshold 5 -> pause; success/reset/manual clear.
        SubscriptionTriggerRules.Engine failureEngine = new SubscriptionTriggerRules.Engine();
        check(!failureEngine.shouldPauseRule("r-fail")
                && failureEngine.consecutiveFailures("r-fail") == 0,
                "未知规则失败计数为 0 且不暂停");
        for (int i = 1; i <= 4; i++) {
            check(failureEngine.recordSourceFailure("r-fail") == i
                    && !failureEngine.shouldPauseRule("r-fail"),
                    "连续失败 " + i + " 次未达暂停阈值");
        }
        check(failureEngine.recordSourceFailure("r-fail") == 5
                && failureEngine.shouldPauseRule("r-fail"),
                "连续失败 5 次 shouldPauseRule=true");
        check(failureEngine.recordSourceFailure("r-fail") == 6
                && failureEngine.shouldPauseRule("r-fail"),
                "超过 5 次仍保持暂停提示");
        failureEngine.recordSourceSuccess("r-fail");
        check(failureEngine.consecutiveFailures("r-fail") == 0
                && !failureEngine.shouldPauseRule("r-fail"),
                "recordSourceSuccess 清零失败计数并解除暂停");
        for (int i = 0; i < 5; i++) failureEngine.recordSourceFailure("r-fail");
        check(failureEngine.shouldPauseRule("r-fail"), "再次连续 5 次失败重新暂停");
        failureEngine.resetFailures("r-fail");
        check(!failureEngine.shouldPauseRule("r-fail")
                && failureEngine.consecutiveFailures("r-fail") == 0,
                "resetFailures 人工恢复清零");
        for (int i = 0; i < 5; i++) failureEngine.recordSourceFailure("r-fail");
        failureEngine.manualReenable("r-fail");
        check(!failureEngine.shouldPauseRule("r-fail"),
                "manualReenable 人工恢复清零");

        expectIllegalArgument(() -> commitEngine.commitRun(
                commitRule, 3000L, List.of("same"), List.of("same"), 1),
                "succeeded/failed 重叠拒绝");
        expectIllegalArgument(() -> commitEngine.commitRun(
                commitRule, 3000L, List.of(), List.of(), -1),
                "负 attemptedCount 拒绝");

        System.out.println("PASS " + checks + " S17SubscriptionChecks");
    }
}
