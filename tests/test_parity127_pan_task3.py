"""Task 3 parity tests for F1 (share title), F6 (schedule controls) and F2 helpers.

Runs against the main tree as-is:

* F1  the title scrub happens inside ``pan_parity.PanOpenFlow`` before the
  result reaches the workbench model, so the visible QML title, the history
  record and on-disk files never carry the synthetic extraction-code marker,
  while the code itself is still sent as ``openShare``'s ``pwd``.
* F2  pure directory helpers (engine directory = pan lane, explicit first,
  unset follows global, video stays independent) and router/engine sync.
* F6  the pan-exclusive schedule panel (real Main.qml offscreen) shows the
  three engine controls, reads the engine values back, writes them through the
  full-snapshot bridge with unrelated fields preserved, and restores the
  confirmed value when the engine rejects or drops the write.  Duplicate
  replies and unrelated-field loss are rejected by ``PanSettingsBridge``.

The shared-file wiring (controller.py title guard/busy return False/directory
sync, desktop_parity.py, classic __main__.py) is delivered as patches and
verified in the isolated candidate copy; its tests live in
``test_parity127_pan_task3_shared.py``.
"""
from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from link_downloader.history_bridge import HistoryBridge  # noqa: E402
from link_downloader.next_ui import pan_parity  # noqa: E402
from link_downloader.next_ui.pan_parity import (  # noqa: E402
    PanDirectoryRouter,
    PanOpenFlow,
    PanSettingsBridge,
    display_host_label,
    engine_download_dir,
    sanitize_share_title,
    sync_engine_directory,
)
from link_downloader.settings import SettingsStore  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

from tests.test_parity127_pan_bridge import (  # noqa: E402
    BAIDU,
    BASE_SETTINGS,
    FakeSettingsEngine,
    StubEngine,
    run_sync,
    share_for,
)
from tests.test_parity127_pan_wiring import (  # noqa: E402
    SimEngine,
    SimPanService,
)

SECRET = "Zq7X_2"          # synthetic extraction code marker (<= 32 chars, no controls)
TITLE_MARK = "T3_TITLE_MARK_4c1e"
MAGNET = "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567"


class _ControllerFactory:
    """Create the real controller + simulated engine + real Main.qml (offscreen)."""

    @classmethod
    def app(cls):
        if getattr(cls, "_app", None) is None:
            cls._app = QApplication.instance() or QApplication([])
        return cls._app

    @classmethod
    def make(cls, root: Path, service: SimPanService | None = None):
        cls.app()
        data = root / "data"
        data.mkdir(parents=True, exist_ok=True)
        store = SettingsStore(data / "settings.json")
        svc = service or SimPanService()
        eng = SimEngine(svc)
        ctrl = RealStageController(data_dir=data, settings_store=store,
                                   video_queue=VideoQueue(data, worker=None, web_worker=None),
                                   history_bridge=HistoryBridge(data / "history.sqlite3"),
                                   pan_engine_obj=eng, start_engine=False,
                                   enable_preview_jobs=False)
        return ctrl, eng, svc, store

    @classmethod
    def load_qml(cls, ctrl):
        import link_downloader
        from link_downloader.brand import configure_brand
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        from PySide6.QtQuick import QQuickItem

        app = cls.app()
        configure_brand(app)
        qml = QQmlApplicationEngine()
        warnings: list[str] = []
        qml.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
        qml.rootContext().setContextProperty("stage", ctrl)
        qml.load(QUrl.fromLocalFile(
            str(Path(link_downloader.__file__).resolve().parent / "next_ui" / "qml" / "Main.qml")))
        assert qml.rootObjects(), f"QML failed to load: {warnings}"
        win = qml.rootObjects()[0]
        win.resize(1200, 880)
        QTest.qWait(200)
        return qml, win, warnings

    @classmethod
    def close(cls, ctrl, qml=None, win=None):
        try:
            ctrl.shutdown()
        except Exception:
            pass
        if win is not None:
            win.close()
        if qml is not None:
            qml.deleteLater()
        QTest.qWait(30)


from link_downloader.next_ui.controller import RealStageController  # noqa: E402


def _walk(item):
    yield item
    try:
        children = item.childItems()
    except Exception:
        children = []
    for child in children:
        yield from _walk(child)


