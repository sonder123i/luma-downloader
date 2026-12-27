package app.link.mobile;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.UUID;

/**
 * Pure-JDK pre-enqueue confirmation verifier and receipt identity checker for
 * Bilibili multi-part batches.
 *
 * <p>A confirmed snapshot records stable episode ids (bvid:cid), page numbers,
 * quality/codec/audio choices, login auth tag, snapshot token and one-time
 * confirmation ticket. Enqueue verification fails closed if selection,
 * specs, token, login or authorization changed; subset retry is explicit.</p>
 */
public final class BiliEnqueueVerifier {
    private static final char[] HEX = "0123456789abcdef".toCharArray();
    private static final String DEFAULT_AUTH_TAG = "anonymous";

    private BiliEnqueueVerifier() {}

    public record ConfirmedItem(String bvid, long cid, int page, String qualityId,
                                String videoCodec, String audioIdOrMode,
                                String planToken) {
        public ConfirmedItem {
            bvid = requireText(bvid, "bvid");
            if (cid <= 0L) throw new IllegalArgumentException("cid 必须大于 0");
            if (page <= 0) throw new IllegalArgumentException("page 必须为 1-based 正数");
            qualityId = requireText(qualityId, "qualityId");
            videoCodec = requireText(videoCodec, "videoCodec");
            audioIdOrMode = requireText(audioIdOrMode, "audioIdOrMode");
            planToken = requireText(planToken, "planToken");
        }

        public String stableKey() {
            return bvid + ":" + cid;
        }
    }

    public record EnqueuedItem(String bvid, long cid, int page, String qualityId,
                               String videoCodec, String audioIdOrMode,
                               String sourceSnapshotToken) {
        public EnqueuedItem {
            bvid = requireText(bvid, "bvid");
            if (cid <= 0L) throw new IllegalArgumentException("cid 必须大于 0");
            if (page <= 0) throw new IllegalArgumentException("page 必须为 1-based 正数");
            qualityId = requireText(qualityId, "qualityId");
            videoCodec = requireText(videoCodec, "videoCodec");
            audioIdOrMode = requireText(audioIdOrMode, "audioIdOrMode");
            sourceSnapshotToken = requireText(sourceSnapshotToken, "sourceSnapshotToken");
        }

        public String stableKey() {
            return bvid + ":" + cid;
        }
    }

    public static final class Snapshot {
        private final List<ConfirmedItem> items;
        private final String snapshotToken;
        private final String createdAuthTag;
        private final String confirmTicket;

        public Snapshot(List<ConfirmedItem> items) {
            this(items, DEFAULT_AUTH_TAG);
        }

        public Snapshot(List<ConfirmedItem> items, String createdAuthTag) {
            if (items == null || items.isEmpty())
                throw new IllegalArgumentException("确认快照不能为空");
            List<ConfirmedItem> copy = new ArrayList<>();
            Set<String> seenKeys = new HashSet<>();
            for (ConfirmedItem item : items) {
                if (item == null) throw new IllegalArgumentException("确认项不能为空");
                if (!seenKeys.add(item.stableKey()))
                    throw new IllegalArgumentException("确认快照包含重复分集 stableKey："
                            + item.stableKey());
                copy.add(item);
            }
            this.items = Collections.unmodifiableList(copy);
            this.createdAuthTag = normalizeAuthTag(createdAuthTag);
            this.snapshotToken = computeSnapshotToken(this.items);
            this.confirmTicket = UUID.randomUUID().toString();
        }

        public List<ConfirmedItem> items() {
            return items;
        }

        public String snapshotToken() {
            return snapshotToken;
        }

        public String createdAuthTag() {
            return createdAuthTag;
        }

        public String confirmTicket() {
            return confirmTicket;
        }

        /** Stable episode ids in confirmed order, used as expected selection/receipt set. */
        public List<String> selectionSummary() {
            List<String> keys = new ArrayList<>();
            for (ConfirmedItem item : items) keys.add(item.stableKey());
            return Collections.unmodifiableList(keys);
        }
    }

    public record VerifyResult(boolean ok, List<String> errors,
                               List<ConfirmedItem> acceptedItemsInOrder) {
        public VerifyResult {
            errors = immutableStrings(errors, "errors");
            if (acceptedItemsInOrder == null)
                throw new IllegalArgumentException("acceptedItemsInOrder 不能为空");
            List<ConfirmedItem> copy = new ArrayList<>();
            for (ConfirmedItem item : acceptedItemsInOrder) {
                if (item == null) throw new IllegalArgumentException("acceptedItemsInOrder 不能含空项");
                copy.add(item);
            }
            acceptedItemsInOrder = Collections.unmodifiableList(copy);
        }
    }

    public static final class ConsumptionGuard {
        private final LinkedHashSet<String> consumedSnapshotTokens = new LinkedHashSet<>();

