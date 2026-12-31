package app.link.mobile;

import java.io.*;
import java.nio.file.*;
import java.util.*;

/**
 * Real-adapter offline tests for MediaPublication, GeneralStore, and ComicStore (A04).
 * Instantiates all three production Store adapters directly and exercises the
 * Publication state machine across crash-after-index, user move/delete,
 * temporary provider unavailability, foreign ownership, and idempotency.
 */
public final class PublicationAdapterChecks {
    private static final byte[] PAYLOAD = "luma-published-payload-v1".getBytes(java.nio.charset.StandardCharsets.UTF_8);
    private static int passed;

    private static void check(boolean ok, String label) {
        if (!ok) throw new AssertionError("FAILED: " + label);
        passed++;
    }

    static final class SimMediaStore implements PublicationStoreSupport.Backend {
        static final class Entry {
            String uri;
            String owner;
            String dir;
            String displayName;
            boolean pending;
            ByteArrayOutputStream data = new ByteArrayOutputStream();
        }

        final String expectedOwner;
        final String expectedDir;
        final Map<String, Entry> rows = new LinkedHashMap<>();
        final Map<String, String> prefs = new LinkedHashMap<>();
        int nextId = 100;
        int insertCount = 0;
        int publishCount = 0;
        boolean providerUnavailable = false;
        boolean failIndexCommit = false;
        boolean foreignOwnerOnInspect = false;

        SimMediaStore(String expectedOwner, String expectedDir) {
            this.expectedOwner = expectedOwner;
            this.expectedDir = expectedDir;
        }

        @Override public boolean markerExists(Publication p) throws IOException {
            if (providerUnavailable) throw new IOException("provider unavailable");
            for (Entry e : rows.values()) {
                if (e.pending && expectedDir.equals(e.dir) && e.displayName.startsWith("link-" + p.token)) {
                    return true;
                }
            }
            return false;
        }

        @Override public void discardMarkers(Publication p) throws IOException {
            if (providerUnavailable) throw new IOException("provider unavailable");
            rows.values().removeIf(e -> e.pending && expectedDir.equals(e.dir) && e.displayName.startsWith("link-" + p.token));
        }

        @Override public String insert(Publication p) throws IOException {
            if (providerUnavailable) throw new IOException("provider unavailable");
            insertCount++;
            String uri = "content://media/external/downloads/" + (nextId++);
            Entry e = new Entry();
            e.uri = uri;
            e.owner = expectedOwner;
            e.dir = expectedDir;
            e.displayName = p.marker();
            e.pending = true;
            rows.put(uri, e);
            return uri;
        }

        @Override public OutputStream output(String uri) throws IOException {
            if (providerUnavailable) throw new IOException("provider unavailable");
            Entry e = rows.get(uri);
            if (e == null) throw new FileNotFoundException(uri);
            e.data = new ByteArrayOutputStream();
            return e.data;
        }

        @Override public InputStream input(String uri) throws IOException {
            if (providerUnavailable) throw new IOException("provider unavailable");
            Entry e = rows.get(uri);
            if (e == null) throw new FileNotFoundException(uri);
            return new ByteArrayInputStream(e.data.toByteArray());
        }

        @Override public Publication.Row inspect(Publication p) throws IOException {
            if (providerUnavailable) throw new IOException("provider unavailable");
            Entry e = rows.get(p.uri);
            if (e == null) return null;
            String own = foreignOwnerOnInspect ? "com.foreign.other" : e.owner;
            if (!Publication.matchesRow(own, expectedOwner, e.dir, expectedDir, e.displayName, e.pending ? 1 : 0, p)) {
                throw new IOException("ownership mismatch");
            }
            return new Publication.Row(e.pending, e.displayName);
        }

        @Override public void cancelPending(Publication p) throws IOException {
            if (providerUnavailable) throw new IOException("provider unavailable");
            Entry e = rows.get(p.uri);
            if (e != null && e.pending && expectedOwner.equals(e.owner)) {
                rows.remove(p.uri);
            }
        }

        @Override public void publish(Publication p) throws IOException {
            if (providerUnavailable) throw new IOException("provider unavailable");
            Entry e = rows.get(p.uri);
            if (e == null || !e.pending) throw new IOException("not pending");
            String candidate = p.candidate(0);
            for (int i = 0; i < 32; i++) {
                String c = p.candidate(i);
                boolean taken = false;
                for (Entry other : rows.values()) {
                    if (other != e && expectedDir.equals(other.dir) && c.equals(other.displayName)) {
                        taken = true;
                        break;
                    }
                }
                if (!taken) { candidate = c; break; }
            }
            e.displayName = candidate;
            e.pending = false;
            publishCount++;
        }

        @Override public PublicationStoreSupport.ReceiptStatus queryPublishedStatus(String uri) {
            if (providerUnavailable) return PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
            Entry e = rows.get(uri);
            if (e == null) return PublicationStoreSupport.ReceiptStatus.MISSING_AFTER_PUBLISH;
            if (e.pending) return PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
            return PublicationStoreSupport.ReceiptStatus.PRESENT;
        }

        @Override public String getString(String key) { return prefs.get(key); }

