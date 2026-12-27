package app.link.mobile;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Base64;
import java.util.Collections;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.TreeMap;

/**
 * Pure-JDK completed-track resume ledger for split/track downloads.
 *
 * <p>An entry is keyed by {@code <planGeneration>/<kind>} so changing the parsed
 * plan/quality invalidates all old-generation completed tracks. A track is skipped
 * only when generation, representation identity, local existence, expected length
 * and (when provided) recomputed SHA-256 all match. Metadata serializes as
 * line-oriented {@code key=base64url(payload)} text; malformed or stale-generation
 * lines are counted and dropped without throwing. Methods are synchronized for
 * multi-threaded download/save callers.</p>
 */
public final class TrackResumeLedger {
    private TrackResumeLedger() {}

    public enum Kind { VIDEO, AUDIO, PRIMARY_SINGLE }

    /** Immutable key {@code <planGeneration>/<kind>}. */
    public static final class TrackKey {
        public final String planGeneration;
        public final Kind kind;

        public TrackKey(String planGeneration, Kind kind) {
            this.planGeneration = requireGeneration(planGeneration);
            if (kind == null) throw new IllegalArgumentException("kind 必填");
            this.kind = kind;
        }

        public String key() {
            return planGeneration + "/" + kind.name();
        }

        public String planGeneration() {
            return planGeneration;
        }

        public Kind kind() {
            return kind;
        }

        public static TrackKey parse(String encoded) {
            if (encoded == null) throw new IllegalArgumentException("轨道键为空");
            int slash = encoded.lastIndexOf('/');
            if (slash <= 0 || slash == encoded.length() - 1) {
                throw new IllegalArgumentException("轨道键格式无效");
            }
            Kind kind;
            try {
                kind = Kind.valueOf(encoded.substring(slash + 1));
            } catch (IllegalArgumentException invalid) {
                throw new IllegalArgumentException("轨道类型无效");
            }
            return new TrackKey(encoded.substring(0, slash), kind);
        }

        @Override public String toString() {
            return key();
        }

        @Override public boolean equals(Object other) {
            if (this == other) return true;
            if (!(other instanceof TrackKey)) return false;
            TrackKey key = (TrackKey) other;
            return planGeneration.equals(key.planGeneration) && kind == key.kind;
        }

        @Override public int hashCode() {
            return 31 * planGeneration.hashCode() + kind.hashCode();
        }
    }

    /** Immutable completed track record (callers must only create after local verification). */
    public static final class Entry {
        public final Kind kind;
        public final long expectedBytes;
        public final String sha256Hex;
        public final String strongEtag;
        public final String representationTag;
        public final String tempPathHash;

        public Entry(Kind kind, long expectedBytes, String sha256Hex, String strongEtag,
                     String representationTag, String tempPathHash) {
            if (kind == null) throw new IllegalArgumentException("kind 必填");
            if (expectedBytes <= 0L) throw new IllegalArgumentException("expectedBytes 必须 > 0");
            if (representationTag == null || representationTag.trim().isEmpty()) {
                throw new IllegalArgumentException("representationTag 必填");
            }
            if (tempPathHash == null || tempPathHash.trim().isEmpty()) {
                throw new IllegalArgumentException("tempPathHash 必填");
            }
            String temp = tempPathHash.trim();
            if (temp.indexOf('?') >= 0 || temp.contains("://")) {
                throw new IllegalArgumentException("tempPathHash 不得包含完整 URL 查询参数");
            }
            this.kind = kind;
            this.expectedBytes = expectedBytes;
            this.sha256Hex = requireSha256(sha256Hex);
            this.strongEtag = normalize(strongEtag);
            this.representationTag = representationTag.trim();
            this.tempPathHash = temp;
        }

        public Kind kind() {
            return kind;
        }

        public long expectedBytes() {
            return expectedBytes;
        }

        public String sha256Hex() {
            return sha256Hex;
        }

        public String strongEtag() {
            return strongEtag;
        }

        public String representationTag() {
            return representationTag;
        }

        public String tempPathHash() {
            return tempPathHash;
        }
    }

