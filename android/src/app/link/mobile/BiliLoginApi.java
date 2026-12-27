package app.link.mobile;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Map;
import org.json.JSONObject;

/** Bilibili web QR protocol. Challenge and response headers live only for this login. */
final class BiliLoginApi {
    private static final String QR = "https://passport.bilibili.com/x/passport-login/web/qrcode/";
    private static final String NAV = "https://api.bilibili.com/x/web-interface/nav";
    static final class Challenge {
        final String url, key;
        Challenge(String url, String key) { this.url=url; this.key=key; }
    }
    static final class Poll {
        final String state, session;
        Poll(String state, String session) { this.state=state; this.session=session; }
    }
    private static HttpURLConnection open(String address) throws Exception {
        HttpURLConnection c = (HttpURLConnection)new URL(address).openConnection();
        c.setInstanceFollowRedirects(false);
        c.setUseCaches(false);
        c.setConnectTimeout(8000);
        c.setReadTimeout(10000);
        c.setRequestProperty("User-Agent",PublicMedia.MEDIA_UA);
        c.setRequestProperty("Referer","https://www.bilibili.com/");
        c.setRequestProperty("Accept-Encoding","identity");
        return c;
    }
    private static JSONObject body(HttpURLConnection c) throws Exception {
        if (c.getResponseCode()!=200) throw new IOException();
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        try (InputStream in=c.getInputStream()) {
            byte[] buf = new byte[4096];
            int n;
            while ((n=in.read(buf))!=-1) {
                if (out.size()+n>131072) throw new IOException();
                out.write(buf,0,n);
            }
        }
        return new JSONObject(new String(out.toByteArray(),StandardCharsets.UTF_8));
    }
    static Challenge challenge(JSONObject root) throws Exception {
        if (root.optInt("code",-1)!=0) throw new IOException();
        JSONObject data=root.getJSONObject("data");
        String url=data.getString("url"), key=data.getString("qrcode_key");
        if (!SiteAuth.qrUrl(url) || !key.matches("[A-Za-z0-9_-]{8,128}")) throw new IOException();
        return new Challenge(url,key);
    }
    static Challenge generate() throws Exception {
        HttpURLConnection c=open(QR+"generate?source=main-fe-header");
        try { return challenge(body(c)); } finally { c.disconnect(); }
    }
    static Poll parsePoll(JSONObject root, Map<String,List<String>> headers) throws Exception {
        if (root.optInt("code",-1)!=0) throw new IOException();
        String state=SiteAuth.pollState(root.getJSONObject("data").optInt("code",-1));
        if (!"confirmed".equals(state)) return new Poll(state,null);
        StringBuilder cookies=new StringBuilder();
        for (Map.Entry<String,List<String>> h : headers.entrySet()) {
            if (!"Set-Cookie".equalsIgnoreCase(h.getKey())) continue;
            for (String line : h.getValue()) {
                if (line.indexOf('\n')>=0 || line.indexOf('\r')>=0) throw new IOException();
                cookies.append(line.split(";",2)[0]).append(';');
            }
        }
        String header=SiteAuth.Site.BILI.filter(cookies.toString());
        if (header==null) throw new IOException();
        return new Poll(state,header);
    }
    static Poll poll(Challenge challenge) throws Exception {
        HttpURLConnection c=open(QR+"poll?source=main-fe-header&qrcode_key="+challenge.key);
        try { return parsePoll(body(c),c.getHeaderFields()); } finally { c.disconnect(); }
    }
    static boolean verify(String session) throws Exception {
        String header=SiteAuth.Site.BILI.filter(session);
        if (header==null) return false;
        HttpURLConnection c=open(NAV);
        try {
            c.setRequestProperty("Cookie",header);
            JSONObject root=body(c);
            if (root.optInt("code",-1)==-101) return false;
            if (root.optInt("code",-1)!=0) throw new IOException();
            return root.getJSONObject("data").getBoolean("isLogin");
        } finally { c.disconnect(); }
    }
}
