"""Loopback fixture servers, media probes and isolated environment helpers.

Only loopback sockets on 127.0.0.1 are used.  HTTPS for comment.bilibili.com
(danmaku XML) and i0.hdslb.com (covers) terminates on a local certificate
trusted only by the fixture worker (SSL_CERT_FILE).
"""
from __future__ import annotations

import base64
import http.server
import json
import os
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
# Per-run copies of the samples/certificates are supplied by runpaths.py.
# Direct imports without a run environment (e.g. other groups' probes) fall
# back to the checked-in fixtures under tests/parity127_fixtures/.
_ENV_SAMPLES = os.environ.get("PARITY127_SAMPLES_DIR", "").strip()
_ENV_CERTS = os.environ.get("PARITY127_CERTS_DIR", "").strip()
SAMPLES = Path(_ENV_SAMPLES) if _ENV_SAMPLES else (HERE / "assets")
CERTS = Path(_ENV_CERTS) if _ENV_CERTS else (HERE / "certs")
ROOT = HERE.parents[1]
BIN = ROOT / ".tools" / "bin"
FFMPEG = BIN / "ffmpeg.exe"
FFPROBE = BIN / "ffprobe.exe"


def _real_user_home() -> Path:
    """Original user profile even after HOME/USERPROFILE are redirected."""
    drive = os.environ.get("HOMEDRIVE", "")
    tail = os.environ.get("HOMEPATH", "")
    return Path(drive + tail) if drive and tail else Path.home()


_REAL_HOME = _real_user_home()

from . import fixture_data as D  # noqa: E402


# --------------------------------------------------------------------------
# 1. Loopback servers
# --------------------------------------------------------------------------
class _Silent(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass


class ViewServer:
    """Bilibili view JSON on 127.0.0.1 (LINK_DOWNLOADER_BILIBILI_API)."""

    def __init__(self, fixtures: dict[str, dict]):
        self.fixtures = fixtures
        self.requests: list[dict] = []
        outer = self

        class Handler(_Silent):
            def do_GET(self):  # noqa: N802
                parsed = urlsplit(self.path)
                query = parse_qs(parsed.query)
                bvid = (query.get("bvid") or [""])[0]
                outer.requests.append({"path": parsed.path, "query": parsed.query,
                                       "bvid": bvid, "cookie": None, "authorization": None})
                payload = outer.fixtures.get(bvid) or {"code": -404, "data": None}
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)
                self.close_connection = True

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.endpoint = f"http://127.0.0.1:{self.httpd.server_address[1]}/x/web-interface/view"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class TlsFixtureServer:
    """loopback HTTPS for comment.bilibili.com XML and i0.hdslb.com covers."""

    def __init__(self, cert: Path, key: Path, routes: dict[str, tuple[bytes, str]]):
        self.routes = routes
        self.requests: list[dict] = []
        outer = self

        class Handler(_Silent):
            def do_GET(self):  # noqa: N802
                parsed = urlsplit(self.path)
                headers = self.headers
                host = str(headers.get("Host", "")).split(":")[0]
                outer.requests.append({"host": host, "path": parsed.path, "query": parsed.query,
                                       "cookie": None, "authorization": None,
                                       "accept": str(headers.get("Accept", ""))})
                found = outer.routes.get(parsed.path)
                if found is None:
                    body = b"not found"
                    self.send_response(404)
                    self.send_header("Content-Type", "text/plain")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(body)
                    self.close_connection = True
                    return
                body, ctype = found
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)
                self.close_connection = True

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(str(cert), str(key))
        self.httpd.socket = ctx.wrap_socket(self.httpd.socket, server_side=True)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.httpd.server_address[1]

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


def view_fixtures() -> dict[str, dict]:
    def row(bv: str, cid: int, title: str, duration: float) -> dict:
        return {"code": 0, "data": {"bvid": bv, "aid": abs(hash(bv)) % 10**8,
                                    "title": title, "duration": duration,
                                    "pages": [{"page": 1, "cid": cid, "part": title,
                                               "duration": duration * 1000}]}}

    return {
        D.BV_A: row(D.BV_A, D.CID_A, D.TITLE_A, D.DURATION_A_MS / 1000),
        D.BV_B: row(D.BV_B, D.CID_B, D.TITLE_B, D.DURATION_B_MS / 1000),
        D.BV_S: row(D.BV_S, D.CID_S, D.TITLE_S, D.DURATION_S_MS / 1000),
        D.BV_H: row(D.BV_H, D.CID_H, D.TITLE_H, 180.0),
    }