    /** Probe supplied by the caller for the local staged track file. */
    public interface LocalFileProbe {
        boolean exists();

        long length();

        /** Null means SHA-256 was not recomputed; length + identity are still checked. */
        default String sha256Hex() {
            return null;
        }

        static LocalFileProbe of(final boolean present, final long bytes, final String sha256Hex) {
            return new LocalFileProbe() {
                @Override public boolean exists() {
                    return present;
                }

                @Override public long length() {
                    return bytes;
                }

                @Override public String sha256Hex() {
                    return sha256Hex;
                }
            };
        }
    }

    /** Skip/redownload decision with a short Chinese explanation. */
    public static final class Decision {
        public final boolean skip;
        public final String reason;

        public Decision(boolean skip, String reason) {
            this.skip = skip;
            this.reason = reason;
        }

        public boolean skip() {
            return skip;
        }

        public String reason() {
            return reason;
        }

        @Override public String toString() {
            return "Decision{skip=" + skip + ", reason=" + reason + "}";
        }
    }

    /** Summary of completed/missing tracks for the ledger's current plan generation. */
    public static final class Summary {
        public final int completedCount;
        public final List<Kind> completedKinds;
        public final List<Kind> missingKinds;
        public final int droppedStaleCount;

        Summary(int completedCount, List<Kind> completedKinds, List<Kind> missingKinds,
                int droppedStaleCount) {
            this.completedCount = completedCount;
            this.completedKinds = Collections.unmodifiableList(new ArrayList<>(completedKinds));
            this.missingKinds = Collections.unmodifiableList(new ArrayList<>(missingKinds));
            this.droppedStaleCount = droppedStaleCount;
        }

        public int completedCount() {
            return completedCount;
        }

        public List<Kind> completedKinds() {
            return completedKinds;
        }

        public List<Kind> missingKinds() {
            return missingKinds;
        }

        public int droppedStaleCount() {
            return droppedStaleCount;
        }
    }

    /**
     * Thread-safe ledger. Use {@code new Ledger(planGeneration)} or call
     * {@code setPlanGeneration(...)} before marking/reusing the current plan.
     */
    public static final class Ledger {
        private final TreeMap<String, Entry> records = new TreeMap<>();
        private String planGeneration;
        private int droppedStaleCount;

        /** Creates a standalone ledger with generation "default"; prefer the generation constructor. */
        public Ledger() {
            this("default");
        }

        public Ledger(String planGeneration) {
            this.planGeneration = requireGeneration(planGeneration);
        }

        public synchronized String planGeneration() {
            return planGeneration;
        }

        /** Switching generation invalidates old-generation entries for skip reuse. */
        public synchronized void setPlanGeneration(String planGeneration) {
            this.planGeneration = requireGeneration(planGeneration);
        }

        public synchronized void switchPlanGeneration(String planGeneration) {
            setPlanGeneration(planGeneration);
        }

        public synchronized int droppedStaleCount() {
            return droppedStaleCount;
        }

        public synchronized void markComplete(Kind kind, Entry entry) {
            markComplete(kind, entry, entry == null ? -1L : entry.expectedBytes);
        }

        /** Validates caller's verified byte count against entry.expectedBytes before recording. */
        public synchronized void markComplete(Kind kind, Entry entry, long actualVerifiedBytes) {
            if (kind == null || entry == null) throw new IllegalArgumentException("kind/entry 必填");
            if (entry.kind != kind) throw new IllegalArgumentException("entry.kind 与 kind 不一致");
            if (entry.expectedBytes <= 0L) throw new IllegalArgumentException("expectedBytes 必须 > 0");
            requireSha256(entry.sha256Hex);
            if (actualVerifiedBytes != entry.expectedBytes) {
                throw new IllegalArgumentException("实际校验字节数与预期不一致");
            }
            String key = new TrackKey(planGeneration, kind).key();
            Entry existing = records.get(key);
            if (existing != null) {
                if (existing.sha256Hex.equals(entry.sha256Hex)) return;
                throw new IllegalStateException("同一计划代次下该轨道已有不同 SHA-256 记录，请先切换 planGeneration");
            }
            records.put(key, entry);
        }

