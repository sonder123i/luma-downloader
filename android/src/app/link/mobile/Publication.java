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
        void cancelPending(Publication p) throws IOException;
        void publish(Publication p) throws IOException;
        boolean index(String uri,String displayName) throws IOException;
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
    private static MessageDigest digest() {
        try{return MessageDigest.getInstance("SHA-256");}
        catch(NoSuchAlgorithmException e){throw new AssertionError(e);}
    }

    String create(Store store,Writer writer) throws IOException {
        require(!journal(folder).exists());
        save();
        uri=store.insert(this);
        require(uri!=null && !uri.isEmpty());
        save();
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
            writer.write(out);
            out.flush();
        }
        hash=md.digest();
        save();
        try {
            return finish(store,true);
        } catch(RenameConflict conflict) {
            if(localSource()==null)throw conflict;
            return recoverPublished(store);
        }
    }
    private String recoverPublished(Store store) throws IOException {
        IOException last=null;
        for(int attempt=0;attempt<4;attempt++) {
            try {
                return rebuild(store);
            } catch(IOException failed) {
                last=failed;
            }
        }
        throw last;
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
        File source=localSource();
        require(source!=null);
        Row current=null;
        try {current=store.inspect(this);} catch(IOException | RuntimeException brokenRow) {current=null;}
        if(current!=null && !current.pending) {
            verify(store);
            return indexAndClear(store,current.name);
        }
        String brokenUri=uri;
        discardOwnPending(store);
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
        hash=md.digest();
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
    static State recover(File folder,Store store) {
        try {
            if(!journal(folder).exists())return State.FREE;
            Publication p=load(folder);
            if(p.size>=0) {
                // Rebuild only when MediaStore no longer serves our original bytes and verified local source exists.
                boolean rowUsable;
                try {
                    rowUsable=store.input(p.uri)!=null;
                } catch(IOException | RuntimeException unreadable) {
                    rowUsable=false;
                }
                if(!rowUsable && p.localSource()!=null) {
                    IOException last=null;
                    for(int attempt=0;attempt<4;attempt++) {
                        try {
                            p.rebuild(store);
                            return State.SAVED;
                        } catch(IOException failed) {
                            last=failed;
                        }
                    }
                    throw last;
                }
                p.finish(store,false);
                return State.SAVED;
            }
            if(p.uri.isEmpty())require(!store.markerExists(p));
            else {
                Row row=store.inspect(p);
                if(row!=null) {
                    require(row.pending);
                    store.cancelPending(p);
                }
            }
            p.clear();
            return State.FREE;
        } catch(IOException | RuntimeException uncertain) {
            return State.CHECK;
        }
    }
}
