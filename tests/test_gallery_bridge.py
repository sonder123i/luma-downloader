import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from PySide6.QtCore import QEventLoop, QTimer, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QLabel, QWidget
from link_downloader.gallery_bridge import GallerySession, snapshot
from link_downloader import gallery_worker as worker

IMAGE = "image.1.0123456789abcdef"
LIVE = "live.1.1111111111111111"
VIDEO = "video.2.2222222222222222"
AUDIO = "audio.0.3333333333333333"
POST = "https://www.douyin.com/note/1234567890123456789"


class WorkerTests(TestCase):
    def test_only_photos_or_declared_posters(self):
        rows = [dict(kind="image",selection=IMAGE,url="photo"),
                dict(kind="live",selection=LIVE,url="movie"),
                dict(kind="video",selection=VIDEO,url="mp4",poster="poster"),
                dict(kind="audio",selection=AUDIO,url="music")]
        for site in worker.SITES.values():
            result = worker.targets(site,rows)
            self.assertEqual(result[IMAGE],"photo")
            self.assertNotIn(AUDIO,result)
            self.assertNotIn("movie",result.values())
            self.assertNotIn("mp4",result.values())
            if site in (worker.douyin_gallery, worker.xiaohongshu_gallery):
                self.assertEqual(result[LIVE],"photo")
            if site in (worker.instagram_gallery, worker.x_gallery):
                self.assertEqual(result[VIDEO],"poster")

    def test_cache_and_missing_selection(self):
        with patch.object(worker,"resolve",return_value=({IMAGE:"photo",LIVE:"photo"},str)), \
             patch.object(worker,"fetch_image",return_value=(b"bytes","jpg")) as read, \
             patch.object(worker,"thumbnail",return_value={"width":1}):
            images=worker.Images({})
            self.assertEqual(images.render(AUDIO,False),{})
            images.render(IMAGE,False)
            images.render(LIVE,True)
            read.assert_called_once_with("photo", allowed=str)

    def test_wrong_context_rejected(self):
        with self.assertRaises(worker.xiaohongshu_gallery.GalleryError):
            worker.resolve(dict(site="xiaohongshu",url="https://www.xiaohongshu.com/explore/"+"a"*24,
                                context_url="https://www.xiaohongshu.com/explore/"+"b"*24))

    def test_distinct_ids_original_order_and_done(self):
        entry=dict(mode="gallery", canonical_url=POST, checked_indexes={1,2},entry_states={1:"done"},
                   collection=[dict(index=i,title="同名",selection=k,media_kind=k.split(".")[0])
                               for i,k in enumerate((IMAGE,LIVE),1)])
        rows,choices,checked=snapshot(entry,dict)
        self.assertEqual([row["number"] for row in rows], [1,1])
        self.assertEqual(list(choices.values()),[(2,LIVE)])
        self.assertEqual(checked,[rows[1]["uid"]])
        self.assertNotEqual(rows[0]["uid"],rows[1]["uid"])
        self.assertNotIn(POST,repr(rows))
        self.assertNotIn(IMAGE,repr(rows))


class Picker(QWidget):
    visible_requested=Signal(int,object)
    preview_requested=Signal(str,int)

    def set_thumbnail(self,uid,revision,image):
        self.frames.append((uid,revision,image.width(),image.height()))
        if len(self.frames)==2:
            self.loop.quit()


