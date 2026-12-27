package app.link.mobile;

import app.link.mobile.LibraryReceiptLedger.Candidate;
import app.link.mobile.LibraryReceiptLedger.Reason;
import app.link.mobile.LibraryReceiptLedger.Relocation;
import app.link.mobile.LibraryReceiptLedger.SelectionSummary;
import app.link.mobile.LibraryReceiptLedger.Status;

import java.nio.charset.StandardCharsets;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.zip.CRC32;

public final class LibraryReceiptChecks {
    private static int passed;
    private static final String A = "one_1", B = "two-2";
    private static final String KEY = "key-私密|🗂";
    private static final String URI = "private-uri:/标记?x=+&y=%20";
    private static final String NAME = "private-file #春+🍀.mp4";

    private static void check(boolean condition, String description) {
        if (!condition) throw new AssertionError(description);
        passed++;
    }

    private static void rejects(Runnable action) {
        try {
            action.run();
        } catch (IllegalArgumentException expected) {
            check(true, "invalid input rejected");
            return;
        }
        throw new AssertionError("invalid input accepted");
    }

    private static void immutable(Runnable action) {
        try {
            action.run();
        } catch (UnsupportedOperationException expected) {
            check(true, "immutable");
            return;
        }
        throw new AssertionError("mutable result");
    }

    private static void validation() {
        var ledger = new LibraryReceiptLedger();
        for (String id : new String[]{null, "", " ", "../a", "a:b", "a".repeat(33)}) {
            rejects(() -> ledger.importReceipt(id, KEY, Status.DOWNLOADED, URI, NAME, 1));
        }
        for (String bad : new String[]{null, "", " ", "x\ny", "x\ry", "x\ty", "x\0", "\ud800"}) {
            rejects(() -> ledger.importReceipt(A, bad, Status.DOWNLOADED, URI, NAME, 1));
            rejects(() -> ledger.importReceipt(A, KEY, Status.DOWNLOADED, bad, NAME, 1));
            rejects(() -> ledger.importReceipt(A, KEY, Status.DOWNLOADED, URI, bad, 1));
        }
        rejects(() -> ledger.importReceipt(A, "x".repeat(129), Status.DOWNLOADED, URI, NAME, 1));
        rejects(() -> ledger.importReceipt(A, KEY, null, URI, NAME, 1));
        rejects(() -> ledger.importReceipt(A, KEY, Status.DOWNLOADED, URI, NAME, -1));
        rejects(() -> ledger.toggle(A, KEY, true));
        rejects(() -> ledger.markUriInvalid(A, KEY));
        rejects(() -> ledger.removeRecord(A, KEY));
        check(ledger.totalIn(A) == 0 && ledger.bucketIds().isEmpty(), "no phantom buckets");
        check(ledger.storedFilesSnapshot().isEmpty(), "no phantom files");
        check(LibraryReceiptLedger.restore(ledger.snapshot()).bucketIds().isEmpty(), "empty restart");
    }

