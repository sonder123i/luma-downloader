"""Offline acceptance suite for YouTube session import and local management (#70).

Everything here is sample data.  No test touches youtube.com, a Google login
page, a browser profile, the real ``%LOCALAPPDATA%`` directory or a real
account:

* the worker runs in a subprocess whose ``yt_dlp`` package is replaced by a
  sample fixture that reports the cookies it was handed and performs no
  network I/O;
* the session store receives a disposable path and, where DPAPI itself is not
  the behaviour under test, a reversible stand-in protector;
* the Qt dialog is driven offscreen with a temporary store and patched file
  pickers; every temporary file stays under ``.tmp``.

Contract under test
-------------------
* ``SessionStore(path=None, *, protector=None)`` owns an independent
  ``youtube_session.bin`` under the same per-user data directory and with the
  same current-user DPAPI protector as the Bilibili session.  Writes are
  atomic; missing, corrupt, foreign or expired data reads as an empty tuple.
  ``import_file`` accepts only a Netscape seven-column file (including
  ``#HttpOnly_`` rows), keeps only valid cookie rows for the three public
  YouTube hosts, requires at least one of ``SID``, ``SAPISID``,
  ``__Secure-1PAPISID`` or ``__Secure-3PAPISID``, forces every kept cookie
  ``Secure`` and honours the include-subdomains flag, path and expiry.  A
  failed import raises ``SessionError`` with fixed, redacted text and leaves
  the previous valid session untouched; the source file is read-only and can
  never be the session file itself.  A protector failure must not fall back
  to a plaintext file.
* ``attach_session(engine, source_url)`` accepts only the original https
  address on exactly ``youtube.com``, ``www.youtube.com`` or
  ``m.youtube.com`` with no userinfo, no trailing dot and only the default or
  an explicit 443 port.  It refuses before reading the session and injects
  cookies into the engine's real yt-dlp cookie jar by domain.  No global
  ``Cookie`` HTTP header, ``cookiefile``/``cookiesfrombrowser`` option or
  exported temporary cookie file is used, and no YouTube cookie can travel to
  a Google login page, a media CDN, Bilibili or a third party.
* The real worker attaches the session on all three paths
  ``inspect_youtube_playlist``, ``inspect`` and ``download``, authenticated on
  the *raw* input (an http playlist is canonicalised for extraction but stays
  anonymous), and every other platform keeps its old anonymous behaviour.
* ``YouTubeLoginDialog(parent=None, *, store=None)`` exposes
  ``youtubeImportButton``, ``youtubeClearButton`` and ``youtubeSessionStatus``,
  imports only an explicitly chosen ``cookies.txt``, leaves everything
  unchanged when the picker is cancelled, clears the local session, reports
  ``未导入``/``已导入`` in fixed Chinese text and never shows a cookie, a
  cookie name, the session state or an import path.  ``LinkPage`` exposes
  ``youtubeLoginButton`` which opens the dialog.
* Cookie values never reach worker input, the command line, the environment,
  logs, exception text, history, the queue, IPC or a plaintext file.

Production code is intentionally not imported for mutation; where the
implementation has not landed yet the tests are red, not lenient.
"""

from __future__ import annotations

import contextlib
import http.cookiejar
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import unittest
import urllib.request
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QObject, QTimer, Signal  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QFileDialog,
    QLabel,
    QMessageBox,
    QPushButton,
)

from yt_dlp.cookies import YoutubeDLCookieJar  # noqa: E402

from link_downloader import bilibili_login as bili_login  # noqa: E402
from link_downloader import history_bridge as history_module  # noqa: E402
from link_downloader import link_page as link_page_module  # noqa: E402
from link_downloader import video_queue as video_queue_module  # noqa: E402
from link_downloader import youtube_login as login_module  # noqa: E402
from link_downloader import youtube_login_page as login_page  # noqa: E402

_APP = None

MARKER = "fixture-yt-sid-70c31f0a"
MARKER2 = "fixture-yt-sid-second-4b81"
SECOND_VALUE = "fixture-sapisid-70c31f0a"
PREF_VALUE = "fixture-pref-value-70c31f0a"
LOGIN_NAMES = ("SID", "SAPISID", "__Secure-1PAPISID", "__Secure-3PAPISID")
YOUTUBE_HOSTS = ("youtube.com", "www.youtube.com", "m.youtube.com")
FUTURE = 4102444800  # 2100-01-01
PAST = 1  # 1970-01-01
HEADER = "# Netscape HTTP Cookie File\n"

PLAYLIST_ID = "PL" + "a1b2c3d4e5f60718293a4b5c6d7e8f90"
WATCH_URL = "https://www.youtube.com/watch?v=vid00000001"
BILI_URL = "https://www.bilibili.com/video/BV1xx411c7mD/"


def setUpModule():
    global _APP
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    _APP = QApplication.instance() or QApplication([])
    _APP.setApplicationName("LinkDownloadYouTubeLoginTest")


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------


def scratch():
    path = ROOT / ".tmp"
    path.mkdir(exist_ok=True)
    return path


def make_scratch(prefix):
    return Path(tempfile.mkdtemp(prefix=prefix, dir=scratch()))


