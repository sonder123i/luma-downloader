package app.link.mobile;

import java.io.*;
import java.nio.file.*;
import java.security.*;
import java.util.*;

/** One durable transaction per private transfer directory. Never stores a source URI. */
final class Publication {
    enum State { FREE, SAVED, CHECK }
    interface Store {
        boolean markerExists(Publication p) throws IOException;
        String insert(Publication p) throws IOException;
        OutputStream output(String uri) throws IOException;
        InputStream input(String uri) throws IOException;
        // Reject uncertain owner, path or pending marker. Return null only for an absent row.
        Row inspect(Publication p) throws IOException;
        // Query identity independently of content availability (e.g. a provider rollback).
        default Row identity(Publication p) throws IOException { return inspect(p); }
        /** Best-effort removal of our own unreferenced pending marker rows (journal uri not yet saved). */
        default void discardMarkers(Publication p) throws IOException {}
        void cancelPending(Publication p) throws IOException;
        void publish(Publication p) throws IOException;
        boolean index(String uri,String displayName) throws IOException;
        default String indexedUri(){return null;}
        default String indexedName(){return null;}
        default boolean receiptPresent(){return true;}
        void clean() throws IOException;
    }
    interface Writer { void write(OutputStream out) throws IOException; }
    static final class RenameConflict extends IOException {
        RenameConflict(Throwable cause){super("publish rename conflict",cause);}
    }
    static final class Row {
        final boolean pending;
        final String name;
        Row(boolean pending,String name){this.pending=pending;this.name=name;}
    }

    final File folder;
    final String id,token,name;
    String uri="";
    long size=-1;
    byte[] hash;

    Publication(File folder,String name) {
        this(folder,UUID.randomUUID().toString(),name);
    }
    private Publication(File folder,String token,String name) {
        this.folder=folder;
        this.id=folder.getName();
        this.token=token;
        this.name=name;
    }
    String marker() {
        int dot=name.lastIndexOf('.');
        String ext=dot<0?"":name.substring(dot);
        return "link-"+token+(ext.matches("\\.[a-zA-Z0-9]{1,12}")?ext:"");
    }
    String candidate(int attempt) {
        if(attempt<=0)return name;
        int dot=name.lastIndexOf('.');
        if(dot<=0)return name+" ("+attempt+")";
        return name.substring(0,dot)+" ("+attempt+")"+name.substring(dot);
    }
    static File journal(File folder){return new File(folder,"publication.v1");}

    private void save() throws IOException {
        File tmp=new File(folder,"publication.tmp");
        try(FileOutputStream file=new FileOutputStream(tmp);
            DataOutputStream out=new DataOutputStream(file)) {
            out.writeUTF("v1");
            out.writeUTF(id);
            out.writeUTF(token);
            out.writeUTF(name);
            out.writeUTF(uri);
            out.writeLong(size);
            if(size>=0)out.write(hash);
            out.flush();
            file.getFD().sync();
        }
        Files.move(tmp.toPath(),journal(folder).toPath(),StandardCopyOption.ATOMIC_MOVE,
            StandardCopyOption.REPLACE_EXISTING);
    }
    static Publication load(File folder) throws IOException {
        try(DataInputStream in=new DataInputStream(new FileInputStream(journal(folder)))) {
            require("v1".equals(in.readUTF()) && folder.getName().equals(in.readUTF()));
            Publication p=new Publication(folder,in.readUTF(),in.readUTF());
            require(UUID.fromString(p.token).toString().equals(p.token));
            p.uri=in.readUTF();
            p.size=in.readLong();
            require(p.size>=-1 && (p.size<0 || !p.uri.isEmpty()));
            if(p.size>=0){p.hash=new byte[32];in.readFully(p.hash);}
            require(in.read()==-1);
            return p;
        }
    }
    static void require(boolean ok) throws IOException {if(!ok)throw new IOException();}
    /**
     * Shared row ownership rule for all MediaStore stores. Pending rows may have a NULL owner
     * after provider rollback, so identity there is the random UUID marker inside our directory;
     * only the owner itself can own a non-pending row, whose name must be a candidate of this task.
     */
    static boolean matchesRow(String ownPackage,String expectedPackage,String relativePath,String expectedDir,
                              String displayName,int isPending,Publication p) {
        if(!expectedDir.equals(relativePath) || displayName==null) return false;
        if(isPending==1) return (ownPackage==null || expectedPackage.equals(ownPackage)) && p.marker().equals(displayName);
        if(isPending!=0 || !expectedPackage.equals(ownPackage)) return false;
        for(int i=0;i<32;i++) if(p.candidate(i).equals(displayName)) return true;
        return false;
    }
    private static MessageDigest digest() {
        try{return MessageDigest.getInstance("SHA-256");}
        catch(NoSuchAlgorithmException e){throw new AssertionError(e);}
    }

