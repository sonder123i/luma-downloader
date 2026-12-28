"""Explicit M1 device test runner. No uninstall, update, or clearing of pre-existing packages."""
import hashlib
from pathlib import Path
import queue
import secrets
import subprocess
import sys
import threading
import time
import zipfile

root = Path(__file__).resolve().parents[1]
work = root / "build/m1-device"
sdk = Path(sys.argv[1])
tools = sdk / "build-tools/36.0.0"
android = sdk / "platforms/android-36/android.jar"
adb = sdk / "platform-tools/adb.exe"
selector = ["-s", "emulator-5578"] if "--emulator" in sys.argv else ["-d"]
src = root / "android/tests/m1_app"
target = "app.link.mobile.m1verify"
probe = "app.link.mobile.m1probe"
test_apk = work / "probe.apk"
app = work / "candidate/outputs/apk/dev/link-mobile-dev.apk"


def run(*args, timeout=30):
    p = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout)
    if p.returncode:
        raise RuntimeError((p.stdout[-300:], p.stderr[:650]))
    return p.stdout.strip()


def device(*args, **kw):
    return run(adb, *selector, *args, **kw)


def build():
    out = work / ("probe-" + secrets.token_hex(4))
    out.mkdir()
    classes = next((work / "candidate/intermediates/javac/dev").rglob("GeneralDownloadManager.class")).parents[3]
    run("javac", "-J-Xmx512m", "-encoding", "UTF-8", "--release", "17", "-cp", f"{android};{classes}",
        "-d", out, src / "M1Probe.java")
    run("java", "-Xmx512m", "-cp", tools / "lib/d8.jar", "com.android.tools.r8.D8", "--lib", android,
        "--classpath", classes, "--min-api", "31", "--output", out, *out.rglob("*.class"))
    unsigned = out / "unsigned.apk"
    run(tools / "aapt2.exe", "link", "-I", android, "--manifest", src / "AndroidManifest.xml",
        "--min-sdk-version", "31", "--target-sdk-version", "35", "-o", unsigned)
    with zipfile.ZipFile(unsigned, "a") as archive:
        archive.write(out / "classes.dex", "classes.dex")
    aligned = out / "aligned.apk"
    run(tools / "zipalign.exe", "-f", "4", unsigned, aligned)
    sign = ["java", "-Xmx512m", "-jar", tools / "lib/apksigner.jar"]
    run(*sign, "sign", "--ks", root / ".tmp/a01/debug.keystore", "--ks-pass", "pass:android",
        "--out", test_apk, aligned)
    for apk in (app, test_apk):
        run(*sign, "verify", apk)
        print(apk.name, sha(apk))


def sha(apk):
    with apk.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def installed(pkg):
    if "package:" + pkg not in device("shell", "pm", "list", "packages", pkg).splitlines():
        return ""
    return device("shell", "pm", "path", pkg).removeprefix("package:")


def confirm(pkg, apk):
    path = installed(pkg)
    if not path.startswith("/data/app/") or device("shell", "sha256sum", path).split()[0] != sha(apk):
        raise RuntimeError("unexpected device APK")


def install(pkg, apk):
    if installed(pkg):
        confirm(pkg, apk)
        return
    result = device("install", "-t", "--no-streaming", apk, timeout=90)
    if "Success" not in result:
        raise RuntimeError(result[-200:])
    confirm(pkg, apk)
    print("verified", pkg, flush=True)


def replace_fixture(pkg, apk, previous):
    """Only replace our own earlier test build in one of the two disposable AVDs."""
    if selector[0] != "-s":
        raise RuntimeError("Test AVD required")
    path = installed(pkg)
    if not path:
        install(pkg, apk)
        return
    digest = device("shell", "sha256sum", path).split()[0]
    if digest != sha(apk):
        if digest not in previous:
            raise RuntimeError("Unrecognized installed test artifact")
        assert "Success" in device("install", "-r", "-t", apk, timeout=90)
    confirm(pkg, apk)


def services():
    return device("shell", "dumpsys", "activity", "services", target)


def restricted(key):
    """Apply a reversible per-app restriction on a dedicated AVD only."""
    if selector[0] != "-s":
        raise RuntimeError("Test AVD required")
    op = "RUN_ANY_IN_BACKGROUND"
    before = device("shell", "cmd", "appops", "get", target, op)
    previous = before.split("Default mode: ")[-1].strip() if "No operations" in before else before.split(op+": ")[-1].split(";")[0].strip()
    if previous not in ("default", "allow", "ignore"):
        raise RuntimeError("Unknown app-op, leaving unchanged")
    try:
        device("shell", "cmd", "appops", "set", target, op, "ignore")
        assert op + ": ignore" in device("shell", "cmd", "appops", "get", target, op)
        # Explicit MODE_DEFAULT can still report restricted. Test the user's
        # re-allow operation first, then restore the original mode in finally.
        phase("restricted", key, restore_op="allow")
    finally:
        device("shell", "cmd", "appops", "set", target, op, previous)