    private static void roundTrip() {
        var ledger = new LibraryReceiptLedger();
        check(Status.values().length == 6, "six states");
        for (Status status : Status.values()) {
            String key = KEY + status.ordinal();
            check(ledger.counts(A).get(status) == 0, "zero initialized");
            ledger.importReceipt(A, key, status, URI + status.ordinal(), NAME, status.ordinal());
            ledger.importReceipt(B, key, Status.MISSING, URI, NAME, Long.MAX_VALUE);
            ledger.toggle(A, key, status.ordinal() % 2 == 0);
            ledger.toggle(B, key, status.ordinal() % 2 != 0);
            ledger.markUriInvalid(A, key);
            check(ledger.totalIn(A) == status.ordinal() + 1, "first import increments");
            check(ledger.counts(A).get(status) == 1, "distinct status");
            check(ledger.counts(B).get(Status.MISSING) == ledger.totalIn(B), "isolated status");
        }
        check(ledger.storedFilesSnapshot().equals(Set.of(URI + 0, URI + 2, URI + 3, URI + 4)), "file states");
        check(ledger.bucketIds().equals(List.of(A, B)), "bucket order");
        String before = ledger.snapshot();
        var restored = LibraryReceiptLedger.restore(before);
        check(restored.snapshot().equals(before), "deterministic restart");
        for (String id : List.of(A, B)) {
            check(restored.totalIn(id) == 6, "total restart");
            check(restored.counts(id).equals(ledger.counts(id)), "counts restart");
            check(restored.selectedKeys(id).equals(ledger.selectedKeys(id)), "selection restart");
            for (Status status : Status.values()) {
                String key = KEY + status.ordinal();
                check(restored.statusOf(id, key) == ledger.statusOf(id, key), "status restart");
                check(restored.fileOf(id, key).equals(ledger.fileOf(id, key)), "metadata restart");
                check(restored.isUriAccessible(id, key) == id.equals(B), "access restart");
                check(restored.selectedKeys(id).contains(key) == (status.ordinal() % 2 == (id.equals(A) ? 0 : 1)),
                        "selection isolated");
            }
        }
        check(restored.filter(A, Set.of(Status.DOWNLOADED), "春").equals(List.of(KEY + 0)), "name search");
        check(restored.filter(A, Set.of(), "KEY-").size() == 6, "case insensitive key");
        check(restored.filter(A, Set.of(Status.MISSING), "春").equals(List.of(KEY + 1)), "intersection");
        check(restored.selectionSummary(A, Set.of(Status.MISSING)).equals(new SelectionSummary(3, 0, 3)), "hidden");
        check(restored.selectionSummary(A, Set.of(Status.CORRUPT)).equals(new SelectionSummary(3, 1, 2)), "partial");
        check(restored.selectionSummary(A, Set.of(), "absent").hiddenSelected() == 3, "query hidden");
        check(restored.selectionSummary(A, Set.of()).equals(new SelectionSummary(3, 3, 0)), "clear filters");
        check(restored.snapshot().equals(before), "read only filter");
        immutable(() -> restored.counts(A).clear());
        immutable(() -> restored.filter(A, Set.of(), "").clear());
        immutable(() -> restored.selectedKeys(A).clear());
        immutable(() -> restored.storedFilesSnapshot().clear());
        for (int i = 0; i < 2; i++) {
            restored.importReceipt(A, KEY + 0, Status.MISSING, "updated", "new", 72);
            check(restored.totalIn(A) == 6, "idempotent");
            check(restored.counts(A).get(Status.DOWNLOADED) == 0, "old state gone");
            check(restored.counts(A).get(Status.MISSING) == 2, "replacement counted");
            check(restored.fileOf(A, KEY + 0).equals(new Candidate("updated", "new", 72)), "latest fields");
            check(restored.selectedKeys(A).contains(KEY + 0), "update keeps selection");
            check(restored.filter(A, Set.of(), "").get(0).equals(KEY + 0), "update keeps order");
        }
        restored.toggle(A, KEY + 0, false);
        check(restored.selectedKeys(A).size() == 2, "deselect");
        restored.removeBucket(A);
        check(restored.bucketIds().equals(List.of(B)), "remove one bucket");
        check(restored.selectedKeys(A).isEmpty(), "bucket selection removed");
        check(restored.selectedKeys(B).equals(ledger.selectedKeys(B)), "other selection untouched");
        check(restored.counts(B).equals(ledger.counts(B)), "other counts untouched");
        check(restored.storedFilesSnapshot().equals(ledger.storedFilesSnapshot()), "all files retained");
    }

    private static String signed(String body) {
        CRC32 crc = new CRC32();
        crc.update(body.getBytes(StandardCharsets.UTF_8));
        return body + String.format(Locale.ROOT, "%08x", crc.getValue());
    }

    private static void corruption() {
        var ledger = new LibraryReceiptLedger();
        ledger.importReceipt(A, "x", Status.DOWNLOADED, URI, NAME, 123);
        String snapshot = ledger.snapshot();
        String body = snapshot.substring(0, snapshot.lastIndexOf('\n') + 1);
        check(signed(body).equals(snapshot), "fixture checksum");
        rejects(() -> LibraryReceiptLedger.restore(null));
        rejects(() -> LibraryReceiptLedger.restore(""));
        rejects(() -> LibraryReceiptLedger.restore(snapshot.replace("\t123\t", "\t124\t")));
        rejects(() -> LibraryReceiptLedger.restore(snapshot.substring(1)));
        rejects(() -> LibraryReceiptLedger.restore(snapshot.replace("DOWNLOADED", "UPGRADABLE")));
        rejects(() -> LibraryReceiptLedger.restore(snapshot.replace(body.substring(body.indexOf("R\t")), "")));
        String row = body.substring(body.indexOf("R\t"));
        for (String malformed : List.of(body.replace("v1", "v2"), body.replace("DOWNLOADED", "BAD"),
                body.replace("\t123\t", "\t-1\t"), body.replace("\t123\t", "\t9223372036854775808\t"),
                body.replace("\teA==\t", "\t\t"), body.replace("\teA==\t", "\t!\t"),
                body.replace("\teA==\t", "\t/w==\t"), body.replace("\t123\t", "\t"),
                body.replace("\ttrue\t", "\tmaybe\t"), body + row, body + "\n",
                body.substring(0, body.indexOf("F\t")) + row, body.replace("false\tfalse", "true\ttrue"))) {
            check(!malformed.equals(body), "mutation exercised");
            rejects(() -> LibraryReceiptLedger.restore(signed(malformed)));
        }
    }