    interface PendingCheck { void validate() throws IOException; }

    String create(Store store,Writer writer) throws IOException {
        return create(store,writer,null);
    }

    String create(Store store,Writer writer,PendingCheck check) throws IOException {
        require(!journal(folder).exists());
        save();
        uri=store.insert(this);
        require(uri!=null && !uri.isEmpty());
        save();
        MessageDigest md=digest();
        try {
            try(OutputStream raw=store.output(uri)) {
                require(raw!=null);
                DigestOutputStream out=new DigestOutputStream(raw,md) {
                    @Override public void write(byte[] b,int off,int len) throws IOException {
                        super.write(b,off,len);
                        size+=len;
                    }
                    @Override public void write(int b) throws IOException {super.write(b);size++;}
                };
                size=0;
                writer.write(out);
                out.flush();
                if(check!=null && raw instanceof FileOutputStream)
                    ((FileOutputStream)raw).getFD().sync();
            }
            // The on-disk journal still has size=-1. Recovery must discard an
            // interrupted or unvalidated row, never publish it on restart.
            if(check!=null)check.validate();
        } catch(IOException | RuntimeException writeFailure) {
            // Best-effort removal of this exact pending row immediately (no orphan shell waiting for restart).
            // Only when row still carries our pending marker; never touch a non-pending/renamed row.
            try {
                Row row=store.inspect(this);
                if(row!=null && row.pending) discardOwnPending(store);
            } catch(IOException | RuntimeException uncertain) { /* keep journal for recover() */ }
            throw writeFailure;
        }
        hash=md.digest();
        save();
        try {
            return finish(store,true);
        } catch(RenameConflict conflict) {
            // If the row is still our pending row (e.g. transient UNIQUE conflict on rename), retrying
            // the rename with the next candidate is enough and never re-copies gigabytes of data.
            Row row=null;
            try {row=store.inspect(this);} catch(IOException | RuntimeException ignored){}
            if(row!=null && row.pending) {
                try {return finish(store,false);} catch(IOException | RuntimeException retryFailure) { /* fall through */ }
            }
            if(localSource()==null)throw conflict;
            return recoverPublished(store);
        }
    }
    private String recoverPublished(Store store) throws IOException {
        return rebuild(store);
    }

    private void verify(Store store) throws IOException {
        MessageDigest md=digest();
        long count=0;
        try(InputStream in=store.input(uri)) {
            require(in!=null);
            byte[] buf=new byte[65536];
            for(int n;(n=in.read(buf))!=-1;){
                count+=n;
                require(count<=size);
                md.update(buf,0,n);
            }
        }
        require(count==size && Arrays.equals(hash,md.digest()));
    }

