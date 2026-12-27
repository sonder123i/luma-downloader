package app.link.mobile;

import java.net.*;
import java.util.*;
import org.json.JSONObject;
import static app.link.mobile.SiteAuth.Site.*;

public final class AccountChecks {
    static int count;
    static void check(boolean ok) {
        if (!ok) throw new AssertionError("account case "+(count+1));
        count++;
    }
    static final class Fake extends HttpURLConnection {
        Fake(URI uri) throws Exception { super(uri.toURL()); setInstanceFollowRedirects(false); }
        public void disconnect() {}
        public void connect() {}
        public boolean usingProxy() { return false; }
    }
    static JSONObject answer(int status) throws Exception {
        return new JSONObject().put("code",0).put("data",new JSONObject().put("code",status));
    }
    public static void main(String[] args) throws Exception {
        var sites = Map.of(BILI, "https://api.bilibili.com/x/player/wbi/v2",
                DY,"https://www.douyin.com/user/demo",
                XHS,"https://www.xiaohongshu.com/explore/0123456789abcdef01234567",
                KS,"https://www.kuaishou.com/short-video/demo");
        for (var s: sites.keySet()) {
            String marker=s.markers[0]+"=fixture";
            check(marker.equals(s.filter(marker+"; ignored=unrelated")));
            check(s.filter("irrelevant=dummy")==null);
            check(s.filter(marker+"\r\nx: 1")==null);
            check(s.filter(marker+"; "+s.markers[0]+"=conflict")==null);
            check(s.permitsPage(URI.create(s.login)));
            for (var other:sites.keySet()) if (other!=s) check(!other.permitsPage(URI.create(s.login)));
            URI target=URI.create(sites.get(s));
            check(SiteAuth.target(target)==s);
            SiteAuth.provider = site -> site == s ? marker : null;
            for (var dest : sites.values()) {
                URI uri=URI.create(dest);
                Fake f=new Fake(uri);
                SiteAuth.attach(f,uri);
                check(Objects.equals(f.getRequestProperty("Cookie"),target.equals(uri)?marker:null));
            }
            Fake redirects=new Fake(target);
            redirects.setInstanceFollowRedirects(true);
            SiteAuth.attach(redirects,target);
            check(redirects.getRequestProperty("Cookie")==null);
            SiteAuth.provider=ignored -> null;
            Fake loggedOut=new Fake(target);
            SiteAuth.attach(loggedOut,target);
            check(loggedOut.getRequestProperty("Cookie")==null);
        }
        for (String u:List.of("http://api.bilibili.com/x/foo", "https://api.bilibili.com:444/x/foo",
                "https://a@api.bilibili.com/x/foo","https://api.bilibili.com.example.org/x/foo",
                "https://api.bilibili.com/x/../other","https://api.bilibili.com/x/%2e%2e/foo",
                "https://i0.hdslb.com/test.jpg","https://v.douyin.com/user/abc","https://www.iesdouyin.com/share/video/123",
                "https://m.gifshow.com/fw/photo/abc","https://www.kuaishou.com/redirect"))
            check(SiteAuth.target(URI.create(u))==null);
        var qr=answer(0);
        qr.getJSONObject("data").put("url","https://passport.bilibili.com/h5-app/passport/login/scan?test=1")
                .put("qrcode_key","fixturekey");
        check(BiliLoginApi.challenge(qr).key.equals("fixturekey"));
        String text=BiliLoginApi.challenge(qr).url;
        var matrix = new com.google.zxing.qrcode.QRCodeWriter().encode(text,com.google.zxing.BarcodeFormat.QR_CODE,640,640);
        int[] pixels = new int[640*640];
        for (int i=0;i<pixels.length;i++) pixels[i]=matrix.get(i%640,i/640)?0xff000000:0xffffffff;
        var luminance=new com.google.zxing.RGBLuminanceSource(640,640,pixels);
        var image=new com.google.zxing.BinaryBitmap(new com.google.zxing.common.HybridBinarizer(luminance));
        check(new com.google.zxing.qrcode.QRCodeReader().decode(image).getText().equals(text));
        check(!SiteAuth.qrUrl("https://other.example.org/h5-app/passport/login/scan"));
        check(!SiteAuth.qrUrl("http://passport.bilibili.com/qr/1"));
        check(SiteAuth.qrUrl("https://account.bilibili.com/h5/account-h5/auth/scan-web?navhide=1&qrcode_key=abc"));
        check(!SiteAuth.qrUrl("https://account.bilibili.com/evil"));
        check(!SiteAuth.qrUrl("http://account.bilibili.com/h5/account-h5/auth/scan-web?qrcode_key=abc"));
        var headers=Map.of("set-cookie",List.of("SESSDATA=fixture; Path=/; Secure", "irrelevant=value"));
        for (var pair : Map.of(86101,"waiting",86090,"scanned",86038,"expired",999,"error").entrySet()) {
            var p=BiliLoginApi.parsePoll(answer(pair.getKey()),headers);
            check(p.session==null && p.state.equals(pair.getValue()));
        }
        var p=BiliLoginApi.parsePoll(answer(0),headers);
        check("SESSDATA=fixture".equals(p.session) && p.state.equals("confirmed"));
        check(!p.toString().contains("fixture"));
        try { BiliLoginApi.parsePoll(answer(0),Map.of()); throw new AssertionError(); }
        catch (java.io.IOException refused) { count++; }
        System.out.println("PASS "+count+" account checks");
    }
}