def cached_reclaim(key):
    # Prepare a durable paused task. Only the next, ordinary UI process is
    # reclaimed by ActivityManager. Never claim LMK of an active service.
    phase("cut", key)
    device("shell", "am", "start", "-W", "-n", target+"/app.link.mobile.MainActivity")
    pid = device("shell", "pidof", target)
    assert pid.isdigit()
    uid = device("shell", "pm", "list", "packages", "-U", target).split("uid:")[-1].strip()
    assert uid.isdigit()
    device("shell", "input", "keyevent", "KEYCODE_HOME")
    # Displace LAST_ACTIVITY without touching any setting.
    device("shell", "am", "start", "-W", "-a", "android.settings.SETTINGS")
    device("shell", "input", "keyevent", "KEYCODE_HOME")
    for _ in range(40):
        state = device("shell", "am", "get-uid-state", uid)
        if "CACHED" in state.upper():
            break
        time.sleep(.5)
    else:
        raise AssertionError("not cached: " + state[:80])
    assert "GeneralTransferService" not in services()
    device("shell", "am", "kill", target)
    for _ in range(20):
        if device("shell", "pidof " + target + " || true") == "":
            break
        time.sleep(.4)
    else:
        raise AssertionError("background process not reclaimed")
    print("cached process reclaimed", state, flush=True)
    phase("resume", key)


