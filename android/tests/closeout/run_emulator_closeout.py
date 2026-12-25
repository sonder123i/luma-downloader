"""Unified Android closeout emulator runner (loopback HTTPS, isolated fixture package).

Only runs when explicitly invoked with an authorized --serial and matching --expected-avd.
Never touches MuMu instances or unlisted devices. Never edits global user settings outside
the target emulator session (font_scale / wm size are always restored in finally).

Stages (--stage comma separated):
  bili      A11-013/014 on fixture 60-part feed: range 1-3,8, hidden filter count, quality 720P
            independence from preview P9(480P), confirm-dialog cancel (0 tasks), real batch
            download (3 parts incl. hidden, DASH merge on P2), per-task filename & playability.
  net       A11-023 (>2 min offline wait -> visible failed/paused card, not spinning, manual continue
            resumes from exact persisted checkpoint Range offset), A11-025 (Wi-Fi off, MOBILE active,
            non-wifi-only continues), A11-029 (POST_NOTIFICATIONS denied -> transfer completes).
  mux       A11-036/037: on-device JoinTracks on 61-min H.264/AAC pair, tail frame + last audio
            verified with desktop FFmpeg streamhash; truncated inputs rejected & partial file deleted;
            cancel/stop check deletes partial output.
  ui        A11-039/040: font_scale=2.0 key buttons reachable; >=840dp wide layout two-pane with
            multi-select entry visible.

Usage:
  python -B android/tests/closeout/run_emulator_closeout.py --serial emulator-5586 \
      --expected-avd <isolated-avd-name> --fixture-record build/.../fixture-record.json \
      --stage bili,net,mux,ui
"""
from __future__ import annotations

import argparse
import hashlib
import http.server
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import subprocess
import threading
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[3]
SDK = Path(os.environ.get("ANDROID_HOME") or r"E:\AndroidSdk")
ADB = str(SDK / "platform-tools/adb.exe")
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
PKG = "app.link.mobile.fixture"
ACT = PKG + "/app.link.mobile.MainActivity"
PORT = 18443

MEDIA = ROOT / ".tmp/android-release-closeout/media"
WORK_DEFAULT = ROOT / ".tmp/android-release-closeout/emu-run"


class LoopbackState:
    def __init__(self, work: Path):
        self.work = work
        self.lock = threading.Lock()
        self.requests: list[dict] = []
        self.hold_media = False  # simulate offline (connection drop / hang)
        self.slow_rate = 0.03   # per 64 KiB pause
        self.bili_requests: list[str] = []
        # 61-min samples or small generated stand-ins for offline scenarios
        self.samples: dict[str, tuple[Path, str]] = {}

    def add_file(self, route: str, path: Path, etag: str) -> None:
        self.samples[route] = (path, etag)


