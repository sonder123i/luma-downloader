"""Offline BT inputs, Qt protocol integration and scheduler controls."""
import base64
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
from link_downloader import torrent_input
from link_downloader.pan_page import PanPage
from link_downloader.video_queue import VideoQueue
from link_downloader.download_queue import DownloadQueue
from link_downloader.scheduler import ScheduleDialog


def encode(value):
    if isinstance(value, int):
        return b"i%d" % value + b"e"
    if isinstance(value, bytes):
        return b"%d:" % len(value) + value
    if isinstance(value, list):
        return b"l" + b"".join(map(encode, value)) + b"e"
    return b"d" + b"".join(encode(k)+encode(v) for k,v in sorted(value.items())) + b"e"


def fixture():
    data = b"a" * 12000 + b"b" * 8000
    return {b"name": b"articles", b"piece length": 16384,
            b"pieces": hashlib.sha1(data[:16384]).digest() + hashlib.sha1(data[16384:]).digest(),
            b"files": [{b"length": 12000, b"path": [b"a.txt"]},
                       {b"length": 8000, b"path": [b"b.txt"]}]}


class Engine(QObject):
    ready = Signal()
    stopped = Signal(str)
    event = Signal(str, object)

    def __init__(self):
        super().__init__()
        self.online, self.closing = True, False
        self.calls = []
        self.wait = False
        self.settings = dict(maxConcurrent=3, speedLimitKB=0, maxAutoRetries=2,
                             connsPerTask=5, theme="dark")
        self.files = [dict(id="f:0", name="a.txt", size=12000), dict(id="f:1", name="b.txt", size=8000)]

    def cancel(self, request):
        self.cancelled = request

    def request(self, method, params=None, callback=None):
        self.calls.append((method, params))
        if not callback:
            return 0
        result = {}
        if method == "detect":
            kind, url, identity = torrent_input.candidate(params["text"])
            result = {"shares": [dict(provider="torrent", extra={"kind": kind}, url=url,
                                      id=identity if kind == "magnet" else "file-id")]}
        if method == "openShare":
            if self.wait:
                self.pending = callback
                return 88
            result = dict(title="articles", sessionId="s1", entries=self.files)
        if method == "addShareTasks":
            result = dict(added=[dict(id="t", status="queued", provider="torrent", name="b.txt")])
        if method == "getSettings":
            result = self.settings
        if method == "saveSettings":
            self.settings = params["settings"]
        callback(result, "")
        return len(self.calls)


class Job(QObject):
    progress = Signal(str, object)
    completed = Signal(dict)

    def start(self, *args, **kwargs):
        pass

    def cancel(self):
        self.completed.emit(dict(kind="cancelled"))


class TorrentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "测试 文件.torrent"
        self.file.write_bytes(encode({b"info": fixture()}))
        self.digest = hashlib.sha1(encode(fixture())).hexdigest()
        self.magnet = "magnet:?xt=urn:btih:" + self.digest
        self.engine = Engine()
        self.page = PanPage(str(self.root), engine=self.engine)
        self.addCleanup(self.page.deleteLater)

    def test_local_selection_and_no_login(self):
        with patch("link_downloader.pan_page.QFileDialog.getOpenFileName",
                   return_value=(str(self.file), "")):
            self.page.torrent_button.click()
        self.page.parse_button.click()
        self.assertEqual(self.page.files.topLevelItemCount(), 2)
        self.page.files.setCurrentItem(self.page.files.topLevelItem(1))
        self.page.download_button.click()
        self.assertEqual([k for k, _ in self.engine.calls], ["detect", "openShare", "addShareTasks"])
        self.assertEqual(self.engine.calls[-1][1]["entries"], self.engine.files[1:])
        self.assertEqual(self.page.reopen_url(), "")

    def test_magnet_and_base32(self):
        raw = base64.b32encode(bytes.fromhex(self.digest)).decode()
        self.assertEqual(torrent_input.candidate("magnet:?xt=urn:btih:"+raw)[2], self.digest)
        self.page.link.setText(self.magnet)
        self.page.password.setText("not-for-bt")
        self.page.parse_button.click()
        self.assertEqual(self.page.provider, "torrent")
        self.assertEqual(self.engine.calls[-1][1]["pwd"], "")
        self.assertNotIn("torrent", self.page.login_buttons)

    def test_abort_and_ignore_late_result(self):
        self.engine.wait = True
        self.page.link.setText(self.magnet)
        self.page.parse_button.click()
        self.page.torrent_button.click()
        self.assertEqual(self.engine.cancelled, 88)
        self.engine.pending(dict(sessionId="stale", entries=self.engine.files), "")
        self.assertFalse(self.page.session)
        self.assertFalse(self.page.operation)

    def test_invalid_and_mismatched_magnet(self):
        for value in ("magnet:?xt=urn:btih:0", self.magnet+" "+self.magnet,
                      self.magnet+"&xt=urn:btih:"+self.digest, "magnet:?xt=urn:btmh:1234"):
            with self.assertRaises(ValueError):
                torrent_input.candidate(value)
        result = dict(shares=[dict(provider="torrent", url=self.magnet, id="x", extra={"kind":"magnet"})])
        self.assertIsNone(torrent_input.matched(torrent_input.candidate(self.magnet), result))

    def test_unsafe_files(self):
        for path in (b"..", b"../a", b"D:bad", b"NUL.txt", b"a.txt", b"link\\b", b"z."):
            info = fixture()
            info[b"files"][1][b"path"] = [path]
            self.file.write_bytes(encode({b"info": info}))
            with self.assertRaises(ValueError):
                torrent_input.inspect_file(self.file)
        for body in (b"bad", b"l"*80, b"d4:infodee", self.file.read_bytes()[:-1]):
            self.file.write_bytes(body)
            with self.assertRaises(ValueError):
                torrent_input.inspect_file(self.file)

    def test_piece_spanning_two_files_and_short_tail(self):
        (self.root / "a.txt").write_bytes(b"a" * 12000)
        second = self.root / "b.txt"
        second.write_bytes(b"b" * 8000)
        self.assertEqual(torrent_input.verify_local(self.file, self.root), 2)
        second.write_bytes(b"x" + b"b" * 7999)
        with self.assertRaisesRegex(ValueError, "第 1 块"):
            torrent_input.verify_local(self.file, self.root)
        second.write_bytes(b"b" * 7999 + b"x")
        with self.assertRaisesRegex(ValueError, "第 2 块"):
            torrent_input.verify_local(self.file, self.root)

    def test_changed_file_before_open(self):
        expected = torrent_input.candidate(str(self.file))
        info = fixture()
        info[b"name"] = b"different"
        self.file.write_bytes(encode({b"info": info}))
        result = dict(shares=[dict(provider="torrent", url=str(self.file), extra={"kind":"file"})])
        self.assertIsNone(torrent_input.matched(expected, result))

    def test_offline_engine_probe_uses_known_piece_and_cached_hash(self):
        from scripts.check import check_torrent
        cache = self.root / "pan" / "torrent"
        cache.mkdir(parents=True)
        def request(number, method, **params):
            if method == "detect":
                kind, url, key = torrent_input.candidate(params["text"])
                if kind == "file":
                    raw = Path(url).read_bytes()
                    info = torrent_input._decode(raw)[b"info"]
                    self.assertEqual(info[b"pieces"], hashlib.sha1(b"link-test").digest())
                    digest = hashlib.sha1(encode(info)).hexdigest()
                    (cache / (digest + ".torrent")).write_bytes(raw)
                else:
                    self.assertTrue((cache / (key + ".torrent")).is_file())
                return {"shares":[dict(provider="torrent", url=url)]}
            if method == "openShare":
                return {"entries":[dict(name="test.bin", size=9)], "sessionId":"s"}
            self.assertEqual(method, "closeShare")
        with patch("builtins.print"):
            check_torrent(self.root, request)

    def queue(self):
        q = VideoQueue(self.root, worker=Job(), web_worker=Job())
        self.addCleanup(q.shutdown)
        panel = DownloadQueue(q, self.engine)
        self.addCleanup(panel.deleteLater)
        return q, panel

    def test_scheduler_preserves_unrelated_changes(self):
        q, panel = self.queue()
        dlg = ScheduleDialog(panel)
        dlg.local.setValue(1)
        dlg.native.setValue(4)
        self.engine.settings["theme"] = "light"
        dlg.apply()
        self.assertEqual(self.engine.settings["maxConcurrent"], 4)
        self.assertEqual(self.engine.settings["theme"], "light")
        self.assertEqual(q.max_active, 1)
        self.assertEqual(self.engine.settings["connsPerTask"], 5)

    def enqueue(self, q, op="download"):
        return q.enqueue(url="https://example.test/a.mp4", name="a", directory=str(self.root),
                         operation=op, height=None)["id"]

    def test_serial_across_lanes(self):
        q, panel = self.queue()
        q.max_active = 1
        first = self.enqueue(q, "download_web_media")
        second = self.enqueue(q)
        q.start_next()
        self.assertEqual(list(q.active), [first])
        q.web_worker.completed.emit({"kind":"cancelled"})
        q.start_next()
        self.assertEqual(list(q.active), [second])

    def test_batch_only_resumes_its_own_tasks(self):
        q, panel = self.queue()
        manual = self.enqueue(q, "download_web_media")
        q.pause(manual)
        queued = self.enqueue(q)
        running = self.enqueue(q, "download_web_media")
        other = self.enqueue(q)
        q.start_next()
        for i, state in enumerate(("paused", "running", "queued")):
            panel.update_task(dict(provider="torrent", id=str(i), name="t", status=state))
        panel.toggle_batch()
        self.assertEqual(self.engine.calls[-1], ("pauseMany", {"ids":["1","2"]}))
        self.assertEqual(q.tasks[queued]["status"], "running")
        self.assertEqual(q.tasks[running]["status"], "paused")
        self.assertEqual(q.tasks[other]["status"], "paused")
        panel.toggle_batch()
        self.assertEqual(self.engine.calls[-1], ("resumeMany", {"ids":["1","2"]}))
        self.assertEqual(q.tasks[manual]["status"], "paused")
        self.assertEqual(q.tasks[other]["status"], "queued")
        self.assertEqual(q.tasks[running]["status"], "queued")

    def test_atomic_batch_save_failure(self):
        q, panel = self.queue()
        ids = {self.enqueue(q), self.enqueue(q)}
        with patch.object(q, "save", side_effect=OSError("read-only")):
            self.assertFalse(q.batch_waiting(ids, resume=False))
        self.assertEqual({t["status"] for t in q.tasks.values()}, {"queued"})
