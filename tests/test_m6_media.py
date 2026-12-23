import json
import os
import tempfile
import time
from pathlib import Path
import unittest
from unittest.mock import patch,MagicMock
import test_telegram_dialog as tg
from link_downloader.link_input import parse_with_bt
from link_downloader.link_page import LinkPage
from link_downloader.pikpak_preview import Preview,arguments,decode


class Media(tg.unittest.TestCase):
    setUpClass=classmethod(tg.TelegramTests.setUpClass.__func__)
    setUp=tg.TelegramTests.setUp
    open=tg.TelegramTests.open

    def wait(self,fn):
        end=time.monotonic()+4
        while not fn() and time.monotonic()<end:
            self.app.processEvents()
            time.sleep(.01)
        self.assertTrue(fn())

    def test_match(self):
        self.open()
        d=self.d
        d.append([dict(id="2",size=4096,name="ＳＯＮＧ.MP3",kind="audio"),
                  dict(id="3",name="song.mp3",kind="file")])
        d.check_all.click()
        self.assertIn("重名",d.summary.text())
        d.query.setText("song mp3")
        self.assertEqual(len(d.checked()),2)
        d.filter_kind.setCurrentIndex(d.filter_kind.findData("audio"))
        self.assertEqual(len(d.checked()),1)
        d.add_button.click()
        self.assertEqual(self.engine.calls[-1][1]["ids"],["2"])
        self.assertTrue(d.rows()[1].isDisabled())

    def test_stall(self):
        self.open()
        self.engine.responses["tgScan"]=dict(kind="video",items=[tg.item(1)],done=False)
        self.d.scan_all.click()
        self.wait(lambda:not self.d.automatic)
        self.assertEqual(sum(m=="tgScan" for m,_ in self.engine.calls),2)
        self.assertIn("暂停",self.d.notice.text())

    def test_stop_scan(self):
        self.open()
        self.engine.delay="tgScan"
        self.d.scan_all.click()
        self.d.stop.click()
        self.engine.reply(dict(kind="video",items=[tg.item(2)]),"")
        self.assertEqual(self.d.session,"test")
        self.assertEqual(self.d.seen,{"1"})

    def test_batches(self):
        self.open()
        self.d.append([tg.item(i) for i in range(2,212)])
        self.d.check_all.click()
        self.engine.delay="tgDownload"
        self.d.enqueue()
        for n in (100,100,11):
            self.wait(lambda:self.d.pending=="tgDownload")
            ids=self.engine.calls[-1][1]["ids"]
            self.assertEqual(len(ids),n)
            self.engine.reply(dict(added=[dict(id=i,provider="telegram") for i in ids]),"")
        self.assertFalse(self.d.batch)
        self.assertFalse(self.d.checked())

    def test_stop_batches(self):
        self.open()
        self.d.append([tg.item(i) for i in range(2,112)])
        self.d.check_all.click()
        self.engine.delay="tgDownload"
        self.d.enqueue()
        self.d.stop.click()
        self.engine.reply(dict(added=[dict(id=str(i),provider="telegram") for i in range(100)]),"")
        self.assertEqual(len(self.d.checked()),11)
        self.assertFalse(self.engine.cancelled)

    def test_unknown_batch(self):
        self.open()
        self.d.append([tg.item(i) for i in range(2,112)])
        self.d.check_all.click()
        self.engine.delay="tgDownload"
        self.d.enqueue()
        self.engine.reply(None,"secret")
        self.assertEqual(len(self.d.checked()),11)
        self.assertNotIn("secret",self.d.notice.text())

    def test_space(self):
        self.open()
        self.d.check_all.click()
        with tempfile.TemporaryDirectory() as tmp,patch("link_downloader.telegram_dialog.free_bytes",return_value=1):
            self.d.directory.setText(tmp)
            self.d.enqueue()
            self.assertIn("不足",self.d.notice.text())
            self.assertNotIn("tgDownload",[m for m,p in self.engine.calls])

    def test_routes(self):
        text="https://t.me/example/55?single\nhttps://mypikpak.com/s/Share_2"
        self.assertEqual([x.source for x in parse_with_bt(text)],["telegram","pikpak"])
        p=LinkPage(MagicMock(writable=True),MagicMock(operation=""),MagicMock(error=""),
                   job=MagicMock(active=False),download_dir=".")
        self.addCleanup(p.close)
        p.text.setPlainText(text)
        p.identify()
        p.job.start.assert_not_called()
        events=[]
        p.pan_requested.connect(lambda *args:events.append(args))
        p.items.setCurrentItem(p.items.topLevelItem(0))
        p.open_in_pan()
        self.assertEqual(events,[("telegram",text.splitlines()[0],"")])
        self.assertNotIn("single",p.items.topLevelItem(0).text(2))
        self.assertEqual(parse_with_bt("https://mypikpak.com/s/demo?pwd=secret")[0].code,"invalid_url")

    def test_cli_contract(self):
        self.assertEqual(arguments("sample","folder","abc="),
            ["share","get","sample","-F","json","-l","100","--parent","folder","--token","abc="])
        for invalid in ("--help","a/b","x y","abc?password=token"):
            with self.assertRaises(ValueError):
                arguments(invalid)
        with self.assertRaises(ValueError):
            decode(b'{"file_list":null}')
        data=dict(file_list=[dict(id="a",name="file",kind="drive#file",size="240")])
        self.assertEqual(decode(json.dumps(data).encode())[0][0][-1],"240 B")

    @unittest.skipIf(os.name=="nt","POSIX CLI fixture")
    def test_cli_pages(self):
        with tempfile.TemporaryDirectory() as folder:
            exe=Path(folder)/"pikpak"
            exe.write_text("""#!/usr/bin/env python3
import sys,json
assert sys.argv[1:4]==["share","get","demo"]
key="b" if "--token" in sys.argv else "a"
print(json.dumps(dict(file_list=[dict(id=key,name="folder",kind="drive#folder")],next_page_token="next")))
""")
            exe.chmod(0o700)
            p=Preview("demo")
            self.addCleanup(p.close)
            p.binary=str(exe)
            p.fetch(p.stack)
            self.wait(lambda:not p.busy)
            self.assertTrue(p.more.isEnabled(),p.info.text())
            p.more.click()
            self.wait(lambda:not p.busy)
            self.assertEqual(p.tree.topLevelItemCount(),2)
            self.assertFalse(p.more.isEnabled())

    def test_large_list(self):
        self.open()
        self.d.query.setText("10000.mp4")
        self.d.automatic=True
        with patch.object(self.d,"rows",side_effect=AssertionError("repeated full scan")):
            for i in range(100):
                self.d.append([tg.item(i*100+n+1) for n in range(100)])
        self.d.automatic=False
        self.d.controls()
        self.assertEqual(len(self.d.seen),10000)
        self.assertEqual(len(self.d.selectable()),1)
        self.d.check_all.click()
        self.assertEqual(self.d.checked()[0].text(3),"10000")

    def test_unverified_task_reply(self):
        self.open()
        self.d.more.click()
        self.d.check_all.click()
        self.engine.responses["tgDownload"]=dict(added=[dict(id="one",provider="telegram")]*2)
        self.d.enqueue()
        self.assertIn("未全部确认",self.d.notice.text())
        self.assertFalse(self.d.checked())
        self.assertFalse(self.d.rows()[0].isDisabled())