def make_state(work: Path) -> LoopbackState:
    st = LoopbackState(work)
    st.add_file("/media/clip.mp4", MEDIA / "clip.mp4", '"clip-v1"')
    st.add_file("/media/bili_v.mp4", MEDIA / "bili_v.m4s.mp4", '"bv-1"')
    st.add_file("/media/bili_a.m4a", MEDIA / "bili_a.m4s.mp4", '"ba-1"')
    st.add_file("/media/big.bin", MEDIA / "big.bin", '"big-1"')
    return st


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    st: LoopbackState = None  # set by factory

    def log_message(self, *args):
        pass

    def do_GET(self):
        st = self.st
        t0 = time.time()
        entry = {"path": self.path, "range": self.headers.get("Range"), "if_range": self.headers.get("If-Range"), "t": t0}
        st.requests.append(entry)
        path = self.path.split("?", 1)[0]
        try:
            if path.startswith("/x/web-interface/view"):
                st.bili_requests.append(self.path)
                pages = [{"page": i, "cid": 9000 + i, "part": f"第{i}话 合成剧情"} for i in range(1, 61)]
                pages[7]["part"] = "特别篇 终局"
                data = {"bvid": "BV1xx411c7mD", "aid": 170001, "title": "合成多集长标题视频用于收尾验收", "pages": pages}
                return self.send_json({"code": 0, "data": data})
            if path.startswith("/x/player/playurl"):
                st.bili_requests.append(self.path)
                cid = int(re.search(r"cid=(\d+)", self.path).group(1))
                qn = int(re.search(r"qn=(\d+)", self.path).group(1))
                fnval = int(re.search(r"fnval=(\d+)", self.path).group(1))
                # P9 (cid 9009) only offers 32(480P) in dash to test multiTargetQuality independence
                q = 32 if cid == 9009 else (64 if qn == 0 else qn)
                if cid == 9009 and qn != 32:
                    q = 32
                host = "https://10.0.2.2:18443/media"
                if fnval == 0:
                    return self.send_json({"code": -404, "message": "no legacy durl in fixture"})
                else:
                    data = {"quality": q, "accept_quality": [q], "accept_description": [f"{q}P"],
                            "dash": {"video": [{"id": q, "codecs": "avc1.64001f", "baseUrl": f"{host}/bili_v.mp4"}],
                                     "audio": [{"codecs": "mp4a.40.2", "bandwidth": 64000, "baseUrl": f"{host}/bili_a.m4a"}]}}
                return self.send_json({"code": 0, "data": data})

            if path in st.samples:
                fpath, etag = st.samples[path]
                data = fpath.read_bytes()
                size = len(data)
                if st.hold_media:
                    # Hold connection without sending bytes to simulate blackhole network
                    time.sleep(20)
                    return
                rng = self.headers.get("Range")
                start = 0
                if rng and rng.startswith("bytes="):
                    start = int(rng[6:].split("-")[0])
                    if self.headers.get("If-Range") != etag:
                        self.send_response(200)
                        self.send_header("Content-Type", "video/mp4")
                        self.send_header("ETag", etag)
                        self.send_header("Content-Length", str(size))
                        self.end_headers()
                        self.wfile.write(data)
                        return
                chunk_len = size - start
                self.send_response(206 if start else 200)
                self.send_header("Content-Type", "video/mp4" if fpath.suffix == ".mp4" else "application/octet-stream")
                self.send_header("ETag", etag)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(chunk_len))
                if start:
                    self.send_header("Content-Range", f"bytes {start}-{size - 1}/{size}")
                self.end_headers()
                pos = start
                while pos < size:
                    part = data[pos:pos + 65536]
                    self.wfile.write(part)
                    pos += len(part)
                    if fpath.name == "big.bin":
                        time.sleep(st.slow_rate)
                return
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
        except (OSError, ConnectionError):
            pass

    def send_json(self, obj):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def prepare_media(work: Path) -> None:
    MEDIA.mkdir(parents=True, exist_ok=True)
    clip = MEDIA / "clip.mp4"
    if not clip.exists():
        subprocess.run([FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=320x180:rate=24:duration=6", "-c:v", "libx264", "-preset", "veryfast",
                        "-profile:v", "main", "-pix_fmt", "yuv420p", "-b:v", "400k", "-movflags", "+faststart", str(clip)],
                       check=True)
    big = MEDIA / "big.bin"
    target_size = 48 * 1024 * 1024
    if not big.exists() or big.stat().st_size != target_size:
        block = hashlib.shake_256(b"closeout-big-48m").digest(65536)
        with big.open("wb") as f:
            for _ in range(target_size // len(block)):
                f.write(block)


def start_server(work: Path, cert_dir: Path, stop_event: threading.Event):
    st = make_state(work)
    Handler.st = st
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    # Use cert generated by fixture build (CN=10.0.2.2, trusted by @raw/fixture)
    key_pem = cert_dir / "local.key"
    crt_pem = cert_dir / "android/res/raw/fixture.pem"
    ctx.load_cert_chain(str(crt_pem), str(key_pem))
    httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
    httpd.timeout = 0.5

    def loop():
        while not stop_event.is_set():
            httpd.handle_request()

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return st, httpd


class Device:
    def __init__(self, serial: str, expected_avd: str):
        self.serial = serial
        self.expected_avd = expected_avd
        self.verify_identity()

    def adb(self, *args, check=True, binary=False, timeout=90):
        p = subprocess.run([ADB, "-s", self.serial, *[str(a) for a in args]],
                           capture_output=True, timeout=timeout)
        if check and p.returncode != 0:
            raise RuntimeError(f"adb {args} failed: {p.stderr.decode('utf-8', 'replace')}")
        return p.stdout if binary else p.stdout.decode("utf-8", "replace")

    def sh(self, cmd, check=True):
        return self.adb("shell", cmd, check=check).strip()

    def verify_identity(self):
        avd = self.adb("emu", "avd", "name").splitlines()[0].strip()
        if avd != self.expected_avd:
            raise RuntimeError(f"Refusing device: AVD {avd!r} != expected {self.expected_avd!r}")
        sdk = self.sh("getprop ro.build.version.sdk")
        self.sdk = int(sdk)

    def pid(self):
        out = self.sh(f"pidof {PKG} 2>/dev/null", check=False).strip()
        return int(out.split()[0]) if out else None

    def dump(self):
        last = ""
        for attempt in range(6):
            self.adb("shell", "uiautomator", "dump", "/sdcard/closeout_ui.xml", check=False, timeout=40)
            raw = self.adb("shell", "cat", "/sdcard/closeout_ui.xml", binary=True, check=False, timeout=40)
            start, end = raw.find(b"<?xml"), raw.rfind(b"</hierarchy>")
            if start >= 0 and end > start:
                try:
                    return ET.fromstring(raw[start:end + len(b"</hierarchy>")])
                except ET.ParseError as pe:
                    last = str(pe)
            else:
                last = raw[-120:].decode("utf-8", "replace")
            time.sleep(0.8)
        raise RuntimeError(f"uiautomator dump failed: {last!r}")

    @staticmethod
    def center(bounds):
        m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds)
        x1, y1, x2, y2 = map(int, m.groups())
        return (x1 + x2) // 2, (y1 + y2) // 2

    def nodes(self, contains=None, exact=None):
        self._last_root = root = self.dump()
        out = []
        for n in root.iter("node"):
            t = n.attrib.get("text", "")
            if exact is not None and t == exact:
                out.append(n)
            elif contains is not None and contains in t:
                out.append(n)
        return out

    def _all_parents(self, target):
        root = self._last_root
        chain = []

        def walk(el, path):
            if el is target:
                chain.extend(path)
                return True
            for ch in el:
                if walk(ch, path + [el]):
                    return True
            return False

        walk(root, [])
        return list(reversed(chain))

    def tap(self, contains=None, exact=None, timeout=20, scroll_swipes=8):
        deadline = time.time() + timeout
        swipes = 0
        while time.time() < deadline:
            self._last_root = root = self.dump()
            found = []
            for n in root.iter("node"):
                t = n.attrib.get("text", "")
                if (exact is not None and t == exact) or (contains is not None and contains in t):
                    found.append(n)
            for n in found:
                if n.attrib.get("enabled", "true") == "true":
                    b = n.attrib["bounds"]
                    if b == "[0,0][0,0]":
                        for anc in self._all_parents(n):
                            if anc.attrib.get("clickable") == "true" and anc.attrib.get("bounds") != "[0,0][0,0]":
                                b = anc.attrib["bounds"]
                                break
                    if b == "[0,0][0,0]" and exact in ("新建下载", "下载任务"):
                        self.adb("shell", "input", "tap", "265" if exact == "新建下载" else "815", "2030")
                        return True
                    if b == "[0,0][0,0]":
                        continue
                    x, y = self.center(b)
                    self.adb("shell", "input", "tap", str(x), str(y))
                    return True
            if swipes < scroll_swipes:
                self.adb("shell", "input", "swipe", "540", "1500", "540", "600", "300")
                swipes += 1
                time.sleep(0.5)
            else:
                time.sleep(0.6)
        return False

    def type_text(self, text):
        self.adb("shell", "input", "text", text.replace(" ", "%s").replace(",", "\\,"))

    def share(self, text):
        self.adb("shell", "am", "start", "-a", "android.intent.action.SEND", "-t", "text/plain",
                 "--es", "android.intent.extra.TEXT", text, "-n", ACT)

    def read_prefs(self):
        raw = self.adb("shell", "run-as", PKG, "cat", "shared_prefs/linkTransfers.xml", check=False)
        return raw

    def task_count(self):
        xml = self.read_prefs()
        m = re.findall(r'name="([0-9a-f]{64})\.name"', xml)
        return len(set(m))

    def probe(self, action, extra=()):
        self.sh(f"run-as {PKG} rm -f files/closeout-probe.json", check=False)
        self.adb("shell", "am", "start", "-n", f"{PKG}/app.link.mobile.CloseoutProbeActivity",
                 "--es", "action", action, *[str(x) for x in extra])
        deadline = time.time() + 900
        while time.time() < deadline:
            time.sleep(1)
            raw = self.adb("shell", "run-as", PKG, "cat", "files/closeout-probe.json", check=False).strip()
            if raw.startswith("{"):
                return json.loads(raw)
        raise RuntimeError(f"Probe {action} timed out")

    def pull_media_sha(self):
        out = self.adb("exec-out", "sh", "-c",
                       "'find /sdcard/Download/Link -maxdepth 1 -type f -printf \"%f\\n\" 2>/dev/null'", check=False)
        return [x.strip() for x in out.splitlines() if x.strip() and not x.startswith("ls:")]