        @Override public boolean commitStrings(Map<String, String> puts, Iterable<String> removes) {
            if (failIndexCommit) return false;
            prefs.putAll(puts);
            if (removes != null) {
                for (String k : removes) prefs.remove(k);
            }
            return true;
        }
    }

    interface AdapterFactory {
        Publication.Store create(File folder, String id, String owner, SimMediaStore backend);
        Publication.State reconcile(Publication.Store store);
        PublicationStoreSupport.ReceiptStatus status(Publication.Store store);
        String dir();
        String sampleFileName();
    }

    private static void verifyAdapter(File root, String tag, AdapterFactory factory) throws Exception {
        String owner = "app.link.mobile";

        // Scenario 1: Normal publish + idempotent reconcile + conflicting URI rejected
        File f1 = Files.createTempDirectory(root.toPath(), tag + "-normal-").toFile();
        SimMediaStore b1 = new SimMediaStore(owner, factory.dir());
        Publication.Store s1 = factory.create(f1, "task1", owner, b1);
        Files.write(new File(f1, "primary").toPath(), PAYLOAD);
        File unknownFile = new File(f1, "user-note-keep.epub");
        Files.write(unknownFile.toPath(), "keep".getBytes(java.nio.charset.StandardCharsets.UTF_8));
        Publication p1 = new Publication(f1, factory.sampleFileName());
        String finalName = p1.create(s1, out -> out.write(PAYLOAD));
        check(factory.sampleFileName().equals(finalName), tag + " final name");
        check(p1.uri.equals(s1.indexedUri()) && finalName.equals(s1.indexedName()), tag + " indexed receipt");
        check(b1.insertCount == 1 && b1.publishCount == 1, tag + " single insert/publish");
        check(factory.status(s1) == PublicationStoreSupport.ReceiptStatus.PRESENT, tag + " status PRESENT");
        check(factory.reconcile(s1) == Publication.State.SAVED, tag + " idempotent reconcile SAVED");
        check(b1.insertCount == 1 && b1.publishCount == 1, tag + " reconcile no duplicate insert");
        check(!s1.index("content://media/external/downloads/999", finalName), tag + " rejects conflicting receipt URI");
        check(s1.index(p1.uri, finalName), tag + " accepts idempotent receipt URI");
        check(!new File(f1, "primary").exists(), tag + " cleans known primary staging");
        check(unknownFile.exists(), tag + " never deletes unknown-ownership files");

        // Scenario 2: Crash AFTER index() commit, BEFORE clean()/clear(), AND user moves/deletes published file!
        // Must recognize committed receipt, clean staging, NEVER regenerate/re-insert, and report MISSING_AFTER_PUBLISH.
        File f2 = Files.createTempDirectory(root.toPath(), tag + "-crash-moved-").toFile();
        SimMediaStore b2 = new SimMediaStore(owner, factory.dir());
        Publication.Store s2 = factory.create(f2, "task2", owner, b2);
        Files.write(new File(f2, "primary").toPath(), PAYLOAD);
        // Wrap clean() to simulate process death right after index() succeeds!
        Publication.Store crashingStore = new Publication.Store() {
            @Override public boolean markerExists(Publication p) throws IOException { return s2.markerExists(p); }
            @Override public void discardMarkers(Publication p) throws IOException { s2.discardMarkers(p); }
            @Override public String insert(Publication p) throws IOException { return s2.insert(p); }
            @Override public OutputStream output(String uri) throws IOException { return s2.output(uri); }
            @Override public InputStream input(String uri) throws IOException { return s2.input(uri); }
            @Override public Publication.Row inspect(Publication p) throws IOException { return s2.inspect(p); }
            @Override public Publication.Row identity(Publication p) throws IOException { return s2.identity(p); }
            @Override public void cancelPending(Publication p) throws IOException { s2.cancelPending(p); }
            @Override public void publish(Publication p) throws IOException { s2.publish(p); }
            @Override public boolean index(String uri, String displayName) throws IOException { return s2.index(uri, displayName); }
            @Override public String indexedUri() { return s2.indexedUri(); }
            @Override public String indexedName() { return s2.indexedName(); }
            @Override public void clean() throws IOException { throw new IOException("simulated crash before clean"); }
        };
        Publication p2 = new Publication(f2, factory.sampleFileName());
        boolean crashed = false;
        try {
            p2.create(crashingStore, out -> out.write(PAYLOAD));
        } catch (IOException expected) {
            crashed = true;
        }
        check(crashed, tag + " simulated crash after index");
        check(Publication.journal(f2).exists(), tag + " journal remains after crash");
        check(new File(f2, "primary").exists(), tag + " primary remains after crash");
        check(p2.uri.equals(s2.indexedUri()), tag + " receipt already committed before crash");

        // User moves/deletes the published file from Downloads before app restarts!
        b2.rows.remove(p2.uri);

        // App restarts -> reconcile() MUST NOT rebuild/duplicate!
        Publication.State recovered2 = factory.reconcile(s2);
        check(recovered2 == Publication.State.CHECK, tag + " crash-after-index requires CHECK");
        check(b2.insertCount == 1 && b2.publishCount == 1, tag + " zero duplicate inserts when user moved file");
        check(b2.rows.isEmpty(), tag + " never regenerates user-deleted file");
        check(Publication.journal(f2).isFile(), tag + " retains journal for review");
        check(Arrays.equals(PAYLOAD, Files.readAllBytes(new File(f2, "primary").toPath())), tag + " retains source intact");
        check(factory.status(s2) == PublicationStoreSupport.ReceiptStatus.MISSING_AFTER_PUBLISH, tag + " distinguishes missing file");

        // Temporary provider outage reports UNAVAILABLE (distinct from MISSING_AFTER_PUBLISH)
        b2.providerUnavailable = true;
        check(factory.status(s2) == PublicationStoreSupport.ReceiptStatus.UNAVAILABLE, tag + " distinguishes temporary outage");
        b2.providerUnavailable = false;

        // Scenario 3: Crash BEFORE index() commit, then provider temporarily unavailable -> CHECK; later recovers -> SAVED once
        File f3 = Files.createTempDirectory(root.toPath(), tag + "-outage-").toFile();
        SimMediaStore b3 = new SimMediaStore(owner, factory.dir());
        b3.failIndexCommit = true;
        Publication.Store s3 = factory.create(f3, "task3", owner, b3);
        Files.write(new File(f3, "primary").toPath(), PAYLOAD);
        Publication p3 = new Publication(f3, factory.sampleFileName());
        boolean indexFailed = false;
        try {
            p3.create(s3, out -> out.write(PAYLOAD));
        } catch (IOException expected) {
            indexFailed = true;
        }
        check(indexFailed && s3.indexedUri() == null, tag + " index failure leaves no committed receipt");
        b3.failIndexCommit = false;
        b3.providerUnavailable = true;
        check(factory.reconcile(s3) == Publication.State.CHECK, tag + " temporary outage returns CHECK");
        check(b3.insertCount == 1 && Publication.journal(f3).exists(), tag + " outage preserves journal, no duplicate");
        b3.providerUnavailable = false;
        check(factory.reconcile(s3) == Publication.State.SAVED, tag + " recovers to SAVED when provider returns");
        check(b3.insertCount == 1 && b3.publishCount == 1, tag + " still single insert/publish");

        // Scenario 4: Foreign ownership mismatch -> refuses to delete or claim foreign row
        File f4 = Files.createTempDirectory(root.toPath(), tag + "-foreign-").toFile();
        SimMediaStore b4 = new SimMediaStore(owner, factory.dir());
        b4.failIndexCommit = true;
        Publication.Store s4 = factory.create(f4, "task4", owner, b4);
        Publication p4 = new Publication(f4, factory.sampleFileName());
        try { p4.create(s4, out -> out.write(PAYLOAD)); } catch (IOException ignored) {}
        b4.failIndexCommit = false;
        b4.foreignOwnerOnInspect = true;
        check(factory.reconcile(s4) == Publication.State.CHECK, tag + " foreign owner rejected into CHECK");
        check(b4.rows.containsKey(p4.uri), tag + " foreign row never deleted");
    }

