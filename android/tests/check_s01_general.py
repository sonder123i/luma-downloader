"""Run S01 general-file queue scheduler checks with minimal deterministic Android/provider doubles in a fresh JVM."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "android/src/app/link/mobile"
TEST = ROOT / "android/tests"
sys.path.insert(0, str(TEST))
from check_general_manager import STUBS  # noqa: E402  (module only runs main under __main__)

GENERAL_STORE_DOUBLE = """
package app.link.mobile;
import java.io.*;

final class GeneralStore implements Publication.Store {
    final File folder;
    private final android.content.Context context;
    private final String key, id;
    private byte[] data;
    private boolean pending;
    private String uri, displayName;

    GeneralStore(android.content.Context c, String id) {
        this.context = c;
        this.id = id;
        this.key = "pub." + id;
        this.folder = new File(c.getFilesDir(), "general-transfers/" + id);
        this.folder.mkdirs();
    }

    @Override public boolean markerExists(Publication p) { return uri != null && pending; }
    @Override public String insert(Publication p) {
        uri = "content://media/external/downloads/" + id;
        data = null;
        pending = true;
        return uri;
    }
    @Override public OutputStream output(String u) {
        final java.io.ByteArrayOutputStream buf = new java.io.ByteArrayOutputStream();
        return new OutputStream() {
            @Override public void write(int b) { buf.write(b); }
            @Override public void write(byte[] b, int off, int len) { buf.write(b, off, len); }
            @Override public void close() { data = buf.toByteArray(); }
        };
    }
    @Override public InputStream input(String u) { return data == null ? null : new ByteArrayInputStream(data); }
    @Override public Publication.Row inspect(Publication p) {
        if (uri == null || data == null) return null;
        return new Publication.Row(pending, pending ? p.marker() : (displayName != null ? displayName : p.candidate(0)));
    }
    @Override public void cancelPending(Publication p) { pending = false; data = null; uri = null; }
    @Override public void publish(Publication p) { pending = false; }
    @Override public boolean index(String u, String name) {
        uri = u; displayName = name; pending = false;
        context.prefs.putString(key + ".uri", u).putString(key + ".name", name);
        return true;
    }
    @Override public void clean() { data = null; }
    String publishedUri() { return context.prefs.getString(key + ".uri", null); }
    String publishedName() { return context.prefs.getString(key + ".name", null); }
    PublicationStoreSupport.ReceiptStatus receiptStatus() {
        String u = publishedUri();
        if (u == null) return PublicationStoreSupport.ReceiptStatus.UNPUBLISHED;
        return data != null ? PublicationStoreSupport.ReceiptStatus.PRESENT : PublicationStoreSupport.ReceiptStatus.MISSING_AFTER_PUBLISH;
    }
    Publication.State reconcile() {
        Publication.State result = Publication.recover(folder, this);
        if (result != Publication.State.FREE) return result;
        return publishedUri() != null ? Publication.State.SAVED : Publication.State.FREE;
    }
    String findLegacyProduct(String name, long size) { return null; }
}
"""


def main():
    (ROOT / ".tmp").mkdir(exist_ok=True)
    java_home = os.environ.get("JAVA_HOME") or r"D:\jdk21"
    jdk_bin = Path(java_home) / "bin"
    javac = jdk_bin / ("javac.exe" if os.name == "nt" else "javac")
    java = jdk_bin / ("java.exe" if os.name == "nt" else "java")
    with tempfile.TemporaryDirectory(dir=ROOT / ".tmp", prefix="s01-general-") as work:
        sources = [SRC / (name + ".java") for name in (
            "GeneralDownloadManager", "TransferWakeLock", "NetPolicy", "NetHold", "GeneralFileTransfer",
            "GeneralFilePlan", "RetryBudget", "RangeFile", "DiskSpace", "SegmentedRangeDownloader", "Publication",
            "PublicationStoreSupport", "ComicResourceBudget", "TaskSnapshot", "TransferQueue", "TaskIndex",
        )]
        stubs = dict(STUBS)
        stubs["app.link.mobile.GeneralStore"] = GENERAL_STORE_DOUBLE
        for qualified, body in stubs.items():
            package, name = qualified.rsplit(".", 1)
            file = Path(work, name + ".java")
            if qualified in ("android.database.Cursor", "app.link.mobile.GeneralStore"):
                if qualified == "android.database.Cursor":
                    content = f"package {package}; public class {name} implements java.io.Closeable {{ {body} }}"
                else:
                    content = body
            else:
                content = f"package {package}; public class {name} {{ {body} }}"
            file.write_text(content, encoding="utf-8")
            sources.append(file)
        subprocess.run(
            [str(javac), "-J-Xmx256m", "-encoding", "UTF-8", "-d", work, *sources, TEST / "S01GeneralChecks.java"],
            check=True, timeout=60,
        )
        subprocess.run(
            [str(java), "-Xmx256m", "-cp", work, "app.link.mobile.S01GeneralChecks", work],
            check=True, timeout=60,
        )


if __name__ == "__main__":
    main()