def phase(mode, key, expected_permission=None, restore_op=None, wire=None):
    print(mode, flush=True)
    network_test = mode in ("offline", "outage", "radio")
    if mode in ("lock", "cut", "home", "resume", "thaw", "restricted") or network_test or wire:
        device("shell", "input", "keyevent", "KEYCODE_WAKEUP")
        if selector[0] == "-s":
            device("shell", "input", "swipe", "500", "1800", "500", "400", "400")
        for _ in range(20):
            if "mWakefulness=Awake" in device("shell", "dumpsys", "power"):
                break
            time.sleep(.25)
        else:
            raise RuntimeError("device did not wake")
    proc = subprocess.Popen([adb, *selector, "shell", "am", "instrument", "-w", "-r", "-e", "phase", mode,
                             "-e", "key", key, *(wire.options() if wire else []), probe+"/app.link.mobile.M1Probe"],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    lines = queue.Queue()

    def read():
        for line in proc.stdout:
            lines.put(line.strip())
        lines.put(None)

    threading.Thread(target=read, daemon=True).start()
    deadline = time.monotonic()+(110 if mode in ("thaw", "outage") else 75)
    thawed = False
    sleeping = stopped = passed = verified = started = offline = reconnected = False
    waiting_bytes = None
    checked = expected_permission is None
    try:
        while True:
            line = lines.get(timeout=max(1,deadline-time.monotonic()))
            if line is None:
                if proc.wait(timeout=5) != 0:
                    raise RuntimeError("ADB connection ended during instrumentation")
                break
            if "m1=" in line or "result=" in line or "INSTRUMENTATION_FAILED" in line:
                print(line[:220], flush=True)
            if "m1=permission " in line and expected_permission is not None:
                value = str(expected_permission).lower()
                checked = line.endswith(f"permission {value} enabled {value}")
                assert checked, "permission not applied"
            if line.endswith("m1=background") and mode == "restricted":
                device("shell", "input", "keyevent", "KEYCODE_HOME")
            if "m1=blocked " in line and mode == "restricted":
                assert "isForeground=true" not in services()
                device("shell", "cmd", "appops", "set", target, "RUN_ANY_IN_BACKGROUND", restore_op)
                restore_op = None
            if "m1=running " in line:
                state = services()
                started = "GeneralTransferService" in state and "isForeground=true" in state
                assert started, "missing foreground service"
                if selector[0] == "-s":
                    service = next(row for row in state.splitlines() if "isForeground=true" in row)
                    tokens = service.split("foregroundNoti=")[0].split()
                    assert "foregroundId=35" in tokens and any(
                        item in ("types=40000000", "types=0x40000000") for item in tokens
                    ), "unexpected foreground fields: " + str(tokens[:5])
                if mode in ("home", "lock", "thaw", "active", "wire") or network_test:
                    device("shell", "input", "keyevent", "KEYCODE_HOME")
                if mode in ("lock", "thaw"):
                    device("shell", "input", "keyevent", "KEYCODE_SLEEP")
                    sleeping = True
                if mode == "radio-usb":
                    time.sleep(2)
                    wire.brief_outage()
                    offline = True
                elif network_test:
                    assert selector[0] == "-s"
                    assert device("shell", "settings", "get", "global", "airplane_mode_on") == "0"
                    time.sleep(2)
                    offline = True
                    device("shell", "cmd", "connectivity", "airplane-mode", "enable")
            if "m1=waiting " in line and offline:
                waiting_bytes = int(line.split()[-1])
                assert waiting_bytes > 0
                if mode == "radio-usb":
                    offline = False  # already restored on device
                    reconnected = True
                if mode in ("offline", "radio"):
                    time.sleep(3)
            if offline and (("m1=waiting " in line and mode in ("offline","radio")) or "m1=stable 8 " in line):
                assert "isForeground=true" in services()
                device("shell", "cmd", "connectivity", "airplane-mode", "disable")
                offline = False
                reconnected = True
            if "m1=locked " in line and mode == "thaw":
                assert sleeping and started
                pid = device("shell", "pidof", target)
                assert pid.isdigit()
                time.sleep(43)
                state = device("shell", "logcat -d -t 10000 | grep OplusHansManager | grep app.link.mobile.m1verify || true")
                frozen = any("freeze uid:" in row and "unfreeze" not in row.lower()
                             and target in row and f"[{pid}]" in row and "LcdOff" in row
                             for row in state.splitlines())
                print("OEM freeze observed", frozen, flush=True)
                device("shell", "input", "keyevent", "KEYCODE_WAKEUP")
                device("shell", "am", "start", "-n", target+"/app.link.mobile.MainActivity")
                sleeping = False
                thawed = frozen and device("shell", "pidof", target) == pid
            if "m1=locked " in line and mode == "lock":
                assert sleeping and started, "keyguard present before explicit sleep"
                assert "isForeground=true" in services(), "service lost on lock"
            if line.endswith("m1=selfKill") and mode == "active":
                wire.self_kill = True
            if "m1=active " in line and mode == "active":
                assert started and "isForeground=true" in services()
                wire.reclaim(*line.split()[-3:])
                stopped = True
            if "m1=cut " in line or line.endswith("m1=pending"):
                device("shell", "am", "force-stop", target)
                stopped = True
            if "m1=verified " in line:
                verified = True
                if mode in ("radio","radio-usb"):
                    assert wire.offsets[-1] == waiting_bytes
                elif network_test:
                    assert int(line.split()[-2]) == waiting_bytes, "unexpected resume offset"
                if mode == "lock":
                    assert line.endswith(" true"), "no keyguard"
                    assert "mWakefulness=Awake" not in device("shell", "dumpsys", "power"), "screen woke"
            if "result=PASS" in line:
                passed = True
        if mode in ("pending", "cut", "active"):
            assert stopped and (mode == "pending" or started)
        else:
            assert passed and checked and (mode == "recover" or (started and verified))
            assert not (network_test or mode == "radio-usb") or reconnected
            assert mode != "thaw" or thawed, "freeze not confirmed"
            assert restore_op is None, "missing blocked-start evidence"
        assert "GeneralTransferService" not in services()
    finally:
        if offline and mode != "radio-usb":
            device("shell", "cmd", "connectivity", "airplane-mode", "disable")
        if sleeping:
            device("shell", "input", "keyevent", "KEYCODE_WAKEUP")
        if proc.poll() is None and not passed:
            device("shell", "am", "force-stop", target)
            proc.wait(timeout=8)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Device checks require assertions")
    if "--emulator" in sys.argv:
        assert device("emu", "avd", "name").splitlines()[0] in ("LumaM1test", "LumaP034")
        sys.argv.remove("--emulator")
    for action in sys.argv[2:]:
        if action in ("wire", "radio", "active", "radio-usb"):
            from scripts.m1_wire import check
            confirm(target, app)
            confirm(probe, test_apk)
            check(action, "m1"+secrets.token_hex(8), phase, device, target, selector[0]=="-s", root)
        elif action == "build":
            build()
        elif action in ("update-probe", "update-avd"):
            if action == "update-avd":
                replace_fixture(target, app, {"34150475aae65955f52b240855344fc089818d027e1063e1ecc541a05b58c243"})
            replace_fixture(probe, test_apk, {
                "0215a28b41f27f97527af52e0183df49020feb31f4a9d62c39301366a5e1a49b",
                "2c5757af225001b6905168e32dab8333b16c6da40d92736343a78f43f1e83b50",
                "251977b38b18dd936335344b0ca22cfa995c52d88e8d68cac8335eaf56421269",
                "7268949355d43741a4a23f60da016749fd38c398972369dd2d08f721ce6c7a28",
                "1b66886937b8d89269fbb9ce4dd41ebd513cbd77e9710e613c6424cd2845e9e3",
            })
        elif action == "install":
            install(target, app)
            install(probe, test_apk)
        else:
            confirm(target, app)
            confirm(probe, test_apk)
            key = "m1" + secrets.token_hex(8)
            if action == "cached":
                cached_reclaim(key)
                continue
            if action == "restricted":
                restricted(key)
                continue
            if action in ("deny", "allow"):
                assert selector[0] == "-s"
                device("shell", "pm", "grant" if action == "allow" else "revoke",
                       target, "android.permission.POST_NOTIFICATIONS")
                phase("home", key, action == "allow")
                continue
            if action in ("offline", "outage"):
                assert selector[0] == "-s"
                phase(action, key)
                continue
            for mode in {"pending": ("pending","recover"), "cut": ("cut","resume"),
                         "lock": ("lock",), "home": ("home",), "thaw": ("thaw",)}[action]:
                phase(mode, key)
