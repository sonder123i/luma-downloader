package app.link.mobile;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Base64;
import java.util.Collections;
import java.util.EnumMap;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;
import java.util.zip.CRC32;

/** Single-owner offline ledger. Snapshots contain private data and must never be logged. */
public final class LibraryReceiptLedger {
    public enum Status {
        DOWNLOADED, MISSING, CORRUPT, UPGRADABLE, ATTACHMENT_MISSING, QUARANTINE;

        private boolean hasFile() {
            return this != MISSING && this != QUARANTINE;
        }
    }

    public record SelectionSummary(int totalSelected, int visibleSelected, int hiddenSelected) {}
    public enum Reason { ALREADY_ACCESSIBLE, NO_MATCH, AMBIGUOUS, RELOCATED }
    public record Relocation(Reason reason, int matchCount) {}
    public record Candidate(String uriTag, String fileName, long sizeBytes) {
        public Candidate {
            requireText(uriTag);
            requireText(fileName);
            require(sizeBytes >= 0);
        }

        @Override public String toString() { return "Candidate[redacted]"; }
    }

    private static final class Entry {
        final Status status;
        Candidate file;
        boolean accessible = true;

        Entry(Status status, Candidate file) {
            this.status = status;
            this.file = file;
        }
    }

    private static final class Bucket {
        final Map<String, Entry> entries = new LinkedHashMap<>();
        final Set<String> selected = new LinkedHashSet<>();
    }

    private static final Pattern BUCKET_ID = Pattern.compile("[A-Za-z0-9_-]{1,32}");
    private final Map<String, Bucket> buckets = new LinkedHashMap<>();
    private final Set<String> storedFiles = new LinkedHashSet<>();
    private boolean automationEnabled;
    private boolean emergencyStopped;

    private static void require(boolean valid) {
        if (!valid) throw new IllegalArgumentException("Invalid ledger data");
    }

    private static void requireText(String text) {
        require(text != null && !text.isBlank() && text.codePoints().noneMatch(c ->
                Character.isISOControl(c) || (c >= 0xd800 && c <= 0xdfff)));
    }

    private static void validateKey(String key) {
        requireText(key);
        require(key.length() <= 128);
    }

    private static void validateBucket(String id) {
        require(id != null && BUCKET_ID.matcher(id).matches());
    }

    private Bucket bucket(String id) {
        validateBucket(id);
        return buckets.getOrDefault(id, EMPTY);
    }

    private static final Bucket EMPTY = new Bucket(); // read-only fallback for absent buckets

    private Entry entry(String id, String key) {
        Entry result = bucket(id).entries.get(key);
        require(result != null);
        return result;
    }

    public void importReceipt(String bucketId, String itemKey, Status status, String uriTag,
                              String fileName, long sizeBytes) {
        validateBucket(bucketId);
        validateKey(itemKey);
        require(status != null);
        Candidate file = new Candidate(uriTag, fileName, sizeBytes);
        Bucket bucket = buckets.computeIfAbsent(bucketId, ignored -> new Bucket());
        bucket.entries.put(itemKey, new Entry(status, file));
        if (status.hasFile()) storedFiles.add(uriTag);
    }

    public List<String> bucketIds() { return List.copyOf(buckets.keySet()); }
    public int totalIn(String bucketId) { return bucket(bucketId).entries.size(); }
    public Status statusOf(String id, String key) { return entry(id, key).status; }
    public Candidate fileOf(String id, String key) { return entry(id, key).file; }
    public Set<String> selectedKeys(String id) { return Set.copyOf(bucket(id).selected); }
    public Set<String> storedFilesSnapshot() { return Set.copyOf(storedFiles); }

    public Map<Status, Integer> counts(String bucketId) {
        EnumMap<Status, Integer> counts = new EnumMap<>(Status.class);
        for (Status status : Status.values()) counts.put(status, 0);
        for (Entry entry : bucket(bucketId).entries.values()) counts.merge(entry.status, 1, Integer::sum);
        return Collections.unmodifiableMap(counts);
    }

    public void toggle(String bucketId, String itemKey, boolean selected) {
        entry(bucketId, itemKey);
        Set<String> keys = buckets.get(bucketId).selected;
        if (selected) keys.add(itemKey);
        else keys.remove(itemKey);
    }

    /** Empty status set means all. Search keys and names in receipt insertion order. */
    public List<String> filter(String bucketId, Set<Status> onlyStatuses, String querySubstring) {
        String query = querySubstring == null ? "" : querySubstring.toLowerCase(Locale.ROOT);
        List<String> matches = new ArrayList<>();
        bucket(bucketId).entries.forEach((key, value) -> {
            if (onlyStatuses != null && !onlyStatuses.isEmpty() && !onlyStatuses.contains(value.status)) return;
            if (query.isEmpty() || key.toLowerCase(Locale.ROOT).contains(query)
                    || value.file.fileName().toLowerCase(Locale.ROOT).contains(query)) matches.add(key);
        });
        return List.copyOf(matches);
    }

    public SelectionSummary selectionSummary(String id, Set<Status> statuses) {
        return selectionSummary(id, statuses, "");
    }

    public SelectionSummary selectionSummary(String id, Set<Status> statuses, String query) {
        Set<String> selected = bucket(id).selected;
        int visible = 0;
        for (String key : filter(id, statuses, query)) if (selected.contains(key)) visible++;
        return new SelectionSummary(selected.size(), visible, selected.size() - visible);
    }

    public void markUriInvalid(String id, String key) { entry(id, key).accessible = false; }
    public boolean isUriAccessible(String id, String key) { return entry(id, key).accessible; }

