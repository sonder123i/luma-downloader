package app.link.mobile;

import java.net.URI;
import java.util.*;
import java.util.regex.*;

final class Sources {
    static final Pattern VIDEO=Pattern.compile("/video/(BV[A-Za-z0-9]{10}|av[0-9]{1,18})/?");
    static final Pattern CN_SHORT_PATH=Pattern.compile("/[A-Za-z0-9_-]{1,64}(?:/[A-Za-z0-9_-]{1,64})?/?");
    static final Pattern DOUYIN_PATH=Pattern.compile("/(?:share/)?(?:video|note|slides)/[1-9][0-9]{0,24}/?");
    static final Pattern XHS_PATH=Pattern.compile("/(?:explore|discovery/item)/[0-9a-f]{24}/?");
    static final Pattern KUAISHOU_VIDEO_PATH=Pattern.compile("/short-video/[A-Za-z0-9_-]{1,128}/?");
    static final Pattern KUAISHOU_PHOTO_PATH=Pattern.compile("/fw/photo/[A-Za-z0-9_-]{1,128}/?");

    /** Pure-local recognition for Douyin/Xiaohongshu/Kuaishou posts and short links. Returns site key or null. */
    static String cnAuthor(URI u) {
        if (u == null || !"https".equalsIgnoreCase(u.getScheme()) || u.getHost() == null
                || u.getRawUserInfo() != null || u.getPort() != -1 && u.getPort() != 443) return null;
        String host = u.getHost().toLowerCase(Locale.ROOT);
        String path = u.getRawPath();
        if (host.equals("www.douyin.com") && path.matches("/user/[a-zA-Z0-9_-]{6,128}/?")
                && (u.getRawQuery() == null || !u.getRawQuery().contains("modal_id="))) return "douyin";
        if (host.equals("www.xiaohongshu.com") && path.matches("/user/profile/[a-fA-F0-9]{24}/?")) return "xiaohongshu";
        if (host.equals("www.kuaishou.com") && path.matches("/profile/[a-zA-Z0-9_-]{1,128}/?")) return "kuaishou";
        return null;
    }

    static String cnMedia(URI u) {
        if(u==null || u.getHost()==null || u.getRawUserInfo()!=null) return null;
        int port=u.getPort();
        String scheme=u.getScheme()==null?"":u.getScheme().toLowerCase(Locale.ROOT);
        if(port!=-1 && port!=("https".equals(scheme)?443:80)) return null;
        String host=u.getHost().toLowerCase(Locale.ROOT);
        String path=u.getRawPath()==null?"/":u.getRawPath();
        if(("https".equals(scheme)||"http".equals(scheme)) && CN_SHORT_PATH.matcher(path).matches()) {
            if(host.equals("v.douyin.com")) return "douyin";
            if(host.equals("v.kuaishou.com")) return "kuaishou";
            if(host.equals("xhslink.com")||host.equals("www.xhslink.com")
                    ||host.equals("xhslink.cn")||host.equals("www.xhslink.cn")) return "xiaohongshu";
        }
        if(!"https".equals(scheme)) return null;
        if(host.equals("douyin.com")||host.equals("www.douyin.com")||host.equals("m.douyin.com")
                ||host.equals("iesdouyin.com")||host.equals("www.iesdouyin.com")) {
            if(DOUYIN_PATH.matcher(path).matches()) return "douyin";
            if((path.equals("/discover")||path.equals("/discover/")) && !host.equals("iesdouyin.com")) {
                String q=u.getRawQuery();
                if(q!=null && q.matches("(?:.*&)?modal_id=[1-9][0-9]{0,24}(?:&.*)?")) return "douyin";
            }
            return null;
        }
        if(host.equals("xiaohongshu.com")||host.equals("www.xiaohongshu.com")||host.equals("m.xiaohongshu.com")) {
            return XHS_PATH.matcher(path).matches()?"xiaohongshu":null;
        }
        if(host.equals("kuaishou.com")||host.equals("www.kuaishou.com")) {
            return KUAISHOU_VIDEO_PATH.matcher(path).matches()?"kuaishou":null;
        }
        if(host.equals("m.gifshow.com")||host.equals("c.kuaishou.com")
                ||host.equals("v.m.kuaishou.com")||host.equals("v.m.chenzhongtech.com")
                ||host.endsWith(".m.chenzhongtech.com")) {
            return KUAISHOU_PHOTO_PATH.matcher(path).matches()?"kuaishou":null;
        }
        return null;
    }
    static boolean bili(URI u) {
        if(u==null || u.getHost()==null || u.getRawUserInfo()!=null) return false;
        String scheme=u.getScheme()==null?"":u.getScheme().toLowerCase(Locale.ROOT);
        if(!"https".equals(scheme) && !"http".equals(scheme)) return false;
        if(u.getPort()!=-1) return false;
        String h=u.getHost().toLowerCase(Locale.ROOT);
        return h.matches("((www|m)\\.)?bilibili\\.com|b23\\.tv|bili2233\\.cn|space\\.bilibili\\.com");
    }