        public synchronized boolean consumeOnce(Snapshot snapshot, String presentedTicket) {
            if (snapshot == null || presentedTicket == null) return false;
            if (!presentedTicket.equals(snapshot.confirmTicket())) return false;
            String token = snapshot.snapshotToken();
            if (consumedSnapshotTokens.contains(token)) return false;
            consumedSnapshotTokens.add(token);
            return true;
        }

        public synchronized boolean isConsumed(String snapshotToken) {
            return snapshotToken != null && consumedSnapshotTokens.contains(snapshotToken);
        }

        public synchronized int consumedCount() {
            return consumedSnapshotTokens.size();
        }
    }

    public record ReceiptCheck(boolean ok, List<String> missing, List<String> unexpected,
                               List<String> duplicated) {
        public ReceiptCheck {
            missing = immutableStrings(missing, "missing");
            unexpected = immutableStrings(unexpected, "unexpected");
            duplicated = immutableStrings(duplicated, "duplicated");
        }
    }

    public static VerifyResult verifyEnqueues(Snapshot snapshot, List<EnqueuedItem> toEnqueue,
                                              String currentAuthTag,
                                              boolean snapshotStillAuthorized) {
        return verifyEnqueues(snapshot, toEnqueue, currentAuthTag, snapshotStillAuthorized, false);
    }

    /**
     * Validate every enqueue item without short-circuiting and report all
     * problems in Chinese. Default requires an exact one-to-one key match;
     * allowSubsetRetry=true permits a non-empty subset of confirmed keys with
     * identical specs and token.
     */
    public static VerifyResult verifyEnqueues(Snapshot snapshot, List<EnqueuedItem> toEnqueue,
                                              String currentAuthTag,
                                              boolean snapshotStillAuthorized,
                                              boolean allowSubsetRetry) {
        if (snapshot == null) throw new IllegalArgumentException("snapshot 不能为空");
        List<String> errors = new ArrayList<>();
        boolean authorizationFailed = false;
        if (!snapshotStillAuthorized) {
            errors.add("当前登录或授权状态已失效，确认快照不再可用，请重新确认");
            authorizationFailed = true;
        }
        String normalizedAuth = normalizeAuthTag(currentAuthTag);
        if (!normalizedAuth.equals(snapshot.createdAuthTag())) {
            errors.add("登录会话已变化：确认创建于 " + snapshot.createdAuthTag()
                    + "，当前为 " + normalizedAuth + "，确认快照已失效，请重新确认");
            authorizationFailed = true;
        }

        LinkedHashMap<String, ConfirmedItem> confirmedByKey = new LinkedHashMap<>();
        for (ConfirmedItem item : snapshot.items())
            confirmedByKey.put(item.stableKey(), item);

        List<EnqueuedItem> enqueues = toEnqueue == null
                ? Collections.<EnqueuedItem>emptyList() : toEnqueue;
        if (enqueues.isEmpty()) errors.add("入队列表为空，禁止提交");

        List<ConfirmedItem> accepted = new ArrayList<>();
        LinkedHashSet<String> seenKeys = new LinkedHashSet<>();
        Set<String> presentKeys = new HashSet<>();

        for (EnqueuedItem enqueued : enqueues) {
            if (enqueued == null) {
                errors.add("入队列表包含空项");
                continue;
            }
            String key = enqueued.stableKey();
            presentKeys.add(key);
            boolean itemValid = true;
            if (!seenKeys.add(key)) {
                errors.add("入队列表重复包含分集 " + key);
                itemValid = false;
            }
            if (!enqueued.sourceSnapshotToken().equals(snapshot.snapshotToken())) {
                errors.add("分集 " + key + " 的来源确认令牌 sourceSnapshotToken 与当前快照不一致，"
                        + "确认后参数/选集/轨道已修改或快照已过期");
                itemValid = false;
            }
            ConfirmedItem expected = confirmedByKey.get(key);
            if (expected == null) {
                errors.add("分集 " + key + " 不在已选确认列表中（可能多选、错下其它分集或 cid 不属于已选集）");
                itemValid = false;
            } else {
                if (enqueued.page() != expected.page()) {
                    errors.add("分集 " + key + " 页码 page 不一致：确认 " + expected.page()
                            + "，实际 " + enqueued.page());
                    itemValid = false;
                }
                if (!enqueued.qualityId().equals(expected.qualityId())) {
                    errors.add("分集 " + key + " 画质 qualityId 不一致：确认 "
                            + expected.qualityId() + "，实际 " + enqueued.qualityId());
                    itemValid = false;
                }
                if (!enqueued.videoCodec().equals(expected.videoCodec())) {
                    errors.add("分集 " + key + " 编码 videoCodec 不一致：确认 "
                            + expected.videoCodec() + "，实际 " + enqueued.videoCodec());
                    itemValid = false;
                }
                if (!enqueued.audioIdOrMode().equals(expected.audioIdOrMode())) {
                    errors.add("分集 " + key + " 音轨 audioIdOrMode 不一致：确认 "
                            + expected.audioIdOrMode() + "，实际 " + enqueued.audioIdOrMode());
                    itemValid = false;
                }
            }
            if (itemValid && !authorizationFailed) accepted.add(expected);
        }

        if (!allowSubsetRetry) {
            if (enqueues.size() != snapshot.items().size()) {
                errors.add("入队数量 " + enqueues.size() + " 与确认选集数量 "
                        + snapshot.items().size() + " 不一致，默认要求一一对应");
            }
            for (ConfirmedItem item : snapshot.items()) {
                if (!presentKeys.contains(item.stableKey())) {
                    errors.add("确认选集缺少待入队分集 " + item.stableKey() + "（少选）");
                }
            }
        }

        boolean ok = errors.isEmpty();
        return new VerifyResult(ok, errors, ok || !authorizationFailed
                ? accepted : Collections.<ConfirmedItem>emptyList());
    }

