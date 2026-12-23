import hashlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from link_downloader import bilibili as b, nested_parts, x_animation, x_gallery as x

A, B = "BV1N1CJzxEwV", "BV1234567890"
POST = "https://x.com/demo/status/1234567890123456789"


def parts(vid, count):
    return [b.Part(i, f"标题{i}", b.canonical_part_url(vid, i), i*1000).as_result()
            for i in range(1, count+1)]


def collection():
    return [dict(index=i, url=b.canonical_part_url(v, 1), title=v)
            for i, v in enumerate((A, B), 1)]


class Parts(unittest.TestCase):
    def test_expand_preserves_identity(self):
        rows = collection()
        entry = dict(collection=rows, season=rows, checked_indexes={1, 2}, entry_states={2:"done"})
        nested_parts.expand(entry, rows[0], parts(A, 3))
        self.assertEqual(entry["checked_indexes"], {1,4})
        self.assertEqual(entry["entry_states"], {4:"done"})
        self.assertIs(entry["season"], entry["collection"])
        self.assertEqual(entry["collection"][2]["duration_ms"], 3000)
        self.assertEqual(entry["collection"][2]["url"], b.canonical_part_url(A,3))

    def test_existing_p2(self):
        rows = collection()
        rows.append(dict(index=3, title="P2", url=b.canonical_part_url(A,2)))
        entry = dict(collection=rows, checked_indexes={3})
        nested_parts.expand(entry, rows[0], parts(A,3))
        self.assertEqual(len(entry["collection"]),4)
        checked, = entry["checked_indexes"]
        self.assertEqual(entry["collection"][checked-1]["url"], b.canonical_part_url(A,2))

    def test_bad_parts_atomic(self):
        rows = collection()
        for raw in ([],parts(B,2),parts(A,1)*2, [dict(page=True)]):
            entry = dict(collection=rows)
            with self.assertRaises(ValueError):
                nested_parts.expand(entry,rows[0],raw)
            self.assertEqual(entry,dict(collection=collection()))


def status(kind="animated_gif"):
    variant = dict(content_type="video/mp4", url="https://video.twimg.com/movie.mp4")
    return dict(id_str="1234567890123456789", extended_entities=dict(media=[
        dict(type=kind, id_str="31415", video_info=dict(variants=[variant]))]))


class Animation(unittest.TestCase):
    def test_ordinary_video_fallback(self):
        with patch.object(x,"_status",return_value=status("video")):
            with self.assertRaises(x.NotGalleryVideo):
                x.inspect_gallery(POST)

    def test_changed_type(self):
        with patch.object(x,"_status",return_value=status()):
            _, rows=x.inspect_gallery(POST)
        addr=x.selection_url(POST, rows[0]["selection"])+".gif"
        with patch.object(x,"_status",return_value=status("video")), patch.object(x,"_download") as get:
            with self.assertRaises(x.GalleryError):
                x.download_media(addr,".")
            get.assert_not_called()

    def test_invalid_source(self):
        with tempfile.TemporaryDirectory() as folder:
            src=Path(folder)/"bad.mp4"
            src.write_bytes(b"invalid")
            with self.assertRaises(x_animation.ConversionError):
                x_animation.convert(src)
            self.assertFalse(src.with_suffix(".gif").exists())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg required")
    def test_real_conversion(self):
        with tempfile.TemporaryDirectory() as root, patch.object(x,"_status",return_value=status()):
            stage=Path(root)
            raw=subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i",
                 "testsrc2=size=320x180:rate=20:duration=2","-vcodec","mpeg4",
                 "-movflags","frag_keyframe+empty_moov","-f","mp4","-"])
            _,rows=x.inspect_gallery(POST)
            self.assertTrue(rows[0]["animated"])
            addr=x.selection_url(POST,rows[0]["selection"])
            def download(*args):
                (stage/"动图 1.mp4").write_bytes(raw)
                return "动图 1.mp4"
            with patch.object(x,"_download",side_effect=download),patch.object(
                    x_animation,"BIN",Path(shutil.which("ffmpeg")).parent):
                mp4=stage/x.download_media(addr,stage)
                self.assertEqual(hashlib.sha256(mp4.read_bytes()).digest(),hashlib.sha256(raw).digest())
                mp4.unlink()
                gif=stage/x.download_media(addr+".gif",stage)
                self.assertEqual(list(stage.iterdir()),[gif])
                self.assertEqual(gif.suffix,".gif")
                self.assertLessEqual(gif.stat().st_size,1_000_000)
                print("GIF bytes",gif.stat().st_size)