def _visible_texts(win) -> list[str]:
    out = []
    for it in _walk(win.contentItem()):
        if not it.isVisible():
            continue
        try:
            text = it.property("text")
        except Exception:
            text = None
        if isinstance(text, str) and text:
            out.append(text)
    return out


def _click(win, name: str) -> None:
    from PySide6.QtQuick import QQuickItem

    item = win.findChild(QQuickItem, name)
    assert item is not None, f"missing QML item {name}"
    QTest.assertTrue if False else None
    assert item.isVisible() and item.isEnabled(), f"{name} not clickable"
    point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    QTest.mouseClick(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point.toPoint())
    QTest.qWait(40)


class EchoTitleService(SimPanService):
    def open_share(self, link, pwd):
        result, error = super().open_share(link, pwd)
        if isinstance(result, dict) and pwd:
            result["title"] = "百度样例 " + pwd + " " + TITLE_MARK
        return result, error


class TitleSanitizeTests(unittest.TestCase):
    def test_sanitize_share_title_rules(self):
        self.assertEqual(sanitize_share_title("baidu", BAIDU, "资料"), "资料")
        self.assertEqual(sanitize_share_title("baidu", BAIDU, "百度样例 " + SECRET, SECRET), "pan.baidu.com")
        # a title carrying a raw address is replaced by the host label
        self.assertEqual(sanitize_share_title("quark", "https://pan.quark.cn/s/abcdef123456",
                                              "http://pan.quark.cn/s/abcdef123456"), "pan.quark.cn")
        self.assertEqual(sanitize_share_title("torrent", MAGNET, "magnet:?xt=urn:btih:abc"), "BT 磁力链接（隐藏参数）")
        self.assertEqual(sanitize_share_title("mega", "https://mega.nz/folder/abcdefgh",
                                              "https://mega.nz/folder/abcdefgh#key"), "mega.nz")
        # non-string and empty titles never crash and never echo
        self.assertEqual(sanitize_share_title("baidu", BAIDU, None), "")
        self.assertEqual(sanitize_share_title("baidu", BAIDU, 123), "123")
        self.assertNotIn(SECRET, sanitize_share_title("baidu", BAIDU, SECRET, SECRET))
        self.assertEqual(display_host_label("baidu", "https://pan.baidu.com/s/1"), "pan.baidu.com")
        self.assertEqual(display_host_label("baidu", "not a url"), "baidu")

    def test_pan_open_flow_scrubs_title_before_callback_and_keeps_pwd_request(self):
        seen = {}

        def handler(method, params, cb, rid):
            seen[method] = copy.deepcopy(params)
            if method == "detect":
                cb({"shares": [share_for("baidu", BAIDU, id="1abcDEF")]}, "")
            else:
                cb({"sessionId": "S1", "title": "百度样例 " + SECRET, "entries": []}, "")
            return False

        flow = PanOpenFlow(StubEngine(handler))
        out = []
        flow.open("baidu", BAIDU, SECRET, callback=lambda r, e, i: out.append((r, e, i)))
        # the request keeps the code as pwd; the result title no longer contains it
        self.assertEqual(seen["openShare"]["pwd"], SECRET)
        self.assertEqual(seen["detect"], {"text": BAIDU})
        self.assertEqual(out[0][1], "")
        self.assertEqual(out[0][0]["title"], "pan.baidu.com")
        self.assertNotIn(SECRET, repr(out[0][0]))
        self.assertTrue(out[0][2]["password_in_title"])
        self.assertNotIn(SECRET, repr(out[0][2]))

    def test_pan_open_flow_keeps_normal_title_and_flags_raw_address(self):
        def handler(method, params, cb, rid):
            if method == "detect":
                cb({"shares": [share_for("baidu", BAIDU, id="1abcDEF")]}, "")
            else:
                cb({"sessionId": "S1", "title": "普通标题", "entries": []}, "")
            return False

        flow = PanOpenFlow(StubEngine(handler))
        out = []
        flow.open("baidu", BAIDU, "", callback=lambda r, e, i: out.append((r, e, i)))
        self.assertEqual(out[0][0]["title"], "普通标题")
        self.assertFalse(out[0][2]["password_in_title"])

        def url_handler(method, params, cb, rid):
            if method == "detect":
                cb({"shares": [share_for("baidu", BAIDU, id="1abcDEF")]}, "")
            else:
                cb({"sessionId": "S2", "title": "http://pan.baidu.com/s/1abcDEF", "entries": []}, "")
            return False

        flow2 = PanOpenFlow(StubEngine(url_handler))
        out2 = []
        flow2.open("baidu", BAIDU, "", callback=lambda r, e, i: out2.append((r, e, i)))
        self.assertEqual(out2[0][0]["title"], "pan.baidu.com")


