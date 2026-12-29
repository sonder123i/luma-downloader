"""Offline integration: real scheduler, transfer and journal with small Android service fakes."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "android/src/app/link/mobile"
TEST = ROOT / "android/tests"

# No Android SDK is required by this JVM suite. Files live only in the isolated javac dir.
STUBS = {
    "app.link.mobile.ResumeLink": """
        static final java.util.Map<String,String> values = new java.util.HashMap<>();
        static String seal(String id, String u) { values.put(id,u); return "opaque"; }
        static String open(String id, String v) { return values.get(id); }
    """,
    "android.os.SystemClock": "public static long now=500; public static long elapsedRealtime() { return now; }",
    "android.os.PowerManager": """
        public static final int PARTIAL_WAKE_LOCK = 1;
        public static WakeLock last;
        public WakeLock newWakeLock(int level, String tag) {
            if (level != PARTIAL_WAKE_LOCK) throw new AssertionError("screen lock");
            return last = new WakeLock();
        }
        public static class WakeLock {
            public boolean held, counted = true;
            public int acquisitions, releases;
            public long timeout;
            public void setReferenceCounted(boolean enabled) { counted = enabled; }
            public boolean isHeld() { return held; }
            public void acquire(long millis) {
                held = true;
                timeout = millis;
                acquisitions++;
            }
            public void release() {
                if (!held) throw new AssertionError("unbalanced release");
                held = false;
                releases++;
            }
        }
    """,
    "app.link.mobile.NetGuard": """
        static final NetGuard INSTANCE = new NetGuard();
        private final java.util.Set<String> exempt = java.util.concurrent.ConcurrentHashMap.newKeySet();
        private volatile String currentMode = NetPolicy.CONTINUE;
        private volatile boolean sessionAllowed;
        public static NetGuard get() { return INSTANCE; }
        public void attach(android.content.Context c) {}
        public boolean isOnline() { return android.net.NetworkCapabilities.online; }
        public boolean blocksOnline(boolean wifiOnly, String id) { return isOnline() && blocks(wifiOnly, id); }
        public boolean blocks(boolean wifiOnly) { return blocks(wifiOnly, null); }
        public boolean blocks(boolean wifiOnly, String id) {
            boolean metered = android.net.NetworkCapabilities.metered;
            if (wifiOnly) return android.net.NetworkCapabilities.online && metered;
            if (exempt.contains(id)) return false;
            return NetPolicy.blocks(metered, currentMode, sessionAllowed, false);
        }
        public void exemptIfBlocked(boolean taskWifiOnly, String id) {
            if (!taskWifiOnly && !NetPolicy.WIFI.equals(currentMode) && NetPolicy.blocks(android.net.NetworkCapabilities.metered, currentMode, sessionAllowed, false)) exempt.add(id);
        }
        public void setModeForTest(String m) { currentMode = m; }
        public void setSessionAllowedForTest(boolean v) { sessionAllowed = v; }
        public void resetForTest() { exempt.clear(); currentMode = NetPolicy.CONTINUE; sessionAllowed = false; }
        public boolean isMetered() { return android.net.NetworkCapabilities.metered; }
        public String mode() { return currentMode; }
    """,
    "app.link.mobile.GeneralTransferService": """
        static boolean deny;
        static GeneralDownloadManager.Session current;
        static void request(android.content.Context context, long token) {
            if (deny) throw new IllegalStateException();
            current = GeneralDownloadManager.lookup(token);
            current.tick(500);
        }
    """,
    "android.os.StatFs": "public StatFs(String path) {} public long getAvailableBlocksLong() { return Long.MAX_VALUE / 4096; } public long getBlockSizeLong() { return 4096; }",
    "android.os.Environment": 'public static final String DIRECTORY_DOWNLOADS = "Download"; public static java.io.File getExternalStoragePublicDirectory(String type) { return new java.io.File("pub-check"); }',
    "android.net.Uri": """
        private java.net.URI u;
        public static final ThreadLocal<Runnable> beforeParse = new ThreadLocal<>();
        public static Uri parse(String s) {
            Runnable hook = beforeParse.get();
            if (hook != null) { beforeParse.remove(); hook.run(); }
            Uri v = new Uri(); v.u = java.net.URI.create(s); return v;
        }
        public String getHost() { return u.getHost(); }
        public String getScheme() { return u.getScheme(); }
        public String getUserInfo() { return u.getUserInfo(); }
        public String getLastPathSegment() { return "sample.mp4"; }
    """,
    "android.net.Network": """
        public static final java.util.concurrent.atomic.AtomicInteger bound = new java.util.concurrent.atomic.AtomicInteger();
        public java.net.URLConnection openConnection(java.net.URL url) throws java.io.IOException {
            bound.incrementAndGet();
            return url.openConnection();
        }
    """,
    "android.os.Build": "public static class VERSION { public static final int SDK_INT = 31; }",
    "android.net.NetworkCapabilities": """
        public static final int TRANSPORT_WIFI = 1, TRANSPORT_CELLULAR = 0, NET_CAPABILITY_INTERNET = 12,
            NET_CAPABILITY_NOT_METERED = 11, NET_CAPABILITY_TEMPORARILY_NOT_METERED = 25,
            TRANSPORT_VPN = 4, TRANSPORT_ETHERNET = 3;
        public static volatile boolean online = true, metered = false;
        public boolean hasTransport(int type) {
            if (type == TRANSPORT_WIFI) return !metered;
            if (type == TRANSPORT_CELLULAR) return metered;
            return false;
        }
        public boolean hasCapability(int type) {
            if (type == NET_CAPABILITY_NOT_METERED) return !metered;
            return online;
        }
    """,
    "android.net.ConnectivityManager": """
        public Network getActiveNetwork() { return new Network(); }
        public NetworkCapabilities getNetworkCapabilities(Network n) { return new NetworkCapabilities(); }
        public boolean isActiveNetworkMetered() { return android.net.NetworkCapabilities.metered; }
    """,
    "android.content.Context": """
        public static final int MODE_PRIVATE = 0;
        public static final String CONNECTIVITY_SERVICE = "connectivity";
        public final SharedPreferences prefs = new SharedPreferences();
        private final java.io.File dir;
        public Context(java.io.File dir) { this.dir = dir; }
        public java.io.File getFilesDir() { return dir; }
        public Context getApplicationContext() { return this; }
        public android.content.ContentResolver getContentResolver() { return cr; }
        public final android.content.ContentResolver cr = new android.content.ContentResolver();
        public int delete(android.net.Uri uri, String where, String[] args) { return 0; }
        public SharedPreferences getSharedPreferences(String name, int mode) { return prefs; }
        public Object getSystemService(String key) { return new android.net.ConnectivityManager(); }
        public <T> T getSystemService(Class<T> cls) {
            if (cls == android.os.PowerManager.class) return cls.cast(new android.os.PowerManager());
            return cls.cast(getSystemService(""));
        }
    """,
    "android.content.ContentResolver": """
        public android.database.Cursor query(android.net.Uri uri, String[] p, String w, String[] a, String s) { return new android.database.Cursor(); }
        public int delete(android.net.Uri uri, String w, String[] a) { return 0; }
    """,
    "android.database.Cursor": """
        // implements marker handled via inner check below
        public boolean moveToFirst() { return true; }
        public boolean isNull(int i) { return false; }
        public int getColumnCount() { return 1; }
        public int getInt(int i) { return 0; }
        public void close() {}
    """,
    "android.content.SharedPreferences": """
        final java.util.Properties props = new java.util.Properties();
        public SharedPreferences edit() { return this; }
        public void apply() {}
        public SharedPreferences remove(String k) { props.remove(k); return this; }
        public String getString(String k, String d) { return props.getProperty(k, d); }
        public int getInt(String k, int d) { return Integer.parseInt(getString(k, ""+d)); }
        public boolean getBoolean(String k, boolean d) { return Boolean.parseBoolean(getString(k, ""+d)); }
        public long getLong(String k, long d) { return Long.parseLong(getString(k, ""+d)); }
        public SharedPreferences putString(String k, String v) { props.setProperty(k,v); return this; }
        public SharedPreferences putBoolean(String k, boolean v) { return putString(k,""+v); }
        public SharedPreferences putLong(String k, long v) { return putString(k,""+v); }
        public SharedPreferences putInt(String k, int v) { return putString(k,""+v); }
    """,
}


def main():
    (ROOT / ".tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="manager-") as work:
        sources = [SRC / (name + ".java") for name in (
            "GeneralDownloadManager", "TransferWakeLock", "NetPolicy", "NetHold", "GeneralFileTransfer", "GeneralFilePlan", "RetryBudget", "RangeFile", "DiskSpace",
            "SegmentedRangeDownloader", "Publication", "PublicationStoreSupport", "ComicResourceBudget",
            "TaskSnapshot", "TransferQueue", "TaskIndex",
        )]
        for qualified, body in STUBS.items():
            package, name = qualified.rsplit(".", 1)
            file = Path(work, name + ".java")
            if qualified == "android.database.Cursor":
                file.write_text(f"package {package}; public class {name} implements java.io.Closeable {{ {body} }}", encoding="utf-8")
            else:
                file.write_text(f"package {package}; public class {name} {{ {body} }}", encoding="utf-8")
            sources.append(file)
        subprocess.run(["javac", "-encoding", "UTF-8", "-d", work, *sources,
                        TEST / "PublicationChecks.java", TEST / "GeneralManagerChecks.java"],
                       check=True, timeout=60)
        # Keep hostname checks local too. HTTPS bodies already come from the Java fixture.
        hosts = Path(work, "fixture-hosts")
        hosts.write_text("198.51.100.20 example.org\n", encoding="ascii")
        subprocess.run(["java", "-Xmx256m", f"-Djdk.net.hosts.file={hosts}", "-cp", work,
                        "app.link.mobile.GeneralManagerChecks", work],
                       check=True, timeout=40)

        # --- A07: Verify REAL GeneralTransferService.resolvePauseTarget against android.jar ---
        import os
        sdk = Path(os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or r"E:\AndroidSdk")
        platforms = sorted((sdk / "platforms").glob("android-*/android.jar"))
        if platforms:
            a07_work = Path(work, "a07")
            a07_work.mkdir()
            a07_test = Path(a07_work, "A07ServiceSessionChecks.java")
            a07_test.write_text("""package app.link.mobile;