    public static void main(String[] args) throws Exception {
        File root = Files.createTempDirectory(Paths.get(args[0]), "adapters-").toFile();

        verifyAdapter(root, "MediaPublication", new AdapterFactory() {
            @Override public Publication.Store create(File f, String id, String owner, SimMediaStore b) {
                return new MediaPublication(f, id, owner, b);
            }
            @Override public Publication.State reconcile(Publication.Store s) { return ((MediaPublication) s).reconcile(); }
            @Override public PublicationStoreSupport.ReceiptStatus status(Publication.Store s) { return ((MediaPublication) s).receiptStatus(); }
            @Override public String dir() { return "Download/Link/"; }
            @Override public String sampleFileName() { return "clip.mp4"; }
        });

        verifyAdapter(root, "GeneralStore", new AdapterFactory() {
            @Override public Publication.Store create(File f, String id, String owner, SimMediaStore b) {
                return new GeneralStore(f, id, owner, b);
            }
            @Override public Publication.State reconcile(Publication.Store s) { return ((GeneralStore) s).reconcile(); }
            @Override public PublicationStoreSupport.ReceiptStatus status(Publication.Store s) { return ((GeneralStore) s).receiptStatus(); }
            @Override public String dir() { return GeneralStore.DIR; }
            @Override public String sampleFileName() { return "archive.zip"; }
        });

        verifyAdapter(root, "ComicStore", new AdapterFactory() {
            @Override public Publication.Store create(File f, String id, String owner, SimMediaStore b) {
                return new ComicStore(f, id, owner, b);
            }
            @Override public Publication.State reconcile(Publication.Store s) { return ((ComicStore) s).reconcile(); }
            @Override public PublicationStoreSupport.ReceiptStatus status(Publication.Store s) { return ((ComicStore) s).receiptStatus(); }
            @Override public String dir() { return ComicStore.DIR; }
            @Override public String sampleFileName() { return "book.cbz"; }
        });

        System.out.println("PASS " + passed + " real-adapter publication checks (Media/General/Comic)");
    }
}