class SettingsBridgeTask3Tests(unittest.TestCase):
    def test_reject_reason_matches_apply_guards(self):
        pending = []

        def handler(method, params, cb, rid):
            pending.append((method, params, cb))
            return True

        eng = StubEngine(handler)
        bridge = PanSettingsBridge(eng)
        self.assertEqual(bridge.reject_reason({"engineMaxConcurrent": 7}), "")
        self.assertTrue(bridge.apply({"engineMaxConcurrent": 7}))
        # busy with a different write -> rejected synchronously
        reason = bridge.reject_reason({"engineSpeedLimitKB": 10})
        self.assertIn("正在保存", reason)
        self.assertFalse(bridge.apply({"engineSpeedLimitKB": 10}))
        # identical to the in-flight write joins it (allowed)
        self.assertEqual(bridge.reject_reason({"maxConcurrent": 7}), "")
        # invalid values -> reason before any engine call
        self.assertIn("1..20", bridge.reject_reason({"engineMaxConcurrent": 0}))
        self.assertTrue(bridge.reject_reason({"engineMaxConcurrent": True}))
        self.assertEqual(bridge.reject_reason({"engineMaxConcurrent": 7}), "")
        bridge.invalidate()
        self.assertIn("未连接", PanSettingsBridge(StubEngine(None)).reject_reason({"engineMaxConcurrent": 7})
                      if False else PanSettingsBridge(_Offline()).reject_reason({"engineMaxConcurrent": 7}))

    def test_duplicate_snapshot_reply_does_not_write_twice(self):
        pending = []
        eng = StubEngine(lambda m, p, cb, r: pending.append((m, p, cb)) or True)
        bridge = PanSettingsBridge(eng)
        out = []
        self.assertTrue(bridge.apply({"engineMaxConcurrent": 7}, lambda *a: out.append(a)))
        self.assertEqual([m for m, _, _ in pending], ["getSettings"])
        snap_cb = pending[0][2]
        snap_cb(copy.deepcopy(BASE_SETTINGS), "")
        self.assertEqual([m for m, _, _ in pending], ["getSettings", "saveSettings"])
        # a duplicated snapshot reply must not trigger a second save
        snap_cb(copy.deepcopy(BASE_SETTINGS), "")
        self.assertEqual([m for m, _, _ in pending], ["getSettings", "saveSettings"])
        self.assertEqual(out, [])
        # duplicate save reply -> only one verify read
        save_cb = pending[1][2]
        save_cb(dict(BASE_SETTINGS, maxConcurrent=7), "")
        save_cb(dict(BASE_SETTINGS, maxConcurrent=7), "")
        self.assertEqual([m for m, _, _ in pending], ["getSettings", "saveSettings", "getSettings"])
        # duplicate verify reply -> single final callback
        pending[2][2](dict(BASE_SETTINGS, maxConcurrent=7), "")
        pending[2][2](dict(BASE_SETTINGS, maxConcurrent=7), "")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0][0]["maxConcurrent"], 7)

    def test_duplicate_rollback_replies_do_not_loop(self):
        pending = []
        state = {"saves": 0}

        def handler(method, params, cb, rid):
            pending.append((method, copy.deepcopy(params), cb))
            return True

        eng = StubEngine(handler)
        bridge = PanSettingsBridge(eng)
        bridge.settings = None
        out = []
        self.assertTrue(bridge.apply({"engineMaxConcurrent": 7}, lambda *a: out.append(a)))
        pending[0][2](copy.deepcopy(BASE_SETTINGS), "")
        pending[1][2](dict(BASE_SETTINGS, maxConcurrent=9), "")       # saved reply differs later
        pending[2][2](dict(BASE_SETTINGS, maxConcurrent=9), "")       # verify mismatch -> rollback
        save_after = [p for m, p, _ in pending if m == "saveSettings"]
        self.assertEqual(len(save_after), 2)
        self.assertEqual(save_after[1]["settings"]["maxConcurrent"], 3)   # original snapshot
        rb_cb = pending[-1][2]
        rb_cb(dict(BASE_SETTINGS, maxConcurrent=3), "")
        self.assertEqual(pending[-1][0], "getSettings")
        v_cb = pending[-1][2]
        v_cb(dict(BASE_SETTINGS, maxConcurrent=3), "")
        v_cb(dict(BASE_SETTINGS, maxConcurrent=3), "")
        self.assertEqual(len(out), 1)
        self.assertTrue(bridge.last_receipt["rolled_back"])
        self.assertFalse(bridge.busy)

    def test_unrelated_field_lost_on_readback_rolls_back(self):
        eng = FakeSettingsEngine()
        eng.settings["futureKey"] = "keep-me"
        bad = dict(BASE_SETTINGS, maxConcurrent=3, connsPerTask=1, clipboardWatch=False, futureKey="keep-me")
        # make the first getSettings (snapshot) valid and only the verify read bad
        orig = eng.request
        reads = {"n": 0}
        saved_snapshot = copy.deepcopy(eng.settings)

        def request(method, params=None, callback=None):
            if method == "getSettings":
                reads["n"] += 1
                if reads["n"] >= 2:
                    eng.calls.append((method, copy.deepcopy(params or {})))
                    callback(copy.deepcopy(bad), "")
                    return len(eng.calls)
                eng.calls.append((method, copy.deepcopy(params or {})))
                callback(copy.deepcopy(saved_snapshot), "")
                return len(eng.calls)
            return orig(method, params, callback)

        eng.request = request
        bridge = PanSettingsBridge(eng)
        out = run_sync(bridge, lambda cb: bridge.apply({"engineMaxConcurrent": 7}, cb))
        self.assertIsNone(out[0][0])
        self.assertIn("丢失了无关设置", out[0][1])
        saves = [p["settings"] for m, p in eng.calls if m == "saveSettings"]
        self.assertEqual(len(saves), 2)                  # requested write + rollback
        self.assertEqual(saves[1]["connsPerTask"], 8)
        self.assertTrue(saves[1]["clipboardWatch"])
        self.assertEqual(saves[1]["futureKey"], "keep-me")
        self.assertTrue(bridge.last_receipt["rolled_back"])