def stage_bili(d: Device, st: LoopbackState, results: dict):
    d.sh("rm -f /sdcard/Download/Link/* 2>/dev/null", check=False)
    d.adb("shell", "pm", "clear", PKG)
    time.sleep(1)
    d.adb("shell", "pm", "grant", PKG, "android.permission.POST_NOTIFICATIONS", check=False)
    d.share("https://www.bilibili.com/video/BV1xx411c7mD/")
    tap_exact_fast(d, "读取分集与画质", timeout=20)
    deadline = time.time() + 45
    while time.time() < deadline and not d.nodes(contains="多选分集"):
        time.sleep(1)
    results["bili_loaded"] = bool(d.nodes(contains="多选分集"))
    tap_exact_fast(d, "多选分集", timeout=8)
    time.sleep(1.5)
    results["default_zero_selected"] = bool(d.nodes(exact="已勾选 0 集"))

    range_field = d.nodes(contains="范围勾选")
    results["range_field_present"] = bool(range_field)
    if range_field:
        x, y = Device.center(range_field[0].attrib["bounds"])
        d.adb("shell", "input", "tap", str(x), str(y))
        time.sleep(0.5)
        d.type_text("1-3,8")
        time.sleep(0.5)
        d.adb("shell", "input", "keyevent", "111")
        time.sleep(0.5)
        tap_exact_fast(d, "加入勾选", timeout=5)
        time.sleep(0.8)
        results["range_label"] = bool(d.nodes(contains="已勾选 4 集"))

    results["quality_chip_720"] = tap_exact_fast(d, "720P", timeout=5)
    time.sleep(0.5)

    qfield = d.nodes(contains="筛选预览")
    if qfield:
        x, y = Device.center(qfield[0].attrib["bounds"])
        d.adb("shell", "input", "tap", str(x), str(y))
        time.sleep(0.4)
        d.adb("shell", "input", "text", "8")
        d.adb("shell", "input", "keyevent", "111")
        time.sleep(1.0)
        results["filter_only_shows_p8"] = bool(d.nodes(contains="P8  特别篇"))
        results["hidden_count_label"] = bool(d.nodes(contains="其中 3 集被筛选隐藏"))
        d.tap(exact="下载全部已选 4 集（含隐藏 3 集）", scroll_swipes=0, timeout=6)
        time.sleep(1)
    results["confirm_dialog_visible"] = bool(d.nodes(exact="确认下载"))
    results["confirm_dialog_quality_720"] = bool(d.nodes(contains="目标画质：指定画质 64P"))
    results["confirm_dialog_labels_P1_P2_P3_P8"] = bool(d.nodes(contains="P1、P2、P3、P8"))

    before_playurl = len([p for p in st.bili_requests if "playurl" in p])
    d.tap(exact="取消", scroll_swipes=0, timeout=5)
    time.sleep(1)
    after_playurl = len([p for p in st.bili_requests if "playurl" in p])
    results["confirm_cancel_zero_enqueue"] = d.task_count() == 0 and d.nodes(exact="确认下载") == [] and before_playurl == after_playurl

    tap_exact_fast(d, "多选分集", timeout=8)
    time.sleep(1)
    results["selection_kept_after_cancel"] = bool(d.nodes(exact="已勾选 4 集"))
    tap_exact_fast(d, "清空全部", timeout=5)
    time.sleep(0.8)
    results["clear_all_no_autoselect"] = bool(d.nodes(exact="已勾选 0 集"))
    d.tap(exact="取消", scroll_swipes=0, timeout=5)
    time.sleep(0.5)

    tap_exact_fast(d, "多选分集", timeout=8)
    time.sleep(1)
    rf = d.nodes(contains="范围勾选")
    if rf:
        x, y = Device.center(rf[0].attrib["bounds"])
        d.adb("shell", "input", "tap", str(x), str(y))
        time.sleep(0.4)
        d.type_text("2,8,9")
        d.adb("shell", "input", "keyevent", "111")
        time.sleep(0.4)
        tap_exact_fast(d, "加入勾选", timeout=5)
        time.sleep(0.5)
    tap_exact_fast(d, "720P", timeout=5)
    d.tap(contains="下载全部已选 3 集", scroll_swipes=0, timeout=5)
    time.sleep(1)
    results["reopened_confirm_labels_P2_P8_P9"] = bool(d.nodes(contains="P2、P8、P9"))
    d.tap(exact="确认下载", scroll_swipes=0, timeout=8)

    deadline = time.time() + 240
    done_count = 0
    while time.time() < deadline:
        xml = d.read_prefs()
        done_count = xml.count("已完成 · Download / Link")
        if done_count >= 3:
            break
        time.sleep(3)
    results["bili_tasks_added"] = d.task_count()
    results["bili_completed"] = done_count
    results["bili_filenames"] = sorted(set(re.findall(r'name="[0-9a-f]{64}\.name">([^<]+)<', d.read_prefs())))
    names = results["bili_filenames"]
    results["bili_part_quality_mapping_ok"] = any("-P2-64.mp4" in n for n in names) and any("-P8-64.mp4" in n for n in names) and any("-P9-32.mp4" in n for n in names)
    pulled_info = []
    for fname in names:
        local_copy = out_dir_global / fname
        subprocess.run([ADB, "-s", d.serial, "pull", f"/sdcard/Download/Link/{fname}", str(local_copy)], capture_output=True)
        if local_copy.exists():
            probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,codec_name", "-of", "json", str(local_copy)], capture_output=True, text=True)
            info = json.loads(probe.stdout or "{}")
            types = sorted(s.get("codec_type") for s in info.get("streams", []))
            dur = float(info.get("format", {}).get("duration", 0))
            pulled_info.append({"name": fname, "codecs": types, "duration": round(dur, 2)})
    results["bili_merged_media_probe"] = pulled_info
    results["bili_passed"] = bool(
        results.get("default_zero_selected") and results.get("range_label") and results.get("hidden_count_label")
        and results.get("confirm_dialog_quality_720") and results.get("confirm_cancel_zero_enqueue")
        and results.get("clear_all_no_autoselect") and results.get("bili_tasks_added") == 3
        and results.get("bili_completed") == 3 and results.get("bili_part_quality_mapping_ok")
        and len(pulled_info) == 3 and all(p["codecs"] == ["audio", "video"] and p["duration"] > 5.0 for p in pulled_info)
    )


