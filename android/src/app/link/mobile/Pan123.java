package app.link.mobile;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import org.json.*;

final class Pan123 implements AutoCloseable {
    interface Transport { HttpURLConnection open(URI uri)throws IOException; }
    private final Transport transport;
    private volatile String token;
    private volatile HttpURLConnection current;
    Pan123(String raw)throws IOException {this(raw,uri->PublicMedia.connect(uri,null));}
    Pan123(String raw,Transport transport)throws IOException {
        String value=raw.trim().replaceFirst("(?i)^Bearer +","");
        if(!value.matches("[a-zA-Z0-9._~+/=-]{16,8192}"))
            throw new PublicMedia.Problem("请填写有效的开放平台访问令牌。");
        this.transport=transport;
        token=value;
    }
    public void close() {
        token=null;
        HttpURLConnection c=current;
        if(c!=null)c.disconnect();
    }
    static class Authorization extends IOException {}
    static IOException error(int code) {
        if(code==401 || code==403)return new Authorization();
        if(code==429)return new PublicMedia.Problem("操作频繁，请稍后重试。");
        if(code==5113)return new PublicMedia.Problem("当前下载额度不足。");
        return new PublicMedia.Problem("123 云盘请求失败（"+code+"），请检查授权与文件状态。");
    }
    private JSONObject get(String path)throws Exception {
        HttpURLConnection c=transport.open(URI.create("https://open-api.123pan.com/api/"+path));
        current=c;
        try {
            String credential=token;
            if(credential==null || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
            c.setInstanceFollowRedirects(false);
            c.setUseCaches(false);
            c.setRequestProperty("Platform","open_platform");
            c.setRequestProperty("Authorization","Bearer "+credential);
            int status=c.getResponseCode();
            if(status!=200)throw error(status);
            try(InputStream in=c.getInputStream();ByteArrayOutputStream out=new ByteArrayOutputStream()) {
                byte[] bytes=new byte[8192];
                for(int n;(n=in.read(bytes))!=-1;) {
                    if(token==null || Thread.currentThread().isInterrupted())throw new InterruptedIOException();
                    if(out.size()+n>1048576)throw new IOException();
                    out.write(bytes,0,n);
                }
                JSONObject body=new JSONObject(new String(out.toByteArray(),StandardCharsets.UTF_8));
                int code=body.getInt("code");
                if(code!=0)throw error(code);
                return body.getJSONObject("data");
            }
        } finally {if(current==c)current=null;c.disconnect();}
    }
    static final class Entry {
        final long id,size;
        final String name,etag;
        final boolean directory;
        Entry(JSONObject item)throws JSONException {
            id=item.getLong("fileId");
            name=DocumentCopy.safeName(item.getString("filename"));
            directory=item.getInt("type")==1;
            size=directory?0:item.getLong("size");
            etag=item.optString("etag","");
            if(id<=0 || size<0)throw new JSONException("invalid entry");
        }
    }
    static final class Page {
        final List<Entry> files=new ArrayList<>();
        final long next;
        Page(JSONObject data,long cursor)throws JSONException {
            JSONArray list=data.getJSONArray("fileList");
            for(int i=0;i<list.length();i++) {
                JSONObject item=list.getJSONObject(i);
                if(item.optInt("trashed",0)==0 && (item.getInt("type")==0 || item.getInt("type")==1))
                    files.add(new Entry(item));
            }
            long n=data.optLong("lastFileId",-1);
            next=n>0 && n!=cursor?n:-1;
        }
    }
    Page list(long parent,long cursor)throws Exception {
        return new Page(get("v2/file/list?parentFileId="+parent+"&limit=30&lastFileId="+cursor),cursor);
    }
    String link(long id)throws Exception {
        String raw=get("v1/file/download_info?fileId="+id).getString("downloadUrl");
        URI uri=new URI(raw);
        if(!"https".equals(uri.getScheme()) || uri.getHost()==null || uri.getRawUserInfo()!=null
            || uri.getFragment()!=null)throw new PublicMedia.Problem("未获得安全下载地址，请稍后重试。");
        return raw;
    }
}
