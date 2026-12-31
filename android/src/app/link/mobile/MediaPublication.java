package app.link.mobile;

import android.content.*;
import android.database.Cursor;
import android.net.Uri;
import android.os.Environment;
import android.os.ParcelFileDescriptor;
import android.provider.MediaStore;
import android.provider.MediaStore.MediaColumns;
import android.webkit.MimeTypeMap;
import java.io.*;
import java.nio.file.Files;
import java.util.*;

import static app.link.mobile.Publication.require;

/** MediaStore adapter. The journal survives a failed in-memory preference edit. */
final class MediaPublication implements Publication.Store {
    private static final String DIR="Download/Link/";
    private static Uri downloadsUri(){return MediaStore.Downloads.EXTERNAL_CONTENT_URI;}
    private final ContentResolver resolver;
    private final SharedPreferences prefs;
    private final PublicationStoreSupport.Backend backend;
    private final String owner,id;
    final File folder;

    MediaPublication(Context context,String id) {
        resolver=context.getContentResolver();
        owner=context.getPackageName();
        prefs=context.getSharedPreferences(PublicationStoreSupport.MEDIA_PREFS,Context.MODE_PRIVATE);
        backend=null;
        this.id=id;
        folder=new File(context.getFilesDir(),"transfers/"+id);
    }

    MediaPublication(File folder,String id,String owner,PublicationStoreSupport.Backend backend) {
        this.resolver=null;
        this.prefs=null;
        this.backend=backend;
        this.owner=owner;
        this.id=id;
        this.folder=folder;
    }

