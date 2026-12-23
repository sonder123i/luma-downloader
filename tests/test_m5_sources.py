"""Offline tests using real yt-dlp selectors, FFmpeg and loopback fixtures."""
import functools
import http.server
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
from link_downloader import native_audio, product_check, source_choice as sc
from link_downloader import worker
from public_network_fixture import LoopbackResolver

def formats():
    result=[]
    for id,h,c,b,d in [("compat",720,"avc1.4d",2300,"SDR"),("small",720,"vp09",800,"HLG"),
                       ("big",1080,"av01",3500,"HDR10"),("tiny",360,"avc1",350,"SDR"),
                       ("locked",2160,"hevc",4500,"DV")]:
        result.append(dict(format_id=id,format=id,height=h,width=h*16//9,vcodec=c,tbr=b,acodec="none",
            protocol="https",url="https://example.invalid/"+id,ext="mp4",dynamic_range=d,has_drm=id=="locked"))
    for codec in ("mp4a.40.2","opus"):
        result.append(dict(format_id=codec,format=codec,acodec=codec,vcodec="none",ext="m4a",abr=128,
                           protocol="https",url="https://example.invalid/"+codec))
    return result


class Choices(unittest.TestCase):
    def test_engine(self):
        with worker.SingleVideoDL(dict(quiet=True,cachedir=False),auto_init=False) as engine:
            def pick(policy,**options):
                selector=sc.make_selector(engine,dict(policy=policy,**options))
                return engine._select_formats(formats(),selector)
            for policy,key in (("quality","big"),("compact","small"),("compatible","compat")):
                chosen=pick(policy)[0]["requested_formats"]
                self.assertEqual(chosen[0]["format_id"],key)
                if policy=="compatible":
                    self.assertEqual(chosen[1]["acodec"],"mp4a.40.2")
                self.assertEqual(pick(policy,height=360)[0]["height"],360)
                self.assertEqual(pick(policy,height=720,video_codec="av1"),[])
                self.assertEqual(pick(policy,height_limit=480)[0]["height"],360)

    def test_unknown_size(self):
        rows=formats()
        for row in rows:
            row.pop("tbr",None)
        self.assertEqual(sc.ordered(rows,"compact")[0][-1]["height"],720)
        self.assertEqual(sc.ordered(rows,"compact",height=1080)[0][-1]["height"],1080)

    def test_dynamic(self):
        for row,expected in [({"dynamic_range":"DV"},"杜比视界"),({"color_transfer":"smpte2084"},"HDR (PQ)"),
                ({"side_data_list":[{"side_data_type":"DOVI configuration record"}]},"杜比视界"),
                ({"vcodec":"dvhe.05"},"杜比视界"),({"color_transfer":"arib-std-b67"},"HLG"),
                ({},"动态范围未知")]:
            self.assertEqual(sc.dynamic(row),expected)

    def test_previews(self):
        result=sc.previews(formats(),12)
        self.assertNotIn("https",repr(result))
        self.assertIn("HDR10",result["auto"]["quality"])
        self.assertIn("AAC",result["720"]["compatible"])
        self.assertIn("HLG",result["720"]["compact"])
        self.assertNotIn("quality-av1",result["720"])

    def test_progressive(self):
        opts=formats()[:2]
        opts[0]["acodec"]="aac"
        self.assertEqual(sc.ordered(opts,"compact")[0],opts[:1])
        self.assertFalse(sc.ordered(formats(),"quality",height=2160)[0])


def bili_like():
    """A Bilibili-shaped DASH list: three codecs per tier plus two audio tracks."""
    rows = []
    for fid, h, w, codec, kbps, tier in [
        ("30080", 1080, 1920, "avc1.640028", 598, "1080P 高清"),
        ("30077", 1080, 1920, "hev1.1.6", 500, "1080P 高清"),
        ("30078", 1080, 1920, "av01.0.08M", 450, "1080P 高清"),
        ("30064", 720, 1280, "avc1.64001F", 354, "720P 准高清"),
        ("30032", 480, 640, "avc1.64001F", 242, "480P 标清"),
    ]:
        rows.append(dict(format_id=fid, format=tier, height=h, width=w, fps=30, vcodec=codec,
                         acodec="none", tbr=kbps, ext="mp4", protocol="https",
                         url="https://example.invalid/" + fid))
    for fid, kbps in [("30280", 100), ("30216", 56)]:
        rows.append(dict(format_id=fid, vcodec="none", acodec="mp4a.40.2", ext="m4a",
                         tbr=kbps, abr=kbps, protocol="https",
                         url="https://example.invalid/" + fid))
    return rows