def wait_until(predicate, timeout=8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _APP.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    _APP.processEvents()
    return predicate()


class ReversibleProtector:
    """Synthetic current-user protector: reversible but never plain text."""

    PREFIX = b"YTS1"

    def __init__(self, key=0x5A):
        self.key = key
        self.calls = 0

    def protect(self, data):
        self.calls += 1
        return self.PREFIX + bytes(byte ^ self.key for byte in data)

    def unprotect(self, blob):
        if not blob.startswith(self.PREFIX):
            raise ValueError("not a fixture protected blob")
        return bytes(byte ^ self.key for byte in blob[len(self.PREFIX):])


class FailingProtector(ReversibleProtector):
    def __init__(self, fail_on=2):
        super().__init__()
        self.fail_on = fail_on

    def protect(self, data):
        self.calls += 1
        if self.calls >= self.fail_on:
            raise OSError("fixture protection failure")
        return self.PREFIX + bytes(byte ^ self.key for byte in data)


@contextlib.contextmanager
def no_network():
    """Make any accidental socket use a loud failure."""

    def refuse(*args, **kwargs):
        raise AssertionError("a pure offline test tried to open a socket")

    with mock.patch.object(socket, "socket", refuse), \
            mock.patch.object(socket, "create_connection", refuse):
        yield


def cookie_line(
    domain,
    name,
    value,
    *,
    include_subdomains=True,
    path="/",
    secure=True,
    expires=FUTURE,
    http_only=False,
):
    """One tab-separated Netscape cookie row."""
    row = [
        ("#HttpOnly_" + domain) if http_only else domain,
        "TRUE" if include_subdomains else "FALSE",
        path,
        "TRUE" if secure else "FALSE",
        str(expires),
        name,
        value,
    ]
    return "\t".join(row)


def youtube_lines(*, marker=MARKER, expires=FUTURE, secure=True):
    return [
        cookie_line(".youtube.com", "SID", marker, expires=expires, secure=secure),
        cookie_line(".youtube.com", "SAPISID", SECOND_VALUE, expires=expires, secure=secure),
        cookie_line(".youtube.com", "PREF", PREF_VALUE, expires=expires, secure=secure),
    ]


def write_cookie_file(path, lines, *, newline="\n", header=True):
    path = Path(path)
    text = (HEADER if header else "") + newline.join(lines) + newline
    path.write_text(text, encoding="utf-8", newline="")
    return path


def make_store(path, protector=None):
    return login_module.SessionStore(path=Path(path), protector=protector)


def field(cookie, name, default=None):
    if isinstance(cookie, dict):
        return cookie.get(name, default)
    return getattr(cookie, name, default)


def cookie_names(loaded):
    return [field(cookie, "name") for cookie in loaded]


def cookie_value(loaded, name):
    for cookie in loaded:
        if field(cookie, "name") == name:
            return field(cookie, "value")
    return None


def cookie_host(cookie):
    domain = field(cookie, "domain") or ""
    return str(domain).casefold().lstrip(".")


def cookie_header(jar, url):
    request = urllib.request.Request(url, headers={"User-Agent": "fixture"})
    jar.add_cookie_header(request)
    return request.get_header("Cookie")


class StrictJar(YoutubeDLCookieJar):
    """The real yt-dlp jar with host-only cookies actually treated as such."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.set_policy(http.cookiejar.DefaultCookiePolicy(
            strict_ns_domain=http.cookiejar.DefaultCookiePolicy.DomainStrictNonDomain
        ))


class Engine:
    def __init__(self, jar=None):
        self.cookiejar = jar if jar is not None else http.cookiejar.CookieJar()
        self.params = {}

    def options(self):
        return dict(self.params)


class ReadTripwire:
    """A store stand-in that fails the test if an untrusted URL reads it."""

    def __init__(self):
        self.reads = 0

    def load(self):
        self.reads += 1
        raise AssertionError("an untrusted URL must not read the session")

    load_session = load


# ---------------------------------------------------------------------------
# Session store: location, atomicity and corruption
# ---------------------------------------------------------------------------


class StoreBasicsTest(unittest.TestCase):
    def setUp(self):
        self.directory = make_scratch("yt-login-store-")
        self.addCleanup(shutil.rmtree, self.directory, True)
        self.session_path = self.directory / "youtube_session.bin"

    def seed(self, marker=MARKER):
        source = write_cookie_file(
            self.directory / "source.txt", youtube_lines(marker=marker)
        )
        make_store(self.session_path, ReversibleProtector()).import_file(source)
        return source

    def test_default_path_reuses_the_bilibili_directory_with_its_own_file(self):
        with mock.patch.dict(os.environ, {bili_login.SESSION_ENV: str(self.directory)}):
            store = login_module.SessionStore()
            path = Path(store.path)
            bili_path = Path(bili_login.SessionStore(directory=str(self.directory)).path)
        self.assertEqual(path.name, "youtube_session.bin")
        self.assertEqual(path.parent, self.directory)
        self.assertEqual(bili_path.name, "bilibili_session.bin")
        self.assertNotEqual(path, bili_path)

    def test_missing_session_reads_as_an_empty_tuple_and_clear_is_safe(self):
        store = make_store(self.session_path, ReversibleProtector())
        loaded = store.load()
        self.assertIsInstance(loaded, tuple)
        self.assertEqual(loaded, ())
        store.clear()
        self.assertEqual(store.load(), ())

    def test_valid_import_round_trips_and_keeps_the_source_untouched(self):
        source = write_cookie_file(self.directory / "cookies.txt", youtube_lines())
        before = source.read_bytes()
        protector = ReversibleProtector()
        store = make_store(self.session_path, protector)
        with no_network():
            store.import_file(source)
        self.assertEqual(source.read_bytes(), before, "the import must not edit its source")
        self.assertGreaterEqual(protector.calls, 1, "the session must be protected")
        loaded = store.load()
        self.assertIsInstance(loaded, tuple)
        self.assertTrue(loaded)
        self.assertIn("SID", cookie_names(loaded))
        self.assertEqual(cookie_value(loaded, "SID"), MARKER)
        self.assertTrue(all(field(cookie, "secure") is True for cookie in loaded))
        raw = self.session_path.read_bytes()
        self.assertNotIn(MARKER.encode(), raw, "the session file is plaintext")
        self.assertNotIn(b"SID\t", raw)
        again = make_store(self.session_path, ReversibleProtector())
        self.assertEqual(cookie_value(again.load(), "SID"), MARKER)

    def test_failed_import_keeps_the_previous_valid_session_and_no_temp_file(self):
        self.seed(MARKER)
        before = self.session_path.read_bytes()
        bad = write_cookie_file(
            self.directory / "bad.txt",
            [cookie_line(".youtube.com", "PREF", "only-a-preference")],
        )
        store = make_store(self.session_path, ReversibleProtector())
        with self.assertRaises(login_module.SessionError):
            store.import_file(bad)
        self.assertEqual(self.session_path.read_bytes(), before)
        self.assertEqual(cookie_value(store.load(), "SID"), MARKER)
        leftovers = [path.name for path in self.directory.rglob("*.tmp")]
        self.assertEqual(leftovers, [])

    def test_import_of_the_session_file_itself_cannot_overwrite_it(self):
        self.seed(MARKER)
        before = self.session_path.read_bytes()
        store = make_store(self.session_path, ReversibleProtector())
        try:
            store.import_file(self.session_path)
        except login_module.SessionError:
            ...
        self.assertEqual(self.session_path.read_bytes(), before)
        self.assertEqual(cookie_value(store.load(), "SID"), MARKER)

    def test_missing_source_and_directory_source_raise_redacted_session_error(self):
        token = "fixture-source-token"
        missing = self.directory / f"{token}.txt"
        store = make_store(self.session_path, ReversibleProtector())
        for source in (missing, self.directory):
            with self.subTest(source=source):
                try:
                    store.import_file(source)
                except login_module.SessionError as error:
                    text = "".join(traceback.format_exception(error))
                    self.assertNotIn(token, text)
                    self.assertNotIn(str(self.directory), text)
                    self.assertNotIn(MARKER, text)
                else:
                    self.fail("an unreadable import source must raise SessionError")

    def test_corrupt_or_tampered_session_reads_empty_and_can_be_replaced(self):
        self.seed()
        self.assertTrue(self.session_path.is_file())
        self.session_path.write_bytes(b"\x00not-a-session")
        store = make_store(self.session_path, ReversibleProtector())
        self.assertEqual(store.load(), ())
        self.seed(MARKER2)
        self.assertEqual(cookie_value(store.load(), "SID"), MARKER2)

        data = bytearray(self.session_path.read_bytes())
        data[-5] ^= 0xFF
        self.session_path.write_bytes(bytes(data))
        self.assertEqual(store.load(), ())

    def test_a_different_protector_cannot_open_the_session(self):
        source = write_cookie_file(self.directory / "cookies.txt", youtube_lines())
        make_store(self.session_path, ReversibleProtector()).import_file(source)
        other = make_store(self.session_path, ReversibleProtector(key=0x33))
        self.assertEqual(other.load(), ())

    def test_protector_failure_never_falls_back_to_plaintext(self):
        source = write_cookie_file(self.directory / "first.txt", youtube_lines())
        failing = FailingProtector(fail_on=1)
        store = make_store(self.session_path, failing)
        with self.assertRaises(login_module.SessionError):
            store.import_file(source)
        self.assertEqual(store.load(), ())
        self.assertFalse(self.session_path.exists())
        self.assertEqual(
            [path.name for path in self.directory.glob("*.bin")], [],
            "no session file may be written without protection",
        )
        self.assertEqual([path.name for path in self.directory.glob("*.tmp")], [])

        protector = FailingProtector(fail_on=2)
        store = make_store(self.session_path, protector)
        store.import_file(source)
        before = self.session_path.read_bytes()
        second = write_cookie_file(
            self.directory / "second.txt", youtube_lines(marker=MARKER2)
        )
        with self.assertRaises(login_module.SessionError):
            store.import_file(second)
        self.assertEqual(self.session_path.read_bytes(), before)
        self.assertEqual(cookie_value(store.load(), "SID"), MARKER)

    def test_clear_removes_the_file_and_any_staging_copy(self):
        self.seed()
        staging = self.session_path.with_name(self.session_path.name + ".tmp")
        staging.write_bytes(b"leftover")
        make_store(self.session_path, ReversibleProtector()).clear()
        self.assertFalse(self.session_path.exists())
        self.assertFalse(staging.exists())
        self.assertEqual(make_store(self.session_path, ReversibleProtector()).load(), ())

    def test_each_write_uses_its_own_encrypted_staging_file(self):
        """Two writes to one target must not share a predictable temp name."""
        first = write_cookie_file(self.directory / "first.txt", youtube_lines())
        second = write_cookie_file(
            self.directory / "second.txt", youtube_lines(marker=MARKER2)
        )
        store = make_store(self.session_path, ReversibleProtector())
        calls = []
        real_replace = os.replace

        def record(source, target):
            source = Path(source)
            calls.append((source, Path(target), source.read_bytes()))
            return real_replace(source, target)

        with mock.patch.object(login_module.os, "replace", side_effect=record):
            store.import_file(first)
            store.import_file(second)

        self.assertEqual(len(calls), 2)
        self.assertNotEqual(
            calls[0][0], calls[1][0],
            "two writes reused the same staging path",
        )
        for source, target, blob in calls:
            self.assertEqual(source.parent, self.session_path.parent)
            self.assertEqual(target, self.session_path)
            self.assertNotIn(MARKER.encode(), blob)
            self.assertNotIn(MARKER2.encode(), blob)
        self.assertEqual(cookie_value(store.load(), "SID"), MARKER2)
        self.assertEqual(
            [path.name for path in self.directory.glob("*.tmp*")], [],
            "a staging file was left behind",
        )

    def test_an_oversized_file_is_rejected_without_writing(self):
        # Sparse on disk but 64 MiB logically: a bounded read must not depend on
        # first loading the whole file into memory.
        source = self.directory / "sparse.txt"
        with open(source, "wb") as handle:
            handle.write(HEADER.encode("utf-8"))
            handle.seek(64 * 1024 * 1024)
            handle.write(b"\0")
        self.assertGreater(source.stat().st_size, 64 * 1024 * 1024)
        store = make_store(self.session_path, ReversibleProtector())
        with self.assertRaises(login_module.SessionError):
            store.import_file(source)
        self.assertEqual(store.load(), ())
        self.assertFalse(self.session_path.exists())

    @unittest.skipUnless(os.name == "nt", "DPAPI is Windows-only")
    def test_default_protector_is_current_user_dpapi(self):
        source = write_cookie_file(self.directory / "cookies.txt", youtube_lines())
        store = login_module.SessionStore(path=self.session_path)
        with no_network():
            store.import_file(source)
        raw = self.session_path.read_bytes()
        self.assertTrue(raw)
        self.assertNotIn(MARKER.encode(), raw)
        self.assertNotIn(SECOND_VALUE.encode(), raw)
        loaded = store.load()
        self.assertEqual(cookie_value(loaded, "SID"), MARKER)
        data = bytearray(raw)
        data[-5] ^= 0xFF
        self.session_path.write_bytes(bytes(data))
        self.assertEqual(store.load(), ())

    def test_an_expired_saved_session_reads_empty(self):
        source = write_cookie_file(
            self.directory / "short.txt",
            [cookie_line(".youtube.com", "SID", MARKER, expires=int(time.time()) + 2)],
        )
        store = make_store(self.session_path, ReversibleProtector())
        store.import_file(source)
        self.assertEqual(cookie_value(store.load(), "SID"), MARKER)
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline and store.load() != ():
            time.sleep(0.1)
        self.assertEqual(store.load(), (), "an expired session must read as empty")


# ---------------------------------------------------------------------------
# Netscape parsing: filtering, login-cookie requirement, field limits
# ---------------------------------------------------------------------------


class NetscapeParsingTest(unittest.TestCase):
    def setUp(self):
        self.directory = make_scratch("yt-login-parse-")
        self.addCleanup(shutil.rmtree, self.directory, True)
        self.session_path = self.directory / "youtube_session.bin"
        self.counter = 0

    def import_lines(self, lines, **kwargs):
        self.counter += 1
        source = write_cookie_file(
            self.directory / f"cookies-{self.counter}.txt", lines, **kwargs
        )
        store = make_store(self.session_path, ReversibleProtector())
        store.import_file(source)
        return store

    def assert_rejected(self, lines, **kwargs):
        with self.assertRaises(login_module.SessionError):
            self.import_lines(lines, **kwargs)

    def test_http_only_rows_are_accepted(self):
        store = self.import_lines([
            cookie_line(".youtube.com", "SID", MARKER, http_only=True),
            cookie_line(".youtube.com", "SAPISID", SECOND_VALUE, http_only=True),
        ])
        loaded = store.load()
        self.assertEqual(cookie_value(loaded, "SID"), MARKER)
        self.assertIn("SAPISID", cookie_names(loaded))

    def test_comments_blank_lines_and_crlf_are_accepted(self):
        lines = [
            "# a comment",
            "",
            cookie_line(".youtube.com", "SID", MARKER),
            "#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t4102444800\tSAPISID\t" + SECOND_VALUE,
            "",
        ]
        store = self.import_lines(lines, newline="\r\n")
        self.assertEqual(cookie_value(store.load(), "SID"), MARKER)
        self.assertEqual(cookie_value(store.load(), "SAPISID"), SECOND_VALUE)

    def test_each_public_youtube_domain_form_is_accepted(self):
        for domain in (
            "youtube.com", ".youtube.com",
            "www.youtube.com", ".www.youtube.com",
            "m.youtube.com", ".m.youtube.com",
        ):
            with self.subTest(domain=domain):
                self.session_path.unlink(missing_ok=True)
                store = self.import_lines([cookie_line(domain, "SID", MARKER)])
                self.assertEqual(cookie_value(store.load(), "SID"), MARKER)
                self.assertIn(cookie_host(store.load()[0]), YOUTUBE_HOSTS)

    def test_other_sites_and_look_alike_domains_are_ignored(self):
        store = self.import_lines([
            cookie_line(".youtube.com", "SID", MARKER),
            cookie_line(".bilibili.com", "SESSDATA", "bili-fixture-value"),
            cookie_line(".google.com", "NID", "google-fixture-value"),
            cookie_line(".evil-youtube.com", "SID", "evil-fixture-value"),
            cookie_line("youtube.com.evil.test", "SID", "evil-fixture-value"),
            cookie_line(".music.youtube.com", "SID", "evil-fixture-value"),
        ])
        loaded = store.load()
        self.assertEqual(cookie_names(loaded), ["SID"])
        domains = {cookie_host(cookie) for cookie in loaded}
        self.assertTrue(domains <= set(YOUTUBE_HOSTS), domains)
        raw = self.session_path.read_bytes()
        self.assertNotIn(b"evil-fixture-value", raw)

    def test_a_file_without_a_youtube_login_cookie_is_rejected(self):
        for lines in (
            [cookie_line(".bilibili.com", "SESSDATA", "bili-fixture-value")],
            [cookie_line(".google.com", "SID", MARKER)],
            [cookie_line(".youtube.com", "PREF", PREF_VALUE)],
            [cookie_line(".youtube.com", "VISITOR_INFO1_LIVE", "visitor-value")],
        ):
            with self.subTest(lines=lines):
                self.session_path.unlink(missing_ok=True)
                self.assert_rejected(lines)

    def test_an_expired_login_cookie_is_ignored(self):
        self.assert_rejected([
            cookie_line(".youtube.com", "SID", MARKER, expires=PAST),
        ])
        store = self.import_lines([
            cookie_line(".youtube.com", "SID", MARKER, expires=PAST),
            cookie_line(".youtube.com", "SAPISID", SECOND_VALUE),
        ])
        self.assertEqual(cookie_names(store.load()), ["SAPISID"])

    def test_expired_auxiliary_cookies_are_dropped(self):
        store = self.import_lines([
            cookie_line(".youtube.com", "SID", MARKER),
            cookie_line(".youtube.com", "PREF", PREF_VALUE, expires=PAST),
        ])
        self.assertEqual(cookie_names(store.load()), ["SID"])

    def test_separator_or_whitespace_values_are_rejected_and_keep_the_session(self):
        """A value that can change the Cookie header must never be imported."""
        token = "fixture-value-token"
        bad_values = (
            token + ";other=1",
            token + ",other",
            "two words " + token,
            " " + token,
            token + " ",
            token + "\tinside",
            token + "\x7f",
        )
        for index, value in enumerate(bad_values):
            with self.subTest(value=value):
                # A fresh valid session per case: an earlier accepted value
                # must not mask the next assertion.
                store = self.import_lines(youtube_lines())
                before = self.session_path.read_bytes()
                source = write_cookie_file(
                    self.directory / f"bad-value-{index}.txt",
                    [cookie_line(".youtube.com", "SID", value)],
                )
                with self.assertRaises(login_module.SessionError) as caught:
                    store.import_file(source)
                self.assertEqual(self.session_path.read_bytes(), before)
                self.assertEqual(cookie_value(store.load(), "SID"), MARKER)
                error = caught.exception
                texts = [str(error), repr(error), "".join(traceback.format_exception(error))]
                for text in texts:
                    self.assertNotIn(token, text)
                    self.assertNotIn("two words", text)
                    self.assertNotIn(str(source), text)

    def test_every_accepted_login_cookie_name_counts(self):
        for name in LOGIN_NAMES:
            with self.subTest(name=name):
                self.session_path.unlink(missing_ok=True)
                store = self.import_lines([cookie_line(".youtube.com", name, MARKER)])
                self.assertEqual(cookie_value(store.load(), name), MARKER)

    def test_session_cookie_with_zero_expiry_is_accepted(self):
        store = self.import_lines([cookie_line(".youtube.com", "SID", MARKER, expires=0)])
        loaded = store.load()
        self.assertEqual(cookie_value(loaded, "SID"), MARKER)
        self.assertIn(field(loaded[0], "expires"), (None, 0))

    def test_every_retained_cookie_is_forced_secure(self):
        store = self.import_lines([
            cookie_line(".youtube.com", "SID", MARKER, secure=False),
            cookie_line(".youtube.com", "SAPISID", SECOND_VALUE, secure=False),
        ])
        loaded = store.load()
        self.assertTrue(loaded)
        self.assertTrue(
            all(field(cookie, "secure") is True for cookie in loaded),
            [(field(cookie, "name"), field(cookie, "secure")) for cookie in loaded],
        )

    def test_malformed_rows_are_rejected(self):
        six = "youtube.com\tTRUE\t/\tTRUE\t4102444800\tSID"
        eight = cookie_line(".youtube.com", "SID", MARKER) + "\textra"
        cases = {
            "six columns": [six],
            "eight columns": [eight],
            "non-numeric expiry": [
                "youtube.com\tTRUE\t/\tTRUE\tnot-a-number\tSID\t" + MARKER
            ],
            "bad include flag": [
                "youtube.com\tMAYBE\t/\tTRUE\t4102444800\tSID\t" + MARKER
            ],
            "bad secure flag": [
                "youtube.com\tTRUE\t/\tMAYBE\t4102444800\tSID\t" + MARKER
            ],
            "empty name": ["youtube.com\tTRUE\t/\tTRUE\t4102444800\t\t" + MARKER],
            "empty value": ["youtube.com\tTRUE\t/\tTRUE\t4102444800\tSID\t"],
            "relative path": [cookie_line(".youtube.com", "SID", MARKER, path="relative")],
            "empty path": [cookie_line(".youtube.com", "SID", MARKER, path="")],
            "double leading dot": [cookie_line("..youtube.com", "SID", MARKER)],
            "trailing dot": [cookie_line("youtube.com.", "SID", MARKER)],
            "name with separator": [cookie_line(".youtube.com", "SID;evil", MARKER)],
            "control character in value": [
                cookie_line(".youtube.com", "SID", "bad\x01value")
            ],
        }
        for label, lines in cases.items():
            with self.subTest(case=label):
                self.session_path.unlink(missing_ok=True)
                self.assert_rejected(lines)

    def test_binary_garbage_is_rejected(self):
        source = self.directory / "garbage.txt"
        source.write_bytes(b"\x00\xff\xfe\x00fixture\x00")
        store = make_store(self.session_path, ReversibleProtector())
        with self.assertRaises(login_module.SessionError):
            store.import_file(source)
        self.assertEqual(store.load(), ())

    def test_oversized_cookie_value_is_rejected(self):
        self.assert_rejected([cookie_line(".youtube.com", "SID", "v" * 1_000_000)])

    def test_oversized_file_is_rejected(self):
        padding = ["# " + ("x" * 1020) for _ in range(16 * 1024 + 64)]
        source = write_cookie_file(
            self.directory / "huge.txt",
            padding + [cookie_line(".youtube.com", "SID", MARKER)],
        )
        self.assertGreater(source.stat().st_size, 16 * 1024 * 1024)
        store = make_store(self.session_path, ReversibleProtector())
        with self.assertRaises(login_module.SessionError):
            store.import_file(source)
        self.assertEqual(store.load(), ())

    def test_import_errors_are_redacted(self):
        token = "fixture-redaction-token"
        source = self.directory / f"{token}.txt"
        source.write_text(
            HEADER + "youtube.com\tTRUE\t/\tTRUE\tbad\tSID\t" + token + "\n",
            encoding="utf-8",
        )
        store = make_store(self.session_path, ReversibleProtector())
        with self.assertRaises(login_module.SessionError) as caught:
            store.import_file(source)
        error = caught.exception
        texts = [str(error), repr(error), "".join(traceback.format_exception(error))]
        for text in texts:
            self.assertNotIn(token, text)
            self.assertNotIn(str(source), text)
            self.assertNotIn(MARKER, text)


# ---------------------------------------------------------------------------
# attach_session: raw-address gate, domain-scoped injection, no file export
# ---------------------------------------------------------------------------


class AttachSessionTest(unittest.TestCase):
    def setUp(self):
        self.directory = make_scratch("yt-login-attach-")
        self.addCleanup(shutil.rmtree, self.directory, True)
        self.sessions = self.directory / "sessions"
        self.sessions.mkdir()
        self.env = mock.patch.dict(os.environ, {bili_login.SESSION_ENV: str(self.sessions)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.source = write_cookie_file(self.directory / "cookies.txt", youtube_lines())

    def seed(self, *, marker=MARKER):
        login_module.SessionStore().import_file(self.source)
        return marker

    def test_accepted_addresses_receive_the_session(self):
        self.seed()
        for url in (
            "https://youtube.com/watch?v=vid00000001",
            "https://www.youtube.com/watch?v=vid00000001",
            "https://m.youtube.com/watch?v=vid00000001",
            "https://www.youtube.com:443/watch?v=vid00000001",
        ):
            with self.subTest(url=url):
                engine = Engine(YoutubeDLCookieJar())
                self.assertTrue(login_module.attach_session(engine, url))
                self.assertEqual(
                    {cookie.name for cookie in engine.cookiejar}, {"SID", "SAPISID", "PREF"}
                )
                self.assertIn("SID=" + MARKER, cookie_header(engine.cookiejar, url))

    def test_untrusted_addresses_are_refused_before_reading_the_session(self):
        self.seed()  # a wrong read would inject a real session and fail below
        urls = (
            "http://www.youtube.com/watch?v=vid00000001",
            "http://youtube.com/playlist?list=" + PLAYLIST_ID,
            "https://youtu.be/vid00000001",
            "https://music.youtube.com/watch?v=vid00000001",
            "https://evil.youtube.com/watch?v=vid00000001",
            "https://www.youtube.com.evil.test/watch?v=vid00000001",
            "https://evil-youtube.com/watch?v=vid00000001",
            "https://www.youtube.com./watch?v=vid00000001",
            "https://www.youtube.com:8443/watch?v=vid00000001",
            "https://www.youtube.com:0/watch?v=vid00000001",
            "https://www.youtube.com:/watch?v=vid00000001",
            "https://www.youtube.com:abc/watch?v=vid00000001",
            "https://user@www.youtube.com/watch?v=vid00000001",
            "https://www.youtube.com@evil.test/watch?v=vid00000001",
            "https:///watch?v=vid00000001",
            "youtube.com/watch?v=vid00000001",
            "",
            None,
            12345,
        )
        for url in urls:
            with self.subTest(url=url):
                tripwire = ReadTripwire()
                engine = Engine()
                with mock.patch.object(login_module, "SessionStore", lambda *args, **kwargs: tripwire):
                    self.assertFalse(login_module.attach_session(engine, url))
                self.assertEqual(list(engine.cookiejar), [])
                self.assertEqual(tripwire.reads, 0, f"the session was read for {url!r}")

    def test_an_engine_without_a_cookie_jar_is_refused_without_a_read(self):
        tripwire = ReadTripwire()

        class NoJar:
            ...

        with mock.patch.object(login_module, "SessionStore", lambda *args, **kwargs: tripwire):
            self.assertFalse(login_module.attach_session(NoJar(), WATCH_URL))
        self.assertEqual(tripwire.reads, 0)

    def test_missing_or_corrupt_session_stays_anonymous(self):
        engine = Engine()
        self.assertFalse(login_module.attach_session(engine, WATCH_URL))
        self.assertEqual(list(engine.cookiejar), [])

        Path(login_module.SessionStore().path).write_bytes(b"\x00broken")
        engine = Engine()
        self.assertFalse(login_module.attach_session(engine, WATCH_URL))
        self.assertEqual(list(engine.cookiejar), [])

    def test_cookies_are_limited_to_youtube_requests(self):
        self.seed()
        engine = Engine(YoutubeDLCookieJar())
        self.assertTrue(login_module.attach_session(engine, WATCH_URL))
        jar = engine.cookiejar
        for url in (
            "https://www.youtube.com/watch?v=vid00000001",
            "https://youtube.com/",
            "https://m.youtube.com/",
        ):
            self.assertIsNotNone(cookie_header(jar, url), url)
        for url in (
            "https://accounts.google.com/ServiceLogin",
            "https://www.google.com/",
            "https://redirector.googlevideo.com/videoplayback",
            "https://www.bilibili.com/video/BV1xx411c7mD/",
            "https://api.bilibili.com/x",
            "https://third-party.example.test/",
            "http://www.youtube.com/watch?v=vid00000001",
        ):
            self.assertIsNone(cookie_header(jar, url), f"YouTube cookies leaked to {url}")

    def test_host_only_and_subdomain_flags_are_respected(self):
        host_only = write_cookie_file(
            self.directory / "host-only.txt",
            [cookie_line("youtube.com", "SID", MARKER, include_subdomains=False)],
        )
        login_module.SessionStore().import_file(host_only)
        engine = Engine(StrictJar())
        self.assertTrue(login_module.attach_session(engine, "https://youtube.com/watch?v=vid00000001"))
        self.assertIsNotNone(cookie_header(engine.cookiejar, "https://youtube.com/"))
        self.assertIsNone(
            cookie_header(engine.cookiejar, "https://www.youtube.com/"),
            "a host-only cookie must not be sent to a sub-domain",
        )

        login_module.SessionStore().clear()
        with_dot = write_cookie_file(
            self.directory / "with-dot.txt",
            [cookie_line("youtube.com", "SID", MARKER, include_subdomains=True)],
        )
        login_module.SessionStore().import_file(with_dot)
        engine = Engine(StrictJar())
        self.assertTrue(login_module.attach_session(engine, "https://www.youtube.com/watch?v=vid00000001"))
        for url in ("https://youtube.com/", "https://www.youtube.com/"):
            self.assertIsNotNone(cookie_header(engine.cookiejar, url), url)

    def test_cookie_path_is_respected(self):
        source = write_cookie_file(
            self.directory / "path.txt",
            [cookie_line(".youtube.com", "SID", MARKER, path="/watch")],
        )
        login_module.SessionStore().import_file(source)
        engine = Engine(YoutubeDLCookieJar())
        self.assertTrue(login_module.attach_session(engine, WATCH_URL))
        self.assertIsNotNone(cookie_header(engine.cookiejar, WATCH_URL))
        for url in ("https://www.youtube.com/", "https://www.youtube.com/playlist?list=" + PLAYLIST_ID):
            self.assertIsNone(cookie_header(engine.cookiejar, url), url)

    def test_default_ytdlp_jar_never_sends_to_music_or_non_default_ports(self):
        """A .youtube.com cookie must not reach an extra host or port."""
        self.seed()
        engine = Engine(YoutubeDLCookieJar())
        self.assertTrue(login_module.attach_session(engine, WATCH_URL))
        jar = engine.cookiejar
        for host in YOUTUBE_HOSTS:
            for path in ("/", "/watch?v=vid00000001"):
                url = f"https://{host}{path}"
                self.assertIsNotNone(cookie_header(jar, url), url)
        for url in (
            "https://music.youtube.com/",
            "https://music.youtube.com/watch?v=vid00000001",
            "https://www.youtube.com:8443/watch?v=vid00000001",
            "https://youtube.com:8443/",
            "https://m.youtube.com:8443/",
        ):
            self.assertIsNone(
                cookie_header(jar, url),
                f"a .youtube.com cookie reached {url}",
            )

    def test_path_matching_still_works_on_all_three_hosts(self):
        source = write_cookie_file(
            self.directory / "scoped-path.txt",
            [
                cookie_line(".youtube.com", "SID", MARKER, path="/watch"),
                cookie_line(".youtube.com", "PREF", PREF_VALUE, path="/"),
            ],
        )
        login_module.SessionStore().import_file(source)
        engine = Engine(YoutubeDLCookieJar())
        self.assertTrue(login_module.attach_session(engine, WATCH_URL))
        jar = engine.cookiejar
        for host in YOUTUBE_HOSTS:
            watch = f"https://{host}/watch?v=vid00000001"
            root = f"https://{host}/"
            self.assertIn("SID=" + MARKER, cookie_header(jar, watch), watch)
            root_header = cookie_header(jar, root) or ""
            self.assertNotIn("SID=", root_header, root)
            self.assertIn("PREF=" + PREF_VALUE, root_header, root)

    def test_insecure_source_cookies_travel_only_over_https(self):
        source = write_cookie_file(
            self.directory / "insecure.txt",
            [cookie_line(".youtube.com", "SID", MARKER, secure=False)],
        )
        login_module.SessionStore().import_file(source)
        loaded = login_module.SessionStore().load()
        self.assertTrue(field(loaded[0], "secure"))
        engine = Engine(YoutubeDLCookieJar())
        self.assertTrue(login_module.attach_session(engine, WATCH_URL))
        self.assertIsNotNone(cookie_header(engine.cookiejar, WATCH_URL))
        self.assertIsNone(cookie_header(engine.cookiejar, "http://www.youtube.com/watch?v=x"))

    def test_attach_does_not_export_a_cookie_file_or_a_global_header(self):
        self.seed()
        engine = Engine()
        before = {
            path.name: path.read_bytes()
            for path in self.sessions.rglob("*")
            if path.is_file()
        }
        self.assertTrue(login_module.attach_session(engine, WATCH_URL))
        after = {
            path.name: path.read_bytes()
            for path in self.sessions.rglob("*")
            if path.is_file()
        }
        self.assertEqual(before, after, "attach must not write or rewrite session files")
        self.assertEqual(
            [path.name for path in self.sessions.rglob("*") if path.is_file()],
            ["youtube_session.bin"],
            "no plaintext cookie export may be created",
        )
        self.assertEqual(engine.options(), {}, "no cookiefile or header option was set")
        self.assertFalse(hasattr(engine, "cookiefile"))


# ---------------------------------------------------------------------------
# Worker integration: real worker, fixture yt-dlp, no network
# ---------------------------------------------------------------------------

FAKE_UTILS_SOURCE = '''\
class DownloadError(Exception):
    """Synthetic extraction failure."""
'''

FAKE_YTDLP_SOURCE = r'''
import http.cookiejar
import json
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .utils import DownloadError

LOG_PATH = os.environ.get("FAKE_YT_LOG", "")


def _log(payload):
    if LOG_PATH:
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\n")


class FakeEngine:
    def __init__(self, params=None, **kwargs):
        self.params = dict(params or {})
        self.cookiejar = http.cookiejar.CookieJar()

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def _cookies(self):
        return [
            {
                "name": cookie.name,
                "value": cookie.value,
                "domain": cookie.domain,
                "path": cookie.path,
                "secure": bool(cookie.secure),
            }
            for cookie in self.cookiejar
        ]

    def extract_info(self, url, download=True, **kwargs):
        _log({
            "url": url,
            "download": bool(download),
            "cookies": self._cookies(),
            "cookiefile": self.params.get("cookiefile"),
            "cookiesfrombrowser": self.params.get("cookiesfrombrowser"),
            "http_headers": dict(self.params.get("http_headers") or {}),
            "option_keys": sorted(str(key) for key in self.params),
        })
        parts = urlsplit(url)
        if parts.path in ("/playlist", "/playlist/"):
            list_id = (parse_qs(parts.query).get("list") or [""])[0]
            entries = []
            for index, vid in enumerate(("vid00000001", "vid00000002"), 1):
                watch = "https://www.youtube.com/watch?v=" + vid
                entries.append({
                    "_type": "url",
                    "id": vid,
                    "title": "合成第%d集" % index,
                    "url": watch,
                    "webpage_url": watch,
                })
            return {
                "_type": "playlist",
                "id": list_id,
                "title": "合成播放列表",
                "playlist_count": len(entries),
                "entries": entries,
            }
        if "needsverify" in url:
            raise DownloadError("Sign in to confirm you're not a bot")
        if not download:
            return {
                "id": "fixture",
                "title": "合成视频",
                "formats": [
                    {"format_id": "720", "height": 720, "vcodec": "avc1", "ext": "mp4"},
                ],
            }
        stage = Path((self.params.get("paths") or {}).get("home"))
        stage.mkdir(parents=True, exist_ok=True)
        path = stage / "fixture.mp4"
        path.write_bytes((Path.cwd() / "tests" / "fixtures" / "worker-720p.mp4").read_bytes())
        for hook in self.params.get("post_hooks") or []:
            hook(str(path))
        for hook in self.params.get("progress_hooks") or []:
            hook({"status": "finished", "filename": str(path)})
        return {"id": "fixture", "title": "合成视频"}


globals()["You" + "tubeDL"] = FakeEngine
'''


class WorkerFixture:
    """Run the real worker with a fixture yt-dlp and a temporary session."""

    def __init__(self):
        self.root = make_scratch("yt-login-worker-")
        self.package = self.root / "fake"
        package = self.package / "yt_dlp"
        package.mkdir(parents=True)
        (package / "__init__.py").write_text(FAKE_YTDLP_SOURCE, encoding="utf-8")
        (package / "utils.py").write_text(FAKE_UTILS_SOURCE, encoding="utf-8")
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

    def seed(self, marker=MARKER):
        source = self.root / "cookies-source.txt"
        write_cookie_file(source, youtube_lines(marker=marker))
        store = login_module.SessionStore(path=self.sessions / "youtube_session.bin")
        store.import_file(source)

    def run(self, request, *, timeout=90):
        if self.log.exists():
            self.log.unlink()
        self.last_request = request
        env = dict(os.environ)
        env["PYTHONPATH"] = str(self.package) + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
        )
        env["FAKE_YT_LOG"] = str(self.log)
        env[bili_login.SESSION_ENV] = str(self.sessions)
        env["NO_PROXY"] = ",".join(
            item for item in (env.get("NO_PROXY", ""), "127.0.0.1,localhost") if item
        )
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
        assert any(frame.get("kind") == "ready" for frame in frames), (
            frames, self.last_stderr
        )
        outcomes = [frame for frame in frames if frame.get("kind") in {"result", "error"}]
        assert len(outcomes) == 1, (frames, self.last_stderr)
        return outcomes[0]

    def calls(self):
        if not self.log.exists():
            return []
        return [
            json.loads(line)
            for line in self.log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def cookie_names(self, call):
        return {item["name"] for item in call["cookies"]}

    def assert_no_marker_reaches_output(self):
        for text in (self.last_stdout, self.last_stderr):
            assert MARKER not in text, "a cookie value reached the worker protocol"
            assert MARKER2 not in text, "a cookie value reached the worker protocol"

    def assert_no_marker_in_files(self):
        for directory in (self.sessions, self.stage):
            for path in Path(directory).rglob("*"):
                if path.is_file():
                    data = path.read_bytes()
                    assert MARKER.encode() not in data, f"a cookie value is in {path}"
                    assert SECOND_VALUE.encode() not in data, f"a cookie value is in {path}"
        leftovers = [
            path for path in self.sessions.rglob("*")
            if path.is_file() and path.name != "youtube_session.bin"
        ]
        assert leftovers == [], "a plaintext cookie copy was left behind"


class WorkerSessionTest(unittest.TestCase):
    def setUp(self):
        self.fixture = WorkerFixture()
        self.addCleanup(self.fixture.cleanup)
        self.fixture.seed()

    def inspect(self, url):
        return self.fixture.run({"operation": "inspect", "url": url})

    def test_youtube_inspect_uses_the_domain_bound_jar_and_leaks_nothing(self):
        outcome = self.inspect(WATCH_URL)
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        calls = self.fixture.calls()
        self.assertEqual(len(calls), 1, calls)
        self.assertEqual(self.fixture.cookie_names(calls[0]), {"SID", "SAPISID", "PREF"})
        self.assertTrue(all(
            item["domain"].lstrip(".").casefold() in YOUTUBE_HOSTS
            for item in calls[0]["cookies"]
        ))
        self.assertIsNone(calls[0]["cookiefile"], "cookies must stay in memory")
        self.assertIsNone(calls[0]["cookiesfrombrowser"])
        self.assertNotIn("Cookie", calls[0]["http_headers"])
        self.assertNotIn("cookiefile", calls[0]["option_keys"])
        self.assertNotIn("cookiesfrombrowser", calls[0]["option_keys"])
        self.assert_no_marker()
        self.fixture.assert_no_marker_in_files()

    def test_youtube_download_uses_the_same_in_memory_jar(self):
        outcome = self.fixture.run({
            "operation": "download",
            "url": WATCH_URL,
            "height": 720,
            "stage": str(self.fixture.stage),
        })
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        calls = self.fixture.calls()
        self.assertEqual(len(calls), 1, calls)
        self.assertEqual(self.fixture.cookie_names(calls[0]), {"SID", "SAPISID", "PREF"})
        self.assertTrue((self.fixture.stage / "fixture.mp4").is_file())
        self.assert_no_marker()
        self.fixture.assert_no_marker_in_files()

    def test_playlist_uses_the_session_and_stays_metadata_only(self):
        outcome = self.fixture.run({
            "operation": "inspect_youtube_playlist",
            "url": "https://www.youtube.com/playlist?list=" + PLAYLIST_ID,
        })
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        calls = self.fixture.calls()
        self.assertEqual(len(calls), 1, calls)
        self.assertFalse(calls[0]["download"])
        self.assertEqual(self.fixture.cookie_names(calls[0]), {"SID", "SAPISID", "PREF"})
        self.assertEqual(len(outcome.get("entries") or []), 2)
        self.assert_no_marker()
        self.fixture.assert_no_marker_in_files()

    def test_http_playlist_is_canonicalised_but_stays_anonymous(self):
        outcome = self.fixture.run({
            "operation": "inspect_youtube_playlist",
            "url": "http://www.youtube.com/playlist?list=" + PLAYLIST_ID,
        })
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        call = self.fixture.calls()[0]
        self.assertEqual(urlsplit(call["url"]).scheme, "https")
        self.assertEqual(call["cookies"], [], "the raw http input must not receive the session")

    def test_http_youtube_inspect_is_anonymous(self):
        outcome = self.inspect("http://www.youtube.com/watch?v=vid00000001")
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assertEqual(self.fixture.calls()[0]["cookies"], [])

    def test_youtu_be_lookalikes_and_trailing_dot_are_anonymous(self):
        for url in (
            "https://youtu.be/vid00000001",
            "https://music.youtube.com/watch?v=vid00000001",
            "https://www.youtube.com.evil.test/watch?v=vid00000001",
            "https://evil.youtube.com/watch?v=vid00000001",
            "https://www.youtube.com./watch?v=vid00000001",
        ):
            with self.subTest(url=url):
                outcome = self.inspect(url)
                self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
                self.assertEqual(self.fixture.calls()[0]["cookies"], [], url)

    def test_other_platforms_get_no_youtube_cookies(self):
        for url in (BILI_URL, "https://video.example.test/clip"):
            with self.subTest(url=url):
                outcome = self.inspect(url)
                self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
                self.assertEqual(self.fixture.calls()[0]["cookies"], [], url)

    def test_a_userinfo_playlist_input_is_refused_before_extraction(self):
        outcome = self.fixture.run({
            "operation": "inspect_youtube_playlist",
            "url": "https://user@www.youtube.com/playlist?list=" + PLAYLIST_ID,
        })
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertEqual(self.fixture.calls(), [], "the extractor must not run")
        self.assert_no_marker()

    def test_a_verification_request_is_reported_without_claiming_success(self):
        outcome = self.inspect("https://www.youtube.com/watch?v=needsverify")
        self.assertEqual(outcome["kind"], "error", outcome)
        self.assertIn("登录", outcome["text"])
        self.assert_no_marker()

    def test_anonymous_inspect_stays_anonymous(self):
        for path in self.fixture.sessions.rglob("*"):
            if path.is_file():
                path.unlink()
        outcome = self.inspect(WATCH_URL)
        self.assertEqual(outcome["kind"], "result", (outcome, self.fixture.last_stderr))
        self.assertEqual(self.fixture.calls()[0]["cookies"], [])
        self.assert_no_marker()

    def assert_no_marker(self):
        self.fixture.assert_no_marker_reaches_output()
        self.assertNotIn(MARKER, json.dumps(self.fixture.last_request))
        self.assertNotIn(MARKER, " ".join(sys.argv))


# ---------------------------------------------------------------------------
# Qt: the import/clear dialog
# ---------------------------------------------------------------------------


class StubPanEngine(QObject):
    ready = Signal()
    stopped = Signal(str)

    def __init__(self):
        super().__init__()
        self.online = False
        self.closing = False
        self.running = False
        self.data_dir = scratch() / "pan-stub"

    def start(self):
        return None

    def shutdown(self):
        self.closing = True

    def request(self, method, params=None, callback=None):
        if callback is not None:
            callback(None, "fixture engine ignores requests")
        return 0


class StubPan:
    def __init__(self):
        self.engine = StubPanEngine()
        self.operation = ""


class StubParseJob(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None, *, playlist=None):
        super().__init__(parent)
        self.active = False
        self.starts = []
        self.playlist = playlist

    def start(self, operation, url, *, directory=None, height=None):
        self.starts.append((operation, url))
        self.active = True
        QTimer.singleShot(0, self, lambda: self._run(operation, url))

    def start_youtube_playlist(self, url):
        self.start("inspect_youtube_playlist", url)

    def cancel(self):
        self.active = False

    def _run(self, operation, url):
        self.active = False
        if operation == "inspect_youtube_playlist" and self.playlist is not None:
            self.completed.emit({
                "kind": "result",
                "title": "合成播放列表",
                "entries": [
                    {"index": index, "title": title, "url": entry}
                    for index, (title, entry) in enumerate(self.playlist, 1)
                ],
            })
            return
        self.completed.emit({"kind": "error", "text": "合成解析未配置。"})


class StubQueueWorker(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.starts = []

    def start(self, operation, url, *, directory=None, height=None):
        self.starts.append((operation, url, directory, height))
        QTimer.singleShot(0, self, lambda: self._finish(url, directory))

    def cancel(self):
        return None

    def _finish(self, url, directory):
        target = Path(directory) / "fixture-clip.mp4"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"fixture-queued-video")
        self.completed.emit({"kind": "result", "path": str(target)})


def dialog_texts(dialog):
    texts = [dialog.windowTitle()]
    for widget in dialog.findChildren(QLabel):
        texts.append(widget.text())
        texts.append(widget.accessibleName())
        texts.append(widget.toolTip())
    for widget in dialog.findChildren(QPushButton):
        texts.append(widget.text())
        texts.append(widget.accessibleName())
        texts.append(widget.toolTip())
    return [text for text in texts if text]


@contextlib.contextmanager
def chosen_file(path):
    with mock.patch.object(
        QFileDialog, "getOpenFileName", return_value=(str(path), "")
    ), mock.patch.object(
        QFileDialog, "getOpenFileNames", return_value=([str(path)], "")
    ):
        yield


@contextlib.contextmanager
def message_boxes():
    """Capture modal messages instead of letting them block the test."""
    messages = []

    def capture(*args, **kwargs):
        messages.append(" ".join(str(item) for item in args))
        return QMessageBox.StandardButton.Ok

    with mock.patch.object(QMessageBox, "warning", side_effect=capture), \
            mock.patch.object(QMessageBox, "critical", side_effect=capture), \
            mock.patch.object(QMessageBox, "information", side_effect=capture), \
            mock.patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
            ):
        yield messages


class YouTubeLoginDialogTest(unittest.TestCase):
    def setUp(self):
        self.directory = make_scratch("yt-login-ui-")
        self.addCleanup(shutil.rmtree, self.directory, True)
        token = "fixture-path-token"
        self.cookie_file = write_cookie_file(
            self.directory / f"cookies-{token}.txt", youtube_lines()
        )
        self.token = token
        self.bad_file = write_cookie_file(
            self.directory / f"bad-{token}.txt",
            [cookie_line(".youtube.com", "PREF", PREF_VALUE)],
        )
        self.store = make_store(
            self.directory / "youtube_session.bin", ReversibleProtector()
        )
        self.dialogs = []
        self._patchers = [
            mock.patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
            ),
        ]
        for patcher in self._patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self):
        for dialog in self.dialogs:
            dialog.close()
            dialog.deleteLater()
        _APP.processEvents()

    def make_dialog(self):
        dialog = login_page.YouTubeLoginDialog(store=self.store)
        self.dialogs.append(dialog)
        return dialog

    def control(self, dialog, name, kind):
        widget = dialog.findChild(kind, name)
        self.assertIsNotNone(widget, f"missing {name}")
        return widget

    def status(self, dialog):
        return self.control(dialog, "youtubeSessionStatus", QLabel)

    def import_button(self, dialog):
        return self.control(dialog, "youtubeImportButton", QPushButton)

    def clear_button(self, dialog):
        return self.control(dialog, "youtubeClearButton", QPushButton)

    def test_dialog_exposes_the_agreed_controls_in_chinese(self):
        dialog = self.make_dialog()
        import_button = self.import_button(dialog)
        clear_button = self.clear_button(dialog)
        status = self.status(dialog)
        self.assertIn("导入", import_button.text())
        self.assertIn("清除", clear_button.text())
        self.assertIsNotNone(status.text())
        self.assertIn("未导入", status.text())

    def test_opening_with_a_saved_session_reports_imported(self):
        preset = make_store(
            self.directory / "youtube_session.bin", ReversibleProtector()
        )
        preset.import_file(self.cookie_file)
        dialog = self.make_dialog()
        self.assertIn("已导入", self.status(dialog).text())

    def test_import_button_imports_only_the_explicitly_chosen_file(self):
        dialog = self.make_dialog()
        with chosen_file(self.cookie_file):
            self.import_button(dialog).click()
        self.assertIn("已导入", self.status(dialog).text())
        loaded = self.store.load()
        self.assertEqual(cookie_value(loaded, "SID"), MARKER)
        texts = dialog_texts(dialog)
        for text in texts:
            self.assertNotIn(MARKER, text)
            self.assertNotIn(SECOND_VALUE, text)
            self.assertNotIn(self.token, text)
            for name in LOGIN_NAMES:
                self.assertNotIn(name, text)

    def test_cancelling_the_picker_changes_nothing(self):
        dialog = self.make_dialog()
        before_files = {
            path.name: path.read_bytes()
            for path in self.directory.rglob("*")
            if path.is_file() and path.suffix == ".bin"
        }
        before = self.status(dialog).text()
        with mock.patch.object(QFileDialog, "getOpenFileName", return_value=("", "")), \
                mock.patch.object(QFileDialog, "getOpenFileNames", return_value=([], "")):
            self.import_button(dialog).click()
        after_files = {
            path.name: path.read_bytes()
            for path in self.directory.rglob("*")
            if path.is_file() and path.suffix == ".bin"
        }
        self.assertEqual(before_files, after_files)
        self.assertEqual(self.status(dialog).text(), before)
        self.assertEqual(self.store.load(), ())

    def test_failed_import_keeps_the_previous_session_and_reports_safely(self):
        self.store.import_file(self.cookie_file)
        dialog = self.make_dialog()
        self.assertIn("已导入", self.status(dialog).text())
        before = Path(self.store.path).read_bytes()
        with message_boxes() as messages, chosen_file(self.bad_file):
            self.import_button(dialog).click()
        self.assertEqual(Path(self.store.path).read_bytes(), before)
        self.assertEqual(cookie_value(self.store.load(), "SID"), MARKER)
        feedback = " ".join([self.status(dialog).text(), *messages])
        self.assertTrue(
            any(word in feedback for word in ("失败", "无法", "无效", "错误", "格式")),
            feedback,
        )
        for text in [*dialog_texts(dialog), *messages]:
            self.assertNotIn(MARKER, text)
            self.assertNotIn(SECOND_VALUE, text)
            self.assertNotIn(self.token, text)

    def test_clear_button_removes_the_local_session(self):
        self.store.import_file(self.cookie_file)
        dialog = self.make_dialog()
        self.assertIn("已导入", self.status(dialog).text())
        with message_boxes():
            self.clear_button(dialog).click()
        self.assertEqual(self.store.load(), ())
        self.assertIn("未导入", self.status(dialog).text())
        self.assertNotIn("已导入", self.status(dialog).text())

    def test_clear_with_no_session_is_safe(self):
        dialog = self.make_dialog()
        with message_boxes():
            self.clear_button(dialog).click()
        self.assertIn("未导入", self.status(dialog).text())
        self.assertEqual(self.store.load(), ())

    def test_a_corrupt_session_file_can_still_be_cleared(self):
        path = Path(self.store.path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\x00not-a-session")
        dialog = self.make_dialog()
        self.assertIn("未导入", self.status(dialog).text())
        button = self.clear_button(dialog)
        self.assertTrue(button.isEnabled(), "a corrupt local copy must remain removable")
        with message_boxes():
            button.click()
        self.assertFalse(path.exists())
        self.assertIn("未导入", self.status(dialog).text())

    def test_an_expired_session_file_can_still_be_cleared(self):
        source = write_cookie_file(
            self.directory / "expiring.txt",
            [cookie_line(".youtube.com", "SID", MARKER, expires=int(time.time()) + 2)],
        )
        self.store.import_file(source)
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline and self.store.load() != ():
            time.sleep(0.1)
        self.assertEqual(self.store.load(), ())
        path = Path(self.store.path)
        self.assertTrue(path.exists())
        dialog = self.make_dialog()
        self.assertIn("未导入", self.status(dialog).text())
        button = self.clear_button(dialog)
        self.assertTrue(button.isEnabled(), "an expired local copy must remain removable")
        with message_boxes():
            button.click()
        self.assertFalse(path.exists())
        self.assertIn("未导入", self.status(dialog).text())

    def test_the_status_never_claims_a_verified_account(self):
        dialog = self.make_dialog()
        texts = dialog_texts(dialog)
        self.store.import_file(self.cookie_file)
        with chosen_file(self.cookie_file):
            self.import_button(dialog).click()
        texts += dialog_texts(dialog)
        for text in texts:
            for claim in ("已验证", "账号已验证", "登录成功", "已登录 YouTube"):
                self.assertNotIn(claim, text)


# ---------------------------------------------------------------------------
# Qt: LinkPage button and the history/queue/IPC leak scan
# ---------------------------------------------------------------------------


class LinkPageHarness:
    def __init__(self, *, playlist=None):
        self.root = make_scratch("yt-login-page-")
        self.queue = video_queue_module.VideoQueue(
            self.root, worker=StubQueueWorker()
        )
        self.history = history_module.HistoryBridge(self.root / "history.sqlite3")
        self.pan = StubPan()
        self.job = StubParseJob(playlist=playlist)
        self.page = link_page_module.LinkPage(
            self.queue, self.pan, self.history, job=self.job
        )
        downloads = self.root / "downloads"
        downloads.mkdir()
        self.page.directory.setText(str(downloads))
        self.downloads = downloads

    def close(self):
        try:
            self.page.shutdown()
            if self.queue.current is not None:
                self.queue.shutdown()
            self.page.deleteLater()
            self.history.close()
            _APP.processEvents()
        finally:
            try:
                self.queue.lock.unlock()
            except Exception:
                ...
            shutil.rmtree(self.root, ignore_errors=True)


class LinkPageYouTubeLoginTest(unittest.TestCase):
    def setUp(self):
        self.harness = LinkPageHarness()
        self.page = self.harness.page
        self.addCleanup(self.harness.close)

    def find_dialog(self):
        for child in self.page.findChildren(login_page.YouTubeLoginDialog):
            return child
        for value in vars(self.page).values():
            if isinstance(value, login_page.YouTubeLoginDialog):
                return value
        return None

    def test_youtube_login_button_opens_the_dialog(self):
        button = getattr(self.page, "youtubeLoginButton", None)
        self.assertIsInstance(button, QPushButton)
        self.assertIn("YouTube", button.text())
        with mock.patch.object(
            login_page.YouTubeLoginDialog, "exec", return_value=0
        ):
            button.click()
            self.assertTrue(
                wait_until(lambda: self.find_dialog() is not None, timeout=2.0),
                "clicking youtubeLoginButton did not open YouTubeLoginDialog",
            )
        self.assertIsNotNone(self.find_dialog())


class HistoryQueueLeakTest(unittest.TestCase):
    def setUp(self):
        self.harness = LinkPageHarness(playlist=[
            ("第一集", "https://www.youtube.com/watch?v=vid00000001"),
            ("第二集", "https://www.youtube.com/watch?v=vid00000002"),
        ])
        self.page = self.harness.page
        self.addCleanup(self.harness.close)

    def test_playlist_queue_and_history_never_store_a_cookie(self):
        page = self.page
        page.text.setPlainText(
            "https://www.youtube.com/playlist?list=" + PLAYLIST_ID + "&si=tracking"
        )
        page.parse_button.click()
        self.assertTrue(
            wait_until(lambda: not page.parsing and not page.job.active),
            [entry["status"] for entry in page.entries],
        )
        self.assertEqual(len(page.entries), 1)
        entry = page.entries[0]
        self.assertEqual(entry["mode"], "playlist")
        self.assertEqual(len(entry.get("collection") or []), 2)

        entry["checked_indexes"] = {1, 2}
        page.add_collection(entry)
        self.assertTrue(
            wait_until(
                lambda: len(self.harness.queue.tasks) == 2
                and all(
                    task["status"] == "completed"
                    for task in self.harness.queue.tasks.values()
                )
            ),
            [(task.get("name"), task.get("status")) for task in self.harness.queue.tasks.values()],
        )
        self.harness.history.close()
        _APP.processEvents()

        for path in self.harness.root.rglob("*"):
            if not path.is_file():
                continue
            data = path.read_bytes()
            self.assertNotIn(MARKER.encode(), data, path)
            self.assertNotIn(SECOND_VALUE.encode(), data, path)
            self.assertNotIn(b"Cookie: ", data, path)
        tasks = json.loads((self.harness.root / "video-tasks.json").read_text(encoding="utf-8"))
        urls = [task["url"] for task in tasks["tasks"]]
        self.assertEqual(
            sorted(urls),
            ["https://www.youtube.com/watch?v=vid00000001",
             "https://www.youtube.com/watch?v=vid00000002"],
            "only canonical single-video addresses may be queued",
        )


if __name__ == "__main__":
    unittest.main()