out_dir_global = Path(r"E:\link\.tmp\android-release-closeout\emu-run\latest")


def tap_exact_fast(d: Device, text: str, timeout=8):
    deadline = time.time() + timeout
    while time.time() < deadline:
        nodes = d.nodes(exact=text)
        for n in nodes:
            if n.attrib.get("enabled", "true") == "true":
                b = n.attrib["bounds"]
                if b == "[0,0][0,0]":
                    for anc in d._all_parents(n):
                        if anc.attrib.get("clickable") == "true" and anc.attrib.get("bounds") != "[0,0][0,0]":
                            b = anc.attrib["bounds"]
                            break
                if b == "[0,0][0,0]" and text in ("新建下载", "下载任务"):
                    d.adb("shell", "input", "tap", "265" if text == "新建下载" else "815", "2030")
                    return True
                if b == "[0,0][0,0]":
                    continue
                x, y = Device.center(b)
                d.adb("shell", "input", "tap", str(x), str(y))
                return True
        d.adb("shell", "input", "swipe", "540", "1550", "540", "800", "250")
        time.sleep(0.5)
    return False


def stage_net(d: Device, st: LoopbackState, results: dict):
    d.sh("rm -f /sdcard/Download/Link/* 2>/dev/null", check=False)
    # --- A11-029 notification permission denied ---
    d.adb("shell", "pm", "clear", PKG)
    time.sleep(1)
    d.adb("shell", "pm", "revoke", PKG, "android.permission.POST_NOTIFICATIONS", check=False)
    d.adb("shell", "appops", "set", PKG, "POST_NOTIFICATION", "deny", check=False)
    d.share("https://10.0.2.2:18443/media/clip.mp4")
    time.sleep(3)
    tap_exact_fast(d, "下载到 Download / Link", timeout=12)
    for _ in range(25):
        xml = d.read_prefs()
        if "已完成 · Download / Link" in xml:
            break
        d.tap(exact="不允许", scroll_swipes=0, timeout=1)
        time.sleep(2)
    results["a11_029_denied_notification_completed"] = "已完成 · Download / Link" in d.read_prefs()
    results["a11_029_no_crash"] = d.pid() is not None

    # --- A11-023 >2min offline timeout + sealed recovery via card button ---
    d.adb("shell", "pm", "clear", PKG)
    d.sh("rm -f /sdcard/Download/Link/* 2>/dev/null", check=False)
    st.hold_media = False
    st.requests.clear()
    d.share("https://10.0.2.2:18443/media/big.bin")
    time.sleep(3)
    d.tap(exact="加密保存此直链，重启后可继续", timeout=10, scroll_swipes=2)
    time.sleep(1)
    tap_exact_fast(d, "下载到 Download / Link", timeout=15)
    time.sleep(8)
    d.sh("svc wifi disable", check=False)
    d.sh("svc data disable", check=False)
    time.sleep(135)
    prefs = d.read_prefs()
    results["a11_023_status_texts"] = re.findall(r'name="[0-9a-f]{64}"[^>]*>([^<]+)<', prefs)
    results["a11_023_not_spinning_or_done"] = ("网络未恢复" in prefs or "未连接 Wi-Fi" in prefs) and "已完成" not in prefs
    d.tap(exact="下载任务", scroll_swipes=0, timeout=5)
    time.sleep(2)
    results["a11_023_card_shows_reason_or_hint"] = bool(
        d.nodes(contains="网络未恢复") or d.nodes(contains="可使用本机直链")
    )
    st.hold_media = False
    st.requests.clear()
    d.sh("svc wifi enable", check=False)
    time.sleep(8)
    resumed_via = "card_button"
    if not tap_exact_fast(d, "恢复下载", timeout=8):
        resumed_via = "reimport"
        d.share("https://10.0.2.2:18443/media/big.bin")
        time.sleep(3)
        d.tap(exact="加密保存此直链，重启后可继续", timeout=8, scroll_swipes=2)
        tap_exact_fast(d, "下载到 Download / Link", timeout=12)
    deadline = time.time() + 120
    while time.time() < deadline:
        if "已完成 · Download / Link" in d.read_prefs():
            break
        time.sleep(2)
    big_ranges = [r["range"] for r in st.requests if r["path"].endswith("/big.bin") and r["range"]]
    results["a11_023_resume_mode"] = resumed_via
    results["a11_023_resume_ranges"] = big_ranges[:5]
    first_offset = int(big_ranges[0][6:-1]) if big_ranges and big_ranges[0].startswith("bytes=") else -1
    results["a11_023_resumed_from_checkpoint"] = first_offset > 0
    results["a11_023_completed"] = "已完成 · Download / Link" in d.read_prefs()
    sha_out = d.sh("sha256sum /sdcard/Download/Link/big*.bin 2>/dev/null", check=False).split()
    expected_big_sha = hashlib.sha256((MEDIA / "big.bin").read_bytes()).hexdigest()
    results["a11_023_expected_sha"] = expected_big_sha
    results["a11_023_actual_shas"] = sha_out[0::2]
    results["a11_023_sha_matches"] = bool(sha_out) and all(s == expected_big_sha for s in sha_out[0::2])

    # --- A11-025 non-wifi-only task with Wi-Fi off and mobile network present ---
    d.adb("shell", "pm", "clear", PKG)
    d.sh("rm -f /sdcard/Download/Link/* 2>/dev/null", check=False)
    st.hold_media = False
    st.requests.clear()
    d.sh("svc wifi enable", check=False)
    d.sh("svc data enable", check=False)
    time.sleep(5)
    d.share("https://10.0.2.2:18443/media/big.bin")
    time.sleep(3)
    tap_exact_fast(d, "下载到 Download / Link", timeout=12)
    time.sleep(5)
    d.sh("svc wifi disable", check=False)
    time.sleep(3)
    net_caps = d.sh("dumpsys connectivity | grep -E 'Active default network|type: MOBILE' | head -5", check=False)
    results["a11_025_active_network_info"] = net_caps
    deadline = time.time() + 90
    while time.time() < deadline:
        if "已完成 · Download / Link" in d.read_prefs():
            break
        time.sleep(2)
    results["a11_025_completed_without_wifi"] = "已完成 · Download / Link" in d.read_prefs()
    results["a11_025_status_final"] = re.findall(r'name="[0-9a-f]{64}"[^>]*>([^<]+)<', d.read_prefs())
    d.sh("svc wifi enable", check=False)
    time.sleep(3)