        /** Returns whether the given kind has a completed record in the current generation. */
        public synchronized boolean hasCompleted(Kind kind) {
            return kind != null && records.containsKey(new TrackKey(planGeneration, kind).key());
        }

        /** Immutable entry for the current generation, or null. */
        public synchronized Entry completedEntry(Kind kind) {
            if (kind == null) return null;
            return records.get(new TrackKey(planGeneration, kind).key());
        }

        public synchronized Decision shouldSkipDownload(Kind kind, String currentPlanGeneration,
                                                        String currentRepresentationTag,
                                                        LocalFileProbe probe) {
            if (kind == null) return new Decision(false, "轨道类型无效，需要重新下载");
            String currentGen;
            try {
                currentGen = requireGeneration(currentPlanGeneration);
            } catch (IllegalArgumentException invalid) {
                return new Decision(false, "下载计划代次无效，不能复用旧轨道记录");
            }
            String currentTag = normalize(currentRepresentationTag);
            if (currentTag == null) {
                return new Decision(false, "内容身份标识缺失，不能复用旧轨道记录，需要重新下载");
            }
            if (!planGeneration.equals(currentGen)) {
                return new Decision(false, "下载计划代次已变化，旧轨道记录已作废，需要重新下载");
            }
            Entry record = records.get(new TrackKey(currentGen, kind).key());
            if (record == null) {
                return new Decision(false, "账本中没有该轨道的完成记录，需要重新下载");
            }
            if (!record.representationTag.equals(currentTag)) {
                return new Decision(false, "内容身份标识不一致，旧轨道记录不复用，需要重新下载");
            }
            if (probe == null || !probe.exists()) {
                return new Decision(false, "本地暂存文件不存在，需要重新下载");
            }
            if (probe.length() != record.expectedBytes) {
                return new Decision(false, "本地暂存文件大小不符，需要重新下载");
            }
            String actualSha = probe.sha256Hex();
            if (actualSha != null) {
                String normalizedSha;
                try {
                    normalizedSha = requireSha256(actualSha);
                } catch (IllegalArgumentException invalid) {
                    return new Decision(false, "本地文件 SHA-256 校验值无效，需要重新下载");
                }
                if (!record.sha256Hex.equals(normalizedSha)) {
                    return new Decision(false, "本地文件 SHA-256 与账本不一致，需要重新下载");
                }
                return new Decision(true, "已完成轨道（大小与内容身份一致），跳过重复下载");
            }
            return new Decision(true,
                    "已完成轨道（大小与内容身份一致），跳过重复下载（未重算 SHA-256，仅按长度与身份核验）");
        }

        /** Serializes all generation records as sorted key=base64url(payload) lines. */
        public synchronized String toText() {
            StringBuilder out = new StringBuilder();
            for (Map.Entry<String, Entry> e : records.entrySet()) {
                Entry entry = e.getValue();
                String payload = "v1\t"
                        + encode(entry.kind.name()) + "\t"
                        + entry.expectedBytes + "\t"
                        + encode(entry.sha256Hex) + "\t"
                        + encode(entry.strongEtag == null ? "" : entry.strongEtag) + "\t"
                        + encode(entry.representationTag) + "\t"
                        + encode(entry.tempPathHash);
                out.append(e.getKey()).append('=').append(encode(payload)).append('\n');
            }
            return out.toString();
        }

