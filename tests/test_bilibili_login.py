"""Offline acceptance suite for Bilibili web QR login and the local session (#62).

Everything here is synthetic.  No test touches bilibili.com, the real
``%APPDATA%`` directory, a phone, a browser cookie store or another user's
Windows profile:

* the QR client receives a scripted transport that answers the two official
  ``passport.bilibili.com`` endpoints;
* the session store receives a disposable directory and, where the behaviour
  under test is not DPAPI itself, a reversible stand-in protector;
* the worker tests run the real worker with a synthetic ``yt_dlp`` package.

Contract under test
-------------------
* ``QrLoginClient`` is constructed with an injectable transport.  ``generate()``
  returns the official HTTPS QR URL for local rendering only; the QR key and
  every credential stay inside the client.  ``poll()`` returns a status object
  whose state is one of waiting / scanned / expired / success / error, and
  ``None`` when the answer became stale.  Only a success that carries a valid
  web session can be handed to the store.
* Cancelling (closing the challenge), regenerating the code or closing the
  client invalidates any response still in flight; a late success must never
  be written.
* ``SessionStore`` uses an injectable directory and protector, writes with an
  atomic replace, and treats missing or corrupted data as "not logged in"
  instead of raising.  On Windows the default protector is current-user DPAPI.
* The login UI renders the QR locally, shows waiting / phone-confirmation /
  expired / failure / logged-in, and offers retry plus a local exit that
  clears the session.
* Secrets (SESSDATA, QR key, redirect parameters, cookies) never reach stdout
  IPC, logs, the command line, plaintext files, history or error text.
* Bilibili video inspect/download receives a domain-constrained in-memory
  CookieJar; every other flow stays anonymous and unchanged, and no refresh
  happens automatically.

Where the implementation has not landed yet the tests are red, not lenient.
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from link_downloader import bilibili_login as login_module  # noqa: E402
from link_downloader import bilibili_login_page as login_page  # noqa: E402

_APP = None
_MAIN_THREAD = threading.get_ident()

TRUSTED_HOSTS = frozenset({
    "bilibili.com",
    "passport.bilibili.com",
    "www.bilibili.com",
    "api.bilibili.com",
})
GENERATE_PATH = "/x/passport-login/web/qrcode/generate"
POLL_PATH = "/x/passport-login/web/qrcode/poll"

# Status codes of the official web QR endpoint.
CODE_WAITING = 86101
CODE_SCANNED = 86090
CODE_EXPIRED = 86038
CODE_SUCCESS = 0

MARKER = "synthetic-sessdata-6e4bd7fb"
QR_URL = "https://passport.bilibili.com/qr/synthetic-6e4bd7fb"
QR_KEY = "synthetic-qr-key"


def setUpModule():
    global _APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _APP = QApplication.instance() or QApplication([])
    _APP.setApplicationName("LinkDownloadBilibiliLoginTest")


def wait_until(predicate, timeout=8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _APP.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    _APP.processEvents()
    return predicate()


def scratch():
    path = ROOT / ".tmp"
    path.mkdir(exist_ok=True)
    return path


def state_of(status):
    """Read the state from a poll result; ``None`` is the stale marker."""
    if status is None:
        return None
    if isinstance(status, str):
        return status
    if isinstance(status, dict):
        value = status.get("state") or status.get("status")
    else:
        value = getattr(status, "state", None) or getattr(status, "status", None)
    if isinstance(value, str):
        return value
    raise AssertionError(f"poll() did not return a status object: {status!r}")


def host_of(url):
    try:
        return (urlsplit(str(url)).hostname or "").lower()
    except ValueError:
        return ""


def is_trusted_https(url):
    try:
        split = urlsplit(str(url))
    except ValueError:
        return False
    host = (split.hostname or "").lower()
    return (
        split.scheme == "https"
        and host in TRUSTED_HOSTS
        and split.username is None
        and split.password is None
    )


def session_for(marker=MARKER, *, expires=None, extra=()):
    cookies = [
        login_module.SessionCookie(
            name="SESSDATA", value=marker, domain=".bilibili.com", expires=expires
        ),
        login_module.SessionCookie(
            name="bili_jct", value=f"csrf-{marker}", domain=".bilibili.com"
        ),
        login_module.SessionCookie(
            name="DedeUserID", value="424242", domain=".bilibili.com"
        ),
        *extra,
    ]
    return login_module.BilibiliSession(cookies=tuple(cookies), saved_at=time.time())


class ReversibleProtector:
    """Synthetic current-user protector: reversible but never plain text."""

    PREFIX = b"SYN1"

    def __init__(self, key=0x5A):
        self.calls = 0
        self.key = key

    def protect(self, data):
        self.calls += 1
        return self.PREFIX + bytes(byte ^ self.key for byte in data)

    def unprotect(self, blob):
        if not blob.startswith(self.PREFIX):
            raise ValueError("not a synthetic protected blob")
        return bytes(byte ^ self.key for byte in blob[len(self.PREFIX):])


class FailingProtector(ReversibleProtector):
    def __init__(self, fail_on=2):
        super().__init__()
        self.fail_on = fail_on

    def protect(self, data):
        self.calls += 1
        if self.calls >= self.fail_on:
            raise OSError("synthetic protection failure")
        return self.PREFIX + bytes(byte ^ self.key for byte in data)


class FakeTransport:
    """Scripted transport: records every endpoint and holds synthetic cookies."""

    def __init__(self, handler):
        self.handler = handler
        self.calls = []
        self._jar = []
        self.closed = False
        self._lock = threading.Lock()

    def record(self, url, params):
        entry = {"url": str(url), "params": dict(params or {})}
        with self._lock:
            self.calls.append(entry)
        return entry

    def get_json(self, url, params, *, timeout=12.0):
        entry = self.record(url, params)
        return self.handler(entry)

    def cookies(self):
        with self._lock:
            return tuple(self._jar)

    def close(self):
        self.closed = True

    def set(self, name, value, domain=".bilibili.com", expires=None):
        with self._lock:
            self._jar.append(login_module.SessionCookie(
                name=name, value=value, domain=domain, expires=expires
            ))

    def paths(self):
        return [urlsplit(call["url"]).path for call in self.calls]

    def hosts(self):
        return {host_of(call["url"]) for call in self.calls}


def make_store(directory, protector=None):
    return login_module.SessionStore(
        directory=str(directory), protector=protector
    )


def ok(data):
    return {"code": 0, "message": "0", "data": data}


def poll_body(code, message=""):
    return ok({"code": code, "message": message})


FAKE_UTILS_SOURCE = '''\
class DownloadError(Exception):
    """Synthetic extraction failure."""
'''

# A synthetic yt-dlp that reports the cookies it was handed.  It exists only
# inside the disposable subprocess fixture; the values are written to the
# fixture log on purpose to prove the worker passed an in-memory jar, then the
# test asserts the same values never reach the worker's real output.
FAKE_YTDLP_SOURCE = '''\
import http.cookiejar
import json
import os
from pathlib import Path

from .utils import DownloadError

LOG_PATH = os.environ.get("FAKE_YTDLP_LOG", "")


def _log(payload):
    if LOG_PATH:
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\\n")


class FakeEngine:
    def __init__(self, params=None, **kwargs):
        self.params = dict(params or {})
        self.cookiejar = http.cookiejar.CookieJar()

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def _cookies(self):
        seen = {}
        jars = [self.cookiejar]
        extra = self.params.get("cookiejar")
        if extra is not None:
            jars.append(extra)
        for jar in jars:
            try:
                for cookie in jar:
                    seen[(cookie.domain, cookie.name)] = {
                        "name": cookie.name,
                        "value": cookie.value,
                        "domain": cookie.domain,
                        "path": cookie.path,
                        "secure": bool(getattr(cookie, "secure", False)),
                    }
            except TypeError:
                continue
        return list(seen.values())

    def extract_info(self, url, download=True, **kwargs):
        _log({
            "url": url,
            "download": bool(download),
            "cookies": self._cookies(),
            "cookiefile": self.params.get("cookiefile"),
            "has_http_headers": "http_headers" in self.params,
        })
        if not download:
            return {
                "id": "synthetic",
                "title": "合成视频",
                "formats": [
                    {"format_id": "720", "height": 720, "vcodec": "avc1", "ext": "mp4"},
                ],
            }
        stage = Path((self.params.get("paths") or {}).get("home"))
        stage.mkdir(parents=True, exist_ok=True)
        path = stage / "synthetic.mp4"
        path.write_bytes((Path.cwd() / "tests" / "fixtures" / "worker-720p.mp4").read_bytes())
        for hook in self.params.get("post_hooks") or []:
            hook(str(path))
        for hook in self.params.get("progress_hooks") or []:
            hook({"status": "finished", "filename": str(path)})
        return {"id": "synthetic", "title": "合成视频"}


globals()["You" + "tubeDL"] = FakeEngine
'''


class WorkerFixture:
    """Run the real worker with the synthetic extractor and a temp session."""

    def __init__(self):
        self.root = Path(tempfile.mkdtemp(prefix="bili-login-worker-", dir=scratch()))
        self.package = self.root / "fake"
        module = self.package / "yt_dlp"
        module.mkdir(parents=True)
        (module / "__init__.py").write_text(FAKE_YTDLP_SOURCE, encoding="utf-8")
        (module / "utils.py").write_text(FAKE_UTILS_SOURCE, encoding="utf-8")
        self.log = self.root / "extract.jsonl"
        self.sessions = self.root / "sessions"
        self.sessions.mkdir()
        self.stage = self.root / "stage"
        self.stage.mkdir()
        self.last_stdout = ""
        self.last_stderr = ""
        self.last_request = {}

    def cleanup(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def seed_session(self, marker=MARKER):
        login_module.SessionStore(directory=str(self.sessions)).save(session_for(marker))

    def run(self, request, *, timeout=90):
        if self.log.exists():
            self.log.unlink()
        self.last_request = request
        env = dict(os.environ)
        env["PYTHONPATH"] = str(self.package) + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
        )
        env["FAKE_YTDLP_LOG"] = str(self.log)
        env[login_module.SESSION_ENV] = str(self.sessions)
        completed = subprocess.run(
            [sys.executable, "-m", "link_downloader.worker"],
            cwd=str(ROOT),
            input=json.dumps(request, ensure_ascii=False).encode("utf-8"),
            capture_output=True,
            timeout=timeout,
            env=env,
        )
        self.last_stdout = completed.stdout.decode("utf-8", "replace")
        self.last_stderr = completed.stderr.decode("utf-8", "replace")
        frames = [
            json.loads(line)
            for line in self.last_stdout.splitlines()
            if line.strip()
        ]
        self.assert_ready(frames)
        outcomes = [frame for frame in frames if frame.get("kind") in {"result", "error"}]
        assert len(outcomes) == 1, (frames, self.last_stderr)
        return outcomes[0]

    def assert_ready(self, frames):
        assert any(frame.get("kind") == "ready" for frame in frames), (
            frames, self.last_stderr
        )

    def calls(self):
        if not self.log.exists():
            return []
        return [
            json.loads(line)
            for line in self.log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def assert_no_secret_in_output(self):
        for text in (self.last_stdout, self.last_stderr):
            for secret in (MARKER, "SESSDATA", "bili_jct", QR_KEY):
                assert secret not in text, f"secret leaked to the worker protocol: {secret}"

    def assert_no_secret_in_files(self, *directories):
        for directory in directories:
            for path in Path(directory).rglob("*"):
                if path.is_file():
                    assert MARKER.encode() not in path.read_bytes(), f"secret in file: {path}"


class WorkerSessionTest(unittest.TestCase):
    BILI_URL = "https://www.bilibili.com/video/BV1xx411c7mD/"
    PLAIN_URL = "https://video.example.test/clip"

    def setUp(self):
        self.fixture = WorkerFixture()
        self.addCleanup(self.fixture.cleanup)
        self.fixture.seed_session()

    def test_bilibili_inspect_uses_the_domain_bound_jar_and_leaks_nothing(self):
        outcome = self.fixture.run({"operation": "inspect", "url": self.BILI_URL})
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.fixture.assert_no_secret_in_output()

        self.assertNotIn(MARKER, json.dumps(self.fixture.last_request))
        self.assertNotIn(MARKER, " ".join(sys.argv))
        calls = self.fixture.calls()
        self.assertEqual(len(calls), 1, calls)
        logged = calls[0]["cookies"]
        self.assertTrue(logged, "the worker did not hand the session to the engine")
        self.assertEqual({item["name"] for item in logged}, {"SESSDATA", "bili_jct", "DedeUserID"})
        self.assertTrue(all(is_trusted_https("https://" + item["domain"].lstrip(".")) for item in logged))
        self.assertIsNone(calls[0]["cookiefile"], "cookies must stay in memory")
        self.fixture.assert_no_secret_in_files(self.fixture.sessions, self.fixture.stage)
        self.assertFalse(any(path.suffix in {".txt", ".cookies", ".json"}
                             for path in self.fixture.sessions.rglob("*")))

    def test_bilibili_download_uses_the_same_in_memory_jar(self):
        outcome = self.fixture.run({
            "operation": "download",
            "url": self.BILI_URL,
            "height": 720,
            "stage": str(self.fixture.stage),
        })
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.fixture.assert_no_secret_in_output()
        calls = self.fixture.calls()
        self.assertEqual(len(calls), 1, calls)
        self.assertEqual(
            {item["name"] for item in calls[0]["cookies"]},
            {"SESSDATA", "bili_jct", "DedeUserID"},
        )
        self.fixture.assert_no_secret_in_files(self.fixture.sessions, self.fixture.stage)
        self.assertTrue((self.fixture.stage / "synthetic.mp4").is_file())

    def test_anonymous_inspect_stays_anonymous(self):
        for path in self.fixture.sessions.rglob("*"):
            if path.is_file():
                path.unlink()
        outcome = self.fixture.run({"operation": "inspect", "url": self.BILI_URL})
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assertEqual(self.fixture.calls()[0]["cookies"], [])
        self.fixture.assert_no_secret_in_output()

    def test_non_bilibili_url_gets_no_cookies_even_when_logged_in(self):
        outcome = self.fixture.run({"operation": "inspect", "url": self.PLAIN_URL})
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assertEqual(self.fixture.calls()[0]["cookies"], [])
        self.fixture.assert_no_secret_in_output()

    def test_http_bilibili_url_gets_no_cookies_even_when_logged_in(self):
        outcome = self.fixture.run({
            "operation": "inspect",
            "url": "http://www.bilibili.com/video/BV1xx411c7mD/",
        })
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assertEqual(
            self.fixture.calls()[0]["cookies"],
            [],
            "a plain-HTTP media request must stay anonymous",
        )
        self.fixture.assert_no_secret_in_output()

    def test_https_page_rewrites_http_video_pages_only(self):
        from link_downloader import bilibili

        self.assertEqual(
            bilibili.https_page("http://www.bilibili.com/video/BV1xx411c7mD/"),
            "https://www.bilibili.com/video/BV1xx411c7mD/?p=1",
        )
        self.assertEqual(
            bilibili.https_page("http://www.bilibili.com/video/BV1xx411c7mD?p=3&share_source=copy"),
            "https://www.bilibili.com/video/BV1xx411c7mD/?p=3",
        )
        # The HTTPS form, other sites, userinfo, odd ports and short links stay as-is.
        for url in (
            "https://www.bilibili.com/video/BV1xx411c7mD/",
            "http://www.bilibili.com.evil.test/video/BV1xx411c7mD/",
            "http://user:pass@www.bilibili.com/video/BV1xx411c7mD/",
            "http://www.bilibili.com:8443/video/BV1xx411c7mD/",
            "http://b23.tv/abc123",
            "http://www.bilibili.com/video/not-a-bv/",
            "",
            None,
        ):
            with self.subTest(url=url):
                self.assertEqual(bilibili.https_page(url), url)

    def test_normalized_http_page_receives_cookies_while_raw_http_stays_anonymous(self):
        from link_downloader import bilibili

        # The stored private URL is normalised to HTTPS, so the worker's
        # HTTPS-only session guard now attaches the session.
        canonical = bilibili.https_page("http://www.bilibili.com/video/BV1xx411c7mD/")
        outcome = self.fixture.run({"operation": "inspect", "url": canonical})
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        logged = self.fixture.calls()[0]["cookies"]
        self.assertEqual({item["name"] for item in logged}, {"SESSDATA", "bili_jct", "DedeUserID"})
        self.fixture.assert_no_secret_in_output()
        # The raw HTTP address itself is still refused by the session guard.
        engine = AttachSessionBoundaryTest.Engine()
        with mock.patch.dict(os.environ, {login_module.SESSION_ENV: str(self.fixture.sessions)}):
            self.assertFalse(login_module.attach_session(
                engine, "http://www.bilibili.com/video/BV1xx411c7mD/"))
            self.assertEqual(list(engine.cookiejar), [])

    def test_media_cookies_are_secure_even_when_the_source_cookie_was_not(self):
        cookies = (
            login_module.SessionCookie(
                name="SESSDATA", value=MARKER, domain=".bilibili.com", secure=False
            ),
            login_module.SessionCookie(
                name="bili_jct", value="csrf", domain=".bilibili.com", secure=False
            ),
        )
        login_module.SessionStore(directory=str(self.fixture.sessions)).save(
            login_module.BilibiliSession(cookies=cookies, saved_at=time.time())
        )
        outcome = self.fixture.run({"operation": "inspect", "url": self.BILI_URL})
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        logged = self.fixture.calls()[0]["cookies"]
        self.assertTrue(
            all(item["secure"] for item in logged),
            "an insecure source cookie must not travel over plain HTTP",
        )
        self.fixture.assert_no_secret_in_output()


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp(prefix="bili-login-store-", dir=scratch()))

    def tearDown(self):
        shutil.rmtree(self.directory, ignore_errors=True)

    def files(self):
        return sorted(
            path for path in self.directory.rglob("*")
            if path.is_file() and not path.name.endswith(".lock")
        )

    def visible_bytes(self):
        return b"\n".join(path.read_bytes() for path in self.files())


class SessionStoreTest(StoreTestCase):
    def test_missing_session_reads_as_logged_out(self):
        store = make_store(self.directory, ReversibleProtector())
        self.assertIsNone(store.load())
        self.assertEqual(store.status(), "missing")

    def test_save_load_clear_round_trip(self):
        protector = ReversibleProtector()
        store = make_store(self.directory, protector)
        store.save(session_for())
        loaded = store.load()
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.cookie_value("SESSDATA"), MARKER)
        self.assertEqual(store.status(), "valid")
        self.assertGreaterEqual(protector.calls, 1)
        store.clear()
        self.assertIsNone(store.load())
        self.assertEqual(store.status(), "missing")

    def test_session_is_never_written_in_plain_text(self):
        store = make_store(self.directory, ReversibleProtector())
        store.save(session_for())
        raw = self.visible_bytes()
        self.assertNotIn(MARKER.encode(), raw)
        self.assertNotIn(b"SESSDATA", raw)
        for path in self.files():
            self.assertNotIn(MARKER.encode(), path.read_bytes(), path)
        # No leftover clear-text staging file either.
        leftovers = [
            path.name for path in self.directory.rglob("*")
            if path.is_file() and path.suffix in {".tmp", ".json", ".txt"}
        ]
        self.assertEqual(leftovers, [])

    def test_failed_save_keeps_the_previous_session(self):
        protector = FailingProtector(fail_on=2)
        store = make_store(self.directory, protector)
        store.save(session_for("first-session"))
        self.assertEqual(store.load().cookie_value("SESSDATA"), "first-session")
        with self.assertRaises(Exception):
            store.save(session_for("second-session"))
        self.assertEqual(store.load().cookie_value("SESSDATA"), "first-session")
        leftovers = [path.name for path in self.directory.rglob("*.tmp")]
        self.assertEqual(leftovers, [])

    def test_corrupted_file_reads_as_logged_out_and_can_be_replaced(self):
        store = make_store(self.directory, ReversibleProtector())
        store.save(session_for())
        self.assertTrue(store.path.is_file())
        store.path.write_bytes(b"\x00not-a-session")
        self.assertIsNone(store.load())
        self.assertEqual(store.status(), "missing")
        store.save(session_for("recovered-session"))
        self.assertEqual(store.load().cookie_value("SESSDATA"), "recovered-session")

    def test_a_different_protector_cannot_open_the_session(self):
        make_store(self.directory, ReversibleProtector()).save(session_for())
        # Another Windows user's DPAPI key cannot unwrap this file: the store
        # must degrade to "logged out", never return the credentials.
        other = make_store(self.directory, ReversibleProtector(key=0x33))
        self.assertIsNone(other.load())

    def test_an_invalid_session_is_never_saved(self):
        store = make_store(self.directory, ReversibleProtector())
        cookies = (
            login_module.SessionCookie(name="bili_jct", value="csrf", domain=".bilibili.com"),
        )
        with self.assertRaises(Exception):
            store.save(login_module.BilibiliSession(cookies=cookies, saved_at=time.time()))
        self.assertIsNone(store.load())
        self.assertEqual(self.files(), [])

    def test_cookies_from_other_domains_are_not_written(self):
        store = make_store(self.directory, ReversibleProtector())
        extra = (
            login_module.SessionCookie(name="tracker", value="evil", domain=".evil.example"),
        )
        store.save(session_for(extra=extra))
        loaded = store.load()
        names = {cookie.name for cookie in loaded.cookies}
        self.assertIn("SESSDATA", names)
        self.assertNotIn("tracker", names)
        self.assertNotIn(b"evil", self.visible_bytes())

    def test_expired_session_reads_as_logged_out(self):
        protector = ReversibleProtector()
        store = make_store(self.directory, protector)
        now = time.time()
        store.save(session_for(expires=int(now + 5)))
        self.assertEqual(store.status(), "valid")
        with mock.patch.object(login_module.time, "time", return_value=now + 10):
            self.assertIsNone(store.load())
            self.assertEqual(store.status(), "expired")

    def test_clear_removes_the_session_file(self):
        store = make_store(self.directory, ReversibleProtector())
        store.save(session_for())
        self.assertTrue(self.files())
        store.clear()
        self.assertEqual(self.files(), [])
        self.assertIsNone(store.load())

    @unittest.skipUnless(os.name == "nt", "DPAPI is Windows-only")
    def test_default_protector_is_current_user_dpapi_and_leaks_no_plain_text(self):
        store = login_module.SessionStore(directory=str(self.directory))
        store.save(session_for())
        raw = self.visible_bytes()
        self.assertTrue(raw)
        self.assertNotIn(MARKER.encode(), raw)
        self.assertNotIn(b"SESSDATA", raw)
        self.assertEqual(store.load().cookie_value("SESSDATA"), MARKER)
        # Tampered DPAPI data must degrade to "logged out", not raise.
        data = bytearray(store.path.read_bytes())
        data[-5] ^= 0xFF
        store.path.write_bytes(bytes(data))
        self.assertIsNone(store.load())

    def test_session_cookiejar_is_domain_constrained(self):
        evil = login_module.SessionCookie(name="tracker", value="evil", domain=".evil.example")
        jar = login_module.session_cookiejar(session_for(extra=(evil,)))
        names = {cookie.name: cookie for cookie in jar}
        self.assertIn("SESSDATA", names)
        self.assertNotIn("tracker", names)

    def test_attach_session_is_bilibili_only_and_anonymous_without_a_store(self):
        class Engine:
            def __init__(self):
                self.cookiejar = http.cookiejar.CookieJar()

        url = "https://www.bilibili.com/video/BV1xx411c7mD"
        with mock.patch.dict(os.environ, {login_module.SESSION_ENV: str(self.directory)}):
            self.assertFalse(login_module.attach_session(Engine(), url))
            # attach_session builds its own store, so the fixture must use the
            # same default protector the product uses on this machine.
            login_module.SessionStore(directory=str(self.directory)).save(session_for())
            engine = Engine()
            self.assertTrue(login_module.attach_session(engine, url))
            self.assertEqual(
                {cookie.name for cookie in engine.cookiejar}, 
                {"SESSDATA", "bili_jct", "DedeUserID"},
            )
            other = Engine()
            self.assertFalse(
                login_module.attach_session(other, "https://video.example.test/clip")
            )
            self.assertEqual(list(other.cookiejar), [])


class AttachSessionBoundaryTest(unittest.TestCase):
    """Session injection must be HTTPS-only, credential-free and never HTTP-bound."""

    class Engine:
        def __init__(self):
            self.cookiejar = http.cookiejar.CookieJar()

    def setUp(self):
        self.directory = Path(tempfile.mkdtemp(prefix="bili-login-attach-", dir=scratch()))
        self.addCleanup(shutil.rmtree, self.directory, True)

    class ReadTripwire:
        def __init__(self):
            self.reads = 0

        def load(self):
            self.reads += 1
            raise AssertionError("an untrusted media URL must not read the session")

        load_session = load

    def assert_untrusted_transport_is_refused(self, url):
        tripwire = self.ReadTripwire()
        engine = self.Engine()
        with mock.patch.object(login_module, "SessionStore", lambda: tripwire):
            self.assertFalse(login_module.attach_session(engine, url), url)
        self.assertEqual(list(engine.cookiejar), [], url)
        self.assertEqual(tripwire.reads, 0, f"the session was read for {url}")

    def test_plain_http_userinfo_and_odd_ports_never_read_or_inject_the_session(self):
        for url in (
            "http://www.bilibili.com/video/BV1xx411c7mD/",
            "http://passport.bilibili.com/x",
            "https://user:secret@www.bilibili.com/video/BV1xx411c7mD/",
            "https://www.bilibili.com:8443/video/BV1xx411c7mD/",
            "https://www.bilibili.com:0/video/BV1xx411c7mD/",
        ):
            with self.subTest(url=url):
                self.assert_untrusted_transport_is_refused(url)

    def test_https_requests_receive_the_session(self):
        session = login_module.BilibiliSession(
            cookies=(
                login_module.SessionCookie(
                    name="SESSDATA", value=MARKER, domain=".bilibili.com", secure=True
                ),
            ),
            saved_at=time.time(),
        )
        login_module.SessionStore(directory=str(self.directory)).save(session)
        with mock.patch.dict(os.environ, {login_module.SESSION_ENV: str(self.directory)}):
            for url in (
                "https://www.bilibili.com/video/BV1xx411c7mD/",
                "https://www.bilibili.com:443/video/BV1xx411c7mD/",
                "https://api.bilibili.com/x",
            ):
                engine = self.Engine()
                self.assertTrue(login_module.attach_session(engine, url), url)
                self.assertEqual(
                    {cookie.name for cookie in engine.cookiejar}, {"SESSDATA"}, url
                )

    def test_insecure_source_cookie_is_injected_only_as_secure(self):
        session = login_module.BilibiliSession(
            cookies=(
                login_module.SessionCookie(
                    name="SESSDATA", value=MARKER, domain=".bilibili.com", secure=False
                ),
                login_module.SessionCookie(
                    name="bili_jct", value="csrf", domain=".bilibili.com", secure=False
                ),
            ),
            saved_at=time.time(),
        )
        login_module.SessionStore(directory=str(self.directory)).save(session)
        with mock.patch.dict(os.environ, {login_module.SESSION_ENV: str(self.directory)}):
            engine = self.Engine()
            self.assertTrue(login_module.attach_session(
                engine, "https://www.bilibili.com/video/BV1xx411c7mD/"
            ))
            cookies = list(engine.cookiejar)
            self.assertTrue(cookies)
            self.assertTrue(
                all(cookie.secure for cookie in cookies),
                "a non-secure source cookie must not be able to travel over HTTP",
            )
            # The same session still must not attach to a plain-HTTP request.
            self.assert_untrusted_transport_is_refused(
                "http://www.bilibili.com/video/BV1xx411c7mD/"
            )


class QrClientTest(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp(prefix="bili-login-client-", dir=scratch()))
        self.store = make_store(self.directory, ReversibleProtector())

    def tearDown(self):
        shutil.rmtree(self.directory, ignore_errors=True)

    def handler(self, entries, transport=None):
        position = {"index": 0}

        def handle(call):
            if call["url"].endswith(GENERATE_PATH):
                return ok({"url": QR_URL, "qrcode_key": QR_KEY})
            if call["url"].endswith(POLL_PATH):
                if position["index"] < len(entries):
                    value = entries[position["index"]]
                    position["index"] += 1
                    if callable(value):
                        return value(call)
                    return value
                return poll_body(CODE_WAITING)
            raise AssertionError(f"unexpected endpoint: {call['url']}")
        return handle

    def client(self, transport):
        return login_module.QrLoginClient(transport=transport)

    def commit(self, client):
        session = client.take_session()
        if session is not None:
            self.store.save(session)
        return session

    def test_generate_returns_a_trusted_https_url_for_local_rendering(self):
        transport = FakeTransport(self.handler([]))
        client = self.client(transport)
        url = client.generate()
        self.assertEqual(url, QR_URL)
        self.assertTrue(is_trusted_https(url), url)
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(urlsplit(transport.calls[0]["url"]).path, GENERATE_PATH)
        # The key may not ride along in the URL handed to the renderer.
        self.assertNotIn(QR_KEY, str(url))
        self.assertNotIn(QR_URL, repr(url), "the QR address must stay out of repr()")

    def test_trust_rules_are_exact_for_host_scheme_and_credentials(self):
        trusted = login_module.trusted_url
        for url in (
            QR_URL,
            "https://bilibili.com/x",
            "https://api.bilibili.com/x",
            "https://BILIBILI.COM/x",
        ):
            self.assertTrue(trusted(url), url)
        for url in (
            "http://passport.bilibili.com/qr",
            "https://bilibili.com.evil.example/qr",
            "https://evil.example/?next=bilibili.com",
            "https://bilibili.com@evil.example/qr",
            "https://bilibili.com:8443/qr",
            "https:///qr",
            "",
            None,
        ):
            self.assertFalse(trusted(url), url)

    def test_poll_maps_every_official_web_state(self):
        cases = [
            (CODE_WAITING, "waiting"),
            (CODE_SCANNED, "scanned"),
            (CODE_EXPIRED, "expired"),
        ]
        for code, expected in cases:
            with self.subTest(code=code):
                transport = FakeTransport(self.handler([poll_body(code, expected)]))
                client = self.client(transport)
                client.generate()
                self.assertEqual(state_of(client.poll()), expected)
                self.assertIsNone(client.take_session(), "no session before success")
                self.assertIsNone(self.store.load(), "no session before success")

    def test_unknown_poll_code_is_error_and_saves_nothing(self):
        transport = FakeTransport(self.handler([poll_body(12345, "boom")]))
        client = self.client(transport)
        client.generate()
        self.assertEqual(state_of(client.poll()), "error")
        self.assertIsNone(client.take_session())

    def test_transport_failure_is_error_and_saves_nothing(self):
        def explode(call):
            raise OSError("synthetic network failure " + MARKER)

        transport = FakeTransport(self.handler([explode]))
        client = self.client(transport)
        client.generate()
        status = client.poll()
        self.assertEqual(state_of(status), "error")
        self.assertNotIn(MARKER, repr(status))
        self.assertNotIn(QR_KEY, repr(status))
        self.assertIsNone(client.take_session())

    def test_success_with_valid_web_session_is_saved(self):
        transport = FakeTransport(None)

        def succeed(call):
            transport.set("SESSDATA", MARKER)
            transport.set("bili_jct", "csrf-value")
            return poll_body(CODE_SUCCESS)

        transport.handler = self.handler([succeed], transport)
        client = self.client(transport)
        client.generate()
        self.assertEqual(state_of(client.poll()), "success")
        session = self.commit(client)
        self.assertIsNotNone(session)
        self.assertEqual(self.store.load().cookie_value("SESSDATA"), MARKER)
        self.assertIsNone(client.take_session(), "the session is handed over once")

    def test_success_without_a_web_session_is_not_reported_as_logged_in(self):
        transport = FakeTransport(self.handler([poll_body(CODE_SUCCESS)]))
        client = self.client(transport)
        client.generate()
        self.assertNotEqual(state_of(client.poll()), "success")
        self.assertIsNone(client.take_session())
        self.assertIsNone(self.store.load())

    def test_only_official_web_qr_endpoints_are_used(self):
        transport = FakeTransport(self.handler([]))
        client = self.client(transport)
        client.generate()
        client.poll()
        paths = set(transport.paths())
        self.assertEqual(paths, {GENERATE_PATH, POLL_PATH})
        self.assertEqual(transport.hosts(), {"passport.bilibili.com"})
        joined = " ".join(call["url"] for call in transport.calls)
        self.assertNotIn("passport-tv-login", joined)
        self.assertNotIn("cookie/refresh", joined)
        self.assertNotIn("confirm/refresh", joined)

    def test_generate_refuses_an_untrusted_qr_url(self):
        def evil(call):
            return ok({"url": "https://evil.example/qr", "qrcode_key": QR_KEY})

        transport = FakeTransport(evil)
        client = self.client(transport)
        with self.assertRaises(Exception):
            client.generate()
        self.assertIsNone(self.store.load())

    def test_poll_success_ignores_an_unused_untrusted_continuation_url(self):
        transport = FakeTransport(None)

        def succeed(call):
            transport.set("SESSDATA", MARKER)
            return ok({
                "code": CODE_SUCCESS,
                "url": "https://evil.example/steal?SESSDATA=" + MARKER,
            })

        transport.handler = self.handler([succeed], transport)
        client = self.client(transport)
        client.generate()
        self.assertEqual(state_of(client.poll()), "success")
        self.assertEqual(client.take_session().cookie_value("SESSDATA"), MARKER)
        self.assertEqual(transport.hosts(), {"passport.bilibili.com"})

    def test_closing_invalidates_an_in_flight_success(self):
        entered = threading.Event()
        release = threading.Event()
        transport = FakeTransport(None)

        def blocking(call):
            entered.set()
            release.wait(5)
            transport.set("SESSDATA", MARKER)
            return poll_body(CODE_SUCCESS)

        transport.handler = self.handler([blocking], transport)
        client = self.client(transport)
        client.generate()
        result = {}
        thread = threading.Thread(target=lambda: result.setdefault("status", client.poll()))
        thread.start()
        self.assertTrue(entered.wait(5))
        client.close()
        release.set()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertIsNone(result["status"], "a closed challenge yields no status")
        self.assertIsNone(self.store.load())
        self.assertIsNone(client.take_session())

    def test_regenerating_the_code_invalidates_the_old_poll(self):
        entered = threading.Event()
        release = threading.Event()
        transport = FakeTransport(None)

        def old_success(call):
            entered.set()
            release.wait(5)
            transport.set("SESSDATA", MARKER)
            return poll_body(CODE_SUCCESS)

        transport.handler = self.handler([old_success], transport)
        client = self.client(transport)
        client.generate()
        result = {}
        thread = threading.Thread(target=lambda: result.setdefault("status", client.poll()))
        thread.start()
        self.assertTrue(entered.wait(5))
        client.generate()
        release.set()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertIsNone(result["status"], "the replaced challenge yields no status")
        self.assertIsNone(self.store.load())

    def test_cancelling_the_challenge_invalidates_the_old_poll(self):
        entered = threading.Event()
        release = threading.Event()
        transport = FakeTransport(None)

        def old_success(call):
            entered.set()
            release.wait(5)
            transport.set("SESSDATA", MARKER)
            return poll_body(CODE_SUCCESS)

        transport.handler = self.handler([old_success], transport)
        client = self.client(transport)
        client.generate()
        result = {}
        thread = threading.Thread(target=lambda: result.setdefault("status", client.poll()))
        thread.start()
        self.assertTrue(entered.wait(5))
        client.cancel()
        release.set()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertIsNone(result["status"], "a cancelled challenge yields no status")
        self.assertIsNone(client.take_session())
        self.assertIsNone(client.poll(), "no challenge remains after cancel")

    def test_poll_before_generate_or_after_close_returns_nothing(self):
        transport = FakeTransport(self.handler([]))
        client = self.client(transport)
        self.assertIsNone(client.poll())
        client.generate()
        self.assertEqual(state_of(client.poll()), "waiting")
        client.close()
        self.assertIsNone(client.poll())

    def test_no_automatic_refresh_or_retry_happens_behind_the_ui(self):
        transport = FakeTransport(self.handler([]))
        client = self.client(transport)
        client.generate()
        client.poll()
        before = len(transport.calls)
        time.sleep(0.05)
        self.assertEqual(len(transport.calls), before)
        self.assertFalse(any("refresh" in call["url"] for call in transport.calls))

    def test_status_objects_do_not_expose_the_key_or_cookies(self):
        transport = FakeTransport(self.handler([poll_body(CODE_WAITING)]))
        client = self.client(transport)
        client.generate()
        status = client.poll()
        text = repr(status)
        self.assertNotIn(QR_KEY, text)
        self.assertNotIn(MARKER, text)


class LoginDialogTest(unittest.TestCase):
    """Offscreen acceptance for the dialog and its thread-pool controller."""

    def setUp(self):
        self.directory = Path(tempfile.mkdtemp(prefix="bili-login-ui-", dir=scratch()))
        self.protector = ReversibleProtector()
        self.store = make_store(self.directory, self.protector)
        self.transport = None
        self.controller = None
        self.dialog = None

    def tearDown(self):
        if self.dialog is not None:
            self.dialog.close()
            self.dialog.deleteLater()
            _APP.processEvents()
        if self.controller is not None:
            self.controller.shutdown()
        shutil.rmtree(self.directory, ignore_errors=True)

    def scripted_transport(self, entries, generate_urls=(QR_URL,)):
        generate_count = {"value": 0}
        position = {"value": 0}

        def handle(call):
            if call["url"].endswith(GENERATE_PATH):
                index = min(generate_count["value"], len(generate_urls) - 1)
                generate_count["value"] += 1
                return ok({"url": generate_urls[index], "qrcode_key": QR_KEY})
            if call["url"].endswith(POLL_PATH):
                if position["value"] < len(entries):
                    value = entries[position["value"]]
                    position["value"] += 1
                    return value(call) if callable(value) else value
                return poll_body(CODE_WAITING)
            raise AssertionError(f"unexpected endpoint: {call['url']}")

        self.transport = FakeTransport(handle)
        return self.transport

    def make_dialog(self, entries=(), *, generate_urls=(QR_URL,), seed=None, factory=None):
        if factory is not None:
            self.client = None
            self.controller = login_page.QrLoginController(
                client_factory=factory, store=self.store, poll_interval_ms=20
            )
        else:
            transport = self.scripted_transport(entries, generate_urls)
            self.client = login_module.QrLoginClient(transport=transport)
            self.controller = login_page.QrLoginController(
                client=self.client, store=self.store, poll_interval_ms=20
            )
        self.dialog = login_page.BilibiliLoginDialog(controller=self.controller)
        if seed is not None:
            self.store.save(seed)
        return self.dialog

    def factory_for(self, handlers):
        transports = [FakeTransport(handler) for handler in handlers]
        created = []

        def factory():
            client = login_module.QrLoginClient(transport=transports[len(created)])
            created.append(client)
            return client

        return transports, created, factory

    def assert_no_secret_on_screen(self):
        texts = [
            self.dialog.status.text(),
            self.dialog.windowTitle(),
            self.dialog.retry_button.text(),
            self.dialog.logout_button.text(),
            self.dialog.qr_label.text(),
            repr(self.dialog.qr_label.pixmap()),
        ]
        for text in texts:
            self.assertNotIn(MARKER, text)
            self.assertNotIn(QR_KEY, text)

    def test_dialog_exposes_the_agreed_accessible_names(self):
        dialog = self.make_dialog()
        self.assertEqual(dialog.status.accessibleName(), "B 站登录状态")
        self.assertEqual(dialog.qr_label.accessibleName(), "B 站登录二维码")
        self.assertEqual(dialog.status.textFormat(), Qt.TextFormat.PlainText)

    def test_waiting_state_renders_the_qr_locally(self):
        dialog = self.make_dialog()
        dialog.open_login()
        self.assertTrue(
            wait_until(lambda: "等待扫码" in dialog.status.text()), dialog.status.text()
        )
        self.assertFalse(dialog.qr_label.pixmap().isNull(), "the QR image was not rendered")
        self.assertGreater(dialog.qr_label.pixmap().width(), 0)
        self.assertIsNotNone(login_page.qrcode, "the local encoder must be available")
        self.assertEqual(dialog.retry_button.text(), "获取二维码")
        self.assertEqual(dialog.logout_button.text(), "取消登录")
        self.assertEqual(
            {urlsplit(call["url"]).hostname for call in self.transport.calls},
            {"passport.bilibili.com"},
            "rendering the QR must not contact a third-party renderer",
        )
        self.assert_no_secret_on_screen()

    def test_scanned_state_asks_for_phone_confirmation(self):
        dialog = self.make_dialog([poll_body(CODE_SCANNED)])
        dialog.open_login()
        self.assertTrue(
            wait_until(lambda: "手机上确认" in dialog.status.text()), dialog.status.text()
        )
        self.assertEqual(dialog.retry_button.text(), "获取二维码")
        self.assertFalse(dialog.qr_label.pixmap().isNull())
        self.assert_no_secret_on_screen()

    def test_expired_state_clears_the_qr_and_offers_retry(self):
        dialog = self.make_dialog([poll_body(CODE_EXPIRED)])
        dialog.open_login()
        self.assertTrue(
            wait_until(lambda: "已过期" in dialog.status.text()), dialog.status.text()
        )
        self.assertTrue(dialog.qr_label.pixmap().isNull())
        self.assertEqual(dialog.retry_button.text(), "重新获取二维码")
        self.assertFalse(self.controller.logged_in)
        self.assertIsNone(self.store.load())
        self.assert_no_secret_on_screen()

    def test_failure_state_is_reported_without_leaking_details(self):
        dialog = self.make_dialog([poll_body(12345, "boom")])
        dialog.open_login()
        self.assertTrue(
            wait_until(lambda: "登录失败" in dialog.status.text()), dialog.status.text()
        )
        self.assertEqual(dialog.retry_button.text(), "重新获取二维码")
        self.assertEqual(dialog.status.property("state"), "error")
        self.assertIsNone(self.store.load())
        self.assert_no_secret_on_screen()

    def test_success_state_marks_the_session_valid_and_clears_the_qr(self):
        def succeed(call):
            self.transport.set("SESSDATA", MARKER)
            self.transport.set("bili_jct", "csrf-value")
            return poll_body(CODE_SUCCESS)

        dialog = self.make_dialog([succeed])
        dialog.open_login()
        self.assertTrue(
            wait_until(lambda: "已登录" in dialog.status.text()), dialog.status.text()
        )
        self.assertTrue(self.controller.logged_in)
        self.assertEqual(self.store.status(), "valid")
        self.assertEqual(self.store.load().cookie_value("SESSDATA"), MARKER)
        self.assertTrue(dialog.qr_label.pixmap().isNull())
        self.assertEqual(dialog.retry_button.text(), "重新登录")
        self.assertEqual(dialog.logout_button.text(), "退出登录")
        self.assertEqual(dialog.status.property("state"), "success")
        self.assert_no_secret_on_screen()

    def drain(self, seconds=0.25):
        """Process Qt events for a short settling window without a predicate."""
        wait_until(lambda: False, timeout=seconds)

    def test_success_code_without_a_session_is_not_reported_as_logged_in(self):
        dialog = self.make_dialog([poll_body(CODE_SUCCESS)])
        dialog.open_login()
        self.assertTrue(
            wait_until(lambda: self.controller.state == "error"), self.controller.state
        )
        self.assertFalse(self.controller.logged_in)
        self.assertIsNone(self.store.load())
        self.assertEqual(dialog.retry_button.text(), "重新获取二维码")
        self.assert_no_secret_on_screen()

    def test_retry_starts_a_new_code_and_drops_the_old_challenge(self):
        entered = threading.Event()
        release = threading.Event()
        finished = threading.Event()
        second_url = "https://passport.bilibili.com/qr/synthetic-second"

        def old_success(call):
            entered.set()
            release.wait(8)
            self.transport.set("SESSDATA", MARKER)
            finished.set()
            return poll_body(CODE_SUCCESS)

        dialog = self.make_dialog([old_success], generate_urls=(QR_URL, second_url))
        rendered = []
        self.controller.qr_ready.connect(rendered.append)
        dialog.open_login()
        self.assertTrue(wait_until(lambda: entered.is_set(), timeout=8), "the poll never started")
        dialog.retry_button.click()
        self.assertTrue(
            wait_until(lambda: second_url in rendered),
            "retry did not render the second code",
        )
        release.set()
        self.assertTrue(wait_until(lambda: finished.is_set(), timeout=8))
        self.drain()
        self.assertIsNone(self.store.load(), "the replaced challenge must not log in")
        self.assertFalse(self.controller.logged_in)
        generates = [
            call["url"] for call in self.transport.calls
            if call["url"].endswith(GENERATE_PATH)
        ]
        self.assertEqual(len(generates), 2)
        self.assert_no_secret_on_screen()

    def test_retry_uses_a_fresh_transport_and_a_late_old_poll_cannot_write(self):
        first_url = "https://passport.bilibili.com/qr/attempt-one"
        second_url = "https://passport.bilibili.com/qr/attempt-two"
        old_poll = threading.Event()
        release_old = threading.Event()
        finished_old = threading.Event()

        def old_handler(call):
            if call["url"].endswith(GENERATE_PATH):
                return ok({"url": first_url, "qrcode_key": "old-key"})
            old_poll.set()
            release_old.wait(8)
            transports[0].set("SESSDATA", "old-session")
            finished_old.set()
            return poll_body(CODE_SUCCESS)

        def new_handler(call):
            if call["url"].endswith(GENERATE_PATH):
                return ok({"url": second_url, "qrcode_key": "new-key"})
            transports[1].set("SESSDATA", "new-session")
            return poll_body(CODE_SUCCESS)

        transports, created, factory = self.factory_for([old_handler, new_handler])
        dialog = self.make_dialog(factory=factory)
        rendered = []
        self.controller.qr_ready.connect(rendered.append)
        dialog.open_login()
        self.assertTrue(wait_until(lambda: first_url in rendered), rendered)
        self.assertTrue(
            wait_until(lambda: old_poll.is_set(), timeout=8), "the old poll never started"
        )
        self.controller.start()
        self.assertTrue(
            wait_until(lambda: self.store.load() is not None, timeout=8),
            "the new attempt did not log in",
        )
        self.assertEqual(self.store.load().cookie_value("SESSDATA"), "new-session")
        self.assertEqual(len(created), 2, "each attempt must build its own client")
        self.assertIsNot(transports[0], transports[1])
        self.assertIs(created[1]._transport, transports[1])
        release_old.set()
        self.assertTrue(wait_until(lambda: finished_old.is_set(), timeout=8))
        self.drain()
        self.assertEqual(
            self.store.load().cookie_value("SESSDATA"),
            "new-session",
            "a late old poll must not overwrite the newer session",
        )
        self.assertTrue(self.controller.logged_in)
        self.assertEqual(self.controller.state, "success")
        self.assert_no_secret_on_screen()

    def test_a_slow_old_generate_cannot_replace_the_new_code(self):
        first_url = "https://passport.bilibili.com/qr/attempt-one"
        second_url = "https://passport.bilibili.com/qr/attempt-two"
        old_generate = threading.Event()
        release_old = threading.Event()
        finished_old = threading.Event()

        def old_handler(call):
            old_generate.set()
            release_old.wait(8)
            finished_old.set()
            return ok({"url": first_url, "qrcode_key": "old-key"})

        def new_handler(call):
            if call["url"].endswith(GENERATE_PATH):
                return ok({"url": second_url, "qrcode_key": "new-key"})
            transports[1].set("SESSDATA", "new-session")
            return poll_body(CODE_SUCCESS)

        transports, created, factory = self.factory_for([old_handler, new_handler])
        dialog = self.make_dialog(factory=factory)
        rendered = []
        self.controller.qr_ready.connect(rendered.append)
        dialog.open_login()
        self.assertTrue(
            wait_until(lambda: old_generate.is_set(), timeout=8),
            "the old generate never started",
        )
        self.controller.start()
        self.assertTrue(
            wait_until(lambda: self.store.load() is not None, timeout=8),
            "the new attempt did not log in",
        )
        self.assertEqual(len(created), 2)
        self.assertIsNot(transports[0], transports[1])
        self.assertNotIn(first_url, rendered, "the old code was never live")
        release_old.set()
        self.assertTrue(wait_until(lambda: finished_old.is_set(), timeout=8))
        self.drain()
        self.assertNotIn(
            first_url, rendered, "a stale generate must not replace the new code"
        )
        self.assertEqual(self.store.load().cookie_value("SESSDATA"), "new-session")
        self.assertEqual(self.controller.state, "success")
        self.assert_no_secret_on_screen()

    def test_logout_clears_the_session_and_a_late_success_cannot_resurrect_it(self):
        entered = threading.Event()
        release = threading.Event()
        finished = threading.Event()
        self.make_dialog(seed=session_for())
        self.dialog.open_login()
        self.assertTrue(
            wait_until(lambda: "已登录" in self.dialog.status.text()), self.dialog.status.text()
        )

        def late_success(call):
            entered.set()
            release.wait(8)
            self.transport.set("SESSDATA", MARKER)
            finished.set()
            return poll_body(CODE_SUCCESS)

        self.scripted_transport([late_success])
        self.client = login_module.QrLoginClient(transport=self.transport)
        self.controller.client = self.client
        self.dialog.retry_button.click()
        self.assertTrue(wait_until(lambda: entered.is_set(), timeout=8), "the new challenge never polled")
        self.dialog.logout_button.click()
        self.assertIsNone(self.store.load(), "local exit must clear the session")
        self.assertFalse(self.controller.logged_in)
        self.assertIn("已退出", self.dialog.status.text())
        release.set()
        self.assertTrue(wait_until(lambda: finished.is_set(), timeout=8))
        self.drain()
        self.assertIsNone(self.store.load(), "a late confirmation must not rewrite the session")
        self.assertFalse(self.controller.logged_in)
        self.assert_no_secret_on_screen()

    def test_closing_the_dialog_invalidates_a_late_success(self):
        entered = threading.Event()
        release = threading.Event()
        finished = threading.Event()

        def late_success(call):
            entered.set()
            release.wait(8)
            self.transport.set("SESSDATA", MARKER)
            finished.set()
            return poll_body(CODE_SUCCESS)

        dialog = self.make_dialog([late_success])
        dialog.open_login()
        self.assertTrue(wait_until(lambda: entered.is_set(), timeout=8), "the challenge never polled")
        dialog.close()
        release.set()
        self.assertTrue(wait_until(lambda: finished.is_set(), timeout=8))
        self.drain()
        self.assertIsNone(self.store.load())
        self.assertFalse(self.controller.logged_in)
        self.assertTrue(self.transport.closed)
        self.assert_no_secret_on_screen()

    def test_polling_never_runs_on_the_qt_thread(self):
        seen = {"thread": None, "entered": threading.Event()}

        def slow_poll(call):
            seen["thread"] = threading.get_ident()
            seen["entered"].set()
            return poll_body(CODE_SCANNED)

        dialog = self.make_dialog([slow_poll])
        dialog.open_login()
        self.assertTrue(seen["entered"].wait(8), "the poll never ran")
        self.assertNotEqual(seen["thread"], _MAIN_THREAD)
        # The dialog still updates while the worker thread is alive.
        self.assertTrue(
            wait_until(lambda: "手机上确认" in dialog.status.text()), dialog.status.text()
        )

    def test_valid_saved_session_opens_logged_in_without_a_new_qr(self):
        dialog = self.make_dialog(seed=session_for())
        dialog.open_login()
        self.assertTrue(
            wait_until(lambda: "已登录" in dialog.status.text()), dialog.status.text()
        )
        self.assertEqual(self.transport.calls, [], "no code is requested when already logged in")
        self.assertEqual(dialog.retry_button.text(), "重新登录")
        self.assertEqual(dialog.logout_button.text(), "退出登录")
        self.assertTrue(dialog.qr_label.pixmap().isNull())

    def test_expired_saved_session_prompts_a_new_scan(self):
        now = time.time()
        dialog = self.make_dialog(seed=session_for(expires=int(now + 1)))
        control = mock.patch.object(login_module.time, "time", return_value=now + 60)
        control.start()
        self.addCleanup(control.stop)
        dialog.open_login()
        self.assertTrue(
            wait_until(lambda: "过期" in dialog.status.text()), dialog.status.text()
        )
        self.assertEqual(self.transport.calls, [], "an expired session is not refreshed automatically")
        self.assertEqual(dialog.retry_button.text(), "重新获取二维码")
        self.assertFalse(self.controller.logged_in)


class QrControllerFactoryFailureTest(unittest.TestCase):
    """An explicit client_factory failure must stay local, redacted and retryable."""

    def setUp(self):
        self.directory = Path(tempfile.mkdtemp(prefix="bili-login-factory-", dir=scratch()))
        self.store = make_store(self.directory, ReversibleProtector())
        self.controller = None

    def tearDown(self):
        if self.controller is not None:
            self.controller.shutdown()
        shutil.rmtree(self.directory, ignore_errors=True)

    def test_factory_failure_is_retryable_and_never_builds_a_network_client(self):
        armed = {"fail": True}
        events = []

        def factory():
            if armed["fail"]:
                raise RuntimeError("synthetic factory failure " + MARKER)
            return login_module.QrLoginClient(transport=FakeTransport(handler))

        def handler(call):
            if call["url"].endswith(GENERATE_PATH):
                return ok({"url": QR_URL, "qrcode_key": QR_KEY})
            return poll_body(CODE_WAITING)

        controller = login_page.QrLoginController(
            client_factory=factory, store=self.store, poll_interval_ms=20
        )
        self.controller = controller
        controller.state_changed.connect(lambda state, text: events.append((state, text)))
        submitted = []
        original_submit = controller._submit
        controller._submit = lambda *args, **kwargs: submitted.append((args, kwargs))
        try:
            controller.start()
        finally:
            controller._submit = original_submit

        self.assertEqual(submitted, [], "a failed factory must not submit a request")
        self.assertIsNone(controller.client, "no default network client may be created")
        self.assertEqual(controller.state, login_module.ERROR)
        self.assertFalse(controller.logged_in)
        self.assertIsNone(self.store.load())
        errors = [text for state, text in events if state == login_module.ERROR]
        self.assertTrue(errors, events)
        self.assertTrue(errors[-1].strip(), "the error must stay user-visible")
        self.assertNotIn(MARKER, errors[-1])
        self.assertNotIn("synthetic factory failure", errors[-1])

        # The same controller must recover on the next attempt.
        armed["fail"] = False
        rendered = []
        controller.qr_ready.connect(rendered.append)
        controller.start()
        self.assertTrue(
            wait_until(lambda: bool(rendered), timeout=8),
            "retry after a factory failure did not produce a code",
        )
        self.assertEqual(rendered[0], QR_URL)
        self.assertEqual(controller.state, login_module.WAITING)
        self.assertIsNotNone(controller.client)


if __name__ == "__main__":
    unittest.main()