    // -----------------------------------------------------------------------
    // Local list/opus/series route recognition kept pure-JDK so lightweight
    // LinkPlanner compile suites do not need parser/network classes.
    // -----------------------------------------------------------------------
    private static final Set<String> OPUS_HOSTS = setOfStrings(
            "bilibili.com", "www.bilibili.com", "m.bilibili.com", "t.bilibili.com");
    private static final Pattern OPUS_PATH = Pattern.compile("^/(?:opus|dynamic)/([0-9]{1,24})/?$");
    private static final Pattern T_OPUS_PATH = Pattern.compile("^/([0-9]{1,24})/?$");
    private static final Pattern CV_PATH = Pattern.compile("^/read/(?:cv|mobile/)([0-9]{1,24})/?$");

    private static final Pattern BILI_BANGUMI_EP = Pattern.compile("^/bangumi/play/ep([0-9]+)/?$", Pattern.CASE_INSENSITIVE);
    private static final Pattern BILI_BANGUMI_SS = Pattern.compile("^/bangumi/play/ss([0-9]+)/?$", Pattern.CASE_INSENSITIVE);
    private static final Pattern BILI_BANGUMI_MD = Pattern.compile("^/bangumi/media/md([0-9]+)/?$", Pattern.CASE_INSENSITIVE);
    private static final Pattern BILI_SPACE_UPLOAD = Pattern.compile("^/([1-9][0-9]*)(?:/(?:upload/)?video)?/?$");
    private static final Pattern BILI_SPACE_FAV = Pattern.compile("^/([1-9][0-9]*)/favlist/?$");
    private static final Pattern BILI_SPACE_SERIES = Pattern.compile("^/([1-9][0-9]*)/channel/seriesdetail/?$");
    private static final Pattern DOUYIN_SERIES_PATH = Pattern.compile(
            "/(?:share/)?(mix|collection|playlet/detail|series)/([1-9][0-9]{5,23})/?");
    private static final Set<String> DOUYIN_SERIES_HOSTS = setOfStrings(
            "douyin.com", "www.douyin.com", "m.douyin.com", "iesdouyin.com", "www.iesdouyin.com");

    private static Set<String> setOfStrings(String... values) {
        return Collections.unmodifiableSet(new HashSet<>(Arrays.asList(values)));
    }

    private static boolean defaultWebAuthority(URI u, Set<String> allowedHosts) {
        if(u==null || u.getHost()==null || u.getRawUserInfo()!=null) return false;
        String auth=u.getRawAuthority();
        if(auth==null || auth.endsWith(":")) return false;
        String scheme=u.getScheme()==null?"":u.getScheme().toLowerCase(Locale.ROOT);
        if(!"https".equals(scheme) && !"http".equals(scheme)) return false;
        int port=u.getPort();
        if(port!=-1 && port!=("https".equals(scheme)?443:80)) return false;
        return allowedHosts.contains(u.getHost().toLowerCase(Locale.ROOT));
    }

