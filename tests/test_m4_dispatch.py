"""Protocol smoke tests without external engines or site access."""
import importlib
import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from test_m4_platforms import LIVE, STREAM, MIX


class Dispatch(TestCase):
    def setUp(self):
        import link_downloader
        # Execute an isolated copy so this test cannot affect later worker imports.
        spec=importlib.util.spec_from_file_location("link_downloader._m4_worker",
            link_downloader.__path__[0]+"/worker.py")
        self.worker=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,{"yt_dlp":SimpleNamespace(YoutubeDL=object),
                                    "yt_dlp.utils":SimpleNamespace(DownloadError=Exception)}):
            spec.loader.exec_module(self.worker)
        self.events=[]
        self.worker.send=lambda kind,**fields:self.events.append((kind,fields))
        self.worker.check_engines=lambda:None

    def test_live_metadata(self):
        w=self.worker
        with patch.object(w,"SingleVideoDL") as engine, patch.object(w.youtube_login,"attach_session"), \
                patch.object(w.bilibili_login,"attach_session"):
            engine.return_value.__enter__.return_value.extract_info.return_value=dict(
                is_live=True,title="test",formats=[dict(url=STREAM+"?token=secret",height=720)])
            w.run(dict(operation="inspect",url=LIVE))
        self.assertEqual(self.events[0][1]["heights"],[720])
        self.assertTrue(self.events[0][1]["is_live"])
        self.assertNotIn("secret",repr(self.events))

    def test_record_request(self):
        w=self.worker
        with patch.object(w,"SingleVideoDL"), patch.object(w.live_capture,"record",return_value="sample.mp4") as record:
            w.run(dict(operation="record_live",url=LIVE,stage=".",live_seconds=300))
            self.assertEqual(record.call_args.args[0]["live_seconds"],300)
        self.assertEqual(self.events[-1],("result",dict(filename="sample.mp4")))

    def test_series_request(self):
        w=self.worker
        with patch.object(w.douyin_series,"inspect",return_value=("合集",[{"id":"123456789"}])):
            w.run(dict(operation="inspect_douyin_series",url=MIX))
        self.assertEqual(self.events[-1][1]["title"],"合集")