    private String finish(Store store,boolean fresh) throws IOException {
        Row row=store.inspect(this);
        require(row!=null && (!fresh || row.pending));
        if(!fresh)verify(store);
        if(row.pending) {
            store.publish(this);
            row=store.inspect(this);
            require(row!=null && !row.pending);
        }
        return indexAndClear(store,row.name);
    }
    private String indexAndClear(Store store,String rowName) throws IOException {
        require(store.index(uri,rowName));
        store.clean();
        clear();
        return rowName;
    }
    private void discardOwnPending(Store store) {
        try {store.cancelPending(this);} catch(IOException | RuntimeException ignored) {}
    }
    private static boolean matches(File file,long size,byte[] hash) {
        if(!file.isFile() || file.length()!=size)return false;
        try(InputStream in=new FileInputStream(file)) {
            MessageDigest md=digest();
            byte[] buf=new byte[65536];
            for(int n;(n=in.read(buf))!=-1;)md.update(buf,0,n);
            return Arrays.equals(hash,md.digest());
        } catch(IOException e) {
            return false;
        }
    }
    private File localSource() {
        for(String name:new String[]{"joined.mp4","primary"}) {
            File f=new File(folder,name);
            if(matches(f,size,hash))return f;
        }
        return null;
    }
    /** Rewrite verified local bytes into a fresh owned row when publish moved files but failed SQL UNIQUE. */
    private String rebuild(Store store) throws IOException {
        long expectedSize=size;
        byte[] expectedHash=hash;
        File source=localSource();
        require(source!=null);
        Row current=store.identity(this); // provider failure is not proof of absence
        if(current!=null && !current.pending) {
            verify(store);
            return indexAndClear(store,current.name);
        }
        if(current!=null) {
            store.cancelPending(this);
            require(store.identity(this)==null);
        }
        // A crash between insertion and saving its URI must leave a marker-only journal.
        uri="";
        size=-1;
        save();
        String savedUri=store.insert(this);
        require(savedUri!=null && !savedUri.isEmpty());
        uri=savedUri;
        size=-1;
        save(); // persist new pending URI immediately so a mid-write crash can clean this exact row
        MessageDigest md=digest();
        try(OutputStream raw=store.output(uri)) {
            require(raw!=null);
            DigestOutputStream out=new DigestOutputStream(raw,md) {
                @Override public void write(byte[] b,int off,int len) throws IOException {
                    super.write(b,off,len);
                    size+=len;
                }
                @Override public void write(int b) throws IOException {super.write(b);size++;}
            };
            size=0;
            try(InputStream in=new FileInputStream(source)) {
                byte[] buf=new byte[65536];
                for(int n;(n=in.read(buf))!=-1;)out.write(buf,0,n);
            }
            out.flush();
        }
        // The source may have changed between localSource() and copying.
        require(size==expectedSize && Arrays.equals(expectedHash,md.digest()));
        save(); // persist new URI and size before rename so a crash retries this owned row
        try {
            return finish(store,true);
        } catch(IOException failed) {
            // Next rebuild attempt reaps the dangling row recorded in journal (uri) before writing again.
            throw failed;
        }
    }
    private void clear() throws IOException {
        Files.deleteIfExists(new File(folder,"publication.tmp").toPath());
        Files.delete(journal(folder).toPath());
        folder.delete(); // only succeeds when empty
    }
    private void clearMarkers(Store store)throws IOException {
        if(store.markerExists(this)) {
            store.discardMarkers(this);
            require(!store.markerExists(this));
        }
    }

    boolean cancelForDiscard(Store store) {
        try {
            if(uri.isEmpty())clearMarkers(store);
            else {
                Row row=store.identity(this);
                if(row!=null && row.pending) {
                    store.cancelPending(this);
                    require(store.identity(this)==null);
                }
            }
            return true;
        } catch(IOException | RuntimeException uncertain) {
            return false;
        }
    }

