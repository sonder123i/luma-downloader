package app.link.mobile;

import java.io.*;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;

public class PublicationChecks implements Publication.Store {
    static final byte[] DATA={9,8,7};
    static final String URI="content://media/external/downloads/42";
    String fault, indexed;
    boolean pending, staged=true, committed;
    int inserts, releases;
    ByteArrayOutputStream bytes;
    void fail(String point) throws IOException {
        if(point.equals(fault))throw new IOException(point);
    }
    static void check(boolean ok){if(!ok)throw new AssertionError();}
    public boolean markerExists(Publication p){return bytes!=null;}
    public String insert(Publication p)throws IOException {
        fail("before");
        inserts++;
        pending=true;
        bytes=new ByteArrayOutputStream();
        if(fault.equals("journalWrite"))Files.createDirectory(new File(p.folder,"publication.tmp").toPath());
        insertSeq++;
        fail("inserted");
        return insertSeq==1?URI:URI+"/"+insertSeq;
    }
    public OutputStream output(String uri){return fault.equals("nullOut")?null:bytes;}
    int openInputs;
    public InputStream input(String uri){
        if(fault.equals("nullIn"))return null;
        if (bytes == null) return null;
        openInputs++;
        return new ByteArrayInputStream(bytes.toByteArray()) {
            boolean closed;
            @Override public void close() {
                if (!closed) openInputs--;
                closed = true;
            }
        };
    }
    int insertSeq;
    @Override public Publication.Row identity(Publication p)throws IOException {
        if ("strandedShell".equals(fault) && URI.equals(p.uri))
            return shellRemoved ? null : new Publication.Row(true,p.marker()); // query still works, opening the file does not
        return inspect(p);
    }
    public Publication.Row inspect(Publication p)throws IOException {
        if("strandedShell".equals(fault) && !p.uri.equals(URI+"/2"))throw new java.io.FileNotFoundException("ENOENT");
        if(fault.equals("permission"))throw new SecurityException();
        fail("foreign");
        fail("ready");
        if(insertSeq>1 && p.uri.equals(URI+"/"+insertSeq)) {
            return bytes==null?null:new Publication.Row(pending,pending?p.marker():"sample.mp4");
        }
        if(!URI.equals(p.uri))return null;
        return bytes==null?null:new Publication.Row(pending,pending?p.marker():"sample (1).mp4");
    }
    boolean shellRemoved;
    public void cancelPending(Publication p){if ("strandedShell".equals(fault)) shellRemoved=true; if(pending){pending=false;bytes=null;}}
    public void publish(Publication p)throws IOException {
        if(fault.equals("strandedMoveOnce")) {
            fault=""; // simulate MediaStore row disappearing after first move attempt
            releases++;
            pending=false;
            bytes=null;
            throw new Publication.RenameConflict(new IOException("strandedMove"));
        }
        if(fault.equals("strandedMove")) {
            releases++;
            pending=false;
            bytes=null; // provider moved bytes away and left a dangling shell or removed the row
            throw new IOException("strandedMove");
        }
        check(pending && Arrays.equals(bytes.toByteArray(),DATA));
        releases++;
        pending=false;
        fail("published");
    }
    public boolean index(String uri,String name){
        boolean normal=URI.equals(uri) && name.equals("sample (1).mp4");
        boolean rebuilt=uri.equals(URI+"/2") && name.equals("sample.mp4");
        check(!pending && (normal || rebuilt));
        indexed=uri; // even a failed preferences commit changes memory
        committed=!fault.startsWith("commit");
        return committed;
    }
    public void clean()throws IOException {
        check(committed);
        fail("cleanup");
        staged=false;
        fail("cleaned");
    }
    void scenario(File folder,String point)throws Exception {
        fault=point;
        String first=Arrays.asList("nullIn","permission","foreign","changed","missing").contains(point)
            ?"published":point;
        fault=first;
        try {
            new Publication(folder,"sample.mp4").create(this,out->{
                out.write(DATA[0]);
                fail("writing");
                out.write(DATA,1,2);
            });
            check(point.equals("normal"));
        } catch(IOException expected){check(!point.equals("normal"));}
        if(point.equals("commit"))check(indexed!=null && !committed && staged);
        if(point.equals("journalWrite")) {
            Files.delete(new File(folder,"publication.tmp").toPath());
            check(bytes.size()==0 && releases==0);
        }
        if(!committed && !point.equals("commitMemory"))indexed=null;
        if(point.equals("changed")){bytes.reset();bytes.write(new byte[]{9,8,6});}
        if(point.equals("missing"))bytes=null;
        fault=first.equals(point)?"":point;
        boolean free=Arrays.asList("before","writing","nullOut").contains(point);
        boolean blocked=point.equals("journalWrite") || point.equals("inserted") || !fault.isEmpty();
        for(int i=0;i<2;i++) {
            Publication.State state=Publication.recover(folder,this);
            check(openInputs==0);
            if(blocked) {
                check(state==Publication.State.CHECK && staged && indexed==null);
                check(Publication.journal(folder).exists());
            } else if(free) {
                check(state==Publication.State.FREE && bytes==null && releases==0 && staged);
            } else {
                check(state==(i==0 && !point.equals("normal")?Publication.State.SAVED:Publication.State.FREE));
                check(URI.equals(indexed) && committed && !staged && !pending && releases==1);
                check(Arrays.equals(bytes.toByteArray(),DATA));
            }
            check(inserts==(point.equals("before")?0:1));
        }
        if(point.equals("inserted")){
            check(bytes!=null && pending && releases==0);
            bytes=null; // provider expires the orphan
            check(Publication.recover(folder,this)==Publication.State.FREE);
        }
        if(point.equals("permission") || point.equals("nullIn")){
            fault="";
            check(Publication.recover(folder,this)==Publication.State.SAVED && releases==1);
        }
    }
    static void indexedRecoveryProtectsSource(File folder,boolean keepSource)throws Exception {
        PublicationChecks store=new PublicationChecks(){
            public String indexedUri(){return indexed;}
            public String indexedName(){return "sample (1).mp4";}
        };
        store.fault=keepSource?"cleanup":"cleaned";
        try {
            new Publication(folder,"sample.mp4").create(store,out->out.write(DATA));
            throw new AssertionError("expected interrupted cleanup");
        } catch(IOException expected){check(store.committed);}
        ByteArrayOutputStream original=store.bytes;
        store.bytes=null;
        if(keepSource)Files.write(folder.toPath().resolve("primary"),DATA);
        store.indexed=URI+"/other";
        check(Publication.recover(folder,store)==Publication.State.CHECK);
        store.indexed=URI;
        if(keepSource) {
            for(String fault:new String[]{"missing","changed","nullIn","permission"}) {
                store.fault=fault;
                if(fault.equals("changed")) {
                    store.bytes=new ByteArrayOutputStream();
                    store.bytes.write(new byte[]{9,8,6});
                } else if(!fault.equals("missing"))store.bytes=original;
                check(Publication.recover(folder,store)==Publication.State.CHECK);
                check(store.staged && Publication.journal(folder).exists() && store.openInputs==0);
                check(Arrays.equals(DATA,Files.readAllBytes(folder.toPath().resolve("primary"))));
                check(store.inserts==1 && store.releases==1);
            }
        }
        store.fault="commitMemory";
        check(Publication.recover(folder,store)==Publication.State.CHECK && !store.committed);
        check(Publication.journal(folder).exists() && store.staged==keepSource);
        store.fault="";
        check(Publication.recover(folder,store)==Publication.State.SAVED);
        check(store.committed && !store.staged && store.inserts==1 && store.releases==1);
        check(!Publication.journal(folder).exists() && store.bytes==(keepSource?original:null));
    }

