package app.link.mobile;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

/**
 * Pure-JDK S17 subscription trigger deduplication, cooldown and failure-backoff
 * rules.
 *
 * <p>Two-phase contract: {@link Engine#evaluate} is strictly read-only (safe for
 * repeated dry-run previews and never mutates seen IDs/cooldown); after an
 * actual execution, {@link Engine#commitRun} commits cooldown time and only the
 * succeeded stable IDs, leaving failed IDs unseen for補下 retry.</p>
 */
public final class SubscriptionTriggerRules {
    public static final int FAILURE_PAUSE_THRESHOLD = 5;

    private SubscriptionTriggerRules() {}

    public record Rule(String ruleId, String sourceKey, boolean enabled,
                       int maxItemsPerRun, long cooldownMs, long onlyNewAfterMs) {
        public Rule {
            ruleId = requireText(ruleId, "ruleId");
            sourceKey = requireText(sourceKey, "sourceKey");
            if (maxItemsPerRun < 1)
                throw new IllegalArgumentException("maxItemsPerRun 必须 >= 1");
            if (cooldownMs < 0L)
                throw new IllegalArgumentException("cooldownMs 不能为负数");
        }
    }

    public record Item(String stableId, long publishTimeMs, String title, boolean available) {
        public Item {
            stableId = requireText(stableId, "stableId");
            title = title == null ? "" : title;
        }
    }

    public record Decision(List<String> acceptedStableIds,
                           int skippedDuplicateCount,
                           int skippedBaselineOrOldCount,
                           int skippedUnavailableCount,
                           int skippedOverLimitCount,
                           boolean triggered,
                           boolean inCooldown) {
        public Decision {
            if (acceptedStableIds == null)
                throw new IllegalArgumentException("acceptedStableIds 不能为空");
            List<String> copy = new ArrayList<>();
            for (String id : acceptedStableIds) {
                if (id == null) throw new IllegalArgumentException("acceptedStableIds 不能含空项");
                copy.add(id);
            }
            acceptedStableIds = Collections.unmodifiableList(copy);
            if (skippedDuplicateCount < 0 || skippedBaselineOrOldCount < 0
                    || skippedUnavailableCount < 0 || skippedOverLimitCount < 0)
                throw new IllegalArgumentException("跳过计数不能为负数");
        }

        public int acceptedCount() { return acceptedStableIds.size(); }
    }

    private static final class RuleState {
        final LinkedHashSet<String> seenIds = new LinkedHashSet<>();
        long lastTriggeredAtMs;
        boolean hasTriggeredBefore;
        int consecutiveFailures;
        int lastAttemptedCount;

        RuleState() {}
    }

    public static final class Engine {
        private final LinkedHashMap<String, RuleState> states = new LinkedHashMap<>();

        /**
         * Read-only evaluation. Candidates are filtered in this precedence:
         * unavailable -> already seen -> same-batch duplicate -> baseline/old
         * (publishTime <= onlyNewAfterMs) -> eligible. Baseline/old items are
         * deliberately NOT added to persistent seenIds; they stay stable as
         * baselineOld skips on future evaluations. Eligible items are sorted by
         * publishTime ascending, then stableId lexicographically, and capped by
         * maxItemsPerRun. Nothing is committed here.
         */
        public synchronized Decision evaluate(Rule rule, List<Item> candidates, long nowMs) {
            if (rule == null) throw new IllegalArgumentException("rule 不能为空");
            if (!rule.enabled()) {
                return new Decision(Collections.emptyList(), 0, 0, 0, 0, false, false);
            }
            RuleState state = states.get(rule.ruleId());
            boolean inCooldown = state != null && state.hasTriggeredBefore
                    && nowMs - state.lastTriggeredAtMs < rule.cooldownMs();
            if (inCooldown) {
                // Cooldown rejects the whole evaluation without consuming new IDs.
                return new Decision(Collections.emptyList(), 0, 0, 0, 0, false, true);
            }
            if (candidates == null)
                throw new IllegalArgumentException("candidates 不能为空");

            Set<String> historicalSeen = state == null
                    ? Collections.<String>emptySet() : state.seenIds;
            Set<String> batchSeen = new HashSet<>();
            List<Item> eligible = new ArrayList<>();
            int duplicate = 0;
            int baselineOrOld = 0;
            int unavailable = 0;

            for (Item item : candidates) {
                if (item == null) throw new IllegalArgumentException("候选条目不能为空");
                if (!item.available()) {
                    unavailable++;
                    continue;
                }
                String id = item.stableId();
                if (historicalSeen.contains(id)) {
                    duplicate++;
                    continue;
                }
                if (!batchSeen.add(id)) {
                    duplicate++;
                    continue;
                }
                if (item.publishTimeMs() <= rule.onlyNewAfterMs()) {
                    baselineOrOld++;
                    continue;
                }
                eligible.add(item);
            }
            eligible.sort((a, b) -> {
                int byTime = Long.compare(a.publishTimeMs(), b.publishTimeMs());
                return byTime != 0 ? byTime : a.stableId().compareTo(b.stableId());
            });
            int take = Math.min(rule.maxItemsPerRun(), eligible.size());
            int overLimit = eligible.size() - take;
            List<String> accepted = new ArrayList<>();
            for (int i = 0; i < take; i++) accepted.add(eligible.get(i).stableId());
            boolean triggered = !accepted.isEmpty();
            return new Decision(accepted, duplicate, baselineOrOld, unavailable,
                    overLimit, triggered, false);
        }

