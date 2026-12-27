"""Compile and run the real NetGuard.java with controllable framework stubs."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "android/src/app/link/mobile"
TEST = ROOT / "android/tests"

STUBS = {
    "android.os.Looper": 'public static Looper getMainLooper() { return new Looper(); }',
    "android.os.Handler": """
        private static final java.util.List<Runnable> QUEUE = new java.util.ArrayList<>();
        public Handler() {}
        public Handler(Looper l) {}
        public boolean postDelayed(Runnable r, long delayMillis) { synchronized (QUEUE) { QUEUE.add(r); } return true; }
        public boolean post(Runnable r) { r.run(); return true; }
        public void removeCallbacks(Runnable r) { synchronized (QUEUE) { QUEUE.remove(r); } }
        public static void runAllScheduled() {
            java.util.List<Runnable> copy;
            synchronized (QUEUE) { copy = new java.util.ArrayList<>(QUEUE); QUEUE.clear(); }
            for (Runnable r : copy) r.run();
        }
        public static int pendingCount() { synchronized (QUEUE) { return QUEUE.size(); } }
    """,
    "android.net.Network": "",
    "android.os.Build": "public static class VERSION { public static final int SDK_INT = 31; }",
    "android.net.NetworkCapabilities": """
        public static final int NET_CAPABILITY_NOT_METERED = 11, NET_CAPABILITY_INTERNET = 12,
            NET_CAPABILITY_TEMPORARILY_NOT_METERED = 25, TRANSPORT_WIFI = 1, TRANSPORT_CELLULAR = 0,
            TRANSPORT_VPN = 4, TRANSPORT_ETHERNET = 3;
        public static volatile boolean metered = false;
        public boolean hasCapability(int c) { return c == NET_CAPABILITY_NOT_METERED ? !metered : c == NET_CAPABILITY_INTERNET; }
        public boolean hasTransport(int t) { return t == (metered ? TRANSPORT_CELLULAR : TRANSPORT_WIFI); }
    """,
    "android.net.ConnectivityManager": """
        public Network activeNetwork = new Network();
        public NetworkCapabilities caps = new NetworkCapabilities();
        public NetworkCallback callback;
        public static class NetworkCallback {
            public void onAvailable(Network n) {}
            public void onCapabilitiesChanged(Network n, NetworkCapabilities c) {}
            public void onLost(Network n) {}
        }
        public Network getActiveNetwork() { return activeNetwork; }
        public NetworkCapabilities getNetworkCapabilities(Network n) { return caps; }
        public boolean isActiveNetworkMetered() { return NetworkCapabilities.metered; }
        public void registerDefaultNetworkCallback(NetworkCallback cb, android.os.Handler h) { callback = cb; }
    """,
    "android.content.SharedPreferences": """
        public String getString(String k, String d) { return android.content.Context.prefs.getProperty(k, d); }
        public boolean getBoolean(String k, boolean d) { return Boolean.parseBoolean(getString(k, "" + d)); }
        public android.content.SharedPreferences edit() { return this; }
        public android.content.SharedPreferences putString(String k, String v) { android.content.Context.prefs.setProperty(k, v); return this; }
        public android.content.SharedPreferences putBoolean(String k, boolean v) { android.content.Context.prefs.setProperty(k, "" + v); return this; }
        public void apply() {}
    """,
    "android.content.Context": """
        public static final int MODE_PRIVATE = 0;
        public static final String CONNECTIVITY_SERVICE = "connectivity";
        public static final java.util.Properties prefs = new java.util.Properties();
        private final android.net.ConnectivityManager cm = new android.net.ConnectivityManager();
        public Context(Object unused) {}
        public Context getApplicationContext() { return this; }
        public android.content.SharedPreferences getSharedPreferences(String n, int m) { return new android.content.SharedPreferences(); }
        public Object getSystemService(String name) { return cm; }
        public <T> T getSystemService(Class<T> cls) { return cls.cast(cm); }
    """,
}


def main():
    (ROOT / ".tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="netguard-") as work:
        work = Path(work)
        sources = [SRC / "NetGuard.java", SRC / "NetPolicy.java", TEST / "NetGuardChecks.java"]
        for qualified, body in STUBS.items():
            package, name = qualified.rsplit(".", 1)
            f = work / (name + ".java")
            f.write_text(body if not body.strip() else f"package {package}; public class {name} {{ {body} }}", encoding="utf-8")
            if not body.strip():
                f.write_text(f"package {package}; public class {name} {{}}", encoding="utf-8")
            sources.append(f)
        subprocess.run(["javac", "-encoding", "UTF-8", "-d", str(work), *map(str, sources)],
                       check=True, timeout=60)
        subprocess.run(["java", "-Xmx256m", "-cp", str(work), "app.link.mobile.NetGuardChecks"],
                       check=True, timeout=30)


if __name__ == "__main__":
    main()
