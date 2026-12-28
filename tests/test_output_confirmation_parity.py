"""Offline regression tests for Batch A (A1–A4) output confirmation parity.

Covers ``output_plan.EXTENSIONS``, ``batch_parity.output_confirmation_plan``,
and ``VideoQueue.enqueue_outputs`` atomicity and parameter forwarding.
All paths live in isolated ``.tmp`` directories; no network, accounts,
clipboard, or real media folders are touched.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from collections import namedtuple
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from link_downloader import clip_download, output_plan
from link_downloader.next_ui import batch_parity
from link_downloader.video_queue import VideoQueue

APP = QApplication.instance() or QApplication([])
Usage = namedtuple("Usage", "total used free")


class _StubWorker(QObject):
    completed = Signal(dict)
    progress = Signal(str, object)

    def __init__(self):
        super().__init__()
        self.calls: list[tuple[str, str, dict]] = []

    def start(self, operation, url, **kwargs):
        self.calls.append((operation, url, dict(kwargs)))

    def cancel(self):
        pass


class OutputPlanExtensionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(".tmp").resolve())
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_original_audio_and_danmaku_extensions_match_workers(self):
        self.assertEqual(
            set(output_plan.EXTENSIONS["download_original_audio"]),
            {".m4a", ".opus", ".mp3", ".flac", ".ogg", ".mka"},
        )
        self.assertEqual(
            set(output_plan.EXTENSIONS["download_danmaku"]),
            {".xml", ".ass"},
        )

    def test_preflight_does_not_guess_skip_for_multi_extension_ops(self):
        (self.root / "sample.m4a").write_bytes(b"old")
        (self.root / "sample.xml").write_bytes(b"old")
        spec = {"stem": "sample", "conflict": "skip", "required_bytes": None}
        self.assertIs(output_plan.preflight(self.root, spec, "download_original_audio"), True)
        self.assertIs(output_plan.preflight(self.root, spec, "download_danmaku"), True)

    def test_publish_accepts_ass_and_native_audio_containers(self):
        for ext, op in (
            (".ass", "download_danmaku"),
            (".xml", "download_danmaku"),
            (".m4a", "download_original_audio"),
            (".opus", "download_original_audio"),
            (".flac", "download_original_audio"),
            (".ogg", "download_original_audio"),
            (".mka", "download_original_audio"),
        ):
            with self.subTest(op=op, ext=ext):
                stage = self.root / f"stage_{op}_{ext.lstrip('.')}"
                stage.mkdir()
                src = stage / f"raw{ext}"
                src.write_bytes(b"payload")
                spec = {"stem": f"out_{ext.lstrip('.')}", "conflict": "rename", "required_bytes": None}
                dest = output_plan.publish(stage, src.name, spec, op)
                self.assertEqual(dest, self.root / f"out_{ext.lstrip('.')}{ext}")
                self.assertEqual(dest.read_bytes(), b"payload")


class OutputConfirmationPlanTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(".tmp").resolve())
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.entry = {
            "title": "sample",
            "author": "UP",
            "executionUrl": "https://www.bilibili.com/video/BV1ParityA01/?p=2",
            "selectedSizeBytes": 2048,
            "biliVideo": True,
            "durationMs": 60000,
            "audioAvailable": True,
            "audioStreams": [
                {"format_id": "30232", "label": "AAC 128k"},
                {"format_id": "30280", "label": "AAC 192k"},
            ],
            "availableTracks": {
                "manual:en": {"language": "en", "kind": "manual"},
                "manual:zh": {"language": "zh", "kind": "manual"},
            },
        }

    def test_a1_original_audio_preserves_op_and_format_id(self):
        plan = batch_parity.output_confirmation_plan(
            self.entry,
            {"outputMode": "original_audio", "audioFormatId": "30232"},
            str(self.root),
        )
        self.assertEqual(plan["entries"], ["original_audio"])
        self.assertEqual(len(plan["requests"]), 1)
        req = plan["requests"][0]
        self.assertEqual(req["operation"], "download_original_audio")
        self.assertEqual(req.get("audio_format_id"), "30232")
        self.assertIsNone(plan["total"])
        self.assertTrue(plan["unknown"])
        self.assertIn("格式待定", plan["displayNames"][0])

    def test_a1_original_audio_rejects_missing_or_invalid_track(self):
        with self.assertRaises(ValueError):
            batch_parity.output_confirmation_plan(
                self.entry,
                {"outputMode": "original_audio", "audioFormatId": "99999"},
                str(self.root),
            )
        with self.assertRaises(ValueError):
            batch_parity.output_confirmation_plan(
                self.entry,
                {"outputMode": "original_audio", "audioFormatId": "abc"},
                str(self.root),
            )
        no_audio = dict(self.entry, audioAvailable=False)
        with self.assertRaises(ValueError):
            batch_parity.output_confirmation_plan(
                no_audio,
                {"outputMode": "original_audio"},
                str(self.root),
            )

    def test_a2_subtitle_track_propagates_standalone_and_bundled(self):
        expected = {"language": "en", "kind": "manual"}
        standalone = batch_parity.output_confirmation_plan(
            self.entry,
            {"outputMode": "subtitle", "subtitleTrack": "manual:en"},
            str(self.root),
        )
        self.assertEqual(standalone["requests"][0]["operation"], "download_subtitle")
        self.assertEqual(standalone["requests"][0].get("subtitle_track"), expected)
        self.assertIsNone(standalone["total"])
        self.assertTrue(standalone["unknown"])

        bundled = batch_parity.output_confirmation_plan(
            self.entry,
            {"outputMode": "video", "withSubtitle": True, "subtitleTrack": "manual:en"},
            str(self.root),
        )
        by_op = {r["operation"]: r for r in bundled["requests"]}
        self.assertNotIn("subtitle_track", by_op["download"])
        self.assertEqual(by_op["download_subtitle"].get("subtitle_track"), expected)

    def test_a2_rejects_unstructured_subtitle_track(self):
        bad_entry = dict(self.entry, availableTracks={"en": "English"})
        with self.assertRaises(ValueError):
            batch_parity.output_confirmation_plan(
                bad_entry,
                {"outputMode": "subtitle", "subtitleTrack": "en"},
                str(self.root),
            )

    def test_a3_clip_range_propagates_and_rejects_bad_ranges(self):
        expected = clip_download.parse_range("00:00:01", "00:00:04", 60000)
        plan = batch_parity.output_confirmation_plan(
            self.entry,
            {"outputMode": "clip", "clipStart": "00:00:01", "clipEnd": "00:00:04"},
            str(self.root),
            720,
        )
        req = plan["requests"][0]
        self.assertEqual(req["operation"], "download_clip")
        self.assertEqual(req.get("clip_range"), expected)
        self.assertIsNone(plan["total"])
        self.assertTrue(plan["unknown"])

        for start, end in (("", ""), ("00:00:10", "00:00:05"), ("00:00:00", "00:02:00")):
            with self.subTest(start=start, end=end):
                with self.assertRaises(ValueError):
                    batch_parity.output_confirmation_plan(
                        self.entry,
                        {"outputMode": "clip", "clipStart": start, "clipEnd": end},
                        str(self.root),
                    )

    def test_a4_size_charged_once_unknown_never_zero_and_space_error_blocks(self):
        plan = batch_parity.output_confirmation_plan(
            self.entry,
            {
                "outputMode": "video",
                "withCover": True,
                "withSubtitle": True,
                "subtitleTrack": "manual:en",
                "withDanmaku": True,
                "danmakuArea": 50,
            },
            str(self.root),
            720,
        )
        sizes = [(r["operation"], r["output"]["required_bytes"]) for r in plan["requests"]]
        self.assertEqual(
            sizes,
            [
                ("download", 2048),
                ("download_cover", None),
                ("download_subtitle", None),
                ("download_danmaku", None),
            ],
        )
        self.assertEqual(plan["total"], 2048)
        self.assertFalse(plan["unknown"])
        self.assertEqual(plan["unknownCount"], 3)
        by_op = {r["operation"]: r for r in plan["requests"]}
        self.assertEqual(by_op["download_danmaku"].get("area"), 50)
        self.assertIn("格式待定", plan["displayNames"][0])
        self.assertIn("格式待定", plan["displayNames"][1])
        self.assertIn("格式待定", plan["displayNames"][2])

        # Insufficient free space sets error and blocks submission.
        with patch.object(shutil, "disk_usage", return_value=Usage(total=4096, used=3072, free=1024)):
            blocked = batch_parity.output_confirmation_plan(
                self.entry,
                {"outputMode": "video", "withCover": True},
                str(self.root),
                720,
            )
        self.assertFalse(blocked["canSubmit"])
        self.assertIn("空间不足", blocked["error"])

        # Skip policy on single-extension MP3 avoids counting it as required.
        (self.root / "sample.mp3").write_bytes(b"existing")
        skipped = batch_parity.output_confirmation_plan(
            self.entry,
            {"outputMode": "audio", "conflict": "skip"},
            str(self.root),
        )
        self.assertEqual(skipped["total"], 0)
        self.assertFalse(skipped["unknown"])
        self.assertTrue(skipped["items"][0]["skipped"])


class QueueAtomicOutputTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=Path(".tmp").resolve())
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.worker = _StubWorker()
        self.queue = VideoQueue(self.root, worker=self.worker)
        self.queue.schedule = lambda: None
        self.addCleanup(self.queue.shutdown)

    def test_failed_second_request_cleans_prepared_private_urls(self):
        first = {
            "url": "https://example.invalid/video?token=secret123",
            "name": "first",
            "directory": str(self.root),
            "height": 720,
            "operation": "download",
            "output": {"stem": "first", "conflict": "rename", "required_bytes": 100},
        }
        bad_second = {
            "url": "https://example.invalid/audio?token=secret456",
            "name": "second",
            "directory": str(self.root),
            "height": None,
            "operation": "download_original_audio",
            "audio_format_id": "not-numeric",
            "output": {"stem": "second", "conflict": "rename", "required_bytes": None},
        }
        self.assertEqual(self.queue.enqueue_outputs([first, bad_second]), [])
        self.assertEqual(self.queue.tasks, {})
        self.assertEqual(self.queue._prepared_private, {})
        self.assertEqual(self.queue.private_urls, {})

    def test_space_failure_and_save_failure_rollback_cleanly(self):
        req = {
            "url": "https://example.invalid/video?token=secret123",
            "name": "item",
            "directory": str(self.root),
            "height": 720,
            "operation": "download",
            "output": {"stem": "item", "conflict": "rename", "required_bytes": 500},
        }
        with patch.object(shutil, "disk_usage", return_value=Usage(total=1000, used=900, free=100)):
            with self.assertRaises(OSError):
                self.queue.enqueue_outputs([req])
        self.assertEqual(self.queue.tasks, {})
        self.assertEqual(self.queue._prepared_private, {})

        with patch.object(self.queue, "save", side_effect=OSError("disk error")):
            self.assertEqual(self.queue.enqueue_outputs([req]), [])
        self.assertEqual(self.queue.tasks, {})
        self.assertEqual(self.queue._prepared_private, {})
        self.assertEqual(self.queue.private_urls, {})

    def test_start_next_forwards_audio_id_area_codec_and_policy(self):
        tasks = self.queue.enqueue_outputs([
            {
                "url": "https://www.bilibili.com/video/BV1ParityA01/?p=1",
                "name": "vid",
                "directory": str(self.root),
                "height": 720,
                "operation": "download",
                "video_codec": "h264",
                "policy": "quality",
                "output": {"stem": "vid", "conflict": "rename", "required_bytes": 100},
            },
            {
                "url": "https://www.bilibili.com/video/BV1ParityA01/?p=1",
                "name": "aud",
                "directory": str(self.root),
                "height": None,
                "operation": "download_original_audio",
                "audio_format_id": "30232",
                "output": {"stem": "aud", "conflict": "rename", "required_bytes": None},
            },
            {
                "url": "https://www.bilibili.com/video/BV1ParityA01/?p=1",
                "name": "dm",
                "directory": str(self.root),
                "height": None,
                "operation": "download_danmaku",
                "area": 50,
                "output": {"stem": "dm", "conflict": "rename", "required_bytes": None},
            },
        ])
        self.assertEqual(len(tasks), 3)
        self.queue.start_next()
        self.worker.completed.emit({"kind": "cancelled"})
        self.queue.start_next()
        self.worker.completed.emit({"kind": "cancelled"})
        self.queue.start_next()
        self.worker.completed.emit({"kind": "cancelled"})
        self.assertEqual(len(self.worker.calls), 3)
        vid_op, _, vid_kw = self.worker.calls[0]
        aud_op, _, aud_kw = self.worker.calls[1]
        dm_op, _, dm_kw = self.worker.calls[2]
        self.assertEqual(vid_op, "download")
        self.assertEqual(vid_kw.get("video_codec"), "h264")
        self.assertEqual(vid_kw.get("policy"), "quality")
        self.assertEqual(aud_op, "download_original_audio")
        self.assertEqual(aud_kw.get("audio_format_id"), "30232")
        self.assertEqual(dm_op, "download_danmaku")
        self.assertEqual(dm_kw.get("area"), 50)


class ControllerOutputConfirmTest(unittest.TestCase):
    def setUp(self):
        from link_downloader.history_bridge import HistoryBridge
        from link_downloader.next_ui.controller import RealStageController
        from link_downloader.settings import SettingsStore

        tmp = tempfile.TemporaryDirectory(dir=Path(".tmp").resolve())
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data"
        self.out_dir = self.root / "out"
        self.data.mkdir()
        self.out_dir.mkdir()
        self.store = SettingsStore(self.data / "settings.json")
        self.worker = _StubWorker()
        self.queue = VideoQueue(self.data, worker=self.worker)
        self.queue.schedule = lambda: None
        self.history = HistoryBridge(self.data)
        self.ctrl = RealStageController(
            data_dir=self.data,
            settings_store=self.store,
            video_queue=self.queue,
            history_bridge=self.history,
            job_factory=lambda: _StubWorker(),
            enable_preview_jobs=False,
            start_engine=False,
        )
        self.addCleanup(self._cleanup_ctrl)
        self.ctrl.updateParams({"saveDirectory": str(self.out_dir)})

        self.single_entry = {
            "entryKey": "e_single",
            "line": 1,
            "source": "video",
            "sourceLabel": "B站",
            "displayHost": "www.bilibili.com",
            "mode": "single",
            "status": "ready",
            "statusText": "已就绪",
            "title": "确认样片",
            "author": "UP",
            "canEnqueue": True,
            "durationMs": 60000,
            "audioAvailable": True,
            "audioStreams": [{"format_id": "30232", "label": "AAC 128k"}],
            "qualities": [{"value": 720, "label": "720P", "codecs": ["h264"], "sizeBytes": 2048}],
            "availableTracks": {"manual:en": {"language": "en", "kind": "manual"}},
            "historyId": "h1",
        }
        self.ctrl._parsed_model.append_entries([dict(self.single_entry)])
        self.ctrl._private_urls["e_single"] = "https://www.bilibili.com/video/BV1ParityA01/?p=1&secret=topsecret"
        self.ctrl.activateEntry("e_single")

    def _cleanup_ctrl(self):
        self.ctrl.shutdown()
        self.queue.shutdown()

    def test_pending_size_and_skipped_outputs(self):
        label = self.ctrl._output_confirm_size_label
        self.assertEqual(label({"knownBytes": 0, "unknownCount": 2}), "待定")
        self.assertIn("2 项待定", label({"knownBytes": 1024, "unknownCount": 2, "unknown": True}))
        self.assertIn("跳过", label({"items": [{"skipped": True}]}))

    @patch("link_downloader.next_ui.controller.QDesktopServices")
    def test_history_open_after_move_and_system_refusal(self, desktop):
        from datetime import datetime
        from types import SimpleNamespace
        from link_downloader.history import HistoryFile

        path = self.out_dir / "movie.mp4"
        path.write_bytes(b"video")
        self.ctrl._private_history_entries["h"] = SimpleNamespace(files=[HistoryFile("t", path, datetime.now())])
        messages = []
        self.ctrl.toast.connect(lambda text, level: messages.append((text, level)))
        desktop.openUrl.return_value = False
        self.ctrl.historyOpenFile("h", "t")
        self.assertIn("默认应用", messages[-1][0])
        path.rename(path.with_suffix(".moved"))
        self.ctrl.historyOpenFile("h", "t")
        self.assertIn("重新关联", messages[-1][0])
        self.assertTrue(self.ctrl._history_debounce.isActive())
        desktop.openUrl.assert_called_once()
        desktop.openUrl.return_value = True
        self.ctrl.historyOpenFolder("h", "t")
        self.assertEqual(desktop.openUrl.call_count, 2)
        self.assertEqual([level for _, level in messages], ["warning", "warning"])

    def test_open_sanitizes_urls_and_double_submit_only_enqueues_once(self):
        self.ctrl.updateParams({
            "outputMode": "video",
            "qualityHeight": 720,
            "withCover": True,
            "withSubtitle": True,
            "subtitleTrack": "manual:en",
        })
        self.assertTrue(self.ctrl.openOutputConfirmation("e_single"))
        preview = self.ctrl.outputConfirm
        self.assertTrue(self.ctrl.outputConfirmOpen)
        self.assertEqual(preview["count"], 3)
        self.assertEqual(preview["total"], 2048)
        self.assertEqual(preview["unknownCount"], 2)
        self.assertNotIn("topsecret", str(preview))
        self.assertNotIn("requests", preview)
        self.assertIn("格式待定", preview["displayNames"][0])
        token = preview["token"]
        self.assertTrue(token)

        with patch.object(self.history, "bind") as bind_mock:
            self.assertTrue(self.ctrl.submitOutputConfirmation(token))
            self.assertFalse(self.ctrl.submitOutputConfirmation(token))
        self.assertEqual(len(self.queue.tasks), 3)
        self.assertEqual(bind_mock.call_count, 3)
        self.assertFalse(self.ctrl.outputConfirmOpen)

    def test_directory_collision_and_auth_change_invalidate_confirmation(self):
        self.ctrl.updateParams({"outputMode": "audio"})
        self.assertTrue(self.ctrl.openOutputConfirmation("e_single"))
        old_token = self.ctrl.outputConfirm["token"]
        # External file appears after preview -> stale token rejected.
        (self.out_dir / "确认样片.mp3").write_bytes(b"old")
        self.assertFalse(self.ctrl.submitOutputConfirmation(old_token))
        self.assertTrue(self.ctrl.outputConfirmOpen)
        self.assertTrue(self.ctrl.outputConfirm["stale"])
        self.assertEqual(self.queue.tasks, {})

        fresh_token = self.ctrl.outputConfirm["token"]
        self.assertNotEqual(fresh_token, old_token)
        self.ctrl.authorization_changed("bilibili")
        self.assertFalse(self.ctrl.submitOutputConfirmation(fresh_token))
        self.assertEqual(self.queue.tasks, {})

    def test_save_failure_leaves_queue_and_history_unchanged(self):
        self.ctrl.updateParams({"outputMode": "original_audio", "audioFormatId": "30232"})
        self.assertTrue(self.ctrl.openOutputConfirmation("e_single"))
        token = self.ctrl.outputConfirm["token"]
        with patch.object(self.queue, "save", side_effect=OSError("disk full")), \
                patch.object(self.history, "bind") as bind_mock:
            self.assertFalse(self.ctrl.submitOutputConfirmation(token))
        self.assertEqual(self.queue.tasks, {})
        self.assertEqual(self.queue._prepared_private, {})
        self.assertEqual(bind_mock.call_count, 0)
        self.assertTrue(self.ctrl.outputConfirmOpen)
        self.assertFalse(self.ctrl.outputConfirm["canSubmit"])

    def test_multi_episode_refused_and_single_checked_uses_episode_url(self):
        coll = {
            "entryKey": "e_coll",
            "line": 2,
            "source": "video",
            "sourceLabel": "B站",
            "displayHost": "www.bilibili.com",
            "mode": "parts",
            "status": "ready",
            "statusText": "已就绪",
            "title": "合集母卡",
            "author": "UP",
            "canEnqueue": True,
            "episodeGroups": ["本视频分 P"],
            "subItems": [
                {"itemKey": "parts:1", "number": 1, "group": "本视频分 P", "title": "P1 标题",
                 "current": True, "checked": True, "selectable": True, "qualityState": "ready",
                 "qualities": [{"value": 720, "label": "720P", "codecs": ["h264"], "sizeBytes": 1000}],
                 "workId": "BV1ParityA02", "part": 1, "durationMs": 30000},
                {"itemKey": "parts:2", "number": 2, "group": "本视频分 P", "title": "P2 目标",
                 "current": False, "checked": True, "selectable": True, "qualityState": "ready",
                 "qualities": [{"value": 720, "label": "720P", "codecs": ["h264"], "sizeBytes": 3000}],
                 "workId": "BV1ParityA02", "part": 2, "durationMs": 40000},
            ],
        }
        self.ctrl._parsed_model.append_entries([coll])
        self.ctrl._private_urls["e_coll"] = "https://www.bilibili.com/video/BV1ParityA02/?p=1"
        self.ctrl._private_sub_urls["e_coll"] = {
            "parts:1": "https://www.bilibili.com/video/BV1ParityA02/?p=1",
            "parts:2": "https://www.bilibili.com/video/BV1ParityA02/?p=2",
        }
        self.ctrl.activateEntry("e_coll")
        self.assertFalse(self.ctrl.openOutputConfirmation("e_coll"))
        self.assertIn("多集", self.ctrl.outputConfirm["error"])

        self.ctrl.setSubItemChecked("e_coll", "parts:1", False)
        self.assertTrue(self.ctrl.outputConfirm["canSubmit"])
        self.assertEqual(self.ctrl.outputConfirm["itemKey"], "parts:2")
        self.assertEqual(self.ctrl.outputConfirm["title"], "P2 目标")
        self.assertTrue(self.ctrl.submitOutputConfirmation(self.ctrl.outputConfirm["token"]))
        self.assertEqual(len(self.queue.tasks), 1)
        task = next(iter(self.queue.tasks.values()))
        self.assertIn("p=2", task["url"])

    def test_escape_closes_confirmation_before_inspector(self):
        self.ctrl.setInspectorOpen(True)
        self.assertTrue(self.ctrl.openOutputConfirmation("e_single"))
        self.assertTrue(self.ctrl.handleKey("Escape", ""))
        self.assertFalse(self.ctrl.outputConfirmOpen)
        self.assertTrue(self.ctrl.inspectorOpen)
        self.assertTrue(self.ctrl.handleKey("Escape", ""))
        self.assertFalse(self.ctrl.inspectorOpen)


if __name__ == "__main__":
    unittest.main()
