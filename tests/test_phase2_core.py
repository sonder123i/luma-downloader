"""Phase two boundaries, using isolated windows and an offline format list."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QMessageBox
from yt_dlp import YoutubeDL

import test_bilibili_parts as fixtures
from link_downloader.batch_quality import constraint_for
from link_downloader.public_covers import PublicCovers
from link_downloader.video_queue import VideoQueue
from link_downloader.download_job import DownloadJob

setUpModule = fixtures.setUpModule


class CoreTests(unittest.TestCase):
    def test_format_selection(self):
        formats = [dict(format_id=str(h),height=h,vcodec="avc1",acodec="aac",ext="mp4",
                        url=f"https://example.com/{h}") for h in (360,720,1080)]
        with YoutubeDL({"quiet":True, "cachedir":False}) as engine:
            def choices(height, limit):
                c = constraint_for(height,limit)
                select = engine.build_format_selector(f"bv*{c}+ba/bv*{c}")
                return [f["height"] for f in select(dict(formats=formats, incomplete_formats=False,
                                                         has_merged_format=True))]
            self.assertEqual(choices(None,None), [1080])
            self.assertEqual(choices(None,720), [720])
            self.assertEqual(choices(None,480), [360])
            self.assertEqual(choices(480,None), [])
            with self.assertRaises(ValueError):
                constraint_for(1080,720)

    def test_anonymous_public_only(self):
        from link_downloader import worker
        for bili, youtube, availability, allowed in [
            (False, False, "public", True), (True, False, "public", False),
            (False, True, "public", False), (False, False, "unlisted", False),
            (False, False, None, False)
        ]:
            with self.subTest(bili=bili, youtube=youtube, availability=availability), (
                patch.object(worker, "check_engines")
            ), patch.object(worker,"SingleVideoDL") as engine, patch.object(
                worker.bilibili_login, "attach_session", return_value=bili
            ), patch.object(worker.youtube_login, "attach_session", return_value=youtube
            ), patch.object(worker,"send") as send:
                engine.return_value.__enter__.return_value.extract_info.return_value = {
                    "title":"测试","formats":[{"height":720}],"availability":availability}
                worker.run({"operation":"inspect","preview":True,"url":fixtures.PLAIN_URL})
                self.assertIs(send.call_args_list[0].kwargs["public_cover"],allowed)

    def test_request_limit(self):
        with TemporaryDirectory() as folder, patch("PySide6.QtCore.QProcess.start"):
            job=DownloadJob()
            job.start_video("https://example.com",directory=folder,height=None,task_id="test",height_limit=720)
            self.assertEqual(job.request["height_limit"],720)
            self.assertIsNone(job.request["height"])
            job.finish({"kind":"cancelled"})

    def test_bad_limit_and_restart(self):
        with TemporaryDirectory(dir=fixtures._scratch()) as root:
            q=VideoQueue(Path(root))
            kw=dict(url=fixtures.PLAIN_URL,name="sample",directory=root,height=None)
            self.assertIsNone(q.enqueue(**kw,height_limit=True))
            self.assertIsNone(q.enqueue(**kw,height_limit=720,operation="download_audio"))
            with patch.object(q,"schedule"):
                task=q.enqueue(**kw,height_limit=720)
            q.lock.unlock()
            new=VideoQueue(Path(root))
            try:
                self.assertEqual(new.tasks[task["id"]]["height_limit"],720)
                self.assertEqual(new.tasks[task["id"]]["status"],"paused")
            finally:
                new.lock.unlock()

    def test_corruption_and_limits(self):
        with TemporaryDirectory() as root:
            disk=PublicCovers(root)
            img=QImage(60,120,QImage.Format.Format_RGB32)
            img.fill(0xff00ffff)
            with patch("link_downloader.public_covers._LIMIT",2):
                for i in range(3):
                    disk.save("task",str(i),img)
            self.assertEqual(len(disk.entries()),2)
            bad=disk.path("history","bad")
            bad.write_bytes(b"LNK1"*90000)
            self.assertIsNone(disk.load("history","bad"))
            keep=bad.parent/"user.rgba"
            keep.write_bytes(b"keep")
            self.assertTrue(disk.clear())
            self.assertEqual(keep.read_bytes(),b"keep")


class PageTests(unittest.TestCase):
    def setUp(self):
        self.case=fixtures.BilibiliPartsWindowTest()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.addCleanup(self.case.tearDown)
        self.w=self.case.make_window()

    def test_bulk_ignores_selected_audio_and_height(self):
        p=self.w.link_page
        entries=self.case.parse(self.w,fixtures.PLAIN_URL+"\nhttps://www.bilibili.com/video/"+fixtures.SINGLE_ID+"/")
        self.assertEqual(len(entries),2)
        self.case.select_entry(self.w,0)
        p.directory.setText(str(self.case.downloads))
        p.quality.setCurrentIndex(1)
        p.output_mode.setCurrentIndex(p.output_mode.findData("audio"))
        p.batch_quality.setCurrentIndex(p.batch_quality.findData(720))
        entries[0]["heights"]=[1080]
        entries[1]["heights"]=[720,360]
        with patch.object(p.video,"schedule"):
            p.add_all_ready()
        self.assertEqual(len(p.video.tasks),1)
        task=next(iter(p.video.tasks.values()))
        self.assertEqual(task["height_limit"],720)
        self.assertIsNone(task["height"])
        self.assertNotIn("operation",task)
        self.assertEqual(entries[0]["status"],"ready")
        self.assertEqual(entries[1]["status"],"queued")
        self.assertIn("720p",p.notice.text())

    def test_parts_use_limit_and_skip_completed(self):
        p = self.w.link_page
        self.case.parse(self.w, "https://www.bilibili.com/video/"+fixtures.MULTI_ID+"/")
        entry = self.case.select_entry(self.w, 0)
        entry["checked_pages"] = {1, 2}
        entry["part_states"] = {1:"done"}
        p.batch_quality.setCurrentIndex(p.batch_quality.findData(1080))
        with patch.object(p.video,"schedule"):
            p.add_parts(entry)
            p.add_parts(entry)
        self.assertEqual(len(p.video.tasks), 1)
        task = next(iter(p.video.tasks.values()))
        self.assertEqual(task["height_limit"], 1080)
        self.assertIn("p=2", task["url"])

    def test_collection_limit_and_single_override(self):
        p = self.w.link_page
        self.case.parse(self.w, fixtures.PLAIN_URL)
        entry = self.case.select_entry(self.w, 0)
        p.batch_quality.setCurrentIndex(p.batch_quality.findData(480))
        p.directory.setText(str(self.case.downloads))
        p.quality.setCurrentIndex(p.quality.findData(720))
        with patch.object(p.video,"schedule"):
            p.add_entry(entry)
            record = dict(index=1,title="第一集",url="https://www.bilibili.com/video/"+fixtures.SINGLE_ID+"/")
            entry.update(status="ready",mode="collection",collection=[record],checked_indexes={1})
            p.add_collection(entry)
        first, second = p.video.tasks.values()
        self.assertNotIn("height_limit",first)
        self.assertEqual(first["height"],720)
        self.assertEqual(second["height_limit"],480)

    def test_actual_picker_to_task(self):
        from link_downloader.episode_bridge import available
        if not available():
            self.skipTest("Episode picker is not installed")
        from link_downloader.ui.episode_picker import EpisodePicker
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        p = self.w.link_page
        self.case.parse(self.w, "https://www.bilibili.com/video/"+fixtures.MULTI_ID+"/")
        entry = self.case.select_entry(self.w, 0)
        p.directory.setText(str(self.case.downloads))
        p.batch_quality.setCurrentIndex(p.batch_quality.findData(720))
        applied = []
        def select_second():
            dialog = QApplication.activeModalWidget()
            if not dialog:
                return
            try:
                picker = dialog.findChild(EpisodePicker)
                picker.set_query("无匹配标题")
                picker.set_query("")
                picker.clear_button.click()
                applied.append(picker.apply_range("2"))
            finally:
                dialog.accept()
        QTimer.singleShot(0,select_second)
        p.parts_picker.click()
        self.assertEqual(applied,[True])
        self.assertEqual(entry["checked_pages"], {2})
        with patch.object(p.video,"schedule"):
            p.add_button.click()
        self.assertEqual(len(p.video.tasks),1)
        task=next(iter(p.video.tasks.values()))
        self.assertIn("p=2",task["url"])
        self.assertEqual(task["height_limit"],720)

    def test_restart_and_clear(self):
        w=self.w
        w.url.setText(fixtures.PLAIN_URL)
        w.show_outcome(dict(kind="result",title="公开样例",heights=[720],cover_key="opaque",
                            public_cover=True))
        img=QImage(320,180,QImage.Format.Format_RGB32)
        img.fill(0xff123456)
        w.previews.images["opaque"]=img
        w.previews.changed.emit("opaque")
        disk=PublicCovers(w.history.db_path.parent)
        self.assertEqual(disk.load("history",w.history_id).width(),192)
        self.assertNotIn(b"opaque",disk.entries()[0].read_bytes())
        self.case.windows.remove(w)
        self.case._close(w)
        w=self.case.make_window()
        h=w.history_page
        h.refresh()
        row=h.items.topLevelItem(0)
        self.assertFalse(row.icon(0).isNull())
        h.items.setCurrentItem(row)
        self.assertTrue(h.media_card.has_cover())
        with patch("link_downloader.__main__.QMessageBox.question",
                   return_value=QMessageBox.StandardButton.Yes):
            h.clear_covers.click()
        self.assertFalse(h.media_card.has_cover())
        self.assertFalse(disk.entries())

    def test_private_not_written(self):
        w=self.w
        w.url.setText(fixtures.PLAIN_URL)
        w.show_outcome(dict(kind="result",title="私密",heights=[720],cover_key="k"))
        img=QImage(32,20,QImage.Format.Format_RGB32)
        img.fill(0xff123456)
        w.previews.images["k"]=img
        w.previews.changed.emit("k")
        self.assertTrue(w.preview_strip.has_cover())
        self.assertFalse(PublicCovers(w.history.db_path.parent).entries())

class EpisodeTests(unittest.TestCase):
    def test_no_address_and_no_completed_ids(self):
        from link_downloader.episode_bridge import snapshot
        entry = dict(mode="playlist", checked_indexes={1, 2}, entry_states={1:"done",2:"failed"},
                     collection=[dict(index=i, title="同名", url=f"https://example.com/{i}?secret=abc")
                                 for i in (1,2)])
        rows, ids, checked = snapshot(entry,dict)
        self.assertNotIn("secret",repr(rows))
        self.assertNotEqual(rows[0]["uid"],rows[1]["uid"])
        self.assertEqual(list(ids.values()),[2])
        self.assertEqual(checked,(rows[1]["uid"],))
        self.assertTrue(rows[0]["reason"])

    def test_component_contract(self):
        from link_downloader.episode_bridge import choose
        from types import SimpleNamespace
        from unittest.mock import Mock
        from PySide6.QtWidgets import QWidget, QDialog
        class Picker(QWidget):
            def set_rows(self,rows,checked):
                self.rows=rows
            def checked_ids(self):
                return [self.rows[1]["uid"],"unknown"]
        entry=dict(status="ready",mode="single",checked_pages={1},
                   parts=[dict(page=i,title="同名",url=str(i)) for i in (1,2)])
        page=QWidget()
        page.selected_entry=lambda:entry
        page.fill_parts=Mock()
        fake=SimpleNamespace(EpisodeRow=dict,EpisodePicker=Picker)
        with patch.dict("sys.modules",{"link_downloader.ui.episode_picker":fake}):
            with patch.object(QDialog,"exec",return_value=QDialog.DialogCode.Rejected):
                choose(page)
                self.assertEqual(entry["checked_pages"],{1})
            with patch.object(QDialog,"exec",return_value=QDialog.DialogCode.Accepted):
                choose(page)
                self.assertEqual(entry["checked_pages"],{2})
                page.fill_parts.assert_called_once_with(entry)