    private static void relocationAndRemoval() {
        var ledger = new LibraryReceiptLedger();
        ledger.importReceipt(A, KEY, Status.CORRUPT, URI, NAME, 20);
        ledger.importReceipt(B, KEY, Status.DOWNLOADED, URI, NAME, 20);
        ledger.toggle(A, KEY, true);
        var counts = ledger.counts(A);
        var first = new Candidate("new1", NAME, 20);
        var second = new Candidate("new2", NAME, 20);
        var wrongName = new Candidate("different", NAME.toUpperCase(Locale.ROOT), 20);
        var wrongSize = new Candidate("other", NAME, 21);
        check(ledger.relocateInvalid(A, KEY, List.of(first)).reason() == Reason.ALREADY_ACCESSIBLE, "valid guard");
        ledger.markUriInvalid(A, KEY);
        check(!ledger.isUriAccessible(A, KEY) && ledger.isUriAccessible(B, KEY), "isolated invalidation");
        check(ledger.counts(A).equals(counts), "invalidation keeps counts");
        String invalid = ledger.snapshot();
        check(ledger.relocateInvalid(A, KEY, List.of(wrongName, wrongSize))
                .equals(new Relocation(Reason.NO_MATCH, 0)), "exact match required");
        check(ledger.snapshot().equals(invalid), "failed unchanged");
        check(ledger.relocateInvalid(A, KEY, List.of(first, wrongName, second))
                .equals(new Relocation(Reason.AMBIGUOUS, 2)), "ambiguous count");
        check(ledger.snapshot().equals(invalid), "no blind pick");
        check(ledger.relocateInvalid(A, KEY, List.of(wrongSize, second))
                .equals(new Relocation(Reason.RELOCATED, 1)), "unique success");
        check(ledger.isUriAccessible(A, KEY) && ledger.fileOf(A, KEY).equals(second), "new locator");
        check(ledger.counts(A).equals(counts) && ledger.statusOf(A, KEY) == Status.CORRUPT, "state preserved");
        check(ledger.selectedKeys(A).equals(Set.of(KEY)), "selection preserved");
        check(ledger.fileOf(B, KEY).uriTag().equals(URI), "other locator unchanged");
        ledger.importReceipt(A, "shared", Status.DOWNLOADED, URI, NAME, 20);
        ledger.importReceipt(A, "solo", Status.DOWNLOADED, "only", NAME, 40);
        var files = ledger.storedFilesSnapshot();
        check(files.equals(Set.of(URI, "new2", "only")), "registered files");
        for (String key : List.of("shared", "solo", KEY)) {
            ledger.toggle(A, key, true);
            ledger.removeRecord(A, key);
            check(!ledger.selectedKeys(A).contains(key), "removed selection");
            check(ledger.storedFilesSnapshot().equals(files), "no file deleted");
        }
        check(ledger.totalIn(A) == 0 && ledger.totalIn(B) == 1, "other reference survives");
        var restart = LibraryReceiptLedger.restore(ledger.snapshot());
        check(restart.storedFilesSnapshot().equals(files), "orphan files restart");
        restart.removeBucket(B);
        check(LibraryReceiptLedger.restore(restart.snapshot()).storedFilesSnapshot().equals(files), "no records left");
    }

    private static void automation() {
        var ledger = new LibraryReceiptLedger();
        ledger.importReceipt(A, KEY, Status.DOWNLOADED, URI, NAME, 100);
        for (String output : List.of(ledger.auditSummary(), ledger.toString(), ledger.fileOf(A, KEY).toString())) {
            for (String marker : List.of(KEY, URI, NAME, A)) check(!output.contains(marker), "redaction");
        }
        var candidates = new LinkedHashSet<>(Set.of(KEY));
        String initial = ledger.snapshot();
        check(!ledger.automationEnabled() && !ledger.emergencyStopped(), "default flags");
        check(!ledger.canAutoEnqueue() && ledger.autoEnqueuePreview(candidates).isEmpty(), "default blocked");
        check(ledger.snapshot().equals(initial), "blocked preview read only");
        ledger.setAutomationEnabled(true);
        check(ledger.canAutoEnqueue(), "opt in");
        String enabled = ledger.snapshot();
        Set<String> preview = ledger.autoEnqueuePreview(candidates);
        check(preview.equals(candidates), "preview candidates");
        immutable(preview::clear);
        candidates.add("next");
        check(preview.size() == 1 && ledger.snapshot().equals(enabled), "detached preview");
        ledger.setAutomationEnabled(false);
        check(!ledger.canAutoEnqueue() && ledger.autoEnqueuePreview(candidates).isEmpty(), "disabled again");
        ledger.setAutomationEnabled(true);
        ledger.emergencyStop();
        ledger.setAutomationEnabled(true);
        check(ledger.emergencyStopped() && !ledger.automationEnabled(), "latched");
        check(!ledger.canAutoEnqueue() && ledger.autoEnqueuePreview(candidates).isEmpty(), "stop blocks");
        var restart = LibraryReceiptLedger.restore(ledger.snapshot());
        restart.setAutomationEnabled(true);
        check(restart.emergencyStopped() && !restart.canAutoEnqueue(), "stop persists");
        restart.resetEmergencyStop();
        check(!restart.emergencyStopped() && !restart.canAutoEnqueue(), "reset needs opt in");
        restart.setAutomationEnabled(true);
        check(restart.canAutoEnqueue() && restart.snapshot().equals(enabled), "explicit opt in again");
    }

    public static void main(String[] args) {
        validation();
        roundTrip();
        corruption();
        relocationAndRemoval();
        automation();
        System.out.println("PASS " + passed + " LibraryReceiptChecks");
    }
}
