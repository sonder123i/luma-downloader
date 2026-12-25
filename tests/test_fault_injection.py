"""Stage 8. Isolated persistence, killed Qt owner and loopback HTTP replay."""
import ctypes
from contextlib import ExitStack
import errno
import gc
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
FAULT_BASE = BASE / ".tmp" / "fault-tests"
if __name__ == "__main__":
    sys.path.insert(0, str(BASE))

from PySide6.QtCore import QSaveFile, QStandardPaths
from PySide6.QtWidgets import QApplication

from link_downloader import diagnostics, history, subscriptions, video_queue, worker
from link_downloader.download_job import DownloadJob
from tests.public_network_fixture import LoopbackResolver
from link_downloader.next_ui.controller import RealStageController
from link_downloader.settings import APP_FOLDER
from tests import test_extension_bridge as ext, test_library_v1 as library
from tests import test_subscriptions as feeds
from tests.test_queue_regression import FakeDownloadJob


def setUpModule():
    global app
    unittest.enterModuleContext(patch.dict(os.environ, QT_QPA_PLATFORM="offscreen"))
    app = QApplication.instance() or QApplication([])


class ShortWrite(QSaveFile):
    def write(self, data):
        return super().write(data[:len(data)//2])


class Denied(QSaveFile):
    def open(self, mode):
        return False


class Interrupted(QSaveFile):
    def commit(self):
        self.cancelWriting()
        return super().commit()


def fill_on_insert(db, table):
    # Force SQLite itself to signal SQLITE_FULL, without filling the volume.
    db.execute("CREATE TABLE padding (payload BLOB)")
    pages = db.execute("PRAGMA page_count").fetchone()[0]
    db.execute(f"PRAGMA max_page_count={pages}")
    db.execute(f"""CREATE TRIGGER overflow AFTER INSERT ON {table} BEGIN
                   INSERT INTO padding VALUES(zeroblob(1048576)); END""")


def enqueue(queue, number):
    return queue.enqueue(url=feeds.part(number), name=str(number),
                         directory=str(queue.path.parent), height=720)["id"]


class Isolated(unittest.TestCase):
    def setUp(self):
        FAULT_BASE.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(prefix="run-", dir=FAULT_BASE)
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / APP_FOLDER
        self.root.mkdir()
        self.enterContext(patch.object(QStandardPaths, "writableLocation", return_value=str(self.root)))
        self.enterContext(patch.object(tempfile, "tempdir", temp.name))

    def queue(self):
        queue = video_queue.VideoQueue(self.root, worker=FakeDownloadJob())
        queue.schedule = lambda: None
        self.addCleanup(queue.shutdown)
        return queue


class Storage(Isolated):
    def test_output_batch_retry_unblocks_scheduler(self):
        q = self.queue()
        old = enqueue(q, 1)
        q.pause(old)
        original = q.path.read_bytes()
        requests = [dict(name=str(i), directory=str(self.root), url=feeds.part(i), height=720,
                         output=dict(stem=str(i), conflict="rename", required_bytes=None)) for i in (2, 3)]
        with patch.object(video_queue, "QSaveFile", ShortWrite):
            self.assertFalse(q.enqueue_outputs(requests))
        self.assertEqual(q.path.read_bytes(), original)
        self.assertEqual(list(q.tasks), [old])
        tasks = q.enqueue_outputs(requests)
        self.assertEqual(len(tasks), 2)
        with patch.object(q.worker, "start") as start:
            q.start_next()
            start.assert_called_once()
            q.worker.completed.emit(dict(kind="cancelled"))
        self.assertFalse(q.error)

    def test_batch_and_recovery(self):
        q = self.queue()
        ids = [enqueue(q, i) for i in (1, 2)]
        original = q.path.read_bytes()
        for fault in (Denied, ShortWrite, Interrupted):
            with self.subTest(fault=fault), patch.object(video_queue, "QSaveFile", fault):
                self.assertFalse(q.batch_waiting(ids, resume=False))
                self.assertEqual([t["status"] for t in q.tasks.values()], ["queued"] * 2)
                self.assertEqual(q.path.read_bytes(), original)
        q.shutdown()
        with patch.object(video_queue, "QSaveFile", ShortWrite):
            q = self.queue()
            self.assertFalse(q.writable)
            self.assertEqual(q.path.read_bytes(), original)
            q.shutdown()
        q = self.queue()
        self.assertTrue(q.writable)
        records = json.loads(q.path.read_bytes())["tasks"]
        self.assertEqual([(t["id"], t["status"]) for t in records], [(i, "paused") for i in ids])

    def test_history_full(self):
        path = self.root / "history.sqlite3"
        store = history.HistoryStore(path)
        self.addCleanup(store.close)
        hid = store.record_parsed(source="video", reopen_url=feeds.part(1))
        fill_on_insert(store._connection, "histories")
        with self.assertRaises(history.HistoryStorageError) as error:
            store.record_parsed(source="video", reopen_url=feeds.part(2))
        self.assertEqual(error.exception.__cause__.sqlite_errorcode, sqlite3.SQLITE_FULL)
        store.close()
        store = history.HistoryStore(path)
        self.addCleanup(store.close)
        self.assertEqual([r.history_id for r in store.search()], [hid])

    def test_migration_denied_after_copy(self):
        self.db = self.root / "history.sqlite3"
        library.Library.legacy(self, 2)
        db = sqlite3.connect(self.db, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.set_authorizer(lambda op, name, value, *_: sqlite3.SQLITE_DENY
                          if op == sqlite3.SQLITE_PRAGMA and name == "user_version" and value
                          else sqlite3.SQLITE_OK)
        with patch.object(sqlite3, "connect", return_value=db), self.assertRaises(history.HistoryStorageError):
            history.HistoryStore(self.db)
        db = sqlite3.connect(self.db)
        self.addCleanup(db.close)
        self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
        self.assertEqual(db.execute("PRAGMA user_version").fetchone(), (1,))
        self.assertEqual(db.execute("SELECT count(*) FROM task_bindings").fetchone(), (2,))
        store = history.HistoryStore(self.db)
        self.addCleanup(store.close)
        self.assertEqual(store.total(), 2)

    def reservation(self, queued):
        case = feeds.Subscriptions()
        self.addCleanup(case.doCleanups)
        with patch.object(feeds, "ROOT", self.root):
            case.setUp()
        case.subscribe()
        commit = case.queue.enqueue

        def interrupt(**kwargs):
            # Reservation is durable. Prevent the very next subscription commit.
            faults.enter_context(patch.object(subscriptions, "QSaveFile", Interrupted))
            return commit(**kwargs) if queued else None

        with ExitStack() as faults, patch.object(case.queue, "enqueue", interrupt):
            case.replay(1)
        self.assertTrue(case.s.error)
        self.assertTrue(json.loads(case.s.path.read_bytes())["feeds"][0]["reservation"])
        case.close()
        case.open()
        feed = case.s.feeds[feeds.SPACE]
        self.assertEqual(feed.used, int(queued))
        self.assertFalse(feed.reservation)
        if queued:
            self.assertEqual(feed.seen[feeds.part(1)][1], next(iter(case.queue.tasks)))
        case.replay(1)
        self.assertEqual((case.urls(), feed.used), ([feeds.part(1)], 1))

    def test_reservation_before_queue(self):
        self.reservation(False)

    def test_reservation_after_queue(self):
        self.reservation(True)

    def test_extension_full(self):
        ctrl = RealStageController(data_dir=self.root, start_engine=False)
        self.addCleanup(ctrl.shutdown)
        ctrl.enable_extension(ext.ID)
        inbox = ctrl._extension
        self.assertEqual(inbox.receive(ext.ORIGIN, ext.MESSAGE), "pending")
        fill_on_insert(inbox.db, "decisions")
        ctrl.resolveExtensionOffer(ext.KEY, True)
        self.assertEqual(inbox.key, ext.KEY)
        self.assertFalse(inbox.db.execute("SELECT * FROM decisions").fetchall())
        self.assertFalse(ctrl._video_queue.tasks or ctrl._parsed_model.all_entries())
        self.assertEqual(ctrl._history_bridge.store.total(), 0)

    def test_marker_full_and_denied(self):
        def run():
            return diagnostics.run_with_recovery(self.root, "classic", lambda: 0)
        folder = self.root / "diagnostics"
        marker = folder / "classic.running.json"
        diagnostics.run_with_recovery(self.root, "classic", lambda: 3)
        old = marker.read_bytes()
        for method, error in (("fsync", OSError(errno.ENOSPC, "full")), ("replace", PermissionError())):
            with patch.object(os, method, side_effect=error):
                self.assertEqual(run(), 0)
            self.assertEqual(marker.read_bytes(), old)
            self.assertEqual(list(folder.iterdir()), [marker])
        self.assertEqual(run(), 0)
        self.assertFalse(marker.exists())
        self.assertEqual(json.loads((folder/"classic.previous.json").read_bytes())["reason"], "unclean_exit")


def validate_owner(root, token):
    root = root.resolve(strict=True)
    if (root.name != APP_FOLDER or root.parent.parent != FAULT_BASE.resolve()
            or not root.parent.name.startswith("run-") or not token
            or not root.is_dir() or any(root.iterdir())):
        raise ValueError("unexpected owner root")
    marker = root.parent / "owner.token"
    if marker.is_symlink() or marker.read_text(encoding="ascii") != token:
        raise ValueError("unexpected owner token")
    return root


def classic_owner(root):
    root = validate_owner(root, os.environ.pop("LUMA_TEST_OWNER", ""))
    from link_downloader.__main__ import VideoWindow
    from link_downloader.pan_engine import PanEngine
    setUpModule()

    def hold():
        window = VideoWindow()
        q = window.video_queue
        q.schedule = lambda: None
        q.worker = FakeDownloadJob()
        window.history.record_parsed("video", feeds.part(1))
        tid = enqueue(q, 1)
        q.start_next()
        if q.tasks[tid]["status"] != "running":
            raise RuntimeError("owner did not start")
        (root / "starting").write_text(json.dumps([os.getpid(), tid]), encoding="ascii")
        (root / "starting").replace(root / "ready")
        time.sleep(60)
        return 1

    with patch.object(QStandardPaths, "writableLocation", return_value=str(root)), patch.object(PanEngine, "start"):
        return diagnostics.run_with_recovery(root, "classic", hold)


class Ownership(Isolated):
    def test_owner_rejects_wrong_workspace_token_and_reuse(self):
        base = self.root.parent / "allowed"
        folder = base / "run-unique" / APP_FOLDER
        folder.mkdir(parents=True)
        (folder.parent / "owner.token").write_text("fixture", encoding="ascii")
        outside = self.root.parent / "run-other" / APP_FOLDER
        outside.mkdir(parents=True)
        (outside.parent / "owner.token").write_text("fixture", encoding="ascii")
        with patch.object(sys.modules[__name__], "FAULT_BASE", base):
            for path, token in [(folder, ""), (folder, "wrong"), (outside, "fixture")]:
                with self.assertRaises(ValueError):
                    validate_owner(path, token)
            self.assertEqual(validate_owner(folder, "fixture"), folder.resolve())
            (folder / "ready").touch()
            with self.assertRaises(ValueError):
                validate_owner(folder, "fixture")

    def test_kill_and_restart(self):
        ready = self.root / "ready"
        diag = self.root / "diagnostics"
        token = secrets.token_hex(24)
        (self.root.parent / "owner.token").write_text(token, encoding="ascii")
        from scripts.probe_core_suites import child_environment
        env = child_environment(self.root.parent / "profile")
        env["LUMA_TEST_OWNER"] = token
        # Windows venv python.exe may be a launcher with a different PID.
        # Start the interpreter directly with only this project's site-packages.
        import sysconfig
        bootstrap = ("import sys,runpy; sys.path[:0]=sys.argv[1:3]; del sys.argv[1:3]; "
                     "runpy.run_module('tests.test_fault_injection',run_name='__main__')")
        cmd = [sys._base_executable, "-I", "-S", "-B", "-c", bootstrap,
               str(BASE), sysconfig.get_path("purelib"), "--owner", str(self.root)]
        with subprocess.Popen(cmd, cwd=BASE, env=env, stdin=subprocess.DEVNULL) as proc:
            try:
                deadline = time.monotonic() + 20
                while not ready.exists() and proc.poll() is None and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertTrue(ready.exists(), proc.poll())
                pid, tid = json.loads(ready.read_text(encoding="ascii"))
                self.assertEqual(pid, proc.pid)
                self.assertIsNone(proc.poll())
                snapshot = (self.root / "video-tasks.json").read_bytes()

                def probe():
                    c = RealStageController(start_engine=False)
                    try:
                        self.assertFalse(c._video_queue.writable)
                        self.assertEqual(list(c._video_queue.tasks), [tid])
                        c._video_queue.retry(tid)
                        self.assertEqual(c._video_queue.path.read_bytes(), snapshot)
                        self.assertEqual(c._history_bridge.store.total(), 1)
                        self.assertTrue((diag / "workbench.running.json").exists())
                    finally:
                        c.shutdown()
                    return 0

                def contender():
                    self.assertFalse(self.queue().writable)
                    return 0

                self.assertEqual(diagnostics.run_with_recovery(self.root, "classic", contender), 0)
                self.assertFalse((diag / "classic.previous.json").exists())
                self.assertEqual(diagnostics.run_with_recovery(self.root, "workbench", probe), 0)
                self.assertIsNone(proc.poll(), "owner exited before injected crash")
            finally:
                if proc.poll() is None:
                    proc.kill()
                self.assertNotEqual(proc.wait(timeout=5), 0)
        self.assertTrue((self.root / "video-tasks.lock").exists())
        self.assertEqual(diagnostics.run_with_recovery(self.root, "classic", lambda: 0), 0)
        self.assertEqual(json.loads((diag / "classic.previous.json").read_bytes())["reason"], "unclean_exit")
        q = self.queue()
        self.assertTrue(q.writable)
        self.assertEqual([(k, t["status"]) for k, t in q.tasks.items()], [(tid, "paused")])
        q.shutdown()
        self.assertFalse(list(self.root.rglob("*.lock")))

    def test_late_cancel_after_retry(self):
        q = self.queue()
        tid = enqueue(q, 1)
        for _ in range(20):
            q.start_next()
            _, progress, done = q.active[tid]
            q.cancel(tid)
            progress("late", 99)
            self.assertEqual(q.tasks[tid]["status"], "cancelling")
            done(dict(kind="cancelled"))
            self.assertFalse(q.active)
            q.retry(tid)
            q.start_next()
            progress("late", 99)
            done(dict(kind="result", path=str(self.root/"late.mp4")))
            self.assertEqual((list(q.active), q.tasks[tid]["status"], q.tasks[tid]["percent"]),
                             ([tid], "running", None))
            q.cancel(tid)
            q.worker.completed.emit(dict(kind="cancelled"))
            q.retry(tid)
        q.cancel(tid)
        self.assertFalse(q.active)
        self.assertEqual([t["status"] for t in json.loads(q.path.read_bytes())["tasks"]], ["cancelled"])


DATA = bytes(range(256)) * 6144
UPDATED = DATA[::-1]
TASK = "a" * 32


class Replay(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        s = self.server
        raw = self.headers.get("Range")
        s.calls.append((self.path, raw, self.headers.get("If-Range")))
        mode = s.mode
        if self.path.startswith("/old") or (mode == 416 and raw):
            self.send_response(mode)
            if mode == 503:
                self.send_header("Retry-After", "60")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        data = UPDATED if mode in (416, "ignore", "etag") else DATA
        start = int(raw[6:-1]) if raw and mode != "ignore" else 0
        self.send_response(206 if start else 200)
        self.send_header("ETag", '"v2"' if mode == "etag" else '"v1"')
        self.send_header("Content-Length", str(len(data) - start))
        if start:
            self.send_header("Content-Range", f"bytes {start}-{len(data)-1}/{len(data)}")
        self.end_headers()
        try:
            self.wfile.write(data[start:1200000 if mode == "cut" else None])
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass  # Ignored ranges and changed validators are closed before the body.


def handles():
    if sys.platform == "win32":
        count = ctypes.c_ulong()
        if not ctypes.windll.kernel32.GetProcessHandleCount(ctypes.c_void_p(-1), ctypes.byref(count)):
            raise ctypes.WinError()
        return count.value
    if Path("/proc/self/fd").exists():
        return len(list(Path("/proc/self/fd")))


class Transfers(Isolated):
    def transfer(self, mode):
        self.server.mode, self.server.calls = mode, []
        path = "/old?expires=1500000000" if mode in (410, 403, 429, 503) else "/video"
        info = dict(url=self.base + path, id="test", format_id="video", extractor_key="Fixture",
                    ext="mp4", vcodec="avc1", protocol="http")
        fresh = dict(info, url=self.base.replace("http:", "https:") + "/new", protocol="https")
        params = dict(quiet=True, no_warnings=True, noprogress=True, proxy="", cachedir=False,
                      buffersize=262144, noresizebuffer=True, socket_timeout=4,
                      retries=0 if mode == "cut" else 2)
        with worker.SingleVideoDL(params, auto_init=False) as engine, patch.object(worker, "send"):
            engine.dash_task = TASK, self.stage
            engine.refresh_page = self.base + "/page"
            with patch.object(engine, "extract_info", return_value=fresh) as refresh:
                if mode in (429, 503):
                    with self.assertRaisesRegex(worker.UserError, "请求频率"):
                        engine.dl(str(self.dest), info)
                elif mode == "cut":
                    with self.assertRaisesRegex(worker.DownloadError, "bytes"), patch.object(engine, "to_stderr"):
                        engine.dl(str(self.dest), info)
                else:
                    ok, _ = engine.dl(str(self.dest), info)
                    self.assertTrue(ok)
                if mode in (410, 403):
                    refresh.assert_called_once_with(engine.refresh_page, download=False)
                else:
                    refresh.assert_not_called()
        return self.server.calls

    def verify(self, data):
        self.assertEqual(hashlib.sha256(self.dest.read_bytes()).digest(), hashlib.sha256(data).digest())
        video_queue.VideoQueue.clear_checkpoint(dict(saveDir=str(self.root), id=TASK))
        self.assertEqual(list(self.stage.iterdir()), [self.dest])
        self.dest.unlink()
        self.assertEqual(list(self.root.iterdir()), [self.stage])

    def cycle(self):
        for mode in ("resume", 416, "ignore", "etag"):
            self.assertEqual(self.transfer("cut"), [("/video", None, None)])
            self.assertTrue(self.dest.with_suffix(".mp4.part").is_file())
            job = DownloadJob()
            job.stage = self.stage
            job.finish(dict(kind="error", text="cut"), retries=0)
            self.assertFalse(self.stage.exists())
            self.stage.mkdir()
            self.assertTrue(worker.dash_resume.available(self.root, TASK))
            calls = self.transfer(mode)
            self.assertRegex(calls[0][1], r"^bytes=[1-9]\d*-$")
            self.assertEqual(calls[0][2], '"v1"')
            self.assertEqual(calls[1:], [] if mode == "resume" else [("/video", None, None)])
            self.verify(DATA if mode == "resume" else UPDATED)
        for code in (410, 403, 429, 503):
            calls = self.transfer(code)
            self.assertEqual(calls[0], ("/old?expires=1500000000", None, None))
            if code in (410, 403):
                self.assertEqual(calls[1:], [("/new", None, None)])
                self.verify(DATA)
            else:
                self.assertEqual(len(calls), 1)
                self.assertFalse(list(self.stage.iterdir()))
                self.assertEqual(list(self.root.iterdir()), [self.stage])

    def test_replay(self):
        self.stage = self.root / "stage"
        self.stage.mkdir()
        self.dest = self.stage / "sample.mp4"
        self.server = HTTPServer(("127.0.0.1", 0), Replay)
        self.addCleanup(self.server.server_close)
        self.resolver = LoopbackResolver().map("fixture.public.test", self.server.server_port)
        self.addCleanup(self.resolver.restore)
        errors = []
        self.server.handle_error = lambda *_: errors.append(sys.exception())
        thread = threading.Thread(target=self.server.serve_forever, args=(.01,))
        thread.start()
        self.addCleanup(lambda: self.assertFalse(thread.is_alive()))
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://fixture.public.test:{self.server.server_port}"
        opener = worker.YoutubeDL.urlopen

        def local_only(engine, request):
            # Keep production HTTPS replacement validation, adapt only the wire transport.
            if request.url == self.base.replace("http:", "https:") + "/new":
                request.url = self.base + "/new"
            self.assertTrue(request.url.startswith(self.base + "/"))
            return opener(engine, request)

        samples = []
        with patch.object(worker.YoutubeDL, "urlopen", local_only):
            for i in range(1, 21):
                self.cycle()
                self.assertFalse(errors)
                if i in (1, 5, 10, 15, 20):
                    gc.collect()
                    samples.append((i, handles(), len(gc.garbage), len(gc.get_objects())))
        print("round/handles/garbage/tracked", samples)
        self.assertEqual(samples[0][2], samples[-1][2])
        if samples[0][1] is not None:
            self.assertLessEqual(samples[-1][1], samples[0][1] + 5)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--owner":
        sys.exit(classic_owner(Path(sys.argv[2])))
    unittest.main()
