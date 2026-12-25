package app.link.mobile;

import java.io.*;
import java.nio.file.*;
import java.util.*;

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
    public InputStream input(String uri){
        if(fault.equals("nullIn"))return null;
        return bytes==null?null:new ByteArrayInputStream(bytes.toByteArray());
    }
    int insertSeq;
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
    public void cancelPending(Publication p){if(pending){pending=false;bytes=null;}}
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
    public static void main(String[] args)throws Exception {
        argsRoot=args[0];
        String[] cases={"normal","before","inserted","writing","nullOut","ready","published",
            "permission","foreign","nullIn","changed","missing","commit","commitMemory","journalWrite","cleanup","cleaned"};
        for(String name:cases) {
            File folder=Files.createTempDirectory(Paths.get(args[0]),name).toFile();
            new PublicationChecks().scenario(folder,name);
        }
        File outage=Files.createTempDirectory(Paths.get(args[0]),"indexOutage").toFile();
        indexOutage(outage);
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
        System.out.println("PASS "+cases.length+" publication scenarios + invalid journal, card, receipt, stranded rename");
    }

    static String argsRoot;
    static void strandedRename()throws Exception {
        Publication proto=new Publication(new File("x"),"sample.mp4");
        check(proto.candidate(0).equals("sample.mp4") && proto.candidate(1).equals("sample (1).mp4"));
        Publication extless=new Publication(new File("y"),"README");
        check(extless.candidate(2).equals("README (2)"));

        // D-PUB-01: provider moved bytes to a conflicting target and rolled away our row, leaving dangling pending state.
        // Fresh create hitting RenameConflict with local primary present rebuilds immediately and returns saved name.
        File immediateFolder=Files.createTempDirectory(Paths.get(argsRoot),"stranded-immediate").toFile();
        Files.write(new File(immediateFolder,"primary").toPath(),DATA);
        PublicationChecks immediateStore=new PublicationChecks();
        immediateStore.fault="strandedMoveOnce";
        String immediateName=new Publication(immediateFolder,"sample.mp4").create(immediateStore,out->out.write(DATA));
        check("sample.mp4".equals(immediateName) && immediateStore.inserts==2 && immediateStore.releases==2
            && !immediateStore.pending && immediateStore.committed && !Publication.journal(immediateFolder).exists());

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
}