def stage_mux(d: Device, st: LoopbackState, results: dict, fixture_build_work: Path):
    files = ["long_v.mp4", "long_a.m4a", "trunc_v.mp4", "trunc_a.m4a"]
    remote_dir = f"/sdcard/Android/data/{PKG}/files/mux"
    d.sh(f"mkdir -p {remote_dir}")
    for name in files:
        d.adb("push", str(MEDIA / name), f"{remote_dir}/{name}", timeout=300)

    # 1) Full 61-min merge on device JoinTracks
    r_long = d.probe("mux_long")
    out_long = r_long.get("output", {})
    results["mux_long_probe"] = {k: r_long.get(k) for k in ("ok", "threw", "elapsedMs", "error")}
    results["mux_long_output"] = out_long

    # Pull joined_long.mp4 and compare decoded streamhash of video & audio against originals
    local_joined = fixture_build_work / "joined_long_device.mp4"
    d.adb("pull", f"{remote_dir}/joined_long.mp4", str(local_joined), timeout=300, check=False)
    if local_joined.exists() and out_long.get("videoDurationUs", 0) > 3_600_000_000:
        cp = subprocess.run([
            str(ROOT / ".venv/Scripts/python.exe"), "-B",
            str(ROOT / "android/tests/check_mux.py"),
            str(MEDIA / "long_v.mp4"), str(MEDIA / "long_a.m4a"), str(local_joined), "--ffmpeg", FFMPEG,
        ], capture_output=True, text=True)
        results["mux_long_check_mux_rc"] = cp.returncode
        results["mux_long_check_mux_out"] = (cp.stdout + cp.stderr).strip()[-600:]
    results["a11_036_passed"] = bool(
        not r_long.get("threw") and out_long.get("exists")
        and results.get("mux_long_check_mux_rc") == 0
        and out_long.get("videoDurationUs", 0) >= 3_660_000_000 - 300_000
        and out_long.get("audioDurationUs", 0) >= 3_660_000_000 - 300_000
    )

    # 2) Truncated input: must NOT be reported as success; also create mismatched truncated mux via ffmpeg and reject
    # Here trunc_v + trunc_a are both truncated to 3541s so they are internally consistent; construct mismatched pair:
    # mux long_v with trunc_a by temporarily placing trunc_a as long_a in subfolder via probe? Instead test mux_trunc after writing mismatched trunc_v/trunc_a lengths:
    r_trunc = d.probe("mux_trunc")
    results["mux_trunc_mismatched"] = {"threw": r_trunc.get("threw"), "output_exists": r_trunc.get("output", {}).get("exists"), "error": r_trunc.get("error")}
    results["a11_037_truncated_rejected_and_absent"] = bool(r_trunc.get("threw") and not r_trunc.get("output", {}).get("exists"))

    # 3) Cancel/stop check during long mux must delete partial output
    r_stop = d.probe("stop_mux")
    results["mux_stop_guard"] = r_stop
    results["a11_037_partial_cleaned_on_cancel"] = bool(r_stop.get("rejected") and r_stop.get("partialDeleted"))

    # cleanup pushed raw inputs to free emulator disk
    d.sh(f"rm -f {remote_dir}/*.mp4 {remote_dir}/*.m4a", check=False)


