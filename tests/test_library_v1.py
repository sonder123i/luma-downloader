"""Stage 3 offline SQLite upgrade, version, filesystem and production QML checks."""
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from link_downloader import history, library, product_check
from link_downloader.history_bridge import HistoryBridge
from link_downloader.next_ui.app import create_production_engine

BV = "https://www.bilibili.com/video/BV1EHmZzcEP6"
P2 = BV + "/?p=2"
ROOT = Path(__file__).resolve().parents[1] / ".tmp" / "stage3-library-20261220"


class Library(unittest.TestCase):
    def setUp(self):
        ROOT.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "history.sqlite3"

    def open(self):
        store = history.HistoryStore(self.db)
        self.addCleanup(store.close)
        return store

    def legacy(self, count):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        db = sqlite3.connect(self.db)
        with db:
            for sql in history._SCHEMA:
                db.execute(sql)
            db.execute("PRAGMA user_version=1")
            for i in range(count):
                stamp = history._stamp(start + timedelta(minutes=i))
                page = BV + "/?p=" + str(i + 1)
                db.execute("INSERT INTO histories VALUES(?,?,?,?,?,?,?)",
                           (str(i), "video", page, history._reopen_key(page, "video"), f"节目 {i:05}", stamp, stamp))
                db.execute("INSERT INTO task_bindings VALUES(?,?,?,?)", ("video", f"t{i}", str(i), stamp))
                db.execute("INSERT INTO completed_files VALUES(?,?,?,?,?,?)",
                           ("video", f"t{i}", str(i), str(self.root/f"{i}.mp4"), stamp, stamp))
        db.close()

    def test_10000(self):
        self.legacy(10000)
        start = time.perf_counter()
        store = self.open()
        migrated = time.perf_counter()
        store.close()
        store = self.open()
        reopened = time.perf_counter()
        pages = [store.page(limit=50, offset=n) for n in (0, 5000, 9950)]
        paged = time.perf_counter()
        count, hits = store.page("节目 08765", site="bilibili", kind="video")
        searched = time.perf_counter()
        self.assertEqual(store.page(status="missing", offset=9900)[0], 10000)
        checked = time.perf_counter()
        print(f"Library 10000 migrate={migrated-start:.4f}s reopen={reopened-migrated:.4f}s "
              f"3pages={paged-reopened:.4f}s search={searched-paged:.4f}s state={checked-searched:.4f}s")
        self.assertLess(searched-start, 30)
        self.assertLess(searched-reopened, 3)
        self.assertEqual((count, hits[0].part, hits[0].files[0].task_id), (1, 8766, "t8765"))
        for (total, records), first in zip(pages, (9999, 4999, 49)):
            self.assertEqual((total, len(records)), (10000, 50))
            for n in (0, 24, 49):
                item = records[n]
                self.assertEqual(item.history_id, str(first-n))
                self.assertEqual(item.canonical_id, "BV1EHmZzcEP6")
                self.assertEqual(item.files[0].path.name, f"{first-n}.mp4")
                self.assertEqual(item.files[0].spec["part"], first-n+1)
                self.assertNotIn("height", item.files[0].spec)
        self.assertEqual(store.page(since=datetime(2026, 1, 2, tzinfo=timezone.utc))[0], 8560)
        self.assertEqual(store.page("8765.mp4", status="missing")[0], 1)

    def test_newer_writer_between_version_check_and_lock(self):
        self.legacy(2)
        migrate = history.HistoryStore._create_schema

        def competing_upgrade(connection):
            other = sqlite3.connect(self.db)
            try:
                other.execute("PRAGMA user_version=99")
            finally:
                other.close()
            migrate(connection)

        with patch.object(history.HistoryStore, "_create_schema", staticmethod(competing_upgrade)):
            with self.assertRaises(history.HistoryStorageError):
                self.open()
        db = sqlite3.connect(self.db)
        self.addCleanup(db.close)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 99)
        self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='library_versions'").fetchone())

    def test_process_exit_during_migration(self):
        self.legacy(4)
        def snapshot():
            db = sqlite3.connect(self.db)
            try:
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
                return list(db.iterdump())
            finally:
                db.close()
        before = snapshot()
        child = """
import os, sys
from pathlib import Path
from link_downloader import library, history
original = library.add_version
def cut(db, *args):
    original(db, *args)
    if db.execute("SELECT count(*) FROM library_versions").fetchone()[0] == 2:
        os._exit(71)
library.add_version = cut
history.HistoryStore(Path(sys.argv[1]))
"""
        result = subprocess.run([sys.executable, "-B", "-c", child, str(self.db)],
                                cwd=Path(__file__).resolve().parents[1], timeout=15)
        self.assertEqual(result.returncode, 71)
        self.assertEqual(snapshot(), before)
        for _ in range(2):
            store = self.open()
            self.assertEqual({e.history_id: len(e.files) for e in store.search()},
                             {str(i): 1 for i in range(4)})
            store.close()
            db = sqlite3.connect(self.db)
            try:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], history.SCHEMA_VERSION)
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(db.execute("SELECT history_id,task_id FROM library_versions ORDER BY history_id").fetchall(),
                                 [(str(i), f"t{i}") for i in range(4)])
            finally:
                db.close()

    def test_rollback_after_partial_migration(self):
        self.legacy(4)
        original = library.add_version
        def fail(*args):
            original(*args)
            if args[2] == "t1":
                raise sqlite3.OperationalError("write failed")
        with patch.object(library, "add_version", side_effect=fail):
            with self.assertRaises(history.HistoryStorageError):
                self.open()
        db = sqlite3.connect(self.db)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
        self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(db.execute("SELECT count(*) FROM completed_files").fetchone()[0], 4)
        self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='library_versions'").fetchone())
        db.close()
        self.assertEqual(self.open().page()[0], 4)

    def test_parts_attachments_clip_quality_and_completion_race(self):
        bridge = HistoryBridge(self.db)
        self.addCleanup(bridge.close)
        parent = bridge.record_parsed("video", "https://www.youtube.com/playlist?list=PL0123456789abcdefghijklmnop", "同名")
        path = self.root / "media.mp4"
        path.write_bytes(b"media")
        def complete(task_id, **kw):
            return bridge.observe(dict(id=task_id, provider="video", status="completed", filePath=str(path), **kw))
        self.assertEqual(bridge.search()[0].site, "youtube")
        for i, (page, height) in enumerate(((BV, 720), (P2, 720), (P2, 1080))):
            tid = f"v{i}"
            self.assertEqual(complete(tid, url=page, verified=True, policy="compact",
                                      media=dict(height=height, codec="av1")), "unbound")
            bridge.bind(parent, tid)
        for lang in ("zh", "en"):
            complete(lang, url=P2, operation="download_subtitle", parent_id="v2",
                     subtitle_track=dict(language=lang, kind="manual"))
        for start in (1000, 2000):
            bridge.bind(parent, str(start))
            complete(str(start), url=P2, operation="download_clip", clip_range=dict(start_ms=start, end_ms=5000))
        bridge.close()
        store = self.open()
        total, (entry,) = store.page(canonical_id="BV1EHmZzcEP6", part=2, kind="subtitle")
        self.assertEqual((total, entry.history_id, len(entry.files)), (1, parent, 7))
        specs = {f.task_id: f.spec for f in entry.files}
        self.assertEqual([(specs[t]["part"], specs[t]["height"]) for t in ("v0", "v1", "v2")],
                         [(1, 720), (2, 720), (2, 1080)])
        self.assertEqual((specs["v2"]["codec"], specs["v2"]["policy"]), ("av1", "compact"))
        self.assertEqual(specs["en"]["parentId"], "v2")
        self.assertNotEqual(specs["en"]["track"], specs["zh"]["track"])
        self.assertNotEqual(specs["1000"]["clip"], specs["2000"]["clip"])
        self.assertEqual(store.page(part=1, kind="subtitle")[0], 0)

    def test_move_relink_replace_delete_and_remove(self):
        store = self.open()
        hid = store.record_parsed(source="video", reopen_url=P2)
        path = self.root / "demo.mp4"
        path.write_bytes(b"sample")
        store.bind_task(history_id=hid, task_id="one")
        store.record_completed(source="video", task_id="one", file_path=path)
        entry, = store.page(status="present")[1]
        moved = path.rename(self.root / "moved.mp4")
        self.assertEqual(store.page(status="moved")[0], 1)
        bad = self.root / "wrong.mp4"
        bad.write_bytes(b"wrong")
        self.assertFalse(store.relocate(entry, entry.files[0], bad))
        self.assertTrue(store.relocate(entry, entry.files[0], moved))
        self.assertFalse(store.relocate(entry, entry.files[0], moved))
        moved.write_bytes(b"new content")
        self.assertEqual(store.page(status="replaced")[0], 1)
        moved.unlink()
        self.assertEqual(store.page(status="missing")[0], 1)
        moved.write_bytes(b"keep")
        self.assertTrue(store.remove(hid))
        self.assertEqual(moved.read_bytes(), b"keep")
        self.assertEqual(store.record_completed(source="video", task_id="one", file_path=moved), "unbound")
        self.assertEqual(store.total(), 0)

    def test_private_metadata_never_enters_db(self):
        bridge = HistoryBridge(self.db)
        self.addCleanup(bridge.close)
        path = self.root/"product.mp4"
        path.write_bytes(b"media")
        for i, url in enumerate(("https://cdn.example.org/secret.mp4", BV + "?%73ign=notpublic",
                                 BV + "#token=notpublic", BV + "?xsec_token=notpublic", P2)):
            hid = bridge.record_parsed("video", url, "Authorization: notpublic")
            bridge.bind(hid, str(i))
            bridge.observe(dict(id=str(i), provider="video", status="completed", url=url,
                                filePath=str(path), headers={"Cookie":"notpublic"}, frame="previewblob",
                                media=dict(height=720, codec="h264", url="secret.mp4"), policy="notpublic"))
        bridge.close()
        raw = self.db.read_bytes()
        for word in (b"notpublic", b"secret.mp4", b"previewblob", b"Authorization", b"Cookie", b"xsec_token"):
            self.assertNotIn(word, raw)
        self.assertEqual(self.open().total(), 5)

    def test_same_size_replacement_and_stale_queue_stamp(self):
        bridge = HistoryBridge(self.db)
        self.addCleanup(bridge.close)
        path = self.root/"actual.mp4"
        path.write_bytes(b"first")
        stamp = product_check.fingerprint(path)
        hid = bridge.record_parsed("video", BV)
        bridge.bind(hid, "existing")
        task = dict(provider="video", status="completed", filePath=str(path), url=BV,
                    fileStamp=stamp, media={"height": 720, "codec": "h264"}, verified=True)
        bridge.observe(dict(task, id="existing"))
        path.write_bytes(b"other")
        os.utime(path, ns=(stamp[1], stamp[1] + 10**9))
        bridge.bind(hid, "backfill")
        bridge.observe(dict(task, id="backfill"))
        self.assertEqual([f.state() for f in bridge.search()[0].files], ["replaced", "replaced"])
        self.assertIsNone(bridge.store.verified_video(BV, height=720, codec="h264"))

    def test_reuse_checks_measured_output_and_stamp(self):
        path = self.root / "output.mp4"
        path.write_bytes(b"valid")
        task = dict(url=P2, saveDir=str(self.root), height=720, video_codec="h264")
        old = dict(task, status="completed", verified=True, filePath=str(path),
                   fileStamp=product_check.fingerprint(path), media=dict(height=720, codec="h264"))
        self.assertIs(product_check.previous(task, [old]), old)
        for media in (dict(height=1080, codec="h264"), dict(height=720, codec="av1"), None):
            self.assertIsNone(product_check.previous(task, [dict(old, media=media)]))
        self.assertIsNone(product_check.previous(dict(task, height=None), [dict(old, height=None)]))
        path.write_bytes(b"changed file")
        self.assertIsNone(product_check.previous(task, [old]))

    def test_exact_lookup_survives_restart_and_refuses_replacement(self):
        bridge = HistoryBridge(self.db)
        self.addCleanup(bridge.close)
        path = self.root/"verified.mp4"
        path.write_bytes(b"measured")
        hid = bridge.record_parsed("video", P2)
        bridge.bind(hid, "video")
        bridge.observe(dict(id="video", provider="video", status="completed", url=P2, filePath=str(path),
                            media=dict(height=720, codec="h264"), verified=True, policy="quality",
                            fileStamp=product_check.fingerprint(path)))
        bridge.close()
        store = self.open()
        args = dict(height=720, codec="h264", policy="quality")
        self.assertEqual(store.verified_video(P2, **args).task_id, "video")
        self.assertIsNone(store.verified_video(BV, **args))
        for change in (dict(height=None), dict(height=1080), dict(codec="av1"), dict(policy="compact"),
                       dict(extension=".mkv")):
            self.assertIsNone(store.verified_video(P2, **dict(args, **change)))
        subdir = self.root/"moved"
        subdir.mkdir()
        moved = path.rename(subdir/path.name)
        entry, = store.page(status="moved")[1]
        self.assertTrue(store.relocate(entry, entry.files[0], moved))
        self.assertEqual(store.verified_video(P2, **args).path, moved)
        moved.write_bytes(b"replaced")
        self.assertIsNone(store.verified_video(P2, **args))

    def test_production_qml(self):
        app = QApplication.instance() or QApplication([])
        engine, ctrl, win, provider, warnings = create_production_engine(
            data_dir=self.root, start_engine=False, enable_preview_jobs=False, forced_render_tier="safe",
            width=940, height=620, hide_offscreen_window=True)
        def click(name):
            QTest.qWait(45)
            def walk(item):
                yield item
                for child in item.childItems():
                    yield from walk(child)
            target = next((child for child in walk(win.contentItem())
                           if child.objectName() == name and child.isVisible()), None)
            self.assertIsNotNone(target, name)
            self.assertTrue(target.isVisible() and target.isEnabled(), name)
            point = target.mapToScene(QPointF(target.width()/2, target.height()/2))
            QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, point.toPoint())
            QTest.qWait(40)
        try:
            bridge = ctrl._history_bridge
            pic = self.root / "preview.png"
            image = QImage(80, 60, QImage.Format_RGB32)
            image.fill(Qt.gray)
            self.assertTrue(image.save(str(pic)))
            for i, url in enumerate((BV, P2)):
                hid = bridge.record_parsed("video", url, "Alpha" if not i else "Beta")
                bridge.bind(hid, str(i))
                bridge.observe(dict(id=str(i), provider="video", status="completed", url=url,
                                    filePath=str(pic if i else self.root/"gone.mp4")))
            ctrl.navigate("history")
            QTest.qWait(260)
            model = ctrl.historyArchiveModel
            self.assertEqual(model.visibleCount, 2)
            click("libraryView")
            self.assertTrue(win.findChild(QQuickItem, "libraryTimeline").isVisible())
            click("libraryStatus")
            click("libraryStatus_missing")
            QTest.qWait(180)
            self.assertEqual(model.visibleCount, 1)
            self.assertEqual(model.fileFilter, "missing")
            click("libraryStatus")
            click("libraryStatus_")
            ctrl.historyArchiveModel.filterLibrary("bilibili", "video", "missing", "today")
            QTest.qWait(180)
            self.assertEqual(model.selected["files"][0]["status"], "missing")
            model.filterLibrary("", "", "", "")
            QTest.keyClick(win, Qt.Key_F, Qt.ControlModifier)
            QTest.qWait(60)
            for key in (Qt.Key_B, Qt.Key_E, Qt.Key_T, Qt.Key_A):
                QTest.keyClick(win, key)
            self.assertEqual(model.query, "beta")
            QTest.qWait(200)
            self.assertEqual(model.visibleCount, 1)
            self.assertEqual(model.selected["historyId"], hid)
            click("libraryRemove")
            click("libraryCancel")
            self.assertEqual(model.totalCount, 2)
            click("libraryRemove")
            click("libraryConfirm")
            self.assertEqual(model.totalCount, 1)
            self.assertTrue(pic.is_file())
            model.query = ""
            for i in range(62):
                bridge.record_parsed("video", BV + f"/?p={i+3}", "Page")
            QTest.qWait(200)
            self.assertEqual((model.visibleCount, model.matchCount), (60, 63))
            click("libraryNext")
            QTest.qWait(180)
            self.assertEqual((model.pageIndex, model.visibleCount), (1, 3))
        finally:
            ctrl.shutdown()
            win.close()
            engine.deleteLater()
            QTest.qWait(40)
            self.assertFalse(warnings, warnings)