class BiliDefaults(unittest.TestCase):
    """Bilibili: H.264 is preferred only when no codec was chosen."""

    def engine(self):
        return worker.SingleVideoDL(dict(quiet=True, cachedir=False), auto_init=False)

    def sorted_rows(self, rows):
        rows = [dict(r) for r in rows]
        with self.engine() as engine:
            engine.sort_formats({"formats": rows})
        return rows

    def test_default_selects_h264_at_highest_height(self):
        from link_downloader import video_output
        rows = self.sorted_rows(bili_like())
        ctx = {"formats": rows, "has_merged_format": False, "incomplete_formats": True}
        with self.engine() as engine:
            picked = list(video_output.h264_preferred(engine, "")(ctx))
        self.assertEqual(len(picked), 1)
        chosen = [r["format_id"] for r in picked[0]["requested_formats"]]
        self.assertEqual(chosen, ["30080", "30280"])

    def test_default_never_lowers_resolution_when_h264_is_missing(self):
        from link_downloader import video_output
        rows = self.sorted_rows([r for r in bili_like() if r["format_id"] != "30080"])
        ctx = {"formats": rows, "has_merged_format": False, "incomplete_formats": True}
        with self.engine() as engine:
            picked = list(video_output.h264_preferred(engine, "")(ctx))
        chosen = [r["format_id"] for r in picked[0]["requested_formats"]]
        self.assertEqual(chosen, ["30077", "30280"])

    def test_height_constraint_and_explicit_codec_override(self):
        from link_downloader import video_output
        rows = self.sorted_rows(bili_like())
        ctx = {"formats": rows, "has_merged_format": False, "incomplete_formats": True}
        with self.engine() as engine:
            picked = list(video_output.h264_preferred(engine, "[height=720]")(ctx))
            self.assertEqual([r["format_id"] for r in picked[0]["requested_formats"]],
                             ["30064", "30280"])
            explicit = list(engine.build_format_selector(
                video_output.selector("hevc", ""))(ctx))
            self.assertEqual([r["format_id"] for r in explicit[0]["requested_formats"]],
                             ["30077", "30280"])
            av1 = list(engine.build_format_selector(
                video_output.selector("av1", ""))(ctx))
            self.assertEqual([r["format_id"] for r in av1[0]["requested_formats"]],
                             ["30078", "30280"])

    def test_plain_selector_stays_unchanged(self):
        from link_downloader import video_output
        self.assertEqual(video_output.selector(None, ""), "bv*+ba/bv*")
        self.assertEqual(video_output.selector("h264", "[height=720]"),
                         "bv*[height=720][vcodec~='(?i)^(?:avc[13]?|h264)']+ba/bv*[height=720][vcodec~='(?i)^(?:avc[13]?|h264)']")


