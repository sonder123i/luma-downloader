"""Offline regression tests for Bilibili opus/dynamic gallery parsing and wiring.

The JSON/HTML fixtures mirror the real public response shape of a multi-image
Bilibili opus post (the 2026-12-23 索尼中国 post), with no cookie or signature.
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from link_downloader import bilibili_opus, worker  # noqa: E402
from link_downloader.history_bridge import HistoryBridge  # noqa: E402
from link_downloader.next_ui.controller import RealStageController  # noqa: E402
from link_downloader.next_ui.preview_bridge import PreviewBridge  # noqa: E402
from link_downloader.settings import SettingsStore  # noqa: E402
from link_downloader.video_queue import VideoQueue  # noqa: E402

POST_ID = "1284859225610125333"
URL = f"https://t.bilibili.com/{POST_ID}?share_source=pc_native"
CANONICAL = f"https://www.bilibili.com/opus/{POST_ID}"
TITLE = "索尼中国30周年｜精彩故事征集圆满收官！"
AUTHOR = "索尼中国"
IMAGE_IDS = (
    "0d11852e6f8a1e7893dcd63e95b407461429723107",
    "664466828317a08efb575ae20d5331fb1429723107",
    "e7e051005e0b033b5900a334b7d192c31429723107",
    "30a0cf2b3e0d420abc18a08aea6f13a41429723107",
    "d1d1c479c6bfb8452b20682fed068b9f1429723107",
    "9fc69166938f945bad0ec07645612c571429723107",
    "6802b7b5827ec4c9f6f68841b6c5862a1429723107",
)


def _pics():
    return [
        {
            "url": f"http://i0.hdslb.com/bfs/new_dyn/{image_id}.jpg",
            "width": "1080",
            "height": "1440",
            "size": "807.4111328125",
            "live_url": "",
            "aigc": "0",
            "warning": "None",
            "comment": "",
        }
        for image_id in IMAGE_IDS
    ]


def _opus_detail():
    return {
        "id_str": POST_ID,
        "type": 0,
        "basic": {
            "comment_type": 11,
            "comment_id_str": "419775487",
            "title": "索尼中国的动态 - 哔哩哔哩",
            "uid": "1429723107",
            "editable": False,
            "is_only_fans": False,
        },
        "modules": [
            {
                "module_type": "MODULE_TYPE_TITLE",
                "module_title": {"text": TITLE, "tag": None, "tags": [], "category_name": ""},
            },
            {
                "module_type": "MODULE_TYPE_AUTHOR",
                "module_author": {"name": AUTHOR, "mid": 1429723107, "pub_time": "2026年12月23日 10:30"},
            },
            {
                "module_type": "MODULE_TYPE_CONTENT",
                "module_content": {
                    "paragraphs": [
                        {"para_type": 1, "text": {"nodes": []}, "pic": None},
                        {"para_type": 2, "pic": {"style": 1, "pics": _pics()}},
                    ]
                },
            },
            {
                "module_type": "MODULE_TYPE_STAT",
                "module_stat": {"forward": {"count": 1}, "comment": {"count": 2}, "like": {"count": 3}},
            },
        ],
    }


def _state_html():
    state = {"detail": _opus_detail()}
    return (
        "<!DOCTYPE html><html><head><title>索尼中国的动态 - 哔哩哔哩</title></head><body>"
        "<script>window.__INITIAL_STATE__="
        + json.dumps(state, ensure_ascii=False)
        + ";</script></body></html>"
    )


def _risk_shell():
    return (
        "<!DOCTYPE html><html><head><title>验证码_哔哩哔哩</title></head>"
        "<body><div id=\"risk-captcha-app\"></div></body></html>"
    )


class _FakeResponse:
    def __init__(self, body, content_type="text/html; charset=utf-8", status=200):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.status = status
        self.headers = {"content-type": content_type}
        self.content_length = len(body)
        self.chunked = False
        self._body = body
        self.closed = False

    def body_chunks(self, limit):
        yield self._body

    def close(self):
        self.closed = True


class _FakeJob(QObject):
    metadata_ready = Signal(dict)
    completed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.started = []

    def start(self, op, url, *, preview=False):
        self.started.append((op, url, bool(preview)))

    def cancel(self):
        pass


class _NoopWorker(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.active = False

    def start(self, task, on_progress, on_done):
        self.active = True

    def cancel(self):
        self.active = False


class BilibiliOpusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def test_extract_images_real_opus_shape_and_api_draw_shape(self):
        images = bilibili_opus.extract_images(_opus_detail())
        self.assertEqual(len(images), 7)
        self.assertEqual(images[0]["url"], f"https://i0.hdslb.com/bfs/new_dyn/{IMAGE_IDS[0]}.jpg")
        self.assertEqual(images[0]["width"], 1080)
        self.assertEqual(images[0]["height"], 1440)
        self.assertTrue(images[0]["thumb"].endswith("@480w.webp"))
        self.assertNotIn("live_url", images[0])

        title, parsed = bilibili_opus.parse_opus_html(_state_html(), POST_ID)
        self.assertEqual(title, TITLE)
        self.assertEqual(len(parsed), 7)

        draw = {
            "modules": {
                "module_author": {"name": AUTHOR},
                "module_dynamic": {
                    "major": {
                        "type": "MAJOR_TYPE_DRAW",
                        "draw": {
                            "id": 419775487,
                            "items": [
                                {
                                    "src": "http://i0.hdslb.com/bfs/new_dyn/one.jpg",
                                    "width": "1080",
                                    "height": "1440",
                                    "live_src": "//v.hdslb.com/live/one.mp4",
                                }
                            ],
                        },
                    }
                },
            }
        }
        extracted = bilibili_opus.extract_images(draw)
        self.assertEqual(len(extracted), 1)
        self.assertEqual(extracted[0]["url"], "https://i0.hdslb.com/bfs/new_dyn/one.jpg")
        self.assertEqual(extracted[0]["live_url"], "https://v.hdslb.com/live/one.mp4")
        self.assertEqual(bilibili_opus._detail_author(draw), AUTHOR)

    def test_risk_shell_is_page_failed_not_no_media(self):
        with self.assertRaises(bilibili_opus.BilibiliOpusError) as caught:
            bilibili_opus.parse_opus_html(_risk_shell(), POST_ID)
        self.assertEqual(str(caught.exception), bilibili_opus.PAGE_FAILED)

    def test_inspect_opus_gallery_contract_and_browser_ua(self):
        calls = []

        def open_public(url, **kwargs):
            calls.append((url, kwargs))
            return None, _FakeResponse(_state_html())

        with mock.patch.object(bilibili_opus.web_media, "open_public", side_effect=open_public):
            inspection = bilibili_opus.inspect_opus(URL)
        title, entries = inspection
        self.assertEqual(title, TITLE)
        self.assertEqual(inspection.author, AUTHOR)
        self.assertEqual(inspection.canonical_url, CANONICAL)
        self.assertEqual(len(entries), 7)
        self.assertEqual(len(inspection.images), 7)
        self.assertEqual(
            {key for entry in entries for key in entry},
            {"index", "title", "media_kind", "selection"},
        )
        for entry in entries:
            self.assertNotIn("url", entry)
            self.assertTrue(bilibili_opus.is_selection(entry["selection"]))
            internal = bilibili_opus.selection_url(CANONICAL, entry["selection"])
            ref, selection = bilibili_opus._selection_request(internal)
            self.assertEqual(ref.canonical_url, CANONICAL)
            self.assertEqual(selection, entry["selection"])
        self.assertEqual(calls[0][0], CANONICAL)
        self.assertEqual(calls[0][1]["user_agent"], bilibili_opus.BROWSER_UA)
        self.assertNotIn("cookies", calls[0][1])
        self.assertTrue(bilibili_opus._resource_host("i0.hdslb.com"))
        self.assertFalse(bilibili_opus._resource_host("not-an-approved-host.invalid"))
        self.assertFalse(bilibili_opus._resource_host("i0.hdslb.com.evil.example"))

    def test_inspect_opus_falls_back_to_public_api_without_cookie(self):
        calls = []
        api_item = _opus_detail()

        def open_public(url, **kwargs):
            calls.append((url, kwargs))
            if kwargs["allowed"]("api.bilibili.com"):
                if "/opus/detail" in url:
                    return None, _FakeResponse(
                        json.dumps({"code": -352, "message": "-352"}, ensure_ascii=False),
                        "application/json; charset=utf-8",
                    )
                return None, _FakeResponse(
                    json.dumps({"code": 0, "data": {"item": api_item}}, ensure_ascii=False),
                    "application/json; charset=utf-8",
                )
            return None, _FakeResponse(_risk_shell())

        with mock.patch.object(bilibili_opus.web_media, "open_public", side_effect=open_public):
            inspection = bilibili_opus.inspect_opus(URL)
        self.assertEqual(inspection[0], TITLE)
        self.assertEqual(inspection.author, AUTHOR)
        self.assertEqual(len(inspection[1]), 7)
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[1][0], f"https://api.bilibili.com/x/polymer/web-dynamic/v1/opus/detail?id={POST_ID}")
        self.assertEqual(calls[2][0], f"https://api.bilibili.com/x/polymer/web-dynamic/v1/detail?id={POST_ID}")
        for _url, kwargs in calls:
            self.assertEqual(kwargs["user_agent"], bilibili_opus.BROWSER_UA)
            self.assertNotIn("cookie", str(kwargs).lower())

    def test_worker_frame_and_preview_bridge_gallery_payload(self):
        frames = []
        with mock.patch.object(bilibili_opus.web_media, "open_public",
                                return_value=(None, _FakeResponse(_state_html()))), \
             mock.patch.object(worker, "send", side_effect=lambda kind, **kw: frames.append((kind, kw))):
            worker.run({"operation": "inspect_bilibili_opus", "url": URL})
        self.assertEqual(frames[-1][0], "result")
        frame = frames[-1][1]
        self.assertEqual(frame["media_type"], "gallery")
        self.assertEqual(frame["title"], TITLE)
        self.assertEqual(frame["author"], AUTHOR)
        self.assertEqual(frame["canonical_url"], CANONICAL)
        self.assertEqual(len(frame["entries"]), 7)

        jobs = []
        bridge = PreviewBridge(self._app)
        bridge._job_factory = lambda parent: (jobs.append(_FakeJob(parent)) or jobs[-1])
        lists = []
        bridge.listReady.connect(lambda ek, mode, payload: lists.append((ek, mode, payload)))
        op = bridge.start_inspect("e:opus", URL)
        self.assertEqual(op, "inspect_bilibili_opus")
        jobs[0].completed.emit(dict(frame, kind="result"))
        self.assertEqual(len(lists), 1)
        ek, mode, payload = lists[0]
        self.assertEqual((ek, mode), ("e:opus", "gallery"))
        self.assertEqual(payload["gallery_site"], "bilibili")
        self.assertEqual(payload["title"], TITLE)
        self.assertEqual(payload["author"], AUTHOR)
        self.assertEqual(payload["canonical_url"], CANONICAL)
        self.assertEqual(payload["source_url"], URL)
        self.assertEqual(len(payload["entries"]), 7)

    def _controller(self, tmp: Path):
        data_dir = tmp / "appdata"
        dl_dir = tmp / "downloads"
        data_dir.mkdir(parents=True, exist_ok=True)
        dl_dir.mkdir(parents=True, exist_ok=True)
        store = SettingsStore(data_dir / "settings.json")
        store.set("default_download_dir", str(dl_dir))
        store.set("video_download_dir", str(dl_dir))
        noop = _NoopWorker()
        vq = VideoQueue(data_dir, worker=noop, web_worker=noop)
        hb = HistoryBridge(data_dir / "history.sqlite3")
        ctrl = RealStageController(
            data_dir=data_dir, settings_store=store, video_queue=vq,
            history_bridge=hb, start_engine=False,
        )
        return ctrl, vq

    def test_controller_gallery_enqueue_and_failure_title(self):
        with mock.patch.object(bilibili_opus.web_media, "open_public",
                               return_value=(None, _FakeResponse(_state_html()))):
            inspection = bilibili_opus.inspect_opus(URL)
        title, entries = inspection
        with tempfile.TemporaryDirectory() as td:
            ctrl, vq = self._controller(Path(td))
            try:
                ek = "e:bili-opus"
                ctrl._private_urls[ek] = URL
                ctrl._private_urls["e:bili-fail"] = URL
                ctrl._parsed_model.load_entries(
                    [{
                        "entryKey": ek, "line": 1, "source": "video",
                        "displayHost": "t.bilibili.com", "title": "视频 · t.bilibili.com",
                        "subtitle": "链接已识别，可直接加入队列。", "status": "ready",
                        "statusText": "链接已识别，可直接加入队列。", "statusLevel": "success",
                        "mode": "single", "cardKind": "poster", "canEnqueue": True,
                        "coverState": "empty",
                    }, {
                        "entryKey": "e:bili-fail", "line": 2, "source": "video",
                        "displayHost": "t.bilibili.com", "title": "视频 · t.bilibili.com",
                        "subtitle": "链接已识别，可直接加入队列。", "status": "ready",
                        "statusText": "链接已识别，可直接加入队列。", "statusLevel": "success",
                        "mode": "single", "cardKind": "poster", "canEnqueue": True,
                        "coverState": "empty",
                    }],
                    selected_key=ek,
                )
                ctrl._on_preview_list(ek, "gallery", {
                    "gallery_site": "bilibili", "title": title,
                    "author": inspection.author, "canonical_url": inspection.canonical_url,
                    "entries": entries,
                })
                row = ctrl._parsed_model.get_entry(ek)
                self.assertEqual(row["mode"], "gallery")
                self.assertEqual(row["title"], TITLE)
                self.assertEqual(row["author"], AUTHOR)
                self.assertEqual(row["platform"], "哔哩哔哩")
                self.assertEqual(row["collectionCount"], 7)
                self.assertEqual(len(row["subItems"]), 7)
                for item in row["subItems"]:
                    self.assertTrue(item["selectable"])
                    self.assertTrue(item["checked"])
                self.assertEqual(ctrl._private_sub_ops[ek], "download_bilibili_media")
                urls = ctrl._private_sub_urls[ek]
                self.assertEqual(len(urls), 7)
                for url in urls.values():
                    bilibili_opus._selection_request(url)
                self.assertTrue(ctrl.enqueueEntry(ek))
                self.assertEqual(len(vq.tasks), 7)
                for task in vq.tasks.values():
                    self.assertEqual(task["operation"], "download_bilibili_media")
                    bilibili_opus._selection_request(task["url"])

                ctrl._on_preview_failed("e:bili-fail", bilibili_opus.NO_MEDIA, "web")
                failed = ctrl._parsed_model.get_entry("e:bili-fail")
                self.assertEqual(failed["status"], "failed")
                self.assertEqual(failed["title"], "B 站图文")
            finally:
                ctrl.shutdown()


if __name__ == "__main__":
    unittest.main()