class ProcessTests(TestCase):
    def test_one_post_one_fetch_two_thumbnails(self):
        app=QApplication.instance() or QApplication([])
        picker=Picker()
        picker.frames=[]
        picker.loop=QEventLoop()
        notice=QLabel()
        service=GallerySession(picker,3,dict(mode="gallery",canonical_url=POST),
                               {"first":(1,IMAGE),"second":(2,LIVE)},notice)
        code="""
from link_downloader import gallery_worker as w
from PySide6.QtCore import QBuffer,QIODevice
from PySide6.QtGui import QImage
def fetch(url,allowed):
    assert url=='photo'
    w.fetch_image=None
    image=QImage(800,400,QImage.Format.Format_RGB32)
    image.fill(0xff0011ff)
    b=QBuffer()
    b.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(b,"png")
    return bytes(b.data()),"png"
w.fetch_image=fetch
w.douyin_gallery._read_gallery=lambda ref:("test",[
    dict(kind="image",selection="image.1.0123456789abcdef",url="photo"),
    dict(kind="live",selection="live.1.1111111111111111",url="movie")])
w.main()
"""
        service.process.setArguments(["-c",code])
        timer=QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(picker.loop.quit)
        timer.start(10000)
        try:
            picker.visible_requested.emit(2,["first"])
            self.assertFalse(service.current)
            picker.visible_requested.emit(3,["first","second","first"])
            picker.loop.exec()
            self.assertEqual(picker.frames,[("first",3,256,128),("second",3,256,128)],notice.text())
        finally:
            service.stop()
        self.assertFalse(service.cache)
        self.assertIsNone(service.handle)

class GalleryDialogTests(TestCase):
    def test_choose_and_enqueue_in_original_order(self):
        from link_downloader import gallery_bridge
        if not gallery_bridge.available():
            self.skipTest("gallery widget not installed")
        from link_downloader.ui.gallery_picker import GalleryPicker
        import test_douyin_gallery as fixture
        fixture.setUpModule()
        case=fixture.LinkPageDouyinTest()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.run_parse("https://www.douyin.com/note/"+fixture.WORK_ID)
        entry=case.detail()
        page=case.page
        self.assertFalse(page.gallery_picker.isHidden())
        capture=[]
        def local_images(service):
            while service.queue:
                (uid,large),_=service.queue.popitem(last=False)
                pic=QImage(64,32,QImage.Format.Format_RGB32)
                pic.fill(0xff22aaaa)
                service.cache[uid]=pic
                service.picker.set_thumbnail(uid,service.revision,pic)
        def interact():
            dialog=QApplication.activeModalWidget()
            try:
                widget=dialog.findChild(GalleryPicker)
                rows=list(widget.model().by_uid())
                for i in (3,0):
                    widget.view.toggle_requested.emit(rows[i])
                capture.append(widget.checked_ids())
            finally:
                dialog.accept()
        with patch.object(GallerySession,"pump",local_images):
            QTimer.singleShot(0,interact)
            page.gallery_picker.click()
        self.assertEqual(len(capture),1)
        self.assertEqual(entry["checked_indexes"],{1,4})
        with patch.object(page.video,"schedule"):
            page.add_button.click()
        first,last=page.video.tasks.values()
        self.assertIn("#media=image.1.",first["url"])
        self.assertIn("#media=audio.0.",last["url"])
        media=page.preview_strip.media
        self.assertIsNotNone(media.get("task",first["id"])[1])
        self.assertIsNone(media.get("task",last["id"])[1])
        self.assertFalse(media.disk.entries())