class BiliWorkerSelection(unittest.TestCase):
    """The production worker passes the H.264-preferring selector for Bilibili."""

    def run_download(self, url, **extra):
        import io
        import json
        import os
        import sys
        from contextlib import redirect_stdout

        class FakeEngine:
            calls = []
            def __init__(self, params=None, **kw):
                self.params = dict(params or {})
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def extract_info(self, url, download=True, **kw):
                FakeEngine.calls.append(dict(url=url, params=dict(self.params)))
                stage = Path(self.params["paths"]["home"])
                saved = stage / "样片 [x].mp4"
                saved.write_bytes(b"fixture")
                for hook in self.params.get("post_hooks") or []:
                    hook(str(saved))
                return {"id": "x", "title": "样片", "acodec": "aac"}

        class Stdin:
            def __init__(self, data): self.buffer = io.BytesIO(data)

        with tempfile.TemporaryDirectory() as folder:
            stage = Path(folder) / "stage"; stage.mkdir()
            request = dict(operation="download", url=url, stage=str(stage), height=720, **extra)
            out = io.StringIO()
            FakeEngine.calls = []
            with patch.object(worker, "SingleVideoDL", FakeEngine), \
                    patch.object(worker, "check_engines"), \
                    patch.object(worker, "verify_selected_output"), \
                    patch.object(worker.product_check, "inspect", return_value={"height": 720}), \
                    patch.object(worker.bilibili_login, "attach_session") as bili, \
                    patch.object(worker.youtube_login, "attach_session"), \
                    patch.object(sys, "stdin", Stdin(json.dumps(request).encode("utf-8"))):
                with redirect_stdout(out):
                    worker.main()
            return FakeEngine.calls, bili, out.getvalue()

    def test_bilibili_default_uses_callable_h264_selector(self):
        calls, bili, stdout = self.run_download("https://www.bilibili.com/video/BV1EHmZzcEP6")
        self.assertEqual(len(calls), 1)
        fmt = calls[0]["params"]["format"]
        self.assertTrue(callable(fmt), "Bilibili default must be the H.264-preferring callable")
        bili.assert_called_once()

    def test_bilibili_explicit_codec_keeps_string_selector(self):
        calls, _bili, _ = self.run_download("https://www.bilibili.com/video/BV1EHmZzcEP6",
                                            video_codec="hevc")
        fmt = calls[0]["params"]["format"]
        self.assertIsInstance(fmt, str)
        self.assertIn("hev1", fmt)

    def test_bilibili_policy_keeps_callable_source_choice(self):
        calls, _bili, _ = self.run_download("https://www.bilibili.com/video/BV1EHmZzcEP6",
                                            policy="compatible")
        fmt = calls[0]["params"]["format"]
        self.assertTrue(callable(fmt))
        self.assertNotEqual(getattr(fmt, "__name__", ""), "select_h264")

    def test_other_site_keeps_plain_string_selector(self):
        calls, _bili, _ = self.run_download("https://www.youtube.com/watch?v=abcdefghijk")
        fmt = calls[0]["params"]["format"]
        self.assertIsInstance(fmt, str)
        self.assertNotIn("avc", fmt)


class BiliLockedTiers(unittest.TestCase):
    """Locked tiers come from support_formats and never leak URLs or signatures."""

    def test_helper_keeps_only_fixed_fields(self):
        play_info = {
            "support_formats": [
                {"quality": 120, "new_description": "4K 超高清", "need_vip": True, "need_login": True,
                 "url": "https://evil.example/sig=1"},
                {"quality": 116, "display_desc": "1080P 60帧", "need_vip": True},
                {"quality": 80, "new_description": "1080P 高清", "need_vip": False, "need_login": True},
                {"quality": 64, "new_description": "720P 准高清", "need_vip": False, "need_login": False},
                {"quality": 32, "new_description": "480P 标清"},
                {"quality": 16, "new_description": "360P 流畅", "need_vip": False, "need_login": False},
            ]
        }
        locked = worker._bili_locked_qualities(play_info)
        self.assertEqual([r["label"] for r in locked], ["4K 超高清", "1080P 60帧", "1080P 高清"])
        self.assertEqual([r["reason"] for r in locked],
                         ["需要大会员账号", "需要大会员账号", "登录后可用"])
        for row in locked:
            self.assertEqual(set(row), {"quality", "label", "reason"})
        self.assertNotIn("evil", repr(locked))

    def test_extractor_capture_excludes_already_resolved_tiers(self):
        with worker.SingleVideoDL(dict(quiet=True, cachedir=False), auto_init=False) as engine:
            seen = []
            class Extractor:
                def extract_formats(self, play_info):
                    seen.append(play_info)
                    return [{"quality": 80, "vcodec": "avc1", "height": 1080},
                            {"quality": 64, "vcodec": "avc1", "height": 720}]
            extractor = Extractor()
            engine._ies_instances["BiliBili"] = extractor
            wrapped = engine.get_info_extractor("BiliBili")
            self.assertIs(wrapped, extractor)
            formats = wrapped.extract_formats({
                "support_formats": [
                    {"quality": 120, "new_description": "4K 超高清", "need_vip": True},
                    {"quality": 116, "new_description": "1080P 60帧", "need_vip": True},
                    {"quality": 80, "new_description": "1080P 高清"},
                    {"quality": 64, "new_description": "720P 准高清"},
                ]
            })
            self.assertEqual(len(formats), 2)
            self.assertEqual([r["label"] for r in engine._bili_locked],
                             ["4K 超高清", "1080P 60帧"])
            # A second call replaces the list instead of appending to it.
            wrapped.extract_formats({"support_formats": [
                {"quality": 120, "new_description": "4K 超高清", "need_vip": True}]})
            self.assertEqual(len(engine._bili_locked), 1)

    def test_missing_support_formats_is_not_an_error(self):
        with worker.SingleVideoDL(dict(quiet=True, cachedir=False), auto_init=False) as engine:
            engine._ies_instances["BiliBili"] = type("E", (), {
                "extract_formats": lambda self, p: [{"quality": 80}]})()
            wrapped = engine.get_info_extractor("BiliBili")
            self.assertEqual(len(wrapped.extract_formats(None)), 1)
            self.assertEqual(engine._bili_locked, [])

    def test_support_formats_without_boolean_flags_uses_quality_fallback(self):
        play_info = {
            "support_formats": [
                {"quality": 116, "new_description": "1080P 60帧", "superscript": "大会员"},
                {"quality": 112, "new_description": "1080P 高码率"},
                {"quality": 80, "new_description": "1080P 高清"},
                {"quality": 64, "new_description": "720P 准高清"},
                {"quality": 32, "new_description": "480P 标清"},
                {"quality": 16, "new_description": "360P 流畅"},
                {"quality": 999, "new_description": "8K 超高清"},
            ]
        }
        locked = worker._bili_locked_qualities(play_info, parsed={32, 16})
        self.assertEqual([(r["quality"], r["label"], r["reason"]) for r in locked], [
            (116, "1080P 60帧", "需要大会员账号"),
            (112, "1080P 高码率", "需要大会员账号"),
            (80, "1080P 高清", "登录后可用"),
            (64, "720P 准高清", "登录后可用"),
            (999, "8K 超高清", "需要大会员或登录后可用"),
        ])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"needs FFmpeg")
