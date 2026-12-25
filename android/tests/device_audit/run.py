"""Run only on a fresh, dedicated LumaAudit35 emulator. No application data is cleared."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import time

PKG = "app.link.mobile.audit35"
ADB = Path(os.environ["ANDROID_HOME"]) / "platform-tools/adb.exe"
digest = hashlib.sha256(bytes(i % 251 for i in range(262144))).hexdigest()


def adb(*args, optional=False):
    result = subprocess.run([ADB, "-P", "5048", "-s", "emulator-5584", *args],
                            capture_output=True, timeout=60, text=True, encoding="utf8", errors="replace")
    if result.returncode and not optional:
        raise RuntimeError("adb command failed: " + args[0])
    return result.stdout.strip()


def run(key, action, status):
    adb("shell", "am", "force-stop", PKG)
    response = adb("shell", "am", "start", "-W", "-n", PKG+"/app.link.mobile.AuditActivity",
                   "--es", "key", key, "--es", "action", action)
    if "Error" in response:
        raise RuntimeError("Cannot start audit activity")
    for _ in range(70):
        result = adb("shell", "run-as", PKG, "cat", "files/result", optional=True)
        if result.startswith(key+"/"+action+" "):
            break
        time.sleep(.5)
    else:
        raise TimeoutError(key+"/"+action)
    print(result, flush=True)
    fields = result.split()
    if fields[1] != status:
        raise RuntimeError("Unexpected result")
    if status == "PASS" and fields[-1] != digest:
        raise RuntimeError("Wrong output bytes")
    if status == "STOP" and key != "bili":
        row = adb("shell", "content", "query", "--uri", fields[2], "--projection", "is_pending")
        print("shell visibility:", row[:80], flush=True)
        if key == "before":
            if "is_pending=0" in row:
                raise RuntimeError("premature publication")
        elif "is_pending=0" not in row:
            raise RuntimeError("published row missing")
    adb("shell", "am", "force-stop", PKG)
    return fields[2] if len(fields)>2 else None


def main():
    if adb("emu", "avd", "name").splitlines()[0] != "LumaAudit35":
        raise RuntimeError("Dedicated AVD required")
    if adb("shell", "getprop", "ro.build.version.sdk") != "35":
        raise RuntimeError("Requires API 35")
    if adb("shell", "pm", "path", PKG, optional=True):
        raise RuntimeError("Use a fresh AVD, fixture already installed")
    if len(sys.argv)!=2 or not re.fullmatch(r"\.tmp/audit35-[a-f0-9]{12}",sys.argv[1]):
        raise ValueError("Provide prepare.py output directory from repository root")
    apk = Path(sys.argv[1])/"build/outputs/apk/debug/link-mobile-debug.apk"
    aapt = ADB.parents[1]/"build-tools/36.0.0/aapt.exe"
    info = subprocess.check_output([aapt, "dump", "badging", apk], encoding="utf8", errors="replace")
    if "package: name='"+PKG+"'" not in info or "android.permission.INTERNET" in info:
        raise RuntimeError("Unexpected fixture identity or network permission")
    print("fixture SHA256", hashlib.sha256(apk.read_bytes()).hexdigest(), flush=True)
    if "Success" not in adb("install","-t",str(apk)):
        raise RuntimeError("Install failed")
    exercise(("before","after","commit","bili"), set())


def exercise(keys, uris):
    for key in keys:
        initial = run(key,key,"STOP")
        if key=="bili":
            run(key,"missing","BLOCKED")
            run(key,"lower","BLOCKED")
        target = run(key,"resume" if key=="bili" else "verify","PASS")
        if target in uris or (key!="bili" and initial!=target):
            raise RuntimeError("Unexpected URI")
        uris.add(target)
        if key=="after":
            for mode in ("denied","nullfd"):
                if run(key,mode,"PASS")!=target:
                    raise RuntimeError("Lost index")
        if run(key,"again","PASS") != target:
            raise RuntimeError("Repeated restart changed URI")
        rows = adb("shell","content","query","--uri","content://media/external/downloads",
                   "--projection","_id:is_pending:owner_package_name:relative_path")
        # Downloads also returns the directory itself. Count every owned row,
        # including unexpected pending rows, and compare the exact ID set.
        owned = [line for line in rows.splitlines() if "owner_package_name="+PKG+"," in line]
        ids = {row.split("_id=")[1].split(",")[0] for row in owned}
        if (ids != {uri.split("/")[-1] for uri in uris} or len(owned)!=len(uris)
                or any("is_pending=0," not in row or "relative_path=Download/Link/" not in row
                       for row in owned)):
            raise RuntimeError("Unexpected number of downloads on fresh AVD")
    print("PASS four tasks, four distinct files, stable URIs and digests")


if __name__ == "__main__":
    main()