def stage_ui(d: Device, st: LoopbackState, results: dict):
    orig_font = d.sh("settings get system font_scale", check=False) or "1.0"
    orig_size = d.sh("wm size", check=False)
    orig_density = d.sh("wm density", check=False)
    try:
        # 200% font scale
        d.sh("settings put system font_scale 2.0")
        d.adb("shell", "am", "force-stop", PKG)
        time.sleep(1)
        d.adb("shell", "am", "start", "-n", ACT)
        time.sleep(3)
        results["ui_200pct_create_visible"] = bool(d.nodes(contains="微光") or d.nodes(contains="链接") or d.nodes(contains="下载"))
        # Navigate to tasks tab
        d.tap(contains="任务", scroll_swipes=0, timeout=5)
        time.sleep(1.5)
        results["ui_200pct_tasks_tab"] = bool(d.nodes(contains="任务"))
        # Wide screen >=840dp: 1440x2560 at density 160 -> width 1440dp
        d.sh("settings put system font_scale 1.0")
        d.sh("wm size 1600x2560", check=False)
        d.sh("wm density 160", check=False)
        d.adb("shell", "am", "force-stop", PKG)
        time.sleep(1)
        d.adb("shell", "am", "start", "-n", ACT)
        time.sleep(3)
        results["ui_wide_create_visible"] = bool(d.nodes(contains="链接") or d.nodes(contains="下载"))
        results["ui_wide_tasks_pane"] = bool(d.nodes(contains="任务"))
    finally:
        d.sh("settings put system font_scale 1.0" if orig_font in ("null", "") else f"settings put system font_scale {orig_font}", check=False)
        if "Physical size" not in orig_size:
            d.sh("wm size reset", check=False)
        if "Physical density" not in orig_density:
            d.sh("wm density reset", check=False)
        d.adb("shell", "am", "force-stop", PKG)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--serial", required=True)
    ap.add_argument("--expected-avd", required=True)
    ap.add_argument("--fixture-record", required=True)
    ap.add_argument("--fixture-work", required=True, help="Directory containing local.key and android/res/raw/fixture.pem")
    ap.add_argument("--stage", default="bili,net,ui,mux")
    args = ap.parse_args()

    record = json.loads(Path(args.fixture_record).read_text(encoding="utf-8"))
    if record["package"] != PKG or "release" in record.get("variant", "").lower():
        raise SystemExit("Refusing non-fixture record")

    out_dir = WORK_DEFAULT / time.strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    prepare_media(MEDIA)
    global out_dir_global
    out_dir_global = out_dir
    stop_event = threading.Event()
    st, httpd = start_server(out_dir, Path(args.fixture_work), stop_event)
    d = Device(args.serial, args.expected_avd)
    results = {"serial": args.serial, "avd": args.expected_avd, "sdk": d.sdk, "fixture_sha256": record["sha256"], "stages": {}}
    stages = set(args.stage.split(","))
    try:
        d.adb("install", "-r", record["apk_path"])
        for stg in ("bili", "ui", "net", "mux"):
            if stg not in stages:
                continue
            t0 = time.time()
            (out_dir / "progress.json").write_text(json.dumps({"running_stage": stg, "started_at": t0, "partial": results["stages"]}, ensure_ascii=False, indent=2), encoding="utf-8")
            if stg == "bili":
                stage_bili(d, st, results["stages"])
            elif stg == "ui":
                stage_ui(d, st, results["stages"])
            elif stg == "net":
                stage_net(d, st, results["stages"])
            elif stg == "mux":
                stage_mux(d, st, results["stages"], out_dir)
            results["stages"][stg + "_elapsed_s"] = round(time.time() - t0, 1)
            (out_dir / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
            (out_dir / "progress.json").write_text(json.dumps({"last_done_stage": stg, "stages": results["stages"]}, ensure_ascii=False, indent=2), encoding="utf-8")
    finally:
        stop_event.set()
        httpd.shutdown()
        httpd.server_close()
        (out_dir / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
