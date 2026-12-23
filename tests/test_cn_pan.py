import unittest
import test_m6_search_ui as base
from test_m6_search import item
from link_downloader import share_index as idx


class Pan(unittest.TestCase):
    setUpClass=classmethod(base.Search.setUpClass.__func__)
    setUp=base.Search.setUp
    open=base.Search.open
    request=base.Search.request
    submit=base.Search.submit
    flush=base.Search.flush

    def ready(self,rows,provider="baidu"):
        self.open(provider,rows)
        self.page.accounts[provider]={"loggedIn":True}

    def test_continue_folder(self):
        self.dirs["dir"]="wait"
        self.ready(None)
        self.s.go.click()
        self.s.all.click()
        self.dirs["dir"]=[item("pdf","说明.pdf")]
        self.s.go.click()
        self.flush()
        self.late([item("extra","过时")],"")
        self.assertEqual([e["id"] for e in self.s.selected()],["root"])
        self.assertEqual(len(self.s.rows),2)
        self.assertFalse(self.s.stopped)

    def test_continue_large_root(self):
        p=self.page
        p.provider="quark"
        p.session="first"
        p.folders=[("根",[item(i,str(i)) for i in range(503)])]
        p.update_controls()
        self.s.go.click()
        self.assertEqual(len(self.s.rows),200)
        self.s.go.click()
        self.s.all.click()
        self.s.go.click()
        self.flush()
        self.assertEqual(len(self.s.rows),503)
        self.assertEqual(len(self.s.selected()),200)

    def test_retry_only_unread(self):
        self.dirs["nested"]=None
        self.ready(None,"pan123")
        self.s.all.click()
        self.assertIn("重试",self.s.go.text())
        self.dirs["nested"]=[item("last","最后.txt")]
        self.s.go.click()
        self.flush()
        self.assertEqual([p["dirId"] for m,p in self.calls if m=="listDir"],["dir","nested","nested"])
        self.assertEqual(len(self.s.rows),3)
        self.assertEqual(len(self.s.selected()),2)
        self.assertFalse(self.s.unread)
        self.assertNotIn("不完整",self.page.notice.text())

    def test_keep(self):
        self.ready([item("a","演示.mp4"),item("b","教程.pdf"),item("c","其他.txt")])
        self.s.keep.click()
        for word in ["mp4","pdf"]:
            self.s.query.setText(word)
            self.s.all.click()
        self.assertIn("隐藏勾选 1",self.s.summary.text())
        self.page.download_button.click()
        self.assertEqual([v["id"] for v in self.calls[-1][1]["entries"]],["a","b"])
        self.s.query.clear()
        self.s.all.click()
        self.assertEqual([e["id"] for e in self.s.selected()],["c"])

    def test_unkeep(self):
        self.ready(None)
        self.s.keep.click()
        self.s.all.click()
        self.s.query.setText("pdf")
        self.s.keep.click()
        self.assertEqual([e["id"] for e in self.s.selected()],["pdf"])
        self.s.query.clear()
        self.assertEqual(len(self.s.checked),1)

    def test_stop(self):
        self.ready([item(i,str(i)) for i in range(234)],"quark")
        waiting=[]
        self.submit=lambda p,cb: waiting.append((p,cb))
        self.s.all.click()
        self.page.download_button.click()
        self.s.go.click()
        self.assertFalse(self.s.go.isEnabled())
        p,cb=waiting[0]
        base.Search.submit(self,p,cb)
        self.flush()
        self.assertEqual(len(waiting),1)
        self.assertEqual(len(self.s.selected()),134)
        self.assertIn("134",self.page.notice.text())
        del self.submit
        self.page.download_button.click()
        self.flush()
        self.assertEqual([len(p["entries"]) for m,p in self.calls if m=="addShareTasks"],[100,100,34])
        self.assertFalse(self.s.checked)

    def test_stop_at_account(self):
        self.ready([item(1,"abc")])
        self.s.all.click()
        self.engine.request.side_effect=None
        self.page.download_button.click()
        cb=self.engine.request.call_args.args[-1]
        self.s.go.click()
        cb(dict(provider="baidu",loggedIn=True),"")
        self.assertEqual(len(self.s.selected()),1)
        self.assertEqual(self.engine.request.call_args.args[0],"refreshAccount")

    def test_account_repeated(self):
        self.ready([item(1,"a")])
        self.s.all.click()
        self.engine.request.side_effect=None
        self.page.download_button.click()
        cb=self.engine.request.call_args.args[-1]
        for _ in range(2):
            cb(dict(provider="baidu",loggedIn=True),"")
        self.assertEqual(sum(c.args[0]=="addShareTasks" for c in self.engine.request.call_args_list),1)

    def test_other_provider(self):
        self.ready([item(1,"a")])
        self.s.all.click()
        self.engine.request.side_effect=None
        self.page.download_button.click()
        cb=self.engine.request.call_args.args[-1]
        cb(dict(provider="quark",loggedIn=True),"")
        self.assertFalse(self.page.operation)
        self.assertEqual(len(self.s.selected()),1)
        self.assertFalse(any(c.args[0]=="addShareTasks" for c in self.engine.request.call_args_list))

    def test_duplicate(self):
        self.ready([item(i,str(i)) for i in range(210)])
        self.submit=lambda p,cb:cb(dict(added=[dict(id=i) for i in range(100)]),"")
        self.s.all.click()
        self.page.download_button.click()
        self.flush()
        self.assertEqual(len(self.s.selected()),10)
        self.assertIn("核对",self.s.rows[100].text(0))
        self.assertIn("核对",self.page.notice.text())
        self.s.all.click()
        self.assertEqual(len(self.s.selected()),10)

    def test_conflict(self):
        self.ready([item(1,"File.mp4"),item(2,"file.mp4")])
        self.s.all.click()
        self.page.download_button.click()
        self.assertIn("冲突",self.page.notice.text())
        self.assertFalse(self.calls)

    def test_malformed_dir(self):
        self.ready([item(1,"a")])
        self.s.leave()
        self.page.folder_opened("bad",{"entries":[]},"")
        self.assertEqual(len(self.page.folders),1)
        self.assertIn("异常",self.page.notice.text())

    def test_stale(self):
        self.ready([item(1,"x")])
        self.s.all.click()
        waiting=[]
        self.submit=lambda p,cb:waiting.append(cb)
        self.page.download_button.click()
        self.page.clear_share()
        self.page.end("")
        self.ready([item(2,"y")])
        self.s.all.click()
        self.page.download_button.click()
        waiting[0](dict(added=[dict(id="stale")]),"")
        self.assertEqual(self.page.operation,"add")
        self.assertFalse(self.s.locked)
        waiting[1](dict(added=[dict(id="valid")]),"")
        self.assertEqual(self.s.locked,{0})


class Validation(unittest.TestCase):
    def test_prefix(self):
        for paths in (["x","x/a"],["A/x","a"],["A/x","a/X."]):
            self.assertTrue(idx.conflict([dict(path=p) for p in paths]))
        self.assertFalse(idx.conflict([dict(path="A/x"),dict(path="B/x")]))

    def test_receipt(self):
        for values in (None,{},[{}],[dict(id=True)],[dict(id=" ")],[dict(id=[])],[dict(id="1"),dict(id=1)]):
            self.assertFalse(idx.receipt(values,set(),1)[1])