    /** True for Bilibili opus/dynamic/cv/t.bilibili.com public posts (never video BV pages). */
    static boolean biliOpus(URI u) {
        if(!defaultWebAuthority(u, OPUS_HOSTS)) return false;
        String path=u.getPath()==null?"":u.getPath();
        String host=u.getHost().toLowerCase(Locale.ROOT);
        if("t.bilibili.com".equals(host)) return T_OPUS_PATH.matcher(path).matches();
        return OPUS_PATH.matcher(path).matches() || CV_PATH.matcher(path).matches();
    }

    /** Positive decimal without leading zero requirement mismatch and fitting long > 0. */
    private static boolean positiveDecimal(String raw) {
        if(raw==null) return false;
        String s=raw.trim();
        if(!s.matches("[0-9]{1,19}")) return false;
        try {
            return Long.parseLong(s)>0L;
        } catch(NumberFormatException overflow) {
            return false;
        }
    }

    /** Single positive query parameter value; returns null when absent or invalid/duplicated. */
    private static Long singlePositiveQuery(URI u, String key) {
        String raw=u.getRawQuery();
        if(raw==null) return null;
        Long found=null;
        for(String part:raw.split("&",-1)) {
            int eq=part.indexOf('=');
            String k=formDecode(eq<0?part:part.substring(0,eq));
            if(k==null) continue;
            if(k.equals(key)) {
                if(found!=null) return null;
                String v=formDecode(eq<0?"":part.substring(eq+1));
                found=positiveDecimal(v)?Long.valueOf(v.trim()):null;
                if(found==null) return null;
            }
        }
        return found;
    }

    private static boolean hasQueryKey(URI u, String key) {
        String raw=u.getRawQuery();
        if(raw==null) return false;
        for(String part:raw.split("&",-1)) {
            if(part.isEmpty()) continue;
            int eq=part.indexOf('=');
            if(key.equals(formDecode(eq<0?part:part.substring(0,eq)))) return true;
        }
        return false;
    }

    private static boolean queryRequiredPositive(URI u, String key) {
        String raw=u.getRawQuery();
        if(raw==null) return false;
        for(String part:raw.split("&",-1)) {
            if(part.isEmpty()) continue;
            int eq=part.indexOf('=');
            if(!key.equals(formDecode(eq<0?part:part.substring(0,eq)))) continue;
            String v=formDecode(eq<0?"":part.substring(eq+1));
            if(positiveDecimal(v)) return true;
        }
        return false;
    }

    private static String formDecode(String s) {
        try {
            return java.net.URLDecoder.decode(s, "UTF-8");
        } catch(Exception ignored) {
            return null;
        }
    }

    private static String firstQueryValue(URI u, String key) {
        String raw=u.getRawQuery();
        if(raw==null) return null;
        for(String part:raw.split("&",-1)) {
            if(part.isEmpty()) continue;
            int eq=part.indexOf('=');
            String k=formDecode(eq<0?part:part.substring(0,eq));
            if(key.equals(k)) return formDecode(eq<0?"":part.substring(eq+1));
        }
        return null;
    }

