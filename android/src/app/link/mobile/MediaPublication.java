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
    private static final String DIR=Environment.DIRECTORY_DOWNLOADS+"/Link/";
    private static final Uri DOWNLOADS=MediaStore.Downloads.EXTERNAL_CONTENT_URI;
    private final ContentResolver resolver;
    private final SharedPreferences prefs;
    private final String owner,id;
    final File folder;

    MediaPublication(Context context,String id) {
        resolver=context.getContentResolver();
        owner=context.getPackageName();
        prefs=context.getSharedPreferences(TransferService.STORE,Context.MODE_PRIVATE);
        this.id=id;
        folder=new File(context.getFilesDir(),"transfers/"+id);
    }

    private static Uri target(String raw)throws IOException {
        Uri uri=Uri.parse(raw);
        long row=ContentUris.parseId(uri);
        Uri primary=MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY);
        require(row>0 && (ContentUris.withAppendedId(DOWNLOADS,row).equals(uri)
            || ContentUris.withAppendedId(primary,row).equals(uri)));
        return uri;
    }

    @Override public boolean markerExists(Publication p)throws IOException {
        try(Cursor c=resolver.query(MediaStore.setIncludePending(DOWNLOADS),
                new String[]{MediaColumns._ID},MediaColumns.DISPLAY_NAME+" LIKE ?",
                new String[]{"link-"+p.token+"%"},null)) {
            require(c!=null);
            return c.moveToFirst();
        }
    }

    private static void setMime(ContentValues values,Publication p) {
        int dot=p.name.lastIndexOf('.');
        String ext=dot<0?"":p.name.substring(dot+1).toLowerCase(Locale.ROOT);
        String type="cbz".equals(ext)?"application/vnd.comicbook+zip":"epub".equals(ext)?"application/epub+zip":MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext);
        values.put(MediaColumns.MIME_TYPE,type==null?"application/octet-stream":type);
    }

    @Override public String insert(Publication p)throws IOException {
        ContentValues values=new ContentValues();
        values.put(MediaColumns.DISPLAY_NAME,p.marker());
        values.put(MediaColumns.RELATIVE_PATH,DIR);
        setMime(values,p);
        values.put(MediaColumns.IS_PENDING,1);
        Uri uri=resolver.insert(DOWNLOADS,values);
        require(uri!=null);
        return target(uri.toString()).toString();
    }

    @Override public OutputStream output(String uri)throws IOException {
        return resolver.openOutputStream(target(uri));
    }
    @Override public InputStream input(String uri)throws IOException {
        return resolver.openInputStream(target(uri));
    }

    private static boolean isFinalName(Publication p,String display) {
        for(int i=0;i<32;i++)if(p.candidate(i).equals(display))return true;
        return false;
    }

    @Override public Publication.Row inspect(Publication p)throws IOException {
        String[] keys={MediaColumns.OWNER_PACKAGE_NAME,MediaColumns.RELATIVE_PATH,
            MediaColumns.DISPLAY_NAME,MediaColumns.IS_PENDING};
        try(Cursor c=resolver.query(MediaStore.setIncludePending(target(p.uri)),keys,null,null,null)) {
            require(c!=null);
            if(!c.moveToFirst())return null;
            require(DIR.equals(c.getString(1)) && !c.isNull(2)
                && !c.isNull(3) && c.getCount()==1);
            String display=c.getString(2);
            boolean pending=c.getInt(3)==1;
            String rowOwner=c.getString(0);
            require(pending
                ?owner.equals(rowOwner) && p.marker().equals(display)
                :owner.equals(rowOwner) && isFinalName(p,display));
            if(p.size>=0) {
                try(ParcelFileDescriptor fd=resolver.openFileDescriptor(target(p.uri),"r")) {
                    require(fd!=null && fd.getStatSize()==p.size);
                }
            }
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
        resolver.delete(target(p.uri),ONLY_PENDING,expected(p));
        try(Cursor c=resolver.query(MediaStore.setIncludePending(target(p.uri)),
                new String[]{MediaColumns.IS_PENDING},null,null,null)) {
            require(c==null || !c.moveToFirst() || c.getInt(0)!=1);
        }
    }

    // Avoid both visible MediaStore display names and physical files already present in Download/Link.
    private boolean nameTaken(String candidate) throws IOException {
        File dir=Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
        if(new File(new File(dir,"Link"),candidate).exists())return true;
        try(Cursor c=resolver.query(MediaStore.setIncludePending(DOWNLOADS),
                new String[]{MediaColumns._ID},MediaColumns.DISPLAY_NAME+"=?",new String[]{candidate},null)) {
            require(c!=null);
            return c.getCount()>0;
        }
    }

    @Override public void publish(Publication p)throws IOException {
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

    @Override public boolean index(String uri,String displayName) {
        String previous=prefs.getString(id+".file",null);
        if(previous!=null && !uri.equals(previous))return false;
        // Force a different generation on every retry, even after commit(false).
        if(!prefs.edit().putString(id+".receipt",UUID.randomUUID().toString())
                .putString(id+".name",displayName).putString(id,"已完成 · Download / Link")
                .putString(id+".file",uri).commit())return false;
        SharedPreferences.Editor editor=prefs.edit();
        for(String key:TaskIndex.finished(id))editor.remove(key);
        return editor.commit();
    }

    /** Best effort cleanup of an own pending row during user discard; never touches non-pending rows. */
    boolean cancelForDiscard() {
        if(!Publication.journal(folder).exists())return true;
        Publication p;
        try {
            p=Publication.load(folder);
        } catch(IOException | RuntimeException invalid) {
            return false;
        }
        if(!p.folder.getName().equals(id))return false;
        try {cancelPending(p);} catch(IOException | RuntimeException ignored) {}
        return true;
    }

    @Override public void clean()throws IOException {
        for(String part:new String[]{"primary","audio","joined.mp4"}) {
            Files.deleteIfExists(new File(folder,part+".checkpoint").toPath());
            Files.deleteIfExists(new File(folder,part).toPath());
        }
    }

    Publication.State reconcile() {
        Publication.State result=Publication.recover(folder,this);
        if(result!=Publication.State.FREE)return result;
        return prefs.contains(id+".file")?Publication.State.SAVED:Publication.State.FREE;
    }
}