def start_fixtures(*, extra_routes: dict[str, tuple[bytes, str]] | None = None) -> dict:
    cert, key = CERTS / "fixture-cert.pem", CERTS / "fixture-key.pem"
    if not (cert.is_file() and key.is_file()):
        raise RuntimeError("run tests/parity127_fixtures/make_assets.py first")
    view = ViewServer(view_fixtures())
    routes = {
        f"/{D.CID_A}.xml": (D.XML_A, "application/xml; charset=utf-8"),
        f"/{D.CID_B}.xml": (D.XML_B, "application/xml; charset=utf-8"),
        f"/{D.CID_S}.xml": (D.XML_S, "application/xml; charset=utf-8"),
        "/bfs/archive/A_cover.png": ((SAMPLES / "A_cover.png").read_bytes(), "image/png"),
        "/bfs/archive/B_cover.png": ((SAMPLES / "B_cover.png").read_bytes(), "image/png"),
    }
    if extra_routes:
        routes.update(extra_routes)
    tls = TlsFixtureServer(cert, key, routes)
    return {"cert": cert, "key": key, "view": view, "tls": tls,
            "view_endpoint": view.endpoint,
            "host_ports": {"comment.bilibili.com": tls.port, "i0.hdslb.com": tls.port}}


# --------------------------------------------------------------------------
# 2. Worker configuration for the fixture worker
# --------------------------------------------------------------------------
def episode_config() -> dict:
    episodes = {}
    for bv, ep in D.EPISODES.items():
        episodes[bv] = dict(ep)
    return episodes


def write_worker_cfg(fixtures: dict, log_file: Path) -> Path:
    cfg = {
        "samples_dir": str(SAMPLES),
        "log_file": str(log_file),
        "view_endpoint": fixtures["view_endpoint"],
        "cert_file": str(fixtures["cert"]),
        "host_ports": fixtures["host_ports"],
        "episodes": episode_config(),
    }
    log_file.parent.mkdir(parents=True, exist_ok=True)
    path = log_file.with_suffix(".cfg.json")
    path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def make_fixture_job_class():
    """Subclass the real DownloadJob, replacing only the child program/args."""
    from link_downloader.download_job import DownloadJob

    class FixtureJob(DownloadJob):
        def __init__(self, parent=None):
            super().__init__(parent)
            self.process.setProgram(str(Path(sys.executable).with_name("python.exe")))
            self.process.setArguments(["-B", str(HERE / "fixture_worker.py")])

    return FixtureJob


def configure_child_env(cfg_path: Path) -> None:
    """Environment seen by the child fixture worker: loopback only, no proxy."""
    os.environ["PARITY127_FIXTURE_CFG"] = str(cfg_path)
    # Do not inject PARITY127_PRODUCT_ROOT: when it is absent the child worker
    # defaults to the live repository root; a snapshot override set by
    # envsetup.prefer_product_root() is already present in os.environ.
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    # A dead proxy guarantees the child cannot reach the real internet even if
    # a code path tried to; loopback fixture hosts are excluded from proxying.
    os.environ["HTTP_PROXY"] = "http://127.0.0.1:9"
    os.environ["HTTPS_PROXY"] = "http://127.0.0.1:9"
    os.environ["ALL_PROXY"] = "http://127.0.0.1:9"
    os.environ["NO_PROXY"] = "127.0.0.1,localhost,::1"


# --------------------------------------------------------------------------
# 3. Media probing (ffprobe / frame colour / audio frequency)
# --------------------------------------------------------------------------
def decode_audio_crossings(path: Path, seconds: float = 1.0) -> float:
    raw = subprocess.run(
        [str(FFMPEG), "-nostdin", "-v", "error", "-i", str(path), "-t", str(seconds),
         "-f", "s16le", "-ac", "1", "-ar", "16000", "-"],
        check=True, capture_output=True, timeout=30,
    ).stdout
    count = len(raw) // 2
    if count < 2:
        return 0.0
    samples = struct.unpack("<" + "h" * count, raw[:count * 2])
    crossings = sum(1 for a, b in zip(samples, samples[1:]) if (a < 0) != (b < 0))
    return round(crossings / 2 / (count / 16000), 1)