    /**
     * User-confirmed escape from a stuck CHECK state, PRESERVING local checkpoint files and task metadata.
     * - Never touches non-pending MediaStore rows.
     * - If recovery can prove the transaction is already saved, completes indexing and reports true (task done).
     * - Only when the journal's own pending row is cancelled (or proven absent) and our pending markers are gone
     *   do we remove the publication journal so the task becomes FREE for normal resume/re-import.
     * - If the row is still unreadable/pending or cannot be proven cleaned, returns false and leaves journal intact.
     */
    static boolean resetForRetry(File folder,Store store) {
        try {
            if(!journal(folder).isFile())return true;
            Publication p=load(folder);

            if(!folder.getName().equals(p.id))return false;
            if(!p.uri.isEmpty()) {
                Row row=store.identity(p);
                if(row!=null) {
                    // Non-pending rows (already published or renamed) are never deleted or disowned here:
                    // leave the journal so normal recover() can index the published output.
                    if(!row.pending)return false;
                    store.cancelPending(p);
                    Row after=store.identity(p);
                    if(after!=null)return false;
                }
            } else {
                p.clearMarkers(store);
            }
            // Only our own pending rows have been reaped (or proven absent). Remove the publication journal
            // and stale publication.tmp ONLY; primary/audio/joined.mp4 and checkpoint/segment files stay intact.
            Files.deleteIfExists(journal(folder).toPath());
            Files.deleteIfExists(new File(folder,"publication.tmp").toPath());
            return !journal(folder).exists();
        } catch(IOException | RuntimeException uncertain) {
            return false;
        }
    }

    static String journalRevision(File folder)throws IOException {
        File file=journal(folder);
        require(file.isFile() && file.length()<=1024*1024);
        return UUID.nameUUIDFromBytes(Files.readAllBytes(file.toPath())).toString();
    }

    /** Explicit confirmation only. Never clean, republish or overwrite either public file. */
    static boolean isolateConflict(File folder,Store store,String expectedReceipt,String token) {
        try {
            require(journalRevision(folder).equals(token) && expectedReceipt!=null &&
                expectedReceipt.equals(store.indexedUri()));
            // Moving private data doesn't need access to either public URI. Never
            // re-open or delete a row whose owner or current name is uncertain.
            String name=store.indexedName();
            require(name!=null && !name.isEmpty() && store.index(expectedReceipt,name));
            require(journalRevision(folder).equals(token));
            File archive=new File(folder.getParentFile(),"conflict-"+UUID.randomUUID());
            require(!archive.exists());
            Files.move(folder.toPath(),archive.toPath(),StandardCopyOption.ATOMIC_MOVE);
            return true;
        } catch(IOException | RuntimeException uncertain) {return false;}
    }

    static State recover(File folder,Store store) {
        try {
            if(!journal(folder).exists())return State.FREE;
            Publication p=load(folder);
            String receipt=store.indexedUri();
            if(receipt!=null) {
                // Only index() writes a file receipt, after publication. A failed commit
                // can still change memory, so require a fresh durable commit before cleanup.
                require(p.size>=0 && receipt.equals(p.uri));
                String name=store.indexedName();
                require(name!=null && !name.isEmpty());
                // A mux source need not match the final digest. Only skip verification
                // when cleanup has already removed all possible source files.
                for(String part:new String[]{"primary","audio","joined.mp4","primary.hls.part"}) {
                    if(Files.notExists(new File(folder,part).toPath()))continue;
                    require(store.receiptPresent());
                    Row row=store.inspect(p);
                    require(row!=null && !row.pending && name.equals(row.name));
                    p.verify(store);
                    break;
                }
                p.indexAndClear(store,name);
                return State.SAVED;
            }
            if(p.size>=0) {
                // Rebuild only when MediaStore no longer serves our original bytes and verified local source exists.
                boolean rowUsable;
                try(InputStream probe=store.input(p.uri)) {
                    rowUsable=probe!=null;
                } catch(IOException | RuntimeException unreadable) {
                    rowUsable=false;
                }
                if(!rowUsable && p.localSource()!=null) {
                    p.rebuild(store);
                    return State.SAVED;
                }
                p.finish(store,false);
                return State.SAVED;
            }
            if(p.uri.isEmpty()) {
                p.clearMarkers(store);
            }
            else {
                Row row=store.identity(p);
                if(row!=null) {
                    require(row.pending);
                    store.cancelPending(p);
                    require(store.identity(p)==null);
                }
            }
            p.clear();
            return State.FREE;
        } catch(IOException | RuntimeException uncertain) {
            return State.CHECK;
        }
    }
}
