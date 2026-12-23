"""Offline parser contract. The jobs, clipboard and login transitions are simulated."""
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QObject, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from link_downloader import worker
from link_downloader.clipboard_watch import ClipboardWatcher
from link_downloader.next_ui.controller import RealStageController
from link_downloader.next_ui.preview_bridge import PreviewBridge
from tests.test_next_ui_contracts import _ManualJob

BV = "https://www.bilibili.com/video/BV1EHmZzcEP6"
SHORT = "https://b23.tv/example"
YT = "https://www.youtube.com/watch?v=abcdefghijk"
SERIES = "https://www.douyin.com/mix/1234567890"


class Clipboard(QObject):
    dataChanged = Signal()
    value = ""

    def text(self):
        return self.value

    def copy(self, value):
        self.value = value
        self.dataChanged.emit()


class Parser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.jobs = []
        self.c = RealStageController(data_dir=self.root, start_engine=False,
                                     enable_preview_jobs=True, job_factory=self.job)
        self.addCleanup(self.c.shutdown)
        self.c._params["saveDirectory"] = str(self.root)
        self.model = self.c.parsedEntriesModel

    def job(self, parent):
        self.jobs.append(_ManualJob(parent))
        return self.jobs[-1]

    def finish(self, **fields):
        self.jobs[-1].completed.emit(dict(kind="result", **fields))

    def test_hundred_lines_five_sites_order_selection_and_bounded_workers(self):
        lines, expected = [], []
        for i in range(20):
            for site, url in [
                ("bilibili", BV + f"?p={i+1}"),
                ("douyin", f"https://www.douyin.com/video/{123456789+i}"),
                ("kuaishou", f"https://www.kuaishou.com/short-video/3xabc12345{i:02}"),
                ("xiaohongshu", f"https://www.xiaohongshu.com/explore/{i:024x}"),
                ("youtube", f"https://youtu.be/abcdefghi{i:02}"),
            ]:
                lines.append(f"分享第 {i+1} 次 「{url}」 快来看看！")
                expected.append((len(lines), site, len(lines) == 1))
        self.c.submitMixedText("\r\n".join(lines))
        rows = self.model.all_entries()
        self.assertEqual([(r["line"], r["site"], r["active"]) for r in rows], expected)
        self.assertEqual(sum(bool(j.started) for j in self.jobs), 4)
        self.c.activateEntry(rows[87]["entryKey"])
        self.c.cancelParsing()
        self.jobs[0].completed.emit(dict(kind="result", title="late", parts=[dict(page=1)]))
        self.assertEqual(self.model.activeEntry["line"], 88)
        self.assertFalse(self.c._preview_bridge.is_busy)
        self.assertEqual(sum(bool(j.started) for j in self.jobs), 4)

    def test_redirect_reuses_long_job_and_keeps_two_parts(self):
        self.c.submitMixedText(f"{SHORT}?p=2\n{BV}?p=1\n{BV}?p=2&tracking=1\n{BV}?p=2")
        self.assertEqual(len(self.jobs), 3)
        self.jobs[0].completed.emit(dict(kind="result", expanded_url=BV+"?p=2"))
        self.assertEqual([(r["line"], r["part"]) for r in self.model.all_entries()], [(1, 2), (2, 1)])
        self.assertEqual(len(self.jobs), 3)
        for job in self.jobs[1:3]:
            job.completed.emit(dict(kind="result", parts=[dict(page=1), dict(page=2)]))
        self.assertEqual(self.model.activeEntry["selectedCount"], 1)
        self.c.addAllReady()
        self.assertEqual([t["url"] for t in self.c._video_queue.tasks.values()],
                         [BV+"/?p=2", BV+"/?p=1"])

    def test_conflicting_expansion_never_enqueues(self):
        for target in (BV+"?p=1", BV+"?p=2&p=3", YT, ""):
            self.c.submitMixedText(SHORT+"?p=2")
            self.finish(expanded_url=target)
            self.assertEqual(self.model.activeEntry["diagnostic"], "redirect")
            self.assertFalse(self.c.enqueueSelected())
        self.c.submitMixedText(SHORT)
        self.c.cancelParsing()
        self.assertFalse(self.c.enqueueSelected())

    def test_diagnostic_does_not_depend_on_display_language(self):
        for code, label, action in [("login_required", "restricted", "account"),
                                    ("network", "登录 HTTP 401", "retry")]:
            self.c.submitMixedText(YT)
            self.jobs[-1].completed.emit(dict(kind="error", diagnostic=code, text=label))
            self.assertEqual(self.model.activeEntry["recovery"], action)
            self.assertEqual(self.model.activeEntry["diagnostic"], code)
        self.assertEqual(worker.download_diagnostic("HTTP Error 401", "inspect")[0], "access_denied")
        self.assertEqual(worker.download_diagnostic("session expired", "inspect")[0], "session_expired")

    def test_coalescing_detach_cache_and_generation(self):
        # Keep the QObject owner alive while queued deleteLater events drain.
        bridge = PreviewBridge(self.c, job_factory=self.job)
        seen = []
        bridge.metadataReady.connect(lambda k, d: seen.append((k, d["qualities"][-1]["value"])))
        bridge.start_inspect("first", YT)
        bridge.start_inspect("second", "https://youtu.be/abcdefghijk")
        self.assertEqual(len(self.jobs), 1)
        bridge.cancel_entry("first")
        self.assertFalse(self.jobs[0].cancelled)
        self.finish(title="guest", heights=[480])
        bridge.start_inspect("cached", YT)
        self.assertEqual(seen, [("second", 480), ("cached", 480)])
        bridge.clear_cache()
        bridge.start_inspect("new", YT)
        previous = self.jobs[-1]
        bridge.cancel_all()
        bridge.start_inspect("new", YT)
        previous.completed.emit(dict(kind="result", title="late", heights=[360]))
        self.finish(title="session", heights=[1080])
        bridge.start_inspect("again", YT)
        self.assertEqual(seen[2:], [("new", 1080), ("again", 1080)])

    def test_login_refresh_and_logout_invalidate_choices_and_cache(self):
        self.c.submitMixedText(YT)
        key = self.c.selectedEntryKey
        self.finish(title="guest", permission="public", heights=[480])
        self.assertTrue(self.c._preview_bridge._cache)
        self.c.updateParams(dict(qualityHeight=480))
        self.c.accounts._target = (key, YT)
        with patch.object(self.c.accounts, "_local"):
            self.c.accounts._completed("youtube", "ok")
        self.assertFalse(self.c._preview_bridge._cache)
        self.finish(title="signed in", permission="session", heights=[1080, 720])
        self.assertEqual(self.model.activeEntry["permission"], "session")
        self.assertEqual(self.model.activeEntry["diagnostic"], "quality_unavailable")
        self.assertEqual(self.c.params["qualityHeight"], -1)
        self.c.updateParams(dict(qualityHeight=1080))
        self.assertTrue(self.c.enqueueSelected())
        self.assertEqual(next(iter(self.c._video_queue.tasks.values()))["height"], 1080)
        self.c.accounts._page = "remove-youtube"
        with patch.object(self.c.accounts.youtube, "clear"), patch.object(self.c.accounts, "_local"):
            self.c.accounts.removeLocal()
        self.assertFalse(self.c._preview_bridge._cache)
        self.assertEqual(self.model.activeEntry["qualities"], [])

    def test_selected_episodes_have_independent_evidence_and_exact_queue(self):
        self.c.submitMixedText(BV)
        key = self.c.selectedEntryKey
        self.finish(parts=[dict(page=1), dict(page=2), dict(page=3)])
        self.finish(title="one", heights=[1080, 720], video_codecs={"720":["h264"]})
        self.c.setSubItemChecked(key, "parts:3", False)
        self.assertEqual([q["value"] for q in self.model.activeEntry["qualities"]], [-1])
        self.c.updateParams(dict(qualityHeight=1080))
        self.assertFalse(self.c.enqueueSelected())
        self.c.preflightSelected(key)
        self.assertEqual(len(self.jobs), 3)
        self.assertEqual(self.jobs[-1].request["url"], BV+"/?p=2")
        self.finish(title="two", heights=[720, 480], video_codecs={"720":["h264"]})
        self.assertEqual([q["value"] for q in self.model.activeEntry["qualities"]], [-1, 720])
        self.c.updateParams(dict(qualityHeight=720, videoCodec="av1"))
        self.assertFalse(self.c.enqueueSelected())
        self.c.updateParams(dict(videoCodec="h264"))
        self.assertTrue(self.c.enqueueSelected())
        self.assertEqual([(t["url"], t["height"], t["video_codec"]) for t in self.c._video_queue.tasks.values()],
                         [(BV+"/?p=1", 720, "h264"), (BV+"/?p=2", 720, "h264")])

    def test_series_changed_selection_drops_late_metadata(self):
        self.c.submitMixedText(SERIES)
        self.finish(entries=[dict(id="12345678"), dict(id="12345679")])
        key = self.c.selectedEntryKey
        self.c.setSubItemChecked(key, "collection:2", False)
        self.c.preflightSelected(key)
        old = self.jobs[-1]
        self.c.setSubItemChecked(key, "collection:1", False)
        self.c.setSubItemChecked(key, "collection:2", True)
        self.c.preflightSelected(key)
        self.finish(title="second", heights=[480])
        old.metadata_ready.emit(dict(title="first", heights=[2160]))
        old.completed.emit(dict(kind="result"))
        self.assertEqual([s["qualityState"] for s in self.model.activeEntry["subItems"]], ["unknown", "ready"])
        self.assertEqual(self.model.activeEntry["qualities"][-1]["value"], 480)

    def test_clipboard_opt_in_debounce_dedup_and_disable(self):
        clip = Clipboard()
        watcher = ClipboardWatcher(delay=15, links_only=True)
        found = []
        watcher.found.connect(lambda text, count: found.append((text, count)))
        with patch("link_downloader.clipboard_watch.QGuiApplication.clipboard", return_value=clip):
            self.assertFalse(watcher.enabled())
            clip.copy(YT)
            watcher.set_enabled(True)
            clip.copy("https://example.org/private")
            QTest.qWait(40)
            self.assertFalse(found)
            clip.copy(YT)
            clip.copy("分享 "+BV+"?p=2&tracking=1")
            self.assertFalse(found)
            QTest.qWait(45)
            clip.copy("另一个标题 "+BV+"?p=2")
            QTest.qWait(45)
            clip.copy("普通文本")
            QTest.qWait(45)
            clip.copy(YT)
            watcher.set_enabled(False)
            QTest.qWait(45)
            self.assertEqual(found, [(BV+"/?p=2", 1)])
            self.assertFalse(watcher._last)

    def test_temporary_addresses_do_not_reach_rows_logs_history_or_queue(self):
        marker = "synthetic-private-marker"
        temporary = "https://cdn.example/movie.mp4?token=" + marker
        output = io.StringIO()
        with contextlib.redirect_stderr(output), contextlib.redirect_stdout(output):
            self.c.submitMixedText(BV + "?p=1&token=" + marker)
            self.finish(parts=[dict(page=1)])
            self.finish(title="safe", heights=[480], url=temporary, headers={"Authorization": marker})
            self.assertTrue(self.c.enqueueSelected())
            self.c.submitMixedText(temporary)
            self.finish(title="temporary", heights=[720])
            self.assertFalse(self.c.enqueueSelected())
        self.assertNotIn(marker, repr(self.model.all_entries()) + output.getvalue())
        for path in self.root.rglob("*"):
            if path.is_file() and path.suffix != ".lock":
                self.assertNotIn(marker.encode(), path.read_bytes(), path.name)

    def test_append_long_alias_and_invalid_part(self):
        self.c.submitMixedText(BV+"?p=2")
        self.c.appendMixedText(BV+"/?p=2&source=copy")
        self.assertEqual(self.model.count, 1)
        self.assertEqual(len(self.jobs), 1)
        self.finish(parts=[dict(page=1)])
        self.assertEqual(self.model.activeEntry["diagnostic"], "invalid_part")
        self.assertFalse(self.c.enqueueSelected())

    def test_failed_check_requires_retry_and_never_enqueues_partial_set(self):
        self.c.submitMixedText(SERIES)
        self.finish(entries=[dict(id="12345678"), dict(id="12345679")])
        key = self.c.selectedEntryKey
        self.c.preflightSelected(key)
        self.jobs[-2].completed.emit(dict(kind="result", title="one", heights=[720]))
        self.jobs[-1].completed.emit(dict(kind="error", diagnostic="network", text="timeout"))
        self.assertFalse(self.c.enqueueSelected())
        self.assertFalse(self.c._video_queue.tasks)
        self.c.preflightSelected(key)
        self.assertEqual(len(self.jobs), 4)
        self.finish(title="two", heights=[720])
        self.assertTrue(self.c.enqueueSelected())
        self.assertEqual(len(self.c._video_queue.tasks), 2)

    def test_session_change_during_inspection_drops_old_formats(self):
        self.c.submitMixedText(YT)
        old = self.jobs[-1]
        self.c.authorization_changed("youtube")
        self.assertTrue(old.cancelled)
        self.c.triggerParse(self.c.selectedEntryKey)
        self.finish(title="new", permission="session", heights=[1080])
        old.metadata_ready.emit(dict(title="late", permission="public", heights=[480]))
        old.completed.emit(dict(kind="result", title="late", heights=[480]))
        self.assertEqual(self.model.activeEntry["title"], "new")
        self.assertEqual(self.model.activeEntry["qualities"][-1]["value"], 1080)
