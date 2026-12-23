"""Recovery is opt-in. No tests contact network peers or cloud accounts."""
import base64
import json
import unittest
from unittest.mock import patch
import test_torrent_queue as bt
from link_downloader import torrent_input as ti
from link_downloader.pan_recovery import cleanup_summary,CHECK


class Transfer(unittest.TestCase):
    setUpClass=classmethod(bt.TorrentTests.setUpClass.__func__)
    setUp=bt.TorrentTests.setUp
    queue=bt.TorrentTests.queue

    def drain(self):
        for _ in range(10):
            self.app.processEvents()

    def dialog(self):
        _,panel=self.queue()
        self.panel=panel
        for task_id,provider,state in (("one","quark","paused"),("two","pan123","paused"),
                ("three","baidu","failed"),("four","mega","running"),("five","telegram","paused"),
                ("six","torrent","paused"),("seven","quark","completed")):
            panel.update_task(dict(id=task_id,provider=provider,status=state,name=task_id))
        panel.recovery_button.click()
        dlg=panel.recovery_dialog
        self.assertEqual(set(dlg.rows),{"one","two","three"})
        self.assertFalse(dlg.start.isEnabled())
        return dlg

    def test_cloud_recheck(self):
        dlg=self.dialog()
        dlg.all.click()
        self.panel.update_task(dict(id="two",provider="pan123",status="completed",name="two"))
        dlg.start.click()
        self.drain()
        self.assertEqual(self.engine.calls,[("resume",{"id":"one"})])
        self.assertIn("跳过 1",dlg.status.text())
        dlg.rows["three"][0].setCheckState(0,CHECK)
        dlg.start.click()
        self.drain()
        self.assertEqual(self.engine.calls[-1],("resume",{"id":"three"}))
        dlg.close()

    def test_cloud_interrupted(self):
        dlg=self.dialog()
        dlg.all.click()
        callbacks=[]
        self.engine.request=lambda m,p,cb:callbacks.append(cb)
        dlg.start.click()
        self.engine.stopped.emit("offline")
        callbacks[0]({},"")
        self.drain()
        self.assertEqual(len(callbacks),1)
        self.assertIsNone(self.panel.recovery_dialog)

    def test_cloud_failed_stops(self):
        dlg=self.dialog()
        dlg.all.click()
        with patch.object(self.engine,"request",side_effect=lambda m,p,cb:cb(None,"secret")) as call:
            dlg.start.click()
            self.drain()
            call.assert_called_once_with("resume",{"id":"one"},unittest.mock.ANY)
        self.assertNotIn("secret",dlg.status.text())
        self.assertEqual(dlg.rows["two"][0].checkState(0),CHECK)
        dlg.close()

    def test_cleanup_read_only(self):
        path=self.root/"tasks.json"
        for data,marker in (({"cleanups":[{"task":"secret","path":"secret"}]},"1 条"),
                            ({"cleanups":[]},"没有待清理"),({}, "无法确认"),({"cleanups":"bad"},"无法确认")):
            raw=json.dumps(data)
            path.write_text(raw,encoding="utf8")
            message=cleanup_summary(self.root)
            self.assertIn(marker,message)
            self.assertNotIn("secret",message)
            self.assertEqual(path.read_text("utf8"),raw)
        self.assertFalse(self.engine.calls)

    def test_hash_and_thunder(self):
        for value in (self.digest.upper(),"thunder://"+base64.b64encode(
                ("AA"+self.magnet+"ZZ").encode()).decode()):
            self.assertEqual(ti.candidate(value),("magnet",self.magnet,self.digest))
        for value in ("0"*40,"thunder://%%%","thunder://"+base64.b64encode(b"AAfile:///C:/xZZ").decode()):
            with self.assertRaises(ValueError):
                ti.candidate(value)
        with self.assertRaisesRegex(ValueError,"v2"):
            ti.candidate("magnet:?xt=urn:btmh:1220"+"b"*64)
        self.page.link.setText(self.digest)
        self.page.parse_button.click()
        self.assertEqual(self.engine.calls[0],("detect",{"text":self.magnet}))

    def test_bt_filter(self):
        self.page.link.setText(str(self.file))
        self.page.parse_button.click()
        s=self.page.search
        s.query.setText("b.txt")
        s.go.click()
        s.all.click()
        self.page.download_button.click()
        entries=self.engine.calls[-1][1]["entries"]
        self.assertEqual([e["id"] for e in entries],["f:1"])

    def test_private_offline(self):
        info=bt.fixture()
        info[b"private"]=1
        self.file.write_bytes(bt.encode({b"info":info}))
        self.page.link.setText(str(self.file))
        self.page.parse_button.click()
        self.assertIn("私有",self.page.notice.text())
        self.assertFalse(self.engine.calls)
        (self.root/"a.txt").write_bytes(b"a"*12000)
        b=self.root/"b.txt"
        b.write_bytes(b"b"*8000)
        self.assertEqual(ti.verify_local(self.file,self.root),2)
        verify=self.page.verify_button
        for expected in ("2 个分块一致","第 2 块校验失败"):
            verify.start(self.file,self.root,ti.inspect_file(self.file))
            self.assertTrue(verify.process.waitForFinished(10000))
            self.drain()
            self.assertIn(expected,verify.note.text())
            b.write_bytes(b"b"*7999+b"x")
        self.assertFalse(self.engine.calls)

    def test_conflicts_and_change(self):
        info=bt.fixture()
        info[b"files"][1][b"path"]=[b"A.txt",b"nested"]
        self.file.write_bytes(bt.encode({b"info":info}))
        with self.assertRaises(ValueError):
            ti.inspect_file(self.file)
        self.file.write_bytes(bt.encode({b"info":bt.fixture()}))
        with self.assertRaisesRegex(ValueError,"改变"):
            ti.verify_local(self.file,self.root,expected="bad")

    def test_unified(self):
        from link_downloader.link_input import parse_with_bt
        from link_downloader.link_page import LinkPage
        from unittest.mock import MagicMock
        url=self.magnet+"&tr=https://example.invalid/secret"
        rows=parse_with_bt(url+"\nhttps://example.org/video\n"+self.digest)
        self.assertEqual([(r.line,r.source) for r in rows],[(1,"torrent"),(2,"video")])
        self.assertEqual(parse_with_bt("magnet:?xt=urn:btmh:123")[0].code,"invalid_url")
        p=LinkPage(MagicMock(writable=True),MagicMock(operation=""),MagicMock(error=""),
                   job=MagicMock(active=False),download_dir=str(self.root))
        self.addCleanup(p.close)
        p.text.setPlainText(url)
        p.identify()
        row=p.items.topLevelItem(0)
        self.assertNotIn("secret",row.text(2))
        p.items.setCurrentItem(row)
        p.job.start.assert_not_called()
        self.assertIn("尚未连接",p.detail_message.text())
        events=[]
        p.pan_requested.connect(lambda *args:events.append(args))
        p.open_in_pan()
        self.assertEqual(events,[("torrent",url,"")])

    def test_missing_qr(self):
        from link_downloader.telegram_dialog import TelegramDialog
        from test_telegram_dialog import Engine
        engine=Engine()
        d=TelegramDialog(engine)
        self.addCleanup(d.deleteLater)
        with patch("link_downloader.bilibili_login_page.qr_pixmap",side_effect=RuntimeError("secret")):
            d.login_state(dict(stage="qr",qr="tg://login?token=secret"))
        self.assertFalse(d.poll.isActive())
        self.assertIn("手机号",d.notice.text())
        self.assertNotIn("secret",d.notice.text())
