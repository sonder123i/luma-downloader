package app.link.mobile;

import java.net.HttpURLConnection;
import java.net.URI;
import java.util.EnumMap;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.atomic.AtomicLong;

/** Only first-party read requests opt in. No process-wide cookie handler. */
final class SiteAuth {
    enum Site {
        BILI("哔哩哔哩", "api.bilibili.com", "https://passport.bilibili.com/h5-app/passport/login", "SESSDATA"),
        DY("抖音", "www.douyin.com", "https://www.douyin.com/", "sessionid", "sessionid_ss"),
        XHS("小红书", "www.xiaohongshu.com", "https://www.xiaohongshu.com/explore", "web_session"),
        KS("快手", "www.kuaishou.com", "https://www.kuaishou.com/", "kuaishou.server.web_st", "kuaishou.server.web_ph");

        final String label, host, login;
        final String[] markers;
        Site(String label, String host, String login, String... markers) {
            this.label = label;
            this.host = host;
            this.login = login;
            this.markers = markers;
        }
        boolean permitsPage(URI uri) {
            if (!secure(uri)) return false;
            String h = uri.getHost();
            switch (this) {
                case BILI: return h.equals("passport.bilibili.com") || h.equals("www.bilibili.com")
                        || h.equals("m.bilibili.com") || h.equals("account.bilibili.com");
                case DY: return host.equals(h) || h.equals("passport.douyin.com") || h.equals("douyin.com");
                case XHS: return host.equals(h) || h.equals("xiaohongshu.com") || h.equals("passport.xiaohongshu.com");
                case KS: return host.equals(h) || h.equals("passport.kuaishou.com") || h.equals("kuaishou.com");
                default: return false;
            }
        }

        String filter(String raw) {
            if (raw == null || raw.length() > 32768 || raw.indexOf('\r') >= 0 || raw.indexOf('\n') >= 0) return null;
            Map<String,String> kept = new LinkedHashMap<>();
            boolean found = false;
            for (String pair : raw.split(";")) {
                int at = pair.indexOf('=');
                if (at < 1) continue;
                String name = pair.substring(0,at).trim();
                String value = pair.substring(at+1).trim();
                if (!value.matches("[!-~]{1,4096}") || value.equals("deleted") || value.equals("null")) continue;
                boolean marker = false;
                for (String key : markers) if (key.equals(name)) marker = true;
                if (!marker && !extra(name)) continue;
                if (kept.containsKey(name) && !kept.get(name).equals(value)) return null;
                kept.put(name,value);
                found |= marker;
            }
            if (!found) return null;
            StringBuilder result = new StringBuilder();
            for (Map.Entry<String,String> pair : kept.entrySet()) {
                if (result.length() > 0) result.append("; ");
                result.append(pair.getKey()).append('=').append(pair.getValue());
            }
            return result.length() <= 12288 ? result.toString() : null;
        }
        private boolean extra(String name) {
            switch (this) {
                case BILI: return name.matches("DedeUserID|DedeUserID__ckMd5|bili_jct|buvid3|buvid4");
                case DY: return name.matches("sid_guard|uid_tt|uid_tt_ss|ttwid|sid_tt");
                case XHS: return name.matches("a1|webId|webBuild|websectiga");
                case KS: return name.matches("userId|did|kpf|kpn");
                default: return false;
            }
        }
    }

    interface Provider { String read(Site site); }
    static volatile Provider provider = site -> null;
    private static final EnumMap<Site, AtomicLong> EPOCHS = initEpochs();
    private static EnumMap<Site, AtomicLong> initEpochs() {
        EnumMap<Site, AtomicLong> map = new EnumMap<>(Site.class);
        for (Site s : Site.values()) map.put(s, new AtomicLong(0L));
        return map;
    }
    /** Monotonic per-site authorization epoch; increments on every login, switch, or logout. */
    static long epoch(Site site) {
        return site == null ? 0L : EPOCHS.get(site).get();
    }
    static long bumpEpoch(Site site) {
        return site == null ? 0L : EPOCHS.get(site).incrementAndGet();
    }
    static Site siteForCnKey(String key) {
        if ("douyin".equals(key)) return Site.DY;
        if ("xiaohongshu".equals(key)) return Site.XHS;
        if ("kuaishou".equals(key)) return Site.KS;
        return null;
    }
    private static boolean secure(URI uri) {
        return uri != null && "https".equals(uri.getScheme()) && uri.getHost()!=null
                && uri.getRawUserInfo()==null && (uri.getPort()==-1 || uri.getPort()==443);
    }
    static boolean qrUrl(String raw) {
        try {
            URI u = URI.create(raw);
            if (!secure(u) || raw.length() > 2048) return false;
            String host = u.getHost();
            String path = u.getRawPath();
            if ("passport.bilibili.com".equals(host)) {
                return path.startsWith("/qrcode/") || path.equals("/h5-app/passport/login/scan") || path.startsWith("/qr/");
            }
            if ("account.bilibili.com".equals(host)) {
                return path.equals("/h5/account-h5/auth/scan-web") || path.equals("/h5/account-h5/auth/scan");
            }
            return false;
        } catch (RuntimeException invalid) { return false; }
    }
    static String pollState(int code) {
        switch (code) {
            case 86101: return "waiting";
            case 86090: return "scanned";
            case 86038: return "expired";
            case 0: return "confirmed";
            default: return "error";
        }
    }
    static Site target(URI u) {
        if (!secure(u) || u.getRawFragment()!=null || !u.normalize().equals(u)) return null;
        String path = u.getRawPath();
        if (path.contains("%") || path.contains(";")) return null;
        for (Site site : Site.values()) {
            if (!site.host.equals(u.getHost())) continue;
            switch (site) {
                case BILI: return path.startsWith("/x/") || path.startsWith("/pgc/") ? site : null;
                case DY: return path.matches("/(video|note|user|mix|collection|playlet|series)/[A-Za-z0-9_-]+/?") ? site : null;
                case XHS: return path.matches("/(explore|discovery/item|user/profile)/[A-Fa-f0-9]{24}/?") ? site : null;
                case KS: return path.matches("/(short-video|profile)/[A-Za-z0-9_-]+/?") ? site : null;
                default: return null;
            }
        }
        return null;
    }
    static void attach(HttpURLConnection c, URI uri) {
        Site site = target(uri);
        if (site == null || c.getInstanceFollowRedirects() || !"GET".equals(c.getRequestMethod())
                || !uri.toString().equals(c.getURL().toString())) return;
        String session = provider.read(site);
        if (session != null) {
            c.setUseCaches(false);
            c.setRequestProperty("Cookie",session);
        }
    }
}