    public Relocation relocateInvalid(String id, String key, List<Candidate> candidates) {
        Entry entry = entry(id, key);
        if (entry.accessible) return new Relocation(Reason.ALREADY_ACCESSIBLE, 0);
        require(candidates != null);
        int count = 0;
        Candidate match = null;
        for (Candidate candidate : candidates) {
            require(candidate != null);
            if (candidate.fileName().equals(entry.file.fileName())
                    && candidate.sizeBytes() == entry.file.sizeBytes()) {
                count++;
                match = candidate;
            }
        }
        if (count == 0) return new Relocation(Reason.NO_MATCH, 0);
        if (count > 1) return new Relocation(Reason.AMBIGUOUS, count);
        entry.file = match;
        entry.accessible = true;
        if (entry.status.hasFile()) storedFiles.add(match.uriTag());
        return new Relocation(Reason.RELOCATED, 1);
    }

    public void removeRecord(String id, String key) {
        toggle(id, key, false);
        Bucket bucket = buckets.get(id);
        bucket.entries.remove(key);
        if (bucket.entries.isEmpty()) buckets.remove(id);
    }

    public void removeBucket(String id) {
        validateBucket(id);
        buckets.remove(id);
    }

    public boolean automationEnabled() { return automationEnabled; }
    public boolean emergencyStopped() { return emergencyStopped; }
    public boolean canAutoEnqueue() { return automationEnabled && !emergencyStopped; }
    public void setAutomationEnabled(boolean enabled) { automationEnabled = enabled && !emergencyStopped; }
    public void emergencyStop() {
        emergencyStopped = true;
        automationEnabled = false;
    }
    public void resetEmergencyStop() { emergencyStopped = false; }

    /** Gate only. SubscriptionTriggerRules owns trigger decisions and execution commits. */
    public Set<String> autoEnqueuePreview(Set<String> candidateKeys) {
        if (!canAutoEnqueue()) return Set.of();
        require(candidateKeys != null);
        candidateKeys.forEach(LibraryReceiptLedger::validateKey);
        return Set.copyOf(candidateKeys);
    }

    public String auditSummary() {
        long total = buckets.values().stream().mapToLong(b -> b.entries.size()).sum();
        return "LibraryReceiptLedger[buckets=" + buckets.size() + ", receipts=" + total + "]";
    }

    @Override public String toString() { return auditSummary(); }

    private static String encode(String value) {
        return Base64.getEncoder().encodeToString(value.getBytes(StandardCharsets.UTF_8));
    }

    private static String decode(String value) {
        return new String(Base64.getDecoder().decode(value), StandardCharsets.UTF_8);
    }

    private static String checksum(String body) {
        CRC32 crc = new CRC32();
        crc.update(body.getBytes(StandardCharsets.UTF_8));
        return String.format(Locale.ROOT, "%08x", crc.getValue());
    }

    /** File rows are independent of receipts so orphaned and shared files survive restart. */
    public String snapshot() {
        StringBuilder body = new StringBuilder("v1\t").append(automationEnabled)
                .append('\t').append(emergencyStopped).append('\n');
        for (String file : storedFiles) body.append("F\t").append(encode(file)).append('\n');
        buckets.forEach((id, bucket) -> bucket.entries.forEach((key, entry) -> {
            Candidate file = entry.file;
            body.append("R\t").append(id).append('\t').append(encode(key)).append('\t')
                    .append(entry.status.name()).append('\t').append(encode(file.uriTag()))
                    .append('\t').append(encode(file.fileName())).append('\t').append(file.sizeBytes())
                    .append('\t').append(entry.accessible).append('\t').append(bucket.selected.contains(key))
                    .append('\n');
        }));
        String payload = body.toString();
        return payload + checksum(payload);
    }

    public static LibraryReceiptLedger restore(String snapshot) {
        require(snapshot != null);
        int end = snapshot.lastIndexOf('\n');
        require(end > 0 && snapshot.length() - end == 9);
        String body = snapshot.substring(0, end + 1);
        require(checksum(body).equals(snapshot.substring(end + 1)));
        try {
            String[] rows = body.split("\n", -1);
            String[] header = rows[0].split("\t", -1);
            require(header.length == 3 && header[0].equals("v1"));
            LibraryReceiptLedger ledger = new LibraryReceiptLedger();
            ledger.setAutomationEnabled(Boolean.parseBoolean(header[1]));
            if (Boolean.parseBoolean(header[2])) ledger.emergencyStop();
            for (int i = 1; i < rows.length - 1; i++) {
                String[] fields = rows[i].split("\t", -1);
                if (fields[0].equals("F")) {
                    require(fields.length == 2);
                    String file = decode(fields[1]);
                    requireText(file);
                    ledger.storedFiles.add(file);
                } else {
                    require(fields.length == 9 && fields[0].equals("R"));
                    String id = fields[1], key = decode(fields[2]);
                    ledger.importReceipt(id, key, Status.valueOf(fields[3]), decode(fields[4]),
                            decode(fields[5]), Long.parseLong(fields[6]));
                    if (!Boolean.parseBoolean(fields[7])) ledger.markUriInvalid(id, key);
                    if (Boolean.parseBoolean(fields[8])) ledger.toggle(id, key, true);
                }
            }
            // Reject duplicate rows, malformed UTF-8, noncanonical flags and missing file rows.
            require(ledger.snapshot().equals(snapshot));
            return ledger;
        } catch (IllegalArgumentException invalid) {
            // Do not propagate parser messages containing private fields.
            throw new IllegalArgumentException("Invalid ledger snapshot");
        }
    }
}
