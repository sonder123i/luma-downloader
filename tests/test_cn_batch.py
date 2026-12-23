from unittest import TestCase
from unittest.mock import MagicMock, patch
from pathlib import Path
import tempfile
from link_downloader import gallery_batch as g, product_check, video_queue
from link_downloader.link_page import LinkPage
import test_queue_regression as qr
from PySide6.QtWidgets import QApplication, QDialog, QComboBox

APP = QApplication.instance() or QApplication([])

D="https://www.douyin.com/note/12345678"
K="https://www.kuaishou.com/short-video/abc"
X="https://www.xiaohongshu.com/explore/"+"a"*24


def row(i,kind="image"):
    return dict(index=i,media_kind=kind,title=kind,selection=f"{kind}.{i}.0123456789abcdef")


def entry(mode="gallery",n=1):
    return dict(mode=mode,canonical_url=dict(gallery=D,kuaishou=K,xiaohongshu=X)[mode],
                entry_states={},checked_indexes=set(),status="ready",title="测试",history_id="h",
                collection=[row(i+1) for i in range(n)])


class Batch(TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=tmp.name
        self.e=entry()
        _,_,op,url=g.plan([self.e],[],self.root,"all")[0][0]
        self.task=dict(url=url,operation=op,saveDir=self.root,status="queued",id="1")

    def check(self,expected):
        _,c=g.plan([self.e],[self.task],self.root,"all")
        self.assertEqual(c[expected],1)

    def test_queue_states(self):
        for status in ["paused","queued","running","cancelling","failed","cancelled"]:
            self.task["status"]=status
            self.check("missing" if status in ("failed","cancelled") else "active")

    def test_directory(self):
        self.task["saveDir"]+="b"
        self.check("missing")

    def test_file(self):
        p=Path(self.root)/"1.jpg"
        p.write_bytes(b"test")
        self.task.update(status="completed",filePath=str(p))
        self.check("missing")
        self.task.update(fileStamp=product_check.fingerprint(p))
        self.check("saved")
        p.write_bytes(b"changed")
        self.check("missing")
        p.unlink()
        self.check("missing")

    def test_mix(self):
        rows=[entry(mode) for mode in g.SITES]
        rows[0]["collection"].extend([row(2,"live"),row(3,"audio")])
        rows[0]["checked_indexes"]={2}
        for choice,n in [("checked",1),("all",5),("image",3),("audio",1),("live",1)]:
            items,c=g.plan(rows+rows,[],self.root,choice)
            self.assertEqual((len(items),c["duplicate"]),(n,n))
            self.assertTrue(all("#media=" in item[-1] for item in items))

    def test_limit(self):
        e=entry(n=220)
        items,c=g.plan([e],[],self.root,"all")
        self.assertEqual((len(items),c["missing"]),(100,220))

    def test_stale(self):
        items,_=g.plan([self.e],[],self.root,"all")
        p=MagicMock()
        p.video.tasks={"1":self.task}
        self.assertEqual(g.submit(p,items,self.root),(0,0,1))
        p.video.enqueue.assert_not_called()

    def test_partial(self):
        e=entry(n=2)
        items,_=g.plan([e],[],self.root,"all")
        p=MagicMock()
        p.video.tasks={}
        p.video.enqueue.side_effect=[self.task,None]
        self.assertEqual(g.submit(p,items,self.root),(1,1,0))
        p.history.bind.assert_called_once_with("h","1")
        self.assertEqual(e["checked_indexes"],{2})
        self.assertEqual(e["status"],"ready")

    def test_invalid(self):
        self.e["collection"][0]["selection"]="https://example.org"
        self.assertEqual(g.plan([self.e],[],self.root,"all")[1]["invalid"],1)

    def test_douyin_original(self):
        a="https://p.byteimg.com/small.jpg"
        b="https://p.byteimg.com/large.jpg"
        for url,expected in [(b,b),("https://bad.test/b.jpg",a)]:
            obj=dict(uri="stable",url_list=[a],origin_image=dict(url_list=[url]))
            self.assertEqual(g.douyin_gallery._image_target(obj)[0],expected)

    def test_xhs_original(self):
        a="https://i.xhscdn.com/small.jpg"
        b="https://i.xhscdn.com/large.jpg"
        img=dict(fileId="abc",urlDefault=a,urlOrigin="http://bad.test/o.jpg")
        old=g.xiaohongshu_gallery._image_target(img)
        self.assertEqual(old[0],a)
        img["infoList"]=[dict(imageScene="WB_ORIGINAL",url=b)]
        self.assertEqual(g.xiaohongshu_gallery._image_target(img),(b,old[1]))

    def test_persistence(self):
        with patch.object(video_queue,"DownloadJob",qr.FakeDownloadJob):
            q=video_queue.VideoQueue(Path(self.root))
            self.addCleanup(q.shutdown)
            t=q.enqueue(url=self.task["url"],name="test",height=None,directory=self.root,
                        operation=self.task["operation"])
            q.start_next()
            p=Path(self.root)/"test.jpg"
            p.write_bytes(b"data")
            q.worker.completed.emit(dict(kind="result",path=str(p)))
            self.assertEqual(q.tasks[t["id"]]["fileStamp"],product_check.fingerprint(p))
            q.shutdown()
            q2=video_queue.VideoQueue(Path(self.root))
            self.addCleanup(q2.shutdown)
            self.assertTrue(q2.writable)
            self.assertEqual(g.plan([self.e],q2.tasks.values(),self.root,"all")[1]["saved"],1)

    def test_dialog(self):
        v=MagicMock(writable=True,tasks={})
        v.enqueue.return_value=self.task
        p=LinkPage(v,MagicMock(operation=""),MagicMock(error=""),job=MagicMock(active=False),download_dir=self.root)
        self.addCleanup(p.close)
        p.text.setPlainText(D)
        p.identify()
        p.video_parsed(dict(kind="result",title="test",entries=[row(1)]))
        self.assertFalse(p.gallery_batch.isHidden())
        def accept(dialog):
            dialog.findChild(QComboBox).setCurrentIndex(1)
            return QDialog.DialogCode.Accepted
        with patch.object(QDialog,"exec",accept,create=True):
            g.choose(p)
        v.enqueue.assert_called_once()
        p.clear()
        self.assertTrue(p.gallery_batch.isHidden())

    def test_kuaishou(self):
        atlas=dict(list=[{},dict(originalUrl="img/full.jpg",url="img/small.jpg"),
                         dict(originalUrl="https://bad.test/no.jpg",path="img/backup.jpg")],
                   music=dict(url="song/demo.mp3"))
        items=g.kuaishou_gallery._media_items(dict(atlas=atlas))
        self.assertEqual([i["kind"] for i in items],["image","image","audio"])
        self.assertIn("image.2.",items[0]["selection"])
        self.assertTrue(items[0]["url"].endswith("full.jpg"))
        self.assertTrue(items[1]["url"].endswith("backup.jpg"))
        s=g.kuaishou_gallery._gallery_signature
        self.assertEqual(s(atlas),s(dict(list=["img/full.jpg","img/backup.jpg"],music="song/demo.mp3")))

    def test_next_batch(self):
        e=entry(n=211)
        records=[]
        for n in [100,100,11,0]:
            items,c=g.plan([e],records,self.root,"all")
            self.assertEqual(len(items),n)
            records.extend(dict(operation=op,url=url,status="queued",saveDir=self.root)
                           for _,_,op,url in items)
        self.assertEqual(c["active"],211)

    def test_live_audio(self):
        image=dict(url_list=["https://i.byteimg.com/test.jpg"],
                   video=dict(play_addr=dict(url_list=["https://v.douyinvod.com/live.mp4"])))
        items=g.douyin_gallery._media_items(dict(images=[image]))
        self.assertEqual([i["kind"] for i in items],["image","live"])
        self.assertEqual(len({i["selection"] for i in items}),2)
