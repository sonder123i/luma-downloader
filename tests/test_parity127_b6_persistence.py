"""Offline regression tests for the landed B6 persistence, history migration, and queue subset.

Runs strictly in isolated temp directories (never touches real user AppData or Downloads).
Covers:
* SettingsStore: classic/unknown preservation, real two-process barrier updates,
  corrupt backup & idempotency, unreadable-load protection, write-failure rollback
  & readback, clean lock release, B6-09 directory key isolation.
* DesktopController._apply_default_output_on_start: preserves all other
  workbench_params and unknown future keys.
* HistoryStore / HistoryBridge: interrupted migration rollback & re-entry,
  partial-migration idempotency, orphan completed_files skipped, NULL title
  normalized, Chinese secret-code titles stripped, v2->v1 rollback rejection,
  read-only v1/v2 behavior, real two-process migration + concurrent writes.
* VideoQueue: preserves top-level & per-task unknown keys, redacts legacy
  url/name/error secrets without damaging normal titles, duplicate dedup,
  restart dedup, lock contention & clean lock release on shutdown.
"""

from __future__ import annotations

import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import QApplication

from link_downloader import history, library, video_queue
from link_downloader.history_bridge import HistoryBridge
from link_downloader.settings import DEFAULTS, SettingsStore
from link_downloader.next_ui import pan_parity
from link_downloader.next_ui.controller import RealStageController
from link_downloader.next_ui.desktop_parity import DesktopController

QStandardPaths.setTestModeEnabled(True)
_APP = QApplication.instance() or QApplication([])
_REPO = Path(__file__).resolve().parents[1]

BV_P1 = "https://www.bilibili.com/video/BV1EHmZzcEP6/?p=1"
BV_P2 = "https://www.bilibili.com/video/BV1EHmZzcEP6/?p=2"
TS = "2026-01-01T10:00:00.000000+00:00"


def _isolated_env(work: Path) -> dict[str, str]:
    for sub in ("home/AppData/Roaming", "home/AppData/Local", "home/Downloads", "temp", "xdg/cache"):
        (work / sub).mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["HOME"] = str(work / "home")
    env["USERPROFILE"] = str(work / "home")
    env["APPDATA"] = str(work / "home" / "AppData" / "Roaming")
    env["LOCALAPPDATA"] = str(work / "home" / "AppData" / "Local")
    env["TEMP"] = str(work / "temp")
    env["TMP"] = str(work / "temp")
    env["TMPDIR"] = str(work / "temp")
    env["XDG_CACHE_HOME"] = str(work / "xdg" / "cache")
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["QT_QUICK_CONTROLS_STYLE"] = "Basic"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONPATH"] = str(_REPO)
    return env


def _make_v1_db(db_path: Path, rows: list[dict], files: list[dict] = (), *, allow_null_title: bool = False):
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(db_path)
    with db:
        if allow_null_title:
            db.execute(
                "CREATE TABLE histories (history_id TEXT PRIMARY KEY, source TEXT NOT NULL, "
                "reopen_url TEXT, reopen_key TEXT, title TEXT, created_at TEXT NOT NULL, last_parsed_at TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE task_bindings (source TEXT NOT NULL, task_id TEXT NOT NULL, "
                "history_id TEXT NOT NULL, bound_at TEXT NOT NULL, PRIMARY KEY (source, task_id))"
            )
            db.execute(
                "CREATE TABLE completed_files (source TEXT NOT NULL, task_id TEXT NOT NULL, "
                "history_id TEXT NOT NULL, path TEXT NOT NULL, completed_at TEXT NOT NULL, "
                "first_seen_at TEXT NOT NULL, PRIMARY KEY (source, task_id))"
            )
        else:
            for sql in history._SCHEMA:
                db.execute(sql)
        db.execute("PRAGMA foreign_keys = OFF")
        db.execute("PRAGMA user_version = 1")
        for r in rows:
            db.execute(
                "INSERT INTO histories VALUES(?,?,?,?,?,?,?)",
                (r["id"], r["source"], r["url"], r.get("key"), r["title"], r["ts"], r["ts"]),
            )
        for f in files:
            if f.get("bind", True):
                db.execute("INSERT INTO task_bindings VALUES(?,?,?,?)", (f["source"], f["task_id"], f["id"], f["ts"]))
            db.execute(
                "INSERT INTO completed_files VALUES(?,?,?,?,?,?)",
                (f["source"], f["task_id"], f["id"], f["path"], f["ts"], f["ts"]),
            )
    db.close()


class SettingsPersistenceTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        self.path = self.root / "settings.json"

    def test_classic_unknown_and_zero_arg_save_compat(self):
        data = dict(DEFAULTS, theme="dark", clipboard_watch=True, video_default_output="audio", future_v3={"ok": 1})
        self.path.write_text(json.dumps(data), encoding="utf-8")
        st = SettingsStore(self.path)
        self.assertTrue(st.set("minimize_to_tray", False))
        self.assertFalse((self.root / "settings.json.lock").exists())
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["theme"], "dark")
        self.assertEqual(saved["video_default_output"], "audio")
        self.assertEqual(saved["future_v3"], {"ok": 1})
        self.assertFalse(saved["minimize_to_tray"])
        # Monkeypatching save() with a 0-arg stub must keep working.
        with mock.patch.object(st, "save", lambda: False):
            self.assertFalse(st.set("clipboard_watch", False))
        self.assertTrue(st.get("clipboard_watch"))

    def test_two_process_concurrent_updates_no_lost_keys(self):
        pan_dir = self.root / "pan_out"
        def_dir = self.root / "def_out"
        pan_dir.mkdir()
        def_dir.mkdir()
        self.path.write_text(json.dumps(dict(
            DEFAULTS,
            default_download_dir=str(def_dir),
            pan_download_dir=str(pan_dir),
            legacy_unknown={"keep": 99},
        )), encoding="utf-8")
        bdir = self.root / "barrier"
        bdir.mkdir()
        code = (
            "import sys, time\n"
            "from pathlib import Path\n"
            "from PySide6.QtCore import QStandardPaths\n"
            "from PySide6.QtWidgets import QApplication\n"
            "QStandardPaths.setTestModeEnabled(True)\n"
            "app = QApplication([])\n"
            "from link_downloader.settings import SettingsStore\n"
            "sp, bdir, role = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]\n"
            "st = SettingsStore(sp)\n"
            "(bdir / f'ready_{role}').write_text('1', encoding='utf-8')\n"
            "other = 'B' if role == 'A' else 'A'\n"
            "end = time.monotonic() + 10\n"
            "while not (bdir / f'ready_{other}').exists() and time.monotonic() < end:\n"
            "    time.sleep(0.01)\n"
            "for i in range(10):\n"
            "    assert st.set(f'k_{role}_{i}', i), st.error\n"
        )
        env = _isolated_env(self.root / "proc_env")
        pa = subprocess.Popen([sys.executable, "-B", "-c", code, str(self.path), str(bdir), "A"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        pb = subprocess.Popen([sys.executable, "-B", "-c", code, str(self.path), str(bdir), "B"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        _, err_a = pa.communicate(timeout=30)
        _, err_b = pb.communicate(timeout=30)
        self.assertEqual(pa.returncode, 0, err_a)
        self.assertEqual(pb.returncode, 0, err_b)
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        for i in range(10):
            self.assertEqual(saved.get(f"k_A_{i}"), i)
            self.assertEqual(saved.get(f"k_B_{i}"), i)
        self.assertEqual(saved.get("legacy_unknown"), {"keep": 99})
        self.assertEqual(saved.get("pan_download_dir"), str(pan_dir))
        self.assertEqual(saved.get("default_download_dir"), str(def_dir))
        self.assertFalse((self.root / "settings.json.lock").exists())

    def test_corrupt_backup_and_idempotent_reuse(self):
        self.path.write_text("{corrupt SECRET_BACKUP_MARKER", encoding="utf-8")
        st = SettingsStore(self.path)
        self.assertTrue(st.error)
        backup = self.root / "settings.json.corrupt"
        self.assertTrue(backup.exists())
        self.assertIn("SECRET_BACKUP_MARKER", backup.read_text(encoding="utf-8"))
        SettingsStore(self.path)
        self.assertEqual([p.name for p in self.root.iterdir() if ".corrupt" in p.name], ["settings.json.corrupt"])
        self.assertTrue(st.set("clipboard_watch", True))
        self.assertTrue(json.loads(self.path.read_text(encoding="utf-8"))["clipboard_watch"])
        self.assertIn("SECRET_BACKUP_MARKER", backup.read_text(encoding="utf-8"))
        self.assertFalse((self.root / "settings.json.lock").exists())

    def test_unreadable_load_never_overwrites_original(self):
        self.path.write_text(json.dumps(dict(DEFAULTS, hotkey="Ctrl+Shift+Z", keep_me="yes")), encoding="utf-8")
        with mock.patch.object(Path, "read_text", side_effect=PermissionError(13, "Denied")):
            st = SettingsStore(self.path)
        self.assertTrue(st.error)
        self.assertFalse(st.set("clipboard_watch", True))
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["hotkey"], "Ctrl+Shift+Z")
        self.assertEqual(saved["keep_me"], "yes")

    def test_write_failure_rolls_back_releases_lock_and_readback_intact(self):
        self.path.write_text(json.dumps(dict(DEFAULTS, theme="light")), encoding="utf-8")
        st = SettingsStore(self.path)
        emitted = []
        st.changed.connect(emitted.append)
        with mock.patch("os.replace", side_effect=PermissionError(13, "Access denied")):
            self.assertFalse(st.set("theme", "dark"))
            self.assertFalse(st.update({"theme": "dark", "clipboard_watch": True}))
        self.assertEqual(emitted, [])
        self.assertEqual(st.get("theme"), "light")
        self.assertFalse(st.get("clipboard_watch"))
        self.assertTrue(st.error)
        self.assertFalse((self.root / "settings.json.lock").exists())
        reopened = SettingsStore(self.path)
        self.assertEqual(reopened.get("theme"), "light")
        self.assertFalse(reopened.get("clipboard_watch"))

    def test_default_download_dir_rejects_non_string_and_ignores_tmp(self):
        (self.root / ".settings-aborted.tmp").write_text("{partial", encoding="utf-8")
        self.path.write_text(json.dumps(dict(DEFAULTS, default_download_dir=["bad"])), encoding="utf-8")
        st = SettingsStore(self.path)
        self.assertEqual(st.get("default_download_dir"), "")
        self.assertEqual(st.error, "")

    def test_b6_09_pan_key_priority_fallback_and_isolation(self):
        pan_dir = self.root / "pan_dir"
        vid_dir = self.root / "vid_dir"
        def_dir = self.root / "def_dir"
        for d in (pan_dir, vid_dir, def_dir):
            d.mkdir()
        # Legacy file with only default_download_dir -> both lanes fall back to it.
        self.path.write_text(json.dumps(dict(DEFAULTS, default_download_dir=str(def_dir))), encoding="utf-8")
        st = SettingsStore(self.path)
        router = pan_parity.PanDirectoryRouter(st, str(self.root))
        self.assertEqual(router.pan_dir, str(def_dir))
        self.assertEqual(router.video_dir, str(def_dir))
        # Explicit pan_download_dir takes priority without touching default or video.
        ok, err = router.choose("pan", str(pan_dir))
        self.assertTrue(ok, err)
        self.assertEqual(router.pan_dir, str(pan_dir))
        self.assertEqual(st.get("default_download_dir"), str(def_dir))
        self.assertEqual(st.get("video_download_dir"), "")
        # Explicit video_download_dir stays isolated from pan and default.
        ok, err = router.choose("video", str(vid_dir))
        self.assertTrue(ok, err)
        self.assertEqual(router.pan_dir, str(pan_dir))
        self.assertEqual(router.video_dir, str(vid_dir))
        self.assertEqual(st.get("default_download_dir"), str(def_dir))
        # Restart preserves all three distinct keys.
        reopened = SettingsStore(self.path)
        r2 = pan_parity.PanDirectoryRouter(reopened, str(self.root))
        self.assertEqual(r2.pan_dir, str(pan_dir))
        self.assertEqual(r2.video_dir, str(vid_dir))
        self.assertEqual(reopened.get("default_download_dir"), str(def_dir))

    def test_default_output_startup_preserves_other_workbench_params(self):
        self.path.write_text(json.dumps(dict(
            DEFAULTS,
            video_default_output="audio",
            workbench_params={
                "outputMode": "video",
                "heightLimit": 720,
                "videoCodec": "h264",
                "namingTemplate": "{author} - {title}",
                "withCover": True,
                "danmakuArea": 50,
                "futureParamV9": "keep-me",
            },
        )), encoding="utf-8")
        store = SettingsStore(self.path)
        ctrl = RealStageController(data_dir=self.root, settings_store=store, enable_preview_jobs=False, start_engine=False)
        DesktopController(ctrl, app=_APP, tray_available=lambda: False, hotkey_supported=lambda: False)
        try:
            self.assertEqual(ctrl.params["outputMode"], "audio")
            wp = json.loads(self.path.read_text(encoding="utf-8"))["workbench_params"]
            self.assertEqual(wp["heightLimit"], 720)
            self.assertEqual(wp["videoCodec"], "h264")
            self.assertTrue(wp["withCover"])
            self.assertEqual(wp["danmakuArea"], 50)
            self.assertEqual(wp["futureParamV9"], "keep-me")
            self.assertEqual(wp["outputMode"], "video")
        finally:
            ctrl.shutdown()


class HistoryMigrationTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        self.db = self.root / "history.sqlite3"

    def test_interrupted_migration_reentry_and_partial_rows(self):
        f1 = self.root / "one.mp4"
        f2 = self.root / "two.mp4"
        f1.write_bytes(b"111")
        f2.write_bytes(b"222")
        _make_v1_db(
            self.db,
            [
                {"id": "h1", "source": "video", "url": BV_P1, "key": None, "title": "One", "ts": TS},
                {"id": "h2", "source": "video", "url": BV_P2, "key": None, "title": "Two", "ts": TS},
            ],
            [
                {"source": "video", "task_id": "t1", "id": "h1", "path": str(f1), "ts": TS},
                {"source": "video", "task_id": "t2", "id": "h2", "path": str(f2), "ts": TS},
            ],
        )
        real_add = library.add_version
        def fail_second(*args):
            real_add(*args)
            if args[2] == "t2":
                raise sqlite3.OperationalError("simulated interrupt")
        with mock.patch.object(library, "add_version", side_effect=fail_second):
            with self.assertRaises(history.HistoryStorageError):
                history.HistoryStore(self.db)
        # DB must stay at v1 and pass integrity check.
        con = sqlite3.connect(self.db)
        self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], 1)
        self.assertEqual(con.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        con.close()
        # Re-entry succeeds cleanly and retains both records.
        st = history.HistoryStore(self.db)
        try:
            self.assertEqual(st.total(), 2)
        finally:
            st.close()

    def test_partial_library_works_orphan_and_null_title(self):
        _make_v1_db(
            self.db,
            [{"id": "h1", "source": "video", "url": BV_P1, "key": None, "title": None, "ts": TS}],
            [{"source": "video", "task_id": "t_orphan", "id": "NO_PARENT", "path": str(self.root / "x.mp4"), "ts": TS, "bind": False}],
            allow_null_title=True,
        )
        con = sqlite3.connect(self.db)
        with con:
            for sql in library.SCHEMA:
                con.execute(sql)
            con.execute("INSERT INTO library_works VALUES('h1','bilibili','BV1EHmZzcEP6',1,'video',?)", (TS,))
        con.close()
        st = history.HistoryStore(self.db)
        try:
            entries = st.search()
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0].title, "")
            self.assertEqual(entries[0].files, ())
        finally:
            st.close()

    def test_chinese_secret_title_redacted_normal_title_kept(self):
        bridge = HistoryBridge(self.db)
        try:
            bridge.record_parsed("baidu", "https://pan.baidu.com/s/1x?pwd=ABCD", "资料 提取码: ABCD 访问码：1234")
            bridge.record_parsed("video", BV_P1, "Python 密码学入门")
            entries = {e.source: e for e in bridge.search()}
            self.assertEqual(entries["baidu"].reopen_url, "https://pan.baidu.com/s/1x")
            self.assertEqual(entries["baidu"].title, "")
            self.assertEqual(entries["video"].title, "Python 密码学入门")
        finally:
            bridge.close()

    def test_v2_to_v1_rollback_refuses_without_damage_and_readonly_safe(self):
        st = history.HistoryStore(self.db)
        st.record_parsed(source="video", reopen_url=BV_P1, title="Keep")
        st.close()
        with mock.patch.object(history, "SCHEMA_VERSION", 1):
            with self.assertRaises(history.HistoryStorageError):
                history.HistoryStore(self.db)
        os.chmod(self.db, stat.S_IREAD)
        try:
            ro = history.HistoryStore(self.db)
            self.assertEqual(ro.total(), 1)
            with self.assertRaises(history.HistoryStorageError):
                ro.record_parsed(source="video", reopen_url=BV_P2, title="Fail")
            ro.close()
        finally:
            os.chmod(self.db, stat.S_IREAD | stat.S_IWRITE)

    def test_two_process_concurrent_migration_and_writes(self):
        _make_v1_db(self.db, [{"id": "seed", "source": "video", "url": BV_P1, "key": None, "title": "Seed", "ts": TS}])
        bdir = self.root / "hbarrier"
        bdir.mkdir()
        code = (
            "import sys, time\n"
            "from pathlib import Path\n"
            "from link_downloader.history import HistoryStore\n"
            "dbp, bdir, role = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]\n"
            "(bdir / f'r_{role}').write_text('1', encoding='utf-8')\n"
            "other = 'B' if role == 'A' else 'A'\n"
            "end = time.monotonic() + 10\n"
            "while not (bdir / f'r_{other}').exists() and time.monotonic() < end:\n"
            "    time.sleep(0.01)\n"
            "st = HistoryStore(dbp)\n"
            "try:\n"
            "    for i in range(10):\n"
            "        st.record_parsed(source='video', reopen_url=f'https://www.bilibili.com/video/BV1{role}1{i:04d}', title=f'{role}-{i}')\n"
            "finally:\n"
            "    st.close()\n"
        )
        env = _isolated_env(self.root / "hproc_env")
        pa = subprocess.Popen([sys.executable, "-B", "-c", code, str(self.db), str(bdir), "A"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        pb = subprocess.Popen([sys.executable, "-B", "-c", code, str(self.db), str(bdir), "B"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        _, err_a = pa.communicate(timeout=30)
        _, err_b = pb.communicate(timeout=30)
        self.assertEqual(pa.returncode, 0, err_a)
        self.assertEqual(pb.returncode, 0, err_b)
        con = sqlite3.connect(self.db)
        self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], 2)
        self.assertEqual(con.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(con.execute("SELECT count(*) FROM library_works").fetchone()[0], 21)
        con.close()


class VideoQueuePersistenceTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()

    def test_preserves_toplevel_meta_and_redacts_only_secrets(self):
        qf = self.root / "video-tasks.json"
        qf.write_text(json.dumps({
            "schemaVersion": 9,
            "futureMeta": {"keep": True},
            "tasks": [
                {
                    "id": "old1",
                    "provider": "video",
                    "url": "https://example.org/v?token=SECRET_URL",
                    "name": "分享 pwd=SECRET_NAME 提取码: SECRET_CN",
                    "error": "失败 https://example.org/v?token=SECRET_ERR",
                    "saveDir": str(self.root),
                    "height": 720,
                    "status": "running",
                    "percent": 20,
                    "futureTaskKey": "keep",
                },
                {
                    "id": "ok1",
                    "provider": "video",
                    "url": BV_P1,
                    "name": "Python 密码学入门",
                    "saveDir": str(self.root),
                    "height": 720,
                    "status": "paused",
                    "percent": 0,
                },
            ],
        }), encoding="utf-8")
        vq = video_queue.VideoQueue(self.root)
        try:
            raw = qf.read_text(encoding="utf-8")
            doc = json.loads(raw)
            self.assertEqual(doc["schemaVersion"], 9)
            self.assertEqual(doc["futureMeta"], {"keep": True})
            by_id = {t["id"]: t for t in doc["tasks"]}
            self.assertEqual(by_id["old1"]["futureTaskKey"], "keep")
            self.assertEqual(by_id["old1"]["status"], "paused")
            self.assertTrue(by_id["old1"]["authRequired"])
            self.assertEqual(by_id["ok1"]["name"], "Python 密码学入门")
            for secret in ("SECRET_URL", "SECRET_NAME", "SECRET_CN", "SECRET_ERR"):
                self.assertNotIn(secret, raw)
        finally:
            vq.shutdown()
        self.assertFalse((self.root / "video-tasks.lock").exists())

    def test_duplicate_dedup_lock_contention_and_clean_exit(self):
        vq = video_queue.VideoQueue(self.root)
        with mock.patch.object(vq, "schedule"):
            t1 = vq.enqueue(url=BV_P1, name="A", directory=str(self.root), height=720, reuse_pending=True)
            t2 = vq.enqueue(url=BV_P1, name="A", directory=str(self.root), height=720, reuse_pending=True)
            self.assertTrue(t2.get("already_pending"))
            self.assertEqual(t1["id"], t2["id"])
        vq2 = video_queue.VideoQueue(self.root)
        try:
            self.assertFalse(vq2.writable)
            self.assertEqual(len(vq2.tasks), 1)
        finally:
            vq2.shutdown()
            vq.shutdown()
        self.assertFalse((self.root / "video-tasks.lock").exists())
        vq3 = video_queue.VideoQueue(self.root)
        try:
            with mock.patch.object(vq3, "schedule"):
                t3 = vq3.enqueue(url=BV_P1, name="A", directory=str(self.root), height=720, reuse_pending=True)
            self.assertTrue(t3.get("already_pending"))
            self.assertEqual(t3["id"], t1["id"])
        finally:
            vq3.shutdown()
        self.assertFalse((self.root / "video-tasks.lock").exists())


if __name__ == "__main__":
    unittest.main()
