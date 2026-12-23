"""Contract regression gates for the QML next_ui workbench (review T-01..T-04, M-01..M-06)."""

from __future__ import annotations

import ast
import base64
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

ROOT_DIR = Path(__file__).resolve().parents[1]
import sys

if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tests import pan_detect_sim  # test-only: real engine detect echo shape
from link_downloader import (
    douyin_gallery,
    instagram_gallery,
    kuaishou_gallery,
    x_gallery,
    xiaohongshu_gallery,
)
from link_downloader.download_job import DownloadJob
from link_downloader.history_bridge import HistoryBridge
from link_downloader.next_ui.controller import RealStageController
from link_downloader.next_ui.image_provider import StageImageProvider
from link_downloader.next_ui.models import HistoryArchiveModel, PanBrowserModel
from link_downloader.next_ui.preview_bridge import PreviewBridge
from link_downloader.next_ui.share_scanner import ShareScanner, directory_entries
from link_downloader.settings import SettingsStore
from link_downloader.video_queue import VideoQueue
from scripts import build_portable


class _NoopWorker(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.active = False

    def start(self, task, on_progress, on_done):
        self.active = True

    def cancel(self):
        self.active = False


class _ManualJob(QObject):
    metadata_ready = Signal(dict)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.started: list[tuple[str, str, bool]] = []
        self.request: dict = {}
        self.cancelled = False
        self.deleted = False

    def start(self, op: str, url: str, *, preview: bool = False) -> None:
        self.started.append((op, url, bool(preview)))
        self.request = {"operation": op, "url": url}
        if preview:
            self.request["preview"] = True

    def cancel(self) -> None:
        self.cancelled = True

    def deleteLater(self) -> None:  # type: ignore[override]
        self.deleted = True
        super().deleteLater()


class _PreviewGateJob(_ManualJob):
    """Strictly mirrors worker.py:719: metadata/RGBA only when preview is True."""

    metadata_frames: int = 0

    def start(self, op: str, url: str, *, preview: bool = False) -> None:
        super().start(op, url, preview=preview)
        if op != "inspect":
            return
        if self.request.get("preview") is True:
            self.metadata_frames += 1
            self.metadata_ready.emit(
                {
                    "title": "门禁封面样片",
                    "platform": "GateVideo",
                    "author": "GateAuthor",
                    "duration_ms": 42000,
                    "heights": [1080],
                    "cover_key": "cov-gate-1",
                }
            )
            img = QImage(8, 8, QImage.Format.Format_RGBA8888)
            img.fill(QColor(210, 40, 120, 255))
            raw = base64.b64encode(bytes(img.constBits())).decode("ascii")
            self.completed.emit({"kind": "result", "width": 8, "height": 8, "rgba": raw})
        else:
            self.completed.emit({"kind": "result", "title": "无预览元数据"})


class _SyncDoorEngine:
    """PanEngine-like stub whose request may call back synchronously."""

    def __init__(self, handler):
        self.handler = handler
        self.cancelled: list[int] = []
        self.next_id = 1

    def request(self, method: str, params=None, callback=None):
        rid = self.next_id
        self.next_id += 1
        replied = self.handler(method, params or {}, callback, rid)
        if not replied and callback is not None:
            self._pending = (rid, callback)
        return rid

    def cancel(self, request_id: int) -> None:
        self.cancelled.append(request_id)


def _extract_engine_request_keys(path: Path) -> dict[str, set[tuple[str, ...]]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    parents: dict[ast.AST, ast.AST] = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent

    def enclosing_function(node: ast.AST):
        cur = parents.get(node)
        while cur is not None:
            if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return cur
            cur = parents.get(cur)
        return None

    # Assignments of simple dict keys per function (and module-level).
    scope_assigns: dict[ast.AST | None, dict[str, list[tuple[str, ...]]]] = {}

    def dict_keys(node: ast.AST, func: ast.AST | None, seen: set[str] | None = None) -> tuple[str, ...]:
        seen = seen or set()
        if isinstance(node, ast.Dict):
            return tuple(
                str(k.value)
                for k in node.keys
                if isinstance(k, ast.Constant) and isinstance(k.value, str)
            )
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "dict":
            keys: list[str] = []
            for sub in node.args:
                keys.extend(dict_keys(sub, func, seen))
            for kw in node.keywords:
                if kw.arg:
                    keys.append(kw.arg)
            return tuple(dict.fromkeys(keys))
        if isinstance(node, ast.Name):
            seen_key = f"{id(func)}:{node.id}"
            if seen_key in seen:
                return ()
            seen.add(seen_key)
            # Prefer local function assignment, then module-level.
            for scope in (func, None):
                values = scope_assigns.get(scope, {}).get(node.id) or []
                if values:
                    keys: list[str] = []
                    for item in values:
                        keys.extend(item)
                    return tuple(dict.fromkeys(keys))
            # If it is a function parameter, resolve through call sites.
            if isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
                param_names = [a.arg for a in func.args.args]
                if node.id in param_names:
                    idx = param_names.index(node.id) - (1 if func.args.args and func.args.args[0].arg == "self" else 0)
                    if idx >= 0:
                        keys = []
                        for cand in ast.walk(tree):
                            if not isinstance(cand, ast.Call):
                                continue
                            fname = None
                            if isinstance(cand.func, ast.Attribute):
                                fname = cand.func.attr
                            elif isinstance(cand.func, ast.Name):
                                fname = cand.func.id
                            if fname != func.name or idx >= len(cand.args):
                                continue
                            caller = enclosing_function(cand)
                            keys.extend(dict_keys(cand.args[idx], caller, set(seen)))
                        if keys:
                            return tuple(dict.fromkeys(keys))
            return ()
        return ()

    # First pass: collect dict literal assignments in every scope.
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            func = enclosing_function(node)
            for target in node.targets:
                if isinstance(target, ast.Name) and isinstance(node.value, (ast.Dict, ast.Call)):
                    keys = dict_keys(node.value, func)
                    if keys:
                        scope_assigns.setdefault(func, {}).setdefault(target.id, []).append(keys)

    found: dict[str, set[tuple[str, ...]]] = {}

    def is_engine_request(call: ast.Call) -> bool:
        func = call.func
        if not isinstance(func, ast.Attribute) or func.attr != "request":
            return False
        value = func.value
        return (
            isinstance(value, ast.Attribute)
            and isinstance(value.value, ast.Name)
            and value.value.id == "self"
            and value.attr in {"_engine", "engine"}
        )

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not is_engine_request(node):
            continue
        if not node.args:
            continue
        method_arg = node.args[0]
        if not (isinstance(method_arg, ast.Constant) and isinstance(method_arg.value, str)):
            continue
        method = method_arg.value
        params_node = node.args[1] if len(node.args) > 1 else None
        if params_node is None:
            params_node = next((kw.value for kw in node.keywords if kw.arg == "params"), None)
        keys = dict_keys(params_node, enclosing_function(node)) if params_node is not None else ()
        found.setdefault(method, set()).add(keys)
    return found


class TestNextUiContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def _controller(self, tmp: Path, **kwargs):
        data_dir = tmp / "appdata"
        dl_dir = tmp / "downloads"
        data_dir.mkdir(parents=True, exist_ok=True)
        dl_dir.mkdir(parents=True, exist_ok=True)
        store = SettingsStore(data_dir / "settings.json")
        store.set("default_download_dir", str(dl_dir))
        store.set("video_download_dir", str(dl_dir))
        worker = _NoopWorker()
        vq = VideoQueue(data_dir, worker=worker, web_worker=worker)
        hb = HistoryBridge(data_dir / "history.sqlite3")
        ctrl = RealStageController(
            data_dir=data_dir,
            settings_store=store,
            video_queue=vq,
            history_bridge=hb,
            start_engine=False,
            **kwargs,
        )
        return ctrl, vq

    # ---- §6.1 AST contract parity -------------------------------------
    def test_ast_engine_request_contract_parity(self) -> None:
        controller = _extract_engine_request_keys(ROOT_DIR / "link_downloader" / "next_ui" / "controller.py")
        pan_page = _extract_engine_request_keys(ROOT_DIR / "link_downloader" / "pan_page.py")
        shared = set(controller) & set(pan_page)
        self.assertTrue(
            {"addShareTasks", "openShare", "listDir", "closeShare"}.issubset(shared),
            f"common methods missing: {sorted(shared)}",
        )
        for method in sorted(shared):
            self.assertEqual(
                {frozenset(keys) for keys in controller[method]},
                {frozenset(keys) for keys in pan_page[method]},
                f"{method} parameter keys drifted between next_ui and pan_page",
            )

    # ---- §6.2 Gallery URL construction --------------------------------
    def test_gallery_entries_url_construction_for_all_five_sites(self) -> None:
        sites = [
            (
                "douyin",
                douyin_gallery,
                "https://www.douyin.com/note/7300000000000000000",
                [
                    {"index": 1, "title": "图 1", "media_kind": "image", "selection": "image.1.aaaaaaaaaaaaaaaa"},
                    {"index": 2, "title": "实况 2", "media_kind": "live", "selection": "live.2.bbbbbbbbbbbbbbbb"},
                ],
            ),
            (
                "kuaishou",
                kuaishou_gallery,
                "https://www.kuaishou.com/short-video/3xabc1234567",
                [
                    {"index": 1, "title": "图 1", "media_kind": "image", "selection": "image.1.aaaaaaaaaaaaaaaa"},
                    {"index": 2, "title": "音乐", "media_kind": "audio", "selection": "audio.3.cccccccccccccccc"},
                ],
            ),
            (
                "instagram",
                instagram_gallery,
                "https://www.instagram.com/p/CxYz12345/",
                [
                    {"index": 1, "title": "Photo", "media_kind": "image", "selection": "image.1.aaaaaaaaaaaaaaaa"},
                    {"index": 2, "title": "Clip", "media_kind": "video", "selection": "video.2.bbbbbbbbbbbbbbbb"},
                ],
            ),
            (
                "x",
                x_gallery,
                "https://x.com/user/status/1234567890",
                [
                    {"index": 1, "title": "Photo", "media_kind": "image", "selection": "image.1.aaaaaaaaaaaaaaaa"},
                    {"index": 2, "title": "Clip", "media_kind": "video", "selection": "video.2.bbbbbbbbbbbbbbbb"},
                ],
            ),
            (
                "xiaohongshu",
                xiaohongshu_gallery,
                "https://www.xiaohongshu.com/explore/65aabbccdd11223344556677",
                [
                    {"index": 1, "title": "图 1", "media_kind": "image", "selection": "image.1.aaaaaaaaaaaaaaaa"},
                    {"index": 2, "title": "实况 2", "media_kind": "live", "selection": "live.2.bbbbbbbbbbbbbbbb"},
                ],
            ),
        ]
        for site, module, canonical, entries in sites:
            with self.subTest(site=site), tempfile.TemporaryDirectory() as td:
                for entry in entries:
                    self.assertEqual(set(entry), {"index", "title", "media_kind", "selection"})
                    self.assertNotIn("url", entry)
                ctrl, vq = self._controller(Path(td))
                try:
                    ek = f"e:gallery-{site}"
                    ctrl._private_urls[ek] = canonical
                    ctrl._parsed_model.load_entries(
                        [
                            {
                                "entryKey": ek,
                                "line": 1,
                                "source": "video",
                                "displayHost": site,
                                "title": f"{site} 图集",
                                "status": "ready",
                                "statusLevel": "success",
                                "canEnqueue": True,
                                "coverState": "empty",
                            }
                        ],
                        selected_key=ek,
                    )
                    ctrl._on_preview_list(
                        ek,
                        "gallery",
                        {
                            "title": f"{site} 图集",
                            "gallery_site": site,
                            "canonical_url": canonical,
                            "entries": entries,
                        },
                    )
                    row = ctrl._parsed_model.get_entry(ek)
                    self.assertEqual(row["mode"], "gallery")
                    self.assertEqual(len(row["subItems"]), len(entries))
                    for item in row["subItems"]:
                        self.assertTrue(item["selectable"])
                        self.assertTrue(item["checked"])
                    self.assertEqual(ctrl._private_sub_ops[ek], f"download_{site}_media")
                    urls = ctrl._private_sub_urls[ek]
                    self.assertEqual(len(urls), len(entries))
                    for url in urls.values():
                        self.assertIn("#media=", url)
                        module._selection_request(url)
                    self.assertTrue(ctrl.enqueueEntry(ek))
                    self.assertEqual(len(vq.tasks), len(entries))
                    for task in vq.tasks.values():
                        self.assertEqual(task["operation"], f"download_{site}_media")
                        module._selection_request(task["url"])
                finally:
                    ctrl.shutdown()

    def test_gallery_invalid_selection_is_not_selectable_or_enqueueable(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ctrl, vq = self._controller(Path(td))
            try:
                ek = "e:gallery-invalid"
                canonical = "https://www.douyin.com/note/7300000000000000000"
                ctrl._private_urls[ek] = canonical
                ctrl._parsed_model.load_entries(
                    [
                        {
                            "entryKey": ek,
                            "line": 1,
                            "source": "video",
                            "displayHost": "www.douyin.com",
                            "title": "坏图集",
                            "status": "ready",
                            "canEnqueue": True,
                        }
                    ],
                    selected_key=ek,
                )
                ctrl._on_preview_list(
                    ek,
                    "gallery",
                    {
                        "gallery_site": "douyin",
                        "canonical_url": canonical,
                        "entries": [
                            {"index": 1, "title": "缺字段", "media_kind": "image"},
                            {"index": 2, "title": "非法值", "media_kind": "image", "selection": "image.2.NOTHEX"},
                        ],
                    },
                )
                row = ctrl._parsed_model.get_entry(ek)
                self.assertEqual(len(row["subItems"]), 2)
                for item in row["subItems"]:
                    self.assertFalse(item["selectable"])
                    self.assertFalse(item["checked"])
                    self.assertEqual(item["state"], "failed")
                self.assertEqual(ctrl._private_sub_urls.get(ek), {})
                self.assertFalse(ctrl.enqueueEntry(ek))
                self.assertEqual(len(vq.tasks), 0)
            finally:
                ctrl.shutdown()

    # ---- §6.3 QML import whitelist ------------------------------------
    def test_qml_imports_are_in_build_portable_whitelist(self) -> None:
        qml_dir = ROOT_DIR / "link_downloader" / "next_ui" / "qml"
        files = sorted(qml_dir.glob("*.qml"))
        self.assertTrue(files)
        import_re = re.compile(r"^\s*import\s+([A-Za-z_][\w.]*)")
        seen: set[str] = set()
        for path in files:
            for line in path.read_text(encoding="utf-8").splitlines():
                match = import_re.match(line)
                if not match:
                    continue
                module = match.group(1)
                seen.add(module)
                parts = module.split(".")
                allowed = parts[0] in build_portable.NEXT_UI_QML_TOP_KEEP
                if allowed and len(parts) > 1:
                    if parts[0] == "QtQuick":
                        allowed = parts[1] in build_portable.NEXT_UI_QTQUICK_KEEP
                    elif parts[0] == "QtQml":
                        allowed = False
                if allowed and len(parts) > 2:
                    if parts[0] == "QtQuick" and parts[1] == "Controls":
                        allowed = parts[2] in build_portable.NEXT_UI_CONTROLS_KEEP
                    else:
                        allowed = False
                if allowed and len(parts) > 3:
                    allowed = False
                self.assertTrue(allowed, f"{path.name}: import {module} is outside NEXT_UI whitelist")
        self.assertIn("QtQuick", seen)

    def test_posterstage_uses_loader_and_bounded_filmstrip(self) -> None:
        text = (ROOT_DIR / "link_downloader" / "next_ui" / "qml" / "PosterStage.qml").read_text(encoding="utf-8")
        self.assertNotIn("Repeater {\n                    model: parsedModel", text)
        self.assertNotIn("model: stage.historyArchiveModel\n", text)
        self.assertIn("sourceComponent: heroDetailComponent", text)
        self.assertIn("model: stage.historyArchiveModel.recentEntries", text)

    # ---- §6.4 preview=True gate ---------------------------------------
    def test_download_job_preview_opt_in_sets_request_flag(self) -> None:
        with patch("PySide6.QtCore.QProcess.start"):
            job_on = DownloadJob()
            job_on.start("inspect", "https://example.org/watch?v=alpha1", preview=True)
            self.assertIs(job_on.request.get("preview"), True)
            self.assertEqual(job_on.request["operation"], "inspect")
            job_off = DownloadJob()
            job_off.start("inspect", "https://example.org/watch?v=alpha1")
            self.assertNotIn("preview", job_off.request)
            for job in (job_on, job_off):
                job.active = False
                job.request = None
                job.deleteLater()

    def test_preview_true_gate_reaches_cover_and_stage_image_provider(self) -> None:
        jobs: list[_PreviewGateJob] = []

        def _factory(parent):
            job = _PreviewGateJob(parent)
            jobs.append(job)
            return job

        with tempfile.TemporaryDirectory() as td:
            provider = StageImageProvider()
            ctrl, _vq = self._controller(
                Path(td),
                job_factory=_factory,
                image_provider=provider,
                enable_preview_jobs=True,
            )
            covers: list[tuple[str, str, object]] = []
            ctrl._preview_bridge.coverReady.connect(lambda ek, ck, img: covers.append((ek, ck, img)))
            try:
                ctrl.submitMixedText("https://example.org/watch?v=previewgate")
                self.assertEqual(len(jobs), 1)
                job = jobs[0]
                self.assertEqual(job.request.get("preview"), True)
                self.assertEqual(job.metadata_frames, 1)
                self.assertEqual(len(covers), 1)
                ek, cover_key, img = covers[0]
                self.assertEqual(cover_key, "cov-gate-1")
                self.assertEqual((img.width(), img.height()), (8, 8))
                row = ctrl._parsed_model.get_entry(ek)
                self.assertEqual(row["coverState"], "ready")
                self.assertEqual(row["coverKey"], "cov-gate-1")
                self.assertEqual(ctrl.ambientPalette["source"], "cover")
                got = provider.requestImage("cover/cov-gate-1", None, QImage(16, 16, QImage.Format.Format_ARGB32).size())
                self.assertEqual((got.width(), got.height()), (8, 8))
                # Negative control: without preview=True the same worker gate emits no metadata.
                plain = _PreviewGateJob()
                plain.start("inspect", "https://example.org/watch?v=plain")
                self.assertEqual(plain.metadata_frames, 0)
            finally:
                ctrl.shutdown()

    def test_cover_state_leaves_loading_on_missing_pixels_error_and_timeout(self) -> None:
        jobs: list[_ManualJob] = []

        def _factory(parent):
            job = _ManualJob(parent)
            jobs.append(job)
            return job

        with tempfile.TemporaryDirectory() as td:
            ctrl, _vq = self._controller(Path(td), job_factory=_factory, enable_preview_jobs=True)
            try:
                ctrl.submitMixedText("https://example.org/watch?v=nopixels")
                ek1 = ctrl.selectedEntryKey
                jobs[0].metadata_ready.emit(
                    {"title": "无像素", "platform": "ExampleVideo", "duration_ms": 1000, "cover_key": "cov-none"}
                )
                self.assertEqual(ctrl._parsed_model.get_entry(ek1)["coverState"], "loading")
                jobs[0].completed.emit({"kind": "result"})
                self.assertEqual(ctrl._parsed_model.get_entry(ek1)["coverState"], "empty")

                ctrl.submitMixedText("https://example.org/watch?v=errorjob")
                ek2 = ctrl.selectedEntryKey
                jobs[1].metadata_ready.emit(
                    {"title": "出错", "platform": "ExampleVideo", "duration_ms": 1000, "cover_key": "cov-err"}
                )
                self.assertEqual(ctrl._parsed_model.get_entry(ek2)["coverState"], "loading")
                jobs[1].completed.emit({"kind": "error", "text": "网络失败"})
                row2 = ctrl._parsed_model.get_entry(ek2)
                self.assertEqual(row2["coverState"], "error")
                self.assertEqual(row2["status"], "failed")

                # Timeout path emits coverFailed and clears the pending cover.
                bridge = PreviewBridge(self._app)
                to_jobs: list[_ManualJob] = []
                bridge._job_factory = lambda parent: (to_jobs.append(_ManualJob(parent)) or to_jobs[-1])
                failed: list[tuple[str, str]] = []
                bridge.coverFailed.connect(lambda ek, ck: failed.append((ek, ck)))
                bridge.start_inspect("e:to", "https://example.org/watch?v=to")
                to_job = to_jobs[0]
                to_job.metadata_ready.emit(
                    {"title": "超时", "platform": "ExampleVideo", "duration_ms": 1000, "cover_key": "cov-to"}
                )
                self.assertIn("cov-to", bridge._pending_covers)
                bridge._expire_cover("cov-to", to_job)
                self.assertNotIn("cov-to", bridge._pending_covers)
                self.assertEqual(failed, [("e:to", "cov-to")])
                self.assertTrue(to_job.cancelled)
            finally:
                ctrl.shutdown()

    # ---- M-02 stale job race ------------------------------------------
    def test_preview_bridge_drops_stale_job_completion(self) -> None:
        jobs: list[_ManualJob] = []
        bridge = PreviewBridge(self._app)
        bridge._job_factory = lambda parent: (jobs.append(_ManualJob(parent)) or jobs[-1])
        metas: list[tuple[str, str]] = []
        lists: list[tuple[str, str]] = []
        covers: list[tuple[str, str]] = []
        bridge.metadataReady.connect(lambda ek, frame: metas.append((ek, str(frame.get("title")))))
        bridge.listReady.connect(lambda ek, mode, frame: lists.append((ek, mode)))
        bridge.coverReady.connect(lambda ek, ck, img: covers.append((ek, ck)))

        bridge.start_inspect("e:1", "https://example.org/watch?v=old")
        old_job = jobs[0]
        bridge.start_inspect("e:1", "https://example.org/watch?v=new")
        new_job = jobs[1]
        self.assertTrue(old_job.cancelled)
        self.assertIs(bridge._active_jobs.get("e:1"), new_job)

        # The cancelled job finishes late: no signal, no cache write, deleteLater only.
        old_job.metadata_ready.emit({"title": "旧结果", "cover_key": "cov-old"})
        old_job.completed.emit({"kind": "result", "title": "旧结果"})
        self.assertEqual(metas, [])
        self.assertEqual(lists, [])
        self.assertEqual(covers, [])
        self.assertEqual(dict(bridge._images), {})
        self.assertTrue(old_job.deleted)
        self.assertIs(bridge._active_jobs.get("e:1"), new_job)

        # The current job still delivers normally.
        new_job.metadata_ready.emit({"title": "新结果", "cover_key": ""})
        new_job.completed.emit({"kind": "result", "title": "新结果"})
        self.assertEqual(metas[0], ("e:1", "新结果"))
        self.assertFalse(any(title == "旧结果" for _ek, title in metas))

        # Different entry keys keep independent tokens.
        bridge.start_inspect("e:2", "https://example.org/watch?v=two")
        job2 = jobs[2]
        job2.metadata_ready.emit({"title": "第二条", "cover_key": ""})
        self.assertIn(("e:2", "第二条"), metas)
        self.assertEqual(bridge._active_jobs.get("e:1"), None)
        self.assertIs(bridge._active_jobs.get("e:2"), job2)

    # ---- M-01 ShareScanner (R-01 / R-03) ------------------------------
    def test_list_dir_result_adapter_accepts_real_arrays_and_rejects_malformed(self) -> None:
        entries = [{"id": "f1", "name": "a.mp4", "isDir": False, "size": 3}]
        self.assertEqual(directory_entries([]), [])
        self.assertEqual(directory_entries(entries), entries)
        # Legacy object envelope is tolerated, but malformed shapes are failures.
        self.assertEqual(directory_entries({"entries": entries}), entries)
        self.assertEqual(directory_entries({"entries": []}), [])
        for bad in (
            None, "oops", 123, {}, {"entries": None}, {"entries": "oops"},
            [{"id": "f1"}], [{"id": "f1", "name": "x", "isDir": "no"}], ["x"],
        ):
            self.assertIsNone(directory_entries(bad), f"malformed result should be rejected: {bad!r}")

    def test_share_scanner_empty_directory_is_valid_and_failures_are_unread(self) -> None:
        class AsyncEngine:
            def __init__(self):
                self.calls: list[tuple[str, dict, object]] = []

            def request(self, method, params=None, callback=None):
                self.calls.append((method, dict(params or {}), callback))
                return len(self.calls)

            def cancel(self, request_id):
                pass

        eng = AsyncEngine()
        scanner = ShareScanner(eng)
        scanner.start("sid", [{"id": "d0", "name": "空目录", "isDir": True}])
        self.assertEqual(scanner.unread_dirs, 0)
        self.assertEqual(len(eng.calls), 1)
        method, params, callback = eng.calls[0]
        self.assertEqual(method, "listDir")
        self.assertEqual(params, {"sessionId": "sid", "dirId": "d0"})
        # Real engine listDir returns a JSON array; [] is a legal empty folder.
        callback([], "")
        self.assertEqual(scanner.unread_dirs, 0)
        self.assertEqual(scanner.scanned_dirs, 2)
        self.assertEqual(scanner.scan_state, "done")
        self.assertFalse(scanner.scanning)

        # Non-empty array response populates files.
        scanner.reset()
        scanner.start("sid", [{"id": "d_file", "name": "文件目录", "isDir": True}])
        eng.calls[-1][2]([{"id": "f1", "name": "a.mp4", "isDir": False, "size": 3}], "")
        self.assertEqual(scanner.unread_dirs, 0)
        self.assertEqual(scanner.scanned_dirs, 2)
        self.assertEqual([e["name"] for e, _rel in scanner._index.files], ["a.mp4"])

        # Read failure is recorded as unread.
        scanner.reset()
        scanner.start("sid", [{"id": "d_err", "name": "坏目录", "isDir": True}])
        eng.calls[-1][2](None, "网络抖动")
        self.assertEqual(scanner.unread_dirs, 1)
        self.assertEqual(scanner.scan_state, "partial")
        self.assertFalse(scanner.scanning)

        # Malformed responses (including an object with non-list entries or a
        # list with invalid entries) are failures, not a legal empty folder.
        for bad in ({"entries": None}, "bad-response", [{"id": "only-id"}]):
            scanner.reset()
            scanner.start("sid", [{"id": "d_bad", "name": "异常目录", "isDir": True}])
            eng.calls[-1][2](bad, "")
            self.assertEqual(scanner.unread_dirs, 1, f"malformed {bad!r} should be unread")

    def test_share_scanner_synchronous_callback_tracks_request_id_and_token(self) -> None:
        class MixedEngine:
            def __init__(self):
                self.calls: list[tuple[str, dict]] = []
                self.cancelled: list[int] = []
                self.deferred = None

            def request(self, method, params=None, callback=None):
                self.calls.append((method, dict(params or {})))
                if params.get("dirId") == "d1":
                    callback([], "")
                    return 21
                self.deferred = callback
                return 22

            def cancel(self, request_id):
                self.cancelled.append(request_id)

        eng = MixedEngine()
        scanner = ShareScanner(eng)
        scanner.start("sid", [{"id": "d1", "name": "一", "isDir": True}, {"id": "d2", "name": "二", "isDir": True}])
        self.assertTrue(scanner.scanning)
        self.assertEqual([p["dirId"] for _m, p in eng.calls], ["d1", "d2"])
        # The synchronous first callback must not clobber the newer in-flight id.
        self.assertEqual(scanner._request_id, 22)
        old_cb = eng.deferred
        scanner.stop()
        self.assertEqual(eng.cancelled, [22])
        self.assertEqual(scanner._request_id, 0)
        # The in-flight directory was kept for resume; late callback is ignored.
        old_cb([{"id": "late", "name": "late.mp4", "isDir": False, "size": 1}], "")
        self.assertEqual(scanner.unread_dirs, 0)
        self.assertEqual(scanner._index.files, [])
        self.assertTrue(scanner.stopped)

        scanner.resume()
        self.assertEqual([p["dirId"] for _m, p in eng.calls], ["d1", "d2", "d2"])
        new_cb = eng.deferred
        self.assertIsNot(new_cb, old_cb)
        new_cb([{"id": "f2", "name": "two.mp4", "isDir": False, "size": 2}], "")
        self.assertEqual(scanner.scan_state, "done")
        self.assertEqual([e["name"] for e, _rel in scanner._index.files], ["two.mp4"])
        self.assertEqual(scanner.scanned_dirs, 3)
        self.assertEqual(scanner._request_id, 0)

        # A fully synchronous chain returns cleanly to done with no stale id.
        class SyncEngine:
            def __init__(self):
                self.cancelled = []

            def request(self, method, params=None, callback=None):
                callback([], "")
                return 77

            def cancel(self, request_id):
                self.cancelled.append(request_id)

        sync = SyncEngine()
        sc2 = ShareScanner(sync)
        sc2.start("sid", [{"id": "d0", "name": "空", "isDir": True}])
        self.assertEqual(sc2.scan_state, "done")
        self.assertEqual(sc2._request_id, 0)
        self.assertEqual(sc2.unread_dirs, 0)

    def test_share_scanner_stop_resume_reissues_inflight_and_ignores_late_reply(self) -> None:
        class DeferredEngine:
            def __init__(self):
                self.calls: list[tuple[dict, object]] = []
                self.cancelled: list[int] = []

            def request(self, method, params=None, callback=None):
                self.calls.append((dict(params or {}), callback))
                return len(self.calls)

            def cancel(self, request_id):
                self.cancelled.append(request_id)

        # Stop while the only directory is in flight: resume retries it.
        eng = DeferredEngine()
        scanner = ShareScanner(eng)
        scanner.start("sid", [{"id": "d0", "name": "首目录", "isDir": True}])
        scanner.stop()
        self.assertEqual(scanner.scan_state, "stopped")
        self.assertEqual(scanner.scanned_dirs, 1)
        late_cb = eng.calls[0][1]
        scanner.resume()
        self.assertEqual([p["dirId"] for p, _cb in eng.calls], ["d0", "d0"])
        new_cb = eng.calls[1][1]
        late_cb([{"id": "late", "name": "late.mp4", "isDir": False, "size": 1}], "")
        self.assertEqual(scanner._index.files, [])
        self.assertTrue(scanner.scanning)
        new_cb([{"id": "f0", "name": "ok.mp4", "isDir": False, "size": 2}], "")
        self.assertEqual(scanner.scan_state, "done")
        self.assertEqual([e["name"] for e, _rel in scanner._index.files], ["ok.mp4"])
        self.assertEqual(scanner.scanned_dirs, 2)
        self.assertEqual(scanner.unread_dirs, 0)

        # Stop during a middle directory; resume replays it and continues.
        eng2 = DeferredEngine()
        scanner2 = ShareScanner(eng2)
        scanner2.start("sid", [
            {"id": "d0", "name": "一", "isDir": True},
            {"id": "d1", "name": "二", "isDir": True},
            {"id": "d2", "name": "三", "isDir": True},
        ])
        eng2.calls[0][1]([], "")
        self.assertEqual([p["dirId"] for p, _cb in eng2.calls], ["d0", "d1"])
        old_d1 = eng2.calls[1][1]
        old_req_id = 2
        scanner2.stop()
        self.assertIn(old_req_id, eng2.cancelled)
        self.assertEqual(scanner2.scan_state, "stopped")
        scanner2.resume()
        self.assertEqual([p["dirId"] for p, _cb in eng2.calls], ["d0", "d1", "d1"])
        new_d1 = eng2.calls[2][1]
        old_d1([{"id": "late2", "name": "late2.mp4", "isDir": False, "size": 1}], "")
        self.assertEqual(scanner2._index.files, [])
        new_d1([{"id": "fd1", "name": "d1.mp4", "isDir": False, "size": 2}], "")
        self.assertEqual([p["dirId"] for p, _cb in eng2.calls], ["d0", "d1", "d1", "d2"])
        eng2.calls[3][1]([{"id": "fd2", "name": "d2.mp4", "isDir": False, "size": 3}], "")
        self.assertEqual(scanner2.scan_state, "done")
        self.assertEqual(scanner2.unread_dirs, 0)
        self.assertEqual(scanner2.scanned_dirs, 4)
        self.assertEqual(sorted(e["name"] for e, _rel in scanner2._index.files), ["d1.mp4", "d2.mp4"])

    # ---- M-03 LRU cache ----------------------------------------------
    def test_stage_image_provider_evicts_oldest_beyond_32(self) -> None:
        provider = StageImageProvider()
        base = QImage(8, 8, QImage.Format.Format_ARGB32)
        base.fill(QColor(20, 40, 60, 255))
        for i in range(33):
            provider.put_image(f"key-{i}", base)
        size = QImage(16, 16, QImage.Format.Format_ARGB32).size()
        miss = provider.requestImage("cover/key-0", None, size)
        self.assertNotEqual((miss.width(), miss.height()), (8, 8))
        for i in range(1, 33):
            hit = provider.requestImage(f"cover/key-{i}", None, size)
            self.assertEqual((hit.width(), hit.height()), (8, 8), f"key-{i} should remain cached")

        # Reads refresh LRU order: with a 4-entry cache, accessing a keeps it.
        small = StageImageProvider(max_covers=4)
        for key in ("a", "b", "c", "d"):
            small.put_image(key, base)
        small.requestImage("cover/a", None, size)
        small.put_image("e", base)
        kept = small.requestImage("cover/a", None, size)
        evicted = small.requestImage("cover/b", None, size)
        self.assertEqual((kept.width(), kept.height()), (8, 8))
        self.assertNotEqual((evicted.width(), evicted.height()), (8, 8))

    # ---- R-01 controller listDir response handling --------------------
    def test_controller_list_dir_accepts_real_arrays_and_rejects_malformed(self) -> None:
        responses = {
            "d1": [{"id": "f1", "name": "a.mp4", "isDir": False, "size": 3}],
            "d2": [],
            "d3": "bad-response",
        }

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({
                    "sessionId": "sid-list",
                    "title": "数组响应",
                    "entries": [
                        {"id": "d1", "name": "一", "isDir": True},
                        {"id": "d2", "name": "二", "isDir": True},
                        {"id": "d3", "name": "三", "isDir": True},
                    ],
                }, "")
                return 1
            if method == "listDir":
                cb(responses[params["dirId"]], "")
                return 2
            cb({}, "")
            return 3

        with tempfile.TemporaryDirectory() as td:
            ctrl, eng, _vq = self._pan_controller(Path(td), rpc)
            toasts: list[tuple[str, str]] = []
            ctrl.toast.connect(lambda text, level: toasts.append((text, level)))
            try:
                ctrl.panLoadShare("mega", "https://mega.nz/folder/testtest", "", False)
                # Non-empty array response opens the folder.
                ctrl.panActivateRow("entry:d1")
                self.assertEqual([r["name"] for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"], ["a.mp4"])
                self.assertEqual(ctrl.panBrowserModel.breadcrumbs[-1]["id"], "d1")
                self.assertEqual([p["dirId"] for m, p in eng.calls if m == "listDir"], ["d1"])
                # Breadcrumb read also accepts a real array response.
                ctrl._pan_crumb_entries.pop("d1", None)
                ctrl.panJumpBreadcrumb(1)
                self.assertEqual([p["dirId"] for m, p in eng.calls if m == "listDir"], ["d1", "d1"])
                self.assertEqual([r["name"] for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"], ["a.mp4"])
                # Empty array opens a legal empty folder.
                ctrl.panJumpBreadcrumb(0)
                ctrl.panActivateRow("entry:d2")
                self.assertEqual(ctrl.panBrowserModel.breadcrumbs[-1]["id"], "d2")
                self.assertEqual([r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"], [])
                # Malformed response keeps the previous folder and reports an error.
                ctrl.panJumpBreadcrumb(0)
                before_toasts = len(toasts)
                ctrl.panActivateRow("entry:d3")
                self.assertEqual(ctrl.panBrowserModel.breadcrumbs[-1]["id"], "")
                self.assertTrue(any("文件夹返回异常" in t for t, _level in toasts[before_toasts:]), toasts)
            finally:
                ctrl.shutdown()

    # ---- T-02 / T-04 pan submit --------------------------------------
    def _pan_controller(self, tmp: Path, rpc):
        class StubEngine(QObject):
            ready = Signal()
            stopped = Signal(str)
            engine_event = Signal(str, object)

            def __init__(self):
                super().__init__()
                self.online = True
                self.closing = False
                self.calls: list[tuple[str, dict]] = []

            def start(self):
                self.online = True
                self.ready.emit()

            def shutdown(self):
                self.online = False
                self.closing = True

            def cancel(self, request_id):
                pass

            def request(self, method, params=None, callback=None):
                p = dict(params or {})
                self.calls.append((method, p))
                if callback is not None:
                    return rpc(method, p, callback)
                return 0

        eng = StubEngine()
        ctrl, vq = self._controller(tmp, pan_engine_obj=eng)
        return ctrl, eng, vq

    def test_pan_submit_payload_and_partial_failure_keeps_remaining_retryable(self) -> None:
        files = [{"id": f"f{i}", "name": f"ep{i:02d}.mp4", "isDir": False, "size": 1024} for i in range(55)]
        state = {"add_calls": 0, "fail_second": True}
        added_ids: list[str] = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "sid-submit", "title": "批量分享", "entries": files}, "")
                return 1
            if method == "addShareTasks":
                state["add_calls"] += 1
                if state["add_calls"] == 2 and state["fail_second"]:
                    cb(None, "网络中断")
                    return 2
                entries = params.get("entries") or []
                # Real engine receipt: TaskView ids are newly generated task ids,
                # never the selected share.Entry ids.
                tasks = [
                    {"id": f"mega:task-{state['add_calls']}-{i}", "name": e["name"], "provider": "mega"}
                    for i, e in enumerate(entries)
                ]
                added_ids.extend(t["id"] for t in tasks)
                cb({"added": tasks, "errors": []}, "")
                return 2
            cb({}, "")
            return 3

        with tempfile.TemporaryDirectory() as td:
            ctrl, eng, _vq = self._pan_controller(Path(td), rpc)
            toasts: list[tuple[str, str]] = []
            ctrl.toast.connect(lambda text, level: toasts.append((text, level)))
            try:
                ctrl.panLoadShare("mega", "https://mega.nz/folder/testtest", "", False)
                opens = [p for m, p in eng.calls if m == "openShare"]
                # The real engine requires the share object produced by detect
                # (not a hand-built provider/url); pwd stays separate.
                expected_link = pan_detect_sim.detect("https://mega.nz/folder/testtest")["shares"][0]
                self.assertEqual(opens[-1], {"link": expected_link, "pwd": ""})
                ctrl.panSelectAllVisible(True)
                self.assertEqual(ctrl.panBrowserModel.selectedCount, 55)
                ctrl.panDownloadSelected()

                add_calls = [p for m, p in eng.calls if m == "addShareTasks"]
                self.assertEqual(len(add_calls), 2)
                self.assertEqual([len(p["entries"]) for p in add_calls], [50, 5])
                for p in add_calls:
                    self.assertEqual(set(p), {"sessionId", "entries", "saveDir"})
                    for entry in p["entries"]:
                        self.assertIsInstance(entry, dict)
                        self.assertIn("id", entry)
                        self.assertIn("name", entry)
                        self.assertIn("isDir", entry)
                self.assertEqual(ctrl._pan_submit_done, 50)
                self.assertEqual(ctrl._pan_submit_total, 55)
                self.assertTrue(all(tid not in {f"f{i}" for i in range(55)} for tid in added_ids))
                # Explicitly-not-submitted path: 50 confirmed and 5 never
                # sent. Assert the EXACT counted phrase with attribution:
                # "50" alone would also match "5" and is not sufficient.
                self.assertTrue(
                    any(
                        level == "error"
                        and "已确认 50 项，剩余 5 项未提交可重试。" in text
                        for text, level in toasts
                    ),
                    toasts,
                )
                # Attribution: the 50 confirmed entries are locked/submitted;
                # the 5 never-sent entries are retryable and not submitted.
                self.assertEqual(
                    sum(1 for r in ctrl.panBrowserModel._all_rows
                        if r.get("rowType") == "file" and r.get("lockState") == "submitted"),
                    50,
                )
                self.assertEqual(
                    sum(1 for r in ctrl.panBrowserModel._all_rows
                        if r.get("rowType") == "file" and r.get("lockState") == "none"),
                    5,
                )
                self.assertEqual(ctrl.panBrowserModel.unknownRowCount, 0)
                self.assertTrue(all(
                    r["lockState"] == "none" and r["selectable"] and r["checked"]
                    for r in ctrl.panBrowserModel._all_rows
                    if r.get("rowType") == "file" and not r.get("locked")
                ))
                self.assertFalse(any("回滚" in text for text, _level in toasts))
                self.assertFalse(ctrl.panBrowserModel.scanning if hasattr(ctrl.panBrowserModel, "scanning") else False)

                rows = ctrl.panBrowserModel._all_rows
                locked = [r for r in rows if r.get("locked")]
                retryable = [r for r in rows if r.get("rowType") == "file" and not r.get("locked")]
                self.assertEqual(len(locked), 50)
                self.assertTrue(all(not r["selectable"] and not r["checked"] for r in locked))
                self.assertEqual(len(retryable), 5)
                self.assertTrue(all(r["selectable"] and r["checked"] for r in retryable))

                # Retry submits only the 5 unconfirmed rows.
                state["fail_second"] = False
                toasts.clear()
                ctrl.panDownloadSelected()
                add_calls = [p for m, p in eng.calls if m == "addShareTasks"]
                self.assertEqual(len(add_calls), 3)
                self.assertEqual(len(add_calls[-1]["entries"]), 5)
                self.assertEqual(ctrl._pan_submit_done, 5)
                self.assertEqual(ctrl._pan_submit_total, 5)
                self.assertEqual(len(ctrl._pan_submit_queue), 0)
                self.assertIn(("已确认提交 5 项网盘任务。", "success"), toasts)
                rows = [r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"]
                self.assertTrue(all(r.get("locked") and not r.get("checked") for r in rows))
            finally:
                ctrl.shutdown()

    def test_pan_submit_partial_receipt_with_task_ids_requires_queue_check(self) -> None:
        files = [{"id": f"p{i}", "name": f"file{i}.bin", "isDir": False, "size": 64} for i in range(3)]
        add_calls: list[dict] = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "sid-partial", "title": "部分回执", "entries": files}, "")
                return 1
            if method == "addShareTasks":
                add_calls.append(dict(params))
                entries = params.get("entries") or []
                # TaskView id is a task id, not an entry id; errors are message strings.
                cb({
                    "added": [{"id": "mega:task-999", "name": entries[0]["name"], "provider": "mega"}],
                    "errors": ["file1.bin：空间不足", "file2.bin：网络错误"],
                }, "")
                return 2
            cb({}, "")
            return 3

        with tempfile.TemporaryDirectory() as td:
            ctrl, eng, _vq = self._pan_controller(Path(td), rpc)
            toasts: list[tuple[str, str]] = []
            ctrl.toast.connect(lambda text, level: toasts.append((text, level)))
            try:
                ctrl.panLoadShare("mega", "https://mega.nz/folder/testtest", "", False)
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                self.assertEqual([e["id"] for e in add_calls[-1]["entries"]], ["p0", "p1", "p2"])
                # Partial receipt cannot be mapped by task id: no row is locked
                # and the count stays at confirmed entry-level submissions.
                self.assertEqual(ctrl._pan_submit_done, 0)
                rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
                self.assertEqual(set(rows), {"p0", "p1", "p2"})
                # A partial receipt cannot be mapped by task id: no row is
                # locked, none stays selected (a blind retry would duplicate),
                # and no row is directly re-selectable. Recovery is explicit:
                # acknowledge the unknown result first.
                for row in rows.values():
                    self.assertFalse(row["locked"])
                    self.assertFalse(row["selectable"])
                    self.assertFalse(row["checked"])
                    self.assertEqual(row["lockState"], "unknown")
                    self.assertIn("结果未知", row["statusText"])
                for entry_id in ("p0", "p1", "p2"):
                    self.assertFalse(ctrl.panBrowserModel.set_row_checked(f"entry:{entry_id}", True))
                before = len([1 for m, _p in eng.calls if m == "addShareTasks"])
                ctrl.panDownloadSelected()
                self.assertEqual(len([1 for m, _p in eng.calls if m == "addShareTasks"]), before)
                self.assertTrue(toasts)
                text, level = toasts[-1]
                self.assertEqual(level, "error")
                # Partial receipt: cannot map task IDs to files; ask the
                # user to check the queue. No claim of "not submitted", and
                # no leaked TaskView ID.
                self.assertIn("无法对应到所选文件", text)
                self.assertIn("请先核对下载队列", text)
                self.assertNotIn("未提交可重试", text)
                self.assertNotIn("mega:task-999", text)
                # Exact three-state counts with attribution: 1 received task,
                # 2 errors, 0 confirmed, 3 UNKNOWN awaiting queue check.
                self.assertIn("本批回执未完整确认（1 个任务、2 条错误）", text)
                self.assertIn("已确认 0 项，3 项待核对", text)
                self.assertEqual(ctrl._pan_submit_done, 0)
                self.assertEqual(ctrl.panBrowserModel.unknownRowCount, 3)
                self.assertEqual(ctrl.panBrowserModel.unknown_entries(), {"p0", "p1", "p2"})
            finally:
                ctrl.shutdown()

    # ---- B-01 / B-02 submission outcome classes and session identity ----
    def test_submit_without_receipt_is_unknown_not_not_submitted(self) -> None:
        files = [{"id": f"A{i}", "name": f"f{i}.bin", "isDir": False, "size": 10} for i in range(2)]
        pending: list = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "session-A", "title": "分享", "entries": files}, "")
                return 1
            if method == "addShareTasks":
                pending.append(cb)
                return 2
            cb({}, "")
            return 3

        with tempfile.TemporaryDirectory() as td:
            ctrl, eng, _vq = self._pan_controller(Path(td), rpc)
            toasts: list[tuple[str, str]] = []
            ctrl.toast.connect(lambda text, level: toasts.append((text, level)))
            try:
                ctrl.panLoadShare("mega", "https://mega.nz/folder/aaaaaaaa", "", False)
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                self.assertEqual(len(pending), 1)
                # The engine dies before answering: pan_engine marks the engine
                # offline and then fails every pending callback, so the result
                # is UNKNOWN while upstream AddBatch persists before it answers.
                eng.online = False
                pending[0](None, "网盘引擎已退出，可以重新连接。")
                eng.online = True
                self.assertEqual(ctrl._pan_submit_done, 0)
                self.assertEqual(ctrl._pan_submit_total, 2)
                rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
                self.assertEqual(set(rows), {"A0", "A1"})
                for row in rows.values():
                    self.assertFalse(row["checked"], "unknown rows must not stay selected")
                    self.assertFalse(row["locked"])
                    self.assertFalse(row["selectable"], "unknown rows must not be re-selected directly")
                    self.assertEqual(row["lockState"], "unknown")
                    self.assertIn("结果未知", row["statusText"])
                self.assertTrue(toasts)
                text, level = toasts[-1]
                self.assertEqual(level, "error")
                self.assertIn("结果未知", text)
                self.assertIn("请先核对下载队列", text)
                self.assertNotIn("未提交可重试", text)
                # Exact unknown count and attribution to the two sent entries.
                self.assertIn("已确认 0 项，2 项待核对", text)
                self.assertEqual(ctrl.panBrowserModel.unknown_entries(), {"A0", "A1"})
                self.assertEqual(ctrl.panBrowserModel.unknownRowCount, 2)
                # No blind retry: the request is not sent again by itself.
                self.assertEqual(len([1 for m, _p in eng.calls if m == "addShareTasks"]), 1)
                # Blind resubmit is blocked first; only after the user
                # explicitly acknowledges the unknown result may rows be
                # re-selected and sent. Still exactly two sends total.
                ctrl.panDownloadSelected()
                self.assertEqual(len([1 for m, _p in eng.calls if m == "addShareTasks"]), 1)
                ctrl.panSetChecked("entry:A0", True)
                ctrl.panSetChecked("entry:A1", True)
                self.assertFalse(rows["A0"]["checked"])
                ctrl.panDownloadSelected()
                self.assertEqual(len([1 for m, _p in eng.calls if m == "addShareTasks"]), 1)
                ctrl.panAcknowledgeUnknown()
                ctrl.panSetChecked("entry:A0", True)
                ctrl.panSetChecked("entry:A1", True)
                ctrl.panDownloadSelected()
                self.assertEqual(len([1 for m, _p in eng.calls if m == "addShareTasks"]), 2)
            finally:
                ctrl.shutdown()

    def test_partial_receipt_keeps_unsent_rows_retryable_and_sent_rows_unknown(self) -> None:
        files = [{"id": f"P{i}", "name": f"p{i}.bin", "isDir": False, "size": 10} for i in range(3)]
        pending: list = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "session-P", "title": "分享", "entries": files}, "")
                return 1
            if method == "addShareTasks":
                pending.append(cb)
                return 2
            cb({}, "")
            return 3

        with tempfile.TemporaryDirectory() as td:
            ctrl, eng, _vq = self._pan_controller(Path(td), rpc)
            toasts: list[tuple[str, str]] = []
            ctrl.toast.connect(lambda text, level: toasts.append((text, level)))
            try:
                ctrl.panLoadShare("mega", "https://mega.nz/folder/pppppppp", "", False)
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                pending[0]({"added": [{"id": "mega:task-1", "name": "p0.bin"}], "errors": ["p1.bin：空间不足"]}, "")
                rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
                self.assertEqual(ctrl._pan_submit_done, 0)
                for row in rows.values():
                    self.assertFalse(row["checked"], "a partially confirmed batch must not stay selected")
                    self.assertFalse(row["locked"])
                    self.assertFalse(row["selectable"])
                    self.assertEqual(row["lockState"], "unknown")
                self.assertTrue(any("无法对应到所选文件" in t for t, _l in toasts))
                self.assertFalse(any("未提交可重试" in t for t, _l in toasts))
                self.assertTrue(any("3 项待核对" in t for t, _l in toasts))
                # Three-state attribution: 1 task + 1 error still means 0
                # confirmed and all 3 sent entries are UNKNOWN.
                self.assertTrue(any(
                    "本批回执未完整确认（1 个任务、1 条错误）" in t
                    and "已确认 0 项，3 项待核对" in t
                    for t, _l in toasts
                ), toasts)
                self.assertEqual(ctrl.panBrowserModel.unknown_entries(), {"P0", "P1", "P2"})
                self.assertEqual(len([1 for m, _p in eng.calls if m == "addShareTasks"]), 1)
            finally:
                ctrl.shutdown()

    def test_late_reply_after_switching_share_cannot_touch_new_share(self) -> None:
        files_a = [{"id": "A1", "name": "a1.bin", "isDir": False, "size": 10}]
        files_b = [{"id": "B1", "name": "b1.bin", "isDir": False, "size": 10}]
        pending: list = []
        session = {"id": "session-A"}

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({
                    "sessionId": session["id"],
                    "title": "分享",
                    "entries": files_a if session["id"] == "session-A" else files_b,
                }, "")
                return 1
            if method == "addShareTasks":
                pending.append((session["id"], list(params.get("entries") or []), cb))
                return 2
            cb({}, "")
            return 3

        with tempfile.TemporaryDirectory() as td:
            ctrl, eng, _vq = self._pan_controller(Path(td), rpc)
            try:
                ctrl.panLoadShare("mega", "https://mega.nz/folder/aaaaaaaa", "", False)
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                self.assertEqual(pending[-1][0], "session-A")
                self.assertEqual([e["id"] for e in pending[-1][1]], ["A1"])

                # The user opens another share before the first batch replies.
                session["id"] = "session-B"
                ctrl.panLoadShare("mega", "https://mega.nz/folder/bbbbbbbb", "", False)
                ctrl.panSelectAllVisible(True)
                before = ctrl._pan_submit_done

                # The old batch's reply arrives late.
                pending[0][2]({"added": [{"id": "new-task-1", "name": "a1.bin"}], "errors": []}, "")
                self.assertEqual(ctrl._pan_submit_done, before, "a stale reply must not change the counters")
                rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
                self.assertEqual(set(rows), {"B1"})
                self.assertFalse(rows["B1"]["locked"], "a stale reply must not lock the new share's rows")
                # No cross-session continuation: the old batch must not be sent
                # again with the new session id.
                sends = [(p["sessionId"], [e["id"] for e in p["entries"]]) for m, p in eng.calls if m == "addShareTasks"]
                self.assertEqual(sends, [("session-A", ["A1"])])
            finally:
                ctrl.shutdown()

    def test_late_reply_after_closing_share_is_dropped(self) -> None:
        files = [{"id": "A1", "name": "a1.bin", "isDir": False, "size": 10}]
        pending: list = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "session-A", "title": "分享", "entries": files}, "")
                return 1
            if method == "addShareTasks":
                pending.append(cb)
                return 2
            cb({}, "")
            return 3

        with tempfile.TemporaryDirectory() as td:
            ctrl, eng, _vq = self._pan_controller(Path(td), rpc)
            try:
                ctrl.panLoadShare("mega", "https://mega.nz/folder/aaaaaaaa", "", False)
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                ctrl.panCloseShare()
                pending[0]({"added": [{"id": "t1", "name": "a1.bin"}], "errors": []}, "")
                self.assertEqual(len([1 for m, _p in eng.calls if m == "addShareTasks"]), 1)
                self.assertEqual(ctrl.panBrowserModel._all_rows, [])
                self.assertEqual(ctrl._pan_submit_done, 0)
            finally:
                ctrl.shutdown()

    def test_new_batch_in_same_session_rejects_older_batch_reply(self) -> None:
        files = [{"id": f"S{i}", "name": f"s{i}.bin", "isDir": False, "size": 10} for i in range(2)]
        pending: list = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                # The same share is opened again, so the session id stays the
                # same while the share generation moves on.
                cb({"sessionId": "session-S", "title": "分享", "entries": files}, "")
                return 1
            if method == "addShareTasks":
                pending.append(cb)
                return 2
            cb({}, "")
            return 3

        with tempfile.TemporaryDirectory() as td:
            ctrl, eng, _vq = self._pan_controller(Path(td), rpc)
            try:
                ctrl.panLoadShare("mega", "https://mega.nz/folder/ssssssss", "", False)
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                first_cb = pending[0]
                # The same share is reopened in the same session: a new batch
                # starts while the first one has not been answered yet.
                ctrl.panLoadShare("mega", "https://mega.nz/folder/ssssssss", "", False)
                ctrl.panSelectAllVisible(True)
                # The first batch's entries are in flight: they must not be
                # re-selectable or silently re-sendable.
                states = ctrl.panBrowserModel.entry_states()
                self.assertIn(states.get("S0"), ("pending", "unknown"), states)
                self.assertFalse(ctrl.panBrowserModel.selected_submit_rows())
                before = len(pending)
                ctrl.panDownloadSelected()
                self.assertEqual(len(pending), before)
                # Explicit human acknowledgement, then deliberate re-selection.
                ctrl.panAcknowledgeUnknown()
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                self.assertEqual(len(pending), 2)
                done_before = ctrl._pan_submit_done
                # The first (superseded) batch replies late.
                first_cb({"added": [{"id": "old-task", "name": "s0.bin"}], "errors": []}, "")
                self.assertEqual(ctrl._pan_submit_done, done_before)
                rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
                self.assertTrue(all(not r["locked"] for r in rows.values()))
                # The stale reply did not stop the current batch from running.
                self.assertEqual(len(pending), 2)
                # The current batch still confirms normally.
                pending[1]({"added": [{"id": "new-task-1", "name": "s0.bin"}, {"id": "new-task-2", "name": "s1.bin"}], "errors": []}, "")
                self.assertEqual(ctrl._pan_submit_done, 2)
                rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
                self.assertTrue(all(r["locked"] for r in rows.values()))
            finally:
                ctrl.shutdown()

    def test_out_of_order_replies_only_confirm_their_own_batch(self) -> None:
        files = [{"id": f"O{i}", "name": f"o{i}.bin", "isDir": False, "size": 10} for i in range(60)]
        pending: list = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "session-O", "title": "分享", "entries": files}, "")
                return 1
            if method == "addShareTasks":
                pending.append((list(params.get("entries") or []), cb))
                return 2
            cb({}, "")
            return 3

        with tempfile.TemporaryDirectory() as td:
            ctrl, eng, _vq = self._pan_controller(Path(td), rpc)
            try:
                ctrl.panLoadShare("mega", "https://mega.nz/folder/oooooooo", "", False)
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                self.assertEqual(len(pending), 1)
                first_entries, first_cb = pending[0]
                self.assertEqual(len(first_entries), 50)
                # Confirm the first chunk so the second batch is sent.
                first_cb({"added": [{"id": f"task-{i}", "name": e["name"]} for i, e in enumerate(first_entries)], "errors": []}, "")
                self.assertEqual(len(pending), 2)
                second_entries, second_cb = pending[1]
                self.assertEqual(len(second_entries), 10)
                self.assertEqual(ctrl._pan_submit_done, 50)
                # A duplicated/stale reply for the first chunk must not add more.
                first_cb({"added": [{"id": "task-0", "name": first_entries[0]["name"]}], "errors": []}, "")
                self.assertEqual(ctrl._pan_submit_done, 50)
                rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
                locked = [k for k, r in rows.items() if r["locked"]]
                self.assertEqual(len(locked), 50)
                # The current batch confirms and locks its own rows.
                second_cb({"added": [{"id": f"task2-{i}", "name": e["name"]} for i, e in enumerate(second_entries)], "errors": []}, "")
                self.assertEqual(ctrl._pan_submit_done, 60)
                rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
                self.assertTrue(all(r["locked"] for r in rows.values()))
            finally:
                ctrl.shutdown()

    # ---- R1-01 / R1-02 independent project regressions -------------
    def test_r1_01_pending_open_stale_directory_reply_cannot_touch_new_share(self) -> None:
        """Directory read dispatched while B is opening must not bind to B."""
        A_URL = "https://mega.nz/folder/r1aaaaaa"
        B_URL = "https://mega.nz/folder/r1bbbbbb"
        opened: list = []
        listed: list = []

        class Engine(QObject):
            ready = Signal()
            stopped = Signal(str)
            engine_event = Signal(str, object)

            def __init__(self):
                super().__init__()
                self.online = True
                self.closing = False
                self.calls: list[tuple[str, dict]] = []

            def start(self):
                self.online = True
                self.ready.emit()

            def shutdown(self):
                self.online = False
                self.closing = True

            def cancel(self, request_id):
                pass

            def request(self, method, params=None, callback=None):
                p = dict(params or {})
                self.calls.append((method, p))
                if method == "detect":
                    callback(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                    return 1
                if method == "openShare":
                    opened.append(callback)
                elif method == "listDir":
                    listed.append((p, callback))
                elif callback is not None:
                    callback({}, "")
                return len(self.calls)

        with tempfile.TemporaryDirectory() as td:
            ctrl, _vq = self._controller(Path(td), pan_engine_obj=Engine())
            try:
                ctrl.panLoadShare("mega", A_URL, "", False)
                opened.pop(0)({"sessionId": "sid-A", "title": "A",
                               "entries": [{"id": "a-dir", "name": "a-dir", "isDir": True}]}, "")
                # B is requested but unanswered; a directory of the old A is
                # clicked while the open is pending.
                ctrl.panLoadShare("mega", B_URL, "", False)
                ctrl.panActivateRow("entry:a-dir")
                b_cb = opened.pop(0)
                stale = listed.pop(0) if listed else None
                b_cb({"sessionId": "sid-B", "title": "B",
                      "entries": [{"id": "b-file", "name": "b.bin", "isDir": False, "size": 1}]}, "")
                if stale is not None:
                    # A correct implementation may reject navigation while an
                    # open is pending; then there is no stale callback.
                    stale[1]([{"id": "a-file", "name": "a.bin", "isDir": False, "size": 1}], "")
                rows = [r["entryId"] for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"]
                self.assertEqual(rows, ["b-file"])
                self.assertEqual(ctrl._private_pan_session, "sid-B")
                self.assertEqual(ctrl._private_pan_share_meta.get("url"), B_URL)
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                adds = [p for m, p in ctrl._engine.calls if m == "addShareTasks"]
                self.assertEqual(len(adds), 1)
                self.assertEqual(adds[0].get("sessionId"), "sid-B")
                self.assertEqual([e.get("id") for e in adds[0]["entries"]], ["b-file"])
            finally:
                ctrl.shutdown()

    def test_r1_01_directory_reply_sent_before_open_is_dropped(self) -> None:
        """Control: a directory read started before B was opened is stale."""
        A_URL = "https://mega.nz/folder/r1aaaaa2"
        B_URL = "https://mega.nz/folder/r1bbbbb2"
        opened: list = []
        listed: list = []

        class Engine(QObject):
            ready = Signal()
            stopped = Signal(str)
            engine_event = Signal(str, object)

            def __init__(self):
                super().__init__()
                self.online = True
                self.closing = False

            def start(self):
                self.online = True
                self.ready.emit()

            def shutdown(self):
                self.online = False
                self.closing = True

            def cancel(self, request_id):
                pass

            def request(self, method, params=None, callback=None):
                if method == "detect":
                    callback(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                    return 1
                if method == "openShare":
                    opened.append(callback)
                elif method == "listDir":
                    listed.append(callback)
                elif callback is not None:
                    callback({}, "")
                return 1

        with tempfile.TemporaryDirectory() as td:
            ctrl, _vq = self._controller(Path(td), pan_engine_obj=Engine())
            try:
                ctrl.panLoadShare("mega", A_URL, "", False)
                opened.pop(0)({"sessionId": "sid-A", "title": "A",
                               "entries": [{"id": "a-dir", "name": "a-dir", "isDir": True}]}, "")
                ctrl.panActivateRow("entry:a-dir")
                stale = listed.pop(0)
                ctrl.panLoadShare("mega", B_URL, "", False)
                opened.pop(0)({"sessionId": "sid-B", "title": "B",
                               "entries": [{"id": "b-file", "name": "b.bin", "isDir": False, "size": 1}]}, "")
                stale([{"id": "a-file", "name": "a.bin", "isDir": False, "size": 1}], "")
                rows = [r["entryId"] for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"]
                self.assertEqual(rows, ["b-file"])
                self.assertEqual(ctrl._private_pan_session, "sid-B")
            finally:
                ctrl.shutdown()

    def test_r1_01_two_navigations_reply_out_of_order(self) -> None:
        """Two navigations in one share must keep the latest directory."""
        URL = "https://mega.nz/folder/r1naaaaa"
        opened: list = []
        listed: list = []

        class Engine(QObject):
            ready = Signal()
            stopped = Signal(str)
            engine_event = Signal(str, object)

            def __init__(self):
                super().__init__()
                self.online = True
                self.closing = False

            def start(self):
                self.online = True
                self.ready.emit()

            def shutdown(self):
                self.online = False
                self.closing = True

            def cancel(self, request_id):
                pass

            def request(self, method, params=None, callback=None):
                if method == "detect":
                    callback(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                    return 1
                if method == "openShare":
                    opened.append(callback)
                elif method == "listDir":
                    listed.append(callback)
                elif callback is not None:
                    callback({}, "")
                return 1

        with tempfile.TemporaryDirectory() as td:
            ctrl, _vq = self._controller(Path(td), pan_engine_obj=Engine())
            try:
                ctrl.panLoadShare("mega", URL, "", False)
                opened.pop(0)({"sessionId": "sid-A", "title": "A", "entries": [
                    {"id": "d1", "name": "d1", "isDir": True},
                    {"id": "d2", "name": "d2", "isDir": True},
                ]}, "")
                ctrl.panActivateRow("entry:d1")
                first = listed.pop(0)
                ctrl.panActivateRow("entry:d2")
                second = listed.pop(0)
                second([{"id": "f2", "name": "f2.bin", "isDir": False, "size": 1}], "")
                first([{"id": "f1", "name": "f1.bin", "isDir": False, "size": 1}], "")
                rows = [r["entryId"] for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"]
                self.assertEqual(rows, ["f2"])
            finally:
                ctrl.shutdown()

    def test_r1_02_aba_resend_old_first_reply_keeps_new_batch_recoverable(self) -> None:
        """A/B/A + ack + resend f: the old first reply must not strand pending."""
        A_URL = "https://mega.nz/folder/r1abaaaa"
        B_URL = "https://mega.nz/folder/r1abaaab"
        opened: list = []
        adds: list = []

        class Engine(QObject):
            ready = Signal()
            stopped = Signal(str)
            engine_event = Signal(str, object)

            def __init__(self):
                super().__init__()
                self.online = True
                self.closing = False

            def start(self):
                self.online = True
                self.ready.emit()

            def shutdown(self):
                self.online = False
                self.closing = True

            def cancel(self, request_id):
                pass

            def request(self, method, params=None, callback=None):
                p = dict(params or {})
                if method == "detect":
                    callback(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                    return 1
                if method == "openShare":
                    opened.append(callback)
                elif method == "addShareTasks":
                    adds.append((p, callback))
                elif callback is not None:
                    callback({}, "")
                return 1

        with tempfile.TemporaryDirectory() as td:
            ctrl, _vq = self._controller(Path(td), pan_engine_obj=Engine())
            try:
                ctrl.panLoadShare("mega", A_URL, "", False)
                opened.pop(0)({"sessionId": "sid-A", "title": "A",
                               "entries": [{"id": "f", "name": "f.bin", "isDir": False, "size": 1}]}, "")
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                self.assertEqual(len(adds), 1)
                old_cb = adds[0][1]
                ctrl.panLoadShare("mega", B_URL, "", False)
                opened.pop(0)({"sessionId": "sid-B", "title": "B",
                               "entries": [{"id": "g", "name": "g.bin", "isDir": False, "size": 1}]}, "")
                ctrl.panLoadShare("mega", A_URL, "", False)
                opened.pop(0)({"sessionId": "sid-A2", "title": "A",
                               "entries": [{"id": "f", "name": "f.bin", "isDir": False, "size": 1}]}, "")
                ctrl.panAcknowledgeUnknown()
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                self.assertEqual(len(adds), 2)
                old_cb({"added": [{"id": "task-A"}], "errors": []}, "")
                ctrl.panLoadShare("mega", B_URL, "", False)
                opened.pop(0)({"sessionId": "sid-B2", "title": "B",
                               "entries": [{"id": "g", "name": "g.bin", "isDir": False, "size": 1}]}, "")
                ctrl.panLoadShare("mega", A_URL, "", False)
                opened.pop(0)({"sessionId": "sid-A3", "title": "A",
                               "entries": [{"id": "f", "name": "f.bin", "isDir": False, "size": 1}]}, "")
                self.assertIn("f", ctrl.panBrowserModel.unknown_entries())
                self.assertNotIn("f", ctrl.panBrowserModel.pending_entries())
                self.assertEqual(len(adds), 2)
                ctrl.panAcknowledgeUnknown()
                self.assertNotIn("f", ctrl.panBrowserModel.unknown_entries())
            finally:
                ctrl.shutdown()

    def test_r1_02_same_entry_id_across_shares_stale_reply_keeps_b_inflight(self) -> None:
        """Identical entry_id sets in A/B: old A reply must not clear B."""
        A_URL = "https://mega.nz/folder/r1saaaaa"
        B_URL = "https://mega.nz/folder/r1saaaab"
        opened: list = []
        adds: list = []

        class Engine(QObject):
            ready = Signal()
            stopped = Signal(str)
            engine_event = Signal(str, object)

            def __init__(self):
                super().__init__()
                self.online = True
                self.closing = False

            def start(self):
                self.online = True
                self.ready.emit()

            def shutdown(self):
                self.online = False
                self.closing = True

            def cancel(self, request_id):
                pass

            def request(self, method, params=None, callback=None):
                p = dict(params or {})
                if method == "detect":
                    callback(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                    return 1
                if method == "openShare":
                    opened.append(callback)
                elif method == "addShareTasks":
                    adds.append((p, callback))
                elif callback is not None:
                    callback({}, "")
                return 1

        with tempfile.TemporaryDirectory() as td:
            ctrl, _vq = self._controller(Path(td), pan_engine_obj=Engine())
            try:
                same = [{"id": "same", "name": "same.bin", "isDir": False, "size": 1}]
                ctrl.panLoadShare("mega", A_URL, "", False)
                opened.pop(0)({"sessionId": "sid-A", "title": "A", "entries": same}, "")
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                old_a = adds[0][1]
                ctrl.panLoadShare("mega", B_URL, "", False)
                opened.pop(0)({"sessionId": "sid-B", "title": "B", "entries": same}, "")
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                self.assertEqual(len(adds), 2)
                old_a({"added": [{"id": "task-A"}], "errors": []}, "")
                if hasattr(ctrl, "_pan_submit_inflight_entries"):
                    self.assertIn({"same"}, [set(s) for s in ctrl._pan_submit_inflight_entries])
                self.assertIn("same", ctrl.panBrowserModel.pending_entries())
                ctrl.panLoadShare("mega", A_URL, "", False)
                opened.pop(0)({"sessionId": "sid-A2", "title": "A", "entries": same}, "")
                ctrl.panLoadShare("mega", B_URL, "", False)
                opened.pop(0)({"sessionId": "sid-B2", "title": "B", "entries": same}, "")
                self.assertIn("same", ctrl.panBrowserModel.unknown_entries())
                self.assertNotIn("same", ctrl.panBrowserModel.pending_entries())
                self.assertEqual(len(adds), 2)
                ctrl.panAcknowledgeUnknown()
                self.assertNotIn("same", ctrl.panBrowserModel.unknown_entries())
            finally:
                ctrl.shutdown()

    # ---- L-03 secret validation --------------------------------------
    def test_unknown_rows_are_visible_not_selectable_and_need_acknowledgement(self) -> None:
        files = [{"id": f"U{i}", "name": f"u{i}.bin", "isDir": False, "size": 10} for i in range(2)]
        pending: list = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "session-U", "title": "分享", "entries": files}, "")
                return 1
            if method == "addShareTasks":
                pending.append(cb)
                return 2
            cb({}, "")
            return 3

        with tempfile.TemporaryDirectory() as td:
            ctrl, eng, _vq = self._pan_controller(Path(td), rpc)
            try:
                ctrl.panLoadShare("mega", "https://mega.nz/folder/uuuuuuuu", "", False)
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                eng.online = False
                pending[0](None, "网盘引擎已退出，可以重新连接。")
                eng.online = True

                model = ctrl.panBrowserModel
                rows = {r["entryId"]: r for r in model._all_rows if r.get("rowType") == "file"}
                self.assertEqual(set(rows), {"U0", "U1"})
                for row in rows.values():
                    self.assertEqual(row["lockState"], "unknown")
                    self.assertFalse(row["checked"])
                    self.assertFalse(row["locked"])
                    self.assertFalse(row["selectable"], "an unknown row must not be selectable again")
                    self.assertIn("结果未知", row["statusText"])
                self.assertEqual(model.unknownRowCount, 2)

                # Bulk selection must not sweep the unknown rows back in.
                ctrl.panSelectAllVisible(True)
                self.assertTrue(all(not r["checked"] for r in model._all_rows if r.get("rowType") == "file"))
                self.assertEqual(model.selectedCount, 0)
                self.assertEqual(model.unknownRowCount, 2)

                # A single click must not re-check an unknown row either.
                self.assertFalse(model.set_row_checked("entry:U0", True))
                self.assertFalse(rows["U0"]["checked"])

                # Bulk submit is impossible while only unknown rows exist.
                ctrl.panDownloadSelected()
                self.assertEqual(len([1 for m, _p in eng.calls if m == "addShareTasks"]), 1)

                # Explicit acknowledgement after checking the queue restores
                # a deliberate retry path.
                ctrl.panAcknowledgeUnknown()
                self.assertEqual(model.unknownRowCount, 0)
                self.assertTrue(rows["U0"]["selectable"])
                self.assertTrue(rows["U1"]["selectable"])
                self.assertEqual(rows["U0"]["lockState"], "none")
                self.assertEqual(rows["U0"]["statusText"], "")
                ctrl.panSetChecked("entry:U0", True)
                self.assertTrue(rows["U0"]["checked"])
                ctrl.panDownloadSelected()
                self.assertEqual(len([1 for m, _p in eng.calls if m == "addShareTasks"]), 2)
            finally:
                ctrl.shutdown()

    def test_mixed_outcomes_keep_confirmed_locked_unknown_flagged_and_retryable_kept(self) -> None:
        files = [{"id": f"M{i}", "name": f"m{i}.bin", "isDir": False, "size": 10} for i in range(3)]
        pending: list = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "session-M", "title": "分享", "entries": files}, "")
                return 1
            if method == "addShareTasks":
                pending.append(cb)
                return 2
            cb({}, "")
            return 3

        with tempfile.TemporaryDirectory() as td:
            ctrl, eng, _vq = self._pan_controller(Path(td), rpc)
            try:
                ctrl.panLoadShare("mega", "https://mega.nz/folder/mmmmmmmm", "", False)
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                # A partial receipt: one task accepted, one error, one missing.
                pending[0]({
                    "added": [{"id": "mega:task-1", "name": "m0.bin"}],
                    "errors": ["m1.bin：空间不足"],
                }, "")
                model = ctrl.panBrowserModel
                rows = {r["entryId"]: r for r in model._all_rows if r.get("rowType") == "file"}
                self.assertEqual(ctrl._pan_submit_done, 0)
                self.assertEqual(model.unknownRowCount, 3)
                for row in rows.values():
                    self.assertEqual(row["lockState"], "unknown")
                    self.assertFalse(row["checked"])
                    self.assertFalse(row["selectable"])
                self.assertEqual(model.selectedCount, 0)
                # No automatic retry and no bulk bypass.
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                self.assertEqual(len([1 for m, _p in eng.calls if m == "addShareTasks"]), 1)
                # After an explicit acknowledgement the user can pick rows.
                ctrl.panAcknowledgeUnknown()
                self.assertEqual(model.unknownRowCount, 0)
                ctrl.panSetChecked("entry:M0", True)
                self.assertEqual(model.selectedCount, 1)
                ctrl.panDownloadSelected()
                self.assertEqual(len([1 for m, _p in eng.calls if m == "addShareTasks"]), 2)
            finally:
                ctrl.shutdown()

    def test_not_submitted_rows_stay_selected_and_retryable(self) -> None:
        files = [{"id": f"N{i}", "name": f"n{i}.bin", "isDir": False, "size": 10} for i in range(2)]
        pending: list = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "session-N", "title": "分享", "entries": files}, "")
                return 1
            if method == "addShareTasks":
                pending.append(cb)
                return 2
            cb({}, "")
            return 3

        with tempfile.TemporaryDirectory() as td:
            ctrl, eng, _vq = self._pan_controller(Path(td), rpc)
            try:
                ctrl.panLoadShare("mega", "https://mega.nz/folder/nnnnnnnn", "", False)
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                # The engine is online and rejects the request: nothing was
                # queued, so the rows stay selected and retryable.
                pending[0](None, "网盘引擎已退出，可以重新连接。")
                model = ctrl.panBrowserModel
                rows = {r["entryId"]: r for r in model._all_rows if r.get("rowType") == "file"}
                self.assertEqual(model.unknownRowCount, 0)
                for row in rows.values():
                    self.assertEqual(row["lockState"], "none")
                    self.assertTrue(row["checked"], "a rejected batch stays selected for a retry")
                    self.assertTrue(row["selectable"])
                self.assertEqual(model.selectedCount, 2)
                # The retry can go out immediately.
                ctrl.panDownloadSelected()
                self.assertEqual(len([1 for m, _p in eng.calls if m == "addShareTasks"]), 2)
            finally:
                ctrl.shutdown()

    # ---- V5-01 / V5-02 / V5-03 share-scoped submission state ----------
    def test_unknown_state_survives_scan_search_and_rebuilds(self) -> None:
        files = [{"id": "s0", "name": "s0.bin", "isDir": False, "size": 10}]
        pending: list = []
        scanned: list = []

        class ScanEngine(QObject):
            ready = Signal()
            stopped = Signal(str)
            engine_event = Signal(str, object)

            def __init__(self):
                super().__init__()
                self.online = True
                self.closing = False
                self.calls: list[tuple[str, dict]] = []

            def start(self):
                self.online = True
                self.ready.emit()

            def shutdown(self):
                self.online = False
                self.closing = True

            def cancel(self, request_id):
                pass

            def request(self, method, params=None, callback=None):
                p = dict(params or {})
                self.calls.append((method, p))
                if method == "detect":
                    callback(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                    return 1
                if method == "openShare":
                    callback({"sessionId": "sid-s", "title": "S", "entries": files}, "")
                    return 1
                if method == "addShareTasks":
                    pending.append(callback)
                    return 2
                if method == "listDir":
                    callback([{"id": "s0", "name": "s0.bin", "isDir": False, "size": 10}], "")
                    return 3
                if callback is not None:
                    callback({}, "")
                return 4

        with tempfile.TemporaryDirectory() as td:
            ctrl, _vq = self._controller(Path(td), pan_engine_obj=ScanEngine())
            try:
                ctrl.panLoadShare("mega", "https://mega.nz/folder/ssssssss", "", False)
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                ctrl._engine.online = False
                pending[0](None, "网盘引擎已退出，可以重新连接。")
                ctrl._engine.online = True
                rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
                self.assertEqual(rows["s0"]["lockState"], "unknown")
                self.assertFalse(rows["s0"]["selectable"])

                # A scan rebuild must not clear the guard.
                ctrl.panStartScan()
                rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
                self.assertEqual(rows["s0"]["lockState"], "unknown")
                self.assertFalse(rows["s0"]["selectable"])
                self.assertFalse(rows["s0"]["checked"])
                self.assertEqual(ctrl.panBrowserModel.unknownRowCount, 1)

                # A search re-query must not clear it either.
                ctrl.panSearch("s0")
                rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
                self.assertEqual(rows["s0"]["lockState"], "unknown")
                self.assertFalse(rows["s0"]["selectable"])

                # Bulk selection and a direct submit stay blocked.
                ctrl.panSelectAllVisible(True)
                rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
                self.assertFalse(rows["s0"]["checked"])
                ctrl.panDownloadSelected()
                self.assertEqual(len(pending), 1)

                # The manual acknowledgement still works after the rebuilds.
                ctrl.panAcknowledgeUnknown()
                rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
                self.assertEqual(rows["s0"]["lockState"], "none")
                self.assertTrue(rows["s0"]["selectable"])
                self.assertEqual(ctrl.panBrowserModel.unknownRowCount, 0)
            finally:
                ctrl.shutdown()

    def test_state_is_scoped_per_share(self) -> None:
        files = [{"id": "x0", "name": "x0.bin", "isDir": False, "size": 10}]
        pending: list = []
        sessions: dict[str, str] = {}

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                url = str(params["link"]["url"])
                sessions[url] = f"sid-{url[-1]}"
                cb({"sessionId": sessions[url], "title": "X", "entries": files}, "")
                return 1
            if method == "addShareTasks":
                pending.append(cb)
                return 2
            cb({}, "")
            return 3

        with tempfile.TemporaryDirectory() as td:
            ctrl, eng, _vq = self._pan_controller(Path(td), rpc)
            try:
                ctrl.panLoadShare("mega", "https://mega.nz/folder/XXXXXXXX", "", False)
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                eng.online = False
                pending[0](None, "网盘引擎已退出，可以重新连接。")
                eng.online = True
                self.assertEqual(ctrl.panBrowserModel.unknownRowCount, 1)

                # Another share has its own state: the same entry id in a
                # different share must not inherit the unknown marker.
                ctrl.panLoadShare("mega", "https://mega.nz/folder/YYYYYYYY", "", False)
                self.assertEqual(ctrl.panBrowserModel.unknownRowCount, 0)
                rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
                self.assertEqual(rows["x0"]["lockState"], "none")
                self.assertTrue(rows["x0"]["selectable"])

                # Back to the first share: its unknown entry is still unknown.
                ctrl.panLoadShare("mega", "https://mega.nz/folder/XXXXXXXX", "", False)
                self.assertEqual(ctrl.panBrowserModel.unknownRowCount, 1)
                rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
                self.assertEqual(rows["x0"]["lockState"], "unknown")
            finally:
                ctrl.shutdown()

    # ---- S-01 / S-02 / S-03 ledger and session identity ---------------
    def test_open_share_replies_are_bound_to_their_share(self) -> None:
        opened: list[tuple[str, object]] = []

        class OpenEngine(QObject):
            ready = Signal()
            stopped = Signal(str)
            engine_event = Signal(str, object)

            def __init__(self):
                super().__init__()
                self.online = True
                self.closing = False

            def start(self):
                self.online = True
                self.ready.emit()

            def shutdown(self):
                self.online = False
                self.closing = True

            def cancel(self, request_id):
                pass

            def request(self, method, params=None, callback=None):
                if method == "detect":
                    callback(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                    return 1
                if method == "openShare":
                    opened.append((str(params["link"]["url"]), callback))
                    return len(opened)
                if callback is not None:
                    callback({}, "")
                return 0

        with tempfile.TemporaryDirectory() as td:
            ctrl, _vq = self._controller(Path(td), pan_engine_obj=OpenEngine())
            try:
                # A then B; B answers first and the stale A answer arrives later.
                ctrl.panLoadShare("mega", "https://mega.nz/folder/AAAAAAAA", "", False)
                url_a, cb_a = opened.pop(0)
                ctrl.panLoadShare("mega", "https://mega.nz/folder/BBBBBBBB", "", False)
                url_b, cb_b = opened.pop(0)
                cb_b({"sessionId": "sid-B", "title": "B", "entries": [{"id": "B0", "name": "b.bin", "isDir": False, "size": 1}]}, "")
                cb_a({"sessionId": "sid-A", "title": "A", "entries": [{"id": "A0", "name": "a.bin", "isDir": False, "size": 1}]}, "")
                self.assertEqual(ctrl._private_pan_session, "sid-B")
                self.assertEqual(ctrl._private_pan_share_meta.get("url"), "https://mega.nz/folder/BBBBBBBB")
                rows = [r["entryId"] for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"]
                self.assertEqual(rows, ["B0"])

                # Closing the share invalidates a pending open reply.
                ctrl.panLoadShare("mega", "https://mega.nz/folder/CCCCCCCC", "", False)
                url_c, cb_c = opened.pop(0)
                ctrl.panCloseShare()
                cb_c({"sessionId": "sid-C", "title": "C", "entries": [{"id": "C0", "name": "c.bin", "isDir": False, "size": 1}]}, "")
                self.assertEqual(ctrl._private_pan_session, "")
                self.assertEqual(ctrl.panBrowserModel._all_rows, [])

                # Re-opening the same link must not rebind the previous session.
                ctrl.panLoadShare("mega", "https://mega.nz/folder/AAAAAAAA", "", False)
                url_a2, cb_a2 = opened.pop(0)
                cb_a2({"sessionId": "sid-A2", "title": "A", "entries": [{"id": "A1", "name": "a.bin", "isDir": False, "size": 1}]}, "")
                self.assertEqual(ctrl._private_pan_session, "sid-A2")
                self.assertEqual(ctrl._private_pan_share_meta.get("url"), "https://mega.nz/folder/AAAAAAAA")
            finally:
                ctrl.shutdown()

    def test_retrying_another_batch_keeps_the_older_unknown_recoverable(self) -> None:
        files = [{"id": f"m{i}", "name": f"m{i}.bin", "isDir": False, "size": 10} for i in range(60)]
        pending: list = []

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "sid-m", "title": "M", "entries": files}, "")
                return 1
            if method == "addShareTasks":
                pending.append((list(params.get("entries") or []), cb))
                return 2
            cb({}, "")
            return 3

        with tempfile.TemporaryDirectory() as td:
            ctrl, eng, _vq = self._pan_controller(Path(td), rpc)
            try:
                ctrl.panLoadShare("mega", "https://mega.nz/folder/mmmmmmmm", "", False)
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                first_entries, first_cb = pending.pop(0)
                self.assertEqual(len(first_entries), 50)
                # The first chunk dies without an answer: 50 entries are unknown.
                eng.online = False
                first_cb(None, "网盘引擎已退出，可以重新连接。")
                eng.online = True
                rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
                unknown = [e for e, r in rows.items() if r["lockState"] == "unknown"]
                self.assertEqual(len(unknown), 50)
                retryable = [e for e, r in rows.items() if r["lockState"] != "unknown" and r["selectable"]]
                self.assertEqual(len(retryable), 10)

                # Retrying the never-sent rows must not drop the old unknown set.
                for entry_id in retryable:
                    ctrl.panSetChecked(f"entry:{entry_id}", True)
                ctrl.panDownloadSelected()
                second_entries, second_cb = pending.pop(0)
                self.assertEqual(len(second_entries), 10)
                self.assertEqual(set(e["id"] for e in second_entries), set(retryable))
                second_cb({
                    "added": [{"id": f"task-{i}", "name": e["name"]} for i, e in enumerate(second_entries)],
                    "errors": [],
                }, "")
                rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
                self.assertTrue(all(rows[e]["locked"] for e in retryable))
                still_unknown = [e for e, r in rows.items() if r["lockState"] == "unknown"]
                self.assertEqual(len(still_unknown), 50)
                self.assertEqual(ctrl.panBrowserModel.unknownRowCount, 50)

                # The old unknown entries are still acknowledgeable on their own.
                ctrl.panAcknowledgeUnknown()
                rows = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
                self.assertTrue(all(rows[e]["lockState"] == "none" for e in still_unknown))
                self.assertTrue(all(rows[e]["selectable"] for e in still_unknown))
                self.assertEqual(ctrl.panBrowserModel.unknownRowCount, 0)
            finally:
                ctrl.shutdown()

    def test_ledger_records_entries_that_left_the_visible_rows(self) -> None:
        files = [{"id": "d0", "name": "D0", "isDir": True}]
        pending: list = []
        lists: list = []

        class DirEngine(QObject):
            ready = Signal()
            stopped = Signal(str)
            engine_event = Signal(str, object)

            def __init__(self):
                super().__init__()
                self.online = True
                self.closing = False

            def start(self):
                self.online = True
                self.ready.emit()

            def shutdown(self):
                self.online = False
                self.closing = True

            def cancel(self, request_id):
                pass

            def request(self, method, params=None, callback=None):
                if method == "detect":
                    callback(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                    return 1
                if method == "openShare":
                    callback({"sessionId": "sid-S", "title": "S", "entries": files}, "")
                    return 1
                if method == "listDir":
                    reply = lists.pop(0) if lists else ([], "")
                    callback(*reply)
                    return 2
                if method == "addShareTasks":
                    pending.append(callback)
                    return 3
                if callback is not None:
                    callback({}, "")
                return 4

        with tempfile.TemporaryDirectory() as td:
            ctrl, _vq = self._controller(Path(td), pan_engine_obj=DirEngine())
            try:
                ctrl.panLoadShare("mega", "https://mega.nz/folder/SSSSSSSS", "", False)
                lists.append(([{"id": "f1", "name": "f1.bin", "isDir": False, "size": 10}], ""))
                ctrl.panActivateRow("entry:d0")
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                self.assertEqual(len(pending), 1)

                # Leave the directory before the reply arrives.
                ctrl.panJumpBreadcrumb(0)
                lists.append(([{"id": "g1", "name": "g1.bin", "isDir": False, "size": 10}], ""))
                ctrl.panActivateRow("entry:d0")
                rows = {r["entryId"] for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}
                self.assertNotIn("f1", rows)

                # The reply arrives for an entry that is no longer visible.
                pending[0]({"added": [{"id": "task-1", "name": "f1.bin"}], "errors": []}, "")
                model = ctrl.panBrowserModel
                self.assertEqual(model.entry_states().get("f1"), "submitted")
                self.assertEqual(model.unknown_entries(), set())

                # Back in the directory the state must be restored and the
                # entry must not be sent again.
                ctrl.panJumpBreadcrumb(0)
                lists.append(([{"id": "f1", "name": "f1.bin", "isDir": False, "size": 10}], ""))
                ctrl.panActivateRow("entry:d0")
                row = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}["f1"]
                self.assertEqual(row["lockState"], "submitted")
                self.assertTrue(row["locked"])
                before = len(pending)
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                self.assertEqual(len(pending), before)
            finally:
                ctrl.shutdown()

    def test_pending_open_keeps_session_and_rows_consistent(self) -> None:
        opened: list = []

        class OpenEngine(QObject):
            ready = Signal()
            stopped = Signal(str)
            engine_event = Signal(str, object)

            def __init__(self):
                super().__init__()
                self.online = True
                self.closing = False

            def start(self):
                self.online = True
                self.ready.emit()

            def shutdown(self):
                self.online = False
                self.closing = True

            def cancel(self, request_id):
                pass

            def request(self, method, params=None, callback=None):
                if method == "detect":
                    callback(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                    return 1
                if method == "openShare":
                    opened.append((str(params["link"]["url"]), callback))
                    return len(opened)
                if callback is not None:
                    callback({}, "")
                return 0

        with tempfile.TemporaryDirectory() as td:
            ctrl, _vq = self._controller(Path(td), pan_engine_obj=OpenEngine())
            try:
                ctrl.panLoadShare("mega", "https://mega.nz/folder/AAAAAAAA", "", False)
                url_a, cb_a = opened.pop(0)
                cb_a({"sessionId": "sid-A", "title": "A", "entries": [{"id": "a1", "name": "a.bin", "isDir": False, "size": 1}]}, "")
                ctrl.panSelectAllVisible(True)
                self.assertEqual(ctrl.panBrowserModel.selectedCount, 1)

                # Open B but do not answer: the previous share must not be
                # submitted under the old session.
                ctrl.panLoadShare("mega", "https://mega.nz/folder/BBBBBBBB", "", False)
                url_b, cb_b = opened.pop(0)
                self.assertTrue(ctrl._pan_open_in_progress)
                ctrl.panDownloadSelected()
                self.assertEqual(ctrl.panBrowserModel.selectedCount, 1)

                # B succeeds: session, metadata and rows all move to B.
                cb_b({"sessionId": "sid-B", "title": "B", "entries": [{"id": "b1", "name": "b.bin", "isDir": False, "size": 1}]}, "")
                self.assertFalse(ctrl._pan_open_in_progress)
                self.assertEqual(ctrl._private_pan_session, "sid-B")
                self.assertEqual(ctrl._private_pan_share_meta.get("url"), "https://mega.nz/folder/BBBBBBBB")
                rows = [r["entryId"] for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"]
                self.assertEqual(rows, ["b1"])
                self.assertEqual(
                    ctrl.panBrowserModel._state_share, "mega|https://mega.nz/folder/BBBBBBBB"
                )
            finally:
                ctrl.shutdown()

    def test_failed_open_restores_the_previous_share(self) -> None:
        opened: list = []

        class OpenEngine(QObject):
            ready = Signal()
            stopped = Signal(str)
            engine_event = Signal(str, object)

            def __init__(self):
                super().__init__()
                self.online = True
                self.closing = False

            def start(self):
                self.online = True
                self.ready.emit()

            def shutdown(self):
                self.online = False
                self.closing = True

            def cancel(self, request_id):
                pass

            def request(self, method, params=None, callback=None):
                if method == "detect":
                    callback(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                    return 1
                if method == "openShare":
                    opened.append((str(params["link"]["url"]), callback))
                    return len(opened)
                if callback is not None:
                    callback({}, "")
                return 0

        with tempfile.TemporaryDirectory() as td:
            ctrl, _vq = self._controller(Path(td), pan_engine_obj=OpenEngine())
            try:
                ctrl.panLoadShare("mega", "https://mega.nz/folder/AAAAAAAA", "", False)
                url_a, cb_a = opened.pop(0)
                cb_a({"sessionId": "sid-A", "title": "A", "entries": [{"id": "a1", "name": "a.bin", "isDir": False, "size": 1}]}, "")
                ctrl.panLoadShare("mega", "https://mega.nz/folder/BBBBBBBB", "", False)
                url_b, cb_b = opened.pop(0)
                cb_b(None, "打开分享失败。")
                # The failed open leaves A exactly as it was.
                self.assertFalse(ctrl._pan_open_in_progress)
                self.assertEqual(ctrl._private_pan_session, "sid-A")
                self.assertEqual(ctrl._private_pan_share_meta.get("url"), "https://mega.nz/folder/AAAAAAAA")
                rows = [r["entryId"] for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"]
                self.assertEqual(rows, ["a1"])
                self.assertEqual(
                    ctrl.panBrowserModel._state_share, "mega|https://mega.nz/folder/AAAAAAAA"
                )
            finally:
                ctrl.shutdown()

    def test_in_flight_entries_stay_protected_across_a_b_a(self) -> None:
        files_a = [{"id": "a1", "name": "a.bin", "isDir": False, "size": 1}]
        files_b = [{"id": "b1", "name": "b.bin", "isDir": False, "size": 1}]
        opened: list = []
        adds: list = []

        class SwitchEngine(QObject):
            ready = Signal()
            stopped = Signal(str)
            engine_event = Signal(str, object)

            def __init__(self):
                super().__init__()
                self.online = True
                self.closing = False

            def start(self):
                self.online = True
                self.ready.emit()

            def shutdown(self):
                self.online = False
                self.closing = True

            def cancel(self, request_id):
                pass

            def request(self, method, params=None, callback=None):
                if method == "detect":
                    callback(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                    return 1
                if method == "openShare":
                    opened.append((str(params["link"]["url"]), callback))
                    return len(opened)
                if method == "addShareTasks":
                    adds.append((list(params.get("entries") or []), callback))
                    return len(opened) + len(adds)
                if callback is not None:
                    callback({}, "")
                return 0

        with tempfile.TemporaryDirectory() as td:
            ctrl, _vq = self._controller(Path(td), pan_engine_obj=SwitchEngine())
            try:
                ctrl.panLoadShare("mega", "https://mega.nz/folder/AAAAAAAA", "", False)
                url_a, cb_a = opened.pop(0)
                cb_a({"sessionId": "sid-A", "title": "A", "entries": files_a}, "")
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                sent_a, cb_add = adds.pop(0)
                self.assertEqual([e["id"] for e in sent_a], ["a1"])

                # Switch to B and back to A without closing A.
                ctrl.panLoadShare("mega", "https://mega.nz/folder/BBBBBBBB", "", False)
                url_b, cb_b = opened.pop(0)
                cb_b({"sessionId": "sid-B", "title": "B", "entries": files_b}, "")
                ctrl.panLoadShare("mega", "https://mega.nz/folder/AAAAAAAA", "", False)
                url_a2, cb_a2 = opened.pop(0)
                cb_a2({"sessionId": "sid-A2", "title": "A", "entries": files_a}, "")

                # The late reply of the first A batch arrives.
                cb_add({"added": [{"id": "task-1", "name": "a.bin"}], "errors": []}, "")
                model = ctrl.panBrowserModel
                states = model.entry_states()
                self.assertIn(states.get("a1"), ("unknown", "submitted"), states)
                row = {r["entryId"]: r for r in ctrl.panBrowserModel._all_rows if r.get("rowType") == "file"}["a1"]
                self.assertFalse(row["selectable"])
                self.assertFalse(row["checked"])
                # And the entry must not be sent a second time.
                before = len(adds)
                ctrl.panSelectAllVisible(True)
                ctrl.panDownloadSelected()
                self.assertEqual(len(adds), before)
            finally:
                ctrl.shutdown()

    # ---- L-03 secret validation --------------------------------------
    def test_provide_secret_rejects_overlong_and_control_characters(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ctrl, _vq = self._controller(Path(td))
            rejected: list[tuple[str, str]] = []
            ctrl.secretRejected.connect(lambda ek, msg: rejected.append((ek, msg)))
            try:
                ctrl.submitMixedText("https://pan.baidu.com/s/1abcdef")
                ek = ctrl.selectedEntryKey
                self.assertIn(ek, ctrl._private_urls)

                ctrl.provideSecret(ek, "a" * 33)
                self.assertNotIn(ek, ctrl._private_passwords)
                ctrl.provideSecret(ek, "abc\x01def")
                self.assertNotIn(ek, ctrl._private_passwords)
                ctrl.provideSecret(ek, "   ")
                self.assertNotIn(ek, ctrl._private_passwords)
                self.assertEqual(len(rejected), 3)
                self.assertIn("32", rejected[0][1])
                self.assertIn("控制字符", rejected[1][1])

                ctrl.provideSecret(ek, "  ab12  ")
                self.assertEqual(ctrl._private_passwords.get(ek), "ab12")
                row = ctrl._parsed_model.get_entry(ek)
                self.assertEqual(row["passwordState"], "provided")
            finally:
                ctrl.shutdown()

    def test_mega_manual_key_validation_and_no_secret_leak(self) -> None:
        key43 = ("Ab3_-xyz" * 6)[:43]
        self.assertEqual(len(key43), 43)

        def rpc(method, params, cb):
            if method == "detect":
                cb(pan_detect_sim.detect(str((params or {}).get("text") or "")), "")
                return 1
            if method == "openShare":
                cb({"sessionId": "sid-mega", "title": "mega 分享", "entries": []}, "")
                return 1
            cb({}, "")
            return 2

        with tempfile.TemporaryDirectory() as td:
            ctrl, eng, _vq = self._pan_controller(Path(td), rpc)
            rejected: list[tuple[str, str]] = []
            toasts: list[tuple[str, str]] = []
            ctrl.secretRejected.connect(lambda ek, msg: rejected.append((ek, msg)))
            ctrl.toast.connect(lambda text, level: toasts.append((text, level)))
            try:
                ctrl.submitMixedText("https://mega.nz/file/abcdefgh")
                ek = ctrl.selectedEntryKey
                entry = ctrl._parsed_model.get_entry(ek)
                self.assertEqual(entry["source"], "mega")

                bad_keys = ("A" * 21, "A" * 44, "A" * 22 + "!", "A" * 10 + " " + "A" * 13, "#", "   ")
                for bad in bad_keys:
                    before_rej = len(rejected)
                    ctrl.provideSecret(ek, bad)
                    self.assertEqual(len(rejected), before_rej + 1, f"should reject {bad!r}")
                    self.assertNotIn(ek, ctrl._private_passwords)
                    if bad.strip():
                        self.assertNotIn(bad.strip(), rejected[-1][1])
                    self.assertNotIn("#", rejected[-1][1])
                self.assertIn("Mega 密钥格式无效", rejected[-3][1])

                # 43-character key accepted; one leading # and surrounding space normalized away.
                ctrl.provideSecret(ek, "  #" + key43 + "  ")
                self.assertEqual(ctrl._private_passwords.get(ek), key43)
                row = ctrl._parsed_model.get_entry(ek)
                self.assertEqual(row["passwordState"], "provided")
                self.assertNotIn(key43, repr(row))

                # The normalized key reaches the engine only as the openShare pwd;
                # it is not kept in share metadata or shown in toasts.
                ctrl.openInPan(ek)
                opens = [p for m, p in eng.calls if m == "openShare"]
                self.assertEqual(len(opens), 1)
                self.assertEqual(opens[0]["pwd"], key43)
                self.assertIn("mega.nz", opens[0]["link"]["url"])
                self.assertNotIn(key43, repr(ctrl._private_pan_share_meta))
                self.assertFalse(any(key43 in text for text, _level in toasts))
                self.assertFalse(any(key43 in msg for _ek, msg in rejected))

                # Direct final-boundary validation rejects malformed/invalid keys
                # without calling the engine or echoing the secret.
                eng.calls.clear()
                toasts.clear()
                self.assertFalse(ctrl.panLoadShare("mega", "https://mega.nz/file/abcdefgh", "bad key!", False))
                self.assertEqual([m for m, _p in eng.calls], [])
                self.assertTrue(any("Mega 密钥格式无效" in text for text, _level in toasts))
                self.assertFalse(any("bad key!" in text for text, _level in toasts))
                self.assertEqual(ctrl._private_pan_share_meta.get("provider"), "mega")

                # A valid key with a leading # is normalized before reaching engine.
                eng.calls.clear()
                self.assertTrue(ctrl.panLoadShare("mega", "https://mega.nz/file/abcdefgh", " #" + key43, False))
                opens = [p for m, p in eng.calls if m == "openShare"]
                self.assertEqual(len(opens), 1)
                self.assertEqual(opens[0]["pwd"], key43)

                # Non-MEGA keeps its 32-character / control-character boundary.
                eng.calls.clear()
                toasts.clear()
                self.assertFalse(ctrl.panLoadShare("baidu", "https://pan.baidu.com/s/1abcdef", "a" * 33, False))
                self.assertFalse(ctrl.panLoadShare("baidu", "https://pan.baidu.com/s/1abcdef", "ab\x01cd", False))
                self.assertEqual([m for m, _p in eng.calls], [])
                self.assertTrue(any("32" in text for text, _level in toasts))
                self.assertFalse(any("a" * 33 in text for text, _level in toasts))
            finally:
                ctrl.shutdown()

    # ---- M-06 live gating: site boundary + metadata state switch ------
    def test_live_capture_site_boundary_and_state_switching(self) -> None:
        jobs: list[_ManualJob] = []

        def _factory(parent):
            job = _ManualJob(parent)
            jobs.append(job)
            return job

        with tempfile.TemporaryDirectory() as td:
            ctrl, _vq = self._controller(
                Path(td), job_factory=_factory, enable_preview_jobs=True
            )
            try:
                ctrl.submitMixedText(
                    "https://example.org/watch?v=live-unsupported\n"
                    "https://live.bilibili.com/21452505\n"
                    "https://www.bilibili.com/video/BV1xx411c7mD"
                )
                entries = ctrl._parsed_model.all_entries()
                self.assertEqual(len(entries), 3)
                ek_unsupported, ek_live, ek_video = [e["entryKey"] for e in entries]
                self.assertEqual(len(jobs), 3)
                job_by_url = {job.started[0][1]: job for job in jobs}
                job_unsupported = job_by_url[ctrl._private_urls[ek_unsupported]]
                job_live = job_by_url[ctrl._private_urls[ek_live]]

                def live_mode() -> dict:
                    return {m["key"]: m for m in ctrl.paramOptions["outputModes"]}["live"]

                # First entry is unsupported site: even real is_live=True metadata
                # cannot enable live capture (backend live_capture.site would reject).
                ctrl.activateEntry(ek_unsupported)
                self.assertFalse(live_mode()["enabled"])
                self.assertIn("仅限", live_mode()["reason"])
                job_unsupported.metadata_ready.emit(
                    {"title": "非支持站点直播", "is_live": True, "cover_key": "", "heights": [1080]}
                )
                self.assertTrue(ctrl._parsed_model.get_entry(ek_unsupported)["isLive"])
                self.assertFalse(live_mode()["enabled"], "unsupported site must remain disabled")
                self.assertFalse(ctrl.paramOptions["isLive"])

                # Supported site starts disabled until worker-confirmed live metadata.
                ctrl.activateEntry(ek_live)
                self.assertFalse(live_mode()["enabled"])
                self.assertIn("等待真实直播元信息确认", live_mode()["reason"])
                job_live.metadata_ready.emit(
                    {"title": "B站直播", "is_live": True, "cover_key": "", "heights": [1080]}
                )
                self.assertTrue(live_mode()["enabled"])
                self.assertTrue(ctrl.paramOptions["isLive"])
                self.assertEqual(live_mode()["reason"], "")

                # Live state transitions: true -> false (stream ended) -> true again.
                job_live.metadata_ready.emit(
                    {"title": "B站直播结束", "is_live": False, "cover_key": "", "heights": [1080]}
                )
                self.assertFalse(live_mode()["enabled"])
                self.assertFalse(ctrl.paramOptions["isLive"])
                self.assertIn("等待真实直播元信息确认", live_mode()["reason"])
                job_live.metadata_ready.emit(
                    {"title": "B站直播重新开始", "is_live": True, "cover_key": "", "heights": [1080]}
                )
                self.assertTrue(live_mode()["enabled"])

                # Switching active entries re-evaluates against each entry's own
                # confirmed state/site: unsupported -> off, normal video -> off,
                # back to confirmed live -> on.
                ctrl.activateEntry(ek_unsupported)
                self.assertFalse(live_mode()["enabled"])
                ctrl.activateEntry(ek_video)
                self.assertFalse(live_mode()["enabled"])
                self.assertTrue(
                    {m["key"]: m for m in ctrl.paramOptions["outputModes"]}["comments"]["enabled"]
                )
                ctrl.activateEntry(ek_live)
                self.assertTrue(live_mode()["enabled"])

                # Supported site with metadata omitting is_live (real false case) stays off.
                job_live.metadata_ready.emit({"title": "普通点播", "cover_key": "", "heights": [1080]})
                self.assertFalse(live_mode()["enabled"])
                self.assertFalse(ctrl.paramOptions["isLive"])
            finally:
                ctrl.shutdown()

    # ---- L-04 residual mock path --------------------------------------
    def test_history_relocate_requires_explicit_path_and_no_mock_destination(self) -> None:
        model = HistoryArchiveModel()
        model.load_history(
            [
                {
                    "historyId": "h-relocate",
                    "source": "video",
                    "title": "样片",
                    "files": [
                        {
                            "taskId": "t-relocate",
                            "name": "relocated.mp4",
                            "path": "D:/old/relocated.mp4",
                            "status": "missing",
                            "sizeBytes": 12,
                        }
                    ],
                }
            ],
            selected_id="h-relocate",
        )
        before = model.get_entry("h-relocate")
        self.assertIsNotNone(before)
        self.assertEqual(before["files"][0]["status"], "missing")

        # No fabricated C:/mock/Downloads path when target is omitted/blank.
        self.assertFalse(model.relocate_file("h-relocate", "t-relocate"))
        self.assertFalse(model.relocate_file("h-relocate", "t-relocate", "   "))
        after = model.get_entry("h-relocate")
        self.assertEqual(after["files"][0]["status"], "missing")
        self.assertEqual(after["files"][0]["path"], "D:/old/relocated.mp4")
        self.assertNotIn("C:/mock", repr(after))

        # An explicit target still relocates and marks the file present.
        self.assertTrue(model.relocate_file("h-relocate", "t-relocate", "  D:/new/relocated.mp4  "))
        moved = model.get_entry("h-relocate")["files"][0]
        self.assertEqual(moved["status"], "present")
        self.assertEqual(moved["path"], "D:/new/relocated.mp4")
        self.assertTrue(moved["canOpen"])

        # Earlier L-04 defaults remain empty; no C:/mock placeholder in next_ui models.
        self.assertEqual(PanBrowserModel()._destination, "")
        pan_model = PanBrowserModel()
        pan_model.load_pan({"provider": "mega", "rows": [], "breadcrumbs": []})
        self.assertEqual(pan_model._destination, "")
        self.assertNotIn("C:/mock", (ROOT_DIR / "link_downloader" / "next_ui" / "models.py").read_text(encoding="utf-8"))

    # ---- M-05 / N-03 / L-04 ------------------------------------------
    def test_route_shortcuts_align_with_four_tabs_and_private_dock_state(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ctrl, _vq = self._controller(Path(td))
            changes: list[bool] = []
            ctrl.commandDockExpandedChanged.connect(lambda: changes.append(ctrl.commandDockExpanded))
            try:
                self.assertEqual(ctrl.activeRoute, "entry")
                self.assertTrue(ctrl.handleKey("2", "Ctrl"))
                self.assertEqual(ctrl.activeRoute, "pan")
                self.assertTrue(ctrl.handleKey("3", "Ctrl"))
                self.assertEqual(ctrl.activeRoute, "queue")
                self.assertTrue(ctrl.handleKey("4", "Ctrl"))
                self.assertEqual(ctrl.activeRoute, "history")
                self.assertTrue(ctrl.handleKey("1", "Ctrl"))
                self.assertEqual(ctrl.activeRoute, "entry")
                self.assertFalse(ctrl.handleKey("5", "Ctrl"))
                self.assertEqual(ctrl.activeRoute, "entry")

                ctrl.commandDockExpanded = True
                self.assertEqual(ctrl.commandDockExpanded, True)
                self.assertTrue(ctrl.handleKey("Escape", ""))
                self.assertFalse(ctrl.commandDockExpanded)
                self.assertEqual(changes[-1], False)
                self.assertTrue(ctrl.handleKey("L", "Ctrl"))
                self.assertTrue(ctrl.commandDockExpanded)
                self.assertEqual(changes[-1], True)
            finally:
                ctrl.shutdown()

        self.assertEqual(PanBrowserModel()._destination, "")


if __name__ == "__main__":
    unittest.main()
