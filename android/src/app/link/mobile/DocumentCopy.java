package app.link.mobile;

import java.io.*;
import java.net.URI;
import java.util.Locale;

final class DocumentCopy {
    interface Progress {void update(long got,long total)throws IOException;}

    static String safeName(String name) {
        return safeName(name,"document");
    }

    static String safeName(String name,String fallback) {
        String empty=(fallback==null || fallback.isEmpty())?"document":fallback;
        if(name==null)return empty;
        String clean=name.replaceAll("[^\\p{L}\\p{N} ._()-]","_").trim().replaceFirst("^[. ]+","");
        if(clean.isEmpty())return empty;
        int totalCp=clean.codePointCount(0,clean.length());
        if(totalCp>60) {
            int dot=clean.lastIndexOf('.');
            if(dot>0) {
                String ext=clean.substring(dot);
                int extCp=ext.codePointCount(0,ext.length());
                if(extCp>1 && extCp<=12) {
                    String stem=clean.substring(0,dot).replaceFirst("[. ]+$","");
                    int keepCp=Math.max(0,60-extCp);
                    if(keepCp>0 && !stem.isEmpty()) {
                        int endIdx=stem.codePointCount(0,stem.length())>keepCp?stem.offsetByCodePoints(0,keepCp):stem.length();
                        stem=stem.substring(0,endIdx).replaceFirst("[. ]+$","");
                        clean=stem.isEmpty()?empty:stem+ext;
                    } else {
                        clean=ext;
                    }
                }
            }
            if(clean.codePointCount(0,clean.length())>60) {
                clean=clean.substring(0,clean.offsetByCodePoints(0,60));
            }
            clean=clean.replaceFirst("^[. ]+","").trim();
        }
        return clean.isEmpty()?empty:clean;
    }

    static String urlFileName(String url) {
        if(url==null)return "media.bin";
        try {
            URI uri=URI.create(url);
            String path=uri.getPath();
            if(path!=null) {
                int slash=path.lastIndexOf('/');
                String segment=slash>=0?path.substring(slash+1):path;
                if(!segment.isEmpty()) {
                    if(segment.matches("\\.[A-Za-z0-9]{1,8}"))segment="media"+segment;
                    String cleaned=safeName(segment,"");
                    if(!cleaned.isEmpty()) {
                        if(cleaned.startsWith("."))cleaned="media"+cleaned;
                        return cleaned;
                    }
                }
            }
        } catch(IllegalArgumentException ignored){}
        return "media.bin";
    }

    static String biliCoverUrl(String raw) {
        if(raw==null)return "";
        String url=raw.startsWith("http://")?"https://"+raw.substring(7):raw;
        try {
            java.net.URI u=java.net.URI.create(url);
            String host=u.getHost();
            if(!"https".equals(u.getScheme()) || host==null || !host.endsWith(".hdslb.com")
                || u.getUserInfo()!=null || u.getPort()!=-1 || u.getFragment()!=null
                || !u.getPath().toLowerCase(java.util.Locale.ROOT).matches(".+[.](jpe?g|png|webp)"))return "";
            return url;
        } catch(IllegalArgumentException bad){return "";}
    }

    static String biliPartFileName(String title,String bv,int partNumber,int quality) {
        String suffix=bv+"-P"+partNumber+"-"+quality+".mp4";
        if(title==null || title.trim().isEmpty())return safeName(suffix,"video.mp4");
        String cleanTitle=title.replaceAll("[^\\p{L}\\p{N} ._()-]","_").trim().replaceAll("_+","_")
            .replaceFirst("^[._ ]+","").replaceFirst("[._ ]+$","");
        if(cleanTitle.isEmpty())return safeName(suffix,"video.mp4");
        String tail="-"+suffix;
        int availCp=60-tail.codePointCount(0,tail.length());
        if(availCp<4)return safeName(suffix,"video.mp4");
        if(cleanTitle.codePointCount(0,cleanTitle.length())>availCp) {
            cleanTitle=cleanTitle.substring(0,cleanTitle.offsetByCodePoints(0,availCp)).replaceFirst("[._ ]+$","");
        }
        if(cleanTitle.isEmpty())return safeName(suffix,"video.mp4");
        return safeName(cleanTitle+tail,"video.mp4");
    }

    static void copy(InputStream in,OutputStream out,long size,Progress progress)throws IOException {
        if(in==null)throw new IOException();
        byte[] buffer=new byte[65536];
        long got=0;
        progress.update(0,size);
        for(int n;(n=in.read(buffer))!=-1;) {
            got+=n;
            if(size>=0 && got>size)throw new IOException();
            progress.update(got,size);
            out.write(buffer,0,n);
        }
        if(size>=0 && got!=size)throw new EOFException();
    }
}
