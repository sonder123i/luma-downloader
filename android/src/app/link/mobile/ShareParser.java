package app.link.mobile;

import java.net.URI;
import java.net.URLDecoder;
import java.util.*;
import java.util.regex.*;

/** Text-only routing. A result is never a request to start a transfer. */
public final class ShareParser {
    private static final Pattern LINK = Pattern.compile("(?i)https?://[^\\s\\p{Z}<>\"'“”‘’（）【】《》「」，。；：！？、…]+");
    private static final Pattern CODE = Pattern.compile("(?:提取码|访问码)\\s*(?:是\\s*)?[:：]?\\s*[〖【]?([A-Za-z0-9]+)");
    private static final Set<String> SHORT = new HashSet<>(Arrays.asList("b23.tv","bili2233.cn","v.douyin.com",
            "v.kuaishou.com","xhslink.com","www.xhslink.com","xhslink.cn","www.xhslink.cn"));
    public static final class Row {
        public final int line;
        public final String source, url;
        public String password="", code="";
        Row(int n, String s, String u) { line=n; source=s; url=u; }
        static Row issue(int line,String code) {
            Row row=new Row(line,"",""); row.code=code; return row;
        }
        void addCode(String value) {
            if (value.isEmpty() || !code.isEmpty()) return;
            if (!password.isEmpty() && !password.equals(value)) {
                code="conflicting_password"; password="";
            } else password=value;
        }
        boolean cloud() { return source.equals("baidu") || source.equals("quark") || source.equals("pan123"); }
        public boolean downloadable() {
            if (!code.isEmpty() || !source.equals("video") || !url.startsWith("https://")) return false;
            URI u=URI.create(url);
            return u.getRawFragment()==null && u.getRawPath().matches("(?i).+\\.(mp4|m4v|webm|mov|mkv|mp3|m4a|aac|ogg|wav|flac|jpg|jpeg|png|webp|gif)");
        }
    }

    private static String trimTrailingWrapper(String raw) {
        String s=raw;
        while(!s.isEmpty()) {
            char last=s.charAt(s.length()-1);
            if(last==',' || last==';' || last=='.' || last=='!' || last=='?') {
                s=s.substring(0,s.length()-1);
                continue;
            }
            if(last==')') {
                int open=0,close=0;
                for(int i=0;i<s.length();i++) {
                    char ch=s.charAt(i);
                    if(ch=='(')open++; else if(ch==')')close++;
                }
                if(close>open) { s=s.substring(0,s.length()-1); continue; }
            }
            break;
        }
        return s;
    }

    private static Row parseUrl(String text,int line) throws java.io.UnsupportedEncodingException {
        URI u=URI.create(trimTrailingWrapper(text));
        if (u.getHost()==null || u.getRawUserInfo()!=null || u.getPort()>65535 || u.getPort()==0)
            throw new IllegalArgumentException();
        String host=u.getHost().toLowerCase(Locale.ROOT), path=u.getRawPath();
        String scheme=u.getScheme().toLowerCase(Locale.ROOT);
        int port=u.getPort();
        if (port==(scheme.equals("https")?443:80)) port=-1;
        if (port==-1 && SHORT.contains(host) && path.matches("/(?:[a-zA-Z0-9_-]{1,16}/)?[a-zA-Z0-9_-]{1,128}/?"))
            scheme="https";
        String source="video";
        if (port==-1) {
            if (host.equals("pan.baidu.com")) source="baidu";
            if (host.equals("pan.quark.cn")) source="quark";
            if (host.matches("(www\\.)?123pan\\.(cn|com)")) source="pan123";
            if (host.equals("vip.123pan.cn")) source="pan123";
            if (host.matches("mega\\.(nz|io|co\\.nz)")) source="mega";
            if (host.matches("(www\\.)?mypikpak\\.com")) source="pikpak";
            if (host.matches("(www\\.)?dropbox\\.com")) source="dropbox";
        }
        List<String> passwords=new ArrayList<>(), parts=new ArrayList<>();
        if (u.getRawQuery()!=null) {
            for (String part:u.getRawQuery().split("&",-1)) {
                String[] pair=part.split("=",2);
                if (pair.length==2 && (source.equals("baidu") || source.equals("quark") || source.equals("pan123"))
                        && "pwd".equalsIgnoreCase(URLDecoder.decode(pair[0],"UTF-8")))
                    passwords.add(URLDecoder.decode(pair[1],"UTF-8"));
                else parts.add(part);
            }
        }
        String url=scheme+"://"+host+(port<0?"":":"+port)+path+
                (parts.isEmpty()?"":"?"+String.join("&",parts))+(u.getRawFragment()==null?"":"#"+u.getRawFragment());
        Row result=new Row(line,source,url);
        for(String p:passwords) result.addCode(p);
        return result;
    }

    public static List<Row> parse(String input) {
        List<Row> rows=new ArrayList<>();
        if(input==null)return rows;
        Map<String,Row> seen=new HashMap<>();
        Row previous=null;
        String[] lines=input.split("\\r?\\n");
        for(int i=0;i<lines.length;i++) {
            String s=lines[i].trim();
            Matcher marker=CODE.matcher(s);
            if(previous!=null && previous.cloud() && marker.matches()) {
                previous.addCode(marker.group(1)); previous=null; continue;
            }
            previous=null;
            if(s.isEmpty()) continue;
            Matcher links=LINK.matcher(s);
            int count=0, end=0;
            Row current=null;
            while(links.find()) {
                addMarkers(current,s.substring(end,links.start()));
                count++; end=links.end();
                try {
                    Row row=parseUrl(links.group(),i+1);
                    current=seen.get(row.url);
                    if(current==null) {
                        seen.put(row.url,row); rows.add(row); current=row;
                    } else current.addCode(row.password);
                    if(!row.code.isEmpty()) { current.code=row.code; current.password=""; }
                } catch(IllegalArgumentException | java.io.UnsupportedEncodingException e) {
                    rows.add(Row.issue(i+1,"invalid_url")); current=null;
                }
            }
            addMarkers(current,s.substring(end));
            if(count==1) previous=current;
            if(count==0) rows.add(Row.issue(i+1,"no_url"));
        }
        return rows;
    }

    private static void addMarkers(Row row,String suffix) {
        if(row==null || !row.cloud()) return;
        Matcher m=CODE.matcher(suffix);
        while(m.find()) row.addCode(m.group(1));
    }
}
