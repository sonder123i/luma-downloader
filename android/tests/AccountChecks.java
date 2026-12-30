package app.link.mobile;

import java.net.*;
import java.nio.file.*;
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
    // check_accounts.py omits Android classes at runtime. Compile the real vault
    // against a memory-only preferences double in the harness's temporary directory.
    static void failedCommitInvalidatesAccount() throws Exception {
        Path root=Path.of("").toAbsolutePath();
        while(root!=null && !Files.isRegularFile(root.resolve("android/src/app/link/mobile/AccountVault.java")))
            root=root.getParent();
        check(root!=null);
        Path work=Files.createTempDirectory(root.resolve(".tmp"),"vault-");
        try {
            Path context=Files.writeString(work.resolve("Context.java"),"""
                package android.content;
                public class Context {
                    public static final int MODE_PRIVATE=0;
                    public SharedPreferences getSharedPreferences(String key,int mode){return new SharedPreferences();}
                }
                """);
            Path prefs=Files.writeString(work.resolve("SharedPreferences.java"),"""
                package android.content;
                public class SharedPreferences {
                    String value;
                    public boolean contains(String key){return value!=null;}
                    public String getString(String key,String fallback){return value;}
                    public Editor edit(){return new Editor();}
                    public class Editor {
                        String next;
                        public Editor putString(String key,String v){next=v;return this;}
                        public Editor remove(String key){next=null;return this;}
                        public boolean commit(){value=next;return false;}
                    }
                }
                """);
            Path probe=Files.writeString(work.resolve("VaultProbe.java"),"""
                package app.link.mobile;
                class ResumeLink {
                    static String seal(String a,String k,String s){return s;}
                    static String open(String a,String k,String s){return s;}
                }
                public class VaultProbe {
                    public static void run() throws Exception {
                        AccountVault.initialize(new android.content.Context());
                        var vault=AccountVault.instance;
                        var site=SiteAuth.Site.BILI;
                        var key=PublicMedia.class.getDeclaredField("wbiImgKey");
                        key.setAccessible(true);
                        for(boolean save:new boolean[]{true,false}) {
                            key.set(null,"fixture");
                            long before=SiteAuth.epoch(site);
                            boolean ok=save?vault.save(site,"SESSDATA=fixture"):vault.clear(site);
                            if(ok || vault.hasRecord(site)!=save || SiteAuth.epoch(site)<=before
                                    || key.get(null)!=null || !vault.takeChanges().contains(site))
                                throw new AssertionError("failed account commit");
                        }
                    }
                }
                """);
            check(javax.tools.ToolProvider.getSystemJavaCompiler().run(null,null,null,
                    "-encoding","UTF-8","-d",work.toString(),context.toString(),prefs.toString(),
                    root.resolve("android/src/app/link/mobile/AccountVault.java").toString(),probe.toString())==0);
            List<URL> urls=new ArrayList<>();
            urls.add(work.toUri().toURL());
            for(String entry:System.getProperty("java.class.path").split(java.io.File.pathSeparator))
                urls.add(Path.of(entry).toUri().toURL());
            try(URLClassLoader loader=new URLClassLoader(urls.toArray(new URL[0]),ClassLoader.getPlatformClassLoader())) {
                loader.loadClass("app.link.mobile.VaultProbe").getMethod("run").invoke(null);
            }
        } finally {
            try(var paths=Files.walk(work)) {
                for(Path path:paths.sorted(Comparator.reverseOrder()).toArray(Path[]::new))Files.delete(path);
            }
        }
    }
    private static void staleWbiResponse() throws Exception {
        long old = SiteAuth.epoch(BILI);
        long current = SiteAuth.bumpEpoch(BILI);
        try {
            String[] fresh = {"fresh", "sub"};
            check(PublicMedia.cacheWbiKeys(current, fresh) == fresh);
            check(PublicMedia.cacheWbiKeys(old, new String[]{"stale", "old"}) == null);
            var key = PublicMedia.class.getDeclaredField("wbiImgKey");
            key.setAccessible(true);
            check("fresh".equals(key.get(null)));
        } finally {
            PublicMedia.clearWbiCache();
        }
    }

    public static void main(String[] args) throws Exception {
        staleWbiResponse();
        failedCommitInvalidatesAccount();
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

        // --- A05: per-site auth epoch isolation & mid-batch account switch ---
        long biliE0 = SiteAuth.epoch(BILI);
        long dyE0 = SiteAuth.epoch(DY);
        check(SiteAuth.bumpEpoch(BILI) == biliE0 + 1);
        check(SiteAuth.epoch(DY) == dyE0); // other sites unaffected
        check(SiteAuth.siteForCnKey("douyin") == DY
            && SiteAuth.siteForCnKey("xiaohongshu") == XHS
            && SiteAuth.siteForCnKey("kuaishou") == KS
            && SiteAuth.siteForCnKey("other") == null);

        // Simulate Bili multi-select batch:
        // (a) Account switches during item 2 resolution -> planBatch aborts promptly without resolving item 3.
        long batchEpoch = SiteAuth.epoch(BILI);
        List<Long> allCids = Arrays.asList(101L, 102L, 103L);
        List<Integer> nums = Arrays.asList(1, 2, 3);
        Set<Long> selected = new LinkedHashSet<>(allCids);
        BiliMultiSelect.Preview preview = BiliMultiSelect.preview(selected, allCids, nums);
        List<Long> resolvedCids = new ArrayList<>();
        boolean planCancelled = false;
        try {
            BiliMultiSelect.BatchPlan p1 = BiliMultiSelect.planBatch(
                preview.batch, allCids, 80,
                (cid, q) -> {
                    if (SiteAuth.epoch(BILI) != batchEpoch) throw new java.util.concurrent.CancellationException("auth changed");
                    resolvedCids.add(cid);
                    if (cid == 102L) SiteAuth.bumpEpoch(BILI);
                    if (SiteAuth.epoch(BILI) != batchEpoch) throw new java.util.concurrent.CancellationException("auth changed");
                    return new BiliMultiSelect.Resolved(
                        "https://cdn.bilivideo.com/" + cid + ".mp4", null, "ep-" + cid + ".mp4", 80, false,
                        cid, "https://www.bilibili.com/video/BV1234567890/?p=" + cid, "bili:" + cid);
                },
                key -> false,
                new BiliMultiSelect.Gate() {
                    @Override public boolean stillValid() { return SiteAuth.epoch(BILI) == batchEpoch; }
                    @Override public void pauseBetweenParts() {}
                });
            planCancelled = p1.cancelled;
        } catch (java.util.concurrent.CancellationException expected) {
            planCancelled = true;
        }
        check(planCancelled && resolvedCids.equals(Arrays.asList(101L, 102L)));

        // (b) Account switches during dispatch AFTER item 1 was already accepted ->
        //     item 1 stays accepted (not deleted), items 2 & 3 stop submitting and are restored to selection!
        long dispatchEpoch = SiteAuth.epoch(BILI);
        BiliMultiSelect.BatchPlan fullPlan = BiliMultiSelect.planBatch(
            preview.batch, allCids, 80,
            (cid, q) -> new BiliMultiSelect.Resolved(
                "https://cdn.bilivideo.com/" + cid + ".mp4", null, "ep-" + cid + ".mp4", 80, false,
                cid, "https://www.bilibili.com/video/BV1234567890/?p=" + cid, "bili:" + cid),
            key -> false);
        BiliMultiSelect.Submission submission = new BiliMultiSelect.Submission(preview.batch, 80);
        List<Long> acceptedCids = new ArrayList<>();
        boolean dispatchCancelled = false;
        try {
            submission.dispatch(fullPlan, () -> SiteAuth.epoch(BILI) == dispatchEpoch, r -> {
                if (SiteAuth.epoch(BILI) != dispatchEpoch) return false;
                acceptedCids.add(r.cid);
                if (r.cid == 101L) SiteAuth.bumpEpoch(BILI); // account changed right after item 1 accepted
                return true;
            });
        } catch (java.util.concurrent.CancellationException expected) {
            dispatchCancelled = true;
        }
        check(dispatchCancelled);
        check(acceptedCids.equals(Collections.singletonList(101L)));
        check(submission.added() == 1);
        Set<Long> restored = submission.restored(Collections.emptySet());
        check(restored.equals(new LinkedHashSet<>(Arrays.asList(102L, 103L))));

        System.out.println("PASS "+count+" account checks");
    }
}