        /**
         * Parses text for expectedPlanGeneration. Old-generation, malformed, invalid
         * key/kind/payload or non-hex SHA lines are dropped and counted; no runtime
         * exception escapes for corrupt text.
         */
        public static Ledger fromText(String text, String expectedPlanGeneration) {
            String expected = requireGeneration(expectedPlanGeneration);
            Ledger ledger = new Ledger(expected);
            if (text == null || text.isEmpty()) return ledger;
            String[] lines = text.split("\n", -1);
            for (String raw : lines) {
                String line = raw != null && raw.endsWith("\r")
                        ? raw.substring(0, raw.length() - 1) : raw;
                if (line == null || line.trim().isEmpty()) continue;
                try {
                    if (line.length() > 65536) {
                        ledger.droppedStaleCount++;
                        continue;
                    }
                    int eq = line.indexOf('=');
                    if (eq <= 0 || eq == line.length() - 1) {
                        ledger.droppedStaleCount++;
                        continue;
                    }
                    String key = line.substring(0, eq);
                    String encoded = line.substring(eq + 1);
                    int slash = key.lastIndexOf('/');
                    if (slash <= 0 || slash == key.length() - 1) {
                        ledger.droppedStaleCount++;
                        continue;
                    }
                    String generation = key.substring(0, slash);
                    Kind keyKind;
                    try {
                        keyKind = Kind.valueOf(key.substring(slash + 1));
                    } catch (IllegalArgumentException invalid) {
                        ledger.droppedStaleCount++;
                        continue;
                    }
                    if (!generation.equals(expected)) {
                        ledger.droppedStaleCount++;
                        continue;
                    }
                    String payload = decode(encoded);
                    String[] fields = payload.split("\t", -1);
                    if (fields.length != 7 || !"v1".equals(fields[0])) {
                        ledger.droppedStaleCount++;
                        continue;
                    }
                    Kind payloadKind = Kind.valueOf(decode(fields[1]));
                    if (payloadKind != keyKind) {
                        ledger.droppedStaleCount++;
                        continue;
                    }
                    long expectedBytes = Long.parseLong(fields[2]);
                    Entry entry = new Entry(payloadKind, expectedBytes, decode(fields[3]),
                            decode(fields[4]), decode(fields[5]), decode(fields[6]));
                    ledger.records.put(key, entry);
                } catch (RuntimeException malformed) {
                    ledger.droppedStaleCount++;
                }
            }
            return ledger;
        }

        public synchronized Summary summary() {
            return summary(Kind.values());
        }

        public synchronized Summary summary(Kind... requiredKinds) {
            LinkedHashSet<Kind> universe = new LinkedHashSet<>();
            if (requiredKinds != null) {
                for (Kind kind : requiredKinds) if (kind != null) universe.add(kind);
            }
            List<Kind> completed = new ArrayList<>();
            List<Kind> missing = new ArrayList<>();
            for (Kind kind : universe) {
                if (records.containsKey(new TrackKey(planGeneration, kind).key())) {
                    completed.add(kind);
                } else {
                    missing.add(kind);
                }
            }
            return new Summary(completed.size(), completed, missing, droppedStaleCount);
        }
    }

    private static String requireGeneration(String value) {
        if (value == null) throw new IllegalArgumentException("planGeneration 必填");
        String generation = value.trim();
        if (generation.isEmpty()) throw new IllegalArgumentException("planGeneration 必填");
        for (int i = 0; i < generation.length(); i++) {
            char c = generation.charAt(i);
            if (c == '=' || c == '\t' || c == '\r' || c == '\n' || c < 0x20 || c == 0x7f) {
                throw new IllegalArgumentException("planGeneration 含非法字符");
            }
        }
        return generation;
    }

    private static String requireSha256(String value) {
        if (value == null) throw new IllegalArgumentException("sha256Hex 必填");
        String sha = value.trim().toLowerCase(Locale.ROOT);
        if (sha.length() != 64) throw new IllegalArgumentException("sha256Hex 必须为 64 位十六进制字符串");
        for (int i = 0; i < sha.length(); i++) {
            char c = sha.charAt(i);
            if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) {
                throw new IllegalArgumentException("sha256Hex 必须为 64 位十六进制字符串");
            }
        }
        return sha;
    }

    private static String normalize(String value) {
        if (value == null) return null;
        String trimmed = value.trim();
        return trimmed.isEmpty() ? null : trimmed;
    }

    private static String encode(String value) {
        return Base64.getUrlEncoder().withoutPadding()
                .encodeToString(value.getBytes(StandardCharsets.UTF_8));
    }

    private static String decode(String encoded) {
        if (encoded == null) throw new IllegalArgumentException("字段为空");
        return new String(Base64.getUrlDecoder().decode(encoded), StandardCharsets.UTF_8);
    }
}