    static void indexOutage(File folder)throws Exception {
        PublicationChecks store=new PublicationChecks();
        store.fault="commit";
        try {
            new Publication(folder,"sample.mp4").create(store,out->out.write(DATA));
            throw new AssertionError("index failure ignored");
        }catch(IOException expected){}
        check(store.indexed!=null && !store.committed && store.staged && !store.pending
            && store.inserts==1 && store.releases==1 && Arrays.equals(store.bytes.toByteArray(),DATA));
        for(int i=0;i<2;i++) {
            check(Publication.recover(folder,store)==Publication.State.CHECK);
            check(Publication.journal(folder).exists() && store.staged
                && store.inserts==1 && store.releases==1 && !store.pending
                && URI.equals(store.indexed) && Arrays.equals(store.bytes.toByteArray(),DATA));
        }
        store.fault="";
        check(Publication.recover(folder,store)==Publication.State.SAVED);
        check(!store.staged && store.committed && store.inserts==1 && store.releases==1
            && Arrays.equals(store.bytes.toByteArray(),DATA));
        check(Publication.recover(folder,store)==Publication.State.FREE);
        check(store.inserts==1 && store.releases==1);
    }
    static void isolate(File root)throws Exception {
        File dir=Files.createTempDirectory(root.toPath(),"isolate").toFile();
        PublicationChecks store=new PublicationChecks(){
            public String indexedUri(){return URI+"/other";}
            public String indexedName(){return "old.mp4";}
            public boolean index(String uri,String name){return uri.equals(indexedUri()) && name.equals(indexedName());}
            public void clean(){throw new AssertionError();}
        };
        store.fault="published";
        Publication p=new Publication(dir,"sample.mp4");
        try {p.create(store,out->out.write(DATA));throw new AssertionError();}
        catch(IOException expected){check(!store.pending);}
        Files.write(dir.toPath().resolve("primary"),DATA);
        check(!Publication.isolateConflict(dir,store,URI,p.token));
        check(!Publication.isolateConflict(dir,store,store.indexedUri(),"stale"));
        String old=Publication.journalRevision(dir);
        Files.write(Publication.journal(dir).toPath(),new byte[]{1,2});
        check(!Publication.isolateConflict(dir,store,store.indexedUri(),old));
        store.fault="permission";
        check(Publication.isolateConflict(dir,store,store.indexedUri(),Publication.journalRevision(dir)));
        check(!dir.exists() && store.releases==1 && store.inserts==1 && store.staged);
        check(Arrays.equals(DATA,Files.readAllBytes(root.listFiles(f->f.getName().startsWith("conflict-"))[0].toPath().resolve("primary"))));
        check(!TaskSnapshot.indexedCheck("id",null).canDiscard);
    }

