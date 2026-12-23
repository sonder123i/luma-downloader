import os
import tempfile
import unittest
from unittest.mock import MagicMock,patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PySide6.QtWidgets import QApplication
from link_downloader.pan_page import PanPage
from link_downloader.share_search import CHECKED,EMPTY
from test_m6_search import item


class Search(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.engine=MagicMock(online=True,closing=False)
        self.page=PanPage(temp.name,engine=self.engine)
        self.addCleanup(self.page.close)
        self.s=self.page.search
        self.calls=[]
        self.dirs={"dir":[item("nested","子目录",True),item("pdf","说明.pdf")],
                   "nested":[item("dir","循环",True),item("file","EP01.MKV",size=20)]}
        self.engine.request.side_effect=self.request

    def request(self,method,params=None,callback=None):
        self.calls.append((method,params))
        if method=="listDir":
            value=self.dirs[params["dirId"]]
            if value=="wait":
                self.late=callback
                return 99
            callback(value,"网络错误" if value is None else "")
        elif method=="refreshAccount":
            callback(dict(provider=self.page.provider,loggedIn=True),"")
        elif method=="addShareTasks":
            self.submit(params,callback)

    def submit(self,params,callback):
        callback(dict(added=[{"id":f't-{v["id"]}'} for v in params["entries"]]),"")

    def open(self,provider="mega",rows=None):
        p=self.page
        p.provider=provider
        p.session="first"
        p.folders=[("分享",rows if rows is not None else [item("dir","影片",True),item("root","ep01.mkv")])]
        p.render_folder()
        p.update_controls()
        self.s.go.click()
        self.flush()

    def flush(self):
        for _ in range(20):
            self.app.processEvents()

    def test_filter(self):
        self.s.query.setText("ep01")
        self.open()
        self.assertEqual(len(self.s.visible),2)
        self.assertEqual([r["dirId"] for m,r in self.calls if m=="listDir"],["dir","nested"])
        self.s.all.click()
        self.assertIn("29 B",self.s.summary.text())
        self.s.query.setText("子目录 .mkv")
        self.assertEqual(len(self.s.checked),1)
        self.assertEqual(self.s.rows[0].checkState(0),EMPTY)
        self.page.download_button.click()
        method,params=self.calls[-1]
        self.assertEqual(method,"addShareTasks")
        self.assertEqual([e["path"] for e in params["entries"]],["影片/子目录/EP01.MKV"])
        self.assertFalse(self.s.checked)
        self.s.close.click()
        self.assertEqual(self.page.files.topLevelItemCount(),2)
        self.assertFalse(self.s.active)

    def test_cancel(self):
        self.dirs["dir"]="wait"
        self.open()
        self.assertEqual(self.page.operation,"scan")
        self.s.go.click()
        self.engine.cancel.assert_called_once_with(99)
        self.assertIn("已停止",self.page.notice.text())
        self.page.clear_share()
        self.open(rows=[item(7,"new")])
        self.late([item(8,"stale")],"")
        self.flush()
        self.assertEqual([r.text(0) for r in self.s.rows],["new"])

    def test_unreadable(self):
        self.dirs["nested"]=None
        self.open()
        self.assertIn("不完整",self.page.notice.text())
        self.assertEqual(len(self.s.rows),2)

    def test_no_space(self):
        self.open()
        self.s.all.click()
        with patch("link_downloader.share_search.free_bytes",return_value=3):
            self.page.download_button.click()
        self.assertIn("不足",self.page.notice.text())
        self.assertFalse(any(m=="addShareTasks" for m,p in self.calls))

    def test_checked_only(self):
        self.open()
        self.s.rows[1].setCheckState(0,CHECKED)
        self.page.files.setCurrentItem(self.s.rows[0])
        self.page.download_button.click()
        self.assertEqual([e["id"] for e in self.calls[-1][1]["entries"]],["pdf"])

    def test_batch(self):
        rows=[item(str(i),str(i)) for i in range(223)]
        self.open("pan123",rows)
        self.page.accounts["pan123"]={"loggedIn":True}
        self.s.all.click()
        self.page.download_button.click()
        self.flush()
        self.assertEqual([len(r["entries"]) for m,r in self.calls if m=="addShareTasks"],[100,100,23])
        self.assertEqual(sum(m=="refreshAccount" for m,r in self.calls),1)
        self.assertIn("223",self.page.notice.text())

    def test_partial(self):
        self.open("mega",[item(i,str(i)) for i in range(201)])
        self.submit=lambda p,cb:cb(dict(added=[dict(id="one")],errors=["bad"]),"")
        self.s.all.click()
        self.page.download_button.click()
        self.flush()
        self.assertEqual(len(self.calls),1)
        self.assertIn("101",self.page.notice.text())
        self.assertEqual([e["id"] for e in self.s.selected()],list(range(100,201)))
        del self.submit
        self.page.download_button.click()
        self.flush()
        self.assertEqual([len(r["entries"]) for m,r in self.calls],[100,100,1])
        self.assertFalse(self.s.checked)

    def test_baidu_quark(self):
        for provider in ("baidu","quark"):
            self.page.clear_share()
            self.open(provider)
            self.page.accounts[provider]={"loggedIn":True}
            self.s.all.click()
            self.page.download_button.click()
            self.assertEqual(self.calls[-2][0],"refreshAccount")
            self.assertEqual(self.calls[-1][0],"addShareTasks")