class OriginalMediaTests(TestCase):
    def test_length_mismatch_discards_stage_and_never_publishes(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from unittest.mock import Mock
        for site in worker.SITES.values():
            with self.subTest(site=site.__name__), TemporaryDirectory() as root:
                item=dict(kind="image",selection=IMAGE,position=1,ordinal=1,url="fixture")
                response=Mock(status=200,headers={"content-type":"image/jpeg"},content_length=2)
                response.body_chunks.return_value=[b"abc"]
                args=(item,Path(root),None) if site is worker.xiaohongshu_gallery else (item,"样例",Path(root),None)
                error=site.KuaishouError if site is worker.kuaishou_gallery else site.GalleryError
                with patch.object(site.web_media,"open_public",return_value=("fixture",response)):
                    with self.assertRaises(error):
                        site._download(*args)
                response.close.assert_called_once()
                self.assertFalse(list(Path(root).iterdir()))

    def test_five_canonical_routes(self):
        from contextlib import ExitStack
        from test_instagram_gallery import CANONICAL
        posts={"gallery":POST,"kuaishou":"https://www.kuaishou.com/short-video/3xabcDEF123",
               "xiaohongshu":"https://www.xiaohongshu.com/explore/0123456789abcdef01234567",
               "x":"https://x.com/i/web/status/1234567890123456789","instagram":CANONICAL}
        rows=[dict(kind="image",selection=IMAGE,url="photo")]
        for mode,url in posts.items():
            site=worker.SITES[mode]
            with self.subTest(mode=mode), ExitStack() as stack:
                if mode in ("x","instagram"):
                    if mode=="instagram":
                        stack.enter_context(patch.object(site,"_product",return_value={}))
                        check=stack.enter_context(patch.object(site,"_check_identity"))
                    else:
                        stack.enter_context(patch.object(site,"_status",return_value={}))
                    read=stack.enter_context(patch.object(site,"_read",return_value=("title",rows,0)))
                else:
                    read=stack.enter_context(patch.object(site,"_read_gallery",return_value=("title",rows)))
                mapping,allowed=worker.resolve(dict(site=mode,url=url))
                self.assertEqual(mapping,{IMAGE:"photo"})
                self.assertFalse(allowed("not-an-approved-host.invalid"))
                read.assert_called_once()
                if mode=="instagram":
                    check.assert_called_once()

    def test_high_resolution_decode_is_opt_in(self):
        from PySide6.QtCore import QBuffer,QIODevice
        from link_downloader.preview_service import decode_pixels
        pic=QImage(1200,600,QImage.Format.Format_RGB32)
        pic.fill(0xff11aa22)
        buffer=QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        pic.save(buffer,"png")
        frame=worker.thumbnail(bytes(buffer.data()),"png",edge=1024)
        self.assertTrue(decode_pixels(frame).isNull())
        self.assertEqual(decode_pixels(frame,edge=1024).width(),1024)

class MixedPostTests(TestCase):
    def test_site_dialog_cancel_then_apply(self):
        from importlib import import_module
        from link_downloader import gallery_bridge
        if not gallery_bridge.available():
            self.skipTest("gallery widget not installed")
        from link_downloader.ui.gallery_picker import GalleryPicker
        for site in ("Instagram","Kuaishou","X","Xiaohongshu"):
            with self.subTest(site=site):
                fixture=import_module("test_"+site.lower()+"_gallery")
                fixture.setUpModule()
                case=getattr(fixture,"LinkPage"+site+"Test")()
                case.setUp()
                try:
                    case.run_parse(fixture.CANONICAL)
                    entry=case.detail()
                    page=case.page
                    self.assertFalse(page.gallery_picker.isHidden())
                    results=[]
                    def click():
                        dlg=QApplication.activeModalWidget()
                        try:
                            picker=dlg.findChild(GalleryPicker)
                            uid=list(picker.model().by_uid())[1]
                            picker.view.toggle_requested.emit(uid)
                            results.append(picker.checked_ids())
                        finally:
                            if len(results)==1:
                                dlg.reject()
                            else:
                                dlg.accept()
                    with patch.object(GallerySession,"pump"):
                        QTimer.singleShot(0,click)
                        page.gallery_picker.click()
                        self.assertFalse(entry["checked_indexes"])
                        QTimer.singleShot(0,click)
                        page.gallery_picker.click()
                    self.assertEqual(entry["checked_indexes"],{2})
                    self.assertEqual(results[0],results[1])
                    with patch.object(page.video,"schedule"):
                        page.add_button.click()
                    task,=page.video.tasks.values()
                    self.assertEqual(task["operation"],"download_"+site.lower()+"_media")
                    self.assertIn(entry["collection"][1]["selection"],task["url"])
                finally:
                    case.doCleanups()