    private static Uri target(String raw)throws IOException {
        Uri uri=Uri.parse(raw);
        long row=ContentUris.parseId(uri);
        Uri downloads=downloadsUri();
        Uri primary=MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY);
        require(row>0 && (ContentUris.withAppendedId(downloads,row).equals(uri)
            || ContentUris.withAppendedId(primary,row).equals(uri)));
        return uri;
    }

    private static final String MARKER_WHERE=MediaColumns.DISPLAY_NAME+" LIKE ? AND "+
        MediaColumns.RELATIVE_PATH+"=? AND "+MediaColumns.IS_PENDING+"=1 AND ("+
        MediaColumns.OWNER_PACKAGE_NAME+"=? OR "+MediaColumns.OWNER_PACKAGE_NAME+" IS NULL)";

    private String[] markerArgs(Publication p){return new String[]{"link-"+p.token+"%",DIR,owner};}

    @Override public boolean markerExists(Publication p)throws IOException {
        if(backend!=null)return backend.markerExists(p);
        try(Cursor c=resolver.query(MediaStore.setIncludePending(downloadsUri()),
                new String[]{MediaColumns._ID},MARKER_WHERE,markerArgs(p),null)) {
            require(c!=null);
            return c.moveToFirst();
        }
    }

    @Override public void discardMarkers(Publication p)throws IOException {
        if(backend!=null){backend.discardMarkers(p);return;}
        resolver.delete(downloadsUri(),MARKER_WHERE,markerArgs(p));
    }

    private static void setMime(ContentValues values,Publication p) {
        int dot=p.name.lastIndexOf('.');
        String ext=dot<0?"":p.name.substring(dot+1).toLowerCase(Locale.ROOT);
        String type="cbz".equals(ext)?"application/vnd.comicbook+zip":"epub".equals(ext)?"application/epub+zip":MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext);
        values.put(MediaColumns.MIME_TYPE,type==null?"application/octet-stream":type);
    }

    @Override public String insert(Publication p)throws IOException {
        if(backend!=null)return backend.insert(p);
        ContentValues values=new ContentValues();
        values.put(MediaColumns.DISPLAY_NAME,p.marker());
        values.put(MediaColumns.RELATIVE_PATH,DIR);
        setMime(values,p);
        values.put(MediaColumns.IS_PENDING,1);
        Uri uri=resolver.insert(downloadsUri(),values);
        require(uri!=null);
        return target(uri.toString()).toString();
    }

    @Override public OutputStream output(String uri)throws IOException {
        if(backend!=null)return backend.output(uri);
        return resolver.openOutputStream(target(uri));
    }
    @Override public InputStream input(String uri)throws IOException {
        if(backend!=null)return backend.input(uri);
        return resolver.openInputStream(target(uri));
    }

    void validateMux(Publication p,File video,File audio,long[] expected)throws IOException {
        require(p.size==expected[2] && p.size>=64);
        try(ParcelFileDescriptor file=resolver.openFileDescriptor(target(p.uri),"r")) {
            require(file!=null && file.getStatSize()==p.size);
            byte[] head=new byte[64];
            try {
                require(android.system.Os.pread(file.getFileDescriptor(),head,0,head.length,0)==head.length);
                require(".mp4".equals(CnMediaGuard.verifyHeader(head,head.length,p.size,"video/")));
            } catch(android.system.ErrnoException | CnMediaModels.CnMediaError invalid) {
                throw new IOException("Invalid pending MP4",invalid);
            }
            TrackMerger.validate(video,audio,file.getFileDescriptor(),expected);
        }
    }

    private boolean matchesRow(String rowOwner,int pendingFlag,String display,Publication p) {
        return Publication.matchesRow(rowOwner,owner,DIR,DIR,display,pendingFlag,p);
    }
    private static boolean isFinalName(Publication p,String display) {
        for(int i=0;i<32;i++)if(p.candidate(i).equals(display))return true;
        return false;
    }

    @Override public Publication.Row inspect(Publication p)throws IOException {
        if(backend!=null)return backend.inspect(p);
        Publication.Row row=identity(p);
        if(row!=null && p.size>=0) {
            try(ParcelFileDescriptor fd=resolver.openFileDescriptor(target(p.uri),"r")) {
                require(fd!=null && fd.getStatSize()==p.size);
            }
        }
        return row;
    }
    @Override public Publication.Row identity(Publication p)throws IOException {
        if(backend!=null)return backend.identity(p);
        String[] keys={MediaColumns.OWNER_PACKAGE_NAME,MediaColumns.RELATIVE_PATH,
            MediaColumns.DISPLAY_NAME,MediaColumns.IS_PENDING};
        try(Cursor c=resolver.query(MediaStore.setIncludePending(target(p.uri)),keys,null,null,null)) {
            require(c!=null);
            if(!c.moveToFirst())return null;
            require(DIR.equals(c.getString(1)) && !c.isNull(2)
                && !c.isNull(3) && c.getCount()==1);
            String display=c.getString(2);
            int pendingFlag=c.isNull(3)?-1:c.getInt(3);
            String rowOwner=c.getString(0);
            require(matchesRow(rowOwner,pendingFlag,display,p));
            boolean pending=pendingFlag==1;
            return new Publication.Row(pending,display);
        }
    }

    // Marker includes a random UUID and IS_PENDING=1, so owner NULL rows left by provider rollback match only us.
    // Marker carries a random UUID, so IS_PENDING=1 + marker match is safe even if provider cleared owner to NULL.
    private static final String ONLY_PENDING=MediaColumns.IS_PENDING+"=1 AND ("+
        MediaColumns.OWNER_PACKAGE_NAME+"=? OR "+MediaColumns.OWNER_PACKAGE_NAME+" IS NULL) AND "+
        MediaColumns.DISPLAY_NAME+"=? AND "+MediaColumns.RELATIVE_PATH+"=?";
    private String[] expected(Publication p){return new String[]{owner,p.marker(),DIR};}

    @Override public void cancelPending(Publication p)throws IOException {
        if(backend!=null){backend.cancelPending(p);return;}
        resolver.delete(target(p.uri),ONLY_PENDING,expected(p));
        try(Cursor c=resolver.query(MediaStore.setIncludePending(target(p.uri)),
                new String[]{MediaColumns.IS_PENDING},null,null,null)) {
            require(c!=null && !c.moveToFirst());
        }
    }

    // Avoid both visible MediaStore display names and physical files already present in Download/Link.
    private boolean nameTaken(String candidate) throws IOException {
        File dir=Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
        if(new File(new File(dir,"Link"),candidate).exists())return true;
        try(Cursor c=resolver.query(MediaStore.setIncludePending(downloadsUri()),
                new String[]{MediaColumns._ID},MediaColumns.DISPLAY_NAME+"=? AND "+MediaColumns.RELATIVE_PATH+"=?",
                new String[]{candidate,DIR},null)) {
            require(c!=null);
            return c.getCount()>0;
        }
    }

    @Override public void publish(Publication p)throws IOException {
        if(backend!=null){backend.publish(p);return;}
        for(int attempt=0;attempt<32;attempt++) {
            String candidate=p.candidate(attempt);
            if(nameTaken(candidate))continue;
            ContentValues values=new ContentValues();
            values.put(MediaColumns.DISPLAY_NAME,candidate);
            setMime(values,p);
            values.put(MediaColumns.IS_PENDING,0);
            try {
                if(resolver.update(target(p.uri),values,ONLY_PENDING,expected(p))==1)return;
            } catch(RuntimeException e) {
                // Never update the same pending row twice: MediaProvider may already have moved the bytes.
                throw new Publication.RenameConflict(e);
            }
            throw new IOException("publish update count 0");
        }
        throw new IOException("publish rename exhausted");
    }

    @Override public String indexedUri(){
        return backend!=null?backend.getString(id+".file"):prefs.getString(id+".file",null);
    }
    @Override public String indexedName(){
        return backend!=null?backend.getString(id+".name"):prefs.getString(id+".name",null);
    }
    @Override public boolean index(String uri,String displayName) {
        String previous=indexedUri();
        if(!PublicationStoreSupport.canCommitReceipt(previous,uri))return false;
        if(backend!=null) {
            Map<String,String> puts=new LinkedHashMap<>();
            puts.put(id+".receipt",UUID.randomUUID().toString());
            puts.put(id+".name",displayName);
            puts.put(id,"已完成 · Download / Link");
            puts.put(id+".file",uri);
            return backend.commitStrings(puts,TaskIndex.finished(id));
        }
        // Force a different generation on every retry, even after commit(false).
        if(!prefs.edit().putString(id+".receipt",UUID.randomUUID().toString())
                .putString(id+".name",displayName).putString(id,"已完成 · Download / Link")
                .putString(id+".file",uri).commit())return false;
        SharedPreferences.Editor editor=prefs.edit();
        for(String key:TaskIndex.finished(id))editor.remove(key);
        return editor.commit();
    }

    /** Keep the journal for retry if pending cleanup cannot be verified. */
    boolean cancelForDiscard() {
        if(!Publication.journal(folder).exists())return true;
        Publication p;
        try {
            p=Publication.load(folder);
        } catch(IOException | RuntimeException invalid) {
            return false;
        }
        if(!p.folder.getName().equals(id))return false;
        return p.cancelForDiscard(this);
    }

    @Override public void clean()throws IOException {
        Files.deleteIfExists(new File(folder,"primary.hls.log").toPath());
        Files.deleteIfExists(new File(folder,"primary.hls.part").toPath());
        for(String part:new String[]{"primary","audio","joined.mp4"}) {
            File base=new File(folder,part);
            Files.deleteIfExists(new File(folder,part+".checkpoint").toPath());
            Files.deleteIfExists(new File(folder,part+".checkpoint.tmp").toPath());
            Files.deleteIfExists(new File(folder,part+".gen-meta").toPath());
            Files.deleteIfExists(base.toPath());
            SegmentedRangeDownloader.clearSegmentMeta(base);
        }
    }

    Publication.State reconcile() {
        Publication.State result=Publication.recover(folder,this);
        if(result!=Publication.State.FREE)return result;
        return indexedUri()!=null?Publication.State.SAVED:Publication.State.FREE;
    }

    @Override public boolean receiptPresent() {
        return receiptStatus()==PublicationStoreSupport.ReceiptStatus.PRESENT;
    }

    PublicationStoreSupport.ReceiptStatus receiptStatus() {
        String uri=indexedUri();
        if(uri==null || uri.isEmpty())return PublicationStoreSupport.ReceiptStatus.UNPUBLISHED;
        if(backend!=null)return backend.queryPublishedStatus(uri);
        try(Cursor c=resolver.query(MediaStore.setIncludePending(target(uri)),
                new String[]{MediaColumns.IS_PENDING},null,null,null)) {
            if(c==null)return PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
            if(!c.moveToFirst())return PublicationStoreSupport.ReceiptStatus.MISSING_AFTER_PUBLISH;
            if(c.getColumnCount()!=1 || c.isNull(0) || c.getInt(0)!=0)
                return PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
            return PublicationStoreSupport.ReceiptStatus.PRESENT;
        } catch(IOException | RuntimeException unavailable) {
            return PublicationStoreSupport.ReceiptStatus.UNAVAILABLE;
        }
    }
}