        /**
         * Commit an actual execution: set cooldown based at nowMs and add only
         * succeededIds to persistent seenIds. failedIds stay unseen so a later
         * evaluation retries them; attemptedCount is recorded for diagnostics.
         */
        public synchronized void commitRun(Rule rule, long nowMs,
                                           List<String> succeededIds,
                                           List<String> failedIds,
                                           int attemptedCount) {
            if (rule == null) throw new IllegalArgumentException("rule 不能为空");
            if (attemptedCount < 0)
                throw new IllegalArgumentException("attemptedCount 不能为负数");
            List<String> succeeded = normalizeIds(succeededIds);
            List<String> failed = normalizeIds(failedIds);
            Set<String> failedSet = new HashSet<>(failed);
            for (String id : succeeded) {
                if (failedSet.contains(id))
                    throw new IllegalArgumentException("succeededIds 与 failedIds 不能重叠：" + id);
            }
            RuleState state = states.computeIfAbsent(rule.ruleId(), key -> new RuleState());
            state.seenIds.addAll(succeeded);
            state.lastTriggeredAtMs = nowMs;
            state.hasTriggeredBefore = true;
            state.lastAttemptedCount = attemptedCount;
        }

        public synchronized boolean isInCooldown(Rule rule, long nowMs) {
            if (rule == null) throw new IllegalArgumentException("rule 不能为空");
            if (!rule.enabled()) return false;
            RuleState state = states.get(rule.ruleId());
            return state != null && state.hasTriggeredBefore
                    && nowMs - state.lastTriggeredAtMs < rule.cooldownMs();
        }

        /** Absolute timestamp when the rule may next trigger; nowMs if no cooldown is pending. */
        public synchronized long cooldownUntilMs(Rule rule, long nowMs) {
            if (rule == null) throw new IllegalArgumentException("rule 不能为空");
            RuleState state = states.get(rule.ruleId());
            if (state == null || !state.hasTriggeredBefore) return nowMs;
            long until = state.lastTriggeredAtMs + rule.cooldownMs();
            if (rule.cooldownMs() > 0L && until < state.lastTriggeredAtMs) until = Long.MAX_VALUE;
            return Math.max(nowMs, until);
        }

        public synchronized int recordSourceFailure(String ruleId) {
            String key = requireText(ruleId, "ruleId");
            RuleState state = states.computeIfAbsent(key, ignored -> new RuleState());
            if (state.consecutiveFailures < Integer.MAX_VALUE) state.consecutiveFailures++;
            return state.consecutiveFailures;
        }

        public synchronized void recordSourceSuccess(String ruleId) {
            String key = requireText(ruleId, "ruleId");
            RuleState state = states.computeIfAbsent(key, ignored -> new RuleState());
            state.consecutiveFailures = 0;
        }

        public synchronized boolean shouldPauseRule(String ruleId) {
            if (ruleId == null) return false;
            RuleState state = states.get(ruleId.trim());
            return state != null && state.consecutiveFailures >= FAILURE_PAUSE_THRESHOLD;
        }

        public synchronized void resetFailures(String ruleId) {
            String key = requireText(ruleId, "ruleId");
            RuleState state = states.get(key);
            if (state != null) state.consecutiveFailures = 0;
        }

        /** Manual user recovery: clear failure streak so automation may be resumed. */
        public synchronized void manualReenable(String ruleId) {
            resetFailures(ruleId);
        }

        public synchronized int consecutiveFailures(String ruleId) {
            if (ruleId == null) return 0;
            RuleState state = states.get(ruleId.trim());
            return state == null ? 0 : state.consecutiveFailures;
        }

        public synchronized int seenCount(String ruleId) {
            if (ruleId == null) return 0;
            RuleState state = states.get(ruleId.trim());
            return state == null ? 0 : state.seenIds.size();
        }

        public synchronized boolean isSeen(String ruleId, String stableId) {
            if (ruleId == null || stableId == null) return false;
            RuleState state = states.get(ruleId.trim());
            return state != null && state.seenIds.contains(stableId.trim());
        }

        public synchronized long lastTriggeredAtMs(String ruleId) {
            if (ruleId == null) return -1L;
            RuleState state = states.get(ruleId.trim());
            return state == null || !state.hasTriggeredBefore ? -1L : state.lastTriggeredAtMs;
        }
    }

    private static List<String> normalizeIds(List<String> ids) {
        if (ids == null) return Collections.emptyList();
        LinkedHashSet<String> unique = new LinkedHashSet<>();
        for (String id : ids) {
            if (id == null) continue;
            String trimmed = id.trim();
            if (!trimmed.isEmpty()) unique.add(trimmed);
        }
        return new ArrayList<>(unique);
    }

    private static String requireText(String value, String label) {
        if (value == null || value.trim().isEmpty())
            throw new IllegalArgumentException(label + " 不能为空");
        return value.trim();
    }
}