import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import sun.misc.Unsafe;

public final class A07ServiceSessionChecks {
    static void check(boolean ok, String msg) { if (!ok) throw new AssertionError(msg); }
    public static void main(String[] args) throws Exception {
        Field uf = Unsafe.class.getDeclaredField("theUnsafe");
        uf.setAccessible(true);
        Unsafe u = (Unsafe) uf.get(null);
        GeneralDownloadManager mgr = (GeneralDownloadManager) u.allocateInstance(GeneralDownloadManager.class);
        GeneralDownloadManager.Session sessionA = mgr.new Session();
        GeneralDownloadManager.Session sessionB = mgr.new Session();
        check(sessionA.token != sessionB.token && sessionA.token > 0 && sessionB.token > 0, "distinct positive tokens");

        // 1) Owner is B; stale notification from A (lookedUp=null) MUST NOT pause B!
        check(GeneralTransferService.resolvePauseTarget(sessionA.token, sessionB, null) == null,
                "A07 stale token A must not resolve to replacement owner B");
        // 2) Owner is B; stale notification from A even if lookedUp were A MUST NOT pause B!
        check(GeneralTransferService.resolvePauseTarget(sessionA.token, sessionB, sessionA) == null,
                "A07 mismatched token A must not bypass owner B");
        // 3) Owner is B; valid notification with B's token resolves to B!
        check(GeneralTransferService.resolvePauseTarget(sessionB.token, sessionB, sessionB) == sessionB,
                "A07 matching token B must resolve to owner B");
        // 4) Zero/negative/missing token rejected even when owner is B!
        check(GeneralTransferService.resolvePauseTarget(0L, sessionB, sessionB) == null,
                "A07 missing token 0 must be rejected");
        // 5) Service recreated (owner == null): live lookedUp matching token B is accepted, stale A (lookedUp=null) rejected!
        check(GeneralTransferService.resolvePauseTarget(sessionB.token, null, sessionB) == sessionB,
                "A07 recreated service accepts live lookedUp matching token");
        check(GeneralTransferService.resolvePauseTarget(sessionA.token, null, null) == null,
                "A07 recreated service rejects stale absent token");
        check(GeneralTransferService.resolvePauseTarget(sessionA.token, null, sessionB) == null,
                "A07 recreated service rejects token/session mismatch");
        System.out.println("PASS A07 GeneralTransferService.resolvePauseTarget (7 assertions)");
    }
}
""", encoding="utf-8")
            a07_sources = [SRC / (name + ".java") for name in (
                "GeneralTransferService", "GeneralDownloadManager", "GeneralStore", "Publication",
                "PublicationStoreSupport", "ComicResourceBudget", "TransferWakeLock", "NetPolicy",
                "NetHold", "NetGuard", "GeneralFileTransfer", "GeneralFilePlan", "RetryBudget", "RangeFile",
                "DiskSpace", "SegmentedRangeDownloader", "ResumeLink", "TaskSnapshot", "TransferQueue",
                "TaskIndex", "Sources", "SiteAuth", "JoinTracks", "FastMp4", "CnMediaModels",
                "CnMediaGuard", "TrackMerger", "MediaPublication", "TransferService",
                "PublicMedia", "RecoveryPlan", "DirectBatch", "DocumentCopy", "BiliSidecar",
                "WebStreams", "SingleFileIntegrity", "BiliMultiSelect", "ShareParser",
            )]
            # Only compile what GeneralTransferService directly needs (no MainActivity/Compose):
            # Stub MainActivity & TransferService.CHANNEL cleanly if needed? Actually GeneralTransferService only references MainActivity.class and TransferService.CHANNEL!
            Path(a07_work, "MainActivity.java").write_text("package app.link.mobile; public class MainActivity {}", encoding="utf-8")
            Path(a07_work, "TransferService.java").write_text('package app.link.mobile; public class TransferService { static final String CHANNEL = "transfers"; }', encoding="utf-8")
            a07_min_sources = [SRC / (name + ".java") for name in (
                "GeneralTransferService", "GeneralDownloadManager", "GeneralStore", "Publication",
                "PublicationStoreSupport", "ComicResourceBudget", "TransferWakeLock", "NetPolicy",
                "NetHold", "NetGuard", "GeneralFileTransfer", "GeneralFilePlan", "RetryBudget", "RangeFile",
                "DiskSpace", "SegmentedRangeDownloader", "ResumeLink",
            )] + [Path(a07_work, "MainActivity.java"), Path(a07_work, "TransferService.java"), a07_test]
            subprocess.run([
                "javac", "-J-Duser.language=en", "-J-Xmx256m", "-encoding", "UTF-8",
                "-d", str(a07_work), "-cp", str(platforms[-1]), *map(str, a07_min_sources),
            ], check=True, timeout=60)
            subprocess.run([
                "java", "-Xmx256m", "-cp", os.pathsep.join([str(a07_work), str(platforms[-1])]),
                "app.link.mobile.A07ServiceSessionChecks",
            ], check=True, timeout=20)


if __name__ == "__main__":
    main()