    static void boundedWorkers()throws Exception {
        ExecutorService transfers=TransferQueue.workers(false),copies=TransferQueue.workers(true);
        CountDownLatch release=new CountDownLatch(1),started=new CountDownLatch(4),done=new CountDownLatch(64);
        Set<Thread> threads=ConcurrentHashMap.newKeySet();
        try {
            for(int i=0;i<64;i++)transfers.execute(()->{
                threads.add(Thread.currentThread());
                started.countDown();
                try {release.await();} catch(InterruptedException e){Thread.currentThread().interrupt();}
                finally {done.countDown();}
            });
            check(started.await(5,TimeUnit.SECONDS));
            check(copies.submit(()->true).get(5,TimeUnit.SECONDS));
            release.countDown();
            check(done.await(5,TimeUnit.SECONDS) && threads.size()==4);
        } finally {
            release.countDown();
            transfers.shutdownNow();
            copies.shutdownNow();
        }
    }

    public static void main(String[] args)throws Exception {
        // A cancelled mux/check must not create a resumable, publishable partial file.
        for(boolean crash:new boolean[]{false,true}) {
            File dir=Files.createTempDirectory(Paths.get(args[0]),"direct").toFile();
            File primary=new File(dir,"primary");
            Files.write(primary.toPath(),DATA);
            PublicationChecks store=new PublicationChecks();
            store.fault="";
            class ProcessDeath extends Error {}
            try {
                new Publication(dir,"sample.mp4").create(store,out->out.write(DATA),()->{
                    check(store.pending && store.releases==0 && Publication.load(dir).size==-1);
                    if(crash)throw new ProcessDeath();
                    throw new InterruptedIOException();
                });
                throw new AssertionError();
            } catch(ProcessDeath | InterruptedIOException expected) {}
            check(store.pending==crash && store.releases==0);
            check(Publication.recover(dir,store)==Publication.State.FREE);
            check(store.bytes==null && store.releases==0 && primary.exists());
        }
        boundedWorkers();
        isolate(new File(args[0]));
        argsRoot=args[0];
        String[] cases={"normal","before","inserted","writing","nullOut","ready","published",
            "permission","foreign","nullIn","changed","missing","commit","commitMemory","journalWrite","cleanup","cleaned"};
        for(String name:cases) {
            File folder=Files.createTempDirectory(Paths.get(args[0]),name).toFile();
            new PublicationChecks().scenario(folder,name);
        }
        File outage=Files.createTempDirectory(Paths.get(args[0]),"indexOutage").toFile();
        indexOutage(outage);
        for(boolean keep:new boolean[]{true,false})
            indexedRecoveryProtectsSource(Files.createTempDirectory(Paths.get(args[0]),"moved").toFile(),keep);
        File broken=Files.createTempDirectory(Paths.get(args[0]),"broken").toFile();
        Files.write(Publication.journal(broken).toPath(),new byte[]{1,2});
        PublicationChecks store=new PublicationChecks();
        check(Publication.recover(broken,store)==Publication.State.CHECK);
        check(Publication.journal(broken).exists() && store.inserts==0);
        TaskSnapshot.Card card=TaskSnapshot.checking("id",null);
        check(!card.canOpen && !card.canPause && !card.canResume && !card.canRestoreSealed
            && !card.canReconnectPan && card.canDiscard && !card.canForget);
        check(TaskSnapshot.recovery(card,"resume",true,false)==card);
        strandedRename();
        check(TaskIndex.remove("id").contains("id.receipt"));
        rowOwnershipAndOrphans(new File(argsRoot));
        resetCheckPreservesStaged(new File(argsRoot));
        resetTruncatedPending(new File(argsRoot));
        discardWithoutUri(new File(argsRoot));
        System.out.println("PASS "+cases.length+" publication scenarios + invalid journal, card, receipt, stranded rename");
    }