class Real(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.folder=Path(shutil.which("ffmpeg")).parent

    def render(self,*args):
        return subprocess.check_output([shutil.which("ffmpeg"),"-v","error",*args])

    def digest(self,path):
        return self.render("-i",str(path),"-map","0:a:0","-c:a","copy","-f","hash","-hash","sha256","-")

    def test_bitstream(self):
        for codec,ext in (("aac","m4a"),("libopus","webm"),("flac","flac")):
            path=self.root/("source."+ext)
            self.render("-f","lavfi","-i","sine=frequency=440","-t","3","-c:a",codec,str(path))
            name,meta=native_audio.extract(path,self.folder)
            self.assertEqual(self.digest(path),self.digest(self.root/name))
            self.assertEqual(meta["codec"],codec.removeprefix("lib"))

    def test_loopback(self):
        src=self.root/"demo.mp4"
        self.render("-f","lavfi","-i","testsrc2=size=320x180:rate=15","-f","lavfi","-i","sine=frequency=320",
            "-t","3","-c:v","libx264","-color_primaries","bt2020","-colorspace","bt2020nc","-color_trc","smpte2084","-x264-params","transfer=smpte2084:colorprim=bt2020:colormatrix=bt2020nc","-c:a","aac",str(src))
        self.assertEqual(product_check.inspect(src,self.folder)["dynamic"],"HDR (PQ)")
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def copyfile(self,*args):
                try:
                    super().copyfile(*args)
                except (BrokenPipeError,ConnectionResetError):
                    pass  # The probe closes its first connection before transferring.
            def log_message(self,*args):
                pass
        with http.server.ThreadingHTTPServer(("127.0.0.1",0),functools.partial(Quiet,directory=str(self.root))) as server:
            resolver=LoopbackResolver().map("fixture.public.test",server.server_port)
            self.addCleanup(resolver.restore)
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                with patch.object(worker,"check_engines"), patch.object(worker,"ENGINE_DIR",self.folder), \
                     patch.object(worker,"send") as send:
                    for op in ("download","download_original_audio"):
                        stage=self.root/op
                        stage.mkdir()
                        worker.run(dict(operation=op,stage=str(stage),url=f"http://fixture.public.test:{server.server_port}/demo.mp4",
                                        **({"policy":"compatible"} if op=="download" else {})))
                        result=send.call_args.kwargs
                        if op=="download":
                            self.assertEqual(result["media"]["height"],180)
                        else:
                            self.assertEqual(self.digest(src),self.digest(stage/result["filename"]))
            finally:
                server.shutdown()
                thread.join()