def analyze_media(path: Path) -> dict:
    path = Path(path)
    info = json.loads(subprocess.run(
        [str(FFPROBE), "-v", "error", "-show_entries",
         "format=duration,format_name:stream=codec_type,codec_name,width,height,sample_rate,channels,"
         "avg_frame_rate:stream_tags=language",
         "-of", "json", str(path)],
        check=True, capture_output=True, timeout=30,
    ).stdout)
    streams = info["streams"]
    video = next((s for s in streams if s["codec_type"] == "video"), None)
    audio = next((s for s in streams if s["codec_type"] == "audio"), None)
    subs = [s for s in streams if s["codec_type"] == "subtitle"]
    rgb = None
    if video is not None:
        w, h = int(video["width"]), int(video["height"])
        raw = subprocess.run(
            [str(FFMPEG), "-nostdin", "-v", "error", "-i", str(path), "-frames:v", "1",
             "-vf", "scale=32:18", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            check=True, capture_output=True, timeout=30,
        ).stdout
        if len(raw) >= 32 * 18 * 3:
            px = [raw[i:i + 3] for i in range(0, 32 * 18 * 3, 3)]
            rgb = [round(sum(p[c] for p in px) / len(px), 1) for c in range(3)]
    crossing = decode_audio_crossings(path) if audio is not None else None
    return {
        "name": path.name, "size": path.stat().st_size,
        "duration": round(float(info["format"]["duration"]), 2),
        "format_name": info["format"].get("format_name", ""),
        "video": None if video is None else {"codec": video.get("codec_name"),
                                             "width": int(video["width"]),
                                             "height": int(video["height"])},
        "audio": None if audio is None else {"codec": audio.get("codec_name"),
                                             "sample_rate": audio.get("sample_rate"),
                                             "channels": audio.get("channels")},
        "subtitles": [{"codec": s.get("codec_name"),
                       "language": (s.get("tags") or {}).get("language", "")} for s in subs],
        "frame_rgb": rgb, "audio_crossing_hz": crossing,
    }


def sha256_file(path: Path) -> str:
    """Hex sha256 of one file (streamed, read-only)."""
    import hashlib

    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def describe_output_file(path: Path) -> dict:
    """Route by extension: text media (ASS/SRT/XML), PNG covers, or A/V media."""
    suffix = path.suffix.lower()
    if suffix in {".ass", ".srt", ".xml"}:
        return {"name": path.name, "size": path.stat().st_size,
                "text": path.read_text("utf-8-sig")}
    if suffix == ".png":
        matches = [p.name for p in (SAMPLES / "A_cover.png", SAMPLES / "B_cover.png")
                   if p.read_bytes() == path.read_bytes()]
        return {"name": path.name, "size": path.stat().st_size, "same_as_sample": matches}
    return analyze_media(path)


def ass_max_y(text: str) -> int:
    """Highest vertical coordinate (y) among ASS positioning tags in the file."""
    import re
    best = -1
    for m in re.finditer(r"\\move\(\s*\d+\s*,\s*(\d+)\s*,", text):
        best = max(best, int(m.group(1)))
    for m in re.finditer(r"\\pos\(\s*\d+\s*,\s*(\d+)\s*\)", text):
        best = max(best, int(m.group(1)))
    return best


# --------------------------------------------------------------------------
# 4. Isolated environment for a test run
# --------------------------------------------------------------------------
ISONAMES = ("USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP",
            "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "QT_QPA_FONTDIR")


class IsolatedEnv:
    """Point every user-writable location at one directory under .tmp.

    The suite requires all writable state (user profile, downloads, Qt config,
    AppData, TEMP, caches) to live under
    ``<repo>/.tmp/parity127/独立成品验收套件/work/<label>`` and never touch
    the real desktop, the user's Downloads or AppData.
    """

    REAL_DOWNLOADS = _REAL_HOME / "Downloads"
    REAL_LOCAL_APPDATA = _REAL_HOME / "AppData" / "Local" / "LinkDownloadDesktop"

    def __init__(self, base: Path, *, label: str = "env"):
        self.base = Path(base)
        self.label = label
        self.home = self.base / "home"
        self.profile = self.base / "profile"
        self.appdata = self.base / "appdata"
        self.localappdata = self.base / "localappdata"
        self.temp = self.base / "temp"
        self.xdg_config = self.base / "xdg-config"
        self.xdg_cache = self.base / "xdg-cache"
        self.xdg_data = self.base / "xdg-data"
        self.qt_config = self.base / "qt-config"
        self.qt_cache = self.base / "qt-cache"
        self.downloads = self.base / "Downloads"
        self.dirs = [self.home, self.profile, self.appdata, self.localappdata, self.temp,
                     self.xdg_config, self.xdg_cache, self.xdg_data, self.qt_config,
                     self.qt_cache, self.downloads]
        for d in self.dirs:
            d.mkdir(parents=True, exist_ok=True)
        self._saved: dict[str, str | None] = {}
        self._fingerprint_before: dict[str, tuple[int, float]] = {}

    # -- real-user-dir fingerprint -----------------------------------------
    def fingerprint_real(self) -> dict[str, tuple[int, float]]:
        snap: dict[str, tuple[int, float]] = {}
        try:
            info = self.REAL_DOWNLOADS.stat()
            snap["Downloads"] = (info.st_size, info.st_mtime)
            snap["Downloads.children"] = (len(list(self.REAL_DOWNLOADS.iterdir())), 0)
        except OSError:
            pass
        try:
            info = self.REAL_LOCAL_APPDATA.stat()
            snap["LocalAppData"] = (info.st_size, info.st_mtime)
        except OSError:
            pass
        return snap

    # -- apply / restore ----------------------------------------------------
    def apply(self) -> None:
        mapping = {
            "USERPROFILE": str(self.profile),
            "HOME": str(self.home),
            "APPDATA": str(self.appdata),
            "LOCALAPPDATA": str(self.localappdata),
            "TEMP": str(self.temp),
            "TMP": str(self.temp),
            "XDG_CONFIG_HOME": str(self.xdg_config),
            "XDG_CACHE_HOME": str(self.xdg_cache),
            "XDG_DATA_HOME": str(self.xdg_data),
            "QT_QPA_FONTDIR": "C:/Windows/Fonts",
            "QT_QPA_PLATFORM": "offscreen",
            "QT_QUICK_CONTROLS_STYLE": "Basic",
            "QML_DISABLE_DISK_CACHE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "NO_PROXY": "127.0.0.1,localhost,::1",
        }
        for key, value in mapping.items():
            self._saved.setdefault(key, os.environ.get(key))
            os.environ[key] = value
        self._fingerprint_before = self.fingerprint_real()

    def restore(self) -> None:
        for key, value in self._saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._saved.clear()

    # -- assertions ----------------------------------------------------------
    def assert_isolated(self, extra_checks: dict | None = None) -> dict:
        """Fail loudly if anything would write outside this temp directory."""
        from PySide6.QtCore import QStandardPaths

        app_local = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
        download = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        temp = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.TempLocation)
        cache = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)
        home = str(Path.home())
        result = {
            "AppLocalDataLocation": app_local,
            "DownloadLocation": download,
            "TempLocation": temp,
            "CacheLocation": cache,
            "Home": home,
            "USERPROFILE": os.environ.get("USERPROFILE"),
            "HOME": os.environ.get("HOME"),
            "TEMP": os.environ.get("TEMP"),
            "APPDATA": os.environ.get("APPDATA"),
            "LOCALAPPDATA": os.environ.get("LOCALAPPDATA"),
            "base": str(self.base),
        }
        prefix = str(self.base.resolve()).lower()
        for key in ("AppLocalDataLocation", "DownloadLocation", "TempLocation", "CacheLocation"):
            value = str(result[key]).replace("\\", "/").lower()
            if not value.startswith(prefix.replace("\\", "/")):
                raise AssertionError(f"{key} is outside the isolated directory: {result[key]}")
        for key in ("Home", "USERPROFILE", "HOME", "TEMP", "APPDATA", "LOCALAPPDATA"):
            value = str(result[key]).replace("\\", "/").lower()
            if not value.startswith(prefix.replace("\\", "/")):
                raise AssertionError(f"{key} is outside the isolated directory: {result[key]}")
        # Never the real user Downloads folder.
        real_dl = str(self.REAL_DOWNLOADS).replace("\\", "/").lower()
        if download.replace("\\", "/").lower().startswith(real_dl):
            raise AssertionError(f"DownloadLocation still points at the real Downloads: {download}")
        if extra_checks:
            result.update(extra_checks)
        return result

    def assert_real_user_dirs_untouched(self) -> None:
        """Real Downloads / AppData must not change during the test process."""
        after = self.fingerprint_real()
        for key, value in self._fingerprint_before.items():
            if after.get(key) != value:
                raise AssertionError(f"real user directory changed during test: {key} {value} -> {after.get(key)}")


def real_user_dirs_snapshot() -> dict:
    """Shallow mtime/size snapshot of the real Downloads folder and app data.

    Only used to assert that the suite never writes to the real user desktop
    directories.  Listing is read-only; no file content is read.
    """
    snap = {}
    downloads = _REAL_HOME / "Downloads"
    try:
        info = downloads.stat()
        snap["real_Downloads_mtime"] = (info.st_size, info.st_mtime)
        snap["real_Downloads_entries"] = len(list(downloads.iterdir()))
    except OSError:
        pass
    appdata = _REAL_HOME / "AppData" / "Local" / "LinkDownloadDesktop"
    try:
        info = appdata.stat()
        snap["real_AppData_mtime"] = (info.st_size, info.st_mtime)
    except OSError:
        pass
    return snap


def pump(app, seconds: float = 0.05) -> None:
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.005)


def wait_tasks(app, queue, timeout: float = 90.0) -> None:
    """Wait until every task in the queue reaches a terminal state."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        tasks = list(queue.tasks.values())
        if tasks and all(t.get("status") in {"completed", "failed", "skipped", "cancelled"} for t in tasks):
            pump(app, 0.08)
            return
        time.sleep(0.02)
    app.processEvents()