    static String argsRoot;
    static void strandedRename()throws Exception {
        Publication proto=new Publication(new File("x"),"sample.mp4");
        check(proto.candidate(0).equals("sample.mp4") && proto.candidate(1).equals("sample (1).mp4"));
        Publication extless=new Publication(new File("y"),"README");
        check(extless.candidate(2).equals("README (2)"));

        // D-PUB-01: provider moved bytes to a conflicting target and rolled away our row, leaving dangling pending state.
        File uncertain=Files.createTempDirectory(Paths.get(argsRoot),"uncertain").toFile();
        PublicationChecks unknown=new PublicationChecks(){
            public InputStream input(String uri){return null;}
        };
        unknown.fault="published";
        try {new Publication(uncertain,"sample.mp4").create(unknown,out->out.write(DATA));}
        catch(IOException interrupted){check(!unknown.pending);}
        Files.write(new File(uncertain,"primary").toPath(),DATA);
        unknown.fault="permission";
        check(Publication.recover(uncertain,unknown)==Publication.State.CHECK);
        check(unknown.inserts==1 && unknown.releases==1 && Publication.journal(uncertain).exists());
        // Fresh create hitting RenameConflict with local primary present rebuilds immediately and returns saved name.
        File immediateFolder=Files.createTempDirectory(Paths.get(argsRoot),"stranded-immediate").toFile();
        Files.write(new File(immediateFolder,"primary").toPath(),DATA);
        PublicationChecks immediateStore=new PublicationChecks();
        immediateStore.fault="strandedMoveOnce";
        String immediateName=new Publication(immediateFolder,"sample.mp4").create(immediateStore,out->out.write(DATA));
        check("sample.mp4".equals(immediateName) && immediateStore.inserts==2 && immediateStore.releases==2
            && !immediateStore.pending && immediateStore.committed && !Publication.journal(immediateFolder).exists());

        File changed=Files.createTempDirectory(Paths.get(argsRoot),"changed-during-copy").toFile();
        Path source=changed.toPath().resolve("primary");
        Files.write(source,DATA);
        PublicationChecks racing=new PublicationChecks(){
            @Override public String insert(Publication p)throws IOException {
                if(inserts==1)Files.write(source,new byte[]{9,8,6});
                return super.insert(p);
            }
        };
        racing.fault="strandedMoveOnce";
        try {
            new Publication(changed,"sample.mp4").create(racing,out->out.write(DATA));
            throw new AssertionError("changed bytes published");
        } catch(IOException expected){
            check(racing.inserts==2 && racing.releases==1 && !racing.committed);
            check(Publication.load(changed).size==-1);
        }
        for(String mode:new String[]{"withLocalPrimary","corruptLocalPrimary","missingLocalPrimary"}) {
            File folder=Files.createTempDirectory(Paths.get(argsRoot),"stranded-"+mode).toFile();
            PublicationChecks store=new PublicationChecks();
            store.fault="strandedMove";
            try {
                new Publication(folder,"sample.mp4").create(store,out->out.write(DATA));
                throw new AssertionError("expected simulated partial rename failure");
            } catch(IOException expected) {
                check("strandedMove".equals(store.fault));
            } finally {
                store.fault="";
            }
            if(!mode.equals("missingLocalPrimary")) {
                Files.write(new File(folder,"primary").toPath(),
                    mode.equals("corruptLocalPrimary")?new byte[]{1,2,3}:DATA);
            }
            // Simulate dangling shell row whose .pending path was moved away (inspect statSize fails ENOENT).
            store.fault="strandedShell";
            Publication.State first=Publication.recover(folder,store);
            if(mode.equals("withLocalPrimary")) {
                check(first==Publication.State.SAVED);
                check(store.inserts==2 && store.releases==2 && store.indexed.equals(URI+"/2") && store.committed);
                check(!store.pending && !store.staged && !Publication.journal(folder).exists());
                check(Arrays.equals(store.bytes.toByteArray(),DATA));
                check(Publication.recover(folder,store)==Publication.State.FREE && store.inserts==2);
            } else {
                // Without verified local bytes: never discard journal silently; stay CHECK with safe discard action available.
                check(first==Publication.State.CHECK && store.inserts==1 && store.indexed==null);
                check(Publication.journal(folder).exists() && TaskSnapshot.checking("id",null).canDiscard);
            }
        }
    }