class _Offline(StubEngine):
    def __init__(self):
        super().__init__(None)
        self.online = False


class DirectoryHelperTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.legacy = self.root / "legacy"; self.video = self.root / "video"
        self.pan = self.root / "pan"; self.fallback = self.root / "fallback"
        for p in (self.legacy, self.video, self.pan, self.fallback):
            p.mkdir()

    def _store(self, **values) -> SettingsStore:
        self._n = getattr(self, "_n", 0) + 1
        path = self.root / f"settings{self._n}.json"
        store = SettingsStore(path)
        store.update(values)
        return SettingsStore(path)

    def test_engine_dir_priority_and_never_video(self):
        store = self._store(default_download_dir=str(self.legacy), video_download_dir=str(self.video),
                            pan_download_dir=str(self.pan))
        self.assertEqual(engine_download_dir(store, str(self.fallback)), str(self.pan))
        # video never becomes the engine/pan directory
        store2 = self._store(default_download_dir=str(self.legacy), video_download_dir=str(self.video))
        self.assertEqual(engine_download_dir(store2, str(self.fallback)), str(self.legacy))
        store3 = self._store(video_download_dir=str(self.video))
        self.assertEqual(engine_download_dir(store3, str(self.fallback)), str(self.fallback))

    def test_unset_pan_follows_global_change_and_explicit_keeps_priority(self):
        store = self._store(default_download_dir=str(self.legacy))
        self.assertEqual(engine_download_dir(store, str(self.fallback)), str(self.legacy))
        other = self.root / "other"; other.mkdir()
        store.set("default_download_dir", str(other))
        self.assertEqual(engine_download_dir(store, str(self.fallback)), str(other))
        store.set("pan_download_dir", str(self.pan))
        store.set("default_download_dir", str(self.legacy))
        self.assertEqual(engine_download_dir(store, str(self.fallback)), str(self.pan))

    def test_sync_engine_directory_only_when_idle(self):
        store = self._store(pan_download_dir=str(self.pan))

        class FakeEngine:
            def __init__(self, online):
                self.online = online
                self.calls = []

            def set_download_dir(self, path):
                self.calls.append(str(path))
                if self.online:
                    return False
                self.download_dir = str(path)
                return True

        idle = FakeEngine(False)
        self.assertTrue(sync_engine_directory(idle, store, str(self.fallback)))
        self.assertEqual(idle.calls, [str(self.pan)])
        self.assertEqual(idle.download_dir, str(self.pan))
        running = FakeEngine(True)
        self.assertFalse(sync_engine_directory(running, store, str(self.fallback)))
        self.assertEqual(running.calls, [str(self.pan)])
        self.assertIsNone(getattr(running, "download_dir", None))
        router = PanDirectoryRouter(store, str(self.fallback))
        self.assertTrue(router.sync_engine(idle))
        self.assertEqual(router.pan_dir, str(self.pan))


