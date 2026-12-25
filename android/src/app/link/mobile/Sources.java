package app.link.mobile;

import java.net.URI;
import java.util.*;
import java.util.regex.*;

final class Sources {
    static final Pattern VIDEO=Pattern.compile("/video/(BV[A-Za-z0-9]{10}|av[0-9]{1,18})/?");
    static boolean bili(URI u) {
        return u.getHost()!=null && u.getHost().matches("((www|m)\\.)?bilibili\\.com|b23\\.tv|bili2233\\.cn")
            && u.getPort()==-1 && u.getRawUserInfo()==null;
    }
    static int page(URI uri) {
        int p=0;
        if(uri.getRawQuery()!=null) for(String v:uri.getRawQuery().split("&")) {
            String k=v.split("=",2)[0];
            if(k.contains("%")) throw new IllegalArgumentException();
            if(!k.equals("p")) continue;
            if(p!=0 || !v.matches("p=[1-9][0-9]{0,5}")) throw new IllegalArgumentException();
            p=Integer.parseInt(v.substring(2));
        }
        return p==0?1:p;
    }
    static boolean trusted(URI u,String domain) {
        String host=u.getHost();
        return "https".equals(u.getScheme()) && host!=null && (host.equals(domain)||host.endsWith("."+domain))
            && u.getRawUserInfo()==null && u.getPort()==-1 && u.getRawFragment()==null;
    }
    /** Allows official Bilibili CDN domains (including mcdn.bilivideo.cn on high HTTPS ports). */
    static boolean trustedBiliCdn(URI u) {
        if(u==null)return false;
        String host=u.getHost();
        int port=u.getPort();
        boolean validPort=port==-1 || port==443 || (port>=1024 && port<=65535);
        return "https".equalsIgnoreCase(u.getScheme()) && host!=null
            && (host.equals("bilivideo.com") || host.endsWith(".bilivideo.com")
                || host.equals("bilivideo.cn") || host.endsWith(".bilivideo.cn"))
            && u.getRawUserInfo()==null && validPort && u.getRawFragment()==null;
    }
    static boolean direct123(String input) {
        URI u=URI.create(input);
        return trusted(u,"vip.123pan.cn") && "vip.123pan.cn".equals(u.getHost())
            && u.getPath().matches("/[0-9]+/(?:[^/]+/)*[^/]+")
            && Collections.disjoint(Arrays.asList(u.getPath().split("/")),Arrays.asList(".",".."))
            && u.getPath().equals(u.normalize().getPath()) && !u.getPath().contains("\\");
    }
    static boolean share(String input) {
        URI u=URI.create(input);
        if(!"https".equals(u.getScheme()) || u.getRawUserInfo()!=null || u.getPort()!=-1) return false;
        String h=u.getHost();
        return h!=null && h.matches("pan\\.baidu\\.com|pan\\.quark\\.cn|(?:www\\.)?123pan\\.(?:com|cn)")
                && u.getRawPath().matches("/s/[a-zA-Z0-9_-]+/?");
    }
    static String dropbox(String input) {
        URI u=URI.create(input);
        if(!trusted(u,"dropbox.com") || !u.getHost().matches("(www\\.)?dropbox\\.com")
                || !u.getRawPath().matches("/(s|scl/fi)/[a-zA-Z0-9_-]+/[^/]+")
                || u.getPath().split("/",-1).length!=u.getRawPath().split("/",-1).length) return null;
        List<String> params=new ArrayList<>();
        if(u.getRawQuery()!=null) for(String param:u.getRawQuery().split("&")) {
            String key=param.split("=",2)[0];
            if(!key.matches("[a-zA-Z0-9_-]+")) return null;
            if(!key.equalsIgnoreCase("dl") && !key.equalsIgnoreCase("raw")) params.add(param);
        }
        params.add("dl=1");
        return "https://"+u.getHost()+u.getRawPath()+"?"+String.join("&",params);
    }
}