    static void rowOwnershipAndOrphans(File root)throws Exception {
        Publication p=new Publication(new File(root,"rowcheck"),"movie.mp4");
        // Pending row: ours (or provider rollback NULL owner) with exact marker; foreign package or renamed marker rejected.
        check(Publication.matchesRow("app.mine","app.mine","Download/LumaFiles/","Download/LumaFiles/",p.marker(),1,p));
        check(Publication.matchesRow(null,"app.mine","Download/LumaFiles/","Download/LumaFiles/",p.marker(),1,p));
        check(!Publication.matchesRow("app.other","app.mine","Download/LumaFiles/","Download/LumaFiles/",p.marker(),1,p));
        check(!Publication.matchesRow("app.mine","app.mine","Download/Other/","Download/LumaFiles/",p.marker(),1,p));
        check(!Publication.matchesRow("app.mine","app.mine","Download/LumaFiles/","Download/LumaFiles/","movie.mp4",1,p));
        // Non-pending row: foreign package never adopted even with matching candidate name.
        check(!Publication.matchesRow("app.other","app.mine","Download/LumaFiles/","Download/LumaFiles/","movie.mp4",0,p));
        check(Publication.matchesRow("app.mine","app.mine","Download/LumaFiles/","Download/LumaFiles/","movie.mp4",0,p));
        check(!Publication.matchesRow("app.mine","app.mine","Download/LumaFiles/","Download/LumaFiles/","evil.mp4",0,p));

        // Orphan marker before uri is saved: recover deletes matching pending markers and reaches FREE.
        class OrphanStore extends PublicationChecks {
            int deletes;
            @Override public boolean markerExists(Publication pub){ return deletes==0; }
            @Override public void discardMarkers(Publication pub){ deletes++; }
        }
        OrphanStore orphan=new OrphanStore();
        File dir=Files.createDirectories(root.toPath().resolve("orphan-journal")).toFile();
        java.lang.reflect.Field f=Publication.class.getDeclaredField("uri");
        f.setAccessible(true);
        Publication partial=new Publication(dir,"sample.mp4");
        f.set(partial,"");
        java.lang.reflect.Method save=Publication.class.getDeclaredMethod("save");
        save.setAccessible(true);
        save.invoke(partial);
        check(Publication.recover(dir,orphan)==Publication.State.FREE && orphan.deletes==1 && !Publication.journal(dir).exists());

        // RenameConflict while our pending row still exists: retries finish() on same URI without re-inserting.
        File dir2=Files.createDirectories(root.toPath().resolve("rename-retry")).toFile();
        class RetryStore extends PublicationChecks {
            int conflictsLeft=1, writeCalls;
            @Override public Publication.Row inspect(Publication pub){
                if(bytes==null)return null;
                return new Publication.Row(pending,pending?pub.marker():"sample.mp4");
            }
            @Override public void publish(Publication pub)throws IOException {
                if(conflictsLeft-->0)throw new Publication.RenameConflict(new IOException("SQLITE_CONSTRAINT_UNIQUE"));
                pending=false; releases++;
            }
            @Override public boolean index(String uri,String name){
                if(!URI.equals(uri))return false;
                indexed=uri; committed=true; return true;
            }
        }
        RetryStore rs=new RetryStore(); rs.fault="";
        String name=new Publication(dir2,"sample.mp4").create(rs,out->out.write(DATA));
        check("sample.mp4".equals(name) && rs.inserts==1 && !rs.pending && rs.committed);
    }