    /**
     * Recognizes Bilibili collection/series/favorites/space-upload/bangumi routes.
     * Ordinary BV/AV pages, opus/cv pages and b23.tv short links return false.
     */
    static boolean biliListTarget(URI u) {
        if(u==null || u.getHost()==null || u.getRawUserInfo()!=null) return false;
        String auth=u.getRawAuthority();
        if(auth==null || auth.endsWith(":")) return false;
        String scheme=u.getScheme()==null?"":u.getScheme().toLowerCase(Locale.ROOT);
        if(!"https".equals(scheme) && !"http".equals(scheme)) return false;
        int port=u.getPort();
        if(port!=-1 && !(port==443 && "https".equals(scheme)) && !(port==80 && "http".equals(scheme))) return false;
        String host=u.getHost().toLowerCase(Locale.ROOT);
        if(host.equals("b23.tv") || host.equals("bili2233.cn")) return false;
        if(!host.equals("bilibili.com") && !host.equals("www.bilibili.com")
                && !host.equals("m.bilibili.com") && !host.equals("space.bilibili.com")) return false;
        String path=u.getPath();
        if(path==null || path.isEmpty()) path="/";
        String lower=path.toLowerCase(Locale.ROOT);
        if(lower.startsWith("/opus/") || lower.startsWith("/dynamic/")
                || lower.startsWith("/read/") || lower.startsWith("/video/")) return false;

        if(host.equals("space.bilibili.com") && BILI_SPACE_FAV.matcher(path).matches())
            return singlePositiveQuery(u,"fid")!=null;
        Matcher ml=Pattern.compile("(?i)^/medialist/(?:detail|play)/(ml[0-9]+)/?$").matcher(path);
        if(ml.matches()) return positiveDecimal(ml.group(1).substring(2));
        if(lower.startsWith("/medialist/detail/") || lower.startsWith("/medialist/play/")) return false;
        if(hasQueryKey(u,"mlid")) return queryRequiredPositive(u,"mlid");
        if(lower.startsWith("/medialist")) {
            if(lower.startsWith("/medialist/")) return false;
            if((host.equals("www.bilibili.com") || host.equals("bilibili.com"))) {
                String mlid=firstQueryValue(u,"mlid");
                if(mlid!=null) return positiveDecimal(mlid);
                String fid=firstQueryValue(u,"fid");
                return fid!=null && positiveDecimal(fid);
            }
        }

        Matcher season=Pattern.compile("(?i)^/(?:([0-9]+)/)?lists/([0-9]+)/?$").matcher(path);
        if(season.matches()) {
            String midStr=season.group(1);
            if(!positiveDecimal(season.group(2))) return false;
            if(midStr!=null && !positiveDecimal(midStr)) return false;
            if(hasQueryKey(u,"mid") && !queryRequiredPositive(u,"mid")) return false;
            String type=firstQueryValue(u,"type");
            if(type!=null && !"season".equalsIgnoreCase(type.trim()) && !"series".equalsIgnoreCase(type.trim())) return false;
            if(midStr!=null && positiveDecimal(midStr)) return true;
            return hasQueryKey(u,"mid") && queryRequiredPositive(u,"mid");
        }
        if(lower.startsWith("/lists/") || lower.contains("/lists/")) return false;
        Matcher coll=Pattern.compile("(?i)^/(?:([0-9]+)/)?channel/collectiondetail/?$").matcher(path);
        if(coll.matches()) {
            if(!queryRequiredPositive(u,"sid")) return false;
            String pmid=coll.group(1);
            if(pmid!=null && !positiveDecimal(pmid)) return false;
            if(hasQueryKey(u,"mid") && !queryRequiredPositive(u,"mid")) return false;
            String qmidStr=firstQueryValue(u,"mid");
            if(pmid!=null && hasQueryKey(u,"mid") && qmidStr!=null && !pmid.trim().equals(qmidStr.trim())
                    && Long.parseLong(pmid.trim())!=Long.parseLong(qmidStr.trim())) return false;
            return true;
        }
        if(lower.contains("/channel/collectiondetail")) return false;
        Matcher ep=BILI_BANGUMI_EP.matcher(path);
        if(ep.matches()) return positiveDecimal(ep.group(1));
        Matcher ss=BILI_BANGUMI_SS.matcher(path);
        if(ss.matches()) return positiveDecimal(ss.group(1));
        Matcher md=BILI_BANGUMI_MD.matcher(path);
        if(md.matches()) return positiveDecimal(md.group(1));
        if(lower.startsWith("/bangumi/")) return false;
        if(host.equals("space.bilibili.com")) {
            if(BILI_SPACE_SERIES.matcher(path).matches()) return singlePositiveQuery(u,"sid")!=null;
            Matcher up=BILI_SPACE_UPLOAD.matcher(path);
            return up.matches() && positiveDecimal(up.group(1));
        }
        return false;
    }