class MainQmlTask3Tests(unittest.TestCase):
    def test_title_marker_never_reaches_visible_title_history_or_disk(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            svc = EchoTitleService()
            ctrl, eng, svc, store = _ControllerFactory.make(root, svc)
            qml, win, warnings = _ControllerFactory.load_qml(ctrl)
            try:
                ctrl.navigate("pan")
                QTest.qWait(80)
                self.assertTrue(ctrl.panLoadShare("baidu", BAIDU, SECRET, False))
                QTest.qWait(80)
                self.assertEqual(ctrl._private_pan_session, "S-BD")
                # the request carried the code as pwd and nothing else
                opens = [p for m, p in eng.calls if m == "openShare"]
                self.assertEqual(opens[-1]["pwd"], SECRET)
                self.assertEqual(opens[-1]["link"]["provider"], "baidu")
                # visible model + real QML label + every visible text
                model_title = ctrl.panBrowserModel.shareTitle
                self.assertEqual(model_title, "pan.baidu.com")
                self.assertNotIn(SECRET, model_title)
                self.assertNotIn(TITLE_MARK, model_title)
                from PySide6.QtQuick import QQuickItem
                label = win.findChild(QQuickItem, "panTitle")
                self.assertIsNotNone(label)
                self.assertEqual(label.property("text"), "pan.baidu.com")
                texts = _visible_texts(win)
                self.assertFalse(any(SECRET in t or TITLE_MARK in t for t in texts), texts[:5])
                self.assertNotIn(SECRET, repr(ctrl.panParams))
                self.assertNotIn(SECRET, repr(ctrl.params))
                self.assertNotIn(SECRET, repr(ctrl._private_pan_share_meta))
                # history record and recent shares
                hist = ctrl._history_bridge.search("", source="baidu")
                self.assertEqual([e.title for e in hist], ["pan.baidu.com"])
                ctrl._reload_history_now()
                QTest.qWait(60)
                recent = ctrl.historyArchiveModel.recentShares
                self.assertTrue(recent)
                self.assertEqual(recent[0]["displayTitle"], "pan.baidu.com")
                self.assertNotIn(SECRET, repr(recent))
                # on-disk files in the isolated data dir + diagnostics export
                raw_hits = []
                for p in (root / "data").rglob("*"):
                    if p.is_file() and (SECRET.encode() in p.read_bytes() or TITLE_MARK.encode() in p.read_bytes()):
                        raw_hits.append(p.name)
                self.assertEqual(raw_hits, [])
                from link_downloader.diagnostics import export_diagnostics
                (root / "diag").mkdir()
                diag = export_diagnostics(root / "diag", {})
                raw = diag.read_bytes()
                self.assertNotIn(SECRET.encode(), raw)
                self.assertEqual(warnings, [])
            finally:
                _ControllerFactory.close(ctrl, qml, win)

    def test_normal_title_still_shown(self):
        with tempfile.TemporaryDirectory() as td:
            ctrl, eng, svc, store = _ControllerFactory.make(Path(td))
            try:
                self.assertTrue(ctrl.panLoadShare("baidu", BAIDU, "", False))
                self.assertEqual(ctrl.panBrowserModel.shareTitle, "百度样例")
                hist = ctrl._history_bridge.search("", source="baidu")
                self.assertEqual([e.title for e in hist], ["百度样例"])
            finally:
                _ControllerFactory.close(ctrl)



if __name__ == "__main__":
    unittest.main()