    static void discardWithoutUri(File root)throws Exception {
        class MarkerStore extends PublicationChecks {
            final Set<String> markers=new HashSet<>();
            boolean refuse=true;
            @Override public String insert(Publication p)throws IOException {
                markers.add(p.marker());
                throw new IOException("interrupted after insert");
            }
            @Override public boolean markerExists(Publication p){return markers.contains(p.marker());}
            @Override public void discardMarkers(Publication p){if(!refuse)markers.remove(p.marker());}
            @Override public void cancelPending(Publication p){throw new AssertionError("no URI");}
            @Override public Publication.Row identity(Publication p){throw new AssertionError("no URI");}
        }
        File dir=Files.createTempDirectory(root.toPath(),"discard-marker").toFile();
        MarkerStore store=new MarkerStore();
        String other=new Publication(dir,"sample.mp4").marker();
        store.markers.add(other);
        Publication original=new Publication(dir,"sample.mp4");
        try {original.create(store,out->out.write(DATA));throw new AssertionError();}
        catch(IOException expected) {}
        Publication p=Publication.load(dir);
        check(p.uri.isEmpty() && p.marker().equals(original.marker()) && store.markers.contains(p.marker()));
        check(!p.cancelForDiscard(store) && store.markers.size()==2 && Publication.journal(dir).exists());
        store.refuse=false;
        check(p.cancelForDiscard(store) && store.markers.equals(Collections.singleton(other)));
        check(p.cancelForDiscard(store) && store.markers.equals(Collections.singleton(other)));
        PublicationChecks published=new PublicationChecks();
        published.fault="";
        published.bytes=new ByteArrayOutputStream();
        published.bytes.write(DATA);
        p.uri=URI;
        check(p.cancelForDiscard(published) && Arrays.equals(DATA,published.bytes.toByteArray()));
    }

    static void resetTruncatedPending(File root)throws Exception {
        class TruncatedStore extends PublicationChecks {
            int cancellations;
            @Override public Publication.Row identity(Publication p)throws IOException {
                return super.inspect(p);
            }
            @Override public Publication.Row inspect(Publication p)throws IOException {
                Publication.Row row=identity(p);
                if(row!=null && bytes.size()!=p.size)throw new IOException("short row");
                return row;
            }
            @Override public void cancelPending(Publication p){cancellations++;super.cancelPending(p);}
        }
        File dir=Files.createTempDirectory(root.toPath(),"short-row").toFile();
        Files.write(new File(dir,"primary").toPath(),DATA);
        TruncatedStore store=new TruncatedStore();
        store.fault="ready";
        try {new Publication(dir,"sample.mp4").create(store,out->out.write(DATA));throw new AssertionError();}
        catch(IOException expected) {}
        check(Publication.load(dir).size==DATA.length && store.pending);
        store.bytes.reset();
        store.fault="";
        check(Publication.recover(dir,store)==Publication.State.CHECK);
        store.fault="foreign";
        check(!Publication.resetForRetry(dir,store) && store.cancellations==0 && Publication.journal(dir).exists());
        store.fault="";
        store.pending=false;
        check(!Publication.resetForRetry(dir,store) && store.cancellations==0 && Publication.journal(dir).exists());
        store.pending=true;
        check(Publication.resetForRetry(dir,store) && store.cancellations==1 && store.bytes==null);
        check(!Publication.journal(dir).exists() && Arrays.equals(DATA,Files.readAllBytes(new File(dir,"primary").toPath())));
    }

