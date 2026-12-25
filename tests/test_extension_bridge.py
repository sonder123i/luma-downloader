"""Offline browser boundary, real stdio host, Windows local pipe and production QML."""
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from link_downloader import extension_bridge as bridge
from link_downloader.next_ui.app import create_production_engine
from link_downloader.next_ui.controller import RealStageController

ROOT = Path(__file__).resolve().parents[1]
TEMP = ROOT / ".tmp" / "stage5-ext-20261220"
EXT = ROOT / "extension"
ID = "abcdefghijklmnop" * 2
ORIGIN = bridge.origin_for(ID)
KEY = "1" * 32
BV = "https://www.bilibili.com/video/BV1EHmZzcEP6"
P2 = BV + "/?p=2"
YT = "https://www.youtube.com/watch?v=abcdefghijk"
MESSAGE = dict(deliveryId=KEY, links=[BV])


class Extension(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        TEMP.mkdir(parents=True, exist_ok=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=TEMP)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def open(self):
        ctrl = RealStageController(data_dir=self.root, start_engine=False)
        self.addCleanup(ctrl.shutdown)
        self.configure(ctrl)
        return ctrl

    def configure(self, ctrl):
        ctrl._video_queue.schedule = lambda: None
        ctrl._params["saveDirectory"] = str(self.root)
        ctrl.enable_extension(ID)

    def forward(self, data, origin=ORIGIN):
        return bridge.forward(self.root, ID, origin, io.BytesIO(data))

    def test_frame_and_offline(self):
        data = bridge.frame(MESSAGE)
        self.assertEqual(data[:4], struct.pack("<I", len(data) - 4))
        self.assertEqual(bridge.read_frame(io.BytesIO(data)), MESSAGE)
        self.assertEqual(self.forward(data), "offline")
        self.assertFalse(list(self.root.iterdir()))

    def test_invalid_frame(self):
        duplicate = b'{"links":[],"links":[]}'
        with self.assertLogs(bridge.LOG):
            for data in (b"", b"\0"*4, struct.pack("<I", bridge.MAX_BYTES+1),
                         bridge.frame(MESSAGE)[:-1], b"\1\0\0\0\xff", b"\1\0\0\0[",
                         struct.pack("<I", len(duplicate)) + duplicate):
                self.assertEqual(self.forward(data), "rejected")

    def test_exact_origin(self):
        with self.assertLogs(bridge.LOG):
            for origin in ("", ID, ORIGIN+"extra", ORIGIN.upper(), bridge.origin_for("p"*32)):
                self.assertEqual(self.forward(bridge.frame(MESSAGE), origin), "rejected")
        with self.assertRaises(ValueError):
            bridge.origin_for("*")

    def test_illegal_pages_and_limits(self):
        with self.assertLogs(bridge.LOG):
            for url in ("javascript:alert(0)", "data:,x", "file:///c:/file", "http://example.org",
                        "https://127.0.0.1", "https://localhost/", "https://[::1]/",
                        "https://user@www.bilibili.com/video/BV1EHmZzcEP6",
                        BV.replace(".com", ".com.evil"), BV + "\n" + YT, BV + "/media.mp4",
                        BV + "a"*bridge.MAX_URL, None, True, {"url": BV}):
                self.assertEqual(self.forward(bridge.frame(dict(MESSAGE, links=[YT, url]))), "rejected")
            for links in ([], [BV]*21, BV, None):
                self.assertEqual(self.forward(bridge.frame(dict(MESSAGE, links=links))), "rejected")
            for bad in ("", "1"*33, 1, [], None):
                self.assertEqual(self.forward(bridge.frame(dict(MESSAGE, deliveryId=bad))), "rejected")

    def test_no_credentials_or_control_and_redacted_logs(self):
        ctrl = self.open()
        inbox = ctrl._extension
        marker = "sensitiveMarker"
        with self.assertLogs(bridge.LOG) as logs:
            for field in ("Cookie", "cookies", "Authorization", "token", "session", "password",
                          "headers", "SIGN", "signature", "X-Amz-Signature", "%74oken", "xsec_token"):
                for message in (dict(MESSAGE, **{field: marker}),
                                dict(MESSAGE, links=[BV, YT + "&" + field + "=" + marker]),
                                dict(MESSAGE, links=[BV + "#" + field + "=" + marker])):
                    self.assertEqual(self.forward(bridge.frame(message)), "rejected")
            for command in ("subscribe", "enable", "resume", "enqueue", "confirm", "cancel"):
                self.assertEqual(inbox.receive(ORIGIN, dict(MESSAGE, action=command)), "rejected")
            self.assertEqual(inbox.receive(ORIGIN, dict(MESSAGE, origin=ORIGIN)), "rejected")
        self.assertNotIn(marker, str(logs.output))
        self.assertNotIn(BV, str(logs.output))
        self.assertFalse(ctrl.subscriptions.rows or ctrl.extensionOffer or ctrl._video_queue.tasks)
        self.assertEqual(ctrl._history_bridge.store.total(), 0)

    def test_pending_conflicts_cancel_and_late_click(self):
        ctrl = self.open()
        post = ctrl._extension.receive
        self.assertEqual(post(ORIGIN, MESSAGE), "pending")
        self.assertEqual(post(ORIGIN, MESSAGE), "pending")
        other = dict(MESSAGE, deliveryId="2"*32)
        self.assertEqual(post(ORIGIN, other), "busy")
        with self.assertLogs(bridge.LOG):
            self.assertEqual(post(ORIGIN, dict(MESSAGE, links=[YT])), "rejected")
        ctrl.resolveExtensionOffer(KEY, False)
        self.assertEqual(post(ORIGIN, MESSAGE), "cancelled")
        self.assertEqual(post(ORIGIN, other), "pending")
        ctrl.resolveExtensionOffer(KEY, True)
        ctrl.addAllReady()
        self.assertEqual(ctrl.extensionOffer["key"], other["deliveryId"])
        self.assertFalse(ctrl._video_queue.tasks or ctrl._parsed_model.all_entries())
        self.assertEqual(ctrl._history_bridge.store.total(), 0)

    def test_closed_by_default_and_storage_failure(self):
        ctrl = RealStageController(data_dir=self.root, start_engine=False)
        self.addCleanup(ctrl.shutdown)
        self.assertFalse(ctrl.extensionOffer)
        self.assertFalse((self.root/"extension.sqlite3").exists())
        ctrl.enable_extension("*")
        self.assertIsNone(ctrl._extension)
        self.configure(ctrl)
        inbox = ctrl._extension
        self.assertEqual(inbox.receive(ORIGIN, MESSAGE), "pending")
        inbox.db.execute("PRAGMA query_only=ON")
        ctrl.resolveExtensionOffer(KEY, True)
        self.assertEqual(ctrl.extensionOffer["key"], KEY)
        self.assertFalse(ctrl._video_queue.tasks or ctrl._parsed_model.all_entries())
        inbox.db.execute("PRAGMA query_only=OFF")
        ctrl.resolveExtensionOffer(KEY, False)
        self.assertFalse(ctrl.extensionOffer)

    def test_multiple_confirmation_and_restart(self):
        ctrl = self.open()
        message = dict(MESSAGE, links=[BV, BV, P2, YT])
        self.assertEqual(ctrl._extension.receive(ORIGIN, message), "pending")
        self.assertEqual(len(ctrl.extensionOffer["rows"]), 3)
        self.assertFalse(ctrl._video_queue.tasks or ctrl._parsed_model.all_entries())
        for _ in range(2):
            ctrl.resolveExtensionOffer(KEY, True)
        self.assertEqual(len(ctrl._parsed_model.all_entries()), 3)
        self.assertFalse(ctrl._video_queue.tasks)
        for _ in range(2):
            ctrl.addAllReady()
        self.assertEqual(len(ctrl._video_queue.tasks), 3)
        ctrl._extension.close()
        reopened = bridge.Inbox(ctrl, self.root, ID)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.receive(ORIGIN, message), "consumed")
        self.assertFalse(reopened.pages)
        self.assertNotIn(BV.encode(), (self.root/"extension.sqlite3").read_bytes())

    def test_history_hint_by_part(self):
        ctrl = self.open()
        history = ctrl._history_bridge
        history.bind(history.record_parsed("video", P2), "one")
        path = self.root / "media.mp4"
        path.write_bytes(b"offline")
        history.observe(dict(id="one", provider="video", status="completed",
                             url=P2, filePath=str(path), verified=True))
        ctrl._extension.receive(ORIGIN, dict(MESSAGE, links=[BV, P2]))
        first, second = ctrl.extensionOffer["rows"]
        self.assertNotIn("资源库", first)
        self.assertIn("资源库有记录", second)

    def test_real_stdio_pipe_and_qml(self):
        engine, ctrl, win, provider, warnings = create_production_engine(
            data_dir=self.root, start_engine=False, enable_preview_jobs=False,
            forced_render_tier="safe", width=940, height=620, hide_offscreen_window=True)

        def walk(item):
            yield item
            for child in item.childItems():
                yield from walk(child)

        def click(name):
            QTest.qWait(40)
            item = next(i for i in walk(win.contentItem()) if i.objectName() == name and i.isVisible())
            point = item.mapToScene(QPointF(item.width()/2, item.height()/2))
            QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, point.toPoint())
            QTest.qWait(40)

        try:
            self.configure(ctrl)
            with subprocess.Popen([sys.executable, "-B", "-m", "link_downloader.extension_bridge",
                                   ORIGIN, "--parent-window=0", "--extension-id", ID, "--data-dir", str(self.root)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as host:
                host.stdin.write(bridge.frame(MESSAGE))
                host.stdin.flush()
                for _ in range(500):
                    if host.poll() is not None:
                        break
                    QTest.qWait(15)
                out, err = host.communicate(timeout=3)
                self.assertEqual(host.returncode, 0, err)
                self.assertEqual(out, bridge.frame({"status": "pending"}))
            self.assertFalse(ctrl._video_queue.tasks)
            click("extensionIgnore")
            self.assertFalse(ctrl.extensionOffer or ctrl._parsed_model.all_entries())
            ctrl._extension.receive(ORIGIN, dict(MESSAGE, deliveryId="3"*32))
            click("extensionImport")
            self.assertFalse(ctrl.extensionOffer or ctrl._video_queue.tasks)
            self.assertEqual(ctrl.enqueueSelected(), 1)
            self.assertEqual(ctrl.enqueueSelected(), 0)
            self.assertEqual(len(ctrl._video_queue.tasks), 1)
            self.assertEqual(warnings, [])
        finally:
            ctrl.shutdown()
            win.close()
            engine.deleteLater()
            QTest.qWait(40)
        self.assertEqual(self.forward(bridge.frame(MESSAGE)), "offline")

    def test_manifest_lifecycle(self):
        exe = self.root/"luma-host.exe"
        path = bridge.write_host_manifest(self.root, exe, ID)
        manifest = json.loads(path.read_text("utf-8"))
        self.assertEqual(manifest["allowed_origins"], [ORIGIN])
        self.assertEqual(manifest["path"], str(exe))
        self.assertEqual(manifest["type"], "stdio")
        with self.assertRaises(FileExistsError):
            bridge.write_host_manifest(self.root, exe, ID)
        with self.assertRaises(ValueError):
            bridge.remove_host_manifest(self.root, exe, "p"*32)
        self.assertTrue(bridge.remove_host_manifest(self.root, exe, ID))
        self.assertFalse(bridge.remove_host_manifest(self.root, exe, ID))
        self.assertFalse(list(self.root.iterdir()))

    def test_extension_scope(self):
        manifest = json.loads((EXT/"manifest.json").read_text("utf-8"))
        self.assertEqual(manifest["manifest_version"], 3)
        self.assertEqual(set(manifest["permissions"]), {"activeTab", "nativeMessaging", "contextMenus"})
        for key in ("host_permissions", "content_scripts", "optional_permissions", "externally_connectable"):
            self.assertNotIn(key, manifest)
        source = "\n".join(p.read_text("utf-8") for p in EXT.iterdir())
        self.assertNotRegex(source, r"(?i)<all_urls>|cookies?|webRequest|localStorage|eval\s*\(|new Function|fetch\s*\(|<script src=.https?:")
        if shutil.which("node"):
            for script in EXT.glob("*.js"):
                subprocess.run(["node", "--check", str(script)], check=True)

    @unittest.skipUnless(shutil.which("node"), "Node JS runtime unavailable")
    def test_browser_sender_and_payload_gate(self):
        links = [BV, P2, YT, "https://www.douyin.com/video/7321234567890123456",
                 "https://www.xiaohongshu.com/explore/" + "a"*24,
                 "https://www.kuaishou.com/short-video/3x89abcde123456"]
        bridge.validate(dict(MESSAGE, links=links))
        script = """
const assert = require("node:assert/strict");
let handle, sent = [];
const importScripts = () => {};
const chrome = {runtime: {id: "self", getURL: path => path,
    onMessage: {addListener: fn => handle = fn},
    sendNativeMessage: async (host, data) => { sent.push(data); return {status: "pending"}; }}};
""" + (EXT/"pages.js").read_text("utf-8") + (EXT/"background.js").read_text("utf-8") + """
const sender = {id: "self", url: "popup.html"};
const batch = """ + json.dumps(dict(MESSAGE, links=links)) + """;
handle(batch, {...sender, id:"other"}, assert.fail);
handle(batch, {...sender, url:"other"}, assert.fail);
for (const payload of [{...batch, headers:{}}, {...batch, links:[batch.links[0]+"?token=redacted"]},
                       {...batch, links:["file:///local"]}, {...batch, links:Array(21).fill(batch.links[0])}])
    handle(payload, sender, result => assert.equal(result.status, "rejected"));
assert.equal(sent.length, 0);
assert.equal(handle(batch, sender, result => assert.equal(result.status, "pending")), true);
assert.deepEqual(sent, [batch]);
"""
        subprocess.run(["node", "-"], input=script, text=True, check=True)