    /**
     * Compare final published receipt stable keys (multiset) with the confirmed
     * selection minus explicitly allowed skips.
     */
    public static ReceiptCheck verifyReceiptsAgainstSelection(Snapshot snapshot,
                                                              List<String> receiptStableKeys,
                                                              Set<String> allowedSkippedKeys) {
        if (snapshot == null) throw new IllegalArgumentException("snapshot 不能为空");
        Set<String> allowedSkipped = new HashSet<>();
        if (allowedSkippedKeys != null) {
            for (String key : allowedSkippedKeys)
                if (key != null) allowedSkipped.add(key.trim());
        }
        LinkedHashSet<String> expected = new LinkedHashSet<>();
        for (String key : snapshot.selectionSummary())
            if (!allowedSkipped.contains(key)) expected.add(key);

        LinkedHashMap<String, Integer> counts = new LinkedHashMap<>();
        if (receiptStableKeys != null) {
            for (String raw : receiptStableKeys) {
                if (raw == null) continue;
                String key = raw.trim();
                if (key.isEmpty()) continue;
                Integer previous = counts.get(key);
                counts.put(key, previous == null ? 1 : previous + 1);
            }
        }

        List<String> missing = new ArrayList<>();
        for (String key : expected)
            if (!counts.containsKey(key)) missing.add(key);

        List<String> unexpected = new ArrayList<>();
        for (String key : counts.keySet())
            if (!expected.contains(key)) unexpected.add(key);

        List<String> duplicated = new ArrayList<>();
        for (java.util.Map.Entry<String, Integer> entry : counts.entrySet())
            if (entry.getValue() > 1) duplicated.add(entry.getKey());

        boolean ok = missing.isEmpty() && unexpected.isEmpty() && duplicated.isEmpty();
        return new ReceiptCheck(ok, missing, unexpected, duplicated);
    }

    /**
     * Token is SHA-256 hex 32-char prefix over ordered
     * stableKey+qualityId+videoCodec+audioIdOrMode. It is intentionally order
     * sensitive because episode order controls download order.
     */
    private static String computeSnapshotToken(List<ConfirmedItem> items) {
        StringBuilder canonical = new StringBuilder();
        for (ConfirmedItem item : items) {
            canonical.append(item.stableKey())
                    .append(item.qualityId())
                    .append(item.videoCodec())
                    .append(item.audioIdOrMode())
                    .append('\n');
        }
        return sha256Hex(canonical.toString()).substring(0, 32);
    }

    private static String sha256Hex(String text) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256")
                    .digest(text.getBytes(StandardCharsets.UTF_8));
            char[] out = new char[digest.length * 2];
            for (int i = 0; i < digest.length; i++) {
                int value = digest[i] & 255;
                out[i * 2] = HEX[value >>> 4];
                out[i * 2 + 1] = HEX[value & 15];
            }
            return new String(out);
        } catch (NoSuchAlgorithmException unavailable) {
            throw new AssertionError(unavailable);
        }
    }

    private static String normalizeAuthTag(String value) {
        if (value == null) return DEFAULT_AUTH_TAG;
        String trimmed = value.trim();
        return trimmed.isEmpty() ? DEFAULT_AUTH_TAG : trimmed;
    }

    private static String requireText(String value, String label) {
        if (value == null || value.trim().isEmpty())
            throw new IllegalArgumentException(label + " 不能为空");
        return value.trim();
    }

    private static List<String> immutableStrings(List<String> values, String label) {
        if (values == null) throw new IllegalArgumentException(label + " 不能为空");
        List<String> copy = new ArrayList<>();
        for (String value : values) {
            if (value == null) throw new IllegalArgumentException(label + " 不能包含空项");
            copy.add(value);
        }
        return Collections.unmodifiableList(copy);
    }
}