    static void resetCheckPreservesStaged(File root) throws Exception {
        // Case A: journal written, row still pending, local source exists on disk -> reset removes ONLY journal
        // and cancels pending row, never touching primary bytes or non-pending rows.
        File dirA = Files.createTempDirectory(root.toPath(), "reset-a").toFile();
        Files.write(new File(dirA, "primary").toPath(), DATA);
        PublicationChecks storeA = new PublicationChecks();
        storeA.fault = "before";
        try { new Publication(dirA, "sample.mp4").create(storeA, out -> {}); } catch (IOException ignored) {}
        storeA.fault = "";
        // Simulate pending write completed (size>=0) but remote unreadable so recover returns CHECK
        storeA.bytes = new ByteArrayOutputStream();
        storeA.bytes.write(DATA);
        storeA.pending = true;
        storeA.fault = "nullIn";
        // journal currently size=-1 with uri set; recover() for size=-1 cancelPending will succeed -> returns FREE.
        // To force genuine CHECK, make cancelPending leave a pending row (uncooperative provider):
        class StubbornStore extends PublicationChecks {
            boolean keepPending;
            @Override public void cancelPending(Publication p) {
                if (fault.equals("neverCancel")) { pending = true; return; }
                super.cancelPending(p);
            }
        }
        StubbornStore stubborn = new StubbornStore();
        stubborn.fault = "neverCancel";
        File dirB = Files.createTempDirectory(root.toPath(), "reset-b").toFile();
        Files.write(new File(dirB, "primary").toPath(), DATA);
        // Simulate interrupted writer: pending row created and uri journaled, write aborted mid-way (size=-1).
        Publication pb = new Publication(dirB, "sample.mp4");
        stubborn.insert(pb); stubborn.pending = true;
        java.lang.reflect.Field ufB = Publication.class.getDeclaredField("uri"); ufB.setAccessible(true);
        ufB.set(pb, PublicationChecks.URI);
        java.lang.reflect.Method saveB = Publication.class.getDeclaredMethod("save"); saveB.setAccessible(true);
        saveB.invoke(pb);
        boolean resetFail = Publication.resetForRetry(dirB, stubborn);
        // resetForRetry refuses to delete journal if its own pending row cannot be cancelled.
        check(!resetFail && Publication.journal(dirB).isFile());
        check(new File(dirB, "primary").isFile() && new File(dirB, "primary").length() == DATA.length);

        // Now provider cooperates: resetForRetry must remove ONLY journal, keep primary + meta + checkpoint, and
        // never touch non-pending rows.
        stubborn.fault = "";
        File checkpoint = new File(dirB, "primary.checkpoint");
        Files.write(checkpoint.toPath(), new byte[]{1,2,3});
        check(Publication.resetForRetry(dirB, stubborn));
        check(!Publication.journal(dirB).exists());
        check(new File(dirB, "primary").isFile() && checkpoint.isFile());
        check(Publication.recover(dirB, stubborn) == Publication.State.FREE);

        // Non-pending foreign/unproven row must never be deleted or cause false journal removal.
        StubbornStore nonPending = new StubbornStore() {
            @Override public Publication.Row inspect(Publication pub) { return new Publication.Row(false, "other.mp4"); }
        };
        File dirC = Files.createTempDirectory(root.toPath(), "reset-c").toFile();
        Publication pC = new Publication(dirC, "sample.mp4");
        java.lang.reflect.Field uf = Publication.class.getDeclaredField("uri"); uf.setAccessible(true);
        uf.set(pC, URI); java.lang.reflect.Field sf = Publication.class.getDeclaredField("size"); sf.setAccessible(true);
        sf.setLong(pC, DATA.length);
        java.lang.reflect.Field hf = Publication.class.getDeclaredField("hash"); hf.setAccessible(true);
        hf.set(pC, new byte[32]);
        java.lang.reflect.Method saveM = Publication.class.getDeclaredMethod("save"); saveM.setAccessible(true);
        saveM.invoke(pC);
        nonPending.bytes = new ByteArrayOutputStream(); nonPending.bytes.write(DATA); nonPending.pending = false;
        check(!Publication.resetForRetry(dirC, nonPending));
        check(Publication.journal(dirC).isFile() && nonPending.pending == false);

        // Card surface exposes canResetCheck for CHECK rows and explains preservation.
        TaskSnapshot.Card checking = TaskSnapshot.checking("c".repeat(64), "sample.mp4");
        check(checking.canResetCheck && checking.canDiscard && checking.statusText.contains("已保留断点"));

        System.out.println("PASS resetPublicationForRetry scenarios (checkpoint kept, non-pending protected)");
    }
}