    /** True for exact Douyin mix/collection/playlet/series URLs matching CnSeriesParser.reference. */
    static boolean douyinSeries(URI u) {
        if(u==null || u.getRawUserInfo()!=null || u.getHost()==null) return false;
        String auth=u.getRawAuthority();
        if(auth==null || auth.endsWith(":")) return false;
        String scheme=u.getScheme()==null?"":u.getScheme().toLowerCase(Locale.ROOT);
        if(!"https".equals(scheme)) return false;
        int port=u.getPort();
        if(port!=-1 && port!=443) return false;
        if(!DOUYIN_SERIES_HOSTS.contains(u.getHost().toLowerCase(Locale.ROOT))) return false;
        String path=u.getRawPath()==null?"":u.getRawPath();
        Matcher m=DOUYIN_SERIES_PATH.matcher(path);
        return m.matches();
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
    /** Official Bilibili image hosts (covers, avatars, opus pictures). Never used for video/audio tracks. */
    static boolean trustedBiliImage(URI u) {
        if(u==null)return false;
        String host=u.getHost();
        int port=u.getPort();
        if(!"https".equalsIgnoreCase(u.getScheme()) || host==null
            || u.getRawUserInfo()!=null || (port!=-1 && port!=443) || u.getRawFragment()!=null)
            return false;
        String h=host.toLowerCase(Locale.ROOT);
        if(!h.equals("hdslb.com") && !h.endsWith(".hdslb.com"))return false;
        String path=u.getRawPath();
        if(path==null || path.length()<2)return false;
        String lower=path.toLowerCase(Locale.ROOT);
        // Strip optional Bilibili image-processing suffix before checking the real path extension.
        int at=lower.lastIndexOf('@');
        int slash=lower.lastIndexOf('/');
        if(at>slash)lower=lower.substring(0,at);
        return lower.matches(".+\\.(jpe?g|png|webp|gif|bmp|avif)");
    }
    /** Allows official Douyin/Xiaohongshu/Kuaishou media CDNs when paired with the matching origin Referer. */
    static boolean trustedCnCdn(URI u,String referer) {
        if(u==null || referer==null || !"https".equalsIgnoreCase(u.getScheme())
                || u.getHost()==null || u.getRawUserInfo()!=null) return false;
        int port=u.getPort();
        if(port!=-1 && port!=443) return false;
        String h=u.getHost().toLowerCase(Locale.ROOT);
        if("https://www.douyin.com/".equals(referer)) {
            return h.equals("aweme.snssdk.com") || h.equals("byteimg.com") || h.endsWith(".byteimg.com")
                || h.equals("douyinpic.com") || h.endsWith(".douyinpic.com")
                || h.equals("douyinvod.com") || h.endsWith(".douyinvod.com")
                || h.equals("365yg.com") || h.endsWith(".365yg.com");
        }
        if("https://www.xiaohongshu.com/".equals(referer)) {
            return h.equals("ci.xiaohongshu.com") || h.endsWith(".xhscdn.com");
        }
        if("https://www.kuaishou.com/".equals(referer)) {
            return h.equals("yximgs.com") || h.endsWith(".yximgs.com")
                || h.equals("kwimgs.com") || h.endsWith(".kwimgs.com")
                || h.equals("kwai.net") || h.endsWith(".kwai.net")
                || h.equals("kwaicdn.com") || h.endsWith(".kwaicdn.com");
        }
        return false;
    }
    static boolean isCnOriginReferer(String referer) {
        return "https://www.douyin.com/".equals(referer)
            || "https://www.xiaohongshu.com/".equals(referer)
            || "https://www.kuaishou.com/".equals(referer);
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
